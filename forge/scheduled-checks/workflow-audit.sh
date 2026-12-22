#!/bin/bash
# The daily workflow audit's runner on this host (step#4378; ruling#5134, ruling#5504): a clone
# of its own moved to dev's tip, its venv synced to that commit's lock, and that commit's
# tools/update/workflow_audit.py run there, which runs zizmor's checks that ask GitHub over .github/
# and tells the plan tracker what they find. shekel-workflow-audit.service runs it as josh, from
# the copy install.sh installs: bash reads a script as it goes, and each run moves the clone's
# checkout. README.md says how it is installed.
#
# THE CLONE is clone/ in the service's state folder, made there from nothing by the first run, its
# origin REPOSITORY. Each run fetches dev, moves the checkout to its tip whatever it held, and syncs
# its .venv to that commit's lock: the dev group, which holds zizmor and yaml, and the landing
# group, which holds what quill's door loads. It syncs with that commit's own uv
# (scripts/dockerfile_uv.sh, the one recipe, ruling#4699) and uv's own Python, as
# .github/actions/install-lock does. uv/ beside the clone holds uv's cache and that Python. Its git
# reads none of josh's global settings, and never asks for a credential: REPOSITORY is public.
#
# Usage, as josh in the service, which sets REPOSITORY and STATE_DIRECTORY (StateDirectory=):
#   workflow-audit.sh
#
# Exit status: 2 the environment was wrong; else the status of the step that failed, or the
# audit's (tools/update/workflow_audit.py says what each means).

set -euo pipefail
shopt -s inherit_errexit

for name in REPOSITORY STATE_DIRECTORY; do
    if [[ -z ${!name:-} ]]; then
        echo "workflow-audit.sh: ${name} is not set: shekel-workflow-audit.service sets it" >&2
        exit 2
    fi
done
export GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 \
    UV_CACHE_DIR=${STATE_DIRECTORY}/uv/cache UV_PYTHON_INSTALL_DIR=${STATE_DIRECTORY}/uv/python \
    UV_PYTHON_PREFERENCE=only-managed
mkdir -p -- "${STATE_DIRECTORY}/clone"
cd -- "${STATE_DIRECTORY}/clone"
if [[ ! -d .git ]]; then
    git init --quiet
fi
if git remote get-url origin >/dev/null 2>&1; then
    git remote set-url origin "${REPOSITORY}"
else
    git remote add origin "${REPOSITORY}"
fi
git fetch --quiet --no-tags origin "+refs/heads/dev:refs/remotes/origin/dev"
commit=$(git rev-parse --verify 'refs/remotes/origin/dev^{commit}')
git switch --quiet --detach --discard-changes "${commit}"
uv=$(mktemp -d)
# shellcheck disable=SC2064 # uv is fixed now, and the trap removes what it names now
trap "rm -rf -- '${uv}'" EXIT
scripts/dockerfile_uv.sh "${uv}/uv"
"${uv}/uv/uv" sync --quiet --locked --only-group dev --only-group landing
echo "workflow audit: dev at ${commit}"
.venv/bin/python -m tools.update.workflow_audit
