# The scheduled checks' alert on this host

Gitea sends no mail, so a failed run of the calendar sweep or the tax-law watch on the copy in this
host's Gitea would reach nobody. Each day this folder's service reads Gitea's own record of each
check's newest scheduled run that has ended, and tells the plan tracker of one in which a job
failed, through the installed `quill alert` (ruling#5416). The plan files a High priority card for
the first failure and nothing more while that card is open. A run cancelled, by hand or at a job's
own time limit, tells nothing (ruling#5417).

The alerts' key never enters Gitea, which hands every repository secret to every job of every branch
(measured 2026-12-21, task#5144), so neither workflow has an alert job. GitHub emails its own runs'
failures until the switch-over (step#4383).

## What runs

| Unit | When | As | What it does |
| --- | --- | --- | --- |
| `shekel-scheduled-checks.timer` | daily, 14:00 UTC | | starts the service, and a missed day at the next boot |
| `shekel-scheduled-checks.service` | by the timer | josh, a token that reads the copy | `tools/update/scheduled_alert.py`, whose docstring says what is read and told |

**14:00 UTC** is after both checks' Monday schedules, which Gitea reads in UTC: the sweep's at
07:00, the watch's at 12:23. A run that has not ended by then is read the next day.

**Each run is read once.** The newest run read of each check is kept in the service's state folder,
and kept only once the plan took the failure or there was none to tell. So a run whose reading or
telling failed is read again the next day, and a failed run whose card is done with files no second
card.

**It runs from files installed for it**, the program and each file it loads, by `python3 -S`, with
no package installed (ruling#5159). Neither a broken install of packages nor any run of either check
can stop it. After a change to a file `install.sh` lists in `PROGRAM`, run `install.sh apply` again.

**A failure of its own reaches Josh by a push** (`notify-failure@`): Gitea unreachable or refusing,
the plan taking nothing, or what was read not kept. Its journal says which check and why.

## Where everything lives

| Path | Owner | What |
| --- | --- | --- |
| `/etc/shekel-scheduled-checks/checks.env` | root, 0600 | `REPOSITORY=http://127.0.0.1:3000/OWNER/NAME.git`, the copy it reads |
| `/etc/shekel-scheduled-checks/gitea` | root, 0600 | the account and its token, `username=` and `password=` lines |
| `/usr/local/lib/shekel-scheduled-checks/tools` | root | the program (`install.sh`, `PROGRAM`) |
| `/var/lib/shekel-scheduled-checks/read.json` | josh | the newest run read of each check |

systemd hands the service the token (`LoadCredential=`); it is in no environment and in no home.

## Before apply

**The token.** The service reads Gitea as `shekel-ci-filler`, which is already a **Read**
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

`OWNER/NAME` is the repository CI runs on. **On the host:** the installed `quill` in josh's
`~/.local/bin`, and `notify-failure@.service`. `install.sh apply` refuses where either is missing or
a file above is not as it says.

## Install it

Josh, from a checkout of `dev`:

```bash
sudo forge/scheduled-checks/install.sh apply
```

It installs the program and the two units and starts the timer. Run again, it changes nothing that
is already so.

## Check it

The service runs by hand at once, and its log is the journal's:

```bash
sudo systemctl start shekel-scheduled-checks.service
journalctl -u shekel-scheduled-checks --since today
```

It prints a line for each check: no scheduled run has ended, the run was read before, it had no
failed job, or it failed and what the plan answered.

Installed so on this host at 1b652d1b3, 2026-12-21: every installed file equalled the commit's, and
the timer was on. A run by hand took under a second: it read both checks on the copy, where no
scheduled run had ended yet, told nothing, exited 0 and kept `{}`, its folder and file josh's. Gitea
recorded the token's use at the run's second. Not run here yet: a failed run told to the plan
(task#5147 proves it), a run the timer started, and `install.sh remove`.

## Replace the token

Mint a new one as above under a new `--token-name`, write it over the file (`sudo install -m 0600`
replaces it), and delete the old one as `forge/gitea/README.md`, "To replace the token", says. The
next run reads the new one; nothing need be restarted.

## Remove it

```bash
sudo forge/scheduled-checks/install.sh remove
```

It stops and deletes both units, the timer's record of when it last ran, the program and what was
read. Left, for Josh to delete by hand: the two files in `/etc/shekel-scheduled-checks`, and the
token in Gitea (`forge/gitea/README.md`, "To replace the token", deletes one).
