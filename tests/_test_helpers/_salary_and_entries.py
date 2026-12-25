"""Salary profiles and purchases: a test pay list, a profile and its raises, and a purchase marked
settled.
"""

from decimal import Decimal

from ._settle_days_and_sides import an_entered_day


def start_test_pay_list(profile, pay, payday=None):
    """Give a test salary profile its FIRST pay entry, through the create door's writer.

    A profile holds at least one pay entry from plan step salary:X-av-3a on
    (ruling **R-SAL68**), and the create door writes it through
    :func:`~app.services.pay_list_service.start_pay_list` -- so a fixture
    writes it there too, payday check included, rather than constructing the
    row around the door.

    Args:
        profile: The profile, added to the session; flushed here so the
            entry can reference it.
        pay: What one paycheck pays (``Decimal``).
        payday: The payday it pays from.  Defaults to the owner's first
            SAVED payday, which is where migration ``70680a4a7405`` put every
            existing profile's one entry.

    Returns:
        The flushed :class:`~app.models.salary_pay_entry.SalaryPayEntry`.
    """
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app.extensions import db
    from app.services import pay_list_service
    from app.services.balance_at import BalanceContext
    from app.utils.dates import display_today

    db.session.flush()
    ctx = BalanceContext.build(profile.user_id)
    if payday is None:
        payday = ctx.calendar().saved()[0].start_date
    return pay_list_service.start_pay_list(
        profile, ctx, pay, payday, display_today(),
    )


#: The pay :func:`make_salary_profile` gives a profile when a test names
#: none: ``$75,000.00`` a year at 26 paychecks, rounded to the cent -- the
#: figure migration ``70680a4a7405`` writes for the yearly salary this
#: builder defaulted to until plan step salary:X-av-3a.
DEFAULT_TEST_PAY = Decimal("2884.62")


def make_salary_profile(
    seed_user, db_session, name="Test Salary",
    pay=None, state_code="NC", pay_from=None,
):
    """Build and add an active SalaryProfile for the seed user, with its pay list (uncommitted).

    The shared salary-profile builder so the stereotyped
    ``FilingStatus`` lookup + ``SalaryProfile`` construction block is not
    copied per suite (a duplicate-code finding).  Flushes, because the first
    pay entry references the profile; the caller commits.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        db_session: The test ``db.session``.
        name: The profile name.
        pay: What one paycheck pays (``Decimal``); defaults to
            :data:`DEFAULT_TEST_PAY`.
        state_code: The state code (default ``"NC"``).
        pay_from: The payday the pay is paid from; defaults to the owner's
            first saved payday (:func:`start_test_pay_list`).

    Returns:
        The added :class:`~app.models.salary_profile.SalaryProfile`.
    """
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app.models.ref import FilingStatus
    from app.models.salary_profile import SalaryProfile

    filing = db_session.query(FilingStatus).first()
    profile = SalaryProfile(
        period_end_days_before_payday=6,
        user_id=seed_user["user"].id,
        scenario_id=seed_user["scenario"].id,
        filing_status_id=filing.id,
        name=name,
        state_code=state_code,
    )
    db_session.add(profile)
    start_test_pay_list(
        profile, DEFAULT_TEST_PAY if pay is None else pay, pay_from,
    )
    return profile


def make_recurring_raise(
    profile_id, db_session, *, effective_date,
    percentage=None, terminal_year=None,
):
    """Build and add ONE recurring percentage raise on a profile (uncommitted).

    The shared raise builder for the cases that grade a recurring raise's END
    YEAR reaching a figure (plan step salary:S3-f-2b): the plan point, the
    ``/retirement`` rail's probe and the pricer-count gate each seed the same
    row, and three inline ``SalaryRaise(...)`` blocks were an adversarial
    review's finding.  The caller commits.

    Args:
        profile_id: The :class:`~app.models.salary_profile.SalaryProfile` id.
        db_session: The test ``db.session``.
        effective_date: The day the raise starts, which it repeats on every
            later year it is believed.
        percentage: The fractional raise (Decimal); defaults to
            ``Decimal("0.0500")``, a 5% merit raise.
        terminal_year: The last year it is believed, ``None`` for no end.

    Returns:
        The added :class:`~app.models.salary_raise.SalaryRaise`.
    """
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app import ref_cache
    from app.enums import RaiseTypeEnum
    from app.models.salary_raise import SalaryRaise

    row = SalaryRaise(
        salary_profile_id=profile_id,
        raise_type_id=ref_cache.raise_type_id(RaiseTypeEnum.MERIT),
        effective_date=effective_date,
        percentage=Decimal("0.0500") if percentage is None else percentage,
        is_recurring=True,
        terminal_year=terminal_year,
    )
    db_session.add(row)
    return row


def purchase_row(plan, amount, happened_on, **said):
    """Record a purchase through the app's door and hand back its stored row.

    :func:`tests._events.bought`, for a test whose checks still read the row's columns, or
    hand the row to the code they grade.  **step#6467 to step#6469 turn those checks into the
    package's words, and this goes with the last of them**; until then
    ``tests/test_events/still_name_the_tables.txt`` holds the files that call it.

    Args:
        plan: The envelope it is for.
        amount: What it cost, a ``Decimal``.
        happened_on: The day it was made.
        **said: As :func:`~tests._events.bought`'s.

    Returns:
        The stored :class:`~app.models.transaction_entry.TransactionEntry`.
    """
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app.extensions import db
    from app.models.transaction_entry import TransactionEntry
    from tests._events import bought

    return db.session.get(TransactionEntry, bought(plan, amount, happened_on, **said).ref)


