"""What step#7253's module says of a purchase matched to a bank line, and of the statement pages.

``a_matched_item_waits_for_its_match.py``, as the runner asks it (:mod:`tests.figures.expect`),
on one made-up envelope.  Each reading before was taken from the pages themselves, with the same
records, on the version before the step (2026-12-29), and each one after is held to the page here.
The grid's card and a paid envelope's page are worked by hand instead.  What it says of a matched
bill's page is in ``test_what_a_ticked_bill_moves.py``.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._events import bought, matched
from tests._filed_lines import filed_by
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import add_txn, paycheck_holding
from tests.test_figures._expecting import MODULES, amounts, page_says

_WAITS = MODULES / "a_matched_item_waits_for_its_match.py"


@dataclass(frozen=True)
class _Held:
    """The envelope, the account it is on, and the day its lines posted."""

    envelope: Transaction
    account_id: int
    posted_on: date


@pytest.fixture(name="groceries")
def _groceries(request, seed_user, seed_periods_today) -> _Held:
    """Groceries, planned at 100.00, with four purchases that leave it 30.00.

    Kroger, 30.00, and Shell, 12.00, are matched to their lines.  The bank had Shell's money the
    day before the one given for it, and says it was spent the day before Kroger's, so it is
    listed first.  Walmart, 8.00, was recorded from its line, so its match made it: by hand, or by
    a rule as its file was imported where a case asks for that.  Aldi, 20.00, was put down last and
    is matched to nothing, as is a line of 6.00.

    The file imported last states a balance of 700.00.  The one before it states none, and is the
    only one that shows Walmart's line.
    """
    first = display_today() - timedelta(days=4)
    posted = first + timedelta(days=1)
    envelope = add_txn(
        db.session, seed_user, paycheck_holding(seed_periods_today, first), "Groceries", "100.00",
        due_date=first, is_envelope=True,
    )
    older, newer = an_import(seed_user), an_import(seed_user)
    newer.stated_balance, newer.stated_balance_on = Decimal("700.00"), posted
    db.session.commit()
    kroger, shell, walmart, _ = (
        a_bank_line(
            seed_user, file, amount=amount, posted_on=posted, description=words,
            transaction_on=made, sequence_in_group=n,
        ) for n, (file, amount, words, made) in enumerate((
            (newer, "-30.00", "KROGER", None),
            (newer, "-12.00", "SHELL", first - timedelta(days=1)),
            (older, "-8.00", "WALMART", None),
            (newer, "-6.00", "NOBODY", None),
        ))
    )
    bought_kroger = bought(envelope, Decimal("30.00"), first)
    bought_shell = bought(envelope, Decimal("12.00"), posted + timedelta(days=1))
    matched(kroger, bought_kroger)
    db.session.commit()
    matched(shell, bought_shell)
    db.session.commit()
    filed_by(seed_user, walmart, envelope, by_rule=getattr(request, "param", False))
    bought(envelope, Decimal("20.00"), posted)
    db.session.commit()
    return _Held(envelope, seed_user["account"].id, posted)


def test_a_matched_purchase_has_a_lock_and_no_question(auth_client, groceries, becomes):
    """Shell, Kroger and Walmart say their amounts alone, as Aldi did, with the 30.00 left last.

    Each said its amount again and its line, which its X asked about.  The grid's card for the
    envelope draws the same list between its own figures.  The envelope's page asked about the
    100.00 planned and the three lines.  It says the lines now, the first match first.
    """
    row = f"row-{groceries.envelope.id}"
    plan = {f"plan/{row}/counts": "100.00"}
    purchases = "12.00, 12.00, -12.00, 30.00, 30.00, -30.00, 8.00, 8.00, -8.00, 20.00"
    pages = {
        f"/transactions/{groceries.envelope.id}/entries": "12.00, 30.00, 8.00, 20.00, 30.00",
        f"/transactions/{groceries.envelope.id}/full-edit":
            "100.00, 100.00, -30.00, -12.00, -8.00",
    }

    assert becomes(_WAITS, {
        **plan,
        f"page/transactions/{row}/entries": amounts(purchases, "30.00"),
        f"page/transactions/{row}/full-edit": "100.00, 100.00, 100.00, -30.00, -12.00, -8.00",
        "page/grid/from-1": amounts("930.00, 100.00", purchases, "30.00, 900.00"),
        "page/grid/opens-on": "none of its windows",
    }) == {
        **plan,
        **{f"page{address.replace('/transactions/', '/transactions/row-')}": said
           for address, said in pages.items()},
        "page/grid/from-1": "930.00, 100.00, 12.00, 30.00, 8.00, 20.00, 30.00, 900.00",
        "page/grid/opens-on": "none of its windows",
    }
    assert {address: page_says(auth_client, address) for address in pages} == pages


@pytest.mark.parametrize(("before", "after"), [
    ("100.00, 70.00, 30.00, -8.00, -12.00, -30.00", "100.00, -30.00, -12.00, -8.00"),
    ("100.00, 70.00, -8.00, -12.00, -30.00", "100.00, -30.00, -12.00, -8.00"),
    ("0.00", "0.00"),
], ids=["still planned later", "settled later", "refused in words"])
def test_what_a_paid_envelopes_delete_asked_goes(groceries, becomes, before, after):
    """Paid, it came to 70.00 of its 100.00, and carried the 30.00 on to the next paycheck.

    Its Delete asked about the 70.00, then the 30.00 while the later envelope still planned it,
    then the lines in whatever order they came.  A Delete that was refused in words asked nothing.
    """
    row = f"row-{groceries.envelope.id}"
    beside = {
        f"plan/{row}/counts": "70.00", f"plan/row-1/carried-from-{row}": "30.00",
        f"page/transactions/{row}/entries":
            "12.00, 12.00, -12.00, 30.00, 30.00, -30.00, 8.00, 8.00, -8.00, 20.00",
    }

    assert becomes(_WAITS, {**beside, f"page/transactions/{row}/full-edit": before}) == {
        **beside, f"page/transactions/{row}/entries": "12.00, 30.00, 8.00, 20.00",
        f"page/transactions/{row}/full-edit": after,
    }


def test_the_statement_pages_ask_once_a_button_is_pressed(auth_client, groceries, becomes):
    """What each button would do goes from every page, and only Walmart's match made anything.

    The matched tab, the newest first: Walmart's -8.00 stood between two of its own, one that
    said what an undo would take and one in the question.  The day's lines: each said its amount in
    a question of its own, Walmart's with what its match made, twice.  The imports: the 700.00
    stated, then what a delete of the older file would take, said and asked.  What follows is the
    lines of the open day, which ask nothing.
    """
    root = f"accounts/{groceries.account_id}/statements"
    day = groceries.posted_on
    before = {
        "/reconcile/explained":
            "0.00, -8.00, -8.00, -8.00, -8.00, -12.00, -12.00, -30.00, -30.00",
        f"/lines/{day}": amounts(
            "-30.00, -30.00, -30.00, -12.00, -12.00, -12.00",
            "-8.00, -8.00, -8.00, -8.00, -8.00, -6.00, -6.00, -6.00",
        ),
        "": "-56.00, 700.00, -8.00, -8.00, -6.00, -8.00, -12.00, -30.00",
        "/page-1": "-56.00, 700.00, -8.00, -8.00, -6.00, -8.00, -12.00, -30.00",
    }
    after = {
        "/reconcile/explained": "0.00, -8.00, -8.00, -12.00, -12.00, -30.00, -30.00",
        f"/lines/{day}": "-30.00, -30.00, -12.00, -12.00, -8.00, -8.00, -6.00, -6.00",
        "": "-56.00, 700.00, -6.00, -8.00, -12.00, -30.00",
        "/page-1": "-56.00, 700.00, -6.00, -8.00, -12.00, -30.00",
    }

    assert becomes(_WAITS, {f"page/{root}{page}": said for page, said in before.items()}) == {
        f"page/{root}{page}": said for page, said in after.items()
    }
    assert {
        page: page_says(auth_client, f"/{root}{address}") for page, address in {
            "/reconcile/explained": "/reconcile?tab=explained&all=1",
            f"/lines/{day}": f"/lines?day={day}", "": "", "/page-1": "?page=1",
        }.items()
    } == after


@pytest.mark.parametrize("groceries", [True], indirect=True, ids=["filed by a rule"])
def test_the_import_receipt_asks_once_undo_is_pressed(auth_client, groceries, becomes):
    """A rule filed Walmart's as its file was imported, so the statements page names that match.

    It is named after the imports, where its -8.00 stood between two of its own, as on the tab of
    what was filed at import.
    """
    root = f"accounts/{groceries.account_id}/statements"
    after = {
        "": "-56.00, 700.00, -8.00, -8.00, -6.00, -8.00, -12.00, -30.00",
        "/reconcile/filed_at_import": "0.00, -8.00, -8.00",
    }

    assert becomes(_WAITS, {
        f"page/{root}": amounts(
            "-56.00, 700.00, -8.00, -8.00", "-8.00, -8.00, -8.00, -8.00",
            "-6.00, -8.00, -12.00, -30.00",
        ),
        f"page/{root}/reconcile/filed_at_import": "0.00, -8.00, -8.00, -8.00, -8.00",
    }) == {f"page/{root}{page}": said for page, said in after.items()}
    assert {
        "": page_says(auth_client, f"/{root}"),
        "/reconcile/filed_at_import":
            page_says(auth_client, f"/{root}/reconcile?tab=filed_at_import&all=1"),
    } == after
