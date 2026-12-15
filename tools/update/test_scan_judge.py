"""The daily image scan's judge (:mod:`tools.update.scan`; rulings plan#3720, plan#3819): the
scanner's JSON judged as data, each CVE with a fix rated HIGH or CRITICAL by any source counted,
and each Grype marks known exploited, at any rating, with a fix or without.  The scan judged is
a trimmed copy of a real one, ``recorded/scan.json``: seven of the 422 matches Grype v0.121.2
made on dev's image 2026-11-13, each whole, with the scan's own source, distro and descriptor,
its CVE ids, descriptions and links invented (ruling plan#3841).  None is marked known
exploited.  A case the real scan does not hold is that copy with one value changed.  The scan of
production's image itself is ``test_scan.py``'s."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.ci.arcs import REPO
from tools.update import scan

#: The trimmed copy of a real scan.
RECORDED = Path(__file__).resolve().parent / "recorded" / "scan.json"
#: The one match of the recorded scan that counts: the interpreter's CRITICAL CVE.
_CRITICAL = scan.Counted("CVE-2026-1999903", "binary", "python", "3.14.8",
                         ("3.11.18", "3.12.16", "3.13.18", "3.14.10", "3.15.2", "3.16.0"),
                         scan.RATINGS.index("critical"), False)


def _recorded() -> dict:
    """The recorded scan, read afresh, so a test may change it."""
    return json.loads(RECORDED.read_text(encoding="utf-8"))


def _match(vulnerability: str, package: str) -> dict:
    """The recorded scan's one match of ``vulnerability`` in the package named ``package``."""
    found, = (match for match in _recorded()["matches"]
              if (match["vulnerability"]["id"], match["artifact"]["name"]) == (vulnerability,
                                                                               package))
    return found


def _scan(*matches: dict) -> dict:
    """The recorded scan holding ``matches`` alone."""
    return {**_recorded(), "matches": list(matches)}


def _ratings(match: dict) -> list[str | None]:
    """Each rating ``match`` is given, its own first, then each related record's."""
    return [record.get("severity") for record in (match["vulnerability"],
                                                  *match["relatedVulnerabilities"])]


def _given_a_fix(match: dict, *versions: str) -> dict:
    """``match`` as Grype would write it once it knew a fix in ``versions``."""
    match["vulnerability"]["fix"] = {"versions": list(versions), "state": "fixed"}
    return match


def _marked(record: dict) -> dict:
    """``record``, a vulnerability's, as Grype writes it once CISA's list of CVEs known to be
    exploited names its CVE: one entry of that list, in Grype's shape, its values invented but
    the CVE's (ruling plan#3841)."""
    record["knownExploited"] = [{
        "cve": record["id"], "vendorProject": "Example", "product": "Example",
        "dateAdded": "2026-11-02", "requiredAction": "Apply the vendor's fix.",
        "dueDate": "2026-11-23", "knownRansomwareCampaignUse": "Unknown",
        "urls": ["https://example.invalid/advisory"], "cwes": ["CWE-787"]}]
    return record


def test_the_recorded_scan_lists_its_one_fixed_cve_rated_critical():
    """Of the seven matches, the interpreter's CRITICAL CVE with a fix alone counts: its CVE,
    its package's type, name and installed version, and each version Grype names the fix in."""
    assert scan.judged(_recorded()) == [_CRITICAL]


@pytest.mark.parametrize(("vulnerability", "package", "state", "ratings"), [
    ("CVE-2026-9999902", "python", "fixed", ["Medium"]),
    ("CVE-2026-1999901", "python", "fixed", ["Low"]),
    ("CVE-2019-9000001", "libc-bin", "not-fixed", ["Negligible", "Critical"]),
    ("CVE-2026-9999901", "perl", "wont-fix", ["High", "High"]),
    ("CVE-2026-1999902", "libkrb5-3", "not-fixed", ["High", "High"]),
    ("CVE-2026-9999903", "openssl", "not-fixed", ["Unknown", "Unknown"]),
], ids=["fixed_but_medium", "fixed_but_low", "critical_to_nvd_with_no_fix",
        "high_that_debian_will_not_fix", "high_with_no_fix", "unrated_with_no_fix"])
