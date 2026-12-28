"""The cutover refuses, naming the rows, every old row it cannot convert without a judgment.

Migration ``3dc073ccf390``'s refusals (its docstring, "Fail-closed, before any
write"), each planted in the shape it names and DRIVEN through
:func:`~._helpers.M.refuse_unconvertible`, the module-level act its ``upgrade``
runs first.  The accepting cases come first: a database holding no old rows
passes with no card at all, and one holding them passes with its owner's one
card, without which every refusal below could be satisfied by a guard that
refused everything.

A shape no door writes is staged by SQL and says so; every other is written
through the door, or the deleted writer's acts (:mod:`tests._legacy_credit`).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service, transaction_service
from app.services.statement_match import accept_match
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import event
from tests._legacy_credit import flag_old_purchase, plant_old_credit
from tests._test_helpers import (
    an_entered_day,
    create_account_via_service,
    leave_a_kept_payment,
    run_migration_callable,
    typed,
)

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line, a scope and an accepted match as the app does (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_scope,
    a_submission,
    an_import,
)

from ._helpers import (
    JAN_3,
    JAN_5,
    M,
    admitted,
    deleted_old_credit,
    envelope,
    groceries,
    old_credit,
    old_flagged_purchase,
    movements_of,
    purchase_details,
    refused,
    row_exists,
    row_record,
    scalar,
    upgrade,
)

#: The old shapes are planted below step#1034's column drop, which head
#: no longer holds the columns of (``below_the_old_credit_drop``).
pytestmark = pytest.mark.usefixtures("below_the_old_credit_drop")

_ZERO = Decimal("0.00")


def _no_card_refusal(*owner_ids):
    """The no-card refusal's opening, naming *owner_ids*."""
    return (
        rf"^{len(owner_ids)} owner\(s\) holding a row in status Credit or a "
        rf"purchase ticked CC .* Ids: {', '.join(str(i) for i in owner_ids)}\."
    )


class TestWhatPasses:
    """A database with no old rows, and old rows with their owner's one card."""

    def test_no_old_rows_pass_with_no_card_and_the_upgrade_moves_nothing(
        self, seed_user, seed_periods, capsys,
    ):
        """A bill Paid from checking, no card: admitted, and the upgrade leaves the bill as it was.

        Every test database is this case: the chain's template is built over
        no rows, so a refusal that asked for a card unconditionally would
        refuse every one.
        """
        bill = groceries(seed_user, seed_periods[0])
        db.session.commit()
        transaction_service.settle_transaction(bill, settle_day=an_entered_day(JAN_3))
        db.session.commit()
        before = (row_record(bill.id), movements_of(bill.id))

        admitted()
        upgrade()

        assert (row_record(bill.id), movements_of(bill.id)) == before
        assert (
            "put 0 Credit row(s) and 0 purchase(s) ticked CC on the card; "
            "deleted 0 CC Payback row(s)."
        ) in capsys.readouterr().out

    @pytest.mark.usefixtures("seed_second_user")
    def test_old_rows_pass_with_one_card_and_another_owner_needs_none(
        self, seed_user, seed_periods,
    ):
        """The owner's Credit row and flagged purchase with the owner's card.

        The second owner holds neither an old row nor a card.
        """
        add_card(seed_user)
        old_credit(seed_user, seed_periods[0])
        old_flagged_purchase(envelope(seed_user, seed_periods[0]), seed_user["user"].id)
        db.session.commit()

        admitted()


