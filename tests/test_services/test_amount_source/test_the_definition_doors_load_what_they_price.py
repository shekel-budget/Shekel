"""The definition doors load what they price (plan#4093, ruling plan#4162).

Pricing a recurring definition with no row -- what its row on a day would
cost (``definition_cash_by_row``) or what it states on a day
(``stated_prices``) -- reads the definition's salary link or settings row and
its price series, all ``lazy="select"``.  Each door re-selects the
definitions the declared graph (:data:`~app.utils.amount_relationships
.DEFINITION`) says pricing would fetch for, before it prices, as the row
doors do (``test_the_door_loads_what_it_prices``).  These are the controls on
what that claims of itself: one definition costs the statements twenty do,
loaded bare and expired by a commit; a set already loaded costs none; and
after a door's own load no arm fetches anything.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db as _db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.cash_ledger import (
    DefinitionDay,
    DefinitionRow,
    definition_cash_by_row,
    stated_prices,
)
from app.services.cash_ledger._inputs import _load_inputs
from app.utils.amount_relationships import DEFINITION, load_options
from tests._test_helpers import capture_sql_statements, create_savings_account

from ._helpers import (
    _OLD_PRICE,
    _PRICE_ROSE_ON,
    _basis_for,
    _loan_payment,
    _mortgage,
    _priced_template,
)
from .test_the_door_loads_what_it_prices import _lazy_loads, _tables

#: The day every case prices on: under the definitions' first stated price,
#: before the second (``_PRICE_FELL_ON``), so every rule 3 answer is
#: ``_OLD_PRICE``.
_PRICED_ON = date(2026, 2, 1)

#: How many definitions the larger set holds.
_MANY = 20


def _transfer_definition(seed_user, to_account, number):
    """A rule 3 TRANSFER definition into *to_account*, its series one price.

    No loan-payment settings row, so its row would be priced by its series;
    no rule and no rows, since the doors price the definition itself.
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        from_account_id=seed_user["account"].id,
        to_account_id=to_account.id,
        name=f"Contribution {number}",
    )
    _db.session.add(template)
    _db.session.flush()
    template_amount_service.set_amount(
        template, _OLD_PRICE, effective_on=_PRICE_ROSE_ON,
    )
    return template


def _stated_asks(templates):
    """Ask :func:`stated_prices` for each of *templates* on :data:`_PRICED_ON`.

    The subject is a constant, so building the asks reads nothing off a
    definition: an expired one is left for the door to load.
    """
    return {DefinitionDay(template, _PRICED_ON): "a stated ask" for template in templates}


def _cash_asks(templates, to_account_id):
    """Ask :func:`definition_cash_by_row` for each of *templates*' row on :data:`_PRICED_ON`.

    The destination is handed in rather than read off each definition, for
    the reason :func:`_stated_asks` gives for its subject.
    """
    return {
        DefinitionRow(
            template=template, due_date=_PRICED_ON,
            period_start=_PRICED_ON, to_account_id=to_account_id,
        ): "a cash ask"
        for template in templates
    }


def _no_basis():
    """The basis source for a set holding no loan payment: never asked."""
    raise AssertionError("a set holding no loan payment asked for a basis")


def _many_definitions(seed_user):
    """:data:`_MANY` definitions of each kind, committed; their ids and destination.

    Returns:
        ``(transaction ids, transfer ids, the transfers' destination id)``,
        each id list ascending.
    """
    savings = create_savings_account(
        seed_user, _db.session, "Money Market", Decimal("5000.00"),
    )
    transactions = [
        _priced_template(seed_user, name=f"Bill {number}")
        for number in range(_MANY)
    ]
    transfers = [
        _transfer_definition(seed_user, savings, number)
        for number in range(_MANY)
    ]
    _db.session.commit()
    return (
        sorted(template.id for template in transactions),
        sorted(template.id for template in transfers),
        savings.id,
    )


