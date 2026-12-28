"""Puts homelab-apply's modules, ``forge/host``, on ``sys.path`` for the builder's tests: the
builder imports some of them by their flat names, as it does once production's package has
installed its copies beside it, and the tests use its throwaway repository.  ``.pylintrc``'s
``init-hook`` gives pylint the same.  The fixtures those tests share are in
``shared_fixtures.py``, which pytest imports once this file has run, so what they import is
found."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

pytest_plugins = ("shared_fixtures",)
