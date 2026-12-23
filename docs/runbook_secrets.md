# Secret Management -- Operations Runbook

## Secret Inventory

The Shekel application requires five secrets for production operation, plus one optional secret used
only during a key rotation. All other environment variables have safe defaults or are non-sensitive.
Each service is given only the secrets it uses (ruling#3412, ruling#3413): the web server, the app
service, holds the session key, the TOTP keys and the web login's password; the deploy, the migrate
service, holds the owner's password alone; the database container holds the database's passwords,
the superuser's among them, which no other service is given.

| Secret | Purpose | Generation Command | Rotation Impact |
|--------|---------|-------------------|-----------------|
| `SECRET_KEY` | Flask session cookie encryption. The app's | `python -c "import secrets; print(secrets.token_hex(32))"` | All active sessions are invalidated; users must log in again |
| `TOTP_ENCRYPTION_KEY` | Fernet encryption of TOTP secrets stored in database. The app's | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` | Non-destructive when rotated via the documented procedure: place the previous value in `TOTP_ENCRYPTION_KEY_OLD`, then run `scripts/rotate_totp_key.py --confirm` to re-wrap every ciphertext under the new primary |
| `TOTP_ENCRYPTION_KEY_OLD` | Optional comma-separated list of retired Fernet keys used during rotation | -- (existing primary value, moved here at rotation time) | Empty in steady state.  Populated transiently during a key rotation; pruned again after `scripts/rotate_totp_key.py` completes |
| `POSTGRES_PASSWORD` | The database superuser's, `shekel_user` (the image's `POSTGRES_USER`). The database container's alone: no other service is given it, and nothing logs in with it but an operator's break-glass session. The deploy and the web server never use it | `python -c "import secrets; print(secrets.token_urlsafe(32))"` | None on the app or the deploy. Set in the database container by hand ("Rotating POSTGRES_PASSWORD") |
| `OWNER_ROLE_PASSWORD` | The database owner's, `shekel_owner`: it owns every object and runs the deploy and the owner's maintenance scripts, all in the migrate service, and is not a superuser. The database container's provisioning script, `deploy/postgres/provision_roles.sh`, sets it | `python -c "import secrets; print(secrets.token_urlsafe(32))"` | None while nothing deploys: the next deploy, or the next maintenance script in the migrate service, logs in with the new one |
| `APP_ROLE_PASSWORD` | The web login's, `shekel_app`: reads and writes data only, granted by the deploy, so an in-process RCE cannot drop tables or audit triggers (audit finding F-081, Commit C-13). The provisioning script sets it, and the app's entrypoint builds `DATABASE_URL_APP` from it | `python -c "import secrets; print(secrets.token_urlsafe(32))"` | From the moment the provisioning script sets it until the app restarts, the running app's new connections are refused |

The provisioning script refuses a login's password shorter than 16 characters, and the app's
entrypoint the web login's.

Production has two secrets more, each a file with no variable:

- `postgres_exporter_password`, the monitoring exporter's login, `postgres_exporter` (ruling#5627).
  The provisioning script makes that login where the file is mounted, which is in production alone,
  as a member of `pg_monitor`: it reads the server's statistics and none of Shekel's data. The
  exporter, in the homelab's monitoring stack, mounts the same file and logs in with it ("Rotating
  the monitoring exporter's password").
