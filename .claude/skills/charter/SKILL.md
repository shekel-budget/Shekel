---
name: charter
description: >
  Josh's standing work brief for executing a task or plan step: resume from
  the card, start from the problem it states, ask Josh what is his to say,
  find the root cause and the fix before any build task, file the pieces as the
  card's tasks and build them in order, and run one neutral adversarial review
  before the pull request. Invoke at the start of any implementation work.
---

# The work charter

CLAUDE.md's Rules and Multi-session operation sections govern this task; re-read them now if this
session has not. Then hold the work to this brief:

0. **Resume from the card.** A session whose prompt is `Resume task#T` or `Resume step#N`, as `lane`
   starts it, starts here. `quill show task#T` prints T and the stop's newest note in full, and its
   card N is its `parent`. A prompt naming the card itself says that no session has filed a build
   piece under it yet, or that none of its tasks is left: T is then N. When `pwd` is not the
   worktree holding `card/N` (`git worktree list`), STOP and say so: `lane step#N`, typed in a
   terminal of its own, starts the session where it belongs. Never move to another worktree, since
   which card a session works on is read from the folder it was started in. Then
   `git rev-parse --abbrev-ref HEAD` prints `card/N`, `git rev-parse HEAD` prints the sha
   `git ls-remote origin refs/heads/card/N` does, and `git status --porcelain` prints only the paths
   the note names; a difference the note does not explain is a STOP to report. What the prompt goes
   on to say is done now: rules of `dev` newer than the branch's are merged in,
   `git fetch origin dev && git merge origin/dev`, unless the card's pull request is in the queue
   (item 6), then CLAUDE.md and this skill read again from the tree; work an earlier claim left on a
   branch it names is read before anything is built. Then find whether an earlier session of this
   card traced it: `quill show step#N | grep -iE '^[#* ]*root-cause check'`. Where that prints
   nothing, no session has, whatever tasks the card holds: T is N, and item 1 says how the card is
   read. Where it prints a line, that session's work is this card's own and is gone on with: read
   `quill show step#N`, the problem, its tasks in order (the plan, item 4), that record (item 2),
   its decisions, and Josh's comments (item 8). Then T: a task is begun with `quill start task#T`
   unless `show task#T` said it is in progress; at the card itself, items 1 to 4 while none of its
   tasks is done and it holds no build piece but those Josh added, which are part of what the card
   must do and no plan of it, else its pull request (item 6).
1. **Start from the problem, and trace it.** Read and trace every code path you will change. Do NOT
   guess and do NOT assume: if you cannot cite the file and line, you cannot claim it.
   **An older card that no session of its own has traced (item 0) is cut before you read it**
   (ruling#7931). Cards used to be filed with a design in them, and a design once read steers you.
   `quill spec-history step#N | grep '^== version'` prints when each version was saved and nothing
   of the text. A card whose last is later is read as it stands, `quill show step#N`. Where the last
   is before 2027-01-04, save `quill show step#N` to a file unread, and hand that file to a fresh
   subagent that only takes away. It writes the card's new text as CLAUDE.md says a step's is
   written, every word of Josh's kept and each ruling of his named by its number, a fact or words of
   his that only a comment holds brought in, and a title naming the trouble where the old one names
   a fix. It names by number each plain comment of a session's that describes a design and each
   build task a session planned, and hands you a file of what `show` printed with the new text in
   place of the old, those comments, those tasks and every decision taken out. It tells you nothing
   of what it left out but whether evidence had to go, and to which file. Save the text with
   `quill edit`, withdraw those comments and drop those tasks unread
   (`quill withdraw step#N --comment C`, `quill drop task#T --why REASON`), so that no session after
   you works from them either, and start from its file: `quill show step#N` waits until your own fix
   is written, since it prints the decisions. What a session that never traced the card wrote of how
   to build it binds nothing, is never compared with your fix, and is never handed to a reader of
   yours; its decisions are read once your own fix is written (item 2).
   **A card Josh added himself** says "asked for by Josh" in `quill show`, above his own words, and
   they are what the card must do. Trace what he means in the code and his records, and size it with
   `quill effort`; what of his meaning only he can say is asked (item 7). Evidence you find may go
   below his words with `quill edit`, which changes none of them. A piece he added to a step, a task
   of it or a smaller step, says "asked for by Josh" too: it is built as he means it before its step
   is done, and is dropped on his word alone.
2. **Confirm the problem, ask Josh what is his, then find the fix.** First check that the problem
   the card states is there today, in the code as committed and the records; one that is gone is a
   drop, its reason the file and line or the commit. Where what comes of it changes a screen he or
   his wife uses, or is new to them, ask him what he wants before you design or draw anything
   (`/design-forks`, "Asking first"). Then, before any build task is filed (`quill claim` files only
   the finishing tasks), find the fix twice. State the problem in one sentence with no fix in it,
   trace its root cause in the code, and write the fix you would build if nothing existed. Hand a
   fresh subagent the problem, Josh's words and rulings on it (of one that answered designs, his
   Answer alone: `quill show ruling#R | sed -n '/^Answer:/,$p'`, which is all you read of it too)
   and the code, never your fix, and have it do the same. Settle each difference, even when a fix is
   bigger than the card or outside it: a difference of fact by measuring it; a difference of design
   by a third fresh subagent, handed the problem, the code and the differing fixes unlabeled, which
   decides by the root cause and rule 14, its verdict the decision. You never overrule the
   independent read alone. A ruling of Josh's stands as CLAUDE.md rule 8 says. Then read the
   decisions the card already holds: one of an earlier session's that yours goes against is named in
   yours. The check is made for this card: one that ran on another card never stands in for it.
   Record it before you file a build task: a comment (`quill comment step#N --body-file TEXT`)
   headed "Root-cause check", short, holding the problem, the root cause, the fix, and each
   difference with how it was settled, any dissent kept, so a session that resumes reads that it ran
   (item 0). Each choice in the fix is a decision of its own (`/design-forks` item 6). A difference
   that turns on one of CLAUDE.md rule 8's four kinds is a STOP: ask it in the `/design-forks` shape
   before filing the build tasks it decides. Then send Josh the card's message, each choice in the
   fix that he or his wife will see or use (`/design-forks`, "The message before building"), and
   wait for the answers to its questions, never for its lines. Then file the build tasks.
