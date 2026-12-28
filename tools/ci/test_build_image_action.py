"""Controls for ``scripts/build_app_image.sh``, the one recipe for building the app image, and for
``.github/actions/build-image``, which runs it on a runner.

The release (``docker-publish.yml``'s ``build-and-push``) builds the image it pushes and signs
by the action, and ci.yml's ``image`` job builds by it the image it loads and checks, and main's
release for its upgrade (:mod:`tools.ci.test_ci_image`), so the settings the builds share have
one home (ruling#2752) and the job checks the build the release makes.  Why each setting is
there, and what of each was measured or read, is the script's header.

Both are RUN here with a stand-in ``docker``.  The arguments they must hand it are the ones
``docker/build-push-action`` v7.4.0 handed it when the action still ran that (step#4380's
Decision of 2026-12-23), read in the logs of the release of 2026-12-22 (run 51227090494) and of
CI's image job of 2026-12-23 (run 51356903519), but for the ``--iidfile`` nothing read.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tools.ci import repo_root
from tools.ci.test_ci_workflow import _every_step, _run_step, _workflows

#: The action's directory, and the ``$/`` form GitHub loads it by from the running commit
#: (ruling#2375).
DIRECTORY = ".github/actions/build-image"
USES = f"$/{DIRECTORY}"
#: The file that defines the action.
ACTION_FILE = repo_root.REPO / DIRECTORY / "action.yml"
#: The recipe the action's step runs, from the checkout's root.
SCRIPT = "scripts/build_app_image.sh"
#: The third-party build action the action ran before the script, by name.
BUILD_PUSH = "docker/build-push-action"
#: The variable naming a CI job machine's folder of settings for the build, which the machine's
#: boot sets (:data:`BOOT`) and the script reads.
FOLDER_VARIABLE = "SHEKEL_CI_BUILD_SECRETS"
#: The boot of CI's own job machines, which fills that folder.
BOOT = repo_root.REPO / "forge" / "ci-runner" / "init.sh"
#: The Dockerfile the script builds, whose steps that download mount the folder's files as
#: secrets.
DOCKERFILE = repo_root.REPO / "Dockerfile"
#: The digest the stand-in ``docker`` says it built.
DIGEST = "sha256:" + "0123456789abcdef" * 4
#: Who built it, as a run attempt's URL names it.
BUILDER = "https://github.com/shekel-budget/Shekel/actions/runs/51227090494/attempts/1"

#: A stand-in ``docker``: it writes its arguments to ``LOG`` as JSON, prints a line on each
#: stream, and writes the build's metadata, ``METADATA``, to the file ``--metadata-file`` names,
#: then exits ``DOCKER_STATUS`` (0 unset).
DOCKER = f"""#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["LOG"], "w", encoding="utf-8") as log:
    json.dump(args, log)
print("a line on standard output")
print("a line on standard error", file=sys.stderr)
with open(args[args.index("--metadata-file") + 1], "w", encoding="utf-8") as metadata:
    metadata.write(os.environ["METADATA"])
