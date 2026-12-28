"""A Yes about a typed balance is stored, and the bank's line matched later does not undo it.

Plan step **step#6768**, its task#6849.  A bank line can post days after the balance that
already had the payment.  A No was stored; most doors stored no Yes, and the line's day then
took the payment off a second time.

**What asks follows what counts** (its task#6850): the Reconcile page judges the card's own
line by the day it says the money was sent, a popup goes on asking while a balance has the
payment, and the card's own list shows, ticked, one marked Paid from checking.

**The card's example**, made up: $1,000.00 bought on it on Jan 3, $200.00 sent from checking,
and $800.00 typed for Jan 17.  Its own line posts Jan 18.  By hand:

* already in it: the card owes the $800.00, on Jan 17 and after;
* not in it: 800 - 200 = $600.00 from Jan 18.

**Checking's**: its records hold $2,000.00, the same is typed for Jan 17, and its own line posts
Jan 18.  It holds 2,000 - 200 = $1,800.00 from Jan 18 whatever he says, a balance typed for it
being a check (ruling#5020, step#1226).  What he says decides what the $2,000.00 leaves
unexplained: already out of it, 2,000 - 1,800 = $200.00; not yet, nothing.

**The line says the money was sent on Jan 18 too** unless a case says otherwise, after the
balance, so nothing but his answer keeps the payment in it.  *The failing control* is the
tree before the task: $600.00 for every Yes, and nothing unexplained.

Every press posts what the page rendered.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum
from app.extensions import db
from app.services import cash_ledger, transfer_service
from app.services.balance_at import BalanceContext, records_balance_at
from app.services.statement_match import release_match
from app.services.transfer_service import SideDay
from tests._events import entered_at, event_of, matched, matches, unmatched
from tests._form_controls import press
from tests._test_helpers import an_observed_day, left_unexplained, restate_opening_equity
from tests.test_routes._statement_forms import with_the_banks_boxes_open
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _window,
    _yes,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _chosen,
    _List,
    _not_yet_in,
    _said,
    _typed,
)
from tests.test_routes.test_a_yes_asks_about_the_paying_account import (
    _asked,
    _balance_typed,
    _paying,
)
from tests.test_routes.test_an_unpaid_payment_asks_before_paid import _popup, _pressed
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_statement_reconcile._helpers import _card_markup
from tests.test_routes.test_statement_reconcile.test_a_match_asks_about_a_payment import (
    _on_card,
    _on_checking,
    _Reconcile,
)
from tests.test_routes.test_the_cards_list_shows_payments_marked_paid import (
    _field,
    _list,
    _save,
    _shown,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_card_payment_price import _card, _one_off, _spend
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    accepted_acts,
    an_import,
)

_JAN = {day: date(2026, 1, day) for day in range(1, 32)}


@dataclass(frozen=True)
class _Owner:
    """The example as its owner has it before anybody is asked.

    Attributes:
        client: Their browser.
        seed: The seeded owner.
        card: The card, $1,000.00 bought on it.
        payment: The $200.00, planned for Jan 17 and unpaid.
    """

    client: Any
    seed: dict
    card: Any
    payment: Any

    @property
    def checking(self):
        """The account that pays."""
        return self.seed["account"]

    @property
    def card_balance(self):
        """The id of the last balance typed for the card."""
        return cash_ledger.governing_anchor(self.card.id).anchor_id

    def presses(self, says, **typed):
        """Press *says* on the payment's popup with *typed*, and expect it saved."""
        response = _pressed(self.client, self.payment, says, **typed)
        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        return response

    def pays_on_jan_17(self):
        """Mark the payment Paid on Jan 17, a day the client's sign-in does not reach."""
        with _held_at(_JAN[17]):
            transfer_service.settle_transfer(self.payment.id, self.payment.user_id)
            db.session.commit()

    def line(self, account, *, posted=18, sent=None):
        """The $200.00 on *account*'s own statement, stated sent on the day it posted."""
        on_the_card = account.id == self.card.id
        source = (
            StatementSourceEnum.CAPITAL_ONE_CARD_OFX if on_the_card
            else StatementSourceEnum.SECU_CHECKING_CSV
        )
        shown = a_bank_line(
            self.seed, an_import(self.seed, account, source=source),
            amount="200.00" if on_the_card else "-200.00",
            posted_on=_JAN[posted], transaction_on=_JAN[sent or posted],
        )
        db.session.commit()
        return shown

    def matches(self, account, line, **said):
        """Match *line* to the payment on *account*'s Reconcile page, answering *said*."""
        page = _Reconcile(self.client, account).picks(
            line, "200.00" if account.id == self.card.id else "-200.00",
        )
        assert "1 applied" in page.applies(line, **said)

    def owes(self, *days):
        """What the card owes at the end of each of *days*, read on Jan 22."""
        return [str(-self._holds(day)[1]) for day in days]

    def has(self, *days):
        """What checking holds at the end of each of *days*, read on Jan 22."""
        return [str(self._holds(day)[0]) for day in days]

    def leaves(self):
        """What the last balance typed for checking leaves unexplained, read on Jan 22."""
        db.session.expire_all()
        return str(left_unexplained(self.checking, _JAN[22]))

    def types_what_checking_holds(self):
        """$2,000.00 typed for checking for Jan 17, which its records hold too; its id."""
        restate_opening_equity(db.session, self.checking, Decimal("2000.00"))
        return _balance_typed(self.seed, "2000.00", _JAN[17])

    def _holds(self, day):
        """Both accounts' balances at the end of *day*."""
        db.session.expire_all()
        return _balances(self.seed, self.card, _JAN[22], _JAN[day])


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, from before the client signs in."""
    with _held_at(_JAN[22]):
        yield


@pytest.fixture(name="owner")
def _the_owner(on_jan_22, request, seed_user, seed_periods):  # pylint: disable=unused-argument
    """The example, nothing typed yet.

    Pylint: ``unused-argument`` -- *on_jan_22* orders the clock before the sign-in.
    """
    client = request.getfixturevalue("auth_client")
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "1000.00", _JAN[3])
    payment = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN[17])
    return _Owner(client, seed_user, card, payment)


def _in_the_popup(owner, already_in):
    """The balance typed, then the unpaid payment answered in its popup."""
    said = {"balance_answer": _said(_typed(owner.card, "800.00", _JAN[17]), already_in)}
    if already_in:
        said["balance_sent_on"] = "2026-01-17"
    owner.presses("Save", **said)


def _in_the_window(owner, already_in):
    """The balance typed, and the payment answered in the window that opens."""
    assert already_in
    window = _window(owner.client, owner.card, "800.00", _JAN[17])
    assert _answered(owner.client, window, **_yes(owner.payment)).status_code == 200


def _on_the_paying_list(owner, already_in):
    """Checking's $800.00 typed for Jan 17, and the payment ticked on its list and answered."""
    balance = _typed(owner.card, "800.00", _JAN[17])
    _balance_typed(owner.seed, "800.00", _JAN[17])
    response = _List(owner.client, owner.checking).saved(owner.payment, **{
        f"transfer_balance_answer__{owner.payment.id}": _said(balance, already_in),
    })
    assert response.status_code == 200


