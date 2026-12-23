"""A merchant's credit is its rule's inverse: filed into the same container with the opposite sign,
counted apart on the receipt; and a line the matcher proposes against keeps its tick.
"""

from datetime import timedelta
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services.statement_match import review_set

from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase,
    a_rule,
    a_scope,
    an_import,
)

from ._helpers import MERCHANT, _groceries, _swipe, _file, _balance_on, _purchases_in, _story


class TestAnActThatWouldTouchAHandMadeRowKeepsItsTick:
    """Ruling **R-GH**'s protective half, which this door must not cross."""

    def test_a_line_the_matcher_PROPOSES_against_is_never_filed(
        self, app, db, seed_user,
    ):
        """The double-count guard, and the whole reason R-GH splits by class.

        The app already holds a `$130.11` Sams purchase; the bank's `$130.11`
        line is that same movement, so the matcher proposes it and the act that
        would settle it is a MODIFICATION needing a tick.  A rule that filed it
        anyway would record the swipe twice -- which is the `$356.61`-for-one-
        `$178.29`-movement shape finding **N-335** measures.

        The `$10.89` line beside it has no counterpart and IS filed, so this
        case cannot pass because the door did nothing.

        **The hand purchase is SETTLED, and that is what makes the proposal
        name the PURCHASE rather than its envelope.**  It is also the shape the
        developer's own books are in -- measured on his 2026-08-13 Groceries
        row, three hand purchases all carrying a settle day, all three proposed
        against their own lines.  Left unsettled, the envelope is priced at the
        reservation those purchases make and the bank's line matches the
        ENVELOPE whole, which is the collision
        ``test_a_destination_this_statement_explains_WHOLE_is_withheld`` covers
        in ``test_a_search_left_unfinished.py``.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            start = seed_user["bootstrap_period"].start_date
            a_purchase(
                seed_user, envelope, amount="130.11", description="Sams",
                purchased_on=start, settled_on=start,
                settle_day_basis=SettledDayBasisEnum.ENTERED,
            )
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-130.11", posted_on=start)
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start + timedelta(days=1), sequence_in_group=1,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            # The `$130.11` swipe stayed ONE purchase, not two.
            assert sorted(p.amount for p in _purchases_in(envelope)) == [
                Decimal("10.89"), Decimal("130.11"),
            ]

    def test_a_CREDIT_and_a_SWIPE_from_ONE_merchant_file_with_opposite_signs(
        self, app, db, seed_user,
    ):
        """One rule, one pass, both directions -- and the signs are mirrors.

        **This case asserted that an inflow NEVER becomes a purchase until plan
        step ``bank_import:X-gj-2b-2``**, which was true only while
        ``ck_transaction_entries_positive_amount`` forbade a negative one.  A
        credit from a merchant whose rule names a SPENDING container is that
        rule's INVERSE -- a refund back into the same container (ruling
        **R-HT(a)**) -- so the same answer now places both directions.

        **The strongest form of the sign property available**, because both
        lines take the identical path: same merchant, same rule, same
        container, same door, same pass.  Nothing but the bank's own sign
        differs, so a sign branch anywhere in that path would show up as an
        asymmetry here.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            # **Both dated AFTER the account's opening assertion**, which is
            # load-bearing for the balance assertion below.  A movement dated
            # on the day a balance was asserted for is already inside it, so
            # the posted self-heal corrects it back out -- for a refund and a
            # swipe alike.  A first draft put the credit on the period's start
            # date and measured the refund's `$42.00` vanishing, which is the
            # ASSERTION doing its job rather than a sign defect.
            start_day = seed_user["bootstrap_period"].start_date
            _swipe(
                seed_user, statement, amount="42.00",
                posted_on=start_day + timedelta(days=1),
            )
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start_day + timedelta(days=2),
            )
            db.session.flush()
            before = _balance_on(seed_user, start_day + timedelta(days=5))

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 2, "withheld": [], "refused": [],
            }
            # The refund is NEGATIVE and the swipe is POSITIVE -- the bank's
            # own signs, inverted once by the one expression that converts a
            # line into a purchase.
            assert sorted(p.amount for p in _purchases_in(envelope)) == [
                Decimal("-42.00"), Decimal("10.89"),
            ]
            # THE MONEY nets the way the statement does: `$42.00` back in,
            # `$10.89` out.
            assert _balance_on(seed_user, start_day + timedelta(days=5)) == (
                before + Decimal("42.00") - Decimal("10.89")
            )

    def test_the_receipt_counts_the_two_directions_SEPARATELY(
        self, app, db, seed_user,
    ):
        """One count said *recorded as a purchase your records did not have*.

        Plan step ``bank_import:X-gj-2b-3``.  ``BatchOutcome.recorded_count``
        carried both directions, and the receipt's caption for it names an act
        the bank did not perform on a refund -- *dated the day your bank took
        it*, over money it gave back.  That is exactly the defect
        ``deposited_count`` was split out of the same field for, one direction
        later.

        The same two lines as the case above, so the pass is identical and only
        the counting is under test.  **Asserts the SUM as well as the split**:
        ``ImportFiling.filed_count`` names its members, so a split it was not
        told about silently under-reports -- which is how the deposit half
        arrived, and this is the second time.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            start_day = seed_user["bootstrap_period"].start_date
            _swipe(
                seed_user, statement, amount="42.00",
                posted_on=start_day + timedelta(days=1),
            )
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start_day + timedelta(days=2),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            outcome = filing.outcome
            assert (outcome.recorded_count, outcome.refunded_count) == (1, 1), (
                "the swipe is a charge and the credit is a refund; one count "
                "for both is a caption false of half its members"
            )
            assert outcome.deposited_count == 0, (
                "a merchant credit a rule files into a container is a "
                "PURCHASE, not income -- the control that keeps the split "
                "above from being satisfied by routing everything to deposits"
            )
            # The sum every consumer of this receipt reads.
            assert filing.filed_count == 2
            assert outcome.moved_nothing is False

    def test_a_pass_that_files_ONLY_a_refund_still_reports_it(
        self, app, db, seed_user,
    ):
        """The firing control for the sum, and for *"Nothing moved."*

        With ``filed_count`` and ``moved_nothing`` naming their members, a pass
        whose ONLY act is a refund is the arrangement that catches a member
        they were not told about -- and both would be wrong in the direction
        that reports NOTHING over money that moved.  The case above cannot see
        it: its charge keeps both properties true whatever the refund does.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            start_day = seed_user["bootstrap_period"].start_date
            _swipe(
                seed_user, statement, amount="42.00",
                posted_on=start_day + timedelta(days=1),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert filing.outcome.recorded_count == 0
            assert filing.outcome.refunded_count == 1
            assert filing.filed_count == 1, (
                "a pass that filed only refunds reported filing NOTHING"
            )
            assert filing.outcome.moved_nothing is False, (
                "the receipt said 'Nothing moved.' over a purchase it created"
            )
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("-42.00"),
            ]


