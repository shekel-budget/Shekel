"""A Checking line the bank files as a payment to another account is suggested its transfer.

step#5047, task#5273, ruling#5257.  Such a line is a transfer, so the membership
walk (``_undisposed.inbox_partition``) proposes it against the account's transfer
sides ALONE and before any other line.  Suggested one, it is in the inbox, the
grid's badge counts it, and it is off the Transfers tab; with none, it stays
parked there and out of the count.  The badge and the page read that one walk, so
each case below that counts asserts both.

The line is the seeded Checking's: merchant ``Capital One Credit Card`` under
SECU's ``Financial Services/Credit Card Payment``, the category that makes it a
holding state.  The transfer goes from Checking to a second account the owner
holds, ``$250.00`` in the bootstrap period, made through ``transfer_service``.
"""

from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.services import account_service, statement_match, transfer_service
from app.services.pay_calendar import calendar_for
from app.services.statement_match import awaiting_review_count
from app.services.statement_match._subjects import RowKind
from app.services.statement_match._undisposed import (
    HoldingTest,
    inbox_partition,
)
from app.services.statement_match._bars import CreationBars
from app.services.statement_match._rules import rules_for
from app.services.cash_ledger import required_books_start
from tests._test_helpers import (
    an_entered_day,
    create_transfer,
    on_both_sides,
    open_books_before_the_first_assertion,
)

from ._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)

_PAID = "-250.00"


def _savings(seed_user):
    """Return a second account the owner holds, its books open before the bootstrap period."""
    savings = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=seed_user["account"].account_type_id,
            name="Savings",
            anchor_balance=Decimal("100.00"),
            observed_on=seed_user["bootstrap_period"].start_date,
        )
    )
    db.session.flush()
    open_books_before_the_first_assertion(db.session, savings)
    return savings


def _a_transfer(seed_user):
    """Return a Projected ``$250.00`` transfer from the seeded Checking to a new Savings."""
    transfer = create_transfer(
        seed_user, seed_user["account"], _savings(seed_user),
        seed_user["bootstrap_period"], amount=Decimal("250.00"),
    )
    db.session.flush()
    return transfer


def _day(seed_user, days_in=3):
    """Return a day *days_in* days into the bootstrap period."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=days_in)


def _a_payment_line(seed_user, statement=None, *, sequence=0, days_in=3):
    """Stage a ``-$250.00`` Checking line SECU files as a card payment."""
    return a_bank_line(
        seed_user, statement or an_import(seed_user), amount=_PAID,
        posted_on=_day(seed_user, days_in), sequence_in_group=sequence,
        merchant="Capital One Credit Card",
        source_category="Financial Services/Credit Card Payment",
    )


def _badge(seed_user):
    """Return the grid's count for the seeded Checking, asked as the grid asks it."""
    return awaiting_review_count(
        seed_user["account"].id, calendar_for(seed_user["user"].id),
    )


def _to_explain(scope):
    """Return how many cards the page's inbox tab renders."""
    return statement_match.reconcile_page(
        scope, None, statement_match.Tab.TO_EXPLAIN,
    ).hero.to_explain


def _proposed_for(review, line):
    """Return the ``(kind, id)`` of every row the review suggests for *line*."""
    return [
        (row.kind, row.row_id)
        for proposal in review.proposals
        if line.id in {one.line_id for one in proposal.lines}
        for row in proposal.rows
    ]


class TestAPaymentLineWithItsTransfer:
    """The app holds the transfer: the line is suggested its side and counted."""

    def test_it_is_suggested_the_planned_side_and_counted(
        self, app, db, seed_user,
    ):
        """A planned ``$250.00`` transfer out of Checking; the bank's ``-$250.00`` line.

        Before task#5273 the line was parked: no suggestion, out of the count,
        on the Transfers tab.  Now the page and the badge both say 1.
        """
        transfer = _a_transfer(seed_user)
        line = _a_payment_line(seed_user)
        db.session.commit()

        scope = a_scope(seed_user)
        review = statement_match.review_set(scope)

        assert _proposed_for(review, line) == [(RowKind.LEG, transfer.id)]
        assert not review.parked
        assert _to_explain(scope) == 1
        assert _badge(seed_user) == 1

    def test_it_is_suggested_the_paid_side(self, app, db, seed_user):
        """The transfer already settled, as the button leaves it: its Checking record is suggested.

        The card's line made and settled the transfer, so Checking's side is a
        dated record (a SETTLEMENT), the second arm of the transfer sides.
        """
        transfer = _a_transfer(seed_user)
        transfer_service.settle_transfer(
            transfer.id, seed_user["user"].id,
            side_days=on_both_sides(
                transfer.from_account_id, transfer.to_account_id,
                an_entered_day(_day(seed_user)),
            ),
        )
        line = _a_payment_line(seed_user)
        db.session.commit()

        scope = a_scope(seed_user)
        review = statement_match.review_set(scope)

        suggested = [
            row for proposal in review.proposals for row in proposal.rows
        ]
        assert [(row.kind, row.transfer_id) for row in suggested] == [
            (RowKind.SETTLEMENT, transfer.id),
        ]
        assert _proposed_for(review, line)
        assert _badge(seed_user) == _to_explain(scope) == 1

    def test_matching_it_answers_it(self, app, db, seed_user):
        """Accepting the suggestion matches the line to the transfer's Checking side: 1, then 0."""
        transfer = _a_transfer(seed_user)
        line = _a_payment_line(seed_user)
        db.session.commit()
        assert _badge(seed_user) == 1

        scope = a_scope(seed_user)
        statement_match.accept_match(
            a_submission(scope, lines=[line], transfers=[transfer]), scope,
        )
        db.session.commit()

        assert _badge(seed_user) == 0
        review = statement_match.review_set(a_scope(seed_user))
        assert not review.proposals
        assert not review.parked


