"""The recurring form's "Money left over" choice, driven in a real browser (step#6530).

What rendered HTML cannot say of it, each read from a real ``FormData`` or from
the layout: that nothing is picked and nothing can be sent until something is,
that a Type of Income takes the choice off the screen AND out of the
submission, that turning back to Expense brings the pick back, and that each of
those acts re-fetches a repeating item's live preview with the answer it leaves
(an envelope's paychecks are compared on their last day, a bill's on its due
day, ruling R-PC89).  And of a stored item, that "Starting with" is on the screen
and in the submission only while another answer than today's is picked.

Then the browser's Back (step#4991): the answer and its paycheck are as they were
left, on a stored item, on a new one turned to income, and on a stored income turned
to an expense.  Each page is read once it has loaded, which is when its script sets it.
"""
from urllib.parse import parse_qs, urlsplit

from _recurrence_form_kit import (
    DEV_BASE_URL,
    _check,
    _select_unit_by_id,
    _settle,
    _sql,
    _watch_previews,
)

#: The three answers, in the order the form offers them.
_NAMES = ["Back to checking", "Carries over", "Unpaid until paid"]


def _posted(page) -> list[str]:
    """Return every ``leftover_answer_id`` the form would post now."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('leftover_answer_id')"""
    )


def _posted_start(page) -> list[str]:
    """Return every ``leftover_start_period_id`` the form would post now."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('leftover_start_period_id')"""
    )


def _shown(page, selector: str = "[data-leftover-setting]") -> bool:
    """Return whether *selector*, the choice by default, takes up space on the page."""
    return page.evaluate(
        """wanted => document.querySelector(wanted)
                 .getClientRects().length > 0""", selector,
    )


def _answers_asked(previews: list[str]) -> list[list[str] | None]:
    """Return the answer each preview request named, ``None`` for one naming none."""
    return [
        parse_qs(urlsplit(url).query).get("leftover_answer_id") for url in previews
    ]


def _drive_leftover_choice(page) -> None:
    """Pick, turn to income, turn back, on a new recurring item's form.

    Args:
        page: The Playwright page.
    """
    print("\n=== transaction: money left over ===")
    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="load")
    ids = dict(row.split("|")[::-1] for row in _sql(
        "SELECT id, name FROM ref.leftover_answers"))
    types = dict(row.split("|")[::-1] for row in _sql(
        "SELECT id, name FROM ref.transaction_types"))

    names = [
        " ".join(name.split())
        for name in page.locator(".leftover-choice__name").all_text_contents()
    ]
    _check("the three answers are offered, in order", names == _NAMES, str(names))
    _check("nothing is picked on a new item", _posted(page) == [], str(_posted(page)))
    _check("so the form cannot be sent", not page.evaluate(
        """() => Array.from(document.getElementsByName('leftover_answer_id'))
                 .every(box => box.checkValidity())"""))

    # A new item has no schedule, so there is nothing to preview until it has.
    _select_unit_by_id(page, _sql(
        "SELECT id FROM ref.recurrence_units WHERE name = 'period'")[0])
    previews, stop = _watch_previews(page)
    page.get_by_label("Carries over").check()
    _settle(page)
    _check("picking one re-fetches the preview with it",
           _answers_asked(previews) == [[ids["Carries over"]]], str(previews))
    _check("and it is what the form posts",
           _posted(page) == [ids["Carries over"]], str(_posted(page)))

    page.select_option("#transaction_type_id", types["Income"])
    _settle(page)
    _check("income hides the choice", not _shown(page))
    _check("and posts none", _posted(page) == [], str(_posted(page)))
    _check("and re-fetches the preview without it",
           _answers_asked(previews)[1:] == [None], str(previews))

    page.select_option("#transaction_type_id", types["Expense"])
    _settle(page)
    _check("an expense shows it again", _shown(page))
    _check("with the pick it had",
           _posted(page) == [ids["Carries over"]], str(_posted(page)))
    stop()
    _check("and re-fetches the preview with it",
           _answers_asked(previews)[2:] == [[ids["Carries over"]]], str(previews))


def _an_envelope_never_changed() -> list[str]:
    """Return ``["id|answer"]`` of a stored repeating envelope with one answer ever, or none."""
    return _sql(
        "SELECT d.id, a.name FROM budget.transaction_templates d "
        "JOIN ref.leftover_answers a ON a.id = d.leftover_answer_id "
        "JOIN budget.recurrence_rules r ON r.transaction_template_id = d.id "
        "WHERE a.is_pooled AND d.archived_on IS NULL AND NOT EXISTS ("
        "  SELECT 1 FROM budget.leftover_answer_changes c "
        "  WHERE c.transaction_template_id = d.id) "
        "ORDER BY d.id LIMIT 1")


