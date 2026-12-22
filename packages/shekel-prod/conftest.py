"""Puts the checkout's root on ``sys.path``, so the package's test imports the deploy's installed
layout (``tests/test_deploy/installed_tree.py``) by its dotted name, as the suite does and as
``.pylintrc``'s ``init-hook`` lets pylint.  pytest finds the root itself only through an
``__init__.py`` in each folder above the test, and homelab-apply refuses a file in ``packages/``
itself (step#5337's convention).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
