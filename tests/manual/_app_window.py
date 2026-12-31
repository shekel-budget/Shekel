"""The app in one real browser window, whose answers a check can hold back.

Shared by ``verify_a_phone_follows_a_change.py``, ``verify_two_quick_ticks.py``,
``verify_a_purchase_opens_at_a_tap.py`` and ``verify_an_envelopes_window.py``;
``verify_popup_over_a_card.py`` holds a press before the app sees it, so it keeps a window of
its own and asks and answers through :func:`ask` and :func:`answer`.

**The browser talks to the app in-process**, as ``verify_raise_refusal_redraw.py`` says: every
request is answered by the Flask test client of the suite's own fixtures, on the private cluster
``./scripts/test.sh`` gives the run.  A read can be HELD here: it is answered as of the moment it
was sent and delivered when the test says, so "while the first is being read" is a state and never
a race.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

from flask.testing import FlaskClient
from playwright.sync_api import Browser, Locator, Page, Request, Route, sync_playwright
from werkzeug.test import TestResponse

#: The origin the page is served from; every request to it is intercepted.
ORIGIN = "http://shekel.test"

#: A computer's window.
COMPUTER = {"width": 1280, "height": 900}

#: The least a thumb needs each way (WCAG 2.5.5, Apple's guidelines).
THUMB = 44

#: A phone upright: a common one, and a narrow one.
PHONES = {390: {"width": 390, "height": 844}, 360: {"width": 360, "height": 740}}

#: How far apart, in pixels, the points are that ask what a tap reaches.
_STEP = 2

#: Each control an element shows, but for those inside *but*, and where a tap reaches it, asked of
#: the page point by point: a stretched button is reached where it is stretched to, a tick or a
#: half by its label too, and one under another is not.
_PRESSED = """(list, {step, but}) => {
    const reached = (x, y) => {
        const at = document.elementFromPoint(x, y)?.closest('button, a, input, select, label');
        return at?.control?.matches('[type="checkbox"], [type="radio"]') ? at.control : at;
    };
    return Array.from(list.querySelectorAll('button, input:not([type=hidden]), select'))
        .filter((e) => e.checkVisibility({visibilityProperty: true}))
        .filter((e) => !(but && e.closest(but)) && !e.disabled)
        .map((e) => {
            e.scrollIntoView({block: 'center', behavior: 'instant'});
            const middle = e.getBoundingClientRect().top + e.offsetHeight / 2;
            const top = Math.max(0, middle - 120), end = Math.min(innerHeight, middle + 120);
            const xs = [], ys = [];
            for (let y = top; y < end; y += step)
                for (let x = 0; x < innerWidth; x += step)
                    if (reached(x, y) === e) { xs.push(x); ys.push(y); }
            return {
                what: e.ariaLabel || e.name || e.textContent.trim() || e.className,
                points: xs.length,
                width: Math.max(...xs) - Math.min(...xs) + step,
                height: Math.max(...ys) - Math.min(...ys) + step,
            };
        });
}"""

#: Longer than an answer's swap, the reads it sets off and a page read take here.
SETTLED_MS = 1200


@contextmanager
def chromium() -> Iterator[Browser]:
    """A Chromium with no window on the screen, closed on the way out."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            yield browser
        finally:
            browser.close()


def ask(client: FlaskClient, request: Request) -> TestResponse:
    """Send the browser's *request* to the app, and return its response.

    The app is handed the headers its own scripts set, and what the body is.
    """
    parts = urlsplit(request.url)
    headers = {
        name: value for name, value in request.headers.items()
        if name.lower().startswith(("hx-", "shekel-"))
    }
    if "content-type" in request.headers:
        headers["Content-Type"] = request.headers["content-type"]
    return client.open(
        parts.path + (f"?{parts.query}" if parts.query else ""),
        method=request.method, headers=headers,
        data=request.post_data_buffer, follow_redirects=True,
    )


def answer(route: Route, response: TestResponse) -> None:
    """Give the browser *response*; one it has stopped waiting for goes nowhere."""
    route.fulfill(
        status=response.status_code, headers=dict(response.headers),
        body=response.get_data(),
    )


def pressed(element: Locator, but: str = "") -> list[dict]:
    """Each control *element* shows, but for those inside *but*, and where a tap reaches it."""
    return element.evaluate(_PRESSED, {"step": _STEP, "but": but})


def too_small(controls: list[dict]) -> list[dict]:
    """The controls a thumb could miss: under 44 pixels a way, or with a hole in what it covers.

    A rounded corner takes a few points from a full one.
    """
    return [
        one for one in controls
        if one["width"] < THUMB or one["height"] < THUMB
        or one["points"] * _STEP ** 2 < 0.95 * one["width"] * one["height"]
    ]


def in_view(target: Locator) -> bool:
    """Whether all of *target* is on the screen, and a tap at its foot reaches it."""
    return target.evaluate("""(e) => {
        const r = e.getBoundingClientRect();
        const foot = document.elementFromPoint(r.left + r.width / 2, r.bottom - 4);
        return r.top >= 0 && r.bottom <= innerHeight && e.contains(foot);
    }""")


class AppWindow:
    """The app's page in one browser window, and what it sent.

    Attributes:
        page: The Playwright page.
        sent: Each request since the page was opened, ``"GET /grid/phone"``.
        holding: The ends of the paths whose reads are held.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer every request of *page* by *client*."""
        self.page = page
        self.sent: list[str] = []
        self.holding: tuple[str, ...] = ()
        self._client = client
        self._held: list[tuple[Route, TestResponse]] = []
        page.route(f"{ORIGIN}/**", self._receive)

    def _receive(self, route: Route) -> None:
        """Answer a request now, or keep what it is answered with for later."""
        request = route.request
        path = urlsplit(request.url).path
        if not path.startswith("/static"):
            self.sent.append(f"{request.method} {path}")
        response = ask(self._client, request)
        if self.holding and path.endswith(self.holding):
            self._held.append((route, response))
        else:
            answer(route, response)

    def deliver_the_held(self) -> int:
        """Deliver every held answer in the order they were asked for, and say how many."""
        self.holding = ()
        held, self._held = self._held, []
        for route, response in held:
            answer(route, response)
        self.settle()
        return len(held)

    def settle(self) -> None:
        """Wait past a swap and whatever it sets off."""
        self.page.wait_for_timeout(SETTLED_MS)

    def visit(self, path: str) -> None:
        """Open the page at *path*, what it sends counted from here."""
        self.page.goto(f"{ORIGIN}{path}")
        self.settle()
        self.sent.clear()
