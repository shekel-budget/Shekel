"""
Shekel Budget App -- Statement Match: which of your rows a bank line IS.

**The app's own records of when money moved are guesses, and X-f6a-1 recorded
the answer without yet applying it.**  This package applies it.  Measured on
the developer's own 2026-08-16 SECU export against a production clone: of 58
bank lines an exact-amount predicate pairs uniquely with an app row, only 23
carry the day the app had recorded -- so 35 of 58 are corrections waiting to
happen, by as much as 8 days (finding **N-173**).

Plan step ``bank_import:X-f6a-2``, rulings **R-FS**, **R-FP** and **R-FV**.

The public surface, and what each piece is for:

* :class:`ReviewScope` -- ONE derivation of what a pass over one account may
  act on, built once by the route and threaded through everything below it.
  Plan step ``bank_import:X-f6a-3c-2`` exists because it was not: every act
  derived the account again for itself, at 3.593 s a time over the 215 acts the
  developer's own statement offers -- 12.88 minutes of derivation to work one
  statement, against 5.80 s for the whole pass now.
* :func:`review_set` -- one pass over an account's lines: what the app
  proposes, what it could not explain, and what is out of reach.  **It holds
  nothing already answered** (ruling **bank_import:R-GX**).  The Reconcile
  page, the import's own filing and every door that answers a line read it.
* :func:`merchant_directory` -- every merchant this account has ever seen and
  what the owner said about each, which is the DURABLE home for that answer
  (plan step ``bank_import:X-gk``, ruling **bank_import:R-IC**).  It needs no
  :class:`ReviewScope`.
* :func:`apply_reviewed` -- the one door a press on the page goes through.
  **It MOVES MONEY.**  It applies every act the press states, each in its own
  SAVEPOINT so a refused item leaves nothing behind and the rest still land,
  and reports what each one did (:class:`BatchOutcome`).  Nothing is applied
  that was not pressed (**R-FP**), but for what an import does by itself
  (:func:`file_new_swipes`), which goes through the same door.
* :func:`accept_match` -- one correspondence between things that already exist.
  Every member row reads the bank's posted day while they are matched.  A
  still-Projected row is settled on it; one recorded already keeps what the
  owner put down underneath (step#7252).
* :func:`create_purchase_from_line` -- ruling **R-FS**'s THIRD shape (plan step
  ``bank_import:X-f6a-3b``): a bank line the app has no row for BECOMES a
  purchase against a budget line the owner picks, or against one this door
  creates for it.  **It MOVES MONEY** in the other direction from the first --
  it records a movement the app did not have at all, where a match re-dates one
  it did.  It records the correspondence through the same function
  :func:`accept_match` does, so there is still exactly one place a match is
  written.
* :func:`add_charge_to_bill` -- a bank line that is another charge of a bill
  already Paid BECOMES one more payment of it (step#8039), so what a planned
  bill cost never comes out of Unplanned.  **It MOVES MONEY**, as the door
  above does.
* :func:`record_income_from_line` -- ruling **bank_import:R-GW** (plan step
  ``bank_import:X-gf-1``): a bank line of money COMING IN that no app row
  explains BECOMES an uncategorized income row, matched to itself.  **It MOVES
  MONEY**, and it is the mirror of the door above on the direction that had
  none: a purchase had to be an expense, so that one refused EVERY inflow, and
  a match refuses an empty side -- between them they left eight of the
  developer's own deposits, `$58.87`, with no act at all.
  (The purchase door refuses only the inflows no container answer claims since
  ruling **bank_import:R-II**, which took part of this door's own case with it:
  measured 2026-09-01, all 5 of the developer's card refunds under `$39.54`
  carry a container answer and are the purchase door's, leaving this one the 8
  dividends no rule claims.  :mod:`._income` carries the figures.)  The row it
  writes is the one a matched group's residual already used
  (``_uncategorized.mint_uncategorized``), so there is one writer of *the row
  bank evidence requires and the books do not hold*.
* :class:`MerchantAnswers` -- what the owner has SAID about this account's
  merchants, read once: the stated rules and the bars together, because one is
  built from the other and every write door wants both (plan step
  ``bank_import:X-gj-2b-2``).
* :class:`CreationBars` -- which of an account's merchants may NOT become
  purchases at all, and why (ruling **R-GJ**, plan step ``bank_import:X-ga``).
  Three bars: the owner answered *never a purchase*, a card's own statement
  calls the line a payment to that card, or a SOURCE files the
  merchant as a payment to a credit card and they have not answered for it at
  all.  A barred line is not offered a create control and is refused at the
  door; it is listed as a :class:`BarredLine`, and may still be matched to an
  item of the owner's.  Until this step one YTD pass recorded **`$7,412.94`**
  of card payments the app already held as ``CC Payback`` rows.
* :func:`file_new_swipes` -- the door an IMPORT opens, and the only one in the
  app that MOVES MONEY without a press (ruling **R-GH**, plan step
  ``bank_import:X-ge``).  It makes the matches it is sure of (step#7760,
  ruling#7756): a NEW line whose item is written down already, where a Yes
  would change nothing of the owner's and nothing else fits.  It adds a NEW line
  that is exactly the rest of a paid bill to that bill, as surely (step#8039,
  ruling#8048).  Then a standing
  merchant rule, which is the owner saying once where that merchant's money
  goes, turns a NEW line it answers for into a purchase.  Every match that
  would move an amount or a day they typed waits for its Yes.  The rules file a
  SUBSET of what :func:`review_set`
  offers a create control for and can never widen it, and
  :func:`import_filed_acts` is the statements page's list of what imports
  did, a :class:`FiledAct` each -- derived from what was stored
  (``filed_at_import``, **R-GT**) rather than flashed, so every filed line
  still carries :func:`release_match`'s undo after a reload.
* :func:`destinations_for` -- the budget lines that door may write into, which
  is the SAME set the screen offers, and :func:`current_destinations`, which
  narrows it to the rows that still take a purchase as a pass has left them.
  **What this exports is what something outside the package imports.**  Whether a
  bank line already explains a record is not here: ``money_moved`` answers it
  (:func:`app.services.money_moved.explained`).
* :func:`reconcile_page` and :func:`lines_now` -- everything the RECONCILE page draws, and
  any of its lines as the books hold them now, which is what a press answers with
  (step#7759).  :class:`Listed` says which answered lines it lists,
  :class:`FormEcho` what a refused press left on a line, and :func:`always_offers` which
  rule a saved line could become.
* :func:`preview_hand_build` -- what the rows ticked for a line come to RIGHT
  NOW, so ruling **R-FN**'s *a difference is a transaction the user
  accepts* has a figure to accept.  It runs the accept door's own reads and
  refusals without the writes, so the screen and the door cannot state
  different totals (plan step ``bank_import:X-f6d-4``).
* :func:`skip_line` and :func:`unskip_line` -- the FOURTH verb's two doors
  (plan step ``bank_import:X-gj-4a``, ruling **R-JG**): the owner decides a
  bank line is explained by nothing they budget for, and can decide otherwise
  again.  **They MOVE NO MONEY and can move none** -- the only table either
  writes is ``budget.statement_line_skips``, which holds no figure -- so the
  bank's record, the books and the difference between them are all exactly
  what they were; what changes is that :func:`review_set` stops asking.  A
  line carries at most ONE answer, so :func:`skip_line` refuses a line an
  accepted match already explains and ABSORBS a repeat of the same decision.
  **Where a recorded skip is FOUND and undone is the Reconcile page's Done
  list**, which :func:`reconcile_page` reads.
* :func:`awaiting_review_count` -- how many bank lines the review is still
  asking the owner about, which is the figure the GRID's bank control renders.
  Since plan step ``bank_import:X-gm`` it is ``len`` over
  :func:`~._undisposed.inbox_partition`, the SAME walk the Reconcile page draws
  its waiting lines from -- so a badge and the screen it links to cannot answer
  different questions.  It applied four predicates of its own until then, two
  of them SQL restatements of the pass's Python and one the pass did not have,
  and it read **27** where the page read **18**.
* :func:`release_match`, and :func:`release_matches` for the whole set a deleted
  import ends -- the undo.  It takes back what the matches said and what they
  made, and nothing else (step#7253), and answers with an :class:`UndoPlan`.
  :func:`what_became` reads each thing afterwards, for the question a page asks
  first, which is the same act done and taken back, and for the receipt.
* :data:`SOURCE_WORDS` -- what each statement source's own words say a line
  is (``._vocabulary``).  Exported for migration
  ``d98d419b349b``, which finds the cash back a card already holds by the same
  words the import reads, so the two cannot disagree about which lines those
  are.
* The value types :class:`MatchProposal`, :class:`MatchSubmission`,
  :class:`ReviewedRow`, :class:`ReviewedLine`, :class:`ReviewedDifference`,
  :class:`CandidateRow`,
  :class:`BankLine`,
  :class:`RowKind`,
  :class:`AcceptedMatch`,
  :class:`ReviewedBatch`, :class:`BatchOutcome`, :class:`ReviewSet`, and
  ruling **bank_import:R-GW**'s :class:`IncomeCreation`, :class:`RecordedIncome` and
  :class:`RecordableInflow`, and step#5047's :class:`TransferCreation`,
  :class:`LoanMonthAnswer` and :class:`MadeTransfer`, with
  :func:`loan_month_question`'s :class:`LoanMonthQuestion`, which month a
  payment into a loan pays, and :func:`transfer_question`'s
  :class:`TransferQuestion`, what a transfer asks once an account is
  picked, beside :class:`TransferEnds`, the accounts it may name (task#5274),
  and :func:`may_transfer`, whether a line may be made one, which the
  route drawing the question asks first (task#5698).

**Three rules this package is built on, each of them the developer's ruling of
2026-08-17 rather than an implementation choice:**

1. **A match is stored as IDENTITY and nothing else** (**R-FV**).  It ticks
   no record in a balance: a tick names a balance the owner asserted
   by hand, a bank line is not one, and what a tick records is derivable from the
   match once a statement carries the line.
2. **An unbalanced group is REFUSED and the difference is NAMED**, never
   apportioned and never absorbed by a tolerance.  6 of 16 payroll deposits on
   the developer's own statement sit `$0.05`-`$0.06` from the app's rows
   (finding **N-239**), and a tolerance would silence the instrument that
   found it.
3. **A match may SETTLE a still-Projected row**, because a statement is
   evidence that money moved.  11 rows inside the developer's own statement
   span had never been marked as having happened.

**Every proposal is a question** (**R-FP**) **but one that has a single answer**
(ruling#7756): an import makes the matches :mod:`._certain` says need nobody, each
with its Undo, and every other waits for the owner to accept it.
:mod:`._propose` cannot write at all.
"""

