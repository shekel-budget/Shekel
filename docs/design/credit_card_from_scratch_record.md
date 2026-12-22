# The credit card from scratch: the record of its design loop

Sections 6-8 of `credit_card_from_scratch.md`, moved here verbatim when the merge of `dev` into
step#1033 took that document past 1,000 lines (ruling#3544): the forks in the order they were asked,
what was measured on production, and what the neutral adversarial reviews refuted. They keep their
numbers, so "section 7" and "section 8" in either document name sections here, and a section number
below 6 (3.5, section 4) names the design's.

## 6. The forks, in the order they were asked

1. **Q1** -- RULED B, `R-CC16` (3.3): the row's account IS the expectation.
2. **Q2** -- RULED (a), `R-CC17` (3.10): the payback was the movement; amended the same day by
   `R-CC20` (the envelope clause) and `R-CC21` (the operator step is a release with a prerequisite
   act, not a per-row door act).
3. **Q3** -- RULED (i), `R-CC18` (3.5): one recurring payment definition per card with a mode,
   priced from the fold; amends R-CC3; amended the same day by `R-CC22` (the row prices at the end
   of the day before its day less what is not yet inside that balance; a partial is the row's figure
   typed over).
4. **Q4** -- RULED, `R-CC19` (3.6): the card's interest waits its turn in O6. As asked on
   2026-09-18, in the order of that day: whether `recurrence:R16-d` -- then O6's third leaf, after
   `R16-c` -- is pulled UP the order so the card's finance charge can land, or the card's interest
   waits its turn. A RANK decision at the re-mint; the cost of pulling it up is R16-c first (the
   loan's past and future as one event stream, MOVES POSTED MONEY, own PR), the cost of waiting is a
   card whose grace-lost cycles carry no projected charge until O6 reaches it.
5. **Q5, Q6, Q7** -- the three amendments above, asked after the second neutral review measured the
   ruled texts against the code and the population (section 8).

Design elements stated rather than asked, each revisitable on objection: the flag not the kind
(3.1); the key re-cut and the movement-account predicate as what R-CC15 asks of X-bi-4 (3.2); the
set "checking and its cards" as one predicate read by every plan-item reader (3.3); the finance
charge and redemption as rows of card-owned definitions rather than sync-maintained rows with a
`system_origin_id` (3.6, 3.7); `card_payment_settings` as a settings row off the transfer template
rather than a mode on the params, with a unique key over the card (a card can hold a placed one-off
beside its recurring payment, and the mode is the recurring template's).

## 7. What was measured (production, read-only, 2026-09-18 07:20-09:40 EDT; alembic `9c1e4b7a2d3f`)

Accounts: 9, none of type Credit Card (Checking, HYSA inactive, Mortgage, Roth IRA, Traditional IRA,
401(k), Van Loan, Money Market, Home). `Credit`-status rows: 19 live, 0 soft-deleted, `$5,419.16`
stated on 17 (two are derived rows with no stored figure), due dates 2026-04-24.. 2026-09-10, 13
undated, 14 link-less; in 10 periods 2026-05-07..2026-09-10. Paybacks: 16 Paid with a Credit source
(`$4,629.16`), 12 Paid with a non-Credit source, i.e. entry-level (`$2,315.63`), 3 Projected with a
Credit source (`$970.00`: source 2859 undated in period 2026-08-27 with payback 2860 `$690.00` in
2026-09-10; source 2731 due 2026-09-07 with payback 2883 `$200.00` in 2026-09-24; source 2881 due
2026-09-10 with payback 2882 `$80.00` in 2026-09-24); paybacks settled 2026-05-14..2026-09-11; 30
journal legs stand on the paid paybacks. Entries: 92 non-card (`$6,928.21`), 20 card-tender
(`$2,372.75`, 2026-05-04..2026-09-07) in 12 envelopes, ALL Paid on the purchases basis
(`settled_amount` NULL, settled 2026-05-13..2026-09-07), all with a Paid payback; envelope 2275
purchases `$49.52` vs payback `$50.80`, 2276 `$181.58` vs `$123.18`, the other ten equal. Statement
imports: 1 (2026-01-02..2026-07-17). The census SQL is in the session's scratchpad
(`card_population.sql`, `card_population2.sql`, `card_population3.sql`), every statement a SELECT.

**Part 4, the same day after the second review (alembic `d2e9f4a17c63` by then: a release had
landed), `card_population4.sql`, read-only:** of the 28 Paid paybacks, 0 carry `reconciled_by_id`
and 0 have a `statement_match_members` row, so nothing a delete would CASCADE away exists today.
None of the 20 card-tender entries carries a `settled_on`. Envelope 2276's payback (`$123.18`)
equals exactly ONE of its two lines (`$123.18` on 05-31; the `$58.40` line of 05-30 was never paid
back through a payback row). Frozen pairs against a candidate opening day C (charge dated on or
before C -- an undated source dated at its period start -- with the payback settled after C): for
any C from 2026-07-31 through 08-04, ZERO straddle and every live row is after C; for any C from
08-20 through 08-26, TWO straddle, `$148.15` (2837 `$52.22` and 2839 `$95.93`, both undated in the
period starting 08-13, paid back 09-11); for C on or after 09-11, zero straddle but all three live
rows (`$970.00`: 2859 dated 08-27 by period, 2731 due 09-07, 2881 due 09-10) are on or before C. The
four frozen charges dated after 08-20 total `$510.18` (2856 `$108.11`, 2861 `$300.00`, entries 104
`$62.62` and 105 `$39.45`) and the six 09-11 paybacks `$658.33` (those four plus the two
straddlers).

## 8. What the neutral adversarial reviews refuted, and what changed

Reviewed 2026-09-18 by a fresh subagent, read-only, against dev `b1d083b2`. REFUTED: (1) "the fold
partitions movements by `account_id` and needs no card branch" -- the fold reads a movement on its
PARENT's account (`_events.py:750`) and X-bi-4's spec does not say otherwise; 3.2 now states the
movement-account predicate as what R-CC15 asks of X-bi-4, and CC-5 waits on it. (2) "a charged bill
clears on the CARD's statement line by line" -- today its covering movement is never a candidate and
the ROW is offered on checking at full value; 3.2 carries the readers census and the bank-side leaf
owns the matcher. (3) Option A's "the grid: unchanged" -- the cells (`page.py:311`) and the
subtotals (`_budget_legs`) would part; both A and B need the `elsewhere` term. (4) "graded by
checking's fold equality" -- true on the cash clock only; the budget clock and the posted ledger
move, and 3.10 now states and grades both. OVERSTATED: option B's cost ("the largest UI change the
app has had") -- the grid is already keyed by paycheck, the account is a one-line filter, the
keyboard model and popovers carry no account; the recommendation moved from A to B on that
measurement. MISSED and added: seven readers that assume a movement's account is its parent's; the
ownership gate at the tender door; the deleted paybacks' journal legs; the boundary trigger reading
`settled_on` strictly, so the opening is dated against the oldest DATED day; R16-d's single-balance
signature consumed per segment; R-CC5, R-CC6, R-CC7 and CC4d named as re-opened; X-bi-6's NO ACTION
restore made moot rather than "a clause"; R-CC14/R-CC15 cited as PR #399's.

**The second review (2026-09-18, after the four rulings, by a fresh read-only subagent against dev
`1431c44a`, then a second one over the three amendment drafts), graded the four option texts that
had become rulings hardest.** REFUTED in them: (1) R-CC16's supporting claim that
`is_cash_flow_account` gates out loans and investments -- it is only "not amortizing"
(`account_resolver.py:90-91`) and admits the IRAs and the savings accounts, so 3.3 names a predicate
of its own; (2) "the fold is untouched" under R-CC16 once section 4 deletes `is_credit` -- the entry
reduction (`_amounts.py:509-518`) and four `_cash_leg.py` sites use the flag as the proxy for "money
not on this account", and without a re-key an unposted card swipe floors checking's reservation, the
double count 3.3 exists to prevent; (3) R-CC17's sentence for the 12 envelopes (a purchases-basis
row carries no covering movement) and its operator step (a day paired with another day's figure,
`R-HG`; straddlers; an invented `entered` basis); (4) R-CC18's subtraction clause in
`every_paycheck` mode (a double count; an `$800` paycheck; a self-including fold; a late-paid row
paid twice). OVERSTATED: the X-bi-4 README entry, which records the KEY half of 3.2's fork and not
the fold-predicate half; R-HJ cited for a reason it does not give (the live rows cannot convert in
the migration because no card account exists then, `R-BAL40` permitting the total rule); X-cd's
direction (it KEEPS the typed-figure bound); `is_payroll_deduction_funded` as "type metadata" (an
enum tuple whose comment asks for a schema flag; `:137`, not `:152`); "2 of X-bi-6's 20" (3). MISSED
and added: the three other one-account plan-item readers (the dashboard's bills, the spending
report, the calendar); the chip is per cell, not per row; the balance-line override outside the set;
the companion's swipe under an ownership gate on the caller; seven more `is_credit` readers and the
RETAINED-conflict arm of the maintain pass; the `statement_match_members` CASCADE on a deleted
payback (0 today); the `has_parameters` CHECK reading; CC-4's wait on CC-1; CC-7's graders; the
ledger owners and cross-arc waits the re-mint re-points; "C7 shape" and "C-19 lock shape" as
undefined identifiers; every rank in 2.1 stale (now quoted nowhere); the SimpleFIN card claim as an
external property the tree does not assert; the first derived payment after the opening paying the
card's whole balance. What the drafts of the three amendments lost to the second grader before the
developer saw them: a REFUSING migration (blocks the deploy); "the budget clock unchanged" (the
twelve payback rows leave the next period in every option); an opening "less the straddlers" (the
plug `R-HG` forbids, over a set undated rows cannot define); a deleted plan row as the only way to
hold a live charge inside the opening; a partial rule with an `$800` path and a late-paid double
pay; and worked figures that did not reproduce from the census (four post-Aug-20 charges, not six).
The population was re-measured for it (section 7, part 4).

**A third review, over this document as folded (the same day, before it was handed to the
coordinator), refuted and the fold corrected**: the `is_credit` deletion claimed by three leaves,
which at CC-5 would have moved the 12 Paid envelopes' cash legs on checking by up to `$2,372.75` on
a leaf not marked a money mover and destroyed the fact the envelope clause reads (the flag and its
arm now go at CC-7); the rewards formula, which read `-$5.00` after a partial redemption (one walk
over the whole history now); the CC-352 key (`fk_transactions_credit_payback_for`, not
`template_id`); the part-4 census quoted as post-3d when it ran before release #405 (CC-7 re-runs
it); the door's day rule stated in a leaf and not in 3.2; the `Credit` status value with no owner;
`off_statement_sum` and `_walk.py` mis-cited; two stale ranks; a `starts` column restated against
rule 16; R-CC13 missing from section 4; and the flag census conflating the STATUS predicate with the
FLAG. What it confirmed: all seven ruling texts verbatim against their sources, every figure of
section 7 reproducing from the census, every worked example's arithmetic, and every citation added
by the fold resolving on `cd242edc`.
