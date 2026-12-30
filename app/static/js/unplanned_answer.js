// The line of words on a one-time expense that says whether it comes out of the money set
// aside for them (ruling#7574, step#6129).  Its Change opens the three answers, and a pick
// folds them back to the line, which then says the one picked.  The markup, and every word,
// is templates/grid/_unplanned_answer.html.
//
// Listeners are on the document, so a popup swapped in needs no setup.  Nothing is put right
// at `pageshow`: a popup is gone after the browser's Back, and the Add Transaction window
// asks for its line again each time it opens.
(function() {
  "use strict";

  function open(box, isOpen) {
    box.querySelector("[data-answer-words]").classList.toggle("d-none", isOpen);
    box.querySelector("[data-answer-choices]").classList.toggle("d-none", !isOpen);
  }

  document.addEventListener("click", function(event) {
    const change = event.target.closest("[data-answer-change]");
    if (change) {
      const box = change.closest("[data-unplanned-answer]");
      open(box, true);
      box.querySelector("[data-answer-choices] input:checked").focus();
      return;
    }
    // A pointer's press is a pick, on the answer already picked too.  An arrow key moves
    // through the answers and the browser calls each step a click, counted 0: those stay
    // open until Tab leaves them, below.
    const row = event.target.closest("[data-answer-choices] label");
    if (!row || event.detail === 0) return;
    // After the click has done its work, which is to pick the answer.
    setTimeout(function() {
      const box = row.closest("[data-unplanned-answer]");
      open(box, false);
      box.querySelector("[data-answer-change]").focus();
    }, 0);
  });

  document.addEventListener("change", function(event) {
    if (event.target.name !== "one_time_answer_id") return;
    event.target.closest("[data-unplanned-answer]").querySelectorAll("[data-answer]")
      .forEach(function(words) {
        words.classList.toggle("d-none", words.dataset.answer !== event.target.value);
      });
  });

  // Tab, and never the focus leaving by a press: folded as the pointer goes down, the page
  // moves up and the press on Save is let go over something else.
  document.addEventListener("keydown", function(event) {
    const choices = event.key === "Tab" && event.target.closest("[data-answer-choices]");
    if (!choices) return;
    // After the focus has moved on.
    setTimeout(function() {
      open(choices.closest("[data-unplanned-answer]"), false);
    }, 0);
  });
})();
