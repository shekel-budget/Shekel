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

**A row still only PLANNED is a candidate on the same tests as one recorded**
(ruling#7803 for a bill, and a Decision on step#5198 for income and transfers).
A plan's days are its whole paycheck's, so pay that lands up to
:data:`~._pairing.DAY_WINDOW` days before its payday is asked about, whatever
day the file ends on.  A tax return's days are the year it is filed in
(:attr:`~._subjects.CandidateRow.open_year`, step#7648).  Until step#5198 a
plan was held only where the account's lines reached a day of its paycheck:
$2,473.38 planned from payday and $2,400.00 received the day before both
counted, $4,873.38, with no question.

**Two kinds of row are left out that could be the money all the same.**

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
or a refund would go in, among the income a deposit would join, or among the
transfers between the two accounts a TRANSFER would make one more of
(:mod:`._homes`; ruling#5461: the Transfer button asks this question, not one
of its own).

**Or that it is a bill of the name the line's new item would have**
(:func:`~._homes.is_its_bill`, step#8039), whatever line it is suggested for and
whatever account it is on.  The bank takes a ``$200.00`` bill as ``$110.00`` and
``$90.00``, both in one file, and the ``$90.00`` is answered first, as a new item
called what the bill is.  Nobody planned that item, so ``$90.00`` came out of
Unplanned for money that was planned.  Matched to the bill instead, it leaves the
``$110.00`` as the rest of it (:mod:`._short_bills`).

**A row on ANOTHER of the owner's accounts counts too** (step#5197), because
the account written on a row can be the thing that is wrong.  A $50.00 shop in
Groceries is logged as paid from Checking, which the form opens on, and the
card's file brings its $54.12: added beside it, Groceries shows $104.12 for one
shop.  Such a row counts where it names the merchant or, for all but a
TRANSFER (ruling#5461), where it is at exactly the bank's amount.  On one
account an exact amount needs no asking here, because the search has asked it:
it is the line's own suggestion, or for cash back a row named here in its place
(:attr:`HeldRows.turned_away`).  No line is suggested a row of another account.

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
delete.  One the search paired it with and may not suggest counts too.

**A line whose own suggestion was turned down is asked about every other row at
exactly its amount** (:meth:`HeldRows.at_exactly`, step#7759, a recorded
Decision), one suggested for another line included and whatever either is
called.  An exact amount is what the search went by, so *not that one* leaves
the next one like it to ask about: with two $50.00 purchases written down and one
$50.00 line, the second would otherwise be counted twice unasked.

**A row the app has suggested for ANOTHER line** counts otherwise only where it
names this line's merchant and not that line's (ruling#5151).  An exact figure is
paired on the amount and the day alone, so a ``$50.00`` Shell charge takes the
``$50.00`` purchase written down for Food Lion, and Food Lion's ``$54.12`` was
then recorded beside it unasked.

Services-boundary discipline: plain data in, frozen dataclasses out, no Flask
import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING

from app.utils.names import name_key

from ._homes import is_its_bill
from ._near import names_the_merchant
from ._pairing import within_window
from ._sign import is_inflow
from ._submission import as_reviewed
from ._words import listed

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Collection

    from ._cash_back_lines import CashBackLines
    from ._homes import (
        EnvelopeHome,
        IncomeHome,
        RedemptionHome,
        TransferHome,
    )
    from ._offers import BankLine
    from ._other_accounts import RowOnAnotherAccount
    from ._submission import ReviewedRow
    from ._subjects import CandidateRow, RowKind


def row_could_be(row: "CandidateRow", line: "BankLine") -> bool:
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
            and row_could_be(self.row, line)
            and names_the_merchant(line, self.row)
            and not names_the_merchant(other, self.row)
        )


@dataclass(frozen=True)
class HeldRows:
    """Every row the books hold that no accepted match claims, in offer order.

    Built once per pass (:func:`~._reads._held_rows`), so the rows a card
    names, the rows its match list holds and the rows a rule withholds on come
    from one list.

    **Two fields, because MATCH and the double-count question read different
    rows** (step#5197).  A line may be matched to a row of its own account
    alone, and it could be money written down on any of them.  Every method
    here that serves MATCH reads :attr:`rows`; :func:`already_held` is the one
    reader of both, so nothing that asks it can ask about one account by
    forgetting the others.

    Attributes:
        rows: One :class:`HeldRow` each, on the statement's own account: every
            row that records money moving, and each plan of a paycheck one of
            the recorded lines is near (:func:`~._reach.paychecks_in_reach`).
        on_other_accounts: The same of the owner's other accounts, each with
            what its account is called
            (:attr:`~._other_accounts.RowsOnOtherAccounts.rows`).  **No
            default**: an empty one would say nothing is recorded elsewhere,
            which is the value that reads as safe.
        account_name: What the owner calls the statement's own account, for
            the sentences that tell a row on it from one on another.
        cash_back: Which lines are the card's cash back, and which rows one
            may be matched to.
        turned_away: The rows the search paired a cash-back line with and may
            not suggest for it, by the line's id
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
            order, then any other row the search turned it away from: one of a
            group it paired with another line as well.  None is a row
            :meth:`suggested_away_from` answers with, so no row counts twice.
        """
        near = tuple(row for row in self.unexplained if row_could_be(row, line))
        listed_already = {
            (row.kind, row.row_id) for row in (
                *near,
                *(held.row for held in self.suggested_away_from(line)),
            )
        }
        return near + tuple(
            row for row in self.turned_away.get(line.line_id, ())
            if (row.kind, row.row_id) not in listed_already
        )

    def bills_of_its_name(
        self, line: "BankLine",
        home: "EnvelopeHome | IncomeHome | RedemptionHome | TransferHome",
    ) -> "tuple[HeldRow, ...]":
        """Return the bills called what a new item recording *line* would be (step#8039).

        Args:
            line: The bank line being asked about.
            home: Where recording it would put it.

        Returns:
            Each :class:`HeldRow` near the line that :func:`~._homes.is_its_bill` answers for, in
            offer order, one suggested for another line included: the line can be more of that
            bill.  Not one suggested for *line* itself, which its owner has turned down.
        """
        return tuple(
            held for held in self.rows
            if is_its_bill(home, held.row) and row_could_be(held.row, line)
            and (held.suggested_for is None or held.suggested_for.line_id != line.line_id)
        )

    @cached_property
    def _suggested_lines(self) -> "frozenset[int]":
        """Return the ids of the lines a suggestion names a row for."""
        return frozenset(
            held.suggested_for.line_id for held in self.rows
            if held.suggested_for is not None
        )

    def _is_at_exactly(self, held: HeldRow, line: "BankLine") -> bool:
        """Return whether one row is another at the amount of a line that has a suggestion.

        Args:
            held: One of :attr:`rows`.
            line: The bank line being asked about.

        Returns:
            Whether *line* has a suggestion of its own, and the row is not in
            it, could be the line at all and is at exactly its amount.
        """
        other = held.suggested_for
        return (
            line.line_id in self._suggested_lines
            and (other is None or other.line_id != line.line_id)
            and held.row.cash_amount == line.amount
            and row_could_be(held.row, line)
        )

    def at_exactly(self, line: "BankLine") -> "tuple[HeldRow, ...]":
        """Return the other rows at the amount of a line whose suggestion is turned down.

        Args:
            line: The bank line being asked about.

        Returns:
            Each :class:`HeldRow` that :meth:`_is_at_exactly` answers for, in
            offer order.  Empty for a line with no suggestion: the search has
            found it no row at its amount, or two it could not tell between,
            and says so.
        """
        return tuple(
            held for held in self.rows if self._is_at_exactly(held, line)
        )

    def _offers(self, held: HeldRow, line: "BankLine") -> bool:
        """Return whether the owner may match *line* against one row by hand.

        Args:
            held: One of :attr:`rows`.
            line: The bank line whose match list it is.

        Returns:
            Whether no suggestion names the row, or another line's took it
            from this one, or it is another at the amount of a line that has a
            suggestion, and the line may be matched to it at all.
            ``False`` for a row *line*'s own suggestion names: the pane draws
            those ticked, from the suggestion.
        """
        return (
            held.suggested_for is None
            or self._was_taken_from(held, line)
            or self._is_at_exactly(held, line)
        ) and self.cash_back.may_match(line, held.row)

    def _was_taken_from(self, held: HeldRow, line: "BankLine") -> bool:
        """Return whether another line's suggestion took one row from *line*.

        By the row's name (:meth:`HeldRow.is_suggested_away_from`), and **a
        redemption by what it is** (task#6256): its name is the app's own and
        never the bank's, so for the card's cash back one suggested for a line
        that is NOT cash back was taken from it.  Where the other line is cash
        back too, nothing says which of them it is and the suggestion stands.

        Args:
            held: One of :attr:`rows`.
            line: The bank line being asked about.

        Returns:
            Whether it was.
        """
        if held.is_suggested_away_from(line):
            return True
        other = held.suggested_for
        return (
            other is not None
            and self.cash_back.is_one(line)
            and not self.cash_back.is_one(other)
            and self.cash_back.is_a_redemption(held.row)
            and row_could_be(held.row, line)
        )

    def suggested_away_from(self, line: "BankLine") -> "tuple[HeldRow, ...]":
        """Return the rows *line* lost to another line's suggestion.

        Args:
            line: The bank line being asked about.

        Returns:
            Each :class:`HeldRow` that :meth:`_was_taken_from` answers for, in
            offer order.
        """
        return tuple(
            held for held in self.rows if self._was_taken_from(held, line)
        )

    def offered_to(
        self, line: "BankLine", named: "Collection[tuple[RowKind, int]]" = (),
    ) -> "tuple[CandidateRow, ...]":
        """Return every row the owner may match *line* against by hand.

        Args:
            line: The bank line whose match list is being drawn.
            named: The ``(kind, row_id)`` of the rows the line is asking about as its form stands
                (:func:`~._named_rows.named_rows`).  *It is* has to find each of them here, and
                which bill a new item is called after is not known until it is called it.

        Returns:
            Each row :meth:`_offers` answers for, and each of *named* the line may be matched to,
            in offer order.
        """
        return tuple(
            held.row for held in self.rows
            if self._offers(held, line) or (
                (held.row.kind, held.row.row_id) in named
                and self.cash_back.may_match(line, held.row)
            )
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

    def transfers_to_match(self, line: "BankLine") -> "tuple[CandidateRow, ...]":
        """Return the transfers a payment to this account is told to match.

        task#5274 of step#5047: where the books hold one, MATCH is what the
        card names (item 4 of the card).  **A transfer that fits THIS line**:
        one side of a transfer, moving the line's way near its day
        (:func:`row_could_be`, the test TRANSFER's own question asks), that the
        line's match list offers.

        **One only planned must be planned in the line's own paycheck** (a
        Decision on step#5198).  A card is paid once a paycheck, so every
        payment is near the next paycheck's plan too, and a second payment in
        one paycheck is what TRANSFER is for (ruling#5048).  Told to match
        that plan, $300.00 paid on December 27 used up the $407.76 planned
        from December 31, and Checking read $107.76 too high until the payment
        after.  TRANSFER's question still names it, once the account is
        picked.

        Args:
            line: The bank line a card is about.

        Returns:
            Each such row, in offer order.
        """
        return tuple(
            held.row for held in self.rows
            if held.row.transfer_id is not None
            and row_could_be(held.row, line)
            and self._offers(held, line)
            and (
                held.row.records_money_moved
                or held.row.period.covers(line.posted_on)
            )
        )


def _place(row: "CandidateRow", account_name: str) -> str:
    """Return where a row's money is, as the words that follow *is* or *are*.

    Args:
        row: The row.
        account_name: What the owner calls the account its money is on.

    Returns:
        ``on Checking``, or ``planned on Checking`` for a bill, a deposit or a
        transfer not paid yet.
    """
    if row.records_money_moved:
        return f"on {account_name}"
    return f"planned on {account_name}"


@dataclass(frozen=True)
class AlreadyHeld:
    """The rows that could be one bank line, and the words that say so.

    **Every sentence about them is written here** (task#6030): the card's
    alert and its warning mark, and the note and the receipt of a rule that
    waits.  The ADD and TRANSFER refusals say how much the rows come to and
    leave the rest to the question.  What to do depends on where the rows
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
        others_here: The other rows on the statement's own account that count,
            each with the line it is suggested for, if any: the ones named for
            this merchant, and for cash back the redemptions, that the app has
            suggested for another line (:meth:`HeldRows.suggested_away_from`),
            for a line whose own suggestion is turned down the ones at
            exactly its amount (:meth:`HeldRows.at_exactly`), and the bills
            called what the line's new item would be
            (:meth:`HeldRows.bills_of_its_name`).  A row in
            either of the two above is not in this too.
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
    others_here: "tuple[HeldRow, ...]"
    on_other_accounts: "tuple[RowOnAnotherAccount, ...]"

    @property
    def suggested_elsewhere(self) -> "tuple[HeldRow, ...]":
        """Return the rows the app has suggested for another line, in offer order."""
        return tuple(
            held for held in self.others_here if held.suggested_for is not None
        )

    @property
    def _on_this_account(self) -> "tuple[CandidateRow, ...]":
        """Return the rows found on the statement's own account, once each.

        Returns:
            The rows named for the merchant, then the ones only the home
            holds, then the others, each run in offer order.
        """
        named = {(row.kind, row.row_id) for row in self.named_for_merchant}
        return (
            self.named_for_merchant
            + tuple(
                row for row in self.inside_destination
                if (row.kind, row.row_id) not in named
            )
            + tuple(held.row for held in self.others_here)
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
    def bill_asked_about(self) -> "str | None":
        """Return the bill the question is about, where it is about nothing else.

        **The line can be a part of it** (step#8039).  Asked whether ``$90.00`` is *this one*, a
        bill of ``$200.00``, its owner says it is not, and it comes out of Unplanned.  Asked
        whether it is *for* that bill, they say it is, whether the bank took the bill whole or in
        two.

        Returns:
            Its name, where every row found is a bill of that one name; else ``None``.
        """
        rows = self.rows
        names = {name_key(row.name) for row in rows}
        if len(names) != 1 or not all(row.is_a_bill for row in rows):
            return None
        return rows[0].name

    @property
    def could_be_part_of_one(self) -> bool:
        """Return whether a row found is a bill of more than the line, so that the line could be
        part of it.
        """
        return any(
            row.is_a_bill and abs(row.cash_amount) > abs(self.line.amount) for row in self.rows
        )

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
    def has_one_to_match(self) -> bool:
        """Return whether the line may be matched to any row found, as it stands.

        What says whether *It's one of these* has a list to open: a row on another account is
        in no list of what this line could be matched to.
        """
        return bool(self._to_match)

    @property
    def _all_to_match(self) -> bool:
        """Return whether the line may be matched to every row found."""
        return len(self._to_match) == len(self.rows)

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
        bills = [held for held in self.others_here if is_its_bill(self.home, held.row)]
        if bills:
            found.append(f"called {bills[0].row.name}")
        if any(held not in bills for held in self.suggested_elsewhere):
            # A redemption counts by what it is, whatever it is called.
            named = (
                f"named for {merchant} but " if self.home.cash_back is None
                else ""
            )
            found.append(f"{named}suggested for another line")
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
        return f"{act} those items before recording it as something new."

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
            is_it, to_it = (
                ("that money", "that item") if len(self.rows) == 1
                else ("any of those", "them")
            )
            return (
                f"If this line is {is_it}, match it to {to_it} instead of "
                f"recording it here."
            )
        matched = self._if_it_is(
            self._to_match, "match it to that item instead of recording it here",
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
                    "delete that item, and then record this line here",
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
            One sentence for each place, and for each paycheck rows there are
            only planned in (ruling#7804), then the act; none for no rows.
        """
        if not placed:
            return []
        by_place: "dict[str, list[str]]" = {}
        for row, place in placed:
            where = place if row.planned_in is None else (
                f"{place} in the {row.planned_in} paycheck"
            )
            by_place.setdefault(where, []).append(self._named(row))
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
            f"Change that item on the grid so it is on {here}, and you can "
            f"match it here.  If the item gives you no way to change its "
            f"account, delete it and record it once on {here}."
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
                f"cash back, match it to that item.  If it is money you wrote "
                f"down as something else, delete that item, and then add the "
                f"line: it can be matched {rule.only_to}.  If it is "
                f"separate, say so when you add it.",
            )
        matched = (
            f"If a line is an item on {self.account_name}, match it to that item.",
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
    found = {(row.kind, row.row_id) for row in (*named, *inside)}
    others_here = tuple({
        (one.row.kind, one.row.row_id): one
        for one in (
            *held.suggested_away_from(line), *held.at_exactly(line),
            *held.bills_of_its_name(line, home),
        )
        if (one.row.kind, one.row.row_id) not in found
    }.values())
    on_other_accounts = tuple(
        one for one in held.on_other_accounts
        if row_could_be(one.row, line) and (
            names_the_merchant(line, one.row)
            or is_its_bill(home, one.row)
            or (
                home.exact_amount_counts_elsewhere
                and one.row.cash_amount == line.amount
            )
        )
    )
    if not (named or inside or others_here or on_other_accounts):
        return None
    return AlreadyHeld(
        line=line,
        home=home,
        account_name=held.account_name,
        named_for_merchant=named,
        inside_destination=inside,
        others_here=others_here,
        on_other_accounts=on_other_accounts,
    )
