"""A release after the cutover whose window touches a deploy-together group, judged by
what the plan says of its cards (rulings ``balance:R-BAL287`` - ``R-BAL289``, and the
coordinator's rulings under ``R-BAL207``): over throwaway repositories under tmp_path and the
plan server's read as a test's plan answers it (``conftest.FakePlan``).  A plan only the
GitHub tracker could hold (a filing mark, a person's close as completed, a finding blocked by
two cards) is no test here since plan#4309: the plan server holds none.  No network, no
docker, never a real checkout."""
from __future__ import annotations

import pytest

from tools.release import release
from tools.release._plan import CLEAN, REFUSED, Readers
from tools.release.conftest import (
    FakePlan,
    after_cutover,
    deploy_group,
    fresh,
    judge,
    pull_request,
    release_after,
    released_group,
    replan,
    replanned_and_dropped,
    ship,
    undo,
)


# -- the deploy-together group (R-BAL288: wholly in production or wholly out) ----------------

def test_a_group_shipped_in_part_is_refused_naming_the_missing_leaf(repo):
    """#51 without #52: production would hold part of the group."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(51))
    planned = FakePlan()
    deploy_group(planned)
    verdict = judge(repo, base, cut, planned).verdict
    (group,) = verdict.carried.groups
    assert (group.key, group.carried, group.released, group.missing, group.undone) == (
        "step#50", ("step#51",), (), ("step#52",), ())
    assert verdict.refusals == (
        "it carries part of the deploy-together group step#50 (step#51) without step#52; "
        "the group ships whole",)
    assert verdict.carried.steps[0].groups == ("step#50",)


def test_a_group_shipped_whole_with_a_released_leaf_is_clean(repo):
    """#51 already in production, #52 shipped now: the group is whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51))
    cut = pull_request(repo, base, ship(52))
    planned = FakePlan()
    deploy_group(planned)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.carried.groups[0].released == ("step#51",)
    assert verdict.status == CLEAN


def test_undoing_one_leaf_of_a_released_group_is_refused(repo):
    """Both leaves in production; reverting #51 alone leaves #52 without it."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, base, undo(51))
    planned = FakePlan()
    deploy_group(planned)
    assert judge(repo, base, cut, planned).verdict.refusals == (
        "it leaves step#51 of the deploy-together group step#50 out of production (its "
        "marker deleted) and keeps step#52; the group ships whole",)


def test_undoing_a_whole_group_is_clean(repo):
    """Reverting every leaf takes the group out whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, base, undo(51), undo(52))
    planned = FakePlan()
    deploy_group(planned)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.carried.groups[0].undone == ("step#51", "step#52")
    assert verdict.status == CLEAN


def test_undoing_one_leaf_of_a_released_group_and_dropping_it_is_refused(repo):
    """The review's HIGH-1: #51 reverted, then dropped; production must not keep #52
    without it, so a dropped leaf the window names still counts."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, base, undo(51))
    planned = FakePlan()
    deploy_group(planned)
    planned.never.add(51)
    assert judge(repo, base, cut, planned).verdict.status == REFUSED


def test_an_offered_cut_is_judged_by_what_production_holds_at_it(repo):
    """Refused for two money movers, the cut offers the newest earlier cut that passes:
    not the one shipping #51 without #52 (whole only at the cut), but the one before it."""
    base, cutover = after_cutover(repo)
    first = pull_request(repo, cutover, ship(40))
    half = pull_request(repo, first, ship(51))
    cut = pull_request(repo, half, ship(52), ship(41))
    planned = FakePlan()
    planned.add(40, money=True)
    planned.add(41, money=True)
    deploy_group(planned)
    judged = judge(repo, base, cut, planned)
    assert judged.verdict.status == REFUSED
    assert judged.passing.cut == first


