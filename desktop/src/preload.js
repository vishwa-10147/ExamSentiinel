"use strict";
// Runs in every page of the app window. The exam site gets only read-only facts about the
// desktop app (so it could show "Desktop app 1.2.0"); no Node or Electron APIs reach it.
// The local "connect to your server" page (a file:// page) also gets saveServer.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("examsentinelDesktop", {
  isDesktop: true,
  info: () => ipcRenderer.invoke("desktop:info"),
});

if (window.location.protocol === "file:") {
  contextBridge.exposeInMainWorld("examsentinelSetup", {
    saveServer: (address) => ipcRenderer.invoke("setup:save-server", String(address || "")),
    checkForUpdates: () => ipcRenderer.invoke("desktop:check-updates"),
  });
}
