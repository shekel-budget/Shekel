"""Matching a bank line to a payment into a card asks whether the card's balance had it.

**ruling#6760** (developer 2026-12-24), task#6766.  Matching marks an unpaid payment Paid, and it
could have been sent before the balance typed for the card or after, so the Reconcile page asks
beside it, as the payment's popup does.

**The example he was shown**, made up.  Checking holds $1,000.00 and $800.00 is typed for the card
for Jan 17.  A $200.00 payment dated Jan 17 is then added, and matched to checking's line of
Jan 20.  By hand, with the card then paid off out of checking:

* sent after the $800.00 was typed: the card owes 800 - 200 = $600.00, checking holds
  1,000 - 200 = $800.00, and 800 - 600 = $200.00 is left;
* sent before: the card owes the $800.00, and 800 - 800 = $0.00 is left.

**The failing control** is the page before this step, which asked nothing and read $0.00 both ways.

Every press posts what the page rendered, with each pane put in it where htmx puts it.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from html import unescape

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._events import BankDay, HowKnown, entered_at, event_of, events_of, matches, side_on
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    left_unexplained,
    restate_opening_equity,
)
from tests.test_routes._statement_forms import (
    controls_inside_the_trigger,
    reconcile_form_fields,
    reconcile_offerable,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _checking_typed,
    _typed,
)
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import _balances, _payoff
from tests.test_services.test_card_payment_price import _card, _one_off, _spend
from tests.test_services.test_statement_match._builders import a_bank_line, an_import

from ._helpers import (
    PaneSpan,
    _apply_action,
    _card_markup,
    _choosing,
    _consent_options,
    _match_url,
    _open_url,
    _row_tokens,
    _url,
)

_JAN_3 = date(2026, 1, 3)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_30 = date(2026, 1, 30)

_ASKS = "Is this payment already in the $800.00 you typed for Jan 17?"
_ASKS_CHECKING = "Was it already out of the $2,000.00 you typed for Checking?"
_UNANSWERED = "is already in the balance you typed for it for Jan 17. Nothing was changed."
_UNANSWERED_CHECKING = (
    "was already out of the balance you typed for Checking for Jan 20. Nothing was changed."
)


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, from before the client signs in."""
    with _held_at(_JAN_22):
        yield


@pytest.fixture(name="client")
def _client(on_jan_22, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *on_jan_22* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """A card with $800.00 bought on it on Jan 3."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="balance")
def _the_balance(card):
    """$800.00 typed for the card for Jan 17; its id."""
    return _typed(card, "800.00", _JAN_17)


@pytest.fixture(name="payment")
def _the_payment(seed_user, seed_periods, card, balance):  # pylint: disable=unused-argument
    """$200.00 from checking to the card, dated Jan 17, added after the balance was typed.

    Pylint: ``unused-argument`` -- *balance* orders the typing before the payment.
    """
    return _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_17)


def _line(seed_user, amount="-200.00", on=_JAN_20, **line):
    """One line of checking's statement, committed."""
    shown = a_bank_line(
        seed_user, an_import(seed_user), amount=amount, posted_on=on, **line,
    )
    db.session.commit()
    return shown


def _water(seed_user, seed_periods):
    """A $45.00 bill of checking's, planned for Jan 18, committed."""
    bill = add_txn(
        db.session, seed_user, seed_periods[1], "Water", Decimal("45.00"), due_date=_JAN_18,
    )
    db.session.commit()
    return bill


def _cards_line(seed_user, card, on):
    """The $200.00 as the card's own statement shows it."""
    shown = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount="200.00", posted_on=on, description="CAPITAL ONE MOBILE PYMT",
        merchant="CAPITAL ONE MOBILE PYMT",
    )
    db.session.commit()
    return shown


def _says(page):
    """What *page* says, its spaces and entities read as a browser does."""
    return " ".join(unescape(page).split())


