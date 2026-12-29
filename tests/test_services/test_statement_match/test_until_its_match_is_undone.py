"""Nothing a bank line is matched to leaves the books until its match is undone.

**ruling#563**, **ruling#7558** (step#7253): the row delete, a purchase's X and a
transfer's delete each refuse, "undo the match first", and go through once it is.
Until that step the delete went through and took the match with it (developer
ruling 2026-08-25, plan step **bank_import:X-gb**), which left the bank line
unexplained again.

It lives in this package's test folder because every fixture it needs -- an
account, an import, a line, an accepted act -- is the statement helpers', and the
subject under test is what a match keeps in place.  The transfer's delete is
``test_the_transfer_arm_refuses_before_it_writes``'s, and the payment's undo,
its $0.00 and its account ``test_cc5_4a3_movement_removal``'s.

A door that does not call the one writer cannot empty a match either: the
movement's keys refuse the delete, which
:class:`TestTheInvariantHoldsThroughADoorThatDoesNotCallTheRule` grades.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.exceptions import MatchedToABankLine, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, statement_match, transaction_service
from tests._events import Plan, event, events_of, match_on, matches, payment_of, undone_by
from tests._explained import lines_explained_on
from tests._filed_lines import a_purchase_in_a_minted_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import typed


def _submit(seed_user, lines=(), transactions=(), entries=()):
    """Accept a match naming exactly these subjects."""
    scope = a_scope(seed_user)
    return statement_match.accept_match(
        a_submission(
            scope, lines=lines, transactions=transactions, entries=entries,
        ),
        scope,
    )


def _matched_line_ids(seed_user):
    """Return the bank lines this account still counts as explained."""
    return lines_explained_on(seed_user["account"].id)


def _undo_the_match_on(seed_user, line):
    """Press Undo on the match of *line*."""
    statement_match.release_match(
        undone_by(match_on(line.id)), seed_user["user"].id, seed_user["account"].id,
    )
    db.session.commit()


def _delete(seed_user, txn, purchases_named=frozenset()):
    """Delete *txn* by the verb every delete door shares, its dialog naming those purchases."""
    outcome = transaction_service.delete_transaction(
        txn, seed_user["user"].id, purchases_named=frozenset(purchases_named),
    )
    db.session.flush()
    return outcome


class TestEveryDoorThatRemovesAnItemWaitsForItsMatch:
    """Refused with everything as it was; once the match is undone, it goes."""

    @staticmethod
    def _matched_row(seed_user, **kwargs):
        """Return an accepted (line, transaction) pair on this account."""
        line = a_bank_line(seed_user, an_import(seed_user), amount="-178.32")
        txn = a_transaction(seed_user, name="Geico", amount="178.32", **kwargs)
        _submit(seed_user, lines=[line], transactions=[txn])
        db.session.commit()
        return line, txn

    @pytest.mark.parametrize("repeats", [False, True])
    def test_a_bill(self, seed_user, repeats):
        """A one-off, and one month of a repeating bill, which its item remembers as deleted.

        A month goes with everything it held exactly as a one-off does (ruling **R-CC75**).
        """
        line, txn = self._matched_row(seed_user, **({} if repeats else {"template": False}))
        row_id = txn.id
        before = payment_of(txn)

        with pytest.raises(MatchedToABankLine, match="undo the match first"):
            _delete(seed_user, txn)
        db.session.rollback()
        assert payment_of(txn) == before
        assert line.id in _matched_line_ids(seed_user)

        _undo_the_match_on(seed_user, line)
        outcome = _delete(seed_user, txn)

        assert outcome.is_remembered is repeats
        assert db.session.get(Transaction, row_id) is None
        assert not events_of(Plan(row_id)), "nothing it held is left"

    def test_a_purchase(self, seed_user):
        """Its own match alone keeps it: the purchase beside it is in another."""
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00", purchased_on=day,
        )
        kept = a_purchase(
            seed_user, envelope, amount="10.00", purchased_on=day,
        )
        purchase_line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=day,
        )
        kept_line = a_bank_line(
            seed_user, statement, amount="-10.00", posted_on=day,
        )
        _submit(seed_user, lines=[purchase_line], entries=[purchase])
        _submit(seed_user, lines=[kept_line], entries=[kept])
        db.session.commit()

        with pytest.raises(MatchedToABankLine, match="undo the match first"):
            entry_service.delete_entry(purchase.ref, seed_user["user"].id)
        db.session.rollback()
        assert event(purchase.ref) is not None
        assert _matched_line_ids(seed_user) == {purchase_line.id, kept_line.id}

        _undo_the_match_on(seed_user, purchase_line)
        entry_service.delete_entry(purchase.ref, seed_user["user"].id)
        db.session.flush()

        assert event(purchase.ref) is None
        assert _matched_line_ids(seed_user) == {kept_line.id}, (
            "the sibling purchase still explains its own line"
        )

    def test_an_envelope_whose_purchases_are_matched(self, seed_user):
        """Its two purchases are the whole line, and the envelope would take them with it."""
        day = seed_user["bootstrap_period"].start_date
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchases = [
            a_purchase(seed_user, envelope, amount=amount, settled_on=day)
            for amount in ("30.00", "20.00")
        ]
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-50.00", posted_on=day,
        )
        _submit(seed_user, lines=[line], entries=purchases)
        db.session.commit()
        named = {one.ref for one in purchases}

        with pytest.raises(MatchedToABankLine, match="undo the match first"):
            _delete(seed_user, envelope, named)
        db.session.rollback()
        assert match_on(line.id).event_refs == named

        _undo_the_match_on(seed_user, line)
        _delete(seed_user, envelope, named)

        assert [event(ref) for ref in named] == [None, None]


class TestOneOfSeveralOnALine:
    """A line several rows explain together holds each of them (ruling#563)."""

    @staticmethod
    def _group_of_three(seed_user):
        """Accept one line against three rows and return them."""
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        line = a_bank_line(
            seed_user, statement, amount="-300.00", posted_on=day,
        )
        rows = [
            a_transaction(
                seed_user, name=f"Row {n}", amount="100.00", template=False,
            )
            for n in range(3)
        ]
        _submit(seed_user, lines=[line], transactions=rows)
        return line, rows

    def test_one_row_of_a_group_is_not_deleted_from_under_it(self, seed_user):
        """$300.00 for three $100.00 rows: the other two alone are not the line (ruling#563)."""
        line, rows = self._group_of_three(seed_user)
        db.session.commit()
        refs = {payment_of(row).ref for row in rows}

        with pytest.raises(MatchedToABankLine, match="undo the match first"):
            _delete(seed_user, rows[0])
        db.session.rollback()

        assert match_on(line.id).event_refs == refs

    def test_once_the_match_is_undone_each_row_goes(self, seed_user):
        """What the refusal asks for: the line is free, and a row is deleted as any other."""
        line, rows = self._group_of_three(seed_user)
        db.session.commit()
        _undo_the_match_on(seed_user, line)

        _delete(seed_user, rows[0])

        assert [db.session.get(Transaction, row.id) for row in rows] == [None, *rows[1:]]
        assert line.id not in _matched_line_ids(seed_user)


class TestTheInvariantHoldsThroughADoorThatDoesNotCallTheRule:
    """The KEYS, not the call sites, are what make this true.

    Measured by an adversarial review 2026-08-25: ``hard_delete_template``
    removes a template's non-settled rows in ONE bulk statement, from a shipped
    button, and a matched PURCHASE settles the purchase rather than its parent
    -- so the envelope stays Projected, falls in scope, and the act it leaves
    behind used to go on claiming its bank line forever.  A read-time predicate
    (``act_still_names_a_row``) stopped counting that line until plan step
    ``credit_card:CC-5-4a-4``; since then the row's key to its movements is NO
    ACTION (ruling **R-CC54**), so the bulk statement cannot empty the act at
    all.  Re-expressed from the predicate's control under rule 5,
    developer-confirmed 2026-09-23.
    """

    def test_a_bulk_delete_is_refused_and_the_line_stays_explained(self, seed_user):
        """No door asked the one writer, and the database refuses the delete."""
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00", purchased_on=day,
        )
        line = a_bank_line(
            seed_user, statement, amount="-25.00", posted_on=day,
        )
        _submit(seed_user, lines=[line], entries=[purchase])
        assert line.id in _matched_line_ids(seed_user)

        # Committed first, so the rollback below undoes the refused
        # statement and nothing the fixture built.
        db.session.commit()
        purchase_id = purchase.ref

        # The template door's own statement, verbatim in shape.
        with pytest.raises(IntegrityError) as refused:
            db.session.query(Transaction).filter(
                Transaction.id == envelope.id,
            ).delete(synchronize_session="fetch")
            db.session.flush()
        db.session.rollback()

        assert "fk_transaction_entries_transaction_id" in str(refused.value)
        assert event(purchase_id) is not None
        assert line.id in _matched_line_ids(seed_user), (
            "the act still names its purchase, so the line stays explained"
        )
        assert len(matches()) == 1


