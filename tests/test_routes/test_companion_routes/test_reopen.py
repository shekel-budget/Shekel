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
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm.exc import StaleDataError

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service, transaction_service
from app.services.balance_at import BalanceContext
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._empty import EMPTY_TUPLE
from tests._events import (
    in_balance, matched, matches, paid, paid_in_part, payment_of, payments_of, purchases_of, shown,
)
from tests._ledger_rows import an_assertion
from tests._popup_presses import dialog_delete_values
from tests._statement_forms import ReconcileFormReader
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    current_pay_period, generate_row_of, leftover_answer_for, resolved_amount,
)

from ._helpers import _make_template, checking_after, foot_of, gas_with, press_yes

PLANNED, SPENT, LEFT = Decimal("80.00"), Decimal("57.75"), Decimal("22.25")

#: What was bought under Gas: $12.35 and $45.40, the $57.75 above.
BOUGHT = ("12.35", "45.40")


def _press(browser, row, **posted):
    """Press Undo on *row*'s card, as the card posts it."""
    return browser.post(
        f"/transactions/{row.id}/reopen",
        data={"card_prefix": "tp", "version_id": row.version_id, **posted},
    )


def _close(browser, row):
    """Close *row* as the companion does, by the form its card draws."""
    answer = press_yes(browser, foot_of(browser, row))
    assert answer.status_code == 200
    db.session.expire_all()
    return answer.get_data(as_text=True)


def _is(row, status):
    """Whether *row* is stored at *status*."""
    db.session.expire_all()
    return db.session.get(Transaction, row.id).status_id == ref_cache.status_id(status)


def _page_of(browser):
    """The companion's page as it is drawn now."""
    return browser.get("/companion/").get_data(as_text=True)


def _add(browser, row, page):
    """Add $12.50 at Shell to *row*, by the add form *page* drew for it."""
    start = page.index(f'hx-post="/transactions/{row.id}/entries')
    reader = ReconcileFormReader()
    reader.feed(page[page.rindex("<form", 0, start):page.index("</form>", start)])
    answer = browser.post(
        f"/transactions/{row.id}/entries?host=tp",
        data=dict(reader.fields) | {"amount": "12.50", "description": "Shell"},
    )
    db.session.expire_all()
    return answer


