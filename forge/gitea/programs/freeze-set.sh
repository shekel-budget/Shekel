#!/bin/bash
# freeze-set.sh -- freeze the installed set, once pacman finds every file of the package whole
# (step#5338), and print the frozen copy's path. common.sh says what a set is and why Gitea runs
# from a frozen one.
#
# The programs run it, by common.sh's frozen_set, as `homelab-apply-hold freeze-set.sh`, which holds
# the lock every install holds until this ends: no install begins between pacman's look and the
# copy's last byte. An install that was cut short leaves a file pacman finds missing or changed, and
# nothing is frozen.
set -euo pipefail
shopt -s inherit_errexit

self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"

package=homelab-forge
altered=$(pacman -Qkk "$package" 2>&1) || fail \
    "pacman does not find the package $package whole, so its set is not used:" "$altered"
freeze "$here/set"
