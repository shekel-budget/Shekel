"""The world every pay stub suite here prices (``_pay_stub_example.py``)."""

import pytest

from tests._test_helpers import build_pay_stub_world


@pytest.fixture(name="world")
def world_fixture(request, seed_user):
    """The worked example's profile and lines, committed.

    ``seed_periods`` is requested for the pay schedule it writes, which the
    Dental line's rule and every payday need.
    """
    request.getfixturevalue("seed_periods")
    profile, lines = build_pay_stub_world(seed_user)
    return {"profile": profile, "lines": lines, "user_id": seed_user["user"].id}