def _beside_the_paying_line(owner, already_in):
    """Checking's line of Jan 20 matched first, and the question beside it answered."""
    balance = _typed(owner.card, "800.00", _JAN[17])
    line = owner.line(owner.checking, posted=20)
    owner.matches(
        owner.checking, line, **_on_card(line, owner.payment, balance, already_in),
    )


def _changed_after_it_was_paid(owner, already_in):
    """The other answer given, the payment marked Paid on Jan 17, then this one."""
    balance = _typed(owner.card, "800.00", _JAN[17])
    owner.presses("Save", balance_answer=_said(balance, False))
    owner.pays_on_jan_17()
    owner.presses("Save", balance_answer=_said(balance, True))
    if not already_in:
        owner.presses("Save", balance_answer=_said(balance, False))


_DOORS = [
    _in_the_popup, _on_the_paying_list, _beside_the_paying_line, _changed_after_it_was_paid,
]


class TestTheCardsBalance:
    """The $800.00 typed for the card, answered at every door that asks."""

    @pytest.mark.parametrize("answers", [*_DOORS, _in_the_window])
    def test_a_yes_stands(self, owner, answers):
        """The $800.00 had it: $800.00 on Jan 17, on the day the line posts, and after."""
        answers(owner, True)
        assert owner.owes(17, 22) == ["800.00", "800.00"]

        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == ["800.00", "800.00", "800.00"]

    @pytest.mark.parametrize("answers", _DOORS)
    def test_a_no_takes_it_off_once(self, owner, answers):
        """800 - 200 = $600.00 once the line has posted it."""
        answers(owner, False)

        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == ["800.00", "600.00", "600.00"]

    def test_the_match_undone(self, owner):
        """His answer is not the line's, so undoing the match leaves it: $800.00."""
        _in_the_popup(owner, True)
        owner.matches(owner.card, owner.line(owner.card))
        (act,) = accepted_acts(owner.seed, owner.card)
        release_match(act.match_id, owner.seed["user"].id, owner.card.id)
        db.session.commit()

        assert owner.owes(17, 18, 22) == ["800.00", "800.00", "800.00"]

    def test_a_note_saved_is_not_his_word(self, owner):
        """Paid before the $800.00 was typed, the popup is drawn on Yes, and he adds a note.

        Nobody answered, so the line does: sent on Jan 18, after the balance, it is 600.
        """
        owner.pays_on_jan_17()
        balance = _typed(owner.card, "800.00", _JAN[17])
        drawn = _pressed(owner.client, owner.payment, "Save", notes="From the savings")
        assert drawn.status_code == 200
        db.session.refresh(owner.payment)
        assert owner.payment.notes == "From the savings"
        assert _not_yet_in(owner.payment, owner.card) is None and balance is not None

        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == ["800.00", "600.00", "600.00"]


