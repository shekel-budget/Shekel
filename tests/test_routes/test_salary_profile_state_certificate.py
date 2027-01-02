"""
Shekel Budget App -- a salary job's state withholding certificate, North Carolina's NC-4.

step#2682, task#5245: the profile holds the NC-4's two entries and the form
asks them, driven through the salary profile's own form:

* line 1, the allowances, is BLANK where the owner has not answered
  (ruling#5241): no NC-4 on file, which NC-30 withholds as single with no
  allowances and which 0 allowances is not.  A blank box and a post without
  the box both store ``NULL`` on create; a blank box saves ``NULL`` over a
  stored number on update, the case a fallback of 0 or an "absent means
  leave it" read would lose; and a stored blank renders blank, so re-saving
  the form keeps it;
* line 2, the additional amount each paycheck (ruling#5240), is whole
  dollars, 0 unless given;
* the schemas refuse what the columns' checks would, so no door reaches a
  database refusal;
* line 2 needs line 1 (task#5325): an amount beside a blank allowances box
  is refused in words, by the create schema over what the form posts and
  by the update door over what the save would leave.  0 allowances beside
  an amount is taken.  The words name both ways out (task#5408): the
  allowances, or an amount of 0, which is the one an owner clearing both
  boxes needs, since a cleared amount box leaves the stored amount.

The edit door is posted the WHOLE form as the page renders it, so a template
whose controls the schema cannot read fails here.
"""

import dataclasses
import re
from datetime import date
from decimal import Decimal

import pytest
from marshmallow import ValidationError
from marshmallow.exceptions import SCHEMA

from app.enums import FilingStatusEnum
from app.extensions import db
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.schemas.validation import (
    SalaryProfileCreateSchema,
    SalaryProfileUpdateSchema,
    state_certificate_refusal,
)
from app.tax_law import StateWithholding, TaxLaw
from tests._salary_forms import create_through_the_form, rendered_page_form
from tests._stub_period import stub_period_on
from tests._test_helpers import NO_TAX_LAW, freeze_today, made_up_state, made_up_year

_ALLOWANCES = "state_withholding_allowances"
_ADDITIONAL = "state_extra_withholding"
#: What both profile doors flash when the schema refuses the form.
_SCHEMA_REFUSAL = "Please correct the highlighted errors and try again."


def _no_nc4_refusal(amount):
    """What both doors say of *amount* a paycheck beside a blank allowances box (task#5325)."""
    return (
        f"An additional ${amount} a paycheck is line 2 of an NC-4, but a blank "
        "Allowances box says your employer has no NC-4 from you. Enter your "
        "allowances from line 1, 0 if you claim none; or, if your employer has "
        "no NC-4 from you, set the additional amount to 0."
    )


@pytest.fixture(autouse=True)
def _freeze_today(monkeypatch):
    """Today is 2026-03-20: inside the seeded schedule, as the salary route tests freeze it."""
    freeze_today(monkeypatch, date(2026, 3, 20))


def _input(html, name):
    """The ``<input>`` tag the salary form renders for *name*."""
    match = re.search(rf'<input[^>]*\bname="{name}"[^>]*>', html, re.DOTALL)
    assert match is not None, f"the form renders no {name} input"
    return match.group(0)


def _stored(user_id, name="Day Job"):
    """The owner's profile named *name*, freshly read."""
    db.session.expire_all()
    return db.session.query(SalaryProfile).filter_by(
        user_id=user_id, name=name,
    ).one()


def _create(client, seed_user, **typed):
    """Create ``Day Job`` through the rendered create form, the NC-4 boxes as *typed*."""
    controls = rendered_page_form(client, "/salary/new", "/salary")
    controls.update({
        "name": "Day Job", "pay_amount": "2884.62", "pay_payday": "2026-01-02",
        "state_code": "NC", **stub_period_on("2026-01-02"), **typed,
    })
    response = client.post("/salary", data=controls)
    assert response.status_code == 302, response.get_data(as_text=True)
    return _stored(seed_user["user"].id)


def _save_edit_form(client, profile, **typed):
    """POST the edit form exactly as the page renders it, with *typed* over its boxes.

    Returns:
        The edit page the door redirects to, with its flash.
    """
    action = f"/salary/{profile.id}"
    controls = rendered_page_form(client, f"{action}/edit", action)
    controls.update(typed)
    response = client.post(action, data=controls, follow_redirects=True)
    assert response.request.path == f"{action}/edit", response.get_data(as_text=True)
    return response.get_data(as_text=True)


