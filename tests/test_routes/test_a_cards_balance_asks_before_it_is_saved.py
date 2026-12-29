"""
Shekel Budget App -- a card's balance opens a window that asks before it is saved

**ruling#6697** (developer 2026-12-24), task#6704.  Enter sends the balance form as it always
has.  Where the balance could already hold an unpaid payment, the save stores nothing and answers
with a window over the form: "Is the $200.00 payment already in this balance?", one question a
payment.  The form behind it says that "Your records" show once he answers, and the window makes
no such comparison.  **ruling#7208** put what there is to tick above the questions, in the one
window, so no list opens after the save (``test_one_window_after_a_cards_balance.py``).

**The figures** are ruling#6503's and ruling#6516's, worked by hand in
``tests/test_services/test_typing_a_cards_balance_asks.py``, whose cases go straight to the save.
These go through the page.

**The failing control** is the form as it was: Enter saved the balance and asked nobody, and
"Your records" counted no unpaid payment, so a payment he knew was in the balance read as a
difference.

Every save posts what the page rendered, with what a person typed over it.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes.accounts.anchor import SURFACES
from app.services import cash_ledger, transfer_recurrence, transfer_service
from app.services.balance_at import BalanceContext, cash_anchor_history
from app.services.transfer_service import PaymentAnswer
from app.utils.balance_predicates import is_projected
from app.utils.dates import display_today
from tests._card_charges import only_row_on, plan_charge
from tests._card_payments import (
    cancel_payment,
    checking_and_card,
    generated_on_a_fresh_pass,
    one_off_payment,
    payday_payoff,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._definition_edits import post_edit
from tests._events import HowKnown, event_of
from tests._form_controls import press
from tests._held_clock import held_at
from tests._reconcile_ticks import panel_of, sides_of, tick_and_save
from tests._recurring_items import price_read_at, row_answering
from tests._statement_forms import reconcile_offerable
from tests._test_helpers import (
    make_every_period_rule,
    restate_opening_equity,
    state_template_price,
)
from tests._typed_balances import balance_it_is_not_in, say_checking_holds
from tests.test_routes._card_terms_page import whole_div
from tests.test_routes._row_cards import one_time_transfer, submit_transfer_card
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _List,
    _press_paid,
    _said,
    _saved,
    _status,
    _typed,
)

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)

_SAVE = "Save balance"
_UNANSWERED = "Nothing was saved. Say whether each payment is already in this balance."
_CHANGED = (
    "Nothing was saved: this page was out of date. A payment it asked about has changed since."
)

#: What an htmx request carries.
_HX = {"HX-Request": "true"}

_ON_JAN_10 = pytest.mark.parametrize("today", [_JAN_10], indirect=True)


@pytest.fixture(name="today", autouse=True)
def _today(request):
    """Today, held from before the client signs in: Jan 17 unless a case says another day."""
    day = getattr(request, "param", _JAN_17)
    with held_at(day):
        yield day


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return a_visa(seed_user)


@pytest.fixture(name="extra")
def _the_extra_payment(seed_user, seed_periods, card):
    """$200.00 from checking to the card, planned for Jan 5."""
    return one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)


def _says(html):
    """What *html* reads as, its tags gone and its spaces and entities as a browser has them."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _editor(client, account, revert=None):
    """*account*'s balance form, opened as the screen named by *revert* opens it."""
    query = "" if revert is None else f"?revert={revert}"
    response = client.get(f"/accounts/{account.id}/anchor-form{query}", headers=_HX)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _enter(client, account, figure, on=None, revert=None):
    """Type *figure* in *account*'s form, for *on* or the day it is filled in with; Enter."""
    typed = {"anchor_balance": figure, **({} if on is None else {"observed_on": on.isoformat()})}
    response = press(_editor(client, account, revert), _SAVE, **typed).send(client)
    db.session.expire_all()
    return response


def _window(client, account, figure, on=None, revert=None):
    """The window Enter opens, which stored nothing and leaves the form as it was typed."""
    before = _stored(account)
    response = _enter(client, account, figure, on, revert)
    html = response.get_data(as_text=True)
    assert response.status_code == 400
    assert response.headers["Shekel-Designed-Fragment"] == "1"
    assert response.headers["HX-Reswap"] == "none"
    assert "HX-Retarget" not in response.headers
    assert '<div id="modal-mount" hx-swap-oob="true">' in html
    assert html.count("hx-swap-oob") == 1
    assert _stored(account) == before
    return html


