// Passcode boxes have an "eye" button beside them (already in the page, hidden) that
// shows or hides the digits being typed. This script only turns the button on and flips
// the box between dots and digits: it reads nothing, sends nothing and keeps nothing.
// It never moves the box in the page, so typing is never interrupted when it loads.
// The digits go back to dots whenever the page is hidden, left or submitted.
// Without scripts the eye stays hidden and the box stays as dots.
(function () {
  "use strict";
  var SVG = "http://www.w3.org/2000/svg";
  var buttons = document.querySelectorAll("button[data-passcode-eye]");
  var hiders = [];

  function icon(slashed) {
    var svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "24");
    svg.setAttribute("height", "24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    var eye = document.createElementNS(SVG, "path");
    eye.setAttribute("d", "M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z");
    var pupil = document.createElementNS(SVG, "circle");
    pupil.setAttribute("cx", "12");
    pupil.setAttribute("cy", "12");
    pupil.setAttribute("r", "3");
    svg.appendChild(eye);
    svg.appendChild(pupil);
    if (slashed) {
      var line = document.createElementNS(SVG, "path");
      line.setAttribute("d", "M3 3l18 18");
      svg.appendChild(line);
    }
    return svg;
  }

  function setUp(button) {
    var box = document.getElementById(button.getAttribute("aria-controls"));
    if (!box) {
      return;
    }

    function show(visible) {
      if (box.type !== (visible ? "text" : "password")) {
        box.type = visible ? "text" : "password";
      }
      button.setAttribute("aria-pressed", visible ? "true" : "false");
      button.setAttribute("aria-label", visible ? "Hide passcode" : "Show passcode");
      button.replaceChildren(icon(visible));
    }

    button.addEventListener("click", function () {
      show(box.type === "password");
      box.focus();
    });
    if (box.form) {
      box.form.addEventListener("submit", function () {
        show(false);
      });
    }
    hiders.push(function () {
      show(false);
    });
    show(false);
    button.hidden = false;
  }

  Array.prototype.forEach.call(buttons, setUp);

  function hideAll() {
    hiders.forEach(function (hide) {
      hide();
    });
  }
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      hideAll();
    }
  });
  window.addEventListener("pagehide", hideAll);
})();
