"""The dev copy's two-factor key, written onto a copy's account.

Why this exists
---------------
The dev database is a copy of production.  The owner's two-factor secret there
(``auth.mfa_configs.totp_secret_encrypted``) is encrypted under production's
``TOTP_ENCRYPTION_KEY``, which dev does not hold, so the dev app cannot decrypt
it and ``/mfa/verify`` refuses every code.  Sessions once deleted the copy's
two-factor row and signed in with the password alone; once every account must
use two-factor (step#3452), an account without it reaches only setup.  So the
copy's account gets a key of dev's own instead: one this module writes under
the dev app's ``TOTP_ENCRYPTION_KEY``, and whose current code the dev-app tools
type at ``/mfa/verify``, each through :mod:`tools.dev_sign_in`'s one sign-in.

The key is the one :func:`tools.dev_sign_in.dev_secret` reads; that module says
where it lives and how to make one.

**Production's two-factor is never touched.**  The writer refuses any database
it does not reach on this host's loopback (:func:`refuse_unless_loopback`), and
production's database publishes no port to the host: it is reached only on its
own docker network (``/etc/shekel/docker-compose.yml``), while the dev
database binds ``127.0.0.1`` (``docker-compose.dev.yml``).  ``tools/`` is also
outside the production image (``.dockerignore``), so the writer cannot run
there.

Usage::

    DATABASE_URL=postgresql://shekel_user:...@127.0.0.1:5432/shekel_<copy> \\
        .venv/bin/python -m tools.dev_two_factor <email>

It builds the app under the development configuration, whose database is
``DATABASE_URL_APP`` when set, else ``DATABASE_URL`` (``app/config.py``).  Run
it with the same ``TOTP_ENCRYPTION_KEY`` the dev app runs with (the checkout's
``.env`` feeds both).  Run again, it writes the key again: the account's
two-factor is the dev key afterwards either way.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

from sqlalchemy.engine import make_url

from app import create_app
from app.config import configuration
from app.extensions import db
from app.models.user import MfaConfig, User
from app.services import mfa_service
from tools.dev_sign_in import dev_secret

#: The hosts a database the writer may write is reached at: this host's
#: loopback, where the dev database binds and production's does not.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: libpq's environment variables that move a connection off a URL's named
#: host: ``PGHOSTADDR`` is connected to in its place, and an entry of the
#: service ``PGSERVICE`` names can set that address.  The service file's own
#: variables (``PGSERVICEFILE``, ``PGSYSCONFDIR``) are read only once a service
#: is named, which this and the refusal of a URL's query rule out.
_REDIRECTING_VARIABLES = ("PGHOSTADDR", "PGSERVICE")


def refuse_unless_loopback(database_uri: str) -> None:
    """Refuse a database this host does not reach on its loopback.

    Production's database publishes no port to the host (the module docstring
    says where each binds), so a database at a loopback address is never it.
    A unix socket, a docker network address or a remote host is refused, as
    nothing the writer is for lives there.

    The URL's host decides where libpq connects only when nothing else names
    one, so two more things are refused.  A query on the URL: psycopg hands
    every query key to libpq as a connection setting, and ``host``,
    ``hostaddr`` or ``service`` there sends the connection elsewhere (a dev
    copy's URL carries none).  And :data:`_REDIRECTING_VARIABLES` in the
    environment, which libpq reads for a setting the URL does not give.
    ``PGHOST`` is not among them, as the URL's own host overrides it.

    Args:
        database_uri: The SQLAlchemy URI the writer would write through.

    Raises:
        SystemExit: When its host is not a loopback address, when it carries a
            query, or when a redirecting variable is set, naming which.
    """
    url = make_url(database_uri)
    if url.host not in LOOPBACK_HOSTS:
        raise SystemExit(
            f"Refused: the database is at host {url.host!r}, not this host's "
            f"loopback ({', '.join(sorted(LOOPBACK_HOSTS))}).  The dev key is "
            "written only onto a dev copy, which binds 127.0.0.1; production's "
            "database is never reached from here."
        )
    if url.query:
        raise SystemExit(
            f"Refused: the database URL carries a query ({', '.join(sorted(url.query))}), "
            "which libpq reads as connection settings that can name another host.  "
            "A dev copy's URL needs none: drop it."
        )
    redirecting = [name for name in _REDIRECTING_VARIABLES if os.environ.get(name)]
    if redirecting:
        raise SystemExit(
            f"Refused: {', '.join(redirecting)} is set, which moves libpq's "
            "connection off the URL's host.  Unset it to write the dev key."
        )


def write_dev_key(email: str, secret: str) -> None:
    """Make *secret* the two-factor of the account *email*, on, and commit.

    Every piece of the account's earlier two-factor material is cleared first
    by the one clear rule (:func:`app.services.mfa_service.clear_mfa_material`):
    production's secret and backup codes, its replay step and any pending
    setup.  So the account's one way past ``/mfa/verify`` afterwards is a code
    of the dev key, and its first code is never refused as a replay of
    production's last step.  Call inside an app context.

    Args:
        email: The account's email.
        secret: The base32 dev key.

    Raises:
        SystemExit: When no account has *email*.
        RuntimeError: When ``TOTP_ENCRYPTION_KEY`` is not set
            (:func:`app.services.mfa_service.get_encryption_key`).
    """
    user = db.session.query(User).filter_by(email=email).one_or_none()
    if user is None:
        raise SystemExit(f"No account has the email {email!r} on this database.")
    mfa_config = db.session.query(MfaConfig).filter_by(user_id=user.id).one_or_none()
    if mfa_config is None:
        mfa_config = MfaConfig(user_id=user.id)
        db.session.add(mfa_config)
    mfa_service.clear_mfa_material(mfa_config)
    mfa_config.totp_secret_encrypted = mfa_service.encrypt_secret(secret)
    mfa_config.is_enabled = True
    mfa_config.confirmed_at = datetime.now(timezone.utc)
    db.session.commit()


def main(argv: list[str] | None = None) -> int:
    """Write the dev key onto one account of a dev copy.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 once written.
    """
    parser = argparse.ArgumentParser(
        description="Make the dev key (SHEKEL_DEV_TOTP_SECRET) the two-factor of "
        "one account on a dev copy of production.",
    )
    parser.add_argument("email", help="The account's email.")
    args = parser.parse_args(argv)
    secret = dev_secret()

    # The development configuration always, whatever FLASK_ENV says: the key
    # is for a dev copy.  Its database is judged BEFORE the app is built,
    # because building it runs startup DDL against that database
    # (``app/__init__.py``, ``_ensure_schemas``), and the app is built on the
    # address judged.
    database_uri = configuration("development")["SQLALCHEMY_DATABASE_URI"]
    refuse_unless_loopback(database_uri)
    app = create_app("development", database_url=database_uri)
    with app.app_context():
        write_dev_key(args.email, secret)
    print(f"{args.email}'s two-factor is the dev key now; its tools type the code.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
