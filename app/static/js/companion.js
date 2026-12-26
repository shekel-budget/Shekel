/**
 * Companion view -- post-action page reload trigger.
 *
 * The entries endpoints return an HX-Trigger header of "balanceChanged"
 * when entries are created, updated, or deleted.  Only the purchase list
 * is swapped by that answer, so the listener below reloads the page and the
 * card shows its new total and progress.
 *
 * Mark Paid is not among them: its answer is the whole card, swapped in
 * place, and it sends a companion no event (step#4866).
 *
 * This page does NOT register its own "gridRefresh" handler: app.js (loaded
 * on every authenticated page, including this one) already binds a global
 * document.body "gridRefresh" -> reload listener, so a second copy here
 * would only double the reload (JS-11).  "balanceChanged" has no global
 * handler, so it lives here.
 */
document.body.addEventListener("balanceChanged", function () {
    window.location.reload();
});