class TestADayHeTypes:
    """What he types under "Money moved on" after a Yes."""

    def test_a_later_day_ends_it(self, owner):
        """Jan 19 typed for the card: sent after the $800.00, so 800 - 200 = $600.00."""
        _in_the_popup(owner, True)
        owner.presses("Save", settled_on_to="2026-01-19")

        assert owner.owes(17, 18, 19, 22) == ["800.00", "800.00", "600.00", "600.00"]

    def test_an_earlier_day_does_not(self, owner):
        """Jan 16 typed for the card is by the $800.00 still, and the line changes nothing."""
        _in_the_popup(owner, True)
        owner.presses("Save", settled_on_to="2026-01-16")
        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == ["800.00", "800.00", "800.00"]

    def test_a_yes_beside_a_later_day_is_refused(self, owner):
        """Yes and Jan 19 in one save cannot both be so: nothing is saved."""
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses("Save", balance_answer=_said(balance, False))
        owner.pays_on_jan_17()
        response = _pressed(
            owner.client, owner.payment, "Save", settled_on_to="2026-01-19",
            balance_answer=_said(balance, True),
        )

        assert response.status_code == 400
        assert (
            "A payment sent Jan 19 cannot be in the balance you typed for Jan 17"
        ) in response.get_data(as_text=True)
        assert _not_yet_in(owner.payment, owner.card) == balance

    @pytest.mark.parametrize("dated", [True, False])
    def test_nor_a_later_day_the_card_takes_from_checking(self, owner, dated):
        """Jan 20 typed for checking is the card's too while it has none of its own.

        With Jan 17 typed for the card beside it the two agree, and the $800.00 has it.
        """
        if not dated:
            owner.payment.stated_due_date = None
            db.session.commit()
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses("Save", balance_answer=_said(balance, False))
        owner.pays_on_jan_17()
        says = {"settled_on_from": "2026-01-20", "balance_answer": _said(balance, True)}
        response = _pressed(owner.client, owner.payment, "Save", **says)

        assert response.status_code == 400
        assert (
            "A payment sent Jan 20 cannot be in the balance you typed for Jan 17"
        ) in response.get_data(as_text=True)
        assert _not_yet_in(owner.payment, owner.card) == balance

        owner.presses("Save", settled_on_to="2026-01-17", **says)
        assert owner.owes(17, 22) == ["800.00", "800.00"]

    def test_a_day_typed_for_checking_alone(self, owner):
        """The card has Jan 17 of its own already, so Jan 20 for checking says nothing of it."""
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses("Save", balance_answer=_said(balance, False))
        owner.pays_on_jan_17()
        owner.presses("Save", settled_on_to="2026-01-17")

        owner.presses(
            "Save", settled_on_from="2026-01-20", balance_answer=_said(balance, True),
        )

        assert owner.owes(17, 22) == ["800.00", "800.00"]

    @pytest.mark.parametrize(("day", "owes"), [
        pytest.param(lambda: an_observed_day(_JAN[20]), "800.00", id="its bank's line"),
        pytest.param(None, "600.00", id="typed"),
    ])
    def test_a_day_the_card_borrows(self, owner, day, owes):
        """A payment with no date of its own takes checking's day on the card.

        Checking's bank taking it on Jan 20 says nothing of the card's $800.00.  Jan 20 typed
        for checking is the day he sent it, which the $800.00 cannot hold.
        """
        owner.payment.stated_due_date = None
        db.session.commit()
        _changed_after_it_was_paid(owner, True)
        if day is None:
            owner.presses("Save", settled_on_from="2026-01-20")
        else:
            transfer_service.update_transfer(
                owner.payment.id, owner.payment.user_id,
                side_days=(SideDay(owner.checking.id, day()),),
            )
            db.session.commit()

        assert owner.owes(17, 22) == ["800.00", owes]

    def test_undone_and_paid_again(self, owner):
        """Undoing the payment takes the Yes with its records: 800 - 200 = $600.00 by the line."""
        _in_the_popup(owner, True)
        transfer_service.update_transfer(
            owner.payment.id, owner.payment.user_id,
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        )
        db.session.commit()
        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == ["800.00", "600.00", "600.00"]


