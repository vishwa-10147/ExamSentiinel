"use strict";
// ExamSentinel desktop app.
//
// The window shows the same ExamSentinel website the server runs, so accounts, exams and
// results are shared with the browser version: sign in with the same email and password (or
// SSO). The app adds a dedicated window, camera permission for the exam server only, update
// controls with automatic updates from GitHub releases, and support for a campus server with
// its own certificate or on a plain-http local network address.

const path = require("path");
const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require("electron");
const log = require("electron-log/main");
const { autoUpdater } = require("electron-updater");
const { Settings, normalizeServerUrl, isPrivateHost } = require("./config");

log.initialize();
log.transports.file.level = "info";
autoUpdater.logger = log;

const DEFAULTS = (() => {
  try {
    return require("./defaults.json");
  } catch {
    return {};
  }
})();

const VERSION = app.getVersion();
const UPDATE_INTERVAL_MS = 4 * 60 * 60 * 1000;
// Permissions the exam site may use: camera/microphone (proctoring, interviews), fullscreen
// (exam mode), notifications, and writing to the clipboard (copy buttons).
const ALLOWED_PERMISSIONS = new Set(["media", "fullscreen", "notifications", "clipboard-sanitized-write"]);

if (!app.requestSingleInstanceLock()) {
  app.quit();
}

// Settings are read before the app is ready: the camera switch below must be set at start-up.
const settings = new Settings(app.getPath("userData"), DEFAULTS);
let mainWindow = null;

// Update state shown in the Help menu, the window title and the setup page.
const update = {
  status: "idle", // idle | checking | available | downloading | ready | latest | error
  version: null,
  percent: 0,
  manual: false,
};

// ---- server address -----------------------------------------------------------------------

function serverOrigin() {
  return settings.serverOrigin;
}

function isAppUrl(rawUrl) {
  return safeOrigin(rawUrl) === serverOrigin() && serverOrigin() !== "";
}

function safeOrigin(raw) {
  try {
    return new URL(raw).origin;
  } catch {
    return "";
  }
}

// Browsers allow the camera only on secure pages. A campus server reached by plain http on
// the local network (e.g. a laptop at http://192.168.1.20:3000) is treated as secure for that
// one origin, so proctoring works there. Applies at start-up: the app restarts after a change.
(function allowCameraOnLocalHttpServer() {
  const origin = serverOrigin();
  if (!origin.startsWith("http://")) return;
  if (!isPrivateHost(new URL(origin).hostname)) return;
  app.commandLine.appendSwitch("unsafely-treat-insecure-origin-as-secure", origin);
  log.info("treating local http server as secure for the camera", origin);
})();

function isInExam() {
  if (!mainWindow || mainWindow.isDestroyed()) return false;
  try {
    const url = new URL(mainWindow.webContents.getURL());
    return url.origin === serverOrigin() && /^\/exam\/(?!readiness)/.test(url.pathname);
  } catch {
    return false;
  }
}

function openExternal(rawUrl) {
  try {
    const url = new URL(rawUrl);
    if (url.protocol === "https:" || url.protocol === "http:" || url.protocol === "mailto:") {
      shell.openExternal(url.toString());
    }
  } catch {
    /* ignore malformed links */
  }
}

// ---- windows ------------------------------------------------------------------------------

function secureWebPreferences() {
  return {
    preload: path.join(__dirname, "preload.js"),
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    webSecurity: true,
    allowRunningInsecureContent: false,
    spellcheck: true,
    devTools: !app.isPackaged, // DevTools only in development builds
  };
}

