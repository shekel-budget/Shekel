"""What the Carry Forward window says of an expense's money left over (step#6530).

ruling#6635, "5A": each envelope is tagged with what its paycheck does, ", this paycheck
only" where the owner chose it, and one that goes back to checking says what it closes at
and what stays.  What the press does is graded in
``test_services/test_carry_forward_service/test_what_goes_back`` and ``test_beside_a_bill``;
here, the words, the counts, and that Confirm does what they said.  The current paycheck
is ``seed_periods_today``'s fifth, index 4, and each case carries out of its fourth.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.paycheck_leftover_service import choose_for_the_paycheck
from app.services.row_valuation import settled_figure
from tests import _events
from tests._test_helpers import derived_span, generate_row_of, make_expense_template

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: The paycheck carried out of, and the current one it carries into.
_LAST = 3
_NOW = 4


def _envelope(seed_user, period, *, name="Gas", normally=_BACK, amount="80.00"):
    """Return the committed row of a repeating envelope that normally does *normally*."""
    template = make_expense_template(
        db.session, seed_user, name=name, amount=amount,
        category_key="Groceries", is_envelope=True,
    )
    template.leftover_answer_id = ref_cache.leftover_answer_id(normally)
    row = generate_row_of(template, period)
    db.session.commit()
    return row


def _spend(row, amount):
    """Record a purchase of *amount* under *row* on its payday, committed."""
    _events.bought(row, Decimal(amount), row.payday)
    db.session.commit()


def _window(client, period):
    """Open Carry Forward on *period*; its page."""
    response = client.get(f"/pay-periods/{period.id}/carry-forward-preview")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _words(html):
    """Return what *html* says, its tags dropped and its spacing single."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split()).replace(" .", ".")


def _of_row(html, name):
    """Return what the window says of the row called *name*."""
    _before, _name, after = html.partition(f"<strong>{name}</strong>")
    assert after, f"the window lists no row called {name}"
    return _words(after.partition("</li>")[0])


