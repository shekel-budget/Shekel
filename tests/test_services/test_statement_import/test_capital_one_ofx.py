"""The Capital One card OFX adapter reads what the file states and refuses the rest.

task#5050 of ``bank_import:X-hf`` (step#1242), **ruling#5045**
(the OFX) and **ruling#5046** (what a store's name drops).  Pure parsing: no
database, so every case is bytes in and a value or a refusal out.

Every figure, name and digit here is made up; the shape is the real file's
(:mod:`._ofx_builder`).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.statement_import import (
    ParsedStatement,
    StatementLine,
    StatementParseError,
    _payload,
    parse_statement,
)
from app.enums import StatementSourceEnum

from tests._empty import EMPTY_LIST
from tests.test_services.test_statement_import import _ofx_builder as ofx

_MAR_9 = date(2026, 3, 9)
_MAR_10 = date(2026, 3, 10)
_MAR_12 = date(2026, 3, 12)

#: A charge, the refund of part of it on the same day, and a payment before
#: both: newest first, as the bank lists them.
_LINES = [
    ofx.line(_MAR_12, "15.00", "CORNER BOOKSHOP #0042", line_id="A3"),
    ofx.line(
        _MAR_12, "-40.25", "CORNER BOOKSHOP #0042", made=_MAR_10,
        line_id="A2",
    ),
    ofx.line(_MAR_9, "150.25", "CAPITAL ONE MOBILE PYMT", line_id="A1"),
]


def _parse(payload):
    """Read *payload* through the registry, as the door does."""
    return parse_statement(StatementSourceEnum.CAPITAL_ONE_CARD_OFX, payload)


def _with(old, new, lines=None):
    """Return a right file with one text changed, proving the text was there."""
    payload = ofx.build(_LINES if lines is None else lines)
    old, new = old.encode(), new.encode()
    assert old in payload, f"the fixture holds no {old!r} to change"
    return payload.replace(old, new)


class TestWhatTheFileStates:
    """Every fact the adapter reads, from one file."""

    def test_the_whole_file(self):
        """The account, the days, the three lines oldest first, and the balance.

        The two March 12 lines keep the order they happened in: the file lists
        the refund above the charge because it is newer.
        """
        assert _parse(ofx.build(_LINES, balance="-25.25")) == ParsedStatement(
            external_account_id=ofx.ACCOUNT_IDENTITY,
            lines=[
                StatementLine(
                    posted_on=_MAR_9, transaction_on=_MAR_9,
                    amount=Decimal("150.25"),
                    description="CAPITAL ONE MOBILE PYMT",
                    merchant="CAPITAL ONE MOBILE PYMT", external_id="A1",
                ),
                StatementLine(
                    posted_on=_MAR_12, transaction_on=_MAR_10,
                    amount=Decimal("-40.25"),
                    description="CORNER BOOKSHOP #0042",
                    merchant="CORNER BOOKSHOP", external_id="A2",
                ),
                StatementLine(
                    posted_on=_MAR_12, transaction_on=_MAR_12,
                    amount=Decimal("15.00"),
                    description="CORNER BOOKSHOP #0042",
                    merchant="CORNER BOOKSHOP", external_id="A3",
                ),
            ],
            declared_start=date(2026, 3, 1),
            declared_end=date(2026, 3, 31),
            stated_balance=Decimal("-25.25"),
            stated_balance_on=date(2026, 3, 31),
        )

    @pytest.mark.parametrize("as_of, day", [
        # 01:30 UTC on April 1 is 9:30 PM on March 31 in New York (UTC-4).
        ("20260401013000.000", date(2026, 3, 31)),
        ("20260401035959.999", date(2026, 3, 31)),
        ("20260401040000.000", date(2026, 4, 1)),
        # In January New York is UTC-5, so its midnight is an hour later.
        ("20260115043000.000", date(2026, 1, 14)),
        ("20260115050000.000", date(2026, 1, 15)),
    ])
    def test_the_balances_day_is_the_new_york_day_of_a_utc_instant(
        self, as_of, day,
    ):
        """An evening download is dated that evening, not the next morning."""
        assert _parse(ofx.build([], as_of=as_of)).stated_balance_on == day

    def test_the_balance_is_ledgerbal_and_never_the_credit_left(self):
        """``AVAILBAL`` states 5000.00 in this file, which is not a balance."""
        assert _parse(
            ofx.build([], balance="0.00"),
        ).stated_balance == Decimal("0.00")

    def test_a_file_with_no_line_still_states_its_days_and_balance(self):
        """A quiet month is read: rulings R-BAL71 and R-BAL74 need it to be."""
        parsed = _parse(ofx.build([], balance="-12.00"))

        assert parsed.lines == EMPTY_LIST
        assert (parsed.declared_start, parsed.declared_end) == (
            date(2026, 3, 1), date(2026, 3, 31),
        )
        assert parsed.stated_balance == Decimal("-12.00")

    def test_a_file_in_another_order_still_comes_out_oldest_first(self):
        """The contract every adapter owes, held for any file and not assumed."""
        parsed = _parse(ofx.build([_LINES[2], _LINES[0]]))

        assert [line.posted_on for line in parsed.lines] == [_MAR_9, _MAR_12]

    def test_a_full_card_number_is_cut_to_its_last_four(self):
        """The bank writes four digits today; the app holds no more if it changes."""
        parsed = _parse(ofx.build(_LINES, account="4000001234560000"))

        assert parsed.external_account_id == ofx.ACCOUNT_IDENTITY

    def test_an_escaped_character_in_a_name_is_read(self):
        """``&amp;`` needs no DOCTYPE, so refusing one does not refuse this."""
        parsed = _parse(ofx.build([
            ofx.line(_MAR_9, "-5.00", "SALT &amp; VINE"),
        ]))

        assert parsed.lines[0].description == "SALT & VINE"


class TestAStoresNAME:
    """``_merchant_name`` -- **ruling#5046**, one rule for one store."""

    @pytest.mark.parametrize("stated, name", [
        # An order code: one run of capitals and digits against the star.
        ("Bookshop.com*4X7K20Q19", "Bookshop.com"),
        ("BOOKSHOP MKTPL*QZ90R11T5", "BOOKSHOP MKTPL"),
        ("BOOKSHOP MKTPL*2U", "BOOKSHOP MKTPL"),
        # A marked store number, wherever it stands.
        ("LUMBER BARN #0042", "LUMBER BARN"),
        ("LUMBER BARN #00042*", "LUMBER BARN"),
        ("ROAD STOP #0042 OUTSIDE", "ROAD STOP OUTSIDE"),
        # A bare number at the end: a store's, a phone's or a year.
        ("GROCER 1234", "GROCER"),
        ("QUALITY STOP 4", "QUALITY STOP"),
        ("BULLSEYE T-0042", "BULLSEYE"),
        ("GROCER.COM 8005550100", "GROCER.COM"),
        ("GROCER.COM 800-555-0100", "GROCER.COM"),
        ("Grocer+ Member 2026", "Grocer+ Member"),
        # Two additions on one name, in either order.
        ("LUMBER BARN #0042 8005550100", "LUMBER BARN"),
        ("GROCER 1234 #0042", "GROCER"),
        ("GROCER 1234 8005550100", "GROCER"),
        # More than one space before an addition.
        ("GROCER  1234", "GROCER"),
        ("LUMBER BARN   #0042", "LUMBER BARN"),
    ])
    def test_it_drops_what_is_not_the_name(self, stated, name):
        """The rule's key is the store; the line keeps the bank's full wording."""
        parsed = _parse(ofx.build([ofx.line(_MAR_9, "-5.00", stated)]))

        assert parsed.lines[0].merchant == name
        assert parsed.lines[0].description == stated

    @pytest.mark.parametrize("stated", [
        # A star with a NAME after it, in the three ways a real file has one.
        "PUB*PAPERBACKS", "KP *KITCHEN PARTS", "ROBOT* ROBOT SUB",
        # A card processor's prefix: the shop after it is the merchant, even
        # when its one word holds a digit.
        "SQ *CAFE9",
        # Digits that are part of a word, and names that are only a number.
        "7-ELEVEN", "76", "#0042", "B2B SUPPLY",
        "CAPITAL ONE MOBILE PYMT", "CREDIT-CASH BACK REWARD",
    ])
    def test_it_leaves_a_name_alone(self, stated):
        """The other direction: too eager a rule files one store under another."""
        parsed = _parse(ofx.build([ofx.line(_MAR_9, "-5.00", stated)]))

        assert parsed.lines[0].merchant == stated


