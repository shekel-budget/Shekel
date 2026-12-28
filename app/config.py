"""
Shekel Budget App -- Configuration

One function an environment, each returning the settings Flask runs that environment under:
development (host ``flask run``), the containerized dev app, the test suite, production, and
the deploy (the migrations, the seeds and the owner-login maintenance scripts).
:func:`configuration` builds the one named, and ``create_app`` calls it, with the name in the
FLASK_ENV environment variable when it is given none.

**The environment is read when a configuration is built, never when this module is imported.**
So importing ``app`` asks nothing of the environment, a process reads only the settings of the
configuration it runs under, and a script that must use one database in particular hands
``create_app`` its address rather than changing the environment before the import.
"""

import os
from collections.abc import Callable

from dotenv import load_dotenv
from sqlalchemy.pool import NullPool

from app.utils.passkey_origin import relying_party_id
from app.utils.sign_in_lifetimes import KNOWN_LIFETIME

# Load .env file if present (development convenience).  At import rather than when a
# configuration is built, so that what reads the environment before then
# (``scripts/seed_user.py``'s password guard) reads what the configuration will.
load_dotenv()

#: What one configuration sets, by Flask's name for each.
Settings = dict[str, object]

#: The pay periods a new schedule projects unless its owner says otherwise: about two years of
#: biweekly ones.
DEFAULT_PAY_PERIOD_HORIZON = 52
#: The days between paydays a schedule form opens on: biweekly.
DEFAULT_PAY_CADENCE_DAYS = 14

#: The configuration the deploy runs under (ruling#3451), the one that serves no request.
DEPLOY = "deploy"


# Known placeholder SECRET_KEY values that have appeared in this
# repository's history, .env.example, or docker-compose files.  Any
# value in this set must be rejected at production startup because it
# is publicly known and cannot provide cryptographic confidentiality
# for session cookies or itsdangerous-signed tokens.  See audit
# findings F-001, F-016, F-110, F-111.
#
# ``replaced_by_docker_secret`` is the placeholder the audit's Commit
# C-38 runbook tells operators to leave in ``.env`` when migrating
# to Docker secrets (Posture 2).  In steady-state Posture 2 the web
# server's entrypoint (``entrypoint.sh``, through ``_load_secret`` in
# ``scripts/_entrypoint_lib.sh``) overwrites the env value with the real
# secret from ``/run/secrets/secret_key`` before this check runs, so the
# placeholder is not seen here.  But if the secret file is missing
# or unreadable, the placeholder remains -- catching it here closes
# the gap where the operator believes they are on Posture 2 but is
# actually running on the publicly-known placeholder.
_KNOWN_DEFAULT_SECRETS = frozenset({
    "dev-only-change-me-in-production",
    "change-me-to-a-random-secret-key",
    "dev-secret-key-not-for-production",
    "replaced_by_docker_secret",
})

# Minimum acceptable SECRET_KEY length for production.  32 characters
# matches the output of ``secrets.token_hex(16)`` (16 bytes / 128 bits
# of entropy) which is the floor recommended by ASVS L2 V6.4.2.  The
# generation command in .env.example produces a 64-char hex string
# (32 bytes / 256 bits) which is well above this floor.
_MIN_SECRET_KEY_LENGTH = 32

# Sentinel password embedded in the ``.env.example`` DATABASE_URL
# template, which logs in as the database owner (ruling#3608), so
# a fresh checkout cannot accidentally boot under the historically-leaked
# default ``shekel_pass``.  An operator who copies ``.env.example`` to
# ``.env`` and forgets to substitute their own password is met with a
# loud app-level ``ValueError`` from ``_reject_sentinel`` below, rather
# than a generic Postgres "password authentication failed" at connect
# time.
# See audit finding F-109 and the C-38 follow-up Issue 3 in
# ``shekel-audits/security-2026-04-15/c-38-followups.md``.
#
# The token is intentionally specific (uppercase, hyphen-delimited,
# 39 chars) so that a real password is extremely unlikely to contain
# it as a substring.  It names the password that replaces it, the
# owner's (``OWNER_ROLE_PASSWORD``), not the superuser's.  The
# substring check is correct here because the token surfaces inside a
# postgres URI ``user:password@host`` form; parsing the URI would be
# heavier and is unnecessary given the specificity of the marker.
_DATABASE_URL_SENTINEL = "REPLACE-ME-WITH-THE-OWNER-ROLE-PASSWORD"

#: What an error calls an address ``create_app`` was handed, where one the environment gave is
#: called by its variable.
_GIVEN = "The database address given"

#: What a setting that is on or off may say for on, in any case.
_ON = ("true", "1", "yes")