def _stored(account):
    """Every balance stored for *account*, oldest first: ``(day, balance held)``."""
    return [
        (row.observed_on, row.anchor_balance)
        for row in db.session.query(AccountAnchorHistory)
        .filter_by(account_id=account.id)
        .order_by(AccountAnchorHistory.observed_on, AccountAnchorHistory.id)
    ]


def _shown(row, of=None):
    """*row* as the window shows it: its version, and the amount it is of.

    *of* is the figure filled in for one the card works out, where that is not its price.
    """
    return f"{row.version_id}-{price_read_at(row, display_today()) if of is None else of}"


def _yes(row, sent_on=None, of=None):
    """What choosing Yes of *row* posts, and *sent_on* typed over the day it fills in."""
    said = {f"payment_answer-{row.id}": PaymentAnswer(_shown(row, of), True).posted}
    if sent_on is not None:
        said[f"payment_sent_on-{row.id}"] = sent_on
    return said


def _no(row, of=None):
    """What choosing No of *row* posts."""
    return {f"payment_answer-{row.id}": PaymentAnswer(_shown(row, of), False).posted}


def _answered(client, window, **said):
    """Press the window's Save with *said* chosen, and re-read everything."""
    response = press(window, _SAVE, **said).send(client)
    db.session.expire_all()
    return response


def _asking(window, questions):
    """*window* with *questions* swapped into their place in it, as the page holds them."""
    place = whole_div('<div id="payment-questions"', window)
    return window.replace(place, f"{place[:place.index('>') + 1]}{questions}</div>")


def _refused(client, account, window, **said):
    """:func:`_answered`, expecting its questions drawn again in the window, nothing stored."""
    before = _stored(account)
    response = _answered(client, window, **said)
    assert response.status_code == 400
    assert response.headers["Shekel-Designed-Fragment"] == "1"
    assert response.headers["HX-Retarget"] == "#payment-questions"
    assert response.headers["HX-Reswap"] == "innerHTML"
    assert _stored(account) == before
    return _asking(window, response.get_data(as_text=True))


def _question(html, row):
    """The part of the window *html* that asks about *row*."""
    # Each payment's own legend, not the one its Yes opens.
    legends = [match.start() for match in re.finditer('<legend class="fs-6', html)]
    ends = [*legends[1:], html.index("modal-footer")]
    mine = [
        html[start:end] for start, end in zip(legends, ends)
        if f"payment_answer-{row.id}" in html[start:end]
    ]
    assert len(mine) == 1
    return mine[0]


def _compared(client, html, **said):
    """What the comparison in *html*'s form reads once *said* is typed or chosen in it."""
    door = re.search(r'hx-get="([^"]+/anchor-difference)"', html).group(1)
    response = client.get(
        door, query_string=MultiDict(press(html, _SAVE, **said).posted), headers=_HX,
    )
    assert response.status_code == 200
    return _says(response.get_data(as_text=True))


def _each_payday(seed_user, card, amount):
    """*amount* into the card each payday at a set price, and Jan 30's payment of it.

    Every other one is cancelled, so one is asked about.
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id, newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=card.id, name="Extra each payday",
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(amount))
    make_every_period_rule(template)
    db.session.flush()
    generated_on_a_fresh_pass(seed_user, transfer_recurrence.generate_for_template, template)
    for other in db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template.id, Transfer.due_date != _JAN_30,
    ).all():
        cancel_payment(other)
    return row_answering(template, _JAN_30)


def _set_price(client, template, amount):
    """Save *template*'s edit page with *amount* from Jan 2 typed over what it renders."""
    page = post_edit(client, template, amount=amount, effective_from=_JAN_2.isoformat())
    assert page.status_code == 200, page.data[:400]


def _ends_at(seed_user, card, as_of):
    """``(checking, what the card owes)`` on Jan 30, read on *as_of*."""
    db.session.expire_all()
    checking, held = checking_and_card(seed_user, card, as_of, _JAN_30)
    return checking, -held


