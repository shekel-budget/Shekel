"""The edit form's list of what is due next, driven in a real browser (step#5216).

An edit form whose definition has dates lists them with what a change does to each, and the
dots in that list are the form's own control (**ruling#5860**, **ruling#6161**).  pytest reads
the list off its route and posts a dot by hand.  What only a browser can say is here: that
the page fetches the list and puts it on screen, that a dot pressed there is what the form
would post, that it outlives a change that lists nothing for a moment and not a new date,
that the keyboard keeps its place when an answer replaces the list, and that a line fits a
phone.

It writes nothing: no form is submitted.  Its fetches are counted by the two list routes'
own limits, not by the preview's.
"""
import re
from datetime import date, datetime, timedelta

from _recurrence_form_kit import (
    CARD_PAYMENTS,
    DEV_BASE_URL,
    _check,
    _settle,
    _sql,
)

#: The two sizes the list is laid out for: a desktop window and a phone.
_SIZES = {"desktop": {"width": 1280, "height": 1000}, "phone": {"width": 390, "height": 844}}

#: The line of the list the drive types a date for: the third, so two come before it.
_TYPED_FOR = 2

#: Each kind's edit forms to try: monthly, active, unlimited, and no loan's or card's payment.
_MONTHLY = {
    "transaction": (
        "/templates/{id}/edit",
        "SELECT t.id FROM budget.transaction_templates t "
        "JOIN budget.recurrence_rules r ON r.transaction_template_id = t.id "
        "JOIN ref.recurrence_units u ON u.id = r.unit_id "
        "WHERE t.is_active AND u.name = 'month' AND r.interval_n = 1 "
        "AND r.end_date IS NULL AND r.max_occurrences IS NULL ORDER BY t.id",
    ),
    "transfer": (
        "/transfers/{id}/edit",
        "SELECT t.id FROM budget.transfer_templates t "
        "JOIN budget.recurrence_rules r ON r.transfer_template_id = t.id "
        "JOIN ref.recurrence_units u ON u.id = r.unit_id "
        "WHERE t.is_active AND u.name = 'month' AND r.interval_n = 1 "
        "AND r.end_date IS NULL AND r.max_occurrences IS NULL "
        "AND t.to_account_id NOT IN (SELECT account_id FROM budget.loan_params) "
        f"AND t.id NOT IN {CARD_PAYMENTS} ORDER BY t.id",
    ),
}


def _lines(page) -> list[str]:
    """Return each line of the list as its owner reads it, the column heads left out."""
    return [
        " ".join(words.split()) for words in page.locator(
            "#recurrence-preview .coming-dates__row:not(.coming-dates__row--head)"
        ).all_inner_texts()
    ]


def _after(page) -> list[date | None]:
    """Return each line's day after the save, ``None`` where it says "no change"."""
    return [
        None if "no change" in words
        else datetime.strptime(words.strip(), "%b %d, %Y").date()
        for words in page.locator("#recurrence-preview .coming-dates__after").all_inner_texts()
    ]


def _posted_dot(page) -> list[str]:
    """Return the places the form would post for "which one", from a real ``FormData``."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('next_due_taken_by')"""
    )


def _dot(page, line: int) -> str | None:
    """Return the place the dot of *line* posts, or ``None`` where it has no dot."""
    row = page.locator(
        "#recurrence-preview .coming-dates__row:not(.coming-dates__row--head)"
    ).nth(line).locator("input[name=next_due_taken_by]")
    return row.get_attribute("value") if row.count() else None


def _type_date(page, day: date) -> None:
    """Type *day* into "Next due", leave the box, and let the list come back."""
    page.fill("#starts_on", day.isoformat())
    page.locator("#starts_on").blur()
    _settle(page)