class TestTheCard:
    """Exactly one active credit card of the owner's (ruling#5573)."""

    def test_an_owner_of_a_credit_row_with_no_card_is_refused(
        self, seed_user, seed_second_user, seed_periods,
    ):
        """No card of the owner's; the second owner's card is not one."""
        add_card(seed_second_user)
        old_credit(seed_user, seed_periods[0])

        refused(_no_card_refusal(seed_user["user"].id))

    def test_an_owner_of_a_flagged_purchase_alone_with_no_card_is_refused(
        self, seed_user, seed_periods,
    ):
        """A purchase ticked CC, and no row in status Credit: its owner still needs the card."""
        old_flagged_purchase(envelope(seed_user, seed_periods[0]), seed_user["user"].id)
        db.session.commit()

        refused(_no_card_refusal(seed_user["user"].id))

    def test_two_active_cards_are_refused_and_an_archived_one_is_not_counted(
        self, auth_client, seed_user, seed_periods,
    ):
        """A Visa and an Amex: refused, since which one the money went on is a judgment.

        Archived through its door, the Amex is no card the rows could go on,
        and the owner's one active card is.
        """
        add_card(seed_user, "Visa")
        amex = add_card(seed_user, "Amex")
        old_credit(seed_user, seed_periods[0])
        refused(_no_card_refusal(seed_user["user"].id))
        db.session.rollback()

        assert auth_client.post(f"/accounts/{amex.id}/archive").status_code == 302

        admitted()


class TestThePayback:
    """Each Credit row holds exactly one live payback, stating a figure, itself no Credit row."""

    def test_a_credit_row_whose_payback_is_deleted_is_refused(
        self, seed_user, seed_periods,
    ):
        """The payback soft-deleted (staged by SQL): nothing says what went on the card."""
        add_card(seed_user)
        row, payback = old_credit(seed_user, seed_periods[0])
        db.session.execute(text(
            "UPDATE budget.transactions SET is_deleted = true WHERE id = :id"
        ), {"id": payback.id})

        refused(
            r"^1 budget\.transactions row\(s\) in status Credit hold no live "
            rf"CC Payback.* Ids: {row.id}\."
        )

    def test_a_credit_row_holding_a_payment_of_its_own_is_refused(
        self, seed_user, seed_periods,
    ):
        """Paid at $795.50 typed, set back to Projected (keeping it), then pressed Credit.

        The row keeps its $795.50 payment un-dated (ruling R-BAL61) beside its
        $800.00 payback: which went on the card is the owner's to say.
        """
        add_card(seed_user)
        row = groceries(seed_user, seed_periods[0])
        db.session.commit()
        transaction_service.settle_transaction(
            row, submitted=typed(Decimal("795.50")), settle_day=an_entered_day(JAN_3),
        )
        db.session.commit()
        leave_a_kept_payment(row)
        db.session.commit()
        assert [m["amount"] for m in movements_of(row.id)] == [Decimal("795.50")]
        plant_old_credit(row)
        db.session.commit()

        refused(
            r"^1 budget\.transactions row\(s\) in status Credit hold a payment "
            rf"or purchases of their own.* Ids: {row.id}\."
        )

    def test_a_payback_itself_in_credit_is_refused(self, seed_user, seed_periods):
        """The payback pressed Credit too: a chain whose deeper payback has nothing on the card."""
        add_card(seed_user)
        _, payback = old_credit(seed_user, seed_periods[0])
        plant_old_credit(payback)
        db.session.commit()

        refused(
            r"^1 CC Payback row\(s\) \(budget\.transactions\) are themselves in "
            rf"status Credit.* Ids: {payback.id}\."
        )

    def test_a_payback_stating_no_figure_is_refused(self, seed_user, seed_periods):
        """One payback Paid at $0.00 typed (no payment); one planned at $0.00 (staged by SQL).

        A Paid payback's figure is what its payment moved, and a $0.00 close
        writes no payment; a Projected one's is its plan.  Neither says
        anything went on the card.
        """
        add_card(seed_user)
        paid_nothing, paid_payback = old_credit(seed_user, seed_periods[0])
        transaction_service.settle_transaction(
            paid_payback, submitted=typed(_ZERO),
            settle_day=an_entered_day(date(2026, 1, 20)),
        )
        planned_nothing, planned_payback = old_credit(seed_user, seed_periods[0])
        db.session.execute(text(
            "UPDATE budget.transactions SET estimated_amount = 0 WHERE id = :id"
        ), {"id": planned_payback.id})
        db.session.commit()
        assert movements_of(paid_payback.id) == EMPTY_LIST

        refused(
            r"^2 budget\.transactions row\(s\) in status Credit have a CC "
            r"Payback that records no figure, or \$0\.00.* Ids: "
            rf"{paid_nothing.id}, {planned_nothing.id}\."
        )


