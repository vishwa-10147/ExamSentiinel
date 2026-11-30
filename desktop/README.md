# ExamSentinel desktop app

Electron app that opens your ExamSentinel server in its own window: same accounts as the
website, camera access for that server only, and automatic updates from GitHub releases.

```bash
npm ci
npm start          # development run
npm run check      # syntax + unit tests
npm run dist:win   # installers in dist/ (dist:linux, dist:mac)
```

Install guide, lab deployment and releasing: [docs/DESKTOP_APP.md](../docs/DESKTOP_APP.md).

| File | Purpose |
|---|---|
| `src/main.js` | window, navigation and permission rules, menu, auto-update |
| `src/config.js` | server address rules and saved settings |
| `src/preload.js` | the only bridge to pages (read-only app info; setup page saves the address) |
| `src/setup.html` | "connect to your server" screen |
| `src/defaults.json` | default server address (filled in by the release workflow) |
