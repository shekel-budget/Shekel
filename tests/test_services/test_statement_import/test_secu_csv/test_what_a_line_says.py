"""What the adapter records of a well-formed export: its lines, columns, days and merchants."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.statement_import import StatementParseError, parse_statement

from tests.test_services.test_statement_import import _csv_builder as build

from ._helpers import _SOURCE, _ENTRIES, _payload


class TestItReadsAWellFormedExport:
    """The ordinary case, in the shape SECU actually writes."""

    def test_it_returns_every_line_and_the_account(self):
        """Three data rows in, three lines out, plus the masked account."""
        payload, _ = _payload()

        parsed = parse_statement(_SOURCE, payload)

        assert parsed.external_account_id == build.ACCOUNT_IDENTITY
        assert len(parsed.lines) == 3

    def test_it_returns_lines_in_chronological_order(self):
        """The file is newest-first; every consumer needs oldest-first.

        The reversal is load-bearing rather than cosmetic: the running-balance
        chain is a prefix sum, so a file left in its own order fails on every
        pair, and the identity ordinal is positional.
        """
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert [line.posted_on for line in lines] == [
            date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4),
        ]

    def test_a_debit_is_negative_and_a_credit_is_positive(self):
        """The sign convention is the bank's own, with no inversion applied.

        SECU pre-signs the Debit column, so the adapter takes whichever of the
        two cells is filled.  Getting this backwards would invert every
        movement while leaving the file parseable, which is why it is asserted
        on both directions rather than on a total.
        """
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert lines[0].amount == Decimal("-25.00")
        assert lines[1].amount == Decimal("1500.00")
        assert lines[2].amount == Decimal("-40.81")

    def test_amounts_are_decimal_never_float(self):
        """Money crosses the boundary as Decimal, per the coding standard."""
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert all(isinstance(line.amount, Decimal) for line in lines)
        assert all(
            isinstance(line.running_balance, Decimal) for line in lines
        )

    def test_it_carries_the_running_balance_through(self):
        """The self-check's input survives the parse."""
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert [line.running_balance for line in lines] == [
            Decimal("75.00"), Decimal("1575.00"), Decimal("1534.19"),
        ]

    def test_it_carries_the_banks_category_as_provenance(self):
        """The bank's own category is kept, and it is not a Shekel category."""
        rows = [build.row(
            date(2026, 3, 2), "-25.00", "POINT OF SALE DEBIT L340 COFFEE",
            category="Food/Coffee Shops", running="75.00",
        )]
        payload = build.build(rows)

        lines = parse_statement(_SOURCE, payload).lines

        assert lines[0].source_category == "Food/Coffee Shops"

    def test_a_line_with_no_category_carries_none_not_empty_string(self):
        """Absence is ``None``, so a reader cannot mistake "" for a category."""
        rows = [build.row(
            date(2026, 3, 2), "-25.00", "SOMETHING", running="75.00",
        )]

        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert lines[0].source_category is None

    def test_a_line_stating_no_transaction_day_records_none(self):
        """The NULL is the source saying so, not the adapter not knowing.

        It held a COPY of ``posted_on`` until plan step X-f6a-3a, which is what
        made it useless: no reader could tell an observed swipe day from a
        restatement of the clearing day.  A match writes this day onto a
        matched purchase's ``purchased_on`` (ruling **R-FW**), so a copy would
        record every card purchase as made on the day it cleared.
        """
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert all(line.transaction_on is None for line in lines)

    def test_this_source_carries_no_external_id(self):
        """The CSV has no FITID, and the shape says so rather than faking one."""
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert all(line.external_id is None for line in lines)

    def test_a_memo_is_appended_to_the_description(self):
        """A memo is rare but must not be silently dropped."""
        rows = [build.row(
            date(2026, 3, 2), "-25.00", "CHECK 1234", memo="birthday",
            running="75.00",
        )]

        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert lines[0].description == "CHECK 1234 | birthday"

    def test_a_long_description_is_truncated_to_the_column(self):
        """200 characters is the column; a longer bank string must still land."""
        rows = [build.row(
            date(2026, 3, 2), "-25.00", "X" * 400, running="75.00",
        )]

        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert len(lines[0].description) == 200

    def test_a_file_without_the_running_balance_column_still_parses(self):
        """The column is an export OPTION, so its absence is legal.

        What it costs is the self-check, not the import -- which is why the
        page asks for it rather than the parser requiring it.
        """
        rows = [
            build.row(date(2026, 3, 2), "-25.00", "COFFEE")[:10],
            build.row(date(2026, 3, 1), "-10.00", "TEA")[:10],
        ]
        payload = build.build(
            rows, totals=build.totals_row(rows)[:10],
            header=build.HEADER[:10],
        )

        lines = parse_statement(_SOURCE, payload).lines

        assert [line.running_balance for line in lines] == [None, None]


