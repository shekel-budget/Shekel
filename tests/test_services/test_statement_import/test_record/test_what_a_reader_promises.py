"""The door holds every reader to its promises: the account's KIND, and the DAYS.

Plan task plan#5049 of ``bank_import:X-hf`` (plan#1242).  Everything after a
reader trusts two things it says: which kind of account its files are for, and
which days a file answers for.  Each was a convention until this task, and each
broke one costs something real: a card's file recorded on Checking, a debt's
balance recorded as money held (finding **plan#1512**), or a line compared with
nothing and recorded twice (finding **plan#3271**).

**Every refusal is a FIRING CONTROL**, since no shipped reader breaks either
promise, and each asserts that NOTHING was written, read from the audit log
rather than from the session: a refusal that had already flushed a row would
leave the session looking clean.

**The card's reader is a stand-in, the door is real.**  A case that needs a
file no shipped reader could hand over replaces the one registered adapter
(``_adapters._ADAPTERS``) for that case, so the lookup, both checks and the
writer all run unchanged.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum
from app.models.ref import AccountType
from app.models.statement_import import BankStatementLine, StatementImport
from app.services import account_service
from app.services.statement_import import (
    ParsedStatement,
    StatementAccountKindMismatch,
    StatementLine,
    StatementParseError,
    bank_levels,
)
# The registry is private to the package on purpose; replacing its one entry is
# how a case hands the real door a file no shipped reader could produce.
from app.services.statement_import import _adapters

from tests._test_helpers import create_account_of_type

from ._helpers import (
    _SOURCE,
    _audit_watermark,
    _audited_writes_since,
    _file,
    _record,
)

_MAR_2 = date(2026, 3, 2)
_MAR_3 = date(2026, 3, 3)
_MAR_4 = date(2026, 3, 4)
_MAR_5 = date(2026, 3, 5)


def _a_line(posted_on, *, external_id=None, transaction_on=None):
    """One $12.50 charge, as a source states it."""
    return StatementLine(
        posted_on=posted_on, transaction_on=transaction_on,
        amount=Decimal("-12.50"), description="CORNER BOOKSHOP",
        external_id=external_id,
    )


def _hand_over(monkeypatch, parsed, *, for_a_card=False):
    """Make the registered source's reader answer *parsed*, whatever the bytes."""
    monkeypatch.setitem(_adapters._ADAPTERS, _SOURCE, _adapters.SourceAdapter(
        parse=lambda payload: parsed, for_a_card=for_a_card,
    ))


def _covering(start, end, lines, **balance):
    """Return a file declaring *start* to *end* and holding *lines*."""
    return ParsedStatement(
        external_account_id="Card 0000", lines=lines,
        declared_start=start, declared_end=end, **balance,
    )


def _a_card(db, seed_user):
    """The owner's credit card."""
    return create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    )


def _a_custom_debt(db, seed_user):
    """A debt of the owner's OWN type: a liability that is not a card.

    The one debt besides a card whose statements page renders
    (``account_resolver.serves_cash_detail`` refuses an amortizing loan), so
    the one other account a bank's file can be offered to with its balance's
    sign unanswered for.
    """
    debt_type = AccountType(
        name="Store tab", user_id=seed_user["user"].id,
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
    )
    db.session.add(debt_type)
    db.session.flush()
    return account_service.create_account(account_service.AccountSpec(
        user_id=seed_user["user"].id, account_type_id=debt_type.id,
        name="Corner Store Tab", anchor_balance=Decimal("0.00"),
        observed_on=date(2024, 1, 5),
    ))


