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
   adds it to the record if it is not there and passes step 2, and stops. A target the pin names
   that the app does not run healthy, as after a refused rollback (2.3), is exit 1 with an alert: a
   deploy starts nothing there.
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
   machine does not hold. `--dry-run` does all of this without deploying, and is refused where a
   deploy would be.
5. **`pg_dump -Fc` of the whole database** into `/var/lib/shekel/dumps/`, root's and readable by the
   group `shekel-dumps` alone (ruling#5487), written to a `.part` file and renamed only after
   `pg_restore -f /dev/null` decodes every data block of it (a table-of-contents read passes a
   truncated archive). **No dump, no deploy** -- a dump failure aborts *before* the pin is touched.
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
   or refuses (2.3).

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
service; its containers run another image; its app container reports unhealthy; or it is not healthy
within 4 minutes), `shekel-deploy` first stops the migrate container if it is still running the
deploy, so step 3 can commit nothing more, and stops the new app container, so a failed release is
not left serving. Then it re-reads the database's Alembic stamp. That stamp, not the release,
decides what happens:

- **The previous image can resolve the stamp.** The release migrated nothing, or the deploy's step 3
  failed and rolled back: since plan step `X-cv` the migrations, the reference seed and the
  audit-trigger check are ONE transaction, so a failure there leaves the stamp unmoved even for a
  migration-bearing release. The script saves the failed containers' logs beside the dump, the
  migrate container's then the app's, in one file (the dump's name with `.failed-container.log` for
  `.dump`), and re-pins the previous image. After a health failure it then waits for that image to
  be healthy; after a compose failure it does not wait. Nothing is restored. When the previous image
  does not come up either, see below.
- **The previous image cannot resolve the stamp.** Step 3 COMMITTED and something later failed (the
  deploy's step 4, the first user's seed; or the app's start, its static copy, or the app never
  became healthy). Re-pinning would give a second failed deploy -- reproduced as
  `CommandError: Can't locate revision identified by ...` (finding F-8) -- so the script
  **refuses**, leaves the pin at the new image, saves the logs, and names the ways out:
  1. **Start the new pin again**, offered when the new image resolves the stamp (it wrote it):
     `cd /etc/shekel && sudo docker compose up -d app`, which runs the deploy again first and then
     starts the app. Nothing is restored and nothing is lost. The right first move when the log
     shows a transient failure, such as a release that was only slower than the health window. Once
     it runs healthy nothing else is to do: the next deploy checks it and adds it to root's record.
  2. **Restore the pre-deploy dump and return to the previous image**, one command (below). This
     discards everything written since the dump.
- **The stamp could not be re-read** (the database container did not answer). The script claims
  nothing about a commit and leaves the pin. Once the database answers, roll back by hand (below)
  with the command the refusal printed: its pre-flight reads the stamp and refuses up front, naming
  the restore, if the previous image cannot resolve it.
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
files until its own are installed. Each kind of rollback, the restore too, warns of that and prints
the install that ends it. Run it, then make the stack's containers again under those files, since
compose does not see that a mounted file's text changed:

```bash
sudo shekel-install <the previous version's commit, as the warning printed it>
cd /etc/shekel && sudo docker compose up -d --force-recreate --wait; echo "exit=$?"
```

**Read the saved log first** (the path is in the output and the ntfy alert). The migrate container's
log comes first and names the deploy step that failed; the app's follows. Together they say whether
a restart can clear it.

