/**
 * Ask whether what an account was opened with already had a transfer's money, in its window.
 *
 * The question stands in the window before the transfer is paid, and only a press that pays it
 * waits for the answer (ruling#7409).  So its answers, ``data-held-by-paid``, are ``required``
 * while the press is Mark paid, or a Yes says the money has moved (``data-marks-paid``, a
 * card's own question's too), which the save marks paid.  A note saves without one.
 *
 * Once answered, only what counts is drawn, with a Change button that opens the question on
 * that answer (ruling#7411, templates/_opening_question.html).
 *
 * The window is fetched after the page loads and the browser's Back never brings one back, so
 * nothing is set at `pageshow`: the server draws ``required`` as the window opens.
 */
(function() {
  function openAnswer(change) {
    var question = document.getElementById(change.dataset.changesAnswer);
    question.hidden = false;
    question.disabled = false;
    document.getElementById(question.id + '-said').hidden = true;
    (question.querySelector('input:checked') || question.querySelector('input')).focus();
  }

  function hold(form, pressed) {
    var pays = pressed === 'paid' || form.querySelector('[data-marks-paid]:checked') !== null;
    form.querySelectorAll('[data-held-by-paid]').forEach(function(answer) {
      answer.required = pays;
    });
  }

  // The browser checks what is ``required`` after a click is heard, and Enter in a box
  // clicks the form's first submit.
  document.addEventListener('click', function(e) {
    var change = e.target.closest('[data-changes-answer]');
    if (change) {
      openAnswer(change);
      return;
    }
    var button = e.target.closest('button[type="submit"]');
    if (button && button.form) hold(button.form, button.value);
  });
})();
