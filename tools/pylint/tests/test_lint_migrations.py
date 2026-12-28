"""Each migration is linted by itself, and any message pylint has for one fails the run.

Every case but the last two runs the program as CI does, from the checkout's root, so pylint
reads the project's own settings and checkers.
"""
import subprocess
import sys

import pytest

import lint_migrations

from _repo_root import REPO_ROOT

#: A migration as Alembic writes one, clean, and the operation its upgrade calls.
_OPERATION = 'op.add_column("t", sa.Column("c", sa.Integer()), schema="budget")'
_CLEAN = f'''"""add a column

Revision ID: 0123456789ab
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0123456789ab"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    """Add the column."""
    {_OPERATION}


def downgrade():
    """Drop the column."""
    op.drop_column("t", "c", schema="budget")
'''


def _run(*files, folder=REPO_ROOT) -> subprocess.CompletedProcess:
    """Run the program from *folder* on *files*."""
    return subprocess.run(
        [sys.executable, "-m", "tools.pylint.lint_migrations", *map(str, files)],
        cwd=folder, capture_output=True, text=True, check=False, timeout=120,
        env={"PATH": "", "PYTHONPATH": str(REPO_ROOT)},
    )


@pytest.fixture(name="linted")
def _linted(tmp_path):
    """Return the run over one migration of the text it is called with."""
    def run_on(text: str) -> subprocess.CompletedProcess:
        path = tmp_path / "0123456789ab_add_a_column.py"
        path.write_text(text, encoding="utf-8")
        return _run(path)
    return run_on


def test_a_clean_migration_passes(linted):
    """Alembic's own names, its file's name and its operations draw no message."""
    ran = linted(_CLEAN)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "1 migration files linted, each by itself: 0 messages.\n"


@pytest.mark.parametrize(("written", "symbol"), [
    (_OPERATION.replace("add_column", "add_columns"), "c-extension-no-member"),
    (_OPERATION.replace(", schema", ', nullables=True, schema'), "unexpected-keyword-arg"),
    ('unused = op.get_bind()', "unused-variable"),
])
def test_any_message_fails_and_is_named(linted, written, symbol):
    """A misspelt operation, which is a note, fails as an error and a warning do."""
    ran = linted(_CLEAN.replace(_OPERATION, written))
    assert ran.returncode == 1, ran.stdout + ran.stderr
    assert f"0123456789ab_add_a_column.py:17: {symbol}: " in ran.stdout


def test_each_file_named_is_linted(tmp_path):
    """The messages of every file are given, not the first one's alone."""
    paths = [tmp_path / f"{digit * 12}_a_change.py" for digit in "12"]
    for path in paths:
        path.write_text(_CLEAN.replace('    """Drop the column."""\n', ""), encoding="utf-8")
    ran = _run(*paths)
    assert ran.returncode == 1
    assert [line.split(":")[0] for line in ran.stdout.splitlines()[:-1]] == [
        str(path) for path in paths
    ]


def test_a_file_that_is_not_there_fails(tmp_path):
    """A name that leads nowhere is a message, not a clean file."""
    assert _run(tmp_path / "gone.py").returncode == 1


def test_with_no_migration_to_read_it_refuses(tmp_path):
    """Run where there is no ``migrations/``, it says so and never reports a clean run."""
    ran = _run(folder=tmp_path)
    assert (ran.returncode, ran.stdout) == (2, "")
    assert "run this from the repository's root" in ran.stderr


def test_with_no_file_named_it_reads_every_migration(tmp_path, monkeypatch, capsys):
    """``env.py`` and the revisions alike, wherever they sit under the folder."""
    for name in ("env.py", "versions/a.py", "versions/b.py"):
        path = tmp_path / "migrations" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('"""A file."""\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert lint_migrations.main([]) == 0
    assert "3 migration files linted" in capsys.readouterr().out


def test_its_settings_are_these_and_no_more():
    """A name or a rule excused on the command silences pylint as a comment would, so each
    change to one is made here too, where a review sees it."""
    assert lint_migrations.OPTIONS == (
        "--prefer-stubs=y",
        "--good-names-rgxs="
        "^(revision|down_revision|branch_labels|depends_on)$,^[0-9a-f]{12}_",
    )
