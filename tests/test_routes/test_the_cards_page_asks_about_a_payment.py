"""
Shekel Budget App -- a card's own page asks about a payment sent early, once something shows it

step#7183, task#7212 (**ruling#7208**, "The question itself").  A balance is typed for a card with
purchases not ticked, and they hide a payment sent and not marked Paid.  An import, or a tick saved
on the card's own page, then says they had posted, and the balance is lower than the records come
to.  The page asks about the payment there, where it said only that the balance went down.

**The one example** is ``test_one_window_after_a_cards_balance``'s: $200.00 typed for Jan 17,
$400.00 bought Jan 20, $600.00 sent Jan 27 and not marked Paid, $250.00 bought that day and $250.00
typed for Jan 28, here with nothing ticked.  Ticked later the records come to 200 + 400 + 250 =
$850.00, so the balance is $600.00 lower.  Checking holds $1,000.00 and by hand ends at 1,000 - 600
- 250 = $150.00 on Yes, and 1,000 - 250 = $750.00 where a refund brought the card down, on No.

**The failing control**, measured at 1c1ee0b02: the page said "The balance went down $400.00 by Jan
28", asked nothing, and checking read $750.00 with the $600.00 sent.

Every request posts what the page rendered, with what a person ticked or typed over it.
"""

import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.card_page import card_page_figures
from app.services.card_terms import load_card_term_versions
from app.services.cash_anchor_service import answer_for_the_last_balance
from app.services.transfer_service import PaymentAnswer, PaymentsUnanswered
from app.utils.balance_predicates import is_projected
from tests._cards import tick_the_purchases
from tests._events import all_events, event, event_of, shown, side_on, transferred
from tests._form_controls import press
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _says,
    _stored,
    _window,
)
from tests.test_routes.test_card_repeating_row_moved import _row_of
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_one_window_after_a_cards_balance import (  # pylint: disable=unused-import
    _as_he_ticks,
    _bought,
    _choice,
    _client,
    _ends_at,
    _last_balance,
    _on_jan_28,
    _says_yes,
    _the_card,
    _the_payoff_sent,
    _ticks,
)
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import _dormant_card, _one_off

_JAN_12 = date(2026, 1, 12)
_JAN_17 = date(2026, 1, 17)
_JAN_21 = date(2026, 1, 21)
_JAN_26 = date(2026, 1, 26)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_FEB_10 = date(2026, 2, 10)

_SAVE = "Save answer"
_LEAD = (
    "You typed $250.00 owed for Jan 28 . That is $600.00 less than your records come to, "
    "and no payment is recorded for it."
)
_UNANSWERED = "Nothing was saved. Say whether each payment is already in this balance."


@pytest.fixture(name="typed")
def _typed(card, payment, bought):  # pylint: disable=unused-argument
    """$250.00 typed for Jan 28 with nothing ticked, which the save has nothing to ask about.

    Pylint: ``unused-argument`` -- *payment* and *bought* are there before it, as in the example.
    """
    _true_up(card, "250.00", _JAN_28)


@pytest.fixture(name="ticked")
def _ticked(typed, card):  # pylint: disable=unused-argument
    """The two purchases ticked after that, so the $600.00 comes to light.

    Pylint: ``unused-argument`` -- *typed* comes first.
    """
    tick_the_purchases(card)


def _page(client, card):
    """The card's page, whole."""
    response = client.get(f"/accounts/{card.id}/card")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _band(client, card):
    """The band alone, as ``balanceChanged`` redraws it."""
    response = client.get(f"/accounts/{card.id}/card/band", headers={"HX-Request": "true"})
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _box(html):
    """The question's box in *html*, or ``None`` where it asks nothing."""
    found = re.search(r'<form class="cardp-band-ask".*?</form>', html, re.DOTALL)
    return None if found is None else found.group(0)


def _saved(client, box, **said):
    """Press the box's Save with *said* chosen, and re-read everything."""
    response = press(box, _SAVE, **said).send(client)
    db.session.expire_all()
    return response


