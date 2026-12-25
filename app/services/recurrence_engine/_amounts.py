"""
Shekel Budget App -- Recurrence Engine: WHAT a generated row's definition says

:class:`DerivedRowFields` -- the single statement of which columns a generated
row takes from its template rather than from its owner -- and its producer.

**One statement of the derived columns is what lets a regeneration UPDATE a row
instead of destroying and rebuilding it** (plan step R10-a, ruling **R-R19**).
Before it, the create path listed these fields inline and no update path
existed, so "make this row match its template again" could only be spelled as
"throw it away and build another" -- which took the owner's purchases, notes
and flags with it (finding **N-292**).

**THIS MODULE PRICES NOTHING AT ALL, and that is plan step X-au-e.**  X-au-d
took the paycheck: this module carried ``_get_salary_profile`` and
``_get_transaction_amount``, the second running
``paycheck_calculator.calculate_paycheck`` over the owner's whole schedule and
storing the answer in ``estimated_amount``, which ruling **R-FI** calls a cache
of a derivation and finding **N-224** measured as an app holding two answers to
one question.  What that step LEFT was a fork -- a definition that states its
price handed its rows that figure to OWN -- and X-au-e deletes the fork rather
than one of its arms.  Every generated row is DERIVED now, priced by its
definition's own effective-dated series as of the row's OWN due date (amount
rule 3, ``template_amount_service.amount_as_of``).

**A generator that prices nothing cannot mis-price.**  That retires the class of
defect migration ``a3f8b1c40d92`` was written to repair -- the ``$502.45`` a
window-narrowed period list put into one stored salary row -- and it is what
dissolves two findings rather than fixing them:

* **N-247**, one date under two predicates: a template amount edit's sweep
  selects rows by their pay PERIOD's end while the series answers by a row's own
  DUE date, so an edit could rewrite a row whose due date preceded the date it
  stated.  A sweep that writes no figure decides nothing about money.
* **N-244**, the back-dated re-price: this module and the conflict chooser were
  its two writers of today's price onto a past row, and neither writes one now
  (``recurrence_engine._conflicts`` hands a row back to its definition instead
  of to a figure).
"""
from datetime import date
from typing import NamedTuple

from app.enums import AmountSourceEnum
from app.models.amount_ownership import AmountOwnership
from app.services.amount_ownership import derived_ownership
from app.services.card_row_dates import RowDates
from app.services.definition_accounts import accounts_of


