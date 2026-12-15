"""
Shekel Budget App -- A ONE-TIME transfer's one row, placed

A transfer that does not repeat is a definition with no recurrence rule plus
the ONE row it places (plan step ``balance:X-ci-1``, ruling **R-BAL20** applied
to the transfer twin): the definition holds the name and the price, the row
its paycheck, its status and its date.  No pass ever regenerates such a row,
so it is placed once, here, by every door that makes one: the transfer form
(``routes/transfers/_instances._materialize_one_time_transfer``) and the card
page's payment toward a statement (:mod:`app.services.card_statement_payment`,
task plan#4119).  One act, so a refusal ``transfer_service`` holds reaches
both and a rule this states cannot part between them.

What it states, and the ruling each clause is:

* **The row is priced by its definition** (plan step X-au-f, ruling **R-FI**):
  it states no figure, and reads its definition's series as of its due date.
* **The row records its due date as the occurrence it answers**
  (``occurs_on = due_date``, ruling **R-BAL94**), so a cadence added to the
  definition later that names that day adopts it.
* **Which day it is due is the caller's**: the transfer form's is
  :func:`app.services.one_off.due_date_for` (the chosen paycheck's start, or
  today on a card once that paycheck has started, ruling **plan#2965**); a
  payment toward a statement's is that statement's due date.

Boundary discipline (``CLAUDE.md``): no Flask import; the caller owns the
transaction.
"""

from datetime import date

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services.amount_ownership import derived_ownership


def place_one_time_transfer(
    template: TransferTemplate, period_id: int, scenario_id: int, due_on: date,
) -> Transfer:
    """Place the one row a rule-less transfer definition stands for.

    Args:
        template: The flushed definition, with no recurrence rule and its
            price stated (``template_amount_service.set_amount``).
        period_id: The paycheck the row lands in, resolved by the caller
            against the owner's calendar.
        scenario_id: The scenario the row is made in, the owner's baseline.
        due_on: The day it is due, which it also records as the occurrence it
            answers.

    Returns:
        The flushed :class:`~app.models.transfer.Transfer`.

    Raises:
        ValidationError: From ``transfer_service`` when the row cannot be
            made: the same account on both sides, a loan or a card as its
            source, or a payment into a loan due by the loan's origination.
            An archived account is not among them; ruling plan#4561 has every
            door refuse one, by step plan#4559.
        NotFoundError: From ``transfer_service`` when an account, the
            paycheck, the scenario, the category or the definition it names
            is not the owner's.
    """
    return transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=template.user_id,
            from_account_id=template.from_account_id,
            to_account_id=template.to_account_id,
            pay_period_id=period_id,
            scenario_id=scenario_id,
            amount_ownership=derived_ownership(AmountSourceEnum.TEMPLATE),
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            category_id=template.category_id,
            name=template.name,
            transfer_template_id=template.id,
            due_date=due_on,
            occurs_on=due_on,
        ),
    )
