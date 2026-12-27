"""The app in one real browser window, whose answers a check can hold back.

Shared by ``verify_a_phone_follows_a_change.py`` and ``verify_two_quick_ticks.py``.

**The browser talks to the app in-process**, as ``verify_raise_refusal_redraw.py`` says: every
request is answered by the Flask test client of the suite's own fixtures, on the private cluster
``./scripts/test.sh`` gives the run.  A read can be HELD here: it is answered as of the moment it
was sent and delivered when the test says, so "while the first is being read" is a state and never
a race.
"""

from urllib.parse import urlsplit

from flask.testing import FlaskClient
from playwright.sync_api import Page, Route
from werkzeug.test import TestResponse

#: The origin the page is served from; every request to it is intercepted.
ORIGIN = "http://shekel.test"

#: A computer's window.
COMPUTER = {"width": 1280, "height": 900}

#: Longer than an answer's swap, the reads it sets off and a page read take here.
SETTLED_MS = 1200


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
        parts = urlsplit(request.url)
        if not parts.path.startswith("/static"):
            self.sent.append(f"{request.method} {parts.path}")
        headers = {
            name: value for name, value in request.headers.items()
            if name.lower().startswith(("hx-", "shekel-"))
        }
        if "content-type" in request.headers:
            headers["Content-Type"] = request.headers["content-type"]
        response = self._client.open(
            parts.path + (f"?{parts.query}" if parts.query else ""),
            method=request.method, headers=headers,
            data=request.post_data_buffer, follow_redirects=True,
        )
        if self.holding and parts.path.endswith(self.holding):
            self._held.append((route, response))
        else:
            self._deliver(route, response)

    @staticmethod
    def _deliver(route: Route, response: TestResponse) -> None:
        """Give the browser *response*; one it has stopped waiting for goes nowhere."""
        route.fulfill(
            status=response.status_code, headers=dict(response.headers),
            body=response.get_data(),
        )

    def deliver_the_held(self) -> int:
        """Deliver every held answer in the order they were asked for, and say how many."""
        self.holding = ()
        held, self._held = self._held, []
        for route, response in held:
            self._deliver(route, response)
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
