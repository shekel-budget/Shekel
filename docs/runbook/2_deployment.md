# Shekel Operations Runbook: Deployment

Section 2 of the runbook, whose contents and quick reference are
[`docs/runbook.md`](../runbook.md).

## 2. Deployment

### 2.1 Deploying a New Version

Production runs from root's own folders (ruling#5292): `/etc/shekel` holds its compose files, its
deploy, `.env` and `secrets/`, and `/var/lib/shekel` its dumps and the record of checked versions.
Two commands change what runs there, and every release is both, in this order (ruling#5433):

```bash
sudo shekel-install <commit>   # production's files, from that commit of main
sudo shekel-deploy             # pull :latest, deploy if the image is new
```

The commit is the one the image was built from, the release's merge into `main`. A deploy started
before its install refuses and prints the install to run. An account in the group `shekel-deployers`
runs both with no password until step#5229 removes the rule (ruling#5828), and a session runs them
only on the developer's word (ruling#5295).

This host can also build production's image itself, by `sudo shekel-build`, from the `main` of its
own Gitea (`forge/app-image/README.md`). The same group runs it with no password, and a session only
on the developer's word (ruling#6402). Until the switch-over that `main` is a copy, which may hold
commits that never landed here, and no deploy runs an image built so until step#6096.

A self-hosted install runs the image CI builds and signs, and updates by 2.2. Development is
`docker-compose.dev.yml`.

**The install** puts production's package, `packages/homelab-shekel`, in place: the compose files,
the deploy and restore, `deploy/valkey/` and the other files its `PKGBUILD` lists. It takes only a
commit `main` holds, which root fetches itself, asks for nothing, and prints each file it changes.
Exit 0 is installed, and so is exit 1 with `is installed, but:`, which lists what a step after the
install found (`forge/host/README.md`, "shekel-install: production's package"). It starts and
restarts no container: 2.5 says when each file reaches the running stack.

**The deploy** pins the image by its full reference, `SHEKEL_IMAGE=<address>@sha256:<digest>` in
`/etc/shekel/.env`. Its other forms:

```bash
sudo shekel-deploy sha256:abc...   # deploy one specific digest
sudo shekel-deploy --rollback <address>@sha256:abc...
                                   # return to a version root's record holds (2.3)
sudo shekel-deploy --dry-run       # resolve, verify, report the pre-flight, change nothing
sudo shekel-deploy --dump-only     # step 5's dump alone, its path printed last; nothing else
```

- **How it runs.** Each run is a unit of root's service manager, `shekel-deploy`, so nothing of the
  caller's environment reaches it, and a terminal that closes does not stop it:
  `journalctl -u shekel-deploy` holds every run's output. One run goes at a time, and a run and an
  install each refuse while the other goes. Its settings are the installed copy's own, and it
  refuses to start when a file it reads, or a folder above one, is one another account could write.
- **`--rollback`** takes the full reference of a version in root's record of checked versions,
  `/var/lib/shekel/checked-versions`, that the machine's docker holds, and refuses any other before
  anything is touched. It runs that copy: it pulls no version and checks no signature again, as the
  automatic rollback (step 8) does, since the image's address may serve it no longer, and after a
  move its signature names the repository's earlier home, which step 2 refuses. Files of another
  commit are a warning (2.3). The rest is a deploy's: the pre-flight, the dump, the rewrite, the
  health wait and step 8. It takes `--dry-run`, and no digest.
- **`--dump-only`** takes no other argument (`-h` aside). Beyond the daemon check, the database's
  running-check, the dump and its readback it makes no call: no pull, no pre-flight, no pin written,
  and no container started, stopped or recreated. It names its dump
  `shekel_prod_dump_<current pin>_<ts>.dump`, never `predeploy`, so a release rehearsal's same-day
  dump is never mistaken for a deploy's restore point.

**What it does (in order):**

1. Resolves the target's full reference (pulls `:latest` from the repository's address, or an
   explicit `sha256:...` at that address; `--rollback`'s is its argument, held on the machine). A
   target the pin already names and the app runs healthy is nothing to deploy: it asks step 3 of it,
   adds it to the record if it is not there and passes step 2, and stops, unless the files in place
   pin another PostgreSQL major than the one running, which it then moves to (2.7). Before it stops
   it deletes what a move that was cut off left (2.7). A target the pin names that the app does not
   run healthy, as after a refused rollback (2.3), is exit 1 with an alert: a deploy starts nothing
   there.
2. `cosign verify` against the keyless OIDC identity of `.github/workflows/docker-publish.yml`.
   Aborts if `cosign` is missing. No argument skips it. Not for `--rollback`.
3. **The installed files.** Refuses unless production's package was built from the image's own
   commit, its `org.opencontainers.image.revision` label, and none of its files has changed since
   (`pacman -Q` and `-Qkk`), naming the install that puts them right.
4. **Migration pre-flight.** Lists `migrations/versions` in *both* images, reads the database's
   Alembic stamp, and refuses up front a target that cannot resolve it (an image older than the
   database). It reports the revisions the target adds: a **migration-bearing** release. Then it
   asks whether each image can run under the compose files in place, whose migrate service runs
   `scripts/owner_entrypoint.sh`: an image built before card step#2166 holds none, so as a target it
   is refused up front, and where it is the previous image a failure is not rolled back by a re-pin
   (2.3). Nor is it where the previous version is not in the record. A version that is not, but that
   the app runs healthy and whose signature passes step 2's check, is added here first. Once the
   target has passed, it pulls the database's or Valkey's image where the compose files pin one the
   machine does not hold, and says whether those files pin another PostgreSQL major than the one
   running: such a deploy **moves the database** (2.7). `--dry-run` does all of this without
   deploying, and is refused where a deploy would be.
5. **`pg_dump -Fc` of the whole database** into `/var/lib/shekel/dumps/`, root's and readable by the
   group `shekel-dumps` alone (ruling#5487), written to a `.part` file and renamed only after
   `pg_restore -f /dev/null` decodes every data block of it (a table-of-contents read passes a
   truncated archive). **No dump, no deploy** -- a dump failure aborts *before* the pin is touched.
   A deploy that moves the database stops the app first, and carries this dump across here (2.7).
6. Rewrites `SHEKEL_IMAGE` in `/etc/shekel/.env` and runs `docker compose up -d --pull never app`
   there, which starts only images the machine holds, each fetched by now. Compose runs the one-shot
   migrate service first, from the same image, and starts the app only once it exits 0. The deploy
   runs there: its step 3 runs the migrations, the reference seed and the audit-trigger check in ONE
   transaction, committed together or not at all. A deploy that fails fails the `up`, with the app's
   new container created and not started. Containers running another image than the target are a
   failure too.
7. Polls the app container's healthcheck for up to 4 minutes, adds the version to root's record once
   it is healthy, and alerts by ntfy either way.
8. **On failure**, stops the migrate container if it is still running the deploy, and the new app
   container, re-reads the stamp, and either re-pins the previous image, the copy the machine holds,
   or refuses (2.3). A run that is stopped during 6 or 7 is a failure too.

**A registry that stops answering** never holds a run for good, which would refuse every other
deploy, restore and install (task#6095). Every image a run starts, it fetches before step 5, and
each pull and each signature check is stopped after 10 minutes, saying
`had not finished after 600s, so it was stopped`. A pull that is stopped ends the run with nothing
changed: run it again once the registry answers. A check that is stopped is a check that failed. A
rollback and a restore pull nothing while the machine holds the images the compose files in place
name.

**The emergency command** is `sudo shekel-deploy-unchecked`, which takes the deploy's own arguments
and asks for a password. It is the same deploy, but it checks no signature and consults no record,
says `UNCHECKED` in its first line and its alert, and is for a day the check itself cannot run. The
version it leaves running is not in the record. Where CI signed it, the next deploy checks it and
adds it. Where CI did not, **the next deploy has no automatic rollback**: a failure is refused,
naming the emergency command's `--rollback`, or the unchecked restore where the failed release had
migrated the database (2.3).

After a deploy, `~/projects/Shekel/deploy/verify_prod_deploy.sh <the deploy's start time>`, from the
main checkout at the release's commit, checks production read-only: health, the login gate's
redirects, that gunicorn holds no superuser or owner password in its environment or its secret files
(names only, no value printed), and the log since the deploy. Its header names its checks, and the
one false failure it knows (BAL-628, after an in-place restart).

**The code is `deploy/` in this repository**, but no checkout's copy ever rolls production: what
runs is the package's, `/etc/shekel/deploy`, reached by the links `shekel-deploy`,
`shekel-deploy-unchecked`, `shekel-restore` and `shekel-restore-unchecked` in `/usr/local/bin`. A
change to `deploy/` reaches production by a release's install. Installing the machine's first
package is `forge/host/README.md`'s.

### 2.2 Updating a Self-Hosted Install

A self-hosted install is the README's Quick Start: the image CI builds and signs on `main`, and the
configuration files of the commit that image was built from. A release changes both, so an update
takes both, by the README's Updating section. Migrations run in the migrate service, which
`docker compose up` runs from the new image before it starts the app. The README's steps check no
signature; `deploy/README.md`'s `cosign verify` command does.

### 2.3 Rolling Back

**In production, `shekel-deploy`'s re-read stamp decides.**

When the new image fails (compose rejects it, as it does when the deploy fails in the migrate
service; its containers run another image; its app container reports unhealthy; it is not healthy
within 4 minutes; or the run itself is stopped before it is), `shekel-deploy` first stops the
migrate container if it is still running the deploy, so step 3 can commit nothing more, and stops
the new app container, so a failed release is not left serving. Then it re-reads the database's
Alembic stamp, starting the database first where the failed start left it down. That stamp, not the
release, decides what happens:

- **The previous image can resolve the stamp.** The release migrated nothing, or the deploy's step 3
  failed and rolled back: since plan step `X-cv` the migrations, the reference seed and the
  audit-trigger check are ONE transaction, so a failure there leaves the stamp unmoved even for a
  migration-bearing release. The script saves the failed containers' logs beside the dump, the
  migrate container's then the app's, in one file (the dump's name with `.failed-container.log` for
  `.dump`), re-pins the previous image and waits for it to be healthy. The alert says
  `FAILED, rolled back`. Nothing is restored. When the previous image does not come up either, see
  below.
- **The previous image cannot resolve the stamp.** Step 3 COMMITTED and something later failed (the
  deploy's step 4, the first user's seed; or the app's start, its static copy, or the app never
  became healthy). Re-pinning would give a second failed deploy -- reproduced as
  `CommandError: Can't locate revision identified by ...` (finding F-8) -- so the script
  **refuses**, leaves the pin at the new image, saves the logs, and names the ways out:
  1. **Start the new pin again**, offered when the new image resolves the stamp (it wrote it):
     `cd /etc/shekel && sudo docker compose up -d app`, which runs the deploy again first and then
     starts the app. Nothing is restored and nothing is lost. The right first move when the run was
     only stopped, or when the log shows a transient failure, such as a release that was only slower
     than the health window. Once it runs healthy nothing else is to do: the next deploy checks it
     and adds it to root's record.
  2. **Restore the pre-deploy dump and return to the previous image**, one command (below). This
     discards everything written since the dump.
- **The stamp could not be re-read** (the database container did not answer, or start). The script
  claims nothing about a commit and leaves the pin. Once the database answers, roll back by hand
  (below) with the command the refusal printed: its pre-flight reads the stamp and refuses up front,
  naming the restore, if the previous image cannot resolve it.
- **The migrate container could not be stopped.** It may still be inside step 3, so no stamp read is
  final: the script refuses and leaves the pin. `docker stop shekel-prod-migrate`, then the rollback
  by hand the refusal printed. An app container that will not stop is a warning only (ruling#3539):
  it runs no migration and cannot move the stamp, so the decision goes on, and the output says it
  may still be serving the new image.
- **The previous image cannot run under the compose files in place.** An image built before card
  step#2166 has no `scripts/owner_entrypoint.sh`, which the migrate service runs, so re-pinning it
  would bring nothing up. The pre-flight asks, and `--dry-run` says so. On a failure the script
  refuses and leaves the pin at the new image, and the way back it names is the compose files that
  image ran under as well as its reference, with what the re-read stamp shows: whether that image
  resolves it or the dump must be restored first.
- **The previous version is not in root's record of checked versions**, and the pre-flight could not
  add it: it was not running healthy, or cosign did not verify it, as with a version CI never signed
  that the emergency command left (2.1). The pre-flight says which. On a failure the script refuses
  and leaves the pin at the new image, and each way back above is named by its unchecked command.
  Where the previous image can resolve the stamp, it is
  `sudo shekel-deploy-unchecked --rollback <previous full reference>`; where it cannot,
  `sudo shekel-restore-unchecked` with that reference and the dump.

**A run stopped** by `sudo systemctl stop shekel-deploy`, or ended by an error no step expects, does
the same when it comes after the pin's rewrite (2.1's step 6) and before the app is healthy. It
gives `this run stopped (exit <n>) before <version> was seen healthy.` as the reason, in its output
and its alert, and is done within ten minutes. A stop ends the run with exit 143, whatever came of
it, so read which. Stopped before that rewrite, a run has changed nothing, unless it moves the
database (2.7).

**After two failed releases, the way back is the first one's.** A release that failed and was not
rolled back stays at the pin, stopped, so the release after it takes it for the previous version,
and its own refusal and dump lead back to it. Each refusal says when the version it names was not
running healthy as the run started. The way back to the version before both is then the one the
first run printed, with the dump it took: `journalctl -u shekel-deploy`.

**A rollback by hand** is `sudo shekel-deploy --rollback <previous full reference>`: the reference
whole, `<address>@sha256:<digest>`, as those refusals print it, or as the deploy printed its
`current pin:`. It does what the automatic rollback does: it runs the copy on this machine, pulls no
version and checks no signature of it again, so it works where the image's address serves it no
longer, as the old address after a move. A reference root's record does not hold
(`/var/lib/shekel/checked-versions`, one a line), or the daemon does not, is refused before anything
is touched. It keeps the rest of a deploy: the pre-flight, which refuses up front if the previous
image cannot resolve the stamp (the restore below is then the way back) or cannot run under the
compose files in place (the compose files it ran under go back with it), the dump, the rewrite, the
health wait, and the automatic rollback of its own failure to the pin it found.

**A rollback changes the image alone**, so the previous version runs under the failed release's
files until its own are installed. Each kind of rollback, the restore too, warns of that and names
the install that ends it, which is not always to be run.

**First read which PostgreSQL major the previous version's files pin.** A release that moved the
database to another major leaves it there, though the release itself was rolled back (2.7), and
files that pin the major it left bring no database up. The run that moved it says
`Leave the installed files in place`: do that. No later run can tell that it was moved, so each says
`after this run the database is on PostgreSQL <n>` above the install it names. With that install's
commit:

```bash
git -C ~/projects/Shekel show <commit>:docker-compose.yml | grep 'image: postgres'
```

It prints `image: postgres:<n>-alpine@sha256:...`.
**Where that is another major than the run gave, leave the installed files in place**; the way back
to it is 2.7's. Where it is the same one, run the install, then make the stack's containers again
under those files, since compose does not see that a mounted file's text changed:

```bash
sudo shekel-install <commit>
cd /etc/shekel && sudo docker compose up -d --force-recreate --wait; echo "exit=$?"
```

**Read the saved log first** (the path is in the output and the ntfy alert). The migrate container's
log comes first and names the deploy step that failed; the app's follows. Together they say whether
a restart can clear it.

**When the re-pinned previous image does not come up either.** The script then ends
`rollback container also unhealthy; manual intervention required`, and the alert says
`FAILED, rollback UNHEALTHY`. It prints the same when the re-pin's own `compose up` failed and
usually nothing started (finding BAL-540), and when the pin could not be written back, which
`failed to rewrite SHEKEL_IMAGE` above it says. The re-pin's `up` runs the previous image's deploy
in the migrate service first, so a fault both images meet in the deploy fails that `up` as well,
with the app created and not started: `docker ps -a` shows `shekel-prod-migrate` exited with a
nonzero code, and `docker logs shekel-prod-migrate` names the step. The previous image knows the
stamp's revision, so the migration level is not the cause; something both images meet is: schema
drift the stamp does not record, the data, or the environment. Whether the dump can help turns on
step 3: if the saved log has no `Database initialised: ONE transaction, committed.`, the failed
release committed nothing past the deploy's steps 1 and 2 (idempotent: the schemas and the web
login's grants, which every deploy re-runs), so the fault predates the deploy and the dump holds it
too: restoring cannot help, and the fault is repaired in place. If step 3 did commit, what it wrote
may be the fault, and restoring the dump (below) is a candidate.

An app whose deploy passed but whose own start fails crash-loops under `restart: unless-stopped`,
each pass restarting gunicorn alone: since card step#2166 the app's start runs no deploy. Docker
waits between passes, from a tenth of a second up to about a minute, so `docker ps` may show it `Up`
for seconds at a time with `(health: starting)` during a pass or `Restarting` during a wait. The
tell is `docker inspect shekel-prod-app --format '{{.State.Status}} {{.RestartCount}}'`: a state of
`restarting`, or a restart count that grows between two readings two minutes apart. Stop it before
repairing and start it after, with an `up` that runs the deploy again first. `.env` is root's, so
compose takes `sudo` there:

```bash
cd /etc/shekel
sudo docker compose stop app      # a crash-looping app retries on its own under `restart: unless-stopped`
# ... repair what the saved log names ...
sudo docker compose up -d app     # the deploy, in the migrate service, then the app
```

A missing audit trigger is the case the X-cv rehearsal measured: every image since C-13 counts them
at every deploy, since card step#2166 in the migrate service, so the release's deploy refuses and
the re-pinned image's deploy refuses the same database, and no app is left running. Since ruling
`R-BAL129` the release's refusal names each audited table missing its trigger and, for a trigger
dropped by hand, prints the statements that re-create them, each ending in `;`. Each has this form
and runs as the database owner (the app role has DML only), between the stop and the start above:

```sql
CREATE TRIGGER audit_<table> AFTER INSERT OR UPDATE OR DELETE ON <schema>.<table>
    FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func();
```

```bash
docker exec shekel-prod-db psql -U shekel_owner -d shekel -v ON_ERROR_STOP=1 \
    -c '<the statements from the saved log>'
```

The owner logs in over the database container's own socket, which asks no password. (Measured
2026-11-13 on a throwaway stack from card step#2166's branch: as the owner this form dropped and
re-created `audit_transactions`, and as the web login `CREATE TRIGGER` was refused,
`permission denied for table transactions`.)

If the refusal names a table newly added to `AUDITED_TABLES`, its migration did not attach the
trigger, and the migration is the fix. An image older than `R-BAL129` prints only a count, and its
`flask db upgrade` advice does not re-create a dropped trigger. (Measured 2026-09-23 in the X-cv
rehearsal's second pass, before card step#2166, when the app's own start ran the deploy, on a copy
of production's data with one audit trigger dropped and the 6-3 release image `876fbf5c5bf7` as the
previous image: the release's saved log named `budget.transactions` and printed one statement;
`docker compose ps` showed the crash-looping previous container as `Up 4 seconds (health: starting)`
51 seconds after the re-pin created it, after 5 restarts: its first pass ran 11 seconds and the next
four about 8 seconds each, and the waits between them grew from 0.1 to 1.6 seconds, where an earlier
rehearsal of the same image and fault ran 11 to 12 second passes with waits of at most a quarter of
a second, so that container was up nearly all the time; the stop, that statement run through `psql`
as printed, and the start above brought it up healthy in about 15 seconds, with the re-created
trigger identical to the dropped one and no table changed.)

**Restoring discards everything written since the dump was taken** -- minutes of real entries in a
budgeting app. The restore keeps the failed state first, as a safety dump beside the dump, and names
it, so that window stays recoverable. It is one command (ruling#5486), whose two arguments the
refusal and its alert print, and it asks for a password:

```bash
sudo shekel-restore <previous full reference> \
    /var/lib/shekel/dumps/shekel_prod_predeploy_<digest>_<ts>.dump; echo "exit=$?"
```

It asks nothing before it starts, since the command typed is the answer. First it refuses, with
nothing changed, a version root's record or the machine's docker does not hold, a dump outside
`/var/lib/shekel/dumps` or one that does not decode end to end, a version that cannot resolve the
stamp the dump holds or cannot run under the compose files in place, a database or Valkey image
those files pin that the machine does not hold and cannot pull, and files that pin another
PostgreSQL major than the one running (2.7). Then, in this order:

1. It stops the app, so nothing is written between the safety dump and the restore.
2. It puts the pin back on the previous version, so the failed release never starts on the restored
   database.
3. It runs the installed `scripts/restore.sh`, which takes the safety dump and restores the dump in
   ONE transaction that first drops the app's schemas, so a table the failed release's migration
   added goes with them (`pg_restore --clean` alone drops only what the dump holds, and refused on
   such a table: finding#3674), and a restore that fails part way changes nothing. It then hands
   every object to the owner login, `shekel_owner`, with the database container's provisioning
   script, as a dump from before the cutover names the superuser as each one's owner; and starts the
   app, so the previous image's deploy runs in the migrate service before its app serves.
4. It waits up to 4 minutes for both containers to run the version healthy, and alerts either way.

`sudo shekel-restore-unchecked` is the same restore, with the same two arguments, for a version the
record does not hold: it asks no record, says `UNCHECKED` in its first line and its alert, and adds
nothing to the record. A refusal prints whichever of the two takes the previous version.

`restore OK:` and `exit=0` end the rollback. Any other end prints the state it left and what to run
next: after a transaction that rolled back, the same command again once its error is put right.

**After any rollback**, automatic, by hand or by the restore, the image production runs is graded by
the check it passed at its own release: `deploy/verify_prod_deploy.sh` at the commit the image was
built from, which its label names (ruling#3701). This checkout's copy may check what that image
never promised, and fail it for that. It must print `VERIFY OK`:

```bash
rev=$(docker inspect shekel-prod-app --format '{{index .Config.Labels "org.opencontainers.image.revision"}}') \
    && [ -n "$rev" ] && f=$(mktemp) \
    && git -C ~/projects/Shekel show "$rev:deploy/verify_prod_deploy.sh" > "$f" \
    && bash "$f" "<the time the rollback started>"; echo "exit=$?"
```

Against an image with no label it stops at the label and runs no check (measured 2026-11-13).

### 2.4 First-Time Setup

A new install follows the README's Quick Start. The backup scripts (`backup.sh`,
`backup_retention.sh`, `verify_backup.sh`; `docs/backup_runbook.md` 3.1 schedules them) are neither
among the files it downloads nor in the image, so they run from a checkout of this repository.

### 2.5 Production's Files and How a Change Reaches Them

The maintainer's homelab runs Shekel in **shared mode**: the bundled `shekel-prod-nginx` service is
parked in the `disabled` profile and a separately-managed Nginx at `/opt/docker/nginx/` proxies
traffic from the dedicated `shekel-frontend` Docker bridge to `shekel-prod-app:8000`. The Shekel app
is NOT on the wider `homelab` network: that network hosts unrelated co-tenants (Jellyfin, Immich,
UniFi) and would expose Gunicorn directly to any of their compromise paths (audit findings
F-020/F-129 closed in Commit C-33).

The repository is the source of truth for every file below, and the host's copy matches it byte for
byte; drift between them is a deployment-integrity bug (security-2026-04-15 finding F-021).

| Repo path | Runtime path on the host | Put there by |
|-----------|--------------------------|--------------|
| `docker-compose.yml` | `/etc/shekel/docker-compose.yml` | `shekel-install` |
| `deploy/docker-compose.prod.yml` | `/etc/shekel/docker-compose.override.yml` | `shekel-install` |
| `deploy/valkey/` (`users.acl`, `start.sh`) | `/etc/shekel/deploy/valkey/` | `shekel-install` |
| `deploy/postgres/provision_roles.sh` (0755) | `/etc/shekel/deploy/postgres/provision_roles.sh` | `shekel-install` |
| `deploy/nginx-shared/nginx.conf` | `/opt/docker/nginx/nginx.conf` | a copy by hand |
| `deploy/nginx-shared/conf.d/shekel.conf` | `/opt/docker/nginx/conf.d/shekel.conf` | a copy by hand |

`shekel-install` puts more in place than the stack reads, the deploy and the nightly audit cleanup
among it: `packages/homelab-shekel/PKGBUILD` lists every file. What no package holds is the host's
own, root's, in `/etc/shekel`: `.env`, `secrets/` (`docs/runbook_secrets.md`), and postgres's
certificate and key in `deploy/postgres/` (4.12).

#### A change to the stack's files

A change to a file `shekel-install` puts in place lands in `dev` as any other change does and
reaches production by a release, which installs the files of the image's own commit before it
deploys the image (2.1). Never edit an installed file: the deploy refuses while one has changed.
Undoing the edit by hand does not end that, since pacman compares each file's time too (measured
2026-12-22, pacman 7.1.0); installing again does, `sudo shekel-install <the installed commit>`,
which `pacman -Q homelab-shekel` names.

An install restarts no container. When the new text reaches the running stack:

- **A compose file:** at the deploy, whose `up` makes the app's containers again, and the database's
  or Valkey's where the file changed that service. Where it pins another PostgreSQL major, only the
  deploy may start it (2.7).
- **`deploy/valkey/`:** once Valkey restarts, `docker restart shekel-prod-valkey` after the deploy,
  since compose does not see that a mounted file's text changed. Limited requests fail closed for
  the seconds it is down.
- **`provision_roles.sh`:** once the database's container restarts, `docker restart shekel-prod-db`.
  It runs at a cluster's first boot, in a restore and by hand, each with the old text until then.

A change that needs more than its files (a renamed `.env` variable, a new file under `secrets/`, a
restart above) carries host steps of its own, in 2.6.

#### A change to the shared Nginx's files

They are the homelab's stack's, in no package of this repository, so a release that changes one
carries the copy as a host step (2.6), from the main checkout once it is at the release's commit:

```bash
# 1. Copy each changed file into place.
cp ~/projects/Shekel/deploy/nginx-shared/nginx.conf         /opt/docker/nginx/nginx.conf
cp ~/projects/Shekel/deploy/nginx-shared/conf.d/shekel.conf /opt/docker/nginx/conf.d/shekel.conf

# 2. Validate before reload.
docker exec nginx nginx -t

# 3. Reload without dropping connections.
docker exec nginx nginx -s reload

# 4. Confirm the change is live.
curl -sSI https://shekel.saltyreformed.com | head
```

If `nginx -t` reports an error in step 2, do not reload. Write the previous text back, which the
homelab's repository holds, and rerun `nginx -t`:

```bash
git -C /opt/docker show HEAD:nginx/nginx.conf > /opt/docker/nginx/nginx.conf
```

`cp` and `>` write into the file that is there. The container mounts `nginx.conf` as one file, so a
`git checkout` or an `mv`, each of which puts a new file in its place, never reaches the running
Nginx.

#### Verifying the host matches the repo

The package's files are checked against what its install wrote, and its version names the commit
they are from; the Nginx's two against the main checkout, at that commit:

```bash
pacman -Q homelab-shekel
sudo pacman -Qkk homelab-shekel; echo "exit=$?"
diff -u ~/projects/Shekel/deploy/nginx-shared/nginx.conf         /opt/docker/nginx/nginx.conf
diff -u ~/projects/Shekel/deploy/nginx-shared/conf.d/shekel.conf /opt/docker/nginx/conf.d/shekel.conf
```

`0 altered files`, `exit=0` and two empty diffs are a match. Anything else is an incident:
investigate before installing or copying again, because the host change may carry an undocumented
production fix that must be brought into the repo first. Every deploy makes the package's check
itself and refuses on a difference.

#### Bringing up shared mode on a new machine

The homelab's `RESTORE.md` and `bootstrap.sh` rebuild this host, from its backups; these are
Shekel's parts of it.

1. Install `homelab-apply`, then production's package, `sudo shekel-install <commit>`, each by
   `forge/host/README.md`. The commit is the one the image to run was built from.

2. Put back what no package holds: `.env`, and `secrets/` with each file's group and mode
   (`docs/runbook_secrets.md`, "Disaster Recovery"). Make postgres's certificate and key if the
   backup does not hold them (4.12.1).

3. Make the `shekel-frontend` network. The subnet is pinned so Gunicorn's `FORWARDED_ALLOW_IPS`
   literal matches it (audit findings F-015 and F-020, Commit C-33):

   ```bash
   docker network ls --filter name=shekel-frontend
   # If missing:
   docker network create shekel-frontend \
       --driver bridge \
       --subnet 172.32.0.0/24
   ```

4. In `/opt/docker/docker-compose.yml`, attach the shared nginx service to `shekel-frontend` in
   addition to the networks it already joins (`docker compose up -d nginx` there applies it).
   cloudflared does not join it: it reaches nginx over its own `edge-tunnel` bridge (ruling#3942),
   and the Shekel ingress rule in `/opt/docker/cloudflared/config.yml` goes through nginx, never
   straight at `http://shekel-prod-app:8000` (`deploy/README.md`, "Shared Mode").

5. Start the stack, whose first boot on an empty database volume makes every login, then restore the
   newest dump into it (3.2):

   ```bash
   cd /etc/shekel && sudo docker compose up -d --wait; echo "exit=$?"
   ```

### 2.6 Host Steps a Release Carries

A release is two commands (2.1): `shekel-install` puts the files of production's package in place,
and `shekel-deploy` changes the image pin, and moves the database where those files pin another
PostgreSQL major (2.7), its automatic rollback re-pinning the previous image onto whatever files are
in place, or refusing when that image cannot run under them (2.3). Neither writes what no package
holds (`.env`, `secrets/`, postgres's certificate and key, the shared Nginx's files), and neither
restarts a container because a mounted file's text changed (2.5). A card whose change needs one of
those writes the steps here, one subsection naming the card, each with its rollback and what was
measured; `/release` runs them at its step 11 for each card the release carries, after the
developer's "Logged out, deploy now", from `~/projects/Shekel` at `main`. A step that needs root is
the developer's to run, since the `sudo` rule names those two commands alone. A step marked as
coming before the merge into `main` runs at `/release` step 5 instead, and one marked as coming
before the dry run at step 9. Where a subsection says how its release runs, `/release` reads that
before its step 1, and it wins over the skill's own words. Once production runs a card, its
subsection is history, and the next change to this section deletes it.

#### PostgreSQL 19 and the monitoring exporter's login (step#5603)

**How this release runs.** It carries this card and nothing else (ruling#5625), as it moves the
database (2.7). So its cut is the merge that landed the card in `dev`, wherever `dev`'s tip is by
then, and all that `dev` held before that merge is released first. This prints that merge, then the
commit before it:

```bash
git log -2 --first-parent --format='%H %s' \
    "$(git log --first-parent --diff-filter=A --format=%H origin/dev -- plan/ships/5603)"
```

Where `git diff --quiet <production's commit> <the second>` exits 1, production lacks some of what
came before: a release whose cut is the second goes first, and this one follows once it is live.

The database's container makes the exporter's login, `postgres_exporter`, from a password file the
exporter reads too (ruling#5627, `docs/runbook_secrets.md`). Both steps are the developer's.

**1. The password file**, before the dry run, and so before the install. Docker starts no database
container while a declared secret's file is missing, so once the new files are installed a deploy
without it fails:

```bash
python3 -I -c 'import secrets; print(secrets.token_urlsafe(32), end="")' \
    | sudo install -m 0644 /dev/stdin /etc/shekel/secrets/postgres_exporter_password; echo "exit=$?"
sudo stat -c '%a %U:%G %s %n' /etc/shekel/secrets/postgres_exporter_password
```

It must print `exit=0`, then `644 root:root 43` and the file's name. Nothing reads it yet. The way
back, once no installed compose file names it, is
`sudo rm /etc/shekel/secrets/postgres_exporter_password`.

**2. The exporter**, after the deploy's `VERIFY OK`. Until this step it logs in with its old
password, which the new cluster does not hold, so Shekel's database graphs have a gap and nothing
else notices. The change to the homelab's files is the block below, which the first command takes
from this file:

```bash
awk '/^```diff$/{p=1; next} /^```$/{p=0} p' ~/projects/Shekel/docs/runbook/2_deployment.md \
    > /tmp/exporter.patch
cd /opt/docker && git apply /tmp/exporter.patch \
    && docker compose -f monitoring/docker-compose.yml up -d shekel-postgres-exporter && sleep 2
docker exec shekel-postgres-exporter wget -qO- http://127.0.0.1:9187/metrics | grep '^pg_up'
```

It must print `pg_up 1`. Then `git commit` the two files, and remove the old connection string,
which nothing reads: `rm monitoring/secrets/shekel_pg.env monitoring/secrets/shekel_pg_dsn`. The way
back, before that `rm`, is `git apply -R /tmp/exporter.patch` and the same `up`.

```diff
diff --git a/RESTORE.md b/RESTORE.md
--- a/RESTORE.md
+++ b/RESTORE.md
@@ -126,5 +126,6 @@ give 10.10.101.101 back to the desktop.
 7. **Monitoring:** `docker compose -f monitoring/docker-compose.yml up -d`. Dashboards and
    alerts come from git; metrics/log history starts over. Re-set the `postgres_exporter`
-   password in the Shekel and Immich DBs to match `monitoring/secrets/*_pg_dsn`.
+   password in the Immich DB to match `monitoring/secrets/immich_pg_dsn`. Shekel's database
+   makes its own from `/etc/shekel/secrets/postgres_exporter_password`.
 8. **Re-arm backups and timers:**
    ```sh
diff --git a/monitoring/docker-compose.yml b/monitoring/docker-compose.yml
--- a/monitoring/docker-compose.yml
+++ b/monitoring/docker-compose.yml
@@ -536,9 +536,14 @@ services:
         reservations:
           memory: 32M
-    # postgres-exporter v0.19.1 doesn't honor DATA_SOURCE_NAME_FILE despite
-    # docs claiming it does. Switching to env_file with the DSN preformatted
-    # as KEY=VALUE; the file is chmod 600 inside a 700 secrets dir.
-    env_file:
-      - /opt/docker/monitoring/secrets/shekel_pg.env
+    # The login is made by Shekel's database container from the same
+    # password file (deploy/postgres/provision_roles.sh), so the password
+    # has one home, root's. The user name has no flag.
+    command:
+      - --datasource.uri=shekel-prod-db:5432/shekel?sslmode=require
+      - --datasource.pass-file=/run/secrets/postgres_exporter_password
+    environment:
+      DATA_SOURCE_USER: postgres_exporter
+    secrets:
+      - postgres_exporter_password
     networks:
       - monitoring
@@ -802,6 +807,8 @@ secrets:
   # rename of file + ntfy user from "diun" to "wud" is deferred to
   # avoid touching ntfy server.yml ACLs in this change.
-  # postgres exporter DSNs moved to env_file: directive (see exporter services
-  # above). v0.19.1 does not honor DATA_SOURCE_NAME_FILE.
+  # Shekel's exporter's password, in Shekel's own secrets folder.
+  postgres_exporter_password:
+    file: /etc/shekel/secrets/postgres_exporter_password
+  # Immich's exporter reads its DSN from env_file (its service above).

 # ============================================================================
```

**Measured** 2026-12-22 on throwaway containers of both pins, PostgreSQL 19.0 and the exporter's
v0.21.1: the script's login answered `pg_up 1` over TLS 1.3 with the patch's settings, and the
compose file as patched parses. A secret's file in a folder the account running compose cannot enter
still reached the container, as `/etc/shekel/secrets` needs.

**Going back from this release.** The deploy moves the database to PostgreSQL 19 (2.7). The version
before this release has no such move in its package, so once the database is on 19 its files are
never installed: they pin 18, and nothing installed with them carries the data back. A failed
release leaves that version running on 19, under this release's files (ruling#6302), and the
exporter then still needs step 2. The way back to 18 is a release whose files pin 18 again: it holds
the move, which goes either way.

### 2.7 The Database's PostgreSQL Major

The compose files pin the database's image, and with it PostgreSQL's major. One major cannot open
another's files, so when the installed files pin another major than the one running, the deploy
carries the data across by itself before it starts the release (ruling#5624). It goes to a newer
major or an older one alike. An install, a restore and `docker compose` carry nothing. So from an
install whose files pin another major until its deploy has ended, run no `docker compose up` in
`/etc/shekel`: it would start that major on the other's files ("The image's own refusal", below).

Below, 18 is the major before the move and 19 the one after it.

**What it does**, in the place of 2.1's step 5, once every check has passed and every image is held:

1. It stops the app, so nothing more is written, and takes the pre-deploy dump.
2. It starts 19 in a container and on a volume of its own, both named `shekel-prod-db-next`, while
   18 still runs. It loads the dump there, makes the logins with `provision_roles.sh`, and compares
   the two: each database and its settings, each role's name, every table's rows and every sequence.
3. It stops 18, copies 19's files into the database's volume beside 18's, starts 19 on that copy,
   which nothing outside its container can reach, and compares again.
4. It puts the copy in its place and deletes 18's files. The pre-deploy dump is all that is kept of
   them (ruling#5626).

The deploy then goes on at 2.1's step 6. Shekel is down from 1 until the release runs healthy.

**The dry run**, and the deploy before it changes anything, says so:

```text
the compose files pin PostgreSQL 19, and the database runs 18: this
  deploy MOVES the database.  The app is stopped, and the dump loaded into
  19 and compared with 18 before 18's files are deleted.
```

The dry run ends with
`dry-run: would stop shekel-prod-app and move the database from PostgreSQL 18 to 19.` above its
usual last lines. Where the two agree, it says
`the database runs PostgreSQL 19, the major the compose files pin.` instead.

**Room on the disk.** The move writes two copies of the database beside the old one. So the deploy,
and its dry run, first ask for free space of three times 18's files (about 300 MB in December 2026)
where the database's volume is. With less they refuse, with nothing changed, and say how much is
free and how much is asked for: `the disk shekel-prod-db's volume is on has <n> MB free`. Free some,
then run it again.

**A failure before 19 is in place** brings 18 and the app back as they were, on files nothing has
written to. The error that stopped it comes first, then
`the move to PostgreSQL 19 did not finish; bringing PostgreSQL 18 back ...`, then one of these, and
the alert says the same:

- `PostgreSQL 18 and <version> are back, and nothing is lost.`
- `NOT everything came back (above).` Shekel is down and its data is whole. Run the command printed
  under it: `sudo docker start shekel-prod-db shekel-prod-app`. A disk that something else filled
  during the move ends here, after minutes, since docker can start nothing on it. Free some space
  first. Until then the last lines may not reach the journal, nor the alert the phone.

Where the error is `PostgreSQL 19 does not hold what 18 does`, it lists each line that differs and
says what such a line means. Either way the release's files are still installed and pin 19. Once the
cause is put right, run the deploy again, which starts the move over, or run the
`sudo shekel-install` the output names, which puts the running version's files back, once 2.3's read
of them says they pin 18. Until one of those, run no `docker compose up`, and a restore is refused.

**A run cut off.** One stopped by `sudo systemctl stop shekel-deploy` first brings Shekel back,
within ten minutes. Stopped before 19 is in place, it goes back to 18, as above. Stopped after, it
stays on 19: the previous version runs there, or is refused where the release had migrated the
database, as below. A power cut leaves it no time to, so Shekel stays down until it is started by
hand. What is in the database's volume says how, whatever moment the power went:

```bash
sudo ls /var/lib/docker/volumes/shekel-prod-pgdata/_data
```

- It lists no `19`: `sudo docker start shekel-prod-db shekel-prod-app`, and then all that the
  paragraph above says of a failure. An `incoming` there is a copy nothing reads.
- It lists `19`: `cd /etc/shekel && sudo docker compose up -d app`. The data is on 19, whole and
  checked, whatever is listed beside it.

Do not go by the journal's last line, which a power cut can lose. The run prints these three
commands before it stops 18, so `journalctl -u shekel-deploy` has them too.

Then run the deploy again. It starts the move over, or, with 19 in place, deletes what the last step
had left: 18's files, and `shekel-prod-db-next`, a full copy of the database. A run that starts a
release does that once it has its dump. One that says `already at target; nothing to do.` does it
too, and takes none. Until a deploy has, both stay. Its dry run says so:
`A move that was cut off left a copy of it, shekel-prod-db-next`.

**A failure after 19 is in place** leaves the database on 19, holding the same rows, and the
previous version runs on it (ruling#6302). The deploy rolls back or refuses as 2.3 says, with one
difference: where it would name the install of the previous version's files, it says
`Leave the installed files in place: they pin PostgreSQL 19, which the database runs now.` Do that.
Those files pin 18, and 2.3's install and `up -d --force-recreate` would take the database down. No
later run knows of the move: a `--rollback`, a restore, or another release that fails and is rolled
back. Each names that install under `after this run the database is on PostgreSQL 19`, to be run
only if those files pin 19, as 2.3 reads it. They pin 18, so do not run it. The restore 2.3 names
works as it says there, onto 19.

**The way back to 18** is a move like the first, made by the previous version's own files. It needs
that version's package to hold the move, as each from step#5603's release on does. Run the two one
after the other:

```bash
sudo shekel-install <the previous version's commit>
sudo shekel-deploy --rollback <the previous version's full reference>; echo "exit=$?"
```

Nothing written on 19 is lost: the dump is of 19 as it stands. A version already at the pin is moved
too, and the run says
`already at target, but on another PostgreSQL major than the compose files pin.` Where 18 cannot
load 19's dump, 19 and the app come back as above, and the release's files are to be installed
again. Where the release had migrated the database, that `--rollback` is refused, so 2.3's restore
comes first, under the release's files, which discards what was written since its dump, and then
these two. After `exit=0`, 2.3's `up -d --force-recreate` is safe.

**The image's own refusal.** The database's container restarts over and over, and its log says
`there appears to be PostgreSQL data in:`. The files in place pin another major than the data, and
something other than the deploy started them. Nothing is lost, since the image refuses before it
writes. A deploy refuses too, as it asks the running server, so first the files that pin the data's
own major go back. They are usually those of the install before the last:

```bash
docker logs --tail 30 shekel-prod-db 2>&1 | grep -A1 'appears to be'
grep ' homelab-shekel ' /var/log/pacman.log | tail -3
git -C ~/projects/Shekel show <commit>:docker-compose.yml | grep 'image: postgres'
```

The first prints a path that names the data's major, such as `/var/lib/postgresql/18/docker`. The
second lists the last installs, each version `r<count>.<commit>-1`. The third must print that major
for the commit chosen. Then:

```bash
sudo shekel-install <commit>
cd /etc/shekel && sudo docker compose up -d --force-recreate --wait; echo "exit=$?"
```

`exit=0` is Shekel running as it did. The release, or the way back, then goes by its usual two
commands.

**Measured** 2026-12-23, none of it on production:

- **The move**, by the functions the deploy calls, on a throwaway copy of dev's cluster, from 18.6
  to 19.0: both comparisons equal for every database, in about 40 seconds.
- **The image's refusal**, on a throwaway database and a service that waits on it, with both pins:
  18's data under files that pin 19, and 19's under files that pin 18, each refused in those words
  with the container `Restarting`. The files that pin the data's major and the `up` above exited 0,
  with every row there.
- **The deploy's own move**, on a throwaway machine laid out as production, its packages installed
  and a copy of its newest dump loaded: 18.6 to 19.0 and the release after it, `exit=0` in 33
  seconds, Shekel down for 25 of them. Both comparisons were equal, 19's files alone were left in
  the volume, and a sign-in worked. The exporter read 19 once 2.6's step for it was done.
- **A failure before 19 is in place**, one planted in each run: no dump, a login's password file
  missing, the load, a role and a setting the dump does not carry, a row written during the load, 18
  not stopping, a disk with too little room for the two copies (before the deploy asked for it), 19
  not starting on the second copy, a difference found there, the rename, and `systemctl stop` during
  the load and during the copy, the copy's container still at work. Each brought 18 and the app back
  with every row, Shekel down for 5 to 22 seconds, and the alert said so.
- **Too little room**: with 62 MB free, the dry run and the deploy refused, asking for 332, and the
  app stayed up. Once there was room the same deploy moved it.
- **A disk that something else fills**: during the copy, Shekel stayed down, with
  `NOT everything came back`. Once space was freed, the command printed under it brought everything
  back, every row as it was, and the next deploy finished the move, though docker still held the
  container that had made the copy. During the load, 18 and the app came back by themselves, and the
  next deploy was refused for room.
- **A power cut** during the load, during the copy, with 19 in place and 18's files not yet deleted,
  and once they were: Shekel started with every row, and the next deploy finished. In the last three
  the command was the one that `sudo ls` called for, and that deploy left 19's files alone in the
  volume and no `shekel-prod-db-next`. Cut before 18's files were deleted, the journal had lost the
  line that said 19 was in place, all three times it was tried.
- **A failure after 19 is in place**: a migration that failed, and `systemctl stop` as 18's files
  were deleted, left the previous version running on 19 with every row. After the stop, the next
  deploy deleted the copy it had left. A release that migrated and then did not start was refused
  its rollback, and the restore the output named worked onto 19. Files of 18 that could not be
  deleted stopped nothing.
- **A stop once the pin was written**, by `systemctl stop`, each with exit 143 and its alert. As the
  release's start had just removed the database's container, with nothing migrated: the database was
  started and the previous version ran on 19 with every row, 24 seconds after the stop. During the
  health wait of a release that had migrated: refused, and the restart the output names brought the
  release up healthy. Two seconds after its migrations began, by when they had committed: refused.
  Of releases that migrated nothing, during the health wait of one that moved nothing and of one
  that moved the database to 18, and as the migrate container of the first ran: the previous version
  was healthy within 19 seconds of the stop, on the major the database had been moved to.
- **The way back**, after rows were written on 19: a release whose files pin 18 carried them to 18,
  and so did the two commands above, the version already at the pin. Shekel was down for 24 seconds
  in the first, and 2.3's `up -d --force-recreate` was then safe.
