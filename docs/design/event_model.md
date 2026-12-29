# How Shekel records money that moved: events, sides and shares

This is the finished model step#2024 builds toward. **It describes the end, not today's code**:
where it says "today" it means the tables of section 9, which it replaces. The order and state of
the steps are the tracker's (`quill show step#2024`), and the step that ends each fence is named in
`docs/audits/fence_census_2026-10-11.md`.

It rests on three decisions recorded on step#2024 on 2026-12-22 (how money that moved is stored; the
day a payment counts on an account with no bank statements; the build order), and it replaces the
design draft of 2026-10-23, kept outside git, wherever the two differ. A step that changes the model
edits this file in the same pull request.

Every amount and day in an example here is made up.

## 1. The model in one page

A **plan** is what the owner intends: a bill, a paycheck, a spending envelope, a transfer. What
actually happened is recorded apart from it, in three parts:

- an **event**: one real thing that happened, such as a purchase, a bill payment, a deposit, a
  refund or a transfer. It holds the day it happened, when the owner said it.
- a **side**: one account the event's money moved through, and what is known about when the bank
  took it. A purchase, a bill payment and a deposit have one side. A transfer has two.
- a **share**: how much of the event was for which plan. It holds the only amount.

One deposit that pays three paychecks is one event, one side and three shares. A bill paid in two
parts is two events, each with one share of the same bill. A transfer is one event with two sides
and one share, so its two accounts cannot disagree about the amount.

Three rules follow, and most of what is wrong today breaks one of them:

1. **A plan says nothing about money that moved.** Paying, closing, reopening or cancelling a plan
   never changes what the app says the bank did (section 5).
2. **A day that is not known is left empty.** It is never filled with a guess. One function works
   out what a reader shows instead (section 4).
3. **Evidence is linked, never copied.** A side matched to a bank line points at the line, and the
   bank's day is read from it.

The double-entry ledger is worked out from these when a report asks, and never stored (R-BAL373,
section 7).

## 2. Where each fact is stored

| fact | its one home |
|---|---|
| how much, and for which plan | the share |
| who stated the amount: the plan, the owner or the bank | the share |
| the day it happened | the event, only when the owner said it |
| the day the bank took it | the bank line the side points at; else the day the owner stated, on the side; else worked out |
| which balance the money was in, or was not in | the side, as a link to that balance |
| which account | the side; on a transfer a key holds it to that end of the transfer |
| who recorded it | the event |
| whether the plan is open, closed or cancelled | the plan |
| which paycheck the money counts in | the plan's pay period (R-BAL381), whatever the event's days are |
| what a match created, which undoing it takes back | its own table, tied to the bank line |

**The amount is stored once.** An event's total is the sum of its shares. A side's amount is that
total in the plan's direction: money out for an expense, in for income, out of a transfer's from
side and into its to side. An expense share is positive when it is spent and negative when it is a
refund.

**A bank line's amount is not a second copy of a share's.** The line is the bank's word and exists
before anything is matched to it. The share is the owner's. The two are compared (section 6).

## 3. The tables

The plan tables stay, `budget.transactions` and `budget.transfers`, and lose every column about what
happened (section 9). Constraint names, indexes on ordinary lookups and the audit triggers are left
out here. Every new table goes on the audited list (`app/audit_infrastructure.py`), since the audit
log is what protects past figures (R-BAL387).

