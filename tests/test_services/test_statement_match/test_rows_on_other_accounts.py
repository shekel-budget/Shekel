"""What the owner recorded on the accounts this statement is NOT for (step#5197).

:attr:`~app.services.statement_match.ReviewScope.other_accounts` answers one
question of a bank line, *is this money already in the books somewhere else?*,
and every case here is about WHICH rows that is: each kind of row, on each kind
of account, both ways round; what a claim takes out; what the statement's own
span does to a plan; and that nothing a line may MATCH ever holds one.

The seeded bootstrap paycheck runs 2024-01-05 to 2024-01-18 and
``a_later_period`` opens on 2024-01-19.  The figures are made up.
"""

from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import transaction_service
from app.services.statement_match import RowKind, accept_match, review_set
from app.services.transaction_service import settle_transaction
from tests._cards import add_card, add_savings
from tests._test_helpers import (
    capture_sql_statements,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_purchase,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
    an_unpriced_bill,
)

#: A day inside the bootstrap paycheck, and one inside the paycheck after it.
_INSIDE = date(2024, 1, 10)
_LATER = date(2024, 1, 24)


def _archived(seed_user):
    """A savings account of the owner's they have since archived."""
    account = add_savings(seed_user, "Old Savings")
    account.is_active = False
    db.session.flush()
    return account


#: Each kind of account a row or a statement can be on.
_ACCOUNTS = {
    "checking": lambda seed_user: seed_user["account"],
    "card": add_card,
    "savings": add_savings,
    "archived": _archived,
}


def _statement_covering(seed_user, account, *days):
    """Record one line of *account*'s on each of *days*, and return them."""
    statement = an_import(seed_user, account)
    return [
        a_bank_line(
            seed_user, statement, amount="-9.99", posted_on=day,
            description=f"SOMETHING ELSE {day}",
        )
        for day in days
    ]


def _reopened(seed_user, *, planned_on, paid_from, period=None, name="Hotel"):
    """A $120.00 bill planned on one account, paid from another, set back to Projected."""
    bill = a_transaction(
        seed_user, name=name, amount="120.00", account=planned_on,
        period=period,
    )
    settle_transaction(bill, tender_account_id=paid_from.id)
    db.session.commit()
    transaction_service.apply_requested_status(
        bill, ref_cache.status_id(StatusEnum.PROJECTED),
    )
    db.session.commit()
    return bill


def _held(scope):
    """Return the other accounts' rows as ``{(kind, id): (figure, account name)}``."""
    return {
        (one.row.kind, one.row.row_id): (one.row.cash_amount, one.account_name)
        for one in scope.other_accounts.rows
    }


def _payment_of(txn):
    """Return the one movement holding *txn*'s money."""
    (payment,) = txn.covering_movements
    return payment


