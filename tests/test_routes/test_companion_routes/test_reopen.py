"""A companion's Undo on an envelope closed by mistake (step#7082, ruling#7345).

``POST /transactions/<id>/reopen`` takes back a close the companion's own press
could have made, and refuses every other in words that name no bank line, no
account and no figure of the owner's.  Which those are is
``transaction_service.companion_reopen_refusal``'s; each case here goes through the
door, signed in as the companion, on a row closed by the act that closes it in the
app.

The money, worked by hand: Gas is planned at $80.00 with $57.75 bought, so $22.25
is left.  Open it takes $80.00 from checking by the paycheck's end (what was bought
and what is held for it); closed, $57.75.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import calendar_for
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._events import (
    bought, in_balance, matched, matches, paid, payment_of, purchases_of, shown,
)
from tests._test_helpers import (
    generate_row_of, resolved_amount, seam_cash_balance_at,
)
from tests._two_factor_sign_in import sign_in_seed_companion
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are the one
# way a test stages a bank line and a typed balance as the app does; the convention
# ``test_cc5_4a3_captions`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line, an_assertion, an_import,
)

from ._helpers import _make_template

PLANNED, SPENT, LEFT = Decimal("80.00"), Decimal("57.75"), Decimal("22.25")


@pytest.fixture(name="her")
def _her(app, db, seed_user, seed_periods_today, seed_companion):
    """The companion's signed-in browser."""
    return sign_in_seed_companion(app)


@pytest.fixture(name="now")
def _now(seed_user, seed_periods_today):
    """The paycheck that is open today."""
    open_today = calendar_for(seed_user["user"].id).period_containing(display_today())
    return next(p for p in seed_periods_today if p.id == open_today.period_id)


def _gas(seed_user, period, *, spent=(Decimal("12.35"), Decimal("45.40")), track=True):
    """An $80.00 Gas the companion sees, with *spent* bought under it today."""
    row = generate_row_of(
        _make_template(
            seed_user, companion_visible=True, track=track, name="Gas", amount="80.00",
        ),
        period,
    )
    for amount in spent:
        bought(row, amount, display_today())
    db.session.commit()
    return row


def _press(browser, row, **posted):
    """Press Undo on *row*'s card, as the card posts it."""
    return browser.post(
        f"/transactions/{row.id}/reopen",
        data={"card_prefix": "tp", "version_id": row.version_id, **posted},
    )


def _close(browser, row):
    """Press the companion's own Mark Paid on *row*."""
    answer = browser.post(
        f"/transactions/{row.id}/mark-done",
        data={"render": "mobile_card", "card_prefix": "tp", "can_edit": "0"},
    )
    assert answer.status_code == 200
    db.session.expire_all()
    return answer.get_data(as_text=True)


def _is(row, status):
    """Whether *row* is stored at *status*."""
    db.session.expire_all()
    return db.session.get(Transaction, row.id).status_id == ref_cache.status_id(status)


def _checking(seed_user, period):
    """What checking holds at the end of *period*."""
    db.session.expire_all()
    ends = calendar_for(seed_user["user"].id).period_by_id(period.id).end_date
    return seam_cash_balance_at(seed_user["account"], seed_user["scenario"].id, ends)


class TestACloseOfTheirOwn:
    """What the companion's Mark Paid closed, their Undo opens."""

    def test_an_envelope_with_purchases_comes_back_whole(self, her, seed_user, now):
        """Closed, undone and closed again: each figure is the one it was, to the cent."""
        gas = _gas(seed_user, now)
        was_open = _checking(seed_user, now)

        _close(her, gas)
        was_closed = _checking(seed_user, now)
        assert was_closed - was_open == LEFT

        answer = _press(her, gas)
        assert answer.status_code == 200
        assert _is(gas, StatusEnum.PROJECTED)
        assert _checking(seed_user, now) == was_open
        assert sum(one.amount for one in purchases_of(gas)) == SPENT

        _close(her, gas)
        assert _checking(seed_user, now) == was_closed

    def test_an_empty_one_gives_its_payment_back(self, her, seed_user, now):
        """Nothing bought: the close booked the whole $80.00, and the undo takes that away."""
        gas = _gas(seed_user, now, spent=())
        _close(her, gas)
        assert payment_of(gas).amount == PLANNED

        assert _press(her, gas).status_code == 200
        assert _is(gas, StatusEnum.PROJECTED)
        assert payment_of(gas) is None

    def test_a_purchase_can_be_added_after(self, her, seed_user, now):
        """The accident that asked for this: she closes it while adding a purchase."""
        gas = _gas(seed_user, now, spent=())
        _close(her, gas)
        posted = {
            "amount": "12.50", "description": "Shell",
            "purchased_on": display_today().isoformat(),
        }
        assert her.post(f"/transactions/{gas.id}/entries", data=posted).status_code == 400

        _press(her, gas)
        assert her.post(f"/transactions/{gas.id}/entries", data=posted).status_code == 200
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.50")]

    def test_a_matched_purchase_keeps_its_match(self, her, seed_user, now):
        """A purchase the bank has is no payment: the undo leaves it matched."""
        gas = _gas(seed_user, now)
        shown(purchases_of(gas)[0], Decimal("-12.35"), display_today())
        db.session.commit()
        was = matches()
        assert len(was) == 1
        _close(her, gas)

        assert _press(her, gas).status_code == 200
        assert matches() == was


