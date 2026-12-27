"""The edit form's list of what is due next, driven in a real browser (step#5216).

An edit form whose definition has dates lists them with what a change does to each, and the
dots in that list are the form's own control (**ruling#5860**, **ruling#6161**).  pytest reads
the list off its route and posts a dot by hand.  What only a browser can say is here: that
the page fetches the list and puts it on screen, that a dot pressed there is what the form
would post, that it outlives a change that lists nothing for a moment and not a new date,
that the keyboard keeps its place when an answer replaces the list, that the day an amount
takes effect asks for it again (task#6758), that a line fits a phone, that each dot beside a
change of how often it repeats is on a bill due now, and that a dot pressed outlives a list
that fails to load (task#6414).

It writes nothing: no form is submitted.  Its fetches are counted by the two list routes'
own limits, not by the preview's.
"""
import re
from datetime import date, datetime, timedelta

from _recurrence_form_kit import (
    CARD_PAYMENTS,
    NEWEST_TERMS,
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
        f"JOIN {NEWEST_TERMS} s ON s.rule_id = r.id "
        "JOIN ref.recurrence_units u ON u.id = s.unit_id "
        "WHERE t.archived_on IS NULL AND u.name = 'month' AND s.interval_n = 1 "
        "AND r.end_date IS NULL AND r.max_occurrences IS NULL ORDER BY t.id",
    ),
    "transfer": (
        "/transfers/{id}/edit",
        "SELECT t.id FROM budget.transfer_templates t "
        "JOIN budget.recurrence_rules r ON r.transfer_template_id = t.id "
        f"JOIN {NEWEST_TERMS} s ON s.rule_id = r.id "
        "JOIN ref.recurrence_units u ON u.id = s.unit_id "
        "WHERE t.archived_on IS NULL AND u.name = 'month' AND s.interval_n = 1 "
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
    """Return each line's day after the save, ``None`` for "no change" or "no longer due"."""
    return [
        None if words.strip() in ("no change", "no longer due")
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


def _due_beside_a_dot(page) -> list[str]:
    """Return what each line with a dot says under "Due now"."""
    return page.locator(
        "#recurrence-preview label.coming-dates__row .coming-dates__now"
    ).all_inner_texts()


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

    _check_a_list_that_fails(page, label)
    _check_the_day_accounts_change(page, label)
    _check_a_new_repeat(page, label, before)

    # The answer to the date is still on its way when the form stops repeating.
    page.fill("#starts_on", typed.isoformat())
    page.locator("#starts_on").blur()
    page.select_option("#recurrence_unit", "")
    _settle(page)
    _check(f"{label}: a form that no longer repeats lists nothing and posts no dot",
           _lines(page) == [] and _posted_dot(page) == [], str(_lines(page)))


def _check_the_day_accounts_change(page, label: str) -> None:
    """Check a day typed in "Amount effective from" asks for the list again, and says it.

    That day decides which bills go to an account picked in the same edit (task#6758), and
    nothing else on the page asks when it changes.

    Args:
        page: The Playwright page.
        label: What each check is named for.
    """
    with page.expect_request("**/coming-dates*") as asked:
        page.fill("#effective_from", "2026-02-01")
        page.locator("#effective_from").blur()
    _settle(page)
    _check(f"{label}: the day an amount takes effect is sent with the list's question",
           "effective_from=2026-02-01" in asked.value.url, asked.value.url)
    page.fill("#effective_from", "")
    page.locator("#effective_from").blur()
    _settle(page)


def _is_made_to_fail(message) -> bool:
    """Whether a console *message* is the browser's line for the answer the check below fails.

    The run ends by checking the console is empty, and Chromium writes one for every answer
    of 400 or more.
    """
    return "503" in message.text and "/coming-dates" in message.location["url"]


def _check_a_list_that_fails(page, label: str) -> None:
    """Check a dot pressed stays, and is what the form would post, when its list fails to load.

    Args:
        page: The Playwright page, a date typed that more than one bill could take.
        label: What each check is named for.
    """
    page.route("**/coming-dates*", lambda route: route.fulfill(status=503, body=""))
    due_now = _due_beside_a_dot(page)[0]
    first = _dot(page, 0)
    page.locator("#recurrence-preview label.coming-dates__row").first.click()
    _settle(page)
    _check(f"{label}: a dot pressed outlives a list that fails, beside the day it is due now",
           _lines(page) == [due_now] and _posted_dot(page) == [first]
           and "The one you picked is kept" in page.inner_text("#recurrence-preview"),
           f"{page.inner_text('#recurrence-preview')} posted={_posted_dot(page)}")
    page.unroute("**/coming-dates*")


def _check_a_new_repeat(page, label: str, opened: list[date | None]) -> None:
    """Check every dot beside "every 2 months" is on a bill the page opened with.

    Args:
        page: The Playwright page, on a monthly definition with a date typed.
        label: What each check is named for.
        opened: The days it opened with, each a bill due now.
    """
    page.fill("#interval_n", "2")
    page.locator("#interval_n").blur()
    _settle(page)
    due_now = _due_beside_a_dot(page)
    due = {f"{day:%b} {day.day}, {day.year}" for day in opened}
    _check(f"{label}: beside a new repeat each dot is on a bill due now",
           bool(due_now) and set(due_now) <= due and len(set(due_now)) == len(due_now),
           str(_lines(page)))
    page.fill("#interval_n", "1")
    page.locator("#interval_n").blur()
    _settle(page)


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
