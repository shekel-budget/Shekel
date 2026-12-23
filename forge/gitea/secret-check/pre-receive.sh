#!/bin/bash
# Shekel's forge: the secret check (task#4444, task#4463, task#4628, task#4772; ruling#4437,
# ruling#4461, ruling#4621, ruling#4773; runbook: forge/gitea/README.md).
#
# git runs this for each push into any repository Gitea holds, by Gitea's own settings
# (config/app.ini, [git.config]), and hands it the push's "<old> <new> <ref>" lines and, in its
# environment, its options. It refuses the push when gitleaks finds a secret in a commit or tag the
# repository does not already hold, in a ref's name or in a push option, and whenever it cannot
# show that the scan ran in full: a check that cannot run refuses, never passes.
#
# Before it reads anything it refuses a push no account made, a CI job's above all
# (ruling#4773): what a branch here names, this computer fetches from the internet
# (forge/ci-inputs/), so a job that could push could make it fetch. Gitea names the pusher in
# GITEA_PUSHER_ID, by git and through its API alike: an account's id is above 0, and each of
# Gitea's own users' is below it (a CI job's -2, a deploy key's -3; models/user/user_system.go at
# v28.4.0). So anything but a number above 0 is refused, no name at all included.
#
# What it reads, in three scans: the objects the pushed refs bring that no ref already in the
# repository reaches (`<new> --not --all`: git moves no ref before a pre-receive hook passes), and
# the words the push itself carries.
#   - Each commit's own changes, by `gitleaks git`. A merge's too: `--diff-merges=remerge` shows
#     what a merge holds beyond merging its parents again, a conflict resolved by hand, where
#     gitleaks's own `git log -p` shows a merge as nothing at all (measured 2026-12-14: a key
#     written into a resolution passed).
#   - Each commit and annotated tag as git stores it, by `gitleaks dir`: its message and the
#     headers above it (author, committer, a merged signed tag's own message). gitleaks's git
#     mode reads only what a commit changes (measured 2026-12-14: a key in a commit message
#     passed). Each object is written to a file named ID.msg, ID its id, so a finding's
#     fingerprint, ID.msg:RULE:LINE, names one object, LINE counted as `git cat-file -p ID`
#     prints it.
#   - Each ref's name and each push option (`git push -o`), by `gitleaks dir`: a push for review
#     (refs/for/BRANCH) makes its `title` and `description` options a pull request's. Each is
#     written to a file of its own, ref-N or option-N, the push's Nth. Gitea decodes a title or
#     description that starts {base64} (measured 2026-12-16), so such a value is written decoded
#     too, as option-N-decoded: gitleaks decodes base64 by itself, but passed a key beside one
#     accented letter (measured 2026-12-16). The name of a ref the push deletes is not read, or a
#     branch named for a secret could not be deleted.
# A blob or a tree that a pushed ref or tag names directly, which no scan reads (gitleaks's
# `git log` reads nothing for one), refuses the push (task#4467). git takes one for any ref but a
# branch, and Gitea took one as a tag and under refs/notes/ and refs/probe/ (measured
# 2026-12-14); nothing Shekel does needs one.
#
# What it reads them by: its own rules (gitleaks.toml, beside this file: gitleaks's rules with no
# path exempt, ruling#4620; never Shekel's .gitleaks.toml, the working-tree scan's) and the
# reviewed list of the findings already in Shekel's history (known-findings, beside this file),
# both as the server's clone of Shekel holds them and never as the push carries them, so a push
# cannot loosen its own check. For the same reason the inline `gitleaks:allow` comment, an
# exemption a commit carries, counts for nothing (--ignore-gitleaks-allow). Each scan takes only
# its own entries from the list: gitleaks's git mode reads an entry of three fields as
# FILE:RULE:LINE in every commit, so an object's entry, ID.msg:RULE:LINE, handed to it would pass
# a file named ID.msg anywhere. The names and options have no list: one that is no secret is
# written another way.
#
# Why more than gitleaks's exit status: gitleaks 8.30.1 exits 0, "no leaks found", when its
# input fails (each measured 2026-12-14). Its git mode passed a push whose `git log` exited 128
# (a ref naming a missing object) having scanned 0 commits; its dir mode skips a file it cannot
# read, saying so only as a warning, and one whose first bytes look like a PDF or an archive,
# saying so only at debug level. So the commits' scan passes only when gitleaks writes no error
# and git's own trace says that `git log` exited 0; a `gitleaks dir` scan only when gitleaks's log
# holds nothing but its count and its verdict, and the count is every byte written.
#
# Not read: a file git counts as binary (gitleaks skips one). No path is exempt.
set -euo pipefail

