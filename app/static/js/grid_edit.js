/**
 * grid_edit.js -- What a press on the grid opens, and the small box in an empty cell.
 *
 * A press on an item, by pointer or key, opens its window (item_window.js): a bill's, an
 * envelope's, a deposit's or a transfer's.  An empty cell opens a small box in the cell
 * first (data-mode="create"), whose three dots open the window with every field.
 */

/**
 * What a window's fetch says of where it was opened from: the paycheck of the
 * cell or the card its trigger is in (says_its_paycheck,
 * grid/_grid_row_macros.html), so its Save lands there.  A trigger in neither,
 * on the transfers page, says nothing.
 */
function openedFrom(triggerEl) {
    const query = new URLSearchParams();
    const cell = triggerEl.closest('[data-shown-in]');
    if (cell) query.set('shown_in', cell.dataset.shownIn);
    return query;
}

/**
 * Put back, once the window it opened shuts, the small box the trigger is in.
 *
 * Nothing to do where a save has swapped the cell: revertQuickEditForm asks whether the box
 * is still on the page.
 */
function puttingBackTheBoxOf(triggerEl) {
    const quickForm = triggerEl.closest('.txn-quick-edit');
    return function() { revertQuickEditForm(quickForm); };
}

/** Open the window of a bill, an envelope or a deposit. */
function openFullEdit(txnId, triggerEl) {
    openItemWindow(triggerEl, '/transactions/' + txnId + '/full-edit?' + openedFrom(triggerEl), {
        onClose: puttingBackTheBoxOf(triggerEl)
    });
}

/** Open the list of everything a cell or a phone's row of several holds (step#6532). */
function openBox(txnId, triggerEl) {
    openItemWindow(triggerEl, '/transactions/' + txnId + '/box?' + openedFrom(triggerEl));
}

/**
 * Open the window of a transfer.
 *
 * legAccountId (optional): the account of the transfer LEG whose grid cell
 * asked (balance:X-bi-6-1).  Sent as ?leg_account_id= so the window's form
 * targets that cell and posts the id back for its re-render; the transfers
 * page passes none and the window targets #xfer-cell-<id>.
 *
 * paidWaits (optional): Paid was pressed and first asks whether the card's typed
 * balance already holds the payment (ruling#6698), so the window says so.
 */
function openTransferFullEdit(xferId, triggerEl, legAccountId, paidWaits) {
    const query = openedFrom(triggerEl);
    if (legAccountId) query.set('leg_account_id', legAccountId);
    if (paidWaits) query.set('paid_waits', '1');
    openItemWindow(triggerEl, '/transfers/' + xferId + '/full-edit?' + query, {
        onClose: puttingBackTheBoxOf(triggerEl)
    });
}

/** Open the window that adds an item to an empty cell, with every field. */
function openFullCreate(categoryId, periodId, txnTypeId, accountId, triggerEl) {
    const cell = triggerEl.closest('td');
    // A name of the cell's own, by which the form, which stands outside it, finds it.
    if (!cell.id) cell.id = 'empty-cell-' + categoryId + '-' + periodId;
    openItemWindow(triggerEl, '/transactions/new/full?' + new URLSearchParams({
        category_id: categoryId,
        period_id: periodId,
        transaction_type_id: txnTypeId,
        account_id: accountId
    }), {
        hxTarget: '#' + cell.id,
        focusSelector: 'input[type="number"]',
        onClose: puttingBackTheBoxOf(triggerEl)
    });
}

/**
 * Revert a quick-edit or quick-create form back to its display cell.
 * Shared by the Escape keyboard handler and the focusout click-away handler
 * so both exit paths render the exact same cell HTML.
 *
 * Does nothing if the form has already been removed from the DOM (e.g.,
 * an HTMX swap beat us to it).
 */