class TestTheCardsFileAgainstANo:
    """What the card's line says of the day it was sent, where he had said No."""

    @pytest.mark.parametrize("paid_first", [False, True], ids=["unpaid", "marked paid"])
    @pytest.mark.parametrize(("sent", "owes"), [
        pytest.param(16, "800.00", id="sent the day before the balance"),
        pytest.param(17, "600.00", id="sent on its day"),
    ])
    def test_the_line_ends_it_only_from_before(self, owner, paid_first, sent, owes):
        """Sent Jan 16, the website had dropped by Jan 17: $800.00.  Jan 17 itself says no hour."""
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses("Save", balance_answer=_said(balance, False))
        if paid_first:
            owner.pays_on_jan_17()
        owner.matches(owner.card, owner.line(owner.card, sent=sent))

        assert owner.owes(17, 18, 22) == ["800.00", owes, owes]

    @pytest.fixture(name="said_no")
    def _he_said_no(self, owner):
        """No about the $800.00, then the line that says Jan 16 matched; the balance's id."""
        _in_the_popup(owner, False)
        owner.matches(owner.card, owner.line(owner.card, sent=16))
        assert owner.owes(17, 18, 22) == _IN_IT
        return owner.card_balance

    @pytest.mark.parametrize("saves_a_note", [False, True])
    @pytest.mark.usefixtures("said_no")
    def test_the_line_undone_his_no_is_back(self, owner, saves_a_note):
        """It was another payment's.  Its own, sent Jan 17, leaves his No: $600.00.

        The popup is drawn on Yes meanwhile, and a note saved there says nothing of it.
        """
        if saves_a_note:
            owner.presses(
                "Save", notes="Ask the bank", balance_answer=_chosen(owner.client, owner.payment),
            )
        (act,) = accepted_acts(owner.seed, owner.card)
        release_match(act.match_id, owner.seed["user"].id, owner.card.id)
        db.session.commit()

        matched(owner.line(owner.card, posted=19, sent=17), owner.payment)
        db.session.commit()

        assert owner.owes(17, 18, 19, 22) == ["800.00", "800.00", "600.00", "600.00"]

    def test_a_no_given_after_it_is_refused(self, owner, said_no):
        """The file has said the $800.00 had it, so the popup says so and saves nothing."""
        assert _chosen(owner.client, owner.payment) == _said(said_no, True)

        response = _pressed(
            owner.client, owner.payment, "Save", balance_answer=_said(said_no, False),
        )

        assert response.status_code == 400
        assert (
            "Nothing was saved. The card&#39;s own statement says this payment was sent "
            "Jan 16, so the balance you typed for Jan 17 already had it. If that line is not "
            "this payment, undo its match."
        ) in response.get_data(as_text=True)
        assert owner.owes(17, 18, 22) == _IN_IT

    def test_a_day_he_types_beside_it_waits_for_the_match_to_be_undone(self, owner, said_no):
        """Jan 19 typed for the card answers the file: 800 - 200 = $600.00 from then.

        While the match stands the card's day is its line's (ruling#563), so nothing is
        saved, his No among it.  It was saved until step#7250.  The page has that box
        turned off since (ruling#7314), and the save keeps the rule for itself.
        """
        refused = press(
            with_the_banks_boxes_open(
                _popup(owner.client, owner.payment).get_data(as_text=True),
            ),
            "Save", settled_on_to="2026-01-19", balance_answer=_said(said_no, False),
        ).send(owner.client)
        db.session.expire_all()
        assert refused.status_code == 400
        assert "undo the match first" in refused.get_data(as_text=True)
        assert owner.owes(17, 18, 22) == _IN_IT
        (match,) = matches()
        unmatched(match)
        db.session.commit()

        owner.presses("Save", settled_on_to="2026-01-19")

        assert owner.owes(17, 18, 19, 22) == ["800.00", "800.00", "600.00", "600.00"]

    def test_the_paying_balance_is_still_asked_about(self, owner):
        """Sent Jan 16 and posted Jan 17, and checking's bank had yet to take it that day.

        So the $2,000.00 still held it, and nothing is unexplained.  The question stands
        under the card's Yes.  Recorded once the $2,000.00 had matched, the payment is new
        spending and no difference (step#1226's Decision); recorded before it, it was out of
        it, 2,000 - 1,800 = $200.00, until he says the $2,000.00 still held it.
        """
        checking = owner.types_what_checking_holds()
        _in_the_popup(owner, False)
        owner.matches(owner.card, owner.line(owner.card, posted=17, sent=16))
        assert _asked(owner.client, owner.payment) == _said(checking, True)
        assert owner.leaves() == "0.00"
        entered_at(event_of(owner.payment), datetime(2026, 1, 17, 5, 30, tzinfo=timezone.utc))
        db.session.commit()
        assert owner.leaves() == "200.00"

        owner.presses("Save", paying_balance_answer=_said(checking, False))

        assert owner.leaves() == "0.00"
        assert owner.has(22) == ["1800.00"]


