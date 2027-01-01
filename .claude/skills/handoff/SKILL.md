---
name: handoff
description: >
  A lane's stop, before its card has landed or after: commit and push what is clean, write the
  stop's note (only what git and the card cannot say), have the handoff-checker agent grade it
  against git and the card, post it with `quill note` on the task the next session starts, then
  alert Josh that the session can be closed and `lane` typed. A stop writes no status into memory;
  once the card lands, the lane retires its memory file. Invoke when CLAUDE.md's Multi-session
  operation says to hand off, and once the card has landed.
---

# /handoff: stop clean

Card `step#9` (X-cx L9b); the note left its file for the card in step#1861 (ruling#1921,
ruling#1922). A session carries its card until it has landed, through every compaction, and stops
sooner only for what CLAUDE.md, Multi-session operation, names (ruling#6542). Josh then closes it
and types `lane`, which starts a fresh one. Within a goal `lane` goes on with a stopped card before
it starts a new one, but a goal he ranks higher goes first while it has room; `lane step#N` goes on
with card N at once. It gives the fresh session its prompt, `Resume task#T` (`Resume step#N` once
none of the card's tasks is left to build), the line `quill note` prints; nobody writes it a
separate one (R-BAL282). It resumes from three things (`/charter` item 0): the card, whose text is
the problem and whose decisions and tasks in order are the plan; git, which says where the work
stands and which tasks are done; and this note, which says only what neither can.

**A card that has landed** has no work to leave clean and no note to write: go straight to the last
paragraph of section 5, then sections 6 and 7.

## 1. Leave the work clean

Let a task already running finish (a suite, a review), and finish the piece in progress where what
stops the session allows it; start nothing new. A stop mid-piece commits what is clean, and its note
says what of the piece is not.

The note goes on the card the lane claimed, `card/N`. A lane on any other branch claims its card
first: `quill claim step#N --here` makes `card/N` at the work checked out.

## 2. Commit and push

Commit what is clean. A task this session finished (a piece inside its card's one pull request,
R-BAL386) has its file `plan/tasks/T` in the commit that finished it: `quill task-file task#T`
writes it on `card/<its card>`, and the file goes in with the piece. Then read whether a pull
request from the branch is open:

```bash
b=$(git symbolic-ref --short HEAD) || exit 1
gh pr list --head "$b" --state open; echo "exit=$?"
```

Push the branch by an explicit refspec. With nothing listed, the push is a backup, not a request to
merge (CLAUDE.md, Multi-session operation). A listed pull request is the lane's own and the push
joins it: when the push took it out of the merge queue, queue it again. The block refuses a
detached HEAD and `dev` or `main`, which only the merge flow pushes:

```bash
b=$(git symbolic-ref --short HEAD) && case "$b" in dev|main) echo "not a lane branch: $b"; exit 1;; esac \
    && git push origin "$(git rev-parse HEAD):refs/heads/$b"; echo "exit=$?"
```

The push comes before the note: `quill note` chooses the task the next session starts by git as
the plan server reads the code host. A commit made later (a fix the check asks for) is pushed the
same way before the re-check.

## 3. Write the note

A file in the session's scratchpad, outside every checkout. It holds only what git and the card
cannot say, each in a line or two:

1. The tree, when `git status --porcelain` prints anything: each path and why it stays. HEAD, when
   the push failed: why it is not pushed.
2. Every worktree, branch and database clone this session made, a review subagent's worktree and
   its `worktree-agent-*` branch included, and everything else it made outside git (a file on the
   host, a scratch card on a throwaway board): removed, or listed with its state and who removes
   it. And each thing the note this session resumed from (`quill show task#T`, T the task its
   prompt named) listed as left standing: carried forward the same way, removed or listed again,
   since `quill show` prints only the newest note and no later session reads an older one.
3. What was not measured, and, at a stop mid-piece, what of the piece in progress is not built.
4. Traps: what the next session must not do (edit a file a peer's open card changes, say), and
   what this session learned the hard way or its review found recurring.

It never says what git or the card says: where the work stands (the branch, its sha, what is
pushed), what is done or next (the card's tasks, each done once git holds its file), a list of
pieces (a piece added or split is a task: `/charter` item 4), or the next session's first act
(`/charter` item 0). A decision made at the build is recorded on the card by `quill decide`
(CLAUDE.md rule 8), for the review to grade; a ruling is a card. It never describes a design Josh
refused or has not picked yet (`/design-forks`). Nothing in it asks Josh for anything: a question of
rule 8's four kinds is asked before the stop, as `/design-forks` says, and one he has not answered
blocks its step (`/design-forks` item 8), and a step he does by hand is recorded by `quill by-hand`
(CLAUDE.md, Multi-session operation). `quill note` refuses a note over 2,000 characters
(ruling#1922).

## 4. The check

Spawn the `handoff-checker` agent: a fresh agent by that name, never a fork, and with no
`isolation`: it reads the lane's own worktree and writes nothing, and the harness refuses an
isolated agent's `git -C` into any other worktree (measured 2026-10-14). Give it the note's path,
the worktree's path, the card (`step#N`), each task this session finished (`task#T`), and the list
of every worktree, branch and database clone this session made, taken from the session's own tool
results and, where it was compacted, from its summary and the card's comments, which hold what those
results no longer do. Give it the card too, and the note this session resumed from: the checker runs
no quill command, so save `quill show step#N` and, when the session's prompt was `Resume task#T`,
`quill show task#T` each to a file in the scratchpad and give it their paths. Its report opens with
the worktree, its toplevel and its HEAD; a report without them is VOID: run it once more, and a
second VOID is a failed check. PASS ends the check. A list: fix each item, then run it ONCE more; a
second list is a failed check, and its items go in the note's last lines, so the next session reads
them. When they would take the note past 2,000 characters, cut its other lines first, then each item
to its number and what differs.

## 5. Post the note

```bash
quill note step#N --body-file NOTE; echo "exit=$?"
```

Exit 0 posts it as a stop's note on the task card N's next session starts (the one in progress,
unless dropped, else the first in N's order neither dropped nor done by git, else N) and prints
`the next session's prompt: Resume task#T`. It refuses, writing nothing, a note over 2,000
characters, a card no claim holds (no `card/N` whose tip neither `dev` nor `main` holds), and a
card no session resumes (dropped, under a dropped step, not work a branch ships, or shipped). A
note is never edited: the next stop posts its own, and `quill show task#T` prints only the newest
in full.

Once the card's pull request has landed, the card has shipped and `dev` holds its branch's tip, so
`quill note` refuses and no session resumes the card. Then nothing is posted: remove what the
session and the note it resumed from left standing, say in the session's last output what could
not be removed, retire the lane's memory file (step 6), and the alert (step 7) says the card landed.

## 6. Memory

A stop writes no status into memory (ruling#5458), nor a step Josh is to do by hand (ruling#5471):
that is `quill by-hand`'s. The card, the task the next session resumes
and where the work stands are the tracker's and git's, and the alert carries `Resume task#T`. The
memory index is loaded into every session within a fixed byte budget, and a status kept there goes
stale when the card lands. An indexed entry in
`~/.claude/projects/-home-josh-projects-Shekel/memory/` holds only a fact that outlives the card,
such as a trap, a lesson or a way Josh asked to work, and its `hook:` names that fact. A stop that
leaves no such fact touches no memory file.

Once the card's pull request has landed (step 5), the lane reads each memory file it wrote for the
card. An entry whose hook names a fact that outlives the card stays. A file about the card itself
(its decisions, its traps while it was built) is retired, `indexed: false` and a `retired_note`
naming the merge, once each fact in it that outlives the card has moved into an entry of its own,
checked first against the entries that exist (ruling#5473). The lane's last session is the only one
that knows which of its facts died with the card.

A memory file written or retired regenerates the index:

```bash
python3 ~/.claude/projects/-home-josh-projects-Shekel/build_memory_index.py; echo "exit=$?"
```

Exit 0. It names each file it refuses and why. A hook naming a task to resume (`Resume task#N`,
`Resume step#N` or `Resume plan#N`, ruling#5472) or saying a card landed is retired, never
reworded, whoever's file it is: the file stays on disk for its lane, and every session's index
write is refused until it is retired. Over its byte budget, shorten a hook or retire an entry that
no longer holds.

## 7. The alert

The line, with HEAD's short sha and the session's name (`ListAgents` prints it):

```text
<session> stopped clean at <sha>, pushed, check passed. Close it, then: lane (or lane step#N)
```

An open session keeps its card's place in its goal, idle or not, and `lane` starts no second one on
that card, so the line asks him to close it. Once the card has landed there is none to go on with,
and the line ends `Close it, then: lane`. The prompt step 5 printed goes in the session's output,
under the line, for a session he would rather start by hand.

- A forced stop mid-piece reads `stopped mid-leaf`; an unpushed branch reads `not pushed`; a
  failed check reads `CHECK FAILED`; a stop after the card's pull request landed reads
  `step#N landed` in place of `stopped clean at <sha>, pushed, check passed`. Why goes in the
  session's output, never in the line, which stays under PushNotification's 200 characters.
- Send it with PushNotification, then put the same line FIRST, in bold, in the session's last
  output, followed by why it is not pushed and the failed check's items, if any: the tool skips
  the push while Josh's terminal is active, and the output line reaches him either way.

Then stop.