class TestTheCard:
    """The card says the act before the press, and stays open after it."""

    def test_the_close_answers_open_with_its_undo(self, her, seed_user, now):
        """The card swapped in by Mark Paid is open, so the Undo is seen at once."""
        gas = _gas(seed_user, now)
        card = _close(her, gas)
        assert re.search(r'class="collapse mobile-card-expansion show"', card)
        assert 'aria-expanded="true"' in card
        assert f'hx-post="/transactions/{gas.id}/reopen"' in card
        assert f'name="version_id" value="{gas.version_id}"' in card

    def test_the_undo_answers_open_with_its_form(self, her, seed_user, now):
        """The reopened card is the companion's: its add form, its close, no owner button."""
        gas = _gas(seed_user, now)
        _close(her, gas)
        answer = _press(her, gas, can_edit="1", render="cell")
        card = answer.get_data(as_text=True)
        assert f'id="card-tp-{gas.id}"' in card
        assert 'mobile-card-expansion show"' in card
        assert f"/transactions/{gas.id}/entries" in card
        assert f"/transactions/{gas.id}/mark-done" in card
        assert "/reopen" not in card
        assert "Open Full" not in card
        assert "HX-Trigger" not in answer.headers

    def test_the_page_draws_it_and_closes_every_card(self, her, seed_user, now):
        """Loaded again, the closed envelope still offers its Undo, folded as any card is."""
        gas = _gas(seed_user, now)
        _close(her, gas)
        page = her.get("/companion/").get_data(as_text=True)
        assert f'hx-post="/transactions/{gas.id}/reopen"' in page
        assert 'mobile-card-expansion show"' not in page

    def test_the_owners_pages_draw_none(self, auth_client, seed_user, now):
        """The owner's undo is the popup's: the phone page has no button and no sentence."""
        gas = _gas(seed_user, now)
        answer = auth_client.post(
            f"/transactions/{gas.id}/mark-done",
            data={"render": "mobile_card", "card_prefix": "tp", "can_edit": "1"},
        ).get_data(as_text=True)
        page = auth_client.get("/grid").get_data(as_text=True)
        assert f"card-tp-{gas.id}" in answer and f"card-tp-{gas.id}" in page
        for drawn in (answer, page):
            assert "/reopen" not in drawn
            assert "account owner can" not in drawn
        assert 'mobile-card-expansion show"' not in answer


def _from_savings(seed_user, now):
    """Gas the owner paid from savings."""
    savings = add_savings(seed_user)
    gas = _gas(seed_user, now, spent=())
    paid(gas, account=savings)
    return gas


def _at_a_typed_amount(seed_user, now):
    """Gas the owner closed at $75.00."""
    gas = _gas(seed_user, now, spent=())
    paid(gas, amount=Decimal("75.00"))
    return gas


def _at_nothing(seed_user, now):
    """Gas the owner closed at $0.00, which books no payment."""
    gas = _gas(seed_user, now, spent=())
    paid(gas, amount=Decimal("0.00"))
    return gas


def _in_a_typed_balance(seed_user, now):
    """Gas ticked in a balance the owner typed for checking."""
    gas = _gas(seed_user, now, spent=())
    balance = an_assertion(seed_user, balance="920.00", observed_on=display_today())
    in_balance(balance, gas)
    return gas


def _matched_alone(seed_user, now):
    """Gas matched to a bank line of its own."""
    gas = _gas(seed_user, now, spent=())
    shown(paid(gas), Decimal("-80.00"), display_today())
    return gas


def _matched_with_another(seed_user, now):
    """Gas and a $20.00 bill matched to one $100.00 line: undoing Gas frees no line."""
    gas = _gas(seed_user, now, spent=())
    toll = generate_row_of(
        _make_template(seed_user, companion_visible=False, name="Toll", amount="20.00"), now,
    )
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-100.00",
        posted_on=display_today(), description="THE BANK'S WORDS",
    )
    matched(line, paid(gas), paid(toll))
    return gas


def _a_bill(seed_user, now):
    """Gas as a bill, which takes no purchases, paid by the companion's own press."""
    gas = _gas(seed_user, now, spent=(), track=False)
    paid(gas)
    return gas


