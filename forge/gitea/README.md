# Shekel's forge: Gitea on this host

Gitea holds Shekel's code on this machine, so no outside company can hide it (ruling#4359). This
folder is its whole setup: the compose file, Gitea's settings (`config/app.ini`) and this runbook.
Gitea and its PostgreSQL (ruling#4434) are reachable from this host alone.

The host runs this folder from a clone of Shekel's repository of its own, never from a session's
worktree (ruling#4435). The files on the host are the repository's files, not a copy: a change lands
here by a pull request, then reaches the host by a fetch and a restart, and a hand edit on the host
shows in `git status`.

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

On a host rebuilt after a loss, follow "After losing the host" instead: step 3 below makes new
secrets, and a new `SECRET_KEY` loses every second factor.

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
   /opt/docker/gitea/shekel/forge/ci-inputs/install-tools.sh /opt/docker/gitea/gitleaks gitleaks
   ```

2. Josh, with `sudo`: the folders Gitea owns, and the marker that keeps the live folder out of the
   snapshots.

   ```bash
   sudo install -d -o 1100 -g 1100 -m 0700 /opt/docker/gitea/data /opt/docker/gitea/secrets
   sudo install -o 1100 -g 1100 -m 0444 /dev/null /opt/docker/gitea/data/.nobackup
   ```

3. The secrets, written by Gitea's own image, the one the compose file pins, as uid 1100, so no
   secret passes through a file or a terminal the sessions' user can read. A secret that exists is
   never overwritten (`set -o noclobber`): a new `SECRET_KEY` would lose every second factor. Each
   is made before its file, so a `generate` that fails leaves no empty file to refuse a retry.

   ```bash
   (set -eo pipefail
    image=$(docker compose -f /opt/docker/gitea/shekel/forge/gitea/docker-compose.yml \
        config --format json | jq -er .services.gitea.image)
    for name in SECRET_KEY INTERNAL_TOKEN JWT_SECRET; do
        file=$(echo "$name" | tr 'A-Z' 'a-z')
        docker run --rm --network none --user 1100:1100 \
            -v /opt/docker/gitea/secrets:/secrets --entrypoint sh "$image" -c \
            "set -e; umask 0377; s=\$(/app/gitea/gitea generate secret $name); test -n \"\$s\"
             set -o noclobber; printf '%s' \"\$s\" > /secrets/$file"
    done)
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

6. The accounts (below).

7. Each repository: the sessions' account and the tag rule go in before its first push (below). The
   secret check already runs in it.

## The accounts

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
administrator, and the creation limit of 0 (`config/app.ini`) bars it from making a repository, a
fork included, so only an administrator makes one, and gives it the tag rule before its first push
(below). Gitea's command line makes it, which needs Docker access, not a Gitea login, and writes its
token straight into a file only `josh` reads, never to a terminal:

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
the file after a refused sign-in. Josh adds `shekel-session` to every repository as a collaborator
with **Write**, never Admin: the weekly restore test pushes as it in each one, and fails on a
repository it cannot write (ruling#4605).

**What its token may do** (measured 2026-12-14 on a scratch repository): `write:repository` alone
pushes, opens a pull request and merges one. A comment on a pull request needs `write:issue`, which
it does not hold. Refused, each with 403: adding or reading branch protection, changing the
repository's settings, adding a collaborator, deleting the repository, the admin API, creating a
repository or an organization. With an `all`-scope token in place of its own, the account itself was
still refused creating a repository (the creation limit), the admin API (no administrator) and an
organization, and it cannot mint itself a token (that needs a password, and it has none).

A fork is a repository too, and carries no tag rule. Without
`ALLOW_FORK_WITHOUT_MAXIMUM_LIMIT = false` (`config/app.ini`) the limit does not count one: on a
throwaway Gitea with that setting off, the token forked a repository into the account's own name and
made a tag there that the first one's rule refused it (measured 2026-12-23). With it, the live Gitea
refused the token every way to make a repository: a fork into its own name (403), the API's create
and import, and a push to one that does not exist; a repository made from a template was refused on
a throwaway, by the same limit (measured 2026-12-16). An administrator can still fork: the fork
takes the sessions' account and the tag rule as any new repository does.

**To replace the token**, mint a new one as above under a new `--token-name` and write it over the
file (`rm` it first: `noclobber` refuses an existing one). Gitea's command line deletes no token, so
delete the old one in the database, then restart Gitea, which forgets the tokens it has cached as
good (measured: the deleted token was refused after the restart):

```bash
docker exec gitea-db psql -U gitea -d gitea -c \
    "delete from access_token where name = 'OLD_NAME' returning name"
docker restart gitea
```

**The filler's account, `shekel-ci-filler`.** The program that fetches CI's inputs beforehand
(`forge/ci-inputs/filler.py`) reads each pushed commit as this one, so it holds no token that can
write: another restricted Bot account, whose token has the scope `read:repository` alone. Josh runs
this in a terminal of his own, before `forge/ci-inputs/install.sh apply`, which asks for both files:

```bash
docker exec gitea gitea admin user create --username shekel-ci-filler \
    --email shekel-ci-filler@forge.invalid --fullname "Shekel CI filler" --user-type Bot --restricted
sudo install -d -m 0755 /etc/shekel-ci-inputs
tok=$(docker exec gitea gitea admin user generate-access-token --username shekel-ci-filler \
    --token-name filler --scopes read:repository --raw) &&
    printf 'username=shekel-ci-filler\npassword=%s\n' "$tok" |
    sudo install -m 0600 /dev/stdin /etc/shekel-ci-inputs/gitea; unset tok
echo 'REPOSITORIES=http://127.0.0.1:3000/OWNER/NAME.git http://127.0.0.1:3000/josh/scratch.git' |
    sudo install -m 0644 /dev/stdin /etc/shekel-ci-inputs/filler.env
```

`OWNER/NAME` is the repository CI runs on, and `josh/scratch` the one the inputs' proof pushes to
(`forge/ci-inputs/README.md`). In each, Josh adds the account as a collaborator with **Read**
(Settings, Collaborators). Gitea adds one with Write, so add it first, then set Read on its own row:
the row already there is `shekel-session`'s, which stays at **Write**. The two were swapped from
2026-12-17 to 2026-12-19, and Gitea refused the sessions' pushes. To follow another repository, or
after replacing the token as above, write the file again and run `install.sh apply`, which starts
the filler on it.

The account holds a second token, `scheduled-checks`, of the same scope: the daily read of the
copy's scheduled runs (`forge/scheduled-checks/README.md`, "Before apply"). Each is replaced alone.

**What these accounts cannot stop.** Every session runs as `josh`, who is in the `docker` group, and
Docker access is root on this host: a session can run Gitea's command line, as the commands above
do, or read Gitea's files. The accounts bind what goes through Gitea, which is what guards against a
mistake; step#4360 takes sessions out of the `docker` group. Gitea's data and secrets are already
another user's (uid 1100) for that day, but not the check it runs at every push: `/opt/docker/gitea`
itself, the clone (`pre-receive.sh`, `gitleaks.toml`, `known-findings`) and
`/opt/docker/gitea/gitleaks/` are `josh`'s (measured 2026-12-15), so a session without Docker could
still loosen the check, or change the code Gitea runs as uid 1100. Who owns them is step#4360's to
decide.

## The secret check

A push whose new commits or tags hold a secret is refused, and so is one whose ref names or push
options hold one (ruling#4437, ruling#4461, ruling#4621). So is every push a CI job makes
(ruling#4773). `secret-check/pre-receive.sh` says how in its header; in short:

- **Who may push:** an account, and nothing else. This computer fetches from the internet what the
  branches here name (`forge/ci-inputs/`), so a CI job that could push could make it fetch, and a
  workflow's `permissions` alone would be one edit from allowing it. Gitea names each push's pusher
  to the check by an id: above 0 for an account, below it for Gitea's own users, a CI job's `-2`
  among them. Any other answer, or none, refuses the push. A job that must push one day needs an
  account of its own, by Josh's decision.

- **What a job was refused,** measured 2026-12-16 on a throwaway Gitea 28.4.0 with these settings
  (on SQLite) and the pinned runner, the job's workflow giving it `contents: write`: a push to a new
  branch, to an existing one, for review and to delete one; a file and a patch through the API; a
  branch made or moved through it; and a pull request's update and merge. Each went through before
  the rule, and still does for the sessions' account. Gitea answers the branch made and the update
  with a bare 500, its log holding the reason. A merge the job told to wait for its checks was not
  made; one the sessions' account told to was, as that account, though a job's status set it off. A
  job can still rename a branch and delete one through the API, which run no push and bring no
  commit.

- **What it reads:** each commit the push brings that no branch or tag already reaches, its own
  changes, a merge's included (a conflict resolved by hand); and each such commit and annotated tag
  itself, its message and the headers above it, as `git cat-file -p ID` prints them. Commits and
  tags Gitea already holds are never read again. A push naming a blob or a tree directly, by a tag
  or a ref outside `refs/heads/`, is refused, since no scan reads one (measured 2026-12-14: a blob
  holding a key, as a tag, as an annotated tag's target, under `refs/notes/` and `refs/probe/`). And
  the words the push itself carries: the name of each ref it makes or moves, and each push option
  (`git push -o`), which a push for review (`refs/for/BRANCH`) makes a pull request's title and
  description. Gitea decodes one that starts `{base64}`, and so does the check.

- **By what:** gitleaks 8.30.1 with the check's own rules, `secret-check/gitleaks.toml`, and the
  list of findings already in Shekel's history, `secret-check/known-findings`, both read from this
  clone, never from the push, so a push cannot loosen its own check: rules, an ignore file, git
  attributes or a `gitleaks:allow` comment that a push carries count for nothing. The rules are
  gitleaks's own, less every allowlist naming a path and the global one (ruling#4620; their header
  says what was cut, and why). Shekel's `.gitleaks.toml`, which exempts `.env` files and test files
  from the working-tree scan, is never read: while the check read it, a made-up key passed at 10 of
  12 paths tried, `deploy/.env`, `package-lock.json`, `docs/report.pdf` and `node_modules/` among
  them. With its own rules the live Gitea refused a push of each, as the sessions' account, and of
  the three secrets the cut allowlists of gitleaks's rules had passed (measured 2026-12-15).

- **Fails closed:** a scan that does not run in full refuses the push. gitleaks itself passes one
  whose git failed, so the check also reads git's own trace; and it skips a message it takes for an
  archive or cannot read, so the check also requires its count of the bytes it read to be every byte
  of every commit and tag, and of every ref name and push option. An option that says it is base64
  and cannot be decoded refuses the push.

- **Every door:** a push over HTTP, a push for review (`refs/for/BRANCH`) and a file written through
  Gitea's API, which Gitea pushes into the repository itself, were each refused holding a key; a
  pull request's merge, pushed the same way, passed with the check in place (measured 2026-12-14). A
  key in a commit's message, pushed or written through the file API, and in an annotated tag's
  message, pushed, was refused too, and a clean commit and tag passed (measured 2026-12-14). On the
  live Gitea a key was refused in the name of a branch, of a tag and of a push for review, in
  `-o title=` and in `-o description=`, plain and in base64, and a branch named for one, made
  through Gitea's API, was not made; a clean push with options passed (measured 2026-12-16). A merge
  through the API, whose message Gitea pushes, was refused with a key in it, a squash too (measured
  2026-12-16 on a throwaway Gitea 28.4.0 with these settings). Wikis are off, since nothing here
  uses one, and so are releases, whose notes and files Gitea keeps outside git (`config/app.ini`,
  ruling#4462): the sessions' token is refused listing, reading and making a release (403), and tags
  still push and list (measured 2026-12-14).

- **Not read:** no path is exempt. A file git counts as binary, which the sessions' token can push,
  is not read; nor is a tag made through Gitea's tag API, which Gitea writes into the repository
  with no push, so with no check (measured 2026-12-14: a key in its message passed). The tag rule
  (below) leaves that door to Josh's administrator alone (ruling#4468): a tag he makes in the web
  page is his own act, unread.

- **Not read: text written through Gitea's API with no push**, so no hook runs (ruling#4621). Gitea
  keeps it in its database, and so in the backups. Every write Gitea's API describes was tried with
  the sessions' token (measured 2026-12-16 on a throwaway Gitea 28.4.0 with these settings). Those
  that took a made-up key, the first four of which took text on the live Gitea too:
  - a pull request's title and body, as it is opened or edited, whose old text Gitea keeps;
  - a review, its comments on lines and a reply to one;
  - a commit status: its context, description and address;
  - a branch's new name, when a branch is renamed, the one of these that reaches the repository;
  - the inputs of a workflow started by hand;
  - the message of a merge told to wait for its checks, until Gitea makes the merge, whose push is
    then refused.

  So a secret goes in none of them, and one that did is replaced, as any leaked secret is.

**It runs in every repository**, and nothing is installed in one. Two settings of `config/app.ini`,
under `[git.config]`, name the check as a pre-receive hook. Gitea writes them, as it starts, into
the configuration every git it runs reads, so git runs the check before each push into any
repository. Measured 2026-12-23 on throwaway Giteas 28.4.0 with no file of the check in any
repository: a clean push passed, and a made-up key was refused in a repository just made, through
the file API, in a fork and in a wiki's page (the last two let in for the test).

git before 2.54 knows no such setting, and **passes every push without a word** (measured 2026-12-23
with 2.53). Gitea's image holds 2.54.1. So the container's health check asks git to list the hook,
and a Gitea whose git cannot is never healthy; and the weekly restore test pushes a planted secret
into every repository and requires the refusal (ruling#4436).

**The sessions' account and the tag rule**, Josh, in each new repository's settings before its first
push: under Collaborators, `shekel-session` with Write, and `shekel-ci-filler` with Read where CI
runs; under Tags, a protected tag `*` with `josh` alone allowed (ruling#4468). The rule refuses the
sessions' account a tag at every door: the tag API, a push, deleting a tag and a release that makes
one (measured 2026-12-14 on a throwaway Gitea 28.4.0: each 422, or the push refused with
`Tag NAME is protected`). A site administrator the rule does not name is refused too (measured
2026-12-15). Gitea refuses the rule with no one allowed. The weekly restore test and the checks
after an upgrade require, in each repository, the tag API and a tag push both refused by the rule
(`programs/check-gitea.sh`).

Shekel's own repository, `shekel-budget/Shekel`, took the rule only after its first push
(2026-12-21), which brought `dev`, `main` and its seven existing tags: once the rule is on, only
Josh's administrator makes a tag, and it pushes nothing. The secret check read them all and passed
them.

**A repository whose workflows must not all run** has Actions turned off before its first push
(Settings, Actions, General), since a push starts what it names. Gitea refuses to disable a workflow
while Actions is off (403, to the sessions' account, measured 2026-12-21). Turning Actions on
started none of the workflows pushed before it, so the ones not wanted are disabled right after.

**Check it by hand** on a scratch repository, as the sessions' account: a commit holding a made-up
key (`AKIA` and sixteen letters from A-Z and 2-7) is refused with `secret check:` and its rule,
redacted, and so are a commit and an annotated tag whose messages hold one; a commit without one
passes.

**A refused push:** take the secret out of every commit that holds it (an amend, or an interactive
rebase for an older commit), or reword the commit or tag whose message holds it, then push again. A
finding in `ref-N` is the push's Nth ref's name, and in `option-N` its Nth option: name the ref
otherwise, or reword the option. No list lets one through, a secret or not. A finding in a commit or
tag that is no secret goes by a pull request into `dev` that adds it to
`secret-check/known-findings` as `gitleaks` prints its fingerprint: `COMMIT:FILE:RULE:LINE` for a
commit's changes, `ID.msg:RULE:LINE` for a commit or tag itself. Never by an allowlist in the rules,
nor by a change to Shekel's `.gitleaks.toml`, which the check does not read. That pull request is
pushed without the refused commit; once this clone takes it (below), the push passes.

**The list before the move's first push.** `secret-check/known-findings` holds every finding the
check reads in Shekel's branches and tags on GitHub as they stood on 2026-12-15 (task#4460), each
group reviewed, those in the test files Shekel's `.gitleaks.toml` had exempted among them
(task#4627). A commit made since can hold one too. So once GitHub takes no more pushes, and before
the first push of Shekel into Gitea, the move runs the check over every branch and tag GitHub holds,
in a throwaway repository inside Gitea's own image, from any checkout of Shekel on this host:

```bash
clone=/opt/docker/gitea/shekel
repo=$(git rev-parse --path-format=absolute --git-common-dir)
git --git-dir="$repo" fetch --prune --tags origin
out=$(mktemp)
docker run --rm --pull never --network none --read-only --tmpfs /tmp:exec \
    --security-opt no-new-privileges:true --cap-drop ALL --user "$(id -u):$(id -g)" \
    --volume "$repo:/repo:ro" --volume "$clone:/srv/shekel:ro" \
    --volume /opt/docker/gitea/gitleaks:/srv/gitleaks:ro --env GITEA_PUSHER_ID=1 \
    --entrypoint bash "$(docker inspect --format '{{.Config.Image}}' gitea)" -c '
        mkdir -p "$TMPDIR"
        git init -q --bare /tmp/server.git
        printf "#!/bin/sh\nexec /bin/bash /srv/shekel/forge/gitea/secret-check/pre-receive.sh\n" \
            >/tmp/server.git/hooks/pre-receive
        chmod 0755 /tmp/server.git/hooks/pre-receive
        git --git-dir=/repo push -q /tmp/server.git "^refs/heads/HEAD" \
            "refs/remotes/origin/*:refs/heads/*" "refs/tags/*:refs/tags/*"' >"$out" 2>&1
echo "exit $?"
sed -n -e 's/[[:space:]]*$//' -e 's/^remote: Fingerprint: *//p' "$out" | sort -u
```

The image's `TMPDIR`, `/tmp/gitea`, is a folder Gitea makes as it starts, and without it the check
refuses the push before reading anything (measured 2026-12-15). `GITEA_PUSHER_ID=1` names an account
as the pusher, as Gitea would: without it the check refuses every ref (measured 2026-12-16).
`^refs/heads/HEAD` keeps out `origin/HEAD`, which names `main`'s commit: git matches a push's `^`
against the name pushed to, and `^refs/remotes/origin/HEAD` kept out nothing (measured 2026-12-15,
git 2.54 in Gitea's image and 2.56 on this host).

`exit 0` is a push the check passed: the list holds every finding (so it did on 2026-12-16, once the
check read ref names too). Otherwise each line printed is a finding the list lacks, and `$out` holds
the check's whole answer. One that starts `ref-` is a branch's or tag's name, which no entry lets
through: it is renamed on GitHub first. Each other is reviewed as the list's groups were, and added
with a note by a pull request into `dev`; once this clone takes it (below), the block is run again
until it exits 0. It reads `origin`'s branches and tags alone: a branch that never reached GitHub is
checked when it is pushed into Gitea, as every push is.

**gitleaks's version** is pinned in `forge/ci-inputs/tools.txt`, by its address and the sha256 its
release publishes, and CI installs the same build. A new one is a pull request moving its line
there. It also replaces everything below the header of `secret-check/gitleaks.toml` with that
release's `config/gitleaks.toml`, less the allowlists the header names, and lists in
`known-findings` each finding the check makes of the file's own new lines, by the commit that adds
them, as it lists the one 8.30.1's rules make of themselves. Then run the installer as in step 1 of
the setup. Renovate proposes each new release (`forge/updates/renovate.yaml`).

## Backups

Gitea must be stopped to be copied whole (ruling#4436), so two timers run the scripts in
`programs/`, each failure alerting through `notify-failure@`:

- **Nightly at 01:40** (`gitea-backup.timer`): `backup.sh` stops Gitea, dumps its database, makes a
  reflink copy of `data/` and starts Gitea again, a few seconds in which a push fails and is retried
  (measured 2026-12-14: Gitea stopped cleanly in 0.2 s and answered 3 s after starting). Then it
  lists every repository's refs in the copy. Each copy is `/opt/docker/backups/gitea/STAMP/`
  (`gitea.dump`, `data/`, `refs`), the newest three kept, and the night's two restic snapshots, from
  02:00, take them, with `secrets/` beside them.
- **Weekly on Sundays at 05:30** (`gitea-restore-check.timer`): `restore-check.sh` restores the
  newest copy and the secrets from the off-site repository, and requires the copy to be under 48
  hours old and the secrets to equal the live ones. Then `check-copy.sh` stands a throwaway Gitea
  and PostgreSQL up on it with no network, and requires `git fsck` to pass in every repository, the
  refs to equal the copy's list, the dump to load, Gitea to answer its health check and pass four
  named `gitea doctor check` checks, and, in every repository, as `shekel-session` with a token made
  in the throwaway (ruling#4605), a clean commit to push, a tag on it to be refused by the tag rule
  and a made-up key to be refused by the secret check.

What the checks catch, each measured 2026-12-14 on a copy broken for it: a corrupt object
(`git fsck`), refs that moved, a truncated dump, and a secret Gitea cannot read (no health check).
Measured 2026-12-15 on copies of the live Gitea: a repository without the tag rule, and one whose
rule allows the sessions' account too (in each, the tag API made it a tag), and one the sessions'
account cannot write (its clean commit refused, the repository named). Measured again 2026-12-15 on
a throwaway Gitea: a repository the account may only read (its clean commit refused) and one it is
no collaborator in (its refs unread), each named. Measured 2026-12-23 on a throwaway Gitea: settings
that name no secret check (the made-up key's push passed), and Gitea's own `hooks/pre-receive`
without its executable bit, which git skips without a word (the tag's push passed).

**The checks leave each repository as they found it** (`check-gitea.sh`, measured 2026-12-15 on a
throwaway Gitea). A check that fails after its clean push deletes every ref it made: the clean
commit's branch, and a tag or the key's branch that was not refused. So the next run reports the
same failure, not a refused push. A repository that already holds one of the probe's refs
(`check-gitea-clean`, `check-gitea-key`, the tag `check-gitea-tag`), which only a check stopped
part-way leaves, fails before any push, naming it: delete it (a tag the rule protects, Josh's
administrator), then check again. A repository with no branch fails before any push too: Gitea makes
the first branch pushed into a repository its default branch, which it then refuses to delete. So a
repository is checked once its first branch is pushed, and the weekly test fails while any
repository is empty. The sessions' token reaches no command line, where any user on the host could
read it while the check runs.

Installed 2026-12-14: the first copy stopped Gitea for 2.4 s, and restored from the off-site
repository it passed every check of the weekly test, in 15 s. Under its own unit the test failed, as
it should, on a copy made before the scratch repository had its tag rule (2026-12-15), and passed on
the next night's, in 16 s (2026-12-16).

**Install them**, Josh, with `sudo`, once and again after any change to a unit:

```bash
sudo install -m 0644 -t /etc/systemd/system \
    /opt/docker/gitea/shekel/forge/gitea/backup/gitea-{backup,restore-check}.{service,timer}
sudo systemctl daemon-reload
sudo systemctl enable --now gitea-backup.timer gitea-restore-check.timer
systemctl list-timers 'gitea-*'
```

The units run as root, and run the scripts from this clone, so a script's change needs no install.
The clone is `josh`'s: who may change what root runs is step#4360's to decide.

**By hand:** `sudo systemctl start gitea-backup.service` makes a copy now (before an upgrade,
`backup.sh --leave-stopped` makes it: Upgrades, below);
`sudo systemctl start gitea-restore-check.service` runs the test;
`journalctl -u gitea-restore-check.service -n 30` shows how a run went. `check-copy.sh COPY SECRETS`
runs the test's checks on a copy restored somewhere else. It refuses one under
`/opt/docker/backups/`, since the throwaway Gitea writes into the copy it checks.

## Take a change that landed in `dev`

```bash
cd /opt/docker/gitea/shekel/forge/gitea
(set -eo pipefail
 git -C /opt/docker/gitea/shekel fetch origin dev
 change=$(git -C /opt/docker/gitea/shekel diff HEAD origin/dev -- forge/gitea/docker-compose.yml)
 if grep -q '^[-+] *image:' <<<"$change"; then
     echo "dev moves an image's pin: take it by Upgrades, below" >&2
     exit 1
 fi
 git -C /opt/docker/gitea/shekel switch --detach origin/dev
 docker compose up -d --force-recreate gitea)
```

A change that moves an image's pin is an upgrade, which needs its copy first: the block stops on one
before moving anything, and Upgrades takes it, so an upgrade waiting in `dev` never rides in with
another change. The diff is read into a variable first: `git diff | grep -q` under `pipefail` reads
a match as a failure, since `grep` stops early and `git` dies of the closed pipe (measured
2026-12-15 in zsh), and would have taken the upgrade.

`--force-recreate`: Gitea reads `config/app.ini` only when it starts, and a plain `up -d` starts
nothing when the compose file is unchanged (measured 2026-12-14). The database is made again too
when the change moves its settings, and left running when it does not (measured 2026-12-15). The
secret check's files and rules take effect with the switch alone, since Gitea reads them from this
clone at each push.

`git -C /opt/docker/gitea/shekel status` names any file edited on the host by hand: put it back
(`git restore`) or land it by a pull request.

## Upgrades

Gitea follows its security releases (28.4.0 alone fixed about 21 advisories), and its database
follows PostgreSQL's minors and majors. wud tells Josh of each new release through ntfy (`alerts`),
from its daily look at 09:00: the labels in `docker-compose.yml` have it watch Gitea's
`X.Y.Z-rootless` tags, and the database's `N-alpine` tags and their digests (measured 2026-12-14:
wud watched both, and offered the database `19-alpine`). `update-stack.sh` lists them and never
applies one (its `EXTERNAL` list).

**The pull request** moves one image's pin, its tag and its digest, and reads the release notes from
the running version on: a setting a release renames or drops is changed in `config/app.ini` in the
same pull request. For Gitea it also reads `models/user/user_system.go` at the new version:
`ActionsUserID` must still be below 0, or the secret check takes a CI job for an account, and no
check here runs a job to show it.

**On the host**, once it has landed in `dev`, as `josh`. The `sudo` lines are Josh's; the rest needs
Docker alone. Gitea is down from step 2 to step 4, a minute or two.

1. The clone at the commit before the upgrade's merge, and Gitea made again from it, so the copy is
   of what `$merge^1` runs. Set `merge` to the merge:

   ```bash
   merge=COMMIT
   cd /opt/docker/gitea/shekel/forge/gitea
   (set -eo pipefail
    git -C /opt/docker/gitea/shekel fetch origin dev
    change=$(git -C /opt/docker/gitea/shekel diff HEAD "$merge^1" -- forge/gitea/docker-compose.yml)
    if grep -q '^[-+] *image:' <<<"$change"; then
        echo "a pin moves before the merge: take that upgrade first, by these steps" >&2
        exit 1
    fi
    git -C /opt/docker/gitea/shekel switch --detach "$merge^1"
    docker compose up -d --wait --force-recreate gitea)
   ```

   Never "take a change" here: `origin/dev` holds the merge, so it would upgrade Gitea before its
   copy. The block stops, changing nothing, when the move to `$merge^1` would itself move a pin.

2. The copy, with Gitea left stopped, so nothing is written between it and the upgrade; then the
   weekly test's checks on it, since a failed upgrade is rolled back to it:

   ```bash
   sudo /opt/docker/gitea/shekel/forge/gitea/backup/backup.sh --leave-stopped
   ```

   Set `copy` to the folder its last line names (`gitea-backup: FOLDER made; ...`), and run the rest
   as it stands, its `XXXXXX` too, which `mktemp` fills in itself:

   ```bash
   copy=/opt/docker/backups/gitea/STAMP
   (set -eo pipefail
    check=$(sudo mktemp -d /var/tmp/gitea-copy-check.XXXXXX)
    sudo cp -a --reflink=auto "$copy" "$check/copy"
    sudo /opt/docker/gitea/shekel/forge/gitea/backup/check-copy.sh "$check/copy" \
        /opt/docker/gitea/secrets
    sudo rm -rf "$check")
   ```

   The check stops at its first failure, leaving its folder in `/var/tmp` to look at. Unwrapped, a
   `mktemp` that failed left `$check` empty and went on to the copy, whose target was then `/copy`,
   as root (measured 2026-12-15 in zsh, with the template's `X`s filled in by hand).

   If the backup or the check fails, go no further: `docker start gitea` starts Gitea as it was (the
   backup starts it itself when its copy fails).

3. The upgrade:

   ```bash
   git -C /opt/docker/gitea/shekel switch --detach "$merge"
   ```

   - **Gitea:** `docker compose up --detach --wait gitea`. Gitea migrates its database as it starts.
   - **PostgreSQL, the same major** (a minor, or the tag rebuilt):
     `docker compose up --detach --wait db gitea`.
   - **PostgreSQL, a new major:** put the copy back (below), which starts the new major on an empty
     volume and loads the copy's dump into it. The new major's image refuses to start while the old
     major's files are in the volume (measured 2026-12-14: `postgres:19-alpine` beside an 18 cluster
     stopped with "there appears to be PostgreSQL data in /var/lib/postgresql/18/docker"), and
     `pg_upgrade` needs both majors' programs in one image, so the dump carries the database across.

4. The checks, on the live Gitea, as the sessions' account, in the scratch repository: its health
   check, the four named `gitea doctor check` checks (a bare `gitea doctor check` runs none), and a
   commit pushing while a tag on it is refused by the tag rule and a made-up key by the secret
   check.

   ```bash
   GITEA_TOKEN=$(sed -n 's/^password=//p' ~/.config/shekel-forge/credential) \
       /opt/docker/gitea/shekel/forge/gitea/backup/check-gitea.sh gitea shekel-session josh/scratch.git
   ```

   The clone stays detached at `$merge` until the next change is taken from `dev`. A put-back's
   `/opt/docker/gitea/data.replaced-STAMP` (below) is removed once the checks pass:
   `sudo rm -rf /opt/docker/gitea/data.replaced-STAMP`.

5. CI's slots: a slot that started machines while Gitea was down may have given up, alerting once.
   `forge/ci-runner/README.md`, "Upgrading", says which proofs to run and how to start such a slot
   again.

**A failed upgrade** is one whose Gitea or database never reports healthy (`--wait` fails;
`docker logs gitea` says why) or whose checks fail. Its rollback is the copy and the old pin
together. Gitea refuses to start on a database a newer Gitea has migrated, so the old pin alone is
no rollback (measured 2026-12-15: 28.4.0 on a database 29.0 had migrated logged "Your database
(migration version: 382) is for a newer Gitea, you can not use the newer database for this old Gitea
release (358)", exited and was restarted over and over, and `--wait` failed on it).

```bash
cd /opt/docker/gitea/shekel/forge/gitea
docker compose stop gitea
git -C /opt/docker/gitea/shekel switch --detach "$merge^1"
```

Then put the copy back (below), and run the checks (step 4). Then revert the upgrade in `dev` by a
pull request (`git revert -m 1 "$merge"`); the clone stays at `$merge^1` until `dev` holds the
revert. Everything written to Gitea since the copy is lost: each session pushes its branches again,
and `data.replaced-STAMP` holds the git objects pushed since. A rollback found to be needed days
later loses those days too; the copy is kept three nights in `/opt/docker/backups/gitea/` and then
in restic (seven daily, four weekly and six monthly snapshots), from which `restore-check.sh` shows
how to take it.

## Put a copy back

This puts one of backup.sh's copies back as the live Gitea's data folder and database, on the images
the clone pins: the rollback of a failed upgrade, a PostgreSQL major's upgrade, and the rebuild
after losing the host. Set `copy` to the copy's folder first, as Upgrades step 2 and "After losing
the host" step 1 do, then run the block as `josh`, Josh for its `sudo` lines. It stops at its first
failure, and changes nothing unless the copy is whole.

```bash
copy=/opt/docker/backups/gitea/STAMP
```

- `copy` unset stops the block, which sets none of its own: one it set would undo the step that
  chose the copy.
- The whole dump is read before anything changes, by the `pg_restore` of the database's image the
  clone pins, the one that loads it: a dump cut short or corrupt stops the block while the old
  database still stands. The block once checked the dump's size alone, so a cut one reached the load
  only after the old database's volume was removed: in a major's upgrade, the old major's only
  database.
- Gitea is stopped first, so nothing writes while the copy goes in.
- The database's volume is removed and made again, empty: PostgreSQL starts on it as on a first
  start, and its health check waits for the real server, not the one the image's first start runs
  for a moment (`docker-compose.yml`). The dump is loaded in one transaction, so a load that fails
  leaves an empty database, never half of one: run the block again.
- The live data folder is set aside as `data.replaced-STAMP`, not deleted, and the copy's goes in
  its place, with the `.nobackup` the copy does not carry.

```bash
cd /opt/docker/gitea/shekel/forge/gitea
(set -eo pipefail
 : "${copy:?set copy to the copy's folder first}"
 sudo test -s "$copy/gitea.dump"
 sudo test -s "$copy/refs"
 sudo test -d "$copy/data/git/repositories"
 db_image=$(docker compose config --format json | jq -er .services.db.image)
 sudo cat "$copy/gitea.dump" | docker run --rm -i --network none --read-only --user postgres \
     --entrypoint pg_restore "$db_image" --exit-on-error --file=/dev/null
 docker compose stop gitea
 docker compose rm --stop --force db
 docker volume rm --force gitea-pgdata
 docker volume create gitea-pgdata
 docker compose up --detach --wait db
 sudo cat "$copy/gitea.dump" |
     docker compose exec -T db pg_restore -U gitea -d gitea --exit-on-error --single-transaction
 if sudo test -e /opt/docker/gitea/data; then
     sudo mv /opt/docker/gitea/data "/opt/docker/gitea/data.replaced-$(date -u +%Y%m%dT%H%M%SZ)"
 fi
 sudo cp -a --reflink=always "$copy/data" /opt/docker/gitea/data
 sudo install -o 1100 -g 1100 -m 0444 /dev/null /opt/docker/gitea/data/.nobackup
 docker compose up --detach --wait gitea)
```

Then run the checks (Upgrades, step 4).

**Rehearsed 2026-12-15** on a scratch stack beside the live one, made from a copy of it holding the
scratch repository. Each block was taken from this file and run in zsh, with only the live paths and
names changed and a root container standing in for `sudo`:

- the copy put back on a stack with no container, volume or data folder, as after losing the host:
  42 s;
- Gitea upgraded to a 29.0 development build, which migrated the database, then rolled back to
  28.4.0 by the steps above: 37 s for the rollback;
- PostgreSQL 18 upgraded to 19 (70 s with the copy and its check), then rolled back to 18: 42 s.

After each, the checks passed and the scratch repository's refs equalled the copy's list. The block
stopped before changing anything when `copy` named a folder that was no copy, and
`backup.sh --leave-stopped` started Gitea again when its copy failed part-way.

**Run live 2026-12-15**, the one path of Upgrades the rehearsal did not run: the live database from
PostgreSQL 18.6 to 18.7 by the same-major steps, each block taken from this file, step 2's run by
Josh in zsh. The copy and its checks passed; `docker compose up --detach --wait db gitea` made the
database's container again on 18.7's image over the same volume, and reported it and Gitea healthy
17 s after the switch; the checks passed. Gitea was down about 5 minutes, most of them step 2's
check, whose first try stopped at a `mktemp` template filled in by hand (step 2 says why its block
is now wrapped).

**Run again 2026-12-15** (task#4619) on a scratch stack beside the live one, each changed block in
zsh as it stands, a root container standing in for `sudo`, with the old block run beside it:

- the secrets (setup, step 3): each written as `generate` printed it, with no newline added, 0400
  and uid 1100's, as the old block wrote them, and a second run refused, each unchanged; a
  `generate` that failed left no file, where the old block left an empty one that refused the retry;
- "Take a change": took a change that moved no pin, and refused one that moved the database's,
  changing nothing;
- Upgrades step 1: moved the clone to `$merge^1` and made Gitea again on its pins, and refused,
  changing nothing, when a pin moved before the merge. The old steps, followed as written, made the
  database again on the merge's image before any copy;
- the put-back: stopped with `copy` unset, and stopped at its read of a dump cut in half while the
  old database still stood. The old block removed the database's volume and left it empty;
- "After losing the host": put the newest copy back in 19 s, its refs equal to the copy's list.

## After losing the host

`/opt/docker/RESTORE.md`'s rebuild (`bootstrap.sh`) restores `/opt/docker` from the off-site
snapshot: this clone, gitleaks, `secrets/` and the nightly copies come back as they were, but not
`data/`, which no snapshot holds (`.nobackup`), nor the database, and nothing starts Gitea. Never
run step 3 of the setup here: the secrets are restored, and new ones would lose every second factor.

1. Put the newest copy back (above), with `copy` set to it:

   ```bash
   copy=$(sudo find /opt/docker/backups/gitea -mindepth 1 -maxdepth 1 -name '20*Z' | sort | tail -n 1)
   ```

2. The checks (Upgrades, step 4).

3. The two timers (Backups, "Install them").
