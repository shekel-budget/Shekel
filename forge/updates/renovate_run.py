"""Whether Renovate's run did its work, as the log it writes says (plan#4379, plan#5073).

Renovate's own exit status cannot say it.  It exits 1 where its token is refused or its account
cannot see the repository, but 0 where Docker Hub is down, so that it stops having proposed
nothing; where a pin cannot be looked up; and where Gitea refuses every branch it pushes (each
measured 2026-12-20, release 45.44.5, on a throwaway Gitea 28.4.0).

So a run passes only where its log holds each of these:

- its record that the repository is finished, with the result ``done``;
- its report, naming the pins it found, none with a warning.  Each warning there is a lookup that
  failed.  The log's own line for one, "Package lookup failures", is written only as a pull
  request's text is made, so the log of a week with none does not hold it;
- in that report, no update that ended in ``error``: its push or its pull request was refused.

What else it warns of fails nothing.  A good run warns once, that GitHub's API limits a caller with
no token (``renovate.yaml`` says why it has none).

``update.sh`` hands it the container's output on stdin, where ``docker-compose.yml`` has Renovate
write one JSON record a line, its report among them.  It prints each record as it comes, as a
line a person can read, what the report holds left out for its size, and any other line as it is.
Exit status: 0 the run did its work; 1 it did not, saying why on stderr.
"""

import json
import sys
from collections.abc import Iterable, Mapping

#: The records read, by their message: the one that says how the repository ended, the report.
FINISHED, REPORT = "Repository finished", "Printing report"
#: The one good end of a repository's run, and the one bad end of an update's.
DONE, ERROR = "done", "error"

_LEVELS = {10: "TRACE", 20: "DEBUG", 30: "INFO", 40: "WARN", 50: "ERROR", 60: "FATAL"}
#: What every record holds that says nothing of the run, and what a line is made of already.
_UNSAID = frozenset({"name", "hostname", "pid", "logContext", "time", "v", "repository",
                     "level", "msg"})


def _record(line: str) -> dict | None:
    """The record ``line`` holds; None where it holds none, as a line Node prints when it fails
    does not."""
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) and {"level", "msg"} <= record.keys() else None


def _said(record: Mapping) -> str:
    """``record`` as a line: its level, its message and what else it says."""
    line = f"{_LEVELS.get(record['level'], record['level'])}: {record['msg']}"
    rest = {name: value for name, value in record.items() if name not in _UNSAID}
    if record["msg"] == REPORT or not rest:
        return line
    return f"{line} {json.dumps(rest, ensure_ascii=False)}"


def _pins(repository: Mapping) -> list[tuple[str, Mapping]]:
    """Each pin the report's ``repository`` holds, with the file it is in."""
    return [(file["packageFile"], pin) for files in repository["packageFiles"].values()
            for file in files for pin in file["deps"]]


def faults(records: Iterable[Mapping]) -> list[str]:
    """Why the run whose log holds ``records`` did not do its work, a sentence each; none where
    it did."""
    ends, reports = [], []
    for record in records:
        if record["msg"] == FINISHED:
            ends.append(record.get("result"))
        elif record["msg"] == REPORT:
            reports.append(record["report"])
    if ends != [DONE]:
        return [f"the repository's run did not end {DONE!r}: "
                f"{', '.join(map(str, ends)) or 'its log does not say it ended'}"]
    if len(reports) != 1:
        return [f"its log holds {len(reports)} reports, not one"]
    held = list(reports[0]["repositories"].values())
    pins = [pin for repository in held for pin in _pins(repository)]
    if not pins:
        return ["it found no pin to look up"]
    return [f"a pin in {file} could not be looked up: {warning['message']}"
            for file, pin in pins for warning in pin.get("warnings", ())] + [
        f"the update on {branch['branchName']} could not be pushed or opened"
        for repository in held for branch in repository["branches"]
        if branch.get("result") == ERROR]


def main() -> int:
    """Print the log on stdin as it comes, then judge it; exit as the module says."""
    records = []
    for line in sys.stdin:
        record = _record(line)
        # Flushed, so what a run cut off by its time limit had said is in the journal.
        print(line.rstrip("\n") if record is None else _said(record), flush=True)
        if record is not None:
            records.append(record)
    found = faults(records)
    for fault in found:
        print(f"renovate: failed: {fault}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
