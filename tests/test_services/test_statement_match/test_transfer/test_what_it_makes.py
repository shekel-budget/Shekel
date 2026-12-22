"""What the TRANSFER door writes: the transfer, its two sides, the match and the record.

Card step#5047 items 1, 3, 6 and 7 against the door itself.  The card's own
example: a $500.00 line leaving Checking with no transfer in the app becomes a
$500.00 transfer on the bank's day, matched to the line, and the other
account's line then matches the same transfer's other side.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import AmountSourceEnum, SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.models.statement_match import (
    StatementMatchCreation,
    StatementMatchMember,
)
from app.services import statement_match
from app.services.amount_ownership import derived_ownership
from app.services.settle_day import SettleDay, recorded_settle_day
from app.services.template_amount_service import amount_versions
from app.utils.dates import display_today
from tests._test_helpers import transfer_amount

from .._builders import a_scope, a_submission, an_assertion
from ._helpers import (
    MOVED,
    a_card,
    a_day,
    a_line,
    a_savings,
    balance_of,
    definitions_of,
    make,
    matches_of,
    side_record,
    transfers_of,
)


class TestTheTransferItMakes:
    """Item 1 and 7: one one-time definition and its transfer, at the bank's figure and day."""

    def test_money_LEAVING_checking_is_a_transfer_from_checking_to_the_other(
        self, app, db, seed_user,
    ):
        """The direction is the line's sign: -$500.00 on Checking went to Savings."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)
        db.session.commit()

        (transfer,) = transfers_of(seed_user)
        assert (transfer.from_account_id, transfer.to_account_id) == (
            seed_user["account"].id, savings.id,
        )
        assert transfer.id == made.transfer_id
        # What it moved is the bank's figure, unsigned: |-500.00| = 500.00.
        assert transfer_amount(transfer) == Decimal("500.00")
        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)

    def test_money_ARRIVING_on_a_card_is_its_payment_from_the_other(
        self, app, db, seed_user,
    ):
        """+$500.00 on the card's statement came from Checking: the card's payment."""
        card = a_card(seed_user)
        line = a_line(seed_user, account=card, amount="500.00")

        made = make(seed_user, line, seed_user["account"], account=card)
        db.session.commit()

        (transfer,) = transfers_of(seed_user)
        assert (transfer.from_account_id, transfer.to_account_id) == (
            seed_user["account"].id, card.id,
        )
        assert transfer_amount(transfer) == Decimal("500.00")
        # The receipt's figure is the CARD's movement, signed as its bank
        # signs it: +500.00 arriving.
        assert made.amount == Decimal("500.00")

    def test_it_is_a_ONE_TIME_definition_and_the_transfer_it_places(
        self, app, db, seed_user,
    ):
        """Ruling#489: a rule-less definition, its one price and its one transfer."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        make(seed_user, line, savings)
        db.session.commit()

        (definition,) = definitions_of(seed_user)
        (transfer,) = transfers_of(seed_user)
        assert transfer.template is definition
        assert definition.recurrence_rule is None
        assert definition.is_active is True
        assert (
            definition.from_account_id, definition.to_account_id,
            definition.category_id,
        ) == (seed_user["account"].id, savings.id, None)
        assert transfer.category_id is None
        assert transfer.amount_ownership == derived_ownership(
            AmountSourceEnum.TEMPLATE,
        )

    def test_its_price_is_stated_from_the_day_of_the_PRESS(
        self, app, db, seed_user,
    ):
        """``place_one_time_transfer``'s today: the day the owner pressed, not the bank's."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)
        pressed = display_today()

        make(seed_user, line, savings, made_on=pressed)
        db.session.commit()

        (definition,) = definitions_of(seed_user)
        assert [
            (version.effective_date, Decimal(str(version.amount)))
            for version in amount_versions(definition)
        ] == [(pressed, Decimal("500.00"))]
        assert pressed != line.posted_on

    def test_it_is_DUE_on_the_banks_day_in_the_paycheck_holding_it(
        self, app, db, seed_user,
    ):
        """The due day and the occurrence are the line's posting day."""
        savings = a_savings(seed_user)
        day = a_day(seed_user, 6)
        line = a_line(seed_user, posted_on=day)

        made = make(seed_user, line, savings)
        db.session.commit()

        (transfer,) = transfers_of(seed_user)
        assert (transfer.due_date, transfer.occurs_on) == (day, day)
        assert transfer.pay_period_id == seed_user["bootstrap_period"].id
        assert (made.posts_on, made.pay_period_id) == (
            day, seed_user["bootstrap_period"].id,
        )

    def test_it_is_NAMED_for_the_two_accounts_the_way_the_money_moved(
        self, app, db, seed_user,
    ):
        """``transfer_service``'s name for a transfer nobody named."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)
        db.session.commit()

        expected = f"{seed_user['account'].name} to Rainy Day"
        (definition,) = definitions_of(seed_user)
        assert (definition.name, transfers_of(seed_user)[0].name, made.name) == (
            expected, expected, expected,
        )

    def test_two_EQUAL_payments_in_one_paycheck_are_two_transfers(
        self, app, db, seed_user,
    ):
        """Item 7: two definitions, the second numbered so the names stay unique."""
        savings = a_savings(seed_user)
        first = a_line(seed_user, ordinal=0)
        second = a_line(seed_user, ordinal=1)

        make(seed_user, first, savings)
        make(seed_user, second, savings)
        db.session.commit()

        stem = f"{seed_user['account'].name} to Rainy Day"
        assert [definition.name for definition in definitions_of(seed_user)] == [
            stem, f"{stem} (2)",
        ]
        assert [transfer_amount(t) for t in transfers_of(seed_user)] == [
            Decimal("500.00"), Decimal("500.00"),
        ]


class TestItsTwoSides:
    """This side's day is OBSERVED; the other side borrows it (ruling R-BAL142)."""

    def test_this_side_is_dated_the_banks_day_as_SEEN(self, app, db, seed_user):
        """The bank showed Checking's statement, so Checking's side is observed."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        make(seed_user, line, savings)
        db.session.commit()

        (transfer,) = transfers_of(seed_user)
        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED)

    def test_the_other_side_BORROWS_it(self, app, db, seed_user):
        """Nobody has read Savings' statement, so its side borrows Checking's day."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        make(seed_user, line, savings)
        db.session.commit()

        (transfer,) = transfers_of(seed_user)
        assert recorded_settle_day(side_record(transfer, savings)) == SettleDay(
            day=line.posted_on, basis=SettledDayBasisEnum.BORROWED,
        )

    def test_the_money_moves_on_BOTH_accounts(self, app, db, seed_user):
        """Checking falls by $500.00 and Savings rises by $500.00, the day after.

        Each read before the press and after it, on the same day, so the
        difference is the press's alone: Checking -500.00, Savings +500.00.
        """
        savings = a_savings(seed_user)
        line = a_line(seed_user)
        after = a_day(seed_user, 6)
        db.session.commit()
        checking_before = balance_of(seed_user, seed_user["account"], after)
        savings_before = balance_of(seed_user, savings, after)

        make(seed_user, line, savings)
        db.session.commit()

        assert balance_of(seed_user, seed_user["account"], after) == (
            checking_before - MOVED
        )
        assert balance_of(seed_user, savings, after) == savings_before + MOVED


