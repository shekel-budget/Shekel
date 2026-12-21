# The weekly update on this host

Once Shekel's code is on this host's Gitea, this folder finds, judges and lands new versions of what
Shekel pins, and tells the plan tracker what waits for a session (plan#4379). It replaces GitHub's
`.github/workflows/updates.yml`, Dependabot and the update App, which run until the switch-over
(plan#4383) deletes them. Every part runs on this host, never as a CI job: CI's machines reach no
internet (ruling plan#4457).

## What runs

| Unit | When | As | What it does |
| --- | --- | --- | --- |
| `shekel-update-renovate` | Mondays 05:30 | josh, Renovate's token | Renovate opens a pull request for each new image, CI action and download (`renovate.yaml`) |
| `shekel-update-prepare` | Mondays 06:15 | josh, the update token | `dev`'s tip copied for the refresh, with that commit's uv |
| `shekel-update-refresh` | after the preparation | `shekel-update-refresh`, no token | the Monday lock refresh, which runs package code (`tools/update/refresh.py`) |
| `shekel-update-publish` | after the refresh | josh, the update token | one pull request for each change the refresh found (`tools/update/gitea_publish.py`) |
| `shekel-update-daily` | daily 08:45, once turned on | josh, the update token | each pull request ready to land queued, the rest told to the plan (`tools/update/gitea_queue.py`); a release due told (`tools/update/release_told.py`) |
| `shekel-update-alert@` | when any of them fails | josh | the failure told to the plan (`tools/update/host_alert.py`) |

Each but the alert runs `update.sh`, installed in `/usr/local/lib/shekel-update/`; its header says
what each command does. On Mondays each step starts the next once it has succeeded, and none
requires another, so a step that fails stops the update there and is the one step whose failure is
told (`shekel-update-prepare.service` says why so).

**A release reads this.** Once `main` lacks `updates.yml`, the release check reads the newest run of
each of the three from the journal, and refuses a release while one failed, ended more than 8 days
ago, or is not on record (`tools/release/_updates.py`). `test_units.py` holds the units to what that
reading rests on.

**Whose code** (ruling plan#5023). Each run reads `dev`'s tip once and runs that commit's code: on
Mondays the commit the preparation copied, which the refresh runs and the publish runs and builds
each pull request on; daily, and for Renovate, the tip each fetches as it starts. A change that
lands in `dev` is what the next run runs, with no release between. The alert is the exception
(ruling plan#5159): it runs from files `install.sh` puts beside `update.sh`, so that no run that
fails, the first after an install included, can leave it with no program.

**Who may land what.** Renovate's account opens pull requests and may merge nothing into `dev`. The
update account publishes the Monday refresh and is on `dev`'s list of who may merge, so the daily
run can queue what is ready. Of what `forge/` pins, a pull request waits for a session, since a
session installs it by hand; Renovate's own image is the exception, as `docker-compose.yml` runs
from `dev`'s tip (`tools/quill/_versions.py`). With `dev`'s rule as "Before apply" sets it, Gitea
refused Renovate's account and the sessions' a merge into `dev`, at once or once green (405), and
Renovate's and the update account's a push to it (measured 2026-12-20 on a throwaway Gitea 28.4.0).

**To skip a release, close its pull request.** Neither Renovate nor the publish opens it again, and
the next release gets one of its own (ruling plan#2774; measured 2026-12-20 on a throwaway Gitea: of
Renovate's, an image's digest, a download and a major stayed closed on the next run, and two images'
next releases were opened; of the publish's, a major stayed closed).

**An open pull request follows `dev`.** Each Monday's run makes it again on `dev` as it is then, so
its checks run afresh, and one that Gitea removed from the merge queue gets the new commit the daily
run waits for (ruling plan#2468). Renovate leaves a branch that holds another's commit, a session's
say, as it is (measured 2026-12-20 on a throwaway Gitea: once `dev` had moved, all 15 open pull
requests holding Renovate's commit alone moved onto it; one with another's commit and a closed one
did not).

**Renovate runs on the system daemon, on Gitea's network.** Gitea answers on the host's loopback
alone, which no container on josh's rootless daemon reaches; on Gitea's network a container reaches
Gitea by its name and the internet both (measured 2026-12-20).

**The refresh's account** is handed no credential, and its unit (`shekel-update-refresh.service`)
lists what it may see and reach. Of the disk: the system's programs, what names and certificates are
looked up in, `update.sh`, what the preparation shares, and its own folder, all it can write that
outlives the run. Nothing else of this host's is there, a token, a home or another service's file.
Of the network: the host's network card alone, `enp19s0`, so it reaches PyPI, GitHub for uv's own
Python, and the LAN, where the resolver is, and no address or local socket of this host's own and
none of Docker's networks. Its memory, tasks and CPU are limited; how much of the disk its folder
may fill is not.

## Where everything lives

| Path | Owner | What |
| --- | --- | --- |
| `/etc/shekel-update/update.env` | root, 0600 | `REPOSITORY=http://127.0.0.1:3000/OWNER/NAME.git`, the repository it all runs on |
| `/etc/shekel-update/gitea` | root, 0600 | the update account and its token, `username=` and `password=` lines |
| `/etc/shekel-update/renovate` | root, 0600 | Renovate's account and its token, the same two lines |
| `/usr/local/lib/shekel-update/update.sh` | root | what each unit but the alert runs |
| `/usr/local/lib/shekel-update/tools` | root | the alert's program (`install.sh`, `ALERT`) |
| `/var/lib/shekel-update/clone` | josh, 0700 | josh's clone, made by the first run |
| `/var/lib/shekel-update/keyed` | josh, 0700 | uv's cache and Python for the clone's venv |
| `/var/lib/shekel-update/share` | josh, 0755 | the copy of `dev` and its uv, which the refresh reads |
| `/var/lib/shekel-update/refresh` | `shekel-update-refresh`, 0755 | the refresh's clone and what it found, which the publish reads; each run empties it first |

systemd hands each unit its credentials; no token is in the environment or in josh's home.

## Before apply

**The two accounts**, Josh, in a terminal of his own, as the sessions' account is made
(`forge/gitea/README.md`, "The accounts"): restricted Bot accounts with no password, each address
`<account>@forge.invalid`, the form the publish names each commit's author by:

```bash
docker exec gitea gitea admin user create --username shekel-update \
    --email shekel-update@forge.invalid --fullname "Shekel updates" --user-type Bot --restricted
docker exec gitea gitea admin user create --username shekel-renovate \
    --email shekel-renovate@forge.invalid --fullname "Shekel Renovate" --user-type Bot --restricted
sudo install -d -m 0700 /etc/shekel-update
tok=$(docker exec gitea gitea admin user generate-access-token --username shekel-update \
    --token-name update --scopes write:repository,read:issue --raw) &&
    printf 'username=shekel-update\npassword=%s\n' "$tok" |
    sudo install -m 0600 /dev/stdin /etc/shekel-update/gitea; unset tok
tok=$(docker exec gitea gitea admin user generate-access-token --username shekel-renovate \
    --token-name renovate --scopes write:repository,write:issue,read:user,read:organization \
    --raw) &&
    printf 'username=shekel-renovate\npassword=%s\n' "$tok" |
    sudo install -m 0600 /dev/stdin /etc/shekel-update/renovate; unset tok
echo 'REPOSITORY=http://127.0.0.1:3000/OWNER/NAME.git' |
    sudo install -m 0600 /dev/stdin /etc/shekel-update/update.env
```

The update account's scopes: a push and a pull request need `write:repository`; the publish and the
queue read each pull request's timeline at `/issues/N/timeline`, which answers 403 without
`read:issue`. Renovate's are what its Gitea calls reach (`modules/platform/gitea` of 45.44.5, read
2026-12-20): the repository and its pull requests, and three that each answer 403 without their own
scope: its account (`/user`, `read:user`), an organization's labels (`/orgs`, `read:organization`)
and a comment on a pull request (`write:issue`). Measured 2026-12-20 on a throwaway Gitea 28.4.0
with the live one's settings.

**The repository's settings**, Josh, on `OWNER/NAME`:

- Collaborators: `shekel-update` and `shekel-renovate`, each with **Write**.
- Branches, the rule for `dev`: direct pushes refused, and the merge allowlist on, naming
  `shekel-update` and never `shekel-renovate`. Whom else it names is `dev`'s rule's own (plan#4381,
  plan#4383).

**On the host:** linger for josh (`loginctl enable-linger josh`), so his rootless daemon runs with
no session; `gcc` and `pg_config` (`postgresql-libs`), which the refresh builds psycopg-c with; and
the network card the refresh's unit names, which `ip -4 route show default` prints.
`install.sh apply` refuses where a tool is missing or a file above is not as it says.

## Install it

Josh, from a checkout of `dev`:

```bash
sudo forge/updates/install.sh apply
```

It installs `update.sh`, the alert's program, the refresh's account, the folders and the units, and
starts Renovate's and the Monday update's timers. Run again after any change in this folder or in a
file its `ALERT` lists; it changes nothing that is already so.

**The daily run's timer stays off until Gitea runs a merge queue** (version 29; plan#4381). On
28.4.0 the queue's call answers 404, so each pull request ready to land counts as a failure each
day. Once Gitea is 29:

```bash
sudo systemctl enable --now shekel-update-daily.timer
```

## Check it

Each unit runs by hand at once, and its log is the journal's:

```bash
sudo systemctl start shekel-update-renovate.service
sudo systemctl start shekel-update-prepare.service    # then the refresh and the publish run by themselves
sudo systemctl start shekel-update-daily.service
journalctl -u 'shekel-update-*' --since today
```

The whole of it but the daily run was installed, run and removed so on this host, 2026-12-21, on a
repository made for it. Renovate opened 18 pull requests in 42 s, the pull of its image included,
and once `dev` had moved it moved all 18 onto it, in 62 s. The preparation, started alone, took 0.6
s; the refresh followed it and took 21 s, then the publish, which opened 3, 4 s. Under the refresh's
unit a program reached PyPI and GitHub, and none of Gitea, a database, production's app, the Docker
API, an edge network, this host's own addresses or its local sockets; nothing was in its root but
what the unit lists, and no token, the clone, a home or another service's file could be read.

A failure files a card in the plan ("The weekly update on this computer failed"), and a failure to
file one pushes its log to Josh's phone (`notify-failure@`). Both ran there that day. With its
network card renamed the refresh failed in 51 s, the publish did not run, and one alert filed one
card, naming the refresh and that run. Before the alert had files of its own, the same failure on a
fresh install crashed it, and the push went out (ruling plan#5159).

Renovate exits 0 for a run that found or proposed nothing, a registry being down, say, so its unit
fails unless its log says that it finished, looked up every pin and pushed every update
(`renovate_run.py`), and the journal's lines starting `renovate: failed:` say which did not. A good
run warns once, that GitHub's API limits a caller with no token.

## Replace a token

Mint a new one as above under a new `--token-name`, write it over the file (`sudo install -m 0600`
replaces it), and delete the old one as `forge/gitea/README.md`, "To replace the token", says. The
next run reads the new one; nothing need be restarted.

## Remove it

```bash
sudo forge/updates/install.sh remove
```

It stops and deletes every unit, the timers' record of when each last ran, the refresh's account,
`/var/lib/shekel-update`, `/usr/local/lib/shekel-update` and Renovate's image. Left, for Josh to
delete by hand: the three files in `/etc/shekel-update`, and the two accounts in Gitea (Site
Administration, User Accounts), which deletes their tokens too.