**When the re-pinned previous image does not come up either.** After a health failure the script
then ends `rollback container also unhealthy; manual intervention required`. It prints the same line
when the re-pin's own `compose up` failed and usually nothing started (finding BAL-540); after a
compose failure it prints `WARN: the revert's compose up failed, or its containers do not run`
instead, and the version. The re-pin's `up` runs the previous image's deploy in the migrate service
first, so a fault both images meet in the deploy fails that `up` as well, with the app created and
not started: `docker ps -a` shows `shekel-prod-migrate` exited with a nonzero code, and
`docker logs shekel-prod-migrate` names the step. The previous image knows the stamp's revision, so
the migration level is not the cause; something both images meet is: schema drift the stamp does not
record, the data, or the environment. Whether the dump can help turns on step 3: if the saved log
has no `Database initialised: ONE transaction, committed.`, the failed release committed nothing
past the deploy's steps 1 and 2 (idempotent: the schemas and the web login's grants, which every
deploy re-runs), so the fault predates the deploy and the dump holds it too: restoring cannot help,
and the fault is repaired in place. If step 3 did commit, what it wrote may be the fault, and
restoring the dump (below) is a candidate.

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
stamp the dump holds or cannot run under the compose files in place, and a database or Valkey image
those files pin that the machine does not hold and cannot pull. Then, in this order:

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
  or Valkey's where the file changed that service.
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
and `shekel-deploy` changes the image pin, its automatic rollback re-pinning the previous image onto
whatever files are in place, or refusing when that image cannot run under them (2.3). Neither writes
what no package holds (`.env`, `secrets/`, postgres's certificate and key, the shared Nginx's
files), and neither restarts a container because a mounted file's text changed (2.5). A card whose
change needs one of those writes the steps here, one subsection naming the card, each with its
rollback and what was measured; `/release` runs them at its step 11 for each card the release
carries, after the developer's "Logged out, deploy now", from `~/projects/Shekel` at `main`. A step
that needs root is the developer's to run, since the `sudo` rule names those two commands alone. A
step marked as coming before the merge into `main` runs at `/release` step 5 instead, and one marked
as coming before the dry run at step 9. Where a subsection says how its release runs, `/release`
reads that before its step 1, and it wins over the skill's own words. Once production runs a card,
its subsection is history, and the next change to this section deletes it.

#### The monitoring exporter's login (step#5603)