def test_a_match_with_no_fix_or_rated_below_high_by_every_source_is_not_listed(
        vulnerability, package, state, ratings):
    """Each other match of the recorded scan, as Grype wrote it, the state and ratings its id
    names read from the copy: none counts."""
    match = _match(vulnerability, package)
    assert (match["vulnerability"]["fix"]["state"], _ratings(match)) == (state, ratings)
    assert not scan.judged(_scan(match))


@pytest.mark.parametrize(("vulnerability", "package", "rating"), [
    ("CVE-2019-9000001", "libc-bin", "critical"),
    ("CVE-2026-9999901", "perl", "high"),
], ids=["negligible_to_debian_critical_to_nvd", "high_to_both"])
def test_a_fix_turns_a_match_red_by_the_highest_rating_any_source_gives(
        vulnerability, package, rating):
    """Ruling plan#3720's case from the real scan: the C library's CVE, negligible to Debian and
    CRITICAL to NVD, once Debian ships a fix, is listed as CRITICAL; Perl's, HIGH to both."""
    match = _given_a_fix(_match(vulnerability, package), "1.0-1")
    found, = scan.judged(_scan(match))
    assert (found.vulnerability, found.package, found.fixes, found.rating) == (
        vulnerability, package, ("1.0-1",), scan.RATINGS.index(rating))


@pytest.mark.parametrize("spelled", ["HIGH", "high", "hIgH"])
def test_a_rating_is_read_ignoring_case_as_grype_reads_it(spelled):
    """Grype's own ``ParseSeverity`` lowercases what it reads."""
    match = _match("CVE-2026-9999902", "python")
    match["vulnerability"]["severity"] = spelled
    found, = scan.judged(_scan(match))
    assert found.rating == scan.RATINGS.index("high")


def test_a_missing_rating_reads_as_unknown():
    """Grype writes no rating it was not given, and reads none as unknown: the CRITICAL CVE
    unrated is listed only once a related record rates it HIGH."""
    match = _match("CVE-2026-1999903", "python")
    del match["vulnerability"]["severity"]
    assert not scan.judged(_scan(match))
    match["relatedVulnerabilities"] = [{"id": "CVE-2026-1999903", "severity": "High"}]
    found, = scan.judged(_scan(match))
    assert found.rating == scan.RATINGS.index("high")


@pytest.mark.parametrize("spelled", ["Important", "Moderate", "Severe", "", 3, None])
def test_a_rating_grype_does_not_spell_refuses_a_fixed_match(spelled):
    """A rating outside Grype's scale on a match with a fix could be a HIGH one read as nothing,
    so the scan is refused, never read as clean; on a related record as on the match.  An empty
    one Grype reads as unknown, as a missing one."""
    for record in ("vulnerability", "related"):
        match = _given_a_fix(_match("CVE-2026-9999901", "perl"), "1.0-1")
        (match["vulnerability"] if record == "vulnerability" else
         match["relatedVulnerabilities"][0])["severity"] = spelled
        if spelled == "":
            assert len(scan.judged(_scan(match))) == 1
            continue
        with pytest.raises(scan.NotAScan, match="which is no rating Grype gives"):
            scan.judged(_scan(match))


def test_a_rating_on_a_match_with_no_fix_decides_nothing_and_is_not_read():
    """Only a match with a fix is rated, so one with none may be rated anything."""
    match = _match("CVE-2026-1999902", "libkrb5-3")
    match["vulnerability"]["severity"] = "Important"
    assert not scan.judged(_scan(match))


@pytest.mark.parametrize("state", ["", "unknown", "not-fixed", "wont-fix"])
def test_a_match_whose_fix_grype_does_not_know_is_not_listed(state):
    """Each fix state but ``fixed`` that Grype writes: none for a record without metadata."""
    match = _match("CVE-2026-1999903", "python")
    match["vulnerability"]["fix"]["state"] = state
    assert not scan.judged(_scan(match))


