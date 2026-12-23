"""
Shekel Budget App -- What stating a price does to a definition's series (step#5313)

Rule 3 of :mod:`app.services.template_amount_service`, by the card's Decision:

  * a create states the FIRST price, which has no date, and only once;
  * a price stated from a day is a change from that day, unless it corrects the
    version already standing on it, or a first price recorded today and stated
    again from today;
  * after either write door, a version stating the price already in effect
    before it is dropped, so every dated version is a change.

Each case runs for both kinds of definition, on 2026-08-12, and asserts the
series the database holds.  The figures are made up.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service as tas
from app.utils.dates import display_today
from tests._test_helpers import (
    create_savings_account,
    freeze_today,
    make_expense_template,
    make_salary_profile,
    make_transfer_template,
)

_TODAY = date(2026, 8, 12)
_YESTERDAY = date(2026, 8, 11)
_JUNE = date(2026, 6, 1)
_JULY = date(2026, 7, 1)
_SEPTEMBER = date(2026, 9, 1)
_DECEMBER = date(2026, 12, 1)


@pytest.fixture(name="today", autouse=True)
def _today(monkeypatch):
    """Today is 2026-08-12, over the day this folder's conftest freezes."""
    freeze_today(monkeypatch, _TODAY)
    assert display_today() == _TODAY


@pytest.fixture(name="definition", params=["transaction", "transfer"])
def _definition(app, db, seed_user, request):  # pylint: disable=redefined-outer-name
    """Yield a saved definition of each kind, holding no price.

    Pylint: ``redefined-outer-name`` -- ``db`` is the fixture that clones the
    case's database, which has to run before the definition is saved.
    """
    del app
    if request.param == "transaction":
        template = make_expense_template(db.session, seed_user, name="Geico")
    else:
        template = make_transfer_template(
            db.session, seed_user, create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            ),
        )
    template.amount_versions.clear()
    db.session.commit()
    return template


def _holds(definition, *versions, recorded=_YESTERDAY):
    """Give *definition* the series *versions*, all recorded at noon Eastern on *recorded*."""
    for effective_date, amount in versions:
        definition.amount_versions.append(TemplateAmountVersion(
            series_number=1, effective_date=effective_date, amount=Decimal(amount),
            created_at=datetime(
                recorded.year, recorded.month, recorded.day, 17, tzinfo=timezone.utc,
            ),
        ))
    db.session.commit()


def _states(definition, amount, effective_on):
    """State *amount* from *effective_on* and commit it."""
    tas.set_amount(definition, Decimal(amount), effective_on=effective_on)
    db.session.commit()


def _series(definition):
    """Return *definition*'s series as the database holds it, oldest first."""
    db.session.expire_all()
    return [
        (effective_date, str(amount))
        for effective_date, amount in tas.series_image(definition)
    ]


class TestTheFirstPrice:
    """``open_series``: no date, and only for a definition that states none yet."""

    def test_it_has_no_date_and_answers_every_day(self, definition):
        """However early or late the day."""
        tas.open_series(definition, Decimal("100.00"))
        db.session.commit()

        assert _series(definition) == [(None, "100.00")]
        for day in (date(2000, 1, 1), _TODAY, date(2100, 12, 31)):
            assert tas.amount_as_of(definition, day) == Decimal("100.00")

    def test_a_second_first_price_is_refused(self, definition):
        """A definition already stating a price takes a change, from a day."""
        _holds(definition, (None, "100.00"))

        with pytest.raises(ValueError, match="already states a price, so 120.00 is not"):
            tas.open_series(definition, Decimal("120.00"))
        db.session.commit()

        assert _series(definition) == [(None, "100.00")]

    def test_a_paycheck_states_none(self, app, seed_user):
        """A salary profile prices this definition, so no create door may."""
        del app
        paycheck = make_expense_template(db.session, seed_user, name="Paycheck")
        paycheck.amount_versions.clear()
        make_salary_profile(seed_user, db.session).template_id = paycheck.id
        db.session.commit()
        db.session.expire_all()
        paycheck = db.session.get(TransactionTemplate, paycheck.id)

        with pytest.raises(ValueError, match="does not own its amount"):
            tas.open_series(paycheck, Decimal("100.00"))
        assert _series(paycheck) == []

    def test_changes_alone_answer_nothing_before_the_first_of_them(self, definition):
        """A series no door writes: the missing first price is not filled in."""
        _holds(definition, (_SEPTEMBER, "120.00"))

        assert tas.amount_as_of(definition, _TODAY) is None
        assert tas.amount_as_of(definition, _SEPTEMBER) == Decimal("120.00")


class TestAPriceStatedFromADay:
    """It holds from that day until the next change somebody stated."""

    def test_a_yearly_bill_edited_before_its_next_due_date(self, definition):
        """$100.00, then $120.00 stated on 08-12: next January's bill reads $120.00."""
        _holds(definition, (None, "100.00"))

        _states(definition, "120.00", _TODAY)

        assert _series(definition) == [(None, "100.00"), (_TODAY, "120.00")]
        assert tas.amount_as_of(definition, date(2027, 1, 15)) == Decimal("120.00")
        assert tas.amount_as_of(definition, _YESTERDAY) == Decimal("100.00")

    def test_a_later_scheduled_change_still_wins_from_its_own_day(self, definition):
        """$130.00 from December stands when $110.00 is stated today."""
        _holds(definition, (None, "100.00"), (_DECEMBER, "130.00"))

        _states(definition, "110.00", _TODAY)

        assert _series(definition) == [
            (None, "100.00"), (_TODAY, "110.00"), (_DECEMBER, "130.00"),
        ]

    @pytest.mark.parametrize("effective_on", [date(2020, 1, 1), _TODAY, _DECEMBER])
    def test_the_price_already_in_effect_writes_nothing(self, definition, effective_on):
        """A rename re-submits the amount, and no day of it is a change."""
        _holds(definition, (None, "100.00"), recorded=_TODAY)
        before = definition.version_id

        _states(definition, "100.00", effective_on)

        assert _series(definition) == [(None, "100.00")]
        assert definition.version_id == before