class TestWhatItRefuses:
    """Each refusal is about ONE thing wrong in a file otherwise right."""

    def test_a_doctype_is_refused_before_the_file_is_parsed(self):
        """The nested-entity file that would fill the memory of a naive reader.

        Refused by its DOCTYPE, so nothing is expanded.  The message is the
        DOCTYPE's own and not the parser's, which is what says it came first.
        """
        bomb = "".join(
            f'<!ENTITY e{n} "{f"&e{n - 1};" * 10 if n else "ha"}">'
            for n in range(10)
        )

        with pytest.raises(StatementParseError, match="document type"):
            _parse(_with("<OFX>", f"<!DOCTYPE OFX [{bomb}]><OFX>&e9;"))

    @pytest.mark.parametrize("payload, said", [
        (b"\xff\xfe\x00", "not text"),
        (b"<OFX>\x00</OFX>", "binary data"),
        # The older OFX most banks still write is not XML at all.
        (b"OFXHEADER:100\nDATA:OFXSGML\n\n<OFX><SIGNONMSGSRSV1>", "as OFX"),
        (b"Transaction Date,Posted Date,Card No.\n", "as OFX"),
        (b"", "as OFX"),
    ])
    def test_a_file_that_is_not_ofx_xml(self, payload, said):
        """Every one of these says what to download instead."""
        with pytest.raises(StatementParseError, match=said):
            _parse(payload)

    @pytest.mark.parametrize("old, new, said", [
        ("<ORG>C1</ORG>", "<ORG>FIRST BANK</ORG>", "holds 'FIRST BANK'"),
        ("<ORG>C1</ORG>", "", "holds ''"),
        ("CREDITCARDMSGSRSV1", "INVSTMTMSGSRSV1", "holds 0 card statements"),
        ("<CURDEF>USD</CURDEF>", "<CURDEF>CAD</CURDEF>", "are in CAD"),
        (
            f"<ACCTID>{ofx.LAST_FOUR}</ACCTID>", "<ACCTID>CARD-A</ACCTID>",
            "'CARD-A'",
        ),
    ])
    def test_a_file_that_is_not_this_cards(self, old, new, said):
        """Another bank may sign what is owed the other way, so none is assumed."""
        with pytest.raises(StatementParseError, match=said):
            _parse(_with(old, new))

    def test_a_bank_accounts_statement_is_refused(self):
        """Capital One's own checking download, which says ``C1`` too.

        ``SourceAdapter.for_a_card`` promises the door that this reader refuses
        a file of the other kind.
        """
        payload = _with("CCSTMTRS", "STMTRS").replace(
            b"CREDITCARDMSGSRSV1", b"BANKMSGSRSV1",
        )

        with pytest.raises(StatementParseError, match="bank account's"):
            _parse(payload)

    def test_two_cards_in_one_file_are_refused(self):
        """One import records one account, so which card's would be a guess."""
        payload = ofx.build(_LINES).decode()
        start = payload.index("<CCSTMTTRNRS>")
        end = payload.index("</CCSTMTTRNRS>") + len("</CCSTMTTRNRS>")
        twice = payload[:end] + payload[start:end] + payload[end:]

        with pytest.raises(StatementParseError, match="holds 2 card"):
            _parse(twice.encode())

    @pytest.mark.parametrize("tag, value", [
        ("CURDEF", "USD"), ("ACCTID", ofx.LAST_FOUR),
        ("DTSTART", "20260301000000.000"), ("DTEND", "20260331000000.000"),
        ("DTPOSTED", "20260309000000.000"), ("DTUSER", "20260309000000.000"),
        ("TRNAMT", "-5.00"), ("FITID", "A1"), ("NAME", "GROCER"),
        ("BALAMT", "-100.00"),
    ])
    @pytest.mark.parametrize("shape, said", [
        ("", "states {tag} 0 times"),
        ("<{tag}>{value}</{tag}><{tag}>{value}</{tag}>", "states {tag} 2 times"),
        ("<{tag}> </{tag}>", "leaves {tag} blank"),
    ])
    def test_a_field_missing_repeated_or_blank_is_named(
        self, tag, value, shape, said,
    ):
        """No field has a default: a file that lost one was not read whole."""
        lines = [ofx.line(_MAR_9, "-5.00", "GROCER", line_id="A1")]

        with pytest.raises(StatementParseError, match=said.format(tag=tag)):
            _parse(_with(
                f"<{tag}>{value}</{tag}>",
                shape.format(tag=tag, value=value), lines,
            ))

    @pytest.mark.parametrize("block", [
        "CCACCTFROM", "BANKTRANLIST", "LEDGERBAL",
    ])
    def test_a_block_that_is_missing_is_named(self, block):
        """The three the per-field cases reach through."""
        with pytest.raises(StatementParseError, match=f"{block} 0 times"):
            _parse(_with(block, f"X{block}"))

    @pytest.mark.parametrize("stamp", [
        "20260309", "2026-03-09", "20260309000000", "202603900000.000",
        # A digit short, which ``strptime`` alone would read as January 1.
        "2026011000000.000",
        # The right length and no such day, and a year no statement has.
        "20260230000000.000", "20261301000000.000", "00010101000000.000",
        "next Tuesday",
    ])
    @pytest.mark.parametrize("tag, value", [
        ("DTPOSTED", "20260309000000.000"), ("DTEND", "20260331000000.000"),
        ("DTASOF", "20260401013000.250"),
    ])
    def test_a_malformed_date_is_named(self, tag, value, stamp):
        """The tag and what it holds, wherever in the file it stands."""
        lines = [ofx.line(_MAR_9, "-5.00", "GROCER")]

        with pytest.raises(StatementParseError) as caught:
            _parse(_with(f"<{tag}>{value}", f"<{tag}>{stamp}", lines))

        assert f"states {tag} as '{stamp}'" in str(caught.value)

    @pytest.mark.parametrize("tag", ["DTPOSTED", "DTUSER"])
    def test_a_day_with_a_time_on_it_is_refused(self, tag):
        """Its zone is unstated, so the day it falls on would be a guess."""
        lines = [ofx.line(_MAR_9, "-5.00", "GROCER")]

        with pytest.raises(
            StatementParseError, match=f"{tag} with a time of day, 2026-03-09 2",
        ):
            _parse(_with(
                f"<{tag}>20260309000000", f"<{tag}>20260309233000", lines,
            ))

    @pytest.mark.parametrize("amount, said", [
        ("-5,00", "not an amount: '-5,00'"),
        ("$5.00", "not an amount"),
        ("five", "not an amount"),
        ("NaN", "not a real number"),
        ("10000000000.00", "too large"),
        ("9999999999.995", "too large"),
        ("1E+30", "too large"),
        ("1E+9999999", "too large"),
        ("0.00", "moves no money"),
        ("-0.004", "moves no money"),
    ])
    def test_an_amount_that_cannot_be_recorded_is_refused(self, amount, said):
        """``-5,00`` is the one that matters: OFX lets a comma be a decimal
        point, so dropping it as a thousands mark would record 500.00."""
        with pytest.raises(StatementParseError, match=said):
            _parse(_with(
                "<TRNAMT>-5.00", f"<TRNAMT>{amount}",
                [ofx.line(_MAR_9, "-5.00", "GROCER")],
            ))

    @pytest.mark.parametrize("tag, value", [("NAME", "GROCER"), ("FITID", "A1")])
    def test_a_text_longer_than_its_column_is_refused(self, tag, value):
        """64 fits the bank id's column and 65 would be a database error."""
        lines = [ofx.line(_MAR_9, "-5.00", "GROCER", line_id="A1")]
        fits = f"<{tag}>{'X' * 64}"

        assert len(_parse(_with(f"<{tag}>{value}", fits, lines)).lines) == 1
        with pytest.raises(StatementParseError, match="65 characters long"):
            _parse(_with(f"<{tag}>{value}", f"{fits}X", lines))

    def test_a_file_past_the_line_limit_is_refused(self, monkeypatch):
        """The limit lowered to two, so the case holds three lines and not 20,001."""
        monkeypatch.setattr(_payload, "MAX_LINES", 2)

        with pytest.raises(StatementParseError, match="more than 2 trans"):
            _parse(ofx.build(_LINES))
        assert len(_parse(ofx.build(_LINES[:2])).lines) == 2

    def test_every_refusal_says_nothing_was_imported(self):
        """And what to do about it, since a bank's file is not the owner's to fix."""
        with pytest.raises(StatementParseError) as caught:
            _parse(_with("<ORG>C1</ORG>", "<ORG>FIRST BANK</ORG>"))

        assert str(caught.value).endswith(
            "Nothing was imported.  Download the card's transactions from "
            "Capital One again, as OFX."
        )
