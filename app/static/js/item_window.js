/**
 * item_window.js -- The one small window a grid item opens (step#7758, ruling#7757).
 *
 * It fetches the window (templates/item_window/, or the form that adds an item), stands it
 * beside the amount pressed or up from a phone's foot, and shuts it; and it keeps count of
 * the presses in it still waiting for their answer.  What the window's own form does before a
 * press is sent is popup_form.js's; which item an amount, a key or a row opens is
 * grid_edit.js's.  A paycheck's date opens one too (payday_window.js, step#7747).
 */

// The open window, or null.  Read by every script that must know one is open.
var activePopover = null;
// The cell it was opened from; null for a phone's row.
var activePopoverAnchor = null;
var activePopoverResizeObserver = null;
// What the opener wants done once it shuts, or null.
var activePopoverOnClose = null;

// The fetch in flight.  A second open, or a close, aborts the first: a late first answer
// would show the WRONG item beside the second cell.  closeFullEdit() aborts it, and every
// open closes first.
var activePopoverFetchController = null;

// Whether a refused press is said in the window and not in the cell it would land in: where a
// phone's row opened it, whose cells a phone hides (step#6598), and where it lists what a box
// holds, whose cell could not say which of them was refused (step#6532).  Never asked of the
// screen's width, since a phone can be turned with it open.  A change here runs
// tests/manual/verify_popup_over_a_card.py: pytest sees none of it.
var saysRefusals = false;

// The presses in a window not yet answered, each by its request, and whether the page is to
// be read again once nothing is left to wait for.
const waitingPresses = new Set();
var pageReadOwed = false;

// How long an unanswered press may hold such a window open: a phone with no signal hears
// neither an answer nor a failure.
const LONGEST_WAIT_MS = 20000;

// What holds a cell and scrolls inside its own box, the grid or the paydays in Settings: the
// window is fixed to the screen, so once that box scrolls it would stand beside no cell.
const SCROLLS_ITS_CELLS = '.grid-scroll-wrapper, .list-scroll-sm';

// A phone's sheet, and the shade before it, come up over the row that was tapped, and a
// purchase's window over the line of the list it was opened from: a press made this soon after
// was meant for what was there before.
const TOO_SOON_MS = 500;
let cameUpAt = 0;

// Below this the window is a sheet at the screen's foot, which item_window.css places.
const COMPUTER_MIN_WIDTH = 768;
// What it keeps from the screen's edge, and from its cell above, below and beside.
const EDGE_GAP = 8;
const CELL_GAP = 4;
const SIDE_GAP = 6;

/**
 * The highest the window may start: under the top bar, which is stuck to the screen's top
 * and drawn over the window, so one placed any higher hides its name and its X.
 */
function popoverTopLimit() {
    const bar = document.querySelector('.shekel-navbar');
    const barBottom = bar ? Math.max(bar.getBoundingClientRect().bottom, 0) : 0;
    return barBottom + EDGE_GAP;
}

/** Keep a value between two others, the first winning where they cross. */
function within(least, value, most) {
    return Math.max(least, Math.min(value, most));
}

/**
 * Stand the window beside its cell and never over it (step#7135).
 *
 * Below the cell where it fits, else above, else to its right, else to its left.  Where it
 * fits nowhere it takes the larger of the two spaces above and below, no taller than that
 * space, and scrolls inside.  So what was pressed stays in view, and a second press in the
 * same place lands on the cell and not on a button of the window.
 *
 * Its height is asked of its content, which its own limit does not change.  Held by its
 * bottom edge when above: a window that grows as a part of it opens grows away from the cell.
 */
