# Testing Standards and Problem Reporting

These standards apply to all testing activities in the Shekel project. They are referenced from
CLAUDE.md and are loaded when working on tests or when test-related decisions arise.

**This file is the rationale tier and the one home for the suite's dated measurements.** CLAUDE.md
states each rule in one line and points here; `.claude/rules/testing.md` carries the path-scoped
must-knows; a fact lives in one tier and the other tiers point at it.

---

## Test Infrastructure

- Tests use a real PostgreSQL database (`TEST_DATABASE_URL`, or the default in `app/config.py`).
- `conftest.py` builds the app once per worker. Each test has a database of its own, a copy made by
  the time its body starts and dropped when it ends (the `own_database` fixture,
  `tests/_app_fixtures.py`), so nothing is truncated. What it is a copy of is below, under What a
  test's database starts from.
- **A template that prints a name nothing gave it fails the test that draws it**, and so does one
  that compares it, looks in it or loops over it as it stands (step#7646). The app prints it as
  nothing. Asking whether it is there (`{% if x %}`, `x or y`, `x | default(y)`) is allowed, since a
  page asks that about what a route may leave out. What that lets by, and the `apps_own_jinja`
  fixture for a test of what the app itself does without a name, are in `tests/_app_fixtures.py`.
- Test categories: `test_routes/`, `test_services/`, `test_models/`, `test_integration/`,
  `test_adversarial/`, `test_scripts/`.
- **Use existing fixtures** from `conftest.py` (`seed_user`, `seed_second_user`, `auth_client`,
  `second_auth_client`, etc.). Do not create ad-hoc user setup in test methods.
- **Check for existing coverage** before writing a new test. Duplicate tests waste time and create
  maintenance burden.

## How a test asks for its set-up

A test says what it uses, so that pylint's `unused-argument` and `redefined-outer-name` find a
mistake and not a habit. step#7323 cleared 6,400 and 1,853 of them from `tests/` on 2026-12-28, and
762 more that disables hid.

- **A parameter is one the body reads.** `del seed_periods` and `_ = auth_client` hide one from
  pylint and are the same fault.
- **What a test needs and does not read goes in one list above it**,
  `@pytest.mark.usefixtures("seed_periods")`, or above its class or file when every test under it
  needs the same. The list is the state the test runs in, not a claim that it fails without it:
  `test_failed_login` (`tests/test_routes/test_auth/test_login_and_logout.py`) would pass with no
  user at all, and could then no longer catch an app that takes any password. A name is left out
  where another in the list, or an autouse fixture, sets it up already.
- **The order is pytest's**: autouse fixtures, then the lists (the test's, its class's, its file's),
  then the parameters. So a stopped clock goes in the list, ahead of the rows it dates, and two
  owners stand in the order they are made. A test's own list runs before its class's: a test with a
  list of its own, under a class whose list stops the clock, names that clock again, first.
- **A name may stand in the list and among the parameters**, to hold its place in that order, and is
  no duplicate: `test_failed_login` reads `client` and lists it, since a list of `seed_user` alone
  would make the user before the browser.
- **`db` is imported**, `from app.extensions import db`, and never asked for. Every test has a
  database of its own by the autouse `own_database`, and runs inside the app's context.
- **A fixture that wants another only for its effect asks for it in its body**, first:
  `request.getfixturevalue("seed_periods")`. Its parameters are what it reads, and they are set up
  before its body runs. So where something it does not read must come before something it does, a
  stopped clock before the rows it dates, it asks for all of them in its body, in order: `the_card`,
  `tests/test_routes/test_card_books_open_inside_a_paycheck.py`.
- **A fixture used in its own file is named apart from its function**:
  `@pytest.fixture(name="card")` over `def _card(...)`, so that no parameter hides the function.
- **A name something else fixes and the body does not read takes an underscore**: a listener's
  `_connection`, a stand-in's `**_kwargs`, an entry of a table of functions.

## What a test's database starts from

