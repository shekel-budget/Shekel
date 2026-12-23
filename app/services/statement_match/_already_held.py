"""Which rows the owner wrote down could be the same money as one bank line.

**One question, asked once per line**: could recording this line count money the
books already hold?  The card names the rows it finds, and a standing rule
files nothing at import where it finds any.  Rulings **bank_import:R-GW**,
**R-II** and **R-BI19** asked it of a deposit, a refund and a charge in two
separate tests; ruling#5151 and ruling#5150 made them one.

**What makes a row a candidate at all**, in every direction:

* no accepted match claims it (:class:`HeldRows` holds only those, for this
  account and for the owner's others);
* its money moves the way the line's does;
* it is near enough to be paired (:func:`~._pairing.within_window`);
* it is not an envelope still planned, which is money its owner MEANT to
  spend, so every swipe into it would be asked about
  (:attr:`~._subjects.CandidateRow.is_planned_envelope`).

A fourth test, that it is not a credit-card payback, went at step#1034's
task#5717 (finding#5716), after the paybacks did (ruling#5552).

**Three kinds of row are left out that could be the money all the same.**

* A plan the recorded statements do not reach is not held
  (:func:`~._reads._held_rows`, ruling#4889), so a deposit that lands before
  payday, as the newest bank line, is not checked against the paycheck planned
  for it (step#5198).
* A transfer between two OTHER accounts is not held either, so one the owner
  recorded from the wrong account is not asked about when the right one's line
  comes in (step#6032).
* A TRANSFER's money written as a bill or a deposit on the account at its
  OTHER end is held, and moves the other way from the line, so it is not asked
  about.  A $500.00 card payment is written as an expense on Checking, and
  TRANSFER is pressed on the card's own $500.00 line: Checking is then down
  $1,000.00 (step#6032).

**What makes a candidate count** is that it names the line's merchant, or that
it is where recording the line would put it: in one of the envelopes a charge
or a refund would go in (:class:`EnvelopeHome`), among the income a deposit
would join (:class:`IncomeHome`), or among the transfers between the two
accounts a TRANSFER would make one more of (:class:`TransferHome`,
ruling#5461: the Transfer button asks this question, not one of its own).

**A row on ANOTHER of the owner's accounts counts too** (step#5197), because
the account written on a row can be the thing that is wrong.  A $50.00 shop in
Groceries is logged as paid from Checking, which the form opens on, and the
card's file brings its $54.12: added beside it, Groceries shows $104.12 for one
shop.  Such a row counts where it names the merchant or, for all but a
TRANSFER (ruling#5461), where it is at exactly the bank's amount.  On one
account an exact amount needs no asking here, because it is the line's own
suggestion; no line is suggested a row of another account.

**Being where the line would go is no evidence there**, as it is on the line's
own account, because money on another account is mostly that account's own:

* a purchase in the same envelope (ruling#6153).  One envelope is shopped for
  from every account, so a $50.00 Walmart purchase on the card would hold back
  the rule filing Checking's $15.00 at Food Lion;
* any arriving row, for a deposit no rule answers.  A $15.00 dividend here is
  not the $0.23 one there.

**A different amount does not clear a row that counts.**  A purchase
logged at ``$50.00`` for a ``$54.12`` swipe is wrong in exactly the amount.
Until ruling#5150 a deposit smaller than every arriving row in its pay period
was let through as though it could not be one of them, which holds only while
the figure written down is right: ``$2,473.38`` written for a ``$2,400.00``
deposit was counted twice with no warning.

**A card's cash-back line may be matched to a redemption alone** (task#6256,
:mod:`._cash_back_lines`), so any other row that is the same money is one to
delete.  One the search would have suggested but for that rule counts too, in
a paycheck the statements do not reach included.

**A row the app has suggested for ANOTHER line** counts only where it names
this line's merchant and not that line's (ruling#5151).  An exact figure is
paired on the amount and the day alone, so a ``$50.00`` Shell charge takes the
``$50.00`` purchase written down for Food Lion, and Food Lion's ``$54.12`` was
then recorded beside it unasked.

Services-boundary discipline: plain data in, frozen dataclasses out, no Flask
import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from ._near import names_the_merchant
from ._pairing import within_window
from ._rules import is_inflow
from ._sentence import listed
from ._submission import as_reviewed
from ._subjects import RowKind

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ._cash_back_lines import CashBackLines, RedemptionHome
    from ._offers import BankLine
    from ._other_accounts import RowOnAnotherAccount
    from ._submission import ReviewedRow
    from ._subjects import CandidateRow


#: :attr:`EnvelopeHome.not_twice` for both homes ADD records a line in.
_DO_NOT_ADD = "do not add it too"


def _could_be(row: "CandidateRow", line: "BankLine") -> bool:
    """Return whether *row* is a candidate for *line* at all.

    The three tests the module header lists after the first, which hold in
    every direction.  Whether a candidate COUNTS is its name's and its home's
    answer.

    Args:
        row: A row no accepted match claims.
        line: The bank line that might be recorded.

    Returns:
        Whether the row's money moves the line's way, near its day, and is
        not an envelope still planned.
    """
    return (
        is_inflow(row.cash_amount) == is_inflow(line.amount)
        and not row.is_planned_envelope
        and within_window(row, line)
    )


@dataclass(frozen=True)
class HeldRow:
    """One row no accepted match claims, and the line it is suggested for.

    Attributes:
        row: The row, as the pass priced it.
        suggested_for: The bank line whose suggested match names this row, or
            ``None`` where no suggestion does.  A suggestion is not an answer:
            the owner has accepted nothing, so the row is still theirs to
            match elsewhere.
    """

    row: "CandidateRow"
    suggested_for: "BankLine | None"

    def is_suggested_away_from(self, line: "BankLine") -> bool:
        """Return whether another line's suggestion took this row from *line*.

        Args:
            line: The bank line being asked about.

        Returns:
            Whether the row is suggested for a line other than *line*, could
            be *line* itself, and names *line*'s merchant and not the other's.
            Where it names both, the two lines are one store's, nothing
            here says which of them the row is, and the suggestion stands.
        """
        other = self.suggested_for
        return (
            other is not None
            and other.line_id != line.line_id
            and _could_be(self.row, line)
            and names_the_merchant(line, self.row)
            and not names_the_merchant(other, self.row)
        )

    def is_offered_to(self, line: "BankLine") -> bool:
        """Return whether the owner may match *line* against this row by hand.

        Args:
            line: The bank line whose MATCH pane this is about.

        Returns:
            Whether no suggestion names the row, or another line's took it
            from this one.  ``False`` for a row *line*'s own suggestion names:
            the pane draws those ticked, from the suggestion.
        """
        return self.suggested_for is None or self.is_suggested_away_from(line)


@dataclass(frozen=True)
class HeldRows:
    """Every row the books hold that no accepted match claims, in offer order.

    Built once per pass (:func:`~._reads._held_rows`), so the rows a card
    names, the rows its MATCH pane lists and the rows a rule withholds on come
    from one list.

    **Two fields, because MATCH and the double-count question read different
    rows** (step#5197).  A line may be matched to a row of its own account
    alone, and it could be money written down on any of them.  Every method
    here that serves MATCH reads :attr:`rows`; :func:`already_held` is the one
    reader of both, so nothing that asks it can ask about one account by
    forgetting the others.

    Attributes:
        rows: One :class:`HeldRow` each, on the statement's own account: every
            row that records money moving, and each plan the recorded
            statements could have shown.
        on_other_accounts: The same of the owner's other accounts, each with
            what its account is called
            (:attr:`~._other_accounts.RowsOnOtherAccounts.rows`).  **No
            default**: an empty one would say nothing is recorded elsewhere,
            which is the value that reads as safe.
        account_name: What the owner calls the statement's own account, for
            the sentences that tell a row on it from one on another.
        cash_back: Which lines are the card's cash back, and which rows one
            may be matched to.
        turned_away: The rows the search would have suggested for a cash-back
            line but for that rule, by the line's id
            (:attr:`~._cash_back_lines.PageMatches.turned_away`).
    """

    rows: "tuple[HeldRow, ...]"
    on_other_accounts: "tuple[RowOnAnotherAccount, ...]"
    account_name: str
    cash_back: "CashBackLines"
    turned_away: "dict[int, tuple[CandidateRow, ...]]"

    @property
    def unexplained(self) -> "tuple[CandidateRow, ...]":
        """Return the rows no suggestion names either.

        Returns:
            The rows, in offer order.
        """
        return tuple(
            held.row for held in self.rows if held.suggested_for is None
        )

    def could_be(self, line: "BankLine") -> "tuple[CandidateRow, ...]":
        """Return the rows no suggestion names that could be *line* at all.

        Args:
            line: The bank line being asked about.

        Returns:
            Each of :attr:`unexplained` that is a candidate for it, in offer
            order, then any other row the search turned it away from.
        """
        near = tuple(row for row in self.unexplained if _could_be(row, line))
        listed_already = {(row.kind, row.row_id) for row in near}
        return near + tuple(
            row for row in self.turned_away.get(line.line_id, ())
            if (row.kind, row.row_id) not in listed_already
        )

    def _offers(self, held: HeldRow, line: "BankLine") -> bool:
        """Return whether *line*'s MATCH pane may list one row.

        Args:
            held: One of :attr:`rows`.
            line: The bank line whose pane it is.

        Returns:
            Whether no other suggestion holds the row
            (:meth:`HeldRow.is_offered_to`) and the line may be matched to it
            at all.
        """
        return held.is_offered_to(line) and self.cash_back.may_match(
            line, held.row,
        )

    def suggested_away_from(self, line: "BankLine") -> "tuple[HeldRow, ...]":
        """Return the rows *line* lost to another line's suggestion.

        Args:
            line: The bank line being asked about.

        Returns:
            Each :class:`HeldRow` that
            :meth:`HeldRow.is_suggested_away_from` answers for, in offer order.
        """
        return tuple(
            held for held in self.rows if held.is_suggested_away_from(line)
        )

    def offered_to(self, line: "BankLine") -> "tuple[CandidateRow, ...]":
        """Return every row the owner may match *line* against by hand.

        Args:
            line: The bank line whose MATCH pane is being drawn.

        Returns:
            Each row :meth:`_offers` answers for, in offer order.
        """
        return tuple(
            held.row for held in self.rows if self._offers(held, line)
        )

    def offers_any_to(self, line: "BankLine") -> bool:
        """Return whether :meth:`offered_to` holds anything for *line*.

        Args:
            line: The bank line a card is about.

        Returns:
            Whether MATCH has a row to offer.  It stops at the first one,
            because every card on the page asks.
        """
        return any(self._offers(held, line) for held in self.rows)

    def offers_a_transfer_to(self, line: "BankLine") -> bool:
        """Return whether a transfer this line could be is offered to it.

        task#5274 of step#5047: where the books hold one, MATCH is what the
        card names (item 4 of the card).  **A transfer that fits THIS line**:
        one side of a transfer, moving the line's way near its day
        (:func:`_could_be`, the test TRANSFER's own question asks), that the
        line's MATCH pane offers.  *It was any transfer arriving in the
        account, at any day* (``ReviewSet.offers_a_transfer_in``), so one
        planned for next spring told a payment today to match it.

        Args:
            line: The bank line a card is about.

        Returns:
            Whether any such row is offered to it.
        """
        return any(
            held.row.transfer_id is not None
            and _could_be(held.row, line)
            and self._offers(held, line)
            for held in self.rows
        )


@dataclass(frozen=True)
class EnvelopeHome:
    """The envelopes recording a charge or a refund would put it in.

    Attributes:
        envelopes: What each is called, by its DEFINITION's id, which names an
            envelope across pay periods (``transactions.template_id``).  A
            definition and not one period's row, because the day on a purchase
            logged by hand is a guess that crosses paydays.  Empty where no
            rule names an envelope and the owner has picked none.
    """

    envelopes: "dict[int, str]"

    #: What the glyph's title adds about where the rows were found.
    glyph_where: ClassVar[str] = (
        ", named for this merchant or inside its envelope"
    )

    #: What the owner must not do where the line is money they have already
    #: written down on another account, after "If this line is that money".
    not_twice: ClassVar[str] = _DO_NOT_ADD

    #: Whether a row on ANOTHER account counts at exactly the bank's amount,
    #: with no name in common.  :meth:`holds` is never asked of one.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    #: The rule limiting what the line may be matched to: a
    #: :class:`~._cash_back_lines.RedemptionHome`'s alone, for cash back.
    cash_back: ClassVar[None] = None

    @property
    def where(self) -> str:
        """Return where a row this home holds was found, for a sentence.

        Returns:
            ``inside Groceries``, or ``inside Groceries or Household``.
        """
        return f"inside {' or '.join(self.envelopes.values())}"

    def holds(self, row: "CandidateRow", _line: "BankLine") -> bool:
        """Return whether *row* is already in one of these envelopes.

        A purchase in one counts whatever it is called or worth, so this does
        not read the line :meth:`IncomeHome.holds` does.

        Args:
            row: A candidate for the line.

        Returns:
            Whether the row is a purchase in one of them.  No other kind of
            row is IN an envelope, so none carries an
            ``envelope_definition_id``.
        """
        return row.envelope_definition_id in self.envelopes


@dataclass(frozen=True)
class IncomeHome:
    """What recording a deposit as income would file it under.

    Attributes:
        category_id: The income category the owner's rule names for this payer,
            or ``None`` where recording it would file it under none.
    """

    category_id: "int | None"

    #: See :attr:`EnvelopeHome.glyph_where`.  A deposit has no envelope.
    glyph_where: ClassVar[str] = ""

    #: See :attr:`EnvelopeHome.where`.
    where: ClassVar[str] = "dated near it"

    #: See :attr:`EnvelopeHome.not_twice`.
    not_twice: ClassVar[str] = _DO_NOT_ADD

    #: See :attr:`EnvelopeHome.exact_amount_counts_elsewhere`.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    #: See :attr:`EnvelopeHome.cash_back`.
    cash_back: ClassVar[None] = None

    def holds(self, row: "CandidateRow", line: "BankLine") -> bool:
        """Return whether *row* could be this deposit already written down.

        **With no rule, every arriving row could be**, because nothing says
        what the deposit is.  A refund logged by hand is one of them: it is
        money arriving too.

        **With a rule, a row the owner filed under some OTHER category is
        weaker evidence, and only there does the amount have a say.**  A
        ``$0.15`` dividend is not the ``$2,473.38`` salary beside it, and asking
        would stop the rule filing any dividend near an unmatched paycheck.
        But a payer's ``$312.00`` can be the ``$300.00`` reimbursement written
        down under another category, and no one is there to notice when a rule
        files it.  So such a row counts where the deposit covers it, as it did
        before ruling#5150, which asked for more warnings and not fewer.

        Args:
            row: A candidate for *line*.
            line: The deposit.

        Returns:
            Whether the row counts.
        """
        return (
            self.category_id is None
            or row.category_id in (None, self.category_id)
            or row.cash_amount <= line.amount
        )


@dataclass(frozen=True)
class TransferHome:
    """The transfers a TRANSFER would make one more of: those with the other account.

    step#5047, ruling#5258 and ruling#5461.  A transfer the owner planned or
    recorded between the line's account and the one they named could be
    this line at any figure: a $450.00 card payment planned, and the bank's
    $500.00 paying it.

    Attributes:
        other_account_id: The account the owner named as the other end.
        other_account_name: What it is called, for the sentences.
    """

    other_account_id: int
    other_account_name: str

    #: See :attr:`EnvelopeHome.not_twice`.
    not_twice: ClassVar[str] = "do not make a transfer of it too"

    #: See :attr:`EnvelopeHome.exact_amount_counts_elsewhere`.  Beside the
    #: transfers :meth:`holds` finds, TRANSFER asks by name alone (ruling#5461).
    exact_amount_counts_elsewhere: ClassVar[bool] = False

    #: See :attr:`EnvelopeHome.cash_back`.
    cash_back: ClassVar[None] = None

    @property
    def glyph_where(self) -> str:
        """Return what the glyph's title adds about where the rows were found.

        Returns:
            The clause, naming the other account.
        """
        return (
            f", named for this merchant or moving to or from "
            f"{self.other_account_name}"
        )

    @property
    def where(self) -> str:
        """Return where a row this home holds was found, for a sentence.

        Returns:
            ``moving to or from Everyday Card``.
        """
        return f"moving to or from {self.other_account_name}"

    def holds(self, row: "CandidateRow", _line: "BankLine") -> bool:
        """Return whether *row* is one side of a transfer with the other account.

        Planned or settled, at any figure: :func:`_could_be` has already asked
        that it moves the line's way near its day, and the figure is what the
        question is for.

        Args:
            row: A candidate for the line, on the line's account.

        Returns:
            Whether the row is a side of a transfer whose other end is the
            account the owner named (:attr:`~._subjects.CandidateRow
            .other_account_id`).
        """
        return (
            row.transfer_id is not None
            and row.other_account_id == self.other_account_id
        )


def _place(row: "CandidateRow", account_name: str) -> str:
    """Return where a row's money is, as the words that follow *is* or *are*.

    **A reopened bill's kept payment is ON its account and not planned there.**
    Such a payment is a row of its own only where it is on another account than
    its bill's, so the bill is planned somewhere else, and the row's label says
    where (:attr:`~._subjects.CandidateRow.label`).

    Args:
        row: The row.
        account_name: What the owner calls the account its money is on.

    Returns:
        ``on Checking``, or ``planned on Checking`` for a bill, a deposit or a
        transfer not paid yet.
    """
    planned = (
        not row.records_money_moved and row.kind is not RowKind.SETTLEMENT
    )
    return f"planned on {account_name}" if planned else f"on {account_name}"


@dataclass(frozen=True)
class AlreadyHeld:
    """The rows that could be one bank line, and the words that say so.

    **Every sentence about them is written here** (task#6030): the card's
    alert and its warning mark, the note and the receipt of a rule that waits,
    and the ADD and TRANSFER refusals.  What to do depends on where the rows
    are, and one answer cannot serve both.  A row on the statement's own
    account can be matched.  One on another account cannot be, as it stands:
    the owner puts it on this account and matches it, or deletes it and records
    the money once, or says the line is separate.  Each surface wrote its own
    ending until then, and all of them said to match.

    **For cash back any row but a redemption is one to delete**, wherever it
    is (task#6256): moved onto the card and matched there, it left the money
    out of the card's cash back.

    **Where the line may be matched to every row as it stands the sentences
    are the ones they were** (:attr:`_all_to_match`).  Where any is not one,
    the rows are named place by place, each place's followed by what to do
    about them.

    Attributes:
        line: The bank line that might be recorded.
        home: Where recording it would put it.
        account_name: What the owner calls the account the statement is for.
        named_for_merchant: The unexplained rows whose name holds the line's
            merchant (:func:`~._near.names_the_merchant`), at any figure.
        inside_destination: The unexplained rows :attr:`home` holds.  A row
            found both ways is in both.
        suggested_elsewhere: The rows named for this merchant that the app has
            suggested for another line (:meth:`HeldRows.suggested_away_from`).
        on_other_accounts: The rows on the owner's other accounts that could
            be this line, each with what its account is called.  They are
            counted in :attr:`rows` and :attr:`total` and the owner's one
            answer covers them (:meth:`is_answered_by`), and the line may be
            matched to none of them.
    """

    line: "BankLine"
    home: "EnvelopeHome | IncomeHome | RedemptionHome | TransferHome"
    account_name: str
    named_for_merchant: "tuple[CandidateRow, ...]"
    inside_destination: "tuple[CandidateRow, ...]"
    suggested_elsewhere: "tuple[HeldRow, ...]"
    on_other_accounts: "tuple[RowOnAnotherAccount, ...]"

    #: Whose records these are, which opens the card's alert
    #: (``books_already_hold``).  The template sets the count, the total and
    #: the rows around it and chooses no word itself.
    who_holds: ClassVar[str] = "Your records already hold"

    @property
    def _on_this_account(self) -> "tuple[CandidateRow, ...]":
        """Return the rows found on the statement's own account, once each.

        Returns:
            The rows named for the merchant, then the ones only the home
            holds, then the ones suggested for another line, each run in offer
            order.
        """
        named = {(row.kind, row.row_id) for row in self.named_for_merchant}
        return (
            self.named_for_merchant
            + tuple(
                row for row in self.inside_destination
                if (row.kind, row.row_id) not in named
            )
            + tuple(held.row for held in self.suggested_elsewhere)
        )

    @property
    def rows(self) -> "tuple[CandidateRow, ...]":
        """Return every row found, once each.

        Returns:
            The rows on the statement's own account, then the ones on other
            accounts in offer order.  The last run repeats none of the others:
            a row's money is on one account.
        """
        return (
            self._on_this_account
            + tuple(one.row for one in self.on_other_accounts)
        )

    @property
    def total(self) -> Decimal:
        """Return what the rows come to, signed as the bank signs a line.

        Returns:
            The sum of their cash effect: negative for money leaving.
        """
        return sum((row.cash_amount for row in self.rows), Decimal("0.00"))

    @property
    def _nothing_explains(self) -> str:
        """Return the clause saying nobody has answered for these rows.

        Returns:
            That no bank line explains them, or that the owner has matched
            them to none, where the first is more than this pass knows: the app
            has suggested one for some other line, and the page is showing
            that; or one is on another account, whose lines were not read.
        """
        if self.suggested_elsewhere or self.on_other_accounts:
            return "that you have matched to no bank line"
        return "that no bank line explains"

    @property
    def _moving(self) -> str:
        """Return which way the money goes, as a word."""
        return "arriving" if is_inflow(self.line.amount) else "leaving"

    @property
    def which(self) -> str:
        """Return which rows these are, after the count and the total.

        Returns:
            For example ``leaving that no bank line explains``.
        """
        return f"{self._moving} {self._nothing_explains}"

    @property
    def _placed_here(self) -> "list[tuple[CandidateRow, str]]":
        """Return each row on the statement's own account with where it is."""
        return [
            (row, _place(row, self.account_name))
            for row in self._on_this_account
        ]

    @property
    def _placed_elsewhere(self) -> "list[tuple[CandidateRow, str]]":
        """Return each row on another account with where it is."""
        return [
            (one.row, _place(one.row, one.account_name))
            for one in self.on_other_accounts
        ]

    @property
    def _to_match(self) -> "list[tuple[CandidateRow, str]]":
        """Return each row the line may be matched to as it stands, with where it is."""
        rule = self.home.cash_back
        return [
            (row, place) for row, place in self._placed_here
            if rule is None or rule.is_a_redemption(row)
        ]

    @property
    def _all_to_match(self) -> bool:
        """Return whether the line may be matched to every row found."""
        return len(self._to_match) == len(self.rows)

    @property
    def glyph_title(self) -> str:
        """Return the warning glyph's title on the card's summary.

        Returns:
            One sentence, naming no figure: the opened card has those.  It says
            how the rows were found, or, where any is on another account, which
            accounts they are on: one there can be found by its amount alone.
        """
        what = "money arriving" if is_inflow(self.line.amount) else "spending"
        where = self.home.glyph_where
        if self.on_other_accounts:
            places = dict.fromkeys(
                place for _, place in self._placed_here + self._placed_elsewhere
            )
            where = f", {' or '.join(places)}"
        return (
            f"{self.who_holds} {what} near this line "
            f"{self._nothing_explains}{where}."
        )

    @property
    def why_it_could_double_count(self) -> str:
        """Return the clause a withheld rule's sentence is built from.

        One composition for the import's receipt and the card, so the two say
        the same thing about the same line.  It says WHERE the rows were
        found, which is what tells the owner where to look, and its figure
        carries a currency symbol because no template filter reaches a
        sentence a service composed.

        Returns:
            The clause, with no leading capital and no trailing stop.
        """
        merchant = self.line.merchant_label
        found = []
        if self.named_for_merchant:
            found.append(f"named for {merchant}")
        if self.inside_destination:
            found.append(self.home.where)
        if self.suggested_elsewhere:
            found.append(f"named for {merchant} but suggested for another line")
        # Each place once, in the order its first row is listed.
        found.extend(dict.fromkeys(
            place for _, place in self._placed_elsewhere
        ))
        return (
            f"your records already hold ${abs(self.total):,.2f} "
            f"{self.which}, {' or '.join(found)}, so recording it "
            f"automatically could count the same money twice"
        )

    @property
    def check_first(self) -> str:
        """Return what follows :attr:`why_it_could_double_count` on a card.

        **It names an ACT and no place on a page** (ruling bank_import:R-HC),
        and no direction, because the line can be a refund.  It is brief where
        the line cannot be matched to every row: the same card's alert says
        what to do (:attr:`what_to_do`), and a receipt says it once
        (:attr:`said_once`).

        Returns:
            One sentence.
        """
        act = "Match it against" if self._all_to_match else "Check"
        return f"{act} those rows before recording it as something new."

    @property
    def listed_rows(self) -> "tuple[CandidateRow, ...]":
        """Return the rows the card's alert lists after their total.

        Returns:
            Every row, or none where the line cannot be matched to every one:
            :attr:`what_to_do` then names each beside the account it is on.
        """
        return self.rows if self._all_to_match else ()

    @property
    def what_to_do(self) -> str:
        """Return what the owner does about these rows, which ends the card's alert.

        Returns:
            One sentence where the line may be matched to every row.
            Otherwise the rows named place by place, the ones to match first,
            each followed by what to do if the line is one of them.
        """
        if self._all_to_match:
            return (
                "If this line is those, match it against them instead of "
                "recording it here."
            )
        matched = self._if_it_is(
            self._to_match, "match it to that row instead of recording it here",
        )
        rule = self.home.cash_back
        if rule is not None:
            return "  ".join((
                *matched,
                *self._if_it_is(
                    [
                        (row, place) for row, place
                        in self._placed_here + self._placed_elsewhere
                        if not rule.is_a_redemption(row)
                    ],
                    "delete that row, and then record this line here",
                ),
                f"This card's statement calls this line cash back, so it can "
                f"be matched {rule.only_to}.",
            ))
        return "  ".join((
            *matched,
            *self._if_it_is(self._placed_elsewhere, self.home.not_twice),
            self._change_its_account,
        ))

    def _if_it_is(
        self, placed: "list[tuple[CandidateRow, str]]", act: str,
    ) -> "list[str]":
        """Return the sentences naming some rows and what to do if the line is one.

        Args:
            placed: The rows, each with where it is.
            act: What to do, as a clause.

        Returns:
            One sentence for each place, then the act; none for no rows.
        """
        if not placed:
            return []
        by_place: "dict[str, list[str]]" = {}
        for row, place in placed:
            by_place.setdefault(place, []).append(self._named(row))
        it_is = "that money" if len(placed) == 1 else "one of those"
        return [
            *(
                f"{listed(names)} {'is' if len(names) == 1 else 'are'} {place}."
                for place, names in by_place.items()
            ),
            f"If this line is {it_is}, {act}.",
        ]

    def _named(self, row: "CandidateRow") -> str:
        """Return what a sentence calls one row, and whose suggestion it is.

        Args:
            row: One of :attr:`rows`.

        Returns:
            Its name and figure, and the line the app has suggested it for
            where there is one.
        """
        other = self.suggested_for(row)
        if other is None:
            return row.label_and_figure
        return (
            f"{row.label_and_figure} (suggested for {other.merchant_label} "
            f"{other.posted_on})"
        )

    @property
    def _change_its_account(self) -> str:
        """Return how money on another account comes to be this line's.

        **It names no control, and says what to do where there is none**
        (step#5197's Decisions).  Which control moves a row depends on the row
        and on both accounts, and is that control's own rule.  A recorded
        purchase's CC tick puts it on a card or back on its row's own account
        and nowhere else (``entry_service._details.tick_edit``), so one on
        Checking has no way onto Savings.  A bill's "Paid from" lists the cash
        accounts and no card but its own
        (:func:`~app.services.movement_account.paid_from_accounts`), and
        Credit is what puts it on one.  This sentence speaks of several rows
        at once, and a receipt speaks of rows it does not name.

        Returns:
            Two sentences.
        """
        here = self.account_name
        return (
            f"Change that row on the grid so it is on {here}, and you can "
            f"match it here.  If the row gives you no way to change its "
            f"account, delete it and record it once on {here}."
        )

    def what_to_do_when_refused(self, again: str) -> str:
        """Return what ends a refusal to record the line.

        Args:
            again: The act to press again, as a clause (:class:`~._adding.Act`).

        Returns:
            What to do about the rows, and how to say it is none of them.
        """
        if self._all_to_match:
            return (
                "Match it to the row it is, or say it is separate from all "
                f"of them, then {again}."
            )
        return (
            f"{self.what_to_do}  If this line is separate, say so, then "
            f"{again}."
        )

    @property
    def said_once(self) -> "tuple[str, ...]":
        """Return what an import's receipt says once, after every line it held back.

        The receipt is one paragraph, and a card's first file can hold back
        many lines, so what to do about a row the line cannot be matched to is
        said after them and not on each.  It therefore speaks of *a line* and
        names no row.

        Returns:
            The advice, a string for each kind of row found, so a receipt over
            several lines can say each one once; empty where the line may be
            matched to every row.
        """
        if self._all_to_match:
            return ()
        rule = self.home.cash_back
        if rule is not None:
            return (
                f"If a cash back line is one you have already recorded as "
                f"cash back, match it to that row.  If it is money you wrote "
                f"down as something else, delete that row, and then add the "
                f"line: it can be matched {rule.only_to}.  If it is "
                f"separate, say so when you add it.",
            )
        matched = (
            f"If a line is a row on {self.account_name}, match it to that row.",
        )
        return (
            *(matched if self._on_this_account else ()),
            f"If a line is money on another account, {self.home.not_twice}.  "
            f"{self._change_its_account}  If a line is separate, say so when "
            f"you add it.",
        )

    def is_answered_by(self, separate_from: "frozenset[ReviewedRow]") -> bool:
        """Return whether the owner has said this line is none of these rows.

        Args:
            separate_from: The rows they were shown when they said it, each as
                the page showed it.

        Returns:
            Whether every row found is among them, unchanged since.  A row
            that has moved, or one they were never shown, is not answered for.
        """
        return all(as_reviewed(row) in separate_from for row in self.rows)

    def suggested_for(self, row: "CandidateRow") -> "BankLine | None":
        """Return the other line the app has suggested *row* for, or ``None``.

        Args:
            row: One of :attr:`rows`.

        Returns:
            That line, so the card can say whose suggestion matching the row
            here would end.
        """
        for held in self.suggested_elsewhere:
            if (held.row.kind, held.row.row_id) == (row.kind, row.row_id):
                return held.suggested_for
        return None


def already_held(
    held: HeldRows, line: "BankLine",
    home: "EnvelopeHome | IncomeHome | RedemptionHome | TransferHome",
) -> "AlreadyHeld | None":
    """Return the rows that could already be *line*, or ``None``.

    **The one producer of that answer**, whatever asks and whichever way the
    money moves.

    Args:
        held: The rows no accepted match claims, on the statement's own
            account and on the owner's others
            (:attr:`~._reads.ReviewSet.held_rows`).
        line: The bank line that might be recorded.
        home: Where recording it would put it.

    Returns:
        The :class:`AlreadyHeld`, or ``None`` where no row could be this line:
        the state in which recording it is safe, and the screen says nothing.
    """
    near = held.could_be(line)
    named = tuple(row for row in near if names_the_merchant(line, row))
    inside = tuple(row for row in near if home.holds(row, line))
    suggested_elsewhere = held.suggested_away_from(line)
    on_other_accounts = tuple(
        one for one in held.on_other_accounts
        if _could_be(one.row, line) and (
            names_the_merchant(line, one.row)
            or (
                home.exact_amount_counts_elsewhere
                and one.row.cash_amount == line.amount
            )
        )
    )
    if not (named or inside or suggested_elsewhere or on_other_accounts):
        return None
    return AlreadyHeld(
        line=line,
        home=home,
        account_name=held.account_name,
        named_for_merchant=named,
        inside_destination=inside,
        suggested_elsewhere=suggested_elsewhere,
        on_other_accounts=on_other_accounts,
    )
