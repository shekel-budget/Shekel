"""The two doors that say what happens to money left over, FROM a paycheck (step#6530).

The recurring form's "Starting with" and history, and a one-time item's card on the
grid.  What a save makes of the setting is graded in
``test_services/test_leftover_setting_service``; here, what each page shows, what it
posts, and that no earlier paycheck moves.  The current paycheck is
``seed_periods_today``'s fifth, index 4.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.routes._leftover_answer import NOT_ONE_OF_YOUR_PAYCHECKS
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.utils.dates import day_with_year_if_not_this
from tests import _events
from tests._seed_owner_fixtures import build_periods_today
from tests._statement_forms import form_fields
from tests._test_helpers import (
    clear_the_schedule,
    generate_row_of,
    make_expense_template,
)
from tests.test_routes._row_cards import placed_one_off, row_card, submit_row_card

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: The current paycheck's place in ``seed_periods_today``.
_NOW = 4


def _id(answer):
    """Return the ``ref.leftover_answers`` id of *answer*, as a form posts it."""
    return str(ref_cache.leftover_answer_id(answer))


def _groceries(seed_user, periods, *, is_envelope=True):
    """Return a committed repeating item, $600.00, with one row in each of *periods*."""
    template = make_expense_template(
        db.session, seed_user, amount="600.00", name="Groceries",
        category_key="Groceries", is_envelope=is_envelope,
    )
    rows = [generate_row_of(template, period) for period in periods]
    db.session.commit()
    return template, rows


def _form(auth_client, template):
    """Return the item's edit form, rendered."""
    resp = auth_client.get(f"/templates/{template.id}/edit")
    assert resp.status_code == 200
    return resp.data.decode()


def _save(auth_client, template, **changes):
    """Post the item's form as a browser would, *changes* made to it first."""
    rendered = form_fields(_form(auth_client, template), f"/templates/{template.id}")
    payload = {name: value for name, value in rendered if name not in changes}
    payload.update(changes)
    return auth_client.post(
        f"/templates/{template.id}", data=payload, follow_redirects=True,
    )


def _stored(template):
    """Return the item's first answer and its dated changes, read anew."""
    template_id = template.id
    db.session.expire_all()
    fresh = db.session.get(TransactionTemplate, template_id)
    return (
        ref_cache.leftover_answer_member(fresh.leftover_answer_id),
        [
            (row.effective_date, ref_cache.leftover_answer_member(row.leftover_answer_id))
            for row in fresh.leftover_changes
        ],
    )


def _takes_purchases(template_id):
    """Return, by paycheck, whether each live row of the item takes purchases."""
    db.session.expire_all()
    rows = db.session.query(Transaction).filter(
        Transaction.template_id == template_id, Transaction.is_deleted.is_(False),
    ).all()
    return {row.payday: row.tracks_purchases for row in rows}


def _start_box(html):
    """Return the opening tag of the block holding "Starting with", and its select's."""
    return (
        re.search(r"<div[^>]*data-leftover-start[^>]*>", html, re.S).group(0),
        re.search(r'<select id="leftover-start"[^>]*>', html, re.S).group(0),
    )


def _start_options(html):
    """Return ``[(period id, words)]`` as "Starting with" lists them."""
    select = re.search(r'<select id="leftover-start".*?</select>', html, re.S).group(0)
    return [
        (int(value), words) for value, words
        in re.findall(r'<option value="(\d+)">([^<]*)</option>', select)
    ]