- `ntfy_token`, which no service holds: `shekel-deploy` posts its alerts with it ("Rotating the
  deploy's alert token").

## Where Secrets Are Stored

The Shekel deployment has two postures for secret storage, one per deployment mode: bundled mode,
the README Quick Start, keeps its secrets in `.env`; shared-mode production
(`deploy/docker-compose.prod.yml`) keeps them in files.

### Posture 1 -- Env-backed (`.env` file)

Bundled mode's. Secrets live in the `.env` file on the host, in the same directory as the
`docker-compose.yml` file (`/opt/shekel/.env`).

- The `.env` file is excluded from version control (`.gitignore`).
- The `.env` file should be readable only by root: `chmod 600 .env`.
- Docker Compose reads `.env` and gives each service the variables `docker-compose.yml` names for it
  in its stored environment (`Container.Config.Env`), fixed when the container is made. A changed
  value reaches a container only when compose makes it again (`docker compose up -d <service>`);
  `docker compose restart` keeps the old one (measured 2026-11-13).
- Trade-off: anyone with `docker inspect` access on the host sees the real values; the file at rest
  carries the real values too.

### Posture 2 -- File-backed (Docker secrets, audit Commit C-38)

Shared-mode production's. Secrets live in individual files under `/etc/shekel/secrets/`, each
mounted at `/run/secrets/<name>` into the services that use it and no other. The `.env` file holds
non-sensitive variables and the placeholder `replaced_by_docker_secret` for each file-backed value,
which the base file's `${VAR:?...}` interpolation needs. No container uses a placeholder: the app's
and the migrate service's entrypoints read each file with `_load_secret`
(`scripts/_entrypoint_lib.sh`) and export its value over the variable, the database image and its
provisioning script and Valkey's `start.sh` read their files themselves, and the override blanks the
variables it can (all three the database has, `VALKEY_PASSWORD` on Valkey and the app,
`OWNER_ROLE_PASSWORD` on the migrate service), so a missing file is refused as unset rather than
tried as a value.

The directory is `0700` and root's (ruling#5292), so no other account on the host reaches a file in
it, and every command below that touches one takes `sudo`. Compose outside Swarm ignores a secret's
`uid`, `gid` and `mode`, so each container reads the host file's own owner, group and mode, and each
file's group and mode follow the users that read it (ruling#5384). Every file is root's:

| File | Read by | Group | Mode |
|------|---------|-------|------|
| `secret_key` | app | `65520` | `0640` |
| `totp_encryption_key` | app | `65520` | `0640` |
| `app_role_password` | app (logs in with it), db (sets it) | root | `0644` |
| `owner_role_password` | migrate (logs in with it), db (sets it) | root | `0644` |
| `postgres_password` | db alone | root | `0644` |
| `postgres_exporter_password` | db (sets it), the monitoring stack's exporter (logs in with it) | root | `0644` |
| `valkey_password` | app, valkey | root | `0644` |
| `ntfy_token` | `shekel-deploy`, on the host (ruling#5544) | root | `0600` |

The app and the migrate service run as uid and gid 65520, the image's own user (ruling#5382), and
the app service is also given group 65520 by `docker-compose.yml` (its `group_add`, ruling#5385),
whatever image it runs. So the app reads its two files through their group, and every other file
through the "other" bits, as the database container, uid 70 (postgres), Valkey, uid 999, and the
exporter, `nobody`, do. The 0700 directory contains them all. An image from before ruling#5382 runs
as uid 1000 and reads them the same way, so a rollback to one works. `totp_encryption_key_old`
exists only during a TOTP key rotation ("Rotating TOTP_ENCRYPTION_KEY" below).

**A value is written in place, through `sudo tee`**, by the commands below: `tee` rewrites the file
that is there, so it keeps its owner, its group and its mode, and a container that mounted it reads
the new value. The value goes through the pipe and is never printed. Never put one on a `sudo`
command line: sudo writes each command's arguments to the journal. (Measured 2026-12-22 as root in a
throwaway container: `tee` and `>` each kept a file at `0640`, group 65520, and root's `cp -p` gave
its copy the same.)

Trade-off: `docker inspect` shows only the placeholder values; the real values live only in root's
secrets directory.

### Migrating to Docker secrets

Shared-mode production has read its secrets from files since Commit C-38, so nothing is left to
migrate: a new machine restores the secrets folder from its backup (Disaster Recovery, below), and a
value lost with it is made new (Secret Rotation Procedures). Each file's group and mode are the
table's above.

Then confirm the files are what each container reads:

```bash
# The stored environment holds the placeholder, not the value.
docker inspect shekel-prod-app --format '{{ range .Config.Env }}{{ println . }}{{ end }}' | grep -E '^SECRET_KEY='
# Expect: SECRET_KEY=replaced_by_docker_secret

# Each entrypoint logs each file it loaded, at every start.
docker logs shekel-prod-app 2>&1 | grep '^Loaded '
# Expect, per start:
#   Loaded SECRET_KEY from /run/secrets/secret_key.
#   Loaded APP_ROLE_PASSWORD from /run/secrets/app_role_password.
#   Loaded TOTP_ENCRYPTION_KEY from /run/secrets/totp_encryption_key.
#   Loaded VALKEY_PASSWORD from /run/secrets/valkey_password.
docker logs shekel-prod-migrate 2>&1 | grep '^Loaded '
# Expect, per deploy since compose made the container:
#   Loaded OWNER_ROLE_PASSWORD from /run/secrets/owner_role_password.
```

`docker exec shekel-prod-app` cannot show a loaded value: an exec'd process gets the stored
environment, the placeholders. Back up the secrets directory once it holds the files (Recommendation
below): it is now the only copy of each value.

### Rolling back to Posture 1

Shared mode has no Posture 1 to roll back to. Its override blanks the database's three password
variables, Valkey's and the migrate service's, and Docker refuses to start a container whose
secret's file is missing (compose itself does not: `docker compose config -q` exits 0, measured
2026-12-22), so the files are shared mode's one source. A damaged or lost file is restored from the
secrets backup (Disaster Recovery, below); a value lost with it is rotated (Secret Rotation
Procedures).

## Secret Rotation Procedures

### Rotating SECRET_KEY

1. A key is a 64-character hex string (256 bits of entropy). The production config rejects any value
   shorter than 32 characters or matching a known placeholder.

2. Install a new one at the source of truth for your posture:

   - **Posture 1 (env-backed):** generate it
     (`python -c "import secrets; print(secrets.token_hex(32))"`) and update `SECRET_KEY` in `.env`.

   - **Posture 2 (file-backed):** write the file in place, the value never printed:

     ```bash
     python3 -I -c 'import secrets; print(secrets.token_hex(32), end="")' \
         | sudo tee /etc/shekel/secrets/secret_key > /dev/null; echo "exit=$?"
     ```

     Leave the placeholder in `.env` unchanged.

3. Bring the app up on the new key:

   - **Posture 1:** `docker compose up -d app`, which makes the app container again with the new
     environment, after the deploy runs in the migrate service. A `restart` would keep the old key.
   - **Posture 2:** `docker restart shekel-prod-app`. The entrypoint reads the file at every start.

4. Run the global session-invalidation script (see next section) so that any cookies signed under
   the old key are rejected even if an attacker captured them before the key was rotated.

5. Impact: all active sessions are invalidated; users must re-authenticate.

Measured 2026-12-16 in Posture 2, on a throwaway stack from card step#2166's branch laid out as
production is: the restart left the app down about two seconds and ran no deploy, a page asked on
the old session redirected to the sign-in, the session-invalidation script removed every sign-in's
record, and the next sign-in, password and two-factor code, opened the dashboard.

### Post-rotation session invalidation

Rotating `SECRET_KEY` makes every previously-issued session cookie unverifiable on the new key.
However, any cookie an attacker captured before the rotation can still be reused by anyone who
learns the *old* key (for example, anyone with read access to git history that contains a
previously-leaked key). The defense-in-depth control is to delete every sign-in's record in
`auth.sign_ins`: the `load_user` callback in `app/__init__.py` refuses any session whose record is
gone, regardless of which key it was signed with, and a cookie forged with the old key names no
record either.

Run after every `SECRET_KEY` rotation, and after any git history rewrite that excises a
historically-leaked key:

```bash
cd /etc/shekel      # Posture 1: the directory that holds the compose files, with no sudo
sudo docker compose run --rm --no-deps --pull never app python scripts/rotate_sessions.py --confirm
```

It runs in a one-shot container of the app service, as the web login (`docs/runbook.md` 1, Script
Inventory, says why `docker exec` reaches no login).

The script signs every user out of every browser through the app's one sign-out-everywhere act: it
deletes every row of `auth.sign_ins` and moves every user's `trusts_ended_at` to one instant, which
ends every trusted device's trust. It is idempotent (a repeated run deletes nothing more and moves
the timestamp forward) and emits a structured log event `sessions_invalidated_global` at WARNING
level so the audit log captures the operation.

