# shellcheck shell=bash
# common.sh -- what the forge's programs share (step#5338): where its state is, the one lock they
# take turns by, the frozen sets Gitea runs from, how each starts containers from one, and what makes
# a copy of the forge whole. Each sources it, having named their folder in `here`; run alone it does
# nothing.
#
# The package homelab-forge installs the programs in /usr/lib/homelab-forge, and beside them, in
# set/, the forge's approved set: its compose files, Gitea's settings (config/) and the secret check
# (secret-check/). Gitea never runs from there. pacman unlinks a file and writes the new one in
# place, so a container could read half of one: a pre-receive.sh cut short passes a push holding a
# key (measured 2026-12-22). It runs from a frozen copy, sets/HASH below, made whole under another
# name, named by what it holds, and never written again.
#
# The state folder, root's, which uid 1100 may pass through and not list:
#   data/, secrets/  Gitea's files and secrets, uid 1100's, 0700
#   data.*           a data folder a copy replaced, and one not yet in place (put-back.sh)
#   rehearsal/       the copy an upgrade is tried on (upgrade.sh)
#   copies/          the nightly copies (backup.sh), root's, 0700
#   sets/HASH/       a frozen set
#   sets/current     a link to the set the bring-up falls back to: the one Gitea last came up whole
#                    from, or, since a copy was put back, the one it was put back by (keep)
#   lock             the forge's own lock
# The homelab's nightly snapshots save it all but data/, data.*, rehearsal/ and what is named
# .partial*: a new folder that is no backup takes a line in both its lists (the homelab repository's
# packages/homelab-backup, local.toml and offsite.toml).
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
    # How many copies are kept: the one just made, and the newest of the others.
    kept=3
    # compose's words to start a set's containers, or some of them, and wait until each is healthy.
    # A container gives its verdict within about two minutes of starting (the compose file's health
    # checks); the limit is for one that never does. No image is pulled.
    # A container called unhealthy ends the wait at once (measured 2026-12-23), so how long a version
    # may take to start is for its set's health check to say.
    # A container whose service the set has not is removed: compose else leaves it standing (measured
    # 2026-12-23), as after an upgrade that added a service is undone.
    up=(up --detach --wait --wait-timeout 180 --pull never --remove-orphans)
    # compose's words to get each image of a set that this machine lacks, by the set's pins.
    pull=(pull --quiet --policy missing)
    # What to say where the state folder is not the forge's own. A rollback of / that puts a snapshot
    # in its place leaves this folder, a subvolume of its own, in the old one. In the new one is then
    # a stand-in that not even root can write in, or nothing, where a new and empty state folder is
    # made at the next apply (each measured 2026-12-23).
    rolled_back="After a rollback of /, the forge's own folder is in the old one, and nothing is lost: forge/gitea/README.md, \"After a rollback of /\"."
}
# docker's words to run a program that has no network, no power and nothing it can write.
sealed=(run --rm --pull never --network none --read-only --cap-drop ALL
    --security-opt no-new-privileges:true)

# What it makes is root's alone to read; a frozen set keeps the modes the package gave it.
umask 077

