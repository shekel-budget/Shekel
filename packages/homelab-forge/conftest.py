"""Puts homelab-apply's modules, ``forge/host``, and the checkout's root on ``sys.path``, the root
first, as ``packages/homelab-shekel/conftest.py`` does and says why: the package's test imports
homelab-apply's build by its flat names, and the installed layout the forge's behaviour tests run
(``tests/test_forge/installed_tree.py``) by its dotted name.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]

sys.path[0:0] = [str(_ROOT), str(_ROOT / "forge" / "host")]
