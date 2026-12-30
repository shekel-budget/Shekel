"""The filing door's own edges: one refused item, another owner, an import with nothing to do, the
acts a rule may not perform, the receipt and its undo, and one placement for rule and sweep.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import entry_service, statement_match
from app.services.statement_match import (
    Consent,
    MatchSubmission,
    ReviewedLine,
    NewEnvelope,
    PurchaseCreation,
    ReviewedBatch,
    file_new_swipes,
    import_filed_acts,
)

from tests._empty import EMPTY_LIST
from tests._events import match_on, matches, unmatched
from tests._review_pass import a_scope, accepted_acts, as_shown
from tests._statement_rows import a_bank_line, a_rule, an_import, the_merchant_id

from ._helpers import MERCHANT, _groceries, _swipe, _file, _balance_on, _purchases_in, _story


class TestARefusedItemCostsOnlyItself:
    """The ruled per-item failure policy, under a rule's consent.

    **The savepoint is** :func:`~._batch.apply_reviewed`'s **and it is graded
    there**; what these hold is that a RULE-consented pass reaches it -- one
    item refused, the rest landed, the refusal reported rather than raised.
    The refusal used is a stale line id, which is what a concurrent removal
    between a pass's derivation and its write looks like and is the case
    ``_batch._run`` names for catching ``NotFoundError`` beside
    ``ValidationError``.
    """

    def test_one_refused_creation_does_not_cost_the_others(self, app, seed_user):
        """A refused item leaves nothing behind and the rest still land."""
        with app.app_context():
            envelope = _groceries(seed_user)
            statement = an_import(seed_user)
            line = _swipe(seed_user, statement, amount="-10.89")
            db.session.flush()

            outcome = statement_match.apply_reviewed(
                ReviewedBatch(
                    transfers=(),
                    skips=(),
                    consent=Consent.STANDING,
                    incomes=(),
                    matches=(),
                    creations=(
                        PurchaseCreation(
                            line_id=line.id, transaction_id=envelope.id,
                        ),
                        PurchaseCreation(
                            line_id=999_999, transaction_id=envelope.id,
                        ),
                    ),
                ),
                a_scope(seed_user),
            )
            db.session.flush()

            assert outcome.recorded_count == 1
            assert outcome.refused_count == 1
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("10.89"),
            ]
            # ...and the one that landed still says a RULE did it.
            (match,) = matches()
            assert match.filed_at_import is True


class TestTheDoorCannotReachAnotherOwner:
    """The IDOR controls, which no service test had until 2026-08-26.

    `_filing.py` CLAIMS that taking the account from the SCOPE is what stops
    one door's import being filed against another door's account.  A claim in a
    docstring with no control behind it is the shape this arc keeps finding, so
    both halves are asserted here: the write reaches nothing, and the READ that
    feeds the receipt shows nothing.
    """

    def test_a_foreign_import_id_files_nothing(self, app, seed_user, seed_second_user):
        """The scope's account is the ONE statement of whose lines are reached.

        The second owner's import carries a swipe whose merchant name the FIRST
        owner has a rule for -- a merchant is per-account, so it is a different
        row, and neither the line nor the rule may cross.  The first owner's
        own swipe files in the same pass, so a door that reached nothing at all
        would fail this.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            mine = an_import(seed_user)
            _swipe(seed_user, mine, amount="-10.89")
            theirs = an_import(seed_second_user)
            a_bank_line(
                seed_second_user, theirs, amount="-99.99",
                description=f"POINT OF SALE DEBIT L340 ({MERCHANT})",
                merchant=MERCHANT,
            )
            db.session.flush()

            # This owner's scope, the OTHER owner's import.
            across = file_new_swipes(a_scope(seed_user), theirs.id)
            db.session.flush()

            assert _story(across) == {
                "filed": 0, "withheld": [], "refused": [],
            }
            assert _purchases_in(envelope) == EMPTY_LIST

            # ...and the control that proves the door was not simply inert.
            mine_filed = _file(seed_user, mine)
            db.session.flush()

            assert mine_filed.filed_count == 1
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("10.89"),
            ]

    def test_the_receipt_shows_no_other_owners_act(self, app, seed_user, seed_second_user):
        """`import_filed_acts` narrows by OWNER and ACCOUNT, not by the flag.

        Both owners' rules file; each receipt holds its own act and only its
        own.  Asserting one side would pass on a reader that returned
        everything to everyone, which is why both are staged and both are
        checked.
        """
        with app.app_context():
            mine = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=mine.template_id)
            my_import = an_import(seed_user)
            _swipe(seed_user, my_import, amount="-10.89")
            db.session.flush()
            _file(seed_user, my_import)
            db.session.flush()

            receipt = import_filed_acts(
                seed_user["user"].id, seed_user["account"].id,
            )
            theirs = import_filed_acts(
                seed_second_user["user"].id,
                seed_second_user["account"].id,
            )

            assert [group.amount for group in receipt] == [Decimal("-10.89")]
            assert theirs == EMPTY_LIST
            # ...and asking for MY act while naming THEIR account answers
            # nothing rather than answering it.
            assert import_filed_acts(
                seed_second_user["user"].id, seed_user["account"].id,
            ) == EMPTY_LIST


