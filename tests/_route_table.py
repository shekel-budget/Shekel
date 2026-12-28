"""The application's route table, for a test that asks something of every route."""

from flask import Flask

import app as shekel_app_package
from app.url_converters import register_url_converters


def route_table_app():
    """A Flask app carrying the route table and NOTHING else.

    **Why not ``create_app``.**  The table this sweep needs is settled by
    blueprint registration, but ``create_app`` under the testing config also
    ensures schemas, seeds ``ref.*`` and populates ``ref_cache``
    (its dev/test arm and its `ref_loader.load`, `app/__init__.py`) -- 151 SQL
    statements over 3 connections including 5 ``CREATE SCHEMA IF NOT EXISTS``,
    measured 2026-08-29.  That work is orthogonal to ``url_map`` and it would
    run at COLLECTION here, where a database failure is a collection ERROR:
    under xdist a collection that DIFFERS BETWEEN WORKERS aborts the whole run
    rather than failing one test.  The two are not the same event and the
    difference matters: a uniform outage errors the two test modules that
    import this one and lets the rest of
    the suite finish, while an INTERMITTENT one -- the shape two concurrent
    runs produce here -- aborts everything.  Seen once, 2026-08-29, against a
    DRAFT of this design that did build through ``create_app``:
    ``Different tests were collected between gw8 and gw3``, no test run.  It
    also reconfigures logging process-wide.

    **What this design costs in exchange, stated because it is not free.**  At
    HEAD the parametrize list was a constant tuple, so collection COULD NOT
    differ between workers whatever happened.  It is now derived, once per
    worker, from an app built at import: nothing in `_register_blueprints` is
    non-deterministic today, but the failure mode is no longer structurally
    impossible, and its blast radius is the suite rather than this package.

    ``register_url_converters`` is called FIRST because `create_app` documents
    that order as required (its URL converters comment): a rule naming a converter
    this app has not registered raises ``LookupError`` at import, which is that
    same collection error arriving by another door.

    Measured 2026-08-29, this table and ``create_app("testing")``'s are
    IDENTICAL -- 218 rules, equal on endpoint, rule and methods.  `create_app`
    adds no route of its own (no ``add_url_rule``, no ``@app.route``).

    **The identity is asserted for the GET routes this sweep grades, not
    assumed**: the coverage test compares this table against the one the
    FIXTURE's app serves.  A non-GET route registered outside a blueprint would
    not be covered by that comparison.

    Registering the blueprints here also marks each one registered-once in this
    process before any test runs.  Nothing in `app/` uses ``record_once`` today,
    so this is inert; a blueprint that grew one would have it consumed here.

    Returns:
        A Flask app whose ``url_map`` is the application's.
    """
    app = Flask(shekel_app_package.__name__)
    register_url_converters(app)
    # Pylint: ``protected-access`` -- ``_register_blueprints`` is the app
    # package's own single decider of what the route table holds, and reaching
    # for it is what keeps this enumeration from becoming a second list of
    # blueprints that could drift from it.  A public seam is worth minting;
    # that is a change to ``app/`` and is raised with the developer, not
    # assumed here.
    # pylint: disable=protected-access
    shekel_app_package._register_blueprints(app)
    return app
