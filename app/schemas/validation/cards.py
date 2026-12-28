"""The credit card's forms: its terms (plan step credit_card:CC-2) and its APR (CC-3).

**The terms.**  ONE schema for ONE door: the "Card terms" form on the card's own page
renders every term every time, so a submit IS a whole version of the terms
(developer ruling **R-CC24**, 2026-09-18: one door, one schema), stated FOR the
date its ``effective_date`` names -- the door creates that version or corrects
the one already on that date (step#2331, **ruling#2333**: the terms are a
dated series).  A card's starting terms have no date (**ruling#6321**,
**ruling#6358**): their form draws no such control, so it loads as ``None``,
while a control sent blank is refused.  **When a statement
closes and falls due is entered as two dates copied off one statement**
(**ruling#6321**), and loads as the two facts they say, the due day and the days
from the close to it (:func:`app.services.card_statement.terms_printed_on`).
There is no
create / update pair here on purpose -- the loan has two because its CREATE
also seeds a rate row, and the interest door's
every-field-optional shape needs a "required when configuring for the first
time" branch that restates the NOT NULL rule the database already holds.  The
two statement dates and the three other NOT NULL terms are REQUIRED,
``cashback_rate`` among them: the form renders it pre-filled with ``0.00`` for a card with no
terms, so a browser always posts a value, and a submit that carries none is a
crafted or truncated POST rather than a choice -- refused, never silently
written as zero over a rate the owner stated.  The two nullable columns read
an empty control as NULL, the "not set" state the model documents.

E-28 / HIGH-06 / PA-02: both rates are validated as decimal fractions pinned
to ``[0, 1]``, matching the model's CHECKs, and the ``@pre_load`` converts the
form percent (``"2.5"``) to its fraction (``"0.025"``) so the schema's
``Range`` and the DB CHECK accept exactly the same set of values.

**The APR.**  :class:`CardAprSchema` is the second form, two controls, for the
set-by-date door (developer ruling **R-CC27**).

**The payment.**  :class:`CardPaymentSchema` is the third, one control, for the
door that switches the card's payment between payoff rows and a payment
scheduled with the card company (plan step credit_card:CC-6, task#2679).

**A payment toward a statement.**  :class:`StatementPaymentSchema` is the
fourth, for the door that plans the one the card page's warning offers
(task#4119).

**A redemption by hand.**  :class:`CashBackRedemptionSchema` is the fifth, for
the card page's Redeem door (step#1038, task#5577).

**A reading of the cash back.**  :class:`CashBackReadingSchema` is the sixth,
for the door that records what the card company's site showed (step#1038,
task#5578).
"""

from decimal import Decimal

from marshmallow import ValidationError, fields, post_load, pre_load, validate

from app.exceptions import StatementDatesRefused
from app.schemas.validation._helpers import (
    _EFFECTIVE_DATE_RANGE,
    _NON_NEGATIVE_MONETARY,
    _RATE_FRACTION_RANGE,
    BaseSchema,
    _normalize_empty_inputs,
    _normalize_percent_fields,
)
from app.services.card_payoff import PAYMENT_CHOICES
from app.services.card_statement import (
    refuse_a_statement_to_come,
    terms_printed_on,
)
from app.services.card_statement_payment import CHOICES as STATEMENT_PAYMENT_CHOICES
from app.utils.dates import display_today

#: What a figure outside its bounds is answered with, in the form's own units.
_PERCENT_BOUNDS = "Enter a percent from 0 to 100."
_FLOOR_BOUNDS = f"Enter an amount from $0.00 to ${_NON_NEGATIVE_MONETARY.max:,.2f}."
_OPTIONAL_AMOUNT_BOUNDS = (
    f"Enter an amount from $0.01 to ${_NON_NEGATIVE_MONETARY.max:,.2f}, or leave "
    f"the box blank."
)

