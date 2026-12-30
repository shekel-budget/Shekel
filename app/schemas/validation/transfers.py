"""Transfer-template and ad-hoc transfer validation schemas."""

from dataclasses import replace

from marshmallow import (
    fields,
    post_load,
    pre_load,
    validate,
    validates_schema,
    ValidationError,
)

from app.schemas.validation._helpers import (
    _EFFECTIVE_DATE_RANGE,
    _MONETARY_INPUT_CEILING,
    BaseSchema,
    PopupAct,
    RowId,
    _NON_NEGATIVE_MONETARY,
    _normalize_empty_inputs,
    _without_the_undone_payment,
    reject_figure_without_its_rendered_companion,
    reject_undo_without_its_version,
)
from app.schemas.validation._next_due import NextDueFieldsMixin
from app.schemas.validation._recurrence import RecurrenceFormFieldsMixin
from app.services.transfer_service import BalanceAnswer


SAME_ACCOUNT_TRANSFER_MESSAGE: str = "From and To accounts must be different."
"""Refusal for a transfer whose source and destination are one account.

Spelled once for the two doors that ask it: this module's
:func:`_reject_same_account_transfer`, which grades the pair a submission
CARRIES, and the transfer-template update route, which grades the pair the
write would LEAVE when the submission carries only one of the keys
(``routes/transfers/_helpers._first_template_fk_refusal``, plan step R7d-f-5).
"""


def _reject_same_account_transfer(data):
    """Reject a transfer whose source and destination are the same account.

    Shared cross-field rule for the transfer-template and ad-hoc transfer
    create schemas (DRY -- one implementation of the check).  A
    self-transfer moves no money: its two legs would sit on one account and
    net to zero; the route surfaces the message to the user.

    Runs only when both ``from_account_id`` and ``to_account_id`` are
    present in the deserialized payload -- a schema grades the WIRE, and a
    partial update carrying one key leaves the other stored.  The pair the
    write would LEAVE is graded at the update route, where the stored row is
    known (``_first_template_fk_refusal``), with the same sentence.

    Raises:
        ValidationError: If ``from_account_id`` equals ``to_account_id``.
    """
    if data.get("from_account_id") and data.get("to_account_id"):
        if data["from_account_id"] == data["to_account_id"]:
            raise ValidationError(SAME_ACCOUNT_TRANSFER_MESSAGE)


