// The form of "Can I afford it?" (step#7085).  Its line about Unplanned money is said of the day
// and the account picked, so the page asks for it again when either changes (hx-trigger on the
// line).  The browser's Back puts back what was picked with no event, over the line of the page
// as it was sent, so at `pageshow` a box that holds something else asks again too (step#4991).
(function() {
  "use strict";

  const day = document.getElementById("day");
  const account = document.getElementById("account_id");
  if (!day || !account) return;

  window.addEventListener("pageshow", function() {
    const drawn = account.querySelector("option[selected]");
    if (day.value !== day.defaultValue || (drawn && account.value !== drawn.value)) {
      day.dispatchEvent(new Event("change"));
    }
  });
})();
