/**
 * grid_edit.js -- Grid editing via the anchored action card.
 *
 * C3 rebuild (decision 2, docs/design/grid_audit.md): clicking a
 * transaction's cell (amountClicked, below) opens ONE anchored card --
 * the full-edit partial in #txn-popover -- carrying the status
 * actions, the inline amount edit, the purchases section, and the
 * rare deep-edit fields behind a "More options" collapse.  The old
 * tier-1 inline quick-edit remains only for the empty-cell
 * quick-create path (data-mode="create" forms).
 */

var activePopover = null;
var activePopoverAnchor = null;
var activePopoverResizeObserver = null;
// Quick-edit form that was underneath the cell when the popover opened.
// mousedown on the expand button sets suppressRevert so the focusout
// handler leaves the quick form in place while the popover loads; this
// reference lets closeFullEdit finish that revert when the popover goes
// away.  isConnected guard in revertQuickEditForm makes it a no-op when
// a successful save has already swapped the cell.
var activePopoverQuickForm = null;

// In-flight action-card fetch.  Lets a rapid second open (or a close) abort
// the first request: without this guard a late first response would call
// showPopover with the WRONG transaction's form anchored at the second cell.
// closeFullEdit() aborts it -- and positionPopover() calls closeFullEdit() on
// every open -- so each open below just starts a fresh controller.
var activePopoverFetchController = null;

// Whether a phone's card opened the popover, not a cell of the table: its answers
// land in cells a phone hides, so a refusal is said in the popover and the page is
// read again once it closes (step#6598).  Never asked of the window's width, since a
// phone can be turned with it open.  A change here runs
// tests/manual/verify_popup_over_a_card.py: pytest sees none of it.
var popupOverCard = false;

// The presses in a popover not yet answered, each by its request, and whether the
// page is to be read again once nothing is left to wait for.
const waitingPresses = new Set();
var pageReadOwed = false;

// How long an unanswered press may hold a card's popover open: a phone with no signal
// hears neither an answer nor a failure.
const LONGEST_WAIT_MS = 20000;

// Fallback dimensions used only before content has been injected and the
// popover has zero offsetHeight/Width.  Real values come from
// popover.offsetHeight / offsetWidth once showPopover runs.
var POPOVER_ESTIMATED_HEIGHT = 300;
var POPOVER_ESTIMATED_WIDTH = 280;
// Viewport gutter so the popover never hugs the edge.
var POPOVER_VIEWPORT_MARGIN = 8;

/**
 * The highest the popover may start: under the top bar, which is stuck to the
 * window's top and drawn over the popover, so a card placed any higher hides
 * its title and its close button.
 */
function popoverTopLimit() {
    var bar = document.querySelector('.shekel-navbar');
    var barBottom = bar ? Math.max(bar.getBoundingClientRect().bottom, 0) : 0;
    return barBottom + POPOVER_VIEWPORT_MARGIN;
}

/**
 * Compute and apply a desktop position for the popover relative to its
 * anchor cell, measuring the popover's actual rendered size when available.
 *
 * Placement strategy (in order):
 *   1. If the popover fits below the cell, open below.
 *   2. Else if it fits above the cell, flip and open above.
 *   3. Else pick the side with more room and clamp the top edge under the
 *      top bar (popoverTopLimit).  The .txn-full-edit-popover CSS
 *      max-height, measured from that same edge, + overflow keeps the
 *      popover fully visible and internally scrollable in this worst case.
 *
 * Horizontal placement starts at the cell's left edge and clamps to keep
 * the popover inside the viewport on both sides.
 */
