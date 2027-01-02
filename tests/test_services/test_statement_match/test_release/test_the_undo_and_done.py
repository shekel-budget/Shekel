"""What the undo names, and that neither the undo of an import nor the lists of what was answered
cost more for each act on the account.
"""

from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import statement_match, status_seam, transaction_service
from app.services.statement_match import (
    Afterwards,
    accept_match,
    file_new_swipes,
    import_filed_acts,
)
from app.services.statement_match._acts import acts_where, shares_named
from app.services.statement_match._done import Listed, done_lines
from app.services.statement_match._undo_plan import undo_plan

from tests._events import event, match_on, payment_of
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    create_settled_transfer,
    leftover_answer_for,
    matches_hydrated,
)
from tests._undo_outcomes import a_match_that_may_not_be_undone, outcomes

from ._helpers import _record, _a_new_envelope, _release, _a_swipe, _a_submission


def _statements_issued(read):
    """Return how many statements *read* sends, over a session holding nothing loaded."""
    db.session.flush()
    db.session.expire_all()
    _answer, statements = capture_sql_statements(read)
    return len(statements)


class TestWhatTheUndoNames:
    """What the door says it did, which the question before it and its receipt are written from."""

    def test_a_refused_undo_names_the_refusal_and_nothing_else(self, seed_user, seed_periods):
        """The press says which bill may not be unpaid and why, and writes nothing."""
        account, line, bill, act = a_match_that_may_not_be_undone(seed_user, seed_periods)
        refusal = (
            f'Undoing the match of "{bill.name}" would leave it unpaid, and that is refused.  '
            f"{status_seam.undo_refusal(bill)}"
        )

        with pytest.raises(ValidationError) as caught:
            statement_match.release_match(act.match_id, seed_user["user"].id, account.id)
        db.session.commit()

        assert str(caught.value) == refusal
        assert match_on(line.id).event_refs == {payment_of(bill).ref}

    def test_an_envelope_it_made_that_holds_a_payment_stays(self, seed_user):
        """The match made the envelope and its $57.96 purchase; $20.00 is since paid beside it.

        The undo takes back the purchase and keeps the envelope with its $20.00, which is no
        doing of the match's.  It looked for other purchases alone while nothing could stand
        beside one (ruling **R-BAL78**, from which a Decision on step#6239 departs), and would
        have been refused halfway, by the delete that reads what its page named.

        No door records that payment: an envelope closes on its purchases, and a save that
        would make a bill of one holding some is refused (step#6530).  So the seam does, on
        the envelope made a bill past the doors.
        """
        line = _a_swipe(seed_user)
        created = _record(
            seed_user, line, new_envelope=_a_new_envelope(seed_user),
        )
        db.session.flush()
        envelope = db.session.get(Transaction, created.transaction_id)
        transaction_service.settle_transaction(envelope)
        db.session.flush()
        # The flag lives on the DEFINITION since the container is a placed row of one
        # (balance:X-bi-7b).
        envelope.template.leftover_answer_id = leftover_answer_for()
        db.session.flush()
        transaction_service.apply_requested_status(
            envelope, envelope.status_id,
            stated=transaction_service.StatedRecord(figure=Decimal("20.00")),
        )
        db.session.flush()
        assert payment_of(envelope).amount == Decimal("20.00")

        released = _release(seed_user, created.match_id)
        db.session.flush()

        assert [item.purchase_id for item in released.removed] == [created.entry_id]
        assert event(created.entry_id) is None
        kept = db.session.get(Transaction, created.transaction_id)
        assert payment_of(kept).amount == Decimal("20.00")

    def test_a_match_that_created_nothing_removes_nothing(self, seed_user):
        """A match of a bill that was there takes back no row: it says the bill was paid."""
        statement = an_import(seed_user)
        line = a_bank_line(seed_user, statement)
        txn = a_transaction(seed_user, amount="180.00")
        act = statement_match.accept_match(
            _a_submission(seed_user, line, txn), a_scope(seed_user), filed_at_import=False,
        )
        db.session.flush()

        released = _release(seed_user, act.match_id)

        assert outcomes(released) == {
            Afterwards.UNPAID: [(txn.name, Decimal("-180.00"))],
        }