@pytest.mark.usefixtures("seed_periods")
class TestTheForm:
    """What the new and the edit form render for the two entries.

    ``seed_periods`` writes the schedule the create door seats a paycheck on.
    """

    def test_the_new_form_asks_both_and_says_what_a_blank_means(self, auth_client):
        """Allowances open blank, the additional amount at 0, whole dollars, under their words."""
        page = auth_client.get("/salary/new").data.decode()
        allowances = _input(page, _ALLOWANCES)
        assert 'value=""' in allowances
        assert 'step="1"' in allowances and 'min="0"' in allowances
        additional = _input(page, _ADDITIONAL)
        assert 'value="0"' in additional
        assert 'step="1"' in additional and 'min="0"' in additional
        assert "NC-4 Withholding Settings" in page
        assert (
            "NC-4 line 1. Leave blank if you have not given your employer an "
            "NC-4: North Carolina then has it withhold as if you were single "
            "with no allowances."
        ) in page
        assert "NC-4 line 2, in whole dollars" in page

    def test_the_words_for_a_blank_box_are_the_forms_years_law(
        self, auth_client, seed_user, tax_law,
    ):
        """Head of household in 2026's law alone: both forms, on a 2026 day, name it.

        What a blank box means is read from the law for the form's year
        (task#5409), never typed in the template.  2025 and 2027 state
        single, so a form reading any year but its own says "single".
        """
        def state(status):
            return dataclasses.replace(
                made_up_state(Decimal("0.0450")),
                withholding=StateWithholding(
                    rate_addition=Decimal("0.0010"), standard_deduction={},
                    allowance=Decimal("2000.00"), no_certificate_status=status,
                ),
            )

        tax_law(TaxLaw(years=tuple(
            made_up_year(year, states={"NC": state(status)})
            for year, status in (
                (2025, FilingStatusEnum.SINGLE),
                (2026, FilingStatusEnum.HEAD_OF_HOUSEHOLD),
                (2027, FilingStatusEnum.SINGLE),
            )
        )))
        sentence = (
            "NC-4 line 1. Leave blank if you have not given your employer an "
            "NC-4: North Carolina then has it withhold as if you were head of "
            "household with no allowances."
        )
        assert sentence in auth_client.get("/salary/new").data.decode()
        profile = _create(auth_client, seed_user)
        assert sentence in auth_client.get(f"/salary/{profile.id}/edit").data.decode()

    def test_an_untaxed_state_states_no_rule_for_a_blank_box(self, auth_client, tax_law):
        """North Carolina with no income tax withholds nothing: the sentence stops at the NC-4."""
        tax_law(NO_TAX_LAW)
        page = auth_client.get("/salary/new").data.decode()
        assert (
            "NC-4 line 1. Leave blank if you have not given your employer an NC-4.</div>"
        ) in page
        assert "withhold as if you were" not in page

    def test_the_edit_form_shows_what_is_stored(self, auth_client, seed_user):
        """4 allowances and $20 show both; a blank job a blank box; 0 allowances a 0, never blank.

        A stored 0 is an NC-4 on file and a blank box is none (ruling#5241):
        a 0 rendered blank would be saved back as no NC-4 by any later save
        of the form, +$10 a paycheck for a head of household on $3,000.00
        biweekly in 2026 ($103 against $93).
        """
        answered = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        page = auth_client.get(f"/salary/{answered.id}/edit").data.decode()
        assert 'value="4"' in _input(page, _ALLOWANCES)
        assert 'value="20.00"' in _input(page, _ADDITIONAL)

        _save_edit_form(auth_client, answered, name="Old Job")
        blank = _create(auth_client, seed_user)
        page = auth_client.get(f"/salary/{blank.id}/edit").data.decode()
        assert 'value=""' in _input(page, _ALLOWANCES)
        assert 'value="0.00"' in _input(page, _ADDITIONAL)

        _save_edit_form(auth_client, blank, name="Blank Job")
        zero = _create(auth_client, seed_user, **{_ALLOWANCES: "0"})
        page = auth_client.get(f"/salary/{zero.id}/edit").data.decode()
        assert 'value="0"' in _input(page, _ALLOWANCES)


