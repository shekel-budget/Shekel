# Unpaid occurrences: what stores them, what reads them, and what goes wrong (step#1042)

The evidence under ruling#5204 to ruling#5207, taken on 2026-12-21 against `dev` at `4ade7f8e2`. The
model those rulings chose is `docs/plans/implementation_plan_recurrence_redesign.md`, section 4; the
steps that build it are cards. This file records what was measured and is not kept in step with the
code.

An **occurrence** is one date a recurring bill, paycheck or transfer falls due. An **unpaid** one is
a row in the Projected status.

## The two root causes

1. **An unpaid occurrence inside the saved paychecks is a stored copy of what its schedule says.**
   Generation writes it, the maintain pass rewrites it, and the row is also the only home of what the
   owner decided about that month (`is_override`, `is_deleted`). Past the last saved paycheck the same
   occurrence is already worked out on each read (`balance_at/_definition_walk.py`), so one fact has
   two producers, split at the edge of the saved calendar.
2. **A schedule keeps no history.** A definition has one `recurrence_rules` row, overwritten in place
   (`recurrence/_authoring.py`, `reauthor_rule`). Its price is dated
   (`budget.template_amount_versions`); its day, accounts, envelope box and funding choice are not.

An independent reader, given only the symptoms and a copy of `app/` with its docstrings and comments
removed, reached the same two. Its report and the comparison are comment 2273 on step#1042.

## What goes wrong today

Each was driven through the real page on test data, and no page warned of it.

| what the owner does | what happens | card |
|---|---|---|
| Moves an unpaid Feb 25 bill to the 10th, on Feb 16 | February is owed by nothing | finding#1565 |
| Moves a bill paid Feb 10 to the 25th, on Feb 16 | February is owed a second time | finding#5196 |
| Deletes March, then moves only the bill's day | March is owed again, on its new day | finding#5196 |
| Deletes March, archives the bill, un-archives it | March is owed again | finding#1567 |
| Deletes Aug 28, rebuilds the same future paychecks | Aug 28 is owed again | finding#5210 |

