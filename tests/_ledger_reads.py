"""
Shekel Budget App -- the suite's reads of the worked-out ledger.

Every figure a test asserts about the ledger is read here, off
:func:`app.services.ledger_lines.worked_out_lines` (step#2913): a net,
a balance, a total, "this account holds no line".  It is the one ledger there
is: the stored journal went with its tables (task#4783).

**A chart account is a** :class:`~app.services.ledger_lines.ChartKey`, built by
its constructor (``linked_key``, ``category_key``, ``account_counter_key``,
``loan_key``, ``transit_key``, ``owner_bucket_key``), never a stored row's id.
A bucket's key names no owner, so a read is always of one owner's ledger: the
scenario's, or the movement's.

**Nets are read, never entries.**  The read holds no reversal and no ``$0.00``
line, so a settle and its revert read as nothing.

**A line is picked by what it says: its chart account, the paycheck its money
counts in, its day and its amount** (ruling#4779).  It does not say which
rule or which record booked it, so a case holding two sources one of those four
cannot tell apart picks by another of them.  Two splits cover most cases: an
opening and a true-up name no paycheck (:func:`unbudgeted_lines`), and a
movement's and a loan payment split's name the one their money counts in
(:func:`budgeted_lines`): the paycheck of the day it was paid, but for pay (step#6537).

Underscore-prefixed module name keeps pytest from collecting it.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.enums import LedgerAccountKindEnum
from app.extensions import db
from app.models.account import Account
from app.models.loan_params import LoanParams
from app.models.scenario import Scenario
from app.models.transfer import Transfer
from app.models.user import User
from app.services.balance_at import BalanceContext, assertion_corrections
from app.services.balance_at._fold import fold_loan_balances
from app.services.cash_ledger import account_opening_fact, walk_cash_ledger
from app.services.ledger_lines import chart_record_type, linked_key, worked_out_lines
from app.services.ledger_lines._account_walk import account_corrections
from app.services.pay_calendar import calendar_for
from app.utils.dates import display_today
from app.utils.money import round_money
from tests._events import events_of, side_on

_ZERO = Decimal("0.00")


def scenario_pass(db_session, scenario_id):
    """Return a read pass over *scenario_id*, its owner's, on the app's day.

    What :func:`~app.services.ledger_lines.worked_out_lines` takes
    (task#4583).  A route's pass is its owner's baseline
    (:meth:`~app.services.balance_at.BalanceContext.build`); a test reading
    another scenario pins that one.  The ledger's lines do not depend on the
    pass's day (ruling#4580), so ``display_today()`` is any day.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario; its owner is the pass's.

    Returns:
        The :class:`~app.services.balance_at.BalanceContext`.
    """
    scenario = db_session.get(Scenario, scenario_id)
    return BalanceContext(
        user_id=scenario.user_id, scenario=scenario, as_of=display_today(),
    )


def route_pass(owner_id, as_of=None):
    """Return the read pass a route builds for *owner_id*, on *as_of*.

    The pass the ledger's readers take (task#4583): both statements, its
    owner's baseline and the day each stops at (ruling#4580); the re-type
    refusal's question, its owner's baseline.  The app's day unless a case pins
    its reader to another.

    Args:
        owner_id: The owner.
        as_of: The reader's day; ``display_today()`` when omitted.

    Returns:
        The :class:`~app.services.balance_at.BalanceContext`.
    """
    return BalanceContext.build(
        owner_id, as_of=as_of if as_of is not None else display_today(),
    )


def records_corrections(account_id, scenario_id):
    """Return an account's corrections framed off the replay over its records.

    What the worked-out read books for an account that counts no plan item from
    its date, every account but a card (task#4583): its walk's replay
    with no items laid on it
    (:func:`app.services.balance_at.assertion_corrections`), framed behind its
    opening (:func:`app.services.ledger_lines._account_walk.account_corrections`).

    Args:
        account_id: The account, not a card or a loan.
        scenario_id: The scenario its records are walked in.

    Returns:
        The :class:`~app.services.ledger_lines.AccountAnchorCorrection` list.
    """
    walk = walk_cash_ledger(db.session.get(Account, account_id), scenario_id)
    return account_corrections(walk, assertion_corrections(walk, None))


def keep_only(monkeypatch, keeps):
    """Make every read of this module answer only the lines *keeps* accepts.

    A wrong read, for a test proving that an assertion built on these reads
    fails when the ledger's own read loses lines.

    Args:
        monkeypatch: The test's, which puts the true read back.
        keeps: Called with each :class:`~app.services.ledger_lines.LedgerLine`;
            true for one to keep.
    """
    true_read = worked_out_lines

    def wrong_read(ctx):
        """The true read's lines, less those *keeps* refuses."""
        return [line for line in true_read(ctx) if keeps(line)]

    monkeypatch.setattr(f"{__name__}.worked_out_lines", wrong_read)


def scenario_lines(db_session, scenario_id):
    """Return every worked-out line of *scenario_id*'s owner in that scenario.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario; its owner is the ledger's.

    Returns:
        The :class:`~app.services.ledger_lines.LedgerLine` list.
    """
    return worked_out_lines(scenario_pass(db_session, scenario_id))


def owner_worked_out_lines(db_session, owner_id):
    """Return every worked-out line of *owner_id*'s, in every scenario.

    Args:
        db_session: The test ``db.session``.
        owner_id: The owner.

    Returns:
        ``[(scenario_id, LedgerLine), ...]``.
    """
    return [
        (scenario_id, line)
        for (scenario_id,) in db_session.query(Scenario.id).filter_by(user_id=owner_id)
        for line in scenario_lines(db_session, scenario_id)
    ]


def worked_out_totals(db_session, owner_id):
    """Return *owner_id*'s worked-out total per ``(scenario_id, chart key)``.

    What a schedule change must leave as it was (ruling#2517, ruling#2782),
    whatever paycheck each line files in.  A key whose lines net to ``$0.00``
    is left out, as a key with no line: both hold no money.

    Args:
        db_session: The test ``db.session``.
        owner_id: The owner.

    Returns:
        ``{(scenario_id, ChartKey): total}``, each total non-zero.
    """
    totals = {}
    for scenario_id, line in owner_worked_out_lines(db_session, owner_id):
        key = (scenario_id, line.key)
        totals[key] = totals.get(key, _ZERO) + line.amount
    return {key: total for key, total in totals.items() if total != 0}


def filed_period_id(line, owner_id):
    """Return the paycheck a reader windowing by paycheck files *line* in.

    :meth:`~app.services.ledger_lines.LedgerLine.filed_period_id` on the
    owner's calendar as it stands: a movement's or a loan split's own
    paycheck, an opening's or true-up's by its day.

    Args:
        line: The :class:`~app.services.ledger_lines.LedgerLine`.
        owner_id: Its owner, whose calendar files it.

    Returns:
        The ``budget.pay_periods`` id.
    """
    return line.filed_period_id(calendar_for(owner_id))


def linked_key_of(db_session, account_id):
    """Return the key of the account's own line, for a test holding only its id.

    Args:
        db_session: The test ``db.session``.
        account_id: The account's id.

    Returns:
        :func:`app.services.ledger_lines.linked_key` of the account.
    """
    return linked_key(db_session.get(Account, account_id))


def ledger_net(db_session, key, scenario_id):
    """Return the net of every line on chart account *key* in a scenario.

    Args:
        db_session: The test ``db.session``.
        key: The chart account.
        scenario_id: The scenario; its owner names a bucket's key.

    Returns:
        The signed net as a ``Decimal``, debit-positive; ``$0.00`` for a key
        holding no line.
    """
    return sum(
        (
            line.amount for line in scenario_lines(db_session, scenario_id)
            if line.key == key
        ),
        _ZERO,
    )


def account_net(db_session, account_id, scenario_id):
    """Return the net of an account's own line in a scenario.

    :func:`ledger_net` of :func:`linked_key_of`: never its correction counters,
    which are keys of their own, so an anchor correction's two legs do not cancel
    here.

    Args:
        db_session: The test ``db.session``.
        account_id: The account's id.
        scenario_id: The scenario.

    Returns:
        The signed net as a ``Decimal``, debit-positive; ``$0.00`` for an account
        holding no line.
    """
    return ledger_net(db_session, linked_key_of(db_session, account_id), scenario_id)


def trial_balance(db_session):
    """Return the net of every worked-out line of every owner, in every scenario.

    ``$0.00`` while everything the read books carries its counter line, so a
    sweep can ask it after any mutation.

    Args:
        db_session: The test ``db.session``.

    Returns:
        The signed net as a ``Decimal``.
    """
    return sum(
        (
            line.amount
            for (owner_id,) in db_session.query(User.id)
            for _scenario_id, line in owner_worked_out_lines(db_session, owner_id)
        ),
        _ZERO,
    )


def lines_net(lines):
    """Return the net of *lines*.

    Args:
        lines: The :class:`~app.services.ledger_lines.LedgerLine` iterable.

    Returns:
        The signed net as a ``Decimal``, debit-positive; ``$0.00`` for none.
    """
    return sum((line.amount for line in lines), _ZERO)


def net_filed_in(lines, owner_id, period_id):
    """Return the net of those of *lines* a reader windowing by paycheck files in one.

    The per-paycheck reading ruling R2 is about: what a period holds is what
    the surviving facts say, with nothing filed against another period.  Each
    line is filed as :func:`filed_period_id` files it: an opening or true-up by
    its day.

    Args:
        lines: The :class:`~app.services.ledger_lines.LedgerLine` iterable.
        owner_id: Their owner, whose calendar files them.
        period_id: The paycheck.

    Returns:
        The signed net as a ``Decimal``; ``$0.00`` when the period holds none.
    """
    calendar = calendar_for(owner_id)
    return lines_net(
        line for line in lines if line.filed_period_id(calendar) == period_id
    )


def unbudgeted_lines(db_session, key, scenario_id):
    """Return chart account *key*'s lines budgeted in no paycheck: its opening and true-ups.

    Args:
        db_session: The test ``db.session``.
        key: The chart account, an account's own line or one of its counters.
        scenario_id: The scenario.

    Returns:
        The :class:`~app.services.ledger_lines.LedgerLine` list, in the read's
        order: the account's opening first, then each true-up.
    """
    return [
        line for line in scenario_lines(db_session, scenario_id)
        if line.key == key and line.budgeted_period_id is None
    ]


def _opened_on(db_session, key):
    """Return the day the account *key* belongs to opened on.

    Args:
        db_session: The test ``db.session``.
        key: A chart account whose record is an account.

    Returns:
        A configured loan's origination date, the day its walk books its
        opening on; else the day the account's books opened.
    """
    terms = (
        db_session.query(LoanParams)
        .filter_by(account_id=key.record_id)
        .one_or_none()
    )
    if terms is not None:
        return terms.origination_date
    return account_opening_fact(key.record_id).opened_on


def opening_lines(db_session, key, scenario_id):
    """Return the :func:`unbudgeted_lines` of *key* dated the day its account opened.

    The opening's, and those of a true-up observed on that same day: a case
    holding one reads :func:`unbudgeted_lines` and tells the two apart by amount.

    Args:
        db_session: The test ``db.session``.
        key: The chart account.
        scenario_id: The scenario.

    Returns:
        The :class:`~app.services.ledger_lines.LedgerLine` list, empty when the
        account opened on nothing.
    """
    opened_on = _opened_on(db_session, key)
    return [
        line for line in unbudgeted_lines(db_session, key, scenario_id)
        if line.entry_date == opened_on
    ]


def trueup_lines(db_session, key, scenario_id):
    """Return the :func:`unbudgeted_lines` of *key* dated any other day: its true-ups'.

    Args:
        db_session: The test ``db.session``.
        key: The chart account.
        scenario_id: The scenario.

    Returns:
        The :class:`~app.services.ledger_lines.LedgerLine` list, empty when no
        balance check after the opening's day moved the books.
    """
    opened_on = _opened_on(db_session, key)
    return [
        line for line in unbudgeted_lines(db_session, key, scenario_id)
        if line.entry_date != opened_on
    ]


def openings_filed_in(db_session, owner_id, day):
    """Return the paychecks an owner's openings dated *day* are filed in.

    Asserts both an account's and a loan's opening are among them, by the equity
    counter each books against, so a case reading it cannot pass on lines it
    never found.

    Args:
        db_session: The test ``db.session``.
        owner_id: The owner.
        day: The day the books of an account and of a loan opened.

    Returns:
        The set of ``budget.pay_periods`` ids.
    """
    lines = [
        line for _scenario_id, line in owner_worked_out_lines(db_session, owner_id)
        if line.budgeted_period_id is None and line.entry_date == day
    ]
    assert {line.key.kind for line in lines} == {
        LedgerAccountKindEnum.LINKED,
        LedgerAccountKindEnum.ANCHOR_EQUITY,
        LedgerAccountKindEnum.EQUITY_OPENING,
    }
    return {filed_period_id(line, owner_id) for line in lines}


def linked_net_by_date(db_session, key, scenario_id):
    """Return chart account *key*'s net per day in a scenario.

    Args:
        db_session: The test ``db.session``.
        key: The chart account.
        scenario_id: The scenario.

    Returns:
        ``{entry_date: Decimal}``, a day only where the key holds a line.
    """
    nets = {}
    for line in scenario_lines(db_session, scenario_id):
        if line.key == key:
            nets[line.entry_date] = nets.get(line.entry_date, _ZERO) + line.amount
    return nets


def _opened_loan_lines(loan_account_id, scenario_id):
    """Return a loan's own lines in a scenario, or ``None`` when it never opened.

    A loan with terms holds one opening line (its origination anchor's), and no
    true-up without one; a loan with none walks to nothing and has no line to
    answer from.

    Args:
        loan_account_id: The loan.
        scenario_id: The scenario.

    Returns:
        The lines on the loan's own key, or ``None`` when no opening is among
        them.
    """
    key = linked_key_of(db.session, loan_account_id)
    lines = [
        line for line in scenario_lines(db.session, scenario_id) if line.key == key
    ]
    if all(line.budgeted_period_id is not None for line in lines):
        return None
    return lines


def _owed_at(lines, as_of):
    """Return what a loan's own *lines* say it owed on *as_of*, to the cent.

    Debit-positive ledger: the loan's net is ``-(owed)``.  Written ``0 - net``
    rather than ``-net`` so a zero net (a loan read before its opening's day)
    yields ``0.00``, never ``-0.00``.

    Args:
        lines: The loan's own lines.
        as_of: The evaluation day; a line dated later is not counted.

    Returns:
        The balance owed as a cent-quantized ``Decimal``.
    """
    return round_money(_ZERO - sum(
        (line.amount for line in lines if line.entry_date <= as_of), _ZERO,
    ))


def posted_loan_balance_at(loan_account_id, scenario_id, as_of):
    """Return what the ledger says a loan owed on a date, or ``None``.

    ``-(the sum of the lines on the loan's own key dated on or before as_of)``:
    the opening, every settled payment's net principal and every true-up.  The
    suite's own window onto the loan's ledger, the counterparty the balance
    seam's fold is graded against (:func:`assert_fold_matches_postings_every_day`,
    ``test_loan_fold_oracle.py``); it shares its walk with the fold, so agreeing
    with the fold grades how the lines are dated and signed.  A future date
    carries the sum flat.

    A walk of many days reads :func:`posted_loan_balances_on`, not this per day.

    Args:
        loan_account_id: The loan.
        scenario_id: The scenario.
        as_of: The evaluation date.

    Returns:
        The balance owed as a cent-quantized ``Decimal``, or ``None`` for a
        loan with no opening line.
    """
    return posted_loan_balances_on(loan_account_id, scenario_id, [as_of])[as_of]


def posted_loan_balances_on(loan_account_id, scenario_id, days):
    """Return what the ledger says a loan owed on each of *days*, reading it once.

    The read works out the owner's whole ledger, so a walk asking per day works
    it out per day.  Over the 400-odd days of a fold test, measured 2026-11-06,
    that took the test from 2-4 s to 14-31 s on CI (step#3017).

    Args:
        loan_account_id: The loan.
        scenario_id: The scenario.
        days: The evaluation dates.

    Returns:
        ``{day: owed}``, each as :func:`posted_loan_balance_at` answers that day,
        so ``None`` on every day for a loan with no opening line.
    """
    lines = _opened_loan_lines(loan_account_id, scenario_id)
    return {day: None if lines is None else _owed_at(lines, day) for day in days}


def assert_fold_matches_postings_every_day(
    loan_id, scenario_id, start, end, *, min_days,
):
    """Assert fold == posted sum on EVERY day of ``[start, end]`` inclusive.

    Folds ONCE over the whole domain (the fold takes a date list for exactly
    this), reads the ledger ONCE through :func:`posted_loan_balances_on` and sums
    it per day, then asserts zero mismatches.  Guards the loop so an empty or
    too-short domain -- which would pass vacuously -- fails instead:
    ``min_days`` is the floor the caller knows its domain must clear.

    Args:
        loan_id: The loan account to fold and read.
        scenario_id: The budget scenario.
        start: First day of the domain (inclusive).
        end: Last day of the domain (inclusive), and ASSERTED ``<= today``.
            Not because the equality would break past today -- it holds at any
            date, since both sides key on the same recorded events (the step-E1a
            assert pins that per visible date) -- but because days past today
            add no recorded event, so they are trivially equal and would inflate
            ``min_days`` with padding.  The deleted production reader RAISED for
            a future ``as_of``, which enforced this incidentally; the assertion
            keeps that guard on the oracle's own side, where the anti-sampling
            floor lives.
        min_days: The floor on the domain length -- proves the walk is not a
            handful of days agreeing.
    """
    assert end <= date.today(), (
        f"domain end {end} is past today -- days beyond today carry no recorded "
        f"event, so they pad min_days with trivially equal days"
    )
    days: list[date] = []
    day = start
    while day <= end:
        days.append(day)
        day += timedelta(days=1)
    folded = fold_loan_balances(loan_id, scenario_id, days)
    read = posted_loan_balances_on(loan_id, scenario_id, days)
    mismatches = [
        (day.isoformat(), str(folded[day]), str(read[day]))
        for day in days
        if read[day] != folded[day]
    ]
    assert not mismatches, (
        f"fold vs posted sum disagree on {len(mismatches)}/{len(days)} "
        f"days (first 5): {mismatches[:5]}"
    )
    # Guard the loop: a vacuous or tiny domain proves nothing (anti-sampling).
    assert days[0] == start and days[-1] == end
    assert len(days) >= min_days


def posted_loan_balance_map(loan_account_id, scenario_id, periods):
    """Return each period's loan balance, keyed by period id.

    :func:`posted_loan_balance_at` at each period's END, derived off the
    owner's calendar: a period's end is the day before the NEXT payday, so it
    is a property of the whole payday set rather than of one row.  A line in a
    period outside *periods* still counts, each value being a cumulative.

    **It is the scalar per period, not an independent derivation.**  Pin a
    VALUE, never that the two agree.  Nor is it directly comparable to
    :func:`app.services.balance_at.positions_period_map` except over elapsed
    periods: that map clamps a begun period to ``min(period.end, ctx.as_of)``
    and answers a future one from the forward plan, where this carries the sum
    flat.

    **It answers only a loan with an opening line**, and refuses any other.
    Every caller builds a configured loan, so none asks the question the
    scalar's ``None`` answers ("the ledger cannot answer"); it answered
    ``None`` here too until task#3084, which no case reached and
    each caller asserted away.

    Args:
        loan_account_id: The loan, holding an opening line.
        scenario_id: The scenario.
        periods: The non-empty ``PayPeriod`` rows to key by, all one owner's,
            each in that owner's saved calendar.

    Returns:
        ``{period.id: Decimal}`` in payday order.
    """
    lines = _opened_loan_lines(loan_account_id, scenario_id)
    assert lines is not None, (
        f"posted_loan_balance_map reads a loan with an opening line, and loan "
        f"{loan_account_id} holds none in scenario {scenario_id}: read "
        f"posted_loan_balance_at, which answers None for it"
    )
    # Materialised once: the owner is read off the first row and the id set off
    # all of them, so a generator argument would be half consumed by then.
    rows = tuple(periods)
    assert rows, "posted_loan_balance_map needs at least one period to key by"
    owners = {period.user_id for period in rows}
    assert len(owners) == 1, (
        f"posted_loan_balance_map resolves ONE owner's calendar and was given "
        f"periods from {sorted(owners)}; the rest would be silently dropped"
    )
    wanted = {period.id for period in rows}
    answer = {
        period.period_id: _owed_at(lines, period.end_date)
        for period in calendar_for(rows[0].user_id).saved()
        if period.period_id in wanted
    }
    # One key per REQUESTED period: a period the calendar does not hold would
    # otherwise vanish, and read as a KeyError several lines later.
    assert set(answer) == wanted, (
        f"periods {sorted(wanted - set(answer))} are not in the owner's saved "
        f"calendar, so they were never flushed or belong to someone else"
    )
    return answer


def loan_correction_lines_at(
    db_session, loan_account_id, scenario_id, period_id, day,
):
    """Return the lines payment splits book on a loan at ONE key: a paycheck and a day.

    For a test holding a key's period and day but no dated loan-side record to
    read it off: after a revert or a hard delete, or at a ``$0.00`` close, whose
    split is dated by the installment the payment skips (ruling R-BAL139).

    Args:
        db_session: The test ``db.session``.
        loan_account_id: The loan, whose keys scope the read.
        scenario_id: The scenario.
        period_id: The key's paycheck, the one the payment counts in (a split line's
            ``budgeted_period_id``).
        day: The key's day.

    Returns:
        The splits' lines at the key, on the loan's own keys, each payment's its
        own (ruling#4779); empty when nothing
        is split there.  The payment's cash is on the loan's own line at the
        same key and is not among them: the cash arrives as a debit, and what the
        split moves off that line is a credit, so the own line's positive
        amounts are left out.  A charge settled on the loan itself that day, a
        credit too, is among them.
    """
    own = linked_key_of(db_session, loan_account_id)
    return [
        line for line in scenario_lines(db_session, scenario_id)
        if line.budgeted_period_id == period_id
        and line.entry_date == day
        and chart_record_type(line.key) is Account
        and line.key.record_id == loan_account_id
        and not (line.key == own and line.amount > 0)
    ]


def loan_correction_lines(db_session, transfer_id, loan_account_id):
    """Return the split's lines at a settled payment's key.

    The key is the paycheck holding the day the transfer was paid (ruling#7992), and the
    day of its side on the loan.  A payment that moved nothing has no key and is
    REFUSED rather than answered ``[]``: an empty answer for a reverted payment
    would let "after the revert the split is gone" pass without reading the
    ledger.  A test holding a reverted or deleted payment reads
    :func:`loan_correction_lines_at` with the key it captured before the act.

    Args:
        db_session: The test ``db.session``.
        transfer_id: The payment's ``budget.transfers`` id.
        loan_account_id: The loan (to-)account.

    Returns:
        The lines at the payment's key, empty when none.

    Raises:
        ValueError: If the payment moved nothing.
    """
    transfer = db_session.get(Transfer, transfer_id)
    moved = events_of(transfer)
    if not moved:
        raise ValueError(
            f"loan_correction_lines: transfer {transfer_id} moved nothing and so "
            f"has no split key on account {loan_account_id}; read "
            f"loan_correction_lines_at with the key captured before the act "
            f"that released the day."
        )
    paid_in = calendar_for(transfer.user_id).filing_period(moved[0].happened_on)
    return loan_correction_lines_at(
        db_session, loan_account_id, transfer.scenario_id,
        paid_in.period_id, side_on(moved[0], loan_account_id).bank_day.day,
    )


def budgeted_lines(db_session, scenario_id):
    """Return a scenario's lines naming the paycheck their money counts in.

    Every settled row's and transfer side's movements, and every loan payment's
    split: all its lines but the openings' and the true-ups'.  They are the whole
    scenario's, so a case reads its one source's money here only while that
    source is the only one settled, which makes "and nothing else booked" part
    of what it asserts; a case settling several picks among them.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario.

    Returns:
        The :class:`~app.services.ledger_lines.LedgerLine` list.
    """
    return [
        line for line in scenario_lines(db_session, scenario_id)
        if line.budgeted_period_id is not None
    ]


def budgeted_nets_by_period(db_session, scenario_id):
    """Return ``{budgeted_period_id: {chart key: net}}`` over :func:`budgeted_lines`.

    The read holds no ``$0.00`` line, so a reverted row's paycheck is simply
    absent: what the store held as a pair netting to nothing there.  Lines that
    cancel keep their key at ``$0.00`` (a settled transfer's two legs on
    transit), where :func:`budgeted_nets_by_key` drops it.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario.

    Returns:
        The nets; empty when nothing settled books a line.
    """
    nets = {}
    for line in budgeted_lines(db_session, scenario_id):
        per_key = nets.setdefault(line.budgeted_period_id, {})
        per_key[line.key] = per_key.get(line.key, _ZERO) + line.amount
    return nets


def budgeted_nets_by_key(db_session, scenario_id):
    """Return the net of :func:`budgeted_lines` on each chart account.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario.

    Returns:
        ``{chart key: net}``, only keys carrying a non-zero net.
    """
    nets = {}
    for line in budgeted_lines(db_session, scenario_id):
        nets[line.key] = nets.get(line.key, _ZERO) + line.amount
    return {key: net for key, net in nets.items() if net != 0}


def budgeted_nets_by_day(db_session, key, scenario_id):
    """Return the net of :func:`budgeted_lines` on chart account *key*, per day.

    The read holds no reversal, so a re-dated row reads as its one day, where
    the store held a reversal on the old day and a posting on the new.

    Args:
        db_session: The test ``db.session``.
        key: The chart account.
        scenario_id: The scenario.

    Returns:
        ``{entry_date: net}``, only days carrying a non-zero net.
    """
    nets = {}
    for line in budgeted_lines(db_session, scenario_id):
        if line.key == key:
            nets[line.entry_date] = nets.get(line.entry_date, _ZERO) + line.amount
    return {day: net for day, net in nets.items() if net != 0}


def net_booked_by_day(db_session, scenario_id):
    """Return ``{day: net magnitude}`` over :func:`budgeted_lines`.

    The LEDGER half of a settle-day assertion: where the settled money sits
    right now, so an exact-dict assertion grades both halves of a move at once.

    The reduction is per CHART ACCOUNT, not per day: netting across accounts
    within a day would collapse to ``$0.00`` for any balanced pair, an assertion
    that could never fail.  A day's value is the LARGEST per-account absolute
    net; every line of a balanced movement carries one magnitude, so with one
    source settled it reads as "the size of this row's effect on that day".

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario.

    Returns:
        ``{entry_date: Decimal}``, only days carrying a non-zero net.
    """
    per_account = {}
    for line in budgeted_lines(db_session, scenario_id):
        cell = (line.entry_date, line.key)
        per_account[cell] = per_account.get(cell, _ZERO) + line.amount
    nets = {}
    for (day, _key), net in per_account.items():
        nets[day] = max(nets.get(day, _ZERO), abs(net))
    return {day: amount for day, amount in nets.items() if amount != 0}


def nets_by_key_and_day(db_session, scenario_id):
    """Return a scenario's net per chart account and day, to compare two runs.

    A key names an account or a category, never a stored chart row, so a row a
    run mints and a rollback removes leaves nothing here to differ on.

    Args:
        db_session: The test ``db.session``.
        scenario_id: The scenario.

    Returns:
        ``{(chart key, entry_date): net}``, only cells carrying a non-zero net.
    """
    nets = {}
    for line in scenario_lines(db_session, scenario_id):
        cell = (line.key, line.entry_date)
        nets[cell] = nets.get(cell, _ZERO) + line.amount
    return {cell: net for cell, net in nets.items() if net != 0}
