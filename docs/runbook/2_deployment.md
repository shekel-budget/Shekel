# Shekel Operations Runbook: Deployment

Section 2 of the runbook, whose contents and quick reference are
[`docs/runbook.md`](../runbook.md).

## 2. Deployment

### 2.1 Deploying a New Version

Production deploys with `shekel-deploy`, which pins the image by its full reference,
`SHEKEL_IMAGE=<address>@sha256:<digest>` in `/opt/docker/shekel/.env`, cosign-verified, on the
hardened stack at `/opt/docker/shekel`. A self-hosted install runs the image CI builds and signs,
and updates by 2.2. Development is `docker-compose.dev.yml`.

```bash
shekel-deploy                  # pull :latest, deploy if the digest is new
shekel-deploy sha256:abc...    # deploy one specific digest
shekel-deploy --rollback <address>@sha256:abc...
                               # return to an image this machine holds (2.3)
shekel-deploy --dry-run        # resolve, verify, report the pre-flight, change nothing
shekel-deploy --dump-only      # step 4's dump alone, its path printed last; nothing else
```

`--rollback` takes the full reference of an image the machine's docker holds, and refuses one it
does not hold before anything is touched. It runs that copy: it pulls nothing and checks no
signature (step 2), as the automatic rollback (step 7) does: the image's address may serve it no
longer, and after a move its signature names the repository's earlier home, which step 2 refuses.
The rest is a deploy's: the pre-flight, the dump, the rewrite, the health wait and step 7. It takes
`--dry-run`, and no digest.

`--dump-only` takes no other argument (`-h` aside). Beyond the daemon check, the database's
running-check, the dump and its readback it makes no call: no pull, no pre-flight, no pin written,
and no container started, stopped or recreated. It names its dump
`shekel_prod_dump_<current pin>_<ts>.dump`, never `predeploy`, so a release rehearsal's same-day
dump is never mistaken for a deploy's restore point.

**What it does (in order):**

1. Resolves the target's full reference (pulls `:latest` from the repository's address, or an
   explicit `sha256:...` at that address; `--rollback`'s is its argument, held on the machine).
   No-ops if it already matches the current pin, address and digest.
2. `cosign verify` against the keyless OIDC identity of `.github/workflows/docker-publish.yml`.
   Aborts if `cosign` is missing; `--no-verify` is for emergencies only. Not for `--rollback`.
3. **Migration pre-flight.** Lists `migrations/versions` in *both* images, reads the database's
   Alembic stamp, and refuses up front a target that cannot resolve it (an image older than the
   database). It reports the revisions the target adds: a **migration-bearing** release. Then it
   asks the compose files in place for the migrate service, which runs the deploy, and refuses files
   that hold none: they are from before card step#2166, and the release's host steps (2.6) bring its
   own. It also asks both images for `scripts/owner_entrypoint.sh`, which that service runs: an
   image built before the card has none, so it cannot run under these compose files. A target
   without it is refused up front; where the previous image is the one without it, a failure is not
   rolled back by a re-pin (2.3). `--dry-run` reports all of this without deploying, and is refused
   where a deploy would be.
4. **`pg_dump -Fc` of the whole database** into `~/shekel-backups/` (override with
   `SHEKEL_BACKUP_DIR`), written to a `.part` file and renamed only after `pg_restore -f /dev/null`
   decodes every data block of it (a table-of-contents read passes a truncated archive).
   **No dump, no deploy** -- a dump failure aborts *before* the pin is touched.
5. Rewrites `SHEKEL_IMAGE` in `/opt/docker/shekel/.env` and `docker compose up -d app`, which pulls
   nothing it holds (`pull_policy: missing`, `deploy/README.md` "Image Digest Pinning"). Compose
   runs the one-shot migrate service first, from the same image, and starts the app only once it
   exits 0. The deploy runs there: its step 3 runs the migrations, the reference seed and the
   audit-trigger check in ONE transaction, committed together or not at all. A deploy that fails
   fails the `up`, with the app's new container created and not started.
6. Polls the app container's healthcheck for up to 4 minutes; ntfy ping either way.
7. **On failure**, stops the migrate container if it is still running the deploy, and the new app
   container, re-reads the stamp, and either re-pins the previous image, the copy the machine holds,
   or refuses (2.3).

After a deploy, `deploy/verify_prod_deploy.sh <the deploy's start time>`, run from this checkout,
checks production read-only: health, the login gate's redirects, that gunicorn holds no superuser or
owner password in its environment or its secret files (names only, no value printed), and the log
since the deploy. Its header names its checks, and the one false failure it knows (BAL-628, after an
in-place restart).

