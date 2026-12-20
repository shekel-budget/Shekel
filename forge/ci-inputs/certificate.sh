#!/bin/bash
# Make the certificate the server of CI's inputs answers the publishers' names with
# (forge/ci-inputs/server.py; task plan#4716).
#
#   certificate.sh DIR     DIR must not exist yet; it is made for its owner alone
#
#   DIR/ca.crt      the certificate authority a job machine's root disk trusts
#   DIR/server.pem  the server's key and certificate, for the TLS names publishers.py lists
#
# The authority signs this one certificate and its key is then deleted, so nobody can make a job
# machine trust another.  A change to the list takes a new authority, and so a new root disk.
# The job machines are its only users, so it lasts ten years and is replaced by running this again.

set -euo pipefail
shopt -s inherit_errexit

readonly DAYS=3650

[[ $# -eq 1 ]] || {
    echo "usage: $0 DIR" >&2
    exit 2
}
dir=$1
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
names="$(python3 "${here}/publishers.py")"
alt="DNS:${names//$'\n'/,DNS:}"

umask 077
mkdir "${dir}"
work="$(mktemp -d "${dir}/.work.XXXXXX")"
trap 'rm -rf "${work}"' EXIT

new_key=(-newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc)
openssl req -x509 "${new_key[@]}" -days "${DAYS}" -subj '/CN=Shekel CI inputs authority' \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign' \
    -keyout "${work}/ca.key" -out "${work}/ca.crt" 2>/dev/null
openssl req -x509 "${new_key[@]}" -days "${DAYS}" -subj '/CN=Shekel CI inputs' \
    -CA "${work}/ca.crt" -CAkey "${work}/ca.key" \
    -addext 'basicConstraints=critical,CA:FALSE' -addext 'keyUsage=critical,digitalSignature' \
    -addext 'extendedKeyUsage=serverAuth' -addext "subjectAltName=${alt}" \
    -keyout "${work}/server.key" -out "${work}/server.crt" 2>/dev/null
openssl verify -CAfile "${work}/ca.crt" "${work}/server.crt" >/dev/null
cat "${work}/server.key" "${work}/server.crt" >"${work}/server.pem"
mv "${work}/ca.crt" "${work}/server.pem" "${dir}/"
echo "${dir}: ca.crt and server.pem, for ${names//$'\n'/ }"