#: A stored dollar figure that must be a real amount: above zero, under the
#: ceiling ``_NON_NEGATIVE_MONETARY`` states (read from it, so the two cannot
#: part).  The two nullable terms use it -- NULL is their "not set" state, so a
#: stored value is never zero (the model's ``IS NULL OR > 0`` CHECKs).
_POSITIVE_MONETARY = validate.Range(
    min=Decimal("0"), min_inclusive=False, max=_NON_NEGATIVE_MONETARY.max,
    error=_OPTIONAL_AMOUNT_BOUNDS,
)

#: A stored dollar figure of either sign, under the same ceiling either way
#: (read from ``_NON_NEGATIVE_MONETARY``, so the two cannot part): a cash back
#: reading, which may be below zero where the walk it checks is
#: (:mod:`app.models.card_cash_back_reading`).
_SIGNED_MONETARY = validate.Range(
    min=-_NON_NEGATIVE_MONETARY.max, max=_NON_NEGATIVE_MONETARY.max,
)


def _in_words(bounds: validate.Range, sentence: str) -> validate.Range:
    """Return *bounds*, both ends inside, refusing with *sentence*.

    The terms form draws each refusal beside its control (step#6149, Decision
    14), and marshmallow's own words state the bounds as stored: a percent as a
    fraction, a year as two dates.

    Args:
        bounds: The range whose two ends are read, so they keep one home.
        sentence: What the owner reads.

    Returns:
        The validator.
    """
    return validate.Range(min=bounds.min, max=bounds.max, error=sentence)


#: What each blank or unreadable statement date is answered with: which date,
#: and where to find it.
_CLOSING_DATE_MISSING = (
    "Enter the last day of the billing cycle from your latest card statement."
)
_DUE_DATE_MISSING = (
    "Enter the payment due date from your latest card statement."
)

#: What an "Effective from" sent blank, or that is no date, is answered with.
_EFFECTIVE_FROM_BLANK = (
    "Enter the day these terms took effect in \"Effective from\"."
)

#: What a day outside the calendar window is answered with: "26" typed for the
#: year, as on the closing date below.
_EFFECTIVE_FROM_YEAR = "Check the year, and type all four digits of it."

#: What a closing date outside the calendar window is answered with.  A date box
#: takes "26" typed for the year as the year 26, on both dates alike, and the
#: days between the two still look right.
_CLOSING_DATE_YEAR = (
    "Check the year on both dates from your card statement, and type all four "
    "digits of it."
)