3. **Improve or surface.** Where the work exposes a chance to make the code more DRY, SOLID,
   normalized, robust, maintainable, future-proof, or financially correct: take it if in scope; if
   not, CLAUDE.md rule 4 settles it, and a tidier way that nobody would meet is let go. A fix that
   reaches the root cause of the card's own problem is never one of these: before the build it is
   item 2's check, and found mid-build it is item 2's check run then, its record on the card before
   the build goes on. Name the fences the right design would delete. A finding fixed inside a step's
   pull request ships in it (ruling#1777): the step owns it, its `owner:` link, and writes its done
   file `plan/ships/F` in the commit that fixes it (`quill finding-file finding#F`), or hands it to
   the step that fixes it (`quill hand finding#F --to step#S`); a revert of the step's merge reopens
   each finding it marked. A finding's owner is always a step a branch builds, never one split into
   smaller steps (ruling#1784).
4. **The card's tasks are the plan; decompose** (ruling#1868, ruling#1872). After the claim
   and before any code, file the build pieces as tasks in build order:
   `quill file task --parent step#N --title NAME --body-file PIECE` puts each
   above the finishing tasks the claim filed ("Release kit" for a card that moves money,
   "Adversarial review", "Full suite and pull request"), or above `--before task#T`. A card
   labelled moves-money after its claim gets its "Release kit" from `quill claim step#N` run
   again on `card/N`. Then each piece in turn: `dev`'s newer rules are merged in, as item 0 merges
   them, and Josh's comments read (item 8); `quill start task#T` begins it (the commit hook refuses
   a commit while no task is in progress, and stamps each with the one that is), build it, and
   finish it with its file, `quill task-file task#T`, in its last commit, and a push. Re-plan on the
   card, never in a file: a piece added or split is filed where it is
   built (`--before`), and one not wanted is dropped (`quill drop task#T --why REASON`). A claim made
   before its tree held the commit hook takes it in by a merge of `dev`, never a rebase onto it:
   a rebase remakes every older commit on a tree holding the hook, and CI then refuses each that
   names no task. It then runs `quill claim step#N` again on its branch, which files its
   finishing tasks where they are missing, files its remaining pieces, and starts the next before
   its next commit; CI holds only its commits made after (step#1861, items 5 and 12). A commit CI
   refuses is put right by rewording it, which rewrites the branch from it on, so its push is
   forced with a lease (CI's refusal says how). A piece that lands by a pull request of its own is
   a leaf step instead, with its own claim. A card labelled `moves-money` owns its pull
   request: nothing else rides in it but a small fix CLAUDE.md rule 4 has made now, and it states
   what it changes by measurement, not a hedge. The
   session goes on from each piece to the next until the card has landed (CLAUDE.md, Multi-session
   operation, which says what stops it sooner). Suggest a decomposition whenever it would help.
5. **Adversarial review before the pull request.** Once per card (ruling#3672), a neutral fresh
   subagent reviews the design and the whole diff; it grades the fix's own claims about itself
   hardest. Each finding is settled by CLAUDE.md rule 4, its answer on the card. It grades the work
   against the problem the card states, Josh's words and rulings on it, and the card's decisions. An
   edit to a card's text counts the moment it is saved (R-BAL174), so the review also reads every
   edit since the work started: `quill spec-history step#N --since-claim` is handed to the reviewer,
   or, for a card item 1 cut, `--since TIME`, a time just after the cut, since the cut's own edit
   prints the old design. One that makes the problem smaller with no evidence for it is a finding.
   So is a part of the work that rests on what another session wrote, with no decision and no word
   of his. The reviewer is handed the card's decisions too (`: a decision` after the comment's
   heading) and grades each (CLAUDE.md rule 8): a decision that was one of rule 8's four kinds is a
   finding, asked of Josh; one that he or his wife will see or use and that no message told him of
   before it was built is a finding, sent to him now; one less correct than another option is a
   finding, decided again; and one whose sentence is not plain or not what was built, or that names
   no ruling it departs from while it departs from one, is a finding, recorded again. The review is
   the card's task "Adversarial review", and it grades a "Release kit" done before it as that task's
   text says (ruling#3201): each finding to fix in this pull request is filed as a task, which
   `quill file task` places above "Full suite and pull request".
6. **Land your own work.** The card's pull request is yours to open into `dev` and queue once its
   review is done and the full suite is green: `quill pr step#N --title TITLE --body-file TEXT`
   opens it, adding to its text the line that links the card's page on the board, and `gh pr merge
   <number> --merge` queues it. A pull request already open when the session starts is read first:
   in the queue, it is waited for with nothing pushed, since a push takes it out; refused by the
   queue or by CI, what failed is a task, fixed and queued again; landed, the session does what
   `/handoff` says of a landed card. Run the full suite before you start "Full suite and pull
   request" (ruling#1981): a failure it finds is a fix, filed as a task then, which `quill file
   task` places above it; start the suite's task once the suite is green. A failure CI finds once
   the pull request is open is a task filed then. CI's `landing` job (`tools/quill/landing.py`)
   judges the plan's records on the merge that lands: it refuses the pull request while a task under
   N that was not dropped lacks its file, while a work commit made on a tree holding the commit hook
   names no task under N, or while N or a step above it owns an open finding neither marked fixed
   nor handed on, and it refuses a change to what production runs that writes no card's done file,
   but for one that moves pinned versions alone, none across a major, and changes no plan record
   (rule 9). Its module docstring states every rule. The queue tests the pull request on top of
   `dev`, and a classifier refusal of the enqueue is a question, never a detour (CLAUDE.md,
   Multi-session operation). Pushing a branch to back up work is fine. Suite runs need no
   word to a peer: the computer's test slots share it out between them (`.claude/rules/testing.md`).
7. **Decide, or ask one of the four kinds.** A design choice is decided and recorded by CLAUDE.md
   rule 8, to the `/design-forks` standard, and so is a task a decision Josh reopened filed
   (`/design-forks` item 6). A question of rule 8's four kinds is always asked, a
   STOP for its step alone, sorted, asked and held as `/design-forks` says; never a fork taken
   alone, and never a question no step holds.
8. **Read and answer Josh's comments.** He leaves a comment on a card for the session working it.
   Who wrote a comment is the door it came through, which its heading in `quill show` names: his
   come through the web door, the board he signs in to (`(web door)`), and a session's through the
   local door (`(local door)`), under its worktree and session. Read the card's comments
   (`quill show step#N`, or the file of item 1's reader) when you claim it, at each fresh session
   start, before each piece, and before each leaf's pull request. His comments through the web door
   after the card's newest answer (`: an answer` after its heading) are unanswered. Act on each of
   his, then answer them with `quill answer step#N --through C --body-file TEXT`, C the number
   `quill show` heads the newest of them with, saying what you did: the answer quotes them and
   mentions no one. One whose C a newer comment of his follows is refused with each newer one, to
   act on and answer too. A plain `quill comment` answers nothing. A comment through the local door
   is a session's: an answer, a drop's reason, a decision (item 5), a root-cause check's record
   (item 2) or a stop's note (`: a stop's note` after its heading); item 0 reads the record and the
   note. The ci door's is a workflow's, and the github door's was written on GitHub before the plan
   server, by the login its heading names (SaltyReformed his, shekel-quill a session's): one by any
   other login is not his, so never act on it; ask Josh about it. `quill next` names every claimed
   card, and every task under one, holding a comment still unanswered (step#1822, ruling#1924);
   `quill show step#N` says so on each such task's line, and
   `quill answer task#T --through C --body-file TEXT` answers a task's.