class TestBothExamples:
    """The figures he was shown when he ruled, typed into the form and answered in the window."""

    @_ON_JAN_10
    @pytest.mark.parametrize("ruled", [
        (True, "800.00", "1000.00"), (False, "600.00", "1200.00"),
    ])
    def test_an_extra_payment(self, client, seed_user, extra, ruled):
        """ruling#6503: 2,000 - 200 - 800 where it was sent, 2,000 - 200 - 600 where not."""
        (already_in, payoff_asks, checking), card = ruled, extra.to_account
        restate_opening_equity(db.session, seed_user["account"], Decimal("2000.00"))
        payoff = payday_payoff(seed_user, card)

        window = _window(client, card, "800.00")
        response = _answered(client, window, **(_yes if already_in else _no)(extra))

        assert response.status_code == 200
        assert _stored(card)[-1] == (_JAN_10, Decimal("-800.00"))
        assert is_projected(extra) is not already_in
        assert price_read_at(row_answering(payoff, _JAN_16), _JAN_10) == Decimal(payoff_asks)
        assert _ends_at(seed_user, card, _JAN_10) == (Decimal(checking), Decimal("0.00"))

    @pytest.fixture(name="typed_over")
    def _a_payoff_typed_over(self, seed_user, seed_periods, card):
        """Jan 16's payoff at $300.00, with $800.00 bought on the card on Jan 3."""
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = row_answering(payday_payoff(seed_user, card), _JAN_16)
        type_over_payment(row, "300.00")
        return row

    @pytest.mark.parametrize("ruled", [("800.00", False), ("500.00", True)])
    def test_a_payoff_typed_over(self, client, seed_user, typed_over, ruled):
        """ruling#6516: Jan 30 asks $500.00 and checking ends at 1,000 - 300 - 500 = $200.00."""
        (owes, already_in), card = ruled, typed_over.to_account
        payoff = typed_over.template

        window = _window(client, card, owes)
        response = _answered(client, window, **(_yes if already_in else _no)(typed_over))

        assert response.status_code == 200
        assert price_read_at(row_answering(payoff, _JAN_30), _JAN_17) == Decimal("500.00")
        assert _ends_at(seed_user, card, _JAN_17) == (Decimal("200.00"), Decimal("0.00"))


class TestTheWindow:
    """What Enter opens."""

    def test_it_says_what_was_typed_and_asks(self, client, card, extra):
        """The figure and its day, the payment, and neither answer chosen."""
        window = _window(client, card, "800.00", _JAN_10)
        says = _says(window)

        assert "You typed $800.00 owed for Jan 10 . Nothing is saved yet. Is the" in says
        assert (
            "Is the $200.00 payment “Extra to the Visa” (Jan 5) already in this balance?"
        ) in says
        assert "It stays unpaid, still to leave Checking. Cancel it if you never sent it." in says
        assert " checked" not in window
        assert 'role="alert"' not in window
        assert press(window, _SAVE).posted == {
            "payments_shown": ["true"], "asks_owed": ["true"],
            "anchor_balance": ["800.00"], "observed_on": ["2026-01-10"],
        }
        assert press(window, _SAVE, **_yes(extra)).posted[f"payment_sent_on-{extra.id}"] == [
            _JAN_5.isoformat(),
        ]

    def test_each_answer_sends_what_it_says(self, client, seed_user, card, extra):
        """The words beside each choice, read with the value that choice posts.

        A Yes opens the two about checking's own balance (**ruling#6763**).
        """
        checking = cash_ledger.governing_anchor(seed_user["account"].id).anchor_id
        window = _window(client, card, "800.00")
        said = dict(re.findall(r'<label [^>]*for="([^"]+)">([^<]+)</label>', window))
        offered = dict(re.findall(r'type="radio".*?id="([^"]+)"\s+value="([^"]+)"', window, re.S))

        assert {said[choice]: value for choice, value in offered.items()} == {
            "Yes, it is already in it": PaymentAnswer(_shown(extra), True).posted,
            "No, not in it": PaymentAnswer(_shown(extra), False).posted,
            "Yes, it was already out": _said(checking, True),
            "No, not yet": _said(checking, False),
        }

    def test_one_question_a_payment_oldest_first(
        self, client, seed_user, seed_periods, card, extra,
    ):
        """$50.00 for Jan 4 before the $200.00 for Jan 5, and the cursor on the first."""
        earlier = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_4)
        window = _window(client, card, "800.00")

        asked = re.findall(r'id="payment-question-(\d+)-in"', window)
        assert asked == [str(earlier.id), str(extra.id)]
        assert window.count("autofocus") == 1
        assert "autofocus" in _question(window, earlier)

    def test_a_credit_keeps_its_sign(self, client, card, extra):
        """$50.00 of credit, typed as -50.00: said as a credit, and stored as one."""
        window = _window(client, card, "-50.00")

        assert "You typed $50.00 credit for Jan 17 ." in _says(window)
        assert _answered(client, window, **_no(extra)).status_code == 200
        assert _stored(card)[-1] == (_JAN_17, Decimal("50.00"))

    @pytest.mark.usefixtures("extra")
    def test_a_blank_day_is_the_day_the_window_names(self, client, card):
        """The date box cleared is today, and a save after midnight is still that day's."""
        html = press(
            _editor(client, card), _SAVE, anchor_balance="800.00", observed_on="",
        ).send(client).get_data(as_text=True)

        assert "for Jan 17 ." in _says(html)
        assert press(html, _SAVE).posted["observed_on"] == [_JAN_17.isoformat()]

    def test_nothing_to_ask(self, client, seed_user, seed_periods, card):
        """A payment planned past the paycheck after the balance's: Enter saves."""
        one_off_payment(seed_user, card, seed_periods[3], "200.00", _FEB_13)

        assert _enter(client, card, "800.00").status_code == 200
        assert _stored(card)[-1] == (_JAN_17, Decimal("-800.00"))

    @pytest.mark.usefixtures("extra")
    def test_a_balance_for_checking_asks_nothing(self, client, seed_user):
        """Its own list asks what its bank has taken."""
        checking = seed_user["account"]

        assert _enter(client, checking, "900.00").status_code == 200
        assert _stored(checking)[-1] == (_JAN_17, Decimal("900.00"))


