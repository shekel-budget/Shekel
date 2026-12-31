"""The recurring forms' question about a closed bank, driven in a real browser (step#1253).

"If the bank is closed that day, it comes out" is asked only where a closed bank would move
the item (ruling#7744).  What rendered HTML cannot say of it: that it is on the screen AND in
the submission exactly while it is asked, since it is drawn hidden and a hidden control still
posts; that turning it off and on again keeps the answer; that a Type of Income words it "it
comes in"; and that the browser's Back finds it as it was left (step#4991).

:func:`_check_closed_day` is read by the drives that pick each repeat
(``_recurrence_form_cadence.py``) and a card to pay (``_recurrence_form_due_date_drive.py``),
so those cases ask the preview nothing more; :func:`_drive_closed_day` picks the rest, on a new
bill's form.  Nothing is saved.
"""
from _recurrence_form_kit import (
    DEV_BASE_URL,
    _check,
    _select_unit_by_id,
    _settle,
    _sql,
    _unit_ids,
    _visible,
)

_FIELD = "field-closed-day"

#: What each choice posts.
_AFTER, _BEFORE = "false", "true"


def _posted(page) -> list[str]:
    """Return every ``business_day_before`` the form would post now."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('business_day_before')"""
    )


def _question(page) -> str:
    """Return the question as it is worded now."""
    return page.locator(f"#{_FIELD} label").inner_text()


def _check_closed_day(page, label: str, asked: bool, answer: str = _AFTER) -> None:
    """Check the question is asked, posting *answer*, or is neither shown nor posted.

    Args:
        page: The Playwright page.
        label: What the check is named for.
        asked: Whether a closed bank would move the item as the form stands.
        answer: What it posts where it is asked.
    """
    seen = (_visible(page, _FIELD), _posted(page))
    _check(
        f"{label}: what a closed bank does is {'asked' if asked else 'not asked'}",
        seen == ((True, [answer]) if asked else (False, [])), str(seen),
    )


def _drive_closed_day(page) -> None:
    """Answer, turn to income, come Back, then an envelope and a card, on a new bill's form.

    Args:
        page: The Playwright page.
    """
    print("\n=== transaction: a closed bank ===")
    types = dict(row.split("|")[::-1] for row in _sql(
        "SELECT id, name FROM ref.transaction_types"))
    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="load")
    _select_unit_by_id(page, _unit_ids(page)["months"])
    _check_closed_day(page, "a monthly bill", True)
    _check("it is worded for a bill",
           _question(page) == "If the bank is closed that day, it comes out", _question(page))

    page.select_option("#business_day_before", _BEFORE)
    page.select_option("#transaction_type_id", types["Income"])
    page.goto(f"{DEV_BASE_URL}/security", wait_until="load")
    page.go_back(wait_until="load")
    _settle(page)
    _check_closed_day(page, "after Back, income taken before", True, _BEFORE)
    _check("and it is worded for income",
           _question(page) == "If the bank is closed that day, it comes in", _question(page))

    page.select_option("#transaction_type_id", types["Expense"])
    page.get_by_label("Carries over").check()
    _settle(page)
    _check_closed_day(page, "an envelope", False)
    page.get_by_label("Unpaid until paid").check()
    _settle(page)
    _check_closed_day(page, "a bill again", True, _BEFORE)

    card = page.locator("#account_id option[data-is-a-card]")
    if card.count() == 0:
        print("   SKIPPED (a bill on a card): this database holds no card")
        return
    page.select_option("#account_id", card.first.get_attribute("value"))
    _settle(page)
    _check_closed_day(page, "a bill on a card", False)