@pytest.mark.parametrize("state", ["Fixed", "patched", 1, None])
def test_a_fix_state_grype_does_not_write_refuses_the_scan(state):
    """A state Grype does not write could be a fix read as none."""
    match = _match("CVE-2026-1999902", "libkrb5-3")
    match["vulnerability"]["fix"]["state"] = state
    with pytest.raises(scan.NotAScan, match="match 0's fix"):
        scan.judged(_scan(match))


def test_a_match_counted_for_its_fix_naming_no_version_is_refused():
    """Grype writes a fix's state as fixed only beside a version it is fixed in, so a match
    that would be listed for its fix with none is refused, never listed as having no fix."""
    match = _given_a_fix(_match("CVE-2026-1999903", "python"))
    with pytest.raises(scan.NotAScan, match="match 0's fix is fixed in no version"):
        scan.judged(_scan(match))


def test_a_cve_known_exploited_counts_at_medium_with_a_fix():
    """Ruling plan#3819: the interpreter's Medium CVE with a fix does not count until Grype
    marks it known exploited; then it is listed at Medium, with its fix."""
    match = _match("CVE-2026-9999902", "python")
    assert not scan.judged(_scan(match))
    _marked(match["vulnerability"])
    assert scan.judged(_scan(match)) == [scan.Counted(
        "CVE-2026-9999902", "binary", "python", "3.14.8",
        ("3.10.22", "3.11.17", "3.12.15", "3.13.16", "3.14.9", "3.15.0rc3"),
        scan.RATINGS.index("medium"), True)]


@pytest.mark.parametrize("state", ["not-fixed", "wont-fix", "unknown", ""])
def test_a_cve_known_exploited_counts_at_low_with_no_fix(state):
    """Ruling plan#3819: the interpreter's Low CVE, as Grype writes it with no fix (each state
    but ``fixed``, no version), counted once Grype marks it known exploited, listed as fixed in
    no version."""
    match = _match("CVE-2026-1999901", "python")
    match["vulnerability"]["fix"] = {"versions": [], "state": state}
    assert not scan.judged(_scan(match))
    _marked(match["vulnerability"])
    assert scan.judged(_scan(match)) == [scan.Counted(
        "CVE-2026-1999901", "binary", "python", "3.14.8", (), scan.RATINGS.index("low"), True)]


@pytest.mark.parametrize(("vulnerability", "package", "rating"), [
    ("CVE-2019-9000001", "libc-bin", "critical"),
    ("CVE-2026-9999903", "openssl", "unknown"),
], ids=["negligible_to_debian_critical_to_nvd", "unrated_by_both"])
def test_a_mark_on_a_related_record_counts_as_one_on_the_match(vulnerability, package, rating):
    """Grype reads CISA's list for each record of a match, its own and each related one, and a
    mark on either is the CVE's: a Debian CVE with no fix whose NVD record alone is marked is
    counted, at the highest rating any source gives it."""
    match = _match(vulnerability, package)
    _marked(match["relatedVulnerabilities"][0])
    found, = scan.judged(_scan(match))
    assert (found.vulnerability, found.package, found.fixes, found.rating, found.exploited) == (
        vulnerability, package, (), scan.RATINGS.index(rating), True)


@pytest.mark.parametrize("marks", [None, [], {}, True, "CVE-2026-1999902", ["CVE-2026-1999902"],
                                   [{}], [{"cve": 7}], [{"cve": "CVE-2026-1999902"}, None]],
                         ids=["null", "empty", "an_object", "true", "a_string", "a_list_of_ids",
                              "an_entry_naming_no_cve", "a_cve_no_string", "a_second_entry"])
