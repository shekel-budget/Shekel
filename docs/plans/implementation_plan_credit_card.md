# Credit card arc: the argument

**Status: RE-MINTED FROM SCRATCH 2026-09-18 (`credit_card:R-CC14`..`R-CC22`). The design of record
is `docs/design/credit_card_from_scratch.md`; the arc's leaves are its section 5 (all but `CC-12`,
step#1080, since dropped), and its section 5 also holds the map from the seventeen 2026-07-19 leaves
to these.** The 2026-07-19 plan (its architecture, its phases 0-6 and its consumer inventory) is
archived whole to `historical/credit_card_plan_2026-07-19.md`.

**The 2026-07-19 "Ratified sequencing" was DISCHARGED and is ARCHIVED** to
`historical/credit_card_sequencing_2026-07-19.md`. It stayed here, live-looking, until 2026-08-11,
warned about only by a paragraph in ANOTHER document -- which is the same failure the archive banner
fixes for archived files (`tools/ci/archive.py`): the warning must be on the artifact. Two of the
bare ids it ordered now name LIVE steps in other arcs (`pay_calendar:C8`, `recurrence:D1`), so it
could send a reader at the wrong work by grep alone.

**The 2026-07-19 gate (ruling R-EB) was DISCHARGED on 2026-09-18** by the per-leaf trace
`credit_card:R-CC13` asked for (**R-CC14**, **R-CC15**), and the same day's design loop re-minted
every leaf from scratch (**R-CC16**..**R-CC22**); no leaf waits on `balance:X-f4`, and
**when each leaf may start is the tracker's answer**, never restated here. Every credit-card test
builds rows through the suite's builders (`one_off_row_of`, `generate_row_of`), never
`Transaction(`: `tests/manual/census_hand_built_rows.py` (`X-bi-7c`'s instrument) counts the latter.

**Each step, finding and ruling of this arc is a card in the tracker,
`saltyreformed-labs/shekel-plan` (`CLAUDE.md`, Multi-session operation), and what "done" means is
`verification.md`.** What stays HERE is the argument: the context, the design and what verifying
this arc adds to that standard. The eight LOCKED rulings of 2026-07-19 are `R-CC1`-`R-CC8`, in the
order that list numbered them, and the four `Grid / companion hard requirements` taken the same day
are `R-CC9`-`R-CC12`.

## Context

Shekel's "Credit" status began as a spreadsheet-era placeholder: marking an expense Credit flipped
it to a balance-excluded status (contributing $0 to its period forever, never settling, never
posting to the ledger) and auto-created a phantom "CC Payback" Projected expense in
`period_index + 1` (`credit_workflow.py`, deleted by step#1034). The developer pays those bills with
a real credit card that has interest, due dates, minimum payments, and flat-rate cash back. Credit
stays as the way he says a purchase went on the card (ruling#2888): since `CC-6`'s task#2929 the
press puts the row's payment on the card from the row's own date and writes no payback, and the
card's payoff row pays it (`app/services/transaction_service/_credit.py`). The rows the old press
gave a payback went on the card with `CC-7` (step#1034), whose migrations deleted the paybacks.

The placeholder was financially wrong in five ways: the debt exists nowhere (net worth overstated by
the outstanding card balance); spending attribution is destroyed (the source never posts; the
payback posts under a generic category in the wrong period); cash back is manual; the payback lands
in `period_index + 1` while real cash leaves on the statement due date (up to ~6 weeks later); and
interest/grace is unrepresentable.

A seeded "Credit Card" account type existed from the start (`app/ref_seeds.py:59`,
`AcctTypeEnum.CREDIT_CARD`) and classified `PLAIN` with every behavioural boolean false, while the
seam held a non-loan liability flat at one reserved hook in `balance_at/_liability.py`; **CC-1**
(`6f7cb619`) flagged the type `has_revolving_credit` and made that band read the fold forward for
every non-loan liability, so the hook is gone.

## The design

**`docs/design/credit_card_from_scratch.md` is the argument, ruled 2026-09-18**: a card is a FLAG on
its account type read by the one kind-blind seam (3.1); a purchase is a MOVEMENT on the card, read
on the card, and the plan item never moves (3.2, `R-CC15`); a plan item's `account_id` is where its
money is EXPECTED to move through and the grid reads the owner's cash-flow accounts as one set (3.3,
`R-CC16`); the statement is a derived cycle and its closing a LEVEL (3.4); the payment is ONE
recurring transfer per card with a mode, priced by the card from the fold (3.5, `R-CC18` as amended
by `R-CC22`); interest is a row of a card-owned definition worked out from the card's daily balance
(3.6, ruling#6125); the cutover puts the cheat's old rows on the card and the bank's real payments
in its paybacks' place, once the card exists (3.10, ruling#5552, ruling#5572, ruling#5573); the
card's statements come in by Capital One's OFX file (3.11). What the design deletes is its section
4; what it measured on production and what the neutral reviews refuted are sections 7 and 8 of
`docs/design/credit_card_from_scratch_record.md`.

## Verification standard

**The standard is `verification.md`**, one copy for every arc; what every commit owes is
`CLAUDE.md`'s Definition of Done. This section states only what is SPECIFIC to this arc.

- **`CC-1`'s band and `CC-7`'s cutover are live-render gates**: on the dev clone, before landing,
  render the grid on the card, the savings cockpit, obligations, the net-worth trend and the balance
  sheet. Every moved number is individually explained and signed off.
- **End-to-end acceptance on the dev clone**, one walk: create card + params -> put a projected bill
  on the card, by Credit or by naming the card as the bill's account (ruling#2888, ruling#2926) ->
  statement closes -> the payoff row prices from the fold -> settle the payment -> grace holds
  (interest `$0.00`) -> force an underpayment -> the notice, and the interest in what the card owes
  from the next close (the design's 3.6) -> cash back is earned -> a redemption, by hand and
  automatic (the design's 3.7) -> the next payment shrinks.
