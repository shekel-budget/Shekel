# The credit card from scratch, on the app as it stands

**STATUS: DESIGN, RULED 2026-09-18 (`credit_card:R-CC14`..`R-CC19`, and the three amendments of the
same day, `R-CC20`..`R-CC22`, recorded in 3.5 and 3.10) after two neutral adversarial reviews, which
broke a good deal of the first draft; section 8 of its record, `credit_card_from_scratch_record.md`,
records what each refuted.** What of it is built is git's answer, never restated here. The leaves of
section 5 were minted as steps by the coordinator's re-mint of the arc, which retired the 2026-07-19
leaves `CC0a`..`CC5b`; its open leaves and its rulings are cards in the tracker, titled by their
ids, and this document records how each came to be and quotes the option the developer picked. Its
companions are `from_scratch_architecture.md` (the movement model and the level relation this design
rides) and `pay_calendar_from_scratch.md`; the arc's own document is
`docs/plans/implementation_plan_credit_card.md`, and when a leaf may start is the board's answer,
never restated here. The session record, with the cold-start note each session left the next, is
`~/projects/shekel-handoffs/HANDOFF-credit-card-from-scratch-2026-09-18.md` (outside the
repository); the per-leaf trace that preceded it is `HANDOFF-credit-card-trace-2026-09-18.md` beside
it.

