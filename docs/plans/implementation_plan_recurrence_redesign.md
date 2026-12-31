# Implementation Plan: Recurrence Rule Redesign

**The argument for the two-axis recurrence model and the cash-date / installment-date split.** R1-R4
and the R7c cutover are ARCHIVED; the closed pattern set is GONE, which is what this arc was for
(R-R16 / R-R18 / R-R27). Each step, finding and ruling is a card in the plan server, Shekel's
tracker, read through `quill` (`CLAUDE.md`, Multi-session operation): an open step's specification
is its card's body and the order is the board's.

**Ten decisions were archived on 2026-08-08** to `historical/recurrence_as_built_2026-08-08.md`: the
`Once` retirement, R2 and R4 sequencing, the wrong stored paycheck, bound semantics, the
`Monthly First` and period-unit anchors, write-door enforcement, and the two `R-R12` superseded.

---

## 0. Why this arc splits, and the one ruling still owed

**The ORDER is the board's and is not restated here.** This section holds the one question the
split's measurement could not answer; the measurement itself, and the "R6 ships with X-an"
contradiction it exposed, are in `historical/recurrence_evidence_2026-08-11.md`, archived
2026-08-26.

**What the measurement said, and it is unchanged.** The ENGINE CORE (R1-R4) touches no file the
balance arc's anchor half edits, so it constrains nothing there. The DATE work does: `R5` and `R6`
sit on all four of `X-an`'s surfaces and one file of `X-f4`'s deletion set, which is why they are a
separate half and why they wait where they do. This arc asks which date IS the contractual
installment while X-an asks which date decides a payment already HAPPENED.

**RULED 2026-09-03 (R-R52)**: `R5` re-points behind `balance:X-bi-4`, not `X-f4` -- the X-f4 gate
rested on one shared file where R5's touch is a docstring line, merge hygiene and not a
dependency -- and `R6`, `R8-b`, `R8-c`, `R8-d` and `balance:X-k` follow R5 and inherit the move. R6
stays behind R5 (it reads `due_on`); the split-off accessor option was not taken.

**Consequence for Half A:** it must leave the `due_date` contract byte-identical so the R1 oracle
stays green, so no step before R5 touches the column. The transaction-template form's "Due Day of
Month" field went at `R5-a` (**R-R96**): a recurring due day that differs from the payment day is a
CONTRACT term, and it lives on the loan.

---

## 1. Root cause

**Archived to `historical/recurrence_evidence_2026-08-11.md` on 2026-08-26**, beside section 2's
evidence and for the same reason: the closed pattern set, the wide sparse table and the reverse
`_match_*` generation are the state this arc DELETED (R7c-a..R7c-c, rulings R-R16 / R-R18 / R-R27),
and the section still described them in the PRESENT tense with five citations into a module that is
now a package. **The one-line root cause that survives**: one cadence family got a knob and the
other got the interval baked into an enum NAME, so "every other month" had nowhere to live -- which
is a missing AXIS, never a missing enum member. Section 3 states what replaced it.

## 2. Evidence

**Archived to `historical/recurrence_evidence_2026-08-11.md`.** The measurements and the rejected
options are a HISTORICAL RECORD: the rulings state what was decided and the code states what was
built. Cite the archive for how a decision came to be, never for what is true now.

## 3. Target model

