"""A card paid from an account just opened: its opening, then the last balance typed for it.

step#7251, by the Decision that a No about the first asks about the second (ruling#6763).

**The example**, made up.  Spare is opened with $500.00 on Jan 13, and $200.00 is planned to go
from it to a card that day.  On Jan 15 $500.00 is typed for Spare again, and the $800.00 the card
owes has the payment.  By hand, with what "Does your bank agree?" says of Jan 15's $500.00:

* already out of the first $500.00, and so of both: Spare holds $500.00, nothing unexplained;
* not out of the first, already out of Jan 15's: it holds 500 - 200 = $300.00, so $200.00 of the
  $500.00 typed is unexplained;
* out of neither: it holds $300.00, and the $500.00 still had the $200.00, so nothing is.

**The failing control** is the tree before the piece.  It never asked about Jan 15's, and left
$200.00 unexplained for the third as well.

Every press sends what the page drew, with the questions a script opens and shuts read as it
leaves them.  Both balances are $500.00, so the words alone tell the two questions apart
(ruling#7408, ruling#6763): :func:`test_the_words_tell_the_two_apart` holds each place to them.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_anchor_service import apply_anchor_true_up
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._card_charges import plan_charge
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._form_controls import BrowserHoldsThePress, press
from tests._statement_forms import reconcile_form_fields
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_via_service, left_unexplained
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _refused,
    _window,
    _yes,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import _typed
from tests.test_routes.test_an_unpaid_payment_asks_before_paid import _popup, _pressed
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_statement_reconcile.test_a_match_asks_about_a_payment import (
    _Reconcile,
)

_JAN_3, _JAN_13, _JAN_15 = date(2026, 1, 3), date(2026, 1, 13), date(2026, 1, 15)

_GONE, _OUT_OF_THE_SECOND = ("500.00", "0.00"), ("300.00", "200.00")
_STILL_TO_GO = ("300.00", "0.00")

#: Out of the first; out of the second, or ``None`` where it is not asked; and what Spare then
#: holds, with what is unexplained.
_THREE = pytest.mark.parametrize("first, second, comes_to", [
    (True, None, _GONE), (False, True, _OUT_OF_THE_SECOND), (False, False, _STILL_TO_GO),
])


@pytest.fixture(name="today", autouse=True)
def _on_jan_15():
    """Today is Jan 15, from before the client signs in."""
    with _held_at(_JAN_15):
        yield


class _Spare:
    """The example, with the card's own balance still to be typed."""

    def __init__(self, client, seed_user, paychecks):
        """Open the accounts, plan the payment and type Jan 15's $500.00 for Spare."""
        self.client, self.seed_user, self.paychecks = client, seed_user, paychecks
        self.card = a_visa(seed_user)
        plan_charge(seed_user, self.card, paychecks[0], "1000.00", _JAN_3)
        self.account = create_account_via_service(
            seed_user, db.session, "Savings", "Spare", Decimal("500.00"), _JAN_13,
        )
        self.row = one_off_payment(seed_user, self.card, paychecks[0], "200.00", _JAN_13)
        transfer_service.update_transfer(
            self.row.id, self.row.user_id, from_account_id=self.account.id,
        )
        db.session.commit()
        apply_anchor_true_up(
            account=self.account, new_balance=Decimal("500.00"), observed_on=_JAN_15,
        )

    @property
    def first(self):
        """The id of the $500.00 Spare was opened with."""
        return cash_ledger.account_opening_fact(self.account.id).balance_id

    @property
    def second(self):
        """The id of Jan 15's."""
        return cash_ledger.governing_anchor(self.account.id).anchor_id

    @property
    def cards(self):
        """The id of the last balance typed for the card."""
        return cash_ledger.governing_anchor(self.card.id).anchor_id

    def has_it(self):
        """Type the $800.00 owed on the card for Jan 15, which the popup and a line ask about."""
        _typed(self.card, "800.00", _JAN_15)
        return self

    @property
    def comes_to(self):
        """What Spare holds at the end of Jan 15, and what its $500.00 leaves unexplained."""
        db.session.expire_all()
        ctx = BalanceContext.build(self.seed_user["user"].id)
        return tuple(str(figure) for figure in (
            balance_at(self.account, ctx, _JAN_15), left_unexplained(self.account, _JAN_15),
        ))

    def says(self, first=None, second=None, *, named):
        """The answers about Spare's two balances, by the names a page posts them under."""
        answers = zip(named, (self.first, self.second), (first, second))
        return {
            name: BalanceAnswer(balance, said).posted
            for name, balance, said in answers if said is not None
        }

    def in_popup(self, first=None, second=None, card=True):
        """What his answers post in the payment's popup."""
        return {
            "balance_answer": BalanceAnswer(self.cards, card).posted,
            **self.says(first, second, named=("opening_answer_from", "paying_balance_answer")),
        }

    def in_window(self, first=None, second=None, sent_on=None):
        """What they post in the window the card's balance opens."""
        return {
            **_yes(self.row, sent_on),
            **self.says(first, second, named=(
                f"payment_opening-{self.row.id}", f"payment_paying-{self.row.id}",
            )),
        }

    def on_line(self, line, first=None, second=None, card=None):
        """What they post on *line*'s card, as :class:`_Reconcile` takes them."""
        mine = f"{line.id}__{self.row.id}"
        said = {} if card is None else {
            f"balance_answer__{mine}": BalanceAnswer(self.cards, card).posted,
        }
        return {**said, **self.says(first, second, named=(
            f"opening_answer__{mine}__{self.first}", f"paying_balance_answer__{mine}",
        ))}

    def drawn(self, query=""):
        """The payment's popup."""
        return _popup(self.client, self.row, query).get_data(as_text=True)

    def not_yet(self):
        """Say No about the first in the popup, and about what the card owed when it was added."""
        _pressed(self.client, self.row, "Save", **self.in_popup(False, card=False))
        assert is_projected(self.row)
        return self

    def line(self, account, amount):
        """The $200.00 on *account*'s own statement of Jan 15, and its page with it ticked."""
        file = {} if account is self.account else {
            "source": StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        }
        shown = a_bank_line(
            self.seed_user, an_import(self.seed_user, account, **file),
            amount=amount, posted_on=_JAN_15, description="CARD PAYMENT",
        )
        db.session.commit()
        return shown, _Reconcile(self.client, account).picks(shown, amount)


