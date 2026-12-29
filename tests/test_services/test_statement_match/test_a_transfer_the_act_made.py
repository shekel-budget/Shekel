"""An act's record of the transfer it made -- task#5267 under step#5047.

The Transfer button (task#5268) will make a one-time transfer from a bank line
and match the line to it in one act.  Before any door writes such a record,
this pins what one holds and what each reader of a record answers for it: the
one writer names the transfer (``money_writer.attach``), the register calls the
act a TRANSFER and its card opens *Transferred* (``_accepted_view``,
``_sentence``).

The act is built through ``record_match``, told what it made as the door tells
it.  What the undo does with the record is task#5270's; what the schema refuses
is ``test_statement_match_schema``'s.
"""

from decimal import Decimal

from app.extensions import db
from app.services import statement_match
from app.services.money_writer import Made
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.statement_match import accepted_register, Verb
from app.services.statement_match._accept import MatchContent, record_match
from app.services.statement_match._resolve import resolve_lines, resolve_rows
from app.services.statement_match._sentence import for_accepted
from tests._events import Plan, made_by
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import

from ._builders import a_savings_account

#: The transfer's figure, and the bank's for each side's line.
_AMOUNT = Decimal("250.00")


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
        The bank line.
    """
    checking = seed_user["account"]
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=str(-_AMOUNT),
        posted_on=seed_user["bootstrap_period"].start_date,
    )
    scope = a_scope(seed_user)
    submission = a_submission(scope, lines=[line], transfers=[transfer])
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
    return line


class TestTheWriterRecordsTheTransfer:
    """``money_writer.attach``: what a match made is recorded as its TRANSFER."""

    def test_the_record_names_the_transfer_and_its_owner(self, seed_user):
        """Its own column alone; the act's account and owner; and changed by nobody.

        The match pays the transfer, which is the app's write and no change of the owner's.
        """
        transfer = _a_transfer(seed_user, a_savings_account(seed_user))

        line = _an_act_that_made(seed_user, transfer)

        (made,) = made_by(line.id)
        assert made.what == Plan(transfer.id, is_transfer=True)
        assert (made.account_id, made.owner_id) == (
            seed_user["account"].id, seed_user["user"].id,
        )
        assert made.by_hand_at is None


class TestTheRegisterSaysTransferred:
    """``AcceptedGroup.verb``: the act that MADE the transfer is a TRANSFER."""

    def test_the_act_that_made_it_opens_on_transferred(self, seed_user):
        """It made every row it names, and what it names is the transfer's side."""
        savings = a_savings_account(seed_user)
        transfer = _a_transfer(seed_user, savings)
        _an_act_that_made(seed_user, transfer)

        (group,) = accepted_register(
            seed_user["user"].id, seed_user["account"].id, limit=None,
        ).shown

        assert group.verb is Verb.TRANSFER
        assert group.created_every_row is True
        assert [span.text for span in for_accepted(group)] == [
            "Transferred", f"Transfer to {savings.name}",
        ]

    def test_the_other_sides_act_only_matched_it(self, seed_user):
        """Savings' line matched to the same transfer's other side made nothing.

        The record keys the transfer by BOTH its legs (``_made_by``), so this
        grades that the keys are read off the act holding the record and no
        other: the second act holds none.
        """
        savings = a_savings_account(seed_user)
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