class TestAnImportWithNothingToDoDerivesNothing:
    """The two EXACT short-circuits, and that they change no answer.

    Both were added when an adversarial review measured what the pass costs on
    the WRITE door -- 0.59-0.75 s and 202 queries on the developer's own
    account, growing with every act it accumulates.  What matters for
    correctness is that each is exact rather than a heuristic, so each is
    asserted against the state it claims to be equivalent to.
    """

    def test_an_account_with_no_container_rule_files_nothing(self, app, seed_user):
        """Only a template or new-envelope answer can place a line.

        The account here holds a *never a purchase* rule and an *ask me every
        time* one, so the short-circuit fires -- and the answer has to be the
        same one the whole derivation gives, which
        ``TestAnAnswerlessMerchantIsLeftForTheOwner`` in
        ``test_which_swipes_a_rule_files.py`` asserts for the same two answers
        on an account that DOES have a container rule beside them.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, always_ask=True)
            a_rule(seed_user, "Lowe's")
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-10.89")
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert filing.says_nothing is True
            assert _purchases_in(envelope) == EMPTY_LIST

    def test_an_import_that_recorded_no_fresh_line_files_nothing(self, app, seed_user):
        """A re-import records no line, so no rule can reach one.

        The import row here owns no line at all, which is what an overlapping
        re-export produces.  The rule EXISTS and reaches a line under a
        DIFFERENT import, so this cannot pass for want of an answer.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            earlier = an_import(seed_user)
            _swipe(seed_user, earlier, amount="-10.89")
            re_import = an_import(seed_user)
            db.session.flush()

            filing = _file(seed_user, re_import)
            db.session.flush()

            assert filing.says_nothing is True
            assert _purchases_in(envelope) == EMPTY_LIST


class TestARuleMayNotModifyAHandMadeRow:
    """The boundary R-GH draws, made unrepresentable rather than maintained."""

    def test_a_rule_consented_batch_carrying_a_match_is_unconstructible(self):
        """``ReviewedBatch.__post_init__``, at the value rather than the door.

        A standing rule is consent for CREATING a row from a new swipe.  Every
        act that modifies a row the owner made by hand reaches
        ``accept_match``, which hardcodes ``filed_at_import=False`` and says no
        import reaches it -- so the batch that would contradict that sentence
        cannot be built at all.
        """
        with pytest.raises(ValueError) as refused:
            ReviewedBatch(
                transfers=(),
                skips=(),
                consent=Consent.STANDING,
                incomes=(),
                matches=(MatchSubmission(
                    lines=frozenset({ReviewedLine(
                        line_id=1, happened_on=date(2024, 1, 5),
                    )}),
                    rows=frozenset({"transaction:1"}),
                ),),
                creations=(),
            )

        assert "R-GH" in str(refused.value)

    def test_a_ticked_batch_may_carry_matches(self):
        """The control that stops the guard above refusing everything.

        Without it, a ``__post_init__`` raising unconditionally would pass the
        case above and break every reviewed pass in the app.
        """
        batch = ReviewedBatch(
            transfers=(),
            skips=(),
            consent=Consent.TICKED,
            incomes=(),
            matches=(MatchSubmission(
                lines=frozenset({ReviewedLine(
                    line_id=1, happened_on=date(2024, 1, 5),
                )}),
                rows=frozenset({"transaction:1"}),
            ),),
            creations=(),
        )

        assert batch.item_count == 1
        assert batch.consent.filed_at_import is False

    def test_a_rule_consented_batch_of_creations_is_legal(self):
        """...and the arm the filing door actually builds is not refused."""
        batch = ReviewedBatch(
            transfers=(),
            skips=(),
            consent=Consent.STANDING,
            incomes=(),
            matches=(),
            creations=(PurchaseCreation(line_id=1, transaction_id=2),),
        )

        assert batch.item_count == 1
        assert batch.consent.filed_at_import is True