The database's container makes the exporter's login, `postgres_exporter`, from a password file the
exporter reads too (ruling#5627, `docs/runbook_secrets.md`). Both steps are the developer's.

**1. The password file**, before the install. Docker starts no database container while a declared
secret's file is missing, so a deploy without it fails:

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

#### Production moves to `/etc/shekel` and `/var/lib/shekel` (step#5223)

The release carrying step#5223 takes production's files out of `/opt/docker/shekel` into root's own
folders (ruling#5292), and its deploy from the main checkout's script to production's package,
`homelab-shekel`, which `sudo shekel-install` installs from a commit of `main` (ruling#5413).
Nothing in the database changes. The release deploys first, by today's command from today's folder.
The cutover then moves the version that is running, and changes no image, so each of its steps is
undone without undoing the release.

- **Why the release goes first.** The new deploy refuses an image whose commit is not the installed
  package's (ruling#5433), and after a failure it returns only to a version in root's record
  (ruling#5291). No commit before this release holds the package, so this release is the first
  version the new deploy can check and record, and it can only once production runs it. Today's
  command deploys it with today's automatic rollback.
- **Why a copy and not a move.** Each file is copied, and today's folder stays whole until step 13.
  A container finds its files by the path it was made with, so with the folder gone from under the
  running stack none that reads a file there would start again, after a reboot either. With both
  folders in place a cutover stopped after any step, overnight included, leaves production and its
  nightly jobs working.

**Who and when.** The developer runs each block marked his, in a terminal of his own, one at a time,
and the session reads each answer before it gives him the next. `C` is the release's merge commit on
`main`, its full id, which the session writes into the block. All of it is one sitting between 6 AM
and 1 AM Eastern, since the nightly jobs run from 1:30 AM to about 5:45. He stays logged out of
Shekel from the deploy to the end of step 4. An answer that is not the one written here is a STOP.
To go back, run the ways back of the steps done, the last one first.

**How this release runs.** It is `/release`, but for these:

- **The command is today's**, `shekel-deploy` with no `sudo`, wherever `/release` says
  `sudo shekel-deploy` before step 2 below (its steps 4, 9 and 11): a link into `~/projects/Shekel`,
  whose script writes its dumps to `~/shekel-backups/`, where they stay, and the pin to
  `/opt/docker/shekel/.env`. What it does, and every way back from it, is 2.1 and 2.3 as they stood
  at production's commit, never this file's: `git show "$BASE":docs/runbook/2_deployment.md`.
- **`/release` step 1 reads the container's name** from `~/projects/Shekel/deploy/shekel-deploy.sh`,
  since `/etc/shekel` is not there yet.
- **`/release` step 9 installs nothing**, step 2 below being this release's install, and "Not now"
  at its step 10 leaves no file to put back.
- **`~/projects/Shekel` stays at production's commit until step 12**, so `/release` step 8's
  fast-forward of it waits, and its `uv sync` with it; the resync of `dev` does not. At `C` that
  script looks for production in `/etc/shekel` and refuses, `/etc/shekel/.env not readable`, with
  nothing changed. If the checkout has moved,
  `git -C ~/projects/Shekel checkout --detach <production's commit>` brings today's script back.
- **Step 1 comes before the merge into `main`** (`/release` step 5), and steps 2 to 13 after
  `/release` step 11's deploy and its `VERIFY OK`.
- **Another card's host file** that this release's image needs goes into `/opt/docker/shekel` before
  the deploy, by that card's own steps. The package brings the same file at step 2.

**1. The installer** (the developer's), before the merge into `main`. `shekel-install` is part of
`homelab-apply`, installed from a commit of `dev` that holds this card: the release's cut. First,
the line that has an upgrade leave the homelab's packages alone, without which `homelab-apply` does
not run:

```bash
pacman-conf IgnorePkg
```

It must print `homelab-*`. If it does not, `forge/host/README.md`, "The line in pacman.conf", has
the command that adds it.

If the cut's `forge/host/sources.toml` names the homelab, root's key for it comes next, by the three
steps of `forge/host/README.md`, "Root's key for the homelab": the installer that names it fetches
it at every later apply, so without the key this step's way back is refused. Then:

```bash
pacman -Q homelab-apply
sudo homelab-apply <the cut's full id>
```

The first line ends with the commit installed today: note it, as it is the way back. The second
shows `/usr/bin/shekel-install` and `/usr/bin/homelab-apply-hold` as new and `sources.toml` naming
`main`, asks for the commit's first characters, and installs. It ends `is installed, but:` with what
root-inputs-check finds, which is an install done (`forge/host/README.md`). Then the session reads:

```bash
pacman -Q homelab-apply; readlink -f /usr/bin/shekel-install /usr/bin/homelab-apply-hold
```

It must print the cut's id in the version, then `/usr/lib/homelab-apply/homelab_apply.py` and
`/usr/lib/homelab-apply/alone.py`. The second is the lock every deploy is started by: without it
none starts. Nothing of production's has changed. The way back is
`sudo homelab-apply <the commit noted>`, until step 2 is done.

**2. Production's package** (the developer's). The old command's link goes first, since pacman
refuses to install over a file no package owns:

```bash
readlink /usr/local/bin/shekel-deploy
sudo rm /usr/local/bin/shekel-deploy && sudo shekel-install C
```

The first line must print `/opt/docker/scripts/shekel-deploy.sh`. The install lists every file as
new, and ends as step 1's did. Then:

```bash
sudo pacman -Qkk homelab-shekel; echo "exit=$?"
stat -c '%a %U:%G %n' /var/lib/shekel /var/lib/shekel/dumps
```

It must print `0 altered files` and `exit=0`, then `755 root:root` and `750 root:shekel-dumps`.
Nothing running changes: the containers still use today's folder, and so does the nightly audit
cleanup, whose units in `/etc/systemd/system` come before the package's. The way back, in which
pacman asks `Do you want to remove these packages?`, answered `y`:

```bash
sudo pacman -R homelab-shekel \
    && sudo ln -s /opt/docker/scripts/shekel-deploy.sh /usr/local/bin/shekel-deploy
```

Where the install itself stopped, there is no package to remove (`target not found: homelab-shekel`)
and the old command's link is already gone, so the way back is the `sudo ln -s` alone.

**3. The host's own files** (the developer's): the pin, the secrets, postgres's certificate and key,
and the nightly dumps, each root's. The two secrets the app reads through its group keep group 65520
(step#5296), and postgres reads its key through group 70, its own in the image.

```bash
O=/opt/docker/shekel; N=/etc/shekel
sudo install -m 0600 $O/.env $N/.env \
    && sudo install -d -m 0700 $N/secrets \
    && sudo install -m 0640 -g 65520 $O/secrets/secret_key $O/secrets/totp_encryption_key \
        $N/secrets/ \
    && sudo install -m 0644 $O/secrets/*_password $N/secrets/ \
    && sudo install -m 0644 $O/deploy/postgres/server.crt $N/deploy/postgres/ \
    && sudo install -m 0640 -g 70 $O/deploy/postgres/server.key $N/deploy/postgres/ \
    && sudo cp -p $O/backups/shekel-*.dump /var/lib/shekel/dumps/; echo "exit=$?"
```

It prints `exit=0`. Then the read-back, which prints no secret's value:

```bash
sudo diff -rq /opt/docker/shekel/secrets /etc/shekel/secrets; echo "secrets=$?"
sudo cmp /opt/docker/shekel/.env /etc/shekel/.env; echo "env=$?"
sudo find /etc/shekel/.env /etc/shekel/secrets /etc/shekel/deploy/postgres /var/lib/shekel/dumps \
    -printf '%m %U:%G %p\n'
cd /etc/shekel && sudo docker compose config -q; echo "compose=$?"
```

It must print `secrets=0`, `env=0` and `compose=0`, with no line above any of them, and each entry
`0:0` but the two at `640 0:65520`, the key at `640 0:70`, and the dumps' folder, whose group is
`shekel-dumps`. `.env` is `600`, `secrets` `700`, and the four passwords `644`. The way back, while
nothing reads them (the dumps can stay):

```bash
sudo rm -r /etc/shekel/.env /etc/shekel/secrets /etc/shekel/deploy/postgres/server.crt \
    /etc/shekel/deploy/postgres/server.key
```

**4. The start from the new folder** (the developer's). It makes every container again, on the same
data volume and the same image, and runs the deploy's steps in the migrate service first, which
change nothing the release's own run left:

```bash
cd /etc/shekel && sudo docker compose up -d --force-recreate --wait; echo "exit=$?"
```

`--force-recreate` is what moves them: compose does not see that a secret's file has another path,
so a plain `up` leaves the app on today's folder, and it could not start again once step 13 removes
that. It prints `exit=0`. Then the session reads where each container's files are:

```bash
docker inspect shekel-prod-db shekel-prod-valkey shekel-prod-migrate shekel-prod-app \
    --format '{{range .Mounts}}{{if eq .Type "bind"}}{{println .Source}}{{end}}{{end}}' \
    | grep . | sort -u
```

Every line must start `/etc/shekel/`. Then 2.3's check of the image's own release, from the time
this step started, must print `VERIFY OK`, and the developer signs in, which reaches Valkey as
`VERIFY OK` does not. The way back, which starts the same version from today's folder:

```bash
cd /opt/docker/shekel && docker compose up -d --force-recreate --wait; echo "exit=$?"
```

**5. The deploy's alert token** (the developer's, ruling#5544): an ntfy account that may only post
to `alerts`, and its token, written straight into root's file and never shown. The account's
password is random and kept nowhere, since only the token is used.

The block is `docs/runbook_secrets.md`'s, "Rotating the deploy's alert token", its second, with what
it must print; there is no account to delete first. The way back, after which a deploy skips each
alert with a `WARN` line:

```bash
docker exec ntfy ntfy user del shekel-deploy; sudo rm /etc/shekel/secrets/ntfy_token
```

**6. The record's first line** (the developer's): the new deploy, given the version that is running.
It is the first run of root's copy, and it changes nothing but its record.

```bash
D=$(docker inspect shekel-prod-app --format '{{.Config.Image}}')
sudo shekel-deploy "${D##*@}"; echo "exit=$?"
echo "$D"; cat /var/lib/shekel/checked-versions
```

It must print, among its lines, `installed files: homelab-shekel` with `C` in the version,
`cosign verify OK.`, `added to the record of checked versions:` and
`already at target; nothing to do.`, then `exit=0` and the same reference twice. A refusal names
what it found and has changed nothing. The way back is `sudo rm /var/lib/shekel/checked-versions`.

**7. The two groups** (the developer's): `shekel-dumps` reads the dumps (ruling#5487), and
`shekel-deployers` runs the deploy and the installer without a password (ruling#5828).

```bash
sudo usermod -aG shekel-dumps,shekel-deployers "$USER" && id "$USER"; echo "exit=$?"
```

The line must name both. A program that is already running keeps the groups it started with, so each
terminal and each session has them only once he has logged out of the desktop and in again, which he
does after step 13; until then their `sudo shekel-deploy` asks for his password. The way back:

```bash
sudo gpasswd -d "$USER" shekel-deployers; sudo gpasswd -d "$USER" shekel-dumps
```

**8. The audit cleanup's hand copy** (the developer's, ruling#5827), which hides the package's:

```bash
sudo systemctl disable --now shekel-audit-cleanup.timer \
    && sudo rm /etc/systemd/system/shekel-audit-cleanup.service \
        /etc/systemd/system/shekel-audit-cleanup.timer \
    && sudo systemctl daemon-reload \
    && sudo systemctl start shekel-audit-cleanup.timer; echo "exit=$?"
```

It prints `Removed` with the timer's link in `timers.target.wants`, and `exit=0`. Then the session
reads:

```bash
systemctl show shekel-audit-cleanup.timer -p FragmentPath,ActiveState,UnitFileState
systemctl show shekel-audit-cleanup.service -p FragmentPath,WorkingDirectory
```

Both paths must start `/usr/lib/systemd/system/`, the timer be `active` and `static`, and the
service's folder be `/etc/shekel`. The way back:

```bash
sudo cp /opt/docker/shekel/shekel-audit-cleanup.service \
    /opt/docker/shekel/shekel-audit-cleanup.timer /etc/systemd/system/ \
    && sudo systemctl daemon-reload \
    && sudo systemctl enable --now shekel-audit-cleanup.timer
```

**9. The homelab's scripts** (the developer's, ruling#5829): one commit of the homelab repository,
`H`, which this card names on the board. It points the nightly dump and both backups at the new
folders. The session first checks that it merges clean, changing no file:

```bash
git -C /opt/docker status --short; git -C /opt/docker merge-tree --write-tree main H; echo "exit=$?"
```

It must print one tree id and `exit=0`. A file listed above them is an unsaved change: he runs
`/opt/docker/scripts/git-snapshot.sh` first, which commits it.

It changes no retention, so it deletes no backup that tonight's run would not: the snapshots taken
before it keep a history of their own beside the new ones. He reads the change and merges it:

```bash
git -C /opt/docker diff main...H
git -C /opt/docker merge --no-ff --no-edit H; echo "exit=$?"
```

It prints `exit=0`, and the scripts change at once, since the timers run them from this folder. The
way back, before step 13: `git -C /opt/docker revert --no-edit -m 1 <the merge's id>`.

**10. Each nightly job, once** (the developer's), one line at a time, each to `exit=0`:

```bash
sudo systemctl start shekel-audit-cleanup.service; echo "exit=$?"
sudo /opt/docker/scripts/dump-databases.sh --force; echo "exit=$?"
sudo systemctl start restic-snapshot.service; echo "exit=$?"
sudo systemctl start restic-offsite.service; echo "exit=$?"
sudo systemctl start docker-backup.service; echo "exit=$?"
```

On 2026-12-22 the four services took about 3 seconds, 5 minutes, 6 minutes and 2 minutes. The last
stops Jellyfin, UniFi and Calibre-Web for most of its run. Then what the local backup now holds:

```bash
sudo RESTIC_PASSWORD_FILE=<the local backup's password file> restic -r /mnt/media/.restic \
    ls latest /var/lib/shekel /var/lib/shekel/dumps /etc/shekel
```

The homelab's `RESTORE.md` names that file.

It must list `checked-versions`, a `shekel-<stamp>.dump` stamped minutes ago, and `/etc/shekel`'s
`.env` and `secrets`. A job that fails alerts, and its log is `journalctl -u <its name>.service`:
step 9's way back puts the scripts back, or step 8's the audit cleanup.

**11. The `sudo` rule, measured** (the developer's). The first line opens a shell that has step 7's
groups, and the rest are typed in it:

```bash
sudo -iu "$USER"
```

```bash
D=$(docker inspect shekel-prod-app --format '{{.Config.Image}}')
sudo -k; sudo -n shekel-deploy --dry-run "${D##*@}"; echo "deploy=$?"
sudo -k; sudo -n shekel-install --help > /dev/null; echo "install=$?"
sudo -k; sudo -n shekel-deploy-unchecked --help; echo "unchecked=$?"
sudo -k; sudo -n shekel-restore --help; echo "restore=$?"
sudo -k; sudo -n shekel-restore-unchecked --help; echo "restore-unchecked=$?"
exit
```

`-k` forgets a password typed before, and `-n` fails rather than ask for one. So it must print
`already at target; nothing to do.` and `deploy=0`, then `install=0`, then
`sudo: a password is required` three times, with `unchecked=1`, `restore=1` and
`restore-unchecked=1`. The way back is step 7's.

**12. The checkout** (the session's): `/release` step 8's fast-forward of `~/projects/Shekel` and
its `uv sync`, which waited for this. Then the shared nginx's file, in which this card changes one
comment, so nginx is not reloaded:

```bash
cp ~/projects/Shekel/deploy/nginx-shared/nginx.conf /opt/docker/nginx/nginx.conf \
    && docker exec nginx nginx -t; echo "exit=$?"
```

It prints `exit=0`. The way back writes the old text into the file nginx holds open, which a
`git checkout` would replace with another:
`git -C /opt/docker show HEAD:nginx/nginx.conf > /opt/docker/nginx/nginx.conf`.

**13. Today's folder goes** (the developer's), once every step above has held. What production reads
in it was copied at step 3. The rest is older copies of the compose files and `.env`, the audit
cleanup's reference copies, a note the homelab's history keeps, and two backups held nowhere else on
this machine, which go to `~/shekel-backups/`. He looks first:

```bash
ls -A /opt/docker/shekel /opt/docker/shekel/backups
```

```bash
B=/opt/docker/shekel/backups
mv $B/n368 $B/pg16-prod-pre-pg18-upgrade-2026-05-13.sql ~/shekel-backups/ \
    && sudo rm -r /opt/docker/shekel \
    && /opt/docker/scripts/git-snapshot.sh "Shekel's production moved to /etc/shekel"
echo "exit=$?"
```

`git-snapshot.sh` commits the six files the homelab repository held of that folder as deleted, and
pushes that with step 9's merge. It prints `exit=0`. There is no way back but the backups.

**This step also closes the easy way back past this release**, so a doubt about the release is
settled before it. Root's record holds no earlier version, so from here a rollback to one is
refused, and the emergency command, `sudo shekel-deploy-unchecked --rollback <its full reference>`,
is the way to it while that version resolves the database's stamp. Where it does not, because this
release added a migration, it is the unchecked restore (2.3) of the dump this release's deploy took,
copied first out of `~/shekel-backups/`, where today's command wrote it, since a restore takes only
a dump in root's folder:

```bash
sudo install -m 0644 ~/shekel-backups/<the release's pre-deploy dump> /var/lib/shekel/dumps/
sudo shekel-restore-unchecked <the previous version's full reference> \
    /var/lib/shekel/dumps/<that dump>; echo "exit=$?"
```

Last, the developer logs out of the desktop and in again, which gives every session step 7's groups.

**Measured** on 2026-12-22, none of it on production:

- **The whole of it**, steps 1 to 13 as written here, each block typed by an account like the
  developer's into a virtual machine laid out as production was that day: Arch with this host's
  releases of systemd, docker, compose, sudo and pacman, production's compose files, image and
  nightly dump, the homelab's folder, its nightly jobs with stand-ins for its other services, and
  ntfy behind the shared Nginx. The old command deployed the release first. Every step printed what
  it says here, no row of the database changed, and steps 2, 3, 4, 5, 7 and 8 were each undone by
  their way back and done again. The release was a throwaway image of this card's code, which a
  stand-in for `cosign` passed as signed; the real one checked production's image and refused a
  build CI had not signed. Three things here are later than it, and nobody has typed them there:
  step 11's `shekel-restore-unchecked` line, step 13's two commands, and the homelab's commit as it
  now is, whose first form also changed the backups' retention.
- **After it**, on the same machine: a deploy and its dry run refused while the installed files were
  another commit's, and accepted after the install; `--dump-only`; a rollback from the record, then
  2.3's install and start; a rollback refused for a version outside the record; a failed release
  rolled back by itself; one whose migration had committed refused, then undone by
  `sudo shekel-restore`, which also restored a nightly dump; the emergency command; and a deploy and
  an install each refused while the other's lock was held. Two things were written after it, so
  there only their tests have run them: `shekel-restore-unchecked`, and the lock as it now is, held
  by an install for its install alone and taken for a deploy by `homelab-apply-hold`, which
  throwaway units of a user's own systemd have run too.
- **The start** (step 4), on a throwaway project of the same shape on the rootless daemon: a
  database, a one-shot and an app reading a secret's file, and a cache mounting a folder. From a
  copy of its folder a plain `up -d app` made only the cache again, and once the first folder was
  gone Docker refused to start the database and the app, `no such file or directory`.
  `up -d --force-recreate` made all four again from the copy, kept the database's row, and started
  after the first folder was removed; the same command from the first folder went back. With
  `--wait` it exits 0 though the one-shot has exited.
- **The copy** (step 3), its three blocks run as root in a throwaway container laid out as
  production's folder is: every owner, group and mode came out as step 3 says, a second run gave the
  same, the dump kept its time, and the way back left only the package's file. It compares the files
  themselves because `docker compose config -q` exits 0 with a secret's file missing.
- **The `sudo` rule** (step 11), the package's own file on Arch's sudo 1.9.17p2 in a throwaway
  container, beside a rule asking the group `wheel` for a password: a member of `shekel-deployers`
  ran `shekel-deploy` and `shekel-install` with none, and `shekel-deploy-unchecked` and
  `shekel-restore`, links to the same file, were refused. A shell from before the account joined was
  refused all four, and one opened by `sudo -iu` after it had the groups. `install -g` took 65520
  and 70 as numbers, with no group of either number.
- **The token** (step 5) on a throwaway ntfy of production's version, 2.38.4: it posted to `alerts`
  (200), was refused another topic and reading `alerts` (403), and was refused everything once the
  account was deleted (401).
- **The audit cleanup's swap** (step 8), with units of another name on the user manager, systemd
  262: the hand copy hid the package's until it was deleted, and then the package's timer was active
  with its next run at 03:30.
- **The signature check** (step 6) of production's image, with an empty home folder and no registry
  login, as root's will be: it passed.