class TestItIsSuggestedATransferOnly:
    """Its suggestion is a transfer side or nothing, and one no other line is given."""

    def test_a_bill_at_its_figure_is_not_its_suggestion(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL for the narrow pool: a ``$250.00`` bill, no transfer.

        Proposed among every row the line would be suggested the bill, and
        counted; offered the transfer sides alone it is parked.
        """
        a_transaction(seed_user, amount="250.00")
        line = _a_payment_line(seed_user)
        db.session.commit()

        scope = a_scope(seed_user)
        review = statement_match.review_set(scope)

        assert _proposed_for(review, line) == []
        assert [one.line.line_id for one in review.parked] == [line.id]
        assert _badge(seed_user) == _to_explain(scope) == 0

    def test_its_side_is_not_suggested_to_another_line_too(
        self, app, db, seed_user,
    ):
        """One transfer side, the payment line and an ordinary ``-$250.00`` line beside it.

        The payment line is suggested the side, first; the ordinary line is
        proposed against what that left, so the side is named once.  Without
        the narrowing both lines would be suggested it, and accepting both
        would match one side to two lines.
        """
        transfer = _a_transfer(seed_user)
        statement = an_import(seed_user)
        payment = _a_payment_line(seed_user, statement, sequence=0)
        ordinary = a_bank_line(
            seed_user, statement, amount=_PAID, sequence_in_group=1,
            posted_on=_day(seed_user, 4), merchant="Kroger",
        )
        db.session.commit()

        scope = a_scope(seed_user)
        review = statement_match.review_set(scope)

        named = [
            (row.kind, row.row_id)
            for proposal in review.proposals for row in proposal.rows
        ]
        assert named == [(RowKind.LEG, transfer.id)]
        assert _proposed_for(review, payment) == [(RowKind.LEG, transfer.id)]
        assert _proposed_for(review, ordinary) == []
        # The payment line's card and the ordinary line's, both work.
        assert _badge(seed_user) == _to_explain(scope) == 2


class TestTheBadgeEqualsThePage:
    """The four kinds of line the inbox can hold, staged together."""

    def test_with_a_suggested_and_a_parked_payment_line(
        self, app, db, seed_user,
    ):
        """An ordinary line, one proposed a bill, a payment line suggested its transfer, one parked.

        The page's inbox renders three cards and the Transfers tab one; the
        badge reads the inbox's three.  A badge that left the payment lines
        out reads 2, and one that counted both reads 4.
        """
        _a_transfer(seed_user)
        statement = an_import(seed_user)
        _a_payment_line(seed_user, statement, sequence=0)
        a_bank_line(
            seed_user, statement, amount="-180.00", sequence_in_group=1,
        )
        a_bank_line(
            seed_user, statement, amount="-42.00", sequence_in_group=2,
        )
        a_transaction(seed_user, amount="180.00")
        parked = a_bank_line(
            seed_user, statement, amount="-793.23", sequence_in_group=3,
            posted_on=_day(seed_user, 5), merchant="Capital One Credit Card",
            source_category="Financial Services/Credit Card Payment",
        )
        db.session.commit()

        scope = a_scope(seed_user)
        page = statement_match.reconcile_page(
            scope, None, statement_match.Tab.TRANSFERS,
        )

        assert [one.line.line_id for one in statement_match.review_set(
            scope,
        ).parked] == [parked.id]
        assert [
            count.count for count in page.counts
            if count.tab is statement_match.Tab.TRANSFERS
        ] == [1]
        assert _to_explain(scope) == 3
        assert _badge(seed_user) == 3


class TestTheSidesAreReadOnlyForAHeldLine:
    """The walk asks for the transfer sides only where a line is held."""

    def _partition(self, seed_user, sides):
        """Run the walk over the seeded Checking with *sides* as the sides' reader."""
        owner = seed_user["user"].id
        account_id = seed_user["account"].id
        rules = rules_for(owner, account_id)
        return inbox_partition(
            account_id,
            calendar_for(owner).opening_bound(),
            required_books_start(account_id),
            HoldingTest(
                rules=rules,
                bars=CreationBars.build(owner, account_id, rules),
            ),
            sides,
        )

    def test_no_held_line_reads_no_sides(self, app, db, seed_user):
        """An ordinary line alone: the reader is never called."""
        a_bank_line(seed_user, an_import(seed_user))
        db.session.flush()
        calls = []

        partition = self._partition(
            seed_user, lambda: calls.append("read") or [],
        )

        assert calls == []
        assert len(partition.inbox) == 1

    def test_a_held_line_reads_them_once(self, app, db, seed_user):
        """A payment line: the reader is called once, and with no side the line is parked."""
        line = _a_payment_line(seed_user)
        db.session.flush()
        calls = []

        partition = self._partition(
            seed_user, lambda: calls.append("read") or [],
        )

        assert calls == ["read"]
        assert partition.inbox == []
        assert [one.id for one in partition.parked] == [line.id]