class TestTheBooks:
    """No day the conversion writes may fall on or before the books of its account."""

    def test_a_credit_day_on_the_day_the_cards_books_open_is_refused(
        self, seed_user, seed_periods,
    ):
        """The Visa's books open Jan 3, the row's own date: its opening holds that day already."""
        create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", _ZERO, JAN_3,
        )
        row, _ = old_credit(seed_user, seed_periods[0])

        refused(
            r"^1 budget\.transactions row\(s\) in status Credit would be dated "
            rf"on or before the day the books open.* Ids: {row.id}\."
        )

    def test_a_credit_day_the_day_after_the_cards_books_open_passes(
        self, seed_user, seed_periods,
    ):
        """The Visa's books open Jan 2, the day before the row's date: admitted."""
        create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", _ZERO, JAN_3 - timedelta(days=1),
        )
        old_credit(seed_user, seed_periods[0])

        admitted()

    def test_a_credit_day_inside_the_rows_own_accounts_books_is_refused(
        self, seed_user, seed_periods,
    ):
        """The row lives on a Savings account whose books open Jan 5, after its Jan 3 date.

        Settled on Jan 3, the row itself would be dated inside its own
        account's opening, which the books-boundary trigger refuses at COMMIT.
        """
        add_card(seed_user)
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", _ZERO, JAN_5,
        )
        row, _ = old_credit(seed_user, seed_periods[0], account=savings)

        refused(
            r"^1 budget\.transactions row\(s\) in status Credit would be dated "
            rf"on or before the day the books open.* Ids: {row.id}\."
        )

    def test_a_credit_row_its_owner_deleted_asks_nothing_of_the_cards_books(
        self, seed_user, seed_periods,
    ):
        """The Visa's books open on the deleted bill's own date: admitted, nothing lands there."""
        old = deleted_old_credit(seed_user, seed_periods[0])
        create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", _ZERO, old.due_date,
        )

        admitted()

    def test_a_credit_row_its_owner_deleted_is_asked_its_own_accounts_books(
        self, seed_user, seed_periods,
    ):
        """The deleted bill lives on Savings, whose books open on its own date: refused.

        The row is dated there though it holds no payment, and the
        books-boundary trigger on ``budget.transactions`` reads a deleted row.
        Put there by SQL: the engine writes no row inside an account's books.
        """
        old = deleted_old_credit(seed_user, seed_periods[0])
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", _ZERO, old.due_date,
        )
        db.session.execute(text(
            "UPDATE budget.transactions SET account_id = :savings WHERE id = :id"
        ), {"savings": savings.id, "id": old.id})

        refused(
            r"^1 budget\.transactions row\(s\) in status Credit would be dated "
            rf"on or before the day the books open.* Ids: {old.id}\."
        )

    def test_a_flagged_purchase_bought_on_the_day_the_cards_books_open_is_refused(
        self, seed_user, seed_periods,
    ):
        """Kroger bought Jan 5, the day the Visa's books open."""
        create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", _ZERO, JAN_5,
        )
        kroger = old_flagged_purchase(
            envelope(seed_user, seed_periods[0]), seed_user["user"].id,
        )
        db.session.commit()

        refused(
            r"^1 budget\.transaction_entries purchase\(s\) ticked CC were bought "
            rf"on or before the day the card's books open.* Ids: {kroger.id}\."
        )


def _bank_day(seed_user):
    """The day after the bootstrap paycheck opens: the day these lines post."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=1)


def _accept(seed_user, line, *, entries=(), transactions=()):
    """Accept *line* against *entries* / *transactions* on checking's screen, committed."""
    scope = a_scope(seed_user)
    accept_match(
        a_submission(
            scope, lines=[line], entries=[event(entry.id) for entry in entries],
            transactions=list(transactions),
        ),
        scope,
    )
    db.session.commit()


