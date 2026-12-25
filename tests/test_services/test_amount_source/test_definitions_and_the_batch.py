"""A definition priced with no row by the row's own rule (plan step R16-b-2); the batch tier and
the merged map derived from it; a budget that is not a contribution (ruling E-21); and one
displayed figure per row on every surface.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, StatusEnum
from app.exceptions import AmountUnresolvable
from app.models.transfer_template import TransferTemplate
from app.services import salary_row_pricing
from app.services.cash_ledger import (
    AmountBasis,
    AmountRule,
    DefinitionRow,
    amount_rule,
    amounts_by_key,
    contributions_by_key,
    definition_cash_by_row,
    is_loan_payment_definition,
)
from app.services.cash_ledger import transfer_amount_rule
from tests._test_helpers import add_txn, create_savings_account, priced_alone
from tests.test_services.test_card_payment_price import _card, _works_out
from app.routes.grid._items import build_amount_maps
from app.services.row_valuation import settled_contribution

from ._helpers import (
    _OLD_PRICE,
    _PAYCHECK_UNDER_OLD_PRICE,
    _NOT_AN_ANSWER,
    _basis_for,
    _priced_template,
    _salary_template,
    _template_row,
    _legs_of,
    _priced_transfer_template,
    _template_transfer,
    _loan_payment,
    _derive_mode_payment_to_a_non_loan,
)


def _row_of(xfer) -> DefinitionRow:
    """The four pricing columns a written transfer carries, as the estimate sees them."""
    return DefinitionRow(
        template=xfer.template,
        due_date=xfer.due_date,
        period_start=xfer.pay_period.start_date,
        to_account_id=xfer.to_account_id,
        series_number=xfer.series_number,
    )


def _estimate(
    row: DefinitionRow, basis: AmountBasis, subject: str = "the estimate",
) -> Decimal:
    """Price *row* as the estimate does: the definition set door, a set of one.

    ``definition_cash_by_row`` takes the basis as its source (it asks for one
    only when a loan payment is priced), so the case's basis is handed as a
    source answering it.
    """
    return definition_cash_by_row({row: subject}, lambda: basis)[row]


class TestTheDefinitionPriceIsTheRowsOwnRule:
    """:func:`~app.services.cash_ledger.definition_cash_by_row`, plan step **R16-b-2** (R-R67).

    The balance seam's ESTIMATED loan tier prices an occurrence no row answers
    yet, and the estimate must be what the row would resolve to -- or the
    loan's payoff moves the moment generation writes the row.  Each test
    prices a WRITTEN transfer twice: through the row's own rule and through
    the definition door over the same four columns, and asserts the two
    equal.  The equality is the property; the arithmetic each case pins is
    the sibling class's, restated so a wrong shared arm cannot pass by
    agreeing with itself.
    """

    def test_a_series_priced_definition_answers_the_rows_rule_3_figure(
        self, app, db, seed_user, seed_periods,
    ):
        """Rule 3: the definition's series as of the row's due date, $178.00."""
        template = _priced_transfer_template(seed_user)
        xfer = _template_transfer(seed_periods[_PAYCHECK_UNDER_OLD_PRICE], template)
        basis = _basis_for(seed_user)
        row = _row_of(xfer)

        estimate = _estimate(row, basis)

        assert estimate == priced_alone(amounts_by_key, xfer, basis)
        assert estimate == _OLD_PRICE
        assert not is_loan_payment_definition(xfer.template)

    def test_a_derive_mode_loan_payment_answers_the_rows_rule_4_figure(
        self, app, db, seed_user, seed_periods,
    ):
        """Rule 4, derive arm: P&I $1,199.10 + escrow $300.00 = $1,499.10."""
        xfer = _loan_payment(seed_user, derive=True)
        basis = _basis_for(seed_user)
        row = _row_of(xfer)

        estimate = _estimate(row, basis)

        assert estimate == priced_alone(amounts_by_key, xfer, basis)
        assert estimate == Decimal("1499.10")
        assert is_loan_payment_definition(xfer.template)

    def test_a_manual_loan_payment_with_an_extra_answers_the_rows_rule_4_figure(
        self, app, db, seed_user, seed_periods,
    ):
        """Rule 4, manual arm: the stated $1,300.00 plus the standing $150.00."""
        xfer = _loan_payment(
            seed_user, derive=False, extra=Decimal("150.00"),
        )
        basis = _basis_for(seed_user)
        row = _row_of(xfer)

        estimate = _estimate(row, basis)

        assert estimate == priced_alone(amounts_by_key, xfer, basis)
        assert estimate == Decimal("1450.00")

    def test_an_empty_series_refuses_and_names_the_subject(
        self, app, db, seed_user, seed_periods,
    ):
        """No contract fallback: the estimate refuses exactly where the row would.

        ``standing_installment_cash`` answered the CONTRACT for a definition
        whose series was empty, which this replaces; a figure nobody stated is
        refused, and the message names what was being priced rather than a
        row id it does not have.
        """
        savings = create_savings_account(
            seed_user, db.session, "Never Priced", Decimal("5000.00"),
        )
        template = TransferTemplate(
            user_id=seed_user["user"].id,
            newest_from_account_id=seed_user["account"].id,
            newest_to_account_id=savings.id,
            name="Never Stated",
        )
        db.session.add(template)
        db.session.flush()
        basis = _basis_for(seed_user)
        row = DefinitionRow(
            template=template, due_date=date(2026, 2, 1),
            period_start=seed_periods[0].start_date,
            to_account_id=savings.id,
            series_number=None,
        )

        with pytest.raises(AmountUnresolvable, match="price series holds NO FIRST PRICE") as caught:
            _estimate(row, basis, "template 7's occurrence 2026-02-01")
        assert "template 7's occurrence 2026-02-01" in str(caught.value)

    def test_a_derive_mode_definition_with_no_loan_behind_it_refuses(
        self, app, db, seed_user, seed_periods,
    ):
        """The derive arm's refusal fires for an occurrence exactly as for a row."""
        xfer = _derive_mode_payment_to_a_non_loan(seed_user)
        basis = _basis_for(seed_user)

        with pytest.raises(AmountUnresolvable, match="would not resolve"):
            _estimate(_row_of(xfer), basis)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_cards_worked_out_payment_is_refused_by_name(self, seed_user):
        """The card's rule is never a function of one occurrence, so the leaf says where it lives.

        ruling#4548: this pricer has an arm for every rule a transfer
        definition can take, and the card's REFUSES, because the card's
        balance prices its payments, each off what the card owes after the
        ones before it (ruling#4547).  Before the ruling a card's payment
        fell through to rule 3, whose refusal named a derived amount and no
        card.  This forces the named message to fire and reads each part a
        reader acts on: what was priced, which definition and card, and where
        the figure lives.
        """
        card = _card(seed_user)
        template = _works_out(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        jan_16 = date(2026, 1, 16)
        row = DefinitionRow(
            template=template, due_date=jan_16, period_start=jan_16,
            to_account_id=card.id,
            series_number=None,
        )

        with pytest.raises(AmountUnresolvable) as caught:
            _estimate(
                row, _basis_for(seed_user),
                subject="template 7's occurrence 2026-01-16",
            )
        message = str(caught.value)
        assert message.startswith(
            "template 7's occurrence 2026-01-16 is a card's worked-out payment"
        )
        assert f"template {template.id}, into card account {card.id}" in message
        assert "ruling#4547" in message
        assert "balance_at._card_payment" in message


class TestTheBatchTier:
    """``amount_basis``, and the merged map that is now derived from it."""

    def test_the_basis_keeps_the_two_derivations_apart(
        self, app, db, seed_user, seed_periods,
    ):
        """Salary answers and loan answers come from their own derivations.

        Which rule prices a row is a fact about the row; merging the two first
        would make it a question about which map the id turned up in, which is
        the discriminator ruling R-FI refuted.

        **The loan payment is asked as its TRANSFER since plan step
        balance:X-bi-6-4d-2** (ruling **R-BAL167** class 1), and one clause
        is gone with no row to ask: ``salary_net_for(shadow, ...) is None``
        asked the salary derivation about the loan payment's shadow, and the
        payment is a transfer now, which that derivation (it takes INCOME
        transaction rows) is never handed.  The claim is narrower by that
        clause.
        """
        template, _profile = _salary_template(seed_user)
        paycheck = _template_row(
            seed_periods[0], template,
        )
        xfer = _loan_payment(seed_user, derive=True)
        basis = _basis_for(seed_user)

        # WHICH RULE prices each row is decided by the row, and the two rows
        # reach different rules.  This asked ``basis.loans.live_cash`` on both
        # until plan step X-au-g-2c-2 deleted that method; the dispatch is the
        # thing the assertion was always about, so it is asserted directly.
        # The loan payment's rule is asked of its PARENT since plan step
        # X-au-f-2 (ruling R-BAL10).
        assert amount_rule(paycheck) is AmountRule.SALARY
        assert transfer_amount_rule(xfer) is AmountRule.LOAN_PAYMENT
        # And each derivation answers its own row.  "Apart" also meant that
        # the two do not CROSS -- the salary derivation answered nothing for
        # the loan payment's shadow -- and that clause went with the shadow
        # (the docstring), so this asserts each answers, not that they part.
        assert salary_row_pricing.salary_net_for(
            paycheck, basis.salary,
        ) != Decimal(_NOT_AN_ANSWER)
        assert priced_alone(amounts_by_key, xfer, basis) == Decimal("1499.10")

    def test_a_basis_answers_for_a_row_it_was_not_built_over(
        self, app, db, seed_user, seed_periods,
    ):
        """A basis is pinned to an OWNER and a SCENARIO, never to a row set.

        This replaces the membership refusal plan step X-au-c2b deleted.  That
        guard existed because a basis stored per-row ANSWERS, so a MISS was
        indistinguishable from a producer's deliberate omission -- an
        adversarial review reproduced a manual loan payment resolved outside its
        own basis answering ``$1,250.00`` where ``$1,400.00`` was right,
        silently dropping a standing ``$150.00`` extra.  A basis holds the
        DERIVATIONS now, so nothing is ever absent: the payment's cash is
        computed from its own config whenever it is asked.  The control is the
        MANUAL-with-extra shape the review used, resolved against a basis built
        before the row existed at all.
        """
        stale = _basis_for(seed_user)
        xfer = _loan_payment(
            seed_user, derive=False, extra=Decimal("150.00"),
        )
        # Built before this payment existed, and it prices it: the definition's
        # $1,300.00 plus the standing $150.00.  The review's failing figure was
        # $1,250.00 -- the parent's stored column with the extra dropped -- and
        # it is named so the assertion cannot pass on a dropped term.  Asked
        # of the TRANSFER, whose rule the shadow answered, since plan step
        # balance:X-bi-6-4d-2 (ruling R-BAL167 class 1).
        assert priced_alone(amounts_by_key, xfer, stale) == Decimal("1450.00")
        other = add_txn(
            db.session, seed_user, seed_periods[0], "Fuel", "60.00",
        )
        assert priced_alone(amounts_by_key, other, stale) == Decimal("60.00")

    def test_ONE_map_prices_a_paycheck_a_loan_payment_and_an_owner_together(
        self, app, db, seed_user, seed_periods,
    ):
        """The map a screen reads covers every row, each by its own rule.

        **This case asserted a UNION of two maps until plan step X-au-d.**
        ``live_amounts`` held the read-time repair's answers and
        ``display_amounts_by_id`` laid them over the resolved ones; both
        cutovers deleted the repair (the loan half at X-au-g-2c-2, the salary
        half at X-au-d), so there is one map and the composition has no second
        half left to drop.  What the case still has to show is that the ONE map
        is TOTAL over kinds -- a map that had quietly stopped pricing loan
        payments, or paychecks, would satisfy a per-kind assertion perfectly.

        Three rows, three rules, three distinguishable figures: a declared
        paycheck answered by its profile, a derive-mode loan payment answered
        by the loan, and a paycheck a HUMAN re-priced answered by its own
        column.  The third is what stops the first from passing on a resolver
        that answers rule 2 for every salary-linked row whatever its ownership.

        **The map is the GRID's merged budgets map since plan step
        balance:X-bi-6-4d-2** (ruling **R-BAL167** class 1).  The loan
        payment's two shadow rows sat in ``amounts_by_key`` beside the
        paychecks; no shadow is born, and a screen holds a transfer's LEGS in
        the same map by ``leg.cell_key`` (``amounts_by_key``, since plan
        step ``balance:X-bi-6-1``).  The case asks the GRID's merge,
        ``build_amount_maps``, rather than restating it here.  It is not the
        only spelling: the dashboard pulse builds the same rows-plus-legs map
        inline (``dashboard_service/_pulse.py``), a second home for one
        derived map (CLAUDE.md rule 14), reported at plan step
        balance:X-bi-6-4d-2 rather than moved in this tests-only step.
        """
        template, _profile = _salary_template(seed_user)
        paycheck = _template_row(
            seed_periods[0], template,
        )
        repriced = _template_row(
            seed_periods[1], template, owns=True,
        )
        xfer = _loan_payment(
            seed_user, derive=True,
        )
        legs = _legs_of(xfer)
        basis = _basis_for(seed_user)

        shown = build_amount_maps([paycheck, repriced, *legs], basis).budgets

        assert set(shown) == {
            paycheck.id, repriced.id, *(leg.cell_key for leg in legs),
        }
        assert shown[legs[0].cell_key] == Decimal("1499.10")
        assert shown[legs[1].cell_key] == Decimal("1499.10")
        assert shown[repriced.id] == Decimal(_NOT_AN_ANSWER)
        assert shown[paycheck.id] > Decimal("0")
        assert shown[paycheck.id] != Decimal(_NOT_AN_ANSWER), (
            "a DECLARED paycheck is priced by its profile; answering the "
            "figure the row beside it owns would mean the rule read a column"
        )


class TestABudgetIsNotAContribution:
    """Ruling E-21's base, and the two accessors that answer it.

    A row's BUDGET and what it CONTRIBUTES are different questions, and plan
    step X-au-c2b's reader routing turns on their being different: an
    entry-tracked row's remaining, its over-budget flag and its amount cell all
    answer on the budget, which E-21 fixes on the row's own amount
    unconditionally -- never the entered actual, never status-dependent.  A
    reader handed a contribution instead would answer ``$0.00`` for a Cancelled
    envelope whose budget is still its budget, and would re-base a settled row's
    variance on the very number it is being compared against.
    """

    def test_a_cancelled_envelopes_budget_is_still_its_budget(
        self, app, db, seed_user, seed_periods,
    ):
        """The batch answers the amount; the contribution answers zero.

        Both are correct answers to their own question, which is why the reader
        has to pick.  ``$0.00`` on a Cancelled row is what a balance should
        count it as; it is not what the envelope was budgeted.
        """
        txn = add_txn(
            db.session, seed_user, seed_periods[0], "Groceries", "400.00",
        )
        txn.status_id = ref_cache.status_id(StatusEnum.CANCELLED)
        db.session.flush()
        basis = _basis_for(seed_user)

        assert amounts_by_key([txn], basis) == {txn.id: Decimal("400.00")}
        assert contributions_by_key([txn], basis) == {txn.id: Decimal("0")}

    def test_an_entered_actual_does_not_move_the_budget(
        self, app, db, seed_user, seed_periods,
    ):
        """What a row RECORDED is what it cost, never what it was budgeted.

        The control on the surprises list: its two terms are the plan and the
        record, so a plan producer that answered the record would make every
        delta zero and the list empty.  This is the row that separates them.

        **The plan half names the RESOLVER since plan step X-bu.**  It read
        ``owned_amount``, the accessor that answered the plan from the row's own
        column -- a second spelling of the question ``_resolve_transaction_amount``
        answers, and the pairing this docstring named until that step deleted it
        (finding **BAL-462**).  The contribution half is unchanged, and so are
        both figures: what the pair separates was never the accessor's doing.
        *The plan half is asked of the set door alone since
        step#4093* (ruling#4123: pricing one row is the amount model's
        own), and the resolver's separate assertion beside it went, being the
        same ask of the same door.

        **The row is SETTLED since plan step X-au-c3.**  A figure records a
        settle, so the projected row this used to build -- ``$60.00`` budgeted,
        ``$81.40`` typed -- is a state the CHECKs refuse.  The separation under
        test is unchanged and so are both figures.
        """
        txn = add_txn(
            db.session, seed_user, seed_periods[0], "Fuel", "60.00",
            status_enum=StatusEnum.DONE, settled_amount="81.40",
        )
        db.session.flush()
        basis = _basis_for(seed_user)

        assert settled_contribution(txn) == Decimal("81.40")
        assert amounts_by_key([txn], basis) == {txn.id: Decimal("60.00")}

    def test_a_derived_rows_budget_is_ANSWERED_rather_than_refused(
        self, app, db, seed_user, seed_periods,
    ):
        """A row carrying no figure of its own still has a budget.

        **This test asserted the opposite until plan step X-bu, and the
        inversion is the step.**  It read ``owned_amount(txn)`` inside a
        ``pytest.raises`` and was named for the refusal, on the ground that a
        settled-only reader handed a derived row should fail loudly rather than
        subtract a ``None``.  The refusal was real and it FIRED -- on
        ``/analytics/spending``, for every window, on production-shaped data
        (finding **BAL-462**) -- because the accessor was a SECOND answer to a
        question ``_resolve_transaction_amount`` already answers, and the two
        part exactly here: on a row an amount-source cutover has declared
        DERIVED.  What the deletion removed is the ACCESSOR -- a public,
        one-token answer to the plan question a reader could take instead of
        asking the amount model -- and NOT the refusal, which survives inside
        the amount model's own arms.  *Plan step X-bx moved that refusal into
        ``cash_ledger._amount_source`` as the private ``_own_figure`` (in
        ``cash_ledger._rule_answers`` since task#5011), so it is
        no longer reachable by a caller that spells the column read itself:
        ``shekel-private-module-import`` blocks the spelling and the module
        defines no public one.  This paragraph said it WAS reachable, which was
        true when written.*  So the surviving claim is the positive one below.

        **The two assertions guard DIFFERENT things, and an adversarial review
        corrected this paragraph's account of the first.**  It said the second
        alone would pass against a producer that had gone back to reading the
        column; it would not -- ``declare_derived`` EMPTIES the column, so such
        a producer refuses and the second assertion fails, which is exactly what
        a mutation of rule 3 measured.  What ``estimated_amount is None`` guards
        is the FIXTURE: a later change to ``_template_row`` or to the engine's
        row that left a figure on the row would keep the second assertion green
        while it graded nothing at all.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)

        assert txn.estimated_amount is None
        assert amounts_by_key(
            [txn], _basis_for(seed_user),
        ) == {txn.id: _OLD_PRICE}


class TestOneRowHasOneDisplayedFigure:
    """Every surface shows a row's amount by ONE rule (``amounts_by_key``).

    An adversarial review found that rule written twice and differently: the
    grid merged the seam's live-override map over its resolved one, while every
    HTMX fragment and the companion view published the resolved map ALONE under
    the same context key.  So a projected salary row whose profile had moved
    past its cached column showed the live net on the grid and the stale column
    in the quick-edit box the same click opened -- and that box is what a save
    posts back from, which is how a figure nobody saw gets booked.

    **The composition that defect was in is GONE as of plan step X-au-d**, and
    the class stays because the property does not: a screen and a balance still
    have to show one figure per row.  What makes that structural now is that
    the second answer has no home -- a declared row stores no column for a map
    to disagree with.
    """

    def test_a_declared_paycheck_displays_its_profiles_net(
        self, app, db, seed_user, seed_periods,
    ):
        """A paycheck the definition prices shows what the definition pays.

        The discriminator is the ROW's own column: it is empty, so a resolver
        that read it would answer ``None`` into a money map rather than a
        figure.
        """
        template, _profile = _salary_template(seed_user)
        paycheck = _template_row(
            seed_periods[0], template,
        )
        basis = _basis_for(seed_user)

        displayed = amounts_by_key([paycheck], basis)[paycheck.id]

        assert paycheck.estimated_amount is None
        assert displayed > Decimal("0")

    def test_a_paycheck_a_HUMAN_repriced_displays_the_typed_figure(
        self, app, db, seed_user, seed_periods,
    ):
        """Ownership decides, not the template's kind (finding **N-262**).

        The partner the case above needs: without it, a resolver answering
        rule 2 for every salary-linked row whatever its ownership would pass --
        and that resolver overwrites the figure a human typed, on the screen
        that same human types it into.
        """
        template, _profile = _salary_template(seed_user)
        paycheck = _template_row(
            seed_periods[0], template, owns=True,
        )
        basis = _basis_for(seed_user)

        assert amounts_by_key([paycheck], basis) == {
            paycheck.id: Decimal(_NOT_AN_ANSWER),
        }

    def test_an_ordinary_row_displays_what_it_resolves_to(
        self, app, db, seed_user, seed_periods,
    ):
        """The non-salary, non-derived case, so the map is total over kinds."""
        txn = add_txn(db.session, seed_user, seed_periods[0], "Rent", "1200.00")
        db.session.flush()
        basis = _basis_for(seed_user)

        assert amounts_by_key([txn], basis) == {txn.id: Decimal("1200.00")}
