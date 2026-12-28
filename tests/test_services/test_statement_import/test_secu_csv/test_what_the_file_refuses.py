"""What the adapter refuses, and what the file's own summary and balance say of it."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.statement_import import StatementParseError, parse_statement

from tests.test_services.test_statement_import import _csv_builder as build

from ._helpers import _SOURCE, _ENTRIES, _payload


class TestItRefusesTheSummaryRowAsATransaction:
    """The TOTALS row is not a line, and reading it as one fabricates money."""

    def test_the_summary_is_not_imported_as_a_line(self):
        """Three data rows plus a summary must yield three lines, not four."""
        payload, _ = _payload()

        lines = parse_statement(_SOURCE, payload).lines

        assert len(lines) == 3

    def test_a_summary_row_CARRYING_A_DATE_is_still_not_a_line(self):
        """The control that actually grades the guard, and it had to be found.

        The first version of this test fed a summary with an EMPTY date, which
        the blank-date skip already dropped -- so an adversarial review deleted
        ``_is_totals_row`` entirely and the test still passed.  A summary that
        carries a date is the only shape that reaches the predicate, and it is
        what "keyed on the marker, not on position" has to mean.  If it were
        read as a transaction it would import a fabricated ``+$43,597.96`` /
        ``-$43,213.56`` movement that every later stage would treat as a bank
        fact.
        """
        rows = build.chained("100.00", _ENTRIES)
        summary = build.totals_row(rows)
        summary[0] = "03/05/2026"

        lines = parse_statement(
            _SOURCE, build.build(rows, totals=summary),
        ).lines

        assert len(lines) == 3
        assert all(line.amount != Decimal("1500.00") for line in lines[:1])
        assert not any(
            line.posted_on == date(2026, 3, 5) for line in lines
        )

    def test_a_data_row_filling_both_money_columns_is_refused(self):
        """Both columns filled is the SUMMARY's shape, so a data row in that
        state means the summary was not recognised -- and continuing would
        import whichever cell the adapter happened to prefer."""
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[8] = "10.00"
        payload = build.build([bad])

        with pytest.raises(StatementParseError, match="BOTH"):
            parse_statement(_SOURCE, payload)

    def test_a_data_row_filling_neither_money_column_is_refused(self):
        """A line stating no amount is not a movement, and is not invented."""
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[9] = ""
        payload = build.build([bad])

        with pytest.raises(StatementParseError, match="NEITHER"):
            parse_statement(_SOURCE, payload)


class TestItGradesTheParseAgainstTheFilesOwnSummary:
    """Three equalities, each catching what the others cannot."""

    def test_a_wrong_item_count_is_refused(self):
        """Catches a dropped or duplicated row."""
        rows = build.chained("100.00", _ENTRIES)
        payload = build.build(
            rows, totals=build.totals_row(rows, item_count=99),
        )

        with pytest.raises(StatementParseError, match="99 items"):
            parse_statement(_SOURCE, payload)

    def test_a_wrong_credit_total_is_refused(self):
        """Catches money IN read with the wrong sign or dropped."""
        rows = build.chained("100.00", _ENTRIES)
        payload = build.build(
            rows, totals=build.totals_row(rows, credit="9999.00"),
        )

        with pytest.raises(StatementParseError, match="came in"):
            parse_statement(_SOURCE, payload)

    def test_a_wrong_debit_total_is_refused(self):
        """Catches money OUT read with the wrong sign or dropped."""
        rows = build.chained("100.00", _ENTRIES)
        payload = build.build(
            rows, totals=build.totals_row(rows, debit="-9999.00"),
        )

        with pytest.raises(StatementParseError, match="went out"):
            parse_statement(_SOURCE, payload)

    def test_a_file_with_no_summary_is_REFUSED(self):
        """The summary is REQUIRED, and a truncated download is why.

        It is the only cross-check that survives when the running-balance
        option is not ticked -- which is the default export -- and it is the
        LAST ROW of the file, so an interrupted download loses exactly the row
        that would have caught the lines it also lost.  All six of the
        developer's real exports carry it.
        """
        rows = build.chained("100.00", _ENTRIES)

        with pytest.raises(StatementParseError, match="no 'Totals:' summary"):
            parse_statement(_SOURCE, build.build(rows, with_totals=False))

    def test_a_TRUNCATED_file_is_refused_by_the_missing_summary(self):
        """The shape the requirement exists for, end to end.

        A download cut short loses its trailing rows AND its summary; without
        the requirement it parses cleanly and reports success over a statement
        that is missing movements.
        """
        rows = build.chained("100.00", _ENTRIES)
        truncated = build.build(rows, with_totals=False)
        truncated = truncated[:truncated.rindex(b"\n", 0, len(truncated) - 1)]

        with pytest.raises(StatementParseError):
            parse_statement(_SOURCE, truncated)

    def test_a_summary_whose_count_is_not_a_number_is_refused(self):
        """A summary that cannot be read is not silently treated as absent."""
        rows = build.chained("100.00", _ENTRIES)
        summary = build.totals_row(rows)
        summary[7] = "lots of items"

        with pytest.raises(StatementParseError, match="not a count"):
            parse_statement(_SOURCE, build.build(rows, totals=summary))


class TestItRefusesWhatIsNotAFiniteAmount:
    """``Decimal("NaN")`` does not raise on its own, and that is the hole."""

    def test_NaN_is_refused(self):
        """The measured critical defect: NaN passed every arm and committed.

        ``Decimal("NaN")`` constructs without raising AND survives
        ``round_money``'s quantize, so before the finiteness check a file
        stating NaN was accepted into a money column.  It then compares equal
        to nothing (invisible to every matcher), makes ``SUM()`` over the
        account NaN, and raises ``InvalidOperation`` inside the display macro's
        ``value < 0`` -- so the page 500s on every later load, permanently,
        with no in-app way to remove the row.
        """
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[8], bad[9] = "NaN", ""

        with pytest.raises(StatementParseError, match="not a real number"):
            parse_statement(_SOURCE, build.build([bad]))

    def test_infinity_is_refused(self):
        """Its siblings raise on construction; asserted so both arms are held."""
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[9] = "-Infinity"

        with pytest.raises(StatementParseError):
            parse_statement(_SOURCE, build.build([bad]))

    def test_a_sub_cent_amount_rounds_HALF_UP(self):
        """The whole reason ``_money`` calls ``round_money``, finally graded.

        SECU's OFX writes six decimal places (``-165.220000``), so a sub-cent
        figure is a real possibility -- and Python's default is banker's
        rounding, which would send ``-165.225`` to ``-165.22``.  The app's rule
        is ROUND_HALF_UP.
        """
        rows = [build.row(date(2026, 3, 2), "-1.00", "X", running="99.00")]
        rows[0][9] = "-165.225"
        summary = build.totals_row(rows, credit="0.00", debit="-165.23")

        lines = parse_statement(
            _SOURCE, build.build(rows, totals=summary),
        ).lines

        assert lines[0].amount == Decimal("-165.23")


class TestItRefusesAFileItCannotTrust:
    """Everything that is not a SECU transaction export."""

    def test_a_file_with_no_header_row_is_refused(self):
        """A different bank's export, or the wrong file entirely."""
        payload = b"one,two,three\r\n1,2,3\r\n"

        with pytest.raises(StatementParseError, match="no transaction header"):
            parse_statement(_SOURCE, payload)

    def test_a_file_with_no_transactions_is_refused(self):
        """Headers alone are not a statement."""
        payload = build.build([], with_totals=False)

        with pytest.raises(StatementParseError, match="no transactions"):
            parse_statement(_SOURCE, payload)

    def test_a_row_whose_date_is_not_a_date_is_refused(self):
        """Refused rather than skipped: a skipped row is a missing movement."""
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[0] = "the second of March"

        with pytest.raises(StatementParseError, match="not a date"):
            parse_statement(_SOURCE, build.build([bad]))

    def test_a_row_whose_amount_is_not_a_number_is_refused(self):
        """Same reason: a movement that cannot be read is not one to drop."""
        bad = build.row(date(2026, 3, 2), "-25.00", "ODD", running="75.00")
        bad[9] = "twenty five dollars"

        with pytest.raises(StatementParseError, match="not an amount"):
            parse_statement(_SOURCE, build.build([bad]))

    def test_a_file_mixing_two_accounts_is_refused(self):
        """An import records ONE account; a mixed file would split silently."""
        rows = [
            build.row(date(2026, 3, 2), "-25.00", "A", running="75.00"),
            build.row(
                date(2026, 3, 1), "-10.00", "B", running="100.00",
                account_number="******9999", account_name="Savings",
            ),
        ]

        with pytest.raises(StatementParseError, match="mixes 2 accounts"):
            parse_statement(_SOURCE, build.build(rows))

    def test_a_file_out_of_DATE_ORDER_is_refused(self):
        """Chronological order is a precondition of three separate things.

        The chain is a prefix sum, the identity ordinal is positional, and the
        import's own span is derived from the days -- and until this check
        existed the order was stated in three docstrings and enforced nowhere,
        resting entirely on the file being newest-first.  A user who opens the
        CSV in a spreadsheet, sorts it and re-saves is the ordinary way that
        stops being true, and the 10-column export has no chain to catch it.
        """
        rows = build.chained("100.00", _ENTRIES, with_running=False)
        rows[0], rows[2] = rows[2], rows[0]

        with pytest.raises(StatementParseError, match="not in date order"):
            parse_statement(_SOURCE, build.build(rows))

    def test_a_blank_account_number_is_refused(self):
        """An empty string is not an identity, and it would be permanent.

        Recorded once, it claims the empty string for this account forever and
        every later import of a real file is refused as a mismatch -- with no
        door in the app to correct it.
        """
        rows = build.chained("100.00", _ENTRIES, account_number="")

        with pytest.raises(StatementParseError, match="which account"):
            parse_statement(_SOURCE, build.build(rows))

    def test_a_NUL_byte_is_refused_as_a_sentence_not_a_500(self):
        """It survives decode and csv, then fails deep inside the driver.

        psycopg2 raised a ``ValueError``, which is not a ``SQLAlchemyError``,
        so it escaped the route's handlers as a 500; psycopg 3 (plan step
        balance:X-dj) raises a ``DataError`` those handlers turn into a
        generic failure.  Neither is a message the uploader can act on.
        """
        payload, _ = _payload()

        with pytest.raises(StatementParseError, match="binary data"):
            parse_statement(_SOURCE, payload.replace(b"COFFEE", b"COF\x00EE"))

    def test_a_file_that_is_not_text_is_refused(self):
        """A PDF or an image, uploaded by mistake."""
        with pytest.raises(StatementParseError, match="not text"):
            parse_statement(_SOURCE, b"\xff\xfe\x00\x80\x81\x8f")

    def test_an_unsupported_source_is_refused(self):
        """The registry answers rather than defaulting to some parser.

        A member with a ref row but no adapter is the state a later leaf
        creates when it seeds a source ahead of writing its reader, and it must
        refuse by NAME rather than read the file with the wrong parser.
        """
        class _Unwired:  # pylint: disable=too-few-public-methods
            """A source member the registry has no parser for."""

            value = "not_a_real_adapter"

        with pytest.raises(StatementParseError, match="no importer"):
            parse_statement(_Unwired(), b"")


