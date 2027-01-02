# How plans and moved money are stored, designed from scratch

Research for step#7707, 2026-12-30. Nothing is built by it. Every dollar figure in it is made up.

## 1. The answer

**Plans: yes, one kind.** A bill, an envelope, a paycheck and a transfer should be one thing, stored
in one place and handled by one set of code. A plan says which of his accounts the money leaves and
which it reaches, and either end may be outside his accounts. Today a transfer is a second kind of
plan with tables, rules and code of its own.

**Money that moved: keep it as it is.** It is stored as an event, one row for each of his accounts
it touched, and one row for each plan it was for. The amount is stored once. The one change is that
a transfer's money names its plan the way every other payment does.

**A month nobody has touched is not stored.** A planned month gets a row once he has said something
of it: paid it, moved it, priced it, noted it, cancelled it or deleted it. The row holds only that.
The rest is read from its item.

**The far end: nothing stands there.** Groceries and an employer are not accounts. What the money
was for is the plan's category.

So Josh's idea is right about what matters most: transfers and bills should be handled the same way,
and that goes further than sharing code. One part of it does not hold, that the far side should be
an expense account (sections 8 and 10).

No figure he sees would change. What changes is that a rule about plans is written once and holds
for all of them. A private copy of production was moved into the design with every rule switched on:
414 rows hold what 1,144 hold now, and every payment, every plan and every total by category and
paycheck read back the same. Section 11 draws the design, section 15 gives the stages, and section
16 the cost.

