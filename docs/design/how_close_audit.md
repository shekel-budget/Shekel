# How Close It Came Audit

What Shekel told its owner about how close an earlier balance came before step#7101, what the
drawings were made to answer, and what he chose. Status: built 2026-12-31. The decisions on what is
kept and how it is compared are on the card (`quill show step#7101`); this document is about the
screen alone. No figure of his is in it.

## The question

For one finished paycheck: what did Shekel show for it three months before, what did it come to, and
what made the difference? And, once he had seen the drawings: how did what it showed change as the
paycheck came nearer? It is asked after a paycheck ends, when there is nothing left to do about it,
so it is a look back and never a warning.

## What answered it before

Nothing did. A balance shown for a later paycheck was gone at the next edit until step#7101's
tables, so no screen could hold one up against what came. Four surfaces stand near it:

| Surface | What it shows | Why it is not the answer | Verdict |
| ------- | ------------- | ------------------------ | ------- |
| Dashboard, projected end balances | Six months ahead, from today's plan | Nothing past, and nothing it said before | Keep |
| Budget, a finished paycheck's Projected End Balance | What it came to, from today's records | The one figure of the three it has; a natural way in | Keep |
| Budget, Period timing and Book vs bank | Why a paycheck's balance moved by more than its rows | Explains the paycheck's own arithmetic, not an earlier plan | Keep |
| Spending, Estimate Surprises | Closed plans that came to another figure, by month | Against each plan as last edited, so one dropped, or changed before it was paid, is no surprise | Keep |

None of the four changes what it says.

## One question a part

1. **How far off was it?** The difference, the largest figure, with "higher" or "lower" in words.
2. **Between what and what?** What was shown, on which day and how long before, and what it came to.
   Until the bank's files reach the paycheck's last day it says "so far".
3. **What made it?** The parts of the difference, which add up to it. A paycheck three months out
   had 49 on his records, most of them small, so a flat list hides the answer. Two ways to gather
   them were drawn: by reason (came early, no longer planned, added since, and so on), and the
   largest first with the small ones behind a press.
4. **Is it getting better?** One bar for each finished paycheck, how far off it came. Its answer is
   a shape, so it is a chart; it doubles as the way to another paycheck, as the Spending tab's does.

## What was drawn

One page with switches in his own browser, both themes, desktop and phone, from a copy of
production: the seven paychecks finished since September 30, compared with what the version live
that day showed.

- **Where:** a tab of its own in Analytics; the same, reached from a finished paycheck's balance on
  Budget too; the same, with a box on the Dashboard.
- **What made the difference:** by reason, or the largest first.
- **What is close:** a mark at one of three amounts, or none; and whether money that only came early
  or late counts against it.

Color is never the only signal: a part's sign, its side of the middle line and its bar say the same
thing, and neither side is green or red, since higher than shown is not good news and lower is not
bad: near is what is wanted.

## What he chose, and what was built

- **Where** (ruling#7896): a tab of its own in Analytics, How close, opened also by pressing a
  finished paycheck's end balance on Budget. The balance is a link where a forecast was written for
  that paycheck, and as it was everywhere else.
- **What is close** (ruling#7897, ruling#7898): within an amount, with money that came early or late
  by up to a number of days set aside; both are his settings, in Settings, General. What is still
  owed on a card counts as already spent.
- **What made the difference:** by reason, each line its total and its items behind a press, so the
  lines add up to the difference at the bottom.
- **How it changed as the paycheck came nearer** (his words, 2026-12-31): a line of the balance each
  forecast showed, over a level line of what it came to, and a slider under it with one stop for
  each point. The slider picks which forecast the difference, the Close? mark, the reasons and every
  bar are compared with. It starts three months before.

Four parts of it are not obvious from the page:

- **A payment to a card counts once, on the day it left checking**, whichever day the card's bank
  gives it. So for the day or two it is on its way, "Owed on Visa" counts it as paid before the
  card's own page does.
- **The line says no Close or Not close.** Close is judged with timing set aside, which needs every
  item of that forecast; a mark by the balance alone could disagree with the chip the slider sets.
- **The slider's handle stands under its point.** One pair of numbers in `how_close.css` places both
  (`--hc-line-left`, `--hc-line-right`), and `how_close_tab.js` reads them.
- **On a phone a bar has its words only where they fit**, by the one shown and every second or third
  from it. A close one keeps its tick.
