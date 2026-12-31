/**
 * Whether a recurring form asks which way a closed bank sends its item (step#1253).
 *
 * "If the bank is closed that day, it comes out" is asked while a closed bank would move
 * the item (ruling#7744): not on a card or into one, not for an envelope, and not for one
 * due when a paycheck begins.  Each of those is the server's to say, on the choice picked:
 * ``data-is-a-card`` on an account, ``data-is-an-envelope`` on an answer for money left
 * over, and the cadence's own ``dated_by_a_payday``.  This file reads them and states no
 * rule.
 *
 * Not asked, the question is hidden AND turned off: a hidden control still posts, and one
 * that posts nothing leaves the stored answer as it was.
 */
// biome-ignore lint/correctness/noUnusedVariables: recurrence_form.js calls it; biome parses each file as a module and cannot see the cross-<script> usage.
function closedDayChoice() {
  var field = document.getElementById('field-closed-day');
  var choice = document.getElementById('business_day_before');
  // Where the money goes to, on the transfer form; a transfer never leaves a card.
  var account = document.getElementById('to_account_id') ||
    document.getElementById('account_id');

  function isOnACard() {
    var picked = account.options[account.selectedIndex];
    return picked !== undefined && picked.hasAttribute('data-is-a-card');
  }

  // Off with its fieldset on income, whose answers then say nothing.
  function isAnEnvelope() {
    return document.querySelector('input[data-is-an-envelope]:checked:enabled') !== null;
  }

  // Ask, or do not.  ``hasItsOwnDay`` is whether the cadence picked dates its item on a
  // day of its own rather than by a payday, ``false`` while none is picked.
  return function(hasItsOwnDay) {
    var asked = hasItsOwnDay && !isOnACard() && !isAnEnvelope();
    choice.disabled = !asked;
    field.classList.toggle('d-none', !asked);
  };
}
