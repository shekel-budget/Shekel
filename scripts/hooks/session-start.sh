#!/usr/bin/env bash
# SessionStart: print the multi-session context every Shekel session needs
# before its first action -- where it stands, where the rules for sharing the
# repository live, and where the next step comes from.
#
# It used to report the shared suite slot too.  ``balance:X-br-4`` deleted the
# slot: ``scripts/test.sh`` gives every run a private cluster, so there is no
# shared postmaster left for two runs to serialise against.
#
# stdout on exit 0 is added to the session's context (the SessionStart hook
# contract). A status hook must never block a session, so every probe fails
# soft and the script always exits 0. Deliberately reads $PWD, not
# $CLAUDE_PROJECT_DIR: the latter is not the checkout a session works in
# (two sessions working in worktrees measured it as the PRIMARY checkout on
# 2026-08-29; a session launched in a worktree measured it as that worktree
# on 2026-10-26, see _hooklib.sh), and this hook reports the session's OWN
# checkout.
#
# **IT ALSO REPORTS A RELEASE PIN, and that is why** (developer ruling
# 2026-09-05, after it cost two sessions in one evening).  A constraint that
# lives only in coordinator messages is INVISIBLE to any session that clears
# its context, and clearing context is ordinary.  On 2026-09-05 the shared
# main checkout was pinned to a release branch: one session cleared, looked at
# the tree, and concluded IT was driving the release -- because every fact the
# tree offers is about the CHECKOUT (its branch, its HEAD, its slot label) and
# none is about the session reading them.  A second session could not learn
# why its browser pass was impossible, the same pin being the cause.  Neither
# could have found out by looking, and one of them is worktree-isolated and
# could not look at all.  The pin is read off `git worktree list`, so it
# cannot go stale and nobody has to remember to write it.  (A STATED half, a
# notice board the coordinator wrote, went with the planning registries at the
# tracker switch: ruling `balance:R-BAL347`.)
#
# **IT SAYS WHETHER A RELEASE IS DUE** (ruling#4305): `RELEASE DUE` while
# dev and main pin different versions, the line `quill next` printed until the
# plan moved to the plan tracker, whose `next` prints none (the tracker's
# ruling Q21 A).  Its words and its fetch are tools/quill/release_due.py's: one
# fetch of dev and main capped at a few seconds, and on a fetch that fails or
# is stopped the line is read from the copies last fetched and says so.  It
# runs from the root of this hook's own checkout, so the module is the one this
# script shipped with, under the venv _hooklib.sh puts first on PATH, and it
# reads the session's checkout's repository.  Should it fail outright, the
# hook says in its own words that whether a release is due is unknown, with the
# module's last line of error, and still exits 0.
#
# **IT LEAVES TWO CORES TO JOSH** (step#7589): it moves the session, the
# program that started this hook, off the computer's first two cores, and so
# all the session runs from then on (scripts/desktop_cores.py says why).  It
# prints nothing when that is done, and says so should it fail.
#
# The next step is the tracker's answer, `quill next`, and this hook only
# points at it: reading the plan needs the plan server, whose `next` reads git
# from the code host, and the hook's one wait on the network is the capped
# fetch.

set -u

branch="$(git -C "$PWD" rev-parse --abbrev-ref HEAD 2>/dev/null)" || branch="not a git checkout"
toplevel="$(git -C "$PWD" rev-parse --show-toplevel 2>/dev/null)" || toplevel="$PWD"

echo "Shekel session context (SessionStart hook):"
echo "- checkout: ${toplevel}, branch: ${branch}"
echo "- multi-session doctrine: CLAUDE.md, Multi-session operation (stated once there, not here)"

# DERIVED: is the SHARED MAIN checkout pinned to a release branch?  Read from
# `git worktree list`, which answers for every worktree from inside any one of
# them -- no cross-directory git call, which a worktree-isolated session's
# harness would refuse anyway.  The main checkout is _hooklib.sh's one reading
# of it (hook_main_checkout); its branch is the first entry's `branch` line,
# which a detached main checkout does not have.
source "$(dirname "${BASH_SOURCE[0]}")/_hooklib.sh"
main_path="$(hook_main_checkout "$PWD")"
if [ -n "${main_path}" ]; then
    # shellcheck disable=SC2312 # a failing git prints nothing, and an empty branch matches no case below.
    main_branch="$(git -C "$PWD" worktree list --porcelain 2>/dev/null \
        | sed -n '/^$/q;s|^branch refs/heads/||p')"
    case "${main_branch}" in
        release/*)
            echo "- STANDING: the shared main checkout ${main_path} is on"
            echo "    ${main_branch} for a release. Do NOT check out, branch from, or"
            echo "    merge into it. Anything bind-mounting that path follows its branch."
            ;;
    esac
fi

# DERIVED: is a release due?  tools/quill/release_due.py prints its own lines,
# "- " first, or none; its failure is said, never raised (the comment above).
hook_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if due="$(cd "${hook_root}" && python -m tools.quill.release_due "${toplevel}" 2>&1)"; then
    [ -z "${due}" ] || printf '%s\n' "${due}"
else
    echo "- whether a release is due is unknown: python -m tools.quill.release_due failed: ${due##*$'\n'}"
fi

# This hook's parent is the session's own process.
if ! moved="$(cd "${hook_root}" && python -m scripts.desktop_cores "${PPID}" 2>&1)"; then
    echo "- this session's work may use the two cores kept for the desktop: python -m scripts.desktop_cores failed: ${moved##*$'\n'}"
fi

echo "- next step: the tracker's, by quill next (not read here)"

exit 0