class TestTheFormsStartingWith:
    """What the control lists, when it shows, and what a save from it leaves."""

    def test_it_lists_this_paycheck_and_every_later_one(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Six of the ten paychecks: the current one named, no earlier one offered."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            later = seed_periods_today[_NOW:]
            expected = [day_with_year_if_not_this(period.start_date) for period in later]
            expected[0] += " (this paycheck)"
            expected[1] += " (next paycheck)"

            options = _start_options(_form(auth_client, template))

            assert options == [
                (period.id, words) for period, words in zip(later, expected)
            ]

    def test_it_is_hidden_until_another_answer_is_picked(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The form as drawn posts this paycheck, which is what naming none means.

        ``leftover_setting.js`` turns the list off.  The server draws it on (step#4991): after the
        browser's Back, Chromium puts no picked paycheck back into a list that is off.
        """
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            html = _form(auth_client, template)

            block, select = _start_box(html)
            assert "d-none" in block
            assert "data-always" not in block
            assert f'data-in-force="{_id(_OVER)}"' in block
            assert " disabled" not in select
            assert 'Paychecks before it keep "Carries over".' in html
            sent = dict(form_fields(html, f"/templates/{template.id}"))
            assert sent["leftover_start_period_id"] == str(seed_periods_today[_NOW].id)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_new_item_has_none(self, app, auth_client):
        """No paycheck to keep, so nothing asks for one, and no history."""
        with app.app_context():
            html = auth_client.get("/templates/new").data.decode()

            assert "data-leftover-start" not in html
            assert "Money left over, history" not in html

    def test_a_save_from_a_later_paycheck_leaves_the_earlier_ones(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Unpaid until paid from index 6: rows 0 to 5 still take purchases, 6 to 9 do not."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            start = seed_periods_today[6]
            paydays = [period.start_date for period in seed_periods_today]

            resp = _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(start.id),
            )

            assert b"updated" in resp.data
            assert _stored(template) == (_OVER, [(paydays[6], _UNPAID)])
            assert _takes_purchases(template.id) == {
                payday: index < 6 for index, payday in enumerate(paydays)
            }

    def test_a_save_naming_no_paycheck_starts_with_this_one(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The control off, as a page without its script leaves it: the current paycheck."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            payday = seed_periods_today[_NOW].start_date

            _save(auth_client, template, leftover_answer_id=_id(_BACK))

            assert _stored(template) == (_OVER, [(payday, _BACK)])

    def test_a_save_that_touches_nothing_adds_no_change(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The form posts its answer on every save; the one in force says nothing new."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)

            _save(auth_client, template, name="Food")

            assert _stored(template) == (_OVER, [])
            assert template.name == "Food"

    def test_another_owners_paycheck_is_refused(
        self, app, auth_client, seed_user, seed_periods_today, *, seed_second_user,
    ):
        """A crafted id: nothing is saved, and the form says so."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            theirs = build_periods_today(seed_second_user)[_NOW]

            resp = _save(
                auth_client, template, name="Renamed",
                leftover_answer_id=_id(_BACK),
                leftover_start_period_id=str(theirs.id),
            )

            assert NOT_ONE_OF_YOUR_PAYCHECKS.encode() in resp.data
            assert _stored(template) == (_OVER, [])
            assert template.name == "Groceries"

    def test_it_cannot_hide_purchases_and_nothing_else_is_saved(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$45.00 spent this paycheck; unpaid from it is refused, a new price with it."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today)
            now = seed_periods_today[_NOW]
            _events.bought(rows[_NOW], Decimal("45.00"), now.start_date)
            db.session.commit()
            following = day_with_year_if_not_this(seed_periods_today[_NOW + 1].start_date)

            resp = _save(
                auth_client, template, name="Renamed", amount="650.00",
                leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(now.id),
            )

            page = resp.data.decode()
            assert "holds purchases in the" in page
            assert f"from the {following} paycheck on, not before." in page
            assert _stored(template) == (_OVER, [])
            assert template.name == "Groceries"
            assert [version.amount for version in template.amount_versions] == [
                Decimal("600.00"),
            ]

    def test_the_first_paycheck_it_can_start_from_is_taken(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The one that refusal names: the next paycheck, and this one keeps its $45.00."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today)
            now, following = seed_periods_today[_NOW], seed_periods_today[_NOW + 1]
            _events.bought(rows[_NOW], Decimal("45.00"), now.start_date)
            db.session.commit()

            _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(following.id),
            )

            assert _stored(template) == (_OVER, [(following.start_date, _UNPAID)])
            assert db.session.get(Transaction, rows[_NOW].id).tracks_purchases is True


class TestALaterChangeCanBeTakenBack:
    """Decision d7 on step#6530: a change already set for a later paycheck."""

    def _changed_later(self, auth_client, seed_user, periods):
        """Return an item that goes back to checking from index 6 on."""
        template, _rows = _groceries(seed_user, periods)
        _save(
            auth_client, template, leftover_answer_id=_id(_BACK),
            leftover_start_period_id=str(periods[6].id),
        )
        assert _stored(template) == (_OVER, [(periods[6].start_date, _BACK)])
        return template

    def test_the_control_is_open_and_the_answer_is_todays(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The form opens on "Carries over", this paycheck's, with the control showing."""
        with app.app_context():
            template = self._changed_later(auth_client, seed_user, seed_periods_today)

            html = _form(auth_client, template)

            block, select = _start_box(html)
            assert "d-none" not in block
            assert "data-always" in block
            assert " disabled" not in select
            assert "Paychecks before it stay as they are." in html
            assert dict(form_fields(html, f"/templates/{template.id}"))[
                "leftover_answer_id"
            ] == _id(_OVER)

    def test_todays_answer_from_that_paycheck_takes_it_away(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """"Carries over" from index 6 says what index 5 does: no change is left."""
        with app.app_context():
            template = self._changed_later(auth_client, seed_user, seed_periods_today)

            _save(
                auth_client, template,
                leftover_start_period_id=str(seed_periods_today[6].id),
            )

            assert _stored(template) == (_OVER, [])

    def test_a_save_that_touches_nothing_leaves_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Today's answer from this paycheck is what it reads: the later change stays."""
        with app.app_context():
            template = self._changed_later(auth_client, seed_user, seed_periods_today)

            _save(auth_client, template, name="Food")

            assert _stored(template) == (
                _OVER, [(seed_periods_today[6].start_date, _BACK)],
            )


class TestTheHistory:
    """The panel under the amount's: what the item has said, newest first."""

    def test_each_answer_its_paycheck_and_its_standing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Over from the start, back from index 4 (today's), unpaid from index 6."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods_today)
            now, later = seed_periods_today[_NOW], seed_periods_today[6]
            _save(auth_client, template, leftover_answer_id=_id(_BACK))
            _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(later.id),
            )

            html = _form(auth_client, template)

            panel = re.search(
                r'id="leftover-history">(.*?)</div>\s*</div>\s*</div>', html, re.S,
            ).group(1)
            words = [
                word.strip() for word in re.sub(r"<[^>]+>", "\n", panel).splitlines()
                if word.strip()
            ]
            # After the panel's title, three words to a line, its heads first.
            lines = [tuple(words[at:at + 3]) for at in range(1, len(words), 3)]
            assert lines == [
                ("Status", "Starting with", "Answer"),
                ("Scheduled", later.start_date.strftime("%b %-d, %Y"), "Unpaid until paid"),
                ("Current", now.start_date.strftime("%b %-d, %Y"), "Back to checking"),
                ("Earliest", "From the start", "Carries over"),
            ]


class TestAOneTimeItemsCard:
    """Its answer is edited on the grid, from the paycheck the row is in."""

    def test_with_one_row_the_answer_is_put_right_in_place(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """No earlier paycheck of the item's to keep: no change is dated."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[5], is_envelope=True)

            resp = submit_row_card(auth_client, row, leftover_answer_id=_id(_BACK))

            assert resp.status_code == 200
            assert _stored(row.template) == (_BACK, [])

    def test_with_an_earlier_row_the_change_starts_with_its_own_paycheck(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Rows at 2 and 5; the later card says unpaid: 2 still takes purchases."""
        with app.app_context():
            template, (first, later) = _groceries(
                seed_user, [seed_periods_today[2], seed_periods_today[5]],
            )
            clear_the_schedule(template)
            db.session.commit()

            resp = submit_row_card(auth_client, later, leftover_answer_id=_id(_UNPAID))

            assert resp.status_code == 200
            assert _stored(template) == (
                _OVER, [(seed_periods_today[5].start_date, _UNPAID)],
            )
            assert db.session.get(Transaction, first.id).tracks_purchases is True
            assert db.session.get(Transaction, later.id).tracks_purchases is False

    def test_the_card_opens_on_its_own_paychecks_answer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The same item, two paychecks, two answers: each card shows its own."""
        with app.app_context():
            template, (first, later) = _groceries(
                seed_user, [seed_periods_today[2], seed_periods_today[5]],
            )
            clear_the_schedule(template)
            db.session.commit()
            submit_row_card(auth_client, later, leftover_answer_id=_id(_UNPAID))

            picked = {
                row.id: dict(form_fields(
                    row_card(auth_client, row), f"/transactions/{row.id}",
                    attribute="hx-patch",
                ))["leftover_answer_id"]
                for row in (first, later)
            }

            assert picked == {first.id: _id(_OVER), later.id: _id(_UNPAID)}

    def test_moving_a_row_does_not_carry_its_old_answer_along(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """From 2 (carries over) to 6 (unpaid since 5), nothing picked: the item stands.

        The card posts the answer it was drawn with; read as a new one it would make
        paycheck 6 an envelope again.
        """
        with app.app_context():
            template, (first, later) = _groceries(
                seed_user, [seed_periods_today[2], seed_periods_today[5]],
            )
            clear_the_schedule(template)
            db.session.commit()
            submit_row_card(auth_client, later, leftover_answer_id=_id(_UNPAID))

            resp = submit_row_card(
                auth_client, first, pay_period_id=str(seed_periods_today[6].id),
            )

            assert resp.status_code == 200
            assert _stored(template) == (
                _OVER, [(seed_periods_today[5].start_date, _UNPAID)],
            )
            moved = db.session.get(Transaction, first.id)
            assert moved.pay_period_id == seed_periods_today[6].id
            assert moved.tracks_purchases is False

    def test_it_cannot_hide_its_purchases(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$12.50 spent under it: unpaid until paid is refused, its new name with it."""
        with app.app_context():
            now = seed_periods_today[_NOW]
            row = placed_one_off(seed_user, now, is_envelope=True, name="Party")
            _events.bought(row, Decimal("12.50"), now.start_date)
            db.session.commit()

            resp = submit_row_card(
                auth_client, row, name="Renamed", leftover_answer_id=_id(_UNPAID),
            )

            assert resp.status_code == 400
            assert "holds purchases in the" in resp.data.decode()
            assert _stored(row.template) == (_OVER, [])
            assert row.template.name == "Party"


class TestMovingARowOnlyAnEnvelopeCanBe:
    """finding#6570: a move into a paycheck where the item is a bill."""

    def test_a_repeating_row_is_refused_and_stays(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$45.00 in index 4; the item is unpaid until paid from 6; moving to 6: refused."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today[_NOW:6])
            now, target = seed_periods_today[_NOW], seed_periods_today[6]
            _events.bought(rows[0], Decimal("45.00"), now.start_date)
            db.session.commit()
            _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(target.id),
            )

            resp = submit_row_card(auth_client, rows[0], pay_period_id=str(target.id))

            assert resp.status_code == 400
            assert "so it can&#39;t move there" in resp.data.decode()
            db.session.expire_all()
            assert rows[0].pay_period_id == now.id

    def test_one_holding_carried_money_is_refused_and_stays(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$555.00 carried into index 4; the item is a bill from 6; moving to 6: refused."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today[_NOW - 1:6])
            now, target = seed_periods_today[_NOW], seed_periods_today[6]
            _events.bought(rows[0], Decimal("45.00"), rows[0].payday)
            db.session.commit()
            carry_forward_service.carry_forward_unpaid(
                rows[0].pay_period_id, now.id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()
            assert rows[0].rolled_into is rows[1]
            _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(target.id),
            )

            resp = submit_row_card(auth_client, rows[1], pay_period_id=str(target.id))

            assert resp.status_code == 400
            page = resp.data.decode()
            assert "holds money carried into it, and it is" in page
            assert "so it can&#39;t move there" in page
            db.session.expire_all()
            assert rows[1].pay_period_id == now.id

    def test_one_holding_none_moves(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Nothing to hide: the row moves and is a bill there."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods_today[_NOW:6])
            target = seed_periods_today[8]
            _save(
                auth_client, template, leftover_answer_id=_id(_UNPAID),
                leftover_start_period_id=str(seed_periods_today[6].id),
            )

            resp = submit_row_card(auth_client, rows[0], pay_period_id=str(target.id))

            assert resp.status_code == 200
            db.session.expire_all()
            assert rows[0].pay_period_id == target.id
            assert rows[0].tracks_purchases is False