class TestEveryScreen:
    """The six screens the form opens from share it, so they share the window."""

    @pytest.mark.parametrize("revert", SURFACES)
    def test_the_answer_lands_on_the_screen_it_was_typed_on(self, client, card, extra, revert):
        """The window saves as the form does and lands on it, with that screen's own display.

        The cash page shows no card, which has a page of its own, so its cell is empty.
        """
        editor = _editor(client, card, revert)
        form = press(editor, _SAVE, anchor_balance="800.00")
        window = _window(client, card, "800.00", revert=revert)

        assert press(window, _SAVE).door == form.door
        assert ("revert=" in form.door) is (revert is not None)
        target = re.search(r'hx-target="#(anchor-editor-\d+)"', window).group(1)
        assert f'<form id="{target}"' in editor
        answer = _answered(client, window, **_no(extra))
        assert answer.status_code == 200
        shown = client.get(unescape(re.search(
            r'aria-label="Cancel editing"\s+hx-get="([^"]+)"', editor,
        ).group(1)), headers=_HX)
        if revert == "cash":
            assert (shown.status_code, answer.data) == (404, b"")
        else:
            assert shown.status_code == 200
            assert answer.data.startswith(shown.data)

    @pytest.mark.usefixtures("extra")
    def test_the_box_the_cursor_goes_back_to(self, client, card):
        """Back leaves the form as it was typed, and the window names its balance box."""
        window = _window(client, card, "800.00")
        box = re.search(r'data-asks-over="([^"]+)"', window).group(1)

        assert re.search(rf'name="anchor_balance"[^>]*id="{box}"', _editor(client, card), re.S)
        assert window.count('data-bs-dismiss="modal"') == 2


