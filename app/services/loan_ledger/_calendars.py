"""A loan's CONTRACT and RECORD, loaded once per read pass for every reader in it.

The ONE builder of a loan's :class:`._charges.LoanCalendar` from its stored
rows (:func:`build_loan_calendar`), the ONE holder of those rows in a read
pass (:class:`LoanContract`), and the per-pass memo that hands every reader the
same instance (:class:`LoanCalendars`).  The ledger's walks build their
calendars from the owner's one load of every loan's rows
(:func:`._walk.walk_loan_ledgers`, plan task plan#2649), through the same
builder.

**Every reader of a pass takes the contract from here** (plan step
recurrence:R16-f, finding **REC-559**): the walk, whose charges are built from
its calendar (:func:`._walk.load_loan_record_as_of`); the cash price of a
derive-mode loan payment (:class:`app.services.cash_ledger.LoanPricing`); and,
through :meth:`app.services.balance_at.BalanceContext.loan_contract`, the loan's
resolved payment and rate, the loan page's rate history and escrow card, and
the savings page's loan tiles.  Until that step the resolver's bundle and the
loan page each loaded the rate history and the escrow lines again
(``loan_payment_service.load_loan_context``, deleted with it) and the savings
page the params and the escrow lines, so one loan page built its loan's rate
periods twice and read its rate history and its escrow lines three times each.

**The memo holds each loan's RECORD too since plan step recurrence:R16-f**
(ruling plan#3980, finding **REC-517**): every recorded fact, its assertions
and its settled payments, as one stream (:meth:`LoanCalendars
.recorded_stream_of`).  A derive-mode payment's LAST installment bills what
closes the loan on that record, so the pricer reads it, and the pass's walk
is the part of the same load the pass has seen
(:func:`._walk.load_loan_record_as_of`), so a pass loads a loan's facts once for
both.  The pass's facts walk was the only home of that load until then
(``BalanceContext.loan_walk``, the seam above the pricer), where the pricer
could not reach it.

**Pricing kept a second bundle of these terms until plan step
recurrence:R25** (ruling **R-R105**: "one bundle that pricing and charging
both read"; finding **REC-545**).  ``cash_ledger._loan_installment``'s
``_LoanCashBasis`` held the rate periods, the due day and the origination, and
``LoanPricing`` the escrow lines beside it -- the identical four facts this
module's calendar holds, each loaded by its own path.

**A memo on the PASS, not a cache**: a write path that changes a loan's terms
and then re-renders builds a fresh pass, so there is no invalidation question
-- the convention :class:`app.services.balance_at.BalanceContext` states for
every memo it holds.  A reader holding no pass builds a fresh
:class:`LoanCalendars` for its one use.
"""

from functools import cached_property

from app.models.escrow_line import EscrowLine
from app.models.loan_features import RateHistory
from app.models.loan_params import LoanParams
from app.services import loan_loaders
from app.services.amortization_engine import RateChangeRecord
from app.services.loan_loaders import LoanAnchorFact

from ._charges import LoanCalendar
from ._events import loan_event_stream
from ._periods import resolve_periods
from ._stream import LoanEventStream

#: The stream of a loan carrying no ``LoanParams`` (the N1 guard): no charge, no
#: payment, no reset.  One value, so the ledger's walks and a pass's walk cannot
#: disagree on what an unconfigured loan walks to.
NO_TERMS_STREAM = LoanEventStream(charges=(), payments=(), resets=())


def build_loan_calendar(
    params: LoanParams,
    rate_changes: list[RateChangeRecord] | None,
    escrow_lines: list[EscrowLine],
) -> LoanCalendar:
    """Return the loan's :class:`._charges.LoanCalendar`, built from its rows.

    The note's origination, due day, term and amount lent off *params*
    (the term and the amount since plan step recurrence:R16-f, so the terms
    name the contract's last installment), its rate periods
    (:func:`._periods.resolve_periods` over the loan's rate
    history) and its escrow lines with their full version history.  It reads
    the loan's TERMS and never its payment rows, so pricing a payment cannot
    read the payments it prices (``test_a_loans_price_reads_its_terms
    .TestALoansPriceDoesNotReadItsOwnPayments``).

    **Pure since plan task plan#2649**: it loaded the rate history and the
    escrow lines itself, one loan at a time, so a read of every loan an owner
    holds could not build their calendars from one load.  The caller hands
    the rows in -- :class:`LoanContract` from the one-loan doors, the
    ledger's walks from the owner's load
    (:func:`app.services.loan_loaders.load_loan_records`) -- and both build
    through this.

    Args:
        params: The loan's :class:`~app.models.loan_params.LoanParams`.
        rate_changes: Its rate-change feed
            (:func:`app.services.loan_loaders.rate_change_records`' answer).
        escrow_lines: Its escrow lines, every version loaded
            (:func:`app.services.loan_loaders.load_escrow_lines`' list).

    Returns:
        The loan's contract terms.
    """
    return LoanCalendar(
        origination_date=params.origination_date,
        payment_day=params.payment_day,
        term_months=params.term_months,
        original_principal=params.original_principal,
        periods=resolve_periods(params, rate_changes),
        escrow_lines=escrow_lines,
    )