The `--confirm` flag is mandatory; running without it prints a usage hint and exits with code 1.

#### Rewriting git history to remove a leaked SECRET_KEY

If a `SECRET_KEY` value was committed to git history (for example, audit finding F-001), rotating
the live key is necessary but not sufficient: anyone with access to the repository's object store
can still extract the historical key from the dangling blob. The full remediation is:

1. **Inventory clones.** Track every clone of the repository (developer machines, CI caches,
   audit-branch snapshots, NAS backups). Each will need to be re-cloned after the rewrite.

2. **Rotate the live key first.** Follow the `Rotating SECRET_KEY` procedure above. This minimises
   the window during which an attacker can use a historical key against current sessions.

3. **Rewrite history.** Use either tool below. Both must run against a fresh, clean local clone --
   not your working copy:

   - `git filter-repo`:

     ```bash
     git clone --mirror <remote-url> shekel.git
     cd shekel.git
     # Replace the literal leaked value with a placeholder marker:
     printf 'OLD_LEAKED_KEY_HERE==>REDACTED\n' > replacements.txt
     git filter-repo --replace-text replacements.txt
     ```

   - BFG Repo-Cleaner:

     ```bash
     git clone --mirror <remote-url> shekel.git
     cd shekel.git
     bfg --replace-text replacements.txt
     git reflog expire --expire=now --all
     git gc --prune=now --aggressive
     ```

