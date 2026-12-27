"""What step#5217's module says the page of an item with a deleted month says.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up bill and transfer, and
then against the page itself: what the module makes of the page as it was is what it says now.

Rent is $50.00 on the 10th from Jan 10, and $60.00 from Jun 1.  Today is Mar 15, and paydays are
every second Friday from Jan 2, 2026.
"""

import json
from datetime import date

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._test_helpers import rebuild_calendar
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_figures._expecting import MODULES, expect
from tests.test_routes.test_a_change_of_rhythm import _made
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved, _url
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of

_LISTED = MODULES / "a_page_lists_what_you_deleted.py"
_MAR_15 = date(2026, 3, 15)
_DELETED = (date(2026, 5, 10), date(2026, 7, 10))


@pytest.mark.parametrize("kind", ["bill", "transfer"])
def test_each_deleted_month_is_on_its_items_page(auth_client, seed_user, kind, tmp_path):
    """May's and July's deleted: 50.00 and 60.00 stand between the box and the two prices,
    which the page says newest first.

    *Water*, a bill archived with those months hidden, says what it said, and so does a balance.
    """
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    rent, water = (
        _made(seed_user, of, MONTHLY, date(2026, 1, 10), "50.00") for of in (kind, "bill")
    )

    def said(item):
        """The amounts on *item*'s page now."""
        page = auth_client.get(f"{_url(item)}/edit").get_data(as_text=True)
        return figures_text(amounts_on(parsed(page)))

    with _later(auth_client, _MAR_15):
        _saved(auth_client, rent, amount="60.00", effective_from="2026-06-01")
        rent_page, water_page = (f"page{_url(item)}/edit" for item in (rent, water))
        figures = {rent_page: said(rent), water_page: said(water), "balance/1/x": "500.00"}
        gone = [_row_of(rent, day) for day in _DELETED]
        hidden = [*gone, *(_row_of(water, day) for day in _DELETED)]
        _as_the_version_before(hidden, archived=water)

        done, written = expect(db, tmp_path, _LISTED.read_text(encoding="utf-8"), figures)

        assert done.returncode == 0, done.stderr
        assert figures[rent_page] == "50.00, 60.00, 50.00"
        assert json.loads(written.read_text(encoding="utf-8")) == {
            **figures, rent_page: "50.00, 50.00, 60.00, 60.00, 50.00",
        }
        for row in hidden:
            row.is_deleted = False
        db.session.commit()
        for row in gone:
            _delete(auth_client, row)
        assert said(rent) == json.loads(written.read_text(encoding="utf-8"))[rent_page]


def _as_the_version_before(rows, *, archived):
    """Make the tables the version before's: *rows* hidden, and every item in use but *archived*."""
    for row in rows:
        row.is_deleted = True
    for items in ("transaction_templates", "transfer_templates"):
        db.session.execute(text(
            f"ALTER TABLE budget.{items} ADD COLUMN is_active boolean NOT NULL DEFAULT true"))
    db.session.execute(
        text("UPDATE budget.transaction_templates SET is_active = false WHERE id = :archived"),
        {"archived": archived.id},
    )
    db.session.commit()
