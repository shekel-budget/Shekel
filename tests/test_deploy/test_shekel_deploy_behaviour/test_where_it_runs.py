"""Where a run comes from: the tree the script sits in, its files laid out as production
installs them, and nothing of the environment it is started in (step#5223); and the migrate
service it names as the compose file does.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from tests._empty import EMPTY_LIST
from tests.test_deploy._compose import service
from tests.test_deploy._repository import DEPLOY_SCRIPT

from ._helpers import (
    Command, Machine, _HEALTHY, _NEW, _NO_MIGRATIONS, _OLD, _marker_program, _said,
    _write_settings, _write_tree,
)


#: What a program the script runs may be handed beyond its PATH and HOME: the variables bash
#: puts in every program's environment itself.
_BASH_S_OWN = {"HOME", "PATH", "PWD", "OLDPWD", "SHLVL", "_"}


#: A pin no run of the stack may write, which the caller's environment names.
_DECOY = f"registry.example/decoy@sha256:{'d' * 64}"


class TestNothingOfTheCallersReachesARun:
    """The script keeps nothing of the environment it is started in (step#5223, task#5297).

    Its first line's ``-p`` stops bash reading ``BASH_ENV`` and importing exported functions,
    and its first lines start it again with PATH and HOME alone, fixed, so a caller's variable
    cannot move what a deploy pins, where it looks, or which program answers it.
    """

    def test_the_caller_s_environment_changes_nothing(self, stack, tmp_path):
        """A deploy started with the caller's ``SHEKEL_IMAGE``, ``SHEKEL_DIR``,
        ``SHEKEL_ENV_FILE``, ``BASH_ENV``, PATH, ``DOCKER_CONFIG``, ``DOCKER_HOST`` and an
        exported ``docker`` function deploys exactly as one started without them.

        Compose takes a ``SHEKEL_IMAGE`` from its environment above ``.env``'s (measured
        2026-12-21), so a caller's would start another image than the one the run checked: the
        stub ``docker`` records what each call was handed, and none of it reaches one.
        """
        marker = tmp_path / "caller-ran.log"
        decoy_dir = tmp_path / "decoy-stack"
        decoy_dir.mkdir()
        decoy_env = decoy_dir / ".env"
        decoy_env.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        bash_env = tmp_path / "bash_env.sh"
        bash_env.write_text(f"printf 'BASH_ENV\\n' >>'{marker}'\n", encoding="utf-8")
        callers_bin = tmp_path / "callers-bin"
        for program in ("docker", "awk", "sed", "grep", "stat", "find", "readlink"):
            _marker_program(callers_bin, program, marker)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY, command=Command(environment={
            "SHEKEL_IMAGE": _DECOY, "SHEKEL_DIR": str(decoy_dir),
            "SHEKEL_ENV_FILE": str(decoy_env), "BASH_ENV": str(bash_env),
            "PATH": f"{callers_bin}:/usr/bin", "DOCKER_CONFIG": str(tmp_path / "docker-config"),
            "DOCKER_HOST": "tcp://decoy.example:2375",
            "BASH_FUNC_docker%%": f"() {{ printf 'function\\n' >>'{marker}'; }}",
        }))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert decoy_env.read_text(encoding="utf-8") == f"SHEKEL_IMAGE={_OLD}\n", (
            _said(result, calls))
        assert not marker.exists(), (
            f"the caller's {marker.read_text(encoding='utf-8').split()} ran.  "
            f"{_said(result, calls)}")
        handed = stack.docker_environments
        assert handed, _said(result, calls)
        for names, values in handed:
            assert values == "PATH=/usr/bin HOME=/root", f"{values}\n{_said(result, calls)}"
            assert set(names.split()) <= _BASH_S_OWN, f"{names}\n{_said(result, calls)}"


class TestTheTreeIsWhatRuns:
    """The script runs from its tree: the six files it loads and its settings file, found
    through ``readlink -f`` of itself, as production's link reaches it.

    Ruling R-BAL254's words for a missing library hold for each of the seven: the script
    "refuses to start, before it touches anything", and names itself, since nothing has said
    which copy it is.
    """

    def test_a_link_to_the_tree_runs_the_tree(self, stack, tmp_path):
        """Started through a link in another folder, as ``/usr/local/bin/shekel-deploy``
        starts it, it loads its tree's files and settings and deploys."""
        link = tmp_path / "usr-local-bin" / "shekel-deploy"
        link.parent.mkdir()
        link.symlink_to(stack.script)
        result = stack.run(_NO_MIGRATIONS, command=Command(script=link), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    @pytest.mark.parametrize("missing, what", [
        (pathlib.Path("scripts") / "_container_lib.sh",
         "scripts/_container_lib.sh at ../scripts/"),
        (pathlib.Path("deploy") / "_shekel_deploy_lib.sh",
         "_shekel_deploy_lib.sh beside it, in deploy/"),
        (pathlib.Path("deploy") / "_shekel_deploy_refusals.sh",
         "_shekel_deploy_refusals.sh beside it, in deploy/"),
        (pathlib.Path("deploy") / "_shekel_deploy_run.sh",
         "_shekel_deploy_run.sh beside it, in deploy/"),
        (pathlib.Path("deploy") / "_shekel_deploy_major.sh",
         "_shekel_deploy_major.sh beside it, in deploy/"),
        (pathlib.Path("deploy") / "_shekel_deploy_restore.sh",
         "_shekel_deploy_restore.sh beside it, in deploy/"),
        (pathlib.Path("deploy") / "shekel-deploy.conf",
         "shekel-deploy.conf beside it, in deploy/"),
    ], ids=["running-check", "functions", "refusals", "run", "major", "restore", "settings"])
    def test_a_tree_without_one_of_its_files_stops_before_touching_anything(
        self, stack, tmp_path, missing, what,
    ):
        """No docker call, no pin written, nothing on stdout; the refusal names the copy that
        is running and the file it lacks."""
        script = _write_tree(tmp_path / "short-tree", leave_out=(missing,))
        if missing != pathlib.Path("deploy") / "shekel-deploy.conf":
            _write_settings(script, stack.settings())
        result = stack.run(_NO_MIGRATIONS, command=Command(script=script),
                           machine=Machine(settings_file=False), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert result.stdout == "", _said(result, calls)
        assert f"ERROR: {script} cannot load {script.parents[1] / missing}," in result.stderr, (
            _said(result, calls))
        assert f"a tree holds {what}." in result.stderr, _said(result, calls)
        assert calls == EMPTY_LIST, (
            f"the script ran docker before stopping.  {_said(result, calls)}"
        )
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_tree_carrying_its_seven_files_deploys(self, stack, tmp_path):
        """The control: a tree of its own, laid out as production's is, with its settings."""
        script = _write_tree(tmp_path / "whole-tree")
        result = stack.run(_NO_MIGRATIONS, command=Command(script=script), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


class TestTheScriptIsInTheRepository:
    """Finding F-14: the path that rolls production used to be untracked.

    It lived only on the host, so it sat outside every linter in the polyglot
    gate and nobody could review it -- which is why F-8 survived unnoticed.
    Kept from the retired source-level file; everything else that file
    asserted is now observed behaviourally by this package's other parts.
    """

    def test_the_canonical_copy_is_present_and_executable(self):
        """`deploy/shekel-deploy.sh` is tracked here and runnable."""
        assert DEPLOY_SCRIPT.is_file(), (
            "deploy/shekel-deploy.sh is missing -- the production deploy path "
            "is untracked again, which is finding F-14."
        )
        assert DEPLOY_SCRIPT.stat().st_mode & 0o111, (
            "deploy/shekel-deploy.sh is not executable"
        )


class TestTheMigrateServiceIsTheComposeFiles:
    """Card step#2166: the migrate service, as the script names it, is ``docker-compose.yml``'s.

    The script stops the migrate container by name, saves its log, and asks
    each image for the entrypoint that service runs.  Each default is
    a second spelling of a fact the compose file states, so it is held to it.
    """

    def test_the_container_and_the_entrypoint_are_the_compose_file_s(self):
        """``MIGRATE_CONTAINER`` and ``MIGRATE_ENTRYPOINT`` default to the service's own."""
        defaults = dict(re.findall(
            r'^(MIGRATE_CONTAINER|MIGRATE_ENTRYPOINT)="\$\{SHEKEL_\w+:-([^}]+)\}"$',
            DEPLOY_SCRIPT.read_text(encoding="utf-8"), re.MULTILINE,
        ))
        migrate = service("migrate")
        assert defaults == {
            "MIGRATE_CONTAINER": migrate["container_name"],
            "MIGRATE_ENTRYPOINT": migrate["entrypoint"][0],
        }, defaults