def _loaded(table, ids, *, options=(), expired=False):
    """Load the definitions *ids* afresh, as asked; the caller HOLDS the list.

    The session is emptied first, so nothing a previous measurement loaded is
    in its identity map.  *expired* commits after the load, which expires
    every attribute of every definition.  The list must be held while it is
    priced: the identity map holds weak references, and a definition nothing
    holds is fetched again, rightly.
    """
    _db.session.expunge_all()
    templates = (
        _db.session.query(table)
        .options(*options)
        .filter(table.id.in_(ids))
        .order_by(table.id)
        .all()
    )
    if expired:
        _db.session.commit()
    return templates


#: Each door, the kind of definition it is measured over, and how a set of
#: those definitions is asked of it.  A kind's loader options are the graph's
#: (``load_options(DEFINITION[table])``), which published them as two option
#: sets until plan#4236.
_DOORS = {
    "stated": (
        TransactionTemplate,
        lambda templates, _destination: stated_prices(_stated_asks(templates)),
    ),
    "cash": (
        TransferTemplate,
        lambda templates, destination: definition_cash_by_row(
            _cash_asks(templates, destination), _no_basis,
        ),
    ),
}


class TestOneDefinitionCostsWhatTwentyDo:
    """Per door, a set of 20 definitions issues the same statements as a set of 1.

    The property the design is (ruling plan#4121, for definitions by ruling
    plan#4162): one batched statement per input, whatever the set's size.  A
    door that loaded per definition, or pricing that still fetched an input
    lazily, issues statements in proportion to the definitions and fails it.
    """

    @pytest.mark.parametrize("expired", [False, True], ids=["bare", "expired"])
    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_twenty_definitions_cost_the_statements_one_does(
        self, app, db, seed_user, door, expired,
    ):
        """Twenty definitions read the same tables, in the same order, as one."""
        transaction_ids, transfer_ids, destination = _many_definitions(seed_user)
        table, price = _DOORS[door]
        ids = transaction_ids if table is TransactionTemplate else transfer_ids
        reads = {}
        for count in (1, _MANY):
            templates = _loaded(table, ids[:count], expired=expired)
            priced, statements = capture_sql_statements(
                lambda held=templates: price(held, destination),
            )
            # Rule 3 on a day under the first stated price, for each.
            assert list(priced.values()) == [_OLD_PRICE] * count
            reads[count] = _tables(statements)

        assert reads[1] == reads[_MANY]
        own = (
            "budget.transaction_templates" if table is TransactionTemplate
            else "budget.transfer_templates"
        )
        assert reads[1][0] == own and set(reads[1]) <= {
            own,
            "salary.salary_profiles",
            "budget.loan_payment_settings",
            "budget.template_amount_versions",
        }, reads[1]


class TestALoadedSetOfDefinitionsCostsNothing:
    """Definitions loaded with the graph's options for their kind price with no statement.

    Ruling plan#4122, for definitions: a set missing nothing is not
    re-selected, so it never flushes -- which is what lets the conflict
    chooser price the definition an edit has staged.
    """

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_loaded_set_prices_with_no_statement(
        self, app, db, seed_user, door,
    ):
        """Twenty definitions loaded with the options: no statement."""
        transaction_ids, transfer_ids, destination = _many_definitions(seed_user)
        table, price = _DOORS[door]
        ids = transaction_ids if table is TransactionTemplate else transfer_ids
        templates = _loaded(
            table, ids, options=load_options(DEFINITION[table]),
        )

        priced, statements = capture_sql_statements(
            lambda: price(templates, destination),
        )

        assert statements == [], _tables(statements)
        assert list(priced.values()) == [_OLD_PRICE] * _MANY


