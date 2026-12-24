# Shekel's forge: Gitea on this host

Gitea holds Shekel's code on this machine, so no outside company can hide it (ruling#4359). It and
its PostgreSQL (ruling#4434) are reachable from this host alone. This folder is all it runs by: the
compose files, Gitea's settings (`config/app.ini`), the secret check (`secret-check/`), the programs
that bring it up, copy it and upgrade it (`programs/`), and this runbook. The package
`homelab-forge` installs them (`packages/homelab-forge/PKGBUILD`).

**Until step#6275 is done, the live forge is not run by this file.** It runs from a clone of its
own, `/opt/docker/gitea/shekel`, at commit 0b354510, and that clone's `forge/gitea/README.md` is its
runbook. Until then:

- A repository made on the live Gitea is given the secret check by that runbook's "Put it in a
  repository". This file says the check runs in every repository by itself, which is not so there.
- That runbook's "Take a change that landed in `dev`" is not run. `dev` no longer holds the scripts
  the clone's nightly copy runs, nor files the clone's Gitea can start from.

Step#6275 moves it, by the steps in `CUTOVER.md`, and takes this note out.

## How a change reaches it

Nobody changes a file of the forge's on this host. The installed files are root's, and a change
comes one way (ruling#5335):

1. A session lands it in `dev` by a pull request, and gives Josh the commit.
2. Josh runs `sudo homelab-apply COMMIT`, reads each change it lists and approves it
   (`forge/host/README.md`). That installs the package and restarts `homelab-forge.service`.
3. The service copies the installed compose files, settings and secret check into a folder named by
   what it holds, a **frozen set**, which nothing writes again. It brings the forge up from that,
   waits until it is healthy, and removes the set before it.

| What the change touches | What Gitea does |
| --- | --- |
| The compose files, `config/` or `secret-check/` | It is made again from the new set. For a few seconds a push fails, and is retried. The database is made again only when its own settings changed. |
| The programs or the units alone | It runs on. |
| An image's pin | It runs on as it was, and the service fails and alerts, until Josh runs the upgrade ("Upgrades"). |

Gitea never reads the installed files themselves: pacman writes each in place, and a secret check
read half written passes a push holding a key (measured 2026-12-22). The service refuses a package
pacman does not find whole, and `pacman -Qkk homelab-forge` names a file changed since its install.

Every command below that begins `sudo` is Josh's. A session gives him each one, and runs the rest.

**To start the forge again by hand,** or a Gitea someone stopped:

```bash
sudo systemctl restart homelab-forge
```

It changes nothing on a forge already up. `docker logs gitea` and `docker logs gitea-db` need no
more than Docker. A `docker compose` typed by hand takes two files of the set Gitea runs by, and is
refused with the first alone:

```bash
live=/var/lib/homelab-forge/sets/current
sudo docker compose -f "$live/docker-compose.yml" -f "$live/docker-compose.live.yml" ps
```

## Where everything lives

| Path | What | Owner |
| --- | --- | --- |
| `/usr/lib/homelab-forge/` | The programs, and in `set/` the approved set | root, the package's |
| `/usr/bin/homelab-forge-upgrade`, `/usr/bin/homelab-forge-put-back` | Links to the two programs Josh runs | root, the package's |
| `/usr/lib/systemd/system/` | `homelab-forge.service`, and the service and timer of `gitea-backup` and `gitea-restore-check`, with the links that enable them | root, the package's |
| `/var/lib/homelab-forge/` | The forge's state, a btrfs subvolume of its own. In it: | root, group 1100, 0710 |
| `data/` | Gitea's repositories, settings it stores, logs of its jobs | uid 1100, 0700 |
| `secrets/` | `secret_key`, `internal_token`, `jwt_secret`, each 0400 | uid 1100, 0700 |
| `copies/STAMP/` | The nightly copies ("Backups") | root, 0700 |
| `sets/HASH/`, `sets/current` | The frozen set Gitea runs from, and a link to the one the service falls back to: the last Gitea came up whole from, or was put back by | root |
| `data.replaced-STAMP/` | A data folder a copy replaced, kept until it is removed ("Put a copy back") | uid 1100, 0700 |
| Docker volume `gitea-pgdata` | The database's files | the image's `postgres` |
| Docker volume `gitea-pgsocket` | The database's socket, the one door to it | the image's `postgres` |

`programs/common.sh` names the rest. No account can list the state folder without `sudo`. uid 1100
may pass through it, since root's build of production's image reads `main` in `data/` as that uid
(`forge/app-image/README.md`).

Gitea runs as uid 1100, which no account on the host or in the image holds, so its files are not the
sessions' user's, and `ls` shows them by that number. It is given no name on purpose: the login
screen lists every account from 1000 up.

`SECRET_KEY` encrypts each account's second factor: lose it and every second factor is lost.

The night's two snapshots, on the media drive and off-site, save the whole state folder but the live
`data/`, the folders a copy replaced, and what is still being made. A copy of a running Gitea is not
a backup; the nightly copy is.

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

This makes an empty forge, for a host that never had one. On a host rebuilt after a loss, follow
"After losing the host" instead: step 2 below makes new secrets, and a new `SECRET_KEY` loses every
second factor.

1. Install `homelab-apply`, by `forge/host/README.md`, then the package, with the full id of a
   commit of `dev`. The homelab's `homelab-notify` comes before it, since pacman refuses this one
   without it.

   ```bash
   sudo homelab-apply COMMIT
   ```

   It installs the package, and `homelab-forge.service` fails and alerts, saying
   `/var/lib/homelab-forge/data is empty`. That is expected: the service never starts an empty
   forge, since on a host that lost its data that would hide the loss. Step 3 starts this one.

2. The secrets, written by Gitea's own image, the one the set pins, as uid 1100, so no secret passes
   through a file or a terminal the sessions' user can read. A secret that exists is never
   overwritten (`set -o noclobber`): a new `SECRET_KEY` would lose every second factor. Each is made
   before its file, so a `generate` that fails leaves no empty file to refuse a retry.

   ```bash
   (set -eo pipefail
    approved=/usr/lib/homelab-forge/set
    image=$(docker compose -f "$approved/docker-compose.yml" -f "$approved/docker-compose.live.yml" \
        config --format json | jq -er .services.gitea.image)
    for name in SECRET_KEY INTERNAL_TOKEN JWT_SECRET; do
        file=$(echo "$name" | tr 'A-Z' 'a-z')
        docker run --rm --network none --user 1100:1100 \
            -v /var/lib/homelab-forge/secrets:/secrets --entrypoint sh "$image" -c \
            "set -e; umask 0377; s=\$(/app/gitea/gitea generate secret $name); test -n \"\$s\"
             set -o noclobber; printf '%s' \"\$s\" > /secrets/$file"
    done)
   ```

3. The first start, from a frozen set, then the service, which finds the forge up. The database's
   volume is made outside the compose files so `docker compose down -v` cannot delete it.

   ```bash
   (set -eo pipefail
    docker volume create gitea-pgdata
    frozen=$(sudo homelab-apply-hold /usr/lib/homelab-forge/freeze-set.sh)
    sudo docker compose -f "$frozen/docker-compose.yml" -f "$frozen/docker-compose.live.yml" \
        up --detach --wait
    sudo systemctl start homelab-forge)
   ```

4. Check it: Gitea answers on `127.0.0.1` alone. The first prints `"status": "pass"`, and the second
   is refused, exit 7.

   ```bash
   curl -fsS http://127.0.0.1:3000/api/healthz
   lan=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
   curl -sS -m 5 "http://$lan:3000/"; echo "exit $?"
   ```

5. The accounts (below).

6. Each repository: the sessions' account and the tag rule go in before its first push (below). The
   secret check already runs in it.

The two timers are on from step 1. The nightly copy fails until there is a repository, and the
weekly test fails while any repository is empty.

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
mistake; step#4360 takes sessions out of the `docker` group. All else the forge has is ready for
that day: its data and secrets are uid 1100's, and its settings, its secret check and the programs
root runs are root's, changed only by what Josh approves.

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
  list of findings already in Shekel's history, `secret-check/known-findings`, both read from the
  frozen set, never from the push, so a push cannot loosen its own check: rules, an ignore file, git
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
and the weekly restore test pushes a planted secret into every repository and requires the refusal
(ruling#4436).

A Gitea whose git does not list the hook is never healthy, but it takes pushes all the same until
the service gives it up. With the hook's setting made wrong on purpose, each of ten pushes of a
made-up key passed, over 90 s, and the next was refused, the forge back on the set before (measured
2026-12-23). So the health check ends such a change, and two other things keep it out: the tests of
`app.ini`, in CI, which push a key at the check by the settings themselves
(`tests/test_forge/test_secret_check.py`); and for a new image, the upgrade's rehearsal, which
pushes one at a copy before the live Gitea moves.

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
pushed without the refused commit; once Josh has applied it, the push passes.

**The list before the move's first push.** `secret-check/known-findings` holds every finding the
check reads in Shekel's branches and tags on GitHub as they stood on 2026-12-15 (task#4460), each
group reviewed, those in the test files Shekel's `.gitleaks.toml` had exempted among them
(task#4627). A commit made since can hold one too. So once GitHub takes no more pushes, and before
the first push of Shekel into Gitea, the move runs the check over every branch and tag GitHub holds,
in a throwaway repository inside Gitea's own image, from any checkout of Shekel on this host:

```bash
repo=$(git rev-parse --path-format=absolute --git-common-dir)
git --git-dir="$repo" fetch --prune --tags origin
out=$(mktemp)
docker run --rm --pull never --network none --read-only --tmpfs /tmp:exec \
    --security-opt no-new-privileges:true --cap-drop ALL --user "$(id -u):$(id -g)" \
    --volume "$repo:/repo:ro" \
    --volume /usr/lib/homelab-forge/set/secret-check:/srv/secret-check:ro \
    --env GITEA_PUSHER_ID=1 \
    --entrypoint bash "$(docker inspect --format '{{.Config.Image}}' gitea)" -c '
        mkdir -p "$TMPDIR"
        git init -q --bare /tmp/server.git
        printf "#!/bin/sh\nexec /bin/bash /srv/secret-check/pre-receive.sh\n" \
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
with a note by a pull request into `dev`; once Josh has applied it, the block is run again until it
exits 0. It reads `origin`'s branches and tags alone: a branch that never reached GitHub is checked
when it is pushed into Gitea, as every push is.

**gitleaks's version** is pinned in `forge/ci-inputs/tools.txt`, by its address and the sha256 its
release publishes. CI installs the same build, and `homelab-apply` fetches it for the package,
refusing a file of another sha256. A new one is a pull request moving its line there. It also
replaces everything below the header of `secret-check/gitleaks.toml` with that release's
`config/gitleaks.toml`, less the allowlists the header names, and lists in `known-findings` each
finding the check makes of the file's own new lines, by the commit that adds them, as it lists the
one 8.30.1's rules make of themselves. Renovate proposes each new release
(`forge/updates/renovate.yaml`).

## Backups

Gitea must be stopped to be copied whole (ruling#4436), so two timers do it, each failure alerting
through `notify-failure@`:

- **Nightly at 01:40** (`gitea-backup.timer`): `backup.sh` stops Gitea, dumps its database, makes a
  reflink copy of `data/` and starts Gitea again, a few seconds in which a push fails and is
  retried. Then it lists every repository's refs in the copy. Each copy is
  `/var/lib/homelab-forge/copies/STAMP/`, its time in UTC, and holds all it takes to stand the forge
  up again but the secrets: the dump (`gitea.dump`), `data/`, the list (`refs`) and the frozen set
  Gitea ran by (`set/`). The newest three are kept, and the night's two snapshots, from 02:00, take
  them, with `secrets/` beside them.
- **Weekly on Sundays at 05:30** (`gitea-restore-check.timer`): `restore-check.sh` restores the
  newest copy and the secrets from the off-site repository, and requires the copy to be under 48
  hours old and the secrets to equal the live ones. It fails too on a copy named for a time still to
  come, one made while the clock was ahead, and says to remove it: until then it is the newest. Then
  `check-copy.sh` stands a throwaway Gitea and PostgreSQL up on it with no network, by the copy's
  own set, and requires `git fsck` to pass in every repository, the refs to equal the copy's list,
  the dump to load, Gitea to be healthy and pass four named `gitea doctor check` checks, and, in
  every repository, as `shekel-session` with a token made in the throwaway (ruling#4605), a clean
  commit to push, a tag on it to be refused by the tag rule and a made-up key to be refused by the
  secret check.

Whatever starts, stops or copies the forge waits for its turn. But an apply that changes this
package stops a copy that is running: Gitea is started again, and the copy begins afresh. A copy
that fails starts Gitea again too. One that is killed outright while Gitea is stopped cannot, and
alerts: `sudo systemctl restart homelab-forge` brings Gitea up. With `no container is made for`,
there is no forge to copy: Gitea is down, and the table in "When `homelab-forge.service` fails" says
what to do.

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

**By hand:** `sudo systemctl start gitea-backup.service` makes a copy now, and
`sudo systemctl start gitea-restore-check.service` runs the test.
`journalctl -u gitea-restore-check.service -n 30` shows how a run went.

**To check one copy,** restore it somewhere it may be changed, since the throwaway Gitea writes into
it: a copy in `copies/` is refused. The last word is the set to run it by, here the copy's own. It
needs no live forge, so it runs on a rebuilt machine too.

```bash
sudo /usr/lib/homelab-forge/check-copy.sh COPY /var/lib/homelab-forge/secrets COPY/set
```

## Upgrades

Gitea follows its security releases (28.4.0 alone fixed about 21 advisories), and its database
follows PostgreSQL's minors and majors. wud tells Josh of each new release through ntfy (`alerts`),
from its daily look at 09:00: the labels in `docker-compose.live.yml` have it watch Gitea's
`X.Y.Z-rootless` tags, and the database's `N-alpine` tags and their digests (measured 2026-12-14:
wud watched both, and offered the database `19-alpine`). `update-stack.sh` lists them and never
applies one (its `EXTERNAL` list).

**The pull request** moves one image's pin in `docker-compose.yml`, its tag and its digest, and
reads the release notes from the running version on:

- A setting a release renames or drops is changed in `config/app.ini` in the same pull request.
- For Gitea it also reads `models/user/user_system.go` at the new version: `ActionsUserID` must
  still be below 0, or the secret check takes a CI job for an account, and no check here runs a job
  to show it.
- A version that needs more than about two minutes to start, for a long migration say, is given a
  longer `start_period` in its health check. Without it the upgrade fails at its rehearsal, with
  Gitea back on the old version.

**On the host,** once it has landed in `dev`:

1. Josh applies the commit. The new version does not start yet: `homelab-forge.service` fails,
   saying `the installed set pins an image that is not the one running`, and alerts, once or twice.
   Gitea runs on as it was.

   ```bash
   sudo homelab-apply COMMIT
   ```

2. Josh runs the upgrade. It says what it moves from and to, gets the new image, then stops Gitea
   and makes a copy, tries the new version on a second copy by the weekly test's checks, and puts
   the copy in place under the new version, across a new major of PostgreSQL too. Gitea is down from
   the copy to the end: 30 s in all on a throwaway forge holding one repository (measured
   2026-12-23).

   ```bash
   sudo homelab-forge-upgrade
   ```

   It ends with `the forge is upgraded`, how long the copy it made stays, and the command that goes
   back, naming the copy. Keep those lines. With no pin to move, it says there is nothing to upgrade
   and changes nothing.

3. A session checks the live Gitea, as the sessions' account, in the scratch repository: its health
   check, the four named `gitea doctor check` checks (a bare `gitea doctor check` runs none), and a
   commit pushing while a tag on it is refused by the tag rule and a made-up key by the secret
   check. The upgrade ran these on the copy alone.

   ```bash
   GITEA_TOKEN=$(sed -n 's/^password=//p' ~/.config/shekel-forge/credential) \
       /usr/lib/homelab-forge/check-gitea.sh gitea shekel-session josh/scratch.git
   ```

4. CI's slots: a slot that started machines while Gitea was down may have given up, alerting once.
   `forge/ci-runner/README.md`, "Upgrading", says which proofs to run and how to start such a slot
   again.

**An upgrade that fails** says which of two things is true:

- `the forge is not upgraded, and runs as it was`: nothing was changed. A session reads why above
  that line, and mends or reverts the pull request.
- `the upgrade stopped after its move began`: Gitea is down, or up and not healthy. Josh runs the
  command it prints, which goes back to the old version. Nothing else does: until then each boot,
  and each restart of the service, tries the new version again, on all the forge held. So where what
  stopped it has passed, such as another program on Gitea's port,
  `sudo systemctl restart homelab-forge` finishes the upgrade instead. Where the upgrade had already
  set the data folder aside, that folder's path is above that line. It holds what the copy does, and
  only a person removes it ("Put a copy back").

Killed outright, it says nothing. `sudo systemctl restart homelab-forge` then either starts the
forge as it was, saying to upgrade it, or says to put a copy back: the newest one, which the upgrade
made.

**To go back** to the old version, Josh runs the command the upgrade printed. The copy it names is
kept for three nights, until three newer ones are made. After that the snapshots hold it: take it
out first ("Put a copy back", "A copy older than three nights").

```bash
sudo homelab-forge-put-back /var/lib/homelab-forge/copies/STAMP
```

- The copy brings its own set, so the old version comes back with the data it wrote. The old version
  alone is no way back: Gitea refuses to start on a database a newer one has migrated, and
  PostgreSQL on another major's files (measured 2026-12-15 and 2026-12-14).
- **Everything written to Gitea since the copy is lost from it.** Each session pushes its branches
  again ("Put a copy back" says what is kept).
- A session then reverts the upgrade in `dev` by a pull request (`git revert -m 1 MERGE`), and Josh
  applies the commit that holds the revert.
  **Until he does, `homelab-forge.service` fails at each boot and each apply,** saying to upgrade.
  Gitea stays up on the old version. The upgrade is not run then: it would move the forge to the
  version it came back from.

## Put a copy back

This makes a copy the live forge: its database, its data folder, and the set it was made under. It
is the way back from an upgrade, and how a rebuilt machine is filled.

```bash
sudo homelab-forge-put-back COPY
```

- **`COPY`** is a copy's folder, in `/var/lib/homelab-forge/copies/` or wherever restic restored it.
  A second word names another set to run it by, for a copy that holds none (below).

- **What was written to Gitea since the copy is lost from it.** The data folder it replaces is kept
  beside the new one, and its path is printed. The git objects pushed since are in it. Remove it
  once nothing in it is wanted: no snapshot holds it, and nothing else removes it. Each time this
  runs, passed or failed, it names every such folder that still stands.

  ```bash
  sudo rm -rf /var/lib/homelab-forge/data.replaced-STAMP
  ```

- **Nothing is changed until the whole copy is known to go in.** Its dump is read to the end, and
  its data's refs must equal its list. A copy that fails either is refused, and Gitea runs on.

- **Stopped part-way, it leaves Gitea down** and says to run it again, which finishes. The service
  starts nothing in between.

- **It does not start `homelab-forge.service`,** which would bring the installed set up at once, and
  that may be what the copy is put back to escape. When it is not:
  `sudo systemctl restart homelab-forge`.

Then a session runs the checks ("Upgrades", step 3).

**A copy older than three nights** is in the snapshots: seven daily, four weekly and six monthly,
each holding the three newest copies of its night. The first command lists them, and the second
takes the copies out of one, `ID`, to put back from there:

```bash
sudo restic -r /mnt/media/.restic --password-file /etc/restic/local.password \
    snapshots --tag homelab-daily
sudo restic -r /mnt/media/.restic --password-file /etc/restic/local.password \
    restore ID:/var/lib/homelab-forge/copies --target /var/tmp/forge-copies
```

The off-site repository holds them too, under the tag `docker-stack`:

```bash
sudo bash -c 'set -a; . /etc/restic/offsite.env
    restic snapshots --tag docker-stack'
sudo bash -c 'set -a; . /etc/restic/offsite.env
    restic restore ID:/var/lib/homelab-forge/copies --target /var/tmp/forge-copies'
```

### A copy from before the package

A copy made before step#6275 holds no `set/`, and each repository in it holds a file that runs the
secret check from a folder that is gone. It is in `/opt/docker/backups/gitea` in the snapshots taken
before that step deletes that folder, the last of which goes about six months later. This section
goes then too.

1. Take it out as above, with `/opt/docker/backups/gitea` for the path.

2. Put it back by the installed set. A newer Gitea or PostgreSQL than the copy's takes it, as in an
   upgrade. It is refused, with nothing changed, when pacman does not find the package whole, or
   while another install or a deploy runs.

   ```bash
   sudo homelab-forge-put-back COPY /usr/lib/homelab-forge/set
   ```

3. Remove the old check's file from each repository. Until then it runs a check that is not there,
   and every push is refused. The new check runs without it ("The secret check").

   ```bash
   sudo find /var/lib/homelab-forge/data/git/repositories \
       -path '*.git/hooks/pre-receive.d/secret-check' -print -delete
   ```

4. The checks ("Upgrades", step 3).

The runbook of the forge that made it is `git show 0b354510:forge/gitea/README.md`.

## When `homelab-forge.service` fails

`journalctl -u homelab-forge -n 30` says why, in a line that begins `bring-up:` or `freeze-set:`.

| It says | What it means, and what to do |
| --- | --- |
| `the installed set pins an image that is not the one running` | Gitea runs on. An upgrade waits ("Upgrades", step 2), or one was undone and its revert is not applied yet ("To go back"). |
| `so it runs from the one before it` | Gitea runs on, by the last set that worked. The change just applied does not start: `journalctl` and `docker logs gitea` say why. A session mends or reverts it. |
| `pacman does not find the package homelab-forge whole` | Gitea runs on. An install was cut short, or a file was changed: the line names it. Apply the commit again. |
| `nothing was changed`, after a line that another install or a deploy holds the lock | Gitea is as it was. Restart the service once that has ended. |
| `cannot be written` | Gitea is down, and nothing is lost. After a rollback of `/`, follow the next section. |
| `data is empty` | Gitea is down. After a rollback of `/`, follow the next section. On a rebuilt machine, "After losing the host". On a new one, "Set it up on a fresh host". |
| `no container is made for` | Gitea is down: a copy is part-way back, or its container was removed. Put a copy back; after an upgrade that was killed, the newest. |
| `nor from the set before it`, or `there is no other set` | Gitea is down, and `docker logs gitea` or `docker logs gitea-db` says why. If a restart does not bring it up, put the newest copy back. |

## After a rollback of `/`

The forge's files are a btrfs subvolume of their own inside `/`'s, and its database is in Docker's.
So a snapshot of `/` holds neither, and a rollback parts nothing. But a rollback that puts a
snapshot in `/`'s place leaves the forge's subvolume inside the old one. Gitea is then down: Docker
starts the database, and refuses to start Gitea without its secrets. What stands where the forge's
folder was depends on the snapshot (measured 2026-12-23):

- **It holds the package:** what looks like an empty folder, in which nobody can write, root
  included. The service fails, saying `cannot be written`, and alerts.
- **It is older than the package:** nothing, and there is no service to say so. If the package is
  then applied before the folder is moved, the service says `data is empty`.

**Do not put a copy back:** that loses what was pushed since it was made, and nothing is lost yet.
Do not delete the old `/` either before this is done: the forge is in it. Move the subvolume across,
then install the package again.

1. Find the subvolume. This prints its path, such as `path @old/var/lib/homelab-forge`. The one to
   take is in the old root's, not in `@`.

   ```bash
   sudo btrfs subvolume list / | grep homelab-forge
   ```

2. Set `old` to that path, and run the rest as it stands. It stops before changing anything if `old`
   is not a forge's folder. Where the package was applied before this, the folder that apply made is
   set aside, as `homelab-forge.empty`.

   ```bash
   old=@old/var/lib/homelab-forge
   (set -eo pipefail
    top=$(mktemp -d)
    sudo mount -o subvolid=5 "UUID=$(findmnt -no UUID /)" "$top"
    trap 'sudo umount "$top" && rmdir "$top"' EXIT
    sudo test -d "$top/$old/data/git/repositories"
    if sudo test -e /var/lib/homelab-forge/data; then
        sudo mv -T /var/lib/homelab-forge /var/lib/homelab-forge.empty
    fi
    sudo mv -T "$top/$old" "$top$(findmnt -no FSROOT /)/var/lib/homelab-forge"); echo "exit $?"
   ```

   It prints `exit 0`.

3. The rollback took the package back with the rest of `/`. So a session reads which commit was
   installed last, from pacman's log, which no rollback of `/` touches:

   ```bash
   sed -nE 's/.* homelab-forge \(.*r[0-9]+\.([0-9a-f]{40})-1\)$/\1/p' /var/log/pacman.log | tail -n 1
   ```

   Josh applies that commit again. An apply that finds the package unchanged starts nothing, so he
   then starts the service himself:

   ```bash
   sudo homelab-apply COMMIT
   sudo systemctl restart homelab-forge
   ```

   If the second says there is no such unit, the `homelab-apply` the rollback brought back did not
   know this package yet. It has now installed the one that does: run both again.

4. A session runs the checks ("Upgrades", step 3). Then Josh removes what was set aside, if anything
   was: `sudo rm -rf /var/lib/homelab-forge.empty`. Gitea never ran on it.

## After losing the host

`/opt/docker/RESTORE.md`'s rebuild (`bootstrap.sh`) takes the forge's copies and secrets out of the
off-site snapshot, and leaves them beside the old `/etc`, in
`/var/tmp/homelab-restore/var/lib/homelab-forge`. The package makes `/var/lib/homelab-forge` itself,
so they are not put there for it. Never make new secrets here (step 2 of the setup): the old ones
are restored, and new ones would lose every second factor.

1. Install the package, with the full id of a commit of `dev`, once `homelab-apply` and
   `homelab-notify` are in (`RESTORE.md`, Path B, steps 3 and 8). `homelab-forge.service` fails and
   alerts, saying `data is empty`. That is expected.

   ```bash
   sudo homelab-apply COMMIT
   ```

2. The secrets:

   ```bash
   sudo cp -a /var/tmp/homelab-restore/var/lib/homelab-forge/secrets/. /var/lib/homelab-forge/secrets/
   ```

3. The newest copy, then the service, which passes. Where that commit pins a newer version than the
   copy's, the service fails instead, saying to upgrade: do that after step 4 ("Upgrades", step 2).

   ```bash
   staged=/var/tmp/homelab-restore/var/lib/homelab-forge/copies
   copy=$(sudo find "$staged" -mindepth 1 -maxdepth 1 -name '20*Z' | sort | tail -n 1)
   sudo homelab-forge-put-back "$copy"
   sudo systemctl restart homelab-forge
   ```

4. The sessions' token. No off-site snapshot holds its file, so a session mints a new one ("To
   replace the token", above) and runs the checks ("Upgrades", step 3).

The two timers are on from step 1. **A snapshot from before step#6275** has no such folder:
`bootstrap.sh` puts its copies back in `/opt/docker/backups/gitea` and its secrets in
`/opt/docker/gitea/secrets`. Copy the secrets from there in step 2, and in step 3 follow "A copy
from before the package".

## What was rehearsed

On throwaway forges on this host, 2026-12-23, on Gitea 28.4.0 and PostgreSQL 18 unless said:

- **From this file,** each block run in zsh as it stands, with only the paths and the port changed
  and stand-ins for `sudo` and `systemctl`: the setup's steps 2 to 4, the checks on the live Gitea,
  a copy from before the package put back, and the check of every branch GitHub holds, which passed.
- **A rollback of `/`,** by its section's blocks, on real btrfs: a subvolume stood for `/`, with the
  forge's folder a subvolume inside it, and was made again from a snapshot. It was done with a
  snapshot holding the package, with an older one, and with an older one and the package applied
  before the move. Each time the forge came back with what was written after the snapshot, and
  passed its checks. A link stood in for the `mount`, and a script for `homelab-apply`. The first
  block, which only root can run, was not run.
- **Upgrades:** PostgreSQL's minor, Gitea to 28.5.0, and PostgreSQL to 19, each in 30 s; then one
  that failed its check, one told to stop, one killed, and one to PostgreSQL 19 whose move failed
  because another program had Gitea's port: two restarts left it on 19, and a third, once the port
  was free, brought it up with all it held.
- **A copy put back:** the oldest, by its own set; four that were not whole, each refused; one by an
  installed set with a file cut short, refused; and one killed at each of five points, which a
  second run finished.
- **The host lost:** the homelab's own off-site list made the snapshot, the forge was deleted whole,
  and steps 2 and 3 brought it back with its secrets. The copy went back in 7 s.

The weekly test passed on the live forge on 2026-12-14, 12-16 and 12-20 by the scripts before these,
and by these on a throwaway forge and restic repository. Not yet run: `homelab-apply` of this
package, and any of it under root's own systemd. Step#6275 is that run.