@pytest.mark.usefixtures("seed_periods")
class TestTheCreateDoor:
    """What the create door stores from what the new form posts."""

    def test_the_untouched_form_stores_no_nc4(self, auth_client, seed_user):
        """The form as rendered posts a blank box: NULL allowances, never 0, and $0."""
        profile = create_through_the_form(
            auth_client, seed_user, "2884.62", "2026-01-02",
        )
        assert profile.state_withholding_allowances is None
        assert profile.state_extra_withholding == Decimal("0.00")

    def test_a_post_without_the_boxes_stores_no_nc4(self, auth_client, seed_user):
        """A create post that carries neither box: NULL allowances and $0, as a blank one."""
        filing_status = db.session.query(FilingStatus).filter_by(name="single").one()
        response = auth_client.post("/salary", data={
            "name": "Day Job", "pay_amount": "2884.62", "pay_payday": "2026-01-02",
            **stub_period_on("2026-01-02"),
            "filing_status_id": filing_status.id, "state_code": "NC",
        })
        assert response.status_code == 302, response.get_data(as_text=True)
        profile = _stored(seed_user["user"].id)
        assert profile.state_withholding_allowances is None
        assert profile.state_extra_withholding == Decimal("0.00")

    def test_the_answers_typed_are_stored(self, auth_client, seed_user):
        """4 allowances and $20 a paycheck are stored as typed; 0 allowances is 0, not blank."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        assert profile.state_withholding_allowances == 4
        assert profile.state_extra_withholding == Decimal("20.00")

        _save_edit_form(auth_client, profile, name="Old Job")
        zero = _create(auth_client, seed_user, **{_ALLOWANCES: "0"})
        assert zero.state_withholding_allowances == 0

    @pytest.mark.parametrize("typed", [
        {_ADDITIONAL: "20.50"},
        {_ADDITIONAL: "-1"},
        {_ALLOWANCES: "-1"},
        {_ALLOWANCES: "100"},
    ])
    def test_a_refused_entry_creates_nothing(self, auth_client, seed_user, typed):
        """Cents, a negative figure or 100 allowances: the form comes back and no job is made."""
        controls = rendered_page_form(auth_client, "/salary/new", "/salary")
        controls.update({
            "name": "Day Job", "pay_amount": "2884.62", "pay_payday": "2026-01-02",
            "state_code": "NC", **stub_period_on("2026-01-02"), **typed,
        })
        response = auth_client.post("/salary", data=controls, follow_redirects=True)
        # The schema's refusal, never the database check's backstop
        # ("Failed to create salary profile"): no door reaches the check.
        assert response.request.path == "/salary/new"
        assert _SCHEMA_REFUSAL in response.get_data(as_text=True)
        assert db.session.query(SalaryProfile).filter_by(
            user_id=seed_user["user"].id,
        ).count() == 0

    @pytest.mark.parametrize("allowances_box", [
        pytest.param({_ALLOWANCES: ""}, id="the box left blank"),
        pytest.param({}, id="a post without the box"),
    ])
    def test_an_amount_with_no_nc4_is_refused_in_words(
        self, auth_client, seed_user, allowances_box,
    ):
        """$20 a paycheck beside no allowances: the form comes back saying why; no job is made."""
        controls = rendered_page_form(auth_client, "/salary/new", "/salary")
        controls.pop(_ALLOWANCES)
        controls.update({
            "name": "Day Job", "pay_amount": "2884.62", "pay_payday": "2026-01-02",
            "state_code": "NC", **stub_period_on("2026-01-02"),
            _ADDITIONAL: "20", **allowances_box,
        })
        response = auth_client.post("/salary", data=controls, follow_redirects=True)
        assert response.request.path == "/salary/new"
        page = response.get_data(as_text=True)
        assert _no_nc4_refusal("20.00") in page
        assert _SCHEMA_REFUSAL not in page
        assert db.session.query(SalaryProfile).filter_by(
            user_id=seed_user["user"].id,
        ).count() == 0

    def test_zero_allowances_take_an_amount(self, auth_client, seed_user):
        """0 allowances is an NC-4 on file, so $20 beside it is stored as typed."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "0", _ADDITIONAL: "20"})
        assert profile.state_withholding_allowances == 0
        assert profile.state_extra_withholding == Decimal("20.00")