function revertQuickEditForm(quickForm) {
    if (!quickForm || !quickForm.isConnected) return;

    // Transfer quick edit: restore the transfer cell display.
    const xferBtn = quickForm.querySelector('.xfer-expand-btn');
    if (xferBtn) {
        const targetDiv = document.getElementById('xfer-cell-' + xferBtn.dataset.xferId);
        if (targetDiv) {
            htmx.ajax('GET', '/transfers/cell/' + xferBtn.dataset.xferId, {
                target: targetDiv,
                swap: 'innerHTML'
            });
        }
        return;
    }

    // Transaction quick edit or quick create.
    const expandBtn = quickForm.querySelector('.txn-expand-btn');
    if (!expandBtn) return;

    if (quickForm.dataset.mode === 'create') {
        const td = quickForm.closest('td');
        if (td) {
            htmx.ajax('GET',
                '/transactions/empty-cell?category_id=' + expandBtn.dataset.categoryId +
                '&period_id=' + expandBtn.dataset.periodId +
                '&transaction_type_id=' + encodeURIComponent(expandBtn.dataset.transactionTypeId) +
                '&account_id=' + expandBtn.dataset.accountId,
                { target: td, swap: 'innerHTML' }
            );
        }
    } else {
        const cell = quickForm.closest('[data-shown-in]');
        if (cell) {
            htmx.ajax('GET', '/transactions/' + expandBtn.dataset.txnId + '/cell', {
                source: cell,
                target: cell,
                swap: 'innerHTML'
            });
        }
    }
}

// --- Keyboard handlers for quick edit/create and full edit ---
document.addEventListener('keydown', function(e) {
    // Enter on a Tab-focused cell amount opens the action card --
    // .txn-open carries role="button" + tabindex="0", and without this
    // handler the role is a lie for keyboard users.  Space is NOT
    // bound here: per the keyboard model (rebuild decision 3) Space
    // always means "mark paid" (grid_keyboard.js).  The defaultPrevented
    // guard skips this when that file's cell cursor has already opened the
    // same cell, so the card is not opened twice.
    if (e.key === 'Enter' && !e.defaultPrevented
        && e.target.matches && e.target.matches('.txn-open')) {
        e.preventDefault();
        openCellFullEdit(e.target);
        return;
    }

    // Enter in the small box's dropdown saves it, as Enter in its text fields
    // does: a browser submits a form from those and never from a dropdown, so
    // the pick would have to be followed by a trip back to the amount.
    if (e.key === 'Enter' && e.target.matches
        && e.target.matches('.txn-quick-edit select')) {
        e.preventDefault();
        e.target.form.requestSubmit();
        return;
    }

    // F2 in quick edit/create → open full edit/create popover.
    if (e.key === 'F2') {
        const quickInput = document.activeElement;
        if (quickInput && quickInput.closest('.txn-quick-edit')) {
            e.preventDefault();
            const quickForm = quickInput.closest('.txn-quick-edit');

            // Transfer expand button takes priority when present.
            const xferBtn = quickForm.querySelector('.xfer-expand-btn');
            if (xferBtn) {
                openTransferFullEdit(parseInt(xferBtn.dataset.xferId, 10), quickInput);
                return;
            }

            // Transaction expand button.
            const expandBtn = quickForm.querySelector('.txn-expand-btn');
            if (quickForm.dataset.mode === 'create') {
                openFullCreate(
                    parseInt(expandBtn.dataset.categoryId, 10),
                    parseInt(expandBtn.dataset.periodId, 10),
                    parseInt(expandBtn.dataset.transactionTypeId, 10),
                    parseInt(expandBtn.dataset.accountId, 10),
                    quickInput
                );
            } else {
                openFullEdit(parseInt(expandBtn.dataset.txnId, 10), quickInput);
            }
            return;
        }
    }

    // Escape -- cancel quick edit/create or close full edit popover.
    if (e.key === 'Escape') {
        // A modal on top owns Escape: Bootstrap dismisses it, and the card
        // underneath must survive so the act the dialog was asking about can
        // still be taken.  Same test the keyboard-help handler in app.js uses.
        if (document.querySelector('.modal.show')) return;

        // Close full edit/create popover if open.
        if (activePopover) {
            e.preventDefault();
            closeFullEdit();
            return;
        }

        // Cancel quick edit or quick create.
        const quickInput = document.activeElement;
        if (quickInput && quickInput.closest('.txn-quick-edit')) {
            e.preventDefault();
            revertQuickEditForm(quickInput.closest('.txn-quick-edit'));
            return;
        }
    }

});