def _refused(client, card, box, **said):
    """:func:`_saved`, expecting the box drawn again in its place and nothing stored."""
    before = (_stored(card), all_events())
    response = _saved(client, box, **said)
    assert response.status_code == 400
    assert response.headers["Shekel-Designed-Fragment"] == "1"
    assert response.headers["HX-Retarget"] == "#card-band-ask"
    assert response.headers["HX-Reswap"] == "outerHTML"
    assert "HX-Trigger" not in response.headers
    assert (_stored(card), all_events()) == before
    return _box(response.get_data(as_text=True))


def _tick_on_the_page(client, card, *purchases):
    """Tick *purchases* on the page's own list and save it."""
    door = f"/accounts/{card.id}/reconcile"
    response = client.post(door, data=MultiDict([
        *form_fields(_page(client, card), door, attribute="hx-post"),
        *(("entry_ids", str(purchase)) for purchase in purchases),
    ]))
    assert response.status_code == 200
    assert "balanceChanged" in response.headers["HX-Trigger"]
    db.session.expire_all()


def _posted_by_the_card(card, purchases):
    """The card's own bank lines show *purchases*, the first on Jan 21 and the last on Jan 28."""
    for purchase, day in zip(purchases, (_JAN_21, _JAN_28), strict=True):
        what = event(purchase)
        shown(what, -what.amount, day, account=card)
    db.session.commit()


class TestTheExample:
    """From the ticks, or an import, to what checking ends at."""

    @pytest.mark.usefixtures("typed")
    def test_before_the_ticks_it_asks_nothing(self, client, card):
        """The records come to $200.00, no more than was typed."""
        page = _page(client, card)

        assert _box(page) is None
        assert "card-band-true-ups" not in page

    @pytest.mark.usefixtures("typed")
    @pytest.mark.parametrize("shows_it", ["ticks", "import"])
    @pytest.mark.parametrize(("already_in", "ends"), [(True, "150.00"), (False, "750.00")])
    def test_it_asks_and_the_answer_is_kept(  # pylint: disable=too-many-arguments
        self, client, card, payment, bought, ends_at, *, shows_it, already_in, ends,
    ):
        """$600.00 filled in, of the $850.00 it was set to pay; then nothing more is said.

        Pylint: ``too-many-arguments`` -- the example's fixtures, and the case.
        """
        if shows_it == "ticks":
            _tick_on_the_page(client, card, *bought)
        else:
            _posted_by_the_card(card, bought)
        assert ends_at() == Decimal("750.00"), "the whole payment too high until he answers"

        band = _band(client, card)
        assert _box(_page(client, card)) == _box(band)
        box = _box(band)
        assert f"{_LEAD} Is the payment" in _says(box)
        assert "it was set to pay $850.00 ." in _says(box)
        assert "The balance went down" not in _says(band)
        said = _says_yes(box, payment) if already_in else _choice(box, payment, "out")
        if already_in:
            assert press(box, _SAVE, **said).posted[f"payment_amount-{payment.id}"] == ["600.00"]
        before = _stored(card)

        saved = _saved(client, box, **said)

        assert (saved.status_code, saved.get_data()) == (204, b"")
        assert saved.headers["HX-Trigger"] == "balanceChanged"
        assert _stored(card) == before, "it types no balance"
        assert is_projected(payment) is not already_in
        if already_in:
            assert event_of(payment).amount == Decimal("600.00")
            assert side_on(event_of(payment), card).in_balance_id == _last_balance(card)
        else:
            assert payment.after_balance_id == _last_balance(card)
        assert ends_at() == Decimal(ends)
        after = _page(client, card)
        assert _box(after) is None
        assert "card-band-true-ups" not in after

    def test_ticks_that_explain_the_balance_ask_nothing(self, client, card, payment, bought):
        """Nothing was sent: $850.00 typed is what the records come to once both are ticked."""
        _true_up(card, "850.00", _JAN_28)
        _tick_on_the_page(client, card, *bought)

        page = _page(client, card)

        assert _box(page) is None
        assert "card-band-true-ups" not in page
        assert is_projected(payment)

    @pytest.mark.usefixtures("ticked")
    def test_the_page_opens_with_the_cursor_left_alone(self, client, card):
        """The question is part of a page he opened for something else."""
        assert "autofocus" not in _box(_page(client, card))