def mark_purchase_settled(db_session, account, entry, settled_on=None):
    """Record the day the bank took *entry*, and CHECK the anchor covers it.

    The successor to an ``is_cleared=True`` purchase (plan step S1-c,
    ruling R-DH (d)).  The retired boolean asserted "this purchase is already
    inside the anchor balance" unconditionally, so a fixture could set it on an
    account whose only assertion PREDATED the purchase -- a state production
    cannot reach, because the way a purchase gets inside a declared balance is
    that the user declared the balance after it posted.  That is finding
    N-132 / R8's shape: a fixture asserting a state the app cannot produce
    passes for years and stops discriminating the case it names.

    So this helper does what the flag did AND states the precondition the flag
    let fixtures skip.  It fails loudly rather than silently building an
    unreachable row, and the failure message names both days.

    **The bound is TWO-SIDED, and the upper half was added after the guard's
    first pass let an unreachable row through anyway.**  Checking only
    ``settled_on <= observed_on`` invites the obvious escape: move the
    ASSERTION forward until it covers the purchase.  But an assertion is itself
    bounded -- ``anchor_service.resolve_observation_day`` refuses an
    ``observed_on`` after the user's today, because a balance you have not read
    yet is not an observation -- so an assertion dated into the app's future is
    exactly as unreachable as the anchor-months-earlier row the guard was
    written to stop.  A one-sided guard turns finding N-132's defect into a
    different N-132 defect, which is what the S1-c conversion's own review
    measured on two ``test_cash_fold`` fixtures.  Both halves are checked here
    so neither escape is open.

    The clock is :func:`app.utils.dates.display_today` -- the same one the
    service guard reads, and the one a suite's ``freeze_today`` moves -- never
    ``date.today()``, which would judge a fixture on the process timezone.

    Args:
        db_session: The test ``db.session``.
        account: The :class:`~app.models.account.Account` the purchase's parent
            transaction belongs to -- the account whose assertions decide
            whether the purchase is inside a declared balance.
        entry: The purchase to settle: what :func:`tests._events.bought` handed
            back, or its stored :class:`~app.models.transaction_entry.TransactionEntry`.
        settled_on: The day the bank took it.  Defaults to the entry's own
            ``purchased_on`` -- "it posted the day I bought it", the shape a
            same-day debit has.

    Returns:
        The updated entry (flushed).

    Raises:
        AssertionError: When the account has never asserted a balance, when its
            latest assertion is for a day BEFORE *settled_on*, or when that
            assertion is dated after the user's today.  In the first two the
            purchase reads as OUTSTANDING however this helper is spelled; in
            the third the account is in a state its own write door refuses.
            Either way a fixture expecting the settled bucket is asking for
            something production cannot produce.
    """
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app.models.transaction_entry import TransactionEntry
    from app.services.cash_ledger import reconciled_through
    from app.utils.dates import display_today
    from tests._events import Event

    if isinstance(entry, Event):
        entry = db_session.get(TransactionEntry, entry.ref)
    settled_on = settled_on or entry.purchased_on
    # The guard asks the PRODUCTION rule, not a lookalike: if this helper
    # spelled the comparison itself it could come to disagree with the
    # reservation it exists to set up, which is the whole shape plan step X-f
    # is about.
    boundary = reconciled_through(account.id)
    observed_on = boundary.observed_day
    assert observed_on is not None, (
        f"account id={account.id} has asserted no balance, so no purchase can "
        f"be inside one; give it an assertion before settling entry "
        f"id={entry.id}"
    )
    assert boundary.covers(settled_on), (
        f"entry id={entry.id} settled {settled_on} is AFTER account "
        f"id={account.id}'s latest asserted day {observed_on}, so the "
        f"projection reads it as outstanding.  Move the account's assertion to "
        f"{settled_on} or later, or the fixture is asserting a state "
        f"production cannot produce."
    )
    today = display_today()
    assert observed_on <= today, (
        f"account id={account.id}'s latest assertion is dated {observed_on}, "
        f"which is AFTER the user's today ({today}); "
        f"anchor_service.resolve_observation_day refuses that at the "
        f"write door, so no production account can be in this state.  Move the "
        f"assertion (and entry id={entry.id}'s dates) back inside the clock "
        f"this suite runs on rather than forward past it."
    )
    # Said as the owner's own day (``entered``) through the door the purchase's edit form
    # uses, and NOT as a day taken from the balance (found by adversarial review 2026-08-22):
    # only a tick on the reconcile panel writes that, with the balance's own day and a link
    # to it, and this day is the caller's.  A case that wants the panel's state ticks it
    # (:func:`tests._events.in_balance`).
    # pylint: disable-next=import-outside-toplevel
    from app.services.entry_service import update_entry

    update_entry(entry.id, entry.user_id, settle_day=an_entered_day(settled_on))
    db_session.flush()
    return entry
