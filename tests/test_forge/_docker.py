"""A stand-in for ``docker``, for the tests of the forge's programs (``_installed.py`` puts it
first on ``PATH``): ``_docker.py WORLD WORD...``, WORLD the folder it keeps its containers in.

It answers what the programs ask of docker and of docker compose, as each was measured to answer on
a throwaway forge (2026-12-23), and refuses any other command, so a program that asks for more
fails its test. WORLD holds:

- ``containers.json``: each container by id, with its project, service, image, set and state;
- ``volume``: what the live database's volume holds, a dump's text; absent when there is no volume;
- ``calls``: each command it was given, a line each;
- ``faults.json``: what is to go wrong, by the name ``_fault`` is asked for;
- ``hung``: made when a command a fault has hang begins to.
"""
from __future__ import annotations

import collections
import json
import pathlib
import re
import subprocess
import sys
import time

import yaml

#: A line in Gitea's settings by which this Gitea does not come up.
BROKEN = "; this Gitea will not start\n"
#: What a dump is, whole; one cut short is no such text.
_DUMP = re.compile(r"the dump( of [a-z ]+\.)?")
_LOAD = ["pg_restore", "-U", "gitea", "-d", "gitea", "--exit-on-error", "--single-transaction"]
_READ = ["--exit-on-error", "--file=/dev/null"]
_UP = ["up", "--detach", "--wait", "--wait-timeout", "180", "--pull", "never", "--remove-orphans"]
_LABEL = '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'
_OURS = ["--filter", "label=com.docker.compose.project=gitea"]
_CREATED = [*_OURS, "--filter", "status=created"]
_SERVICE = "label=com.docker.compose.service="


def _named(held: dict[str, dict], name: str) -> dict:
    """The live forge's container called ``name``, without which docker does nothing."""
    for one in held.values():
        if one["name"] == name:
            return one
    sys.exit(f"Error response from daemon: No such container: {name}")


