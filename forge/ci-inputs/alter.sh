#!/bin/bash
# Put a copy of four stored inputs in the store of CI's inputs, each with one byte altered
# (task plan#4722), so that job-test.sh's job can ask for each by the client that fetches its kind,
# which must refuse it.  Each copy answers at an address of its own, under altered/RUN at its
# publisher, so no other job is ever given one:
#
#   uv      https://files.pythonhosted.org/altered/RUN/NAME, the wheel's own file NAME
#   Docker  altered/RUN on Docker Hub: the image, its last layer altered
#   git     https://github.com/altered/RUN: the action's repository, action.yml altered
#   apt     http://deb.debian.org/altered/RUN/: Debian's lists and packages, PACKAGE altered
#
# No commit names a copy, so whatever is left of one the filler deletes when it next tidies the store,
# which is why this runs as the filler's account.
#
# Usage:
#   alter.sh put STORE RUN WHEEL IMAGE ACTION COMMIT PACKAGE
#       WHEEL, IMAGE and ACTION as pins.py prints their addresses, the image by its manifest's, and
#       COMMIT the action's
#   alter.sh remove STORE RUN

set -euo pipefail
shopt -s inherit_errexit

readonly HUB=https://registry-1.docker.io/v2

die() {
    printf 'alter: %s\n' "$*" >&2
    exit 1
}

# flip FILE [OFFSET]: change one bit of FILE's byte at OFFSET, or of the one in its middle.
flip() {
    local size offset byte
    size="$(stat -c %s "$1")"
    offset=${2:-$((size / 2))}
    byte="$(od -An -tu1 -j "${offset}" -N 1 "$1")"
    byte="$(printf '%03o' $((byte ^ 1)))"
    printf '%b' "\\0${byte}" | dd of="$1" bs=1 seek="${offset}" conv=notrunc status=none
}

# stored SHA256: name in file where the store keeps the file of that sha256.
stored() { file=${store}/files/${1:0:2}/$1; }

# altered SHA256 [OFFSET]: an altered copy of a stored file, put in the store; print the copy's
# sha256.
altered() {
    local file copy sum
    stored "$1"
    copy="$(mktemp "${work}/copy.XXXXXX")"
    cat "${file}" >"${copy}"
    flip "${copy}" "${@:2}"
    sum="$(sha256sum "${copy}")"
    sum=${sum%% *}
    stored "${sum}"
    install -D -m 0644 "${copy}" "${file}"
    rm "${copy}"
    printf '%s\n' "${sum}"
}

# answer ADDRESS: the sha256 of the file the store answers for ADDRESS with.
answer() {
    jq -s -e -r --arg address "$1" 'map(.[$address] // empty) | last.sha256' "${store}"/maps/*.json \
        || die "nothing is stored for $1"
}

# copy_map FROM TO SHA256 [OFFSET]: on stdout, every address the store answers for that starts with
# FROM, TO in its place, the file SHA256 replaced by its altered copy.
copy_map() {
    local copy
    copy="$(altered "${@:3}")"
    jq -s --arg from "$1" --arg to "$2" --arg old "$3" --arg new "${copy}" '
        add | with_entries(select(.key | startswith($from))
            | .key |= $to + ltrimstr($from)
            | if .value.sha256 == $old then .value.sha256 = $new else . end)' \
        "${store}"/maps/*.json
}

# put_action ACTION COMMIT: the action's repository, action.yml's content altered under the name git
# gives the true one.  git serves it as it is: only the client works out that it is another file's.
put_action() {
    local from="${store}/git/${1#https://}.git" made=${work}/action.git pack blob other
    [[ -d ${from} ]] || die "no repository is stored for $1"
    cp -R "${from}" "${made}"
    # git finds a packed object first, so each becomes a file of its own.
    rm -rf "${made}/objects/pack"
    for pack in "${from}"/objects/pack/*.pack; do
        [[ ! -f ${pack} ]] || git -C "${made}" unpack-objects -q <"${pack}"
    done
    blob="$(git -C "${made}" rev-parse --verify "$2:action.yml")"
    git -C "${made}" cat-file blob "${blob}" >"${work}/action.yml"
    flip "${work}/action.yml"
    other="$(git -C "${made}" hash-object -w --no-filters "${work}/action.yml")"
    mv -f "${made}/objects/${other:0:2}/${other:2}" "${made}/objects/${blob:0:2}/${blob:2}"
    mkdir -p "${store}/git/github.com/altered"
    cp -R "${made}" "${store}/git/github.com/altered/${run}.new"
    mv "${store}/git/github.com/altered/${run}.new" "${store}/git/github.com/altered/${run}.git"
}

put() {
    local wheel=$1 image=$2 action=$3 commit=$4 package=$5 sum file manifest layer deb
    # Byte 10 of a wheel, a zip file, is its first entry's time, which no checksum of the zip's
    # covers: uv installs the copy where no sha256 is asked of it (measured 2026-12-19).  A byte of
    # an entry's content is refused by the zip's own checksum, which shows nothing of the lock's.
    sum="$(answer "${wheel}")"
    copy_map "${wheel}" "https://files.pythonhosted.org/altered/${run}/${wheel##*/}" "${sum}" 10 \
        >"${work}/wheel.json"

    sum="$(answer "${image}")"
    stored "${sum}"
    manifest="$(jq -er '.manifests[] | select(.platform == {"architecture": "amd64", "os": "linux"}) | .digest' \
        "${file}")"
    stored "${manifest#sha256:}"
    layer="$(jq -er '.layers[-1].digest' "${file}")"
    copy_map "${image%manifests/*}" "${HUB}/altered/${run}/" "${layer#sha256:}" >"${work}/image.json"

    deb="$(jq -er --arg name "/${package}_" 'to_entries[] | select(.key | contains($name)) | .value.sha256' \
        "${store}/maps/debian.json")"
    copy_map http://deb.debian.org/debian "http://deb.debian.org/altered/${run}/debian" "${deb}" >"${work}/debian.json"

    put_action "${action}" "${commit}"
    # Whole at once, by a rename on the store's own disk, as the filler writes a map.
    jq -s add "${work}"/{wheel,image,debian}.json >"${store}/maps/altered-${run}.new"
    chmod 0644 "${store}/maps/altered-${run}.new"
    mv "${store}/maps/altered-${run}.new" "${store}/maps/altered-${run}.json"
}

usage() {
    sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//' >&2
    exit 2
}

umask 022
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
action=${1:-} store=${2:-} run=${3:-}
[[ -d ${store}/maps && ${run} =~ ^[a-z0-9-]+$ ]] || usage
case "${action}:$#" in
    put:8)
        work="$(mktemp -d)"
        trap 'rm -rf "${work}"' EXIT
        put "${@:4}"
        ;;
    remove:3) rm -rf "${store}/maps/altered-${run}".{json,new} "${store}/git/github.com/altered" ;;
    *) usage ;;
esac