class _Reconcile:
    """An account's Reconcile page as its owner has it, script running.

    Attributes:
        page: What the browser holds now.
    """

    def __init__(self, client, account, tab=None):
        """Open *account*'s page."""
        self.client = client
        self.account_id = account.id
        response = client.get(_url(account.id, tab))
        assert response.status_code == 200
        self.page = response.get_data(as_text=True)

    def _card_fields(self, line):
        """What a redraw of *line*'s pane posts: its whole card (``closest .rec-card``)."""
        return reconcile_form_fields(_card_markup(self.page, line.id))

    def _choose(self, fields, name, value):
        """*fields* with *name* on *value*, which the page must offer."""
        offered = reconcile_offerable(self.page)
        assert (name, value) in offered, f"the page does not offer {name}={value}"
        return _choosing(fields, name, value)

    def picks(self, line, *amounts, **said):
        """Open *line*'s MATCH tab with exactly the rows of *amounts* ticked.

        Args:
            line: The bank line.
            amounts: The rows' amounts as the page signs them.
            said: Fields to choose before the redraw, ``__`` for ``-``.
        """
        self.redraws(line)
        tokens = [
            token for token in _row_tokens(self.page, line.id)
            if token.split(":")[2] in amounts
        ]
        assert len(tokens) == len(amounts), _row_tokens(self.page, line.id)
        fields = [
            pair for pair in self._card_fields(line) if pair[0] != f"rows-{line.id}"
        ] + [(f"rows-{line.id}", token) for token in tokens]
        self.redraws(line, fields, **said)
        return self

    def redraws(self, line, fields=None, **said):
        """Put the pane the server answers *line*'s card with where htmx puts it."""
        fields = self._card_fields(line) if fields is None else fields
        for name, value in said.items():
            fields = self._choose(fields, name.replace("__", "-"), value)
        response = self.client.post(
            _match_url(self.account_id, line.id),
            data=MultiDict([("csrf_token", "x")] + fields),
        )
        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        start, end = PaneSpan(line.id, self.page).span
        self.page = self.page[:start] + response.get_data(as_text=True) + self.page[end:]

    def pane(self, line):
        """What *line*'s card says."""
        return _says(_card_markup(self.page, line.id))

    def applies(self, *lines, script=True, **said):
        """OK *lines* on MATCH with *said* chosen, press Apply, and hold what answers.

        Returns:
            What the page says.
        """
        fields = reconcile_form_fields(self.page)
        for line in lines:
            fields = self._choose(fields, f"verb-{line.id}", "match")
            assert ("ok", str(line.id)) in reconcile_offerable(self.page)
            fields.append(("ok", str(line.id)))
        for name, value in said.items():
            fields = self._choose(fields, name.replace("__", "-"), value)
        response = self.client.post(
            _apply_action(self.page), data=MultiDict([("csrf_token", "x")] + fields),
            headers={"HX-Request": "true"} if script else {},
        )
        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        self.page = response.get_data(as_text=True)
        db.session.expire_all()
        return _says(self.page)


def _on_card(line, payment, balance, already_in):
    """What choosing Yes or No about the card's *balance* posts on *line*'s card."""
    return {
        f"balance_answer__{line.id}__{payment.id}": BalanceAnswer(balance, already_in).posted,
    }


def _on_checking(line, payment, balance, already_out):
    """What the answer about checking's *balance* posts there."""
    return {
        f"paying_balance_answer__{line.id}__{payment.id}":
            BalanceAnswer(balance, already_out).posted,
    }


def _holds(seed_user, card, on=_JAN_22):
    """``(checking, what the card owes)`` at the end of *on*, read on Jan 22."""
    db.session.expire_all()
    checking, held = _balances(seed_user, card, _JAN_22, on)
    return checking, -held


def _balance_of_checking(seed_user, on, holds="2000.00"):
    """*holds* typed for checking for *on*; its id."""
    _checking_typed(seed_user, holds, on)
    return cash_ledger.governing_anchor(seed_user["account"].id).anchor_id