def test_a_leaf_of_nested_groups_is_held_to_each(repo):
    """Group #40 holds #41 and group #45 (#46, #47): shipping #46 and #47 leaves #45 whole
    and #40 without #41, so every group above a leaf judges it."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(46), ship(47))
    planned = FakePlan()
    deploy_group(planned, container=40, leaves=(41,))
    planned.add(45, under=40, group=True)
    replan(planned, 45, (46, 47))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.carried.steps[0].groups == ("step#45", "step#40")
    assert [(group.key, group.missing) for group in verdict.carried.groups] == [
        ("step#40", ("step#41",)), ("step#45", ())]
    assert verdict.refusals == (
        "it carries part of the deploy-together group step#40 (step#46, step#47) without "
        "step#41; the group ships whole",)


def test_an_undo_of_a_marker_production_never_held_names_no_card(repo):
    """What three trailer-era tests (the review's E4 and two of the delta review's cases)
    held for a STRAY ``Reopens:`` naming a card production never held -- a leaf never
    shipped, a leaf dropped long ago, a finding dropped under the group -- is structural
    under the marker (R-BAL359; the ruled report's s.10 moots R-BAL309's stray): a marker
    is deleted only where it is, so a card production never held is undone only after a
    ship in the same window, the net change names it on neither side, and the release is
    held to no group for it.  (The half this replaces deleted markers never written, which
    changes nothing and could not fail: M3's review, its 6.)  #51 and #52 released; #53 a
    leaf and #56 a finding #51 owns, both dropped, each shipped and undone in the window."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, pull_request(repo, base, ship(53), ship(56)), undo(53), undo(56))
    fix = pull_request(repo, base, ship(51))
    planned = FakePlan()
    deploy_group(planned, leaves=(51, 52, 53))
    planned.add(56, "finding", under=51)
    planned.never |= {53, 56}
    verdict = judge(repo, base, cut, planned).verdict
    assert (verdict.carried.steps, verdict.carried.groups, verdict.status) == ((), (), CLEAN)
    verdict = judge(repo, base, fix, planned).verdict
    assert {step.key: step.groups for step in verdict.carried.steps} == {
        "step#51": ("step#50",)}
    assert verdict.status == CLEAN


def test_an_offered_cut_still_shipping_a_leaf_dropped_since_is_held_to_its_group(repo):
    """#51 shipped at m1, undone at m2, dropped since.  The cut and m2 are refused (money);
    m1 would leave production holding #51 without #52, so it is refused too, and the cut
    offered is the cutover's own, which carries nothing: a dropped leaf counts at each cut
    whose production holds it."""
    base, cutover = after_cutover(repo)
    first = pull_request(repo, cutover, ship(51))
    second = pull_request(repo, first, undo(51), ship(40), ship(42))
    cut = pull_request(repo, second, ship(41))
    planned = FakePlan()
    for number in (40, 41, 42):
        planned.add(number, money=True)
    deploy_group(planned)
    planned.never.add(51)
    judged = judge(repo, base, cut, planned)
    assert judged.verdict.status == REFUSED
    assert judged.passing.cut == cutover


def test_a_dropped_leaf_is_no_part_of_the_group(repo):
    """A leaf closed as not planned never ships, so the group is whole without it."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(51), ship(52))
    planned = FakePlan()
    deploy_group(planned, leaves=(51, 52, 53))
    planned.never.add(53)
    assert judge(repo, base, cut, planned).verdict.carried.groups[0].missing == ()


def test_a_leaf_split_again_counts_as_its_own_leaves(repo):
    """#52 split into #521 and #522: a release without #522 names #522 alone."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(51), ship(521))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 52, (521, 522))
    assert judge(repo, base, cut, planned).verdict.carried.groups[0].missing == ("step#522",)


def test_a_group_leaf_reverted_and_split_since_is_held_to_its_group(repo):
    """The second delta review's HIGH (the third's P1): #51 undone, then re-planned as #511
    and #512, neither shipped.  #51 is under group #50, so the undo touches it, and the
    group's leaves as they are now are #52, #511 and #512: production keeping #52 without
    the other two is refused."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, base, undo(51))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511, 512))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.carried.steps[0].groups == ("step#50",)
    assert verdict.status == REFUSED
    assert verdict.refusals == (
        "it leaves production holding step#52 of the deploy-together group step#50 without "
        "step#511, step#512 (it names step#51, under the group but no leaf of it); the group "
        "ships whole",)


def test_a_step_below_a_leaf_reverted_and_split_since_names_each_step_it_is_under(repo):
    """The same one level down (plan#4309's review, its 4): #511, the leaf #51 was split into,
    shipped with #52, is undone and re-planned as #5111, not shipped.  #511 is no leaf now and
    production holds it at neither cut nor will it never ship, so it is no member, and the
    group's line names its way up: under #51, a step, never ``owned by`` it, which a finding's
    first link alone reads.  Production keeping #52 without #5111 is refused."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(511), ship(52))
    cut = pull_request(repo, base, undo(511))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511,))
    replan(planned, 511, (5111,))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == REFUSED
    (group,) = verdict.carried.groups
    assert (group.released, group.missing, group.undone, group.through) == (
        ("step#52",), ("step#5111",), (), ("step#511 under step#51",))


