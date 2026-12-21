"""The door that removes ONE recorded bank line, and its preview.

step#1241, finding#1458, ruling#5281.  The import refusals are about one LINE,
and the only undo was a whole IMPORT: a line goes only with the last import
showing it, so repairing one reworded line meant deleting every import that
showed it.  This door removes the line itself.

**What these grade, each as a property of the act and of its preview:**

* the line goes with every sighting, source id and skip it has, and every
  import that showed it STANDS, one line fewer;
* the match naming it is released whole, taking any row the review created
  from it, and a refusing release blocks the whole act;
* every placed balance worked out over its day is withdrawn, the imports' own
  among them, and the release names no import;
* a merchant only that line named, with no rule, is forgotten -- keyed by the
  LINE, so a merchant two imports' sightings of the one line name goes too;
* the preview the page reads says what the press does, figure for figure;
* the reworded line the import refusals are about is repaired end to end.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.models.anchor_release import AnchorRelease
from app.models.merchant import Merchant
from app.models.merchant_rule import MerchantRule
from app.models.statement_import import (
    AccountExternalIdentity,
    BankStatementLine,
    StatementImport,
)
from app.models.statement_match import StatementMatch
from app.services import entry_service, statement_match
from app.services.statement_import import (
    StatementLineConflict,
    bank_record,
    import_history,
    lines_posted_on,
    remove_line,
)
from app.services.statement_import._reads import orphan_merchants_by_import
from app.services.statement_match import matched_subjects

from tests._test_helpers import capture_sql_statements
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase_in_a_minted_envelope,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)
from tests.test_services.test_statement_import.test_record._helpers import _second_account

from . import _csv_builder as build
from ._id_builder import an_id
from .test_undo import _ENTRIES, _file, _import, _match, _placements, _rows


#: ``_ENTRIES`` with a second line on 03-02, oldest first as the builder
#: chains them.
_TWO_ON_THE_SECOND = [
    _ENTRIES[0],
    (date(2026, 3, 2), "-12.00", "POINT OF SALE DEBIT L340 BAKERY"),
    _ENTRIES[1],
]


def _line_on(db, day):
    """Return the one recorded line posted on *day*."""
    return db.session.query(BankStatementLine).filter(
        BankStatementLine.posted_on == day,
    ).one()


def _remove(seed_user, line_id):
    """Run the door for the seeded user's checking account."""
    return remove_line(line_id, seed_user["user"].id, seed_user["account"].id)


def _preview(db, seed_user, line_id):
    """Return the page's preview of removing *line_id*, off its day's page."""
    day = db.session.get(BankStatementLine, line_id).posted_on
    return {
        recorded.line.id: recorded.removal
        for recorded in lines_posted_on(
            seed_user["user"].id, seed_user["account"].id, day,
        )
    }[line_id]


def _in_file(seed_user):
    """Return ``{file_name: line_count}`` off the imports table's first page."""
    account_id = seed_user["account"].id
    page = import_history(
        seed_user["user"].id, account_id, bank_record(account_id),
    )
    return {record.file_name: record.line_count for record in page.records}


class TestTheLineGoesAndTheImportsStand:
    """The line, everything that hangs off it, and nothing else."""

    def test_every_sighting_goes_and_each_import_stands_one_line_fewer(
        self, app, db, seed_user,
    ):
        """Two imports showed both lines; one line goes from both.

        The 03-02 line holds one sighting per import, so the receipt counts
        two, and each import's line count on the imports table drops from 2
        to 1 while both imports stand.  The 03-04 line is untouched.
        """
        _import(seed_user)
        _import(seed_user, file_name="again.csv")
        assert _in_file(seed_user) == {"statement.csv": 2, "again.csv": 2}
        doomed = _line_on(db, date(2026, 3, 2)).id

        removal = _remove(seed_user, doomed)

        assert removal.imports == 2
        assert _rows(db, "budget.bank_statement_lines", "id", doomed) == 0
        assert _rows(
            db, "budget.statement_line_sightings", "line_id", doomed,
        ) == 0
        assert db.session.query(StatementImport).count() == 2
        assert _in_file(seed_user) == {"statement.csv": 1, "again.csv": 1}
        assert [line.posted_on for line in db.session.query(
            BankStatementLine,
        ).all()] == [date(2026, 3, 4)]

    def test_the_receipt_names_the_line_it_removed(self, app, db, seed_user):
        """Read before the row went, because afterwards it is gone."""
        _import(seed_user)
        doomed = _line_on(db, date(2026, 3, 4)).id

        removal = _remove(seed_user, doomed)

        assert removal.line_id == doomed
        assert removal.posted_on == date(2026, 3, 4)
        assert removal.amount == Decimal("-40.81")
        assert removal.description == (
            "POINT OF SALE DEBIT L340 FOOD LION (Food Lion)"
        )

    def test_its_source_id_goes_with_it(self, app, db, seed_user):
        """``fk_line_source_ids_line_account`` CASCADE, through this door."""
        statement = an_import(seed_user)
        line = a_bank_line(seed_user, statement)
        an_id(line, statement.source_id, "FITID-1")
        line_id = line.id
        assert _rows(db, "budget.line_source_ids", "line_id", line_id) == 1

        _remove(seed_user, line_id)

        assert _rows(db, "budget.line_source_ids", "line_id", line_id) == 0

    def test_the_pairing_with_the_banks_account_stays(
        self, app, db, seed_user,
    ):
        """Every import still stands, so the pairing it taught stays.

        Removing the one import's every line leaves that import standing
        with no line, and its pairing with it -- where deleting the import
        would forget the pairing.
        """
        _import(seed_user)
        for day in (date(2026, 3, 2), date(2026, 3, 4)):
            _remove(seed_user, _line_on(db, day).id)

        assert db.session.query(BankStatementLine).count() == 0
        assert db.session.query(StatementImport).count() == 1
        assert db.session.query(AccountExternalIdentity).count() == 1


