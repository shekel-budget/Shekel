"""ONE derivation of what a review pass over one account may act on.

Plan step ``bank_import:X-f6a-3c-2``.  Reviewing a statement is a pass over one
account, and until this step every ACT inside that pass derived the whole
account again for itself: 3.593 s of :func:`~._candidates.candidates_for` per
accept on the developer's own clone (827 candidate rows), against 215 acts the
screen offers -- **12.88 minutes of derivation to work one statement**, which is
finding **N-306**'s cost and finding **N-309**'s cause.  Measured again at the
end of this step, applying that same statement end to end against ONE of these:
**5.80 s**, of which 3.65 s is this one derivation.

**What belongs in a scope is what a pass CANNOT change**, and that is the whole
rule for what this holds:

* the owner's pay CALENDAR -- nothing here writes a payday;
* where the account's books START -- nothing here restates an opening or
  writes a loan's terms;
* every row the account could offer, PRICED (:class:`~._subjects.Candidates`);
* every budget line a bank line could become a purchase against;
* WHICH accounts those are: the statement's own for its lines and its rows, and
  the owner's budget accounts for the envelopes
  (:class:`~._accounts.PassAccounts`, task#5051) -- nothing here opens,
  archives or re-types an account;
* the paychecks the recorded lines cover, and what is recorded on the owner's
  OTHER accounts (step#5197) -- nothing here records a line, and an act writes
  movements and claims on the statement's own account alone.  A transfer's far
  side is the exception, and is not among the rows read there.  These two are
  derived when first asked, so a press that only matches never reads them;
* what the account's SOURCES say of its merchants (task#6256), such as which
  lines are this card's cash back -- nothing here records a line or its
  source's words.  What the OWNER has answered about a merchant is not here: a
  pass can restate that (:class:`~._bars.CreationBars`).

**What is deliberately NOT here is what the pass DOES change**: which records a
line already explains.  Every act asks that for itself
(:func:`~._claims.unexplained`), reads again each plan it names
(:func:`~._valuation.repriced`), and re-asks the destinations' own rows
(:func:`~._destinations.current_destinations`), so an item cannot be handed a
row the item before it has just matched or settled.

**One thing here DOES go stale as the pass runs, and it is read again where it
is used.**  A bill a match has paid is no longer an offer, and its payment is one
now.  A match cannot be handed the bill, as above.  An ADD or a TRANSFER asks
what ELSE its line could be, over every offer, so those are judged on the offers
as the matches left them (:meth:`ReviewScope.after_the_matches`, a Decision on
step#6233).

**A stale PRICE is NOT safe across a pass, and this paragraph used to say it
was.**  The argument was that a candidate's figure is
``gross - Sigma(card entries) - Sigma(posted purchases)``
(:func:`app.services.cash_ledger.cash_leg_of`), so only a parent and its own
child could move each other -- which the accept door's guard against an
envelope named beside its own purchase refused.  **Measured FALSE on
2026-08-19**: settling a matched purchase wrote a SIBLING CC Payback's
``estimated_amount`` (until step#1034 deleted the paybacks), which that guard
could not see.  *(The guard itself is
deleted since plan step ``credit_card:CC-5-4a-5``, leaf 5c-2c-1, as
unreachable: a row holding a purchase is worth ``$0.00`` to the offer,
ruling **R-BAL81**; finding **CC-386**, ruling **R-CC144**.)*

**So no act WRITES a price taken off this scope.**  What no act can change is
WHICH rows it offers, and that is what an act takes from it.  A match re-reads
and re-values every row it names (:func:`~._valuation.repriced`), and
:func:`~._resolve.resolve_rows` then refuses one that has moved since the
screen described it (finding **N-336**, plan step ``bank_import:X-f6d-3``).
An ADD writes the bank line's own figure, and reads the prices here only to ask
about them: it compares each row it asks about with what the page showed, and
says in a refusal what they come to
(:meth:`~._adding.AddPass.reject_unreviewed`).
The 3.593 s this step exists to save belongs to the 827-row SCAN, which is
still derived once; an act names one to four rows.  This paragraph asserted the
refuted reason until an adversarial review found it 2026-08-23.

Services-boundary discipline: reads only, plain data in, a frozen dataclass
out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property
from typing import TYPE_CHECKING

from app.exceptions import ValidationError
from app.services import pay_calendar
# Re-exported: ``_leftovers`` reads it from here, beside the refusal that
# raises it (:meth:`ReviewScope.period_holding`).
from app.services.pay_calendar import no_period_refusal
from app.services.cash_ledger import (
    AmountBasis,
    BooksStart,
    reject_line_before_books_open,
    required_books_start,
)

from ._accounts import PassAccounts
from ._candidates import candidates_for
from ._covered import covered_paychecks
from ._destinations import destinations_for
from ._creations import PurchaseDestination
from ._offers import BankLine
from ._other_accounts import RowsOnOtherAccounts, rows_on_other_accounts
from ._subjects import Candidates
from ._vocabulary import FiledMerchants, filed_merchants

if TYPE_CHECKING:
    from app.services.balance_at import BalanceContext


def impossible_days_refusal(line: BankLine) -> str:
    """Return why nothing can record *line* as a purchase.

    Plan step ``bank_import:X-gm``, finding **N-325**.  **ONE spelling, for the
    reason :func:`~app.services.pay_calendar.no_period_refusal` is one**: this sentence is READ by
    :func:`~._leftovers._one_creatable` to withhold the ADD control before the
    owner presses anything, and RAISED by
    :func:`~._create.create_purchase_from_line` when a stale page or a crafted
    body reaches the door anyway.  A screen and a door saying different things
    about one rule is what that function's own docstring records having had to
    fix once already.

    **The line's two dates contradict each other and this app does not choose
    between them.**  ``entry_service._reject_settled_before_purchase`` refuses
    a purchase whose money left before it was spent, backed by
    ``ck_transaction_entries_settled_not_before_purchase``, so a purchase from
    such a line cannot exist -- and clamping the purchase day to the earlier of
    the two was refused on 2026-08-19 (developer, finding **N-325**), because
    it decides which day the app believes when the bank contradicts itself.
    That is the substitution ruling **R-FW** refused one clock over.

    Args:
        line: The bank line, which must be one
            :attr:`~._offers.BankLine.states_impossible_days` is true of -- so
            its ``transaction_on`` is not ``None``.  The caller asks that
            predicate and this composes the sentence for it, which is what
            keeps the comparison stated in exactly one place.

    Returns:
        The sentence, naming both of the bank's own days and the act that is
        still open.  It carries no *nothing was changed* clause, for the reason
        :func:`~app.services.pay_calendar.no_period_refusal` carries none:
        that is true of a refused WRITE and false of a control withheld before
        one, and the door appends its own.
    """
    return (
        f"Your bank dates that line as made on "
        f"{line.transaction_on.isoformat()} and taken on "
        f"{line.posted_on.isoformat()}, so its money left before it was "
        f"spent.  A purchase cannot reach your bank before you make it, so "
        f"nothing here can record one.  Match it to a row you already hold "
        f"instead."
    )


def reject_impossible_days(line: BankLine) -> None:
    """Refuse a bank line whose own two dates contradict each other.

    Plan step ``bank_import:X-gm``, finding **N-325**.  **The DOOR's half of
    the withholding the screen renders**, and it exists for the reason ruling
    **R-GJ** cost `$7,412.94` to learn: a control the screen withholds and a
    door that does not refuse is a refusal a crafted body walks around.

    **It fires BEFORE a destination is resolved**, which is
    :meth:`ReviewScope.reject_line_before_books_open`'s placement and its
    reason: ``create_entry`` refuses this pair too, and refuses it AFTER
    :func:`~._create.resolve_destination` may have minted an envelope for a
    purchase that will never exist -- while :mod:`._create`'s own promise is
    that every refusal fires before anything is written.  Until this step that
    promise was FALSE for exactly this class, because the screen dropped these
    lines out of every list and so nothing else ever asked.

    Args:
        line: The bank line the caller is about to record as a purchase.

    Raises:
        ValidationError: When the bank dates the line MADE after it POSTED.  A
            400: an owner working from a page rendered before the withholding
            existed reaches it, and so does a crafted body.
    """
    if line.states_impossible_days:
        raise ValidationError(
            f"{impossible_days_refusal(line)}  Nothing was changed."
        )


def future_line_refusal(posted_on: "date") -> str:
    """Return why nothing can record a bank line the bank posts after today.

    task#5698 of step#5047.  **ONE spelling, read by a screen and raised by a
    door**, for :func:`~app.services.pay_calendar.no_period_refusal`'s
    reason: the TRANSFER tab is shut with it
    (:meth:`~._transfer_ends.TransferEnds.waits`) and the TRANSFER door
    refuses with it (:func:`~._transfer.make_transfer_from_line`).  A bank's
    file can carry a pending item at a posting day still to come, and a row
    records the day its money moved (ruling **R-EJ**).

    **Not the status seam's sentence**, which the door raised until this
    task: that one is written for the settle day a row's edit form takes,
    "a settle day of ... -- if the payment is scheduled rather than made,
    leave it Projected", and a bank line has no settle day to type and
    nothing to leave Projected.  The seam still refuses the day at the
    settle, as the backstop.

    The caller asks the predicate
    (:func:`~app.services.status_seam.day_is_in_the_future`, the status
    seam's own) and this composes the sentence, as
    :func:`impossible_days_refusal` leaves its predicate to its caller, so
    this module reads no clock.

    Args:
        posted_on: The day the bank posts the line, which the caller found
            to be after the owner's today.

    Returns:
        The sentence.  It carries no *nothing was changed* clause, for the
        reason :func:`~app.services.pay_calendar.no_period_refusal` carries none.
    """
    return (
        f"Your bank posts this line on {posted_on.isoformat()}, which has not "
        "happened yet.  A row records the day its money moved, so there is "
        "nothing to record until then."
    )


@dataclass(frozen=True)
class ReviewScope:
    """Everything one review pass over one account may act on.

    Attributes:
        accounts: Whose statement this is and where its spending is budgeted
            (:class:`~._accounts.PassAccounts`).  :attr:`owner_id` and
            :attr:`account_id` read it, so neither has a second home.
        calendar: The owner's
            :class:`~app.services.pay_calendar.PayCalendar`.  ONE per pass for
            everything THIS package asks: three sites here asked
            ``calendar_for`` separately inside one request until adversarial
            financial review 2026-08-19, and two of them can disagree under
            READ COMMITTED -- which since plan step balance:X-i3 is true of
            the POST doors that build a scope and not of the GET that renders
            a screen, whose whole request is one snapshot.
            **FOUR POST doors build one**, re-censused at plan step
            ``bank_import:X-gi-2`` off ``ReviewScope.build``'s own call sites:
            ``statement_reconcile.apply_statement_reconcile``,
            ``.state_reconcile_merchant_rules``, ``.statement_reconcile_match``
            and ``statements.import_statement``.  *This list has now been wrong
            twice in the SAME direction -- it said THREE and named
            ``statement_review_totals``, a route ``X-gf-3b`` deleted, then FOUR
            across the queue and the workbench while OMITTING the import door,
            which has derived a pass since standing rules began filing on
            upload.*  An enumeration quoted as a reason decays invisibly,
            because nobody re-counts a premise -- so this one is now taken from
            the call sites rather than from the surfaces a reader remembers.
            Named by adversarial money review 2026-08-28.
            **ONE of them builds TWO, and that is the one place
            two scopes in one request is right**: ``apply_statement_reconcile``
            takes a FRESH one for the ANSWER, only on the path that WROTE,
            because the pass it was applied against describes a state that no
            longer exists.  It is
            structural rather than remembered now --
            ``_statement_doors.run_statement_fragment_door`` owns which scope
            each arm renders from, so a door cannot report a pass against the
            state that pass replaced.
            **The parameter stays either way, and not only for the arms it
            still protects**: three reads of one fact in one request is this
            project's DRY violation rather than a cost, and the doors it
            protects are the ones that MOVE MONEY.
            **It was not one per REQUEST** while the envelope purchases'
            payback sync read its own (``entry_credit_workflow._create_payback``,
            deleted at step#1034), which a creation filing a purchase into an
            envelope whose payback was soft-deleted reached.
        basis: The owner's :class:`~app.services.cash_ledger.AmountBasis`.
            ONE per pass, for the reason ``calendar`` above it is one (plan
            step X-au-j, finding **N-309**): every producer under a read pass
            takes the pass's derivations rather than building its own.  It was
            built PER PRICED ROW until this step -- **609 salary-pricing and
            609 loan-pricing constructions** over 825 candidates, `4.7 s` to
            render, with the accept door paying it all again.

            **It belongs in the scope on the scope's own rule**, which is that
            a scope holds what a pass CANNOT change: a basis carries the
            owner's salary derivation and the scenario's loan derivation, and
            no act this package performs writes a salary profile, a payday, a
            loan parameter or an escrow line.  It holds no per-row answer, so
            :func:`~._valuation.repriced` still re-reads every row it values.

            **A card's worked-out payment is the one exception** (task#2859):
            its price is read off the pass's memoized fold of the card, so
            an act that settles one payment leaves the others priced as they
            stood before it.  That figure cannot be booked: a transfer's settle
            prices from a pass of its own, and
            :func:`~._accept._reject_paid_otherwise` compares what each
            plan was paid at with what was reviewed for it, so such an act is
            refused by name rather than recorded.
        books_start: Where the account's books start
            (:class:`~app.services.cash_ledger.BooksStart`) -- the day, and
            the figure that day holds (plan step **balance:X-f3c-2b-2b**).
            **The START and not the opening record** since card step#2436
            (**ruling#3954**): a configured loan's books start on its
            origination, so the pass bounds its lines where its movements
            are bounded, and the loan's opening record is read by nothing
            here.  No door builds a pass for a loan today (each loads its
            account through ``load_cash_account_or_404``), so that half is
            structural rather than reached.  **On the scope by its own
            rule**: no act this package performs writes
            ``budget.account_openings`` or a loan's terms.
            **What it buys is SHARING rather than a saved read**, and a
            first draft of this line said 378 reads, which nothing would
            have made: :func:`~._gaps._split_at_books_open` takes the
            start as a parameter and would hoist one read whatever this
            field did.  What the field buys is that the split and every
            door read the SAME one, which makes the SCREEN and the DOORS
            provably one answer about which lines the books can hold:
            :func:`~._reads.review_set` splits on it and
            :meth:`reject_line_before_books_open` refuses on it, off one read.
        candidates: Every row the account could offer, priced
            (:func:`~._candidates.candidates_for`), those a line already
            explains among them.
        destinations: Every budget line a bank line could become a purchase
            against (:func:`~._destinations.destinations_for`), before any that
            has closed since is narrowed out.  **On the BUDGET accounts**, where
            :attr:`candidates` are the statement's own: a card's swipe goes in
            an envelope on Checking and matches a movement on the card.
    """

    accounts: PassAccounts
    calendar: "pay_calendar.PayCalendar"
    basis: AmountBasis
    books_start: BooksStart
    candidates: Candidates
    destinations: "tuple[PurchaseDestination, ...]"

    @property
    def owner_id(self) -> int:
        """Return the user the caller proved owns the account."""
        return self.accounts.owner_id

    @property
    def account_id(self) -> int:
        """Return the account whose STATEMENT is being reviewed.

        The one its lines, its matches and every movement this pass records
        name.  Where an envelope sits is
        :attr:`~._accounts.PassAccounts.budget_ids`' answer and never this
        one's.
        """
        return self.accounts.statement_id

    @cached_property
    def covered_paychecks(self) -> "frozenset[int]":
        """Return the ids of the paychecks this account's recorded lines cover.

        See :func:`~._covered.covered_paychecks`.  Read once for the pass: it
        bounds the plans of this account and of the others alike.
        """
        return covered_paychecks(self.account_id, self.calendar)

    @cached_property
    def filed(self) -> FiledMerchants:
        """Return what this account's sources say of its merchants.

        See :func:`~._vocabulary.filed_merchants`.  Read once for the pass and
        only where something asks: the match door asks it of every act in a
        press, and the review it is drawn from reads the same one.
        """
        return filed_merchants(self.account_id)

    @cached_property
    def other_accounts(self) -> RowsOnOtherAccounts:
        """Return what the owner recorded on every account but this statement's.

        See :mod:`._other_accounts`.  **Beside** :attr:`candidates` **and never
        in it**: nothing here may be matched to a line of this statement.
        Without those a line already explains, where :attr:`candidates` leaves
        that to each act, because no act of this pass matches a row on another
        account.
        """
        return rows_on_other_accounts(
            self.accounts, self.calendar, self.basis, self.covered_paychecks,
        )

    def after_the_matches(self) -> "ReviewScope":
        """Return this pass as its matches have left it, for the acts that follow them.

        The offers are read again, with the same paychecks and prices
        (a Decision on step#6233): a bill a match has just paid is still a plan in
        :attr:`candidates`, and an ADD judged against it would be refused for
        money that has now been explained.  The prices of the plans still to pay
        are worked out again with them, so a carried-in amount a match has just
        moved is judged at what the next page would show.

        :attr:`destinations` need no second reading: each reader of them asks the
        rows themselves again (:func:`~._destinations.current_destinations`), and
        a match makes no envelope.

        Returns:
            A :class:`ReviewScope` with its own :attr:`other_accounts`, read again
            when first asked: a match can settle a transfer whose other side is
            on one of those accounts.
        """
        return replace(self, candidates=candidates_for(
            self.account_id, self.calendar, self.basis,
        ))

    def period_holding(self, day: "date", subject: str) -> "pay_calendar.DerivedPeriod":
        """Return the pay period covering *day*, refusing if none does.

        **The PERIOD and not its id since plan step ``balance:X-bi-7b``**: the
        one-off producer the minting doors call takes the paycheck as the owner's
        calendar derived it (``one_off.place_row_of``), which is what this lookup
        already found.  Handing back the id alone made the
        producer re-resolve the same period from the same calendar -- a
        second lookup of one fact inside one request -- so the whole value is
        threaded and a caller that needs the id reads ``period_id`` off it.

        **ONE statement of it for the whole package** (plan step
        ``bank_import:X-f6d-4``): :mod:`._create` places a purchase it records
        and :mod:`._variance` places the row it mints for a group's
        difference, and the two had the identical body apart from one noun.
        A second spelling of "which paycheck holds this day" is this arc's own
        root cause 1 on the column that decides which budget a movement lands
        in.

        **It is a method rather than a free function taking a calendar**,
        because the calendar it must use is THIS pass's.  Loading a second one
        is what :func:`~._create.create_purchase_from_line` was doing until
        plan step ``bank_import:X-f6a-3c-2``, and under READ COMMITTED the two
        can differ -- so a line could be OFFERED against one calendar and
        PLACED against another.  Taking it off the scope makes that
        unrepresentable rather than merely avoided.

        **Plan step balance:X-i3 does not retire that argument, and this is
        the one site in the package where saying so needs care.**  Every
        placement runs inside a POST, so the transaction is a command's and
        the two reads really are two snapshots.  It is also the only
        accommodation here whose two halves sit in DIFFERENT requests -- a
        line is offered by the GET and placed by the POST, which no
        per-request snapshot could ever reconcile -- so what makes the pairing
        safe is that the POST re-derives BOTH from one scope of its own, which
        is exactly what this method being a method enforces.

        **WHICH day a caller passes is the caller's decision and they differ**:
        a purchase is placed by the day it was MADE, because it has a budget
        clock of its own, and a residual by the day the match POSTS on,
        because it has none -- it IS the movement.

        Args:
            day: The civil day the money is placed by.
            subject: What is being placed, for the refusal's sentence -- "this
                purchase" or "the difference on this match".  Taken rather
                than composed here, because a refusal an owner reads has to
                name the act they performed.

        Returns:
            The covering :class:`~app.services.pay_calendar.DerivedPeriod`,
            always a SAVED one (its ``period_id`` is set).

        Raises:
            ValidationError: When no SAVED period covers it.  **Both of
            ``period_containing``'s two answers reach here**: a day before the
            owner's first payday, and one past the generated horizon.  The
            review screen splits off only the FIRST
            (:func:`~._gaps._split_at_calendar_open`), so a line posted past
            the last saved period reaches a caller -- which is why callers
            resolve this BEFORE they write anything.
        """
        period = self.calendar.period_containing(day)
        if period is None:
            raise ValidationError(
                f"{no_period_refusal(day, subject)}  Nothing was changed."
            )
        return period

    def reject_line_before_books_open(
        self, posted_on: "date", subject: str,
    ) -> None:
        """Refuse an act over a line this account's books cannot hold.

        **This pass's spelling of the boundary**
        (:func:`app.services.cash_ledger.reject_line_before_books_open`, plan
        step **balance:X-f3c-2b-2b**, finding **N-383**), bound to the books
        start this pass resolved -- the same relationship
        :meth:`~._reads.ReviewSet.search_gap_for` has with
        :func:`~._gaps.search_gap`.

        **It is a method for the reason** :meth:`period_holding` **is one**:
        the start it must use is THIS pass's, and a door loading a second
        one could judge a line against a start the screen never saw.  Under
        READ COMMITTED that is a real difference and not a theoretical one --
        both the GET that offers a line and the POST that records it are their
        own snapshots, and a restatement can commit between them.

        **Every door asks it, and the review screen has ALREADY split such a
        line out** (:func:`~._gaps._split_at_books_open`), so nothing this
        pass offers can reach it.  It is live rather than defensive all the
        same: a page rendered before a restatement moved the books forward
        posts line ids the current books no longer hold, and an act naming a
        line the screen never showed is exactly what a form door must refuse
        by name rather than let abort at COMMIT.

        Args:
            posted_on: The day the bank posted the line.
            subject: What is being recorded, named as the owner would name it
                -- "this purchase", "this deposit", "this match".

        Raises:
            ValidationError: When the line posted on or before the day this
                account's books start.  A 400, for the reason
                :meth:`period_holding`'s is.
        """
        reject_line_before_books_open(
            self.account_id, self.books_start, posted_on, subject,
        )

    @classmethod
    def build(cls, ctx: "BalanceContext", account_id: int) -> "ReviewScope":
        """Derive the scope for one pass over one account.

        The expensive call in the app's whole import path, made once.

        Args:
            ctx: The route's read pass, built for the user the caller proved
                owns the account.  Its calendar and its basis are this scope's,
                and it names the owner (task#2859).
            account_id: The account whose statement is being reviewed.

        Returns:
            The :class:`ReviewScope`.

        Raises:
            PayCalendarError: From
                :meth:`~app.services.balance_at.BalanceContext.calendar`, when
                the owner has paydays and no resolvable cadence.  Fails loud rather than
                rendering as a designed refusal: a matcher cannot bound a row
                without the calendar that says which paycheck it is budgeted
                in, and answering anyway is the unbounded state finding
                **N-312** records.
            BaselineMissingError: From
                :meth:`~app.services.balance_at.BalanceContext.amounts`,
                answered by the application-level handler that renders the
                setup-recovery page (ruling **R-BW**).  The RAISING form is
                right here on that ruling's own criterion: this pass's answer
                is UNDEFINED without a scenario, because a basis prices rows
                from a scenario's salary profiles and a scenario's loans and
                there is no honest figure to publish when nobody can say
                which.
            RuntimeError: From
                :func:`~app.services.cash_ledger.required_books_start`, when
                the account is no configured loan and carries no
                ``budget.account_openings`` row at all -- a broken invariant
                rather than an empty state, and one this pass inherits rather
                than softens.  Every account gets one at creation and
                migration ``a7c41f9d2b60`` backfilled the rest; answering
                "then every line is recordable" would offer acts on money
                whose level nothing states, which is the fabrication that
                loader exists to refuse.
        """
        calendar = ctx.calendar()
        # ONE basis for the pass (plan step X-au-j, finding **N-309**): the
        # read pass's own, which holds the BASELINE pin and whose deriver prices
        # a card's worked-out payment (task#2859).  It is also whose BUDGET this
        # pass is: every list of what the account could offer asks for that
        # budget's plans and the money recorded for them, and for no other's
        # (a Decision on step#6233).
        basis = ctx.amounts()
        accounts = PassAccounts.of(ctx.user_id, account_id)
        return cls(
            accounts=accounts,
            calendar=calendar,
            basis=basis,
            # ONE read of where the books start for the whole pass (plan step
            # **balance:X-f3c-2b-2b**; the start since ruling#3954).  The
            # screen splits its lines on it and every door refuses on it, so
            # the two cannot disagree about which lines the books hold.
            books_start=required_books_start(account_id),
            candidates=candidates_for(account_id, calendar, basis),
            # **The CALENDAR rather than the owner id** since pay-calendar
            # plan step C4-a-4: it IS the ownership scope, and it is where each
            # offered line's paycheck span is derived from, so this producer
            # and ``candidates_for`` above it bound their answers by one value.
            destinations=tuple(
                destinations_for(accounts.budget_ids, calendar),
            ),
        )
