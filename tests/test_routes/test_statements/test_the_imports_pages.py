"""The imports table's pages through HTTP, and the delete that comes back to one.

step#1241 (finding#1458, ruling#5281).  The page listed the 20 newest imports
under a heading saying so, and nothing past them could be reached.  Now it
reads a page from the query, 404s one the account does not have, says how many
imports and pages there are, and links every page; a delete comes back to the
page it was pressed on, or to the last page when the delete emptied that one.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.models.statement_import import StatementImport
from app.services.statement_import._reads import IMPORTS_PER_PAGE

from tests._statement_rows import an_import
from tests._undo_question import ask, press, undo

from ._helpers import _flash_toasts


def _imports(seed_user, how_many):
    """Stage *how_many* imports, each named for its place, newest first.

    ``import-00.csv`` is the newest by act order and the highest number the
    oldest, so a page's file names say which imports it holds.

    Args:
        seed_user: The seeded user bundle.
        how_many: How many imports to stage.

    Returns:
        Their ids, newest first by act order.
    """
    newest = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    staged = []
    for ordinal in range(how_many):
        statement = an_import(
            seed_user, created_at=newest - timedelta(minutes=ordinal),
        )
        statement.file_name = f"import-{ordinal:02d}.csv"
        staged.append(statement.id)
    db.session.commit()
    return staged


def _page_url(account_id, page=None):
    """Return the statements page's path, on *page* where one is named."""
    path = f"/accounts/{account_id}/statements"
    return path if page is None else f"{path}?page={page}"


def _delete_url(account_id, page):
    """Where *page*'s Delete forms post."""
    return f"/accounts/{account_id}/statements/delete?page={page}"


def _delete(client, account_id, import_id, page):
    """Press Delete on *page*, then the question's own button, without following it."""
    return undo(client, _delete_url(account_id, page), follow=False, import_id=import_id)


def _deleted_in_another_tab(client, account_id, import_id, page):
    """Press Delete on *page*, let another tab delete that import, press the question's button."""
    asked = ask(client, _delete_url(account_id, page), import_id=import_id)
    _delete(client, account_id, import_id, 1)
    # Read here, so its receipt is not on the page the refusal lands on.
    client.get(_page_url(account_id))
    return press(client, asked, follow=False)


class TestThePages:
    """What a page shows, and the pages it links."""

    def test_page_two_lists_the_oldest_import_and_says_where_it_is(self, auth_client, seed_user):
        """21 imports: page 2 shows the oldest alone, and links page 1.

        Its heading counts every import rather than claiming "20 most recent",
        and its delete form posts back to page 2.
        """
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 1)

        response = auth_client.get(_page_url(account_id, 2))

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert "import-20.csv" in body
        assert "import-00.csv" not in body
        assert "import-19.csv" not in body
        assert "21, newest first; page 2 of 2" in body
        assert "20 most recent" not in body
        assert f'href="{_page_url(account_id, 1)}"' in body
        assert (
            f'action="/accounts/{account_id}/statements/delete?page=2"'
        ) in body
        assert f'name="import_id" value="{newest_first[-1]}"' in body

    def test_page_one_holds_the_twenty_newest_and_links_page_two(self, auth_client, seed_user):
        """The page with no page named is page 1: the 20 newest."""
        account_id = seed_user["account"].id
        _imports(seed_user, IMPORTS_PER_PAGE + 1)

        body = auth_client.get(_page_url(account_id)).get_data(as_text=True)

        assert "import-00.csv" in body
        assert "import-19.csv" in body
        assert "import-20.csv" not in body
        assert "21, newest first; page 1 of 2" in body
        assert f'href="{_page_url(account_id, 2)}"' in body

    def test_one_page_of_imports_names_no_page_and_links_none(self, auth_client, seed_user):
        """Three imports: the heading counts them, and there is no page list."""
        account_id = seed_user["account"].id
        _imports(seed_user, 3)

        body = auth_client.get(_page_url(account_id)).get_data(as_text=True)

        assert "-- 3, newest first</span>" in body
        assert "page 1 of" not in body
        assert 'aria-label="Pages of imports' not in body

    @pytest.mark.parametrize("asked", ["3", "0", "01", "-1", "two", ""])
    def test_a_page_the_account_does_not_have_is_a_404(self, auth_client, seed_user, asked):
        """Past the last page, or no page number at all, is a 404.

        Paired with the cases above, which prove the same URL renders a page
        that is there: a 404 here is the page reader refusing, not a route
        that stopped existing.
        """
        _imports(seed_user, IMPORTS_PER_PAGE + 1)

        response = auth_client.get(
            _page_url(seed_user["account"].id, asked),
        )

        assert response.status_code == 404
        assert "Page Not Found" in response.get_data(as_text=True)


