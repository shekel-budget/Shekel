"""Dump every figure a /retirement and /savings render publishes, for a diff.

**The standing byte-identity instrument for those two renders**, and it grades
one leaf at a time.  It was written as ``verify_retirement_pass_cutover.py`` for
plan step C2-f2d-1 (which moved WHERE the producers get their read pass) and
generalised at C2-f2d-2 (which made the two implementations of the retirement
picture into one).  Both leaves make the same promise -- every published figure
comes back identical and a single moved cent is a defect -- so both want the
same dump, and one instrument taught two generations beats two instruments where
only one is ever taught the next thing.

**Why the other harnesses cannot grade it.**
The harness of the day read ``savings_dashboard_service.compute_dashboard_data``
and the retirement projection -- but the ``/retirement`` PAGE is neither of
those.  It is the readiness verdict beside the lever card, and both leaves' whole
subject is what those two share; a harness that calls neither would report
"nothing moved" over the surface that actually changed, which is
``docs/plans/verification.md`` standard 3's free-pass shape.

**It runs on every tree that has** :mod:`app.services.retirement_plan` (plan step
C2-f2d-2, 2026-08-16), and reads its producers by name, so the lint gate sees a
call to one that is gone or takes something else.  The arms for the trees before
it were deleted at task#7277: they resolved each producer by a string, which no
gate can follow.

**What it captures, and the ONE thing it deliberately does not.**  The figures
dumped are what a render PUBLISHES: the readiness dict, the levers dict, the
per-account projections, the assumptions rail's blended return, and the what-if
panel's baseline / override / deltas.  It does NOT capture ``compute_gap_data``'s
gross-frame ``gap_analysis``, which C2-f2d-2 deletes: that record was computed at
the possibly-unset stored tax rate and read by exactly one line of ``app/`` --
``_net_frame``, for a pension figure it was handed in the first place -- so it
reached no screen, and dumping a deleted intermediate would report a structural
change as a moved figure.  Every observable it carried flows into ``readiness``
or ``projections``, both captured whole.

**RUN BOTH SIDES ON THE SAME CIVIL DAY.**  Every producer here seeds from the
process clock, so a BEFORE captured yesterday and an AFTER captured today differ
by the calendar rather than by the change.  The clock is deliberately NOT pinned:
pinning it would hide the very thing C2-f2d-1 was about, because on that HEAD
side each producer read the clock for itself and a pinned harness would paper
over the second read.  The run STAMPS the day it captured (:data:`_CAPTURED_ON`)
so a diff across midnight is visible in the first line of the file rather than
inferred from surprise.

**It also counts what a render RUNS**, which is each leaf's end state rather
than its regression gate: read passes under ``pass_counts`` (C2-f2d-1: 2 -> 0
below the route) and producer calls under ``producer_counts`` (C2-f2d-2: the
loaders and the projection walk, each expected to drop).  Those keys are
expected to MOVE, which is why they live apart from the figures -- the diff that
proves a leaf is every FIGURE identical while these fall.

**Usage** (from the repository root, against a production CLONE)::

    DATABASE_URL=postgresql://.../shekel_c2f2d \\
        .venv/bin/python tests/manual/verify_retirement_render.py before.json
    # ... make the change ...
    DATABASE_URL=postgresql://.../shekel_c2f2d \\
        .venv/bin/python tests/manual/verify_retirement_render.py after.json
    diff before.json after.json

Every figure is stringified through :func:`_dump_kit.money` so a ``Decimal`` diff is a
TEXT diff: ``Decimal("1.10")`` and ``Decimal("1.1")`` are equal numerically and
must not be reported as a move, while ``1.10`` -> ``1.11`` must be.

**A COVERAGE HOLE this instrument cannot close, measured 2026-08-16.**  On the
developer's data all three projecting accounts carry the SAME
``assumed_annual_return`` (10.500%), so the balance-weighted blend is that rate
whatever the weights and whatever the rounding: a planted defect that removed
the blended return's percent quantization entirely moved ZERO lines here.  The
blend's WEIGHTING, its zero-balance and zero-rate arms, and its two-decimal
round-trip are therefore ungraded by this file and are pinned by unit tests
instead (``tests/test_services/test_retirement_plan.py``).  Only one of the two
owners on the clone reaches the retirement producers at all -- the other has no
pay cadence and every figure is a recorded refusal -- so this dump grades ONE
owner's data, which is a second reason not to read a clean diff as coverage.

The instrument was shown FIRING on a defect it CAN see: narrowing
:func:`~app.services.retirement_plan.picture_at`'s memo key to the month offset
alone -- the key-narrowing class the C2-f2d-1 seed memo already paid for --
moved 452 lines and collapsed the what-if panel's delta from ``-2.7`` points /
``-$46,583.92`` to zero.
"""