**The canonical copy is `deploy/shekel-deploy.sh` in this repo**, and
`/opt/docker/scripts/shekel-deploy.sh` is a symlink to it. That means
**the checked-out working tree is what rolls production** -- check out the revision you intend to
deploy from before running it. Install or repair the link with:

```bash
sudo ln -sfn /home/josh/projects/Shekel/deploy/shekel-deploy.sh \
             /opt/docker/scripts/shekel-deploy.sh
```

### 2.2 Updating a Self-Hosted Install

A self-hosted install is the README's Quick Start: the image CI builds and signs on `main`, and the
configuration files of the commit that image was built from. A release changes both, so an update
takes both, by the README's Updating section. Migrations run in the migrate service, which
`docker compose up` runs from the new image before it starts the app. The README's steps check no
signature; `deploy/README.md`'s `cosign verify` command does.

### 2.3 Rolling Back

**In production, `shekel-deploy`'s re-read stamp decides.**

When the new image fails (compose rejects it, as it does when the deploy fails in the migrate
service; its app container reports unhealthy; or it is not healthy within 4 minutes),
`shekel-deploy` first stops the migrate container if it is still running the deploy, so step 3 can
commit nothing more, and stops the new app container, so a failed release is not left serving. Then
it re-reads the database's Alembic stamp. That stamp, not the release, decides what happens:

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
     `cd /opt/docker/shekel && docker compose up -d app`, which runs the deploy again first and then
     starts the app. Nothing is restored and nothing is lost. The right first move when the log
     shows a transient failure, such as a release that was only slower than the health window.
  2. **Re-pin the previous image and restore the pre-deploy dump**, in that order (below). This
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
  would bring nothing up; the first release of that card is this case. The pre-flight asks, and
  `--dry-run` says so. On a failure the script refuses and leaves the pin at the new image, and the
  way back it names is the compose files that image ran under as well as its reference, with what
  the re-read stamp shows: whether that image resolves it or the dump must be restored first.

**A rollback by hand** is `shekel-deploy --rollback <previous full reference>`: the reference whole,
`<address>@sha256:<digest>`, as those refusals print it, or as the deploy printed its
`current pin:`. It does what the automatic rollback does: it runs the copy on this machine, pulls
nothing and checks no signature, so it works where the image's address serves it no longer, as the
old address after a move; a reference the daemon does not hold is refused before anything is
touched. It keeps the rest of a deploy: the pre-flight, which refuses up front if the previous image
cannot resolve the stamp (the restore below is then the way back) or cannot run under the compose
files in place (the compose files it ran under go back with it), the dump, the rewrite, the health
wait, and the automatic rollback of its own failure to the pin it found.

**Read the saved log first** (the path is in the output and the ntfy alert). The migrate container's
log comes first and names the deploy step that failed; the app's follows. Together they say whether
a restart can clear it.

**When the re-pinned previous image does not come up either.** After a health failure the script
then ends `rollback container also unhealthy; manual intervention required`. It prints the same line
when the re-pin's own `compose up` failed and usually nothing started (finding BAL-540); after a
compose failure it prints `WARN: revert compose up also failed; container state unknown.` instead.
The re-pin's `up` runs the previous image's deploy in the migrate service first, so a fault both
images meet in the deploy fails that `up` as well, with the app created and not started:
`docker compose ps -a` shows `shekel-prod-migrate` exited with a nonzero code, and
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
waits between passes, from a tenth of a second up to about a minute, so `docker compose ps` may show
it `Up` for seconds at a time with `(health: starting)` during a pass or `Restarting` during a wait.
The tell is `docker inspect shekel-prod-app --format '{{.State.Status}} {{.RestartCount}}'`: a state
of `restarting`, or a restart count that grows between two readings two minutes apart. Stop it
before repairing and start it after, with an `up` that runs the deploy again first:

```bash
cd /opt/docker/shekel
docker compose stop app      # a crash-looping app retries on its own under `restart: unless-stopped`
# ... repair what the saved log names ...
docker compose up -d app     # the deploy, in the migrate service, then the app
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
it, so that window stays recoverable. The restore is `scripts/restore.sh` of the checkout
`shekel-deploy` runs from, the command its refusal prints; with production's settings it is the
third below:

```bash
cd /opt/docker/shekel

# 1. STOP THE APP FIRST.  A live app writes during the restore, and under
#    `restart: unless-stopped` a crash-looping one comes back up until it
#    is stopped.  The restore stops it only after its safety dump.
docker compose stop app

