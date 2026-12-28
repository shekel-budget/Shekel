"""
Shekel Budget App -- Health Check Endpoint

Provides a lightweight health check for Docker HEALTHCHECK, load
balancers, and external monitoring.  Returns database connectivity
status as JSON.

This endpoint:
- Requires no authentication (external monitors must reach it).
- Is excluded from request logging (avoid noise from frequent checks).
- Is exempt from Flask-Limiter (Docker healthchecks fire from a single
  loopback IP every 30 seconds and would otherwise consume the per-IP
  budget that defends auth and mutating routes).  The exemption is
  enforced at the route level so it cannot be silently revoked by
  changing default_limits.
- Does not trigger audit log writes (SELECT 1 touches no audited tables).
"""

import logging

from flask import Blueprint, jsonify

from app.extensions import db
from app.rate_limits import limiter

logger = logging.getLogger(__name__)

health_bp = Blueprint("health", __name__)


@health_bp.route("/health")
@limiter.exempt
def health_check():
    """Return application and database health status.

    Returns:
        200 JSON: {"status": "healthy", "database": "connected"}.  Any failure
        is answered by :func:`unhealthy`.
    """
    # Verify database connectivity with a lightweight query.
    db.session.execute(db.text("SELECT 1"))
    return jsonify({"status": "healthy", "database": "connected"}), 200


@health_bp.errorhandler(Exception)
def unhealthy(exc: Exception):
    """Answer a health check that failed, whatever failed.

    Registered for every exception on purpose: a database that cannot be
    reached, a driver's fault and an exhausted connection pool are all
    "unhealthy", and so is a fault raised before the check runs.  Flask gives
    an HTTP exception of a status the app answers itself (a 429) to the app's
    own handler first; the check raises none.

    Args:
        exc: What failed.  Logged for the operator and kept out of the answer,
            since it may name database hosts, ports or credentials (audit M5).

    Returns:
        500 JSON: {"status": "unhealthy", "database": "error"}.
    """
    logger.error("Health check failed: %s", exc)
    return jsonify({"status": "unhealthy", "database": "error"}), 500