```sql
-- What keys below name, so that no money can be on a deleted plan.
ALTER TABLE budget.transactions ADD UNIQUE (id, is_deleted);
ALTER TABLE budget.transfers ADD UNIQUE (id, is_deleted);

CREATE TABLE budget.financial_events (
    id              serial PRIMARY KEY,
    owner_id        integer NOT NULL,
    recorded_by_id  integer NOT NULL REFERENCES auth.users (id) ON DELETE RESTRICT,
    transfer_id     integer,        -- NULL: a purchase, a bill's payment, a deposit or a refund
    occurred_on     date,           -- only what the owner said; NULL: not said
    description     varchar(200) NOT NULL,
    version_id      integer NOT NULL DEFAULT 1 CHECK (version_id > 0),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    -- Worked out by the database, so that keys can say which sides the event must have.
    is_transfer     boolean GENERATED ALWAYS AS (transfer_id IS NOT NULL) STORED NOT NULL,
    first_end       text GENERATED ALWAYS AS
                        (CASE WHEN transfer_id IS NULL THEN 'own' ELSE 'from' END) STORED NOT NULL,
    second_end      text GENERATED ALWAYS AS
                        (CASE WHEN transfer_id IS NOT NULL THEN 'to' END) STORED,
    -- False wherever there is a transfer, so a key can hold it to one that is not deleted.
    transfer_deleted boolean GENERATED ALWAYS AS
                        (CASE WHEN transfer_id IS NOT NULL THEN false END) STORED,
    UNIQUE (id, owner_id),
    UNIQUE (id, transfer_id),
    UNIQUE (id, is_transfer),
    FOREIGN KEY (transfer_id, owner_id) REFERENCES budget.transfers (id, user_id),
    FOREIGN KEY (transfer_id, transfer_deleted) REFERENCES budget.transfers (id, is_deleted)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE budget.financial_event_sides (
    event_id         integer NOT NULL,
    owner_id         integer NOT NULL,
    account_id       integer NOT NULL,
    from_transfer_id integer,       -- set on a transfer's from side, and nowhere else
    to_transfer_id   integer,       -- set on a transfer's to side, and nowhere else
    bank_line_id     integer,       -- the bank showed it: the bank's day is this line's
    line_matched_at  timestamptz,
    line_matched_by_rule boolean,   -- a standing rule matched it, not the owner
    stated_bank_day  date,          -- the owner's word for the bank's day, where no line says
    in_balance_id    integer,       -- the money was in this balance
    after_balance_id integer,       -- the money was not yet in this balance
    side_end         text GENERATED ALWAYS AS
                         (CASE WHEN from_transfer_id IS NOT NULL THEN 'from'
                               WHEN to_transfer_id IS NOT NULL THEN 'to'
                               ELSE 'own' END) STORED,
    transfer_id      integer GENERATED ALWAYS AS
                         (coalesce(from_transfer_id, to_transfer_id)) STORED,
    is_transfer      boolean GENERATED ALWAYS AS
                         (from_transfer_id IS NOT NULL OR to_transfer_id IS NOT NULL) STORED NOT NULL,
    PRIMARY KEY (event_id, side_end),
    FOREIGN KEY (event_id, owner_id)
        REFERENCES budget.financial_events (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id, is_transfer) REFERENCES budget.financial_events (id, is_transfer),
    FOREIGN KEY (event_id, transfer_id) REFERENCES budget.financial_events (id, transfer_id),
    FOREIGN KEY (account_id, owner_id)
        REFERENCES budget.accounts (id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY (from_transfer_id, account_id)
        REFERENCES budget.transfers (id, from_account_id) ON UPDATE CASCADE,
    FOREIGN KEY (to_transfer_id, account_id)
        REFERENCES budget.transfers (id, to_account_id) ON UPDATE CASCADE,
    FOREIGN KEY (bank_line_id, account_id)
        REFERENCES budget.bank_statement_lines (id, account_id),
    FOREIGN KEY (account_id, in_balance_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (account_id, after_balance_id)
        REFERENCES budget.account_anchor_history (account_id, id) ON DELETE RESTRICT,
    CHECK (num_nonnulls(from_transfer_id, to_transfer_id) <= 1),
    CHECK (num_nonnulls(bank_line_id, stated_bank_day) <= 1),
    CHECK (num_nonnulls(bank_line_id, line_matched_at, line_matched_by_rule) IN (0, 3)),
    CHECK (in_balance_id <> after_balance_id)
);

-- Several events may share one bank line, so this index is not unique.
CREATE INDEX ON budget.financial_event_sides (bank_line_id) WHERE bank_line_id IS NOT NULL;

-- An event has exactly the sides its kind needs: its own one, or a from side and a to side.
ALTER TABLE budget.financial_events
    ADD FOREIGN KEY (id, first_end)
        REFERENCES budget.financial_event_sides (event_id, side_end)
        DEFERRABLE INITIALLY DEFERRED,
    ADD FOREIGN KEY (id, second_end)
        REFERENCES budget.financial_event_sides (event_id, side_end)
        DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE budget.financial_event_shares (
    id               serial PRIMARY KEY,
    event_id         integer NOT NULL,
    owner_id         integer NOT NULL,
    transaction_id   integer,       -- NULL: the plan is the event's own transfer
    amount           numeric(12, 2) NOT NULL CHECK (amount <> 0 AND amount < 'NaN'),
    figure_source_id integer NOT NULL
                         REFERENCES ref.movement_figure_sources (id) ON DELETE RESTRICT,
    is_transfer      boolean GENERATED ALWAYS AS (transaction_id IS NULL) STORED NOT NULL,
    plan_deleted     boolean GENERATED ALWAYS AS     -- as transfer_deleted is on the event
                         (CASE WHEN transaction_id IS NOT NULL THEN false END) STORED,
    CHECK (transaction_id IS NOT NULL OR amount > 0),
    UNIQUE (event_id, transaction_id),
    FOREIGN KEY (event_id, owner_id)
        REFERENCES budget.financial_events (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id, is_transfer) REFERENCES budget.financial_events (id, is_transfer),
    FOREIGN KEY (transaction_id, owner_id) REFERENCES budget.transactions (id, user_id),
    FOREIGN KEY (transaction_id, plan_deleted) REFERENCES budget.transactions (id, is_deleted)
        DEFERRABLE INITIALLY DEFERRED
);

-- A transfer's event has one share at most.
CREATE UNIQUE INDEX ON budget.financial_event_shares (event_id) WHERE transaction_id IS NULL;
```

