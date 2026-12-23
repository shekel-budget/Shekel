#!/bin/bash
# Build the app image in a job machine that has no runner
# (forge/ci-runner/README.md, "Building the app image"; step#4380).  Installed
# in the root disk as /usr/local/sbin/shekel-app-image, which init.sh runs when
# the host hands the machine a source drive in the place of a registration.
#
#   SOURCE   a drive holding what `git archive COMMIT` writes.  The archive
#            names its commit, which becomes the image's revision label, so
#            nobody says it a second time.
#   ARCHIVE  a blank drive, which gets the image as `docker save` writes it,
#            and only once the image is built and its tax law has passed.
#   IMAGE    the image's name and tag.
#   BUILDER  the URI its provenance record names as its builder.
#
# The build is the source's own recipe, scripts/build_app_image.sh, run as a
# job is (as-runner.sh), with this machine's settings.
#
# NEXT YEAR'S TAX LAW is judged in the image just built, by the source's own
# script: from December 1 an image without it is not handed over
# (scripts/check_tax_law.py).  The image holds the law and every package the
# check imports, so nothing is installed for it, and what is judged is what
# would ship, on the day it is built.
#
# The host trusts nothing that comes back: it reads the archive as a stranger's
# (step#4380's fourth requirement).  A build that fails leaves the drive blank,
# or, failing as it writes, holding an archive that is not whole.
#
# Usage, as root: shekel-app-image SOURCE ARCHIVE IMAGE BUILDER

set -euo pipefail
shopt -s inherit_errexit

if [[ $# -ne 4 ]]; then
    echo "usage: $0 SOURCE ARCHIVE IMAGE BUILDER" >&2
    exit 2
fi
readonly source_drive=$1 archive_drive=$2 image=$3 builder=$4
# The tax-law check, in the source and in the image's working folder, which it
# finds the app from.
readonly TAX_LAW=scripts/check_tax_law.py
readonly APP=/home/shekel/app

if ! commit="$(git get-tar-commit-id <"${source_drive}")"; then
    echo "$0: ${source_drive} holds no archive that names its commit" >&2
    exit 1
fi
echo "building ${image} from ${commit}"

# `git archive` writes its files writable by their group, and COPY keeps the
# modes it finds: unpacked under this umask they are a checkout's, 0644 and
# 0755, as in every other build of the image.
umask 022
tree="$(mktemp -d)"
trap 'rm -rf "${tree}"' EXIT
chmod 0755 "${tree}"
tar -x -f "${source_drive}" -C "${tree}" --no-same-owner --no-same-permissions

# The console is a terminal, where buildx would redraw its progress, so it is
# asked for plain lines, as a runner's log has.
digest="$(shekel-as-runner env BUILDKIT_PROGRESS=plain \
    "${tree}/scripts/build_app_image.sh" --load \
    --builder-id "${builder}" --tag "${image}" \
    --label "org.opencontainers.image.revision=${commit}" "${tree}")"
echo "built ${image}@${digest}"

shekel-as-runner docker run --rm --network none --entrypoint python \
    --mount "type=bind,source=${tree}/${TAX_LAW},target=${APP}/${TAX_LAW},readonly" \
    "${image}" "${TAX_LAW}" refuse

# The machine powers off without writing out what the kernel still holds.
shekel-as-runner docker save "${image}" >"${archive_drive}"
sync "${archive_drive}"
echo "wrote ${image}@${digest} to its drive"
