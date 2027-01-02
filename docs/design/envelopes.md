# Envelopes: what happens to planned money that is not spent

An **envelope** is money planned for one thing in one paycheck. This document says how an envelope
fills, what ends it, where the money left over goes, and how an unpaid item comes to be in the
current paycheck. **It describes the end, not today's code**: where it says "today" it means what it
replaces. It answers P-4 of `docs/audits/bank_import_redesign/README.md`. Sections 10 and 13 say
what is built.

It rests on the owner's rulings of 2026-12-23 (ruling#6446, ruling#6448, ruling#6458, ruling#6503,
ruling#6516) and on Decisions 1 to 20, which are comments on step#1101 and hold the options turned
down and why. Where a later Decision corrects an earlier one, this document states the result. It
stands on `docs/design/event_model.md`: money that moved is an event with sides and shares, recorded
apart from the plan. Section 11 lists what it changes there.

**The steps that build it are the tracker's**, under step#6529, and Decision 20 gives their order.
The question in section 8 is step#6528. A step that changes this design edits this file in the same
pull request.

Every amount and day in an example here is made up. The paychecks in the examples start on Dec 3,
Dec 17, Dec 31 and Jan 14.

## 1. The design in one page

**What the owner can do.**

- Set, on each expense, what normally happens to money left over: **back to checking**,
  **carries over**, or **unpaid until paid**. They set it whenever they like, and every expense has
  a starting value (section 10).
- Choose "back to checking" or "carries over" for any single paycheck, before or after payday. The
  setting does not change.
- Press **Finish** to stop holding money back early, and undo it.
- Move one item to another paycheck, as today.

**What the app does by itself, with no button.**

- Anything unpaid is in the current paycheck from payday on: expenses, income and transfers alike.
- Money left in an expense that carries over joins its next plan, or waits where the owner sees it
  until there is one.
- Money left in an expense that goes back is let go once the bank's statements have caught up.

**Nothing is written on payday.** The app has no scheduler, and none is needed: each answer is
worked out, on every read, from what is stored and what day it is. So a late bank line, a corrected
purchase or a removed import puts every later figure right with nothing to repair.

**Overspending never comes off the next paycheck.** The overspent money has already left the
balance.

**Carry Forward Unpaid has nothing left to do**, and goes.

## 2. What is stored, and what is worked out

| fact | its one home |
|---|---|
| what normally happens to an expense's leftover money | a dated series on the definition, beside its price series: the first answer, and each change dated on the first day of the paycheck it starts from |
| the owner's choice for one paycheck | the item in that paycheck: definition, scenario and pay period. It says "back to checking" or "carries over"; empty means "the setting" |
| Finish, on an expense that carries over or goes back | the same row as that choice, as a fact of its own |
| the paycheck an item is planned for | the plan's pay period, written when it is planned and by the owner's own move, and by nothing else. Empty on a transfer made from a bank line, which nobody planned, until the owner moves it |
| the paycheck the owner put a purchase in | the share, `counts_in`; empty when they did not say |
| where a payment stays when its item is moved afterwards | the share, `left_in` (section 5) |
| a one-off's due date | the plan; empty when the owner gave none, as on a transfer made from a bank line. One given its payday holds it, so the two can be told apart (step#6536) |
| open, closed or cancelled | the plan. A bill's closing belongs to the payment that did it, and goes with it |

**Worked out, and never stored:** what was spent, what is left, what is passed on, whether a
paycheck is complete, which paycheck an unpaid item is in, and which paycheck a payment counts in.

**The day an item with no due date shows is worked out too**, by one function
(`app/utils/due_days.py`): the first day of its paycheck, or, on a card, the day it was added where
that is later. It answers no date of any schedule, so its paycheck holds one of it. Off a card, a
move leaves it following its paycheck, and keeps a day that was given. On a card a move goes by
ruling#2976, whether or not a day was given: a bill whose day has passed keeps that day, written on
it as it moves, or the card would count it again; a bill dated ahead, and an extra payment, take
their new paycheck's. Once the item repeats, the day it showed becomes its due date.

**On its edit card the Due Date box holds the item's own date** (step#6885), the day given or the
day a move wrote on a card's bill as above: empty where it has none, with the day it shows beside
the box's name. Emptying the box takes the day back, and the item follows its paycheck again by the
same rule a move takes, so on a card it comes on today. A bill whose day has come on a card keeps
it: the browser does not let the box be emptied, and the save refuses it.

