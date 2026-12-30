"""An opening names the balance its owner typed: what the table refuses (step#7251).

An opening names one of its account's typed balances, or states a day and a figure of its own.
Refused are a row that names a balance and states anything itself, one that does neither, and one
naming another account's balance.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.account_opening import AccountOpening
from app.services.cash_ledger import account_opening_fact
from tests._test_helpers import (
    constraint_name_from,
    create_account_via_service,
)

_OPENED = date(2026, 1, 9)


def _account(seed_user, name, figure="500.00", kind="Savings"):
    """An account added as the app adds one, holding *figure* at the close of :data:`_OPENED`."""
    account = create_account_via_service(
        seed_user, db.session, kind, name, Decimal(figure), _OPENED,
    )
    db.session.commit()
    return account


@pytest.mark.usefixtures("seed_periods")
class TestWhatTheTableRefuses:
    """A row names a balance of its own account, or states both, and never half of either."""

    @pytest.mark.parametrize(("names_one", "day", "figure"), [
        pytest.param(True, _OPENED, Decimal("500.00"), id="both"),
        pytest.param(True, _OPENED, None, id="a name and a day"),
        pytest.param(True, None, Decimal("500.00"), id="a name and a figure"),
        pytest.param(False, _OPENED, None, id="a day alone"),
        pytest.param(False, None, Decimal("500.00"), id="a figure alone"),
        pytest.param(False, None, None, id="neither"),
    ])
    def test_a_row_names_one_or_states_both(self, seed_user, names_one, day, figure):
        """Six ways to do both or half: each refused by the one check."""
        account = _account(seed_user, "Halves")
        standing = account_opening_fact(account.id)
        db.session.add(AccountOpening(
            account_id=account.id, source_id=standing.source_id,
            balance_id=standing.balance_id if names_one else None,
            opened_on=day, opening_equity=figure,
        ))

        with pytest.raises(IntegrityError) as refused:
            db.session.flush()

        assert constraint_name_from(refused.value) == "ck_account_openings_named_or_stated"
        db.session.rollback()

    def test_another_accounts_balance_is_refused(self, seed_user):
        """Savings' opening may not be what Checking was typed to hold."""
        savings, checking = _account(seed_user, "Mine"), _account(seed_user, "Other")
        db.session.add(AccountOpening(
            account_id=savings.id,
            source_id=account_opening_fact(savings.id).source_id,
            balance_id=account_opening_fact(checking.id).balance_id,
        ))

        with pytest.raises(IntegrityError) as refused:
            db.session.flush()

        assert constraint_name_from(refused.value) == "fk_account_openings_balance"
        db.session.rollback()
