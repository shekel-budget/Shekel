"""The budget schema's lookups: a row's status and type, an account's kind, goals and openings.

Split out of the flat ``app/enums.py`` at plan step **credit_card:CC-6** (see
:mod:`app.enums` for why).  Every class below stands exactly as it stood there,
but :class:`InterestAccrualConventionEnum`, which plan step recurrence:R16-d
added on ``dev`` while this split was on its branch, and which the merge of
the two set here beside :class:`CompoundingFrequencyEnum`, verbatim.
"""

import enum


class StatusEnum(enum.Enum):
    """Transaction status values.

    Values match ``ref.statuses.name`` after the Commit #1 migration
    renames the display names.

    **The SETTLED BAND HAS TWO MEMBERS -- Paid and Received -- and a THIRD is
    not how a row is frozen** (plan step **X-am**, ruling **balance:R-HA**,
    closing finding **N-177**).  A sixth member ``SETTLED`` sat here as the
    ARCHIVE: a terminal state the state machine gave no outgoing edge but
    itself, reachable only from the full-edit popover's Status ``<select>``.
    Nothing has ever carried it: 1,591 ``system.audit_log`` rows for the two
    status-bearing tables since 2026-05-07, including 229 DELETEs and 208
    status changes, name it NOWHERE -- which is what rules out a row that was
    archived and hard-deleted between snapshots -- and every snapshot that
    exists reads zero besides.  Its
    only content beyond ``DONE`` was *and you may never revert*, since
    ``is_immutable`` already locks a Paid row's fields.  It refused every act
    that CORRECTS a row (revert, re-price, add or remove a purchase, match a
    bank line) and permitted the one that DESTROYS it, because
    ``transaction_service.deletion_refusal`` never named it.

    **How firmly a settled row is known is PROVENANCE, and it already ships**:
    the bank line or the typed balance that showed its money, or its owner's own day
    (:class:`~app.models.financial_event.EventSide`), each correctable without destroying
    the row.  A status member is a cruder answer to the same question and the only
    one with no way back.

    ``pay_period_locks`` answers the neighbouring question -- whether a SPAN may
    still be rewritten -- but it is a read-only CLASSIFIER rather than a second
    place to store the fact, and it is not the row-level answer: no row-edit
    door consults it, and its ``SETTLED_TXN`` reason is itself DERIVED from
    ``settled_status_ids()``.  So the honest statement is narrower than *neither
    is a status*: the settled BAND is load-bearing everywhere, and what X-am
    refuses is a member INSIDE it whose distinct meaning is a lock.

    **Credit is not one** (step#1034, ruling#5810).  It was the status of a
    purchase bought on a card before a card could be an account; a Credit press
    stores the row Paid with its payment on the card now, and "Credit" is what
    the screen says of such a row (``grid_view_service.drawn_status``).
    """

    PROJECTED = "Projected"
    DONE = "Paid"          # Renamed from "done" -- expense has been paid
    RECEIVED = "Received"  # Income has been deposited
    CANCELLED = "Cancelled"


class TxnTypeEnum(enum.Enum):
    """Transaction type values.

    Values match ``ref.transaction_types.name`` after the Commit #2
    migration capitalizes the display names.
    """

    INCOME = "Income"
    EXPENSE = "Expense"


class AcctCategoryEnum(enum.Enum):
    """Account type category values.

    Groups account types into high-level buckets for dashboard layout
    and chart axis assignment.  Values match
    ``ref.account_type_categories.name``.
    """

    ASSET = "Asset"
    LIABILITY = "Liability"
    RETIREMENT = "Retirement"
    INVESTMENT = "Investment"


