/**
 * payday_window.js -- the window that puts one payday on another day (step#7747).
 *
 * It is the app's one small window (item_window.js), opened from whatever carries
 * data-payday-window, the address that draws it: a paycheck's date on the Budget page, the
 * calendar beside a phone's list of paychecks, "Change day" in Settings.
 *
 * After item_window.js in base.html, whose function it calls.
 */
(function() {
  // The question what the day picked would do, while it waits for its answer, or null.
  let asking = null;

  // An answer on its way for another day, or for a window that has shut, would turn Save on
  // under a list that is not of the day in the box.
  function stopAsking() {
    if (asking) asking.abort();
    asking = null;
  }

  document.addEventListener('click', function(e) {
    const opener = e.target.closest('[data-payday-window]');
    if (!opener) return;
    openItemWindow(opener, opener.dataset.paydayWindow, {
      focusSelector: 'input[type="date"]',
      onClose: function() {
        stopAsking();
        // Shut by its X or Escape, it leaves the keyboard nowhere, or on itself as on a phone:
        // back to what opened it.  A press elsewhere has put the keyboard where it was meant.
        if (document.activeElement.matches('body, #txn-popover')) {
          opener.focus({ preventScroll: true });
        }
      }
    });
  });

  document.addEventListener('htmx:beforeRequest', function(e) {
    if (e.target.id === 'payday-day') asking = e.detail.xhr;
  });

  // Another day is not the one the list was drawn for, so Save waits for the new list
  // (each answer sends the button again, pay_periods/_payday_moves.html).
  document.addEventListener('input', function(e) {
    if (e.target.id !== 'payday-day') return;
    document.getElementById('payday-save').disabled = true;
    stopAsking();
  });
})();
