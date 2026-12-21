# The local copies of CI's inputs: the runbook

CI's job machines reach no internet (ruling#4457), but every job downloads its inputs: the lock's
packages, Python, images, actions and tools, each named by its publisher's public address. So this
host keeps a copy of each and answers for those addresses. This file says how to install that,
upgrade it, rebuild it and remove it. The machines themselves are `forge/ci-runner/`'s. The proofs'
output names this host's addresses, so it is in the private `shekel-audits/ci-inputs-2026-12-17/`
(ruling#4448).

## How it works

Two programs share one folder, the store, and nothing else:

- **The filler** (`filler.py`) reaches the internet. Every 10 seconds it looks at each branch of the
  repositories it follows in Gitea, reads what the branch's commit pins (`pins.py`, which runs none
  of the commit's code), and fetches what is not stored yet. It keeps a file only if its fingerprint
  is the one pinned. Nothing pins PyPI's page of a build tool, so it takes only the tool's address
  from that and makes the page a job is served itself (ruling#4933). Debian's packages have no pin
  either, so it fetches them anew each day, and `apt` checks Debian's signature (ruling#4714).
- **The server** (`server.py`) answers the machines, as their HTTP proxy. It reads the store and can
  open no connection, so nothing a job asks makes this host fetch anything (ruling#4715). What is
  not stored it refuses. It ends the publishers' TLS with a certificate of its own, which only a
  machine's root disk trusts.

The server does not say that a file is the right one. Each client checks that itself, against the
same pin: uv by the lock's sha256, Docker by an image's digest, git by an action's commit and `apt`
by Debian's signature.

A job may start before the filler has looked at its commit. Its requests then wait, for up to 10
minutes, until the filler has finished a pass that began after they were made.

**An action's release tag** is stored beside its commit. CI's landing check takes an update of an
action only at the commit that its repository tags with the release (ruling#2474,
`tools/quill/_versions.py`), and asks for that tag. The filler asks the action's repository, and
makes the tag itself only when it names the commit pinned. So a release whose tag names another
commit reads there as one that is not tagged, and the filler's log says which commit it names. A
list of tags always waits for the filler's next pass, since the repository may be stored without the
newest one.

**An action's archive is always refused.** Gitea's runner asks for one before it fetches the action
by git, and never checks it against the pinned commit (finding#4710). So the server's log holds a
line `refused (not stored) GET https://codeload.github.com/...` for each action a job uses, and that
is expected (ruling#4904).

**What is not covered:** main's newest release, which CI's `image` job pulls by its tag. No commit
pins it, so it is never stored, and that job cannot pass in a machine yet (finding#4897, for
step#4378 to settle).

## Files

| File | What it is |
| --- | --- |
| `README.md` | This runbook. |
| `server.py`, `store.py` | The server, and how it reads the store, whose layout `store.py` describes. |
| `filler.py`, `pins.py`, `inputs.py`, `stock.py`, `web.py` | The filler: the branches, what a commit pins, how each kind of input is fetched, writing the store, and its one way to the internet. |
| `debian.py` | Debian's packages, and the daily look at how old they are. |
| `sandbox.py` | How the filler runs a program out of an image, uv or `apt`: with no network, and none of this host's files but its programs. |
| `publishers.py` | The one list of the sites the server answers for and the filler may ask. |
| `certificate.sh` | Makes the authority the machines trust, and the server's certificate. |
| `tools.txt`, `install-tools.sh` | The tools CI runs as downloaded binaries, each with its sha256, and what installs them. |
| `sysusers.conf`, `shekel-ci-*` | The filler's account and the units. |
| `install.sh` | Puts all of it on this host, and takes it away. |
| `install-test.sh` | The proof of the install: what is served, and that the server can open no connection. |
| `job-test.sh` | The proof from a job's side: one job in one machine, through Gitea. |
| `alter.sh`, `sealed-job.sh` | `job-test.sh`'s altered copies, and what its job asks for. |
| `conftest.py`, `stand_in.py`, `test_*.py` | The unit tests and their stand-in publishers. CI's `tools` job runs them. |

On the host:

| Path | What | Owner |
| --- | --- | --- |
| `/var/lib/shekel-ci/inputs/` | The store. At most 20 GB, and not in any backup. | `shekel-ci-filler` |
| `/var/lib/shekel-ci/filler/` | The filler's copy of the repositories' branches, and when each input was last named. | `shekel-ci-filler`, 0700 |
| `/usr/local/lib/shekel-ci-inputs/` | The programs. | `root` |
| `/usr/local/sbin/shekel-ci-inputs` | `install.sh`, installed. | `root` |
| `/etc/shekel-ci-inputs/certificate/` | `ca.crt`, which a root disk trusts, and `server.pem`, the server's key and certificate. | `root` |
| `/etc/shekel-ci-inputs/filler.env`, `gitea` | Which repositories the filler follows, and the token it reads them with. Both are made by hand. | `root` |

An input stays for 30 days after the last branch that named it is gone. While less than 5 GB of the
store's 20 is free, the ones unnamed the longest go sooner.

## Installing it

It comes after the machines' network and slots (`network.sh apply`, then `slot.sh apply`,
`forge/ci-runner/README.md`), whose scripts and journal it uses, and before their root disk, which
must trust the authority made here.

1. `bubblewrap` and `jq` are installed: `pacman -Q bubblewrap jq`.
2. The filler's account in Gitea and its two files: `forge/gitea/README.md`, "The accounts".
3. From the checkout:

   ```bash
   sudo forge/ci-inputs/install.sh apply
   sudo forge/ci-inputs/install-test.sh
   ```

   `apply` may be run again at any time. It changes nothing that is already right, and repairs what
   a failed run left. The proof waits until the filler has fetched everything. An empty store took
   it under 3 minutes (2026-12-16).
4. The machines' root disk, built and installed as `forge/ci-runner/README.md`, "A machine's
   images", says.
5. The proof from a job's side, from the account whose git holds the sessions' token
   (`forge/gitea/README.md`):

   ```bash
   sudo forge/ci-inputs/job-test.sh
   ```

**The filler follows two repositories,** Shekel's and `josh/scratch`, where `job-test.sh` pushes.
That proof cannot use Shekel's: its machine would be registered there, and one of CI's own jobs
could take it.

**One of them must always hold a branch with Shekel's Dockerfile.** Debian's packages are fetched
for the steps the branches name, so with no such branch they are not fetched anew, and after two
days the daily look fails each morning.

**To follow another repository,** add `shekel-ci-filler` to it in Gitea with Read, add its address
to `REPOSITORIES` in `/etc/shekel-ci-inputs/filler.env`, with a space before it, and run `apply`
again.

**Before a repository the filler follows is deleted or renamed in Gitea,** change `REPOSITORIES` and
run `apply` in the same way. The filler goes on fetching for the others, but finishes no pass while
one of them does not answer, so a job waits 10 minutes for each input that is not stored.

## The proofs

**`install-test.sh`** runs on the host. A second `apply` must change nothing, and each program must
run under its own account and limits. The server must serve a stored file and a stored commit, and
refuse and log what it does not hold. Then a program under the server's own unit tries every address
this host reaches, a local socket and a write to the store, and must get none of them.

**`job-test.sh`** runs one job in one machine, on slot 63, as `forge/ci-runner/job-test.sh` does. It
pushes the checkout's commit to Gitea's scratch repository and waits for the filler, which must have
read that commit. The job:

- takes its checkout by an action, installs the lock, and builds the tests' database image and the
  app's image, by the repository's own actions and scripts;
- asks which commit that action's release tag names, as the landing check does;
- asks for an altered copy of a wheel, an image, an action's commit and a Debian package. Each has
  one byte changed. The server must serve each one, and uv, Docker, git and `apt` must refuse it;
- asks for a file that is not stored and a site that is no publisher, which the server must refuse.

The server must have refused nothing else but an action's archive. A job of CI's own that is refused
something in those minutes fails this proof too, since the log does not say who asked.

The commit is pushed without `tests/` and `forge/gitea/secret-check/`, in which Gitea's secret check
finds what looks like keys. So this proof does not run the tests.

## When a job is refused an input

The server says what it served and refused, in CI's journal. The filler says what it fetched and
could not, in this host's own:

```bash
journalctl --namespace=shekel-ci -u shekel-ci-inputs.service --since -1h | grep refused
journalctl -u shekel-ci-filler.service --since -1h
```

| The filler's log says | What it means |
| --- | --- |
| `nothing is fetched for BRANCH (COMMIT) of OWNER/NAME: ...` | The commit pins something by no fingerprint, or in a form `pins.py` does not read. The line names the file. Nothing is fetched for that commit until that is put right. |
| `not stored, and tried again in 600 s: ...` | The publisher did not answer, or its file is not the one pinned. |
| `not stored, ...: tag ACTION#TAG COMMIT: ...` | The action's repository has no such tag, or its tag names another commit than the one pinned beside it. Jobs that use the action run, and the landing check refuses an update to it. |
| `Debian's packages not fetched anew, ...` | The last day's stay in use. Builds stop once Debian's security list expires, 7 days after its date. |
| `Debian's packages left out those of a step apt refuses: ...` | A branch's `apt-get` step names a package Debian does not have, say. That branch's image cannot be built; the others' can. |
| `OWNER/NAME does not answer: ...` | Gitea is down, refused the filler's token, or holds no such repository that the filler's account may read. |
| Nothing about the input | No file `pins.py` reads names it. A test that runs an image by its tag alone is one way to get here: take the image from a file that pins it, as `tests/test_deploy/_dockerfile.py` does. |

The server's log may also say
`a connection ended early: the client left while ADDRESS was waited for`. The client lost patience
(uv does after 30 seconds) before the filler had looked, and asks again.

**What tells Josh:** the filler or the server failing five times in ten minutes, after which it
stays down until `install.sh apply`, and Debian's packages being over two days old, which a timer
looks at each day at 9:00 AM. All go through `notify-failure@.service`, as this host's other units
do.

## Changing what is covered

- **A tool:** a line in `tools.txt`, whose header says where each part comes from.
- **An image, an action or a package** in a file `pins.py` already reads needs nothing here.
- **A new file that names inputs, or a new form** of `apt-get` in the Dockerfile: `pins.py`, with
  its test, then "Upgrading it" below. Until it is installed, the filler fetches nothing for a
  commit that holds the new form.
- **A new site:** a line in `publishers.py`. The certificate names every site, so `apply` then makes
  a new authority, and the machines need a new root disk (below).

## Upgrading it

From a checkout that holds the change:

```bash
sudo forge/ci-inputs/install.sh apply
sudo forge/ci-inputs/install-test.sh
sudo forge/ci-inputs/job-test.sh
```

`apply` starts again only what a change reaches. The store stays.

**When `apply` says it made a new authority,** build and install the root disk again at once, before
`job-test.sh` (`forge/ci-runner/README.md`, "Upgrading"). Until then a machine trusts the old
authority, and every download over TLS fails in it. To replace the authority on purpose, delete
`/etc/shekel-ci-inputs/certificate` and run `apply`.

## Rebuilding it on a new host

The nightly off-site copy holds `/etc`, so the units, the certificate and the filler's two files
come back with it. The programs, the account and the store do not. Once Gitea is back
(`forge/gitea/README.md`, "After losing the host") and the network and slots are applied, do step 1
of "Installing it", then steps 3 to 5: `apply` puts the rest in place and the filler fills the store
again. The filler's account is in Gitea's own copy. If Gitea refuses its token, do step 2 as well.

## Removing it

Before the slots and the network, whose scripts it reads:

```bash
sudo shekel-ci-inputs remove
```

It takes away the units, the filler's account on this host, the programs, the certificate and every
stored input. Two things stay, and go by hand: `/etc/shekel-ci-inputs/`, which holds the filler's
token, and its account in Gitea (Site Administration, User Accounts).

```bash
sudo rm -r /etc/shekel-ci-inputs
```
