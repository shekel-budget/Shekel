"""
Shekel Budget App -- Card Route Package

The doors a revolving credit account (a Credit Card) has that no other account
kind does, under ONE ``card_bp`` blueprint shared across every sub-module; the
declaration lives in :mod:`app.routes.card._bp` (cycle-break), and each
per-concern module imports it from there and registers its routes against it
-- the ``app/routes/loan/`` package's shape.  Born at plan step
**credit_card:CC-2** with one door, the card's terms; CC-3 added the two APR
doors (set by date, remove); step#2331 the terms' remove door; CC-6 the
payment door; CC-11 (step#1035) the card's own page, which hosts every form
this package's doors receive: until then a card rendered on the shared cash
detail page (developer ruling **R-CC25**, 2026-09-18), which now sends a card
here.

Module map:

* :mod:`app.routes.card._bp` -- ``card_bp`` declaration (leaf; cycle-break).
* :mod:`app.routes.card._helpers` -- the card gates every door in this
  package loads its account through (the kind gate, and the kind-plus-terms
  gate a feature of a configured card takes).
* :mod:`app.routes.card.terms` -- the terms doors (save by date, remove;
  ``budget.credit_card_params``).
* :mod:`app.routes.card.apr` -- the APR doors (``budget.rate_history``).
* :mod:`app.routes.card.payment` -- the payment door: payoff rows or a payment
  scheduled with the card company (``budget.card_payment_settings``,
  task#2679).
* :mod:`app.routes.card.statement_payment` -- the payment toward a statement
  the card page's warning offers, and the warning's refresh (task#4119).
* :mod:`app.routes.card.cash_back` -- the Redeem door: a redemption of the
  card's cash back by hand, an entry under its Cash back item (step#1038,
  task#5577); and the door that records the cash back as the card company's
  site showed it, a check beside the walk's figure (task#5578).
* :mod:`app.routes.card.balance_question` -- the question a card's last balance
  leaves open about a payment sent early, on the band, and its answer (step#7183).
* :mod:`app.routes.card._terms_follow` -- the unpaid payments keep their
  statements through the terms doors' change of the due dates.
* :mod:`app.routes.card._payments_follow` -- the unpaid payments follow the
  payment door's switch, asking first about any the owner changed.
* :mod:`app.routes.card._terms_form` -- what the terms form holds and says,
  blank, filled in, or sent back by a refused save (step#6149).
* :mod:`app.routes.card._page` -- what the card's page shows of its terms,
  payment, cash back, interest and short statements.
* :mod:`app.routes.card.dashboard` -- the card's own page, the refreshes of its
  band, its purchases and its Interest section, and the hero the anchor editor
  reverts to.
"""

# Re-export ``card_bp`` from the leaf declaration module so ``app/__init__.py``
# resolves ``app.routes.card.card_bp`` at factory time.
from app.routes.card._bp import card_bp

# Import sub-modules for the side effect of registering their route decorators
# against ``card_bp``.  The ``noqa`` markers suppress the unused-import /
# out-of-order-import warnings that would otherwise fire on what is, by design,
# a deferred-import side-effect registration.
from app.routes.card import (  # noqa: F401, E402
    apr,
    balance_question,
    cash_back,
    dashboard,
    payment,
    statement_payment,
    terms,
)


__all__ = ["card_bp"]
