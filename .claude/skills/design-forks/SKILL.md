---
name: design-forks
description: >
  Josh's standing brief for a design fork: test whether research settles it, decide it by the
  full option space and the most correct from-scratch design and record the decision on its card,
  and ask Josh only one of CLAUDE.md rule 8's four kinds, in one shape. Invoke at any design
  choice, before deciding or asking.
---

# A design fork

CLAUDE.md rule 8 says who decides: the lane holding the step, but for its four kinds of question.

0. **Can research settle it?** Before any question, hand a fresh subagent the problem and the
   code, never your options, and have it settle the fork. If it can, or the fork is none of rule
   8's four kinds, it is a decision: make it by items 1-5 and record it before the work that rests
   on it, a comment on the card headed "Decision" (`quill comment step#N --body-file TEXT`): the
   problem, the options, the choice, why, and any ruling of Josh's it departs from. Only a question
   of the four kinds that research cannot settle is asked, by items 6 and 7, carrying items 1-5.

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

## Asking (the four kinds only)

6. **One shape.** Plain prose, the turn's last message, after the alert CLAUDE.md requires. Each
   decision opens with its question in one plain sentence ending in "?" and names its kind; then
   two or three lines of background in terms of his own money and screens (each identifier defined,
   each screen by its own name); then lettered options, each a design he could sensibly pick, the
   recommended one first with its reason. The ask ends asking for a letter per question ("1A 2A").
7. **Held by its step.** The lane holding the step asks it live, and files his answer as a ruling,
   his words word for word (`quill file ruling --owner step#N`). A lane that stops before he answers
   files the question owning its step and blocks the step on it (`quill file question --owner
   step#N`, then `quill block step#N --by question#Q`), so no lane builds on a guess, and goes on
   with what does not rest on the answer. Never a question no step holds.
