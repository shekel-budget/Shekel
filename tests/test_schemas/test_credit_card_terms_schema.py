"""
Shekel Budget App -- ``CreditCardTermsSchema`` (plan step credit_card:CC-2)

The ONE schema behind the ONE terms door (developer ruling **R-CC24**).  What
is pinned:

* the two rate fields arrive as PERCENTS and load as FRACTIONS in the stored
  domain (E-28), quantized to the column's four places -- the tree's
  convention for every rate field, stated here so the rounding is a documented
  behaviour rather than a surprise;
* the last day of the billing cycle and the payment due date, copied off one
  statement (**ruling#6321**), load as the two terms they say, the due day and
  the days from the close to it (step#6149; every
  pair the rule takes and refuses is ``test_the_two_statement_dates.py``'s,
  this module that the schema asks it and names the control it refuses), and
  neither date is kept;
* those two dates and the three other NOT NULL terms are
  required -- ``cashback_rate`` so a rate the owner stated is never
  silently rewritten as zero by a submit that carries no value -- each named
  in the errors when missing, and an empty control on one of them reads as
  missing;
* a form with no effective date states the card's starting terms and loads
  ``None`` (Decision 13), and refuses a statement that has not closed yet, while
  one with that control EMPTY is refused, so a forgotten date never rewrites the
  starting terms;
* the two nullable dollar figures read an empty control as ``None`` (their
  "not set" state) and refuse zero when given, matching the model's
  ``IS NULL OR > 0`` CHECKs;
* every bound the model's CHECKs state is refused at the schema tier too, so
  an out-of-domain figure, or a date outside the calendar window, is a
  designed 400 rather than an IntegrityError.
"""

from datetime import date
from decimal import Decimal

import pytest
from marshmallow import ValidationError

from app.schemas.validation import CreditCardTermsSchema
from tests._test_helpers import freeze_today

#: A whole valid form, as the browser posts it (every control, as strings).  Its
#: statement closed Feb 20 and is due Mar 15: 8 days left of February and 15 of
#: March, 23.
_FORM = {
    "effective_date": "2026-03-01",
    "statement_closes_on": "2026-02-20",
    "payment_due_on": "2026-03-15",
    "min_payment_percent": "2.5",
    "min_payment_floor": "25.00",
    "cashback_rate": "1.5",
    "auto_redeem_threshold": "25.00",
    "credit_limit": "5000.00",
}

#: Each required control, and what a form without it is answered with.
_NOT_THERE = "Missing data for required field."
_REQUIRED = [
    (
        "statement_closes_on",
        "Enter the last day of the billing cycle from your latest card statement.",
    ),
    (
        "payment_due_on",
        "Enter the payment due date from your latest card statement.",
    ),
    ("min_payment_percent", _NOT_THERE),
    ("min_payment_floor", _NOT_THERE),
    ("cashback_rate", _NOT_THERE),
]


def _load(**overrides):
    """Load :data:`_FORM` with *overrides* applied (a value of ``None`` drops the key)."""
    form = {**_FORM, **overrides}
    form = {k: v for k, v in form.items() if v is not None}
    return CreditCardTermsSchema().load(form)


def _errors(**overrides):
    """The errors dict a refused load carries."""
    with pytest.raises(ValidationError) as excinfo:
        _load(**overrides)
    return excinfo.value.normalized_messages()