def test_a_group_leaf_reverted_and_split_since_is_whole_once_its_new_leaves_ship(repo):
    """The third delta review's P5, k1's own workflow: #51 undone and re-planned as #511
    and #512, both shipped in the same window.  Production holds every leaf the group has
    now, so the release is clean; a stand-in judging #51 as a member refused every cut."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    reverted = pull_request(repo, base, undo(51))
    cut = pull_request(repo, reverted, ship(511), ship(512))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511, 512))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    (group,) = verdict.carried.groups
    assert (group.carried, group.released, group.missing, group.undone, group.through) == (
        ("step#511", "step#512"), ("step#52",), (), (), ("step#51",))


def test_a_group_card_reverted_and_split_since_is_judged_by_its_new_leaves(repo):
    """The third delta review's P6: #70, the deploy-together card itself, released,
    reverted, then split into #701 and #702, both shipped.  #70 touches its own group,
    which is whole: it is no member of itself."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(70))
    reverted = pull_request(repo, base, undo(70))
    cut = pull_request(repo, reverted, ship(701), ship(702))
    planned = FakePlan()
    planned.add(70, group=True)
    replan(planned, 70, (701, 702))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    (group,) = verdict.carried.groups
    assert (group.key, group.carried, group.through) == (
        "step#70", ("step#701", "step#702"), ("step#70",))


def test_a_card_split_since_into_a_group_below_it_touches_no_group_itself(repo):
    """The third delta review's P7: #80 released, reverted, then split into #81, labelled
    deploy-together, whose leaves #811 and #812 shipped.  #81 is BELOW #80, so #80 is under
    no group; the group #81 is whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(80))
    reverted = pull_request(repo, base, undo(80))
    cut = pull_request(repo, reverted, ship(811), ship(812))
    planned = FakePlan()
    planned.add(80)
    planned.add(81, under=80, group=True)
    replan(planned, 81, (811, 812))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    assert {step.key: step.groups for step in verdict.carried.steps} == {
        "step#80": (), "step#811": ("step#81",), "step#812": ("step#81",)}


def test_leaves_under_a_dropped_split_step_are_no_members(repo):
    """#52, split into #521 and #522, dropped: a drop its leaves inherit and never carry
    (R-BAL185), so the plan says none of the three will ever ship.  A follow-up fix to #51
    is judged without them; counting them refused every release touching the group until
    each was dropped by hand."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51))
    cut = pull_request(repo, base, ship(51))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 52, (521, 522))
    planned.never |= {52, 521, 522}
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    assert verdict.carried.groups[0].carried == ("step#51",)
    assert verdict.carried.groups[0].missing == ()


def test_a_finding_under_a_group_touches_it_and_is_held_to_its_leaves(repo):
    """Group #50 released whole as #51; #52 filed under it since.  #55, a finding filed
    under #51, ships: it touches the group (never a member: a fix the group cannot ship
    without is a leaf), and production would keep #51 without #52."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51))
    cut = pull_request(repo, base, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.carried.steps[0].groups == ("step#50",)
    assert verdict.refusals == (
        "it leaves production holding step#51 of the deploy-together group step#50 without "
        "step#52 (it names finding#55 owned by step#51, under the group but no leaf of it); the "
        "group ships whole",)


def test_a_deploy_together_step_with_no_leaf_is_no_group(repo):
    """A step labelled deploy-together before it is split has no leaf to hold together:
    shipping it touches no group."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(70))
    planned = FakePlan()
    planned.add(70, group=True)
    verdict = judge(repo, base, cut, planned).verdict
    assert (verdict.carried.steps[0].groups, verdict.carried.groups) == ((), ())


