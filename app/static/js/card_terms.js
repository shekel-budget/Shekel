/**
 * Shekel Budget App -- a card page's Card terms box: open its form when a
 * version's form arrives.
 *
 * The Card terms box is a summary whose Edit button opens the forms
 * (accounts/_card_terms.html, ruling#5674), a Bootstrap collapse
 * (#card-terms-edit).  Each version in the Terms history has an Edit button
 * that swaps the form filled from that version (card.edit_terms) over
 * #card-terms-form, which sits inside that folded panel: without this the
 * swap would land out of sight.  So once the new form has settled, the panel
 * holding it is opened, and the form is scrolled into view, its "Editing the
 * terms from ..." line first.
 *
 * afterSettle, not afterSwap: base.html settles the class attribute, so a
 * "show" set at afterSwap would be put back ~20 ms later (app.js's raise
 * form, the precedent).  The settled element is the new form itself
 * (htmx 2 dispatches afterSettle on each settled element).
 *
 * Computes nothing: it only opens and scrolls.
 */

(function () {
  "use strict";

  var FORM_ID = "card-terms-form";

  document.body.addEventListener("htmx:afterSettle", function (event) {
    var settled = event.target;
    if (!settled || settled.id !== FORM_ID) return;
    var panel = settled.closest(".collapse");
    var reveal = function () { settled.scrollIntoView({ block: "start" }); };
    if (!panel || panel.classList.contains("show")
        || typeof bootstrap === "undefined" || !bootstrap.Collapse) {
      reveal();
      return;
    }
    // Scroll once the panel has finished opening, so the form's top is
    // where the scroll lands rather than a height still animating.
    panel.addEventListener("shown.bs.collapse", reveal, { once: true });
    bootstrap.Collapse.getOrCreateInstance(panel, { toggle: false }).show();
  });
})();