class TestTheBalanceTheFileClaimsAboutItself:
    """The ``Balance as of`` preamble: read, refused, or honestly absent.

    **The only cross-check available to a file carrying no running balance**,
    which is every export the developer's bank has produced since 2026-07.  It
    is RECORDED and never gated on: this module's own docstring measures that
    the figure can LAG its own lines -- the 2026-08-16 export stated
    ``$4,747.63``, which was 08-13's closing balance, while listing two 08-14
    lines worth ``-$1,006.72`` -- so a file whose header disagrees with its
    contents is an ordinary file.

    What IS refused is a header the adapter cannot read, because the
    alternative is a cross-check that quietly stops running.  Every case below
    reached the app's 500 page or was silently dropped before 2026-08-22; found
    by adversarial robustness review.
    """

    def test_the_claim_and_its_day_are_both_read(self):
        """The ordinary case, from the builder's own preamble."""
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]

        parsed = parse_statement(
            _SOURCE,
            build.build(rows, balance_as_of="08/16/2026",
                        stated_balance="2501.31"),
        )

        assert parsed.stated_balance == Decimal("2501.31")
        assert parsed.stated_balance_on == date(2026, 8, 16)

    def test_a_file_stating_no_balance_states_NEITHER_half(self):
        """An absent header is not an error; it is the absence of a claim.

        Both halves go together or neither does -- a figure with no day
        asserts nothing about an account, and the database says so too
        (``ck_statement_imports_stated_balance_paired``).
        """
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]
        payload = build.build(rows)
        without = b"\n".join(
            line for line in payload.split(b"\n")
            if not line.startswith(b"Balance as of")
        )

        parsed = parse_statement(_SOURCE, without)

        assert parsed.stated_balance is None
        assert parsed.stated_balance_on is None
        assert len(parsed.lines) == 1

    @pytest.mark.parametrize("day", ["13/45/2026", "02/30/2026", "00/00/0000"])
    def test_a_day_that_is_not_a_date_REFUSES_the_file(self, day):
        """``strptime`` raises a bare ValueError the door does not catch.

        So each of these reached the 500 handler rather than the importer's own
        message, on a file the owner could not tell was malformed.
        """
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]

        with pytest.raises(StatementParseError, match="not a date"):
            parse_statement(_SOURCE, build.build(rows, balance_as_of=day))

    def test_a_SINGLE_DIGIT_day_is_read_rather_than_dropped(self):
        """``strptime`` accepts ``8/2/2026`` everywhere else in this adapter.

        A strict two-digit pattern made a stated header indistinguishable from
        an absent one -- the silent drop this class exists to refuse.
        """
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]

        parsed = parse_statement(
            _SOURCE, build.build(rows, balance_as_of="8/2/2026"),
        )

        assert parsed.stated_balance_on == date(2026, 8, 2)

    def test_a_figure_with_a_THOUSANDS_SEPARATOR_is_read(self):
        """``$2,501.31`` is what a bank writes; it refused the whole file."""
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]

        parsed = parse_statement(
            _SOURCE, build.build(rows, stated_balance="$2,501.31"),
        )

        assert parsed.stated_balance == Decimal("2501.31")

    def test_a_figure_too_large_to_store_REFUSES_the_file(self):
        """``round_money``'s quantize raised outside every handler here.

        ``1E+30`` is finite, so the NaN guard passes it through to a
        ``quantize`` that raises ``InvalidOperation`` -- a 500 rather than a
        refusal, reachable from every money cell this adapter reads.
        """
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]

        with pytest.raises(StatementParseError, match="too large"):
            parse_statement(
                _SOURCE, build.build(rows, stated_balance="1E+30"),
            )

    def test_a_file_stating_its_balance_TWICE_is_refused(self):
        """Taking the first would be a coin toss about money.

        The module's own measurement is that one of these can lag the file, so
        "the first" is not a safe default.  The neighbouring rule refuses a
        file naming two accounts for the same reason.
        """
        rows = [build.row(date(2026, 8, 16), "-25.00", "POS COFFEE")]
        payload = build.build(rows)
        doubled = payload.replace(
            b"Balance as of 08/16/2026,1000.00",
            b"Balance as of 08/13/2026,4747.63\nBalance as of 08/16/2026,1000.00",
        )

        with pytest.raises(StatementParseError, match="states its balance"):
            parse_statement(_SOURCE, doubled)

    def test_a_balance_line_BELOW_the_header_is_a_transaction_and_not_a_claim(
        self,
    ):
        """The search is bounded ABOVE the header on purpose.

        Below it every row is a transaction, so a description reading
        ``Balance as of ...`` is the owner's own text and must not be read as
        the account's balance.
        """
        rows = [build.row(date(2026, 8, 16), "-25.00",
                          "Balance as of 01/01/2000")]

        parsed = parse_statement(
            _SOURCE, build.build(rows, balance_as_of="08/16/2026",
                                 stated_balance="1000.00"),
        )

        assert parsed.stated_balance_on == date(2026, 8, 16)
