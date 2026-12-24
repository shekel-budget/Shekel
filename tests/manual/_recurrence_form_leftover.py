"""The recurring form's "Money left over" choice, driven in a real browser (step#6530).

What rendered HTML cannot say of it, each read from a real ``FormData`` or from
the layout: that nothing is picked and nothing can be sent until something is,
that a Type of Income takes the choice off the screen AND out of the
submission, that turning back to Expense brings the pick back, and that each of
those acts re-fetches a repeating item's live preview with the answer it leaves
(an envelope's paychecks are compared on their last day, a bill's on its due
day, ruling R-PC89).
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


def _shown(page) -> bool:
    """Return whether the choice takes up space on the page."""
    return page.evaluate(
        """() => document.querySelector('[data-leftover-setting]')
                 .getClientRects().length > 0"""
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
    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="domcontentloaded")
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