function hardenContents(contents) {
  // Top-level navigation: the exam server, or https pages of a sign-in provider (SSO) that
  // redirect back to it. Anything else opens in the system browser.
  contents.on("will-navigate", (event, url) => {
    if (isAppUrl(url)) return;
    let parsed;
    try {
      parsed = new URL(url);
    } catch {
      event.preventDefault();
      return;
    }
    if (parsed.protocol !== "https:") {
      event.preventDefault();
      openExternal(url);
    }
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (isAppUrl(url)) {
      // Reports, certificates and the interview room open in an app window of their own.
      return {
        action: "allow",
        overrideBrowserWindowOptions: { width: 1100, height: 800, autoHideMenuBar: true, webPreferences: secureWebPreferences() },
      };
    }
    openExternal(url);
    return { action: "deny" };
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
}

function configureSession() {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((contents, permission, callback, details) => {
    const origin = safeOrigin((details && details.requestingUrl) || contents.getURL());
    callback(origin === serverOrigin() && ALLOWED_PERMISSIONS.has(permission));
  });
  ses.setPermissionCheckHandler((_contents, permission, requestingOrigin) => {
    return safeOrigin(requestingOrigin) === serverOrigin() && ALLOWED_PERMISSIONS.has(permission);
  });
  ses.setUserAgent(`${ses.getUserAgent()} ExamSentinelDesktop/${VERSION}`);
}

function windowTitle(pageTitle) {
  const base = pageTitle && pageTitle !== "ExamSentinel" ? `${pageTitle} - ExamSentinel` : "ExamSentinel";
  let suffix = `v${VERSION}`;
  if (update.status === "downloading") suffix += ` - downloading update ${Math.round(update.percent)}%`;
  if (update.status === "ready") suffix += ` - update ${update.version} ready`;
  return `${base} ${suffix}`;
}

function refreshTitle() {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.setTitle(windowTitle(mainWindow.webContents.getTitle()));
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 960,
    minHeight: 640,
    title: windowTitle(),
    show: false,
    backgroundColor: "#0f172a",
    icon: path.join(__dirname, "assets", "icon.png"),
    webPreferences: secureWebPreferences(),
  });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  // Keep the version visible in the title bar on every page.
  mainWindow.on("page-title-updated", (event, title) => {
    event.preventDefault();
    mainWindow.setTitle(windowTitle(title));
  });
  mainWindow.webContents.on("did-fail-load", (_event, code, description, url, isMainFrame) => {
    if (!isMainFrame || code === -3 /* aborted, e.g. a redirect */) return;
    log.warn("load failed", { code, description, url });
    if (code <= -200 && code > -300) return; // certificate errors are handled by the trust dialog
    showSetup(`Could not reach ${serverOrigin() || "the server"} (${description}). Is the server running? Check the address, or your network.`);
  });
  mainWindow.on("close", (event) => {
    if (!isInExam()) return;
    const choice = dialog.showMessageBoxSync(mainWindow, {
      type: "warning",
      buttons: ["Stay in the exam", "Close anyway"],
      defaultId: 0,
      cancelId: 0,
      title: "Exam in progress",
      message: "You are in an exam.",
      detail: "Your answers are saved as you go, but closing the app may be recorded by proctoring. Submit the exam before closing.",
    });
    if (choice === 0) event.preventDefault();
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
  if (serverOrigin()) mainWindow.loadURL(serverOrigin());
  else showSetup();
}

function showSetup(message = "") {
  if (!mainWindow) return;
  mainWindow.loadFile(path.join(__dirname, "setup.html"), {
    query: { message, current: settings.data.serverOrigin || DEFAULTS.serverOrigin || "" },
  });
}

function fromSetupPage(event) {
  return Boolean(event.senderFrame && event.senderFrame.url.startsWith("file:"));
}

ipcMain.handle("setup:save-server", async (event, input) => {
  if (!fromSetupPage(event)) return { ok: false, error: "Not allowed" };
  const checked = normalizeServerUrl(input);
  if (!checked.ok) return checked;
  const previous = settings.data.serverOrigin;
  if (checked.origin !== previous) {
    // A different server: drop the old server's cookies and cache.
    await session.defaultSession.clearStorageData();
  }
  settings.serverOrigin = checked.origin;
  // The camera switch for a local http server is read at start-up: restart to apply it.
  const needsRestart = checked.origin.startsWith("http://") && checked.origin !== previous;
  if (needsRestart && app.isPackaged) {
    app.relaunch();
    app.exit(0);
    return { ok: true };
  }
  mainWindow.loadURL(checked.origin);
  return { ok: true };
});

ipcMain.handle("desktop:info", () => ({
  version: VERSION,
  platform: process.platform,
  server: serverOrigin(),
  update: { status: update.status, version: update.version, percent: Math.round(update.percent) },
}));

ipcMain.handle("desktop:check-updates", (event) => {
  if (!fromSetupPage(event)) return false;
  checkForUpdates(true);
  return true;
});

// ---- campus server certificates -----------------------------------------------------------
// A campus server may use a certificate the computer does not trust (self-signed, or signed by
// a college authority not installed on this machine). The user may trust that one certificate,
// for that one server, after comparing its fingerprint with the one the administrator gives
// them. Any other certificate, or the same one on another address, is still refused.

const pendingTrust = new Map();

function askToTrust(origin, certificate) {
  const key = `${origin} ${certificate.fingerprint}`;
  if (!pendingTrust.has(key)) {
    const promise = dialog
      .showMessageBox(mainWindow, {
        type: "warning",
        buttons: ["Don't connect", "Trust this certificate"],
        defaultId: 0,
        cancelId: 0,
        title: "Unverified server certificate",
        message: `${new URL(origin).host} uses a certificate this computer does not trust.`,
        detail:
          `Issued to: ${certificate.subjectName}\nIssued by: ${certificate.issuerName}\n` +
          `Fingerprint: ${certificate.fingerprint}\n\n` +
          "Trust it only if your administrator gave you this exact fingerprint. Otherwise someone may be " +
          "pretending to be your server. You will be asked again if the certificate changes.",
      })
      .then(({ response }) => {
        const trusted = response === 1;
        if (trusted) settings.trustCertificate(origin, certificate.fingerprint);
        return trusted;
      })
      .finally(() => setTimeout(() => pendingTrust.delete(key), 1000));
    pendingTrust.set(key, promise);
  }
  return pendingTrust.get(key);
}

app.on("certificate-error", (event, _contents, url, error, certificate, callback) => {
  const origin = safeOrigin(url);
  if (!origin || origin !== serverOrigin() || !origin.startsWith("https://")) {
    callback(false); // only the configured server can ever be trusted this way
    return;
  }
  event.preventDefault();
  if (settings.isTrustedCertificate(origin, certificate.fingerprint)) {
    callback(true);
    return;
  }
  log.warn("untrusted certificate", { origin, error, fingerprint: certificate.fingerprint });
  askToTrust(origin, certificate).then((trusted) => {
    callback(trusted);
    if (trusted && mainWindow) mainWindow.loadURL(origin);
    else if (mainWindow) showSetup(`The certificate of ${new URL(origin).host} was not trusted (${error}).`);
  });
});

// ---- updates (GitHub releases) ------------------------------------------------------------

function setUpdate(changes) {
  Object.assign(update, changes);
  refreshTitle();
  buildMenu();
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.setProgressBar(update.status === "downloading" ? update.percent / 100 : -1);
  }
}

function setupAutoUpdates() {
  autoUpdater.autoDownload = false; // decided per update below (setting "Download updates automatically")
  autoUpdater.autoInstallOnAppQuit = true; // a downloaded update installs when the app closes
  autoUpdater.allowPrerelease = false; // only published (non pre-release) GitHub releases

  autoUpdater.on("checking-for-update", () => setUpdate({ status: "checking" }));
  autoUpdater.on("update-not-available", () => {
    setUpdate({ status: "latest", version: null });
    if (update.manual) {
      dialog.showMessageBox(mainWindow, { type: "info", message: `You have the latest version (${VERSION}).` });
    }
  });
  autoUpdater.on("error", (err) => {
    log.warn("updates: error", err == null ? "" : err.message || String(err));
    const wasManual = update.manual;
    setUpdate({ status: "error" });
    if (wasManual) {
      dialog.showMessageBox(mainWindow, {
        type: "warning",
        message: "Could not check for updates.",
        detail: "Check the internet connection. Details are in the log (Help > Open log folder).",
      });
    }
  });
  autoUpdater.on("update-available", async (info) => {
    setUpdate({ status: "available", version: info.version });
    if (settings.get("autoDownloadUpdates", true)) {
      downloadUpdate();
      return;
    }
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "info",
      buttons: ["Download", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Update available",
      message: `ExamSentinel ${info.version} is available (you have ${VERSION}).`,
      detail: "Download it now? It installs when you restart the app.",
    });
    if (response === 0) downloadUpdate();
  });
  autoUpdater.on("download-progress", (p) => setUpdate({ status: "downloading", percent: p.percent || 0 }));
  autoUpdater.on("update-downloaded", async (info) => {
    setUpdate({ status: "ready", version: info.version, percent: 100 });
    if (isInExam() || !mainWindow) return; // installs when the app closes
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "info",
      buttons: ["Restart and update", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Update ready",
      message: `ExamSentinel ${info.version} is ready to install.`,
      detail: "Restart now to update, or it will be installed the next time you close the app.",
    });
    if (response === 0) installUpdate();
  });

  if (!app.isPackaged) {
    log.info("updates: automatic checks are off in development");
    return;
  }
  checkForUpdates(false);
  setInterval(() => checkForUpdates(false), UPDATE_INTERVAL_MS);
}

