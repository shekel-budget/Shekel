"""
Shekel Budget App -- Transfer Service

The single point of enforcement for all transfer mutations.  Every code
path that creates, updates, or deletes a transfer MUST go through this
package.  Direct ORM manipulation of budget.transfers is forbidden
outside it and the transfer recurrence engine (which delegates
to this service for the final insert step).

The transfer rules are CLAUDE.md's (the end of its Architecture section).  A
transfer is one row: no transaction can name one, the transactions table
having no transfer column since plan step ``balance:X-bi-6-5``, and the
database refuses the states its
sides' payment records may not reach (the side keys, and the deferred rules in
``app/side_band_infrastructure.py`` and
``app/deleted_row_infrastructure.py``).  A settled transfer's amount is
stored once, on the transfer (``settled_figure``, plan step
``balance:X-bi-6-4d-2``), and the side-band rule's figure arm ties it to the
records and the status at commit.  The one rule the database cannot refuse is
kept here: every write of a transfer goes through this package.  Plan step
``balance:X-eu`` makes it structural.

**Why it is a PACKAGE, and it is findings N-152 / N-156 ANSWERED rather
than deferred again.**  This was one module and four ``_transfer_*``
siblings beside it in ``app/services/``.  The module reached pylint's
1000-line ceiling at plan step X-aj1 (**N-145**), was taken to 987 by
extracting the status appliers, and **N-152** recorded that 13 lines of
headroom is not a solution -- naming the structural answer in the same
sentence: *a PACKAGE, one private leaf per verb*.  **N-156** records the
same class for the second module the ceiling split, and **N-201** / the
pay-calendar arc's **P31** record it for a third and a fourth.  Plan step
X-f2-c3 is the change that had to buy the room -- a transfer's settle rule
becomes structural here -- so it makes the shape rather than shaving prose a
fifth time.

Two things follow from the package that a flat module could not have:

* **The four siblings are now genuinely private.**  As
  ``app.services._transfer_status`` and friends they were private to
  ``app.services``, so any module in that package could import them and the
  ``shekel-private-module-import`` checker (W9910) would say nothing.  Inside
  this package the boundary is the one the name always claimed.
* **The W9907 status allowlist NARROWED from a module to a leaf.**  It read
  ``app.services.transfer_service``, and :func:`_module_in_allowlist` matches a
  package prefix, so leaving it would have silently widened the fence over
  eight modules.  It now names :mod:`._create` alone -- the only leaf holding
  the CONSTRUCTOR write (``create_transfer``'s; the second, the shadow
  constructor, went with the shadows at plan step X-bi-6-4d-2) that holds it
  open, which plan step X-aj2 replaces.

**A transfer's SETTLE is a rule of this package, not of the doors that ask for
one, and it has a NAME** (plan step X-f2-c3, ruling **R-FA**).  FOUR doors can
move a transfer into the settled band and exactly one of them froze an
auto-derived loan payment's live cash -- so the same payment booked one figure
through the grid and another through the transfers page, which is finding
**N-219**'s shape on this table.  Three entry points answer it, and the split is
``transaction_service``'s exactly:

* :func:`settle_transfer` is the VERB -- "this transfer reached the bank" --
  and it is what a door that means only that calls.  Its rules are
  :mod:`._settle`'s: the amount, each side's settle day, and whether a submitted
  figure is a human's CORRECTION or the panel's own prefill echoed back.
* :func:`undo_transfer` is its opposite, and the only other named one: "take
  that payment back" (step#6229).
* :func:`update_transfer` takes an arbitrary field bag and DISPATCHES to the
  same act when one of those fields settles the row, so a fifth door cannot be
  written without the rule.

What a tick will book on a transfer LEG is its transfer's answer from
``transaction_service.settle_amounts_by_key`` (**ruling#1983**: a leg is
offered at its parent's answer, the one composition the verb books through),
for the screens that must display the figure the verb is about to record (the
reconcile panel's offer and the statement matcher's);
:func:`record_leg_clearing` records which statement showed one.
``leg_settle_amount`` published it here, a twin of that composition, until
the ruling's settle fold.  The verb itself
answers whether a human's figure was booked, so the panel's count and the
column's contents come from one act rather than from two askings.

**The public surface is this module and ``__all__`` is it.**  A leaf is
private; a caller outside the package depends on the names below.

Architecture:
  - No Flask imports.  Receives plain data, returns ORM objects or
    raises exceptions.
  - All monetary arithmetic uses Decimal.
  - Flushes to the session but does NOT commit.  The caller owns the
    database transaction boundary.
"""

