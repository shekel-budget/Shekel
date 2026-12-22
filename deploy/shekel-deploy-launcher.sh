#!/usr/bin/bash -p
# shekel-deploy-launcher.sh -- start production's deploy as a unit of root's
# service manager, and show its output from root's system log.
#
# Usage: the deploy's own (deploy/shekel-deploy.sh's header), which every
# argument reaches unchanged.  Production's `shekel-deploy`, the command the
# `sudo` rule names, is a link to this file in root's installed tree, and so
# are `shekel-deploy-unchecked`, the emergency command, `shekel-restore`, the
# restore after a failed release, and `shekel-restore-unchecked`, that restore
# asking no record, which it does not name.
#
# Which deploy (step#5223, ruling#5486).  Started by the name
# `shekel-deploy-unchecked`, it runs the emergency command's entry beside it,
# deploy/shekel-deploy-unchecked.sh, which checks no signature; by the name
# `shekel-restore`, the restore's, deploy/shekel-restore.sh; by the name
# `shekel-restore-unchecked`, deploy/shekel-restore-unchecked.sh; and by any
# other name, the deploy, deploy/shekel-deploy.sh, which checks every new
# target's.
# So the name the `sudo` rule lets an account run reaches only the deploy that
# checks: no argument can choose another, since the deploy takes which it is
# from the path it was started by.
#
# Why a unit (step#5223).  Started by `systemd-run`, the deploy is a child of
# the service manager, not of whoever asked for it: the caller's environment,
# signals, limits and terminal never reach it, and it runs as root whoever
# the caller is.  Who may start it is whoever may start a unit of the system
# manager: root, which the `sudo` rule makes its caller, or an account polkit
# lets, by systemd's default only after an administrator's password.
#
# Its output (ruling#5376).  The deploy writes to root's system log, where
# `journalctl -u shekel-deploy` keeps every run's, and --verbose streams it
# from there to the caller as it is written.  So a caller that goes away
# mid-deploy (an SSH drop, a session that dies) stops only the streaming, and
# the deploy runs to its end; with --pipe its next line of output would have
# stopped it, after the pin's rewrite perhaps and before the new version was
# started or checked.  The cost: the deploy's normal and error output arrive
# as one stream, on stdout, after systemd's line saying it started, and a
# failed run ends with two lines of systemd's.  This file's exit status is the
# deploy's own.  Measured 2026-12-21 on the user manager, systemd 262: 3,000
# lines, half of them on stderr, and the exit status passed, and with the
# reader killed the deploy still ran to its end.
#
# The flags, each measured the same day:
#   --unit=shekel-deploy  one run at a time, a deploy's or a restore's: a
#                         start while a run is still going is refused, before
#                         anything runs.
#   --collect             unloads the unit after a failed run, whose name
#                         would otherwise refuse every later start until
#                         `systemctl reset-failed`.
#   --expand-environment=no
#                         each argument arrives as typed.  By default the
#                         manager replaces `$NAME` and `${NAME}` in them with
#                         the unit's environment's values, so the deploy's
#                         own parse would not be the one check of them.
#   --quiet --output=cat  the deploy's lines as it wrote them, without the
#                         journal's time, host and process on each, and
#                         without systemd-run's own summary.
#
# What runs is that entry beside this file, found through `readlink -f` of it,
# so a command linking to this file runs the deploy of the tree it is in:
# production's, /etc/shekel/deploy, which its package installs
# (packages/shekel-prod).  `systemd-run` is started with no environment at
# all, so nothing of the caller's that `sudo` keeps reaches it either.
#
# The lock (step#5223, task#5299).  An install replaces the tree's files in
# place, so a run must never read some of them before an install and the rest
# after.  The unit's command takes the lock every apply holds, homelab-apply's
# and shekel-install's (forge/host/homelab_apply.py, LOCK), before it opens
# any file of the tree, and becomes the entry, which holds it to the run's
# end, as do the programs it starts.  So an install never replaces a file
# under a run, and a run never starts during an install: while one holds the
# lock, the unit says so and runs nothing, exit 1, and an apply started
# during a run is refused.  A lock taken by the entry itself would come after
# bash had opened it, a file an install may already have replaced; flock(1)
# taking it for the entry says nothing of why it stops, and its exit status
# for a held lock could be the deploy's own, passed up from a container.

set -euo pipefail

_LOCK=/var/lib/homelab-apply/lock
# The unit's command: $1 the lock, $2 the entry, then the entry's arguments.
# shellcheck disable=SC2016 # its variables are the unit's, expanded where it runs
_HOLDING='exec 9<>"$1"
if ! /usr/bin/flock --nonblock 9; then
    printf "[shekel-deploy] ERROR: an install is running, holding %s: %s\n" "$1" \
        "run it again once the install ends; nothing was changed." >&2
    exit 1
fi
shift
exec "$@"'

_self=$(/usr/bin/readlink -f -- "${BASH_SOURCE[0]}")
case "${BASH_SOURCE[0]##*/}" in
    shekel-deploy-unchecked) _entry=shekel-deploy-unchecked.sh ;;
    shekel-restore) _entry=shekel-restore.sh ;;
    shekel-restore-unchecked) _entry=shekel-restore-unchecked.sh ;;
    *) _entry=shekel-deploy.sh ;;
esac
exec /usr/bin/env -i /usr/bin/systemd-run --unit=shekel-deploy --collect \
    --expand-environment=no --wait --verbose --quiet --output=cat \
    -- /usr/bin/bash -p -c "$_HOLDING" shekel-deploy "$_LOCK" "${_self%/*}/${_entry}" "$@"
