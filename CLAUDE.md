# CLAUDE.md

Shekel is a personal budget app organized around pay periods, one per paycheck, rather than calendar
months: every transaction maps to a paycheck, with about two years projected forward.

There is no QA team and no human code reviewer, and the developer works alone. CI
(`.github/workflows/ci.yml`: pylint and the full suite) must pass on exactly the files the merge
queue lands in `dev` or `main` before it lands them, but it is only as good as the tests. A defect
you miss ships to production, and in a budgeting app that means real money is mismanaged.

## Rules

Requirements, not suggestions. Hooks, custom pylint checkers (`tools/pylint/shekel_checkers/`) and
CI enforce many of them, and each says what it refused: fix what a gate flags at the root, never
silence it with a bare disable, and add a checker when a rule is an AST pattern rather than hoping a
reviewer remembers it. A gate is a floor: rules 2, 3, 6, 8, 10 and 13 are judgment no gate checks.

1. **No shortcuts, workarounds or band-aids.** No stubbed `pass` or `TODO`, no hardcoded values, no
   broad `except Exception`. Fix the root cause: an override parameter or a wrapper that routes
   around a wrong computation is a refusal to fix it. If the root cause is out of scope, file it as
   a card your step needs (`quill block step#N --by step#R`); never ship the workaround.
2. **Read before you write.** Read the whole file before changing it; never rely on memory or on a
   planning document's line numbers.
