"""step#7101: a finished paycheck says how close it came to what Shekel had shown for it.

What moves, and nothing else:

1. **A page there was none of**, How close in Analytics (ruling#7896).  A forecast is written from
   the night after the release on, and the past is not rebuilt, so no paycheck has an answer yet:
   the page holds no amount, and it has no paycheck to be asked for by name.
2. **Settings, General** (ruling#7897), which is the section Settings opens on: what close means,
   250.00 as it starts, is said once, last.  The days allowed beside it are no amount.

Budget's page says the same amounts: an end balance becomes a link where a forecast was written,
and none is.
"""

_CLOSE_WITHIN = "250.00"
_SETTINGS = ("page/settings", "page/settings/general")


def expected(figures, _records):
    """Return *figures* with the new page, and what close means at the end of Settings."""
    said = {page: [] if figures[page] == "no amount" else [figures[page]] for page in _SETTINGS}
    return {
        **figures,
        "page/analytics/how-close": "no amount",
        **{page: ", ".join([*before, _CLOSE_WITHIN]) for page, before in said.items()},
    }
