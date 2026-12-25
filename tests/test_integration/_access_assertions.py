"""What an answer to a probe of another owner's data must be.

Shared by ``test_access_control.py`` and
``test_access_control_planning_pages.py``; the first grades the two helpers.
"""


def _assert_not_found(response, msg=""):
    """Assert a strict 404 response from a cross-user IDOR probe.

    After commit C-31 (F-087 / F-084), every owner-scoped route
    rejects cross-user access with HTTP 404 -- the ``get_or_404``
    /``get_owned_via_parent`` helpers in
    :mod:`app.utils.auth_helpers` collapse "not found" and
    "not yours" into the same response per the project security
    rule.  This helper enforces the contract strictly: a 302
    redirect (the legacy flash + redirect pattern) is treated as
    a regression because the looser response leaks resource
    existence to the attacker.

    Use :func:`_assert_redirected_to_login` for routes guarded
    only by ``@login_required`` (no ownership check) where an
    unauthenticated probe legitimately returns a login redirect.

    Args:
        response: The Flask test client response.
        msg: Optional context message for the assertion.
    """
    assert response.status_code == 404, (
        f"Expected 404 but got {response.status_code}. "
        f"User B may have accessed User A's resource. {msg}"
    )


def _assert_redirected_to_login(response, msg=""):
    """Assert a 302 redirect to the login page.

    Used for routes guarded only by ``@login_required`` -- the
    Flask-Login extension responds to unauthenticated requests
    with a 302 to the configured login view regardless of whether
    the resource exists or who owns it.  Cross-user (authenticated)
    probes against owner-scoped routes must use
    :func:`_assert_not_found` instead.

    The location header is verified to point at ``/login`` so a
    misconfigured redirect (for example, to the dashboard or a
    third-party site) cannot pass this check silently.

    Args:
        response: The Flask test client response.
        msg: Optional context message for the assertion.
    """
    assert response.status_code == 302, (
        f"Expected 302 but got {response.status_code}. {msg}"
    )
    location = response.headers.get("Location", "")
    assert "/login" in location, (
        f"Expected redirect to /login but got {location!r}. {msg}"
    )
