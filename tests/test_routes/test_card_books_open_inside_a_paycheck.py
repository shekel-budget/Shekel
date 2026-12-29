"""
Shekel Budget App -- a card whose books open inside a paycheck keeps that paycheck's row

Plan step **credit_card:CC-6**, its task#4849 (finding#4848; **ruling#4879**
and **ruling#4880**, over ruling#4836 and ruling#4837).  A repeating row on a card is due the later
of its repeat's day and the day it came onto the card, and the books compare the day the row
is due (ruling R-PC86).  The walk that decides which occurrences the books drop read the
repeat's day alone, so a card added on any day but a payday lost the row of the paycheck it
was added in, or refused the bill moved onto it.

**The failing control.**  Before this task the $100.00 bill set up on Jan 22 got its first row
on Jan 30, the card read $0.00 owed until then and Jan 30 paid nothing; moved from checking,
the save was refused as "due 2026-01-16", a day the row would not have had.

**The money unless a case says otherwise.**  Paydays are Jan 2, Jan 16, Jan 30 and Feb 13.
The card's books open Jan 20 at $0.00, today is Jan 22, and a bill is $100.00.  Every save
posts each control its form renders (``_post``); an edit on a later day signs in again.
"""

import html
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine
from app.services.balance_at import (
    BalanceContext,
    CardRowMemo,
    definition_card_days,
)
from app.services.generation_schedule import GenerationSchedule
from app.services.planned_rows_books import first_row_an_opening_strands
from app.services.recurring_definition import read_definition
from app.utils.by_day import ByDay
from app.utils.dates import display_today
from tests._card_payments import checking_and_card, payday_payoff, payment_price
from tests._held_clock import held_at, signed_in_on
from tests._statement_forms import form_fields
from tests._test_helpers import (
    cadence_payload,
    create_account_of_type,
    create_savings_account,
    restate_account_opening,
    leftover_answer_for,
)
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _dates,
    _edit,
    _post,
    _repeating,
    _send,
    _set_up,
    _EVERY_MONTH,
    _EVERY_PAYCHECK,
)

_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_25 = date(2026, 1, 25)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)

_OR_TOMORROW = "or move it tomorrow"


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck."""
    with held_at(_JAN_22):
        yield


def _card_opened(seed_user, day, name="Visa"):
    """A card at $0.00 whose books open on *day*, committed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", name,
        anchor_balance=Decimal("0.00"), observed_on=day,
    )
    restate_account_opening(db.session, card, day)
    db.session.commit()
    return card


@pytest.fixture(name="the_card")
def _the_card(request):
    """The Visa, its books opening Jan 20, four days into Jan 16's paycheck."""
    request.getfixturevalue("on_jan_22")
    seed_user = request.getfixturevalue("seed_user")
    request.getfixturevalue("seed_periods")
    return _card_opened(seed_user, _JAN_20)


def _door(definition):
    """The route *definition*'s edit form posts to."""
    kind = "transfers" if isinstance(definition, TransferTemplate) else "templates"
    return f"/{kind}/{definition.id}"


def _refused(client, definition, **typed):
    """Save *definition*'s edit form with *typed* over it; return the refusal it lands on."""
    door = _door(definition)
    response = _post(client, f"{door}/edit", door, **typed)
    assert response.status_code == 302, response.data[:600]
    page = html.unescape(client.get(response.headers["Location"]).data.decode())
    assert "This change cannot be saved" in page
    sentence = page.split("This change cannot be saved", 1)[1].split("</div>", 1)[0]
    db.session.expire_all()
    return " ".join(sentence.split())


def _savings(seed_user):
    """A savings account whose books open before every row here, committed."""
    savings = create_savings_account(
        seed_user, db.session, "Savings", Decimal("500.00"), observed_on=_JAN_2,
    )
    db.session.commit()
    return savings


def _restated_by_its_form(client, account, opened_on):
    """Post *account*'s books-opening card as rendered, opening on *opened_on*."""
    door = f"/accounts/{account.id}/opening"
    page = client.get(f"/accounts/{account.id}/edit").data.decode()
    posted = MultiDict(form_fields(page, door))
    posted["opened_on"] = opened_on.isoformat()
    response = client.post(door, data=posted, follow_redirects=True)
    db.session.expire_all()
    return html.unescape(response.data.decode())


