"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_calendar_service.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.models.transaction_template import TransactionTemplate

from tests._test_helpers import (
    state_template_price,
    leftover_answer_for,
)
from tests._test_helpers import make_cadence_rule
from app.services.pay_rhythm import FixedDays
from app.services.pay_calendar import PayCadence, calendar_for


#: The cadence ``seed_periods`` builds: 14 days between paydays, 26 a year.
#: An explicit input to the infrequent badge since plan step R7a-2b, where the
#: predicate was an enumerated set of pattern names that could not vary by
#: owner at all.
_BIWEEKLY = PayCadence(FixedDays(14))


#: A monthly-paid owner: 30 days between paydays, 12 a year.  The cadence that
#: makes "every 2 paychecks" a DIFFERENT answer from the biweekly one.
_MONTHLY_PAID = PayCadence(FixedDays(30))


# ── Helpers ──────────────────────────────────────────────────────────


def _make_template_with_cadence(
    db_session, seed_user, cadence, interval_n=1, *, name="Template",
):
    """Create a priced template with a recurrence rule of the given cadence.

    **The rule's first occurrence is the schedule's OPENING payday whatever
    the cadence**, so every definition built here -- annual, quarterly,
    every third paycheck -- names an occurrence in ``seed_periods[0]`` and
    :func:`generate_row_of` writes its row there (plan step balance:X-cf).
    The infrequency badge reads the CADENCE and nothing about the row's
    date, so which day the cadence anchors on is not a fact these cases
    grade; what they need is one paycheck every cadence fires in.

    Args:
        db_session: Active database session.
        seed_user: The seed_user fixture dict.
        cadence: A ``tests.oracles.recurrence_baseline`` cadence constant.
            A definition that does not repeat -- which since plan step
            R2e-3 means it names NO rule at all -- is built by a case that
            generates under a cadence and then CLEARS it, the way the edit
            door does (``_clear_recurrence_rule``), since a rule-less
            definition has rows only that way.
        interval_n: The authored interval, read only by the cadence that
            fixes none of its own.
        name: The definition's name, which its rows carry.

    Returns:
        The created TransactionTemplate.
    """
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        account_id=seed_user["account"].id,
        category_id=list(seed_user["categories"].values())[0].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(),
        name=name,
    )
    db_session.add(template)
    db_session.flush()
    state_template_price(template, Decimal("100.00"))
    # The definition first, then the cadence onto it (plan step R-F6).
    make_cadence_rule(
        template, cadence, interval_n=interval_n,
        starts_on=calendar_for(seed_user["user"].id).opening_bound(),
    )
    return template
