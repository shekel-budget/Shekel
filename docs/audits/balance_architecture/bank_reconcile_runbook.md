# Record: the bank reconcile (Checking against SECU)

**PERFORMED on production 2026-11-04, 21:52 to 22:06 EST.** This file was the runbook of plan step
**balance:X-bk-2** (step#1192). The work it carried is done, so it now holds only what was done
and how it was graded.

**The harness it ran is deleted** (task#6443, 2026-12-23): six files,
`tests/manual/reconcile_*.py`. They were written for this one reconcile. Their check had stopped
before grading anything three times since (finding#4175): twice on a setting the app had come to
require, and once on a change to the scripts it ran beside. Nothing was left for it to grade.
Their last version, and the blocks, stop rules and on-screen directions this file used to carry,
are at commit `36f95dfd0`:

```bash
git show 36f95dfd0:docs/audits/balance_architecture/bank_reconcile_runbook.md
git show 36f95dfd0:tests/manual/reconcile_rehearsal.py
```

Read them there as evidence, never as instructions: they do not run on today's app. Two of the
scripts they used are kept: the part of `tests/manual/door_rehearsal.py` that reads a page's own
forms, and `tests/manual/measure_bank_disagreements.py`, which lists the days an account and its
bank disagree.

## What it was

Checking's books (account 1) disagreed with SECU's own record on some days of the books span. The
owner reconciled them by clicking through the app (ruling **R-BAL196**), never by a script writing
money rows. The acts were derived from the disagreement list and the two banks' exports, on these
rulings:

* **ruling#2359**: a Checking row on neither SECU's nor Capital One's export never moved, so it
  was cancelled, or deleted where it was a line inside an envelope.
* **ruling#2426**: a row a Capital One charge could be was kept as card spending.
* **ruling#2439** and **ruling#2892**: a line under a closed envelope came off by reopening the
  envelope, deleting the line, closing it again and typing back the day it closed on.
* **ruling#2895**: the owner confirmed each removal on 2026-11-04.
* **ruling#2343**: a day apart by card items was named and left for **step#2348**.
* **ruling#2433**: one match was held back for **step#2436**, because it moves a payment onto the
  day Van Loan's books open.

**Every figure is outside git** (ruling R-BAL249): the performance sheet, the two dumps and every
output are in the handoff folder `balance-2026-11-04/xbk2/`.

## The performance

By the owner through the app, from the sheet of the rehearsal stamped `2026-11-04_212658`, with
production at `fc9dcfba7` and the harness at `fbaa90a25`: 18 acts, being the import (import 14), 1
match (transfer 328), 9 cancels and 7 deletes. A rehearsal on the dump of 2026-10-30 had 23 acts;
the owner's reconcile of 2026-10-31 had already answered its 5 timing pairs.

## How it was graded

* **Before**: the same acts were rehearsed that day on a copy of production's dump, through the
  deployed revision's own pages.
* **After**: a dump taken after the last act was compared with the rehearsed copy. The deployed
  code was the code rehearsed, the check's output and the disagreement list were as rehearsed, and
  the balance file was byte-identical.
* **The result**: of Checking's 220 books days, those disagreeing went from 40 to 30, each of the
  30 apart by exactly the card items (step#2348) and the held-back act (step#2436) on it.
* **Whether the check could fail**: on the blocks' two end-to-end runs of 2026-10-31, an
  envelope's day typed a day early failed it on that envelope alone, and a cancelled row put back
  to Paid failed it on that cancel and on Checking's balances.

## What it left, since

The held-back match is on production (step#2436). The card items are step#2348's, whose own done
test is the disagreement list.