function applyDesktopPlacement(popover, cell) {
    const top = popoverTopLimit();
    const bottom = window.innerHeight - EDGE_GAP;
    const right = window.innerWidth - EDGE_GAP;
    const box = cell.getBoundingClientRect();
    const width = popover.offsetWidth;
    const borders = popover.offsetHeight - popover.clientHeight;
    const height = Math.min(popover.scrollHeight + borders, bottom - top);

    // A cell scrolled out of view leaves its window at the screen's edge.
    const below = Math.max(box.bottom + CELL_GAP, top);
    const above = Math.min(box.top - CELL_GAP, bottom);
    let isAbove = false;
    let left = within(EDGE_GAP, box.left, right - width);
    let topEdge = below;
    let room = bottom - top;

    if (below + height > bottom) {
        const besideRight = box.right + SIDE_GAP;
        const besideLeft = box.left - SIDE_GAP - width;
        if (above - height >= top) {
            isAbove = true;
        } else if (besideRight + width <= right || besideLeft >= EDGE_GAP) {
            left = besideRight + width <= right ? besideRight : besideLeft;
            topEdge = within(top, box.top, bottom - height);
        } else {
            isAbove = above - top > bottom - below;
            room = isAbove ? above - top : bottom - below;
        }
    }

    popover.style.setProperty('--item-window-room', room + 'px');
    popover.style.left = left + 'px';
    popover.style.top = isAbove ? 'auto' : topEdge + 'px';
    popover.style.bottom = isAbove ? (window.innerHeight - above) + 'px' : 'auto';
}

/** Whether the window is a sheet at the screen's foot, not a box beside its cell. */
function isSheet() {
    return window.innerWidth < COMPUTER_MIN_WIDTH;
}

/** Leave the window's place to the stylesheet. */
function clearPlacement(popover) {
    popover.style.top = '';
    popover.style.left = '';
    popover.style.bottom = '';
}

/**
 * Place the open window again: as a part of it opens, as the browser's window changes size,
 * and as the page scrolls, since it is fixed to the screen and its cell is not.  One narrowed
 * to a phone's width becomes a sheet; one a phone's row opened has no cell to stand beside.
 */
function repositionActivePopover() {
    if (!activePopover || !activePopoverAnchor) return;
    if (isSheet()) clearPlacement(activePopover);
    else applyDesktopPlacement(activePopover, activePopoverAnchor);
}

/** Follow the window's own size and the page's; closeFullEdit() ends it. */
function attachPopoverResizeHandling() {
    repositionActivePopover();
    activePopoverResizeObserver = new ResizeObserver(repositionActivePopover);
    activePopoverResizeObserver.observe(activePopover);
    window.addEventListener('resize', repositionActivePopover);
    window.addEventListener('scroll', repositionActivePopover, { passive: true });
}

/**
 * Make ready for the window of what was pressed: shut the one before it, mark the cell it
 * stands beside, or shade the page behind a phone's sheet.
 *
 * Returns the window's element, or null when there is none to open: one still waiting for
 * its answer stays (closeFullEdit).
 */
function positionPopover(opener) {
    const popover = document.getElementById('txn-popover');
    if (!popover || !closeFullEdit()) return null;
    saysRefusals = Boolean(opener.closest('.mobile-card-wrapper') || opener.dataset.box);
    // A paycheck's date is in its column's heading.
    activePopoverAnchor = opener.closest('td, th');
    if (activePopoverAnchor) activePopoverAnchor.classList.add('item-window-open');

    if (isSheet()) {
        const backdrop = document.createElement('div');
        backdrop.className = 'bottom-sheet-backdrop';
        backdrop.id = 'bottom-sheet-backdrop';
        backdrop.addEventListener('click', closeFullEdit);
        document.body.appendChild(backdrop);
        clearPlacement(popover);
        cameUpAt = performance.now();
    }
    return popover;
}

// The second press of an impatient finger lands on whatever has come up under it, a button that
// pays or the shade that shuts the sheet: too soon after, it does nothing.  A key's click,
// which counts 0, was meant.  Its "mousedown" too, which would put the keyboard in a box.
// Capture: before the button's own listeners.
['mousedown', 'click'].forEach(function(press) {
    document.addEventListener(press, function(e) {
        if (e.detail === 0 || e.timeStamp - cameUpAt > TOO_SOON_MS) return;
        if (!e.target.closest('#txn-popover, #bottom-sheet-backdrop')) return;
        e.preventDefault();
        e.stopPropagation();
    }, true);
});