class TestTheWholeRowLoads:
    """A full form loads as the row the model stores."""

    def test_the_valid_form_loads_every_column(self):
        """Percents become fractions; the two dates say two terms; dollars keep two places."""
        data = _load()
        assert data == {
            "effective_date": date(2026, 3, 1),
            "payment_due_day": 15,
            "days_from_close_to_due": 23,
            "min_payment_percent": Decimal("0.0250"),
            "min_payment_floor": Decimal("25.00"),
            "cashback_rate": Decimal("0.0150"),
            "auto_redeem_threshold": Decimal("25.00"),
            "credit_limit": Decimal("5000.00"),
        }

    def test_a_percent_past_the_columns_places_is_quantized(self):
        """``1.875%`` loads as ``0.0188``: four places, the column's scale.

        The convention every rate field in this package follows (``places``
        mirrors the column), pinned so the rounding is a stated behaviour.
        A card stating a minimum to a thousandth of a percent is not a case
        the design names; if one arrives, this is the test that says the
        schema rounds rather than refuses.
        """
        data = _load(min_payment_percent="1.875")
        assert data["min_payment_percent"] == Decimal("0.0188")

    def test_the_bounds_of_each_domain_are_admitted(self):
        """0% and 100% for both rates, 1 day and the 31st, a zero floor, a one-cent limit."""
        data = _load(
            statement_closes_on="2026-03-30", payment_due_on="2026-03-31",
            min_payment_percent="100", cashback_rate="0",
            min_payment_floor="0", auto_redeem_threshold="0.01",
            credit_limit="0.01",
        )
        assert data["payment_due_day"] == 31
        assert data["days_from_close_to_due"] == 1
        assert data["min_payment_percent"] == Decimal("1")
        assert data["cashback_rate"] == Decimal("0")
        assert data["min_payment_floor"] == Decimal("0")
        assert data["auto_redeem_threshold"] == Decimal("0.01")
        assert data["credit_limit"] == Decimal("0.01")

    def test_the_first_and_the_most_days_are_admitted(self):
        """Closed Mar 4, due Apr 1: 27 days left of March and 1 of April, 28."""
        data = _load(statement_closes_on="2026-03-04", payment_due_on="2026-04-01")
        assert data["payment_due_day"] == 1
        assert data["days_from_close_to_due"] == 28

    @pytest.mark.parametrize("stated, loaded", [
        ("2000-01-01", date(2000, 1, 1)),
        ("2100-12-31", date(2100, 12, 31)),
    ])
    def test_both_ends_of_the_date_window_are_admitted(self, stated, loaded):
        """The first and last day of the calendar window load as dates.

        ``ck_credit_card_params_effective_date_range`` admits both ends
        (``CALENDAR_DATE_MIN`` and ``CALENDAR_DATE_MAX``), so the schema does.
        """
        assert _load(effective_date=stated)["effective_date"] == loaded

    @pytest.mark.parametrize("closes, due", [
        ("2000-01-01", "2000-01-26"),
        ("2100-12-31", "2101-01-25"),
    ])
    def test_both_ends_of_the_window_are_admitted_for_the_closing_date(
        self, closes, due,
    ):
        """Jan 1, 2000 and Dec 31, 2100, each due 25 days later, load."""
        data = _load(statement_closes_on=closes, payment_due_on=due)
        assert data["days_from_close_to_due"] == 25

    def test_the_csrf_token_is_excluded(self):
        """The form's ``csrf_token`` is dropped, not refused (``BaseSchema``)."""
        data = CreditCardTermsSchema().load({**_FORM, "csrf_token": "tok"})
        assert "csrf_token" not in data


class TestRequiredAndEmpty:
    """What an absent or empty control means, field by field."""

    @pytest.mark.parametrize("field, answer", _REQUIRED)
    def test_an_absent_required_field_is_named(self, field, answer):
        """Dropping *field* refuses the load naming it and nothing else."""
        errors = _errors(**{field: None})
        assert set(errors) == {field}
        assert errors[field] == [answer]

    @pytest.mark.parametrize("field, answer", _REQUIRED)
    def test_an_empty_required_control_reads_as_missing(self, field, answer):
        """A browser posts ``""`` for an untouched box; it is the same refusal."""
        errors = _errors(**{field: ""})
        assert set(errors) == {field}
        assert errors[field] == [answer]

    def test_a_form_with_no_effective_date_states_the_starting_terms(self, monkeypatch):
        """A first save's form has no such control: ``None``, on the day its statement closes."""
        freeze_today(monkeypatch, date(2026, 2, 20))
        assert _load(effective_date=None)["effective_date"] is None

    def test_an_empty_effective_date_is_refused_in_words(self):
        """``""`` is a change of terms with its day forgotten, never the starting terms."""
        assert _errors(effective_date="") == {
            "effective_date": [
                'Enter the day these terms took effect in "Effective from".',
            ],
        }

    @pytest.mark.parametrize("closes, due, said", [
        ("2026-02-21", "2026-03-15", "Feb 21, 2026"),
        # The year mistyped on both dates: 26 days apart in 2028, not 25.
        ("2028-02-10", "2028-03-07", "Feb 10, 2028"),
    ], ids=["tomorrow", "a leap year to come"])
    def test_starting_terms_off_a_statement_to_come_are_refused(
        self, monkeypatch, closes, due, said,
    ):
        """Read on Feb 20, 2026; the same dates with a day named are taken."""
        freeze_today(monkeypatch, date(2026, 2, 20))
        typed = {"statement_closes_on": closes, "payment_due_on": due}
        assert _errors(effective_date=None, **typed) == {
            "statement_closes_on": [
                f"The last day of the billing cycle, {said}, hasn't come yet. Copy "
                f"both dates from your latest statement, not the next one, and "
                f"check the year on both dates.",
            ],
        }
        assert _load(**typed)["effective_date"] == date(2026, 3, 1)

    @pytest.mark.parametrize("field", ("auto_redeem_threshold", "credit_limit"))
    def test_an_empty_nullable_control_loads_as_none(self, field):
        """``""`` on a nullable dollar figure IS its "not set" state."""
        data = _load(**{field: ""})
        assert field in data
        assert data[field] is None

    @pytest.mark.parametrize("field", ("auto_redeem_threshold", "credit_limit"))
    def test_an_absent_nullable_field_loads_as_none(self, field):
        """A form that never carried the control still yields the null state."""
        data = _load(**{field: None})
        assert data[field] is None

    def test_a_typed_zero_cashback_is_a_value(self):
        """``"0"`` on the cashback box is no cash back: stored as zero (E-12)."""
        assert _load(cashback_rate="0")["cashback_rate"] == Decimal("0")