def _reject_sentinel(uri: str | None, *, var_name: str) -> str | None:
    """Raise ``ValueError`` when a connection URI still embeds the sentinel.

    Companion of ``_DATABASE_URL_SENTINEL``.  Callers pass the value
    they just resolved from ``os.getenv(var_name)`` (or its fallback)
    and either get the URI back unchanged or a clear app-level error
    that names where it came from and points at ``.env.example``.

    Args:
        uri: A SQLAlchemy connection URI, or ``None``.  ``None`` and
            empty strings fall through unchanged so the caller's own
            missing-URI validation (e.g. :func:`_production`'s
            "DATABASE_URL must be set in production" branch) still
            fires at the right layer.
        var_name: Where the address came from, to mention in the
            error message -- ``"DATABASE_URL"``, ``"DATABASE_URL_APP"``,
            ``"TEST_DATABASE_URL"`` or :data:`_GIVEN`.  Naming the
            precise variable lets the operator find the offending entry
            in their ``.env`` without grepping.

    Returns:
        The ``uri`` unchanged when it does not embed the sentinel
        (including the ``None`` and empty-string cases).

    Raises:
        ValueError: When ``uri`` contains ``_DATABASE_URL_SENTINEL``.
            The message names both the source and the sentinel so
            the remediation is actionable from the error text alone.
    """
    if uri and _DATABASE_URL_SENTINEL in uri:
        raise ValueError(
            f"{var_name} still embeds the .env.example sentinel "
            f"password '{_DATABASE_URL_SENTINEL}'.  Copy "
            ".env.example to .env and replace the sentinel with the "
            "password of the login the URL names before starting the "
            "application or the test suite.  See audit finding "
            "F-109 / Commit C-38 follow-up Issue 3."
        )
    return uri


def _is_on(name: str, default: str) -> bool:
    """Return whether the environment turns *name* on (:data:`_ON`).

    Args:
        name: The environment variable.
        default: What an unset one says.
    """
    return os.getenv(name, default).lower() in _ON


#: The driver arguments EVERY configuration connects with (plan step
#: balance:X-dj): one dict, so development, the suite and production cannot
#: open their connections in different ways.
#:
#: ``connect_timeout``: fail in 5 seconds when the database host is
#: unreachable instead of waiting for the system TCP timeout (120+ seconds).
#:
#: ``prepare_threshold=None`` turns OFF psycopg 3's automatic server-side
#: prepared statements -- by default it prepares a statement once a single
#: connection has run it five times.  psycopg2 never prepared, and the suite is
#: not built to grade the path: its ``NullPool`` closes a connection
#: at check-in, so a statement must repeat five times inside ONE checkout to be
#: prepared there, while production's ``QueuePool`` keeps a connection across
#: requests for up to ``pool_recycle`` -- the two would run the prepared path
#: at different rates, and production would own failure modes no test sees (a
#: generic plan PostgreSQL may choose for a prepared statement, and a prepared
#: statement whose result columns DDL on another connection has changed, which
#: PostgreSQL refuses with "cached plan must not change result type" rather
#: than re-planning).  What it gives up is the parse each REPEAT of a
#: statement would have skipped once prepared, and the planning too once
#: PostgreSQL settled on a generic plan for it.  Ruled as an application of
#: R-BAL207 by the coordinating session, 2026-10-05.
_DRIVER_CONNECT_ARGS = {"connect_timeout": 5, "prepare_threshold": None}


