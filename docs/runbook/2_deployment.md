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
   that hold none: they are from before card plan#2166, and the release's host steps (2.6) bring its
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
   exits 0. The deploy runs there: its step 3 runs the migrations, the reference seed, the three
   ledger hooks and the audit-trigger check in ONE transaction, committed together or not at all. A
   deploy that fails fails the `up`, with the app's new container created and not started.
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
  failed and rolled back: since plan step `X-cv` the migrations, the reference seed, the ledger
  hooks and the audit-trigger check are ONE transaction, so a failure there leaves the stamp unmoved
  even for a migration-bearing release. The script saves the failed containers' logs beside the
  dump, the migrate container's then the app's, in one file (the dump's name with
  `.failed-container.log` for `.dump`), and re-pins the previous image. After a health failure it
  then waits for that image to be healthy; after a compose failure it does not wait. Nothing is
  restored. When the previous image does not come up either, see below.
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
  by hand the refusal printed. An app container that will not stop is a warning only (ruling
  plan#3539): it runs no migration and cannot move the stamp, so the decision goes on, and the
  output says it may still be serving the new image.
- **The previous image cannot run under the compose files in place.** An image built before card
  plan#2166 has no `scripts/owner_entrypoint.sh`, which the migrate service runs, so re-pinning it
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
each pass restarting gunicorn alone: since card plan#2166 the app's start runs no deploy. Docker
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
at every deploy, since card plan#2166 in the migrate service, so the release's deploy refuses and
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
2026-11-13 on a throwaway stack from card plan#2166's branch: as the owner this form dropped and
re-created `audit_transactions`, and as the web login `CREATE TRIGGER` was refused,
`permission denied for table transactions`.)

