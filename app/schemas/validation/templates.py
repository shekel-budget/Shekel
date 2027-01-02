"""Transaction-template create / update validation schemas."""


from marshmallow import (
    ValidationError,
    fields,
    pre_load,
    validate,
    validates_schema,
)

from app.schemas.validation._helpers import (
    _EFFECTIVE_DATE_RANGE,
    BaseSchema,
    RowId,
    _normalize_empty_inputs,
)
from app.schemas.validation._leftover import (
    LEFTOVER_ANSWER_KEY,
    LeftoverAnswerField,
    LeftoverAnswerFieldsMixin,
    PaycheckAnswerField,
)
from app.schemas.validation._next_due import NextDueFieldsMixin
from app.schemas.validation._recurrence import RecurrenceFormFieldsMixin
from app.services.recurrence import follows_card_due_dates
from app.utils.leftover import CHOOSE_WHAT_HAPPENS


#: The sentence a transaction template stated with no cadence meets (ruling
#: **R-BAL23**, plan step ``balance:X-bi-7b``).  ONE spelling, shared by the
#: create and the update schema, so the two doors refuse in the same words.
A_CADENCE_IS_REQUIRED = (
    "A recurring transaction needs a cadence -- choose how it repeats. "
    "Something that happens once is added on the Budget grid instead."
)


#: The sentence an expense or income definition stated on a card's due dates
#: meets (plan step ``credit_card:CC-6``): its form never offers them, so this
#: is what a crafted POST reads.
ONLY_A_TRANSFER_REPEATS_ON_DUE_DATES = (
    "Only a transfer into a credit card repeats on each statement's due date. "
    "Choose another way for this to repeat."
)


class TemplateCreateSchema(
    LeftoverAnswerFieldsMixin, RecurrenceFormFieldsMixin, BaseSchema,
):
    """Validates POST data for creating a transaction template.

    What happens to money left over is
    :class:`~app.schemas.validation._leftover.LeftoverAnswerFieldsMixin`'s: an
    expense says, and income has the one answer.

    **A transaction template REQUIRES a cadence since plan step
    ``balance:X-bi-7b``** (ruling **R-BAL23**, developer 2026-09-13 for the
    edit form too): a transaction definition with no rule is a ONE-OFF, made
    at the Budget grid through ``one_off.place_one_off`` and never through
    this form, so the form's *Does not repeat* option is gone and an empty or
    absent ``recurrence_unit`` is REFUSED here
    (:meth:`validate_a_cadence_is_chosen`) rather than read as "author no
    rule".  The transfer schemas keep the option: that form IS the one-time
    transfer's door until the transfer's own step decides.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map empties on nullable fields to None.

        HTML forms always submit every <input> element, even hidden ones,
        as empty strings.  Without this hook, those empty strings fail
        OneOf / Integer validation on optional fields.  A nullable field
        (``end_date``) keeps the key as an explicit ``None`` so clearing it
        on update actually persists.
        """
        return _normalize_empty_inputs(self, data)

    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(min=0),
    )
    category_id = RowId(required=True)
    transaction_type_id = RowId(required=True)
    account_id = RowId(required=True)

    companion_visible = fields.Boolean(load_default=False)

    # "I pay this myself" (step#7066): a box left unticked posts nothing, which is no.
    paid_by_hand = fields.Boolean(load_default=False)

    # Whether a bank closed on its due day takes it the business day before (step#1253); left
    # out, it goes the business day after, where every item starts (ruling#7743).
    business_day_before = fields.Boolean(load_default=False)

    # The recurrence controls this form submits are on
    # :class:`~app.schemas.validation._recurrence.RecurrenceFormFieldsMixin`,
    # every one of them shared with the transfer form since plan step
    # recurrence:R5-a dropped the one it did not share, the bill's separate
    # due day (ruling R-R96: a rule's own day is the day its rows are due).

    @validates_schema
    def validate_a_cadence_is_chosen(self, data, **_kwargs):
        """Refuse a transaction template stated with no cadence (**R-BAL23**).

        On a CREATE the unit is required outright: absent and empty are the
        same statement, that the owner chose nothing, and the form's
        placeholder posts the empty value.  :class:`TemplateUpdateSchema`
        narrows this to the PRESENT-and-empty case, because a partial update
        that omits the field means "leave the stored cadence alone".

        Raises:
            ValidationError: On the ``recurrence_unit`` field, with
                :data:`A_CADENCE_IS_REQUIRED`.
        """
        if data.get("recurrence_unit") is None:
            raise ValidationError(A_CADENCE_IS_REQUIRED, "recurrence_unit")

    @validates_schema
    def validate_no_card_due_dates(self, data, **_kwargs):
        """Refuse an expense or income definition on a card's due dates.

        A due date is a day a card's terms decide, and this definition pays no
        card, so the read pass would refuse it on every walk
        (``balance_at._definition_due_dates``).  Both the create and the update
        schema take this rule: an absent unit states no cadence to refuse.

        Raises:
            ValidationError: On the ``recurrence_unit`` field, with
                :data:`ONLY_A_TRANSFER_REPEATS_ON_DUE_DATES`.
        """
        unit = data.get("recurrence_unit")
        if unit is not None and follows_card_due_dates(unit):
            raise ValidationError(
                ONLY_A_TRANSFER_REPEATS_ON_DUE_DATES, "recurrence_unit",
            )


