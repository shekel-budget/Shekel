# The forge's move to its package

The commands that take the live forge from its clone, `/opt/docker/gitea/shekel`, to the package
`homelab-forge`, each with its way back. Step#6275 runs them. This file is history once the last
step is done, and that step's pull request deletes it.

**What was rehearsed.** Each block was run from this file on 2026-12-23, in zsh, on a throwaway
forge made from the clone's own commit, with only the paths, the port and the names in capitals
changed: every step but 12, every way back, the steps again after those, each other end of step 7,
and a night between two steps. The units were a user's own, in systemd's two folders, and scripts
stood in for `sudo`, `homelab-apply` and `pacman`. The journal's `_PID=1` lines and step 14's search
of the installed packages were read on this machine itself.

**What was not:** `homelab-apply` of this package, any of it under root's own systemd, CI's slots
while Gitea is down, step 12, the homelab's tests on step 10's merge, and how long the real forge
and the real snapshots take.

**When.** After step#5338 has landed in `dev`, and after step#5884 is done. In the daytime, with
about an hour and a half free. Nobody pushes to Gitea during steps 7 and 8.

- **After any of steps 1 to 5** it can wait for another day: the forge and its nightly copy go on as
  they were.
- **Steps 6 to 11 are one sitting,** done well before 1:30 AM. After step 6 the night's copy fails
  until step 7 is done, and after step 7 the night's snapshots leave out the forge's new folder
  until step 10 is.
- **No version of Gitea or PostgreSQL moves in it.** Step 1 chooses a commit that pins the two
  images already running. A newer one waits for another day, as an upgrade (`README.md`,
  "Upgrades").

**Who.** A block marked Josh's he runs in a terminal of his own, one at a time. The session runs the
rest. It reads each answer before it gives him the next block, and an answer that is not the one
written here is a STOP. The session writes these into a block before he gets it:

- `C`: the commit of Shekel's `dev` to install, its full id, chosen in step 1.
- `COPY`: the folder of the last copy, which step 7 prints.
- `H`: the homelab's commit to install, made in step 10.

**To go back,** run the ways back of the steps done, the last one first. Steps 13 and 14 have none.

## The day