class TestTheExample:
    """The table he was shown, by the page's own form."""

    @pytest.mark.parametrize(
        ("already_in", "owes", "left"),
        [(False, "600.00", "200.00"), (True, "800.00", "0.00")],
        ids=["sent after", "sent before"],
    )
    def test_the_answer_places_it(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, balance, payment, already_in, owes, left,
    ):
        """Checking 1,000 - 200 = $800.00 either way; the card by the answer.

        Pylint: ``too-many-arguments`` -- the five fixtures the example stands on, and its
        row of the table.
        """
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        assert _ASKS in page.pane(line)
        said = page.applies(line, **_on_card(line, payment, balance, already_in))

        assert "1 applied" in said
        assert side_on(event_of(payment), seed_user["account"]).bank_day == BankDay(
            _JAN_20, HowKnown.BANK,
        )
        checking, owed = _holds(seed_user, card)
        assert (checking, owed) == (Decimal("800.00"), Decimal(owes))
        assert checking - owed == Decimal(left)

    def test_neither_answer_is_chosen_for_him(self, client, seed_user, balance, payment):
        """Both are offered, about that balance, and none is drawn picked."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00").page
        name = f"balance_answer-{line.id}-{payment.id}"

        assert {value for field, value in reconcile_offerable(page) if field == name} == {
            BalanceAnswer(balance, True).posted, BalanceAnswer(balance, False).posted,
        }
        assert name not in dict(reconcile_form_fields(page))


class TestUnanswered:
    """No answer: that match alone is refused, and its card comes back asking."""

    @pytest.fixture(name="bill")
    def _bill(self, seed_user, seed_periods):
        """A $45.00 bill of checking's, and the bank line it is."""
        bill = _water(seed_user, seed_periods)
        return bill, _line(seed_user, "-45.00", _JAN_20, description="CITY WATER")

    def test_the_others_are_recorded(self, client, seed_user, card, payment, bill):
        """The bill's match applies.  The payment stays unpaid, and nothing of it is written."""
        paid, water = bill
        line = _line(seed_user, sequence_in_group=1)
        page = _Reconcile(client, seed_user["account"])
        page.picks(water, "-45.00").picks(line, "-200.00")
        said = page.applies(line, water)

        assert "1 applied, 1 refused" in said
        assert _UNANSWERED in said
        # Its card is open on the question, which a reload would shut.
        assert "Reload the page" not in said
        assert is_projected(payment) and payment.after_balance_id is None
        assert events_of(payment) == ()
        assert not is_projected(paid) and len(matches()) == 1
        # 1,000 - 45 = $955.00, the payment still to leave.
        assert _holds(seed_user, card) == (Decimal("955.00"), Decimal("800.00"))

    @pytest.mark.parametrize("script", [True, False], ids=["script", "no script"])
    def test_its_card_comes_back_open_and_the_next_press_records_it(
        self, client, seed_user, card, balance, payment, script,
    ):  # pylint: disable=too-many-arguments
        """Open on MATCH, its row still ticked, the question under it, its OK off.

        Pylint: ``too-many-arguments`` -- the fixtures, and whether script runs.
        """
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        page.applies(line, script=script)

        markup = _card_markup(page.page, line.id)
        fields = reconcile_form_fields(markup)
        assert f'id="rec-card-{line.id}"\n         open' in markup
        assert (f"verb-{line.id}", "match") in fields
        assert len([name for name, _ in fields if name == f"rows-{line.id}"]) == 1
        assert "ok" not in dict(fields)
        assert _ASKS in page.pane(line)
        # A page that runs script can search for more rows; one that runs none lists them all.
        assert (f"q-{line.id}" in dict(fields)) is script

        said = page.applies(
            line, script=script, **_on_card(line, payment, balance, False),
        )
        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("600.00"))

    def test_with_no_script_and_nothing_opened(self, client, seed_user, payment):
        """The suggested match pressed from the page as it loads: its card asks then."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"])
        said = page.applies(line, script=False)

        assert _UNANSWERED in said
        assert _ASKS in page.pane(line)
        assert is_projected(payment)

    def test_refused_for_anything_else_comes_back_shut(
        self, client, seed_user, balance, payment,
    ):
        """The payment changed under the page: the receipt says so, and the card is as new."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        db.session.get(Transfer, payment.id).version_id += 1
        db.session.commit()
        said = page.applies(line, **_on_card(line, payment, balance, False))

        assert "1 refused" in said
        assert _UNANSWERED not in said
        assert f'id="rec-card-{line.id}"\n         open' not in page.page
        assert is_projected(payment)

    def test_a_balance_typed_since(self, client, seed_user, card, balance, payment):
        """The answer was about the $800.00.  $700.00 typed since is asked about, unanswered."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        newer = _typed(card, "700.00", _JAN_18)
        said = page.applies(line, **_on_card(line, payment, balance, True))

        assert "another balance has been typed for" in said
        assert "Reload the page" not in said
        assert is_projected(payment)
        assert "already in the $700.00 you typed for Jan 18?" in page.pane(line)
        name = f"balance_answer-{line.id}-{payment.id}"
        assert name not in dict(reconcile_form_fields(page.page))

        page.applies(line, **_on_card(line, payment, newer, False))
        # Sent after the $700.00: 700 - 200 = $500.00.
        assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("500.00"))


class TestWhichLinesAsk:
    """The line's own day answers for some."""

    @pytest.mark.parametrize("on", [_JAN_16, _JAN_15], ids=["the day before", "two before"])
    def test_a_line_from_before_the_balance(self, client, seed_user, card, payment, on):
        """The bank had taken it by then, so the $800.00 had it: nothing asked, $800.00."""
        line = _line(seed_user, on=on)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        assert "Is this payment already in" not in page.pane(line)
        said = page.applies(line)

        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("800.00"))
        assert not is_projected(payment)

    def test_a_line_of_the_balances_own_day(self, client, seed_user, payment):
        """That day does not say which came first, so it is asked."""
        line = _line(seed_user, on=_JAN_17)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        assert _ASKS in page.pane(line)
        assert _UNANSWERED in page.applies(line)
        assert is_projected(payment)

    @pytest.mark.parametrize(
        ("already_in", "owes"), [(False, "600.00"), (True, "800.00")],
    )
    def test_the_cards_own_line_that_day(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, balance, payment, already_in, owes,
    ):
        """On the card's page: its line of Jan 17 is asked about the same way.

        Pylint: ``too-many-arguments`` -- the fixtures, and the answer with what it owes.
        """
        line = _cards_line(seed_user, card, _JAN_17)
        page = _Reconcile(client, card).picks(line, "200.00")
        assert _ASKS in page.pane(line)
        said = page.applies(line, **_on_card(line, payment, balance, already_in))

        assert "1 applied" in said
        assert _holds(seed_user, card)[1] == Decimal(owes)

    def test_the_cards_own_line_of_a_later_day(self, client, seed_user, card, payment):
        """The card took it on Jan 20, after the $800.00: nothing asked, 800 - 200 = $600.00."""
        line = _cards_line(seed_user, card, _JAN_20)
        page = _Reconcile(client, card).picks(line, "200.00")
        assert "Is this payment already in" not in page.pane(line)
        said = page.applies(line)

        assert "1 applied" in said
        assert _holds(seed_user, card)[1] == Decimal("600.00")
        assert not is_projected(payment)

    def test_a_payment_he_said_no_about(self, client, seed_user, card, balance, payment):
        """Answered already: nothing asked, and it comes off after the balance, $600.00."""
        payment.after_balance_id = balance
        db.session.commit()
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        assert "Is this payment already in" not in page.pane(line)
        said = page.applies(line)

        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("600.00"))

    def test_a_payment_with_no_date(self, client, seed_user, seed_periods, card, balance):
        """In Jan 2's paycheck, which ends before the balance: a Yes keeps it in, $800.00."""
        payment = _one_off(seed_user, card, seed_periods[0], "200.00", None)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        said = page.applies(line, **_on_card(line, payment, balance, True))

        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("800.00"))

    def test_a_payment_with_a_date_keeps_it(self, client, seed_user, seed_periods, card, balance):
        """Dated Jan 15: a Yes leaves the card that day, never the $800.00's or the bank line's."""
        payment = _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_15)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        said = page.applies(line, **_on_card(line, payment, balance, True))

        assert "1 applied" in said
        assert side_on(event_of(payment), card).bank_day == BankDay(_JAN_15, HowKnown.WORKED_OUT)


