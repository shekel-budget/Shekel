"""
Shekel Budget App -- the card's page switches its one payment

Plan step **credit_card:CC-6**, its task#2679 (**ruling#2888**,
**ruling#2889**, **ruling#2669**): every card is made with payoff rows, everything
on the card each payday, and its page switches that one payment to a payment
scheduled with the card company, the statement balance, the minimum or
everything on the card on each statement's due date, and back.  Pinned
through what the page posts:

* a switch rewrites the mode and the repeat, and the rows follow from today's
  paycheck: payday rows retire and each due date gets a row, priced by the new
  amount; and back again, the paycheck's passed payday placed now;
* a change of amount alone moves no row;
* a first date that has its payment already is not planned again: the next one is;
* a payment the owner typed over on a date the switch takes away is asked about
  first, and asking saves nothing; "keep" leaves it and the next due date pays
  what is left, "move" drops it; one on a date both repeats name is not asked;
* the refusals: a dormant card cannot be scheduled, an archived card's payment
  cannot change, a card with no payment, another owner's card and a checking
  account are 404, and a token the page does not post is refused;
* the card's page says which payment the card has and offers the others.

**The calendar** is ``seed_periods``': ten paychecks from Fri Jan 2 2026,
paydays Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24
and May 8, the last ending May 21.  **The card** closes on the 5th and falls due
on the 27th from Dec 1 2025, so inside the horizon it falls due Jan 27, Feb 27,
Mar 27 and Apr 27; its $0.00 owed is observed Jan 2, so its books open Jan 1,
before every row.  **$800 goes on
it Jan 3.**  **Today is held at Jan 8**, inside the Jan 2 paycheck.
"""

from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.card_payment_settings import CardPaymentSettings
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import card_payoff
from app.services.balance_at import BalanceContext, balance_at
from app.services.card_terms import set_terms
from app.services.recurrence import recurrence_spec
from tests._test_helpers import create_account_of_type, freeze_today
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _DUE_ON_20_FORM,
    _deleted,
    _figure,
    _live_dates,
    _row_on,
    _typed_over,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_repeating_row_moved import _bill, _save
from tests.test_services.test_card_payment_price import _spend, _works_out
from tests.test_services.test_due_date_repeat_read_pass import (
    _DUE_ON_27,
    _TERMS_FROM,
    _terms,
)

#: Today, for every request and pass here but one class's: inside the Jan 2 paycheck.
_TODAY = date(2026, 1, 8)

#: The paydays inside the horizon.
_PAYDAYS = [
    date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13),
    date(2026, 2, 27), date(2026, 3, 13), date(2026, 3, 27), date(2026, 4, 10),
    date(2026, 4, 24), date(2026, 5, 8),
]


@pytest.fixture(name="today")
def _today():
    """The day every request and pass here is held at; a class may restate it."""
    return _TODAY


@pytest.fixture(autouse=True)
def _frozen(monkeypatch, today):
    """Hold every clock the door and its passes read at *today*."""
    freeze_today(monkeypatch, today)


def _dormant_card(seed_user):
    """A Credit Card owing nothing on Jan 2, its books open Jan 1, no terms, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
    )
    db.session.flush()
    return card


def _card(seed_user):
    """:func:`_dormant_card`, closing on the 5th and due on the 27th, flushed."""
    card = _dormant_card(seed_user)
    set_terms(card.id, card.user_id, _TERMS_FROM, _terms(27, 22))
    db.session.flush()
    return card


def _with_its_payoff(seed_user, seed_periods, card):
    """*card*'s payoff rows each payday, and $800 on it Jan 3; the payment.

    Built as :func:`app.services.card_payoff.make_payoff` builds it: the
    whole balance worked out, each payday, no figure stored.
    """
    template = _works_out(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    _spend(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return template


def _switch(auth_client, card, token):
    """POST the card's payment form naming *token*, the redirect not followed."""
    return auth_client.post(
        f"/accounts/{card.id}/card/payment", data={"payment": token},
    )


def _paid_on(auth_client, template, day):
    """Press Paid on *template*'s payment on *day*; its id."""
    row = _row_on(template, day)
    _pay(auth_client, row)
    return row.id