class TestTheAccountsKind:
    """``_identity.verify_account_kind`` -- a source's files are for one kind."""

    @pytest.mark.parametrize("a_debt", [_a_card, _a_custom_debt])
    def test_a_BANK_file_on_a_debt_is_refused_and_writes_nothing(
        self, app, db, seed_user, a_debt,
    ):
        """A checking export offered to a card, and to a debt that is no card.

        The second is why the rule is "not a debt" and not "not a card": the
        balance in either would be stored in a sign no reader answered for.
        """
        debt = a_debt(db, seed_user)
        before = _audit_watermark(db)

        with pytest.raises(StatementAccountKindMismatch) as caught:
            _record(seed_user, _file(), account=debt)

        assert str(caught.value) == (
            f"This kind of file is a bank account's statement, and "
            f"'{debt.name}' is an account you owe money on.  Nothing was "
            f"imported.  Import it on the statements page of the bank account "
            f"it is for."
        )
        assert _audited_writes_since(db, before) == {}

    def test_a_bank_file_on_another_DEPOSIT_account_is_recorded(
        self, app, db, seed_user,
    ):
        """The control: the rule is about debts, not about Checking.

        Without it the refusals above pass against a door that takes a bank's
        file on the owner's Checking account alone.
        """
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Rainy Day",
        )

        assert _record(seed_user, _file(), account=savings).recorded_count == 3

    def test_a_CARDS_file_on_a_bank_account_is_refused_and_writes_nothing(
        self, app, db, seed_user, monkeypatch,
    ):
        """The other direction, on the seeded Checking account."""
        _hand_over(
            monkeypatch, _covering(_MAR_2, _MAR_4, [_a_line(_MAR_3)]),
            for_a_card=True,
        )
        before = _audit_watermark(db)

        with pytest.raises(StatementAccountKindMismatch) as caught:
            _record(seed_user, b"")

        assert str(caught.value) == (
            f"This kind of file is a credit card's statement, and "
            f"'{seed_user['account'].name}' is not a credit card.  Nothing "
            f"was imported.  Import it on the statements page of the card it "
            f"is for."
        )
        assert _audited_writes_since(db, before) == {}

    def test_a_cards_file_on_a_debt_that_is_NOT_a_card_is_refused(
        self, app, db, seed_user, monkeypatch,
    ):
        """A custom debt owes money and is still no card: the rule reads the card flag."""
        _hand_over(
            monkeypatch, _covering(_MAR_2, _MAR_4, [_a_line(_MAR_3)]),
            for_a_card=True,
        )

        with pytest.raises(StatementAccountKindMismatch):
            _record(seed_user, b"", account=_a_custom_debt(db, seed_user))

    def test_the_kind_is_refused_before_the_file_is_READ(
        self, app, db, seed_user,
    ):
        """Bytes no reader could parse, on the wrong kind of account.

        The owner is told the export is for another account, not that the
        file is malformed: they chose the wrong export, and re-downloading it
        would not help.
        """
        with pytest.raises(StatementAccountKindMismatch):
            _record(
                seed_user, b"\xff\xfe\x00", account=_a_card(db, seed_user),
            )


class TestTheHeldSign:
    """``ParsedStatement.stated_balance`` -- what the account HOLDS (plan#1512)."""

    def test_a_card_owing_money_is_recorded_NEGATIVE(
        self, app, db, seed_user, monkeypatch,
    ):
        """A card whose file says 12.50 is owed, handed over in the held sign.

        One $12.50 charge, so the card holds 0.00 - 12.50 = -12.50.  The
        import's own claim and the level the balance walk anchors on both
        carry it unchanged: nothing after the reader flips a sign, which is
        why the reader has to state it in this one.
        """
        card = _a_card(db, seed_user)
        _hand_over(monkeypatch, _covering(
            _MAR_2, _MAR_4, [_a_line(_MAR_3)],
            stated_balance=Decimal("-12.50"), stated_balance_on=_MAR_4,
        ), for_a_card=True)

        outcome = _record(seed_user, b"", account=card)

        stored = db.session.get(StatementImport, outcome.import_id)
        assert stored.stated_balance == Decimal("-12.50")
        assert [
            level.anchor_balance for level, _release in bank_levels(card.id)
        ] == [Decimal("-12.50")]


