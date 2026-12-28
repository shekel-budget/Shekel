# Shekel Budget App -- Multi-Stage Dockerfile
# Stage 0: uv, the installer (its binary only).
# Stage 1: Build Python dependencies (includes gcc for psycopg's C module).
# Stage 2: Slim runtime image (no build tools).
#
# BASE-IMAGE PINNING (audit findings F-025, F-060, F-062, F-120 / Commit C-36)
# ---------------------------------------------------------------------------
# Both Python stages pin the base image by its multi-arch index's sha256
# digest, not by floating tag: the digest is the immutable identity, and
# the tag names the Python minor ``.python-version`` holds.  The FROM lines
# are the one home of what the image pins, so no comment restates it: an
# update moves them with nothing else to re-measure (ruling#2443),
# and both move in one change, the builder and the runtime in lockstep
# (tests/test_deploy/test_image_supply_chain/test_dockerfile.py holds them
# to one digest).
#
# OPENSSL DEFENSE-IN-DEPTH
# ------------------------
# Even with the digest pin, both stages run ``apt-get upgrade -y
# openssl libssl3t64 openssl-provider-legacy`` so a CVE that lands in
# Debian's trixie repos between digest refreshes is picked up on the
# next image build.  Belt-and-braces: the digest gives reproducibility,
# the apt upgrade gives currency.  The upgrade, not the digest, is what
# holds the image past a Debian OpenSSL fix (audit F-025): every build
# takes Debian's newest.
#
# THE STEPS THAT DOWNLOAD TAKE A CI MACHINE'S SETTINGS AS SECRETS
# ---------------------------------------------------------------
# CI's own job machines reach no internet: every download goes through the
# server of CI's inputs, which ends TLS with an authority of its own
# (forge/ci-inputs/; ruling#4457).  So each step that downloads mounts
# the machine's settings as optional BuildKit secrets, which
# scripts/build_app_image.sh passes where the machine holds them
# (forge/ci-runner/init.sh): ``inputs-proxy``, the server's address, as apt's
# or uv's proxy; ``uv-settings``, the machine's uv.toml, which has uv take the
# system's authorities; and ``certificates``, the machine's trust bundle,
# holding the server's.  Where a secret is not given, as on GitHub's runners,
# its mount sets no variable and leaves no file, and the step runs as it
# always has.  A secret given is in no layer and no record of the build but
# by its name: neither the server's address, nor its authority, nor the
# machine's uv.toml was found in the image, its provenance at ``mode=max``,
# the builder stage or the build's exported history (both measured
# 2026-12-17 on Docker 29.10.2, the second in a job machine).

# -- Stage 0: uv ------------------------------------------------------
# uv installs ``uv.lock`` (ruling balance:R-BAL294): every package, indirect
# ones included, at the version and sha256 the lock records.  Its image is
# pinned by digest like the base image's, and only its static binary is
# copied into the builder; uv never reaches the runtime stage.  CI's
# ``image`` job checks the built image holds no file by uv's names.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# -- Stage 1: Builder -------------------------------------------------
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS builder

# Apply Debian security upgrades to the OpenSSL packages and install
# the build-only deps (libpq headers + ``pg_config`` + a C toolchain)
# that ``psycopg-c`` -- psycopg 3's C speed-up, the ``[c]`` extra in
# pyproject.toml (ruling balance:R-BAL209) -- needs to compile from
# source against Debian's libpq.  Combined into a single RUN so the apt
# cache is removed in the same layer.
RUN --mount=type=secret,id=inputs-proxy,env=http_proxy \
    apt-get update \
    && apt-get upgrade -y --no-install-recommends \
        openssl libssl3t64 openssl-provider-legacy \
    && apt-get install -y --no-install-recommends \
        libpq-dev gcc libc-dev \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

# The venv the runtime stage copies.  uv makes it from this image's own
# Python, the one ``.python-version`` names: with downloads off, a
# ``.python-version`` this base image does not satisfy fails the build
# instead of fetching another interpreter.  No pip runs in this build and
# none is seeded into the venv (audit finding F-120); the runtime stage
# deletes the base image's own.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1

# Explicit builder working directory so the lock COPY and the install
# below do not depend on the base image's default working directory
# (also clears hadolint DL3045).
WORKDIR /build

COPY pyproject.toml uv.lock .python-version ./
# Install exactly the lock's runtime set plus the ``server`` group
# (gunicorn), every file checked against its sha256 (``--locked`` also
# refuses a lock that no longer matches pyproject.toml), and compile its
# bytecode as pip did, since the read-only runtime cannot write it.  uv
# builds psycopg-c in an environment of its own, from the build requirement
# its own source declares, with only the build tools pyproject.toml's
# ``build-constraint-dependencies`` trust by hash (ruling#2494); its
# ``require-build-hashes`` refuses a tool no hash there covers.  The venv
# so holds what runs and nothing that only built it.  Nor the lock file uv
# keeps in it while it works, empty and writable by every account (0666):
# the venv is code, which no account but root writes (ruling#5386), and no
# uv runs in the runtime image.  ``rm`` without ``-f``: a uv that stops making
# the file fails the build, and this line is looked at again.
RUN --mount=type=secret,id=inputs-proxy,env=https_proxy \
    --mount=type=secret,id=uv-settings,target=/etc/uv/uv.toml \
    --mount=type=secret,id=certificates,target=/etc/ssl/certs/ca-certificates.crt \
    uv sync --locked --compile-bytecode --no-install-project \
        --no-default-groups --group server \
    && rm /opt/venv/.lock