class TestItBindsColumnsByName:
    """SECU's two balance options share an index and mean different things."""

    def test_a_daily_balance_export_is_refused_by_name(self):
        """Measured: index 10 is ``Running Balance`` in one real export and
        ``Daily Balance`` in another, where the latter is written only on each
        day's last line.  Read positionally, one is silently taken for the
        other -- and on a span whose days each hold one transaction it would
        pass every check while meaning something else.
        """
        header = list(build.HEADER)
        header[10] = "Daily Balance"
        rows = build.chained("100.00", _ENTRIES)

        with pytest.raises(StatementParseError, match="Daily Balance"):
            parse_statement(_SOURCE, build.build(rows, header=header))

    def test_a_missing_required_column_names_itself(self):
        """A header short of a column this adapter reads is not this export."""
        header = [name for name in build.HEADER if name != "Category"]
        rows = [r[:6] + r[7:] for r in build.chained("100.00", _ENTRIES)]

        with pytest.raises(StatementParseError, match="Category"):
            parse_statement(_SOURCE, build.build(rows, header=header))

    def test_columns_in_a_different_order_still_read_correctly(self):
        """Binding by name is what makes this true rather than lucky."""
        order = [1, 0] + list(range(2, 11))
        header = [build.HEADER[i] for i in order]
        rows = [[r[i] for i in order]
                for r in build.chained("100.00", _ENTRIES)]
        summary = [build.totals_row(build.chained("100.00", _ENTRIES))[i]
                   for i in order]

        parsed = parse_statement(
            _SOURCE, build.build(rows, totals=summary, header=header),
        )

        assert parsed.external_account_id == build.ACCOUNT_IDENTITY
        assert [line.amount for line in parsed.lines] == [
            Decimal("-25.00"), Decimal("1500.00"), Decimal("-40.81"),
        ]


