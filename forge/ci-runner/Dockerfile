# CI's job machines: the host's Firecracker, and each machine's kernel and
# read-only root disk (forge/ci-runner/README.md).  build.sh builds one target
# on the rootless Docker daemon and names each file it exports by its sha256:
#
#   firecracker  Firecracker's own static build of firecracker and jailer.  The
#                jailer copies firecracker into an empty chroot, where a
#                dynamically linked build (Arch's) finds no C library, and
#                Firecracker supports only its static builds under the jailer.
#   kernel       vmlinux: a kernel.org 6.18 long-term release, a series
#                Firecracker 1.18 supports as a guest, built from Firecracker's
#                microVM config for it plus kernel.config.
#   gitea-runner Gitea's runner.  The host registers each machine's runner with
#                it (slot.sh), and each machine runs it.
#   rootfs       rootfs.ext4: Ubuntu with Docker, git, Node and Gitea's runner,
#                and init.sh as its first process.  No image is pre-pulled
#                (ruling#2471).
#
# Every download but Ubuntu's packages is pinned here, by its sha256 (ADD
# --checksum) or its digest (FROM), and nowhere else.  Ubuntu's packages are
# the archive's on the day of the build, which apt checks by its signature.

FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS ubuntu

# -- firecracker --------------------------------------------------------------
FROM scratch AS firecracker-release
ADD --checksum=sha256:1ac8eec866dd5eea14efecf6323e22b23eea24054545338a5b34bc5bca6623cd \
    https://github.com/firecracker-microvm/firecracker/releases/download/v1.18.0/firecracker-v1.18.0-x86_64.tgz \
    /firecracker.tgz

FROM ubuntu AS firecracker-unpack
RUN --mount=type=bind,from=firecracker-release,target=/release \
    mkdir /out \
    && tar -xzf /release/firecracker.tgz --no-same-owner -C /out --strip-components=1 --wildcards \
        '*/firecracker-v*-x86_64' '*/jailer-v*-x86_64' \
    && mv /out/firecracker-v*-x86_64 /out/firecracker \
    && mv /out/jailer-v*-x86_64 /out/jailer

FROM scratch AS firecracker
COPY --from=firecracker-unpack /out/ /

# -- kernel -------------------------------------------------------------------
FROM ubuntu AS kernel-build
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bc bison flex gcc libc6-dev libelf-dev libssl-dev make xz-utils \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:9d7f704852de64d324b3583de3c639762895dfb4a00ef788a7109ac6591e340b \
    https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.68.tar.xz \
    /src/linux.tar.xz
# Firecracker 1.18.0's own config for 6.18 guests, read at its release commit.
ADD --checksum=sha256:ba22401a0c7292a4c024ebcd10a562d4a1f1bfd2faed671406d3b159c0cf5215 \
    https://raw.githubusercontent.com/firecracker-microvm/firecracker/eaf83bb718a559d324613d566eaf776b31a62340/resources/guest_configs/microvm-kernel-ci-x86_64-6.18.config \
    /src/base.config
COPY kernel.config /src/kernel.config
WORKDIR /src/linux
# A kernel.config line olddefconfig dropped (an unmet dependency, a renamed
# symbol) fails the build, printed, rather than building without it.
RUN tar -xJf /src/linux.tar.xz --no-same-owner --strip-components=1 \
    && scripts/kconfig/merge_config.sh -m /src/base.config /src/kernel.config \
    && make olddefconfig \
    && if grep -E '^CONFIG_' /src/kernel.config | grep -v -x -F -f .config; then \
        echo 'kernel.config: the lines above do not hold in the final config' >&2; \
        exit 1; \
    fi \
    && make -j"$(nproc)" vmlinux

FROM scratch AS kernel
COPY --from=kernel-build /src/linux/vmlinux /

# -- gitea-runner -------------------------------------------------------------
FROM scratch AS gitea-runner
ADD --checksum=sha256:716b7496e02ab2ae394eeb2e5fe303bea2c69beaa50d00f8472941eea6b1103e --chmod=0755 \
    https://dl.gitea.com/gitea-runner/6.2.0/gitea-runner-6.2.0-linux-amd64 \
    /gitea-runner

# -- rootfs -------------------------------------------------------------------
# Docker's packages from Docker's repository for this Ubuntu release (Ubuntu's
# own docker.io is 27.5), and Node 24, the runtime CI's JavaScript actions
# declare.  Gitea's runner otherwise downloads a Node of its own for each job,
# which a machine without the internet cannot, so runner.yaml sets
# runner.node_download to false, and it runs this one.
FROM scratch AS guest-downloads
ADD --checksum=sha256:55be999058a5fa8b5864d46bdc3c8be91fc38aaa76daac97733b2cc85cb0bb4b --chmod=0644 \
    https://download.docker.com/linux/ubuntu/dists/resolute/pool/stable/amd64/containerd.io_2.4.3-1~ubuntu.26.04~resolute_amd64.deb \
    /debs/
ADD --checksum=sha256:82328d5c5afa300948b5618985289ff1e4eb75649b5450f96c24cb5c1918961b --chmod=0644 \
    https://download.docker.com/linux/ubuntu/dists/resolute/pool/stable/amd64/docker-ce_29.10.2-1~ubuntu.26.04~resolute_amd64.deb \
    /debs/
ADD --checksum=sha256:f36f02441bb0e0f32e96a8cc7fb342ad079911242c7cd2d59d1aa7e3990a6d05 --chmod=0644 \
    https://download.docker.com/linux/ubuntu/dists/resolute/pool/stable/amd64/docker-ce-cli_29.10.2-1~ubuntu.26.04~resolute_amd64.deb \
    /debs/