from ._accept import AcceptedMatch, accept_match
from ._adding import AddPass
from ._bars import (
    BarredLine,
    CreationBar,
    CreationBars,
    MerchantAnswers,
)
from ._release import release_match, release_matches
from ._became import Became, ShownBy, what_became
from ._undone import (
    Afterwards,
    FreedLine,
    KeptBy,
    Matched,
    Reading,
    UndoneItem,
    UndoneKind,
    UndoPlan,
)
from ._batch import Consent, ReviewedBatch, apply_reviewed
from ._came_back import (
    FormEcho,
    refusal_reasons,
    refused_adds,
    refused_matches,
    refused_transfers,
)
from ._container import MintedEnvelopes
from ._candidates import candidates_for
from ._create import create_purchase_from_line
from ._creations import (
    BILL_PREFIX,
    NEW_ENVELOPE,
    RECORD_AS_INCOME,
    BillCharge,
    ChargedToBill,
    CreatedPurchase,
    IncomeCreation,
    LoanMonthAnswer,
    NewEnvelope,
    PlaceIn,
    PurchaseCreation,
    PurchaseDestination,
    MadeTransfer,
    RecordedIncome,
    TransferCreation,
    parse_place_token,
    place_token,
)
from ._bill_charge import add_charge_to_bill
from ._destinations import current_destinations, destinations_for
from ._income import record_income_from_line
from ._loan_month import LoanMonthQuestion, loan_month_question
from ._naming import answer_by_name_again, answer_with_another
from ._transfer import TransferQuestion, make_transfer_from_line, transfer_question
from ._transfer_ends import TransferEnds, may_transfer
from ._leftovers import CreatableLine, RecordableInflow
from ._offers import (
    BankLine,
    MatchDays,
    MatchProposal,
    corrected_purchase_day,
    merchant_label,
)
from ._offered_rules import AlwaysOffer, always_offers
from ._outcome import BatchOutcome
from ._subjects import CandidateRow, Candidates, RowKind
from ._submission import (
    MatchSubmission,
    ReviewedDifference,
    ReviewedLine,
    ReviewedRow,
    as_reviewed,
    as_reviewed_line,
    row_tokens,
    rows_token,
)
from ._near import NEAR_MISS_BOUND
from ._pairing import DAY_WINDOW
from ._propose import ProposedMatches, propose
from ._placement import Placement, PlacementKind
from ._preview import DifferenceOption, HandTotals, preview_hand_build
from ._rules import (
    CONTAINER_ANSWERS,
    LinePipeline,
    StandingRule,
    RuleAnswer,
    RuleView,
    account_merchants,
    pipeline_for,
)
from ._item_lines import parse_item_token
from ._rule_submission import (
    RuleSubmission,
    rule_creating,
    rule_naming,
    rule_recording,
)
from ._stating import StatedRules, state_rules
from ._gaps import BooksBound, ReviewBounds
from ._reads import (
    ReviewSet,
    review_set,
)
from ._verdict import RuleVerdict
from ._sign import bank_figure
from ._section import (
    MerchantSummary,
)
from ._directory import (
    DIRECTORY_LIMIT,
    DirectoryAsk,
    MerchantDirectory,
    MerchantWanted,
    merchant_directory,
)
from ._scope import ReviewScope
from ._skipping import (
    SkippedLine,
    SkipRequest,
    skip_line,
    unskip_line,
)
from ._undisposed import awaiting_review_count
from ._panel import AddAct, AddTab, MatchCandidates
from ._named_rows import CardPicks
from ._opened import (
    MatchAsk,
    MatchReach,
    OpenedAsk,
    OpenedMatch,
    opened_match,
    proposed_submission,
    refused_match,
)
from ._verbs import Verb
from ._vocabulary import SOURCE_WORDS
from ._words import listed
from ._done import Listed
from ._page import LinesNow, ReconcilePage, lines_now, reconcile_page
from ._filed_acts import RECEIPT_LIMIT, FiledAct, import_filed_acts
from ._filing import (
    ImportFiling,
    WithheldLine,
    file_new_swipes,
)