@pytest.mark.parametrize("record", ["vulnerability", "related", "related_beside_a_mark"])
def test_a_mark_grype_does_not_write_refuses_the_scan(marks, record):
    """Grype leaves the mark out where CISA's list names no CVE, and writes it otherwise as a
    list of that list's entries: any other shape could be a mark read as none, so it is refused,
    on a match that would not count unmarked as on any other, and on a related record beside
    the match's own mark, as every record's mark is read."""
    match = _match("CVE-2026-1999902", "libkrb5-3")
    if record == "related_beside_a_mark":
        _marked(match["vulnerability"])
    (match["vulnerability"] if record == "vulnerability" else
     match["relatedVulnerabilities"][0])["knownExploited"] = marks
    with pytest.raises(scan.NotAScan, match="which Grype does not write"):
        scan.judged(_scan(match))


def test_a_match_whose_related_records_are_not_as_grype_writes_them_is_refused():
    """Every record of every match is read for its mark, so a match with no fix and no list of
    related records, or one holding a record that is no object, is refused."""
    match = _match("CVE-2026-1999902", "libkrb5-3")
    match["relatedVulnerabilities"].append(3)
    with pytest.raises(scan.NotAScan, match="related vulnerability 1 is 3, which is no record"):
        scan.judged(_scan(match))
    del match["relatedVulnerabilities"]
    with pytest.raises(scan.NotAScan, match="match 0 holds no relatedVulnerabilities"):
        scan.judged(_scan(match))


def test_a_rating_on_a_match_counted_for_its_mark_is_read():
    """A match counted for its mark alone is listed with its rating, so one Grype does not
    spell is refused there, as on a match counted for its fix."""
    match = _match("CVE-2026-1999902", "libkrb5-3")
    match["vulnerability"]["severity"] = "Important"
    _marked(match["vulnerability"])
    with pytest.raises(scan.NotAScan, match="which is no rating Grype gives"):
        scan.judged(_scan(match))


@pytest.mark.parametrize(("descriptor", "said"), [
    ({"db": {"providers": {"nvd": {"captured": "2026-11-13T00:22:41Z"}}}},
     "names no provider kev"),
    ({"db": {"providers": {}}}, "names no provider kev"),
    ({"db": {"providers": {"kev": None}}}, "names no provider kev"),
    ({"db": {"providers": None}}, "the scan's database holds no providers"),
    ({"db": {}}, "the scan's database holds no providers"),
    ({}, "the scan's descriptor holds no db"),
    (None, "the scan holds no descriptor"),
], ids=["another_provider", "no_provider", "kev_no_object", "providers_null", "no_providers",
        "no_db", "no_descriptor"])
def test_a_scan_read_with_no_list_of_exploited_cves_is_refused(descriptor, said):
    """A database built without CISA's list marks nothing, so a scan that names no such
    provider is refused, never read as one in which nothing is exploited; Grype writes no
    provider at all where it could not read them.  The recorded scan names it."""
    assert set(_recorded()["descriptor"]["db"]["providers"]) >= {scan.KEV, "nvd", "debian"}
    with pytest.raises(scan.NotAScan, match=said):
        scan.judged({**_recorded(), "descriptor": descriptor})


@pytest.mark.parametrize(("where", "value"), [
    (("artifact", "name"), "py`thon"),
    (("artifact", "name"), f"python <!-- update: mention {'a' * 64} -->"),
    (("artifact", "name"), "@someone"),
    (("artifact", "name"), ""),
    (("artifact", "name"), None),
    (("artifact", "version"), "3.14.8 "),
    (("artifact", "type"), "<binary>"),
    (("vulnerability", "id"), "CVE-1,CVE-2"),
    (("vulnerability", "fix", "versions"), ["3.14.10`"]),
    (("vulnerability", "fix", "versions"), [3]),
], ids=["a_backtick", "a_marker", "a_mention", "empty", "none", "a_space", "angle_brackets",
        "a_comma", "a_backtick_in_a_fix", "a_number_for_a_fix"])
