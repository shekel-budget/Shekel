"""
Shekel Budget App -- Accounts Route Package

Split of the historical monolithic ``app/routes/accounts.py`` into a
package of per-sub-domain modules.  Commit 21 of the financial-
calculation audit follow-up remediation (F-1).

Direction: Option A (single blueprint, file-split by import).  One
``accounts_bp`` blueprint is shared across every sub-module; the
declaration lives in :mod:`app.routes.accounts._bp` (F-25 fix; see
that module's docstring for why the blueprint moved out of this init).
The per-sub-domain modules (``crud``, ``anchor``, ``types``,
``detail``) import the blueprint from ``_bp`` and register their
decorators against it.  Every URL is preserved verbatim from the
pre-split file; no ``url_for`` call site needed an edit and
``app/__init__.py`` continues to import ``accounts_bp`` from this
package by the same name (re-exported below).

Module map:

* :mod:`app.routes.accounts._bp` -- ``accounts_bp`` blueprint
  declaration (leaf module; F-25 cycle-break).
* :mod:`app.routes.accounts.crud` -- Account CRUD endpoints
  (``list_accounts``, ``new_account``, ``create_account``,
  ``edit_account``, ``update_account``).
* :mod:`app.routes.accounts.lifecycle` -- An account's archive, unarchive
  and hard-delete (``archive_account``, ``unarchive_account``,
  ``hard_delete_account``), split from ``crud`` at task#3697 as the
  transfer routes split theirs (ruling R-R84).
* :mod:`app.routes.accounts.anchor` -- The grid and Net Worth Cockpit
  anchor true-up endpoints, consumers of
  :func:`app.services.cash_anchor_service.apply_anchor_true_up`.  A card's
  asks through the window ``_card_window`` draws, which also answers it as
  he ticks (``balance_questions``, step#7183).
* :mod:`app.routes.accounts.reconcile` -- The outstanding-purchase panel
  ("which of these has your bank taken?") its context builder and both
  mounts share.  Split out of ``anchor`` when that module reached the
  1000-line ceiling; the boundary is WRITE DOOR against WHAT IS STILL
  OUTSTANDING, and it took two cross-module private names public with it
  (finding N-33's shape).
* :mod:`app.routes.accounts.difference` -- The true-up form's read-only
  DIFFERENCE preview (plan step X-f2-a, ruling R-EU): what the records produce
  for the day the form names, what was typed, and the gap.  Split out of
  ``anchor`` when plan step X-f2-b's acknowledgement re-key pushed that module
  past the 1000-line ceiling; the boundary is WRITE DOOR against a PREVIEW of
  a save that has not happened, and it took two names public with it.
* :mod:`app.routes.accounts.history` -- The Balance history card (plan step
  X-f2-b, ruling R-EV): every balance the user has told an account it held,
  beside what its records produced just before each one.  A third subject
  beside ``detail``'s page and ``anchor``'s write door, split for the reason
  ``reconcile`` was.
* :mod:`app.routes.accounts.opening` -- What the books OPENED with (plan
  step X-f3c-2b-2a, ruling **R-HG**): the card the shared account edit page
  renders and the POST that appends a restatement.  A write door for an
  append-only MONEY fact, split from ``crud`` for the reason ``history`` was
  split from ``detail`` -- ``crud`` writes plain columns on one row and this
  goes through a service of its own (``opening_service``), under the owner's
  write lock.  The balance-history card LINKS here rather than editing in
  place: one door, two entrances, and the second is the only surface every
  account kind reaches.
* :mod:`app.routes.accounts.statements` -- What the BANK said (plan step
  ``bank_import:X-f6a-1``, ruling R-FP): the statement import page and its
  write door.  A fourth subject beside ``anchor``'s assertion, ``reconcile``'s
  outstanding set and ``history``'s record of past assertions -- and the only
  one of them sourced from outside the app.  It RECORDS and does not
  reconcile.
* :mod:`app.routes.accounts.statement_lines` -- One day's recorded bank
  lines, each with its own Remove (step#1241): the repair a reworded line
  owes, which the import refusals lead to.
* :mod:`app.routes.accounts.statement_merchants` -- WHERE YOUR MERCHANTS GO
  (plan step ``bank_import:X-gk``, ruling **bank_import:R-IC**): one row per
  merchant this account has ever seen, carrying its standing answer or *You
  have not said*, edited ONE merchant at a time.  **It MOVES NO MONEY.**
* :mod:`app.routes.accounts.statement_reconcile` -- The Reconcile page
  (step#7759, ruling#7756): every bank line that waits for the owner, each
  answered by one press that saves as it is made, and what was answered under
  Done with its Undo.  **It MOVES MONEY through doors that already exist**: it
  applies through ``apply_reviewed`` and releases through
  ``_statement_release``, which the import page's own list uses too.
* :mod:`app.routes.accounts.statement_transfer` -- What a transfer asks for the
  account the owner just picked on a bank line: the items the line could
  already be, and a loan's month (step#5047).
* :mod:`app.routes.accounts.bank_agreement` -- The two records SIDE BY SIDE
  (plan step ``bank_import:X-f6e-2``, ruling R-GF): a per-day comparison of
  what the app's own rows moved against what the bank's lines did, and of the
  two running balances.  It reports and never gates.  Its boundary against
  ``statements`` is ``difference``'s against ``anchor`` -- a read-only
  comparison of what a write door wrote is not that door's subject.
* :mod:`app.routes.accounts.types` -- Account-type CRUD for the
  per-user custom catalogue (commit C-28 / F-044).
* :mod:`app.routes.accounts.detail` -- Per-account detail pages.  The
  Fable 5 overhaul merged the former checking / interest pages into one
  ``cash_detail`` page serving every cash account kind (checking,
  ``has_interest`` types, and plain Savings / custom) but a credit card,
  which it sends to its own page (``card.dashboard``, step#1035);
  ``checking_detail`` / ``interest_detail`` remain as redirect stubs.
  Also hosts ``update_interest_params`` and the ``property_detail`` /
  ``update_appreciation_params`` pair.  Balances route through the
  balance-at seam per the E-25 / Commit-8 canonical-producer contract.

Shared validation helpers and Marshmallow schema singletons live in
:mod:`app.utils.account_validation` so every sub-module imports the
same instance, preserving the pre-split "one schema constructed at
module load" behaviour.
"""