**This was the arc's END state, and section 4 supersedes two parts of it** (ruled 2026-12-21, not
built). A row of `budget.transactions` or `budget.transfers` stops being stored for every occurrence
a schedule names: only an occurrence the owner acted on keeps one, and its unique key moves off
`occurs_on` onto the occurrence's place in the cadence (step#5216). And a definition's schedule
stops being one `recurrence_rules` row overwritten in place: its terms are dated (ruling#5374,
step#5218). Which step creates each piece is marked; see R2.

```sql
ref.recurrence_units        -- PERIOD, WEEK, MONTH, YEAR                    [R2a, DONE]
ref.period_placements       -- CONTAINING_DATE, PERIOD_STARTING_ON_OR_AFTER [R2a, DONE]
ref.business_day_shifts     -- NONE, PRIOR, NEXT                            [R2a, DONE]

budget.recurrence_rules            -- one per definition, overwritten in place;
                                   -- SUPERSEDED by section 4: dated terms
  id               PK
  user_id          FK auth.users CASCADE          NOT NULL
  interval_n       INT   NOT NULL  CHECK (interval_n > 0)
  -- All five were COMPUTED until R7c and are authored columns since; the
  -- expand / backfill / tighten it took is in that step's own archive.
  unit_id          FK ref.recurrence_units RESTRICT   NOT NULL           [R7c-b]
  starts_on        DATE  NOT NULL   -- the rule's FIRST OCCURRENCE.  ONE
                                    -- meaning for every unit, and its
                                    -- position in the cycle IS the phase,
                                    -- so no month or day column survives
                                    -- beside it.  R-R16               [R7c-a]
  nominal_day      SMALLINT NULL  CHECK (nominal_day IS NULL OR (
                     nominal_day BETWEEN 29 AND 31
                     AND nominal_day > EXTRACT(day FROM starts_on)))
                                    -- the day the rule MEANS when
                                    -- starts_on's own month was too short
                                    -- to hold it.  29-31, not 1-31: a day
                                    -- the date already carries would be a
                                    -- second statement of it.  R-R3 [R7c-a]
  placement_id     FK ref.period_placements RESTRICT  NOT NULL           [R7c-b]
  shift_id         FK ref.business_day_shifts RESTRICT NOT NULL          [R7c-b; DROPPED
                                    -- by step#1253: which way a bill goes when the
                                    -- bank is closed is the bill's own answer]
  end_date         DATE  NULL   CHECK (end_date IS NULL OR end_date >= starts_on)  [CHECK at R7c-b]
  max_occurrences  INT   NULL   CHECK (max_occurrences IS NULL OR max_occurrences > 0)  [R2b, DONE]
  created_at
  CHECK (end_date IS NULL OR max_occurrences IS NULL)   -- at most one end bound

-- ONE subtype survives R-R13.  It carries a surrogate ``id`` PK plus
-- ``UNIQUE (recurrence_rule_id)``, NOT ``recurrence_rule_id`` as the PK: it is
-- audited, and ``system.audit_trigger_func`` assigns ``v_row_id := NEW.id`` --
-- on a table without that column every INSERT dies with
-- ``record "new" has no field "id"`` (measured on a probe table, R2b).
-- UNIQUE over a NOT NULL column enforces the identical 0-or-1 cardinality.

budget.recurrence_weekday_anchors    [R2b created it, EMPTY; R8 is the first writer]
                                     -- 0..1 per rule; nth-weekday-of-month rules.
                                     -- A REAL subtype: two fields with their own
                                     -- domain, not a repair for a lossy encoding.
  id                  PK
  recurrence_rule_id  FK -> budget.recurrence_rules ON DELETE CASCADE, UNIQUE
  nth_week            INT NOT NULL
                      CHECK (nth_week BETWEEN -1 AND 5 AND nth_week <> 0)  -- -1 = last
  weekday             INT NOT NULL CHECK (weekday BETWEEN 0 AND 6)  -- date.weekday(), 0=Mon

-- DROPPED by R-R13, unwritten: budget.recurrence_month_anchors.  Its whole
-- content was "the day I actually meant", present iff a DATE anchor had lost
-- it; ``nominal_day`` above holds it once instead.
-- NEVER CREATED (R-R12): budget.recurrence_due_dates.  A loan's recurring
-- due day is a CONTRACT term on the loan (``loan_params.payment_day``,
-- R-R96), not a fact about the rule.

budget.transactions / budget.transfers          [R5-b, rulings R-R12, R-R94]
  occurs_on        DATE  NOT NULL   -- the date the CADENCE names
  pay_period_id    FK                -- the funding.  Already exists.
  due_on           DATE  NULL        -- a date someone STATED that the
                                     -- occurrence does not give (R-R94).
  UNIQUE (template_id, scenario_id, occurs_on) WHERE ...   -- re-keyed off the paycheck
                                     -- SUPERSEDED by section 4: a row only
                                     -- for an occurrence the owner acted on,
                                     -- keyed by its place in the cadence
```

**`end_date >= starts_on` lands at R7c, with the column it names.** `end_date` is user-authored and
live; 14 live rules RESOLVE to a bound in the future, so setting an earlier end date -- exactly what
the field invites -- would become a `CheckViolation` out of `update_template`'s autoflush, which
nothing catches: the user could not stop an annual bill and the projection would keep charging it.
R7c adds it together with the Marshmallow validator that refuses the pair at the door.

**Zero conditionally-meaningless columns, and since R-R13 zero conditionally-MEANING-SHIFTING
ones.** `nominal_day` is NULL exactly when the unit does not fire on a day of the month, so absence
is the discriminator and no second table repairs a lossy one.

`placement` is well-defined for all four units, and **INERT under the PERIOD unit** -- a claim this
document retired and R3 restored by measurement. The retirement read `anchor_date` as the emitted
occurrence; R3 does not emit it. A pay-period-space rule emits the qualifying PAYCHECK's own
`start_date`, and both placements carry a period start back to that same period. Emitting the payday
is also what reproduces the current row's DATE: `compute_due_date` returns `period.start_date` for a
day-less rule, so emitting a mid-period bound would move it.

**The axis is short one value, and it is NOT the one this paragraph used to name.** It said both
members fund on or AFTER the occurrence, so a bill that must be funded in ADVANCE is inexpressible,
and named "the last paycheck on or before the occurrence" as the missing member (ledger row D20).
Plan step R8-a measured both halves false. `CONTAINING_DATE` funds from the paycheck whose span
COVERS the occurrence, so its payday is on or before that date by construction, and the member D20
named is that same rule under another name on a calendar whose periods tile.
**D20 CLOSED on that measurement.** What is genuinely inexpressible is a LEAD: funding from a
paycheck EARLIER than the containing one, so rent due 1 August is paid from the 17 July paycheck
rather than the 31 July one. Ledger row **D40**, plan step **R11**, which opens with the ruling of
what the lead is measured in.

**Only the `budget` tables are audited.** An earlier draft of this section said "all three new
tables go into `AUDITED_TABLES`"; measured against that list's own inclusion criteria
(`app/audit_infrastructure.py:46-64`) that is wrong for the `ref` tables -- the `ref` schema is
excluded with exactly one exception, the multi-tenant `ref.account_types`, and adding read-only seed
catalogues would both drown the trail in seed noise and move `EXPECTED_TRIGGER_COUNT`, which the
deploy asserts. So: `ref.recurrence_units` / `ref.period_placements` / `ref.business_day_shifts` are
NOT audited (pinned by `TestNotAudited` in
`tests/test_models/test_recurrence_ref_tables_migration.py`), while
`budget.recurrence_weekday_anchors` and `budget.recurrence_month_anchors` went into `AUDITED_TABLES`
in R2b. **R7c drops the second of those with its table (R-R13), so it leaves the list in the same
migration** -- and `EXPECTED_TRIGGER_COUNT` moves DOWN by one, which the deploy asserts and which
R7c must therefore update in the same commit.

### Where the old columns went

| old | new |
|---|---|
| `day_of_month` | `starts_on.day`, plus `nominal_day` on the one shape a short month loses (R-R16) |
| `month_of_year` | `starts_on.month` -- the FIRST OCCURRENCE's, which is in the cycle's residue class where the bound never was (R-R16, row D28) |
| `offset_periods` | `starts_on` (a date survives a schedule rebuild; an index does not) -- kills D1 |
| `start_period_id` (weak, bypassable) | deleted; `starts_on` is the start and is applied unconditionally -- kills D2 |
| `start_date` (strong, loan-sync only) | `starts_on` at R7c-c, which NARROWS D6 rather than closing it: for a loan rule that fires on a day of the month -- both live loans, and what `routes/loan/payment_transfer.py` sets up -- the first contractual installment IS an occurrence, so the fold is exact; for a DAY-LESS loan rule (row D27's unenforced precondition) `starts_on` is the payday of the paycheck that installment falls in, which selects the same paycheck and generates identically but does not keep the installment DATE. Nothing is lost that the app cannot re-derive: `rate_period_engine.first_installment_date(origination_date, payment_day)` answers it from the loan |
| `due_day_of_month` + implicit next-month rule | dropped at `R5-a` (R-R96): a recurring due day that differs from the payment day is the loan's contract term, `loan_params.payment_day` |
| `Once` pattern | deleted; `recurrence_rule_id IS NULL` for both template kinds |

### Generation becomes one function

**Built at R3.** The signature below is the shipped one, not the drafted one -- the draft read
`occurrences(rule, window)`, which cannot serve the PERIOD unit at all (finding D9, closed):

```text
occurrences(resolved, calendar, *, through) -> Iterator[date]      # forward, by unit
place(occurrence, calendar, placement) -> SchedulePeriod | None    # bisect, NOT total
occurrence_placements(resolved, calendar, *, through=None) -> tuple[...]
```

Forward generation plus placement is explicit -- a date the schedule cannot host is a stated "no
period" rather than one nobody looked for. This kills D3 structurally, at any cadence, and R4
retires all five `_match_*` helpers.

**It is not TOTAL, and the claim that it is was measured false.** This paragraph read "periods are
contiguous by construction (`pay_period_service.py:190`), so every date has exactly one period".
Contiguity holds WITHIN a generated batch and not across batches: `_reject_overlapping_batch` only
requires a new batch to start after the latest existing `end_date`, so `latest_end + 5 days` is
accepted and leaves a gap -- and registration bootstraps a 14-day period 0 that any later real
schedule starts after. `place()` answers "no period" and the composition REPORTS the unplaced
occurrence; generation LOGS it and skips it (ruled 2026-08-08, built at R4b-2, row D7 closed).
Closing the WRITER that permits a gapped batch is finding F-10, which is the pay calendar arc's P2:
one defect under two ids.

---

## 4. Unpaid occurrences are worked out, never stored

**Ruled 2026-12-21 (ruling#5204 to ruling#5207, ruling#5374 and ruling#5375), not built.**
ruling#5374 and ruling#5375 decide which terms are dated, which ruling#5205 had left at "a schedule
change is saved with its date" on evidence that did not hold (the audit says how). The evidence is
`docs/audits/unpaid_occurrences_2026-12-21.md`; step#5211 holds the steps that build it, in order.

**The model.** A recurring item's unpaid occurrences are worked out from its schedule on every read,
by the one walk that already answers past the last saved paycheck. What is stored is:

- **The definition**: its name, category and type, and its envelope box, one setting for every
  occurrence it names, paid ones included (ruling R-JQ, kept by ruling#5374).
- **Its terms, dated (ruling#5374).** The schedule (how often, which day, which paycheck funds it,
  when it starts and ends) and the account or accounts, each set of terms with the first occurrence
  it governs. A change ends one set and starts the next, so an earlier occurrence keeps the terms it
  was planned under. An archive ends the set in force and an un-archive starts the next, so each
  archived stretch is a gap between two sets, however many times it happens. Prices are already
  dated this way (`budget.template_amount_versions`).
- **What the owner did to one occurrence**, and only that: paid it, skipped it, gave it its own
  price, paycheck, date or note, recorded a purchase against it, or carried money into it. A record
  states those facts and nothing the terms already say. Its existence alone means nothing.

**What each act does.**

| act | effect |
|---|---|
| Pay | makes the record if there is none, and settles it |
| Set back to unpaid | removes the settlement; the schedule says whether anything is owed |
| Delete one occurrence | a skip, stored on the rule (below), which only restoring that occurrence clears |
| Archive | ends the terms in force, and touches no occurrence |
| Un-archive | starts new terms, so nothing that fell due while it was archived is owed (ruling#5206); skips stand |
| A first purchase on an unpaid envelope | makes the record the purchase hangs on |
| Change the schedule or an account | starts new terms (below) |
| An edit that would put an unpaid occurrence inside the books | refused, naming it (R-PC90, R-PC91) |
| Move an opening past an unpaid occurrence | refused, naming it (ruling#5207 keeps ruling#523), an archived bill's occurrences its un-archive would owe again included (R-PC93) |

**A day change owes each occurrence once (ruling#5204).** One already paid or skipped is never owed
again. An unpaid one moves to its new day only when that day is today or later; otherwise it keeps
its old day and the new terms start with the next. The form shows the first new date before the
save, and the owner can change it.

**An account change reaches every unpaid occurrence, one already due included (ruling#5375).**
Nothing about an account passes with time, so moving an unpaid occurrence to the new account puts
nothing in the past. The new terms start with the earliest occurrence no payment answers, unless the
owner states a later start; a paid occurrence keeps the account it was paid from. Where a change of
funding starts for an occurrence already due was not asked: step#5218 asks it before it builds.

**An occurrence is identified by its place in the cadence, not by its due day.** That is what makes
"once" structural: the key is the definition, the scenario and the bucket the cadence fills once, so
a day change cannot leave a bucket empty or fill it twice. For a monthly schedule the bucket is the
month, and for an every-paycheck one the payday. Two shapes need more than the calendar month, and
the step that adds the key settles both:

- **A schedule of several months, or yearly.** A yearly bill paid in March and moved to June fills
  two different months of one cycle. What it fills once is the cycle.
- **A card payment that follows its statements' due dates** (step#1033). A change of the card's
  terms can put two due dates in one month. What it fills once is the statement.

A day its bank is closed moves an item's money and never its due day (step#1253), so the bucket is
the due day's and nothing moves an occurrence out of it. Which paycheck it is in is another
question: the one holding the day its money moves (`recurrence/_row_day.py`, `placing_day`).

**A skip is stored on the rule, as R-PC95 ruled** (ruling#530, whose picked text names the fix that
deletes its guard: "Its fix stores a skipped occurrence on the rule"). It is kept with the
definition's schedule, keyed by the definition, the scenario and the occurrence's place in the
cadence. It is not kept on a row: a row's paycheck is NOT NULL, so a rebuild of the paychecks
deletes the row and the skip with it (finding#5210). Nor does it belong to one set of terms: an
account change starts new terms at the earliest unpaid occurrence (ruling#5375), which can come
before a skipped one, and a skipped occurrence is never owed again.

**What becomes of each fence the stored copies grew.** A fence ruled for a stored copy goes when no
copy is stored. One whose question the model still asks stays, asked of the one function step#5219
builds rather than of rows: after the changeover a search of rows finds no unpaid occurrence, so a
refusal left reading rows would refuse nothing.

| fence | under the model | where it lives after step#5222 | decided by |
|---|---|---|---|
| The walk names no occurrence inside its books (R-PC85, R-PC86), an envelope compared by its paycheck's last day (R-PC89), one inside the books still counting toward "repeat N times" (R-PC94) | Not a fence but the model's own rule: an occurrence inside the books is owed nothing. Each set of terms is bounded by the books of its own accounts | the walk, `recurrence/_placement.py` | those rulings |
| Moving an opening past an unpaid occurrence is refused, naming it (R-PC88, worded by R-PC102) | Kept, asked of the one function's unpaid occurrences | `planned_rows_books.py`, the opening's refusal, rewritten by step#5221 | ruling#5207 |
| An archived bill's hidden unpaid rows count at that refusal and at its edit (R-PC93, worded by R-PC101 and R-PC102) | Kept. What counts is what its un-archive would owe again: an occurrence unpaid before the archive, never one that fell due during it (ruling#5206). Unrefused, a books move made while it is archived past such an occurrence drops it at the un-archive, the "delete it with the move" R-PC88 turned down. Both doors and the un-archive read one statement of what it would owe again, as R-PC93's build made them share one scope | `planned_rows_books.py`, with the opening's and the edit's refusals | R-PC93, narrowed by ruling#5206 |
| An edit that would leave an unpaid row inside the books is refused, whatever field it changes (R-PC90, R-PC91, worded by R-PC100 and R-PC102) | Kept, asked of the terms the save starts. Three edits can still do it: an account change, which moves every unpaid occurrence (ruling#5375) onto books that may hold one; unticking the envelope box, one setting for every occurrence (ruling#5374), which then compares an occurrence by its due day rather than its paycheck's last day; and a funding change for an occurrence already due, as step#5218 settles where that starts. An account change the owner starts after the occurrence leaves it on the old terms and refuses nothing | `planned_rows_books.py`, the edit's refusal, rewritten by step#5221 | R-PC90 and R-PC91: no later ruling revises them, and the account and envelope rulings keep the case they refuse; ruling#5207 gave the opening's twin the same answer under this model |
| A day change is allowed even when the books stop its replacement row (R-PC92) | Deleted. It was allowed because a new day was a new occurrence, so refusing only where the books stopped it would leave the same loss without books. The occurrence's key survives a day change (step#5216), and an unpaid one moves only to today or later (ruling#5204), which books hold only when they open that day (no opening is in the future, `opening_service._reject_future_opening`); R-PC91's check refuses that one | nowhere | ruling#5204, which owes each month once |
| An un-archive leaves deleted a row inside the books, and says so (R-PC95) | Deleted for occurrences a schedule names: an un-archive restores nothing. A skip stands, nothing that fell due while archived is owed (ruling#5206), and one unpaid before the archive is walked against the books and guarded at a books move (R-PC93) | nowhere: step#5222 deletes that half of `definition_unarchive.py` | its own text: "Its fix stores a skipped occurrence on the rule and deletes this guard" |
| A hidden row no schedule names is judged by its own day at the un-archive (R-PC96) | Kept, for the rows that stay stored because no schedule names them: a one-time item's | `definition_unarchive.py`, cut down to those rows: `own_day_held`, `own_books_day` and the notice of what stays deleted | R-PC96 |
| An orphan, a row its rule no longer names (R-PC98), and a row left on an account its definition moved off (R-PC99), each judged by its own day where it sits | Deleted for occurrences a schedule names: no unpaid copy is stored to be orphaned or left behind, each set of terms is bounded by its own accounts' books, and an account change takes every unpaid occurrence with it (ruling#5375). Kept, as R-PC96's check, for stored rows no schedule names | as R-PC96 | their own text: "which R22 deletes with the rest" (R-PC98), "R22 deletes it with the rest" (R-PC99) |
| Setting a row the books hold back to unpaid is refused (R-PC97, narrowed by R-BAL248) | Deleted. A revert removes the settlement and the walk says what is owed. A cancelled occurrence inside the books then moves $0, its measured case. A paid one whose payment cleared after the opening of books that hold its due day loses that payment and is owed nothing, where R-PC86 placed such an occurrence (its own example: a payment due on its loan's opening day and cleared the next day is not planned, and is added by hand or the books opened a day earlier). Five paid recurring rows were in that position on 2026-09-23, by R-PC97's count, beside one cancelled | nowhere: step#5222 deletes it | its own text, "deleted by the from-scratch step", and R-PC86 |
| The conflict chooser's "use the template" restores only what an un-archive would (R-BAL253) | Deleted by step#5217: the chooser restores nothing, since a deleted month has no row. The chooser itself goes with step#5222 | nowhere | ruling#5205 |
| A row no rule names is bounded by the books at no door but the un-archive (PC-519) | Narrowed, not closed. A row a rule left before an edit cleared it becomes an occurrence of the earlier terms (ruling#5374), walked against the books. A row added by hand and a one-time item stay stored, and stay its case | open, finding#5971 on step#4601; its fix reads R-PC96's check | not ruled |

**A transfer's one row (`balance:X-bi-6`, step#1170, shipped by step#1175).** X-bi-6 deleted a
transfer's two shadow rows, so its status, its settled figure and both sides' payments hang on the
one transfer row, and a settle goes through the status seam's transfer arm
(`transfer_service/_status.py`, `apply_status_to_all_three`). The model keeps that row for what the
owner did and stores no unpaid copy of it:

- An unpaid occurrence of a recurring transfer has no row. Both its sides come from one occurrence
  of the terms, whose two accounts are one term (ruling#5374), so its sides are unpaid together, by
  having no record. The legs reader (`transfer_legs/_records.py`, `_still_planned_legs`) asks the
  one function (step#5219).
- The first act on one makes its one row through `transfer_service`, which every write of a transfer
  goes through (`CLAUDE.md`), in step#5220's one insert-or-fetch, under the unique index step#5216
  moves onto the occurrence's place in the cadence. The status seam's transfer arm then settles it
  as today, and only a record holds a settled figure.
- Deleting a paid occurrence (R-BAL248) removes both sides' payments and stores a skip on the rule.
  It no longer counts as payment history, as R-BAL248 has it, and it stays skipped through an
  un-archive (ruling#5206), which restores nothing and so has nothing to say about it.
- A record that an act leaves holding none of the owner's acts, after a revert or such a delete, is
  deleted by that act: kept, its stored status would be a second home for what having no record
  already says, that the occurrence is unpaid.
- A one-time transfer and one that names no definition stay stored rows, as X-bi-6 left them.

**What must hold at the changeover.** Every daily balance equal before and after on a production
copy, or different by a named finding; and the grid's paycheck totals too, which the audit's
measurement did not reach. The strongest case against this model is that a stored row is evidence a
bill was planned, so one wrong terms edit changes every month at once: the steps before the
changeover keep the copies and compare them with what is worked out.

**What this does not cover.** A one-off item stays stored, since placing it is the owner's act, and
keeps its own-day check against the books at its un-archive (R-PC96); whether any other door bounds
it is finding#5971's, open on step#4601 (above). A paycheck line's rule shares the
`recurrence_rules` table; whether its schedule is dated too is for the step that dates the terms to
trace, and it changes no unpaid occurrence of its own.