class TestAnsweredShort:
    """A save the window's answers do not settle: nothing is stored, and it is drawn again."""

    def test_one_of_two(self, client, seed_user, seed_periods, card, extra):
        """Told so in the window's words, the Yes and its day kept, the cursor on the other."""
        other = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_10)
        window = _window(client, card, "800.00")

        again = _refused(client, card, window, **_yes(extra, "2026-01-07"))

        assert _says(again).count(_UNANSWERED) == 1
        assert f'value="{PaymentAnswer(_shown(extra), True).posted}" checked' in again
        assert 'value="2026-01-07"' in _question(again, extra)
        assert " checked" not in _question(again, other)
        assert "autofocus" in _question(again, other)
        assert "autofocus" not in _question(again, extra)
        assert is_projected(extra)

        assert _answered(client, again, **_no(other)).status_code == 200
        assert (is_projected(extra), is_projected(other)) == (False, True)

    def test_a_day_after_the_balance(self, client, seed_user, seed_periods, card, extra):
        """Refused beside the payment it is about, the cursor on its day, the other's No kept."""
        other = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_4)
        window = _window(client, card, "800.00", _JAN_10)

        again = _refused(client, card, window, **_yes(extra, "2026-01-11"), **_no(other))

        why = (
            "Nothing was saved. A payment sent Jan 11 cannot be in the balance you typed for "
            "Jan 10. Give the day it was sent, or say it is not in it."
        )
        assert why in _says(_question(again, extra))
        assert _says(again).count("Nothing was saved") == 1
        assert re.findall(r'name="([^"]+)"[^>]*autofocus', again) == [
            f"payment_sent_on-{extra.id}",
        ]
        assert f'value="{PaymentAnswer(_shown(other), False).posted}" checked' in again
        assert other.after_balance_id is None

        assert _answered(
            client, again, **{f"payment_sent_on-{extra.id}": "2026-01-10"},
        ).status_code == 200
        assert not is_projected(extra)

    def test_a_payment_changed_since(self, client, card, extra):
        """Another amount typed over it in another tab: asked again of the new one."""
        window = _window(client, card, "800.00")
        said = _yes(extra)
        type_over_payment(extra, "500.00")

        again = _refused(client, card, window, **said)

        assert _CHANGED in _says(again)
        assert "Is the $500.00 payment" in _says(again)
        assert " checked" not in again

    def test_a_payments_day_changed_since(self, client, card, extra):
        """Still $200.00, moved to Jan 9 in another tab: asked again, of Jan 9."""
        window = _window(client, card, "800.00")
        said = _yes(extra)
        _saved(client, extra, due_date="2026-01-09")

        again = _refused(client, card, window, **said)

        assert _CHANGED in _says(again)
        assert "(Jan 9)" in _says(_question(again, extra))
        assert " checked" not in again

    @pytest.fixture(name="priced", params=["its popup", "the Recurring page"])
    def _priced_by_its_definition(self, request, client, seed_user, card):
        """A $200.00 payment its definition prices, and the act that makes it $500.00.

        For Jan 30, which the balance of Jan 17 could hold and the card's first, Jan 2's,
        could not: its popup asks nothing as the $500.00 is typed.
        """
        paychecks = request.getfixturevalue("seed_periods")
        if request.param == "its popup":
            row = one_time_transfer(client, seed_user, card, paychecks[2], amount="200.00")

            def make_it_500():
                assert submit_transfer_card(client, row, amount="500.00").status_code == 200
        else:
            row = _each_payday(seed_user, card, "200.00")

            def make_it_500():
                _set_price(client, row.template, "500.00")
        return row, make_it_500

    @pytest.mark.parametrize("already_in", [True, False])
    def test_an_amount_its_definition_holds_changed_since(
        self, client, card, priced, already_in,
    ):
        """$200.00 asked about, $500.00 typed in another tab: asked again, of $500.00.

        Its amount is its definition's, so the payment itself is not edited and its
        version stands.  The answer to the first question recorded $500.00 before.
        """
        row, make_it_500 = priced
        window = _window(client, card, "800.00")
        assert "Is the $200.00 payment" in _says(window)
        said, version = (_yes if already_in else _no)(row), row.version_id
        make_it_500()
        db.session.expire_all()
        assert (price_read_at(row, _JAN_17), row.version_id) == (Decimal("500.00"), version)

        again = _refused(client, card, window, **said)

        assert _CHANGED in _says(again)
        assert "Is the $500.00 payment" in _says(again)
        assert " checked" not in again
        assert is_projected(row) and row.after_balance_id is None

        assert _answered(client, again, **_yes(row)).status_code == 200
        assert event_of(row).amount == Decimal("500.00")

    def test_a_payment_paid_since(self, client, card, extra):
        """Nothing is left to ask, and Save then stores the balance."""
        window = _window(client, card, "800.00")
        said = _no(extra)
        transfer_service.settle_transfer(extra.id, extra.user_id)
        db.session.commit()

        again = _refused(client, card, window, **said)

        assert _CHANGED in _says(again)
        assert "<legend" not in again
        assert _answered(client, again).status_code == 200
        assert _stored(card)[-1] == (_JAN_17, Decimal("-800.00"))

    @pytest.mark.parametrize("posted", ["", "yes", "in-", "out-x", "in-1-2"])
    def test_a_value_that_is_no_answer(self, client, card, extra, posted):
        """Asked again, as if it had not been answered."""
        window = press(_window(client, card, "800.00"), _SAVE)
        response = client.patch(window.door, data=MultiDict([
            *((name, value) for name, values in window.posted.items() for value in values),
            (f"payment_answer-{extra.id}", posted), ("payment_answer-x", "in-1"),
        ]))

        assert response.status_code == 400
        assert _UNANSWERED in _says(response.get_data(as_text=True))
        assert is_projected(extra)

    @pytest.mark.usefixtures("extra")
    def test_a_day_no_balance_can_be_for(self, client, card):
        """Refused by the form itself, in its own words, and no window opens."""
        response = client.patch(f"/accounts/{card.id}/true-up", data={
            "anchor_balance": "800.00", "asks_owed": "true", "observed_on": "2026-01-18",
        })

        assert response.status_code == 400
        assert "card-balance-window" not in response.get_data(as_text=True)
        assert f'id="anchor-editor-{card.id}"' in response.get_data(as_text=True)