function applyDesktopPlacement(popover, cell) {
    if (!popover || !cell) return;

    // Before the popover is measured: its CSS max-height reads the limit.
    var topLimit = popoverTopLimit();
    popover.style.setProperty('--popover-top-limit', topLimit + 'px');

    var cellRect = cell.getBoundingClientRect();
    // offsetHeight/offsetWidth are zero before the popover has content or
    // while it is still display:none, so fall back to conservative estimates.
    var popoverHeight = popover.offsetHeight || POPOVER_ESTIMATED_HEIGHT;
    var popoverWidth = popover.offsetWidth || POPOVER_ESTIMATED_WIDTH;

    var viewportH = window.innerHeight;
    var viewportW = window.innerWidth;
    var spaceBelow = viewportH - cellRect.bottom;
    var spaceAbove = cellRect.top - topLimit;

    var topPos;
    if (popoverHeight <= spaceBelow) {
        // Fits below -- default placement directly beneath the cell.
        topPos = cellRect.bottom;
    } else if (popoverHeight <= spaceAbove) {
        // Does not fit below but does fit above -- flip over the cell.
        topPos = cellRect.top - popoverHeight;
    } else if (spaceBelow >= spaceAbove) {
        // Fits neither side.  Anchor to whichever side has more room;
        // the clamp below keeps it on-screen and the CSS max-height
        // makes the overflow scroll internally rather than disappear
        // behind the viewport edge.
        topPos = cellRect.bottom;
    } else {
        topPos = cellRect.top - popoverHeight;
    }

    // Clamp EVERY placement into the viewport, not just the fits-neither
    // case: an off-screen anchor cell (e.g. a palette action on a row
    // scrolled out of view) produces a cellRect outside the viewport, and
    // the fits-below/fits-above branches would otherwise position the
    // card invisibly off-screen.
    var maxTop = viewportH - popoverHeight - POPOVER_VIEWPORT_MARGIN;
    if (topPos > maxTop) topPos = maxTop;
    if (topPos < topLimit) topPos = topLimit;

    var leftPos = cellRect.left;
    if (leftPos + popoverWidth > viewportW - POPOVER_VIEWPORT_MARGIN) {
        leftPos = viewportW - popoverWidth - POPOVER_VIEWPORT_MARGIN;
    }
    if (leftPos < POPOVER_VIEWPORT_MARGIN) leftPos = POPOVER_VIEWPORT_MARGIN;

    popover.style.top = topPos + 'px';
    popover.style.left = leftPos + 'px';
}

/**
 * Reposition the currently-open popover using its stored anchor cell and
 * actual rendered size.  No-op when no popover is open or on mobile
 * (where the CSS bottom sheet handles positioning).
 *
 * Used by the ResizeObserver -- so the popover follows content growth
 * (e.g., the lazy-loaded individual-purchases list) -- and by the window
 * resize listener.
 */
function repositionActivePopover() {
    if (!activePopover || !activePopoverAnchor) return;
    if (window.innerWidth < 768) return;
    applyDesktopPlacement(activePopover, activePopoverAnchor);
}

/**
 * Install the cross-cutting lifecycle handlers that keep the popover
 * correctly positioned after content is injected: an immediate reposition
 * using real dimensions, a ResizeObserver so the popover follows content
 * size changes (the individual-purchases list loads lazily and grows the
 * popover after the initial paint), and a window resize listener.
 *
 * closeFullEdit() tears all of these down.
 */
function attachPopoverResizeHandling() {
    repositionActivePopover();

    if (typeof ResizeObserver === 'function' && activePopover) {
        activePopoverResizeObserver = new ResizeObserver(function() {
            repositionActivePopover();
        });
        activePopoverResizeObserver.observe(activePopover);
    }

    window.addEventListener('resize', repositionActivePopover);
    // The card is position:fixed, so PAGE scroll detaches it from its
    // anchor cell (the historical "popover in the wrong place" bug --
    // only the grid wrapper's own scroll was handled).  Re-anchor on
    // every window scroll; the rect is re-read each pass so the card
    // tracks the cell.
    window.addEventListener('scroll', repositionActivePopover, { passive: true });
}

/**
 * Position and show the popover for what opened it: below (or above) the
 * opener's cell, or as a phone's sheet.
 *
 * The popover uses position:fixed so coordinates are relative to the
 * viewport.  This allows it to escape the grid-scroll-wrapper's
 * overflow:auto clipping -- the sticky footer cannot obscure the
 * popover's action buttons.
 *
 * The initial placement here happens before the popover has content and
 * therefore uses the fallback dimensions.  Once showPopover() /
 * openFullCreate() inject HTML, attachPopoverResizeHandling() reruns the
 * placement with the real offsetHeight/offsetWidth and wires up observers
 * that keep it aligned as the content grows.
 *
 * Returns the popover element for further setup, or null when there is none to
 * open: one still waiting for its answer stays (closeFullEdit).
 */