# Re-export ``accounts_bp`` from the leaf declaration module so
# consumers that ``from app.routes.accounts import accounts_bp``
# (notably ``app/__init__.py`` at factory-time) continue to resolve
# without an edit.  Pre-F-25 the blueprint was declared inline here;
# moving it to ``_bp`` was the smallest cycle-break that preserved
# the public package surface.
from app.routes.accounts._bp import accounts_bp


# Import sub-modules for the side effect of registering their route
# decorators against ``accounts_bp``.  The ``noqa`` markers suppress
# the unused-import / out-of-order-import warnings that would
# otherwise fire on what is, by design, a deferred-import side-
# effect registration.
from app.routes.accounts import crud  # noqa: F401, E402
from app.routes.accounts import lifecycle  # noqa: F401, E402
from app.routes.accounts import reconcile  # noqa: F401, E402
from app.routes.accounts import history  # noqa: F401, E402
from app.routes.accounts import anchor  # noqa: F401, E402
from app.routes.accounts import difference  # noqa: F401, E402
from app.routes.accounts import outstanding  # noqa: F401, E402
from app.routes.accounts import opening  # noqa: F401, E402
from app.routes.accounts import types  # noqa: F401, E402
from app.routes.accounts import detail  # noqa: F401, E402
from app.routes.accounts import statements  # noqa: F401, E402
from app.routes.accounts import statement_lines  # noqa: F401, E402
from app.routes.accounts import statement_reconcile  # noqa: F401, E402
from app.routes.accounts import statement_transfer  # noqa: F401, E402
from app.routes.accounts import statement_merchants  # noqa: F401, E402
from app.routes.accounts import bank_agreement  # noqa: F401, E402


__all__ = ["accounts_bp"]