class TestTheReceiptCarriesTheUndo:
    """Ruling **R-GH**: every application is receipted, and undoable."""

    def test_the_receipt_lists_only_the_acts_a_rule_performed(self, app, seed_user):
        """The receipt is a READ over ``filed_at_import``, not a flash.

        A ticked creation sits beside a rule-filed one; only the second is on
        the receipt.  Asserting one act would pass on a reader that returned
        everything, which is why the ticked act is staged too.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            _swipe(seed_user, statement, amount="-10.89", posted_on=start)
            ticked_line = _swipe(
                seed_user, statement, amount="-12.23", merchant="Lowe's",
                posted_on=start + timedelta(days=1),
            )
            db.session.flush()

            statement_match.apply_reviewed(
                ReviewedBatch(
                    transfers=(),
                    skips=(),
                    consent=Consent.TICKED,
                    incomes=(),
                    matches=(),
                    creations=(PurchaseCreation(
                        line_id=ticked_line.id,
                        reviewed_line=as_shown(ticked_line),
                        new_envelope=NewEnvelope(
                            name="Home Improvement",
                            category_id=(
                                seed_user["categories"]["Groceries"].id
                            ),
                        ),
                    ),),
                ),
                a_scope(seed_user),
            )
            db.session.flush()
            _file(seed_user, statement)
            db.session.flush()

            receipt = import_filed_acts(
                seed_user["user"].id, seed_user["account"].id,
            )

            assert len(matches()) == 2
            assert len(receipt) == 1
            assert receipt[0].amount == Decimal("-10.89")
            assert receipt[0].filed_at_import is True

    def test_undoing_a_rule_filed_act_removes_the_purchase_it_created(self, app, seed_user):
        """R-GG's undo, reached from the receipt this step renders.

        A rule filed the purchase, so the owner never pressed anything to
        create it -- which is exactly why the receipt has to carry the inverse.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            _swipe(seed_user, statement, posted_on=day)
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            _file(seed_user, statement)
            db.session.flush()
            (act,) = accepted_acts(seed_user)
            released = statement_match.release_match(
                act.match_id, seed_user["user"].id, seed_user["account"].id,
            )
            db.session.flush()

            assert len(released.removed) == 1
            assert released.removed_cash == Decimal("-10.89")
            assert _purchases_in(envelope) == EMPTY_LIST
            assert _balance_on(seed_user, day + timedelta(days=2)) == before

    def test_one_he_changed_is_offered_to_its_line_and_never_filed_twice(self, seed_user):
        """Renamed and then undone, the $10.89 stays as his, and it is still one purchase.

        The page offers the two to each other again, so the rule, which still stands, has
        nothing to file for the line.
        """
        envelope = _groceries(seed_user)
        a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
        statement = an_import(seed_user)
        line = _swipe(
            seed_user, statement, posted_on=seed_user["bootstrap_period"].start_date,
        )
        db.session.flush()
        _file(seed_user, statement)
        (filed,) = _purchases_in(envelope)
        entry_service.update_entry(
            filed.ref, seed_user["user"].id, description="Bread and milk",
        )
        db.session.commit()

        unmatched(match_on(line.id))
        db.session.commit()

        (offer,) = statement_match.review_set(a_scope(seed_user)).proposals
        assert [one.line_id for one in offer.lines] == [line.id]
        assert [(row.kind, row.row_id) for row in offer.rows] == [
            (statement_match.RowKind.PURCHASE, filed.ref),
        ]
        again = _file(seed_user, statement)
        assert again.filed_count == 0, _story(again)
        assert [one.ref for one in _purchases_in(envelope)] == [filed.ref]


class TestTheRuleAndTheSweepAgreeAboutWhereMoneyGoes:
    """One derivation, two readers -- the property X-ge rests on."""

    def test_a_placement_names_a_creation_exactly_when_it_names_a_value(self, app, seed_user):
        """:meth:`Placement.creation_for` and :attr:`select_value` agree.

        The sweep control the owner presses and the rule that fires without one
        must aim at the same destination, or the app answers *where does this
        merchant's money go* two ways on the door that moves it.  Graded as a
        round trip over BOTH container kinds rather than case by case, because
        a fifth placement kind added to one side and not the other is the
        failure this pair invites.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            a_rule(
                seed_user, "Amazon", envelope_name="Amazon",
                category_id=seed_user["categories"]["Groceries"].id,
            )
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            _swipe(seed_user, statement, amount="-10.89", posted_on=start)
            _swipe(
                seed_user, statement, amount="-31.56", merchant="Amazon",
                posted_on=start + timedelta(days=1),
            )
            db.session.flush()

            review = statement_match.review_set(a_scope(seed_user))
            seen = set()
            for item in review.creatable:
                placement = item.placement
                if placement is None:
                    continue
                seen.add(placement.kind)
                creation = placement.creation_for(item.line.line_id)
                assert (creation is None) is (
                    placement.select_value is None
                ), placement.kind
                if creation is None:
                    continue
                assert creation.line_id == item.line.line_id
                if creation.transaction_id is not None:
                    assert placement.select_value == str(
                        creation.transaction_id,
                    )
                else:
                    assert placement.select_value == "new"
                    assert creation.new_envelope == placement.new_envelope

            assert len(seen) == 2, "both container kinds were exercised"

    def test_a_line_naming_no_merchant_keys_no_rule(self, app, seed_user):
        """The rule's key is a merchant ROW held to this account (**R-GR**).

        A line naming no merchant at all keys no rule, which is the direction a
        missing fact has to fail in -- and it is the ordinary shape rather than
        a crafted one: a source that names none records ``NULL``.  The rule
        EXISTS, which is what stops this passing for want of one.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="-10.89",
                description="POINT OF SALE DEBIT L340 FOOD LION",
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert the_merchant_id(seed_user, MERCHANT) is not None
            assert _story(filing) == {
                "filed": 0, "withheld": [], "refused": [],
            }
            assert _purchases_in(envelope) == EMPTY_LIST