@pytest.fixture(name="spare")
def _spare(auth_client, seed_user, seed_periods):
    """The example."""
    return _Spare(auth_client, seed_user, seed_periods)


def _asks_of_spare(page):
    """The questions *page* draws about Spare, as it words them, shut ones too."""
    legends = re.findall(r"<legend[^>]*>(.*?)</legend>", page, re.S)
    return [said for legend in legends if "Spare" in (said := " ".join(legend.split()))]


@pytest.mark.parametrize("place", ["popup", "popup once paid", "window", "line"])
def test_the_words_tell_the_two_apart(spare, place):
    """What he opened Spare with, by its day, and then what he typed for it since."""
    if place == "window":
        page = _window(spare.client, spare.card, "800.00")
    elif place == "line":
        line, reconcile = spare.has_it().line(spare.account, "-200.00")
        page = reconcile.pane(line)
    else:
        spare.has_it()
        if place == "popup once paid":
            _pressed(spare.client, spare.row, "Paid", **spare.in_popup(False, True))
        page = spare.drawn()

    assert _asks_of_spare(page) == [
        "Was it already out of the $500.00 you opened Spare with on Jan 13?",
        "Was it already out of the $500.00 you typed for Spare?",
    ]


def _drawn_open(page):
    """Whether *page* itself draws the second question open, before any script runs."""
    *_, second = re.findall(r"<fieldset[^>]*data-asks-payer[^>]*>", page)
    return "hidden" not in second