class _ChooserForm(HTMLParser):
    """What the chooser page's form posts: its hidden inputs and checked radios.

    A browser sends exactly these, so a test posting them cannot pass on a
    payload the page does not emit.
    """

    def __init__(self):
        """Start with nothing read."""
        super().__init__()
        self.action = None
        self.fields = {}
        self.radio_names = set()

    def handle_starttag(self, tag, attrs):
        """Record the form's action, each hidden input and each checked radio."""
        named = dict(attrs)
        if tag == "form" and named.get("method") == "POST" and "action" in named:
            self.action = named["action"]
        if tag != "input":
            return
        if named.get("type") == "radio":
            self.radio_names.add(named["name"])
        if named.get("type") == "hidden" or (
            named.get("type") == "radio" and "checked" in named
        ):
            self.fields[named["name"]] = named.get("value", "")


def _read_chooser(response):
    """Parse the chooser page in *response*."""
    assert response.status_code == 200
    page = _ChooserForm()
    page.feed(response.data.decode())
    return page


def _apply(auth_client, page, decisions=None):
    """Post the chooser's form as the browser would, with *decisions* picked."""
    return auth_client.post(page.action, data={**page.fields, **(decisions or {})})


def _payment_of(template):
    """*template*'s ``(mode, unit, the day its repeat starts)`` as stored, read fresh."""
    db.session.expire_all()
    template = db.session.get(TransferTemplate, template.id)
    spec = recurrence_spec(template.recurrence_rule)
    return (
        ref_cache.card_payment_mode_member(template.card_payment_settings.mode_id),
        spec.unit,
        spec.stated_day,
    )


def _price_on(template, day, seed_user):
    """What the row of *template* answering *day* is worth."""
    return _figure(_row_on(template, day).id, seed_user)