**Josh chose to build it, on 2026-12-30** (ruling#7833): partway through "Know what needs doing",
once unpaid items and leftover money move on by themselves, and before the four steps that would
otherwise be written for two kinds. step#7834 is the build, and its four smaller steps are the
stages. Two of his earlier rulings change with it, and he was told of each: ruling#7239, a table of
its own for deleted months, and ruling#847, a transfer's payment held to its two accounts of today.

## 2. The question, and how it was kept fair

If Shekel were designed today from nothing, how should it store what Josh plans (bills, envelopes,
paychecks, transfers) and the money that moved? Three parts, which can be answered apart:

1. how a plan is stored;
2. how money that moved is stored;
3. what stands at the far end of money that enters or leaves his accounts.

Josh asked it on 2026-10-23 and again on 2026-12-30, and leaned toward making every payment a
transfer between two accounts. He asked that whoever answered give "the best from scratch design
without being influenced in one direction". So:

- This session wrote its design from the question, his words, the code and counts of his records,
  before opening any document that argues for one.
- A second reader did the same, given the question and the code and no answer.
- The options they weighed were drawn as nine whole designs, in real tables, and run (sections 4 to
  6).
- A third reader judged the nine, renumbered at random, with nothing saying whose each was. This
  session's grades were written down before that report came.
- Only then was what already leans one way read, and each of its arguments put to the result
  (section 9).

The judge also found faults in what it was handed. One try had passed two designs it should not
have; two tries were missing; no example looked ahead of today; and nothing said that a bill can be
filed under an income category, which only the designs with categories as accounts refuse. All are
mended in sections 5 and 6. The judge also noted that its tries alone did not separate the best
three.

A fourth reader then attacked the result, and found no better design among the nine. It found the
named design drawn without facts the app stores, a rule dropped, a cost read from an old estimate,
and steps said to be "built twice" that are not. The design was drawn again and run again, and the
rest corrected.

What it costs to get there is in section 16, apart. It decided nothing.

**One weakness of the method.** Both designers read the same code, and its comments argue for its
own shape. Two designs that agree are therefore one piece of evidence, not two.

## 3. What the code and his records show

Counts are of a copy of production taken on 2026-12-30, and of the code at `ef3cee20b`.

| Fact | Count |
|---|---|
| Rows for bills, envelopes and paychecks, and for transfers | 881 and 262 |
| Items behind them (a thing he plans, with its schedule and prices) | 149 and 27 |
| Columns the two row tables share by name, of 29 and 28 | 20 |
| Columns the two item tables share by name, of 15 and 14 | 10 |
| Rows that differ from their item in category, direction or account | 0 of 881, 0 of 262 |
| Rows of transfers that are hidden, since their item was archived | 100 of 262 |
| Unpaid rows that stand in a schedule and hold nothing anybody said of them | 630 of 635 |
| Unpaid rows in a schedule whose stored paycheck is the one their day falls in | 632 of 632 |
| Rows of any kind moved to another paycheck than their day's, of the 1,043 not hidden | 23 |
| Events, sides and shares of money that moved | 627, 672, 627 |
| Events holding more than one share | 0 |
| Bank lines that cover two or three events, and of those the ones that are one deposit for several paychecks | 11, 10 |
| Payments, not transfers, made from another account than their plan names | 95 of 582 |
| Transfers with a bank line on both sides, and of those the ones on two days | 18, 10 |
| Categories, those used by a transfer, and of those the ones bills use too | 33, 6, 3 |
| Categories used for both income and spending | 0 |
| Loan payments that carry a category, and card payments that do | all, none |

Five things follow, and none favours an option by itself:

- **A plan's row repeats its item.** Name, category, direction and account are written on both, and
  they have parted once in 1,143 rows, in a name. That is not proof they never would: filing a
  repeating bill under another category leaves its paid months under the old one
  (`app/services/definition_edit.py`), and Josh has only ever re-filed one-time items.
- **Nearly every unpaid row says nothing its schedule does not.** The balance code already works
  further ones out with no row (`app/services/balance_at/_definition_walk.py`).
- **A row's paycheck is its day's paycheck,** but for the 23 he moved. That is a worked-out value,
  stored.
- **Where the money went from is the money's own fact.** One payment in six left another account
  than its plan names: groceries planned from checking and bought on the card.
- **A category is not where a transfer goes.** A loan payment goes to the loan and is filed under a
  category such as Home. The spending report counts it there.

**Money is already one number.** Neither a bill nor a transfer stores two amounts that must match.
Each stores one, and the ledger works its lines out from it (`app/services/ledger_lines/`): two for
a bill, and four for a transfer, whose sides each meet a money-in-transit line, since the two banks
may post on different days.

## 4. The options, drawn

Each part has its own choices, and a whole design picks one from each:

| Part | The choices | Tried in |
|---|---|---|
| 1. A plan | two tables, by kind | A |
| | one shared table, and one beside it for each kind | E |
| | one table with a from and a to | B, C, D, H, I |
| | no plan apart from money: pots, or one row for both | F, G |
| 2. Money that moved | an event, a side for each of his accounts, a share for each plan | A, B, E, H |
| | an event that holds both its ends, and shares | I |
| | payments, each from one place to another | C |
| | signed lines that must come to nothing | D |
| | moves between pots, or the plan's own row | F, G |
| 3. The far end | nothing; the category says what it was for | A, B, E, G, I |
| | the category, as a second kind of account | C, D, H |
| | nothing, and what he plans is a pot inside his own account | F |

Two choices for the far end were set aside before drawing. Putting groceries and pay in today's
`accounts` table means that every rule about a real account (a typed balance, a statement, net
worth) must leave them out by name; C, D and H are that idea without that fault. Making the store or
the employer the far account is honest about where money goes, but a planned envelope has no store
yet, and he reads his spending by category.

Nine whole designs follow. Each is written as real tables with the examples in it, and each gives
the same balances (section 5). An `item` is a thing he plans; a `plan` is that item in one paycheck.
Each plan is drawn with the amount planned beside it and a row for every month, to keep the drawings
short. In all of them the price belongs to the item, by date, and a plan holds one only where he
typed it.

### A. Today: two kinds of plan

```text
bill items      name, category, in or out, account
bills           item, name, category, in or out, account, planned
transfer items  name, category, from account, to account
transfers       item, name, category, from account, to account, planned
events          the transfer it pays (empty for any other money), day, words
sides           event, account, which end of the transfer, the bank's day
shares          event, the bill it was for (empty for a transfer), amount
```

- *Best case:* each table's rules say what its kind needs, with no column that applies to one kind
  only.
- *Against:* everything that belongs to a plan exists twice, or holds two keys with one of them
  empty.

### B. One kind of plan; an empty end is outside

```text
items           name, category, from account, to account     (one end may be empty)
plans           item, planned
events          way (out, in or between), day, words
sides           event, from or to, account, the bank's day
shares          event, the plan it was for, amount
```

A bill has a from and no to. A paycheck has a to and no from. A transfer has both. `way` is worked
out from which ends are filled, and keys carry it from the item to the money, so a transfer's money
must have two sides and a bill's one.

- *Best case:* one table and one path for every plan; the category says what it was for, once, for
  all.
- *Against:* an empty column carries a meaning.

### C. Every payment is a transfer between accounts, stored that way

```text
accounts        name, kind (his own, spending, income)
items           name, from account, to account, and a label for transfers alone
plans           item, planned
events          day, words
payments        event, plan, from account, to account, amount
bank days       event, his own account, the bank's day
```

This is Josh's idea in its strongest form: one number with two ends, so it cannot fail to match.

- *Best case:* no end is ever empty, and the ledger is the payments read twice.
- *Against:* a purchase's far end is its plan's category written again on every payment, and a loan
  payment needs a second label, because its far end is already the loan.

### D. A stored double-entry journal

```text
accounts        name, kind (his own, spending, income)
items, plans    as C
events          day, words
lines           event, account, plan, amount with a sign, the bank's day for his own accounts
```

- *Best case:* the accountant's own form, and any report is one sum.
- *Against:* each amount is stored twice. That the two agree is a rule somebody checks, so this is
  the one option in which they can differ.

### E. One shared table, and one beside it for each kind

```text
items           name, category, kind (bill or transfer)
bill items      item, in or out, account
transfer items  item, from account, to account
plans           item, planned
events, sides, shares    as B, with the kind in place of the way
```

- *Best case:* what is shared is stored once, and each kind keeps its own rules.
- *Against:* every reader that asks which account still asks which kind first.

### F. Envelopes as pots of money

```text
pots            name, account, category            (an account is the sum of its pots)
expected        what should come in
set aside       from pot, to pot, amount          (planning moves money)
events          day, words
moves           event, from pot, to pot, amount, each bank's day
```

- *Best case:* the most literal "everything is a transfer": a paycheck fills envelopes, a purchase
  empties one.
- *Against:* a plan becomes money. Groceries bought on the card leave the envelope full in checking
  until a second move, which nothing forces, takes it out: 95 of 582 payments here. And money set
  aside names no paycheck, so the two years ahead cannot be worked out from it (example 11 could not
  be asked).

### G. One row for the plan and its payment

```text
lines           name, category, from account, to account, planned, paid, each bank's day,
                the envelope it is inside, the deposit or trip it belongs to
```

- *Best case:* the fewest rows, 20 where B stores 58.
- *Against:* a bill in two parts is two bills, and a store trip is three rows that each repeat its
  day and account.

### H. B's money, with spending and income as a second kind of account

```text
accounts        name, kind (his own, spending, income)
items           name, from account, to account, and a label for transfers alone
plans, events, sides, shares     as B
```

This is Josh's idea for the plan, and B's for the money: the far end is named once, on the item.

- *Best case:* no end is empty, and a category knows whether it is income or spending.
- *Against:* what a plan is for is in one of two places: its far end for a bill, its label for a
  transfer.

### I. B, with both ends on the event

```text
items, plans    as B
events          from account, its bank's day, to account, its bank's day, day, words
shares          event, the plan it was for, amount
```

- *Best case:* a transfer with one side cannot be written at all, and no key has to demand the
  second.
- *Against:* everything known about a side is written as two columns: today five facts and three
  keys, so ten columns and six keys.

### Kept apart: is an unpaid month stored?

The tables are the same whether each unpaid month is stored ahead of time, as today, or only once
somebody has said something of it: paid it, moved it, priced it by hand, noted it, cancelled it or
deleted it. Section 8 answers which.

## 5. The same examples through every design

Checking opens at 2,000.00, Savings at 500.00, the card at 0.00, and the mortgage at 100,000.00
owed. Ten things happen in January 2027, and the eleventh example looks ahead. Every design gives
these balances, each worked by hand first and then read from its tables:

| At the end of | Checking | Savings | Card | Mortgage |
|---|---|---|---|---|
| the start | 2,000.00 | 500.00 | 0.00 | -100,000.00 |
| Jan 9 | 3,750.30 | 500.00 | 0.00 | -100,000.00 |
| Jan 13 | 3,494.60 | 500.00 | -75.00 | -100,000.00 |
| Jan 16 | 1,806.90 | 500.00 | -75.00 | -99,400.00 |
| Jan 22 | 2,576.90 | 750.00 | -75.00 | -99,400.00 |
| Jan 29 | 2,501.90 | 750.00 | 0.00 | -99,400.00 |

- **By Jan 9:** 1,812.40 of pay came and 62.10 of groceries went.
- **By Jan 13:** 118.25, 50.00 and 87.45 left Checking, and 75.00 went on the card.
- **By Jan 16:** 12.30 came back. 250.00 has left for Savings and is not there yet. 1,450.00 went to
  the mortgage, of which 500.00 was interest (6% a year on 100,000.00, for a month) and 350.00 was
  escrow, so 600.00 comes off what is owed.
- **By Jan 22:** the 250.00 is in Savings. 40.00 and 140.00 left Checking and 950.00 came in.
- **By Jan 29:** the card's 75.00 is paid.

Every design also gives the same totals by purpose: pay 1,812.40, side job 950.00, electric 118.25,
water 90.00, groceries 292.25, household 45.00, gifts 15.00, home 1,450.00 and saving 250.00. So no
design is wrong about money that moved when it is used rightly.

**Looking ahead,** the next paycheck should end with 3,841.90 in Checking and 1,000.00 in Savings:
from Jan 29's figures, 1,800.00 comes in, and 120.00, 90.00 and 250.00 go out. Every design gives
that but F, which cannot be asked. They part on what they let in (section 6).

**The mortgage's interest and escrow are worked out in every design,** as they are today. Each
stores the one figure that moved, 1,450.00. Storing the split would go wrong the day an earlier
payment is entered late, since every later month's interest changes.

The items are the same in all of them, but for how they say where money goes. B says Electric is
from Checking, to nowhere, under Electric; H says it is from Checking to the Electric account. The
mortgage is from Checking to Mortgage, under Home, in both, and Home needs a column of its own in H.
**Named** is the design of section 11: B's money, with a plan's row holding only what was said of
it. "Finished" is such a thing; the amount planned is not, unless he typed it. The rows each design
stores for each example, as its tables gave them back:

### 5.1 A paycheck

1,800.00 planned, 1,812.40 came on Jan 8.

| Option | Rows stored |
|---|---|
| A | bill Paycheck 1,800.00, Pay, Checking; event 1; side Checking Jan 8; share Paycheck 1,812.40 |
| B, H | plan Paycheck 1,800.00; event 1; side to Checking Jan 8; share Paycheck 1,812.40 |
| C | plan Paycheck 1,800.00; event 1; side Checking Jan 8; payment Pay account to Checking 1,812.40, for Paycheck |
| D | plan Paycheck 1,800.00; event 1; line Checking +1,812.40 Jan 8; line Pay account -1,812.40 |
| E | plan Paycheck 1,800.00; event 1; side Checking Jan 8; share Paycheck 1,812.40 |
| F | expected Pay 1,800.00; event 1; move 1,812.40, outside to Checking (free) |
| G | row 1 Paycheck, planned 1,800.00, paid 1,812.40 Checking Jan 8 |
| I | plan Paycheck 1,800.00; event 1, to Checking Jan 8; share Paycheck 1,812.40 |
| Named | plan Paycheck, finished; event 1; side to Checking Jan 8; share Paycheck 1,812.40 |

### 5.2 A bill

Electric, 120.00 planned, 118.25 paid on Jan 10.

| Option | Rows stored |
|---|---|
| A | bill Electric 120.00, Electric, Checking; event 2; side Checking Jan 10; share Electric 118.25 |
| B, H | plan Electric 120.00; event 2; side from Checking Jan 10; share Electric 118.25 |
| C | plan Electric 120.00; event 2; side Checking Jan 10; payment Checking to Electric account 118.25, for Electric |
| D | plan Electric 120.00; event 2; line Checking -118.25 Jan 10; line Electric account +118.25 |
| E | plan Electric 120.00; event 2; side Checking Jan 10; share Electric 118.25 |
| F | set aside 120.00, Checking (free) to Electric; set aside 1.75, Electric to Checking (free); event 2; move 118.25, Electric to outside |
| G | row 2 Electric, planned 120.00, paid 118.25 Checking Jan 10 |
| I | plan Electric 120.00; event 2, from Checking Jan 10; share Electric 118.25 |
| Named | plan Electric, finished; event 2; side from Checking Jan 10; share Electric 118.25 |

### 5.3 A bill paid in two parts

Water, 90.00: 50.00 on Jan 11 and 40.00 on Jan 18.

| Option | Rows stored |
|---|---|
| A | bill Water 90.00, Water, Checking; event 3; side Checking Jan 11; share Water 50.00; event 4; side Checking Jan 18; share Water 40.00 |
| B, H | plan Water 90.00; event 3; side from Checking Jan 11; share Water 50.00; event 4; side from Checking Jan 18; share Water 40.00 |
| C | plan Water 90.00; event 3; side Checking Jan 11; payment Checking to Water account 50.00, for Water; event 4; side Checking Jan 18; payment Checking to Water account 40.00, for Water |
| D | plan Water 90.00; event 3; line Checking -50.00 Jan 11; line Water account +50.00; event 4; line Checking -40.00 Jan 18; line Water account +40.00 |
| E | plan Water 90.00; event 3; side Checking Jan 11; share Water 50.00; event 4; side Checking Jan 18; share Water 40.00 |
| F | set aside 90.00, Checking (free) to Water; event 3; move 50.00, Water to outside; event 4; move 40.00, Water to outside |
| G | row 3 Water, planned 50.00, paid 50.00 Checking Jan 11; row 4 Water, planned 40.00, paid 40.00 Checking Jan 18 |
| I | plan Water 90.00; event 3, from Checking Jan 11; share Water 50.00; event 4, from Checking Jan 18; share Water 40.00 |
| Named | plan Water, finished; event 3; side from Checking Jan 11; share Water 50.00; event 4; side from Checking Jan 18; share Water 40.00 |

### 5.4 An envelope with purchases

Groceries, 400.00: 62.10 on Jan 9 and 87.45 on Jan 12.

| Option | Rows stored |
|---|---|
| A | bill Groceries 400.00, Groceries, Checking; event 5; side Checking Jan 9; share Groceries 62.10; event 6; side Checking Jan 12; share Groceries 87.45 |
| B, H | plan Groceries 400.00; event 5; side from Checking Jan 9; share Groceries 62.10; event 6; side from Checking Jan 12; share Groceries 87.45 |
| C | plan Groceries 400.00; event 5; side Checking Jan 9; payment Checking to Groceries account 62.10, for Groceries; event 6; side Checking Jan 12; payment Checking to Groceries account 87.45, for Groceries |
| D | plan Groceries 400.00; event 5; line Checking -62.10 Jan 9; line Groceries account +62.10; event 6; line Checking -87.45 Jan 12; line Groceries account +87.45 |
| E | plan Groceries 400.00; event 5; side Checking Jan 9; share Groceries 62.10; event 6; side Checking Jan 12; share Groceries 87.45 |
| F | set aside 400.00, Checking (free) to Groceries; event 5; move 62.10, Groceries to outside; event 6; move 87.45, Groceries to outside |
| G | row 5 Groceries, planned 400.00; row 6 Store, inside row 5, paid 62.10 Checking Jan 9; row 7 Store, inside row 5, paid 87.45 Checking Jan 12 |
| I | plan Groceries 400.00; event 5, from Checking Jan 9; share Groceries 62.10; event 6, from Checking Jan 12; share Groceries 87.45 |
| Named | plan Groceries, open; event 5; side from Checking Jan 9; share Groceries 62.10; event 6; side from Checking Jan 12; share Groceries 87.45 |

### 5.5 A refund

12.30 of groceries came back on Jan 14.

| Option | Rows stored |
|---|---|
| A, E | event 7; side Checking Jan 14; share Groceries -12.30 |
| B, H, Named | event 7; side from Checking Jan 14; share Groceries -12.30 |
| C | event 7; side Checking Jan 14; payment Groceries account to Checking 12.30, for Groceries |
| D | event 7; line Checking +12.30 Jan 14; line Groceries account -12.30 |
| F | event 7; move 12.30, outside to Groceries |
| G | row 8 Store refund, inside row 5, paid -12.30 Checking Jan 14 |
| I | event 7, from Checking Jan 14; share Groceries -12.30 |

### 5.6 A transfer whose two banks post on different days

250.00 left Checking on Jan 15 and reached Savings on Jan 17.

| Option | Rows stored |
|---|---|
| A | transfer To Savings 250.00, Checking to Savings; event 8; side from Checking Jan 15; side to Savings Jan 17; share the event's transfer 250.00 |
| B, E, H | plan To Savings 250.00; event 8; side from Checking Jan 15; side to Savings Jan 17; share To Savings 250.00 |
| C | plan To Savings 250.00; event 8; side Checking Jan 15; side Savings Jan 17; payment Checking to Savings 250.00, for To Savings |
| D | plan To Savings 250.00; event 8; line Checking -250.00 Jan 15; line Savings +250.00 Jan 17 |
| F | set aside 250.00, Checking (free) to To Savings; event 8; move 250.00, To Savings to Savings (free) |
| G | row 9 To Savings, planned 250.00, paid 250.00 Checking Jan 15 Savings Jan 17 |
| I | plan To Savings 250.00; event 8, from Checking Jan 15, to Savings Jan 17; share To Savings 250.00 |
| Named | plan To Savings, finished; event 8; side from Checking Jan 15; side to Savings Jan 17; share To Savings 250.00, Checking to Savings |

### 5.7 One deposit for several paychecks

950.00 on Jan 22, for 300.00, 325.00 and 325.00.

The rows below are for a deposit put down as one. The app stores one event for each of the three
instead, tied together by the bank line they are matched to (decided on step#6240, 2027-01-01; the
reason is in `docs/design/event_model.md`, section 1).

| Option | Rows stored |
|---|---|
| A | bill Side job 300.00, Side job, Checking; bill Side job 325.00, Side job, Checking; bill Side job 325.00, Side job, Checking; event 9; side Checking Jan 22; share Side job 300.00; share Side job 325.00; share Side job 325.00 |
| B, H | plan Side job 300.00; plan Side job 325.00; plan Side job 325.00; event 9; side to Checking Jan 22; share Side job 300.00; share Side job 325.00; share Side job 325.00 |
| C | plan Side job 300.00; plan Side job 325.00; plan Side job 325.00; event 9; side Checking Jan 22; payment Side job account to Checking 300.00, for Side job; payment Side job account to Checking 325.00, for Side job; payment Side job account to Checking 325.00, for Side job |
| D | plan Side job 300.00; plan Side job 325.00; plan Side job 325.00; event 9; line Checking +300.00 Jan 22; line Checking +325.00 Jan 22; line Checking +325.00 Jan 22; line Side job account -300.00; line Side job account -325.00; line Side job account -325.00 |
| E | plan Side job 300.00; plan Side job 325.00; plan Side job 325.00; event 9; side Checking Jan 22; share Side job 300.00; share Side job 325.00; share Side job 325.00 |
| F | expected Side job 300.00; expected Side job 325.00; expected Side job 325.00; event 9; move 300.00, outside to Checking (free); move 325.00, outside to Checking (free); move 325.00, outside to Checking (free) |
| G | row 10 Side job, planned 300.00, paid 300.00 Checking Jan 22, trip 1; row 11 Side job, planned 325.00, paid 325.00 Checking Jan 22, trip 1; row 12 Side job, planned 325.00, paid 325.00 Checking Jan 22, trip 1 |
| I | plan Side job 300.00; plan Side job 325.00; plan Side job 325.00; event 9, to Checking Jan 22; share Side job 300.00; share Side job 325.00; share Side job 325.00 |
| Named | plan Side job, finished, priced 300.00 by hand; plan Side job, finished; plan Side job, finished; event 9; side to Checking Jan 22; share Side job 300.00; share Side job 325.00; share Side job 325.00 |

### 5.8 One store trip over several envelopes

140.00 on Jan 20: 80.00 groceries, 45.00 household, 15.00 gifts.

| Option | Rows stored |
|---|---|
| A | bill Household 60.00, Household, Checking; bill Gifts 20.00, Gifts, Checking; event 10; side Checking Jan 20; share Groceries 80.00; share Household 45.00; share Gifts 15.00 |
| B, H | plan Household 60.00; plan Gifts 20.00; event 10; side from Checking Jan 20; share Groceries 80.00; share Household 45.00; share Gifts 15.00 |
| C | plan Household 60.00; plan Gifts 20.00; event 10; side Checking Jan 20; payment Checking to Groceries account 80.00, for Groceries; payment Checking to Household account 45.00, for Household; payment Checking to Gifts account 15.00, for Gifts |
| D | plan Household 60.00; plan Gifts 20.00; event 10; line Checking -80.00 Jan 20; line Checking -45.00 Jan 20; line Checking -15.00 Jan 20; line Groceries account +80.00; line Household account +45.00; line Gifts account +15.00 |
| E | plan Household 60.00; plan Gifts 20.00; event 10; side Checking Jan 20; share Groceries 80.00; share Household 45.00; share Gifts 15.00 |
| F | set aside 60.00, Checking (free) to Household; set aside 20.00, Checking (free) to Gifts; event 10; move 80.00, Groceries to outside; move 45.00, Household to outside; move 15.00, Gifts to outside |
| G | row 13 Household, planned 60.00; row 14 Gifts, planned 20.00; row 15 Store, inside row 5, paid 80.00 Checking Jan 20, trip 2; row 16 Store, inside row 13, paid 45.00 Checking Jan 20, trip 2; row 17 Store, inside row 14, paid 15.00 Checking Jan 20, trip 2 |
| I | plan Household 60.00; plan Gifts 20.00; event 10, from Checking Jan 20; share Groceries 80.00; share Household 45.00; share Gifts 15.00 |
| Named | plan Household, open; plan Gifts, open; event 10; side from Checking Jan 20; share Groceries 80.00; share Household 45.00; share Gifts 15.00 |

### 5.9 A loan payment

1,450.00 to the mortgage on Jan 16.

| Option | Rows stored |
|---|---|
| A | transfer Mortgage 1,450.00, Checking to Mortgage; event 11; side from Checking Jan 16; side to Mortgage Jan 16; share the event's transfer 1,450.00 |
| B, E, H | plan Mortgage 1,450.00; event 11; side from Checking Jan 16; side to Mortgage Jan 16; share Mortgage 1,450.00 |
| C | plan Mortgage 1,450.00; event 11; side Mortgage Jan 16; side Checking Jan 16; payment Checking to Mortgage 1,450.00, for Mortgage |
| D | plan Mortgage 1,450.00; event 11; line Checking -1,450.00 Jan 16; line Mortgage +1,450.00 Jan 16 |
| F | set aside 1,450.00, Checking (free) to Mortgage; event 11; move 1,450.00, Mortgage to Mortgage (free) |
| G | row 18 Mortgage, planned 1,450.00, paid 1,450.00 Checking Jan 16 Mortgage Jan 16 |
| I | plan Mortgage 1,450.00; event 11, from Checking Jan 16, to Mortgage Jan 16; share Mortgage 1,450.00 |
| Named | plan Mortgage, finished; event 11; side from Checking Jan 16; side to Mortgage Jan 16; share Mortgage 1,450.00, Checking to Mortgage |

### 5.10 A card purchase and the card's payment

75.00 of groceries on the card on Jan 13, paid off from Checking on Jan 28, on the card on Jan 29.

| Option | Rows stored |
|---|---|
| A | transfer Card payment 75.00, Checking to Card; event 12; side Card Jan 13; share Groceries 75.00; event 13; side from Checking Jan 28; side to Card Jan 29; share the event's transfer 75.00 |
| B, H | plan Card payment 75.00; event 12; side from Card Jan 13; share Groceries 75.00; event 13; side from Checking Jan 28; side to Card Jan 29; share Card payment 75.00 |
| C | plan Card payment 75.00; event 12; side Card Jan 13; payment Card to Groceries account 75.00, for Groceries; event 13; side Checking Jan 28; side Card Jan 29; payment Checking to Card 75.00, for Card payment |
| D | plan Card payment 75.00; event 12; line Card -75.00 Jan 13; line Groceries account +75.00; event 13; line Checking -75.00 Jan 28; line Card +75.00 Jan 29 |
| E | plan Card payment 75.00; event 12; side Card Jan 13; share Groceries 75.00; event 13; side from Checking Jan 28; side to Card Jan 29; share Card payment 75.00 |
| F | set aside 75.00, Groceries to Card money; event 12; move 75.00, Card (free) to outside, for Groceries; event 13; move 75.00, Card money to Card (free) |
| G | row 19 Store, inside row 5, paid 75.00 Card Jan 13; row 20 Card payment, planned 75.00, paid 75.00 Checking Jan 28 Card Jan 29 |
| I | plan Card payment 75.00; event 12, from Card Jan 13; share Groceries 75.00; event 13, from Checking Jan 28, to Card Jan 29; share Card payment 75.00 |
| Named | plan Card payment, finished; event 12; side from Card Jan 13; share Groceries 75.00; event 13; side from Checking Jan 28; side to Card Jan 29; share Card payment 75.00, Checking to Card |

### 5.11 Looking ahead

The next paycheck holds a paycheck of 1,800.00, Electric 120.00, Water 90.00 of which 50.00 is paid
on Feb 6, and 250.00 to Savings.

| Option | Rows stored |
|---|---|
| A | bill Paycheck 1,800.00, Pay, Checking; bill Electric 120.00, Electric, Checking; bill Water 90.00, Water, Checking; transfer To Savings 250.00, Checking to Savings; event 14; side Checking Feb 6; share Water 50.00 |
| B, H | plan Paycheck 1,800.00; plan Electric 120.00; plan Water 90.00; plan To Savings 250.00; event 14; side from Checking Feb 6; share Water 50.00 |
| C | plan Paycheck 1,800.00; plan Electric 120.00; plan Water 90.00; plan To Savings 250.00; event 14; side Checking Feb 6; payment Checking to Water account 50.00, for Water |
| D | plan Paycheck 1,800.00; plan Electric 120.00; plan Water 90.00; plan To Savings 250.00; event 14; line Checking -50.00 Feb 6; line Water account +50.00 |
| E | plan Paycheck 1,800.00; plan Electric 120.00; plan Water 90.00; plan To Savings 250.00; event 14; side Checking Feb 6; share Water 50.00 |
| F | has no way to ask: money set aside names no paycheck |
| G | row 30 Paycheck, planned 1,800.00; row 31 Electric, planned 120.00; row 32 Water, planned 50.00, paid 50.00 Checking Feb 6; row 33 Water, planned 40.00; row 34 To Savings, planned 250.00 |
| I | plan Paycheck 1,800.00; plan Electric 120.00; plan Water 90.00; plan To Savings 250.00; event 14, from Checking Feb 6; share Water 50.00 |
| Named | plan Water, open; event 14; side from Checking Feb 6; share Water 50.00 |

## 6. What each design lets in

Sixteen tries on each, run in the database: fourteen states that would be wrong, and two that ought
to be allowed. `-` is refused by a key or a rule, `none` is a state the design has no way to write
down, and **stored** is a wrong state let in.

| The state | A | B | C | D | E | F | G | H | I | Named |
|---|---|---|---|---|---|---|---|---|---|---|
| Half a transfer | - | - | - | - | - | **stored** | - | - | - | - |
| Half a transfer, recorded as spending | none | - | - | **stored** | - | **stored** | **stored** | - | - | - |
| Two halves of a transfer at two amounts | none | none | none | - | none | none | none | none | none | none |
| Money for no plan | - | - | - | - | - | **stored** | **stored** | - | - | - |
| Money through none of his accounts | - | - | - | **stored** | - | - | - | - | - | - |
| A bill's money that lands in a second account of his | - | - | - | **stored** | - | **stored** | **stored** | - | - | - |
| A plan from an account to itself | - | - | - | - | - | - | - | - | - | - |
| A plan with both ends outside | none | - | - | **stored** | **stored** | none | - | - | - | - |
| A copy of the category that disagrees with the item | **stored** | none | - | **stored** | none | none | **stored** | none | none | none |
| One store trip on two days | none | none | none | **stored** | none | **stored** | **stored** | none | none | none |
| A transfer's money that reaches another account than its plan names | - | **stored** | **stored** | **stored** | **stored** | **stored** | none | **stored** | **stored** | - |
| A transfer's money that leaves another account than its plan names | - | **stored** | **stored** | **stored** | **stored** | **stored** | none | **stored** | **stored** | - |
| The only share of an event taken away later | - | - | - | - | - | **stored** | none | - | - | - |
| A bill filed under an income category | **stored** | **stored** | - | **stored** | **stored** | **stored** | **stored** | - | **stored** | **stored** |
| *Allowed:* a transfer paid in two parts | no | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| *Allowed:* Groceries re-filed under Household, its past with it | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| **Wrong states let in, of 14** | 2 | 3 | 2 | 9 | 4 | 9 | 6 | 2 | 3 | 1 |
| Rows that re-filing writes, one plan with five payments | 2 | 1 | 7 | 6 | 1 | 1 | 6 | 1 | 1 | 1 |

**Named** is the design of section 11: B with the rule it lacked, a transfer's money held to its
plan's accounts at both ends. Today's tables hold that rule, and both designers had given it up. The
judge put half of it back, and the review the rest.

**The one it lets in** is a bill filed under an income category, which would take the bill off his
pay in a report. Today's tables let it in too, and no category in his records holds both. C and H
refuse it, since in them a category is one kind of account or the other. A kind on the category
would refuse it in any of the others. It is left out because nobody has met it.

Several of the others could be closed with more keys. The judge drew A, B, C, E, H and I that way,
and graded each at its stronger form. **Three designs, closed one hole at a time, turn into B:** the
journal needs one amount for each plan and one line for each account; the subtypes need the
direction in the kind and the accounts on the item; the single row needs the plan and its payment
parted.

### More tries on the design named

Run after it was drawn again. Every one came out as it should:

- **Refused:** `way` changed alone on any of the tables that carry it; a share's item, or a
  transfer's account on its share or its side, changed alone; an account dropped from an item whose
  money used it; an item holding money turned from spending into income; a plan holding money
  deleted, cancelled or removed; money recorded for a cancelled plan; one month stored twice, or
  both removed and kept; an amount typed beside one read from the bank line; a bank line of another
  account.
- **Stored:** an item paid from another account from now on, its past left where it was; a month
  with only a note; one transfer that covers two planned ones.
- **Read rightly:** a bill whose bank line alone says how much; one bank line over two events, the
  second taking what is left; a noted transfer that follows its item to another account; a deleted
  month that stays deleted when its paycheck is removed and built again.
- **Let in, and known:** a payment to an account the item used to reach, after it has moved.
- **Refused, and a cost:** the first of three shares taken away, which means renumbering the rest;
  and one event for groceries and cash into savings together, which has to be two.

## 7. The grades

The judge's, given blind, each design at the best form it could be given. **Money** is financial
correctness.

| Design | DRY | SOLID | Normalized | Robust | Maintainable | Future | Money |
|---|---|---|---|---|---|---|---|
| **B. One kind of plan, an empty end is outside** | B | A | B | A | B | B | A |
| H. B's money, far ends as accounts | C | C | B | A | B | B | A |
| I. Both ends on the event | C | B | C | A | C | C | A |
| C. Every payment a stored transfer | C | C | C | B | C | A | A |
| E. A shared table and one for each kind | C | B | B | B | C | B | B |
| A. Today | D | C | C | B | D | C | B |
| D. A stored journal | D | C | D | D | D | B | C |
| F. Pots of money | C | C | C | D | D | C | D |
| G. One row for both | D | D | F | D | D | D | D |

This session's own grades, written before the judge's came, name the same design, and put H and I
next too. They part by two grades in two places: it had graded H's SOLID an A, and G's money a B.
The judge's reasons are the better ones. A second kind of account has no balance, bank or statement,
so whatever reads accounts must leave it out; and a 90.00 bill kept as one row, once paid in two
parts, no longer says that 90.00 was owed.

**These grades are B's, as the judge saw it.** The design named was drawn again afterwards, on what
the review found, and has not been graded again.

**Why B is not all A's.** One word, `way`, is written on several tables so that keys can compare
them. It cannot disagree with itself (section 11), but whoever writes a row must state it, and
whoever reads the tables has to learn why. A store trip that also puts cash into savings takes two
events.

## 8. What decided it

**One plan table, against two (A) or one and two beside it (E).** The facts that differ between a
bill and a transfer are which ends are his. Everything else a plan has is the same fact in both: its
item, schedule, price, paycheck, due date, note, whether it is done. Two tables make every rule
about those facts a rule written twice, and the second copy has been forgotten before (section 9). E
stores the shared facts once, but keeps apart the one thing nearly every reader asks: which account.

**Nothing at the far end, against a second kind of account (H, C).** This is Josh's own idea, so it
was drawn at its strongest and looked at longest.

- Below the item, H and B are the same line for line: the same tables, keys and cash. Calling
  Groceries an account changes nothing about how money is stored.
- It costs something at the item. A mortgage payment goes from checking to the loan and is counted
  as spending on Home. Both ends are his own accounts, so Home cannot be an end, and H needs a
  second column to hold it. What a payment was for is then in one of two places, by kind. That is
  the split he wants gone, moved to a new place.
- An account answers *where*. A category answers *what for*. One trip to one store for groceries, a
  lamp and a gift goes to one place for three purposes.

**A row for each side, against both ends on the event (I).** This was the closest. I is the better
way to say that a transfer has two ends, because one without them cannot be written. But a side has
five facts of its own (its account, its bank line, a day he stated, and the two typed balances it is
or is not in), and what reads them asks by account. I writes each of the five twice. If a side ever
had only one or two facts, I would be right.

**A month is stored only once something has been said of it, and its row holds only that.** Of 635
unpaid rows, 630 say nothing that their item does not. A stored copy of what can be worked out goes
stale, and code must keep it in step. The balance code already works later months out from the item.
This is what step#5221 is already going to build, so the design agrees with the plan there, and goes
one step further: the row's paycheck is not stored either, unless he moved it, and a month he
deleted is a row like any other. It is a separate choice from the other three, and it is best built
after there is one plan table, so that it is built once.

## 9. What already leaned one way, and what it adds

Read only after the judge had answered: `docs/design/event_model.md`,
`from_scratch_architecture.md`, and four papers of 2026-10-23 in the handoffs folder. Nothing in
them overturns the result.

- **A rule given to bills has to be given to transfers again.** Money under a deleted plan was
  refused for bills and let through for transfers until `16d234c61`. Every bill has had to have an
  item since `fec09e323` (2026-12-22), and three open steps (step#1187 to step#1189) are there to
  say the same of transfers. A bill takes several payments by step#6239, and step#7733 is there to
  build it again for transfers.
- **The event model takes the two plan tables as they are.** It gives no reason for there being two,
  and calls a transfer with no item "a gap in the plan tables".
- **One paper proposed "a shared table with two subtypes".** That is E, judged in section 7.
- **The same paper found that today's twin keys store no fact twice.** That is right, and it is why
  A's cost is rules and code written twice, and not money stored twice.
- **Another says to ask this question only after unpaid months stop being stored,** of what is left
  then. It is a fair point about order, and section 12 takes it up.
- **Transfers were rows of the bills table once, and were taken out.** A transfer was then a pair of
  bill-like rows, one for each account, which had to agree in amount and state, and five rules kept
  them so. B is not that. A transfer is one row with two ends, so there is no second row to agree
  with. What it does share with that time is a danger, and section 12 takes it up.

### What other products do

| Product | How it stores a payment | What it shows here |
|---|---|---|
| [TigerBeetle](https://docs.tigerbeetle.com/reference/transfer/), a ledger database | one amount, an account to debit and one to credit | C's payment. It has no plans, categories or bank lines |
| [Firefly III](https://docs.firefly-iii.org/explanation/data-classification/what-to-use/), a household budget | every payment runs between two accounts, with shops as "expense accounts" and employers as "revenue accounts" | Josh's idea, built. It still needs categories and budgets as labels of their own |
| [YNAB](https://github.com/ynab/ynab-sdk-python/blob/main/docs/TransactionDetail.md), a household budget | an account and a category; a transfer is two rows that name each other | A category as a label. Its transfers are what Shekel's used to be |

Firefly III is the useful one. It is the only one of the three that is both a budget and built on
this idea, and in it "what for" is still a label beside the two accounts.
[Its first tables](https://github.com/firefly-iii/firefly-iii/blob/main/database/migrations/2016_06_16_000002_create_main_tables.php)
also give each account's row an amount of its own, which is D.

## 10. Josh's reasons, one at a time

| What he said | Does it hold? | Why |
|---|---|---|
| "My general leaning is that transfers and bills should be handled the same way." | **Yes.** His strongest reason | They share their item, schedule, price, paycheck, note and state, and each is kept twice today |
| "I'm considering doing away with the distinction between them entirely." | **Mostly.** | Two sets of tables and code can become one. That a payment touched one of his accounts or two stays true, whatever it is called |
| "... so that every payment is a transfer between accounts." | **As a plan, yes. As two accounts, no.** | Every plan runs from somewhere to somewhere. But a Groceries account would have no balance, no bank and no statement, and the mortgage would still need a separate label for Home |
| "This would make the financial calculations more robust by enforcing the matching legs like the transfer already do." | **No.** | What makes a transfer safe is that one amount is stored, not that two are compared. A bill's second leg would be the same number copied, and nothing outside Shekel could show it wrong |
| "I believe that is how double-entry ledgers work." | **Yes, for the report.** | A ledger shows each amount at both ends. Shekel's reports already do, worked out from the one amount: `$118.25` out of checking is `$118.25` into Electric |
| "I already want to combine them so that every transaction is also an envelope." | **Yes, and it needs none of this.** | A payment names a plan of any kind already. step#6376 builds it. With one plan table its rule reaches every plan |
| "It might be a second phase after every payment is an envelope." | **Either order works.** | They touch different things: his is a choice on the item, this is where items are kept |
| "Having one model for everything would be a simpler model." | **For plans, yes.** | One table, one set of rules. Making categories accounts as well adds a table and a second label, and takes nothing away |
| "I'm not even sure how outside money is added like my paycheck." | A question | A paycheck is an event with one side, checking, and it names the paycheck plan. `$1,812.40` reaches checking, and nothing has to be taken from anywhere. A report shows the other end as Pay, his category for it |

**What he asked for on 2026-12-30, the advantages and disadvantages of making everything a
transfer:**

- *Advantages.* One kind of plan. No empty end. The ledger is the payments read twice. A trip with
  cash back can be one event.
- *Disadvantages.* A second kind of account that every screen about real accounts must leave out. A
  second label for loan payments. In the forms where each payment names its far account, filing
  Groceries under another category rewrites every payment ever made from it.
- *What one plan table gives of these:* the first advantage, in full. The third is there already, in
  the reports. It does not give the second or the fourth: an end stays empty, and a trip with cash
  back is two events.

## 11. The design named

B, with three things settled: a transfer's money is held to its plan's accounts at both ends
(today's rule, kept in a new form); prices and accounts are kept by date on the item (today's rule,
kept); and a plan's row holds only what somebody said of that month.

```text
items           name, category (may be empty), from account, to account, way
                  at least one end filled; the two differ; way is worked out from them
item accounts   item, from or to, account            every account the item uses or has used at that end
ended accounts  item, from or to, until this day, account                one table, not two
prices          item, from this day, amount                              one key, not two
schedules, merchant rules                                                one key each to the item
beside an item  only what one kind has: an envelope's leftover answer, a loan's or a card's payment
                  settings, the goals a transfer saves to

plans           item, way, place in the schedule, state,
                his own price, his own date, his own paycheck, note, day closed
                  one row for each place in a schedule, and only where something was said

events          way, day it happened, words, who recorded it
sides           event, from or to, account, bank line, stated day, in this balance, after this one
shares          event, plan, item, payment or purchase,
                amount, or the bank line it takes the rest of;
                a transfer's alone: the account it leaves, the account it reaches
```

Each table also holds its owner's id, and the keys carry it, as they do today.

**What was built and run.** All of the above but the owner's id, who recorded a payment, the
merchant rules, the goals, and the loan's and card's settings. Those hang on one row each, and move
as they are. A schedule was drawn as a first day and a step; the real one stays as it is. Every
example and try of sections 5 and 6 was run on it.

### Run on real rows

A private copy of production was moved into it with every rule switched on, and read back:

| What | Today | In the design | Different |
|---|---|---|---|
| Rows for plans, deleted months among them | 1,144 | 414 | |
| Plans not hidden: item, paycheck, day, state, price of its own, note, day closed | 1,043 | 1,043 read back | 0 |
| The accounts of those plans, which no plan row stores | 1,205 | 1,205 read back | 0 |
| Sides of payments: account, bank line, days, balances, amount | 672 | 672 | 0 |
| Totals by category and paycheck | 217 | 217 | 0 |

A cent planted in one payment and a wrong account planted on one item were both seen.
**Not compared:** the amounts still planned, which the app works out from prices, pay and card terms
(section 15 does), and what production has none of (section 15 again).

### A plan's row holds only what was said

A month nobody has touched has no row. Its amount, account and day come from its item, and its
paycheck is the one that day falls in. Once he pays it, moves it, prices it, notes it, cancels it or
deletes it, it has a row, holding that and nothing else.

- **An account cannot go stale on it,** since it has none. Today a noted month stays behind on the
  old account when its transfer is moved (step#6577, and two findings of step#4813).
- **A month cannot be both deleted and kept,** since one place in a schedule has one row. Today the
  two are in different tables.
- **A deleted month stays deleted when its paycheck is removed and built again,** since its row
  names no paycheck. That is why it was given a table of its own (step#5217), and it is no longer
  needed for it.

### How `way` holds the rules

`way` is `out`, `in` or `between`. The database works it out on the item, and keys carry it to the
plan, the event, the side and the share. So:

- a transfer's event must have both sides, and a bill's just its from side;
- money can only name a plan that goes the same way;
- an envelope's settings can only sit beside an item that goes out;
- an item that holds money cannot be turned from spending into income under it.

The word is the same kind of thing as the owner's id: written on several rows so that keys can
compare them, and unable to differ. It works because it never changes. A category does change, which
is why C and D, which copy one, must rewrite every payment when he files something elsewhere.

### How a transfer's money is held to its accounts

Its share names the account the money leaves and the one it reaches. Each must be on the item's list
for that end, and each must be the account of the event's own side. So money planned for the
mortgage cannot land in savings and still mark the mortgage paid. This is ruling#847's rule in a new
form. That ruling held the money to the transfer's own two accounts; this holds it to those the item
uses or has used.

### One rule for what is still planned

What a plan has still to move is what was planned less what has moved, never below nothing, and
nothing once it is finished, cancelled or deleted. It is one rule for a bill, an envelope, a
paycheck and a transfer. It is what step#6239 is building for bills now.

### What it does away with

- `budget.transfers`, `budget.transfer_templates`, `budget.transfer_ended_accounts`, and with
  step#7837 `budget.deleted_occurrences`, which Josh is asked about once more before it goes.
- The event's own key to a transfer, the two keys from a side to a transfer, and the columns that
  say which of the two kinds an event is (`is_transfer`, `transfer_deleted`). Two helper columns
  stay, now read from `way`: they are how a key demands both sides of a transfer.
- Eight pairs of keys, each pair pointing at one kind or the other, become one key each.
- `transfer_legs`, which makes a transfer answer what a bill answers, for everything but the two
  ends.
- The state "a transfer with no item", and three steps written to end it.
- The mark that hides an archived item's months. Its item says when it was archived.

### What stays code, or a check as a save ends

- Money that moved knows some day; a day he stated is not before the day it happened; a transfer
  that is all of a bank line at both accounts is one amount; a bank line's payments come to the
  line. Each compares several rows, and today's checks and keys carry over. That a transfer holding
  money is marked Paid goes when step#7733 is built.
- Which of its accounts a transfer is recorded with. The database takes any the item has had at that
  end; the code takes the one it has on that day.

### Left to whoever builds it

- **How fast an untouched month is worked out was not measured.** The balance code already does it
  for the months past the last saved paycheck. The step that stops saving them (step#5221) has to
  measure it.
- **Does a repeating item's paid past move when he files it elsewhere?** Today a one-time item's
  does and a repeating item's does not. With the category on the item alone it would. He has only
  ever re-filed one-time items. If past reports must stand still, the category is kept by date, as
  the price and the accounts are.
- **What only one kind of plan row has.** A bill's has four such columns (what it was carried into,
  what paycheck it comes out of, its one-paycheck answer about money left over, and a flag worked
  out from its state). A transfer's has four (two about typed balances, two about goals). The steps
  already planned remove some; the rest sit beside the plan as the item's do.
- **One month planned from another account than its item.** The app has one way to it today: a bill
  moved to another account asks whether a month changed by hand should stay behind. No row is so. If
  he wants it kept, it is one more thing said of a month, and one more column.
- **One row is called something its item is not.** Of 1,143 rows, one has a name of its own. The
  design has no place for one, so that row's name is kept as its note, or it is given an item of its
  own.

## 12. The strongest case against it

**A forgotten question would count a transfer as spending.** This is the most serious one. Today,
code that reads bills cannot meet a transfer: they are in another table. Forgetting transfers leaves
them out. With one table, code that forgets to ask which way a plan goes gets the transfers too, and
the card's payment is counted as spending on top of the purchases it pays for. Shekel has been
there: when a transfer was two rows of the bills table, every reader had to leave them out by hand.

*The answer:* the danger is real, and the design must close it. A reader asks for a *kind*, never
for the table. The two names the code uses today, a bill and a transfer, can stand on one table, and
the database library then adds "which way" to every query for one of them (tried in a scratch
script). Asking for all plans at once has to be written out. That is a rule for the build, with a
lint check beside it, and it is a fence: it guards something the two tables make impossible today.

**An empty end carries a meaning.** Empty can mean "outside" or "somebody forgot", and this
project's habit is that a column is filled.

*The answer:* it cannot be both. One end is always filled, `way` is read from which, and a plan with
neither is refused. Giving the empty end a name (H) was drawn, and moves the trouble to the label.

**`way` is written on seven tables, and a transfer's account on its item's list, its side and its
share.** The project's own rule is that where two places must agree, one of them should go.

*The answer:* neither can be changed alone, so there is nothing to keep in step. But whoever writes
a row must state it, and the tables take explaining. That is why the design was given a B and not an
A.

**It accepts a payment to an account the item used to reach.** Move a savings transfer to the card,
and the database would still take money sent to savings under it. Today's key refuses that for a
month already moved.

*The answer:* it is the price of storing no account on the month, which is what goes stale today.
The code takes the item's account on the day, and no page lets one be picked.

**Planned steps remove part of the doubling anyway.** step#5222 deletes both generators, 3,642 lines
of the twins. step#6538 changes one rule that bills and transfers already share. After them the case
is smaller, and nobody has measured by how much.

*The answer:* it is smaller, not gone: two row services, two sets of pages, eight pairs of keys, and
every later rule. And the steps that remove it are themselves written for two kinds of plan today.

**A trip that mixes kinds is two events.** Groceries and `$20.00` cash into savings in one trip
takes two, tied by one bank line. C would store it as one.

*The answer:* his records hold no way to count these, since the app has never offered one. If it
became common, only the payment half would change.

**It moves everything and shows him nothing.** Every figure is meant to come out the same.

*The answer:* that is true, and it is a question of cost and order, not of which design is best. It
is taken in section 16.

## 13. What reads and writes a plan today

Counted at `ef3cee20b`, whose code in `app/` is `dev`'s of 2026-12-30. In `app/`, names are resolved
through each module's own imports, so a word in a comment is not counted. The scripts are kept with
this card's working files, outside git (`census.py`, `census_attrs.py`, `census_rest.py`).

| Place | Count | A, today | One plan table (B, C, D, H, I) | E, a table per kind beside it |
|---|---|---|---|---|
| Modules of `app/` naming a plan or item table, of 982 | 231 | stay | every one is edited once, to the one name | every one is edited |
| ... naming only bills' tables, only transfers', both | 79, 76, 76 | stay | the last 76 lose one of two arms | most keep both arms |
| Places that make a plan row or an item | 15 | stay | 15, all of one table | 15, of two tables each |
| Columns of the four tables read in a query | 361 | stay | re-pointed; the account becomes an end | re-pointed; an account needs a join |
| Queries on the four tables | 90 | stay | a pair becomes one | a pair becomes one, with a join |
| Tests of which kind a thing is | 125 | stay | a question of table goes; a real one becomes a question of `way` | stay |
| Calls that turn a transfer into a plan-shaped thing, or back | 143 in 72 modules | stay | go | go for the shared facts, stay for accounts |
| Reads and writes of a plan's columns through a typed name | 945 and 54 | stay | re-named where the account is read | re-named |
| Lines of page templates that ask whether a thing is a transfer | about 20 | stay | a real question becomes one of `way` | stay |
| Scripts that name a plan table in SQL | 5 | stay | re-pointed | re-pointed |
| Python files under `tests/` that import one, of 2,465 | 632 | stay | most through the shared builders | the same |

The reads and writes through a typed name are a lower bound: only a parameter whose type says it is
a plan, or a name made from one, was followed.

**Some of the 125 tests ask a real question**, and one table does not remove it: a payment to a card
is not spending (`spending_analysis.py`), a loan's payment has a payoff, only an envelope takes
purchases. Each becomes a question about the plan's ends, or about the account at one. The others
ask only which table to look in, which service to call or which word to print
(`cash_ledger/_rule_answers.py`, `line_start.py`), and have nothing left to ask. How many are of
each sort was not counted.

**What is written twice today**, each its own twin's double: two row services (`transfer_service`,
9,777 lines, and `transaction_service`, 3,163), two generators (`recurrence_engine`, 2,787, and
`transfer_recurrence.py`, 855), two route packages for rows (4,652 and 4,705), two tables of ended
accounts, and three tables that hold a key to each kind of item and leave one empty (schedules,
prices, deleted months). 982 lines (`transfer_legs`) exist to make a transfer answer what a bill
answers. These sizes are what is there, not what would go: a loan's and a card's payment keep their
own rules.

## 14. The open steps on the same ground

What each option does to each. "One table" is any of B, C, D, H and I.

| Step | Under A or E | Under one table |
|---|---|---|
| step#1186, a typed identity so bill 5 is never transfer 5 | still needed | **nothing left to build**: one table has one 5 |
| step#1187, step#1188 and step#1189, every transfer has a definition | still needed | built once, as the plan's key to its item, for both kinds. What is left is the ad-hoc door's deletion and the test builders |
| step#4559, nothing may name an archived account | two sets of doors and two rules | one rule on two ends |
| step#5903, no plain bill on a loan account | a trigger over bills, their items, accounts and account types | still a state to refuse: a plan with one end on a loan and the other outside. One rule on one table's ends |
| step#5968, a one-time item goes with its last line | a trigger and its twin | one trigger |
| step#5220, every page action names an occurrence with no row | 20 routes, 13 and 7, and two functions that make the row | one address and one function. Built after, it is written once |
| step#5221, unpaid months are no longer saved | two changeovers | one. The row's paycheck and the deleted months' table go after it (step#7837) |
| step#5222, the code that kept saved copies in step goes | two generators deleted | the same. Neither is folded first |
| step#1172, the stored due date goes | on two tables | on one |
| step#6239, a bill takes several payments | no change: it is being built now | its rule for what remains becomes every plan's |
| step#7733, a transfer takes several payments | still needed | **much of it is step#6239's rule, already there**. The key that allows one goes with the event's transfer. What is left is the loan's and card's own part |
| step#6240, acts that differ for a purchase and a payment, and one deposit for several items | settled on 2027-01-01 with nothing built: each item keeps an event of its own | the same |
| step#6376, every expense is an envelope | no change | the rule holds for every plan. Which settings an income or a transfer offers is still that step's |
| step#6237's followers step#6238 and step#6241, the bank's day and the day it happened | no change | no change: they are about a side and an event |
| step#6537, a payment counts in the paycheck it was made in | built on 2027-01-02 with nothing stored: one rule over the day it was paid, both kinds alike | no change |
| step#7088, one store trip over several envelopes | no change | no change: the shares are there |
| step#7089, money moves between envelopes | no change under A, B, C, E, H and I | the same. Under F it is what F is made of |
| step#6532, a name is used once | it adds for bills what transfers have already | the two rules become one |
| step#6534, step#6535 and step#6539, money left over moves on, and is let go | about bills and envelopes alone | no change: built before or after, it is written once |
| step#6538, unpaid items move on by themselves | one rule (`unpaid_item.py`) that both kinds share already | no change |
| step#6208, a form sent twice makes a second bill | a bill's half and a transfer's half | the transfer's half goes with the ad-hoc transfer (step#1188 and step#1189) |
| step#6577 and step#4813, a month left behind on its old accounts | still needed | **the fault has nowhere to be**: a month stores no account. Two of step#4813's three findings are this; the one about a card stays |
| step#6417, a change of "Funded from" moves no saved bill | what is saved goes with step#5221 | the same |
| step#7567, a transfer to savings is counted as spending | still needed | still needed: which transfers are spending is a question of meaning, and the design does not answer it |
| step#6728, no transfer out of a card or loan | each door | one rule on the from end |
| step#4554, what a definition owns has one reading | two kinds of settings | one |
| step#2236, a merchant rule names its definition by key | no change | no change; the key is to the one item table |
| step#2280, a paycheck's name is stored once | no change | no change |
| step#2254, an account's kind is one value | no change | no change, and the plan's ends can ask it |

## 15. The stages, and how every figure is compared

Each stage is a release that can stand on its own. None should move a figure.

| Stage | What is done | What proves it |
|---|---|---|
| 0. First | step#6239 lands, which is changing how money names its plan now. step#6532, step#6534, step#6535, step#6538 and step#6539 go ahead of this work too: they are about bills and envelopes, or change one rule both kinds share, so nothing in them is written twice | their own release checks |
| 1. One item table (step#7835) | the 27 transfer items join the 149 others, and the keys that come in pairs become one. The ad-hoc transfer has gone first (step#1188), and every plan has an item, which is step#1189's work | the rows and the figures, below |
| 2. One plan table (step#7836) | the 162 transfers not hidden join the 881 other rows. A share names every plan, and the event's own key to a transfer goes. A transfer's money is held to its item's accounts. The rule for what is still planned becomes every plan's | the same |
| Then | step#7733, step#5220, step#5221 and step#5222, each written once | their own release checks |
| 3. Only what was said (step#7837) | once step#5221 has stopped saving months nobody touched, a plan's row comes to hold only what was said of it: its paycheck where he moved it, and a deleted month as a state of its plan | the rows and the figures, below |
| 4. One set of code (step#7838) | what is still written twice is folded, a group at a time: the acts, the pages, the readers. The two generators are not among it, since step#5222 has deleted them. The two class names stand on the one table until the last group is done | the same after each group, and no change to the tables |

Stage 4 can be done in pieces beside other work.

### Every stored row

Each stage is run on a copy of production made the same day. Then:

- every old row has exactly one new row, and every new row came from exactly one old one, counted
  both ways;
- **but for the months an archive hid,** which get none. Each is shown to hold nothing anybody said,
  as all 100 do today: no money, note, price of its own or moved paycheck;
- every column of an old row is either equal on its new row, or on the list of columns that go. Each
  on that list is shown to be said elsewhere before it goes: a row's category, direction and account
  equal its item's in all 1,143 rows today, and a stage stops if one does not;
- **made-up rows fill each column production leaves empty.** No transfer in his records has a goal,
  a note or an answer about a typed balance; no item has changed accounts. A copy of production
  proves nothing about moving those;
- transfers get new numbers, since bill 5 and transfer 5 both exist. The map of old to new is kept
  in the database. The audit log names a row by its table and number, and without the map the
  history of every transfer would lose its subject;
- the way back is run too, and gives the first copy again.

### Every act

A copy where nothing is pressed cannot show a fault in the code that writes. So
**every act is pressed on both versions, on the same copy, and the rows each writes are compared**:
mark paid, undo, a price typed, a month moved, noted, cancelled or deleted, an item moved to another
account, a bank line matched and let go, for a bill, an envelope, a paycheck, a transfer, a loan's
payment and a card's.

### Every figure

`tools/rehearsal/figures.py` works out every figure the app shows, before and after, on the same
copy: each account's balance on each day, each paycheck, each cell of the grid, each report, each
loan and card, what the bank agrees with. `tests/figures/` holds the fifteen kinds. Two things are
needed for this work:

- a figure named by a transfer's number is matched through the map;
- a change is planted in each kind first, to prove that the comparison sees one. `planted.py` does
  this today, and gains one for a transfer read as a bill, which is the danger section 12 names.

**The right result is no difference at all**, to the cent. One that appears is a fault in the stage,
or a fault in today's app that it brought to light. Either way it is traced before the stage goes
out, and Josh is asked if a real balance would move.

## 16. What it costs

Kept apart, and weighed only after the design was named.

**An estimate, not a count: 5 to 12 sessions as they now run, of which the first two stages are 3 to
6.** It is judged from the nearest thing this project has done, the money tables (step#6237):

- its five pieces were sized at 14 sessions in all;
- they took five, one each, between Dec 27 and the morning of Dec 30, 2026. A session now goes on
  until its card has landed, so the old sizes count something shorter;
- this is wider. About 96 modules and 132 test files named the old money table just before it was
  replaced. 231 modules and 632 test files name a plan or an item table.

In the tracker's older unit it is 12 to 18.

**What it saves.** Only four open steps would be built for two kinds of plan and then folded:
step#7733, step#5220, step#5221 and step#5222, sized 13 between them. Beside those, step#1186 has
nothing left to build, step#1188 goes just before stage 1 and step#1189 becomes part of it,
step#6577 and two of step#4813's three findings have no fault left, and step#4559, step#5903 and
step#5968 are each built once. How many sessions that is has not been measured. It may not be as
many as the work costs. What it is for is every later rule about plans, which is then written once.

**What going first costs.** Those four of the 41 open steps of "Know what needs doing" wait for
stages 1 and 2. So do four behind them in "See the future as it will really be" (step#1083,
step#1148, step#6416 and step#6417) and six in "A foundation that lasts". The rest go on. Nothing on
the screen changes meanwhile.

**What waiting costs.** The four are written for two kinds, and stage 4 has that much more to fold.
Five steps that were waiting for this answer (step#1186, step#1188 with step#1189, step#4559,
step#5903 and step#5968) are built as they are written, for two kinds, or go on waiting.

## 17. What would change the answer

| If this were so | Then |
|---|---|
| Only one or two facts were ever kept about a side | I's event, with both ends on it |
| Every category needed a balance or a statement of its own | H, with categories as accounts |
| Trips that mix kinds were common, and he wanted each shown as one event | C's payments, for the money half |
| He stopped planning ahead, and spent only from what is already set aside | F's pots |
| Transfers never needed a category | H and B would be nearly even |

One friend who owes him money is none of these. That is one more account of his own, and B holds it.