class DerivedRowFields(NamedTuple):
    """What a template and a placed occurrence DERIVE on a generated transaction.

    **THE one statement of which columns a generated row takes from its
    DEFINITION rather than from its owner**, and the reason
    :func:`regenerate_for_template` no longer destroys the rows it maintains.

    Both write paths consume it: :func:`generate_for_template` splats it into a
    new ``Transaction``, and :func:`regenerate_for_template` assigns it onto an
    existing one.  So a column added here is written on a NEW row and kept
    current on an EXISTING one from the same edit -- which is the property that
    made delete-and-recreate look necessary in the first place.  Before plan
    step R10-a the create path listed these fields inline and no update path
    existed, so "make the row match the template again" could only be spelled
    as "throw the row away and build another".  That cost the owner every
    column a template does NOT derive: the purchases recorded against the row
    (``transaction_entries`` CASCADED from their parent until plan step
    ``credit_card:CC-5-4a-4``), its ``notes``, its
    ``is_envelope`` and ``companion_visible`` flags, its ``created_at``, and
    its own id -- finding **N-292**, measured at 3 purchase records worth
    ``$499.82`` on one live row, destroyed with no prompt by an edit as small
    as a rename.

    Every field here is derived and none is the owner's, which is what makes
    overwriting one on an existing row safe.  The three columns that decide
    whether the row is the RULE's at all -- ``is_override``, ``is_deleted`` and
    ``status_id`` -- are deliberately absent: they are the classification the
    caller applies BEFORE deciding to write, never something a write restates.

    **The amount is carried as OWNERSHIP rather than as a figure, and that
    settles what used to be a deliberate omission** (plan step **X-au-k**,
    closing finding **N-293**).  This class carried ``estimated_amount`` and
    NOT ``amount_source_id``, because the two were separately mapped columns
    that ``ck_transactions_amount_ownership`` pairs one-to-one: splatting a
    figure onto a row already DERIVED wrote one half of the pair and aborted
    the whole template edit at flush.  Carrying both fields would have fixed
    the abort and introduced a silent un-derive, so the field stayed out and
    the abort was accepted as the better failure.  Neither is expressible now:
    :class:`~app.models.amount_ownership.AmountOwnership` is ONE attribute, so
    this class states the row's whole ownership or none of it.

    **The splat can no longer hand a DERIVED row back to its owner, and that
    is structural rather than guarded** (plan step **X-au-e**, the condition
    finding **N-437** was closed under).  This field held one of two values
    while generation still priced: ``own`` over a scalar for a definition that
    stated its price, ``derived`` for one whose price was computed.  Only the
    second remains, so the value this class can carry is a CONSTANT and there
    is no arm left that writes a figure onto a row -- the question has no site
    to be asked at rather than an answer that happens to be right.

    Attributes:
        account_id: The account the row is EXPECTED to be paid from, from the
            template (ruling **R-CC16**).  Applicable to every row this pass
            may rewrite since plan step ``credit_card:CC-5-2`` (ruling
            **R-CC36**): a row holding purchases moves with its definition
            and its purchases STAY where their money moved, each on the
            account of its own (**R-BAL76**).  Through ``CC-5-1`` a row
            holding records was RETAINED on an account move instead, because
            ``fk_transaction_entries_parent_account`` dragged its purchases
            with it and invalidated any statement link they carried; that key
            is gone and every reader asks the movement's own account, so the
            arm has nothing left to protect (``_maintain._no_row_is_reattributed``).
        name: The template's name.  Also propagated to rows OUTSIDE this pass's
            reach by ``definition_edit.apply_fields``,
            which covers the historic and immutable rows a regeneration never
            touches.
        category_id: The template's category, or ``None``.
        transaction_type_id: Expense or income, from the template.
        amount_ownership: WHERE this row's amount comes from, as ruling
            **R-FI**'s one attribute rather than a figure.  Since plan step
            X-au-e it states ONE shape for every generated row -- ``derived``
            naming :attr:`~app.enums.AmountSourceEnum.TEMPLATE` -- so the row
            carries a declaration and no figure, and its definition's own
            effective-dated series prices it as of its due date.  It was a
            fork on ``template_amount_service.owns_its_amount`` until that
            step, and the arm that fork selected is what stored the copy the
            cutover deleted.
        due_date: Derived from the rule and the placed occurrence by
            :func:`~app.services.recurrence.compute_due_date`, which always answers one -- the
            occurrence itself for a calendar cadence (weeks, months, years)
            funded by the paycheck containing it, the funding paycheck's
            payday for a paycheck cadence or one funded from a later paycheck
            (plan step R5-a, rulings **R-R94** / **R-R95**; weeks since R8-b).
            ``None`` only for a one-time row nobody gave a day (step#6536).
            **On a card it is no earlier than *on_card_from***
            (**ruling#4836**, :class:`~app.services.card_row_dates.RowDating`).
        on_card_from: The day the row came onto its card, or ``None`` off one.  It
            is derived although it is also what a kept row already holds: the pass
            hands a row back the day it has, writes the edit's on one arriving, and
            clears one leaving, so an account move is one write and not two.
        first_due_on: The day the repeat that WROTE the row gave it, or ``None`` for a
            row no repeat wrote (**ruling#5109**).  Carried for a new row's sake:
            on an existing one the pass hands back what the row holds, so no edit
            changes it.
    """

    account_id: int
    name: str
    category_id: int | None
    transaction_type_id: int
    amount_ownership: AmountOwnership
    due_date: date | None
    on_card_from: date | None
    first_due_on: date | None

    def columns(self) -> dict[str, object]:
        """Return these fields by the names a row is WRITTEN under.

        What every write path splats.  The due date alone has a second name: a row
        shows ``due_date``, which nothing may assign, and states ``stated_due_date``
        (:class:`~app.models._due_date.DueDatedMixin`).

        Returns:
            ``{attribute: value}``, for a new row or one brought into line.
        """
        columns = self._asdict()
        columns["stated_due_date"] = columns.pop("due_date")
        return columns


