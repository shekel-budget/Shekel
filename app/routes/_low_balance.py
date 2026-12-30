"""
Shekel Budget App -- the amount under which the signed-in owner calls a balance low

His Low Balance Threshold, from Settings.  The Budget grid and the calendar draw a balance
under it in yellow, and "Can I afford it?" says a purchase gets low by it.  One function, so
no two screens call one balance low and not low.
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
