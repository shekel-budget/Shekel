"""Parts of a review pass that only this package's tests take one by one.

Whose statement a pass reads, its creation bars, its cash-back rule, and the answers of an owner
who has given none.  They are the package's inside, so they stay in its own test folder, with the
savings account its transfer cases land on.  What other suites stage a statement with is in
``tests``: :mod:`tests._statement_rows`, :mod:`tests._match_submission`,
:mod:`tests._ledger_rows`, :mod:`tests._review_pass`, :mod:`tests._filed_lines` and
:mod:`tests._made_transfers`.
"""

from decimal import Decimal

from app.extensions import db
from app.services import account_service
from app.services.statement_match import (
    CreationBars, MerchantAnswers, MerchantSection, RuleView,
)
from app.services.statement_match._accounts import PassAccounts
from app.services.statement_match._cash_back_lines import CashBackLines
from app.services.statement_match._leftovers import Leftovers
from app.services.statement_match._vocabulary import FiledMerchants
from tests._test_helpers import open_books_before_the_first_assertion


def the_accounts(seed_user, account=None):
    """Return whose statement a pass reads and whose envelopes its lines may go in.

    Args:
        seed_user: The seeded user bundle.
        account: The account the statement is for; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match._accounts.PassAccounts` the
        pass itself derives.
    """
    return PassAccounts.of(
        seed_user["user"].id, (account or seed_user["account"]).id,
    )


def a_bars(seed_user, account=None):
    """Return the pass's creation BARS, for a test calling the door directly.

    Ruling **R-GJ**, plan step ``bank_import:X-ga``.
    :func:`~app.services.statement_match.apply_reviewed` derives one per
    REQUEST and threads it, so a case calling
    :func:`~app.services.statement_match.create_purchase_from_line` on its own
    is standing in for that caller and must supply the same thing.

    **DERIVED rather than an empty value**, and that is the property under test
    as much as a convenience: a helper that handed the door a
    ``CreationBars`` with nothing in it would make every case here blind to the
    refusal the step exists to add, which is exactly the *fixture that bypasses
    the production door* shape this suite has been burned by before.  Built at
    the point of USE, for the reason :func:`~tests._review_pass.a_scope` is.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.CreationBars`.
    """
    return CreationBars.build(
        seed_user["user"].id, (account or seed_user["account"]).id,
    )


def no_bars():
    """Return bars that bar nothing, for a case whose subject is not a bar.

    Returns:
        A :class:`~app.services.statement_match.CreationBars` over an account
        that is not a card, whose merchants nobody has answered *never* for and
        no source says anything about.
    """
    return CreationBars(
        never=frozenset(),
        filed=FiledMerchants(
            account_payments=frozenset(), payments_received=frozenset(),
            cash_back=frozenset(),
        ),
        on_a_card=False,
    )


def no_cash_back():
    """Return the cash-back rule of a statement with no such line.

    Returns:
        A :class:`~app.services.statement_match._cash_back_lines.CashBackLines`
        under which every line may be matched to every row.  It never reads
        its account's item, since no line of it is cash back.
    """
    return CashBackLines(filed=no_bars().filed, account_id=0)


def no_accounts():
    """Return the accounts of a pass no case asks about: one statement's, reaching itself.

    Returns:
        A :class:`~app.services.statement_match._accounts.PassAccounts` naming no real
        account.
    """
    return PassAccounts(
        owner_id=0, statement_id=0, statement_name="", add_refusal=None,
        envelope_account_ids=(0,),
    )


def nothing_said():
    """Return the answers of an owner who has given none, over :func:`no_bars`.

    Returns:
        A :class:`~app.services.statement_match.MerchantAnswers` holding no
        rule and barring nothing.
    """
    return MerchantAnswers(
        accounts=no_accounts(),
        view=RuleView(
            rules={}, template_names={}, active_categories={},
            stale_templates={}, stale_categories={},
            placeable={}, item_choices={},
        ),
        bars=no_bars(),
    )


def nothing_to_turn_down():
    """Return what the suggested lines of a pass with no suggestion could be recorded as.

    Returns:
        A :class:`~app.services.statement_match._leftovers.Leftovers` of nothing (step#7759).
    """
    return Leftovers(
        creatable=(), parked=(), add_shut=(), recordable_inflows=(),
        merchants=MerchantSection(merchants=(), templates=()),
    )


def a_savings_account(seed_user):
    """Return a second account of the owner's, holding $100.00, for a transfer to land on.

    **Its BOOKS open before the bootstrap period** (plan step X-f3c-2b, ruling
    **R-HG**).  Its balance is typed on the period's first day, which would open
    them there too, while a case's transfer may settle on that same day: an
    opening equity is its own day's CLOSING balance, so that settle would be
    inside it.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The :class:`~app.models.account.Account`.
    """
    savings = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=seed_user["account"].account_type_id,
            name="Savings",
            anchor_balance=Decimal("100.00"),
            observed_on=seed_user["bootstrap_period"].start_date,
        )
    )
    db.session.flush()
    open_books_before_the_first_assertion(db.session, savings)
    return savings