# say LINE...: print each line after the program's name.
say() {
    local program=${0##*/}
    printf "${program%.sh}: %s\n" "$@"
}

# fail LINE...: say why on standard error, and exit 1.
fail() {
    say "$@" >&2
    exit 1
}

# take_turns: wait for the forge's lock, then hold it until this program, and each it started, has
# ended. Whatever stops, starts or copies Gitea holds it, so none of them meets another half done.
# It is not the lock an install holds (homelab-apply-hold): that one refuses rather than waits, and
# production's deploy holds it too.
#
# The lock is always descriptor 9, so a program one of these starts begins with it open, and is in
# its caller's turn: the two hold one lock, which flock then grants at once.
#
# It refuses when the state folder cannot be written, as after a rollback of / (rolled_back).
take_turns() {
    [[ /proc/self/fd/9 -ef $state/lock ]] || exec 9>>"$state/lock" || fail \
        "$state cannot be written (above), so nothing was done." "$rolled_back"
    flock 9
}

# end_turn: let the lock go before this program ends, for one it asks of another, which waits for it.
end_turn() {
    exec 9>&-
}

# compose_for live|throwaway SET: have `compose` be docker compose's words for the live forge, or for
# a throwaway one, as SET defines it (its docker-compose.yml says what each is).
compose_for() {
    compose=(docker compose --file "$2/docker-compose.yml" --file "$2/docker-compose.$1.yml")
}

# image SERVICE SET: print the image SET pins for SERVICE.
image() {
    local compose settings
    compose_for live "$2"
    settings=$("${compose[@]}" config --format json)
    jq -er --arg service "$1" '.services[$service].image' <<<"$settings"
}

# containers SERVICE [--all]: print the id of each running container of the live forge's SERVICE, or
# with --all of each there is; nothing when there is none. It fails only when docker cannot be asked;
# an inspect fails both ways, and so tells neither from the other.
#
# It asks by compose's labels, not by name: compose removes a container before it gives the new one
# its name, so a bring-up killed in between leaves Gitea's under another (measured 2026-12-23).
containers() {
    docker ps --quiet --no-trunc "${@:2}" --filter label=com.docker.compose.project=gitea \
        --filter label=com.docker.compose.service="$1"
}

# forge_stands: refuse unless there is a forge here: a container for Gitea and one for its database.
# One is missing while a copy is part-way back, or before one ever was. A service the set adds to
# them does not count: it is an upgrade's to make, where its image is a new one (images), and a
# bring-up's where it is not.
forge_stands() {
    local service found missing=
    for service in db gitea; do
        found=$(containers "$service" --all)
        [[ -n $found ]] || missing+=${missing:+, }$service
    done
    [[ -z $missing ]] || fail \
        "no container is made for $missing, so the forge is left as it is: put a copy back first."
}

# images: have `pinned` be the images the set in `compose` pins, and `running` those the containers of
# its services were made from, each sorted, on one line. They differ until the forge is upgraded.
images() {
    local containers
    pinned=$("${compose[@]}" config --images)
    pinned=$(sort -u <<<"$pinned")
    containers=$("${compose[@]}" ps --all --quiet --orphans=false)
    mapfile -t containers <<<"$containers"
    running=$(docker container inspect --format '{{.Config.Image}}' "${containers[@]}")
    running=$(sort -u <<<"$running")
    pinned=${pinned//$'\n'/, } running=${running//$'\n'/, }
}

# runs_by: print the frozen set Gitea's container was made from, as compose wrote it there.
# sets/current can be another: a bring-up killed before its last step leaves it so.
# compose given that link by hand wrote the link's own path, so it is followed: a copy would else
# hold the link and no set (measured 2026-12-23).
runs_by() {
    local made_from set
    made_from=$(docker container inspect \
        --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' gitea)
    set=$(readlink -e "$made_from") || set=
    [[ $set == "$sets"/* ]] || fail "Gitea runs by $made_from, which is no frozen set."
    printf '%s\n' "$set"
}

# start_gitea SET: have Gitea up and healthy again after it was stopped, by SET, the one it ran by.
# Docker finishes a stop whose client was killed, and a start sent before it has is lost (measured
# 2026-12-23). Another stop waits for it, and stops nothing already stopped.
start_gitea() {
    local compose
    compose_for live "$1"
    docker stop gitea >/dev/null
    "${compose[@]}" "${up[@]}" gitea \
        || fail "Gitea did not come up again: docker logs gitea says why."
}

# whole COPY SET: refuse unless COPY has each part of a copy backup.sh makes, and SET is a set.
whole() {
    local part
    for part in gitea.dump data refs; do
        [[ -e $1/$part ]] || fail "$1 holds no $part, so it is not a whole copy."
    done
    for part in docker-compose{,.live,.throwaway}.yml; do
        [[ -f $2/$part ]] || fail "$2 is not a set: it holds no $part."
    done
}

# repositories refs|fsck SET DATA: repositories.sh on the copy DATA of Gitea's data folder, in the
# image SET pins for Gitea and as Gitea's uid: git there reads repositories its own user owns, and
# no git runs as root over Gitea's files.
repositories() {
    local image
    image=$(image gitea "$2")
    docker "${sealed[@]}" --user 1100:1100 \
        --volume "$here/repositories.sh:/srv/repositories.sh:ro" --volume "$3:/srv/data:ro" \
        --entrypoint bash "$image" /srv/repositories.sh "$1" /srv/data
}

# same_refs SET DATA LIST: print the refs of the repositories in DATA (repositories.sh), and refuse
# unless they equal LIST, the one made with the copy DATA is from.
same_refs() {
    local refs listed
    refs=$(repositories refs "$1" "$2")
    listed=$(cat "$3")
    if [[ $refs != "$listed" ]]; then
        diff <(printf '%s\n' "$refs") "$3" >&2 || true
        fail "the repositories' refs differ from the copy's list (above: < restored, > the list)."
    fi
    printf '%s\n' "$refs"
}

# load COPY: start the database of the set in `compose`, whose volume is empty, and load COPY's dump
# into it, whole or not at all.
load() {
    "${compose[@]}" "${up[@]}" db || fail "PostgreSQL did not start."
    "${compose[@]}" exec -T db \
        pg_restore -U gitea -d gitea --exit-on-error --single-transaction <"$1/gitea.dump"
}

# frozen_set SET: print the path of SET's frozen copy, made now unless it is there. It is how each
# program gets the set it runs Gitea from. The installed set is frozen only once pacman finds it
# whole, under the lock every install holds (freeze-set.sh); another, a copy's or one frozen already,
# as it stands. The caller has taken its turn.
frozen_set() {
    if [[ $1 -ef $here/set ]]; then
        homelab-apply-hold "$here/freeze-set.sh" \
            || fail "nothing was changed, and Gitea is as it was."
    else
        freeze "$1"
    fi
}

# freeze FOLDER: copy the set in FOLDER into sets/, whole or not at all, and print the copy's path.
# Its name is the sha256 of every path in it, with its kind, mode and content, so the same set makes
# the same name, and one there already is that set. It is for frozen_set and freeze-set.sh alone: it
# looks at nothing it copies.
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

# keep SET: make SET the current one, and remove every other. The bring-up does it once Gitea has come
# up whole from SET, on the images it ran already. A put-back does it once the data SET is to run on
# is in place, before Gitea has a container. So falling back to sets/current never starts another
# version on the data. No container mounts another set by then: a set's path is in the mounts compose
# made Gitea's by.
keep() {
    local name=${1##*/}
    ln -sfn "$name" "$sets/.current"
    mv -T "$sets/.current" "$sets/current"
    find "$sets" -mindepth 1 -maxdepth 1 ! -name "$name" ! -name current -exec rm -rf -- {} +
}
