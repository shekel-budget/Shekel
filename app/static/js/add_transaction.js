/**
 * add_transaction.js -- The Add Transaction window (ruling#8002, step#6532).
 *
 * The server draws the window and everything that changes in it
 * (routes/transactions/add_window.py), and app.js shows it once it is swapped in.  This file
 * is what the keyboard and the pointer do there:
 *
 *   - going on from the name settles it: the row of that whole name, or a new one.  So do
 *     Enter in it, and Add while none is settled, which saves nothing until one is;
 *   - the arrow keys move through the rows under the name;
 *   - once a row is settled from the name or its list, the keyboard goes to the amount.
 *
 * What it takes from an empty cell's small box, grid_edit.js gives it.
 */
(function() {
    "use strict";

    // The name box, which is on the page only while no row is settled.
    function nameBox() { return document.getElementById('add_txn_name'); }

    // Ask the server which row the name is.  Blank, the browser says it is needed.
    function settle(name) {
        if (name.reportValidity()) htmx.trigger(name, 'settled');
    }

    // Add, and Enter in any of the form's boxes, which the browser makes a press of Add.
    // Ahead of the browser's own check, which would stop at a box that is not on show yet.
    document.addEventListener('click', function(event) {
        const name = nameBox();
        if (!name || !event.target.closest('#add-transaction [type=submit]')) return;
        event.preventDefault();
        event.stopPropagation();
        settle(name);
    }, true);

    // The focus going to another box of the form, and never to a row under the name, or out
    // of the window: a press there says what it means itself.
    document.addEventListener('focusout', function(event) {
        const next = event.relatedTarget;
        if (event.target !== nameBox() || !next || next.form !== event.target.form) return;
        if (next.tagName === 'BUTTON' || event.target.value.trim() === '') return;
        settle(event.target);
    });

    document.addEventListener('keydown', function(event) {
        const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
        if (!step || !event.target.closest('#add-name')) return;
        const name = nameBox();
        if (!name) return;
        const stops = [name, ...document.querySelectorAll('#add-rows button')];
        const next = stops[stops.indexOf(event.target) + step];
        event.preventDefault();
        if (next) next.focus();
    });

    // What was pressed or typed in is gone once the row is settled.
    document.addEventListener('htmx:afterSettle', function(event) {
        if (event.target.id !== 'add-name' || nameBox()) return;
        if (document.activeElement === document.body
            || !document.activeElement.closest('#add-transaction')) {
            document.getElementById('add_txn_amount').focus();
        }
    });

    // The browser puts the focus in a window as it is shown, and not in a box of it.
    document.addEventListener('shown.bs.modal', function(event) {
        if (event.target.id !== 'addTransactionModal') return;
        const first = event.target.querySelector('[autofocus]');
        if (first) first.focus();
    });
})();