def _shared() -> Settings:
    """Return the settings every environment starts from, the environment's own among them."""
    return {
        # Flask core.  No fallback default: production must fail closed
        # when SECRET_KEY is missing.  Dev and test paths set this via
        # the developer's .env file or, in the test suite, conftest.py.
        "SECRET_KEY": os.getenv("SECRET_KEY"),

        # MFA -- Fernet key for encrypting TOTP secrets at rest.  Held here
        # for ``create_app``'s warning that none is set: ``mfa_service``
        # reads the environment at each call, the retired keys of
        # ``TOTP_ENCRYPTION_KEY_OLD`` with it.
        "TOTP_ENCRYPTION_KEY": os.getenv("TOTP_ENCRYPTION_KEY"),

        # SQLAlchemy
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        # Development's; the suite and production state their own pool
        # options and carry the same driver arguments.
        "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": dict(_DRIVER_CONNECT_ARGS)},

        # ---- Session lifetime + idle timeout + step-up auth -----------------
        #
        # Three cooperating settings bound the "unattended access" blast
        # radius for a stolen session cookie or a forgotten signed-in
        # browser.  See audit findings F-006, F-035, F-045 / commit C-10.

        # The oldest session cookie Flask will open: KNOWN_LIFETIME, the thirty
        # days a session lasts after its sign-in, however active
        # (ruling#3069, ruling#3926).  Flask refuses a cookie signed longer ago than
        # this whether or not the session is permanent (its
        # ``SecureCookieSessionInterface.open_session`` hands it to itsdangerous
        # as ``max_age``), and the activity hook in ``app/__init__.py`` re-signs
        # the cookie on every signed-in request, so whatever this is set to is an
        # idle limit.  Its old setting, ``SESSION_LIFETIME_HOURS`` (12), was a
        # second idle rule beside IDLE_TIMEOUT_MINUTES: a longer idle window
        # still signed a browser out after 12 hours.  At KNOWN_LIFETIME it never
        # cuts in first: a signed-in session's cookie is signed no earlier than
        # its sign-in, so one older than this is a sign-in past its thirty days,
        # which ``load_user`` refuses by its record.  The bounds on an open
        # session are Shekel's own, IDLE_TIMEOUT_MINUTES below and the thirty
        # days.  Not read from the environment: the thirty days are a ruling,
        # not a deployment's choice.  Sessions stay non-permanent, so the cookie
        # still ends with the browser and Flask-Login's ``strong`` session
        # protection (F-038 / C-07) keeps wiping the session on IP / User-Agent
        # drift, which a permanent session is exempt from.  Nothing signs a
        # browser back in once its session cookie is gone: step#2173 deleted
        # "Remember me", whose cookie could not be revoked (ruling#2406).
        "PERMANENT_SESSION_LIFETIME": KNOWN_LIFETIME,

        # Maximum gap between authenticated requests before ``load_user``
        # rejects the session: the one idle rule, since Flask's cookie age
        # above never cuts in first (ruling#3926).  This is a single-owner
        # budget app holding only account balances and budget items -- no bank
        # links, no account numbers, no PII beyond an email -- reached only
        # behind full authentication.  The unattended-access blast radius of a
        # stale-but-still-open browser is therefore low, and a short idle
        # window mostly punishes the legitimate owner: a 30-minute timeout
        # bounced them back to a full password + MFA login whenever they
        # stepped away from an open tab and came back.  A 12-hour (720 min)
        # window covers a normal day of on-and-off use without that
        # friction, while still expiring a forgotten session overnight.
        # Operators who want a tighter window can override via
        # IDLE_TIMEOUT_MINUTES in .env.  Refreshed by the ``before_request``
        # hook in ``app/__init__.py`` on every authenticated request;
        # checked by ``load_user`` via ``_session_last_activity_at``.
        "IDLE_TIMEOUT_MINUTES": int(os.getenv("IDLE_TIMEOUT_MINUTES", "720")),

        # Maximum age of the most recent password verification before
        # ``fresh_login_required`` redirects to ``/reauth``.  Five
        # minutes is the default ASVS L2 V4.3.3 step-up window: long
        # enough that a sequence of related high-value operations (e.g.
        # adjust anchor balance, then add a deduction, then update tax
        # config) does not require multiple re-auths in a row, short
        # enough that a session-hijack attacker who lacks the password
        # cannot ride a stolen cookie into a destructive operation.
        # Adding a passkey is begun only with three of these minutes left
        # (``app/routes/auth/security_passkeys.py``), so at 3 or fewer none
        # can be added.
        "FRESH_LOGIN_MAX_AGE_MINUTES": int(
            os.getenv("FRESH_LOGIN_MAX_AGE_MINUTES", "5")
        ),

        # Largest request body the app will read, in bytes.  Set because plan
        # step ``bank_import:X-f6a`` gives the app its FIRST file upload (a bank
        # statement), and Werkzeug's default is unlimited: without a ceiling, one
        # authenticated POST can be made to consume as much memory as the sender
        # is willing to send.  Werkzeug raises ``RequestEntityTooLarge`` (413)
        # above it; ``app.error_handlers`` turns that into a sentence.
        #
        # **512 KB against a measured need of 59 KB, and the number is small on
        # purpose.**  An adversarial review measured what a CSV parse costs: a
        # payload of many one-cell rows expands ~52x in list overhead while it is
        # being read (5.24 MB of input -> 273 MB resident).  The app container is
        # capped at 1 GB with two Gunicorn workers and a ~250 MB baseline, so a
        # multi-megabyte ceiling put an OOM kill within reach of two concurrent
        # uploads.  512 KB is ~9x the developer's own full year-to-date export and
        # bounds the worst case to tens of megabytes.  Nginx caps the body at 5 MB
        # independently (``deploy/nginx-*``), so this is the binding limit.
        #
        # **It is the ONE bound on every request body, form or upload** (ruling
        # R-BAL218, developer 2026-10-06).  Werkzeug weighs a body against it
        # before anything parses it, whatever its type.  Since Werkzeug 3.1.9 it
        # is the ONLY bound on an ordinary (urlencoded) form: Flask's
        # ``MAX_FORM_MEMORY_SIZE`` (500,000 bytes, its default, never set here)
        # was the tighter bound on such a body through 3.1.8, and now weighs only
        # a multipart TEXT part; the one multipart form here (the upload) carries
        # two short ones.  The arguments this app makes about a crafted body rest
        # on this number -- ``StatementMatchSchema``'s note in
        # ``app/schemas/validation/statements.py`` prices a crafted Reconcile
        # pass against it -- and ``TestTheUploadCeiling`` in
        # ``tests/test_config/test_settings_every_config_shares.py`` pins the
        # value and grades it on a form body, at the ceiling and one byte past it.
        "MAX_CONTENT_LENGTH": 512 * 1024,

        # Budget defaults, for the templates that open a form on them.
        "DEFAULT_PAY_PERIOD_HORIZON": DEFAULT_PAY_PERIOD_HORIZON,
        "DEFAULT_PAY_CADENCE_DAYS": DEFAULT_PAY_CADENCE_DAYS,

        # Registration toggle -- set to 'false' to disable public /register.
        "REGISTRATION_ENABLED": _is_on("REGISTRATION_ENABLED", default="true"),

        # ---- Flask-Limiter -------------------------------------------------
        #
        # Storage backend URI for rate-limit counters: the in-memory store,
        # for the configurations that run where no Valkey runs beside them
        # (host ``flask run``, ruling#2619, and the suite, which then needs
        # no Valkey).  The configurations that run in a container beside
        # Valkey take its socket file instead (:func:`_valkey_store`), so
        # counters are shared across Gunicorn workers and survive
        # ``docker compose restart app`` cycles -- see audit finding F-034
        # and remediation Commit C-06.  No
        # environment variable names the store (ruling#2633): the
        # deployment fixes where it is, so nothing can leave it unset and
        # there is no fallback.
        "RATELIMIT_STORAGE_URI": "memory://",

        # Default ceiling, per known browser, else per signed-in account, else
        # per client (``rate_limit_key``), applied to every route that does NOT carry
        # an explicit ``@limiter.limit`` decorator.  As of audit verification
        # (Phase A 2026-04-15) only 4 of ~93 mutating routes have an explicit
        # rate limit.  Without this ceiling, an authenticated attacker could
        # spam any unprotected mutating endpoint at full request rate.  The
        # numbers are conservative enough to permit normal HTMX-driven grid
        # editing while still capping abuse: each route is counted by itself,
        # so a change and each of the reads the grid sends after it have the
        # whole ceiling to themselves.  Format: semicolon-separated list of
        # ``<count> per <window>`` strings, parsed by Flask-Limiter into
        # individual Limit objects.
        "RATELIMIT_DEFAULT": "200 per hour;30 per minute",

        # The callers whose X-Forwarded-For the app believes, so that it sees each
        # client's address rather than nginx's.  The same setting gunicorn reads
        # for the forwarded scheme (gunicorn.conf.py), and it is required there, so
        # a gunicorn process cannot reach this empty; empty here trusts no caller,
        # so each client counts as the socket's peer: a process run directly, and
        # the dev container, which sets no list.  Parsed and refused if malformed
        # in ``create_app``.
        "FORWARDED_ALLOW_IPS": os.getenv("FORWARDED_ALLOW_IPS", ""),

        # Fail-closed posture: if Valkey becomes unreachable, do NOT silently
        # drop rate-limit checks (which would let an attacker brute-force
        # auth during a Valkey outage), and do NOT fall back to per-worker
        # in-memory counting (which re-introduces the multi-worker drift
        # documented in F-034).  Both flags are explicitly False so the
        # storage exception bubbles up to the 500 handler -- the operator
        # sees an auth outage, not a silent posture degradation.  This is
        # the developer's deliberate choice over the operator-friendly
        # fail-open default; see shekel-audits/security-2026-04-15/
        # remediation-plan.md Phase D-12.
        "RATELIMIT_IN_MEMORY_FALLBACK_ENABLED": False,
        "RATELIMIT_SWALLOW_ERRORS": False,

        # Emit X-RateLimit-* headers on every limited response.  Helps the
        # operator (and any front-end retry logic) understand current
        # consumption without inspecting Valkey directly.
        "RATELIMIT_HEADERS_ENABLED": True,

        # Use the moving-window strategy so that bursts spread across the
        # window boundary cannot double the effective limit.  fixed-window
        # is Flask-Limiter's default but is easy to game (4 requests at
        # 14:59:59 + 4 requests at 15:00:01 = 8 requests in 2 seconds under
        # a "5 per 15 minutes" rule).  moving-window keeps a sliding count.
        "RATELIMIT_STRATEGY": "moving-window",

        # ---- Passkeys (step#2538) -------------------------------------------
        #
        # The site's origin, as a browser writes it (``https://`` and the host,
        # no path): every passkey ceremony is bound to it, and the relying party
        # id is its host, derived by ``app.utils.passkey_origin.relying_party_id``
        # and never read from a request's ``Host`` header.  A passkey made on one
        # origin works on no other, so the test site's passkeys are its own.
        # ``None`` where the environment names none; development and the suite
        # each state one, and production refuses to build without one, or with
        # one no browser writes (task#3488).  Production's is named in
        # ``deploy/docker-compose.prod.yml``; ``docker-compose.yml`` passes a
        # bundled install's from its ``.env``.
        "PASSKEY_ORIGIN": os.getenv("PASSKEY_ORIGIN"),
    }


