"""The fixtures every part of this package shares: the module-level fixtures of
``tests/test_services/test_loan_bound_at_generation.py``, moved verbatim by ``tools/split``.  A
fixture here reaches exactly the tests that module held, at the scope it declared.
"""

from __future__ import annotations

import pytest

from tests._test_helpers import freeze_today

from ._helpers import TODAY


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Freeze today so the loan fold and the derived payoff are deterministic."""
    freeze_today(monkeypatch, TODAY)
