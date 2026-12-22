"""The imports table's pages: which imports a page holds, and what its previews fold.

step#1241 (finding#1458, ruling#5281).  ``import_history`` listed the 20 newest
imports and no more, so an import older than that could not be reached to be
deleted -- and the oldest import is the one that first sighted nearly every
line, which is the one the import refusals most often name.  It takes a page
now, and says how many imports and pages there are.

Its delete previews fold the acts of the imports ON THE PAGE alone: the comment
above the fold said so while the code folded every import's, the page's and
every one past it.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.exceptions import NotFoundError
from app.services.statement_import import (
    bank_record,
    import_history,
    last_import_page,
)
from app.services.statement_import import _reads
from app.services.statement_import._reads import (
    IMPORTS_PER_PAGE,
    matches_by_import,
)

from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_match._builders import (
    an_import,
    filed_acts,
)


def _page(seed_user, page, account=None):
    """Return *page* of the account's imports, as the statements page reads it."""
    account = account or seed_user["account"]
    return import_history(
        seed_user["user"].id, account.id, bank_record(account.id), page,
    )


def _imports(seed_user, how_many, account=None):
    """Stage *how_many* imports whose act order runs OPPOSITE to their ids.

    The first staged is the NEWEST: each is stamped a minute earlier than the
    one staged before it.  So an order by id alone, oldest first or newest
    first, puts them in a different order from the act order
    (:meth:`~app.models.statement_import.StatementImport.act_order`), and a
    page cut by the wrong key holds the wrong imports.

    Args:
        seed_user: The seeded user bundle.
        how_many: How many imports to stage.
        account: The account; the seeded checking one by default.

    Returns:
        Their ids, newest first by act order.
    """
    newest = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    return [
        an_import(
            seed_user, account, created_at=newest - timedelta(minutes=ordinal),
        ).id
        for ordinal in range(how_many)
    ]


class TestWhichImportsAPageHolds:
    """The pages cut the act order, newest first, twenty to a page."""

    def test_one_import_past_a_page_is_a_second_page_holding_the_oldest(
        self, app, db, seed_user,
    ):
        """21 imports: page 1 holds the 20 newest, page 2 the oldest alone.

        The oldest is the import an order by id would put FIRST
        (:func:`_imports`), so this fails against a page cut by id.
        """
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 1)

        first, second = _page(seed_user, 1), _page(seed_user, 2)

        assert [row.import_id for row in first.records] == (
            newest_first[:IMPORTS_PER_PAGE]
        )
        assert [row.import_id for row in second.records] == [newest_first[-1]]
        assert (first.number, second.number) == (1, 2)
        # 21 imports over 20 to a page: ceil(21 / 20) = 2 pages.
        assert first.import_count == second.import_count == 21
        assert first.page_count == second.page_count == 2
        assert last_import_page(seed_user["account"].id) == 2

    def test_a_full_page_and_no_more_is_one_page(self, app, db, seed_user):
        """20 imports fill page 1 exactly, and there is no page 2.

        The boundary of the ceiling: a floor-plus-one count would give 2.
        """
        _imports(seed_user, IMPORTS_PER_PAGE)

        only = _page(seed_user, 1)

        assert len(only.records) == 20
        assert (only.import_count, only.page_count) == (20, 1)
        assert last_import_page(seed_user["account"].id) == 1
        with pytest.raises(NotFoundError):
            _page(seed_user, 2)

    def test_an_account_with_no_import_has_its_one_empty_page(
        self, app, db, seed_user,
    ):
        """Page 1 exists and is empty; the last page is 1, never 0."""
        only = _page(seed_user, 1)

        assert only.records == []
        assert (only.number, only.import_count, only.page_count) == (1, 0, 1)
        assert last_import_page(seed_user["account"].id) == 1
        with pytest.raises(NotFoundError):
            _page(seed_user, 2)

    def test_page_zero_is_no_page(self, app, db, seed_user):
        """Pages count from 1; a page 0 would be a negative offset."""
        _imports(seed_user, 1)

        with pytest.raises(NotFoundError):
            _page(seed_user, 0)

    def test_another_accounts_imports_are_not_counted(
        self, app, db, seed_user,
    ):
        """20 imports here and 5 there: this account has one page of 20.

        The count is a query of its own beside the rows', so it is scoped on
        its own: counted across both accounts it would say 25 and 2 pages.
        """
        other = create_account_of_type(
            seed_user, db.session, "Checking", "Second Checking",
        )
        _imports(seed_user, IMPORTS_PER_PAGE)
        _imports(seed_user, 5, account=other)

        mine = _page(seed_user, 1)

        assert (mine.import_count, mine.page_count) == (20, 1)
        assert last_import_page(seed_user["account"].id) == 1
        assert _page(seed_user, 1, account=other).import_count == 5


class TestThePreviewsFoldOnlyThePage:
    """What a delete would release is worked out for the page's imports alone."""

    def test_page_two_folds_only_its_own_import_s_act(
        self, app, db, seed_user, monkeypatch,
    ):
        """21 imports, each with one matched line: page 2 folds ONE act.

        Every import holds one line that a purchase was made from, so every
        import names one accepted match.  Page 2 shows the oldest import
        alone, so the fold the delete preview reads must be asked for that
        import's one act -- and it was asked for all 21 until step#1241.  The
        preview it returns is still the act's own: deleting that import
        removes the one purchase made from its line, -$10.00.
        """
        filed_acts(seed_user, IMPORTS_PER_PAGE + 1, by_rule=False)
        account_id = seed_user["account"].id
        by_import = matches_by_import(account_id)
        asked = []
        folded = _reads.removals_by_match

        def recording(owner_id, account_id, match_ids):
            """Record which acts the fold is asked for, then fold them."""
            asked.append(set(match_ids))
            return folded(owner_id, account_id, match_ids)

        monkeypatch.setattr(_reads, "removals_by_match", recording)

        [oldest] = _page(seed_user, 2).records

        assert asked == [set(by_import[oldest.import_id])]
        assert len(by_import[oldest.import_id]) == 1
        assert oldest.removes.rows == 1
        assert oldest.removes.cash == Decimal("-10.00")