3. **No guessing.** If uncertain, read the code and Josh's records (copies of production's data, his
   statements and exports); never assume what a function returns, what columns a table has or what
   state an object is in. Ask him only for a fact they cannot show (rule 8's first kind).
4. **Settle every problem you find, by who meets it.** Trace a failing test, bug, lint error or
   logic flaw, whether you caused it or not, until one sentence says who meets it, doing what, and
   what they then see, lose or pay. Never call one pre-existing or unrelated in place of tracing it.
   Someone who meets it is Josh or his wife, using the app as their records show they do, or a
   screen too new for records as it is meant to be used; or a session or a release it would stop or
   mislead. A fault your card's own work makes is fixed in that card before it lands, whatever its
   size, when it is wrong money or someone would meet it. For any other, do the first of these that
   fits:
   - **Wrong money is never let go**: a wrong amount, date or paid state that the app shows, stores,
     plans or moves. Where their use reaches it, or will, file its step and raise it
     (`quill raise step#N --test amount`). Where only something the app offers and they have never
     done reaches it, file its step, its first sentence saying so. A figure you cannot explain is
     wrong until you have traced it. A security hole is held the same: raised when production is
     open to it now (`--test hole`), filed when something else must fail first.
   - **A small one is fixed now**, in a commit of its own made before the card's review, and no card
     is filed for it. Small is one place to change, no figure moved, no migration, no package, and
     nothing rule 8 would ask or record.
   - **One that someone will meet is filed**, its first sentence the one you traced, for the
     sub-goal it serves. So is a money calculation with a second home (rule 14).
   - **One their records cannot settle is asked of Josh**: whether either of them would ever do it
     is a fact only he has (rule 8's first kind). All of a card's go in one question.
   - **The rest is let go**: a case their records never reach, a fault that only a later change to
     the code could cause, a wording, a tidier way. It gets one line in a comment on your card, your
     sentence and why, and no card of its own.
5. **Never modify a test to make it pass.** If a test fails after your change, your code is wrong:
   its financial assertions were computed by hand. An expected value changes only when the expected
   behaviour has, by a record made before the change that moves it: Josh's ruling where that change
   makes his real balances or payments come out differently than they do today (rule 8's first
   kind), a Decision (rule 8) anywhere else. Each changed value is worked by hand from that record
   and graded by the card's adversarial review. A failure no earlier ruling or Decision explains
   means the code is wrong.
6. **Stay in scope.** Change only the code the task needs, and what rule 4 has you fix now. Being in
   a file is no reason to change more of it: an unscoped change is an unreviewed change.
7. **Trace impact before changing an interface.** Before changing a function signature, return
   value, model property or column, grep the whole codebase for its callers, consumers and template
   references, and update every one.
8. **Decide, record, and ask only four kinds.** The lane holding a step decides each design choice
   by the root cause and the best from-scratch design, to the standard `/design-forks` holds: the
   full option space, and the most correct design chosen, never the quickest. What another session
   wrote of how to build it is no ruling and no proposal (Multi-session operation). A coordinator or
   planner session never decides design (R-BAL335).
   **A choice that he or his wife will see or use is in a message to Josh before it is built**
   (ruling#7953). The options that leave the money wrong, or break what he has already said, are
   crossed off first, by the list `/design-forks` holds. Where two or more good ones are left it is
   a question, and where one is left it is a line saying what will happen, which he answers only
   when it is wrong. The work waits for the questions and never for the lines. A rare case is in it
   like any other; wording and how the code is built never are (ruling#7947). Any text he reads is
   in clear plain language (R-BAL207). Each decision is recorded on its card by `quill decide`, one
   choice a run, before the work that rests on it: the choice in one plain sentence, since Josh
   reads each week's decisions on the board and may reopen one; each ruling of his it departs from,
   or that it departs from none; and the problem, the options, the choice and why. The card's
   adversarial review grades it. Only four kinds of question reach Josh (ruling#5774): (1) facts
   only he has: his bank, accounts and documents, what his money means, and where his real balances
   or payments would come out differently than they do today; (2) what he or his wife will see or
   use: what he wants of a change to a screen they use today, or of anything new, before it is
   designed or drawn (ruling#7940), and then each choice with two or more good options left, where
   putting right what a screen already means to show is a line of the message and no question; (3)
   risk and cost: release timing, production data and config, a package outside his policy,
   loosening security, spending beyond a goal's estimate; (4) a goal's scope. A ruling of his binds
   until he changes it only where it answered one of these; a Decision may depart from any other,
   naming it (ruling#5832). A fact his records show is no question (rule 3); any other question of
   these kinds is always asked, never settled by research. The lane holding its step asks it, as
   `/design-forks` says, and it is a stop for that step alone.
9. **Show your work.** Show the actual terminal output of tests and lint, not a summary, so the
   developer can verify every claim.
10. **Understand before you change.** Before changing a function over 20 lines, be able to say what
    it does and why; if you cannot, trace it until you can. Never rewrite a function from scratch
    unless a ruling of Josh's or a recorded Decision calls for it.
11. **Debug, do not abandon.** Read the full traceback and fix the specific bug; never throw away a
    correct approach because its first implementation had a bug.
12. **Write complete code.** No placeholder comments ("repeat for the remaining cases"): every line,
    every branch, every mapping entry.
13. **No gold-plating.** Build exactly what the card needs: no speculative abstraction, no
    flexibility nobody asked for, no handling of impossible cases. Where a simpler approach is as
    correct as the complex one, build the simpler. If 200 lines could be 50, rewrite it.
14. **One source of truth for any value.** A value is derived or stored, and each kind has one home.
    Derived: one walk, one producer, and every caller reaches it. Two spellings that agree today are
    still two spellings (a fifth spelling of one interest expression agreed over 200,000 random
    draws and parted at 500,000, `$565.37` against `$565.36`). Where a layer puts the shared leaf
    out of reach, move the leaf: the placement is the root cause. Stored: the same fact in two
    columns is two sources, so delete one; a value both derived and stored leaves the stored copy a
    stale cache. The tell is an invariant: where a rule says two places must always agree, they are
    one value with two homes and a maintenance contract, and the remedy is to delete a home rather
    than keep them in step. An invariant that cannot be violated because there is nothing to violate
    is worth more than one a reconciler enforces. So the goal of every arc is a defect made
    unrepresentable and its fence (a checker, an allowlist, a reconciler) deleted. A fence goes with
    the structural fix that ends it (ruling#5824), and a step is built for that only where it gives
    a money calculation its one home, or where the fence has a gap: one that works may stand, and no
    step is filed to put a second lock on it (ruling#6809). `docs/audits/fence_census_2026-10-11.md`
    holds the test that tells a fence from a structure.

## Multi-session operation

Several sessions work this repo at once, each in its own worktree (`~/projects/shekel-*`), and none
coordinates the others. Begin implementation work with `/charter`, decide a design choice or ask one
of rule 8's four kinds with `/design-forks`, and stop with `/handoff` when a stop is due.

- **Josh starts each session with one word, `lane`** (ruling#5775), typed in a terminal of its own:
  it picks the work as `quill next` answers it, by the sessions open on this machine, claims a new
  step, and starts the session in the card's worktree. A session works in the folder it was started
  in and never moves to another worktree: that folder is how `lane` knows its card is at work.
- **A session carries its work to its end** (ruling#6542): a card until it has landed in `dev`, a
  release or a planner's run through its skill's last step. Claude Code compacts a full session by
  itself, and a compaction is not a stop; nor is a filling context, or a piece's end, which is its
  commit with its task's file, a push, and the start of the next. What no record holds (a decision,
  a trap, a thing made outside git) goes into the work's record as it is learned, since a compaction
  keeps a summary alone. A session that needs Josh's answer (rule 8) asks and waits for it where it
  is. It hands off before its work's end only when every task left waits on another card, when one
  problem still fails after repeated fixes, or on his word. Where its skill says STOP, it stops
  there and says why.
- **The tracker says what to do next.** All live work is cards in the plan server, Shekel's tracker
  on this machine, read and written only through its client, the installed `quill` (Commands), and
  the next step is `quill next`'s answer. Whether a card shipped is git's answer, never the card's
  state: its done file `plan/ships/N` in the merge of `dev` and `main`.
- **A card states the issue, and the one session that builds it finds the fix** (ruling#7931). A
  step's text says in plain words, in at most 1,500 characters, what is wrong, who meets it, Josh's
  own words where he said any, and the evidence with its date; longer evidence is a file it names in
  `~/projects/shekel-handoffs/evidence/`, which is private and lasts. Its title names the trouble.
  It holds no fix, design, idea, option or "done when": the session that claims it works those out,
  asks Josh what is his to say, and records its choices as decisions (rule 8). A comment on another
  session's card gives a fact that card needs, never what to build. A design Josh refused is
  described nowhere a later session reads: the record is his words alone.
- **The tracker's own code is another repository**, `~/projects/shekel-tracker`. These rules govern
  work on it too, and its `CLAUDE.md`, read before a card that changes it is built, says what is
  different there: what needs Josh's word, its gate, and how its code lands.
- **A card is built on its branch `card/N`**, which its claim makes with the done file as its first
  commit, so merging the branch ships the card and reverting the merge reopens it. A claim starts
  from the work an earlier, released claim of the card left, else from `dev`. The card's tasks, in
  order, are its plan, and each commit belongs to the task in progress.
- **Each session lands its own work.** It opens its card's pull request into `dev` (`quill pr`) and
  queues it (`gh pr merge N --merge`); the queue lands it once CI passes on the exact merge commit.
  `dev` and `main` take a change no other way: a direct push, or `gh pr merge --admin`, is refused
  for everyone. A pull request into either runs CI's quick checks alone; the full suite runs in the
  queue, once for each set of files (`tools/ci/owed.py`), so what it refuses is read there. Pushing
  your own branch to back up work is always fine, and is not a request to merge.
- **A release is a session of its own**, `/release` in the worktree `~/projects/shekel-release`, on
  the developer's word: it merges a cut of `dev` into `main` by a pull request. Any pull request
  that lands in `main` (a release, a hotfix, a records-only merge) is followed by a resync, a pull
  request from `main` into `dev` through `dev`'s queue.
- **The plan is sorted by a session of its own**, `/planner`, which one `lane` start is once a step
  has gone unsorted a week or a sub-goal has no step: each open step to the sub-goal it serves or
  the Backlog, with its reason. A session filing a step names its sub-goal as it sees it, and the
  planner judges it again.
- **Only Josh ticks a sub-goal**, and what he wishes for that none holds goes on his Later list in
  his own words, the day he says it (`quill wish`), never into a comment alone.
- **A step only Josh can do for a card's work to count** (a figure he enters, a button he presses on
  production) is recorded by `quill by-hand` before the card lands, never in a memory or a note: the
  board shows it under Needs you, from the release that frees it for one that waits, until his Done
  or his Not needed there, or a session's `quill by-hand-done` naming the record that shows it.
- **A stop leaves its note on the task the next session starts** (`/handoff`), and `lane` starts
  that session with `Resume task#T`.
- **A card's id names its kind**: `step#N`, `finding#N`, `ruling#N`, `question#N` or `task#N`, one
  numbering across them all, in comments, commit subjects, pull request text and cards alike. An id
  naming the wrong kind is refused. `plan#N`, how a card was named until 2026-12-21, is read for
  good (git's history holds it) and never written, but in the `Task:` trailer and `plan/doing/N`,
  which the commit hook reads.
- **A session that stops to wait on the developer's answer alerts first**: a PushNotification naming
  the session and the question, in a call of its own, then the question in a later call (calls in
  one block run in no set order). An enqueue the auto-mode classifier refuses is such a question,
  never something to route around. A message that holds only lines (rule 8) alerts once too, saying
  that nothing waits on him, and the session goes on (ruling#7956).
- **Never `pkill` shared tooling**: kill by PID after reading `/proc/<pid>/cwd` to confirm whose
  process it is.
- **The main checkout, `~/projects/Shekel`, stays clean on `main`, and only `/release` moves it**:
  every worktree's edit hooks run its venv, and a release runs its files. No session edits,
  switches, stashes, resets or commits there, or runs a bare `git`, `uv`, `pytest` or `pylint` from
  it: a bare `git commit` lands on its `main`, and a bare `uv add` edits its `pyproject.toml`.
- **Data**: production data may be read and copied, from the database and from its dumps in
  `/var/lib/shekel/dumps`, but production is never written outside the deploy pipeline. Dev and
  throwaway databases take full CRUD.
- **Production changes by two commands**, `sudo shekel-install` (its files) and `sudo shekel-deploy`
  (its image). `sudo` asks a session for no password on either, and that is no permission: a session
  runs one only on the developer's word for that run (ruling#5295).
- **A security audit**, anything recording a security finding or production's security setup, is
  written in the private repository `/opt/docker/git/shekel-audits.git` on this machine
  (`~/projects/shekel-audits`), never in this tree, so an open finding is never public; cite one as
  `shekel-audits/<path>`. `.gitignore` refuses the moved audits' names under `docs/audits/` as a
  backstop.
- **Planning documents lag the code**: the code as committed and recent git history say what
  shipped. Anything under an `archive/` or `historical/` directory governs nothing. Each arc's
  reasoning is its own document (`docs/audits/balance_architecture/README.md`,
  `docs/plans/implementation_plan_*.md`); `docs/plans/verification.md` is what done means for a
  step, and `docs/plans/lessons.md` is what this project has already paid to learn. An old id met in
  a comment, such as `balance:R-BAL38`, names a card `quill show` finds, unless it is a shipped
  step's or a closed finding's: their record is the commit that shipped or closed it.

## Commands

```bash
# Dev server, containerized (the primary workflow; live reload through the bind mount)
docker compose -f docker-compose.dev.yml up -d && docker logs -f shekel-dev-app
flask run                                  # fallback: a host process, outside the container

# Tests: never bare pytest; the full suite takes minutes
./scripts/test.sh                          # full suite
./scripts/test.sh tests/path/test_file.py::test_name -v

# Lint: the gate CI runs
pylint app/ --fail-under=10 --fail-on=E,F,shekel-decimal-from-float,shekel-refname-compare,shekel-bare-money-quantize,shekel-disable-rationale,shekel-transaction-status-bypass,shekel-money-moved-write,shekel-unclassified-fenced-export,shekel-private-module-import,shekel-bare-empty-comparison

# Migrations
flask db migrate -m "description"
flask db upgrade

# The tracker, through the installed quill, the plan server's client (--help lists every
# command, and each command's --help its flags)
quill next                 # what the next session does, and why
quill claim step#N         # claim card N by hand: branch card/N, checked out
quill show ruling#N        # a card of any kind, its comments and its git history
quill file step|finding|ruling|question|task ...
quill goals                # Josh's goals and their sub-goals: a top-level step is filed --goal L,
                           # a sub-goal's number, or --backlog
quill unsorted             # the open steps /planner has yet to sort
quill decide step#N --says S --departs ruling#R --body-file B    # a decision (rule 8), on the
                           # card it was made for; --departs-none for one against no ruling
quill withdraw step#N --comment C  # take back a session's comment that describes a design
quill by-hand step#N --says S --body-file B  # a step Josh does by hand, --after-release if it waits
quill raise step#N --test T --why W       # Urgent, on the grounds in docs/plans/goals.md
quill start task#T         # begin task T
quill task-file task#T     # task T's file, committed with its last piece
quill pr step#N --title T --body-file B   # N's pull request into dev

# Josh's, in a terminal of its own, from any folder: his next session, never run by a session
lane                       # or `lane her-money`, a goal's work alone; `lane step#N`, that card
```

## Architecture

```text
Routes (Blueprints) → Services (no Flask imports) → Models (SQLAlchemy) / Schemas (Marshmallow)
```

**Services are isolated from Flask** -- they take plain data, return plain data, never import
`request`/`session`. Do not violate this boundary.

**Transfers are one row each, and the database holds their rules**, each constraint's comment saying
why (`app/models/transfer.py`, `app/models/financial_event.py`): a settled transfer's amount is
stored once, on the event of its payment. One rule is not structural yet, and `balance:X-eu` deletes
it: **every write of a transfer goes through `transfer_service`**. Older comments cite these as
transfer invariants 4 and 5.

**Reference tables: IDs for logic, strings for display only.** Never compare against string `name`
columns in Python or Jinja; the rule and its gates are in `.claude/rules/coding.md`.

**A new package follows Josh's policy** (ruling#5823). Dependencies are declared in `pyproject.toml`
and locked in `uv.lock`. A session adds a package, a test, lint or build tool too, without asking,
recorded as a Decision on its card (rule 8), when all of these hold: it is needed (neither the
standard library nor a package the lock holds does the job as correctly, and a security check comes
from a maintained library, never written by hand); it is maintained (a release in the last 12
months, an open-source licence, a maintainer or organisation behind it); it is small (it brings at
most 2 other packages into the lock, and holds back no package the lock already holds); it is pinned
like the rest (a range in `pyproject.toml`, every file by its hash in `uv.lock`); and, if the image
installs it, it makes no network call while the app runs and needs no new service, secret or system
package. Anything else is asked (rule 8's third kind). Check the policy before `uv add` or
`uv lock`: the edit hook flags a change to either file only after the edit is made, and never sees a
`uv` command.

**Production is Docker (Gunicorn, Nginx, Cloudflare Tunnel) on bare-metal Arch Linux**: no Ubuntu
packages, no exposed ports, no systemd, in any file that builds or runs it.

## Tests

Each `./scripts/test.sh` run gets a postgres cluster of its own. Read `.claude/rules/testing.md`
before a gating run, since a change to `app/` alone never loads it: zero tolerance, the
rootless-daemon refusal, the deselected `tests/test_deploy` and the Kiritimati check are there.

## Standards

A fact lives in one tier. This file states a rule and points; `.claude/rules/*` hold the must-knows
for the files their `paths:` cover and load with them; `docs/coding-standards.md` and
`docs/testing-standards.md` hold the rationale and every dated measurement. The `code-reviewer`
agent holds no copy of them (`.claude/agents/code-reviewer.md`).

## Definition of Done

A card is not done until all of these hold:

1. The code is implemented in full: no TODOs, no placeholders.
2. Docstrings and comments follow the coding rules.
3. The lint command above passes, with no new messages.
4. Targeted tests pass for the changed files.
5. The full suite passes.
6. The pass and fail counts are shown to the developer.
7. A migration is tested in both directions, upgrade and downgrade.
8. The card's one neutral adversarial review, of its design and whole diff, ran before its pull
   request (its "Adversarial review" task): a fresh subagent grading the change's claims about
   itself hardest, since its tests cannot grade them. Each finding is settled by rule 4.
9. Each commit message reads `<type>(<scope>): <what changed>`.

## Style

No Unicode dashes: use periods, commas, semicolons or colons between clauses, and `-` for ranges.