class TestTheBoundsAreRefused:
    """Every CHECK the model states is a schema refusal first."""

    @pytest.mark.parametrize("field, value", [
        # 0 days, 29 days, and a due date that could be the 28th or the 31st.
        ("statement_closes_on", "2026-03-15"),
        ("statement_closes_on", "2026-02-14"),
        ("payment_due_on", "2026-02-28"),
        ("min_payment_percent", "100.01"),
        ("min_payment_percent", "-0.01"),
        ("cashback_rate", "100.01"),
        ("cashback_rate", "-0.01"),
        ("min_payment_floor", "-0.01"),
        ("min_payment_floor", "10000000.01"),
        ("auto_redeem_threshold", "0"),
        ("auto_redeem_threshold", "-1"),
        ("auto_redeem_threshold", "10000000.01"),
        ("credit_limit", "0"),
        ("credit_limit", "-1"),
        ("credit_limit", "10000000.01"),
        ("effective_date", "1999-12-31"),
        ("effective_date", "2101-01-01"),
    ])
    def test_an_out_of_domain_value_is_refused_on_its_field(self, field, value):
        """*field* = *value* is refused, and only that field is named."""
        errors = _errors(**{field: value})
        assert set(errors) == {field}

    @pytest.mark.parametrize("field", ("min_payment_percent", "cashback_rate"))
    def test_a_non_number_percent_is_refused_as_such(self, field):
        """The percent divide leaves an unparsable value for the field to name.

        ``_normalize_percent_fields`` passes an ``InvalidOperation`` through
        so the field's own "Not a valid number." is what the owner reads,
        rather than a 500 from the divide.
        """
        errors = _errors(**{field: "two"})
        assert errors == {field: ["Not a valid number."]}

    @pytest.mark.parametrize("closes, due", [
        # "26" typed for the year on both dates is the year 26, and 25 days apart.
        ("0026-12-13", "0027-01-07"),
        ("1999-12-31", "2000-01-25"),
        ("2101-01-01", "2101-01-26"),
    ])
    def test_a_year_out_of_the_window_on_both_dates_says_to_check_it(
        self, closes, due,
    ):
        """Each pair is 25 days apart, so only the year is wrong, and it is named."""
        errors = _errors(statement_closes_on=closes, payment_due_on=due)
        assert errors == {"statement_closes_on": [
            "Check the year on both dates from your card statement, and type all "
            "four digits of it.",
        ]}

    @pytest.mark.parametrize("field, answer", _REQUIRED[:2])
    def test_an_unreadable_statement_date_says_what_to_enter(self, field, answer):
        """The 30th of February is no date: the control's own sentence, not a 500."""
        errors = _errors(**{field: "2026-02-30"})
        assert errors == {field: [answer]}
