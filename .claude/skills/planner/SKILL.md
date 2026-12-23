---
name: planner
description: Sort every open step of Shekel's plan into one of Josh's goals or the Backlog, each with its reason, merge the steps that say the same, drop the ones with nothing left to build, with evidence, and propose goals for Josh to accept or set aside. It decides no design, builds nothing and claims nothing. Invoke when Josh asks for the plan to be sorted, when `quill unsorted` lists steps after he changes a goal, or when a card says to run it.
---

# The planner

Josh's goals say what the work is for (ruling#5774). This skill keeps every open step in the goal it
serves, or in the Backlog, so the plan he looks at is true. A step is sorted by what a goal says
**done means**, never by its title, its arc or its Priority. CLAUDE.md's Rules hold here: rules 3, 4
and 8 most of all. The planner never decides how a step is built (R-BAL335): a step whose fix looks
wrong is sorted by its problem, and its text is left alone.

`quill unsorted` says what is left: every open step's title, those not sorted by the goals as they
are first. A step is sorted by `quill goal` alone, and stays so until the words it was judged by
change (`server/sorting.py` in the tracker). An empty first part is the end of the job.

## 1. Read the goals and the list

Save each to your scratchpad, and read both whole:

```bash
quill goals > goals.txt        # its first line is the version, V below
quill unsorted > unsorted.txt
```

A step listed with "was put in" was judged before the goals changed: read that reason first.

A step marked "(On hold)" waits for something its card names, a date or a paper not yet posted. Look
whether it has come, on the page the card names. Where it has, `quill hold step#N --lift`, so the
step is handed out.

## 2. Make batches

About 40 steps each, one arc at a time, and within an arc the titles that touch one subject
together. Steps that may say the same go in one batch whatever their arc, since a reader who has to
look the others up costs twice as much. Save each batch's cards whole, one file a batch, with each
open piece listed under a step:

```bash
for card in step#12 step#15 step#16; do quill show $card; echo ----; done > batch-1.txt
```

## 3. Sort: one reader a batch

One batch, read it yourself. More, hand each to a fresh subagent, two at a time, with `goals.txt`,
`unsorted.txt`, its batch and this section word for word. It changes nothing. It answers one line a
step: `step#N | verdict | reason | evidence`, the evidence being the proof of a finished step, what
a repeat asks that the step it repeats does not, or what a step that waits is waiting for.

**The verdict is the first of these that holds:**

1. **Finished**: nothing of it is left to build. Each part is done already, or what it would change
   is gone. Prove each in the tree its code lives in, Shekel's `origin/dev`, or for the tracker's
   own code `/opt/docker/git/shekel-tracker.git`: the file and line, or the commit. A card's words,
   its own or another's, are never evidence. Where the card asks for a measurement, make it if
   making it changes nothing; else the step is not finished.
2. **Repeat of step#M**: both cards name the same problem, and once M is built nothing of this step
   would be left. Read both whole.
   - Alike is not a repeat: two tax years, two screens or two causes are two steps.
   - A small mend is not a repeat of a larger step that will one day delete the thing it mends. The
     harm is there until then, so the mend stays.
   - Look for M in the whole list, by its subject, not in your batch alone.
   - M is the claimed one of the group, else the one with the lowest number. What the others ask
     beyond it is added to it (section 5), so which has the best text does not matter.
3. **Goal G**: G cannot be closed without it. Either some words of G's done-means are false until it
   is built, or a step in G needs it. Where that is so of several goals, G is the highest in Josh's
   rank. The reason names what stays false.
   - Words are false when something the app or the machine lets happen today makes them so, whether
     or not it has happened. A fault only a later change to the code could reach does not, nor does
     a new feature or a tidier way.
   - A check that falls due on a later date keeps something right or current, so it is in that goal,
     and it is put On hold until its date (`quill hold step#N`).
   - A goal's words mean what the rulings and documents on it say: the checkers of Fences made
     unnecessary are every fence of `docs/audits/fence_census_2026-10-11.md`.
