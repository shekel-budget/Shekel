/**
 * Card page -- typing an amount in a statement warning picks "Another amount".
 *
 * Task plan#4562, from its browser drive: each warning's form
 * (accounts/_card_statements_due.html) asks for one choice, and an owner who
 * typed an amount and pressed "Plan this payment" was stopped by the browser at
 * the first radio, "The minimum", having picked none.  The amount box names
 * its own radio by id in ``data-picks-choice``, so typing in it picks that
 * radio; this script states no rule of its own.
 *
 * It listens on the document rather than on each box, because the warnings'
 * region is redrawn on ``balanceChanged`` (a true-up from the balance hero), and
 * a listener bound to a box the redraw replaced would be lost with it.  It
 * answers ``input`` alone, never focus: Tab passes through the box on its way
 * to the button, and must not move a choice the owner already made.  With
 * scripts off, the owner picks "Another amount" by hand, as before.
 */
(function () {
  "use strict";

  document.addEventListener("input", function (event) {
    var box = event.target;
    if (!(box instanceof HTMLElement) || !box.dataset.picksChoice) return;
    var radio = document.getElementById(box.dataset.picksChoice);
    if (radio) radio.checked = true;
  });
})();