4. **Force-push the rewritten history** to the affected branches. Coordinate with any other
   contributors first. The Shekel repository is single-owner, so coordination is trivial.

5. **Run the session-invalidation script** described above so that any cookies signed under the
   historical key are invalidated even if an attacker preserved them.

6. **Re-clone everywhere.** Every existing clone (developer machine, CI runner cache, audit-branch
   snapshot) still has the leaked key in its object store. Delete each clone and re-clone from the
   rewritten remote. Document this in the audit trail.

7. **Install a pre-commit hook** (gitleaks or detect-secrets) so the pattern cannot recur. This is
   tracked separately in the audit remediation plan.

### Rotating TOTP_ENCRYPTION_KEY

This procedure is **non-destructive**: existing MFA enrollments remain valid throughout the
rotation, and users do not need to re-enroll. It relies on the application's `MultiFernet`
configuration, which accepts the new primary key for encryption AND decrypts ciphertexts written
under any retired key listed in `TOTP_ENCRYPTION_KEY_OLD`.

The full rotation has four steps and one optional cleanup deploy:

1. **Posture 1: generate the new primary key.** Posture 2's step 2 makes it in its file.

   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Save the output -- it is the only chance to capture it.

2. **Promote the existing primary to retired, install the new primary.**

   - **Posture 1 (env-backed):** in `/opt/shekel/.env`:

     ```diff
     -TOTP_ENCRYPTION_KEY=<previous-primary-value>
     +TOTP_ENCRYPTION_KEY=<newly-generated-value>
     +TOTP_ENCRYPTION_KEY_OLD=<previous-primary-value>
     ```

   - **Posture 2 (file-backed):**

     ```bash
     # As root, the values never printed: copy the current primary to the
     # retired-key file, then write a new primary over the current one.
     sudo sh -c 'cd /etc/shekel/secrets && [ ! -e totp_encryption_key_old ] \
         && cp -p totp_encryption_key totp_encryption_key_old \
         && python3 -I -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode(), end=\"\")" \
             > totp_encryption_key'; echo "exit=$?"
     ```

     The rewrite and root's copy each keep the owner, group and mode the app reads the file by
     (group 65520, 0640). `exit=1` with no other message is a retired key already there, an earlier
     rotation still in progress: the paragraph on one, below.

     The `totp_encryption_key_old` file is NOT declared in the `secrets:` block of
     `deploy/docker-compose.prod.yml` (because Docker starts no container with a declared secret's
     file missing). Edit the installed override, `sudoedit /etc/shekel/docker-compose.override.yml`,
     to mount it into the app alone, before bringing the app back up. It is the one edit of an
     installed file this runbook plans:

     ```diff
        services:
          app:
            secrets:
              - source: secret_key
                target: secret_key
              - source: app_role_password
                target: app_role_password
              - source: totp_encryption_key
                target: totp_encryption_key
              - source: valkey_password
                target: valkey_password
     +        - source: totp_encryption_key_old
     +          target: totp_encryption_key_old
        ...
        secrets:
          ...
          totp_encryption_key:
            file: ./secrets/totp_encryption_key
     +    totp_encryption_key_old:
     +      file: ./secrets/totp_encryption_key_old
     ```

     Step 5 below removes the edit and the retired-key file after rotation. Until then
     `shekel-deploy` refuses, since an installed file has changed (`docs/runbook/2_deployment.md`
     2.5), so a release waits for step 5: its install would take the retired key's mount away before
     step 4 had re-wrapped what that key encrypted.

   If `TOTP_ENCRYPTION_KEY_OLD` already has a value (e.g. from an earlier in-progress rotation),
   append the new retired value with a comma -- the application reads the value as a comma-separated
   list of Fernet keys, regardless of whether it came from an env var or a secret file. In the
   file-backed posture, this takes the block's place:

   ```bash
   sudo sh -c 'cd /etc/shekel/secrets \
       && { printf ,; cat totp_encryption_key; } >> totp_encryption_key_old \
       && python3 -I -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode(), end=\"\")" \
           > totp_encryption_key'; echo "exit=$?"
   ```

