"""
Shekel Budget App -- "Has your bank taken these yet?" asks what an account was opened with

step#7251, task#7397.  A transfer ticked on checking's list is Paid by checking's balance, which
cannot say whether the balance savings was opened with already had the money.  Nor can a later
balance of savings' own.

**The example**, made up.  Savings is opened with $1,000.00 on Jan 16 and $200.00 is planned to go
to it from checking that day.  Checking's balance is typed on Jan 19.  Already in it: savings reads
$1,000.00.  Not in it: 1,000 + 200 = $1,200.00.

**The failing control** is the list before the piece: it drew no question, and its save was refused
with nothing on it to answer.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._held_clock import held_at
from tests._statement_forms import reconcile_form_fields, reconcile_offerable
from tests._test_helpers import create_account_via_service, create_transfer
from tests._typed_balances import true_up_card
from tests.test_routes.test_cc5_4a5c_reconcile_panel import _panel, _post

_JAN_15, _JAN_16, _JAN_19 = date(2026, 1, 15), date(2026, 1, 16), date(2026, 1, 19)

_ASKS = "Is this transfer already in the $1,000.00 you opened Savings with on Jan 16?"


@pytest.fixture(name="today", autouse=True)
def _on_jan_19():
    """Today is Jan 19, from before the client signs in."""
    with held_at(_JAN_19):
        yield


class _List:
    """Checking's list, with $200.00 to savings on it."""

    def __init__(self, client, seed_user, paychecks, opened=_JAN_16):
        """Savings is opened with $1,000.00 on *opened*, and checking's balance typed Jan 19."""
        self.client, self.checking = client, seed_user["account"]
        self.shows = self.checking
        self.savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", Decimal("1000.00"), opened,
        )
        db.session.commit()
        self.transfer = create_transfer(
            seed_user, self.checking, self.savings, paychecks[1],
            amount=Decimal("200.00"), due_date=_JAN_16,
        )
        db.session.commit()
        true_up_card(self.checking, "-500.00", _JAN_19)
        self.page = _panel(client, self.checking.id)

    @property
    def field(self):
        """The name its answer posts under."""
        opened_with = account_opening_fact(self.savings.id).balance_id
        return f"transfer_opening_answer-{self.transfer.id}-{opened_with}"

    def posted(self, had_it):
        """What Yes or No posts."""
        return BalanceAnswer(account_opening_fact(self.savings.id).balance_id, had_it).posted

    def tick(self, had_it=None, others=()):
        """Tick the transfer, answer it or not, and press the list's button.

        *others* are more answers, each the name of its field and what it posts.
        """
        fields = reconcile_form_fields(self.page) + [("transfer_ids", str(self.transfer.id))]
        if had_it is not None:
            fields.append((self.field, self.posted(had_it)))
        fields.extend(others)
        offered = reconcile_offerable(self.page)
        assert all((name, value) in offered or (name, None) in offered for name, value in fields)
        payload = {}
        for name, value in fields:
            payload.setdefault(name, []).append(value)
        return _post(self.client, self.shows.id, payload)

    def holds(self, account):
        """What *account* holds today."""
        db.session.expire_all()
        return balance_at(
            account, BalanceContext.build(account.user_id), _JAN_19,
        )

    @property
    def reads(self):
        """What savings holds today."""
        return self.holds(self.savings)


@pytest.fixture(name="ticks")
def _ticks(auth_client, seed_user, seed_periods):
    """Checking's list, the transfer planned for the day savings opened."""
    return _List(auth_client, seed_user, seed_periods)


def _words(page):
    """The words of *page*, its spaces as a browser shows them."""
    return " ".join(unescape(page).split())


@pytest.mark.parametrize("had_it, reads", [(True, "1000.00"), (False, "1200.00")])
def test_the_answer_is_what_savings_reads(ticks, had_it, reads):
    """Ticked and answered, it is Paid, and savings starts from the balance it was said of."""
    response = ticks.tick(had_it)

    assert response.status_code == 200, response.data[:400]
    assert not is_projected(ticks.transfer)
    assert ticks.reads == Decimal(reads)


