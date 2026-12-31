"""One paycheck's own answer for money left over, on its envelope's card (step#6530).

ruling#6635, "2A": two buttons on the card of an envelope the owner opens on the grid,
and nothing new on a bill's.  What a choice makes of its paycheck is graded in
``test_services/test_paycheck_leftover_service``; here, what the card shows, what each
save of it posts and stores, and what is refused.  The current paycheck is
``seed_periods_today``'s fifth, index 4.
"""

import re

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from app.models.transaction import Transaction
from app.services.leftover_setting_service import AnswerSave, save_answer
from tests import _events
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._statement_forms import form_fields
from tests._test_helpers import generate_row_of, make_expense_template
from tests.test_routes._row_cards import placed_one_off, row_card, submit_row_card

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: The current paycheck's place in ``seed_periods_today``.
_NOW = 4

_PICKED = "paycheck_leftover_answer_id"
_DRAWN = "paycheck_leftover_answer_id_as_rendered"


def _id(answer):
    """Return the ``ref.leftover_answers`` id of *answer*, as a form posts it."""
    return str(ref_cache.leftover_answer_id(answer))


def _gas(seed_user, periods, *, is_envelope=True):
    """Return a committed "Gas" that repeats, one row in each of *periods*."""
    template = make_expense_template(
        db.session, seed_user, name="Gas", amount="80.00",
        category_key="Groceries", is_envelope=is_envelope,
    )
    rows = [generate_row_of(template, period) for period in periods]
    db.session.commit()
    return template, rows


def _set(template, answer, period):
    """Change what *template* normally does from *period*'s paycheck on, committed."""
    save_answer(template, AnswerSave(
        answer_id=int(_id(answer)), type_id=template.transaction_type_id,
        payday=period.start_date,
    ))
    db.session.commit()


def _choices():
    """Return every stored choice as ``{period id: answer}``, read anew."""
    db.session.expire_all()
    return {
        choice.pay_period_id: ref_cache.leftover_answer_member(choice.leftover_answer_id)
        for choice in db.session.query(PaycheckLeftoverChoice)
    }


def _buttons(html):
    """Return ``[(name, pressed)]`` for the card's two buttons, and the line under them."""
    group = re.search(
        r'<div class="item-window__halves mb-1" role="radiogroup"\s+'
        r'aria-labelledby="paycheck-leftover-.*?</div>', html, re.S,
    ).group(0)
    pressed = [
        " checked" in tag for tag in re.findall(r"<input [^>]*>", group, re.S)
    ]
    names = re.findall(r"<label[^>]*>([^<]*)</label>", group)
    says = re.search(r"data-leftover-says>([^<]*)</div>", html).group(1)
    return list(zip(names, pressed)), says.strip()


