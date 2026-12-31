"""
Shekel Budget App -- What a recurring item says of money left over, and its companion flag

Tests for ``leftover_answer_id`` (step#6530: back to checking, carries over or
unpaid until paid) and ``companion_visible`` on the recurring form.  The first
decides which rows take purchases and took the place of a checkbox, "Track
individual purchases" (``is_envelope``); the second, which rows a companion
sees.
"""

from decimal import Decimal
import re

import pytest
from marshmallow import ValidationError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.ref import TransactionType
from app.models.transaction_template import TransactionTemplate
from app.schemas.validation import TemplateCreateSchema, TemplateUpdateSchema
from app.utils.leftover import CHOOSE_WHAT_HAPPENS, ONLY_AN_EXPENSE_HAS_LEFTOVERS
from tests._test_helpers import (
    cadence_payload,
    make_cadence_rule,
    state_template_price,
    leftover_answer_for,
    is_an_envelope,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD


# ── Helpers ──────────────────────────────────────────────────────────


def _make_template(seed_user, name="Test Template",
                   txn_type="Expense", track=False, companion=False,
                   recurs=False):
    """Create a template with configurable tracking and companion flags.

    Args:
        seed_user: The seed_user fixture dict.
        name: Template name.
        txn_type: 'Income' or 'Expense' (ref table name).
        track: Whether its rows take purchases (its leftover money carries
            over) rather than being a bill.
        companion: Value for companion_visible.
        recurs: Whether to author an every-paycheck rule onto it.  The
            Recurring LIST shows definitions with a rule and only those since
            plan step ``balance:X-bi-7b`` (R-BAL23), so the badge cases that
            read the list ask for one; the edit-form and update cases read
            the definition directly and do not.

    Returns:
        TransactionTemplate: the created template.
    """
    txn_type_obj = (
        db.session.query(TransactionType).filter_by(name=txn_type).one()
    )
    category = seed_user["categories"]["Rent"]
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=seed_user["account"].id,
        category_id=category.id,
        transaction_type_id=txn_type_obj.id,
        name=name,
        leftover_answer_id=leftover_answer_for(is_envelope=track),
        companion_visible=companion,
    )
    db.session.add(template)
    db.session.flush()
    # Its price, through the one write door as the create route states it:
    # the Recurring page prices a definition by its series since plan step
    # X-bp.
    state_template_price(template, Decimal("100.00"))
    if recurs:
        make_cadence_rule(template, EVERY_PERIOD)
    db.session.commit()
    return template


def _base_form_data(seed_user, txn_type="Expense", **overrides):
    """Build minimal valid form data for creating a template.

    Carries a cadence, because a transaction template REQUIRES one since plan
    step ``balance:X-bi-7b`` (R-BAL23): a definition with no rule is a
    one-off's, made at the grid, and the form's schema refuses an empty unit.

    Args:
        seed_user: The seed_user fixture dict.
        txn_type: 'Income' or 'Expense' (ref table name).
        **overrides: Additional or overridden form fields.  An expense is
            unpaid until paid unless one says otherwise; income's form has no
            control for it, so its payload carries none.

    Returns:
        dict: Form data suitable for auth_client.post().
    """
    txn_type_obj = (
        db.session.query(TransactionType).filter_by(name=txn_type).one()
    )
    data = {
        "name": "Test Template",
        "amount": "100.00",
        "category_id": seed_user["categories"]["Rent"].id,
        "transaction_type_id": txn_type_obj.id,
        "account_id": seed_user["account"].id,
        **cadence_payload(),
    }
    if txn_type == "Expense":
        data["leftover_answer_id"] = leftover_answer_for()
    data.update(overrides)
    return data


def _answer_of(template):
    """Return the :class:`~app.enums.LeftoverAnswerEnum` member *template* stores."""
    return ref_cache.leftover_answer_member(template.leftover_answer_id)