class AcctTypeEnum(enum.Enum):
    """Account type values.

    Values match ``ref.account_types.name`` after the Commit #2
    migration capitalizes the display names.  Each member maps 1:1
    to a row in the account_types table.
    """

    CHECKING = "Checking"
    SAVINGS = "Savings"
    HYSA = "HYSA"
    MONEY_MARKET = "Money Market"
    CD = "CD"
    HSA = "HSA"
    CREDIT_CARD = "Credit Card"
    MORTGAGE = "Mortgage"
    AUTO_LOAN = "Auto Loan"
    STUDENT_LOAN = "Student Loan"
    PERSONAL_LOAN = "Personal Loan"
    HELOC = "HELOC"
    K401 = "401(k)"
    ROTH_401K = "Roth 401(k)"
    TRADITIONAL_IRA = "Traditional IRA"
    ROTH_IRA = "Roth IRA"
    BROKERAGE = "Brokerage"
    PLAN_529 = "529 Plan"
    PROPERTY = "Property"


class GoalModeEnum(enum.Enum):
    """Savings goal amount mode values.

    Values match ``ref.goal_modes.name`` in the database.
    """

    FIXED = "Fixed"
    INCOME_RELATIVE = "Income-Relative"


class IncomeUnitEnum(enum.Enum):
    """Income multiplier unit values.

    Values match ``ref.income_units.name`` in the database.
    """

    PAYCHECKS = "Paychecks"
    MONTHS = "Months"


class RoleEnum(enum.Enum):
    """User role values.

    Values match ``ref.user_roles.name`` in the database.
    """

    OWNER = "owner"
    COMPANION = "companion"


class LoanAnchorSourceEnum(enum.Enum):
    """Loan anchor event source values (CRIT-02 / E-18).

    Distinguishes the origination event that every loan carries from
    user-initiated balance true-ups appended through the dashboard
    edit flow, and from the tracking-start assertion a mid-life-imported
    loan records so its ledger has a recent verified balance to reset
    at.  Values match ``ref.loan_anchor_sources.name``.
    """

    ORIGINATION = "origination"
    USER_TRUEUP = "user_trueup"
    # A mid-life loan's tracked balance: the operator started tracking an
    # already-amortizing loan and recorded its real balance as of a date
    # -- at setup, the balance the setup door asks for (plan step
    # recurrence:R20), or after the fact through the dashboard's
    # tracking-start form.  It is an ordinary balance ASSERTION
    # (is_opening=False) that RESETS the running balance at its own
    # date, exactly like a user true-up, whatever payments are recorded
    # around it.
    # It does NOT open the ledger: since plan step C1 the loan's ONE
    # opening is ALWAYS the synthesized ORIGINATION, because opening at
    # a mid-life tracking start read the loan out of existence for its
    # whole pre-tracking window (finding B-11, a false $0.00 that made
    # the year-end summary report negative principal paid on real data).
    # See ``app.services.loan_loaders.load_loan_anchor_facts``.
    TRACKING_START = "tracking_start"


class AccountOpeningSourceEnum(enum.Enum):
    """Where an ``account_openings`` row's figure CAME FROM (plan step X-f3c-2a).

    An account's opening equity is what it held before its records begin, and
    the two members answer the one question a reader of that figure has: did a
    HUMAN state it, or did the app compute it?  The distinction is financial
    rather than clerical.  A ``MIGRATION_DERIVED`` figure is the pre-X-f3c-2a
    inferred rule frozen -- the earliest assertion minus the movements it
    already contained -- and finding **N-275** measures one of them wrong by
    ``$436.05`` (account 1's opening asserts ``$2,746.58`` for 2026-03-27 where
    the bank's own closing that day is ``$3,182.63``).  A ``USER_DECLARED``
    figure is one somebody actually asserted.  Reading which is which off the
    row is what lets a later surface say "this opening has never been
    confirmed" instead of presenting a guess and a fact identically.

    Values match ``ref.account_opening_sources.name``.  The loan twin is
    :class:`LoanAnchorSourceEnum`, and the shape is deliberately the same: a
    typed provenance column on an append-only balance record, resolved through
    ``ref_cache`` and compared by ID.
    """

    # The figure a human stated: an account's declared opening balance at
    # creation -- which IS its opening equity, because a just-created account
    # has no records for the assertion to already contain -- or an owner
    # correcting that figure later (plan step X-f3c-2b-2a).  Both reach
    # ``opening_service.stage_account_opening``, the table's ONE writer.
    USER_DECLARED = "user_declared"
    # The figure the X-f3c-2a migration computed for an account that already
    # existed, from the posted ledger's own ``account_opening`` entry.  It
    # reproduces what every balance already rested on, so the migration moves
    # ``$0.00`` -- but it is a DERIVATION preserved, not an observation, which
    # is exactly what N-275 is about.
    MIGRATION_DERIVED = "migration_derived"