class TestUnderAYes:
    """What checking's own last balance leaves to say (ruling#6763).

    Checking's records hold $2,000.00 and the same is typed for it, so it holds
    2,000 - 200 = $1,800.00 once the payment is matched, whatever is answered: a balance
    typed for it is a check (step#1226).  The answer decides what the $2,000.00 is
    compared with: already out of it, the $1,800.00, so $200.00 is unexplained; not yet,
    the $2,000.00, so nothing is.
    """

    @pytest.fixture(autouse=True)
    def _checking_holds_2000(self, seed_user):
        """Checking's books open with the $2,000.00 every case types."""
        restate_opening_equity(db.session, seed_user["account"], Decimal("2000.00"))
        db.session.commit()

    @pytest.mark.parametrize(
        ("already_out", "unexplained"), [(True, "200.00"), (False, "0.00")],
    )
    def test_a_line_of_that_balances_day(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, balance, payment, already_out, unexplained,
    ):
        """$2,000.00 typed for checking on Jan 20, the line's day: out of it, or not yet.

        Pylint: ``too-many-arguments`` -- the fixtures, and the answer with what it leaves.
        """
        checking = _balance_of_checking(seed_user, _JAN_20)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        said = page.applies(line, **_on_card(line, payment, balance, True))
        assert _UNANSWERED_CHECKING in said
        assert is_projected(payment) and events_of(payment) == ()
        # Back with the Yes still chosen, and what it goes on to ask.
        assert _ASKS_CHECKING in page.pane(line)
        fields = dict(reconcile_form_fields(page.page))
        assert fields[f"balance_answer-{line.id}-{payment.id}"] == (
            BalanceAnswer(balance, True).posted
        )

        said = page.applies(line, **_on_checking(line, payment, checking, already_out))
        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("1800.00"), Decimal("800.00"))
        assert left_unexplained(seed_user["account"]) == Decimal(unexplained)

    @pytest.mark.parametrize(
        ("typed_on", "unexplained"), [(_JAN_18, "0.00"), (_JAN_21, "200.00")],
        ids=["typed before the line", "typed after it"],
    )
    def test_a_line_of_another_day(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, balance, payment, typed_on, unexplained,
    ):
        """The bank took it on Jan 20: after Jan 18's $2,000.00, and inside Jan 21's.

        Pylint: ``too-many-arguments`` -- the fixtures, and the balance's day with what it leaves.
        """
        _balance_of_checking(seed_user, typed_on)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        assert "Was it already out of" not in page.pane(line)
        said = page.applies(line, **_on_card(line, payment, balance, True))

        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("1800.00"), Decimal("800.00"))
        assert left_unexplained(seed_user["account"]) == Decimal(unexplained)

    def test_under_a_no_it_is_not_asked(self, client, seed_user, card, balance, payment):
        """Sent after the card's balance: checking's is not asked about, and it is $600.00."""
        _balance_of_checking(seed_user, _JAN_20)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        said = page.applies(line, **_on_card(line, payment, balance, False))

        assert "1 applied" in said
        assert _holds(seed_user, card)[1] == Decimal("600.00")

    def test_a_no_ignores_what_a_yes_had_said(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, card, balance,
    ):
        """With no script a Yes changed to No still posts what it had said of checking.

        The No alone counts, so the card owes 800 - 200 = $600.00 and nothing is kept of
        checking's $2,000.00 of Jan 20.  Recorded after it had matched, the payment is new
        spending (step#1226's Decision).  Recorded before it, it was out of it, and $200.00
        is unexplained, where the No about checking, had it been kept, would still say $0.00.

        Pylint: ``too-many-arguments`` -- the fixtures the payment stands on.
        """
        payment = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_17)
        checking = _balance_of_checking(seed_user, _JAN_20)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        said = page.applies(
            line, script=False, **_on_card(line, payment, balance, False),
            **_on_checking(line, payment, checking, False),
        )

        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("1800.00"), Decimal("600.00"))
        assert left_unexplained(seed_user["account"]) == Decimal("0.00")
        entered_at(event_of(payment), datetime(2026, 1, 20, 5, 30, tzinfo=timezone.utc))
        db.session.commit()
        assert left_unexplained(seed_user["account"]) == Decimal("200.00")

    def test_another_balance_typed_for_checking_since(
        self, client, seed_user, balance, payment,
    ):
        """$2,100.00 typed over the $2,000.00 he answered about: refused, and asked of it."""
        older = _balance_of_checking(seed_user, _JAN_20)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        _balance_of_checking(seed_user, _JAN_20, "2100.00")
        said = page.applies(
            line, **_on_card(line, payment, balance, True),
            **_on_checking(line, payment, older, True),
        )

        assert "another balance has been typed for Checking" in said
        assert is_projected(payment)
        assert "already out of the $2,100.00 you typed for Checking?" in page.pane(line)
        fields = dict(reconcile_form_fields(page.page))
        # The Yes about the card still stands; what is asked of checking is new.
        assert fields[f"balance_answer-{line.id}-{payment.id}"] == (
            BalanceAnswer(balance, True).posted
        )
        assert f"paying_balance_answer-{line.id}-{payment.id}" not in fields

    def test_the_cards_own_line(self, client, seed_user, card, balance, payment):
        """Its line of Jan 17 says nothing of checking's bank, so checking's $2,000.00 is asked."""
        checking = _balance_of_checking(seed_user, _JAN_20)
        line = _cards_line(seed_user, card, _JAN_17)
        page = _Reconcile(client, card).picks(line, "200.00")
        assert _ASKS_CHECKING in page.pane(line)
        page.applies(
            line, **_on_card(line, payment, balance, True),
            **_on_checking(line, payment, checking, False),
        )

        assert _holds(seed_user, card, _JAN_20) == (Decimal("1800.00"), Decimal("800.00"))
        assert left_unexplained(seed_user["account"]) == Decimal("0.00")


