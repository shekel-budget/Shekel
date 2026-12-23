"""
Shekel Budget App -- The session interface: a file that is everyone's has no session

The session is one signed cookie, so the last answer to set it wins.  A
browser asks for the site's files by itself, on its own schedule and
sometimes as another program, and what comes back is the same whoever asks.
So a request for one is given no session at all: nobody is signed in on it,
there is nothing for session protection to judge or the idle stamp to move,
and its answer sets no session cookie (step#2538).

**Why the session, and not each thing that writes to it.**  Flask opens a
session for every request and sends back whatever changed it.  On a file's
request the activity stamp, the login gate's message, Flask-Login's session
protection and the 404 page's form token each did, and one such answer could
undo what the page's own request had just written, a passkey ceremony's
state, or sign the person out: a file asked for under another User-Agent
looked like a stolen session.  With no session to write to, nothing added
later can bring that back.

The rest of a request is untouched: the security headers, the request id and
the log line are a file's as they are a page's, though the line names no user.
"""

from flask import Flask, Request, Response
from flask.sessions import SecureCookieSession, SecureCookieSessionInterface, SessionMixin
from werkzeug.exceptions import HTTPException

#: Every file that is the same for everyone, by ENDPOINT NAME: Flask's own
#: ``static`` and the files :mod:`app.routes.static_pass` serves at the
#: site's root.  Public too, since nobody is signed in on a request for one:
#: :data:`app.login_gate.PUBLIC_ENDPOINTS` takes them from here.
FILE_ENDPOINTS = frozenset({
    "static",
    "static_pass.web_manifest",
    "static_pass.service_worker",
    "static_pass.favicon",
    "static_pass.touch_icon",
})


class _NoSession(SecureCookieSession):
    """What a file's request holds in a session's place: empty, and never sent.

    A session all the same, rather than Flask's null session, which refuses
    to be written to: a missing static file is answered with the 404 page,
    and that page makes a form token.  It may, and the token goes nowhere.
    """


class ShekelSessionInterface(SecureCookieSessionInterface):
    """Flask's signed-cookie session, for every request but a file's."""

    def open_session(self, app: Flask, request: Request) -> SecureCookieSession | None:
        """Open the browser's session, or none where a file is asked for.

        Args:
            app: The application serving the request.
            request: The request, its URL not matched yet.

        Returns:
            A :class:`_NoSession` for a file; Flask's own answer otherwise,
            ``None`` where the app has no secret key among them.
        """
        if self._asks_for_a_file(app, request):
            return _NoSession()
        return super().open_session(app, request)

    def save_session(
        self, app: Flask, session: SessionMixin, response: Response,
    ) -> None:
        """Send the session back where it changed, and a file's never.

        Args:
            app: The application serving the request.
            session: What :meth:`open_session` returned.
            response: The answer, whose headers this may set.
        """
        if isinstance(session, _NoSession):
            return
        super().save_session(app, session, response)

    @staticmethod
    def _asks_for_a_file(app: Flask, request: Request) -> bool:
        """Return whether *request*'s URL is one of :data:`FILE_ENDPOINTS`.

        Matched here because Flask opens the session before it matches the
        URL, and by the app's own map, so the two matches cannot disagree.
        It costs about ten microseconds a request (measured 2026-12-23, 253
        rules).

        Args:
            app: The application serving the request.
            request: The request.

        Returns:
            True for a file; False for any other endpoint, and for a URL,
            method or host the match refuses.  Flask meets that refusal
            again itself and answers with its error page, which has the
            browser's ordinary session.
        """
        try:
            rule, _ = app.create_url_adapter(request).match(return_rule=True)
        except HTTPException:
            return False
        return rule.endpoint in FILE_ENDPOINTS