class Docker:
    """The containers kept in the folder ``world``, and what docker is asked of them."""

    def __init__(self, world: pathlib.Path):
        """The ones ``world`` holds."""
        self.world = world

    def containers(self) -> dict[str, dict]:
        """The containers there are, by id. One told to stop is running until its time is up."""
        held = json.loads((self.world / "containers.json").read_text(encoding="utf-8"))
        for one in held.values():
            if one["state"] == "stopping" and time.time() >= one["until"]:
                one["state"] = "exited"
        return held

    def keep(self, held: dict[str, dict]) -> None:
        """Have ``held`` be the containers there are, in one rename: a test reads them while a
        command runs, and must find them whole."""
        partial = self.world / "containers.json.partial"
        partial.write_text(json.dumps(held), encoding="utf-8")
        partial.replace(self.world / "containers.json")

    def _fault(self, name: str) -> object:
        """What is to go wrong with ``name``, None when nothing is. One that hangs does so once."""
        path = self.world / "faults.json"
        faults = json.loads(path.read_text(encoding="utf-8"))
        fault = faults.get(name)
        if fault == "hang":
            del faults[name]
            path.write_text(json.dumps(faults), encoding="utf-8")
            (self.world / "hung").touch()
            time.sleep(60)
        return fault

    @staticmethod
    def _dump() -> str:
        """The dump on standard input, which ``pg_restore`` reads to its end or fails."""
        dump = sys.stdin.read()
        if not _DUMP.fullmatch(dump):
            sys.exit("pg_restore: error: could not read from input file: end of file")
        return dump

    def _compose(self, files: list[str], does: list[str]) -> None:
        """``docker compose`` with ``files`` and the words ``does``."""
        folder = pathlib.Path(files[0]).parent
        base, layer = (yaml.safe_load(pathlib.Path(file).read_text(encoding="utf-8"))
                       for file in files)
        services = base["services"]
        ours = {key: one for key, one in self.containers().items()
                if one["project"] == layer["name"]}
        answers = {
            ("config", "--images"): [service["image"] for service in services.values()],
            ("config", "--format", "json"): [json.dumps(base)],
            ("ps", "--all", "--quiet", "--orphans=false"): [
                key for key, one in ours.items() if one["service"] in services],
            ("ps", "--format", "{{.Name}}", "gitea"): [one["name"] for one in ours.values()
                                                       if one["service"] == "gitea"],
        }
        if tuple(does) in answers:
            print("\n".join(answers[tuple(does)]))
        elif does[:len(_UP)] == _UP:
            self._up(folder, services, layer, does[len(_UP):])
        elif does == ["pull", "--quiet", "--policy", "missing"]:
            if self._fault("pull") == "fails":
                sys.exit("failed to resolve reference")
        elif layer["name"] == "gitea-restore-check":
            self._throwaway(does)
        elif does[:3] == ["rm", "--stop", "--force"]:
            self._fault(f"rm {does[3]}")
            self.keep({key: one for key, one in self.containers().items()
                       if (one["project"], one["service"]) != ("gitea", does[3])})
        elif does == ["exec", "-T", "db", *_LOAD]:
            self._load()
        else:
            sys.exit(f"docker compose {does}: not expected")

    def _load(self) -> None:
        """Load the dump on standard input into the live database, which must be up and empty, with
        no Gitea beside it."""
        dump = self._dump()
        if self._fault("load") == "fails":
            sys.exit("pg_restore: error: could not execute query: No space left on device")
        assert [one["state"] for one in self.containers().values()] == ["healthy"], "not alone"
        assert (self.world / "volume").read_text(encoding="utf-8") == "", "it is not empty"
        (self.world / "volume").write_text(dump, encoding="utf-8")

    def _volume(self, does: list[str]) -> None:
        """``docker volume``, of the live database's."""
        volume = self.world / "volume"
        self._fault(f"volume {does[0]}")
        if does == ["rm", "--force", "gitea-pgdata"]:
            assert "db" not in [one["service"] for one in self.containers().values()], "in use"
            volume.unlink(missing_ok=True)
        elif does == ["create", "gitea-pgdata"]:
            volume.touch()
        else:
            sys.exit(f"docker volume {does}: not expected")

    def _start(self, names: list[str]) -> None:
        """``docker start``: each container as it stands."""
        held = self.containers()
        for name in names:
            _named(held, name)["state"] = "healthy"
        self.keep(held)

    def _throwaway(self, does: list[str]) -> None:
        """What a throwaway forge alone is asked."""
        if does == ["down", "--volumes", "--remove-orphans", "--timeout", "0"]:
            self.keep({key: one for key, one in self.containers().items()
                       if one["project"] == "gitea"})
        elif does[:3] == ["exec", "-T", "db"]:
            assert does[3:] == _LOAD, does
            self._dump()
        elif does[:3] == ["exec", "-T", "gitea"]:
            assert does[3:7] == ["gitea", "admin", "user", "generate-access-token"], does
            print("a-token")
        elif does == ["logs", "--tail", "20", "gitea"]:
            print("gitea says why")
        else:
            sys.exit(f"docker compose {does}, on the throwaway: not expected")

    def _up(self, folder: pathlib.Path, services: dict, layer: dict, words: list[str]) -> None:
        """``up`` of the services ``words`` name, or of all. A container is made again when the set
        it was made from is another and its service mounts a part of the set, as compose makes
        Gitea's and not the database's, or pins another image; one that is stopped is started, and
        one that is still stopping is left as it is. One never started stops it beside the one it
        was to replace, and not alone. While another program holds the port one publishes, that one
        is made and not started. A container of a service the set has not is removed, and one of a
        service ``words`` does not name stays."""
        held = {key: one for key, one in self.containers().items()
                if one["project"] != layer["name"] or one["service"] in services}
        anew = not words and "gitea" not in [one["name"] for one in held.values()]
        if "fails" in (self._fault("up"), self._fault(" ".join(["up", layer["name"], *words])),
                       anew and self._fault("make gitea")):
            sys.exit("container gitea is unhealthy")
        count = collections.Counter((one["project"], one["service"]) for one in held.values())
        if any(one["state"] == "created" and count[one["project"], one["service"]] > 1
               for one in held.values()):
            sys.exit("container has no healthcheck configured")
        port_held = self._fault("port") == "held"
        for name in words or list(services):
            its = layer["services"].get(name, {})
            now = next((key for key, one in held.items()
                        if (one["project"], one["service"]) == (layer["name"], name)), None)
            mounts = any(volume.startswith("./") for volume in services[name].get("volumes", []))
            if (now is None or (mounts and held[now]["set"] != str(folder))
                    or held[now]["image"] != services[name]["image"]):
                held.pop(now, None)
                now = f"{name}-{time.time_ns()}"
                held[now] = {"project": layer["name"], "service": name, "set": str(folder),
                             "image": services[name]["image"], "state": "created",
                             "name": its.get("container_name", f"{layer['name']}-{name}-1")}
            broken = mounts and BROKEN in (folder / "config/app.ini").read_text(encoding="utf-8")
            if port_held and "ports" in its and held[now]["state"] != "healthy":
                self.keep(held)
                sys.exit("Error response from daemon: failed to set up container networking")
            if held[now]["state"] != "stopping":
                held[now]["state"] = "restarting" if broken else "healthy"
        self.keep(held)
        if any(one["state"] == "restarting" for one in held.values()):
            sys.exit("container gitea is unhealthy")

    def _stop(self, name: str) -> None:
        """``docker stop``: the container stops in its time, whoever waits for it."""
        held = self.containers()
        one = _named(held, name)
        if one["state"] == "exited":
            return
        if one["state"] != "stopping":
            one.update(state="stopping", until=time.time() + float(self._fault("stop takes") or 0),
                       exit=self._fault("stop exits") or 0)
            self.keep(held)
        time.sleep(max(0.0, one["until"] - time.time()))

    def _inspect(self, asked: str, names: list[str]) -> None:
        """``docker container inspect --format``. A bare ``docker inspect`` is refused: of a name
        with no container it answers about the network of that name."""
        held = self.containers()
        if asked == "{{.Config.Image}}":
            print("\n".join(held[key]["image"] for key in names))
            return
        one = _named(held, names[0])
        print({"{{.State.ExitCode}}": one.get("exit", 0), _LABEL: one["set"]}[asked])

    def _ps(self, asked: list[str]) -> None:
        """``docker ps``: the live forge's containers never started, or those of one service, the
        running ones or with ``--all`` each."""
        ours = {key: one for key, one in self.containers().items() if one["project"] == "gitea"}
        if asked == ["--all", "--quiet", *_CREATED]:
            found = [key for key, one in ours.items() if one["state"] == "created"]
        else:
            *words, label = asked
            every = "--all" in words
            assert words == [
                "--quiet", "--no-trunc", *["--all"] * every, *_OURS, "--filter"], asked
            assert label.startswith(_SERVICE), asked
            found = [key for key, one in ours.items() if one["service"] == label[len(_SERVICE):]
                     and (every or one["state"] not in ("exited", "created"))]
        print("\n".join(found))

    def _run(self, words: list[str]) -> None:
        """``docker run``, in a container that can write nothing and has no network, of
        ``pg_restore`` reading a dump to its end, or of ``repositories.sh``, with this host's git,
        on the folder it is given, which must be mounted read-only."""
        for needed in ("--rm", "--read-only"):
            assert needed in words, words
        given = dict(zip(words, words[1:]))
        reads = given["--entrypoint"] == "pg_restore"
        assert [given[flag] for flag in ("--network", "--user", "--pull")] == [
            "none", "postgres" if reads else "1100:1100", "never"]
        if reads:
            assert words[-2:] == _READ and "--interactive" in words, words
            self._dump()
            if self._fault("read") == "fails":
                sys.exit("pg_restore: error: unsupported version in file header")
            return
        mounts = {volume.split(":")[1]: volume.split(":")[0]
                  for flag, volume in zip(words, words[1:])
                  if flag == "--volume" and volume.endswith(":ro")}
        script, does, data = words[-3:]
        if self._fault("refs") == "none":
            return
        done = subprocess.run(["bash", mounts[script], does, mounts[data]], check=False)
        sys.exit(done.returncode)

    def main(self, asked: list[str]) -> None:
        """Answer ``docker`` with the words ``asked``."""
        with (self.world / "calls").open("a", encoding="utf-8") as calls:
            calls.write(" ".join(asked) + "\n")
        if asked[:2] == ["compose", "--file"] and asked[3] == "--file":
            self._compose([asked[2], asked[4]], asked[5:])
        elif asked[:3] == ["container", "inspect", "--format"]:
            self._inspect(asked[3], asked[4:])
        elif asked[0] == "stop":
            self._stop(asked[1])
        elif asked[0] == "start":
            self._start(asked[1:])
        elif asked[0] == "volume":
            self._volume(asked[1:])
        elif asked[0] == "ps":
            self._ps(asked[1:])
        elif asked[:3] == ["exec", "gitea-db", "pg_dump"]:
            assert _named(self.containers(), "gitea")["state"] == "exited", "Gitea is running"
            if self._fault("dump") == "fails":
                sys.exit("pg_dump: error: the server closed the connection")
            print((self.world / "volume").read_text(encoding="utf-8"), end="")
        elif asked[0] == "run":
            self._run(asked[1:])
        elif asked[0] == "rm":
            self.keep({key: one for key, one in self.containers().items()
                       if key not in asked[1:]})
        else:
            sys.exit(f"docker {asked}: not expected")


if __name__ == "__main__":
    Docker(pathlib.Path(sys.argv[1])).main(sys.argv[2:])
