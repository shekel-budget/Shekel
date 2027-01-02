"""
Shekel Budget App -- Transaction Service

Cross-cutting transaction state-change helpers used by multiple
routes and services.  Each function mutates a Transaction in place
and leaves the session/commit lifecycle to the caller, matching the
pattern in ``app/services/entry_service.py``.

**Two settle entry points, and the difference is deliberate.**
:func:`settle_transaction` is ruling **R-FA**'s verb -- what settling a row
MEANS, amount and status and ledger together.  :func:`settle_from_entries` is
the envelope PRIMITIVE underneath it, and it stays public for
``carry_forward_service``, which settles a BATCH and names the row each
envelope's unspent budget rolls into (plan step ``balance:X-ax``).

**Beside them sits :func:`apply_requested_status`, which is not a settle entry
point but the route layer's ONE status entry point.**  A door states the status
the user asked for; that function decides what applying it means and dispatches
a settle to the verb.  It exists because a route was making that decision, and
making it wrong -- see finding **N-219**.

**THREE doors settle a transaction and all three are on the verb** (plan
step X-ap, finding **N-219**).  The grid's Mark Paid calls it, the reconcile
panel's tick calls it since plan step X-f2-c2, and the item window's Paid
reaches it through :func:`apply_requested_status` -- which the Status dropdown it
replaced (step#7758) did not, until X-ap.  That third door flipped the status through the status
seam and reconciled the ledger, but never consulted the entries, so an
envelope-tracked row with a `$25` purchase against a `$400` estimate booked
`$25` through Mark Paid and **`$400`** through the dropdown, from two controls
in the same card.  Ruling **R-FA** named "two route branches" and there were
three; the census is now closed and stated at :func:`apply_requested_status`.

**The rule this package holds is that a door states an INTENT and the service
decides what it costs.**  Every public function here is one of those decisions,
and none of them is reachable from a template or a form field.

**Why it is a PACKAGE, and it is the SAME finding as `transfer_service`'s.**
This was one module and it stood at 997 of pylint's 1000-line ceiling -- the
FIFTH module in this codebase to reach it after `transfer_service` (**N-152**),
the split that made `pay_period_locks` (**N-156**), `anchor_service`
(**N-201**) and `pay_period_write` (pay-calendar **P31**).  Every one of those
rows says the same thing: three lines of headroom is not a design, and the
structural answer is a package with one private leaf per verb.  Plan step
X-f2-c3 is the change that had to buy the room -- it publishes the figure a
tick will book (:func:`settle_amounts_by_key` since step#4093), so
the panel and the verb cannot show and book two different numbers
(**N-231**) -- so it makes the shape rather than shaving prose a fifth time.

TEN leaves, cut by what each DECIDES rather than by size:

* :mod:`._status_rules` -- which settled status a row's TYPE takes, what a
  dropdown may therefore offer, and what a status it posts back means;
* :mod:`._row_rules` -- what SHAPE a row is and what that shape FORBIDS: the
  predicate a screen reads before rendering an Actual box, the refusal it
  reads before rendering a delete control, and the guard every settle door
  shares.  Split off at plan step X-au-j, when the CC-payback
  refusal pushed ``_settle`` past the cap and this docstring's own sentence
  about headroom decided how;
* :mod:`._settle` -- what settling a row means: the amount and the verb.  The
  amount and the echo rule are asked of a PARENT, a row or a transfer
  (**ruling#1983**), so the transfer service's settle books and offers through
  them;
* :mod:`._envelope_close` -- the envelope primitive the verb calls when a row
  holds purchases and carry-forward calls directly, split off when plan step
  ``balance:X-ax`` took ``_settle`` past the cap;
* :mod:`._door` -- what a DOOR's requested status means, which is a settle for
  one direction and the mechanics alone for every other;
* :mod:`._credit` -- what pressing CREDIT means: a settle with the card as its
  tender, on the row's own day or the one its page typed, on the card it
  names or the one card it could mean (task#2929, task#3056); which
  rows offer it, and whether the C key and the palette press it at once or
  open the popover (task#3114);
* :mod:`._undo` -- what taking a paid row BACK means, a row on a card among
  them, and what that leaves the card in credit (step#6229, task#3095); and
  taking off a charge that was added to a bill already Paid (step#8039);
* :mod:`._reopen` -- which closed envelope a COMPANION may take back, and the
  same undo pressed by them (step#7082);
* :mod:`._card_day` -- the day money put on a CARD is dated, by Credit or by
  a Paid whose payment lands on the card (task#3234,
  ruling#3225): one leaf both read, since ``._credit`` enters the settle verb;
  and why an unpaid row can't be dated by its card's opening (finding#3037);
* :mod:`._delete` -- what REMOVING a row means: the sequence and its order,
  which existed twice until plan step ``bank_import:X-gb`` gave the delete
  route and ``statement_match``'s undo one verb to share.

**The public surface is this module and ``__all__`` is it.**
"""

