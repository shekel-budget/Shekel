# shellcheck shell=bash
# common.sh -- what the forge's programs share (step#5338): where its state is, the one lock they
# take turns by, the frozen sets Gitea runs from, and how each starts containers from one. Each
# sources it, having named their folder in `here`; run alone it does nothing.
#
# The package homelab-forge installs the programs in /usr/lib/homelab-forge, and beside them, in
# set/, the forge's approved set: its compose files, Gitea's settings (config/) and the secret check
# (secret-check/). Gitea never runs from there. pacman unlinks a file and writes the new one in
# place, so a container could read half of one: a pre-receive.sh cut short passes a push holding a
# key (measured 2026-12-22). It runs from a frozen copy, sets/HASH below, made whole under another
# name, named by what it holds, and never written again.
#
# The state folder, root's:
#   data/, secrets/  Gitea's files and secrets, uid 1100's, 0700
#   copies/          the nightly copies (backup.sh), root's, 0700
#   sets/HASH/       a frozen set
#   sets/current     a link to the set Gitea last came up whole from
#   lock             the forge's own lock
set -euo pipefail
shopt -s inherit_errexit

: "${here:?the program that sources this names its folder}"
state=/var/lib/homelab-forge
sets=$state/sets
# The programs that source this read these.
# shellcheck disable=SC2034
{
    data=$state/data
    secrets=$state/secrets
    copies=$state/copies
    # compose's words to start a set's containers, or some of them, and wait until each is healthy.
    # A container gives its verdict within about two minutes of starting (the compose file's health
    # checks); the limit is for one that never does. No image is pulled.
    up=(up --detach --wait --wait-timeout 180 --pull never)
}

# What it makes is root's alone to read; a frozen set keeps the modes the package gave it.
umask 077

# fail LINE...: say why on standard error, after the program's name, and exit 1.
fail() {
    local program=${0##*/}
    printf "${program%.sh}: %s\n" "$@" >&2
    exit 1
}

# take_turns: wait for the forge's lock, then hold it until this program, and each it started, has
# ended. Whatever stops, starts or copies Gitea holds it, so none of them meets another half done.
# It is not the lock an install holds (homelab-apply-hold): that one refuses rather than waits, and
# production's deploy holds it too.
take_turns() {
    local lock
    exec {lock}>>"$state/lock"
    flock "$lock"
}

# compose_for live|throwaway SET: have `compose` be docker compose's words for the live forge, or for
# a throwaway one, as SET defines it (its docker-compose.yml says what each is).
compose_for() {
    compose=(docker compose --file "$2/docker-compose.yml" --file "$2/docker-compose.$1.yml")
}

# repositories refs|fsck SET DATA: repositories.sh on the copy DATA of Gitea's data folder, in the
# image SET pins for Gitea and as Gitea's uid: git there reads repositories its own user owns, and
# no git runs as root over Gitea's files. It has no network and can write nothing.
repositories() {
    local compose settings image
    compose_for live "$2"
    settings=$("${compose[@]}" config --format json)
    image=$(jq -er .services.gitea.image <<<"$settings")
    docker run --rm --pull never --network none --read-only --user 1100:1100 --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --volume "$here/repositories.sh:/srv/repositories.sh:ro" --volume "$3:/srv/data:ro" \
        --entrypoint bash "$image" /srv/repositories.sh "$1" /srv/data
}

# freeze FOLDER: copy the set in FOLDER into sets/, whole or not at all, and print the copy's path.
# Its name is the sha256 of every path in it, with its kind, mode and content, so the same set makes
# the same name, and one there already is that set. The caller has taken its turn.
freeze() {
    local partial=$sets/.partial listed content hash
    mkdir -p "$sets"
    # What a run that died part-way left.
    rm -rf "$partial"
    cp -a "$1" "$partial"
    listed=$(cd "$partial" && find . -printf '%y %m %P %l\n' | LC_ALL=C sort)
    content=$(cd "$partial" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum --)
    hash=$(printf '%s\n' "$listed" "$content" | sha256sum)
    hash=${hash%% *}
    if [[ -e $sets/$hash ]]; then
        rm -rf "$partial"
    else
        # On the disk before it has its name, so a power loss leaves no named set cut short.
        find "$partial" -exec sync -- {} +
        mv -T "$partial" "$sets/$hash"
        sync -- "$sets"
    fi
    printf '%s\n' "$sets/$hash"
}

# keep SET: make SET, from which Gitea has come up whole, the current one, and remove every other.
# No container mounts another by then: a set's path is in the mounts compose made Gitea's by.
keep() {
    local name=${1##*/}
    ln -sfn "$name" "$sets/.current"
    mv -T "$sets/.current" "$sets/current"
    find "$sets" -mindepth 1 -maxdepth 1 ! -name "$name" ! -name current -exec rm -rf -- {} +
}