sys.exit(int(os.environ.get("DOCKER_STATUS", "0")))
"""


def _action() -> dict:
    """The action, read."""
    return yaml.safe_load(ACTION_FILE.read_text(encoding="utf-8"))


def _environment(folder: Path) -> dict[str, str]:
    """The environment the script runs in, the stand-in ``docker`` first on its ``PATH``, whose
    temporary files go in ``folder``'s ``temp``."""
    for name in ("bin", "temp"):
        (folder / name).mkdir(exist_ok=True)
    docker = folder / "bin" / "docker"
    docker.write_text(DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    return {"PATH": f"{folder / 'bin'}:/usr/bin:/bin", "LOG": str(folder / "docker.json"),
            "TMPDIR": str(folder / "temp"),
            "METADATA": json.dumps({"containerimage.digest": DIGEST})}


def _asked(folder: Path) -> list[str] | None:
    """What the stand-in ``docker`` was asked, its metadata file's path, which differs in each
    run, taken out; None when it was not run."""
    log = folder / "docker.json"
    if not log.exists():
        return None
    args = json.loads(log.read_text(encoding="utf-8"))
    args[args.index("--metadata-file") + 1] = "METADATA"
    return args


class TestTheAppImageHasOneRecipe:
    """The action's inputs, output and one step, read and RUN, and every caller of it."""

    def test_its_one_step_hands_the_script_its_inputs_and_the_run_attempt(self):
        """Five inputs, ``push``, ``load`` and ``tags`` required, ``labels`` empty unless given
        and ``context`` the checkout unless given; one output, the digest the release signs,
        from its one step.  That step's script holds no expression, so nothing a workflow says
        is read as code, and it reads no secret and no token."""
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
        step, = action["runs"]["steps"]
        assert set(step) == {"name", "id", "shell", "env", "run"}
        assert (step["id"], step["shell"]) == ("build", "bash")
        assert step["env"] == {
            "TREE": "${{ inputs.context }}", "PUSH": "${{ inputs.push }}",
            "LOAD": "${{ inputs.load }}", "TAGS": "${{ inputs.tags }}",
            "LABELS": "${{ inputs.labels }}",
            "BUILDER_ID": "${{ github.server_url }}/${{ github.repository }}/actions/runs/"
                          "${{ github.run_id }}/attempts/${{ github.run_attempt }}"}
        assert "${{" not in step["run"]
        assert not re.search(r"\bsecrets\b|\btoken\b", yaml.safe_dump(step))

    @staticmethod
    def _built(folder: Path, inputs: dict[str, str], **env: str
               ) -> tuple[subprocess.CompletedProcess, str]:
        """RUN the action's step in a checkout holding the script and a Dockerfile, given
        ``inputs``: the result, and what the step wrote to its outputs."""
        work, output = folder / "work", folder / "github_output"
        (work / SCRIPT).parent.mkdir(parents=True)
        shutil.copy2(repo_root.REPO / SCRIPT, work / SCRIPT)
        for tree in (work, folder / "main"):
            tree.mkdir(exist_ok=True)
            (tree / "Dockerfile").touch()
        output.touch()
        step, = _action()["runs"]["steps"]
        given = {"TREE": ".", "LABELS": "", "BUILDER_ID": BUILDER, **inputs}
        assert set(given) == set(step["env"])
        result = _run_step(step["run"], {**_environment(folder), "GITHUB_OUTPUT": str(output),
                                         **given, **env}, cwd=work)
        return result, output.read_text(encoding="utf-8")

    def test_the_release_and_the_image_job_build_as_they_did_by_the_third_party_action(
            self, tmp_path):
        """RUN with what each caller hands it: the release's tags and labels, one to a line as
        docker/metadata-action writes them, an empty value among them, pushed; and the image
        job's one tag, loaded, from the checkout and from main's worktree.  ``docker`` is asked
        what the third-party action asked it, the runs' own values aside, and the step hands on
        the digest alone."""
        labels = ["org.opencontainers.image.created=2026-12-23T02:22:21.348Z",
                  "org.opencontainers.image.description=",
                  "org.opencontainers.image.title=Shekel Budget"]
        tags = ["ghcr.io/shekel-budget/shekel:latest", "ghcr.io/shekel-budget/shekel:sha-3cced6c"]
        record = ["--attest", f"type=provenance,mode=max,builder-id={BUILDER}"]
        cases = (
            ({"PUSH": "true", "LOAD": "false", "TAGS": "\n".join(tags),
              "LABELS": "\n".join(labels)},
             ["buildx", "build", "--label", labels[0], "--label", labels[1], "--label", labels[2],
              *record, "--tag", tags[0], "--tag", tags[1], "--push", "--metadata-file",
              "METADATA", "."]),
            ({"PUSH": "false", "LOAD": "true", "TAGS": "shekel:ci"},
             ["buildx", "build", *record, "--tag", "shekel:ci", "--load", "--metadata-file",
              "METADATA", "."]),
            ({"PUSH": "false", "LOAD": "true", "TAGS": "shekel:main", "TREE": "../main"},
             ["buildx", "build", *record, "--tag", "shekel:main", "--load", "--metadata-file",
              "METADATA", "../main"]))
        for at, (inputs, asked) in enumerate(cases):
            folder = tmp_path / str(at)
            folder.mkdir()
            result, output = self._built(folder, inputs)
            assert result.returncode == 0, result.stderr
            assert _asked(folder) == asked
            assert output == f"digest={DIGEST}\n"

    def test_a_build_that_fails_fails_the_step_and_hands_on_no_digest(self, tmp_path):
        """A build docker refuses, and a call that says neither push nor load, or both: each
        fails the step, and no digest is handed to the release's signing."""
        loaded = {"PUSH": "false", "LOAD": "true", "TAGS": "shekel:ci"}
        for at, (inputs, env) in enumerate(((loaded, {"DOCKER_STATUS": "1"}),
                                            ({**loaded, "LOAD": "false"}, {}),
                                            ({**loaded, "PUSH": "true"}, {}))):
            folder = tmp_path / str(at)
            folder.mkdir()
            result, output = self._built(folder, inputs, **env)
            assert result.returncode != 0, (inputs, env)
            assert output == "", (inputs, env)

    def test_the_release_and_the_image_job_alone_call_it(self):
        """Its callers, in every workflow and every action of this repository's: the release's
        build step, ``id: build``, pushing with the metadata's tags and labels, the digest it
        hands back the one the signing step signs and the summary prints for pinning; and
        ci.yml's ``image`` job, twice, for its image and main's release (its calls are
        :mod:`tools.ci.test_ci_image`'s to read).  Each calls it by ``$/``, which GitHub loads
        from the running commit.  No step names the third-party build action, in any case, as
        GitHub reads an action's owner and name.  What each caller's job holds around the call
        (its runner label, its environment, a build its own ``run`` makes) is not read here: the
        action's header says what review holds."""
        callers: dict[tuple[str, str | int], list[dict]] = {}
        for where, step in _every_step():
            uses = step.get("uses", "")
            assert uses.split("@")[0].lower() != BUILD_PUSH, where
            if "build-image" in uses.lower():
                assert uses == USES, where
                callers.setdefault(where, []).append(step)
        assert {where: len(steps) for where, steps in callers.items()} == {
            ("ci.yml", "image"): 2, ("docker-publish.yml", "build-and-push"): 1}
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


class TestTheScript:
    """The recipe, RUN from a folder of its caller's: what it prints, what it refuses, and the
    files a CI job machine names in :data:`FOLDER_VARIABLE` (:data:`BOOT`), each handed to the
    build as the secret of its name.  The machine's boot and the Dockerfile are held to the
    names the script passes (finding#5016)."""

    #: A command line it takes, but for the tree.
    GOOD = ("--load", "--builder-id", BUILDER, "--tag", "shekel:ci")

    @staticmethod
    def _run(folder: Path, *arguments: str, **env: str) -> subprocess.CompletedProcess:
        """RUN the script from ``folder``, whose ``tree`` holds a Dockerfile."""
        (folder / "tree").mkdir(exist_ok=True)
        (folder / "tree" / "Dockerfile").touch()
        return subprocess.run([repo_root.REPO / SCRIPT, *arguments], cwd=folder, text=True,
                              env={**_environment(folder), **env}, capture_output=True,
                              check=False, timeout=30)

    def _secrets(self, folder: Path, **env: str) -> list[str]:
        """The secrets a build is handed, each as ``--secret`` takes it."""
        result = self._run(folder, *self.GOOD, "tree", **env)
        assert result.returncode == 0, result.stderr
        asked = _asked(folder)
        assert asked is not None
        return [value for flag, value in zip(asked, asked[1:]) if flag == "--secret"]

    def test_it_prints_the_digest_alone_and_leaves_no_file(self, tmp_path):
        """What docker prints, on either stream, goes to standard error, so a caller reads the
        digest and nothing else; and the metadata file it was read from is gone."""
        result = self._run(tmp_path, *self.GOOD, "tree")
        assert (result.returncode, result.stdout) == (0, f"{DIGEST}\n"), result.stderr
        assert sorted(result.stderr.splitlines()) == ["a line on standard error",
                                                      "a line on standard output"]
        assert not list((tmp_path / "temp").iterdir())

    def test_a_build_that_fails_or_names_no_digest_prints_none(self, tmp_path):
        """docker's own exit status is the script's when the build fails, though the metadata
        was written; and a build that says it worked but names no digest fails too."""
        failed = self._run(tmp_path, *self.GOOD, "tree", DOCKER_STATUS="7")
        assert (failed.returncode, failed.stdout) == (7, "")
        unnamed = self._run(tmp_path, *self.GOOD, "tree", METADATA="{}")
        assert unnamed.returncode != 0 and unnamed.stdout == ""
        assert "containerimage.digest" in unnamed.stderr

    @pytest.mark.parametrize(("arguments", "said"), [
        ((), "--push or --load"),
        (("tree",), "--push or --load"),
        (("--load", "--push", "--builder-id", BUILDER, "--tag", "a", "tree"), "once"),
        (("--load", "--tag", "a", "tree"), "--builder-id"),
        (("--load", "--builder-id", BUILDER, "tree"), "--tag"),
        ((*GOOD, "missing"), "not 'missing'"),
        (GOOD, "not ''"),
        ((*GOOD, "--cache-from", "type=gha", "tree"), "'--cache-from' is no option"),
    ])
    def test_it_refuses_a_command_line_it_cannot_build_from(self, tmp_path, arguments, said):
        """No output or both, no builder, no name, no tree, and an option it does not have, a
        layer cache's among them (ruling#2471): each exits 2, saying what is wrong and how it is
        run, and docker is asked for nothing."""
        result = self._run(tmp_path, *arguments)
        assert (result.returncode, result.stdout) == (2, "")
        assert said in result.stderr and "usage: " in result.stderr
        assert _asked(tmp_path) is None

    def test_a_runner_that_names_no_folder_passes_no_secret(self, tmp_path):
        """GitHub's runners set no :data:`FOLDER_VARIABLE`: the build gets no secret, and
        the Dockerfile's steps download as they always have."""
        assert not self._secrets(tmp_path)

    def test_each_file_of_the_folder_is_the_secret_of_its_name(self, tmp_path):
        """A machine's folder holds a file and two links, as ``init.sh`` makes it: each is
        passed by its own path, under its own name, a link followed by the build and not
        here.  An empty folder passes none, rather than the folder's pattern itself."""
        folder = tmp_path / "secrets"
        folder.mkdir()
        assert not self._secrets(tmp_path, **{FOLDER_VARIABLE: str(folder)})
        (folder / "inputs-proxy").write_text("http://10.250.255.1:3128", encoding="utf-8")
        (tmp_path / "uv.toml").write_text("system-certs = true\n", encoding="utf-8")
        (folder / "uv-settings").symlink_to(tmp_path / "uv.toml")
        (folder / "certificates").symlink_to(tmp_path / "missing.crt")
        assert self._secrets(tmp_path, **{FOLDER_VARIABLE: str(folder)}) == [
            f"id=certificates,src={folder}/certificates",
            f"id=inputs-proxy,src={folder}/inputs-proxy",
            f"id=uv-settings,src={folder}/uv-settings"]

    def test_a_folder_that_is_not_there_is_refused(self, tmp_path):
        """A machine whose settings are missing builds nothing: with no secret passed, the
        Dockerfile's steps would try the internet, which the machine cannot reach."""
        result = self._run(tmp_path, *self.GOOD, "tree",
                           **{FOLDER_VARIABLE: str(tmp_path / "missing")})
        assert result.returncode == 2
        assert FOLDER_VARIABLE in result.stderr and _asked(tmp_path) is None

    def test_the_machine_s_boot_names_its_folder_by_the_variable_the_script_reads(self):
        """The boot writes the folder into each job's environment under
        :data:`FOLDER_VARIABLE`, the name the script reads (CLAUDE.md, rule 14): were one side
        renamed alone, every test would pass while a build on CI's own machines was handed none
        of the machine's settings, and its downloads, which reach no internet there, failed."""
        assert f'"{FOLDER_VARIABLE}=${{build_secrets}}"' in BOOT.read_text(encoding="utf-8")

    def test_the_folder_holds_each_secret_the_dockerfile_mounts_and_no_other(self):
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