class TestTheDeclaredDays:
    """``_integrity.verify_declared_days`` -- finding **plan#3271**."""

    @pytest.mark.parametrize("outside", [_MAR_2, _MAR_5])
    def test_a_line_OUTSIDE_the_window_is_refused_and_writes_nothing(
        self, app, db, seed_user, monkeypatch, outside,
    ):
        """One day before the window, and one day after it.

        The sentence names the line and the days, which are the two facts the
        owner needs to see that the download and not their choice is wrong.
        """
        _hand_over(monkeypatch, _covering(
            _MAR_3, _MAR_4, [_a_line(_MAR_3), _a_line(outside)],
        ))
        before = _audit_watermark(db)

        with pytest.raises(StatementParseError) as caught:
            _record(seed_user, b"")

        assert str(caught.value) == (
            f"This file says it covers 2026-03-03 to 2026-03-04, and it holds "
            f"a line outside those days: {outside} 'CORNER BOOKSHOP' for "
            f"-12.50.  Nothing was imported.  Download it from your bank "
            f"again."
        )
        assert _audited_writes_since(db, before) == {}

    @pytest.mark.parametrize("external_id", [None, "TRN-1"])
    def test_a_HELD_line_outside_the_window_is_refused_by_the_same_sentence(
        self, app, db, seed_user, monkeypatch, external_id,
    ):
        """The finding's two shapes: a re-sent line, without an id and with one.

        The line is already recorded on 2026-03-02.  A second file covering
        only 03-03 to 03-04 states it again, so the comparison never loads the
        recorded one.  Without an id it was minted at an ordinal already taken
        and reached ``uq_bank_statement_lines_identity`` as a database error;
        with one, the pairing looked its line up among lines that did not hold
        it and raised ``KeyError``.
        """
        line = _a_line(_MAR_2, external_id=external_id)
        _hand_over(monkeypatch, _covering(_MAR_2, _MAR_2, [line]))
        _record(seed_user, b"", file_name="first.dat")
        _hand_over(monkeypatch, _covering(_MAR_3, _MAR_4, [line]))
        before = _audit_watermark(db)

        with pytest.raises(StatementParseError, match="outside those days"):
            _record(seed_user, b"", file_name="second.dat")

        assert _audited_writes_since(db, before) == {}

    def test_both_EDGES_are_inside_the_window(
        self, app, db, seed_user, monkeypatch,
    ):
        """The control: a line on the first day and one on the last are recorded."""
        _hand_over(monkeypatch, _covering(
            _MAR_2, _MAR_4, [_a_line(_MAR_2), _a_line(_MAR_4)],
        ))

        _record(seed_user, b"")

        assert sorted(
            row.posted_on for row in db.session.query(BankStatementLine)
        ) == [_MAR_2, _MAR_4]

    def test_a_TRANSACTION_day_outside_the_window_is_not_refused(
        self, app, db, seed_user, monkeypatch,
    ):
        """Swiped 03-02, posted 03-03, in a file that starts on 03-03.

        An ordinary first line of any card statement: only the POSTED day is
        the file's promise.
        """
        _hand_over(monkeypatch, _covering(
            _MAR_3, _MAR_4, [_a_line(_MAR_3, transaction_on=_MAR_2)],
        ))

        assert _record(seed_user, b"").recorded_count == 1

    def test_a_window_that_ends_before_it_BEGINS_is_refused(
        self, app, db, seed_user, monkeypatch,
    ):
        """No line to be outside it, so the window itself is what is checked.

        ``ck_statement_imports_declared_ordered`` refuses the row too, and a
        code path that reaches a CHECK is a defect: this is the sentence that
        comes first.
        """
        _hand_over(monkeypatch, _covering(_MAR_4, _MAR_3, []))
        before = _audit_watermark(db)

        with pytest.raises(
            StatementParseError, match="2026-03-04 to 2026-03-03, which ends",
        ):
            _record(seed_user, b"")

        assert _audited_writes_since(db, before) == {}
