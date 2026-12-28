"""Dump every figure the BUDGET DASHBOARD publishes, for a HEAD-vs-post diff.

The regression harness for pay-calendar plan step **C2-f2e**, which moves ``/``
and its two HTMX fragments onto the route's one read pass and off
``pay_period_service``'s two surviving readers.

It answers *did anything move*, never *is the answer right*.  The proof that
each replacement is correct is the suite's hand-computed cases and the gates
this step showed firing on the merge base; this is the exhaustive regression
check beside them.

**Why none of the existing harnesses covers this.**
The harness of plan step C2-f1 (deleted at task#7277) dumped
``compute_pulse_section`` and nothing else on this page -- not the tracks tier,
not the hero fragment -- for that step's next-paycheck question.
``verify_savings_producers`` reads the ``/savings`` package (which the tracks
tier delegates to, but through a reshaping this file is the only one that sees).
``verify_anchor_surfaces`` reads the anchor figures on both dashboard producers,
so it overlaps the hero's ``last_updated_date`` and nothing else.
``verify_render_surfaces`` (deleted at task#6487) read status codes and body
sizes, so it could tell that ``/`` still rendered and nothing about what it said.

**What it covers, and why each is here.**

* ``compute_pulse_section`` -- the whole region dict, WHOLE.  Every one of its
  eight keys changes basis at this step: the hero's period dates and the
  street's day span now come from a DERIVED period rather than the stored
  ``start_date`` / ``end_date`` span; the chart, the trough and the peak read
  the pass's ``reported_periods()`` rather than ``get_all_periods``; the
  still-due totals bucket by ``DerivedPeriod.period_id``; and the street
  marker, each bill's ``days_until_due`` and the hero's staleness flag all read
  the pass's pinned day instead of three separate ``date.today()`` calls.
* ``compute_tracks_section`` -- the position tier.  Its producers did not
  change, but the READ PASS it hands them did: it opened one of its own and now
  takes the route's, so a loan resolved for the pulse region and the same loan
  in the debt track are one resolution rather than two that agreed.
* ``compute_balance_section`` -- the anchor editor's revert fragment.  Its
  period moved from ``get_current_period`` (SQL over the stored span, with its
  own clock) to the pass's calendar, so this is the surface where a
  stored/derived disagreement would show as a moved DOLLAR figure rather than a
  moved date.

**BYTE-IDENTITY IS THE GATE HERE.**  Every replacement in this leaf is claimed
EQUAL to the query it replaces, so a moved line is a defect.

*Until plan step ``pay_calendar:C4-c`` that sentence needed a qualifier and a
probe.*  The claim held only on a schedule whose STORED ``end_date`` and
``period_index`` matched what the paydays derive, so a moved line could be a
stored/derived disagreement on this database rather than a defect, and
``_derived_vs_stored`` was printed beside the dump to say which -- measured on
the dev clone 2026-08-18 at 0 end mismatches and 0 index mismatches over 62
paydays.  C4-c dropped both columns.  There is one answer now, the qualifier
has no subject, and the probe is deleted rather than left reporting a constant
zero.

**It runs on every tree whose** ``dashboard_service`` **has** ``resolve_section``
(plan step C2-f2e, 2026-08-18), and names its producers, so the lint gate sees a
call to one that is gone or takes something else.  The arm for the trees before
it, which resolved two of them by a string no gate can follow, was deleted at
task#7277.

**Usage** (from the repository root, against a production CLONE)::

    LC_ALL=C.UTF-8 PYTHONPATH=. DATABASE_URL=postgresql://.../shekel_dev \\
        .venv/bin/python tests/manual/verify_dashboard_cutover.py before.json
    # ... make the change ...
    LC_ALL=C.UTF-8 PYTHONPATH=. DATABASE_URL=postgresql://.../shekel_dev \\
        .venv/bin/python tests/manual/verify_dashboard_cutover.py after.json
    diff before.json after.json

It serves no request, so it builds the deploy's configuration
(:class:`app.config.DeployConfig`), which writes nothing at boot and asks for
``DATABASE_URL`` alone.  A tree from before a0ddd870d (2026-11-10) has no such
configuration, so neither side can be one.

For the HEAD side use ``git worktree add`` -- never ``git checkout``, which
reverts the working tree and discards the change under test
(``docs/plans/lessons.md``).

**RUN BOTH SIDES ON THE SAME CIVIL DAY.**  Every producer here places "today":
the pulse region resolves the period containing it, the street marks it, and
each bill counts days to its due date from it.  A BEFORE captured yesterday and
an AFTER captured today differ by the calendar rather than by the change.

## What it measured at C2-f2e (2026-08-18)

Against a clone of production migrated to ``dev``'s head -- one owner with 62
paydays at cadence 14 and one companion with none; **0 end mismatches and 0
index mismatches** for both, so the database cannot express a stored/derived
disagreement and byte-identity is the honest expectation.

**The dumps are BYTE-IDENTICAL**: ``diff before.json after.json`` is empty
across both owners, all three producers, and all eight keys of the pulse
region.  The owner's hero reads ``$752.62`` at the end of the period
2026-08-13 .. 2026-08-26 with the next paycheck on 2026-08-27, the revert
fragment reads the same ``$752.62``, and the tracks tier carries one goal --
before and after alike.  The companion, who has no pay periods and no
resolvable account, gets ``None`` from the pulse region and ``{"hero": None}``
from the fragment on both sides, so the degraded arm is covered rather than
merely unexercised.

**That run was BLIND on five of the eight keys, and a SECOND run over a seeded
clone is what covers them** (C2-f2e's adversarial code review, 2026-08-18).
Production carries no projected expense in the current or next period today,
so ``still_due`` was ``0.00``/``0.00``, ``due_soon`` and
``due_soon_stations`` were empty, and every one of the chart's 13 points held
the same number -- which means the two riskiest rewrites in the leaf (the
``period.id`` -> ``period.period_id`` bucketing, and the forward slice moving
from stored-ordinal order to payday order) ran over zero rows and an unordered
constant.  ``ask which axis no case varies`` is what
``docs/plans/lessons.md`` says about exactly this.

The second run seeds four projected expenses into a copy of the clone -- two
sharing a due day in the current period, one undated, one in the next -- and is
**BYTE-IDENTICAL as well**, over: ``still_due`` ``$350.00`` current against
``$1,500.00`` next (both buckets non-empty, so the ``period_id`` comparison is
exercised on each side of its branch); a ``due_soon`` list of three carrying
``day_offset`` 3 and ``days_until_due`` -2; one street station of count 2 (the
same-day grouping); a chart of 13 points holding TWO distinct balances
(``$402.62`` and ``-$1,097.38``), so the slice's order is observable; a trough
at **offset 1** rather than the identity, which is the only run in which the
extremum's ordinal arithmetic is graded at all; a peak at offset 0; and the
hero and the revert fragment agreeing at ``$402.62``.

The BEFORE side was captured from a ``git worktree`` at ``5ab457b7``, on the
same civil day, with ``PYTHONPATH=.`` (these harnesses are run from the
repository root, which the shell does not add for a script under
``tests/manual/``).
"""

