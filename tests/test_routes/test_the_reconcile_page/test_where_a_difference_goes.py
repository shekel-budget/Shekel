"""What can become of the difference between what he ticked and what the bank has.

Rulings **R-FN**, **R-GD(a)**, **R-IU** and **R-BI2**: each thing that can be done with it is
one choice, saying what it writes, and none is picked for him.  The deposit here is $2,573.43
for a salary of $2,473.38 and a $100.00 allowance, $0.05 apart.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services import status_seam
from app.services.row_valuation import settled_figure
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import matches
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._bank_page import BankPage
from tests.test_routes._reconcile_page import ReconcilePage, a_payroll_deposit

_SALARY, _ALLOWANCE = "2473.38", "100.00"


def _choices(page, line):
    """Return what each choice about the difference says, by what picking it sends."""
    return page.page.choices(line.id, f"consent-{line.id}")


def _naming(choices, words):
    """Return what the one choice saying *words* sends."""
    (value,) = [sent for sent, said in choices.items() if words in said]
    return value


def _with_no_category(seed_user):
    """Return Checking's items that have no category, which is what an item of its own is."""
    return db.session.query(Transaction).filter(
        Transaction.account_id == seed_user["account"].id, Transaction.category_id.is_(None),
    ).all()


@pytest.fixture(name="deposit")
def _deposit(seed_user):
    """``(line, salary, allowance)``, $0.05 apart."""
    return a_payroll_deposit(seed_user)


@pytest.fixture(name="page")
def _page(auth_client, seed_user, deposit):
    """The page, both items ticked for the deposit."""
    return ReconcilePage(auth_client, seed_user["account"]).picks(
        deposit[0], _SALARY, _ALLOWANCE,
    )


class TestSeveralItems:
    """Which of them the $0.05 belongs to is his to say."""

    def test_each_may_take_it_or_it_may_be_an_item_of_its_own(self, deposit, page):
        """Three choices, no two sending the same, and none of them picked."""
        line, _salary, _allowance = deposit

        choices = _choices(page, line)

        assert list(choices.values()) == [
            "Record the +$0.05 difference as an item of its own, with no category yet.",
            "Change Data Manager from +$2,473.38 to +$2,473.43.",
            "Change Health Insurance Allowance from +$100.00 to +$100.05.",
        ]
        assert page.page.ticked(line.id, f"consent-{line.id}") == EMPTY_LIST

    def test_the_one_he_names_takes_it(self, seed_user, deposit, page):
        """The salary becomes $2,473.43, the allowance stays, and nothing is added."""
        line, salary, allowance = deposit

        page.matches(line, **{
            f"consent-{line.id}": [_naming(_choices(page, line), "Change Data Manager")],
        })

        assert (settled_figure(salary), settled_figure(allowance)) == (
            Decimal("2473.43"), Decimal("100.00"),
        )
        assert _with_no_category(seed_user) == EMPTY_LIST

    def test_an_item_of_its_own_changes_neither(self, seed_user, deposit, page):
        """$0.05 is added with no category."""
        line, salary, allowance = deposit

        page.matches(line, **{
            f"consent-{line.id}": [_naming(_choices(page, line), "an item of its own")],
        })

        assert (settled_figure(salary), settled_figure(allowance)) == (
            Decimal("2473.38"), Decimal("100.00"),
        )
        assert [settled_figure(one) for one in _with_no_category(seed_user)] == [Decimal("0.05")]

    def test_unticking_the_one_he_named_asks_again(self, seed_user, deposit, page):
        """He picked the salary, then unticked it: the two left may still take a difference.

        $2,573.43 against $100.00 + $39.54 = $139.54 is $2,433.89 apart.
        """
        line, _salary, _allowance = deposit
        named = {f"consent-{line.id}": [_naming(_choices(page, line), "Change Data Manager")]}
        a_transaction(seed_user, name="Phone Allowance", amount="39.54", income=True)
        db.session.commit()
        page.redraws(line, **named)

        page.redraws(line, **named, **{f"rows-{line.id}": [
            value for value in page.page.boxes(line.id, f"rows-{line.id}")
            if value.split(":")[2] in (_ALLOWANCE, "39.54")
        ]})

        assert page.page.refusals(line.id) == EMPTY_LIST
        assert list(_choices(page, line).values())[0] == (
            "Record the +$2,433.89 difference as an item of its own, with no category yet."
        )
        assert page.page.ticked(line.id, f"consent-{line.id}") == EMPTY_LIST