#: Where the rate limiter's store is for the configurations that run in a container beside it
#: (ruling#2633): Valkey's socket file, which ``deploy/valkey/start.sh`` makes (its
#: ``--unixsocket``) in the folder every compose file mounts at ``/run/valkey``
#: (ruling#2612).  The deployment fixes it, so the app names it here and takes it from nowhere
#: else.  The ``valkey+unix`` scheme makes limits use the valkey client, the one the lock holds
#: (ruling R-BAL298), over a socket file.
_VALKEY_STORE = "valkey+unix:///run/valkey/valkey.sock"
#: The ACL user the app logs in to its store as (``deploy/valkey/users.acl``).
_VALKEY_USER = "shekel"
#: The variable the store's password arrives in, the source ``start.sh`` reads too.
#: ``entrypoint.sh`` fills it, through ``_load_secret`` (``scripts/_entrypoint_lib.sh``), from
#: ``/run/secrets/valkey_password`` where that file is mounted (production,
#: ``deploy/docker-compose.prod.yml``), as ``start.sh`` reads the file first; each compose file
#: sets it otherwise.
_VALKEY_PASSWORD = "VALKEY_PASSWORD"


def _valkey_store() -> Settings:
    """Return the rate limiter's store for a configuration that runs in a container beside
    Valkey (the containerized dev app's and production's): its socket file
    (:data:`_VALKEY_STORE`), logged in as :data:`_VALKEY_USER` with the password Valkey reads.

    The password reaches limits as a storage option, which limits passes to the valkey client
    beside the address, never inside it, so no character a password holds can change what the
    address names.

    Raises:
        ValueError: When ``VALKEY_PASSWORD`` is unset or empty.  The app could not log in
            to its store, and with the limiter fail-closed every rate-limited request
            would fail while the boot and ``/health`` passed, so the boot stops here by
            name instead.
    """
    password = os.getenv(_VALKEY_PASSWORD)
    if not password:
        raise ValueError(
            f"{_VALKEY_PASSWORD} is not set, so the app could not log in to its "
            f"rate-limit store as {_VALKEY_USER!r}.  Production reads it from "
            "/run/secrets/valkey_password (deploy/docker-compose.prod.yml mounts it); "
            "docker-compose.yml sets it from SHEKEL_VALKEY_PASSWORD in .env."
        )
    return {
        "RATELIMIT_STORAGE_URI": _VALKEY_STORE,
        "RATELIMIT_STORAGE_OPTIONS": {"username": _VALKEY_USER, "password": password},
    }