Every test's database is a copy: of the empty template, or of a **prepared state**, a database that
already holds some rows (`tests/_seeded_start_states.py`). A copy takes as long whichever it is, so
rows many tests need are made once a run and copied, not written in each test (step#7615).

- **`seed_user` and `seed_periods` are prepared.** A test only asks for them. Asked for before
  anything has reached the test's database, they are in the copy it starts from. Asked for later,
  the same functions write the same rows there and then, and
  `tests/test_arch/test_the_seeded_owner_starts_from_a_copy.py` holds every row and sequence of the
  two equal. So stopping the clock first costs nothing, and a row or a query first makes the test
  write its own. `seed_periods_today` is written in each test: a copy would be right on one day
  only, and saves 0.9% (2026-12-30).
- **The seeded owner is always made on 2024-01-05**, the day the account's books open, whatever day
  the test has stopped the clock at. The app takes the later of two rows by the moment each was
  made, so the owner's rows must come before all that a test writes.
- **A world that one module's tests share is named by a marker**,
  `@pytest.mark.seeded_start_state("name")`, and its builder is registered in the module that
  defines it. `seeded_world` is what the builder returned. A test that declares a world does not ask
  for `seed_user` too: the world holds an owner already, and a second is refused on its email.
- **A state is built as the first test that names it begins, before that test's own set-up**, so it
  sees no test's clock, key or stand-in, and depends on the day at most through `display_today()`. A
  test names the states of its marker and of the fixtures in its own list. One that asks for
  `seed_user` only as it runs (`request.getfixturevalue`) names none, and its owner is written.
- **A builder that breaks fails the tests that name its state, and no other**, each with the
  builder's own error.
- **A fixture that connects by psycopg itself, or starts a program that does, first sends a
  statement through `db.session`.** That makes the test's database, as SQLAlchemy's first connection
  always does. Without one, the database is there in the test's body, and in a fixture may be too
  early, which fails with `does not exist`.
- **A copied owner and a written one are the same rows, but not the same session.** Which rows it
  has read already, and whether a transaction is open, can differ. A test that counts statements, or
  locks a row from a second connection, first settles both itself.

A state takes 19 MB of the run's memory (2026-12-30), once a run and not once a worker. One is worth
it where many tests write the same rows, not where a few do.

## Test Run Guidelines

- **Invoke via `./scripts/test.sh`, not bare `pytest`.**
  **The wrapper gives the run a POSTGRES CLUSTER OF ITS OWN** (`balance:X-br-4`, 2026-09-05): a
  container started from the image `scripts/build_test_db_image.py` bakes -- the template already
  inside it -- on a rootless docker daemon, reached over a unix socket in a per-run directory,
  removed on every exit path including Ctrl-C. It exports `TEST_DATABASE_URL` and
  `TEST_ADMIN_DATABASE_URL` at that socket rather than reading them from `.env`, defaults the marker
  expression, and forwards all arguments verbatim.
  **There is no shared-container path and no flag to select one**; a run that cannot reach a
  rootless daemon exits 2 with instructions rather than falling back to the daemon that serves
  production. CI runs the same wrapper, on its runners' own throwaway daemons (see **CI** below).

- **What the private cluster costs.** Measured 2026-09-05 on `tests/test_utils/` (385 tests), same
  host, back to back: 12.7 s against the shared cluster, 14.1 s in a private one with the image
  built and its layers warm, 22.0 s on the first run after a rebuild. The fixed part is the image
  verification (1.4 s, and it runs on EVERY invocation rather than trusting the tag) plus the
  container's whole life -- start, readiness and removal -- at 0.33 s. Quote none of these without
  the date.

- **What a test costs** (step#7589). Processor time a test, its worker's Python and its cluster's
  PostgreSQL together, on 1,559 tests (`SHEKEL_TEST_SHARD=5/20`) at `-n 4`, two runs of each tree in
  turn, 2026-12-29: 279 ms before the step, 204 ms after. Three things made the difference:
  - **A test keeps its connection** (`_shared()` in `app/config.py`). The tests' settings closed it
    at every commit, so a test started about seven PostgreSQL processes, each with empty caches.
  - **The reference ids are read once a worker**, by `setup_database`, and put back from memory
    before each test. Every database of a run is a clone of one template, so they cannot differ, and
    a test that loads others leaves nothing for the next.
  - **PostgreSQL joins in the order a query is written** (`PGOPTIONS` in `scripts/test.sh`). Trying
    the orders cost more than running them over a few rows. A plan a test reads is planned that way.

  **And since 2026-12-30 the seeded owner is copied, not written in each test** (step#7615, What a
  test's database starts from): 194.7 ms a test before, 163.3 ms after, on 782 tests each run one
  after another both ways, one process on a busy computer. A figure here is only good beside the one
  taken with it.

  Tried on the day of step#7589 and worth nothing: autovacuum off, `wal_level=minimal`,
  `shared_buffers` from 32 MB to 1 GB, and freezing the collected tests out of the garbage
  collector. Collecting the whole suite costs each worker 5.5 s, spread over pytest's own work.

- **Container-spawning deploy tests are excluded by default.** The `tests/test_deploy` integration
  tests that drive a real `docker` daemon are marked `@pytest.mark.docker`, and `./scripts/test.sh`
  defaults to `-m "not docker"` so a routine local run never spawns containers on the host's
  production Docker daemon (which the homelab `wud`/`cadvisor`/`alloy` stack watches). CI's shards
  pass `-m ""` to the wrapper, so they still execute them. A `tests/test_deploy/conftest.py` guard
  asks the test cluster's own rule (`scripts/private_cluster.py`'s `daemon`, finding#4423) and skips
  them all, with its refusal as the reason, when a bare `pytest` would put them on a daemon that is
  not rootless outside CI and without `SHEKEL_ALLOW_HOST_DOCKER=1`. It is the only place they skip:
  a test it admits fails when its container, image or `openssl` does (finding#4712, finding#1267).
  Since the wrapper selects and exports an isolated `DOCKER_HOST` itself, the local opt-in is now
  just `PYTEST_MARKER_EXPR=docker ./scripts/test.sh tests/test_deploy/...` --
  `SHEKEL_ALLOW_HOST_DOCKER=1` is no longer part of it and means "accept the churn on the production
  daemon". Measured 2026-09-05: 25 passed, 3 skipped on the rootless daemon against 28 skipped on
  the system one; the 3 were a published-port collision in the nginx fixtures (finding#1268), which
  skipped rather than failed. Measured 2026-12-21: 103 passed, 0 skipped on the rootless daemon, and
  0 of 20 containers publishing `-p 0:443` there failed to start; an nginx image that cannot be had
  skipped the runtime class's 11 tests on the old guard and errors all 11 on this one. Full
  rationale and the daemon-isolation plan: `docs/test-harness-isolation.md`.

- **Full suite:** about 10 minutes for 31,500 tests at 12 workers, the most a run starts. Measured
  2026-12-29 with nothing else testing (step#7589): 31,535 passed in 578 s, for 214 ms of processor
  time a test. It was 13,238 in 349 s on 2026-09-05, and 11,788 in 278-296 s on 2026-08-30.
  **Quote none of these without its date**: the count grows with every card. The wrapper's own
  output is the current measurement.

- **Runs at once share twelve slots and the memory, and need no coordination** (step#7589,
  step#7843).
  - **Correctness is structural** since `balance:X-br-4`: each run has a cluster of its own, so none
    can restart another's or meet it on a database name. It deleted `scripts/suite_slot.sh`, one
    lock a run took by hand for its whole length.
  - **The processors are shared by the test.** A process that runs tests holds one of twelve lock
    files (`tests/_machine_slots.py`) while it starts and collects, and one again for each test. The
    kernel holds the lock, so a killed process has given its slot back and nothing goes stale. A
    test keeps about one hardware thread busy, its own or its PostgreSQL's, so tests take about half
    of this computer's 24, however many sessions run them.
  - **What it replaced:** every run started twelve workers as if it were alone. On 2026-12-24 and
    12-25 the processor was over 80% busy for three quarters of the day, a full run that takes about
    10 minutes alone took up to 63, and healthy tests failed on their time limits.
  - **Three full runs at once, measured 2026-12-29** with the slots: 31,098 passed in each, in 29:38
    to 29:41, no test failing. Never more than twelve slots were held, and over three minutes of it
    the processor was 58% busy at the median. Beside them a 71-test file took 20 s and 51 slow route
    tests 50 s, where alone they took 7 s and 21 s. A program of the desktop's, one thread's
    arithmetic, took 12 ms against 9 on a quiet machine. The same three runs without the slots kept
    the processor 100% busy and it took 51 ms, with one more session testing at the time.
  - **Two cores are left to Josh's own programs** (`scripts/desktop_cores.py`). Twelve tests keep a
    thread of nearly every core busy, and a program that shares its core with a test is slower. So
    the hook that starts a session moves the session off the computer's first two cores, and all it
    runs stays off them. A run of the tests moves itself too, and its database server, which docker
    starts. With this the same program took 9.4 ms beside three full runs, and 9.4 with eight pylint
    processes of a session's beside those; with the pylint processes left free it took 15.9. It
    costs a run about 5%: 3,825 tests took 93 s at the mean of three runs, against 89. Ten slots in
    place of twelve gave the program 10.8 ms and took 97 s. All measured 2026-12-29. A computer of
    fewer than eight cores, as CI's runners are, leaves none.
  - **The memory is shared by the run.** A worker keeps what it loaded until its run ends, whether
    it holds a slot or not, so twelve slots bound no memory: on 2026-12-30 six large runs held over
    50 GB, and the kernel killed the databases of all six. So a run takes a place of its size before
    its first worker (`tests/_machine_room.py`), and waits, in the order asked, while none is free.
    Two runs that name up to 750 test functions may be open (about 1,000 tests; 4.3 GB each at the
    most), one that names up to 4,500 (about 6,000 tests; 6 GB) and one that names more (11 GB).
    Each size has a line of its own, so a small run never waits for a large one. A run that waits
    tests the files as they are when its turn comes, with the packages and the database image of
    when it was started, so its worktree is left alone until it ends. A run in one process, as ten
    tests or fewer are, takes no place and holds about 0.5 GB.
  - **Six full runs started together, measured 2026-12-31** with a release's rehearsal and other
    sessions at work. The first passed 32,261 tests in 29 minutes and held 10.9 GB at the most. The
    other five waited at 0.3 GB each, naming it, and the next began by itself within half a minute
    of its end; the trial was stopped there, the other four still waiting. Until then all six never
    held more than 12.6 GB, the computer always had 16 GB available, and the kernel killed nothing.
    A run of 91 tests started beside them did not wait, and took 35 s.
  - **What a full run's worker holds**, measured 2026-12-31: 157 MB once the app is loaded, 505 once
    it has collected 32,234 tests, and 750 to 810 at the end. That last growth is SQLAlchemy's cache
    of compiled statements. A smaller one is no saving: 100 statements in place of 500 gave back 45
    MB for 5% more processor time, and with 25 the time more than doubled.
  - **What the lines cost**, by a replay of the 13,777 runs sessions made from 12-23 to 12-31: a run
    of up to 1,000 tests waits under a minute at the most, one of 1,000 to 6,000 about a minute on
    average, and a full run ends in 13 minutes on average where it took 15 beside the others. All
    tests together held 23 GB at the most, against 75.
  - **A run whose database goes away stops and says so last** (`tests/_lost_database.py`). A server
    that loses one process to the kernel closes every connection, and a worker never opens its own
    again, so such a run failed each test left: one printed 25,358 lines of errors. Now each worker
    stops at its first failure with the server gone, and one that cannot start for want of a server
    is tried again for some seconds. Below pytest's totals the run's last line says there is no
    result and to run it again, with exit code 2. Tried 2026-12-31 on a run of 1,045 tests in twelve
    workers: with one of its database's processes killed partway it ended in 8 seconds, and in 5
    with the whole container killed partway, as the workers started, or while the run waited its
    turn. A run whose tests had all passed by then keeps its result.
  - The wrapper names the other runs it can see, with their folders. A tree from before the slots or
    the sizes takes none, and runs beside the others.

- **A suite runs what its tree's lock names** (ruling#2828). Each lane has its own venv: `lane`
  builds it as each session starts, and where the tree holds `uv.lock`, outside CI, the wrapper
  replaces an older lane's `.venv` link and runs `uv sync --locked` before each run. The uv is the
  Dockerfile's, as CI's is, never the host's (ruling#4699): the wrapper exports it by
  `scripts/dockerfile_uv.sh`, CI's recipe, into `~/.cache/shekel-uv`, in a directory named by the
  Dockerfile's sha256, and puts it on `PATH` after the venv. So the first run on a Dockerfile asks
  docker for it, and the network where the daemon does not hold its stage; later runs ask for
  nothing. Nothing prunes a directory no tree's Dockerfile names any more (41 MB each, measured
  2026-12-16), or the `new.*` a run killed while it exports leaves inside one, and any of them may
  be deleted: the next run exports it again. Only what the wrapper runs takes that uv. Every other
  run of uv here is the host's: one typed by hand, the tools' own tests (`pytest tools/quill`, the
  commit hook's too), `lane`'s sync, the rehearsal bench and the image scan (ruling#3877). Measured
  2026-11-04, this lock, three runs each: at most 0.04 s when nothing moved and 0.06 s to build one
  with uv's cache warm, both also with no network; uv writes through a link into its target, `rm` of
  the link leaves the target whole, a dangling link makes uv refuse (`File exists`), and with
  `VIRTUAL_ENV` naming another venv uv warns and writes only the project's. The wrapper puts the
  venv first on `PATH` as well, because it finds `pytest` on `PATH`, and a session an older lane's
  start began holds the main checkout's venv first there: replacing the link alone left that
  session's suite stopping at `import valkey`. A lane's commands typed before its first run after
  merging the lock still run its link. CI's install action builds each job's own set, so the wrapper
  leaves CI's venv alone, reading `CI` through `scripts/private_cluster.py`.

- **A passed test's `tmp_path` folder goes as the test ends; a failed test's stays** (step#6327).
  The root `conftest.py` sets it, for this suite and for the tools' own, which read no `pytest.ini`.
  Where: `/tmp/pytest-of-<user>/pytest-<N>/`, under `popen-gw<worker>/` in a run with workers. It
  goes when any worktree's run ends while a folder numbered `N+3` or higher stands, so copy one you
  mean to keep; a killed run's stays until its `.lock` is three days old. A run with a failure also
  keeps the folder of a test skipped in its body or failing as expected, and every
  `tmp_path_factory` folder; a run that passes keeps none. A test that errors in its setup or
  teardown loses its folder, because pytest reads only the test's own result; run it again with
  `-o tmp_path_retention_policy=all`, which keeps everything. Why: `/tmp` may hold 1,048,576 files
  and every worktree shares it. Measured 2026-12-24, full runs live at the same time: one keeping
  every folder, pytest's default, held 81,434 files after 23 minutes; one keeping only failed
  tests', 694 after 53. A file a test makes outside `tmp_path`, by `mktemp` or `tempfile`, is the
  test's or the script's own to remove.

- **First-time setup: none, and a migration needs no manual rebuild.** The template is baked into a
  tagged image whose cache key is derived from every input the build reads, and the wrapper
  re-verifies that image on EVERY invocation rather than trusting the tag -- so a stale or damaged
  one is rebuilt at the door instead of being cloned from for the whole run. See "Building the test
  template" below for the one caller that still runs `scripts/build_test_template.py` directly.

- **Before reporting done:** every batch (or the single full- suite invocation) must end in
  `<N> passed`; any `failed`, `errors`, or `xfailed` lines block the "done" report.

- **During development:** run only relevant test files; targeted runs typically finish in seconds.

- **A run starts the workers its tests can use** (step#7589): one for each 10 tests it names, at
  most 12, and none for 10 or fewer, which run in the one process. `pytest.ini` asks for `-n auto`,
  and `tests/_worker_count.py` counts the tests in the files, folders and names on the command line
  before anything is imported, a parametrized test once. So `-k` and `-m` change nothing, and a run
  that names nothing starts 12. Measured 2026-12-29 against 12 workers: a 71-test file of
  `tests/test_utils` took 16 s of processor time against 37, in the same 8 s; 51 of the slowest
  route tests, a second each, took 36 s against 81 and ran 21 s against 12. On 2,267 small runs that
  sessions made in the week before, by a model fitted to such runs, it costs half and takes as long.

- **Override parallelism:** `-n 0` for single-process debugging, or any number up to 12. More starts
  12 (`--maxprocesses` in `pytest.ini`): a thirteenth worker could only wait for one of the
  computer's twelve slots. The limit holds for a tools package's tests run by hand too, whose `auto`
  is pytest-xdist's own, a worker for each processor.

- **CI: twelve shards, each through the wrapper at `-n logical`** (step#7592; six shards until then,
  plan step `bank_import:X-gy`, rulings R-BI38..R-BI41, 2026-09-22). Each set of files is graded in
  full once, in the merge queue: the first job of `.github/workflows/ci.yml`, `owed`, says what the
  run owes (`tools/ci/owed.py`), and a pull request into `dev` or `main` runs the quick checks
  alone. A full run is `landing` (step X-cx's M2: which change may write a ship marker), `tools`,
  `tax-law`, `lint`, `tests-lint`, twelve `test` shards, `rehearsal` and `image` in parallel, and a
  `lint-and-test` job -- the check the rulesets require -- that needs them all, runs `if: always()`
  and fails closed through `tools/ci/ci_verdict.py`: GitHub counts a SKIPPED required check as
  passing, so it is red unless exactly the jobs owed passed. Each shard exports
  `SHEKEL_TEST_SHARD=<index>/<total>` and keeps the share `tests/_shard.py` assigns: a stable hash
  of each test's node id, so the shards partition the collection by construction --
  **no test may depend on another test's session or process**, since any test can land on any shard
  and any worker (see Cluster-state and process-wide state, below). The weekly `calendar-sweep.yml`
  runs the wrapper too, so every CI run has the one cluster configuration a local run has.
  **Why, measured on the runner in a matched A/B** (draft PR #447, runs 35803297014, 35806759874,
  35808935180): the hosted runner is CPU-BOUND -- 4 vCPUs that are 2 physical cores with SMT, a
  fixed CPU benchmark 1.2-2.1x slower per core than this host, the fleet a mix of EPYC 7763 / 9V74 /
  9V45 and Xeon 6973P. On one 1,230-test slice, arms run in sequence on ONE runner: two or four
  postgres clusters per runner gained 0-7% over one; PGDATA on tmpfs saved 2-11%, and the wrapper's
  cluster (socket, baked image, its flags) 8-15% over the TCP service container; and it ran it at
  `-n 12` / `-n 6` / `-n 4` / `-n 3` in 285.1 / 265.8 / 259.1 / 301.4 s on one runner and 310.4 /
  276.5 / 272.6 / 311.2 s on another. Per-test wall clock scaled with the worker count -- setup plus
  body 0.79 s at `-n 4`, 2.46 s at `-n 12` -- so the single job's 41-61 min (the suite 35-52 of them
  at `-n 12`) was CPU time stretched by oversubscription, not a database or disk defect. Ledger
  **BI-496**'s 5-13x per-test ratio is CONSISTENT with that rather than fully measured: 3.1x from
  the worker count (2.46 / 0.79) times 1.2-2.1x per core is 3.7-6.5x, and the top of the range fits
  SMT and postgres sharing two physical cores, which no arm measured apart. Six shards ran 6.4-9.7
  min per job; their union was the runner's own collection of that tree exactly (15,166 items, none
  in two shards, the container tests included). Twelve shards ran 8.0-15.3 min per job over three
  runs of 2026-12-29 (run 52624487022), 31,131 items in all, their tree's whole collection. Quote
  none of these without the date.

- **Test timeout:** 50 s per test, configured in `pytest.ini`; it covers setup + call + teardown,
  and anything past it raises a timeout error rather than hanging the suite. It is the one limit on
  a test's idle time: the test cluster sets no idle-in-transaction limit (ruling#3027), so a test
  idle on a seed fixture's open transaction is bounded only by this cap. One idle short of it
  passes; one idle past it fails on it, named. The cluster still bounds one statement and one lock
  wait (`scripts/private_cluster.py`, `_SETTINGS`), which raise PostgreSQL's own statement-timeout
  or lock-timeout error in the test.
  **The cap is a hang detector sized to CI's clock, and CI's clock is not this host's.** Measured
  2026-09-22 under the six-shard layout (run 35808935180, five of six shards on the slowest CPU the
  fleet drew, an EPYC 7763): the slowest test was `test_pay_grid_month_kinds.py`'s
  `test_the_semi_monthly_grid_matches_the_listing_on_every_pair` at a 16.16 s call, and the
  settled-bound family (four cases, `filed_acts` = 51 real door calls each, in
  `tests/test_services/test_statement_match/test_reconcile.py::TestTheSettledBoundIsLIFTABLE` and
  `tests/test_routes/test_statement_reconcile.py::TestTheSettledBoundIsWiredToThePage`) 5.1-8.6 s.
  50 s is 3x the slowest (ruling **R-BI41**), the same 3x the cap was sized by before.
  **Its history, for the numbers it replaced:** 30 s until 2026-09-13; then 90 s, sized as 3x the 30
  s that run 34737731259 attempt 1 crossed on an honest test (call cut at 28.06 s) when the single
  job ran `-n 12` on 4 cores -- the twelve full CI runs 34711892311 .. 34737731259 (2026-09-12
  18:40Z to 2026-09-13 04:22Z) took the suite 26:39-47:38 against 6:01-6:07 here, and the family's
  call read 12.7-28.1 s there against 2.3-2.5 s here.
  **A local `--durations` figure is never the basis for a CI budget.** Re-measure from the durations
  table each CI shard prints, never from this host.

## Why the cluster is per-run, not shared

Phase 3b's per-test drop+reclone gives strict isolation at a price PostgreSQL only charges a
LONG-LIVED postmaster, and the price is why `scripts/test.sh` now throws its cluster away after
every run.

**The behaviour.** Over many back-to-back suite runs on one container, full-suite wall clock drifts
linearly -- measured from a freshly restarted container as 71 s, 72 s, 76 s, 81 s over four runs and
220 s at ~50 runs / 37 h uptime, entirely inside `DROP DATABASE WITH (FORCE)`. It is not on-disk
bloat: `VACUUM`, `VACUUM (FULL)` on `pg_database` / `pg_shdepend` / `pg_shseclabel` /
`pg_db_role_setting` and `CHECKPOINT` moved DROP time not at all, and the catalogs are 1 page with 5
live rows even in the degraded state. The accumulation is in shared memory -- the `sinval` queue,
syscache and relcache invalidations every DDL broadcasts, consumed slowly by the long-lived backends
an xdist worker pool holds. Verified by the negative: 5,000 CREATE/DROP cycles through fresh `psql`
connections do NOT fragment (DROP stays ~3 ms), so it takes both halves, many long-lived backends
AND heavy DDL. Only restarting the postmaster resets it.

**Which is why a cluster that lives for one run cannot accumulate any of it.** The wrapper used to
carry a `RESTART_TEST_DB` hygiene restart for this, plus a live-backend probe so the restart did not
kill a peer worktree's run; `balance:X-br-4` deleted both along with the shared container. Do not
restore a shared cluster without restoring the restart, and do not quote the figures above as
current: they were taken at `c1e9c775` (2026-05-20) against ~5,504 tests under `STRATEGY FILE_COPY`,
and the clone now uses `STRATEGY WAL_LOG`. One companion figure is not merely stale but
self-refuting and is WITHDRAWN rather than re-pinned: a CREATE/DROP round-trip "past ~15 ms" was
once offered as the signal to restart, and the same table read 14.6 ms on a freshly restarted
container and 15.6 ms after ONE run -- a cutoff inside one run's worth of movement, which is
"restart every time" wearing the clothes of a measurement.

**Why not just VACUUM the shared catalogs from a sessionstart hook?** Tried; does not help, for the
reason above -- the fragmentation is in shared memory, not on-disk pages.

**Why not switch back to TRUNCATE-based reset?** The Phase 3b move to drop+reclone was driven by
audit-trigger and DDL-state isolation requirements (see
`docs/audits/test_improvements/per-worker-database-plan.md`). Reverting would re-introduce the bugs
Phase 3b fixed.

**The clone strategy is `WAL_LOG`, not `FILE_COPY`** -- see
`tests/_worker_database.py::clone_worker_database` for the measurements that forced it. `FILE_COPY`
forces three cluster-wide checkpoints per drop+create cycle against one for `WAL_LOG`, which costs
nothing on a cluster with `fsync=off` and 20x on any cluster with durability on, including CI until
2026-08-18. The private cluster is started with `fsync=off`, `synchronous_commit=off` and
`full_page_writes=off` copied from the compose file's shared test-db, and that is what makes it
affordable: with docker's default durability the same suite took 753 s against 356 s, because one
drop+create cycle is 1618 ms with fsync on and 31 ms with it off.

**The private cluster's data lives in memory** (step#4640, ruling#4660):
`scripts/private_cluster.py` mounts a tmpfs at its data directory and copies the baked cluster in
before postgres starts, since `fsync=off` stops PostgreSQL's syncs and not the kernel's write-back.
Both figures for the disk are net of its background rate, measured just before each run. Measured
2026-12-15, with the data in the container's writable layer: one full local run's cluster dirtied
500 GB of pages, and the disk took 121 GB. Its data directory peaked at 500 MB, 128 MB of it WAL,
against the tmpfs's 2 GiB cap. Measured 2026-12-16, with the data in memory: that run's cluster
dirtied none, and the disk took 0.09 GB.
`tests/test_scripts/test_the_suite_s_cluster_runs_in_memory.py` asks the cluster itself. The image's
bake runs the same way (`scripts/_bake_container.py`): its container copies the stopped cluster out
of memory before it ends, so a bake's disk cost is the image it saves.

## Optional per-directory batching (historical)

The 8-batch split below was required when the suite was ~28 min sequentially and the 10-min CI
timeout forced sub-batches. At 12 workers (the dated full-suite measurement is under Test Run
Guidelines above) it is **purely historical** -- batched invocations no longer offer any wall-clock
benefit and individual batches finish in seconds, so the bisecting-a-regression and sequential-
debugging scenarios are better served by `pytest <specific-file> -v` rather than a whole batch. The
table is preserved so existing references to "Batch N" in old commits or docs remain decodable; DO
NOT cite these timings in new measurements.

| Batch | Tests | Notes |
|---|---|---|
| `tests/test_config.py tests/test_models/ tests/test_services/` | ~1,740 | includes the Phase 0 harness slice (test_models, 253 tests) |
| `tests/test_routes/test_a* tests/test_routes/test_c*` (includes `test_auth.py`, slowest single file) | ~860 | -- |
| `tests/test_routes/test_d* test_e* test_g* test_h* test_i*` | ~390 | -- |
| `tests/test_routes/test_l* test_m* test_o* test_p*` | ~290 | -- |
| `tests/test_routes/test_r* test_s* test_t* test_x*` | ~690 | -- |
| `tests/test_integration/` | ~220 | -- |
| `tests/test_adversarial/ tests/test_scripts/ tests/test_deploy/` | ~545 | -- |
| `tests/test_audit_fixes.py test_ref_cache.py test_schemas/ test_utils/ test_concurrent/` | ~400 | -- |

Total then, in that era's own figures: ~5,504 tests / ~65 s at `-n 12` via `./scripts/test.sh` (full
suite is faster than the sum of batches because pytest startup + 12-worker bootstrap overhead
amortises over the full inventory rather than paying 8x); DO NOT cite these timings in new
measurements either. `tests/test_performance/` (the audit trigger's overhead REPORT, which prints
and asserts no time) is excluded from the default `addopts` and runs SERIALLY, as CI step 7b runs
it: `./scripts/test.sh tests/test_performance -q -n 0 -p no:randomly --override-ini=addopts=`. The
required check is `tests/test_integration/test_audit_trigger_work.py`, in the ordinary suite.

## Building the test template

`shekel_test_template` is the PostgreSQL template database that
`tests/_worker_database.py::bootstrap_worker_database` clones into a uniquely-named per-session DB
at the start of every pytest invocation (and every pytest-xdist worker within a session). Cloning a
populated template is roughly two orders of magnitude faster than running migrations + audit
infrastructure + reference seed per session, which is what unlocks the parallel and concurrent-safe
test runs documented above.

**One caller runs it, and it is not you.** `scripts/build_test_db_image.py` runs it inside a bake
container and commits the result as a tagged image. `./scripts/test.sh` -- every local run, and
since `bank_import:X-gy` every CI job -- clones from the baked image, so there is no first-time
build to remember and no rebuild step after a migration: the image's cache key is derived from every
input the build reads, and the wrapper re-verifies the image on EVERY invocation, so a key that
moved rebuilds at the door.

**The key is not a function of the migrations alone**, which is why it covers more than
`migrations/`: `_populate_template` re-applies the in-code trigger definitions AFTER
`alembic upgrade`, deliberately, so the latest definition wins over the migration-frozen one.
Editing `app/audit_infrastructure.py` or `app/opening_infrastructure/` changes the template without
touching a migration at all. A key that hashed only the migrations would go stale silently, which is
the one failure mode that corrupts results rather than merely slowing them -- and the verification,
not the key, is the correctness argument.

**Running it by hand** is still the recovery path if you want to inspect the build: it is
idempotent, dropping and recreating `shekel_test_template` on every run, and prints four steps --
drop+create, populate (Alembic chain to `head` + audit infrastructure + reference seed +
`TRUNCATE system.audit_log`), verify (account-type count, audit trigger count, `system.audit_log`
row count), close (`ALLOW_CONNECTIONS false`, ruling#3870). Once closed, the template refuses every
connection, a superuser's included, so inspect a copy:
`CREATE DATABASE ... TEMPLATE shekel_test_template`, as the image verifier does. It reads
`TEST_ADMIN_DATABASE_URL` for the admin DSN (default `postgresql:///postgres`). The cluster must
already hold the `shekel_app` role, which the bake creates before it builds
(`scripts/build_test_db_image.py`). A template built on a cluster without the role carries none of
its grants, and the role tests in `tests/test_models/test_audit_migration.py` then fail.
`SECRET_KEY` is defaulted by the script -- the template DB is never reachable through Gunicorn so
the value is purely scaffolding for app construction.
**The template's NAME is a constant, not a knob**: it was resolved from `TEST_TEMPLATE_DATABASE` so
two checkouts on one postmaster could name their templates apart, and `balance:X-br-4` deleted that
override with the shared postmaster. `tests/_worker_database.py` and this script now spell the same
literal and MUST agree.

**If the bootstrap raises `RuntimeError`** complaining the template is missing or has the wrong
row/trigger count, the error message names the offending count and the likely root cause. Under the
wrapper that should be unreachable -- the image is verified before pytest starts -- so reaching it
means something else supplied the cluster.

## Cluster-state and process-wide state

PostgreSQL has two kinds of state. Per-database state (rows, indexes, triggers, schemas) is isolated
by the per-test clone: two xdist workers writing to `budget.transactions` cannot collide because
each writes to its own database. Cluster-scoped state (roles, tablespaces, replication slots,
cluster-wide settings) is shared by every database on the cluster, so by every worker of the run.

**No test changes cluster state another worker reads** (step#2954). A database is itself a cluster
object, and every test creates one and drops it when it ends, but only under its own worker's name,
`shekel_test_<worker>` (`tests/_worker_database.py`). The prepared states are shared: the first
worker builds each under the run's one lock, and nothing changes or drops it after. The one other
cluster-scoped thing every worker reads, the `shekel_app` role, is created by the baked test-db
image before the template is built (`scripts/build_test_db_image.py`, task#3636), as production's
database container creates it (`deploy/postgres/provision_roles.sh`) before the deploy migrates. It
exists for the whole run, and a test grants to it only inside its own clone, which goes with that
clone. A test that needs other cluster state gets it from the image the same way: changed mid-run,
it races every other worker, and there is no way to keep it on one worker.

**No test checks that the per-test copies are separate, because PostgreSQL refuses every leak**
(ruling#3870). No one can connect to what a test is copied from: the template and each prepared
state have connections switched off, so a test writes only to its own clone. A test's clone is
created with no drop before it and dropped when the test ends, so one left standing makes the next
clone under that name refuse (`already exists`) rather than be reused. A prepared state takes its
name last, once it is whole, so one that a build died making is never found.

**A test's environment never reaches the harness** (ruling#3900). A test may set any libpq setting
(`PGHOSTADDR`, `PGSERVICE`, `PGOPTIONS` and the rest) with `monkeypatch`, as
`tests/test_scripts/test_dev_two_factor.py` does. pytest-flask's autouse fixtures take the shared
`monkeypatch` before `own_database`, so the setting is still in force when that fixture's teardown
drops the test's database. Every clone, drop and catalog read of the harness goes over one admin
connection per worker, opened as `tests/_worker_database.py` is imported, before any test runs.
libpq reads the environment only when a connection opens, so the setting reaches any connection the
test opens itself, and the app's engine **only when it is set before the test's first query**: the
engine keeps its connection to the test's end (step#7589). It never reaches the harness. The
connection is never reopened, since a reopen would read the environment of that moment.

**State a test keeps in its PROCESS is the same.** A module global, a cache or a counter is seen
only by the tests that happen to run on that worker, in whatever order they run, and any test can
run on any worker and in any CI shard. A cost paid once per process belongs in a session-scoped
fixture, as the prepared states are (`start_states` in `tests/_app_fixtures.py`, which keeps what
this worker has built or found of them, ruling#3767).

The suite once kept such tests on one worker with `@pytest.mark.xdist_group` and `--dist=loadgroup`.
pytest 9.2.0 with pytest-xdist 3.8.0 silently stopped honouring them, and the suite failed whenever
the scheduler split a group whose tests collided. The groups are gone, and collection refuses a test
that carries one (ruling#3768, ruling#3814): `tests/conftest.py`'s `pytest_make_collect_report`
fails the file or class holding it, with an error saying where its state belongs. The error names
each marked test, or each class when the mark is the module's own `pytestmark`. A marked class in a
file whose other tests are also refused shows on the next run, once those are fixed, since pytest
collects nothing under a collector that failed. With no `--dist=loadgroup` the marker would keep
nothing together, silently. The refusal is a tripwire, not a guarantee: nothing structural stops a
new test sharing state.

## Zero Tolerance for Failing Tests

When you run the test suite -- targeted or full -- every test must pass. If any test fails, you must
investigate. Do not report "done" while any test is failing.

If a test you did not write is failing:

1. Determine what it tests.
2. Determine whether your changes caused the failure.
3. If your changes caused it, fix your code (not the test -- see CLAUDE.md rule 5).
4. If your changes did not cause it, trace its cause and settle it by CLAUDE.md rule 4. A failing
   test stops a session, so it is fixed now where that is small, and filed where it is not.

Never assume a failing test is someone else's problem. There is no one else.

## Test Output is Evidence

When reporting test results, include the actual output -- pass counts, fail counts, error messages.
Do not summarize "tests passed" without showing it. If output is long, show the final summary lines
at minimum.

## Test Quality Standards

A test that does not verify behavior is worse than no test -- it creates false confidence.

### Route Tests

Route tests must assert **response content, not just status codes.** A 200 means Flask did not
error. It does not mean the response is correct. After the status code, assert: correct records
present, financial amounts correct, right template rendered, expected HTML fragments in HTMX
responses. For JSON, assert structure and values. For form submissions, assert database state
changed correctly.

### Service Tests

Service tests must assert **computed values with exact expectations.** Do not assert `result > 0` or
`result is not None` when you can compute the expected value by hand. For financial calculations,
every test should include a comment showing the arithmetic that produces the expected value.

### Edge Case Tests

Edge case tests must assert the **specific edge behavior**, not just that the function did not
crash. A test for "zero amount" must assert what happens with zero, not just that no exception was
raised.

### General Test Requirements

- **All tests need docstrings** explaining what is verified and why.
- **Tests must be independent.** Each test sets up its own preconditions. No ordering dependencies
  or shared mutable state between tests.
- **Test the behavior, not the implementation.** Assert what the function produces, not how it
  produces it. Implementation-coupled tests break on every refactor.

---

## The ambient clock and the ambient calendar

**Depth, pitfalls and how to read a failure from either gate: `docs/test-suite-clocks.md`.**

**A test that passes on some days and fails on others is not a flaky test. It is a broken test with
a schedule.** Every "flake" this suite has produced has turned out to be one of the two couplings
below, and each was diagnosed only after it blocked a merge gate. Both are cheap to avoid and
expensive to find.

### 1. Use the APPLICATION's clock, never the process's

`date.today()` reads the PROCESS timezone. The application's civil day is
`app.utils.dates.display_today()` (`America/New_York`). The image pins `TZ=America/New_York` (its
`Dockerfile`), so production and the dev stack run it and the two agree there.
**CI runs `TZ: Pacific/Kiritimati`, in every job**, where the process date is a day ahead of the
app's for eighteen hours out of every twenty-four, and a test that mixes them fails.

> **Whenever a test builds a date that the application will compare against its own "today", the
> test must use `display_today()`.**

That covers an `entry_date` posted to a route (`entry_service._reject_future_entry_date` refuses
anything after `display_today()`, ruling R-M), a pay-period window that must contain the day
`get_current_period` looks for, an anchor's `observed_on`, and any assertion on a date the app
derived. The examples below all failed CI on 2026-08-01 and none was reproducible in a dev shell
(step#1034 deleted `test_c19_credit_payback_unique`, leaving `test_card_writers_at_once`):

| site | was | is |
|---|---|---|
| `test_c19_credit_payback_unique/test_the_writers.py` -- posted `entry_date` | `date.today()` | `display_today()` |
| `test_c19_credit_payback_unique/_helpers.py` -- period window | `date.today()` | `display_today()` |
| `test_optimistic_locking_c18/_helpers.py::_make_entry` | `date.today()` | `display_today()` |
| `test_account_anchor_invariant.py` -- signup period | `date.today()` | `display_today()` |

**Do not "fix" this class by setting CI's timezone to `America/New_York`.** That hides the coupling
instead of removing it, and the coupling is what breaks the moment any environment differs.

**How to check your work:** run the files whose tests build or compare a date with the process clock
shifted off the display clock. They must pass unchanged. The merge queue runs the whole suite that
way before anything lands in `dev`, so a second full run here would repeat it: sessions started 86
of them in the week to 2026-12-29 (step#7589).

```bash
TZ=Pacific/Kiritimati ./scripts/test.sh tests/path/test_file.py  # process date a day AHEAD
```

**This is a gate, not a suggestion.** `ci.yml` sets `TZ: Pacific/Kiritimati` for every job
deliberately, so the process date runs a day ahead of the app's for eighteen hours out of every
twenty-four and the coupling fails on most runs rather than on the four-hour window that let three
of these reach `main`. Never "fix" a failure there by setting CI's zone to `America/New_York`.

### 2. A fixture must not depend on WHERE IN THE CALENDAR it runs

Deriving fixture dates from "today" makes the SHAPE of the fixture depend on the date the suite
runs. Findings N-131 (six cross-page tests failing on the last days of a month), N-132 (fixtures
separating events by hours against a rule that reads civil days), R8 (an offset that silently became
a duplicate of its sibling) and the 2026-08-01 loan failures are all this.

The 2026-08-01 case is the clearest: a fixture originated a loan at the current period's start with
`payment_day=1`, and its own docstring promised *"clean past: no overdue installment"*. Whether that
was true depended on the day of the month --

- on the **1st** the first installment fell on today, where `balance_at` reads the ledger
  (`balance_at/_positions.py`) and the committed schedule shows the post-payment projection;
- on the days **between the 1st and the month's first Monday** it was overdue and unpaid, so the
  fold pays nothing for it (D1 / B-9) while the schedule still lists it -- and every later row
  diverges.

**State the property the fixture needs, then construct it so the property holds on every calendar
day**, rather than deriving from today and hoping. Pin the read
(`BalanceContext.build(user_id, as_of=...)`) to a date the fixture itself controls, and derive the
other dates from THAT.

Two shapes worth naming because both shipped:

- **Never `date.replace(year=...)`.** On 29 February it raises
  `ValueError: day 29 must be in range 1..28`. Use `app.utils.dates.add_months(d, 12)`, which clamps
  to 2029-02-28.
- **Never hard-code a date that is "in the future".** `target_date=date(2027, 6, 1)` stops being in
  the future on 2027-06-01, and the test that depends on it starts failing that morning. Derive it:
  `add_months(display_today(), 10)`.

**The gate:** `.github/workflows/calendar-sweep.yml` runs the whole suite weekly as if today were a
leap day, both sides of a year boundary, a month end, and the first of a month. Run one locally with

```bash
SHEKEL_FAKE_TODAY=2028-02-29 ./scripts/test.sh
```

The day it names is the whole run's: PostgreSQL, pytest and each program a test starts read one
clock (`scripts/moved_clock.c`), as they do in production.
**So no test is left out of the sweep, and a failure there is a fault to put right**, in the app or
in the test. What still keeps the real day, a file's times first, and how to read a failure:
`docs/test-suite-clocks.md`, sections 5 and 7.

---

## Problem Reporting Protocol

You are the only automated safeguard this project has. If you see a problem and say nothing, that
problem ships to production.

### What to Do With One

CLAUDE.md rule 4 says it: trace the problem until one sentence says who meets it, doing what, and
what they then see, lose or pay, and do what the rule says of that. State it first in a report,
never at the end of a long message.

### What You Must Never Do

- Say "this test was already failing" and move on.
- Say "this is unrelated to my changes" without investigating and reporting.
- Say "tests pass" when any test failed.
- Treat a pre-existing bug as acceptable because it predates your work.
- Assume the developer knows about a problem. If you are not certain, tell them.