@pytest.mark.usefixtures("seed_periods")
class TestTheUpdateDoor:
    """What the update door stores from what the edit form posts."""

    def test_the_answers_typed_are_saved(self, auth_client, seed_user):
        """A blank job given 4 allowances and $20 through the edit form holds both."""
        profile = _create(auth_client, seed_user)
        _save_edit_form(auth_client, profile, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

    def test_a_blank_box_saves_over_a_number(self, auth_client, seed_user):
        """Clearing the allowances box says no NC-4 on file: NULL over the stored 4."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4"})
        _save_edit_form(auth_client, profile, **{_ALLOWANCES: ""})
        assert _stored(seed_user["user"].id).state_withholding_allowances is None

    def test_re_saving_the_form_keeps_each_answer(self, auth_client, seed_user):
        """The edit form saved untouched keeps a blank blank, a 0 its 0 and a number its number."""
        blank = _create(auth_client, seed_user)
        _save_edit_form(auth_client, blank)
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances is None
        assert stored.state_extra_withholding == Decimal("0.00")

        _save_edit_form(auth_client, stored, name="Old Job")
        answered = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        _save_edit_form(auth_client, answered)
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

        _save_edit_form(auth_client, stored, name="Answered Job")
        zero = _create(auth_client, seed_user, **{_ALLOWANCES: "0"})
        _save_edit_form(auth_client, zero)
        assert _stored(seed_user["user"].id).state_withholding_allowances == 0

    def test_an_update_without_the_boxes_leaves_them(self, auth_client, seed_user):
        """A rename that carries neither box keeps the stored 4 and $20."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        response = auth_client.post(f"/salary/{profile.id}", data={
            "name": "Renamed Job", "version_id": profile.version_id,
        })
        assert response.status_code == 302
        stored = _stored(seed_user["user"].id, "Renamed Job")
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

    @pytest.mark.parametrize("typed", [
        {_ADDITIONAL: "20.50"},
        {_ADDITIONAL: "-1"},
        {_ALLOWANCES: "-1"},
        {_ALLOWANCES: "100"},
    ])
    def test_a_refused_entry_saves_nothing(self, auth_client, seed_user, typed):
        """Cents, a negative figure or 100 allowances: the stored 4 and $20 stand."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        page = _save_edit_form(auth_client, profile, **typed)
        # The schema's refusal, never the database check's backstop
        # ("Failed to update salary profile").
        assert _SCHEMA_REFUSAL in page
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

    def test_an_amount_typed_onto_a_job_with_no_nc4_is_refused(self, auth_client, seed_user):
        """A blank job given $20 with the box left blank: refused in words, still blank and $0."""
        profile = _create(auth_client, seed_user)
        page = _save_edit_form(auth_client, profile, **{_ADDITIONAL: "20"})
        assert _no_nc4_refusal("20.00") in page
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances is None
        assert stored.state_extra_withholding == Decimal("0.00")

    def test_clearing_the_allowances_under_an_amount_is_refused(self, auth_client, seed_user):
        """A job with 4 and $20 whose box is cleared, the $20 left: refused, 4 and $20 stand."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        page = _save_edit_form(auth_client, profile, **{_ALLOWANCES: ""})
        assert _no_nc4_refusal("20.00") in page
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

    def test_a_blank_box_and_a_zero_amount_say_no_nc4(self, auth_client, seed_user):
        """A job with 4 and $20 given a blank box and $0, the way out the refusal names, saves."""
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        _save_edit_form(auth_client, profile, **{_ALLOWANCES: "", _ADDITIONAL: "0"})
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances is None
        assert stored.state_extra_withholding == Decimal("0.00")

    def test_clearing_both_boxes_is_refused_naming_the_zero(self, auth_client, seed_user):
        """A job with 4 and $20 whose two boxes are both cleared: refused, 4 and $20 stand.

        The update schema reads a cleared amount box as not provided, so the
        save would leave the stored $20 beside a blank box: the refusal's
        words then name the 0 that says no NC-4, the way out this owner needs
        (task#5408).
        """
        profile = _create(auth_client, seed_user, **{_ALLOWANCES: "4", _ADDITIONAL: "20"})
        page = _save_edit_form(auth_client, profile, **{_ALLOWANCES: "", _ADDITIONAL: ""})
        assert _no_nc4_refusal("20.00") in page
        stored = _stored(seed_user["user"].id)
        assert stored.state_withholding_allowances == 4
        assert stored.state_extra_withholding == Decimal("20.00")

    @pytest.mark.parametrize("answered, posted", [
        pytest.param({}, {_ADDITIONAL: "20"}, id="an amount alone onto a job with no NC-4"),
        pytest.param(
            {_ALLOWANCES: "4", _ADDITIONAL: "20"}, {_ALLOWANCES: ""},
            id="a blank box alone under a stored amount",
        ),
    ])
    def test_the_pair_judged_is_the_one_the_save_leaves(
        self, auth_client, seed_user, answered, posted,
    ):
        """One box posted, the other stored: the pair they leave is refused, and nothing moves.

        The schema sees only the post, which states no pair here; the door
        judges the posted box beside the stored one.
        """
        profile = _create(auth_client, seed_user, **answered)
        before = (profile.state_withholding_allowances, profile.state_extra_withholding)
        response = auth_client.post(f"/salary/{profile.id}", data={
            "version_id": profile.version_id, **posted,
        }, follow_redirects=True)
        assert response.request.path == f"/salary/{profile.id}/edit"
        assert _no_nc4_refusal("20.00") in response.get_data(as_text=True)
        stored = _stored(seed_user["user"].id)
        assert (stored.state_withholding_allowances, stored.state_extra_withholding) == before