def _runtime_database_uri(given: str | None, default: str | None = None) -> str | None:
    """Return the database URI the runtime app should connect under.

    Production provisions two PostgreSQL logins beside the superuser,
    ``shekel_user``, whose password never leaves the database container
    (``deploy/postgres/provision_roles.sh``; ruling#3412, ruling#3413):

    * ``shekel_owner`` (owner) -- owns every object and runs the
      migrations, the seeds and the audit cleanup, in the migrate service,
      whose entrypoint (``scripts/owner_entrypoint.sh``) exposes its URL as
      ``DATABASE_URL``.
    * ``shekel_app`` (least-privilege) -- DML-only role with no
      ability to ``DROP TABLE``, ``ALTER TABLE``, or otherwise mutate
      the schema.  An attacker with RCE in the Gunicorn process
      cannot use ``shekel_app`` to remove the audit triggers that
      this commit adds.  The least-privilege URL is exposed as
      ``DATABASE_URL_APP``.

    The runtime app prefers ``DATABASE_URL_APP`` whenever it is set,
    falling back to ``DATABASE_URL`` otherwise.  The deploy does not
    come here: :func:`_deploy` reads ``DATABASE_URL`` alone, which is
    what a script that must run as the owner is built under
    (``scripts/audit_cleanup.py``).

    Args:
        given: The address ``create_app`` was handed, which is used
            whatever the environment names; ``None`` when it was not.
        default: Fallback URI used when neither ``DATABASE_URL_APP``
            nor ``DATABASE_URL`` is set in the environment.  ``None``
            in production (forcing :func:`_production`'s check to
            raise), a peer-auth local URL in development.

    Returns:
        The URI as a string, or ``default`` when neither env var is
        set.  Callers must propagate ``None`` to whichever validation
        the configuration performs.

    Raises:
        ValueError: When the resolved URI still embeds the
            ``.env.example`` sentinel password -- see
            ``_reject_sentinel`` for the failure-mode rationale.  The
            error names :data:`_GIVEN`, ``DATABASE_URL_APP`` or
            ``DATABASE_URL``, whichever contributed the sentinel.
    """
    if given is not None:
        return _reject_sentinel(given, var_name=_GIVEN)
    app_uri = os.getenv("DATABASE_URL_APP")
    if app_uri:
        # The empty-string case is intentionally treated as unset --
        # ``os.getenv`` returns ``""`` for an exported-but-empty var,
        # and the project policy (see ``test_empty_database_url_app_
        # falls_through``) is to fall through to DATABASE_URL in that
        # case.  Sentinel-rejection only runs when the value is the
        # one actually about to be returned, so an empty
        # DATABASE_URL_APP never triggers a false positive against a
        # sentinel buried in DATABASE_URL -- the next return is what
        # validates DATABASE_URL.
        return _reject_sentinel(app_uri, var_name="DATABASE_URL_APP")
    return _reject_sentinel(
        os.getenv("DATABASE_URL", default),
        var_name="DATABASE_URL",
    )