#: What checking holds at the end of Jan 17, 18 and 22, its bank taking the $200.00 on Jan 18.
_TAKEN_JAN_18 = ["2000.00", "1800.00", "1800.00"]


class TestThePayingBalance:
    """The $2,000.00 typed for checking, and its own line of Jan 18."""

    @pytest.fixture(name="checking")
    def _paying_balance(self, owner):
        """$2,000.00 typed for checking for Jan 17; its id."""
        return owner.types_what_checking_holds()

    @pytest.mark.parametrize(("already_out", "leaves"), [
        pytest.param(True, "200.00", id="already out"),
        pytest.param(False, "0.00", id="not yet"),
    ])
    @pytest.mark.parametrize("door", ["popup", "window", "the card's line"])
    def test_what_he_said_of_it(self, owner, checking, door, already_out, leaves):
        """It stands past the line: 2,000 - 1,800 = 200 unexplained, or nothing."""
        if door == "window":
            window = _window(owner.client, owner.card, "800.00", _JAN[17])
            assert _answered(
                owner.client, window, **_yes(owner.payment),
                **_paying(owner.payment, checking, already_out),
            ).status_code == 200
        else:
            balance = _typed(owner.card, "800.00", _JAN[17])
            if door == "popup":
                owner.presses(
                    "Save", balance_answer=_said(balance, True), balance_sent_on="2026-01-17",
                    paying_balance_answer=_said(checking, already_out),
                )
            else:
                line = owner.line(owner.card, posted=17)
                owner.matches(
                    owner.card, line, **_on_card(line, owner.payment, balance, True),
                    **_on_checking(line, owner.payment, checking, already_out),
                )
        owner.matches(owner.checking, owner.line(owner.checking))

        assert owner.leaves() == leaves
        assert owner.has(17, 18, 22) == _TAKEN_JAN_18
        assert owner.owes(17, 18, 22) == ["800.00", "800.00", "800.00"]

    @pytest.mark.parametrize(("already_out", "compared_with"), [
        pytest.param(True, ("1800.00", "-200.00"), id="already out"),
        pytest.param(False, ("2000.00", "0.00"), id="not yet"),
    ])
    @pytest.mark.usefixtures("checking")
    def test_not_yet_out_of_a_later_one_it_was_not_out_of_this(
        self, owner, already_out, compared_with,
    ):
        """What he said of Jan 19's $2,000.00 holds for one he types for Jan 17.

        Marked Paid on Jan 17, and checking's bank took it on Jan 20.  Not out of what he typed for
        Jan 19, it was out of nothing before: a balance for Jan 17 is compared with the whole
        $2,000.00.  Already out by Jan 19, it could have been by Jan 17, as any payment sent
        by a day could: 2,000 - 200 = $1,800.00.
        """
        later = _balance_typed(owner.seed, "2000.00", _JAN[19])
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses(
            "Save", balance_answer=_said(balance, True), balance_sent_on="2026-01-17",
            paying_balance_answer=_said(later, already_out),
        )
        entered_at(event_of(owner.payment), datetime(2026, 1, 17, 17, tzinfo=timezone.utc))
        owner.matches(owner.checking, owner.line(owner.checking, posted=20))
        db.session.expire_all()

        records = records_balance_at(
            owner.checking,
            BalanceContext.build(owner.seed["user"].id, as_of=_JAN[22]), _JAN[17],
        )

        assert (str(records.balance), str(records.not_posted)) == compared_with

    @pytest.mark.usefixtures("checking")
    def test_ticked_on_the_paying_list(self, owner):
        """The tick says the $2,000.00 showed it, and its bank posting it Jan 18 agrees."""
        balance = _typed(owner.card, "800.00", _JAN[17])
        response = _List(owner.client, owner.checking).saved(owner.payment, **{
            f"transfer_balance_answer__{owner.payment.id}": _said(balance, True),
        })
        assert response.status_code == 200
        owner.matches(owner.checking, owner.line(owner.checking))

        assert owner.leaves() == "200.00"
        assert owner.has(17, 18, 22) == _TAKEN_JAN_18