class TestTheOwnersSkipGoesWithIt:
    """A skip claims nothing but its line, and goes with it, counted."""

    def test_a_skipped_line_takes_its_skip_and_says_so(
        self, app, db, seed_user,
    ):
        """The preview and the receipt both name the answer that goes."""
        _import(seed_user)
        doomed = _line_on(db, date(2026, 3, 2))
        statement_match.skip_line(
            doomed.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()

        assert _preview(db, seed_user, doomed.id).skipped is True
        removal = _remove(seed_user, doomed.id)

        assert removal.skip_forgotten is True
        assert _rows(db, "budget.statement_line_skips", "account_id",
                     seed_user["account"].id) == 0

    def test_an_unskipped_line_says_no_skip_went(self, app, db, seed_user):
        """Paired, so the case above is about the skip and not a constant."""
        _import(seed_user)
        kept = _line_on(db, date(2026, 3, 4))
        statement_match.skip_line(
            kept.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()
        doomed = _line_on(db, date(2026, 3, 2))

        assert _preview(db, seed_user, doomed.id).skipped is False
        removal = _remove(seed_user, doomed.id)

        assert removal.skip_forgotten is False
        assert _rows(db, "budget.statement_line_skips", "account_id",
                     seed_user["account"].id) == 1


class TestTheMatchIsReleasedWhole:
    """``fk_statement_match_members_line_account`` refuses the delete otherwise."""

    def test_the_match_goes_and_its_row_is_matchable_again(
        self, app, db, seed_user,
    ):
        """What comes back is the question, as the import delete's does."""
        statement = an_import(seed_user)
        line = a_bank_line(seed_user, statement, amount="-180.00")
        txn = a_transaction(seed_user, amount="180.00")
        _match(seed_user, line, txn)

        assert _preview(db, seed_user, line.id).match_id is not None
        removal = _remove(seed_user, line.id)

        assert removal.match_released is True
        assert removal.freed_lines == 0
        assert db.session.query(StatementMatch).count() == 0
        assert txn.id not in matched_subjects(
            seed_user["account"].id,
        ).transactions

    def test_a_match_naming_TWO_lines_frees_the_other_and_says_so(
        self, app, db, seed_user,
    ):
        """The other line goes back to unexplained and stays recorded.

        A match is one movement; releasing half of it is not a smaller match,
        so it is released whole, and the confirmation says one other line
        will be unexplained again.
        """
        statement = an_import(seed_user)
        posted = seed_user["bootstrap_period"].start_date
        kept = a_bank_line(
            seed_user, statement, amount="-80.00", posted_on=posted,
            description="ONE",
        )
        going = a_bank_line(
            seed_user, statement, amount="-100.00", posted_on=posted,
            description="TWO",
        )
        txn = a_transaction(seed_user, amount="180.00")
        scope = a_scope(seed_user)
        statement_match.accept_match(
            a_submission(scope, lines=[kept, going], transactions=[txn]),
            scope,
        )

        assert _preview(db, seed_user, going.id).freed_lines == 1
        removal = _remove(seed_user, going.id)

        assert removal.freed_lines == 1
        assert db.session.query(StatementMatch).count() == 0
        assert _rows(db, "budget.bank_statement_lines", "id", kept.id) == 1
        assert matched_subjects(seed_user["account"].id).lines == frozenset()

    def test_a_row_the_review_CREATED_goes_with_it_and_is_previewed(
        self, app, db, seed_user,
    ):
        """MONEY: the purchase the line became goes, and the figure says so.

        The create door filed the -25.00 line as a purchase in an envelope it
        minted, so the release removes two rows: the purchase, and the
        envelope it emptied (ruling **R-GG**).  The cash is the purchase's:
        the account stops recording a 25.00 outflow, -25.00 INTO it.
        """
        line, created = a_purchase_in_a_minted_envelope(
            seed_user, amount="-25.00",
        )

        preview = _preview(db, seed_user, line.id)
        removal = _remove(seed_user, line.id)

        assert (preview.rows, preview.cash) == (2, Decimal("-25.00"))
        assert (removal.rows_removed, removal.cash_removed) == (
            2, Decimal("-25.00"),
        )
        assert _rows(
            db, "budget.transaction_entries", "id", created.entry_id,
        ) == 0

    def test_a_refusing_release_BLOCKS_the_whole_act(
        self, app, db, seed_user,
    ):
        """The owner edited the created purchase, so nothing may go.

        The preview says the refusal instead of a figure, and the press
        raises it before anything is written: the line, its match and the
        purchase all stand.
        """
        line, created = a_purchase_in_a_minted_envelope(
            seed_user, amount="-25.00",
        )
        entry_service.update_entry(
            created.entry_id, seed_user["user"].id,
            description="Public Library -- late fee",
        )
        db.session.flush()

        preview = _preview(db, seed_user, line.id)
        assert "you have edited that row since" in preview.blocked
        assert (preview.rows, preview.cash) == (0, Decimal("0.00"))

        with pytest.raises(ValidationError) as caught:
            _remove(seed_user, line.id)

        assert str(caught.value) == preview.blocked
        assert _rows(db, "budget.bank_statement_lines", "id", line.id) == 1
        assert db.session.query(StatementMatch).count() == 1
        assert _rows(
            db, "budget.transaction_entries", "id", created.entry_id,
        ) == 1


class TestTheBalancesWorkedOutOverItsDayAreWithdrawn:
    """``LineChange(days=(day,), import_id=None)``: no import's own is spared."""

    def test_the_imports_OWN_balance_goes_and_the_release_names_no_import(
        self, app, db, seed_user,
    ):
        """The import that showed the line had its balance worked out over it.

        The statement places its balance on 03-04, worked out over 03-02 and
        03-04.  Deleting the import would take that level with it; removing
        one of its lines leaves the import standing and must withdraw its
        level, which ``import_id=None`` is what allows.  The release names no
        import, and the page's reading of it names no file.
        """
        outcome = _import(seed_user)
        doomed = _line_on(db, date(2026, 3, 2))
        assert _preview(db, seed_user, doomed.id).anchors == 1

        removal = _remove(seed_user, doomed.id)

        assert removal.anchors_released == 1
        level, release = _placements(seed_user["account"].id)[
            outcome.import_id
        ]
        assert level.observed_on == date(2026, 3, 4)
        assert release.released_by_import_id is None
        assert release.lines_changed_from == date(2026, 3, 2)
        page = import_history(
            seed_user["user"].id, seed_user["account"].id,
            bank_record(seed_user["account"].id),
        )
        assert page.records[0].balance.release.by_file_name is None

    def test_a_balance_that_does_not_rest_on_its_day_STANDS(
        self, app, db, seed_user,
    ):
        """Only the placements worked out over the line's day go.

        The first file places 03-04 over 03-02..03-04; the later one places
        03-05 over 03-02..03-05.  Removing the 03-05 line undercuts the later
        placement alone.
        """
        first = _import(seed_user)
        later = _import(
            seed_user,
            payload=build.build(build.chained(
                "1534.19",
                [(date(2026, 3, 5), "-10.00", "POINT OF SALE DEBIT L340 X")],
            )),
            file_name="later.csv",
        )

        removal = _remove(seed_user, _line_on(db, date(2026, 3, 5)).id)

        assert removal.anchors_released == 1
        placements = _placements(seed_user["account"].id)
        assert placements[first.import_id][1] is None
        assert placements[later.import_id][1].lines_changed_from == date(
            2026, 3, 5,
        )


class TestTheMerchantsOnlyItNamed:
    """``orphan_merchants_by_import``'s question, asked of one line."""

    def test_a_merchant_only_this_line_names_is_forgotten(
        self, app, db, seed_user,
    ):
        """The ceiling.  Forget nothing and this fails."""
        _import(seed_user)

        removal = _remove(seed_user, _line_on(db, date(2026, 3, 2)).id)

        assert removal.merchants_forgotten == 1
        assert [row.name for row in db.session.query(Merchant).all()] == [
            "Food Lion",
        ]

    def test_an_ANSWERED_merchant_stays(self, app, db, seed_user):
        """A stated rule keeps its merchant, as it does for an import."""
        _import(seed_user)
        answered = db.session.query(Merchant).filter(
            Merchant.name == "Big Cheese Clayton",
        ).one()
        db.session.add(MerchantRule(
            user_id=seed_user["user"].id,
            account_id=seed_user["account"].id,
            merchant_id=answered.id,
            never_a_purchase=True,
        ))
        db.session.flush()

        removal = _remove(seed_user, _line_on(db, date(2026, 3, 2)).id)

        assert removal.merchants_forgotten == 0
        assert db.session.query(Merchant).count() == 2
        assert db.session.query(MerchantRule).count() == 1

    def test_a_merchant_ANOTHER_line_names_stays(self, app, db, seed_user):
        """Two lines of one merchant: removing one leaves the merchant."""
        _import(seed_user, _file([
            _ENTRIES[0],
            (date(2026, 3, 3), "-5.00",
             "POINT OF SALE DEBIT L340 COFFEE (Big Cheese Clayton)"),
        ]))

        removal = _remove(seed_user, _line_on(db, date(2026, 3, 2)).id)

        assert removal.merchants_forgotten == 0
        assert [row.name for row in db.session.query(Merchant).all()] == [
            "Big Cheese Clayton",
        ]

    def test_keyed_by_the_LINE_two_imports_sightings_of_it_go_together(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL for keying the question by line and not by import.

        Two imports show the 03-02 line, so its merchant is named by two
        imports' sightings and deleting either import would forget nothing.
        Removing the line takes both sightings, so the merchant goes.
        """
        _import(seed_user)
        _import(seed_user, file_name="again.csv")
        assert orphan_merchants_by_import(seed_user["account"].id) == {}

        removal = _remove(seed_user, _line_on(db, date(2026, 3, 2)).id)

        assert removal.merchants_forgotten == 1
        assert [row.name for row in db.session.query(Merchant).all()] == [
            "Food Lion",
        ]


class TestThePreviewIsWhatThePressDoes:
    """One value for the page and the act."""

    def test_every_figure_of_the_preview_is_the_receipts(
        self, app, db, seed_user,
    ):
        """Two imports, a skip, a balance and a merchant, all at once.

        2 imports show the 03-02 line; it is skipped; it names one merchant
        nothing else names; and each import placed its own balance on 03-04,
        100.00 - 25.00 - 40.81 = 34.19, worked out over 03-02 and 03-04, so
        both are withdrawn: 2.
        """
        _import(seed_user)
        _import(seed_user, file_name="again.csv")
        doomed = _line_on(db, date(2026, 3, 2))
        statement_match.skip_line(
            doomed.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.flush()

        preview = _preview(db, seed_user, doomed.id)
        removal = _remove(seed_user, doomed.id)

        assert (
            removal.imports, removal.match_released, removal.freed_lines,
            removal.rows_removed, removal.cash_removed,
            removal.skip_forgotten, removal.anchors_released,
            removal.merchants_forgotten,
        ) == (
            preview.imports, preview.match_id is not None,
            preview.freed_lines, preview.rows, preview.cash,
            preview.skipped, preview.anchors, len(preview.merchant_ids),
        ) == (
            2, False, 0, 0, Decimal("0.00"), True, 2, 1,
        )

    def test_a_days_previews_cost_the_same_statements_as_one(
        self, app, db, seed_user,
    ):
        """The page previews a day's lines at once, in a fixed count.

        03-02 holds two lines and 03-04 one, so a read issuing a statement
        per line, or per sighting's import, costs more on 03-02.
        """
        _import(seed_user, _file(_TWO_ON_THE_SECOND))
        owner, account = seed_user["user"].id, seed_user["account"].id

        single, alone = capture_sql_statements(
            lambda: lines_posted_on(owner, account, date(2026, 3, 4)),
        )
        pair, together = capture_sql_statements(
            lambda: lines_posted_on(owner, account, date(2026, 3, 2)),
        )

        assert len(single) == 1
        assert len(pair) == 2
        assert len(together) == len(alone)


class TestTheDaysPageReadsEveryLineOfItsDay:
    """The page offering Remove: one day's lines, each with its imports."""

    def test_each_line_comes_with_the_imports_that_show_it_newest_first(
        self, app, db, seed_user,
    ):
        """Two lines on 03-02, shown by two imports; a third shows only 03-04.

        The lines come in the order they were first recorded, each with
        ``again.csv`` before ``statement.csv`` (the imports table's newest
        first), and ``later.csv`` is on neither: it showed no 03-02 line.
        The 03-04 line is not on 03-02's page.
        """
        _import(seed_user, _file(_TWO_ON_THE_SECOND))
        _import(seed_user, _file(_TWO_ON_THE_SECOND), file_name="again.csv")
        # 100.00 - 25.00 - 12.00 = 63.00 stood before 03-04, so the third
        # file's chain agrees with the line it shows.
        _import(seed_user, _file([_ENTRIES[1]], start="63.00"),
                file_name="later.csv")

        page = lines_posted_on(
            seed_user["user"].id, seed_user["account"].id, date(2026, 3, 2),
        )

        assert [
            (recorded.line.amount, recorded.line.description)
            for recorded in page
        ] == [
            (Decimal("-25.00"),
             "POINT OF SALE DEBIT L340 COFFEE (Big Cheese Clayton)"),
            (Decimal("-12.00"), "POINT OF SALE DEBIT L340 BAKERY"),
        ]
        assert [
            [statement.file_name for statement in recorded.imports]
            for recorded in page
        ] == [["again.csv", "statement.csv"], ["again.csv", "statement.csv"]]
        assert [recorded.removal.imports for recorded in page] == [2, 2]
        assert [recorded.removal.line_id for recorded in page] == [
            recorded.line.id for recorded in page
        ]

    def test_a_day_with_nothing_recorded_is_an_empty_page(
        self, app, db, seed_user,
    ):
        """03-03 sits inside the file's span and holds no line."""
        _import(seed_user)

        assert lines_posted_on(
            seed_user["user"].id, seed_user["account"].id, date(2026, 3, 3),
        ) == ()


class TestItRefusesWhatIsNotThisOwnersLine:
    """The set-operation form of "404 for both not-found and not-yours"."""

    def test_an_unknown_line_is_refused(self, app, db, seed_user):
        """A stale page naming a line already removed."""
        with pytest.raises(ValidationError) as caught:
            _remove(seed_user, 999999)

        assert "no longer there" in str(caught.value)

    def test_ANOTHER_accounts_line_is_refused(self, app, db, seed_user):
        """The route proves the ACCOUNT; this door holds the line to it."""
        _import(seed_user)
        line = _line_on(db, date(2026, 3, 2))
        other = _second_account(db, seed_user)

        with pytest.raises(ValidationError):
            remove_line(line.id, seed_user["user"].id, other.id)

        assert lines_posted_on(
            seed_user["user"].id, other.id, line.posted_on,
        ) == ()
        assert db.session.query(BankStatementLine).count() == 2

    def test_ANOTHER_OWNERS_line_is_refused(
        self, app, db, seed_user, seed_second_user,
    ):
        """FIRING CONTROL for the OWNER half of the scope."""
        _import(seed_user)
        line = _line_on(db, date(2026, 3, 2))

        with pytest.raises(ValidationError):
            remove_line(
                line.id, seed_second_user["user"].id, seed_user["account"].id,
            )

        assert lines_posted_on(
            seed_second_user["user"].id, seed_user["account"].id,
            line.posted_on,
        ) == ()
        assert db.session.query(BankStatementLine).count() == 2
        assert db.session.query(AnchorRelease).count() == 0


class TestTheRewordedLineIsRepaired:
    """The refusal this door exists for, walked end to end."""

    def test_remove_the_line_then_the_reworded_file_imports(
        self, app, db, seed_user,
    ):
        """The bank rewords 03-02; the file is refused; one line repairs it.

        Before this door the repair was deleting the import, and with it the
        03-04 line and its balance.  Now the import stands, the re-import
        records the reworded line as new and sights 03-04 again, and the
        pairing is the one it was.
        """
        first = _import(seed_user)
        reworded = list(_ENTRIES)
        reworded[0] = (date(2026, 3, 2), "-25.00", "SOMETHING ELSE ENTIRELY")
        with pytest.raises(StatementLineConflict):
            _import(seed_user, _file(reworded), file_name="reworded.csv")

        _remove(seed_user, _line_on(db, date(2026, 3, 2)).id)
        again = _import(seed_user, _file(reworded), file_name="reworded.csv")

        assert again.recorded_count == 1
        assert db.session.get(StatementImport, first.import_id) is not None
        assert _line_on(db, date(2026, 3, 2)).description == (
            "SOMETHING ELSE ENTIRELY"
        )
        assert db.session.query(AccountExternalIdentity).count() == 1