class TestABillOnTheCard:
    """A $100.00 bill, its paycheck the one the books open inside."""

    def test_set_up_it_is_due_today_and_the_next_payday_pays_it(
        self, the_card, auth_client, seed_user,
    ):
        """Due Jan 22: $100.00 owed from then, and Jan 30 pays it.

        Checking: $1,000.00 - $100.00 on Jan 30 = $900.00.  Jan 30's own bill leaves the
        card owing $100.00 that day.
        """
        payoff = payday_payoff(seed_user, the_card)
        db.session.commit()
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_21)[1] == Decimal("0.00")
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_22)[1] == Decimal("-100.00")
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_29)[1] == Decimal("-100.00")
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("100.00")
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_30) == (
            Decimal("900.00"), Decimal("-100.00"),
        )

    def test_moved_from_checking_it_is_saved_and_due_today(
        self, the_card, auth_client, seed_user,
    ):
        """Due Jan 16 on checking, moved Jan 22: due Jan 22 on the card, $100.00 owed."""
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        assert _dates(bill)[0] == (_JAN_16, None)

        _edit(auth_client, bill, account_id=str(the_card.id))

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_29)[1] == Decimal("-100.00")

    @pytest.mark.parametrize("typed", [
        {"name": "Streaming HD"}, {"amount": "120.00"},
    ], ids=["renamed", "repriced"])
    @pytest.mark.parametrize("moved", [False, True], ids=["set up", "moved"])
    def test_a_later_edit_neither_refuses_nor_deletes_it(
        self, the_card, auth_client, seed_user, moved, typed,
    ):
        """Edited on Jan 25 it is still due Jan 22: the walk reads the day the row saved."""
        start = seed_user["account"] if moved else the_card
        bill = _set_up(auth_client, seed_user, start, _EVERY_PAYCHECK)
        if moved:
            _edit(auth_client, bill, account_id=str(the_card.id))

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, bill, **typed)

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

    @pytest.mark.usefixtures("on_jan_22", "seed_periods")
    def test_the_books_opening_on_the_payday_itself_are_no_different(self, auth_client, seed_user):
        """Opened Jan 16, the day the repeat names: the row due Jan 22 outlives an edit."""
        card = _card_opened(seed_user, _JAN_16)
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        assert _dates(bill)[0] == (_JAN_22, _JAN_22)

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, bill, name="Streaming HD")

        assert _dates(bill)[0] == (_JAN_22, _JAN_22)

    def test_marked_paid_it_can_be_set_back(self, the_card, auth_client, seed_user):
        """Paid, then back to Projected: due Jan 22 is after the books open."""
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        row_id = db.session.query(Transaction.id).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).scalar()
        assert auth_client.post(f"/transactions/{row_id}/mark-done").status_code == 200

        back = auth_client.patch(f"/transactions/{row_id}", data={
            "status_id": str(ref_cache.status_id(StatusEnum.PROJECTED)),
        })

        assert back.status_code == 200, back.data[:400]
        db.session.expire_all()
        row = db.session.get(Transaction, row_id)
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert row.due_date == _JAN_22

    def test_archived_then_unarchived_it_comes_back(
        self, the_card, auth_client, seed_user,
    ):
        """The unarchive restores the Jan 22 row rather than leaving it deleted."""
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        auth_client.post(f"/templates/{bill.id}/archive")
        assert not _dates(bill)

        with signed_in_on(auth_client, _JAN_25):
            auth_client.post(f"/templates/{bill.id}/unarchive")

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

    @pytest.mark.usefixtures("the_card")
    def test_a_bill_still_on_checking_is_unchanged(self, auth_client, seed_user):
        """Off the card the row keeps its repeat's day and saves none."""
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)

        assert _dates(bill)[:2] == [(_JAN_16, None), (_JAN_30, None)]

    def test_an_envelope_is_unchanged(self, the_card, auth_client, seed_user):
        """Its paycheck ends Jan 29, after the books open, so it was kept all along."""
        bill = _set_up(
            auth_client, seed_user, the_card, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )

        assert _dates(bill)[:2] == [(_JAN_16, None), (_JAN_30, None)]

    def test_the_cards_own_payment_is_unchanged(self, the_card, seed_user):
        """The worked-out payment's row for Jan 16 stays below the books: none is made."""
        payoff = payday_payoff(seed_user, the_card)
        db.session.commit()

        assert _dates(payoff)[0] == (_JAN_30, None)