import json
import sys

from _dump_kit import guard, plain

from app import create_app
from app.extensions import db
from app.models.user import User
from app.services import dashboard_service
from app.services.balance_at import BalanceContext


def _pulse(user_id):
    """The pulse region, from a section resolved on a pass of its own."""
    return dashboard_service.compute_pulse_section(
        dashboard_service.resolve_section(BalanceContext.build(user_id)),
    )


def _tracks(user_id):
    """The position tier, from a pass of its own."""
    return dashboard_service.compute_tracks_section(BalanceContext.build(user_id))


def _balance(user_id):
    """The anchor editor's revert fragment, from a section on a pass of its own."""
    return dashboard_service.compute_balance_section(
        dashboard_service.resolve_section(BalanceContext.build(user_id)),
    )


#: What is dumped for each user, by the name it is dumped under.
_PRODUCERS = {"pulse": _pulse, "tracks": _tracks, "balance": _balance}


# **``_derived_vs_stored`` was deleted at plan step ``pay_calendar:C4-c``.**
# It counted, per owner, where the stored ``end_date`` and ``period_index``
# disagreed with what the paydays derive -- the premise this file's
# byte-identity gate rested on, because a moved line was either such a
# disagreement or a defect, and the gate could not tell them apart without
# it.  C4-c dropped both columns, so there is one answer and the question
# has no second side: a moved line here is now a defect, full stop.


def main(out_path):
    """Write the dump for every user in the database to *out_path*.

    Args:
        out_path: Where to write the JSON dump.
    """
    app = create_app("deploy")
    with app.app_context():
        users = db.session.query(User).order_by(User.id).all()
        dump = {
            str(user.id): {
                "email": user.email,
                **{
                    name: guard(
                        f"{name} for user {user.id}",
                        lambda fn=fn, uid=user.id: plain(fn(uid)),
                    )
                    for name, fn in _PRODUCERS.items()
                },
            }
            for user in users
        }

    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(dump, handle, indent=2, sort_keys=True)
    print(f"wrote {out_path} for {len(dump)} user(s)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    main(sys.argv[1])