class TestAnEnvelopeThatGoesBack:
    """It says what it closes at, what stays, and that nothing is carried."""

    @pytest.mark.parametrize("spent, says", [
        ("52.10", "Close it at the $52.10 you spent. "
                  "The other $27.90 stays in checking. Nothing is carried."),
        ("80.00", "Close it at the $80.00 you spent. Nothing is left."),
        ("95.00", "Close it at the $95.00 you spent. Nothing is left."),
        (None, "Nothing was spent, so close it at $0.00. "
               "The $80.00 stays in checking. Nothing is carried."),
    ])
    def test_it_says_what_it_closes_at(
        self, app, auth_client, seed_user, seed_periods_today, spent, says,
    ):
        """An $80.00 Gas at each amount spent, and Confirm closes it there."""
        with app.app_context():
            row = _envelope(seed_user, seed_periods_today[_LAST])
            if spent is not None:
                _spend(row, spent)

            html = _window(auth_client, seed_periods_today[_LAST])

            assert _of_row(html, "Gas") == f"Envelope Back to checking {says}"
            assert (
                "Summary: 1 envelope closes and nothing is carried, "
                "0 envelopes settle and roll, 0 discrete defers, 0 transfers move."
            ) in _words(html)

            response = auth_client.post(
                f"/pay-periods/{seed_periods_today[_LAST].id}/carry-forward",
            )
            assert response.status_code == 200
            db.session.expire_all()
            assert settled_figure(row) == Decimal(spent or "0.00")
            assert row.rolled_into_id is None

    def test_a_purchase_and_its_whole_refund_are_not_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$20.00 bought and $20.00 back closes at $0.00, and something was spent."""
        with app.app_context():
            row = _envelope(seed_user, seed_periods_today[_LAST])
            _spend(row, "20.00")
            _spend(row, "-20.00")

            html = _window(auth_client, seed_periods_today[_LAST])

            assert _of_row(html, "Gas") == (
                "Envelope Back to checking Close it at the $0.00 you spent. "
                "The other $80.00 stays in checking. Nothing is carried."
            )


class TestTheTag:
    """What the paycheck does with its money left over, and whether it was chosen for it."""

    @pytest.mark.parametrize("normally, chosen, tag", [
        (_BACK, None, "Back to checking"),
        (_OVER, None, "Carries over"),
        (_OVER, _BACK, "Back to checking, this paycheck only"),
        (_BACK, _OVER, "Carries over, this paycheck only"),
    ])
    def test_each_answer_and_who_gave_it(
        self, app, auth_client, seed_user, seed_periods_today, normally, chosen, tag,
    ):
        """The item's own answer is named alone; a choice says it is for this paycheck."""
        with app.app_context():
            row = _envelope(
                seed_user, seed_periods_today[_LAST], normally=normally,
            )
            if chosen is not None:
                choose_for_the_paycheck(row, ref_cache.leftover_answer_id(chosen))
                db.session.commit()

            said = _of_row(_window(auth_client, seed_periods_today[_LAST]), "Gas")

            goes_back = (chosen or normally) is _BACK
            assert said.startswith(
                f"Envelope {tag} {'Nothing was spent' if goes_back else 'Settle source'}"
            )

    def test_a_bill_has_none(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A bill waits unpaid whatever anyone chose, so nothing is said of it."""
        with app.app_context():
            template = make_expense_template(db.session, seed_user, name="Rent")
            generate_row_of(template, seed_periods_today[_LAST])
            db.session.commit()

            said = _of_row(_window(auth_client, seed_periods_today[_LAST]), "Rent")

            assert said.startswith("Discrete Defer entire row ($1,200.00) to ")


class TestTheCounts:
    """Each kind counted by itself, and the kind that carries nothing only where there is one."""

    def test_both_kinds_of_envelope(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Two close, one settles and rolls."""
        with app.app_context():
            period = seed_periods_today[_LAST]
            _envelope(seed_user, period)
            _envelope(seed_user, period, name="Food")
            _envelope(seed_user, period, name="Allowance", normally=_OVER)

            assert (
                "Summary: 2 envelopes close and nothing is carried, "
                "1 envelope settles and rolls, 0 discrete defers, 0 transfers move."
            ) in _words(_window(auth_client, period))

    def test_none_that_goes_back_is_not_counted(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The summary he has read until now, where every envelope carries over."""
        with app.app_context():
            period = seed_periods_today[_LAST]
            _envelope(seed_user, period, normally=_OVER)

            assert (
                "Summary: 1 envelope settles and rolls, "
                "0 discrete defers, 0 transfers move."
            ) in _words(_window(auth_client, period))


class TestBesideABill:
    """Money carried into a paycheck where its item is a bill says where it waits."""

    def _gas_a_bill_now(self, seed_user, periods):
        """Return an $80.00 Gas that carries over, and is a bill from the current paycheck."""
        row = _envelope(seed_user, periods[_LAST], normally=_OVER)
        save_answer(row.template, AnswerSave(
            answer_id=ref_cache.leftover_answer_id(_UNPAID),
            type_id=row.transaction_type_id, payday=periods[_NOW].start_date,
        ))
        generate_row_of(row.template, periods[_NOW])
        db.session.commit()
        return row

    def test_it_says_it_waits_on_a_line_of_its_own(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$27.90 beside the bill, which is not said to be bumped."""
        with app.app_context():
            row = self._gas_a_bill_now(seed_user, seed_periods_today)
            _spend(row, "52.10")
            label = derived_span(seed_periods_today[_NOW]).label

            said = _of_row(_window(auth_client, seed_periods_today[_LAST]), "Gas")

            assert said == (
                "Envelope Carries over Settle source at $52.10 ; create a row in "
                f"{label} carrying $27.90 forward. It is a bill in {label}, so this "
                "waits there on a line of its own, beside the bill."
            )