function positionPopover(opener) {
    var popover = document.getElementById('txn-popover');
    if (!popover) return null;

    // Close any existing popover first.
    if (!closeFullEdit()) return null;
    popupOverCard = Boolean(opener.closest('.mobile-card-wrapper'));
    const cell = opener.closest('td');

    // Mobile: bottom sheet -- CSS handles positioning via fixed position.
    if (window.innerWidth < 768) {
        const backdrop = document.createElement('div');
        backdrop.className = 'bottom-sheet-backdrop';
        backdrop.id = 'bottom-sheet-backdrop';
        backdrop.addEventListener('click', closeFullEdit);
        document.body.appendChild(backdrop);

        // Clear any leftover desktop inline positioning.
        popover.style.top = '';
        popover.style.left = '';
        activePopoverAnchor = cell;
        return popover;
    }

    // Desktop: remember the anchor cell for later reposition passes and
    // apply an initial (estimated) placement now.  The real placement is
    // refined once content is injected.
    activePopoverAnchor = cell;
    applyDesktopPlacement(popover, cell);
    return popover;
}

/**
 * Wire mobile bottom-sheet behaviour: drag-to-dismiss handle and iOS
 * keyboard avoidance via the visualViewport API.  No-op on desktop
 * (window.innerWidth >= 768) so the desktop popover keeps the existing
 * fixed-position behaviour from applyDesktopPlacement().
 *
 * Must run AFTER popover.innerHTML has been populated, because innerHTML
 * assignment wipes any children we added beforehand.  Touch listeners use
 * { passive: true } to match the project convention (mobile_grid.js swipe
 * handlers; see v3 plan R-8); they do not need preventDefault() because
 * touch-action: none on the handle (see grid.css) already stops the
 * browser from claiming the gesture for vertical scroll.
 *
 * Dismiss threshold is 30 % of the sheet's rendered height -- below that,
 * touchend snaps the sheet back via the CSS transition; above it, the
 * sheet closes through closeFullEdit().
 *
 * Stores the visualViewport resize handler on popover._adjustForKeyboard
 * so closeFullEdit() can remove it during teardown without re-deriving
 * the closure.
 */
function applyMobileBottomSheetBehavior(popover) {
    if (window.innerWidth >= 768) return;

    var handle = document.createElement('div');
    handle.className = 'bottom-sheet-handle';
    popover.insertBefore(handle, popover.firstChild);

    var startY = 0;
    var currentTranslate = 0;
    var popoverHeight = 0;

    handle.addEventListener('touchstart', function(e) {
        startY = e.touches[0].clientY;
        popoverHeight = popover.offsetHeight;
        popover.classList.add('dragging');
    }, { passive: true });

    handle.addEventListener('touchmove', function(e) {
        var dy = e.touches[0].clientY - startY;
        // Clamp to downward drags only; an upward drag must not lift the
        // sheet above its docked position.
        if (dy < 0) dy = 0;
        currentTranslate = dy;
        popover.style.transform = 'translateY(' + dy + 'px)';
    }, { passive: true });

    handle.addEventListener('touchend', function() {
        popover.classList.remove('dragging');
        if (currentTranslate > popoverHeight * 0.30) {
            closeFullEdit();
        } else {
            popover.style.transform = 'translateY(0)';
        }
        currentTranslate = 0;
    }, { passive: true });

    if (window.visualViewport) {
        const adjustForKeyboard = function() {
            // When the iOS soft keyboard opens, visualViewport.height
            // shrinks and offsetTop becomes positive.  Pin the sheet's
            // bottom edge so it floats above the keyboard rather than
            // being hidden behind it.
            popover.style.bottom = (window.innerHeight
                - window.visualViewport.height
                - window.visualViewport.offsetTop) + 'px';
        };
        window.visualViewport.addEventListener('resize', adjustForKeyboard);
        popover._adjustForKeyboard = adjustForKeyboard;
    }
}

