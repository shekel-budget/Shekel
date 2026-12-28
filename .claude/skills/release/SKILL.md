---
name: release
description: >
  Ship dev to production on Josh's word: pin the cut, judge it with tools/release, compare
  every stored row and every figure and run each money mover's kit on a same-day production dump,
  ask Josh to approve, merge into main, deploy after his "Logged out, deploy now", verify, record
  and clean up. Invoke only when Josh says to release. Not `quill release`, which deletes a card's
  claim.
---

# /release: ship dev to production

Card `step#9` (X-cx L9a). The rules are Josh's: he approves each release ONCE, by the approval
question of step 5 (R-BAL217, R-BAL279); a deploy waits for his answer at step 10 (R-BAL279); a
refused release names the rule and offers the newest earlier cut that passes (R-BAL280); a money
mover is rehearsed by its card's kit or refused, and every other change to what the image ships is
NAMED unrehearsed in the approval question until the general kit exists (R-BAL281, the interim as
he confirmed it 2026-10-13). A migration needs no kit: every release runs production's deploy step
and the cut's on the same-day dump and compares every stored row, which rehearses each migration
the cut adds (ruling#2873, ruling#3200), and compares every figure the two versions show from it
(step#6262). `tools/release` is this skill's tested half;
everything with a person or a judgment in it is here.

## 0. Before anything

- Run only when Josh says to release.
- Run as a fresh session's whole work in the release worktree, `~/projects/shekel-release`: the one
  worktree that holds `dev`, used for nothing else (ruling#1829, ruling#1838). Josh starts it with
  this line in a new terminal, which brings its `dev` up to GitHub's BEFORE the session starts,
  because a session reads its hooks from its own worktree when it starts (measured 2026-10-26):

  ```bash
  cd ~/projects/shekel-release && git fetch --prune origin && git merge --ff-only origin/dev && { [ ! -L .venv ] || rm .venv; } && uv sync --locked && claude "/release"
  ```

  It runs this skill to the end and stops. A session building a card does not run it: it gives Josh
  that line and does not start the release. The worktree is made once, by `git worktree add
  ~/projects/shekel-release dev` (git refuses while another worktree holds `dev`), and that line
  keeps its venv its own, on `dev`'s lock (ruling#2828): it removes a link an earlier release
  left, as `uv sync` writes through one into the main checkout's venv. Never in `~/projects/Shekel`
  (CLAUDE.md, Multi-session operation): step 8 alone moves it, and step 11 runs its
  `deploy/verify_prod_deploy.sh`.
- **Each answer of Josh's goes into `$R/answers.txt` before anything is done on it**: his words
  exactly, with the step, the time, what he was asked and, for an approval, the cut. After a
  compaction, or in a resumed run, an approval counts only as that file already holds it: one that
  is not there is asked again, and never written in from the summary. His word to release needs no
  line: `current.sh` exists because he gave it.
- **A compaction is not a stop here either** (ruling#6542), but only the first part of this skill
  comes back after one. Invoke `/release` again, read `current.sh`, `answers.txt` and what else `$R`
  holds, and go on at the step they show; the start block below is not run again. Before an act
  that changes anything outside `$R` (a push, an enqueue, an install, a host step, a deploy), read
  whether it already happened, in its output file and in the thing it changes: one that did is not
  done again.
- **Production changes by two commands**, `sudo shekel-install` and `sudo shekel-deploy`
  (`docs/runbook/2_deployment.md` 2.1), which a session runs only on Josh's word: his "release" for
  step 4's dump, his approval at step 5 for the rest. The `sudo` rule asks no password for either.
  One that asks means this session is older than the account's group: the developer logs out of
  the desktop and in again, and the run resumes in a new session. Every other `sudo` line is
  Josh's to type.
- **Before step 1, read `docs/runbook/2_deployment.md` 2.6 at `origin/dev`**
  (`git show origin/dev:docs/runbook/2_deployment.md`). Where a subsection of it, for a card this
  release carries, says how its release runs, its words win over the steps here.
- **The auto-mode classifier can refuse an act outright, even one Josh's word already covers**
  (10-20: inside the approved release, a copy into production's folder as 'Production Deploy';
  after it, a repository settings change as 'Permission Grant'; and under his standing merge
  grant, an enqueue into `dev`'s queue as 'Merge Without Review', where the release's own enqueue
  passed). Each refusal is a question to Josh for that one act, its alert first; never route
  around it.
- **Each Bash call is a fresh shell**: no variable or `source` carries to the next call, and the
  working directory may not. So the run keeps its values in ONE file,
  `~/projects/shekel-handoffs/releases/current.sh`; every block below starts by sourcing it and
  moving to the worktree, and each value a step learns is appended to it (a later line wins). Python
  is the venv's by path, `.venv/bin/python`: a bare `python` lacks the app's packages and crashes
  (trap gg).
- **A block refuses a run value it reads but no step wrote.** Its first line names `W` as
  `cd "${W:?}"`, and its second line names every other value it reads, as `: "${R:?}" "${PR:?}"`;
  a block you compose from this skill's prose opens with the same two lines. An empty or missing
  value stops the whole call at that line, naming it (`PR: parameter not set`, exit 1), so nothing
  after it runs. Name values on that line only: inside `$(...)` or a redirection's file name the
  same expansion fails just that one command, and the call runs on. A value is missing when the
  step that appends it has not run, or ran in the same call AFTER the source line (10-14: a `PR=`
  append and step 6's watch block run as one call read an empty `PR`, and `gh pr checks ""` fell
  back to the current branch's pull request): run the appending step in a call of its own first.
  It is never an earlier run's value: every run ends by moving `current.sh` into its record (step
  13), and the start block refuses while one exists (a run that never got there). Two blocks are
  exempt from the first-line rule: the start block and step 13's move, which source no `W`.
- Read every exit status UNPIPED: `cmd > "$R/file.txt" 2>&1; echo "exit=$?"`. A pipe reports its
  last command's status, not yours.
- The long waits (the pull request's checks and main's CI, whose test shards took 8-12 minutes on
  10-13) outrun one Bash call's 10-minute limit: run each in the background and read its file when
  it ends.
- **A watch's exit is not its run's verdict** (finding#2950: on 11-05 `gh run watch
  --exit-status` exited 1 on a GitHub 504 while its run went on to pass). Each block that watches
  a run reads the run itself after the watch, as `<status> <conclusion>`: `completed success` is
  green, `completed` with any other conclusion is the run's failure, and anything else (a status
  still running, or no line, the read itself failing) means the watch ended early, so run the
  block again. A pull request's checks are read the same way by `gh pr checks` without
  `--watch`: exit 0 every check passed; 8 one is still pending, the watch having ended early; 1
  one failed, as its file shows, or, with no failing check in it, the read itself failed. On 8
  or a failed read, run the block again.
- Production figures (counts, balances, day counts, dates measured in production) stay out of
  commit messages and rulings (R-BAL132); the record lives outside the repository.
- Each question to Josh is an AskUserQuestion that stands alone (the text before it may never
  render), plain words before ids, and its alert goes first (CLAUDE.md, Multi-session operation).
- A run that ends early after a kit ran (a STOP, or "Not now" at step 5) still runs step 12's
  census (without `--release-branch` when no branch was pushed) and writes step 13's record. A
  kit that FAILED is left out of that census (no `--kit` for it), so its clones and worktrees list
  as `other` and stay for its lane to read; the record names them. A run that stopped after
  opening its pull request names the PR and the release branch in the record and leaves both
  open. Every run, however it ends, ends with step 13's last act: `current.sh` moves into `$R`.

Start the run from the session's worktree (a resumed run, step 1's case, copies its record's
`current.sh` back instead):

```bash
[ ! -e ~/projects/shekel-handoffs/releases/current.sh ] \
    || { echo "an unfinished run: $(head -n 1 ~/projects/shekel-handoffs/releases/current.sh)"; exit 1; }
[ "$(git symbolic-ref --short HEAD)" = dev ] && [ "$(git rev-parse --show-toplevel)" != ~/projects/Shekel ] \
    || { echo "not a dev worktree"; exit 1; }
R=~/projects/shekel-handoffs/releases/$(date +%F)    # -2, -3 for a later release the same day
mkdir "$R" && printf 'R="%s"\nW="%s"\n' "$R" "$(git rev-parse --show-toplevel)" \
    > ~/projects/shekel-handoffs/releases/current.sh
```

## 1. Check production, then pin the cut

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
git fetch --prune origin || exit 1
C=$(sed -n 's/^CONTAINER_NAME="\${SHEKEL_CONTAINER_NAME:-\(.*\)}"$/\1/p' /etc/shekel/deploy/shekel-deploy.sh)
P=$(docker inspect "$C" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')
echo "container=$C production=$P main=$(git rev-parse origin/main)"
[ -n "$C" ] && [ -n "$P" ] || { echo "no container or no label"; exit 1; }
if [ "$P" != "$(git rev-parse origin/main)" ]; then
    git merge-base --is-ancestor "$P" origin/main || { echo "production is not in main"; exit 1; }
    git diff --no-renames --name-status "$P" origin/main > "$R/main_beyond_production.txt" || exit 1
    awk -F'\t' 'NF != 2 || $1 != "A" || $2 !~ /^plan\/ships\/[0-9]+$/ {bad=1} END {exit bad}' \
        "$R/main_beyond_production.txt" || { echo "main holds more than added done files"; exit 1; }
    git merge-base --is-ancestor origin/main origin/dev || { echo "dev lacks main"; exit 1; }
fi
printf 'C="%s"\nBASE="%s"\nCUT="%s"\n' "$C" "$P" "$(git rev-parse origin/dev)" \
    >> ~/projects/shekel-handoffs/releases/current.sh; echo "pinned=$?"
```

Production's image names the commit it was built from, `P`. Only when it equals `origin/main`, or
`main` beyond it is a records-only merge that `dev` holds, are the container, the base (always
`P`, what production runs) and the cut appended (`pinned=0`). A records-only merge is R-BAL363's
door as `tools/quill/landing.py` defines it: every entry of `P..origin/main` adds a card's done
file, `plan/ships/<N>`, and nothing else. Josh's answer of 2026-11-04 is to judge such a release
from production (finding#2899): `main_beyond_production.txt` is the proof, kept in the
record, and `plan` then reads the cards it records as carried, their work already live. A release
merged into `main` is never one, since each card writes its tasks' files and a release moving
versions alone changes the lock. Otherwise never judge a new release, since `plan` would not see
what `main` holds beyond production:

- An empty `container=` or `production=` (no such container, no label, or an installed deploy
  script whose `CONTAINER_NAME` line changed): STOP and tell Josh.
- `production is not in main`: STOP and tell Josh.
- `main holds more than added done files`: `main` holds a change production lacks. The cases
  below say which; none matching is a STOP.
- `dev lacks main`: a records-only merge into `main` whose resync into `dev` (CLAUDE.md,
  Multi-session operation) has not landed, so step 6 would refuse the cut after the approval. STOP
  and tell Josh: the resync lands first.
- A release whose record ends at "Not now" at step 10: resume it at step 9 by copying its record's
  `current.sh` back.
- The start block refused with `an unfinished run`: a run that never reached step 13 (a lost
  session, say) still holds `current.sh`. Read its record folder, `answers.txt` first, then
  resume it at its next step, or end it by step 13. A "Logged out, deploy now" given to the lost
  session is spent, since he may have logged in again: step 10 asks anew. Never delete the file.
- A release whose deploy rolled back or refused (step 11): STOP and tell Josh; it is never re-run
  from here.

The cut is `dev`'s tip, or a cut `plan` offered. Never a feature branch's tip: `plan` offers
earlier cuts from the cut's first-parent line, and only on `dev` is each of those a whole pull
request.

## 2. Judge the cut

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${BASE:?}" "${CUT:?}"
.venv/bin/python -m tools.release.release plan --base "$BASE" --cut "$CUT" \
    > "$R/plan.txt" 2>&1; echo "exit=$?"
```

Its last line is the verdict: `clean (exit 0)`, `refused (exit 1)`, or `approval must name the
above (exit 3)`. Exit 2 judged nothing (the file says why). An exit with NO `verdict:` line is a
crash, which also exits 1: STOP and report it; it is never a refusal and never clean.

Then, line by line:

- `plan` reads the cards through the installed `quill`, by the plan server's `release-cards` read
  (ruling#4303), so a read that cannot run, is refused, fails, or answers what is not of the
  read's shape exits 2. What it carries is the change the release makes to the ship markers
  (`plan/ships/<N>`, R-BAL359), and whether a card moves money is its moves-money label
  (R-BAL287). A card reading `UNDONE` is one whose marker the release deletes, judged as a ship is
  (R-BAL288): a money mover's undo needs its kit too. A group's way out is reverting the merge that
  landed each member it names, never deleting a marker by hand (that leaves the code in
  production, unseen).
- For each card reading `moves money: yes`, find the rehearsal kit its lane wrote as its "Release
  kit" task: card N's is `~/projects/shekel-handoffs/kits/plan-N/` (ruling#1980); a kit written
  before that ruling is named by its lane's handoff file,
  `~/projects/shekel-handoffs/HANDOFF-<lane>.md`, or, once the lane posted its first note, the same
  file under `~/projects/shekel-handoffs/archive/`. Append each directory found to `current.sh` as
  `KITS="<dir> <dir> ..."`. For each with no kit, re-run with `--unrehearsed step#N`; `plan` then
  refuses the release for it.
- An `ADDED` migration needs no kit: step 4's row comparison rehearses every one
  (ruling#2873). `plan` takes no revision as unrehearsed: given one, it judges nothing (exit 2).
- A refusal naming a card the tracker does not hold, a card that is no work, or an entry under
  `plan/ships/` that is no card's marker (R-BAL287, R-BAL289) is no judgment for this run to make:
  STOP and report it to Josh.
- While production's tree holds the weekly update's workflow (`.github/workflows/updates.yml`),
  `plan` reads its runs on GitHub, with no credential, and prints `monday update: lock refreshed
  <date> UTC, published by <run>`; a week with nothing to move still counts. None in the 8 days
  before the run refuses the release whatever the cut (ruling#2351), so no earlier cut
  answers it. Once the tree lacks the workflow (the switch-over to Gitea deletes it, step#4383),
  `plan` reads this host's journal of the update's three steps instead (their units,
  `shekel-update-prepare`, `-refresh` and `-publish`, step#4379) and prints `publish of the Monday
  update: newest run ended <date> UTC, done`. A newest run of any of them that failed, one more
  than 8 days old, or none on record refuses the release whatever the cut, named for the first such
  step; a journal that cannot be read judges nothing (exit 2).
- `plan` reads this host's journal of the daily image scan's runs at every release (its unit
  `shekel-image-scan.service`, ruling#4027) and prints `image scan: newest run ended <date>
  UTC, done`. A newest run that failed, one that ended longer before the run than
  `tools/release/_scans.py`'s `STALE_AFTER` allows, or none on record refuses the release whatever
  the cut (ruling#3792, ruling#4028), so no earlier cut answers it; a journal that cannot be
  read judges nothing (exit 2).

Re-run with every flag at once until nothing more changes; the last run is `plan.txt`.

## 3. A refusal, or two migrations: ask first

The answer moves the cut, so this comes before any rehearsal.

- **The Monday update stopped** (`REFUSED -- no Monday update published ...`, or, once it runs
  on this host, `REFUSED -- the newest Monday update ...` or `REFUSED -- no run of the Monday
  update ...`): STOP before anything else, whatever else `plan` printed. Tell Josh in plain words
  that the weekly package update has not finished a run in 8 days, or that its newest run failed,
  with the page or the command the line names to read why. The release resumes at step 2 once a
  run has published: fixing what stopped it is a card's work, and then the command the line
  names starts a run (on GitHub, `gh workflow run updates.yml --ref main`).
- **The image scan failed or stopped** (`REFUSED -- the newest image scan ...` or `REFUSED -- no
  run of the image scan ...`): STOP before anything else, whatever else `plan` printed. Tell Josh in
  plain words that the daily scan of production's image for CVEs failed, or has not run for as
  long as the line says, with the command the line names to read why. The release resumes at step
  2 once a run is done: fixing what failed is a card's work (a failed scan files one,
  ruling#3788), and Josh starts a run with the command the line names to start one.
- **Refused (exit 1):** name the rule and the cards in plain words, then offer the line
  `newest earlier cut that passes`: "Release up to <its subject> (<its cards>); <the rest> goes in
  the next release", or "Stop". When that line says `none`, say no earlier cut passes and the one
  option is to stop. On the offered cut, append `CUT="<its sha>"` to `current.sh` and go back to
  step 2.
- **Two or more `ADDED` migrations:** list each, its revision and in plain words what it changes,
  and ask "Both together", "Cut before the second" (the `newest cut adding at most one migration`
  line; absent or `none`, leave the option out) or "Stop".

## 4. Rehearse: the row comparison, the figure comparison, and each money mover's kit

Every release takes the same-day dump and runs two comparisons on it, one after the other: every
stored row (ruling#3200), then every figure (step#6262). A release carrying a money mover runs that
card's kit on the same dump too.

**The same-day dump**, taken by production's own deploy and nowhere else (never a hand
`docker exec ... pg_dump`):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
sudo shekel-deploy --dump-only > "$R/dump.txt" 2> "$R/dump_err.txt"; rc=$?; echo "exit=$rc"
[ "$rc" = 0 ] && echo "DUMP=\"$(tail -n 1 "$R/dump.txt")\"" >> ~/projects/shekel-handoffs/releases/current.sh
```

On exit 0 its last stdout line is the bare path, appended as `DUMP`, which the group `shekel-dumps`
reads. The run is a unit of root's service manager, whose whole output is `dump.txt`, systemd's own
lines among it; `dump_err.txt` holds only what `sudo` says. Exit 1 refused (no dump, no path line)
and exit 2 is bad arguments: either is a STOP, but for a refusal that an install or another run is
running, which `dump.txt` names: run the block again once it has ended. A dump taken before Josh's first page load of the day fails a kit's settle
grade by design, as the pay-period window tops up; the kit's first page load grade covers it (trap
i).

**The row comparison**, from production's commit to the cut, on `$DUMP` (its module docstring,
`tools/rehearsal/rows.py`, says what it compares and what it does not):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${DUMP:?}" "${BASE:?}" "${CUT:?}"
.venv/bin/python -m tools.rehearsal.rows --dump "$DUMP" --base "$BASE" --cut "$CUT" \
    --report "$R/rows_report.txt" > "$R/rows.txt" 2>&1; echo "exit=$?"
```

It restores the dump in a cluster of its own, runs base's deploy step on one copy and the cut's on
another, and compares every stored row. Each side's step and boot run as the cluster's superuser,
where production since step#2166 deploys as the owner and boots as the web login: a deploy that
needs a right only the superuser holds, or a boot that needs a grant the web login lacks, passes
here and fails there (step#3712). It tears all of it down itself, so it makes nothing step 12
removes. Read `rows.txt`:

- **Exit 2** measured nothing, and `rows.txt` names why (the docstring's exit status lists every
  cause, a teardown that left something among them): STOP and report it.
- **Exit 0 or 3** is a measured result, 3 where something differs, when `rows.txt` holds the
  `controls:` line and the bench's `teardown:` timing, which prints only once a run returns. **Any
  other exit is a crash** (Python's own is 1), and so is one without both lines: STOP and report it.
- `cut's deploy refused the copy base's deployed:` (exit 3): production's deploy of the cut would
  refuse too. A line opening `ROLLBACK FAILS` (exit 3): production's rollback from the cut would
  fail. Either is a STOP: tell Josh.
- The rollback's other line: `rollback: base's image knows ...` holds; `... rolling back past this
  release is a restore` goes in the approval question, since undoing the release is then a
  restore of the pre-deploy dump, never a re-pin.
- **Each changed table and column** (`base against cut: <s> s, <n> rows differ`, then a line per
  table and an indented line per column; each row is in `rows_report.txt`) is traced to the change
  in the cut that writes it: an `ADDED` migration in `plan.txt` (its `upgrade()`, `git show
  "$CUT":<its path>`), or a pull request in `production.txt` that changes what the deploy step
  writes (`scripts/init_database.py`: the reference rows `app/ref_seeds.py` seeds, and, on a side
  from before step#2914, three ledger hooks). `public.alembic_version` differs by the stamp moving
  from production's revision to the cut's, exactly when the cut adds a migration. A
  `system.audit_log` row only on cut is the trigger's record of a write the deploy made, traced
  with the table and `row_id` it names. In the report a column one side lacks reads `null` on
  that side, so `7 -> null` can be a column the cut drops and `null -> 6` one it adds and fills
  (its migration says which), and `null -> null` is always one it adds empty or drops empty. A
  table the cut renames reads as rows only on base under the old name and only on cut under the
  new. A day column that `rows.txt`'s `compared, though the server's clock fills them` line
  names, differing because the deploys ran either side of midnight, is that line's false
  difference. A difference no change in the cut explains is a STOP: tell Josh what differs.
- An `ADDED` migration that no line traces to moved no row (a new table, a column on an empty
  table, a constraint): the comparison compares no table shape, so it saw nothing of it, and the
  approval question says so.

The trace, each table and column with the change that explains it, goes in the record's README
(step 13).

**The figure comparison**, from production's commit to the cut, on `$DUMP`, once the row comparison
has ended (both build each version's packages in one cache). Rows are what is stored; figures are
what Josh is shown from them, on the dump's day and 45 days on (its module docstring,
`tools/rehearsal/figures.py`, says what it reads and how). First list each step the release carries
that says what it means to move, one file a step, under the merge that brought it (without
`--sparse`, git can leave out the first merge after the last release's cut):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${BASE:?}" "${CUT:?}"
git log --first-parent --sparse --no-renames --reverse --diff-filter=A --format='%H %s' \
    --name-only "$BASE..$CUT" -- 'tests/figures/moves/*.py' > "$R/figures_moves.txt"; echo "exit=$?"
cat "$R/figures_moves.txt"
```

**With no file listed, or one**, one run holds the release. In the background (8 to 13 minutes,
measured 2026-12-23, eight processes at once), into `$R/figures`, a folder it makes and refuses to
reuse:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${DUMP:?}" "${BASE:?}" "${CUT:?}"
.venv/bin/python -m tools.rehearsal.figures --dump "$DUMP" --base "$BASE" --head "$CUT" \
    --out "$R/figures" > "$R/figures.txt" 2>&1; echo "exit=$?"
```

**With two or more**, that run refuses (exit 2, `head holds <n> new modules saying what moves`),
since each file reads the records of the version just before its own step. Compare in turn instead,
one run a file, each ended before the next starts: the first from `$BASE` to the merge that brought
the first file, each next from the merge the last one ended at to the merge that brought its own,
and the last to `$CUT` in place of its merge, so no change of the release falls between two runs.
Each has an `--out` and a text file of its own: `$R/figures_1` and `$R/figures_1.txt`, and so on.

It tears down all it makes but the readings, so step 12 has nothing of its to remove. Read each
run's text file, which holds counts and paths and no figure:

- **Exit 2** measured nothing, whatever else the file prints; its line opening `[rehearsal]` says
  why: STOP and report it.
- **Exit 0 or 3** is a measured result, 3 where a figure differs, when the file ends with the line
  opening `exit 0:` or `exit 3:`. Any other exit (Python's own for a crash is 1), or no such line,
  is a crash: STOP and report it.
- `head says what moves in <file>`: the cut's figures were held, to the cent, to what that step
  says it moves. The approval question says what that is, from the file's docstring. `head says
  nothing moves` holds every figure to production's.
- `files of the two readers that differ:` names files, or `none`. Read what changed in each (`git
  diff "$BASE" "$CUT" -- <file>`; in turn, that run's two commits). Each version is read by its own
  reader, so a reader that gained a page or a figure shows it as `new`, and one changed beside the
  code it reads could hide a move that no line then shows. One that could is a STOP: tell Josh.
- **Exit 1: a figure differs.** The file counts them by family (`changed`, `gone`, `new`), and
  `differences_pinned.txt` and `differences_later.txt` in the run's folder hold a line each, its
  name, what it must be and what the cut says. What it must be is production's figure, or, where a
  step says what moves, that figure as the step says it becomes. Each is explained by two things
  together: the change in the cut that moves it, and the words of a card the release carries that
  mean it to move (its body, a ruling, a Decision). A slip that moves a balance has the first and
  not the second. One with either missing is a STOP: tell Josh what differs.
- Its `not measured:` line says what no run reads. The first thing it names matters most here:
  anything Josh does after the deploy. What a save does is graded by a kit alone.

The trace, each family and screen that moved with the change and the card that explain it, goes in
the record's README beside the rows'. Then, or once a failed run is read, delete the readings, which
are production's own figures: `rm -r "$R/figures"`, or each `$R/figures_<n>` of runs in turn. The
text files stay.

**Each money mover's kit**, by the command its README names, on `$DUMP`, its exit read unpiped and
appended:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${DUMP:?}"
echo "kit <its directory>: <the kit's command> $DUMP" >> "$R/rehearsal.txt"
<the kit's command> "$DUMP" >> "$R/rehearsal.txt" 2>&1; echo "KIT_EXIT=$?" >> "$R/rehearsal.txt"
```

One such block per kit, each headed by its directory and command. A rehearsal of
a driver or library change needs each side's own venv; this worktree's holds `dev`'s lock alone
(trap k). A kit that fails is a STOP: the release is not put to Josh as rehearsed; report the
failing grade to the lane.

**What a lane writing a kit is told:**

- A kit is written only for a card that moves money, as its "Release kit" task, which `quill
  claim` files and whose text sets the kit's limits (ruling#2860, ruling#3201). A migration
  needs none (ruling#2873).
- The kit is the directory `~/projects/shekel-handoffs/kits/plan-N/`, N its card
  (ruling#1980), which no note or file need name. Its README names what it grades and its
  command, which takes the dump's path and exits 0 only when every grade passes.
- Its FIRST act creates `release-manifest.txt` in that directory (`touch`), and it only ever
  appends to it (`>>`), never truncates (`>`). One line per thing it makes, ending in a newline:
  `worktree <absolute path>`, `branch <name>` (a local branch) or `database <name>` (a clone on
  the dev database server).
- For each thing: check it does not exist yet, APPEND its line, then make it. A thing that already
  exists stops the kit; a make that fails fails the kit. A kit that dies mid-run so leaves a line
  naming something absent, never a thing no line names.
- Names are the kit's own and the release's (e.g. `shekel_rel_<MMDD>_<n>`): the census marks for
  removal whatever a line names EXACTLY, so a line naming a peer's clone would delete it.
- A worktree with a branch checked out is named with that branch, and a branch checked out in a
  worktree with that worktree. A manifest that names the main worktree, the worktree the census
  runs in, `main`, `dev`, the dev database itself or `postgres`, or holds a line that is not one
  of the three shapes (a torn last line included), is refused whole, and its kit's cleanup falls
  to a person.

## 5. Ask Josh to approve

First list what the release changes of what production runs: the cut's tree against the base's,
which is what step 6 releases, read as CI's write rule reads it (`tools/quill/_production.py`: the
files the image holds, by Docker's own reading of `.dockerignore`, and the files outside it that
build or run production), with each pull request's own part of it, apart each file no pull request's
own change made, and each version it moves in the files that pin versions, those outside production
under a heading of their own:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${BASE:?}" "${CUT:?}"
.venv/bin/python -m tools.release.release production --base "$BASE" --cut "$CUT" \
    > "$R/production.txt" 2>&1; echo "exit=$?"
```

Exit 0 ends with its `verdict:` line. Exit 2 listed nothing (the file says why), and an exit with
no `verdict:` line is a crash: either is a STOP.

**Steps before the merge.** A subsection of `docs/runbook/2_deployment.md` 2.6 for a card the
release carries may mark steps as coming before the merge into `main`. Run them in 2.6's order as
step 11 runs host steps, but ask Josh to do each it marks as the developer's, in plain words with its
links; run each read-back, the block opening with the source line, its output into
`$R/before_merge_<card>.txt`. A read-back that does not hold is a STOP: the question below is not
asked, and nothing merges.

Header "Release ok". The question lists, in plain words with each id after its words:

- each card the release carries, and which moves money;
- each migration it adds, edits or deletes, and what it changes;
- every `APPROVAL MUST NAME` line of `plan.txt`;
- every OTHER change to what production runs, named UNREHEARSED (R-BAL281's interim, read as
  every file production runs: the image's and those outside it that build or run it). Name each
  pull request `production.txt` lists whose change no money mover's kit rehearsed, in plain words
  with how many files it changes (the file, kept in the record, holds each path): the row
  comparison reads what the deploy does to stored rows and the figure comparison what the new code
  shows from them, and neither what the new code does when he saves something. Name each file
  under its `changed by no pull request's own change` heading too, saying in plain words what
  `git diff "$BASE" "$CUT" -- <file>` shows the release does to it: a merge's resolution kept or
  dropped a side there, and a hotfix a resync dropped leaves production. This skill keeps no list
  of production's files: its last one missed `docker-compose.yml`;
- every version the release moves, each line under both of `production.txt`'s version headings, in
  plain words: what moves (a package, an image, an action) from which version to which, `none` on a
  side being one added or removed there, and a digest or commit cut to its first 12 characters; past
  what the question holds (the lock's first release adds every package), say how many of each file
  and that `production.txt` lists each. A change moving pinned versions alone lands with no card
  (ruling#2351), so no card above names it. Keep the two lists apart and say what each covers
  (neither heading prints when it has none):
  - `versions moved`: production's files, which the app runs or is built from;
  - `versions moved outside production`: the other files `tools/quill/_versions.py` reads for pins
    (ruling#2876). A move here changes no file the app runs. A line of a workflow or of this
    repository's own action is what `main`'s own workflows run from the merge;
    `docker-compose.dev.yml`'s is what a development checkout pulls.

  A file under both headings crossed production's line in this release: say that it left or entered
  what production runs, never that its version was removed.

  A release whose verdict reads `0 of production's files change` still comes to this question,
  whether or not it moves a version. Say in plain words that no file of this repository's that the
  app runs changes, and that the run goes on as any other: the merge builds a new image and step 10
  asks him to log out for its deploy, as step 1 refuses the next release until production's image
  names `main`'s commit. Say too that the new image is not the old one byte for byte: each build
  installs Debian's newest system packages (the `Dockerfile`'s `apt-get` lines: OpenSSL, the
  database client and its library) and compiles the database driver against them;
- that step 9 installs production's files from the merge, before the deploy: `production.txt`
  lists each one that changes;
- each card the release carries that `docs/runbook/2_deployment.md` 2.6 holds host steps for, in
  plain words: what they change on the host, and that `shekel-deploy`'s own rollback cannot undo
  them; and, where no such step does it, each of these `production.txt` lists: one of the shared
  Nginx's two files, which no install brings (2.5's table), so the host keeps the old one; and a
  file under `deploy/valkey/`, or `deploy/postgres/provision_roles.sh`, which the running
  container keeps reading as it was until it restarts (2.5);
- the row comparison's verdict, whatever the release carries: how many stored rows change, in
  which tables and columns, each with the change step 4 traced it to, or that no row changes;
  each `ADDED` migration that moved no row, in plain words, with what it changes that the
  comparison cannot see; and, where its rollback line says so, that undoing the release is a
  restore of the pre-deploy dump;
- the figure comparison's verdict, whatever the release carries: that every figure he is shown is
  the same in both versions, or how many move, on which screens and in which reports, each with the
  card step 4 traced it to; what each step that says what it moves says, in plain words; and that it
  reads what is shown, never what a save does;
- each money mover's kit verdict, or that no card the release carries moves money.

Options: "Approve this release" or "Not now". "Not now" merges nothing (step 0's early end).

## 6. Merge into main

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${CUT:?}"
echo "B=\"release/$(date +%F)\"" >> ~/projects/shekel-handoffs/releases/current.sh  # -2, -3 later
git merge-base --is-ancestor origin/main "$CUT"; echo "exit=$?"
```

Each command below is a block of its own, opening with the source line and
`: "${CUT:?}" "${B:?}"`. Exit 0: push the cut as the release branch, bracing each variable (trap r):
`git push origin "${CUT}:refs/heads/${B}"`. Exit 1, `main` holds a merge `dev` lacks (trap j):
`git switch -c "$B" "$CUT" && git merge --no-ff origin/main -m "Merge origin/main into $B"`, then
`git diff --quiet "$CUT" HEAD; echo "exit=$?"` must print `exit=0` (the tree is the cut's; any
other exit is a STOP), then `git push origin "$B" && git switch dev`. Branch names are shared
across worktrees: chain with `&&` (trap hh).

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${B:?}"
gh pr create --base main --head "$B" --title "release: $(date +%F)" --body "<plan.txt's carried cards and migrations>"
echo "PR=\"<the number it printed>\"" >> ~/projects/shekel-handoffs/releases/current.sh
```

Then, in the background (a long wait):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${PR:?}"
gh pr checks "$PR" --watch > /dev/null 2>&1; gh pr checks "$PR" > "$R/checks_$PR.txt" 2>&1; echo "exit=$?"
```

Read every check, by the exit step 0 says (8: run the block again). A shard that fails with
nothing in the diff near it (trap l): read the failed
job's log BEFORE any rerun, rerun only the failed jobs (`gh run rerun <run> --failed`), and record
the first attempt. A failure near the diff is a STOP. Then put the pull request in `main`'s merge
queue, the only way into `main`: ruleset `main-queue`, whose bypass list is empty, so it binds
everyone (R-BAL322); `--admin` is refused. The queue runs the checks again on the exact merge
commit it will land, and lands it as a MERGE COMMIT, never a squash or rebase (commits are cited by
sha), one pull request at a time. `--match-head-commit "$H"` makes gh refuse any head but `$H`,
the cut Josh approved, on an enqueue as on a merge (measured 10-20 on a pull request into `dev`: a
wrong head exits 1, `expected head oid does not match the current head oid`, and queues nothing):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${PR:?}" "${B:?}"
H=$(git rev-parse --verify "origin/${B}^{commit}") || exit 1
gh pr merge "$PR" --merge --match-head-commit "$H"; echo "exit=$?"
```

Exit 0 means queued, not merged; a non-zero exit is a STOP, and nothing reached `main`. The queue's
run is a `merge_group` run of `ci.yml` on the branch `gh-readonly-queue/main/pr-<PR>-<sha>`. List
it (it is listed a few seconds after the enqueue: run again until it prints; a pull request queued
a second time lists its earlier run too, so take the newest):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${PR:?}"
gh run list --workflow ci.yml --event merge_group --limit 10 --json databaseId,headBranch,createdAt \
    --jq ".[] | select(.headBranch | startswith(\"gh-readonly-queue/main/pr-${PR}-\")) | \"\(.databaseId) \(.createdAt)\""; echo "exit=$?"
```

Then, `<run>` being that id, in the background (a long wait):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
gh run watch <run> --exit-status > "$R/queue_<run>.txt" 2>&1; echo "watch=$?"
gh run view <run> --json status,conclusion --jq '"\(.status) \(.conclusion)"'
```

Its verdict is the last line, read as step 0 says, never the watch's exit. A failed queue run
takes the pull request out of the queue, and nothing reached `main`: read it as
trap l says above, and queue the pull request again by the merge block (a new run) only when
nothing in the diff is near the failure; otherwise STOP. A green run lands the merge; append its
sha as `M`:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${PR:?}"
[ "$(gh pr view "$PR" --json state -q .state)" = MERGED ] \
    && echo "M=\"$(gh pr view "$PR" --json mergeCommit -q .mergeCommit.oid)\"" \
    >> ~/projects/shekel-handoffs/releases/current.sh; echo "appended=$?"
```

`appended=1` means the pull request is not merged yet: nothing is appended; read again.

## 7. The image build

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${M:?}"
gh run list --workflow docker-publish.yml --branch main --event push --limit 3 \
    --json databaseId,headSha --jq ".[] | select(.headSha == \"$M\") | .databaseId"; echo "exit=$?"
```

It prints the build's run id, the push's run whose `headSha` is `$M`. The Monday rebuild of `main`
(ruling#3724) can build the same commit, on the `schedule` event, and is never the merge's
build. Nothing printed means the run is not listed yet (on 10-14 it was listed about 20 seconds
after the merge): run the block again until it prints one, never taking another run. Then, `<run>`
being that id:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
gh run watch <run> --exit-status > "$R/build_<run>.txt" 2>&1; echo "watch=$?"
gh run view <run> --json status,conclusion --jq '"\(.status) \(.conclusion)"'
```

Its verdict is the last line, read as step 0 says. Once it reads `completed success`:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
gh run view <run> --log > "$R/build_log_<run>.txt" 2>&1; echo "exit=$?"
echo "DIGEST=\"$(sed -n 's/.*Image: [^ ]*@\(sha256:[0-9a-f]\{64\}\)$/\1/p' "$R/build_log_<run>.txt")\"" \
    >> ~/projects/shekel-handoffs/releases/current.sh
```

The digest is the one ending the build log's own `Image:` line, the full reference of the image the
build pushed, which its step `Emit image digest for downstream pinning` prints (`test_image_signing.py`
runs that step and this `sed` together); never the first `sha256:` in the log (on 10-13 that was a
Buildx image's pull), nor a runner's `Image:` line, which names no digest. Read `current.sh`'s new
`DIGEST` line back: an empty one is a STOP. A failed build is a STOP but for the one case below: production is untouched, but a build
that failed at signing has already pushed an unsigned `:latest`, which only `shekel-deploy`'s
cosign check keeps out of production; say so in the report.

The case: a build that failed before it built anything, on an outside fault (11-05: `Install
Cosign`'s download answered 504, and Josh's answer was to re-run). Read its steps and the failed
step's log first, `<n>` its attempt:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
gh run view <run> --attempt <n> --json jobs \
    --jq '.jobs[] | "\(.name): \(.conclusion)", (.steps[] | "  \(.name)=\(.conclusion)")' \
    > "$R/build_steps_<run>_attempt<n>.txt" 2>&1; echo "exit=$?"
gh run view <run> --attempt <n> --log-failed \
    > "$R/build_failed_<run>_attempt<n>.txt" 2>&1; echo "exit=$?"
```

Re-run its failed jobs once, `gh run rerun <run> --failed`, only when all three hold: `Build and
push image=skipped` (it never ran, so nothing was pushed); the failed step is neither the
`tax-law` job's nor `Is it still before the tax-law refusal?`, which refuse by design; and the
failed step's log shows a server answering a download with a 5xx error (11-05: `curl: (22) The
requested URL returned error: 504`). Then watch it again by the first block; the record keeps the
failed attempt's two files. Anything else, or a second failure, is a STOP.

## 8. Bring the main checkout and dev to main

The main checkout first: step 11 runs the verify script from it, and nothing waits on `dev`.

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
[ -z "$(git -C ~/projects/Shekel status --porcelain)" ] \
    && [ "$(git -C ~/projects/Shekel symbolic-ref --short HEAD)" = main ] \
    || { echo "~/projects/Shekel is not clean on main"; exit 1; }
git -C ~/projects/Shekel fetch origin && git -C ~/projects/Shekel merge --ff-only origin/main; echo "exit=$?"
```

`~/projects/Shekel` must be clean on `main` before its fast-forward. It changes nothing a deploy
does: `shekel-deploy` runs root's own copy, `/etc/shekel/deploy`, which step 9's install brings. The
verify script and the shared Nginx's two files (2.5) are this checkout's.

Then that checkout's venv, at every release: the edit hooks in every worktree run it
(ruling#1848), and each lane has its own for the rest (ruling#2828).

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
uv sync --locked --directory ~/projects/Shekel; echo "exit=$?"
```

Where a card this release carries names another sync in `docs/runbook/2_deployment.md` 2.6, that
one runs in its place. Production reads nothing in this venv, so a failure holds nothing of the
deploy: name it in the record (step 13) with uv's own words.

Then dev's databases, at every release: their container is brought up from this checkout alone, and
where the release pins another PostgreSQL major, its next `up` would meet the old one's files and
refuse. The script moves every database, the dev copy and each lane's, or says `nothing to move`:

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}"
~/projects/Shekel/tools/release/move_dev_database.sh > "$R/dev_database.txt" 2>&1; echo "exit=$?"
```

While it moves them (about 40 s, measured 2026-12-23) no session can write to dev's databases, and it ends
their open connections. Nothing of the deploy waits on it, so go on whatever it says, and read the
file for what is left to do:

- `is in use`: a peer's statement or transaction is running, and nothing was changed. Run it again
  later in this release, and end no peer's work for it.
- `could not tell the PostgreSQL major`: nothing was changed, and the error above it says why. For a
  container that is not running, `docker start shekel-dev-db`, never an `up`, then run it again.
- `MB free, and moving it`: nothing was changed. Run it again once the disk has the room it names.
- `is back, and nothing is lost`: the move failed and the old major runs as before. Fix what the
  file names, or file a card for it.
- `is NOT back` or `its server is not up`: run the command printed under it, now: every lane's dev
  database is down until then.

Until it has moved them no one brings that container up with compose, so a release that ends with
it not done says so to Josh and in the record (step 13), which also names the folder of dumps it
printed: they are what is kept of the old major.

Then `dev`. No one can push to `dev` (ruleset `dev-queue`, whose bypass list is empty, R-BAL322),
so `main` reaches it as a pull request from `main` through `dev`'s merge queue, the resync
CLAUDE.md's Multi-session operation names (measured on a throwaway repository 10-18: it lands, and
`main` is not deleted):

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
gh pr create --base dev --head main --title "Merge main into dev after the $(date +%F) release" \
    --body "The resync of dev after the release (/release step 8)."
echo "RS=\"<the number it printed>\"" >> ~/projects/shekel-handoffs/releases/current.sh
```

Then as step 6 does for `$PR`: watch its checks in the background into `$R/checks_$RS.txt`, queue it
with `gh pr merge "$RS" --merge` (no `--match-head-commit`: whatever `main` holds when it lands is
what `dev` should get), find its queue run on the branch `gh-readonly-queue/dev/pr-<RS>-<sha>` and watch it into
`$R/queue_<run>.txt`. A failed run is read as step 6 reads one: nothing reached `dev`; queue it
again or STOP. Once it is merged, append `RM="<its merge sha>"` as step 6 appends `M`. Neither
wait holds the deploy: go on to step 9, and read both before step 13.

## 9. Production's files, then the dry run

**Steps before the dry run.** A step 2.6 marks as coming before the dry run, for a card the release
carries, runs here first, as step 5 runs one before the merge, its output into
`$R/host_<card>_<step>.txt`; a read that does not hold is a STOP, and nothing deploys.

**The install**, of the merge: the deploy and its dry run each refuse an image whose commit is not
the installed files' (ruling#5433). It restarts no container, so production goes on as it was. The
commit of the files it replaces is kept first, as `FILES`: production's database runs under those,
so they are the ones steps 10 and 11 put back.

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${M:?}"
FILES=${FILES:-$(pacman -Q homelab-shekel | sed -n 's/^homelab-shekel r[0-9]*\.\([0-9a-f]*\)-[0-9]*$/\1/p')}
[ -n "$FILES" ] || { echo "pacman names no commit"; exit 1; }
echo "FILES=\"$FILES\"" >> ~/projects/shekel-handoffs/releases/current.sh
sudo shekel-install "$M" > "$R/install.txt" 2>&1; echo "exit=$?"
```

Read `install.txt` whole; it lists each file that changes. Two endings are an install done: exit 0,
and exit 1 whose last message opens `shekel-install: <$M> is installed, but:` and goes on with
`root-inputs-check finds <n>:` and its findings alone, which are the machine's and not this
release's. Any other line under that message is a step after the install that failed (the record, a
unit's restart or start), and `shekel-install: refused:` installed nothing: each is a STOP.

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${DIGEST:?}"
sudo shekel-deploy --dry-run "$DIGEST" > "$R/dryrun.txt" 2>&1; echo "exit=$?"
```

The dry run and the deploy are handed `$DIGEST`, the image step 7 built, never `:latest`
(ruling#3740): the weekly rebuild moves `:latest` every Monday (ruling#3724), so the release
deploys exactly the image it checked, and a rebuild newer than it waits for the next release or a
`sudo shekel-deploy` by hand, WUD reporting it meanwhile. Read it, not its exit alone:

- `current pin` is production's image now, its full reference; `target pin` must end `@$DIGEST`, at
  the address the deploy script builds from its `REPOSITORY` line.
- `installed files: homelab-shekel <version>` must name `$M`. A line saying the previous version is
  not in root's record means the deploy would have no automatic rollback
  (`docs/runbook/2_deployment.md` 2.1, "The emergency command"): STOP and tell Josh.
- The stamp line, `database is stamped at: <revision>`, is a real check. With `ADDED` migrations:
  `plan.txt` lists them in PATH order, not chain order, so take the one whose `down_revision`
  (`git show "$CUT":<its path>`) is not itself an `ADDED` revision; the stamp must be that
  `down_revision`. The lines under `MIGRATION-BEARING release` are FILE NAMES: they must be exactly
  the file names of `plan.txt`'s `ADDED` paths. With none, it must read `the target adds no
  migrations`. Any mismatch is a STOP.
- A non-zero exit is a STOP, but for a refusal 2.6 names as the dry run's expected one for a card
  the release carries, in 2.6's own words and with every line above read as here: that card's host
  steps, at step 11, are what the deploy then needs.

## 10. Ask Josh to log out

Header "Deploy". "The release is merged and its image is built. Log out of Shekel in every tab,
then pick 'Logged out, deploy now'; I will tell you when to log back in." Options: "Logged out,
deploy now" or "Not now". On "Not now" nothing deploys and `main` is ahead of production. Put
production's files back to the ones it runs under, `sudo shekel-install "$FILES"` in a block that
opens as step 9's does and guards `"${FILES:?}"`, into `$R/install_back.txt` and read the same way:
until then a restart from `/etc/shekel` would start that version under this release's files. Never
`$BASE`'s in their place: after an earlier release that moved the database to another PostgreSQL
major and was rolled back, those pin the old one (`docs/runbook/2_deployment.md` 2.7). The record
says so, and the next `/release` stops at step 1 until this one resumes here at step 9, whose
install runs again.

## 11. Deploy, verify, read main's CI

**Host steps first.** `shekel-deploy` moves the image's pin, and the database where the installed
files pin another PostgreSQL major (`docs/runbook/2_deployment.md` 2.7), and nothing else. Its
rollback restores the image alone. A step that needs root is Josh's: ask him as step 5 asks for one
before the merge. For each card the release carries that `docs/runbook/2_deployment.md` 2.6 holds
host steps for, run them as 2.6 orders them around the block below, each block a call of its own
opening with the source line, its output into `$R/host_<card>_<step>.txt`, and append the snapshot
path a step prints for its rollback to `current.sh` as `HS`. A step, deploy or verify that fails
after them is never answered by running `shekel-deploy` again: run their rollback only where 2.6
says it applies, then STOP and tell Josh, as for any rolled-back release; where 2.6 says it does
not apply, STOP and ask Josh, with the ways out 2.6 names, before anything else.

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${C:?}" "${DIGEST:?}"
date -Iseconds > "$R/deploy_since.txt"
sudo shekel-deploy "$DIGEST" > "$R/deploy.txt" 2>&1; echo "exit=$?"
~/projects/Shekel/deploy/verify_prod_deploy.sh "$(cat "$R/deploy_since.txt")" > "$R/verify.txt" 2>&1; echo "exit=$?"
docker inspect "$C" --format '{{.Config.Image}} {{.State.Health.Status}} {{.RestartCount}}'
```

- A non-zero deploy rolled back or refused and named its dump: read `deploy.txt` whole, do not
  re-run, and tell Josh. After a rollback the previous version runs under this release's files: on
  Josh's word put back the ones it ran under, `sudo shekel-install "$FILES"` as step 10 does, then
  the `up` that follows it in `docs/runbook/2_deployment.md` 2.3. The install the output names is of
  that version's own files. Those are the same ones unless an earlier release moved the database to
  another PostgreSQL major, and then they would take it down (2.7 there), so run `$FILES`'s alone.
  Where the output says `Leave the installed files in place` instead, this release moved it: run no
  install of older files, `$FILES`'s among them, whatever a later command prints. A block that died
  or was cut off did not stop the deploy, which is a unit of root's: `journalctl -u shekel-deploy`
  holds its whole output.
- Verify exits 0 with `VERIFY OK`; its first line names the container, `$C`. After an in-place
  RESTART (not a fresh deploy) it reads VERIFY FAILED on gunicorn's `Control server error: [Errno
  13]` line (BAL-628): read the ERROR line before treating a failure as real.
- The image reference ends in `$DIGEST`; health `healthy`; restarts 0.
- Then tell Josh to reload and log back in, in one plain sentence of what changed. A step he does by
  hand that waited for this release (`quill by-hand --after-release`) is now on the board's Direction
  page, under Needs you, and nothing told his phone: when the release carries one, say that it is
  there. `quill show step#N` of each card it carries prints them.
- Main's CI (trap v): `gh run list --workflow ci.yml --branch main --json
  databaseId,headSha,attempt`; watch the run for `$M` into `$R/main_ci_<run>.txt` as step 6
  watches its queue run, its verdict the run's own line, read as step 0 says. `gh run list` hides
  a failed first attempt: an `attempt` above 1 is read with `gh run view <run> --attempt 1`.

## 12. Clean up

```bash
. ~/projects/shekel-handoffs/releases/current.sh && cd "${W:?}" || exit 1
: "${R:?}" "${B:?}"
.venv/bin/python -m tools.release.release census --release-branch "$B" --kit <each of $KITS> \
    > "$R/cleanup.txt" 2>&1; echo "exit=$?"
```

With no release branch pushed (step 0's early end), leave out `--release-branch` and `"${B:?}"`.
With kits, the guard names `"${KITS:?}"` too, and each directory gets a `--kit` of its own.

- **Exit 0 or 4:** remove each thing marked `MADE`, and nothing else: a worktree with `git worktree
  remove <path>`; a local branch with `git branch -D <name>`; the release branch on origin with
  `git push origin --delete "$B"` (GitHub usually deleted it at the merge; then `git fetch
  --prune`); a database with `docker exec <container> dropdb -U <user> <name>`, the container and
  user as `docker-compose.dev.yml`'s `db` service names them. Append each command and its exit to
  `cleanup.txt`. A `GONE` line needs nothing.
- **Exit 4** also means the cleanup is NOT proven: a refused kit marks nothing, and nothing it names
  is MADE on another kit's word or on `--release-branch`'s. Send its `named` lines to the kit's lane
  and say so in the record.
- **Exit 2** listed nothing; **any other exit, or no `verdict:` line**, is a crash. Remove
  nothing and report it.
- An `other` line is its owner's, never this session's (trap bb). The dump stays in
  `/var/lib/shekel/dumps/`, named in the record.

## 13. The record

`$R/README.md`: the base (production's commit), the cut, the release branch, the PR, the merge
sha, the resync PR and its merge sha (`RS`, `RM`), the image digest old -> new, the dry run's
stamp, the dump's path, the host steps run and their snapshot (`HS`), step 4's trace of each changed
table and column and of each figure that moved, and each verdict with its exit (plan, the row
comparison, each figure comparison, each kit, the checks, each queue run, the build, each host step,
the install, the dry run, the deploy, verify, main's CI, the census);
a run that ended early says where and why, and names what it left open. Beside it:
`answers.txt`, `main_beyond_production.txt` (when step 1 wrote it), `plan.txt`, `production.txt`,
`dump.txt`, `dump_err.txt`, `rows.txt`, `rows_report.txt`, `figures_moves.txt`, `figures.txt` (or
each `figures_<n>.txt`), `rehearsal.txt` (when a kit ran), each
`before_merge_<card>.txt` and `host_<card>_<step>.txt`,
`checks_<PR>.txt`, `checks_<RS>.txt`, each
`queue_<run>.txt`, `build_<run>.txt`, `build_log_<run>.txt`, each `build_steps_<run>_attempt<n>.txt`
and `build_failed_<run>_attempt<n>.txt` (a build re-run), `install.txt`, `install_back.txt` (when
step 10 wrote it), `dryrun.txt`, `deploy_since.txt`,
`deploy.txt`, `verify.txt`, `main_ci_<run>.txt`, `cleanup.txt`, `dev_database.txt`.

The last act of every run, however it ended, moves `current.sh` into the record, so no later block
reads this run's values: each sources a file that is gone and stops (`exit 1`). A resumed run
(step 1) copies it back.

```bash
. ~/projects/shekel-handoffs/releases/current.sh || exit 1
: "${R:?}"
mv ~/projects/shekel-handoffs/releases/current.sh "$R/current.sh"; echo "exit=$?"
```
