"""One function per "what id is this enum member", and nothing else.

Split out of the flat ``app/ref_cache.py`` at plan step
**bank_import:X-f6e-1** (see :mod:`._state` for why).  **The move is pure**:
every function below stands exactly as it stood, comments and pragmas
included.  :mod:`app.ref_cache` re-exports all of them, so no caller changed.  The
recurrence vocabulary's six moved to :mod:`._recurrence` when the merge of
``dev`` into plan step credit_card:CC-6 took this module past pylint's
1,000-line ceiling, a pure move.

**Every one of them returns an ID and never a ``name``**, which is the
project-wide invariant these exist to serve: reference tables drive logic by
their integer key, and their strings are for display.  The custom checker
``shekel-refname-compare`` is the gate; this module is the door it points at.

**The cache is read through :func:`._state.cache` rather than bound by value**,
which is the one thing the split had to be careful about and is argued where
that function is defined.  It is the single mechanical difference between these
bodies and the ones the flat module carried: ``_cache.X`` became ``cache().X``
and ``_require_init()`` became ``require_init()``, uniformly, thirty-one times.
"""

from app.enums import (
    AccountOpeningSourceEnum,
    AcctCategoryEnum,
    AcctTypeEnum,
    AmountSourceEnum,
    CalcMethodEnum,
    CardItemKindEnum,
    CardPaymentModeEnum,
    CompoundingFrequencyEnum,
    FilingStatusEnum,
    InterestAccrualConventionEnum,
    ItemlessMoneyEnum,
    LeftoverAnswerEnum,
    OneTimeAnswerEnum,
    PaycheckLineKindEnum,
    EmployerContributionTypeEnum,
    GoalModeEnum,
    IncomeUnitEnum,
    LoanAnchorSourceEnum,
    RaiseTypeEnum,
    RoleEnum,
    StatementSourceEnum,
    StatusEnum,
    TaxReturnKindEnum,
    TxnTypeEnum,
    WithholdingKindEnum,
)

from ._state import cache, require_init


def status_id(member):
    """Return the integer primary key for a StatusEnum member.

    Args:
        member: A ``StatusEnum`` member (e.g. ``StatusEnum.PROJECTED``).

    Returns:
        int -- the ``ref.statuses.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid StatusEnum member.
    """
    require_init()
    return cache().enum_ids[StatusEnum][member]