def test_it_waits_for_the_tick(ticks):
    """Drawn shut, naming the tick that opens it, with neither answer chosen for him."""
    [(opens_on, fieldset)] = re.findall(
        r'<fieldset[^>]*data-asks-of-tick="([^"]+)" hidden disabled>(.*?)</fieldset>',
        ticks.page, re.S,
    )

    assert _ASKS in _words(fieldset)
    assert re.search(
        rf'name="transfer_ids" value="{ticks.transfer.id}"\s+id="{opens_on}"', ticks.page,
    )
    assert {value for name, value in reconcile_offerable(ticks.page) if name == ticks.field} == {
        ticks.posted(True), ticks.posted(False),
    }
    assert fieldset.count(" required") == 2 and " checked" not in fieldset


def test_unanswered_nothing_is_saved(ticks):
    """A page with no script posts no answer: refused, naming the payment, and asked again."""
    response = ticks.tick()

    said = _words(response.data.decode())
    assert response.status_code == 400
    assert f"Nothing was saved. The payment is {ticks.transfer.name}." in said
    assert _ASKS in said
    db.session.expire_all()
    assert is_projected(ticks.transfer)


def test_an_answer_that_says_neither_is_none(ticks):
    """Nothing on the page posts one, of either question; it is asked again, never guessed at."""
    response = _post(ticks.client, ticks.checking.id, {
        **dict(reconcile_form_fields(ticks.page)),
        "transfer_ids": str(ticks.transfer.id), ticks.field: "perhaps",
        f"transfer_balance_answer-{ticks.transfer.id}": "perhaps",
    })

    assert response.status_code == 400
    assert _ASKS in _words(response.data.decode())
    db.session.expire_all()
    assert is_projected(ticks.transfer)


def test_one_planned_after_it_opened_is_asked_nothing(auth_client, seed_user, seed_periods):
    """Planned for Jan 16 and opened Jan 15, it counts on top of the $1,000.00 (ruling#7410).

    It was planned for Jan 19 and opened on the 16th: that Monday is a bank holiday, so its
    money moves on the 20th, and a balance typed on the 19th cannot hold it (step#1253).
    """
    ticks = _List(auth_client, seed_user, seed_periods, opened=_JAN_15)

    response = ticks.tick()

    assert "you opened Savings with" not in _words(ticks.page)
    assert response.status_code == 200, response.data[:400]
    assert ticks.reads == Decimal("1200.00")


@pytest.mark.parametrize("was_out, holds", [
    (True, ("500.00", "1200.00")), (False, ("300.00", "1000.00")),
])
def test_savings_own_list_asks_of_both_accounts(ticks, seed_user, was_out, holds):
    """From an account opened that day too, with $500.00: each question takes its own answer.

    500 - 200 = $300.00 where the $500.00 still held it.  Savings is answered the other way.
    """
    holiday = create_account_via_service(
        seed_user, db.session, "Checking", "Holiday", Decimal("500.00"), _JAN_16,
    )
    ticks.transfer.from_account = holiday
    db.session.commit()
    true_up_card(ticks.savings, "900.00", _JAN_19)
    ticks.shows, ticks.page = ticks.savings, _panel(ticks.client, ticks.savings.id)
    opened_with = account_opening_fact(holiday.id).balance_id
    assert "Was it already out of the $500.00 you opened Holiday with on Jan 16?" in _words(
        ticks.page,
    )

    response = ticks.tick(not was_out, [(
        f"transfer_opening_answer-{ticks.transfer.id}-{opened_with}",
        BalanceAnswer(opened_with, was_out).posted,
    )])

    assert response.status_code == 200, response.data[:400]
    assert (str(ticks.holds(holiday)), str(ticks.reads)) == holds