/**
 * Inject loaded HTML into the popover and wire its full lifecycle:
 * mobile bottom-sheet behaviour, an optional hx-target override (set
 * BEFORE htmx.process so HTMX binds the right target), reposition +
 * resize observers, initial focus, and the click-outside / grid-scroll
 * close listeners.  Shared by showPopover (edit paths) and openFullCreate
 * (create path) so this ~25-line sequence lives in exactly one place.
 *
 * @param {HTMLElement} popover - The #txn-popover element.
 * @param {string} html - The fetched partial markup.
 * @param {{hxTarget?: string, focusSelector?: string}} [options]
 *   hxTarget: form hx-target to set before htmx.process (create path,
 *   whose form lives outside the td so its own "closest td" would miss).
 *   focusSelector: selector for the input to focus (defaults to the
 *   first number / text / select).
 */
function renderPopoverContent(popover, html, options) {
    options = options || {};
    popover.innerHTML = html;
    popover.classList.remove('d-none');
    activePopover = popover;

    if (window.innerWidth < 768) {
        document.body.style.overflow = 'hidden';
        // Drag handle + visualViewport keyboard avoidance.  Must run after
        // innerHTML assignment above; innerHTML wipes the popover's
        // children, so a handle injected earlier would be discarded.
        applyMobileBottomSheetBehavior(popover);
    }

    // Override the form's hx-target before HTMX processes it (create path).
    if (options.hxTarget) {
        const form = popover.querySelector('form');
        if (form) form.setAttribute('hx-target', options.hxTarget);
    }

    // Process any HTMX attributes in the loaded content.
    htmx.process(popover);

    // Reposition using the real rendered size now that content is in the
    // DOM, and install observers that react to future size changes (the
    // individual-purchases list is lazy-loaded and grows the popover).
    attachPopoverResizeHandling();

    // Focus the first box a person can type in: one the bank fills is turned off
    // (ruling#7314), and one under "More options" is not on the screen.  With none,
    // the card's own first button, so the keyboard is in the card either way.  The
    // card is left at its top: on a phone the box can be below the part that is
    // showing, and what stands above it is what the card was opened to read.
    const boxes = popover.querySelectorAll(
        options.focusSelector || 'input[type="number"], input[type="text"], select'
    );
    const firstOpen = Array.from(boxes).find(function(box) {
        return !box.disabled && box.offsetParent !== null;
    }) || popover.querySelector('button:not(:disabled)');
    if (firstOpen) firstOpen.focus({ preventScroll: true });

    // Add click-outside listener after a tick to avoid catching the trigger click.
    setTimeout(function() {
        document.addEventListener('click', handleClickOutside);
    }, 0);

    // Close the popover if the grid scrolls -- position:fixed means
    // the popover would float detached from its cell otherwise.
    var wrapper = document.querySelector('.grid-scroll-wrapper');
    if (wrapper) {
        wrapper.addEventListener('scroll', closeFullEdit);
    }
}

/**
 * Show the popover with loaded HTML content (edit paths).
 */
function showPopover(popover, html) {
    renderPopoverContent(popover, html);
}

/**
 * What a popover's fetch says of where it was opened from: the paycheck of the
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
 * Open the full edit popover anchored to the cell containing the trigger.
 * Loads the form HTML via fetch and positions the popover below the cell.
 */