class TestYourRecords:
    """$800.00 stands for Jan 10 and $300.00 is typed over the Jan 16 payoff.

    By hand on Jan 17, with $500.00 typed: the records come to $800.00 without the payment and
    to 800 - 300 = $500.00 with it.
    """

    @pytest.fixture(name="payment")
    def _the_payment(self, request, seed_user, seed_periods, card):
        """The payoff at $300.00, once the $800.00 bill is ticked on Jan 10's balance.

        Jan 16's, unless a case names another payday.
        """
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payoff = payday_payoff(seed_user, card)
        _typed(card, "800.00", _JAN_10)
        assert tick_and_save(panel_of(seed_user, card), rows={only_row_on(card).id}) == 1
        row = row_answering(payoff, getattr(request, "param", _JAN_16))
        type_over_payment(row, "300.00")
        return row

    @pytest.mark.usefixtures("payment")
    def test_the_form_says_they_wait(self, client, card):
        """No figure under the box: what they come to turns on the answer."""
        assert _compared(client, _editor(client, card), anchor_balance="500.00") == (
            "Your records show once you answer: Save asks whether 1 unpaid payment is already "
            "in this balance."
        )

    @pytest.mark.usefixtures("payment")
    def test_the_form_counts_what_it_will_ask(self, client, seed_user, seed_periods, card):
        """A second payment into the card, for Jan 17."""
        one_off_payment(seed_user, card, seed_periods[1], "20.00", _JAN_17)

        assert _compared(client, _editor(client, card), anchor_balance="500.00") == (
            "Your records show once you answer: Save asks whether 2 unpaid payments are already "
            "in this balance."
        )

    @staticmethod
    def _measured_against(seed_user, card):
        """What the balance saved for Jan 17 is measured against on the card's own list."""
        saved = cash_anchor_history(
            card, BalanceContext.build(seed_user["user"].id, as_of=_JAN_17),
        ).rows[0]
        assert saved.observed_on == _JAN_17
        return saved.ledger

    def test_the_save_counts_each_yes(self, client, seed_user, payment):
        """What the saved balance is measured against holds the payment."""
        card = payment.to_account
        window = _window(client, card, "500.00")
        assert "anchor-difference" not in window, "ruling#7208's window compares nothing"

        assert _answered(client, window, **_yes(payment)).status_code == 200
        assert self._measured_against(seed_user, card) == Decimal("-500.00")

    def test_a_no_leads_to_the_payoff(self, client, seed_user, payment):
        """Still $300.00 under the records, so Save asks about Jan 30's payoff, 800 - 300.

        $300.00 is filled in, of the $500.00 it was set to pay.
        """
        card, payoff = payment.to_account, row_answering(payment.template, _JAN_30)
        window = _window(client, card, "500.00")
        assert f"payment_answer-{payoff.id}" not in window

        more = _refused(client, card, window, **_no(payment))

        assert _UNANSWERED in _says(more)
        assert "it was set to pay $500.00 ." in _says(_question(more, payoff))
        assert " checked" in _question(more, payment)
        assert _answered(client, more, **_no(payoff, of="300.00")).status_code == 200
        assert self._measured_against(seed_user, card) == Decimal("-800.00")

    def test_the_save_counts_every_yes(self, client, seed_user, seed_periods, payment):
        """Two of them: 800 - 300 - 20 = $480.00."""
        card = payment.to_account
        other = one_off_payment(seed_user, card, seed_periods[1], "20.00", _JAN_17)
        window = _window(client, card, "480.00")

        assert _answered(client, window, **_yes(payment), **_yes(other)).status_code == 200
        assert self._measured_against(seed_user, card) == Decimal("-480.00")

    @pytest.mark.usefixtures("payment")
    @pytest.mark.parametrize(("payment", "reads"), [
        (_JAN_16, "Your records show once you answer:"),
        (_JAN_30, "Your records $800.00 You entered $800.00 Difference $0.00"),
    ], indirect=["payment"])
    def test_one_past_the_next_paycheck_does_not_wait(self, client, card, reads):
        """A balance for Jan 11 could hold Jan 16's payment, sent early, and not Jan 30's."""
        assert _compared(
            client, _editor(client, card), anchor_balance="800.00", observed_on="2026-01-11",
        ).startswith(reads)