**AMENDED SINCE: read these first.** Five rulings of 2026-11-04 and 2026-11-05, made while `CC-6`
(step#1033) was built, came from the developer's account of how he really uses the card, and they
override this document where they differ: sections 3.2, 3.3, 3.5, 3.10 and 4, and `R-CC15`,
`R-CC16`, `R-CC18` and `R-CC22` with them. Each is a card in the tracker, and step#1033's text holds
the worked example they share. The rulings made after them are named below the five.

- **ruling#2887, Paid means paid.** A row marked Paid leaves checking in its paycheck, and a true-up
  restates what the card owes.
- **ruling#2888, Credit stays** as the way he says a purchase went on the card. A Credit press puts
  the row's payment on the card from the row's own date (a movement on the card, as 3.2 has it) and
  writes no payback; a payoff row in the next paycheck pays what the card owes then. The word stays
  and the stored status goes (ruling#5810, below).
- **ruling#2889, a scheduled payment** is opt-in and takes the payoff row's place; before it is
  marked it is like any transfer, assumed on time for interest.
- **ruling#2910, the next payday after a purchase pays it off**, and its date decides its statement,
  its due date and its interest.
- **ruling#2926, each bill names the account that pays it, checking by default** (3.3), and a bill
  on the card counts on the card from its own date, marked or not; the grid's totals show what
  leaves checking.

**Ruled for the cutover** (`CC-7`, step#1034), 2026-12-21 and 2026-12-22. They replace `R-CC17`,
`R-CC20` and `R-CC21`; 3.10 opens with what the cutover is now, and section 4 lists what went:

- **ruling#5552, the old Credit rows become the card's history**: the CC Payback rows go and the
  real card payments take their place.
- **ruling#5572, the card's books open on checking's first day**, 2026-03-27, at the balance worked
  back from the card's own 2026 file.
- **ruling#5573, the release converts the old rows**, and refuses to install until the card exists.
- **ruling#5810, Credit leaves the status list**: the screen works it out from the account the row's
  payment is on.
- **ruling#5811, the old columns go**, with the Payback category, and every row names a definition
  and a due date.

**Ruled on 2026-12-22, after release 2026-12-22-4** (step#6210):

- **ruling#6211, no account chip.** The grid, the dashboard and the calendar name no account on an
  item. It ends `R-CC16`'s clause "a row on another account carries an account chip" (3.3) and the
  movement's chip that `CC-5` added to it. The CC mark stays on a row paid whole on the card. The
  purchase list still names the account each purchase is on, which the question did not ask about.

**Ruled after those first five**, to 2026-12-21, and on cash back to 2026-12-22, by what each
overrides here. step#1033 owns them all but the last entry's, which are step#1038's, and the
tracker's answer (`quill show`) outranks this list, which stops at those days:

- **ruling#3227, Paid from never lists a card** (overrides 3.2's first door, a bill settled with the
  card as its tender): it lists the bill's own account and every cash account. Credit alone puts a
  bill on a card, Paid means the bill was paid (ruling#3225), and Undo CC takes it off again
  (ruling#3104). Received into, on money coming in, does list the cards (ruling#3310).
- **ruling#2666, a fixed payment is a plain recurring transfer**, not one of the card's payment
  modes (3.5), and a mode's dates are its repeat (ruling#2671).
- **What the payment counts** (3.5): a payment is never $0, so skipping one is canceling it
  (ruling#3854); a refund is no payment toward a minimum (ruling#4258); a purchase put on the card
  is on top of a typed balance until it is ticked as posted (ruling#5060, ruling#5061); a paycheck
  keeps one payoff row (ruling#4909, ruling#4910).
- **Which day a row on the card has**: ruling#2948, ruling#2963, ruling#2965, ruling#2976,
  ruling#2991, ruling#3046, ruling#4823, ruling#4836, ruling#4837, ruling#4906.
- **What each screen's totals count** (3.3, 3.9): the dashboard ruling#3524 and ruling#5174, the
  calendar ruling#3526 and ruling#4938, the Recurring page ruling#3527 and ruling#3897, the savings
  page ruling#3896 and ruling#4939, the Statements ruling#4578, ruling#4580 and ruling#5044.
- **The card's warning** (3.5, 3.9): ruling#4116, ruling#4117, ruling#4118, ruling#4159,
  ruling#4178, ruling#4195, ruling#4272, ruling#4546, ruling#4556.
- **The card's cash back** (3.7, which quotes what was picked; `R-CC4`, 3.8 and 3.11 with it): how
  it is earned ruling#5566 and ruling#5571, what it opens at ruling#5567, what a redemption is
  ruling#5568 and ruling#5812, the import ruling#5675 and ruling#5726, automatic redemptions
  ruling#5569, ruling#5802 and ruling#5805, and the check against the issuer's site ruling#5570.

How the card's payment is priced as built is stated once, in
`app/services/balance_at/_card_payment.py`'s module docstring (3.5 says so too).

**What the developer asked** (2026-09-18, refusing the CC0a fork's premise):

> "Since so much has changed in the two months since I first planned the credit card arc I want to
> make sure I am following the best from scratch design to create the most robust, maintainable, and
> future proof app with the best user experience. How would you design and build this from scratch?
> I care more about doing it right than the amount of effort involved."

And, mid-turn: *"Be sure you account for the direction the code is headed in steps.md."*

**The arc's OUTCOME statement, in the developer's words (2026-09-18), which every fork after Q1
grades against**:

> "Right now the single most important row on the grid is the Projected End Balance which show my
> estimated cash on hand after every bill has been paid and all income has been received for that
> pay period. This is how I determine the health of my finances and whether I can afford a purchase
> or if I need to cut spending or transfer money from savings. I'm currently using my credit card to
> carry expenses if I need to move an expense from one paycheck to another. ... The money still
> comes out of checking. The only thing that changes is when the money comes out of checking."

**The answer in one paragraph.** A credit card is an ordinary account whose balance is
`opening + SUM(movements)`, exactly like Checking will be after the flip -- it needs NO balance
engine of its own, so it is a FLAG on the account type and not a projection kind. What makes it a
card is three things layered on top: (1) its MOVEMENTS are purchases that satisfy plan items on the
paycheck grid -- a bill paid by card is the bill's covering movement recorded ON THE CARD, and a
card swipe in an envelope is a purchase entry ON THE CARD -- the developer's ruling of 2026-09-18
(R-CC15), which asks the movement model for one thing: a movement is read on ITS OWN account, by the
fold and by every reader; (2) it has a STATEMENT CYCLE (a due day, the days a statement closes
before it, a minimum rule, an APR) from which the app DERIVES the statement balance, the payment you
owe, whether grace held and the finance charge, while the card's own statement closings enter as
LEVEL observations the way a bank's do, so what the app thinks and what Capital One says are
compared, never plugged; (3) the payment is a recurring TRANSFER checking -> card priced by the
card, which puts the card's cash back on checking's grid on the day it really leaves. Everything
else -- the grid, the pay-period clock, envelopes, the fold, the level relation, the four-verb
import -- the card inherits. The `/grid` cheat's history becomes the card's own: its old rows go on
the card, its paybacks go, and the payments the bank shows take their place (3.10 as amended).
Sections 3.3 and 3.4 hold the forks the developer ruled on where a bill is paid from and on the
statement; section 5 the re-minted leaves; and in `credit_card_from_scratch_record.md`, section 8
what a neutral review refuted in the first draft and what changed, and section 9 the cutover's fork
as it was ruled in September.

Read against: the movement model AS IT WILL STAND (`from_scratch_architecture.md` 3.1-3.4 and 4.5
leaves 3-5; `X-bi-4`, `X-bi-6` in the balance README), the flip's end state (`R-EB`, `X-f3c-5`: an
assertion stops resetting a plain account), the level relation as built
(`archive/x_bj_1a_as_built_2026-09-16.md`), the amount model (`R-FI`, `R-IY`), the one-definition
shape (`R-BAL20`, `app/services/one_off.py`), the books boundary (`d3b6f1c8a274`), the bank-import
rulings `R-GJ`, `R-GK`, `R-HP`..`R-HV`, and every open step in `steps.md` (2.1). `R-CC14` and
`R-CC15` are on dev since PR #399. The population was measured READ-ONLY on production 2026-09-18
(`credit_card_from_scratch_record.md` section 7; a dated measurement, re-run before it is relied
on). Every code claim cites its file:line on dev `1431c44a`, verified there (`cd242edc` moved none
of the cited files); step RANKS are quoted nowhere here, because they are recut with every tick and
the board is their only home.

## 1. What a credit card is, in the app's own words

Plain words first. Today the developer budgets every bill and envelope on the checking grid. When he
pays one with the card he marks it **Credit**: the row stops counting against checking and the app
plants a "CC Payback" expense in the NEXT pay period as the reminder to pay the card. That is the
cheat. It is financially wrong in the five ways the 2026-07-19 plan named (the debt exists nowhere;
spending is attributed to "CC Payback" instead of its category; the payback lands one period later
while the real cash leaves on the card's due date up to six weeks later; interest and grace are
unrepresentable; cash back is manual) -- and since then the app has grown the parts that fix all
five without a card-specific engine.

A credit card, from scratch, is:

- **an account** (`budget.accounts`, type Credit Card, category Liability) with an OPENING (its
  balance the day its books open, read off a statement -- a constitutive fact, `R-GX`) and a balance
  that is `opening + SUM(movements)` at every date, folded by the one cash fold every non-loan
  account already rides (`balance_at/_cash_fold.py`; `_asset_fold.py:5-17` says a modelled asset is
  that fold plus a rate, and a card is that fold plus NOTHING);
- **whose movements are purchases** recorded on it: each one satisfies a plan item on the paycheck
  grid -- a bill's covering movement, or one purchase of an envelope -- and each clears on the
  CARD's statement, line by line, the grain Capital One speaks in;
- **whose cash comes back through checking** as a recurring transfer on the due day, priced by the
  card: the statement balance at the last close, less rewards credited since, or the minimum, or a
  fixed figure the owner states;
- **whose statement is DERIVED** from the cycle (its due day, and the close counted back from it)
  over its movements, and **whose actual statement closings are OBSERVED** -- typed or carried by
  the feed -- as level rows, so the card cockpit shows "the app says `$1,234.56`, Capital One says
  `$1,240.06`, `$5.50` unexplained" and names the four remedies the checking reconcile already has
  (a missing purchase; a wrong opening; a wrong observation; an accepted unexplained line);
- **whose interest is a real row** on the card when grace fails, worked out from the card's APR
  history and daily balances (`R-CC8`, 3.6), and **whose cash back is a derived figure**, each
  redemption recorded on the card a real entry (3.7).

## 2. What the tree already gives the card, for free

| the card needs | the tree has | where |
|---|---|---|
| a balance at every date, past from records, future from the plan, kind-blind | the cash fold: ASSERTION / ACTUAL / PLANNED tiers, the R-G clamp, totality | `balance_at/_cash_fold.py:1-110`; a Credit Card classifies PLAIN (`ref_seeds.py:59`) and the grid's gate admits it (`account_resolver.py:90-91` `is_cash_flow_account`, which is only "not amortizing": it admits the IRAs and the savings accounts too, which is why 3.3 needs a predicate of its own) |
| "the records are the fact; a typed balance is a check" | the flip's end state for PLAIN (`X-f3c-5`), and until it ships, the reset the card shares with checking | `balance_at/_assertions.py`, `README` X-f3c-5 |
| a purchase as a first-class money row with its own day, figure, provenance and clearing link | the movement table and its covering-movement writer | `models/transaction_entry.py`; `status_seam/_covering.py` (X-bi-3a); `cash_ledger/_cash_leg.py:307` `movement_cash_leg` |
| the fold reading movements only | `X-bi-4` | `README` X-bi-4 |
| every plan item has exactly one definition, so a one-off card charge is a definition plus a placed row | `X-bi-7b` shipped | `app/services/one_off.py` |
| a derived amount is never stored; a row names the relation that prices it | `R-FI`; the resolver and the relation rules | `cash_ledger/_amount_source.py`, `_amount_rule.py:307-336` (`_is_loan_payment` reads `template.settings`) |
| the card's statement closing as an observation beside what the app computes | the level relation: `account_anchor_history` widened, bank rows naming their import, evidence-ranked, append-only releases | `x_bj_1a_as_built`; `X-bj-1b` (shipped, #404) chooses within a run; `X-bj-2` rides the flip |
| "no movement before the books" | the books boundary: a deferred constraint trigger on `settled_on` of BOTH row tables, strict, checked at COMMIT | `opening_infrastructure/_movement.py:39-47`, `:128-132`; `_base.py:135` |
| a statement file becomes lines, lines become movements or matches, an inbox that reaches zero | the SECU adapter and the four-verb reconcile | `statement_import/_adapters.py`, `_secu_csv.py`; `statement_match/*` (R-HP..R-HV) |
| an effective-dated rate on an account | `RateHistory` (account-scoped, unique per effective date) | `models/loan_features.py:17` |
| a recurring transfer priced by a rule that reads the destination | the loan payment: `loan_payment_settings` off the transfer template, rule 4 | `cash_ledger/_loan_pricing.py`, `loan_recurrence_sync.py` |
| a satellite params row per account kind | `loan_params.py`, `interest_params.py` | `models/` |
| a card-payment bank line that must never become a purchase | `R-GJ` parks it "awaiting its home" | `statement_match` |

What the tree does NOT have, and the design adds: a movement read on its own account rather than its
plan item's (3.2), a plan item placed on the account expected to pay it (3.3), the statement cycle
(3.4), the card payment rule (3.5), the finance-charge and rewards derivations (3.6, 3.7), the
card's screens (3.9), the card's statements (3.11).

### 2.1 Where the open steps are taking the code, and how the card rides each direction

Each row is a direction the card must ride rather than duplicate or contradict:

| open step | the direction | what the card does about it |
|---|---|---|
| `X-f3c-5`, `X-bj-2` | an assertion is a CHECK, a level is an observation, `balance(T) = opening + postings` | the card's statement closing is a level; its payment prices from the fold (3.4 Q3); nothing in the card assumes the reset survives |
| `X-f3c-4` | an unexplained difference is a transaction the owner ACCEPTS, offered where a statement covers the span | the card cockpit's fourth remedy is that door, unchanged |
| `X-bk` | the ONE-TIME operator reconcile of imported history into the post-restructure shape | the card's first cycle under 3.10 is the same act on the card's statement |
| `X-bi-4` | the fold re-points to movements | the card asks it to read a movement on the MOVEMENT's account (3.2); today the fold reads it on the PARENT's (`cash_ledger/_events.py:750`) and the posted ledger on the movement's (`_posting_purchases.py:180`), and R-CC15's fork on X-bi-4's entry is where that is ruled |
| `X-bi-6` | the shadow rows go; the parent-account key's NO ACTION update rule is restored | 3.2 re-cuts that key to a plain parent FK, so the restore has no object and X-bi-6's entry loses that clause -- named, not assumed |
| `bank_import:X-f6b` | DROPPED (ruling#4833): SimpleFIN was to bring the statement in daily without it being fetched | the card's lines and its balance come in by Capital One's OFX file, imported by hand (3.11) |
| `bank_import:X-gl` | one disposition row per bank line naming its VERB; "TRANSFER is the verb the disposition exists to admit, and `credit_card` is what makes TRANSFER real" | a card payment line on either statement is disposed TRANSFER against the payment transfer's leg (3.5); `R-GJ`'s parking retires |
| `bank_import:X-gg` | the envelope-semantics loop; it waits on the card's entry shape | 3.2 IS that shape (a card swipe is a purchase entry on the card); the loop designs over it once Q1 is ruled, and its scope grows by the matcher readers 3.2 lists |
| `recurrence:R16-d` | ONE total `accrued_interest(balance, rate, from, to, convention)` with a `ref` table of conventions | nothing, as built: the card stores no convention, so its daily rule is a function a daily loan will share, not a member of that table (3.6, step#1246's first decision); whether R16-d is pulled up the order was Q4 (ruled: it is not, `R-CC19`) |
| `recurrence:R5` | `due_on` beside `occurs_on`; `compute_due_date` deleted | the payment's due date and the finance charge's close are `due_on` of a monthly rule; the card states no date rule of its own |
| `recurrence:R7f` | what a PROGRAMMATICALLY created recurrence starts on is RULED | the card payment setup flow seats its transfer template at the NEXT due date, never the opening bound, under whatever R7f rules |
| `recurrence:R11` | a LEAD placement is expressible | the payment is placed by its due date (R-CC12); a lead needs nothing card-specific |
| `balance:X-ci` | a transfer has exactly one definition; the ad-hoc door closes | the payment is rows of a transfer DEFINITION from birth; an extra payment is a placed one-off of that shape |
| `balance:X-au-l`, `X-bp` | `amount_source_id` and `default_amount` are deleted; a rule is read through the LINK and a price through the SERIES | the CARD rule refines rule 3 through `card_payment_settings` (3.5); fixed mode is the template's series |
| `pay_calendar:C13-c` | every owner-scoped table holds its rows to ONE owner by a superkey and a composite key | `credit_card_params` and `card_payment_settings` are born with those keys |
| `pay_calendar:C20-b` | the month-day clamp has ONE producer, `utils/dates.clamped_day` | the due day clamps through it, and the close is counted back from it (3.4) |
| `balance:X-ab` | ONE asset-vs-liability rule in the posting path | the card's postings are a liability's and take that rule |
| `balance:X-bg` | "this occurrence did not happen" is told apart from "archive this row" on a transfer | a skipped card payment is X-bg's first case, not a card flag |
| `balance:R-BAL15` (and `X-cd`, which KEEPS the exclusive bound on a typed plan figure because "a `$0.00` PLAN is not a thing") | `$0.00` moved is a legal observation | a derived payment of `$0.00` (nothing owed) stores no figure, so no typed-figure bound bites; it is a legal row and writes no movement |
| `balance:X-i5` | every request is a QUERY until it declares a write | the card's doors declare theirs |

## 3. The design

### 3.1 The card account is a flag on its type, not a projection kind

`ref.account_types.has_revolving_credit` (boolean, seed-only like `has_appreciation`; the Credit
Card seed row carries it; `ck_account_types_revolving_is_plain`: a revolving type carries none of
`has_amortization` / `has_interest` / `has_appreciation` / `has_parameters`, so the "both flags"
type is unrepresentable rather than resolved by precedence). ONE predicate `is_revolving(account)`
beside `is_payroll_deduction_funded` in `app/services/account_projection.py:137` -- which today is
an enum TUPLE whose own comment asks to be replaced by a schema flag (`:124-134`), so `is_revolving`
is the shape that comment asks for rather than a copy of it -- gates every card feature. The CHECK's
`has_parameters` clause means what that column means (`models/ref.py:36-38`: a `*Params` row that
MUST be created alongside the account): the card's params row of 3.4 is optional by design, so the
type carries `has_parameters = FALSE` and the CHECK stands. `classify_account` stays five-valued and
a card stays PLAIN.

Why not a kind (the 2026-07-19 Architecture's `AMORTIZING -> REVOLVING -> ...`): the kind existed so
the seam could dispatch the card to its own fold, and the developer dissolved that fold on
2026-09-18 (R-CC14). With the seam kind-blind a sixth member buys nothing an engine reads and costs:
two kind-keyed tables that fail loud (`routes/grid/_shared.py:248` KeyError on every card grid
render; `ledger_account_service/_counters.py:141` ValueError at the deploy resync on a card true-up
with a non-zero correction), six sites spelling "records are the fact" as `is PLAIN`
(`_cash_flow.py:418`, `:736`, `_outstanding.py:311`, `_net_worth.py:394`, the two tables' PLAIN
rows) that would each need a second member, and the flip learning a twin at every PLAIN arm.
**Rejected also**: a `CardKind` enum (one boolean has no second value); INTEREST-kinding the card
(that accrual is a modelled return on an asset with an APY row, and `R-FO` would book a card true-up
as interest income). This SUPERSEDES the step `CC0a`'s "REVOLVING projection kind" and the
Architecture's precedence sentence.

The one seam surface that changes: `balance_at/_liability.py:95-101` holds every non-loan liability
FLAT forward "because it has no forward model". False since X-g2b: the fold's PLANNED tier is a
forward model for every account. The arm becomes kind-blind -- gated only by `configured_loan`, a
non-loan liability reads `balance_at` at each future sample date -- so the net-worth horizon carries
the card's projected balance, and a plain liability with projected rows stops holding flat too. This
is CC1c as the developer shrank it (R-CC14).

### 3.2 A purchase is a movement ON THE CARD, read on the card; the plan item never moves (R-CC15)

Today `fk_transaction_entries_parent_account` (`transaction_entry.py:232-237`) holds every
movement's `account_id` equal to its plan row's, AND the fold reads a movement on its PARENT's
account: `cash_ledger/_events.py:750` `_posted_purchase_facts` filters
`Transaction.account_id == account_id`, never `TransactionEntry.account_id`, and
`_cash_periods.py:396` `_budget_legs` and `:453` `_cash_sums` inherit that attribution from the
walk. The posted LEDGER already attributes by the movement (`_posting_purchases.py:180`
`_ledger_account_for(entry.account_id)`). The two agree today only because the key makes them equal.
The app carries the evidence that the premise is a card's to break:
`ck_transaction_entries_card_purchase_clears_nowhere` (`:278-287`: "A CARD purchase never touches
checking -- it leaves through its own CC Payback sibling -- so this link, which is scoped to the
ENVELOPE's account, could only ever claim that the checking statement showed it. False by
construction, and unwritable rather than merely unoffered. The credit-card arc revisits it (CC1b)").

**The design**: a movement names its own account -- the account its money moved through -- and is
READ on that account by every reader; its plan item's `account_id` is where it is EXPECTED to be
paid from (3.3). The composite key is re-cut to a plain `transaction_id` FK (so `X-bi-6`'s "restore
NO ACTION" clause has no object: named in 2.1); `fk_transaction_entries_reconciled_by` (`:244-248`)
then scopes a clearing link by the MOVEMENT's account, which is what a card statement clearing a
card purchase needs; the CHECK above and `TransactionEntry.is_credit` are DELETED with
`credit_payback_id`, and `movement_cash_leg`'s `if entry.is_credit: return 0.00` arm
(`_cash_leg.py:345`) becomes structurally unnecessary.

**What it asks of `X-bi-4`, stated as the fork the coordinator recorded on its entry**: the fold's
movement predicate becomes `TransactionEntry.account_id`, not the parent's. Under today's equality
either predicate proves X-bi-4's identity, so X-bi-4's spec does not say which; the card needs the
movement's. Until X-bi-4 re-points, a cross-account movement would be read by the fold on the
parent's account and by the ledger on its own -- two answers -- so the card's doors (CC-5) wait for
X-bi-4 and the key is re-cut WITH it.

**The readers that assume equality today** (the neutral review's census, 2026-09-18), each a named
item of CC-5 or of the bank-side leaf, none a branch on a card:

| reader | today | under the design |
|---|---|---|
| `cash_ledger/_events.py:750` `_posted_purchase_facts` | parent's account | the movement's (X-bi-4) |
| `posting_service.py:611-612`, `:787` self-heal scope `(txn.account_id,)` | re-derives the parent's account only | the set of accounts the row's movements touch |
| `status_seam/_covering.py:294-302` `_mirror_assertion`, `:414-415` `record_clearing` | copy the ROW's `reconciled_by_id` onto its covering movement | a movement on another account carries its OWN clearing link (the checking statement never showed it); the row's link stays the row's |
| `statement_match/_candidates.py:302-309`, `:709` `_transaction_candidates` + `_covering.py:233-240` `covered_cash_leg` | a settled row is offered on the parent's statement at `settled_family_leg`, and covering movements are never candidates (`:791-799` `~covering_clause()`, a clause already keyed by the MOVEMENT's account) | a row is offered on the account of its MOVEMENT'S money; a covering movement on another account is the candidate on that account's statement |
| `reconcile_service/_purchases.py:150-155` | outstanding purchases scoped by the parent's account, `is_credit IS FALSE` | scoped by the movement's account; the flag is gone |
| `statement_match/_create.py` `_born_purchase` -> `entry_service/_doors.py:369` | a minted purchase takes the parent's account; `statement_match_members`' composite key (`statement_match.py:287-291`) holds the member to the statement's account | a minted purchase takes the STATEMENT's account (a card line files into a checking envelope as a movement on the card); the member key holds. BUILT, task#5051 |
| `statement_match/_container.py:418` | a NEW envelope is placed on the statement's account | placed on the owner's budget account (checking), its first purchase on the statement's. BUILT, task#5051 |
| `transfer_service/_endpoints.py:288-295` `_apply_endpoint_move` | assigns movements by hand and relies on the cascade | assigns by hand alone; the comment goes |
| `entry_service` and the settle door | `transaction_entries.user_id` is the AUTHOR (`from_scratch_architecture.md:486-487`), so no composite key can hold the tender account to the owner | the door gates the tender account against the ROW's owner (`txn.user_id`), never `current_user`: a companion reaches the row through `auth_helpers.get_accessible_transaction` (`:377-417`) and does not own the card, so a gate on the caller would refuse every companion swipe and break `R-CC11`; the card picker is otherwise an IDOR |
| `cash_ledger/_amounts.py:509-518` `_entry_checking_impact`, `_cash_leg.py:63` `credit_entry_sum`, `:122-126` `posted_purchase_sum`, `:131` `settled_cash_leg`, `:250-267` `off_statement_sum` | `is_credit` is the PROXY for "this purchase's money is not on this account": a card entry is bucketed `sum_credit` and left out of the reservation | the proxy is the entry's own account: `entry.account_id != the fold's account`, an arm CC-5 adds BESIDE the flag's; the flag's arm stays until CC-7 has converted the 20 legacy lines that carry it (they sit on checking with the flag as their only mark), and CC-7 deletes the flag, its arm and the CHECK together. Deleting the flag first would move the 12 Paid envelopes' cash legs on checking by their card sums (up to `$2,372.75`) on a leaf that is not a money mover, and would destroy the fact the envelope clause needs. Without the re-key an UNPOSTED card swipe in a checking envelope floors checking's reservation and counts against its Projected End Balance -- the double count 3.3 exists to prevent. These files belong to the balance and bank-import lanes (read, never edit; coordinated at build) |
| `posting_reads.py:316`, `:420`; `_posting_purchases.py:80`, `:114` `purchase_posts`; `utils/entry_partition.py:46` | the posted-ledger oracle and the poster branch on `is_credit` | branch on the entry's account |
| `recurrence_engine/_amounts.py:100-106` + `_recurrence_common.classify_maintain_work` | the RETAINED-conflict arm exists because the composite key CASCADES an account move onto the entries | re-cutting the key deletes the arm's reason; the arm goes with it |

Two doors, one writer:

- **Charge a bill to the card** = settle the bill with its covering movement's `account_id` set to
  the card. `status_seam.apply_status_change` already writes the covering movement
  (`_covering.py:354-368` builds it with `account_id=row.account_id`); the `Settlement` record gains
  the tender account, defaulting to the row's expectation (3.3), else its own; a statement-driven
  settle forces tender = the statement's account. The door takes the movement's DAY (default the
  act's day; basis `entered`, the owner's word), and the books boundary refuses a day on or before
  the card's opening. A bill's ONE movement is on the card; the bill's leg on checking is zero by
  construction (R-FM's identity); undo is the ordinary revert, which deletes the movement.
- **A card swipe in an envelope** = `entry_service.create_entry` with the card as the purchase's
  account. The envelope's spend is the sum of its purchases whatever account each moved through, so
  the budget reads right and each account's balance reads right.

No `charged_from_account_id`, no retarget, no ghost row derived from provenance (R-CC9's ghost row
IS the plan row, still on the paycheck grid, with its money elsewhere), no `card_charge_for_id`, no
aggregate card-side row kept in step by a sync matrix (CC3c's
`ONE settled card-side EXPENSE = credit-entry sum`, a stored derivation N-351 already names), no
`is_card_tender` rename (R-CC7 is re-opened: the flag is deleted, not renamed). The census of the
name is `grep -rn is_credit app/ --include='*.py'`: 16 files outside the two workflow modules
section 4 deletes, of which the STATUS predicate `balance_predicates.is_credit(txn)` (`:459`, read
at `mutations.py:247`) and the docstring mentions are CC-7's, and every FLAG reader -- the table
above plus `entry_service/_refusals.py:460` and `schemas/validation/entries.py:69`, `:129` -- is an
item of CC-5, CC-7 or the bank-side leaf.

**Worked example, row 2773 on production** (`$1,958.87` Family, period 2026-07-16, today Credit with
a Paid payback): from scratch it is the same plan row on the paycheck grid, settled, with ONE
movement of `$1,958.87` on the card dated the day he swiped; checking's fold sees nothing on that
day; the card's fold sees `-$1,958.87`; the card's August statement line for it clears that
movement; the cash leaves checking on the card's due date inside the derived payment (3.5). Envelope
2276 (two card purchases, `$181.58`, payback `$123.18`): two purchase entries on the card, `$181.58`
of Family spending attributed where it belongs, and no "CC Payback" row anywhere.

### 3.3 Where a plan item is EXPECTED to be paid from -- FORK Q1 (the grid's identity)

Recording is 3.2. PLANNING needs one more fact: a bill that is always paid by card (Netflix, the
phone) should not be counted against checking's projected balance in its own period and then again
inside the card payment; and the developer wants to see on the grid that a row is a card row before
it is paid. The grid today is ALREADY keyed by paycheck: its rows are
`(category_id, template_id | name)` (`grid_view_service.py:46-59`, `:169-172`), its columns are
periods, and the ONE account fact is a filter, `Transaction.account_id == account.id` at
`routes/grid/page.py:311`; the keyboard model and the popovers carry `txnId` / `periodId` and no
account; `grid_edit.js` names an account only on the empty-cell CREATE path. Three shapes:

| | B. a plan item lives on the account expected to pay it; the grid shows the paycheck's rows across the owner's cash-flow accounts (recommended) | A. plan items stay on checking; a `paid_from_account_id` on the DEFINITION says the tender | C. per-account grids, no expectation |
|---|---|---|---|
| the fact | none new: `transactions.account_id` means ONE thing, "the account this item's money is expected to move through", which is what the covering movement already defaults to | a nullable column on `transaction_templates` (NULL = the item's own account), inherited by every row; the settle default reads it | none |
| the grid | the filter at `page.py:311` widens from one account to the SET the ruling names, "checking and its cards": the owner's default grid account (`user_settings.default_grid_account_id`, else the first active checking account -- `resolve_grid_account`'s own steps 2-3, `account_resolver.py:223-236`) plus the owner's active revolving accounts, a NEW predicate, because `is_cash_flow_account` (`:90-91`) is only "not amortizing" and admits the IRAs and the savings accounts; the balance line stays ONE account's, any member of the set (default the primary, an override within it as today; an override naming an account outside the set keeps that account's single-account grid as today, with no chip and a zero term); a CELL on another account names no account (it carried an account chip until ruling#6211; a definition moved between tenders keeps its settled cells on the old account, so one grid row can hold cells on two accounts: `grid_view_service.py:52-59` keys rows by `(category_id, template_id | name)` with no account); the create popover takes an account (default: the balance line's) | unchanged filter; a card chip read off the definition | card bills live on the card's grid; checking's grid shows only the payment |
| the fold | UNTOUCHED and kind-blind: each account's fold loads its own rows (`_facts.py:471-474`, `:560`) and, after 3.2, its own movements | `planned_cash_rows` gains a two-arm predicate joined to the definition (budgeted here with no expectation, OR expected here) on BOTH accounts' folds -- a tender branch INSIDE the fold, the thing 3.1 and 3.2 delete elsewhere | untouched |
| the grid identity (R-K: `balance[p]-balance[p-1] == net[p] + timing + book_vs_bank + contribution + accrual`) | `net[p]` is the PAYCHECK's budget (both accounts' `_budget_legs` composed in the grid reader) and the balance is one account's, so the identity gains ONE named term, `elsewhere[p]`: rows of this paycheck whose money moves on another account -- which is exactly the figure the cheat shows the owner today as the Credit rows' total | the same term is needed, or the cells and the subtotal part (the review measured it: a card bill's cell renders on checking's grid while `_budget_legs` drops it from the subtotal) | no term; the budget is split across grids |
| what it costs | the widened filter; the composed subtotal and its term; an account on create; a chip (gone since, ruling#6211). Moving a bill between tenders is a plan edit of `account_id` (a projected row has no movement; a settled row's account is not moved -- its next occurrence is) | one column, one join, the same term, a settle default, the same chip -- and the branch in the fold | the budget in two places, the thing the cheat exists to avoid |
| fences it deletes | the cheat's `Credit` status as a planning device; no expectation column to keep in step with the account | the same status | none |

**The same set, read everywhere a paycheck's plan items are read.** The grid is one of at least four
owner-facing readers scoped to ONE account by `Transaction.account_id == account_id`:
`dashboard_service/_bills.py:78` (the upcoming bills), `spending_analysis.py:194`, `:258` (the
spending report) and `calendar_service.py:412` (the calendar). Under the ruling the phone bill lives
ON the card, so a reader left at one account drops it from the dashboard, the report and the
calendar; every one of them reads the set through the one predicate (CC-4).

**Worked example**: the developer's phone bill, `$45` on the 5th, always on the card; a grocery
envelope `$500` with a `$120` card swipe. Under B: the phone row is a card row and shows on the
paycheck grid; its `$45` sits on the card's projected balance; the grocery envelope is a checking
row whose `$120` purchase is a movement on the card; the paycheck's expense subtotal reads `$545` of
budget; checking's balance line moves by `$380` and the identity's `elsewhere` term reads `$165`;
the card payment brings `$165` back onto checking's grid as one payable when he pays (3.5). Under A:
the same figures, with the `$45` routed by a definition column and the fold deciding per row which
account a plan row belongs to. Under C: the phone row is on the card's grid and the owner reads two
grids to see one paycheck. Recommendation: **B** -- it is the from-scratch reading of the column the
app already has, it keeps the fold kind-blind and account-keyed, and its cost is one widened filter
and one honest term on the grid's reconciliation row. (The first draft recommended A and graded B as
"the largest UI change the app has had"; the review measured the grid's keying and refuted that
cost.)

**RULED 2026-09-18 (developer): B, `credit_card:R-CC16`.** The option text as picked:

> "No new column. A plan item's account_id means one thing: the account its money is expected to
> move through. The phone bill is a row ON the card; the grocery envelope is a row on checking whose
> `$120` swipe is a movement on the card. The grid's one filter widens from 'this account' to 'the
> owner's cash-flow accounts' (checking and its cards; loans and investments stay out), the
> Projected End Balance stays ONE account's (checking's, chosen as today), a row on another account
> carries an account chip, and the create popover takes an account (default: the balance line's).
> The fold is untouched and stays kind-blind. The grid's reconciliation row gains one named term,
> 'on other accounts'."

*Two of its clauses have ended since: the account chip by ruling#6211 (2026-12-22), and the "on
other accounts" term by ruling#2926 (2026-11-05).*

Before picking, the developer asked how it works in practice and gave the context that amended 3.5
(the payment mode, payments since close, the partial payment); his words are recorded there. Note
the word EXPECTED: the row is the expectation, the movement is the fact (3.2), and a summary that
drops it collapses the two.

### 3.4 The statement cycle, and where the statement balance comes from -- FORK Q3

`budget.credit_card_params` (one row per card per effective date since step#2331, one with none
since step#6149, CASCADE, born with C13-c's owner key): `payment_due_day` (SmallInt, CHECK 1-31,
month-end clamp through `utils/dates.py`'s `clamped_day`), `days_from_close_to_due` (SmallInt, CHECK
1-28), `min_payment_percent` Numeric(5,4) (the form takes a percent, the column stores the
fraction), `min_payment_floor` Numeric(12,2), `cashback_rate` Numeric(5,4) default 0,
`auto_redeem_threshold` Numeric(12,2) NULL (NULL = manual only), `credit_limit` Numeric(12,2) NULL
(utilization only). No auto-create: a card with no params row is a dormant plain liability and every
card feature gates on the row. APR rides `budget.rate_history` unchanged: account-scoped,
effective-dated, CHECKed to [0,1]; the loan loaders resolve through `LoanParams` and never see a
card row; the card gets its own thin loader and a card-gated write route.

**The terms are a DATED SERIES** (step#2331, developer ruling#2333, 2026-11-02; R-FI's rule 1). Each
row is the whole term set in force from its `effective_date` until the next row's (the starting
terms, which have none, until the first's), and before the earliest row the earliest (it holds flat
backwards, R-I's shape, so a card with one row derives exactly as the undated row did). Saving the
form for a date creates that version or corrects the one already on it; a version can be removed
(ruling#2587) except the card's only one. So a change of terms governs from its day: every statement
that closes BEFORE that day, and every reward on a day before it, stands. The one exception is a
version dated before the earliest, which takes over the days the earliest held flat, as the nearest
terms anyone stated for them. The one walk is `card_statement.terms_in_effect`, and every reader
takes it: a statement the version in force at its CLOSE, a reward the version in force on its
purchase's day, and an automatic redemption the version in force the day before it, whose cash back
reached the threshold (3.7).

A STATEMENT is DERIVED (R-CC2): `card_statement.py`, pure, every function that reads the terms
taking the card's SERIES and picking the version itself -- `cycle_containing`, `statement_sequence`,
`due_date_for` and `minimum_payment` (the last two on the close's version). Whether the prior
statement was paid in full by its due date is the card payment rule's figure at that date's end,
which reads the fold, so it lives in the balance seam (`StatementToFallDue.grace_kept`,
ruling#5785). The minimum = `max(floor, round_money(pct x balance))` clamped to the balance, all
Decimal, `round_money` at the boundary only. The statement balance is the fold at the end of the
closing day, `balance_at.statements_to_fall_due`'s. The finance charge is 3.6's.

**The close is counted back from the due date** (step#6149, 2026-12-23). The issuer holds the due
date to one day of the month, as 12 CFR 1026.7(b)(11) requires, and closes each statement the same
number of days before it. So a day is a close date when that day plus the version's days is the
version's due day, clamped, by the version in force on that day. Due the 7th and 25 days, the
statement due Mar 7 closes Feb 10, the one due Apr 7 closes Mar 13 and the one due Jan 7 closes Dec
13: a different day of the month after a short one, which the one closing day this section first
stored could not say (it worked the due date out from the close, R-CC26). The days are 1 to 28: two
due dates are never under 28 days apart, so while the terms stand a statement has fallen due by the
next close. A change of them can close the next one sooner, as the example below does.

**One form of the rule is held.** An issuer that closes on one fixed day each month instead is not
modelled: for such a card this form is up to three days off after a short month. The one card here
counts back, so the second form waits for a card that needs it.

**The closing day is the last day of its cycle** (step#6149). A cycle runs from the day after one
close through the next, as the issuer prints it ("Nov 13 - Dec 13, 31 days"), and the balance is
taken at the end of the closing day. A purchase posted that day is on the statement closing that
day; a payment dated that day lowers that statement, and is not a payment toward it. Read on the
closing day itself, the statement is still open.

**The owner copies two dates off one statement, and never counts days** (ruling#6321): the last day
of the billing cycle and the payment due date. The due day is the second's day of the month and the
days are the difference; neither date is stored. A pair not 1 to 28 days apart is refused, and so is
a due date on the last day of a month shorter than 31 days, which could mean two due days. After
each save the page says when the next statement closes and falls due, to check against the upcoming
closing date the statement prints.

**The first terms carry no date** (step#6149, ruling#6358). The first save asks for no "Effective
from" (ruling#6321), so none is stored: they are the card's STARTING TERMS, `effective_date` NULL,
at most one row per card, before every dated one. A day worked out for them (the closing date typed,
as first built, or the day the books open) does nothing while they are the earliest, and becomes a
change nobody stated once a real one is entered from before it. A form with no date box makes the
starting terms or corrects them; a date box sent blank is refused. A card whose starting terms are
removed is governed before its first dated row by that row, as below.

**A change of either fact cuts one TRANSITIONAL cycle**, from the last close under the old terms to
the first under the new, short or long by the date the owner enters: Regulation Z's own exemption
from the equal-cycle rule for a cycle that changes the closing date (official interpretation comment
2(a)(4)-3). ruling#2333's example, in these terms: due the 15th, 23 days, through February; due the
30th, 25 days, from Mar 1. The Feb 20 statement is Jan 24 - Feb 20, due Mar 15 by the old terms; the
next is Feb 21 - Mar 5, due Mar 30 by the new. A month holding a change can hold two closes (due the
30th, 25 days, until Mar 9, then due the 19th, 25 days, from Mar 10: Mar 5 and Mar 25), which is why
nothing is keyed by month.

**A version dated ON a close date governs the statement closing that day.** The close date is the
closing date the issuer prints, and an issuer applies a change effective on a date to the billing
cycle that contains it, the one closing on or after it. So a "statements closing on or after Mar 5"
change entered as Mar 5 makes Mar 5 the first close under the new terms, and a change dated on an
old close date (due the 30th, 25 days, from Feb 20) makes the cycle that would have closed then the
changeover one, Jan 24 - Mar 5. Reading the version in force on the day BEFORE the close would make
the first change close on Apr 5 instead; the two readings agree whenever the date is not a close
date.

**The card's actual closing balance is an OBSERVATION**, typed on the cockpit or carried by the
card's statement file (3.11), and it lands in the level relation exactly as a bank's closing does
(`account_anchor_history`, an import's row naming its import, the owner's `uncorroborated`). Until
the flip, one the owner types resets the card as it resets checking, and one a file carries resets
neither (`owner_declared_clause`, R-IS); after `X-bj-2` neither moves anything, and each yields
`discrepancy = observed - computed`, shown on the card cockpit with the four remedies. The card is
just another account to X-bj.

**FORK Q3 -- what prices the payment: the app's derived statement balance, or the observed one?**

| | (i) the FOLD at the close (recommended) | (ii) the observed level on the close day when one exists, else the fold |
|---|---|---|
| the rule | `statement_balance` is one walk: the card's fold at the close instant. An observation is compared, never substituted | two sources for one figure, chosen by presence of a level row |
| when the app is behind the card (a purchase not yet recorded) | the payment under-states; the cockpit shows the discrepancy and the fix is to record the purchase (the feed does it), after which the payment is right | the payment is right at once; the discrepancy still shows; the missing purchase stays missing |
| rule 14 | one producer | the "which authority wins" branch `X-bj` dissolved for checking, re-erected for the card |
| worked, close 09-20: app says `$1,234.56`, statement says `$1,240.06` | payment projected `$1,234.56` until the `$5.50` line lands; then `$1,240.06` | payment `$1,240.06`; the `$5.50` is a discrepancy the fold never absorbs |

Recommendation: **(i)** -- it is the design the level relation was ruled for (R-IS: "a level never
moves a balance"), and the feed makes "record the missing purchase" one click. (ii) is a plug with a
prettier name.

### 3.5 The payment is a recurring transfer priced by the card

**What the developer does today, in his words (2026-09-18, before ruling Q1)**:

> "Right now the single most important row on the grid is the Projected End Balance which show my
> estimated cash on hand after every bill has been paid and all income has been received for that
> pay period. This is how I determine the health of my finances and whether I can afford a purchase
> or if I need to cut spending or transfer money from savings. I'm currently using my credit card to
> carry expenses if I need to move an expense from one paycheck to another. For example, with my
> biweekly paycheck, sometime my bills cluster in one pay period so I'll pay for groceries on the
> credit card then pay it off out of the next pay check. The money still comes out of checking. The
> only thing that changes is when the money comes out of checking. This is why my cheat has been
> effective so far. ... Most expenses come out of checking by default. There are a few that are
> charged to my credit card by default though. One feature that I can't do easily now is make a
> partial payment to the credit card. For example, I have `$500` worth or credit card charges but I
> only want to pay `$300` off now. Currently, the app doesn't handle this well and I have to mark
> individual expenses paid even if the totals don't match exactly."

Three things follow -- PROPOSED here, and RULED only when Q3's option text names them (coordinator,
2026-09-18); together they would AMEND R-CC3's "ONE auto-maintained projected transfer per statement
on the due date":

1. **The payment has a MODE, and one of them is his practice.** `budget.card_payment_settings` (1:1
   `transfer_template_id`, the `LoanPaymentSettings` shape, born with C13-c's owner key;
   `payment_mode_id` FK to seeded `ref.card_payment_modes`): `every_paycheck` (a payment at each
   payday for what the card holds at that payday -- the cheat's behaviour, as ONE row per paycheck
   instead of one payback per expense), `statement_balance` (the fold at the last close, on the due
   date -- R-CC3's shape), `minimum_payment` (3.4's minimum, on the due date), `fixed` (the
   template's own series, rule 3). The setup flow mirrors the loan payment flow and creates ONE
   RECURRING transfer definition checking -> card per card, held by a unique key over the card on
   `card_payment_settings` (a placed one-off into the card is a second, rule-less definition,
   `R-BAL20`, and an extra payment), whose cadence is the mode's: the owner's pay cadence for
   `every_paycheck`, monthly on `payment_due_day` otherwise; seated at the NEXT payday or due date
   under `R7f`'s rule rather than the opening bound; its rows' due date is `R5`'s `due_on`.
2. **Every derived payment SUBTRACTS the payments and credits made since the figure it prices from**,
   floor 0: statement mode = the fold at the last close less payments and reward redemptions
   credited since the close; every-paycheck mode = the card's balance at the payday less payments
   since the last payday. So a partial payment shrinks the next derived one by construction and the
   remainder rolls; if a due date passes with a remainder, 3.6's interest accrues on it and the
   cockpit shows the projected charge (post-`R16-d`, per `R-CC19`).
3. **A partial payment is a placed ONE-OFF transfer into the card** of the owner's own figure (OWN,
   rule 1) in whichever paycheck he picks -- `X-ci`'s one-definition shape for a transfer, nothing
   card-specific -- and it shows on the paycheck grid as a payable in that period. No per-expense
   marking: the card's balance is one number and payments are amounts. (AMENDED the same day by
   `R-CC22`, below: the partial is the payday row's figure typed over; a placed one-off is an EXTRA
   payment.)

The rows are priced by a **CARD rule** in `cash_ledger/_amount_rule.py` / `_amount_source.py`: a
refinement of rule 3 read through the LINK (`template.card_payment_settings`, as
`is_loan_payment_definition` reads the loan's settings row in `_amount_rule.py`;
`AmountRule.LOAN_PAYMENT` is the resolver's own refinement and no `AmountSourceEnum` member,
`enums.py:583`) -- never a new enum member, which `X-au-l` deletes. The row stores no figure (R-FI).
The pricing needs a balance-at-T from inside `cash_ledger`, which imports nothing of `balance_at`
(grep: 0 hits, while `balance_at` imports `cash_ledger` ten times); the loan precedent prices from
terms and needs no fold, so this is NEW ground: the read pass injects the deriver (the
`_memoize_once` shape, `_positions.py:486-488`), and CC-6's design loop states it. The balance it
reads is the fold at the END OF THE DAY BEFORE the row's day (the amendment below), which
`sample_cumulative`'s on-or-before read answers and which excludes the row's own leg -- the fold's
PLANNED tier carries every live projected transfer leg the account is on (`_facts.py:471-474`), so a
row priced AT its own day would count itself.

**RULED 2026-09-18 (developer): (i), `credit_card:R-CC18`, which AMENDS R-CC3.** The option text as
picked:

> "ONE payment DEFINITION per card, a recurring transfer checking -> card, with a MODE on
> card_payment_settings: every_paycheck (a payment at each payday for what the card holds at that
> payday -- what the cheat does today, as one row per paycheck), statement_balance (the FOLD at the
> last close, placed on the due date), minimum_payment, or fixed (the template's own series). Every
> derived payment subtracts the payments and credits made since the figure it prices from, floor 0,
> so a partial payment shrinks the next one and the remainder rolls. A partial payment is a placed
> one-off transfer into the card of your own figure in the paycheck you pick. The card's observed
> statement closing is a LEVEL compared beside the fold on the cockpit, never substituted into the
> payment. Amends R-CC3."

The three items above are therefore no longer proposed; 3.4's Q3 (the fold, never the observed
level, prices the payment) is answered by the same text.

**AMENDED 2026-09-18 (developer, the same day, `credit_card:R-CC22`), after the second neutral
review measured the text above against its own worked example.** Read literally in `every_paycheck`
mode the subtraction clause DOUBLE-COUNTS: the card's balance at a payday already nets every payment
settled before it (`cash_ledger/_walk.py:350` keys each fact by its `settled_on`), so subtracting
them again makes the Oct 8 row `$0` for `$200` owed; a one-off placed beside a `$500` payday row is
`$800` of outflow in P2; a row priced AT its own day counts its own leg; and a payday row paid late
(after the next row priced) is paid twice. The option text as picked:

> "A payday row prices at the card's balance at the end of the day before its day (so it never
> counts itself), less every OTHER transfer or credit into the card dated on or before its day that
> is not yet inside that balance (placed but unpaid, or paid later), floor zero; so a one-off placed
> in the same paycheck shrinks the row and the paycheck's total stays the card's balance. Paying
> LESS than the balance is typing my own figure over the row (`$300` over `$500`); the next payday's
> row reads the balance then (`$200`). The same rule prices statement_balance and minimum_payment:
> the close's figure less every transfer or credit into the card dated after the close and not yet
> inside it. A purchase made on the payday itself rolls into the next row. Amends R-CC18's
> every_paycheck, subtraction and partial-payment sentences."

Later rulings amend this rule. Among them, made while CC-6 (step#1033) was built: ruling#2887 caps
every row at what is left of the balance now, and ruling#4258 (2026-11-14) counts payments alone in
the minimum's subtraction, so a refund or a redemption lowers what is owed, and with it the
statement balance and everything on the card, but is no payment toward a minimum. The rule as built
is stated once, in `app/services/balance_at/_card_payment.py`'s module docstring.

The typed figure is the override a generated transfer row already carries and keeps through
regeneration (`transfer_service/_amount.py:48-66`; the maintain pass selects "projected, not
overridden", `transfer_recurrence.py:295-299`; the loan payment does this today), and a placed
one-off is dated its paycheck's first day, the payday row's own day
(`transfer_recurrence.py:262-266`), which is why same-day netting is the rule. Rejected: no
same-paycheck netting (the `$800` path stays open and a late-paid row is paid twice); the text as
first ruled (the `$0` row).

**Projected End Balance is unchanged in meaning**: checking's cash after every checking outflow of
the period, including whatever card payment sits in it. Money put on the card reaches that row when
a payment brings it back, which is the timing the card is being used to choose; the grid carries the
`elsewhere` term per period (3.3) and the card's owed balance as a chip, so affordability stays
readable at a glance.

On checking's grid the payment is the transfer's checking leg, a payable in the due date's period
(R-CC10, structural under `transfer_legs.TransferLeg` since X-bi-6a); the timing shift R-CC12
accepts is the correct one. Underpayment (payment < minimum) warns -- a non-blocking notice with a
one-click "pay statement balance" that flips the mode, which is a rewrite of the transfer's
recurrence rule (the PERIOD unit to MONTH on `payment_due_day`, `recurrence_rule.py:343-402`) and a
regeneration of its projected rows through the maintain pass, stated so because it moves rows.
`R-GJ`'s parked card-payment bank lines get their home through `bank_import:X-gl`'s TRANSFER verb: a
Capital One payment on the CHECKING statement is disposed TRANSFER against the transfer's checking
leg; the same payment on the CARD statement against its card leg.

### 3.6 Interest is a real row of a card-owned definition, worked out from the card's own balance

When grace fails the card charges interest; the statement will show it as a line. From scratch it is
a row of a DEFINITION the card owns (`credit_card_params.finance_charge_template_id`, the
`SalaryProfile.template_id` precedent: a definition whose rows are priced by a relation, rule 2
being a subset of rule 3), monthly on the statement close (step#1247). The cycle ends with its
closing day (3.4), so a charge posted that day is on the statement that closes then and prices that
statement's own cycle. `$0.00` when grace held, which is an honest projected row and writes no
movement when it settles at zero (R-BAL40's rule).

**The figure is the card agreement's** (ruling#6125; step#1246, whose decisions hold the options and
why). Each day of the cycle, `balance x APR / 365` accrues on what the card owes that day, and joins
the next day's balance; the sum is rounded once, at the close (`card_interest.cycle_interest`). The
APR is the one in effect that day. `R-CC8`'s average daily balance is that sum without the
compounding, which the agreement adds.

**What accrues follows two statements**: the one the cycle opened on, and the last to fall due by
the day it opened, each by whether it was paid in full by its due date
(`balance_at/_card_interest.py`):

| the earlier one | the one the cycle opened on | what accrues |
|---|---|---|
| paid | paid | nothing |
| paid | missed | what was still unpaid at its due date, from the cycle's first day (12 CFR 1026.54(a)(1)(ii): what was repaid by then never accrues), and new purchases |
| missed | paid | what was owed, until it is paid off, and no new purchase |
| missed | missed | everything owed |

A payment counts from the day its money arrived (finding#6106), a refund from the day it was made
(ruling#5785), and a purchase from the day it was bought, never before the cycle opened; the day it
posted decides only which cycle holds it. A statement not due until the close or later has lost no
grace yet.

The balance updates since the cycle opened are added up (ruling#4178). A net drop comes off what the
cycle opened on, as a payment in time or a statement entered too high. A net rise is a new purchase
on the day of the update, because an update never moves what a statement held (ruling#4159).

**The charge can be not worked out, which is never `$0.00`**: where it rests on a statement that
closed before the card's books open (unless they opened owing nothing), or where a balance accrued
on a day with no APR stated.

**The daily rule is a function, not a member of the loans' list** (`app.utils.money.daily_interest`;
step#1246's first decision, which departs from ruling#695 and ruling#3354). This section had it join
`recurrence:R16-d`'s list as `DAILY_ACTUAL_365`. Only a loan stores a member of that list, and a
loan's replay prices a whole window on one balance, so a loan naming the member would be charged
wrongly. A card stores no convention. The rule still has one home: a loan that accrues daily
(step#3355) calls the same function.

**RULED 2026-09-18 (developer, Q4, `credit_card:R-CC19`): the card's interest WAITS ITS TURN IN O6**,
which it did: `recurrence:R16-d` shipped first. The option text as picked:

> "R16-d stays where the outcome order puts it (after R16-c, in O6). The card's interest leaf is
> ranked after R16-d; every other card leaf proceeds. Cost: cycles where grace is lost carry no
> projected finance-charge row until O6 reaches R16-d -- the cockpit still shows the lost grace and
> the remainder, and the real charge arrives on the feed. No loan step is pulled forward for the
> card's sake."

Until step#1247 makes the row, the cockpit's grace state and the remainder are the card's whole
interest surface, and a real charge arriving on the feed settles as an unplanned card row; 3.5's
sentence that a remainder carried past a due date "accrues 3.6's interest" and `R-CC3`'s "plus a
projected finance charge" both read as AFTER step#1247, and the re-mint records `R-CC3` as amended
by `R-CC18` with that clause deferred by `R-CC19`. Confirming the real charge is the ordinary
settle: the feed's line matches the row, or the owner ticks it. No `system_origin_id` column (R-IY:
the row's definition already says what it is), no sync that creates and deletes a conditional row,
no fourth pricing FK (the step `CC4d` is re-opened: the row carries `template_id` and satisfies
`ck_transactions_one_pricing_link` at `<= 1` today and at `= 1` after `X-bi-7d`).

### 3.7 Cash back is one walk from the books' opening; a redemption is an entry under one item

**RULED 2026-12-21 and 2026-12-22 (developer), while `CC-9` (step#1038) was built, in place of this
section's first text.** That one rounded the whole history's cash back once, had no figure for the
cash back held when the books opened, gave a manual redemption no definition of its own, and stored
one projected row at a time for an automatic one. The rulings amend `R-CC4` too, where it has every
redemption a recorded event: an automatic one is worked out until the statement that shows it
records it. The walk as built is stated once, in `app/services/balance_at/_card_rewards.py`'s module
docstring. The option texts below are as picked; "[...]" leaves out an example measured on the
owner's own statements, or a word on the build's order, which the ruling's card holds.

`cash back(T) = held at the books' opening + earned through T - redeemed through T`

One producer (`balance_at.card_rewards`). It is a figure beside the card's balance and no part of
it: what the card owes falls when cash back is redeemed, never when it is earned.

**What a purchase earns** (ruling#5566, and ruling#5571 for the day):

> "Each purchase on its own, to the cent (half-up), a refund taking back its own rounded figure.
> [...]"
>
> "The day it was bought (ruling#2333, as credit_card_params states it), the cash back counting as
> earned on the posting day."

So a purchase earns `round_money(rate x amount)`, `rate` the `cashback_rate` of the terms version in
force on the day it was bought (3.4), and earns it on the day it posts. Three `$10.30` purchases at
1.5% earn `$0.15` each, `$0.45`, where rounding their `$30.90` once gives `$0.46`. With the rate
going from 1.5% to 2% on Mar 1, `$100.00` bought Feb 28 and posted Mar 2 earns `$1.50` on Mar 2.
Rounding each purchase on its own is the issuer's way, measured on the owner's statements; which way
it takes a half cent was not measured, and they hold no change of rate, so the rate's day is a
choice. A payment, income on the card and a redemption earn nothing. An interest or fee charge is
counted as earning, which the issuer never pays, until 3.6's definition tells it from a purchase
(finding#5582). Rejected: one rounding over the whole history, or one for each statement, which both
drift from the issuer's figure; the posting day's rate.

**The cash back held when the books opened** (ruling#5567), `account_openings.opening_rewards`:

> "On the card's opening record, beside its opening balance and dated by the same opening day, so
> correcting the opening corrects both. [...]"

Not stated, the walk counts from `$0.00` and the card's page says so. Rejected: a record with a date
of its own (where the two days part, a purchase between them counts twice or not at all); no figure;
a typed "earned" entry, which is a purchase that never happened.

**A redemption is an entry under the card's one Cash back item** (ruling#5568), a spending item
(ruling#5812), because cash back is "a rebate, never income" (ruling#5373):

> "The card owns one 'Cash back' item, and every redemption is an entry under it: an imported
> cash-back line lands there by itself, and a Redeem button adds one by hand."
>
> "[...] the Cash back item becomes a spending item whose entries are money back; every imported,
> hand-entered or automatic redemption stays under it; all cash back counts under one category he
> picks for the item, Uncategorized until he does. [...]"

It is stored as a refund is, a purchase below zero, and told from one by the item's id
(`card_cash_back_items`, one per card), never by a name, a type or a category. `$25.00` redeemed is
`$25.00` less owed and `$25.00` less spent in the item's category, with Total Income `$0`. The
statement's cash-back line is recorded at import with no press, under the guards a line filed by a
rule gets (ruling#5675), and listed as "Filed at import" (ruling#5726); one the books may already
hold, as when it was entered by hand, waits and is offered as that entry's match. By hand, the card
page's Redeem form takes an amount and the day it was redeemed.

**A redemption is never refused for being more than the cash back covers** (task#6168, decided on
step#1038): the card company is the authority on what it paid out, and this figure runs low wherever
the app has not been told enough. `$18.00` held and a `$1,000.00` purchase no statement has shown
yet: `$33.00` the card paid is recorded, and today reads `-$15.00` until the purchase posts. Nor
could a door hold the two together, since a purchase deleted, an opening restated or a statement
imported moves the cash back under a redemption already recorded. So the walk says the first day a
redemption leaves it below zero, whichever door wrote it: on the Cash back card with what can cause
it, for as long as it is so, and in the answer to Redeem and to an edit or a delete in the
redemption list. A mistyped amount, or one redemption recorded from two forms, shows there only
where it comes to more than the cash back covers.

**One Redeem form records one redemption** (task#6169, decided on step#1038). The form carries a key
made when the page is drawn, and the entry it records keeps it (`transaction_entries.form_key`,
unique for the owner). `$18.00` held and one `$5.00` form sent twice, by a double click or a page
reloaded after it timed out: `$13.00` is left, and the second press says the `$5.00` was already
recorded. Two forms of `$5.00` on one day are two redemptions, and leave `$8.00`.

**Cash back the card takes back is that entry above zero** (task#5679, decided on step#1038). A line
the statement calls cash back that takes money out of the card undoes a redemption: `$25.00` taken
back is `$25.00` more owed, `$25.00` back in the item's category and `$25.00` of cash back held
again. It is recorded at import as a redemption is, under the same guards, and never offered as a
purchase, which would count a reward taken back as spending and earn cash back on it. No real file
holds one (0 of 17 cash-back lines, 2026-12-21).

**A line the statement calls cash back is recorded only as a redemption** (task#6256, decided on
step#1038). It is suggested, and may be matched to, an entry under the Cash back item and nothing
else; a difference in such a match goes on one of its redemptions and never on a new row; TRANSFER
is shut for it; and SKIP, which records nothing, stays open. `$30.00` held and a `$25.00` line
matched to an income row left `$30.00` held, where the card holds `$5.00`. The same money already
written down as something else is named with what to do: delete that row, then record the line. The
rule runs from the line to the row, so a redemption may still be matched to a line whose statement
does not call it cash back.

**Automatic redemptions are worked out, never stored** (ruling#5569):

> "Work out every future one from the plan: exactly the threshold, the day after the balance reaches
> it, every time over the whole plan. Each lowers what the card owes, so the planned card payments
> from checking shrink as they will. Nothing is stored; the statement's real line replaces each when
> it comes in. Swipes from the spending budgets are not planned on the card, so predicted dates run
> a little late."

Each is a credit on the card that is no payment (ruling#4258, 3.5). Owing `$1,000.00` and holding
`$20.00` of cash back, a card that redeems at `$25.00` takes `$400.00` of groceries on Jan 14 and
earns `$6.00` at 1.5%; it redeems `$25.00` on Jan 15 and holds `$1.00`, and its next payment, Jan
16's of everything on it, is `$1,375.00`, not `$1,400.00`.

**Each is on its own day, past or future** (task#6167, decided on step#1038). Nobody records one as
it happens, and the balance on the issuer's site is net of it from that day. So they are worked out
from the books' opening on, each a line of the card's books: the first true-up dated on or after its
day holds it, and the ledger books it where its record will be booked, on the Cash back item's
category. `$1,250.00` bought, `$25.00` redeemed on Feb 4 and `$1,225.00` typed on Feb 10 is
`$1,225.00` owed and paid. Dated the reader's tomorrow, as it first was, it came off that figure
again, and `$1,200.00` was paid. A recorded redemption outranks one worked out: one is worked out
only where, with it taken, the cash back still covers every redemption recorded on or after its day,
and a recorded one of exactly the threshold on that day is that day's own. The card page says when
one has been made that no record shows.

**Both ways of redeeming are the terms' to say**, because "the app needs to accommodate both manual
and automatic redemptions" (the developer's note on these rulings): a version with no
`auto_redeem_threshold` is redeemed by hand, a later one that sets it redeems by itself from its
day, and a redemption by hand is open under either.

**The grid draws no row for an automatic redemption** (ruling#5802: "I don't need a row for cash
back at all as long as it's taken out of the amount owed cell"). A payment one lowers carries a
marker with the exact amount (ruling#5805), the card's payments priced a second time without them:
"$25.00 less: the card redeems $25.00 of cash back by itself on Jan 15." One already made is said in
the past ("the card redeemed"), and one the balance typed from the issuer's site already holds
lowers no payment priced from that balance. A payment none lowers carries none.

**The cash back read off the issuer's site is a check** (ruling#5570):

> "Build it now: he enters the figure and its day, shown beside the app's own figure for that day as
> a check that never overwrites it."

`card_cash_back_readings`, append-only. A difference is shown with what can cause it, and moves
nothing.

### 3.8 What the card refuses

No transfer OUT of the card (no cash advances, no balance transfers):
`_reject_transfer_out_of_revolving` beside `_reject_transfer_out_of_loan` at BOTH of its call
sites -- `transfer_service/_create.py:332` and `_endpoints.py:192` (the endpoint-move door the CC3d
spec missed). `active_accounts_query` gains an orthogonal `revolving` filter; the salary deposit
picker passes `revolving=False`. Money coming in that is no transfer stays allowed: income recorded
on the card or Received into it (ruling#3310), a refund, and a redemption, which is never income
(3.7).

### 3.9 The card's screens

Under the design language and the cockpit grammar (hero + chips + a chart that IS the answer +
supporting cards; tables only for the grid and statements):

- **The card cockpit** replaces `cash_detail` for a revolving account: hero = the balance the app
  derives beside the card's last observed closing and their difference (the reconcile card checking
  has); chips = statement close / due date / minimum due / grace kept or lost / utilization against
  the limit; the chart = the balance path through the cycle with the close and due marked (a shape,
  so a chart); cards = the purchases of this cycle (movements, the one list that is a table because
  it IS the statement), the payment (mode, next amount, pay-in-full), APR history, cash back (3.7:
  earned, the next automatic redemption, the check, redeem). Every figure through the seam.
- **The paycheck grid** (3.3 B) keeps its rows, and no chip names the account one is on
  (ruling#6211); the payment leg is a payable on the due date's period; the `c` key and the
  palette's Credit command become "charge to card" (the picker under the multi-card policy: zero
  cards -> hidden; one -> it; several -> lowest `sort_order`, then id), an ownership-gated door
  (3.2).
- **The savings cockpit tile** for a card: balance, utilization, next payment.

Every screen through the `shekel-design` loop with its own dev-clone live-verify; mockups out of the
repo.

### 3.10 The cutover of the cheat -- FORK Q2 (the one that moves money)

*Corrected 2026-12-22. What was ruled here in September (`R-CC17`, `R-CC20`, `R-CC21`) was replaced
before it was built, by ruling#5552, ruling#5572 and ruling#5573. It folded each old pair into one
checking row, which erased that the money went on the card, and it was chosen to retire Credit,
which stays (ruling#2888). This is what step#1034 built:*

- **The owner acts first** (ruling#5573). Before the release he adds the card, its books opening
  2026-03-27 at the balance worked back from its 2026 file (ruling#5572), and imports that file. No
  payment in full is asked for, and no payback has to be marked paid.
- **The release refuses to install** on a database holding old rows whose owner does not have
  exactly one active card, and while a card payment that one statement shows inside the books has no
  partner on the other, so a card added without its file refuses too, wherever checking's statement
  shows a payment to it. What that does not cover: an owner with the card, and no card payment on
  either statement, passes. Their old rows go on the card and their paybacks go, with no payment in
  the paybacks' place. A database with no old rows and no active card passes untouched.
- **Each old row goes on the card, by a total rule** (migration `3dc073ccf390`). A row in Credit
  becomes Paid with one payment on the card, at its payback's figure, on the day a Credit press
  would give it. An envelope's purchase ticked CC moves onto the card, and no correction line is
  written. Every CC Payback row is deleted.
- **The real card payments take the paybacks' place** (migration `078c307c3932`). Each checking line
  that paid the card, inside both accounts' books, pairs one to one by amount with the card's own
  payment line, and becomes one settled transfer matched to both statements.
- **It moves money on checking's past days**: they hold the bank's payments where they held the
  paybacks, and each purchase counts once in the Spending report, under its own category.
- **The old shape then goes** (migrations `b7bf7238c785` and `41dcb2a1f33f`; section 4). The first
  two migrations' downgrades refuse: undoing them is a restore of the dump taken before the deploy.
- **Afterward**, on a release that holds step#5197, the owner imports a fresh file of the card's and
  takes the matches the page suggests. He types the balance that file states, for the day it states
  it, because a balance a file carries resets nothing (3.4), and ticks what is left on the card's
  list. Then he answers the lines left: a charge recorded on checking goes on the card by Credit, or
  its checking row is deleted where Credit refuses it; each row a line explains is matched, by hand
  where the page does not suggest it; and only then is any line added. Last, he states the card's
  terms and the cash back it held when its books opened (3.7). The runbook is `CC-7o` (step#1243).
- **What that order protects.** *A line added beside the row that already records its charge* counts
  it twice until somebody undoes it, and where that row is on checking no figure of the card's shows
  it: checking's Books vs bank does. The other two come right once the lines are answered.
  *A balance typed first* is taken to hold no purchase that is neither matched nor ticked
  (ruling#5060, ruling#5061), which after the conversion is all of them, so every old purchase reads
  as still owed on top of it. *Terms stated while lines are unanswered* work the cash back out
  without the purchases and redemptions those lines hold, so the card's page shows automatic
  redemptions in a number, and on days, that the card's own lines do not bear out.

September's fork and rulings, which none of the code follows, are section 9 of
`credit_card_from_scratch_record.md`.

### 3.11 The bank: the card's statements come in by Capital One's OFX file

*Corrected 2026-12-20. This section was written for a SimpleFIN feed with the Capital One CSV as its
fallback. The feed was dropped after a trial (ruling#4833), and the CSV states no balance, no
account and no days, so the card reads the OFX (ruling#5045).*

The owner downloads the card's OFX and imports it on the card's own statements page
(`app/services/statement_import/_capital_one_ofx.py`; what the file holds was measured there). It
states the card, the days it covers, an id for each line and what is owed. The lines land in the ONE
inbox on the card account, and the balance is a level in the held sign, negative when owed.

- **A purchase line** matches a card movement (3.2) or mints one (`create_purchase_from_line`, into
  the envelope the owner or a merchant rule names: `R-GK`'s "an envelope fills from the bank"). The
  minted purchase takes the STATEMENT's account and the envelope stays on the budget account, the
  two `statement_match` readers 3.2 names. The merchant's name drops order codes, store numbers and
  phone numbers, so one rule covers a store; the line keeps the full wording (ruling#5046).
- **A payment line** matches the transfer's card leg and is never offered as income (ruling#5048).
  With no such transfer in the app it waits while the owner adds one; the button that creates it is
  step#5047. The statement names a payment and cash back in its own words, and
  `statement_match/_vocabulary.py` holds them.
- **A refund line**, any other money coming in, goes back into the envelope the owner names, or the
  one a merchant rule names. It is a negative purchase on the card, never income.
- **An interest line** matches the finance-charge row.
- **A cash-back line**, in or out, is recorded with no press, as an entry under the card's Cash back
  item, unless the books may already hold it (3.7, ruling#5675).

**Its balance goes on the day the file states** (ruling#5117), and nothing is worked out from the
lines, because the file states the balance's own moment (`DTASOF`) beside the days it covers. A
checking export states only the day it was downloaded, so its day is still worked out. A card
balance is recorded when the file covers its day and left out otherwise; its lines are recorded
either way. Two that agree confirm each other, one that agrees with nothing is kept and shows on
Books vs bank as off by its difference, and nothing recorded or deleted later withdraws one. So the
order the files come in changes nothing.

These are bank_import steps, not card steps, and they are what make the card's history real.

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
  a Paid row's payment is on a card (`status_seam.settled_on_a_card`), so the press, Undo CC, the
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