# 2. Put the pin back BEFORE the restore: the previous image's full
#    reference, as the refusal printed it.  The restore ends by starting the
#    app with docker compose, which runs the image .env pins: the failed
#    release's image must never start on the restored database.  A sed, not
#    `shekel-deploy --rollback`, whose pre-flight refuses a stamp the previous
#    image cannot resolve, as this one is until the restore.
sed -i 's|^SHEKEL_IMAGE=.*|SHEKEL_IMAGE=<previous full reference>|' /opt/docker/shekel/.env

# 3. Restore the dump shekel-deploy named in its output.  It asks before it
#    changes anything; answer y.
BACKUP_LOCAL_DIR=/home/josh/shekel-backups ~/projects/Shekel/scripts/restore.sh \
    '/home/josh/shekel-backups/shekel_prod_predeploy_<digest>_<ts>.dump'; echo "exit=$?"
```

The script checks that the dump decodes end to end before it changes anything, then takes the safety
dump and stops the app. It restores the dump in ONE transaction that first drops the app's schemas,
so a table the failed release's migration added goes with them (`pg_restore --clean` alone drops
only what the dump holds, and refused on such a table: finding#3674), and a restore that fails part
way changes nothing. It then hands every object to the owner login, `shekel_owner`, with the
database container's provisioning script, as a dump from before the cutover names the superuser as
each one's owner; and starts the app the way docker compose made it, read from the app container's
own labels, so the previous image's deploy runs in the migrate service before its app serves. Exit 0
with `Application container is healthy` ends the rollback; exit 0 with
`did not become ready within 60s` means the app is still starting or failing, and
`docker logs shekel-prod-app` says which. Any other exit prints the state it left and what to run
next: after a transaction that rolled back, the same command again once its error is put right.
`BACKUP_LOCAL_DIR` names where the safety dump goes; the script's own default,
`/var/backups/shekel`, is root's, and a directory it cannot write is refused by name before it asks
(finding#4251).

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

### 2.5 Shared-mode Deployment and Config Sync

The maintainer's homelab runs Shekel in **shared mode**: the bundled `shekel-prod-nginx` service is
parked in the `disabled` profile and a separately-managed Nginx at `/opt/docker/nginx/` proxies
traffic from the dedicated `shekel-frontend` Docker bridge to `shekel-prod-app:8000`. The Shekel app
is NOT on the wider `homelab` network: that network hosts unrelated co-tenants (Jellyfin, Immich,
UniFi) and would expose Gunicorn directly to any of their compromise paths (audit findings
F-020/F-129 closed in Commit C-33). The version-controlled copies of the runtime configs live under
`deploy/`:

| Repo path | Runtime path on the host |
|-----------|--------------------------|
| `docker-compose.yml` | `/opt/docker/shekel/docker-compose.yml` |
| `deploy/docker-compose.prod.yml` | `/opt/docker/shekel/docker-compose.override.yml` |
| `deploy/valkey/` (`users.acl`, `start.sh`) | `/opt/docker/shekel/deploy/valkey/` |
| `deploy/postgres/provision_roles.sh` (0755) | `/opt/docker/shekel/deploy/postgres/provision_roles.sh` |
| `deploy/nginx-shared/nginx.conf` | `/opt/docker/nginx/nginx.conf` |
| `deploy/nginx-shared/conf.d/shekel.conf` | `/opt/docker/nginx/conf.d/shekel.conf` |

The repo is the source of truth. The on-host copies must match byte-for-byte; drift between them is
a deployment-integrity bug (security-2026-04-15 finding F-021). `shekel-deploy` copies none of them:
a release that changes one runs its host steps (2.6).

#### Bringing up shared mode (first-time)

```bash
# On the host:
cd /opt/shekel
git checkout dev && git pull --ff-only

# Ensure the dedicated shekel-frontend network exists.  The subnet
# is pinned so Gunicorn's FORWARDED_ALLOW_IPS literal matches it.
# Audit finding F-015 + F-020 (Commit C-33).
docker network ls --filter name=shekel-frontend
# If missing:
docker network create shekel-frontend \
    --driver bridge \
    --subnet 172.32.0.0/24

# Edit /opt/docker/docker-compose.yml so the shared nginx service
# attaches to shekel-frontend in addition to the networks it already
# joins.  cloudflared does not: it reaches nginx over its own
# edge-tunnel bridge (ruling#3942).  Apply with:
#   cd /opt/docker && docker compose up -d nginx

# Edit /opt/docker/cloudflared/config.yml so the shekel ingress rule
# points to ``http://nginx:80`` instead of straight at
# ``http://shekel-prod-app:8000``.  Restart cloudflared after the
# edit:
#   cd /opt/docker && docker compose up -d cloudflared

