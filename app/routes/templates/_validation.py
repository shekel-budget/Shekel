"""
Shekel Budget App -- Template routes: what a submitted template form may SAY.

:func:`validate_template_form` -- the refusals both the create and the update
route apply before anything is written -- and the per-question predicates behind
it.

**It is a module of its own since plan step balance:X-au-d**, which added the
salary-type refusal and took ``crud.py`` past pylint's 1,000-line ceiling
(ruling **R-IR**: the session that breaks a module splits it).  The cut is a
SUBJECT rather than a size: everything here answers *may this form say this*,
and reads nothing about what a write then does.  ``crud.py`` keeps the routes
and the writes.

Boundary discipline: these are ROUTE-tier checks, so they read ``current_user``
and return flash text.  They issue queries and no writes.
"""

import logging

from flask import flash
from flask_login import current_user

from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.services import tax_return_items, template_amount_service
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.utils.leftover import leftover_answer_refusal

logger = logging.getLogger(__name__)


def _leftover_refusal(data, template) -> "str | None":
    """Return why what this form says of money left over cannot be saved, or ``None``.

    The schema has refused what a submission says for itself
    (:class:`~app.schemas.validation._leftover.LeftoverAnswerFieldsMixin`).
    What it cannot see is the stored definition an update leaves a field to,
    so the pair the save would END at is asked about here.  **An answer
    belongs to its type**: income turned into an expense keeps nothing, since
    income's one answer was never the owner's choice, and is asked for.

    Args:
        data: The deserialized form data.
        template: The template being updated, or ``None`` on a create.

    Returns:
        The flash text, or ``None``.
    """
    if template is None:
        return leftover_answer_refusal(
            data["transaction_type_id"], data["leftover_answer_id"],
        )
    type_id = data.get("transaction_type_id", template.transaction_type_id)
    kept = (
        template.leftover_answer_id
        if type_id == template.transaction_type_id else None
    )
    return leftover_answer_refusal(type_id, data.get("leftover_answer_id", kept))


def _account_refusal(data) -> "str | None":
    """Return why *data*'s account is not a legal target, or ``None``.

    The two account questions as one predicate: the account is the user's, and
    it is not an amortizing loan.  They are grouped because they are one
    subject -- *may this template point at this account* -- and because keeping
    them inline put :func:`validate_template_form` at seven returns against
    pylint's six (plan step balance:X-au-d, which added a fifth check).

    **A move is not refused for a merchant's answer that names the template**
    (step#5116, a recorded Decision; it was from plan step
    ``bank_import:X-gd-2``).  An answer on a checking, savings or card statement
    reaches an envelope on any active account and goes on working.  One on an
    HSA's or a CD's, which reach their own alone, stops, and the line says so
    (:func:`~app.services.statement_match._placement._template_placement`).

    Args:
        data: The deserialized form data, carrying ``account_id``.

    Returns:
        The flash text for the first failed question, or ``None``.
    """
    acct = db.session.get(Account, data["account_id"])
    if not acct or acct.user_id != current_user.id:
        return "Invalid account."
    if classify_account(acct) is AccountProjectionKind.AMORTIZING:
        # N-11 / ruling D4: a loan's balance is ledger-derived, not a
        # transaction sum.  A template targeting a loan would have the
        # recurrence engine generate raw transactions onto the loan
        # account (``recurrence_engine`` copies ``template.newest_account_id``),
        # posting a bare cash leg the fold cannot see -- the same shape
        # the create routes refuse (``_reject_transaction_on_loan``) and
        # the transfer service forbids for a transfer out of a loan (R6).
        return (
            "A loan's balance is not a transaction sum, so a template "
            "cannot target a loan account. Record loan payments as "
            "transfers."
        )
    return None


