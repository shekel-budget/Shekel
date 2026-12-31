---
paths:
  - "tests/**/*"
---

# Testing rules

Must-knows for the test suite. Full standards: `docs/testing-standards.md`
(infrastructure, run guidelines, problem reporting).

## Running

- Invoke via `./scripts/test.sh`, never bare `pytest`. **It gives the run a POSTGRES CLUSTER
  OF ITS OWN** (`balance:X-br-4`) -- a container started from the image
  `scripts/build_test_db_image.py` bakes, on a rootless docker daemon, reached over a unix
  socket in a per-run directory and removed on every exit path including Ctrl-C. **Its data
  directory is a tmpfs** (step#4640): nothing in it reaches a disk. It exports the test DSNs at
  that socket and defaults the marker expression. Two runs therefore never meet, in one
  worktree or in many, which is why the restart flag, the live-backend probe, `TEST_DB_PREFIX`
  and `TEST_TEMPLATE_DATABASE` are all gone rather than merely quieter.
- **A migration needs no manual template rebuild.** The template is baked into the image and
  the wrapper re-verifies it on EVERY invocation, rebuilding when the cache key moved. Only
  the image builder runs `scripts/build_test_template.py` directly; CI runs the wrapper too.
- **It REFUSES a daemon that is not rootless**, rather than falling back. A container per run
  on the system daemon is exactly the churn `docs/test-harness-isolation.md` exists to stop:
  that daemon runs the production database and the homelab wud/cadvisor/alloy stack watches
  every container on it. Start the isolated one with
  `systemctl --user start docker.service`; `SHEKEL_ALLOW_HOST_DOCKER=1` accepts the churn
  deliberately, and CI sanctions its own throwaway daemon.
- **It runs what the tree's lock names** (ruling#2828). Where the tree holds `uv.lock`,
  outside CI, it removes a `.venv` that is a link (an older lane's, never followed, since uv
  writes through one into the main checkout's venv), runs `uv sync --locked` before each run, and
  puts that venv first on `PATH`. The uv it syncs with, and the one the suite's tests find, is the
  Dockerfile's, as CI's is, never the host's (ruling#4699): the first run on a Dockerfile
  exports it into `~/.cache/shekel-uv`. An export or a sync that fails stops it, exit 2, with no
  test run. A lane before the lock keeps its link, as its wrapper has no such step. The edit hooks
  stay on the main checkout's venv (ruling#1848).
- **It also defaults to `-m "not docker"`, which DESELECTS the container-spawning
  `tests/test_deploy` tests** -- deselected, not skipped, so they leave NO line in the
  report and a green run says nothing about them; CI's shards pass `-m ""` to the wrapper
  and execute them all. Locally the opt-in is now just `PYTEST_MARKER_EXPR=docker ./scripts/test.sh
  tests/test_deploy`: their conftest asks the test cluster's own rule
  (`scripts/private_cluster.py`'s `daemon`), which admits the rootless daemon the wrapper chose.
  **That guard is the ONLY place a container test skips** (finding#4712): a test it admits, as it
  admits every one on CI, FAILS when a container will not start, an image cannot be had or
  `openssl` fails, never skips. The dated measurements are in `docs/testing-standards.md`.
- Single file/test for fast feedback:
  `./scripts/test.sh tests/path/test_file.py::test_name -v`.
- **A passed test's `tmp_path` goes as the test ends; a failed one's stays**, in every suite here
  (the root `conftest.py`). To look at one that errored in setup or teardown, or that passed, run it
  with `-o tmp_path_retention_policy=all`. What a test makes outside `tmp_path` it removes itself.
- **Every run on this computer shares twelve test slots, and nobody takes or releases one by hand**
  (step#7589). A test holds a slot while it runs, whichever session started it, and so does a
  worker while it starts and collects (`tests/_machine_slots.py`). So runs at once make each other
  longer, and the wait for a slot is no part of a test's time limit.
- **Few runs of each size are open at once, and the suite sees to that itself** (step#7843): two
  that name up to 750 test functions, one up to 4,500 and one larger, since the memory holds no more
  (`tests/_machine_room.py`). A run past that waits before its first worker, names those that are
  open and starts by itself. It waits for runs of its own size alone, so a small run never waits for
  a large one to end. A full run may so take the time of each before it too: start it in the
  background, and **leave the worktree's files alone until it ends**, since it tests them as they
  are when its turn comes. **Do not hold a run back for a peer's, and do not lower `-n` for one.** A run
  starts one worker for each 10 tests it names (`tests/_worker_count.py`), so no `-n` is needed
  either. The wrapper names the other runs it can see, by their folder. Two runs share nothing
  else: each has a cluster of its own. **The computer's first two cores are left to Josh's own
  programs** by every program a session starts and by its tests' databases (`scripts/desktop_cores.py`).
- **A run whose last line is `[tests] No result` lost its database: run it again**, and look for no
  fault in the code (step#7843). It stops at the first test that met the loss and exits 2; the usual
  cause is memory, which `journalctl -k` then names (`tests/_lost_database.py`).
- **A session never starts more than twelve processes at once, lint among them** (Josh, 2026-12-22:
  twelve "is supposed to be the total cap"). The slots hold the tests to it. Lint takes no slot, so
  a session's own full run and lint of several processes (`tools.ci.tests_lint`,
  `tools.pylint.lint_migrations`) are run one after the other, and a commit made beside a run is
  given `PRE_COMMIT_NO_CONCURRENCY=1`.
- **Zero tolerance:** every batch must end in `<N> passed`. Any `failed`,
  `errors`, or unexpected `xfailed` blocks a "done" report -- investigate, do not
  dismiss as "pre-existing" (rule 4). Show the actual pass/fail summary as evidence.

## Setup and isolation

- **Use existing fixtures** from `conftest.py` (`seed_user`, `seed_second_user`,
  `auth_client`, `second_auth_client`, ...). No ad-hoc user setup in test methods.
- **Ask only for what is read.** A parameter is one the body reads; set-up it needs and does not
  read goes in one `@pytest.mark.usefixtures(...)` list above it, the state the test runs in: a
  stopped clock first, named again there when it is the class's, since a test's own list runs before
  its class's. A fixture asks for such set-up in its body, `request.getfixturevalue("x")`, which
  runs after its parameters: a clock that must come before rows it reads has both asked for there,
  in order. `db` is imported, never a parameter; `del x` only hides one.
  `docs/testing-standards.md`, How a test asks for its set-up.
- **`seed_user` and `seed_periods` cost next to nothing asked for first.** They are in the copy a
  test's database starts as, unless a row or a query came before them, and are then written as the
  test runs. The owner is always made on 2024-01-05, whatever day the clock is stopped at. A fixture
  that connects by psycopg itself or starts a program first sends a statement through `db.session`.
  `docs/testing-standards.md`, What a test's database starts from.
- **Check for existing coverage** before writing a new test.
- **A test that checks a package's inside goes in that package's own test folder**, the one of its
  name: `app/services/balance_at` is tested by `tests/test_services/test_balance_at`, a folder or
  one file. There it may import the package's private modules and names, and the private names of a
  public file are for that file's own tests. Any other test, and every shared helper, asks the
  public surface, as `app/` does (gate: `shekel-private-module-import`; a disable is a fault).
  Moving a test into the folder only to reach a name is the same reach: it goes there when the
  package is what it checks.
- **A helper that more than one test folder uses has one home they share, under a public name**:
  a file of the folder that holds them all, one subject a file (`tests/_card_terms.py`;
  `tests/test_routes/_row_cards.py` for the page tests alone). Look there before writing one. A
  leading underscore on a file, or on a name in a test file, keeps it to that folder and the
  folders inside it (the same gate).
- **Money that moved is made and checked through `tests/_events/`** (`bought`, `paid`, `matched`,
  `events_of`, ...). A test names its tables only where a column, a key or a migration is what it
  checks. A state no page can make is staged by an act of `app/services/money_writer`, and by SQL
  text only where no act writes it.
- Tests are **independent** -- each sets up its own preconditions, no ordering or shared mutable
  state. **No test depends on running in the same worker, process or session as another**
  (step#2954): there is no `xdist_group` (collection refuses one), any test can run on any worker
  and in any of CI's shards (`tests/_shard.py`), and no test changes cluster state another
  worker reads (a test's databases carry its worker's name; the `shekel_app` role is the baked
  image's, for the whole run). A cost paid once per process is a session-scoped fixture.
  `docs/testing-standards.md`, Cluster-state and process-wide state.

## The ambient clock and calendar (a test that fails on some days is BROKEN, not flaky)

- **Use the app's clock, never the process's.** `date.today()` reads the PROCESS
  timezone; the app's civil day is `app.utils.dates.display_today()`. The image
  pins `TZ=America/New_York` (its `Dockerfile`), so prod and dev run it, and every CI
  job runs `TZ=Pacific/Kiritimati` -- so anything a test builds that the app
  compares against its own "today" (a posted `entry_date`, a period window that
  must contain the current day, an `observed_on`) must use `display_today()`. Never fix this by setting CI's
  timezone to the app's; that hides the coupling.
- **A fixture must not depend on where in the calendar it runs.** State the property
  the fixture needs and construct it so it holds on every day -- pin the read
  (`BalanceContext.build(user_id, as_of=...)`) to a date the fixture controls and
  derive the rest from that. Findings N-131, N-132, R8 and the 2026-08-01 loan
  failures are all this shape. Never `date.replace(year=...)` (29 February raises;
  `app.utils.dates.add_months` clamps), and never a hard-coded "future" date
  (derive it from `display_today()`).
- **The weekly calendar sweep runs the suite a local run does on five other days**, and the day is
  the whole run's: PostgreSQL and each program a test starts read it too (`SHEKEL_FAKE_TODAY`,
  `scripts/moved_clock.c`). A failure there is a fault to put right, never a test to leave out.
- **One full run here, on this computer's clock; the other is the merge queue's.** CI runs every test
  on Kiritimati's before anything lands, so the whole suite is never run a second time here for it.
  A test that builds or compares a date is run both ways by its own file:
  `TZ=Pacific/Kiritimati ./scripts/test.sh tests/path/test_file.py` must pass unchanged.
  Full rationale and worked cases: `docs/testing-standards.md`; the gates, what keeps the real
  day in the sweep and the debugging pitfalls: `docs/test-suite-clocks.md`.

## What a test must assert

- **Route tests assert response content, not just the status code:** correct
  records present, financial amounts correct, right template / HTMX fragment.
- **Service tests assert exact computed values** -- include a comment showing the
  arithmetic that produces the expected number, not `result > 0`.
- **An empty answer is compared with a named empty** of `tests/_empty.py`, `== EMPTY_LIST`,
  `EMPTY_TUPLE` or `EMPTY_DICT`. A bare `[]`, `()` or `{}` is refused (gate:
  `shekel-bare-empty-comparison`); no gate sees `not rows`, which passes a `None` too, so it is
  for a list, tuple or dict the test made itself.
- **Edge-case tests assert the specific edge behavior**, not just "did not crash."
  A test that does not verify behavior is worse than no test, and one that
  duplicates existing coverage is a finding.
- **A pay-calendar fixture that tests a derived period END is OFF cadence.** On cadence, a saved
  period's end (`lead(start) - 1`, the day before the next payday) and a projected one's
  (`start + cadence - 1`) are the same day, so a defect in either cannot show: it made
  `pay_calendar:C2-a`'s first P14 test vacuous. The package itself states what else its callers
  must not assume: `DerivedPeriod` and `derive_periods` in `app/services/pay_calendar/_derive.py`,
  `saved_window` in `_views.py`, `calendar_for` in `_loader.py`.
- **Decimals from strings** in assertions -- `Decimal("12.34")` (gate:
  `shekel-decimal-from-float` runs on `tests/`).
- Every test has a docstring; test behavior, not implementation.
- **A change adds no pylint fault to `tests/`, and no disable** (gate:
  `python -m tools.ci.tests_lint`, at an edit, a commit and in CI). It compares the tests with the
  `dev` commit the branch holds, so a fault already there, moved, split or under a new name in its
  file, is not yours; a new one is fixed at its root.