/**
 * Give a phone's sheet its handle, which a finger drags down to shut it, and keep it above
 * the keyboard on the screen (the visualViewport's size, which a keyboard changes).
 *
 * Runs after the sheet's content is in, which would wipe the handle.  The listeners are
 * passive: `touch-action: none` on the handle (item_window.css) already keeps the browser
 * from taking the drag for a scroll.  Dragged past 30% of its height it shuts; less, and
 * the style's transition puts it back.
 *
 * The keyboard's listener is kept on `popover._adjustForKeyboard` for closeFullEdit().
 */
function applyMobileBottomSheetBehavior(popover) {
    if (!isSheet()) return;

    const handle = document.createElement('div');
    handle.className = 'bottom-sheet-handle';
    popover.insertBefore(handle, popover.firstChild);

    let startY = 0;
    let currentTranslate = 0;
    let popoverHeight = 0;

    handle.addEventListener('touchstart', function(e) {
        startY = e.touches[0].clientY;
        popoverHeight = popover.offsetHeight;
        popover.classList.add('dragging');
    }, { passive: true });

    handle.addEventListener('touchmove', function(e) {
        // Down only: a drag up must not lift the sheet off the screen's foot.
        currentTranslate = Math.max(e.touches[0].clientY - startY, 0);
        popover.style.transform = 'translateY(' + currentTranslate + 'px)';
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
            popover.style.bottom = (window.innerHeight
                - window.visualViewport.height
                - window.visualViewport.offsetTop) + 'px';
        };
        window.visualViewport.addEventListener('resize', adjustForKeyboard);
        popover._adjustForKeyboard = adjustForKeyboard;
    }
}

// The boxes a person types in, in an item's window.
const TYPED_BOXES = 'input[type="number"], input[type="text"], select';

/**
 * Put the keyboard in the window.
 *
 * On a computer in the first box a person can type in, its figure picked out so the next
 * digits replace it: a box the bank fills is turned off (ruling#7314), and one folded away is
 * not on the screen.  With none, and on a phone, where a box would raise the keyboard over
 * the sheet, the window itself.  It is left at its top: what stands above the box is what it
 * was opened to read.
 */
function focusTheWindow(popover, selector) {
    const boxes = Array.from(popover.querySelectorAll(selector || TYPED_BOXES));
    const first = isSheet() ? undefined : boxes.find(function(box) {
        return !box.disabled && box.offsetParent !== null;
    });
    (first || popover).focus({ preventScroll: true });
    if (first && first.matches('input')) first.select();
}

/**
 * Put the fetched window on the page and wire it up.
 *
 * @param {HTMLElement} popover - The #txn-popover element.
 * @param {string} html - The fetched partial.
 * @param {{hxTarget?: string, focusSelector?: string}} options - As openItemWindow's.
 */
function renderPopoverContent(popover, html, options) {
    popover.innerHTML = html;
    popover.classList.remove('d-none');
    activePopover = popover;
    popover.setAttribute(
        'aria-label', popover.querySelector('[data-item-name]').dataset.itemName);

    if (isSheet()) {
        document.body.style.overflow = 'hidden';
        applyMobileBottomSheetBehavior(popover);
        cameUpAt = performance.now();
    }

    // Before htmx reads the form.
    if (options.hxTarget) {
        popover.querySelector('form').setAttribute('hx-target', options.hxTarget);
    }
    htmx.process(popover);

    attachPopoverResizeHandling();
    focusTheWindow(popover, options.focusSelector);

    // After a tick, so the press that opened it is not heard as one outside it.
    setTimeout(function() {
        document.addEventListener('click', handleClickOutside);
    }, 0);

    const wrapper = document.querySelector(SCROLLS_ITS_CELLS);
    if (wrapper) wrapper.addEventListener('scroll', closeFullEdit);
}

/**
 * Open the window of what was pressed.
 *
 * @param {Element} opener - What was pressed: an amount, a row, a box's three dots.
 * @param {string} url - Where the window is fetched.
 * @param {{hxTarget?: string, focusSelector?: string, onClose?: Function}} [options]
 *   hxTarget: where the form's answer lands, for a form that cannot say it itself.
 *   focusSelector: the boxes the keyboard may start in.
 *   onClose: run once the window shuts.
 */
