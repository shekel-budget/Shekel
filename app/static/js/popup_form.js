// What the open window's form does before a press is sent: opens and shuts the parts folded
// away in it, follows the amount and the account typed, shows the box the browser refuses,
// ignores the second press of the double click that opened it, holds a press that has
// nowhere to put a day typed for a payment, and keeps what is typed around a purchase.
//
// The window itself, and what becomes of a press once sent, are item_window.js's.

// --- The folded parts (templates/item_window/_macros.html) ---

/** Show or shut one part.  One is open at a time, but for the one it stands inside. */
function showFold(part, shown) {
    activePopover.querySelectorAll('[data-fold-body]').forEach(function(other) {
        if (other !== part && !other.contains(part)) other.hidden = true;
    });
    part.hidden = !shown;
    activePopover.querySelectorAll('[data-fold]').forEach(function(button) {
        const its = document.getElementById(button.dataset.fold);
        button.setAttribute('aria-expanded', String(!its.hidden));
    });
}

document.addEventListener('click', function(e) {
    const button = e.target.closest('[data-fold]');
    if (!button || !activePopover || !activePopover.contains(button)) return;
    const part = document.getElementById(button.dataset.fold);
    showFold(part, part.hidden);
    if (part.hidden) return;
    part.scrollIntoView({ block: 'nearest' });
    // "Another one", the paycheck's: the button is shut away with its own part.
    if (button.dataset.thenFocus) document.getElementById(button.dataset.thenFocus).focus();
});

// --- The amount and the account the main button pays with ---

// "Only change the plan" is a choice once the amount is another than the one drawn.
document.addEventListener('input', function(e) {
    if (!e.target.matches('[data-amount]')) return;
    const only = e.target.form.querySelector('[data-amount-only]');
    only.hidden = Number(e.target.value) === Number(e.target.defaultValue);
});

// The green button names the account picked: "Paid from Savings".
document.addEventListener('change', function(e) {
    if (!e.target.matches('[data-tender]')) return;
    const named = e.target.form.querySelector('[data-tender-name]');
    if (named) named.textContent = e.target.selectedOptions[0].textContent;
});

// A box the browser refuses can stand in a part that is shut: the name emptied, or the
// day.  The browser can neither focus nor point at a box that is not drawn, so the press
// did nothing and said nothing (step#5160).  "invalid" reaches the box before the browser
// looks for the one to point at, so the part opened here is where it says why.  Capture:
// the event does not bubble.
document.addEventListener('invalid', function(e) {
    if (!activePopover || !activePopover.contains(e.target)) return;
    const part = e.target.closest('[data-fold-body]');
    if (part && part.hidden) showFold(part, true);
}, true);

// A double click is one act, on what its first press was on.  The window it opens
// can stand over the very spot pressed, and the second press would be its Paid's
// (step#4993): it does nothing there.  `detail` is the browser's own count of a
// pointer's presses in a row, so 1 begins an act, and a key's click, which counts 0,
// is never held.  Capture: before the button's own listeners.
let actBeganInCard = false;
document.addEventListener('click', function(e) {
    const inCard = Boolean(activePopover) && activePopover.contains(e.target);
    if (e.detail === 1) actBeganInCard = inCard;
    if (e.detail > 1 && inCard && !actBeganInCard) {
        e.preventDefault();
        e.stopPropagation();
    }
}, true);

// A day changed for the payment has nowhere to go in a press that makes none, a Save or a
// Move (step#5160).  The server refuses that press, and a refusal closes the window with
// every other box typed in it: the browser holds the press here instead, pointing at the
// day in the server's words.  Every press is judged again, so Paid, or the day put back,
// goes through.  Capture on "click": Enter clicks the form's first submit, and the browser
// checks the boxes only after the click.
document.addEventListener('click', function(e) {
    const button = e.target.closest('button[type="submit"]');
    if (!button || !button.form || !activePopover || !activePopover.contains(button)) return;
    const day = button.form.elements.moved_on;
    if (!day) return;
    const changed = day.value !== '' && day.value !== day.form.elements.moved_on_as_rendered.value;
    const pays = button.name === 'act'
        || button.form.querySelector('[data-marks-paid]:checked') !== null;
    day.setCustomValidity(changed && !pays ? day.dataset.unpaidSays : '');
}, true);

// --- An envelope's purchases (templates/item_window/_purchases.html) ---

/** What was typed in a form and not sent: each box of it that is not as it was drawn. */
function typedIn(form) {
    const asDrawn = form.cloneNode(true);
    asDrawn.reset();
    return Array.from(form.querySelectorAll('[id][name]')).filter(function(box) {
        const drawn = asDrawn.querySelector('#' + CSS.escape(box.id));
        return box.value !== drawn.value || box.checked !== drawn.checked;
    }).map(function(box) {
        return { id: box.id, value: box.value, checked: box.checked };
    });
}

/** Put one box's typing back, tell what follows it, and open the parts it stands in. */
function putBack(typed) {
    const box = document.getElementById(typed.id);
    // Gone, as the day of a whole close is once the envelope holds a purchase.
    if (!box) return;
    if (box.matches('[type="radio"], [type="checkbox"]')) box.checked = typed.checked;
    else box.value = typed.value;
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.dispatchEvent(new Event('change', { bubbles: true }));
    const parts = [];
    for (let part = box.closest('[data-fold-body]'); part;
        part = part.parentElement.closest('[data-fold-body]')) parts.unshift(part);
    parts.forEach(function(part) { showFold(part, true); });
}

// A purchase that was changed stays open until it is saved or shut, and says so
// (ruling#7433): opening another, or adding one, would redraw it and lose what was typed.
// Capture: a press held here is not one item_window.js should wait for.
document.addEventListener('htmx:beforeRequest', function(e) {
    const purchases = activePopover && activePopover.querySelector('[data-purchases]');
    if (!purchases || !purchases.contains(e.target)) return;
    const opened = purchases.querySelector('.item-window__opened');
    if (!opened || opened.contains(e.target) || e.target.matches('[aria-expanded="true"]')) return;
    const form = opened.querySelector('form');
    if (!typedIn(form).length) return;
    e.preventDefault();
    e.stopPropagation();
    const says = form.querySelector('[data-changed-says]');
    says.hidden = false;
    says.scrollIntoView({ block: 'nearest' });
}, true);

// The purchase just opened is brought into view whole, its Save and Delete with it.
document.addEventListener('htmx:afterSettle', function(e) {
    if (e.detail.requestConfig.verb !== 'get' || !activePopover?.contains(e.target)) return;
    const opened = e.target.querySelector('.item-window__opened');
    if (opened) opened.scrollIntoView({ block: 'nearest' });
});

// A purchase saved or deleted is answered with the whole window drawn again.  What was typed
// elsewhere in it and not sent, under Edit or for a new purchase, is kept over that.
let typedAround = [];
document.addEventListener('htmx:beforeSwap', function(e) {
    const sent = e.detail.requestConfig.elt;
    if (!sent.closest('[data-purchases]') || !e.detail.target.matches('.item-window')) return;
    // By its name: another press's answer may have drawn it again since it was sent.
    const saved = e.detail.xhr.status < 400 ? sent.id : null;
    typedAround = Array.from(e.detail.target.querySelectorAll('form'))
        .filter(function(form) { return form.id !== saved; })
        .flatMap(typedIn);
});
document.addEventListener('htmx:afterSwap', function(e) {
    if (!e.target.matches('.item-window')) return;
    const kept = typedAround;
    typedAround = [];
    kept.forEach(putBack);
});
