"""A line whose suggested match its owner turned down can be something else (step#7759).

The app suggests a row at exactly the line's amount, and *No, not that one* opens every other
answer.  Until then a suggested line was refused whatever was said of it, because its money is
on the books already.

**No to one is not No to all of them**: two $50.00 purchases are written down and the bank shows
one $50.00.  Added beside both, $50.00 counts twice.  So the line is asked about every other row
at its amount too, one the app has suggested for another line included.

The check is where the money is written.  An import has nobody to say No, so it records no line
the app suggests a match for.
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import entry_service
from app.services.statement_match import (
    IncomeCreation,
    PurchaseCreation,
    as_reviewed,
    file_new_swipes,
    make_transfer_from_line,
    review_set,
    AddPass,
    MintedEnvelopes,
    TransferCreation,
    create_purchase_from_line,
    record_income_from_line,
)
from tests._events import all_events
from tests._filed_lines import an_envelope, answered, turned_down
from tests._ledger_rows import a_purchase, a_transaction
from tests._made_transfers import MOVED, a_card, a_transfer_line, transfers_of
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import create_transfer

FIFTY = Decimal("50.00")


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the lines came in."""
    return an_import(seed_user)


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """The envelope the purchases written down are in."""
    return an_envelope(seed_user)


@pytest.fixture(name="pets")
def _pets(seed_user):
    """The envelope the line really belongs in, which holds nothing."""
    return an_envelope(seed_user, name="Pets")


def _shell(seed_user, statement, ordinal=0, days_in=0):
    """$50.00 at Shell, which no purchase written down is named for."""
    return a_bank_line(
        seed_user, statement, amount="-50.00", merchant="Shell",
        posted_on=day_of(seed_user, days_in), sequence_in_group=ordinal,
        description=f"POINT OF SALE DEBIT {ordinal} (Shell)",
    )


def _written_down(seed_user, envelope, description="weekly shop"):
    """$50.00 its owner wrote down by hand."""
    return a_purchase(seed_user, envelope, amount="50.00", description=description)


def _suggested_for(seed_user, line):
    """The row the app suggests for *line*."""
    (row,) = review_set(a_scope(seed_user)).card_subject(line.id).proposal.rows
    return row


def _add(seed_user, sent):
    """Press the ADD door on *sent* exactly as it is, and commit."""
    scope = a_scope(seed_user)
    adds = AddPass.after_the_matches(scope, filed_at_import=False)
    if isinstance(sent, IncomeCreation):
        record_income_from_line(sent, adds)
    else:
        create_purchase_from_line(sent, adds, MintedEnvelopes.none_yet())
    db.session.commit()


def _amounts():
    """Every amount recorded, smallest first."""
    db.session.expire_all()
    return sorted(one.amount for one in all_events())


class TestTheOnlyRowAtItsAmount:
    """One $50.00 written down, and the line is another $50.00."""

    def test_said_no_to_it_is_added(self, seed_user, statement, groceries, pets):
        """Two purchases then, $100.00, which is what was spent."""
        _written_down(seed_user, groceries)
        line = _shell(seed_user, statement)
        db.session.commit()
        add = PurchaseCreation(line_id=line.id, transaction_id=pets.id)
        (sent,) = answered(a_scope(seed_user), add)

        with pytest.raises(ValidationError, match="the app now suggests this line is"):
            _add(seed_user, sent)
        db.session.rollback()
        _add(seed_user, turned_down(a_scope(seed_user), sent))

        assert _amounts() == [FIFTY, FIFTY]

    def test_one_that_changed_since_is_asked_about_again(
        self, seed_user, statement, groceries, pets,
    ):
        """He said No to *weekly shop*; it says *Shell, the van* now, and may be this after all."""
        logged = _written_down(seed_user, groceries)
        line = _shell(seed_user, statement)
        db.session.commit()
        scope = a_scope(seed_user)
        (sent,) = answered(scope, PurchaseCreation(line_id=line.id, transaction_id=pets.id))
        sent = turned_down(scope, sent)
        entry_service.update_entry(
            logged.ref, seed_user["user"].id, description="Shell, the van",
        )
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            _add(seed_user, sent)

        assert "the app now suggests this line is" in str(refused.value)
        assert str(refused.value).endswith(
            "Match it to that instead.  If it is not that, say No to it, then add it again."
        )
        db.session.rollback()
        assert _amounts() == [FIFTY]

    def test_no_to_one_of_two_rows_suggested_together_is_no_answer(
        self, seed_user, statement, groceries, pets,
    ):
        """$30.00 and $20.00 of one day are suggested as the $50.00.  No covers both or none."""
        for amount in ("30.00", "20.00"):
            a_purchase(
                seed_user, groceries, amount=amount, description="weekly shop",
                settled_on=day_of(seed_user),
            )
        line = _shell(seed_user, statement)
        db.session.commit()
        scope = a_scope(seed_user)
        (sent,) = answered(scope, PurchaseCreation(line_id=line.id, transaction_id=pets.id))
        sent = turned_down(scope, sent)
        assert len(sent.separate_from) == 2

        for row in sent.separate_from:
            with pytest.raises(ValidationError, match="the app now suggests this line is"):
                _add(seed_user, replace(sent, separate_from=frozenset({row})))
            db.session.rollback()
        _add(seed_user, sent)

        assert _amounts() == [Decimal("20.00"), Decimal("30.00"), FIFTY]