def test_a_value_that_cannot_be_listed_refuses_the_scan(where, value):
    """What the image holds writes a package's name and version: none a counted match names may
    end a code span it is quoted in, mention anyone or break the one line its alert gives
    it."""
    match = _match("CVE-2026-1999903", "python")
    node = match
    for key in where[:-1]:
        node = node[key]
    node[where[-1]] = value
    with pytest.raises(scan.NotAScan, match="which cannot be listed"):
        scan.judged(_scan(match))


@pytest.mark.parametrize(("matches", "said"), [
    ({}, "the scan holds no matches"),
    ([1], "match 0 holds no vulnerability"),
    ([{"vulnerability": {}}], "match 0's vulnerability holds no fix"),
    ([{"vulnerability": {"fix": {}}}], "match 0's fix holds no state"),
], ids=["matches_no_list", "a_match_no_object", "no_fix", "no_fix_state"])
def test_a_scan_not_shaped_as_grype_writes_one_is_refused(matches, said):
    """Nothing read as no match: a JSON of another shape is refused whole, the recorded scan's
    descriptor kept so each refusal is the one its case names."""
    with pytest.raises(scan.NotAScan, match="the scan holds no descriptor"):
        scan.judged([])
    with pytest.raises(scan.NotAScan, match=said):
        scan.judged({**_recorded(), "matches": matches})


@pytest.mark.parametrize("dropped", [("relatedVulnerabilities",), ("artifact",),
                                     ("vulnerability", "fix", "versions")])
def test_a_counted_match_missing_what_it_names_is_refused(dropped):
    """A match with a fix but none of its related records, its package, or the versions its
    fix is in: refused, never counted short."""
    match = _match("CVE-2026-1999903", "python")
    node = match
    for key in dropped[:-1]:
        node = node[key]
    del node[dropped[-1]]
    with pytest.raises(scan.NotAScan, match=f"holds no {dropped[-1]} "):
        scan.judged(_scan(match))


def test_each_match_is_listed_once_for_each_package_and_version_installed():
    """A match repeated is counted once; the same CVE in a second copy of the package, at
    another version, is counted again, and in another package: each a line of its own, which
    the scan's alert lists under the one CVE (ruling plan#4167)."""
    first = _match("CVE-2026-1999903", "python")
    second = copy.deepcopy(first)
    second["artifact"]["version"] = "3.14.9"
    deb = copy.deepcopy(first)
    deb["artifact"].update(name="python3.14", type="deb")
    found = scan.judged(_scan(first, copy.deepcopy(first), second, deb))
    assert [(item.kind, item.package, item.installed) for item in found] == [
        ("binary", "python", "3.14.8"), ("binary", "python", "3.14.9"),
        ("deb", "python3.14", "3.14.8")]


def test_the_highest_rated_are_listed_first_then_by_cve():
    """CRITICAL before HIGH, whatever their CVEs; each rating's by its CVE's id as text."""
    perl = _given_a_fix(_match("CVE-2026-9999901", "perl"), "5.40.1-7")
    older = _given_a_fix(_match("CVE-2026-1999902", "libkrb5-3"), "1.21.3-6")
    found = scan.judged(_scan(perl, _match("CVE-2026-1999903", "python"), older))
    assert [item.vulnerability for item in found] == [
        "CVE-2026-1999903", "CVE-2026-1999902", "CVE-2026-9999901"]


def test_an_answer_that_is_no_utf_8_json_is_refused():
    """Grype's JSON is read as UTF-8; anything else is refused, never read as no match."""
    assert scan.parsed(RECORDED.read_bytes()) == _recorded()
    for answer in (b"no json", b'{"matches": "\xff"}', b""):
        with pytest.raises(scan.NotAScan, match="it is no JSON"):
            scan.parsed(answer)


def test_the_module_imports_with_no_package_installed():
    """Imported by an interpreter given no installed package (``-S``; ``-E`` so no variable of
    this run's puts one back), the module and what it imports load (ruling plan#3825)."""
    done = subprocess.run([sys.executable, "-E", "-S", "-c", f"import {scan.__name__}"],
                          cwd=REPO, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
