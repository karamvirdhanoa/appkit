// S3d: "Copy link" copies the invite link shown once on this page. It reads the
// link from the page only, sends nothing anywhere and keeps nothing.
// If the browser doesn't allow copying, the button says so and the link is
// selected, so it can be copied by hand (mockups.md, default).
(function () {
  "use strict";
  var button = document.querySelector("[data-copy-link]");
  var box = document.getElementById("invite-link-box");
  var status = document.getElementById("invite-link-status");
  if (!button || !box || !status) {
    return;
  }
  button.hidden = false;

  function selectByHand() {
    box.focus();
    box.select();
    button.textContent = "Select the link above and copy it";
  }

  button.addEventListener("click", function () {
    if (!navigator.clipboard || !navigator.clipboard.writeText) {
      selectByHand();
      return;
    }
    navigator.clipboard.writeText(box.value).then(
      function () {
        status.textContent = "Copied";
      },
      selectByHand
    );
  });
})();
