---
name: planner
description: Sort every open step of Shekel's plan to the one of Josh's sub-goals it serves or the Backlog, each with its reason, plan the sub-goals nobody has, find what each step waits on, merge the steps that say the same, drop the ones with nothing left to build or that add nothing, with evidence, and propose goals for Josh to accept or set aside, one he names among them. It decides no design, builds nothing and claims nothing. Invoke when Josh asks for the plan to be sorted, when he says "new goal", when `quill unsorted` lists steps after he changes a goal, when a sub-goal of his has no step, or when a card says to run it.
---

# The planner

Josh's goals say what the work is for, each by a short list of **sub-goals**: lines he checks by
looking, in his order, and ticks himself (ruling#6806). This skill keeps every open step on the one
sub-goal it serves, or in the Backlog, so the plan he looks at is true. A step is sorted by a
sub-goal's **words**, never by its title. CLAUDE.md's Rules hold here: rules 3, 4 and 8 most of all.
The planner never decides how a step is built (R-BAL335): a step whose fix looks wrong is sorted by
its problem, and its text is left alone. It pauses nothing and lifts no pause: On hold is Josh's.

**`lane` starts this run by itself** once a step has gone unsorted a week (ruling#5775), or a
sub-goal of an active goal has no step, in the worktree `~/projects/shekel-planner`, on a branch
`planner` that stays on this machine: nothing is committed there. Josh asks for one sooner whenever
he likes.

`quill unsorted` says what is left: every open step's title and the sub-goal it serves, those not
sorted by the goals as they are first. A step is sorted by `quill goal` alone, and stays so until
the words it was judged by change (`server/sorting.py` in the tracker). An empty first part is the
end of the job.

## 1. Read the goals and the list

Everything a run reads and answers is kept in a folder of its own, since a run can outlast its
session:

```bash
D=~/projects/shekel-handoffs/planner-$(date +%F); mkdir -p $D/cards
quill goals > $D/goals.txt        # its "goals version" line gives V below
quill unsorted > $D/unsorted.txt
for n in 12 15 16; do quill show step#$n > $D/cards/$n.txt; done   # each to judge, and its pieces
```

**A run that stopped halfway** left such a folder with no `finished` file in it. Go on in that one.
An answer saved there counts while the goals' version is the same and `quill show` still prints the
card it was made from: `quill show step#12 | diff -I '^  board:' $D/cards/12.txt -` prints nothing.

**A step listed with "changed since"** was sorted before those sub-goals changed. One reader judges
it by those alone, from its title and the reason it holds, and opens the card only where their words
might fit. The rest of this skill is for the steps nobody has sorted, and for the ones that reader
says now fit elsewhere.

## 2. Make batches

About 40 steps each, cut by what the steps touch, a screen, a module or a script, whatever they
serve: two sessions name one fault in different words, and a step waits on another that changes the
same code, so the reader has to hold both (ruling#6911). A batch is one file of its cards whole, a
split step's pieces after it. The first pass, over 709 steps, cut its batches, compared its readers
and recorded by the scripts in `~/projects/shekel-handoffs/planner-2026-12-23/`, for a run too large
to do by hand.

## 3. Sort: one reader a batch

One batch, read it yourself. More, hand each to a fresh subagent, two at a time, with `goals.txt`,
`unsorted.txt`, its batch and this section word for word. It writes its answers to a file of its own
in the run's folder, one line a step: `step#N | verdict | reason | evidence`, the evidence being the
proof of a finished step, what a repeat asks that the step it repeats does not, who would meet what
a step that adds nothing mends, or what a step that waits is waiting for; then one line for each
need it finds: `step#N | needs | step#M | file and line`.

**A reader changes nothing.** Of `quill` it runs `show`, `goals`, `unsorted` and `spec-history`
alone. It edits no file but its answers, deletes nothing it did not make, commits nothing and starts
no test suite.

**The verdict is the first of these that holds:**

1. **Finished**: nothing of it is left to build. Each part is done already, or what it would change
   is gone. Prove each in the tree its code lives in, Shekel's `origin/dev`, or for the tracker's
   own code `/opt/docker/git/shekel-tracker.git`: the file and line, or the commit. A card's words,
   its own or another's, are never evidence. Where the card asks for a measurement, make it if
   making it changes nothing; else the step is not finished.
2. **Repeat of step#M**: both cards name the same problem, and once M is built nothing of this step
   would be left. Read both whole. M is the lowest number of all that say the same.
   - Compare what is wrong in each, traced in the code, never the titles nor what an older card says
     to build. Two faults that one fix at their root would end are one step.
   - Alike is not a repeat: two tax years, two screens or two causes are two steps. Where two
     overlap in part, the shared part stays in one of them, and the other needs it.
   - A small mend is not a repeat of a larger step that will one day delete the thing it mends. The
     harm is there until then, so the mend stays.
   - Look for M in the whole list, by its subject, not in your batch alone. Where your step is the
     lowest itself, its evidence names the others.
   - One "asked for by Josh" is M itself, whatever its number; of two of his, the lower.
3. **Adds nothing** (ruling#6911): nobody would meet what it mends, and neither Josh, his wife nor a
   session would be better off with it built. Trace the sentence CLAUDE.md rule 4 asks for, who
   meets it, doing what, and what they then see, lose or pay, in the code and in the records of what
   they do; the card's own claim is not evidence. It is never wrong money, nor a security hole, that
   the app lets somebody reach: that they have never done it is no ground to drop one, and it stays,
   for the sub-goal that keeps production right, its text opening with who would reach it (CLAUDE.md
   rule 4, ruling#7103). A safeguard goes by ruling#6809: it stays where it gives a money
   calculation its one home or closes a gap in the one that is there.
4. **Sub-goal L**: some of L's words are false until it is built. Where that is so of several, L is
   the first of them in Josh's order, his goals' rank and then his order in each, since he cannot
   tick it without the step. The reason names what stays false. A sub-goal he ticked or struck out
   takes none.
   - Words are false when something the app or the machine lets happen today makes them so, whether
     or not it has happened. A fault only a later change to the code could reach does not, nor does
     a new feature or a tidier way. For the upkeep sub-goal the thing is the tool or the test
     itself: one that misbehaves or proves nothing today counts, and a test nobody wrote of code
     that is right does not.
   - A check that falls due on a later date, or once something else is done, keeps something right
     or current, so it serves that sub-goal, and the reason says what it waits for.
   - That a step of L needs this one does not make it L's: `quill next` hands out what a step needs
     ahead of it, whatever it serves.
   - A sub-goal's words mean what the rulings on it say: building and releasing "even when GitHub is
     down or blocks me" is the whole move off GitHub, step#4358 with its pieces (ruling#6882).
5. **The Backlog**: every open sub-goal of a goal, active or proposed, can be ticked without it, and
   it is worth building all the same. The reason says what the step is for, so that a later sub-goal
   can find it.

**What each kept step waits on** (ruling#6911). Most cards name no need, so its absence there says
nothing. Trace in the code what mending its problem would change and read. It needs step#M where M
makes what it stands on, or where building it before M would see it undone or built again. Name the
file and line that shows it. A need its card names that the code no longer bears out is named too,
to be removed.

**A split step** is judged by what its open pieces still owe, and serves the first sub-goal any of
them does, since the pieces go where it goes. A piece that is itself finished, or a repeat of any
step, gets a line of its own, and any other piece none.

**Josh's word on a step stands.** Where a ruling holding his own words settles its goal or its pace,
it is never moved lower in his order, nor to the Backlog. Where one says it is to be built, it is
never dropped but by a later ruling of his. The reason names the ruling. A place he gave a step
himself on the board is his word on what it serves too: `quill unsorted` marks each such step "put
there by Josh". It stays there, sorted, with no reason owed, and `quill goal` is never run on it.
When he has closed that goal, or ticked or struck out that sub-goal, it is listed as not sorted, "by
Josh", and is judged like any other. A step or a piece he put back after a drop, which
`quill unsorted` says beneath it was "put back" and "by Josh", is one he wants kept, with each step
that came back with it: none is dropped again until he says so.

**A step "asked for by Josh"** in `quill unsorted` is one he added himself, and `quill show` prints
his own words above whatever a session added. It is judged by those words, and never adds nothing.
Nothing is written on it here. One he also put in its goal himself is sorted already, and is still
read once, for the verdict Repeat alone, by the first run whose list holds it: one `quill show` says
he added after the last finished run read its list, the time of that folder's `unsorted.txt`, never
of its `finished`.

**A step only Josh can judge**, because which sub-goal it serves, or whether to build it at all,
turns on what his money means or what he wants, stays where it is, and its reason begins "Waits on
Josh:" and says what he has to settle. How a step should come out is its own lane's to ask him, and
changes no verdict here.

**Unsure is not a verdict.** Between a sub-goal and the Backlog, it is the sub-goal: a wrong step
there is seen when it is handed out, and one in the Backlog is seen by nobody. Between dropping and
keeping, keep, but for a step that seems to add nothing: that one goes on Josh's list as in doubt
(section 5).

**The reason is one sentence** of at most 280 characters, in plain words Josh would use, ending in a
full stop.

## 4. Check: a second reader, who has not seen the first's reasons

A fresh subagent, with the same files and section 3 word for word, judges every step whose verdict
is finished, repeat, adds nothing or the Backlog, and every step that would leave the active goal it
is in, for a higher one, a lower one or none. Tell it which steps to judge, and never what was
decided or why. Compare the two. Where they agree, it stands. Where they differ, read the card and
the sub-goal's words yourself: the words settle it, and when they do not, section 3's rule for the
unsure does.

The other placings are not checked twice.

## 5. Record, in this order

`--goals-version` is always the version the step's last reader judged by, never a newer one.

**Goals first**, each with its reason:

```bash
quill goal step#N --to L --why "..." --goals-version V    # L, a sub-goal's number
```

**Then repeats and drops.** Just before each, run the `diff` of section 1 on the card again, and
judge again one that has changed. A drop can be taken back, by Josh on the card's page or by a
session (`quill put-back step#N --why "..."`), with what was dropped with it. One dropped on Josh's
word comes back, or is filed again, only once he says so (`--josh`). What you moved to another step
first stays there, so move only what this section names, and let the drop's reason name the step it
went to.

Gather the repeats of all the batches first, into groups, those the evidence names in other batches
among them: one no reader held both cards of goes to a reader who does. A finished step leaves its
group before anything else is settled. Then see what each step of the group holds that a drop would
lose:

- a claim, its own or a piece's (`claim:` in `quill show`), or work a released claim left behind
  (`git ls-remote --heads origin 'released/N/*'`);
- open pieces or open tasks;
- a ruling or a question it owns;
- Urgent;
- that Josh asked for it.

Then one of these:

- **None holds any.** The one that already asks all the others do stays; where none does, the lowest
  number.
- **One does.** That one stays.
- **The one that stays is claimed, or a second one holds something too.** Nothing is dropped. The
  one that stays is then the one claimed, else the one Josh asked for, else the lowest number. Each
  of the others is made to need the one that stays (`quill block step#L --by step#S`), so it waits.
  It is placed like any step, and a later run finds it finished.

In the first two, before each other step (L) goes, the one that stays (S) takes over from it:

- what L or its comments show to be wrong that S does not, its evidence and every word of Josh's,
  goes to S in a comment; what L says to build goes nowhere (ruling#7931);
- each open step on L's `needed by` lines is made to need S, and its need of L removed
  (`quill block step#K --by step#L --remove`); a need S has of L is removed; what else L needs and S
  does not is added to S;
- each open finding L owns is handed on (`quill hand finding#F --to step#S`), to the open piece that
  would fix it where S is split;
- each label S lacks goes to S.

Where S is one Josh asked for that has no Effort yet, L's goes with it (`quill effort`).

Then `quill drop step#L --why "..."`, naming S and saying that nothing of L is left.

**A finished step** is dropped with the file and line or the commit as its reason. What waits on it
waits for nothing, so each such need is removed. Each open finding it owns is dropped if it is
proved fixed too, else handed on. One that is Urgent, is claimed or has released work is not
dropped: it is placed where it is, and the report names it. One Josh asked for is dropped once he
says so (`quill drop step#N --josh --why "..."`): ask him with the page below, saying what does what
he asked for and where he can see it, and place it until he answers.

**A step that adds nothing** is dropped once Josh has seen it, since he can put back only a drop he
knows of: one page in his own browser, grouped by subject, one sentence a step saying what it would
mend and why nobody meets it, those in doubt first. What he keeps is placed, its reason naming his
word.

A drop the server refuses names what it would lose. Settle that, never go round it.

**Then the order.** Record each need found (`quill block step#N --by step#M`, `--remove` for one the
code no longer bears out). Then one fresh reader a goal reads its steps in the order the board shows
them, as the list somebody would build it from: a step that stands before what it needs, or that
would cost less after another, is a need missed, traced and recorded the same way. Read again until
nothing moves.

**Then proposals**, from steps no active goal holds. At most five goals stand proposed and undecided
at once, counting those there already. Propose one where several steps share an outcome Josh would
recognise as his, that no goal holds and that he has not set aside (`quill goals` lists those). Its
sub-goals are three to six lines in plain words, each something he could check by looking and tick,
in the order he would want them.

```bash
quill propose --title "..." --line "..." --line "..."
quill goals > $D/goals-2.txt      # a new version, V2, and the new sub-goals' numbers
quill goal step#N --to L --why "..." --goals-version V2
```

**The work a sub-goal still lacks.** For each open sub-goal of an active goal, and of a goal Josh
named, read its words against its steps, and against the code: where some of them no open step
reaches, file the step that would, after a search of the open titles for it. Its text says which of
the words are false today and what shows it, as CLAUDE.md says a step's is written, and never how to
make them true. For a goal you propose yourself, say in the report what is missing; filing it waits
until he accepts.

**No run ends with a sub-goal left at "(no open step)"** in `quill goals`: the run is due again
until each has a step or a reason. One whose words are true already, or that nothing can be filed
for yet, gets the reason, in a sentence he reads on his page: what to open and look at, so that he
can tick it, or what it waits for.

```bash
quill leave L --why "..." --goals-version V
```

**The Backlog last.** Compare the sub-goals' words now with the ones the readers had. Where one is
new or reworded, by you or by Josh, one reader judges every step bound for the Backlog against that
one alone, from its title and its reason; those that fit go there. Then the rest, by the version
that reader had:

```bash
quill goal step#N --backlog --why "..." --goals-version V2
```

An answer saying a step "is still not sorted" means the goals changed again: judge it by what
changed.

## 6. Finish

`quill unsorted` says `not sorted: 0 open steps`, or names only steps filed while you worked, which
you sort too, and `quill goals` marks no sub-goal "(no open step)". Write the report to
`$D/finished`, and tell Josh the same, in plain words and few of them:

- how many steps each goal gained and lost, and each one that left the goal it was in, with why;
- how many were dropped as finished and how many as repeats, and that he can put any of them back
  from its own page; how many wait behind the step they repeat, and how many are in the Backlog;
- for each goal, the sessions left and how many of its steps have no estimate (`quill goals`);
- each sub-goal you left with no step, and why, those ready for him to try and tick first; and each
  goal a ruling of his has ended: ticking, closing and rewording are his alone;
- each goal proposed, in a sentence, and that he accepts it or sets it aside on the board's
  Direction page;
- the largest groups of steps that fit no goal, in one sentence;
- each step he asked for himself: the goal it went to, or that it is in the Backlog, where he can
  pick a goal for one he wants sooner, or the step it waits behind;
- each step a ruling of his keeps where its own words do not fit, and the sub-goal they fit;
- each step that waits for a date or a paper, and what for: a pause until then is his to set.

Then ask him what each step that waits on him turns on, by `/design-forks`.

## A goal Josh names

He says "new goal: ..." to any session (ruling#5775). It comes back to him as a proposal with its
steps:

1. Propose it in his words, with the sub-goals he named, or three to six he could check by looking.
2. One reader takes `unsorted.txt` and picks the steps whose titles might serve it, then reads those
   cards whole and judges each against it alone. Those in no active goal that fit go to the sub-goal
   they serve, by `quill goal`. Those an active goal holds stay there, and are named to him.
3. File the work it lacks, as section 5 says.
4. Tell him what it holds, what was filed, the sessions left and how many of its steps have no
   estimate.

Every step in the Backlog is then to be judged by the new goal: section 1's "changed since" says
how, in the same run.
