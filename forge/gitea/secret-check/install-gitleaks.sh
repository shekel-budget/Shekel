#!/bin/bash
# Installs the gitleaks the secret check runs, pinned and verified (plan#4444).
#
# Usage: install-gitleaks.sh DIR
#
# Downloads gitleaks's release for 64-bit Linux, refuses it unless its sha256 is the one pinned
# here, and installs its binary as DIR/gitleaks, replacing an older one in a single rename. The
# release's build is static, which Gitea's Alpine image needs: the host's own /usr/bin/gitleaks
# is linked against glibc.
#
# Callers: the host, into /opt/docker/gitea/gitleaks, which docker-compose.yml mounts read-only
# into Gitea (forge/gitea/README.md); and CI (.github/workflows/ci.yml), whose test job runs the
# check's tests with it and whose polyglot-lint job scans the tree with it.
set -euo pipefail

version=8.30.1
# gitleaks_8.30.1_checksums.txt, published with the release, names this sha256 for the archive
# (read 2026-12-14).
sha256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
url=https://github.com/gitleaks/gitleaks/releases/download/v$version/gitleaks_${version}_linux_x64.tar.gz

dest=${1:?usage: install-gitleaks.sh DIR}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL -o "$work/gitleaks.tar.gz" "$url"
printf '%s  %s\n' "$sha256" "$work/gitleaks.tar.gz" | sha256sum --check --quiet
tar -xzf "$work/gitleaks.tar.gz" -C "$work" gitleaks
mkdir -p "$dest"
install -m 0755 "$work/gitleaks" "$dest/.gitleaks.new"
mv -f "$dest/.gitleaks.new" "$dest/gitleaks"
installed=$("$dest/gitleaks" version)
echo "gitleaks $installed installed: $dest/gitleaks"
