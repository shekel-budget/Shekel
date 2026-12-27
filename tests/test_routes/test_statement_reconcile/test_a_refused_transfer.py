"""A TRANSFER the app refuses, from the page's own form and back onto it.

task#5524 of step#5047, ruling **bank_import:R-BI3**.  Which cards come back
and what their pane says is graded in ``test_statement_match/test_transfer
/test_a_transfer_that_came_back``.  These cases press what a browser with
scripting off sends: the picker's own request never runs, so the first press
names an account and answers nothing, and only the page that answers it can
ask.  Then they press again from that page's own bytes.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import Verb
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    LoanSpec,
    transfer_amount,
)
from tests.test_routes._statement_forms import (
    reconcile_form_fields,
    reconcile_offerable,
)
from tests.test_services.test_statement_match.test_transfer._helpers import (
    MOVED,
    a_day,
    a_line,
    a_savings,
    transfers_of,
)

from ._helpers import _choosing, _page, _post

#: The loan case's dates (``test_transfer/test_into_a_loan.py``'s worked
#: figures): January paid, $400.00 leaving Checking on February 19.
JANUARY = date(2026, 1, 22)
FEBRUARY = date(2026, 2, 22)
BANK_DAY = date(2026, 2, 19)


def _card(page, line):
    """Return *line*'s card's own markup out of *page*."""
    found = re.search(
        rf'<details class="rec-card"\s+id="rec-card-{line.id}".*?</details>',
        page, flags=re.DOTALL,
    )
    assert found is not None, f"the page draws no card for line {line.id}"
    return found.group(0)


def _is_open(card):
    """Return whether the card's own element is drawn open."""
    return re.search(r"<details[^>]*?\sopen[\s>]", card) is not None


def _apply(auth_client, seed_user, fields, page):
    """Press Apply with *fields* from *page* and return the page that answers."""
    response = _post(auth_client, seed_user, fields, page)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _first_press(auth_client, seed_user, line, other):
    """Press TRANSFER on *line* naming *other* from a fresh page, scripting off.

    Returns:
        The page that answers.
    """
    page = _page(auth_client, seed_user)
    fields = _choosing(
        reconcile_form_fields(page), f"verb-{line.id}", Verb.TRANSFER.value,
    )
    fields = _choosing(fields, f"other_account-{line.id}", str(other.id))
    return _apply(auth_client, seed_user, fields + [("ok", str(line.id))], page)


class TestARowTheLineCouldBe:
    """$450.00 planned to Savings near the day; the bank shows $500.00 leaving."""

    @pytest.fixture(name="savings")
    def _savings(self, app, seed_user):  # pylint: disable=unused-argument
        """The account at the other end."""
        return a_savings(seed_user)

    @pytest.fixture(name="line")
    def _line(self, seed_user, savings):
        """The $500.00 line, and the $450.00 the owner planned to Savings."""
        create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("450.00"),
            due_date=a_day(seed_user),
        )
        line = a_line(seed_user)
        db.session.commit()
        return line

    @pytest.fixture(name="answered")
    def _answered(self, auth_client, seed_user, savings, line):
        """The first press: refused, and the page that answers it."""
        return _first_press(auth_client, seed_user, line, savings)

    def test_nothing_is_made_and_the_receipt_says_why(self, seed_user, answered):
        """The planned transfer, and only it."""
        said = " ".join(answered.split())
        assert "0 applied, 1 refused" in said
        assert "was not made a transfer" in said
        assert [transfer_amount(t) for t in transfers_of(seed_user)] == [
            Decimal("450.00"),
        ]

    def test_the_card_comes_back_OPEN_on_TRANSFER_as_it_was_left(
        self, savings, line, answered,
    ):
        """Savings picked, the planned transfer listed, its box and its OK unticked."""
        card = _card(answered, line)
        fields = reconcile_form_fields(card)

        assert _is_open(card)
        assert (f"verb-{line.id}", Verb.TRANSFER.value) in fields
        assert (f"other_account-{line.id}", str(savings.id)) in fields
        assert "This is a separate transfer, not any of those rows." in card
        assert f"transfer_separate-{line.id}" in {
            name for name, _ in reconcile_offerable(card)
        }
        assert f"transfer_separate-{line.id}" not in dict(fields)
        assert "ok" not in dict(fields)

    def test_ticking_its_box_and_pressing_again_makes_it_ONCE(
        self, auth_client, seed_user, line, answered,
    ):
        """From the page that answered, nothing picked again: $450.00 + $500.00 leave."""
        [box] = [
            pair for pair in reconcile_offerable(_card(answered, line))
            if pair[0] == f"transfer_separate-{line.id}"
        ]

        after = _apply(
            auth_client, seed_user,
            reconcile_form_fields(answered) + [("ok", str(line.id)), box],
            answered,
        )

        assert sorted(transfer_amount(t) for t in transfers_of(seed_user)) == [
            Decimal("450.00"), MOVED,
        ]
        assert f'id="rec-card-{line.id}"' not in after

    def test_pressing_again_WITHOUT_the_box_is_refused_again(
        self, auth_client, seed_user, line, answered,
    ):
        """The control: the box is what the second press turned on."""
        again = _apply(
            auth_client, seed_user,
            reconcile_form_fields(answered) + [("ok", str(line.id))],
            answered,
        )

        assert "0 applied, 1 refused" in " ".join(again.split())
        assert len(transfers_of(seed_user)) == 1


class TestALoansMonth:
    """$400.00 leaving Checking for the car loan, which asks which month."""

    def test_the_month_is_asked_on_the_answer_and_pressing_again_pays_it(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """February arrives chosen on the page that answered, and is what it pays."""
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Car Loan", principal=Decimal("20300.00"), rate=Decimal("0.06000"), term=60,
                origination_date=date(2025, 12, 22), payment_day=22,
            ),
        )
        create_settled_transfer(
            seed_user, db.session, seed_user["account"], loan, seed_periods[1],
            amount=Decimal("401.50"), settled_on=JANUARY, due_date=JANUARY,
        )
        line = a_line(seed_user, amount="-400.00", posted_on=BANK_DAY)
        db.session.commit()

        answered = _first_press(auth_client, seed_user, line, loan)
        said = " ".join(answered.split())
        assert "Car Loan is a loan, so this payment has to say which month" in said
        card = _card(answered, line)
        assert (f"loan_month-{line.id}", FEBRUARY.isoformat()) in (
            reconcile_form_fields(card)
        )
        assert "Extra toward principal" in card

        _apply(
            auth_client, seed_user,
            reconcile_form_fields(answered) + [("ok", str(line.id))], answered,
        )

        (_january, paid) = transfers_of(seed_user)
        assert paid.to_account_id == loan.id
        assert transfer_amount(paid) == Decimal("400.00")
        assert paid.due_date == FEBRUARY