class TestTheDeleteComesBackToItsPage:
    """Where a delete lands: its own page, or the last one when that is gone."""

    def test_a_delete_that_empties_the_last_page_lands_on_the_page_before(
        self, auth_client, seed_user,
    ):
        """21 imports, the oldest deleted from page 2: page 2 is gone.

        20 imports fill one page, so the delete lands on page 1, which shows
        its receipt.  Landing on page 2 would be a 404.
        """
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 1)

        response = _delete(auth_client, account_id, newest_first[-1], 2)

        assert response.status_code == 302
        assert response.headers["Location"] == _page_url(account_id, 1)
        landed = auth_client.get(response.headers["Location"])
        assert landed.status_code == 200
        assert any(
            "Deleted the import of" in message and "import-20.csv" in message
            for _, message in _flash_toasts(landed.get_data(as_text=True))
        )
        assert db.session.query(StatementImport).count() == 20

    def test_a_delete_lands_on_its_own_page_while_that_page_stands(self, auth_client, seed_user):
        """22 imports, one deleted from page 2: 21 still fill two pages."""
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 2)

        response = _delete(auth_client, account_id, newest_first[-1], 2)

        assert response.headers["Location"] == _page_url(account_id, 2)
        assert db.session.query(StatementImport).count() == 21

    def test_a_refused_delete_stays_on_the_page_it_was_pressed_on(self, auth_client, seed_user):
        """22 imports and a delete, from page 2, of one another tab took first.

        21 are left, so page 2 still stands and the refusal lands there with
        its sentence.
        """
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 2)

        response = _deleted_in_another_tab(auth_client, account_id, newest_first[-1], 2)

        assert response.headers["Location"] == _page_url(account_id, 2)
        landed = auth_client.get(response.headers["Location"])
        assert any(
            "That import is no longer there" in message
            for _, message in _flash_toasts(landed.get_data(as_text=True))
        )
        assert db.session.query(StatementImport).count() == 21

    def test_a_page_already_gone_when_posted_lands_on_the_last_page(self, auth_client, seed_user):
        """A delete posted from page 5 of an account with 2 is still done.

        Another tab emptied that page first: the delete is not refused for it,
        and it lands on the last page rather than on a 404.
        """
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 2)

        response = _delete(auth_client, account_id, newest_first[0], 5)

        assert response.headers["Location"] == _page_url(account_id, 2)
        assert db.session.query(StatementImport).count() == 21

    def test_a_refusal_posted_from_a_page_already_gone_lands_on_the_last(
        self, auth_client, seed_user,
    ):
        """A refused delete from page 2, which the other tab's delete emptied, lands on page 1.

        The rule that places a refusal gives the page asked for only while it
        stands, and the last page otherwise.
        """
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, IMPORTS_PER_PAGE + 1)

        response = _deleted_in_another_tab(auth_client, account_id, newest_first[-1], 2)

        assert response.headers["Location"] == _page_url(account_id, 1)
        assert db.session.query(StatementImport).count() == 20

    def test_a_delete_naming_no_page_number_is_a_404_and_deletes_nothing(
        self, auth_client, seed_user,
    ):
        """``?page=two`` names no page, which nothing on the page composes."""
        account_id = seed_user["account"].id
        newest_first = _imports(seed_user, 3)

        response = auth_client.post(
            _delete_url(account_id, "two"), data={"import_id": str(newest_first[0])},
        )

        assert response.status_code == 404
        assert db.session.query(StatementImport).count() == 3
