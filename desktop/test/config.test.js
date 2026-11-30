"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { Settings, normalizeServerUrl } = require("../src/config");

test("https addresses are accepted and reduced to their origin", () => {
  assert.deepStrictEqual(normalizeServerUrl("https://exams.college.edu/candidate/dashboard"), { ok: true, origin: "https://exams.college.edu" });
  assert.deepStrictEqual(normalizeServerUrl("  exams.college.edu  "), { ok: true, origin: "https://exams.college.edu" });
});

test("plain http only for this computer or the campus network", () => {
  for (const ok of ["http://localhost:3000", "http://127.0.0.1", "http://192.168.1.20", "http://10.0.0.5:8080", "http://172.20.1.1", "http://exams.lan", "http://server.local"]) {
    assert.strictEqual(normalizeServerUrl(ok).ok, true, ok);
  }
  for (const bad of ["http://exams.college.edu", "http://8.8.8.8", "http://172.32.0.1", "http://192.169.0.1"]) {
    assert.strictEqual(normalizeServerUrl(bad).ok, false, bad);
  }
});

test("other schemes, credentials and junk are refused", () => {
  for (const bad of ["", "javascript:alert(1)", "file:///etc/passwd", "ftp://exams.college.edu", "https://user:pw@exams.college.edu", "https://"]) {
    assert.strictEqual(normalizeServerUrl(bad).ok, false, bad);
  }
});

test("settings persist, and an invalid stored address is ignored", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "es-settings-"));
  const s = new Settings(dir, { serverOrigin: "https://default.example.edu" });
  assert.strictEqual(s.serverOrigin, "https://default.example.edu");
  s.serverOrigin = "https://exams.college.edu";
  assert.strictEqual(new Settings(dir).serverOrigin, "https://exams.college.edu");
  fs.writeFileSync(path.join(dir, "settings.json"), JSON.stringify({ serverOrigin: "http://evil.example.com" }));
  assert.strictEqual(new Settings(dir).serverOrigin, "");
});

test("a trusted certificate applies only to its server and its exact fingerprint", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "es-certs-"));
  const s = new Settings(dir);
  assert.strictEqual(s.hasTrustedCertificates(), false);
  s.trustCertificate("https://exam.college.edu", "sha256/AAA=");
  const again = new Settings(dir);
  assert.strictEqual(again.isTrustedCertificate("https://exam.college.edu", "sha256/AAA="), true);
  assert.strictEqual(again.isTrustedCertificate("https://exam.college.edu", "sha256/BBB="), false);
  assert.strictEqual(again.isTrustedCertificate("https://other.college.edu", "sha256/AAA="), false);
  assert.strictEqual(again.isTrustedCertificate("https://exam.college.edu", undefined), false);
  again.forgetCertificates();
  assert.strictEqual(new Settings(dir).isTrustedCertificate("https://exam.college.edu", "sha256/AAA="), false);
});