If the refusal names a table newly added to `AUDITED_TABLES`, its migration did not attach the
trigger, and the migration is the fix. An image older than `R-BAL129` prints only a count, and its
`flask db upgrade` advice does not re-create a dropped trigger. (Measured 2026-09-23 in the X-cv
rehearsal's second pass, before card plan#2166, when the app's own start ran the deploy, on a copy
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
only what the dump holds, and refused on such a table: finding plan#3674), and a restore that fails
part way changes nothing. It then hands every object to the owner login, `shekel_owner`, with the
database container's provisioning script, as a dump from before the cutover names the superuser as
each one's owner; and starts the app the way docker compose made it, read from the app container's
own labels, so the previous image's deploy runs in the migrate service before its app serves. Exit 0
with `Application container is healthy` ends the rollback; exit 0 with
`did not become ready within 60s` means the app is still starting or failing, and
`docker logs shekel-prod-app` says which. Any other exit prints the state it left and what to run
next: after a transaction that rolled back, the same command again once its error is put right.
`BACKUP_LOCAL_DIR` names where the safety dump goes; the script's own default,
`/var/backups/shekel`, is root's, and a directory it cannot write is refused by name before it asks
(finding plan#4251).

### 2.4 First-Time Setup

A new install follows the README's Quick Start. The host-side jobs of 1's Cron Schedule
(`backup.sh`, `backup_retention.sh`, `verify_backup.sh`) are neither among the files it downloads
nor in the image, so they run from a checkout of this repository.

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
# edge-tunnel bridge (ruling plan#3942).  Apply with:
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
# sudo will prompt once -- the script needs root only for the cert
# chown to uid 70 (postgres) on deploy/postgres/server.key.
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
   included, it sets each file's mode for the container user that reads it (the gotcha below)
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
- **It does not**, as an image built before card plan#2166 does not: `DO NOT RECREATE THE STACK`,
  since under the new files that image's app would not start, with 2.6's section to go on in and the
  two paths its rollback needs. The block under "Post-script verification" is not for that run.
- **Docker gives no answer:** neither text, and exit 1. The files are in place and no container has
  changed: put docker right and run it again.

##### Gotchas that triggered hotfixes in this session

- **Docker secrets `uid`/`gid`/`mode` are ignored in non-Swarm Compose v2.** The default secret
  mount inherits the host file's ownership and mode. The db container reads three files as uid 70
  (postgres): `postgres_password`, and the two logins' passwords its provisioning script sets,
  `app_role_password` and `owner_role_password`. Since the host files are josh:josh, the script
  makes those three 0644, so the postgres user reads them through the "other" bits. Directory
  containment (`/opt/docker/shekel/secrets/` is mode 0700 josh-only) keeps the values protected from
  host-side enumeration. `secret_key` and `totp_encryption_key` are read by uid 1000 (shekel) inside
  the app container alone, which matches the host file owner, so they are 0600, and
  `valkey_password` is 0640 for the valkey container's gid 1000. The script sets each mode on every
  run, so a file left at another mode is put right: an `app_role_password` an earlier run wrote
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
  value and fails the 32-char minimum check at every boot; one built before card plan#2166 has no
  `owner_entrypoint.sh`, and the second grep says so by name. Rebuild via CI (push to `main`) and
  deploy it with `shekel-deploy` (2.1) before the flip. (Measured 2026-11-13 on an image built from
  card plan#2166's branch: 4, then 1.)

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

#### The deploy moves out of the web container (plan#2166)

The release carrying plan#2166 moves the deploy (the migrations, the seeds, the web login's grants)
out of the web container into the one-shot migrate service, run as a new login that is not a
superuser, the database owner `shekel_owner`; the web server is left the web login's password and no
other database credential. The host files and the image move together, in this order:

- **The files before the image.** The new image's web entrypoint runs no deploy, and only the new
  compose files have the migrate service that runs one. Under today's files `shekel-deploy` refuses
  the new image with nothing changed, and that image, started by hand, refuses the superuser's
  password they hand its web server.
- **Today's image cannot run under the new files.** Their migrate service runs
  `scripts/owner_entrypoint.sh`, which today's image does not hold. `shekel-deploy`'s pre-flight
  asks, and step 3 prints `CANNOT run under the compose files in place`: expected there, and the
  reason a failed deploy is not re-pinned. The script refuses instead, leaves the pin at the new
  image and names the way back, step 4.
- **The database moves once, and needs nothing to go back.** The provisioning script makes
  `shekel_owner` and hands it every object outside the system catalogs. It changes no row and keeps
  each grant, re-made in the owner's name, so today's app goes on serving through it; and today's
  image, which deploys as the superuser, still reaches every table, whoever owns it.

**The dry run** (`/release` step 9) comes before step 1, so it meets today's files and ends in a
refusal, exit 1: `the compose files in /opt/docker/shekel hold no migrate service`. That refusal is
this release's expected one, not a STOP, and it comes last: every line `/release` reads there, the
two pins, the stamp and the migrations, is above it. Any other refusal is a STOP. Step 3 asks again,
of the files step 1 brought.

**1. Host steps**, before `shekel-deploy`, from the main checkout at `main`:

```bash
cd ~/projects/Shekel && bash scripts/reconcile_prod_to_canonical.sh; echo "exit=$?"
```

This is 2.5's script, run unchanged. Against today's host it makes `secrets/owner_role_password` (a
new password, never printed), sets each secret file's mode for its readers (`app_role_password` from
0600 to 0644, as the database container now reads it too), rewrites `.env` with
`OWNER_ROLE_PASSWORD=replaced_by_docker_secret` added and the pin and the settings it carries
unchanged (it carries a fixed list, which held every variable production's `.env` held on
2026-12-16), and copies from `main` both compose files, `deploy/valkey/` and
`deploy/postgres/provision_roles.sh` (0755), and the shared Nginx files where they differ, which on
2026-12-16 none did. This card changes `users.acl` by one comment line, the runbook path it names,
so Valkey needs no reload for it. The base file also carries each image pin `main` moved since
production's copy was made, `main`'s at release 2026-12-15-3: steps 2 and 3 start each, and step 4
puts each back. On 2026-12-16 one service production runs had moved in `dev`, Valkey, from 9.1.3 to
9.2.1: step 3 makes its container again, and the rate limiter's counts, which it keeps in memory
alone, start from zero. The script prints its snapshot directory
(`snapshot saved to /opt/docker/shekel/.reconcile-snapshot-<ts>/`) and the old `.env`'s copy
(`backed up to /opt/docker/shekel/.env.bak.<ts>`): keep both paths for step 4.

Exit 0 goes on to step 2. Any other exit is a STOP: the script stops at the step that failed and
prints what it changed before it, and no container has changed.

A run that exits 0 here ends `RECONCILIATION COMPLETE -- DO NOT RECREATE THE STACK`, naming this
section and the two paths: it asks the pinned image, today's, which cannot run the new files'
migrate service, so an `up -d` now would leave nothing serving. An ending that prints a recreate
instead is a STOP: the pin is not today's image.

**2. The database**, in one call:

```bash
cd /opt/docker/shekel && docker compose up -d --wait db \
    && docker exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh; echo "exit=$?"
```

Compose makes the database container again with its new mounts (the provisioning script, the two
logins' password files) and no other: the running app, today's image, reconnects once the database
is back. The script then makes `shekel_owner` and hands it every object in one transaction, ending
`NOTICE: shekel_owner and shekel_app provisioned; <n> object(s) handed to shekel_owner.` On
2026-12-16 production held no kind of object the script refuses (a view, a free-standing sequence, a
type of its own): a read-only census, and the script run on that day's nightly dump. Exit 0 goes on
to step 3. Any other exit is a STOP: a refusal names the object and changes nothing, and production
is still today's image on a database it reaches.

**3. Deploy and verify**, as every release does (`/release` step 11). `shekel-deploy` pins the new
image and runs `docker compose up -d app`: the migrate service runs the deploy as the owner and
exits 0, and only then does the app start, holding the web login's password alone. Exit 0 and
`VERIFY OK` go on to the two ways in, below. A failure goes to step 4.

`VERIFY OK` asks the app from inside its own container. Then ask it as its users do, by each way in:
the shared Nginx, which is where this machine's DNS sends the name, and the Cloudflare tunnel, whose
address public DNS gives. Only production has the tunnel, so this is where that hop is measured:

```bash
H=shekel.saltyreformed.com; A=$(dig +short @1.1.1.1 "$H" A | sed -n 1p)
curl -sS -o /dev/null -D - "https://$H/login" | grep -iE '^(HTTP|server)'
curl -sS -o /dev/null -D - --resolve "$H:443:$A" "https://$H/login" | grep -iE '^(HTTP|server)'
```

It must print `HTTP/2 200` and `server: nginx`, then `HTTP/2 200` and `server: cloudflare`, as it
did on 2026-12-16 before the cutover. Nginx looks the app's address up again by itself, at most 30
seconds after it moves, so it needs no reload: run the block again after that long before reading a
`502` as a failure. Anything else is a STOP to report: the app answers inside its own container, so
what fails is the hop, and whether to go back (step 4) is the developer's call. Both ways in go on
to step 5.

**4. Rollback**, when step 3 fails. `shekel-deploy` refuses to re-pin, leaves the pin at the new
image, and says what the re-read stamp needs: `it needs no restore`, or
`the dump must be restored before it starts` when the new image's deploy committed its migrations
and something after them failed.

Going back takes two blocks, with step 1's two paths. The first puts back today's pin, both compose
files and the Valkey copy, and starts nothing:

```bash
P=/opt/docker/shekel; S=<step 1's snapshot directory>; B=<step 1's .env copy>
[ -s "$B" ] && [ -s "$S/docker-compose.yml.pre-reconcile" ] && [ -s "$S/docker-compose.override.yml.pre-reconcile" ] \
    && cp -p "$B" "$P/.env" \
    && cp -p "$S/docker-compose.yml.pre-reconcile" "$P/docker-compose.yml" \
    && cp -p "$S/docker-compose.override.yml.pre-reconcile" "$P/docker-compose.override.yml" \
    && cp -p "$S/valkey.pre-reconcile/"* "$P/deploy/valkey/" \
    && (cd "$P" && docker compose config -q); echo "exit=$?"
```

The second makes the database container again without the new mounts and the app on today's image,
whose own start deploys as the superuser, and removes the migrate container, an orphan to today's
files:

```bash
cd /opt/docker/shekel && docker compose up -d --wait --remove-orphans; echo "exit=$?"
```

When no restore is needed, run the two blocks in turn. When the dump must be restored, the restore
runs between them, as 2.3's does but for the pin, which the first block puts back:

1. `cd /opt/docker/shekel && docker compose stop app`, as 2.3 opens.
2. The first block.
3. 2.3's third command, `scripts/restore.sh` on the dump `shekel-deploy` named, from
   `~/projects/Shekel` at `main`. The database container is still the new files', so the
   provisioning script the restore hands the objects over with is still in it; the second block
   would make it again without that script, and the restore would then refuse before changing
   anything. The restore reads the app container's labels, which name the paths that now hold
   today's files, so its start runs today's image under them. That start makes the database
   container again from today's files too, once the hand-over is done.
4. The second block, which then removes the migrate container and finds the rest as today's files
   make it.

Before step 2 the restore cannot run: its start would bring up the failed release's image under the
new files, or, with only the pin put back, today's image, which cannot run the new files' migrate
service.

Without a restore the database needs no change: `shekel_owner` keeps every object, and the superuser
reaches them all; the restore's hand-over leaves them the owner's too. What else step 1 changed
stays, and today's image runs alike with it: the owner's password file, which the database's
`shekel_owner` holds and a later run of step 1 keeps; the provisioning script's copy; and
`app_role_password` at 0644, which today's app reads as the file's owner. A later deploy of today's
image makes any new table the superuser's, which a retry's step 2 hands to the owner. Production is
then behind `main`, as after any rolled-back release.

Then the check today's image passed at its own release grades it: the copy at the commit the image
was built from, which its label names (ruling plan#3701). It must print `VERIFY OK`:

```bash
rev=$(docker inspect shekel-prod-app --format '{{index .Config.Labels "org.opencontainers.image.revision"}}') \
    && [ -n "$rev" ] && f=$(mktemp) \
    && git -C ~/projects/Shekel show "$rev:deploy/verify_prod_deploy.sh" > "$f" \
    && bash "$f" "<the time step 3 started>"; echo "exit=$?"
```

This checkout's copy fails there by design: it also checks that gunicorn holds no superuser or owner
password, and today's image holds the superuser's.

**5. After `VERIFY OK`, the nightly audit cleanup.** Its unit,
`/etc/systemd/system/shekel-audit-cleanup.service` (its reference copy beside the compose files),
runs the cleanup in the app service, where today's image ran it as the superuser. Under the new
files the app holds no owner login, and the cleanup exits 1 there, naming `DATABASE_URL`: move it to
the migrate service, then preview a run:

```bash
U=/etc/systemd/system/shekel-audit-cleanup.service; R=/opt/docker/shekel/shekel-audit-cleanup.service
OLD='--pull never app python scripts/audit_cleanup.py'; NEW='--pull never migrate python scripts/audit_cleanup.py'
sudo sed -i "s|$OLD|$NEW|" "$U" && sed -i "s|$OLD|$NEW|" "$R" \
    && [ "$(grep -c -- "$NEW" "$U")" = 1 ] && [ "$(grep -c -- "$NEW" "$R")" = 1 ] \
    && sudo systemctl daemon-reload \
    && systemctl show -p NeedDaemonReload -p ExecStart shekel-audit-cleanup.service \
    && (cd /opt/docker/shekel && docker compose run --rm --no-deps --pull never migrate python scripts/audit_cleanup.py --dry-run); echo "exit=$?"
```

Only production has the unit and the timer that keeps it loaded, so `systemctl show` is where the
reload is measured: it must print `NeedDaemonReload=no` and an `ExecStart` naming
`--pull never migrate python scripts/audit_cleanup.py`. `NeedDaemonReload=yes` with `app` still
named is a reload that did not happen, and the timer would run the old line.

The reference copy is the operating user's, so it is edited without `sudo`, which would leave it
root's. The preview prints the count of rows the next run deletes and deletes none. Exit 0 ends the
cutover. The unit's comment still says the app's image loads the owner's URL; the line it runs is
what changed. Should production later go back to today's image, step 4 is joined by the same `sed`
the other way, `migrate` to `app`.

**The dev stack** needs the provisioning script once too, as the shared dev database has no owner
login: the session that lands this card in `dev` runs it right after the merge, on the developer's
go (ruling plan#3513).

**Measured**, of the pieces, on throwaway stacks from this card's branch on the rootless daemon: the
provisioning script on a database the superuser owned (2026-11-12), a grant to the web login kept
through the hand-over (2026-11-13: the web login wrote a table the script had just handed to the
owner), the owner's audit cleanup and the web login's refusal of it (2026-11-12), and
`shekel-deploy`'s layout refusal (plan#3424). On 2026-12-16 (plan#4770), with production's image of
that day installed by its own commit's bundled files: the dry run and the deploy of this card's
image were each refused before the dump, the pin and every container, the stamp and migration lines
above the refusal; that image, started under those files by hand, refused the superuser's password
and served nothing; and under this card's files the dry run exited 0, printing the `CANNOT run`
line. Production's own two files that day list no migrate service either.

**Measured in sequence** on 2026-12-16 (plan#4204), steps 1 to 5 as written above, on a throwaway
stack on the rootless daemon laid out as production is that day: its two compose files and `.env`,
its running image (release 2026-12-15-3's, `main` at `d84cc234d`), its secret files' names and modes
with new values, its nightly dump of that morning, in which the superuser owned every object and no
`shekel_owner` existed, and its shared Nginx's image, `nginx.conf` and Shekel vhost in front. Only
the paths differ (a stand-in for `/opt/docker/shekel` and the shared Nginx files, and a local
registry), and `shekel-deploy` ran with `--no-verify`, as the rehearsal's images are unsigned. The
new image is this card's branch merged with `dev` at `fa76f9b31`. plan#3669 (2026-11-13) and
plan#4259 (2026-11-14) ran it on production's earlier layouts with the same results.

- **Steps 1 and 2, with today's image serving.** Step 1 exited 0, making the owner's password file
  and adding to `.env`'s settings only its placeholder and three empty `SEED_USER_*` lines, which
  seed nothing; production's own comments in `.env` are in the `.env` copy alone. Step 2 handed over
  124 objects (the database, 5 schemas, 91 tables, 27 routines), after which every object was the
  owner's. As the database came back, the app's `/health` answered 500 for at most two seconds, as
  did a signed-in page asked in that moment; each then answered 200.
- **Step 3.** `deploy OK`, the app down about 7 seconds while Valkey was made again and the migrate
  service ran the deploy, then `VERIFY OK`, and the signed-in page 200 before and after on one
  session. The shared Nginx served the new app in the same second the app itself answered, with no
  reload. The app held its four secret files and no superuser or owner password, in its files or in
  gunicorn's environment.
- **Step 4, no restore needed:** a release whose migration raised before the deploy committed. The
  refusal said `it needs no restore`; the first block exited 0 and started nothing, and the second
  exited 0, making the database, Valkey and app containers again and removing the migrate container,
  17 seconds for the two.
- **Step 4, with the restore:** a release whose migration committed a table before its app failed.
  The refusal said `the dump must be restored before it starts`; the stop, the first block,
  `scripts/restore.sh` and the second block each exited 0, 19 seconds from the stop to the end. The
  restore validated the dump, took its safety dump, restored the dump in its one transaction, which
  took the release's table with the schemas, handed over nothing (the dump, taken after step 2,
  already names the owner) and started today's image under today's files from the app's labels; that
  start made the database and Valkey containers again too, so the second block removed only the
  migrate container.
- **After each way back:** today's image, healthy and served through the shared Nginx, with
  `VERIFY OK` from step 4's verify block (it read the label, `d84cc234d`, and ran that commit's
  check), today's files byte for byte, every object the owner's, the stamp at today's head and no
  table of either release left. A retry then kept the owner's password file in step 1 and handed
  over nothing in step 2. What a later deploy of today's image makes as the superuser, a retry's
  step 2 hands over: measured 2026-11-13 with one table made so.
- **The verify block** against an image with no label stopped at the label and ran none
  (2026-11-13).
- **Step 5, on copies of the two unit files.** The `sed` changed one line in each, and the dry run
  exited 0, deleting nothing; the old line under the new files exited 1,
  `DATABASE_URL must be set in production.` Against a copy of the unit in a user's own systemd, kept
  loaded by a timer as production's is, `systemctl show` printed `NeedDaemonReload=yes` and the old
  line after the `sed`, and the two it must print after the reload; the reloaded unit, started, ran
  the cleanup in the migrate service and exited 0.

The restore alone is also measured on a cluster of the db service's image by
`tests/test_deploy/test_provision_roles.py`.

Rehearsal only: the rootless daemon shows a container the host's operating user as root, so the
secret files were owned by the uid it shows as 1000, production's operating user, and step 1 ran in
that daemon's user namespace to set their modes.