def _every_arm(seed_user):
    """One definition per arm the two doors reach, committed, with its asks.

    Through :func:`stated_prices`: a transaction definition's series (rule
    3).  Through :func:`definition_cash_by_row`: a transfer definition's
    series (rule 3), a manual loan payment's series plus its standing extra
    and a derive-mode loan payment the loan prices (rule 4's two arms), each
    into a mortgage of its own.

    Returns:
        ``(definitions, stated asks, cash asks, the derive arm's
        installment)``; the installment is ``derive_cash``'s four arguments,
        so a case can resolve the loan before it measures.
    """
    savings = create_savings_account(
        seed_user, _db.session, "Money Market", Decimal("5000.00"),
    )
    transaction = _priced_template(seed_user)
    transfer = _transfer_definition(seed_user, savings, 0)
    derived = _loan_payment(seed_user, derive=True)
    manual = _loan_payment(
        seed_user, derive=False, extra=Decimal("150.00"),
        to_account=_mortgage(seed_user, name="Second Mortgage"),
    )
    _db.session.commit()
    stated = {DefinitionDay(transaction, _PRICED_ON): "the transaction"}
    cash = {
        DefinitionRow(
            template=transfer, due_date=_PRICED_ON,
            period_start=_PRICED_ON, to_account_id=savings.id,
        ): "the transfer",
    }
    for payment in (derived, manual):
        cash[DefinitionRow(
            template=payment.template, due_date=payment.due_date,
            period_start=payment.pay_period.start_date,
            to_account_id=payment.to_account_id,
        )] = "a loan payment"
    installment = (
        derived.due_date, derived.pay_period.start_date,
        derived.to_account_id, Decimal("0.00"),
    )
    definitions = [transaction, transfer, derived.template, manual.template]
    return definitions, stated, cash, installment


class TestAfterTheLoadNoDefinitionArmFetches:
    """After a door's own load, pricing every definition arm makes no lazy load.

    The control on the GRAPH rather than on the loader: a rule that starts
    reading a relationship :data:`DEFINITION` does not name is fetched lazily
    after the load, and shows here.  Every attribute is expired after the set
    is built, and a fresh basis's loan derivation is resolved through the
    derivation itself (it reads its own objects, none of a definition's
    inputs), so the only thing that can load a definition's inputs before
    the measured pricing is the door's loader.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_pricing_after_the_load_fetches_nothing(
        self, app, db, seed_user,
    ):
        """Every arm of both doors prices with no relationship load or refresh."""
        definitions, stated, cash, installment = _every_arm(seed_user)
        expected_stated = stated_prices(stated)
        expected_cash = definition_cash_by_row(
            cash, lambda: _basis_for(seed_user),
        )
        db.session.expire_all()
        basis = _basis_for(seed_user)
        assert basis.loans.derive_cash(*installment) is not None

        _load_inputs(definitions, DEFINITION)
        with _lazy_loads() as fetched:
            priced_stated = stated_prices(stated)
            priced_cash = definition_cash_by_row(cash, lambda: basis)

        assert fetched == []
        assert priced_stated == expected_stated
        assert priced_cash == expected_cash
        # The arms' own figures, so the equality above is not two wrong
        # answers agreeing: rule 3 at the first stated price for the
        # transaction and the transfer; the manual payment's stated
        # $1,300.00 plus its standing $150.00.  The derive arm's P&I $1,199.10
        # + escrow $300.00 = $1,499.10.
        assert list(expected_stated.values()) == [_OLD_PRICE]
        assert sorted(expected_cash.values()) == sorted([
            _OLD_PRICE, Decimal("1450.00"), Decimal("1499.10"),
        ])

    def test_a_set_holding_no_loan_payment_never_asks_for_a_basis(
        self, app, db, seed_user,
    ):
        """Rule 3 alone needs no basis, so the cash door never builds one.

        Ruling R-R30 allows the refusal building a basis makes (an owner with
        no baseline scenario) only for a definition paying into a loan; the
        door takes its basis as a source for that reason, and this is the
        control that it does not ask it for a rule 3 definition.
        """
        _transaction_ids, transfer_ids, destination = _many_definitions(seed_user)
        templates = _loaded(TransferTemplate, transfer_ids)

        priced = definition_cash_by_row(
            _cash_asks(templates, destination), _no_basis,
        )

        assert list(priced.values()) == [_OLD_PRICE] * _MANY
