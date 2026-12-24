// What happens to money left over in an expense (step#6530): the three things
// its controls do in the page.  The markup is templates/_leftover_macros.html.
//
// Listeners are on the document, so a form swapped in by HTMX needs no setup.
(function() {
  "use strict";

  // Income has no money left over, so its Type turns the control off: a
  // disabled fieldset posts nothing and is never asked for.  A form with no
  // Type to change (an empty cell's, an item's card) is left as it was drawn.
  function syncType(form) {
    var type = form.elements.namedItem("transaction_type_id");
    if (!type || type.tagName !== "SELECT") return;
    form.querySelectorAll("[data-leftover-setting]").forEach(function(set) {
      var isExpense = type.value === set.dataset.expenseTypeId;
      set.disabled = !isExpense;
      set.classList.toggle("d-none", !isExpense);
    });
  }

  // The line under a dropdown says what the picked answer does.
  function syncWords(form) {
    form.querySelectorAll("[data-leftover-setting] select").forEach(function(select) {
      var says = select.closest("[data-leftover-setting]")
        .querySelector("[data-leftover-says]");
      var picked = select.selectedOptions[0];
      if (says && picked) says.textContent = picked.dataset.says;
    });
  }

  // "Starting with" is asked once an answer other than this paycheck's is
  // picked, or always where a later change is already set.  Turned off, its
  // select posts nothing and the answer starts with this paycheck.
  function syncStart(form) {
    form.querySelectorAll("[data-leftover-start]").forEach(function(start) {
      var picked = start.closest("[data-leftover-setting]")
        .querySelector("input[type=radio]:checked");
      var asked = "always" in start.dataset
        || (picked !== null && picked.value !== start.dataset.inForce);
      start.querySelector("select").disabled = !asked;
      start.classList.toggle("d-none", !asked);
    });
  }

  function sync(form) {
    syncType(form);
    syncWords(form);
    syncStart(form);
  }

  // In the capture phase, so the control is on or off before the recurring
  // form's own listener reads it for the preview.
  document.addEventListener("change", function(event) {
    var form = event.target.form;
    if (form && form.querySelector("[data-leftover-setting]")) sync(form);
  }, true);

  // A reset puts the values back after its event, so read them after it.
  document.addEventListener("reset", function(event) {
    var form = event.target;
    setTimeout(function() { sync(form); }, 0);
  });

  // A browser may put a Type picked earlier back into a reloaded page.
  document.querySelectorAll("[data-leftover-setting]").forEach(function(set) {
    if (set.form) sync(set.form);
  });
})();
