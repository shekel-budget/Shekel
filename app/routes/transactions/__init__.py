"""
Shekel Budget App -- Transaction Route Package

CRUD operations and status workflow for individual transactions; returns
HTMX fragments for inline editing in the grid.  Split of the historical
monolithic ``app/routes/transactions.py`` into a package of per-concern
modules, following the ``app/routes/accounts/`` and ``app/routes/salary/``
precedent.  One ``transactions_bp`` blueprint is shared across every
sub-module; the declaration lives in :mod:`app.routes.transactions._bp`
(cycle-break).  Each per-concern module imports the blueprint from ``_bp``
and registers its route decorators against it.  Every URL and endpoint
name is preserved verbatim from the pre-split file, so no ``url_for`` call
site, template, or ``app/__init__.py`` import needed an edit
(``app/__init__.py`` continues to import ``transactions_bp`` from this
package by the same name, re-exported below).

Module map:

* :mod:`app.routes.transactions._bp` -- ``transactions_bp`` declaration
  (leaf; cycle-break).
* :mod:`app.routes.transactions._helpers` -- shared Marshmallow schema
  singletons and the render /
  ownership / FK helpers; the ``RenderTarget`` bundle and the phone card
  they answer with live in :mod:`app.routes._mobile_card`, shared with the
  transfer routes.
* :mod:`app.routes.transactions.forms` -- read-only GET HTMX partials.
* :mod:`app.routes.transactions._box_window` -- the list a box of several purchases
  opens (step#6532).
* :mod:`app.routes.transactions.answer_to_add` -- what an expense being added will
  say of Unplanned money, asked again as its form changes (step#6129).
* :mod:`app.routes.transactions.add_window` -- the Add Transaction window, drawn as it is
  filled in (step#6532).
* :mod:`app.routes.transactions.create` -- the one door that adds a transaction.
* :mod:`app.routes.transactions.mutations` -- PATCH/DELETE edit + the
  mark-done / cancel status workflow (co-located so their shared
  apply / commit / error-tail parallel code stays intra-file).  The three
  branches where those routes landed on a transfer SHADOW row and
  re-expressed the request as a transfer update (``_shadow_mutations``,
  split out at plan step X-f1c) are gone since leaf ``balance:X-bi-6-1``:
  the grid draws a transfer's leg off its parent and the leg's cell calls
  the transfer's own routes, and a shadow row is a 404 at
  :func:`~app.routes.transactions._helpers._get_owned_transaction`.
* :mod:`app.routes.transactions.credit` -- Credit's own door, the C key's and
  the palette's (moved out of ``mutations`` at task#3056).
* :mod:`app.routes.transactions.companion_envelope` -- a companion closes an
  envelope, or opens again one closed by mistake (step#7082).
* :mod:`app.routes.transactions.carry_forward` -- carry-forward routes.

A purchase's routes (:mod:`app.routes.entries`) answer with the window of the envelope it is
in, so this package gives them :func:`render_window` and what it takes.
"""

# Re-export ``transactions_bp`` from the leaf declaration module so
# consumers that ``from app.routes.transactions import transactions_bp``
# (notably ``app/__init__.py`` at factory time) resolve without an edit.
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._item_window import PurchaseNotice, render_window, window_dom_id

# Import sub-modules for the side effect of registering their route
# decorators against ``transactions_bp``.  The ``noqa`` markers suppress
# the unused-import / out-of-order-import warnings that would otherwise
# fire on what is, by design, a deferred-import side-effect registration.
from app.routes.transactions import forms  # noqa: F401, E402
from app.routes.transactions import answer_to_add  # noqa: F401, E402
from app.routes.transactions import add_window  # noqa: F401, E402
from app.routes.transactions import create  # noqa: F401, E402
from app.routes.transactions import mutations  # noqa: F401, E402
from app.routes.transactions import credit  # noqa: F401, E402
from app.routes.transactions import companion_envelope  # noqa: F401, E402
from app.routes.transactions import carry_forward  # noqa: F401, E402


__all__ = ["PurchaseNotice", "render_window", "transactions_bp", "window_dom_id"]
