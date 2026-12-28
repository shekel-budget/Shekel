"""How a test asks one step's module what a reading becomes: ``tests/figures/expect.py`` run as
the runner runs it, as a child of ``tools/rehearsal/side/script.py``, on a real copy.

That program sets the child's clock, to the test's own now here: a module may read what day it
is, and the day the calendar sweep pretends (``SHEKEL_FAKE_TODAY``) reaches no other process.
"""

import json
import subprocess
import sys
from datetime import datetime, timezone

from app.extensions import db
from tests._production_child import production_env
from tests._repo_root import REPO_ROOT

#: Where each step that moves a figure says what it moves.
MODULES = REPO_ROOT / "tests" / "figures" / "moves"


def expect(tmp_path, module, figures):
    """Ask *module* what the reading *figures* becomes; the finished process, and its file."""
    (tmp_path / "moves.py").write_text(module, encoding="utf-8")
    (tmp_path / "reading.json").write_text(json.dumps(figures), encoding="utf-8")
    written = tmp_path / "expected.json"
    done = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / "tools" / "rehearsal" / "side" / "script.py"),
            datetime.now(timezone.utc).isoformat(), str(tmp_path / "imported.json"),
            "tests/figures/expect.py",
            *(str(tmp_path / name) for name in ("moves.py", "reading.json")), str(written),
        ],
        env=production_env(db.engine.url.render_as_string(hide_password=False)),
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=25, check=False,
    )
    return done, written


def amounts(*parts):
    """Several runs of amounts as one figure."""
    return ", ".join(part for part in parts if part)