class TestItRecordsTheDayTheBankSTATED:
    """``DATE MM-DD`` inside a card line's description, parsed or refused.

    Plan step **bank_import:X-f6a-3a**, ruling **R-FW**.  SECU concatenates a
    fixed transaction-day field into the description of every card line, and it
    is the ONLY place either of this bank's formats carries the day a swipe
    happened: the OFX's structured ``DTUSER`` equals ``DTPOSTED`` on 359 of its
    361 lines and is one day LATER on the other two.  So the choice is not
    between a parsed day and a stated one; it is between the stated day and
    nothing.

    **Why it matters that this is right**: an accepted match writes this day
    onto a matched purchase's ``purchased_on``.  Reading the token wrongly
    would re-date a real purchase, and reading the POSTING day instead would
    record every card purchase as having been made on the day it cleared.

    Measured over the developer's own 2026-08-16 export: 182 of 361 lines carry
    exactly one token, every one derivable, gaps of 0-4 days, 2 genuine year
    rollovers, and 0 lines carrying two tokens.
    """

    @staticmethod
    def _one(day, description):
        """Return the single parsed line of a file holding just this row."""
        rows = build.chained("100.00", [(day, "-25.00", description)])
        lines = parse_statement(_SOURCE, build.build(rows)).lines
        return lines[0]

    def test_it_reads_the_stated_day(self):
        """The ordinary card line: posted a day after the swipe."""
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 08-13 Amazon.com*5H2RA5V",
        )

        assert line.transaction_on == date(2026, 8, 13)

    def test_it_reads_a_day_stated_as_the_posting_day(self):
        """Equal is a real answer, not a reason to record NONE.

        25 of the developer's 182 stated days equal their posting day.  The
        NULL means *the source states none*, so a stated day that happens to
        agree must still be recorded as stated.
        """
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 08-14 Amazon.com*5H2RA5V",
        )

        assert line.transaction_on == date(2026, 8, 14)

    def test_it_rolls_the_year_back_over_new_year(self):
        """The token states no year, and January lines state December days.

        Both of the developer's real rollovers are this line: posted
        2026-01-02, stating ``DATE 12-31``.  Reading the year off the posting
        day alone would date the purchase eleven months into the FUTURE, which
        ``entry_service`` would then refuse as a purchase that has not happened.
        """
        line = self._one(
            date(2026, 1, 2),
            "POINT OF SALE DEBIT L340 DATE 12-31 BJS.COM #5490",
        )

        assert line.transaction_on == date(2025, 12, 31)

    def test_a_line_stating_nothing_records_none(self):
        """Most non-card lines state no transaction day at all."""
        line = self._one(
            date(2026, 8, 14),
            "ACH DEBIT CAPITAL ONE      MOBILE PMT 026226009042739",
        )

        assert line.transaction_on is None

    def test_two_stated_days_record_none(self):
        """Which one is "the" transaction day would be a guess, so neither is.

        The stored description is a ``Description | Memo`` join, so a memo can
        carry its own date.  0 of the developer's 361 lines do, which is
        exactly why the rule has to be TOTAL rather than correct because
        today's data is tidy.
        """
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 08-13 KOBO DATE 08-11",
        )

        assert line.transaction_on is None

    def test_a_day_too_far_back_to_be_unambiguous_records_none(self):
        """The token carries no year, so its day is only readable near the post.

        A stated day that lands neither in the posted month nor the one before
        it cannot be resolved to a year without guessing -- and reading it
        anyway would drag a matched purchase months backwards into a closed pay
        period.  This is a statement about the TOKEN's ambiguity, not a
        tolerance on money.
        """
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 02-11 SOMETHING STALE",
        )

        assert line.transaction_on is None

    def test_the_stated_day_is_never_after_the_posting_day(self):
        """A future-looking token resolves backwards, never forwards.

        ``DATE 08-20`` on a line posted 08-14 is last year's 08-20 by the
        year rule -- and that is more than a month back, so it records NONE
        rather than a purchase made in the future.
        """
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 08-20 SOMETHING AHEAD",
        )

        assert line.transaction_on is None

    def test_a_date_in_the_memo_is_not_read_as_the_bank_stating_one(self):
        """A memo is the USER's free text; only the bank's cell states a day.

        The description column is where SECU puts its transaction-day field.
        A parse over the stored ``Description | Memo`` text would read a memo's
        own date as the bank's word -- and the two-token refusal above, written
        for exactly that hazard, only catches its two-token form.  Found by
        adversarial review 2026-08-18.
        """
        rows = [
            build.row(date(2026, 8, 14), "-25.00",
                      "POINT OF SALE DEBIT L340 KOBO",
                      memo="DATE 08-13", running="75.00"),
        ]
        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert lines[0].description.endswith("| DATE 08-13")
        assert lines[0].transaction_on is None

    def test_a_second_token_past_the_200_char_cut_still_refuses(self):
        """The two-token guard must not depend on a string length.

        The stored description is truncated to 200 characters; a guard that ran
        over the truncated text could see one token where the bank wrote two,
        turning a refused line into an accepted one.  Parsing the CELL removes
        the truncation from the guard's reach.
        """
        long_desc = (
            "POINT OF SALE DEBIT L340 DATE 08-13 " + "X" * 190 + " DATE 08-11"
        )
        rows = [build.row(date(2026, 8, 14), "-25.00", long_desc,
                          running="75.00")]
        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert len(lines[0].description) == 200
        assert lines[0].transaction_on is None

    def test_a_token_two_months_back_is_refused(self):
        """The month window's first REFUSED value, not a comfortable margin.

        A refusal test six months out passes whatever the bound is; this one
        fails the moment ``months_back <= 1`` is loosened by even one.  Found
        by adversarial test-quality review 2026-08-18.
        """
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 06-13 SOMETHING OLD",
        )

        assert line.transaction_on is None

    def test_a_token_one_month_back_is_accepted(self):
        """The last ACCEPTED value, so the bound is pinned from both sides."""
        line = self._one(
            date(2026, 8, 14),
            "POINT OF SALE DEBIT L340 DATE 07-16 SOMETHING RECENT",
        )

        assert line.transaction_on == date(2026, 7, 16)

    def test_february_29_in_a_year_that_has_none_is_refused(self):
        """The leap-day arm, which the year loop's own comment names.

        ``date(2026, 2, 29)`` raises, and the loop must move to the next
        candidate year rather than propagating it.  2025 has no 02-29 either,
        so the honest answer is ``None``.
        """
        line = self._one(
            date(2026, 3, 2),
            "POINT OF SALE DEBIT L340 DATE 02-29 LEAP",
        )

        assert line.transaction_on is None

    def test_february_29_in_a_year_that_has_one_is_read(self):
        """The control: the arm skips an impossible year, not a real day."""
        line = self._one(
            date(2028, 3, 1),
            "POINT OF SALE DEBIT L340 DATE 02-29 LEAP",
        )

        assert line.transaction_on == date(2028, 2, 29)

    def test_each_line_anchors_its_year_on_its_own_posting_day(self):
        """One file, two lines, two different years -- read per row.

        Every other test here parses a one-row file, so nothing graded that the
        year is anchored per LINE rather than once per import.  A file spanning
        a new year is the ordinary case for a year-to-date export, and it is
        where a per-file anchor would silently mis-date January.
        """
        rows = build.chained("100.00", [
            (date(2026, 1, 2), "-25.00",
             "POINT OF SALE DEBIT L340 DATE 12-31 BJS.COM"),
            (date(2026, 8, 14), "-25.00",
             "POINT OF SALE DEBIT L340 DATE 08-13 AMAZON"),
        ])
        lines = parse_statement(_SOURCE, build.build(rows)).lines

        assert [line.transaction_on for line in lines] == [
            date(2025, 12, 31), date(2026, 8, 13),
        ]


