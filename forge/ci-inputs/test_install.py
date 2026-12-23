"""What install.sh puts on the host: every module the units' programs are made of.

The install itself needs root and systemd, so its proof runs on the host (install-test.sh).
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("program", ["server.py", "filler.py", "debian.py"])
def test_the_installed_programs_need_no_other_module(program: str, tmp_path: Path) -> None:
    """Each program a unit runs starts from the installed files alone, asking for its arguments."""
    listed = re.search(r"^readonly PROGRAMS=\(([^)]*)\)", (HERE / "install.sh").read_text("utf-8"),
                       re.MULTILINE)
    for name in listed[1].split():
        shutil.copy(HERE / name, tmp_path)
    started = subprocess.run([sys.executable, "-EsB", tmp_path / program], check=False,
                             capture_output=True, text=True, cwd=tmp_path)
    assert started.stderr.startswith(f"usage: {tmp_path / program}")
