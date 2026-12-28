# Companion Page Audit

Diagnosis of the companion's page (`app/templates/companion/index.html`, served by
`app/routes/companion.py`) ahead of its first design round (step#7082). Same structure as the other
per-screen audits: per surface, what it should show, what the code produces, the divergence, and a
keep, fix or remove verdict.

Last evaluated: 2026-12-27, on `dev` at `c0494be5c`, on a same-day copy of production drawn at phone
size (390 px) in both themes. The repository is public, so no name and no amount from that copy is
here.

## The page's job

One question: **how much can I spend, on what, and when?** The companion is not the budget's keeper.
They open the page on a phone a few times a week, nearly always to add a purchase, and close an
envelope about once a month. They page back about as often as forward.

What stays out, by the owner's word: bills, balances, and anything that gives them more to do.

## What there is to show

Counted on the copy. The ratio is what the design has to answer:

- Every item visible to the companion is an expense. None is income.
- Three are in every paycheck. The others come once or twice a year.
- The 26 paychecks of the coming year hold 94 of their unpaid rows, and 16 of those are the
  occasional ones. In a plain list, 78 lines of the three everyday items bury them.
- An occasional item's due day is often a week or two after the payday that funds it. "When" is two
  days: when the money is there, and what it is for.

## Summary table

| # | Surface | Verdict | Severity |
| - | ------- | ------- | -------- |
| 1 | What is coming | add | high |
| 2 | The paycheck's header and arrows | keep | - |
| 3 | The Income section | remove when empty | medium |
| 4 | The Expenses heading and the category headings | remove | low |
| 5 | The figure on a closed card | fix | medium |
| 6 | "Mark Paid" on an envelope | fix | high |
| 7 | The open card's purchases | fix | medium |
| 8 | The add-purchase form | fix | high |

## What was picked, and what is drawn since step#7082

Picked from mockups on 2026-12-27 by the two people who use it (ruling#7345, ruling#7349):

- **What is coming** is a page of its own, "Coming up", behind a button at the top of this one: a
  heading for each paycheck, then every envelope in it, the occasional ones first, with the day one
  is for where that is not the payday. Three paychecks show; the rest of the year is one tap away.
- **A card says what is left**: "$22 left" over "of $80", or "$5 over" in red. The line under the
  bar and the "Remaining" row said it again, so they went.
- **"Close this envelope"** is a quiet link at the foot of an open card. It asks first, in place,
  and says where the money left goes. An envelope with nothing bought says "All spent, nothing to
  list" and asks whether to record all of it. A companion can undo either.
- **The add form is first in the card**, large, with a refund and another day behind a link.
- No heading is drawn over the envelopes, and no Income section unless an income item is visible.
- A warning that an envelope is running low was offered and declined.

The owner's phone page took the add form and what goes with it: "Bought so far" over the purchases,
room round them, and the form behind "Add a purchase to it" once an envelope is closed. Its figures,
its "Mark Paid" and its "Remaining" row are as they were.

Since step#6659 (ruling#7416, picked from mockups on 2026-12-28) a tap anywhere on a purchase opens
it, on both phones, and Delete is a full-width button under what opens, in place of a pencil and an
X 14 pixels wide and 8 apart. The form that opens is a thumb's size: 44 pixel boxes, "Credit card"
in place of "CC", and Save and Cancel in words. A tap on another purchase opens that one, unless the
open one was changed: then it stays, and says "Save or Cancel this one first." (ruling#7433). A
computer keeps the pencil and the X. So does a phone held sideways, which hers is not (ruling#7432).

## Surface 1: What is coming

- **Should show:** each envelope still to come, its amount and when.
- **Actually shows:** nothing. `companion_service.get_visible_transactions` reads the rows of one
  paycheck, so the only way forward is the arrow, one paycheck a press.
- **Verdict:** add. The list has to keep the everyday items from burying the occasional ones, and
  has to say both days where they differ.

## Surface 2: The paycheck's header and arrows

- **Should show:** which paycheck this is, and a way to the ones either side.
- **Actually shows:** that. The arrows are used in both directions.
- **Verdict:** keep. The dates are joined by a double hyphen, which reads as a typing slip.

## Surface 3: The Income section

- **Should show:** nothing, since no income is visible to the companion.
- **Actually shows:** a green "Income" heading over an empty card, on every paycheck.
  `grid/_mobile_this_period.html` is the owner's phone page, which always has income and draws the
  section without asking whether it holds a row.
- **Verdict:** remove when it is empty. An owner may still mark an income item visible, so it is
  drawn when it holds a row.

## Surface 4: The Expenses heading and the category headings

- **Should show:** their envelopes, three to six in most paychecks.
- **Actually shows:** a red "Expenses" heading, then the owner's category names over one or two
  cards each. They are how the owner files spending, and they push the envelopes down the page.
- **Verdict:** remove both here. The owner's phone page keeps them, where they head dozens of rows.

## Surface 5: The figure on a closed card

- **Should show:** what is left to spend.
- **Actually shows:** spent, a slash, and planned. What is left is worked out in the head or found
  by opening the card, though the producer already gives it (`entry_sums`, `left` and `over`).
- **Verdict:** fix, as a choice for the person who reads it.

## Surface 6: "Mark Paid" on an envelope

- **Should show:** what pressing it does.
- **Actually shows:** a bill's words, in the largest and brightest control on the page. On an
  envelope with purchases it closes the envelope at what was spent, and what is left goes back to
  checking, even where the envelope is set to carry over: Carry Forward moves unpaid envelopes
  alone. With no purchase recorded it books the whole plan as spent
  (`transaction_service/_settle.py`, `settle_transaction`), and the envelope then takes none.
  Neither is said, and the companion cannot undo either: only the owner may change a paid row.
- **Evidence:** the companion says they press it by accident while adding a purchase, and that the
  owner then has to undo it. It sits right under the add form. Of the ten envelopes the companion
  closed since June, the owner reopened three the same day.
- **Verdict:** fix. It stands apart from the add form, at the foot of the card, asks first and says
  where the money left goes, and the companion can undo it (ruling#7345). What closing does to the
  money is unchanged here. The owner's own "Mark Paid" stays as it is.

## Surface 7: The open card's purchases

- **Should show:** what was bought, and what can be changed.
- **Actually shows:** the lines run into the card's edge, with no padding. Under each purchase the
  bank has, the same two-line sentence says who can delete it (ruling#808), so nine purchases say it
  nine times. A paid card opens onto an empty grey bar, where its button was.
- **Verdict:** fix the padding, draw no bar with nothing in it, and say the sentence once for each
  envelope, with a lock on each purchase it is about (ruling#7345).

## Surface 8: The add-purchase form

- **Should show:** the shortest way to record a purchase.
- **Actually shows:** the form the owner has, below every purchase already there, so it moves
  further down as an envelope is used. The amount box is small, the card is a small checkbox marked
  "CC", and the button that saves is a small "+". Charge or refund, the date and every account the
  owner pays from take as much room as the amount.
- **Evidence:** all 75 purchases the companion has added were charges, and 73 carried the day they
  were added. The other two were dated five days back. They pay from checking or the credit card.
- **Verdict:** fix. The form comes first in an open envelope: a large amount, the store, one large
  button each for checking and the card, and a wide "Add purchase". A refund and another day stay,
  behind one small link. The owner's phone page gets the same form, with their other accounts behind
  the link (ruling#7345).