// biome-ignore lint/correctness/noUnusedVariables: grid_edit.js and payday_window.js call it; biome parses each file as a module and cannot see the cross-<script> usage.
function openItemWindow(opener, url, options) {
    const wants = options || {};
    const popover = positionPopover(opener);
    if (!popover) return;
    activePopoverOnClose = wants.onClose || null;

    activePopoverFetchController = new AbortController();
    fetch(url, {
        headers: { 'HX-Request': 'true' },
        signal: activePopoverFetchController.signal
    })
    .then(function(answer) {
        // The page of a sign-in or a fault is never put in the window as if it were one.
        if (!answer.ok) throw new Error('the window was refused: ' + answer.status);
        return answer.text();
    })
    .then(function(html) {
        renderPopoverContent(popover, html, wants);
    })
    .catch(function(err) {
        // A newer open, or a close, stopped this one: no fault.
        if (err.name === 'AbortError') return;
        console.error('Shekel: the item window failed to load', err);
        closeFullEdit();
    });
}

/**
 * Shut the window and undo what opening it set up.
 *
 * One that says its own refusals stays while a press in it is unanswered, since there is
 * nowhere else to say one; a sheet being dragged shut goes back up.  Closed after a press that
 * did not go through, it reads the page again, which may show what is no longer so.  One that
 * did is drawn by its own answer and mobile_grid.js's read, or says itself that the page must
 * be read again, as a computer's does.
 *
 * Returns whether it closed.
 */
function closeFullEdit() {
    if (saysRefusals && activePopover && waitingPresses.size) {
        activePopover.style.transform = '';
        return false;
    }

    if (activePopoverFetchController) {
        activePopoverFetchController.abort();
        activePopoverFetchController = null;
    }

    const backdrop = document.getElementById('bottom-sheet-backdrop');
    if (backdrop) backdrop.remove();
    document.body.style.overflow = '';

    // Before the content goes, whose last change of size would place it again.
    if (activePopoverResizeObserver) {
        activePopoverResizeObserver.disconnect();
        activePopoverResizeObserver = null;
    }
    window.removeEventListener('resize', repositionActivePopover);
    window.removeEventListener('scroll', repositionActivePopover);

    const popover = document.getElementById('txn-popover');
    if (popover) {
        if (window.visualViewport && popover._adjustForKeyboard) {
            window.visualViewport.removeEventListener('resize', popover._adjustForKeyboard);
            delete popover._adjustForKeyboard;
        }
        popover.style.transform = '';
        popover.style.bottom = '';
        popover.classList.add('d-none');
        popover.innerHTML = '';
    }
    if (activePopoverAnchor) activePopoverAnchor.classList.remove('item-window-open');
    activePopover = null;
    activePopoverAnchor = null;

    const onClose = activePopoverOnClose;
    activePopoverOnClose = null;
    if (onClose) onClose();
    document.removeEventListener('click', handleClickOutside);

    const wrapper = document.querySelector(SCROLLS_ITS_CELLS);
    if (wrapper) wrapper.removeEventListener('scroll', closeFullEdit);

    saysRefusals = false;
    readThePageIfOwed();
    return true;
}

// Every request of such a window says so: the server says a refusal in it then
// (routes/_refused_press.py, SAID_IN_THE_WINDOW_HEADER -- the two names must stay in sync).
document.addEventListener('htmx:configRequest', function(e) {
    if (saysRefusals && activePopover?.contains(e.target)) {
        e.detail.headers['Shekel-Said-In-The-Window'] = '1';
        e.detail.timeout = LONGEST_WAIT_MS;
    }
});