def _development(database_url: str | None) -> Settings:
    """Return the development configuration -- debug mode, local PostgreSQL.

    Cookie-flag pragma (audit finding F-112):
        It deliberately does NOT set ``SESSION_COOKIE_SECURE`` or the
        ``__Host-`` session cookie prefix that production's sets.
        ``flask run`` serves over plain HTTP on
        ``http://localhost:5000``: a ``Secure``-flagged cookie
        would never ride that connection, so an authenticated dev
        session would silently break -- ``/login`` would 200 but the
        cookie never reaches the client and every subsequent request
        would loop back to ``/login``.  Likewise the ``__Host-``
        prefix is enforced by browsers only when ``Secure=True`` and
        ``Path="/"`` are set.

        The Flask defaults it leaves alone (``SESSION_COOKIE_SECURE
        = False``, ``SESSION_COOKIE_HTTPONLY = True``,
        ``SESSION_COOKIE_SAMESITE = None``) are the right posture for
        local HTTP development -- HttpOnly remains on so a dev XSS
        does not trivially exfiltrate the session, but Secure stays
        off so the cookie actually rides ``http://``.  Production
        traffic terminates TLS at the reverse proxy and the cookie
        flags production's sets are correct for that path.

        ``FLASK_ENV=production`` in a host shell is not a dev-under-TLS
        mode: production's needs the rate-limit store's socket and
        password (:func:`_valkey_store`), which a host shell has
        neither of.  Development's is for the supported
        HTTP-localhost workflow only.

    Args:
        database_url: The address ``create_app`` was handed, or ``None``.
    """
    return _shared() | {
        "DEBUG": True,
        # The address host ``flask run`` serves, unless the environment names
        # another: a browser lets ``http://localhost`` use a passkey, the one
        # insecure origin it does.
        "PASSKEY_ORIGIN": os.getenv("PASSKEY_ORIGIN", "http://localhost:5000"),
        # Falls back to peer-auth local connection if neither
        # DATABASE_URL_APP nor DATABASE_URL is set in .env.  Matches the
        # Quick Start instructions in README.md.
        "SQLALCHEMY_DATABASE_URI": _runtime_database_uri(
            database_url, "postgresql:///shekel",
        ),
    }


def _development_container(database_url: str | None) -> Settings:
    """Return the containerized dev app's configuration (``docker-compose.dev.yml``;
    ruling#2651): development's on the store production runs, over the socket file the dev
    valkey service makes, refusing to build without the store's password as production does.

    Its own configuration rather than development's deciding by what it is given, so no fallback
    exists: host ``flask run`` stays on :func:`_development`, always in memory (ruling#2619), and
    a password in the host's environment changes nothing there.  The dev stack's migrate service
    runs the deploy, which creates the schemas and seeds the reference rows as production's
    does, so ``create_app``'s development arm, which does both for host ``flask run``, is not
    this configuration's.

    Args:
        database_url: The address ``create_app`` was handed, or ``None``.
    """
    return _development(database_url) | _valkey_store()


def _testing(database_url: str | None) -> Settings:
    """Return the test suite's configuration -- separate database, no CSRF, WTF disabled.

    Args:
        database_url: The address ``create_app`` was handed, or ``None``.
    """
    if database_url is None:
        # Falls back to peer-auth local test database if TEST_DATABASE_URL
        # is not set in .env.  A copy-pasted ``.env.example`` that still
        # embeds the sentinel password surfaces as an app-level
        # ``ValueError`` when the suite builds its app, never as a generic
        # Postgres "password authentication failed" at first connect.
        # See audit finding F-109 / Commit C-38 follow-up Issue 3.
        uri = _reject_sentinel(
            os.getenv("TEST_DATABASE_URL", "postgresql:///shekel_test"),
            var_name="TEST_DATABASE_URL",
        )
    else:
        uri = _reject_sentinel(database_url, var_name=_GIVEN)
    return _shared() | {
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": uri,
        "WTF_CSRF_ENABLED": False,
        "LOGIN_DISABLED": False,
        "RATELIMIT_ENABLED": False,

        # Production's bridge, pinned so the suite is hermetic: a test that sends
        # a request from this range with nginx's headers is what production sees.
        "FORWARDED_ALLOW_IPS": "172.32.0.0/24",

        # Pin the idle window regardless of any IDLE_TIMEOUT_MINUTES in the
        # developer's shell or .env, so the suite is hermetic.  The dev
        # environment runs a 7-day window for the persistent Playwright auth
        # state, which made test_stale_activity_rejected (13h-stale session vs
        # the 12h default) fail suite-wide whenever the suite inherited it.
        "IDLE_TIMEOUT_MINUTES": 720,

        # Pinned, whatever the environment names, so the suite is hermetic: the
        # software authenticator in ``tests/_passkeys.py`` signs for this origin.
        # ``.test`` is reserved (RFC 2606), so it names no real site.
        "PASSKEY_ORIGIN": "https://shekel.test",

        # NullPool closes connections immediately after use -- no pooling.
        # Prevents stale/leaked connections from holding locks that block
        # TRUNCATE between tests.  The driver arguments are every
        # configuration's: see ``_DRIVER_CONNECT_ARGS``.
        "SQLALCHEMY_ENGINE_OPTIONS": {
            "poolclass": NullPool,
            "connect_args": dict(_DRIVER_CONNECT_ARGS),
        },
    }