3. **Make the application container again so the new key list takes effect.**

   ```bash
   cd /etc/shekel      # or /opt/shekel, Posture 1, with no sudo here and below
   sudo docker compose up -d app
   ```

   Compose makes the app container again, after the deploy runs in the migrate service: in Posture 1
   for its new environment, in Posture 2 for its new secret mount. A `restart` would keep the
   container as it was made, without either (measured 2026-11-13 for an environment change).

   At this point the application can:

     - decrypt every existing ciphertext (via the retired key listed in `TOTP_ENCRYPTION_KEY_OLD`),
       and
     - encrypt every new ciphertext under the new primary.

   Existing MFA users continue to log in successfully. This is the safe state to validate end-to-end
   before continuing.

4. **Re-wrap every existing ciphertext under the new primary.**

   ```bash
   sudo docker compose run --rm --no-deps --pull never app python scripts/rotate_totp_key.py --confirm
   ```

   A one-shot container of the app service, which holds both keys (`docs/runbook.md` 1, Script
   Inventory); in the migrate service the script exits 1, naming the key that service lacks.

   The script prints a summary like

   ```text
   Rotated 3; already current 0; skipped 0.
   ```

   - `Rotated` -- rows successfully migrated to the new primary.
   - `already current` -- rows that were already under the new primary (idempotent re-runs are
     safe).
   - `skipped` -- rows that could not be decrypted under any configured key.
     **A non-zero `skipped` count means the script exits with code 2.** Do not proceed to step 5;
     instead inspect the application log for the row id(s) and reconcile manually (typically by
     resetting MFA for the affected user via `scripts/reset_mfa.py`, which also removes their
     passkeys, so they sign in with their password and add any passkey again).

5. **Prune `TOTP_ENCRYPTION_KEY_OLD` at the next deploy** (optional but recommended). Once
   `scripts/rotate_totp_key.py` reports zero skipped rows, the retired key is no longer needed.

   - **Posture 1 (env-backed):** clear the entry in `.env`:

     ```diff
     -TOTP_ENCRYPTION_KEY_OLD=<previous-primary-value>
     +TOTP_ENCRYPTION_KEY_OLD=
     ```

   - **Posture 2 (file-backed):** undo step 2's edit by installing the installed version's files
     again, since an edit taken back by hand still reads as a changed file
     (`docs/runbook/2_deployment.md` 2.5), and delete the retired-key file:

     ```bash
     pacman -Q homelab-shekel       # prints: homelab-shekel r<count>.<commit>-1
     sudo shekel-install <that commit>
     sudo rm /etc/shekel/secrets/totp_encryption_key_old
     ```

   Run step 3's `docker compose up -d app`, which makes the app container again without the retired
   key, after a deploy. The retired key is now permanently retired -- if it was leaked, the leak no
   longer confers access to the MFA secrets.

   You may leave `TOTP_ENCRYPTION_KEY_OLD` populated longer than necessary if you want a rollback
   window; the only cost is that the retired key continues to be a valid decryption key during that
   window.

#### Rollback

If something goes wrong before step 4 completes:

- Restore the previous primary value to `TOTP_ENCRYPTION_KEY` (and clear `TOTP_ENCRYPTION_KEY_OLD`
  if you set it), then run `docker compose up -d app`, as a `restart` would keep the container as it
  was made. In Posture 2, undo step 2's edit of the override first, as step 5 does, then, where the
  retired-key file holds that one key:

  ```bash
  sudo sh -c 'cd /etc/shekel/secrets \
      && cat totp_encryption_key_old > totp_encryption_key && rm totp_encryption_key_old'; echo "exit=$?"
  ```

  No ciphertexts have been mutated yet, so the application returns to its previous state, but for a
  two-factor setup finished since step 3: its secret is under the new key, and that user's MFA is
  reset with `scripts/reset_mfa.py`.