#: What the $200.00 owes at the end of Jan 17, 18 and 22 with the payment in the $800.00.
_IN_IT = ["800.00", "800.00", "800.00"]
#: And with it taken off on Jan 18, the day the line posted: 800 - 200.
_NOT_IN_IT = ["800.00", "600.00", "600.00"]
_ASKS = "Is this payment already in the $800.00 you typed for Jan 17?"


class TestTheCardsOwnLineAsks:
    """The card's line posted Jan 18, matched to a payment nobody was asked about."""

    @pytest.fixture(name="balance")
    def _the_balance(self, owner):
        """$800.00 typed for the card for Jan 17; its id."""
        return _typed(owner.card, "800.00", _JAN[17])

    @pytest.mark.parametrize(("sent", "owes"), [
        pytest.param(16, _IN_IT, id="the day before"),
        pytest.param(18, _NOT_IN_IT, id="the day after"),
    ])
    @pytest.mark.usefixtures("balance")
    def test_a_day_that_settles_it_asks_nothing(self, owner, sent, owes):
        """Sent Jan 16 the $800.00 had it, and sent Jan 18 it did not; one press says OK."""
        line = owner.line(owner.card, sent=sent)
        page = _Reconcile(owner.client, owner.card)
        assert "data-rec-one-click" in _card_markup(page.page, line.id)
        assert _ASKS not in page.picks(line, "200.00").pane(line)
        assert "1 applied" in page.applies(line)

        assert owner.owes(17, 18, 22) == owes

    @pytest.mark.parametrize(("already_in", "owes"), [(True, _IN_IT), (False, _NOT_IN_IT)])
    def test_the_balances_own_day_asks(self, owner, balance, already_in, owes):
        """Sent Jan 17, the hour is not known, however late it posted: he says which."""
        line = owner.line(owner.card, sent=17)
        page = _Reconcile(owner.client, owner.card)
        assert "data-rec-one-click" not in _card_markup(page.page, line.id)
        assert _ASKS in page.picks(line, "200.00").pane(line)
        assert "Nothing was changed." in page.applies(line)
        assert owner.payment.status_id == ref_cache.status_id(StatusEnum.PROJECTED)

        owner.matches(
            owner.card, line, **_on_card(line, owner.payment, balance, already_in),
        )

        assert owner.owes(17, 18, 22) == owes

    @pytest.mark.parametrize(("already_in", "owes"), [(True, _IN_IT), (False, _NOT_IN_IT)])
    def test_planned_for_after_the_balance(self, owner, balance, already_in, owes):
        """Planned Jan 20 and sent Jan 17: the plan does not say it came later, so he does."""
        owner.payment.stated_due_date = _JAN[20]
        db.session.commit()
        line = owner.line(owner.card, sent=17)
        page = _Reconcile(owner.client, owner.card)
        assert _ASKS in page.picks(line, "200.00").pane(line)

        owner.matches(
            owner.card, line, **_on_card(line, owner.payment, balance, already_in),
        )

        assert owner.owes(17, 18, 22) == owes
        assert _chosen(owner.client, owner.payment) == _said(balance, already_in)

    def test_planned_for_two_paychecks_on(self, owner, balance):
        """Planned Feb 13 and sent Jan 17: still to come when he typed the balance, so $600.00.

        Nothing asks beside the line.  The popup shows how it is counted, and a Yes there
        puts it in the $800.00.
        """
        owner.payment.stated_due_date = date(2026, 2, 13)
        db.session.commit()
        owner.matches(owner.card, owner.line(owner.card, sent=17))
        assert owner.owes(17, 18, 22) == _NOT_IN_IT
        assert _chosen(owner.client, owner.payment) == _said(balance, False)

        owner.presses("Save", balance_answer=_said(balance, True))

        assert owner.owes(17, 18, 22) == _IN_IT


