# The priority rubric

**One copy of how a new card's Priority is suggested.** A session filing a step at the top level or
a question suggests a Priority for it and gives one sentence of reason
(`quill file step|question ... --suggest PRIORITY --why SENTENCE`): High, Medium or Low. The card
holds no Priority until the developer sets one, on its row of the board's Plan, which shows the
suggestion, or on its page (ruling#2800, ruling#3224). The suggestion follows this rubric, which
step#2797's triage of the open board drafted and the developer's rulings on it left as it stands
here. No Priority says when `quill next` takes a step: his goals, his own places and what each step
holds up do (step#5781).

**Urgent is never suggested, and a session never sets it as a Priority** (ruling#5774). A session
raises a step as Urgent on one of the three tests below, or because the developer told it to
(`quill raise step#N --test date|hole|amount|josh --why SENTENCE`), and his phone is told. The
developer picks Urgent for any step, for any reason, in the same Priority box on the board as High,
Medium and Low (ruling#6087, ruling#6178). An Urgent step goes before every other, and he alone
takes it out, by Not urgent or by picking another Priority.

A step filed at the top level also names one of his goals, which `quill goals` lists, or the Backlog
(`--goal GOAL`, `--backlog`).

A leaf takes no suggestion, since the step it splits ranks it (ruling#3229), and a finding takes
none, since its owner step's Priority decides (ruling#3226). `check.takes_suggestion` is the code's
one spelling of which cards take one.

## The rubric

- **Urgent, raised:** `date`, a hard date (ruling#2840: the 2027 tax law, without which CI refuses
  every pull request from December 1); `hole`, a security hole reachable in production now
  (ruling#2841: the sign-in gate and the rate-limit fix); `amount`, a wrong amount the grid displays
  (ruling#2869); or `josh`, his word that it is Urgent, given to the session in so many words and
  never inferred (ruling#6087). A session raises no other wrong money (step#5779's decision, the
  last section below). What a raised step needs is not raised for it: `quill next` hands that out
  just ahead of it once the need is recorded (`quill block step#N --by step#M`).
- **High:** any other wrong money in production, even an error of cents that grows over the years
  (ruling#2804); security hardening that reaches production, ranked by its review's own rating where
  a review rated it, so a finding a review rated LOW is Medium at most (ruling#2803); every step of
  these goals, not only the next in each (ruling#2843): The flip, Credit card arc in production,
  Paycheck earnings lines, SimpleFIN daily feed, Week and nth-weekday cadences, and Loan event
  stream, but never Fences made unnecessary, whose steps rank on their own merits (ruling#2802); or
  a question blocking High work.
- **Medium:** a real improvement to production or to how work gets done, not pressing. Most of the
  Fences made unnecessary steps land here.
- **Low:** polish, speculative or cosmetic work, tool and process work with no effect on production,
  and rare races between two browser tabs.

On hold is never suggested: it pauses a step (ruling#1832), which is the developer's act alone.

## The reason

The reason is one plain sentence saying what goes wrong for the developer if the card is never
built, or, for a question, what waits on its answer (step#2798's spec). It shows on the card and its
side panel, not the board's row (ruling#3233), and it lasts only while the suggestion is pending:
quill keeps no copy (ruling#3236). GitHub caps its length, and `check.REASON_CAP` holds that cap.

## What the rulings changed in the draft

step#2797's draft made Urgent "money is wrong in his production now, a security hole is reachable in
his production now, or it blocks most other work". ruling#2842 keeps Urgent for hard dates and
reachable holes, so wrong money is not Urgent by those words alone, and ruling#2869 then made a
wrong amount the grid displays Urgent. ruling#3303 dropped "it blocks most other work": a card is
not Urgent because it blocks other cards, Urgent meaning it must be done now, and how many cards a
card holds up is shown apart from its Priority (step#3302). ruling#5774 then made Urgent an alarm,
on the three tests alone, so a wrong amount anywhere but the grid is High, where ruling#2869 had let
how reachable it is decide (step#5779's decision). ruling#6087 added the developer's own word, for
any reason, beside the three tests. The draft's High named "the next prerequisite" of a goal, an
outcome milestone then; ruling#2843 made it every step but the two card-interest steps, step#1246
and step#1247, which it left Low ("all 23, which is the 25 minus the two card-interest steps";
step#2797's comment of 2026-11-04). ruling#5819 ended that exception on 2026-12-22: both are High
with the rest of the credit card goal, ordered like it.