def _refuse_a_weak_secret_key(secret_key: str | None) -> None:
    """Refuse a SECRET_KEY production must not sign sessions with.

    Args:
        secret_key: The value the environment gave, or ``None``.

    Raises:
        ValueError: When it is missing, matches a known placeholder, or is shorter than
            :data:`_MIN_SECRET_KEY_LENGTH`, each with its own message.
    """
    if not secret_key:
        raise ValueError(
            "SECRET_KEY is required in production. "
            "Generate with: "
            "python -c 'import secrets; print(secrets.token_hex(32))'"
        )
    if (
        secret_key in _KNOWN_DEFAULT_SECRETS
        or secret_key.startswith("dev-only")
        or secret_key.startswith("replaced_by_docker_secret")
    ):
        raise ValueError(
            "SECRET_KEY matches a known placeholder; "
            "rotate to a secure random value before deploy."
        )
    if len(secret_key) < _MIN_SECRET_KEY_LENGTH:
        raise ValueError(
            "SECRET_KEY must be at least "
            f"{_MIN_SECRET_KEY_LENGTH} characters."
        )


def _refuse_a_bad_passkey_origin(origin: str | None) -> None:
    """Refuse a PASSKEY_ORIGIN no passkey could be used on.

    Args:
        origin: The value the environment gave, or ``None``.

    Raises:
        ValueError: When it is missing, or is not an origin as a browser writes one
            (:func:`~app.utils.passkey_origin.relying_party_id`).
    """
    if origin in (None, ""):
        # Unset, or set empty: ``docker-compose.yml`` passes a bundled
        # install's ``.env`` value through, and an install that names
        # none reaches here with the empty string.
        raise ValueError(
            "PASSKEY_ORIGIN is not set: the site's origin, as a browser "
            "writes it, such as https://shekel.example.com, which every "
            "passkey is bound to.  Production names it in "
            "deploy/docker-compose.prod.yml; a bundled install sets it "
            "in .env (README.md, Quick Start)."
        )
    # Refuses, naming the setting and the value, an origin no browser
    # writes, which every ceremony would then refuse: the service's own
    # statement of an origin, so the boot and the ceremony cannot differ.
    relying_party_id(origin)


def _production(database_url: str | None) -> Settings:
    """Return the production configuration -- no debug, a real secret key required, rate limits
    on the shared Valkey store (:func:`_valkey_store`).

    Every production boot runs its refusals, since ``create_app`` builds it, and in this order,
    so that an operator who set none of them reads the most serious first: the secret key, the
    database, the passkey origin, the store's password.

    Args:
        database_url: The address ``create_app`` was handed, or ``None``.

    Raises:
        ValueError: When ``SECRET_KEY`` is missing, a known placeholder or too short, no
            database is named, ``PASSKEY_ORIGIN`` is missing or no origin a browser writes, or
            the rate-limit store's password is missing.  Each has its own message, naming the
            setting that is wrong.
    """
    settings = _shared()
    _refuse_a_weak_secret_key(settings["SECRET_KEY"])
    # Prefers DATABASE_URL_APP (least-privilege ``shekel_app`` role) when
    # set, falling back to DATABASE_URL (the owner's, where one is set).
    # See ``_runtime_database_uri`` for the full policy.
    uri = _runtime_database_uri(database_url)
    if not uri:
        raise ValueError("DATABASE_URL must be set in production.")
    _refuse_a_bad_passkey_origin(settings["PASSKEY_ORIGIN"])
    return settings | _valkey_store() | {
        "DEBUG": False,
        "SQLALCHEMY_DATABASE_URI": uri,

        # Connection pool settings for production.  Made explicit rather than
        # relying on SQLAlchemy defaults to prevent surprises under load.
        "SQLALCHEMY_ENGINE_OPTIONS": {
            # Pool size per Gunicorn worker.  With 2 workers and pool_size=5,
            # the app uses up to 10 base connections + overflow.
            "pool_size": 5,
            # Allow 2 overflow connections per worker for burst traffic.
            # Total max per worker: pool_size + max_overflow = 7.
            # Total across 2 workers: 14 (well within PostgreSQL's default 100).
            "max_overflow": 2,
            # Seconds to wait for a connection from the pool before raising.
            # 30s is generous -- if the pool is exhausted for 30s, something
            # is very wrong and failing fast is better than queueing forever.
            "pool_timeout": 30,
            # Recycle connections after 30 minutes (1800s) to avoid using
            # connections that PostgreSQL or a firewall may have closed.
            # Prevents "connection reset by peer" errors after idle periods.
            "pool_recycle": 1800,
            # Pre-ping: test each connection before using it.  Catches stale
            # connections that pool_recycle missed (e.g. database restart
            # between recycle intervals).  Small overhead (~1ms per checkout)
            # but eliminates "server closed the connection unexpectedly" errors.
            "pool_pre_ping": True,
            # The driver arguments every configuration connects with -- the
            # 5-second connect timeout and no server-side prepared statements;
            # see ``_DRIVER_CONNECT_ARGS``.
            "connect_args": dict(_DRIVER_CONNECT_ARGS),
        },

        "SESSION_COOKIE_SECURE": True,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",

        # __Host- prefix domain-pins the session cookie to this exact origin.
        # The prefix is enforced by the browser only when Secure=True is set
        # (already True above), Path="/" (Flask default), and the cookie has
        # NO Domain attribute (Flask never emits one when SESSION_COOKIE_DOMAIN
        # is unset, which is the default and the case here).  See audit
        # finding F-096.  Modern browsers (Chrome 49+, Firefox 49+, Safari
        # 11+) honor the prefix; older browsers ignore it gracefully and
        # treat it as an opaque cookie name.
        "SESSION_COOKIE_NAME": "__Host-session",

        # No REMEMBER_COOKIE_* flags: the app issues no remember-me cookie
        # since step#2173 deleted "Remember me" (ruling#2406), so the
        # flags audit finding F-017 set would harden a cookie nothing sends.

        # Production registration posture: defaults to disabled even when
        # the env var is completely absent (defense-in-depth against an
        # operator deleting the docker-compose interpolation default).
        # Every other environment defaults to "true", for the open-registration
        # ergonomics the test suite and manual local exploration need;
        # production narrows that to "false".
        # See audit finding F-053 and remediation Commit C-34.
        "REGISTRATION_ENABLED": _is_on("REGISTRATION_ENABLED", default="false"),
    }


