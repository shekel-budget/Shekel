"""A settle stores the payment it books, and an undo takes it away.

Plan step **balance:X-bi-3a**, rulings **R-BAL39** and **R-BAL41**: a bill marked Paid, a
paycheck received and a transfer made are each an event of their own
(:mod:`app.models.financial_event`), written by the status seam and ``transfer_service``.

**Every case here drives a DOOR** -- ``transaction_service.settle_transaction``,
``status_seam.apply_status_change`` or ``transfer_service`` -- rather than assigning columns,
because the claim under test is what those doors do.  And every case is a
FIRING CONTROL (``docs/plans/verification.md`` standard 4): the balance
equality is graded against the SAME fold with the event removed, and the
release cases assert the ledger's net moved back.

The shapes under test, and the real act each stands for:

* **the payment**: a bill marked paid books its plan's figure, or the one he typed, called
  what the plan is, on the settle day, in the owner's account; a paycheck in its own direction;
* **a payment is stored only while its row is paid** (step#6229, ruling#2030): an undo takes it
  off the books, and the next settle prices from the plan on a new one; an envelope closed from
  its purchases reopens with them, and one closed empty, undone and later given real purchases
  sums the purchases alone;
* **an undone close reads as never paid**: every reader of an envelope's
  purchases or budget -- the fold's reservation, carry-forward's leftover, the
  grid's sums and list, the dashboard's progress, the settle's own offer and
  booking -- answers the plan; and a close that stands is not a purchase
  (ruling **R-BAL68**);
* **a transfer's one event** moves both accounts, each in its own direction; the reconcile
  tick reaches one side alone, an undo takes the event away, and an endpoint move carries a
  settled transfer's (rulings **R-BAL46**, **R-BAL72**);
* **what a bank line, a save and a correction leave of it**: the amount and day read are the
  line's while a match stands, and his own once it is undone.
"""
