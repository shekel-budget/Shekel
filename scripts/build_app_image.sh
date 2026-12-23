#!/bin/bash
# Shekel Budget App -- the app image, built
#
#     ./scripts/build_app_image.sh (--push | --load) --builder-id URI \
#         --tag TAG [--tag TAG]... [--label NAME=VALUE]... TREE
#
# Builds TREE, a folder holding the Dockerfile and what it copies, as TAG and
# prints the digest of the image built, alone, on standard output; what the
# build says goes to standard error.  --push sends the image to its registry
# and --load leaves it in the docker that built it.
#
# The one recipe for building the app image (ruling#2752): the release and
# CI's image job run it through .github/actions/build-image, and it needs no
# runner, only docker and python3.  Every setting the builds share is here,
# and a caller says only what differs: where the image goes, its names and
# labels, who built it, and from which tree.  It is this checkout's script
# whatever TREE is, so CI builds main's release from a worktree of main's
# commit by the recipe under test.
#
# NO LAYER CACHE, read or written (ruling#2471): nothing here names one, so an
# image is built from its tree and what that pins and downloads.  The docker
# that builds still reuses the layers it holds itself, so a caller whose image
# is released builds on one that has built nothing else: a runner or a
# machine made for the job.
#
# THE ENGINE'S OWN BUILDER (ruling#2742): nothing here sets up another, so the
# build runs on docker's own BuildKit and no BuildKit image is pulled.
#
# THE PROVENANCE RECORD AT mode=max, asked for by name (ruling#2746,
# ruling#2751): unasked, buildx adds its minimal record, which names no
# builder, or none where the image store cannot hold one.  Asked for, it holds
# the build's definition and names --builder-id's URI as its builder.  A store
# that cannot hold the record refuses the build before anything is pushed
# (read in buildx v0.38.1's build/opt.go on 2026-11-03, not measured: no
# daemon here runs the classic store), so a release fails closed.
#
# A CI MACHINE'S SETTINGS, AS SECRETS (step#4458).  CI's own machines reach no
# internet, so the Dockerfile's steps that download mount the machine's
# settings as optional secrets (the Dockerfile's header says which).  A machine
# names the folder holding them in SHEKEL_CI_BUILD_SECRETS
# (forge/ci-runner/init.sh), and each file there is passed as the secret of its
# name.  Unset, as on GitHub's runners, none is passed and the steps download
# as they always have.  A folder that is not there, or a file in it that cannot
# be read, fails the build: the secrets are optional to the Dockerfile, so one
# left out would be skipped without a word.
#
# Exit status: 0 done; 2 the command line or the machine's settings were wrong,
# and nothing was built; else docker's, or python3's when the build wrote no
# digest.

set -euo pipefail

refuse() {
    echo "$0: $1" >&2
    echo "usage: $0 (--push | --load) --builder-id URI --tag TAG... [--label NAME=VALUE]... TREE" >&2
    exit 2
}

output=''
builder_id=''
labels=()
tags=()
while (($# > 1)); do
    case $1 in
        --push | --load)
            [[ -z ${output} ]] || refuse 'the image is pushed or loaded, once: --push or --load'
            output=$1
            shift
            ;;
        --builder-id)
            builder_id=$2
            shift 2
            ;;
        --label)
            labels+=(--label "$2")
            shift 2
            ;;
        --tag)
            tags+=(--tag "$2")
            shift 2
            ;;
        *) refuse "'$1' is no option" ;;
    esac
done
tree=${1:-}
[[ -n ${output} ]] || refuse 'where does the image go? --push or --load'
[[ -n ${builder_id} ]] || refuse 'who builds it? --builder-id, for its provenance record'
((${#tags[@]} > 0)) || refuse 'what is it called? --tag, at least once'
[[ -f ${tree}/Dockerfile ]] || refuse "TREE is a folder holding a Dockerfile, not '${tree}'"

secrets=()
if [[ -n ${SHEKEL_CI_BUILD_SECRETS:-} ]]; then
    [[ -d ${SHEKEL_CI_BUILD_SECRETS} ]] \
        || refuse "SHEKEL_CI_BUILD_SECRETS names '${SHEKEL_CI_BUILD_SECRETS}', which is no folder"
    shopt -s nullglob
    for file in "${SHEKEL_CI_BUILD_SECRETS}"/*; do
        secrets+=(--secret "id=${file##*/},src=${file}")
    done
fi

metadata="$(mktemp)"
trap 'rm -f "${metadata}"' EXIT
docker buildx build \
    "${labels[@]}" \
    --attest "type=provenance,mode=max,builder-id=${builder_id}" \
    "${secrets[@]}" \
    "${tags[@]}" \
    "${output}" \
    --metadata-file "${metadata}" \
    "${tree}" >&2
python3 -I -c '
import json
import sys
with open(sys.argv[1], encoding="utf-8") as metadata:
    print(json.load(metadata)["containerimage.digest"])
' "${metadata}"