function openFullEdit(txnId, triggerEl) {
    const popover = positionPopover(triggerEl);
    if (!popover) return;
    // Must be stashed after positionPopover, which calls closeFullEdit
    // and would otherwise clear the reference we just set.
    activePopoverQuickForm = triggerEl.closest('.txn-quick-edit');

    // Load the full edit form via fetch.  positionPopover already aborted any
    // prior fetch (via closeFullEdit); start a fresh controller so a later open
    // can abort this one.  Reject non-2xx so a 404/500/login-redirect body is
    // never injected into the card as if it were the edit form.
    activePopoverFetchController = new AbortController();
    fetch('/transactions/' + txnId + '/full-edit?' + openedFrom(triggerEl), {
        headers: { 'HX-Request': 'true' },
        signal: activePopoverFetchController.signal
    })
    .then(function(r) {
        if (!r.ok) throw new Error('full-edit fetch failed: ' + r.status);
        return r.text();
    })
    .then(function(html) {
        showPopover(popover, html);
    })
    .catch(function(err) {
        // A newer open / close aborted this fetch -- intentional, not an error.
        if (err.name === 'AbortError') return;
        console.error('Shekel: full-edit action card failed to load', err);
        closeFullEdit();
    });
}

/**
 * Open the full edit popover for a transfer.
 * Same flow as openFullEdit but fetches the transfer full-edit endpoint.
 *
 * legAccountId (optional): the account of the transfer LEG whose grid cell
 * asked (balance:X-bi-6-1).  Sent as ?leg_account_id= so the popover's form
 * and quick buttons target that cell and post the id back for its re-render;
 * the transfers page passes none and the popover targets #xfer-cell-<id>.
 *
 * paidWaits (optional): Paid was pressed and first asks whether the card's typed
 * balance already holds the payment (ruling#6698), so the popover says so.
 */
function openTransferFullEdit(xferId, triggerEl, legAccountId, paidWaits) {
    const popover = positionPopover(triggerEl);
    if (!popover) return;
    activePopoverQuickForm = triggerEl.closest('.txn-quick-edit');

    activePopoverFetchController = new AbortController();
    const query = openedFrom(triggerEl);
    if (legAccountId) query.set('leg_account_id', legAccountId);
    if (paidWaits) query.set('paid_waits', '1');
    fetch('/transfers/' + xferId + '/full-edit?' + query, {
        headers: { 'HX-Request': 'true' },
        signal: activePopoverFetchController.signal
    })
    .then(function(r) {
        if (!r.ok) throw new Error('transfer full-edit fetch failed: ' + r.status);
        return r.text();
    })
    .then(function(html) {
        showPopover(popover, html);
    })
    .catch(function(err) {
        if (err.name === 'AbortError') return;
        console.error('Shekel: transfer full-edit action card failed to load', err);
        closeFullEdit();
    });
}

/**
 * Open the full create popover for an empty cell.
 * Loads the create form via fetch, anchored to the cell.
 */
function openFullCreate(categoryId, periodId, txnTypeId, accountId, triggerEl) {
    const cell = triggerEl.closest('td');
    const popover = positionPopover(triggerEl);
    if (!popover) return;
    activePopoverQuickForm = triggerEl.closest('.txn-quick-edit');

    // Give the cell a stable id so the popover form can target it.
    if (!cell.id) {
        cell.id = 'empty-cell-' + categoryId + '-' + periodId;
    }

    // Load the full create form via fetch.  Abort-guarded + status-checked
    // for the same reasons as openFullEdit above.
    activePopoverFetchController = new AbortController();
    fetch('/transactions/new/full?category_id=' + categoryId +
          '&period_id=' + periodId +
          '&transaction_type_id=' + encodeURIComponent(txnTypeId) +
          '&account_id=' + accountId, {
        headers: { 'HX-Request': 'true' },
        signal: activePopoverFetchController.signal
    })
    .then(function(r) {
        if (!r.ok) throw new Error('full-create fetch failed: ' + r.status);
        return r.text();
    })
    .then(function(html) {
        // The create form lives outside the td, so override its hx-target to
        // the cell and focus the amount input.  Shared lifecycle otherwise.
        renderPopoverContent(popover, html, {
            hxTarget: '#' + cell.id,
            focusSelector: 'input[type="number"]'
        });
    })
    .catch(function(err) {
        if (err.name === 'AbortError') return;
        console.error('Shekel: full-create action card failed to load', err);
        closeFullEdit();
    });
}

