"""
Shekel Budget App -- the card page's warning, and the payment it plans

Plan step **credit_card:CC-6**, its task#4119 (**ruling#4116**,
**ruling#4117**, **ruling#4118**, **ruling#4159** and **ruling#4178**): the card's page warns of a
statement the plan pays below its minimum, or in part, by its due date, and
offers what to pay by then; the one door plans the owner's choice as a
one-time payment from the card payment's account into the card, dated the
due date, which the card's next payoff row then subtracts.  Every request goes
through the doors a browser posts, the form's payload scraped from the page
the owner saw, the owner adding only the radio they pick and the amount they
type.  Every warning's form posts to the one door, so a case names the one it
presses by the warning around it (**ruling#4560**, :func:`_form`).

**The calendar** is ``seed_periods``': paychecks from Fri Jan 2 2026, so Jan
16's covers Jan 16-29 and Jan 30's Jan 30-Feb 12.  **The card** is
:mod:`tests.test_routes.test_the_card_payment_door`'s ``Visa``: it closes on
the 5th and falls due on the 27th, its minimum 2% with a $25.00 floor, its books
open Jan 1.  **$800 goes on it Jan 3**, on the statement closing Jan 5, due Jan
27, and its payment is payoff rows each payday from Checking.  **Jan 16's
payoff row is cancelled**, as ruling#4116's example has it ("you cancel the Jan
16 card payment, planning to pay it all Jan 30"), so nothing pays the statement
by its due date: $25.00, $800.00 and $800.00 are still to pay of it, the
minimum, the statement balance and everything on the card.  **Today is held at
Jan 8**, inside the Jan 2 paycheck.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from tests._card_charges import plan_charge
from tests._card_payments import (
    cancel_payment,
    due_date_payment,
    one_off_payment,
    type_over_payment,
)
from tests._request_race import race_two_requests, signed_in_clients
from tests._statement_forms import form_fields
from tests._test_helpers import freeze_today
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _figure,
    _row_on,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_the_card_payment_door import (
    _card,
    _with_its_payoff,
)

_TODAY = date(2026, 1, 8)
_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_ZERO = Decimal("0.00")

#: The name of the first payment toward the Jan 5 statement.
_NAME = "Pay Visa by Jan 27, 2026"


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the doors and their passes read at Jan 8."""
    freeze_today(monkeypatch, _TODAY)


def _unpaid(seed_user, seed_periods):
    """The card with $800 on it, payoff rows each payday, Jan 16's cancelled.

    Returns:
        ``(card, the payoff's definition)``.
    """
    card = _card(seed_user)
    template = _with_its_payoff(seed_user, seed_periods, card)
    cancel_payment(_row_on(template, _JAN_16))
    return card, template


def _page(auth_client, card):
    """The card's page, as text."""
    page = auth_client.get(f"/accounts/{card.id}/card")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def _door(card_id):
    """The one door of the card *card_id*, as its forms' ``action`` names it."""
    return f"/accounts/{card_id}/card/statement-payment"


def _box(due_on):
    """The id of the warning for the statement listed under *due_on*."""
    return f"card-statement-{due_on.isoformat()}"


def _form(page, card_id, due_on=_JAN_27):
    """What a browser posts from the form in *page*'s warning listed under *due_on*.

    The form is named by the warning around it, never by the due date it
    posts, so that it posts its own statement's ``due_on`` is a fact a case
    can check (ruling#4560).

    Returns:
        Its ``(name, value)`` pairs, in document order.
    """
    return form_fields(page, _door(card_id), within=_box(due_on))


def _press(auth_client, card, page, choice, amount=None):
    """Pick *choice* on the form *page* drew for the Jan 5 statement, type *amount*, press.

    The statement every case here warns of, due Jan 27; a case pressing
    another warning's form posts it with :func:`_post`.

    Returns:
        The response, its redirect not followed.
    """
    return _post(auth_client, card.id, _form(page, card.id), choice, amount)


def _post(client, card_id, form, choice, amount=None):
    """Post *form*, as :func:`_form` read it, with the owner's *choice* and *amount*.

    Every control the form renders at its rendered value, as a browser posts
    it, an unchecked radio sending nothing; the owner's radio and their typed
    amount are the only fields added.  By the card's id, so a request on a
    thread of its own can post too.

    Returns:
        The response, its redirect not followed.
    """
    fields = MultiDict(form)
    fields["choice"] = choice
    if amount is not None:
        fields["amount"] = amount
    return client.post(_door(card_id), data=fields)


