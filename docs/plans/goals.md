# Goals, and what goes before them

**What decides when a step is built** (ruling#5774, step#5781). Josh ranks his goals and says how
many sessions each may run at once. `quill next` works the order out from that and stores none of
it, so no session sets a step's turn. It hands out, in this order:

1. what is **Urgent**, and what it needs;
2. each card **an alert filed**, and what it needs;
3. each active goal in Josh's rank, up to its lane limit. In a goal the step that holds up the most
   goes first, and what a step needs goes ahead of it, whatever goal that is in.

**A place in a goal is a session open on this machine**, working or idle at its prompt. A card whose
session was closed fills none, and goes before every new step of its goal, while nothing it waits on
is open and it is not On hold. `lane`, the one word Josh starts a session with, does what
`quill next` answers (ruling#5775). Once a step has gone unsorted a week, one start is `/planner`'s
run, after what an alert filed and before the goals.

Josh may drag a row anywhere, and his place wins; what that row needs moves up with it
(ruling#6353). A step that decides again what he reopened comes first in its goal, before the rows
he placed, until he places one above it (step#5782). A step in the Backlog is handed out only when a
step above needs it, and one On hold never.

So a session filing a step says two things: the goal it serves, and what it waits on.

- **The goal:** `--goal G`, one of those `quill goals` lists, or `--backlog` when none would be kept
  from closing by it. A step split from another is in that step's goal, and a question stands where
  the step it is for does.
- **What it waits on:** `quill block step#N --by step#M`.

## Urgent

A session raises a step, `quill raise step#N --test TEST --why SENTENCE`, on one of four grounds and
no other. Josh's phone is told.

- `date`: a hard date. The model is the 2027 tax law, without which CI refuses every pull request
  from December 1 (ruling#2840).
- `hole`: a security hole reachable in production now (ruling#2841).
- `amount`: wrong money, on any screen, that Josh's or his wife's use reaches or will (CLAUDE.md
  rule 4, ruling#6783). Wrong money that only something the app offers and they have never done
  would reach is filed, not raised: it goes in Production correct.
- `josh`: his word that it is Urgent, given to the session in so many words and never inferred
  (ruling#6087).

The sentence says what goes wrong, and when. The board shows it beside the step.

Holding up other steps makes nothing Urgent (ruling#3303), and what an Urgent step needs is not
raised for it: it goes first already, once the need is recorded. Josh makes any step Urgent himself,
for any reason, and he alone takes one out.

## A card an alert filed

The weekly update, the image build, the image scan and the other checks each tell the plan what they
found, by `quill alert` or its door for CI, and the plan files a step for it in Upkeep. No session
files one by hand. It goes after what is Urgent and before every goal (ruling#3620, ruling#4014).
Among these cards the one holding up the most goes first, and of those holding up as many, the one
told first, so a teller with several things to tell sends the worst first. The session that claims
one sets its Effort.

## The two goals that never end

- **Production correct** takes a step when something production does or shows is wrong, or unsafe,
  today.
- **Upkeep** takes a step when a tool, a test or a package that Shekel is built, tested or released
  with is wrong, unsound or out of date today.

A new feature is in neither: it goes in the goal it serves, or in the Backlog. A tidier way to do
what is right already, or a fault that only a later change to the code could reach, is not filed at
all, a money calculation with a second home apart (CLAUDE.md rule 4). How a step is judged against a
goal's words is the planner's, `.claude/skills/planner/SKILL.md`, section 3.
