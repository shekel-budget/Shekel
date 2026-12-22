"""An act's record of the transfer it made -- task#5267 under step#5047.

The Transfer button (task#5268) will make a one-time transfer from a bank line
and match the line to it in one act.  Before any door writes such a record,
this pins what one holds and what each reader of a record answers for it: the
one writer names the transfer (``_accept._record``), the register calls the
act a TRANSFER and its card opens *Transferred* (``_accepted_view``,
``_sentence``), and a withdrawal never reports a transfer its own press
deletes as kept (``match_withdrawal._summarise``).

The act is built through ``record_match`` with the record handed in, as the
door will hand it.  Which revision the door hands in is task#5268's, and what
the undo does with the record is task#5270's; what the schema refuses is
``test_statement_match_schema``'s.
"""

import logging
from decimal import Decimal

from app.extensions import db
from app.models.statement_match import StatementMatchCreation
from app.models.transaction import Transaction
from app.services import account_service, match_press, match_withdrawal
from app.services import statement_match, transfer_service
from app.services.statement_match import RowKind, accepted_register
from app.services.statement_match._accept import MatchContent, record_match
from app.services.statement_match._candidates import matched_subjects
from app.services.statement_match._creations import CreatedSubject
from app.services.statement_match._resolve import resolve_lines, resolve_rows
from app.services.statement_match._sentence import for_accepted
from app.services.statement_match._verbs import Verb
from app.utils.log_events import EVT_STATEMENT_MATCH_WITHDRAWN
from tests._test_helpers import (
    create_transfer,
    open_books_before_the_first_assertion,
)

from ._builders import a_bank_line, a_scope, a_submission, an_import

#: The transfer's figure, and the bank's for each side's line.
_AMOUNT = Decimal("250.00")


def _savings(seed_user):
    """Return the owner's savings account, its books open before the bootstrap period."""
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


def _a_transfer(seed_user, savings):
    """Return a Projected ``$250.00`` transfer from the seeded Checking to *savings*."""
    transfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], amount=_AMOUNT,
    )
    db.session.flush()
    return transfer


def _an_act_that_made(seed_user, transfer):
    """Record that a Checking line IS *transfer*'s side, and that the act MADE it.

    Through the one writer (``record_match``), handed the record a door
    hands it: the transfer as a LEG, keyed by the transfer's id
    (``RowKind``), at the revision it stood at when handed in.

    Returns:
        ``(accepted, line, handed)``: the act, its bank line and the
        revision the record was handed.
    """
    checking = seed_user["account"]
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=str(-_AMOUNT),
        posted_on=seed_user["bootstrap_period"].start_date,
    )
    scope = a_scope(seed_user)
    submission = a_submission(scope, lines=[line], transfers=[transfer])
    matched = matched_subjects(checking.id)
    handed = transfer.version_id
    accepted = record_match(
        scope,
        MatchContent(
            lines=resolve_lines(
                submission, checking.id, matched, for_write=True,
            ),
            rows=resolve_rows(submission, scope, matched),
            # A made transfer's definition's revision is handed too
            # (task#5699).  This transfer is built ad hoc and has no
            # definition, so 1 stands in: the writer records what it is
            # handed, and the door hands the one-time definition's
            # (``test_what_it_makes``).  Developer confirmation 2026-12-22
            # (rule 5), asked whether to commit this setup change with every
            # assertion unchanged: "Yes, setup only (Recommended)".
            created=(CreatedSubject(
                kind=RowKind.LEG, row_id=transfer.id, version_id=handed,
                definition_version_id=1,
            ),),
        ),
        filed_at_import=False,
    )
    db.session.flush()
    return accepted, line, handed


def _side_records(transfer):
    """Both sides' records of *transfer*, by its own side links."""
    return [
        *transfer.expense_movements, *transfer.income_movements,
    ]


class TestTheWriterRecordsTheTransfer:
    """``_accept._record``: a created LEG is recorded as its TRANSFER."""

    def test_the_record_names_the_transfer_its_owner_and_the_revision_handed_in(
        self, app, db, seed_user,
    ):
        """Its own column alone; the act's account and owner; the revision as handed."""
        transfer = _a_transfer(seed_user, _savings(seed_user))

        accepted, _, handed = _an_act_that_made(seed_user, transfer)

        (creation,) = db.session.query(StatementMatchCreation).filter_by(
            match_id=accepted.match_id,
        ).all()
        assert (
            creation.transfer_id, creation.transaction_id,
            creation.transaction_entry_id,
        ) == (transfer.id, None, None)
        assert (creation.account_id, creation.user_id) == (
            seed_user["account"].id, seed_user["user"].id,
        )
        assert creation.created_version_id == handed