class CreditCardTermsSchema(BaseSchema):
    """Validates the card terms form: one whole version of the card's terms.

    The seven terms it loads are the columns of
    :class:`~app.models.credit_card_params.CreditCardParams` by name, so the
    door hands them to :func:`~app.services.card_terms.set_terms` as they load.
    Two of the seven are not controls: the form posts the two statement dates,
    and :meth:`read_the_statement_dates` works out the two terms they say.
    Beside the seven it loads the day they start, ``effective_date``: ``None``
    for the card's starting terms, whose form has no such control.  It is
    bounded to the calendar window every effective-dated field holds, so a
    four-digit-year typo cannot become the series' earliest version
    (which governs every day before it).  The closing date is bounded the same,
    so a two-digit year is heard.  ``places`` mirrors each
    column's scale (``Numeric(5, 4)`` for the rates, ``Numeric(12, 2)`` for the
    dollar figures) so a stored value round-trips to the form without loss,
    the same contract the APY and escrow-inflation fields state.
    """

    _PERCENT_FIELDS = ("min_payment_percent", "cashback_rate")

    @pre_load
    def normalize_inputs(self, data, **_kwargs):
        """Normalize empty inputs, then convert percent fields to fractions.

        An empty ``auto_redeem_threshold`` or ``credit_limit`` becomes ``None``
        (their "not set" state); an empty required control is dropped so the
        field's own missing-data message names it.

        **An "Effective from" sent blank is kept**, for the field to refuse as no
        date: dropped, it would read as the form with no such control, and a
        forgotten date would rewrite the card's starting terms.
        """
        cleaned = _normalize_empty_inputs(self, data)
        if data.get("effective_date") == "":
            cleaned["effective_date"] = ""
        return _normalize_percent_fields(cleaned, self._PERCENT_FIELDS)

    @post_load
    def read_the_statement_dates(self, data, **_kwargs):
        """Work out the two terms the two statement dates say.

        Both dates are consumed here: neither is stored (Decision 5).

        Raises:
            ValidationError: On the control at fault, in the sentence
                :func:`~app.services.card_statement.terms_printed_on` gives
                (Decisions 6 and 8), or for starting terms
                :func:`~app.services.card_statement.refuse_a_statement_to_come`
                (Decision 13).
        """
        closes, due = data.pop("statement_closes_on"), data.pop("payment_due_on")
        try:
            terms = terms_printed_on(closes, due)
            if data["effective_date"] is None:
                refuse_a_statement_to_come(closes, display_today())
        except StatementDatesRefused as refused:
            raise ValidationError(str(refused), field_name=refused.field) from refused
        return {**data, **terms}

    effective_date = fields.Date(
        load_default=None,
        validate=_in_words(_EFFECTIVE_DATE_RANGE, _EFFECTIVE_FROM_YEAR),
        error_messages={"invalid": _EFFECTIVE_FROM_BLANK},
    )
    statement_closes_on = fields.Date(
        required=True,
        validate=_in_words(_EFFECTIVE_DATE_RANGE, _CLOSING_DATE_YEAR),
        error_messages={
            "required": _CLOSING_DATE_MISSING, "invalid": _CLOSING_DATE_MISSING,
        },
    )
    payment_due_on = fields.Date(
        required=True,
        error_messages={
            "required": _DUE_DATE_MISSING, "invalid": _DUE_DATE_MISSING,
        },
    )
    min_payment_percent = fields.Decimal(
        required=True, places=4, as_string=True,
        validate=_in_words(_RATE_FRACTION_RANGE, _PERCENT_BOUNDS),
    )
    min_payment_floor = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=_in_words(_NON_NEGATIVE_MONETARY, _FLOOR_BOUNDS),
    )
    # E-12: zero is a value, not missing -- so it is TYPED, never assumed.
    # The column's own default (``0`` on both tiers) serves the ORM
    # constructor and a raw INSERT; the door serves a form that always
    # carries the control, and a submit without it is refused above.
    cashback_rate = fields.Decimal(
        required=True, places=4, as_string=True,
        validate=_in_words(_RATE_FRACTION_RANGE, _PERCENT_BOUNDS),
    )
    auto_redeem_threshold = fields.Decimal(
        allow_none=True, load_default=None, places=2, as_string=True,
        validate=_POSITIVE_MONETARY,
    )
    credit_limit = fields.Decimal(
        allow_none=True, load_default=None, places=2, as_string=True,
        validate=_POSITIVE_MONETARY,
    )


class CardAprSchema(BaseSchema):
    """Validates the card's APR form: one ``budget.rate_history`` row, by date.

    Two controls and nothing else (plan step credit_card:CC-3, developer
    ruling **R-CC27**): the door sets the row for ``effective_date``,
    creating it or rewriting its rate, so a submit IS the row and a same-date
    resubmit is the correction.  The loan's :class:`RateChangeSchema` is not
    reused because it carries ``monthly_pi``, a recast P&I a card never has
    -- a payload naming one would store a figure on a card's row that nothing
    reads.

    E-28 / HIGH-06 / PA-02: ``interest_rate`` is validated as a decimal
    fraction pinned to ``[0, 1]``, matching ``ck_rate_history_valid_interest_rate``,
    and the ``@pre_load`` converts the form percent (``"24.99"``) to its
    fraction (``"0.2499"``); ``places`` mirrors the column's ``Numeric(7, 5)``.
    The effective date is bounded to the calendar window every effective-dated
    field holds, so a four-digit-year typo cannot become the series' earliest
    row.
    """

    _PERCENT_FIELDS = ("interest_rate",)

    @pre_load
    def normalize_inputs(self, data, **_kwargs):
        """Normalize empty inputs, then convert the percent field to a fraction."""
        data = _normalize_empty_inputs(self, data)
        return _normalize_percent_fields(data, self._PERCENT_FIELDS)

    effective_date = fields.Date(required=True, validate=_EFFECTIVE_DATE_RANGE)
    interest_rate = fields.Decimal(
        required=True, places=5, as_string=True, validate=_RATE_FRACTION_RANGE,
    )


