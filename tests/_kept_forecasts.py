"""What Shekel shows for the paychecks ahead, written down as a test holds it (step#7101)."""

from app.extensions import db
from app.models.user import UserSettings
from app.services.balance_at import BalanceContext
from app.services.forecast_keeping import keep_forecasts_due


def settings_of(seed_user):
    """*seed_user*'s settings, read now: a helper that commits leaves the fixture's own stale."""
    return db.session.query(UserSettings).filter_by(user_id=seed_user["user"].id).one()


def write_down(seed_user, day):
    """Each forecast due on *day*, written down and committed, checking's first."""
    db.session.commit()
    kept = keep_forecasts_due(
        BalanceContext.build(seed_user["user"].id, as_of=day), settings_of(seed_user),
    )
    db.session.commit()
    return kept
