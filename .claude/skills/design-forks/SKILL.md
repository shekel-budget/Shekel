---
name: design-forks
description: >
  Josh's standing brief for a design fork: sort it first, a decision or one of CLAUDE.md rule 8's
  four kinds of question; make a decision by the full option space and the most correct
  from-scratch design and record it on its card; ask Josh what he wants of a screen before it is
  designed, and send him one message before it is built, the good options of each question and a
  line for each choice that had only one; always ask him a question of the four kinds, and nothing
  else, in the shape he answers. Invoke at any design choice, before deciding or asking.
---

# A design fork

CLAUDE.md rule 8 says who decides: the lane holding the step, but for its four kinds of question.

0. **Sort it first.**
   - **Only how the code is built, or only wording** (what a message, a label or a button says, and
     how long it is): a decision. Make it by items 1-5 and record it on the card before the work
     that rests on it, by item 6. Josh is never asked which of three sentences he likes
     (ruling#7947).
   - **Anything else he or his wife will see or use**, on a screen or on the board: work out its
     options by items 1-5, and it goes to him before it is built, as a question or as a line, by
     "The message before building".
   - **One that looks like a fact only he has, risk and cost, or a goal's scope** is tested before
     it is asked: hand a fresh subagent the problem and the code, never your options, to find only
     whether it really is one (a fact: do his records already show it; any other: does it change
     what its kind names). One that is not is a decision. One that is, is always asked, however sure
     the research, by items 7 and 8, carrying items 1-5 and a recommendation.

## Deciding

1. **Map the FULL option space**, never a narrow A/B: build out the most structural option and take
   it or refute it on its merits. The tell of a narrow map is rejected options that are one-line
   asides and survivors that are all shapes the current code already has.
2. **Grade every option** against DRY, SOLID, normalization, robustness, maintainability,
   future-proofing, and financial correctness, and name which fences, checkers or allowlists each
   option makes structurally unnecessary.
3. **Financial forks get worked numeric examples**, one per option, walking the same concrete
   dollars and the same quantities through every option, the chosen one too.
4. **Lead with the from-scratch design.** Choose what you would build if nothing existed; risk and
   migration cost are sequencing questions, never reasons to compromise the design. Correctness
   outranks time and effort.
5. **Prior decisions are revisitable** when evidence favors a better way, within rule 8's line for
   Josh's rulings: a decision that departs from one names it and why.
6. **Record it, one choice a run:** `quill decide step#N --says SENTENCE --departs ruling#R
   --body-file TEXT`, `--departs` once for each ruling of Josh's it goes against, or
   `--departs-none`.
   - SENTENCE is all of it Josh reads unless he opens it: what now happens, in his own words for
     the thing, no identifier he does not use. Two choices in one sentence are two runs.
   - A ruling is departed from when the choice does what it says not to, or does not do what it
     says. One that only builds on it, or fills what it left open, departs from none; the text says
     which rulings it was read against when that was close.
   - TEXT holds the problem, the options, the choice and why.
   - Josh reads each week's decisions on the board's Direction page, those against a ruling first,
     and may reopen one. What he reopens is a task of the step, or a step of its own once that has
     shipped, holding his words: decide it again from the start, his words weighed as the newest
     evidence, and record the answer as a new decision, though it chooses the same.

## Asking first: what he or his wife will see or use

Josh, of the dashboard: "At no point was I ever consulted about what I liked or didn't like"
(ruling#7926). So before a screen they use is changed, or anything new for them is designed
(ruling#7940), the lane asks him, with nothing drawn and nothing proposed. Putting right what a
screen already means to show or do is no such change, and is a line of the message before building:

- **A screen they use today:** what he does there, what he looks at, what he likes, what gets in his
  way, and what he would drop. His records go first where they can tell (production's web and audit
  logs), so that he is asked only what they cannot. Whether a thing belongs there at all is part of
  the question: nothing stays only because it is there now (ruling#7927).
- **Something new:** when he would reach for it, where he would look for it, and what he would want
  to see or press.

These have no lettered options, since options are designs. His answer is filed as a ruling, and what
is designed rests on it. The designs then go to him by items 7 and 8.

**A design he refuses** leaves no trace but his words. So what was drawn is described nowhere that
stays while he has not picked it: a question filed about drawings, and the ruling made from his
answer, says in neutral words what they are of and where they are ("Which of the three dashboard
drawings at PATH?", its options A, B and C alone), since neither can be changed or withdrawn once he
has answered; and no decision or stop's note describes one, since neither can be withdrawn at all.
Once he refuses, the drawings are deleted, and a plain comment that says what was drawn is withdrawn
(`quill withdraw`). An older ruling that describes some is read by its Answer alone. The next
designs are drawn by fresh readers given the problem, his words and today's screen. Another fresh
reader, and not the one drawing, checks each against his refusal before he sees it, so he is not
shown the same thing twice.

## The message before building

"Sessions make assumptions and while I usually agree with the recommendation I don't always
especially when it concerns what I see and how I use Shekel or the board" (Josh, ruling#7946). So
each choice that he or his wife will see or use reaches him before it is built, in one message a
card, sent when its fix is found and before its build tasks are filed (ruling#7953).

**Cross off the bad options first**, and add a good one the map missed: "A session should have been
able to eliminate the bad choices and either come back with good options or settled on just one
remaining." An option is bad when an example shows that it:

- leaves the money wrong: what Shekel says is owed, paid or left is not what the bank or the card
  will itself say; a payment is skipped or planned twice; money is counted twice or left out;
  something is recorded as spent or paid that never was;
- says something false, or calls something missing or late that is not;
- refuses, drops or changes something without saying so;
- loses what someone typed or ticked, or turns off what he turned on;
- does more than the press or the edit asked for, or less;
- shows a button or a box that would do nothing;
- asks him what Shekel already knows, or asks the same thing twice;
- changes what Shekel already said of a past day;
- leaves no record he can look back at of money he moved;
- goes against a ruling of his that answered this very question.

No option is bad because it takes more presses, more reading or more work to build, because the case
is rare, because the session likes another better, or because what he said of another question
points the other way: those are reasons to recommend. One you are not sure is bad stays.

**The message has two parts**, and he is shown nothing that was crossed off:

- **Questions**, in item 7's shape: each choice with two or more good options left, and each fact
  that Shekel and his records do not hold and without which no option is right.
- **"Unless you say otherwise"**: one plain line for each choice with one good option left, saying
  what will happen, with no options and no reasons.

Wording and how the code is built are in neither. A card with nothing for either part sends none.

**The card waits for the answers to its questions** (item 8), **and never for a line**: a message of
lines alone is sent, and the build goes on. It alerts his phone once all the same (a
PushNotification saying that nothing waits on him), so that he can put a line right before much is
built on it (ruling#7956). A line he says is wrong is settled by his words, filed as a ruling, and
what was built on it is built again before the card lands. A choice met once the build is under way
goes to him the same way, before the piece that rests on it. Each line is a decision of yours, so it
is recorded by item 6 as well: the board's list of decisions is no substitute for the message, since
he reads that after the work is done.

## Asking (the four kinds only)

7. **The shape.** After the alert CLAUDE.md requires, a question that needs background is plain
   prose, the turn's last message. Each decision opens with its question in one plain sentence
   ending in "?" and names its kind; then the screen it is met on, by its own name, and an example
   with amounts, each identifier defined; then lettered options, each one he could sensibly pick and
   what it would do in that example, the recommended one first with its reason. Cut shorter than
   that, he was "not really sure what the questions are asking" (ruling#7951). The ask ends asking
   for a letter per question ("1A 2A"). A short single question whose options need no background (a
   go-ahead, a fact) may be an AskUserQuestion instead, standing alone: he may never see the text
   before it.
8. **Held by its step.** The lane holding the step asks it live, and files his answer as a ruling,
   his words word for word (`quill file ruling --owner step#N`). A lane that stops before he answers
   files the question owning its step and blocks the step on it (`quill file question --owner
   step#N`, then `quill block step#N --by question#Q`), so no lane builds on a guess, and goes on
   with what does not rest on the answer. His answer to a filed question is filed from it (`quill
   file ruling --from-question question#Q --answer-file TEXT`): the question becomes the ruling,
   which lifts the block, where a ruling filed fresh leaves the step blocked. When every task left
   waits on the answer, the lane waits for it where it is; one to be closed before it comes posts
   its stop's note, then releases the claim (`quill release step#N`), so the board says what the
   card waits on. Never a question no step holds.