class TestAChargeTheOpeningAlreadyHolds:
    """No pass may make a row for a charge inside the balance the card opened at."""

    def test_a_start_typed_before_the_books_makes_no_row_and_neither_does_a_rename(
        self, the_card, auth_client, seed_user,
    ):
        """"Starts on" Jan 18, the books opening Jan 20: that charge is in the $0.00.

        A rename on Jan 25 adds nothing: the bill named Jan 16's paycheck before the edit.
        Read as a row the rename adds, it would be due Jan 25 and the card would owe
        $100.00 a second time.
        """
        bill = _set_up(
            auth_client, seed_user, the_card, _EVERY_PAYCHECK,
            starts_on=_JAN_18.isoformat(),
        )
        assert _dates(bill)[0][0] == _JAN_30

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, bill, name="Streaming HD")

        assert _dates(bill)[0][0] == _JAN_30
        assert checking_and_card(seed_user, the_card, _JAN_25, _JAN_29)[1] == Decimal("0.00")

    def test_an_edit_reaching_back_adds_the_current_paychecks_row_alone(
        self, the_card, auth_client, seed_user,
    ):
        """Monthly from Jan 5, made every paycheck from Jan 22, that day, "effective from" Jan 1.

        The date is stated, since left alone the new schedule starts after January
        (**ruling#5684**).

        Jan 2's paycheck ended Jan 15, before the edit, so its charge keeps its repeat's
        day and the opening holds it; Jan 16's is due Jan 22.  Both dated Jan 22 would owe
        $200.00 for one $100.00 charge.
        """
        bill = _set_up(
            auth_client, seed_user, the_card, _EVERY_MONTH, starts_on=_JAN_5.isoformat(),
        )

        _edit(
            auth_client, bill, effective_from=date(2026, 1, 1).isoformat(),
            starts_on=_JAN_22.isoformat(), **_repeating(_EVERY_PAYCHECK),
        )

        assert [due for due, _ in _dates(bill)[:2]] == [_JAN_22, _JAN_30]
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_29)[1] == Decimal("-100.00")

    def test_a_paycheck_ending_on_the_day_of_the_edit_is_not_yet_over(
        self, the_card, auth_client, seed_user,
    ):
        """The same edit on Jan 29, the last day of Jan 16's paycheck: due Jan 29.

        A day later that paycheck is over and the opening holds its charge.
        """
        bill = _set_up(
            auth_client, seed_user, the_card, _EVERY_MONTH, starts_on=_JAN_5.isoformat(),
        )

        with signed_in_on(auth_client, _JAN_29):
            _edit(
                auth_client, bill, effective_from=date(2026, 1, 1).isoformat(),
                starts_on=_JAN_29.isoformat(), **_repeating(_EVERY_PAYCHECK),
            )

        assert [due for due, _ in _dates(bill)[:2]] == [_JAN_29, _JAN_30]

    def test_a_paycheck_recorded_late_gets_no_row(
        self, the_card, auth_client, seed_user, seed_periods,
    ):
        """Its row gone, Jan 16's paycheck filled on Jan 25 by a pass that is no save: none."""
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).delete()
        db.session.commit()

        with held_at(_JAN_25):
            filled = recurrence_engine.generate_for_template(
                bill,
                GenerationSchedule.for_period_ids(
                    BalanceContext.build(bill.user_id), (seed_periods[1].id,),
                ),
                seed_user["scenario"].id,
            )

        assert not filled

    def test_no_screen_names_an_occurrence_no_row_answers(
        self, the_card, auth_client, seed_user,
    ):
        """A read of the bill names Jan 16's occurrence while its row stands, not after."""
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)

        def _first_named():
            ctx = BalanceContext.build(bill.user_id)
            return read_definition(bill, ctx).placements[0].occurrence

        assert _first_named() == _JAN_16
        db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).delete()
        db.session.commit()
        assert _first_named() == _JAN_30


