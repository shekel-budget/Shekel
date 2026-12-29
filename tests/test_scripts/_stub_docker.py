"""A stub ``docker`` that keeps its containers' names and labels, for the cluster's cases and
the image builder's.

The module under test runs it first on ``PATH``, so its cases need no daemon, no image and no
database, and can ask for a daemon that fails in a way a real one cannot be asked to.  Split
out of ``test_private_cluster.py`` by step#4640, when the builder's cases came to need it.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# The id the stub gives the container a start makes.
MADE = "c0ffee"


@dataclass(frozen=True)
class Behaviour:
    """How the stub ``docker`` behaves; each default is a daemon that works.

    ``run`` refuses a name a container already holds, as docker does ("Conflict"), and
    otherwise makes the container ``c0ffee``, keeping its name and its ``--label``, and,
    unless ``socket`` is ``"missing"``, the socket in the directory mounted at ``/sockets``
    as postgres would; ``socket="pinned"`` then takes the write bit off that directory, so
    the socket cannot be unlinked and the directory survives a stop.  Given a ``run_error``,
    ``run`` instead writes those bytes on stderr and exits 125, making nothing.  ``ps``
    lists the ids of the containers whose label is exactly the one its filter names (any
    value, given only the key, as docker's filter does), or exits 1 as an ``unreachable``
    daemon does; ``rm`` removes the containers it is given by id or by name unless
    ``survives``; ``exec`` (the readiness probe, or ``client``'s tool) answers ``ready``,
    once the containers are gone if their postgres ``ends`` (``--rm`` removes one then), and
    given ``-i`` first echoes its stdin and writes on stderr the daemon it was handed
    (``DOCKER_HOST``); ``info`` says the daemon is rootless unless ``rootless`` is False.  The
    command named ``slow`` takes 2 seconds; a ``run`` CLI signalled in that wait exits at once and
    its create lands 0.5 s later, as the daemon finishes a create its CLI abandoned (the
    delta review of bb2f1492a's MEDIUM-A).
    """

    run_error: bytes = b""
    ready: bool = True
    ends: bool = False
    socket: str = "made"
    survives: bool = False
    unreachable: bool = False
    slow: str = ""
    rootless: bool = True


WORKS = Behaviour()


@dataclass(frozen=True)
class Stub:
    """A case's stub ``docker``: it lives in ``bin``, records each command it is given in
    ``docker-calls``, and holds each container as a file in ``containers`` named by its id,
    holding its name and its label."""

    home: Path

    @property
    def binaries(self) -> Path:
        """The directory the stub is put first on ``PATH`` from."""
        return self.home / "bin"

    @property
    def containers(self) -> Path:
        """The directory holding one file per container the stub's daemon holds."""
        return self.home / "containers"

    @property
    def made(self) -> Path:
        """The file that stands for the container a start makes, while it exists."""
        return self.containers / MADE

    def hold(self, container: str, name: str, label: str = "") -> Path:
        """Give the daemon a container no start of this case made; its file."""
        held = self.containers / container
        held.write_text(f"{name}\n{label}", encoding="utf-8")
        return held

    def calls(self) -> list[str]:
        """Every command the stub was given, in order; none if it was never run."""
        recorded = self.home / "docker-calls"
        if not recorded.exists():
            return []
        return recorded.read_text(encoding="utf-8", errors="surrogateescape").splitlines()

    def write(self, behaviour: Behaviour) -> None:
        """Write the stub ``docker``, behaving as ``behaviour`` says."""
        self.binaries.mkdir()
        self.containers.mkdir()
        bind = ("        listener.bind(os.path.join(host, '.s.PGSQL.5432'))"
                if behaviour.socket != "missing" else "        pass")
        recorded = self.home / "docker-calls"
        (self.binaries / "docker").write_text(
            "#!/usr/bin/env python3\n"
            "import os, signal, socket, sys, time\n"
            "args = sys.argv[1:]\n"
            # surrogateescape: a socket path may hold a byte that is not UTF-8.
            f"open({str(recorded)!r}, 'a', encoding='utf-8', errors='surrogateescape')"
            ".write(' '.join(args) + chr(10))\n"
            "cmd = args[0] if args else ''\n"
            f"box = {str(self.containers)!r}\n"
            "def option(flag):\n"
            "    return args[args.index(flag) + 1]\n"
            "def held():\n"
            "    return {c: open(os.path.join(box, c)).read().split(chr(10))\n"
            "            for c in os.listdir(box)}\n"
            "def create():\n"
            f"    open(os.path.join(box, {MADE!r}), 'w').write(\n"
            "        option('--name') + chr(10) + option('--label'))\n"
            "    for mount in [args[i + 1] for i, a in enumerate(args) if a == '-v']:\n"
            "        host, _, at = mount.rpartition(':')\n"
            "        if at != '/sockets':\n"
            "            continue\n"
            "        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
            # Bound and deliberately NOT unlinked: the file must outlive the stub.
            f"{bind}\n"
            f"        if {behaviour.socket == 'pinned'!r}:\n"
            "            os.chmod(host, 0o555)\n"
            "def abandoned(signum, _frame):\n"
            "    if os.fork() == 0:\n"
            # The daemon's side holds none of the CLI's pipes, so the caller is not kept
            # waiting for it.
            "        os.close(1)\n"
            "        os.close(2)\n"
            "        time.sleep(0.5)\n"
            "        create()\n"
            "        os._exit(0)\n"
            "    sys.exit(128 + signum)\n"
            f"if cmd == {behaviour.slow!r}:\n"
            "    if cmd == 'run':\n"
            "        signal.signal(signal.SIGINT, abandoned)\n"
            "        signal.signal(signal.SIGTERM, abandoned)\n"
            "    time.sleep(2)\n"
            "if cmd == 'run':\n"
            f"    if {behaviour.run_error!r}:\n"
            f"        sys.stderr.buffer.write({behaviour.run_error!r})\n"
            "        sys.exit(125)\n"
            "    if any(n == option('--name') for n, _ in held().values()):\n"
            "        print('Conflict. The container name is already in use', file=sys.stderr)\n"
            "        sys.exit(125)\n"
            "    create()\n"
            f"    print({MADE!r})\n"
            # ``rm`` takes an id or a name, as docker does.
            "elif cmd == 'rm':\n"
            "    for c, (name, _) in held().items():\n"
            f"        if (c in args[2:] or name in args[2:]) and not {behaviour.survives!r}:\n"
            "            os.remove(os.path.join(box, c))\n"
            "elif cmd == 'ps':\n"
            f"    if {behaviour.unreachable!r}:\n"
            "        print('Cannot connect to the Docker daemon', file=sys.stderr)\n"
            "        sys.exit(1)\n"
            # A filter naming only the label's key lists every value, as docker's does.
            "    wanted = option('--filter').split('=', 1)[1]\n"
            "    for c, (_, label) in held().items():\n"
            "        if wanted in (label, label.split('=', 1)[0]):\n"
            "            print(c)\n"
            "elif cmd == 'exec':\n"
            f"    if {behaviour.ends!r}:\n"
            "        for c in held():\n"
            "            os.remove(os.path.join(box, c))\n"
            "    if '-i' in args:\n"
            "        sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
            "        sys.stderr.write(os.environ.get('DOCKER_HOST', ''))\n"
            f"    sys.exit(0 if {behaviour.ready!r} else 1)\n"
            "elif cmd == 'info':\n"
            f"    print({'[name=rootless]' if behaviour.rootless else '[name=seccomp]'!r})\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        (self.binaries / "docker").chmod(0o755)
