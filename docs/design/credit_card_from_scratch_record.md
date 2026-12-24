# The credit card from scratch: the record of its design loop

Sections 4-8 of `credit_card_from_scratch.md`, moved here verbatim as that document passed 1,000
lines (ruling#3544): what the design deletes, what it costs and in what order, the forks in the
order they were asked, what was measured on production, and what the neutral adversarial reviews
refuted. Sections 6-8 came with step#1033 and sections 4 and 5 with step#6229. They keep their
numbers, so "section 4" and "section 8" in either document name sections here, and a section number
below 4 (3.5) names the design's. Section 9 followed out of the design's 3.10 when step#1038's merge
of `dev` took it past 1,000 lines again.

## 4. What this deletes

*Corrected 2026-12-22 to what step#1034 deleted. The first text also retired the Credit press, its
events and its badge, which stay (ruling#2888).*

- **Modules**: `credit_workflow.py` and `entry_credit_workflow.py` whole, `utils/entry_partition.py`
  and `statement_match/_caveat.py`, and each arm elsewhere that read the old shape,
  `credit_entry_sum` and `movement_cash_leg`'s zero for a flagged purchase among them.
- **Columns**, with their keys, checks and indexes: `TransactionEntry.is_credit` (and
  `ck_transaction_entries_card_purchase_clears_nowhere`), `TransactionEntry.credit_payback_id` and
  `Transaction.credit_payback_for_id` (and `uq_transactions_credit_payback_unique` and
  `idx_transactions_credit_payback`). The form field `is_credit` stays as the CC tick's name on the
  page.
- **`ck_transactions_one_pricing_link`** becomes `template_id` NOT NULL, since every row names a
  definition. `due_date` is NOT NULL with it, so `ck_transactions_template_row_needs_due_date` and
  `ck_transactions_carry_names_a_definition` go too.
- **Credit as a stored status**: it is out of `ref.statuses` (ruling#5810). The word is drawn where
  a Paid row's payment is on a card (`status_seam.settled_on_a_card`), so the press, its undo, the
  badge and the `EVT_CREDIT_*` events stay.
- **The "Credit Card: Payback" category**, where nothing uses it, and from a new sign-up's.
- **`fk_transaction_entries_parent_account`**, the composite key, went earlier, with the
  movement-on-card doors (`CC-5`); a plain parent key remains.
- **Never built**: the 2026-07-19 plan's `charged_from_account_id`, `card_charge_for_id`,
  `is_card_tender`, `system_origin_id`, `ref.transaction_origins`, the ghost-row derivation, the
  card-side aggregate row and its 2x2 sync matrix, `_revolving.py` and the REVOLVING kind.

**Rulings and steps this re-opens, named**: R-CC1 and R-CC9 (re-opened by R-CC15 on 2026-09-18);
R-CC5 and R-CC6 (3.10), and then R-CC17, R-CC20 and R-CC21, which replaced them (3.10's correction);
R-CC7 (the rename becomes a delete, 3.2); the step `CC0a`'s REVOLVING kind (3.1), `CC1a`/`CC1b`
(dissolved by R-CC14), `CC2b`'s wait (it becomes CC-3i behind `recurrence:R16-d`, 3.6),
`CC3a`-`CC3c`'s shapes (3.2), `CC4c`/`CC4d`'s sync-maintained row and typed FK (3.6), `CC5a`'s
`system_origin_id` (3.7); `X-bi-6`'s NO ACTION restore clause (3.2). R-CC2, R-CC8, R-CC10, R-CC11,
R-CC12 and R-CC13 (the per-leaf trace standard) stand; R-CC3 stands as AMENDED by R-CC18 (3.5) with
its finance-charge clause deferred by R-CC19 (3.6), and R-CC4 as amended by 3.7's rulings.

## 5. What it costs, and the order (the re-minted leaves)

Every step additive-first, each commit green and revertable; money movers own their PR. Waits on the
balance chain are REAL ones only (the trace's standard, `HANDOFF-credit-card-trace-2026-09-18.md`).
Ranks are the board's and are quoted nowhere here; the `waits on` column is the dependency graph the
cards' blocked-by links hold.

| leaf | what | waits on |
|---|---|---|
| CC-1 | `has_revolving_credit` + the type CHECK + `is_revolving`; seed + migration; the liability band reads the fold forward (3.1) | none |
| CC-2 | `credit_card_params` + migration + the setup flow (3.4's table, C13-c's key; schema with percent -> fraction) | CC-1 |
| CC-3 | `card_statement.py` pure (cycle, sequence, due date, minimum, grace) + the card APR loader and write route on `rate_history` (3.4) | CC-2 |
| CC-3i | the interest one cycle is charged, walked day by day over the card's own balance, `APR / 365` a day (3.6; step#1246) | `recurrence:R16-d` (shipped; it kept its O6 rank, R-CC19), CC-3 |
| CC-4 | the paycheck's plan items across "checking and its cards" (R-CC16): ONE predicate -- the owner's default grid account plus its active revolving accounts -- read by the grid, the dashboard's upcoming bills, the spending report and the calendar; the composed subtotal and its `elsewhere` term on the reconciliation row; the balance line any member of the set; the account on create; the chip per CELL (3.3), taken off since (ruling#6211) | CC-1 (`is_revolving` defines the set); nothing on the balance chain |
| CC-5 | the movement-on-card doors: settle-with-tender (the door takes the movement's day, default the act's day, basis `entered`, refused on or before the card's opening) and the card purchase entry; the parent-account key re-cut to a plain FK; every reader in 3.2's census re-pointed onto the movement's account, the entry reduction gaining its account-keyed arm BESIDE the flag's (`_amounts.py`, `_cash_leg.py`: the balance and bank-import lanes' files, coordinated at build); the ownership gate against the ROW's owner; the movement chip (3.2), taken off since (ruling#6211). The flag itself survives to CC-7 | `X-bi-4`, with BOTH halves of the fork ruled on its entry: the key relaxed AND the fold's movement predicate `TransactionEntry.account_id` |
| CC-6 | the payment (R-CC18 as amended by R-CC22): `card_payment_settings` with the four modes and a unique key over the card; the transfer setup flow, seated under R7f once ruled (else this leaf's loop rules the seat); the CARD amount rule pricing at the end of the day before the row's day less what is not yet inside that balance, floor zero, with its injected deriver; a mode switch as a recurrence rewrite plus regeneration; the typed-over row as the partial payment; the placed one-off as an extra payment; the payable on checking's grid; the underpayment notice (3.5). Owns **N-311** | CC-3, CC-5 |
| CC-7 | the cutover of the cheat (3.10 as corrected; ruling#5552, ruling#5572, ruling#5573): every old Credit row and every purchase ticked CC goes on the card by a total rule, every CC Payback row is deleted, and the real card payments become transfers matched to both statements; then the old shape's code, columns and stored status go (section 4; ruling#5810, ruling#5811). Refuses to install until the card exists. Graded on a same-day production dump by the release kit. **MOVES MONEY on checking's past days, by the difference between the paybacks and the real payments.** Its findings are the ones step#1034 owns | CC-5, CC-6 |
| CC-7o | the RELEASE runbook (step#1243; ruling#5572, ruling#5573): before the release the card is added with its books opening 2026-03-27 and its 2026 file imported; after it, once production holds step#5197, a fresh file, the suggested matches on the card's Reconcile page, the balance the file states, a tick for what is left, then the card's statement review, checking's own rows changed and matched before any line is added, and last the card's terms and its cash back at the opening; no payment to set up, since adding the card makes it | CC-7, CC-9, `X-hf`, step#5197 |
| CC-8 | the finance-charge definition and its rule (3.6); `template_id` is the pricing link R-IY names, so no fourth FK. Closes **N-264** | CC-3i, CC-6 |
| CC-9 | rewards accrual and redemptions (3.7); no `system_origin_id` | CC-6 (ruled the tail by the 2026-09-15 order) |
| CC-10 | the refusals (3.8) at both transfer doors; the `revolving` filter | CC-1 |
| CC-11 | the card cockpit and the grid affordances through the design loop (3.9) | CC-6 |
| BI | the card's statements (3.11), bank_import's step `X-hf` (step#1242): the Capital One OFX adapter; card lines disposed under `X-gl`'s verbs; the two `statement_match` readers of 3.2 | CC-5, `X-gl` |

When each leaf may start is the board's answer.

**What the re-mint retires and re-homes** (the 2026-07-19 leaves as `steps.md` held them at
`cd242edc`):

| old leaf | becomes |
|---|---|
| `CC0a` (the flag + the REVOLVING kind + a classifier branch) | CC-1, without the kind (3.1) |
| `CC1c` (the liability band) | CC-1 (3.1: the one seam surface) |
| `CC0b` (params, inert), `CC0c` (the setup flow + a REVOLVING redirect) | CC-2, without the redirect |
| `CC2a` (the pure cycle), `CC2c` (APR on `rate_history`) | CC-3 |
| `CC2b` (the finance charge over APR segments) | CC-3i, behind `recurrence:R16-d` (R-CC19) |
| `CC3a`, `CC3b`, `CC3c` | CC-5 (the doors; the flag deleted, not renamed: R-CC7 re-opened), CC-7 (the cutover), CC-7o (the runbook) |
| `CC3d` | CC-10 |
| `CC4a`, `CC4b` | CC-6 |
| `CC4c` | CC-6 (the notice) and CC-8 (the finance-charge definition; no sync-maintained row) |
| `CC4d` (a typed FK for the charge; closed **N-264**) | DISSOLVED: `template_id` on a card-owned definition is the link R-IY names; **N-264** moves to CC-8 |
| `CC5a` (with `system_origin_id`), `CC5b` | CC-9 |
| (none) | CC-4, CC-11, BI are new |

Ledger rows re-homed: **N-350** (`CC3c` -> CC-7), **N-337** (`CC3b` -> CC-7), **N-311** (`CC4b` ->
CC-6), **N-264** (`CC4c` -> CC-8), **N-351** credit_card (`CC3b`/`CC3c` -> CC-7), **CC-352** (`CC3b`
-> CC-7). Other-arc waits re-pointed: the O2 outcome row lists the new leaves; `bank_import:X-gg`
waits on CC-5 (the entry shape) instead of `CC3c`; `balance:X-au-l`'s wait on `CC4d` DROPS, because
the finance charge carries `template_id` from birth and `amount_source_id` needs no card link to
go -- RULED DROPPED by the developer 2026-09-18 (AskUserQuestion in the coordinator session).
Registry edits the re-mint owed beyond the card rows: `recurrence:R16-d`'s sentence gains the
`DAILY_ACTUAL_365` member (never added: 3.6); `X-bi-4`'s README entry spells BOTH halves of the fork
(the key relaxed AND the fold's movement predicate `TransactionEntry.account_id`, which
`_events.py:750` reads as the parent's today) and its `steps.md` sentence if that changes;
`X-bi-6`'s entry loses its "restore NO ACTION" clause (3.2); `R-CC3` is recorded as amended by
`R-CC18` with its finance-charge clause deferred by `R-CC19`; `R-CC17` as amended by `R-CC20` and
`R-CC21` (all three replaced since, 3.10); `R-CC18` as amended by `R-CC22`.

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

## 9. The cutover's fork as ruled in September, which none of the code follows

The rest of the design's 3.10, moved here verbatim. ruling#5552, ruling#5572 and ruling#5573
replaced it before it was built (3.10 says what was); "the record's section 7" is section 7 above.

**Measured on production 2026-09-18** (the record's section 7): no Credit Card account exists; 19
rows carry the `Credit` status, of which 16 have a PAID payback (`$4,629.16` -- the card was paid
back, the source is frozen at Credit) and 3 have a PROJECTED payback (`$970.00`); 20 card-tender
entries (`$2,372.75`) in 12 envelopes, ALL Paid on the purchases basis, every one with a PAID
payback (`$2,315.63`; envelopes 2275 and 2276 differ from their purchases by +`$1.28` and `-$58.40`,
the other ten are equal); 30 journal legs stand on the paid paybacks.

Three shapes for the history:

| | (a) the payback WAS the movement (recommended for every frozen pair) | (b) freeze: `Credit` and `is_credit` retire as terminal vocabulary on the old rows (R-CC5 as ruled) | (c) open the card's books back at 2026-05-03 and reconcile its whole history through its statements |
|---|---|---|---|
| a frozen transaction-level pair (2773: Credit `$1,958.87` + Paid payback `$1,958.87`) | the source becomes a settled row whose covering movement is the payback's cash on CHECKING on the payback's own settle day; the payback row is deleted. Checking's CASH fold: byte-identical (same figure, same day). The BUDGET clock moves: the `$1,958.87` leaves the payback's period (P+1, category "CC Payback") and lands in the source's (P, Family) -- a correction of history, stated and graded per period. Lost: that it went via the card (the card's pre-books history, which no account holds) | untouched; the `Credit` status survives as `credit: {credit}` terminal with the R-HA obligation | the source becomes a card movement dated by rule; the payback becomes the checking leg of a payment transfer; the real ACH payments on the SECU export (9 lines, `-$7,412.94` through 07-17) match those legs as a group with named residuals |
| a frozen entry-level pair (2276: purchases `$181.58` + payback `$123.18`) | as first drafted: the two card entries deleted and one line of the payback's figure written; AS RULED (the envelope clause below): the lines are KEPT and settled on the payback's day, and where the payback disagrees with the lines a correction line of the difference is written. Checking's cash fold: byte-identical either way. The envelope's recorded spend moves from `$505.91` to `$447.51` (2276) and by +`$1.28` (2275); ten envelopes are unchanged | untouched; `is_credit` survives on 20 rows with no writer, and `movement_cash_leg`'s zero arm survives for them | the two entries become card movements; as left |
| the 3 live pairs (`$970.00`) | see the recommendation | the paybacks deleted, the sources freeze | the sources become card movements after the books open |
| the posted ledger | the paybacks' posted legs (30 on the pre-3d census; X-bi-3d's resync re-posts a Paid row's cash from its movement, so the count and the linking column at CC-7 are the resync's) are REVERSED before the delete (the reverse-before-delete discipline; `journal_entries.transaction_id` is `SET NULL` on delete, `journal_entry.py:247-252`, and an orphaned leg is counted as RESIDUE by the walk, `account_posting_service/_walk.py:529-532`); the deploy resync (`scripts/init_database.py:238`) then re-derives the surviving rows' postings under the source's category | unchanged | rebuilt by the operator act |
| fences left standing | none: `Credit`, `is_credit`, `credit_payback_for_id`, `credit_workflow.py`, `entry_credit_workflow.py`, `uq_transactions_credit_payback_unique` all go | the terminal status, the flag, the zero arm, the "destroy-but-not-correct" asymmetry R-CC5 names | none |
| what the owner does | reads ONE statement balance for the opening, then converts three rows at the new door | nothing | reads the May statement balance; imports four months of card statements; answers ~40 lines and 9 payments in the inbox (X-bk's shape, for the card) |

**Recommendation: (a) for every FROZEN pair, by a total rule in the cutover migration (R-BAL40's
class: every column of the movement is a function of the payback's stored facts), graded on
checking's CASH fold by equality AND on the budget clock by a stated per-period diff. The three LIVE
pairs are the OWNER's act at the new door, not the migration's**, because no card ACCOUNT exists
when the migration runs (R-BAL40 amends R-HJ to permit a cutover writing movements by a total rule;
what it cannot do is write one on an account that is not there) and R-CC6's "deploy never bricks"
forbids a migration that refuses: the migration retires the mark/unmark doors and the `Credit`
transition (the status becomes unreachable), converts the frozen pairs, and leaves the three live
rows standing until the owner (1) creates his card through the account door with its books opened on
the day BEFORE the oldest of the three rows' dated days -- 2026-08-27 is row 2859's period start (it
has no due date), 2731 is due 09-07, 2881 is due 09-10, so the books open on or before 2026-08-26 at
the balance the August statement states; the boundary trigger reads `settled_on` strictly after
`opened_on` (`_base.py:135`), so the refusal is against the DATED day, never the period -- and (2)
presses "charge to card" on each: the ONE door of 3.2, which settles the row with its movement on
the card dated by that rule (basis `entered`) and deletes its payback. The derived payment (3.5)
then carries the `$970` to checking on the real due date, and the first cycle on the feed reconciles
every purchase he did NOT type. Three rows under a retired status for the days between the deploy
and his act is the honest state; `Credit`'s enum value is deleted by a later leaf once no row
carries it. (Under `R-CC21` no row carries it after the migration, so CC-7 deletes the value in the
same leaf: the "later leaf" was for live rows the prerequisite leaves none of.)

This RE-OPENS **R-CC5** (freeze history; Credit as terminal vocabulary -- option (b), rejected:
three fences for twenty rows forever) and **R-CC6** (the migration creates a `$0` card inline --
rejected: an app-computed opening on a card whose real balance is known is a plug, and the owner's
act through the door is R-HJ's shape). (c) for the whole history stays available to the developer
later, since the opening can be restated backward through the door X-f3c-2b-2a shipped.

**RULED 2026-09-18 (developer): (a), `credit_card:R-CC17`.** The option text as picked:

> "Frozen pairs (16 + 12 envelopes) convert by a total rule in the cutover migration: the source row
> settles with one covering movement on checking on the payback's settle day, the payback row is
> deleted after its ledger legs are reversed; checking's cash fold is graded byte-identical and the
> budget-clock diff is stated per period. The mark/unmark doors and the Credit transition are
> retired in the same migration. The 3 live rows wait for your act: create the card with books
> opened on or before 2026-08-26 at the August statement's balance, then 'charge to card' each; the
> Credit enum value is deleted by a later leaf once no row carries it. Re-opens R-CC5 and R-CC6."

**AMENDED 2026-09-18 (developer, the same day), twice, after the second neutral review.** What it
refuted in the text as ruled: (1) the sentence "the source row settles with one covering movement on
checking" cannot run for the 12 ENVELOPES, which are Paid on the `purchases` basis and carry no
covering movement by the seam's own rule (`_covering.py:456-463`; `_record.py:71-80` refuses a
purchases settlement with a figure), and the first draft's table deleted 20 itemised lines
(`description` and `purchased_on`, `transaction_entry.py:321-324`) that the ruling never mentioned;
(2) "books opened on or before 2026-08-26 at the August statement's balance" pairs a day with
another day's figure, which `R-HG` forbids (the opening IS the closing balance for its own day,
`_base.py:127-137` strict), and leaves STRADDLERS -- frozen pairs charged inside the opening figure
whose payback settled after the opening day -- whose payback the conversion books on checking and
the card's fold never sees; (3) "basis `entered`" was invented (the total rule copies the payback's
own `settled_day_basis_id`); (4) "retired in the same migration" reads as the same LEAF (a door is a
route). Measured for it (the record's section 7, part 4): an opening on any day Aug 20-26 has two
straddlers, `$148.15`; Jul 31-Aug 4 none; Sep 11 or later none, but the three live rows inside the
opening; and 0 of 28 paid paybacks carry a clearing link or a `statement_match_members` row, so
nothing of that kind is lost to a delete's CASCADE today (`statement_match.py:281-285`). That census
ran at alembic `d2e9f4a17c63`, BEFORE release #405 put X-bi-3d live the same afternoon
(`ad573b07bede`): since then every Paid payback carries a covering movement (which a delete of the
payback also CASCADEs, `fk_transaction_entries_parent_account`), so the total rule copies the day,
the figure, both bases and the clearing link from the payback's MOVEMENT before the delete,
re-points any match member to the source, and CC-7 re-runs the census on the post-3d shape rather
than quoting this one.

The ENVELOPE clause, `credit_card:R-CC20`, the option text as picked:

> "Keep every card purchase line as the envelope's own purchase, settled on its payback's paid day
> with the payback's own day-basis; delete the payback row. Where the payback's figure differs from
> the lines' sum, the cutover adds one correction line in that envelope on the same day for the
> difference, described 'card cutover: paid $X more than itemised' when positive (2275, +`$1.28`, a
> purchase) or 'card cutover: $X itemised but never paid back' when negative (2276, `-$58.40`, which
> the app shows as a refund against the envelope), so checking's balance is byte-identical and each
> envelope's spend equals its cash. I can edit or delete a correction line later. Amends R-CC17 with
> its envelope clause."

A negative line is a REFUND under `R-II` (`transaction_entry.py:155-185`), which is what its
description says it is not, so the description carries the fact. Rejected: booking the lines at
`$181.58` on 06-23 (the Paid payback's `$123.18` is what left checking, `R-FM`); a migration that
REFUSES on the two disagreeing envelopes (it blocks the deploy); a post-deploy hand fix (its only
path runs through the doors this leaf retires); collapsing each envelope's lines into one line of
the payback's figure (offered; loses what was bought and when).

The OPERATOR step, `credit_card:R-CC21`, the option text as picked:

> "The cutover is a coordinated release with one prerequisite act of mine: I pay the card in full,
> mark every payback paid, and make no new card charges until the card exists in the app. The books
> then open on the day of that payment at the card's balance at the end of it, verbatim (zero plus
> any same-day charges). By construction no pair straddles and no charge is pre-books, so the
> migration's one rule converts every pair and the door records only what comes after. A pair still
> live at the release is reported, its payback deleted and its bill settled at `$0.00` on checking
> with its cash inside the card's opening (the bill leaves that period's budget, stated per period).
> Amends R-CC17's operator step."

The two classes the first text had to represent -- a charge inside the opening with its payment
outside it, and a live charge inside the opening -- are made EMPTY by the prerequisite rather than
represented, which is the doctrine's own shape (a fence made structurally unnecessary); the `$0.00`
settle is the one the seam already writes with no movement (`_covering.py:434-436`). The first
derived payment after any opening pays the card's WHOLE balance then (3.5), cash the cheat never
scheduled on the grid; under this rule it is near zero. Rejected: opening at the statement close
before the live charges and re-filing each straddler's payback as a transfer into the card (no door
writes "a settled bill with no movement" -- X-bi-3d made every settled row carry one -- so the act
would have to be designed first); opening on or after the last frozen payback with the live bills
settled at `$0.00` (the bills leave the budget clock for no reason the prerequisite does not
remove); the ruled text corrected to one day with the opening restated at the first reconcile (a
figure the app computed, `R-GX`'s plug). **The X-bi-7d window (`credit_card:CC-352`)**: `X-bi-7d`
makes both SET NULL link keys RESTRICT, `fk_transactions_credit_payback_for`
(`transaction.py:464-468`) among them, so until CC-7 deletes the payback rows a bulk delete of a
`Credit` parent that today SET-NULL-orphans its payback is refused by the database; ruled 2026-09-18
as a ledger row owned by the cutover leaf, no interim code (minted that day, on dev with #406, owner
`CC3b` until the re-mint re-homes it).