class TestAnAutomaticPayment:
    """The payoff the card works out, which came after the balance until its amount is another."""

    @pytest.fixture(name="payoff")
    def _payoff_of_jan_16(self, seed_user, card, balance):  # pylint: disable=unused-argument
        """The card's payoff dated Jan 16, asking the $800.00.

        Pylint: ``unused-argument`` -- *balance* orders the typing before the payoff.
        """
        row = _row_of(_payoff(seed_user, card), _JAN_16)
        db.session.commit()
        return row

    def test_at_the_amount_it_works_out(self, client, seed_user, card, payoff):
        """$800.00 left on Jan 20: nothing asked, and the card owes 800 - 800 = $0.00."""
        line = _line(seed_user, "-800.00")
        page = _Reconcile(client, seed_user["account"]).picks(line, "-800.00")
        assert "Is this payment already in" not in page.pane(line)
        said = page.applies(line)

        assert "1 applied" in said
        assert not is_projected(payoff)
        assert _holds(seed_user, card) == (Decimal("200.00"), Decimal("0.00"))

    @pytest.mark.parametrize(
        ("already_in", "owes"), [(False, "500.00"), (True, "800.00")],
    )
    def test_at_the_banks_amount(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, balance, payoff, already_in, owes,
    ):
        """$300.00 left: asked under writing it.  After: 800 - 300 = $500.00.  Before: $800.00.

        Pylint: ``too-many-arguments`` -- the fixtures, and the answer with what it owes.
        """
        line = _line(seed_user, "-300.00")
        page = _Reconcile(client, seed_user["account"]).picks(line, "-800.00")
        [writes] = _consent_options(page.page, line.id)
        consent = {f"consent__{line.id}": writes}
        # Drawn waiting under the act that writes the $300.00, so nothing is asked before it.
        assert (
            f'data-shown-by="consent-{line.id}-1" hidden disabled>'
        ) in page.pane(line)

        said = page.applies(line, **consent)
        assert _UNANSWERED in said
        assert is_projected(payoff) and events_of(payoff) == ()
        # Back with that act still picked, so the question stands open.
        assert f'data-shown-by="consent-{line.id}-1">' in page.pane(line)

        said = page.applies(line, **consent, **_on_card(line, payoff, balance, already_in))
        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("700.00"), Decimal(owes))

    def test_with_the_difference_left_open(self, client, seed_user, payoff):
        """Refused for the $500.00 between them: its question was never asked, so it is shut."""
        line = _line(seed_user, "-300.00")
        page = _Reconcile(client, seed_user["account"]).picks(line, "-800.00")
        said = page.applies(line)

        assert "1 refused" in said
        assert _UNANSWERED not in said
        assert f'id="rec-card-{line.id}"\n         open' not in page.page
        assert is_projected(payoff)


