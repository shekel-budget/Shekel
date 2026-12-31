/**
 * payday_window.js -- the window that puts one payday on another day (step#7747).
 *
 * It is the app's one small window (#txn-popover): grid_edit.js places it, draws it as a
 * sheet on a phone and closes it.  This opens it from whatever carries data-payday-window,
 * the address that draws it: a paycheck's date on the Budget page, "Change day" in Settings.
 *
 * After grid_edit.js in base.html, whose functions and state it uses.
 */
(function() {
  // What opened the window, which gets the keyboard back when it is put away.
  let openedBy = null;

  document.addEventListener('click', function(e) {
    const opener = e.target.closest('[data-payday-window]');
    if (!opener) return;
    const opened = openPopoverFrom(opener.dataset.paydayWindow, opener, {
      focusSelector: 'input[type="date"]', label: 'Change this payday',
    });
    if (opened) openedBy = opener;
  });

  // Another day is not the one the list was drawn for, so Save waits for the new list.  Each
  // answer sends the button again (pay_periods/_payday_moves.html), so one still on its way
  // for the day before this one is stopped: it would turn Save on under the wrong list.
  document.addEventListener('input', function(e) {
    if (e.target.id !== 'payday-day') return;
    document.getElementById('payday-save').disabled = true;
    htmx.trigger(e.target, 'htmx:abort');
  });

  // Cancel, the cross and Escape put the keyboard back on what opened the window.  Asked
  // before grid_edit.js closes it (capture), and done once it has.
  function giveBackTheKeyboard() {
    const opener = openedBy;
    setTimeout(function() {
      if (!activePopover && opener.isConnected) opener.focus({ preventScroll: true });
    }, 0);
  }
  document.addEventListener('click', function(e) {
    if (e.target.closest('.payday-window [data-action="close-popover"]')) giveBackTheKeyboard();
  }, true);
  document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape' && activePopover && activePopover.querySelector('.payday-window')) {
      giveBackTheKeyboard();
    }
  }, true);
})();
