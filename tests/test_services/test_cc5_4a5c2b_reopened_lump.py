"""An envelope paid as one lump, matched, then undone takes purchases, each counted once.

Ruling **R-CC141** (developer 2026-10-04): *"The user should be allowed to add
purchases from various sources to an envelope. The envelope is typically the
sum of the purchases."*  Groceries is planned at `$120.00`, closed as ONE
`$120.00` payment, matched to the bank's `-$120.00` line, and set back to
Projected.  The undo takes the payment away and withdraws its match
(step#6229), so Groceries is an envelope nobody has spent from: filing a
`$30.00` bank line into it, or matching a `$30.00` purchase it holds, counts
that `$30.00` once.

Until step#6229 the revert KEPT the payment, un-dated, with the match still
naming it, and finding **CC-385** was that state refusing the `$30.00`
through two different accounts.  Both are kept: the lump paid from the
envelope's own account, and the lump paid from ANOTHER one (Groceries planned
on Savings, its lump paid from Checking, since **ruling#3104**, developer
2026-11-09).
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.statement_match import StatementMatch
from app.services import balance_at, entry_service
from app.services.balance_at import BalanceContext
from app.services.money_moved import moved_on
from app.services.statement_match import AddPass, accept_match
from app.services.transaction_service import settle_transaction
from app.utils.dates import display_today
from tests._events import event
from tests._test_helpers import (
    an_entered_day,
    generate_row_of,
    make_expense_template,
    typed,
    undo_payment,
)
from tests.test_services.test_cc5_4a1_settlement_subject._helpers import (
    _accept,
    _first_day,
    _savings,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
    filed_by,
)


def _reopened_lump(seed_user, home, tender):
    """Groceries on *home*, closed as one `$120.00` lump from *tender*, matched there, undone.

    Returns:
        The Projected envelope, holding no payment and named by no match.
    """
    bank_day = _first_day(seed_user)
    envelope = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="120.00", name="Groceries",
            category_key="Groceries", is_envelope=True, account=home,
        ),
        seed_user["bootstrap_period"],
    )
    db.session.commit()
    settle_transaction(
        envelope, submitted=typed(Decimal("120.00")),
        settle_day=an_entered_day(bank_day), tender_account_id=tender.id,
    )
    db.session.commit()
    lump_line = a_bank_line(
        seed_user, an_import(seed_user, tender), amount="-120.00",
        posted_on=bank_day, description="KROGER LUMP",
    )
    db.session.commit()
    accepted = _accept(seed_user, tender, [lump_line], [envelope])
    (paid,) = envelope.covering_movements
    assert paid.account_id == tender.id, "precondition: the lump left *tender*"
    undo_payment(envelope)
    db.session.expire(envelope)
    assert not envelope.covering_movements, "the undo takes the lump away"
    assert db.session.get(StatementMatch, accepted.match_id) is None, (
        "the undo withdraws the match that named the lump"
    )
    return envelope


def _settled_cash(seed_user, account):
    """Return what *account*'s dated movements sum to: its actual cash, less its opening."""
    return sum(
        (
            share.amount for share in moved_on(
                account.id, seed_user["scenario"].id,
            )
        ),
        Decimal("0"),
    )


def _projected(seed_user, home):
    """Return *home*'s balance a week from today, every planned row landed.

    Read as of today, so the envelope -- filed in a past period, overdue --
    lands the day after (ruling R-G) and its unspent remainder is inside the
    figure.
    """
    today = display_today()
    ctx = BalanceContext(
        user_id=seed_user["user"].id, scenario=seed_user["scenario"],
        as_of=today,
    )
    return balance_at.balance_at(home, ctx, today + timedelta(days=7))


def _before(seed_user, home, tender):
    """Return what :func:`_assert_counted_once` compares against, read before the act."""
    return (
        _settled_cash(seed_user, home),
        _settled_cash(seed_user, tender),
        _projected(seed_user, home),
    )