A month of a repeating item with no saved row (step#5221) has the paycheck its schedule gives it.

**The setting and the choice are two facts.** One is "what this expense normally does", the other is
"what I want this paycheck". Kept as one series, changing the setting would undo a choice, or a
choice would come back to life after the setting changed (Decision 4 has the figures).

**The setting is dated** so that changing it leaves the past alone. As one current value, turning
Gas from "back to checking" to "carries over" would bring back what every past paycheck of Gas had
left.

**A change of the setting is kept by its date, not by a paycheck.** A paycheck reads the latest
change dated on or before its own first day, so re-creating future paychecks drops none of them. The
date is the first day of the paycheck it starts with, so when that paycheck is paid on another day
the change's date moves with it (step#6852, `PaydayMove.day_taking`): Jun 19's, paid Jun 18 before
the holiday, starts Jun 18. When how often they are paid changes, no new paycheck is the old one,
and the date stays. A later schedule change can then bring one change to the next one's day or past
it, and that one alone is dropped: the next is the owner's last word.

**The choice names a paycheck, so it goes with it.** A schedule change that would drop one asks
first, as it does for a row the owner moved (`app/services/pay_period_gates.py`,
`count_discardable_items`).

**Only expenses have the setting.** Income and transfers are always unpaid until paid, a transfer
with no definition included.

## 3. The three settings

| | while its paycheck runs | once the paycheck ends |
|---|---|---|
| **back to checking** | what is not spent is held back | held where it is until the statements cover it (section 6), then let go |
| **carries over** | the same | in the next paycheck at once: it joins the item's own plan there, or waits there until the item has one |
| **unpaid until paid** | what is not paid is held back | in the current paycheck, as an item of its own, however long it takes |

- **Two unpaid bills are never pooled.** December's Electric at $120.00 beside January's at $130.00
  is two items, each with its own amount and due date. Pooled, paying January's would record
  $250.00.
- **Money that carries over is pooled.** What is left is one figure for the item in a paycheck,
  whatever plans it came from.
- **The setting says how money is held, and a paycheck's choice only where what is left goes.** So a
  choice never changes how much is left, and there is no choosing "unpaid until paid" for one
  paycheck. On an item that is unpaid until paid, choosing "carries over" changes nothing: what is
  left waits already.
- **A bill reads the choice of the paycheck it is planned for**, never of the one it waits in, which
  may hold a bill of its own.
- **An expense set to go back never moves**, untouched or not. The owner confirmed this for a
  paycheck with no gas bought at all.

## 4. The one rule for money left

For an expense that carries over or goes back, walk its paychecks in order. In each paycheck:

```text
planned = what came in from the paycheck before + the item's own plans here
left    = the larger of $0.00 and (planned - what was spent here)
left    = $0.00 if the item is finished here
```

- A paycheck passes `left` on only once it has **ended**, and unless its answer, the choice or else
  the setting, is "back to checking".
- A plan shares its money by the setting of the paycheck it is planned for. If the setting became
  "unpaid until paid" while money waited, that money goes on waiting as one line of its own, beside
  the bills and never joined to one.
- What was spent here is every share of the item that counts here (section 5). A refund is a
  negative share, so it raises what is left.
- A cancelled plan adds nothing and is not joined: money from before goes on waiting beside it.
- **A plan moved after part of it was spent is in two parts.** What was spent on it in an earlier
  paycheck, up to its amount, is planned there, and the rest is planned here. With
  $40.00 come in, $100.00 planned and $60.00 spent, moving the plan on takes $40.00 with it, and the
  $40.00 that came in passes on by itself: $80.00, as before the move.
- **Finish lasts** until the item's next open plan in a later paycheck. So a $30.00 refund in
  January on a Christmas finished in December is not held until next Christmas.
- **What is left is held on the account the item has in that paycheck.** Changing an item's account
  takes money waiting along, as it takes an unpaid month (ruling#5375). What was spent stays on the
  account it was spent from.

For an item that is **unpaid until paid**, each plan stands alone:

```text
left  = the larger of $0.00 and (its amount - its payments), or $0.00 once it is closed
where = the later of the paycheck it is planned for and the current one
```

Where the choice for the paycheck it is planned for is "back to checking", it does not wait: it is
held there and let go as section 6 says.

Refunds are left out of its payments. Counted, a $20.00 refund would make a bill paid in full $20.00
unpaid again.

**One function answers both**: for an item and a paycheck, what was planned, spent and left there,
and which plan each part belongs to. Every reader asks it, or one of the two rules it is built on
(section 9).

**The current paycheck** is the one holding the owner's day. An item moves on payday itself, not the
evening before. The day its money is forecast to leave does not change: its own day, or tomorrow
when that has passed (`app/utils/plan_landing.py`).

### Worked

Checking holds $2,000.00 on Dec 3. Each paycheck plans Gas $80.00 (back to checking) and Allowance
$100.00 (carries over). Dec 3's also has Electric $120.00 (unpaid until paid). The forecast is for
Dec 30, the last day of the second paycheck.

| day | what happens | checking | held in Dec 3's | held in Dec 17's | forecast |
|---|---|---:|---|---|---:|
| Dec 3 | start | 2,000.00 | Gas 80, Allowance 100, Electric 120 | Gas 80, Allowance 100 | 1,520.00 |
| Dec 8 | Gas $50.00, Allowance $60.00, Electric $70.00 as part of it | 1,820.00 | Gas 30, Allowance 40, Electric 50 | Gas 80, Allowance 100 | 1,520.00 |
| Dec 17 | payday; statements reach Dec 14 | 1,820.00 | Gas 30 | Gas 80, Allowance 140, Electric 50 | 1,520.00 |
| Dec 21 | statements reach Dec 21 and show $28.00 of gas made Dec 15 | 1,792.00 | none: Gas had $2.00 left, let go | Gas 80, Allowance 140, Electric 50 | 1,522.00 |
| Dec 22 | the rest of Electric is paid | 1,742.00 | none | Gas 80, Allowance 140 | 1,522.00 |
| Dec 23 | Allowance $150.00: over by $10.00 | 1,592.00 | none | Gas 80 | 1,512.00 |

Removing the Dec 21 import puts the $28.00 back in checking and holds Gas's $30.00 again. Allowance
in Dec 31's paycheck is $100.00, not $90.00.

## 5. Which paycheck money that moved counts in

The first of these that applies:

1. `counts_in`, the paycheck the owner put it in;
2. **the later of the paycheck its item was planned for and the paycheck holding the day it
   happened**. The one it was planned for is `left_in` where that is set, else the plan's own;
3. the paycheck holding the day it happened, for a transfer nobody planned.

So the $70.00 of Dec 8 stays in Dec 3's paycheck, and the $50.00 of Dec 22 counts in Dec 17's and
does not go back to where the bill was planned. If the bank then shows the $50.00 was really paid on
Dec 15, it counts in Dec 3's, and nobody has to move anything.

Two of these are written by what the owner does:

- **Where they put a purchase.** Adding one to an envelope fills `counts_in` with that envelope's
  paycheck, and it stays there until they change it (ruling#2034). A standing rule leaves it empty.
- **Their own move of an item** rewrites the plan's paycheck and takes along everything not yet
  recorded. What is already recorded stays: `left_in` holds the earliest paycheck the item has been
  planned for since that payment was recorded. Only a move writes it: a move to a later paycheck
  fills it, where it is empty, with the paycheck left behind, and a move back there or earlier
  empties it. A share holds at most one of the two.

**A payment made before its paycheck follows its item to an earlier one**, though never past the day
it was made. $70.00 paid on Dec 8 for a bill planned in Dec 17's counts in Dec 17's. If the owner
moves the bill to Dec 3's it counts there, and stays there if they move the bill back (Decision 15).

**A transfer counts by the day the money left the paying account** (ruling#5260), or by the other
side's day while that is the only one known. One made from a bank line has no planned paycheck, so
it follows that day alone: pressed on the card's line of Dec 17 it is in Dec 17's paycheck, and
matching checking's line of Dec 16 puts it in Dec 3's. Once the owner moves it, it has a planned
paycheck and stays.

**Time changes nothing else about a waiting item**: not its due date, its amount, the occurrence it
answers or its override flag. An old bill keeps the price of its own due date. A one-off with no
date is drawn due on the first day of the paycheck it waits in. On a card, a bill counts from its
own date, or else from the first day of the paycheck it was planned for, never the one it waits in:
it may already be inside a balance typed since.

## 6. What ends a hold

**Money going back to checking** is let go when every account a purchase in the item can be on
(`movement_account.purchase_accounts_under`: checking, and each other cash account and card that is
not archived) has statements covering each day of the paycheck **and the 5 days after**.

- It is asked of the days actually covered (`spending_shown` in
  `app/services/bank_file_coverage.py`), so removing an import, or one line, brings the hold back by
  itself. What a budget really comes to counts a paycheck by the same answer
  (`app/services/finished_paychecks.py`).
- An account with no statements is not waited for, nor is a day before an account's first covered
  one. With no statements at all, the paycheck's last day decides.
- The 5 is one named constant: the most days from the day a line says the money was spent to the day
  it posted, over the 323 checking lines that say one (3 over the card's 166), measured 2026-12-31.
  Three bought on Dec 23 posted on Dec 28; until then the most was 4. A slower one still corrects
  every figure when it arrives.
- The item says what it waits for, and on which account: "held until a statement of the card covers
  Dec 8". A card that is still used and no longer imported is waited for, since a charge on it could
  not be known. Finish ends that wait for one paycheck, and archiving the card ends it for all.

The last day alone would let $30.00 of Gas go on Dec 17 and take $28.00 of it back on Dec 21.

**Money that carries over needs no such wait.** Nothing is let go: a late purchase makes the amount
passed on smaller. Waiting would be wrong whenever the next paycheck runs over: with
$50.00 left and $230.00 then spent of $200.00, it would hold $50.00 where $20.00 is true.

**An unpaid item is never ended by time.** It ends when it is paid, finished or cancelled.

- **A bank line finishes the item it pays, even when it is smaller**, unless the owner says it is
  only part of it. The match says what it drops: "the other $10.00 is no longer expected". Otherwise
  the few cents a deposit comes in short would wait in every paycheck for good.
- The finishing belongs to that payment and goes with it: undo the match, and the bill is unpaid
  again (finding#6439).
- A purchase never finishes an envelope.

**Finish** ends a hold early. On an unpaid item it closes that plan. On the other two settings it is
stored for the item in that paycheck, so the envelope still shows what was carried into it, and
undoing it is one act. It is offered once the paycheck has begun. Before that, the owner cancels the
plan.

- **Cancelling the item's last open plan in a paycheck** lets money from before go too
  (ruling#3979). With another open plan of the item there, only the cancelled plan's own amount
  goes.
- **Adding a plan to a finished paycheck undoes Finish**, and the form says so with the amount:
  "$60.00 you let go comes back, $260.00 in all".

## 7. How an envelope fills

Bank lines fill it, from checking and from the card, by the owner's standing rules or by their own
match. They type only what no bank will show, and what needs their judgment. An envelope takes money
in any state: finished, over, or in a paycheck long past.

A purchase names one plan. For an expense that carries over or goes back it is the first of these
that is not cancelled:

1. the item's own plan in the paycheck holding the day it was made (the earliest due, if two);
2. its latest earlier plan;
3. its earliest later plan;
4. a new `$0.00` plan in that paycheck, only for an item with no plan that is not cancelled. Where
   the one-per-date rule (section 9) leaves no room beside a cancelled one, the line waits for the
   owner.

Which of two plans it names changes no figure until the owner moves one of the two, since section 5
says where it counts and what is left is one figure for the item.
**A cancelled plan never takes one**, because a cancelled plan never holds spending (ruling#2033).

**Worked.** Christmas is planned once, at
$500.00 in the paycheck of Nov 5, carries over, and has $100.00 spent. A
$40.00 line of Nov 25 names that same plan and counts in the paycheck of Nov 19, where $360.00 is
left. No row is made in any later paycheck to hold the money.

A payment of an unpaid item goes to the bill it pays, whichever paycheck it is paid in. With two
waiting, the owner picks.

## 8. Transfers, and payments into a card

A transfer is always unpaid until paid, and waits as any unpaid item does. Four kinds need more
said.

- **A loan payment** waits as itself. Its due date still names the installment.
- **A card payment worked out for a due date** keeps that date, and pays its own statement.
- **The card's payoff each payday never waits.** Its figure is what the card owes when its paycheck
  starts. Once that paycheck is over it asks for $0.00, and the current one asks for what is owed.
  Nothing is cancelled. Putting one off by hand stays as ruling#4910 says.
- **A payment into the card with an amount of its own**, an extra one or an automatic one the owner
  typed over, is **never inside a balance typed for the card** while it is unpaid. It waits, and
  keeps its date: no balance takes it in, so waiting need not change it. A payoff typed over waits
  too, past the end of its paycheck, until the owner marks it paid or cancels it.

**So a card's balance asks** (ruling#6503, ruling#6516, ruling#7165, ruling#7208). The owner may
send a payment early and type the card's new balance before he marks it paid, so the day it is
planned for does not say that it was not sent. He is asked whether a payment is already in that
balance:

- **One with an amount of its own**, planned by the end of the paycheck after the balance's, every
  time.
- **The card's payoff**, planned that far ahead at most, only while the card's balance is lower than
  the records come to. They are asked about one at a time, oldest first, until the payments answered
  Yes explain the difference. Each is named at what it asked before the balances that are lower:
  read after them, a payoff sent in full asks for $0.00. One that asked for $0.00 is not asked
  about.

"The records" here are what the form calls "Your records": a purchase entered and not yet ticked as
posted is left out of them, since the card's site may not show it either (ruling#5060).
**So a purchase not ticked can hide a payment sent**, and the question comes up wherever a tick or
an import shows it:

- **In one window after Enter.** It lists what was bought and not ticked, asks about the payments
  below that list, and works the question out again at each tick. One save stores the balance, the
  ticks and the answers, or none of them.
- **On the card's page**, when a tick there or an import brings it up later. It stays until it is
  answered, on whatever day he opens the page. With no payment to ask about, the page says that the
  balance went down, until the next statement closes (ruling#5786).
- **When he marks the payoff paid**, by Paid, its popup, checking's list or a bank line's match.
  What is lower is asked about before anything is recorded, whatever that payoff now asks for. A
  note or a new date saves from the popup with the question unanswered. The card's own list leaves
  the payoff out while the page asks about it.
- **On the grid**, a line under the balance of the account the payment leaves says how much may
  already be sent, and goes to the card's page. Until he answers, that account reads too high by
  what he sent.

A payment already marked paid that those balances hold is named above the question, since he may
have sent more than it says.

**What is lower is read over the balances together.** A difference one balance left stands in the
next one, until a payment marked paid explains it, a later balance is higher than the records by as
much, or he says that no payment does.
**Each payment is asked only about the balances it could have been in**: a refund never entered
leaves January's balance
$30.00 lower, and a payment planned past the reach of that balance is not asked about those $30.00.

The answers:

- **Yes** marks it paid on the day it was sent, and for a payoff at the amount he says he sent. The
  question holds that day, filled in with the payment's own date while its paycheck is running, and
  with the balance's day once it has ended, or for a payment planned after it. An old date would say
  the money left checking before a balance typed there since.
- **No** records that it came after that balance (`transfers.after_balance_id`), and the next
  balance typed asks again. It says that of a payoff whose paycheck has ended too: "not in it" does
  not say "never sent", since the card's site may not show it yet. Only the owner cancels it.
- **No to every payoff it could be** says that something else brought the card down, a refund for
  one. That is kept with the balance (`budget.unexplained_drop_answers`), and nothing up to it is
  asked about again, whatever becomes of those payoffs. A Yes about that balance takes it back.
- A save with a question unanswered saves nothing, and says so.

The window opens over the form, which keeps what was typed (ruling#6697). The form says that "Your
records" show once he answers, and the window makes no such comparison. The card's list, "Has your
bank taken these yet?", leaves out a payment answered No and says so.

Checking holds $2,000.00. The card is typed at $800.00 on Jan 10, and an unpaid $200.00 is dated Jan
5:

| answer | the next payoff asks | checking after it |
|---|---:|---:|
| Yes: it was sent | $800.00 | $1,000.00 |
| No: it was not | $600.00 | $1,200.00 |

A payoff sent before it was marked paid. Checking holds $1,000.00, and the card owes $800.00, which
the Jan 30 payoff asks for. He sends all of it on Jan 27 and types $0.00 for Jan 28:

| answer | the next payoff asks | checking after it |
|---|---:|---:|
| Yes: he sent $800.00 | $0.00 | $200.00 |
| No: a refund brought it down | $0.00 | $1,000.00 |

One that the purchases hide. Checking holds $1,000.00. $200.00 was owed on Jan 17, and
$400.00 and $250.00 were bought since, entered and not ticked. He sends
$600.00 on Jan 27 and types $250.00 for Jan 28. Without the ticks the records come to
$200.00, so nothing is lower. With both ticked they come to $850.00, and $600.00 is asked about,
whether he ticks them in the window, on the card's page, or an import dates them:

| answer | the next payoff asks | checking after it |
|---|---:|---:|
| Yes: he sent $600.00 | $250.00 | $150.00 |
| No: a refund brought it down | $250.00 | $750.00 |

What a card's balances are lower by is one figure (`app/services/balance_at/_unexplained.py`), and
what of it he has not answered is one more (`app/services/transfer_service/_open_drop.py`). The
balance's save and the card's page ask by it and record (`_typed_balance.py`), their questions drawn
by `app/routes/accounts/payment_questions.py`. Every way of marking a payment paid asks the same of
the card's last balance (`_balance_question.py`) and records it (`_balance_answer.py`). The grid's
line is `_waiting.py`. **Which payments a balance could hold is one test** (`_could_hold.py`), and
every door that marks one paid asks by it where nobody has said yet: the popup, Paid, a bank line's
match, and a tick on checking's list. The popup asks as soon as another amount is typed over a
payment planned that far ahead (ruling#7164). The Reconcile page's Transfer, which makes a payment
out of a bank line, asks nothing yet (step#6813).

## 9. What the screens show

Each change to a screen goes through an audit and mockups before it is built. This is what the
design settles.

- **One grid row is one definition**, if the owner agrees: ruling#503 keeps a repeating item and a
  one-time item apart, and question#6553 asks them. step#6532 waits for the answer. A name is used
  once for each owner, direction, account and category, compared without case or outer spaces, and a
  unique index holds it. The same names are merged first, never across accounts. The account is the
  one the item is on now. A definition with no category stays outside the index. Today a repeating
  item is one row by its definition and a one-off is another by its name
  (`app/services/grid_view_service.py`, `build_row_keys`). Some of the sets to merge hold a bill and
  an envelope: the merged item's dated setting says which it was in each paycheck. So the setting is
  built before the merge.
- **Two one-time items of one name on one day are one plan with two payments.** The database keeps
  one per date (ruling#6442), and a second charge for one thing is a second payment, so the merge
  waits until a bill takes two (step#6239). Adding one offers to add to the one already there. On
  different days of one paycheck they are two plans. With no day, an item has one plan a paycheck.
- **An item is drawn in a paycheck** when it has a plan there, money waiting there, or money counted
  there. A cancelled plan counts for nothing and is drawn as the grey word "Cancelled" (ruling#6683,
  ruling#6684), which opens its card to undo the cancel.
- **A plan can be drawn in two paychecks**: what was paid in one, what waits in the next. So a cell
  is named by plan and paycheck (`cell_dom_id` in `app/services/grid_view_service.py`, step#6533).
  Each cell, phone card and popup tells the app which paycheck it is in with every press, and is
  drawn again for that one. A price stays the plan's (`cell_key` in
  `app/services/transfer_legs/_leg.py`), and each cell shows its share of it (step#6537, below).
- **The part that was paid is drawn as anything paid is**, green with the check, and the part that
  waits as anything planned is. Paid and the credit card are offered on the second alone
  (step#6537).
- **The item's own page is the whole item's from either cell**: everything bought on it, and what is
  left of its whole plan (step#6537).
- **Two of one bill in one paycheck are two lines in one cell**, each with its amount, its due date
  and Paid. The cell shows no sum. The paycheck's subtotal adds both.
- **The setting is easy to reach** where the expense is edited, and the choice on that paycheck's
  envelope, before or after payday. The owner asked for both in ruling#6458.

**How section 4's function is built** (step#6533, which moved no figure). It is in layers, and a
reader asks the lowest that answers its question: a card payment's price comes out of the running
balance, which reads where the unpaid items are, so one priced function could not be what everything
asks.

| layer | the question | where |
|---|---|---|
| a rule | which paycheck recorded money counts in (section 5) | `Share.counted_in` in `app/services/money_moved/_share.py` |
| a rule | which paycheck an unpaid item is in (section 4) | `waits_in` in `app/services/unpaid_item.py` |
| the two joined | what a plan has in each paycheck | `plan_parts` in `app/services/plan_parts.py` |
| the figures | what was planned, spent and left there | `PlanPart.against`, beside it, by `divided` in `app/services/planned_and_spent.py` |

Both rules answer with the paycheck the plan was planned for until a later step changes one:
step#6537 the first, step#6538 the second. An unpaid item names both its paychecks, `planned_for`
and `now_in`. Its forecast day, its price, a loan's installment and an envelope's setting read the
first.

**How a plan divides between its paychecks** (step#6537). One of them is its own: the one it is
unpaid in; once paid, the one it was planned for if any of its money counts there, else the one the
last of its money counts in. The paychecks are walked in order, and each plans what was spent in it,
no more than was left of the plan by then. The plan's own plans the rest, and holds what one-time
expenses took from it. Money refunded in any of them is there to spend again. So planned, spent,
left and over each add up to the plan's, and all that is left of it is in its own paycheck. Spent of
planned, the plan's own in bold:

| the plan | first paycheck | second | third |
|---|---|---|---|
| $100.00, $40.00 bought early, waiting | 40 of 40 | **0 of 60, 60 left** | |
| $100.00, $70.00 and then $50.00 | 70 of 70 | **50 of 30, 20 over** | |
| $100.00, $120.00 bought early, waiting | 120 of 100, 20 over | **0 of 0** | |
| $120.00, paid early at $115.00 | **115 of 120** | | |
| $120.00, closed at $20.00, $50.00 and $30.00 | 20 of 20 | **50 of 70, 20 left** | 30 of 30 |
| $80.00, the same | 20 of 20 | **50 of 50** | 30 of 10, 20 over |

| reader | what it asks |
|---|---|
| the grid, a phone's cards, the companion's pages | `plan_parts` |
| an item's own page, its purchase list among it | the whole plan |
| the paycheck totals | the two rules, one amount at a time (`balance_at/_item_cash.py`) |
| the ledger's lines, the link to a payment already counted | where the money counts |
| what is still due, on the dashboard | where the unpaid item is |
| the reconcile list's headings | where the unpaid item is, or where a leftover purchase counts |
| changing one payday, which lists what moves | where the unpaid item is, and where the money counts |
| removing paychecks | the days the money was paid, bought and seen by the bank |

**A press can send an item to another paycheck** (step#6537): paying it, undoing a payment, buying
on it. The page loads again where the cell pressed can no longer say all that changed, and the
message after the press names the paycheck the item went to. Only the page as it was drawn knows
whether another cell shows the item too, so each cell hands that on with its press.

**These do not ask it:**

- **The Spending report and the calendar** place an item by its due date, or by the first day of the
  paycheck it was planned for when it has none.
- **Matching a bank line** looks for an unpaid plan near the days of the paycheck it was planned
  for, until step#6539 decides it (`statement_match/_subjects.py`).
- **The mark on a purchase made outside its paycheck** compares it with the paycheck the envelope
  was planned for.

## 10. What it replaces, and the changeover

**It ends:**

- `app/services/carry_forward_service/`, its route and its window, and `app/services/carry_link.py`;
- `transactions.rolled_into_id`, with its key, its checks and its index, and the refusal to take
  back a leftover already spent (`reject_revert_of_a_spent_carry`). `left`
  (`app/services/planned_and_spent.py`) stays: it is section 4's `left`, and section 13's;
- `transaction_templates.is_envelope`, `Transaction.tracks_purchases` and the "Track individual
  purchases" checkbox, which the setting replaces (step#6530). step#6376 then lets an expense that
  is unpaid until paid take purchases;
- the `$0.00` rows made to hold leftover money;
- re-dating a row because it waited. The owner's own move still re-dates one as today. Which helpers
  only Carry Forward used is for step#6538 to measure.

**Starting values**, which the owner changes whenever they like (ruling#6448): Gas and Groceries go
back to checking, every other envelope carries over, which is what Carry Forward does with it today,
and a bill is unpaid until paid. The form for a new expense opens with none of the three picked, and
is not saved until one is (ruling#6635).

**Built by step#6530**, while Carry Forward Unpaid still moves the money: the setting and its dated
changes (`transaction_templates.leftover_answer_id`, `leftover_answer_changes`), the choice for one
paycheck (`paycheck_leftover_choices`), and their screens. Carry Forward asks the choice, else the
setting: an expense set to go back closes at what was spent and carries nothing. In a paycheck where
the expense is a bill, money carried in waits on a line of its own beside the bill (Decision 14).
`is_envelope` is gone; whether a row takes purchases is asked of the setting for its paycheck.

**What is recorded does not move.** The migration of step#6237 writes `counts_in` on every recorded
share of an envelope, because 3 of 579 recorded amounts would otherwise count a paycheck later
(2026-12-23).

**The carries already made become the facts section 4 reads**, once the double names are merged,
since what is left is pooled by definition:

| today | becomes |
|---|---|
| a paid envelope that passed nothing on, or into a row since cancelled | finished in its paycheck |
| a paid envelope carried into the item's next paycheck | open, with "carries over" as that paycheck's choice |
| one carried into a row the owner then moved further on | its plan moves there too, and its recorded purchases stay (`counts_in`, written above) |
| a paid bill | closed by its payment |

There were 18 such links on 2026-12-23, three of them into a row still open, and no unpaid item sat
in a finished paycheck. **The changeover measures both again on its own day.** An envelope still
open in a paycheck that has ended would be released or passed on that same day. If any figure still
to come would change, the owner sees it first.

## 11. What it changes in the event model

`docs/design/event_model.md` says these otherwise today. The step named writes each one there.
step#7254 built the tables with none of it, since it moved no figure.

| section | the change | step |
|---|---|---|
| 2 and 7 | money counts in the paycheck section 5 gives, not always in the plan's | step#6537 |
| 2 | a transfer made from a bank line has no planned paycheck and no due date | step#6537 |
| 3 | a share gains `counts_in` and `left_in`, at most one of them set | step#6537 |
| 5 | a refund does not raise what an unpaid item still owes | step#6239 |
| 8 | a match closes the bill it pays, unless it is part of it, and undoing the match reopens it | step#6239 |
| 8 | "close or reopen an envelope" is Finish, stored for the item in its paycheck, not the plan's state | step#6534 |

## 12. What was measured, and what is not proved

**Measured on production, read-only, 2026-12-23:**

- of 28 repeating envelopes closed with money left since May, 14 went back by Paid and 14 forward by
  Carry Forward, and nothing on the envelope says which was meant;
- of 11 bills, deposits and transfers moved on or after a payday and later paid, section 5 names the
  same paycheck for 7. For the other 4 the bank dates the payment before that payday;
- all 15 bills and deposits that came in below their plan were finished by their one payment;
- the changeover was replayed on all 353 envelope rows, and section 4's rule gives today's plan and
  today's money left in 336 of 337 paycheck cells.
  **Only 14 of those cells hold money carried in or a moved item, and 13 of the 14 agree.** The
  other is the old cell of an item moved two paychecks on, whose plan is now drawn only where it was
  moved to. With the carries left out 22 cells differ, and with Finish left out 32. With the double
  names merged first it gives the same 336 of 337;
- of 46 recorded transfers, none would count in a later paycheck than today;
- of 132 definitions with a category, 41 are in 16 sets of one name, and 4 of those sets hold a bill
  and an envelope.

That replay is a script outside the app, with today's rule written again in it. It writes Finish and
"carries over" wherever today's rows show one, and places each purchase in the paycheck it is in
today, so it tried neither the owner's settings nor section 5. The example in section 4 is
arithmetic. Decisions 14 and 19 were run in a script of section 4's rule alone, on made-up items.

**Not proved, and for the steps that build it:**

- anything in the app: no table, migration or screen of this design has been built or run;
- what walking an item from its first paycheck costs on each read;
- how long money going back is held once the card's statements must be covered too. At the owner's
  importing pace it is 6 to 10 days on checking alone.

**Not settled here:**

- **what Paid does on an envelope with nothing recorded.** Today it records the whole plan as spent,
  which is right for cash handed over and wrong for money not needed. Finish is the second of the
  two. How the screen offers both is the owner's to say, with step#6534's mockups;
- **whether a standing rule may pay a bill.** Today a rule names only an envelope. step#2245 and
  step#6376 meet that question.

## 13. Money set aside for one-time expenses

**Built by step#6129**, on the owner's rulings of 2026-12-29 (ruling#7565, ruling#7566, ruling#7572
to ruling#7575). The Decisions named here by what they say are comments on that step.

The owner may set money aside in every paycheck for spending nobody has planned yet, so that a
forecast two years out allows for it. It is one expense, "Unplanned" unless they name it otherwise:
an envelope in every paycheck, on the checking account the grid opens on. A form of its own makes
it, showing what their one-time expenses came to on average, with anything bought straight in it. An
expense is made as this one or never is, and an owner has one at a time
(`transaction_templates.takes_one_time_expenses`).

**One-time expenses come out of it by themselves.** Each expense that does not repeat says one of
three things (`transactions.one_time_answer_id`), and its owner can change which:

| it says | what it does | how it starts |
|---|---|---|
| comes out of it | it uses the money set aside, so the forecast falls only by what that does not cover | added once its paycheck has begun, or by a bank line |
| on top of it | the forecast falls by all of it | added before its paycheck begins: what is known already leaves that paycheck's surprises still to come |
| on top, and not in the average | the same, and the average leaves it out | only when the owner says so, as for one that was paid back |

Only one on that checking account or on a credit card can come out of it. Income, a transfer and a
card's own interest, fees and cash back never do.

**What is left has a third figure**, beside section 4's two:

```text
came out = for each of them, what was paid and what is still held for it, refunds taken off
left     = the larger of $0.00 and (planned - what was bought in it - came out)
```

- **Worked.** $350.00 is set aside. An $80.00 order is paid and a $200.00 repair is not: $280.00
  came out and $70.00 is left. The paycheck costs $350.00 in all, as it did before either was typed.
  A $100.00 order more brings what came out to $380.00: nothing is left, it is
  $30.00 over, and the forecast falls by that $30.00.
- **A refund goes back into it in full**, written under the expense it pays back or as one of its
  own, as a refund in any envelope makes room in it (ruling#283). With $34.40 back and nothing
  bought, more is left than was set aside, and the forecast waits for that money until the paycheck
  closes. In a paycheck that has gone past its money, it first makes up what went past, and the
  forecast rises by that much at once. "On top of it" on the refund lets all of it through at once.
- **It is worked out on every read and never stored**, by the function that answers what is left of
  any plan (`cash_ledger.money_by_key`). For an owner who sets nothing aside, no balance reads
  anything more. The pages that say something of this money (the Spending report, a one-time
  expense's popup, the grid's form that adds one, and the Recurring page) ask whether there is any,
  and no more.
- **It is not spending of the envelope's own.** Each expense records its own, under its own
  category. So closing the money set aside records only what was bought straight in it, often
  nothing, and never its amount.

**An unpaid one keeps the paycheck it came out of.** A $200.00 repair still unpaid when its paycheck
ends goes on coming out of that paycheck's money, whichever later one it moves to
(`transactions.comes_out_of_period_id`), and leaves that one's alone. Counted where it sits, the
first paycheck would let that money go as if it were not needed, and the second would pay for the
repair again. Once unpaid items wait without being moved (section 4), only one the owner moves by
hand needs that column.

**When its paycheck ends**, what is left goes back to checking, or carries over where the owner set
that, as any envelope's does. "Unpaid until paid" is refused: that is a bill's, and paying a bill
records its whole amount.

**The Spending report measures them together** (ruling#7575). An expense that comes out of the money
is no estimate surprise by itself; the money set aside is one, by all that went on it, once it is
closed.