class TestWhatItIsAbout:
    """The lead says which balance, and the difference that is left over from one before."""

    def test_a_difference_left_over(self, client, card, payment, bought):
        """$250.00 typed for Jan 27 and again for Jan 28, both ticked on the first of them.

        Jan 28's records then come to the $250.00 he typed, and the $600.00 is Jan 27's.
        """
        _true_up(card, "250.00", _JAN_27)
        tick_the_purchases(card)
        _true_up(card, "250.00", _JAN_28)
        assert bought

        box = _box(_page(client, card))

        assert (
            "You typed $250.00 owed for Jan 28 . Counting the balances you typed before it, the "
            "card has come down $600.00 more than your records explain, and no payment is "
            "recorded for it."
        ) in _says(box)
        assert "Before those balances, it was set to pay $850.00 ." in _says(box)
        assert _saved(client, box, **_says_yes(box, payment, _JAN_26)).status_code == 204
        assert _box(_page(client, card)) is None

    @pytest.mark.usefixtures("bought")
    def test_no_payment_planned_could_be_it(self, client, card):
        """The card has no payment planned: the line stays, with the whole $600.00."""
        _true_up(card, "250.00", _JAN_28)
        tick_the_purchases(card)

        page = _page(client, card)

        assert _box(page) is None
        assert (
            "The balance went down $600.00 by Jan 28 with no payment recorded. If that was a "
            "payment, record it."
        ) in _says(page)

    @pytest.mark.usefixtures("ticked")
    def test_it_outlives_the_next_close(self, seed_user, card):
        """Read Feb 10, a statement having closed Feb 5: checking is still wrong, so it asks."""
        page = card_page_figures(
            card, BalanceContext.build(seed_user["user"].id, as_of=_FEB_10),
            load_card_term_versions(card.id),
        )

        assert page.statement.latest.closes == date(2026, 2, 5)
        assert page.statement.latest.lowered_by_true_ups is None
        assert page.unexplained.lower_by == Decimal("600.00")
        assert [asked.dated for asked in page.unexplained.asks({})] == [_JAN_30]

    @pytest.mark.usefixtures("bought")
    def test_the_line_goes_at_the_next_close(self, seed_user, card):
        """Nothing to answer, so it stands as long as **ruling#5786** says: to the Feb 5 close."""
        _true_up(card, "250.00", _JAN_28)
        tick_the_purchases(card)
        said = {}
        for read_on in (_JAN_28, _FEB_10):
            page = card_page_figures(
                card, BalanceContext.build(seed_user["user"].id, as_of=read_on),
                load_card_term_versions(card.id),
            )
            assert page.unexplained is None
            said[read_on] = page.went_down

        assert (said[_JAN_28].by, said[_JAN_28].on) == (Decimal("600.00"), _JAN_28)
        assert said[_FEB_10] is None

    def test_a_card_with_no_terms(self, client, seed_user, seed_periods):
        """Its payments are asked about when its balance is typed, so its page asks too."""
        card = _dormant_card(seed_user)
        _payoff(seed_user, card)
        _true_up(card, "200.00", _JAN_17)
        envelope = _envelope(seed_user, seed_periods[1], "650.00")
        _swipe(seed_user, envelope, card, "650.00", _JAN_21)
        _true_up(card, "250.00", _JAN_28)
        tick_the_purchases(card)

        page = _page(client, card)

        assert 'id="card-no-statement"' in page
        assert _LEAD in _says(_box(page))

    @pytest.mark.usefixtures("ticked")
    def test_one_with_an_amount_of_its_own_comes_first(
        self, client, seed_user, seed_periods, card, payment, ends_at,
    ):
        """A $200.00 payment planned since: once it is answered Yes, $400.00 is left to ask."""
        extra = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_26)
        box = _box(_page(client, card))
        assert "Is the $200.00 payment" in _says(box)
        assert f"payment_answer-{payment.id}" not in box
        first = _says_yes(box, extra, _JAN_26)

        both = _refused(client, card, box, **first)

        assert _UNANSWERED in _says(both)
        said = _says_yes(both, payment)
        assert press(both, _SAVE, **first, **said).posted[
            f"payment_amount-{payment.id}"
        ] == ["400.00"]
        assert _saved(client, both, **first, **said).status_code == 204
        assert ends_at() == Decimal("150.00")