class TestWhatTheCardShows:
    """Two buttons, one pressed, and a line saying what the pressed one does."""

    def test_an_envelope_follows_its_item_until_told_otherwise(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Gas carries over, so that button is pressed, "as usual"."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])

            html = row_card(auth_client, rows[0])

            assert "Money left over" in html
            assert _buttons(html) == (
                [("Back to checking", False), ("Carries over", True)],
                "As usual, when you press Carry Forward. Closing it yourself carries nothing.",
            )
            assert 'name="leftover_answer_id"' not in html

    def test_one_set_differently_says_what_it_normally_does(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The other button is pressed, and each says what pressing it would mean."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            submit_row_card(auth_client, rows[0], **{_PICKED: _id(_BACK)})

            html = row_card(auth_client, rows[0])

            assert _buttons(html) == (
                [("Back to checking", True), ("Carries over", False)],
                "This paycheck only. It normally carries over.",
            )
            assert re.findall(r'data-says="([^"]*)"', html) == [
                "This paycheck only. It normally carries over.",
                "As usual, when you press Carry Forward. Closing it yourself carries nothing.",
            ]

    def test_one_that_normally_goes_back_says_so(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The mirror: carrying over is the exception, and closing it still carries nothing."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            _set(template, _BACK, seed_periods_today[_NOW])

            html = row_card(auth_client, rows[0])

            assert _buttons(html)[1] == "As usual, when you press Carry Forward."
            assert re.findall(r'data-says="([^"]*)"', html) == [
                "As usual, when you press Carry Forward.",
                "This paycheck only. It normally goes back to checking. "
                "Closing it yourself carries nothing.",
            ]

    def test_a_bills_card_gains_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """No button, no box beside one, and no words about money left over."""
        with app.app_context():
            _template, rows = _gas(
                seed_user, seed_periods_today[_NOW:_NOW + 1], is_envelope=False,
            )

            html = row_card(auth_client, rows[0])

            assert _PICKED not in html
            assert "Money left" not in html

    def test_a_one_time_envelopes_card_keeps_its_dropdown(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """It has the one paycheck, so its own answer is what the card edits."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[_NOW], is_envelope=True)

            html = row_card(auth_client, row)

            assert _PICKED not in html
            assert 'name="leftover_answer_id"' in html

    def test_a_paid_or_cancelled_envelopes_card_has_none(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Nothing of either is left to carry or send back."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 2])
            _events.paid(rows[0])
            rows[1].status_id = ref_cache.status_id(StatusEnum.CANCELLED)
            db.session.commit()

            assert [_PICKED in row_card(auth_client, row) for row in rows] == [False, False]


class TestWhatASaveStores:
    """A choice where a button was pressed, and nothing where none was."""

    def test_a_button_pressed_is_this_paychecks_alone(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """One paycheck's choice: the item, its next paycheck and the row's plan stay."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 2])

            resp = submit_row_card(auth_client, rows[0], **{_PICKED: _id(_BACK)})

            assert resp.status_code == 200
            assert _choices() == {seed_periods_today[_NOW].id: _BACK}
            assert template.leftover_answer_id == int(_id(_OVER))
            assert template.leftover_changes == EMPTY_LIST
            assert [
                ref_cache.leftover_answer_member(row.leftover_outcome_id) for row in rows
            ] == [_BACK, _OVER]
            assert rows[0].is_override is False
            assert rows[0].estimated_amount is None

    def test_the_usual_answer_pressed_again_takes_it_back(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """No choice is left, so the paycheck follows the item again."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            submit_row_card(auth_client, rows[0], **{_PICKED: _id(_BACK)})

            resp = submit_row_card(auth_client, rows[0], **{_PICKED: _id(_OVER)})

            assert resp.status_code == 200
            assert _choices() == EMPTY_DICT

    def test_a_save_of_something_else_chooses_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The card was drawn on "Carries over"; Gas then goes back; its notes are saved.

        Every save posts the button drawn pressed.  Read as a choice, it would hold
        this paycheck to the old answer.
        """
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            row_id = rows[0].id
            drawn = dict(form_fields(
                row_card(auth_client, rows[0]), f"/transactions/{row_id}",
                attribute="hx-patch",
            ))
            _set(template, _BACK, seed_periods_today[_NOW])

            resp = auth_client.patch(
                f"/transactions/{row_id}", data=MultiDict({**drawn, "notes": "Shell"}),
            )

            assert resp.status_code == 200
            assert drawn[_PICKED] == _id(_OVER)
            assert _choices() == EMPTY_DICT
            row = db.session.get(Transaction, row_id)
            assert row.notes == "Shell"
            assert row.leftover_outcome_id == int(_id(_BACK))

    def test_a_save_that_also_moves_it_is_for_the_paycheck_it_moves_to(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The paycheck it left keeps nothing of the choice."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            following = seed_periods_today[_NOW + 1]

            resp = submit_row_card(auth_client, rows[0], **{
                _PICKED: _id(_BACK), "pay_period_id": str(following.id),
            })

            assert resp.status_code == 200
            assert _choices() == {following.id: _BACK}
            assert rows[0].pay_period_id == following.id

    def test_paid_saves_the_button_with_the_other_boxes(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Paid saves the card first, as it does every box; reopened, the choice stands."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])

            resp = submit_row_card(auth_client, rows[0], act="paid", **{_PICKED: _id(_BACK)})

            assert resp.status_code == 200
            assert _choices() == {seed_periods_today[_NOW].id: _BACK}
            assert rows[0].status.is_settled is True

    def test_a_card_drawn_before_the_choice_is_out_of_date(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """It shows the old button pressed, so its save is refused and writes nothing."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            row_id = rows[0].id
            old = form_fields(
                row_card(auth_client, rows[0]), f"/transactions/{row_id}",
                attribute="hx-patch",
            )
            submit_row_card(auth_client, rows[0], **{_PICKED: _id(_BACK)})

            resp = auth_client.patch(
                f"/transactions/{row_id}", data=MultiDict([*old, ("notes", "Old")]),
            )

            assert resp.status_code == 409
            assert _choices() == {seed_periods_today[_NOW].id: _BACK}
            assert db.session.get(Transaction, row_id).notes != "Old"


class TestWhatIsRefused:
    """Requests no card sends, and one whose item changed under it."""

    @pytest.mark.parametrize("payload, says", [
        ({_PICKED: _BACK}, "This form is out of date"),
        ({_PICKED: _UNPAID, _DRAWN: _OVER}, _PICKED),
    ])
    def test_a_choice_no_card_posts(  # pylint: disable=too-many-arguments
        self, app, auth_client, seed_user, seed_periods_today, *, payload, says,
    ):
        """One that does not say what was drawn, and "Unpaid until paid"."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])

            resp = auth_client.patch(
                f"/transactions/{rows[0].id}",
                data={name: _id(answer) for name, answer in payload.items()},
            )

            assert resp.status_code == 422
            assert says in resp.data.decode()
            assert _choices() == EMPTY_DICT

    def test_one_for_an_item_become_a_bill_there(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The card is still open; the refusal says why, and its notes are not saved."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])
            row_id = rows[0].id
            drawn = dict(form_fields(
                row_card(auth_client, rows[0]), f"/transactions/{row_id}",
                attribute="hx-patch",
            ))
            _set(template, _UNPAID, seed_periods_today[_NOW])

            resp = auth_client.patch(f"/transactions/{row_id}", data=MultiDict({
                **drawn, "notes": "Shell", _PICKED: _id(_BACK),
            }))

            assert resp.status_code == 400
            assert "has no money left over to choose for" in resp.data.decode()
            assert _choices() == EMPTY_DICT
            assert db.session.get(Transaction, row_id).notes != "Shell"


def test_the_recurring_form_says_a_choice_is_kept(
    app, auth_client, seed_user, seed_periods_today,
):
    """ruling#6635, "1A": said beside "Starting with", where the setting is changed."""
    with app.app_context():
        template, _rows = _gas(seed_user, seed_periods_today[_NOW:_NOW + 1])

        html = auth_client.get(f"/templates/{template.id}/edit").data.decode()

        assert re.sub(r"\s+", " ", html).count(
            'Paychecks before it keep "Carries over". '
            "A paycheck you set differently by hand keeps your choice."
        ) == 1