def _deploy(database_url: str | None) -> Settings:
    """Return the deploy's configuration: the migrations, the reference rows, the first user's
    seed, and the maintenance scripts that run as the database owner.

    The container chooses it (ruling#3451): the deploy's start sets ``FLASK_ENV=deploy``,
    so every script run there builds this, and a script that needs a web secret refuses there
    because it belongs in the web container.

    **It connects with the owner's URL and nothing else.**  ``DATABASE_URL`` is the one setting
    it reads for a database; ``DATABASE_URL_APP`` it never reads, so that variable, set in the
    environment or by a ``.env`` line, cannot move the deploy onto the web login, and no script
    it builds needs to blank it first.

    **It asks for no web secret** (ruling#3413, ruling#3450): no ``SECRET_KEY``, no TOTP key,
    and no rate-limit store, since the deploy serves no request and the limiter is off.  So the
    deploy container holds one password, the owner's.  One read of a web secret is still on the
    deploy's path, and it is a migration's, not this configuration's: ``3748145b83e3`` names
    each sign-in count's record by a digest keyed with ``SECRET_KEY``, and needs it only on a
    database older than that migration that holds a count or a lock.  Production is past it
    (its stamp, read 2026-11-10); such a deploy stops naming the key and rolls back, and is run
    once with the key supplied by hand (ruling#3450).

    Args:
        database_url: The address ``create_app`` was handed, or ``None``.

    Raises:
        ValueError: When no address was given and ``DATABASE_URL`` is unset or empty, naming
            it; or when the address still embeds the ``.env.example`` sentinel password
            (:func:`_reject_sentinel`).
    """
    if database_url is None:
        uri = _reject_sentinel(os.getenv("DATABASE_URL"), var_name="DATABASE_URL")
    else:
        uri = _reject_sentinel(database_url, var_name=_GIVEN)
    if not uri:
        raise ValueError(
            "DATABASE_URL is not set, so the deploy has no database to connect to.  It "
            "connects as the database owner, by DATABASE_URL alone, and never by "
            "DATABASE_URL_APP, the web login's URL."
        )
    return _shared() | {"RATELIMIT_ENABLED": False, "SQLALCHEMY_DATABASE_URI": uri}


#: Each configuration's builder, by the name ``FLASK_ENV`` and ``create_app`` know it by.
_BUILDERS: dict[str, Callable[[str | None], Settings]] = {
    "development": _development,
    "development-container": _development_container,
    "testing": _testing,
    "production": _production,
    DEPLOY: _deploy,
}

#: The names :func:`configuration` builds.
CONFIGURATION_NAMES = frozenset(_BUILDERS)


def configuration_name() -> str:
    """Return the configuration the environment names: ``FLASK_ENV``, else ``development``.

    The one reading of it: ``create_app`` builds the configuration this names when given none,
    and ``scripts/seed_user.py``'s password guard judges the same name before the app is built.

    Returns:
        One of :data:`CONFIGURATION_NAMES`, or whatever unknown name ``FLASK_ENV`` holds,
        which :func:`configuration` refuses.
    """
    return os.getenv("FLASK_ENV", "development")


def configuration(name: str, database_url: str | None = None) -> Settings:
    """Build the configuration *name* from the environment as it is now.

    Args:
        name: One of :data:`CONFIGURATION_NAMES`.
        database_url: The database to use, whatever the environment names; ``None`` uses the
            environment's.

    Returns:
        The settings, for ``app.config``.

    Raises:
        ValueError: When *name* names no configuration, or that configuration refuses a
            setting, naming it.
    """
    build = _BUILDERS.get(name)
    if build is None:
        raise ValueError(f"Unknown config_name: {name!r}")
    return build(database_url)