class TestAlreadyCounted:
    """A payment one of those balances holds is named before another is asked about."""

    @pytest.fixture(name="said_too_little")
    def _said_too_little(self, client, card, payment, bought):
        """The $400.00 ticked, and Yes to the $350.00 filled in, though $600.00 was sent."""
        window = _as_he_ticks(client, _window(client, card, "250.00"), **_ticks(bought[0]))
        response = press(
            window, "Save balance", **_ticks(bought[0]), **_says_yes(window, payment),
        ).send(client)
        assert response.status_code == 200
        db.session.expire_all()
        assert event_of(payment).amount == Decimal("350.00")

    @pytest.mark.usefixtures("said_too_little")
    def test_on_the_page(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, payment, bought, *, ends_at,
    ):
        """The $250.00 ticked too leaves the rest of the $600.00: it says where to put it right.

        No other payment is due soon enough to be it, so the line says so, not a question.

        Pylint: ``too-many-arguments`` -- the example's fixtures.
        """
        assert "card-band-true-ups" not in _page(client, card)
        _tick_on_the_page(client, card, bought[1])

        note = re.search(
            r'<div class="cardp-band-note".*?</div>', _page(client, card), re.DOTALL,
        ).group(0)

        assert _says(note) == (
            "The balance went down $250.00 by Jan 28 with no payment recorded. If that was a "
            "payment, record it. $350.00 sent Jan 27 is already counted. If you sent more than "
            "that, change that payment instead."
        )
        address = re.search(r'<a href="([^"]+)"', note).group(1).replace("&amp;", "&")
        assert f"account_id={seed_user['account'].id}&" in address, "the account it left"
        grid = client.get(address)
        assert grid.status_code == 200
        assert f'data-xfer-id="{payment.id}"' in grid.get_data(as_text=True)

        # Put right there, it explains it all.
        popup = client.get(f"/transfers/{payment.id}/full-edit").get_data(as_text=True)
        assert press(popup, None, settled_amount="600.00").send(client).status_code == 200
        assert "card-band-true-ups" not in _page(client, card)
        assert ends_at() == Decimal("150.00")

    @pytest.fixture(name="paid_too_little")
    def _paid_too_little(self, seed_user, seed_periods, card, bought):  # pylint: disable=unused-argument
        """A one-off marked Paid Jan 27 at the $350.00 it was planned at, $600.00 sent.

        Pylint: ``unused-argument`` -- *bought* comes first, as in the example.
        """
        extra = _one_off(seed_user, card, seed_periods[1], "350.00", _JAN_27)
        transferred(extra, on=_JAN_27)
        db.session.commit()

    @pytest.mark.usefixtures("paid_too_little")
    def test_before_the_question(self, client, card, payment, bought):
        """Records 850 - 350 = $500.00 against $250.00 typed: named above the next payment."""
        window = _as_he_ticks(client, _window(client, card, "250.00"), **_ticks(*bought))
        named = (
            "$350.00 sent Jan 27 is already counted. If you sent more than that, change that "
            "payment instead. Is the payment"
        )
        assert f"$250.00 less than your records come to. {named}" in _says(window)
        assert "<a href" not in window, "leaving the window loses what he typed"

        _true_up(card, "250.00", _JAN_28)
        tick_the_purchases(card)
        box = _box(_page(client, card))

        assert f"and no payment is recorded for it. {named}" in _says(box)
        assert '<a href="/grid?' in box
        assert f"payment_answer-{payment.id}" in box

    @pytest.mark.usefixtures("ticked")
    @pytest.mark.parametrize("one_before", [False, True], ids=["none", "one_before"])
    def test_one_those_balances_do_not_hold(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, card, *, one_before,
    ):
        """Nothing marked Paid, or $100.00 on Jan 12, which Jan 17's $200.00 already had.

        Pylint: ``too-many-arguments`` -- the fixtures the payment is made with, and the case.
        """
        if one_before:
            before = _one_off(seed_user, card, seed_periods[0], "100.00", _JAN_12)
            transferred(before, on=_JAN_12)
            db.session.commit()

        box = _box(_page(client, card))

        assert _LEAD in _says(box)
        assert "already counted" not in _says(box)


