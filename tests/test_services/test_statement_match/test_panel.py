"""What each answer to a line would record, and which of his items it may be matched to.

Plan step ``bank_import:X-gj-1b``; rulings **bank_import:R-HP** and
**R-HX**.  These cases are about which act ADD performs for a line, whether a
line may be left out, and which of the account's rows it may be paired
against.  Where a line is drawn is ``test_page``'s subject.
"""

from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import (
    AddAct,
    AddTab,
    MatchCandidates,
    NewEnvelope,
    PlacementKind,
    review_set,
    rule_creating,
    rule_naming,
    RuleAnswer,
    RuleView,
    skip_line,
    state_rules,
)
from app.services.statement_match._placement import placements_for
from app.services.statement_match._verbs import SKIP_SHUT_PAYS_AN_ACCOUNT
from tests._empty import EMPTY_TUPLE
from tests._filed_lines import a_one_off_envelope, an_envelope, an_unexplained_outflow
from tests._ledger_rows import a_purchase, a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import (
    CARD_PAYMENT,
    a_bank_line,
    a_merchant,
    an_import,
    the_merchant_id,
)
from tests._test_helpers import a_later_period

from ._builders import the_accounts
from ._the_page import only_line, waiting


def _may_be(seed_user, line):
    """Return the items *line* may be matched to.

    Args:
        seed_user: The seeded user bundle.
        line: A bank line with no answer yet.

    Returns:
        The :class:`~app.services.statement_match.MatchCandidates` its list is
        drawn from.
    """
    scope = a_scope(seed_user)
    review = review_set(scope)
    return MatchCandidates.of(scope, review, review.card_subject(line.id).line)


class TestAddSaysWhichActItPerforms:
    """Ruling **R-HP** names ADD once and the app has more than one door under it.

    A purchase is filed into a container the owner picks between; an income
    row is filed against nothing (ruling **bank_import:R-GW**).  They take
    different submissions and offer different controls, so the line states
    which -- and no template asks a bank line's SIGN, which would be a second
    spelling of ``_recordable_inflows``' own partition.
    """

    def test_an_outflow_the_create_door_would_take_records_a_purchase(self, seed_user):
        """The ordinary swipe."""
        an_envelope(seed_user)
        an_unexplained_outflow(seed_user, merchant="Lowe's", amount="-35.72")
        db.session.commit()

        tab = only_line(seed_user).choices.adding.tab

        assert tab.act is AddAct.PURCHASE
        assert tab.records_a_purchase
        assert not tab.records_income

    def test_an_unmatched_deposit_records_income(self, seed_user):
        """Ruling **bank_import:R-GW**'s other direction."""
        an_envelope(seed_user)
        a_bank_line(
            seed_user, an_import(seed_user), amount="2573.42",
            posted_on=seed_user["bootstrap_period"].start_date,
            description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
        )
        db.session.commit()

        adding = only_line(seed_user).choices.adding

        assert adding.tab.act is AddAct.INCOME
        assert adding.tab.records_income
        assert not adding.tab.records_a_purchase
        # **Filed against NO container**, which is the whole difference.
        assert (adding.envelopes, adding.elsewhere) == (EMPTY_TUPLE, EMPTY_TUPLE)
        assert adding.tab.placement is None

    @pytest.mark.parametrize("act", tuple(AddAct))
    def test_the_predicates_partition_the_enum(self, act):
        """No act may be silently added.

        The template renders one arm each with no ``else``, so an act added
        without one would render NOTHING -- which is why the partition is
        graded here rather than trusted.
        """
        tab = AddTab(act=act, placement=None, income_category=None)
        assert [
            tab.records_a_purchase, tab.records_income, tab.credits_this_card,
            tab.redeems_cash_back, tab.takes_back_cash_back,
        ].count(True) == 1

    def test_a_line_ruling_r_gj_bars_has_nothing_to_add_it_as(self, seed_user):
        """A bar is not a shortage of envelopes.

        No answer lifts it (**R-GJ**), so ADD is not among its choices at all
        and the payment is under the other account's heading.
        """
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Capital One Credit Card", amount="-793.23",
            source_category=CARD_PAYMENT,
        )
        db.session.commit()

        [drawn] = waiting(seed_user).pays_another

        assert drawn.line.line_id == line.id
        assert drawn.choices.adding is None


