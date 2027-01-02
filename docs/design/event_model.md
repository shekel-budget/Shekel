# How Shekel records money that moved: events, sides and shares

This is the model step#2024 builds. **Its tables hold every record of money that moved**
(step#7254). Two parts of it are not built yet, and each says so where it stands: a payment that
waits for the bank (step#6238), and the day spending counts on in the reports (step#6241). A bill
paid in several parts is built (step#6239): Reconcile adds the bank's second charge to a bill
already Paid (step#8039), and no page records a part of an open one until step#7815. The order and
state of the steps are the tracker's (`quill show step#2024`).

It rests on three decisions recorded on step#2024 on 2026-12-22 (how money that moved is stored; the
day a payment counts on an account with no bank statements; the build order), on those recorded on
step#6237 and step#7254 as it was built, and it replaces the design draft of 2026-10-23, kept
outside git, wherever the two differ. A step that changes the model edits this file in the same pull
request.

Every amount and day in an example here is made up.

## 1. The model in one page

A **plan** is what the owner intends: a bill, a paycheck, a spending envelope, a transfer. What
actually happened is recorded apart from it, in three parts:

- an **event**: one thing that happened for one plan, such as a purchase, a bill payment, a
  paycheck's pay, a refund or a transfer. It holds the day it happened, when the owner said it.
- a **side**: one account the event's money moved through, and what is known about when the bank
  took it. A purchase, a bill payment and a deposit have one side. A transfer has two.
- a **share**: how much of the event was for which plan. It holds the only amount, but where nobody
  except a bank line ever said how much: then it names the match, and the amount is the line's.

An event has one share: the tables can hold more, and nothing writes more. A bill paid in two parts
is two events, each with one share of the same bill. A transfer is one event with two sides and one
share, so its two accounts cannot disagree about the amount.

**One bank deposit that pays three planned items is three events, and the bank line they are matched
to ties them together** (decided on step#6240). That they came as one deposit is known only from the
line, so the line's match is its one home, and an event for the whole deposit would say it twice. An
item put down before the line came keeps the day and amount it was given: while the line is matched
to it the bank's are read, and its own are read again once it is not.

Three rules follow:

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
| how much, and for which plan | the share; the bank line's amount, where nobody else said one |
| the day it happened | the event, only when somebody said it |
| the day the bank took it | the bank line; else the day the owner stated, on the side; else worked out |
| which balance the money was in, or was not in | the side, as a link to that balance |
| which bank line shows it | the side, as a link to that line's match |
| which account | the side; on a transfer a key holds it to that end of the transfer |
| who recorded it | the event |
| what it is called | the event; a transfer is called by its two accounts, and stores no name |
| whether the plan is open, closed or cancelled | the plan |
| whether it is a payment or a purchase | the share, said by the act that recorded it and never changed (Decision on step#6239) |
| which paycheck the money counts in | nothing stores it: it is the paycheck holding the day the money moved, and for pay the one the pay is for (step#6537, `docs/design/envelopes.md` section 5) |
| who explained a line, when, and whether an import did it | the line's match |
| what a match created, which undoing it takes back | a table of its own, tied to the match |

**Nobody's statement of an amount is stored.** Whether the plan, a person or the bank said it
decided nothing, so the mark is gone (Decision on step#6237).

**The amount is stored once.** An event's total is the sum of its shares. A side's amount is that
total in the plan's direction: money out for an expense, in for income, out of a transfer's from
side and into its to side. An expense share is positive when it is spent and negative when it is a
refund.

**A bank line's amount is not a second copy of a share's.** The line is the bank's word and exists
before anything is matched to it. The share is the owner's, and a match writes nothing over it.
While the two are matched the app shows the bank's: one share of each match, the one that takes the
rest, reads as the line's amount less what the others moved (`app/models/_line_word.py`). A
$120.00 line that paid Hotel $70.00 and Parking gives Parking $50.00, whatever was put down for it,
and undoing the match gives his own figure back.

## 3. The tables

The plan tables, `budget.transactions` and `budget.transfers`, say nothing of what happened (section
9). Every table here is on the audited list (`app/audit_infrastructure.py`), since the audit log is
what protects past figures (R-BAL387). The columns' full meaning is in the models,
`app/models/financial_event.py` and `app/models/statement_match.py`, and is not repeated here.

```text
budget.financial_events           one real thing that happened
    owner_id, recorded_by_id
    transfer_id                   empty: a purchase, a bill's payment, a deposit or a refund
    occurred_on                   only what somebody said; empty: nobody did
    description                   empty exactly on a transfer
    form_key                      the form that recorded it, so one form records it once
    version_id                    raised by every change to it, a side or a share

budget.financial_event_sides      one account its money moved through
    event_id, owner_id, account_id
    from_transfer_id              set on a transfer's from side, and nowhere else
    to_transfer_id                set on a transfer's to side, and nowhere else
    match_id                      the bank showed it: the bank's day is that match's line's
    stated_bank_day               the owner's word for the bank's day
    in_balance_id                 the money was in this balance
    after_balance_id              the money was not yet in this balance; a transfer's alone

budget.financial_event_shares     how much of it was for one plan
    event_id, owner_id
    transaction_id                empty: the plan is the event's own transfer
    amount                        or else
    amount_from_match_id          the match whose line says how much; never both, never neither
    is_purchase                   it was bought; else it is a payment of the plan, or a transfer

budget.statement_matches          one bank line explained
    account_id, user_id, created_at, filed_at_import
    bank_line_id                  the line, in one match at most
    rest_share_id, rest_event_id  the share that takes what the others leave of the line

budget.statement_match_creations  one thing a match made: a plan row, an event or a transfer
```

**A side has an id of its own**, which is what a page names a purchase or a payment by. It is the id
its record had in the table this model replaced, so a link kept from before still opens it.

**A match has one line, and an Undo names the match.** Named by the line, an old page's Undo would
end a newer match of the same line. Several lines under one match, which no page ever offered,
cannot be said.

**The database works out some columns so that a key can say what a person would otherwise have to
check.** An event's `first_end` and `second_end` are the ends it must have, `own` or `from` and
`to`; a side's `side_end` is the end it is; and a deferred key from each to the other gives an event
exactly the sides its kind has. `transfer_deleted` on the event and `plan_deleted` on the share are
false wherever there is a plan, and a deferred key to that plan's id and `is_deleted` means a
deleted one holds no money. Nothing in the app reads those five. PostgreSQL makes such a column
VIRTUAL unless it says STORED, and no key may hold a virtual one.

**What a match created** is not derivable, and undoing a match needs it. It holds the match, so a
thing two lines show passes to the other line when one is undone.

## 4. The two days

An event has a day it happened. Each of its sides has a day the bank took or gave the money. Each
has one function that answers it (`app/services/money_moved/_days.py`), and every reader calls that
function. Each says how the day is known, and the bank's can say it is not known.

### 4.1 The day it happened

**A purchase or a refund.** The first of these that applies:

1. the day somebody said (`occurred_on`), unless a bank line matched to it posted before that day;
2. the day its bank line says the money was spent, and never after the day that line posted;
3. with no line, the day of the balance it is ticked in.

Bought Jan 12 by his word, on a line posted Jan 10 that says Jan 8, it was bought Jan 8. Posted Jan
14, it was bought Jan 12, whatever day the line states (`app/utils/bank_line_days.py`).

**A bill's or a paycheck's payment, and a transfer.** The first of these that applies:

1. the earlier of the day somebody said (`occurred_on`) and the day its bank line says the money was
   spent, or whichever of the two there is;
2. the day the bank took it (4.2): the one he typed for a card, or that of the balance it is ticked
   in.

Paid Dec 1 and marked Paid on Dec 3, the day its line posts saying Dec 1, it was paid Dec 1. Paid
Dec 15 by his word, on a line that says Dec 18 alone, it was paid Dec 15. It is not a purchase's
rule, because the day he gives a payment is often the day he pressed Paid (the Decision on
step#6537).

**A transfer was paid on one day, whichever account asks**: the line is the paying account's, and it
was paid no later than the day its money had left that account, which a typed balance or the other
account's line can put before the day he pressed Paid (`days_of_legs` in
`app/services/money_moved/_worked_out.py`).

**A line can state a day after the day it posted**, and two real deposits did
(`app/models/statement_import.py`). Money is never spent after the bank has taken it, so such a day
is not taken (decided on step#6233). No screen can then read an impossible day, so nothing has to
refuse one, and a line whose stated day changes when a file is imported or deleted needs no rule in
the database.

**`occurred_on` is never filled from a bank line or a balance.** Many lines state only the day they
posted, which is often later than the day the money was spent, and once stored it would look like
the owner's word. So it is empty on a purchase a match made, and on a payment or a transfer only a
match or a ticked balance recorded, and the day is read each time.

**An empty day also answers whether anybody but the match said it was paid**: with no day of his,
none he gave for either account and no tick, nobody did, and undoing the match leaves the plan
unpaid.

Marking a bill paid says one day, kept as both the day it happened and the day he gave for the bank,
until step#6238 parts the two.
**On a card, the due date the app fills in where he gives no day is kept as the card's day alone**:
the card counts the charge from it, and it is no word of his. He can correct the day he paid while a
line is matched, never to a day after the one the line says the money was spent, and the line's own
day stays the bank's. Marking a transfer paid keeps the day it is marked, unless the owner gives
another. One payment differs: a transfer that repeats on a card's due dates is taken on its due
date, or the day it is marked where that is earlier (ruling#2889; `SaidOfATransfer.paid_on` in
`app/services/money_moved/_worked_out.py`).

### 4.2 The day the bank took it

The first of these that applies:

| | what the side holds | the bank's day | known how |
|---|---|---|---|
| 1 | a bank line | the day the line posted | the bank showed it |
| 2 | a day the owner stated | that day | the owner's word |
| 3 | a balance it was in, where nothing else says when it moved | the balance's day; on a credit card, the item's own date where it has one | it moved on or before then |
| 4 | none of these, and the day asked is on or after the first day the account's bank statements cover | none yet | waiting for the bank |
| 5 | none of these, on a transfer whose other side is in row 4 | none yet | waiting with it |
| 6 | none of these, otherwise | the day asked; on a credit card, the rule below | worked out |

**Rows 4 and 5 hold for a purchase, and step#6238 makes them hold for a payment.** Until then a
payment never waits: a bill's is given a day as it is marked Paid, and a transfer's side is in row
6. A purchase with nothing in rows 1 to 3 waits, whatever its account's statements cover.

**The day asked** of a side that holds nothing is its other side's bank day, where that side has one
by rows 1 to 3, and otherwise the day it happened (4.1). So a transfer with no evidence on either
side, between two accounts with no statements, counts from the day the payment records.

**A tick is a latest day, and it is the day only where it is all that is known.** It stores no day:
it says "this balance already had it", and rows 1 and 2 are each a better answer.

- On a purchase, or a bill's payment, that is the row's own order: no line and no day of his.
- On a transfer it also asks the other side. A line on checking says the money left on Oct 18, and
  the savings side is ticked in a balance typed for Oct 25: savings takes checking's Oct 18, since
  by its own tick the money would be in neither account for a week. The same holds where he said the
  day he sent it.
- Beside another day it is a bound on its own account: a day worked out for a side is never later
  than the day of a balance typed for that account that had the money. $300.00 ticked in checking's
  balance of Mar 14 left by then, though he types Mar 16 as the day savings got it.
- It dates the OTHER account only while the one it was typed for has no line and no day of his. A
  card's website drops as soon as he pays, and checking's bank can take the money a day or more
  later (ruling#6763). $200.00 is in the card's balance of Jan 2 and nothing else is known: checking
  counts it from Jan 2. The card's own line then posts Jan 5, and checking counts it from Jan 5.
- Ticked on both accounts' lists and nothing else known, it had moved by the earlier of the two.
- The balance an account was opened with gives no day: it had the money before anything could be
  recorded.

**What he says of a balance stands** until he changes that answer or gives THAT account a day after
the balance. A later day for the other account does not end it: a card's website drops as soon as he
pays, and checking's bank can take the money a day or more later (ruling#6700, ruling#6763).

`budget.side_stated_day` (`app/opening_infrastructure/_stated_day.py`) is rows 2 and 3 in SQL, for
the rules the database holds, and a test holds it to the reader's answer. It decides what is refused
and never a balance: no figure is read from it.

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
the bank's day and amount are read off its line. Until step#6238, checking reads $880.00 at the bank
from Oct 5.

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
$120.00, paid $70.00 on Oct 5, has $50.00 remaining in the forecast until it is paid or closed.
Paying more than planned is allowed and shows as over. A refund gives money back to an envelope, so
it raises what remains of one. It is left out of what an unpaid bill or deposit still owes (Decision
6 of step#1101), and no page records one on a bill yet.

**Recording a payment is one act and finishing the plan is another** (step#6239). The act that
records a payment says which it is, with no default: a part payment leaves the plan open, and Paid
records what remains and closes it. A plan never closes because its payments came to what was
planned, since the real bill may be higher. Taking any payment back opens the plan, but for one
added to a bill already Paid.

**A bill already Paid takes another payment from a bank line** (step#8039): the bank makes two
charges of one bill, and the second is found once the first has paid it. Electric, planned at
$120.00, is paid by one line of $70.00 and a later one of $50.00. The later one is a second event of
that bill, which has then cost what was planned, and nothing comes out of the money set aside for
what nobody planned. The act writes nothing on the plan, so undoing that line's match takes the one
payment off and leaves the bill Paid, as the first line left it. The first line's match waits until
then, since undone alone it would put the amount he typed beside the second charge. Either line can
be the one that pays the bill: with both in one file, the later one matched to Electric leaves the
earlier one as the second event.

**No act takes a total.** A figure he gives is what one payment came to, so a payment and purchases
on one plan are different money and all of them count: a bill paid $70.00 and made an envelope
before it was closed can hold both. An envelope takes no part payment, since what is spent on it is
added as a purchase, and one that holds purchases closes on them and takes no figure.

**A purchase takes the place of the amount an envelope was closed at** (ruling#7828, ruling#7829).
An envelope closed at one amount, with no purchase listed, stands for what was spent on it until the
first purchase is added. That purchase takes the amount off and the envelope stays closed, on the
day it was closed: Gas closed at $80.00 and then given a $41.25 purchase has cost $41.25. It is one
act (`status_seam.give_way_to_purchases`), done by the one door that records a purchase. An amount a
bank line is matched to stays, and the purchase is refused, until that match is undone. A bank line
is not filed into such an envelope either, since undoing its match would take the purchase away and
could not bring the amount back.

A plan closed for nothing is a closed plan with no event. There is no $0.00 share.

**Whether money is a payment or a purchase is said by its share**, by the act that recorded it, and
nothing that becomes of the plan changes it (step#6239). It was worked out before, from the plan
being paid. So a $70.00 part of an open $120.00 bill would have read as a purchase, and a bill made
an envelope after it was paid would have turned its payment into one.

**Three plan facts could hide real money, and none of them may.** The reader of money that moved
(`app/services/money_moved/`) asks about neither of the first two since step#6230, and a loan and an
investment take their payments from it since step#6231. One thing they still ask of the plan: which
transfers were closed at $0.00, since those moved no money and the month they answer must not be
forecast again (`_closed_at_nothing` in `app/services/loan_loaders/_legs.py`):

| plan fact | what becomes of its money |
|---|---|
| cancelled | the purchases count, whatever became of their envelope (step#6230). Cancelling a plan that holds a purchase is refused, in words, in the one status door (R-BAL378), and no trigger stands behind it, since the balance would still be right if it were ever passed |
| `is_deleted` | the money would count. The database refuses that state, by key, because no screen could reach the money (section 6.1) |
| `scenario_id` | balances, the ledger, loans, and what matching and reconciling offer read money only in its plan's scenario, by one clause (`_in_scenario` in `app/services/money_moved/_read.py`). Whether a bank line is already explained asks no scenario: a line is explained whichever budget holds the record (step#6233). Only a baseline is ever made, so nothing is hidden, and it stands until someone designs what a what-if budget copies (decided on step#6231) |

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
  money. PostgreSQL locks the row a key names, which keeps two sessions apart (R-CC96).
- A bank line is in one match at most, and so is a side. A match holds at least one side, the one
  whose share takes the rest of its line.
- A share says its amount, or names the match whose line says it, never both and never neither, and
  that match is one that gives its rest to this very share.

Bills and purchases have no key to their plan's account, on purpose: a bill planned on checking may
be paid from a card (R-BAL76).

### 6.2 By deferred trigger

No key can say these, because each is about several rows or about another table's day. The first six
are in `app/event_infrastructure.py`, the last in `app/opening_infrastructure/`:

1. **An event has at least one share.**
2. **An event knows at least one day**: its own, or a side's by a line, a stated day or a balance.
3. **A transfer's event stands only while the transfer is marked Paid.** One that is not is still
   planned, and its money would count twice, once as planned and once as moved. A bill, a paycheck
   and an envelope are held to nothing like it: one that is open can hold money, and what remains of
   its plan is counted less by that much.
4. **Money of one account is not said to have reached the bank before the day it was spent.** It is
   asked of a day somebody gave, and never of a bank line's: a line can post before the day he
   typed, and the app then reads the earlier of the two (4.1). A transfer is not held to it: he may
   know one account's day better than the other's.
5. **Where a bank line shows a transfer at each of its two accounts, the lines are of one amount**,
   but where another record shares either.
6. **A bill, a deposit or an envelope that is paid holds a payment, or says the day it was closed.**
   One that does neither has left the forecast with nothing recorded in its place. A transfer is not
   held to it: one closed at $0.00 says no day.
7. **Nobody dates money on or before the day its account's books open**, since the opening balance
   already holds that money: not by a day he states or a tick (`ck_side_after_books_open`), and not
   by a match (`ck_match_after_books_open`). It is asked from both directions, the money's and the
   opening's. A day worked out for a transfer's side is on no row and may be the opening's own: that
   day's balance then has the money, or the owner has said it came after (4.2; step#7251).

**That a matched line comes to what its shares come to needs no rule.** The share that takes the
rest has no amount of its own to disagree with the line while they are matched, so there is nothing
to violate.

The database is the last line. The writer refuses each of these first, in words.

### 6.3 By the one writer

- Every write to a side or a share raises its event's `version_id`, a match and an undo among them,
  so a form drawn before one is refused as out of date. It does not say whose the write was, so what
  tells an event the owner has changed from one nobody has is a date of its own on the record of
  what the match created (`changed_by_hand_at`, step#7253).
- A day at one bank says nothing about another. A purchase moved to another account forgets the day
  its old bank took it, unless the same save gives a new one, and a paid transfer's accounts are not
  changed until its payment is undone.
- A match writes no day and no amount. A tick stands when a line is matched, and what ends one is
  his word alone: he takes the day back, or gives one after the balance's.
- When a line is released from a payment that only the line said was made, the payment goes and its
  plan is open again (step#7253). One that stays because the owner said a typed balance had it is
  dated by that tick (4.2, row 3), and one a match created that he has since changed keeps the
  amount and the days its page showed, as his own.
- When the bank's figure differs from the owner's, the page shows the bank's while they are matched,
  or the difference becomes an item of its own, with its own event, in the same act as the match.
- Where nobody but the line ever said how much, the share stores no amount. Where one of a
  transfer's two lines goes and the other stays, the share names the other.

## 7. What is worked out from it

**The ledger.** Each share gives two lines, equal and opposite: one on each side's account, and one
on the plan's category. On a transfer, each side's line is balanced by the money-in-transit account.
Both lines are dated the day the bank took it until step#6241. Then spending counts on the day it
happened and cash on the day the bank took it, and the amount waits in an "uncleared" line between
the two (R-BAL376). Both count in one paycheck, the one holding the day it happened, whatever day
the bank took it (step#6537).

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
| Paid | an event for what remains, and the plan closed; the day it was closed instead, where nothing remains or an envelope closes on its purchases | the bank's day: the side waits (R-BAL375) |
| part payment of a bill or a deposit | an event | the plan stays open |
| add the first purchase to an envelope closed at one amount | the amount's event goes, the day it was closed is written on the envelope, and the purchase is recorded | the envelope stays closed |
| add a bank line to a bill already Paid | an event of the line's amount, matched to it (step#8039) | the plan stays closed |
| match to a bank line | the line's match, and each side's link to it; where only the line says how much, the share drops its amount and names the match | what he said: his days, his amount and his ticks |
| undo a match | the match goes, and its sides' links to it; a payment only the line said was made goes; what a match created and nobody changed goes with the last line that shows it (step#7253), a charge added to a Paid bill among it, and that bill stays Paid | what he said |
| say a balance had it, or had not | the side's link to that balance | every day |
| state the bank's day, or take it back | the side's stated day; until step#6238 a bill's payment, and the day a transfer left, take it as the day it happened too | the amount |
| edit a payment | the event, side or share that holds the fact, in place; the amount and the day a matched line gives are refused (step#7250) | the plan |
| Undo payment | that one event goes, with its sides and shares, and the plan reopens | the plan's other payments |
| refund | a new event with a negative share | the event it refunds |
| close or reopen an envelope | the plan's state | every event |
| cancel a plan | the plan's state, refused while a share names it | |

No act asks how an event came to exist, but the undo of a match, which takes off what the match
made. An act may ask whether a share is a payment, since taking a payment back opens its plan and
taking a purchase back does not.

## 9. What it replaced

Migration `e4a91c6d7f38` (step#7254) carried every row here and dropped what held it:

- `budget.transaction_entries`: the whole table. One row of it was three things at once: what
  happened, the account the money moved through, and the plan it was for. So a second part of a bill
  needed a second "the payment", and a transfer was already two rows. `covers_settlement` went with
  it. For a time whether money was a payment or a purchase followed from its plan, until migration
  `dc7a2556c5de` (step#6239) gave each share the answer (section 2). So did `settled_day_basis_id`:
  how a day is known is which column holds it.
- `budget.transfers.settled_figure` and its source, which became the share, one for one (R-BAL383).
- `budget.statement_match_members`. A match names its line, and a side names its match.
- `ref.settled_day_bases` and `ref.movement_figure_sources`.
- The unique index that held a plan to one payment. A bill paid in two parts is two events for one
  plan, so nothing in the database may refuse it, and an act on one of them names it (step#6239).
- The six triggers that kept "settled" agreeing across three places, and the four that kept money
  off a deleted plan.

**What stays on the plans.** The day a plan was closed is its payment's. A plan with no payment says
it in `budget.transactions.closed_on`: an envelope closed on its purchases, and a plan closed for
nothing. It names no balance: closing a plan is not a sighting of money, so a payment made on it
later is in none. An unpaid transfer keeps what is said of its two accounts' balances
(`after_balance_id` and `paying_after_balance_id`), since no side exists yet to hold it. Paid moves
each to its side, and an undo puts it back.

Of `docs/design/from_scratch_architecture.md`, it overrides the parts of section 3.1 marked there.

**One reader answers from these tables**: `app/services/money_moved/`. Balances, the worked-out
ledger, loans, contributions, matching, reconciling and the bank agreement ask it. It answers in
shares, each holding the side its money moved through and the plan it was for.

**One writer changes them**: `app/services/money_writer/`. It records an event, edits it, moves a
purchase or a bill's payment to another account, states the day the bank took it or takes that day
back, says which balance had the money or did not, joins records to a bank line, lets them go, and
removes an event. Each act is one function, whatever kind of money it is asked of. Pages, imports
and the other services call it with values, ids and the plan. The lint rule
`shekel-money-moved-write` refuses a write anywhere else, and says what it cannot see. What is
refused for one kind of money and allowed for another is refused above the writer. step#6240 read
each on 2027-01-01 and changed none: each is a true difference between the two, or another step's to
change, or met by nobody.

There is no value for the event itself yet, since nothing reads one: its day and its name are on the
share the reader answers with. And the day money moved and the day a typed balance was true are two
types that refuse to be compared (`app/utils/kinds_of_day.py`), so balances, the ledger and a card's
plan ask the one rule which balance holds which money (`StatementCoverage`), and so does the day
worked out for a card's payment. A save of one still puts plain dates against the card's balances,
to say which of them it came after (`transfer_service/_card_dates.py`, `_balance_question.py`).

## 10. What is proved

**The rules.** `tests/test_models/test_financial_events/` tries each rule of section 6 on a real
database, from each table whose change could break it, with what it must accept beside what it must
refuse. `tests/test_models/test_statement_match_schema/` does the same for a match and what one
created.

**The rows.** The same folder's `test_the_migration.py` takes records the app made back to the old
tables and forward again, with every row compared. The migration's own docstring holds what it was
measured on.

**One question was settled as it was built.** An envelope closed with no purchases can hold a
payment of its own, and production has one. It says itself that it is a payment, as any other does
(section 2), and the first purchase added to the envelope takes its place (section 5, step#6239).