def _plant_match(seed_user, *, line_id, entry_id):
    """Store one match on checking of bank line *line_id* and movement *entry_id*, committed.

    The rows accepting the pair writes: the match, and a member per subject.
    """
    account_id = seed_user["account"].id
    match_id = db.session.execute(
        text(
            "INSERT INTO budget.statement_matches "
            "(account_id, user_id, filed_at_import, rest_entry_id) "
            "VALUES (:account, :owner, false, :entry) RETURNING id"
        ),
        {"account": account_id, "owner": seed_user["user"].id, "entry": entry_id},
    ).scalar_one()
    db.session.execute(
        text(
            "INSERT INTO budget.statement_match_members "
            "(match_id, account_id, bank_statement_line_id, transaction_entry_id) "
            "VALUES (:match, :account, :line, NULL), (:match, :account, NULL, :entry)"
        ),
        {"match": match_id, "account": account_id, "line": line_id, "entry": entry_id},
    )
    db.session.commit()


def _match_ids():
    """Every statement match's id, by SQL."""
    return [
        row[0] for row in db.session.execute(
            text("SELECT id FROM budget.statement_matches ORDER BY id"),
        )
    ]


class TestTheStatementMatches:
    """A match naming what the conversion deletes or moves is undone first, by the owner."""

    def test_a_paybacks_payment_matched_to_its_bank_line_is_refused(self, seed_user):
        """The $800.00 payback Paid, its payment matched to the bank's CARD PAYMENT line.

        **The match is planted by SQL**, the payment beside the line, which is
        what accepting the line against the payback stored.  The matcher can no
        longer be driven over a payback: it reads the row's definition, and
        task#5771 deleted the model's arms for a row naming none.  The payment
        is the app's own settle's, as :mod:`.test_the_conversion` settles one.
        """
        add_card(seed_user)
        paycheck = seed_user["bootstrap_period"]
        row = groceries(seed_user, paycheck, due_date=paycheck.start_date)
        a_later_period(seed_user)
        payback = plant_old_credit(row)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-800.00",
            posted_on=_bank_day(seed_user), description="CARD PAYMENT",
        )
        db.session.commit()
        transaction_service.settle_transaction(
            payback, submitted=typed(Decimal("800.00")),
            settle_day=an_entered_day(_bank_day(seed_user)),
        )
        db.session.commit()
        _plant_match(seed_user, line_id=line.id, entry_id=scalar(
            "SELECT id FROM budget.transaction_entries WHERE transaction_id = :id",
            id=payback.id,
        ))
        assert len(_match_ids()) == 1

        refused(
            r"^1 statement match\(es\) \(budget\.statement_matches\) name a CC "
            rf"Payback.* Ids: {_match_ids()[0]}\."
        )

    def test_a_flagged_purchase_matched_to_its_bank_line_is_refused(self, seed_user):
        """Kroger matched to its checking line, then flagged CC with the match standing.

        finding#1527's state: the old tick withdrew no match.
        """
        add_card(seed_user)
        row = envelope(seed_user, seed_user["bootstrap_period"])
        db.session.commit()
        kroger = entry_service.create_entry(
            row.id, seed_user["user"].id,
            purchase_details("12.34", on=_bank_day(seed_user)),
        )
        kroger = db.session.get(TransactionEntry, kroger.side.id)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-12.34",
            posted_on=_bank_day(seed_user), description="KROGER #4471",
        )
        db.session.commit()
        _accept(seed_user, line, entries=[kroger])
        a_later_period(seed_user)
        db.session.commit()
        flag_old_purchase(kroger)
        db.session.commit()

        refused(
            r"^1 statement match\(es\) \(budget\.statement_matches\) name a CC "
            rf"Payback.* Ids: {_match_ids()[0]}\."
        )


class TestTheUpgradeRefusesBeforeAnyWrite:
    """The upgrade runs the refusals first, so a refused deploy changed nothing."""

    def test_a_refused_upgrade_leaves_the_credit_row_and_its_payback(
        self, seed_user, seed_periods,
    ):
        """No card: the upgrade raises the no-card refusal, and the row is still Credit."""
        row, payback = old_credit(seed_user, seed_periods[0])

        with pytest.raises(RuntimeError, match=_no_card_refusal(seed_user["user"].id)):
            run_migration_callable(M.upgrade, db.session)
        db.session.rollback()

        assert row_record(row.id) == ("Credit", None, None)
        assert row_exists(payback.id)