class TestInThePopup:
    """The payment's own popup."""

    @_THREE
    def test_the_answers(self, spare, first, second, comes_to):
        """Paid with them, and what was said shows as the popup opens again."""
        said = spare.has_it().in_popup(first, second)

        assert _pressed(spare.client, spare.row, "Paid", **said).status_code == 200

        assert not is_projected(spare.row)
        assert spare.comes_to == comes_to
        kept = press(spare.drawn(), "Save").posted
        assert kept.get("paying_balance_answer") == (
            None if second is None else [BalanceAnswer(spare.second, second).posted]
        )

    def test_the_second_waits_for_a_no(self, spare):
        """Hidden as it opens and under a Yes; under a No the browser holds Paid for it."""
        page = spare.has_it().drawn()

        assert "paying_balance_answer" not in press(page, "Save", **spare.in_popup(True)).posted
        with pytest.raises(BrowserHoldsThePress, match="paying_balance_answer"):
            press(page, "Paid", **spare.in_popup(False))
        with pytest.raises(AssertionError, match="offers no enabled 'paying_balance_answer'"):
            press(page, "Save", **spare.in_popup(True, False))

    def test_a_no_about_the_card_leaves_it_hidden(self, spare):
        """It is asked under a Yes about the card alone."""
        page = spare.has_it().drawn()

        assert "paying_balance_answer" not in press(
            page, "Paid", **spare.in_popup(False, card=False),
        ).posted

    def test_a_no_about_the_card_hides_it_once_paid(self, spare):
        """Both were answered, and the card's answer is changed: nothing more is said of Spare."""
        _pressed(spare.client, spare.row, "Paid", **spare.has_it().in_popup(False, True))
        page = spare.drawn()

        assert "paying_balance_answer" in press(page, "Save").posted
        assert "paying_balance_answer" not in press(
            page, "Save", balance_answer=BalanceAnswer(spare.cards, False).posted,
        ).posted

    def test_it_is_drawn_as_the_answers_leave_it(self, spare):
        """Shut until a Yes about the card and a No about the first are both saved."""
        drawn = [_drawn_open(spare.has_it().drawn())]
        _pressed(spare.client, spare.row, "Save", **spare.in_popup(False, card=False))
        drawn.append(_drawn_open(spare.drawn()))
        _pressed(spare.client, spare.row, "Paid", **spare.in_popup(None, False))
        drawn.append(_drawn_open(spare.drawn()))

        assert drawn == [False, False, True]

    def test_a_no_he_gave_before(self, spare):
        """Kept while unpaid, it is shut behind Change, and the second is asked by it."""
        spare.not_yet().has_it()
        with pytest.raises(BrowserHoldsThePress, match="paying_balance_answer"):
            press(spare.drawn(), "Paid", **spare.in_popup())

        _pressed(spare.client, spare.row, "Paid", **spare.in_popup(None, False))

        assert spare.comes_to == _STILL_TO_GO

    def test_the_second_changed_once_paid(self, spare):
        """Its popup draws both as they count, and the second is his to change and back."""
        _pressed(spare.client, spare.row, "Paid", **spare.has_it().in_popup(False, True))
        read = []
        for second in (False, True):
            _pressed(spare.client, spare.row, "Save", **spare.says(
                None, second, named=("opening_answer_from", "paying_balance_answer"),
            ))
            read.append(spare.comes_to)

        assert read == [_STILL_TO_GO, _OUT_OF_THE_SECOND]


class TestInTheWindow:
    """The window that opens as the card's $800.00 is typed."""

    @_THREE
    def test_the_answers(self, spare, first, second, comes_to):
        """Both under the Yes about the card."""
        window = _window(spare.client, spare.card, "800.00")

        saved = _answered(spare.client, window, **spare.in_window(first, second))

        assert saved.status_code == 200
        assert not is_projected(spare.row)
        assert spare.comes_to == comes_to

    def test_the_second_waits_for_a_no(self, spare):
        """Not posted under a Yes.  Under a No and unanswered it is asked again, nothing saved."""
        window = _window(spare.client, spare.card, "800.00")
        second = f"payment_paying-{spare.row.id}"
        assert second not in press(window, "Save balance", **spare.in_window(True)).posted
        with pytest.raises(AssertionError, match=f"offers no enabled '{second}'"):
            press(window, "Save balance", **spare.in_window(True, False))

        again = _refused(spare.client, spare.card, window, **spare.in_window(False))

        assert _drawn_open(again)
        assert "typed for Spare for Jan 15." in again
        assert is_projected(spare.row)
        assert second in press(again, "Save balance", **{
            second: BalanceAnswer(spare.second, True).posted,
        }).posted

    def test_sent_after_it_opened_asks_about_the_second_alone(self, spare):
        """Sent Jan 14, so the first $500.00 still held it, and Jan 15's did."""
        window = _window(spare.client, spare.card, "800.00")
        sent = {"sent_on": "2026-01-14"}
        with pytest.raises(AssertionError, match="offers no enabled 'payment_opening-"):
            press(window, "Save balance", **spare.in_window(False, False, **sent))

        saved = _answered(spare.client, window, **spare.in_window(None, False, **sent))

        assert saved.status_code == 200
        assert spare.comes_to == _STILL_TO_GO

    def test_what_he_said_is_kept_as_it_asks_again(self, spare):
        """The No is still picked, the second asked under it, and the cursor starts there."""
        window = _window(spare.client, spare.card, "800.00")
        sent = press(window, "Save balance", **spare.in_window(False, True))
        del sent.posted[f"payment_paying-{spare.row.id}"]

        response = sent.send(spare.client)

        assert response.status_code == 400
        page = response.get_data(as_text=True)
        assert f'value="{BalanceAnswer(spare.first, False).posted}" checked' in page
        assert page.count(" autofocus") == 1
        focused = page[:page.index(" autofocus")].rsplit("<input", 1)[1]
        assert f'name="payment_paying-{spare.row.id}"' in focused

    def test_nothing_said_of_either(self, spare):
        """The first is what he is told about, and where the cursor starts."""
        window = _window(spare.client, spare.card, "800.00")
        sent = press(window, "Save balance", **spare.in_window(True))
        del sent.posted[f"payment_opening-{spare.row.id}"]

        page = sent.send(spare.client).get_data(as_text=True)

        assert not _drawn_open(page)
        assert (
            "Nothing was saved. Say whether this payment was already out of the $500.00 you "
            "opened Spare with on Jan 13."
        ) in page
        assert f'name="payment_opening-{spare.row.id}"' in (
            page[:page.index(" autofocus")].rsplit("<input", 1)[1]
        )


