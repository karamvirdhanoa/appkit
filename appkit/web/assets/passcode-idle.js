// The idle cover (ADR-004, FR2.9). Loaded only on journal pages of a person with a
// passcode (data-passcode-lock="on").
//
// After 2 minutes with no tap, key or scroll, the page goes to the passcode screen,
// which takes the journal text off the screen. When the tab comes back, it asks the
// server whether the session is still unlocked; that check doesn't refresh the
// server's clock, so a tab left open can't keep itself unlocked. The server stays
// the authority: it refuses journal requests once the session is locked (FR2.8).
//
// Nothing is stored on the phone: no timer state, no passcode, no marker. An unsaved
// draft is kept as before by the phone script and is not shown on the passcode
// screen (FR8.2).
(function () {
  "use strict";
  var body = document.body;
  if (!body || body.dataset.passcodeLock !== "on") { return; }

  var AWAY_MS = 2 * 60 * 1000;
  var CHECK_LIMIT_MS = 8000;
  var CANT_CHECK = "Locked. Can't check your passcode right now.";
  var lastUse = Date.now();
  var timer = null;
  var covered = false;

  function toPasscodeScreen() {
    covered = true;
    window.location.replace("/passcode?next=" + encodeURIComponent(window.location.pathname));
  }

  // Shown only when the server can't be asked (FR8.1): the journal is hidden and inert.
  function cover(text) {
    covered = true;
    var main = document.getElementById("main");
    if (main) { main.hidden = true; main.inert = true; }
    var box = document.querySelector("[data-lock-cover]");
    if (!box) {
      box = document.createElement("div");
      box.className = "lock-cover";
      box.setAttribute("data-lock-cover", "");
      box.setAttribute("data-testid", "lock-cover");
      var message = document.createElement("p");
      message.setAttribute("role", "alert");
      message.setAttribute("data-testid", "lock-cover-message");
      var retry = document.createElement("button");
      retry.type = "button";
      retry.className = "main-button tap-target";
      retry.textContent = "Try again";
      retry.setAttribute("data-testid", "lock-cover-retry-button");
      retry.addEventListener("click", check);
      box.appendChild(message);
      box.appendChild(retry);
      body.appendChild(box);
    }
    box.querySelector("[role=alert]").textContent = text;
  }

  function check() {
    var giveUp = new AbortController();
    var limit = setTimeout(function () { giveUp.abort(); }, CHECK_LIMIT_MS);
    fetch("/passcode/status", {
      headers: { "__APPKIT_SCRIPT_HEADER__": "1" }, credentials: "same-origin", redirect: "manual",
      signal: giveUp.signal
    }).then(function (response) {
      if (response.status === 401) { window.location.replace("/sign-in"); return null; }
      if (response.status !== 200) { throw new Error("no answer"); }
      return response.json().then(function (reply) {
        if (!reply || reply.locked !== false) { toPasscodeScreen(); return; }
        covered = false;
        var main = document.getElementById("main");
        var box = document.querySelector("[data-lock-cover]");
        if (box) { box.remove(); }
        if (main) { main.hidden = false; main.inert = false; }
        used();
      });
    }).catch(function () { cover(CANT_CHECK); })
      .then(function () { clearTimeout(limit); });
  }

  function restart() {
    clearTimeout(timer);
    timer = setTimeout(toPasscodeScreen, AWAY_MS);
  }
  function used() {
    if (covered) { return; }
    lastUse = Date.now();
    restart();
  }

  ["pointerdown", "keydown", "input", "scroll", "touchstart"].forEach(function (name) {
    document.addEventListener(name, used, { capture: true, passive: true });
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible" || covered) { return; }
    // Timers may not run while a tab is in the background, so measure the gap here.
    if (Date.now() - lastUse >= AWAY_MS) { toPasscodeScreen(); } else { check(); }
  });
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) { check(); }
  });
  restart();
}());
