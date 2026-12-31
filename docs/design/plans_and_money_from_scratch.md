# How plans and moved money are stored, designed from scratch

Research for step#7707, 2026-12-30. Nothing is built by it. Every dollar figure in it is made up.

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

The judge also found faults in what it was handed, and they are mended here: one try had passed two
designs it should not have, and two tries were missing.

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
| Unpaid rows that stand in a schedule and hold nothing anybody said of them | 630 of 635 |
| Events, sides and shares of money that moved | 627, 672, 627 |
| Events holding more than one share | 0 |
| Bank lines that cover two or three events (one deposit for several paychecks) | 11 |
| Payments, not transfers, made from another account than their plan names | 95 of 582 |
| Transfers with a bank line on both sides, and of those the ones on two days | 18, 10 |
| Categories, those used by a transfer, and of those the ones bills use too | 33, 6, 3 |
| Categories used for both income and spending | 0 |
| Loan payments that carry a category, and card payments that do | all, none |

Four things follow, and none favours an option by itself:

- **A plan's row repeats its item.** Name, category, direction and account are written on both, and
  they have parted once in 1,143 rows, in a name. That is not proof they never would: filing a
  repeating bill under another category leaves its paid months under the old one
  (`app/services/definition_edit.py`), and Josh has only ever re-filed one-time items.
- **Nearly every unpaid row says nothing its schedule does not.** The balance code already works
  further ones out with no row (`app/services/balance_at/_definition_walk.py`).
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

Nine whole designs follow. Each is written as real tables with the ten examples in it, and each
gives the same balances (section 5). An `item` is a thing he plans; a `plan` is that item in one
paycheck. Each plan is drawn with the amount planned beside it, to keep the drawings short. In all
of them the price belongs to the item, by date, and a plan holds one only where he typed it.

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
  aside names no paycheck, so the two years ahead cannot be worked out from it.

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
somebody has said something of it: paid it, moved it, priced it by hand, noted it, cancelled it.
Section 8 answers which.

## 6. What each design lets in

Fourteen tries on each, run in the database: twelve states that would be wrong, and two that ought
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
| A transfer's money in another account than its plan names | - | **stored** | **stored** | **stored** | **stored** | **stored** | none | **stored** | **stored** | - |
| The only share of an event taken away later | - | - | - | - | - | **stored** | none | - | - | - |
| *Allowed:* a transfer paid in two parts | no | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| *Allowed:* Groceries re-filed under Household, its past with it | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| Rows that re-filing writes, one plan with five payments | 2 | 1 | 7 | 6 | 1 | 1 | 6 | 1 | 1 | 1 |

**Named** is the design of section 11: B with the one rule it lacked, a transfer's money held to the
account its plan names. Today's tables hold that rule, and both designers had given it up. The judge
put it back.

Several of the others could be closed with more keys. The judge drew A, B, C, E, H and I that way,
and graded each at its stronger form. **Three designs, closed one hole at a time, turn into B:** the
journal needs one amount for each plan and one line for each account; the subtypes need the
direction in the kind and the accounts on the item; the single row needs the plan and its payment
parted.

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

**Why B is not all A's.** One word, `way`, is written on four tables so that keys can compare them.
It cannot disagree with itself (section 11), but whoever writes a row must state it, and whoever
reads the tables has to learn why. A store trip that also puts cash into savings takes two events.
