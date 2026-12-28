/**
 * Ask whether what an account was opened with already had a transfer's money, in its popup.
 *
 * The question stands in the popup before the transfer is Paid, and only Paid waits for the
 * answer (ruling#7409).  So its answers, ``data-held-by-paid``, are ``required`` while the save
 * would mark the transfer Paid: Status says so, a Yes does (``data-marks-paid``, a card's own
 * question's too), or the button pressed is Paid.  A note saves without one.
 *
 * A Yes means the money has moved, so the save marks the transfer Paid.  Status turns to Paid as
 * the Yes is chosen, and back to what it was where the Yes is taken back.
 *
 * Once answered, only what counts is drawn, with a Change button that opens the question on
 * that answer (ruling#7411, templates/_opening_question.html).
 *
 * The popup is swapped in after load and the browser's Back never brings one back, so nothing
 * is set at `pageshow`: the server draws ``required`` as the popup opens.
 */
(function() {
  // The popup's Status box, or undefined in any other form, and in a paid transfer's popup.
  function statusOf(form) {
    var status = form && form.elements.status_id;
    return status && status.dataset.paid ? status : undefined;
  }

  function hold(form, status, pressed) {
    var pays = pressed === 'paid' || status.value === status.dataset.paid ||
      form.querySelector('[data-marks-paid]:checked') !== null;
    form.querySelectorAll('[data-held-by-paid]').forEach(function(answer) {
      answer.required = pays;
    });
  }

  function turn(status, questions) {
    var isYes = questions.querySelector('[data-marks-paid]:checked') !== null;
    if (isYes && status.value !== status.dataset.paid) {
      status.dataset.turnedFrom = status.value;
      status.value = status.dataset.paid;
    } else if (!isYes && status.dataset.turnedFrom) {
      status.value = status.dataset.turnedFrom;
      delete status.dataset.turnedFrom;
    }
  }

  function changed(e) {
    var status = statusOf(e.target.form);
    if (!status) return;
    var questions = e.target.closest('[data-turns-status]');
    if (questions) turn(status, questions);
    // What he picks himself is not turned back.
    if (e.target === status) delete status.dataset.turnedFrom;
    hold(e.target.form, status);
  }

  function openAnswer(change) {
    var question = document.getElementById(change.dataset.changesAnswer);
    question.hidden = false;
    question.disabled = false;
    document.getElementById(question.id + '-said').hidden = true;
    (question.querySelector('input:checked') || question.querySelector('input')).focus();
  }

  // The browser checks what is ``required`` after a click is heard, and Enter in a box
  // clicks the form's Save.
  function clicked(e) {
    var change = e.target.closest('[data-changes-answer]');
    if (change) {
      openAnswer(change);
      return;
    }
    var button = e.target.closest('button[type="submit"]');
    var status = button && statusOf(button.form);
    if (status) hold(button.form, status, button.value);
  }

  document.addEventListener('change', changed);
  document.addEventListener('click', clicked);
})();