def test_a_finding_owned_by_no_step_touches_no_group(repo):
    """R-BAL395: a finding's line up starts at its owner, the step it belongs to.  #55, filed
    beside group #50's leaves with no owner (the plan holds none for it until ``quill hand``
    names one), is under no group, and the release shipping it touches none."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding")
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    assert (verdict.carried.steps[0].groups, verdict.carried.groups) == ((), ())


def test_a_finding_the_group_card_itself_owns_is_no_member(repo):
    """#57, a finding the group's own card owns (R-BAL395), ships: it touches the group and
    is no step of it, so the group #51 and #52 make is whole."""
    base, cut = release_after(repo, (ship(51), ship(52)), (ship(57),))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(57, "finding", under=50)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    (group,) = verdict.carried.groups
    assert (group.released, group.through) == (("step#51", "step#52"), ("finding#57",))


def test_a_ruling_a_group_leaf_owns_named_by_a_marker_is_no_work_and_touches_nothing(repo):
    """#58, a ruling #51 owns, named by a mistyped marker: it is refused as no work, and,
    no work, it has no line up, so it touches no group."""
    base, cut = release_after(repo, (ship(51), ship(52)), (ship(58),))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(58, "ruling", under=51)
    verdict = judge(repo, base, cut, planned).verdict
    assert (verdict.carried.steps, verdict.carried.groups) == ((), ())
    (refusal,) = verdict.refusals
    assert refusal.startswith("plan/ships/58 (changed at ")
    assert ") names ruling#58, which no commit ships, so it names no work whose " in refusal


def test_a_finding_owned_by_a_step_below_a_leaf_names_its_owner_then_each_step(repo):
    """#55, a finding owned by #511, a leaf #51 was split into, ships before any leaf of the
    group #50: the report names its way up, its owner first and then each step it is under
    (R-BAL395: a finding is blocked by its owner, and under no card; R395's review, F4)."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511, 512))
    planned.add(55, "finding", under=511)
    (group,) = judge(repo, base, cut, planned).verdict.carried.groups
    assert group.through == ("finding#55 owned by step#511 under step#51",)


def test_a_finding_shipped_into_a_group_production_holds_none_of_is_clean(repo):
    """#55, a finding #51 owns, ships before any leaf of group #50: production holds the
    group wholly out, and a finding is no member of it."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    (group,) = verdict.carried.groups
    assert (group.carried, group.missing, group.through) == (
        (), ("step#51", "step#52"), ("finding#55 owned by step#51",))


# -- a step that will never ship, while production holds it ----------------------------------

def test_a_group_leaf_undone_replanned_and_dropped_is_still_a_member(repo):
    """The full-leaf review's E1q: #51 undone, re-planned, then dropped.  #51 is
    no leaf now, but production held it at the base, so it is a member: the release
    keeping #52 without it is refused, naming the way out."""
    planned, base = released_group(repo)
    cut = pull_request(repo, base, undo(51))
    replanned_and_dropped(planned)
    verdict = judge(repo, base, cut, planned).verdict
    (group,) = verdict.carried.groups
    assert (group.released, group.undone, group.missing, group.through, group.dead) == (
        ("step#52",), ("step#51",), (), (), ("step#51",))
    assert verdict.refusals == (
        "it leaves step#51 of the deploy-together group step#50 out of production (its "
        "marker deleted) and keeps step#52; a step the plan will never ship (step#51) is "
        "a member while production holds it, at the base or the cut: a release that leaves "
        "production holding none of the group is whole (reverting the merge that landed each of "
        "step#52); the group ships whole",)


def test_a_group_with_a_step_that_will_never_ship_is_whole_once_taken_out(repo):
    """E1q's way out: the same release takes #52 out too, and is whole.  After it,
    production holds #51 on neither side, so it is no member of a later release: #52
    ships back alone, clean."""
    planned, base = released_group(repo)
    out = pull_request(repo, base, undo(51), undo(52))
    replanned_and_dropped(planned)
    assert judge(repo, base, out, planned).verdict.status == CLEAN
    back = pull_request(repo, out, ship(52))
    verdict = judge(repo, out, back, planned).verdict
    assert verdict.status == CLEAN
    (group,) = verdict.carried.groups
    assert (group.carried, group.dead) == (("step#52",), ())


