"""Whether a form was drawn before a later save of what it edits (step#7301).

:func:`app.models.mixins.is_out_of_date` is the one comparison, and a row asks it of its own
version.  What each page does with the answer is that page's own test.
"""

from __future__ import annotations

import pytest

from app.models.account import Account
from app.models.mixins import is_out_of_date


@pytest.mark.parametrize(
    ("drawn_at", "out_of_date"),
    [
        pytest.param(3, False, id="nothing-was-saved-since"),
        pytest.param(2, True, id="it-was-saved-since"),
        pytest.param(4, True, id="an-older-database-was-restored-since"),
        pytest.param(None, False, id="the-form-sent-no-version"),
    ],
)
class TestAFormAgainstTheThirdVersion:
    """A form drawn at each version, saved over something at version 3."""

    def test_the_comparison(self, drawn_at: int | None, out_of_date: bool):
        """A difference either way is out of date, and no version is not."""
        assert is_out_of_date(drawn_at, 3) is out_of_date

    def test_a_row_answers_for_its_own_version(self, drawn_at: int | None, out_of_date: bool):
        """The row's answer is the comparison's, on the version the row holds."""
        assert Account(version_id=3).changed_since(drawn_at) is out_of_date
