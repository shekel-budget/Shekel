"""The door holds every reader to its promises: the account's KIND, and the DAYS.

Plan task plan#5049 of ``bank_import:X-hf`` (plan#1242).  Everything after a
reader trusts two things it says: which kind of account its files are for, and
which days a file answers for.  Each was a convention until this task, and each
broke one costs something real: a card's file recorded on Checking, a debt's
balance recorded as money held (finding **plan#1512**), or a line compared with
nothing and recorded twice (finding **plan#3271**).

**The accounts' kinds and the held sign are graded with the shipped readers**, the
card's over a made-up file in Capital One's shape.  **The days are graded by a
stand-in**: no shipped reader hands over a line outside its own days, so those
refusals are FIRING CONTROLS.  Each refusal asserts that NOTHING was written, read from the audit log
rather than from the session: a refusal that had already flushed a row would
leave the session looking clean.

**Where the reader is a stand-in, the door is real.**  Such a case replaces the
checking adapter (``_adapters._ADAPTERS``) for itself alone, so the lookup, both
checks and the writer all run unchanged.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.models.merchant import Merchant
from app.models.statement_import import BankStatementLine, StatementImport
from app.services.statement_import import (
    ParsedStatement,
    StatementAccountKindMismatch,
    StatementAccountMismatch,
    StatementLine,
    StatementParseError,
    bank_levels,
)
# The registry is private to the package on purpose; replacing an entry of it is
# how a case hands the real door a file no shipped reader could produce.
from app.services.statement_import import _adapters

from tests._test_helpers import create_account_of_type, create_custom_debt
from tests.test_services.test_statement_import import _csv_builder as build
from tests.test_services.test_statement_import import _ofx_builder as ofx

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


def _hand_over(monkeypatch, parsed):
    """Make the checking source's reader answer *parsed*, whatever the bytes."""
    monkeypatch.setitem(_adapters._ADAPTERS, _SOURCE, replace(
        _adapters._ADAPTERS[_SOURCE], parse=lambda payload: parsed,
    ))


def _record_card_file(seed_user, account, payload=None):
    """Run the door over a card's file: one $12.50 charge on March 3, all owed."""
    return _record(
        seed_user, payload or ofx.build(
            [ofx.line(_MAR_3, "-12.50", "CORNER BOOKSHOP")], balance="-12.50",
        ),
        file_name="card.ofx", account=account,
        source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )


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


class TestTheAccountsKind:
    """``_identity.verify_account_kind`` -- a source's files are for one kind."""

    @pytest.mark.parametrize("a_debt", [
        _a_card, lambda db, seed_user: create_custom_debt(seed_user, db.session),
    ])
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
        self, app, db, seed_user,
    ):
        """The other direction, on the seeded Checking account."""
        before = _audit_watermark(db)

        with pytest.raises(StatementAccountKindMismatch) as caught:
            _record_card_file(seed_user, seed_user["account"])

        assert str(caught.value) == (
            f"This kind of file is a credit card's statement, and "
            f"'{seed_user['account'].name}' is not a credit card.  Nothing "
            f"was imported.  Import it on the statements page of the card it "
            f"is for."
        )
        assert _audited_writes_since(db, before) == {}

    def test_a_cards_file_on_a_debt_that_is_NOT_a_card_is_refused(
        self, app, db, seed_user,
    ):
        """A custom debt owes money and is still no card: the rule reads the card flag."""
        with pytest.raises(StatementAccountKindMismatch):
            _record_card_file(seed_user, create_custom_debt(seed_user, db.session))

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
        self, app, db, seed_user,
    ):
        """A card's file saying -12.50, which is how Capital One writes 12.50 owed.

        One $12.50 charge, so the card holds 0.00 - 12.50 = -12.50.  The
        import's own claim and the level the balance walk anchors on both
        carry it unchanged: nothing after the reader flips a sign, which is
        why the reader has to state it in this one.
        """
        card = _a_card(db, seed_user)

        outcome = _record_card_file(seed_user, card)

        stored = db.session.get(StatementImport, outcome.import_id)
        assert stored.stated_balance == Decimal("-12.50")
        assert [
            level.anchor_balance for level, _release in bank_levels(card.id)
        ] == [Decimal("-12.50")]


class TestACardsFileThroughTheDoor:
    """The second source, end to end: what lands on the card, and landing it twice."""

    def test_its_lines_land_on_the_card_under_the_stores_name(
        self, app, db, seed_user,
    ):
        """The line keeps the bank's words and its rule key is the store alone."""
        card = _a_card(db, seed_user)

        outcome = _record_card_file(seed_user, card, ofx.build([
            ofx.line(
                _MAR_4, "-30.00", "BOOKSHOP.COM*4X7K20Q19", made=_MAR_3,
            ),
        ], balance="-30.00"))

        assert outcome.recorded_count == 1
        line = db.session.query(BankStatementLine).one()
        assert line.account_id == card.id
        assert (line.posted_on, line.transaction_on, line.amount) == (
            _MAR_4, _MAR_3, Decimal("-30.00"),
        )
        assert line.description == "BOOKSHOP.COM*4X7K20Q19"
        assert db.session.get(Merchant, line.merchant_id).name == "BOOKSHOP.COM"

    def test_a_LATER_file_adds_only_what_is_new(self, app, db, seed_user):
        """The second download covers the first one's days and one more charge.

        The balance is what the lines say: 0.00 - 12.50 - 7.50 = -20.00.
        """
        card = _a_card(db, seed_user)
        first = ofx.line(_MAR_3, "-12.50", "CORNER BOOKSHOP", line_id="A1")
        _record_card_file(
            seed_user, card, ofx.build([first], balance="-12.50"),
        )

        again = _record_card_file(seed_user, card, ofx.build([
            ofx.line(_MAR_5, "-7.50", "CORNER BOOKSHOP", line_id="A2"), first,
        ], balance="-20.00"))

        assert again.recorded_count == 1
        assert sorted(
            row.amount for row in db.session.query(BankStatementLine)
        ) == [Decimal("-12.50"), Decimal("-7.50")]

    def test_ANOTHER_cards_file_is_refused_once_the_card_is_known(
        self, app, db, seed_user,
    ):
        """The last four digits are the identity, so a second card's file stops."""
        card = _a_card(db, seed_user)
        _record_card_file(seed_user, card)
        before = _audit_watermark(db)

        with pytest.raises(
            StatementAccountMismatch, match="Capital One card ending 1111",
        ):
            _record_card_file(seed_user, card, ofx.build([], account="1111"))

        assert _audited_writes_since(db, before) == {}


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

    @pytest.mark.parametrize("day", [date.min, date(1899, 12, 31), date.max])
    def test_a_day_in_no_year_a_STATEMENT_is_from_is_refused(
        self, app, db, seed_user, day,
    ):
        """A checking line dated at either end of the calendar, or just too early.

        Year 1 has no day before its first, which is the day the opening
        balance is read for: the import raised ``OverflowError`` there.
        """
        before = _audit_watermark(db)

        with pytest.raises(StatementParseError, match="no statement is from"):
            _record(seed_user, build.build([
                build.row(day, "-12.50", "CORNER BOOKSHOP"),
            ]))

        assert _audited_writes_since(db, before) == {}