class TestASuggestedMatch:
    """One click posts no answer, so a suggestion that needs one offers none."""

    def _one_click(self, page, line):
        """Whether *line*'s card offers the one-click OK."""
        return "data-rec-one-click" in _card_markup(page.page, line.id)

    @pytest.mark.usefixtures("payment")
    def test_it_offers_no_one_click_ok_and_no_sweep(self, client, seed_user, seed_periods):
        """The payment's line needs its card opened; the bill's beside it does not."""
        _water(seed_user, seed_periods)
        water = _line(seed_user, "-45.00", _JAN_20, description="CITY WATER")
        line = _line(seed_user, sequence_in_group=1)
        page = _Reconcile(client, seed_user["account"])

        assert self._one_click(page, water)
        assert "data-sweep-class" in _card_markup(page.page, water.id)
        assert not self._one_click(page, line)
        assert "data-sweep-class" not in _card_markup(page.page, line.id)
        # Still a suggestion: it opens on MATCH, with the payment ticked.
        page.redraws(line)
        assert _ASKS in page.pane(line)

    def test_one_with_nothing_to_ask_keeps_it(self, client, seed_user, payment, balance):
        """The same payment once he has said No."""
        payment.after_balance_id = balance
        db.session.commit()
        line = _line(seed_user)

        assert self._one_click(_Reconcile(client, seed_user["account"]), line)

    def test_an_automatic_payment_at_its_own_amount_keeps_it(
        self, client, seed_user, card, balance,
    ):  # pylint: disable=unused-argument
        """$800.00 against the $800.00 the card works out asks nothing.

        Pylint: ``unused-argument`` -- *balance* orders the typing before the payoff.
        """
        _payoff(seed_user, card)
        line = _line(seed_user, "-800.00")

        assert self._one_click(_Reconcile(client, seed_user["account"]), line)

    def test_an_automatic_payment_near_it_does_not(
        self, client, seed_user, card, balance,
    ):  # pylint: disable=unused-argument
        """The bank's $800.10 to the Visa would be written over the $800.00, so that one asks.

        Pylint: ``unused-argument`` -- *balance* orders the typing before the payoff.
        """
        _payoff(seed_user, card)
        line = _line(seed_user, "-800.10", merchant=card.name)
        page = _Reconcile(client, seed_user["account"])

        fields = dict(reconcile_form_fields(_card_markup(page.page, line.id)))
        assert "-800.00" in fields[f"rows-{line.id}"], "the payoff was not suggested"
        assert not self._one_click(page, line)


