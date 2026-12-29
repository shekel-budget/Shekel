"""A statement door's refusal reaches the app log (finding#1464).

A refused import was flashed and never logged, so the log held every success
and no trace of a refusal.  Both door helpers in
``app/routes/accounts/_statement_doors.py`` now log one WARNING from their
refusal arm, naming the refusal's CLASS and never its sentence, which can quote
the bank's own account identifier and line wording.
"""

import logging

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_import import BankStatementLine, StatementImport
from app.routes.accounts import statement_reconcile
from app.services.statement_match import NEW_ENVELOPE, Verb
from app.utils.log_events import EVT_STATEMENT_DOOR_REFUSED
from tests._empty import EMPTY_LIST
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _payload


def _refusals(caplog):
    """Return every refusal record the request under test logged."""
    return [
        record for record in caplog.records
        if getattr(record, "event", None) == EVT_STATEMENT_DOOR_REFUSED
    ]


class TestARefusedImportIsLogged:
    """The door that answers with a redirect and a flash."""

    def test_the_refusal_is_one_warning_naming_its_class(self, auth_client, seed_user, caplog):
        """A wrong-account file: the class is logged, the account number is not.

        The number ends in letters because the whole record is searched for its
        last four characters, and a record holds random digits: a thread's id
        of ``139999620208512`` was once read as an account ending in ``9999``.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload())

        with caplog.at_level(logging.INFO):
            response = upload_statement(
                auth_client, account_id,
                _payload(account_number="******WXYZ"), filename="wrong.csv",
            )

        assert b"has been imported from" in response.data
        refused = _refusals(caplog)
        assert [record.refusal_class for record in refused] == [
            "StatementAccountMismatch",
        ]
        assert refused[0].levelno == logging.WARNING
        assert refused[0].user_id == seed_user["user"].id
        assert refused[0].path == f"/accounts/{account_id}/statements"
        assert "WXYZ" not in str(refused[0].__dict__), (
            "the refusal's log record carries the bank's account identifier"
        )
        assert db.session.query(StatementImport).count() == 1

    def test_an_import_that_succeeds_logs_no_refusal(self, auth_client, seed_user, caplog):
        """The event means a refusal, so a recorded file never emits it."""
        with caplog.at_level(logging.INFO):
            upload_statement(auth_client, seed_user["account"].id, _payload())

        assert db.session.query(StatementImport).count() == 1
        assert _refusals(caplog) == EMPTY_LIST


class TestARefusedReconcilePressIsLogged:
    """The door that answers with the re-rendered screen."""

    @pytest.mark.usefixtures("auth_client", "seed_periods")
    def test_a_refusal_raised_outside_an_item_still_answers_with_the_screen(
        self, auth_client, seed_user, monkeypatch, caplog,
    ):
        """The whole pass refused: the sentence is on the screen, its class in the log.

        No service raises a refusal outside an item today, so the service call
        is replaced: the arm under test is the door's own.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload())
        line = db.session.query(BankStatementLine).filter(
            BankStatementLine.amount < 0,
        ).one()

        def _refuse(*_args, **_kwargs):
            raise ValidationError("The whole pass was refused.")

        monkeypatch.setattr(statement_reconcile, "apply_reviewed", _refuse)
        with caplog.at_level(logging.INFO):
            response = auth_client.post(
                f"/accounts/{account_id}/statements/reconcile",
                data={
                    "ok": str(line.id),
                    f"verb-{line.id}": Verb.ADD.value,
                    f"destination-{line.id}": NEW_ENVELOPE,
                    f"envelope_name-{line.id}": "Coffee",
                    f"category_id-{line.id}": str(
                        seed_user["categories"]["Groceries"].id
                    ),
                },
            )

        assert response.status_code == 400
        assert b"The whole pass was refused." in response.data
        refused = _refusals(caplog)
        assert [record.refusal_class for record in refused] == ["ValidationError"]
        assert refused[0].levelno == logging.WARNING
        assert refused[0].path == f"/accounts/{account_id}/statements/reconcile"