# -- Stage 2: Runtime -------------------------------------------------
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e

# Apply the same Debian OpenSSL upgrade to the runtime stage.  The
# runtime image carries libssl3t64 (pulled in transitively by
# postgresql-client below); without this upgrade the CVE-fixed
# package would live only in the builder stage.  Runtime-only deps:
# libpq5 (the libpq psycopg-c links) and postgresql-client (pg_isready
# in both entrypoints' wait, psql in scripts/deploy.sh).
RUN --mount=type=secret,id=inputs-proxy,env=http_proxy \
    apt-get update \
    && apt-get upgrade -y --no-install-recommends \
        openssl libssl3t64 openssl-provider-legacy \
    && apt-get install -y --no-install-recommends \
        libpq5 postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# NO PIP IN THE RUNTIME IMAGE (ruling#2443; audit finding F-120).  The
# base image ships pip for its own interpreter: installed, as its commands,
# and as the wheel ensurepip installs it from.  Nothing here runs it -- the
# venv below holds every package, from the lock, and no installer -- so it
# is deleted rather than kept past each pip CVE.  ``rm`` deletes it, so no
# pip runs (ruling#2446); each path is read from this stage's own
# interpreter, before the venv's comes first on PATH, and with no ``-f`` a
# path the base image stops holding fails the build rather than leaving a
# pip behind.  CI's ``image`` job checks the built image holds none.
RUN purelib="$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
    && scripts="$(python -c 'import sysconfig; print(sysconfig.get_path("scripts"))')" \
    && bundled="$(python -c 'import ensurepip, pathlib; print(pathlib.Path(ensurepip.__file__).parent / "_bundled")')" \
    && rm -r "${purelib}"/pip "${purelib}"/pip-*.dist-info \
        "${scripts}"/pip "${scripts}"/pip3* "${bundled}"/pip-*.whl

# Create the non-root user at a FIXED uid and gid, 65520, a number no
# common Linux hands out (ruling#5382), so the app's processes are never a
# login account's on the host.  It was 1000, what Debian's useradd hands out
# first, and so the first person's account on most hosts: on production's
# host, the developer's.  systemd leaves 65520-65533 unused and Debian
# reserves 65000-65533; it is below 65536, so a rootless daemon's 65536-wide
# range maps it; it is clear of 65532 (distroless's ``nonroot``) and 65533
# (Alpine's ``nogroup``).  The number lets the USER line below be numeric,
# which a host or orchestrator enforcing run-as-non-root can verify without
# reading this image's /etc/passwd (hadolint DL3066).  ``--no-log-init``
# keeps a high uid from writing a lastlog record sized by it (DL3046).
#
# The home folder and the app's code are root's, readable by every account
# and writable by none but root (ruling#5386): a compromised app cannot change
# its own code even where a host forgets the compose files' read-only root,
# and the image runs under any uid a host picks.  WORKDIR makes both folders,
# root's, 0755.
RUN groupadd --system --gid 65520 shekel \
    && useradd --system --no-log-init --uid 65520 --gid 65520 \
        --home-dir /home/shekel --no-create-home shekel
WORKDIR /home/shekel/app

# Copy virtualenv from builder.  The venv carries the lock's runtime
# set and gunicorn and no installer at all -- uv stayed in the builder,
# no pip was seeded and the base image's pip is deleted above -- and the
# runtime stage installs nothing.
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# PSYCOPG'S C IMPLEMENTATION IS REQUIRED, NOT PREFERRED (ruling
# balance:R-BAL209, plan step balance:X-dj).  psycopg 3 loads the best
# implementation it can import and falls back to pure Python SILENTLY, so an
# image without psycopg-c would start and serve every query through the
# slower fallback with nothing in the logs.
# With PSYCOPG_IMPL=c the import FAILS instead: ``create_app`` builds the
# engine, the engine imports the driver, and the app refuses to start.
ENV PSYCOPG_IMPL=c

# THE APP'S FOLDER IS ON PYTHON'S PATH, so a script started by its path finds
# the app: ``python scripts/audit_cleanup.py``, as the nightly timer
# (packages/homelab-shekel/shekel-audit-cleanup.service), the backup's cron line
# and the runbooks start one here, puts ``scripts/`` on that path and not this
# folder (step#7298).  The deploy, and every start outside the image, is
# ``python -m scripts.<name>``.  CI starts one by the timer's own command in the
# built image (tools/ci/deploy_runs.py).
ENV PYTHONPATH=/home/shekel/app