def _assert_counted_once(seed_user, home, tender, before):
    """The `$30.00` counts once: as cash moved, and inside Groceries' `$120.00` plan.

    Ruling R-CC143's "Checking goes down $30.00" is the envelope's account's
    ACTUAL cash (its dated movements); the lump's account, where it is
    another, moves by nothing, the undo having taken the lump away.  And the
    balance once every planned row has landed does not move at all: the
    purchase is spent out of the envelope's `$120.00`, so the projection
    holds `$90.00` where it held `$120.00` -- neither the `$30.00` again
    beside the plan, nor the plan dropped.

    Args:
        seed_user: The seeded user bundle.
        home: The account Groceries is planned on.
        tender: The account the lump was paid from.
        before: :func:`_before`, read before the act.
    """
    assert _settled_cash(seed_user, home) - before[0] == Decimal("-30.00")
    if tender.id != home.id:
        assert _settled_cash(seed_user, tender) - before[1] == Decimal("0")
    assert _projected(seed_user, home) == before[2]


@pytest.fixture(name="accounts")
def _accounts(request, seed_user):
    """``(home, tender)``: where Groceries is planned, and where its lump was paid and matched.

    ``elsewhere`` is Savings and Checking; ``checking`` is Checking twice.
    """
    checking = seed_user["account"]
    if request.param == "elsewhere":
        savings = _savings(seed_user)
        db.session.commit()
        return savings, checking
    return checking, checking


@pytest.mark.parametrize("accounts", ["elsewhere", "checking"], indirect=True)
def test_a_bank_line_files_into_the_reopened_envelope(app, seed_user, accounts):
    """WALMART `-$30.00` files into Groceries on its own account's screen, once.

    The envelope is offered as a place the line can go, the filing lands as
    a `$30.00` purchase dated the bank's day, and the envelope's account's
    actual cash falls `$30.00` (the lump's account's by nothing).
    """
    home, tender = accounts
    with app.app_context():
        envelope = _reopened_lump(seed_user, home, tender)
        before = _before(seed_user, home, tender)
        walmart = a_bank_line(
            seed_user, an_import(seed_user, home), amount="-30.00",
            posted_on=_first_day(seed_user), description="WALMART",
        )
        db.session.commit()
        scope = a_scope(seed_user, home)
        assert envelope.id in {
            destination.transaction_id for destination in scope.destinations
        }
        filed_by(
            seed_user, walmart, envelope, by_rule=False,
            adds=AddPass.after_the_matches(scope, filed_at_import=False),
        )
        db.session.commit()
        db.session.expire(envelope)
        (purchase,) = envelope.purchases
        assert purchase.amount == Decimal("30.00")
        assert purchase.settled_on == walmart.posted_on
        _assert_counted_once(seed_user, home, tender, before)


@pytest.mark.parametrize("accounts", ["elsewhere", "checking"], indirect=True)
def test_a_purchase_under_the_reopened_envelope_matches(app, seed_user, accounts):
    """A `$30.00` Kroger purchase already under Groceries matches KROGER `-$30.00`.

    It matches at its own figure and takes the bank's day, and the envelope's
    account's actual cash falls `$30.00` (the lump's account's by nothing).
    """
    home, tender = accounts
    with app.app_context():
        envelope = _reopened_lump(seed_user, home, tender)
        # Read before the purchase exists, so the projection is graded across
        # adding it AND matching it: a `$30.00` counted beside the plan would
        # already be inside a reading taken after the add.
        before = _before(seed_user, home, tender)
        entry_service.create_entry(
            envelope.id, seed_user["user"].id,
            entry_service.EntryDetails(
                figure=typed(Decimal("30.00")), description="Kroger",
                purchased_on=_first_day(seed_user),
            ),
        )
        db.session.commit()
        (purchase,) = envelope.purchases
        kroger = a_bank_line(
            seed_user, an_import(seed_user, home), amount="-30.00",
            posted_on=_first_day(seed_user), description="KROGER",
        )
        db.session.commit()
        scope = a_scope(seed_user, home)
        accept_match(
            a_submission(scope, lines=[kroger], entries=[event(purchase.id)]), scope,
        )
        db.session.commit()
        db.session.expire(purchase)
        assert purchase.settled_on == kroger.posted_on
        _assert_counted_once(seed_user, home, tender, before)
