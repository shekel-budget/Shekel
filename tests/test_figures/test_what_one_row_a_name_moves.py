"""What step#6532's module says a one-time item's edit page says.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items, and then against the
page itself: what the module makes of the page as it was is what it says now.
"""

import json
from datetime import date

from app.extensions import db
from app.services.one_off import place_row_of
from tests._recurring_items import monthly_bill
from tests._test_helpers import (
    add_txn,
    derived_span,
    load_migration_module,
    row_to_place,
    run_migration_callable,
)
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.figures.said import NO_AMOUNT
from tests.test_figures._expecting import MODULES, expect

_ONE_ROW = MODULES / "a_name_has_one_row.py"
_MIGRATION = load_migration_module(
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
)
#: Each one-time item: what its purchases are planned at, the oldest first, which of them are
#: deleted, and what its page says.
_ITEMS = {
    "Amazon": (("16.00", "6.35", "0.00"), (), "6.35"),
    "Kindle": (("42.10",), (), "42.10"),
    "Lowe's, all from the bank": (("0.00", "0.00"), (), NO_AMOUNT),
    "Books, its newest deleted": (("16.00", "6.35"), (1,), "16.00"),
    "Gifts, both deleted": (("16.00", "6.35"), (0, 1), "6.35"),
}


def _placed(seed_user, period, name):
    """Make the item *name* with its purchases in *period*, and return its id."""
    planned, deleted, _ = _ITEMS[name]
    first = add_txn(db.session, seed_user, period, name, planned[0])
    rows = [first, *(
        place_row_of(first.template, derived_span(period), row_to_place(amount),
                     scenario_id=first.scenario_id)
        for amount in planned[1:]
    )]
    for at in deleted:
        rows[at].is_deleted = True
    db.session.commit()
    return first.template_id


def test_a_one_time_items_page_says_what_its_newest_purchase_was_planned_at(
    auth_client, seed_user, seed_periods, tmp_path,
):
    """Each page said the item's price twice, and says one amount of a purchase, or none.

    *Streaming* repeats, so its page says what it said.  So does a page that sends its reader
    elsewhere, and a balance.
    """
    items = {name: _placed(seed_user, seed_periods[1], name) for name in _ITEMS}
    elsewhere = add_txn(
        db.session, seed_user, seed_periods[1], "Interest", "1.00",
    ).template_id
    streaming = monthly_bill(
        seed_user, seed_user["account"], date(2026, 1, 20), "50.00",
    ).id
    pages = {name: f"page/templates/{item}/edit" for name, item in items.items()}
    kept = {
        f"page/templates/{elsewhere}/edit": "answered 302",
        f"page/templates/{streaming}/edit": "50.00, 50.00", "balance/1/x": "500.00",
    }
    now = {
        page: figures_text(amounts_on(parsed(
            auth_client.get(f"/templates/{items[name]}/edit").get_data(as_text=True)
        ))) or NO_AMOUNT
        for name, page in pages.items()
    }
    run_migration_callable(_MIGRATION.downgrade, db.session)

    done, written = expect(
        tmp_path, _ONE_ROW.read_text(encoding="utf-8"),
        {**kept, **dict.fromkeys(pages.values(), "99.00, 99.00")},
    )

    assert done.returncode == 0, done.stderr
    becomes = json.loads(written.read_text(encoding="utf-8"))
    assert becomes == {**kept, **{pages[name]: says for name, (*_, says) in _ITEMS.items()}}
    assert now == {page: becomes[page] for page in pages.values()}