ADD --checksum=sha256:969bbbb85df032d7a3f79153e009fb42ad1e659fafcc2d15a8f73420bbde78a4 --chmod=0644 \
    https://download.docker.com/linux/ubuntu/dists/resolute/pool/stable/amd64/docker-buildx-plugin_0.39.1-1~ubuntu.26.04~resolute_amd64.deb \
    /debs/
ADD --checksum=sha256:c15670304afafe04c69459d8f1be629fbc398607d53fe8db4938af663ebf3210 --chmod=0644 \
    https://download.docker.com/linux/ubuntu/dists/resolute/pool/stable/amd64/docker-compose-plugin_5.8.1-1~ubuntu.26.04~resolute_amd64.deb \
    /debs/
ADD --checksum=sha256:e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17 \
    https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.xz \
    /node.tar.xz

# The machine's filesystem.  Beside Docker's packages it takes the ones Docker
# recommends but AppArmor, which the kernel does not build, and rootless
# Docker's extras, which nothing here runs; and e2fsprogs and iproute2, which
# init.sh uses.  It also carries what CI's test job takes from GitHub's runner
# image, as that image does (ruling#4610): libpq5, which psycopg loads;
# gcc, libc6-dev and libpq-dev, with which every job's `uv sync --locked`
# builds psycopg-c, uv.lock's source-only C driver; curl and openssl, which the
# nginx tests run on the job's machine (without openssl they skip); python3,
# /usr/bin/python3, which the stub docker of tests/test_scripts/
# test_private_cluster.py runs by its shebang with PATH cut to /usr/bin:/bin;
# and tzdata, the time zones Python's zoneinfo reads, without which the app
# cannot start (app/utils/dates.py).  It carries the packages
# forge-host-test-packages lists too, which says why each (ruling#5747): the
# tools job installs from that one list only those its runner lacks, and
# here, without its comments, they join the one install.  tzdata's install
# asks for a zone unless apt is told no one answers.  The base image has no /etc/hosts, so hosts gives localhost
# its addresses.  The runner's account is GitHub's: runner, uid 1001, in docker;
# init.sh mounts its home from the scratch disk.
#
# Every download goes through the server of CI's inputs (forge/ci-inputs/),
# which ends TLS with an authority made on this host for it alone.  build.sh
# hands the build that authority, the context inputs-certificate, and it joins
# the system's trust bundle, which git, curl, Docker and the runner read; uv
# reads it when uv.toml says so.  A new authority takes a new root disk.  The
# context replaces this empty stage, so a build not given it fails at the COPY
# rather than looking for an image of that name (measured 2026-12-17).
FROM scratch AS inputs-certificate

FROM ubuntu AS guest-root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=bind,from=guest-downloads,target=/downloads \
    --mount=type=bind,source=forge-host-test-packages,target=/forge-host-test-packages \
    apt-get update \
    && grep -v '^#' /forge-host-test-packages \
    | DEBIAN_FRONTEND=noninteractive xargs apt-get install -y --no-install-recommends \
        ca-certificates curl e2fsprogs gcc git iproute2 libc6-dev libpq-dev libpq5 openssl pigz \
        procps python3 tzdata xz-utils \
        /downloads/debs/*.deb \
    && rm -rf /var/lib/apt/lists/* \
    && tar -xJf /downloads/node.tar.xz --no-same-owner -C /usr/local/bin --strip-components=2 \
        --wildcards '*/bin/node' \
    && useradd --uid 1001 --user-group --groups docker --home-dir /home/runner --no-create-home \
        --shell /bin/bash runner \
    && mkdir -p /scratch /var/lib/docker /home/runner /etc/gitea-runner /etc/uv
COPY --from=inputs-certificate --chmod=0644 ca.crt /usr/local/share/ca-certificates/shekel-ci-inputs.crt
RUN update-ca-certificates
# COPY --chmod gives a directory it makes the file's mode, so the RUN above
# makes /etc/uv and /etc/gitea-runner (measured 2026-12-15 and 2026-12-17:
# 0644, which the runner could not enter).
COPY --chmod=0644 uv.toml /etc/uv/uv.toml
COPY --from=gitea-runner /gitea-runner /usr/local/bin/gitea-runner
COPY --chmod=0644 runner.yaml /etc/gitea-runner/config.yaml
COPY --chmod=0644 daemon.json /etc/docker/daemon.json
COPY --chmod=0644 hosts /etc/hosts
COPY --chmod=0755 init.sh /usr/sbin/shekel-init
COPY --chmod=0755 as-runner.sh /usr/local/sbin/shekel-as-runner
COPY --chmod=0755 app-image.sh /usr/local/sbin/shekel-app-image

# guest-root as an ext4 image, made without root: mkfs.ext4 copies the tree in,
# owners as the build sees them.  The disk is attached read-only, so it has no
# journal and no blocks reserved for root.
FROM ubuntu AS rootfs-pack
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update \
    && apt-get install -y --no-install-recommends e2fsprogs \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=guest-root,target=/guest \
    used_kib="$(du -sk /guest | cut -f1)" \
    && entries="$(find /guest | wc -l)" \
    && mkdir /out \
    && mkfs.ext4 -q -d /guest -L shekel-ci-root -O ^has_journal -m 0 \
        -N "$((entries + 4096))" /out/rootfs.ext4 "$((used_kib * 5 / 4 + 65536))k"

FROM scratch AS rootfs
COPY --from=rootfs-pack /out/rootfs.ext4 /
