"""The stand-in for the publishers, and a filler over it, for the tests that fill a store."""

import os
import socket
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from publishers import FILLER_SITES
from server import InputsServer
from stand_in import ELSEWHERE, Filling, Publishers, Site
from store import Store

# Runs the filler's command with no sandbox, since CI's machines may refuse one, its programs the
# image's where it has them, and tells it that it was asked for.  The image's own apt and the real
# sandbox were tried by hand.
STUB_BWRAP = """#!/bin/bash
set -eu
[[ " $* " == *" --unshare-all "*" --clearenv "* ]]
settings=()
while [[ $1 != -- ]]; do
    case $1 in
        --bind) root=$2 ;;
        --setenv) settings+=("$2=$3") ;;
    esac
    shift
done
shift
exec env -i "${settings[@]}" PATH="${root}/usr/bin:${PATH}" SANDBOXED=1 "$@"
"""

@pytest.fixture(name="site")
def _site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    """The stand-in, as the one way the filler's program and git reach any site."""
    names = ",".join(f"DNS:{name}" for name in sorted(FILLER_SITES | {ELSEWHERE}))
    pem = tmp_path / "site.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-noenc", "-subj", "/CN=site", "-addext",
                    f"subjectAltName={names}", "-keyout", pem, "-out", tmp_path / "site.crt"],
                   check=True, capture_output=True)
    with pem.open("a", encoding="utf-8") as both:
        both.write((tmp_path / "site.crt").read_text(encoding="utf-8"))
    monkeypatch.setattr("server.TLS_PUBLISHERS", FILLER_SITES | {ELSEWHERE})
    monkeypatch.setattr("server._WAIT_SECONDS", 0)
    monkeypatch.setattr("web._PAUSE_SECONDS", 0)
    repositories = tmp_path / "publishers"
    (repositories / "maps").mkdir(parents=True)
    listening = socket.create_server(("127.0.0.1", 0))
    server = InputsServer(listening, Store(repositories), pem)
    server.RequestHandlerClass = Publishers
    thread = threading.Thread(target=server.serve_forever, args=[0.01])
    thread.start()
    # A job machine names its own proxy in both spellings, and urllib and git take the lower-case
    # one first, so the stand-in is named in both.
    for spelled in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(spelled, f"http://127.0.0.1:{listening.getsockname()[1]}")
    for spelled in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(spelled, raising=False)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "site.crt"))
    monkeypatch.setenv("GIT_SSL_CAINFO", str(tmp_path / "site.crt"))
    bwrap = tmp_path / "bin" / "bwrap"
    bwrap.parent.mkdir()
    bwrap.write_text(STUB_BWRAP, encoding="utf-8")
    bwrap.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bwrap.parent}:{os.environ['PATH']}")
    yield Site(server, repositories)
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.fixture(name="filling")
def _filling(tmp_path: Path, site: Site) -> Filling:
    """A filler that has made no pass yet."""
    return Filling(tmp_path, site)
