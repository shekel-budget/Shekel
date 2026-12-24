"""The words under an expense's name on the Recurring page, pressed to change them there.

Step#6530, ruling#6635 "3C".  What a save makes of the setting is graded in
``test_services/test_leftover_setting_service`` and the edit form's own door in
``test_leftover_starts_with_a_paycheck``; here, what the page says of each item, what
a press posts and draws, and that a refused one leaves the words alone and says why.
The current paycheck is ``seed_periods_today``'s fifth, index 4.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.utils.dates import day_with_year_if_not_this
from app.utils.error_fragments import DESIGNED_FRAGMENT_HEADER
from app.utils.leftover import CHOOSE_WHAT_HAPPENS
from tests import _events
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    make_income_template,
)

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: The current paycheck's place in ``seed_periods_today``.
_NOW = 4


def _groceries(seed_user, periods, *, name="Groceries", is_envelope=True):
    """Return a committed repeating item, $600.00, with one row in each of *periods*."""
    template = make_expense_template(
        db.session, seed_user, amount="600.00", name=name,
        category_key="Groceries", is_envelope=is_envelope,
    )
    rows = [generate_row_of(template, period) for period in periods]
    db.session.commit()
    return template, rows


def _page(client):
    """Return the Recurring page, rendered."""
    resp = client.get("/templates")
    assert resp.status_code == 200
    return resp.data.decode()


def _words(html):
    """Return, by item id, the answer drawn under each name."""
    return {
        int(item_id): said for item_id, said in re.findall(
            r'id="leftover-words-(\d+)".*?<span>([^<]*)</span>', html, re.S,
        )
    }


def _menu(html, template_id):
    """Return ``[(name, its button's opening tag)]`` as *template_id*'s menu lists them."""
    block = re.search(
        rf'id="leftover-words-{template_id}".*?<ul class="dropdown-menu"[^>]*>(.*?)</ul>',
        html, re.S,
    ).group(1)
    return [
        (name, tag) for tag, name
        in re.findall(r"(<button[^>]*>)([^<]*)</button>", block, re.S)
    ]


def _press(client, template_id, html, answer):
    """Press *answer* in *template_id*'s menu as a browser would, from what it holds."""
    (tag,) = [tag for name, tag in _menu(html, template_id) if name == answer.value]
    held = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
    return client.post(
        held["hx-post"], data={held["name"]: held["value"]},
        headers={"HX-Request": "true"},
    )


def _said(resp):
    """Return the messages an answer appends to the page's own."""
    return re.findall(r'<div class="toast-body">([^<]*)</div>', resp.data.decode())


def _changes(template_id):
    """Return the item's first answer and its dated changes, read anew."""
    db.session.expire_all()
    fresh = db.session.get(TransactionTemplate, template_id)
    return (
        ref_cache.leftover_answer_member(fresh.leftover_answer_id),
        [
            (row.effective_date, ref_cache.leftover_answer_member(row.leftover_answer_id))
            for row in fresh.leftover_changes
        ],
    )


class TestWhatThePageSays:
    """Each expense's answer in the current paycheck, and nothing under income."""

    def test_each_expense_says_its_own_and_income_says_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An envelope, a bill and a paycheck: two lines of words, no cart."""
        with app.app_context():
            envelope, _rows = _groceries(seed_user, seed_periods_today)
            bill, _rows = _groceries(
                seed_user, seed_periods_today, name="Rent", is_envelope=False,
            )
            make_income_template(db.session, seed_user, amount="2000.00", name="Pay")
            db.session.commit()

            html = _page(auth_client)

            assert 'data-sort-name="pay"' in html
            assert _words(html) == {
                envelope.id: "Carries over", bill.id: "Unpaid until paid",
            }
            assert "bi-cart" not in html

    @pytest.mark.parametrize("start, words", [
        (_NOW, "Back to checking"), (_NOW + 2, "Carries over"),
    ])
    def test_the_current_paychecks_answer_is_the_one_drawn(  # pylint: disable=too-many-arguments
        self, app, auth_client, seed_user, seed_periods_today, *, start, words,
    ):
        """Back to checking from today: said now.  From two paychecks on: not yet."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            save_answer(template, AnswerSave(
                answer_id=ref_cache.leftover_answer_id(_BACK),
                type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                payday=seed_periods_today[start].start_date,
            ))
            db.session.commit()

            assert _words(_page(auth_client)) == {template.id: words}

    def test_the_menu_lists_the_three_a_to_z_and_marks_the_one_in_force(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Back to checking, Carries over (marked), Unpaid until paid."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            menu = _menu(_page(auth_client), template.id)

            assert [name for name, _tag in menu] == [
                "Back to checking", "Carries over", "Unpaid until paid",
            ]
            assert ['aria-current="true"' in tag for _name, tag in menu] == [
                False, True, False,
            ]


class TestAPress:
    """It saves from the current paycheck on, and draws the page again."""

    def test_it_dates_the_change_and_leaves_earlier_paychecks(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Unpaid until paid, pressed today: rows 0 to 3 still take purchases, 4 to 9 do not."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            paydays = [period.start_date for period in seed_periods_today]

            resp = _press(auth_client, template.id, _page(auth_client), _UNPAID)

            assert resp.status_code == 200
            assert _words(resp.data.decode()) == {template.id: "Unpaid until paid"}
            assert _said(resp) == []
            assert _changes(template.id) == (_OVER, [(paydays[_NOW], _UNPAID)])
            rows = db.session.query(Transaction).filter_by(
                template_id=template.id, is_deleted=False,
            ).all()
            assert {row.payday: row.tracks_purchases for row in rows} == {
                payday: index < _NOW for index, payday in enumerate(paydays)
            }

    def test_it_answers_with_the_body_and_not_the_page_around_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Another item's row is drawn too; the search box above the rows is not."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            other, _rows = _groceries(seed_user, seed_periods_today, name="Gas")

            resp = _press(auth_client, template.id, _page(auth_client), _BACK)

            html = resp.data.decode()
            assert _words(html) == {
                template.id: "Back to checking", other.id: "Carries over",
            }
            assert "Net committed" in html
            assert "Search by name" not in html

    def test_a_wrong_press_put_right_leaves_a_later_change(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Set to go back from index 7 on: "Back" pressed now, then "Carries over"."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            later = seed_periods_today[7].start_date
            save_answer(template, AnswerSave(
                answer_id=ref_cache.leftover_answer_id(_BACK),
                type_id=template.transaction_type_id, payday=later,
            ))
            db.session.commit()

            for answer in (_BACK, _OVER):
                resp = _press(auth_client, template.id, _page(auth_client), answer)
                assert _words(resp.data.decode()) == {template.id: answer.value}

            assert _changes(template.id) == (_OVER, [(later, _BACK)])

    def test_the_one_in_force_changes_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Pressed again, it adds no line to the item's history."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            resp = _press(auth_client, template.id, _page(auth_client), _OVER)

            assert resp.status_code == 200
            assert _changes(template.id) == (_OVER, [])


class TestARefusedPress:
    """Nothing is saved, the words stay, and the reason is said."""

    def test_an_envelope_holding_purchases_stays_one(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$40.00 bought in this paycheck: it can be a bill from the next one on."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today)
            _events.bought(
                rows[_NOW], Decimal("40.00"), seed_periods_today[_NOW].start_date,
            )
            db.session.commit()
            this, after = (
                day_with_year_if_not_this(period.start_date)
                for period in seed_periods_today[_NOW:_NOW + 2]
            )

            resp = _press(auth_client, template.id, _page(auth_client), _UNPAID)

            assert resp.status_code == 422
            assert resp.headers[DESIGNED_FRAGMENT_HEADER] == "1"
            assert _said(resp) == [
                f"&#34;Groceries&#34; holds purchases in the {this} paycheck, so it "
                f"can be &#34;Unpaid until paid&#34; from the {after} paycheck on, "
                f"not before."
            ]
            assert _words(resp.data.decode()) == {template.id: "Carries over"}
            assert _changes(template.id) == (_OVER, [])

    def test_the_reason_is_not_said_again_on_the_next_page(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """It is shown where it was pressed, so the page after it opens with none."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today)
            _events.bought(
                rows[_NOW], Decimal("40.00"), seed_periods_today[_NOW].start_date,
            )
            db.session.commit()

            _press(auth_client, template.id, _page(auth_client), _UNPAID)

            assert "holds purchases" not in _page(auth_client)

    @pytest.mark.parametrize("posted", [{}, {"leftover_answer_id": "999999"}])
    def test_no_answer_is_refused(  # pylint: disable=too-many-arguments
        self, app, auth_client, seed_user, seed_periods_today, *, posted,
    ):
        """None named, or one there is no such answer for: nothing is saved."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            resp = auth_client.post(
                f"/templates/{template.id}/leftover-answer", data=posted,
                headers={"HX-Request": "true"},
            )

            assert resp.status_code == 422
            assert len(_said(resp)) == 1
            assert posted or _said(resp) == [CHOOSE_WHAT_HAPPENS]
            assert _changes(template.id) == (_OVER, [])

    def test_a_field_beside_the_answer_is_not_read(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A crafted name and amount are left where they are; the answer is saved."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            auth_client.post(
                f"/templates/{template.id}/leftover-answer",
                data={
                    "leftover_answer_id": str(ref_cache.leftover_answer_id(_BACK)),
                    "name": "Food", "amount": "1.00",
                },
                headers={"HX-Request": "true"},
            )

            payday = seed_periods_today[_NOW].start_date
            assert _changes(template.id) == (_OVER, [(payday, _BACK)])
            assert db.session.get(TransactionTemplate, template.id).name == "Groceries"
            assert "$600.00" in _page(auth_client)

    def test_another_owners_item_is_not_found(  # pylint: disable=too-many-arguments
        self, app, auth_client, second_auth_client, seed_user, seed_periods_today,
    ):
        """The same press that works for its owner is a 404 for anyone else."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            template_id = template.id
            html = _page(auth_client)

            assert _press(
                second_auth_client, template_id, html, _BACK,
            ).status_code == 404
            assert _changes(template_id) == (_OVER, [])

            assert _press(auth_client, template_id, html, _BACK).status_code == 200
