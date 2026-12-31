# Grid Audit

Static plus workflow diagnosis of the pay-period grid ahead of the Fable 5 rebuild. The grid is the
first rebuild target. This is the shekel-design Step-1 artifact for the grid: it pairs a full code
map with the developer's lived daily workflow, since the grid's numbers are trusted and the real
issues are interaction speed and scannability, not data correctness.

Last evaluated: 2026-06-10. Each section after "Rebuild decisions" carries its own date.

**What an amount opens is the one small window since 2026-12-30** (step#7758, its own section). The
popover of the findings below, the action card that replaced it and "the card" of the sections of
2026-12 are what stood before it. What those sections settled holds in the window, but where that
one says otherwise.

**The top of the page and the blank cells are the last section's since 2026-12-31** (step#7761). The
buttons the sections before it name there, "Add Transaction" and "All Rows" among them, are what
stood before it.

## Method and scope

- Code mapped in full: `app/templates/grid/` (desktop table, mobile This-Period / Plan tabs, the
  three edit tiers, the popover, mobile cards), `app/routes/grid.py` plus the HTMX partial
  endpoints, the balance producer (`balance_resolver`) and pure calculator (`balance_calculator`),
  `grid_view_service` (row keys / cell matching), the status mutation routes, and the three JS
  modules (`grid_edit.js`, `mobile_grid.js`, `anchor_edit.js`).
- Workflow captured from the developer, the primary daily user. The grid is the app's core, modeled
  on a spreadsheet used for years; the developer's spouse uses mobile exclusively as a companion
  account; mobile was recently improved (mobile v3), so desktop is now the more painful side.
- This is a static plus workflow audit. Items marked "needs live confirmation" require driving the
  running app (the visual loop). No code is changed here; fixes happen during the rebuild, decided
  per item.

## The grid's job

Let the user, at a glance across roughly six months of pay periods, see where projected end balances
are heading, and quickly run the recurring loop: update the anchor to match real checking, mark
items paid, log individual purchases, and occasionally add or adjust a transaction. It is a
spreadsheet that grew a real interface; the forward, period-by-period view is the entire point.

## North star (developer priorities, in order)

1. Make the core loop fast, above all desktop mark-paid. Today it is three clicks through a popover
   (click cell, click the small triple-dot, click Paid); mobile is two taps. It is the action done
   almost every session.
2. Make a dense, wide grid (a six-month view is roughly 13 period columns) easy for the eyes to
   track across rows and columns, without adding clutter. The old spreadsheet used zebra striping;
   the developer is wary that striping reads as clutter.
3. Preserve the at-a-glance six-month forward view and the trust in the numbers. Faster editing,
   especially on desktop.

## Findings

### A. Core-loop speed (top priority)

- **A1. Mark paid, desktop, three clicks. (fix, high.)** Clicking a filled cell opens the inline
  quick-edit (amount only); the Paid action lives only in the full popover reached by the small
  triple-dot button. So marking paid is cell -> triple-dot -> Paid, on small targets, for the most
  repeated action. The `mark-done` endpoint already exists and mobile already does it in two taps
  (expand card -> Mark Paid). Target: one-click mark-paid directly on the desktop cell, no popover.
- **A2. Three-tier edit system buries frequent actions. (fix, high.)** Empty cell -> quick form ->
  full popover. The actions done constantly (mark paid, add purchase) sit in the deepest tier, only
  discoverable via the triple-dot. The rebuild should pull frequent actions to one interaction and
  reserve the full popover for the rare detailed edit.
- **A3. Add a purchase (entries). (fix, medium.)** Reached inside the popover or the mobile card
  expansion. Make it fast and discoverable for envelope-tracked rows.
- **A4. Anchor update. (keep / polish.)** Click anchor display -> inline form -> save, with
  optimistic locking. Already direct; keep it prominent since it is the developer's first action.
- **A5. Quick-create has no name field. (fix, low.)** A new ad-hoc cell takes an amount only; naming
  it requires expanding to the full form, so the Tier-1 entry point is incomplete for ad-hoc rows.
  **FIXED 2026-07-11** (closeout plan session 4, commits 53211095 + 10d28499): optional name input
  above the amount, placeholder shows the category default, autofocus stays on the amount; a hidden
  default submit button preserves Enter-to-save (implicit submission stops firing once a form has
  two fields).

### B. Scannability and density (priority two)

- **B1. No row/column tracking aid across a wide grid. (fix, high; design-direction call.)** Sticky
  row labels and a sticky balance row exist, but nothing helps the eye follow a single row or column
  across roughly 13 columns. Candidate tools, to be judged visually from the directions: subtle row
  banding, a hover crosshair that lights the row and column under the cursor, stronger
  current-period column emphasis, cleaner typographic grouping. The clutter-versus-clarity tradeoff
  is exactly what the Fable directions exist to show.
- **B2. Per-cell clutter, no hierarchy. (fix, medium.)** A cell can stack amount, status badge,
  transfer icon, due-date line, envelope progress, and an override pencil with no clear visual
  hierarchy. Establish a hierarchy so a cell scans in a glance.
- **B3. Two balance concepts shown apart. (review, low.)** The anchor balance (top) and the
  projected end balance (footer / mobile summary) are separate surfaces; their relationship is not
  visually obvious.

### C. Desktop/mobile parity and correctness (priority three)

- **C1. Desktop lags mobile on edit speed. (fix; ties to A.)** Mobile got the recent investment; the
  rebuild brings desktop editing speed up to at least mobile parity.
- **C2. Possible dead "Edit Amount" button on mobile. (verify; likely bug.)** The code map flags a
  mobile action button whose target is a desktop-only element id (`#txn-cell-<id>`) that does not
  exist on mobile. Confirm on the running app; if dead, fix or remove it.
- **C3. Full-grid reload on some edits. (fix / perf.)** Mark-credit, cancel, and balance-affecting
  full edits fire `gridRefresh`, a full `GET /grid` that recomputes row keys, balances, and
  subtotals, rather than a targeted swap. Part of why editing feels heavy; supports the faster-edit
  goal.

### D. Lower priority (noted, not prioritized)

- **D1.** Period navigation has three mechanisms (offset arrows, preset-count buttons, and the
  mobile jump-select) that could be simplified. **RULED 2026-07-11: DROPPED.** The three mechanisms
  serve three distinct jobs (step, window size, jump) and the nav survived the rebuild plus the
  S12/S16 polish rounds and daily use with zero register findings. Revive only if daily use actually
  hurts.
- **D2.** Invalid status transitions surface as raw 400s with no pre-hint about what is allowed.
  **RULED 2026-07-11: SCHEDULED, both halves** - rides session 4 of
  `docs/plans/historical/implementation_plan_ui_closeout.md`: the invalid-transition 400/422 paths
  return designed error fragments under the marker-header convention ruled there, AND the action
  card disables transitions the current status does not allow (allowed-transition map exposed to the
  template). **FIXED 2026-07-11** (session 4, commits f9cb3166 / 58aab29d fragments + 858029e2
  pre-hint; as-built detail at items 4 and 7 of the closeout plan). Also tightened the Paid / Mark
  Paid button predicates to projected-only, closing the documented Credit/Cancelled dead affordance
  on both cards.

### E. Discoverability of adjacent features (added 2026-08-21)

- **E1. The bank importer had no door on the grid. (FIXED 2026-08-21.)** The whole
  `bank_import:X-f6a` importer shipped reachable only from the cash detail page, three levels from
  the grid, behind a button labelled "Bank statements" that named the filing cabinet rather than the
  act. The developer went looking for the feature and could not find it; that report is this
  finding. The entrance now sits beside the anchor balance, because the two answer one question: the
  anchor is that balance stated from memory, an imported statement is the bank's own account of it.
  Four calls were taken with the developer rather than inferred, and are recorded first.
  - **Beside the anchor, not a ninth navbar destination.** `navbar_audit.md` surface 7 reviewed the
    eight-item set and returned "keep", and importing is periodic work, not a daily destination.
  - **The door always renders**, badge or no badge. A control that appeared only once lines existed
    could not be found by anyone who had never imported one, which is the defect itself. The badge
    is state on a door; it is never the door.
  - **The badge counts what the review has not disposed of**, applying exactly the two predicates
    `statement_match.review_set` splits on: no accepted match names the line, and the line is not
    before the owner's first payday. The second is load-bearing. 130 of 361 lines on the developer's
    own export fall before their calendar opens and can never be matched, so counting them would pin
    the figure permanently non-zero and the badge would stop being read.
  - **Desktop only.** Importing means picking a downloaded file off a filesystem. Below `md` the
    label collapses and the control renders as a bare bank glyph, so it is gated, not shrunk.
    **On a phone too since 2026-12-31** (ruling#7757), one of three icons there.
  - **Also.** Both doors were renamed to name the act, and the two destinations registered as Ctrl+K
    actions read off the rendered control, so the palette cannot point where the header does not.
    Which accounts get a door is `account_resolver.serves_cash_detail`, promoted out of
    `routes.accounts._cash_page` for this: the grid's own account rule is wider, refusing only
    amortizing loans, so an owner with no checking account resolves a Property or an IRA onto the
    grid, and those are exactly the kinds the statements page 404s.

## Prioritized fix list for the rebuild

1. Desktop one-click mark-paid on the cell (A1 / A2 / C1).
2. Scannability treatment without clutter, chosen from the Fable directions (B1 / B2).
3. Streamline the common edits; reserve the full popover for rare detail (A2 / A3 / A5).
4. Targeted swaps instead of full-grid reloads (C3).
5. Verify and fix the mobile Edit-Amount button (C2).
6. Polish: anchor prominence, balance-concept clarity, period-nav simplification (A4 / B3 / D1).

## Open questions (decided via the directions or a per-item gate)

All three were settled by the Loop A direction rounds; see "Rebuild decisions" below.

- Scannability technique: subtle banding versus hover crosshair versus structured zones, judged
  visually from the directions, not in the abstract.
- Desktop mark-paid affordance: hover-revealed action versus an always-visible status control versus
  a dedicated status gutter column.
- Does the full popover remain the "advanced" surface, or do we flatten editing further?

## Rebuild decisions (2026-06-11, Loop A complete)

Four mockup rounds (directions A-K, theme rounds T1-T4 / U1-U3 / M1-M2) ran on scratch canvases in
/tmp per the visual loop; the mockups are disposable and this section is the durable record.

1. **Grid direction: C3 "Month Spine."** Two-row header (month band over period dates), strong month
   boundary rules, per-period hairlines inside each month. Filled pill chips for paid
   (`--shekel-done` tint) and credit (`--shekel-credit` tint); unpaid amounts stay plain text.
   Hovering a cell previews the chip: dashed outline, plus a ghost check once the amount itself is
   pointed at, on its left (step#4993, below; it was first shown from the whole cell, where the paid
   check sits, which moved the amount). One click marks paid (fixes A1). Hover affects only the
   hovered cell, with a mild full-row tint; no crosshair, no banding, no always-visible per-cell
   controls.
2. **Editing model: one anchored action card replaces the three-tier popover system** (A2 / A3 /
   A5). Anchored positioning fixes the popover misplacement bugs. Single-cell state carries status
   actions, inline amount edit, add-purchase, and recent entries for envelope rows; the full-edit
   surface remains only for rare deep edits. **REPLACED 2026-12-30** by the one small window
   (step#7758): the card had grown to up to 24 things to press.
3. **Keyboard cursor** (vanilla JS module): arrow keys move a cell cursor; Space marks paid, C marks
   credit, Enter edits.
4. **Command layer (Ctrl+K):** fuzzy palette over a server-built action index (mark paid or credit,
   add purchase, jump to row or period, anchor update). It executes the same POST endpoints as the
   buttons; the only new surface is a read-only action-index route (Opus scope per the model
   discipline).
5. **Theme: M1 "Steel Ink"** - achromatic carbon base, Steel Blue as the only non-money chroma,
   vivid state trio, dark mode first-class. Token values are recorded in `fable5-design-language.md`
   and apply app-wide.
6. **Stack: stay on Bootstrap 5 + HTMX + vanilla JS.** The stack ROI gate ran (React, Vue, Svelte,
   Solid, Angular, Qwik, Astro, and Tailwind considered). A Svelte 5 island for the desktop grid
   (direction I "Live Sheet": range selection, bulk mark-paid, type-in-cell, optimistic ripple) is
   the recorded upgrade path, to be re-gated only if daily use of the rebuilt grid shows the need.
   Nothing in the chosen build is thrown away by that upgrade.
7. **Noted for later screens:** direction E2's horizon strip plus alert line is the leading
   candidate for the deferred dashboard rebuild. Rejected for the grid: hover crosshair (A),
   always-visible status rings (B), row banding, transposed period journal (D), unified workspace
   drawer (J), chart-first grid (G), four-period window plus balance rail (H).

## Hard constraints (unchanged, from the design language)

Bootstrap 5 plus the design tokens plus HTMX plus vanilla JS; CSP forbids inline `<style>` and
`<script>` in app templates (CSS under `static/css/` in the file matching the concern, JS under
`static/js/`, data via `data-*`); templates display, money is computed in services with `Decimal`;
reference tables by id or enum, never by name string; CSRF on every form, POST mutations, `_`
partials with an explicit `hx-target`; both themes via `data-bs-theme`, tokens not raw hex; tabular
numerals for money.

## Money left over (step#6530, 2026-12-23): the audit and Loop A

The grid's half of the audit in `recurring_audit.md`, under the same heading.

| Surface | What it showed | What it should say | Verdict |
|---|---|---|---|
| Card, one-time item (`_transaction_full_edit.html`) | "Track individual purchases", folded under More options | The setting itself: the item has the one paycheck | Replace |
| Card, repeating envelope | Nothing about money left over | This paycheck's choice, and what is usual | Add |
| Card, bill | Nothing | Nothing: it is unpaid until paid, and Cancel is its other answer | Leave |
| Add Transaction, and an empty cell's two forms | The checkbox, or nothing in the small box | The three answers in a dropdown | Replace |
| Carry Forward window | "Settle source at $X; bump target from $A to $B" for every envelope | Which close and go back, which carry, and whether that is usual or for this paycheck only | Extend |

**Josh's picks (ruling#6635):** one paycheck's choice is two buttons on the envelope's card, always
showing then and inside Edit since step#7758 (ruling#7757); the forms that add an expense hold a
dropdown, nothing picked; the Carry Forward window as drawn.

**What an amount opens stays under the top bar.** The bar is stuck to the screen's top and drawn
over it, so one too tall for the room above its cell hid its title and its close button. In
`item_window.js`, `popoverTopLimit` is the one limit, for where it starts and how tall it is.

## The Due Date box (step#6885, 2026-12-25): the audit and Loop A

Read on the app at `18493a2fc`, over a copy of production made the same day. No planned one-time
item there was given a date, so each of their cards shows a day nobody gave in a box that looks
typed in.

| Surface | What it shows | What it should say | Verdict |
|---|---|---|---|
| Card of a one-time bill or income (`_transaction_full_edit.html`), no date given | The box holds its paycheck's first day, as if it had been given | That no date was given, and the day it shows as due | Replace |
| The same card, a date given | The date, in a box that may not be emptied | The date, in a box that may, but for a bill on a card whose day has come (ruling#2976) | Extend |
| Card of a one-time transfer (`_transfer_full_edit.html`) | The same two, word for word | The same as the bill's | Replace, extend |
| The line under the item's name ("Due 12/31") | The day it shows as due | The same: it answers "when", and the box answers "did I say so" | Leave |
| Card of a repeating item | The date as text, and that the repeat sets it | The same | Leave |
| Card of a repeating item a move re-dated on a card (ruling#2991) | The date, in a box that may not be emptied | The same: empty, it would show its paycheck's day and not its repeat's | Leave |
| Paid and cancelled cards (`_paid_item_macros.html`, `_cancelled_item_macros.html`) | The day as a fact, with no box | The same | Leave |
| The forms that add an item | No due date box | The same | Leave |
| The grid cell's caption (`grid_view_service.due_caption`) | The due day where it is not the paycheck's own | The same: a day that says nothing new stays quiet, given or not | Leave |

**Josh's picks (ruling#7006):** the words beside the box's name, small, only where no date was given
("none given, shows as due Dec 31"); a date is taken back by emptying the box, with no button and no
words saying so.

The card's templates are gone since step#7758: the box is inside the window's Edit
(`item_window/_macros.html`), and the words under it ("No day given. Shows as due Dec 31.").

## The balance you type for Checking (step#1226, 2026-12-25): the audit and Loop A

Typing a balance for Checking stopped changing what Checking holds: it is now a check of the records
against the bank (ruling#5020). Read on the app over a copy of production, before and after a
balance is typed, on every screen that showed one. The same is true of savings whose interest is not
estimated; a credit card, and an account whose growth is estimated, are still set by what is typed.

| Surface | What it said | What it should say | Verdict |
|---|---|---|---|
| Grid, the figure at its head (`_anchor_edit.html`) | The last balance typed, as "Checking Balance, as of" its day | What the bank should show right now, to the cent, and how the last check came out (`_checked_balance.html`) | Replace |
| Grid, the box that figure opens | The last balance typed | What the bank should show, so Enter says it matches | Replace |
| Grid, the "Book vs bank" row | What each typed balance moved Checking by | Nothing: it moves none | Gone on Checking |
| Dashboard, the line under the balance | "last updated" and a day | How the last check came out | Replace |
| Checking page, the line under the balance | "anchored" and a day | The same line as the grid's | Replace |
| Checking page, the difference | An "outstanding difference" from the records, whatever had been imported since | "Does your bank agree?", until a bank file made since covers the day (`_does_your_bank_agree.html`) | Replace |
| Checking page, the balances typed | Each beside the ledger and its correction | The day and the figure | Trim |
| Bank comparison (`statement_agreement.html`) | A "You corrected" column | Nothing: it could only be zero | Remove |
| The message after a save | "Balance recorded" | Whether the bank and the records match, and by how much if they do not (`_bank_check_toast.html`) | Replace |

**Josh's picks (ruling#7035, ruling#7032):** the grid's figure is what the bank should show right
now; the dashboard says when the two differ; the Checking page, the save message and the bank
comparison as in the mockup. One service answers all of them, `app/services/bank_check.py`.

## The check beside an unpaid amount (step#4993, 2026-12-25): the audit and Loop A

Pointing at an unpaid amount showed the check in the row, where the amount had been, and pushed the
amount left. A click meant to open the bill's card marked it Paid instead, on most unpaid amounts:
measured in the 6P, 6M and 1Y views in Chromium, and in 6P and 6M in Firefox.

| Surface | What it did | What it should do | Verdict |
|---|---|---|---|
| Unpaid amount, pointed at | Moved left, the check under the pointer | Stay where it is, and open its card wherever on it he clicks | Fix |
| The check | Took a place in the row, after the amount | Show over the blank space left of the amount | Move |
| The rest of the cell, clicked | Opened the card, or paid the bill, by what the check had pushed under the pointer | Open the bill's card, a paid bill's too | Fix |
| What shows the check | The pointer anywhere in the cell, or the grid's cursor | The pointer on the amount or the check, focus, or a cursor a key moved | Narrow |
| Space, and Pay in the palette | Pressed the check | The same | Leave |
| Paid and credit amounts | Their mark after the amount | The same | Leave |
| Phone cards | No check: each has its own Paid button | The same | Leave |

**Josh's pick (ruling#7121):** the check on the left, only while he points. The direction not picked
gave every mark, paid and credit too, a lane at the left of the cell.

**Pointing never changes what a press does.** That is the rule the check keeps, and its place alone
does not keep it. Shown from the whole cell, the check appears under a pointer that is resting just
left of the amount, and that click pays the bill. So the amount shows it, the amount's own area runs
to the check's edge, and a click on the blank part of a cell, which puts the grid's cursor there,
does not show it.

**Josh's second pick (ruling#7133):** a click anywhere in a bill's cell, except on the check, opens
the bill's card. With the amount standing still, a click beside it had stopped doing so. The
direction not picked left the card to the amount alone. Where a cell holds two bills, one above the
other, the click opens the one it is level with.

**A double click is one act, on what its first press was on.** The card can open over the cell that
was clicked, and the second press then landed on its Paid or its Cancel. That press now does nothing
there, on the phone's sheet too. A separate second click lands on the cell: since step#7758 the
window never covers what was pressed (step#7135, ruling#7755).

## The way to "Can I afford it?" (step#7085, 2026-12-30): the audit and Loop A

Read on the app at `9514714a0`, over a copy of production made the same day.

| Surface | What it holds | What it should hold | Verdict |
|---|---|---|---|
| The buttons that add, top right | Add Transaction, Add Transfer; on a phone, their icons alone | The same two, and before them the way to the page that tries a purchase before it is added | Add |
| The paycheck buttons, All Rows, Ctrl K | What the grid shows | The same | Leave |
| The grid | The plan as it is | The same: nothing being tried is ever drawn in it | Leave |

**Josh's pick (ruling#7679):** a button beside Add Transaction, plain where Add Transaction is
colored, since it adds nothing. On a phone it is the first of the small buttons, and its icon says
its name to a screen reader. The row holds all of it on one line from about 1,500 px wide, and wraps
to two below that, as it did below about 1,350 px before. Since step#7761 it stands between Bank and
Add, and the row is one line on any computer screen (the last section).

## The bills he pays (step#7066, 2026-12-30): the audit and Loop A

Nearly every unpaid item drew its due day under its amount, and none said who pays it. So the bills
that wait for him looked like the ones that pay themselves, and nothing said one was not paid yet.

| Surface | What it said | What it should say | Verdict |
|---|---|---|---|
| A bill he pays, unpaid (`_transaction_cell.html`) | Its amount, and "Due:" and a day | Amber once it is to pay, red with "2 days late" once late, a light tint further ahead; its bare day under it | Light it |
| A bill he pays, marked Paid | A green tick, as if the bank had it | A dashed edge, an hourglass and "sent today", until the bank shows it | Add |
| Every other item, unpaid | "Due:" and a day | Its amount alone; the day is in the window the amount opens, in the title and for a screen reader | Remove |
| A phone's card | No day, and Paid only once opened | The same states, the words under the name, and Paid on the line while it is to pay | Light it |
| A phone's Plan tab | No day | The same states and words, with no button | Light it |
| A companion's page | Nothing | Nothing: they are his bills | Leave |
| The table's corner cell | Nothing, and hidden from a screen reader | How many are to pay now, a link to the one due longest ago; with none, the day the next is due | Add |
| Above a phone's tabs | Nothing | The same words | Add |
| Budget in the menu, on every page | Its name | The same number on its corner, a link of its own; on a phone, at the end of its line and on the menu button | Add |
| Who pays an item | Nowhere | One tick on its form under Recurring (`recurring_audit.md`) | Add |

**Josh's picks (ruling#7687, ruling#7694, ruling#7700):** each bill he pays is lit where it stands;
nothing moves, there is no list on top and no page for it. An auto-pay bill is left out completely.
Groceries, spending money and anything with no real due day never ask to be paid and never say late.
The two directions not picked put the bills in a strip above the table, or in a section of their
own.

**Which bill is which has one home**, `app/services/hand_paid_bills.py`; the class on a cell or a
line is `bill-` and the state's value, drawn by `to_pay.css`.

**The number arrives after the page, and moves nothing.** Every page asks for it once drawn and
again after a change (`#to-pay-read` in `base.html`). In the menu it takes no room; the grid draws
its own two places at once, since a line that came later would push a phone's bills down under a
finger. A press on it scrolls to the bill and outlines it for two seconds (`to_pay.js`), opening the
grid at that bill's paycheck where the page does not draw it.

## The one small window (step#7758, 2026-12-30): the audit and Loop A

Josh named the grid's pop-overs among the most annoying things in the app. Read on the app over a
copy of production made the same day, an amount opened a card of up to 24 things to press and 900
pixels high; a phone's row unfolded, and had a button that opened that card. The same act had two
names and stood in two places, and each of five templates decided by itself which acts an item had.

| Surface | What it held | What it should hold | Verdict |
|---|---|---|---|
| The card of a bill, an envelope, a deposit, a transfer | Every box and every act at once | Its name, when it is due and its amount; the main act; the rest behind Edit, Move and three dots | Replace |
| Status, a list | Paid, Credit, Cancelled, Projected | Each is an act: Paid, Put on credit card, Skip, Undo or Put it back | Remove |
| The day the money moved, and the account that paid | Two boxes always shown | One link, "Another day or account" | Fold |
| Money left over | Two buttons always showing (ruling#6635) | The same two, inside Edit (ruling#7757) | Move |
| An envelope's purchases | A form of its own on a computer, and a pencil, an X, a tick and a lock on each line | The phone's form on both; a purchase is one line, and a press opens it in its place | Replace |
| A paid item | A card of its own: the payment in boxes, the plan as text, Undo or Reopen | What happened, in one line, and Undo; the rest behind Edit and three dots | Replace |
| A phone's row | Unfolded in place, then "Open full" | The same window, up from the screen's foot | Replace |
| A companion's page | Rows that unfold in place | The same | Leave |
| After an act | Nothing said | A short message that says what was done | Add |

**Josh's picks (ruling#7755, ruling#7757):** the window opens beside the amount pressed, and not in
a panel at the right, which would hide about three paychecks; the rest as the mockup drew it.

**As built.**

- **Which acts an item has is one list**, `app/services/item_acts.py`, which the window draws on a
  computer and on a phone. An act that cannot be done stands in its place and says why when pressed.
- **The window is one form** (`templates/item_window/_window.html`): every button that saves is a
  submit that names its act, so what was typed is saved with the act pressed. Skip, Delete and the
  purchases stand outside it.
- **It never stands over what was pressed** (step#7135): below the amount, else above it, else
  beside it. Where it fits nowhere it takes the larger space and scrolls inside. A second click in
  the same place lands on the grid. On a phone, a tap in the first half second after it comes up
  does nothing.
- **One way to close**: the X. Escape, a press outside, and a drag down on a phone do the same.
- **The short message** stands at the screen's foot for six seconds, also after the page has loaded
  again (`app/services/item_receipt.py`, `app/routes/_act_said.py`). It has an Undo only where that
  one press leaves the item exactly as it was: not where an amount was typed in the same press, not
  at a repeating item's first move, after which it is held as changed by hand, and not after a No to
  a balance question, which the app keeps. A purchase has no message, since the open window shows
  it.
- **A day or an account given for a payment holds a press that pays nothing**
  (`static/js/popup_form.js`): the window stays, with all that was typed, and the box says why.
- **A phone's page is loaded again only when a change needs it**: a row that moves or goes, a change
  to another row, or a press that did not go through. Any other change draws the row, the totals and
  the Plan tab in place.

**What was measured**, the card of that morning against the window as built: a bill went from 11
things to press to 8, an envelope with two purchases from 21 to 13, a transfer from 10 to 7, a paid
transfer from 8 to 4, a closed envelope from 21 to 8.

## The top of the page and its blank cells (step#7761, 2026-12-31): the audit and Loop A

Thirteen buttons in three groups stood around the balance, and a dash in every empty cell around the
bills he came for. Read on the app over a copy of production made the same day.

| Surface | What it held | What it should hold | Verdict |
|---|---|---|---|
| The balance (`_checked_balance.html`, `_anchor_edit.html`) | A heading, "your bank should show, today", the figure and a pencil, and how the last check came out | The figure, first and largest on the page, and the rest in one line under it; a press on it types what the bank shows, as before | Lead with it |
| 3P, 6P, 6M, 1Y, 2Y and All Rows | Six buttons | One list between the two arrows, which says what is shown and holds "Show every row" too | Fold |
| Import statements, or Review statements | A button whose name changed, on a computer alone | Bank, with the number of lines that wait, on a phone too | Rename |
| Can I afford it? | A button | The same | Leave |
| Add Transaction, Add Transfer | Two buttons | One, Add: "Bill, envelope or income" and "Transfer" | Fold |
| Ctrl K, twice | A button here, and words in the top bar | A button in the top bar | Merge |
| An empty cell | A dash | Nothing, and a plus when he points at it or reaches it with a key | Blank it |
| A plan struck out beside what was paid | Wherever the two differed by a cent, so "$120 $120", or "$0" | Only where the dollars shown differ, and never $0 | Narrow |
| A phone's paycheck | Said twice, in a heading between the arrows and in the list under it | Once, in the list between the arrows | Merge |

**Josh's pick (ruling#7757):** as the mockup drew it.

**As built**, where the mockup did not say (the choices among these are decisions on step#7761):

- **The top bar's Ctrl K is drawn by the grid page itself**, since the list of commands opens
  nowhere else. A press opens the list, as the button that went did.
- **"Show every row" stays on** from one paycheck or range to the next, until it is turned off. The
  range and the rows are two answers.
- **On a phone a payday is changed in Settings alone** (ruling#7892). The heading whose date opened
  that window (ruling#7814) is the one the list took the place of; asked where the way to it goes,
  Josh picked no button there, over a small calendar beside the list or the dates said twice.
- **A phone's list has a heading for each year**, since a paycheck's dates alone do not name one.
- **A check with nothing to look at stands beside "your bank should show"** and says "matched Dec
  27". One that warns is a line of its own, "your bank had $25.00 less on Jan 22" (ruling#7035):
  after those words it would read as what the bank should show.
- **The whole of an empty cell takes the press.** With no dash to aim at, a press near its edge must
  not do nothing. The plus only fades in, so nothing in the table moves under the pointer.
- **With a list open, the arrow keys and Enter are the list's**: the grid's cursor stands still.

**What was measured**: 13 buttons became 6, each of the old ones one press away or two. With every
row shown, 662 of the 792 cells of 6 paychecks are empty and now blank, and 5,976 of the 6,864 of 2
years. On a phone of 360 pixels every button, the balance too, is at least 44 by 44.
