// What the open popup's form does with a press before it is sent: shows the box the
// browser refuses, ignores the second press of the double click that opened it, and
// holds a Save that has nowhere to put a day typed beside Credit.
//
// The popup itself, and what becomes of a press once sent, are grid_edit.js's.

// A box the browser refuses can sit folded under the card's "More options":
// the name emptied, or the due date.  The browser can neither focus nor point
// at a box that is not drawn, so the press did nothing and said nothing
// (step#5160).  "invalid" reaches the box before the browser looks for the one
// to point at, so the fold opened here is where it says why.  Capture: the
// event does not bubble.
document.addEventListener('invalid', function(e) {
    if (!activePopover || !activePopover.contains(e.target)) return;
    const fold = e.target.closest('.collapse:not(.show)');
    if (fold) bootstrap.Collapse.getOrCreateInstance(fold, { toggle: false }).show();
}, true);

// A double click is one act, on what its first press was on.  The card it opens
// can stand over the very spot pressed, and the second press would be its Paid's
// or its Cancel's (step#4993): it does nothing there.  `detail` is the browser's
// own count of a pointer's presses in a row, so 1 begins an act, and a key's click,
// which counts 0, is never held.  Capture: before the button's own listeners.
let actBeganInCard = false;
document.addEventListener('click', function(e) {
    const inCard = Boolean(activePopover) && activePopover.contains(e.target);
    if (e.detail === 1) actBeganInCard = inCard;
    if (e.detail > 1 && inCard && !actBeganInCard) {
        e.preventDefault();
        e.stopPropagation();
    }
}, true);

// A day changed beside Credit is the payment's, so a Save that leaves the bill
// unpaid has nowhere to put it (step#5160).  The server refuses that Save, and
// a refusal closes the popup with every other box typed in it: the browser
// holds the press here instead, pointing at the day in the server's words.
// Every press of the form is judged again, so Paid, Credit or the day put back
// goes through.  Capture on "click": Enter clicks the form's first submit, and
// the browser checks the boxes only after the click.
document.addEventListener('click', function(e) {
    const button = e.target.closest('button[type="submit"]');
    if (!button || !button.form || !activePopover || !activePopover.contains(button)) return;
    const boxes = button.form.elements;
    const day = boxes.credit_on;
    if (!day) return;
    const changed = day.value !== '' && day.value !== boxes.credit_on_as_rendered.value;
    const settles = boxes.status_id.selectedOptions[0].hasAttribute('data-settles');
    const held = changed && button.name !== 'act' && !settles;
    day.setCustomValidity(held ? day.dataset.unpaidSays : '');
}, true);
