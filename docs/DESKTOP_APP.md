# ExamSentinel desktop app

The desktop app (`desktop/`) opens your college's ExamSentinel server in its own window. It is
the same website, so **every account works in both**: sign in with the same email and password
(or SSO) as in the browser, and exams, practice, results and contests are shared.

What the app adds:

- its own window and taskbar icon, with no browser tabs or extensions in the way;
- camera and microphone access for your ExamSentinel server only (proctoring, interviews);
  every other permission is refused;
- a warning before closing the window during an exam;
- the **version number** in the title bar, on the connect screen and in **Help**;
- **updates**: the app checks GitHub releases at start-up and every 4 hours. **Help** shows
  *Check for updates…*, *Download update*, a download percentage, then *Restart and install*.
  You choose whether updates download automatically (*Help → Download updates automatically*);
  a downloaded update installs when you close the app — never in the middle of an exam;
- support for a campus server or laptop on the local network: camera access over
  `http://<address>`, and trusting a campus server's own certificate.

It runs on Windows 10/11 (64-bit), macOS 12+ and Ubuntu 20.04+ / Debian-based Linux.

## Contents

- [Install on Windows](#install-on-windows)
- [Install on Ubuntu / Linux](#install-on-ubuntu--linux)
- [Install on macOS](#install-on-macos)
- [First start: connect to your server](#first-start-connect-to-your-server)
- [Your laptop as the server (now)](#your-laptop-as-the-server-now)
- [Where the data lives: laptop now, college database later](#where-the-data-lives-laptop-now-college-database-later)
- [College labs and the campus server](#college-labs-and-the-campus-server)
- [Updates](#updates)
- [Publishing a new version (maintainers)](#publishing-a-new-version-maintainers)
- [Building from source](#building-from-source)
- [Troubleshooting](#troubleshooting)

## Install on Windows

1. Open the [latest release](https://github.com/vishwa-10147/ExamSentiinel/releases/latest)
   and download `ExamSentinel-Setup-<version>.exe`.
2. Run it. Windows SmartScreen may show "Windows protected your PC" because the installer is
   not code-signed: choose **More info → Run anyway**.
3. Choose "for me only" (no administrator rights needed) or "for all users", and finish.
   A desktop shortcut and a Start-menu entry named **ExamSentinel** are created.

Uninstall from **Settings → Apps → ExamSentinel**.

## Install on Ubuntu / Linux

Download from the [latest release](https://github.com/vishwa-10147/ExamSentiinel/releases/latest).

**AppImage (recommended — updates itself):**

```bash
chmod +x ExamSentinel-<version>-x86_64.AppImage
./ExamSentinel-<version>-x86_64.AppImage
```

On Ubuntu 22.04 and later, AppImages need FUSE 2 once: `sudo apt install libfuse2`
(on 24.04: `sudo apt install libfuse2t64`). Keep the file somewhere permanent such as
`~/Applications/` — updates replace it in place.

**.deb package (system-wide, for lab machines):**

```bash
sudo apt install ./ExamSentinel-<version>-amd64.deb
```

It appears in the applications menu as **ExamSentinel**. The .deb build also updates itself
(it asks for the administrator password to install); on lab machines you can instead
re-run the command above with each new release.

## Install on macOS

Download `ExamSentinel-<version>-arm64.dmg` (Apple Silicon) or `-x64.dmg` (Intel), open it and
drag ExamSentinel to Applications. Unsigned builds are blocked the first time: right-click the
app → **Open** → **Open**. Allow the camera when macOS asks. Automatic updates on macOS need a
signed build (see [publishing](#publishing-a-new-version-maintainers)); without one, download
new versions by hand.

## First start: connect to your server

The first time, the app asks for your **server address** — the address you use for
ExamSentinel in a browser, for example `exams.yourcollege.edu` (https is added for you).

- Internet servers must use **https://**.
- A campus server on the local network may use plain `http://` by IP address or a `.local` /
  `.lan` name (`http://192.168.1.20`) — but the browser camera requires https, so proctored
  exams still need https (see below).

On the computer that runs ExamSentinel itself, click **This computer** (`http://localhost:3000`).

Change it later with **File → Change server…**. Switching servers signs you out of the old one.
If your college sets a default address when building the app, this screen is skipped.

## Your laptop as the server (now)

Until the college server exists, your laptop runs everything: the API, the website and the
database (a SQLite file, `backend/examsentinel_dev.db`).

- **Only this laptop:** run `start-local.cmd`, then in the app click **This computer**.
- **Other computers on the same Wi-Fi/LAN too:** run `start-local.cmd stop`, then
  `start-local.cmd lan`. It prints the laptop's address, for example `http://192.168.1.20:3000`.
  Enter that address in the app on every computer **including the laptop** (not `localhost`,
  or sign-in cookies will not match). If others cannot connect, allow the ports once in an
  Administrator prompt:

  ```bat
  netsh advfirewall firewall add rule name="ExamSentinel" dir=in action=allow protocol=TCP localport=3000,8000 profile=private
  ```

  The camera works in the desktop app over this plain-http local address (browsers block it
  there). The laptop must stay on and awake during exams, and its address can change when it
  reconnects to Wi-Fi — check it each time, or reserve it in the router.

This is a development setup (debug mode, demo accounts): fine for trials, not for real exams.

## Where the data lives: laptop now, college database later

The desktop app never connects to the database itself — and must not: database passwords would
then sit on every student's computer. It talks to the ExamSentinel **server**, and the server
talks to the database. Moving to the college database therefore changes only the server:

| | Now (your laptop) | Later (college) |
|---|---|---|
| Server | `start-local.cmd` / `start-local.cmd lan` | campus server (`deploy/campus/setup.sh`) or AWS |
| Database | SQLite file `backend/examsentinel_dev.db` | PostgreSQL: `DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@DB-HOST:5432/examsentinel` |
| Schema | created automatically on start-up | `alembic upgrade head` (the backend image runs `migrate`) |
| App address | `http://localhost:3000` or `http://<laptop-IP>:3000` | `https://exam.college.edu` |

When the college server is ready: deploy it (`docs/DEPLOYMENT.md`), point its `DATABASE_URL` at
the college PostgreSQL, then either tell users **File → Change server…**, or set the
`EXAMSENTINEL_SERVER_URL` variable (below) and publish a release so every app opens the new
server. Accounts and results created on the laptop's SQLite file do not move automatically.

## College labs and the campus server

For a college that runs ExamSentinel on its own server (`deploy/campus/`):

1. **Give the server a trusted HTTPS certificate** (`deploy/campus/README.md`, "HTTPS
   certificate"). If a machine does not trust it (the temporary self-signed certificate, or a
   college authority not installed there), the app shows the certificate's fingerprint and
   offers **Trust this certificate** — for that server only; it asks again if the certificate
   changes, and **File → Forget trusted certificates** undoes it. Compare the fingerprint with
   the one on the server (`openssl x509 -in deploy/campus/certs/fullchain.pem -noout -fingerprint -sha256`).
   Browsers still warn, so for lab-wide use install the college CA certificate once instead:
   - Windows: `certutil -addstore -f Root college-ca.crt` (administrator prompt), or Group Policy;
   - Ubuntu: `sudo cp college-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`.
     Electron on Linux reads the NSS store too: `certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n college-ca -i college-ca.crt`
     (package `libnss3-tools`).
2. **Pre-fill the server address** so students never type it: in GitHub, *Settings → Secrets and
   variables → Actions → Variables*, add `EXAMSENTINEL_SERVER_URL` = `https://exam.college.edu`,
   then publish a release. Every installer from then on opens your server directly.
3. **Install on every lab machine silently:**
   - Windows (all users, no questions): `ExamSentinel-Setup-<version>.exe /S /allusers`
   - Ubuntu: `sudo apt install -y ./ExamSentinel-<version>-amd64.deb`
4. **Offline labs:** the app works on a network without internet access as long as it reaches
   the campus server. It simply cannot check for updates; install new versions from a USB
   stick or a shared folder with the same commands.

The desktop app only *displays* ExamSentinel; the server itself is still deployed with
`deploy/campus/setup.sh` (see `docs/DEPLOYMENT.md`).

## Updates

- The app checks the GitHub releases of `vishwa-10147/ExamSentiinel` at start-up and every
  4 hours. The **Help** menu shows the installed version and the update state:
  *Check for updates…* → *Download update X* (when automatic download is off) →
  *Downloading X… 45%* (also in the title bar and taskbar) → *Restart and install X*.
  Not restarting is fine: the update installs the next time the app is closed, never during an exam.
- **Help → Download updates automatically** is on by default; turn it off to be asked first.
- **Help → Release notes** opens the GitHub releases page; **Help → Open log folder** shows the
  update log (`main.log`).
- Updates need the repository's releases to be **public**. For a private repository the app
  cannot download them; distribute installers by hand instead.

## Publishing a new version (maintainers)

1. Set `"version"` in `desktop/package.json` to the new number, higher than the last one
   (`cd desktop && npm version 2.0.2 --no-git-tag-version`).
2. Commit and push to `main`.

That's all. The **Desktop app release** workflow (`.github/workflows/desktop-release.yml`) sees
a version without a published release, creates the draft `desktop-v2.0.2`, builds the Windows,
macOS and Linux installers into it, checks the update files (`latest.yml`, `latest-mac.yml`,
`latest-linux.yml`) are attached, then publishes it as **Latest** and creates the tag. Installed
apps pick it up within 4 hours, or at once with **Help → Check for updates…**. Pushing a tag
`desktop-v2.0.2` by hand does the same.

Rules:

- Pushing desktop changes to `main` without changing the version only builds (no release).
- Versions only go up (2.0.1 → 2.0.2 → 2.1.0); the app never installs an older version.
- **Only desktop versions are published as GitHub Releases in this repository.** The apps
  update from the release marked *Latest*; a release for the website would hide the desktop
  update. Mark website versions with a plain tag (`git tag v1.1.0`), not a Release.
- If a build fails, the release stays an unpublished draft and no app updates. Fix the problem
  and push again: the next run uploads to the same draft and publishes it.

Optional code signing removes the SmartScreen / Gatekeeper warnings and is required for macOS
auto-update. Add repository secrets `CSC_LINK` (the .p12/.pfx certificate, base64-encoded) and
`CSC_KEY_PASSWORD`; for macOS notarization also `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD` and
`APPLE_TEAM_ID`. Without them the installers are unsigned (see the electron-builder
documentation on code signing).

## Building from source

Needs Node.js 20 or 22.

```bash
cd desktop
npm ci
npm start                # run against a server, with DevTools available
npm run check            # syntax check and unit tests
npm run dist:win         # or dist:linux / dist:mac — installers in desktop/dist/
```

Windows installers are best built on Windows, macOS ones on a Mac (the release workflow does
this for you).

## Troubleshooting

| Problem | What to do |
|---|---|
| "Could not reach …" on start | Check the network and the address (**File → Change server…**). Open the same address in a browser to compare. |
| Certificate error / blank page on a campus server | The server still uses the temporary self-signed certificate, or the lab machine does not trust the college CA — see [College labs](#college-labs-and-the-campus-server). |
| Camera not working | The server must be https with a trusted certificate. On macOS: *System Settings → Privacy & Security → Camera* → enable ExamSentinel. On Windows: *Settings → Privacy → Camera* → allow desktop apps. |
| "Logged in from another browser/session" | ExamSentinel allows one active sign-in per account; signing in on the app signs out the browser and vice versa. |
| AppImage does not start on Ubuntu | `sudo apt install libfuse2` (22.04) or `libfuse2t64` (24.04). |
| Updates never arrive | **Help → Check for updates…**, then read `main.log` from **Help → Open log folder**. The machine needs to reach `github.com`, and releases must be public. |

---

[Back to README](../README.md) · [Documentation index](README.md)
