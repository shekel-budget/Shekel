"""Done: the lines that have an answer, newest first, and where each went.

The Decision of 2026-12-31: what was answered since the last import, with the rest on asking,
and matches and skipped lines in one list by when they were answered.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.statement_match import (
    IncomeCreation,
    NewEnvelope,
    PurchaseCreation,
    file_new_swipes,
    skip_line,
)
from app.services.statement_match._done import Listed, done_lines, done_on
from tests._card_items import CASH_BACK_ITEM_NAME
from tests._empty import EMPTY_TUPLE
from tests._events import Plan, made_by, match_on, matched, unmatched
from tests._filed_lines import add_income, add_purchase, an_envelope
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_card, a_transfer_line, make_transfer
from tests._plans import a_plan
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import capture_sql_statements


def _in(**how_long):
    """The moment that long from now, by the clock the test's records are stamped with."""
    return datetime.now(timezone.utc) + timedelta(**how_long)


@pytest.fixture(name="statement")
def _statement(seed_user):
    """An import an hour ago, so what the test answers is answered since it."""
    return an_import(seed_user, created_at=_in(hours=-1))


def _line(seed_user, statement, merchant, amount, **more):
    """One bank line at *merchant*."""
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT ({merchant})", **more,
    )


def _done(seed_user, **more):
    """What the page's Done holds for Checking."""
    db.session.commit()
    return done_lines(seed_user["user"].id, seed_user["account"].id, **more)


def _where(seed_user):
    """Where the one answered line went."""
    (line,) = _done(seed_user).lines
    return line.where


class TestWhereALineWent:
    """Beside the bank's own name for the store."""

    def test_a_purchase_he_wrote_down_is_in_its_envelope(self, seed_user, statement):
        """His own name for it is not said: the envelope is where it went."""
        logged = a_purchase(seed_user, an_envelope(seed_user), amount="50.00")
        matched(_line(seed_user, statement, "Kroger", "-50.00"), logged)

        assert _where(seed_user) == "Groceries"

    def test_a_purchase_his_answer_made_is_in_its_envelope(self, seed_user, statement):
        """He pressed Groceries."""
        groceries = an_envelope(seed_user)
        line = _line(seed_user, statement, "Kroger", "-50.00")
        add_purchase(seed_user, PurchaseCreation(line_id=line.id, transaction_id=groceries.id))

        assert _where(seed_user) == "Groceries"

    def test_a_bill_is_said_by_its_name(self, seed_user, statement):
        """The bank says Duke Energy; he calls it Electricity."""
        bill = a_plan(seed_user, "Electricity", "180.00")
        matched(_line(seed_user, statement, "Duke Energy", "-180.00"), bill)

        assert _where(seed_user) == "Electricity"

    def test_several_items_are_each_named(self, seed_user, statement):
        """One line that is two bills."""
        bills = [a_plan(seed_user, "Water", "30.00"), a_plan(seed_user, "Trash", "20.00")]
        matched(_line(seed_user, statement, "Town of Garner", "-50.00"), *bills)

        assert _where(seed_user) == "Water and Trash"

    @pytest.mark.parametrize("category, said", [
        ("Salary", "Income: Salary"), (None, "money in"),
    ])
    def test_income_his_answer_made_is_said_by_its_category(
        self, seed_user, statement, category, said,
    ):
        """The row is named for the bank's words, which the line says already."""
        line = _line(seed_user, statement, "Interest Paid", "1.25")
        if category is not None:
            a_rule(
                seed_user, "Interest Paid",
                income_category_id=seed_user["categories"][category].id,
            )
        db.session.commit()
        add_income(seed_user, IncomeCreation(line_id=line.id))

        assert _where(seed_user) == said

    def test_a_transfer_his_answer_made(self, seed_user):
        """He pressed Transfer and picked the card."""
        card = a_card(seed_user)
        line = a_transfer_line(seed_user)
        make_transfer(seed_user, line, card)
        db.session.commit()

        (done,) = done_on(seed_user["user"].id, seed_user["account"].id, [line.id])

        assert done.where == f"Transfer to {card.name}"

    def test_a_line_he_put_aside_went_nowhere(self, seed_user, statement):
        """Its Undo ends the skip and not a match."""
        line = _line(seed_user, statement, "Kroger", "-50.00")
        skipped = skip_line(line.id, seed_user["user"].id, seed_user["account"].id)

        (done,) = _done(seed_user).lines

        assert (done.where, done.is_skip, done.act_id) == (None, True, skipped.skip_id)