class TestTheBooksOpenToday:
    """ruling#4879: the day the books open stays inside them."""

    @pytest.fixture(name="opened_today")
    def _opened_today(self, request):
        """The Visa, its books opening Jan 22, which is today."""
        request.getfixturevalue("on_jan_22")
        seed_user = request.getfixturevalue("seed_user")
        request.getfixturevalue("seed_periods")
        return _card_opened(seed_user, _JAN_22)

    def test_a_bill_set_up_starts_with_the_next_paycheck(
        self, opened_today, auth_client, seed_user,
    ):
        """No row for this paycheck, and a rename on Jan 25 adds none."""
        bill = _set_up(auth_client, seed_user, opened_today, _EVERY_PAYCHECK)
        assert _dates(bill)[0][0] == _JAN_30

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, bill, name="Streaming HD")
        assert _dates(bill)[0][0] == _JAN_30

    def test_a_move_is_refused_by_the_day_it_would_have_and_tomorrow_it_saves(
        self, opened_today, auth_client, seed_user,
    ):
        """Refused naming Jan 22, with "or move it tomorrow"; on Jan 23 it is due Jan 23."""
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)

        refusal = _refused(auth_client, bill, account_id=str(opened_today.id))

        assert "due 2026-01-22" in refusal
        assert "Visa's books open 2026-01-22" in refusal
        assert refusal.endswith(
            "Mark it paid or cancel it first, then make the change, or move it tomorrow."
        )
        assert _dates(bill)[0] == (_JAN_16, None)

        jan_23 = date(2026, 1, 23)
        with signed_in_on(auth_client, jan_23):
            _edit(auth_client, bill, account_id=str(opened_today.id))
        assert _dates(bill)[0] == (jan_23, jan_23)

    def test_a_row_priced_by_hand_is_refused_the_same_way(
        self, opened_today, auth_client, seed_user,
    ):
        """No pass rewrites it, so only the walk refuses it: the same day and remedy."""
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        row = db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).one()
        row.is_override = True
        db.session.commit()

        refusal = _refused(auth_client, bill, account_id=str(opened_today.id))

        assert "due 2026-01-22" in refusal
        assert refusal.endswith(_OR_TOMORROW + ".")

    @pytest.mark.usefixtures("opened_today")
    def test_a_refusal_tomorrow_would_not_lift_says_nothing_of_it(self, auth_client, seed_user):
        """Moved to a savings account opened today, the row is due Jan 16 on any day."""
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("500.00"), observed_on=_JAN_22,
        )
        restate_account_opening(db.session, savings, _JAN_22)
        db.session.commit()
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)

        refusal = _refused(auth_client, bill, account_id=str(savings.id))

        assert "due 2026-01-16" in refusal
        assert _OR_TOMORROW not in refusal

    def test_a_row_stuck_on_a_third_account_is_not_promised_tomorrow(
        self, opened_today, auth_client, seed_user,
    ):
        """Jan 16's row was moved by hand to savings, whose books now open Jan 18.

        The move to the card leaves it there, due Jan 16 inside those books today and
        tomorrow alike, so the refusal names it and offers no other day.
        """
        savings = _savings(seed_user)
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        row = db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).one()
        row.account_id, row.is_override = savings.id, True
        restate_account_opening(db.session, savings, _JAN_18)
        db.session.commit()

        refusal = _refused(auth_client, bill, account_id=str(opened_today.id))

        assert "due 2026-01-16" in refusal
        assert "Savings's books open 2026-01-18" in refusal
        assert _OR_TOMORROW not in refusal

    def test_an_envelope_unticked_is_no_move(
        self, opened_today, auth_client, seed_user,
    ):
        """Unticked today it would be due today and is refused, but nothing is moving."""
        bill = _set_up(
            auth_client, seed_user, opened_today, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )
        assert _dates(bill)[0] == (_JAN_16, None)

        refusal = _refused(auth_client, bill, leftover_answer_id=leftover_answer_for())

        assert "due 2026-01-22" in refusal
        assert _OR_TOMORROW not in refusal

    @pytest.mark.usefixtures("on_jan_22", "seed_periods")
    def test_an_envelope_moved_on_its_paychecks_last_day_is_not_promised_tomorrow(
        self, auth_client, seed_user,
    ):
        """Jan 29, when the card opens and Jan 16's paycheck ends: refused, no other day.

        Books compare an envelope by its paycheck's last day, Jan 29 today and Jan 29
        tomorrow, where a bill would be dated the day it came on.  The two days are one
        here, which is what offered it "tomorrow" (step#6530).
        """
        envelope = _set_up(
            auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )

        with signed_in_on(auth_client, _JAN_29):
            card = _card_opened(seed_user, _JAN_29)
            refusal = _refused(auth_client, envelope, account_id=str(card.id))

        assert "projected in the paycheck ending 2026-01-29" in refusal
        assert _OR_TOMORROW not in refusal