class TestWhatIsTheOwners:
    """A close the companion's press could not have made is not theirs to take back."""

    @pytest.mark.parametrize("closed, says", [
        (_from_savings, "Gas was paid from another account, so only the account owner can reopen it."),
        (_at_a_typed_amount,
         "Gas was closed at an amount somebody entered, so only the account owner can reopen it."),
        (_at_nothing, "Gas was closed with nothing spent, so only the account owner can reopen it."),
        (_in_a_typed_balance,
         "Gas is counted in a bank balance the account owner typed, so only the account owner "
         "can reopen it."),
        (_matched_alone,
         "Gas is matched to the bank statement, so only the account owner can reopen it."),
        (_matched_with_another,
         "Gas is matched to the bank statement, so only the account owner can reopen it."),
        (_a_bill, "Gas is a bill, so only the account owner can undo its payment."),
    ])
    def test_it_is_refused_and_the_card_said_so_first(
        self, her, seed_user, now, closed, says,
    ):
        """The page draws the sentence and no button; the door refuses with it and writes nothing."""
        gas = closed(seed_user, now)
        db.session.commit()
        was = (gas.status_id, gas.version_id, payment_of(gas), matches())

        page = her.get("/companion/").get_data(as_text=True)
        assert says in page
        assert "/reopen" not in page

        answer = _press(her, gas)
        assert answer.status_code == 400
        said = answer.get_data(as_text=True)
        assert says in said
        assert "THE BANK" not in said + page
        db.session.expire_all()
        assert (gas.status_id, gas.version_id, payment_of(gas), matches()) == was


    @pytest.mark.parametrize("spent, next_one", [
        ((Decimal("57.75"),), Decimal("102.25")),
        ((), Decimal("160.00")),
        ((PLANNED,), PLANNED),
    ])
    def test_what_the_owner_carried_stays_carried(
        self, her, seed_user, seed_periods_today, now, spent, next_one,
    ):
        """Gas carried into today's: refused, and today's keeps what it was handed.

        $80.00 planned with $57.75 spent hands on $22.25, so the next is $102.25;
        with nothing spent it hands on all $80.00, so $160.00; spent whole it hands
        on nothing and is linked all the same.
        """
        before = seed_periods_today[seed_periods_today.index(now) - 1]
        gas = _gas(seed_user, before, spent=spent)
        todays = generate_row_of(gas.template, now)
        db.session.commit()
        carry_forward_service.carry_forward_unpaid(
            before.id, now.id, seed_user["scenario"].id,
            balance_ctx=BalanceContext.build(seed_user["user"].id),
        )
        db.session.commit()
        assert gas.rolled_into_id == todays.id
        says = (
            "Gas was closed when its paycheck was carried forward, so only the "
            "account owner can reopen it."
        )
        page = her.get(f"/companion/period/{before.id}").get_data(as_text=True)
        assert says in page and "/reopen" not in page

        answer = _press(her, gas)
        assert answer.status_code == 400
        assert says in answer.get_data(as_text=True)
        db.session.expire_all()
        assert gas.rolled_into_id == todays.id
        assert resolved_amount(todays) == next_one


class TestWhoMayPress:
    """The companion of the owner whose row it is, on a row they can see, once."""

    def test_the_owner_is_answered_not_found(self, auth_client, seed_user, now):
        """The owner's undo is another door: this one is no door of theirs."""
        gas = _gas(seed_user, now)
        paid(gas)
        db.session.commit()
        assert _press(auth_client, gas).status_code == 404
        assert _is(gas, StatusEnum.DONE)

    def test_a_row_they_cannot_see_is_not_found(self, her, seed_user, now):
        """Hidden from the companion: 404, and it stays paid."""
        gas = _gas(seed_user, now)
        paid(gas)
        gas.template.companion_visible = False
        db.session.commit()
        assert _press(her, gas).status_code == 404
        assert _is(gas, StatusEnum.DONE)

    def test_a_page_out_of_date_undoes_nothing(self, her, seed_user, now):
        """Drawn at an older version: 409, told so, and the envelope stays closed."""
        gas = _gas(seed_user, now)
        _close(her, gas)
        answer = _press(her, gas, version_id=gas.version_id - 1)
        assert answer.status_code == 409
        assert "Gas was changed somewhere else" in answer.get_data(as_text=True)
        assert _is(gas, StatusEnum.DONE)

    def test_a_press_naming_no_version_is_refused(self, her, seed_user, now):
        """No page posts one without it: 422, and nothing changes."""
        gas = _gas(seed_user, now)
        _close(her, gas)
        assert her.post(f"/transactions/{gas.id}/reopen", data={}).status_code == 422
        assert _is(gas, StatusEnum.DONE)

    def test_a_second_press_finds_nothing_to_undo(self, her, seed_user, now):
        """Pressed again at the version it is at now: refused, and it stays open."""
        gas = _gas(seed_user, now)
        _close(her, gas)
        assert _press(her, gas).status_code == 200
        db.session.expire_all()
        assert _press(her, gas).status_code == 400
        assert _is(gas, StatusEnum.PROJECTED)
