"""Plan step ``pay_calendar:C22``: truncate and regenerate refuse a paycheck holding a purchase.

**Finding PC-524, re-measured first** (the step's own instruction).  It was
reproduced on dev ``c3fa6954`` (2026-09-25) in seven cases: "Remove the
tail" and "Regenerate the tail" deleted a purchase the owner had entered,
through the pay period's cascade -- UNASKED on an untouched template row,
which the discard count calls regenerable, and after Confirm & discard on
an override or a rule-less envelope, which it counts.  Plan step
``credit_card:CC-5-4a-4`` (rulings **R-CC54**, **R-CC65**), which reached dev
on 2026-09-29, closed the deletion before this step began: the lock
classifier calls a paycheck holding any payment or purchase
``HOLDS_MOVEMENT`` -- a hard lock, ahead of the discard count, so no
confirmation reaches it -- and ``fk_financial_event_shares_plan`` no
longer cascades.  Measured on dev ``5b6a18f1``, all seven were refused and
deleted nothing.  :class:`TestPC524AllSevenAreRefused` keeps them, through
the routes, posting what the forms emit.

**What C22 changed is the refusal's words** (ruling **R-PC116**, developer
2026-10-08, replacing ruling **R-CC66**'s period-only sentence, which
collided with **R-PC112**'s): each locked paycheck is named with every
purchase it holds, its amount and its row -- "The 2026-11-16 paycheck holds
2 purchases you entered (Kroger, $87.43, in Groceries; Shell, $40.00, in
Gas). Remove or move them first."  It named payments too until step#6229: a
payment sits only under a paid row now, whose paycheck the lock calls settled
first.  The sentence is read through ``pay_period_locks.movements_held_in``,
the named reading of the queries the lock classified by.  Sentences are read
off the session's flashes or the exception, so no HTML escaping stands
between a test and the text.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.exceptions import PayPeriodLocked
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import pay_period_admin, transfer_service
from app.services.pay_calendar import calendar_for
from app.services.pay_period_locks import (
    PeriodLockReason,
    classify_schedule_locks,
    movements_held_in,
)
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._events import Plan, events_of, paid, transferred
from tests._test_helpers import (
    add_txn,
    all_periods,
    cadence_form_values,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    repriced_by_the_owner,
    shift_form_value,
)

#: The paycheck holding today in ``seed_periods_today``.
_CURRENT = 4
#: A paycheck inside both doors' tails.
_FUTURE = 7


def _groceries(seed_user, period):
    """The untouched row a recurring $300.00 Groceries envelope's rule wrote."""
    template = make_expense_template(
        db.session, seed_user, amount="300.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
    )
    return generate_row_of(template, period)


def _overridden_groceries(seed_user, period):
    """That row re-priced to $250.00 by the owner: an override."""
    return repriced_by_the_owner(_groceries(seed_user, period), "250.00")


def _one_off_groceries(seed_user, period):
    """A one-off Groceries envelope: a rule-less definition's row."""
    return one_off_row_of(
        period, name="Groceries", amount="300.00",
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Groceries"].id,
        is_envelope=True,
    )


def _purchase(client, row_id, amount="87.43", description="Kroger", *,
              direction="charge"):
    """Record a purchase on *row_id* through the add-purchase form.

    The form's controls for a one-account owner: the figure, charge or
    refund, the store and the day -- the ``CC`` box unticked, so absent.
    """
    response = client.post(f"/transactions/{row_id}/entries", data={
        "amount": amount, "direction": direction, "description": description,
        "purchased_on": display_today().isoformat(),
    })
    assert response.status_code == 200


def _take_flashes(client):
    """The session's pending flash messages, raw, consumed."""
    with client.session_transaction() as sess:
        return [message for _category, message in sess.pop("_flashes", [])]


def _truncate_form(periods, where):
    """What the Remove-the-tail card posts to keep through the paycheck before *where*."""
    return {"keep_through_period_id": str(periods[where - 1].id)}


def _regenerate_form(periods, _where):
    """What the Regenerate card posts: every control it renders.

    The corrected first payday is the plan's next one after today's
    paycheck, so the rebuilt tail opens where the writer allows.
    """
    return {
        "new_start_date": periods[_CURRENT + 1].start_date.isoformat(),
        "num_periods": "3",
        **cadence_form_values(),
        "shift": shift_form_value(),
    }


_FORMS = {"truncate": _truncate_form, "regenerate": _regenerate_form}


def _confirm_panel_body(response, door):
    """The hidden inputs the discard-confirm panel in *response* re-posts.

    Parsed from the panel the page rendered, so the test posts what the
    browser would, not a body written by hand.
    """
    html = response.data.decode()
    start = html.index('class="alert alert-warning"')
    panel = html[start:html.index("</form>", start)]
    assert f'action="/pay-periods/{door}"' in panel
    return dict(re.findall(
        r'<input type="hidden" name="([a-z_]+)" value="([^"]*)"', panel,
    ))