class TestOnThePage:
    """Where the question is drawn, and what redraws it."""

    @pytest.mark.usefixtures("payment")
    def test_only_a_ticked_payment_asks(self, client, seed_user):
        """Its box unticked, the payment is still listed and asks nothing."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line)
        assert len(_row_tokens(page.page, line.id)) == 1
        assert "Is this payment already in" not in page.pane(line)

        page.picks(line, "-200.00")
        assert _ASKS in page.pane(line)

    def test_an_answer_outlives_a_redraw(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, balance, payment,
    ):
        """Ticking another row redraws the pane, with what was answered still chosen.

        Pylint: ``too-many-arguments`` -- the fixtures the two rows stand on.
        """
        _water(seed_user, seed_periods)
        line = _line(seed_user, "-245.00")
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        page.picks(line, "-200.00", "-45.00", **_on_card(line, payment, balance, False))

        fields = dict(reconcile_form_fields(page.page))
        assert fields[f"balance_answer-{line.id}-{payment.id}"] == (
            BalanceAnswer(balance, False).posted
        )
        assert "1 applied" in page.applies(line)
        assert not is_projected(payment)

    def test_an_answer_redraws_nothing(self, client, seed_user, payment):
        """The list redraws for its boxes and its search alone, which carry the mark."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        start, end = PaneSpan(line.id, page.page).span
        pane = page.page[start:end]
        answer = f"balance_answer-{line.id}-{payment.id}"

        assert controls_inside_the_trigger(pane) == {
            f"rows-{line.id}", f"q-{line.id}", answer,
        }
        for part in pane.split("hx-trigger=\"")[1].split("\"")[0].split(", "):
            assert part.split("target:")[1].endswith("[data-reprices]")
        # The redraw starts the list at its top, so it brings the row he ticked back.  It listens
        # as it is drawn, and a newer tick stops the read before it (step#7148, its decision of
        # 2026-12-26): held on the card, which no redraw replaces.
        assert pane.split("hx-swap=\"")[1].split("\"")[0] == (
            "outerHTML settle:0ms focus-scroll:true"
        )
        assert pane.split("hx-sync=\"")[1].split("\"")[0] == "closest .rec-card:replace"
        marked = [
            tag for tag in pane.split("<input")[1:] if "data-reprices" in tag.split(">")[0]
        ]
        assert len(marked) == len(_row_tokens(pane, line.id)) + 1
        assert not any(answer in tag.split(">")[0] for tag in marked)

    def test_the_browser_never_holds_apply_for_it(self, client, seed_user, payment):
        """Apply is every card's, so neither answer is ``required``."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00").page
        answers = [
            tag.split(">")[0] for tag in page.split("<input")[1:]
            if f"balance_answer-{line.id}-{payment.id}" in tag.split(">")[0]
        ]

        assert len(answers) == 2
        assert not any("required" in tag for tag in answers)

    def test_one_line_that_is_two_payments(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, card, balance, payment,
    ):
        """$275.00 left for the $200.00 and a $75.00: each asks, and each is placed by its own.

        The $200.00 was in the $800.00 and the $75.00 was not: 800 - 75 = $725.00, and
        checking is 1,000 - 275 = $725.00.

        Pylint: ``too-many-arguments`` -- the fixtures the two payments stand on.
        """
        other = _one_off(seed_user, card, seed_periods[1], "75.00", _JAN_17)
        line = _line(seed_user, "-275.00")
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00", "-75.00")
        assert page.pane(line).count(_ASKS) == 2
        said = page.applies(line, **_on_card(line, payment, balance, True))
        assert _UNANSWERED in said
        assert is_projected(payment) and is_projected(other)

        said = page.applies(line, **_on_card(line, other, balance, False))
        assert "1 applied" in said
        assert _holds(seed_user, card) == (Decimal("725.00"), Decimal("725.00"))

    def test_two_lines_that_could_be_it(self, client, seed_user, card, balance, payment):
        """One payment picked on two cards: each reads its own answer, and one records it.

        The $230.00 line's card says No and the $260.00 line's says nothing.  The first is
        recorded at the bank's amount: 1,000 - 230 = $770.00 and 800 - 230 = $570.00.
        """
        first = _line(seed_user, "-230.00")
        second = _line(seed_user, "-260.00", on=_JAN_21)
        page = _Reconcile(client, seed_user["account"])
        page.picks(first, "-200.00").picks(second, "-200.00")
        assert _ASKS in page.pane(first) and _ASKS in page.pane(second)
        writes = {
            f"consent__{line.id}": _consent_options(page.page, line.id)[0]
            for line in (first, second)
        }
        said = page.applies(
            first, second, **writes, **_on_card(first, payment, balance, False),
        )

        assert "1 applied, 1 refused" in said
        assert len(events_of(payment)) == 1
        assert _holds(seed_user, card) == (Decimal("770.00"), Decimal("570.00"))
        # The second card has nothing left to be told, so it comes back shut.
        assert "Is this payment already in" not in said

    def test_the_link_for_a_page_with_no_script(self, client, seed_user, balance, payment):
        """``?open=`` draws the suggested row ticked and asking; the press keeps the link."""
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"])
        page.page = client.get(
            _open_url(seed_user["account"].id, line.id),
        ).get_data(as_text=True)
        assert _ASKS in page.pane(line)
        assert _apply_action(page.page).endswith(f"?open={line.id}")

        page.applies(line, script=False)
        assert _apply_action(page.page).endswith(f"?open={line.id}")
        said = page.applies(line, script=False, **_on_card(line, payment, balance, True))
        assert "1 applied" in said


class TestACraftedAnswer:
    """A body no page renders."""

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("balance_answer-{line}-{payment}", "maybe"),
            ("balance_answer-{line}-0{payment}", "yes"),
            ("balance_answer-{line}-", "yes"),
        ],
        ids=["no answer", "a spelling of the id", "no payment"],
    )
    def test_it_is_refused_whole(self, client, seed_user, balance, payment, name, value):
        """400, and nothing is recorded.

        Pylint: ``too-many-arguments`` -- the fixtures, and the field.
        """
        # pylint: disable=too-many-arguments
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        posted = BalanceAnswer(balance, True).posted if value == "yes" else value
        response = client.post(_url(seed_user["account"].id), data=MultiDict(
            [("csrf_token", "x"), *reconcile_form_fields(page.page),
             ("ok", str(line.id)),
             (name.format(line=line.id, payment=payment.id), posted)],
        ))

        assert response.status_code == 400
        db.session.expire_all()
        assert is_projected(payment)

    def test_an_answer_about_a_row_not_in_the_match(
        self, client, seed_user, seed_periods, card, balance,
    ):  # pylint: disable=too-many-arguments
        """It answers for no payment of this match, so the one matched is still unanswered.

        Pylint: ``too-many-arguments`` -- the fixtures the two payments stand on.
        """
        payment = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_17)
        other = _one_off(seed_user, card, seed_periods[1], "75.00", _JAN_17)
        line = _line(seed_user)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
        response = client.post(_url(seed_user["account"].id), data=MultiDict(
            [("csrf_token", "x"), *reconcile_form_fields(page.page), ("ok", str(line.id)),
             (f"balance_answer-{line.id}-{other.id}", BalanceAnswer(balance, False).posted)],
        ))

        assert _UNANSWERED in _says(response.get_data(as_text=True))
        db.session.expire_all()
        assert is_projected(payment) and other.after_balance_id is None


def test_a_first_balance_put_right_later_is_not_asked_about(client, seed_user, seed_periods):
    """One planned past the paycheck after the card's last balance raises none on its line."""
    card = _card(seed_user)
    append_balance_assertion(
        db.session, card, Decimal("-800.00"),
        datetime(2026, 1, 15, 18, tzinfo=timezone.utc),
    )
    payment = _one_off(seed_user, card, seed_periods[2], "200.00", _JAN_30)
    line = _line(seed_user)
    page = _Reconcile(client, seed_user["account"]).picks(line, "-200.00")
    assert "Is this payment already in" not in page.pane(line)

    assert "1 applied" in page.applies(line)
    assert not is_projected(payment)
    # 800 - 200, the payment coming after it.
    assert _holds(seed_user, card) == (Decimal("800.00"), Decimal("600.00"))
