"""Controls for ``.github/actions/build-image``: the one recipe for building the app image.

The release (``docker-publish.yml``'s ``build-and-push``) builds the image it pushes and signs
by this action, and ci.yml's ``image`` job builds by it the image it loads and checks, and main's
release for its upgrade (:mod:`tools.ci.test_ci_image`), so the settings the builds share have
one home (ruling#2752) and the job checks the build the release makes.  Its first step lists a
CI job machine's settings for the build's downloads, and its second runs the pinned
``docker/build-push-action``, which runs only on a runner: why each setting is there, and what
of each was measured or read, is the action's header.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import yaml

from tools.ci import arcs
from tools.ci.test_ci_workflow import _every_step, _workflows

#: The action's directory, and the ``$/`` form GitHub loads it by from the running commit
#: (ruling#2375).
DIRECTORY = ".github/actions/build-image"
USES = f"$/{DIRECTORY}"
#: The file that defines the action.
ACTION_FILE = arcs.REPO / DIRECTORY / "action.yml"
#: The third-party build action it runs, by name.
BUILD_PUSH = "docker/build-push-action"
#: The variable naming a CI job machine's folder of settings for the build, which the machine's
#: boot sets (:data:`BOOT`) and the action's first step reads.
FOLDER_VARIABLE = "SHEKEL_CI_BUILD_SECRETS"
#: The boot of CI's own job machines, which fills that folder.
BOOT = arcs.REPO / "forge" / "ci-runner" / "init.sh"
#: The Dockerfile the action builds from the checkout, whose steps that download mount the
#: folder's files as secrets.
DOCKERFILE = arcs.REPO / "Dockerfile"


def _action() -> dict:
    """The action, read."""
    return yaml.safe_load(ACTION_FILE.read_text(encoding="utf-8"))


class TestTheAppImageHasOneRecipe:
    """The action's inputs, output and one step, read, and every caller of it and of the
    build action it runs."""

    def test_its_build_step_holds_every_setting_the_two_builds_share(self):
        """Five inputs, ``push``, ``load`` and ``tags`` required, ``labels`` empty unless given
        and ``context`` the checkout unless given; one output, the digest the release signs,
        from its build step.  That step runs the build action pinned by its commit on the
        Dockerfile of the tree it is given, with no layer cache,
        no builder of its own and the provenance record at ``mode=max`` asked for by name
        (ruling#2471, ruling#2742, ruling#2746), and passes as secrets the files the step
        before it lists (:class:`TestAMachinesSettings`): its ``with`` is read exactly, so a
        cache or another record added here fails it, and no input can add one.  The step before
        it runs a script with no expression in it, so nothing a workflow says reaches it."""
        action = _action()
        assert set(action) == {"name", "description", "inputs", "outputs", "runs"}
        assert {name: (spec["required"], spec.get("default"))
                for name, spec in action["inputs"].items()} == {
            "push": (True, None), "load": (True, None), "tags": (True, None),
            "labels": (False, ""), "context": (False, ".")}
        assert action["outputs"] == {"digest": {
            "description": "The digest of the image built, the one the release signs.",
            "value": "${{ steps.build.outputs.digest }}"}}
        assert action["runs"]["using"] == "composite"
        settings, step = action["runs"]["steps"]
        assert set(settings) == {"name", "id", "shell", "run"}
        assert (settings["id"], settings["shell"]) == ("settings", "bash")
        assert "${{" not in settings["run"]
        assert set(step) == {"name", "id", "uses", "with"}
        assert step["id"] == "build"
        assert re.fullmatch(rf"{BUILD_PUSH}@[0-9a-f]{{40}}", step["uses"])
        assert step["with"] == {
            "context": "${{ inputs.context }}", "push": "${{ inputs.push }}",
            "load": "${{ inputs.load }}",
            "tags": "${{ inputs.tags }}", "labels": "${{ inputs.labels }}",
            "provenance": "mode=max", "secret-files": "${{ steps.settings.outputs.files }}"}
        assert not re.search(r"\bsecrets\b|\btoken\b", yaml.safe_dump(step))

    def test_the_release_and_the_image_job_alone_call_it_and_no_step_else_names_its_action(
            self):
        """Its callers, in every workflow and every action of this repository's: the release's
        build step, ``id: build``, pushing with the metadata's tags and labels, the digest it
        hands back the one the signing step signs and the summary prints for pinning; and
        ci.yml's ``image`` job, twice, for its image and main's release (its calls are
        :mod:`tools.ci.test_ci_image`'s to read).  Each calls it by ``$/``, which GitHub loads
        from the running commit.  No other step of a
        workflow or an action names the build action, in any case, as GitHub reads an
        action's owner and name.  What each caller's job holds around the call (its runner
        label, its environment, a build its own ``run`` makes) is not read here: the action's
        header says what review holds."""
        callers: dict[tuple[str, str | int], list[dict]] = {}
        builds = []
        for where, step in _every_step():
            uses = step.get("uses", "")
            if "build-image" in uses.lower():
                assert uses == USES, where
                callers.setdefault(where, []).append(step)
            if uses.split("@")[0].lower() == BUILD_PUSH:
                builds.append(where)
        assert {where: len(steps) for where, steps in callers.items()} == {
            ("ci.yml", "image"): 2, ("docker-publish.yml", "build-and-push"): 1}
        assert builds == [("build-image", 1)]
        assert callers[("docker-publish.yml", "build-and-push")] == [{
            "name": "Build and push image", "id": "build", "uses": USES, "with": {
                "push": True, "load": False, "tags": "${{ steps.meta.outputs.tags }}",
                "labels": "${{ steps.meta.outputs.labels }}"}}]
        publish = _workflows()["docker-publish.yml"]["jobs"]["build-and-push"]["steps"]
        readers = {step["name"]: step["env"]["DIGEST"] for step in publish
                   if "DIGEST" in step.get("env", {})}
        assert readers == dict.fromkeys(
            ("Sign image with Cosign (keyless OIDC)", "Emit image digest for downstream pinning"),
            "${{ steps.build.outputs.digest }}")


class TestAMachinesSettings:
    """The action's first step, its script run as a runner runs it: the files a CI job machine
    names in :data:`FOLDER_VARIABLE` (:data:`BOOT`), each as build-push-action's
    ``secret-files`` reads a line, ``ID=PATH``; none where the variable is unset, as on GitHub's
    runners.  The machine's boot and the Dockerfile are held to the names the step passes
    (finding#5016)."""

    @staticmethod
    def _files(tmp_path: Path, folder: str | None) -> str:
        """The step's output ``files``, its script run with :data:`FOLDER_VARIABLE` set to
        ``folder``, or unset when it is None."""
        settings, _ = _action()["runs"]["steps"]
        output = tmp_path / "github_output"
        output.unlink(missing_ok=True)  # A runner gives each step a file of its own.
        env = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(output)}
        if folder is not None:
            env[FOLDER_VARIABLE] = folder
        subprocess.run(["bash", "-c", settings["run"]], env=env, check=True, timeout=30)
        heredoc = re.fullmatch(r"files<<(\w+)\n(.*?)\1\n", output.read_text(encoding="utf-8"),
                               re.DOTALL)
        assert heredoc is not None, output.read_text(encoding="utf-8")
        return heredoc[2]

    def test_a_runner_that_names_no_folder_passes_no_secret(self, tmp_path: Path) -> None:
        """GitHub's runners set no :data:`FOLDER_VARIABLE`: the build gets no secret, and
        the Dockerfile's steps download as they always have."""
        assert self._files(tmp_path, None) == ""

    def test_each_file_of_the_folder_is_the_secret_of_its_name(self, tmp_path: Path) -> None:
        """A machine's folder holds a file and two links, as ``init.sh`` makes it: each is
        passed by its own path, under its own name, a link followed by the build and not
        here.  An empty folder passes none, rather than the folder's pattern itself."""
        folder = tmp_path / "secrets"
        folder.mkdir()
        assert self._files(tmp_path, str(folder)) == ""
        (folder / "inputs-proxy").write_text("http://10.250.255.1:3128", encoding="utf-8")
        (tmp_path / "uv.toml").write_text("system-certs = true\n", encoding="utf-8")
        (folder / "uv-settings").symlink_to(tmp_path / "uv.toml")
        (folder / "certificates").symlink_to(tmp_path / "missing.crt")
        assert self._files(tmp_path, str(folder)).splitlines() == [
            f"certificates={folder}/certificates", f"inputs-proxy={folder}/inputs-proxy",
            f"uv-settings={folder}/uv-settings"]

    def test_the_machine_s_boot_names_its_folder_by_the_variable_the_step_reads(self) -> None:
        """The boot writes the folder into each job's environment under
        :data:`FOLDER_VARIABLE`, the name the step reads (CLAUDE.md, rule 14): were one side
        renamed alone, every test would pass while a build on CI's own machines was handed none
        of the machine's settings, and its downloads, which reach no internet there, failed."""
        assert f'"{FOLDER_VARIABLE}=${{build_secrets}}"' in BOOT.read_text(encoding="utf-8")

    def test_the_folder_holds_each_secret_the_dockerfile_mounts_and_no_other(self) -> None:
        """Each file the boot puts in the folder is passed as the secret of its name, so the
        names it writes are the ids the Dockerfile's steps mount (``type=secret,id=``): a
        secret the Dockerfile mounts and the folder lacks is optional, so it would be skipped
        without a word, and the step would download as on GitHub, which it cannot there."""
        written = set(re.findall(r'"\$\{build_secrets\}/([\w.-]+)"',
                                 BOOT.read_text(encoding="utf-8")))
        mounted = set(re.findall(r"\btype=secret,id=([\w.-]+)",
                                 DOCKERFILE.read_text(encoding="utf-8")))
        assert written, f"{BOOT} puts no file in the folder by the form this test reads"
        assert written == mounted
