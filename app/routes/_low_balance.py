"""
Shekel Budget App -- the amount under which the signed-in owner calls a balance low

His Low Balance Threshold, from Settings.  The Budget grid and the calendar draw a balance
under it in yellow, and "Can I afford it?" says a purchase gets low by it: one function for
all three, so none calls a balance low that another does not.  The dashboard's chart draws a
line at the setting itself, and no line for an owner with no settings
(:mod:`app.services.dashboard_service`).
"""

from flask_login import current_user

#: What an owner with no ``UserSettings`` row at all is read as having set, the column's own
#: NOT NULL server default: registration makes the row, so this is one gone missing.
_WITH_NO_SETTINGS_ROW = 500


def low_balance_threshold() -> int:
    """Return the signed-in owner's Low Balance Threshold, in whole dollars."""
    settings = current_user.settings
    if settings is None:
        return _WITH_NO_SETTINGS_ROW
    return settings.low_balance_threshold


__all__ = ["low_balance_threshold"]
