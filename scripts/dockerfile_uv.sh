#!/bin/bash
# Shekel Budget App -- the Dockerfile's uv, exported
#
#     ./scripts/dockerfile_uv.sh DIR
#
# Writes the uv binary the Dockerfile's ``uv`` stage holds to DIR/uv, DIR an
# absolute path made when it is not there, and prints its version.
#
# The one recipe for the uv this project runs outside the image (task
# plan#2484, ruling plan#4699): CI's jobs take theirs through
# .github/actions/dockerfile-uv and the local suite through scripts/test.sh,
# and each calls this.  BuildKit, the reader that builds the image, exports the
# stage the builder copies its uv from (``COPY --from=uv``), so all three run
# one binary.  That stage's ``FROM`` line is the one home of uv's version and
# digest (Dependabot's docker entry moves it), and nothing here reads the
# Dockerfile but BuildKit: one with no ``uv`` stage fails the export.
#
# ``--target uv`` builds that stage alone, and ``type=local`` writes its files,
# uv's image whole, so its ``uvx`` is beside ``uv``.  The daemon is the one
# docker chooses, ``DOCKER_HOST``'s where the caller sets it.
#
# The Monday refresh (.github/workflows/updates.yml) loads that action from
# main's commit over dev's checkout, so a change here to this file's name or
# to what it takes breaks that job until a release, unless it still answers
# the action main holds.
#
# Exit status: 0 done; 2 the command line was wrong; else docker's, or the
# exported uv's when it does not run.

set -euo pipefail

case "${1:-}" in
    /*) ;;
    *)
        echo "usage: $0 DIR (an absolute path, not '${1:-}')" >&2
        exit 2
        ;;
esac

cd "$(dirname "${BASH_SOURCE[0]}")/.."
docker buildx build --target uv --output "type=local,dest=$1" .
"$1/uv" --version