// A press waits until its request ends, one in the window and the Undo of the short message
// a press leaves behind (_act_said.html).  The REQUEST is asked: htmx tells the button,
// which another press's answer may have redrawn away, or the message's six seconds.
// "readystatechange" comes before htmx handles the answer, "loadend" after.
document.addEventListener('htmx:beforeRequest', function(e) {
    const inWindow = Boolean(activePopover?.contains(e.target));
    if (!inWindow && !e.target.closest('#act-said')) return;
    if (e.detail.requestConfig.verb === 'get') return;
    const press = e.detail.xhr;
    const button = e.target;
    const saidHere = inWindow && saysRefusals;
    let holder = null;
    waitingPresses.add(press);
    press.addEventListener('readystatechange', function() {
        if (press.readyState !== XMLHttpRequest.DONE) return;
        waitingPresses.delete(press);
        // Refused, the item changed since the page was drawn; lost (0), it may have been stored.
        if (saidHere && (press.status < 200 || press.status >= 300)) pageReadOwed = true;
        if (!button.isConnected) holder = putBackUnseen(button);
    });
    press.addEventListener('loadend', function() {
        holder?.remove();
        readThePageIfOwed();
    });
});

// An answer lands in the window on the screen.  Two purchases pressed one after the other
// were each sent from it, and the first answer draws it again: the second's would land in
// the one that was taken away, and what it saved would look unsaved.
document.addEventListener('htmx:beforeSwap', function(e) {
    if (!activePopover) return;
    const shown = document.getElementById(e.detail.target.id);
    if (activePopover.contains(shown)) e.detail.target = shown;
});

// A press answered with the window drawn again, a purchase's or one refused as out of date,
// leaves the keyboard nowhere, and what the answer says can stand above what is in view.  A
// line of a box's list, and the way back to it, put another window in its place.
document.addEventListener('htmx:afterSwap', function(e) {
    if (!activePopover?.contains(e.target) || !e.target.matches('.item-window')) return;
    activePopover.setAttribute('aria-label', e.target.dataset.itemName);
    if (e.detail.requestConfig.verb === 'get') cameUpAt = performance.now();
    focusTheWindow(activePopover);
    const says = e.target.querySelector('#popup-refusal [role="alert"]');
    if (says) says.scrollIntoView({ block: 'nearest' });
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
// would miss, and for a window that stays on the screen, whose typing it would throw away:
// one opened since, and one its own press only draws again.
document.addEventListener('gridRefresh', function(e) {
    pageReadOwed = waitingPresses.size > 0 || Boolean(
        activePopover && !endsTheWindow(e.target) && !isUndoneOverAList(e.target));
    if (pageReadOwed) e.stopPropagation();
}, true);

/**
 * Whether *pressed* is a message's Undo, and the open window the list of what a box holds.
 *
 * The press taken back is most likely one of that list's own, which would go on saying Paid
 * beside a total that is no longer so (step#6532).  Nothing is typed in a list, so the page is
 * read at once, as after any other Undo, and the list goes with it.
 */
function isUndoneOverAList(pressed) {
    return Boolean(pressed.closest('.act-said') && activePopover.querySelector('#box-window'));
}

/**
 * Whether the open window is done with once *pressed* is answered: a press in it, but for a
 * purchase's, which draws the window again for the next one.
 */
function endsTheWindow(pressed) {
    if (!activePopover.contains(pressed)) return false;
    const lands = pressed.closest('[hx-target]');
    const drawn = lands && activePopover.querySelector(lands.getAttribute('hx-target'));
    return !drawn?.matches('.item-window');
}

/** Read the page again if a press asked for it and nothing is left to wait for. */
function readThePageIfOwed() {
    if (pageReadOwed && !waitingPresses.size && !activePopover) {
        htmx.trigger(document.body, 'gridRefresh');
    }
}

/**
 * Shut the window at a press anywhere else.
 *
 * Not at one in the app's question window (_confirm_modal.html), which stands outside this
 * one: shutting it there would take away the very button the answer is for, or the purchase
 * list an answered delete lands in (plan step bank_import:X-gb).  Nor at the short message
 * of the press before (_act_said.html): what is typed here stays when its Undo is pressed.
 */
function handleClickOutside(event) {
    if (event.target.closest('.modal, .modal-backdrop, #act-said')) return;
    if (activePopover && !activePopover.contains(event.target)) closeFullEdit();
}

document.addEventListener('click', function(e) {
    if (e.target.closest('[data-action="close-popover"]')) closeFullEdit();
});
