"""The browser that the checks of this folder open the app's page in (``_app_window.py``)."""

from collections.abc import Callable, Iterator

import pytest
from playwright.sync_api import Browser, Page

from tests.manual._app_window import COMPUTER, PHONES, chromium


@pytest.fixture(name="browser", scope="module")
def _browser() -> Iterator[Browser]:
    """One Chromium for a module, each case in a window of its own."""
    with chromium() as browser:
        yield browser


@pytest.fixture(name="a_page")
def _a_page(browser) -> Iterator[Callable[["str | int"], Page]]:
    """Open a page in a window of its own: ``a_page("computer")``, or ``a_page(360)`` a phone's.

    No script error on any of them passes.
    """
    windows, errors = [], []

    def a_page(size: "str | int") -> Page:
        window = browser.new_context(**(
            {"viewport": COMPUTER} if size == "computer"
            else {"viewport": PHONES[size], "has_touch": True, "is_mobile": True}
        ))
        windows.append(window)
        page = window.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        return page

    yield a_page
    for window in windows:
        window.close()
    assert not errors, errors
