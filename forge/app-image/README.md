# The build of production's image on this host

`sudo shekel-build` builds production's image from the newest commit of `main` in this host's Gitea,
and puts it in root's record of builds (step#4380, ruling#6094). Whoever runs it chooses nothing
about what is built, and nobody but root can put an image in the record. So an image there needs no
signature, key or registry to say where it came from: it is as good as the `main` that Gitea's
folder held.

**It changes nothing that runs, and no deploy runs its images yet.** Releases ship from GitHub, and
the deploy takes an image CI signed there, until the switch-over. Until then the `main` in Gitea is
a copy's, kept for trials: nothing keeps it in step with GitHub's, and it may hold commits that
never landed. step#6096 makes the deploy take an image from this record instead, which is emptied
first, once the real `main` is in Gitea (step#4383).

## Building

```bash
sudo shekel-build; echo "exit=$?"
```

It takes no argument and refuses one. An account in the group `shekel-deployers` runs it with no
password, and a session only on the developer's word (ruling#6402). The build is a unit of root's,
`shekel-build.service`, so a terminal that closes stops only what it was shown, and
`journalctl -u shekel-build` holds every run's output. Started while a build runs, it waits for that
one and starts no other.

It takes about a minute (`forge/ci-runner/README.md`, "Building the app image"). A build that worked
prints `built shekel.invalid/app@sha256:DIGEST, kept in /var/lib/shekel/builds/STAMP`, and exits 0.
A line `homelab-apply-hold: refused` after that one says only that no old build was removed, since a
deploy, a restore or an install was running.

One that did not work prints `nothing was built:` and why, with the end of the build machine's
console once there was a machine, and exits 1. It has changed nothing: the record holds what it
held, and its image is out of Docker. Put right what it names and run it again.

**One that hangs** is ended after 20 minutes. systemd says `start operation timed out`, nothing says
why, and the console is in CI's journal, by the STAMP in the line
`building shekel.invalid/app:STAMP`:

```bash
sudo journalctl --namespace=shekel-ci --identifier=shekel-build-STAMP
```

**To stop one**, `sudo systemctl stop shekel-build`. That ends its machine and takes away the
machine's disks and network, the record keeps what it held, and the next build deletes what the
stopped one had written.

**Building again with no new commit** makes a new image of the same commit, with today's packages
from Debian. That is the rebuild by hand of ruling#4501.

## What a build does

1. **It reads `main`** from Gitea's own folder on this host, by a git that runs as Gitea's account,
   into a mirror of root's (`forge/host/mirror.py`). It never asks the port Gitea answers on, which
   any program here could take while Gitea is down. No other branch, pull request or tag is read. Of
   the folder itself root asks only that `main` moved forward since the last build.
2. **A sealed machine builds it**, one of CI's, on a slot of its own, with no internet, no secret
   and no runner (`forge/ci-runner/README.md`, "Building the app image"). There next year's tax law
   is checked in the image itself, from December 1.
3. **Root checks what the machine left**, and trusts none of it: the archive must name the one image
   asked for and no other, labelled with that commit, each part matching its digest. Root writes the
   archive again from those parts, and Docker loads root's (`image_archive.py`).
4. **Docker is asked** for the image by its digest, and must name that commit.
5. **The build goes in the record.** Then the oldest builds past the newest five go, their images
   with them, but for one a container still uses. A deploy, a restore or an install holds the lock
   this takes, so while one runs none goes, and the next build takes them.

## The record

`/var/lib/shekel/builds/STAMP/`, a folder for each build, named by its time in UTC. The folder is
the build itself, so no list beside it can disagree with it (`builds.py`):

| File | What |
| --- | --- |
| `image.tar` | The image's archive, as Docker loaded it. The nightly off-site backup takes it, with the rest of `/var/lib/shekel`. |
| `commit` | The commit of `main` it was built from. |
| `reference` | Its full reference, `shekel.invalid/app@sha256:DIGEST`, which is what a deploy runs. |

A folder whose name begins `.partial-` is no build: one was cut short there, and the next build
deletes it.

**An image that is gone from Docker** comes back from its archive, on this host or on a new one once
the folder is restored from the backup:

```bash
docker image load --input /var/lib/shekel/builds/STAMP/image.tar
docker image inspect "$(cat /var/lib/shekel/builds/STAMP/reference)" \
    --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

The second line prints the build's `commit`.

## When it refuses

- **`branch main cannot be fetched`, with `non-fast-forward`:** Gitea's `main` no longer holds the
  commit root last built, so its history was replaced. Find out who did that and why before anything
  else. Once the new history is known to be right, root forgets the old one with
  `sudo rm -r /var/cache/shekel-build`.
- **`branch main cannot be fetched`, with `it has no refs/heads/main`:** Gitea's `main` is gone. A
  branch or a tag of a name like it is never built in its place.
- **`branch main cannot be fetched`, with `does not appear to be a git repository`:** Gitea's data
  is not where this builder looks, `/var/lib/homelab-forge/data`. Until step#6275 moves it there, it
  is in the forge's old folder, and after it only a release that holds the new path can build.
- **`Unit shekel-ci-network.service not found`,** or another unit of CI's, and exit 5: CI's machines
  are not set up here (`forge/ci-runner/README.md`), and systemd did not start the build.
- **`shekel-ci-slot prepare`:** `/var/lib/shekel-ci/images` does not hold one kernel and one root
  disk (`forge/ci-runner/README.md`, "Upgrading").
- **`shekel-ci-slot source`, or a build that hangs:** CI's machines may be set up from an older
  commit than the builder. An older script has no `source`, and an older root disk knows no build
  and waits at a shell.
- **`No space left on device`,** or another error of this host's own, comes after
  `nothing was built:` with the file it names.
- **A download that fails in the machine:** CI's inputs hold what a pushed commit pins, and the
  filler fetches it when the commit reaches Gitea (`forge/ci-inputs/README.md`).
- **The tax law:** the console says which year is missing. The law is added in `main`, never here.

## Files

| File | What it is |
| --- | --- |
| `shekel-build.sh` | The command, `/usr/local/bin/shekel-build`. |
| `shekel-build.service` | The unit it starts, in CI's slice. Nothing enables it. |
| `shekel_build.py` | The build, in order. |
| `image_archive.py` | The check of the machine's archive, and root's own copy of it. |
| `builds.py`, `engine.py` | The record, and what Docker is asked. |
| `remove_old_builds.py` | The removal of old builds, run under the deploy's lock. |
| `conftest.py`, `shared_fixtures.py`, `stand_ins.py`, `test_*.py` | The tests, and the machine and Docker they stand on. |

Production's package, `homelab-shekel`, installs them, so they come from the same commit of `main`
as the deploy, by `sudo shekel-install` (`packages/homelab-shekel/PKGBUILD`). CI's machines they run
on are set up by `forge/ci-runner/README.md`, from `dev`, and by hand. So a change to what the two
ask of each other is applied to CI's machines before the release that needs it is installed.