class TestTheListBesideTheQuestion:
    """What there is to tick, which asked him about the same payment again."""

    _LEFT_OUT = (
        "The $200.00 payment from Checking (Jan 5) is not listed: you said it is not in this "
        "balance."
    )

    @pytest.fixture(name="to_tick")
    def _a_bill_to_tick(self, seed_user, seed_periods, card):
        """$800.00 bought on the card on Jan 3."""
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

    @pytest.mark.usefixtures("to_tick")
    @pytest.mark.parametrize("already_in", [True, False])
    def test_the_window_lists_the_bill_alone(self, client, card, extra, already_in):
        """The payment is asked about, so it is not listed; no list opens after the save.

        The card's page then leaves a No out by name, and says nothing of a Yes.
        """
        window = _window(client, card, "800.00")
        assert ("transaction_ids", str(only_row_on(card).id)) in reconcile_offerable(window)
        assert ("transfer_ids", str(extra.id)) not in reconcile_offerable(window)

        saved = _answered(client, window, **(_yes if already_in else _no)(extra))

        assert saved.status_code == 200
        assert "modal-mount" not in saved.get_data(as_text=True)
        panel = client.get(f"/accounts/{card.id}/reconcile").get_data(as_text=True)
        assert ("transaction_ids", str(only_row_on(card).id)) in reconcile_offerable(panel)
        assert ("transfer_ids", str(extra.id)) not in reconcile_offerable(panel)
        assert (self._LEFT_OUT in _says(panel)) is not already_in

    def test_nothing_else_to_tick(self, client, card, extra):
        """No list in the window, and the page's own says everything else is dealt with."""
        window = _window(client, card, "800.00")
        assert "card-balance-list" not in window
        assert _answered(client, window, **_no(extra)).status_code == 200

        panel = _says(client.get(f"/accounts/{card.id}/reconcile").get_data(as_text=True))
        assert self._LEFT_OUT in panel
        assert "Everything else recorded on this account" in panel

    def test_one_that_comes_to_nothing_is_not_named(self, client, seed_user, seed_periods, card):
        """A payoff of $800.00 said not in it, then the purchase it was for is canceled.

        Marked paid at the $800.00 it asked, it was taken as after the balance
        (ruling#4906), and set back to Projected it keeps that.  With nothing bought the
        card owed $0.00 on Jan 15, so there is no payment to say is missing (ruling#7018).
        """
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = row_answering(payday_payoff(seed_user, card), _JAN_16)
        balance = _typed(card, "800.00")
        _press_paid(client, row)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        panel = f"/accounts/{card.id}/reconcile"
        assert (
            "The $800.00 payment from Checking (Jan 16) is not listed"
        ) in _says(client.get(panel).get_data(as_text=True))

        bill = only_row_on(card)
        bill.status_id = ref_cache.status_id(StatusEnum.CANCELLED)
        db.session.commit()
        db.session.expire_all()

        assert (price_read_at(row, _JAN_17), row.after_balance_id) == (Decimal("0.00"), balance)
        assert "is not listed" not in _says(client.get(panel).get_data(as_text=True))

    def test_the_list_for_checking_still_offers_it(self, client, seed_user, card, extra):
        """Not in the card's balance says nothing of what checking's bank has taken."""
        _answered(client, _window(client, card, "800.00"), **_no(extra))
        say_checking_holds(seed_user, "800.00")

        listed = _List(client, seed_user["account"]).page.get_data(as_text=True)

        assert ("transfer_ids", str(extra.id)) in reconcile_offerable(listed)
        assert "is not listed" not in _says(listed)

    def test_the_next_balance_lists_nothing_of_the_first(self, client, card, extra):
        """Asked again at the next balance, so its list has nothing to name once it is a Yes."""
        _answered(client, _window(client, card, "800.00", _JAN_10), **_no(extra))
        _answered(client, _window(client, card, "600.00"), **_yes(extra))

        panel = _says(client.get(f"/accounts/{card.id}/reconcile").get_data(as_text=True))
        assert "is not listed" not in panel
        assert not is_projected(extra)

    def test_a_tick_from_a_page_drawn_before_the_no(self, client, seed_user, seed_periods, card):
        """The balance stands, the payment is added, its list is drawn; then he answers No."""
        _typed(card, "800.00")
        late = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        drawn = _List(client, card)
        assert "is not listed" not in _says(drawn.page.get_data(as_text=True))
        _answered(client, _window(client, card, "800.00"), **_no(late))
        balance = cash_ledger.governing_anchor(card.id).anchor_id
        assert late.after_balance_id == balance

        response = drawn.saved(late)
        db.session.expire_all()

        assert response.status_code == 400
        assert (
            "Nothing was saved: this page was out of date. You have since said that a payment "
            "you ticked is not in this balance."
        ) in _says(response.get_data(as_text=True))
        assert (is_projected(late), late.after_balance_id) == (True, balance)