class TestThePopupAfterTheLine:
    """The question stands while a balance has the payment, so he can change his answer."""

    @pytest.mark.parametrize(("sent", "answered", "then"), [
        pytest.param(18, True, _NOT_IN_IT, id="yes, then no"),
        pytest.param(17, True, _NOT_IN_IT, id="yes, sent that day, then no"),
        pytest.param(17, False, _IN_IT, id="no, then yes"),
    ])
    def test_the_answer_is_drawn_and_changed(self, owner, sent, answered, then):
        """The popup is drawn on what he said, and the other answer counts from then on."""
        _in_the_popup(owner, answered)
        owner.matches(owner.card, owner.line(owner.card, sent=sent))
        balance = owner.card_balance
        assert owner.owes(17, 18, 22) == (_IN_IT if answered else _NOT_IN_IT)
        assert _chosen(owner.client, owner.payment) == _said(balance, answered)

        owner.presses("Save", balance_answer=_said(balance, not answered))

        assert owner.owes(17, 18, 22) == then

    def test_sent_after_a_no_it_asks_nothing(self, owner):
        """The line says Jan 18, he said No, and the two agree: nothing is left to ask."""
        _in_the_popup(owner, False)
        assert _chosen(owner.client, owner.payment) is not None
        owner.matches(owner.card, owner.line(owner.card))

        assert _chosen(owner.client, owner.payment) is None

    def test_what_he_said_of_the_paying_balance(self, owner):
        """Already out of $2,000.00, its line of Jan 18 matched, then changed: all explained."""
        checking = owner.types_what_checking_holds()
        balance = _typed(owner.card, "800.00", _JAN[17])
        owner.presses(
            "Save", balance_answer=_said(balance, True), balance_sent_on="2026-01-17",
            paying_balance_answer=_said(checking, True),
        )
        owner.matches(owner.checking, owner.line(owner.checking))
        assert owner.leaves() == "200.00"
        assert _asked(owner.client, owner.payment) == _said(checking, True)

        owner.presses("Save", paying_balance_answer=_said(checking, False))

        assert owner.leaves() == "0.00"
        assert owner.has(17, 18, 22) == _TAKEN_JAN_18
        assert _asked(owner.client, owner.payment) is None


class TestTheCardsOwnList:
    """"Already marked paid", where unticking a payment says the balance does not have it."""

    @pytest.mark.parametrize("answers", [
        _on_the_paying_list, _beside_the_paying_line, _changed_after_it_was_paid,
    ])
    def test_marked_paid_from_checking_it_is_listed_ticked(self, owner, answers):
        """Unticked, it is not in the $800.00: 800 - 200 = $600.00 once the line posts it."""
        answers(owner, True)
        drawn = _list(owner.client, owner.card)
        assert _shown(drawn) == {
            (_field(owner.payment), _said(owner.card_balance, True)),
        }

        response = _save(owner.client, owner.card, drawn, untick=(owner.payment,))
        assert response.status_code == 200
        owner.matches(owner.card, owner.line(owner.card))

        assert owner.owes(17, 18, 22) == _NOT_IN_IT

    @pytest.mark.parametrize("answers", [_in_the_popup, _in_the_window])
    def test_marked_paid_by_the_yes_it_is_not(self, owner, answers):
        """He said the $800.00 had it as he marked it Paid, so the list has nothing to add."""
        answers(owner, True)

        assert _shown(_list(owner.client, owner.card)) == set()

    @pytest.mark.parametrize("answers", [*_DOORS, _in_the_window])
    def test_once_its_own_line_shows_it_it_is_not(self, owner, answers):
        """The card's statement shows the payment, whatever door answered."""
        answers(owner, True)
        owner.matches(owner.card, owner.line(owner.card))

        assert _shown(_list(owner.client, owner.card)) == set()
