/**
 * Ask whether a typed balance already includes a payment, where the page must.
 *
 * ruling#5127, ruling#6698: a payment into a card could have been sent before or after
 * the balance typed for the card, so the page asks.  The server draws the question
 * (templates/_balance_question.html), and draws it hidden and disabled where it waits on
 * another control: the amount box it names in ``data-asks-of-amount``, until that holds
 * another amount than it was drawn with, and on the reconcile list the row's tick in
 * ``data-asks-of-tick``, until that is on.  An open one is ``required``, so the browser
 * holds the save until it is answered.  The save refuses an unanswered one too.
 *
 * What an answer does is drawn under it and shown while it is the one chosen
 * (``data-shown-by`` names its radio): the day a payment was sent is a box of the Yes,
 * so a No posts none.
 *
 * Both pages swap these in after load, so the listeners are the document's.
 */
(function() {
  function asks(question) {
    var amountId = question.dataset.asksOfAmount;
    var tickId = question.dataset.asksOfTick;
    if (tickId && !document.getElementById(tickId).checked) return false;
    if (!amountId) return true;
    var amount = document.getElementById(amountId);
    return amount.value !== '' && Number(amount.value) !== Number(amount.defaultValue);
  }

  function show(part, shown) {
    part.hidden = !shown;
    part.disabled = !shown;
  }

  function open(e) {
    if (!e.target.matches('input')) return;
    document.querySelectorAll('[data-asks-of-amount], [data-asks-of-tick]')
      .forEach(function(question) { show(question, asks(question)); });
    document.querySelectorAll('[data-shown-by]').forEach(function(part) {
      show(part, document.getElementById(part.dataset.shownBy).checked);
    });
  }

  document.addEventListener('input', open);
  document.addEventListener('change', open);
})();
