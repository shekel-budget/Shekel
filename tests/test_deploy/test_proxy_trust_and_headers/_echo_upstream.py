"""Shekel Budget App -- The stub upstream the nginx runtime tests put where Gunicorn is.

Run inside the stub container (``python /upstream.py``); the runtime tests,
the shared nginx's and the bundled one's (``test_bundled_nginx.py``),
import only its names, so the header they read is spelled once.  It answers
every GET and HEAD with 200 and reports what nginx forwarded:
each ``X-Forwarded-For`` it received comes back joined in the response header
:data:`SAW_FORWARDED_FOR`, so a test reads what the app would have read.
"""

import http.server

# The port shekel.conf's ``set $upstream_shekel shekel-prod-app:8000;`` names,
# and the bundled nginx.conf's ``server app:8000;``.
PORT = 8000

# The response header that carries the X-Forwarded-For nginx sent upstream.
SAW_FORWARDED_FOR = "X-Upstream-Saw-Forwarded-For"

# What SAW_FORWARDED_FOR carries when nginx sent no X-Forwarded-For at all.
NONE_SENT = "(none)"


class EchoUpstream(http.server.BaseHTTPRequestHandler):
    """Answer 200 with an empty body, echoing the X-Forwarded-For received."""

    def _answer(self) -> None:
        """Send 200 and the joined X-Forwarded-For values nginx sent."""
        received = self.headers.get_all("X-Forwarded-For") or [NONE_SENT]
        self.send_response(200)
        self.send_header(SAW_FORWARDED_FOR, ", ".join(received))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """Answer a GET, nginx's readiness probe and the tests' requests.

        Pylint: ``invalid-name`` -- BaseHTTPRequestHandler dispatches each
        request to a method named ``do_<METHOD>``.
        """
        self._answer()

    def do_HEAD(self) -> None:  # pylint: disable=invalid-name
        """Answer a HEAD, which the tests' header captures send.

        Pylint: ``invalid-name`` -- BaseHTTPRequestHandler dispatches each
        request to a method named ``do_<METHOD>``.
        """
        self._answer()


if __name__ == "__main__":
    http.server.HTTPServer(("", PORT), EchoUpstream).serve_forever()