# THE PROCESS LOCALE IS PINNED HERE (ruling recurrence:R-R92, extending R-R54;
# closes finding F-15).  Month and weekday names from ``strftime`` and
# ``calendar`` follow the process locale.  This image set no locale variable,
# so they read English: CPython's PEP 538 coercion sets only LC_CTYPE (to
# C.UTF-8) and LC_TIME stays C -- even a ``setlocale(LC_ALL, "")`` resolved to
# C.  That held by the ABSENCE of a setting, which any future environment line
# (a LANG in a compose file, a base image that sets one) could end.  Pinning
# LC_ALL makes ``setlocale(LC_ALL, "")`` resolve to C.UTF-8 whatever else is
# set, and ``create_app`` refuses to start under any other value, so every
# locale-sensitive site -- and every future one -- is covered by this line
# instead of by each call site remembering.  Measured 2026-09-23 in the
# production container: its installed locales are C, C.utf8 and POSIX, so
# C.UTF-8 is the one UTF-8 locale this image can adopt.
ENV LC_ALL=C.UTF-8

# THE PROCESS TIMEZONE IS PINNED HERE (ruling#3807, ruling#3811; parity
# audit 2026-06-12, finding M01 in shekel-audits/dev-prod-parity/findings.md).
# The app still reads the process clock as its civil day in places
# (``date.today()``), so the process timezone is the app's there, and the base
# image's default is UTC: ``date.today()`` turned to the next day at 20:00 New
# York (19:00 in winter), so date-defaulted entries, pay-period membership and
# staleness flags disagreed with the user's wall clock until midnight.  Pinned
# in the image, every container of the app runs it, a bundled install's too.
# The zone is ``app.utils.dates.DISPLAY_TIMEZONE``'s, which
# tests/test_deploy/test_image_supply_chain/test_dockerfile.py holds this line
# to; tzdata ships in python:3.14-slim (/usr/share/zoneinfo/America/New_York),
# and ci.yml's ``image`` job reads the built image's clock against the zone
# (ruling#3852).  No compose file sets TZ: this line is the zone's one
# home, and the rehearsal kit reads it from here (tools/rehearsal/sides.py).
# The clock rework, step#1068, deletes this line once each user's own zone
# answers every civil-day read (ruling#3857).
ENV TZ=America/New_York

# Copy application code, root's (ruling#5386): each file keeps the build
# context's mode, which every reader of the image needs to be world-readable,
# and CI's ``image`` job reads the built image as its own user to check it.
# entrypoint.sh ships in the build context (see .dockerignore -- it is a
# must-ship file), so this single COPY already places it at
# /home/shekel/app/entrypoint.sh; no separate COPY for it is needed.
COPY . .

# Ensure the static-files mount point exists.  /var/www/static is a
# shared volume Nginx reads from.  Logs go to stdout (captured by
# Docker's json-file driver and shipped off-host by the Alloy
# collector documented in observability.md) so no /home/shekel/app/logs
# directory is created or written -- see Commit C-15 / findings F-082
# and F-150.
#
# /home/shekel/app/state is a small writable volume mount target the
# seed sentinel lives under.  Pre-creating the directory in the image
# guarantees it is shekel-owned when Docker first creates the volume
# (the volume inherits the contents and ownership of the underlying
# image path on first creation) so scripts/deploy.sh's sentinel write runs as
# the unprivileged shekel user without an in-line chown step.  See
# audit finding F-022 and remediation Commit C-34.
#
# These two are the only paths the shekel user owns.  A volume made by an
# image from before ruling#5382 is uid 1000's and stays so, since Docker
# copies a path's owner only into an empty new volume: so the compose files
# name both volumes anew (ruling#5383), and an update never meets one.
RUN mkdir -p /var/www/static /home/shekel/app/state \
    && chown shekel:shekel /home/shekel/app/state /var/www/static

# Numeric on purpose (DL3066); the passwd entry above still resolves it,
# so HOME is the shekel user's.
USER 65520:65520
EXPOSE 8000

# Health check: verify the app is responding and database is reachable.
# Uses Python's built-in urllib (curl/wget are not in the slim image).
# --start-period covers the web server's start: entrypoint.sh's wait for
# PostgreSQL (up to a minute) and gunicorn's boot.  The deploy (schema
# creation + Alembic + ref data + user) is not in it: it runs in the
# migrate service, before this container starts.  Exec (JSON) form, hadolint
# DL3025: no shell is spawned, and a non-zero exit -- urlopen raising on
# a refused connection or a non-2xx status -- is what marks the container
# unhealthy, so the shell form's trailing ``|| exit 1`` added nothing.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]

ENTRYPOINT ["/home/shekel/app/entrypoint.sh"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "run:app"]