If something goes wrong DURING step 4 (e.g. the script crashes mid-run):

- The script commits once at the end, so a crash leaves the table in its previous state. Re-run the
  script after fixing the underlying issue. Any rows it had not yet processed are still encrypted
  under the retired key; the next run picks up where it left off, and rows it had already migrated
  are detected as `already current` and skipped.

If something goes wrong after step 4 completes:

- The retired key is still in `TOTP_ENCRYPTION_KEY_OLD`, so the application can still decrypt under
  either key. Decide whether to roll back to the previous primary (move the retired key back to
  `TOTP_ENCRYPTION_KEY` and re-run the script in reverse -- in this case, the previously-current
  rows will be detected as "needing rotation" and re-wrapped under the old key) or accept the new
  primary as the steady state.

Measured 2026-12-16 in Posture 2 on the stack "Rotating SECRET_KEY" names, with a user enrolled in
two-factor who signed in by password and code after step 3, the secret still under the retired key,
and after step 5, under the new key alone. Step 3 and step 5 each left the app down about six
seconds while the deploy ran. With one row under a key the stack did not hold, step 4 printed
`Rotated 2; already current 0; skipped 1.` and exited 2; after that user's `scripts/reset_mfa.py` it
printed `Rotated 0; already current 2; skipped 0.` and exited 0, and in the migrate service it
exited 1. The rollback before step 4, and a rotation begun over one still in progress, each kept the
user's sign-in working too. The files were then the operating user's, and their blocks ran without
root: as root, on files laid out as above, step 2's block, its append and the rollback's were
measured 2026-12-22 in a throwaway container, each `exit=0` with owner, group and mode kept, and a
second run of step 2's block was refused with `exit=1`.

### Rotating APP_ROLE_PASSWORD and OWNER_ROLE_PASSWORD