class TestTheUndoOfAnImportIsWorkedOutInOneFold:
    """Deleting an import plans every act on its lines; it may not do it one row at a time.

    A first form was measured at **478 queries and 0.458 s** on the
    developer's own 230-act account carrying 235 creations, against 5 queries
    before the step -- because it reached each subject with
    ``session.get``, which is right for the DOOR and wrong for a fold.

    **The remedy was a bulk WARM whose result had to be HELD**, SQLAlchemy's
    identity map keeping weak references -- so a warm nothing pointed at was
    collected before the fold reached it and the per-row queries came straight
    back.  Plan step ``bank_import:X-gf-2`` deleted both halves of that
    discipline: every subject arrives on its creation through
    ``_acts._WHOLE_ACT``, so it is loaded with the act and held by the act.
    A caller can no longer forget either step, because there is no step.
    Found by adversarial security review 2026-08-24.
    """

    @staticmethod
    def _statements_for(seed_user, count, base=0):
        """Return how many SQL statements folding the account's acts costs.

        Args:
            seed_user: The seeded user bundle.
            count: How many further acts to record before folding.
            base: Where this batch's line ordinals start, so two calls in one
                test do not collide on ``uq_bank_statement_lines_identity``.

        Returns:
            The statement count for one fold over every act on the account.
        """
        for index in range(base, base + count):
            _record(
                seed_user,
                _a_swipe(seed_user, sequence=index, amount="-10.00"),
                new_envelope=_a_new_envelope(seed_user, name=f"M{index}"),
            )

        def planned():
            acts = acts_where(seed_user["user"].id, seed_user["account"].id)
            return undo_plan(acts, shares_named(acts))

        return _statements_issued(planned)

    def test_the_query_count_is_flat_in_the_number_of_acts(self, seed_user):
        """Two acts and eight acts cost the same handful of statements.

        A count asserted against a constant would drift with any unrelated
        eager load; what this pins is the SHAPE -- that the fold does not pay
        PER ACT.  **Shown to fire**: asking the database for each container's
        remaining entries, which is how it was first written, takes the
        eight-act reading to 18 against the two-act 12.

        **It did NOT cover the weak-reference half, and that is now moot
        rather than uncovered.**  Dropping the warm's own reference read
        identically here -- eight subjects are not enough for the collector to
        reach them inside one call -- and cost 478 statements against 9 on the
        developer's own 230-act database.  There is no warm and no reference to
        drop since plan step ``bank_import:X-gf-2``; what would reintroduce the
        cost is removing a chain from ``_acts._WHOLE_ACT``, which THIS
        control sees, because the subjects would then be fetched per act.
        """
        few = self._statements_for(seed_user, 2)
        many = self._statements_for(seed_user, 6, base=2)

        assert many <= few + 2, (
            f"folding 8 acts cost {many} statements where 2 cost {few}: the "
            f"undo is paying per act again"
        )


def _all_done(seed_user):
    """Return every answered line of Checking, as the Reconcile page's Done lists them."""
    return done_lines(
        seed_user["user"].id, seed_user["account"].id, Listed.EVERYTHING,
    ).lines