class EmployerContributionTypeEnum(enum.Enum):
    """Employer retirement-contribution type values (#38).

    Selects the employer-contribution formula the growth engine
    applies to an investment/retirement account: no employer
    contribution, a flat percentage of gross pay, or a match of the
    employee's contribution up to a cap.  Values match
    ``ref.employer_contribution_types.name``.
    """

    NONE = "none"
    FLAT_PERCENTAGE = "flat_percentage"
    MATCH = "match"


class CompoundingFrequencyEnum(enum.Enum):
    """Interest compounding frequency values (#38).

    Selects the per-period compounding formula the interest
    projection engine applies to an interest-bearing account.  Values
    match ``ref.compounding_frequencies.name``.
    """

    DAILY = "daily"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"


class InterestAccrualConventionEnum(enum.Enum):
    """HOW interest accrues on a balance over a window (plan step **recurrence:R16-d**).

    A loan's convention is a fact of its NOTE, so it is a value on the loan
    (``budget.loan_params.interest_accrual_convention_id``, finding **D52**)
    rather than a formula the app assumes.  The one producer,
    :func:`app.utils.money.accrued_interest`, prices a window under a member::

        monthly_1_12 -- one twelfth of the annual rate for each calendar month
                        the window spans, whatever its days: the US
                        fixed-rate mortgage's convention, and every loan's
                        until its note says otherwise.

    **One member, and that is a ruling** (developer, ruling#3354): a member joins
    with the first thing that uses it, so no loan can name a convention the app
    cannot honour.  A card's interest is no member (step#1246's Decision): a
    card stores no convention, and the loan replay would price a daily member
    wrongly, so its rule is :func:`app.utils.money.daily_interest`, which a
    loan's daily accrual (step#3355) asks too.  The savings account's
    compounding rules join at step#3356 (ruling#3348).  Values
    match ``ref.interest_accrual_conventions.name``; resolved through
    ``ref_cache`` and compared as members or ids, never by name.
    """

    MONTHLY_1_12 = "monthly_1_12"


class CardPaymentModeEnum(enum.Enum):
    """WHICH AMOUNT a card works out for its payment (plan step **credit_card:CC-6**).

    Values match ``ref.card_payment_modes.name``, the catalogue behind
    ``budget.card_payment_settings.mode_id``.  Each member names an amount the
    card works out fresh on every read and never stores (ruling#2667)::

        CARD_BALANCE       -- what the card owed at the end of the day before
                              the payment ("everything on the card")
        STATEMENT_BALANCE  -- the balance of the statement the payment pays
        MINIMUM_PAYMENT    -- that statement's minimum

    **Three members, and no ``fixed``** (ruling#2666, amending R-CC18): a
    fixed payment is a plain recurring transfer into the card, priced by its
    own series, so a fourth member would be a second way to say "pay $500".
    **No member names a date**: when a payment falls is its repeat's
    (ruling#2671), which is why the design's ``every_paycheck`` is
    ``CARD_BALANCE`` here -- the member says how much, never when.

    Application code resolves these via ``ref_cache.card_payment_mode_id`` and
    compares against the integer ID -- never the string ``name`` -- matching the
    project-wide ``ref-table: IDs for logic, strings for display only``
    invariant.
    """

    CARD_BALANCE = "card_balance"
    STATEMENT_BALANCE = "statement_balance"
    MINIMUM_PAYMENT = "minimum_payment"