**What a match created** keeps the table it has, `budget.statement_match_creations`, under a new
name and with two columns changed: it names the bank line where it names the match today, and the
event where it names the movement. Its other columns stay, each for the reason
`app/models/statement_match.py` gives (`StatementMatchCreation`). It is not derivable, and undoing a
match needs it.

## 4. The two days

An event has a day it happened. Each of its sides has a day the bank took or gave the money. Today
one column holds both, and the later fact overwrites the earlier one. Here each has one function
that answers it, and every reader calls that function. Each function returns the day
**and how it is known**, and "not known" is one of its answers.

### 4.1 The day it happened

The first of these that applies:

1. the day the owner said (`occurred_on`);
2. the transaction day a bank line of its states, where one does and it is not after the day that
   line posted;
3. the bank's day of a side that holds evidence (4.2, rows 1 to 3), shown as "on or before" that
   day.

A transfer has two sides, and their lines often give two days. Rules 2 and 3 then take the earlier:
it happened no later than either bank says. Neither rule asks for a bank day that is itself worked
out from this one (4.2, row 6), so the two functions never ask each other in a circle.

**A line can state a day after the day it posted**, and two real deposits did
(`app/models/statement_import.py`). Money is never spent after the bank has taken it, so rule 2 does
not take such a day, and rule 3 answers instead: on or before the day the line posted (decided on
step#6233). No screen can then read an impossible day, so nothing has to refuse one, and a line
whose stated day changes when a file is imported or deleted needs no rule in the database. Until
step#6237 builds this, a purchase cannot be added from such a line: the match page and the purchase
form refuse it, and `ck_transaction_entries_settled_not_before_purchase` stands behind them.

`occurred_on` is never filled from a bank line. Many lines state only the day they posted, which is
often later than the day the money was spent, and once stored it would look like the owner's word.

Money that has not reached the bank always has a day of its own, because an event must know at least
one day (section 6.2, rule 3). Marking a plan paid records the day it is marked, unless the owner
gives another. One payment differs: a transfer that repeats on a card's due dates records its due
date, or the day it is marked where that is earlier (ruling#2889; `_fallback_day` in
`app/services/transfer_service/_status.py`).

### 4.2 The day the bank took it

The first of these that applies:

| | what the side holds | the bank's day | known how |
|---|---|---|---|
| 1 | a bank line | the day the line posted | the bank showed it |
| 2 | a day the owner stated | that day | the owner's word |
| 3 | a balance it was in | the balance's day; on a credit card, the item's own date where it has one | it moved on or before then |
| 4 | none of these, and the day asked is on or after the first day the account's bank statements cover | none yet | waiting for the bank |
| 5 | none of these, on a transfer whose other side is in row 4 | none yet | waiting with it |
| 6 | none of these, otherwise | the day asked; on a credit card, the rule below | worked out |

**The day asked** of a side that holds nothing is its other side's bank day, where that side holds
evidence (rows 1 to 3), and otherwise the day it happened (4.1). So a transfer with no evidence on
either side, between two accounts with no statements, counts from the day the payment records.

Rows 4 to 6 are R-BAL382 and the second decision on step#2024. **A day is asked, not an account**: a
side waits for its bank line only from the first day the account's statements cover, and from then
on it waits whether or not a statement has reached its day yet. So importing an account's first
statement changes nothing before that statement begins, and a bill paid since the last import waits
for the next one. Row 5 is why money never arrives before it has left.

**A credit card counts by the item's own date.** A purchase's is the day the owner said it happened,
and a payment's is its due date (`app/services/balance_at/_cash_plan.py`, `_own_date`). This holds
for a ticked item (row 3; ruling#2926, ruling#3046) and for a payment whose card side has no
evidence (row 6; ruling#4906). In row 6 it is never later than the day the money left the other
account, and a day the owner stated for the other side is taken as it is. On either side of a
transfer it is never before the day of a balance the money is known not to be in, nor, on every
account but a loan, before the day the account opened (step#7251):
$1,000.00 sent from checking on Oct 18 to savings opened with $25.81 on Oct 20 counts there from Oct
20, whether that balance had it or not. Nor is it after the day either account opened, where the
balance it opened with had the money already (step#7251): in savings by Oct 20, it leaves checking
by Oct 20, however late Paid was pressed. `app/services/money_moved/_worked_out.py` is the whole of
row 6, with what a typed balance does to it, and it works the day out each time the money is read
(step#7250). A payment said not to be in one balance is not in a later one typed for a day before
Paid was pressed until the owner says so, and that balance's save asks him (ruling#7331):
$300.00 marked paid on Jan 20, and then $500.00 typed for Jan 19 and said to have it, leaves the
card owing $500.00 (finding#6793). One typed for the day Paid was pressed or later has it, however
late the other bank takes the money.

**The link to a balance is a fact of its own** and may stand beside a line or a stated day. Two
balances can share a day, and the link says which of them holds the money
(`app/services/typed_balances/_holding.py`).

**Which balance holds a side is asked apart from the bank's day** (step#6768). A bank can post money
days after a typed balance already had it: $200.00 is sent to a card and $800.00 typed for it on Jan
17, and the line posts Jan 18. The balance holding a side is the earlier of the one its link names
and the first typed on or after the bank's day, and never one it was known to come after. For a
payment into a card, whose website drops as soon as it is sent (ruling#6700), the day its line says
it was sent stands in for the bank's day. That day is read off the line each time
(`app/utils/bank_line_days.py`) and stored nowhere. On checking, and on savings whose interest is
not estimated, a typed balance only checks the records (ruling#5020), so which one holds a side
decides what that balance is compared with, and never the day the side counts from.

**The balance an account was opened with is the one that sets every account** (step#7251). The
account starts at that figure less the money the balance already had, and that money counts from the
opening's day, so it is counted once: savings opened with $1,000.00 on Oct 20 with a $200.00
transfer already in it starts at $800.00, and reads $1,000.00 that day and on Oct 21, when
checking's bank takes the money (`CashLedgerWalk.opening_level`). A day the owner types for the
other account does not end what he said of an opening, as it does for any other balance.

**He is asked about a transfer planned by the day the account opened** (ruling#7410,
`transfer_service/_opening_reach.py`). One planned later counts on top of that balance, and is
refused where its money had moved by then all the same, until its date is put right.

**An opening typed again is asked about again.** The new figure may be right for the very reason
that the old one did not have the money, so what the owner said of the old one is shown to him and
never carried over (`transfer_service/_opening_retyped.py`). A purchase or a bill he had ticked in
it moves to the new balance, whose day is the same or later.

**Worked.** Electric is $120.00 and checking opens at $1,000.00. Paid is pressed on Oct 5 and the
bank takes it on Oct 6.

| | the event's day | the side | checking at the bank | after uncleared items |
|---|---|---|---:|---:|
| Oct 5 | Oct 5 | waiting | $1,000.00 | $880.00 |
| Oct 6, matched to the bank's line | Oct 5 | Oct 6, from the line | $880.00 | $880.00 |

Both days are kept, and neither is stored twice: a match writes nothing over what was entered, and
the bank's day and amount are read off its line (step#7250, step#7252).

**Worked, with no statements on the far side.** $500.00 leaves checking for savings. Paid is pressed
on Oct 5 and checking's line posts on Oct 6. Savings imports nothing, so its side stores nothing and
reads Oct 6 (row 6). If savings' first statement later begins on Nov 1, its side still reads Oct 6.
Had checking's line posted on Nov 3 instead, and savings' statement shown no line for it, savings'
side would wait (row 4).

## 5. Plans, and the plan facts that must not hide money

A plan is **open**, **closed** or **cancelled**. Closing says no more is expected. It does not say
money moved, so "Paid" no longer means two things.

**What remains** is what was planned less the plan's shares, never below $0.00, and $0.00 once the
plan is closed. A bill and an envelope follow this one rule (R-BAL374). Electric at
$120.00, paid $70.00 on Oct 5, has $50.00 remaining in the forecast until it is paid or closed. A
refund raises what remains. Paying more than planned is allowed and shows as over.

A plan closed for nothing is a closed plan with no event. There is no $0.00 share.

**Three plan facts could hide real money, and none of them may.** The reader of money that moved
(`app/services/money_moved/`) asks about neither of the first two since step#6230, and a loan and an
investment take their payments from it since step#6231. One thing they still ask of the plan: which
transfers were closed at $0.00, since those moved no money and the month they answer must not be
forecast again (`_closed_at_nothing` in `app/services/loan_loaders/_legs.py`):

| plan fact | today | here |
|---|---|---|
| cancelled | the purchases count, whatever became of their envelope (step#6230). Cancelling a plan that holds a purchase is refused, in words, in the one status door (R-BAL378), and no trigger stands behind it, since the balance would still be right if it were ever passed | the same |
| `is_deleted` | the money would count. The database refuses that state, so nothing is hidden (`app/deleted_row_infrastructure.py`) | the same. The database goes on refusing it, by key, because no screen could reach the money (section 6.1) |
| `scenario_id` | balances, the ledger, loans, and what matching and reconciling offer read money only in its plan's scenario, by one clause (`_in_scenario` in `app/services/money_moved/_read.py`). Whether a bank line is already explained asks no scenario: a line is explained whichever budget holds the record (step#6233). Only a baseline is ever made, so nothing is hidden | the same, until someone designs what a what-if budget copies (decided on step#6231) |

All three still decide what a plan is **expected** to do.

**Why money is not counted in every scenario.** Real money belongs to none, so it should count in
all of them, and this file said so until step#6231. It cannot while a purchase uses up a budget only
under its own plan. Take checking at $1,000.00, Groceries at $400.00 holding one
$40.00 purchase, and a what-if budget that copies the plans alone. The right end is $600.00. Read in
its plan's scenario, the purchase is not in the copy, and the copy ends at
$600.00. Read in every scenario, it comes off beside the whole $400.00, and the copy ends at
$560.00. Counting it everywhere becomes right once a copy holds plans and never money, a copied
envelope is used up by the original's purchases, and each copied plan names the one it came from.
The reader then drops one clause.

**A one-off has a definition.** The 2026-10-23 draft let a plan have none. ruling#489 rules that
every plan item has exactly one definition, a one-off being a definition with no repeat rule, and
`budget.transactions.template_id` is NOT NULL already. So a share always names a plan that has a
definition, and nothing here needs a case for one that has none. A transfer's definition may still
be empty (`budget.transfers.transfer_template_id`). That is a gap in the plan tables, and no part of
this model reads it.

## 6. What the database holds

### 6.1 By key

- Everything belongs to one owner: the event, its sides, its shares, their accounts and their plans.
- An event has exactly one side, or, when it is a transfer's, exactly a from side and a to side.
- A transfer's sides are on its two accounts. Changing an account on the transfer moves the side
  with it, and is **refused while a bank line or a balance is attached**, until that is released.
- A side's bank line and its balances are its own account's.
- A share names a plan of the owner's, or its own event's transfer. It never names another transfer.
- A plan, a transfer, a bank line or a balance that money points at cannot be removed from under it.
- **A deleted plan or transfer holds no money**, whichever of the two arrives second (R-CC89,
  R-CC92). The key is asked when the change is saved, so one save may hide a plan and remove its
  money. PostgreSQL locks the row a key names, which keeps two sessions apart, so the triggers of
  `app/deleted_row_infrastructure.py` and their own row lock (R-CC96) end with nothing in their
  place.

Bills and purchases have no key to their plan's account, on purpose: a bill planned on checking may
be paid from a card (R-BAL76).

### 6.2 By deferred trigger

No key can say these, because each is about several rows or about another table's day:

1. **A matched line's amount equals the signed sum of the shares of every event pointing at it.** It
   must be asked when a share, a side's line, a line's amount or a plan's direction changes.
2. **An event has at least one share.**
3. **An event knows at least one day**: its own, or a side's by a line, a stated day or a balance.
4. **No bank day is before the day the owner said it happened.** Matching a line dated before that
   day clears the owner's day. It does not replace it with the line's.
5. **No bank day a line showed or somebody stated is on or before the day its account's books open**,
   since the opening balance already holds that money. This is today's rule
   (`app/opening_infrastructure/`), asked from both directions and written once. Today it is written
   once for a settle day and once for a matched line. A day worked out for a transfer's side is on
   no row and may be the opening's own: that day's balance then has the money, or the owner has said
   it came after (4.2; step#7251).

The database is the last line. The writer refuses each of these first, in words.

### 6.3 By the one writer

- Every write to a side or a share raises its event's `version_id`. It does not say whose the write
  was, so what tells an event the owner has changed from one nobody has is a date of its own on the
  record of what the match created (`changed_by_hand_at`, step#7253).
- When the owner edits a transfer's account and that side holds only a day they stated, the day is
  cleared. A day at one bank says nothing about another, and no key catches this.
- When a line is released from a payment that only the line said was made, the payment goes and its
  plan is open again (step#7253). One that stays because the owner said a typed balance had it is
  dated by that balance's day, and one a match created that he has since changed keeps the amount
  and the days its page showed, as his own.
- When the bank's figure differs from the owner's, the share takes the bank's, or the difference
  becomes another share, in the same act as the match.

## 7. What is worked out from it

**The ledger.** Each share gives two lines, equal and opposite: one on each side's account, and one
on the plan's category. On a transfer, each side's line is balanced by the money-in-transit account.
Spending counts on the day it happened and cash on the day the bank took it, and the amount waits in
an "uncleared" line between the two (R-BAL376). Both count in the plan's pay period (R-BAL381).

**A balance** on a day is the account's opening and every side the bank had taken by then. After
uncleared items, it also counts the sides still waiting. That is the whole of it on checking, and on
savings whose interest is not estimated, where a typed balance moves nothing (ruling#5020). On an
account a typed balance sets, a credit card among them, a side such a balance had before the bank
took it counts from that balance's day instead (4.2).

**A loan** takes each payment on the bank day of the payment's side on the loan (4.2), the day its
ledger line carries, so the loan's balance and the ledger cannot part. That is today's rule
(`payment_visible_on` in `app/services/loan_ledger/_visible.py`). The installment a payment is for
stays on the plan, as its due date.

## 8. What each act writes

| act | what it writes | what it does not touch |
|---|---|---|
| record a purchase, a payment, a deposit or a transfer | an event, its sides and its shares | the plan's state |
| Paid on a bill | an event for what remains, and the plan closed | the bank's day: the side waits (R-BAL375) |
| part payment | an event | the plan stays open |
| match to a bank line | the side points at the line | the event's day, unless it is later than the line's (6.2, rule 4) |
| undo a match | the side's line is cleared; a payment only the line said was made goes; what a match created and nobody changed goes with the last line that shows it (step#7253) | what was recorded before the match |
| state the bank's day, or take it back | the side's stated day | the amount and the event's day |
| edit a payment | the event, side or share that holds the fact, in place; the amount and the day a matched line gives are refused (step#7250) | the plan |
| Undo payment | the event goes, with its sides and shares, and the plan reopens | |
| refund | a new event with a negative share | the event it refunds |
| close or reopen an envelope | the plan's state | every event |
| cancel a plan | the plan's state, refused while a share names it | |

No act asks how an event came to exist. That would bring back today's split between a purchase and a
payment under another name.

## 9. What it replaces

- `budget.transaction_entries`: the whole table. `covers_settlement` goes with it: whether money is
  a payment or a purchase follows from its plan, but for the one case section 10 leaves open. So do
  `purchased_on` on a payment, which until step#7252 a match wrote the bank's day over, and
  `settled_day_basis_id`: how a day is known is which column holds it.
- `budget.transactions`: `settled_on`, `settled_day_basis_id` and `reconciled_by_id`, already gone
  (step#6236). The day a plan was closed is its payment's. A plan with no payment says it in
  `closed_on`: an envelope closed on its purchases, and a plan closed for nothing. It names no
  balance: closing a plan is not a sighting of money, so a payment made on it later is in none.
- `budget.transfers`: `settled_figure` and its source, which become the share, one for one
  (R-BAL383). `after_balance_id` moves to the to side of a paid transfer. An unpaid one keeps its
  own, since no side exists yet to hold it. So it does of what the account it leaves was opened with
  (`paying_after_balance_id`, step#7251), which Paid already moves onto that side and Undo back.
- `budget.statement_matches` and `budget.statement_match_members`: when a line was matched, and
  whether a rule did it, move to the side.
- `ref.settled_day_bases`. The guess it called `borrowed` is gone (step#7250): a side nobody gave a
  day stores none.
- The six triggers of `app/side_band_infrastructure.py`. They keep "settled" agreeing across three
  places, and here nothing says it but the plan's state.

Of `docs/design/from_scratch_architecture.md`, it overrides the parts of section 3.1 marked there.

**One reader already speaks this model's words over those tables** (step#6231):
`app/services/money_moved/`. Balances, the worked-out ledger, loans, contributions, matching,
reconciling and the bank agreement ask it, and none of them can tell which table answered. It
answers in shares, each holding the side its money moved through and the plan it was for. The day
the bank took a side's money, and the day the event happened, are each worked out by one function
(`_days.py`), with how each is known. So step#6237 changes the tables behind this reader and no
caller of it.

**One writer speaks them too** (step#6235): `app/services/money_writer/`. It records an event, edits
it, moves a side to another account, states the day the bank took it or takes that day back, says
which balance had the money or did not, joins records to a bank line, lets them go, and removes an
event. Each act is one function, whatever kind of money it is asked of. Three are not asked of every
kind yet: a side of a transfer does not move to another account, since its account is the transfer's
too until step#6237, and only a transfer closes at nothing or is said not to be in a balance. A
change to a record raises its version. Joining it to a bank line, or letting it go, raises none
until step#6237 puts the line on the side. Pages, imports and the other services call it with
values, ids and the plan. The lint rule `shekel-money-moved-write` refuses a write anywhere else,
and says what it cannot see. What is still refused for one kind of money and allowed for another is
refused above the writer, but for that one move, and step#6240 settles each.

**What still names the columns**, and the step that ends it:

- The reader, the writer, the models, and `transfer_legs/`, which loads a transfer's records:
  step#6237. Whether a bill holds a purchase or a payment at all is asked of its model
  (`Transaction.purchases`, `covering_movements`).
- `status_seam/`: who stated an amount, which the reader does not say, is read there until
  step#6237.
- `transfer_service/`: what is said of an unpaid transfer's two accounts, `after_balance_id` and
  `paying_after_balance_id`, which stay the transfer's. A few reads in the middle of a save, where a
  query would save the transfer half-made, go at step#6237.
- `statement_match/`, `statement_import/` and `match_withdrawal.py`: the match's own record of which
  lines and which records it joined, which step#6237 moves onto the side.
- `card_cash_back.py`: `form_key`, by which a form sent twice records one redemption.

There is no value for the event itself yet, since nothing reads one: its day and its name are on the
share. And the day money moved and the day a typed balance was true are two types that refuse to be
compared (`app/utils/kinds_of_day.py`), so balances, the ledger and a card's plan ask the one rule
which balance holds which money (`StatementCoverage`), and so does the day worked out for a card's
payment. A save of one still puts plain dates against the card's balances, to say which of them it
came after (`transfer_service/_card_dates.py`, `_balance_question.py`).

## 10. What is proved, and what step#6237 must prove first

**Proved on 2026-12-23**, on PostgreSQL 18.6 and again on 19.0, each on a private copy of the
database with every migration applied. The SQL in section 3 was read out of this file and run as it
stands, and 33 cases were tried against its keys: 9 it must accept and 24 it must refuse. All 33
answered as section 6.1 says. Among them:

- the circular deferred keys refuse an event with no side, a purchase with two, and a transfer
  missing either side or holding a third;
- a column the database works out may be a member of these keys, the primary key included, and
  SQLAlchemy writes, updates and reads back a side whose primary key holds one;
- changing a transfer's account moves its side, both accounts can be swapped in one statement, and
  the change is refused while a bank line or a balance is attached;
- money cannot arrive under a deleted plan or transfer, and neither can be deleted while it holds
  money. Tried with two sessions at once too, in both orders: the second is refused.

**Not proved, and step#6237's to prove before it builds on them:**

- the five triggers of section 6.2. No SQL is written for them. Each needs a case for every table it
  must watch.
- that the money already recorded fits: every row carried across, with its counts and sums equal.
- what a balance read costs, now that a side's day comes through its bank line.

**Not settled here. Each is step#6237's to settle, and to write into this file:**

- what an envelope's own payment record becomes. An envelope closed with no purchases holds one, and
  production has one that counts. It never holds one beside purchases: a row with purchases is paid
  from them, a figure typed over them is refused, and so is a purchase added to a row that holds a
  payment. As a share of that envelope the record counts the same, on the same day, but nothing then
  tells it from a purchase;
- whether the share goes on saying who stated its amount. Nothing decides by what is stored since
  step#6229: the one thing that did was the figure kept when a paid item was set back to Projected,
  and an undo removes the payment now.