# The runtime override location is /opt/docker/shekel/.  Either:
#  (a) keep that directory as a thin wrapper that copies the files
#      from the repo on each pull, or
#  (b) invoke compose against the repo files directly.
docker compose \
  -f /opt/shekel/docker-compose.yml \
  -f /opt/shekel/deploy/docker-compose.prod.yml \
  up -d
```

#### Editing the shared-Nginx configuration

```bash
# 1. Edit and commit on the dev branch.
#    (work happens in the repo, NOT on the runtime files)
$EDITOR deploy/nginx-shared/nginx.conf
$EDITOR deploy/nginx-shared/conf.d/shekel.conf
git add deploy/nginx-shared/
git commit -m "deploy(nginx): <what changed>"
git push

# 2. On the host, pull and copy into place.
cd /opt/shekel
git pull --ff-only
sudo cp deploy/nginx-shared/nginx.conf            /opt/docker/nginx/nginx.conf
sudo cp deploy/nginx-shared/conf.d/shekel.conf    /opt/docker/nginx/conf.d/shekel.conf

# 3. Validate before reload.
sudo docker exec nginx nginx -t

# 4. Reload without dropping connections.
sudo docker exec nginx nginx -s reload

# 5. Confirm the change is live.
curl -sSI https://shekel.saltyreformed.com | head
```

If `nginx -t` reports an error in step 3, do not reload. Restore the previous file with
`git restore` on the host or `git checkout HEAD~1 -- deploy/nginx-shared/...`, copy it back into
place, and rerun `nginx -t`.

#### Editing the shared-mode compose override

```bash
# 1. Edit and commit on the dev branch.
$EDITOR deploy/docker-compose.prod.yml
git add deploy/docker-compose.prod.yml
git commit -m "deploy(compose): <what changed>"
git push

# 2. On the host, pull and copy into place.
cd /opt/shekel
git pull --ff-only
sudo cp deploy/docker-compose.prod.yml /opt/docker/shekel/docker-compose.override.yml

# 3. Validate the merged compose.
cd /opt/docker/shekel
docker compose config >/dev/null