def _kroger_refusal(period):
    """Ruling R-PC116's sentence for one $87.43 Kroger purchase in Groceries."""
    return (
        f"The {period.start_date.isoformat()} paycheck holds 1 purchase you "
        f"entered (Kroger, $87.43, in Groceries). Remove or move it first."
    )


def _shows_elsewhere(name, planned, paid_in):
    """The sentence for an item planned in one paycheck and paid in another (step#6537)."""
    return (
        f"{name} is planned in the {planned.start_date.isoformat()} paycheck and "
        f"shows where it was paid, in the {paid_in.start_date.isoformat()} paycheck."
    )


class TestPC524AllSevenAreRefused:
    """PC-524's seven cases, each refused by name with nothing deleted."""

    @pytest.mark.parametrize(("door", "where"), [
        ("truncate", _CURRENT),
        ("truncate", _FUTURE),
        ("regenerate", _FUTURE),
    ])
    def test_an_untouched_template_row_is_refused_unasked(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, app, auth_client, seed_user, seed_periods_today, door, where,
    ):
        """Cases 1, 2 and 5: no confirmation was ever asked; now a refusal.

        The current paycheck (truncate only: regenerate keeps every paycheck
        that has started) and a future one.  The ledger row's reproduction on
        ``c3fa6954`` had truncate take the current paycheck's purchase and say
        "Removed 5 pay period(s).".

        Pylint: ``too-many-arguments`` / ``too-many-positional-arguments``
        (8/5) -- five fixtures and the two columns of one parametrized case.
        """
        with app.app_context():
            periods = seed_periods_today
            row_id = _groceries(seed_user, periods[where]).id
            db.session.commit()
            _purchase(auth_client, row_id)
            self._refused_and_kept(
                auth_client, seed_user, door, periods, where, row_id,
                _FORMS[door](periods, where),
            )

    @pytest.mark.parametrize(("door", "build"), [
        ("truncate", _overridden_groceries),
        ("truncate", _one_off_groceries),
        ("regenerate", _one_off_groceries),
    ])
    def test_a_discardable_row_is_refused_even_through_the_confirm_panel(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, app, auth_client, seed_user, seed_periods_today, door, build,
    ):
        """Cases 3, 4 and 7: the panel that once confirmed the loss refuses too.

        The panel is rendered BEFORE the purchase exists -- the owner opens
        it, enters the purchase in another tab, then presses Confirm &
        discard -- so the re-post is the body the page really emitted.  With
        the purchase there first, the lock refuses before any panel renders.

        Pylint: ``too-many-arguments`` / ``too-many-positional-arguments``
        (8/5) -- five fixtures and the two columns of one parametrized case.
        """
        with app.app_context():
            periods = seed_periods_today
            row_id = build(seed_user, periods[_FUTURE]).id
            db.session.commit()
            form = _FORMS[door](periods, _FUTURE)
            panel = auth_client.post(f"/pay-periods/{door}", data=form)
            assert panel.status_code == 422
            confirmed = _confirm_panel_body(panel, door)
            assert confirmed["confirm_discard"] == "true"
            _purchase(auth_client, row_id)

            self._refused_and_kept(
                auth_client, seed_user, door, periods, _FUTURE, row_id, form,
            )
            self._refused_and_kept(
                auth_client, seed_user, door, periods, _FUTURE, row_id,
                confirmed,
            )

    def test_a_rebuild_keeps_an_override_unasked_and_its_purchase_still_stops_one(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Case 6: no panel, since the rebuild keeps the $250.00 (ruling#6242).

        "If nothing would be lost, the rebuild runs with no warning."  The purchase
        entered on it afterwards refuses the next rebuild by name, as every case does.
        """
        with app.app_context():
            periods = seed_periods_today
            row_id = _overridden_groceries(seed_user, periods[_FUTURE]).id
            db.session.commit()
            form = _FORMS["regenerate"](periods, _FUTURE)

            assert auth_client.post(
                "/pay-periods/regenerate", data=form,
            ).status_code == 302
            assert _take_flashes(auth_client) == ["Rebuilt the schedule: 3 new period(s)."]
            db.session.expire_all()
            kept = db.session.get(Transaction, row_id)
            assert (kept.pay_period_id, kept.estimated_amount) == (
                periods[_FUTURE].id, Decimal("250.00"),
            )

            _purchase(auth_client, row_id)
            self._refused_and_kept(
                auth_client, seed_user, "regenerate", periods, _FUTURE, row_id, form,
            )

    @staticmethod
    def _refused_and_kept(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        client, seed_user, door, periods, where, row_id, body,
    ):
        """Post *body* to *door*; assert the ruled refusal and that nothing went.

        Committed and re-read from the database before the money is asserted,
        so a refusal that rolled back is told apart from one that flushed a
        delete into the session.

        Pylint: ``too-many-arguments`` / ``too-many-positional-arguments``
        (7/5) -- the client and owner, the door and its form, and the
        paycheck and row the refusal must name and keep.
        """
        before = [p.start_date for p in all_periods(seed_user["user"].id)]

        response = client.post(f"/pay-periods/{door}", data=body)

        assert response.status_code == 302
        assert _take_flashes(client) == [_kroger_refusal(periods[where])]
        db.session.commit()
        db.session.expire_all()
        assert [
            p.start_date for p in all_periods(seed_user["user"].id)
        ] == before
        row = db.session.get(Transaction, row_id)
        assert row is not None
        assert [(moved.description, moved.amount) for moved in events_of(row)] == [
            ("Kroger", Decimal("87.43")),
        ]


def _savings(seed_user):
    """A $0.00 Savings account for the transfers, through the shared helper."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("0.00"),
    )
    db.session.commit()
    return savings


def _truncate_after(seed_user, period):
    """Truncate keeping through *period*; return the refusal."""
    with pytest.raises(PayPeriodLocked) as caught:
        pay_period_admin.truncate_pay_periods(
            seed_user["user"].id, period.id, confirm_discard=True,
        )
    db.session.rollback()
    return caught.value


class TestTheRefusalNamesWhatEachPaycheckHolds:
    """Ruling R-PC116's sentence in each of its shapes."""

    def test_two_purchases_in_one_row_are_each_named(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Two equal purchases are two purchases, named in the order entered."""
        with app.app_context():
            periods = seed_periods_today
            groceries = _groceries(seed_user, periods[_FUTURE])
            db.session.commit()
            _purchase(auth_client, groceries.id)
            _purchase(auth_client, groceries.id)
            _purchase(auth_client, groceries.id, "12.00", "Target")

            refusal = _truncate_after(seed_user, periods[_FUTURE - 1])

            assert str(refusal) == (
                f"The {periods[_FUTURE].start_date.isoformat()} paycheck holds "
                "3 purchases you entered (Kroger, $87.43, in Groceries; "
                "Kroger, $87.43, in Groceries; Target, $12.00, in Groceries). "
                "Remove or move them first."
            )

    def test_each_paycheck_is_its_own_sentence_and_a_refund_reads_negative(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Two locked paychecks, one movement each: the remedy is plural.

        The refund is the grid's spelling, ``-$12.00``, not ``$-12.00``.
        """
        with app.app_context():
            periods = seed_periods_today
            first = _groceries(seed_user, periods[_FUTURE])
            later = _one_off_groceries(seed_user, periods[_FUTURE + 1])
            db.session.commit()
            _purchase(auth_client, first.id)
            _purchase(auth_client, later.id, "12.00", direction="refund")

            refusal = _truncate_after(seed_user, periods[_FUTURE - 1])

            assert str(refusal) == (
                f"The {periods[_FUTURE].start_date.isoformat()} paycheck holds "
                "1 purchase you entered (Kroger, $87.43, in Groceries). "
                f"The {periods[_FUTURE + 1].start_date.isoformat()} paycheck "
                "holds 1 purchase you entered (Kroger, -$12.00, in Groceries). "
                "Remove or move them first."
            )

    def test_a_paycheck_locked_for_another_reason_is_counted_beside_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A settled row in the NEXT paycheck: named, then counted.

        The paycheck holding the purchase is named; the one locked for its
        settled row is counted in the sentence the refusal has always ended
        with.  The row was paid today, so it says where it shows.
        """
        with app.app_context():
            periods = seed_periods_today
            groceries = _groceries(seed_user, periods[_FUTURE])
            db.session.commit()
            _purchase(auth_client, groceries.id)
            add_txn(
                db.session, seed_user, periods[_FUTURE + 1], "Paid", "100.00",
                status_enum=StatusEnum.DONE,
            )
            db.session.commit()

            refusal = _truncate_after(seed_user, periods[_FUTURE - 1])

            assert str(refusal) == (
                f"{_kroger_refusal(periods[_FUTURE])} "
                f"{_shows_elsewhere('Paid', periods[_FUTURE + 1], periods[_CURRENT])} "
                "Operation refused: 1 pay "
                "period(s) are locked (past or settled) and cannot be deleted "
                "or rebuilt."
            )

    def test_an_item_paid_early_is_named_with_where_it_shows(
        self, seed_user, seed_periods_today,
    ):
        """Electric and a transfer, planned in a later paycheck and paid today.

        That paycheck's column is empty, so "settled" alone would not say what holds it.
        """
        now, planned = seed_periods_today[_CURRENT], seed_periods_today[_FUTURE]
        paid(add_txn(db.session, seed_user, planned, "Electric", "100.00"))
        transferred(create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user), planned,
            Decimal("25.00"), name="To savings",
        ))
        db.session.commit()

        refusal = _truncate_after(seed_user, seed_periods_today[_FUTURE - 1])

        assert str(refusal) == " ".join((
            *(_shows_elsewhere(name, planned, now) for name in ("Electric", "To savings")),
            "Operation refused: 1 pay period(s) are locked (past or settled) and cannot be "
            "deleted or rebuilt.",
        ))

    def test_a_settled_row_in_the_same_paycheck_outranks_the_purchase(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The lock's precedence decides whether a purchase is named at all.

        ``SETTLED_TXN`` ranks above ``HOLDS_MOVEMENT``
        (``pay_period_locks._resolve_lock``), so a paycheck holding a Paid
        row AND a purchase is locked as settled, and the refusal counts it
        without naming the purchase: the purchase is not what the owner
        could remove to unlock it.  The Paid row, paid today, says where it shows.
        """
        with app.app_context():
            periods = seed_periods_today
            groceries = _groceries(seed_user, periods[_FUTURE])
            db.session.commit()
            _purchase(auth_client, groceries.id)
            add_txn(
                db.session, seed_user, periods[_FUTURE], "Paid", "100.00",
                status_enum=StatusEnum.DONE,
            )
            db.session.commit()

            refusal = _truncate_after(seed_user, periods[_FUTURE - 1])

            assert refusal.blocking == {
                periods[_FUTURE].id: PeriodLockReason.SETTLED_TXN,
            }
            assert str(refusal) == (
                f"{_shows_elsewhere('Paid', periods[_FUTURE], periods[_CURRENT])} "
                "Operation refused: 1 pay period(s) are locked (past or "
                "settled) and cannot be deleted or rebuilt."
            )


class TestTheNamedReaderIsTheLocksReading:
    """``movements_held_in`` names each paycheck the lock calls holding, and what it holds."""

    def test_a_rows_movements_are_named_and_a_transfers_never(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An unpaid row's purchase and a paid row's payment; no transfer, paid or DELETED.

        The paid row and the paid transfer lock their paychecks
        ``SETTLED_TXN``, which outranks what a paycheck holds, so the refusal
        asks this for the purchase's paycheck alone.  Until step#6229 both
        were set back to Projected here, keeping their payments, and the
        refusal named each.  The deleted one is a settled transfer, whose delete takes
        its payments off the books (ruling **R-CC75**, "Same as a one-off"), so that
        paycheck holds nothing and is named by neither, like the fifth future paycheck.
        """
        with app.app_context():
            periods = seed_periods_today
            groceries = _groceries(seed_user, periods[5])
            db.session.commit()
            _purchase(auth_client, groceries.id)
            rent = add_txn(
                db.session, seed_user, periods[6], "Rent", "1200.00",
                status_enum=StatusEnum.DONE,
            )
            savings = _savings(seed_user)
            create_settled_transfer(
                seed_user, seed_user["account"], savings,
                periods[7], amount=Decimal("60.00"),
                settled_on=display_today(), name="Savings",
            )
            deleted = create_settled_transfer(
                seed_user, seed_user["account"], savings,
                periods[8], amount=Decimal("70.00"),
                settled_on=display_today(), name="Emergency",
            )
            db.session.commit()
            deleted_id = deleted.id
            transfer_service.delete_transfer(deleted_id, seed_user["user"].id)
            db.session.commit()
            assert db.session.get(Transfer, deleted_id) is None
            future = [period.id for period in periods[5:]]

            held = movements_held_in(future)
            locks = classify_schedule_locks(
                calendar_for(seed_user["user"].id), as_of=display_today(),
            )

            assert {
                period_id for period_id in future
                if locks[period_id] is PeriodLockReason.HOLDS_MOVEMENT
            } == {periods[5].id}
            assert {
                period_id for period_id in future
                if locks[period_id] is PeriodLockReason.SETTLED_TXN
            } == {periods[6].id, periods[7].id}
            assert not events_of(Plan(deleted_id, is_transfer=True)), (
                "the deleted transfer still holds a payment"
            )
            assert [
                (m.period_id, m.item, m.item_name, m.description, m.amount)
                for m in held
            ] == [
                (periods[5].id, ("row", groceries.id), "Groceries", "Kroger",
                 Decimal("87.43")),
                (periods[6].id, ("row", rent.id), "Rent", "Rent",
                 Decimal("1200.00")),
            ]
