"""How a side runs (step X-cx's K1b): its environment built whole from its own tree, its
clock pinned, and its deploy step, its boot and a script of its own each run by a side probe
from its worktree.  Every case plants a side's tree and interpreter; none starts a cluster.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tools.rehearsal import bench, sides


_DOCKERFILE = ('FROM python\nENV PATH="/opt/venv/bin:$PATH"\nRUN true\nENV PSYCOPG_IMPL=c\n'
               "ENV PYTHONPATH=/home/shekel/app\nENV LC_ALL=C.UTF-8\nENV TZ=America/New_York\n")
_PROD_COMPOSE = ("services:\n  app:\n    environment:\n"
                 "      PASSKEY_ORIGIN: https://shekel.example.com\n")


def _side(root: Path, dockerfile: str, compose: str = _PROD_COMPOSE) -> Path:
    """A planted side's tree: its Dockerfile and production compose file."""
    (root / "deploy").mkdir(parents=True)
    (root / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    (root / "deploy" / "docker-compose.prod.yml").write_text(compose, encoding="utf-8")
    return root


def _state(worktree: Path, python: Path) -> bench.State:
    """A state over a planted tree and interpreter."""
    return bench.State("cut", "0" * 40, worktree, "rehearsal_cut", "postgresql:///x", python)


#: The instant a planted deploy is pinned at: noon in New York, the planted Dockerfile's zone.
_MOMENT = datetime(2026, 10, 20, 12, tzinfo=ZoneInfo("America/New_York"))
#: The side probe a deploy runs, by path.
_PROBE = Path(sides.__file__).resolve().parent / "side" / "deploy.py"


def test_the_side_environment_is_built_whole_from_the_side_s_tree(tmp_path, monkeypatch):
    """Production's variables from the side's own Dockerfile (TZ among them; not PATH, nor
    PYTHONPATH, which name folders of the image that this machine lacks), the
    configuration, URL, key, a store password no store holds, and the seed, and the side's
    venv first: nothing else, so a variable of the shell that runs the kit never reaches the
    side, the store's password among them, and no store address, which the app names in its
    own code (task#2634; ruling#2473).  The passkey origin is the side's compose file's,
    never the shell's (task#3488)."""
    monkeypatch.setenv("DATABASE_URL_APP", "postgresql:///operator")
    monkeypatch.setenv("PASSKEY_ORIGIN", "https://operator.example.com")
    monkeypatch.setenv("SHEKEL_FAKE_TODAY", "2026-01-01")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://operator:6379/0")
    monkeypatch.setenv("VALKEY_PASSWORD", "the-operator-s")
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    built = sides.side_environment(_state(tree, tmp_path / "venv" / "bin" / "python"),
                                   "postgresql:///copy", "k" * 64)
    assert built == {
        "PSYCOPG_IMPL": "c", "LC_ALL": "C.UTF-8", "TZ": "America/New_York",
        "PASSKEY_ORIGIN": "https://shekel.example.com",
        "FLASK_ENV": "production", "SECRET_KEY": "k" * 64,
        "DATABASE_URL": "postgresql:///copy",
        "VALKEY_PASSWORD": "rehearsal.invalid",
        "PYTHONHASHSEED": "0",
        "PYTHON_DOTENV_DISABLED": "1",
        "PATH": f"{tmp_path / 'venv' / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin"}


@pytest.mark.parametrize("dockerfile", [
    _DOCKERFILE.replace("ENV TZ=America/New_York\n", ""),
    "FROM python AS builder\nENV TZ=America/New_York\n"
    + _DOCKERFILE.replace("ENV TZ=America/New_York\n", ""),
], ids=["no TZ", "TZ in an earlier stage alone"])
def test_a_side_whose_dockerfile_sets_no_tz_is_refused(tmp_path, dockerfile):
    """No zone is guessed: a side whose image sets no ``TZ``, in its last stage, the one the
    image runs, is refused by name (ruling#3807, ruling#3811)."""
    with pytest.raises(bench.BenchError, match=r"Dockerfile sets no TZ, so the zone production "
                                               "runs the app in is not known"):
        sides.image_environment(_side(tmp_path, dockerfile))


@pytest.mark.parametrize("compose", [
    "services:\n  app:\n    environment:\n      TZ: &civil-timezone America/New_York\n"
    "  migrate:\n    environment:\n      TZ: *civil-timezone\n",
    "services:\n  app:\n    environment:\n      TZ: UTC\n",
], ids=["an anchor and its alias", "another zone"])
def test_a_side_s_zone_is_its_image_s_whatever_its_compose_file_sets(tmp_path, compose):
    """finding#3772: the zone is read from the image alone (ruling#3807), so a
    production compose file beside it, its ``TZ`` an anchor and its alias, as task#3422 wrote
    it, or another zone, changes nothing: the kit reads New York, the Dockerfile's."""
    tree = _side(tmp_path, _DOCKERFILE, compose)
    assert sides.image_environment(tree)["TZ"] == "America/New_York"


def test_a_side_whose_compose_file_names_no_origin_is_given_none(tmp_path, monkeypatch):
    """A tree from before task#3488 names no ``PASSKEY_ORIGIN``, and its app reads none: its
    side is given none, the shell's included, rather than one its own files never named."""
    monkeypatch.setenv("PASSKEY_ORIGIN", "https://operator.example.com")
    tree = _side(tmp_path, _DOCKERFILE, "services:\n  app:\n    environment:\n")
    assert sides.image_environment(tree) == {
        "PSYCOPG_IMPL": "c", "LC_ALL": "C.UTF-8", "TZ": "America/New_York"}


def test_a_side_whose_compose_file_names_two_origins_is_refused(tmp_path):
    """Two ``PASSKEY_ORIGIN`` lines are refused by name rather than one chosen."""
    tree = _side(tmp_path, _DOCKERFILE,
                 _PROD_COMPOSE + "      PASSKEY_ORIGIN: https://other.example.com\n")
    with pytest.raises(bench.BenchError,
                       match=r"docker-compose\.prod\.yml names 2 PASSKEY_ORIGIN lines"):
        sides.image_environment(tree)


def test_a_side_with_no_production_compose_file_is_refused(tmp_path):
    """The origin is read, never assumed absent: a tree whose compose file cannot be read is
    refused by name rather than given no origin."""
    tree = _side(tmp_path, _DOCKERFILE)
    (tree / "deploy" / "docker-compose.prod.yml").unlink()
    with pytest.raises(bench.BenchError,
                       match=r"cannot give production's environment: .*docker-compose\.prod\.yml"):
        sides.image_environment(tree)


_RECORDER = """#!{python}
import json, os, sys
with open("seen.json", "w", encoding="utf-8") as seen:
    json.dump({{"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}}, seen)
print("Database initialised.")
print("the planted refusal", file=sys.stderr)
sys.exit({status})
"""


@pytest.mark.parametrize("status", [0, 3])
def test_a_deploy_runs_the_side_s_step_from_its_tree_in_that_environment_alone(tmp_path,
                                                                            status):
    """The side's interpreter runs the side probe ``side/deploy.py`` with the pinned instant,
    from the side's worktree in exactly :func:`sides.side_environment`; exit 0 is None, else
    its status and stderr."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    python = tmp_path / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(_RECORDER.format(python=sys.executable, status=status), encoding="utf-8")
    python.chmod(0o755)
    state = _state(tree, python)
    said = sides.deploy(state, "postgresql:///copy", "k" * 64, _MOMENT)
    assert said == (None if status == 0 else "exit 3:\nthe planted refusal")
    seen = json.loads((tree / "seen.json").read_text(encoding="utf-8"))
    assert seen["argv"] == [str(_PROBE), "2026-10-20T12:00:00-04:00"]
    assert seen["cwd"] == str(tree)
    assert seen["env"] == sides.side_environment(state, "postgresql:///copy", "k" * 64)


_PLANTED_STEP = """import datetime, json, sys, time
with open("seen.json", "w", encoding="utf-8") as seen:
    json.dump({"now": datetime.datetime.now().isoformat(),
               "today": datetime.date.today().isoformat(), "time": time.time(),
               "argv": sys.argv, "path": sys.path[0], "name": __name__, "file": __file__}, seen)
"""


def test_the_side_s_step_runs_as_the_image_runs_it_with_its_clock_pinned(tmp_path):
    """``side/deploy.py`` runs the tree's ``scripts/init_database.py`` as ``__main__``, its
    ``__file__`` and only argument its absolute path, ``sys.path[0]`` the tree (never the kit's
    ``side/``), and every wall clock frozen at the instant: local time noon
    in the zone the side's image pins."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    (tree / "scripts").mkdir()
    step = tree / "scripts" / "init_database.py"
    step.write_text(_PLANTED_STEP, encoding="utf-8")
    assert sides.deploy(_state(tree, Path(sys.executable)), "postgresql:///copy", "k" * 64,
                        _MOMENT) is None
    assert json.loads((tree / "seen.json").read_text(encoding="utf-8")) == {
        "now": "2026-10-20T12:00:00", "today": "2026-10-20", "time": _MOMENT.timestamp(),
        "argv": [str(step)], "path": str(tree), "name": "__main__",
        "file": str(step)}


@pytest.mark.parametrize("step", [
    "import app\nprint(app.WHOSE)\n",
    "import os, sys\nsys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath("
    "__file__))))\nimport app\nprint(app.WHOSE)\n",
], ids=["one started as a module", "one from before step#7298, started by its path"])
def test_a_side_s_step_imports_its_own_app_from_either_side_of_the_change(tmp_path, step):
    """A release is rehearsed from the version production runs to the one it would: the older
    step puts its tree on Python's path itself, the newer one relies on how it is started, and
    each reads the ``app`` of its own tree."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    for name, text in {"scripts/init_database.py": f"{step}raise SystemExit(app.WHOSE)\n",
                       "app/__init__.py": "WHOSE = 'the side itself'\n"}.items():
        (tree / name).parent.mkdir()
        (tree / name).write_text(text, encoding="utf-8")
    assert sides.deploy(_state(tree, Path(sys.executable)), "postgresql:///copy", "k" * 64,
                        _MOMENT) == "exit 1:\nthe side itself"


_DOTENV_STEP = """import json, os
from dotenv import load_dotenv
loaded = load_dotenv()
with open("seen.json", "w", encoding="utf-8") as seen:
    json.dump({"loaded": loaded, "url": os.environ.get("DATABASE_URL_APP")}, seen)
"""


def test_no_dotenv_file_reaches_a_side(tmp_path):
    """A ``.env`` in the side's tree, where ``load_dotenv()`` finds it from the step's own
    directory, sets nothing: the side reads only the environment built whole, as production,
    whose image holds no ``.env``."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    (tree / ".env").write_text("DATABASE_URL_APP=postgresql:///elsewhere\n", encoding="utf-8")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "init_database.py").write_text(_DOTENV_STEP, encoding="utf-8")
    assert sides.deploy(_state(tree, Path(sys.executable)), "postgresql:///copy", "k" * 64,
                        _MOMENT) is None
    assert json.loads((tree / "seen.json").read_text(encoding="utf-8")) == {
        "loaded": False, "url": None}


def test_the_pinned_instant_is_noon_of_the_dump_s_day_in_base_s_zone(tmp_path):
    """A dump made at 03:30 UTC on the 20th was made on the 19th in New York, the zone base's
    image pins: every side's clock is pinned at noon there on the 19th."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    made = SimpleNamespace(
        made={"base": _state(tree, tmp_path / "python")},
        listing=bench.Listing(18, datetime(2026, 10, 20, 3, 30, tzinfo=ZoneInfo("UTC"))))
    assert sides.pinned_instant(made).isoformat() == "2026-10-19T12:00:00-04:00"


#: A planted tree's ``run.py`` and the ``app`` it starts, which ``side/boot.py`` boots: it records
#: what it was given and read, and when, into ``seen.json`` once the query is answered.
_PLANTED_APP = {
    "run.py": "from app import create_app\n\napp = create_app()\n",
    "app/__init__.py": """import contextlib, datetime, json, sys
seen = {"imported": datetime.datetime.now().isoformat()}


class _Answer:
    def scalar_one(self):
        with open("seen.json", "w", encoding="utf-8") as out:
            json.dump(seen, out)
        return 0


class _Session:
    def execute(self, statement):
        seen.update(query=str(statement), in_context=seen.get("context", False))
        return _Answer()


class _Db:
    session = _Session()


class _App:
    extensions = {"sqlalchemy": _Db()}

    @contextlib.contextmanager
    def app_context(self):
        seen["context"] = True
        yield
        seen["context"] = False


def create_app(**given):
    seen.update(given=given, now=datetime.datetime.now().isoformat(), path=sys.path[0])
    return _App()
""",
}


def test_the_boot_imports_the_side_s_app_and_boots_it_as_gunicorn_does_under_the_pin(tmp_path):
    """``side/boot.py`` runs the tree's own ``run.py`` (``sys.path[0]`` the tree, never the
    kit's ``side/``) with the clock already pinned, so ``create_app()`` is given what that file
    gives it (nothing, the reference cache loaded eagerly), and answers its one query on that
    app's session inside its context."""
    tree = _side(tmp_path / "tree", _DOCKERFILE)
    (tree / "app").mkdir()
    for name, source in _PLANTED_APP.items():
        (tree / name).write_text(source, encoding="utf-8")
    assert sides.boot(_state(tree, Path(sys.executable)), "postgresql:///copy", "k" * 64,
                      _MOMENT) is None
    assert json.loads((tree / "seen.json").read_text(encoding="utf-8")) == {
        "imported": "2026-10-20T12:00:00", "given": {}, "now": "2026-10-20T12:00:00",
        "path": str(tree), "context": True,
        "query": "SELECT count(*) FROM salary.pay_stubs", "in_context": True}


_PLANTED_SCRIPT = """import datetime, json, os, sys
import app
from tests import helper
print("said")
print("complained", file=sys.stderr)
with open(sys.argv[1], "w", encoding="utf-8") as seen:
    json.dump({"now": datetime.datetime.now().isoformat(), "argv": sys.argv, "path": sys.path[0],
               "name": __name__, "url": os.environ["DATABASE_URL"]}, seen)
"""


def _scripted(tree: Path, script: str) -> sides.Copy:
    """A planted side whose tree holds an ``app``, a ``tests`` package and ``script`` in it."""
    _side(tree, _DOCKERFILE)
    for name, source in {"app/__init__.py": "", "tests/__init__.py": "", "tests/helper.py": "",
                         "tests/script.py": script}.items():
        (tree / name).parent.mkdir(exist_ok=True)
        (tree / name).write_text(source, encoding="utf-8")
    return sides.Copy(_state(tree, Path(sys.executable)), "postgresql:///copy", "k" * 64, _MOMENT)


#: How a script of a version from before step#7324 begins: made to be started by its path.
_BY_PATH = """import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
"""


@pytest.mark.parametrize("begins", ["", _BY_PATH], ids=["today's", "an older version's"])
def test_a_side_s_own_script_runs_from_its_tree_and_names_every_file_of_it_that_ran(
        tmp_path, begins):
    """As ``python -m tests.script seen.json`` has it, its clock pinned: ``__main__``, its
    path and arguments, ``sys.path[0]`` the tree and never the kit's ``side/``, the copy's
    URL.  The files are the tree's own that ran, the script's among them; what it printed is
    in the log, and nothing else is left beside it."""
    tree, seen, log = tmp_path / "tree", tmp_path / "seen.json", tmp_path / "script.log"
    ran = sides.script(_scripted(tree, begins + _PLANTED_SCRIPT), ["tests/script.py", str(seen)],
                       log)
    assert ran == {Path("tests/script.py"), Path("tests/__init__.py"), Path("tests/helper.py"),
                   Path("app/__init__.py")}
    assert json.loads(seen.read_text(encoding="utf-8")) == {
        "now": "2026-10-20T12:00:00", "argv": [str(tree / "tests" / "script.py"), str(seen)],
        "path": str(tree), "name": "__main__", "url": "postgresql:///copy"}
    assert log.read_text(encoding="utf-8") == "said\ncomplained\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["script.log", "seen.json", "tree"]


def test_a_script_that_read_another_tree_s_app_is_refused_naming_it(tmp_path):
    """Its own ``tests``, and an ``app`` found elsewhere: what it read is not this side's."""
    other = tmp_path / "other"
    (other / "app").mkdir(parents=True)
    (other / "app" / "__init__.py").write_text("", encoding="utf-8")
    copy = _scripted(tmp_path / "tree", f"import sys\nsys.path.insert(0, {str(other)!r})\n"
                                        "import app\n")
    with pytest.raises(bench.BenchError) as refused:
        sides.script(copy, ["tests/script.py"], tmp_path / "script.log")
    assert str(refused.value) == (
        f"cut's tests/script.py ran {other / 'app' / '__init__.py'}, outside its own tree "
        f"{tmp_path / 'tree'}")


def test_a_script_that_fails_is_refused_naming_its_log_and_quoting_none_of_it(tmp_path):
    """Its exit status is the script's, and all it said is in the log: what a script of a
    production copy says can hold production's figures."""
    copy = _scripted(tmp_path / "tree", "import sys\nprint('first', file=sys.stderr)\n"
                                        "sys.exit('planted')\n")
    log = tmp_path / "script.log"
    with pytest.raises(bench.BenchError) as refused:
        sides.script(copy, ["tests/script.py"], log)
    assert str(refused.value) == f"cut's tests/script.py exited 1: {log} says why"
    assert log.read_text(encoding="utf-8") == "first\nplanted\n"