class TestTheMatchAndItsRecord:
    """Item 6: the line is matched to this side, and the act records the transfer it made."""

    def test_the_line_is_matched_to_THIS_sides_payment(self, app, db, seed_user):
        """One act: the line, and the payment the settle wrote on Checking."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)
        db.session.commit()

        (match,) = matches_of(seed_user)
        assert match.id == made.match_id
        assert match.account_id == seed_user["account"].id
        assert match.applied_by_rule is False
        members = db.session.query(StatementMatchMember).filter_by(
            match_id=match.id,
        ).all()
        (transfer,) = transfers_of(seed_user)
        assert {
            (member.bank_statement_line_id, member.transaction_entry_id)
            for member in members
        } == {
            (line.id, None),
            (None, side_record(transfer, seed_user["account"]).id),
        }
        assert len(members) == 2

    def test_the_act_records_the_TRANSFER_at_the_revision_it_left(
        self, app, db, seed_user,
    ):
        """task#5267's record, handed the revision read after the settle's flush.

        Read back after the commit: the transfer's revision now is the one
        the record holds, so nothing after the read moved it, and the settle
        is not mistaken for an edit.
        """
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)
        db.session.commit()
        db.session.expire_all()

        (creation,) = db.session.query(StatementMatchCreation).filter_by(
            match_id=made.match_id,
        ).all()
        (transfer,) = transfers_of(seed_user)
        assert (
            creation.transfer_id, creation.transaction_id,
            creation.transaction_entry_id,
        ) == (transfer.id, None, None)
        assert creation.created_version_id == transfer.version_id

    def test_the_act_records_its_DEFINITIONS_revision_beside_the_transfers(
        self, app, db, seed_user,
    ):
        """task#5699: the one-time definition's revision as the act left it, read back.

        Read after the commit, as the transfer's is: the definition's
        revision now is the one the record holds, so nothing the act wrote
        after the read moved it.
        """
        savings = a_savings(seed_user)

        made = make(seed_user, a_line(seed_user), savings)
        db.session.commit()
        db.session.expire_all()

        (creation,) = db.session.query(StatementMatchCreation).filter_by(
            match_id=made.match_id,
        ).all()
        (definition,) = definitions_of(seed_user)
        assert creation.created_definition_version_id == definition.version_id

    def test_the_receipt_value_reads_what_was_written(self, app, db, seed_user):
        """The figure is Checking's movement, signed as its bank signs it: -500.00."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)

        assert made.amount == line.amount == Decimal("-500.00")