self=$(readlink -f "$0")
here=${self%/*}
rules=$here/gitleaks.toml
known=$here/known-findings
# Gitea's container mounts the pinned build here (docker-compose.yml), which
# forge/ci-inputs/install-tools.sh installed on the host.
PATH=/srv/gitleaks:$PATH

refuse() {
    printf 'secret check: %s\n' "$@" >&2
    exit 1
}

pusher=${GITEA_PUSHER_ID:-}
if [[ ! $pusher =~ ^[1-9][0-9]*$ ]]; then
    refuse "only an account may push, never a CI job, and Gitea names this push's pusher \"$pusher\", no account's id, so the push is refused."
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# scan_files FOLDER KNOWN BYTES WHAT HOLDERS: gitleaks's scan of the files in FOLDER, which hold
# BYTES bytes, less the entries in KNOWN. Its findings go to the pusher as they are, and `found` is
# 3 when it makes one, else 0. It refuses the push, naming WHAT was read and the HOLDERS of the
# bytes, unless the scan ran in full: gitleaks's log is read at info level, for the count of bytes
# it read, and any line there but that count and the verdict is a scan that did not.
stamp='[0-9]{1,2}:[0-9]{2}[AP]M'
scan_files() {
    local folder=$1 known=$2 bytes=$3 what=$4 holders=$5 log unexpected scanned
    found=0
    {
        log=$(cd "$folder" && gitleaks dir . \
            --config "$rules" --gitleaks-ignore-path "$known" --ignore-gitleaks-allow \
            --redact --verbose --no-banner --no-color --log-level info \
            --exit-code 3 2>&1 >&3) || found=$?
    } 3>&1
    if unexpected=$(grep -vE "^$stamp (INF scanned ~[0-9]+ bytes .*|INF no leaks found|WRN leaks found: [0-9]+)\$" <<<"$log"); then
        refuse "the scan of $what did not run in full, so the push is refused:" "$unexpected"
    fi
    case $found in
        0 | 3) ;;
        *) refuse "gitleaks exited $found, so the push is refused." ;;
    esac
    scanned=$(sed -nE "s/^$stamp INF scanned ~([0-9]+) bytes .*/\1/p" <<<"$log")
    if [[ $scanned != "$bytes" ]]; then
        refuse "gitleaks read ${scanned:-no} bytes of the $bytes that $holders this push brings hold, so the push is refused."
    fi
}

# What the push brings: the tip each ref moves to, and the words, each in its file.
tips=()
mkdir "$work/words"
ref_number=0
while read -r _old new ref; do
    ref_number=$((ref_number + 1))
    # A deleted ref brings no commit, and its name is already the repository's.
    [[ $new =~ ^0+$ ]] && continue
    tips+=("$new")
    printf '%s\n' "$ref" >"$work/words/ref-$ref_number"