# 4. Recreate affected services.
docker compose up -d
```

#### Verifying the host matches the repo

A drift-check helper is reserved at `scripts/config_audit.py` (implemented in remediation commit
C-49). Until that lands, verify manually:

```bash
diff -u /opt/shekel/deploy/nginx-shared/nginx.conf            /opt/docker/nginx/nginx.conf
diff -u /opt/shekel/deploy/nginx-shared/conf.d/shekel.conf    /opt/docker/nginx/conf.d/shekel.conf
diff -u /opt/shekel/docker-compose.yml                        /opt/docker/shekel/docker-compose.yml
diff -u /opt/shekel/deploy/docker-compose.prod.yml            /opt/docker/shekel/docker-compose.override.yml
diff -ru /opt/shekel/deploy/valkey                            /opt/docker/shekel/deploy/valkey
diff -u /opt/shekel/deploy/postgres/provision_roles.sh        /opt/docker/shekel/deploy/postgres/provision_roles.sh
```

Any non-empty diff is an incident: investigate before re-syncing, because the host change may carry
an undocumented production fix that must be brought into the repo first.

#### One-shot reconciliation script

`scripts/reconcile_prod_to_canonical.sh` bundles the seven host-side steps that bring a drifted
`/opt/docker/shekel/` runtime back to the repo's canonical state. Use this when the host has
diverged substantially (multiple files, secrets directory missing, network attachment wrong) or to
bootstrap a fresh shared-mode deployment from a host that previously ran bundled-mode. It reads
`SHEKEL_VALKEY_PASSWORD` from `.env` and stops at step 3 without it, so on a host from before the
Valkey switch, whose `.env` names `SHEKEL_REDIS_PASSWORD`, rename that variable first.

```bash
# On the host, from the repo root:
cd /opt/shekel
git pull --ff-only
bash scripts/reconcile_prod_to_canonical.sh
# sudo may prompt -- the script needs root only for the cert chown to
# uid 70 (postgres) on deploy/postgres/server.key, and to give the two
# secret files the app alone reads the app's group (step 3), which a
# file already in that group does not need.
```

The script:

1. Generates the Postgres TLS cert if not present (`deploy/postgres/server.{crt,key}`)
2. Creates `/opt/docker/shekel/{secrets,deploy/postgres}` directories
3. Writes each secret from the current `.env` to its file under `secrets/` when the file is missing
   or empty: `secret_key`, `totp_encryption_key`, `postgres_password`, `app_role_password` and
   `valkey_password` (from `SHEKEL_VALKEY_PASSWORD`). It refuses one whose `.env` value is absent,
   empty or the placeholder a previous run left, since it must be the value in use. It also makes
   `owner_role_password`, the database owner's: `.env`'s `OWNER_ROLE_PASSWORD` when that holds a
   real value, else a new URL-safe password, never printed. On every run, a file already there
   included, it sets each file's group and mode for the container users that read it (the gotcha
   below), the group of the app's two by `sudo`. It reads that group from the repository's two
   compose files, before it writes any file: the one the base file gives the app (its `group_add`)
4. Rewrites `/opt/docker/shekel/.env` with `replaced_by_docker_secret` placeholders for the five
   secrets, `OWNER_ROLE_PASSWORD` among them, and `SHEKEL_VALKEY_PASSWORD`, plus `SHEKEL_IMAGE`
   carried forward and `REGISTRATION_ENABLED=false`. It refuses a `.env` without `SHEKEL_IMAGE`,
   before the rewrite. Backs up the old `.env` to `.env.bak.<timestamp>`.
5. Creates the `shekel-frontend` bridge with the pinned subnet (172.32.0.0/24) if missing
6. Snapshots `/opt/docker/nginx/nginx.conf` and prints critical- directive presence (limit_req_zone,
   set_real_ip_from, timeouts) before overwriting from `deploy/nginx-shared/`. The pre-overwrite
   diff is saved to `/opt/docker/nginx/.reconcile-snapshot-<ts>/`.
7. Copies the repo's `docker-compose.yml` and `deploy/docker-compose.prod.yml` to
   `/opt/docker/shekel/`, `deploy/valkey/` to `/opt/docker/shekel/deploy/valkey/`, and the database
   container's provisioning script `deploy/postgres/provision_roles.sh` to
   `/opt/docker/shekel/deploy/postgres/` at 0755 (the postgres image sources a non-executable hook
   instead of running it). Snapshots the old files for rollback, of `deploy/postgres/` the script
   alone: the TLS key beside it is uid 70's and unreadable to the operating user.

The script STOPS short of recreating the stack so you can review the merged config before pulling
the trigger. What it prints last is what to run next, and it asks the pinned image which that is:

- **The image holds the migrate service's entrypoint:** the exact post-script commands. The database
  comes up first and runs its provisioning script, which makes the owner's login on a database made
  before the script existed and changes nothing on one it already ran on, and only then the rest of
  the stack, whose migrate service logs in as the owner.
- **It does not**, as an image built before card step#2166 does not: `DO NOT RECREATE THE STACK`,
  since under the new files that image's app would not start, with `shekel-deploy` (2.1) to pin an
  image that holds it, and the two paths that hold what the run replaced. The block under
  "Post-script verification" is not for that run.
- **Docker gives no answer:** neither text, and exit 1. The files are in place and no container has
  changed: put docker right and run it again.

##### Gotchas that triggered hotfixes in this session

- **Docker secrets `uid`/`gid`/`mode` are ignored in non-Swarm Compose v2.** The default secret
  mount inherits the host file's ownership and mode. The db container reads three files as uid 70
  (postgres): `postgres_password`, and the two logins' passwords its provisioning script sets,
  `app_role_password` and `owner_role_password`. Since the host files are josh:josh, the script
  makes those three 0644, so the postgres user reads them through the "other" bits. Directory
  containment (`/opt/docker/shekel/secrets/` is mode 0700 josh-only) keeps the values protected from
  host-side enumeration. `secret_key` and `totp_encryption_key` are read by the app container alone,
  whose user is 65520 and which the base file gives group 65520, so the script gives them that group
  and makes them 0640; an image from before ruling#5382 runs as uid 1000, the host files' owner, and
  reads them as such (ruling#5384). `valkey_password` is 0644: the valkey container (uid 999 gid
  1000) and the app both read it, and no one group holds both. The script sets each group and mode
  on every run, so a file left at another is put right: an `app_role_password` an earlier run wrote
  0600, when the app alone read it, becomes 0644.

- **Repo `deploy/nginx-shared/nginx.conf` drift.** The audit B7 hardening (`limit_req_zone`,
  `client_*_timeout`, `client_max_body_size`, narrowed `set_real_ip_from`) was applied to the
  on-host file but never back-ported. A blind repo->host sync clobbers them and crashes nginx with
  `zero size shared memory zone "public"`. The script's Step 6 snapshots the host file first and
  prints critical- directive presence before overwriting. After running the script the operator
  should diff the snapshot against the new file and confirm no audit-fix directive was lost.

- **Backend network subnet pin.** The repo file pins `backend` to 172.31.0.0/24. The on-host file
  under prior versions used the auto-assigned 172.25.0.0/16. `docker compose up -d` after the
  override copy tries to recreate the backend network and fails with `Resource still in use` because
  `shekel-postgres-exporter` in the monitoring stack is attached. Stop the exporter first:
  `cd /opt/docker/monitoring && docker compose stop shekel-postgres-exporter`, let the Shekel stack
  come up under the new subnet, then
  `docker compose up -d --force-recreate shekel-postgres-exporter` to rejoin.

- **Image entrypoint must support `_load_secret`.** The C-38 docker secrets pre-date the entrypoint
  code that reads them. Before flipping `.env` to placeholders, confirm the deployed image's two
  entrypoints load every secret the script turns into a placeholder that they read:

  ```bash
  docker run --rm --entrypoint sh <the SHEKEL_IMAGE pin> -c "
      grep -cE '^_load_secret (SECRET_KEY|APP_ROLE_PASSWORD|TOTP_ENCRYPTION_KEY|VALKEY_PASSWORD) ' /home/shekel/app/entrypoint.sh
      grep -cE '^_load_secret OWNER_ROLE_PASSWORD ' /home/shekel/app/scripts/owner_entrypoint.sh"
  # Output must be 4, the web server's, then 1, the deploy's.
  ```

  The other two placeholders are read by other containers: `POSTGRES_PASSWORD` by the database image
  itself, from `POSTGRES_PASSWORD_FILE`, and `SHEKEL_VALKEY_PASSWORD` by Valkey's `start.sh` as well
  as by the app. An image without `_load_secret` reads the placeholders as the literal SECRET_KEY
  value and fails the 32-char minimum check at every boot; one built before card step#2166 has no
  `owner_entrypoint.sh`, and the second grep says so by name. Rebuild via CI (push to `main`) and
  deploy it with `shekel-deploy` (2.1) before the flip. (Measured 2026-11-13 on an image built from
  card step#2166's branch: 4, then 1.)

##### Post-script verification

```bash
# Re-read the merged config (the script also writes it to
# /opt/docker/shekel/.reconcile-snapshot-<ts>/merged-config.yml).
cd /opt/docker/shekel
docker compose config | less