def _drive_leftover_start(page) -> None:
    """Pick another answer on a stored item's form, and take it back.  Saves nothing.

    Args:
        page: The Playwright page.
    """
    print("\n=== transaction: money left over, starting with a paycheck ===")
    stored = _an_envelope_never_changed()
    if not stored:
        print("   SKIP  no stored envelope that has never changed its answer")
        return
    item_id, answer = stored[0].split("|")
    page.goto(f"{DEV_BASE_URL}/templates/{item_id}/edit", wait_until="load")
    start = "[data-leftover-start]"
    _check("a stored item opens without Starting with", not _shown(page, start))
    _check("and posts no paycheck", _posted_start(page) == [], str(_posted_start(page)))

    page.get_by_label("Unpaid until paid").check()
    _settle(page)
    current = _sql(
        "SELECT p.id FROM budget.pay_periods p "
        "JOIN budget.transaction_templates d ON d.user_id = p.user_id "
        f"WHERE d.id = {item_id} AND p.start_date <= "
        "  (now() AT TIME ZONE 'America/New_York')::date "
        "ORDER BY p.start_date DESC LIMIT 1")
    _check("another answer shows it", _shown(page, start))
    _check("and posts the current paycheck", _posted_start(page) == current,
           f"{_posted_start(page)} against {current}")

    page.get_by_label(answer).check()
    _settle(page)
    _check("the answer it had hides it again", not _shown(page, start))
    _check("and posts no paycheck again",
           _posted_start(page) == [], str(_posted_start(page)))


def _as_left(page) -> dict:
    """Return the Type, what the question posts, and which of its two parts are seen."""
    return {
        "type": page.input_value("#transaction_type_id"),
        "answer": _posted(page),
        "start": _posted_start(page),
        "asks": _shown(page),
        "asks from when": page.locator("[data-leftover-start]").count() > 0
        and _shown(page, "[data-leftover-start]"),
    }


def _back_to(page, said: str) -> None:
    """Leave the form, press Back, and check the question is as it was left.

    Args:
        page: The Playwright page, on the form, its choices made.
        said: What was done to the form, for the labels.
    """
    _settle(page)
    left = _as_left(page)
    page.evaluate("() => { window.keptInMemory = true; }")
    page.goto(f"{DEV_BASE_URL}/security", wait_until="load")
    page.go_back(wait_until="load")
    _settle(page)
    _check(f"{said}: Back fetched the page again",
           page.evaluate("() => window.keptInMemory === undefined"), "kept in memory")
    found = _as_left(page)
    _check(f"{said}: the question is as it was left", found == left, f"{left} -> {found}")


def _drive_leftover_back(page) -> None:
    """Answer, leave and come Back, on each form whose question another choice turns on or off.

    Args:
        page: The Playwright page.  Nothing is saved.
    """
    print("\n=== transaction: money left over, after Back ===")
    types = dict(row.split("|")[::-1] for row in _sql(
        "SELECT id, name FROM ref.transaction_types"))

    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="load")
    page.get_by_label("Carries over").check()
    page.select_option("#transaction_type_id", types["Income"])
    _back_to(page, "a new item turned to income")

    stored = _an_envelope_never_changed()
    if stored:
        page.goto(f"{DEV_BASE_URL}/templates/{stored[0].split('|')[0]}/edit", wait_until="load")
        page.get_by_label("Unpaid until paid").check()
        page.select_option("#leftover-start", index=2)
        picked = page.input_value("#leftover-start")
        _back_to(page, "another answer from a later paycheck")
        _check("and it would start with the paycheck picked",
               _posted_start(page) == [picked], f"{picked} -> {_posted_start(page)}")
    else:
        print("   SKIP  no stored envelope that has never changed its answer")

    income = _sql(
        "SELECT d.id FROM budget.transaction_templates d "
        "JOIN budget.recurrence_rules r ON r.transaction_template_id = d.id "
        f"WHERE d.transaction_type_id = {types['Income']} AND d.archived_on IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM salary.salary_profiles s WHERE s.template_id = d.id) "
        "ORDER BY d.id LIMIT 1")
    if not income:
        print("   SKIP  no stored income of its own to turn into an expense")
        return
    page.goto(f"{DEV_BASE_URL}/templates/{income[0]}/edit", wait_until="load")
    page.select_option("#transaction_type_id", types["Expense"])
    page.get_by_label("Carries over").check()
    _back_to(page, "a stored income turned to an expense")
