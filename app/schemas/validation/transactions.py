"""Ad-hoc transaction and mark-done validation schemas."""


from marshmallow import (
    fields,
    pre_load,
    validate,
    validates_schema,
)

from app.schemas.validation._helpers import (
    BaseSchema,
    PopupAct,
    RowId,
    ShownIds,
    _NON_NEGATIVE_MONETARY,
    _normalize_empty_inputs,
    _without_the_undone_payment,
    reject_figure_without_its_rendered_companion,
    reject_undo_without_its_version,
)
from app.schemas.validation._leftover import (
    PAYCHECK_ANSWER_KEY,
    LeftoverAnswerField,
    LeftoverAnswerFieldsMixin,
    PaycheckAnswerField,
)
from app.schemas.validation._one_time_answer import OneTimeAnswerSchema


class TransactionUpdateSchema(BaseSchema):
    """Validates PATCH data for updating a transaction: the ROW's own fields.

    **Loaded for a row whose item is NOT editable at the popover** -- a
    recurring definition's generated row -- and inherited by
    :class:`TransactionItemUpdateSchema` for every other row.  The two
    tracking / visibility flags left this schema at plan step
    ``balance:X-bi-7b`` (ruling **R-BAL20**): a generated row reads them off
    its definition, so a flag posted for such a row reached only the sealed,
    dead cell on the row -- finding **BAL-484**'s writer.  Declared nowhere on
    this schema, that write is unrepresentable through the PATCH door rather
    than refused by a gate: ``unknown`` is ``EXCLUDE``.

    ``name`` and ``category_id`` stay here.  A one-off's are its
    DEFINITION's and the door lands them there
    (``routes/transactions/_field_updates``); a generated row's are its
    definition's too, and a crafted PATCH still writes the row's copy, which
    the next regeneration rewrites -- the same shape the due-date gate
    closed for that field and no step has yet closed for these two.

    ``version_id`` is the optimistic-locking counter from the row at
    the moment the cell or popover was rendered.  The route handler
    compares the submitted value against ``Transaction.version_id``
    and short-circuits with 409 Conflict if they differ -- a stale-
    form check that catches the Tab-1/Tab-2 race even when the two
    requests are sequential rather than truly concurrent.  Optional
    so callers without a way to plumb the version through still
    pass validation; in that case only the SQLAlchemy
    ``version_id_col`` race detection applies, which catches the
    truly-concurrent case at flush time.  See commit C-18 of the
    2026-04-15 security remediation plan.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs, and what is typed over a payment being undone.

        An empty input on a nullable field is None.
        """
        return _without_the_undone_payment(_normalize_empty_inputs(self, data))

    @validates_schema
    def reject_an_undo_that_names_no_version(self, data, **_kwargs):
        """Refuse an undo that does not say which version of the row it was drawn from."""
        reject_undo_without_its_version(data)

    name = fields.String(validate=validate.Length(min=1, max=200))
    estimated_amount = fields.Decimal(places=2, as_string=True, validate=validate.Range(min=0))
    # WHAT THE FORM SHOWED in the Estimated box, posted back beside whatever
    # came out of it (ruling **R-JR**, plan step X-au-h).  It is not written to
    # any column and never reaches the row: the door compares the two to decide
    # whether a HUMAN authored this figure, which is the question
    # ``routes._authored_figure`` states in full.
    #
    # **Declared here so a submission carrying one is not silently discarded.**
    # ``unknown`` is ``EXCLUDE``, so an undeclared companion would vanish
    # in ``load()`` -- and the rule below, seeing it absent, would then refuse
    # every save this form makes.  Declaring it is what makes the refusal a
    # statement about the FORM rather than about this schema.
    #
    # Not ``allow_none``: an empty companion means the form stated nothing
    # about what it rendered, and ``_normalize_empty_inputs`` drops it so the
    # payload reads as ABSENT -- which the rule below refuses, rather than
    # letting an explicit null read as a figure nobody rendered.
    estimated_amount_as_rendered = fields.Decimal(
        places=2, as_string=True, validate=validate.Range(min=0),
    )

    @validates_schema
    def reject_a_figure_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse an ``estimated_amount`` with no rendered companion (**R-JR**).

        See
        :func:`~app.schemas.validation._helpers.reject_figure_without_its_rendered_companion`
        for why a figure alone cannot be judged, and why refusing beats guessing
        in either direction.
        """
        reject_figure_without_its_rendered_companion(data, "estimated_amount")

    @validates_schema
    def reject_a_day_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse a ``credit_on`` with no rendered companion, by the same rule (step#5160).

        Alone it cannot be told from the day the popup drew, which says nothing
        about a payment another button records.
        """
        reject_figure_without_its_rendered_companion(data, "credit_on")

    @validates_schema
    def reject_a_due_date_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse a ``due_date`` with no rendered companion, by the same rule (step#6885).

        Alone it cannot be told from the day the box was drawn with.  A page drawn before
        step#6885 held the day the item shows, which nobody need have given.
        """
        reject_figure_without_its_rendered_companion(data, "due_date")

    @validates_schema
    def reject_an_answer_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse a paycheck's own answer with no rendered companion, by the same rule.

        Alone it cannot be told from the button the card drew pressed (step#6530).
        """
        reject_figure_without_its_rendered_companion(data, PAYCHECK_ANSWER_KEY)

    # WHAT MOVED, and the ONLY thing this door may do with one is hand it to a
    # SETTLE arriving in the same request (plan step X-au-c3).  A figure without
    # a settling status is refused by
    # ``transaction_service.apply_requested_status`` with a designed 400.
    #
    # **The full-edit popover's Actual box submits it** (developer ruling,
    # 2026-08-17): a settled row's figure is an observed fact, so it is
    # correctable in place rather than only by reverting.  It stayed declared
    # through the period when no form sent one, and that is worth keeping if a
    # form ever stops: ``unknown`` is ``EXCLUDE``, so deleting the field
    # would make a stale or crafted submission's figure vanish in silence
    # instead of being refused, and a silently dropped money field is how a
    # user's typed number disappears.
    # ``allow_none`` because an HTML form submits every input including the
    # empty ones, and an empty box means nobody typed a figure.
    #
    # **Bounded ABOVE as well**, by the shared monetary ceiling: the column is
    # ``Numeric(12, 2)``, so a bare lower bound let a figure at or above
    # `10 ** 10` reach the database and die there as a ``DataError`` -- a
    # sibling of ``IntegrityError``, not a subclass, so this route's except-list
    # missed it and the user's Save 500'd in silence.  ``MarkDoneSchema`` below
    # already carries the ceiling for the measurement plan step X-f2-c3 made;
    # this door did not until an adversarial review found the gap (2026-08-18).
    settled_amount = fields.Decimal(
        places=2, as_string=True, allow_none=True,
        validate=_NON_NEGATIVE_MONETARY,
    )
    status_id = RowId()
    pay_period_id = RowId()
    category_id = RowId()
    notes = fields.String(allow_none=True, validate=validate.Length(max=500))
    due_date = fields.Date(allow_none=True)
    # The day given that the box was drawn with, empty where nobody gave one
    # (step#6885).  ``allow_none`` because "no day" is an answer: dropped, a save of an
    # item with none would read as a form that says nothing of what it drew.
    due_date_as_rendered = fields.Date(allow_none=True)
    # The civil day the money moved (ruling R-ED, plan step X-f1c).  Editable on
    # a FINALISED row, unlike every other money field: the locked set protects
    # BUDGET DECISIONS the user made (amount, period, category, due date) from
    # being rewritten after the fact, and this is not one -- it is an OBSERVED
    # FACT about their bank, which gets corrected when the statement disagrees.
    # The same line ``TransactionEntry`` draws one table over, where
    # ``purchased_on`` is guarded and ``settled_on`` is freely editable.
    #
    # Deliberately NOT ``allow_none``: an empty input loads as ABSENT (see
    # ``_normalize_empty_inputs``), i.e. "leave the day alone", never as a
    # request to clear it.  A settled row always carries the day its money
    # moved -- the way to remove one is to move the row out of the settled
    # band, which the status seam does as part of the same write.
    settled_on = fields.Date()
    # WHICH ACCOUNT the money moved through -- the TENDER (plan step
    # ``credit_card:CC-5-3``, ruling **R-CC15**): the popover's "Paid from"
    # picker, posted on every Save beside ``settled_amount`` and ``settled_on``
    # and read the same way -- an echo of what the row records is dropped, a
    # different account beside a settling or settled status re-points the
    # payment's covering movement, and one beside a status that settles
    # nothing is refused (``status_seam.tender_for_status``).  It reaches the
    # record only through ``transaction_service.apply_requested_status``,
    # never the ``setattr`` loop (``_SEAM_OWNED_FIELDS``).  The row's OWNER
    # gates it, never the caller (ruling **R-CC11**); a foreign id is the
    # door's 404.  Rendered only when "Paid from" offers a choice
    # (``movement_account.paid_from_accounts``, ruling#3227; drawn
    # only for two or more, ruling **R-CC34**), so a one-account form posts nothing here
    # and ``_normalize_empty_inputs`` drops an empty select.
    tender_account_id = RowId()
    # The bank lines the popover's withdrawal captions NAMED (plan step
    # ``credit_card:CC-5-4a-5``, rulings **R-CC81** / **R-CC127**): posted on
    # every popover Save, empty when they name none, so the act a Save reaches
    # can refuse a press whose page was out of date.  Absent from the grid's
    # quick edit, whose door then names nothing.  ``allow_none`` is presence:
    # :class:`~app.schemas.validation._helpers.ShownIds` says why.
    shown_lines = ShownIds(allow_none=True)
    # Which button was pressed (step#5160): Paid and Received save the boxes as
    # Save does, then settle the row; Credit saves them, then puts it on a
    # card; Undo takes a paid row's payment away and saves the item's boxes.
    # Absent on Save and from the grid's quick edit.
    # ``routes._popup_act`` takes it out before the field loop.
    act = fields.Enum(PopupAct, by_value=True)
    # The two boxes beside CREDIT: the day it puts the row on the card, and the
    # card when the owner has two or more.  Every press of the form posts them
    # (``routes/transactions/_press.take_credit`` says who reads which), so
    # neither shares a name with a box another button reads: as ``settled_on``
    # an untouched day would date a payment from checking by the bill's due
    # date.  Not ``allow_none``: an empty box loads as absent, a press that
    # named none.  The day drawn is posted beside the day in the box, as the
    # Estimated box's figure is and for its reason (ruling **R-JR**).
    credit_on = fields.Date()
    credit_on_as_rendered = fields.Date()
    credit_card_account_id = RowId()
    # What ONE paycheck does with this envelope's money left over (step#6530),
    # and the answer the card was drawn with: one of the two buttons is always
    # pressed, so an answer alone says only that they were drawn.
    paycheck_leftover_answer_id = PaycheckAnswerField()
    paycheck_leftover_answer_id_as_rendered = PaycheckAnswerField()

    version_id = RowId(validate=validate.Range(min=1))


class TransactionItemUpdateSchema(TransactionUpdateSchema, OneTimeAnswerSchema):
    """The row's fields plus the settings of the ITEM the row is.

    Loaded by the PATCH door for a PLACED row alone -- a rule-less
    definition's, whose answer for money left over and visibility flag are the
    definition's and land there (plan step ``balance:X-bi-7b``, rulings **R-BAL23**,
    **R-BAL36**).  Until the family's cutover (``balance:X-bi-7d-2``, ruling
    **R-BAL73**) it was loaded for every non-recurring row: a legacy
    link-less one-off stated its flags in cells of its own.  Those cells are
    gone, and every row names a definition (``Transaction.recurs`` says
    why), so every other row is a recurring definition's and loads the row
    schema, which declares neither.

    **What the row says of the money set aside for one-time expenses is the ROW's**
    (step#6129), and is here because no repeating item's row is asked.

    The first two carry deliberately NO load_default: the quick-edit and inline
    PATCH forms render no control for them, and without a default a PATCH that
    omits them leaves them untouched, so a quick-edit cannot silently
    clear them.  The popover's visibility checkbox has a hidden "false" beside
    it, so an explicit true or false is always submitted where it is drawn.
    """

    leftover_answer_id = LeftoverAnswerField()
    companion_visible = fields.Boolean()
    # The DEFINITION's optimistic-locking counter, rendered by the card for a
    # placed row (whose price, name, category and flags live there) and
    # compared by the route beside the row's own ``version_id``: a save that
    # touches only the definition bumps only its counter, so without this a
    # second stale card would overwrite the first's price in silence.  The
    # route ignores it for any row that is not placed.
    template_version_id = RowId(validate=validate.Range(min=1))


class TransactionCreateSchema(LeftoverAnswerFieldsMixin, OneTimeAnswerSchema):
    """Validates POST data for creating a ONE-OFF from the Add Transaction modal.

    A one-off is a rule-less DEFINITION plus its placed row since plan step
    ``balance:X-bi-7b`` (ruling **R-BAL20**), so this schema validates the
    inputs to BOTH: what the definition says (``name``, the figure, the
    category, the type, what happens to money left over, whether a companion
    sees it) and where its row goes (the account, the paycheck, the scenario,
    an optional due date and note).  The route hands the first set to
    ``one_off.OneOffToPlace`` and the second to the producer's placing
    arguments.
    """

    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    estimated_amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(min=0),
    )
    account_id = RowId(required=True)
    pay_period_id = RowId(required=True)
    scenario_id = RowId(required=True)
    category_id = RowId(required=True)
    transaction_type_id = RowId(required=True)
    # No ``status_id``: a transaction is born Projected (the route assigns it
    # unconditionally).  The only path to a settled status is the status seam
    # (``status_seam.apply_status_change``), so a submitted status is dropped by
    # ``unknown=EXCLUDE`` rather than minting a born-settled row that
    # would have no settle day, bypass ``verify_transition``, and post
    # nothing to the ledger.  Record an already-paid item by creating it
    # Projected, then marking it done.
    notes = fields.String(allow_none=True, validate=validate.Length(max=500))
    due_date = fields.Date(allow_none=True)
    # The DEFINITION's visibility flag (plan step ``balance:X-bi-7b``), which
    # the row it places reads from there.  load_default=False so an unticked
    # box, which posts nothing, is off.
    companion_visible = fields.Boolean(load_default=False)