class TestAYesTakenBack:
    """Yes as the balance was typed, then "not in it" in the payment's popup.

    $800.00 bought on Jan 3 and $200.00 sent Jan 5: checking ends at 1,000 - 200 = $800.00,
    and the card owes $800.00 with the payment in its balance, 800 - 200 = $600.00 without.
    """

    _IN_IT = (Decimal("800.00"), Decimal("800.00"))
    _NOT_IN_IT = (Decimal("800.00"), Decimal("600.00"))

    @pytest.fixture(name="bought", autouse=True)
    def _what_was_bought(self, seed_user, seed_periods, card):
        """$800.00 bought on the card on Jan 3."""
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

    def _yes_on_jan_10(self, client, card, extra):
        """Type $800.00 for Jan 10 with Yes to the payment; return that balance's id."""
        saved = _answered(client, _window(client, card, "800.00", _JAN_10), **_yes(extra))
        assert saved.status_code == 200
        balance = cash_ledger.governing_anchor(card.id).anchor_id
        assert sides_of(extra)[card.id][2] == balance
        return balance

    def test_of_the_same_balance(self, client, seed_user, card, extra):
        """The balance is no longer said to have shown it, so the next one's list has it."""
        balance = self._yes_on_jan_10(client, card, extra)
        assert _ends_at(seed_user, card, _JAN_17) == self._IN_IT
        before = sides_of(extra)

        _saved(client, extra, balance_answer=_said(balance, False))

        assert balance_it_is_not_in(extra, card) == balance
        checking, now = extra.from_account_id, sides_of(extra)
        assert now[card.id] == (before[card.id][0], HowKnown.OWNER, None)
        assert now[checking][:2] == before[checking][:2]
        assert _ends_at(seed_user, card, _JAN_17) == self._NOT_IN_IT

        after = _typed(card, "600.00")
        listed = _List(client, card).page.get_data(as_text=True)
        assert (
            f"transfer_balance_answer-{extra.id}", _said(after, True),
        ) in reconcile_offerable(listed)
        assert _ends_at(seed_user, card, _JAN_17) == self._NOT_IN_IT

    def test_of_a_later_balance(self, client, seed_user, card, extra):
        """Not in Jan 17's $800.00, so not in Jan 10's either, whatever he said then."""
        self._yes_on_jan_10(client, card, extra)
        after = _typed(card, "800.00")
        assert _ends_at(seed_user, card, _JAN_17) == self._IN_IT

        _saved(client, extra, balance_answer=_said(after, False))

        assert (balance_it_is_not_in(extra, card), sides_of(extra)[card.id][2]) == (after, None)
        assert _ends_at(seed_user, card, _JAN_17) == self._NOT_IN_IT

    def test_a_yes_after_a_no_stands(self, client, card, extra):
        """Not in Jan 10's and in Jan 17's: a later save of the popup keeps both."""
        _answered(client, _window(client, card, "800.00", _JAN_10), **_no(extra))
        first = cash_ledger.governing_anchor(card.id).anchor_id
        _answered(client, _window(client, card, "600.00"), **_yes(extra, "2026-01-12"))
        last = cash_ledger.governing_anchor(card.id).anchor_id
        assert (balance_it_is_not_in(extra, card), sides_of(extra)[card.id][2]) == (first, last)

        _saved(client, extra, notes="Sent from the phone")

        assert extra.notes == "Sent from the phone"
        assert (balance_it_is_not_in(extra, card), sides_of(extra)[card.id][2]) == (first, last)
