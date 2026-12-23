# Shekel Operations Runbook: Backup & Restore

Section 3 of the runbook, whose contents and quick reference are
[`docs/runbook.md`](../runbook.md).

## 3. Backup & Restore

This section summarizes the key procedures. For complete details including NAS mount setup,
encryption configuration, retention policy mechanics, and verification internals, see
`docs/backup_runbook.md`.

### 3.1 Creating a Backup

```bash
# Standard backup (local + NAS).
./scripts/backup.sh

# Local only (skip NAS copy).
./scripts/backup.sh --no-nas

# Custom local directory.
./scripts/backup.sh --local-dir /tmp/my_backup --no-nas
```

Backups are written to `/var/backups/shekel/` as `shekel_backup_YYYYMMDD_HHMMSS.sql.gz`. If
`BACKUP_ENCRYPTION_PASSPHRASE` is set in the environment, the file is encrypted with GPG
(`.sql.gz.gpg`).

### 3.2 Restoring from a Backup

```bash
# List available backups (newest first).
ls -lht /var/backups/shekel/

# Restore from a specific backup.  BACKUP_LOCAL_DIR is where its safety dump goes: the
# default, /var/backups/shekel, is root's, and a directory this user cannot write is refused.
BACKUP_LOCAL_DIR=<a directory you can write> ./scripts/restore.sh \
    /var/backups/shekel/shekel_backup_20260315_020000.sql.gz

# For encrypted backups, set the passphrase first.
export BACKUP_ENCRYPTION_PASSPHRASE="your-passphrase"
BACKUP_LOCAL_DIR=<a directory you can write> ./scripts/restore.sh \
    /var/backups/shekel/shekel_backup_20260315_020000.sql.gz.gpg
```

**In production** every restore point is a `.dump` in `/var/lib/shekel/dumps/`: the host's nightly
`shekel-<stamp>.dump`, and the deploy's `shekel_prod_*.dump`. `shekel-restore` takes one of them and
the version to run on it, today's or an earlier one, and is the whole restore: it asks nothing, and
2.3 says what it refuses, what it does and in what order. The first line below prints today's
version. A dump from a backup goes into that folder first, as root's file.

```bash
sudo sed -n 's/^SHEKEL_IMAGE=//p' /etc/shekel/.env
sudo shekel-restore <address>@sha256:<digest> /var/lib/shekel/dumps/<dump>.dump; echo "exit=$?"
```

Where the version is not in root's record, the command is `sudo shekel-restore-unchecked`, with the
same arguments (2.3). Where the database is too far gone for a safety dump, run the installed
restore script itself. It restores under the version that is running, and asks first:

```bash
sudo BACKUP_LOCAL_DIR=/var/lib/shekel/dumps /etc/shekel/scripts/restore.sh \
    /var/lib/shekel/dumps/<dump>.dump; echo "exit=$?"
```

The script tells the two kinds of file apart by name: a `.dump` is `pg_dump -Fc` of the whole
database with its owners and grants; a backup `backup.sh` made is plain SQL of the app's schemas,
taken with neither. It will:

1. Check, before it changes anything, that the database container holds its provisioning script,
   that the compose project the app container was made from still parses, read from the container's
   own labels, and pins the PostgreSQL major the database runs (a restore moves no database to
   another, 2.7), and that it can write the safety dump's directory: `BACKUP_LOCAL_DIR`, or
   `/var/backups/shekel` when that is not set
2. Validate the backup file: a plain SQL backup decrypts, its gzip stream is whole, and it is not
   empty; a `.dump` decodes end to end in the database container's `pg_restore`
3. Display a confirmation prompt (skip with `--skip-confirm`)
4. Take a safety dump of the current database (skip with `--skip-safety-dump`)
5. Stop the application container
6. Restore. A plain SQL backup: drop and recreate the database with schemas, then restore the backup
   into it. A `.dump`: in ONE transaction, drop the app's schemas and restore the dump into them, so
   nothing the dump lacks survives there (a table a failed release's migration added: finding#3674),
   and a restore that fails part way changes nothing
7. Hand every restored object to the owner login, `shekel_owner`, with the database container's
   provisioning script: a plain SQL backup holds no owners or grants, so the restore makes every
   object the superuser's, and a dump from before the owner login existed names the superuser as
   each one's owner
8. Start the app the way docker compose made it (`docker compose up --pull never -d app`, in the
   project, directory and files its labels name), which runs the deploy in the migrate service
   first: the migrations, then the web login's grants
9. Run basic sanity checks

If a step fails once the restore has begun, the script prints the state it left and what to run
next: the safety dump to restore while a plain SQL restore is incomplete, the same command again
when a `.dump`'s transaction rolled back, or the hand-over or the start once the data is back.

**Post-restore verification** (3.6 says where it runs):

```bash
curl -s http://localhost/health
docker compose run --rm --no-deps --pull never app python scripts/integrity_check.py --verbose
```

In production the first line is
`docker inspect shekel-prod-app --format '{{.State.Health.Status}}'`, which must print `healthy`:
the app publishes no port to the host.

### 3.3 Restoring from NAS

If local backups are unavailable, on a host that copies them to a NAS (production's older dumps are
in the homelab's two backups, whose `AUDIT.md` says how to take one out):

```bash
cp /mnt/nas/backups/shekel/shekel_backup_20260315_020000.sql.gz /tmp/
BACKUP_LOCAL_DIR=<a directory you can write> ./scripts/restore.sh \
    /tmp/shekel_backup_20260315_020000.sql.gz
rm /tmp/shekel_backup_20260315_020000.sql.gz
```

### 3.4 Verifying a Backup

```bash
# Verify the most recent backup.
./scripts/verify_backup.sh $(ls -t /var/backups/shekel/shekel_backup_*.sql.gz* | head -1)
```

This restores the backup to a temporary database (`shekel_verify_<pid>`), owned and restored by the
owner login, `shekel_owner`, runs sanity queries, runs the integrity check in the stack's migrate
service as the owner against the copy, then drops the temporary database. The production database is
never touched, and no password leaves any container.

### 3.5 Retention Policy

| Tier | Criteria | Kept For |
|------|----------|----------|
| Daily | All backups | 7 days |
| Weekly | Sunday backups | 4 weeks |
| Monthly | 1st of month backups | 6 months |

```bash
# Preview what would be deleted.
./scripts/backup_retention.sh --dry-run

# Run retention cleanup: without --force it only previews.
./scripts/backup_retention.sh --force

# Override retention periods.
RETENTION_DAILY_DAYS=14 RETENTION_WEEKLY_WEEKS=8 ./scripts/backup_retention.sh
```

### 3.6 Integrity Checks

The check only reads, so it runs as the web login, in a one-shot container of the app service (1's
Script Inventory says why not `docker exec`), from the directory that holds the compose files. In
production that is `/etc/shekel`, and each command takes `sudo`:

```bash
# Run all checks.
docker compose run --rm --no-deps --pull never app python scripts/integrity_check.py

# Verbose output (shows every check, not just failures).
docker compose run --rm --no-deps --pull never app python scripts/integrity_check.py --verbose

# Run only one category: referential, orphan, balance, or consistency.
docker compose run --rm --no-deps --pull never app \
    python scripts/integrity_check.py --category referential
```

**Exit codes:** 0 = all passed, 1 = critical failures, 2 = warnings only, 3 = script error.
