# The test suite's two clocks and its calendar

How the suite defends against time-dependent failures, what the two gates actually check, and the
pitfalls that cost real debugging time on 2026-08-01. Written after five separate defects whose only
trigger was *when* the suite ran.

The short version of the rules is in `.claude/rules/testing.md`; the standards entry is
`docs/testing-standards.md` ("The ambient clock and the ambient calendar"). **This document is the
depth: why the gates exist, what they cannot see, and how to read a failure from either of them.**

---

## 1. Why this exists

Between 2026-07-31 and 2026-08-01, five defects surfaced. Every one of them was found by CI blocking
a merge, never by a test, and every one had a single trigger -- the moment the suite ran:

| finding | trigger | what it did |
|---|---|---|
| N-131 | last days of a month | six cross-page tests failed, ~12 days a year |
| N-132 | any day | fixtures separated events by HOURS against a rule that reads civil DAYS |
| R8 | a "day before today" default | an offset silently became a duplicate of its sibling |
| 2026-08-01 (two loan tests) | the 1st, and the days before the month's first Monday | a fixture promised a "clean past" the calendar decided |
| 2028-02-29 / 2027-06-01 | a leap day; a hard-coded future date going stale | a `ValueError` crash; a pill that silently stops rendering |

Three more were reported as "flaky" and were nothing of the kind. **A test that passes on some days
and fails on others is not flaky. It is a broken test with a schedule.** Treating one as flaky is
how it survives to block a merge at the worst possible moment.

---

## 2. The two clocks

```text
date.today()        -> the PROCESS timezone  (whatever TZ the interpreter inherited)
display_today()     -> America/New_York      (app/utils/dates.py, DISPLAY_TIMEZONE)
```

