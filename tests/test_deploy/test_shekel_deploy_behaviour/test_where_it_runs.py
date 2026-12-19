"""Which files a run reads: the stack's own pin and never an exported one, the repository's own
copy of the script, the running-check it finds beside its checkout, and the migrate service it
names as the compose file does.
"""

from __future__ import annotations

import re
import shutil

from tests._repo_root import REPO_ROOT
from tests.test_deploy._compose import service

from ._helpers import _DEPLOY_LIB, _DEPLOY_SCRIPT, _OLD, _NEW, _said, _NO_MIGRATIONS


class TestTheHarnessInheritsNoTarget:
    """The stack's runs read no ``SHEKEL_*`` variable from the test's environment.

    The script takes every target from one (``SHEKEL_ENV_FILE``,
    ``SHEKEL_DB_CONTAINER``, ...), and ``_Stack.run`` sets only some of them,
    so one exported in the shell that runs the suite would aim a deploy at
    whatever it names: a production pin, written by a test.
    """

    def test_an_exported_env_file_is_not_the_one_deployed(
        self, stack, tmp_path, monkeypatch,
    ):
        """A deploy with ``SHEKEL_ENV_FILE`` exported pins the stack's file, not that one."""
        decoy = tmp_path / "decoy.env"
        decoy.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        monkeypatch.setenv("SHEKEL_ENV_FILE", str(decoy))
        result = stack.run(health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert decoy.read_text(encoding="utf-8") == f"SHEKEL_IMAGE={_OLD}\n", (
            _said(result, calls))


class TestTheScriptIsInTheRepository:
    """Finding F-14: the path that rolls production used to be untracked.

    It lived only on the host, so it sat outside every linter in the polyglot
    gate and nobody could review it -- which is why F-8 survived unnoticed.
    Kept from the retired source-level file; everything else that file
    asserted is now observed behaviourally by this package's other parts.
    """

    def test_the_canonical_copy_is_present_and_executable(self):
        """`deploy/shekel-deploy.sh` is tracked here and runnable."""
        assert _DEPLOY_SCRIPT.is_file(), (
            "deploy/shekel-deploy.sh is missing -- the production deploy path "
            "is untracked again, which is finding F-14."
        )
        assert _DEPLOY_SCRIPT.stat().st_mode & 0o111, (
            "deploy/shekel-deploy.sh is not executable"
        )


class TestTheRunningCheckIsReadFromTheScriptsCheckout:
    """Ruling R-BAL254: one running-check, found beside the script's checkout.

    ``scripts/_container_lib.sh`` holds it for this script and the backup
    scripts alike.  Production runs ``/usr/local/bin/shekel-deploy``, a
    chain of symlinks into the repository, so the script finds the helper
    through ``readlink -f`` of itself.  Every other test here runs the
    repository's copy in place, which is that path's end; these pin the
    chain that starts it, and what a copy without the helper does.
    """

    def test_production_s_two_symlinks_find_the_helper(self, stack, tmp_path):
        """Run through two symlinks, as production does, it deploys.

        ``/usr/local/bin/shekel-deploy`` links to
        ``/opt/docker/scripts/shekel-deploy.sh``, which links into the
        repository: a script resolving only one hop would look for the
        helper beside ``/opt/docker/scripts`` and stop.
        """
        hop = tmp_path / "opt-docker-scripts" / "shekel-deploy.sh"
        hop.parent.mkdir()
        hop.symlink_to(_DEPLOY_SCRIPT)
        link = tmp_path / "usr-local-bin" / "shekel-deploy"
        link.parent.mkdir()
        link.symlink_to(hop)
        result = stack.run(script=link, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert f"running: {_DEPLOY_SCRIPT}\n" in result.stdout, (
            f"the startup report did not name the file the chain resolves "
            f"to.  {_said(result, calls)}"
        )

    def test_a_copy_without_the_helper_stops_before_touching_anything(
        self, stack, tmp_path,
    ):
        """No helper beside it: it refuses to start, naming itself and the file.

        The ruling's words: it "refuses to start, before it touches anything".
        Nothing runs first -- not the startup report, not docker -- so the
        refusal itself names the copy that is running.
        """
        copy = tmp_path / "hand-copy" / "deploy" / "shekel-deploy.sh"
        copy.parent.mkdir(parents=True)
        shutil.copy2(_DEPLOY_SCRIPT, copy)
        result = stack.run(script=copy, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert result.stdout == "", _said(result, calls)
        assert (
            f"ERROR: {copy} cannot load "
            f"{copy.parent}/../scripts/_container_lib.sh" in result.stderr
        ), _said(result, calls)
        assert calls == [], (
            f"the script ran docker before stopping.  {_said(result, calls)}"
        )
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_copy_without_its_functions_stops_before_touching_anything(
        self, stack, tmp_path,
    ):
        """The running-check beside it but not its functions: it refuses the same way.

        Ruling plan#3544 moved the run's helpers (all but three the script
        keeps) into ``deploy/_shekel_deploy_lib.sh``, which the script loads from beside
        itself as it loads the running-check, and refuses without.
        """
        copy = tmp_path / "half-copy" / "deploy" / "shekel-deploy.sh"
        copy.parent.mkdir(parents=True)
        shutil.copy2(_DEPLOY_SCRIPT, copy)
        helper = copy.parents[1] / "scripts" / "_container_lib.sh"
        helper.parent.mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "_container_lib.sh", helper)
        result = stack.run(script=copy, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert result.stdout == "", _said(result, calls)
        assert (
            f"ERROR: {copy} cannot load "
            f"{copy.parent}/_shekel_deploy_lib.sh" in result.stderr
        ), _said(result, calls)
        assert calls == [], (
            f"the script ran docker before stopping.  {_said(result, calls)}"
        )
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_copy_that_carries_the_helper_deploys(self, stack, tmp_path):
        """The control: the same copy, with both files it loads laid out beside it."""
        copy = tmp_path / "carried" / "deploy" / "shekel-deploy.sh"
        copy.parent.mkdir(parents=True)
        shutil.copy2(_DEPLOY_SCRIPT, copy)
        shutil.copy2(_DEPLOY_LIB, copy.parent / "_shekel_deploy_lib.sh")
        helper = copy.parents[1] / "scripts" / "_container_lib.sh"
        helper.parent.mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "_container_lib.sh", helper)
        result = stack.run(script=copy, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


class TestTheMigrateServiceIsTheComposeFiles:
    """Card plan#2166: the migrate service, as the script names it, is ``docker-compose.yml``'s.

    The script stops the migrate container by name, saves its log, and asks
    each image for the entrypoint that service runs.  Each default is
    a second spelling of a fact the compose file states, so it is held to it.
    """

    def test_the_container_and_the_entrypoint_are_the_compose_file_s(self):
        """``MIGRATE_CONTAINER`` and ``MIGRATE_ENTRYPOINT`` default to the service's own."""
        defaults = dict(re.findall(
            r'^(MIGRATE_CONTAINER|MIGRATE_ENTRYPOINT)="\$\{SHEKEL_\w+:-([^}]+)\}"$',
            _DEPLOY_SCRIPT.read_text(encoding="utf-8"), re.MULTILINE,
        ))
        migrate = service("migrate")
        assert defaults == {
            "MIGRATE_CONTAINER": migrate["container_name"],
            "MIGRATE_ENTRYPOINT": migrate["entrypoint"][0],
        }, defaults