class TestTheListOffersThePeriodAndTheSearchReachesFurther:
    """The developer's ruling of 2026-08-30, and the measurement behind it.

    The PERIOD is what a line's list opens on, so the payroll group a
    deposit is usually about needs no search.  The SEARCH is over every
    unexplained row on the account, because a bound that cannot be widened is
    the cap finding **N-374** refused -- and all 9 of the developer's 9 card
    payments had CC Payback rows (until step#1034) their own period did NOT hold.
    """

    def _a_deposit_and_two_rows(self, seed_user):
        """Stage a payroll deposit beside the two rows that explain it."""
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="2573.42",
            posted_on=seed_user["bootstrap_period"].start_date,
            description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
        )
        a_transaction(
            seed_user, name="Data Manager", amount="2473.38", income=True,
        )
        a_transaction(
            seed_user, name="Health Insurance Allowance", amount="100.00",
            income=True,
        )
        db.session.commit()
        return line

    def test_the_lines_own_period_holds_the_rows_that_explain_it(self, seed_user):
        """Finding **salary:N-391**'s own case, reachable in one click.

        Measured 2026-08-30 on the developer's own account: the 2026-03-26
        deposit of `$2,573.42` finds ``Health Insurance Allowance`` `$100.00`
        and ``Data Manager`` `$2,473.38` in its own period, a difference of
        `$0.04`.  *(Cited **N-239** until `balance:X-aw` retired that row and
        split its bank half off as **N-391**.)*
        """
        line = self._a_deposit_and_two_rows(seed_user)

        labels = {row.label for row in _may_be(seed_user, line).in_period}

        assert "Data Manager" in labels
        assert "Health Insurance Allowance" in labels

    def test_the_search_reaches_a_row_the_period_does_not_hold(self, seed_user):
        """The half that keeps a card payment groupable.

        A row budgeted in a LATER period is outside the line's own window and
        not among the first shown; the search finds it, because the alternative is
        the cap finding **N-374** refused -- *the row that explains a line may
        be number 51*.  Measured 2026-08-30 on the developer's own account:
        all 9 of his 9 card payments had CC Payback rows their own period did
        not hold.

        **The second bank line is what makes the case real rather than
        arranged**: the pass offers a PLANNED row only where a recorded line is
        within 14 days of its paycheck (``_reach.paychecks_in_reach``), so one
        no line is near is a candidate NOWHERE -- and a case that skipped
        the line could have been asserting against that bound instead of
        against this one.
        """
        deposit = self._a_deposit_and_two_rows(seed_user)
        later = a_later_period(seed_user)
        # **A figure NO tier can pair with the row**, deliberately: an
        # exact-amount line would be PROPOSED against it, and a proposal
        # withholds both its line and its row from the pass's unexplained
        # sets -- so the case would have graded an empty pool rather than
        # this bound.  Found by running it.
        a_bank_line(
            seed_user, an_import(seed_user), amount="-2490.65",
            posted_on=later.start_date, sequence_in_group=1,
            description="ACH DEBIT CAPITAL ONE MOBILE PMT",
        )
        a_transaction(
            seed_user, name="Rogue Equipment Payback", amount="1958.87",
            period=later,
        )
        db.session.commit()

        offered = _may_be(seed_user, deposit)

        assert "Rogue Equipment Payback" not in {
            row.label for row in offered.in_period
        }
        assert "Rogue Equipment Payback" in {
            row.label for row in offered.matching("Rogue")
        }

    def test_the_search_matches_a_figure_as_readily_as_a_name(self, seed_user):
        """An owner knows a row by its money as often as by its name."""
        offered = _may_be(seed_user, self._a_deposit_and_two_rows(seed_user))

        assert {row.label for row in offered.matching("2473.38")} == {
            "Data Manager",
        }

    def test_an_empty_search_matches_nothing(self, seed_user):
        """An empty search is not a search; the page shows the period."""
        offered = _may_be(seed_user, self._a_deposit_and_two_rows(seed_user))

        assert offered.matching("") == EMPTY_TUPLE
        assert offered.matching("   ") == EMPTY_TUPLE