class TestAnUndoRemovesWhatItsMatchMade:
    """The undo reaches the shared delete verb after its match is gone.

    :func:`release_match` deletes and FLUSHES the match before removing the rows
    it created, and a record is in one match at most, so the verb it calls has
    nothing to refuse.  The match below CREATES a container, so the removal runs.
    """

    def test_a_release_that_removes_a_row_reaches_the_shared_verb(self, seed_user):
        """The act minted an envelope, so releasing it takes that row back."""
        line, created = a_purchase_in_a_minted_envelope(seed_user)

        released = statement_match.release_match(
            created.match_id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()

        assert released.removed, (
            "the purchase it created goes; this is the path _remove runs on"
        )
        assert db.session.get(Transaction, created.transaction_id) is None, (
            "the emptied container it minted goes with it"
        )
        assert not matches()
        assert line.id not in _matched_line_ids(seed_user)

    def test_a_purchase_another_act_matched_keeps_the_container_and_that_act(self, seed_user):
        """Ledger row CC-359, measured (plan step ``credit_card:CC-5-4a-3``).

        The act mints an envelope and records its -$25.00 purchase in it; the
        owner then adds a $7.00 purchase to that envelope by hand, and a
        second act matches it to its own -$7.00 line.  Releasing the FIRST act
        takes back its own purchase and nothing else: the envelope still holds
        the hand purchase, so it is not removed and the shared delete verb -- which takes every
        movement
        of a row it removes off the books -- never reaches the second act.
        **The revision is not what holds it**: adding a purchase underneath
        does not move the envelope's ``version_id``, asserted below as the
        measurement the release docstring states.
        """
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        line, created = a_purchase_in_a_minted_envelope(
            seed_user, statement=statement,
        )
        envelope = db.session.get(Transaction, created.transaction_id)
        version_before = envelope.version_id
        hand = event(entry_service.create_entry(
            envelope.id, seed_user["user"].id, entry_service.EntryDetails(
                figure=typed(Decimal("7.00")), description="Hand purchase",
                purchased_on=day,
            ),
        ).side.id)
        db.session.flush()
        assert envelope.version_id == version_before
        second_line = a_bank_line(
            seed_user, statement, amount="-7.00", posted_on=day,
        )
        _submit(seed_user, lines=[second_line], entries=[hand])

        released = statement_match.release_match(
            created.match_id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()

        assert match_on(second_line.id) is not None, (
            "releasing one act took another with it"
        )
        assert len(released.removed) == 1
        assert len(released.stays) == 1
        assert event(created.entry_id) is None
        assert db.session.get(Transaction, envelope.id) is not None
        assert event(hand.ref) is not None
        matched = _matched_line_ids(seed_user)
        assert second_line.id in matched
        assert line.id not in matched

    def test_a_release_removes_exactly_its_own_act(self, seed_user):
        """A second act on the same account is untouched by the first's undo."""
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        first_line = a_bank_line(
            seed_user, statement, amount="-178.32", posted_on=day,
        )
        second_line = a_bank_line(
            seed_user, statement, amount="-95.00", posted_on=day,
        )
        first = a_transaction(seed_user, name="Geico", amount="178.32")
        second = a_transaction(seed_user, name="Water", amount="95.00")
        accepted = _submit(
            seed_user, lines=[first_line], transactions=[first],
        )
        _submit(seed_user, lines=[second_line], transactions=[second])

        statement_match.release_match(
            accepted.match_id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()

        matched = _matched_line_ids(seed_user)
        assert first_line.id not in matched
        assert second_line.id in matched
        assert db.session.get(Transaction, first.id) is not None, (
            "a release takes back what the act CREATED, and it created nothing"
        )


def test_a_row_that_refuses_its_own_delete_says_its_own_reason(seed_user):
    """A row ``deletion_refusal`` refuses says its own reason, matched or not.

    The card draws that sentence where the button would stand and says nothing of the
    match, so undoing it must not be what a press asks for.  The row is a one-off's last,
    whose definition a standing merchant rule files spending into (plan step
    ``balance:X-bi-7b``, ruling **R-BAL23**).  The row and its match stay as they were.
    """
    statement = an_import(seed_user)
    row = a_transaction(
        seed_user, name="Rogue Equipment", amount="200.00", template=False,
    )
    a_rule(seed_user, "Rogue Equipment", template_id=row.template_id)
    line = a_bank_line(seed_user, statement, amount="-200.00")
    _submit(seed_user, lines=[line], transactions=[row])

    with pytest.raises(ValidationError, match="bank spending goes"):
        _delete(seed_user, row)

    assert line.id in _matched_line_ids(seed_user)
    assert db.session.get(Transaction, row.id) is not None
    assert row.is_deleted is False
