/**
 * Ask whether a typed balance already includes a payment, once another amount is typed.
 *
 * Ruling plan#5127: an amount typed over a card's payoff could have been sent before or
 * after the balance typed for the card, so the page asks.  The server draws the question
 * (templates/_balance_question.html) hidden and disabled, naming the amount box it is
 * about in ``data-asks-of-amount`` and, on the reconcile list, the row's tick in
 * ``data-asks-of-tick``.  This script only opens it while the box holds another amount
 * than it was drawn with and the row is ticked; an open one is ``required``, so the
 * browser holds the save until it is answered.  The save refuses an unanswered one too.
 *
 * Both pages swap these in after load, so the listeners are the document's.
 */
(function() {
  function asks(question) {
    var amount = document.getElementById(question.dataset.asksOfAmount);
    var tickId = question.dataset.asksOfTick;
    if (tickId && !document.getElementById(tickId).checked) return false;
    return amount.value !== '' && Number(amount.value) !== Number(amount.defaultValue);
  }

  function open(e) {
    if (!e.target.matches('input')) return;
    document.querySelectorAll('[data-asks-of-amount]').forEach(function(question) {
      var closed = !asks(question);
      question.hidden = closed;
      question.disabled = closed;
    });
  }

  document.addEventListener('input', open);
  document.addEventListener('change', open);
})();