/**
 * Open the action card for whatever a grid cell holds: a transaction (the
 * opener carries data-txn-id), several of them, listed (data-box beside it,
 * step#6532), or a transfer LEG (data-xfer-id plus
 * data-leg-account-id, balance:X-bi-6-1).  The one dispatch every opener --
 * the cell's amount, a phone's row, the Enter key and the command palette --
 * goes through, so a leg cannot reach the transaction popover by any of them.
 */
function openCellFullEdit(opener) {
    if (opener.dataset.xferId) {
        openTransferFullEdit(
            parseInt(opener.dataset.xferId, 10), opener,
            opener.dataset.legAccountId);
        return;
    }
    const open = opener.dataset.box ? openBox : openFullEdit;
    open(parseInt(opener.dataset.txnId, 10), opener);
}

// A one-click Paid -- the cell's tick, the phone row's Paid -- on a payment
// nobody has said is in the card's typed balance, or not (ruling#6698).  Nothing was
// saved, and the server's answer raises this on the button pressed.
document.addEventListener('askBeforePaid', function(e) {
    openTransferFullEdit(e.detail.xferId, e.target, e.detail.legAccountId, true);
});

/**
 * The amount whose card a click on the grid opens, or null for a click that
 * opens none.
 *
 * It is the amount clicked, or the one whose cell a pointer clicked anywhere
 * else in (ruling#7133): beside the amount, on its due date, under it.  The
 * Mark paid check and a payment's note are in the cell too and answer for
 * themselves, so one press never does two things.  Items in one cell stand one
 * above the other, and the click is the nearest one's; a row that is gone has
 * no amount and opens nothing (_transaction_cell_gone.html).
 *
 * A script's click on a cell, the palette's Go to row, only puts the keyboard
 * cursor there: `detail` counts a pointer's clicks, so it has none.
 */
function amountClicked(e) {
    const amount = e.target.closest('.txn-open');
    if (amount) return amount;

    const cell = e.target.closest('.grid-table td.cell');
    if (!cell || e.detail === 0) return null;
    if (e.target.closest('.paybtn, [data-bs-toggle]')) return null;

    let nearest = null;
    let least = Infinity;
    for (const item of cell.children) {
        const box = item.getBoundingClientRect();
        const away = Math.max(box.top - e.clientY, e.clientY - box.bottom, 0);
        if (away < least) {
            nearest = item;
            least = away;
        }
    }
    return nearest && nearest.querySelector('.txn-open');
}

// --- Delegated click handlers (CSP-compliant, replaces inline onclick) ---
document.addEventListener('click', function(e) {
    // Open the anchored action card of the item clicked -- a transaction's
    // or a transfer leg's.
    var openTarget = amountClicked(e);
    if (openTarget) {
        openCellFullEdit(openTarget);
        return;
    }

    // The expand button of a cell's quick edit, or a phone's whole row, whose Paid button
    // answers for itself.  A companion's row carries neither attribute and opens in place
    // (mobile_grid.js).
    var opener = e.target.closest(
        '.txn-expand-btn[data-txn-id], .mobile-txn-card[data-txn-id], '
        + '.mobile-txn-card[data-xfer-id]');
    if (opener && !e.target.closest('[data-pays-now]')) {
        openCellFullEdit(opener);
        return;
    }

    // Open full edit popover for transfers (expand button in transfer quick-edit)
    var xferEditBtn = e.target.closest('.xfer-expand-btn[data-xfer-id]');
    if (xferEditBtn) {
        openTransferFullEdit(parseInt(xferEditBtn.dataset.xferId, 10), xferEditBtn);
        return;
    }

    // Open full create popover (expand button in quick-create mode)
    var createBtn = e.target.closest('.txn-expand-btn[data-category-id]');
    if (createBtn) {
        openFullCreate(
            parseInt(createBtn.dataset.categoryId, 10),
            parseInt(createBtn.dataset.periodId, 10),
            parseInt(createBtn.dataset.transactionTypeId, 10),
            parseInt(createBtn.dataset.accountId, 10),
            createBtn
        );
        return;
    }
});

