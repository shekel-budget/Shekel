"""The ledger chart's lookups: a chart line's class and kind.

Split out of the flat ``app/enums.py`` at plan step **credit_card:CC-6** (see
:mod:`app.enums` for why).  Each class below stands as plan step
``balance:X-ew`` left it there; its posting kind and source went with the
stored ledger.
"""

import enum


class LedgerAccountClassEnum(enum.Enum):
    """The class of a line of the double-entry ledger's chart.

    The five fundamental accounting classes (Build-Order Step 2) plus the
    reporting class ruling **R-FO** added (plan step X-f3d).  A class is part
    of a chart key (:class:`app.services.ledger_lines.ChartKey`), which the
    ledger's read works out from the owner's records: no table holds one since
    plan step ``balance:X-ew`` dropped the stored ledger.  Which side a
    class's balance grows on is :attr:`is_debit_normal`, its one home.

    ``UNREALIZED`` is OTHER COMPREHENSIVE INCOME: a price movement the owner
    has not sold into cash.  It is a class of its own rather than more Income
    because ``net_income = income - expense``, so a ``$40,000`` house
    revaluation booked as Income would read as ``$40,000`` earned.  The income
    statement reports it BELOW the net-income line and the balance sheet folds
    it into Equity as one derived accumulated line, exactly as Income and
    Expense are folded into Retained Earnings -- so the trial balance closes
    with it, not despite it.  Its accounts are per-account
    (``LedgerAccountKindEnum.UNREALIZED_CHANGE``) and are booked by an
    ``INVESTMENT`` / ``APPRECIATING`` account's balance-assertion true-up.
    """

    ASSET = "Asset"
    LIABILITY = "Liability"
    INCOME = "Income"
    EXPENSE = "Expense"
    EQUITY = "Equity"
    UNREALIZED = "Unrealized"

    @property
    def is_debit_normal(self) -> bool:
        """Whether a debit increases this class's balance.

        ``True`` for Asset and Expense.  ``False``, credit-normal, for
        Liability, Income, Equity and Unrealized (a gain is a credit): a
        statement negates their debit-positive net to show the balance they
        hold (``ledger_report_service._attribution.present_natural``).

        A rule of double-entry accounting, not a setting, so it is code.
        """
        return self in (
            LedgerAccountClassEnum.ASSET, LedgerAccountClassEnum.EXPENSE,
        )


class LedgerAccountKindEnum(enum.Enum):
    """What a line of the double-entry ledger's chart is for.

    Part of a chart key (:class:`app.services.ledger_lines.ChartKey`), which
    the ledger's read works out from the owner's records: no table holds one
    since plan step ``balance:X-ew`` dropped the stored ledger.

    The first three are the lines the owner's accounts, categories and
    uncategorised money book to (Build-Order Steps 2-3):

        linked    -- one per real ``budget.accounts`` row (Asset/Liability).
        category  -- one per budget category per Income/Expense class.
        fallback  -- the per-(owner, class) Uncategorized bucket, an
                     OWNER-BUCKET kind, as ``transit`` is.

    The next three are the per-loan lines a loan payment's split books into
    (Step 4):

        loan_interest -- the loan's accrued-interest Expense account.
        loan_escrow   -- the loan's configured-escrow Expense account.
        loan_refund   -- the loan's payoff-overpayment refund Asset account.

    Two are where an opening's other side goes:

        equity_opening -- the loan's opening-balance Equity account, the
                          credit counter-leg of the once-per-loan
                          opening-equity entry that books the origination
                          balance so the ledger is authoritative for the
                          loan's confirmed balance.
        anchor_equity  -- a non-loan account's opening/true-up Equity account,
                          the counter-leg of its opening and, for an account
                          no model prices, of its true-ups (Step 5).

    Ruling **R-FO** (plan step X-f3d) adds the two kinds that say what a
    TRUE-UP's difference WAS, dispatched over the account's projection kind:

        interest_income  -- an ``INTEREST`` account's per-account Interest
                            Income account (Income class).
        unrealized_change  -- an ``INVESTMENT`` or ``APPRECIATING`` account's
                            per-account Change in Value account
                            (``LedgerAccountClassEnum.UNREALIZED``).

    An account's OPENING keeps booking to ``anchor_equity`` whatever its kind:
    an opening is capital brought onto the books, not something earned (a
    Property's ``$350,000.00`` opening is not a gain).

    Plan step ``balance:X-bi-6-3`` (rulings **R-BAL45**, **R-BAL99**) adds
    the second OWNER-BUCKET kind beside ``fallback``:

        transit -- the owner's Transfers-in-transit clearing account (Asset
                   class): the counter leg of both of a settled transfer's
                   sides, so each side books on its own bank day and the
                   account nets to zero once both have cleared.

    ``orphan``, a stored category row whose category was deleted, went with
    the tables (plan task plan#4783): a chart key names a category that is
    there, or the Uncategorized bucket.
    """

    LINKED = "linked"
    CATEGORY = "category"
    FALLBACK = "fallback"
    LOAN_INTEREST = "loan_interest"
    LOAN_ESCROW = "loan_escrow"
    LOAN_REFUND = "loan_refund"
    EQUITY_OPENING = "equity_opening"
    ANCHOR_EQUITY = "anchor_equity"
    INTEREST_INCOME = "interest_income"
    UNREALIZED_CHANGE = "unrealized_change"
    TRANSIT = "transit"