class TestWhoAnswered:
    """What an import recorded with no press says why it did."""

    def test_an_import_did_by_a_rule_of_his(self, seed_user, statement):
        """The rule put Kroger in Groceries with no press; he pressed nothing."""
        a_rule(seed_user, "Kroger", template_id=an_envelope(seed_user).template_id)
        _line(seed_user, statement, "Kroger", "-41.10")
        db.session.commit()
        file_new_swipes(a_scope(seed_user), statement.id)

        (done,) = _done(seed_user).lines

        assert (done.where, done.unpressed) == ("Groceries", "by your rule")

    def test_an_import_did_of_a_deposit_by_a_rule_of_his(self, seed_user, statement):
        """Its rule recorded the $3.20 itself: nothing of his was there to match."""
        salary = seed_user["categories"]["Salary"]
        a_rule(seed_user, "Interest Paid", income_category_id=salary.id)
        _line(seed_user, statement, "Interest Paid", "3.20")
        db.session.commit()
        file_new_swipes(a_scope(seed_user), statement.id)

        (done,) = _done(seed_user).lines

        assert (done.where, done.unpressed) == (salary.display_name, "by your rule")

    def test_an_import_did_since_it_is_a_cards_cash_back(self, seed_user):
        """No rule can be about cash back, so none of his is named (ruling#5726).

        An Amazon rule files the other line of the same file, and says it did.
        """
        card = a_card(seed_user)
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        a_rule(seed_user, "Amazon", account=card, template_id=an_envelope(seed_user).template_id)
        for merchant, amount in (("CASH BACK", "25.00"), ("Amazon", "-40.00")):
            a_bank_line(seed_user, statement, amount=amount, merchant=merchant)
        db.session.commit()
        file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()

        done = done_lines(seed_user["user"].id, card.id)

        assert {one.line.merchant_label: (one.where, one.unpressed) for one in done.lines} == {
            "CASH BACK": (CASH_BACK_ITEM_NAME, "added at import"),
            "Amazon": ("Groceries", "by your rule"),
        }

    def test_an_import_did_by_matching_it(self, seed_user, statement):
        """Kroger's $50.00 was written down already, and its rule files the other $41.10."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Kroger", template_id=groceries.template_id)
        a_purchase(seed_user, groceries, amount="50.00", description="Kroger")
        for place, amount in enumerate(("-50.00", "-41.10")):
            _line(seed_user, statement, "Kroger", amount, sequence_in_group=place)
        db.session.commit()
        file_new_swipes(a_scope(seed_user), statement.id)

        done = _done(seed_user)

        assert {one.line.amount: (one.where, one.unpressed) for one in done.lines} == {
            Decimal("-50.00"): ("Groceries", "matched at import"),
            Decimal("-41.10"): ("Groceries", "by your rule"),
        }
        assert done.themselves_count == 1

    def test_it_still_did_once_that_match_holds_the_transfer(self, seed_user):
        """He makes a $500.00 transfer from Checking's line, and the card's import matches it.

        Undoing his leaves the transfer with the card's line (ruling#5259), which an import
        matched and no rule filed.
        """
        card = a_card(seed_user)
        his = a_transfer_line(seed_user)
        make_transfer(seed_user, his, card)
        on_the_card = a_transfer_line(seed_user, account=card, amount="500.00")
        db.session.commit()
        file_new_swipes(a_scope(seed_user, card), on_the_card.sightings[0].import_id)
        db.session.commit()
        assert made_by(on_the_card.id) == EMPTY_TUPLE

        unmatched(match_on(his.id))
        db.session.commit()

        (kept,) = made_by(on_the_card.id)
        (done,) = done_lines(seed_user["user"].id, card.id).lines
        assert kept.what.is_transfer
        assert done.unpressed == "matched at import"

    def test_it_still_did_once_that_match_holds_the_envelope(
        self, seed_user, statement,
    ):
        """His press puts $30.00 in a new envelope, where he then writes $20.00 down himself.

        The next import matches the $20.00.  Undoing his press leaves the envelope with that
        line (step#7253), which no rule filed.
        """
        his = _line(seed_user, statement, "Lowes", "-30.00")
        add_purchase(seed_user, PurchaseCreation(
            line_id=his.id, new_envelope=NewEnvelope(
                name="Garden", category_id=seed_user["categories"]["Groceries"].id,
            ),
        ))
        (made,) = [one.what for one in made_by(his.id) if isinstance(one.what, Plan)]
        a_purchase(
            seed_user, db.session.get(Transaction, made.id), amount="20.00",
            description="Seeds",
        )
        newer = an_import(seed_user)
        seeds = _line(seed_user, newer, "Seeds", "-20.00", sequence_in_group=1)
        db.session.commit()
        file_new_swipes(a_scope(seed_user), newer.id)
        db.session.commit()
        assert made_by(seeds.id) == EMPTY_TUPLE

        unmatched(match_on(his.id))

        (kept,) = made_by(seeds.id)
        (done,) = _done(seed_user).lines
        assert kept.what == made
        assert (done.where, done.unpressed) == ("Garden", "matched at import")

    def test_he_did_of_a_cards_cash_back(self, seed_user):
        """The same line, added by his press."""
        card = a_card(seed_user)
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="25.00", merchant="CASH BACK",
        )
        db.session.commit()
        add_income(seed_user, IncomeCreation(line_id=line.id), account=card)
        db.session.commit()

        (done,) = done_lines(seed_user["user"].id, card.id).lines

        assert (done.where, done.unpressed) == (CASH_BACK_ITEM_NAME, None)

    def test_he_did(self, seed_user, statement):
        """The same line, matched by a press."""
        bill = a_plan(seed_user, "Electricity", "180.00")
        matched(_line(seed_user, statement, "Duke Energy", "-180.00"), bill)

        (done,) = _done(seed_user).lines

        assert done.unpressed is None


class TestSinceTheLastImport:
    """What he may still want to take back."""

    def _three_answers(self, seed_user, statement):
        """A match, a skip and a match, each its own press, and their lines in that order."""
        lines = [
            _line(seed_user, statement, "Duke Energy", "-180.00"),
            _line(seed_user, statement, "Kroger", "-50.00", sequence_in_group=1),
            _line(seed_user, statement, "City Water", "-60.00", sequence_in_group=2),
        ]
        power, water = (
            a_plan(seed_user, "Electricity", "180.00"), a_plan(seed_user, "Water", "60.00"),
        )
        db.session.commit()
        matched(lines[0], power)
        db.session.commit()
        skip_line(lines[1].id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()
        matched(lines[2], water)
        db.session.commit()
        return [line.id for line in lines]

    def test_is_one_list_newest_answer_first(self, seed_user, statement):
        """Whatever kind each answer was, and however the bank dates them."""
        first, second, third = self._three_answers(seed_user, statement)

        done = _done(seed_user)

        assert [one.line.line_id for one in done.lines] == [third, second, first]
        assert done.left_out_count == 0

    def test_leaves_out_what_was_answered_before_it_and_counts_it(self, seed_user, statement):
        """Another file comes in tomorrow: Done starts again, and three are one press away."""
        lines = self._three_answers(seed_user, statement)
        an_import(seed_user, created_at=_in(days=1))

        done = _done(seed_user)

        assert (done.lines, done.left_out_count) == (EMPTY_TUPLE, 3)
        everything = _done(seed_user, listed=Listed.EVERYTHING)
        assert [one.line.line_id for one in everything.lines] == lines[::-1]
        assert everything.left_out_count == 0

    def test_another_accounts_import_changes_nothing(self, seed_user, statement):
        """The card's file is not Checking's."""
        self._three_answers(seed_user, statement)
        an_import(seed_user, a_card(seed_user), created_at=_in(days=1))

        assert len(_done(seed_user).lines) == 3


def test_twelve_lines_cost_what_two_do(seed_user, statement):
    """No statement for each line.

    A page lists everything answered since the import, which can be a hundred lines.
    """
    groceries = an_envelope(seed_user)

    def answer(how_many, start):
        """Match that many $1-and-something purchases, each to its own line."""
        for number in range(start, start + how_many):
            figure = Decimal("1.00") + Decimal(number)
            matched(
                _line(
                    seed_user, statement, "Kroger", f"-{figure}", sequence_in_group=number,
                ),
                a_purchase(seed_user, groceries, amount=str(figure)),
            )
        db.session.commit()
        db.session.expire_all()

    answer(2, 0)
    two = capture_sql_statements(lambda: _done(seed_user))
    answer(10, 2)
    twelve = capture_sql_statements(lambda: _done(seed_user))

    assert len(twelve) == len(two)


def test_a_press_asks_only_its_own_lines_and_only_his(seed_user, seed_second_user, statement):
    """What a press's own answer asks.

    Another owner asking for the same lines is told nothing.
    """
    bill = a_plan(seed_user, "Electricity", "180.00")
    asked = _line(seed_user, statement, "Duke Energy", "-180.00")
    other = _line(seed_user, statement, "Kroger", "-50.00", sequence_in_group=1)
    matched(asked, bill)
    skip_line(other.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    his = done_on(seed_user["user"].id, seed_user["account"].id, [asked.id])
    theirs = done_on(
        seed_second_user["user"].id, seed_user["account"].id, [asked.id, other.id],
    )

    assert [one.line.line_id for one in his] == [asked.id]
    assert theirs == EMPTY_TUPLE
