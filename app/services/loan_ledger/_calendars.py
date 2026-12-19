"""A loan's CONTRACT terms and RECORD, loaded once per read pass for every reader in it.

The ONE builder of a loan's :class:`._charges.LoanCalendar` from its stored
rows (:func:`build_loan_calendar`), and the per-pass memo that loads them and
hands the SAME instance to the two readers a pass has (:class:`LoanCalendars`):
the walk, whose charges are built from it (:func:`._walk.load_loan_record_as_of`),
and the cash price of a derive-mode loan payment
(:class:`app.services.cash_ledger.LoanPricing`).  The ledger's walks build
theirs from the owner's one load of every loan's rows
(:func:`._walk.walk_loan_ledgers`, plan task plan#2649), through the same
builder.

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
module's calendar holds, each loaded by its own path, so a pass that walked a
derive-mode loan and priced its payments loaded the loan's terms once for each
(the walk's and the pricer's loads; the loan resolver's bundle loads them a
third time, below).  The bundle is deleted; both readers take this memo's
calendar.

**The memo holds the PARAMS too**, because the walk needs them beyond the
calendar (its opening assertion is synthesized from them,
:func:`app.services.loan_loaders.load_loan_anchor_facts`), and loading them
once per pass for both is what keeps the walk at the one params load it made
before.  The loan resolver's bundle and the payoff calculator still load the
params and resolve the terms on their own paths inside one pass; that is
finding **REC-559**, owned by plan step recurrence:R16-f.

**A memo on the PASS, not a cache**: a write path that changes a loan's terms
and then re-renders builds a fresh pass, so there is no invalidation question
-- the convention :class:`app.services.balance_at.BalanceContext` states for
every memo it holds.  A reader holding no pass builds a fresh
:class:`LoanCalendars` for its one use.
"""

from app.models.escrow_line import EscrowLine
from app.models.loan_params import LoanParams
from app.services import loan_loaders
from app.services.amortization_engine import RateChangeRecord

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
    the rows in -- :class:`LoanCalendars` from the one-loan doors, the
    ledger's walks from the owner's load
    (:func:`app.services.loan_loaders.load_loan_records`) -- and both build
    through this.

    Args:
        params: The loan's :class:`~app.models.loan_params.LoanParams`.
        rate_changes: Its rate-change feed
            (:func:`app.services.loan_loaders.load_rate_changes`' answer).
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


class LoanCalendars:
    """One read pass's loan params, calendars and records, each loaded at most once.

    The params and calendars are keyed by the loan account's id; a record by
    the loan and the scenario its payments live in, since a loan's terms are
    not scenario-scoped and its payments are.  Membership, never
    truthiness, decides whether a loan is loaded: ``None`` is a legitimate
    memoized answer for an account carrying no ``LoanParams``, and a
    truthiness check would reload it on every ask.
    """

    def __init__(self) -> None:
        """Load nothing; each loan is loaded on first use and kept."""
        self._params: "dict[int, LoanParams | None]" = {}
        self._calendars: "dict[int, LoanCalendar | None]" = {}
        self._records: "dict[tuple[int, int], LoanEventStream]" = {}

    def loan_params_of(self, loan_account_id: int) -> "LoanParams | None":
        """Return the loan's params, or ``None`` when it is not a configured loan.

        Args:
            loan_account_id: The loan account.

        Returns:
            Its :class:`~app.models.loan_params.LoanParams`, or ``None``.
        """
        if loan_account_id not in self._params:
            self._params[loan_account_id] = loan_loaders.load_loan_params(
                loan_account_id,
            )
        return self._params[loan_account_id]

    def loan_calendar_of(self, loan_account_id: int) -> "LoanCalendar | None":
        """Return the loan's calendar, or ``None`` when it is not a configured loan.

        Built over :meth:`loan_params_of`, so a pass loads the params row
        once for both.

        Args:
            loan_account_id: The loan account.

        Returns:
            Its :class:`._charges.LoanCalendar` (:func:`build_loan_calendar`),
            or ``None`` when the account carries no ``LoanParams``.
        """
        if loan_account_id not in self._calendars:
            params = self.loan_params_of(loan_account_id)
            self._calendars[loan_account_id] = (
                None if params is None else build_loan_calendar(
                    params,
                    loan_loaders.load_rate_changes(loan_account_id),
                    loan_loaders.load_escrow_lines(loan_account_id),
                )
            )
        return self._calendars[loan_account_id]

    def recorded_stream_of(
        self, loan_account_id: int, scenario_id: int,
    ) -> LoanEventStream:
        """Return every fact the loan has recorded under *scenario_id*, as one stream.

        The loan's opening (synthesized from its params, so a configured loan
        always has one), every later balance assertion, and every settled
        payment into it, whatever its date: the loan's RECORD
        (:func:`._events.loan_event_stream`, charged on :meth:`loan_calendar_of`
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
            params = self.loan_params_of(loan_account_id)
            self._records[key] = (
                NO_TERMS_STREAM if params is None else loan_event_stream(
                    loan_loaders.load_loan_anchor_facts(params),
                    # The stream needs no load past the producer's: it reads
                    # each leg's parent's due date and pay period and its
                    # RECORD, the covering movement the producer's one join
                    # attaches (plan step balance:X-bi-6-4b), and traverses
                    # no pricing relationship (plan step balance:X-bl-2a).
                    loan_loaders.settled_income_legs(
                        loan_account_id, scenario_id,
                    ),
                    self.loan_calendar_of(loan_account_id),
                )
            )
        return self._records[key]