class TestDoneDoesNotCostMoreForEachAct:
    """The Reconcile page's Done reads every answered line, each act whole.

    It is the same read as the undo's plan (``_acts._WHOLE_ACT``), and flat by
    construction; this is the control that says so for the reader the PAGE
    draws.

    It grades the SHAPE, not a constant: a count asserted against a number
    would drift with any unrelated eager load, and what must not happen is
    paying per act.
    """

    @staticmethod
    def _statements_for(seed_user, count, base=0):
        """Return how many SQL statements folding the account's acts costs.

        Args:
            seed_user: The seeded user bundle.
            count: How many further acts to record before folding.
            base: Where this batch's line ordinals start, so two calls in one
                test do not collide on ``uq_bank_statement_lines_identity``.

        Returns:
            The statement count for one fold over every act on the account.
        """
        for index in range(base, base + count):
            _record(
                seed_user,
                _a_swipe(seed_user, sequence=index, amount="-10.00"),
                new_envelope=_a_new_envelope(seed_user, name=f"R{index}"),
            )
        return _statements_issued(lambda: _all_done(seed_user))

    def test_the_query_count_is_flat_in_the_number_of_acts(self, seed_user):
        """Two acts and eight acts cost the same handful of statements.

        **Shown to fire**: dropping the member-subject chains from
        ``_WHOLE_ACT`` -- which is what this reader did by hand until this step
        -- takes the eight-act reading well past the two-act one, because every
        line, row and purchase is then fetched per act.
        """
        few = self._statements_for(seed_user, 2)
        many = self._statements_for(seed_user, 6, base=2)

        assert many <= few + 2, (
            f"folding 8 acts cost {many} statements where 2 cost {few}: the "
            f"list of what was answered is paying per act"
        )

    def test_matches_of_money_already_recorded_are_flat_too(self, seed_user):
        """A bill's payment, a purchase and a transfer, one of each and then four.

        The case above records its purchases from their lines, so what an act MADE
        brings each record's plan in with it.  These acts made nothing, and each
        record's plan reaches the fold only by the record's own link
        (``transfer_legs.movement_parent_loads``).

        **Shown to fire**: with that chain taken out of ``_acts._WHOLE_ACT`` the
        four of each cost more than the one.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        period = seed_user["bootstrap_period"]
        day = period.start_date
        statement = an_import(seed_user)

        def match_one_of_each(ordinal):
            bill = a_transaction(
                seed_user, name=f"Bill {ordinal}", amount="10.00",
                status=StatusEnum.DONE, settled_on=day,
            )
            envelope = a_transaction(
                seed_user, name=f"Envelope {ordinal}", amount="50.00", is_envelope=True,
            )
            purchase = a_purchase(seed_user, envelope, amount="11.00", settled_on=day)
            # No two one-off transfers of a paycheck share a figure.
            sent = Decimal("20.00") + ordinal
            transfer = create_settled_transfer(
                seed_user, seed_user["account"], savings, period,
                amount=sent, settled_on=day,
            )
            for amount, named in (
                ("-10.00", {"transactions": [bill]}),
                ("-11.00", {"entries": [purchase]}),
                (str(-sent), {"transfers": [transfer]}),
            ):
                line = a_bank_line(
                    seed_user, statement, amount=amount, posted_on=day,
                    sequence_in_group=ordinal,
                )
                scope = a_scope(seed_user)
                accept_match(a_submission(scope, line=line, **named), scope, filed_at_import=False)

        match_one_of_each(0)
        few = _statements_issued(lambda: _all_done(seed_user))
        for ordinal in range(1, 4):
            match_one_of_each(ordinal)
        many = _statements_issued(lambda: _all_done(seed_user))

        assert sorted((one.line.amount, one.where) for one in _all_done(seed_user)) == [
            *((Decimal(sent), "Transfer to Savings") for sent in (
                "-23.00", "-22.00", "-21.00", "-20.00",
            )),
            *((Decimal("-11.00"), f"Envelope {ordinal}") for ordinal in range(4)),
            *((Decimal("-10.00"), f"Bill {ordinal}") for ordinal in range(4)),
        ]
        assert many <= few + 2, (
            f"folding 12 acts cost {many} statements where 3 cost {few}: the "
            f"list reads each record's plan on its own"
        )


def test_what_an_import_filed_is_read_to_its_bound(seed_user):
    """The statements page lists the newest acts an import made with no press.

    What the list leaves out it does not read (step#7253, finding#1460): an account has
    hundreds of such acts after a year, and the page shows twenty.  Of three it loads the one
    it shows, the newest.
    """
    a_rule(seed_user, "Kroger", template_id=an_envelope(seed_user).template_id)
    statement = an_import(seed_user)
    for ordinal in range(3):
        a_bank_line(
            seed_user, statement, amount="-10.00", merchant="Kroger",
            sequence_in_group=ordinal,
        )
    db.session.commit()
    file_new_swipes(a_scope(seed_user), statement.id)
    db.session.commit()
    owner_id, account_id = seed_user["user"].id, seed_user["account"].id
    filed = [act.match_id for act in import_filed_acts(owner_id, account_id)]
    assert len(filed) == 3
    db.session.expunge_all()

    with matches_hydrated() as loaded:
        shown = import_filed_acts(owner_id, account_id, limit=1)

    assert [act.match_id for act in shown] == filed[:1]
    assert [act.id for act in loaded] == filed[:1]


def test_a_bill_renamed_since_it_was_matched_reads_by_its_name_now(seed_user):
    """Its payment keeps the name it was paid under, which is not what the bill is called."""
    line = a_bank_line(seed_user, an_import(seed_user), amount="-10.00")
    bill = a_transaction(
        seed_user, name="Water", amount="10.00", status=StatusEnum.DONE,
        settled_on=line.posted_on,
    )
    accept_match(
        a_submission(a_scope(seed_user), line=line, transactions=[bill]), a_scope(seed_user),
        filed_at_import=False,
    )
    bill.name = "Water and sewer"
    db.session.commit()
    assert payment_of(bill).description != "Water and sewer"

    (done,) = _all_done(seed_user)

    assert done.where == "Water and sewer"