class TemplateUpdateSchema(NextDueFieldsMixin, TemplateCreateSchema):
    """Validates PUT data for updating a template.

    All fields optional (partial update), plus an effective date for
    recurrence regeneration.  One that leaves out what happens to money left
    over leaves it as it is; the route refuses that where the stored answer is
    not one the type may keep.

    ``version_id`` is the optimistic-locking counter; see
    :class:`TransactionUpdateSchema` for the contract.
    """

    # An UPDATE may omit the first occurrence, and the omission MEANS
    # something: "leave the stored one alone".  See
    # ``RecurrenceFormFieldsMixin.validate_recurrence_states_a_start`` for the
    # ruling and for where the one authoring branch of an update is refused
    # instead.
    recurrence_start_is_required = False

    # Likewise what happens to money left over.
    leftover_answer_is_required = False

    # The paycheck that answer starts with.  Left out, it is the current one; the
    # route refuses one the owner's schedule does not hold.
    leftover_start_period_id = RowId()

    @validates_schema
    def validate_a_cadence_is_chosen(self, data, **_kwargs):
        """Refuse CLEARING the cadence; an omitted unit leaves it alone.

        The update half of :meth:`TemplateCreateSchema.validate_a_cadence_is_chosen`.
        A submission that carries the field EMPTY is the placeholder (or the
        retired *Does not repeat*) being saved, which would delete the rule
        and turn a recurring definition into scattered one-offs listed
        nowhere -- refused.  A submission with no ``recurrence_unit`` at all is
        a partial update and states nothing about the cadence.

        Raises:
            ValidationError: On the ``recurrence_unit`` field, with
                :data:`A_CADENCE_IS_REQUIRED`.
        """
        if "recurrence_unit" in data and data["recurrence_unit"] is None:
            raise ValidationError(A_CADENCE_IS_REQUIRED, "recurrence_unit")

    # Override -- all fields optional for update.
    name = fields.String(validate=validate.Length(min=1, max=200))
    amount = fields.Decimal(places=2, as_string=True, validate=validate.Range(min=0))
    category_id = RowId()
    transaction_type_id = RowId()
    account_id = RowId()
    # Left out where the form does not ask, for an envelope or anything on a card, so the
    # stored answer stays for the day it is asked again.
    business_day_before = fields.Boolean()

    # The date this amount takes effect: STORED as a version of the
    # template's amount (plan step X-au-a) and, in the same value, the
    # bound the regeneration sweeps from.
    #
    # Bounded because an HTML date input accepts a four-digit-year typo
    # and the form STORES what it is given: an adversarial review submitted
    # ``0202-08-11``, which is a change in effect on every day the app
    # prices.
    # ``ck_template_amount_versions_effective_date_range`` mirrors the
    # window at the storage tier for raw-SQL writers.
    effective_from = fields.Date(validate=_EFFECTIVE_DATE_RANGE)

    # Optimistic-locking pin (commit C-18).
    version_id = RowId(validate=validate.Range(min=1))


class TemplateLeftoverSchema(RecurrenceFormFieldsMixin, BaseSchema):
    """What a press of the words on the Recurring page states: the answer, and only that.

    **The save it goes to is the edit form's**, so it is handed what that form's schema
    hands it: the answer, and a recurrence of which nothing is stated.
    """

    recurrence_start_is_required = False

    leftover_answer_id = LeftoverAnswerField(
        required=True, error_messages={"required": CHOOSE_WHAT_HAPPENS},
    )

    def __init__(self, **kwargs):
        """Build the schema over the answer alone; a field beside it is not read."""
        super().__init__(only=(LEFTOVER_ANSWER_KEY,), **kwargs)


class TemplateSuggestedAmountSchema(RecurrenceFormFieldsMixin, BaseSchema):
    """What a press of Use or Leave on the Budgets tab states: the line as it was drawn.

    The amount suggested, the day it would start and the item's version, each required, since
    the press is held to all three still being so (step#7650).

    **A Use goes to the edit form's save**, so it is handed what that form's schema hands it:
    the amount and its first day, and a recurrence of which nothing is stated.
    """

    recurrence_start_is_required = False

    amount = fields.Decimal(
        required=True, places=2, as_string=True, validate=validate.Range(min=0),
    )
    effective_from = fields.Date(required=True, validate=_EFFECTIVE_DATE_RANGE)
    version_id = RowId(required=True, validate=validate.Range(min=1))

    def __init__(self, **kwargs):
        """Build the schema over those three alone; a field beside them is not read."""
        super().__init__(only=("amount", "effective_from", "version_id"), **kwargs)


class RowRenameSchema(BaseSchema):
    """What the page that renames a whole row of one-time purchases states (step#6532)."""

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs: an item with no category yet may be saved with none picked."""
        return _normalize_empty_inputs(self, data)

    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    category_id = RowId()
    version_id = RowId(required=True, validate=validate.Range(min=1))


class UnplannedCreateSchema(BaseSchema):
    """What the form that sets money aside for one-time expenses states (step#6129).

    Everything else about the item is the route's to say: it is an expense, in every
    paycheck, on the account the owner's Budget grid opens on.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs, so a box left empty is refused as one not answered."""
        return _normalize_empty_inputs(self, data)

    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    amount = fields.Decimal(
        required=True, places=2, as_string=True, validate=validate.Range(min=0),
    )
    category_id = RowId(required=True)

    # The ``budget.pay_periods`` id of the first paycheck it is set aside in; the route
    # refuses one the owner's schedule does not hold.
    starts_with_period_id = RowId(required=True)

    leftover_answer_id = PaycheckAnswerField(required=True)


class AverageTickSchema(BaseSchema):
    """One tick in the list an owner's average is made of: whether it counts the expense."""

    counted = fields.Boolean(required=True)
