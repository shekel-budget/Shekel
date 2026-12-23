#!/bin/bash
# Install tools that CI and the forge run as downloaded binaries, each checked against its pin in
# tools.txt beside this script (finding#4456).
#
# Usage: install-tools.sh DIR NAME...
#
# Each NAME's download is refused unless its sha256 is the one listed, and its binary is installed
# as DIR/NAME, replacing an older one in a single rename.  A download that is an archive holds one
# file of the tool's name, wherever in it that is.
#
# Callers: CI, whose jobs that run the suite (.github/actions/suite-tools) run the forge's secret
# check with the gitleaks here, and whose polyglot-lint job lints with all six; and the host, for
# the gitleaks Gitea's container runs (forge/gitea/README.md).  That build is static, which Gitea's
# Alpine image needs: the host's own gitleaks is linked against glibc.

set -euo pipefail
shopt -s inherit_errexit

die() {
    printf 'install-tools: %s\n' "$*" >&2
    exit 1
}

[[ $# -ge 2 ]] || {
    echo "usage: $0 DIR NAME..." >&2
    exit 2
}
dest=$1
shift
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
mkdir -p "${dest}"

for name in "$@"; do
    pin="$(awk -v name="${name}" '$1 == name { print $2, $3 }' "${here}/tools.txt")"
    [[ -n ${pin} ]] || die "tools.txt lists no ${name}"
    read -r sha256 url <<<"${pin}"
    file=${work}/${name}.download
    curl -fsSL -o "${file}" "${url}"
    printf '%s  %s\n' "${sha256}" "${file}" | sha256sum --check --quiet \
        || die "${url} is not the file tools.txt pins: nothing of it is installed"
    if [[ ${url} == *.tar.* ]]; then
        mkdir "${work}/${name}"
        tar -xf "${file}" -C "${work}/${name}"
        file="$(find "${work}/${name}" -type f -name "${name}")"
        [[ -f ${file} ]] || die "${url} does not hold one file named ${name}"
    fi
    install -m 0755 "${file}" "${dest}/.${name}.new"
    mv -f "${dest}/.${name}.new" "${dest}/${name}"
    echo "installed ${dest}/${name}, from ${url}"
done