def validate_template_form(data, on_invalid, template=None):
    """Validate submitted template data against ownership and the definition's own rules.

    Shared by :func:`create_template` and :func:`update_template`, whose
    create-vs-update difference is only that the create schema makes
    ``account_id`` / ``category_id`` required (always present) while the
    update schema makes them optional -- so guarding each check with
    ``in data`` is correct for both paths.  Checks, in order:

      1. ``account_id`` (when present) names an Account the user owns.
      2. ``account_id`` (when present) is NOT an amortizing loan -- a
         template on a loan would have the recurrence engine generate raw
         transactions onto it (finding N-11 / ruling D4; the create routes
         refuse the same shape via
         :func:`app.routes.transactions.create._reject_transaction_on_loan`).
      3. ``category_id`` (when present) names a Category the user owns.
      4. What happens to money left over is an answer the type may have
         (:func:`_leftover_refusal`).

    Args:
        data: Deserialized form data (post ``schema.load``).
        on_invalid: Redirect destination for the first failed check.
        template: Existing TransactionTemplate for an update, or ``None``
            for a create, so the last check can fall back to the
            stored value on a partial update.

    Returns:
        A redirect ``Response`` for the first failed check, or ``None``
        when every check passes.
    """
    if "account_id" in data:
        refusal = _account_refusal(data)
        if refusal is not None:
            flash(refusal, "danger")
            return on_invalid.to_response()
    if "category_id" in data:
        cat = db.session.get(Category, data["category_id"])
        if not cat or cat.user_id != current_user.id:
            flash("Invalid category.", "danger")
            return on_invalid.to_response()
    refusal = _leftover_refusal(data, template)
    if refusal is not None:
        flash(refusal, "danger")
        return on_invalid.to_response()
    # **A SALARY-LINKED definition stays INCOME** (finding **N-253**, plan step
    # balance:X-au-d).  A salary profile states a NET PAY, so
    # ``salary_row_pricing.salary_net_on`` answers for an income row and nothing
    # else -- while ``cash_ledger._amount_source._rule_within_definition``
    # classifies by the DEFINITION and would still place the row under amount
    # rule 2.  The classifier and its producer would then disagree, and after
    # X-au-d that disagreement is a REFUSAL on a row that stores no figure:
    # ``regenerate_or_conflict_chooser`` never asks about a salary-linked
    # template (its edit writes the price series nothing, plan step X-bp),
    # so this save silently flips every projected paycheck in the
    # write window to Expense, and ``routes/grid/page`` prices every row it
    # loads with no status gate and no ``try`` -- a 500 on the primary screen
    # with no in-app repair.  Found by an adversarial review of this step.
    #
    # It is refused HERE rather than answered in the resolver because no rule
    # CAN price such a row: the profile states an income figure and the
    # template's own series is dormant while it is salary-linked
    # (``template_amount_service.owns_its_amount``).  The honest act is to
    # refuse the edit that creates it.
    #
    # **A tax return's keeps its type too** (step#7648): it says which half of the
    # return's figure the item is.
    refusal = _refusal_of_a_new_type(data, template)
    if refusal is not None:
        flash(refusal, "danger")
        return on_invalid.to_response()
    return None


def _refusal_of_a_new_type(data, template) -> str | None:
    """Return why this edit may not change the template's TYPE, or ``None``.

    Args:
        data: The deserialized form data.
        template: The template being updated, or ``None`` on a create -- no
            salary profile or tax return prices one before it exists, so a
            create is never refused here.

    Returns:
        The sentence when the submitted ``transaction_type_id`` differs from the
        stored one and an ACTIVE salary profile or a tax return prices
        *template*; ``None`` otherwise.
    """
    if template is None or "transaction_type_id" not in data:
        return None
    if data["transaction_type_id"] == template.transaction_type_id:
        return None
    if template_amount_service.is_salary_linked_template(template):
        return (
            "This is a paycheck template -- a salary profile computes what "
            "its rows are worth, and a salary profile states income. Archive "
            "the salary profile first if this is no longer a paycheck."
        )
    return tax_return_items.refuses_the_type(template)