class TestTheRegisterSaysTransferred:
    """``AcceptedGroup.verb``: the act that MADE the transfer is a TRANSFER."""

    def test_the_act_that_made_it_opens_on_Transferred(
        self, app, db, seed_user,
    ):
        """It made every row it names, and what it names is the transfer's side."""
        savings = _savings(seed_user)
        transfer = _a_transfer(seed_user, savings)
        _an_act_that_made(seed_user, transfer)

        (group,) = accepted_register(
            seed_user["user"].id, seed_user["account"].id, limit=None,
        ).shown

        assert group.verb is Verb.TRANSFER
        assert group.created_every_row is True
        assert group.agrees
        assert [span.text for span in for_accepted(group)] == [
            "Transferred", f"Transfer to {savings.name}",
        ]

    def test_the_other_sides_act_only_MATCHED_it(self, app, db, seed_user):
        """Savings' line matched to the same transfer's other side made nothing.

        The record keys the transfer by BOTH its legs (``_made_by``), so this
        grades that the keys are read off the act holding the record and no
        other: the second act holds none.
        """
        savings = _savings(seed_user)
        transfer = _a_transfer(seed_user, savings)
        _an_act_that_made(seed_user, transfer)
        line = a_bank_line(
            seed_user, an_import(seed_user, savings), amount=str(_AMOUNT),
            posted_on=seed_user["bootstrap_period"].start_date,
        )
        scope = a_scope(seed_user, savings)
        statement_match.accept_match(
            a_submission(scope, lines=[line], transfers=[transfer]), scope,
        )
        db.session.flush()

        (group,) = accepted_register(
            seed_user["user"].id, savings.id, limit=None,
        ).shown

        assert group.verb is Verb.MATCH
        assert group.created_every_row is False
        assert for_accepted(group)[0].text == "Matched"


class TestAWithdrawalCountsWhatStays:
    """``kept_rows``: a transfer the press deletes is not reported as kept."""

    def test_the_transfers_DELETE_reports_nothing_kept(
        self, app, db, seed_user, caplog,
    ):
        """Through the door, its press naming the line it frees.

        The delete hands its transfer over as leaving (``rows_leaving``), so
        the record that the act made it is counted with the going set: the
        event says one act withdrawn and nothing kept.
        """
        transfer = _a_transfer(seed_user, _savings(seed_user))
        _, line, _ = _an_act_that_made(seed_user, transfer)

        with caplog.at_level(
            logging.INFO, logger="app.services.match_withdrawal",
        ):
            with match_press.Press(
                match_press.Shown(frozenset({line.id})),
            ) as press:
                transfer_service.delete_transfer(
                    transfer.id, seed_user["user"].id, press=press,
                )

        (event,) = [
            record for record in caplog.records
            if getattr(record, "event", None) == EVT_STATEMENT_MATCH_WITHDRAWN
        ]
        assert (event.match_count, event.kept_row_count) == (1, 0)

    def test_a_close_that_KEEPS_the_transfer_reports_it_kept(
        self, app, db, seed_user,
    ):
        """The positive control: the sides' records go and the transfer stays.

        What the transfer's ``$0.00`` close reads before its press
        (``pending_for_movements``).  Without it the case above could pass on
        a count that never counts a transfer.
        """
        transfer = _a_transfer(seed_user, _savings(seed_user))
        _an_act_that_made(seed_user, transfer)

        pending = match_withdrawal.pending_for_movements(
            _side_records(transfer),
        )

        assert (pending.matches, pending.kept_rows) == (1, 1)

    def test_a_ROW_sharing_the_transfers_id_does_not_take_it(
        self, app, db, seed_user,
    ):
        """The two parent tables' ids are kept apart: a row may share the number.

        A budget row leaving whose id is the transfer's says nothing about the
        transfer, which stays and is counted kept.  The row is a stand-in
        never added to the session: the count reads only its table and id.
        """
        transfer = _a_transfer(seed_user, _savings(seed_user))
        _, line, _ = _an_act_that_made(seed_user, transfer)

        with match_press.Press(
            match_press.Shown(frozenset({line.id})),
        ) as press:
            withdrawn = match_withdrawal.take_out_of_matches(
                _side_records(transfer), seed_user["user"].id,
                because=match_withdrawal.LEFT_THE_BOOKS, press=press,
                rows_leaving=[Transaction(id=transfer.id)],
            )

        assert (withdrawn.matches, withdrawn.kept_rows) == (1, 1)