def _scheduled_minimum(seed_user, seed_periods):
    """The card with $800 on it Jan 3 and its minimum scheduled on each due date.

    Its Jan 27 row is priced ``25.00``, the minimum, and counts any money dated
    Jan 5-27, so a payment planned Jan 27 drops it.

    Returns:
        ``(card, the payment's definition)``.
    """
    card = _card(seed_user)
    template = due_date_payment(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card, template


def _payoff_shrunk(seed_user, seed_periods):
    """The card's payoff rows each payday, $800 on it, and $500 sent dated Jan 28.

    Jan 28 is in Jan 16's paycheck, so Jan 16's payoff row counts it and is
    ``800.00 - 500.00 = 300.00``; it is after the due date, so it pays none of
    the statement, and ``500.00`` is left of it.

    Returns:
        ``(card, the payoff's definition)``.
    """
    card = _card(seed_user)
    template = _with_its_payoff(seed_user, seed_periods, card)
    one_off_payment(seed_user, card, seed_periods[1], "500.00", _JAN_28)
    return card, template


def _planned(card):
    """Each one-time definition into *card* with its one row, by name, read fresh.

    Returns:
        ``{name: (its row's due date, its paycheck's start, from-account id)}``.
    """
    db.session.expire_all()
    found = {}
    for template in db.session.query(TransferTemplate).filter(
        TransferTemplate.newest_to_account_id == card.id,
    ):
        if template.recurs:
            continue
        (row,) = db.session.query(Transfer).filter_by(
            transfer_template_id=template.id,
        ).all()
        found[template.name] = (
            row.due_date, row.pay_period.start_date, row.from_account_id,
        )
    return found


def _without_csrf(fields):
    """*fields* as a mapping, the CSRF token left out."""
    return {name: value for name, value in fields if name != "csrf_token"}


def _row_named(name):
    """The one row of the definition named *name*."""
    db.session.expire_all()
    template = db.session.query(TransferTemplate).filter_by(name=name).one()
    return db.session.query(Transfer).filter_by(
        transfer_template_id=template.id,
    ).one()


class TestTheWarning:
    """What the card's page says of a statement paid short by its due date."""

    def test_below_the_minimum_names_what_is_planned_and_why(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """ruling#4116's warning: $25.00 needed by Jan 27, $0.00 planned by then.

        The minimum is ``max(25.00, 0.02 x 800.00 = 16.00) = 25.00``, and
        nothing is dated from the close to Jan 27 to pay it.  The choices are
        each figure still to pay, none checked, and an amount typed.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)

            page = _page(auth_client, card)

            assert "The statement closing Jan 5 needs at least" in page
            assert "$25.00</span> by Jan 27." in page
            assert "Your payments by then come to <span class=\"font-mono\">$0.00</span>." in page
            # task#4189 (L3): the payment that pays it after the due date
            # is named, Jan 30's payoff row, the $800.00 owed at the end of Jan 29.
            assert "on Jan 30, is after Jan 27: the minimum is missed" in page
            assert "The minimum, <span class=\"font-mono\">$25.00</span>" in page
            assert "The statement balance, <span class=\"font-mono\">$800.00</span>" in page
            assert "Everything on the card, <span class=\"font-mono\">$800.00</span>" in page
            assert "Another amount" in page
            fields = dict(_form(page, card.id))
            # No radio is checked, so the form posts no choice until one is picked.
            assert "choice" not in fields
            assert (
                fields["due_on"], fields["shown_minimum"],
                fields["shown_statement"], fields["shown_everything"],
            ) == ("2026-01-27", "25.00", "800.00", "800.00")

    def test_a_statement_paid_in_part_gets_the_softer_note(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$300 typed over Jan 16's payoff: $300.00 of $800.00 paid, interest on the rest.

        The minimum is met, so it is no choice: the statement ``800.00 -
        300.00 = 500.00`` and the card at the end of Jan 26 ``500.00``.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            row = _row_on(template, _JAN_16)
            type_over_payment(row, "300.00")

            page = _page(auth_client, card)

            assert (
                '<span class="font-mono">$300.00</span> of the\n'
                '        <span class="font-mono">$800.00</span> statement is paid by Jan 27,'
            ) in page
            assert "so the card will charge interest on the rest." in page
            assert "needs at least" not in page
            assert "The minimum," not in page
            assert "The statement balance, <span class=\"font-mono\">$500.00</span>" in page

    def test_a_statement_paid_in_full_is_not_drawn(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's payoff row pays the $800, so no statement is warned of."""
        with app.app_context():
            card = _card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)

            page = _page(auth_client, card)

            assert 'id="card-statement-' not in page
            assert _door(card.id) not in page

    def test_a_true_up_that_lowered_the_card_is_named(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$300 owed stated today: still below the minimum, and the $500.00 drop named.

        ruling#4159: the minimum ``25.00`` stands; the true-up's
        correction is ``-300.00 - (-800.00) = +500.00``, what is owed lower by
        ``500.00`` by Jan 8, with no payment recorded (ruling#4178).
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            true_up_card(card, "300.00", _TODAY)

            page = _page(auth_client, card)

            assert "needs at least" in page
            # A true-up dated before the due date leaves a payment dated Jan 27
            # after it, so the form is drawn (task#4185's review, L1).
            assert _door(card.id) in page
            assert 'id="card-statement-2026-01-27-stated"' not in page
            assert (
                'The balance went down <span class="font-mono">$500.00</span> by Jan 8\n'
                "        with no payment recorded. If that was a payment, record it."
            ) in page

    def test_the_region_redraws_from_its_fragment(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The warning's region refreshes on balanceChanged from the same context.

        Without the HTMX header the fragment sends the browser to the page.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            assert (
                f'hx-get="/accounts/{card.id}/card/statements-due"' in page
            )

            fragment = auth_client.get(
                f"/accounts/{card.id}/card/statements-due",
                headers={"HX-Request": "true"},
            )
            plain = auth_client.get(f"/accounts/{card.id}/card/statements-due")

            body = fragment.get_data(as_text=True)
            assert fragment.status_code == 200
            assert "<html" not in body
            assert "The statement closing Jan 5 needs at least" in body
            # The CSRF token is signed with the real clock's second, which the
            # freeze does not hold, so two draws can differ there alone.
            assert _without_csrf(_form(body, card.id)) == _without_csrf(
                _form(page, card.id),
            )
            assert plain.status_code == 302
            assert plain.headers["Location"].endswith(f"/accounts/{card.id}/card")


class TestEachChoicePlansAPayment:
    """Each choice plans a one-time payment due Jan 27, and Jan 30's row covers the rest."""

    @pytest.mark.parametrize(("choice", "amount", "planned", "jan_30"), [
        # The minimum: Jan 30's payoff row is what the card owes at the end of
        # Jan 29, the payment held from Jan 27: 800.00 - 25.00 = 775.00.
        ("minimum", None, "25.00", "775.00"),
        # The statement balance: 800.00 - 800.00 = 0.00.
        ("statement", None, "800.00", "0.00"),
        # Everything on the card at the end of Jan 26: 800.00 - 800.00 = 0.00.
        ("everything", None, "800.00", "0.00"),
        # An amount typed: 800.00 - 100.00 = 700.00.
        ("typed", "100.00", "100.00", "700.00"),
    ])
    def test_the_choice_is_planned_on_the_due_date(
        self, app, auth_client, seed_user, seed_periods,
        choice, amount, planned, jan_30,
    ):
        """One definition, one row due Jan 27 in Jan 16's paycheck, from Checking.

        Dated the due date, not ruling#2965's day (today, Jan 8, would be a row in
        the Jan 2 paycheck), and priced at the figure the pass reads.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)

            resp = _press(auth_client, card, _page(auth_client, card), choice, amount)

            assert resp.status_code == 302
            assert resp.headers["Location"].endswith(f"/accounts/{card.id}/card")
            assert _flashes(auth_client) == [
                f"Planned ${planned} from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _planned(card) == {
                _NAME: (_JAN_27, _JAN_16, seed_user["account"].id),
            }
            assert _figure(_row_named(_NAME).id, seed_user) == Decimal(planned)
            assert _figure(_row_on(payoff, _JAN_30).id, seed_user) == Decimal(jan_30)

    def test_after_the_minimum_the_rest_is_a_second_payment(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The minimum, then the statement balance from the redrawn page: $25 and $775.

        After the $25.00 the statement is paid in part, ``800.00 - 25.00 =
        775.00`` left of it and of the card; the second press plans that, named
        apart, and Jan 30's row is ``800.00 - 25.00 - 775.00 = 0.00``.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            _press(auth_client, card, _page(auth_client, card), "minimum")

            redrawn = _page(auth_client, card)
            assert "statement is paid by Jan 27," in redrawn
            assert "The minimum," not in redrawn
            resp = _press(auth_client, card, redrawn, "statement")

            assert resp.status_code == 302
            assert _flashes(auth_client)[-1] == (
                "Planned $775.00 from Checking to Visa, due Jan 27, 2026."
            )
            assert set(_planned(card)) == {_NAME, f"{_NAME} (2)"}
            assert _figure(_row_named(_NAME).id, seed_user) == Decimal("25.00")
            assert _figure(_row_named(f"{_NAME} (2)").id, seed_user) == Decimal("775.00")
            assert _figure(_row_on(payoff, _JAN_30).id, seed_user) == _ZERO
            assert 'id="card-statement-' not in _page(auth_client, card)


class TestASecondPressPlansNothing:
    """The same form pressed twice plans one payment: the page's figures are stale."""

    @pytest.mark.parametrize(("choice", "amount", "refusal"), [
        # 25.00 planned: the statement is paid in part, its figures moved.
        ("minimum", None, "What is left to pay of the statement due Jan 27, 2026 "
         "has changed since the page showed it, so nothing was planned. Look at "
         "the figures again and choose."),
        # 800.00 planned: paid in full.
        ("statement", None, "The statement due Jan 27, 2026 is paid in full by its "
         "due date now, so nothing was planned. Look at the card's page again."),
        # 100.00 typed: paid in part, its figures moved.
        ("typed", "100.00", "What is left to pay of the statement due Jan 27, 2026 "
         "has changed since the page showed it, so nothing was planned. Look at "
         "the figures again and choose."),
    ])
    def test_the_second_press_is_refused(
        self, app, auth_client, seed_user, seed_periods, choice, amount, refusal,
    ):
        """The first press plans; the same page pressed again plans nothing.

        Neither redirect is followed, so both flashes are still waiting, in
        order.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            _press(auth_client, card, page, choice, amount)

            resp = _press(auth_client, card, page, choice, amount)

            assert resp.status_code == 302
            assert _flashes(auth_client)[1:] == [refusal]
            assert set(_planned(card)) == {_NAME}

    @pytest.mark.parametrize(("state", "typed", "before", "after"), [
        # The scheduled minimum: $20 drops the Jan 27 row to $5, so 800.00 -
        # 20.00 - 5.00 = 775.00 is still left, as before the press; offered,
        # 800.00 becomes 800.00 - 20.00 = 780.00.
        ("scheduled minimum", "20.00", "800.00", "780.00"),
        # The payoff shrunk by $500 dated Jan 28: $100 drops Jan 16's row to
        # $200, so 800.00 - 100.00 - 200.00 = 500.00 is still left; offered,
        # 800.00 becomes 700.00.
        ("payoff shrunk", "100.00", "800.00", "700.00"),
    ])
    def test_a_typed_press_beside_a_row_that_drops_is_caught(
        self, app, auth_client, seed_user, seed_periods, state, typed, before, after,
    ):
        """Typed twice where the card's own row drops: what is left stays, the offer moves.

        task#4185's H1: what is still to pay comes back unchanged after the
        press, so a comparison of it would pass the second press.  The page
        posts what it offered, and each offer falls by the amount pressed.
        """
        with app.app_context():
            if state == "scheduled minimum":
                card, _template = _scheduled_minimum(seed_user, seed_periods)
            else:
                card, _template = _payoff_shrunk(seed_user, seed_periods)
            page = _page(auth_client, card)
            assert dict(_form(page, card.id))["shown_statement"] == before
            already = set(_planned(card))
            _press(auth_client, card, page, "typed", typed)

            resp = _press(auth_client, card, page, "typed", typed)

            assert resp.status_code == 302
            assert _flashes(auth_client)[1:] == [
                "What is left to pay of the statement due Jan 27, 2026 has "
                "changed since the page showed it, so nothing was planned. Look "
                "at the figures again and choose.",
            ]
            assert set(_planned(card)) == already | {_NAME}
            redrawn = dict(_form(_page(auth_client, card), card.id))
            assert redrawn["shown_statement"] == after


class TestEachChoicePaysItInFull:
    """ruling#4195: a choice counts what the card's own payment then drops by."""

    def test_the_scheduled_minimum_offers_the_statement_at_800(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The ruling's example: $800.00 offered and planned, the $25 row then $0.00.

        $775.00 is left as the plan stands, the Jan 27 row paying $25.00, but
        planned on Jan 27 a payment drops that row by as much, so the statement
        balance is offered at ``775.00 + 25.00 = 800.00``.  Planned, the row is
        ``max(0, 25.00 - 800.00) = 0.00`` and the statement is paid in full.
        """
        with app.app_context():
            card, template = _scheduled_minimum(seed_user, seed_periods)
            page = _page(auth_client, card)
            assert "The statement balance, <span class=\"font-mono\">$800.00</span>" in page
            assert "Everything on the card, <span class=\"font-mono\">$800.00</span>" in page
            assert "The minimum," not in page
            fields = dict(_form(page, card.id))
            assert (
                fields["shown_minimum"], fields["shown_statement"],
                fields["shown_everything"],
            ) == ("0.00", "800.00", "800.00")

            resp = _press(auth_client, card, page, "statement")

            assert resp.status_code == 302
            assert _flashes(auth_client) == [
                "Planned $800.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _figure(_row_on(template, _JAN_27).id, seed_user) == _ZERO
            assert 'id="card-statement-2026-01-27"' not in _page(auth_client, card)

    def test_a_payoff_row_whose_paycheck_holds_the_due_date(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The review's second example: $800.00 offered, and Jan 16's row then $0.00.

        Jan 16's row is $300.00 and $500.00 is left, but a payment dated Jan 27
        is in Jan 16's paycheck, so the row is ``max(0, 300.00 - P)`` and
        ``800.00 - P - max(0, 300.00 - P)`` is left, ``0.00`` first at ``P =
        800.00``.  Planned, the row is ``0.00`` and the statement paid in full.
        """
        with app.app_context():
            card, payoff = _payoff_shrunk(seed_user, seed_periods)
            assert _figure(_row_on(payoff, _JAN_16).id, seed_user) == Decimal("300.00")
            page = _page(auth_client, card)
            assert "The statement balance, <span class=\"font-mono\">$800.00</span>" in page

            _press(auth_client, card, page, "statement")

            assert _flashes(auth_client) == [
                "Planned $800.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _figure(_row_on(payoff, _JAN_16).id, seed_user) == _ZERO
            assert 'id="card-statement-' not in _page(auth_client, card)

    def test_the_help_says_the_card_payment_can_then_pay_less(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """task#4185's M4: the help no longer says the next payment covers what is left."""
        with app.app_context():
            card, _template = _scheduled_minimum(seed_user, seed_periods)

            page = _page(auth_client, card)

            assert "the next card payment" not in page
            assert (
                "This plans a one-time payment from Checking dated Jan 27. Your card "
                "payment counts any\n          other payment to the card, so it can then "
                "pay less; each figure above allows for that, and pays its\n          "
                "amount in full by Jan 27."
            ) in page


class TestTwoPressesAtOnce:
    """Two presses at once are one after the other on the owner's write lock."""

    @pytest.mark.usefixtures("auth_client")
    def test_the_second_waits_and_plans_nothing(self, app, seed_user, seed_periods):
        """Two clients press the statement balance at once: one $800 payment.

        Each request's writing transaction takes the owner's write lock before
        it reads anything (``app.db_transaction``), so the second waits at its
        start for the first's commit, then reads the payment the first planned:
        the statement is paid in full, and it is refused.  The harness's
        control is that the second is seen waiting on the owner's key.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            card_id, owner_id = card.id, seed_user["user"].id
            one, two = signed_in_clients(app)
            pages = [_page(client, card) for client in (one, two)]

            first, second = race_two_requests(
                owner_id,
                lambda: _post(one, card_id, _form(pages[0], card_id), "statement"),
                lambda: _post(two, card_id, _form(pages[1], card_id), "statement"),
            )

            assert second.waited
            assert first.response.status_code == 302
            assert second.response.status_code == 302
            assert _flashes(one) == [
                "Planned $800.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _flashes(two) == [
                "The statement due Jan 27, 2026 is paid in full by its due date "
                "now, so nothing was planned. Look at the card's page again.",
            ]
            assert set(_planned(card)) == {_NAME}


class TestTheRefusals:
    """Each refusal is a sentence, and nothing is written."""

    @pytest.mark.parametrize("amount", ["", "0", "0.00", "-5.00"])
    def test_a_typed_amount_not_above_zero(
        self, app, auth_client, seed_user, seed_periods, amount,
    ):
        """An amount left empty, $0.00 or below is refused, in a sentence."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)

            resp = _press(auth_client, card, _page(auth_client, card), "typed", amount)

            assert resp.status_code == 302
            assert _flashes(auth_client) == [
                "Type an amount above $0.00 to pay by Jan 27, 2026.",
            ]
            assert not _planned(card)

    def test_a_typed_amount_left_beside_another_choice_is_ignored(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$0 left in the box with the minimum picked: the minimum, $25.00."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)

            _press(auth_client, card, _page(auth_client, card), "minimum", "0")

            assert _flashes(auth_client) == [
                "Planned $25.00 from Checking to Visa, due Jan 27, 2026.",
            ]

    def test_a_due_date_not_listed(self, app, auth_client, seed_user, seed_periods):
        """Jan 26 is no due date of the card's: refused, nothing planned."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            fields = MultiDict(_form(_page(auth_client, card), card.id))
            fields["due_on"] = "2026-01-26"
            fields["choice"] = "minimum"

            resp = auth_client.post(_door(card.id), data=fields)

            assert resp.status_code == 302
            assert _flashes(auth_client) == [
                "'Visa' has no statement still to fall due on Jan 26, 2026, so "
                "nothing was planned. Look at the card's page again.",
            ]
            assert not _planned(card)

    def test_a_choice_with_nothing_left_to_pay(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The minimum posted from the paid-in-part page, which did not offer it.

        After $300 typed over Jan 16's payoff the minimum is met; the page's
        figures are current, so only the choice is refused.
        """
        with app.app_context():
            card = _card(seed_user)
            template = _with_its_payoff(seed_user, seed_periods, card)
            type_over_payment(_row_on(template, _JAN_16), "300.00")

            resp = _press(auth_client, card, _page(auth_client, card), "minimum")

            assert resp.status_code == 302
            assert _flashes(auth_client) == [
                "The minimum of the statement due Jan 27, 2026 is already paid, "
                "so it is not one of the choices.",
            ]
            assert not _planned(card)

    def test_an_archived_card(self, app, auth_client, seed_user, seed_periods):
        """Archived after the page was drawn: refused; its page then draws no form."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            card.is_active = False
            db.session.commit()

            resp = _press(auth_client, card, page, "minimum")

            assert resp.status_code == 302
            assert _flashes(auth_client) == [
                "'Visa' is archived, and its payment with it. Restore the card "
                "to plan a payment to it.",
            ]
            assert not _planned(card)
            redrawn = _page(auth_client, card)
            assert _door(card.id) not in redrawn
            assert "This card is archived. Restore it to plan a payment to it." in redrawn


class TestTheDoorIsTheOwnersCards:
    """Another owner's card, a checking account and a card with no payment are 404."""

    def test_another_owners_card(
        self, app, auth_client, second_auth_client, seed_user, seed_periods,
    ):
        """The second owner posting the first's page is told nothing exists."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            fields = MultiDict(_form(_page(auth_client, card), card.id))
            fields["choice"] = "minimum"

            resp = second_auth_client.post(_door(card.id), data=fields)

            assert resp.status_code == 404
            assert not _planned(card)

    def test_a_checking_account(self, app, auth_client, seed_user, seed_periods):
        """The door at Checking's id is 404."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            fields = MultiDict(_form(_page(auth_client, card), card.id))
            fields["choice"] = "minimum"

            resp = auth_client.post(_door(seed_user["account"].id), data=fields)

            assert resp.status_code == 404
            assert not _planned(card)

    def test_a_card_with_no_payment(self, app, auth_client, seed_user, seed_periods):
        """A card no door made a payment for: its page draws no form, the door is 404."""
        with app.app_context():
            card = _card(seed_user)
            plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
            page = _page(auth_client, card)
            assert "needs at least" in page
            assert _door(card.id) not in page

            resp = auth_client.post(_door(card.id), data={
                "due_on": "2026-01-27", "choice": "minimum",
                "shown_minimum": "25.00", "shown_statement": "800.00",
                "shown_everything": "800.00",
            })

            assert resp.status_code == 404
            assert not _planned(card)
