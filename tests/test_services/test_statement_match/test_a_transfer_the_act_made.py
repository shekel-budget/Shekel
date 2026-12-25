"""An act's record of the transfer it made -- task#5267 under step#5047.

The Transfer button (task#5268) will make a one-time transfer from a bank line
and match the line to it in one act.  Before any door writes such a record,
this pins what one holds and what each reader of a record answers for it: the
one writer names the transfer (``money_writer.attach``), the register calls the
act a TRANSFER and its card opens *Transferred* (``_accepted_view``,
``_sentence``), and a withdrawal never reports a transfer its own press
deletes as kept (``match_withdrawal.pending_for_removal``).

The act is built through ``record_match``, told what it made as the door tells
it.  What the undo does with the record is task#5270's; what the schema refuses
is ``test_statement_match_schema``'s.
"""

import logging
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.services import account_service, match_press, match_withdrawal, money_writer
from app.services import statement_match, transfer_service
from app.services.money_writer import Made
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.statement_match import accepted_register
from app.services.statement_match._accept import MatchContent, record_match
from app.services.statement_match._resolve import resolve_lines, resolve_rows
from app.services.statement_match._sentence import for_accepted
from app.services.statement_match._verbs import Verb
from app.utils.log_events import EVT_STATEMENT_MATCH_WITHDRAWN
from tests._events import Plan, made_by
from tests._test_helpers import open_books_before_the_first_assertion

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
    """Return a Projected one-time ``$250.00`` transfer from the seeded Checking to *savings*."""
    owner_id = seed_user["user"].id
    return place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=owner_id, from_account_id=seed_user["account"].id,
            to_account_id=savings.id, name=f"Transfer to {savings.name}",
            amount=_AMOUNT, category_id=None,
        ),
        calendar_for(owner_id).period_by_id(seed_user["bootstrap_period"].id),
        scenario_id=seed_user["scenario"].id,
    )


def _an_act_that_made(seed_user, transfer):
    """Record that a Checking line IS *transfer*'s side, and that the act MADE it.

    Through the one door (``record_match``), told what a door tells it: the
    transfer's id.

    Returns:
        ``(line, before)``: the bank line, and the transfer's version before
        the match paid it.
    """
    checking = seed_user["account"]
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=str(-_AMOUNT),
        posted_on=seed_user["bootstrap_period"].start_date,
    )
    scope = a_scope(seed_user)
    submission = a_submission(scope, lines=[line], transfers=[transfer])
    before = transfer.version_id
    record_match(
        scope,
        MatchContent(
            lines=resolve_lines(submission, checking.id, for_write=True),
            rows=resolve_rows(submission, scope),
            created=(Made(transfer_id=transfer.id),),
        ),
        filed_at_import=False,
    )
    db.session.flush()
    return line, before


def _side_records(transfer):
    """Both sides' records of *transfer*, by its own side links."""
    return [
        *transfer.expense_movements, *transfer.income_movements,
    ]


class TestTheWriterRecordsTheTransfer:
    """``money_writer.attach``: what a match made is recorded as its TRANSFER."""

    def test_the_record_names_the_transfer_its_owner_and_the_versions_it_is_LEFT_at(
        self, app, db, seed_user,
    ):
        """Its own column alone; the act's account and owner; both versions, read last.

        The match pays the transfer, which raises its version, so a record
        stamped before that write would read the match's own work as the
        owner's edit and its undo would keep the transfer (step#6235's
        Decision on what a match created).
        """
        transfer = _a_transfer(seed_user, _savings(seed_user))

        line, before = _an_act_that_made(seed_user, transfer)

        (made,) = made_by(line.id)
        assert made.what == Plan(transfer.id, is_transfer=True)
        assert (made.account_id, made.owner_id) == (
            seed_user["account"].id, seed_user["user"].id,
        )
        assert made.version == transfer.version_id > before
        assert made.definition_version == transfer.template.version_id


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

        The delete hands its transfer over as leaving (``plans_leaving``), so
        the record that the act made it is counted with the going set: the
        event says one act withdrawn and nothing kept.
        """
        transfer = _a_transfer(seed_user, _savings(seed_user))
        line, _ = _an_act_that_made(seed_user, transfer)

        with caplog.at_level(
            logging.INFO, logger="app.services.money_writer._freeing",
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
            [record.id for record in _side_records(transfer)],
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
        line, _ = _an_act_that_made(seed_user, transfer)

        with match_press.Press(
            match_press.Shown(frozenset({line.id})),
        ) as press:
            withdrawn = money_writer.free_lines(
                [record.id for record in _side_records(transfer)],
                seed_user["user"].id,
                because=money_writer.LEFT_THE_BOOKS, press=press,
                plans_leaving=[Transaction(id=transfer.id)],
            )

        assert (withdrawn.matches, withdrawn.kept_rows) == (1, 1)
