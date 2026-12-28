"""Controls for ``ci.yml``'s ``image`` job: the app image is built and checked before a merge.

``docker-publish.yml`` builds the release image only from ``main`` (on a push and weekly), so
before task#2366 a change that broke the build landed in ``dev`` and failed only at the
release.  The
job builds the image on every pull request, queue group and push to ``main`` by the release's
own recipe (:mod:`tools.ci.test_build_image_action`), never pushes it, and checks that it runs
psycopg's C implementation, holds exactly the lock's runtime set and its ``server`` group,
holds no pip and no uv, and runs its process clock in the app's zone, then deploys it three
ways (:mod:`tools.ci.deploy_runs`), one an upgrade from main's release, which it builds from
main's commit by the same recipe (ruling#5132); ``lint-and-test`` grades it
(:mod:`tools.ci.ci_verdict`).
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

import yaml

from app.utils.dates import DISPLAY_TIMEZONE
from tools.ci import repo_root, scratch
from tools.ci.test_build_image_action import USES as BUILD_IMAGE
from tools.ci.test_ci_workflow import (
    CHECKOUT, CHECKOUT_STEP, INSTALL_STEP, _jobs, _run_step, _steps, _workflows)
from tools.ci.test_dockerfile_uv_action import USES as DOCKERFILE_UV


class TestTheImageIsBuiltAndCheckedBeforeAMerge:
    """The ``image`` job: the app image built from the Dockerfile on every pull request,
    queue group and push to ``main``, never pushed, and what it holds checked
    (task#2366).

    Its four ``run`` steps in the image are RUN here with a stand-in ``docker``, the step
    naming main's commit in a repository of the test's, its deploys' step with a stand-in
    ``python``, and its uv is the one recipe's
    (:mod:`tools.ci.test_dockerfile_uv_action`); that each check refuses
    a wrong image is measured against real images, each measurement dated in ``ci.yml``'s
    comments on the job, and is graded on every run by the job itself.
    """

    BUILD = "Build the image"
    DIGEST = "The build hands back a digest"
    UV = "The Dockerfile's uv"
    IMPL = "The image runs psycopg's C implementation"
    PACKAGES = "The image holds exactly the lock's runtime and server set"
    INSTALLERS = "The image holds no pip and no uv"
    OWNERS = "The image's user writes only its two mount points"
    CLOCK = "The image's clock runs the app's zone"
    MAIN_COMMIT = "Main's commit, beside the checkout"
    MAIN_BUILD = "Build main's release"
    DEPLOYS = "The image deploys from scratch, over main's release, and by a restore"
    #: The local names the image and main's release are loaded under.
    IMAGE, MAIN_IMAGE = "shekel:ci", "shekel:main"

    #: A stand-in ``docker``: it writes its arguments to ``LOG`` as JSON, runs the code a
    #: ``-c`` hands it with the ``--entrypoint`` it names (this Python for ``python``), and
    #: otherwise exits ``DOCKER_STATUS`` (0 unset).
    DOCKER = (
        "import json, os, subprocess, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['LOG'], 'w', encoding='utf-8') as log:\n"
        "    json.dump(args, log)\n"
        "if '-c' in args:\n"
        "    entry = args[args.index('--entrypoint') + 1]\n"
        "    program = sys.executable if entry == 'python' else entry\n"
        "    sys.exit(subprocess.run([program, '-c', args[args.index('-c') + 1]],\n"
        "                            check=False).returncode)\n"
        "sys.exit(int(os.environ.get('DOCKER_STATUS', '0')))\n"
    )
    #: A stand-in ``find``: it writes its arguments to ``FIND_LOG`` as JSON, prints
    #: ``FOUND`` and exits ``FIND_STATUS``.
    FIND = (
        "import json, os, sys\n"
        "with open(os.environ['FIND_LOG'], 'w', encoding='utf-8') as log:\n"
        "    json.dump(sys.argv[1:], log)\n"
        "print(os.environ['FOUND'], end='')\n"
        "sys.exit(int(os.environ['FIND_STATUS']))\n"
    )

    def _docker(self, tmp_path: Path) -> dict[str, str]:
        """Install the stand-in ``docker`` in ``tmp_path``; the env a step runs it under."""
        bindir = tmp_path / "bin"
        bindir.mkdir(exist_ok=True)
        docker = bindir / "docker"
        docker.write_text(f"#!{sys.executable}\n{self.DOCKER}", encoding="utf-8")
        docker.chmod(0o755)
        return {"PATH": f"{bindir}:/usr/bin:/bin", "LOG": str(tmp_path / "docker.json"),
                "IMAGE": self.IMAGE}

    @staticmethod
    def _called(tmp_path: Path) -> list[str]:
        """The arguments the stand-in ``docker`` was last called with."""
        return json.loads((tmp_path / "docker.json").read_text(encoding="utf-8"))

    def test_the_image_is_built_as_the_release_builds_it_and_never_pushed(self):
        """The image built by the release's own recipe, ``.github/actions/build-image`` by the
        ``$/`` form (ruling#2752; :mod:`tools.ci.test_build_image_action` holds the
        action and the release's call), loaded into the runner's docker under :attr:`IMAGE`
        and never pushed; so is main's release, from the folder the step before its build
        names.  The job holds no secret and widens no permission, and its steps run in this
        order; neither it nor the release's build job uses
        ``docker/setup-buildx-action``, whose builder pulls a BuildKit image
        (ruling#2742).  Another way of setting up a builder is not read here: review holds that
        line."""
        job = _jobs()["image"]
        assert set(job) == {"runs-on", "timeout-minutes", "env", "steps"}
        assert job["env"] == {"IMAGE": self.IMAGE, "MAIN_IMAGE": self.MAIN_IMAGE}
        assert [step["name"] for step in job["steps"]] == [
            CHECKOUT_STEP, INSTALL_STEP, self.BUILD, self.DIGEST, self.UV, self.IMPL,
            self.PACKAGES, self.INSTALLERS, self.OWNERS, self.CLOCK, self.MAIN_COMMIT,
            self.MAIN_BUILD, self.DEPLOYS,
        ]
        steps = _steps("image")
        assert steps[CHECKOUT_STEP] == {"name": CHECKOUT_STEP, "uses": CHECKOUT}
        assert steps[self.BUILD] == {"name": self.BUILD, "id": "build", "uses": BUILD_IMAGE,
                                     "with": {"push": False, "load": True,
                                              "tags": "${{ env.IMAGE }}"}}
        assert steps[self.MAIN_BUILD] == {
            "name": self.MAIN_BUILD, "uses": BUILD_IMAGE,
            "with": {"context": "${{ steps.main.outputs.folder }}", "push": False,
                     "load": True, "tags": "${{ env.MAIN_IMAGE }}"}}
        publish = _workflows()["docker-publish.yml"]["jobs"]["build-and-push"]
        actions = [step["uses"].split("@")[0] for step in publish["steps"] if "uses" in step]
        assert "docker/setup-buildx-action" not in actions
        assert not re.search(r"\bsecrets\b", yaml.safe_dump(job))

    def test_the_digest_check_passes_a_sha256_digest_alone(self):
        """The digest step, RUN: it reads the digest the build action handed back, the output
        the release signs (:mod:`tools.ci.test_build_image_action`), and passes a ``sha256``
        digest alone; none, a short one, an upper-case one or one of another algorithm fails
        it, saying the release's signing would sign none."""
        step = _steps("image")[self.DIGEST]
        assert step["env"] == {"DIGEST": "${{ steps.build.outputs.digest }}"}
        good = "sha256:" + "0123456789abcdef" * 4
        for digest, expected in ((good, 0), ("", 1), (good[:-1], 1), (good.upper(), 1),
                                 ("sha512:" + "0" * 64, 1), (f"{good}\n", 1)):
            result = _run_step(step["run"], {"DIGEST": digest})
            assert result.returncode == expected, (digest, result.stderr)
            if expected:
                assert "the release's signing would sign none" in result.stderr, digest
            else:
                assert result.stdout == f"The build's digest: {good}\n"

    def test_uv_is_the_dockerfiles_by_the_one_recipe(self):
        """The job takes uv from the action every job's install takes it from, by the ``$/``
        form (where, the job's step order says: after the build); the package check mounts
        the binary it hands on."""
        steps = _steps("image")
        assert steps[self.UV] == {"name": self.UV, "id": "uv", "uses": DOCKERFILE_UV}
        assert steps[self.PACKAGES]["env"] == {"UV": "${{ steps.uv.outputs.bin }}",
                                               "MOUNTED_UV": "/usr/local/bin/uv"}

    def test_the_psycopg_check_passes_the_c_implementation_alone(self, tmp_path):
        """The psycopg step, RUN: in the image, offline, it reads which implementation psycopg
        loaded and passes ``c`` alone; another implementation, or an import that fails, fails
        the step.  A stand-in ``psycopg`` reports each implementation."""
        env = self._docker(tmp_path)
        run = _steps("image")[self.IMPL]["run"]
        for impl, expected in (("c", 0), ("python", 1), ("binary", 1), (None, 1)):
            # A directory of its own per case: one module rewritten in place within a second
            # at the same size would be read back from its stale bytecode.
            fake = tmp_path / f"site-{impl}" / "psycopg"
            fake.mkdir(parents=True)
            body = ("raise ImportError('no implementation')\n" if impl is None
                    else f"import types\npq = types.SimpleNamespace(__impl__={impl!r})\n")
            (fake / "__init__.py").write_text(body, encoding="utf-8")
            result = _run_step(run, {**env, "PYTHONPATH": str(fake.parent)})
            assert result.returncode == expected, (impl, result.stdout, result.stderr)
            args = self._called(tmp_path)
            assert args[:8] == ["run", "--rm", "--network", "none", "--entrypoint", "python",
                                self.IMAGE, "-c"], impl
            if impl is not None:
                assert f"psycopg implementation: {impl}" in result.stdout, impl

    def test_the_package_check_runs_uv_in_the_image_against_the_lock(self, tmp_path):
        """The package step, RUN: uv, mounted read-only into the image with the checkout and
        run by the path it is mounted at (never by name, which the image's ``PATH`` resolves
        to any uv the image holds), offline against the image's own ``/opt/venv``, checking
        (never changing) it against the lock's runtime set and its ``server`` group; and uv's
        refusal fails the step."""
        env = self._docker(tmp_path)
        uv, workspace = tmp_path / "temp" / "uv" / "uv", tmp_path / "ws"
        step = _steps("image")[self.PACKAGES]
        run, mounted = step["run"], step["env"]["MOUNTED_UV"]
        step_env = {**env, "UV": str(uv), "MOUNTED_UV": mounted,
                    "GITHUB_WORKSPACE": str(workspace)}
        assert _run_step(run, step_env).returncode == 0
        args = self._called(tmp_path)
        assert args[:4] == ["run", "--rm", "--network", "none"]
        image = args.index(self.IMAGE)
        options = args[4:image]
        assert options[-2:] == ["--entrypoint", mounted]
        pairs = list(zip(options[:-2:2], options[1:-2:2]))
        assert sorted(value for flag, value in pairs if flag == "--volume") == sorted([
            f"{uv}:{mounted}:ro", f"{workspace}:/src:ro",
        ])
        assert {value for flag, value in pairs if flag == "--env"} == {
            "UV_PROJECT_ENVIRONMENT=/opt/venv", "UV_PYTHON_DOWNLOADS=never", "UV_NO_CACHE=1",
            "UV_OFFLINE=1",
        }
        assert {flag for flag, _value in pairs} == {"--volume", "--env"}
        assert args[image + 1:] == [
            "sync", "--project", "/src", "--locked", "--check", "--no-install-project",
            "--no-default-groups", "--group", "server",
        ]
        project = tomllib.loads((repo_root.REPO / "pyproject.toml").read_text(encoding="utf-8"))
        assert "server" in project["dependency-groups"]
        assert _run_step(run, {**step_env, "DOCKER_STATUS": "1"}).returncode != 0

    def test_the_installer_check_fails_on_any_pip_or_uv_the_image_holds(self, tmp_path):
        """The installer step, RUN: in the image, offline and as root, ``find`` searches its
        whole filesystem for pip's names and uv's, and the step passes only where it finds
        none; a path found, or a search that fails, fails it.  A stand-in ``find`` reports
        each case, whatever names it is handed, so the names searched for are graded by the
        exact arguments it records."""
        env = self._docker(tmp_path)
        find = tmp_path / "bin" / "find"
        find.write_text(f"#!{sys.executable}\n{self.FIND}", encoding="utf-8")
        find.chmod(0o755)
        run = _steps("image")[self.INSTALLERS]["run"]
        searched = tmp_path / "find.json"
        for found, status, expected, said in (
                ("", 0, 0, "no pip and no uv"),
                ("/usr/local/bin/pip\n", 0, 1, "/usr/local/bin/pip"),
                ("", 1, 1, "")):
            result = _run_step(run, {**env, "FIND_LOG": str(searched), "FOUND": found,
                                     "FIND_STATUS": str(status)})
            assert result.returncode == expected, (found, status, result.stdout, result.stderr)
            assert result.stdout.strip() == said, (found, status)
            assert self._called(tmp_path)[:10] == [
                "run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh",
                self.IMAGE, "-c"]
            assert json.loads(searched.read_text(encoding="utf-8")) == [
                "/", "-xdev", "(", "-name", "pip", "-o", "-name", "pip[0-9]*", "-o", "-name",
                "pip-*", "-o", "-name", "uv", "-o", "-name", "uvx", "-o", "-name", "uv-*", ")",
                "-print"]

    #: A stand-in ``find`` for the owners step's two searches: it writes its arguments to
    #: ``<FIND_LOG>.readable`` or ``<FIND_LOG>.writable``, by the test it was handed, prints
    #: ``UNREADABLE`` or ``WRITABLE`` and exits ``FIND_STATUS``.
    OWNERS_FIND = (
        "import json, os, sys\n"
        "kind = 'readable' if '-readable' in sys.argv else 'writable'\n"
        "with open(f\"{os.environ['FIND_LOG']}.{kind}\", 'w', encoding='utf-8') as log:\n"
        "    json.dump(sys.argv[1:], log)\n"
        "print(os.environ['UNREADABLE' if kind == 'readable' else 'WRITABLE'], end='')\n"
        "sys.exit(int(os.environ['FIND_STATUS']))\n"
    )

    def test_the_owners_check_passes_the_two_mount_points_alone(self, tmp_path):
        """The owners step, RUN: in the image, offline and as its own user (no ``--user``),
        ``find`` lists what of the app's home, its venv and ``/var/www`` the user cannot read
        and what it can write, and the step passes only where it reads all of them and writes
        exactly ``/home/shekel/app/state`` and ``/var/www/static`` (ruling#5386).  A stand-in
        ``find`` answers each case, and each search's arguments are graded as recorded: a file
        it cannot read, a path more or fewer than the two it can write, and a search that
        fails each fail the step."""
        env = self._docker(tmp_path)
        find = tmp_path / "bin" / "find"
        find.write_text(f"#!{sys.executable}\n{self.OWNERS_FIND}", encoding="utf-8")
        find.chmod(0o755)
        run = _steps("image")[self.OWNERS]["run"]
        searched = tmp_path / "find"
        mount_points = "/home/shekel/app/state\n/var/www/static\n"
        for unreadable, writable, status, expected in (
                ("", mount_points, 0, 0),
                ("/home/shekel/app/run.py\n", mount_points, 0, 1),
                ("", "/home/shekel/app/state\n/opt/venv/.lock\n/var/www/static\n", 0, 1),
                ("", "/home/shekel/app/state\n", 0, 1),
                ("", "", 0, 1),
                ("", mount_points, 1, 1)):
            result = _run_step(run, {**env, "FIND_LOG": str(searched), "UNREADABLE": unreadable,
                                     "WRITABLE": writable, "FIND_STATUS": str(status)})
            assert result.returncode == expected, (unreadable, writable, status,
                                                   result.stdout, result.stderr)
            assert self._called(tmp_path)[:8] == [
                "run", "--rm", "--network", "none", "--entrypoint", "sh", self.IMAGE, "-c"]
            assert json.loads(Path(f"{searched}.readable").read_text(encoding="utf-8")) == [
                "/home/shekel", "/opt/venv", "!", "-readable", "-print"]
            if status == 0:
                assert json.loads(Path(f"{searched}.writable").read_text(encoding="utf-8")) == [
                    "/home/shekel", "/opt/venv", "/var/www", "-writable", "-print"]

    def test_the_clock_check_passes_the_app_s_zone_alone(self, tmp_path):
        """The clock step, RUN: in the image, offline, it reads the process clock's UTC offset
        at one January and one July instant and passes only where each equals
        ``DISPLAY_TIMEZONE``'s.  The stand-in ``docker`` runs the step's code under this
        Python with ``TZ`` set as the image would set it, so glibc reads each case: the app's
        zone passes, saying both offsets for each month; UTC (the base image's default),
        another zone, ``EST`` (New York's winter offset with no summer one), ``Etc/GMT+4``
        (its summer offset with no winter one, so each month's comparison is graded alone),
        and a zone glibc cannot find (as an image without its tzdata file runs one, as UTC)
        each fail; and so does a run where the app's zone cannot be imported."""
        env = self._docker(tmp_path)
        run = _steps("image")[self.CLOCK]["run"]
        for zone, expected in ((DISPLAY_TIMEZONE.key, 0), ("UTC", 1), ("America/Chicago", 1),
                               ("EST", 1), ("Etc/GMT+4", 1), ("America/Nowhere", 1)):
            result = _run_step(run, {**env, "TZ": zone}, cwd=repo_root.REPO)
            assert result.returncode == expected, (zone, result.stdout, result.stderr)
            assert self._called(tmp_path)[:8] == [
                "run", "--rm", "--network", "none", "--entrypoint", "python", self.IMAGE,
                "-c"], zone
        passed = _run_step(run, {**env, "TZ": DISPLAY_TIMEZONE.key}, cwd=repo_root.REPO)
        said = re.findall(rf"^(\w+): the process clock at UTC([+-][\d.]+), "
                          rf"{re.escape(DISPLAY_TIMEZONE.key)} at UTC\2$",
                          passed.stdout, re.MULTILINE)
        assert [month for month, _offset in said] == ["January", "July"], passed.stdout
        unimportable = _run_step(run, {**env, "TZ": DISPLAY_TIMEZONE.key}, cwd=tmp_path)
        assert unimportable.returncode == 1
        assert "ModuleNotFoundError: No module named 'app'" in unimportable.stderr

    def test_main_s_commit_is_checked_out_beside_the_checkout_and_named_once(self, tmp_path):
        """The step before main's build, RUN in a repository of the test's whose history names
        an older commit main's, further back than the checkout's parent, as a pull request into
        dev has it: that commit's tree in a folder of the job's temporary one, outside the
        checkout, which stays where it was, and the commit and the folder handed on as the
        step's outputs, which the build and the deploys read.  A history that names no main
        fails it, making nothing."""
        step = _steps("image")[self.MAIN_COMMIT]
        assert set(step) == {"name", "id", "shell", "run"}
        assert (step["id"], step["shell"]) == ("main", "bash")
        repo = scratch.repository(tmp_path)
        main = scratch.commit_files(repo, scratch.commit(repo, "base"), "main",
                                    {"Dockerfile": "main's\n"})
        dev = scratch.commit_files(repo, main, "dev", {"Dockerfile": "dev's\n"})
        head = scratch.commit_files(repo, dev, "head", {"Dockerfile": "the head's\n"})
        temp, output = tmp_path / "temp", tmp_path / "github_output"
        temp.mkdir()
        env = {"HOME": str(tmp_path), "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(output)}
        unnamed = _run_step(step["run"], env, cwd=repo)
        assert unnamed.returncode != 0
        assert not (temp / "main").exists()
        assert not output.exists()
        scratch.point_main(repo, main)
        ran = _run_step(step["run"], env, cwd=repo)
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == f"Main's release is built from {main}.\n"
        assert output.read_text(encoding="utf-8") == f"commit={main}\nfolder={temp / 'main'}\n"
        assert (temp / "main" / "Dockerfile").read_text(encoding="utf-8") == "main's\n"
        assert scratch.run(temp / "main", "rev-parse", "HEAD") == main
        assert scratch.run(repo, "rev-parse", "HEAD") == head
        assert (repo / "Dockerfile").read_text(encoding="utf-8") == "the head's\n"

    def test_a_commit_main_holds_is_upgraded_from_the_release_before_it(self, tmp_path):
        """The same step on a push to main, RUN where the commit under test is a release merged
        into main: the release built is that merge's first parent, what main was before it,
        whether main is still at the commit or has moved on since, as when a run is made
        again."""
        step = _steps("image")[self.MAIN_COMMIT]
        repo = scratch.repository(tmp_path)
        before = scratch.commit(repo, "the release before")
        released = scratch.commit(repo, "the release", parents=(
            before, scratch.commit(repo, "dev's cut", parents=(before,))))
        after = scratch.commit(repo, "the release after", parents=(released,))
        scratch.run(repo, "checkout", "--quiet", "--detach", released)
        for name, main in (("still there", released), ("moved on", after)):
            temp, output = tmp_path / name, tmp_path / f"{name} output"
            temp.mkdir()
            scratch.point_main(repo, main)
            ran = _run_step(step["run"], {"HOME": str(tmp_path), "RUNNER_TEMP": str(temp),
                                          "GITHUB_OUTPUT": str(output)}, cwd=repo)
            assert ran.returncode == 0, ran.stderr
            assert output.read_text(encoding="utf-8") == (
                f"commit={before}\nfolder={temp / 'main'}\n")
            assert scratch.run(temp / "main", "rev-parse", "HEAD") == before

    def test_the_deploys_are_of_the_images_the_job_built(self, tmp_path):
        """The deploys' step, RUN: the tool, by the job's own Python, on the image the build
        loaded and main's release, named with the commit the step before its build named; and
        the tool's refusal fails the step.  What the tool refuses is
        :mod:`tools.ci.test_deploy_runs`'s."""
        step = _steps("image")[self.DEPLOYS]
        assert step["env"] == {"MAIN_COMMIT": "${{ steps.main.outputs.commit }}"}
        python = tmp_path / "python"
        python.write_text('#!/bin/sh\necho "$@"\nexit "${STATUS}"\n', encoding="utf-8")
        python.chmod(0o755)
        commit = "c" * 40
        for status in ("0", "1"):
            ran = _run_step(step["run"], {
                "PATH": f"{tmp_path}:/usr/bin:/bin", "IMAGE": self.IMAGE,
                "MAIN_IMAGE": self.MAIN_IMAGE, "MAIN_COMMIT": commit, "STATUS": status})
            assert ran.returncode == int(status), ran.stderr
            assert ran.stdout == (f"-m tools.ci.deploy_runs --image {self.IMAGE} --released "
                                  f"{self.MAIN_IMAGE} --released-revision {commit}\n")