class TestTheOtherAccountsLine:
    """Item 3: the other statement's line matches the same transfer, and makes none."""

    def test_it_MATCHES_the_transfers_other_side(self, app, db, seed_user):
        """Savings' +$500.00 two days later matches; still one transfer, re-dated as seen."""
        savings = a_savings(seed_user)
        make(seed_user, a_line(seed_user), savings)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        arrived = a_day(seed_user, 7)
        theirs = a_line(
            seed_user, account=savings, amount="500.00", posted_on=arrived,
        )

        scope = a_scope(seed_user, savings)
        statement_match.accept_match(
            a_submission(scope, lines=[theirs], transfers=[transfer]), scope,
        )
        db.session.commit()

        assert transfers_of(seed_user) == [transfer]
        assert len(definitions_of(seed_user)) == 1
        assert recorded_settle_day(side_record(transfer, savings)) == SettleDay(
            day=arrived, basis=SettledDayBasisEnum.OBSERVED,
        )
        # Checking's side keeps its own bank day.
        assert side_record(transfer, seed_user["account"]).settled_on == (
            a_day(seed_user)
        )


class TestTheBorrowedDayAgainstAStatedBalance:
    """A borrowed day on or before the other account's stated balance is inside it.

    task#5268's own question, measured: the other side borrows the line's
    day, and a balance the owner stated for the other account on a LATER day
    is the closing balance for that day, so the borrowed movement is read as
    already inside it.  Where the money really reached the other account
    after that day, the account reads short until its own line is matched and
    its side takes the bank's day.

    Savings states $1,000.00 for day 6; Checking's -$500.00 posted day 5;
    Savings' own +$500.00 posted day 7.  Read on day 8: with the borrowed day
    5 the transfer is inside day 6's $1,000.00, so Savings reads $1,000.00
    where its bank holds $1,500.00; once Savings' line is matched its side is
    day 7, after the statement, and it reads $1,000.00 + $500.00 = $1,500.00.
    """

    def test_the_other_account_reads_short_until_its_own_line_is_matched(
        self, app, db, seed_user,
    ):
        """$1,000.00 while borrowed, $1,500.00 once Savings' line is matched."""
        savings = a_savings(seed_user)
        an_assertion(
            seed_user, observed_on=a_day(seed_user, 6), balance="1000.00",
            account=savings,
        )
        make(seed_user, a_line(seed_user, posted_on=a_day(seed_user, 5)), savings)
        db.session.commit()
        read_on = a_day(seed_user, 8)

        assert balance_of(seed_user, savings, read_on) == Decimal("1000.00")

        (transfer,) = transfers_of(seed_user)
        theirs = a_line(
            seed_user, account=savings, amount="500.00",
            posted_on=a_day(seed_user, 7),
        )
        scope = a_scope(seed_user, savings)
        statement_match.accept_match(
            a_submission(scope, lines=[theirs], transfers=[transfer]), scope,
        )
        db.session.commit()

        assert balance_of(seed_user, savings, read_on) == Decimal("1500.00")