class TestEachKindOfRowIsRead:
    """Purchases, payments, received money and plans, whichever account holds them."""

    @pytest.mark.parametrize(("statement_on", "written_on"), [
        ("card", "checking"),
        ("checking", "card"),
        ("checking", "savings"),
        ("savings", "checking"),
        ("card", "savings"),
        ("savings", "card"),
        ("checking", "archived"),
        ("card", "archived"),
    ])
    def test_every_kind_is_read_at_its_own_figure_and_account(
        self, app, db, seed_user, statement_on, written_on,
    ):
        """Two purchases, a paid bill, received money and a planned bill, all read.

        Signed as money into the account each is on: spending is negative,
        the refund a purchase of -$12.00 is +$12.00, and the received $300.00
        is +$300.00.
        """
        with app.app_context():
            own = _ACCOUNTS[statement_on](seed_user)
            other = _ACCOUNTS[written_on](seed_user)
            _statement_covering(seed_user, own, _INSIDE)
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True, account=other,
            )
            shop = a_purchase(seed_user, envelope, amount="50.00")
            refund = a_purchase(
                seed_user, envelope, amount="-12.00", description="Returned",
            )
            paid = a_transaction(
                seed_user, name="Water", amount="80.00", account=other,
                status=StatusEnum.DONE, settled_on=_INSIDE,
            )
            received = a_transaction(
                seed_user, name="Side Job", amount="300.00", account=other,
                income=True, status=StatusEnum.RECEIVED, settled_on=_INSIDE,
            )
            planned = a_transaction(
                seed_user, name="Power", amount="95.00", account=other,
            )
            db.session.commit()

            assert _held(a_scope(seed_user, own)) == {
                (RowKind.PURCHASE, shop.id): (Decimal("-50.00"), other.name),
                (RowKind.PURCHASE, refund.id): (Decimal("12.00"), other.name),
                (RowKind.SETTLEMENT, _payment_of(paid).id):
                    (Decimal("-80.00"), other.name),
                (RowKind.SETTLEMENT, _payment_of(received).id):
                    (Decimal("300.00"), other.name),
                (RowKind.TRANSACTION, planned.id):
                    (Decimal("-95.00"), other.name),
            }

    def test_a_reopened_bills_kept_payment_is_read_where_its_money_moved(
        self, app, db, seed_user,
    ):
        """Hotel, planned on Savings and paid from Checking, is Checking's to the card.

        One row and one account: the payment, not the plan beside it.
        """
        with app.app_context():
            card, savings = add_card(seed_user), add_savings(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            hotel = _reopened(
                seed_user, planned_on=savings, paid_from=seed_user["account"],
            )

            assert _held(a_scope(seed_user, card)) == {
                (RowKind.SETTLEMENT, _payment_of(hotel).id):
                    (Decimal("-120.00"), seed_user["account"].name),
            }

    def test_it_is_not_read_on_the_statement_its_money_is_on(
        self, app, db, seed_user,
    ):
        """On Checking's own statement that payment is a candidate and no other account's."""
        with app.app_context():
            savings = add_savings(seed_user)
            _statement_covering(seed_user, seed_user["account"], _INSIDE)
            hotel = _reopened(
                seed_user, planned_on=savings, paid_from=seed_user["account"],
            )

            scope = a_scope(seed_user)

            assert _held(scope) == {}
            assert (RowKind.SETTLEMENT, _payment_of(hotel).id) in {
                (row.kind, row.row_id) for row in scope.candidates.rows
            }

    def test_a_side_of_a_transfer_is_not_read(self, app, db, seed_user):
        """Checking to Savings, asked from the card: planned and settled, neither is there."""
        with app.app_context():
            card, savings = add_card(seed_user), add_savings(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            create_transfer(
                seed_user, seed_user["account"], savings,
                seed_user["bootstrap_period"],
            )
            create_settled_transfer(
                seed_user, db.session, seed_user["account"], savings,
                seed_user["bootstrap_period"], amount=Decimal("75.00"),
                settled_on=_INSIDE,
            )
            db.session.commit()

            assert len([
                row for row in a_scope(seed_user, savings).candidates.rows
                if row.cash_amount in (Decimal("100.00"), Decimal("75.00"))
            ]) == 2, "precondition: Savings' own page lists both sides"
            assert _held(a_scope(seed_user, card)) == {}

    def test_an_owner_with_one_account_has_none(self, app, db, seed_user):
        """Nothing to read, and nothing counted as unread."""
        with app.app_context():
            a_transaction(seed_user, name="Power")
            db.session.commit()

            others = a_scope(seed_user).other_accounts

            assert others.rows == ()
            assert others.unpriceable_count == 0

    def test_another_owners_rows_are_never_read(
        self, app, db, seed_user, seed_second_user,
    ):
        """The second owner's purchase is in neither list of the first's pass."""
        with app.app_context():
            card = add_card(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            theirs = a_transaction(
                seed_second_user, name="Their Groceries", amount="500.00",
                is_envelope=True,
            )
            a_purchase(seed_second_user, theirs, amount="50.00")
            db.session.commit()

            assert _held(a_scope(seed_user, card)) == {}


class TestAnAcceptedMatchTakesARowOut:
    """A row its own account's statement has explained is that statement's money."""

    def test_a_matched_row_is_out_and_a_suggested_one_is_in(
        self, app, db, seed_user,
    ):
        """Two $50.00-odd shops on Checking, each with its line; one line is matched.

        The other's page SUGGESTS its line and nobody has accepted it, so the
        shop is still a row this statement's line could be.
        """
        with app.app_context():
            card = add_card(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00", is_envelope=True,
            )
            matched = a_purchase(
                seed_user, envelope, amount="50.00", purchased_on=_INSIDE,
            )
            suggested = a_purchase(
                seed_user, envelope, amount="61.00", description="Lowes",
                purchased_on=_INSIDE,
            )
            statement = an_import(seed_user)
            line = a_bank_line(
                seed_user, statement, amount="-50.00", posted_on=_INSIDE,
                description="KROGER",
            )
            a_bank_line(
                seed_user, statement, amount="-61.00", posted_on=_INSIDE,
                description="LOWES",
            )
            db.session.commit()
            scope = a_scope(seed_user)
            accept_match(
                a_submission(scope, lines=[line], entries=[matched]), scope,
            )
            db.session.commit()

            assert suggested.id in {
                row.row_id for proposal in review_set(a_scope(seed_user)).proposals
                for row in proposal.rows
            }, "precondition: Checking's page suggests the second shop"
            purchases = {
                row_id for kind, row_id in _held(a_scope(seed_user, card))
                if kind is RowKind.PURCHASE
            }
            assert purchases == {suggested.id}

    def test_a_matched_bill_is_out(self, app, db, seed_user):
        """Water, paid from Checking and matched to Checking's line."""
        with app.app_context():
            card = add_card(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            water = a_transaction(
                seed_user, name="Water", amount="80.00",
                status=StatusEnum.DONE, settled_on=_INSIDE,
            )
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-80.00",
                posted_on=_INSIDE, description="WATER",
            )
            db.session.commit()
            assert (RowKind.SETTLEMENT, _payment_of(water).id) in _held(
                a_scope(seed_user, card),
            )
            scope = a_scope(seed_user)
            accept_match(
                a_submission(scope, lines=[line], transactions=[water]), scope,
            )
            db.session.commit()

            assert _held(a_scope(seed_user, card)) == {}

    def test_a_matched_bill_set_back_to_Projected_is_still_out(
        self, app, db, seed_user,
    ):
        """Water again: its match stands, so the plan it became is that line's money.

        Read by the bill's own id, where the paid bill above is read by its
        payment's.  The other bill set back the same day was matched to
        nothing, and is read.
        """
        with app.app_context():
            card = add_card(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            water, power = (
                a_transaction(
                    seed_user, name=name, amount=amount,
                    status=StatusEnum.DONE, settled_on=_INSIDE,
                )
                for name, amount in (("Water", "80.00"), ("Power", "95.00"))
            )
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-80.00",
                posted_on=_INSIDE, description="WATER",
            )
            db.session.commit()
            scope = a_scope(seed_user)
            accept_match(
                a_submission(scope, lines=[line], transactions=[water]), scope,
            )
            db.session.commit()
            for bill in (water, power):
                transaction_service.apply_requested_status(
                    bill, ref_cache.status_id(StatusEnum.PROJECTED),
                )
            db.session.commit()

            assert _held(a_scope(seed_user, card)) == {
                (RowKind.TRANSACTION, power.id): (
                    Decimal("-95.00"), seed_user["account"].name,
                ),
            }


class TestThePlansAreTheOnesTheStatementCovers:
    """ruling#4889: recorded money on any day, a plan only inside the span."""

    def test_a_plan_is_read_inside_the_span_and_not_past_it(
        self, app, db, seed_user,
    ):
        """The card's one line is in the first paycheck; Power is planned in both."""
        with app.app_context():
            card = add_card(seed_user)
            later = a_later_period(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            inside = a_transaction(seed_user, name="Power", amount="95.00")
            a_transaction(
                seed_user, name="Later Power", amount="96.00", period=later,
            )
            db.session.commit()

            assert _held(a_scope(seed_user, card)) == {
                (RowKind.TRANSACTION, inside.id):
                    (Decimal("-95.00"), seed_user["account"].name),
            }

    def test_the_span_runs_from_the_first_line_to_the_last(
        self, app, db, seed_user,
    ):
        """A second line in the later paycheck brings that paycheck's plan in."""
        with app.app_context():
            card = add_card(seed_user)
            later = a_later_period(seed_user)
            _statement_covering(seed_user, card, _INSIDE, _LATER)
            rows = [
                a_transaction(seed_user, name="Power", amount="95.00"),
                a_transaction(
                    seed_user, name="Later Power", amount="96.00", period=later,
                ),
            ]
            db.session.commit()

            assert set(_held(a_scope(seed_user, card))) == {
                (RowKind.TRANSACTION, row.id) for row in rows
            }

    def test_a_reopened_bill_is_a_plan_and_recorded_money_is_not(
        self, app, db, seed_user,
    ):
        """In the paycheck past the span: the reopened bill out, a purchase and a payment in."""
        with app.app_context():
            card, savings = add_card(seed_user), add_savings(seed_user)
            later = a_later_period(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            _reopened(
                seed_user, planned_on=savings, paid_from=seed_user["account"],
                period=later,
            )
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True, period=later,
            )
            shop = a_purchase(seed_user, envelope, purchased_on=_LATER)
            water = a_transaction(
                seed_user, name="Water", amount="80.00", period=later,
                status=StatusEnum.DONE, settled_on=_LATER,
            )
            db.session.commit()

            assert set(_held(a_scope(seed_user, card))) == {
                (RowKind.PURCHASE, shop.id),
                (RowKind.SETTLEMENT, _payment_of(water).id),
            }

    def test_with_no_line_recorded_no_plan_is_read(self, app, db, seed_user):
        """No statement could have shown it; the purchase beside it is still there."""
        with app.app_context():
            card = add_card(seed_user)
            a_transaction(seed_user, name="Power")
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00", is_envelope=True,
            )
            shop = a_purchase(seed_user, envelope)
            db.session.commit()

            assert set(_held(a_scope(seed_user, card))) == {
                (RowKind.PURCHASE, shop.id),
            }

    def test_a_plan_nothing_can_price_is_counted_inside_the_span_alone(
        self, app, db, seed_user,
    ):
        """One unpriced bill in each paycheck: one counted, and neither listed."""
        with app.app_context():
            card = add_card(seed_user)
            later = a_later_period(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            an_unpriced_bill(seed_user, seed_user["account"])
            an_unpriced_bill(
                seed_user, seed_user["account"], period=later,
                name="Never Stated Later",
            )
            db.session.commit()

            others = a_scope(seed_user, card).other_accounts

            assert others.rows == ()
            assert others.unpriceable_count == 1


class TestItAgreesWithEachAccountsOwnPage:
    """No second rule about which rows an account holds."""

    def test_each_accounts_rows_are_its_own_candidates(
        self, app, db, seed_user,
    ):
        """Checking and Savings asked from the card, against each one's own list.

        Every plan here is inside the span and nothing is matched, so what is
        left to differ is a transfer's side, which each page lists and this
        does not.
        """
        with app.app_context():
            checking = seed_user["account"]
            card, savings = add_card(seed_user), add_savings(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            for account in (checking, savings):
                envelope = a_transaction(
                    seed_user, name=f"Fun {account.name}", amount="500.00",
                    is_envelope=True, account=account,
                )
                a_purchase(seed_user, envelope)
                a_transaction(
                    seed_user, name=f"Unspent {account.name}",
                    amount="60.00", is_envelope=True, account=account,
                )
                a_transaction(
                    seed_user, name=f"Bill {account.name}", account=account,
                )
                a_transaction(
                    seed_user, name=f"Paid {account.name}", account=account,
                    status=StatusEnum.DONE, settled_on=_INSIDE,
                )
            _reopened(seed_user, planned_on=savings, paid_from=checking)
            create_transfer(
                seed_user, checking, savings, seed_user["bootstrap_period"],
            )
            db.session.commit()

            others = a_scope(seed_user, card).other_accounts.rows
            for account in (checking, savings):
                own = a_scope(seed_user, account).candidates.rows
                assert any(row.kind is RowKind.LEG for row in own)
                assert any(row.is_envelope for row in own)
                assert [
                    one.row for one in others if one.account_name == account.name
                ] == [row for row in own if row.kind is not RowKind.LEG]


class TestTheReadIsFlatInTheAccounts:
    """One query for each kind of row, however many accounts the owner has."""

    def test_four_more_accounts_cost_no_statement(self, app, db, seed_user):
        """The same statements at one other account and at five, each holding rows.

        Each account has a bill, a payment and a purchase of its own, so a
        read made per account, or per row, runs more statements at five.  The
        card, whose statement it is, holds the same three and none is found.
        """
        with app.app_context():
            card = add_card(seed_user)
            _statement_covering(seed_user, card, _INSIDE)
            _rows_on(seed_user, card)
            _rows_on(seed_user, seed_user["account"])
            one, held_by_one = _measured(seed_user, card)
            for number in range(4):
                _rows_on(seed_user, create_account_of_type(
                    seed_user, db.session, "Savings", f"Pot {number}",
                ))
            five, held_by_five = _measured(seed_user, card)

            assert Counter(held_by_one.values()) == {seed_user["account"].name: 3}
            assert Counter(held_by_five.values()) == {
                seed_user["account"].name: 3,
                **{f"Pot {number}": 3 for number in range(4)},
            }
            assert five == one


def _rows_on(seed_user, account):
    """Put a purchase, a planned bill and a paid one on *account*: three rows.

    The envelope the purchase is in is worth nothing beside it, so no page
    offers it.
    """
    envelope = a_transaction(
        seed_user, name=f"Fun {account.name}", amount="500.00",
        is_envelope=True, account=account,
    )
    a_purchase(seed_user, envelope)
    a_transaction(seed_user, name=f"Bill {account.name}", account=account)
    a_transaction(
        seed_user, name=f"Paid {account.name}", account=account,
        status=StatusEnum.DONE, settled_on=_INSIDE,
    )


def _measured(seed_user, account):
    """Return how many statements the other accounts' read runs, and what it found.

    Committed and expired first, so every row is loaded from nothing; the
    scope is built outside the measurement, as a pass builds it once.
    """
    db.session.commit()
    scope = a_scope(seed_user, account)
    db.session.expire_all()
    others, statements = capture_sql_statements(lambda: scope.other_accounts)
    return len(statements), {
        (one.row.kind, one.row.row_id): one.account_name for one in others.rows
    }


class TestNothingALineMayMatchHoldsOne:
    """MATCH, the suggestions, the books' own rows and the accept door read one account."""

    def test_the_page_offers_and_suggests_none_of_them(
        self, app, db, seed_user,
    ):
        """A shop on Checking for the card line's exact figure and day, and no match for it.

        The same shop IS suggested for the same line on Checking's own
        statement, so what keeps it out is the account and nothing else.
        """
        with app.app_context():
            card = add_card(seed_user)
            shop = _a_shop(seed_user)
            line = _its_line(seed_user, card)
            on_checking = _its_line(seed_user, seed_user["account"])
            db.session.commit()

            scope = a_scope(seed_user, card)
            review = review_set(scope)

            assert (RowKind.PURCHASE, shop.id) in _held(scope)
            assert scope.candidates.rows == []
            assert review.proposals == ()
            assert [one.line_id for one in review.unmatched] == [line.id]
            assert review.held_rows.rows == ()
            (suggested,) = review_set(a_scope(seed_user)).proposals
            assert suggested.lines[0].line_id == on_checking.id
            assert [row.row_id for row in suggested.rows] == [shop.id]

    def test_the_accept_door_refuses_one(self, app, db, seed_user):
        """A crafted match of the card's line to Checking's shop changes nothing."""
        with app.app_context():
            card = add_card(seed_user)
            shop = _a_shop(seed_user)
            line = _its_line(seed_user, card)
            db.session.commit()
            scope = a_scope(seed_user, card)
            assert (RowKind.PURCHASE, shop.id) in _held(scope)

            with pytest.raises(ValidationError, match="no longer available to match"):
                accept_match(
                    a_submission(scope, lines=[line], entries=[shop]), scope,
                )

    def test_a_press_that_only_matches_never_reads_them(
        self, app, db, seed_user,
    ):
        """The other accounts' rows are read when first asked, and MATCH does not ask."""
        with app.app_context():
            add_card(seed_user)
            shop = _a_shop(seed_user)
            line = _its_line(seed_user, seed_user["account"])
            db.session.commit()
            scope = a_scope(seed_user)

            accept_match(
                a_submission(scope, lines=[line], entries=[shop]), scope,
            )

            assert "other_accounts" not in vars(scope)


def _a_shop(seed_user):
    """A $54.12 purchase at Kroger, in Groceries, on Checking."""
    return a_purchase(
        seed_user,
        a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        ),
        amount="54.12", purchased_on=_INSIDE,
    )


def _its_line(seed_user, account):
    """The bank's line for that shop, on *account*'s statement."""
    return a_bank_line(
        seed_user, an_import(seed_user, account), amount="-54.12",
        posted_on=_INSIDE, description="KROGER",
    )