class TestAnotherRowAtItsAmount:
    """Two $50.00 written down.  The line is one of them, or neither."""

    def _refused_over_the_other(self, seed_user, line, pets):
        """Say No to the suggestion alone, and return the ADD and the refusal's words."""
        add = turned_down(
            a_scope(seed_user), PurchaseCreation(line_id=line.id, transaction_id=pets.id),
        )
        (sent,) = answered(a_scope(seed_user), add)
        # The day the page showed, and the suggestion's row alone.
        alone = replace(add, reviewed_line=sent.reviewed_line)
        with pytest.raises(ValidationError) as refused:
            _add(seed_user, alone)
        db.session.rollback()
        return alone, str(refused.value)

    def test_one_no_line_is_suggested_for_is_asked_about(
        self, seed_user, statement, groceries, pets,
    ):
        """Neither is named for Shell and the line goes in Pets, so only the amount finds it."""
        both = {_written_down(seed_user, groceries, name).ref for name in ("first", "second")}
        line = _shell(seed_user, statement)
        db.session.commit()
        suggested = _suggested_for(seed_user, line)

        alone, said = self._refused_over_the_other(seed_user, line, pets)

        assert "it could be the $50.00 item you already have" in said
        assert _amounts() == [FIFTY, FIFTY]
        held = review_set(a_scope(seed_user)).held_if_added(alone)
        assert {row.row_id for row in held.rows} == both - {suggested.row_id}

        _add(seed_user, replace(alone, separate_from=alone.separate_from | {
            as_reviewed(row) for row in held.rows
        }))
        assert _amounts() == [FIFTY, FIFTY, FIFTY]

    def test_one_suggested_for_another_line_is_asked_about_and_can_be_matched(
        self, seed_user, statement, groceries, pets,
    ):
        """Two lines and two rows, paired the wrong way round for all the app knows."""
        for name in ("first", "second"):
            _written_down(seed_user, groceries, name)
        line, other = (_shell(seed_user, statement, ordinal) for ordinal in (0, 1))
        db.session.commit()
        theirs = _suggested_for(seed_user, other)

        alone, said = self._refused_over_the_other(seed_user, line, pets)

        assert "it could be the $50.00 item you already have" in said
        review = review_set(a_scope(seed_user))
        held = review.held_if_added(alone)
        assert [row.row_id for row in held.rows] == [theirs.row_id]
        assert held.suggested_for(held.rows[0]).line_id == other.id
        assert theirs in review.held_rows.offered_to(review.card_subject(line.id).line)

    def test_a_line_with_no_suggestion_is_not_asked_about_it(
        self, seed_user, statement, groceries, pets,
    ):
        """One $50.00 written down and two lines: the other line's suggestion is its own."""
        _written_down(seed_user, groceries)
        lines = [_shell(seed_user, statement, ordinal) for ordinal in (0, 1)]
        review = review_set(a_scope(seed_user))
        (without,) = [
            line for line in lines if review.card_subject(line.id).proposal is None
        ]

        (sent,) = answered(
            a_scope(seed_user), PurchaseCreation(line_id=without.id, transaction_id=pets.id),
        )

        assert not sent.separate_from
        _add(seed_user, sent)
        assert _amounts() == [FIFTY, FIFTY]


class TestTheOtherDoors:
    """Money coming in, a transfer, and the import."""

    def test_a_deposit(self, seed_user, statement):
        """$2,400.00 planned and $2,400.00 paid in, which he says is another."""
        a_transaction(seed_user, name="Salary", amount="2400.00", income=True)
        line = a_bank_line(
            seed_user, statement, amount="2400.00", merchant="Some Employer",
            posted_on=day_of(seed_user),
        )
        db.session.commit()
        (sent,) = answered(a_scope(seed_user), IncomeCreation(line_id=line.id))

        with pytest.raises(ValidationError, match="the app now suggests this line is Salary"):
            _add(seed_user, sent)
        db.session.rollback()
        _add(seed_user, turned_down(a_scope(seed_user), sent))

        assert _amounts() == [Decimal("2400.00")]

    def test_a_transfer(self, seed_user):
        """$500.00 to the card is planned, and a $500.00 bill.  No to one asks about the other."""
        card = a_card(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
            amount=MOVED, due_date=day_of(seed_user, 5),
        )
        a_transaction(seed_user, name="Boat", amount=str(MOVED))
        line = a_transfer_line(seed_user)
        db.session.commit()
        scope = a_scope(seed_user)
        no = turned_down(scope, TransferCreation(line_id=line.id, other_account_id=card.id))

        with pytest.raises(
            ValidationError, match="it could be the \\$500.00 item you already have",
        ):
            make_transfer_from_line(no, scope, review_set(scope))
        db.session.rollback()

        scope = a_scope(seed_user)
        review = review_set(scope)
        (other,) = review.held_rows.at_exactly(review.card_subject(line.id).line)
        made = make_transfer_from_line(
            replace(no, separate_from=no.separate_from | {as_reviewed(other.row)}),
            scope, review,
        )
        assert made.amount == -MOVED
        assert len(transfers_of(seed_user)) == 2

    def test_an_import_files_no_line_with_a_suggestion(self, seed_user, statement, groceries):
        """Shell goes in Groceries by his rule, and the $50.00 there may be this one."""
        _written_down(seed_user, groceries)
        a_rule(seed_user, "Shell", template_id=groceries.template_id)
        line = _shell(seed_user, statement)
        db.session.commit()
        review = review_set(a_scope(seed_user))
        assert not review.creatable
        assert [
            one.line.line_id for one in review.if_turned_down.creatable
        ] == [line.id]

        filing = file_new_swipes(a_scope(seed_user), statement.id)

        assert not filing.outcome.applied
        assert _amounts() == [FIFTY]
