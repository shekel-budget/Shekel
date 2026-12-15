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

## Prerequisites

Each step needs `sudo` and is run once per host. Step 2 is not safe to run twice: it creates the
subvolume and appends a line to `/etc/fstab`.

### 1. Firecracker

```bash
sudo pacman -S --needed firecracker
firecracker --version && jailer --version
```

The package holds `firecracker` and `jailer`. The jailer locks each machine into a chroot, an
account and a seccomp filter of its own before Firecracker starts it.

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