__all__ = [
    "Afterwards",
    "Became",
    "FreedLine",
    "KeptBy",
    "Matched",
    "Reading",
    "ShownBy",
    "UndoneItem",
    "UndoneKind",
    "UndoPlan",
    "BILL_PREFIX",
    "NEW_ENVELOPE",
    "RECEIPT_LIMIT",
    "RECORD_AS_INCOME",
    "SOURCE_WORDS",
    "DIRECTORY_LIMIT",
    "FiledAct",
    "AcceptedMatch",
    "AddPass",
    "BankLine",
    "BatchOutcome",
    "CandidateRow",
    "Candidates",
    "CreatableLine",
    "RecordableInflow",
    "BillCharge",
    "ChargedToBill",
    "CreatedPurchase",
    "IncomeCreation",
    "BarredLine",
    "CreationBar",
    "CreationBars",
    "MerchantAnswers",
    "Consent",
    "DifferenceOption",
    "HandTotals",
    "DAY_WINDOW",
    "NEAR_MISS_BOUND",
    "MatchDays",
    "StandingRule",
    "MintedEnvelopes",
    "MerchantSummary",
    "MatchProposal",
    "MatchSubmission",
    "NewEnvelope",
    "PlaceIn",
    "Placement",
    "PlacementKind",
    "CONTAINER_ANSWERS",
    "LinePipeline",
    "RuleAnswer",
    "pipeline_for",
    "ImportFiling",
    "RuleVerdict",
    "RuleSubmission",
    "RuleView",
    "ProposedMatches",
    "PurchaseCreation",
    "RecordedIncome",
    "MadeTransfer",
    "LoanMonthAnswer",
    "LoanMonthQuestion",
    "TransferCreation",
    "TransferEnds",
    "TransferQuestion",
    "PurchaseDestination",
    "BooksBound",
    "ReviewBounds",
    "ReviewScope",
    "ReviewSet",
    "ReviewedBatch",
    "ReviewedDifference",
    "ReviewedLine",
    "ReviewedRow",
    "SkippedLine",
    "DirectoryAsk",
    "MerchantDirectory",
    "MerchantWanted",
    "AddAct",
    "AddTab",
    "MatchCandidates",
    "MatchAsk",
    "CardPicks",
    "MatchReach",
    "OpenedAsk",
    "OpenedMatch",
    "Verb",
    "RowKind",
    "AlwaysOffer",
    "StatedRules",
    "WithheldLine",
    "accept_match",
    "account_merchants",
    "answer_by_name_again",
    "answer_with_another",
    "apply_reviewed",
    "FormEcho",
    "refusal_reasons",
    "refused_adds",
    "refused_matches",
    "refused_transfers",
    "as_reviewed",
    "as_reviewed_line",
    "bank_figure",
    "awaiting_review_count",
    "candidates_for",
    "corrected_purchase_day",
    "always_offers",
    "add_charge_to_bill",
    "create_purchase_from_line",
    "record_income_from_line",
    "make_transfer_from_line",
    "transfer_question",
    "listed",
    "loan_month_question",
    "may_transfer",
    "current_destinations",
    "destinations_for",
    "parse_item_token",
    "parse_place_token",
    "place_token",
    "file_new_swipes",
    "merchant_directory",
    "merchant_label",
    "opened_match",
    "preview_hand_build",
    "proposed_submission",
    "refused_match",
    "propose",
    "reconcile_page",
    "ReconcilePage",
    "lines_now",
    "LinesNow",
    "Listed",
    "release_match",
    "release_matches",
    "review_set",
    "SkipRequest",
    "skip_line",
    "unskip_line",
    "what_became",
    "row_tokens",
    "rows_token",
    "import_filed_acts",
    "rule_creating",
    "rule_naming",
    "rule_recording",
    "state_rules",
]