class TestAFirstPriceCorrected:
    """Recorded today, answering today, and stated again from today: all three."""

    def test_the_same_day_it_is_put_right(self, definition):
        """$1,000.00 typed for $100.00 and fixed at once was never the price."""
        _holds(definition, (None, "1000.00"), recorded=_TODAY)

        _states(definition, "100.00", _TODAY)

        assert _series(definition) == [(None, "100.00")]

    def test_the_next_day_it_is_history(self, definition):
        """Recorded yesterday, it is what the bill cost until today."""
        _holds(definition, (None, "1000.00"), recorded=_YESTERDAY)

        _states(definition, "100.00", _TODAY)

        assert _series(definition) == [(None, "1000.00"), (_TODAY, "100.00")]

    @pytest.mark.parametrize("effective_on", [_JULY, _YESTERDAY, date(2026, 8, 13)])
    def test_from_any_other_day_it_is_a_change(self, definition, effective_on):
        """Recorded today, but the new price is stated from another day."""
        _holds(definition, (None, "100.00"), recorded=_TODAY)

        _states(definition, "120.00", effective_on)

        assert _series(definition) == [(None, "100.00"), (effective_on, "120.00")]

    def test_from_the_day_it_was_made_it_is_a_change_from_that_day(self, definition):
        """Recorded on 08-11, and $100.00 stated today as from 08-11.

        The figure stated names the day the first price was recorded, and it is stated
        a day later, so what the bill cost before 08-11 stays $1,000.00.
        """
        _holds(definition, (None, "1000.00"), recorded=_YESTERDAY)

        _states(definition, "100.00", _YESTERDAY)

        assert _series(definition) == [(None, "1000.00"), (_YESTERDAY, "100.00")]

    def test_a_first_price_no_longer_in_effect_is_left_alone(self, definition):
        """$120.00 from July answers today, so $130.00 changes that and not the first price."""
        _holds(definition, (None, "100.00"), (_JULY, "120.00"), recorded=_TODAY)

        _states(definition, "130.00", _TODAY)

        assert _series(definition) == [
            (None, "100.00"), (_JULY, "120.00"), (_TODAY, "130.00"),
        ]

    def test_the_owners_day_decides_it(self, definition):
        """Recorded at 11 PM on 08-11 in New York, which is already 08-12 in UTC."""
        _holds(definition, (None, "1000.00"))
        definition.amount_versions[0].created_at = datetime(
            2026, 8, 12, 3, 0, tzinfo=timezone.utc,
        )
        db.session.commit()

        _states(definition, "100.00", _TODAY)

        assert _series(definition) == [(None, "1000.00"), (_TODAY, "100.00")]


class TestAVersionThatStatesNoChangeIsDropped:
    """After either write door, and never the first price."""

    def test_a_rise_taken_back_leaves_the_first_price_alone(self, definition):
        """$100.00 stated from the rise's own day, then $110.00 from today holds past it."""
        _holds(definition, (None, "100.00"), (_SEPTEMBER, "120.00"))

        _states(definition, "100.00", _SEPTEMBER)
        assert _series(definition) == [(None, "100.00")]

        _states(definition, "110.00", _TODAY)
        assert tas.amount_as_of(definition, _DECEMBER) == Decimal("110.00")

    def test_a_rise_brought_forward_is_one_rise(self, definition):
        """September's $120.00, stated from August, does not stay on September too."""
        _holds(definition, (None, "100.00"), (_SEPTEMBER, "120.00"))

        _states(definition, "120.00", _TODAY)

        assert _series(definition) == [(None, "100.00"), (_TODAY, "120.00")]

    def test_the_one_after_a_dropped_one_goes_too(self, definition):
        """100, 120 from June, 100 from September: June taken back leaves no September."""
        _holds(
            definition,
            (None, "100.00"), (_JUNE, "120.00"), (_SEPTEMBER, "100.00"),
            (_DECEMBER, "130.00"),
        )

        _states(definition, "100.00", _JUNE)

        assert _series(definition) == [(None, "100.00"), (_DECEMBER, "130.00")]

    def test_a_first_price_put_right_to_the_next_one_drops_it(self, definition):
        """The first price stays, and the change that now states nothing goes."""
        _holds(definition, (None, "100.00"), (_SEPTEMBER, "120.00"), recorded=_TODAY)

        _states(definition, "120.00", _TODAY)

        assert _series(definition) == [(None, "120.00")]

    def test_a_figure_typed_on_a_row_drops_one_as_well(self, definition):
        """``restate_in_effect`` puts July's price right to the $100.00 before it."""
        _holds(
            definition,
            (None, "100.00"), (_JULY, "120.00"), (_SEPTEMBER, "130.00"),
        )

        tas.restate_in_effect(
            definition, Decimal("100.00"), on=_TODAY, series_number=tas.FIRST_SERIES,
        )
        db.session.commit()

        assert _series(definition) == [(None, "100.00"), (_SEPTEMBER, "130.00")]

    def test_dropping_one_moves_the_edit_forms_counter_once(self, definition):
        """The series changed, so a form opened before it is stale."""
        _holds(definition, (None, "100.00"), (_SEPTEMBER, "120.00"))
        before = definition.version_id

        _states(definition, "100.00", _SEPTEMBER)

        assert definition.version_id == before + 1