def settled_status_ids() -> frozenset[int]:
    """Return the status IDs that say a plan's money has moved: Paid and Received.

    **The one home of "is this plan settled" by id.**  The rows with ``is_settled=True`` in
    ``app/ref_seeds.py``, which ``TestSettledStatusIds`` holds this set to; a reader holding
    the status row itself reads ``status.is_settled``.  Here and not in
    :mod:`app.utils.balance_predicates`, which gives it out too, because a model asks it
    (``Transfer.settled_figure``) and that module reads the models.

    Exactly the two type-specific settle targets since plan step X-am (ruling
    **balance:R-HA**), so ``transaction_service.settled_status_member`` is total over it.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    return frozenset({status_id(StatusEnum.DONE), status_id(StatusEnum.RECEIVED)})


def txn_type_id(member):
    """Return the integer primary key for a TxnTypeEnum member.

    Args:
        member: A ``TxnTypeEnum`` member (e.g. ``TxnTypeEnum.INCOME``).

    Returns:
        int -- the ``ref.transaction_types.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid TxnTypeEnum member.
    """
    require_init()
    return cache().enum_ids[TxnTypeEnum][member]


def transaction_type_is_income(transaction_type_id):
    """Return True if *transaction_type_id* refers to the Income type row.

    Thin convenience over the cached map so cross-field validators and
    other call sites can ask "is this an income type?" without importing
    ``TxnTypeEnum`` themselves.  Used to say which answers for leftover
    money a type may have
    (:func:`app.utils.leftover.leftover_answer_refusal`), and the ONE body of the comparison
    ``Transaction.is_income`` and ``TransactionTemplate.is_income`` ask of a
    row and of a definition (task#4154).

    Args:
        transaction_type_id: Integer primary key of a
            ``ref.transaction_types`` row.

    Returns:
        bool -- True iff *transaction_type_id* equals the cached Income
        type ID; False for the Expense type or any unrecognised value.
        Callers that need to validate the FK itself must do so
        separately (this accessor never raises for unknown IDs).

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    return transaction_type_id == cache().enum_ids[TxnTypeEnum][TxnTypeEnum.INCOME]


def acct_type_id(member):
    """Return the integer primary key for an AcctTypeEnum member.

    Args:
        member: An ``AcctTypeEnum`` member (e.g. ``AcctTypeEnum.CHECKING``).

    Returns:
        int -- the ``ref.account_types.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid AcctTypeEnum member.
    """
    require_init()
    return cache().enum_ids[AcctTypeEnum][member]


def acct_category_id(member):
    """Return the integer primary key for an AcctCategoryEnum member.

    Args:
        member: An ``AcctCategoryEnum`` member (e.g. ``AcctCategoryEnum.ASSET``).

    Returns:
        int -- the ``ref.account_type_categories.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid AcctCategoryEnum member.
    """
    require_init()
    return cache().enum_ids[AcctCategoryEnum][member]


def acct_category_member(category_id):
    """Return the ``AcctCategoryEnum`` member a category PK names, or ``None``.

    The inverse of :func:`acct_category_id`, and the reverse lookup the
    canonical classifier
    (:func:`app.services.account_category.account_category`) resolves every
    account's category through -- so classifying an account is one dict read
    rather than a scan asking this cache once per enum member.  Added at plan
    step X-z6 (ruling R-CV), where that scan measured 2.3x-4.5x the cost of the
    single comparison it replaced.

    **It answers ``None`` rather than raising, and that is the difference from
    :func:`acct_category_id`.**  That accessor takes a member of a CLOSED set,
    this application's own enum, so one it cannot resolve is a programming
    error.  This one takes an id read from
    ``ref.account_type_categories``, where the load requires the four
    :class:`~app.enums.AcctCategoryEnum` rows to exist and does NOT forbid
    others; a fifth row is a state the schema permits, and the application's
    answer for it is "no category I model" (bucketed ``other``, not a
    liability), never a 500 on every page that classifies an account.

    Args:
        category_id: The integer primary key of a
            ``ref.account_type_categories`` row.

    Returns:
        The :class:`~app.enums.AcctCategoryEnum` member for *category_id*, or
        ``None`` when no member names it.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    return cache().enum_members[AcctCategoryEnum].get(category_id)


def acct_type_icon(type_id):
    """Return the Bootstrap icon class for an account type, or a default.

    Args:
        type_id: The integer primary key of a ``ref.account_types`` row.

    Returns:
        str -- the ``icon_class`` value, or ``'bi-bank'`` if unset.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    meta = cache().acct_type_meta.get(type_id, {})
    return meta.get("icon_class") or "bi-bank"


def acct_type_max_term(type_id):
    """Return the max term months for an account type, or None if no limit.

    Args:
        type_id: The integer primary key of a ``ref.account_types`` row.

    Returns:
        int or None -- the ``max_term_months`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    meta = cache().acct_type_meta.get(type_id, {})
    return meta.get("max_term_months")


def paycheck_line_kind_id(member):
    """Return the integer primary key for a PaycheckLineKindEnum member."""
    require_init()
    return cache().enum_ids[PaycheckLineKindEnum][member]


def paycheck_line_kind_member(kind_id):
    """Return the PaycheckLineKindEnum member a stored ``paycheck_line_kind_id`` names.

    :func:`paycheck_line_kind_id`'s inverse (plan step salary:R18-b): the
    salary page and the cockpit read a stored line's kind back to word it and
    to tell the deduction side from the earning side, and the schema refuses
    a target account on an earning kind -- IDs for logic, strings for display.

    Args:
        kind_id: The ``ref.paycheck_line_kinds`` primary key.

    Returns:
        The member, or ``None`` for an id the cache does not hold.
    """
    require_init()
    return cache().enum_members[PaycheckLineKindEnum].get(kind_id)


def withholding_kind_id(member):
    """Return the integer primary key for a WithholdingKindEnum member.

    WHICH TAX a transcribed pay stub's withholding figure is (plan step
    **salary:S11-a**, ruling **R-SAL42**), stamped on
    ``salary.pay_stub_withholdings.withholding_kind_id`` -- always via the
    integer ID, never the string ``name``.  What the members mean, and why they
    are a list rather than four columns, is
    :class:`app.enums.WithholdingKindEnum`'s to say.

    Args:
        member: A ``WithholdingKindEnum`` member
                (e.g. ``WithholdingKindEnum.FEDERAL_INCOME``).

    Returns:
        int -- the ``ref.withholding_kinds.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid WithholdingKindEnum member.
    """
    require_init()
    return cache().enum_ids[WithholdingKindEnum][member]


def calc_method_id(member):
    """Return the integer primary key for a CalcMethodEnum member."""
    require_init()
    return cache().enum_ids[CalcMethodEnum][member]


def filing_status_id(member):
    """Return the integer primary key for a FilingStatusEnum member."""
    require_init()
    return cache().enum_ids[FilingStatusEnum][member]


def filing_status_member(status_id_value):
    """Return the FilingStatusEnum member a stored ``filing_status_id`` names.

    The tax law (:mod:`app.tax_law`, ruling **salary:R-SAL74**) is keyed on
    :class:`~app.enums.FilingStatusEnum` members, and a salary profile stores
    ``salary.salary_profiles.filing_status_id``; this is the one step between
    them, so no reader builds a member out of the ref row's ``name``.

    It answers ``None`` rather than raising, for the reason
    :func:`acct_category_member` gives: the load requires the four member rows
    and does not forbid others, so an id this application does not model is a
    state the schema permits, and the caller decides what that means.

    Args:
        status_id_value: A ``ref.filing_statuses`` primary key.

    Returns:
        The member, or ``None`` for an id the cache does not hold.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    return cache().enum_members[FilingStatusEnum].get(status_id_value)