A login's password is set in one place, the database container's provisioning script,
`deploy/postgres/provision_roles.sh` (ruling#3413), which reads it where that container holds it:
the file in Posture 2, the container's environment in Posture 1. So a rotation writes the new value
there, runs the script, and then brings up the service that logs in with it. Run from the directory
that holds the compose files: `/etc/shekel` (Posture 2), where each `docker compose` command takes
`sudo`, or `/opt/shekel` (Posture 1).

1. **Write the new value where the database container reads it.**

   - **Posture 2:** write the file in place, the value never printed:

     ```bash
     # or owner_role_password
     python3 -I -c 'import secrets; print(secrets.token_urlsafe(32), end="")' \
         | sudo tee /etc/shekel/secrets/app_role_password > /dev/null; echo "exit=$?"
     ```

     `tee` rewrites the file that is there, so it keeps its mode (0644) and the database container,
     which mounted that file, reads the new value. A file replaced by a rename (`mv`, or an editor
     that saves that way) stays unseen there until the container restarts.

   - **Posture 1:** generate a value
     (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), put it in `.env`'s
     `APP_ROLE_PASSWORD` (or `OWNER_ROLE_PASSWORD`), and make the database container again so its
     environment holds it: `docker compose up -d --wait db`. That restarts the database; the app
     reconnects.

   The script refuses a password shorter than 16 characters; a URL-safe one is needed because each
   entrypoint puts it in a database URL unencoded.

2. **Set it in the database:**

   ```bash
   docker exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh
   ```

   It sets every login's password from what the container holds and, on a database it already ran
   on, changes nothing else: it ends
   `NOTICE: shekel_owner and shekel_app provisioned; 0 object(s) handed to shekel_owner.`, and in
   production names `postgres_exporter` with them.

3. **Bring up the service that logs in with it.**

   - **The web login's:** in Posture 2, `docker restart shekel-prod-app`, which runs no deploy; the
     entrypoint reads the file at every start. In Posture 1, `docker compose up -d`, which makes the
     migrate and app containers again with their new environment, the deploy first. From step 2
     until then the running app's new connections are refused: its `/health` answered 500 in that
     window (measured 2026-11-13, Posture 1).
   - **The owner's:** nothing holds it between deploys. In Posture 2 the next deploy, or the next
     maintenance script in the migrate service, reads the file. In Posture 1 a
     `docker compose run ... migrate` makes its container from `.env` as it is now, and the next
     `docker compose up -d` makes the deploy's again.

4. **Verify** each login, each in a one-shot container of its own service:

   ```bash
   docker compose run --rm --no-deps --pull never app sh -c \
       'psql "$DATABASE_URL_APP" -Atc "SELECT current_user"'     # → shekel_app
   docker compose run --rm --no-deps --pull never migrate sh -c \
       'psql "$DATABASE_URL" -Atc "SELECT current_user"'         # → shekel_owner
   ```

Measured 2026-11-13 in Posture 1 on a throwaway stack from card step#2166's branch, both passwords
at once: step 1 made the database container again and left the app's, step 2 ended as above, the
app's `/health` answered 500 until step 3, and step 4 printed each login. Posture 2 was measured
2026-11-12, the file written in place and step 3's restart.

### Rotating the monitoring exporter's password

Production's alone, as the two above are rotated in Posture 2: write the file in place, run the
script, restart the service that logs in with it.

```bash
python3 -I -c 'import secrets; print(secrets.token_urlsafe(32), end="")' \
    | sudo tee /etc/shekel/secrets/postgres_exporter_password > /dev/null; echo "exit=$?"
docker exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh
docker restart shekel-postgres-exporter && sleep 2
docker exec shekel-postgres-exporter wget -qO- http://127.0.0.1:9187/metrics | grep '^pg_up'
```

It must print `exit=0`, the script's line naming `postgres_exporter`, the container's name, then
`pg_up 1`. Until the restart the exporter logs in with the password it started with and answers
`pg_up 0`; Shekel itself never uses this login. (Measured 2026-12-22 on throwaway containers of both
pins, PostgreSQL 19.0 and the exporter's v0.21.1.)

### Rotating POSTGRES_PASSWORD

Nothing logs in with the superuser's password. Every command that acts as the superuser (the
backups, the dump `shekel-deploy` takes, a restore, the provisioning script) runs in the database
container over its own socket, which asks no password, and no other service is given it
(ruling#3412). It matters only to a login over the network, an operator's break-glass session. So a
rotation changes it in the database and where it is kept, and restarts no service. The image reads
`POSTGRES_PASSWORD` only when it makes a cluster on an empty volume, so the kept value and the
database's can part unseen: change both together.

- **Posture 2:** write the file in place, then set the database from it:

  ```bash
  python3 -I -c 'import secrets; print(secrets.token_urlsafe(32), end="")' \
      | sudo tee /etc/shekel/secrets/postgres_password > /dev/null; echo "exit=$?"
  docker exec -i shekel-prod-db psql -U shekel_user -d shekel -v ON_ERROR_STOP=1 --no-psqlrc <<'SQL'
  \set password `cat /run/secrets/postgres_password`
  ALTER ROLE shekel_user PASSWORD :'password';
  SQL
  ```

- **Posture 1:** generate a value, put it in `.env`'s `POSTGRES_PASSWORD`, make the database
  container again so its environment holds it (`docker compose up -d --wait db`, which restarts the
  database), then:

  ```bash
  docker exec -i shekel-prod-db psql -U shekel_user -d shekel -v ON_ERROR_STOP=1 --no-psqlrc <<'SQL'
  \getenv password POSTGRES_PASSWORD
  ALTER ROLE shekel_user PASSWORD :'password';
  SQL
  ```

Each prints `ALTER ROLE`. The value crosses into psql from the file or the container's environment,
never a command line.

Measured 2026-11-13 on the throwaway stack above: after the Posture 1 form, and after the Posture 2
form read from a file in the database container, a network login as `shekel_user` with the new
password connected, and one with another password was refused (`password authentication failed`).

### Rotating the deploy's alert token

`ntfy_token` is the token of the ntfy account `shekel-deploy`, which may only post to the topic
`alerts` (ruling#5544). Nothing else reads it. Rotate it by deleting the account, which ends its
token at once, and making it again. First:

```bash
docker exec ntfy ntfy user del shekel-deploy
```

Then the account and its token, written straight into root's file and never shown, and a test sent
with it. The account's password is random and kept nowhere, since only the token is used:

```bash
NTFY_PASSWORD=$(openssl rand -hex 32) \
    docker exec -e NTFY_PASSWORD ntfy ntfy user add shekel-deploy \
    && docker exec ntfy ntfy access shekel-deploy alerts write-only \
    && docker exec ntfy ntfy token add --label=shekel-deploy shekel-deploy 2>&1 \
    | grep -oE 'tk_[a-z0-9]+' | sudo install -m 0600 /dev/stdin /etc/shekel/secrets/ntfy_token
sudo grep -cE '^tk_[a-z0-9]{29}$' /etc/shekel/secrets/ntfy_token
sudo sed 's/^/Authorization: Bearer /' /etc/shekel/secrets/ntfy_token \
    | curl -fsS -o /dev/null -H @- -H 'Title: Shekel deploy token' -d 'A test of the new token.' \
    https://ntfy.saltyreformed.com/alerts; echo "exit=$?"
```

It must print `1`, then `exit=0`, and the phone shows the test. A deploy that finds no file skips
each alert with a `WARN` line. (Measured 2026-12-22 on a throwaway ntfy of production's version:
once the account was deleted its token was refused everything.)

## Disaster Recovery: Reconstructing Secrets

If the host is lost and must be rebuilt from scratch (the whole sequence is
`docs/runbook/7_troubleshooting.md` 7.3, "Complete disaster recovery"):

1. **Reconstruct the secrets store** for your posture:

   - **Posture 1 (env-backed):** rebuild `.env` using `.env.example` as a template:
     - `SECRET_KEY`: generate a new one. Users will need to log in again.
     - `TOTP_ENCRYPTION_KEY`: if you have the original key backed up (see recommendation below), use
       it. If not, generate a new one and all users must re-enroll MFA.
     - `POSTGRES_PASSWORD`, `OWNER_ROLE_PASSWORD` and `APP_ROLE_PASSWORD`: generate new. A backup
       holds no login or password (it is taken `--no-owner --no-privileges`), and the new cluster's
       first boot makes the superuser from the first and both logins from the next two
       (`deploy/postgres/provision_roles.sh`).
     - All other variables have defaults or are non-sensitive.

   - **Posture 2 (file-backed):** restore `/etc/shekel/secrets/`, from the homelab's backups or your
     encrypted tarball, extracting it as root (`sudo tar -xzf -`) so each file keeps its owner and
     group (the app's two are group 65520), and give any file the group and mode Posture 2's table
     names where it did not keep them. `.env` is restored beside it. If the backup is lost too, make
     each value new as Posture 1's list above says, and write it to its file with that group and
     mode.

2. **Start the application** on its empty database volume, whose first boot makes the superuser and
   every login whose password the database container holds:

   ```bash
   docker compose up -d      # in /etc/shekel, with sudo
   ```

3. **Restore the database** (`docs/runbook/3_backup_and_restore.md` 3.2), which hands the restored
   objects to the owner and runs the deploy before the app serves again.

### Recommendation: Back Up the secrets store

The homelab's two nightly backups, each encrypted, hold production's `/etc/shekel`, `.env` and
`secrets/` with it (`docs/runbook.md` 1, Schedule). A backup of your own depends on your posture:

```bash
# Posture 1 (env-backed) -- back up the .env file.  Add to the
# backup cron job (after the database backup):
cp /opt/shekel/.env /mnt/nas/backups/shekel/env_backup

# Posture 2 (file-backed) -- back up the secrets directory.  Encrypt
# at rest because the tarball is the master credential bundle.
sudo tar -czf - -C /etc/shekel secrets | \
    gpg --encrypt --recipient backup-key \
    > /mnt/nas/backups/shekel/secrets-$(date +%Y%m%d).tar.gz.gpg
```

Either backup serves as the recovery source for step 1 above.

### Recommendation: Document Secrets in a Password Manager

Create a secure note in your password manager with:

- `SECRET_KEY` value
- `TOTP_ENCRYPTION_KEY` value
- `POSTGRES_PASSWORD` value
- `OWNER_ROLE_PASSWORD` value
- `APP_ROLE_PASSWORD` value
- The monitoring exporter's password, in production
- Date each secret was last rotated
- Posture in use (env-backed vs. file-backed)

This is the fastest disaster recovery path: copy values from the password manager into either a
fresh `.env` file or fresh secret files under `/etc/shekel/secrets/`, depending on the posture you
are restoring to.