import json
import pathlib
import sys
from datetime import date
from decimal import Decimal

from _dump_kit import guard, plain

from app import create_app
from app.extensions import db
from app.models.user import User
from app.services import (
    dashboard_service,
    retirement_levers,
    retirement_plan,
    retirement_readiness,
    savings_dashboard_service,
)
from app.services.balance_at import BalanceContext

from tests._test_helpers import counting_calls, counting_read_passes

# The day this capture ran.  Written into the dump so a diff taken across
# midnight names its own cause instead of reading as a defect.
_CAPTURED_ON = date.today()

# The what-if the readiness fragment is exercised at for an owner with no recurring
# raise -- see :func:`_raise_probe` for the one it prefers, which moves the SALARY
# PATH and so recomputes the pension, the income target, the current paycheck and
# the payroll feeds.
_SWR_WHATIF = Decimal("0.0300")


def _plan_source(user_id, share):
    """A zero-arg source of the inputs every producer is handed.

    The harness needs both a SHARED object (what a route does) and a fresh one per
    producer (the topology each leaf replaced), and one factory answers both.

    Args:
        user_id: The owner to build for.
        share: True to hand every producer ONE object; False to build a fresh
            one per call.

    Returns:
        A zero-argument callable.
    """
    def _fresh():
        return retirement_plan.load_retirement_inputs(BalanceContext.build(user_id))

    if not share:
        return _fresh
    # LAZY, so an owner the loader refuses (no pay cadence -- the clone carries
    # one) raises inside the caller's own :func:`~_dump_kit.guard` and is recorded
    # as a RAISE per figure.  Building eagerly here aborted the whole dump for that owner instead.
    cached = []

    def _shared():
        if not cached:
            cached.append(_fresh())
        return cached[0]

    return _shared


def _figures(source):
    """The published figures, read off the one picture producer.

    ``current_return`` is scaled to percent HERE for the same reason the route
    does it: the picture carries the fraction the growth math takes, and the
    rail is the only consumer that wants percent.

    Args:
        source: The :func:`_plan_source` factory, handing out
            :class:`~app.services.retirement_plan.RetirementInputs`.

    Returns:
        The captured-figure dict (see :func:`_retirement_figures`).
    """
    inputs = guard("inputs", source)
    if isinstance(inputs, dict) and "RAISED" in inputs:
        picture, failed = inputs, True
    else:
        picture = guard("picture", lambda: retirement_plan.picture_at(
            inputs, inputs.stored_plan,
        ))
        failed = isinstance(picture, dict) and "RAISED" in picture
    return {
        "readiness": plain(
            picture if failed
            else guard("readiness", lambda: (
                retirement_readiness.readiness_from_picture(picture)
            )),
        ),
        "current_return": plain(
            picture if failed
            else picture.blended_return * Decimal("100"),
        ),
        "projections": plain(picture if failed else picture.projections),
        "salary_profiles": plain(
            picture if failed else inputs.gap.salary_profiles,
        ),
        "settings": plain(picture if failed else inputs.gap.settings),
        "levers": plain(guard("levers", lambda: (
            retirement_levers.compute_lever_data(source())
        ))),
        # The levers AT THE WHAT-IF, which is what the fragment renders since
        # plan step C2-f2d-4 and what nothing else in this file captures: a
        # harness that only ever solved the stored plan would report "nothing
        # moved" over that step's entire subject.
        "levers_at_whatif": plain(guard("levers_at_whatif", lambda: (
            _at_whatif(retirement_levers.compute_lever_data, source())
        ))),
        "whatif_baseline": plain(guard("whatif_baseline", lambda: (
            retirement_readiness.compute_readiness_whatif(source())
        ))),
        "whatif_override": plain(guard("whatif_override", lambda: (
            _at_whatif(retirement_readiness.compute_readiness_whatif, source())
        ))),
        # WHICH point the what-if blocks above were taken at, so a diff that
        # moves them across a step that changed the what-if (salary:S3-f-2b)
        # names its own cause on the line beside them.
        "whatif_point": plain(guard("whatif_point", lambda: (
            _whatif_at(source())
        ))),
    }


