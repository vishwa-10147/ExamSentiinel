"use strict";
// Where the desktop app finds the ExamSentinel server, and the rules for a valid address.
// Kept free of Electron imports so it can be unit-tested with plain Node (test/config.test.js).

const fs = require("fs");
const path = require("path");

// Plain http is accepted only for addresses that never leave the machine or the campus LAN
// (a college server reached by IP or a .local / .lan name). Everything else must use https,
// because the session cookies would otherwise travel in the clear.
function isPrivateHost(hostname) {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (h === "localhost" || h === "::1" || h.endsWith(".localhost")) return true;
  if (h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".internal") || h.endsWith(".home.arpa")) return true;
  const m = h.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  return a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

/** Returns { ok: true, origin } or { ok: false, error } for an address the user typed. */
function normalizeServerUrl(input) {
  let text = String(input || "").trim();
  if (!text) return { ok: false, error: "Enter the address of your ExamSentinel server." };
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = `https://${text}`;
  let url;
  try {
    url = new URL(text);
  } catch {
    return { ok: false, error: "That does not look like a web address." };
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return { ok: false, error: "Only http and https addresses are supported." };
  }
  if (url.username || url.password) {
    return { ok: false, error: "Do not put a user name or password in the address." };
  }
  if (url.protocol === "http:" && !isPrivateHost(url.hostname)) {
    return { ok: false, error: "Use https:// for servers on the internet. Plain http:// is allowed only on a campus network or this computer." };
  }
  return { ok: true, origin: url.origin };
}

class Settings {
  constructor(dir, defaults = {}) {
    this.file = path.join(dir, "settings.json");
    this.defaults = defaults;
    this.data = {};
    try {
      this.data = JSON.parse(fs.readFileSync(this.file, "utf8")) || {};
    } catch {
      this.data = {};
    }
  }

  get serverOrigin() {
    const candidate = this.data.serverOrigin || this.defaults.serverOrigin || "";
    const checked = normalizeServerUrl(candidate);
    return checked.ok ? checked.origin : "";
  }

  set serverOrigin(origin) {
    this.data.serverOrigin = origin;
    this.save();
  }

  clearServer() {
    delete this.data.serverOrigin;
    this.save();
  }

  // Certificates the user chose to trust, per server origin: { "https://host": "sha256/..." }.
  // One certificate per server; a new one has to be trusted again.
  trustCertificate(origin, fingerprint) {
    this.data.trustedCertificates = { ...(this.data.trustedCertificates || {}), [origin]: fingerprint };
    this.save();
  }

  isTrustedCertificate(origin, fingerprint) {
    const trusted = (this.data.trustedCertificates || {})[origin];
    return typeof trusted === "string" && trusted.length > 0 && trusted === fingerprint;
  }

  hasTrustedCertificates() {
    return Object.keys(this.data.trustedCertificates || {}).length > 0;
  }

  forgetCertificates() {
    delete this.data.trustedCertificates;
    this.save();
  }

  get(key, fallback) {
    return key in this.data ? this.data[key] : fallback;
  }

  set(key, value) {
    this.data[key] = value;
    this.save();
  }

  save() {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = `${this.file}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 2));
    fs.renameSync(tmp, this.file);
  }
}

module.exports = { Settings, normalizeServerUrl, isPrivateHost };