class TestItRecordsTheMerchantTheBankNAMES:
    """The parenthesised trailing token of the description CELL, or ``None``.

    Plan step **bank_import:X-f6a-3d**.  SECU appends its own normalized
    merchant at the end of every description cell -- ``BJS FUEL #9151
    25GARNER     NC (BJ's Fuel)`` -- on **361 of 361** of the developer's
    recorded lines, resolving to 59 distinct merchants, the longest 28
    characters.

    **Why it matters that this is right, and why it is a COLUMN.**  This string
    is the key a merchant destination policy is stated against, so a wrong
    value files a payment in the wrong envelope on every later statement.  It
    was a reader over the stored description
    (``statement_match._offers.merchant_of``) while its only consumer was a
    form's name box; a reader has to be TOTAL, and SECU's own OFX truncates 326
    of those 361 descriptions to the same 32 characters -- so a total reader
    would key one policy on that string and fire it on every merchant behind
    it.  ``None`` here keys nothing.
    """

    @staticmethod
    def _one(description, memo=""):
        """Return the single parsed line of a file holding just this row."""
        rows = [build.row(
            date(2026, 8, 14), "-25.00", description, memo=memo,
            running="75.00",
        )]
        lines = parse_statement(_SOURCE, build.build(rows)).lines
        return lines[0]

    def test_it_reads_the_merchant(self):
        """The ordinary card line, which is 361 of the developer's 361."""
        line = self._one(
            "POINT OF SALE DEBIT L340 BJS FUEL #9151 25GARNER     NC "
            "(BJ's Fuel)"
        )

        assert line.merchant == "BJ's Fuel"

    def test_a_line_naming_no_merchant_records_none(self):
        """The NULL is the source saying so, and it keys no policy.

        Not a fallback to the description: that fallback is what made the old
        reader unusable as a key, because a source with no merchant field gives
        every line the same truncated string.
        """
        line = self._one("ACH DEBIT GEICO            PREM COLL 026002003831385")

        assert line.merchant is None

    def test_the_merchant_is_read_from_the_cell_not_the_stored_text(self):
        """A memo's own parentheses are the USER's, not the bank's.

        The stored description is a ``Description | Memo`` join, so a memo
        ending "(anything)" would become the merchant -- and now the key a rule
        matches on.  Reading the CELL makes that unreachable rather than
        guarded against, which is the bound
        ``_stated_transaction_day`` learned to make structural on 2026-08-18.
        """
        line = self._one("CHECK 1234", memo="dinner (Patinos Super Bar)")

        assert line.description == "CHECK 1234 | dinner (Patinos Super Bar)"
        assert line.merchant is None

    def test_a_parenthesis_inside_the_banks_own_wording_is_not_the_merchant(
        self,
    ):
        """Only the TRAILING token is a candidate, so mid-string text is not.

        ``KOBO (US) INC`` is a real line of the developer's, and its ``(US)``
        is part of what the bank called the movement.  The pattern is anchored
        at the end of the cell, so the merchant here is the token SECU
        appended and not the one inside its own prose.
        """
        line = self._one(
            "POINT OF SALE DEBIT L340 DATE 01-03 KOBO (US) INC     "
            "180-036-8539 (Kobo Us Inc)"
        )

        assert line.merchant == "Kobo Us Inc"

    def test_a_trailing_parenthesis_that_is_the_whole_description_is_read(self):
        """``SECU FOUNDATION (Secu Foundation)`` is 8 of the developer's lines.

        A non-card line whose entire description is the bank's own words plus
        the token.  It names a merchant like any other.
        """
        line = self._one("SECU FOUNDATION (Secu Foundation)")

        assert line.merchant == "Secu Foundation"

    def test_a_blank_token_records_none_rather_than_a_blank_key(self):
        """An all-whitespace token is not a name, and here that is a KEY.

        A blank merchant would be a policy the owner could neither read on the
        screen nor restate.  ``ck_merchants_name_not_blank``
        says the same thing in the database, so the adapter and the table
        cannot drift.
        """
        line = self._one("POINT OF SALE DEBIT L340 SOMETHING (   )")

        assert line.merchant is None

    def test_a_token_longer_than_the_column_records_none(self):
        """The pattern's own bound is the column's, so no write can truncate.

        A truncated merchant would be a DIFFERENT key from the one the bank
        named, silently -- so a token too long to store is read as no merchant
        at all rather than as a shortened one.
        """
        line = self._one(
            "POINT OF SALE DEBIT L340 SOMETHING (" + "X" * 101 + ")"
        )

        assert line.merchant is None

    def test_the_merchant_is_read_from_the_untruncated_cell(self):
        """The stored description is cut to 200 characters; the cell is not.

        A merchant read after the cut would be missing on exactly the longest
        bank strings, so the token has to be read from the cell -- the same
        reason ``_stated_transaction_day`` is.
        """
        line = self._one(
            "POINT OF SALE DEBIT L340 " + "X" * 190 + " (Long Merchant)"
        )

        assert len(line.description) == 200
        assert line.merchant == "Long Merchant"
