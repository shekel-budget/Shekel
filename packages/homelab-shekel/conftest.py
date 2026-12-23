"""Puts homelab-apply's modules, ``forge/host``, and the checkout's root on ``sys.path``, the root
first, so the package's test imports homelab-apply's build by the flat names its own modules and
tests use (``import build``), and the deploy's installed layout
(``tests/test_deploy/installed_tree.py``) by its dotted name, as the suite does.  ``.pylintrc``'s
``init-hook`` gives pylint the same two.  pytest finds neither itself: it puts only the test's own
folder on the path, and homelab-apply refuses a file in ``packages/`` itself (step#5337's
convention), so no ``__init__.py`` above the test can lead it to the root.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]

sys.path[0:0] = [str(_ROOT), str(_ROOT / "forge" / "host")]
