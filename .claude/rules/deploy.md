---
paths:
  - "deploy/**/*"
  - "docker-compose*"
  - "Dockerfile"
---

# Deployment and compose rules

Where production runs, and what it never uses, is CLAUDE.md's (Architecture).
`.env` config: `.env.example` lists every key, and compose refuses to start
without each one it requires (`${VAR:?...}`).

## Compose conventions (use these on every new service)

- **Resource caps:** `deploy.resources.limits: { cpus, memory, pids }` plus
  `reservations` for long-running services. Do not use the legacy
  `mem_limit`/`pids_limit`/`cpus` top-level keys.
- **Image pinning:** `image: name:tag@sha256:<digest>`. The tag is human-readable;
  the digest is immutable. For production enforcement, use `${VAR:?msg}`
  interpolation so a missing digest fails the compose parse loud.
- **Hardening defaults:** `security_opt: [no-new-privileges:true]`,
  `cap_drop: [ALL]`, `read_only: true`, non-root `user:` (but the app and migrate
  run as their image's own, `USER 65520:65520`, and no compose file sets theirs:
  production's rollback starts an older image, which cannot run as another number,
  step#5296), `tmpfs:` for any path
  the process writes, with `:mode=1777` where the image's own directory is root's:
  a tmpfs takes the mode of the directory it covers (finding#4685). Add caps back one at a time with a comment explaining the
  specific entrypoint step that needs them.
- **Docker secrets (compose v2, non-Swarm):** `uid:`/`gid:`/`mode:` in the secret
  reference are silently ignored; the container sees the HOST file's ownership and
  mode. If the process runs as uid X, the host file must be readable by uid X --
  give it a group X holds with `sudo chgrp` and mode 0640 (the app's two, group
  65520, ruling#5384) or `chmod 0644` and rely on directory containment (mode 0700
  on `secrets/`). The table is `docs/runbook_secrets.md`'s.
- **Networks:** pin subnets explicitly (`ipam.config.subnet`) for any bridge that
  `FORWARDED_ALLOW_IPS` or `set_real_ip_from` reference -- otherwise an
  auto-assigned subnet silently drifts on recreate and the trust boundary breaks.
- **External named volumes:** `external: true` on the pgdata volume (or any
  irreplaceable state) so `docker compose down -v` cannot destroy it.
- **`name:` field at top of file:** explicit project name. Defaults to the
  directory basename otherwise, which is brittle.

## Prod-override runtime copy

Production's copy of the shared-mode override `deploy/docker-compose.prod.yml` is
`/etc/shekel/docker-compose.override.yml`, root's, installed with the base file by
production's package (`packages/homelab-shekel`) from the commit its image was built
from. The deploy refuses while the installed files are another commit's or have
changed, so the copy is never edited or synced by hand, but for the retired key's
mount during a TOTP key rotation (`docs/runbook_secrets.md`), which a second
install of the same commit undoes. The
`deploy/nginx-shared/nginx.conf` has historically drifted behind the on-host file;
before any repo->host sync, diff the host file and back-port any host-only
hardening the repo is missing.
