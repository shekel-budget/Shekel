"""Which of ruling R-FI's rules prices a row: the total dispatch graded against the enum, the
classification and the refinement order two of its arms depend on, the declaration as the only
statement of ownership (finding N-262), the scenario pin that replaced the membership check, a
price that reads no status, and an amount model that asks no clock.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AmountSourceEnum, CardPaymentModeEnum, StatusEnum, TxnTypeEnum
from app.exceptions import AmountUnresolvable
from app.models.transaction import Transaction
from app.services import status_seam
from app.services.cash_ledger import (
    AmountRule,
    derived_amount_basis,
    amount_rule,
    amounts_by_key,
    contributions_by_key,
)
from app.services.cash_ledger import transfer_amount_rule, transfer_definition_rule
from app.services.cash_ledger._amount_rule import _RELATION_RULES, _TRANSFER_RELATION_RULES
from app.services.cash_ledger._rule_answers import _RULE_ANSWERS, _TRANSFER_RULE_ANSWERS
from app.services.cash_ledger._definition_cash import _DEFINITION_RULE_ANSWERS
from app.services.obligations_aggregator import _TODAYS_PRICE_BY_RULE
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    add_txn,
    one_off_row_of,
    payback_row_of,
    priced_alone,
    settlement_if_settling,
)
from tests.test_services.test_card_payment_price import _card, _works_out
from tests._legacy_credit import plant_old_credit

from ._helpers import (
    _OLD_PRICE,
    _NOT_AN_ANSWER,
    _PAYCHECK_UNDER_OLD_PRICE,
    _priced_transfer_template,
    _template_transfer,
    _basis_for,
    _resolve,
    _priced_template,
    _salary_template,
    _template_row,
    _legs_of,
    _loan_payment,
)


class TestTheDispatchIsTotal:
    """Every rule has an answer, and the enum is the list of rules."""

    def test_every_amount_rule_has_an_answer_in_one_of_the_two_tables(self):
        """The two dispatch tables cover the enum exactly -- no rule, no orphan.

        The predicate behind the module's "TOTAL dispatch" claim.  A member
        added to :class:`AmountRule` without an answer would raise a ``KeyError``
        at the lookup rather than silently taking whichever branch happened to
        be last, and this is what says so before a row does.

        **It became a UNION at plan step X-au-f-2**, where ruling **R-BAL10**
        moved rule 4 off the transaction dispatch onto the transfer's.  Written
        as a union rather than as ``set(AmountRule) - {LOAN_PAYMENT}`` on the
        transaction table: a set defined by SUBTRACTION claims members nobody
        censused, and the union states the property that is actually wanted --
        every rule is answerable somewhere.
        """
        assert set(_RULE_ANSWERS) | set(_TRANSFER_RULE_ANSWERS) == set(
            AmountRule,
        )

    def test_each_table_answers_exactly_the_rules_its_rows_can_take(self):
        """And the union does not let a rule land in only ONE table by accident.

        The union above is satisfied by a rule wired into either table, so on
        its own it would pass a LOAN_PAYMENT wired only into the transaction
        dispatch -- which is the state plan step X-au-f-2 exists to leave.  The
        two key sets are therefore named, so a member added to
        :class:`AmountRule` arrives with a decision about BOTH tables rather
        than defaulting into whichever one someone edited.

        A TRANSACTION cannot take rule 4 (its parent transfer answers it) and a
        TRANSFER cannot take rule 2 (a salary profile names a transaction
        template).  A fifth rule, a shadow's *= my parent*, was the
        transaction table's alone until plan step balance:X-bi-6-5 deleted it
        (ruling plan#1850 trimmed it from this set).
        """
        assert set(_RULE_ANSWERS) == {
            AmountRule.OWN,
            AmountRule.SALARY,
            AmountRule.TEMPLATE,
        }
        assert set(_TRANSFER_RULE_ANSWERS) == {
            AmountRule.OWN,
            AmountRule.TEMPLATE,
            AmountRule.LOAN_PAYMENT,
            AmountRule.CARD_PAYMENT,
        }

    def test_every_declarable_relation_has_a_rule(self):
        """Every relation a row may DECLARE refines into one of the four rules.

        The second half of the same totality claim, and the one plan step
        X-au-c2 added: :func:`amount_rule` now branches on
        ``amount_source_id``, so a member added to
        :class:`~app.enums.AmountSourceEnum` -- ``credit_card:CC4c``'s finance
        charge is the one already known to need one (finding **N-264**) --
        must arrive with a rule beside it.  Without this it would raise a
        ``KeyError`` on the first row that declared it, in production, instead
        of here.
        """
        assert set(_RELATION_RULES) == set(AmountSourceEnum)

    def test_every_relation_a_TRANSFER_can_declare_has_a_rule(self):
        """The transfer classifier's half, added with its table at X-au-f-2.

        A transfer may declare TEMPLATE, the one member, so its refinement
        table holds one entry.  Asserting the set both ways is what makes a NEW
        member arrive with a decision here too: a finance charge that can
        price a transfer needs an entry, and one that cannot fails the second
        assertion until it is named there with a refusal in
        :func:`transfer_amount_rule` to say so.  PARENT_TRANSFER was named
        there, refused by name, until plan step balance:X-bi-6-5 deleted the
        member and the refusal (ruling plan#1850 trimmed it from this set).
        """
        assert set(_TRANSFER_RELATION_RULES) == {AmountSourceEnum.TEMPLATE}
        assert set(AmountSourceEnum) - set(_TRANSFER_RELATION_RULES) == set()

    def test_each_pricer_of_a_transfer_definition_answers_the_rules_it_can_take(self):
        """The estimate's pricer and the Recurring page's answer the same three rules.

        Ruling plan#4548: one reading says which rule prices a transfer
        definition (:func:`transfer_definition_rule`), and each pricer of a
        definition dispatches on it through a table keyed by the rule.  A
        definition takes the card's rule, rule 4 or rule 3; rule 1 is a figure
        typed onto a row, which no definition has, and rule 2 prices a
        paycheck, a transaction template.  So OWN is the one rule a written
        transfer takes that its definition cannot, and the third assertion ties
        the two pricers to the row's table: a rule a written transfer gains
        arrives with a decision at both, where plan step credit_card:CC-6
        taught the card's rule to the row and the Recurring page but not the
        estimate.
        """
        definition_rules = {
            AmountRule.TEMPLATE, AmountRule.LOAN_PAYMENT, AmountRule.CARD_PAYMENT,
        }
        assert set(_DEFINITION_RULE_ANSWERS) == definition_rules
        assert set(_TODAYS_PRICE_BY_RULE) == definition_rules
        assert set(_TRANSFER_RULE_ANSWERS) - definition_rules == {AmountRule.OWN}


class TestOneReadingOfATransferDefinition:
    """Ruling plan#4548: which rule prices a transfer definition, read once for every pricer.

    Each case builds one kind of definition and asks :func:`transfer_definition_rule`
    of it, then asks the row classifier of a row it generated, which reads the same
    answer: a row, its estimate and the definition's figure on the Recurring page are
    priced by one rule.
    """

    def test_a_transfer_priced_from_its_series_is_rule_3(
        self, db, seed_user, seed_periods,
    ):
        """No settings row: the definition's own dated series prices it."""
        template = _priced_transfer_template(seed_user)
        xfer = _template_transfer(seed_periods[_PAYCHECK_UNDER_OLD_PRICE], template)
        assert transfer_definition_rule(template) is AmountRule.TEMPLATE
        assert transfer_amount_rule(xfer) is AmountRule.TEMPLATE

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("derive", [True, False])
    def test_a_loan_payment_in_either_mode_is_rule_4(self, seed_user, derive):
        """The settings row decides the rule; the mode only picks rule 4's arm."""
        xfer = _loan_payment(seed_user, derive=derive)
        assert transfer_definition_rule(xfer.template) is AmountRule.LOAN_PAYMENT
        assert transfer_amount_rule(xfer) is AmountRule.LOAN_PAYMENT

    @pytest.mark.usefixtures("seed_periods")
    def test_a_cards_worked_out_payment_is_the_cards_rule(self, seed_user):
        """Card-payment settings: every row it generated reads the card's rule too."""
        template = _works_out(
            seed_user, _card(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )
        assert transfer_definition_rule(template) is AmountRule.CARD_PAYMENT
        assert template.transfers
        assert {transfer_amount_rule(row) for row in template.transfers} == {
            AmountRule.CARD_PAYMENT,
        }

    @pytest.mark.usefixtures("seed_periods")
    def test_a_fixed_amount_sent_to_a_card_is_rule_3(self, seed_user):
        """A transfer into a card with no settings row is a plain one (ruling plan#2666)."""
        template = TransferTemplate(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=_card(seed_user).id,
            name="Fixed to the Visa",
        )
        assert transfer_definition_rule(template) is AmountRule.TEMPLATE

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transaction_template_reads_rule_3(self, seed_user):
        """Kind-agnostic: a bill's definition carries neither settings row.

        ``obligations_aggregator.todays_price`` asks the reading of a
        definition of either kind once no paycheck prices it, so a bill reads
        rule 3 here rather than raising on a relationship it does not have.
        """
        assert transfer_definition_rule(_priced_template(seed_user)) is (
            AmountRule.TEMPLATE
        )


class TestWhichRulePricesARow:
    """The classification, and the order two of its arms depend on."""

    def test_a_one_off_placed_today_is_priced_by_its_definition(
        self, app, db, seed_user, seed_periods,
    ):
        """An ordinary row since ``balance:X-bi-7b``: a rule-less definition prices it."""
        txn = add_txn(db.session, seed_user, seed_periods[0], "Haircut", "35.00")
        assert txn.recurs is False and txn.is_placed is True
        assert amount_rule(txn) is AmountRule.TEMPLATE

    def test_a_cc_payback_owns_its_amount(self, app, db, seed_user, seed_periods):
        """A payback carries NEITHER link, so today's rules can only call it OWN.

        The kind ruling R-FI names and this step does not move: its figure is
        DERIVED (the sum of the source row's credit entries) and stored, with no
        link for a discriminator to key on -- which is why R-FI's discriminator
        is an explicit column and why finding **N-243** stays open.  21 such rows
        on the production clone, all classified here.
        """
        source = one_off_row_of(
            seed_periods[0], name="Groceries", amount="500.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Groceries"].id,
            is_envelope=True,
        )
        payback = payback_row_of(
            db.session, seed_user, source, Decimal("123.18"),
            seed_periods[0].start_date,
        )
        assert payback.pay_period_id == seed_periods[1].id
        assert amount_rule(payback) is AmountRule.OWN

    def test_a_template_row_is_priced_by_its_definition(
        self, app, db, seed_user, seed_periods,
    ):
        """A generated row's price comes from the template's series."""
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        assert amount_rule(txn) is AmountRule.TEMPLATE

    def test_a_salary_row_beats_the_template_rule(
        self, app, db, seed_user, seed_periods,
    ):
        """SALARY is tested first, because a profile names an ordinary template.

        The precedence control: this row satisfies BOTH arms -- it has a
        template, and that template is salary-linked -- so a dispatch that
        tested TEMPLATE first would price every paycheck off a price series
        nobody ever stated.
        """
        template, _profile = _salary_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        assert amount_rule(txn) is AmountRule.SALARY

    def test_a_loan_payment_TRANSFER_beats_the_series_rule(
        self, app, db, seed_user, seed_periods,
    ):
        """LOAN_PAYMENT is tested first, because a loan payment HAS a series.

        The precedence control R-BAL10 moved here from the shadow, and its
        inverse is finding **N-263**: a loan-payment transfer that placed as a
        plain template row would be priced from its definition's series --
        which in DERIVE mode is refused outright (``owns_its_amount`` is False)
        and in MANUAL mode silently drops the standing extra.

        The parent is DECLARED here, which is what makes the refinement
        reachable: a transfer carrying its own figure takes rule 1 first,
        whatever its template says (**R-IO**).
        """
        xfer = _loan_payment(seed_user, derive=True)
        assert transfer_amount_rule(xfer) is AmountRule.LOAN_PAYMENT

    def test_a_row_that_took_its_figure_back_owns_it_again(
        self, app, db, seed_user, seed_periods,
    ):
        """A template-generated row that carries a figure owns it, definition or not.

        The state a hand re-price leaves and the state the freeze leaves are the
        same state, and it is the one the CHECK describes: a figure and no
        source.  ``is_override`` is not consulted -- see
        :class:`TestTheDeclarationDecides` for the inverse, which is the half
        finding **N-262** was about.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template, owns=True)
        assert amount_rule(txn) is AmountRule.OWN
        assert _resolve(seed_user, txn) == Decimal(_NOT_AN_ANSWER)

    def test_soft_deleting_a_row_does_not_change_which_rule_prices_it(
        self, app, db, seed_user, seed_periods,
    ):
        """Deletion says whether a row counts, never who owns its figure.

        Making it flip the rule would force ``amount_source_id`` to be rewritten
        on every delete and restore -- a stored value beside a second writer,
        which is the shape this arc removes.  102 of 330 transfer shadows were
        soft-deleted on the 2026-08-12 production clone: the arm is ordinary.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        txn.is_deleted = True
        db.session.flush()
        assert amount_rule(txn) is AmountRule.TEMPLATE
        assert _resolve(seed_user, txn) == _OLD_PRICE


class TestTheDeclarationDecides:
    """Finding **N-262**: the COLUMN says who owns a figure, and nothing else does.

    Until plan step X-au-c2 the OWN arm was inferred from ``is_override`` and
    from having left Projected -- neither of which
    ``ck_transactions_amount_ownership`` can see -- so four live doors could
    write a row the schema admits and the resolver refuses.  Each of the four is
    reached here on a DECLARED row (Credit's planted, no door since plan#3057)
    and shown to resolve through its relation
    rather than falling into OWN and raising.
    """

    @pytest.mark.parametrize("status", [
        StatusEnum.DONE, StatusEnum.RECEIVED, StatusEnum.CREDIT,
        StatusEnum.CANCELLED,
    ])
    def test_leaving_projected_does_not_take_a_declared_row_back(
        self, app, db, seed_user, seed_periods, status,
    ):
        """A declared row keeps its relation in every status a row can be in.

        Credit and Cancelled are the unsettled half and they are why this is a
        parametrize rather than a settled-only case (Credit an old row's alone
        since plan task plan#3057, planted): both leave Projected WITHOUT
        entering the settled band, so no freeze fires and no figure is written
        back.  Under the inference such a row took the OWN arm and
        ``_own_figure`` raised on its empty column -- and production carries 7
        Cancelled and 2 Credit template-linked rows against a grid route that
        loads every row in the window with no status predicate
        (``routes/grid/_items.py``'s ``load_grid_items``), so the first
        bucket to derive would have taken out the whole screen.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        status_id = ref_cache.status_id(status)
        if status is StatusEnum.CREDIT:
            # An OLD Credit row, the shape the 2 production rows have: no door
            # enters Credit since plan task plan#3057, so it is planted as the
            # deleted writer left it.
            plant_old_credit(txn)
        else:
            # Through the seam, and the two settling arms record a figure no
            # rule may answer: a resolver that read the settlement record
            # instead of the series would answer 999.99 here rather than the
            # old price.
            status_seam.apply_status_change(
                txn, status_id,
                settlement=settlement_if_settling(
                    txn, status_id, submitted=Decimal(_NOT_AN_ANSWER),
                ),
            )
        db.session.flush()
        assert amount_rule(txn) is AmountRule.TEMPLATE
        assert _resolve(seed_user, txn) == _OLD_PRICE

    def test_the_override_flag_does_not_take_a_declared_row_back(
        self, app, db, seed_user, seed_periods,
    ):
        """The flag carries four facts and pricing is not one of them.

        ``routes/transactions/mutations.py:295`` sets it for a pay-period MOVE
        with no re-price at all, and finding **N-238** (plan step X-au-h) is the
        split of the other three.  A row that was moved and not re-priced still
        has its definition's price, and a rule reading the flag would refuse it.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        txn.is_override = True
        db.session.flush()
        assert amount_rule(txn) is AmountRule.TEMPLATE
        assert _resolve(seed_user, txn) == _OLD_PRICE

    def test_a_bulk_flag_update_does_not_take_a_declared_row_back(
        self, app, db, seed_user, seed_periods,
    ):
        """The carry-forward shape: the flag set by SQL, past every ORM hook.

        ``carry_forward_service/_execute.py:157`` sets ``is_override`` in a bulk
        ``query.update``, which no validator and no session event can see.  It is
        written that way for the partial unique index rather than for pricing
        (the fourth fact finding **N-238** names), so a row it touched must price
        exactly as it did before.
        """
        template = _priced_template(seed_user)
        txn = _template_row(seed_periods[0], template)
        (
            db.session.query(Transaction)
            .filter(Transaction.id == txn.id)
            .update({"is_override": True}, synchronize_session="fetch")
        )
        db.session.flush()
        assert amount_rule(txn) is AmountRule.TEMPLATE
        assert _resolve(seed_user, txn) == _OLD_PRICE


class TestThePinsAreTheContractNow:
    """The guard that replaced ``priced_ids``, and the axis it protects.

    Deleting the membership set removed a refusal, and an adversarial review of
    this step's own build pointed out that its replacement control proved the
    SAFE direction -- a basis answers for a row it was not built over -- while
    the unsafe one had nothing asserting it.  The unsafe direction is not a
    miss, it is a silently different number: ``LoanPricing`` resolves a loan
    against ITS scenario's payment history, so a foreign basis answers a
    different ``monthly_payment`` and says nothing.

    ``scenario_id`` is a NOT NULL column on every row, so the check is total
    where the membership set was only ever as good as the caller's row list.
    """

    def test_a_row_from_another_scenario_is_REFUSED(
        self, app, db, seed_user, seed_periods,
    ):
        """The pins are checked, and the refusal names both scenarios.

        Asked of ``amounts_by_key`` with the row a set of one since plan step
        plan#4093 (ruling plan#4123: pricing one row is the amount model's
        own; a caller prices a set).  It asked the one-row resolver until
        then, and ``test_the_batch_refuses_the_same_way`` asked the batch
        that inherits the check; asked through the door the two were the
        same ask, so they are this one case.  The batch has no status gate
        above the resolve, so it is the surface a cross-scenario row reaches
        first on a page that loads every status.

        **The match names both ids** (task plan#4592): the row's scenario and
        the basis's, each where the sentence puts it.  It matched
        ``"prices scenario"`` until then, which held whichever ids the
        refusal printed or dropped.
        """
        txn = add_txn(
            db.session, seed_user, seed_periods[0], "Haircut", "35.00",
        )
        db.session.flush()
        own = seed_user["scenario"].id
        other = own + 1
        foreign = derived_amount_basis(seed_user["user"].id, other)

        with pytest.raises(
            AmountUnresolvable,
            match=rf"is in scenario {own} and this AmountBasis prices scenario {other}\.",
        ):
            priced_alone(amounts_by_key, txn, foreign)


class TestPricingReadsNoSTATUS:
    """Rules 2 and 4 answer whatever a row's status is, and that is the point.

    Plan step X-au-c2b's headline behaviour change, and an adversarial review of
    this package found it graded by NO case: every salary and loan fixture here is
    Projected, so planting ``if not is_projected(txn): return None`` at the top
    of either rule failed nothing.  The maps those rules used to index were
    built by the read-time REPAIR, which filters to Projected non-overridden
    rows -- so a Cancelled paycheck was refused for a reason that has nothing to
    do with what a paycheck is worth, and a Cancelled loan payment was refused
    as though its LOAN would not resolve, which is a different and alarming
    statement.

    Finding **N-262**'s rule one tier down: status says whether a row COUNTS,
    never what prices it.  ``routes/grid/page.py`` prices every loaded row with
    no status predicate, and ``test_which_rule_prices_a_row.py`` records that
    production carries 7
    Cancelled and 2 Credit template-linked rows, so the arm is reachable the day
    a cutover declares that bucket derived.
    """

    @pytest.mark.parametrize(
        "status_enum",
        [StatusEnum.CANCELLED, StatusEnum.CREDIT, StatusEnum.RECEIVED],
    )
    def test_a_paycheck_prices_the_same_whatever_its_status(
        self, app, db, seed_user, seed_periods, status_enum,
    ):
        """Rule 2 answers the live net for a row no repair would touch."""
        template, _profile = _salary_template(seed_user)
        projected = _template_row(
            seed_periods[0], template,
        )
        moved = _template_row(
            seed_periods[1], template,
        )
        moved.status_id = ref_cache.status_id(status_enum)
        db.session.flush()
        basis = _basis_for(seed_user)

        # Same template, two periods, so the figures are each period's own --
        # what is asserted is that BOTH answer rather than that they are equal.
        assert priced_alone(amounts_by_key, projected, basis) != Decimal(
            _NOT_AN_ANSWER,
        )
        assert priced_alone(amounts_by_key, moved, basis) != Decimal(
            _NOT_AN_ANSWER,
        )

    @pytest.mark.parametrize(
        "status_enum", [StatusEnum.CANCELLED, StatusEnum.CREDIT],
    )
    def test_a_loan_payment_prices_the_same_whatever_its_status(
        self, app, db, seed_user, seed_periods, status_enum,
    ):
        """Rule 4 resolves the loan for a transfer no balance is counting.

        The repair (``LoanPricing.live_cash``) answered ``None`` for a
        Cancelled or Credit shadow, which was correct -- there is no stored
        figure to supersede on a row nobody is counting -- while the RULE still
        priced it.  Those being different questions is the whole split, and it
        outlived the repair: plan step X-au-g-2c-2 deleted the producer, and
        what remains is that the row's BUDGET is its budget whatever its status
        (ruling E-21), while its CONTRIBUTION is ``$0.00``.  Both are asserted,
        because either alone would pass on a rule that had started reading
        status.

        **Asked of the TRANSFER and its checking-side LEG since plan step
        balance:X-bi-6-4d-2** (ruling **R-BAL167** class 1): the status is the
        transfer's, its price is ``_resolve_transfer_amount``'s and the leg's
        contribution is ``_contribution_of``'s, where all three were the
        checking-side shadow's.  No door moves a transfer to Credit -- the
        state machine's transfer workflow has no Credit edge -- so, as on the
        shadow, the status is written directly; the database holds it, since
        no CHECK constrains a transfer's status.

        **Both are asked of a set door since plan step plan#4093** (ruling
        plan#4123: pricing one row is the amount model's own; a caller prices
        a set): the price of ``amounts_by_key`` with the transfer a set of
        one, the contribution of ``contributions_by_key`` with the leg one.
        """
        xfer = _loan_payment(seed_user, derive=True)
        xfer.status_id = ref_cache.status_id(status_enum)
        db.session.flush()
        # The status RELATIONSHIP, not just the column: the leg's contribution
        # reads the transfer's ``status`` and the assignment above moves only
        # the id, so an unexpired row would answer the contribution of the
        # status it had.
        db.session.refresh(xfer)
        basis = _basis_for(seed_user)
        expense_leg, _income_leg = _legs_of(xfer)

        assert priced_alone(amounts_by_key, xfer, basis) == Decimal("1499.10")
        contributions = contributions_by_key([expense_leg], basis)
        assert contributions[expense_leg.cell_key] == Decimal("0")


#: Every producer that answers "what day is it" without being told.  Matched by
#: the CALLED name, so ``date.today()``, ``datetime.now(...)``,
#: ``dt.datetime.utcnow()`` and a bare ``display_today()`` all count however the
#: module spelled its import.
#:
#: **A CONVERTER is not a clock**, and an early draft of this set said otherwise:
#: ``utc_instant(row.created_at)`` normalises a STORED instant the caller
#: already has, so listing it made ``cash_ledger._events`` read as a clock
#: reader twice over.  The distinction is whether the call takes the moment as
#: an argument or invents it.
#:
#: **What this does NOT catch, enumerated rather than claimed away.**  It
#: matches the CALLED NAME in this package's own source, so four shapes pass:
#: an alias (``from app.utils.dates import display_today as d`` then ``d()``);
#: a bound reference (``_CLOCK = date.today`` then ``_CLOCK()``); a SQL clock
#: (``func.current_date()``, ``text("CURRENT_DATE")``); and -- the widest hole
#: -- a TRANSITIVE read, where a module here calls a helper that reads the
#: clock somewhere else.  An adversarial review demonstrated the last one:
#: adding a ``status_seam.day_is_in_the_future(due)`` branch to
#: ``_loan_installment`` left this green while pricing every future installment
#: with no escrow.
#:
#: Closing it would need a call graph, and a name-keyed call graph
#: OVER-connects -- it can establish "something reaches X", never "nothing
#: does", which is the direction this claim needs.  So the scope is stated
#: instead: **this grades the shapes this package writes today**, and it is the
#: reason the module docstrings say the package makes no clock CALL rather than
#: that it cannot read a clock.
_CLOCK_PRODUCERS = frozenset({
    "today", "now", "utcnow", "display_today",
})


def _clock_calls_in(root):
    """Return ``["<path>:<line>: <expression>", ...]`` for every clock call under it.

    An AST walk rather than a grep: a grep for ``date.today`` matches the word
    inside a docstring, and this package's docstrings discuss the clock read it
    no longer makes at length.  Only a ``Call`` node whose called NAME is a
    clock producer counts.

    Args:
        root: A :class:`pathlib.Path`, a module read alone or a directory walked.

    Returns:
        One human-readable location string per clock call found, in path order.
    """
    # Pylint: import-outside-toplevel -- the file-wide test convention.
    import ast  # pylint: disable=import-outside-toplevel

    found = []
    for path in [root] if root.is_file() else sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute):
                name = func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            else:
                continue
            if name in _CLOCK_PRODUCERS:
                found.append(f"{path}:{node.lineno}: {ast.unparse(node)}")
    return found


class TestTheAmountModelReadsNoClock:
    """No module of ``cash_ledger`` asks what day it is.

    **Ruling R-IJ's structural consequence** (plan step X-au-g-2b).  The amount
    model's whole job is *what is this row's amount*, and that is a question
    about the ROW: its rules read the row's own dates -- a definition's series
    ``as of`` the row's due date, a loan installment's P&I and escrow on the
    installment's own day.  A clock read inside it means some row is priced by
    when the page was opened rather than by what it is.

    ``_amount_basis.amount_basis`` held the last one, building the loan
    derivation as ``loan_pricing(scenario_id, date.today())`` -- finding
    **N-40**.  The salary half lost its own at plan step X-as.  With both gone
    the package makes NO clock call at all, and that is worth pinning as a
    property rather than leaving as a paragraph: it is the difference between a
    fact and a habit, and the next derivation added here is the one that would
    reintroduce it.

    Stated as an ABSENCE, so it needs TWO controls that the answer is not
    empty for the wrong reason -- a broken walker and a clock-free package
    return the same thing.  ``test_the_walker_can_see_a_clock_call`` shows the
    walker firing; ``test_the_scan_reaches_this_package`` shows it reading THIS
    directory, which the first cannot, since it reads one module outside it.

    The shapes this does not catch are enumerated on :data:`_CLOCK_PRODUCERS`,
    including the transitive one an adversarial review used to slip a wall-clock
    branch past it.
    """

    @staticmethod
    def _cash_ledger_dir():
        """Return the ``app/services/cash_ledger`` package directory."""
        # Pylint: import-outside-toplevel -- the file-wide test convention.
        import pathlib  # pylint: disable=import-outside-toplevel

        # Pylint: import-outside-toplevel -- the file-wide test convention.
        import app.services.cash_ledger as package  # pylint: disable=import-outside-toplevel

        return pathlib.Path(package.__file__).parent

    def test_the_walker_can_see_a_clock_call(self):
        """The walker finds a clock call where one is known to be.

        Without this the assertion below is satisfied by a walker that parses
        nothing: an empty list is what "no clock" and "measured nothing" both
        look like.  ``BalanceContext.build`` defaults a read pass's day to
        ``date.today()`` -- legitimately: it is the one place a pass takes its
        clock -- a stable positive, read as the module file alone.  *It was
        ``loan_payment_service``, which resolved the loan card's escrow at
        today, until plan step recurrence:R16-f deleted that module.*
        """
        # Pylint: import-outside-toplevel -- the file-wide test convention.
        import pathlib  # pylint: disable=import-outside-toplevel

        # Pylint: import-outside-toplevel -- the file-wide test convention.
        import app.services.balance_at._context as module  # pylint: disable=import-outside-toplevel

        found = _clock_calls_in(pathlib.Path(module.__file__))
        assert found, (
            "no clock call found in balance_at/_context.py, where a read "
            "pass's day defaults to date.today(): the walker measures nothing"
        )

    def test_the_scan_reaches_this_package(self):
        """The cash_ledger scan reads real files, and enough of them.

        The positive control above reads ``balance_at/_context.py`` -- one
        module OUTSIDE this package -- so it cannot tell whether the scan of
        THIS one read anything.  Without this, "no clock in the amount model" and
        "resolved a path with no ``.py`` in it" are the same empty list.
        """
        scanned = sorted(
            path.name for path in self._cash_ledger_dir().rglob("*.py")
        )
        assert "_amount_basis.py" in scanned and "_loan_installment.py" in scanned
        assert len(scanned) >= 12, (
            f"the scan found only {len(scanned)} module(s) in the amount "
            f"model, so its clock census covers almost nothing: {scanned}"
        )

    def test_no_module_of_the_amount_model_reads_a_clock(self):
        """``app/services/cash_ledger`` makes no clock call."""
        found = _clock_calls_in(self._cash_ledger_dir())
        assert found == [], (
            "the amount model read the clock; a row's amount is a question "
            "about the ROW, and its own dates are what price it (ruling "
            f"R-IJ): {found}"
        )