def _drive_coming_dates(page) -> None:
    """Check the list on one bill's and one transfer's edit form, at both sizes.

    Args:
        page: The Playwright page.
    """
    for kind, (edit_path, query) in _MONTHLY.items():
        found = _sql(query)
        print(f"\n=== {kind} coming dates: {edit_path} ===")
        if not found:
            print(f"   SKIPPED: this database holds no active monthly {kind} without an end")
            continue
        for size, viewport in _SIZES.items():
            page.set_viewport_size(viewport)
            _drive_one(page, f"{kind} CD {size}", edit_path.format(id=found[0]))
    page.set_viewport_size(_SIZES["desktop"])


def _drive_one(page, label: str, path: str) -> None:
    """Type a date for the third line, press the first, and change the form around the pick.

    Args:
        page: The Playwright page.
        label: What each check is named for.
        path: The edit form's path.
    """
    page.goto(f"{DEV_BASE_URL}{path}", wait_until="domcontentloaded")
    page.wait_for_selector("#recurrence-preview .coming-dates")
    before = _after(page)
    _check(f"{label}: it opens on the dates as they are, with no dot",
           "Due next:" in page.inner_text("#recurrence-preview")
           and len(before) > _TYPED_FOR and _posted_dot(page) == [],
           str(_lines(page)))
    if len(before) <= _TYPED_FOR:
        return

    # A day of the third one's own month, so the third one takes it.
    third = before[_TYPED_FOR]
    typed = third + timedelta(days=5 if third.day <= 20 else -5)
    _type_date(page, typed)
    own = _dot(page, _TYPED_FOR)
    _check(f"{label}: a date in the third one's month moves it and the later ones",
           _after(page)[:_TYPED_FOR + 1] == [None] * _TYPED_FOR + [typed],
           str(_lines(page)))
    _check(f"{label}: the form would post the third one's dot",
           own is not None and _posted_dot(page) == [own],
           f"posted={_posted_dot(page)} dot={own}")
    _check_drawn(page, label)

    page.locator("#recurrence-preview label.coming-dates__row").first.click()
    _settle(page)
    first = _dot(page, 0)
    _check(f"{label}: the first one pressed takes the date instead",
           _after(page)[0] == typed and _posted_dot(page) == [first] != [own],
           f"{_lines(page)} posted={_posted_dot(page)}")
    _check(f"{label}: the keyboard stays on the dot pressed",
           page.evaluate("document.activeElement.value") == first,
           page.evaluate("document.activeElement.outerHTML")[:120])

    page.select_option("#recurrence_end_mode", "on_date")
    _settle(page)
    _check(f"{label}: an end with no date yet lists nothing",
           _lines(page) == [], str(_lines(page)))
    page.select_option("#recurrence_end_mode", "never")
    _settle(page)
    _check(f"{label}: the dot pressed is still the one marked after it",
           _posted_dot(page) == [first], str(_posted_dot(page)))

    _type_date(page, typed + timedelta(days=1))
    _check(f"{label}: a new date gives the dot back to the third one",
           _posted_dot(page) == [own], str(_posted_dot(page)))

    # The answer to the date is still on its way when the form stops repeating.
    page.fill("#starts_on", typed.isoformat())
    page.locator("#starts_on").blur()
    page.select_option("#recurrence_unit", "")
    _settle(page)
    _check(f"{label}: a form that no longer repeats lists nothing and posts no dot",
           _lines(page) == [] and _posted_dot(page) == [], str(_lines(page)))


def _check_drawn(page, label: str) -> None:
    """Check the marked line is tinted and no line is wider than the list holding it.

    Args:
        page: The Playwright page, a date typed.
        label: What each check is named for.
    """
    tint = page.locator(".coming-dates__row--taking").evaluate(
        "el => getComputedStyle(el).backgroundColor"
    )
    _check(f"{label}: the marked line is tinted",
           not re.fullmatch(r"rgba\(0, 0, 0, 0\)|transparent", tint), tint)
    wide = page.evaluate(
        """() => Array.from(document.querySelectorAll('.coming-dates__row'))
                 .filter(row => row.scrollWidth > row.clientWidth).length"""
    )
    _check(f"{label}: every line fits", wide == 0, f"{wide} lines overflow")