// Auto-select text when quick-edit input receives focus.
document.addEventListener('focus', function(e) {
    if (e.target.matches('.txn-quick-input')) {
        e.target.select();
    }
}, true);

// --- Click-away revert for quick edit/create ---
//
// When a quick-edit input loses focus without the user pressing Enter
// (submit) or Escape (explicit cancel), treat that as "click-away" and
// revert the cell back to its display view.  Without this handler the
// quick-edit form stays stuck on screen until the user clicks back in
// and presses Escape.
//
// Three guards prevent the revert from racing other paths:
//   1. submitting flag -- set on htmx:beforeRequest for the form, prevents
//      a duplicate GET/flicker when Enter triggers hx-patch.
//   2. suppressRevert flag -- set by mousedown on the expand button, so
//      clicking ⋯ opens the full-edit popover without first tearing down
//      the quick-edit form that owns the dataset attrs the popover needs.
//   3. activeElement check -- if focus moved somewhere else inside the
//      same form, keep it open.

// Mousedown fires before the input's focusout, so this flag is set in
// time to be read by the deferred revert check below.  We use mousedown
// (not click) precisely because of that ordering.
document.addEventListener('mousedown', function(e) {
    const btn = e.target.closest('.txn-expand-btn, .xfer-expand-btn');
    if (!btn) return;
    const quickForm = btn.closest('.txn-quick-edit');
    if (quickForm) {
        quickForm.dataset.suppressRevert = 'true';
    }
});

document.addEventListener('focusout', function(e) {
    // Clicking away from ANY field of the form runs the same revert check: the
    // amount, a new row's name, and what happens to money left over in a new
    // expense (step#6530).  The activeElement guard below keeps the form open
    // while focus moves between them.  Not its expand button, which loses the
    // focus to the popover it opens: this form stands behind that until the
    // popover closes, and closeFullEdit reverts it then.
    if (!e.target.matches || !e.target.matches('input, select')) return;
    const quickForm = e.target.closest('.txn-quick-edit');
    if (!quickForm) return;

    // Defer so any pending focus change or mousedown-driven flag can
    // settle before we decide whether to revert.
    setTimeout(function() {
        if (!quickForm.isConnected) return;
        if (quickForm.dataset.submitting === 'true') return;
        if (quickForm.dataset.suppressRevert === 'true') {
            delete quickForm.dataset.suppressRevert;
            return;
        }
        // Focus landed on another element inside the same form
        // (defensive -- relatedTarget handling varies by browser).
        if (quickForm.contains(document.activeElement)) return;
        revertQuickEditForm(quickForm);
    }, 0);
});

// Track in-flight HTMX submits on the quick-edit form so the focusout
// handler above doesn't fire a second, racing GET.  The form element is
// removed from the DOM when the PATCH response swaps the cell, which
// also causes isConnected to go false -- either guard is sufficient.
document.addEventListener('htmx:beforeRequest', function(e) {
    const form = e.target && e.target.closest && e.target.closest('.txn-quick-edit');
    if (form) form.dataset.submitting = 'true';
});
document.addEventListener('htmx:afterRequest', function(e) {
    const form = e.target && e.target.closest && e.target.closest('.txn-quick-edit');
    if (form) delete form.dataset.submitting;
});
