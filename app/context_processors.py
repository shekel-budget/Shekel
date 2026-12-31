"""
Shekel Budget App -- the Jinja context processors, and what every page asks of the last press.

The four processors Flask runs for each template the application renders, each
adding its values to what the route passed: the welcome checklist, the
companion role's id, the security-event banner and the tax-law notice.  The
last reads the owner gate, :func:`_current_user_is_owner`.  The owner's
two-factor enrolment banner was a fifth until step#3452: every account must
have two-factor, and the login gate holds one without it at setup, so no page
it could show on is reached.  Beside them, a function ``base.html`` calls:
what a press kept for the next page (:mod:`app.utils.next_page`), which is
gone once read, so no fragment may ask for it.  ``create_app`` calls
:func:`register_context_processors` and owns nothing about what any of them
computes.

**Its own module because the factory has a line ceiling and this is a concern,
not plumbing**, the reason ``app/__init__.py`` already gave its Jinja filters
(:mod:`app.jinja_filters`) and its error handlers (:mod:`app.error_handlers`)
theirs.  Merging ``dev`` into step#1183's branch on 2026-11-02 took the
factory to 1,001 lines against pylint's 1,000, and these processors were its
largest single concern.
"""

from flask import Flask
from flask_login import current_user

from app import ref_cache, tax_law
from app.enums import RoleEnum
from app.services import tax_law_alarm
from app.services.onboarding_service import OnboardingChecklist
from app.utils import dates
from app.utils.next_page import said_before_this_page
from app.utils.security_events import KIND_DISPLAY, banner_visible_for


def register_context_processors(app: Flask) -> None:
    """Register the welcome-checklist, companion-role, security-event and
    tax-law-notice context processors on *app*, in that order, and what the last
    press says to the next page.

    Args:
        app: The Flask application being built.
    """
    app.add_template_global(said_before_this_page)

    @app.context_processor
    def inject_onboarding():
        """Inject the welcome checklist so base.html can show/hide the banner.

        Hands the template an
        :class:`~app.services.onboarding_service.OnboardingChecklist`, which
        queries nothing until the template reads a fact (ruling
        ``balance:R-BAL117``, ledger row balance:N-328): a fragment that never draws
        the layout asks none of them.
        """
        if not current_user.is_authenticated:
            return {}

        # Onboarding is meaningless for companion users -- they share the
        # linked owner's budget data via linked_owner_id and cannot create
        # their own accounts, categories, pay periods, salary profiles, or
        # templates.  Omit the checklist entirely so the banner's `onboarding
        # is defined` guard in base.html evaluates False, and no checklist
        # fact is ever asked on a companion page.
        try:
            if current_user.role_id == ref_cache.role_id(RoleEnum.COMPANION):
                return {}
        except (RuntimeError, KeyError):
            # ref_cache not yet initialized (e.g. during migration).  Fall
            # through to the checklist; owner users are the common case
            # during those windows and its queries still give the right
            # answer.
            pass

        return {"onboarding": OnboardingChecklist(current_user.id)}

    @app.context_processor
    def inject_role_ids():
        """Make role IDs available in all templates for role-based rendering."""
        try:
            return {"COMPANION_ROLE_ID": ref_cache.role_id(RoleEnum.COMPANION)}
        except (RuntimeError, KeyError):
            # ref_cache not yet initialized (e.g. during migration).
            return {"COMPANION_ROLE_ID": None}

    @app.context_processor
    def inject_security_event_banner():
        """Compute whether the security-event "was this you?" banner renders.

        Returns three template variables consumed by ``base.html`` and
        ``_security_event_banner.html``:

          * ``security_event_visible`` (bool) -- whether the partial
            should be included at all.  False for unauthenticated
            visitors and for users with no recorded event or with a
            dismissal more recent than the latest event.
          * ``security_event_kind`` (str | None) -- the bare kind
            string used by the partial to look up display copy.
            None when the banner is not visible.
          * ``security_event_display`` (dict) -- the
            ``KIND_DISPLAY`` mapping.  Always set so the partial can
            do ``security_event_display.get(...)`` without an extra
            None guard.

        The visibility decision is delegated entirely to
        :func:`~app.utils.security_events.banner_visible_for` so the
        same comparison drives both the rendering side and the
        dismiss-route's idempotency guard.

        Failure modes return ``security_event_visible=False`` so the
        banner errs on the side of NOT appearing during ambiguous
        startup windows.  Showing a banner that points to a broken
        endpoint would be worse than briefly missing the alert.

        Audit reference: F-091 / commit C-16 of the 2026-04-15
        security remediation plan.
        """
        # ``security_event_display`` is exposed unconditionally so the
        # partial can run a ``.get(kind)`` without a separate
        # ``defined`` check.  The dict reference itself carries no PII
        # and is cheap to ship into every template render.
        defaults = {
            "security_event_visible": False,
            "security_event_kind": None,
            "security_event_display": KIND_DISPLAY,
        }

        if not current_user.is_authenticated:
            return defaults

        # ``banner_visible_for`` reads two columns off the user row;
        # both are already loaded by Flask-Login's user_loader so
        # this is in-memory, not an extra query.
        if not banner_visible_for(current_user):
            return defaults

        return {
            "security_event_visible": True,
            "security_event_kind": current_user.last_security_event_kind,
            "security_event_display": KIND_DISPLAY,
        }

    @app.context_processor
    def inject_tax_law_notice():
        """Hand ``base.html`` what the tax-law notice names, for the owner only.

        Returns one template variable, ``tax_law_gaps``: what
        :func:`app.services.tax_law_alarm.alarm` names as missing at the
        NOTICE stage on the owner's display-timezone today.  It is empty --
        and ``base.html`` draws no banner -- when the law is complete through
        the year that day calls for.  From November 1 that is next year, so
        the banner appears on every owner page until next year's law is added
        (rulings salary:R-SAL74, R-SAL86 and R-SAL87: every page, owner only,
        no close button).

        Owner only: the owner is the one who can have the law added.  It
        queries nothing -- the law is a module constant -- so an owner's
        render, a partial that never draws the layout included, pays one clock
        read and a walk of the law's few years.
        """
        if not _current_user_is_owner():
            return {"tax_law_gaps": ()}
        return {
            "tax_law_gaps": tax_law_alarm.alarm(
                tax_law.LAW, dates.display_today(), tax_law_alarm.Stage.NOTICE,
            ),
        }


def _current_user_is_owner() -> bool:
    """Return True iff the request has an authenticated OWNER-role user.

    The gate the owner-only tax-law notice reads.  It fails CLOSED: while the
    reference cache cannot name the owner role (mid-migration or mid-startup)
    nobody is confirmed an owner, so the notice does not show -- a banner in
    an ambiguous startup window is worse than one missed for a moment.

    Returns:
        bool: Whether the current user is authenticated and holds the owner
            role.
    """
    if not current_user.is_authenticated:
        return False
    try:
        owner_role_id = ref_cache.role_id(RoleEnum.OWNER)
    except (RuntimeError, KeyError):
        # ref_cache not yet initialised (e.g. during migration or
        # mid-startup).  Fail closed -- absent role data, we cannot
        # confirm the user is an owner.
        return False
    return current_user.role_id == owner_role_id