class TestTheSwitch:
    """The mode and the repeat change, and the rows follow from today's paycheck."""

    def test_the_statement_balance_is_paid_on_each_due_date(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Payday rows give way to one row per due date, priced at its statement.

        The repeat covers from Jan 2, the first day of the paycheck holding
        today (ruling#2669), so every unpaid payday row from it on retires,
        Jan 2's included.  Jan 27 pays the statement closing Jan 5, valued at
        the end of Jan 5: the $800 bought Jan 3, so $800.00.  Feb 27 pays the
        statement closing Feb 5, which holds that $800 payment, assumed on
        time (ruling#2889): $800.00 - $800.00 = $0.00.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            assert _live_dates(template) == _PAYDAYS

            resp = _switch(auth_client, card, "statement")

            assert resp.status_code == 302
            assert _flashes(auth_client) == ["Visa's payment is saved."]
            assert _payment_of(template) == (
                CardPaymentModeEnum.STATEMENT_BALANCE,
                RecurrenceUnitEnum.DUE_DATE,
                date(2026, 1, 2),
            )
            assert _live_dates(template) == _DUE_ON_27
            assert _price_on(template, date(2026, 1, 27), seed_user) == Decimal("800.00")
            assert _price_on(template, date(2026, 2, 27), seed_user) == Decimal("0.00")

    def test_back_to_payoff_rows_pays_each_payday_again(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Switched back, each payday has its row again, Jan 2's placed now.

        The repeat starts on today, which it moves onto the payday of the
        paycheck holding it, Jan 2 (ruling#2669).  Jan 2 pays what the card
        owed at the end of Jan 1, $0.00; Jan 16 what it owed at the end of
        Jan 15, the $800 bought Jan 3: $800.00.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _switch(auth_client, card, "statement")

            resp = _switch(auth_client, card, "payoff")

            assert resp.status_code == 302
            assert _payment_of(template) == (
                CardPaymentModeEnum.CARD_BALANCE,
                RecurrenceUnitEnum.PERIOD,
                date(2026, 1, 2),
            )
            assert _live_dates(template) == _PAYDAYS
            assert _price_on(template, date(2026, 1, 2), seed_user) == Decimal("0.00")
            assert _price_on(template, date(2026, 1, 16), seed_user) == Decimal("800.00")

    def test_a_deleted_first_payment_stays_deleted_there_and_back(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Jan 2's deleted, then statement and back: payoff rows start Jan 2 and owe it no more.

        The application dates a card's payment, so nobody typed Jan 2 (step#5216's Decision
        for its task#6408).
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _deleted(seed_user, template, date(2026, 1, 2))
            _apply(auth_client, _read_chooser(_switch(auth_client, card, "statement")))
            assert _live_dates(template) == _DUE_ON_27

            resp = _switch(auth_client, card, "payoff")

            assert resp.status_code == 302
            assert _payment_of(template)[2] == date(2026, 1, 2)
            assert _live_dates(template) == _PAYDAYS[1:]

    def test_a_change_of_amount_alone_moves_no_row(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Statement balance to minimum: the same rows, the minimum's figure.

        The Jan 5 statement is $800.00, and its minimum is the larger of 2% of
        it ($16.00) and the $25.00 floor: $25.00.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _switch(auth_client, card, "statement")
            ids = {row.id for row in db.session.query(Transfer).filter_by(
                transfer_template_id=template.id, is_deleted=False,
            )}

            _switch(auth_client, card, "minimum")

            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.MINIMUM_PAYMENT, RecurrenceUnitEnum.DUE_DATE,
            )
            assert {row.id for row in db.session.query(Transfer).filter_by(
                transfer_template_id=template.id, is_deleted=False,
            )} == ids
            assert _price_on(template, date(2026, 1, 27), seed_user) == Decimal("25.00")

    def test_the_payment_it_already_has_changes_nothing(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Saving payoff rows on a card paid off each payday says so and writes nothing."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            version = template.version_id

            _switch(auth_client, card, "payoff")

            assert _flashes(auth_client) == ["Visa's payment is already that one."]
            db.session.expire_all()
            assert db.session.get(TransferTemplate, template.id).version_id == version
            assert _live_dates(template) == _PAYDAYS


class TestItStartsInTodaysPaycheck:
    """A date already passed in today's paycheck is placed now (ruling#2669)."""

    @pytest.fixture(name="today")
    def _jan_28(self):
        """Today is Jan 28, in the Jan 16 paycheck, the day after a due date."""
        return date(2026, 1, 28)

    def test_a_due_date_passed_this_paycheck_is_paid_now(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Switched on Jan 28, the Jan 27 statement is paid in the Jan 16 paycheck.

        The repeat covers from Jan 16, the first day of the paycheck holding
        Jan 28, so the statement due Jan 27 is paid now rather than a month
        later: its row is in the Jan 16 paycheck, $800.00, and checking pays it
        before the paycheck ends.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)

            _switch(auth_client, card, "statement")

            assert _payment_of(template)[2] == date(2026, 1, 16)
            row = _row_on(template, date(2026, 1, 27))
            assert row.pay_period_id == seed_periods[1].id
            assert _price_on(template, date(2026, 1, 27), seed_user) == Decimal("800.00")


class TestADayAlreadyPaidIsNotPaidTwice:
    """A new repeat whose first date has its payment already goes on from the next (task#6957).

    The application chose that date, so nobody asked for a second payment on it, and the
    card's page says of a part payment that "the next payday covers the rest".
    """

    @pytest.fixture(name="today")
    def _in_a_paid_paycheck(self, request):
        """The day each case names, inside the paycheck of the payday it pays."""
        return request.param

    @pytest.mark.parametrize("today", [date(2026, 1, 28)], indirect=True)
    def test_there_and_back_leaves_the_rest_to_the_next_payday(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$500 of the $800 is paid on Jan 16, then statement and back on Jan 28.

        Jan 30 pays the other $300.  It was planned for Jan 16 again, so checking showed the
        $300 leaving on a day gone by, two payments on one payday.  Jan 16's is the second of
        its schedule's line throughout.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _typed_over(seed_user, template, date(2026, 1, 16), "500.00")
            paid = _paid_on(auth_client, template, date(2026, 1, 16))
            _switch(auth_client, card, "statement")
            assert _row_on(template, date(2026, 1, 16)).place_in_line == 2

            _switch(auth_client, card, "payoff")

            assert _live_dates(template) == _PAYDAYS
            row = _row_on(template, date(2026, 1, 16))
            assert (row.id, row.place_in_line) == (paid, 2)
            assert _payment_of(template)[2] == date(2026, 1, 16)
            assert _price_on(template, date(2026, 1, 30), seed_user) == Decimal("300.00")

    @pytest.mark.parametrize("today", [date(2026, 3, 2)], indirect=True)
    @pytest.mark.parametrize("then, still_to_come", [
        ("statement", _DUE_ON_27[2:]), ("payoff", _PAYDAYS[5:]),
    ])
    def test_a_payday_that_is_a_due_date_too(
        self, auth_client, seed_user, seed_periods, then, still_to_come,
    ):
        """Feb 27 is both, and paid: switched on Mar 2, the next is due Mar 27, or Mar 13."""
        card = _card(seed_user)
        template = _with_its_payoff(seed_user, seed_periods, card)
        if then == "payoff":
            _switch(auth_client, card, "statement")
        paid = _paid_on(auth_client, template, date(2026, 2, 27))

        _switch(auth_client, card, then)

        assert _row_on(template, date(2026, 2, 27)).id == paid
        assert [day for day in _live_dates(template) if day > date(2026, 2, 27)] == (
            still_to_come
        )

    @pytest.mark.parametrize("today", [date(2026, 1, 28)], indirect=True)
    def test_one_paid_on_another_day_of_the_paycheck_changes_nothing(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Jan 27's statement is paid, then payoff rows: Jan 16 has none yet (ruling#2669).

        Jan 27's was the second of the line, so Jan 16's is the third.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _switch(auth_client, card, "statement")
            _paid_on(auth_client, template, date(2026, 1, 27))

            _switch(auth_client, card, "payoff")

            assert [day for day in _live_dates(template) if day >= date(2026, 1, 16)] == [
                date(2026, 1, 16), date(2026, 1, 27), *_PAYDAYS[2:],
            ]
            assert _row_on(template, date(2026, 1, 16)).place_in_line == 3


class TestATypedOverPaymentIsAskedAbout:
    """A payment the owner typed over on a date the switch takes away is asked about first."""

    def test_asking_saves_nothing(self, app, auth_client, seed_user, seed_periods):
        """The chooser names the change and the row, and the payment stands as it was."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 1, 16))

            resp = _switch(auth_client, card, "statement")

            page = _read_chooser(resp)
            text = " ".join(resp.get_data(as_text=True).split())
            assert "Confirm change of card payment" in text
            assert "You changed how Visa is paid." in text
            assert (
                "Your unpaid payments in this paycheck and later ones move to each "
                "statement&#39;s due date."
            ) in text
            assert "Move to the due date" in text
            assert "not on the schedule" not in text
            assert "stays on its date for the amount you typed, and" in text
            assert "Move: the amount you typed is dropped, and the payment on" in text
            assert "once saved" not in text
            assert page.radio_names == {f"conflict_decision_{typed}"}
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
            )
            assert _live_dates(template) == _PAYDAYS
            assert _figure(typed, seed_user) == Decimal("300.00")

    def test_keep_leaves_it_and_the_due_date_pays_the_rest(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Kept, the $300 stays on Jan 16 and Jan 27 pays what is left.

        The Jan 5 statement is $800.00; the $300 sent Jan 16 is after its
        close and on or before Jan 27, so it is not inside that figure and is
        subtracted (ruling R-CC22): $800.00 - $300.00 = $500.00.  The Feb 5
        statement holds both: $800.00 - $300.00 - $500.00 = $0.00.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 1, 16))
            page = _read_chooser(_switch(auth_client, card, "statement"))

            resp = _apply(auth_client, page, {f"conflict_decision_{typed}": "keep"})

            assert resp.status_code == 302
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.STATEMENT_BALANCE, RecurrenceUnitEnum.DUE_DATE,
            )
            assert _live_dates(template) == sorted([date(2026, 1, 16), *_DUE_ON_27])
            assert _figure(typed, seed_user) == Decimal("300.00")
            assert _price_on(template, date(2026, 1, 27), seed_user) == Decimal("500.00")
            assert _price_on(template, date(2026, 2, 27), seed_user) == Decimal("0.00")

    def test_move_drops_it_and_the_due_date_pays_it_all(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Moved, the $300 is gone, and Jan 27 pays the whole $800.00 statement."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 1, 16))
            page = _read_chooser(_switch(auth_client, card, "statement"))

            _apply(auth_client, page, {f"conflict_decision_{typed}": "use"})

            assert _live_dates(template) == _DUE_ON_27
            assert _price_on(template, date(2026, 1, 27), seed_user) == Decimal("800.00")

    def test_one_on_a_date_both_repeats_name_is_not_asked(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 27 is a payday and a due date: its typed $300 stays and nothing is asked."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 2, 27))

            resp = _switch(auth_client, card, "statement")

            assert resp.status_code == 302
            assert _live_dates(template) == _DUE_ON_27
            assert _row_on(template, date(2026, 2, 27)).id == typed
            assert _figure(typed, seed_user) == Decimal("300.00")

    def test_one_an_earlier_keep_left_off_the_dates_is_not_asked_again(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A typed Jan 16 kept through a switch to due dates is not asked about going back.

        Kept, Jan 16's $300 is in no repeat's line.  Switched on to the minimum, still on
        each due date, and then to payoff rows, it is on no date the due-date repeat
        named, so the switch back moves nothing of it: Jan 16 is a payday again and it is
        that payday's payment, with its $300, and nothing is asked.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 1, 16))
            page = _read_chooser(_switch(auth_client, card, "statement"))
            _apply(auth_client, page, {f"conflict_decision_{typed}": "keep"})
            assert date(2026, 1, 16) in _live_dates(template)

            resp = _switch(auth_client, card, "payoff")

            assert resp.status_code == 302
            assert _live_dates(template) == _PAYDAYS
            assert _figure(typed, seed_user) == Decimal("300.00")

    def test_one_holding_a_note_is_reported_and_not_asked_about(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The typed $300.00 on Jan 16 has a note, which keeps it there whatever is answered.

        "Move" dropped the $300.00 and left the payment on Jan 16 beside Jan 27's.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            typed = _typed_over(seed_user, template, date(2026, 1, 16))
            db.session.get(Transfer, typed).notes = "sent from the bank's page"
            db.session.commit()

            resp = _switch(auth_client, card, "statement")

            assert resp.status_code == 302
            assert any(LEFT_IN_PLACE in message for message in _flashes(auth_client))
            assert _live_dates(template) == sorted([date(2026, 1, 16), *_DUE_ON_27])
            assert _figure(typed, seed_user) == Decimal("300.00")

    def test_a_deleted_one_is_shown_and_offered_no_decision(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The deleted Jan 16 payment is listed as staying deleted, with no radio."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _deleted(seed_user, template, date(2026, 1, 16))

            resp = _switch(auth_client, card, "statement")

            page = _read_chooser(resp)
            assert "Stays deleted" in resp.get_data(as_text=True)
            assert page.radio_names == set()
            _apply(auth_client, page)
            assert _live_dates(template) == _DUE_ON_27


class TestAPaymentTheTermsLeftOnItsOwnDay:
    """It is on no date of its repeat, and is still that repeat's payment."""

    @pytest.fixture(name="today")
    def _jan_22(self):
        """Today is Jan 22, between the corrected due date, Jan 20, and the old one."""
        return date(2026, 1, 22)

    def test_it_is_asked_about(self, app, auth_client, seed_user, seed_periods):
        """The due day becomes the 20th, so Jan 27's typed $300 keeps its day.

        The switch to payoff rows takes January's payment away, and Jan 27 is no payday,
        so it is asked about.  Asked by its date alone it was not, and stayed beside the
        payday rows with no word.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            _switch(auth_client, card, "statement")
            typed = _typed_over(seed_user, template, date(2026, 1, 27))
            assert auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            ).status_code == 302
            assert _live_dates(template)[1:3] == [date(2026, 1, 27), date(2026, 2, 20)]

            page = _read_chooser(_switch(auth_client, card, "payoff"))

            assert page.radio_names == {f"conflict_decision_{typed}"}


class TestAPaymentOnlyMoved:
    """Put in another paycheck and never typed over: asked about, with no amount called his.

    Step#5216, its task#6440.  The page said "Keep $0.00" of one, and "the amount you typed".
    """

    @staticmethod
    def _dated_feb_5(auth_client, seed_user, seed_periods):
        """Jan 27's scheduled payment, put in Jan 30's paycheck and dated Feb 5.

        $100.00 is to be charged to the card on Feb 3 and each month after.

        Returns:
            ``(card, its payment, the row's id)``.
        """
        card = _card(seed_user)
        template = _with_its_payoff(seed_user, seed_periods, card)
        _bill(seed_user, card, date(2026, 2, 3))
        _switch(auth_client, card, "statement")
        db.session.expire_all()
        row = _row_on(template, date(2026, 1, 27))
        # Two saves, as on the page: its card has no date box until the move is saved.
        for typed in ({"pay_period_id": str(seed_periods[2].id)}, {"due_date": "2026-02-05"}):
            assert _save(auth_client, row, **typed).status_code == 200
        db.session.expire_all()
        return card, template, row.id

    @pytest.mark.parametrize("answer, on_feb_12", [("keep", "100.00"), ("use", "200.00")])
    def test_the_answer_says_which_day_the_money_leaves(
        self, auth_client, seed_user, seed_periods, answer, on_feb_12,
    ):
        """Kept, it pays Feb 3's $100.00 on Feb 5; moved, Feb 13's payday pays it.

        Checking holds $1,000.00 and Jan 16's payday pays the $800.00 on the card, so $200.00
        is left until the $100.00 goes, and $100.00 from Feb 13 either way.
        """
        card, _, row_id = self._dated_feb_5(auth_client, seed_user, seed_periods)

        resp = _switch(auth_client, card, "payoff")
        text = " ".join(resp.get_data(as_text=True).split())
        _apply(auth_client, _read_chooser(resp), {f"conflict_decision_{row_id}": answer})

        assert "> Keep it </label>" in text and "Keep <span" not in text
        assert '<span class="font-mono">$100.00</span> once saved' in text
        assert "stays on its date for the amount shown, and" in text
        assert "Move: the payment on the payday takes this one's place." in text
        assert "amount you typed" not in text
        db.session.expire_all()
        left = db.session.query(Transfer).filter_by(id=row_id).one_or_none()
        assert (None if left is None else _figure(left.id, seed_user)) == (
            Decimal("100.00") if answer == "keep" else None
        )
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_TODAY)
        assert [
            balance_at(seed_user["account"], ctx, day)
            for day in (date(2026, 2, 4), date(2026, 2, 12), date(2026, 2, 13))
        ] == [Decimal("200.00"), Decimal(on_feb_12), Decimal("100.00")]

    def test_beside_one_typed_over(self, app, auth_client, seed_user, seed_periods):
        """Apr 27's typed as $300.00 keeps its figure, and neither line speaks for the other."""
        with app.app_context():
            card, template, row_id = self._dated_feb_5(auth_client, seed_user, seed_periods)
            typed = _typed_over(seed_user, template, date(2026, 4, 27))

            resp = _switch(auth_client, card, "payoff")

            text = " ".join(resp.get_data(as_text=True).split())
            assert _read_chooser(resp).radio_names == {
                f"conflict_decision_{row_id}", f"conflict_decision_{typed}",
            }
            assert "> Keep it </label>" in text
            assert 'Keep <span class="font-mono">$300.00</span>' in text
            assert text.count("</span> once saved") == 1
            assert "stays on its date for the amount shown, and" in text
            assert "Move: any amount you typed is dropped, and the payment on" in text
            assert "you typed no amount for that payment" in text


class TestTheRefusals:
    """Each refusal is a sentence, or the gate's 404, and nothing is written."""

    def test_a_dormant_card_cannot_be_scheduled(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A card with no terms has no due dates for a scheduled payment to fall on."""
        with app.app_context():
            card = _dormant_card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)

            _switch(auth_client, card, "everything")

            assert _flashes(auth_client) == [
                card_payoff.SCHEDULED_NEEDS_TERMS.format(card="Visa"),
            ]
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
            )
            assert _live_dates(template) == _PAYDAYS

    def test_an_archived_cards_payment_cannot_change(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Archived through its door, the card refuses the switch with a sentence."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            assert auth_client.post(
                f"/accounts/{card.id}/archive",
            ).status_code == 302

            _switch(auth_client, card, "statement")

            # The archive's own flash is still unread before it.
            assert _flashes(auth_client)[1:] == [
                card_payoff.ARCHIVED_CARD_PAYMENT.format(card="Visa"),
            ]
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
            )

    def test_a_card_with_no_payment_is_404(self, app, auth_client, seed_user):
        """No door makes a card without its payment, so there is nothing to switch."""
        with app.app_context():
            card = _card(seed_user)
            db.session.commit()

            assert _switch(auth_client, card, "statement").status_code == 404
            assert db.session.query(CardPaymentSettings).count() == 0

    def test_another_owners_card_is_404(
        self, app, seed_user, seed_periods, second_auth_client,
    ):
        """The owner's card switched by another user is not found, and stands."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)

            assert _switch(second_auth_client, card, "statement").status_code == 404
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
            )

    def test_a_checking_account_is_404(self, app, auth_client, seed_user):
        """The door serves a card alone: checking's id is not one."""
        with app.app_context():
            assert _switch(
                auth_client, seed_user["account"], "statement",
            ).status_code == 404

    def test_a_token_the_page_does_not_post_is_refused(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A crafted payment is refused by the form's schema and changes nothing."""
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)

            resp = _switch(auth_client, card, "fixed")

            assert resp.status_code == 302
            assert _flashes(auth_client)
            assert _payment_of(template)[:2] == (
                CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
            )


class _PaymentRadios(HTMLParser):
    """The card's page's payment radios: each one's value, checked and disabled."""

    def __init__(self):
        """Start with no radio read."""
        super().__init__()
        self.radios = {}

    def handle_starttag(self, tag, attrs):
        """Record each ``payment`` radio as ``value: (checked, disabled)``."""
        named = dict(attrs)
        if tag == "input" and named.get("name") == "payment":
            self.radios[named["value"]] = ("checked" in named, "disabled" in named)


def _page(auth_client, card):
    """The card's page: its text and its payment radios."""
    resp = auth_client.get(f"/accounts/{card.id}/card")
    assert resp.status_code == 200
    radios = _PaymentRadios()
    text = resp.get_data(as_text=True)
    radios.feed(text)
    return " ".join(text.split()), radios.radios


class TestTheCardsPage:
    """The Payment card says which payment the card has and offers the others."""

    def test_payoff_rows_are_named_and_checked(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A card paid off each payday says so, from checking, and checks that choice."""
        with app.app_context():
            card = _card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)

            text, radios = _page(auth_client, card)

            assert (
                "Pay the Visa</span>, from Checking: everything on the card, each "
                "payday." in text
            )
            assert radios == {
                "payoff": (True, False), "statement": (False, False),
                "minimum": (False, False), "everything": (False, False),
            }
            assert "is an extra payment: this payment works out what is left after it" in text

    def test_a_scheduled_payment_is_named_and_checked(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Switched to the statement balance, the card says so and checks it."""
        with app.app_context():
            card = _card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)
            _switch(auth_client, card, "statement")

            text, radios = _page(auth_client, card)

            assert (
                "from Checking: the statement balance, on each statement's due "
                "date, as you scheduled it with the card company." in text
            )
            assert radios["statement"] == (True, False)
            assert [value for value, (checked, _) in radios.items() if checked] == [
                "statement",
            ]

    def test_a_dormant_card_offers_payoff_rows_alone(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """No terms: the three scheduled choices are drawn disabled, with the reason."""
        with app.app_context():
            card = _dormant_card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)

            text, radios = _page(auth_client, card)

            assert "Save the card's terms first" in text
            assert radios == {
                "payoff": (True, False), "statement": (False, True),
                "minimum": (False, True), "everything": (False, True),
            }

    def test_an_archived_card_draws_no_form(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Archived, the card says its payment is archived with it and offers nothing."""
        with app.app_context():
            card = _card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)
            auth_client.post(f"/accounts/{card.id}/archive")

            text, radios = _page(auth_client, card)

            assert "This card is archived, and its payment with it." in text
            assert not radios
