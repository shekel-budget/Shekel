"""What each door refuses of a barred merchant: the create door, a batch holding one, the door
that states an answer, and money coming back from one.
"""

from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.statement_match import StatementMatch
from app.services import statement_match
from app.services.statement_match import (
    CreationBar,
    CreationBars,
    NewEnvelope,
    RuleAnswer,
    RuleSubmission,
    PurchaseCreation,
    Consent,
    ReviewedBatch,
    review_set,
    state_rules,
)
from app.services.statement_match import _create

from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_merchant,
    a_rule,
    a_scope,
    a_transaction,
    an_answers,
    an_import,
    the_merchant_id,
)

from ._helpers import CARD_MERCHANT, _a_card_payment, _a_swipe, the_bar


class TestTheDoorRefusesABarredLine:
    """The money half: what a crafted body or a stale page reaches."""

    def _creation(self, seed_user, line):
        """Return the submission a stale page would send for *line*."""
        return PurchaseCreation(
            line_id=line.id,
            new_envelope=NewEnvelope(
                name=CARD_MERCHANT,
                category_id=seed_user["categories"]["Groceries"].id,
            ),
        )

    def _record(self, seed_user, line):
        """Call the create door for *line*, with this pass's real bars."""
        return statement_match.create_purchase_from_line(
            self._creation(seed_user, line), a_scope(seed_user),
            _create.MintedEnvelopes.none_yet(), an_answers(seed_user),
            applied_by_rule=False,
        )

    def test_a_NEVER_line_is_refused_and_NOTHING_is_written(
        self, app, db, seed_user,
    ):
        """The refusal that would have stopped `$7,412.94`.

        The screen renders no control for this line at all, so the only way
        here is a stale page or a crafted body -- and that is precisely the
        path the last version of this rule left open, because the last version
        was a paragraph.
        """
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.flush()
        before = db.session.query(Transaction).count()

        with pytest.raises(ValidationError) as refusal:
            self._record(seed_user, line)

        assert "never a purchase" in str(refusal.value)
        assert "Nothing was changed" in str(refusal.value)
        assert db.session.query(TransactionEntry).count() == 0
        assert db.session.query(Transaction).count() == before
        assert db.session.query(StatementMatch).count() == 0

    def test_a_line_that_PAYS_AN_ACCOUNT_is_refused_at_the_door_too(
        self, app, db, seed_user,
    ):
        """The second bar reaches the door, not only the screen.

        A guard that lived only in the reader would be a rendered control
        removed and a route left open, which is the asymmetry every refusal in
        this package is written twice to avoid.
        """
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        db.session.flush()

        with pytest.raises(ValidationError) as refusal:
            self._record(seed_user, line)

        assert "payment to an account you hold" in str(refusal.value)
        assert db.session.query(TransactionEntry).count() == 0

    def test_an_ORDINARY_swipe_still_records_through_the_same_door(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL for both refusals above.

        Same door, same submission shape, and it succeeds -- because an
        ordinary swipe IS spending and ruling **R-FS**'s create arm is what
        this whole package exists to offer.  Without this case the two refusals
        above would pass just as well if the door refused everything.

        It is deliberately NOT *the same line once answered*: no answer lifts
        the second bar, which is the correction two adversarial reviews forced
        2026-08-24.
        """
        statement = an_import(seed_user)
        line = _a_swipe(seed_user, statement, amount="-25.00")
        db.session.flush()

        recorded = self._record(seed_user, line)

        assert recorded.amount == Decimal("25.00")
        assert recorded.envelope_created is True

    def test_the_refusal_fires_BEFORE_the_destination_is_resolved(
        self, app, db, seed_user,
    ):
        """The order of refusals, which is what the sentence depends on.

        A barred line has no legal destination, so answering it with "that
        envelope is not one this purchase can go into" would be a true sentence
        about the wrong problem -- the ordering ``_create`` already states for
        its new-envelope pair.  Submitted here with a destination that does not
        exist, so a door resolving first would say so.
        """
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.flush()

        with pytest.raises(ValidationError) as refusal:
            statement_match.create_purchase_from_line(
                PurchaseCreation(line_id=line.id, transaction_id=999_999),
                a_scope(seed_user),
                _create.MintedEnvelopes.none_yet(), an_answers(seed_user),
                applied_by_rule=False,
            )

        assert "never a purchase" in str(refusal.value)


class TestABarredItemCostsOnlyItself:
    """The ruled per-item isolation, applied to this refusal."""

    def test_the_rest_of_the_pass_still_lands(self, app, db, seed_user):
        """A refused item leaves nothing behind and the others still apply.

        The developer's own statement offers 215 acts in one press, so a
        refusal that took the pass down with it would cost every other decision
        made in it -- which is the failure ruling **R-FZ**'s savepoints exist
        for, measured here against the bar this step adds.
        """
        envelope = a_transaction(seed_user, name="Groceries", is_envelope=True)
        statement = an_import(seed_user)
        barred = _a_card_payment(seed_user, statement)
        ordinary = _a_swipe(seed_user, statement, sequence=1)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        outcome = statement_match.apply_reviewed(
            ReviewedBatch(skips=(), consent=Consent.TICKED, matches=(), incomes=(), creations=(
                PurchaseCreation(line_id=barred.id, new_envelope=NewEnvelope(
                    name=CARD_MERCHANT,
                    category_id=seed_user["categories"]["Groceries"].id,
                )),
                PurchaseCreation(
                    line_id=ordinary.id, transaction_id=envelope.id,
                ),
            )),
            a_scope(seed_user),
        )
        db.session.flush()

        assert len(outcome.refused) == 1
        assert outcome.refused[0].line_ids == (barred.id,)
        assert "never a purchase" in outcome.refused[0].reason
        assert outcome.recorded_count == 1
        assert [
            entry.description
            for entry in db.session.query(TransactionEntry).all()
        ] == ["Food Lion"]


class TestTheRuleDoorRefusesTheAnswerThatContradictsTheBar:
    """No answer opens the create arm, so no answer may claim to."""

    def _state(self, seed_user, answer, **fields):
        """Submit one rule statement for the card merchant."""
        return state_rules(
            (RuleSubmission(
                merchant_id=a_merchant(seed_user, CARD_MERCHANT).id,
                answer=answer, **fields,
            ),),
            owner_id=seed_user["user"].id,
            account_id=seed_user["account"].id,
        )

    def test_a_TEMPLATE_answer_is_refused(self, app, db, seed_user):
        """The answer that would name a recurring envelope.

        A merchant whose money paid an account the owner holds cannot be filed
        in a budget line at all, so a stored answer saying it goes in one would
        be an answer nothing could ever apply -- and it would say, in the
        owner's own words on their own screen, that Capital One goes in
        Groceries.
        """
        envelope = a_transaction(seed_user, name="Groceries", is_envelope=True)
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        outcome = self._state(
            seed_user, RuleAnswer.TEMPLATE, template_id=envelope.template_id,
        )

        assert outcome.stated == ()
        assert len(outcome.refused) == 1
        assert "payment to an account you hold" in outcome.refused[0]
        assert db.session.query(MerchantRule).count() == 0

    def test_a_NEW_ENVELOPE_answer_is_refused(self, app, db, seed_user):
        """The exact answer the developer had saved, and what it cost.

        ``Capital One Credit Card -> a new envelope`` is what booked
        `$7,412.94` into eight `$0.00`-budget envelopes.  While any answer
        lifted the bar, re-picking it restored the create arm AND the one-click
        sweep; two adversarial reviews measured that on 2026-08-24.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        outcome = self._state(
            seed_user, RuleAnswer.NEW_ENVELOPE,
            envelope_name=CARD_MERCHANT,
            category_id=seed_user["categories"]["Groceries"].id,
        )

        assert outcome.stated == ()
        assert len(outcome.refused) == 1
        assert db.session.query(MerchantRule).count() == 0

    def test_NEVER_is_the_ONLY_answer_such_a_merchant_takes(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL: the door refuses three answers and takes one.

        Ruling **R-GJ**: *no answer lifts it*, and *never a purchase* is the
        answer that fits.  Without this case a door that refused EVERY answer
        would satisfy the two above -- and such a merchant would have no
        legal answer at all, which is not what the ruling says.

        **The second arm used to assert ``ALWAYS_ASK`` was taken too**, and an
        adversarial review 2026-08-26 measured that wrong on its own terms.
        The exemption's only stated reason was *"never a purchase and the
        WITHDRAWAL are both still legal"*, and ruling R-GS deleted the
        withdrawal in this same step; *ask me every time* is not the same fact.
        A withdrawal left the merchant unanswered, while this stores a promise
        the app cannot keep -- such a line has no create control, so nothing
        ever asks -- and, worse, restating a stored *never* as *ask me every
        time* takes the merchant out of ``CreationBars.never`` and leaves only
        the bar :mod:`._bars` records as INTERIM.  On the developer's own data
        that is `Capital One Credit Card`, 9 lines and `-$7,412.94`, traded
        away by one select under a caption reading *an answer can always be
        changed*.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        stated = self._state(seed_user, RuleAnswer.NEVER)
        assert stated.refused == ()
        assert db.session.query(MerchantRule).one().never_a_purchase is True

        asked = self._state(seed_user, RuleAnswer.ALWAYS_ASK)

        assert len(asked.refused) == 1
        assert "Never a purchase" in asked.refused[0]
        # ...and the bar it would have traded away is STILL THERE, which is the
        # half that matters: a refusal that left the row rewritten would be no
        # refusal at all.
        assert db.session.query(MerchantRule).one().never_a_purchase is True

    def test_an_ORDINARY_merchant_may_still_be_given_an_envelope(
        self, app, db, seed_user,
    ):
        """The other firing control: the refusal is scoped to the flagged set.

        74 of the developer's 91 unexplained outflows are ordinary swipes, and
        answering for them is the whole of what the rule control is for.
        """
        envelope = a_transaction(seed_user, name="Groceries", is_envelope=True)
        statement = an_import(seed_user)
        _a_swipe(seed_user, statement)
        db.session.flush()

        outcome = state_rules(
            (RuleSubmission(
                merchant_id=a_merchant(seed_user, "Food Lion").id,
                answer=RuleAnswer.TEMPLATE,
                template_id=envelope.template_id,
            ),),
            owner_id=seed_user["user"].id,
            account_id=seed_user["account"].id,
        )

        assert outcome.refused == ()
        assert db.session.query(MerchantRule).count() == 1

    def test_a_STORED_answer_that_became_illegal_is_refused_not_ignored(
        self, app, db, seed_user,
    ):
        """A bank may start filing a merchant as an account payment LATER.

        The answer was legal when it was given.  Refusing a restatement is what
        makes the owner correct it; treating it as unchanged -- which is what
        ``_apply_one``'s own short-circuit would do if this fired after it --
        would leave an answer stored forever that nothing could ever apply.
        """
        envelope = a_transaction(seed_user, name="Groceries", is_envelope=True)
        statement = an_import(seed_user)
        a_rule(seed_user, CARD_MERCHANT, template_id=envelope.template_id)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        outcome = self._state(
            seed_user, RuleAnswer.TEMPLATE, template_id=envelope.template_id,
        )

        assert outcome.unchanged_count == 0
        assert len(outcome.refused) == 1
        assert "payment to an account you hold" in outcome.refused[0]


class TestACARDPAYMENTMerchantsCREDITIsBarredToo:
    """The bar reaches BOTH directions, and one arm of it had to.

    Plan step ``bank_import:X-gj-2b``, found by that step's own adversarial
    review.  That step routed a container-answered CREDIT into the purchase
    pipeline and bounded ruling **R-GJ**'s bar to outflows beside it, arguing
    that neither arm of the bar can be true of money arriving.  **That is true
    of ``NEVER`` and false of the other arm**:
    :attr:`CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD` says *your bank files this
    MERCHANT as a payment to an account you hold*, and a merchant does not stop
    being that one because a line runs the other way.

    **The exemption reached exactly one class and it is the dangerous one.**
    An inflow reaches the bar only where ``pipeline_for`` routed it to
    ``PURCHASE``, which for an inflow needs a CONTAINER answer -- and a
    merchant carrying one is by construction absent from ``CreationBars.never``.
    So the only bar it could lift was the card-payment one, on a merchant whose
    stored spending answer predates the bank filing it that way.
    ``_stating._reject_spending_answer`` refuses a NEW such answer and retracts
    no STORED one, and ``_stating`` records that the developer's own
    ``Capital One Credit Card -> a new envelope`` WAS one.

    **The rule is staged through the ORM because ``state_rules`` refuses it**,
    which is the point: this shape is HISTORICAL, not statable today.

    **All three surfaces, because the bar is stated in three places and they
    are graded separately** -- the derivation, the screen's parking, and the
    door's refusal.  Deleting the exemption at only one of them is what the
    step did in reverse.
    """

    def _a_claimed_card_merchant(self, db, seed_user):
        """Stage a card-payment merchant carrying a stored container answer."""
        envelope = a_transaction(
            seed_user, name="Capital One", amount="0.00", is_envelope=True,
        )
        statement = an_import(seed_user)
        # The OUTFLOW is what puts the merchant in ``account_payments``: that
        # set is keyed on the merchant over the account's whole history, with
        # no direction filter of its own.
        _a_card_payment(seed_user, statement)
        credit = _a_card_payment(seed_user, statement, amount="500.00",
                                 sequence=1)
        a_rule(seed_user, CARD_MERCHANT, template_id=envelope.template_id)
        db.session.flush()
        return credit

    def test_the_merchant_is_in_the_bars_whatever_the_line_does(
        self, app, db, seed_user,
    ):
        """The derivation, which never had a direction in it."""
        self._a_claimed_card_merchant(db, seed_user)

        bars = CreationBars.build(
            seed_user["user"].id, seed_user["account"].id,
        )

        assert the_bar(bars, the_merchant_id(seed_user, CARD_MERCHANT)) is (
            CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        )

    def test_the_SCREEN_parks_the_credit_rather_than_offering_it(
        self, app, db, seed_user,
    ):
        """The half that decides whether a RULE files it with no press.

        A line in ``creatable`` carrying a resolvable placement is filed by
        ``file_new_swipes`` under ruling **R-GH** with no owner action at all,
        so the screen's list IS the money control here.
        """
        credit = self._a_claimed_card_merchant(db, seed_user)

        offered = review_set(a_scope(seed_user))

        assert credit.id not in [
            item.line.line_id for item in offered.creatable
        ], (
            "a credit from a merchant the bank files as a card payment was "
            "offered for filing -- this is the shape ruling R-GJ measured "
            "$7,412.94 going through"
        )
        assert credit.id in [item.line.line_id for item in offered.parked]

    def test_the_DOOR_refuses_the_credit_and_writes_NOTHING(
        self, app, db, seed_user,
    ):
        """The stale-page half, because a refusal a browser walks around is not
        one."""
        credit = self._a_claimed_card_merchant(db, seed_user)
        before = db.session.query(TransactionEntry).count()

        with pytest.raises(ValidationError) as refusal:
            statement_match.create_purchase_from_line(
                PurchaseCreation(
                    line_id=credit.id,
                    new_envelope=NewEnvelope(
                        name=CARD_MERCHANT,
                        category_id=seed_user["categories"]["Groceries"].id,
                    ),
                ),
                a_scope(seed_user), _create.MintedEnvelopes.none_yet(),
                an_answers(seed_user), applied_by_rule=False,
            )

        assert "payment to an account you hold" in str(refusal.value)
        assert db.session.query(TransactionEntry).count() == before

    def test_an_ORDINARY_merchants_credit_is_STILL_offered(
        self, app, db, seed_user,
    ):
        """The control: the bar is the merchant's, not the direction's.

        Without this the three cases above would pass against a door that had
        gone back to refusing every inflow, which would silently un-build the
        refund act plan step ``bank_import:X-gj-2b-2`` exists for.
        """
        envelope = a_transaction(
            seed_user, name="Amazon", amount="0.00", is_envelope=True,
        )
        statement = an_import(seed_user)
        credit = a_bank_line(
            seed_user, statement, amount="28.29", merchant="Amazon",
            description="POINT OF SALE CREDIT L340 (Amazon)",
        )
        a_rule(seed_user, "Amazon", template_id=envelope.template_id)
        db.session.flush()

        offered = review_set(a_scope(seed_user))

        assert credit.id in [item.line.line_id for item in offered.creatable]
        # **Both barred lists, since plan step ``bank_import:X-gj-4c``.**  The
        # positive assertion above already carries this case -- the four lists
        # are disjoint -- but a negative naming ONE of two is a narrower claim
        # than it reads as, which is what a reader would take from it next
        # time.
        assert credit.id not in [item.line.line_id for item in offered.parked]
        assert credit.id not in [
            item.line.line_id for item in offered.add_shut
        ]
