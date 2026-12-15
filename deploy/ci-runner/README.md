# CI's job machines: the runbook

Shekel's CI runs on this host once its code moves to Gitea (plan#4358). Each CI job runs in a
Firecracker machine of its own, made fresh from a read-only image and deleted when the job ends
(rulings plan#4430, plan#4431). A machine reaches no internet: only a few ports on one address of
this host, where Gitea, the local copies of CI's inputs (plan#4458) and the tracker's CI door
(plan#4459) answer (ruling plan#4457). This file says how to set the host up and how to rebuild it.
Every step is written to name no address of this host or the LAN (ruling plan#4447). What was
measured here, and the proofs, are in the private `shekel-audits/ci-runner-2026-12-14/` (ruling
plan#4448).

## Files

| File | What it is |
| --- | --- |
| `README.md` | This runbook. |
| `sysusers.conf` | The `shekel-ci` system account, installed as `/etc/sysusers.d/shekel-ci.conf`. |
| `Dockerfile` | Builds the host's Firecracker and each machine's kernel and root disk; every download's pin. |
| `build.sh` | Runs one of the Dockerfile's targets on the rootless daemon, naming each file by its sha256. |
| `kernel.config` | What the machine's kernel adds to Firecracker's microVM config. |
| `init.sh` | The machine's first process, `/usr/sbin/shekel-init`: disks, Docker, then the console's shell. |
| `daemon.json` | The machine's `/etc/docker/daemon.json`: Docker logs warnings and errors to the console. |
| `hosts` | The machine's `/etc/hosts`. |
| `machine.json` | The machine's Firecracker config: kernel, disks, CPUs and memory. |

## Prerequisites

Each step needs `sudo` and is run once per host. Step 2 is not safe to run twice: it creates the
subvolume and appends a line to `/etc/fstab`.

### 1. Firecracker

The jailer locks each machine into a chroot, an account and a seccomp filter of its own before
Firecracker starts it. It copies `firecracker` into that empty chroot, so `firecracker` must be
Firecracker's own static build: Firecracker supports no other under the jailer, and a dynamically
linked one finds no C library there. Arch's package is linked against glibc (CachyOS's 1.18.0-1.1,
measured 2026-12-14), so it is not used. `build.sh` fetches the release the Dockerfile pins, checks
its sha256 and unpacks the two programs; it needs the rootless daemon running.

```bash
out="$(mktemp -d)"
deploy/ci-runner/build.sh firecracker "${out}"
file "${out}"/firecracker-* "${out}"/jailer-*
sudo install -m 0755 "${out}"/firecracker-* /usr/local/bin/firecracker
sudo install -m 0755 "${out}"/jailer-* /usr/local/bin/jailer
rm -r "${out}"
pacman -Q firecracker && sudo pacman -R firecracker
firecracker --version && jailer --version
```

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

The account each slot's unprivileged steps run as. It is in no group but its own, so it cannot reach
the system Docker daemon, which is root on this host.

```bash
sudo install -D -m 0644 deploy/ci-runner/sysusers.conf /etc/sysusers.d/shekel-ci.conf
sudo systemd-sysusers /etc/sysusers.d/shekel-ci.conf
id shekel-ci
```

`/etc/sysusers.d` may not exist yet, so `install -D` makes it.

### 4. CI's address range

CI takes `10.250.0.0/16`:

- each machine's tap gets a `/30` from `10.250.0.0/24`;
- the one host address the machines may reach is `10.250.255.1`.

Before building on a host, check that the range is still clear:

- none of the router's networks, including VPN tunnels, may overlap it;
- no Docker network on the host may hold it (`docker network inspect`);
- `ip route get 10.250.255.1` must name the default gateway, not a local interface.

## A machine's images

Each machine boots from two read-only files: its kernel, `vmlinux-<sha256>`, and its root disk,
`rootfs-<sha256>.ext4`. They are built on the rootless daemon, never the system daemon, which runs
production. On this host the kernel's build took 78 seconds and the root disk's 27 (2026-12-14).

```bash
out="$(mktemp -d)"
deploy/ci-runner/build.sh kernel "${out}"
deploy/ci-runner/build.sh rootfs "${out}"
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
`init.sh` as its first process. It formats the blank scratch disk and puts on it Docker's data,
`/tmp`, `/var/tmp` and `/root`: everything a job writes. Docker keeps images in containerd's store,
its default since Docker 29, under `/var/lib/docker`. No image is pre-pulled (ruling plan#2471).

## Booting a machine by hand

A machine booted by hand runs a shell on its serial console, in this terminal, in the place of the
runner. Each step is root's. Name the two images `build.sh` printed:

```bash
id=by-hand
jail="/var/lib/shekel-ci/jail/firecracker/${id}/root"
sudo install -d -m 0755 "${jail}"
sudo ln /var/lib/shekel-ci/images/vmlinux-<sha256> "${jail}/vmlinux"
sudo ln /var/lib/shekel-ci/images/rootfs-<sha256>.ext4 "${jail}/rootfs.ext4"
sudo install -m 0444 deploy/ci-runner/machine.json "${jail}/machine.json"
sudo truncate -s 20G "${jail}/scratch.img"
sudo chown shekel-ci:shekel-ci "${jail}/scratch.img"
sudo jailer --id "${id}" --exec-file /usr/local/bin/firecracker \
    --uid "$(id -u shekel-ci)" --gid "$(id -g shekel-ci)" \
    --chroot-base-dir /var/lib/shekel-ci/jail --cgroup-version 2 \
    -- --no-api --config-file machine.json
```

`truncate` makes the scratch disk a sparse file of zeros, so it takes no space until written. The
machine's shell opens once Docker is up. There, `docker info` names the containerd store
(`driver-type: io.containerd.snapshotter.v1`), and `touch /x` is refused (`Read-only file system`).
`exit` powers the machine off and Firecracker exits. Then delete the jail, scratch disk and all:

```bash
sudo rm -r "/var/lib/shekel-ci/jail/firecracker/${id}"
```

## Updating a pin

Every download is pinned in the `Dockerfile` alone. A new value is checked against its publisher
before it goes in:

| Download | Checked against |
| --- | --- |
| Ubuntu 26.04 | `docker buildx imagetools inspect ubuntu:26.04`, the index's digest. |
| Firecracker's release | The release's `.sha256.txt`; the two programs then match its `SHA256SUMS`. |
| Firecracker's kernel config | The file at the release tag's commit, which the URL names. |
| The kernel | kernel.org's `sha256sums.asc`, signed by its checksum autosigner, `B8868C80BA62A1FFFAF5FDA9632D3A06589DA6B1`. |
| Docker's packages | The repository's `InRelease`, signed by Docker's key, `9DC858229FC7DD38854AE2D88D81803C0EBFCD88`, names `Packages.gz`'s sha256, which names each package's. |
| Node | `SHASUMS256.txt.asc`, signed by a releaser Node's `README.md` lists. |
| Gitea's runner | The binary's `.sha256` on `dl.gitea.com`; its `.xz` on `gitea.com` unpacks to the same. |

The kernel's config follows its series: a new series takes Firecracker's config for that series, and
only a series Firecracker's `kernel-policy.md` supports. After a change, build and install the
images again and boot one by hand.