class TestAMerchantCreditIsFILEDWhicheverSpendingAnswerItHas:
    """Ruling **R-HT(a)** and **R-II**: a credit is the merchant rule's INVERSE.

    A merchant credit from a merchant whose SPENDING the owner has placed is a
    REFUND -- a NEGATIVE purchase back into that same container -- rather than
    income.  Plan step ``bank_import:X-gj-2b-2`` is what files it; until then
    this class asserted the same two arms REPORTING and filing nothing.

    **Both container answers, because only one of them was ever graded**
    (mutation review 2026-08-31).  The refund arm fires for
    ``rule.answer in (TEMPLATE, NEW_ENVELOPE)`` and every case staged a
    TEMPLATE -- so a mutation giving NEW_ENVELOPE an income arm survived 959
    tests and auto-filed a credit as income, which is exactly the misfiling
    ruling **R-HX** refused.  **The stakes rose with this step**: that arm now
    MOVES MONEY where it previously only chose a sentence.

    **The untested arm was the developer's own biggest case.**  Measured on a
    clone 2026-08-31: his `Amazon` rule is a NEW ENVELOPE answer and his
    `Walmart` rule is a TEMPLATE one, so of the merchant credits in his inbox
    the largest -- `$28.29`, and `$86.67` across the whole span -- takes the
    arm nothing exercised.
    """

    def _credit(self, seed_user, statement, merchant, *, posted_on=None):
        """Stage one recorded CREDIT from *merchant*."""
        return a_bank_line(
            seed_user, statement, amount="42.00", merchant=merchant,
            description=f"POINT OF SALE CREDIT L340 ({merchant})",
            posted_on=posted_on or (
                seed_user["bootstrap_period"].start_date + timedelta(days=3)
            ),
        )

    def test_a_NEW_ENVELOPE_answer_files_the_refund_into_the_minted_envelope(
        self, app, db, seed_user,
    ):
        """The arm the developer's Amazon rule takes -- and the money moves.

        Asserts the SIGN and the BALANCE, not merely that something was filed:
        a refund booked as a POSITIVE purchase would still report
        ``filed == 1`` while taking money the bank had just given back.
        """
        with app.app_context():
            a_rule(
                seed_user, "Amazon", envelope_name="Amazon",
                category_id=seed_user["categories"]["Groceries"].id,
            )
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            self._credit(seed_user, statement, "Amazon", posted_on=day)
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            minted = (
                db.session.query(Transaction)
                .filter(Transaction.name == "Amazon")
                .one()
            )
            assert [p.amount for p in _purchases_in(minted)] == [
                Decimal("-42.00"),
            ]
            # THE MONEY: the bank gave it back, so the balance RISES by exactly
            # what the line says -- the opposite direction to a swipe, through
            # the same door and with no sign branch anywhere in it.
            assert _balance_on(seed_user, day + timedelta(days=2)) == (
                before + Decimal("42.00")
            )

    def test_a_TEMPLATE_answer_files_it_the_same_way(
        self, app, db, seed_user,
    ):
        """The arm his Walmart rule takes, so the pair covers both containers.

        Stated as its own case rather than a parametrize, because the two
        answers are stored in DIFFERENT columns and a shared fixture that got
        the column wrong would stage one shape twice.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, "Walmart", template_id=envelope.template_id)
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            self._credit(seed_user, statement, "Walmart", posted_on=day)
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("-42.00"),
            ]
            assert _balance_on(seed_user, day + timedelta(days=2)) == (
                before + Decimal("42.00")
            )

    def test_an_UNCLAIMED_deposit_is_still_not_a_purchase(
        self, app, db, seed_user,
    ):
        """The other side of the partition, asserted beside it.

        **This is the case that keeps the refund arm honest.**  What makes a
        credit a refund is the owner's own SPENDING answer for that merchant;
        a deposit from a merchant they have said nothing about is not one, and
        filing it against a budget line would be the guess ruling **R-HX**
        refused.

        **It asserts which LIST the screen puts the line in, and a first
        version asserting only that nothing was filed graded NOTHING** --
        adversarial review 2026-09-01 drove a dispatcher mutated to route every
        inflow into the purchase pipeline and all three cases in this class
        survived it.  They had to: an unclaimed deposit resolves to no
        container either way, so the auto-filing door writes nothing under the
        mutant exactly as it does under the rule, and ``filed == 0`` is true of
        both.  What the two states DISAGREE about is where the line is offered
        -- :attr:`~._reads.ReviewSet.recordable_inflows` under the rule and
        :attr:`~._reads.ReviewSet.creatable` under the mutant -- so that is
        what this asks.
        """
        with app.app_context():
            _groceries(seed_user)
            statement = an_import(seed_user)
            line = self._credit(seed_user, statement, "Some Employer")
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing)["filed"] == 0
            assert db.session.query(TransactionEntry).count() == 0

            offered = review_set(a_scope(seed_user))
            assert [
                item.line.line_id for item in offered.recordable_inflows
            ] == [line.id], (
                "an unclaimed deposit belongs to the INCOME door -- routing "
                "it to the purchase pipeline is what R-HX refused"
            )
            assert line.id not in [
                item.line.line_id for item in offered.creatable
            ]