class LoanContract:
    """One loan's CONTRACT as a read pass holds it: each of its rows loaded at most once.

    What the note, the lender and the owner's statements say about the loan:
    its params, its rate history, its escrow lines, its stated balances and
    the calendar of charges the first three build.  Never a payment: pricing a
    payment reads this, so it cannot read the payments it prices, and what a
    loan was PAID is its record (:meth:`LoanCalendars.recorded_stream_of`).
    No scenario scopes any of it, so an owner with no baseline scenario reads
    exactly what an owner with one does.

    **Each fact is loaded when it is first asked for** and kept for the pass,
    so a reader of the escrow lines alone issues their query alone.  A value
    is held whatever it is: ``None`` is a legitimate answer for an account
    carrying no ``LoanParams`` and is not asked for twice, and a load that
    raises is not kept.
    """

    def __init__(self, loan_account_id: int) -> None:
        """Name the loan; load nothing.

        Args:
            loan_account_id: The loan account whose contract this holds.
        """
        self._loan_account_id = loan_account_id

    @cached_property
    def params(self) -> LoanParams | None:
        """The loan's params, or ``None`` when it is not a configured loan."""
        return loan_loaders.load_loan_params(self._loan_account_id)

    @cached_property
    def rate_history(self) -> list[RateHistory]:
        """The loan's stored rate rows, newest first; its earliest is the origination's."""
        return loan_loaders.load_rate_history(self._loan_account_id)

    @cached_property
    def escrow_lines(self) -> list[EscrowLine]:
        """The loan's escrow lines by name, every version loaded, configured or not."""
        return loan_loaders.load_escrow_lines(self._loan_account_id)

    @cached_property
    def anchor_facts(self) -> list[LoanAnchorFact]:
        """The loan's opening and stated balances, oldest first.

        Empty for an account that is not a configured loan: the opening is
        synthesized from the params, so without them there is no chronology.
        """
        if self.params is None:
            return []
        return loan_loaders.load_loan_anchor_facts(self.params)

    @cached_property
    def calendar(self) -> LoanCalendar | None:
        """The loan's contract calendar, or ``None`` when it is not a configured loan.

        :func:`build_loan_calendar` over the rows beside it, and the pass's
        only build of the loan's rate periods.
        """
        if self.params is None:
            return None
        return build_loan_calendar(
            self.params,
            loan_loaders.rate_change_records(self.rate_history),
            self.escrow_lines,
        )


class LoanCalendars:
    """One read pass's loans: each one's contract and records, loaded at most once.

    A contract is keyed by the loan account's id; a record by the loan and
    the scenario its payments live in, since a loan's terms are not
    scenario-scoped and its payments are.
    """

    def __init__(self) -> None:
        """Load nothing; each loan is loaded on first use and kept."""
        self._contracts: dict[int, LoanContract] = {}
        self._records: "dict[tuple[int, int], LoanEventStream]" = {}

    def contract_of(self, loan_account_id: int) -> LoanContract:
        """Return the loan's contract, the same instance on every ask.

        Args:
            loan_account_id: The loan account.

        Returns:
            Its :class:`LoanContract`, which issues no query until one of its
            facts is read.  An account that is no configured loan has one too,
            whose :attr:`~LoanContract.params` and
            :attr:`~LoanContract.calendar` are ``None``.
        """
        if loan_account_id not in self._contracts:
            self._contracts[loan_account_id] = LoanContract(loan_account_id)
        return self._contracts[loan_account_id]

    def recorded_stream_of(
        self, loan_account_id: int, scenario_id: int,
    ) -> LoanEventStream:
        """Return every fact the loan has recorded under *scenario_id*, as one stream.

        The loan's opening (synthesized from its params, so a configured loan
        always has one), every later balance assertion, and every settled
        payment into it, whatever its date: the loan's RECORD
        (:func:`._events.loan_event_stream`, charged on the contract's calendar
        through its last fact).  A settled payment carries the figure its
        transfer stores as having moved, never a price, so a reader pricing a
        payment from this stream reads no price at all.  It reads no clock
        and bounds nothing: which facts a pass has SEEN is the pass's
        question (:func:`._walk.load_loan_record_as_of`), asked of this load.

        Args:
            loan_account_id: The loan account.
            scenario_id: The budget scenario its payments live in.

        Returns:
            The loan's recorded :class:`._stream.LoanEventStream` -- the empty
            one (:data:`NO_TERMS_STREAM`) when the account carries no
            ``LoanParams``, the N1 guard.
        """
        key = (loan_account_id, scenario_id)
        if key not in self._records:
            contract = self.contract_of(loan_account_id)
            self._records[key] = (
                NO_TERMS_STREAM if contract.calendar is None
                else loan_event_stream(
                    contract.anchor_facts,
                    # The stream needs no load past the producer's: it reads
                    # each leg's parent's due date and pay period and its
                    # RECORD, the covering movement the producer's one join
                    # attaches (plan step balance:X-bi-6-4b), and traverses
                    # no pricing relationship (plan step balance:X-bl-2a).
                    loan_loaders.settled_income_legs(
                        loan_account_id, scenario_id,
                    ),
                    contract.calendar,
                )
            )
        return self._records[key]