def _raise_probe(inputs):
    """The per-raise end-year what-if, or ``None`` where the owner has none.

    Ends the owner's FIRST recurring raise (lowest id, the point's own order)
    after its effective year -- the tightest end year the column permits, and
    the probe that moves the most of the salary path.  A raise already stored
    as ending in its effective year makes this the stored plan, which is
    recorded rather than avoided: the dump then shows a zero delta, and that
    is a fact about the owner's data.

    Args:
        inputs: The render's ``RetirementInputs``.

    Returns:
        ``{raise_id: ("year", effective_year)}``, or ``None`` for an owner
        with no recurring raise.
    """
    end_years = inputs.stored_plan.raise_end_years
    if not end_years:
        return None
    raise_id = end_years[0][0]
    row = next(
        raise_obj
        for profile in inputs.gap.salary_profiles
        for raise_obj in profile.raises
        if raise_obj.id == raise_id
    )
    return {raise_id: ("year", row.effective_date.year)}


def _whatif_at(inputs):
    """The what-if point: the raise probe, or a withdrawal rate where there is none.

    Args:
        inputs: The render's ``RetirementInputs``.

    Returns:
        The ``PlanPoint``.
    """
    probe = _raise_probe(inputs)
    if probe is not None:
        return inputs.plan_with(raise_probes=probe)
    return inputs.plan_with(swr_override=_SWR_WHATIF)


def _at_whatif(producer, inputs):
    """What *producer* answers from *inputs* at their what-if point."""
    return producer(inputs, _whatif_at(inputs))


def _retirement_figures(user_id, share):
    """Every figure the /retirement page and its what-if fragment publish.

    The page derives the retirement picture and shapes the readiness verdict
    from it, renders the assumptions rail's blended return and the per-account
    projections table, and runs the lever card beside all of it; the fragment
    runs the what-if panel and, when a stepper moved, the levers again.  Every
    one is captured, because every one is a figure a person reads.

    Args:
        user_id: The owner to capture.
        share: True to run every producer off ONE loaded object -- the
            production topology -- or False to give each its own.

    Returns:
        dict of published figures.
    """
    return _figures(_plan_source(user_id, share))


def _retirement(user_id):
    """The /retirement figures, captured TWICE: per-producer and shared.

    **The per-producer capture alone would not grade either leaf**, and an
    earlier version of this file did only that (adversarial code review,
    2026-08-16).  A dump taken that way runs every producer off its OWN loaded
    object -- which is the topology BEFORE the change, on both sides of the
    diff.  It proves the figures did not move when a producer's inputs arrived
    by parameter instead of being built inside; it says nothing about the
    configuration production now runs, where every producer SHARES one.

    ``shared`` is that configuration, and comparing the two blocks inside a
    single AFTER capture is a self-consistency check needing no HEAD side: if
    sharing moved a figure, these two disagree.  On the HEAD side of C2-f2d-1
    the two blocks were identical by construction (no producer took a pass),
    which is why the key exists on both and the diff stays readable.
    """
    return {
        "per_producer_pass": _retirement_figures(user_id, share=False),
        "shared_pass": _retirement_figures(user_id, share=True),
    }