4. **The Backlog**: every goal, active or proposed, can be closed without it. The reason says what
   the step is for, so that a later goal can find it.

**A split step** is judged by what its open pieces still owe, and is in the highest goal any of them
serves, since the pieces go where it goes. A piece that is itself finished, or a repeat of any step,
gets a line of its own.

**Josh's word on a step stands.** Where a ruling holding his own words settles its goal or its pace,
it is never moved to a goal lower in his rank, nor to the Backlog. The reason names the ruling, and
where the step's own words fit another goal, section 6's report says which.

**Unsure is not a verdict.** Between a goal and the Backlog, it is the goal: a wrong step in a goal
is seen when it is handed out, and one in the Backlog is seen by nobody. Between dropping and
keeping, keep.

**The reason is one sentence** of at most 280 characters, in plain words Josh would use, ending in a
full stop.

**Never drop** a step that is claimed, that is Urgent, or that holds a comment of Josh's no answer
has followed.

## 4. Check: a second reader, who has not seen the first's reasons

Every verdict of finished, repeat or Backlog goes to a fresh subagent with the same files and
section 3 word for word. Tell it which steps to judge, and never what was decided or why. Compare
the two. Where they agree, it stands. Where they differ, read the card and the goal's words
yourself: the words settle it, and when they do not, section 3's rule for the unsure does.

A goal's placings are not checked twice.

## 5. Record, in this order

The order matters: a proposal changes what every step in the Backlog is judged by, so those are
written last.

**Goals first**, each with its reason, and a hold on each step that waits:

```bash
quill goal step#N --to G --why "..." --goals-version V
quill hold step#N              # its card names what it waits for; add it where it does not
```

**Then repeats and drops.** A drop is final: no command takes it back. Gather the repeats of all the
batches first, so that each group has one step that stays (S), by section 3's test. Before each
other step of the group (L) goes:

- what L's text or comments say that S's do not is added to S (`quill edit`, or `quill comment` for
  a measurement or a finding);
- each open step on L's `needed by` lines is made to need S (`quill block step#K --by step#S`), and
  the old need removed (`--remove`); what L needs and S does not is added to S;
- each open finding L owns is handed on (`quill hand finding#F --to step#S`);
- a Priority Josh gave L that is higher than S's, and a label S lacks, go to S.

Then `quill drop step#L --why "..."`, naming S and why nothing of L is left. A finished step's drop
gives the file and line or the commit, and its needs and findings are moved or settled the same way
first.

**Then proposals.** At most five goals stand proposed and undecided at once, counting those there
already. Propose one where several steps share an outcome Josh would recognise as his, that no goal
holds and that he has not set aside. Its done-means is something he could check by looking, in a few
sentences, and it can end.

```bash
quill propose --title "..." --done-means "..."
quill goals > goals.txt        # a new version: use it from here on
quill goal step#N --to NEW --why "..." --goals-version V
```

**The work a goal still lacks.** For a goal Josh named, read its done-means against its steps: where
some of its words no open step reaches, file the step that would, after a search of the open titles
for it. For a goal you propose, say in the report what is missing; filing it waits until he accepts.

**The Backlog last**, by the newest version:

```bash
quill goal step#N --backlog --why "..." --goals-version V
```

An answer saying a step "is still not sorted" means the goals changed while you worked: judge it
again by the new words.

## 6. Finish

`quill unsorted` says `not sorted: 0 open steps`, or names only steps filed while you worked, which
you sort too. Then tell Josh, in plain words and few of them:

- how many steps each goal gained, how many were dropped as finished and as repeats, and how many
  are in the Backlog;
- each goal proposed, in a sentence, and that he accepts it or sets it aside on the board's Goals
  page;
- how many steps fit no goal, and what the largest groups of them are, in one sentence;
- each step his ruling keeps in a goal its own words do not fit, and the goal they fit; and each
  drop of a step he once ruled on, with the later ruling it rests on.

It asks him nothing. A step only he can judge, because it turns on what his money means or what he
wants, stays where it is, and the report names it.
