"""The recurring form's "I pay this myself", driven in a real browser (step#7066).

What rendered HTML cannot say of it: that a Type of Income takes the tick off the screen AND
out of the submission, so an item turned to income is saved as one nobody pays by hand; that
turning back to Expense brings the tick back as it was left; and that the browser's Back finds
it as the Type says (step#4991).  Nothing is saved.
"""
from _recurrence_form_kit import DEV_BASE_URL, _check, _settle, _sql, _visible

_TICK = "paid-by-hand-setting"


def _posted(page) -> list[str]:
    """Return every ``paid_by_hand`` the form would post now."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('paid_by_hand')"""
    )


def _drive_paid_by_hand(page) -> None:
    """Tick, turn to income, come Back, turn to an expense again, on a new item's form.

    Args:
        page: The Playwright page.
    """
    print("\n=== transaction: I pay this myself ===")
    types = dict(row.split("|")[::-1] for row in _sql(
        "SELECT id, name FROM ref.transaction_types"))
    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="load")
    _check("a new bill shows the tick, off",
           _visible(page, _TICK) and _posted(page) == [], str(_posted(page)))
    page.get_by_label("I pay this myself").check()
    _check("ticked, it is posted", _posted(page) == ["on"], str(_posted(page)))

    page.select_option("#transaction_type_id", types["Income"])
    _settle(page)
    _check("income hides it", not _visible(page, _TICK))
    _check("and posts none", _posted(page) == [], str(_posted(page)))

    page.goto(f"{DEV_BASE_URL}/security", wait_until="load")
    page.go_back(wait_until="load")
    _settle(page)
    _check("after Back it is still income's: hidden, and posting none",
           not _visible(page, _TICK) and _posted(page) == [], str(_posted(page)))

    page.select_option("#transaction_type_id", types["Expense"])
    _settle(page)
    _check("an expense shows it again, ticked as it was left",
           _visible(page, _TICK) and _posted(page) == ["on"], str(_posted(page)))