def _savings(user_id):
    """The /savings page and both narrow producers the budget dashboard runs.

    ``compute_dashboard_data`` carries the Horizon range, which is where the
    second read pass on this page came from: its retirement / investment bands
    reused the /retirement engine until task#4845, and that engine
    built its own context.  The two
    narrow producers are captured beside it because they share the loader whose
    calendar read this leaf routes through the pass.
    """
    return {
        "dashboard": plain(guard("savings_dashboard", lambda: (
            savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(user_id),
            )
        ))),
        "goal_progress": plain(guard("goal_progress", lambda: (
            savings_dashboard_service.compute_goal_progress(
                BalanceContext.build(user_id),
            )
        ))),
        "debt_summary": plain(guard("debt_summary", lambda: (
            savings_dashboard_service.compute_debt_summary(
                BalanceContext.build(user_id),
            )
        ))),
        # The budget dashboard's TRACKS section, which is the one production
        # caller that hands ONE pass to both narrow producers -- and therefore
        # the only place the calendar read this leaf moved onto the pass memo
        # runs under a shared pass.  Calling the two producers separately above
        # exercises neither that sharing nor that caller (adversarial code
        # review, 2026-08-16).
        "dashboard_tracks": plain(guard("dashboard_tracks", lambda: (
            dashboard_service.compute_tracks_section(
                BalanceContext.build(user_id),
            )
        ))),
    }


def _render_page(user_id):
    """Run ONE /retirement page render, exactly as the route does.

    The route's own call sequence, in one place, because both count blocks
    below measure it and a second spelling of "what the page runs" is how a
    measurement drifts from the thing it claims to measure.

    Args:
        user_id: The owner whose page to render.
    """
    inputs = retirement_plan.load_retirement_inputs(
        BalanceContext.build(user_id),
    )
    picture = retirement_plan.picture_at(inputs, inputs.stored_plan)
    retirement_readiness.readiness_from_picture(picture)
    retirement_levers.compute_lever_data(inputs)


def _render_fragment(user_id):
    """Run ONE /retirement/readiness fragment render with both steppers moved.

    Args:
        user_id: The owner whose fragment to render.
    """
    # THE ROUTE'S OWN SEQUENCE.  Since plan step C2-f2d-4 the fragment solves
    # the levers AT the what-if point and computes them on every refresh, so a
    # harness still calling them at the stored plan would measure a render the
    # app no longer performs -- which is the drift this function exists to
    # prevent, stated in its own docstring.
    inputs = retirement_plan.load_retirement_inputs(
        BalanceContext.build(user_id),
    )
    point = _whatif_at(inputs)
    retirement_readiness.compute_readiness_whatif(inputs, point)
    retirement_levers.compute_lever_data(inputs, point, months_override=12)


def _passes_below_route(user_id, render):
    """Count the read passes *render* opens BEYOND the one its route builds.

    The measurement that states C2-f2d-1's end state for ``/retirement``, whose
    route calls more than one producer: the honest question there is not "how
    many passes exist" but "how many does the render open BELOW the door".  The
    route's own pass is therefore built OUTSIDE the counter.

    BEFORE that leaf every producer ignored what it was offered and built its
    own, so this counted one per producer.  AFTER it, this counts ZERO: the
    render's only pass is the one the route opened, which is visible in
    ``app/routes/retirement.py`` rather than inferred from a number.

    Args:
        user_id: The owner to render for.
        render: The :func:`_render_page` / :func:`_render_fragment` callable.

    Returns:
        int -- passes opened below the route.
    """
    with counting_read_passes() as counter:
        guard("passes_below_route", lambda: render(user_id))
    # *render* opens the ROUTE's pass itself, exactly as the route does, so the
    # answer is the total less that one.  Counting the route's own outside the
    # block instead would measure a different render from the one production
    # runs.
    return counter["n"] - 1


