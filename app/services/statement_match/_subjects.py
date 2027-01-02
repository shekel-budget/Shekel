"""The app's four matchable SUBJECTS, as one value the whole package passes.

Split out of :mod:`._offers` at plan step ``credit_card:CC-5-4a-1``, when
that module crossed the 1,000-line bound (ruling **balance:R-IR**: the
session that breaks a module splits it, by SUBJECT).  The seam is the one
:mod:`._offers`' own docstring drew: a :class:`~._offers.MatchProposal` is a
correspondence the app OFFERS between what the bank recorded and what the app
already holds -- and what the app holds is THIS module's value.  A
:class:`CandidateRow` is one app-side subject priced and dated as the app
holds it, :class:`RowKind` says which of the four subjects it is (the
fourth, a transfer's LEG, since leaf ``balance:X-bi-6-4c-1``), and
:class:`Candidates` is an account's whole offerable set.  Nothing here knows
a bank line.

Services-boundary discipline (``CLAUDE.md`` Architecture): frozen dataclasses,
no Flask import, no query, no clock read.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import SettledDayBasisEnum

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import DerivedPeriod
    from app.utils.kinds_of_day import MovedOn


class RowKind(enum.Enum):
    """Which of the app's four matchable subjects a candidate is.

    **Two facts are tagged by one kind, and a third member is what made
    them two** (plan step ``credit_card:CC-5-4a-1``, ruling **R-CC43**).
    WHAT the candidate names -- a plan
    (:class:`~app.models.transaction.Transaction`) or money that moved
    (:class:`~app.models.financial_event.EventSide`) -- and WHOSE
    RECORD the candidate's figure, clock and settle door are.  The first two
    kinds agree on both: a PURCHASE is an entry stating its own figure on its
    own day, settled by the entry editor; a TRANSACTION is a row stating its
    figure over its pay period, settled by its status verb.  A SETTLEMENT
    is an ENTRY (the payment the status seam records for a settled
    row) whose figure, clock and
    door are its ROW's: the match names the payment, on the account the
    money moved through; the price is the row's record; the window is the
    row's paycheck; a match dates it by re-settling the row.

    **A LEG is one side of a still-planned TRANSFER, on the screen's
    account** (leaf ``balance:X-bi-6-4c-1``, rulings **R-BAL87**,
    **R-BAL159**): its figure is what settling the transfer would book on
    this account (its transfer's answer from
    ``transaction_service.settle_amounts_by_key``,
    :func:`~._settle_price.settle_prices`), its clock is the transfer's
    paycheck, and its door is the transfer's
    (``settle_transfer``).  It is keyed by the TRANSFER's id, not by the
    hidden shadow row the transfer service wrote on this account until plan
    step ``balance:X-bi-6-4d-2``:
    R-BAL87 makes a leg's identity ``(transfer, account)``, and on ONE
    account's screen the account is the scope's, so the transfer names the
    leg and the kind says it is one (R-BAL159) -- no identity test is asked
    of the id's shape.  It names no entry: what an accepted match
    records is the payment the settle writes, a SETTLEMENT (ruling
    **R-CC43**).  Until this leaf a transfer was offered as its shadow, a
    TRANSACTION, which ``X-bi-6-4d`` would have left with nothing to offer.
    A PAID transfer's side is a SETTLEMENT whose parent is the transfer's
    leg rather than a row (:attr:`CandidateRow.transfer_id` set,
    :attr:`CandidateRow.parent_id` ``None``).

    **The MOVEMENT is the subject of every settled match** (ruling
    **R-CC43**, developer 2026-09-21): a settled row is offered as its
    payment on whichever account that is on, a Projected
    row as itself, and an accepted match names the
    payment the settle recorded -- never the row.  Through plan step
    ``credit_card:CC-5-3`` a settled row was offered as a TRANSACTION on its
    own account and priced by its payment there, which left a bill charged
    to the card (its payment on the card, its row on checking) with no
    subject on either screen.

    **It is TAGGED by the reader that produced the candidate, never derived
    downstream**, which is the rule :class:`OfferKind` states one package over
    after deriving it mis-captioned a live `$1,958.87` reimbursement.  A
    site that asks which TABLE the member names reads :attr:`names_an_entry`;
    a site that asks whose RECORD it is compares against :attr:`PURCHASE`
    (the one kind that states its own) -- and reading the wrong fact is not a
    typo, it is a movement's id handed to a row's door.
    """

    TRANSACTION = "transaction"
    PURCHASE = "purchase"
    SETTLEMENT = "settlement"
    LEG = "leg"

    @property
    def names_an_entry(self) -> bool:
        """Return whether a candidate of this kind names money that moved on this account.

        Asked of the kind rather than spelled at
        each writer and reader: a side's id (``money_moved.Side.id``) for a PURCHASE and a
        SETTLEMENT.  A TRANSACTION names a ``transactions`` row and a LEG a
        ``transfers`` row, and no match is ever OF either: the accept door reads
        each back as the payment its settle recorded before it records
        the act (``_accept._as_recorded``).

        Returns:
            ``True`` for the two entry kinds.
        """
        return self in (RowKind.PURCHASE, RowKind.SETTLEMENT)


@dataclass(frozen=True)
class CandidateRow:  # pylint: disable=too-many-instance-attributes
    """One app row a bank line could be, priced and dated as the app holds it.

    Pylint: too-many-instance-attributes -- **the subject genuinely has this
    many facts**, and the value does not want splitting.
    It describes ONE row drawn from either of two tables, for seven consumers
    that each read a different subset: the proposer reads the amount, the days
    and whether the bank's own figure could be written here, the assignment
    reads the days, the screen reads the label and the kind, the accept door
    reads the kind, the id and the routing links, the unmatched-rows panel
    reads the projection day, the double-count safeguard
    (:mod:`~._already_held`) reads the envelope's definition, the category
    and whether the row is itself an envelope, and
    :func:`~._submission.as_reviewed` reads
    the figure and the revision together.  ``TransferSpec`` carries the same
    disable for the same reason.  Two fields were MERGED rather than disabled around:
    ``earliest_day`` and ``expected_on`` were one fact for the only kind that
    has both -- and ``expected_on`` is a PROPERTY now, derived from the two
    facts it was a copy of.

    Attributes:
        kind: Which of the four subjects it is (:class:`RowKind`): the
            table :attr:`row_id` indexes, and whose record the figure, the
            clock and the door are.
        row_id: Its primary key within that table -- the movement's for a
            SETTLEMENT, whose row is :attr:`transaction_id`, and the
            TRANSFER's for a LEG, whose account is the screen's (ruling
            **R-BAL159**).
        name: The row's OWN name, and nothing a screen adds to it: a bill's
            or a deposit's, a PURCHASE's envelope and what was bought in it
            ("Groceries: Walmart"), the name of the bill a SETTLEMENT pays,
            and which way a transfer moves and the account at its other end
            ("Transfer to Everyday Card").  It is where the merchant a bank
            line names is looked for (:func:`~._near.names_the_merchant`), so
            nothing that only helps a reader place the row belongs in it;
            what a screen calls the row is :attr:`label` (finding#6072).
        cash_amount: Its SIGNED cash effect on this account -- positive INTO,
            the same convention ``bank_statement_lines.amount`` uses, so the
            comparison is a subtraction rather than a sign negotiation.
        bank_day: The day the bank took the money and how that day is known
            (:attr:`app.services.money_moved.Side.bank_day`), or ``None`` for a
            plan and for a purchase the bank has not been seen to take.  How it
            is known decides a window (:attr:`expected_window`): ``asserted`` is
            the reconcile panel's UPPER BOUND, ``observed`` a day a bank
            statement showed, ``entered`` the owner's own.
        transfer_id: The transfer when this candidate is one side of one --
            a LEG, or a SETTLEMENT that is a leg's payment -- else ``None``.
            Carried because a transfer settles through ``transfer_service``
            and not through the transaction verb, and a writer that had to
            re-derive that would be a second place for the partition to be
            stated.  For a LEG it is :attr:`row_id` again, the one value the
            leg's constructor reads both from.
        other_account_id: The account at the transfer's OTHER end, for one
            side of a transfer, else ``None``.  Carried so the TRANSFER door
            can ask which of the transfers this account holds run between
            the line's account and the one the owner named
            (:class:`~._homes.TransferHome`, ruling#5461), off the
            row the offer set already priced.
        other_side_matched: Whether a bank line on the OTHER account is
            matched to the transfer's other side, for one side of a transfer;
            ``False`` for every other row.  The transfer's one figure is then
            a bank's already, so this side cannot take a different one
            (:attr:`figure_is_correctable`): the two statements disagree, and
            nothing here can say which is wrong.  Read in one statement per
            offer set (:func:`app.services.money_moved.other_sides_explained`).
        into_a_liability: Whether this row is one side of a transfer whose
            money goes INTO an account the owner owes on, a card or a loan
            (:func:`~app.services.account_category.is_liability_account` of
            its ``to_account``); ``False`` for every other row.  Carried
            because a line the bank files as paying another account the
            owner holds is suggested only such a side
            (:func:`~._undisposed.inbox_partition`, ruling#5704,
            ruling#5793), and the grid's badge asks that of rows it builds
            without a session read per row.
        parent_id: The envelope a PURCHASE belongs to, or the row a
            SETTLEMENT is the payment of, else ``None`` -- a transaction IS a
            parent and names no other, and a leg's payment pays no row (its
            parent is the transfer, :attr:`transfer_id`).  Carried so the proposer can decline
            to offer a group holding an envelope AND a purchase inside it,
            which the accept door always refuses because the envelope's
            figure already covers its own purchases; without it the screen
            renders an Accept button that can never succeed.  For a
            SETTLEMENT it is the row whose door a match dates it through
            (:attr:`transaction_id`).
        envelope_definition_id: The DEFINITION the envelope a PURCHASE is in
            is a row of (``transactions.template_id``), which names that
            envelope across pay periods where :attr:`parent_id` names one
            period's row of it.  ``None`` for every other kind: a payment is
            in no envelope, whatever row it pays.  Carried so the
            double-count safeguard can ask whether a purchase sits inside the
            envelope a merchant's rule files into (ruling
            **bank_import:R-BI19**) of the row as it was read, rather than
            asking the database for the parent again.
        definition_id: The bill, deposit or transfer a plan is one occurrence of, or a
            SETTLEMENT the payment of one of (``transactions.template_id`` or
            ``transfers.transfer_template_id``, which :attr:`definition` tells apart).
            ``None`` for a PURCHASE, whose envelope is :attr:`envelope_definition_id`, for a
            plan no schedule wrote, which is one purchase of its own whatever else its item
            holds (step#6532), and for a paid transfer whose definition was deleted.
        category_id: The category the books file this money under, or ``None``
            where they file it under none: the row's own, its envelope's for a
            PURCHASE, the row's it pays for a SETTLEMENT, and the transfer's
            for a transfer's side.  Carried so a deposit an income rule
            answers can be told from money the owner filed as something else
            (:class:`~._homes.IncomeHome`, ruling#5150).
        is_envelope: Whether the row this candidate is, or is the payment of,
            is an ENVELOPE: money set aside for purchases, which its
            definition says (``Transaction.tracks_purchases``).  ``False`` for
            a purchase, which is IN one, and for a transfer's side.  Only an
            envelope holding no purchase is ever a candidate, since one
            holding any is worth ``$0.00`` to the offer (ruling
            **R-BAL81**).  See :attr:`is_planned_envelope`, the question its
            one reader asks.
        budgeted_on: What the owner calls the account the bill a SETTLEMENT
            pays is planned on, where its money moved through ANOTHER one (a
            checking bill paid from the card); ``None`` where the two are one
            account, and for every other kind.  :attr:`label` says it.
        period: The paycheck this row is BUDGETED in, as the calendar derived
            it -- a transaction's own, and for a purchase its envelope's.
            **Carried for BOTH kinds since plan step ``bank_import:X-gz``**
            (ruling **R-BI9**): the match list prints every row's budgeted
            placement, and a purchase's was on no field at all -- the row
            carried its purchase day under the name ``expected_on`` and its
            envelope's period nowhere, though the constructor had it in hand.
            No constructor builds a row whose paycheck the calendar does not
            carry (:mod:`._valuation`), so it is ``None`` for none of them.
        purchased_on: The day a PURCHASE was made, which is its budget clock
            (``money_moved.Share.happened``, ruling **R-FW**);
            ``None`` for a transaction and for a SETTLEMENT, whose only
            budget clock is the row's period -- the day a payment
            happened IS the day its bank took it (ruling **R-BAL39**), so it is not a
            second clock and the reader does not carry it as one.
            :attr:`expected_on` and :attr:`expected_through` are DERIVED from
            these two rather than stored beside them, so the span the matcher
            bounds by and the placement the pane prints are one fact.
        open_year: The calendar year any day of which this money may move on,
            for a plan that settles a TAX RETURN: the year after the tax year
            (step#7648).  ``None`` for every other row, whose paycheck is the
            whole of what it says.  A refund planned for March 15 comes when
            the return has been filed and accepted, in February or in June, so
            its paycheck says when it is expected and not when it may come.
        version_id: WHICH REVISION of the row this is, which rises on every
            save of anything the page shows of it.  A PURCHASE's is its own
            (:attr:`app.services.money_moved.Share.version`) and a plan's is the
            plan's.  A SETTLEMENT carries its own plus its plan's, a bill's or
            a transfer's (:func:`~._valuation.recorded_rows`), because the page
            calls it by the plan's name: a plan can be renamed or moved to
            another paycheck without its payment changing, and both only rise,
            so the sum rises on a change to either.

            **It is carried because a second module needs the fact and cannot
            ask for it.**  A review has two moments -- the screen states a correction, the owner
            presses later -- and until plan step ``bank_import:X-f6d-3``
            nothing compared the row the screen described with the row the door
            was about to write (finding **N-336**).
            :class:`~._submission.ReviewedRow` is where that comparison lives,
            and its docstring carries the measurement for why this coordinate
            and the figure are BOTH needed: neither one sees the other's
            writers.
    """

    kind: RowKind
    row_id: int
    name: str
    cash_amount: Decimal
    bank_day: "MovedOn | None"
    version_id: int
    transfer_id: "int | None" = None
    other_account_id: "int | None" = None
    other_side_matched: bool = False
    into_a_liability: bool = False
    parent_id: "int | None" = None
    envelope_definition_id: "int | None" = None
    definition_id: "int | None" = None
    category_id: "int | None" = None
    is_envelope: bool = False
    budgeted_on: "str | None" = None
    period: "DerivedPeriod | None" = None
    purchased_on: "date | None" = None
    open_year: "int | None" = None

    @property
    def is_settled(self) -> bool:
        """Return whether the bank is recorded as having taken this money.

        A match SETTLES a row where this is ``False`` and is read over what one
        says where it is ``True``, and which of the two a proposal would do is the one thing a
        reviewer most needs told.  A payment always has a bank day, given or worked out
        (``money_moved.Side.bank_day``), so it
        is ``False`` for a plan, and for a purchase still on its way.
        """
        return self.bank_day is not None

    @property
    def label(self) -> str:
        """Return what a screen or a sentence calls this row.

        Its :attr:`name`, and after it the one thing a reader looking at ONE
        account's statement cannot see from the name:

        * a payment whose bill is planned on another account says which, so
          they know which plan it settles;
        * a transfer's side says it is one side, because the other account
          holds a side of its own.

        **Worked out and never stored**, so these words cannot reach the test
        that looks for a merchant's name (finding#6072): an Amazon line was
        named by ``Hotel (budgeted on Amazon Savings)``, asked about at any
        figure and offered as a near miss.

        Returns:
            The name, with those words in brackets after it where there are
            any.
        """
        if self.transfer_id is not None:
            return f"{self.name} (transfer leg)"
        if self.budgeted_on is not None:
            return f"{self.name} (budgeted on {self.budgeted_on})"
        return self.name

    @property
    def label_and_figure(self) -> str:
        """Return what a sentence a service writes calls this row, and its figure.

        The figure carries no sign, because each such sentence says which way
        the money goes, and a currency symbol, because no template filter
        reaches it.

        Returns:
            For example ``Groceries: Food Lion ($50.00)``.
        """
        return f"{self.label} (${abs(self.cash_amount):,.2f})"

    @property
    def transaction_id(self) -> "int | None":
        """Return the ``transactions`` row whose RECORD this candidate is.

        The row a settle door is asked to move (:func:`~._moving._apply_day`)
        and the row a proposal claims WHOLE (:func:`~._verdict`): the
        candidate itself for a TRANSACTION, its row for a SETTLEMENT (plan
        step ``credit_card:CC-5-4a-1``).  ``None`` for a PURCHASE, whose
        record is its own and whose parent is a container rather than the
        subject -- a reader that wants the container reads :attr:`parent_id`
        -- and for a LEG and a leg's payment, whose record is a transfer's
        (:attr:`transfer_id`; leaf ``balance:X-bi-6-4c-1``).

        Returns:
            The row id, or ``None`` for a purchase or a transfer's side.
        """
        if self.kind is RowKind.TRANSACTION:
            return self.row_id
        if self.kind is RowKind.SETTLEMENT:
            return self.parent_id
        return None

    @property
    def definition(self) -> "tuple[bool, int] | None":
        """Return what this row is one occurrence of, across paychecks.

        Two plans of one bill, and a bill and its earlier payments, are known as one bill's by
        this and never by a name (:mod:`._certain`, :mod:`._known_stores`, step#7760).

        Returns:
            Whether it is a transfer and its definition's id, since a bill and a transfer are
            numbered apart and one number can name one of each; ``None`` where
            :attr:`definition_id` is.
        """
        if self.definition_id is None:
            return None
        return self.transfer_id is not None, self.definition_id

    @property
    def records_money_moved(self) -> bool:
        """Return whether this row says money HAS moved, not that it will.

        A purchase the owner logged, whatever its cash clock says, and any row
        marked paid.  What is left is a PLAN: a bill, an envelope or a
        transfer still projected, which asserts only the paycheck it is
        budgeted in.  :func:`~._reads._held_rows` is the
        reader: a record is read whatever its day, and a plan where a line is
        near its paycheck.

        Returns:
            ``True`` for a purchase and for a settled row of any kind.
        """
        return self.kind is RowKind.PURCHASE or self.is_settled

    @property
    def planned_in(self) -> "str | None":
        """Return which paycheck this row's money is planned in, while it is only planned.

        What tells two plans of one name apart (ruling#7804): a deposit on a
        payday is near that day's pay and the next payday's, both called
        *Salary*.  In the words the match list prints beside the same row
        (:func:`~._dating.row_days`), so the owner finds there what the card
        named.

        Returns:
            For example ``01/19 - 02/01``.  ``None`` for a row that records
            money moving, whose paycheck tells nobody where that money is, and
            for one whose paycheck the calendar could not name.
        """
        if self.records_money_moved or self.period is None:
            return None
        return self.period.label

    @property
    def is_planned_envelope(self) -> bool:
        """Return whether this row is money set aside and not yet spent.

        An envelope nobody has bought anything from or marked paid: what it
        holds is what its owner MEANT to spend, so it is not money the books
        already hold (ruling **bank_import:R-BI19**).  One marked paid with no
        purchase in it records money that did move.

        **It is a narrower fact than** :attr:`records_money_moved` **being
        false**, which a planned bill answers too.  What is left of a bill is
        most often one payment, so a line near it may be that payment at
        another figure; an envelope is set aside for any number of purchases.

        Returns:
            ``True`` for an envelope still Projected.
        """
        return self.is_envelope and not self.records_money_moved

    @property
    def is_a_bill(self) -> bool:
        """Return whether this row is a bill, planned or paid: one plan that money goes out for.

        What another of the bank's charges could be part of (step#8039), which a purchase and a
        transfer are not.  **An envelope he marked Paid at one figure is paid as a bill is**, and
        answers so.  One still planned does too, and no line is asked about it: what is spent
        from it is a purchase (:func:`~._already_held.row_could_be`).

        Returns:
            ``True`` for a bill, and for what one was paid with.
        """
        return self.transaction_id is not None and self.cash_amount < Decimal("0")

    def is_outside_its_paycheck(self, day: date) -> bool:
        """Return whether *day* falls outside the paycheck this row is budgeted in.

        Args:
            day: The day to place, such as the purchase date a match would
                show (:func:`~._offers.corrected_purchase_day`).  Another
                date never moves the purchase: it stays in its envelope, whose
                paycheck that date may not be in.

        Returns:
            ``True`` where :attr:`period` is known and does not hold *day*.
            ``False`` for a row whose paycheck the calendar could not name,
            because nothing can be said about it.
        """
        return self.period is not None and not self.period.covers(day)

    @property
    def expected_on(self) -> "date | None":
        """Return the FIRST day the app believes this row's money could have moved.

        The purchase day for a purchase, the pay period's start for a
        transaction and for a settlement (the row's paycheck, plan step
        ``credit_card:CC-5-4a-1``).  Three consumers, and for a PURCHASE it is one fact doing
        all three jobs: it makes "the bank never showed this" answerable for a
        row carrying no settle day (a projection dated eighteen months out is
        not a payment the bank failed to make -- 712 such rows on the
        developer's own account); on a PURCHASE it is also a FLOOR, since
        ``update_entry`` refuses a settle day before it
        (``_reject_settled_before_purchase``, 23 such pairs measured); and it
        opens :attr:`expected_window`, which is what BOUNDS a row the app has
        never settled.

        Returns:
            The day, or ``None`` for a row the app cannot date at all.
        """
        if self.kind is RowKind.PURCHASE:
            return self.purchased_on
        return None if self.period is None else self.period.start_date

    @property
    def expected_through(self) -> "date | None":
        """Return the LAST such day.

        The pay period's END for a transaction, and the purchase day again for
        a purchase, whose budget clock is a single day rather than a span.
        **It is the half that was missing, and its absence had no bound at
        all**: plan step ``bank_import:X-f6a-3c``, finding **N-312**.  See
        :attr:`expected_window`.

        Returns:
            The day, or ``None`` exactly when :attr:`expected_on` is.
        """
        if self.kind is RowKind.PURCHASE:
            return self.purchased_on
        return None if self.period is None else self.period.end_date

    @property
    def expected_window(self) -> "tuple[date, date] | None":
        """Return the days the app believes this row's money moved between.

        **The one place "when does the app think this happened" is answered**,
        because the answer differs by row kind and by whether the row has been
        settled, and stating it at each asking site is how a whole kind came to
        have no answer at all.

        * a row with an OBSERVED bank day is a point: that is
          the day a statement showed the money moving, and an observation beats
          a belief, so the projection is not consulted;
        * a PURCHASE settled by the RECONCILE PANEL spans ``purchased_on`` to
          its bank day, because that day is a BOUND and not an observation --
          see the measurement below.  On a card the panel records the purchase
          day itself (task#2958), so it is a point there, as an
          unticked purchase is.  A BILL ticked the same way keeps its
          point for now, which the same passage explains;
        * a PURCHASE is a point at ``purchased_on``.  Every purchase has one, so "undated"
          is true of a purchase's CASH clock and false of the purchase.  Plan
          step ``bank_import:X-f6a-3a``, ruling **R-FW**;
        * a TRANSACTION is its PAY PERIOD, start to end.  Its ``expected_on``
          alone is a budgeting fact rather than an observation, so a rule
          reading it as a point would be claiming the app knows a day it does
          not; the period is the span the app actually asserts, and it is the
          whole of what it asserts.  A SETTLEMENT is its ROW's period on the
          same argument (plan step ``credit_card:CC-5-4a-1``): a payment's
          budget clock is the bill's paycheck, and the day it carries is the
          row's settle day mirrored, a point exactly when the row's was;
        * a TRANSACTION that settles a tax return is the whole year it is filed
          in (:attr:`open_year`), and on to the end of its paycheck where it was
          carried forward past that year.

        **The bound this produces is CADENCE-RELATIVE, and saying so is part
        of stating it.**  The owner's cadence (a ``budget.pay_eras`` row's
        since plan step ``pay_calendar:C17-a``) is user-stated, a day count
        1..365 or a day of the month, so the days a line may be posted on and still
        claim a bill run to the period's length plus twice
        :data:`~._pairing.DAY_WINDOW`: 35 for a weekly owner, 42 for the
        biweekly one this was measured against, 58 monthly, and 393 at an
        annual cadence -- where it is barely a bound at all.  That is the
        honest consequence of bounding a row by what the app itself asserts: an
        owner who budgets in coarser blocks has asserted less about when the
        money moves, and inventing a tighter claim on their behalf is the
        substitution ruling **R-FW** rejected one clock over.  What keeps it
        safe at every cadence is that the owner reviews a proposal before it
        commits (**R-FP**), and that an import makes one with nobody looking
        only where nothing else fits (:mod:`._certain`).

        **A TRANSACTION answered ``None`` here until plan step X-f6a-3c, and
        that was finding N-312: a bill the app has never marked as paid could
        be claimed by a bank line of any date whatever.**  Measured on the
        developer's own clone: 610 unsettled transactions, 600 of them
        projections dated past the statement's last day, and when the settled
        partner is removed from an amount group **44 of the statement's own
        lines immediately pair with a future projection** -- the worst a
        2026-04-01 line taking a mortgage transfer budgeted 2026-08-27, 148
        days later.  It never fired on the first import only because a settled
        row won every amount race; the second import is where the app's own
        rows have run out.  The earlier reasoning -- that bounding a bill would
        refuse the arm which settles a row nobody has marked as having happened
        -- was re-measured and does not hold: every one of the 51 rows that arm
        settles today is a PURCHASE, already bounded by its own day, and 0
        proposals name an unsettled transaction on either the first pass or the
        second.

        **An ASSERTED settle day is a BOUND, and reading it as a point made
        the matcher blind to the rows it most needed to see.**  The reconcile
        panel stamps the day the owner asserted the BALANCE for --
        ``reconcile_service._purchases.record_settled_days`` says so in as many
        words, *"``settled_on`` is an UPPER BOUND on the true posting day"* --
        while this property read every settle day as the day a statement
        showed.  Two packages, one column, two meanings.

        **The row now SAYS which it holds** (plan step X-az, finding **N-332**).
        This branch asked whether a balance was named until then, which is
        a different question -- WHICH statement was seen to show this money --
        and it happened to answer the same way for the two writers it met.  It
        could not see the third: a day the owner typed carries no link, so it
        read as a bank observation and got a point.  How the day is known is
        the fact itself, and the branch names the member it is about.  Measured on the
        developer's own dev database 2026-08-21: all 61 reconciled purchases on
        Checking carry the bank day ``2026-08-18``, and **59 of them sit more
        than** :data:`~._pairing.DAY_WINDOW` **days after their purchase day**
        (worst: 128).  So a point at ``settled_on`` put them out of reach of
        their own bank lines, every such line read as unexplained, and the
        merchant rule offered to RECORD it -- **50 duplicate
        purchases worth `$3,590.00`**, among them a `$18.64` Food Lion the app
        already held on the bank's own day.  The remedy is to say what the app
        actually knows: the money moved between the day the row was budgeted
        for and the day the balance was asserted.  On a card the panel stores
        the day the purchase was made (``reconcile_service._rows.Statement
        .settle_day_of``), so its two ends meet there, but for one made before
        the card's books opened, which ends on the first day they count.

        **PURCHASES only, and that is a measured scope rather than a
        half-finished one** (developer decision 2026-08-22).  The panel then
        stamped bills and transfer shadows identically, so the argument for
        widening them was the same -- but the EVIDENCE was not, and neither
        was the risk.
        ``budget.transactions`` carries **zero** reconciled rows today, so that
        arm would ship on argument alone; and a purchase's floor is a rule the
        database holds (``app/event_infrastructure.py``) while a
        bill's is its pay-period start, which this docstring calls a budgeting
        fact and refuses to read as a point *for that very reason*.  Widening a
        bill therefore opens a span with no floor and no cost signal: a
        `$1,910.95` payment budgeted 2026-01-05..01-18 and reconciled 08-18
        spans **225 days** in which :func:`~._pairing.days_outside` scores
        every day zero, so March, May and July lines of that same amount all
        become legal top-ranked pairings -- against a
        :data:`~._pairing.DAY_WINDOW` measured at 14 precisely so *"a monthly
        commitment cannot reach its neighbour"*.  Found by two independent
        adversarial reviews 2026-08-22.

        **The bound is applied only when it TIGHTENS nothing away.**  A
        reconciled row whose ``expected_on`` falls after its ``settled_on``
        keeps the point: the panel would then be asserting the money moved
        before the app expected it, which bounds the span from ABOVE and says
        nothing about its floor, and inventing one would be the looser reading
        this property refuses everywhere else.  **That branch is UNREACHABLE
        through every door today** and is kept for the reason
        :func:`corrected_purchase_day` keeps its own: a total accessor states
        its impossible case rather than trusting the callers who make it so.
        A balance's day is held at or after the purchase's (:mod:`app.event_infrastructure`),
        so no purchase can
        reach it; a pay-period ``start_date`` edit in the ``pay_calendar`` arc
        is what would.

        Returns:
            ``(first, last)``, or ``None`` for a row the app can date no way at
            all -- which the proposer reads as NOT OFFERABLE rather than as
            unbounded (:func:`~._pairing.within_window`).  *A row stating only
            ``expected_on`` was read as a POINT until plan step
            ``bank_import:X-gz``*; both ends are derived from one fact now, so
            a half-stated window is unconstructible rather than tightened.
        """
        first = self.expected_on
        if self.bank_day is not None:
            taken = self.bank_day.civil
            if (
                self.kind is RowKind.PURCHASE
                and self.bank_day.basis is SettledDayBasisEnum.ASSERTED
                and first is not None
                and first <= taken
            ):
                return (first, taken)
            return (taken, taken)
        if first is None:
            return None
        if self.open_year is not None:
            return (
                date(self.open_year, 1, 1),
                max(self.expected_through, date(self.open_year, 12, 31)),
            )
        return (first, self.expected_through)

    @property
    def figure_is_correctable(self) -> bool:
        """Return whether this row may take a bank line's own figure.

        **The one statement of "could the accept door take a variance here",
        and it exists because two modules ask it** (plan step
        ``bank_import:X-f6d-1``): the accept door refuses the row
        (:func:`~._variance._reject_uncorrectable_row`) and the proposer
        offers no near miss on it.  Ruling **R-GD(a)** made the bank's figure
        the record, so a one-to-one match whose sides disagree is RECORDED
        rather than refused -- but a proposer blind to the one row shape
        still refused would offer a near miss whose Accept can never succeed.
        That is the shape this package has now named five times.

        **That shape is one side of a TRANSFER whose OTHER side a bank line on
        the other account is matched to** (:attr:`other_side_matched`), for a
        LEG and a leg's payment alike.  A transfer is one row, whose one
        figure both of its sides carry (the transfer paragraph of
        ``CLAUDE.md``'s Architecture), so the bank's figure is the TRANSFER's,
        and both sides move with it.  That is what a bank showing
        one side may do while nobody has read the other's statement
        (ruling#5258: the line *is* that transfer, at the bank's amount);
        once a statement has shown the other side, its figure is a bank's too
        and this one disagrees with it.  Until step#5047 every side of a
        transfer was refused here, and the owner was sent to change the
        transfer and come back.

        **A second term, a row whose figure is not its own to state, went at
        step#1034's task#5717** (finding#5716): no candidate has such a
        figure.  An envelope holding purchases is worth ``0`` to the offer
        and is never one, as a row or as the payment it kept (ruling
        **R-BAL81**), and the CC payback, the term's other member, went with
        the paybacks (ruling#5552).

        **The refusals that are not here must not be**: a group's difference is
        the owner's to ACCEPT rather than any row's fault (nothing says WHICH
        member it belongs to), a sign disagreement is a fact about the PAIR,
        and a figure too large to store is a fact about the SUM.  Each belongs
        to :func:`~._variance.reject_unrecordable`, which owns everything
        about the two sides disagreeing.

        **A PURCHASE gets no branch of its own**, and the omission is
        deliberate: it is no side of a transfer, so the one term already
        answers for it and a short-circuit on :attr:`kind` would be a second
        spelling that could disagree with the first.  One under a paid
        envelope is corrected like any other (rulings **R-GE**,
        **ruling#4901**), so nothing here narrows it either.

        Returns:
            Whether :func:`~._variance._reject_uncorrectable_row` would let a
            differing figure through for this row.
        """
        return not self.other_side_matched


@dataclass(frozen=True)
class Candidates:
    """The rows a statement could be showing, and the ones nothing could price.

    Facts that must travel together: a screen listing what it could match
    and saying nothing about what it could not read as a clean sweep, which is
    the "no silent caps" discipline applied to a money screen.

    Attributes:
        rows: The offerable candidates: the settled records (SETTLEMENT --
            rows' and legs' payments together, by recorded day), then the
            Projected rows (TRANSACTION), then the still-planned transfer
            legs (LEG), then the purchases
            (:func:`~._candidates.candidates_for`).
        unpriceable: The ``(kind, row_id)`` of every subject that could not
            be priced -- a row or a leg the amount model had no rule for,
            counted in the screen's "could not be priced" note (a leg whose
            transfer's twin pair was damaged was counted too from leaf
            ``balance:X-bi-6-4c-1``, ruling **R-BAL158**, until ruling
            **R-BAL235** at ``X-bi-6-4d-2`` priced a leg off its transfer
            alone).  Keyed by subject rather than by a bare id because two
            tables' ids now share it.  Empty on today's data -- every
            production row still owns its figure -- and live from the first
            per-kind cutover
            (plan step ``balance:X-au-d``).  They are NOT candidates: a
            matcher that offered a row it could not price would be guessing.
    """

    rows: "list[CandidateRow]"
    unpriceable: "tuple[tuple[RowKind, int], ...]"
