"""The CREATION BARS: the bank lines that may never become purchases.

Ruling **R-GJ**, plan step ``bank_import:X-ga``.  **The subject is a door that
does not exist**, so almost every case here is a firing control: delete the bar
and the create arm comes back, silently, on exactly the lines whose money the
app already holds.

Measured on the developer's own dev database 2026-08-24, which is what this
step exists for: nine Capital One ACH payments became purchases in eight
`$0.00`-budget
envelopes holding **`$7,412.94`** -- eight and not nine, because two of the nine fell in
one pay period -- in one YTD pass, while the app was already
holding 22 ``CC Payback`` rows RECORDING **`$6,286.46`** of that same card's
spending.  The
saved answer was *a new envelope called Capital One Credit Card*; the screen
printed "a card payment your app records as payback rows would be counted
twice" one card above the select that did it; and
``create_purchase_from_line`` read no rule at all.  A tenth line
(`-$466.47`, 2026-06-17) was group-matched to four of those payback rows
instead, which is the arm this ruling leaves open.

**Two bars, and the second is the developer's ruling about who may decide**
(2026-08-24): the owner's own *never a purchase* answer refuses outright, and a
source's own card-payment category refuses only until they answer.  The bank's
label may REQUIRE an answer and may never supply one, which is measured rather
than stylistic -- SECU files 22 of the developer's 378 recorded lines under
``Financial Services/Credit Card Payment`` and **7 of those 22 are the Van Loan
car payment**, four already matched to ``Transfer to Van Loan`` shadows.
``TestTheSourcesLabelOnlyASKS`` is where that boundary is pinned.

The third bar, a payment made TO a credit card on that card's own statement
(plan task plan#5052), is ``test_money_in_on_a_card``'s subject.
"""