def _savings_page_passes(user_id):
    """Count the read passes ONE ``/savings`` render opens, whole.

    Counted whole rather than below-the-route because that route calls exactly
    one producer, so the producer IS the render's door and opening the pass
    there is correct.  The expected move at C2-f2d-1 was 2 -> 1, not 2 -> 0.
    """
    with counting_read_passes() as counter:
        guard("savings_page_passes", lambda: (
            savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(user_id),
            )
        ))
    return counter["n"]


def _pass_counts(user_id):
    """How many read passes each render opens, and where.

    Expected to MOVE with C2-f2d-1, which is why it is reported apart from the
    figures: the diff that proves that leaf is every FIGURE identical while
    these drop.
    """
    return {
        "retirement_page_below_route": _passes_below_route(
            user_id, _render_page,
        ),
        "readiness_fragment_below_route": _passes_below_route(
            user_id, _render_fragment,
        ),
        "savings_page_total": _savings_page_passes(user_id),
    }


#: The producers C2-f2d-2 collapses, as ``(module path, attribute)``.  Named
#: rather than discovered, because the claim being measured is about these four
#: specifically: three LOADS the page ran twice, and the projection WALK whose
#: tenth run was the readiness verdict computed a second time.  Counted through
#: the shared ``counting_calls`` instrument rather than a copy of it, so the
#: architecture gate and this harness can never grade different questions.
_COUNTED_PRODUCERS = (
    ("app.services.retirement_dashboard_service", "load_retirement_rows"),
    ("app.services.retirement_projection", "build_projection_context"),
    ("app.services.retirement_projection", "load_projection_batch"),
    ("app.services.retirement_projection", "project_accounts_with_batch"),
)


def _producer_counts(user_id):
    """How many times each collapsed producer runs per render.

    C2-f2d-2's end state, reported apart from the figures for the same reason
    :func:`_pass_counts` is: these are EXPECTED to fall, and the diff that
    proves the leaf is every figure identical beside them.

    On a production clone before that leaf, one page render ran
    ``load_gap_inputs`` (the rows' loader then) twice, ``build_projection_context`` twice,
    ``load_projection_batch`` twice and ``project_accounts_with_batch`` ten
    times -- nine of which are the retire-later search's real candidate dates
    and the tenth of which is the readiness verdict, computed again.

    Args:
        user_id: The owner to render for.

    Returns:
        ``{"page": {...}, "fragment": {...}}``.
    """
    counted = {}
    for label, render in (("page", _render_page),
                          ("fragment", _render_fragment)):
        with counting_calls(*_COUNTED_PRODUCERS) as counts:
            guard(f"producer_counts:{label}", lambda r=render: r(user_id))
        counted[label] = dict(counts)
    return counted


def _dump_user(user_id):
    """Every published figure, and both count blocks, for one owner."""
    return {
        "retirement": _retirement(user_id),
        "savings": _savings(user_id),
        "pass_counts": _pass_counts(user_id),
        "producer_counts": _producer_counts(user_id),
    }


def main():
    """Dump every user's /retirement and /savings figures to the given path."""
    out_path = pathlib.Path(sys.argv[1])
    app = create_app()
    with app.app_context():
        blob = {"__captured_on__": _CAPTURED_ON.isoformat()}
        for user in db.session.query(User).order_by(User.id).all():
            blob[str(user.id)] = _dump_user(user.id)
    out_path.write_text(
        json.dumps(blob, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    print(f"wrote {out_path} ({len(blob) - 1} users, {_CAPTURED_ON})")


if __name__ == "__main__":
    main()
