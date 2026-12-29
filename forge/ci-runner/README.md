# CI's job machines: the runbook

Shekel's CI runs on this host once its code moves to Gitea (step#4358). Each CI job runs in a
Firecracker machine of its own, made fresh from a read-only image and deleted when the job ends
(ruling#4430, ruling#4431). A machine reaches no internet: only a few ports on one address of this
host, where Gitea, the local copies of CI's inputs (`forge/ci-inputs/`) and the tracker's CI door
(step#4459) answer (ruling#4457). This file says how to set the host up and how to rebuild it. Every
step is written to name no address of this host or the LAN (ruling#4447). The proofs' output and the
sizing's record are in the private `shekel-audits/ci-runner-2026-12-14/` (ruling#4448); any other
figure here was read on this host on the date beside it. The folder is beside Gitea's and not in
`deploy/`, which is what production runs (ruling#4693).

## Files

| File | What it is |
| --- | --- |
| `README.md` | This runbook. |
| `sysusers.conf` | The `shekel-ci` system account, installed as `/etc/sysusers.d/shekel-ci.conf`. |
| `Dockerfile` | Builds the host's Firecracker and each machine's kernel and root disk; the pin of every download but Ubuntu's packages. |
| `forge-host-test-packages` | The Ubuntu packages `forge/host`'s tests need, one a line, and why each: the root disk installs them, and CI's tools job those its runner lacks. |
| `build.sh` | Runs one of the Dockerfile's targets on the rootless daemon, naming each file by its sha256. |
| `runner.yaml` | The machine's `/etc/gitea-runner/config.yaml`: where its registration is, and no Node download. |
| `kernel.config` | What the machine's kernel adds to Firecracker's microVM config. |
| `init.sh` | The machine's first process, `/usr/sbin/shekel-init`: disks, Docker, then the runner for one job, the app image's build, or a shell on the console when it was handed neither. |
| `app-image.sh` | The machine's `/usr/local/sbin/shekel-app-image`: builds the app image with no runner ("Building the app image"). |
| `as-runner.sh` | The machine's `/usr/local/sbin/shekel-as-runner`: a command run as the runner, in a job's environment. |
| `daemon.json` | The machine's `/etc/docker/daemon.json`: Docker logs warnings and errors to the console. |
| `uv.toml` | The machine's `/etc/uv/uv.toml`: uv trusts the system's authorities, the one of CI's inputs among them. |
| `hosts` | The machine's `/etc/hosts`. |
| `machine.json` | The machine's Firecracker config: kernel, disks, CPUs and memory. |
| `network.sh` | The sealed network: its table, the CI address, firewalld's zone, the relays, the folder of the plan tracker's front's socket, and each slot's tap. |
| `network-test.sh` | The sealed network's proof, from inside two machines. |
| `slot.sh` | The slots: their accounts, CI's slice, the slot unit, and the unit's steps. |
| `slot-test.sh` | The slots' proof: three machines in turn on one slot. |
| `job-test.sh` | The whole path's proof: one job, pushed to Gitea's scratch repository, in one machine. |
| `registration-test.sh` | The proof of a slot's registration, kept until a job on it has ended, and of a slot that keeps failing. |
| `proof.sh` | What the proofs here and in `../ci-inputs/` share: their verdicts, the test's slot, the network's targets. |
| `gitea-job.sh` | What the proofs that run a job through Gitea share, `job-test.sh`, `registration-test.sh` and `../ci-inputs/job-test.sh`: the push, the machines, the job's log. |

## Prerequisites

Each step needs `sudo` and is run once per host. Step 2 is not safe to run twice: it creates the
subvolume and appends a line to `/etc/fstab`.

### 1. Firecracker

The jailer locks each machine's Firecracker into a chroot, an account and a cgroup, and Firecracker
then puts a seccomp filter on each of its threads (its `docs/seccomp.md`). The jailer copies
`firecracker` into that empty chroot, so `firecracker` must be Firecracker's own static build:
Firecracker supports no other under the jailer, and a dynamically linked one finds no C library
there. Arch's package is linked against glibc (CachyOS's 1.18.0-1.1, measured 2026-12-14), so it is
not used. `build.sh` fetches the release the Dockerfile pins, checks its sha256 and unpacks the two
programs; it needs the rootless daemon running.

```bash
out="$(mktemp -d)"
forge/ci-runner/build.sh firecracker "${out}"
file "${out}"/firecracker-* "${out}"/jailer-*
sudo install -m 0755 "${out}"/firecracker-* /usr/local/bin/firecracker
sudo install -m 0755 "${out}"/jailer-* /usr/local/bin/jailer
rm -r "${out}"
pacman -Q firecracker && sudo pacman -R firecracker
firecracker --version && jailer --version
```

Firecracker's policy tests it on host kernels 5.10, 6.1 and 6.18 alone, and calls any other
unvalidated (its `docs/kernel-policy.md`). This host runs a later one (7.3 on 2026-12-16), so the
proofs below are what says that it works here.

`file` must call each `static-pie linked`. The last line must print `v1.18.0` twice, and
`command -v firecracker` must name `/usr/local/bin`.

### 2. The storage subvolume

The machines' scratch disks are written hard and deleted after every job. They live in a btrfs
subvolume of their own, `@shekel-ci`, a sibling of `@` at the top of the filesystem, as `@docker`
is. So snapper's snapshots of `/` never hold them. The subvolume is mounted at `/var/lib/shekel-ci`
with copy-on-write off for everything made in it.

```bash
uuid="$(findmnt -no UUID /)"
sudo mkdir -p /mnt/btrfs-top
sudo mount -o subvolid=5 "UUID=${uuid}" /mnt/btrfs-top
sudo btrfs subvolume create /mnt/btrfs-top/@shekel-ci
sudo umount /mnt/btrfs-top && sudo rmdir /mnt/btrfs-top
```

Then add the fstab line, with the same options as `@docker`'s, and mount it:

```bash
sudo cp /etc/fstab "/etc/fstab.bak-$(date +%F)"
printf 'UUID=%s\t/var/lib/shekel-ci\tbtrfs\trw,noatime,compress=zstd:1,ssd,discard=async,space_cache=v2,subvol=/@shekel-ci\t0 0\n' \
    "${uuid}" | sudo tee -a /etc/fstab
sudo mkdir -p /var/lib/shekel-ci
sudo systemctl daemon-reload
sudo findmnt --verify
sudo mount /var/lib/shekel-ci
sudo chattr +C /var/lib/shekel-ci
```

`findmnt --verify` must report `0 errors`; it is run after `mkdir`, since it counts a missing mount
point as an error. `lsattr -d /var/lib/shekel-ci` then shows `C`.

### 3. The `shekel-ci` account

The account that registers each job's runner with Gitea; the machines `network-test.sh` boots, and
one booted by hand, run as it too. It is in no group but its own, so it cannot reach the system
Docker daemon, which is root on this host.

```bash
sudo install -D -m 0644 forge/ci-runner/sysusers.conf /etc/sysusers.d/shekel-ci.conf
sudo systemd-sysusers /etc/sysusers.d/shekel-ci.conf
id shekel-ci
```

`/etc/sysusers.d` may not exist yet, so `install -D` makes it.

### 4. CI's address range

CI takes `10.250.0.0/16`:

- each machine's tap gets a `/30` from `10.250.0.0/24`;
- the one host address the machines may reach is `10.250.255.1`.

`network.sh` holds both, and only it.

Before building on a host, check that the range is still clear:

- none of the router's networks, including VPN tunnels, may overlap it;
- no Docker network on the host may hold it (`docker network inspect`);
- `ip route get 10.250.255.1` must name the default gateway, not a local interface.

## A machine's images

Each machine boots from two read-only files: its kernel, `vmlinux-<sha256>`, and its root disk,
`rootfs-<sha256>.ext4`. They are built on the rootless daemon, never the system daemon, which runs
production. On this host the kernel's build took 78 seconds and the root disk's 27 (2026-12-14).

The root disk trusts the authority of the server of CI's inputs, which
`forge/ci-inputs/install.sh apply` makes, so that comes first (`forge/ci-inputs/README.md`,
"Installing it"). `build.sh` refuses to build a root disk without it.

```bash
out="$(mktemp -d)"
forge/ci-runner/build.sh kernel "${out}"
forge/ci-runner/build.sh rootfs "${out}"
sudo install -d -m 0755 /var/lib/shekel-ci/images
sudo install -m 0444 "${out}"/vmlinux-* "${out}"/rootfs-*.ext4 /var/lib/shekel-ci/images/
rm -r "${out}"
```

The images belong to root and nobody may write them, so no slot's account can change one. A machine
reaches them through hard links in its jail, on the same subvolume.

**The kernel** is a kernel.org 6.18 long-term release: Firecracker 1.18 supports 6.18 guests until
at least 2028-06-01 (its `docs/kernel-policy.md`). Its config is Firecracker's own for 6.18 guests,
with `kernel.config` merged in; the build fails if any line of `kernel.config` does not hold in the
result. Firecracker builds that config on Amazon Linux's kernel, whose public source lags the
release it was written from (6.18.25 published, 6.18.39 in the config's header, on 2026-12-14), so
this one is built on kernel.org's, and booting it is the test. In a machine, `/proc/config.gz` holds
the config it was built from.

**The root disk** is Ubuntu 26.04 with Docker's own packages, git, Node 24 and Gitea's runner, and
`init.sh` as its first process. It also carries what CI's test job takes from GitHub's runner image,
as that image does (ruling#4610). Each was missing from the root disk on 2026-12-15:

- `libpq5`, which psycopg loads;
- `gcc`, `libc6-dev` and `libpq-dev`: every job's `uv sync --locked` builds `psycopg-c`, which
  `uv.lock` holds only as source, and the calendar sweep builds its clock with `gcc`
  (`scripts/moved_clock.c`);
- `curl` and `openssl`, which the nginx tests run on the job's machine; without `openssl`, they
  skip;
- `python3`, run as `/usr/bin/python3` by the stub `docker` the private cluster's tests write;
- `tzdata`, the system's time zones: the app cannot start without `America/New_York`.

It carries too the packages `forge-host-test-packages` lists, with which `forge/host`'s tests build
and install Arch packages as homelab-apply does (ruling#5747). That list is CI's one: the tools job
installs from it, with `sudo`, only the packages its runner lacks, so it runs no `sudo` on a machine
here, which has none. A change to the list takes a new root disk, built and installed as above.

`init.sh` formats the blank scratch disk and puts on it Docker's data, `/tmp`, `/var/tmp`, `/root`
and the runner's home: everything a job writes. It also makes `/dev/fd`, which the kernel's `/dev`
lacks and a shell's process substitution opens. The runner's account is GitHub's: `runner`, uid
1001, in `docker`. A job runs as it through `shekel-as-runner` (`as-runner.sh`), the one home of a
job's environment, which makes the runner's runtime directory, where `scripts/test.sh`'s cluster
puts its socket. Docker keeps images in containerd's store, its default since Docker 29, under
`/var/lib/docker`. No image is pre-pulled (ruling#2471).

## Booting a machine by hand

A machine booted by hand runs a shell on its serial console, in this terminal, in the place of the
runner. Each step is root's. Name the two images `build.sh` printed:

```bash
id=by-hand
jail="/var/lib/shekel-ci/jail/firecracker/${id}/root"
sudo install -d -m 0755 "${jail}"
sudo ln /var/lib/shekel-ci/images/vmlinux-<sha256> "${jail}/vmlinux"
sudo ln /var/lib/shekel-ci/images/rootfs-<sha256>.ext4 "${jail}/rootfs.ext4"
sudo install -m 0444 forge/ci-runner/machine.json "${jail}/machine.json"
sudo truncate -s 20G "${jail}/scratch.img"
sudo chown shekel-ci:shekel-ci "${jail}/scratch.img"
sudo jailer --id "${id}" --exec-file /usr/local/bin/firecracker \
    --uid "$(id -u shekel-ci)" --gid "$(id -g shekel-ci)" \
    --chroot-base-dir /var/lib/shekel-ci/jail --cgroup-version 2 \
    -- --no-api --config-file machine.json
```

`truncate` makes the scratch disk a sparse file of zeros, so it takes no space until written. A
machine booted this way has no network device; `network-test.sh` boots machines that have one. The
machine's shell opens once Docker is up. There, `docker info` names the containerd store
(`driver-type: io.containerd.snapshotter.v1`), and `touch /x` is refused (`Read-only file system`).
`exit` powers the machine off and Firecracker exits. Then delete the jail, scratch disk and all:

```bash
sudo rm -r "/var/lib/shekel-ci/jail/firecracker/${id}"
```

## The sealed network

A machine reaches one address on this host, `10.250.255.1` (the CI address), and on it only the
ports in `network.sh`'s `CI_PORTS`: nothing else, on any address, over IPv4 or IPv6 (ruling#4457).
Each listed port is a relay, `shekel-ci-relay@PORT.socket`. It listens on the CI address, accepts
only CI's range, and hands each connection to the same port on `127.0.0.1`, where the service itself
is published (ruling#4479), or for the plan's port to a socket ("The plan's port" below). So no
service is published for the machines through Docker, and nothing a machine sends is forwarded
anywhere.

The listed ports, each a constant of `network.sh`:

| Constant | What answers there |
| --- | --- |
| `GITEA_PORT` | Gitea (`forge/gitea/`). |
| `INPUTS_PORT` | The server of CI's inputs (`forge/ci-inputs/`). |
| `PLAN_PORT` | The plan tracker's CI door, behind an nginx of the tracker's own, the front, which passes the door's two paths, `/ci/landing` and `/ci/alert`, answers its own health check, `/health`, and answers 404 to the rest, so the board and quill's own door are not there (ruling#4981). The door admits each path by a key of its own. The front is the tracker's repository's, deployed with the tracker, and reached by its socket ("The plan's port"). |

Each machine has a tap of its own, `shekel-ci-N` for slot N, so machines cannot reach each other.
Its address and its default route, through the tap's host end, come from the kernel command line
(`network.sh machine-config`). It has no name server: a local name a machine needs goes in `hosts`,
mapped to the CI address.

What refuses a machine's packet, by where it is sent:

| Sent to | Refused by |
| --- | --- |
| Any port of this host but a listed one on the CI address | Our table; firewalld's `shekel-ci` zone. |
| A port Docker publishes on every address | Our table; the tap's forwarding switch. firewalld and Docker's own rules both pass a packet Docker has rewritten. |
| A container's address | Our table; the forwarding switch; for most containers, Docker's own raw-table drop. |
| A sibling machine, the LAN or the internet | Our table; the forwarding switch; firewalld's zone; Docker's `FORWARD` policy. |
| Anything over IPv6 | Our table; firewalld's zone; this host forwards no IPv6, and takes no route advertisement from a tap. |
| A listed port, from an address not the machine's own | Our table: it admits a listed port only from an address whose route leads back out the tap the packet came in by. |

- **Our table**, `inet shekel_ci`, drops every IP packet from a tap but those to a listed port. It
  runs at prerouting priority `raw - 50` (ruling#4480), ahead of every other chain on that hook:
  Docker's raw-table drops at `raw` and its port publishing at `dstnat`. It checks a machine's
  sender address itself, so a machine cannot send as another (ruling#4516): the kernel's own
  reverse-path filter is not used, since systemd sets every device's to loose
  (`/usr/lib/sysctl.d/50-default.conf`) as udev adds it, and again after an update. It records each
  dropped TCP and UDP flow, with a counter of its own, until the flow has been quiet for a day:
  `sudo nft list set inet shekel_ci dropped4` (and `dropped6`) says which sender tried what. Each
  record holds 16,384 flows. A machine that tries more ports than that fills it, and later flows are
  dropped unrecorded until `apply` empties it; the counter `dropped` still counts their packets.
- **The tap's switches**, set by `tap-up`:
  - IPv4 forwarding off. A write that turns this host's IPv4 forwarding off and on again turns it
    back on for every tap that exists then.
  - No IPv6 route advertisements.
  - ARP answered for the tap's own address alone (`arp_ignore=1`). ARP is not IP, so the table never
    sees it, and without this a machine could ask which other addresses this host holds.
- **firewalld's `shekel-ci` zone** takes every tap (`shekel-ci-+`), target `DROP`, and admits only
  the listed ports. Without it a tap would fall into this host's default zone, whose rules are not
  CI's.
- **NetworkManager** leaves every `shekel-ci` device alone.

### The plan's port

The relay for `PLAN_PORT` hands each connection to the front's socket,
`/run/shekel-ci-front/front.sock`, never to a port on `127.0.0.1` (ruling#5357). The front reads
requests made by pull requests' code, so its network is sealed as a machine is: `internal`, in
Docker's gateway mode `isolated`, it has no route out, no outside name and no IPv4 address of this
host's, and reaches the tracker's ci doors and nothing else (the tracker's `hooks/post_receive.py`,
`FRONT_NETWORK`). This host holds an IPv6 link-local address on its bridge, which the front cannot
use: Docker turns IPv6 off in its container (measured 2026-12-21, task#5366). Docker publishes no
port on such a network, so the front listens on a socket. Its path is the contract between the
repositories: `FRONT_SOCKET` in `network.sh` and in the tracker's `hooks/post_receive.py`.

The socket's folder is a mount of its own, `run-shekel\x2dci\x2dfront.mount`, which `apply`
installs:

- **In memory**, so a front broken into fills no disk. It holds one page of data and three files at
  most: itself, the socket, and a socket removed while its listener still holds it, as when a front
  starts while the proof's stand-in listens.
- **The front's**: owned by its nginx, uid and gid 101, which no account on this host uses, with
  mode `0755`. The front makes its socket there writable by all, the relay's own user among them.
- **Following no symlink**: mounted `nosuid`, `nodev`, `noexec` and `nosymfollow` (`network.sh`,
  `FRONT_FOLDER_FLAGS`). The front owns the folder and the relay connects on this host, so a symlink
  a front broken into put in its socket's place would lead CI's machines to any socket the relay's
  user may write to, sshd's and D-Bus's among them. `nosymfollow` refuses that connect (task#5317).
- **Mounted before Docker starts**, whenever it does: Docker wants it. A mount that fails stops the
  front alone, never Docker.
- **Never made by Docker**: the tracker's definition asks Docker not to make it
  (`create_host_path: false`), so a front without it does not start. Where the mount fails, systemd
  has made the folder already, root's, and leaves it: Docker finds it, and the front cannot make its
  socket there, so it does not start either.
- **Held by the front as it started**: its container keeps the folder it started with. After the
  folder is mounted anew (`remove`, then `apply`, or its unit restarted), restart the front
  (`docker restart shekel-ci-front`). Until then it stays healthy, since its check asks through its
  own copy, and nothing reaches it.

### What one machine may take

No machine can starve another, or slow this host, through the one address they share (task#4721).
Each limit is a constant in `network.sh`, and was measured on 2026-12-19:

| Limit, each machine | Set to | Measured |
| --- | --- | --- |
| Network rate, each way | 100 MB/s | A test job downloads 543 MB, and took 28 s at this rate against 26 s with none. |
| Connections held at once, each listed port | 100 | A job held 50-56, and once 78: uv opens 50 at a time. |
| Connections opened | 50 a second, after a first 200 | A whole job opens 83. |

- **The rate** is Firecracker's, which `machine-config` sets on the machine's network device. With
  none, one machine drew 6.0 GB/s, and six together took the server of CI's inputs 6.7 CPUs and
  production's `/health` from 6.9 ms to 13.2 (the median). Six drawing all they could at 100 MB/s
  each left it at 6.9.
- **The connections held** are counted by our table, in a chain of its own at the `input` hook,
  since the one at prerouting runs before the kernel tracks connections. A relay passes on 6,400,
  100 for every slot there can be, so no machine finds it full of another's. At its usual 256 it
  refused 95 connections of two ordinary CI starts, whose jobs passed because their clients asked
  again.
- **What each connection holds** is limited by the server of CI's inputs itself. 600 that each asked
  for the most it may, and then read nothing, took 322 MB of its 1 GB. One whose client hangs up is
  let go within a second, so those a machine has closed, which the table no longer counts, add
  nothing.
- **The connections opened** are limited because this host tracks each for up to two minutes after
  it closes, in one table of 262,144 that production's connections are in too. One client opening
  and closing them through a relay left 33,410 there in 4 seconds.

The table counts a machine by its tap, so another address earns it no second share. A connection
over either count is not refused but waits: its first packet is dropped, and TCP sends it again a
second later. `sudo nft list counters table inet shekel_ci` shows how many packets each has dropped,
as `over_held` and `over_opens`.

### Applying it

```bash
sudo forge/ci-runner/network.sh apply
```

`apply` installs the script as `/usr/local/sbin/shekel-ci-network`, writes firewalld's zone, the
NetworkManager setting, four units and a drop-in, and starts them:

- `shekel-ci-network.service` loads the table, then makes the CI address, at every boot after
  firewalld and Docker;
- `shekel-ci-relay@.socket` and `shekel-ci-relay@.service` are the relays, one instance per listed
  port, and the drop-in `shekel-ci-relay@3129.service.d/front.conf` hands the plan's port to the
  front's socket;
- `run-shekel\x2dci\x2dfront.mount` is the front's folder ("The plan's port").

Run again, it repairs what a run that failed part way left, since each step asks the live state:

- It loads the table every time, in one step, which empties the table's counters and records.
- It reloads firewalld only when the running zone is not the one the script writes (the first time,
  and when `CI_PORTS` changes). firewalld then rebuilds its own table, and Docker re-adds its
  bridges to the `docker` zone when told of the reload.
- It mounts the front's folder again in place every time, which keeps a running front's socket and
  takes a new size, but not a new owner or mode (`network.sh`, `FRONT_ID`).
- It starts a relay again only when its unit file is newer than it, or for the plan's relay, its
  drop-in or the folder's unit, which ends the connections that relay holds. The plan's relay holds
  a copy of the folder's mount made as it started, so the mount's new flags reach it only then.

Then apply the slots ("Applying them" below): the proofs share their names and images.

### The proof

```bash
sudo forge/ci-runner/network-test.sh
```

It needs the slots applied too, the plan tracker running, and `shekel-prod-db`, `socket-proxy` and
`gitea`, whose addresses it reads. It boots two machines from the installed images, on slots 62 and
63. The sibling listens on its own address. From the prober, every target is tried at once:

- each listed port on the CI address must answer, through its relay;
- every other target must be refused, and its flow must gain packets in the table's record.

Then the prober borrows the sibling's address and tries each listed port from it, which must be
refused and recorded under the sibling's address.

Last, the prober takes all it can of each relay. It must hold its share of connections and no more,
while the sibling is still answered, and open new ones no faster than its limit. It also leaves its
share of requests half sent at the plan tracker's CI door: each must stay open with no answer while
the door answers the sibling, and be refused for want of a key (401) once made whole.

The targets are this host's addresses on 22, 80, 443 and 8080, the router, every Docker bridge's
gateway, `shekel-prod-db`, `socket-proxy` (the proxy in front of the system Docker daemon), Gitea's
own container, the sibling, two internet addresses, unlisted ports on the CI address and this host
over IPv6. The test reads each address when it runs. The table's record is what shows a refusal to
be the table's. This host also tries each target first, and each line prints what it saw, so a
reader can tell which targets were answering; no verdict rests on it. Two never answer this host:

- the sibling, whose replies the table drops; its own probe of itself shows it answers;
- this host's IPv6 address on the tap, which was still tentative when the run of 2026-12-15 read it
  (the test prints its state). An address is not assigned while it is tentative (RFC 4862).

Where nothing listens behind a listed port, a stand-in does, which the plan tracker's checks fail
on: on `127.0.0.1`, or on the front's socket, as the front's own user. It finds a front by
connecting to its socket, since `ss` lists only the sockets of its own network namespace and the
front's is in its container's. A socket left there with nothing listening, as a killed front leaves,
stops the test before its first probe. The test also checks the switches of every tap that exists,
that a relay refuses a connection from outside CI's range, and that the front's folder is in memory,
the front's, and mounted with each of `FRONT_FOLDER_FLAGS`. It stops before its first probe if the
table's record has no room left. It deletes its machines, taps and stand-ins when it ends.

Its output names this host's addresses, so its record goes to `shekel-audits` (ruling#4448).

### Adding a port

A service the machines need is published on `127.0.0.1` alone. Its port goes in `CI_PORTS`, with a
comment naming the service; then run `apply` and the test again (ruling#4481).

### The slots' taps

A slot's unit makes its tap before its machine boots and deletes it after:

```bash
shekel-ci-network tap-up SLOT USER        # USER's Firecracker opens the tap
shekel-ci-network machine-config SLOT < machine.json > jail/machine.json
shekel-ci-network tap-down SLOT
```

`machine-config` adds the tap, its rate and the machine's address to `machine.json`; it needs no
root.

### Removing it

```bash
sudo shekel-ci-network remove
```

It is refused while any slot's tap exists. It takes away the relays, the units, the table, the CI
address, the zone (reloading firewalld), the front's folder and the NetworkManager setting. Without
the folder the tracker's front does not start, and a running one is reached by nothing. After a
later `apply`, restart the front: it holds the folder it started with ("The plan's port").

## The slots

A slot runs one job machine after another. Slot N is the unit `shekel-ci-slot@N`, in CI's slice, and
each of its machines lives from one start of the unit to the next:

1. `prepare` deletes whatever a machine left when the host went down, then makes the slot's tap and
   its jail: hard links to the installed kernel and root disk, `machine.json`, and a new sparse
   scratch disk.
2. `register` hands the machine the slot's registration, an ephemeral runner's `.runner` file, on a
   read-only drive, which the kernel command line names (`shekel.runner=/dev/vdc`): the one the slot
   kept, while Gitea still takes it, or else a new one, registered with Gitea as `shekel-ci`.
3. `boot` starts the jailer. The machine runs the runner, which takes one job and exits, and the
   machine powers off.
4. `clean` deletes the jail, scratch disk and all, and the tap. systemd starts the unit again 5
   seconds later.

A machine given neither a registration nor an image to build, booted by hand or by a test, opens a
shell on its console instead.

**A slot's registration** is kept until a job on it has ended (ruling#5135), root's alone, in
`/var/lib/shekel-ci/registrations/slot-N/`. Gitea gives an ephemeral runner one job, and as that job
ends it deletes the runner and refuses its registration (`unregistered runner`). So before each
machine `register` asks Gitea, as the runner itself asks as it starts, whether the kept one still
stands: while it does, the machine gets it, and once it does not, the slot registers a new one. A
slot therefore has one runner in Gitea's list, whatever stopped its machine: a job, a reboot, a
stop, a machine's longest life or a machine that failed (finding#4683). A registration made from
another token, Gitea address or label is not used again: a new one replaces it, and the old runner
stays in the list, where Josh deletes it (the repository's Settings, Actions, Runners).

**A machine that dies in the middle of its job leaves its slot idle for about 10 to 15 minutes**, as
when this host goes down while CI runs. Gitea counts the job as running until it has heard nothing
of it for 10 minutes, which it looks for every 5 (its defaults, `ZOMBIE_TASK_TIMEOUT` and
`stop_zombie_tasks`, read in 28.4.0's source; `forge/gitea/config/app.ini` sets neither). Until then
the registration still stands, so the slot's next machine gets it, and Gitea gives that machine no
job. Then Gitea fails the job, the machine's runner exits, and the slot registers a new one. The
failed job is run again by hand. Measured on a throwaway Gitea 28.4.0 with runner 6.2.0 and a
timeout of 2 minutes, a runner killed in its job (2026-12-22); not on this host.

**A slot that keeps failing** alerts once, through `notify-failure@` as this host's other services
do, and stays down. systemd refuses the unit's sixth start in ten minutes (`StartLimitBurst=5`), and
the refusal is the unit's failure. `register` sets that count back to none whenever it finds a job
on the slot's registration ended, so only machines that ended no job add up: a run of short jobs
never does. A machine that cannot boot powers off by itself within about a minute, or at once on a
kernel panic, so six of them fit in ten minutes. A restart goes straight to the next machine
(`RestartMode=direct`), never by way of a failure, so neither a step that fails nor a machine's
longest life alerts on its own. The alert reads this host's own journal, so it carries none of the
slot's lines, which are in CI's (below). Once the cause is put right, the slot starts again:

```bash
sudo systemctl reset-failed shekel-ci-slot@N.service
sudo systemctl start shekel-ci-slot@N.service
```

A Gitea that does not answer counts against a slot as well, since neither `register` nor a machine's
runner can work without it. Six starts in a row take at least 25 seconds, five restarts 5 seconds
apart, so the nightly backup's few seconds with Gitea stopped (`forge/gitea/programs/backup.sh`)
cannot add up to them, but an upgrade that holds Gitea stopped for minutes can make a slot give up.

**The console.** A machine's console goes to a journal of CI's own, the namespace `shekel-ci`, and
not to this host's. A job can write its console without end, and in a shared journal that would push
out every other service's history. CI's holds 256 MB (`/etc/systemd/journald@shekel-ci.conf`). With
a `+`, this shows it together with systemd's own lines about the unit:

```bash
journalctl --namespace=+shekel-ci -u shekel-ci-slot@N
```

**A machine's longest life** is a day (`RuntimeMaxSec=`). Gitea and its runner end a job after 3
hours, but that runner is inside the machine, where a job can stop it. This limit is the host's, so
a job that tries to keep its slot loses it within the day. It also replaces a machine that has
waited a day for a job. A job that such a machine took in its last minutes ends with it, and is run
again by hand.

**Accounts.** Each slot's Firecracker runs as an account of its own, `shekel-ci-slot-N`, so a
machine that broke out of its jail would reach no other slot's files (Firecracker's
`docs/prod-host-setup.md`). `apply` makes one for each of the network's 64 slots. The registration
token is read by `shekel-ci`, and never by a slot's account.

**The slice.** `shekel_ci.slice` holds every slot. It is a top-level slice, beside `system.slice`,
where production's containers run, because a slice's CPU weight counts only against its siblings. A
dash would make it a child of `shekel.slice`, where it would have none. It sets:

- `AllowedCPUs=6-11,18-23`: one CCD, whose CPUs share an L3 (measured 2026-12-14);
- `CPUWeight=10`, against the default 100 of `system.slice` and `user.slice`;
- `MemoryMax=19864223744` (18.5 GiB) and `MemorySwapMax=0`, so no machine's memory is swapped;
- `TasksMax=256`;
- 1 GiB a second read and 512 MiB written, as a backstop, on the disk under
  `/var/lib/shekel-ci/jail`. systemd sets them on the whole disk, which production's data shares;
  they hold back only the slice's own reads and writes. systemd looks the disk up by that folder as
  it starts the slice, so `apply` makes the folder and the slice waits for its mount. Without that,
  a boot left both limits unset (measured 2026-12-16).

Sizes are written in bytes: systemd reads `1G` as 1,073,741,824 bytes in `MemoryMax` but as
1,000,000,000 in a bandwidth limit (measured 2026-12-15). Each limit is measured: "Sizing" below
says why each is what it is.

One thread of each machine runs outside the slice: `kvm-pit/PID`, the kernel's timer thread for
Firecracker PID's machine, which the kernel makes in the root cgroup (measured 2026-12-15).

### Applying them

The network comes first (`network.sh apply`): `slot.sh` reads its installed script. Then:

```bash
sudo forge/ci-runner/slot.sh apply
```

`apply` installs the script as `/usr/local/sbin/shekel-ci-slot` and `machine.json` in
`/usr/local/share/shekel-ci/`, makes the slots' accounts, and writes their journal's settings, the
slice and the slot unit. It enables no slot. A running slot takes a changed script at its next
machine, and the slice takes a changed limit when `apply` reloads systemd (measured 2026-12-15).

### The proof

```bash
sudo forge/ci-runner/slot-test.sh
```

The test runs the real slot unit on slot 63, with a drop-in of its own in `/run`. The drop-in leaves
out the register step and connects the console to the test. Three machines boot in turn. Each must
find no marker file (in the runner's home, `/root`, `/tmp`, `/var/tmp` and the scratch disk's root),
no image and no build cache, where the machine before it left all three. Each then writes all three
and must find them. While the second machine runs every vCPU flat out, the test samples which CPUs
its vCPU threads run on: only the slice's. It also checks:

- the slice's limits, as the kernel holds them, and that the slice waits for their disk's mount;
- the unit's limit on a machine's life, and that no console line reached this host's own journal;
- that each machine had a Firecracker and a scratch disk of its own;
- that the jail and the tap are gone once the unit stops.

It refuses a slot whose unit is enabled or running, and deletes its drop-in when it ends.

### The runner on the host and the registration token

`register` runs Gitea's runner on the host. `build.sh` exports the binary the Dockerfile pins:

```bash
out="$(mktemp -d)"
forge/ci-runner/build.sh gitea-runner "${out}"
sudo install -m 0755 "${out}"/gitea-runner-* /usr/local/bin/gitea-runner
rm -r "${out}"
```

The registration token of the one repository the slots take jobs from, `OWNER/NAME`, is a systemd
encrypted credential, which only the slot unit imports. Gitea's command line makes it, and it goes
from there to its file without reaching a terminal:

```bash
sudo install -d -m 0700 /etc/credstore.encrypted
docker exec gitea gitea actions generate-runner-token --scope OWNER/NAME \
    | sudo systemd-creds encrypt --name=shekel-ci.registration-token - \
        /etc/credstore.encrypted/shekel-ci.registration-token
```

Gitea gives the same token each time it is asked, until someone resets it (measured 2026-12-16 on
28.4.0). Each of the six slots, 0 to 5 ("Sizing"), then starts:

```bash
sudo systemctl enable --now shekel-ci-slot@{0..5}.service
```

Both were done on 2026-12-21 for Shekel's repository, `shekel-budget/Shekel`. "A real job" below
needs neither.

### Removing them

```bash
sudo shekel-ci-slot remove
```

It is refused while any slot is enabled or running. It takes away the slot unit, the slice, the
accounts, CI's journal and all it holds, the registrations the slots kept, `machine.json` and the
script. Each slot's last runner stays in Gitea's list ("Removing all of it").

## A real job

What a job in a machine is given, measured on 2026-12-16 with Gitea 28.4.0 and its runner 6.2.0:

- **Gitea's address** is the one its runner registered with, the CI address: the job's
  `github.server_url`, and where `actions/checkout` clones from. It is not Gitea's `ROOT_URL`, which
  stays `http://127.0.0.1:3000/` (`forge/gitea/config/app.ini`).
- **An action** (`uses: OWNER/NAME@REF`) is asked of GitHub.com, Gitea's default, and the server of
  CI's inputs answers in its place, as it does for everything else a job downloads
  (`forge/ci-inputs/README.md`).
- **The runner's credential** is good for one job. Gitea deletes the runner as its job ends, and
  refuses the credential from then on (`unregistered runner`).

The machine also tells each job where the plan tracker's CI door is, in `SHEKEL_CI_PLAN_DOOR`
(`http://ADDRESS:PORT`), so the door's client never guesses which forge runs it (ruling#4982). The
address is `network.sh`'s: `machine-config` puts it on the kernel command line, and `init.sh` in the
jobs' environment.

```bash
sudo forge/ci-runner/job-test.sh
```

The test starts the real slot unit on slot 63, its register step included, for one machine. A
drop-in of its own, in `/run`, gives the unit the registration token of Gitea's scratch repository
in place of the installed one, so the test neither needs nor changes the token CI's slots use. Slot
63 keeps the registration it makes with that token, as every slot keeps its own ("The slots"), so
the scratch repository lists one runner for it. The test then pushes a workflow to the scratch
repository as the sessions' account, on the branch `ci-runner-job-test`, and requires of its one job
that:

- it succeeds, as `runner`, on the runner whose registration the slot handed that machine;
- it builds a container image from nothing and runs it;
- the Docker daemon it has is not this host's, and held no container and no image;
- it is told the address of the plan tracker's CI door, where a request with no key is refused (401)
  on the door's two paths, the front answers its own health check (204), and the board's paths and
  quill's own are not there (404);
- it reaches the listed ports on the CI address and no other target of the network's proof, each
  refusal in the table's record (the sibling and IPv6 are `network-test.sh`'s alone);
- Gitea takes the machine's credential before the job and refuses it after.

It needs the runner on the host, Gitea and the plan tracker running, and the sessions' token in the
git of the account that calls `sudo` (`forge/gitea/README.md`). It deletes its drop-in, its branch
and its checkout when it ends; the run and its log stay in the scratch repository. Both name this
host's addresses, so the test's record goes to `shekel-audits` (ruling#4448).

**Jobs one after another, and a slot that keeps failing:**

```bash
sudo forge/ci-runner/registration-test.sh
```

The test runs the real slot unit on slot 63, registered to the scratch repository as `job-test.sh`'s
is, and lets it start machine after machine as every slot does. It requires that:

- a machine stopped while it waits for a job is followed by one handed the same registration, whose
  runner Gitea takes;
- six jobs of one run, pushed at once on the branch `ci-runner-registration-test`, each succeed on a
  runner of slot 63's own, the twice-handed registration's among them;
- the slot, started eight times in those minutes, more than its limit allows in ten, is still up;
- machines that then fail as they start (a drop-in's `ExecStart=/usr/bin/false`) make systemd refuse
  the unit's start (`start-limit-hit`), each having been handed the same registration, which Gitea
  still takes;
- the unit alerts once, and the alert ends `done`.

**The alert is real:** Josh's phone gets one push, `Homelab: shekel-ci-slot@63.service FAILED`. The
test needs what `job-test.sh` does, and deletes the same things when it ends. Slot 63 keeps its last
registration, so the scratch repository lists one runner for it.

## Building the app image

A machine builds the app image with no runner, no registration and nothing secret, so this host can
make a release's image itself (step#4380). Root's unit `shekel-build.service` runs it, from `main`
alone (`forge/app-image/shekel_build.py`), on slot 6, which is its own: CI's six are 0 to 5. The
steps are a slot's, with `source` in the place of `register`:

```bash
sudo shekel-ci-slot prepare 6
sudo shekel-ci-slot source 6 SOURCE.tar IMAGE:TAG BUILDER
# boot runs in a unit of CI's slice, as a slot's does
sudo shekel-ci-slot clean 6
```

`SOURCE.tar` is what `git archive COMMIT` writes, `IMAGE:TAG` the image's name, and `BUILDER` the
URI its provenance record names as its builder. `source` puts the source on a read-only drive, adds
a blank one, `image.tar` in the jail, and prints that file's path. In the machine, `app-image.sh`:

1. reads the commit from the archive, where `git archive` writes it, for the image's revision label;
2. builds the image by the source's own recipe, `scripts/build_app_image.sh`, its downloads coming
   from CI's inputs as a job's do;
3. asks the source's `scripts/check_tax_law.py`, run in that image, whether next year's tax law is
   in, which it refuses to be without from December 1;
4. writes the image to the blank drive, as `docker save` does, and powers off.

A build that fails says why on the console and powers off, with the drive still blank, or holding an
archive that is not whole if it failed while writing. So root reads what comes back as a stranger's:
from the drive itself, never by mounting a filesystem the machine wrote, and checking each part
against its digest (`forge/app-image/image_archive.py`). The drive's zeros after the archive's end
are no part of it.

As the unit, the whole of a build took 62 and 77 seconds beside a full CI run, all six slots busy:
the fetch, the machine, root's check and the load (measured 2026-12-23, task#6100). The machine
alone took 58 to 80 seconds from boot to power-off, the longer with this host busy, its archive was
108 MB, and its scratch disk grew to 1.3 GB (measured the same day without the jailer, the slice or
systemd's relay).

## Rebuilding a host

The nightly off-site copy holds `/etc`, so CI's units, its firewalld zone, its `/etc/fstab` line and
the registration token's encrypted file come back with it, the slots still enabled. The programs,
the images, the storage and the key that file is encrypted with do not.

First take away what would run or mount without them: delete the line for `/var/lib/shekel-ci` from
`/etc/fstab`, since it names the old filesystem, and stop the slots:

```bash
sudo systemctl disable --now shekel-ci-slot@{0..5}.service
```

Then each part is made again from this folder, in this order. Each step is its own section above.

1. The prerequisites, 1 to 4.
2. The network, then the slots: `network.sh apply`, then `slot.sh apply`.
3. What the proofs and the filler of CI's inputs need running: production's stack, Gitea
   (`forge/gitea/README.md`, "After losing the host") and the plan tracker
   (`/opt/docker/RESTORE.md`, "Shekel plan tracker").
4. CI's inputs, up to their install's proof (`forge/ci-inputs/README.md`, "Rebuilding it on a new
   host").
5. The machine's images.
6. The runner on the host.
7. The proofs: `network-test.sh`, `slot-test.sh`, `job-test.sh` and `registration-test.sh` here,
   then `forge/ci-inputs/job-test.sh`.
8. The registration token, then the six slots. The token's restored file is no use: `systemd-creds`
   encrypts it with a key of the host it was made on (`/var/lib/systemd/credential.secret`). The
   registrations the slots kept went with the storage, so each slot registers a new runner, and its
   old one stays in Gitea's list, where Josh deletes it.

## Upgrading

A pin moves by a pull request ("Updating a pin"). Once it has landed, from a checkout that holds it:

- **The kernel or the root disk**, which takes in Docker, Node, Ubuntu's packages (the Dockerfile's
  and `forge-host-test-packages`'s), the runner and every file here that goes into a machine: build
  and install both as "A machine's images" says, then delete the files they replace from
  `/var/lib/shekel-ci/images`. That folder must hold one of each: while it holds two, a slot starts
  no machine, and at its sixth try in ten minutes it gives up and alerts ("The slots"), so the
  delete follows the install at once.
- **Firecracker**: prerequisite 1's block again.
- **The runner**: the root disk, and the host's copy with the block in "The runner on the host".
- **`network.sh`, `slot.sh` or `machine.json`**: `apply` again, the network's first. `slot.sh` reads
  the installed `network.sh`, so a change to either is followed by both.

Nothing running has to stop, but a changed relay ends the connections it holds. A machine keeps the
kernel and root disk it booted from, through its jail's own links, and its slot takes the new ones
at its next machine. A machine waiting for a job would take that job on the old ones;
`sudo systemctl restart shekel-ci-slot@N.service` replaces it now, and ends its job if it has one.

Then run the proofs: `network-test.sh`, `slot-test.sh`, `job-test.sh` and `registration-test.sh`
here, and `forge/ci-inputs/job-test.sh`. Run the three that run a job after an upgrade of Gitea too:
the runner and Gitea are two halves of one protocol. Then start again any slot that gave up while
Gitea or its images were changing ("The slots").

## Removing all of it

The slots are stopped first. CI's inputs then go before the slots, and the slots before the network,
since each reads the scripts of the ones after it (`forge/ci-inputs/README.md`, "Removing it"):

```bash
sudo systemctl disable --now shekel-ci-slot@{0..5}.service
sudo shekel-ci-inputs remove
sudo shekel-ci-slot remove
sudo shekel-ci-network remove
```

Then the credential, the programs and the account:

```bash
sudo rm -f /etc/credstore.encrypted/shekel-ci.registration-token
sudo rm -f /usr/local/bin/firecracker /usr/local/bin/jailer /usr/local/bin/gitea-runner
sudo userdel shekel-ci
sudo rm -f /etc/sysusers.d/shekel-ci.conf
```

Then the storage, images and all. Delete its line from `/etc/fstab` by hand, between the two blocks:

```bash
sudo umount /var/lib/shekel-ci && sudo rmdir /var/lib/shekel-ci
```

```bash
sudo systemctl daemon-reload
sudo mkdir -p /mnt/btrfs-top
sudo mount -o subvolid=5 "UUID=$(findmnt -no UUID /)" /mnt/btrfs-top
sudo btrfs subvolume delete /mnt/btrfs-top/@shekel-ci
sudo umount /mnt/btrfs-top && sudo rmdir /mnt/btrfs-top
```

Last, in Gitea, Josh resets the repository's registration token and deletes the runners left in its
list, one for each slot, whose registration `remove` deleted (the repository's Settings, Actions,
Runners).

## Sizing

CI runs six slots, 0 to 5. Each runs machines of 2 vCPUs and 2560 MiB, in the slice as "The slots"
sets it (ruling#4645). The figures below were measured on 2026-12-15 (task#4453), and their record
is in `shekel-audits/ci-runner-2026-12-14/`. Six machines ran in the slice at once, each running one
sixth of the suite, while production was timed. Nothing here served CI's inputs yet, so they came on
a disk, made and run by two scripts deleted since (`suite-inputs.sh` and `suite-job.sh`, at Shekel
`f321c5f9e`).

| Limit | Set to | Measured in the run |
| --- | --- | --- |
| Slots | 6 | Their 12 vCPUs match the slice's 12 CPUs. `ci.yml` had one test shard for each then; it has twelve since step#7592, which the six take in turn. |
| vCPUs, each machine | 2 (`machine.json`) | Each guest kept 1.5-1.7 of its 2 busy for its whole job; about 0.1 more waited for a host CPU. |
| Memory, each machine | 2560 MiB (`machine.json`) | Each guest used at most 1,859-1,944 MiB (total less available), and 1,989-2,118 since step#4640 ("The writes" below); none ran out. |
| Scratch disk | 20G, sparse (`slot.sh`) | Each machine's file grew to 2.3-2.8 GB; a sparse file costs nothing until written. |
| CPUs, all of CI | 6-11,18-23, weight 10 | 10.2 of the 12 in use on average. |
| Memory, all of CI | 18.5 GiB, no swap | The run had 16 GiB and reached it, 15.0 of it the machines' own; CI stalled on memory 0.02% of the time. The rest is the app image's build ("Slots and memory" below). |
| Tasks, all of CI | 256 | 4 each machine, as it runs (2026-12-16). |
| Disk, all of CI | 1 GiB/s read, 512 MiB/s written | 9.5 MB/s read and 95 MB/s written on average; written peaked at 537 MB/s over 2 s. |

With all six running (13.5 minutes), production slowed little:

- **`/health`** through nginx on this host took 12.2 ms at the 95th percentile, against 10.2 ms
  before CI started, and 24.0 ms at the 99th, against 17.0. Every answer was 200. One to five local
  test runs were going throughout. In the run of 2026-12-16 ("The writes" below) there were none,
  and the 95th percentile was 6.1 ms with the six machines going, against 7.8 before them.
- **Commits.** A one-row commit was timed each second on a throwaway database in the dev cluster,
  which has production's commit settings and the same Docker volume placement. It took 13.5 ms at
  the 95th percentile. It took over 100 ms 0-4 times a minute while CI ran, and up to 22 times a
  minute while local test runs wrote and CI was idle (step#4640).
- **Production's containers** waited on CPU, memory or the disk 0.02% of the time or less, against
  0.04% or less before CI started.

Each shard's tests took 13-14 minutes. A whole CI run on GitHub took 12-21 minutes from 12-11 to
12-15.

**No machine has a disk limit of its own (ruling#4646).** The slice's disk limits are CI's one disk
limit. One machine wrote at most 230 MB/s over 2 s, so a per-machine limit below that would only
slow jobs. The suite here used no network, since its inputs came on a disk: each machine's network
limits are in "What one machine may take" above.

**Slots and memory go together.** Six machines of 2560 MiB are 15 GiB, and the app image's build
runs a seventh beside them: 17.5 GiB of the slice's 18.5, with no swap to go to. That build touched
2,029 MiB of its memory, and it also worked in 1,024 (measured 2026-12-23, "Building the app
image"). Two builds then ran as the unit in the first four minutes of a full CI run (the same day,
task#6100). The slice reached its 18.5 GiB, 16.8 of it the machines' own. Nothing was killed, and
since the host's boot that morning CI had stalled on memory for 0.05 seconds in all. Production's
`/health` took 10.2 and 11.4 ms at the 95th percentile during the two; one answer of the 274 took
398 ms, and the next slowest 15. Another slot, or more memory per machine, needs the slice's memory
raised and the sizing measured again, the server of CI's inputs with it
(`forge/ci-inputs/shekel-ci-inputs.service`). So does a change in the shard count (step#4378; twelve
since step#7592, not yet measured here), in the host, or a guest's memory nearing 2560 MiB as the
suite grows.

**The writes (ruling#4644).** In that run the six machines wrote 93 GB to their scratch disks,
11.6-20.1 GB each, and CI's move (step#4378) waited for the suite to write less. step#4640 moved the
suite's throwaway databases into memory, and six machines run again on 2026-12-16 wrote 14.7 GB,
2.1-3.9 GB each. The databases now take the guest's memory instead: the least any guest had left was
373 MiB, against 547 before, and none ran out. Each shard's test step took about 9 minutes, with no
other suite running on this host. That run had the slice's CPUs, memory cap and weight, but ran
outside it, with no disk limit.

**How it was measured.** A driver, kept with the record, booted the six machines with `firecracker`
from the installed kernel and root disk, as the developer's own account, started in the slice with
`sudo systemd-run --slice=shekel_ci.slice`. It used no jailer and no tap; "The slots" proof covers
both. An observer outside the slice timed production and read the kernel's pressure figures and each
cgroup's counters every 2 seconds.

## Updating a pin

Every download but Ubuntu's packages is pinned in the `Dockerfile` alone. Those come as Ubuntu's
archive has them on the day of the build, and `apt` checks them by the archive's signature. A new
pin is checked against its publisher before it goes in:

| Download | Checked against |
| --- | --- |
| Ubuntu 26.04 | `docker buildx imagetools inspect ubuntu:26.04`, the index's digest. |
| Firecracker's release | The release's `.sha256.txt`; the two programs then match its `SHA256SUMS`. |
| Firecracker's kernel config | The file at the release tag's commit, which the URL names. |
| The kernel | kernel.org's `sha256sums.asc`, signed by its checksum autosigner, `B8868C80BA62A1FFFAF5FDA9632D3A06589DA6B1`. |
| Docker's packages | The repository's `InRelease`, signed by Docker's key, `9DC858229FC7DD38854AE2D88D81803C0EBFCD88`, names `Packages.gz`'s sha256, which names each package's. |
| Node | `SHASUMS256.txt.asc`, signed by a releaser Node's `README.md` lists. |
| Gitea's runner | The binary's `.sha256` on `dl.gitea.com`; its `.xz` on `gitea.com` unpacks to the same. The host's copy is installed again from `build.sh gitea-runner`. |

The kernel's config follows its series: a new series takes Firecracker's config for that series, and
only a series Firecracker's `kernel-policy.md` supports. After a change, build and install the
images again and boot one by hand.