class TestACloseOfTheirOwn:
    """What the companion's own press closed, their Undo opens."""

    def test_an_envelope_with_purchases_comes_back_whole(self, companion_client, seed_user, now):
        """Closed, undone and closed again: each figure is the one it was, to the cent."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        was_open = checking_after(seed_user, now)

        _close(companion_client, gas)
        was_closed = checking_after(seed_user, now)
        assert was_closed - was_open == LEFT

        answer = _press(companion_client, gas)
        assert answer.status_code == 200
        assert _is(gas, StatusEnum.PROJECTED)
        assert checking_after(seed_user, now) == was_open
        assert sum(one.amount for one in purchases_of(gas)) == SPENT

        _close(companion_client, gas)
        assert checking_after(seed_user, now) == was_closed

    def test_an_empty_one_gives_its_payment_back(self, companion_client, seed_user, now):
        """Nothing bought: the close booked the whole $80.00, and the undo takes that away."""
        gas = gas_with(seed_user, period=now)
        _close(companion_client, gas)
        assert payment_of(gas).amount == PLANNED

        assert _press(companion_client, gas).status_code == 200
        assert _is(gas, StatusEnum.PROJECTED)
        assert payment_of(gas) is None

    def test_a_purchase_can_be_added_after(self, companion_client, seed_user, now):
        """The accident that asked for this: closed while adding a purchase, and undone.

        The $80.00 the close recorded is taken back, so the purchase is all there is.
        """
        gas = gas_with(seed_user, period=now)
        _close(companion_client, gas)

        _press(companion_client, gas)
        assert _add(companion_client, gas, _page_of(companion_client)).status_code == 200
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.50")]
        assert payment_of(gas) is None

    def test_a_purchase_from_a_page_drawn_before_the_close_replaces_it(
        self, companion_client, seed_user, now,
    ):
        """The accident met the other way: the add form was drawn while Gas was open.

        The $80.00 the close recorded gives way to the $12.50 (**ruling#7829**), and Gas stays
        closed: the card is answered open, with its Undo.  It was refused until step#6239.
        """
        gas = gas_with(seed_user, period=now)
        drawn_open = _page_of(companion_client)
        _close(companion_client, gas)
        assert checking_after(seed_user, now) == Decimal("920.00")

        answer = _add(companion_client, gas, drawn_open)

        assert answer.status_code == 200
        assert f'hx-post="/transactions/{gas.id}/reopen"' in answer.get_data(as_text=True)
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.50")]
        assert payment_of(gas) is None
        assert _is(gas, StatusEnum.DONE)
        # 1000.00 - 12.50
        assert checking_after(seed_user, now) == Decimal("987.50")

    def test_a_purchase_is_added_from_the_closed_card(self, companion_client, seed_user, now):
        """The $12.50 by the form the closed card draws: the same."""
        gas = gas_with(seed_user, period=now)
        _close(companion_client, gas)

        assert _add(companion_client, gas, _page_of(companion_client)).status_code == 200
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.50")]
        assert (payment_of(gas), _is(gas, StatusEnum.DONE)) == (None, True)

    def test_a_matched_purchase_keeps_its_match(self, companion_client, seed_user, now):
        """A purchase the bank has is no payment: the undo leaves it matched."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        shown(purchases_of(gas)[0], Decimal("-12.35"), display_today())
        db.session.commit()
        was = matches()
        assert len(was) == 1
        _close(companion_client, gas)

        assert _press(companion_client, gas).status_code == 200
        assert matches() == was


class TestTheCard:
    """The card says the act before the press, and stays open after it."""

    def test_the_close_answers_open_with_its_undo(self, companion_client, seed_user, now):
        """The card their close is answered with is open, so the Undo is seen at once."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        card = _close(companion_client, gas)
        assert re.search(r'class="collapse mobile-card-expansion show"', card)
        assert 'aria-expanded="true"' in card
        assert f'hx-post="/transactions/{gas.id}/reopen"' in card
        assert f'name="version_id" value="{gas.version_id}"' in card

    def test_the_undo_answers_open_with_its_form(self, companion_client, seed_user, now):
        """The reopened card is the companion's: its add form, its close, no owner button."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        answer = _press(companion_client, gas, can_edit="1", render="cell")
        card = answer.get_data(as_text=True)
        assert f'id="card-tp-{gas.id}"' in card
        assert 'mobile-card-expansion show"' in card
        assert f"/transactions/{gas.id}/entries" in card
        assert f"/transactions/{gas.id}/close" in card
        assert "/reopen" not in card
        assert "Open Full" not in card
        assert "HX-Trigger" not in answer.headers

    def test_the_page_draws_it_and_closes_every_card(self, companion_client, seed_user, now):
        """Loaded again, the closed envelope still offers its Undo, folded as any card is."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        page = companion_client.get("/companion/").get_data(as_text=True)
        assert f'hx-post="/transactions/{gas.id}/reopen"' in page
        assert 'mobile-card-expansion show"' not in page

    def test_the_owners_pages_draw_none(self, auth_client, seed_user, now):
        """The owner's undo is the popup's: the phone page has no button and no sentence."""
        gas = gas_with(seed_user, BOUGHT, period=now)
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
    gas = gas_with(seed_user, period=now)
    paid(gas, account=savings)
    return gas


def _at_a_typed_amount(seed_user, now):
    """Gas the owner closed at $75.00."""
    gas = gas_with(seed_user, period=now)
    paid(gas, amount=Decimal("75.00"))
    return gas


def _at_nothing(seed_user, now):
    """Gas the owner closed at $0.00, which books no payment."""
    gas = gas_with(seed_user, period=now)
    paid(gas, amount=Decimal("0.00"))
    return gas


def _in_two_payments(seed_user, now):
    """Gas paid in two, $30.00 and then the $50.00 left: a bill once, paid in part, then turned."""
    gas = gas_with(seed_user, period=now, track=False)
    paid_in_part(gas, Decimal("30.00"), on=display_today())
    gas.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.commit()
    paid(gas)
    assert [one.amount for one in payments_of(gas)] == [Decimal("30.00"), Decimal("50.00")]
    return gas


def _in_a_typed_balance(seed_user, now):
    """Gas ticked in a balance the owner typed for checking."""
    gas = gas_with(seed_user, period=now)
    balance = an_assertion(seed_user, balance="920.00", observed_on=display_today())
    in_balance(balance, gas)
    return gas


def _matched_alone(seed_user, now):
    """Gas matched to a bank line of its own."""
    gas = gas_with(seed_user, period=now)
    shown(paid(gas), Decimal("-80.00"), display_today())
    return gas


def _matched_with_another(seed_user, now):
    """Gas and a $20.00 bill matched to one $100.00 line: undoing Gas frees no line."""
    gas = gas_with(seed_user, period=now)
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
    gas = gas_with(seed_user, period=now, track=False)
    paid(gas)
    return gas


class TestWhatIsTheOwners:
    """A close the companion's press could not have made is not theirs to take back."""

    @pytest.mark.parametrize("closed, says", [
        (_from_savings,
         "Gas was paid from another account, so only the account owner can reopen it."),
        (_at_a_typed_amount,
         "Gas was closed at an amount somebody entered, so only the account owner can reopen it."),
        (_at_nothing,
         "Nothing is spent in Gas, so only the account owner can reopen it."),
        (_in_two_payments,
         "Gas was paid in more than one payment, so only the account owner can reopen it."),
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
        self, companion_client, seed_user, now, closed, says,
    ):
        """The page draws the sentence and no button; the door refuses with it, writing nothing."""
        gas = closed(seed_user, now)
        db.session.commit()
        was = (gas.status_id, gas.version_id, payments_of(gas), matches())

        page = companion_client.get("/companion/").get_data(as_text=True)
        assert says in page
        assert "/reopen" not in page
        assert "press Undo first" not in page

        answer = _press(companion_client, gas)
        assert answer.status_code == 400
        said = answer.get_data(as_text=True)
        assert says in said
        assert "THE BANK" not in said + page
        db.session.expire_all()
        assert (gas.status_id, gas.version_id, payments_of(gas), matches()) == was

    @pytest.mark.parametrize("closed", [
        _from_savings, _at_a_typed_amount, _in_two_payments, _in_a_typed_balance,
        _matched_alone, _matched_with_another,
    ])
    def test_nor_does_their_purchase_replace_its_amount(
        self, companion_client, seed_user, now, closed,
    ):
        """No form is drawn for it, and one sent from a page drawn before is refused.

        A purchase would take the amount away as the undo does, so the same amounts stay (a
        Decision on step#6239), and the answer says whose it is.
        """
        gas = closed(seed_user, now)
        db.session.commit()
        was = (gas.status_id, gas.version_id, payments_of(gas), matches())
        assert f'hx-post="/transactions/{gas.id}/entries' not in _page_of(companion_client)

        refused = companion_client.post(f"/transactions/{gas.id}/entries?host=tp", data={
            "amount": "12.50", "description": "Shell",
            "purchased_on": display_today().isoformat(),
        })

        assert refused.status_code == 400
        db.session.expire_all()
        assert "only the account owner can reopen it" in refused.get_data(as_text=True)
        assert purchases_of(gas) == EMPTY_TUPLE
        assert (gas.status_id, gas.version_id, payments_of(gas), matches()) == was

    def test_one_closed_at_nothing_takes_their_purchase(self, companion_client, seed_user, now):
        """$0.00 is no amount to lose: $12.50 is all of it, and Gas is theirs to reopen."""
        gas = _at_nothing(seed_user, now)
        db.session.commit()

        assert _add(companion_client, gas, _page_of(companion_client)).status_code == 200
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.50")]
        assert f'hx-post="/transactions/{gas.id}/reopen"' in _page_of(companion_client)

    @pytest.mark.parametrize("spent, next_one", [
        (("57.75",), Decimal("102.25")),
        ((), Decimal("160.00")),
        (("80.00",), PLANNED),
    ])
    def test_what_the_owner_carried_stays_carried(
        self, companion_client, seed_user, now, spent, next_one,
    ):
        """Gas carried into today's: refused, and today's keeps what it was handed.

        $80.00 planned with $57.75 spent hands on $22.25, so the next is $102.25;
        with nothing spent it hands on all $80.00, so $160.00; spent whole it hands
        on nothing and is linked all the same.
        """
        before = current_pay_period(
            seed_user["user"].id, as_of=now.start_date - timedelta(days=1),
        )
        gas = gas_with(seed_user, spent, period=before)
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
        page = companion_client.get(f"/companion/period/{before.id}").get_data(as_text=True)
        assert says in page and "/reopen" not in page

        answer = _press(companion_client, gas)
        assert answer.status_code == 400
        assert says in answer.get_data(as_text=True)
        db.session.expire_all()
        assert gas.rolled_into_id == todays.id
        assert resolved_amount(todays) == next_one


    def test_one_emptied_after_its_close_is_theirs_again_with_a_purchase(
        self, companion_client, seed_user, now,
    ):
        """Closed from $12.35 and then emptied, it is the row Carry Forward leaves: refused.

        The sentence is true of it, and its card still takes a purchase, which opens
        the way back.
        """
        gas = gas_with(seed_user, ("12.35",), period=now)
        _close(companion_client, gas)
        [only] = purchases_of(gas)
        assert companion_client.delete(
            f"/transactions/{gas.id}/entries/{only.ref}?host=tp",
        ).status_code == 200
        db.session.expire_all()

        refused = _press(companion_client, gas)
        assert refused.status_code == 400
        said = refused.get_data(as_text=True)
        assert said.count("Nothing is spent in Gas, so only the account owner can") == 2
        assert f"/transactions/{gas.id}/entries" in said

        assert companion_client.post(f"/transactions/{gas.id}/entries?host=tp", data={
            "amount": "12.35", "description": "Shell",
        }).status_code == 200
        db.session.expire_all()
        assert _press(companion_client, gas).status_code == 200
        assert _is(gas, StatusEnum.PROJECTED)

    def test_what_the_owners_own_undo_refuses_is_said_without_his_reason(
        self, companion_client, seed_user, now, monkeypatch,
    ):
        """Its sentences name the owner's accounts and tell them what to do.

        The refusal is stood in for: no envelope a companion closes was found that
        reaches one, and the card and the door must hold if one does.
        """
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        monkeypatch.setattr(
            "app.services.transaction_service._reopen.undo_refusal",
            lambda row: "SAVINGS OPENED JAN 2",
        )

        answer = _press(companion_client, gas)

        assert answer.status_code == 400
        said = answer.get_data(as_text=True)
        assert "Only the account owner can reopen Gas." in said
        assert "SAVINGS" not in said
        assert _is(gas, StatusEnum.DONE)


class TestWhoMayPress:
    """The companion of the owner whose row it is, on a row they can see, once."""

    def test_the_owner_is_answered_not_found(self, auth_client, seed_user, now):
        """The owner's undo is another door: this one is no door of theirs."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        paid(gas)
        db.session.commit()
        assert _press(auth_client, gas).status_code == 404
        assert _is(gas, StatusEnum.DONE)

    def test_a_row_they_cannot_see_is_not_found(self, companion_client, seed_user, now):
        """Hidden from the companion: 404, and it stays paid."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        paid(gas)
        gas.template.companion_visible = False
        db.session.commit()
        assert _press(companion_client, gas).status_code == 404
        assert _is(gas, StatusEnum.DONE)

    def test_a_page_out_of_date_undoes_nothing(self, companion_client, seed_user, now):
        """Drawn at an older version: 409, told so, and the envelope stays closed."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        answer = _press(companion_client, gas, version_id=gas.version_id - 1)
        assert answer.status_code == 409
        assert "Gas was changed somewhere else" in answer.get_data(as_text=True)
        assert _is(gas, StatusEnum.DONE)

    def test_a_press_naming_no_version_is_refused(self, companion_client, seed_user, now):
        """No page posts one without it: 422, and nothing changes."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        assert companion_client.post(f"/transactions/{gas.id}/reopen", data={}).status_code == 422
        assert _is(gas, StatusEnum.DONE)

    def test_a_second_press_finds_nothing_to_undo(self, companion_client, seed_user, now):
        """Pressed again at the version it is at now: refused, and it stays open."""
        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        assert _press(companion_client, gas).status_code == 200
        db.session.expire_all()
        assert _press(companion_client, gas).status_code == 400
        assert _is(gas, StatusEnum.PROJECTED)

    def test_a_save_that_lands_in_between_undoes_nothing(
        self, companion_client, seed_user, now, monkeypatch,
    ):
        """The version-pinned UPDATE refuses it: 409 in the same words, said once."""
        def _beaten(txn, _money):
            raise StaleDataError(f"row {txn.id} moved")

        gas = gas_with(seed_user, BOUGHT, period=now)
        _close(companion_client, gas)
        monkeypatch.setattr(transaction_service, "reopen_for_a_companion", _beaten)

        answer = _press(companion_client, gas)

        assert answer.status_code == 409
        assert answer.get_data(as_text=True).count("Gas was changed somewhere else") == 1
        assert _is(gas, StatusEnum.DONE)

    def test_a_deleted_envelope_is_said_to_be(
        self, companion_client, auth_client, seed_user, now,
    ):
        """The card itself says so, where the grid's cell would say only "Deleted"."""
        gas = gas_with(seed_user, period=now)
        _close(companion_client, gas)
        page = companion_client.get("/companion/").get_data(as_text=True)
        form = page[page.index(f'hx-post="/transactions/{gas.id}/reopen"'):]
        posted = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
        assert auth_client.delete(
            f"/transactions/{gas.id}", query_string=dialog_delete_values(auth_client, gas.id),
        ).status_code == 200

        answer = companion_client.post(f"/transactions/{gas.id}/reopen", data=posted)

        assert answer.status_code == 404
        said = answer.get_data(as_text=True)
        assert f'id="card-tp-{gas.id}"' in said
        assert "This transaction no longer exists.  Reload the page." in said
