/**
 * Ask whether a typed balance already includes a payment, where the page must.
 *
 * ruling#5127, ruling#6698: a payment into a card could have been sent before or after
 * the balance typed for the card, so the page asks.  The server draws the question
 * (templates/_balance_question.html), and draws it hidden and disabled where it waits on
 * another control: the amount box it names in ``data-asks-of-amount``, until that holds
 * another amount than it was drawn with, and on the reconcile list the row's tick in
 * ``data-asks-of-tick``, until that is on.  What ``data-gives-way-to-amount`` marks is shown
 * until then: the window's own box for the day, which the question asks once it is open.
 *
 * An open question is ``required``, so the browser holds the save until it is answered.  In the
 * popup of a payment asked about for what the card's balance is lower by it is so only while
 * the box ``data-held-by-amount`` names holds another amount: a note saves without an answer.
 * The save itself refuses Paid, or another amount, with none.
 *
 * What an answer does is drawn under it and shown while it is the one chosen
 * (``data-shown-by`` names its radio): the day a payment was sent is a box of the Yes,
 * so a No posts none.  So is whether the payment was already out of the balance typed for
 * the paying account (ruling#6763), drawn while the day in the box ``data-shown-while-day``
 * names is on or before ``data-is-by``, that balance's day.  Where that account was opened
 * around then it comes after the question of what it was opened with, under the No
 * ``data-asks-after`` names (step#7251).  Shut, that question is answered No or not asked.
 * One drawn beside it and not in the Yes about the card names that Yes in ``data-asks-under``.
 *
 * Most pages swap these in after load, so the listeners are the document's.  An account's
 * own page draws the reconcile list with it, so the questions are set at `pageshow` too:
 * the browser's Back puts a tick or an amount back with no event (step#4991).
 *
 * The window a card's balance opens before it is saved holds the same answers, under what
 * there is to tick (templates/accounts/_card_window_modal.html, ruling#7208).  It closes as
 * its save's answer lands on the page behind it, before that answer is swapped in.  What it
 * asks as he ticks, and a save it refuses, are drawn again inside it, so it stays.  Closed
 * with nothing saved, the cursor goes back to the box the balance was typed in.
 *
 * The card's own page asks of its last balance too (templates/card/_band_question.html), and
 * the window can open over it, so each names its own controls and neither shows the other's.
 */
(function() {
  function asks(question) {
    var amountId = question.dataset.asksOfAmount;
    var tickId = question.dataset.asksOfTick;
    if (tickId && !document.getElementById(tickId).checked) return false;
    return !amountId || holdsAnother(amountId);
  }

  function holdsAnother(amountId) {
    var amount = document.getElementById(amountId);
    return amount.value !== '' && Number(amount.value) !== Number(amount.defaultValue);
  }

  // Two ISO days, which sort as they are spelled.  A blank box is no day.
  function isBy(part) {
    if (!part.dataset.shownWhileDay) return true;
    var day = document.getElementById(part.dataset.shownWhileDay).value;
    return day !== '' && day <= part.dataset.isBy;
  }

  function followsItsOpening(part) {
    var no = part.dataset.asksAfter && document.getElementById(part.dataset.asksAfter);
    return !no || no.matches(':disabled, :checked');
  }

  function isUnderTheYes(part) {
    var yes = part.dataset.asksUnder;
    return !yes || document.getElementById(yes).matches(':enabled:checked');
  }

  function show(part, shown) {
    part.hidden = !shown;
    part.disabled = !shown;
  }

  function sync() {
    document.querySelectorAll('[data-asks-of-amount], [data-asks-of-tick]')
      .forEach(function(question) { show(question, asks(question)); });
    document.querySelectorAll('[data-gives-way-to-amount]').forEach(function(part) {
      show(part, !holdsAnother(part.dataset.givesWayToAmount));
    });
    document.querySelectorAll('[data-held-by-amount]').forEach(function(answer) {
      answer.required = holdsAnother(answer.dataset.heldByAmount);
    });
    document.querySelectorAll('[data-shown-by]').forEach(function(part) {
      show(part, document.getElementById(part.dataset.shownBy).checked);
    });
    // In the order they are drawn: whether one is shown decides about the next.
    document.querySelectorAll('[data-asks-payer]').forEach(function(part) {
      show(part, isUnderTheYes(part) && isBy(part) && followsItsOpening(part));
    });
  }

  function open(e) {
    if (e.target.matches('input')) sync();
  }

  function closeOnceAnswered(e) {
    var asking = e.detail.requestConfig.elt.closest('[data-asks-over]');
    if (asking && e.detail.shouldSwap && !asking.contains(e.detail.target)) {
      bootstrap.Modal.getInstance(asking).hide();
    }
  }

  function returnToTheBox(e) {
    var box = document.getElementById(e.target.dataset.asksOver);
    if (box) box.focus();
  }

  document.addEventListener('input', open);
  document.addEventListener('change', open);
  window.addEventListener('pageshow', sync);
  document.addEventListener('htmx:beforeSwap', closeOnceAnswered);
  document.addEventListener('hidden.bs.modal', returnToTheBox);
})();
