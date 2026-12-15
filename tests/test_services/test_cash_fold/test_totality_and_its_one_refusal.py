"""The fold refuses no date and no account (plan Section 3), and refuses the one state its span
lookup cannot answer: a row filed outside the pass's calendar (balance finding N-358).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services import pay_period_write
from app.services.balance_at._cash_fold import assembled_fold
from tests._test_helpers import (
    rhythm_of,
    account_never_asserted,
    add_txn,
    create_settled_cash_transaction,
    read_pass,
)

from ._helpers import _instant, _fold, _BOOKS_OPEN_ON, _opened_at


class TestTotality:
    """No date is refused and no account is (plan Section 3).

    A partial producer forces every caller to compose it with a seed, a flag or
    a fallback, and every composition is a new producer that can disagree with
    the others.  A total function has nothing to compose with.
    """

    def test_a_date_before_every_event_reads_the_seed(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A date before every event reads the STORED seed, whatever its distance.

        With a $1,000.00 opening equity and the $500.00 record on 2026-01-15,
        every date before 01-15 reads $1,000.00 -- 2020, 2025, the day before.
        Hand-computed and identical across all three: totality is a property of
        the fold, not of how far back the caller asks.

        *It asserted $1,500.00 until plan step X-f3c-2a, when the seed stopped
        being the earliest assertion back-computed over its own records and
        became the figure ``budget.account_openings`` holds.*
        """
        account, scenario = seed_user["account"], seed_user["scenario"]
        _opened_at(account, _instant(2026, 2, 1), books_open_on=_BOOKS_OPEN_ON)
        create_settled_cash_transaction(
            seed_user, db.session, seed_periods[0], Decimal("500.00"),
            settled_on=date(2026, 1, 15), name="between-books-and-assertion",
        )
        db.session.commit()

        folded = _fold(account, scenario, [
            date(2020, 1, 1), date(2025, 6, 30), date(2026, 1, 14),
        ])
        assert set(folded.values()) == {Decimal("1000.00")}

    def test_an_account_with_no_assertion_history_folds_from_its_opening(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Production-unreachable, and honestly its OPENING rather than zero.

        Migration ``cfb15e782f86`` plus the account factory guarantee an
        assertion row, so this state cannot occur.  When it is forced, the fold
        stays total and answers the level the account's books opened with --
        $1,000.00 here -- because that level is a fact about the ACCOUNT and
        does not depend on any assertion existing.

        *It answered $0.00 until plan step X-f3c-2a, which was the honest fold
        of no facts when the seed was derived FROM the assertion series.  With
        the seed stored, an account with no assertions still has an opening, and
        answering zero would report a level nothing recorded.  The one state
        that DOES raise is a missing opening record -- see
        ``TestAMissingOpeningRecordIsRefused``.*
        """
        # **Built rather than emptied** (plan step X-f3c-2c): an assertion is
        # append-only at the database tier, so an account that has asserted
        # nothing is one the assertion factory never touched.  It carries the
        # same ``$1,000.00`` opening the seeded account does, which is the
        # level this case says the fold answers from.
        scenario = seed_user["scenario"]
        account = account_never_asserted(
            seed_user, db.session, name="Silent",
            opening_equity=Decimal("1000.00"),
        )
        db.session.commit()

        folded = _fold(account, scenario, [
            date(2026, 1, 1), date(2026, 6, 1),
        ])
        assert folded[date(2026, 1, 1)] == Decimal("1000.00")
        assert folded[date(2026, 6, 1)] == Decimal("1000.00")

    def test_an_empty_dates_list_is_an_empty_map(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Asking about no dates answers about no dates."""
        account, scenario = seed_user["account"], seed_user["scenario"]
        _opened_at(account, _instant(2026, 1, 1))
        db.session.commit()

        assert _fold(account, scenario, []) == {}

    def test_a_far_future_date_holds_the_last_step_flat(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Beyond every event the running total simply stops moving.

        Hand-computed: a $1,000.00 opening with a -$250.00 planned bill due
        2026-04-08 reads $750.00 on 04-08 and still $750.00 in 2040.
        """
        account, scenario = seed_user["account"], seed_user["scenario"]
        _opened_at(account, _instant(2026, 1, 1))
        add_txn(
            db.session, seed_user, seed_periods[6], "bill", "250.00",
            due_date=date(2026, 4, 8),
        )
        db.session.commit()

        folded = _fold(account, scenario, [
            date(2026, 4, 8), date(2040, 1, 1),
        ], as_of=date(2026, 4, 2))
        assert folded[date(2026, 4, 8)] == Decimal("750.00")
        assert folded[date(2040, 1, 1)] == Decimal("750.00")

    def test_a_liability_accounts_negative_anchor_folds_ledger_native(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The fold never branches on account class (ruling R-J, kind-blind).

        A Credit Card carries an owed-as-NEGATIVE anchor, and a direct charge on
        it is an EXPENSE, so it must make the balance MORE negative.
        Hand-computed: an asserted -$300.00 with a $75.00 charge settled after it
        folds to -$375.00.  Nothing in the fold consults the account's kind to
        get that right, which is what makes the claim structural.
        """
        from tests._test_helpers import create_account_of_type  # pylint: disable=import-outside-toplevel

        scenario = seed_user["scenario"]
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa", Decimal("-300.00"),
        )
        _opened_at(card, _instant(2026, 1, 1))
        create_settled_cash_transaction(
            seed_user, db.session, seed_periods[4], Decimal("75.00"),
            account=card, settled_on=date(2026, 3, 1), name="charge",
        )
        db.session.commit()

        folded = _fold(card, scenario, [
            date(2026, 2, 1), date(2026, 3, 1),
        ])
        assert folded[date(2026, 2, 1)] == Decimal("-300.00")
        assert folded[date(2026, 3, 1)] == Decimal("-375.00")


# **``TestThePlanClampsAgainstTheDerivedSpan`` was deleted at plan step
# ``pay_calendar:C4-c``, and it is worth saying what it did rather than
# leaving a gap.**  Three cases planted a ``budget.pay_periods.end_date``
# that disagreed with the owner's paydays -- with a direct UPDATE, under
# the writer, because no door could produce one -- and asserted that
# ``_cash_fold._cash_plan`` clamped a projected row against the DERIVED
# span rather than that column.  Both branches of the derivation were
# driven: a middle period's ``lead(start) - 1`` and the last one's
# ``start + cadence_days - 1`` projection.  That was plan step C4-a-1's
# grade and finding **P38**'s last site.
#
# The column is dropped.  There is no second end for a reader to prefer
# and no plant to make, so the class's premise is unconstructible rather
# than merely unreached -- which is the whole of what C4-c buys, and is
# why this is a deletion and not a rewrite.  The clamp itself is still
# graded: ``TestThePlannedTier`` above drives ``attribution_day`` on
# ordinary schedules, and ``DerivedPeriod.attribution_day``'s own cases
# grade the rule on the value.


class TestARowFiledOutsideThePassesCalendarIsRefused:
    """The one state the span lookup cannot answer, and it REFUSES.

    ``budget.transactions.pay_period_id`` is NOT NULL and a
    :class:`~app.services.pay_calendar.PayCalendar` is one owner's COMPLETE
    saved payday set, so the lookup is total whenever the two were read from one
    consistent picture of the database.  Balance finding **N-358** is the state
    where they were not, and what makes this fold exposed to it is its ORDER:
    it derives the calendar BEFORE it loads the rows, so a payday appended in
    between leaves rows filed in a period the calendar never saw.
    ``balance:X-i3-a`` binds a GET to ``REPEATABLE READ, READ ONLY`` and every
    measured caller of this fold is a GET -- but ``/grid`` and ``/dashboard``
    each split a GET into three transactions around their ``write_transaction``
    block, so "a GET is one snapshot" is NOT the rule and
    :meth:`~app.services.pay_calendar.PayCalendar.require_period` says so.
    ``balance:X-i5`` owns closing it; until then the fold refuses rather than
    placing a row against a span it cannot read.

    **The mechanism is SIMULATED rather than re-measured**, which is the only
    way to grade an inference: two statements of one pass, with the append
    committed between them, is what the concurrent case does to this reader and
    what it does can be reproduced in one session.
    """

    def test_a_payday_appended_after_the_pass_read_its_calendar_RAISES(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The pass holds ten paydays; the row it then loads names an eleventh.

        The pass memoizes the calendar FIRST (which is what a render does --
        every per-period entry asks for it), an eleventh payday is then recorded
        through the one write door and repopulated with a still-projected row,
        and the fold is assembled afterwards.  Its plan load sees the new row;
        its calendar does not hold the new period.

        What is asserted is the REFUSAL, and that it names both ids: the row and
        the period are what identify the pair for whoever has to investigate.
        """
        account, scenario = seed_user["account"], seed_user["scenario"]
        ctx = read_pass(account, scenario, date(2026, 1, 5))
        held = ctx.calendar()
        assert len(held.periods) == 10

        appended = pay_period_write.record_paydays(
            user_id=seed_user["user"].id,
            first_payday=date(2026, 1, 2),
            num_periods=11,
            rhythm=rhythm_of(14),
        )
        assert len(appended) == 1
        repopulated = add_txn(
            db.session, seed_user, appended[0], "repopulated bill", "250.00",
            due_date=date(2026, 5, 25),
        )
        db.session.commit()

        with pytest.raises(RuntimeError) as raised:
            assembled_fold(account, ctx)

        # BOTH ids, each anchored: a bare ``id=11`` substring is satisfied by
        # ``budget.transactions id=115``, so the pair would not actually be
        # graded.  The TABLE is asserted with them since plan step C4-a-5 --
        # three tables carry a ``pay_period_id`` and their id spaces overlap,
        # so an unqualified ``id=115`` sends an investigator to whichever row
        # of that number they open first.
        message = str(raised.value)
        assert f"budget.transactions id={repopulated.id} " in message
        assert f"pay period id={appended[0].id}," in message
        assert "does not hold" in message

    def test_the_control_shows_the_SAME_shape_folds_on_a_fresh_pass(
        self, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The firing control: it is the STALE calendar that refuses, not the row.

        Same append, same repopulated row, a pass built AFTER it -- which is
        what ``app/`` does today (a write path that records a payday and then
        re-renders builds a fresh context) and what every GET gets for free
        under one snapshot.  It folds, and the row lands on its own due date:
        2026-05-25 is inside the appended period's derived span, so nothing
        clamps and ``$750.00`` is the close.

        Without this the test above could pass for the wrong reason -- a
        repopulated row the fold refuses on some other ground would look
        identical.
        """
        account, scenario = seed_user["account"], seed_user["scenario"]
        _opened_at(account, _instant(2026, 1, 1))
        appended = pay_period_write.record_paydays(
            user_id=seed_user["user"].id,
            first_payday=date(2026, 1, 2),
            num_periods=11,
            rhythm=rhythm_of(14),
        )
        add_txn(
            db.session, seed_user, appended[0], "repopulated bill", "250.00",
            due_date=date(2026, 5, 25),
        )
        db.session.commit()

        folded = _fold(
            account, scenario,
            [date(2026, 5, 24), date(2026, 5, 25)],
            as_of=date(2026, 1, 5),
        )

        assert folded[date(2026, 5, 24)] == Decimal("1000.00")
        assert folded[date(2026, 5, 25)] == Decimal("750.00")
