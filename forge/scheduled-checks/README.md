# The scheduled checks on this host

Two daily services, installed together:

- **The scheduled checks' alert.** Gitea sends no mail, so a failed run of the calendar sweep or the
  tax-law watch on the copy in this host's Gitea would reach nobody. Each day it reads Gitea's own
  record of each check's newest scheduled run that has ended, and tells the plan tracker of one in
  which a job failed, through the installed `quill alert` (ruling#5416).
- **The workflow audit.** CI's required check runs zizmor offline on both hosts, so zizmor's five
  checks that ask GitHub run here instead (ruling#5134): each day over `.github/` at `dev`'s tip,
  with a GitHub token of Josh's (ruling#5504). What they find is told to the plan tracker the same
  way.

For a failed run, the plan files a card the first time, which goes ahead of every goal's work, and
nothing more while that card is open. A sweep or watch run cancelled tells nothing (ruling#5417): by
hand, at a job's own time limit, or by Gitea where no runner took a job for a day.

The alerts' key never enters Gitea, which hands every repository secret to every job of every branch
(measured 2026-12-21, task#5144), so neither workflow has an alert job. GitHub emails its own runs'
failures until the switch-over (step#4383).

## What runs

| Unit | When | As | What it does |
| --- | --- | --- | --- |
| `shekel-scheduled-checks.timer` | daily, 14:00 UTC | | starts the alert, and a missed day at the next boot |
| `shekel-scheduled-checks.service` | by its timer | josh, a token that reads the copy | `tools/update/scheduled_alert.py`, whose docstring says what is read and told |
| `shekel-workflow-audit.timer` | daily, 07:00 local | | starts the audit, and a missed day at the next boot |
| `shekel-workflow-audit.service` | by its timer | josh, Josh's GitHub token | `workflow-audit.sh`, then `tools/update/workflow_audit.py`, whose docstring says what is run and told |
| `shekel-workflow-audit-alert@.service` | when the audit fails | josh | `tools/update/host_alert.py`, which tells the plan of the failure |

**14:00 UTC** is after both checks' Monday schedules, which Gitea reads in UTC: the sweep's at
07:00, the watch's at 12:23. A run that has not ended by then is read the next day.

**Each sweep or watch run is read once.** The newest run read of each check is kept in the alert's
state folder, and kept only once the plan took the failure or there was none to tell. So a run whose
reading or telling failed is read again the next day, and a failed run whose card is done with files
no second card.

**The alerts run from files installed for them**, each program and each file it loads, by
`python3 -S`, with no package installed (ruling#5159). Neither a broken install of packages nor any
run of a check can stop them. After a change to a file `install.sh` lists in `PROGRAM`, run
`install.sh apply` again.

**The audit runs `dev`'s own code** from a clone of its own (`workflow-audit.sh`). Each run fetches
`dev` from the repository the unit names, moves the clone there, syncs its venv to that commit's
lock with that commit's uv, and runs that commit's `tools/update/workflow_audit.py`, with the lock's
zizmor. So a change to the audit lands in `dev` and needs no install; a change to
`workflow-audit.sh` or to a unit here needs `install.sh apply` again. Until the switch-over the
repository is GitHub's, public, which the fetch needs no credential for.

**What the audit tells**: one alert for each zizmor check that found anything at `dev`'s tip, the
`uses:` each finding is about, and where. A finding is told each day it is still there, and the plan
files it once: a card that held it holds it, open, dropped or done with, unless that card shipped
and the audited commit holds its ship marker, since its fix then left the finding in place. A new
finding of a check whose card is open goes on that card (the tracker's `server/alerts.py`).

**A failure of the scheduled checks' alert reaches Josh by a push** (`notify-failure@`): Gitea
unreachable or refusing, the plan taking nothing, or what was read not kept. Its journal says which
check and why. **A failure of the audit is told to the plan** by its own alert, as the teller
`workflow-audit`: the fetch, the export of uv, the sync, zizmor or the plan's door failing, or the
run going past its 40 minutes. Its card names the command that prints the run's log. When the plan
takes nothing, that alert's failure reaches Josh by a push.

## Where everything lives

| Path | Owner | What |
| --- | --- | --- |
| `/etc/shekel-scheduled-checks/checks.env` | root, 0600 | `REPOSITORY=http://127.0.0.1:3000/OWNER/NAME.git`, the copy the alert reads |
| `/etc/shekel-scheduled-checks/gitea` | root, 0600 | the alert's account and its token, `username=` and `password=` lines |
| `/etc/shekel-scheduled-checks/github` | root, 0600 | the audit's GitHub token, on one line |
| `/usr/local/lib/shekel-scheduled-checks/tools` | root | the two alerts' programs (`install.sh`, `PROGRAM`) |
| `/usr/local/lib/shekel-scheduled-checks/workflow-audit.sh` | root | the audit's runner |
| `/var/lib/shekel-scheduled-checks/read.json` | josh | the newest run read of each check |
| `/var/lib/shekel-workflow-audit/clone` | josh | the audit's clone, at the `dev` its last run audited, and its venv |
| `/var/lib/shekel-workflow-audit/uv` | josh | uv's cache and Python, for the clone's venv |
| `/var/cache/shekel-workflow-audit` | josh | zizmor's cache of GitHub's answers |

systemd hands each service its token (`LoadCredential=`); neither is in an environment or in a home.

## Before apply

**The alert's token.** The alert reads Gitea as `shekel-ci-filler`, which is already a **Read**
collaborator on the copy and can write nothing (`forge/gitea/README.md`, "The filler's account"),
with a token of its own, scope `read:repository`: that scope reads a repository's runs and their
jobs (measured 2026-12-21 on a throwaway Gitea 28.4.0). Josh, in a terminal of his own:

```bash
sudo install -d -m 0755 /etc/shekel-scheduled-checks
tok=$(docker exec gitea gitea admin user generate-access-token --username shekel-ci-filler \
    --token-name scheduled-checks --scopes read:repository --raw) &&
    printf 'username=shekel-ci-filler\npassword=%s\n' "$tok" |
    sudo install -m 0600 /dev/stdin /etc/shekel-scheduled-checks/gitea; unset tok
echo 'REPOSITORY=http://127.0.0.1:3000/OWNER/NAME.git' |
    sudo install -m 0600 /dev/stdin /etc/shekel-scheduled-checks/checks.env
```

`OWNER/NAME` is the repository CI runs on.

**The audit's token** (ruling#5504). Without one, zizmor skips its five checks that ask GitHub,
warning only that it runs offline, so the audit refuses to run without one. Josh makes it on GitHub,
signed in as himself: Settings, Developer settings, Personal access tokens, **Fine-grained tokens**,
Generate new token:

- **Token name** `shekel-workflow-audit`, expiring a year from the day it is made.
- **Repository access**: **Public repositories**, no repository chosen, so it reads only what anyone
  can.
- **Permissions**: none.

Then, in a terminal of his own, the token pasted where `read` waits, and nothing echoed:

```bash
read -rs tok && printf '%s\n' "$tok" |
    sudo install -m 0600 /dev/stdin /etc/shekel-scheduled-checks/github; unset tok
```

**On the host:** the installed `quill` in josh's `~/.local/bin`, `notify-failure@.service`, and git
and docker with buildx on the audit's path. `install.sh apply` refuses where one is missing or a
file above is not as it says.

## Install it

Josh, from a checkout of `dev`:

```bash
sudo forge/scheduled-checks/install.sh apply
```

It installs the programs, the runner and the units, and starts both timers. Run again, it changes
nothing that is already so.

## Check it

Each service runs by hand at once, and its log is the journal's:

```bash
sudo systemctl start shekel-scheduled-checks.service
journalctl -u shekel-scheduled-checks --since today
sudo systemctl start shekel-workflow-audit.service
journalctl -u shekel-workflow-audit --since today
```

The alert prints a line for each check: no scheduled run has ended, the run was read before, it had
no failed job, or it failed and what the plan answered. The audit prints the `dev` commit it
audited, each finding and the plan's answer to each check it told. zizmor's line
`zizmor is running in offline mode` would mean it asked GitHub nothing; the folder
`/var/cache/shekel-workflow-audit` holds what it did ask.

The alert was installed so on this host at 1b652d1b3, 2026-12-21: every installed file equalled the
commit's, and the timer was on. A run by hand took under a second: it read both checks on the copy,
where no scheduled run had ended yet, told nothing, exited 0 and kept `{}`, its folder and file
josh's. Gitea recorded the token's use at the run's second. The timer's first run was on 2026-12-22,
9:02 AM EST. The same day a scheduled run of the tax-law watch, made to fail on the copy, was told
to the plan by a start of the service by hand: it filed a High priority card and kept the run's
number (task#5759). Not run here yet: `install.sh remove`.

The audit was installed so on this host at 7c578cd21, 2026-12-21: every installed file and unit
equalled the commit's. GitHub's `dev` held no audit until step#4378 landed, so the audit's timer was
turned off again on 2026-12-21, and its one run by hand fetched, through a drop-in removed after, a
copy whose `dev` was 7c578cd21. That run took 8.6 s, its clone, uv's cache and Python made from
nothing. It audited `.github/` online, found nothing and told nothing, and zizmor printed no offline
warning. Its folders were josh's, and zizmor's cache held GitHub's advisories for each of the 8
actions pinned. zizmor run once more by hand, with `-v` and the same token, clone and files, printed
no `skipping` line, where without a token it prints one for each of the five (task#5145). Its log
named impostor-commit, known-vulnerable-actions and ref-version-mismatch asking GitHub.
ref-confusion reads only a `uses:` pinned to a tag or branch, and each of the 17 here is pinned to a
commit. stale-action-refs reports only under `--pedantic` (zizmor's `docs/audits.md`), which the
audit does not run, as CI's zizmor did not when it ran online.

The audit's timer was turned on by `install.sh apply` on 2026-12-22, once step#4378 was in GitHub's
`dev` (16ea98f56); every installed file and unit equalled that commit's. The timer, off since the
day before, started a run at once for the 07:00 it had missed. It audited GitHub's `dev` at its tip,
31e7640fd, in 6.9 s with zizmor 1.33.1: it found nothing, printed no offline warning, and asked
GitHub again for the advisories of the 8 actions pinned. The timer's first run at its own hour was
on 2026-12-23, 7:01 AM EST, on a computer up since the day before: it audited `dev` at its tip then,
dd2e76914, in 4.0 s, with the same result. Not run here yet: a finding told to the plan, a failure
told by the audit's alert, a missed day's run at a boot, and `install.sh remove`.

## Replace a token

**The alert's.** Mint a new one as above under a new `--token-name`, write it over the file
(`sudo install -m 0600` replaces it), and delete the old one as `forge/gitea/README.md`, "To replace
the token", says.

**The audit's, each year before it expires** (the one made 2026-12-21 expires 2027-12-21). Make a
new one as above, write it over the file as above, then delete the old one on GitHub's page of
fine-grained tokens. zizmor ends a run whose token GitHub refuses (`401 Unauthorized`, measured with
a made-up token), so a token left to expire fails each run, and that failure is told to the plan.

The next run reads the new token; nothing need be restarted.

## Remove it

```bash
sudo forge/scheduled-checks/install.sh remove
```

It stops and deletes every unit, the timers' records of when they last ran, the programs and the
runner, what was read, and the audit's clone and cache. Left, for Josh to delete by hand: the three
files in `/etc/shekel-scheduled-checks`, the token in Gitea (`forge/gitea/README.md`, "To replace
the token", deletes one) and the token on GitHub.
