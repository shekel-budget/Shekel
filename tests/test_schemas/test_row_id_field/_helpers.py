"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_schemas/test_row_id_field.py``, moved verbatim by ``tools/split``.
"""

import ast


#: Field types that CONTAIN another field rather than declaring one
#: themselves.  ``fields.List(RowId())`` is a row-id declaration and
#: ``fields.List(fields.Integer())`` is a lax one, and both scanners in
#: ``test_no_id_field_was_missed.py`` read the OUTER callee -- so without
#: unwrapping, a container is a hole exactly the size of this gate.  Added at
#: plan step ``bank_import:X-f6a-2``, which declared the package's first
#: ``fields.List`` of ids and was caught by the completeness arm rather than by
#: the sweep the arm exists to protect.
_CONTAINER_FIELD_SPELLINGS = frozenset({"List", "Tuple"})


def _field_callee(call):
    """Return the field type a declaration's right-hand side really builds.

    Reads the callee token, then UNWRAPS a container: a ``fields.List`` is not
    a field type, it is a wrapper around one, and grading the wrapper would
    grade nothing.  Nested containers unwrap all the way down, because
    ``List(List(Integer()))`` is as lax as ``Integer()``.

    A container built with no inner field -- ``fields.List()`` is a
    ``TypeError`` at import, so this cannot arise from working code -- reports
    the container itself, which fails the completeness arm rather than passing
    silently.

    Args:
        call: The :class:`ast.Call` on the right of the assignment.

    Returns:
        The callee token as a string, or ``None`` for a callee shape neither
        scanner recognises (which the completeness arm then reports).
    """
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name in _CONTAINER_FIELD_SPELLINGS and call.args:
        inner = call.args[0]
        if isinstance(inner, ast.Call):
            return _field_callee(inner)
    return name


#: Every source spelling of marshmallow's lax integer field.  ``fields.Int`` IS
#: ``fields.Integer`` (``test_the_alias_really_is_the_same_lax_field`` asserts
#: it), but this gate reads SOURCE via the AST, so it sees the token that was
#: written -- and an adversarial review found the alias invisible to a matcher
#: that only knew one of the two names.
_LAX_INTEGER_SPELLINGS = frozenset({"Integer", "Int"})


#: Every FACTORY in the validation package that returns a lax integer field.
#:
#: **This set exists because plan step X-ad-a nearly blinded the gate.**  That
#: step gave ``pay_periods.py`` two shared field builders --
#: ``cadence_days_field`` and ``num_periods_field`` -- so the cadence and batch
#: bounds are stated once instead of six times, and registration became a fifth
#: door without adding a seventh copy.  But this gate reads SOURCE: a field
#: written ``cadence_days = cadence_days_field(...)`` carries the token
#: ``cadence_days_field``, not ``Integer``, so the scan stopped seeing three
#: real declarations.  Nothing failed loudly -- the sweep simply had three
#: fewer subjects, which is the quiet failure a completeness gate exists to
#: prevent in the code it grades and must therefore not have itself.
#:
#: A factory that returns a lax ``Integer`` is exactly as dangerous as an
#: inline one, so the scan grades the two identically and
#: ``test_every_lax_factory_really_returns_a_lax_field`` resolves each name and
#: proves what it builds.  Add a name here when you add a builder; that test
#: then holds it to being real.
_LAX_INTEGER_FACTORIES = frozenset({
    "cadence_days_field",
    # A day of the month a monthly or semi-monthly rhythm pays on (plan step
    # pay_calendar:C17-d-3), 1..31 -- a calendar day, never a row.
    "day_of_month_field",
    "num_periods_field",
})


#: Field builders in the package that return a STRICT row-id field -- the
#: fourth category, added at plan step ``pay_calendar:C14-b`` because that step
#: built the first one.
#:
#: **It is a category the gate did not have, and inventing it was the honest
#: repair rather than filing the new builder under an existing set.**
#: ``shift_field`` builds a ``BusinessDayShiftField``, which derives from
#: ``_RefEnumField`` and so from :class:`RowId`: registering it as a LAX
#: factory would state the opposite of what it does, and registering it as a
#: NON-INTEGER one would be false twice over -- a ``RowId`` IS an integer
#: field, and :meth:`TestNoIdFieldWasMissed
#: ::test_every_non_integer_factory_really_builds_a_non_integer` would refuse
#: the claim.  Either would have been the "cheapest way past the gate" every
#: other registry's docstring here names.
#:
#: The class itself is deliberately NOT in :data:`_STRICT_ROW_ID_SPELLINGS`:
#: no schema body declares ``BusinessDayShiftField(...)`` directly -- all four
#: doors go through this factory, because ruling **R-PC56** pairs the question
#: with the cadence beside it and that is a factory too.  Listing the class
#: would pre-authorise a token nothing writes, which is what that set's own
#: docstring refuses for ``_RefEnumField``.
#:
#: Held to being real by
#: :meth:`TestNoIdFieldWasMissed
#: ::test_every_strict_factory_really_builds_a_row_id`.
_STRICT_ROW_ID_FACTORIES = frozenset({"shift_field"})


#: What the AST scan treats as "declared lax": the two marshmallow spellings
#: plus every registered factory.
_LAX_DECLARATIONS = _LAX_INTEGER_SPELLINGS | _LAX_INTEGER_FACTORIES


#: Field builders in the package that return something that is NOT an integer
#: field, so the row-id question does not arise for them.  Registered anyway,
#: because ``test_no_schema_field_is_built_by_an_unclassified_call`` treats an
#: unclassified builder as a hole -- and "it happens to return a String" is a
#: fact about the helper that should be asserted rather than assumed.
_NON_INTEGER_FIELD_FACTORIES = frozenset({
    "_auth_email_field",
    # A DECIMAL -- the cash back a card held when its books opened (step#1038,
    # ruling#5567).  Shared by the create form and the books-opening
    # restatement, so one spelling holds both; it holds money, never an id.
    "_cash_back_field",
    # The cadence KIND control (plan step pay_calendar:C17-d-3, ruling
    # R-PC84): a String subclass mapping a plain wire token to the cadence
    # class it names (R-PC80).  Not an id -- the kind has no ref table, by
    # that ruling -- so it holds a token, never a row.
    "cadence_kind_field",
    # An optional DATE -- how far back an owner's paychecks reach (plan step
    # balance:X-bh-2).  Shared by the two doors that ask, so the schema tier
    # and ``ck_pay_schedule_history_opens_range`` bound one window; it holds a
    # day, never an id.
    "history_opens_on_field",
    # A DATE -- the day an owner was last paid, bounded to the application's
    # own calendar (plan step pay_calendar:C14-e-3).  Shared by the four doors
    # that state a payday, so one range holds them all; it holds a day, never
    # an id.
    "payday_field",
})


#: Every marshmallow field spelling the package declares that is not an
#: integer.
#:
#: **Exactly what the package declares, and nothing pre-authorised.**  A first
#: cut listed sixteen marshmallow types "so the set is future-proof", twelve of
#: which named nothing here -- and an adversarial review showed that generosity
#: was a hole, not foresight: ``account_id = fields.Raw()`` would have passed
#: the completeness arm (``Raw`` is "known") AND the lax-declaration arm
#: (``Raw`` is not an Integer spelling), while ``fields.Raw`` accepts ``"007"``,
#: ``-5`` and ``0`` verbatim -- strictly worse than the ``fields.Integer`` this
#: whole gate exists to remove.  Pre-authorising a type nobody has declared is
#: the same defect as pre-authorising a NAME, which is what
#: ``test_the_allowlist_has_no_stale_entries`` refuses on
#: :data:`_NON_ROW_ID_INTEGERS`.  So this set is held to being real by
#: ``test_the_non_integer_spellings_are_all_declared``: adding a genuinely new
#: field type means declaring it and listing it in the same commit.
#: **``PurchaseDestination`` is here and it DOES carry a row id**, which is why
#: :meth:`TestNoIdFieldWasMissed
#: ::test_the_destination_field_is_strict_about_the_id_it_carries` stands
#: beside this entry.  The statement review screen's destination select submits
#: one of three things -- leave this line alone, an envelope's id, or "a new
#: envelope" -- so the field cannot be a ``RowId`` subclass without lying about
#: what it returns.  Listing it as a non-integer spelling would otherwise be
#: exactly the standing permission the comment above refuses, so the strictness
#: this gate exists to enforce is asserted DIRECTLY on it instead.
#: **``Nested`` is not a hole**, and the reason is the scan's own shape: a
#: nested field delegates to a SCHEMA, and that schema's declarations are read
#: by this same sweep on their own account.  ``StatementBatchSchema`` carries
#: two lists of them (plan step ``bank_import:X-f6a-3c-2``), and the ids inside
#: each item are graded where they are declared -- so nothing is waved through
#: by listing the container.
#: **``RuleAnswerField`` is here on exactly ``PurchaseDestination``'s terms**
#: (plan step ``bank_import:X-f6a-3d``): the merchant rule control submits
#: one of FIVE things -- I have not said, a recurring definition's id, a new
#: envelope, ask me every time, never a purchase (plan step
#: ``bank_import:X-gd-2`` added the fourth answer) -- so it cannot derive from
#: ``RowId`` either, and
#: :meth:`TestNoIdFieldWasMissed
#: ::test_the_rule_answer_field_is_strict_about_the_id_it_carries` asserts
#: the strictness directly rather than granting it by listing.
#: **``ReviewedRowField`` is here on the same terms** (plan step
#: ``bank_import:X-f6d-3``): it carries a row id AND a version counter AND a
#: figure in one token, so it returns a value object rather than an integer and
#: cannot derive from ``RowId`` either.  :meth:`TestNoIdFieldWasMissed
#: ::test_the_reviewed_row_field_is_strict_about_the_ids_it_carries` asserts
#: the strictness on BOTH of its counters directly.
#: **``ReviewedDifferenceField`` is here on the same terms again** (plan step
#: ``bank_import:X-gp``): the consent value carries a figure and, where the
#: owner named a member, that member's WHOLE row token -- so it carries the
#: same two counters ``ReviewedRowField`` does and returns a value object.
#: *It was ``ReviewedFigureField`` until that step and sat in
#: :data:`_NON_INTEGER_FIELD_FACTORIES` as holding a signed decimal and never
#: an id*; it holds ids now, so it moved here and
#: :meth:`TestNoIdFieldWasMissed
#: ::test_the_reviewed_difference_field_is_strict_about_the_ids_it_carries`
#: asserts the strictness on both counters inside the member directly.
#: **``ReviewedLineField`` is here on ``ReviewedRowField``'s terms** (plan
#: step ``bank_import:X-f6b-2``, ruling **bank_import:R-BI14**): one token
#: carries a bank line's id AND the day the screen showed the bank saying it
#: was made, and it returns a value object, so it cannot derive from ``RowId``
#: either.  :meth:`TestNoIdFieldWasMissed
#: ::test_the_reviewed_line_field_is_strict_about_the_id_it_carries` asserts
#: the strictness on the id and on the day directly.
#: **``Dict`` is here on ``Nested``'s terms, and its KEYS on
#: ``PurchaseDestination``'s** (plan step ``salary:S3-f-2b``): the readiness
#: query's ``raise_probes`` is ``fields.Dict(keys=RowId(), values=
#: fields.Nested(RaiseProbeSchema))`` -- the values are a schema this sweep
#: reads on its own account, and the keys are raise ids the sweep cannot see
#: inside the container call, so their strictness is asserted DIRECTLY by
#: ``test_validation/test_salary_schemas.py::TestReadinessQueryGathersTheRaiseProbes
#: ::test_a_raise_id_is_read_as_every_row_id_is`` (``007``, ``""``, ``-5`` and
#: ``1.9`` refused) rather than granted by this listing.
#: **``ShownIds`` is here on ``PurchaseDestination``'s terms** (plan step
#: ``credit_card:CC-5-4a-5``, ruling **R-CC131**): it carries the purchase
#: ids a delete dialog counted, comma-joined in one value, and returns a
#: ``frozenset`` -- so it cannot derive from ``RowId`` without lying about its
#: return type, and :meth:`TestNoIdFieldWasMissed
#: ::test_the_shown_ids_field_is_strict_about_the_ids_it_carries` asserts
#: the strictness on every id inside it directly.
#: **``RepeatsOnField`` holds a TOKEN, never an id** (plan step
#: recurrence:R8-c): the "repeating on" control posts the empty string, a
#: clamped month-end day's digits or a weekday reading's stored value, and the
#: field accepts exactly the strings an option posts
#: (``month_reading_from_token``) -- ``"031"`` and ``" 31"`` included among
#: the refused, which no integer parse would refuse.
#: **``LoanMonthField`` holds a TOKEN on ``RepeatsOnField``'s terms** (task#5274
#: of step#5047, ruling#5265): the Transfer pane's loan-month radio posts a
#: due day in ISO form or ``principal``, and the field accepts exactly what
#: ``LoanMonthAnswer.from_token`` reads, which is what the pane writes.
#: **``BalanceAnswerField`` is here on ``PurchaseDestination``'s terms**
#: (**ruling#5127**): one token carries a typed balance's id and whether a payment is
#: already in it, and it returns a value object, so it cannot derive from ``RowId``;
#: :meth:`TestNoIdFieldWasMissed
#: ::test_the_balance_answer_field_is_strict_about_the_id_it_carries` asserts the
#: strictness on the id directly.
#: **``UUID`` holds a form's one-time KEY, never an id** (step#1038, task#6169):
#: no row of this app is keyed by one, and the field refuses what is not a UUID.
#: **``Enum`` holds a WORD** (step#5160): the full-edit popups' ``act``, which
#: button was pressed, read by the member's own string value, never an id.
_NON_INTEGER_FIELD_SPELLINGS = frozenset({
    "BalanceAnswerField", "Boolean", "Date", "Decimal", "Dict", "Enum", "LoanMonthField",
    "Nested", "RuleAnswerField", "PurchaseDestination", "RepeatsOnField",
    "ReviewedDifferenceField", "ReviewedLineField", "ReviewedRowField",
    "ShownIds", "String", "UUID",
})


#: Every field-class spelling in the validation package that is STRICT about
#: what names a row -- ``RowId`` and anything derived from it.
#:
#: The scan reads an AST, so it sees a TOKEN, not a class: a field declared as
#: a ``RowId`` SUBCLASS is exactly as strict as ``RowId`` and was invisible to
#: a gate that matched the one name.  ``RecurrencePatternField`` (plan step
#: R2e-2) was the first such subclass; plan step R7b-2 replaced it with the TWO
#: below, because the form stopped posting a closed-set pattern id and started
#: authoring the two axes that pattern encoded.  Each layers "and the id must
#: name a value this application MODELS" on ``RowId``'s parsing rules, through
#: the shared ``_RefEnumField`` base.  ``LeftoverAnswerField`` (step#6530)
#: layers the same on ``RowId`` itself, since it hands back the id, and
#: ``PaycheckAnswerField`` narrows it to the answers one paycheck may give.
#: ``OneTimeAnswerField`` (step#6129) takes the shared base.
#:
#: **The base itself is deliberately absent.**  No schema declares a field as
#: ``_RefEnumField`` -- it has no ``_member_for`` -- so listing it would
#: pre-authorise a name nothing writes, which is the same defect
#: :data:`_NON_INTEGER_FIELD_SPELLINGS` refuses one comment up.
#:
#: This set is an allowlist, so ``TestNoIdFieldWasMissed
#: ::test_every_strict_spelling_really_derives_from_row_id`` resolves each name
#: and asserts it IS a ``RowId`` subclass -- otherwise widening this set would
#: be a way to smuggle a lax field past the gate.
_STRICT_ROW_ID_SPELLINGS = frozenset({
    "RowId", "RecurrenceUnitField", "PeriodPlacementField",
    "LeftoverAnswerField", "PaycheckAnswerField", "OneTimeAnswerField",
})


#: Every ``fields.Integer`` in the validation package that is NOT a row id,
#: as an explicit allowlist.  **The gate reading it is an allowlist rather than
#: a name pattern, and an adversarial review is why.**  Its first version asked
#: whether the attribute name ended in ``_id``, which cannot see a row id
#: named anything else -- and ``recurrence_pattern`` (then the primary key of a
#: ``ref.recurrence_patterns`` row, in two schemas) was exactly that, lax and
#: invisible to the gate written to catch it.  Inverting the question makes
#: the failure mode safe: a new NON-id integer must be named here
#: deliberately, and anything else declared as a plain ``Integer`` fails.
#:
#: Every entry is a count, a year, a month, a day-of-month, an interval, an
#: index, a threshold or an ordering -- none names a row, and several
#: legitimately accept zero, which is why they must NOT become ``RowId``.
_NON_ROW_ID_INTEGERS = frozenset({
    "anchor_staleness_days",
    "arm_adjustment_interval_months",
    "arm_first_adjustment_months",
    "cadence_days",
    "consecutive_high_years",
    # ``day_of_month``, ``first_day_of_month`` and ``second_day_of_month``
    # are the day-of-month cadence arms' inputs (plan step
    # pay_calendar:C17-d-3, ruling R-PC84): the day a monthly rhythm pays
    # on, and the two a semi-monthly one does.  1..31 here, refused again by
    # ``pay_schedule_service.reject_out_of_range_cadence`` and by the era
    # table's CHECKs.  Distinct names because all three arms are rendered
    # and submitted at once, and a duplicate form key loads its FIRST value.
    "day_of_month",
    "contribution_limit_year",
    # ``day_of_month`` and ``month_of_year`` LEFT this set at plan step R7c-b
    # with the schema fields themselves: a rule's first occurrence is AUTHORED
    # (ruling R-R16), so its date carries the cycle's day and its residue
    # class, and the form collects ``starts_on`` instead of restating either.
    # ``nominal_day`` below is what survives of the pair -- the 0-or-1 day a
    # short month clamped.  ``deductions_per_year`` left at plan step
    # salary:R15-b with its column: a deduction's cadence is a recurrence rule.
    # ``effective_month`` and ``effective_year`` LEFT this set at plan step
    # salary step#3048 with the raise schema's fields: a raise states the date
    # it starts (ruling#3090), a ``fields.Date``.
    # ``early_late_days`` is a COUNT of days, what early or late money may be off by and not
    # count against a paycheck being close (step#7101).
    "early_late_days",
    "first_day_of_month",
    "grid_default_periods",
    "inflation_effective_month",
    "interval_n",
    # ``max_per_month`` is a COUNT -- the most of a rule's own occurrences a
    # calendar month admits (plan step salary:R15-a) -- bounded by its column's
    # own domain, exactly as ``interval_n`` is.
    "max_per_month",
    # ``keep_through_index`` LEFT this set at plan step C3-a rather than being
    # relaxed out of it: the truncate form now posts ``keep_through_period_id``,
    # a ``RowId``, because the value selects which pay periods a CASCADE
    # destroys and identity is ``id`` (finding P13).  It was the one entry here
    # that named a row while being spelled as a position.
    "large_transaction_threshold",
    "low_balance_threshold",
    # ``max_occurrences`` is a COUNT of occurrences, not a row: plan step
    # R7b-3's "Ends" control posts it beside a mode naming which shape of
    # closing bound the user chose.  ``>= 1`` here, refused again by
    # ``EndsAfterOccurrences.__post_init__``, and again by
    # ``ck_recurrence_rules_positive_max_occurrences``.
    "max_occurrences",
    "max_term_months",
    "months",
    # ``next_due_place`` is a POSITION in a definition's own schedule, 1 for its
    # first occurrence (step#5216): the edit form posts the place its "Next due"
    # box opened on.  It selects no row: the save reads it for one thing, whether
    # the date posted is the one the box was rendered with.
    "next_due_place",
    # ``next_due_taken_by`` is a POSITION in that same schedule (step#5216): the one
    # the owner picked to be due on the date typed.  The save looks it up among the
    # definition's own places and refuses any it did not offer.
    "next_due_taken_by",
    "new_term_months",
    # ``nominal_day`` LEFT this set at plan step recurrence:R8-c with the
    # schema field itself: the "repeating on" control posts one token
    # (``repeats_on``, a ``RepeatsOnField``) for a clamped day or a weekday
    # reading, so no integer field states the day any more.
    "num_periods",
    # ``offset_periods`` LEFT this set at plan step R7b-2 with the schema field
    # itself (defect D8): no form ever rendered an input for it, so every
    # submission carried the schema default and the update path wrote it over
    # the rule's real phase.  A stale entry here would pre-authorise a future
    # field of the same name to be lax, which is what this set's own
    # stale-entry arm refuses.
    "other_dependents",
    "payment_day",
    "qualifying_children",
    "rolling_target_periods",
    "second_day_of_month",
    # ``state_withholding_allowances`` is a COUNT, NC-4 line 1's allowances (step#2682),
    # as ``qualifying_children`` is the W-4's: 0..99 here, legitimately 0, and
    # refused again by ``ck_salary_profiles_nonneg_state_withholding_allowances``.
    "state_withholding_allowances",
    "term_months",
    # ``terminal_year`` is a CALENDAR YEAR, not a row: the last year a
    # recurring raise is believed to happen (plan step salary:S3-c, ruling
    # R-SAL11).  2000-2100 here, mirroring
    # ``ck_salary_raises_valid_terminal_year`` and its sibling on the
    # effective year, and refused again by that pair plus
    # ``ck_salary_raises_terminal_year_not_before_effective``.
    "terminal_year",
    # ``year`` is the SAME calendar year under the ``/retirement`` rail's
    # shorter name (plan step salary:S3-f-2b): ``RaiseProbeSchema``'s half of
    # a recurring raise's end-year probe, graded by the same 2000-2100 window
    # and then by ``salary_raises.end_year_of`` against the row.  The raise it
    # belongs to is named by the ``RowId`` KEY of the ``Dict`` it nests in.
    "year",
})
