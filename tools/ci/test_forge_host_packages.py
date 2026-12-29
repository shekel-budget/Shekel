"""Controls for the one list of the Ubuntu packages ``forge/host``'s tests need (ruling#5747).

``forge/ci-runner/forge-host-test-packages`` lists them.  CI's machines on this project's
computer carry them on their root disk, built from ``forge/ci-runner/Dockerfile``, and have no
``sudo``; GitHub's runner image lacks some.  So ``ci.yml``'s tools job installs, with ``sudo``,
only the packages of the list its runner lacks, and runs no ``sudo`` when it lacks none.  Here
the step's own text runs as GitHub runs it, beside stand-ins for ``dpkg-query`` and ``sudo``,
and the root disk's build is read for its install of the list.
"""
from __future__ import annotations

import re
from pathlib import Path

from tools.ci import repo_root
from tools.ci.test_ci_workflow import _run_step, _steps

#: The list, one package a line, and a line starting with ``#`` saying why.
LIST = repo_root.REPO / "forge" / "ci-runner" / "forge-host-test-packages"

#: The tools job's step that installs what the runner lacks of it.
STEP = "Install what forge/host's tests build packages with"

#: A name Debian's policy allows a package (its section 5.6.1).
PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")

#: ``dpkg-query``'s stand-in: for ``--show --showformat=${db:Status-Status} NAME`` alone it
#: prints the state the file ``{states}`` gives NAME, a line ``NAME STATE`` each, and for a name
#: it does not give exits 1 as dpkg-query does for a package it knows nothing of.
_DPKG_QUERY = """#!/bin/bash
[[ $# -eq 3 && $1 == --show && $2 == '--showformat=${{db:Status-Status}}' ]] || exit 2
while read -r name state; do
    if [[ ${{name}} == "$3" ]]; then printf '%s' "${{state}}"; exit 0; fi
done < {states}
echo "dpkg-query: no packages found matching $3" >&2
exit 1
"""

#: ``sudo``'s stand-in: it notes each command it is given, a line each, in the file ``{told}``,
#: runs none, and exits ``{status}``.
_SUDO = """#!/bin/bash
printf '%s\\n' "$*" >> {told}
exit {status}
"""


def _listed() -> list[str]:
    """The packages the list names, in its order."""
    return [line for line in LIST.read_text(encoding="utf-8").splitlines()
            if not line.startswith("#")]


def _install(tmp_path: Path, states: dict[str, str],
             sudo_status: int) -> tuple[tuple[int, str], list[str]]:
    """Run the tools job's step in this checkout on a runner whose packages are in ``states``,
    each to its ``dpkg-query`` state, and whose ``sudo`` exits ``sudo_status``: the step's exit
    and standard error, and each command it gave ``sudo``."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (tmp_path / "states").write_text("".join(f"{name} {state}\n"
                                             for name, state in states.items()), encoding="utf-8")
    told = tmp_path / "told"
    for name, text in (("dpkg-query", _DPKG_QUERY.format(states=tmp_path / "states")),
                       ("sudo", _SUDO.format(told=told, status=sudo_status))):
        (stubs / name).write_text(text, encoding="utf-8")
        (stubs / name).chmod(0o755)
    step = _steps("tools")[STEP]
    ran = _run_step(step["run"], {"PATH": f"{stubs}:/usr/bin:/bin"}, cwd=repo_root.REPO)
    return ((ran.returncode, ran.stderr),
            told.read_text(encoding="utf-8").splitlines() if told.exists() else [])


class TestOneListOfForgeHostsPackages:
    """The list, the tools job's step that installs what its runner lacks of it, and the CI
    machines' root disk that carries it all."""

    def test_each_line_is_a_comment_or_one_package_s_name(self):
        """A line is ``#`` and why, or one name Debian allows, so the comments dropped leave the
        names alone, which both readers hand to apt as words."""
        lines = LIST.read_text(encoding="utf-8").splitlines()
        assert _listed()
        for line in lines:
            assert line.startswith("#") or PACKAGE_NAME.fullmatch(line), line

    def test_the_step_runs_as_github_runs_a_bash_step(self):
        """``shell: bash`` is ``bash --noprofile --norc -eo pipefail``, as :func:`_run_step`
        runs it; a step without it gets ``bash -e``."""
        assert _steps("tools")[STEP]["shell"] == "bash"

    def test_a_runner_lacking_some_installs_those_alone_in_the_list_s_order(self, tmp_path):
        """The first and last of the list installed, one known only by its config files, and the
        rest unknown to dpkg: the step installs every one but the first and last, with ``sudo``,
        after reading the archive's index."""
        listed = _listed()
        states = {listed[0]: "installed", listed[1]: "config-files", listed[-1]: "installed"}
        ran, told = _install(tmp_path, states, 0)
        assert ran == (0, "")
        assert told == ["apt-get update -q",
                        "DEBIAN_FRONTEND=noninteractive apt-get install -y -q "
                        "--no-install-recommends " + " ".join(listed[1:-1])]

    def test_a_runner_lacking_none_runs_no_sudo(self, tmp_path):
        """A CI machine here carries the whole list on its root disk and has no ``sudo``: the
        step gives ``sudo``, which would fail, nothing."""
        ran, told = _install(tmp_path, dict.fromkeys(_listed(), "installed"), 1)
        assert (ran, told) == ((0, ""), [])

    def test_the_root_disk_installs_the_whole_list_in_its_one_install(self):
        """``guest-root``'s install takes the list's names, its comments dropped as the step
        drops them, from the build's context, ``forge/ci-runner``."""
        dockerfile = (LIST.parent / "Dockerfile").read_text(encoding="utf-8")
        stage = dockerfile.split("FROM ubuntu AS guest-root\n")[1].split("\nFROM ")[0]
        install = stage.split("\nCOPY ")[0]
        assert f"--mount=type=bind,source={LIST.name},target=/{LIST.name} \\\n" in install
        assert (f"&& grep -v '^#' /{LIST.name} \\\n"
                "    | DEBIAN_FRONTEND=noninteractive xargs apt-get install -y "
                "--no-install-recommends \\\n" in install)
        assert install.count("apt-get install") == 1
        assert (f"grep -v '^#' {LIST.relative_to(repo_root.REPO)})"
                in _steps("tools")[STEP]["run"])