def _derive_row_fields(
    template, dates: RowDates, place_in_line: int | None,
) -> DerivedRowFields:
    """Resolve what *template* derives on the row at *place_in_line*, dated *dates*.

    The ONE producer of :class:`DerivedRowFields`, for a definition with a rule and
    without one, so the create path, the maintain path and a one-off's placing cannot
    disagree about what a row's definition says -- see that class for why one statement
    of it is what lets a regeneration UPDATE a row instead of destroying and rebuilding
    it.

    **The dates are handed in** (task#4810).  It took the rule, the occurrence and
    the paycheck and dated the row itself, from the rule alone.  On a card the date also
    turns on the day the row came onto it, which is a fact about the ROW and not the
    occurrence, so the pass settles it
    (:class:`~app.services.card_row_dates.RowDating`) and this states the rest.

    **The account is the occurrence's** (step#5218): a bill moved to Savings from its third
    keeps its first two on Checking, whenever a pass writes them.

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`
            being generated from.
        dates: The row's :class:`~app.services.card_row_dates.RowDates`.
        place_in_line: Its place in the schedule's line, or ``None`` for a row no schedule
            places.

    Returns:
        The :class:`DerivedRowFields` this definition says about such a row.
    """
    return DerivedRowFields(
        account_id=accounts_of(template).at(place_in_line).account_id,
        name=template.name,
        category_id=template.category_id,
        transaction_type_id=template.transaction_type_id,
        amount_ownership=derived_ownership(AmountSourceEnum.TEMPLATE),
        due_date=dates.due_date,
        on_card_from=dates.on_card_from,
        first_due_on=dates.first_due_on,
    )


def unruled_row_fields(template, dates: RowDates) -> DerivedRowFields:
    """Resolve what a RULE-LESS *template*'s definition says about a NEW row holding *dates*.

    What ``one_off.place_row_of`` places (plan step ``balance:X-bi-7b``).  A definition
    with no recurrence places no occurrence, so it states no DUE DATE: the row's is the
    owner's to give, and empty where he gave none (step#6536).

    Args:
        template: The rule-less
            :class:`~app.models.transaction_template.TransactionTemplate`.
        dates: The day somebody gave the row and the day it came onto its card, each
            ``None`` where there is none.  No repeat gave it a first day.

    Returns:
        The :class:`DerivedRowFields` this definition says about such a row.
    """
    return _derive_row_fields(template, dates, None)


def _derive_unruled_fields(template, row) -> DerivedRowFields:
    """Resolve what a RULE-LESS *template*'s definition says about *row*.

    :func:`unruled_row_fields` for a row that already exists: the maintain twin's
    spelling, which leaves the row's own dates where they are.

    **The day the row STATES, never the one it shows**: written back, the shown day of a
    row nobody gave one would become a day somebody gave (step#6536).

    **A row it moves onto a card keeps its date, and no screen makes such a move**
    (task#4810): a bill's form refuses a one-off's definition, and the popover renders no
    account box.  Re-dating one here would also have to carry the occurrence it answers,
    which is ``one_off.state_dates``'s to write.

    Args:
        template: The rule-less
            :class:`~app.models.transaction_template.TransactionTemplate`.
        row: The :class:`~app.models.transaction.Transaction` it holds,
            which supplies the fields the definition does not state.

    Returns:
        The :class:`DerivedRowFields` this definition says about *row*.
    """
    return _derive_row_fields(template, RowDates.of(row), None)
