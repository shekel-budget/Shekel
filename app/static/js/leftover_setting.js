// What happens to money left over in an expense (step#6530): the two things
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

  function sync(form) {
    syncType(form);
    syncWords(form);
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
