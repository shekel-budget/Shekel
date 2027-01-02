"""The door that adds a bank charge to a bill already Paid (step#8039).

**It MOVES MONEY**: the books gain a payment they did not have, on the statement's account, of the
amount and on the day the bank's line states.  The bank took one planned bill in two charges, the
first paid it, and this is the second.

**A payment of the bill and never a purchase.**  Which plan the money names is what says whether
it was planned (a Decision on step#8039), so a purchase made for it came out of Unplanned, and
every later balance read too high by it.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a frozen dataclass out,
no Flask import.  It MUTATES and does NOT commit: the route owns the unit of work.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from app.exceptions import ValidationError
from app.extensions import db
from app.services import transaction_service
from app.services.money_writer import Made
from app.utils.log_events import BUSINESS, EVT_STATEMENT_BILL_CHARGE_ADDED, log_event

from ._accept import MatchContent, record_match
from ._adding import AddPass
from ._bills import paid_bills
from ._create import line_to_add, observed_day
from ._creations import BillCharge, ChargedToBill
from ._sign import is_inflow
from ._valuation import payment_row

_logger = logging.getLogger(__name__)


def add_charge_to_bill(charge: BillCharge, adds: AddPass) -> ChargedToBill:
    """Record one bank line as another payment of a paid bill, and match the line to it.

    Every refusal is made before anything is written: of the line, as for a purchase
    (:func:`~._create.line_to_add`); of money that came in; of the bill, as it stands now
    (:meth:`~._bills.PaidBill.refusal`); and of a line the owner has not answered for
    (:meth:`~._adding.AddPass.reject_unreviewed`).

    Args:
        charge: What was submitted: the line, the bill, and what the page showed.
        adds: What every ADD in this pass reads.

    Returns:
        The :class:`~._creations.ChargedToBill`.

    Raises:
        ValidationError: On any of the refusals, or as the settle verb refuses.
    """
    scope = adds.scope
    line = line_to_add(charge.line_id, adds, "this charge")
    if is_inflow(line.amount):
        raise ValidationError(
            "That line is money coming back, so it is not another charge of a bill.  "
            "Nothing was changed."
        )
    paid = paid_bills((charge.transaction_id,), scope).get(charge.transaction_id)
    if paid is None:
        raise ValidationError(
            "That bill is no longer there to add a charge to.  Reload the page and pick "
            "again.  Nothing was changed."
        )
    refusal = paid.refusal(scope.account_id, line.posted_on)
    if refusal is not None:
        raise ValidationError(f"{refusal}  Nothing was changed.")
    adds.reject_unreviewed(charge, line)

    amount = Decimal(str(line.amount))
    transaction_service.pay_further(
        paid.bill, amount=-amount, settle_day=observed_day(line), account_id=scope.account_id,
    )
    db.session.flush()
    payment = payment_row(paid.bill, scope.calendar)
    accepted = record_match(
        scope,
        MatchContent(line=line, rows=[payment], created=(Made(side_id=payment.row_id),)),
        filed_at_import=adds.filed_at_import,
    )
    charged = ChargedToBill(
        transaction_id=paid.bill.id, bill_name=paid.bill.name,
        side_id=payment.row_id, match_id=accepted.match_id, amount=amount,
    )
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_BILL_CHARGE_ADDED, BUSINESS,
        "A bank charge was added to a bill already paid.",
        user_id=scope.owner_id,
        account_id=scope.account_id,
        line_id=line.id,
        transaction_id=charged.transaction_id,
        side_id=charged.side_id,
        match_id=charged.match_id,
        amount=str(charged.amount),
        posts_on=line.posted_on.isoformat(),
    )
    return charged