/**
 * Close the full edit popover and clean up listeners.
 *
 * One a phone's card opened stays while a press in it is unanswered, since its
 * refusal has nowhere else to be said; a sheet being dragged shut goes back up.
 * Closed after an answer, it reads the page again: one press moves the card, the
 * Plan tab's line and every later balance, and the page is their one producer.
 *
 * Returns whether it closed.
 */
function closeFullEdit() {
    if (popupOverCard && activePopover && waitingPresses.size) {
        activePopover.style.transform = '';
        return false;
    }

    // Abort any in-flight action-card fetch so a late response cannot
    // repopulate or reopen the card after it has been closed or replaced.
    // This is also the sequence guard: positionPopover() calls closeFullEdit()
    // at the start of every open, cancelling the previous cell's request.
    if (activePopoverFetchController) {
        activePopoverFetchController.abort();
        activePopoverFetchController = null;
    }

    var backdrop = document.getElementById('bottom-sheet-backdrop');
    if (backdrop) backdrop.remove();
    document.body.style.overflow = '';

    // Disconnect the ResizeObserver before clearing innerHTML so the
    // final shrink-to-zero resize does not retrigger placement on a
    // popover we are about to close.
    if (activePopoverResizeObserver) {
        activePopoverResizeObserver.disconnect();
        activePopoverResizeObserver = null;
    }
    window.removeEventListener('resize', repositionActivePopover);
    window.removeEventListener('scroll', repositionActivePopover);

    var popover = document.getElementById('txn-popover');
    if (popover) {
        // Tear down mobile drag-to-dismiss state.  The visualViewport
        // resize handler ref was stashed on popover._adjustForKeyboard by
        // applyMobileBottomSheetBehavior; remove the listener now so the
        // closure does not retain the popover after teardown.  Inline
        // transform/bottom that the drag handler set must be cleared so
        // the next open starts from the docked baseline rather than
        // mid-drag.
        if (window.visualViewport && popover._adjustForKeyboard) {
            window.visualViewport.removeEventListener('resize', popover._adjustForKeyboard);
            delete popover._adjustForKeyboard;
        }
        popover.style.transform = '';
        popover.style.bottom = '';

        popover.classList.add('d-none');
        popover.innerHTML = '';
    }
    activePopover = null;
    activePopoverAnchor = null;

    // Revert the quick-edit form that was sitting under the popover.
    // No-op when a successful save already swapped the cell (the
    // isConnected guard inside revertQuickEditForm catches that path).
    if (activePopoverQuickForm) {
        revertQuickEditForm(activePopoverQuickForm);
        activePopoverQuickForm = null;
    }
    document.removeEventListener('click', handleClickOutside);

    // Remove the scroll listener that was added in showPopover /
    // openFullCreate to close the popover when the grid scrolls.
    var wrapper = document.querySelector('.grid-scroll-wrapper');
    if (wrapper) {
        wrapper.removeEventListener('scroll', closeFullEdit);
    }

    popupOverCard = false;
    readThePageIfOwed();
    return true;
}

// Every request of a card's popover says what opened it: the server says a
// refusal in the popover then (routes/_refused_press.py, POPUP_OVER_CARD_HEADER
// -- the two names must stay in sync).
document.addEventListener('htmx:configRequest', function(e) {
    if (popupOverCard && activePopover?.contains(e.target)) {
        e.detail.headers['Shekel-Popup-Over-Card'] = '1';
        e.detail.timeout = LONGEST_WAIT_MS;
    }
});

// A press waits until its request ends.  The REQUEST is asked: htmx tells the button,
// which another press's answer may have redrawn away.  "readystatechange" comes before
// htmx handles the answer, "loadend" after.
document.addEventListener('htmx:beforeRequest', function(e) {
    if (!activePopover?.contains(e.target) || e.detail.requestConfig.verb === 'get') return;
    const press = e.detail.xhr;
    const button = e.target;
    const overCard = popupOverCard;
    let holder = null;
    waitingPresses.add(press);
    press.addEventListener('readystatechange', function() {
        if (press.readyState !== XMLHttpRequest.DONE) return;
        waitingPresses.delete(press);
        // A lost answer too: the press may have been stored.
        if (overCard) pageReadOwed = true;
        if (!button.isConnected) holder = putBackUnseen(button);
    });
    press.addEventListener('loadend', function() {
        holder?.remove();
        readThePageIfOwed();
    });
});