class TestTheSchemas:
    """The two schemas' reading of the boxes, which the doors above store."""

    def test_the_update_schema_reads_a_blank_box_as_none(self, app):
        """A blank allowances box loads as None; a blank amount box is not loaded at all."""
        with app.app_context():
            data = SalaryProfileUpdateSchema().load({_ALLOWANCES: "", _ADDITIONAL: ""})
        assert data == {_ALLOWANCES: None}

    def test_whole_dollars_are_taken_and_cents_refused_in_words(self, app):
        """$20 and $20.00 load; $20.50 is refused naming what it holds."""
        schema = SalaryProfileUpdateSchema()
        with app.app_context():
            assert schema.load({_ADDITIONAL: "20"})[_ADDITIONAL] == Decimal("20")
            assert schema.load({_ADDITIONAL: "20.00"})[_ADDITIONAL] == Decimal("20.00")
            with pytest.raises(ValidationError) as refused:
                schema.load({_ADDITIONAL: "20.50"})
        assert refused.value.messages[_ADDITIONAL] == [
            "Enter whole dollars, as the NC-4 asks: 20.50 holds cents.",
        ]

    def test_the_create_schema_defaults_to_no_nc4(self, app):
        """A create payload without the boxes loads None allowances and $0."""
        with app.app_context():
            single_id = db.session.query(FilingStatus).filter_by(name="single").one().id
            data = SalaryProfileCreateSchema().load({
                "name": "Day Job", "pay_amount": "2884.62",
                "pay_payday": "2026-01-02", **stub_period_on("2026-01-02"),
                "filing_status_id": str(single_id), "state_code": "NC",
            })
        assert data[_ALLOWANCES] is None
        assert Decimal(data[_ADDITIONAL]) == Decimal("0")

    @pytest.mark.parametrize("allowances, additional, refused", [
        (None, Decimal("0"), False),
        (None, Decimal("20"), True),
        (0, Decimal("20"), False),
        (4, Decimal("0"), False),
    ])
    def test_the_rule_refuses_only_an_amount_beside_no_nc4(
        self, allowances, additional, refused,
    ):
        """Of the four shapes of the pair, only blank allowances beside an amount is refused."""
        refusal = state_certificate_refusal(allowances, additional)
        assert refusal == (_no_nc4_refusal("20.00") if refused else None)

    def test_the_create_schema_refuses_the_pair_for_the_whole_form(self, app):
        """$20 with no allowances is refused under the whole-form key, which the door flashes."""
        with app.app_context():
            single_id = db.session.query(FilingStatus).filter_by(name="single").one().id
            with pytest.raises(ValidationError) as refused:
                SalaryProfileCreateSchema().load({
                    "name": "Day Job", "pay_amount": "2884.62",
                    "pay_payday": "2026-01-02", **stub_period_on("2026-01-02"),
                    "filing_status_id": str(single_id), "state_code": "NC",
                    _ADDITIONAL: "20",
                })
        assert refused.value.messages == {SCHEMA: [_no_nc4_refusal("20.00")]}
