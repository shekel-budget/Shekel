// Which goal of a savings account a transfer is for (step#7072), on the transfer form and in
// the popup.  The markup, and every word, is templates/transfers/_goal_box_macros.html.
//
// The form draws a box for each account that has more than one goal, and the one of the account
// chosen is shown.  "Split it between goals" shows an amount for each goal.  Whatever is out of
// view is turned off with it, so it posts nothing and an amount left wrong in it stops no save.
//
// Listeners are on the document, so a popup swapped in needs no setup: the server draws its
// amounts shown or not, and the ones it hides are empty.
(function() {
  "use strict";

  function show(part, isShown) {
    part.classList.toggle("d-none", !isShown);
    part.disabled = !isShown;
  }

  function set(box) {
    const account = box.form.elements[box.dataset.onlyFor];
    if (account) show(box, account.value === box.dataset.accountId);
    const picked = box.querySelector("[data-goal-pick]").selectedOptions[0];
    show(box.querySelector("[data-goal-parts]"), picked.hasAttribute("data-splits"));
  }

  document.addEventListener("change", function(event) {
    const form = event.target.form;
    if (form) form.querySelectorAll("[data-goal-box]").forEach(set);
  });

  window.addEventListener("pageshow", function() {
    document.querySelectorAll("[data-goal-box]").forEach(set);
  });
})();