**1. Look** (the session's). It changes nothing.

```bash
pacman -Q homelab-apply homelab-notify homelab-backup homelab-forge
docker inspect gitea gitea-db --format '{{.Name}} {{.State.Health.Status}} {{.Config.Image}}'
git fetch -q origin && git show C:forge/gitea/docker-compose.yml | grep ' image: '
git -C /opt/docker/gitea/shekel rev-parse --short=8 HEAD; git -C /opt/docker/gitea/shekel status --short
```

The first three packages are there, and `homelab-forge` was not found, unless step 3 is done
already. Both containers are `healthy`, on the same two images `C` pins, tag and digest. The clone
is at `0b354510`, with no line after it. `C` is the newest commit of `dev` that holds this file and
pins those two.

Then no CI job may be waiting or running, since Gitea stops in step 7. It must print four zeros:

```bash
for repository in shekel-budget/Shekel josh/scratch; do
    for now in queued in_progress; do
        sed -n 's/^password=/Authorization: token /p' ~/.config/shekel-forge/credential |
            curl -fsS -m 10 -H @- \
                "http://127.0.0.1:3000/api/v1/repos/$repository/actions/runs?status=$now" |
            jq .total_count
    done
done
```

**2. The newest off-site copy restores** (Josh's), by the old weekly test.

```bash
sudo systemctl start gitea-restore-check.service; echo "exit=$?"
```

It takes about half a minute and prints `exit=0`. It shows that the copies this move could fall back
on are whole. There is nothing to undo.

**3. The package** (Josh's).

```bash
sudo homelab-apply C
pacman -Q homelab-apply homelab-forge
```

He reads the diff and types the first characters of `C`. The last two lines must both name `C`. If
they say `homelab-forge` was not found, the `homelab-apply` installed until now did not know this
package yet: it installed the one that does, and he runs the same two lines again.

The apply that installs it lists each of the forge's files as new. Its end looks like a failure and
is what is expected: `is installed, but:`, that `homelab-forge.service` did not start, and what
`root-inputs-check` finds. His phone shows `Homelab: homelab-forge.service FAILED`, once. The
service refuses to start a forge with no data, and there is none in its folder until step 7. The
forge in use runs on.

Then the session reads:

```bash
pacman -Qkk homelab-forge
journalctl -u homelab-forge -n 5 -o cat --no-pager
stat -c '%i %a %U' /var/lib/homelab-forge
docker inspect gitea --format '{{.State.Health.Status}} {{index .Config.Labels "com.docker.compose.project.working_dir"}}'
```

It must print `0 altered files`; a line that says `/var/lib/homelab-forge/data is empty`;
`256 700 root`, where 256 says the folder is a subvolume of its own; and
`healthy /opt/docker/gitea/shekel/forge/gitea`, the forge as it was.

The way back:

```bash
sudo pacman -R homelab-forge && sudo systemctl reset-failed homelab-forge; echo "exit=$?"
```

It asks `Do you want to remove these packages?`, answered `y`. The empty folder stays, and nothing
reads it. The next commit of `dev` applied installs the package again, with the same end and alert.

**4. The secrets** (Josh's), copied, never made anew: a new `SECRET_KEY` would lose every second
factor.

```bash
sudo cp -a /opt/docker/gitea/secrets/. /var/lib/homelab-forge/secrets/
sudo diff -r /opt/docker/gitea/secrets /var/lib/homelab-forge/secrets && sudo ls -ln /var/lib/homelab-forge/secrets
```

It must list `internal_token`, `jwt_secret` and `secret_key`, each `-r--------` and 1100's. The way
back:

```bash
sudo find /var/lib/homelab-forge/secrets -type f -delete
```

**5. The new forge is tried on last night's copy** (Josh's), with no network, beside the one in use.
Each repository in an old copy holds a file that runs the secret check from the clone, which the new
forge does not have, so the trial takes it out, as the move does.

```bash
sudo bash -euo pipefail -c '
trial=/var/lib/homelab-forge/rehearsal
copy=$(find /opt/docker/backups/gitea -mindepth 1 -maxdepth 1 -name "20*Z" | sort | tail -n 1)
rm -rf "$trial"
cp -a --reflink=always "$copy" "$trial"
find "$trial/data/git/repositories" -path "*.git/hooks/pre-receive.d/secret-check" -print -delete
/usr/lib/homelab-forge/check-copy.sh "$trial" /var/lib/homelab-forge/secrets /usr/lib/homelab-forge/set
rm -rf "$trial"
'; echo "exit=$?"
```

It takes about half a minute. It must name each repository twice: as the file is removed, and as
`a clean commit pushed, its tag was refused, and a made-up key was refused`. It ends
`check-copy: passed`, then `exit=0`. There is nothing to undo: run again, it starts afresh.

**6. The old units go** (Josh's). They have the names of the package's, and hide them.

```bash
sudo systemctl disable --now gitea-backup.timer gitea-restore-check.timer \
    && sudo rm /etc/systemd/system/gitea-{backup,restore-check}.{service,timer} \
    && sudo systemctl daemon-reload \
    && sudo systemctl start gitea-backup.timer gitea-restore-check.timer; echo "exit=$?"
```

It prints `exit=0`. Then the session reads:

```bash
systemctl show gitea-{backup,restore-check}.{service,timer} -p FragmentPath
systemctl list-timers 'gitea-*' --no-pager
```

Each of the four paths must start `/usr/lib/systemd/system/`, and the next runs be at about 1:40 AM
and on Sunday at about 5:30 AM. The way back:

```bash
sudo cp /opt/docker/gitea/shekel/forge/gitea/backup/gitea-{backup,restore-check}.{service,timer} \
    /etc/systemd/system/ \
    && sudo systemctl daemon-reload \
    && sudo systemctl enable --now gitea-backup.timer gitea-restore-check.timer; echo "exit=$?"
```

**7. The move** (Josh's). Gitea is down for about half a minute.

```bash
sudo bash -euo pipefail -c '
made=$(/opt/docker/gitea/shekel/forge/gitea/backup/backup.sh --leave-stopped)
echo "$made"
copy=$(sed -n "s/^gitea-backup: \(.*\) made; repositories in it: .*/\1/p" <<<"$made")
homelab-forge-put-back "$copy" /usr/lib/homelab-forge/set
find /var/lib/homelab-forge/data/git/repositories -path "*.git/hooks/pre-receive.d/secret-check" -print -delete
systemctl start homelab-forge
'; echo "exit=$?"
```

It makes a last copy by the old script, which leaves Gitea stopped, so nothing is written after it.
Then the installed program puts that copy in the new folder: it reads all of it before it changes
anything, takes the old containers away, loads the database's dump and starts the new Gitea. Until
the old check's file is out of each repository, every push is refused.

It must say `the forge is up from`, name a `secret-check` file in each repository, and end `exit=0`.
The session notes `COPY`, the folder in the line that ends `repositories in it:` and their number.
The old data folder is not touched.

**Any other end** is a STOP. The session reads which of these it is:

```bash
docker ps -a --filter name='^gitea' --format '{{.Names}}: {{.Status}}'
docker container inspect gitea --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'
```

- **Gitea's folder is still in `/opt/docker/gitea/shekel`:** nothing was changed. If `gitea` is
  `Exited`, `docker start gitea` starts the old forge again. One such end is a package pacman does
  not find whole, or another install or a deploy running: the lines before `nothing was changed` say
  which.
- **The second says `No such container`:** the copy is part-way back. Josh finishes it with the
  block below, or goes back with the one after it.
- **Gitea's folder is in `/var/lib/homelab-forge/sets`:** the copy is in, and what comes after it
  failed. The same two choices.

To finish, with the copy that was made:

```bash
sudo bash -euo pipefail -c '
homelab-forge-put-back COPY /usr/lib/homelab-forge/set
find /var/lib/homelab-forge/data/git/repositories -path "*.git/hooks/pre-receive.d/secret-check" -print -delete
systemctl start homelab-forge
'; echo "exit=$?"
```

**The way back** starts the old forge on its own data folder, as it was when Gitea stopped, with the
database of the same moment. What was written to Gitea since is lost from it, so each session pushes
its branches again. The new folder's data is set aside as `data.replaced-STAMP`, never deleted, and
an empty folder is left in its place. While that is empty the package's service never starts the new
forge beside the old database; it fails and alerts instead, at each boot, until the package is
removed (step 3's way back) or the move is made again.

```bash
sudo bash -euo pipefail -c '
copy=COPY
new=/var/lib/homelab-forge
test -s "$copy/gitea.dump"
cd /opt/docker/gitea/shekel/forge/gitea
systemctl stop homelab-forge
docker compose rm --stop --force gitea
docker compose rm --stop --force db
if test -d "$new/data"; then mv -T "$new/data" "$new/data.replaced-$(date -u +%Y-%m-%dT%H%M%SZ)"; fi
install -d -o 1100 -g 1100 -m 0700 "$new/data"
docker volume rm --force gitea-pgdata
docker volume create gitea-pgdata
docker compose up --detach --wait db
docker compose exec -T db pg_restore -U gitea -d gitea --exit-on-error --single-transaction <"$copy/gitea.dump"
docker compose up --detach --wait gitea
'; echo "exit=$?"
```

It prints `exit=0` in about half a minute. `exit=1` alone, with nothing before it, says `COPY` is
not the copy's folder, and nothing was changed. Stopped part-way, it is run again. Step 8's first
block must then pass on the old forge too.

**8. The checks** (the session's), in every repository, as the sessions' account.

```bash
docker exec gitea bash -c 'cd /var/lib/gitea/git/repositories && printf "%s\n" */*.git' |
    GITEA_TOKEN=$(sed -n 's/^password=//p' ~/.config/shekel-forge/credential) \
        xargs /usr/lib/homelab-forge/check-gitea.sh gitea shekel-session
```

It must name the repositories step 5 named, each with
`a clean commit pushed, its tag was refused, and a made-up key was refused`, and end
`check-gitea: passed`. Then:

```bash
systemctl is-active homelab-forge
systemctl --failed --no-pager
```

It must print `active` and list no unit. A `shekel-ci-slot@N.service` in the list gave up while
Gitea was down, and alerted: Josh starts it again (`forge/ci-runner/README.md`, "The slots").

**9. A copy at once** (Josh's), so that the newest one is of the new shape before a snapshot looks
for it.

```bash
sudo systemctl start gitea-backup.service; echo "exit=$?"
sudo find /var/lib/homelab-forge/copies -mindepth 1 -maxdepth 2
sudo find /var/lib/homelab-forge -name .nobackup
```

It must print `exit=0`, then one folder named by its time in UTC, and in it `data`, `gitea.dump`,
`refs` and `set`. The last command prints nothing: that marker once hid the live data from the
backups. There is nothing to undo.

**10. The homelab's lists,** which name the forge's new folder. First Josh saves what `/opt/docker`
holds, so that the homelab's `main` has all of it:

```bash
/opt/docker/scripts/git-snapshot.sh; git -C /opt/docker status -sb
```

It must end with `## main...origin/main` alone. Then the session, in `~/projects/homelab-5338`,
merges that `main` into the branch `card/5338` and pushes the branch, never `main`:

```bash
git fetch origin && git merge --no-ff --no-edit origin/main && git push origin HEAD
git rev-parse HEAD HEAD^2 origin/main && git --no-pager diff --stat origin/main HEAD
```

A merge that stops is settled before it goes on. `H` is the first id printed, and the next two must
be the same id. The files listed are the two lists, `RESTORE.md`, `bootstrap.sh`, `update-stack.sh`
and their tests. The tests must pass on it (`pytest tests`). Then Josh:

```bash
sudo homelab-apply H
git -C /opt/docker pull --ff-only; echo "exit=$?"
```

The diff shows `/var/lib/homelab-forge` in both lists. The apply ends with
`homelab's main is moved to H`, and with what `root-inputs-check` finds, and the pull prints
`exit=0`.

The way back is a commit on top, since the homelab's `main` takes no older one. The session makes
it, and Josh runs the same two lines with its id in place of `H`:

```bash
git revert --no-edit -m 2 H && git push origin HEAD && git rev-parse HEAD
```

To go forward again after it, this step is done again from its start, and before its merge the
session takes that commit, `R`, back in its turn:

```bash
git revert --no-edit R
```

If the merge then says `Already up to date`, `H` is this revert, the first id printed, and there is
no second. Its way back is `git revert --no-edit H`, with no `-m 2`.

**11. Both snapshots, then the weekly test on the off-site one** (Josh's).

```bash
sudo systemctl start restic-snapshot.service restic-offsite.service; echo "exit=$?"
sudo systemctl start gitea-restore-check.service; echo "exit=$?"
```

It takes about a quarter of an hour, and prints `exit=0` twice. Then the session reads:

```bash
journalctl -u gitea-restore-check -I -o cat --no-pager | grep -E '^(restore-check|check-)'
```

It must name step 9's copy, then each repository, and end `check-copy: passed`. `-I` shows the
newest run alone. There is nothing to undo.

**12. The check** (Josh's).

```bash
sudo root-inputs-check
```

It lists every file root acts on that another account can write, and exits 1 while there is any. No
line may be about the forge. The session puts one that is on step#5224's card, and in no commit,
since this repository is public.

**13. `/copy`, at the top of the disk** (Josh's). It is probably a copy of Gitea's data, left on
2026-12-15 by a command that failed. He looks first:

```bash
sudo find /copy -mindepth 1 -maxdepth 1; sudo du -sh /copy
```

It should hold `data`, `gitea.dump` and `refs`, and nothing else. Anything else is a STOP. Once he
says it may go:

```bash
sudo rm -rf /copy; echo "exit=$?"
```

**There is no way back from this step.**

**The next morning** the session reads the night:

```bash
journalctl _PID=1 JOB_TYPE=start -u gitea-backup -u restic-snapshot -u restic-offsite -S today -o short --no-pager
journalctl -u gitea-backup -S today -o cat --no-pager
systemctl --failed --no-pager
```

Each of the three must have a `Starting` line of that night and then its `Finished` line, and no
unit may have failed. (`systemctl show` cannot say it: after a restart of the machine it answers
`success` for a unit that never ran.) Once it has run, at about 9:00 AM,
`journalctl _PID=1 JOB_TYPE=start -u shekel-scheduled-checks -S today -o short --no-pager` must show
the same two lines: it reads Gitea's own record of the jobs its schedule ran.

## A week or more later

**14. The clone and the old folders go,** once a Sunday's restore test has passed by its own timer.
**There is no way back from this step:** step 7's needs all three. The session reads first:

```bash
journalctl _PID=1 JOB_TYPE=start -u gitea-restore-check -S -8d -o short --no-pager
git -C /opt/docker/gitea/shekel status --short
git -C /opt/docker/gitea/shekel stash list
git -C /opt/docker/gitea/shekel log --oneline --branches --not --remotes
docker ps -aq | xargs docker inspect --format '{{.Name}} {{range .Mounts}}{{.Source}} {{end}}' | grep /opt/docker/gitea
pacman -Qlq $(pacman -Qq | grep '^homelab-') | xargs -d '\n' grep -lsF -d skip -e /opt/docker/gitea -e /opt/docker/backups/gitea
grep -rlsF -e /opt/docker/gitea -e /opt/docker/backups/gitea /etc/systemd/system
```

It must print that Sunday's `Starting` line and its `Finished` line, then nothing: the clone holds
no work of its own, no container uses the folder, and nothing installed names it. The build of
production's image is what may still name it: it fetches `main` from Gitea's data folder by its path
(step#4380), so a release holding the new path is installed first, by `sudo shekel-install`. Then
Josh:

```bash
sudo rm -rf /opt/docker/gitea /opt/docker/backups/gitea; echo "exit=$?"
```

It prints `exit=0`. If step 7 was gone back from, or finished by its second block, the data folders
it set aside are still there, and go the same way (`README.md`, "Put a copy back"). The snapshots
keep the old copies about six months more (`README.md`, "A copy from before the package"). Then the
session deletes this file, by step#6275's pull request, with what that card names in `README.md`,
and removes `~/projects/homelab-5338` and its branch.