class TestOnABankLine:
    """The Reconcile page, on Spare's own line of Jan 15 and on the card's."""

    @_THREE
    @pytest.mark.parametrize("whose", ["account", "card"])
    def test_the_answers(self, spare, whose, first, second, comes_to):
        """Each answer goes back open with the one it leads to until all are given."""
        spare.has_it()
        account, amount = getattr(spare, whose), "-200.00" if whose == "account" else "200.00"
        line, page = spare.line(account, amount)
        page.redraws(line, **spare.on_line(line, first, card=True))

        if second is not None:
            assert "already out of the balance you typed for Spare for Jan 15." in (
                page.applies(line)
            )
            assert is_projected(db.session.get(Transfer, spare.row.id))
        said = page.applies(line, **spare.on_line(line, None, second))

        assert "1 applied" in said
        assert spare.comes_to == comes_to

    def test_the_second_is_shut_until_both_lead_to_it(self, spare):
        """Drawn beside the first's No, it posts under that and a Yes about the card alone."""
        line, page = spare.has_it().line(spare.account, "-200.00")
        name = f"paying_balance_answer-{line.id}-{spare.row.id}"
        read = []
        for first, card in [(True, True), (False, False), (False, True)]:
            page.redraws(line, **spare.on_line(line, first, True, card=card))
            read.append((
                name in dict(reconcile_form_fields(page.page)), _drawn_open(page.page),
            ))

        assert read == [(False, False), (False, False), (True, True)]

    def test_two_payments_the_bank_took_as_one(self, spare):
        """$200.00 and $50.00 on one line of $250.00: each one's second stands by its own first."""
        other = one_off_payment(spare.seed_user, spare.card, spare.paychecks[0], "50.00", _JAN_13)
        transfer_service.update_transfer(
            other.id, other.user_id, from_account_id=spare.account.id,
        )
        line = a_bank_line(
            spare.seed_user, an_import(spare.seed_user, spare.account),
            amount="-250.00", posted_on=_JAN_15, description="CARD PAYMENT",
        )
        db.session.commit()
        page = _Reconcile(spare.has_it().client, spare.account)

        page.picks(line, "-200.00", "-50.00")

        drawn = [
            int(name.rsplit("-", 1)[1]) for name in re.findall(
                r'name="(paying_balance_answer-[^"]+)"[^>]*value="[^"]*"', page.page,
            )
        ]
        assert sorted(drawn) == [spare.row.id] * 2 + [other.id] * 2

    def test_a_no_he_gave_before(self, spare):
        """The first is not asked again, so the second stands under the Yes about the card."""
        spare.not_yet().has_it()
        line, page = spare.line(spare.account, "-200.00")
        assert "you opened Spare with" not in page.pane(line)

        said = page.applies(line, **spare.on_line(line, None, False, card=True))

        assert "1 applied" in said
        assert spare.comes_to == _STILL_TO_GO