function checkForUpdates(manual) {
  if (!app.isPackaged) {
    if (manual) dialog.showMessageBox(mainWindow, { message: `Version ${VERSION} (development). Updates are checked in installed builds only.` });
    return;
  }
  if (["checking", "downloading"].includes(update.status)) return;
  if (update.status === "ready") {
    installUpdate();
    return;
  }
  update.manual = manual;
  autoUpdater.checkForUpdates().catch(() => {
    /* reported by the "error" event */
  });
}

function downloadUpdate() {
  setUpdate({ status: "downloading", percent: 0 });
  autoUpdater.downloadUpdate().catch(() => {
    /* reported by the "error" event */
  });
}

function installUpdate() {
  if (isInExam()) {
    warnInExam();
    return;
  }
  autoUpdater.quitAndInstall();
}

function updateMenuItems() {
  const items = [{ label: `Version ${VERSION}`, enabled: false }];
  switch (update.status) {
    case "checking":
      items.push({ label: "Checking for updates…", enabled: false });
      break;
    case "available":
      items.push({ label: `Download update ${update.version}`, click: downloadUpdate });
      break;
    case "downloading":
      items.push({ label: `Downloading ${update.version || "update"}… ${Math.round(update.percent)}%`, enabled: false });
      break;
    case "ready":
      items.push({ label: `Restart and install ${update.version}`, click: installUpdate });
      break;
    default:
      items.push({ label: "Check for updates…", click: () => checkForUpdates(true) });
  }
  items.push({
    label: "Download updates automatically",
    type: "checkbox",
    checked: settings.get("autoDownloadUpdates", true),
    click: (item) => settings.set("autoDownloadUpdates", item.checked),
  });
  return items;
}