class TransferTemplateCreateSchema(RecurrenceFormFieldsMixin, BaseSchema):
    """Validates POST data for creating a transfer template."""

    # **The ONE create schema that may not require a first occurrence**, and
    # the exception is the DESTINATION rather than a relaxation (plan step
    # R7c-b, developer ruling 2026-08-15).  This form offers every active
    # account as a destination, so a recurring LOAN PAYMENT can be created
    # here -- and a loan payment's first occurrence is the loan's first
    # contractual installment, which the app derives and the form therefore
    # renders locked.  A locked control posts nothing.
    #
    # The rule is not dropped, it MOVED to where the destination is known:
    # ``_loan_destination.settle_first_occurrence`` derives it for a
    # loan and refuses a cadence without one for anything else, with this
    # module's own ``RECURRENCE_NEEDS_A_START``.  A schema never learns which
    # accounts are loans, which is the same reason the update path's one
    # authoring branch is refused in its route.
    #
    # ``TemplateCreateSchema`` keeps the requirement: a transaction template
    # has no destination account and can never be a loan payment.
    recurrence_start_is_required = False

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map empties on nullable fields to None."""
        return _normalize_empty_inputs(self, data)

    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(min=0, min_inclusive=False),
    )
    from_account_id = RowId(required=True)
    to_account_id = RowId(required=True)
    category_id = RowId(required=True)

    # "I pay this myself" (step#7066): a box left unticked posts nothing, which is no.
    paid_by_hand = fields.Boolean(load_default=False)

    # Whether a bank closed on its due day takes it the business day before (step#1253); left
    # out, it goes the business day after, where every item starts (ruling#7743).
    business_day_before = fields.Boolean(load_default=False)

    # Every recurrence control this form submits is on
    # :class:`~app.schemas.validation._recurrence.RecurrenceFormFieldsMixin`.

    # The pay period a NON-REPEATING transfer lands in
    # (``_instances.create_one_time_transfer``), and the transfer form's
    # alone.  It is NOT a recurrence control and has not been one since plan
    # step R7b-4: it sat on the shared mixin while ONE ``<select>`` meant two
    # things -- "First paycheck" for a repeating definition and "Pay period"
    # for a one-time transfer, relabelled by script on every unit change --
    # and that step gave the first meaning its own DATE control.  What is left
    # is a question only this kind can ask, so it is declared where that kind
    # is.  A transaction template that does not repeat generates nothing and
    # waits for the user; a transfer that does not repeat still moves money
    # exactly once, and this says when.
    start_period_id = RowId()

    @validates_schema
    def validate_different_accounts(self, data, **_kwargs):
        """Reject a transfer whose source and destination are the same account."""
        _reject_same_account_transfer(data)


class TransferTemplateUpdateSchema(NextDueFieldsMixin, TransferTemplateCreateSchema):
    """Validates PUT data for updating a transfer template.

    ``version_id`` is the optimistic-locking counter; see
    :class:`TransactionUpdateSchema` for the contract.
    """

    # An UPDATE may omit the first occurrence, and the omission MEANS
    # something: "leave the stored one alone".  See
    # ``RecurrenceFormFieldsMixin.validate_recurrence_states_a_start`` for the
    # ruling and for where the one authoring branch of an update is refused
    # instead.  It is what lets a loan payment -- whose bound the app derives,
    # and whose control therefore renders disabled -- be renamed at all.
    recurrence_start_is_required = False

    # Override -- all fields optional for update.
    name = fields.String(validate=validate.Length(min=1, max=200))
    amount = fields.Decimal(
        places=2, as_string=True, validate=validate.Range(min=0, min_inclusive=False)
    )
    from_account_id = RowId()
    to_account_id = RowId()
    category_id = RowId(allow_none=True)
    # Left out where the form does not ask, for a payment into a card: the stored answer stays.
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


class TransferCreateSchema(BaseSchema):
    """Validates POST data for creating an ad-hoc transfer."""

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map empties on nullable fields to None."""
        return _normalize_empty_inputs(self, data)

    from_account_id = RowId(required=True)
    to_account_id = RowId(required=True)
    amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(min=0, min_inclusive=False),
    )
    pay_period_id = RowId(required=True)
    scenario_id = RowId(required=True)
    name = fields.String(validate=validate.Length(max=200))
    category_id = RowId(required=True)
    notes = fields.String(allow_none=True, validate=validate.Length(max=500))
    due_date = fields.Date(allow_none=True)

    @validates_schema
    def validate_different_accounts(self, data, **_kwargs):
        """Reject a transfer whose source and destination are the same account."""
        _reject_same_account_transfer(data)


class BalanceAnswerField(fields.Field):
    """Whether a typed balance already includes a payment, as its radios post it.

    Loads a :class:`~app.services.transfer_service.BalanceAnswer`, or the balance form's
    :class:`~app.services.transfer_service.PaymentAnswer`, which spells the value for the
    page too, so what was asked about and the answer are one posted value and cannot
    disagree (**ruling#5127**).
    """

    default_error_messages = {"invalid": "Say whether the balance already includes it."}

    def __init__(self, loads=BalanceAnswer, **kwargs):
        """Name the answer the value spells.

        Args:
            loads: The class whose ``read`` reads it.
            **kwargs: marshmallow's own.
        """
        super().__init__(**kwargs)
        self._loads = loads

    def _deserialize(self, value, attr, data, **kwargs):
        """Return the answer *value* spells.

        Args:
            value: The submitted value.
            attr: The field name being loaded (marshmallow's contract).
            data: The whole payload being loaded (marshmallow's contract).
            **kwargs: Unused; marshmallow's contract.

        Returns:
            The answer.

        Raises:
            ValidationError: When it spells none.
        """
        answer = self._loads.read(value) if isinstance(value, str) else None
        if answer is None:
            raise self.make_error("invalid")
        return answer