Read in the code and not driven: the conflict chooser reviving a deleted month (finding#1566) and
labelling one wrongly (finding#1781), and a funding switch that re-dates a row without moving its
paycheck (finding#1578).

## Measured on a copy of production

On a private database built from that night's dump, with the clock pinned to noon on 2026-12-21.
Production was read and never written.

| question | answer |
|---|---|
| Live unpaid rows of active recurring definitions | 589: 489 transactions, 100 transfers |
| Of those, rows holding nothing their schedule does not say | 586 |
| The other three | 2 carry-forward targets, 1 moved to another paycheck |
| Dates a schedule names inside the saved paychecks that no row answers | 0 |
| Daily balances that move when the 586 are deleted and worked out instead | 0 of 9,801 |
| The control: the 586 deleted and nothing worked out | 2,176 of 9,801 move |
| The 9,801 daily balances, 7 runs interleaved, median | 12.25 s stored, 15.04 s worked out |
| Every account's per-paycheck balances, 20 runs in alternating order, median | 510 ms stored, 344 ms worked out |

The 9,801 are 9 accounts over 1,089 days, read through the balance seam. The model side was the seam's
own walk allowed to cover saved paychecks (`WalkedPaychecks.SAVED_OR_PROJECTED`), which the loan plan
already uses.

Both timings ran on the configuration that gave the 0 of 9,801, on a machine other sessions were
loading (load average near 38). Each daily run pairs a stored run with a worked-out one checked
against it (0 moved in all 7), and the per-paycheck runs alternate which side goes first. A first
timing here, 292 ms against 284 ms, left out one of that configuration's changes.

**What dating the terms buys** (task#5319, re-measured on the same copy, each edit made through
the form's write door). This section first recorded that 28 monthly rules moved four days later
owed 86 answered occurrences again. That was counted by exact date, a month coming back whenever no
row sat on its new day, and 18 of the 28 were yearly. Section 4 knows an occurrence by its month,
year or payday, and counted that way the same move brings back none. Without dated terms, what does
come back or move is:

- **A change of how often.** Each of the 10 monthly rules moved to every paycheck, its Starts on
  left as the form shows it, owes 82 to 156 past paydays again in all: 156 if a month's payment
  answers no payday, 82 if it answers the payday of its own paycheck.
- **The current month under ruling#5204.** One rule's December was unpaid and due after today.
  Moved to an earlier day, it counts against the forecast from tomorrow, the option ruling#5204
  turned down.
- **An account change for an occurrence already due.** Three were due and unpaid, all in the
  current paycheck.
- **Repeated archives.** None since the audit log begins, 2026-05-06.

Through the app since that date: 4 changes of a rule's first occurrence, 1 of its interval, 5 of
its end and 1 of an envelope box; no change of unit, funding or account, and no archive. Root cause
2 is why the first cannot be fixed alone: a change of how often re-keys every earlier occurrence.
ruling#5374 dates the schedule and the accounts and keeps the envelope box one setting, and
ruling#5375 moves every unpaid occurrence on an account change.

**What these figures do not cover.** Only the seam's balances were compared. The grid's income and
expense totals for a paycheck are summed from rows (`balance_at/_cash_periods.py`, `_budget_legs`), so
they would have dropped; so would every reader below that asks for rows.

## Who writes an unpaid recurring row

| writer | where |
|---|---|
| Generation | `recurrence_engine/_generate.py` and `transfer_recurrence.py`, `generate_for_template` |
| The maintain pass, on every definition edit | `recurrence_engine/_maintain.py` and `transfer_recurrence.py`, `regenerate_for_template` |
| The conflict chooser | `resolve_conflicts` in both engines, `routes/_recurrence_conflict_chooser.py` |
| Archive and un-archive | `routes/templates/crud.py`, `routes/transfers/lifecycle.py` |
| Carry-forward | `carry_forward_service/_execute.py`, a target row for the next paycheck |
| A revert to unpaid | `status_seam`, `transfer_service/_status.py` |
| An edit or move of one occurrence | `routes/transactions/_field_updates.py`, `transfer_service/_update.py` |
| A delete of one occurrence | `transaction_service/_delete.py`, `transfer_service/_delete.py` |

Generation is called by the grid and dashboard top-ups, the pay period page, the salary profile,
salary regeneration, the definition create, edit and un-archive routes, and carry-forward.

## Who reads one

68 functions in `app/` query or construct a `Transaction` or a `Transfer`; not all of them read an
unpaid row. The ones that do, by what they are for:

- **Balances.** `cash_ledger/_facts.py`, `transfer_legs/_records.py` (`_still_planned_legs`),
  `loan_loaders/_legs.py`, `balance_at/_cash_periods.py`.
- **The grid and the companion page.** `companion_service.py` (`get_visible_transactions`),
  `grid_view_service.py`. Cells carry the row's id in their markup, and five scripts read it.
- **Other screens.** The dashboard's bills, the calendar and `/savings`.
- **Matching a bank line.** `statement_match/_candidates.py`, `_destinations.py`
  (unpaid envelopes offered by transaction id), `_container.py`, `_valuation.py`.
- **Reconciling.** `reconcile_service/_rows.py`, `_purchases.py`.
- **Carry-forward.** `carry_forward_service/_context.py`.
- **Paycheck deletes and rebuilds.** `pay_period_gates.py`, `pay_period_locks.py`.

**What that census cannot see.** It follows the two model names, so a relationship read
(`template.transactions`), raw SQL, and a function handed rows by another are not in it. Counted
apart: seven modules read rows through a relationship or an attribute of that name, and eight raw SQL
sites name the tables, all in the trigger modules. `is_deleted` is read or written in 37 files and
`is_override` in 11. The step that moves the readers re-takes the census on its own tree.

**20 routes address a row by its id**: 13 for a transaction and its purchases, 7 for a transfer. An
occurrence with no row needs an address every one of them accepts, or a row made at the first act.

## What hangs on a row

- **Money**: `transaction_entries.transaction_id`, an envelope's purchases and every settlement
  movement, and `expense_transfer_id` / `income_transfer_id` for a transfer's.
- **A card payback**: `transactions.credit_payback_for_id`.
- **A carry**: `transactions.rolled_into_id`, read back as `carried_from`.

`entry_service/_doors.py` (`create_entry`) takes a transaction id, so a first purchase against an
envelope with no row is an act that makes one.

A transfer is one row since `balance:X-bi-6` (step#1170, shipped by step#1175): its status, its
settled figure and both sides' payments hang on it, the payments keyed to its sides
(`fk_transaction_entries_expense_side`, `fk_transaction_entries_income_side`), a settle goes through
the status seam's transfer arm (`transfer_service/_status.py`, `apply_status_to_all_three`), and the
balance reads an unpaid one as two legs (`transfer_legs/_records.py`, `_still_planned_legs`).
Section 4 of the plan says how that meets an occurrence with no row.

## The fences that exist because copies are stored

| fence | what it polices | lines |
|---|---|---|
| `planned_rows_books.py` | A copy left inside an account's books | 1,000 |
| `definition_unarchive.py` | A hidden copy an un-archive must not restore | 916 |
| `routes/_recurrence_conflict_chooser.py` | A copy the owner changed | 754 |
| `_recurrence_common.py` | Which copies an edit rewrites, keeps or retires | 804 |

With generation, maintenance and population these modules are 6,565 lines, comments included.

Not all of the first two goes: the opening's and the edit's refusals in `planned_rows_books.py`, and
R-PC96's check in `definition_unarchive.py`, ask questions the model still asks (section 4's map).

## The card's three hypotheses

1. **The revert stopgap (ruling R-PC97) and the un-archive guard (R-PC95) go.** Holds, for an
   occurrence a schedule names: no unpaid copy exists to revert or restore. The own-day checks of an
   orphan and of a row left on an account its definition moved off (R-PC98, R-PC99) go with them for
   such occurrences, as their own text says. R-PC95's fix, a skip stored on the rule, is
   step#5217's.
2. **The books refusals go.** Does not hold, as the card doubted. Moving an opening past an unpaid
   occurrence would drop it from the plan at once and raise the forecast. ruling#5207 keeps the
   refusal, asked of the schedule rather than of rows. The edit's refusal stays for the same reason
   (R-PC90, R-PC91): an account change moves every unpaid occurrence (ruling#5375), and unticking
   the envelope box reaches every one (ruling#5374), so either can still put one inside the books.
   An archived bill's occurrences its un-archive would owe again still count (R-PC93), which
   ruling#5206 narrows to those unpaid before the archive. The day change's exception (R-PC92) goes:
   ruling#5204 moves an unpaid occurrence only to today or later.
3. **The own-day check for items no schedule names stays (R-PC96).** Holds: placing a one-off item
   is the owner's act, so it stays stored. Its check stays in `definition_unarchive.py`, cut down to
   those rows. A row added by hand is still bounded by the books at no door (PC-519, open).

Section 4 of the plan maps every fence the stored copies grew: what becomes of it, where it lives
after step#5222 and which ruling decides it.

## Not measured

- The cost of moving every reader, and how each screen should address an occurrence with no row.
- Any figure above the balance seam: `/savings`, `/retirement`, the calendar.
- Paycheck lines, the third owner of a `recurrence_rules` row, which this design does not cover.

The probes and their output are kept outside the repository, in
`~/projects/shekel-handoffs/plan-1042/`.
