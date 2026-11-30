"use strict";
(function () {
  const params = new URLSearchParams(window.location.search);
  const form = document.getElementById("form");
  const input = document.getElementById("address");
  const button = document.getElementById("connect");
  const message = document.getElementById("message");

  function show(text) {
    message.textContent = text;
    message.hidden = !text;
  }

  const version = document.getElementById("version");
  const updates = document.getElementById("updates");

  input.value = params.get("current") || "";
  window.examsentinelDesktop.info().then((info) => {
    let text = `ExamSentinel ${info.version}`;
    if (info.update.status === "downloading") text += ` · downloading ${info.update.version || "update"} (${info.update.percent}%)`;
    if (info.update.status === "ready") text += ` · ${info.update.version} ready — restart to install`;
    version.textContent = text;
  });
  updates.addEventListener("click", () => window.examsentinelSetup.checkForUpdates());
  document.getElementById("local").addEventListener("click", () => {
    input.value = "http://localhost:3000";
    form.requestSubmit();
  });
  show(params.get("message") || "");
  input.focus();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    button.textContent = "Connecting…";
    try {
      const result = await window.examsentinelSetup.saveServer(input.value);
      if (!result.ok) show(result.error);
    } catch (err) {
      show("Something went wrong. Please try again.");
    } finally {
      button.disabled = false;
      button.textContent = "Connect";
    }
  });
})();