def _choices_drawn(html):
    """Return ``{answer member: is it checked}`` for the form's radio buttons."""
    return {
        ref_cache.leftover_answer_member(
            int(re.search(r'value="(\d+)"', tag).group(1)),
        ): " checked" in tag
        for tag in re.findall(r'<input[^>]*name="leftover_answer_id"[^>]*>', html)
    }


def _update_form_data(seed_user, txn_type="Expense", **overrides):
    """Build form data for UPDATING a template: the create payload minus its cadence.

    The update schema is partial and an omitted ``recurrence_unit`` means
    "leave the stored cadence alone" (a present empty one is refused since
    plan step ``balance:X-bi-7b``, R-BAL23).  The update cases here grade the
    two settings on a definition ``_make_template`` built WITHOUT a rule, so a
    payload carrying a cadence would author one as a side effect -- the
    make-this-repeat path, which is not what these cases are about.
    """
    data = _base_form_data(seed_user, txn_type=txn_type, **overrides)
    for key in ("recurrence_unit", "recurrence_placement", "interval_n", "starts_on"):
        data.pop(key, None)
    return data


# ── Create Tests ─────────────────────────────────────────────────────


class TestCreateTemplateFlags:
    """What a new recurring item is stored with."""

    @pytest.mark.parametrize("answer", list(LeftoverAnswerEnum))
    def test_the_answer_picked_is_the_one_stored(
        self, app, auth_client, seed_user, answer,
    ):
        """Each of the three choices is stored as itself."""
        with app.app_context():
            form = _base_form_data(
                seed_user, name="Picked",
                leftover_answer_id=ref_cache.leftover_answer_id(answer),
            )
            resp = auth_client.post("/templates", data=form, follow_redirects=True)
            assert resp.status_code == 200
            assert b"created" in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Picked",
            ).one()
            assert _answer_of(template) is answer

    def test_an_expense_with_nothing_picked_is_refused(
        self, app, auth_client, seed_user,
    ):
        """No answer is filled in: he chooses each time (ruling#6635, "4B")."""
        with app.app_context():
            form = _base_form_data(seed_user, name="Unanswered")
            del form["leftover_answer_id"]

            resp = auth_client.post("/templates", data=form, follow_redirects=True)

            assert resp.status_code == 200
            assert CHOOSE_WHAT_HAPPENS.encode() in resp.data
            assert db.session.query(TransactionTemplate).filter_by(
                name="Unanswered",
            ).count() == 0

    def test_income_states_none_and_is_unpaid_until_paid(
        self, app, auth_client, seed_user,
    ):
        """Income's form shows no choice, and it is stored with its one answer."""
        with app.app_context():
            form = _base_form_data(seed_user, txn_type="Income", name="Side Gig")
            assert "leftover_answer_id" not in form

            resp = auth_client.post("/templates", data=form, follow_redirects=True)

            assert b"created" in resp.data
            template = db.session.query(TransactionTemplate).filter_by(
                name="Side Gig",
            ).one()
            assert _answer_of(template) is LeftoverAnswerEnum.UNPAID_UNTIL_PAID

    def test_create_template_with_tracking(self, app, auth_client, seed_user):
        """An expense whose leftover money carries over takes purchases."""
        with app.app_context():
            form = _base_form_data(
                seed_user, name="Groceries",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"created" in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Groceries",
            ).one()
            assert is_an_envelope(template) is True

    def test_a_bill_takes_no_purchases(self, app, auth_client, seed_user):
        """An expense that is unpaid until paid takes none."""
        with app.app_context():
            form = _base_form_data(seed_user, name="Rent Payment")
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"created" in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Rent Payment",
            ).one()
            assert is_an_envelope(template) is False

    def test_create_template_with_companion_visible(self, app, auth_client, seed_user):
        """POST /templates with companion_visible='on' sets flag to True."""
        with app.app_context():
            form = _base_form_data(
                seed_user, name="Gas Money",
                companion_visible="on",
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200

            template = db.session.query(TransactionTemplate).filter_by(
                name="Gas Money",
            ).one()
            assert template.companion_visible is True

    def test_create_template_with_both_flags(self, app, auth_client, seed_user):
        """An envelope a companion sees is stored as both."""
        with app.app_context():
            form = _base_form_data(
                seed_user, name="Weekly Groceries",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
                companion_visible="on",
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200

            template = db.session.query(TransactionTemplate).filter_by(
                name="Weekly Groceries",
            ).one()
            assert is_an_envelope(template) is True
            assert template.companion_visible is True

    def test_create_expense_tracking_allowed(self, app, auth_client, seed_user):
        """An expense may carry its leftover money over."""
        with app.app_context():
            form = _base_form_data(
                seed_user, txn_type="Expense", name="Tracked Expense",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() not in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Tracked Expense",
            ).one()
            assert is_an_envelope(template) is True

    def test_create_tracking_rejected_on_income(self, app, auth_client, seed_user):
        """Income posted with an expense's answer is refused, and nothing stored."""
        with app.app_context():
            form = _base_form_data(
                seed_user, txn_type="Income", name="Bad Income Track",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() in resp.data

            # Template should not have been created.
            count = db.session.query(TransactionTemplate).filter_by(
                name="Bad Income Track",
            ).count()
            assert count == 0


# ── Update Tests ─────────────────────────────────────────────────────


class TestUpdateTemplateFlags:
    """What an edit of a recurring item stores."""

    def test_update_toggle_tracking_on(self, app, auth_client, seed_user):
        """A bill set to carry over takes purchases from then on."""
        with app.app_context():
            template = _make_template(seed_user, name="Groceries", track=False)

            form = _update_form_data(
                seed_user, name="Groceries",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"updated" in resp.data

            db.session.refresh(template)
            assert is_an_envelope(template) is True

    def test_update_toggle_companion_on(self, app, auth_client, seed_user):
        """POST /templates/<id> with companion='on' enables companion visibility."""
        with app.app_context():
            template = _make_template(seed_user, name="Gas", companion=False)

            form = _update_form_data(
                seed_user, name="Gas",
                companion_visible="on",
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"updated" in resp.data

            db.session.refresh(template)
            assert template.companion_visible is True

    def test_update_disable_both_flags(self, app, auth_client, seed_user):
        """An envelope set to unpaid until paid, and hidden from the companion.

        The companion box is the critical unchecking case: a browser sends
        nothing for an unticked box, and that must store False rather than be
        ignored.
        """
        with app.app_context():
            template = _make_template(
                seed_user, name="Both Flags", track=True, companion=True,
            )
            assert is_an_envelope(template) is True
            assert template.companion_visible is True

            # The form's bill answer, and no companion box: unticked.
            form = _update_form_data(seed_user, name="Both Flags")
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"updated" in resp.data

            db.session.refresh(template)
            assert is_an_envelope(template) is False
            assert template.companion_visible is False

    def test_an_edit_that_says_nothing_of_it_leaves_it_alone(
        self, app, auth_client, seed_user,
    ):
        """A save that posts no answer keeps the stored one."""
        with app.app_context():
            template = _make_template(seed_user, name="Left Alone", track=True)
            form = _update_form_data(seed_user, name="Left Alone")
            del form["leftover_answer_id"]

            resp = auth_client.post(
                f"/templates/{template.id}", data=form, follow_redirects=True,
            )

            assert b"updated" in resp.data
            db.session.refresh(template)
            assert _answer_of(template) is LeftoverAnswerEnum.CARRIES_OVER

    def test_update_tracking_stays_true_when_checked(self, app, auth_client, seed_user):
        """An untouched save posts the stored answer back, and it stays."""
        with app.app_context():
            template = _make_template(
                seed_user, name="Stay Tracked", track=True,
            )

            form = _update_form_data(
                seed_user, name="Stay Tracked",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200

            db.session.refresh(template)
            assert is_an_envelope(template) is True


# ── Expense-Only Validation Tests ────────────────────────────────────


class TestTrackingExpenseOnlyValidation:
    """Income has one answer, and an expense's is never kept for it or guessed from it."""

    def test_update_income_enable_tracking_rejected(self, app, auth_client, seed_user):
        """Income stays income and is posted an expense's answer: refused."""
        with app.app_context():
            template = _make_template(
                seed_user, name="Income Template", txn_type="Income",
            )

            form = _update_form_data(
                seed_user, txn_type="Income", name="Income Template",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() in resp.data

            db.session.refresh(template)
            assert is_an_envelope(template) is False

    def test_update_expense_tracking_change_type_income_rejected(
        self, app, auth_client, seed_user,
    ):
        """An envelope turned into income, its answer still posted: refused.

        The form turns the choices off with the Type, so this is a crafted
        request's.
        """
        with app.app_context():
            template = _make_template(
                seed_user, name="Was Expense", track=True,
            )

            form = _update_form_data(
                seed_user, txn_type="Income", name="Was Expense",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() in resp.data

            # Original values should be unchanged.
            db.session.refresh(template)
            assert is_an_envelope(template) is True
            expense_type = (
                db.session.query(TransactionType)
                .filter_by(name="Expense").one()
            )
            assert template.transaction_type_id == expense_type.id

    def test_update_income_partial_payload_rejected_by_route_fallback(
        self, app, auth_client, seed_user,
    ):
        """Partial update omitting the type is caught by the route fallback.

        deep-quality-hunt #22: a POST that states an answer and no type is one
        the schema cannot judge (``validate_leftover_answer`` returns early),
        so ``routes/templates/_validation._leftover_refusal`` is the SOLE
        enforcer, off the stored type.  Every other rejection test submits the
        type, so the schema catches them first and this branch is never
        exercised.
        """
        with app.app_context():
            template = _make_template(
                seed_user, name="Stored Income", txn_type="Income",
            )

            # No type, so only the route, reading the stored one, can refuse.
            form = _update_form_data(
                seed_user, name="Stored Income",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            del form["transaction_type_id"]

            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() in resp.data
            assert b"updated" not in resp.data

            # The rejection short-circuits before any field is applied.
            db.session.refresh(template)
            assert is_an_envelope(template) is False

    def test_update_change_type_income_and_disable_tracking_succeeds(
        self, app, auth_client, seed_user,
    ):
        """An envelope turned into income takes income's one answer.

        What the form posts: the Type turns the choices off, so none is sent.
        """
        with app.app_context():
            template = _make_template(
                seed_user, name="Type Change", track=True,
            )

            form = _update_form_data(
                seed_user, txn_type="Income", name="Type Change",
            )
            resp = auth_client.post(
                f"/templates/{template.id}", data=form,
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"updated" in resp.data
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() not in resp.data

            db.session.refresh(template)
            assert is_an_envelope(template) is False
            income_type = (
                db.session.query(TransactionType)
                .filter_by(name="Income").one()
            )
            assert template.transaction_type_id == income_type.id

    def test_income_turned_into_an_expense_is_asked_for_an_answer(
        self, app, auth_client, seed_user,
    ):
        """Income's answer was nobody's choice, so it is not kept for the expense."""
        with app.app_context():
            template = _make_template(
                seed_user, name="Now An Expense", txn_type="Income",
            )
            form = _update_form_data(seed_user, name="Now An Expense")
            del form["leftover_answer_id"]

            resp = auth_client.post(
                f"/templates/{template.id}", data=form, follow_redirects=True,
            )

            assert CHOOSE_WHAT_HAPPENS.encode() in resp.data
            db.session.refresh(template)
            assert template.is_income is True

    def test_companion_visible_on_income_allowed(self, app, auth_client, seed_user):
        """companion_visible has no type restriction -- income templates can be visible.

        Per the scope doc design note, the flags are independent. companion_visible
        does not require expense type.
        """
        with app.app_context():
            form = _base_form_data(
                seed_user, txn_type="Income", name="Visible Income",
                companion_visible="on",
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"created" in resp.data
            assert ONLY_AN_EXPENSE_HAS_LEFTOVERS.encode() not in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Visible Income",
            ).one()
            assert template.companion_visible is True
            assert is_an_envelope(template) is False

    def test_tracking_and_companion_independent(self, app, auth_client, seed_user):
        """track=True with companion=False succeeds -- flags are independent."""
        with app.app_context():
            form = _base_form_data(
                seed_user, txn_type="Expense", name="Track Only",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            resp = auth_client.post(
                "/templates", data=form, follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"created" in resp.data

            template = db.session.query(TransactionTemplate).filter_by(
                name="Track Only",
            ).one()
            assert is_an_envelope(template) is True
            assert template.companion_visible is False


# ── Edit Form Display Tests ──────────────────────────────────────────


class TestEditFormFlagDisplay:
    """The form opens on what the item is stored with."""

    @pytest.mark.parametrize("answer", list(LeftoverAnswerEnum))
    def test_the_edit_form_opens_on_the_stored_answer(
        self, app, auth_client, seed_user, answer,
    ):
        """All three choices are drawn, each with what it does, and one is picked."""
        with app.app_context():
            template = _make_template(seed_user, name="Stored")
            template.leftover_answer_id = ref_cache.leftover_answer_id(answer)
            db.session.commit()

            html = auth_client.get(f"/templates/{template.id}/edit").data.decode()

            assert _choices_drawn(html) == {
                member: member is answer for member in LeftoverAnswerEnum
            }
            assert (
                "You record each purchase. Carry Forward closes it at what you "
                "spent, and the rest stays in checking."
            ) in html
            assert (
                "You record each purchase. Carry Forward moves what is left into "
                "the current paycheck. Closing it yourself carries nothing."
            ) in html
            assert (
                "A bill you pay once. If it is still unpaid, Carry Forward moves "
                "it to the current paycheck."
            ) in html

    def test_income_opens_with_the_choices_off(self, app, auth_client, seed_user):
        """They are drawn hidden, none picked and none asked for, for a Type changed to Expense.

        ``leftover_setting.js`` turns them off, and asks for one once the Type is Expense.  The
        server draws them on (step#4991): after the browser's Back, Chromium puts no pick back
        into a control that is off.
        """
        with app.app_context():
            template = _make_template(seed_user, name="Salary", txn_type="Income")

            for url in (f"/templates/{template.id}/edit", "/templates/new?type=income"):
                html = auth_client.get(url).data.decode()

                opening = re.search(r"<fieldset[^>]*data-leftover-setting[^>]*>", html)
                assert opening is not None
                assert " disabled" not in opening.group(0)
                assert "d-none" in opening.group(0)
                assert not any(_choices_drawn(html).values())
                for tag in re.findall(r'<input[^>]*name="leftover_answer_id"[^>]*>', html):
                    assert " required" not in tag

    def test_edit_form_companion_checkbox_checked(self, app, auth_client, seed_user):
        """Edit form shows companion checkbox as checked when flag is True."""
        with app.app_context():
            template = _make_template(
                seed_user, name="Visible", companion=True,
            )
            resp = auth_client.get(f"/templates/{template.id}/edit")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert 'id="companion_visible"' in html
            assert "checked" in html.split('id="companion_visible"')[1].split(">")[0]

    def test_edit_form_companion_checkbox_unchecked(self, app, auth_client, seed_user):
        """Edit form shows companion checkbox as unchecked when flag is False."""
        with app.app_context():
            template = _make_template(
                seed_user, name="Hidden", companion=False,
            )
            resp = auth_client.get(f"/templates/{template.id}/edit")
            assert resp.status_code == 200

            html = resp.data.decode()
            companion_section = html.split('id="companion_visible"')[1].split(">")[0]
            assert "checked" not in companion_section

    def test_a_new_expense_opens_with_nothing_picked(self, app, auth_client):
        """All three are offered and none is picked, and one is required (ruling#6635)."""
        with app.app_context():
            resp = auth_client.get("/templates/new")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert _choices_drawn(html) == dict.fromkeys(LeftoverAnswerEnum, False)
            opening = re.search(r"<fieldset[^>]*data-leftover-setting[^>]*>", html)
            assert " disabled" not in opening.group(0)
            for tag in re.findall(r'<input[^>]*name="leftover_answer_id"[^>]*>', html):
                assert " required" in tag
            assert 'name="companion_visible"' in html
            assert "Track individual purchases" not in html


# ── Badge Display Tests ──────────────────────────────────────────────


class TestListBadges:
    """The eye beside a name a companion may see, and no cart beside any (ruling#6635).

    What an item says of its money left over is in words, graded in
    ``test_leftover_on_the_recurring_page``.
    """

    def test_badge_track_only(self, app, auth_client, seed_user):
        """An envelope no companion sees has no badge at all."""
        with app.app_context():
            _make_template(
                seed_user, recurs=True, name="Track Badge", track=True, companion=False,
            )
            resp = auth_client.get("/templates")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert "Track Badge" in html
            assert "bi-cart" not in html
            assert "bi bi-eye" not in html

    def test_badge_companion_only(self, app, auth_client, seed_user):
        """A bill a companion sees has the eye."""
        with app.app_context():
            _make_template(
                seed_user, recurs=True, name="Companion Badge", track=False, companion=True,
            )
            resp = auth_client.get("/templates")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert "bi bi-eye" in html
            assert "Companion visible" in html
            assert "bi-cart" not in html

    def test_badge_both(self, app, auth_client, seed_user):
        """An envelope a companion sees has the eye and nothing else."""
        with app.app_context():
            _make_template(
                seed_user, recurs=True, name="Both Badges", track=True, companion=True,
            )
            resp = auth_client.get("/templates")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert "bi-cart" not in html
            assert "bi bi-eye" in html

    def test_badge_neither(self, app, auth_client, seed_user):
        """Template with both flags False shows no badges."""
        with app.app_context():
            _make_template(
                seed_user, recurs=True, name="No Badges", track=False, companion=False,
            )
            resp = auth_client.get("/templates")
            assert resp.status_code == 200

            html = resp.data.decode()
            assert "bi-cart" not in html
            assert "bi bi-eye" not in html

    def test_template_list_shows_badges(self, app, auth_client, seed_user):
        """Three templates with mixed flags show one badge between them.

        Creates three templates: one tracked, one companion-visible, one plain.
        Verifies correct badges appear for each.
        """
        with app.app_context():
            _make_template(
                seed_user, recurs=True, name="Tracked Groceries",
                track=True, companion=False,
            )
            _make_template(
                seed_user, recurs=True, name="Visible Bill",
                track=False, companion=True,
            )
            _make_template(
                seed_user, recurs=True, name="Plain Rent",
                track=False, companion=False,
            )

            resp = auth_client.get("/templates")
            assert resp.status_code == 200

            html = resp.data.decode()
            # All template names present.
            assert "Tracked Groceries" in html
            assert "Visible Bill" in html
            assert "Plain Rent" in html
            # One of the three is companion-visible, so one eye.
            assert "bi-cart" not in html
            assert html.count("bi bi-eye") == 1


# ── Schema Tests ─────────────────────────────────────────────────────


def _payload(txn_type, **fields):
    """The smallest create payload of *txn_type* the schema loads, with *fields*."""
    return {
        "name": "Test",
        "amount": "50.00",
        "category_id": "1",
        "transaction_type_id": str(ref_cache.txn_type_id(txn_type)),
        "account_id": "1",
        **cadence_payload(),
        **fields,
    }


class TestTheSchemaReadsBothSettings:
    """What the two schemas make of the companion box and the answer, alone."""

    def test_the_companion_box(self):
        """``on`` is True, and a box that sends nothing is False, on both schemas."""
        answer = {"leftover_answer_id": str(leftover_answer_for())}
        ticked = TemplateCreateSchema().load(
            _payload(TxnTypeEnum.EXPENSE, companion_visible="on", **answer),
        )
        unticked = TemplateCreateSchema().load(
            _payload(TxnTypeEnum.EXPENSE, **answer),
        )

        assert ticked["companion_visible"] is True
        assert unticked["companion_visible"] is False
        assert TemplateUpdateSchema().load(
            {"companion_visible": "on"},
        )["companion_visible"] is True
        assert TemplateUpdateSchema().load(
            {"name": "Updated Name"},
        )["companion_visible"] is False

    @pytest.mark.parametrize("posted", ("invalid", "007", "999999"))
    def test_an_answer_no_row_has_is_refused(self, posted):
        """A word, a second spelling of an id, and an id nothing has."""
        errors = TemplateCreateSchema().validate(
            _payload(TxnTypeEnum.EXPENSE, leftover_answer_id=posted),
        )
        assert errors == {"leftover_answer_id": ["Not a valid id."]}


class TestTheAnswerBelongsToItsType:
    """``validate_leftover_answer`` and ``state_the_answer_of_income``, directly.

    A create decides from its payload alone.  An update may leave either field
    out, and only its route holds the stored one
    (:class:`TestTrackingExpenseOnlyValidation`).
    """

    def test_a_create_refuses_an_expense_with_none(self):
        """Nothing picked, said under the field the form can point at."""
        with pytest.raises(ValidationError) as refused:
            TemplateCreateSchema().load(_payload(TxnTypeEnum.EXPENSE))
        assert refused.value.messages == {
            "leftover_answer_id": [CHOOSE_WHAT_HAPPENS],
        }

    @pytest.mark.parametrize("answer", (
        LeftoverAnswerEnum.BACK_TO_CHECKING, LeftoverAnswerEnum.CARRIES_OVER,
    ))
    def test_both_schemas_refuse_an_expenses_answer_on_income(self, answer):
        """Neither pooled answer may be income's."""
        posted = {"leftover_answer_id": str(ref_cache.leftover_answer_id(answer))}
        for schema, payload in (
            (TemplateCreateSchema(), _payload(TxnTypeEnum.INCOME, **posted)),
            (TemplateUpdateSchema(), {
                "transaction_type_id": str(ref_cache.txn_type_id(TxnTypeEnum.INCOME)),
                **posted,
            }),
        ):
            assert schema.validate(payload) == {
                "leftover_answer_id": [ONLY_AN_EXPENSE_HAS_LEFTOVERS],
            }

    @pytest.mark.parametrize("answer", list(LeftoverAnswerEnum))
    def test_an_expense_may_have_any(self, answer):
        """The id posted is the id loaded."""
        answer_id = ref_cache.leftover_answer_id(answer)
        data = TemplateCreateSchema().load(
            _payload(TxnTypeEnum.EXPENSE, leftover_answer_id=str(answer_id)),
        )
        assert data["leftover_answer_id"] == answer_id

    def test_income_is_given_its_one_answer(self):
        """On a create, and on an update that turns an expense into income."""
        unpaid = ref_cache.leftover_answer_id(LeftoverAnswerEnum.UNPAID_UNTIL_PAID)
        income = str(ref_cache.txn_type_id(TxnTypeEnum.INCOME))

        assert TemplateCreateSchema().load(
            _payload(TxnTypeEnum.INCOME),
        )["leftover_answer_id"] == unpaid
        assert TemplateUpdateSchema().load(
            {"transaction_type_id": income},
        )["leftover_answer_id"] == unpaid

    def test_an_update_may_leave_either_out(self):
        """No type: the answer stands for the route to judge.  No answer: none is made up."""
        pooled = leftover_answer_for(is_envelope=True)
        expense = str(ref_cache.txn_type_id(TxnTypeEnum.EXPENSE))

        assert TemplateUpdateSchema().load(
            {"leftover_answer_id": str(pooled)},
        )["leftover_answer_id"] == pooled
        assert "leftover_answer_id" not in TemplateUpdateSchema().load(
            {"transaction_type_id": expense},
        )