class CardPaymentSchema(BaseSchema):
    """Validates the card's payment form: which of the four payments it has.

    One radio group (task#2679): payoff rows, or the statement balance,
    the minimum or everything on the card on each statement's due date.  Its
    values are :data:`app.services.card_payoff.PAYMENT_CHOICES`' tokens, read
    from there so the form and the door cannot part; the door looks the
    token up there for the payment it names.
    """

    payment = fields.String(
        required=True, validate=validate.OneOf(tuple(PAYMENT_CHOICES)),
    )


class StatementPaymentSchema(BaseSchema):
    """Validates a payment toward a statement: which statement, which choice.

    The card page's warning (task#4119): one form per statement short of
    its balance, its due date a hidden field, one radio group of
    :data:`app.services.card_statement_payment.CHOICES`' tokens, the amount box
    the ``typed`` choice reads, and the three figures the page drew for its
    choices (``0.00`` for an amount it did not offer), which the door compares
    with what its own pass reads (the service's module docstring).  The door
    plans the pass's figure, never one of these.

    **The amount's sign is the door's to refuse**, in its own sentence, and only
    for the ``typed`` choice: the box posts whatever choice is picked, so an
    amount left in it beside another choice is no refusal.  Here it is only a
    figure of cents under the stored ceiling.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map an empty amount box to None."""
        return _normalize_empty_inputs(self, data)

    due_on = fields.Date(required=True)
    choice = fields.String(
        required=True, validate=validate.OneOf(tuple(STATEMENT_PAYMENT_CHOICES)),
    )
    amount = fields.Decimal(
        allow_none=True, load_default=None, places=2, as_string=True,
        validate=validate.Range(max=_NON_NEGATIVE_MONETARY.max),
    )
    shown_minimum = fields.Decimal(required=True, places=2, as_string=True)
    shown_statement = fields.Decimal(required=True, places=2, as_string=True)
    shown_everything = fields.Decimal(required=True, places=2, as_string=True)


class CashBackRedemptionSchema(BaseSchema):
    """Validates a redemption of a card's cash back by hand: how much, which day, which form.

    The Cash back card's Redeem form (step#1038, task#5577): the day the owner
    redeemed it and the amount, both required, the amount a figure of cents
    under the stored ceiling; and the one-time key the form was drawn with
    (task#6169), required too, since a press that names no form cannot be told
    from the same press sent again.  **Its sign is the door's to refuse**, in its own
    sentence (``card_cash_back.redeem_by_hand``), as
    :class:`StatementPaymentSchema`'s is: a stock range message is not one
    this form says out loud (``routes._form_errors``), and the service is the
    one place every caller meets the refusal.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs, so a blank box is a missing one."""
        return _normalize_empty_inputs(self, data)

    form_key = fields.UUID(required=True)
    redeems_on = fields.Date(required=True)
    amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(max=_NON_NEGATIVE_MONETARY.max),
    )


class CashBackReadingSchema(BaseSchema):
    """Validates a reading of a card's cash back: the figure the site showed, and its day.

    The Cash back card's reading form (step#1038, task#5578, ruling#5570):
    the day and the figure, both required, the figure in cents of either
    sign (:data:`_SIGNED_MONETARY`).  Which days a reading may name, after
    the books' opening and not after today, is the service's to refuse in
    its own sentences (``card_cash_back_reading.record_reading``), since both
    bounds are the card's and the pass's, which a schema does not read.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs, so a blank box is a missing one."""
        return _normalize_empty_inputs(self, data)

    read_on = fields.Date(required=True)
    cash_back = fields.Decimal(
        required=True, places=2, as_string=True, validate=_SIGNED_MONETARY,
    )
