#!/usr/bin/bash -p
# shekel-build -- build production's image from main's newest commit, and put it
# in root's record of builds (step#4380).
#
# Usage: sudo shekel-build
#
# It takes no argument, so an account the sudo rule lets run it can have nothing
# built but main (packages/homelab-shekel/homelab-shekel.sudoers).  It changes
# nothing that runs: a deploy does.
#
# The build is a unit, shekel-build.service, so none of the caller's environment,
# limits or terminal reaches it, and a caller that goes away stops only the
# output it was shown.  --verbose shows the unit's lines from root's system log as
# they are written, and the exit status is the build's: 0 when it is in the
# record, 1 when it is not, and 2 when this was given an argument (measured
# 2026-12-23 on systemd 262).

set -euo pipefail

if (($# > 0)); then
    echo "shekel-build: takes no argument: it builds main's newest commit" >&2
    exit 2
fi
exec /usr/bin/env -i /usr/bin/systemctl start --verbose --output=cat shekel-build.service