class MatchedPaymentAnswerSchema(BaseSchema):
    """Validates what a MATCH says of one payment into a card (**ruling#6760**).

    Loads the pair ``(transfer id, BalanceAnswer)``.
    """

    transfer_id = RowId(required=True)
    balance_answer = BalanceAnswerField(required=True)
    paying_balance_answer = BalanceAnswerField()

    @post_load
    def pair(self, data, **_kwargs):
        """Return the payment with its whole answer; only a Yes speaks of the payer."""
        answer = data["balance_answer"]
        if answer.already_in:
            answer = replace(answer, paying=data.get("paying_balance_answer"))
        return data["transfer_id"], answer


class MatchedOpeningAnswerSchema(BaseSchema):
    """Validates what a MATCH says of what one of a transfer's accounts was opened with.

    Loads the pair ``(transfer id, BalanceAnswer)``.
    """

    transfer_id = RowId(required=True)
    opening_answer = BalanceAnswerField(required=True)

    @post_load
    def pair(self, data, **_kwargs):
        """Return the transfer with its answer."""
        return data["transfer_id"], data["opening_answer"]


class TransferUpdateSchema(BaseSchema):
    """Validates PATCH data for updating a transfer (inline edit).

    ``version_id`` is the optimistic-locking counter; see
    :class:`TransactionUpdateSchema` for the contract.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs, and what is typed over a payment being undone.

        An empty input on a nullable field is None.
        """
        return _without_the_undone_payment(_normalize_empty_inputs(self, data))

    @validates_schema
    def reject_an_undo_that_names_no_version(self, data, **_kwargs):
        """Refuse an undo that does not say which version it was drawn from."""
        reject_undo_without_its_version(data)

    # **Bounded at $0.00 and not above it, because a figure here may be an ECHO**
    # (task#3699, finding#3028).  The popovers post the Amount box on
    # every Save, and a card's worked-out payment with nothing to pay renders
    # $0.00 there: a figure the app works out may be $0.00 (ruling#3854).
    # This field's exclusive minimum refused that echo, so the row's notes, its
    # status and its untouched Save all answered 422.  A figure a person TYPES
    # must still be above $0.00, and whether it was typed has ONE producer,
    # the door's (``routes._authored_figure.figure_was_authored``), which no
    # schema imports, so that bound is graded there:
    # ``routes/transfers/_gates._reject_a_typed_amount_of_nothing``.
    amount = fields.Decimal(
        places=2, as_string=True, validate=validate.Range(min=0),
    )
    # WHAT THE FORM SHOWED in the Amount box, posted back beside whatever came
    # out of it (ruling **R-JR**, plan step X-au-h).  The transfer twin of
    # ``TransactionUpdateSchema.estimated_amount_as_rendered`` -- see it for why
    # the field is declared rather than left to ``unknown=EXCLUDE``, and why an
    # empty one reads as ABSENT.  ``routes._authored_figure`` states the rule
    # both doors apply.
    #
    # **On this table the companion is what keeps the question answerable at
    # all.**  Plan step X-au-f empties ``budget.transfers.amount`` for a
    # generated transfer, and the comparison this replaces read that column --
    # so ``submitted != stored`` would have been true for every call and every
    # save would have claimed a human re-priced the row (findings **N-436** and
    # **N-448**).  Comparing against what was RENDERED removes that dependency.
    #
    # **The debt this comment used to record is PAID, at plan step X-au-f-1.**
    # It read: both transfer templates render the box and its companion from
    # ``xfer.amount`` -- the raw column -- and Jinja renders ``None`` as the
    # literal string ``"None"``, which this field rejects; so X-au-f owed those
    # templates the resolved figure.  It does now.  Both forms read
    # ``budgets[xfer.id]`` off ``_render_helpers.transfer_budgets``, and the box
    # and its companion read the SAME expression, which is what makes the
    # comparison above answer about a figure rather than about a column.
    # Graded by
    # ``test_a_derived_transfer_renders_its_definitions_price_not_its_column``,
    # which fails on the code that edit replaced.  What survives is the refusal
    # itself: this field still rejects ``"None"``, so a template that regressed
    # to the column would fail loudly at the door rather than silently.
    #
    # **$0.00 is a figure the form can show** (task#3699): a card's
    # worked-out payment with nothing to pay, ``amount`` above says.
    amount_as_rendered = fields.Decimal(
        places=2, as_string=True, validate=validate.Range(min=0),
    )

    @validates_schema
    def reject_a_figure_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse an ``amount`` with no rendered companion (**R-JR**).

        See
        :func:`~app.schemas.validation._helpers.reject_figure_without_its_rendered_companion`
        for why a figure alone cannot be judged, and why refusing beats guessing
        in either direction.
        """
        reject_figure_without_its_rendered_companion(data, "amount")

    @validates_schema
    def reject_a_due_date_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse a ``due_date`` with no rendered companion, by the same rule (step#6885).

        Alone it cannot be told from the day the box was drawn with.  A page drawn before
        step#6885 held the day the item shows, which nobody need have given.
        """
        reject_figure_without_its_rendered_companion(data, "due_date")

    # Whether the card's typed balance already includes this payment (ruling#5127),
    # and for one not paid yet the day a Yes says it was sent (ruling#6698) and, where the
    # card works the payment out, how much (step#7183), which :meth:`complete_the_answer`
    # puts on the answer.  Absent where the popup did not ask or nobody answered; the
    # service refuses the second, and an amount that is not above $0.00.
    balance_answer = BalanceAnswerField()
    balance_sent_on = fields.Date()
    balance_sent_amount = fields.Decimal(
        places=2, validate=validate.Range(max=_MONETARY_INPUT_CEILING),
    )
    # What a Yes goes on to say: whether the payment was already out of the paying
    # account's typed balance (ruling#6763).
    paying_balance_answer = BalanceAnswerField()
    # Whether what each account was opened with already had the money (step#7251), which
    # :meth:`complete_the_answer` makes one ``opening_answers``.
    opening_answer_from = BalanceAnswerField()
    opening_answer_to = BalanceAnswerField()

    @post_load
    def complete_the_answer(self, data, **_kwargs):
        """Put on a Yes the day and the amount sent, and the paying account's answer.

        And put what is said of the two openings together.
        """
        openings = tuple(
            answer for field in ("opening_answer_from", "opening_answer_to")
            if (answer := data.pop(field, None)) is not None
        )
        if openings:
            data["opening_answers"] = openings
        said = {
            "sent_on": data.pop("balance_sent_on", None),
            "amount": data.pop("balance_sent_amount", None),
            "paying": data.pop("paying_balance_answer", None),
        }
        answer = data.get("balance_answer")
        if answer is not None and answer.already_in:
            data["balance_answer"] = replace(answer, **said)
        return data
    status_id = RowId()
    pay_period_id = RowId()
    name = fields.String(validate=validate.Length(max=200))
    category_id = RowId(allow_none=True)
    notes = fields.String(allow_none=True, validate=validate.Length(max=500))
    due_date = fields.Date(allow_none=True)
    # The day given that the box was drawn with, empty where nobody gave one
    # (step#6885).  ``allow_none`` because "no day" is an answer: dropped, a save of an
    # item with none would read as a form that says nothing of what it drew.
    due_date_as_rendered = fields.Date(allow_none=True)
    # The civil day the money moved, ONE BOX PER SIDE (ruling R-BAL108; plan
    # step balance:X-bi-6-4c-3, where it was one ``settled_on`` for both
    # shadows, ruling R-ED / plan step X-f1c).  ``settled_on_from`` is the
    # side the money leaves, ``settled_on_to`` the side it arrives at; the
    # route grades each against what THAT box was prefilled from, and a box
    # for a side borrowing the other's day renders EMPTY (ruling R-BAL164), so
    # any day typed there is that side's own.  Editable on a finalised
    # transfer for the reason ``routes/transactions/_helpers._LOCKED_EDIT_FIELDS``
    # carries: the locked fields are budget decisions, and this is an observed
    # fact about the bank.
    #
    # This door is the ONLY door onto the days finding **N-181** names: all 8
    # settled rows whose day the X-f1b backfill had to invent from a pay
    # period's start were transfer SHADOWS (four pairs), and a transfer's
    # days are its two side records' since plan step balance:X-bi-6-4d-2.
    #
    # Deliberately NOT ``allow_none``: an empty input loads as ABSENT ("leave
    # the day alone"), never as a request to clear it -- the service's stated
    # day cannot wrap ``None`` -- and the way to remove a day is to revert the
    # transfer to Projected.
    settled_on_from = fields.Date()
    settled_on_to = fields.Date()

    # WHAT MOVED, the transfer's one figure (developer ruling, 2026-08-17).
    # The Actual box: what the bank really took, which is a DIFFERENT fact
    # from the ``amount`` above and gets its own input rather than
    # overwriting the plan.
    #
    # Editable on a finalised transfer for the reason the day boxes above are,
    # and the two are one assertion's two halves: the #26 lock protects BUDGET
    # DECISIONS from being rewritten, and what the bank took is an OBSERVED
    # FACT, corrected when the statement disagrees.  Until this field existed a
    # transfer's DAY was correctable in place and its FIGURE was not, so
    # restating what moved meant reverting -- and a revert RETAINED the recorded
    # figure (until step#6229), so the re-settle re-booked the old number over
    # the re-planned one.
    #
    # A figure riding a settling ``status_id`` is the settle's; one on a pair
    # that stays settled is a CORRECTION; one on any other status is refused by
    # ``transfer_service._update._grade_submitted_figure`` with a designed
    # 400.  ``allow_none`` because an HTML form submits every input including
    # the empty ones, and an empty box means nobody typed a figure.
    #
    # **``_NON_NEGATIVE_MONETARY`` rather than a bare lower bound**, and the
    # ceiling is the load-bearing half: the figure is stored on the event of its
    # payment (``financial_event_shares.amount``), ``Numeric(12, 2)``, so a figure at or above
    # `10 ** 10` validates, reaches the seam, and dies at
    # the DATABASE with a ``DataError`` -- which is NOT a subclass of the
    # ``IntegrityError`` this route catches, so it surfaces as a 500 and the
    # user's Save appears to do nothing.  Plan step X-f2-c3 measured exactly
    # that on ``MarkDoneSchema`` and fixed it there; this field and its
    # transaction twin were declared with a bare ``Range(min=0)`` and inherited
    # the hole (found by adversarial review, 2026-08-18).
    settled_amount = fields.Decimal(
        places=2, as_string=True, allow_none=True,
        validate=_NON_NEGATIVE_MONETARY,
    )

    # The popup's word that it is where the press came from, and not the grid's quick
    # edit: a press refused because the popup was out of date, or lacked a question,
    # is answered by drawing it again (ruling **R-CC128**).
    from_popup = fields.Boolean()

    # Which button was pressed (step#5160):
    # ``TransactionUpdateSchema.act``'s twin.  No Credit: a transfer goes on no
    # card, so its popover draws none.
    act = fields.Enum(
        PopupAct, by_value=True,
        validate=validate.OneOf((PopupAct.PAID, PopupAct.UNDO)),
    )

    # Optimistic-locking pin (commit C-18).
    version_id = RowId(validate=validate.Range(min=1))