from app.services.transaction_service._card_day import (
    credit_day,
    credit_settle_day,
    kept_out_of_the_opening,
    reject_a_new_row_the_opening_holds,
)
from app.services.transaction_service._credit import (
    credit_offered,
    credit_opens_the_popover_by_key,
    mark_as_credit,
)
from app.services.transaction_service._delete import (
    RowDeletion,
    delete_transaction,
    preview_deletion,
)
from app.services.transaction_service._door import (
    NOTHING_STATED,
    StatedRecord,
    apply_requested_status,
)
from app.services.transaction_service._envelope_close import settle_from_entries
from app.services.transaction_service._paid_day import correct_days_paid
from app.services.transaction_service._reopen import (
    companion_reopen_refusal,
    companion_reopen_refusals,
    reopen_for_a_companion,
)
from app.services.transaction_service._row_rules import (
    deletion_refusal,
    reject_unsettleable,
    settles_from_entries,
    states_no_amount,
)
from app.services.transaction_service._settle import (
    Settled,
    fixed_settle_amount,
    is_correction,
    further_payment_refusal,
    pay_further,
    pay_in_part,
    settle_amounts_by_key,
    settle_amounts_by_key_or_none,
    settle_as_the_line_says,
    settle_transaction,
    shown_another_amount,
)
from app.services.transaction_service._status_rules import (
    reject_mismatched_settled_status,
    settled_status_id,
    settled_status_member,
    verify_requested_status,
)
from app.services.transaction_service._undo import (
    LeftInCredit,
    payment_leaves_in_credit,
    take_back_further,
    undo_payment,
)

__all__ = [
    "LeftInCredit",
    "NOTHING_STATED",
    "RowDeletion",
    "Settled",
    "StatedRecord",
    "apply_requested_status",
    "companion_reopen_refusal",
    "companion_reopen_refusals",
    "correct_days_paid",
    "credit_day",
    "credit_settle_day",
    "credit_offered",
    "credit_opens_the_popover_by_key",
    "delete_transaction",
    "deletion_refusal",
    "preview_deletion",
    "fixed_settle_amount",
    "is_correction",
    "further_payment_refusal",
    "pay_further",
    "pay_in_part",
    "kept_out_of_the_opening",
    "mark_as_credit",
    "payment_leaves_in_credit",
    "reject_a_new_row_the_opening_holds",
    "reject_mismatched_settled_status",
    "reject_unsettleable",
    "reopen_for_a_companion",
    "settle_amounts_by_key",
    "settle_amounts_by_key_or_none",
    "settle_as_the_line_says",
    "settle_from_entries",
    "settle_transaction",
    "shown_another_amount",
    "settled_status_id",
    "settled_status_member",
    "settles_from_entries",
    "states_no_amount",
    "take_back_further",
    "undo_payment",
    "verify_requested_status",
]
