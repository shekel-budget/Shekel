/**
 * Recurring bill form -- what the Type picked decides: how the account box and the
 * question about a closed bank are worded, and whether the item can be one its owner
 * pays by hand.
 *
 * task#2931 (ruling#2926, ruling#3225): the box says which account
 * the bill is "Paid from", or for income "Paid into".  The server renders the
 * label for the type the form opens on, marks the income <option> with
 * ``data-pays-into`` and puts both wordings on each label as data attributes,
 * so this script only chooses between them as the Type changes -- it states
 * no rule of its own.  With scripts off, a label keeps the wording for the
 * type the page opened on.  A bill "comes out" when its bank opens and income
 * "comes in" (step#1253), worded the same way.
 *
 * Nobody pays income by hand, so its Type turns "I pay this myself" off
 * (step#7066): a disabled fieldset posts nothing, which saves it as no.
 */
(function () {
  var labels = document.querySelectorAll("[data-into-label]");
  var typeSelect = document.getElementById("transaction_type_id");
  if (!labels.length || !typeSelect) return;

  function paysInto() {
    var opt = typeSelect.options[typeSelect.selectedIndex];
    return opt ? opt.hasAttribute("data-pays-into") : false;
  }

  function followType() {
    var income = paysInto();
    labels.forEach(function(label) {
      label.textContent = income ? label.dataset.intoLabel : label.dataset.fromLabel;
    });
    // Not on the form of the money set aside for one-time expenses.
    var byHand = document.getElementById("paid-by-hand-setting");
    if (!byHand) return;
    byHand.disabled = income;
    byHand.classList.toggle("d-none", income);
  }

  typeSelect.addEventListener("change", followType);
  // Not as the script runs: the browser's Back puts the Type picked back later,
  // so a label chosen earlier would read "Paid from" beside Income.
  window.addEventListener("pageshow", followType);
})();
