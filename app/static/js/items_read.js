/**
 * items_read.js -- The grid's items, drawn again after a save that changed them
 * from a window over the page (step#7156).
 *
 * An item's cell, and a card's buttons and purchases, are drawn by the press made
 * in them.  The window that follows a typed balance ("Has your bank taken these
 * yet?") changes many items at once and draws none, so its save raises
 * `itemsChanged` (routes/accounts/reconcile.py) and this page then owes them a
 * read.
 *
 * Wide enough for the table, the page is asked for again at once and the inside of
 * its table put in place (`#items-read`, grid/grid.html), so the owner's place in the
 * table and the message about their bank stay.  While the window is open nothing behind it
 * can be pressed, so the answer never lands over a newer press.  That is why the
 * read is stopped as the window closes: one that has not landed by then, or that
 * failed, is paid by loading the page.  A narrow page shows cards, which have no
 * such read, and is loaded as the window closes.
 *
 * The other pages that open the window have no `#items-read`: each redraws its own
 * figures on `balanceChanged`.  A change here runs
 * tests/manual/verify_a_save_in_the_window.py: pytest sees none of it.
 */
(function() {
    'use strict';

    // Bootstrap's `d-md-none`, as mobile_grid.js reads it.
    const narrow = window.matchMedia('(max-width: 767.98px)');
    let owed = false;

    // By `gridRefresh`, which app.js answers with a page load and grid_edit.js
    // holds while a popup is open or a press in one is unanswered.
    function loadThePage(read) {
        owed = false;
        htmx.trigger(read, 'htmx:abort');
        htmx.trigger(document.body, 'gridRefresh');
    }

    document.body.addEventListener('itemsChanged', function(e) {
        const read = document.getElementById('items-read');
        if (!read) return;
        owed = true;
        // The window was closed before its save was answered.
        if (!e.target.closest('.modal.show')) {
            loadThePage(read);
        } else if (!narrow.matches) {
            htmx.trigger(read, 'refresh');
        }
    });

    // An answer that held no table, such as a sign-in page, has emptied this one,
    // so the page is still owed.
    document.body.addEventListener('htmx:afterSwap', function(e) {
        if (e.detail.requestConfig?.elt.id === 'items-read') owed = !e.target.tHead;
    });

    document.body.addEventListener('hidden.bs.modal', function() {
        if (owed) loadThePage(document.getElementById('items-read'));
    });
})();