def test_a_shipped_step_split_on_the_web_and_abandoned_stays_a_member(repo):
    """The full-leaf review's W: a person split SHIPPED #51 on the GitHub tracker's web
    (which the plan refuses: a step's parent is a LIVE step) into #511 and abandoned the
    re-plan, by dropping #511 or #51; either way the plan says neither will ever ship.  #51's
    code stays in production, so a release taking #52 out alone is refused; taking #51 out
    as well is whole."""
    planned, base = released_group(repo)
    replan(planned, 51, (511,))
    planned.never |= {51, 511}
    cut = pull_request(repo, base, undo(52))
    assert judge(repo, base, cut, planned).verdict.refusals == (
        "it leaves step#52 of the deploy-together group step#50 out of production (its "
        "marker deleted) and keeps step#51; a step the plan will never ship (step#51) is "
        "a member while production holds it, at the base or the cut: a release that leaves "
        "production holding none of the group is whole (reverting the merge that landed each of "
        "step#51); the group ships whole",)
    out = pull_request(repo, base, undo(52), undo(51))
    assert judge(repo, base, out, planned).verdict.status == CLEAN


def test_a_step_that_will_never_ship_outside_a_group_is_no_member_of_it(repo):
    """#60, outside group #50, was released and is undone and dropped beside a follow-up
    fix to #51: it is under no group, so it is a member of none, and the group is whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52), ship(60))
    cut = pull_request(repo, base, ship(51), undo(60))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(60)
    planned.never.add(60)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    assert verdict.carried.groups[0].dead == ()


def test_a_finding_under_a_group_undone_and_dropped_is_no_member(repo):
    """#55, a finding #51 owns, shipped with the group and is reverted and dropped: it
    touches the group and is never a member (a fix the group cannot ship without is a
    leaf), so production keeping #51 and #52 is whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52), ship(55))
    cut = pull_request(repo, base, undo(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    planned.never.add(55)
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.status == CLEAN
    assert verdict.carried.steps[0].groups == ("step#50",)
    assert verdict.carried.groups[0].through == ("finding#55 owned by step#51",)


def test_production_after_a_release_is_the_merge_not_the_cut(repo):
    """M3's review, its 3: #51 and #52, the group #50, released; a hotfix on main undoes
    #52; the cut, built on dev before it, ships finding #55 under #51.  Production after the
    release is the merge, which keeps the hotfix's undo, so it holds #51 without #52 and the
    release is refused; read off the cut alone it would hold both and pass."""
    _, cutover = after_cutover(repo)
    dev = pull_request(repo, cutover, ship(51), ship(52))
    base = pull_request(repo, repo.merge(cutover, dev, "release"), undo(52),
                        files={"hotfix.py": "1"})
    cut = pull_request(repo, dev, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    assert judge(repo, base, cut, planned).verdict.refusals == (
        "it leaves production holding step#51 of the deploy-together group step#50 without "
        "step#52 (it names finding#55 owned by step#51, under the group but no leaf of it); the "
        "group ships whole",)


def test_production_after_a_release_holds_a_member_a_hotfix_shipped(repo):
    """The twin: #51 released alone, a hotfix on main ships #52, and the cut, built on dev
    before it, ships finding #55 under #51.  The merge holds #51 and #52, the group whole,
    so the release passes; read off the cut alone it would lack #52 and be refused."""
    _, cutover = after_cutover(repo)
    dev = pull_request(repo, cutover, ship(51))
    base = pull_request(repo, repo.merge(cutover, dev, "release"), ship(52),
                        files={"hotfix.py": "1"})
    cut = pull_request(repo, dev, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    verdict = judge(repo, base, cut, planned).verdict
    assert [(group.key, group.released, group.missing) for group in verdict.carried.groups] == [
        ("step#50", ("step#51", "step#52"), ())]
    assert verdict.status == CLEAN


# -- every step below a group that production holds at the cut (C', 2026-10-14) -------------

def _way_out(verdict):
    """What reverting the merges the way out ``verdict``'s one refusal names writes to the
    markers (:func:`undo`): one delete per member it keeps, for the same release to make."""
    (refusal,) = verdict.refusals
    named = refusal.split("(reverting the merge that landed each of ", 1)[1].split(")", 1)[0]
    return tuple(undo(int(key.removeprefix("step#"))) for key in named.split(", "))


def test_a_shipped_step_split_on_the_web_into_a_live_leaf_is_a_member_while_held(repo):
    """The full-leaf review's H1: a person splits SHIPPED #51 on the web into #511, still
    open.  #51's code stays in production, so a release taking #52 out alone leaves part of
    the group there: refused.  Taking #51 out too is whole."""
    planned, base = released_group(repo)
    replan(planned, 51, (511,))
    cut = pull_request(repo, base, undo(52))
    verdict = judge(repo, base, cut, planned).verdict
    (group,) = verdict.carried.groups
    assert (group.released, group.missing, group.undone, group.dead) == (
        ("step#51",), ("step#511",), ("step#52",), ())
    assert verdict.refusals == (
        "it leaves step#52 of the deploy-together group step#50 out of production (its "
        "marker deleted) and keeps step#51, without step#511; the group ships whole",)
    out = pull_request(repo, base, undo(52), undo(51))
    assert judge(repo, base, out, planned).verdict.status == CLEAN


def test_the_way_out_a_refusal_names_is_whole_in_one_round(repo):
    """The full-leaf review's H2: #51 shipped, then split on the web into #511 (shipped,
    then dropped) and #513 (dropped); #52 undone and dropped.  The refusal names every
    member production keeps, #51 among them, and the release deleting those markers is
    whole, though taking #511 out makes it a dropped leaf and #51 a dropped step."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, pull_request(repo, cutover, ship(51), ship(52)),
                  ship(511))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511, 513))
    # #511's drop does not count while git says it shipped (the plan's ``dropped``).
    planned.never |= {52, 513}
    cut = pull_request(repo, base, undo(52))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.refusals == (
        "it leaves step#52 of the deploy-together group step#50 out of production (its "
        "marker deleted) and keeps step#51, step#511; a step the plan will never ship "
        "(step#52) is a member while production holds it, at the base or the cut: a release "
        "that leaves production holding none of the group is whole (reverting the merge "
        "that landed each of step#51, step#511); the group ships whole",)
    out = pull_request(repo, cut, *_way_out(verdict))
    # Taken out, #511 ships no more, so its drop counts, and #51, every leaf dropped, is
    # dropped too (R-BAL187): the plan's answer with what production holds after ``out``.
    planned.never |= {51, 511}
    verdict = judge(repo, base, out, planned).verdict
    assert verdict.status == CLEAN
    assert verdict.carried.groups[0].dead == ("step#51", "step#52", "step#511")


@pytest.mark.parametrize("depth", [2, 3])
def test_a_step_that_will_never_ship_deep_below_the_group_is_a_member(repo, depth):
    """The full-leaf review's H3 and H8: E1q with the undone step two or three levels below
    the group.  #50 splits into #51 and #52, #51 into #511 (and #512 at depth 2), #511 into
    #5111 and #5112 at depth 3; the undone step is re-planned into leaves all dropped."""
    undone, kept = (511, 512) if depth == 2 else (5111, 5112)
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(undone), ship(kept),
                  ship(52))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511, 512) if depth == 2 else (511,))
    if depth == 3:
        replan(planned, 511, (5111, 5112))
    replan(planned, undone, (undone * 10 + 1,))
    planned.never |= {undone, undone * 10 + 1}
    cut = pull_request(repo, base, undo(undone))
    verdict = judge(repo, base, cut, planned).verdict
    (group,) = verdict.carried.groups
    assert (group.released, group.undone, group.dead) == (
        ("step#52", f"step#{kept}"), (f"step#{undone}",), (f"step#{undone}",))
    assert _way_out(verdict) == (undo(52), undo(kept))


def test_a_dead_member_production_keeps_is_named_beside_a_missing_one(repo):
    """The full-leaf review's H4: #51 shipped, split on the web into #511, and #511
    dropped; #52 never shipped.  A fix to #55, a finding #51 owns, keeps #51 without #52,
    and the refusal names #51's way out too."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511,))
    planned.never |= {51, 511}
    planned.add(55, "finding", under=51)
    cut = pull_request(repo, base, ship(55))
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.refusals == (
        "it leaves production holding step#51 of the deploy-together group step#50 without "
        "step#52 (it names finding#55 owned by step#51, under the group but no leaf of it); a "
        "step the plan will never ship (step#51) is a member while production holds it, at the "
        "base or the cut: a release that leaves production holding none of the group is "
        "whole (reverting the merge that landed each of step#51); the group ships whole",)
    assert judge(repo, base, pull_request(repo, cut, *_way_out(verdict)),
                  planned).verdict.status == CLEAN


def test_a_step_that_will_never_ship_carried_in_by_the_release_is_a_member(repo):
    """The full-leaf review's H5: #51 split before its ship merged, the split abandoned
    (#511 dropped), then its ship lands: production would hold #51 without #52."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(51))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511,))
    planned.never |= {51, 511}
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.refusals == (
        "it carries part of the deploy-together group step#50 (step#51) without step#52; a "
        "step the plan will never ship (step#51) is a member while production holds it, at "
        "the base or the cut: a release that leaves production holding none of the group is "
        "whole (reverting the merge that landed each of step#51); the group ships whole",)
    assert judge(repo, base, pull_request(repo, cut, *_way_out(verdict)),
                  planned).verdict.status == CLEAN


def test_the_way_out_names_every_member_kept_carried_or_released(repo):
    """A member that will never ship (#51) beside one carried in (#53), one released
    before (#52) and one missing (#54): the way out names #53, #51 and #52, and is whole."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51), ship(52))
    cut = pull_request(repo, base, ship(53))
    planned = FakePlan()
    deploy_group(planned, leaves=(51, 52, 53, 54))
    replan(planned, 51, (511,))
    planned.never |= {51, 511}
    verdict = judge(repo, base, cut, planned).verdict
    assert verdict.refusals == (
        "it carries part of the deploy-together group step#50 (step#53) without step#54; a "
        "step the plan will never ship (step#51) is a member while production holds it, at "
        "the base or the cut: a release that leaves production holding none of the group is "
        "whole (reverting the merge that landed each of step#53, step#51, step#52); the "
        "group ships whole",)
    assert judge(repo, base, pull_request(repo, cut, *_way_out(verdict)),
                 planned).verdict.status == CLEAN


def test_a_held_split_step_under_a_dropped_step_is_a_member(repo):
    """The full-leaf review's H7: #51, split into #511, dropped (a drop #511 and #5111
    inherit, R-BAL185); #511 shipped, then split on the web into #5111.  #511 is held and
    will never ship: a release taking #52 out alone is refused."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(511), ship(52))
    planned = FakePlan()
    deploy_group(planned)
    replan(planned, 51, (511,))
    replan(planned, 511, (5111,))
    planned.never |= {51, 511, 5111}
    cut = pull_request(repo, base, undo(52))
    verdict = judge(repo, base, cut, planned).verdict
    (group,) = verdict.carried.groups
    assert (group.released, group.undone, group.dead) == (
        ("step#511",), ("step#52",), ("step#511",))
    assert _way_out(verdict) == (undo(511),)


# -- the command line ------------------------------------------------------------------------

def test_plan_prints_each_card_named_under_a_group_that_is_no_leaf_of_it(repo, capsys):
    """The group's line says why a release touching it through no leaf lists it."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(55))
    planned = FakePlan()
    deploy_group(planned)
    planned.add(55, "finding", under=51)
    assert release.main(["plan", "--base", base, "--cut", cut], root=repo.root,
                        readers=Readers(cards=planned, journal=fresh)) == CLEAN
    assert ("group step#50: carried none; released none; missing step#51, step#52; named "
            "under it finding#55 owned by step#51") in capsys.readouterr().out.splitlines()


def test_plan_prints_each_member_the_plan_will_never_ship(repo, capsys):
    """The group's line names each member that will never ship, the one a refusal's way
    out is for (E1q)."""
    planned, base = released_group(repo)
    cut = pull_request(repo, base, undo(51))
    replanned_and_dropped(planned)
    assert release.main(["plan", "--base", base, "--cut", cut], root=repo.root,
                        readers=Readers(cards=planned, journal=fresh)) == REFUSED
    assert ("group step#50: carried none; released step#52; missing none; undone step#51; "
            "the plan will never ship step#51") in capsys.readouterr().out.splitlines()