class TestASaveItRefuses:
    """The box is drawn again in its place with why, and his answers stay."""

    @pytest.mark.usefixtures("ticked")
    def test_unanswered(self, client, card, payment):
        """It says so, and the cursor is on the first answer."""
        again = _refused(client, card, _box(_page(client, card)))

        assert _LEAD in _says(again)
        assert _UNANSWERED in _says(again)
        assert "autofocus" in again
        assert _saved(client, again, **_says_yes(again, payment)).status_code == 204

    @pytest.mark.usefixtures("ticked")
    def test_a_yes_with_no_amount(self, client, card, payment, ends_at):
        """The Yes stays chosen, its reason beside it."""
        box = _box(_page(client, card))
        blank = {**_says_yes(box, payment), f"payment_amount-{payment.id}": ""}

        again = _refused(client, card, box, **blank)

        assert "Enter the amount you sent. It must be more than $0.00." in _says(again)
        assert " checked" in again
        typed = {f"payment_amount-{payment.id}": "600.00"}
        assert _saved(client, again, **typed).status_code == 204
        assert ends_at() == Decimal("150.00")

    @pytest.mark.usefixtures("ticked")
    def test_another_balance_typed_since_for_the_same_day(self, client, card, payment):
        """$300.00 stands, not the page's $250.00: it is kept, and the box asks about it."""
        box = _box(_page(client, card))
        _true_up(card, "300.00", _JAN_28)

        again = _refused(client, card, box, **_says_yes(box, payment))

        assert _stored(card)[-1] == (_JAN_28, Decimal("-300.00"))
        assert (
            "this page was out of date. The balance it asked about is no longer the last one "
            "typed for this card."
        ) in _says(again)
        # Lower by 850 - 250 = $600.00 as the first was typed, less the $50.00 the second rose.
        assert "You typed $300.00 owed for Jan 28 . Counting the balances" in _says(again)
        assert "come down $550.00 more than your records explain" in _says(again)
        assert _saved(client, again, **_says_yes(again, payment)).status_code == 204
        assert event_of(payment).amount == Decimal("550.00")

    @pytest.mark.usefixtures("ticked")
    def test_nothing_is_left_to_ask(self, client, card, payment):
        """$850.00 typed since, what the records come to: it says so and asks nothing."""
        box = _box(_page(client, card))
        _true_up(card, "850.00", _JAN_28)

        again = _refused(client, card, box, **_says_yes(box, payment))

        assert "this page was out of date." in _says(again)
        assert "payment_answer-" not in again
        assert "You typed" not in _says(again)
        assert _SAVE not in _says(again)
        assert _box(_page(client, card)) is None

    @pytest.mark.usefixtures("ticked")
    @pytest.mark.parametrize("named", ["", "0", "none", None])
    def test_a_form_naming_no_balance(self, client, card, payment, named):
        """Refused as an old page's is."""
        posted = press(
            _box(_page(client, card)), _SAVE,
            **_says_yes(_box(_page(client, card)), payment),
        ).posted
        posted.pop("balance_id")
        if named is not None:
            posted["balance_id"] = [named]

        response = client.post(f"/accounts/{card.id}/card/balance-answer", data=MultiDict(posted))

        db.session.expire_all()
        assert response.status_code == 400
        assert is_projected(payment)

    @pytest.mark.usefixtures("ticked")
    @pytest.mark.parametrize("already_in", [True, False])
    def test_sent_twice_it_is_recorded_once(self, client, card, payment, already_in):
        """The second press of one page changes nothing and is no error."""
        box = _box(_page(client, card))
        said = _says_yes(box, payment) if already_in else _choice(box, payment, "out")
        assert _saved(client, box, **said).status_code == 204
        before = all_events()

        assert _saved(client, box, **said).status_code == 204

        assert all_events() == before

    @pytest.mark.usefixtures("ticked")
    def test_a_payment_planned_since_is_none_of_its_business(
        self, client, seed_user, seed_periods, card, payment,
    ):
        """The $600.00 explained in another tab, and $75.00 planned: the old page's Save is fine.

        With nothing left unexplained the page asks about no payment, so the second Save is
        not refused over one it never showed.
        """
        box = _box(_page(client, card))
        said = _says_yes(box, payment)
        assert _saved(client, box, **said).status_code == 204
        _one_off(seed_user, card, seed_periods[1], "75.00", _JAN_28)

        assert _saved(client, box, **said).status_code == 204

    @pytest.mark.usefixtures("ticked")
    def test_refused_halfway_it_keeps_nothing(self, seed_user, seed_periods, card, payment):
        """The first Yes is recorded and the second is sent after the balance: neither stands."""
        extra = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_26)
        said = {
            extra.id: PaymentAnswer(f"{extra.version_id}-200.00", True, _JAN_26),
            payment.id: PaymentAnswer(
                f"{payment.version_id}-400.00", True, _JAN_30, amount=Decimal("400.00"),
            ),
        }

        with pytest.raises(PaymentsUnanswered, match="cannot be in the balance you typed"):
            answer_for_the_last_balance(card, _last_balance(card), said)

        # Committed, so a write only flushed would show.
        db.session.commit()
        db.session.expire_all()
        assert is_projected(extra) and is_projected(payment)


