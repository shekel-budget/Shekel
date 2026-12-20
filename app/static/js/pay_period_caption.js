/**
 * Transfer popup -- say what the Pay Period picked will do, before the save.
 *
 * Task plan#4807 (ruling plan#4910): a card's payment is not moved by its Pay
 * Period box.  A later paycheck cancels it and each unpaid one before that
 * paycheck, and an earlier one is refused.  The server writes one caption per
 * paycheck offered, all hidden, each naming its paycheck in
 * ``data-for-pay-period``; this script only shows the one for the paycheck
 * picked and states no rule of its own.  The row's own paycheck has none.
 *
 * The popup is swapped into the page after load, so the listener is the
 * document's.
 */
document.addEventListener('change', function(e) {
  if (!e.target.matches('[data-pay-period-captions] select[name="pay_period_id"]')) return;
  var box = e.target.closest('[data-pay-period-captions]');
  box.querySelectorAll('[data-for-pay-period]').forEach(function(caption) {
    caption.hidden = caption.dataset.forPayPeriod !== e.target.value;
  });
});
