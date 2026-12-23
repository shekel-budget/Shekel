"""The two bank-comparison screens, read beside a balance that is OWED.

task#5053.  A card's balance is what it holds, negative while money is
owed (ruling **R-CC57**), so the figures on the Books vs bank page keep that
sign; the Outstanding difference card states its figures as what the card owes
since step#1035 (ruling#5542), its difference keeping its sign in owed terms.
The sentences around them were written for a checking account: "more than you
say the account holds" and "your bank's total ran ahead" each read BACKWARDS
over a debt, because the higher balance is the one owing less.

Each case asserts the sentence for its own direction and that the other
account's words are absent, so a branch the wrong way round fails here.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.ref import AccountType
from app.services import account_service
from tests._test_helpers import (
    append_balance_assertion,
    create_settled_cash_transaction,
    settle_instant_on,
)
from tests.test_services.test_statement_import._placement_builder import _seed_import

#: The one day each case moves money on, inside ``seed_periods``' fourth period.
_ON = date(2026, 3, 3)


def _account(seed_user, db, type_name, balance):
    """Create an account of *type_name* whose books open Mar 1 at *balance*."""
    account_type = (
        db.session.query(AccountType).filter_by(name=type_name).one()
    )
    return account_service.create_account(account_service.AccountSpec(
        user_id=seed_user["user"].id,
        account_type_id=account_type.id,
        name=f"{type_name} compared",
        anchor_balance=Decimal(balance),
        observed_on=date(2026, 3, 1),
    ))


def _said(auth_client, path):
    """Return the page's words with every run of whitespace made one space."""
    response = auth_client.get(path)
    assert response.status_code == 200
    return " ".join(response.get_data(as_text=True).split())


class TestTheOutstandingDifferenceSaysWhichWayItRuns:
    """The books open at -$200.00 and a $50.00 charge takes them to -$250.00."""

    @pytest.mark.parametrize(("declared", "outstanding", "sentence"), [
        # -300.00 - (-250.00) = -50.00 held: $50.00 more owed than recorded.
        ("-300.00", '<dd class="font-mono mb-0">$50.00</dd>',
         "You say you owe more than your records account for: a charge Shekel"
         " has not recorded, or a payment or refund it recorded that never"
         " arrived."),
        # -230.00 - (-250.00) = 20.00 held: $20.00 less owed than recorded.
        ("-230.00", '<dd class="font-mono mb-0">-$20.00</dd>',
         "You say you owe less than your records account for: a payment or"
         " refund Shekel has not recorded, or a charge it recorded that has"
         " not posted."),
    ])
    def test_a_CARD_reads_in_what_is_owed(
        self, auth_client, seed_user, seed_periods, db,
        declared, outstanding, sentence,
    ):
        """Both directions, each with its own two causes."""
        card = _account(seed_user, db, "Credit Card", "-200.00")
        create_settled_cash_transaction(
            seed_user, seed_periods[4], Decimal("50.00"),
            settled_on=_ON, name="Fuel", account=card,
        )
        append_balance_assertion(
            db.session, card, Decimal(declared), settle_instant_on(_ON),
        )
        db.session.commit()

        said = _said(auth_client, f"/accounts/{card.id}/outstanding-difference")

        assert sentence in said
        assert outstanding in said
        assert "the account holds" not in said

    def test_a_CHECKING_account_short_of_its_books_names_missing_SPEND(
        self, auth_client, seed_user, seed_periods, db,
    ):
        """Books $450.00, declared $400.00: ``400.00 - 450.00 = -50.00``.

        Money left that nothing recorded, or income that never came.  *The
        card named the two causes of the OPPOSITE sign until task#5053, spend
        recorded twice or income not recorded, each of which leaves the books
        LOWER than the declaration.*
        """
        account = _account(seed_user, db, "Checking", "500.00")
        create_settled_cash_transaction(
            seed_user, seed_periods[4], Decimal("50.00"),
            settled_on=_ON, name="Groceries", account=account,
        )
        append_balance_assertion(
            db.session, account, Decimal("400.00"), settle_instant_on(_ON),
        )
        db.session.commit()

        said = _said(
            auth_client, f"/accounts/{account.id}/outstanding-difference",
        )

        assert (
            "Your records account for more than you say the account holds:"
            " spend Shekel has not recorded, or income it recorded that never"
            " arrived." in said
        )
        assert "recorded twice" not in said
        assert "You say you owe" not in said


class TestBooksVsBankSaysWhichSideOwesMore:
    """A $30.00 charge only the bank holds, and a $50.00 one only the books do."""

    #: ``(caption, figure)`` for each direction of the difference, per account.
    _CARD = [
        ("$50.00", "more owed in your books than on your bank's lines"),
        ("$30.00", "more owed on your bank's lines than in your books"),
    ]
    _CHECKING = [
        ("$50.00", "your bank's total ran ahead of yours"),
        ("$30.00", "your total ran ahead of your bank's"),
    ]

    @pytest.mark.parametrize(("type_name", "opening", "captions", "others"), [
        ("Credit Card", "-200.00", _CARD, _CHECKING),
        ("Checking", "500.00", _CHECKING, _CARD),
    ])
    def test_each_total_is_captioned_for_its_own_account(
        self, auth_client, seed_user, seed_periods, db,
        type_name, opening, captions, others,
    ):
        """The figure and its caption together, since swapping them is the defect.

        Mar 3: the books moved ``-50.00`` and the bank nothing, so the residue
        is ``-50.00`` and the bank's balance ends ``50.00`` higher.  Mar 5: the
        bank moved ``-30.00`` and the books nothing, a residue of ``30.00``.
        """
        account = _account(seed_user, db, type_name, opening)
        _seed_import(
            db, account, stated=opening, effective_on=date(2026, 3, 2),
            proved=True,
            lines=[(date(2026, 3, 5), "-30.00")],
            period=(date(2026, 3, 2), date(2026, 3, 6)),
        )
        create_settled_cash_transaction(
            seed_user, seed_periods[4], Decimal("50.00"),
            settled_on=_ON, name="Fuel", account=account,
        )
        db.session.commit()

        said = _said(auth_client, f"/accounts/{account.id}/statements/agreement")

        for figure, caption in captions:
            assert (
                f'<div class="fs-4 font-mono">{figure}</div>'
                f' <div class="text-muted small"> {caption} </div>' in said
            )
        for _figure, caption in others:
            assert caption not in said
