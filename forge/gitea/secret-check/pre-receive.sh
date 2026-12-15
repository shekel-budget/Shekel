#!/bin/bash
# Shekel's forge: the secret check (plan#4444, ruling plan#4437; runbook: forge/gitea/README.md).
#
# Gitea runs this for each push into a repository holding the shim install-hook.sh writes, and
# hands it the push's "<old> <new> <ref>" lines. It refuses the push when gitleaks finds a secret
# in a commit the repository does not already hold, and whenever it cannot show that the scan
# ran in full: a check that cannot run refuses, never passes.
#
# What it reads: the commits the pushed refs bring that no ref already in the repository reaches
# (`<new> --not --all`: git moves no ref before a pre-receive hook passes), each commit's own
# changes. A merge's too: `--diff-merges=remerge` shows what a merge holds beyond merging its
# parents again, a conflict resolved by hand, where gitleaks's own `git log -p` shows a merge as
# nothing at all (measured 2026-12-14: a key written into a resolution passed).
#
# What it reads them by: gitleaks's rules in Shekel's .gitleaks.toml and the reviewed list of the
# findings already in Shekel's history (known-findings, beside this file), both as the server's
# clone of Shekel holds them and never as the push carries them, so a push cannot loosen its own
# check. For the same reason the inline `gitleaks:allow` comment, an exemption a commit carries,
# counts for nothing (--ignore-gitleaks-allow).
#
# Why more than gitleaks's exit status: gitleaks 8.30.1 exits 0, "no leaks found", when the git
# it runs fails (measured 2026-12-14: a ref naming a missing object made its `git log` exit 128,
# and gitleaks scanned 0 commits and passed the push). So a push passes only when gitleaks exits
# 0 and writes no error, and git's own trace says that `git log` exited 0.
#
# Not read: a file git counts as binary (gitleaks skips one), and commit and tag messages.
set -euo pipefail

self=$(readlink -f "$0")
here=${self%/*}
rules=$here/../../../.gitleaks.toml
known=$here/known-findings
# Gitea's container mounts the pinned build here (docker-compose.yml), which install-gitleaks.sh
# installed on the host.
PATH=/srv/gitleaks:$PATH

refuse() {
    printf 'secret check: %s\n' "$@" >&2
    exit 1
}

tips=()
while read -r _old new _ref; do
    # A deleted ref brings no commit.
    [[ $new =~ ^0+$ ]] || tips+=("$new")
done
((${#tips[@]})) || exit 0

trace=$(mktemp)
trap 'rm -f "$trace"' EXIT
status=0
# gitleaks's findings (stdout) go to the pusher as they are; its log (stderr), at error level
# alone, is kept in `errors`: any line there is a scan that did not run in full.
{
    errors=$(GIT_TRACE2_EVENT=$trace gitleaks git . \
        --log-opts "--diff-merges=remerge ${tips[*]} --not --all" \
        --config "$rules" --gitleaks-ignore-path "$known" --ignore-gitleaks-allow \
        --platform none --redact --verbose --no-banner --no-color --log-level error \
        --exit-code 3 2>&1 >&3) || status=$?
} 3>&1

if [[ -n $errors ]]; then
    refuse "the scan did not run in full, so the push is refused:" "$errors"
fi
case $status in
    0) ;;
    3) refuse "a commit this push brings holds what gitleaks reads as a secret (above), so the push is refused." \
        "Take it out of every commit that holds it, then push again; forge/gitea/README.md says what to do with one that is no secret." ;;
    *) refuse "gitleaks exited $status, so the push is refused." ;;
esac
# git's trace holds one exit event for the one `git log` gitleaks ran; none, or a code other
# than 0, is a log that did not run to its end.
exits=$(grep -c '"event":"exit"' "$trace") || true
if [[ $exits != 1 ]] || ! grep -q '"event":"exit".*"code":0}' "$trace"; then
    refuse "git's log of the pushed commits did not run to its end, so the push is refused."
fi
