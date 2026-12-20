"""What pricing reads and how often: rules that never read the column they replaced, shown by
invariance rather than agreement, and one derivation per read pass, the salary projection and
the loan resolve each run once however many row sets ask.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.services import template_amount_service, transaction_service, transfer_legs
from app.services.amount_ownership import state_own_amount
from app.services.cash_ledger import (
    derived_amount_basis,
    amounts_by_key,
)
from tests._test_helpers import (
    write_past_the_amount_seam,
    add_txn,
    capture_sql_statements,
    priced_alone,
)
from app.services.balance_at import BalanceContext
from app.services.cash_ledger._inputs import _load_inputs
from app.services.cash_ledger._input_graph import PRICING

from ._helpers import (
    _OLD_PRICE,
    _PRICE_ROSE_ON,
    _PAYCHECK_UNDER_OLD_PRICE,
    _basis_for,
    _priced_template,
    _salary_template,
    _template_row,
    _legs_of,
    _priced_transfer_template,
    _template_transfer,
    _loan_payment,
)


class TestTheRulesDoNotReadTheColumnTheyReplace:
    """The invariance property, which agreement alone cannot show.

    The unit twin of the exhaustive oracle's second pass: a derived row's answer
    must not move when its own stored amount does.  An adversarial review
    deleted the entire resolver -- ``return txn.estimated_amount`` -- and the
    agreement pass still reported 997 of 997 rows correct, so this is the shape
    of assertion that can tell the two apart.
    """

    @pytest.mark.parametrize("nudge", [Decimal("1000.00")])
    def test_a_template_rows_answer_ignores_its_own_column(
        self, app, db, seed_user, seed_periods, nudge,
    ):
        """Re-pricing the row's column moves nothing: the definition decides.

        The nudge is written in memory and never flushed, because since plan
        step X-au-c2 it CANNOT be flushed:
        ``ck_transactions_amount_ownership`` refuses a figure beside a
        declaration, which is what turns this property from a measurement into a
        construction.  The in-memory write is still what grades the rule.

        **It is written to the private COLUMN since plan step X-au-k, and the
        reason is the property itself.**  The pair is one attribute now, so
        ``state_own_amount`` would ALSO release the declaration -- the row
        would legitimately own the nudge, the resolver would rightly answer
        it, and this test would be grading an OWN row while claiming to grade
        a derived one.  Reaching past the mapping is the only way left to hold
        a derived row beside a rival figure, and that it is the only way left
        is what X-au-k bought.

        Both asks are of the amounts door, the row a set of one (plan#4093,
        ruling plan#4123).  The first loads the row's inputs before the nudge
        is planted, so the second re-selects nothing and the planted state
        reaches the rule, as in :meth:`test_a_legs_answer_ignores_its_parents_column`.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        basis = _basis_for(seed_user)
        before = priced_alone(amounts_by_key, txn, basis)
        with db.session.no_autoflush:
            write_past_the_amount_seam(txn, nudge)
            assert priced_alone(amounts_by_key, txn, basis) == before
            write_past_the_amount_seam(txn, None)

    def test_a_declared_row_cannot_carry_a_rival_figure_at_all(
        self, app, db, seed_user, seed_periods,
    ):
        """The invariance above, made structural rather than asserted.

        A derived row whose column holds a figure is the state the whole arc
        exists to delete, and it is the state the CHECK forbids -- so the
        rival figure the test above writes in memory cannot survive a flush.

        It reaches past the mapping for the same reason that test does: since
        plan step X-au-k the seam cannot express this state at all, so a
        control routed through it would grade the type and never reach the
        database.  Both tiers are graded, one per test.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        write_past_the_amount_seam(txn, Decimal("1000.00"))
        with pytest.raises(IntegrityError, match="ck_transactions_amount_ownership"):
            db.session.flush()
        db.session.rollback()

    def test_a_legs_answer_ignores_its_parents_column(
        self, app, db, seed_user, seed_periods,
    ):
        """Only the definition moves a generated transfer's leg.

        **Renamed and re-expressed at plan step balance:X-bi-6-4d-2** (it was
        ``test_a_shadows_answer_ignores_both_its_own_column_and_its_parents``;
        ruling **R-BAL167** class 1).  The expense side is its LEG, priced by
        ``amounts_by_key``; the parent's rival ``$2,424.24`` and the
        re-price to ``$199.00`` stand, and the shadow's own rival
        ``$4,242.42`` went with the shadow, which has no column to hold it.
        """
        template = _priced_transfer_template(seed_user)
        xfer = _template_transfer(seed_periods[_PAYCHECK_UNDER_OLD_PRICE], template)
        expense_leg, _income_leg = _legs_of(xfer)
        basis = _basis_for(seed_user)
        # Priced once BEFORE the rival is planted, as a screen prices it
        # before anything moves (plan#4093).  The set door loads what it
        # prices, re-selecting a transfer missing an input, and a re-select
        # rebuilds the ownership composite from the two columns -- which
        # refuses the figure-beside-a-declaration this case plants, a state
        # only writing past the mapping can make.  Loaded first, the planted
        # state reaches the RULE, which is this case's subject.
        assert amounts_by_key([expense_leg], basis) == {
            expense_leg.cell_key: _OLD_PRICE,
        }
        with db.session.no_autoflush:
            # The rival figure is written past the mapping, for the reason
            # ``test_a_template_rows_answer_ignores_its_own_column`` states:
            # the act would release the declaration and the test would grade
            # an OWN row.
            write_past_the_amount_seam(xfer, Decimal("2424.24"))
            assert amounts_by_key([expense_leg], basis) == {
                expense_leg.cell_key: _OLD_PRICE,
            }
            write_past_the_amount_seam(xfer, None)
        template_amount_service.set_amount(
            template, Decimal("199.00"), effective_on=_PRICE_ROSE_ON,
        )
        db.session.flush()
        assert amounts_by_key([expense_leg], basis) == {
            expense_leg.cell_key: Decimal("199.00"),
        }

    def test_an_own_rows_answer_follows_its_own_column(
        self, app, db, seed_user, seed_periods,
    ):
        """The other half of the property: an OWN row's column IS its answer."""
        txn = add_txn(db.session, seed_user, seed_periods[0], "Haircut", "35.00")
        basis = _basis_for(seed_user)
        with db.session.no_autoflush:
            state_own_amount(txn, Decimal("36.00"))
            assert priced_alone(amounts_by_key, txn, basis) == Decimal("36.00")
            state_own_amount(txn, Decimal("35.00"))


def _touch(*rows):
    """Refresh *rows* from the database, outside any statement capture.

    ``db.session.commit()`` EXPIRES every instance, so the next attribute read
    emits a PK SELECT.  The query-count controls below are about whether a
    DERIVATION re-runs, and a refresh landing inside their capture would make
    them assertions about SQLAlchemy's expiry policy instead.

    Args:
        rows: The ORM instances to load back.
    """
    for row in rows:
        _ = row.estimated_amount


class TestTheBasisIsOneDerivationPerReadPass:
    """The property plan step X-au-c2b's restructure exists to make structural.

    A basis held per-row ANSWERS for one row SET until that step, so a request
    that loaded two row sets ran the paycheck engine and the loan resolver twice
    -- findings **N-268** and **N-269**, two filings of that one cause.  Holding
    the DERIVATIONS instead makes "one pricing pass per read pass" a property of
    the object rather than a discipline every surface has to remember, and these
    are the controls that say so.

    Each is a QUERY-COUNT assertion, because that is the only thing that can
    tell a memo from a re-derivation: both answer the same figure, which is
    exactly why the duplication went unnoticed long enough to be filed twice.
    The one exception is the no-derivation case below, which reads the two
    memos directly since plan step balance:X-bi-7c (an ordinary row prices
    through its definition now, so "no statement at all" stopped being the
    fact) and bounds the row's own reads beside it.
    """

    def test_no_paycheck_and_no_loan_payment_means_neither_derivation_resolves(
        self, app, db, seed_user, seed_periods,
    ):
        """A row set with neither kind resolves neither derivation.

        The "fast no-op when there are no candidates" property the row-set
        producers had, KEPT rather than traded away for the sharing: both
        derivations are lazy, so a row set that names neither kind resolves
        neither (``live_override``, whose two halves answered ``None`` from the
        row's own columns, went at plan step X-au-d).  Without that the salary
        projection would run on every read pass in the app.

        **The BASIS is built inside the capture, and that is what makes this a
        control.**  Built outside it, an eagerly-loading derivation issues its
        query before the capture opens and this passes anyway -- which a
        mutation check caught it doing: making ``LoanPricing`` load its config
        map in its constructor left the assertion green.
        """
        row = add_txn(db.session, seed_user, seed_periods[0], "Haircut", "35.00")
        db.session.commit()
        # The commit EXPIRED the row, so the first attribute read refreshes it
        # from the database.  Done here rather than inside the capture: that
        # SELECT is SQLAlchemy's, not the derivation's, and counting it would
        # make this assertion about the session rather than about laziness.
        _touch(row)
        # The two pins are read out HERE for the same reason: the commit
        # expired the seeded ``User`` and ``Scenario`` too, and their refresh
        # SELECTs are the session's rather than the amount model's.
        user_id = seed_user["user"].id
        scenario_id = seed_user["scenario"].id

        built = {}

        def _price():
            built["basis"] = derived_amount_basis(user_id, scenario_id)
            return amounts_by_key([row], built["basis"])

        _answer, statements = capture_sql_statements(_price)

        assert _answer == {row.id: Decimal("35.00")}
        # **Graded on the two derivations' own memos since plan step
        # balance:X-bi-7c** (ruling **R-BAL59**, the rule-5 batch).  An
        # ordinary expense row is a ONE-OFF -- a rule-less definition's placed
        # row, TEMPLATE-priced (rule 3) -- so pricing it reads the row's OWN
        # relations: its definition, that definition's price series, and the
        # one salary-profile row rule 2's refinement asks about, which the set
        # door loads before it prices (plan#4093).  This asserted
        # ``statements == []`` while the row OWNED its figure and rule 1
        # answered from the row alone; what the control has always been about
        # is the two DERIVATIONS of the basis, and neither may have resolved.
        # The memos are read directly because a statement's text cannot tell
        # the refinement's one-profile read from the projection's.
        basis = built["basis"]
        touched = [text for text, _params in statements]
        # Pylint: ``protected-access`` -- the derivation's memo IS the fact.
        assert basis.salary._profiles is None, (  # pylint: disable=protected-access
            "pricing an ordinary expense row must not resolve the paycheck "
            f"derivation; got {touched}"
        )
        # The loan derivation's memo is the pass's ``LoanCalendars`` since plan
        # step recurrence:R25 (it was ``LoanPricing._loans``); any loan price
        # asks it for the loan's contract first, so it holding no contract is
        # "no loan resolved" (one memo since plan step recurrence:R16-f, where
        # the params and the calendar each had their own).
        # Pylint: ``protected-access`` -- the loan derivation's memo IS the fact.
        terms = basis.loans._terms  # pylint: disable=protected-access
        # Pylint: ``protected-access`` -- its memo IS the fact.
        assert not terms._contracts, (  # pylint: disable=protected-access
            "pricing an ordinary expense row must not resolve the loan "
            f"derivation; got {touched}"
        )
        # The row's own reads were BOUNDED here (``<= 3``: finding BAL-511's
        # three per definition) until ruling plan#4124 deleted the bound: the
        # set door loads them, a fixed handful whatever the set's size, which
        # ``test_the_door_loads_what_it_prices`` grades as one row against
        # forty rather than as a cap on a cost the design permits.

    def test_the_salary_projection_runs_ONCE_however_many_row_sets_ask(
        self, app, db, seed_user, seed_periods,
    ):
        """Two row sets, one basis, one paycheck engine run.

        The direct control on **N-268**: the dashboard pulse priced rows the
        cash fold had already priced, and paid a second full projection for it.
        The second ask must issue no statement at all -- not merely fewer.

        **Both rows are loaded through the amount model's own door first**
        (ruling plan#4124, which kept this control when the query caps went):
        with every input the rules read already in the session, a statement
        on either ask can only be a derivation running, so the first ask's
        statements are the projection's and the second's must be none.
        """
        template, _profile = _salary_template(seed_user)
        # DERIVED, not owning: an OWN paycheck is answered by rule 1 off its own
        # column and touches no projection at all, so the first ask would issue
        # no statement and this control would measure nothing (plan step
        # X-au-d, where the map became ``amounts_by_key``).
        first = _template_row(
            seed_periods[0], template,
        )
        second = _template_row(
            seed_periods[1], template,
        )
        db.session.commit()
        basis = _basis_for(seed_user)
        _touch(first, second)
        _load_inputs([first, second], PRICING)

        _first, first_statements = capture_sql_statements(
            lambda: amounts_by_key([first], basis),
        )
        _second, second_statements = capture_sql_statements(
            lambda: amounts_by_key([second], basis),
        )

        assert first_statements, "the first ask must resolve the projection"
        assert second_statements == [], (
            "the second row set must answer from the derivation the first "
            f"resolved; got {[text for text, _params in second_statements]}"
        )
        # The ANSWER, not just the query count.  A memo that answers correctly
        # once and empty afterwards satisfies a count assertion perfectly, and
        # an adversarial review of this file caught exactly that omission: the
        # second ask must be the same live net, not merely cheap.
        assert _first[first.id] == _second[second.id] > Decimal("0")

    def test_the_loan_resolve_runs_ONCE_however_many_legs_ask(
        self, app, db, seed_user, seed_periods,
    ):
        """Both legs of one payment, one basis, one loan resolve.

        The direct control on **N-269**: the transfer settle door re-queried the
        transfer and re-resolved the loan for every offered row, because each
        offered row built its own basis.  The two legs of one payment are the
        smallest shape that shows it -- they share the transfer, the config and
        the destination loan, so everything the second ask needs is what the
        first resolved.

        **It asks the RESOLVER since plan step X-au-g-2c-2**, where it asked
        ``basis.loans.live_cash``.  That is a wider claim rather than a
        translation: the memo it grades is still ``LoanPricing._loan``, but the
        path ran through ``amount_rule`` and rule 4, so a second shadow that
        re-read its transfer or re-resolved its template showed up here too.
        Both shadows were ``_touch``-ed first, so the relationship loads were
        not what the count measured.

        **Renamed and re-expressed at plan step balance:X-bi-6-4d-2** (it was
        ``test_the_loan_resolve_runs_ONCE_however_many_shadows_ask``; ruling
        **R-BAL167** class 1).  The two asks are the payment's two LEGS, each
        priced by ``amounts_by_key``, where they were its two shadow rows
        priced by the resolver.  Both legs hold ONE transfer, so the second
        cannot re-read it.  What the empty second count can see is a
        STATEMENT: a loan resolved again, or any explicit query.  The
        definition and its settings are relationships the first ask loaded,
        so reading them again issues none, and this count cannot say whether
        the second ask re-read them.  The legs are built after the commit and
        before either capture, which reads the transfer's columns back where
        ``_touch`` read each row's.  **The transfer is loaded through the
        amount model's own door first** (ruling plan#4124), so the first ask's
        statements are the loan resolve's and the second's must be none.
        """
        xfer = _loan_payment(seed_user, derive=True)
        db.session.commit()
        basis = _basis_for(seed_user)
        first, second = _legs_of(xfer)
        _load_inputs([xfer], PRICING)

        _first, first_statements = capture_sql_statements(
            lambda: amounts_by_key([first], basis)[first.cell_key],
        )
        _second, second_statements = capture_sql_statements(
            lambda: amounts_by_key([second], basis)[second.cell_key],
        )

        assert first_statements, "the first ask must resolve the loan"
        assert second_statements == [], (
            "the second leg must answer from the loan already resolved; got "
            f"{[text for text, _params in second_statements]}"
        )
        # The FIGURE: both legs of one payment are priced off its one
        # transfer, so a memo that answered ``None`` the second time would
        # show two figures for one transfer while passing every query-count
        # assertion.
        assert _first == _second == Decimal("1499.10")

    def test_the_settle_freeze_and_the_display_ask_ONE_rule(
        self, app, db, seed_user, seed_periods,
    ):
        """The AMOUNT MODEL is the single rule, where there were two functions.

        ``live_loan_transfer_amounts`` (the display) and
        ``live_loan_payment_amount`` (the settle freeze) were two
        implementations of one rule, the second's docstring stating that it
        "mirrors" the first's candidate filter -- kept in step by hand, which is
        the shape that eventually disagrees.  They became one method
        (``LoanPricing.live_cash``) at plan step X-au-c2b and NO method at plan
        step X-au-g-2c-2: a derived payment is priced by rule 4, so the settle
        books what the display shows because both ask the resolver.

        The control is unchanged in kind and stronger in reach -- it now spans
        two packages rather than two callers of one method: what the screen
        publishes (``amounts_by_key``) and what a tick would book
        (``transaction_service``'s settle composition, the one
        composition since ruling plan#1983's settle fold deleted
        ``transfer_service.leg_settle_amount``) must be the same figure.
        Both are asked of the checking-side LEG since plan step
        ``balance:X-bi-6-4d-2``, which prices a leg off its transfer and its
        side's record and deleted ``settle_amount(shadow)``; they were asked
        of the checking-side twin row until then (``amounts_by_key``,
        ``settle_amount``), and the figure is unchanged (ruling R-BAL167
        class 1, plan step balance:X-bi-6-4d-2).  The tick's figure is asked
        of the settle's set door, ``transaction_service.settle_amounts_by_key``,
        with the leg a set of one since plan step plan#4093 (ruling plan#4123:
        callers price a set), where ``settle_amount`` was asked of the leg's
        transfer; that door values a leg as its transfer too.
        """
        # The payment is the transfer, and the leg is its checking side, where
        # it was the checking-side shadow's transfer and account until plan
        # step balance:X-bi-6-4d-2 (ruling R-BAL167 class 4).
        xfer = _loan_payment(seed_user, derive=True)
        db.session.commit()
        basis = _basis_for(seed_user)
        leg = transfer_legs.leg_of(xfer, xfer.from_account_id)

        displayed = amounts_by_key([leg], basis)[leg.cell_key]
        booked = transaction_service.settle_amounts_by_key([leg], basis)[leg.cell_key]

        assert booked == displayed == Decimal("1499.10")

    def test_one_read_pass_hands_out_the_SAME_basis(  # pylint: disable=unused-argument
        self, app, db, seed_user, seed_periods,
    ):
        """``BalanceContext.amounts()`` memoizes, so a render holds one.

        Identity, not equality: two bases with the same pins ARE equal (the
        derivations are excluded from the comparison, exactly as
        ``BalanceContext``'s own memo caches are), so an equality assertion
        would pass on two objects that each resolve the projection separately.

        Pylint: ``unused-argument`` -- ``app``, ``db`` and ``seed_periods``
        are requested for the state they set up (the app context, the
        database, the periods the read pass is built over), never read.
        """
        ctx = BalanceContext.build(seed_user["user"].id)

        assert ctx.amounts() is ctx.amounts()
        # And that it memoized the RIGHT one.  A defect passing the wrong ids
        # -- ``derived_amount_basis(self.user_id, self.user_id)``, or a hardcoded
        # baseline -- memoizes just as well, and on a single-user single-
        # scenario seed the two ids are often equal, so identity alone cannot
        # see it.  The pins are public fields precisely so this is assertable.
        assert ctx.amounts().user_id == ctx.user_id
        assert ctx.amounts().scenario_id == ctx.scenario_id
