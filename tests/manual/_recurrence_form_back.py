"""The recurrence form's Back drive: what was typed comes back, set as it was left (step#4991).

After the browser's Back, Chromium fetches the page again (it is ``no-store``) and puts back what
was typed, between the scripts running and ``pageshow``, with no event, and skips every control
that is disabled when it looks.  So a script that set the page as it ran, or a server that drew a
box ``disabled`` for being off, brought a bill typed as every 3 months back as every 1, with its
rows hidden.  Only a browser's own Back shows it: rendered HTML holds none of this.

``verify_recurrence_form.py`` runs it once per form kind.  It makes few changes, because each
fetches the preview and a whole run has about 10 to spare within the hourly limit
(``_recurrence_form_kit.FIELD_SPACING_MS``).
"""
from _recurrence_form_kit import DEV_BASE_URL, _check, _settle, _unit_ids, _watch_previews

#: What the drive types: a date with a weekday reading to offer, and an end after it.
_STARTS_ON = "2027-03-16"
_END_DATE = "2028-03-16"

#: The rows the script shows and hides.
_ROWS = (
    "field-interval", "field-max-per-month", "field-placement", "field-starts-on",
    "field-repeats-on", "field-end-bound", "field-end-date", "field-max-occurrences",
    "recurrence-fields",
)


def _as_left(page) -> dict[str, list]:
    """Return what the form would post and which of its rows show.

    The CSRF token is left out: each render signs its own.

    Args:
        page: The Playwright page, on the form.

    Returns:
        ``posts``, the ``[name, value]`` pairs of a real ``FormData``, and
        ``shows``, each of :data:`_ROWS` with whether it is seen.  A row the
        form does not draw raises rather than reading as hidden.
    """
    return page.evaluate(
        """(rows) => ({
            posts: Array.from(new FormData(document.getElementById('recurrence_unit').form))
                .filter(([name]) => name !== 'csrf_token'),
            shows: rows.map(id => [id, document.getElementById(id).getClientRects().length > 0]),
        })""",
        list(_ROWS),
    )


def _drive_back(page, kind: str, url: str) -> None:
    """Type a repeat, open another page, press Back, and compare the form with how it was left.

    Args:
        page: The Playwright page.
        kind: "transaction" or "transfer", for the labels.
        url: The create form's path.
    """
    print(f"\n=== {kind} Back: {url} ===")
    page.goto(f"{DEV_BASE_URL}{url}", wait_until="load")
    page.select_option("#recurrence_unit", _unit_ids(page)["months"])
    page.fill("#interval_n", "3")
    page.fill("#starts_on", _STARTS_ON)
    page.select_option("#recurrence_end_mode", "on_date")
    page.fill("#end_date", _END_DATE)
    page.locator("#end_date").blur()
    _settle(page)
    left = _as_left(page)
    posts = dict(left["posts"])
    _check(f"{kind} B: the form holds what the drive typed before it leaves",
           (posts.get("interval_n"), posts.get("starts_on"), posts.get("end_date"))
           == ("3", _STARTS_ON, _END_DATE), str(left["posts"]))
    page.evaluate("() => { window.keptInMemory = true; }")

    page.goto(f"{DEV_BASE_URL}/security", wait_until="load")
    previews, stop = _watch_previews(page)
    page.go_back(wait_until="load")
    _settle(page)
    stop()

    _check(f"{kind} B: Back fetched the page again, so the browser put the values back",
           page.evaluate("() => window.keptInMemory === undefined"), "kept in memory")
    found = _as_left(page)
    _check(f"{kind} B: it would post what it would have before", found["posts"] == left["posts"],
           f"{left['posts']} -> {found['posts']}")
    _check(f"{kind} B: it shows the rows it showed before", found["shows"] == left["shows"],
           f"{left['shows']} -> {found['shows']}")
    _check(f"{kind} B: the preview is asked once, for what was typed",
           len(previews) == 1 and "interval_n=3" in previews[0]
           and f"end_date={_END_DATE}" in previews[0], str(previews))