// ---- menu ---------------------------------------------------------------------------------

function buildMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac ? [{ role: "appMenu" }] : []),
    {
      label: "File",
      submenu: [
        { label: "Home", accelerator: "CmdOrCtrl+Shift+H", click: () => serverOrigin() && mainWindow && mainWindow.loadURL(serverOrigin()) },
        { label: "Change server…", click: () => (isInExam() ? warnInExam() : showSetup()) },
        {
          label: "Forget trusted certificates",
          enabled: settings.hasTrustedCertificates(),
          click: () => {
            settings.forgetCertificates();
            buildMenu();
          },
        },
        { type: "separator" },
        isMac ? { role: "close" } : { role: "quit" },
      ],
    },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [
        { role: "reload" },
        { type: "separator" },
        { role: "resetZoom" },
        { role: "zoomIn" },
        { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
        ...(app.isPackaged ? [] : [{ role: "toggleDevTools" }]),
      ],
    },
    {
      label: "Help",
      submenu: [
        ...updateMenuItems(),
        { type: "separator" },
        { label: "Release notes", click: () => openExternal("https://github.com/vishwa-10147/ExamSentiinel/releases") },
        { label: "Open log folder", click: () => shell.openPath(path.dirname(log.transports.file.getFile().path)) },
        {
          label: "About ExamSentinel",
          click: () =>
            dialog.showMessageBox(mainWindow, {
              type: "info",
              title: "About ExamSentinel",
              message: `ExamSentinel ${VERSION}`,
              detail: `Server: ${serverOrigin() || "not set"}\nElectron ${process.versions.electron} - Chromium ${process.versions.chrome}`,
            }),
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function warnInExam() {
  dialog.showMessageBox(mainWindow, { type: "info", message: "Finish and submit your exam first." });
}

// ---- lifecycle ----------------------------------------------------------------------------

app.on("second-instance", () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

app.on("web-contents-created", (_event, contents) => hardenContents(contents));

app.whenReady().then(() => {
  if (process.platform === "win32") app.setAppUserModelId("com.vishwa10147.examsentinel");
  configureSession();
  buildMenu();
  createWindow();
  setupAutoUpdates();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