# When ready to recreate:
cd /opt/docker && docker compose up -d nginx  # attach to shekel-frontend
docker exec nginx nginx -t && docker exec nginx nginx -s reload
cd /opt/docker/shekel && docker compose down && docker compose up -d --wait db
docker exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh
docker compose up -d

# Health checks:
docker compose ps                                            # db, valkey and app healthy
docker compose ps -a migrate                                 # → Exited (0): the deploy passed
docker inspect shekel-prod-app --format '{{.HostConfig.ReadonlyRootfs}}'    # → true
docker logs shekel-prod-app 2>&1 | grep '^Loaded '            # → 4 lines, one per secret the app reads
docker logs shekel-prod-migrate 2>&1 | grep '^Loaded '        # → 1 line, the owner's password
curl -sI https://shekel.saltyreformed.com/login | head -5     # → 200 + sec headers
docker exec jellyfin bash -c 'getent hosts shekel-prod-app'   # → fails (isolation confirmed)
```

### 2.6 Host Steps a Release Carries

`shekel-deploy` changes one thing in production, the image pin, and its automatic rollback re-pins
the previous image onto whatever host files are in place, or refuses when that image cannot run
under them (2.3). It copies none of 2.5's host copies and writes nothing under
`/opt/docker/shekel/secrets/`. A card whose change needs the host changed too writes the steps here,
one subsection naming the card, each with its rollback and what was measured; `/release` runs them
at its step 11 for each card the release carries, after the developer's "Logged out, deploy now",
from `~/projects/Shekel` at `main`. A step marked as coming before the merge into `main` runs at
`/release` step 5 instead, and one marked as coming before the dry run at step 9. Once production
runs a card, its subsection is history, and the next change to this section deletes it.

#### The app runs as 65520, set in the image (step#5296)

The release carrying step#5296 moves the app's user from uid and gid 1000, the operating user's
number on this host, to 65520, set in the image (ruling#5382), and makes the app's code root's
(ruling#5386). The three volumes the app shares take names ending `-65520`, as a volume holding a
file keeps its owner and every volume keeps the options it was made with (ruling#5383); the socket's
folder is group 65520, which the base file gives the app's container whatever image it runs
(ruling#5385); and production's app mounts no static-files volume. Nothing in the database changes.
The host and the image move in this order:

- **The host before the image.** The new image's app reads `secret_key` and `totp_encryption_key`
  only through group 65520, and Valkey's socket only through the group the new compose files give
  it. Its entrypoint refuses a secret file it cannot read (`exists but is not readable`,
  finding#4709), so under today's host it would not start, and the deploy that runs before it may
  already have moved the stamp past what a re-pin can serve.
- **Today's image runs under the new host**, so `shekel-deploy`'s automatic rollback re-pins it as
  for any release. It reads every secret file as its owner, the operating user; it reaches the
  socket through the group the base file gives the app; and with no static-files volume mounted its
  entrypoint copies nothing, as `/proc/mounts` names none.

Step 1 comes before the dry run (`/release` step 9) and is the developer's, as its `sudo` is
(ruling#5384). The dry run then meets step 1's secret files and today's compose files. Its
pre-flight reads no secret file and asks nothing this card changes (the stamp, the migrate service
and its program), so it adds no refusal there.

**1. The secret files**, before the dry run (`/release` step 9), the developer's (ruling#5384). The
developer runs, in a terminal of his own:

```bash
S=/opt/docker/shekel/secrets
sudo chgrp 65520 "$S/secret_key" "$S/totp_encryption_key" \
    && chmod 0640 "$S/secret_key" "$S/totp_encryption_key" \
    && chmod 0644 "$S/valkey_password"; echo "exit=$?"