/**
 * Put a pressed button back on the page, unseen, while its answer is handled.
 *
 * htmx raises an answer's news ("the balances changed") on the button; off the page
 * nobody hears, and the totals stay old (finding#7145).  What it stood in comes with
 * it: htmx reads there how to place the answer.  Returns what holds it.
 */
function putBackUnseen(button) {
    let root = button;
    while (root.parentNode) root = root.parentNode;
    const holder = document.createElement('div');
    holder.className = 'd-none';
    holder.append(root);
    document.body.append(holder);
    return holder;
}

// "Read the page again" (app.js does it) waits for every other press, which the read
// would miss, and for a popover opened since, whose typing it would throw away.
document.addEventListener('gridRefresh', function(e) {
    pageReadOwed = waitingPresses.size > 0
        || Boolean(activePopover && !activePopover.contains(e.target));
    if (pageReadOwed) e.stopPropagation();
}, true);

/** Read the page again if a press asked for it and nothing is left to wait for. */
function readThePageIfOwed() {
    if (pageReadOwed && !waitingPresses.size && !activePopover) {
        htmx.trigger(document.body, 'gridRefresh');
    }
}

/**
 * Click-outside handler -- closes the popover when clicking anywhere else.
 */
function handleClickOutside(event) {
    // A MODAL is app chrome, not "outside".  The shared confirmation dialog
    // (_confirm_modal.html) lives at a fixed place in base.html, so a click on
    // its Confirm button, its Cancel, or its backdrop is a click outside this
    // popover by containment -- and closing the card there destroys the very
    // element the confirmed request targets.  Measured while wiring the grid's
    // Delete control (plan step bank_import:X-gb): the entries list's own
    // delete posts into #entry-list-<id>, which lives INSIDE the card, so
    // confirming it removed the purchase and swapped the response into
    // nothing.  Before that step an hx-confirm drew the BROWSER's dialog,
    // which produces no document click at all, so the card survived and this
    // guard was not needed.
    // ``closest`` is an Element method; the line this guard precedes used
    // ``contains``, which tolerates any node, so a text-node target must not
    // throw its way past it.
    var target = event.target;
    if (target && target.closest && target.closest('.modal, .modal-backdrop')) {
        return;
    }

    const popover = document.getElementById('txn-popover');
    if (popover && !popover.contains(event.target)) {
        closeFullEdit();
    }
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
 * opener carries data-txn-id) or a transfer LEG (data-xfer-id plus
 * data-leg-account-id, balance:X-bi-6-1).  The one dispatch every opener --
 * the cell's amount, the mobile card's Open Full button, the Enter key and
 * the command palette -- goes through, so a leg cannot reach the
 * transaction popover by any of them.
 */
function openCellFullEdit(opener) {
    if (opener.dataset.xferId) {
        openTransferFullEdit(
            parseInt(opener.dataset.xferId, 10), opener,
            opener.dataset.legAccountId);
        return;
    }
    openFullEdit(parseInt(opener.dataset.txnId, 10), opener);
}

// A one-click Paid -- the cell's tick, the phone card's Mark Paid -- on a payment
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

    // Open full edit popover (expand button in quick-edit mode, and the
    // mobile card's Open Full button -- for a transaction or a leg -- or
    // the whole card, for one that opens its popup at a tap: such a card
    // carries `data-txn-id` where the others carry `data-mobile-txn-id`)
    var editBtn = e.target.closest(
        '.txn-expand-btn[data-txn-id], .txn-expand-btn[data-xfer-id], '
        + '.mobile-txn-card[data-txn-id]');
    if (editBtn) {
        openCellFullEdit(editBtn);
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

    // Close popover (close/cancel buttons)
    if (e.target.closest('[data-action="close-popover"]')) {
        closeFullEdit();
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