class InlineTransactionCreateSchema(LeftoverAnswerFieldsMixin, OneTimeAnswerSchema):
    """Validates POST data for creating a ONE-OFF from a grid cell.

    The same definition-plus-row split :class:`TransactionCreateSchema`
    describes, minus the due date the cell's forms do not offer (the row
    states none, and is due on its paycheck's first day).
    Unlike TransactionCreateSchema, the name field is OPTIONAL: the
    quick-create form offers it so an ad-hoc row can be named at the
    Tier-1 entry point (grid audit A5), and the route falls back to the
    category display name when it is omitted or left blank (the
    ``strip_empty_strings`` hook drops an empty submit, so the loaded
    payload simply lacks the key).
    """

    name = fields.String(validate=validate.Length(min=1, max=200))
    estimated_amount = fields.Decimal(
        required=True, places=2, as_string=True,
        validate=validate.Range(min=0),
    )
    account_id = RowId(required=True)
    category_id = RowId(required=True)
    pay_period_id = RowId(required=True)
    transaction_type_id = RowId(required=True)
    scenario_id = RowId(required=True)
    # No ``status_id``: born Projected (see TransactionCreateSchema).  A
    # submitted status is dropped by ``unknown=EXCLUDE``; the route assigns
    # Projected and the status seam owns every later transition.
    notes = fields.String(allow_none=True, validate=validate.Length(max=500))
    # The DEFINITION's visibility flag, as on :class:`TransactionCreateSchema`:
    # off from the quick-create form, which has no box for it.
    companion_visible = fields.Boolean(load_default=False)

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map empties on nullable fields to None."""
        return _normalize_empty_inputs(self, data)


class MarkDoneSchema(BaseSchema):
    """Validates POST data for the mark-done status route.

    Used by ``transactions.mark_done`` (both transfer-shadow and
    regular branches) and, since plan step X-f2-c2, by the reconcile
    panel's amount boxes
    (``routes.accounts.reconcile._submitted_amounts``) -- the same
    question feeding the same parameter of the same verb, so one field
    declaration answers it.  Marshmallow's Decimal field rejects
    malformed numeric input with a clean field-level 400 instead of
    the route's catch-and-translate 400, and
    ``_NON_NEGATIVE_MONETARY`` is the schema-tier counterpart to
    ``status_seam.Settlement``'s refusal of a negative figure (the DB
    CHECK ``ck_transactions_settled_amount`` on the row's own
    ``settled_amount`` said the same through plan step
    ``balance:X-bi-4b-1``; that column, ``actual_amount`` until X-au-c3,
    went at X-bi-4b-2 and the record is the covering movement).

    **Its UPPER bound is what plan step X-f2-c3 added, and the lower
    half alone was a 500.**  The record's figure
    (``budget.transaction_entries.amount``) is ``numeric(12, 2)``, so a
    figure at or above ``10 ** 10`` cannot be stored: it passed the
    ``>= 0`` validator, reached the settle verb and raised
    ``NumericValueOutOfRange`` (SQLSTATE 22003) at flush -- unhandled,
    so a 500 on a door an ordinary crafted POST reaches.  The reconcile
    panel commits a whole statement walk in ONE transaction, so a
    single unstorable box discarded every other tick submitted beside
    it.  Sharing the app's own monetary range rather than declaring a
    second one is the point: a bound this field states for itself is a
    second answer to "what is a valid money input", on a money path.
    50 of this package's 104 ``fields.Decimal`` declarations still carry
    no upper bound, which is ledger finding **N-256** rather than this
    step's to sweep.

    ``allow_none=True`` because an HTML form submits every input
    including the empty ones, so an empty box loads as ``None`` and
    means "nobody typed a figure".

    **What ``None`` MEANS changed at plan step X-au-c3**, and this
    paragraph said the opposite until an adversarial review caught it
    (2026-08-18).  It used to mean "leave the column untouched", because
    a settled row recording nothing was a legal state and every reader
    fell back to the row's plan.  A settle now always RECORDS what
    moved, so ``None`` means "nobody typed one, so record what the
    settle resolved" -- the rule
    ``transaction_service.settle_transaction`` states in those words.
    Audit references: F-042 / F-162 / commit C-27 of the 2026-04-15
    security remediation plan.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Drop empty inputs; map empties on nullable fields to None.

        HTML forms always submit every <input> element, including
        empty ones, as empty strings.  Without this hook, an
        unfilled ``actual_amount`` field would arrive as ``""`` and
        fail Decimal coercion -- defeating the point of replacing
        the inline try/except.  Since ``actual_amount`` is
        ``allow_none``, an empty input now loads as an explicit
        ``None``, which the routes treat the same as an absent key:
        leave the column untouched (their reads are
        ``data.get``/``is not None``-guarded, so a ``None`` never
        nullifies a previously recorded actual amount).
        """
        return _normalize_empty_inputs(self, data)

    settled_amount = fields.Decimal(
        places=2, as_string=True, allow_none=True,
        validate=_NON_NEGATIVE_MONETARY,
    )


class EnvelopeCloseSchema(BaseSchema):
    """What a companion's "Close this envelope" posts: the figures its question named.

    Both are compared with what is true now and nothing else is done with either
    (``routes.transactions.companion_envelope.close_envelope``), so no range is asked
    of them.  Both are required, as :class:`TransactionReopenSchema`'s version is:
    the card is the one page that posts here (step#7082).
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Read a blank *spent* as ``None``: nothing was bought, which is an answer."""
        return _normalize_empty_inputs(self, data)

    plan = fields.Decimal(required=True)
    #: Blank where nothing was bought: the question is then whether to record it all.
    spent = fields.Decimal(required=True, allow_none=True)


class TransactionReopenSchema(BaseSchema):
    """What a companion's Undo posts: the version of the row its card was drawn at.

    Required, unlike the popup's: the card this door answers is the one page that
    posts to it, so a request without one was not made by a page (step#7082).
    """

    version_id = RowId(required=True, validate=validate.Range(min=1))


class TransactionDeleteSchema(BaseSchema):
    """What a row's delete dialog NAMED, sent back as the DELETE's query string.

    Plan step ``credit_card:CC-5-4a-5``.  The bank lines the dialog's clause
    named (ruling **R-CC127**), and the purchases its question counted (ruling
    **R-CC131**, developer 2026-10-04, "Refuse and redraw": *"The dialog also
    sends back the purchases it named. At 10:02 they differ, so nothing is
    deleted"*).  ``allow_none`` on both is presence: :class:`ShownIds` says
    why, and a dialog naming no purchase posts the field empty.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Map an empty field to ``None``: a dialog that named nothing."""
        return _normalize_empty_inputs(self, data)

    shown_lines = ShownIds(allow_none=True)
    shown_purchases = ShownIds(allow_none=True)