class TestAnswersThatNeedNoPicking:
    """One item, or none to say."""

    def test_one_item_alone_may_only_take_it(self, deposit, page):
        """$100.00 against $2,573.43: one box he can untick, and no other choice."""
        line, _salary, _allowance = deposit

        page.picks(line, _ALLOWANCE)

        assert list(_choices(page, line).values()) == [
            "Change Health Insurance Allowance from +$100.00 to +$2,573.43.",
        ]
        assert page.page.ticked(line.id, f"consent-{line.id}") == EMPTY_LIST

    def test_items_that_come_to_the_same_ask_nothing(self, auth_client, seed_user):
        """$2,573.38 deposited is the two exactly, and Match says so for him."""
        line, salary, _allowance = a_payroll_deposit(seed_user, amount="2573.38")
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, _SALARY, _ALLOWANCE)

        assert "What is ticked comes to exactly what your bank has." in page.says(line)
        assert page.page.choices(line.id, f"consent-{line.id}") == EMPTY_DICT
        page.matches(line)
        assert settled_figure(salary) == Decimal("2473.38")


def test_an_item_that_cannot_take_it_says_why(auth_client, seed_user):
    """$2,060.00 for a $2,050.00 salary less $50.00 of dues is $60.00 more than the $2,000.00.

    Put on the dues it would make them money coming in, so that choice is shown and cannot be
    picked; the other two can.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="2060.00",
        posted_on=seed_user["bootstrap_period"].start_date, description="ACH DEPOSIT PAYROLL",
    )
    a_transaction(seed_user, name="Data Manager", amount="2050.00", income=True)
    a_transaction(seed_user, name="Union Dues", amount="50.00")
    db.session.commit()

    page = ReconcilePage(auth_client, seed_user["account"]).picks(line, "2050.00", "-50.00")

    choices = _choices(page, line)
    (dues,) = [value for value, said in choices.items() if "Union Dues" in said]
    assert "moving the other way" in choices[dues]
    assert set(page.page.boxes(line.id, f"consent-{line.id}")) == choices.keys() - {dues}


def test_an_answer_naming_an_item_it_does_not_have_is_refused(
    auth_client, seed_second_user, deposit, page,
):
    """A second owner's salary, named by a form no page wrote: nothing of anyone's is touched."""
    line, salary, allowance = deposit
    theirs = a_transaction(
        seed_second_user, name="Someone else's salary", amount=_SALARY, income=True,
    )
    db.session.commit()
    door, fields = page.page.sent("Match", line.id, typed={
        f"consent-{line.id}": [_naming(_choices(page, line), "an item of its own")],
    })
    crafted = dict(fields) | {
        f"consent-{line.id}": f"0.05@transaction:{theirs.id}:2473.38:{theirs.version_id}",
        f"rows-{line.id}": page.page.ticked(line.id, f"rows-{line.id}"),
    }

    answer = BankPage.answering(auth_client, auth_client.post(
        door, data=crafted, headers={"HX-Request": "true"},
    ))

    assert answer.status == 200
    assert "does not include" in answer.refusals(line.id)[0]
    db.session.expire_all()
    assert not matches()
    assert [status_seam.recorded_settlement(one) for one in (salary, allowance, theirs)] == [
        None, None, None,
    ]