class CardItemKindEnum(enum.Enum):
    """WHICH of a card's own items a definition is (step#1247, ruling#6719).

    Values match ``ref.card_item_kinds.name``, the catalogue behind
    ``budget.card_items.kind_id``::

        CASH_BACK -- the cash back the card has redeemed (ruling#5568)
        INTEREST  -- the interest the card has charged
        FEE       -- the fees the card has charged

    **Interest and fees are two kinds**, because a recorded interest charge
    takes the place of the one the app works out for a close and a fee takes
    no charge's place: with one item for both, a $29.00 late fee would wipe
    the $20.15 of interest worked out beside it.

    Application code resolves these via ``ref_cache.card_item_kind_id`` and
    compares members or integer IDs -- never the string ``name`` -- matching
    the project-wide ``ref-table: IDs for logic, strings for display only``
    invariant.  What each kind's item is CALLED is
    :data:`app.services.card_item.CARD_ITEM_WORDS`'.
    """

    CASH_BACK = "cash_back"
    INTEREST = "interest"
    FEE = "fee"


class ItemlessMoneyEnum(enum.Enum):
    """Money in an account's balance that no bill, income or transfer holds (step#7101)::

        OPENING       -- what the account held before its records begin
        TYPED_BALANCE -- what a balance typed for the account moved it by, over its records
        CARD_INTEREST -- the interest worked out for a card's close, with none recorded
        CASH_BACK     -- cash back a card redeems by itself, with none recorded

    With an item for everything else, these are all a balance is made of
    (:class:`app.services.balance_at.ItemizedSteps`).  Interest and cash back that ARE
    recorded are the card's own items' (:class:`CardItemKindEnum`).

    Values match ``ref.itemless_money_kinds.name``, the catalogue behind
    ``budget.kept_forecast_items.money_kind_id``.
    """

    OPENING = "opening"
    TYPED_BALANCE = "typed_balance"
    CARD_INTEREST = "card_interest"
    CASH_BACK = "cash_back"


class LeftoverAnswerEnum(enum.Enum):
    """What happens to money left in an expense when its paycheck ends (step#6530).

    Values match ``ref.leftover_answers.name``, the words his screens show.
    The owner sets one on each expense (``docs/design/envelopes.md`` section 3)::

        BACK_TO_CHECKING  -- closed at what was spent, and nothing is carried
        CARRIES_OVER      -- what is left goes on to the next paycheck
        UNPAID_UNTIL_PAID -- a bill: it is owed whole until it is paid

    The first two are POOLED: what is left is one figure, planned less spent,
    so the expense takes purchases.  That is the ``ref.leftover_answers``
    row's ``is_pooled``, read through ``ref_cache.leftover_answer_is_pooled``
    and never worked out from the member here.  They took the place of one
    yes or no, "Track individual purchases", which said whether an expense
    takes purchases and left the money's fate to whichever button was pressed.

    Income is always ``UNPAID_UNTIL_PAID``: ``ref.leftover_answers_by_type``
    holds which answers each type may have, and the database refuses any other.
    """

    BACK_TO_CHECKING = "Back to checking"
    CARRIES_OVER = "Carries over"
    UNPAID_UNTIL_PAID = "Unpaid until paid"


class OneTimeAnswerEnum(enum.Enum):
    """Whether a one-time expense comes out of the paycheck's Unplanned money (step#6129).

    Values match ``ref.one_time_answers.name``.  Unplanned is the recurring expense an
    owner sets aside for spending nobody has planned
    (``budget.transaction_templates.takes_one_time_expenses``), and each one-time
    expense says one of these of it::

        COMES_OUT -- it takes from the paycheck's Unplanned money
        ON_TOP    -- it is beside that money: known ahead, so what comes
                     unannounced comes as well
        LEFT_OUT  -- beside it too, and no part of the owner's average, for one
                     that was paid back

    **One answer of three and never two marks**, so an expense cannot take from the
    money and be left out of the average that sets it.

    Set once, by the door that adds the expense or by its owner, and never by the date:
    worked out from the day it is read, a later balance would jump as a paycheck began.
    The names are the code's own: a screen says each with the name of the owner's own
    Unplanned expense.
    """

    COMES_OUT = "comes_out"
    ON_TOP = "on_top"
    LEFT_OUT = "left_out"
