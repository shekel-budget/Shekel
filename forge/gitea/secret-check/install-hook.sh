#!/bin/bash
# Puts the secret check in Gitea repositories (plan#4444; runbook: forge/gitea/README.md).
#
# Usage, on the host, for each repository Gitea holds:
#   docker exec gitea /srv/shekel/forge/gitea/secret-check/install-hook.sh \
#       /var/lib/gitea/git/repositories/OWNER/NAME.git
#
# Writes hooks/pre-receive.d/secret-check in each repository named: a shim that runs
# pre-receive.sh beside this file, which stays in Shekel's clone rather than being copied, so a
# change to the check reaches every repository at once. Never hooks/pre-receive itself, which
# Gitea writes and rewrites: its pre-receive runs every executable file in pre-receive.d. A file
# there that is not executable Gitea skips without a word, so the shim is written 0755 and read
# back.
set -euo pipefail

self=$(readlink -f "$0")
here=${self%/*}
if (($# == 0)); then
    echo "usage: install-hook.sh REPOSITORY.git..." >&2
    exit 2
fi
for repository; do
    hooks=$repository/hooks/pre-receive.d
    if [[ ! -d $hooks ]]; then
        echo "install-hook.sh: no $hooks: is $repository a repository Gitea made?" >&2
        exit 1
    fi
    # Written beside the shim and renamed over it, so no push meets half a file; Gitea's
    # pre-receive reads pre-receive.d/*, which matches no name starting with a dot.
    printf '#!/bin/sh\nexec /bin/bash %q\n' "$here/pre-receive.sh" >"$hooks/.secret-check.new"
    chmod 0755 "$hooks/.secret-check.new"
    mv -f "$hooks/.secret-check.new" "$hooks/secret-check"
    if [[ ! -f $hooks/secret-check || ! -x $hooks/secret-check ]]; then
        echo "install-hook.sh: $hooks/secret-check is not an executable file" >&2
        exit 1
    fi
    echo "secret check installed: $hooks/secret-check"
done