done
# git sets no count when the push and the server agreed on no options.
options=${GIT_PUSH_OPTION_COUNT:-0}
for ((i = 0; i < options; i++)); do
    name=GIT_PUSH_OPTION_$i
    option=${!name}
    file=$work/words/option-$((i + 1))
    printf '%s\n' "$option" >"$file"
    # As Gitea reads one: KEY=VALUE, cut at the first =.
    if [[ ${option#*=} == "{base64}"* ]]; then
        base64 -d <<<"${option#*=\{base64\}}" >"$file-decoded" 2>/dev/null \
            || refuse "push option $((i + 1)) says it is base64 and cannot be decoded, so the push is refused."
    fi
done
((${#tips[@]} + options)) || exit 0

# The list's entries for each scan: an object's (ID.msg:RULE:LINE) for the objects' scan, every
# other line for the commits'. grep exits 1 when it selects no line, which is no error.
object_entry='^[0-9a-f]{40}([0-9a-f]{24})?\.msg:'
grep -vE "$object_entry" "$known" >"$work/commits.known" || (($? == 1)) \
    || refuse "the list of known findings cannot be read, so the push is refused."
grep -E "$object_entry" "$known" >"$work/objects.known" || (($? == 1)) \
    || refuse "the list of known findings cannot be read, so the push is refused."

# The commits' changes. gitleaks's findings (stdout) go to the pusher as they are; its log
# (stderr), at error level alone, is kept in `errors`: any line there is a scan that did not run
# in full. A push that only deletes refs brings no tip, so the range is empty and git's log reads
# nothing.
range=("${tips[@]}" --not --all)
commits=0
{
    errors=$(GIT_TRACE2_EVENT=$work/trace gitleaks git . \
        --log-opts "--diff-merges=remerge ${range[*]}" \
        --config "$rules" --gitleaks-ignore-path "$work/commits.known" --ignore-gitleaks-allow \
        --platform none --redact --verbose --no-banner --no-color --log-level error \
        --exit-code 3 2>&1 >&3) || commits=$?
} 3>&1

if [[ -n $errors ]]; then
    refuse "the scan did not run in full, so the push is refused:" "$errors"
fi
case $commits in
    0 | 3) ;;
    *) refuse "gitleaks exited $commits, so the push is refused." ;;
esac
# git's trace holds one exit event for the one `git log` gitleaks ran; none, or a code other
# than 0, is a log that did not run to its end.
exits=$(grep -c '"event":"exit"' "$work/trace") || true
if [[ $exits != 1 ]] || ! grep -q '"event":"exit".*"code":0}' "$work/trace"; then
    refuse "git's log of the pushed commits did not run to its end, so the push is refused."
fi

# The commits and tags themselves, each written whole to its file. `--filter=tree:0` leaves out
# the trees and blobs the commits reach, which the scan above reads, and still lists one a ref or
# a tag names directly; `%(objectsize)` is the length of what `git cat-file` writes, which the
# objects' scan must read to the last byte.
git rev-list --objects --no-object-names --filter=tree:0 "${range[@]}" \
    >"$work/objects" || refuse "git could not list the objects the push brings, so the push is refused."
git cat-file --batch-check='%(objecttype) %(objectname) %(objectsize)' <"$work/objects" \
    >"$work/listed" || refuse "git could not read the objects the push brings, so the push is refused."
mkdir "$work/messages"
written=0
while read -r type id size; do
    case $type in
        commit | tag) ;;
        *) refuse "the push names $type $id directly, by a ref or a tag, which the check cannot read, so the push is refused." \
            "Push a commit holding it instead." ;;
    esac
    git cat-file "$type" "$id" >"$work/messages/$id.msg" \
        || refuse "git could not read $type $id, so the push is refused."
    written=$((written + size))
done <"$work/listed"
scan_files "$work/messages" "$work/objects.known" "$written" \
    "the commits' and tags' messages" "the commits and tags"
objects=$found

# The words.
written=$(cat "$work/words/"* | wc -c)
scan_files "$work/words" /dev/null "$written" \
    "the ref names and push options" "the ref names and push options"
words=$found

said=()
if ((commits == 3)); then
    said+=("a commit this push brings holds what gitleaks reads as a secret (above), so the push is refused."
        "Take it out of every commit that holds it, then push again.")
fi
if ((objects == 3)); then
    said+=("the message of a commit or tag this push brings holds what gitleaks reads as a secret (above, in the file named by its id), so the push is refused."
        "Reword every commit and tag that holds it, then push again.")
fi
if ((words == 3)); then
    said+=("a ref's name or a push option this push brings holds what gitleaks reads as a secret (above: ref-N is the push's Nth ref, option-N its Nth option), so the push is refused."
        "Give the ref another name, or write the option without it, then push again.")
fi
if ((${#said[@]})); then
    refuse "${said[@]}" "forge/gitea/README.md says what to do with one that is no secret."
fi