from app.services.transfer_service._already_counted import PaymentCounted
from app.services.transfer_service._balance_answer import (
    amount_sent,
    day_after_its_balance,
    days_a_statement_shows,
    record_answer,
    record_balance_answer,
)
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    AskedBeforePaid,
    BalanceAnswer,
    BalanceQuestion,
    balance_question,
)
from app.services.transfer_service._card_dates import dated_from
from app.services.transfer_service._create import (
    TransferSpec,
    create_transfer,
)
from app.services.transfer_service._delete import delete_a_month, delete_transfer
from app.services.transfer_service._matched_line import (
    LineAsks,
    line_asks,
    settle_as_said,
)
from app.services.transfer_service._placed import (
    answers_none_once_moved,
    file_every_transfer,
    follow_its_paycheck,
    meets_an_undated_sibling,
    re_date,
    take_into_the_line,
    take_out_of_the_line,
    take_the_places_away,
    transfer_dates_after_move,
)
from app.services.transfer_service._goal_sides import write_definition_sides
from app.services.transfer_service._open_drop import WentDown, went_down
from app.services.transfer_service._opening_retyped import (
    RetypeAnswer,
    TransferAsked,
    TransfersUnanswered,
    ask_again_of_the_opening,
)
from app.services.transfer_service._opening_question import (
    OpeningQuestion,
    OpeningUnanswered,
    an_opening_lacked_a_transfer,
    hear_what_was_left,
    opening_asked_of_a_line,
    openings_left_to_ask,
    opening_questions,
)
from app.services.transfer_service._paying_balance import (
    PayingQuestion,
    paying_question,
)
from app.services.transfer_service._payoff_move import PayoffMove, payoff_moves
from app.services.transfer_service._press_paid import press_paid
from app.services.transfer_service._repeat import (
    date_transfers_of_a_new_repeat,
    undate_transfers_of_a_stopped_repeat,
)
from app.services.transfer_service._restore import (
    hide_transfer,
    put_a_hidden_one_on,
    restore_transfer,
)
from app.services.transfer_service._side_days import SideDay
from app.services.transfer_service._settle import (
    record_leg_clearing,
)
from app.services.transfer_service._typed_balance import (
    PaymentAnswer,
    PaymentAsked,
    PaymentsAsked,
    PaymentsUnanswered,
    YesAsks,
    payments_asked,
    record_answers_left,
    record_payment_answers,
    still_asked,
)
from app.services.transfer_service._undo import undo_transfer
from app.services.transfer_service._update import (
    settle_transfer,
    update_transfer,
)
from app.services.transfer_service._validation import (
    accounts_a_transfer_may_leave,
    reject_unmodeled_source,
    unmodeled_source_refusal,
)
from app.services.transfer_service._waiting import MayBeSent, may_be_sent_from

__all__ = [
    "AnswerRefused",
    "AskedBeforePaid",
    "BalanceAnswer",
    "BalanceQuestion",
    "LineAsks",
    "MayBeSent",
    "OpeningQuestion",
    "OpeningUnanswered",
    "RetypeAnswer",
    "TransferAsked",
    "TransfersUnanswered",
    "an_opening_lacked_a_transfer",
    "ask_again_of_the_opening",
    "PaymentAnswer",
    "PaymentAsked",
    "PaymentCounted",
    "PaymentsAsked",
    "PaymentsUnanswered",
    "PayingQuestion",
    "PayoffMove",
    "SideDay",
    "TransferSpec",
    "WentDown",
    "YesAsks",
    "accounts_a_transfer_may_leave",
    "amount_sent",
    "answers_none_once_moved",
    "balance_question",
    "create_transfer",
    "date_transfers_of_a_new_repeat",
    "dated_from",
    "day_after_its_balance",
    "days_a_statement_shows",
    "delete_a_month",
    "delete_transfer",
    "file_every_transfer",
    "follow_its_paycheck",
    "hide_transfer",
    "hear_what_was_left",
    "line_asks",
    "may_be_sent_from",
    "meets_an_undated_sibling",
    "opening_asked_of_a_line",
    "openings_left_to_ask",
    "opening_questions",
    "paying_question",
    "payments_asked",
    "payoff_moves",
    "press_paid",
    "put_a_hidden_one_on",
    "re_date",
    "record_answer",
    "record_answers_left",
    "record_balance_answer",
    "record_payment_answers",
    "restore_transfer",
    "record_leg_clearing",
    "reject_unmodeled_source",
    "settle_as_said",
    "settle_transfer",
    "still_asked",
    "take_into_the_line",
    "take_out_of_the_line",
    "take_the_places_away",
    "transfer_dates_after_move",
    "undate_transfers_of_a_stopped_repeat",
    "undo_transfer",
    "unmodeled_source_refusal",
    "update_transfer",
    "went_down",
    "write_definition_sides",
]
