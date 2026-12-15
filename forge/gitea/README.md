# Shekel's forge: Gitea on this host

Gitea holds Shekel's code on this machine, so no outside company can hide it (ruling plan#4359).
This folder is its whole setup: the compose file, Gitea's settings (`config/app.ini`) and this
runbook. Gitea and its PostgreSQL (ruling plan#4434) are reachable from this host alone.

The host runs this folder from a clone of Shekel's repository of its own, never from a session's
worktree (ruling plan#4435). The files on the host are the repository's files, not a copy: a change
lands here by a pull request, then reaches the host by a fetch and a restart, and a hand edit on the
host shows in `git status`.

## Where everything lives

| Path | What | Owner |
|------|------|-------|
| `/opt/docker/gitea/shekel/` | The clone, detached at `origin/dev` | `josh` |
| `/opt/docker/gitea/data/` | Gitea's repositories, settings it stores, logs of its jobs | uid 1100, 0700 |
| `/opt/docker/gitea/secrets/` | `secret_key`, `internal_token`, `jwt_secret`, each 0400 | uid 1100, 0700 |
| `/opt/docker/gitea/gitleaks/` | The secret check's `gitleaks`, a pinned static build | `josh` |
| `/opt/docker/backups/gitea/` | The nightly copies (Backups, below) | `root`, 0700 |
| Docker volume `gitea-pgdata` | The database's files | the image's `postgres` |
| Docker volume `gitea-pgsocket` | The database's socket, the one door to it | the image's `postgres` |

Gitea runs as uid 1100, which no account on the host or in the image holds, so its files are not the
sessions' user's. `data/` carries a `.nobackup` marker, which both restic jobs honour
(`--exclude-if-present`): a copy of a running Gitea is not a backup, and the nightly copy is
(Backups, below).

`SECRET_KEY` encrypts each account's second factor: lose it and every second factor is lost. The
secrets folder rides in the nightly off-site snapshot of `/opt/docker`.

## What can reach it

- **Gitea** listens on `http://127.0.0.1:3000` and nowhere else: not on the LAN address, not from
  another Docker network, and not through nginx or the Cloudflare tunnel. Its own SSH server never
  starts; git pushes over HTTP with a token.
- **The database** has no network. It listens on no TCP port, only on its socket in
  `gitea-pgsocket`, which only Gitea's container mounts, so it needs no password.
- **Reverse-proxy authentication stays off**, each of its switches written `false` in
  `config/app.ini`. CVE-2026-20896 (CVSS 9.8, exploited in the wild) was that login in Gitea's
  Docker image trusting any proxy. If remote access is ever wanted, it goes through Cloudflare
  Access in front of Gitea's own login, as the tracker's board does, never through that setting.

## Set it up on a fresh host

1. The clone, as `josh`. Only the root's files and `forge/` are checked out:

   ```bash
   mkdir -p /opt/docker/gitea
   git clone --filter=blob:none --sparse git@github.com:shekel-budget/Shekel.git \
       /opt/docker/gitea/shekel
   git -C /opt/docker/gitea/shekel sparse-checkout set forge
   git -C /opt/docker/gitea/shekel switch --detach origin/dev
   ```

   The secret check's `gitleaks`, which the compose file mounts read-only into Gitea:

   ```bash
   /opt/docker/gitea/shekel/forge/gitea/secret-check/install-gitleaks.sh /opt/docker/gitea/gitleaks
   ```

2. Josh, with `sudo`: the folders Gitea owns, and the marker that keeps the live folder out of the
   snapshots.

   ```bash
   sudo install -d -o 1100 -g 1100 -m 0700 /opt/docker/gitea/data /opt/docker/gitea/secrets
   sudo install -o 1100 -g 1100 -m 0444 /dev/null /opt/docker/gitea/data/.nobackup
   ```

3. The secrets, written by Gitea's own image as uid 1100, so no secret passes through a file or a
   terminal the sessions' user can read. A secret that exists is never overwritten
   (`set -o noclobber`): a new `SECRET_KEY` would lose every second factor.

   ```bash
   for name in SECRET_KEY INTERNAL_TOKEN JWT_SECRET; do
       file=$(echo "$name" | tr 'A-Z' 'a-z')
       docker run --rm --network none --user 1100:1100 \
           -v /opt/docker/gitea/secrets:/secrets \
           --entrypoint sh gitea/gitea:28.4.0-rootless \
           -c "set -o noclobber; umask 0377; /app/gitea/gitea generate secret $name > /secrets/$file"
   done
   ```

4. The database's volume, made outside the compose file so `docker compose down -v` cannot delete
   it, then the stack:

   ```bash
   docker volume create gitea-pgdata
   cd /opt/docker/gitea/shekel/forge/gitea && docker compose up -d
   ```

5. Check it: Gitea answers on `127.0.0.1` alone.

   ```bash
   curl -fsS http://127.0.0.1:3000/api/healthz      # "status": "pass"
   lan=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
   curl -sS -m 5 "http://$lan:3000/"; echo "exit $?"   # refused: exit 7
   ```

6. The two accounts (below).

7. Each repository: the secret check goes in before its first push (below).

## The two accounts

**Josh's administrator.** Josh makes it himself, in a terminal of his own: never through a session,
and never with a session's `!`, which puts the output in its transcript. The command prints a
temporary password.

```bash
docker exec -it gitea gitea admin user create --admin --username josh --email EMAIL \
    --random-password --random-password-length 32 --must-change-password
```

He signs in at <http://127.0.0.1:3000>, sets a new password, keeps it in his password manager and
adds a second factor (Settings, Security). The account mints no access token, and git and the API
refuse a password (`ENABLE_BASIC_AUTHENTICATION = false`), so his login works in the web page alone.
Under Site Administration, Configuration, Settings, "Disable Gravatar" keeps avatar pictures from
asking gravatar.com about addresses.

**The sessions' account, `shekel-session`.** A Bot account: it has no password and cannot sign in to
the web page, and it is restricted, so it sees only the repositories it is added to. It is no
administrator, and the creation limit of 0 (`config/app.ini`) bars it from making a repository, so
only an administrator makes one, and puts the secret check in it before its first push (below).
Gitea's command line makes it, which needs Docker access, not a Gitea login, and writes its token
straight into a file only `josh` reads, never to a terminal:

```bash
docker exec gitea gitea admin user create --username shekel-session \
    --email shekel-session@forge.invalid --fullname "Shekel sessions" --user-type Bot --restricted
umask 077; mkdir -p ~/.config/shekel-forge
tok=$(docker exec gitea gitea admin user generate-access-token --username shekel-session \
    --token-name sessions --scopes write:repository --raw)
(set -o noclobber; printf 'username=shekel-session\npassword=%s\n' "$tok" \
    > ~/.config/shekel-forge/credential); unset tok
git config --global 'credential.http://127.0.0.1:3000.helper' \
    '!f() { test "$1" = get && cat "$HOME/.config/shekel-forge/credential"; }; f'
```

The helper answers for Gitea's address alone and only reads: git's `store` helper would also erase
the file after a refused sign-in. Josh adds `shekel-session` to each repository it works as a
collaborator with **Write**, never Admin.

**What its token may do** (measured 2026-12-14 on a scratch repository): `write:repository` alone
pushes, opens a pull request and merges one. A comment on a pull request needs `write:issue`, which
it does not hold. Refused, each with 403: adding or reading branch protection, changing the
repository's settings, adding a collaborator, deleting the repository, the admin API, creating a
repository or an organization. With an `all`-scope token in place of its own, the account itself was
still refused creating a repository (the creation limit), the admin API (no administrator) and an
organization, and it cannot mint itself a token (that needs a password, and it has none).

**To replace the token**, mint a new one as above under a new `--token-name` and write it over the
file (`rm` it first: `noclobber` refuses an existing one). Gitea's command line deletes no token, so
delete the old one in the database, then restart Gitea, which forgets the tokens it has cached as
good (measured: the deleted token was refused after the restart):

```bash
docker exec gitea-db psql -U gitea -d gitea -c \
    "delete from access_token where name = 'OLD_NAME' returning name"
docker restart gitea
```

**What these accounts cannot stop.** Every session runs as `josh`, who is in the `docker` group, and
Docker access is root on this host: a session can run Gitea's command line, as the commands above
do, or read Gitea's files. The accounts bind what goes through Gitea, which is what guards against a
mistake; plan#4360 takes sessions out of the `docker` group, and Gitea's files are already another
user's (uid 1100) for that day.

## The secret check

A push whose new commits or tags hold a secret is refused (rulings plan#4437, plan#4461).
`secret-check/pre-receive.sh` says how in its header; in short:

- **What it reads:** each commit the push brings that no branch or tag already reaches, its own
  changes, a merge's included (a conflict resolved by hand); and each such commit and annotated tag
  itself, its message and the headers above it, as `git cat-file -p ID` prints them. Commits and
  tags Gitea already holds are never read again. A push naming a blob or a tree directly, by a tag
  or a ref outside `refs/heads/`, is refused, since neither scan reads one (measured 2026-12-14: a
  blob holding a key, as a tag, as an annotated tag's target, under `refs/notes/` and
  `refs/probe/`).
- **By what:** gitleaks 8.30.1 with Shekel's `.gitleaks.toml` and the list of findings already in
  Shekel's history (`secret-check/known-findings`), both read from this clone, never from the push,
  so a push cannot loosen its own check: rules, an ignore file, git attributes or a `gitleaks:allow`
  comment that a push carries count for nothing.
- **Fails closed:** a scan that does not run in full refuses the push. gitleaks itself passes one
  whose git failed, so the check also reads git's own trace; and it skips a message it takes for an
  archive or cannot read, so the check also requires its count of the bytes it read to be every byte
  of every commit and tag.
- **Every door:** a push over HTTP, a push for review (`refs/for/BRANCH`) and a file written through
  Gitea's API, which Gitea pushes into the repository itself, were each refused holding a key; a
  pull request's merge, pushed the same way, passed with the check in place (measured 2026-12-14). A
  key in a commit's message, pushed or written through the file API, and in an annotated tag's
  message, pushed, was refused too, and a clean commit and tag passed (measured 2026-12-14). Wikis,
  which are git repositories of their own with no check in them, are off, and so are releases, whose
  notes and files Gitea keeps outside git (`config/app.ini`, ruling plan#4462): the sessions' token
  is refused listing, reading and making a release (403), and tags still push and list (measured
  2026-12-14).
- **Not read:** a file git counts as binary, and a tag made through Gitea's tag API, which Gitea
  writes into the repository with no push, so with no check (measured 2026-12-14: a key in its
  message passed; question plan#4468). The sessions' token can write both.

**Put it in a repository** as soon as Josh makes one, before its first push:

```bash
docker exec gitea /srv/shekel/forge/gitea/secret-check/install-hook.sh \
    /var/lib/gitea/git/repositories/OWNER/NAME.git
```

That writes `hooks/pre-receive.d/secret-check`, a shim running the check from this clone. Gitea runs
every executable file in that folder and **skips one that is not executable without a word**, which
would pass every push unchecked: the script reads its shim back, and the weekly restore test pushes
a planted secret and requires the refusal (ruling plan#4436). `gitea admin regenerate hooks`
rewrites `hooks/pre-receive` and `pre-receive.d/gitea` and leaves the shim alone (measured
2026-12-14).

**Check it by hand** on a scratch repository, as the sessions' account: a commit holding a made-up
key (`AKIA` and sixteen letters from A-Z and 2-7) is refused with `secret check:` and its rule,
redacted, and so are a commit and an annotated tag whose messages hold one; a commit without one
passes.

**A refused push:** take the secret out of every commit that holds it (an amend, or an interactive
rebase for an older commit), or reword the commit or tag whose message holds it, then push again.
One that is no secret goes by a pull request into `dev` that changes Shekel's `.gitleaks.toml` or
adds the finding to `secret-check/known-findings` as `gitleaks` prints its fingerprint:
`COMMIT:FILE:RULE:LINE` for a commit's changes, `ID.msg:RULE:LINE` for a commit or tag itself. That
pull request is pushed without the refused commit; once this clone takes it (below), the push
passes.

**gitleaks's version** is pinned in `secret-check/install-gitleaks.sh`, with the sha256 its release
publishes, and CI installs the same build. A new one is a pull request moving both; then run the
installer as in step 1 of the setup. Nothing watches for gitleaks's releases.

## Backups

Gitea must be stopped to be copied whole (ruling plan#4436), so two timers run the scripts in
`backup/`, each failure alerting through `notify-failure@`:

- **Nightly at 01:40** (`gitea-backup.timer`): `backup.sh` stops Gitea, dumps its database, makes a
  reflink copy of `data/` and starts Gitea again, a few seconds in which a push fails and is retried
  (measured 2026-12-14: Gitea stopped cleanly in 0.2 s and answered 3 s after starting). Then it
  lists every repository's refs in the copy. Each copy is `/opt/docker/backups/gitea/STAMP/`
  (`gitea.dump`, `data/`, `refs`), the newest three kept, and restic takes them at 02:00 and 02:45,
  with `secrets/` beside them.
- **Weekly on Sundays at 05:30** (`gitea-restore-check.timer`): `restore-check.sh` restores the
  newest copy and the secrets from the off-site repository, and requires the copy to be under 48
  hours old and the secrets to equal the live ones. Then `check-copy.sh` stands a throwaway Gitea
  and PostgreSQL up on it with no network, and requires `git fsck` to pass in every repository, the
  refs to equal the copy's list, the dump to load, Gitea to answer its health check and pass four
  named `gitea doctor check` checks, and, in every repository, a clean commit to push and a made-up
  key to be refused by the secret check.

What the checks catch, each measured 2026-12-14 on a copy broken for it: a corrupt object
(`git fsck`), refs that moved, a truncated dump, a secret Gitea cannot read (no health check), and a
secret check that does not run because its shim or Gitea's own `hooks/pre-receive` lost its
executable bit. git skips either hook without a word, and `gitea doctor check`'s hook check passed
both: only the made-up key's push found them.

Installed 2026-12-14: the first copy stopped Gitea for 2.4 s, and restored from the off-site
repository it passed every check of the weekly test, in 15 s.

**Install them**, Josh, with `sudo`, once and again after any change to a unit:

```bash
sudo install -m 0644 -t /etc/systemd/system \
    /opt/docker/gitea/shekel/forge/gitea/backup/gitea-{backup,restore-check}.{service,timer}
sudo systemctl daemon-reload
sudo systemctl enable --now gitea-backup.timer gitea-restore-check.timer
systemctl list-timers 'gitea-*'
```

The units run as root, and run the scripts from this clone, so a script's change needs no install.
The clone is `josh`'s, as is `/opt/docker/scripts/`, whose scripts the host's other backup units run
as root: who may change what root runs is plan#4360's to decide.

**By hand:** `sudo systemctl start gitea-backup.service` makes a copy now, as before an upgrade;
`sudo systemctl start gitea-restore-check.service` runs the test;
`journalctl -u gitea-restore-check.service -n 30` shows how a run went. `check-copy.sh COPY SECRETS`
runs the test's checks on a copy restored somewhere else. It refuses one under
`/opt/docker/backups/`, since the throwaway Gitea writes into the copy it checks.

## Take a change that landed in `dev`

```bash
git -C /opt/docker/gitea/shekel fetch origin dev
git -C /opt/docker/gitea/shekel switch --detach origin/dev
cd /opt/docker/gitea/shekel/forge/gitea && docker compose up -d --force-recreate gitea
```

`--force-recreate`: Gitea reads `config/app.ini` only when it starts, and a plain `up -d` starts
nothing when the compose file is unchanged (measured 2026-12-14). The secret check's files and rules
take effect with the switch alone, since Gitea reads them from this clone at each push.

`git -C /opt/docker/gitea/shekel status` names any file edited on the host by hand: put it back
(`git restore`) or land it by a pull request.

## Updates

`update-stack.sh` never applies an update to Gitea or its database (its `EXTERNAL` list): an upgrade
is a pull request moving a pin in `docker-compose.yml`. wud's labels there tell Josh when a new
release is out.