def raise_type_id(member):
    """Return the integer primary key for a RaiseTypeEnum member.

    The retirement salary projection (``pension_calculator
    .project_salaries_by_year``, deleted at plan step salary:X-av-3a) used
    this to branch its merit horizon on ``salary.salary_raises
    .raise_type_id`` without ever reading the string ``name`` (Gate A ruling
    3 / fork F4); plan step **salary:S3-c** deleted that branch with the
    setting behind it (ruling **R-SAL11**).  Its one production caller is
    :mod:`app.jinja_globals`' ``RAISE_TYPE_MERIT``, the type a new raise's
    form opens on (step#6377).

    Args:
        member: A ``RaiseTypeEnum`` member (e.g. ``RaiseTypeEnum.COLA``).

    Returns:
        int -- the ``ref.raise_types.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid RaiseTypeEnum member.
    """
    require_init()
    return cache().enum_ids[RaiseTypeEnum][member]


def raise_type_member(type_id):
    """Return the ``RaiseTypeEnum`` member a raise-type PK names, or ``None``.

    The inverse of :func:`raise_type_id`, added at plan step salary:S3-f-1 for
    :attr:`app.models.salary_raise.SalaryRaise.raise_type_name`: the display
    name of a raise's type resolved from the FACT the row carries
    (``raise_type_id``) rather than from the ``raise_type`` relationship,
    which is ``None`` on a row that has never been flushed -- SQLAlchemy does
    not lazy-load a relationship on a pending instance -- and an adversarial
    review of that step measured the X-bl invariance control
    (``tests/manual/verify_amount_resolver.py``) pricing exactly such a row.
    The enum's values match ``ref.raise_types.name`` by construction (see
    :class:`~app.enums.RaiseTypeEnum`), so ``member.value`` IS the name.

    **It answers ``None`` rather than raising**, for the reason
    :func:`acct_category_member` does: the load requires the three enum rows
    to exist and does not forbid others, so a hand-inserted fourth row is a
    state the schema permits, and the caller reads that row's own ``name``.

    Args:
        type_id: The integer primary key of a ``ref.raise_types`` row.

    Returns:
        The :class:`~app.enums.RaiseTypeEnum` member for *type_id*, or ``None``
        when no member names it.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    return cache().enum_members[RaiseTypeEnum].get(type_id)


def goal_mode_id(member):
    """Return the integer primary key for a GoalModeEnum member.

    Args:
        member: A ``GoalModeEnum`` member (e.g. ``GoalModeEnum.FIXED``).

    Returns:
        int -- the ``ref.goal_modes.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid GoalModeEnum member.
    """
    require_init()
    return cache().enum_ids[GoalModeEnum][member]


def income_unit_id(member):
    """Return the integer primary key for an IncomeUnitEnum member.

    Args:
        member: An ``IncomeUnitEnum`` member (e.g. ``IncomeUnitEnum.PAYCHECKS``).

    Returns:
        int -- the ``ref.income_units.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid IncomeUnitEnum member.
    """
    require_init()
    return cache().enum_ids[IncomeUnitEnum][member]


def role_id(member):
    """Return the integer primary key for a RoleEnum member.

    Args:
        member: A ``RoleEnum`` member (e.g. ``RoleEnum.OWNER``).

    Returns:
        int -- the ``ref.user_roles.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid RoleEnum member.
    """
    require_init()
    return cache().enum_ids[RoleEnum][member]


def loan_anchor_source_id(member):
    """Return the integer primary key for a LoanAnchorSourceEnum member.

    Used by the loan-anchor-event writer (Commit 12 backfill, Commit 16
    true-up flow) and the loan resolver (Commit 13) to compare against
    ``budget.loan_anchor_events.source_id`` without ever reading the
    string ``name``.  Matches the project-wide IDs-for-logic invariant.

    Args:
        member: A ``LoanAnchorSourceEnum`` member
                (e.g. ``LoanAnchorSourceEnum.ORIGINATION``).

    Returns:
        int -- the ``ref.loan_anchor_sources.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid LoanAnchorSourceEnum member.
    """
    require_init()
    return cache().enum_ids[LoanAnchorSourceEnum][member]


def account_opening_source_id(member):
    """Return the integer primary key for an AccountOpeningSourceEnum member.

    Used by the opening-equity writer (``account_service.create_account``) and
    by any reader telling a DECLARED opening from a MIGRATION-DERIVED one, to
    compare against ``budget.account_openings.source_id`` without ever reading
    the string ``name``.  Matches the project-wide IDs-for-logic invariant, and
    is the exact twin of :func:`loan_anchor_source_id` one account kind over.

    Args:
        member: An ``AccountOpeningSourceEnum`` member
                (e.g. ``AccountOpeningSourceEnum.USER_DECLARED``).

    Returns:
        int -- the ``ref.account_opening_sources.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid AccountOpeningSourceEnum member.
    """
    require_init()
    return cache().enum_ids[AccountOpeningSourceEnum][member]


def employer_contribution_type_id(member):
    """Return the integer primary key for an EmployerContributionTypeEnum member.

    Used by the growth engine and the investment-projection
    employer-params builder (#38) to branch on the employer
    contribution formula via ``budget.investment_params
    .employer_contribution_type_id`` without ever reading the string
    ``name``.  Matches the project-wide IDs-for-logic invariant.

    Args:
        member: An ``EmployerContributionTypeEnum`` member
                (e.g. ``EmployerContributionTypeEnum.MATCH``).

    Returns:
        int -- the ``ref.employer_contribution_types.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid EmployerContributionTypeEnum member.
    """
    require_init()
    return cache().enum_ids[EmployerContributionTypeEnum][member]


def compounding_frequency_id(member):
    """Return the integer primary key for a CompoundingFrequencyEnum member.

    Used by the interest projection engine (#38) to branch on the
    compounding formula via ``budget.interest_params
    .compounding_frequency_id`` without ever reading the string
    ``name``.  Matches the project-wide IDs-for-logic invariant.

    Args:
        member: A ``CompoundingFrequencyEnum`` member
                (e.g. ``CompoundingFrequencyEnum.DAILY``).

    Returns:
        int -- the ``ref.compounding_frequencies.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid CompoundingFrequencyEnum member.
    """
    require_init()
    return cache().enum_ids[CompoundingFrequencyEnum][member]


def interest_accrual_convention_id(member):
    """Return the integer primary key for an InterestAccrualConventionEnum member.

    The id a loan row stores (``loan_params.interest_accrual_convention_id``,
    plan step recurrence:R16-d); KeyError for a non-member, RuntimeError
    before the cache is initialized.
    """
    require_init()
    return cache().enum_ids[InterestAccrualConventionEnum][member]


def interest_accrual_convention_member(convention_id):
    """Return the InterestAccrualConventionEnum member a stored id names.

    :func:`interest_accrual_convention_id`'s inverse: a loan's terms read the
    row's id back as the member the one interest producer takes.  ``None``
    for an id the cache does not hold; RuntimeError before init.
    """
    require_init()
    return cache().enum_members[InterestAccrualConventionEnum].get(convention_id)


def amount_source_id(member):
    """Return the integer primary key for an AmountSourceEnum member.

    The amount model's discriminator (ruling **R-FI**, plan step X-au-c1): which
    RELATION states a row's amount, stamped on
    ``budget.transactions.amount_source_id`` and
    ``budget.transfers.amount_source_id`` by the writers that stop pricing a row
    and read by the resolver that prices it -- always via the integer ID, never
    the string ``name``.  Matches the project-wide IDs-for-logic invariant.

    **There is deliberately no accessor for the OWN state**, because it is not a
    member: a row that owns its amount carries ``amount_source_id IS NULL``, so
    the question "does this row own its figure" is a NULL test on the column and
    needs no cache read at all.  That is what lets the ownership CHECK be a
    constraint over two NULL-nesses rather than one carrying a frozen id
    literal.

    Args:
        member: An ``AmountSourceEnum`` member
                (e.g. ``AmountSourceEnum.TEMPLATE``).

    Returns:
        int -- the ``ref.amount_sources.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid AmountSourceEnum member.
    """
    require_init()
    return cache().enum_ids[AmountSourceEnum][member]


def statement_source_id(member):
    """Return the integer primary key for a StatementSourceEnum member.

    WHERE a recorded statement line came from (ruling **R-FP**, plan step
    ``bank_import:X-f6a``), stamped on ``budget.statement_imports.source_id``
    and ``budget.account_external_identities.source_id`` by the import door and
    read by the adapter registry -- always via the integer ID, never the string
    ``name``.  Matches the project-wide IDs-for-logic invariant.

    Args:
        member: A ``StatementSourceEnum`` member
                (e.g. ``StatementSourceEnum.SECU_CHECKING_CSV``).

    Returns:
        int -- the ``ref.statement_sources.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid StatementSourceEnum member.
    """
    require_init()
    return cache().enum_ids[StatementSourceEnum][member]


def card_payment_mode_id(member):
    """Return the integer primary key for a CardPaymentModeEnum member.

    WHICH AMOUNT a card works out for its payment (plan step
    **credit_card:CC-6**), stamped on ``budget.card_payment_settings.mode_id``
    -- always via the integer ID, never the string ``name``.  What the members
    mean, and why there are three, is :class:`app.enums.CardPaymentModeEnum`'s
    to say.

    Args:
        member: A ``CardPaymentModeEnum`` member
                (e.g. ``CardPaymentModeEnum.STATEMENT_BALANCE``).

    Returns:
        int -- the ``ref.card_payment_modes.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid CardPaymentModeEnum member.
    """
    require_init()
    return cache().enum_ids[CardPaymentModeEnum][member]


def card_payment_mode_member(mode_id):
    """Return the CardPaymentModeEnum member for a stored id, or None.

    :func:`card_payment_mode_id`'s inverse: the rule that works out a card's
    payment holds ``budget.card_payment_settings.mode_id`` and dispatches on
    the member, and the only other way to get one is
    ``CardPaymentModeEnum(<ref row>.name)``, constructing logic out of a
    column whose strings are for display, which ``shekel-refname-compare``
    cannot see because it is a constructor rather than a comparison.

    Args:
        mode_id: A ``ref.card_payment_modes`` primary key.

    Returns:
        The member, or ``None`` when no row carries that id.
    """
    require_init()
    return cache().enum_members[CardPaymentModeEnum].get(mode_id)


def card_item_kind_id(member):
    """Return the integer primary key for a CardItemKindEnum member.

    WHICH of a card's own items a definition is (step#1247), stamped on
    ``budget.card_items.kind_id`` -- always via the integer ID, never the
    string ``name``.

    Args:
        member: A ``CardItemKindEnum`` member
                (e.g. ``CardItemKindEnum.CASH_BACK``).

    Returns:
        int -- the ``ref.card_item_kinds.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid CardItemKindEnum member.
    """
    require_init()
    return cache().enum_ids[CardItemKindEnum][member]


def card_item_kind_member(kind_id):
    """Return the CardItemKindEnum member for a stored id, or None.

    :func:`card_item_kind_id`'s inverse, for the doors that hold a definition
    and ask which of its card's items it is, for the reason
    :func:`card_payment_mode_member` gives.

    Args:
        kind_id: A ``ref.card_item_kinds`` primary key.

    Returns:
        The member, or ``None`` when no row carries that id.
    """
    require_init()
    return cache().enum_members[CardItemKindEnum].get(kind_id)


def leftover_answer_id(member: LeftoverAnswerEnum) -> int:
    """Return the integer primary key for a LeftoverAnswerEnum member.

    What happens to money left in an expense (step#6530), stamped on
    ``budget.transaction_templates.leftover_answer_id``.  What each member
    means is :class:`app.enums.LeftoverAnswerEnum`'s to say.

    Args:
        member: A ``LeftoverAnswerEnum`` member.

    Returns:
        The ``ref.leftover_answers.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid LeftoverAnswerEnum member.
    """
    require_init()
    return cache().enum_ids[LeftoverAnswerEnum][member]


def leftover_answer_member(answer_id: int | None) -> LeftoverAnswerEnum | None:
    """Return the LeftoverAnswerEnum member for a stored or submitted id.

    Args:
        answer_id: A ``ref.leftover_answers`` primary key, or what a form
            posted as one.

    Returns:
        The member, or ``None`` when no row carries that id.
    """
    require_init()
    return cache().enum_members[LeftoverAnswerEnum].get(answer_id)


def leftover_answer_is_pooled(answer_id: int | None) -> bool:
    """Return whether money left under this answer is one figure, planned less spent.

    ``ref.leftover_answers.is_pooled``: True for back to checking and for
    carries over, so an expense with either takes purchases; False for unpaid
    until paid, which is a bill.

    Args:
        answer_id: The stored id.  ``None``, a definition still being built,
            answers False.

    Returns:
        bool -- the row's flag, and False for an id no row carries.

    Raises:
        RuntimeError: If the cache has not been initialized.
    """
    require_init()
    return answer_id in cache().pooled_leftover_answer_ids


def one_time_answer_id(member: OneTimeAnswerEnum) -> int:
    """Return the integer primary key for a OneTimeAnswerEnum member.

    Whether a one-time expense comes out of the paycheck's Unplanned money
    (step#6129), stamped on ``budget.transactions.one_time_answer_id``.

    Args:
        member: A ``OneTimeAnswerEnum`` member.

    Returns:
        The ``ref.one_time_answers.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid OneTimeAnswerEnum member.
    """
    require_init()
    return cache().enum_ids[OneTimeAnswerEnum][member]


def one_time_answer_member(answer_id: int | None) -> OneTimeAnswerEnum | None:
    """Return the OneTimeAnswerEnum member for a stored or submitted id.

    Args:
        answer_id: A ``ref.one_time_answers`` primary key, what a form posted as
            one, or ``None`` for a row that says nothing of Unplanned.

    Returns:
        The member, or ``None`` when no row carries that id.
    """
    require_init()
    return cache().enum_members[OneTimeAnswerEnum].get(answer_id)


def tax_return_kind_id(member: TaxReturnKindEnum) -> int:
    """Return the integer primary key for a TaxReturnKindEnum member.

    Which tax return an item of the plan is the refund of, or the tax owed on
    (step#7648), stamped on ``budget.transaction_templates.tax_return_kind_id``.

    Args:
        member: A ``TaxReturnKindEnum`` member.

    Returns:
        The ``ref.tax_return_kinds.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid TaxReturnKindEnum member.
    """
    require_init()
    return cache().enum_ids[TaxReturnKindEnum][member]


def tax_return_kind_member(kind_id: int) -> TaxReturnKindEnum:
    """Return the TaxReturnKindEnum member an item's stored id names.

    Args:
        kind_id: A stored ``tax_return_kind_id``, never ``None``: an item of no
            tax return is asked nothing here.

    Returns:
        The member.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: No row carries that id, which the foreign key refuses to store.
    """
    require_init()
    return cache().enum_members[TaxReturnKindEnum][kind_id]


def itemless_money_kind_id(member: ItemlessMoneyEnum) -> int:
    """Return the integer primary key for an ItemlessMoneyEnum member.

    Which money of a balance no item holds (step#7101), stamped on
    ``budget.kept_forecast_items.money_kind_id``.

    Args:
        member: An ``ItemlessMoneyEnum`` member.

    Returns:
        The ``ref.itemless_money_kinds.id`` value.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: If *member* is not a valid ItemlessMoneyEnum member.
    """
    require_init()
    return cache().enum_ids[ItemlessMoneyEnum][member]


def itemless_money_kind_member(kind_id: int) -> ItemlessMoneyEnum:
    """Return the ItemlessMoneyEnum member a stored id names.

    Args:
        kind_id: A stored ``money_kind_id``, never ``None``: an item is asked nothing here.

    Returns:
        The member.

    Raises:
        RuntimeError: If the cache has not been initialized.
        KeyError: No row carries that id, which the foreign key refuses to store.
    """
    require_init()
    return cache().enum_members[ItemlessMoneyEnum][kind_id]