```

It prints `exit=0`. Then the read-back:

```bash
stat -c '%a %u:%g %n' /opt/docker/shekel/secrets/*; echo "exit=$?"
```

It must print six lines and `exit=0`: `640 1000:65520` for `secret_key` and `totp_encryption_key`,
and `644 1000:1000` for the other four. Anything else is a STOP, and nothing deploys. Nothing
running changes, as each container read its files when it started, and a release that stops after
this step leaves today's image reading each file as before. This is the state
`scripts/reconcile_prod_to_canonical.sh` step 3 keeps from this release on. The way back needs
nothing: today's image reads each file as its owner, and Valkey reads `valkey_password` through its
group, 1000, the operating user's.

**2. The compose files**, from `~/projects/Shekel` at `main`, today's two kept for the way back:

```bash
P=/opt/docker/shekel; K=/opt/docker/shekel/.pre-step-5296
if [ ! -e "$K" ]; then install -d -m 0700 "$K" \
    && cp -p "$P/docker-compose.yml" "$P/docker-compose.override.yml" "$K/"; fi \
    && [ -s "$K/docker-compose.yml" ] && [ -s "$K/docker-compose.override.yml" ] \
    && cp ~/projects/Shekel/docker-compose.yml "$P/docker-compose.yml" \
    && cp ~/projects/Shekel/deploy/docker-compose.prod.yml "$P/docker-compose.override.yml" \
    && (cd "$P" && docker compose config -q); echo "exit=$?"
```

Nothing running changes: compose reads the files at the next `up`, step 3's. The two files carry
every other change `main` made to them since production's copies were made, which step 3 applies
too. The copies are made once, before either file is replaced, so a second run keeps the first
run's, today's. `exit=1` with no other message is `$K` there without both: a first run that stopped
between its two lines, which a look at `$K` shows. The way back, before step 3, or after step 4's
re-pin when today's image does not come up under the new files:

```bash
P=/opt/docker/shekel; K=/opt/docker/shekel/.pre-step-5296
[ -s "$K/docker-compose.yml" ] && [ -s "$K/docker-compose.override.yml" ] \
    && cp "$K/docker-compose.yml" "$P/docker-compose.yml" \
    && cp "$K/docker-compose.override.yml" "$P/docker-compose.override.yml" \
    && (cd "$P" && docker compose config -q && docker compose up -d --wait); echo "exit=$?"
```

Its `up` makes Valkey and the app again on the old volumes, which step 5 has not removed yet.

**3. Deploy and verify**, as every release does (`/release` step 11). `shekel-deploy` pins the new
image and runs `docker compose up -d app`: compose makes Valkey again on the new socket volume,
`shekel-prod_valkey-socket-65520`; runs the deploy in the migrate service, with a new, empty
`shekel-prod_app-state-65520`, which production's deploy neither reads nor writes, as its `.env`
seeds no user; and starts the app. Valkey keeps the rate limiter's counts in memory alone, so they
start from zero. Exit 0 and `VERIFY OK` go on to these checks, each of which only reads:

```bash
cd /opt/docker/shekel
docker top shekel-prod-app -o pid,uid,gid,args
docker inspect shekel-prod-migrate --format '{{.Config.User}}'
docker compose exec valkey stat -c '%a %u:%g %n' /run/valkey /run/valkey/valkey.sock
```

Each line of the first after its header must show `65520 65520` for the user and the group: no
process of the app's is the operating user's. The second must print `65520:65520`, and the third
`2710 999:65520` and `660 999:65520`. Then sign in: the sign-in is rate-limited, so it reaches
Valkey over the socket, which `/health`, the check behind `VERIFY OK`, does not (step#5331), and a
`500` there is 7.1's row for it. Anything else is a STOP to report, and whether to go back (step 4)
is the developer's call. All of it passing goes on to step 5.

**4. Rollback**, when step 3 fails. `shekel-deploy` re-pins today's image under the new files, or
refuses where the re-read stamp needs the restore, as for any release (2.3): this card adds no
migration, so only another card's can move the stamp. Steps 1 and 2 stay, as today's image runs
under both. Where today's image does not come up under the new files either, step 2's way back puts
today's files back and starts it under them. Then 2.3's check of the image's own release grades it.
After a re-pin `shekel-prod_app-state-65520` reads `1000:1000`, which is no fault: it stays empty,
and Docker gives an empty volume the owner of the image's folder it is mounted over at each new
container, so it reads as the image that last ran the deploy.

**5. After step 3's checks**, the old volumes and today's kept files. No container mounts the old
volumes after step 3, and `docker volume rm` refuses one a container still holds:

```bash
docker volume rm shekel-prod_static_files shekel-prod_shekel-prod-app-state shekel-prod_valkey-socket \
    && rm -r /opt/docker/shekel/.pre-step-5296; echo "exit=$?"
```

It prints the three names and `exit=0`. From here a way back is 2.3's re-pin of today's image, which
runs under the new files. A refusal names a volume a container still holds, and
`docker ps -a --filter volume=<name>` names that container: remove it, then run the block again with
only the names `docker volume ls` still lists. On 2026-12-21 only the stack's own three containers
held the three volumes, and step 3 makes each again on the new ones.

**Measured** on 2026-12-21:

- **The whole sequence on production's layout** (task#5391), on the rootless daemon, from copies of
  production's two compose files, `.env` and Valkey files, its secret files' names and modes, and a
  same-day dump of its database. In one pass: steps 1 to 3 with `shekel-deploy`, step 3's checks and
  step 5, then 2.3's re-pin of today's image. In another, on a fresh copy, step 3 with a release
  image made to fail, `shekel-deploy`'s automatic rollback to today's image under the new files,
  then step 2's way back. Each side passed `VERIFY OK`, the process ids step 3 names and a
  rate-limited sign-in. The dry run ran before step 1 there; it reads no secret file.
- **Production, read-only:** the secret files as step 1 expects them before it, `secret_key` and
  `totp_encryption_key` 0600, `valkey_password` 0640 and the other three 0644, all `1000:1000` in
  the 0700 directory; the three volumes step 5 names; and the app run as `1000:1000`, mounting
  `shekel-prod_static_files` and `shekel-prod_valkey-socket`.
- **The dev compose file under this card's files,** brought up whole as a throwaway project on the
  rootless daemon: the app ran as 65520 and refused the sixth sign-in in a row with `429` after
  five, so the rate limiter reached Valkey over the new socket volume (task#5388).
- **The socket volume as the base file declares it,** in `tests/test_deploy/test_valkey_store.py`: a
  client run as `1000:1000` and given the app's group, as today's image runs under the new files,
  reached Valkey; one given no group was refused.
- **Why the volumes are renamed:** Docker Compose 5.8.1 keeps a volume whose options changed under
  the same name. It asks whether to make it again and, with no terminal, answers no and exits 0, so
  an `up` would leave the socket's folder in group 1000 (this card's root-cause check). And Docker
  29.10.2, both daemons' version, gives an empty volume the owner of the image's folder it is
  mounted over, again at each new container, and keeps the owner once a file is in it. On the
  rootless daemon a new volume read `65520:65520` mounted by a 65520 image, `1000:1000` by a 1000
  one, then `65520:65520` again; after the 65520 image wrote a file it stayed `65520:65520` under
  both (task#5391, again by task#5432). So the static volume and a seeded install's marker volume,
  which hold files, keep 1000's owner under the old names. In task#5391's rollback,
  `app-state-65520`, empty, read `1000:1000`.
- **The checks of step 3** on a throwaway container of this card's image: `docker top` needs the
  `pid` column (without it the daemon answers `Couldn't find PID field in ps output`), and printed
  `65520 65520`; `.Config.User` was `65520:65520`.
