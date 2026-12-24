# homelab-apply and root-inputs-check: the runbook

What root runs on this host changes one way: Josh runs `sudo homelab-apply COMMIT`, reads every
change the install would make, and types the commit's first characters back (ruling#5335). Each
piece root runs is a local Arch package built from that commit (ruling#5333), so `pacman -Qkk` says
whether an installed file has changed since. `root-inputs-check` finds each file root acts on that
another account can write, at the end of every apply and each night. `shekel-install COMMIT` is
`homelab-apply` by a second name, which installs production's package from a commit of Shekel's
`main` and asks for no characters (ruling#5413, ruling#5295). This file says how the three work, how
`homelab-apply` is installed the first time, how a change reaches the machine, how one is undone,
and what the check does.

Only Josh runs `homelab-apply` and `root-inputs-check`, as root. A session has no `sudo` for either:
it writes a change in a repository and gives Josh the commit to apply. The one command a session may
run, on Josh's word, is `shekel-install`, which the `sudo` rule names, until his approval reaches
his phone (step#5226).

## How an apply works

`homelab-apply COMMIT` takes the full 40-character id of a commit. In order:

1. It refuses unless it runs as root and from a terminal, and while `/etc/pacman.conf` lacks the
   line `IgnorePkg = homelab-*` (below).
2. It fetches the commit into root's own mirror of the source holding it, never from a checkout. The
   sources are `sources.toml`, beside the program (`sources.py`). Today it names two. Shekel has two
   branches, each of which takes a commit it holds, so only what landed past CI is installed: `dev`,
   which may install `homelab-apply` and the forge's package, `homelab-forge`, and `main`, which may
   install production's package, `homelab-shekel`, alone. The homelab's private repository has one,
   `main`, which takes a commit that descends from the one installed, and may install
   `homelab-notify` and `homelab-backup`. Every source is fetched at each apply, whichever holds the
   commit, and one that cannot be fetched refuses it.
3. Of the packages the commit holds (`packages/NAME/PKGBUILD`, `convention.py`), it builds those the
   branch taking the commit names, and says why it leaves out each other. Every chosen package is
   built and installed at every apply, so the machine matches the commit, not only where the commit
   changed.
   - **Their downloads.** Root reads the file `downloads` in each chosen package's folder, as text,
     running nothing of the commit's: each line names a list in the commit and a name in it, whose
     line there gives a file's sha256 and address (`forge/ci-inputs/tools.txt gitleaks`). It prints
     each (`homelab-forge downloads https://...`), then fetches it by `curl`, as an account made for
     it alone, which has the network and is given the address and nothing else of the commit's. It
     refuses an address that is not plain `https`, one with no sha256, a file whose sha256 is
     another, and one over 100 MiB (`downloads.py`). So an apply needs each address to answer. A
     commit whose packages name none fetches none.
   - **The build.** It runs as an account made for it alone (`systemd-run`, `DynamicUser=`), with no
     network, for at most 10 minutes (`sandbox.py`).
   - **The re-pack.** Root then reads each package and writes it again itself, its `.PKGINFO` too,
     from the fields it checked. It refuses one with an install script, a `backup=` file, a field
     pacman would act on out of the diff's sight, such as `conflicts`, or a file another account
     could write (`build.py`).
4. It shows the diff: each file and link the install adds, changes or removes, a text file line by
   line, the units it restarts if they are running, the units it starts if they are not, and any
   package pacman would add from Arch's repositories (`diff.py`). A template, such as
   `notify-failure@.service`, is no unit: it is listed as `notify-failure@*.service`, which stands
   for all its instances, with each one running now. A character a terminal would act on is shown as
   its escape.
5. It asks for the first 7 or more characters of the commit, at the terminal. Anything else, or no
   answer, stops it with nothing installed (`approval.py`).
6. It takes the lock, and refuses while another install, or a run of production's deploy, holds it.
   Then it asks again what it showed: the source as root's sources file names it, each branch still
   taking the commit, and the same diff, the units' states with it. If any has changed, as when
   another apply installed while the question waited, it installs nothing and says to run it again.
7. It installs every package in one `pacman -U` transaction, so pacman refusing one refuses all, and
   records the commit as installed from the branch. Then it lets the lock go, reloads systemd and
   restarts the units it listed that are running, starts each unit a changed package enables that is
   not running, moves a branch root keeps to the commit, and runs the check (`install.py`). A unit a
   package enables is one its link in a `.wants/`, `.requires/` or `.upholds/` folder names; systemd
   would start it only at the next boot. Once pacman succeeds each of these runs, though one before
   it fails, but for the restart, which waits on the reload: when systemd cannot read its units
   again, no unit is restarted on the definitions the install replaced. A failure among them ends
   it, exit 1, with `homelab-apply: COMMIT is installed, but:` and each failure.

It holds the lock for steps 6 and 7's install and record alone, never while it fetches, builds, asks
or restarts, so a question left unanswered stops no deploy and no release (`alone.py`). Ctrl-C and
Ctrl-Z wait until the record is made. Ctrl-C then ends it before the restarts, which applying the
same commit again would not make, as it changes nothing: restart the units it listed by hand.

## Files

| File | What it is |
| --- | --- |
| `README.md` | This runbook. |
| `homelab_apply.py` | `homelab-apply`: the steps above, in order; and `shekel-install`, the same program by a second name. |
| `sources.toml`, `sources.py` | The sources, and how they are read. |
| `alone.py` | The lock one install holds, and `homelab-apply-hold`, by which production's deploy takes it. |
| `fetch.py`, `mirror.py` | The fetch into root's mirror, and the one way it runs git. |
| `convention.py` | The package convention: where packages are kept, which an apply installs, each version, and how a unit is enabled. |
| `sandbox.py` | How a build, or a download, is run as a throwaway account. |
| `downloads.py` | The files the packages name, fetched before the build. |
| `build.py` | The build with no network, and root's re-pack. |
| `diff.py`, `approval.py`, `terminal.py` | What Josh is shown, and his answer. |
| `install.py` | The install and what follows it. |
| `machine.py` | What both commands read of the machine and do to it. |
| `root_inputs_check.py`, `inputs.py`, `walk.py` | The check: what root acts on, and each path walked as the kernel walks it. |
| `root-inputs-check.service`, `.timer` | The check each night. |
| `refusal.py` | What either raises when it stops. |
| `conftest.py`, `throwaway.py`, `test_*.py` | The tests, and the throwaway repositories, builds and machines they stand on. |
| `checkout.py` | This checkout as a commit to build, for the test of each package under `packages/`. |

`packages/homelab-apply/PKGBUILD` is this folder's own package.

On the host:

| Path | What | Owner |
| --- | --- | --- |
| `/usr/bin/homelab-apply`, `/usr/bin/homelab-apply-hold`, `/usr/bin/root-inputs-check`, `/usr/bin/shekel-install` | Links to the commands. | root, the package's |
| `/usr/lib/homelab-apply/` | The commands, their modules and `sources.toml`. | root, the package's |
| `/usr/lib/systemd/system/root-inputs-check.*` | The check's service and timer, and the link in `timers.target.wants` that enables the timer. | root, the package's |
| `/var/lib/homelab-apply/mirrors/NAME.git` | Root's mirror of each source. Its refs `refs/homelab-apply/installed/BRANCH` record the commit last installed from each branch. | root, 0700 |
| `/var/lib/homelab-apply/builds/`, `lock` | Each apply's build, removed when it ends, and the lock one install, or production's deploy, holds. | root, 0700 |
| `/etc/pacman.conf`'s line `IgnorePkg = homelab-*` | Has an upgrade leave the homelab's packages alone (above). Made by hand, in no package. | root |
| `/etc/homelab-apply/keys/NAME`, `known_hosts` | Root's key for a source reached by `ssh`, and the host keys it trusts. Made by hand, in no package ("Root's key for the homelab"). Shekel's source needs neither. | root |

## Root's key for the homelab

The homelab's repository is private, and root moves its `main` to each commit it installs, so root
needs a GitHub key that can read and write that repository and no other: a deploy key.
**It is made before a `homelab-apply` whose sources name the homelab is installed**, on a new
machine too. From then on every apply fetches the homelab, and without the key each is refused with
`homelab's branch main cannot be fetched`, one of a Shekel commit included. `shekel-install` never
fetches it, so a release needs no key.

1. Make the key, and the host keys root trusts for GitHub, which GitHub publishes over HTTPS:

   ```bash
   sudo /usr/bin/bash -euo pipefail -c '
   export PATH=/usr/bin
   umask 077
   mkdir -p /etc/homelab-apply/keys
   [ -e /etc/homelab-apply/keys/homelab ] ||
       ssh-keygen -q -t ed25519 -N "" -C homelab-apply -f /etc/homelab-apply/keys/homelab
   curl -fsS https://api.github.com/meta |
       jq -er ".ssh_keys[] | \"github.com \" + ." >/etc/homelab-apply/known_hosts.new
   mv /etc/homelab-apply/known_hosts.new /etc/homelab-apply/known_hosts
   cat /etc/homelab-apply/keys/homelab.pub
   '
   ```

   It prints the key's public half, one line that begins `ssh-ed25519`. Run again, it keeps the key
   it made.

2. On GitHub, in the homelab repository's Settings, Deploy keys, Add deploy key: paste that line,
   and tick **Allow write access**.

3. Ask GitHub who the key is:

   ```bash
   sudo ssh -F none -o BatchMode=yes -o IdentitiesOnly=yes \
       -i /etc/homelab-apply/keys/homelab \
       -o UserKnownHostsFile=/etc/homelab-apply/known_hosts -o StrictHostKeyChecking=yes \
       -T git@github.com
   ```

   It answers `Hi SaltyReformed/homelab!`, naming the repository, and exits 1, as GitHub gives no
   shell. `Permission denied (publickey)` means step 2 is not done.

To take the key away, delete it on that GitHub page, then `sudo rm` its two files. No
`homelab-apply` runs after that until another is made.

## The line in pacman.conf

An upgrade must leave the homelab's packages alone. No repository has a package of their names, but
anyone can publish one in the AUR, and `yay -Syu` would offer it over the approved one, whose
version, `rCOUNT.ID`, ranks below every numeric one (`convention.py`). pacman and yay both leave
alone what `IgnorePkg` names. Josh adds it by hand, once, before the first install, since
`/etc/pacman.conf` is the package pacman's:

```bash
sudo sed -i '/^\[options\]$/a IgnorePkg = homelab-*' /etc/pacman.conf
pacman-conf IgnorePkg
```

The second command prints `homelab-*`. `homelab-apply` refuses to run without the line, and
`root-inputs-check` finds it missing at the end of each `shekel-install`, which runs without it, and
each night, as when a `pacman.conf.pacnew` is taken whole. The line changes nothing for a package of
any other name. An upgrade offered one of these says so in one line, `ignoring package upgrade`, and
goes on. Were a repository's package ever to need a newer version of one, pacman would ask whether
to leave that package out.

## Installing it the first time

`homelab-apply` installs itself: its first install runs the program from a root-only copy of the
commit, which reads that copy's own `sources.toml`, and the apply is the same as every later one.
The commit is one of `dev`'s that holds this folder and its package. The line in `pacman.conf` and
root's key for the homelab come first (both above): it refuses without the line, and that file names
the homelab. No file of a checkout runs as root: root fetches the commit itself into a folder of its
own, and stops unless `dev` holds it.

```bash
sudo /usr/bin/bash -euo pipefail -c '
export PATH=/usr/bin
commit=$1
work=$(mktemp -d)
trap "rm -rf $work" EXIT
git clone --quiet --bare --single-branch --branch dev --no-tags \
    https://github.com/shekel-budget/Shekel.git "$work/shekel.git"
git -C "$work/shekel.git" merge-base --is-ancestor "$commit" dev \
    || { echo "$commit is not in dev: stopped" >&2; exit 1; }
mkdir "$work/tree"
git -C "$work/shekel.git" archive "$commit" forge/host | tar -x -C "$work/tree"
python3 -EsB "$work/tree/forge/host/homelab_apply.py" "$commit"
' first-install COMMIT
```

`COMMIT` is the commit's full id. `mktemp` makes a folder only root can read, and the `trap` removes
it when the script ends, however it ends.

The diff lists every file of the package as new, and the check's timer, which the package enables,
as started if not running. Once the characters are typed, it installs, starts the timer, and the
check runs. **The check's first run fails:** it lists each file root acts on that another account
can write today, and the apply ends `is installed, but:` with that list, exit 1. The lane records
what it lists on step#5224, whose later steps close each one, never in this repository, which is
public.

## A change, from a session to the machine

1. A session writes the change in Shekel's tree: a package under `packages/` and the files it
   installs, kept where the repository keeps them. A package's name begins `homelab-`, as no
   repository's does, so that pacman never takes an unrelated package for it (`sources.py`). It
   lands in `dev` by a pull request, past CI.
2. It gives Josh a commit of `dev` that holds the change, by its full id, and says what the diff
   will show.
3. Josh runs `sudo homelab-apply COMMIT`. He sees where the commit was fetched, each package left
   out and why, then the diff and the question.
4. He types the commit's first 7 or more characters, or anything else to stop it.
5. It prints pacman's output and each step after it: the commit recorded, the units restarted and
   started, and the check finding nothing.

A source whose rule is `descends from installed`, the homelab's, takes only a commit whose history
holds the one installed from its branch, and the branch's newest commit, so an approved change is
never undone silently, and root moves the branch to each commit it installs (ruling#5336). So a
homelab change is a commit on a branch of its own, pushed, never on `main`: the apply is what puts
it there.

Until step#5340, `/opt/docker` is a checkout of the homelab's `main` that the nightly snapshot and
`update-stack` also commit to and push. So, around an apply of a homelab commit:

- **Before:** run `/opt/docker/scripts/git-snapshot.sh`, so `main` holds every change made there,
  then merge `main` into the branch and push it. The commit to apply is that merge.
- **After:** run `git -C /opt/docker pull --ff-only`, as `josh`. Until then the next snapshot's push
  is refused, since `main` has moved on without that checkout.

## shekel-install: production's package

`shekel-install COMMIT` is the same program, started by its second name (`homelab_apply.py`). It
installs production's package, `homelab-shekel` (`packages/homelab-shekel`), and nothing else, from
a commit of Shekel's `main`, so a release's files reach the machine as its image does: every release
is `sudo shekel-install COMMIT`, then `sudo shekel-deploy` (ruling#5433). It is an apply's steps,
but for these:

- It opens no terminal and asks for no characters: Josh's word is the approval (ruling#5295).
- It installs though `/etc/pacman.conf` lacks the line `IgnorePkg = homelab-*` (above), and the
  check that ends it finds the line missing. The package installed before it was as exposed, so a
  refusal would protect nothing, and a release would wait for a line only Josh's password adds.
- It fetches Shekel's source alone, so another source that cannot be reached never stops a release.
- It takes only a commit `main` takes, and builds, installs and records only what `main` installs.
  `dev`, which holds every commit of `main`, takes the commit too; shekel-install says it leaves out
  `dev`'s packages, and records the commit as `main`'s alone. A commit only `dev` holds is refused,
  so no apply of a `dev` commit installs production's package, and nor does `homelab-apply` of one,
  since `main` alone names it in the sources.
- It refuses a commit of `main` that holds none of the packages `main` installs, one from before
  production's package was kept here, rather than install nothing and record it.

It prints where the commit was fetched, each package left out and why, every file the install
changes, pacman's output and each step after it, as an apply does. Any commit `main` holds, an older
one too, is taken, so the files of an older release are installed by its commit, as a rollback's
warning names it.

The deploy, the emergency command and the restores hold the same lock as every install, for their
whole run, from before they read a file of their tree: the launcher
(`deploy/shekel-deploy-launcher.sh`) starts each by `homelab-apply-hold`, which takes the lock and
becomes it. So an install never replaces a file under a run, and a run never starts during an
install. Each refuses while the other runs, saying so. `homelab-shekel` depends on `homelab-apply`
for that program, so pacman refuses production's package on a machine without it.

### The first install of production's package

Once `homelab-apply` is installed from a commit of `dev` that holds `shekel-install`, Josh installs
production's package by the command itself, with the full id of a commit of `main` that holds
`packages/homelab-shekel`:

```bash
sudo shekel-install COMMIT
```

pacman refuses a file the package installs that is on the machine already and in no package's list,
so what an earlier deploy left at those paths is removed first: on this host, when production moved
to the package on 2026-12-22 (step#5223), the link `/usr/local/bin/shekel-deploy`.

## Undoing an apply

Apply a commit that reverts it. In Shekel, revert the change by a pull request into `dev`, then
apply the commit of `dev` that holds the revert: every package is built from that commit, so the
machine matches it again. The same holds for a source whose rule is `descends from installed`, which
takes no older commit. Shekel's `dev` takes any commit it holds, an older one included, and pacman
installs the older version (measured 2026-12-21), but a revert keeps the installed commit `dev`'s
newest.

## The check

`root-inputs-check` lists everything root acts on (`inputs.py`):

- for each unit that runs as root: each program it runs, and the script an interpreter runs, its
  environment files, its credentials' sources, and its working and writable folders; and each loaded
  unit's own file and drop-ins, whatever account it runs as;
- the entries of `/usr/local/bin` and `/usr/local/sbin`, first on `sudo`'s path;
- pacman's hooks and the programs they run;
- the login screen's theme, and its fonts;
- every absolute path an installed root script names.

Of each path, every folder above it and each link on the way, it asserts that it is root's, that no
group or other account can write it by its mode or an ACL, and that a write tried as each other
account is refused; and of each program, that it is a package's file `pacman -Qkk` finds unchanged.
What Arch installed, unchanged, is trusted and not followed (ruling#5526): a file of a package whose
signature pacman accepted when it installed it, as `pacman -Qi` says (`Validated By`). `pacman.conf`
says whose it accepts, and this host's takes only a trusted key's; a repository added with
`SigLevel = TrustAll` would be trusted as Arch is. A package nobody signed is followed, whatever its
name: the homelab's own, and one built on this host.

It finds too that `/etc/pacman.conf` lacks the line that has an upgrade leave the homelab's packages
alone (above).

It runs at the end of every apply, and each night at about 04:30 by its timer, which alerts through
`notify-failure@` when it fails. By hand:

```bash
sudo root-inputs-check
```

It prints each finding on a line of its own, why root acts on the path, the path and what is wrong,
then the number found, and exits 1 on any. It runs as root in no sandbox: a path mounted read-only
for it would refuse every write it tried, and it would measure nothing. What it finds names paths on
this host, so it goes on the card that closes it, never in a commit.

## The tests

```bash
pytest forge/host -c /dev/null -q
```

They build, re-pack and install packages into throwaway machines, as the test's account, each with a
pacman database and repository of its own: they need `makepkg` and `strip`, `pacman`, `repo-add`,
`gpg`, which pacman's own package depends on, `fakeroot`, `bsdtar`, `setfacl`, `curl`, `openssl`,
`/usr/bin/python3`, and a temporary folder that takes ACLs. What a package downloads there, the test
serves itself, on this machine. Each machine's `systemctl` and `busctl` answer from the units its
test gives it, so they need no systemd running. They read nothing of this host's pacman or systemd,
so they run on any machine with those, whatever its umask. CI's `tools` job runs them, with pacman
and makepkg from Ubuntu's archive.