class TestARuleNamesTheEnvelopeTheLineIsPutIn:
    """Plan step ``bank_import:X-gj-1b``: *Always do this for* a store.

    The rule is read back off the DESTINATION the same press submits, so the
    two can never name different budget lines -- and the mapping is TOTAL,
    which is what lets the control be offered for every purchase rather than
    withheld for some.
    """

    def test_a_template_generated_row_is_named_by_its_template(self, seed_user):
        """The identity across pay periods ruling **R-GA** says a rule needs."""
        envelope = an_envelope(seed_user)
        db.session.commit()
        scope = a_scope(seed_user)
        destination = next(
            one for one in scope.destinations
            if one.transaction_id == envelope.id
        )
        assert destination.template_id is not None, (
            "this case needs a templated destination or it grades nothing"
        )

        rule = rule_naming(7, destination.template_id)

        assert rule.answer is RuleAnswer.TEMPLATE
        assert rule.template_id == destination.template_id

    def test_a_one_offs_envelope_is_named_by_its_definition(self, seed_user):
        """Leaf 7b-3 of balance:X-bi-7b (ruling R-BAL24): TEMPLATE, naming the definition.

        An envelope the owner made at the grid carries a RULE-LESS definition
        (7b-1).  From 7b-1 to 7b-2 the offered rule stayed NEW-ENVELOPE by
        name and category, because a TEMPLATE answer naming a definition that
        generates nothing resolved UNRESOLVED in every other paycheck; 7b-3
        makes such an answer PLACE the definition's row where a paycheck
        holds none, so the definition is the identity a rule names -- for a
        placed row as for a generated one.  **Through the real scan**, so
        this fires if ``rule_naming`` reverts to the ``recurs`` key.
        """
        envelope = a_one_off_envelope(seed_user, name="Home Improvement")
        scope = a_scope(seed_user)
        destination = next(
            one for one in scope.destinations
            if one.transaction_id == envelope.id
        )
        assert destination.template_id is not None, (
            "this case needs a one-off's DEFINITION-linked row or it grades "
            "nothing"
        )
        assert destination.account_id == seed_user["account"].id

        rule = rule_naming(7, destination.template_id)

        assert rule.answer is RuleAnswer.TEMPLATE
        assert rule.template_id == destination.template_id
        assert rule.envelope_name is None

    def test_the_rule_resolves_back_to_the_row_it_was_read_from(self, seed_user):
        """The round trip, which is what makes the mapping exact.

        A rule that named a DIFFERENT row than the purchase it was stated
        beside would file the next statement's spending somewhere the owner
        never chose.  This states the rule from a row and resolves it again
        through the very producer the screen reads.  **On a PLACED envelope
        since leaf 7b-3 of balance:X-bi-7b** -- the shape the app writes --
        where it was a legacy link-less row: such a row has no definition
        for a rule to name, so the round trip does not hold for it and the
        family's cutover is what gives it one.  The legacy case is graded in
        ``test_rules.test_what_a_rule_places``, where a new-envelope answer
        records into such a row of its name
        (``test_a_legacy_link_less_envelope_of_that_name_here_is_recorded_into``).
        """
        envelope = a_one_off_envelope(seed_user, name="Amazon")
        a_merchant(seed_user, "Amazon")
        db.session.commit()
        merchant_id = the_merchant_id(seed_user, "Amazon")
        scope = a_scope(seed_user)
        destination = next(
            one for one in scope.destinations
            if one.transaction_id == envelope.id
        )

        state_rules(
            (rule_naming(merchant_id, destination.template_id),),
            seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        view = RuleView.build(the_accounts(seed_user))
        placement = placements_for(
            merchant_id, view, list(scope.destinations),
            accounts=the_accounts(seed_user),
        )

        assert placement.kind is PlacementKind.RECORD_IN
        assert placement.destination.transaction_id == envelope.id

    def test_the_new_envelope_arm_states_what_the_owner_typed(self):
        """The other half, for the arm where no row exists yet."""
        rule = rule_creating(7, NewEnvelope(name="Lowe's", category_id=3))

        assert rule.answer is RuleAnswer.NEW_ENVELOPE
        assert rule.envelope_name == "Lowe's"
        assert rule.category_id == 3


class TestALineMayBeLeftOutWhereTheDoorWouldLetIt:
    """Rulings **R-HW** and **R-JI**: *Leave it out of my records*.

    Every line has it but one that moved money to another account he holds, and
    the lines without it are exactly those the DOOR refuses: an answer drawn
    over a door that refuses it is ruling **R-GJ**'s `$7,412.94` shape.
    """

    def test_an_ordinary_unexplained_line_may_be(self, seed_user):
        """FIRING CONTROL: without it the case below would pass where nothing may."""
        an_envelope(seed_user)
        an_unexplained_outflow(seed_user, merchant="Kroger", amount="-41.18")
        db.session.commit()

        assert only_line(seed_user).choices.may_skip

    def test_a_payment_to_another_account_may_not_and_is_never_proposed(self, seed_user):
        """Rulings **R-JI** and **R-HQ**, on a line that would otherwise pair.

        An envelope holds a `$793.23` purchase named for the card, and a card
        payment of the same figure is on the same days.  The holding states
        come out BEFORE the proposer is given anything
        (:func:`~._undisposed.inbox_partition`), so nothing is suggested for
        it, and the door says why.
        """
        a_purchase(
            seed_user, an_envelope(seed_user), amount="793.23",
            description="Capital One Credit Card",
        )
        line = an_unexplained_outflow(
            seed_user, merchant="Capital One Credit Card", amount="-793.23",
            source_category=CARD_PAYMENT,
        )
        db.session.commit()
        review = review_set(a_scope(seed_user))
        # **The premise, asserted on the ROW and by its FIGURE.**  "Not
        # proposed" is trivially true when there is nothing to propose
        # against.
        assert any(
            row.cash_amount == Decimal("-793.23")
            for row in review.held_rows.unexplained
        ), "the purchase row the tier would have paired is not in the pass"

        [drawn] = waiting(seed_user).pays_another

        assert (drawn.line.line_id, drawn.suggested) == (line.id, None)
        assert not drawn.choices.may_skip
        assert drawn.choices.pays_another
        with pytest.raises(ValidationError) as caught:
            skip_line(
                line.id, seed_user["user"].id, seed_user["account"].id,
            )
        assert str(caught.value) == SKIP_SHUT_PAYS_AN_ACCOUNT
