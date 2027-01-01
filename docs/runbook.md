# Shekel Operations Runbook

This is the single operational reference for the Shekel budget application. It covers deployment,
backup and restore, security operations, monitoring, Cloudflare management, and troubleshooting. For
detailed backup procedures, see also `docs/backup_runbook.md`. For secret management details, see
also `docs/runbook_secrets.md`.

---

## Table of Contents

1. [Quick Reference](#1-quick-reference)
2. [Deployment](runbook/2_deployment.md#2-deployment)
3. [Backup & Restore](runbook/3_backup_and_restore.md#3-backup--restore)
4. [Security Operations](runbook/4_security_operations.md#4-security-operations)
5. [Monitoring & Observability](runbook/5_monitoring.md#5-monitoring--observability)
6. [Cloudflare Management](runbook/6_cloudflare.md#6-cloudflare-management)
7. [Troubleshooting](runbook/7_troubleshooting.md#7-troubleshooting)

---

## 1. Quick Reference

### Service Architecture

```text
[Client Browser]
       |
       v
[Cloudflare Edge]          -- TLS termination, Access policy, WAF rate limiting
       |
       v
[cloudflared]              -- Proxmox host, systemd service, encrypted tunnel
       |
       v
[Nginx :80]                -- Docker container, reverse proxy, static files
       |
       v
[Gunicorn :8000]           -- Docker container, WSGI server, 2 workers
       |
       v
[Flask Application]        -- Shekel budget app, structured JSON logging
       |
       +------> [Valkey]          -- Docker container, Flask-Limiter counters
       |                              (no network: reached over a socket file
       |                              in a volume the app shares; no
       |                              persistence, counters evaporate on
       |                              restart by design)
       v
[PostgreSQL :5432]         -- Docker container, multi-schema, audit triggers
```

### Key Paths on the Host

A self-hosted install keeps its files in one directory, `/opt/shekel` in this runbook. Production's
are root's, in two (2.5): everything it runs in `/etc/shekel`, and its dumps in `/var/lib/shekel`.

| Path | Purpose |
|------|---------|
| `/opt/shekel/` | Application directory (git repository clone) |
| `/opt/shekel/.env` | Environment configuration (secrets, settings) |
| `/opt/shekel/docker-compose.yml` | Base compose file (bundled mode) |
| `/opt/shekel/deploy/docker-compose.prod.yml` | Shared-mode override (committed copy) |
| `/opt/shekel/deploy/nginx-bundled/nginx.conf` | Bundled-Nginx config (committed copy) |
| `/opt/shekel/deploy/nginx-shared/nginx.conf` | Shared-Nginx main config (committed copy) |
| `/opt/shekel/deploy/nginx-shared/conf.d/shekel.conf` | Shared-Nginx vhost (committed copy) |
| `/etc/shekel/docker-compose.yml`, `docker-compose.override.yml` | Production's compose files: the base file and `deploy/docker-compose.prod.yml`, installed by `shekel-install` |
| `/etc/shekel/deploy/`, `/etc/shekel/scripts/` | Production's deploy, restore and certificate scripts, and the files its containers mount, installed the same way |
| `/etc/shekel/.env` | Production's settings, the image pin among them |
| `/etc/shekel/secrets/` | Production's secrets, one file each (`docs/runbook_secrets.md`) |
| `/var/lib/shekel/checked-versions` | The versions a rollback or a restore may return to (2.1) |
| `/var/lib/shekel/builds/` | The images this host built from `main`, the newest five (`forge/app-image/README.md`) |
| `/var/lib/shekel/dumps/` | Production's dumps: the nightly `shekel-<stamp>.dump`, the newest three (Schedule, below), and the deploy's `shekel_prod_*.dump`. The group `shekel-dumps` reads them |
| `/opt/docker/nginx/nginx.conf` | Runtime shared-Nginx main config; mirrors `deploy/nginx-shared/nginx.conf` |
| `/opt/docker/nginx/conf.d/shekel.conf` | Runtime shared-Nginx vhost; mirrors `deploy/nginx-shared/conf.d/shekel.conf` |
| `/etc/cloudflared/config.yml` | Cloudflare Tunnel configuration |
| `/root/.cloudflared/` | Tunnel credentials (cert.pem, tunnel JSON) |

### Container Inventory

Measured against the running maintainer host 2026-08-08. The nginx row differs by mode: see 2.5.

| Container | Image | Network(s) | Health Check |
|-----------|-------|------------|--------------|
| `shekel-prod-db` | the `postgres:<major>-alpine` tag `docker-compose.yml` pins, by digest; the deploy moves the data when the major changes (`docs/runbook/2_deployment.md` 2.7) | backend | `pg_isready` every 10s |
| `shekel-prod-valkey` | `valkey/valkey:<version>-alpine` (digest-pinned in `docker-compose.yml`; Valkey replaced Redis under ruling R-BAL298) | none: the app reaches it over a socket file in the `valkey-socket-65520` volume (ruling#2612) | `valkey-cli ping` over the socket as the `healthcheck` ACL user every 10s |
| `shekel-prod-app` | `<address>@sha256:...`, the image's full reference `shekel-deploy` pins in `.env` as `SHEKEL_IMAGE` | backend, monitoring | `GET /health` every 30s |
| `shekel-prod-migrate` | the app's image, by the same `SHEKEL_IMAGE`. From the compose files since card step#2166, not measured on the host | backend | none: a one-shot that runs the deploy as the database owner and exits, so `docker compose ps -a` shows it `Exited (0)` between deploys |
| `shekel-prod-nginx` | the `nginx:<minor>-alpine` tag `docker-compose.yml` pins (`1.29-alpine` since #434) -- **bundled mode only**. In shared mode (this host) there is no such container; the shared `nginx` reverse proxy fronts it | frontend, backend | `wget /health` every 30s |

### Script Inventory

Each Python script runs in a one-shot container of the service that holds the login it needs, and
only that one: `docker compose run --rm --no-deps --pull never <service>`, from the directory that
holds the compose files. In production that is `/etc/shekel`, whose `.env` only root reads, so
`docker compose` takes `sudo` there: `cd /etc/shekel && sudo docker compose run ...`. The migrate
service logs in as the database owner, `shekel_owner`; the app service as the web login,
`shekel_app`, which reads and writes data and cannot delete an audit row or change the schema.
`--no-deps` runs no deploy first, and `--pull never` keeps the run off the registry (the app
service's `pull_policy: always` would otherwise pull). `docker exec shekel-prod-app` reaches neither
login: an exec'd process gets the container's stored environment, which holds the placeholders, not
the secrets the entrypoint loaded.

| Script | Purpose | Usage |
|--------|---------|-------|
| `shekel-install` | **Production's files**: installs its package from a commit of `main` (2.1) | `sudo shekel-install <commit>` |
| `shekel-deploy` | **Production deploy** (digest-pinned GHCR image + cosign, 2.1) | `sudo shekel-deploy [sha256:...] [--dry-run]`, `sudo shekel-deploy --rollback <address>@sha256:... [--dry-run]`, or `sudo shekel-deploy --dump-only` |
| `shekel-deploy-unchecked` | The emergency deploy: the same, with no signature check and no record (2.1) | `sudo shekel-deploy-unchecked`, with `shekel-deploy`'s arguments |
| `shekel-restore` | Production's way back past a migration: the previous version and the dump, in one command (2.3) | `sudo shekel-restore <address>@sha256:... /var/lib/shekel/dumps/<dump>.dump` |
| `shekel-restore-unchecked` | The same, to a version root's record does not hold (2.3) | `sudo shekel-restore-unchecked`, with `shekel-restore`'s arguments |
| `deploy/verify_prod_deploy.sh` | Read-only check of production after a deploy | `deploy/verify_prod_deploy.sh [SINCE]` |
| `scripts/backup.sh` | Create database backup | `./scripts/backup.sh [--no-nas] [--local-dir DIR]` |
| `scripts/restore.sh` | Restore the database from a nightly backup or a `pg_dump -Fc` dump (`.dump`), under the version that is running | `BACKUP_LOCAL_DIR=<directory> ./scripts/restore.sh <backup_file>`, the directory its safety dump goes in; in production 3.2's form |
| `scripts/verify_backup.sh` | Verify backup integrity | `./scripts/verify_backup.sh <backup_file>` |
| `scripts/backup_retention.sh` | Prune old backups | `./scripts/backup_retention.sh [--dry-run]` |
| `scripts/integrity_check.py` | Validate database integrity (reads only) | `docker compose run --rm --no-deps --pull never app python scripts/integrity_check.py [--verbose] [--category CAT]` |
| `scripts/audit_cleanup.py` | Clean old audit log entries (the owner's: the web login cannot delete them) | `docker compose run --rm --no-deps --pull never migrate python scripts/audit_cleanup.py [--days N] [--dry-run]` |
| `scripts/keep_forecasts.py` | Write down what Shekel shows for the paychecks ahead, where a payday has passed since the last time; a second run the same day writes nothing | `docker compose run --rm --no-deps --pull never app python scripts/keep_forecasts.py` |
| `scripts/reset_mfa.py` | Emergency MFA reset for a user: also removes their passkeys, ends their sessions and forgets their trusted devices | `docker compose run --rm --no-deps --pull never app python scripts/reset_mfa.py [--force] <email>` |
| `scripts/rotate_sessions.py` | End every session (after a `SECRET_KEY` rotation) | `docker compose run --rm --no-deps --pull never app python scripts/rotate_sessions.py --confirm` |
| `scripts/rotate_totp_key.py` | Re-encrypt TOTP secrets under the new key | `docker compose run --rm --no-deps --pull never app python scripts/rotate_totp_key.py --confirm` |
| `scripts/seed_ref_tables.py` | Seed reference lookup tables (every deploy runs it) | `docker compose run --rm --no-deps --pull never migrate python scripts/seed_ref_tables.py` |
| `scripts/seed_user.py` | Create initial seed user (the deploy's last step runs it) | `docker compose run --rm --no-deps --pull never migrate python scripts/seed_user.py`, with `SEED_USER_*` in `.env` |

Measured 2026-11-12 on a throwaway stack built from card step#2166's branch, with production's
secret files mounted: each command above exited 0 in the service it names; the audit cleanup deleted
a row older than its retention as the owner, a delete the web login was refused; and the audit
cleanup run in the app service, and the TOTP rotation run in the migrate service, each exited 1,
naming the setting that service lacks (`DATABASE_URL`, `TOTP_ENCRYPTION_KEY`).

### Schedule

The times were measured on the host 2026-12-21, but the backups', which are their package's from its
cutover on (step#5884), and the folders are those production moved to on 2026-12-22 (step#5223). It
has no cron: each scheduled job is a systemd timer, whose log is `journalctl -u <its name>.service`,
and the backups' are under the names of the three jobs it starts. Times are the host's, Eastern, and
each timer starts at random up to the delay shown after its time. `systemctl list-timers` says when
each last ran and runs next.

| Daily at | Timer | What it does for Shekel |
|----------|-------|-------------------------|
| 01:15, up to 5 min late | `shekel-keep-forecasts.timer` | Writes down the balances Shekel shows for the paychecks ahead, the night after each payday, below |
| 02:00 | `homelab-backup.timer` | Starts three jobs, each once the one before has ended, whether or not it passed. `homelab-dumps` dumps the production database (`pg_dump -Fc`) to `/var/lib/shekel/dumps/shekel-<stamp>.dump`, keeping the newest three. `restic-snapshot` takes the host's local snapshot, and `restic-offsite` its offsite one, each of which holds `/etc` and `/var/lib/shekel`: production's files, its secrets and its dumps |
| 03:30, up to 5 min late | `shekel-audit-cleanup.timer` | Deletes audit-log rows older than `AUDIT_RETENTION_DAYS` (365), below |
| 05:00, up to 5 min late | `shekel-image-scan.timer` | Scans the production image for known vulnerabilities |

**Nothing on this host runs `scripts/verify_backup.sh` or `scripts/integrity_check.py`.** No backup
is restored to prove it restores, and the database's integrity is checked only by hand (3.6).
step#5284 gets both running, and `verify_backup.sh` as it stands reads plain SQL, so it cannot check
the nightly dump. Nothing here runs `scripts/backup.sh` or `scripts/backup_retention.sh` either: the
nightly dump is the host's own, and `docs/backup_runbook.md` 3.1 says how to schedule those scripts
on a host that uses them.

The backups are the homelab's own package's, `homelab-backup`, whose `README.md` in the homelab
repository says what each job does. The audit cleanup's units are production's package's,
`shekel-audit-cleanup.service` and `shekel-audit-cleanup.timer` in `/usr/lib/systemd/system/`. Its
03:30 is after the night's dump and both snapshots, which took about 10 minutes in all on
2026-12-22, as jobs of their own then, so a row it deletes is in that night's backup; only the clock
orders them, no unit. The timer reads `static` in `systemctl list-unit-files`, since the package
enables it with a link of its own. The service runs as root, from `/etc/shekel`:

```bash
/usr/bin/docker compose run --rm --no-deps --pull never migrate python scripts/audit_cleanup.py
```

Its log is `journalctl -u shekel-audit-cleanup.service`.

What is shown for the paychecks ahead is written down by the same package's
`shekel-keep-forecasts.service` and `shekel-keep-forecasts.timer` (step#7101), as the web login,
which can do no more than the app itself. Most nights it writes nothing and its log ends in
`Forecasts written: 0`; the night after a payday it writes one for checking and one for each card. A
night it misses is made up by the next, up to the next payday.
**A failed run sends the same alert a failed backup does**, since what a payday showed cannot be
worked out again later. Put right what its log names, then run it by hand, from `/etc/shekel`:

```bash
sudo docker compose run --rm --no-deps --pull never app python scripts/keep_forecasts.py
```

Its log is `journalctl -u shekel-keep-forecasts.service`.
