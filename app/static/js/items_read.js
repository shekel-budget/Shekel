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
 * table and the message about their bank stay.  Nothing behind the window can be
 * pressed until it begins to close, and the read is stopped then, so its answer
 * never lands over a newer press.  One that had not landed, or that failed, is paid
 * by loading the page once the window is gone.  A narrow page shows cards, which
 * have no such read, and is loaded then too.
 *
 * The window over a card's balance form (accounts/_card_window_modal.html, step#7183)
 * raises it as well, where its save recorded a tick or an answer.  That save closes its
 * window (balance_question.js), so the page is loaded.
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
    function loadThePage() {
        htmx.trigger(document.body, 'gridRefresh');
    }

    document.body.addEventListener('itemsChanged', function(e) {
        const read = document.getElementById('items-read');
        if (!read) return;
        owed = true;
        // The window was closed before its save was answered.
        if (!e.target.closest('.modal.show')) {
            loadThePage();
        } else if (!narrow.matches) {
            htmx.trigger(read, 'refresh');
        }
    });

    // An answer that held no table of this page's paychecks has emptied this one, so
    // the page is still owed: a sign-in page, or the grid itself after a payday.
    document.body.addEventListener('htmx:afterSwap', function(e) {
        if (e.detail.requestConfig?.elt.id === 'items-read') owed = !e.target.tHead;
    });

    document.body.addEventListener('hide.bs.modal', function() {
        if (owed) htmx.trigger(document.getElementById('items-read'), 'htmx:abort');
    });

    document.body.addEventListener('hidden.bs.modal', function() {
        if (owed) loadThePage();
    });
})();