class TestTheOpeningIsRestated:
    """The books-opening door, over a row the card dated Jan 22."""

    @pytest.mark.parametrize("build", ["bill", "transfer"])
    def test_to_the_day_before_the_row_and_no_later(
        self, the_card, auth_client, seed_user, build,
    ):
        """Jan 21 strands nothing; Jan 22 strands the row, named by its own day."""
        make = _set_up if build == "bill" else _send
        make(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        calendar = BalanceContext.build(seed_user["user"].id).calendar()

        assert first_row_an_opening_strands(
            the_card.id, _JAN_21, calendar, display_today(),
        ) is None
        stranded = first_row_an_opening_strands(
            the_card.id, _JAN_22, calendar, display_today(),
        )
        assert stranded is not None
        assert stranded.compared.day == _JAN_22

    @pytest.mark.usefixtures("on_jan_22", "seed_periods")
    def test_the_door_takes_jan_21_and_refuses_jan_22_by_the_rows_own_day(
        self, auth_client, seed_user,
    ):
        """Through the card's own form.  Its balance was first typed Jan 22.

        Books may not open after the first balance typed, so a card typed on the day
        they open could take neither day and would not reach the rule under test.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("0.00"), observed_on=_JAN_22,
        )
        restate_account_opening(db.session, card, _JAN_20)
        db.session.commit()
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)

        assert "Books restated" in _restated_by_its_form(auth_client, card, _JAN_21)
        assert _dates(bill)[0] == (_JAN_22, _JAN_22)

        refused = _restated_by_its_form(auth_client, card, _JAN_22)
        assert "Books restated" not in refused
        assert '"Streaming" is still projected and due 2026-01-22' in refused


class TestTheFormsPreview:
    """The live preview lists what saving would make (``resolved_submission``)."""

    @pytest.mark.parametrize("starts_on, listed", [
        (_JAN_22, True), (_JAN_18, False),
    ], ids=["started today", "started before the books"])
    def test_the_paycheck_the_books_open_inside_is_listed_when_saving_fills_it(
        self, the_card, auth_client, seed_user, starts_on, listed,
    ):
        """Started Jan 22, Jan 16's paycheck gets a row; started Jan 18 the opening holds it.

        The save is made beside the preview, so the two are held to one answer.
        """
        preview = auth_client.get("/templates/preview-recurrence", query_string={
            **cadence_payload(unit=RecurrenceUnitEnum.PERIOD, starts_on=starts_on),
            "account_id": the_card.id,
        }).data.decode()
        bill = _set_up(
            auth_client, seed_user, the_card, _EVERY_PAYCHECK,
            starts_on=starts_on.isoformat(),
        )

        assert ("Jan 16, 2026" in preview) is listed, preview
        assert "Jan 30, 2026" in preview
        assert (_dates(bill)[0][0] < _JAN_30) is listed


class TestWhichRowSpeaksForAnOccurrence:
    """``balance_at.definition_card_days``: one day per place, one read per card."""

    def test_a_live_row_speaks_over_a_deleted_one(
        self, the_card, auth_client, seed_user,
    ):
        """Jan 16's live row came on Jan 22; a deleted copy made after it says Jan 16."""
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        live = db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).one()
        copied = {
            column.key: getattr(live, column.key)
            for column in db.inspect(Transaction).column_attrs
            if column.key not in ("id", "version_id", "created_at", "updated_at")
        }
        db.session.add(Transaction(**{
            **copied, "is_deleted": True, "stated_due_date": _JAN_16, "on_card_from": _JAN_16,
        }))
        db.session.commit()

        days = definition_card_days(bill, ByDay(_JAN_20), CardRowMemo()).newest

        assert days.answered == ((live.place_in_line, _JAN_22),)

    def test_two_live_rows_on_one_date_each_speak_for_their_own_place(
        self, the_card, auth_client, seed_user,
    ):
        """A change of dates can leave two on Jan 16; each came on when it did.

        The one a change left on its own day is another place's, on the card since Jan
        18.  Read by the date alone, one of the two would answer for both.
        """
        bill = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        live = db.session.query(Transaction).filter_by(
            template_id=bill.id, occurs_on=_JAN_16,
        ).one()
        later = db.session.query(Transaction).filter_by(
            template_id=bill.id, place_in_line=live.place_in_line + 1,
        ).one()
        later.occurs_on, later.on_card_from = _JAN_16, date(2026, 1, 18)
        db.session.commit()

        days = definition_card_days(bill, ByDay(_JAN_20), CardRowMemo()).newest

        assert dict(days.answered) == {
            live.place_in_line: _JAN_22, later.place_in_line: date(2026, 1, 18),
        }

    def test_two_bills_on_one_card_cost_one_read_of_its_rows(
        self, the_card, auth_client, seed_user,
    ):
        """The second bill is answered from the read the first one made."""
        first = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        _edit(auth_client, first, name="Music")
        second = _set_up(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        memo = CardRowMemo()

        days = [
            definition_card_days(bill, ByDay(_JAN_20), memo).newest
            for bill in (first, second)
        ]

        assert [[came_on for _answers, came_on in day.answered] for day in days] == (
            [[_JAN_22]] * 2
        )
        assert len(memo.rows) == 1
        assert set(next(iter(memo.rows.values()))) == {first.id, second.id}


class TestAStandingTransferIntoTheCard:
    """$200.00 from checking to the card: the same walk, the transfer engine's rows."""

    def test_set_up_it_is_due_today(self, the_card, auth_client, seed_user):
        """Due Jan 22, so the card holds $200.00 from then."""
        extra = _send(auth_client, seed_user, the_card, _EVERY_PAYCHECK)

        assert _dates(extra)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
        assert checking_and_card(seed_user, the_card, _JAN_22, _JAN_29)[1] == Decimal("200.00")

    def test_sent_there_by_an_edit_it_is_saved_and_a_rename_leaves_it(
        self, the_card, auth_client, seed_user,
    ):
        """Into savings it is due Jan 16; into the card Jan 22, and Jan 25's rename keeps it."""
        extra = _send(auth_client, seed_user, _savings(seed_user), _EVERY_PAYCHECK)
        assert _dates(extra)[0] == (_JAN_16, None)

        _edit(auth_client, extra, to_account_id=str(the_card.id))
        assert _dates(extra)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, extra, name="Extra to the Visa")
        assert _dates(extra)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

    def test_a_start_typed_before_the_books_makes_no_row_and_neither_does_a_rename(
        self, the_card, auth_client, seed_user,
    ):
        """"Starts on" Jan 18: the opening holds that payment, before and after the rename."""
        extra = _send(
            auth_client, seed_user, the_card, _EVERY_PAYCHECK,
            starts_on=_JAN_18.isoformat(),
        )
        assert _dates(extra)[0][0] == _JAN_30

        with signed_in_on(auth_client, _JAN_25):
            _edit(auth_client, extra, name="Extra to the Visa")
        assert _dates(extra)[0][0] == _JAN_30

    def test_archived_then_unarchived_it_comes_back(
        self, the_card, auth_client, seed_user,
    ):
        """The unarchive's scope and its maintain pass both read the day the row saved."""
        extra = _send(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        auth_client.post(f"/transfers/{extra.id}/archive")
        assert not _dates(extra)

        with signed_in_on(auth_client, _JAN_25):
            auth_client.post(f"/transfers/{extra.id}/unarchive")

        assert _dates(extra)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

    def test_marked_paid_it_can_be_set_back(self, the_card, auth_client, seed_user):
        """Paid, then back to Projected, still due Jan 22."""
        extra = _send(auth_client, seed_user, the_card, _EVERY_PAYCHECK)
        transfer_id = db.session.query(Transfer.id).filter_by(
            transfer_template_id=extra.id, occurs_on=_JAN_16,
        ).scalar()
        paid = auth_client.post(f"/transfers/instance/{transfer_id}/mark-done")
        assert paid.status_code == 200, paid.data[:400]

        back = auth_client.patch(f"/transfers/instance/{transfer_id}", data={
            "status_id": str(ref_cache.status_id(StatusEnum.PROJECTED)),
        })

        assert back.status_code == 200, back.data[:400]
        db.session.expire_all()
        row = db.session.get(Transfer, transfer_id)
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert row.due_date == _JAN_22

    @pytest.mark.usefixtures("on_jan_22", "seed_periods")
    def test_sent_there_the_day_the_books_open_it_is_refused_until_tomorrow(
        self, auth_client, seed_user,
    ):
        """ruling#4879, at the transfer door."""
        card = _card_opened(seed_user, _JAN_22)
        extra = _send(auth_client, seed_user, _savings(seed_user), _EVERY_PAYCHECK)

        refusal = _refused(auth_client, extra, to_account_id=str(card.id))

        assert "due 2026-01-22" in refusal
        assert refusal.endswith(_OR_TOMORROW + ".")
