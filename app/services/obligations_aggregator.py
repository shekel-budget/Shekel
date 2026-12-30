"""
Shekel Budget App -- Obligations Aggregator Service (E-24, HIGH-05)

Single canonical producer for "monthly equivalent of recurring template"
and "sum of monthly equivalents across a set of recurring templates."

Before this module, four near-identical loops aggregated monthly
equivalents (three in ``app/routes/obligations.py:summary``, one in
``savings_goal_service.compute_committed_monthly``). Only the three
``/obligations`` loops skipped a template whose recurrence ``end_date``
was in the past. ``compute_committed_monthly`` did not, so an expired
recurring expense or transfer kept inflating the emergency-fund
baseline and every per-goal contribution floor on ``/savings`` forever
while ``/obligations`` correctly excluded it -- the same obligation
showing as two different numbers on two pages (HIGH-05 / D6-05).

The shared filter applied here, in one place, by every consumer:

  1. Skip if the template has no recurrence rule (one-off charge or
     orphaned reference -- no defined cadence to monthly-equivalent).
  2. Skip if anything that stops the definition has already stopped it
     (``recurrence.has_ended``) -- an expired recurring template is no
     longer a future obligation, but for one with a bill still due on a day
     of its own (:mod:`app.services.own_day_bills`), which commits its money
     until that day. This is the filter the audit found
     missing from ``compute_committed_monthly``.  **It reads the COMPOSED
     closing since plan step R7d-e**: the bound the owner authored AND the
     stop the destination derives, through the one door
     (``recurring_definition.read_definition``).  Until then it read the
     rule's own two columns, and for a loan payment those hold the
     chokepoints' CACHE of the payoff (ruling **R-R56**) -- so a retired
     loan's payment stayed in both totals until some chokepoint happened to
     rewrite the column, and left on the day it did rather than on the day
     the loan was finished -- and where the cache was EARLIER than the
     payoff (ledger row **D35**'s shape) a LIVE payment left them early.
     **MOVES MONEY** on both surfaces in both directions; nothing moves only
     where the cached column agrees with the derived stop on whether the
     payment has ended on the day asked, which is what both live loans do
     on the dev database today.
  3. Skip if what one occurrence commits is ``0`` -- nothing to contribute.
     That is the definition's price on the read pass's day, by the rule that
     prices its rows (:func:`~app.services.definition_price.todays_price`, ruling#2693, plan step
     **X-bp**): a salary profile's definition, its priced paycheck's net
     (ruling **R-SAL71**, plan step salary:X-av-2); a loan payment, amount
     rule 4 in either mode, its standing extra included; any other
     definition, rule 3, its price series as of that day.  (What a salary
     definition adds a month is a year of its paychecks, not that one:
     :func:`~app.services.job_pay.years_pay`, step#3129.)  Until X-bp every
     definition but a salary one read the stored ``default_amount`` here,
     which is the NEWEST stated price -- so a rise scheduled for December
     counted in both totals from the day it was entered, and a payment that
     tracks its loan counted whatever the contract was when it last pressed
     Track.  **There is no ``None`` arm any more**: a definition states a
     price or the rule refuses it, exactly as its rows would be refused.
     **A card's worked-out payment is skipped here too, whatever it asks**
     (task#3700): each of its rows is what the card owes then, so no
     one figure repeats to convert, and one $800 purchase read as $800 x 26 /
     12 = $1,733.33 a month.  What it carries is the card's bills, each counted
     as itself.

**There is no fourth rule, and its removal is plan step R7a-2b's.**  The filter
used to end "skip if the conversion returns ``None`` -- a pattern this
application does not model has no cadence to normalize", which made this the
only surface in the app that answered a broken rule with silence: ``resolve``
RAISES for the same state, so the Recurring surface already 500'd on such a
rule through ``read_rule`` while THIS filter quietly left the same obligation
out of the emergency-fund baseline -- one row, counted on one page and not the
other.  ``recurrence.cadence_of`` raises now (ruled 2026-08-11), so the skip
has no subject.

**How often the owner is paid is an INPUT, not a constant** (plan step
R7a-2a).  The paycheck-space patterns' monthly equivalent used to be computed
against ``app.utils.money.PAY_PERIODS_PER_YEAR``, a hardcoded ``Decimal("26")``
-- so this "single canonical producer" produced a figure that was simply wrong
for an owner not paid biweekly.  Both entry points now take the owner's
schedule, resolved ONCE per request by the caller and threaded, never looked up
per row.  The month denominator (``MONTHS_PER_YEAR``) stays a constant, because
12 is a property of the calendar rather than of an owner -- and since plan step
salary:R15-a the division itself lives on
:meth:`~app.services.recurrence.Cadence.monthly_equivalent`, where a rule's
per-month ceiling gives it a second arm this module must not restate.

**They take the whole :class:`~app.services.pay_calendar.PayCalendar` rather
than its cadence, since plan step R7b-3**, and the extra is what step 2 of the
filter needs: a recurrence may now stop after a COUNT of occurrences, and when
that count is spent depends on when the owner's paychecks fall.  Reading only
the cadence, this module could answer "has it expired" for a DATE bound and had
no answer at all for a count -- so a spent count would have gone on inflating
``/obligations`` and the ``/savings`` emergency-fund baseline forever, which is
the HIGH-05 defect this module exists to have fixed, reappearing on the other
bound.  Two savings call sites trade ``cadence_for``'s one query for
``calendar_for``'s two to pay for it.

**And the conversion itself is ONE expression, on the recurrence value**
(plan step R7a-2b, moved at plan step salary:R15-a).  It lived in
``savings_goal_service.amount_to_monthly`` as a seven-branch switch over
``pattern_id`` -- in a savings module, though no savings code called it and its
inputs are a recurrence and a pay cadence -- so the branches were seven
spellings of one formula, each of which had to be written again for every
cadence plan step R8 adds.  R7a-2b collapsed them to the one division spelled
here; R15-a gave that division a second arm (a rule whose per-month ceiling
binds costs ``amount x ceiling``, exactly) and moved both onto
``recurrence.Cadence.monthly_equivalent``, so how often a cadence FIRES and
what that costs a month are the recurrence package's to answer and this
module reads the figure.

**Both entry points take the READ PASS** (plan step R7d-e), the
:class:`~app.services.balance_at.BalanceContext` the route built, because
step 2 of the filter is a question about a definition's DESTINATION as well as
its rule and only the pass can fold a loan's balance.  A pass carries the
owner's schedule and the ``as_of`` the pass is read at, so the two cannot be
handed in disagreeing -- which is the same reason every producer beside this
one takes it.  Only a route builds one (developer ruling 2026-08-16); this
module TAKES it.

**The pricing entries take a SET since task#4236** (ruling#4162):
:func:`~app.services.definition_price.todays_price`,
:func:`template_monthly_or_none`, :func:`committed_monthly`
and :func:`committed_monthly_by_key` each ask the amount model's definition
doors ONCE for every definition they are handed, so the doors load what they
price for the whole set in a handful of statements, 1 definition or 1,000.
Until then each asked the doors for one definition at a time, and a page that
totalled a floor per savings goal priced every goal's definitions in a loop.
A caller holding one definition hands a set of one.

Every function here is a read: ORM template instances and the pass in,
Decimal results out.  No Flask imports.  **A template handed in must be an ORM
instance** (ruling#4162), saved or not: the amount model's definition
doors load what they price by reading SQLAlchemy's own state off it, and the
set entries key their answers by it.  The ``types.SimpleNamespace`` stand-ins
the tests built until step#4093 and task#4236 are real unsaved templates now.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import Callable, Iterable, Mapping, NamedTuple, TypeVar

from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    is_card_payment_definition,
    load_definition_inputs,
)
from app.services.definition_price import RecurringTemplate, TodaysPrice, todays_price
from app.services.job_pay import years_pay
from app.services.own_day_bills import (
    due_on_their_own_day,
    without_the_ones_done,
)
from app.services.recurrence import RuleReading, cadence_of, has_ended
from app.services.recurring_definition import read_definition
from app.utils.money import round_money

# What :func:`committed_monthly_by_key` groups a set by: any hashable value
# the caller chooses (the savings page's goal floors use the account id).
_GroupKey = TypeVar("_GroupKey")


def template_rule(template: RecurringTemplate):
    """Return *template*'s recurrence rule, or ``None`` when it does not repeat.

    The one accessor for "does this definition repeat", beside the
    ``RecurringTemplate`` type both readers take.  "Does not repeat" is the
    ABSENCE of a ``budget.recurrence_rules`` row naming the definition, on
    both ORM kinds since plan step R2e-3 (which read as
    ``recurrence_rule_id IS NULL`` until plan step R-F6 moved the owning FK
    onto the rule).  It read the attribute through ``getattr`` with a
    default until task#4236, for the ``types.SimpleNamespace`` stand-ins the
    tests built; the last of them is a real unsaved template now, since the
    set entries key their answers by the template (the module docstring).

    Lives here rather than in ``recurring_view`` because this module owns the
    shared filter's step 1 and was already performing the same read inline --
    two spellings of one question in modules that import each other.

    Args:
        template: A ``TransactionTemplate`` or ``TransferTemplate``.

    Returns:
        The ``RecurrenceRule``, or ``None``.
    """
    return template.recurrence_rule


def _repeats_one_figure(template: RecurringTemplate) -> bool:
    """Return whether one figure of *template*'s repeats, so it has a monthly one.

    Filter step 3's second half (task#3700): every definition but a
    card's worked-out payment, whose rows are each what the card owes then.  Its
    figure is its next row's
    (:func:`~app.services.definition_price.todays_price`) and says nothing of the row
    after: one $800 purchase on the card read $800 x 26 / 12 = $1,733.33 a month.
    A fixed amount sent to the card states its own figure and repeats it.

    Args:
        template: A definition of either kind, or a duck-typed one (the module
            docstring's contract).

    Returns:
        ``False`` for a card's worked-out payment, ``True`` otherwise.
    """
    return not is_card_payment_definition(template)


def monthly_or_none(
    template: RecurringTemplate,
    reading: RuleReading,
    price: TodaysPrice,
    own_day: date | None,
    ctx: BalanceContext,
) -> Decimal | None:
    """Return the monthly equivalent of a definition already READ and PRICED, or ``None``.

    The layer under :func:`template_monthly_or_none` for a caller that has
    already read the definition through the composed door and holds the
    reading: the Recurring surface reads every definition once for its stop
    line and its next date, and its monthly column is a third question about
    that same reading rather than a second resolution of the rule
    (``CLAUDE.md`` rule 14, ONE WALK -- and the second resolution this deletes
    is the one ``test_a_loan_payment_is_resolved_exactly_once_per_build`` had
    to scope itself around).  **It takes the PRICE for the same reason since
    plan step X-bp**: that surface shows the price in the row's Amount column
    too, and the price is now a derivation
    (:func:`~app.services.definition_price.todays_price`) rather than
    a column read, so the caller prices once and hands it here.

    Applies filter steps 2 and 3 (expired; a zero price or a card's worked-out
    payment, :func:`_repeats_one_figure`).  Step 1 -- no rule,
    which is how a definition says it does not repeat -- is the caller's: a
    definition with no rule has no *reading* to hand in.  The returned
    Decimal is NOT quantized -- callers that aggregate first then round
    (``committed_monthly``) need full precision; callers that display a
    per-row value round at the display boundary with ``round_money``.

    **The conversion is one expression**, and the same one for every cadence:
    an amount times how often it happens in a year, over twelve.  Plan step
    R7a-2b replaced a seven-branch switch with it, so ``(2, MONTH)`` and
    ``(1, WEEK)`` -- cadences the closed set could not name, authorable since
    plan steps R7c-c and R8-b -- total correctly rather than falling to a
    ``None`` the caller drops.

    Args:
        template: A ``TransactionTemplate`` or ``TransferTemplate`` ORM
            instance (or any object exposing ``recurrence_rule``) that
            repeats.  The recurrence rule is read via attribute access;
            loading is the caller's responsibility
            (``joinedload(.recurrence_rule)`` in the production routes).
        reading: *template* read through
            :func:`app.services.recurring_definition.read_definition` against
            *ctx* -- what its rule means, narrowed by what its destination
            allows, and every occurrence that names.  The expired filter reads
            the composed closing off it and judges it against the walk it
            already holds.
        price: *template* priced on *ctx*'s day
            (:func:`~app.services.definition_price.todays_price`).
        own_day: The day of *template*'s unpaid bill still due on its own, or ``None``
            (:func:`~app.services.own_day_bills.due_on_their_own_day`).  With
            one it has not ended, whatever its schedule says.
        ctx: The read pass.  Its ``as_of`` is the day the expired filter asks
            about; its ``calendar()`` supplies the cadence the conversion
            needs -- except for a salary profile's definition, a share of its
            job's year (:func:`~app.services.job_pay.years_pay`).  The horizon the filter needs
            rides on *reading* itself since plan step R7d-f-2 (plan ledger
            row **N-514**), so the schedule a definition was walked against
            and the one its stop is judged against are one value rather than
            two arguments that agree.

    Returns:
        The full-precision Decimal monthly equivalent, or ``None`` if the
        template is filtered out by either rule.  ``None`` means "do not
        include this template in any monthly-equivalent total."

    Raises:
        RecurrenceResolutionError: The rule names a cadence this application
            does not model, so it has no derivable cadence.  A REFUSAL rather
            than a skip since plan step R7a-2b: a rule the app cannot read is a
            broken invariant, and dropping it silently understated every total
            this module feeds while the Recurring surface 500'd on the same
            row.
    """
    if price.commits_nothing or not _repeats_one_figure(template):
        return None

    rule = template_rule(template)
    if own_day is None and has_ended(rule, reading, on=ctx.as_of):
        return None

    # ONE producer, on the value (plan step salary:R15-a): a monthly
    # equivalent is an amount times how often it happens in a year, over
    # twelve, divided ONCE by an exact integer -- or, for a rule whose
    # per-month ceiling binds, the amount times the ceiling exactly.  The
    # division was spelled inline here until that step gave it a second arm;
    # ``Cadence.monthly_equivalent`` carries both and the 31,072-cent
    # measurement of why neither may round twice.  A bill converts at the
    # owner's latest rhythm, the forward-looking count it is paid at.
    cadence = cadence_of(rule)
    pay = years_pay(template, ctx)
    if pay is None:
        return cadence.monthly_equivalent(price.amount, ctx.calendar().cadence)
    # A salary definition repeats its AVERAGE paycheck, the year over the
    # paychecks in it (step#3129).  The year goes in whole and is divided
    # after, so every-paycheck pay is exactly a twelfth of it.
    return (
        cadence.monthly_equivalent(pay.annual_net, pay.cadence)
        / pay.cadence.periods_per_year
    )


def template_monthly_or_none(
    templates: Iterable[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, Decimal | None]:
    """Return the monthly equivalent of each of *templates*, or ``None`` for one.

    :func:`monthly_or_none` for a caller that holds the templates and the
    pass but has neither read nor priced the definitions: this prices them
    (:func:`~app.services.definition_price.todays_price`, ONCE for the set,
    task#4236), reads each one that
    commits something through the composed door
    (:func:`app.services.recurring_definition.read_definition`) and hands
    both down.  The ``/savings`` emergency-fund floor and the per-goal
    contribution floors take this entry through :func:`committed_monthly`
    and :func:`committed_monthly_by_key`; the Recurring surface, which has
    already read and priced every definition once, takes the one below it.
    It took one template until task#4236, so a total priced its definitions
    one at a time.

    The skips that need no walk are asked FIRST, so a definition that cannot
    contribute costs no door read: no rule (filter step 1), which also leaves
    it out of the pricing, a card's worked-out payment (step 3, asked before
    its price so its card's balance is not folded for a figure nothing adds),
    then a zero price (step 3).  **The zero skip comes after the PRICE since
    plan step X-bp**, where it read the stored column before anything else:
    the price is a derivation on the pass's day now, so it is read here once
    and the same value is handed down.

    Args:
        templates: ``TransactionTemplate`` or ``TransferTemplate`` ORM
            instances, saved or not: the composed door reads each through its
            duck-typed contract (:data:`~app.services.recurrence.
            RecurrenceOwner`), and the amount model's definition doors,
            which price them, read SQLAlchemy's state off them.  **Every one
            must belong to ``ctx.user_id``**: the caller owns the ownership
            check, as every seam entry this reaches states.
        ctx: The read pass.  See :func:`monthly_or_none`.

    Returns:
        ``{template: monthly}`` covering every one of *templates*, in the
        order they came in, each value as :func:`monthly_or_none` answers.

    Raises:
        AmountUnresolvable: See :func:`todays_price`.
        RecurrenceResolutionError: See :func:`monthly_or_none`; also raised by
            the door for a rule paired with another owner's pass.
        RecurrenceGenerationError: The resolved value names something the
            occurrence engine cannot walk -- a business-day shift, until plan
            step R8-d gives it a walk.
        BaselineMissingError: The definition pays into a configured loan and
            *ctx* has no baseline scenario (ruling **R-R30**), from the seam's
            own ``require_scenario``: the loan's stop is a fold over its plan,
            and a producer that needs a scenario REFUSES rather than answering
            a bound nothing derived.  A definition with no loan behind it
            still resolves for such an owner.
    """
    return {
        template: None if priced is None else priced.monthly
        for template, priced in _priced_monthly(templates, ctx).items()
    }


class _PricedMonthly(NamedTuple):
    """One definition's price on the pass's day, and what that comes to in a month.

    Attributes:
        price: What one of it commits; never ``$0.00``, which commits nothing.
        monthly: The monthly equivalent, at full precision.
    """

    price: Decimal
    monthly: Decimal


def _priced_monthly(
    templates: Iterable[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, _PricedMonthly | None]:
    """Return each of *templates* priced and by the month, or ``None`` for one filtered out.

    The one pricing behind :func:`template_monthly_or_none`, which says what it
    takes and raises, and :func:`committed_monthly_shares`, which needs both
    figures.
    """
    monthly: dict[RecurringTemplate, _PricedMonthly | None] = dict.fromkeys(templates)
    ruled = [
        template for template in monthly if template_rule(template) is not None
    ]
    # Whether a definition is a card's worked-out payment reads its settings
    # rows, so the ruled transfer definitions take their pricing load first
    # (``cash_ledger.load_definition_inputs``), in one batched statement per
    # input; the pricing below finds it made.
    load_definition_inputs(
        template for template in ruled
        if isinstance(template, TransferTemplate)
    )
    repeating = [
        template for template in ruled if _repeats_one_figure(template)
    ]
    prices = {
        template: price for template, price in todays_price(repeating, ctx).items()
        if not price.commits_nothing
    }
    readings = without_the_ones_done(
        {template: read_definition(template, ctx) for template in prices}, ctx,
    )
    own_days = due_on_their_own_day(readings, ctx)
    for template, price in prices.items():
        by_the_month = monthly_or_none(
            template, readings[template], price, own_days.get(template), ctx,
        )
        if by_the_month is not None:
            monthly[template] = _PricedMonthly(price.amount, by_the_month)
    return monthly


def committed_monthly(
    templates: Iterable[RecurringTemplate], ctx: BalanceContext,
) -> Decimal:
    """Sum monthly equivalents across a set of recurring templates.

    Routes the set through :func:`template_monthly_or_none`, which prices it
    once and applies the shared filter (no rule, expired, zero price on the
    pass's day).
    Templates answered ``None`` contribute zero to the total; only non-None
    Decimals are summed.  The final result is rounded once at the boundary with
    ``round_money`` (ROUND_HALF_UP via ``app.utils.money``) -- intermediate
    sums stay at full Decimal precision so penny-level drift cannot accumulate.

    **It sums over *templates* as handed, so a definition handed twice counts
    twice**, as each group of :func:`committed_monthly_by_key` counts it and as
    the Recurring surface's subtotal counts a row: the set is priced once, and
    the total reads each occurrence's figure off it.  From task#4236
    until task#4592 it summed the priced map's values, and that map
    holds one entry per definition, so a repeat counted once here and twice
    everywhere else.

    This is the single canonical aggregator behind the ``/savings``
    emergency-fund baseline; the per-goal contribution floors take its
    grouped form, :func:`committed_monthly_by_key`, which sums the same way;
    and the Recurring surface's totals sum the same filter per row (the
    retired ``/obligations`` page's kernel, ``recurring_view._build_section``,
    which holds each row's figure for its share).  Per E-24 / HIGH-05, every
    consumer must call one of the two or that per-row filter rather than
    inline its own.  **Each counts a bill on a card and not a payment into a
    card** (ruling#3527; task#3530 and task#3700): the
    Recurring surface lists a payment into a card and leaves it out of its
    totals, and the emergency-fund floor hands this the bills on each card
    checking pays and none of checking's payments into a card.  This sums
    what it is handed: a fixed amount sent to a card counts here if a caller
    passes it, and a card's worked-out payment never does (filter step 3).

    Args:
        templates: Iterable of ORM template instances (``TransactionTemplate``
            or ``TransferTemplate``).  Callers are
            responsible for scoping the query (user_id, is_active, account_id,
            etc.); this function applies only the cross-cutting recurrence
            filter, not the data-ownership filter.  **Every one must belong to
            ``ctx.user_id``.**
        ctx: The read pass, one value for the whole set: these templates belong
            to one owner, so summing figures resolved against two schedules or
            judged on two days would be adding different units.

    Returns:
        The total monthly-equivalent Decimal, rounded to cents with
        ``ROUND_HALF_UP``.  Returns ``Decimal("0.00")`` if every input template
        is filtered out or the iterable is empty.

    Raises:
        RecurrenceResolutionError: A template's rule names a cadence this
            application does not model, so the total cannot be completed.  The
            whole sum is refused rather than shrunk by one row -- see
            :func:`monthly_or_none`, and note that each figure this total
            stands for (the emergency-fund floor its caller publishes, the
            per-goal contribution floors its grouped form publishes and the
            Recurring surface's subtotals, which sum the same filter over every
            row but a payment into a card) is one a missing row would silently
            understate.
        AmountUnresolvable: A template's rule has no price for the pass's
            day (:func:`~app.services.definition_price.todays_price`) --
            refused whole for the same reason.
        RecurrenceGenerationError: See :func:`template_monthly_or_none`.
        BaselineMissingError: See :func:`template_monthly_or_none`.
    """
    templates = list(templates)
    monthly = template_monthly_or_none(templates, ctx)
    return _committed_total(monthly[template] for template in templates)


def committed_monthly_by_key(
    groups: Mapping[_GroupKey, Iterable[RecurringTemplate]],
    ctx: BalanceContext,
) -> dict[_GroupKey, Decimal]:
    """Return :func:`committed_monthly` of each group in *groups*, priced as one set.

    **The grouped form** (task#4236, ruling#4162), for a page that
    publishes one total per group: the ``/savings`` goal cards each show the
    committed monthly contribution into the goal's account.  Every group's
    definitions are priced and filtered in ONE ask of
    :func:`template_monthly_or_none`, so the amount model's doors load the
    whole page's set once; the cards asked :func:`committed_monthly` once per
    goal until then, and each ask loaded its own definitions.  A definition
    in two groups is priced once and counted in both.  Each group's total is
    rounded once, exactly as :func:`committed_monthly` rounds its one.

    Args:
        groups: Each group's key, chosen by the caller (any hashable value),
            mapped to that group's ORM templates, which may be empty.  **Every
            one must belong to ``ctx.user_id``.**
        ctx: The read pass, one value for every group: see
            :func:`committed_monthly`.

    Returns:
        ``{key: total}`` for every key of *groups*, each total as
        :func:`committed_monthly` answers it for that group alone
        (``Decimal("0.00")`` for an empty one).

    Raises:
        RecurrenceResolutionError: See :func:`committed_monthly`; one refusal
            refuses every group, as one page publishes them all.
        AmountUnresolvable: See :func:`committed_monthly`.
        RecurrenceGenerationError: See :func:`template_monthly_or_none`.
        BaselineMissingError: See :func:`template_monthly_or_none`.
    """
    members = {key: list(group) for key, group in groups.items()}
    monthly = template_monthly_or_none(chain.from_iterable(members.values()), ctx)
    return {
        key: _committed_total(monthly[template] for template in group)
        for key, group in members.items()
    }


def committed_monthly_shares(
    templates: Iterable[RecurringTemplate],
    ctx: BalanceContext,
    share_out: Callable[[RecurringTemplate, Decimal], Mapping[_GroupKey, Decimal]],
) -> dict[_GroupKey, Decimal]:
    """Return what each key gets a month of *templates*, one of each shared out by *share_out*.

    For a figure that is part of a definition's (step#7072): two savings goals on one
    account each get their share of one transfer into it.  What one of the
    definition commits is shared out, and each share is converted to a month as
    the whole is, so $50.00 of a $250.00 transfer every two weeks is $108.33 of its
    $541.67.

    Args:
        templates: As :func:`committed_monthly`'s, each counted once.
        ctx: The read pass.
        share_out: Returns each key's share of what one of a definition commits, given
            the definition and that amount.  A key given the whole amount gets the
            definition's whole month.

    Returns:
        ``{key: total}`` for every key *share_out* names for a definition that commits
        something, each rounded once.

    Raises:
        RecurrenceResolutionError: See :func:`committed_monthly`.
        AmountUnresolvable: See :func:`committed_monthly`.
        RecurrenceGenerationError: See :func:`template_monthly_or_none`.
        BaselineMissingError: See :func:`template_monthly_or_none`.
    """
    by_key: dict[_GroupKey, list[Decimal]] = defaultdict(list)
    for template, priced in _priced_monthly(templates, ctx).items():
        if priced is not None:
            for key, share in share_out(template, priced.price).items():
                # The ratio first: a whole share is exactly 1, and its month the whole's.
                by_key[key].append(priced.monthly * (share / priced.price))
    return {key: _committed_total(shares) for key, shares in by_key.items()}


def _committed_total(monthlies: Iterable[Decimal | None]) -> Decimal:
    """Sum the figures that commit something, rounding once at the boundary.

    The one summing rule every total shares (:func:`committed_monthly`,
    :func:`committed_monthly_by_key` and :func:`committed_monthly_shares`): a
    ``None`` (filtered out) contributes nothing, the rest are summed at full
    precision, and the sum is rounded once with ``round_money`` (ROUND_HALF_UP),
    so penny-level drift cannot accumulate.

    Args:
        monthlies: Full-precision monthly equivalents, ``None`` for a
            definition the filter left out.

    Returns:
        The total, rounded to cents; ``Decimal("0.00")`` for none.
    """
    total = Decimal("0")
    for monthly in monthlies:
        if monthly is not None:
            total += monthly
    return round_money(total)