The application's civil day is `display_today()`. The process clock agrees with it
**only because the deployment pins the timezone**: the image sets `ENV TZ=America/New_York`
(`Dockerfile`, step#3812), so every container of the app runs it, and the `Dockerfile` says why in
its own comment:

> The app still reads the process clock as its civil day in places (`date.today()`), so the process
> timezone is the app's there, and the base image's default is UTC: `date.today()` turned to the
> next day at 20:00 New York (19:00 in winter) [...]

That is the whole hazard in one sentence. **Correctness rests on an environment variable**, and any
environment that does not set it computes different calendar dates. CI is exactly such an
environment.

### Where it bites

Any value a test builds that the application will later compare against *its own* "today":

- an `entry_date` posted to a route -- `entry_service._reject_future_entry_date` refuses anything
  after `display_today()` (ruling R-M), so a process date one day ahead is simply a **400**;
- a pay-period window that must contain the day `get_current_period` looks for;
- an anchor's `observed_on`;
- any assertion on a date the app derived.

### The rule

> **Whenever a test builds a date the application will compare against its own "today", use
> `display_today()`.**

### The pitfall that makes it invisible

The two clocks agree in a dev shell (the host is Eastern) and in production (TZ pinned). While CI
ran UTC, before section 3's gate, they disagreed there **only between 00:00 and 03:59 UTC** -- four
hours a night. So the failure was unreproducible by anyone who did not happen to run at 20:00-23:59
Eastern, which is precisely why three of them were filed as flakes.

### Anti-fix

**Do not pin CI's timezone to `America/New_York`.** It makes the symptom vanish and leaves the
coupling in place, ready for the next environment that differs. The fix is always to use the app's
clock in the test.

---

## 3. Gate 1 -- the clock gate (per PR, free)

`.github/workflows/ci.yml` sets, in its top-level `env:`, so every job runs it:

```yaml
TZ: Pacific/Kiritimati
```

Kiritimati is UTC+14, so the process date runs a day ahead of the app's for
**eighteen hours out of every twenty-four**. A `date.today()` / `display_today()` mix now fails on
most runs instead of on a four-hour nightly window. No second job, no extra minutes.

Reproduce locally, by the file and not the whole suite, which the merge queue runs this way:

```bash
TZ=Pacific/Kiritimati ./scripts/test.sh tests/path/test_file.py
```

**It is not 100%.** For the remaining six hours the two dates coincide and the property is not
exercised. No single timezone can disagree with another all day; this is the best a free, single-run
gate can do. Treat a green run as strong evidence, not proof.

---

## 4. Gate 2 -- the calendar sweep (weekly)

`.github/workflows/calendar-sweep.yml` runs the whole suite as if today were each of five awkward
positions, `fail-fast: false` so one red date does not hide the others. Each date runs in six
shards, split as `ci.yml`'s are, since the whole suite in one session outgrows a CI machine of the
Gitea on this project's computer (ruling#5708):

| date | why |
|---|---|
| 2028-02-29 | leap day -- `date.replace(year=+1)` raises here |
| 2026-12-31 | last day of a year |
| 2027-01-01 | first day of a year -- a 13-month window fails to reach the next year from here |
| 2026-11-30 | month end (finding N-131's shape) |
| 2026-09-01 | first of a month -- an installment falls on today |

Locally, one date at a time:

```bash
SHEKEL_FAKE_TODAY=2028-02-29 ./scripts/test.sh
```

`scripts/test.sh` moves the clock for every program of the run at once (section 5). A run that names
no day builds and loads nothing.

- **The clock runs, and is not stopped**: a stopped clock makes every `created_at` in a session
  identical, and the fold's assertion ordering (ruling R-DH: two assertions sharing a civil day
  apply in *recording* order) then has no order to read.
- **The run starts at noon UTC of the day it names**, which is the same day in New York with at
  least seven hours on either side, so no run crosses midnight there.

### Two fixture shapes that shipped, and their fixes

- **Never `date.replace(year=...)`.** On 29 February it raises
  `ValueError: day 29 must be in range 1..28 for month 2 in year 2029`. Use
  `app.utils.dates.add_months(d, 12)`, which clamps to 2029-02-28. (`app/` has never used
  `.replace(year=`; this was test-only.)
- **Never hard-code a date because it is "in the future".** `target_date=date(2027, 6, 1)` stops
  being in the future on 2027-06-01, and the test depending on it starts failing that morning.
  Derive it: `add_months(display_today(), 10)`.

---

## 5. One clock for every program of the run

**A run has one clock.** PostgreSQL, pytest and each program a test starts read the same one, as
they do in production, where they are one machine's.

`scripts/moved_clock.c` is that clock. When `SHEKEL_FAKE_TODAY` names a day, `scripts/test.sh`
builds it with the seconds from now to that day, and the cluster's container and pytest load it
before the C library (`LD_PRELOAD`). A program a test starts inherits it. It moves the two clocks
that tell the date and leaves alone the ones that measure a wait, so a timeout still lasts as long
as it says. Before a test runs the wrapper reads the day back twice, from a program under it here
and from PostgreSQL once that is up, and stops with exit 2 if either is not the day named: the
loader here only warns of a library it cannot load and the container's says nothing, so a sweep on
the real day would pass having swept nothing. `tests/test_arch/test_a_run_has_one_clock.py` asks
Python, a child and PostgreSQL the time.

Until step#7430 the sweep moved the clock of the pytest process alone, with `time-machine`. Code
that was right then failed wherever a test met one of the others: 27 tests were marked to be left
out, and each new one nobody had marked turned the sweep red.

### What keeps the real day

A test that reads one of these beside the run's clock fails in the sweep, and the fault is the
test's:

- **A file's times.** The kernel stamps them. Set them with `os.utime` where a test judges them.
- **A child given an environment without `LD_PRELOAD`.** `tests/_child_env.py` is the list a child
  that runs Python is handed, and it is on it. A test that writes an environment out by hand, as
  those of the shell scripts do, leaves its child on the real day.
- **A program that asks the kernel itself**: one linked with no shared library, and any written in
  Go, however it is linked (`restic`, measured 2026-12-28).
- **A program in a container a test starts itself.** The sweep leaves out the `docker` tests, as
  every local run does.
- **A wait UNTIL a time on the date's clock**, rather than for a length of time, ends at once or not
  for months. `multiprocessing`'s `Semaphore.acquire(timeout=)` is one; nothing here uses it.

### One test's own instant

`freeze_today` (`tests/_test_helpers/_clock.py`) is another tool for another job: it stops the clock
at one instant for ONE test, Python's and what the database stamps through the session and the
engine. A test that needs two events on one day, or a day of its own, asks for it, in the sweep as
anywhere.

---

## 6. Operational pitfalls

### The test template goes stale across branches

The template carries the **current branch's** migration head, and a stale one produces a flood of
errors that look nothing like a migration problem:

```text
psycopg2.errors.UndefinedColumn: column "observed_on" of relation "account_anchor_history"
    does not exist
```

This nearly produced a wrong conclusion: a sweep run reporting *4,979 errors* was read as "the
Postgres-clock gap makes the instrument unusable", when it was a stale template and the real number
was 20.

**Since `balance:X-br-4` there is nothing to rebuild by hand.** The template is baked into a tagged
image whose cache key covers every input the build reads -- the migrations AND the in-code trigger
definitions applied after them -- and `./scripts/test.sh` re-verifies the image on every invocation,
so a branch switch that crosses a migration rebuilds at the door. The flood above is still worth
recognising, because a run that somehow reaches a stale template still fails this way; it is no
longer something a branch switch can cause through the wrapper.

### Comparing against `main`

Use `git worktree add`, never `git checkout` -- a checkout reverts the working tree and discards
uncommitted work. The worktree needs nothing else: `./scripts/test.sh` builds that checkout's own
image, starts its own cluster and exports its own DSNs, so the two trees' suites cannot see each
other and can run at the same time. Before `balance:X-br-4` this paragraph had to name a separate
template and explicit DSNs per worktree, because one postmaster served them all.

### Environment

- `IDLE_TIMEOUT_MINUTES=720` when a concurrent session has left `.env` at `10080`; otherwise
  `test_stale_activity_rejected` fails suite-wide.
- Do not run the full suite concurrently with anything else against the same cluster -- the
  per-worker DB names collide (see `docs/testing-standards.md`).

---

## 7. How to read a failure

```text
Test fails in CI but not locally
  └─ Is the CI job's TZ skewed?  (yes -- Pacific/Kiritimati, by design)
     └─ Does the test build a date the app compares against display_today()?
        └─ YES  -> real defect. Use display_today() in the test.
        └─ NO   -> does it sign in, then freeze_today on a date read from the wall clock?
           └─ YES -> the idle timeout measures against the clock the freeze moves, so the
                     session expires and the route answers 302 /login while the freeze sits
                     over 12 hours past the sign-in. 01:00 UTC on date.today() does that
                     from 10:00 to 13:00 UTC a day under Kiritimati (task#2925), so it
                     passes on most runs. Sign in again after the freeze (log_in_seed_user).
           └─ NO  -> keep going; it is not the clock gate.

Test fails in the calendar sweep
  └─ Does it read something that keeps the real day?  (section 5's list)
     └─ YES  -> the test's fault: set the file's time, or hand the child tests/_child_env.py's
                environment.
     └─ NO   -> real calendar coupling, the app's or the fixture's. A fixture constructs the
                property it needs on every calendar day, rather than deriving it from today.

Thousands of errors, not failures
  └─ Almost certainly a stale test template. Rebuild it before reading anything else.
```

---

## 8. Known gaps, stated so they are not mistaken for covered

1. **The clock gate covers ~18 hours of every 24**, not all of it (section 3).
2. **Only the forward skew is exercised.** `TZ=Pacific/Kiritimati` puts the process date *ahead* of
   the app's. The reverse -- process date *behind* -- has never been run, and a coupling that only
   breaks in that direction would not be caught.
3. **Four things keep the real day in the sweep** (section 5).
4. **Five calendar positions, not all of them.** A coupling keyed to something else -- a specific
   weekday, a DST transition -- would need its date added to the matrix.