class TestBesideTheWindow:
    """The window opens over this page, which can be asking about the same payment."""

    @pytest.mark.usefixtures("ticked")
    def test_no_control_of_one_is_the_others(self, client, card, payment):
        """Each label and each box a Yes opens is found by an id of its own."""
        def controls(html):
            """The ids in *html* that name the payment."""
            return set(re.findall(rf'id="([^"]*-{payment.id}(?:-[^"]*)?)"', html))

        on_the_page = controls(_box(_page(client, card)))
        in_the_window = controls(_window(client, card, "240.00"))

        assert on_the_page and in_the_window
        assert not on_the_page & in_the_window


class TestWhoseItIs:
    """The answer's own address: this owner's cards alone."""

    def test_another_owners_card(self, client, second_user_card):
        """404, as for one that does not exist."""
        for account_id in (second_user_card.id, 999999999):
            response = client.post(f"/accounts/{account_id}/card/balance-answer", data={})
            assert response.status_code == 404

    @pytest.fixture(name="second_user_card")
    def _second_user_card(self, seed_second_user):
        """Another owner's card."""
        card = _dormant_card(seed_second_user)
        db.session.commit()
        return card

    @pytest.mark.usefixtures("ticked")
    def test_an_account_that_is_no_card(self, client, seed_user, card):
        """404 for checking, where the same address answers for the card."""
        door = "/accounts/{}/card/balance-answer"
        assert client.post(door.format(seed_user["account"].id), data={}).status_code == 404
        assert client.post(door.format(card.id), data={}).status_code == 400
