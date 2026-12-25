"""What the screen shows in place of a create control, and where an answer that bars a line is
changed.
"""

from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.services import statement_match
from app.services.statement_match import (
    merchant_directory,
    CreationBar,
    RuleAnswer,
    Consent,
    ReviewedBatch,
    review_set,
)

from tests._events import payment_of
from tests.test_services.test_statement_match._builders import (
    a_bars,
    a_rule,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)

from ._helpers import CARD_MERCHANT, _a_card_payment, _a_swipe


class TestWhatTheScreenShowsInstead:
    """The parked card, and the arm ruling R-GJ leaves open."""

    def test_a_barred_line_is_PARKED_with_the_reason(
        self, app, db, seed_user,
    ):
        """Not hidden, and not a create row with its control removed.

        A line that vanished from the screen would read as disposed of while
        still counting toward the work outstanding, which is the clean-sweep
        shape ``ReviewBounds`` exists to prevent.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        review = review_set(a_scope(seed_user))

        assert review.creatable == ()
        assert len(review.parked) == 1
        parked = review.parked[0]
        assert parked.barred_by is CreationBar.NEVER_A_PURCHASE
        assert CARD_MERCHANT in parked.reason
        assert "never a purchase" in parked.reason

    def test_the_two_bars_say_DIFFERENT_things_about_who_decided(
        self, app, db, seed_user,
    ):
        """Why the sentence is derived per bar rather than written once.

        One is a decision the owner made and the other is an observation about
        what the money did.  Telling someone who answered *never* that their
        bank decided for them, or someone whose bank filed a transfer that they
        had once said something they never said, is the collapse the enum
        exists to prevent.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.commit()

        parked = review_set(a_scope(seed_user)).parked[0]

        assert parked.barred_by is CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        assert "payment to an account you hold" in parked.reason
        assert "You have said" not in parked.reason

    def test_a_barred_line_is_still_offered_to_the_HAND_MATCH_form(
        self, app, db, seed_user,
    ):
        """The arm ruling R-GJ leaves open, which is the whole remedy.

        A card payment meets the rows it covers by being ticked beside
        them and matched, with any difference NAMED (**R-FN**).  The one
        Capital One line handled that way on the developer's own data --
        `-$466.47` on 2026-06-17 -- was grouped with four ``CC Payback`` rows
        (until step#1034 deleted them)
        whose recorded figures summed to exactly `$466.47`, so that one needed no
        difference at all.  If the bar removed the line from ``unmatched`` as
        well, the whole arm would be unreachable.
        """
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        review = review_set(a_scope(seed_user))

        assert [row.line_id for row in review.unmatched] == [line.id]

    def test_the_group_match_arm_ACTUALLY_WORKS_on_a_barred_line(
        self, app, db, seed_user,
    ):
        """The remedy, PERFORMED rather than advertised.

        Every other case here stops at *the checkbox is rendered*.  Ruling
        **R-GJ** leaves exactly one arm open -- match the payment to the rows
        it repaid -- and the parked card, the refusal sentence and this
        module's own docstring all send the owner to it, so an arm graded only
        by its own advertisement is an arm nobody has shown works.  Named by an
        adversarial review 2026-08-24.

        The shape is the one measured on the developer's own data then: one card
        payment against several of the owner's rows whose figures sum to it
        exactly, so no difference is left to name.  The two rows are plain ones
        named for the CC Paybacks they stood for.
        """
        first = a_transaction(
            seed_user, name="CC Payback: Groceries", amount="500.00",
        )
        second = a_transaction(
            seed_user, name="CC Payback: Gas", amount="293.23",
        )
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()
        scope = a_scope(seed_user)

        outcome = statement_match.apply_reviewed(
            ReviewedBatch(
                transfers=(),
                skips=(),
                consent=Consent.TICKED,
                incomes=(),
                matches=(a_submission(
                    scope, lines=[line], transactions=[first, second],
                ),),
                creations=(),
            ),
            scope,
        )
        db.session.commit()

        assert not outcome.refused, [item.reason for item in outcome.refused]
        assert outcome.applied_count == 1
        # ...and the line is no longer anybody's question: not parked, not
        # answered-never, not creatable, not unmatched.  **All four, because
        # the pass has four places an unexplained line can be** since plan step
        # ``bank_import:X-gj-4c``: an enumeration that named three of them
        # would pass while the line sat in the fourth.
        after = review_set(a_scope(seed_user))
        assert after.parked == ()
        assert after.add_shut == ()
        assert after.creatable == ()
        assert [row.line_id for row in after.unmatched] == []
        # The bar refused a PURCHASE and never touched the match: both rows
        # took the bank's day.
        assert {
            payment_of(row).side.bank_day.day for row in (first, second)
        } == {line.posted_on}

    def test_the_rule_control_says_WHY_it_is_asking(
        self, app, db, seed_user,
    ):
        """The row where the bar is lifted has to be findable.

        An unanswered card-payment merchant has no create arm, and this control
        is the only door that gives it one back -- so a row that did not say
        which merchant the bank had flagged would leave the parked card naming
        an act with no target.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        _a_swipe(seed_user, statement, sequence=1)
        db.session.commit()

        rows = {
            row.summary.merchant: row
            for row in review_set(a_scope(seed_user)).merchants.merchants
        }

        assert rows[CARD_MERCHANT].summary.pays_an_account is True
        assert rows[CARD_MERCHANT].line_count == 1
        assert rows[CARD_MERCHANT].total == Decimal("-793.23")
        assert rows["Food Lion"].summary.pays_an_account is False

    def test_the_flag_is_carried_WHATEVER_the_owner_has_said(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL for *carried whatever they have already said*.

        Narrow the flag to ``merchant not in answered`` and the whole suite
        stayed green until this case: measured by two adversarial reviews
        2026-08-24.  It matters because the flag is what the row says INSTEAD
        of offering the two answers the door refuses -- an owner who stated
        *never a purchase* is entitled to see why that was the only answer that
        fit, and one whose stored answer predates the bank filing this merchant
        as an account payment is entitled to see why their Save is now being
        refused.

        **Read off the MERCHANTS surface** (plan step ``bank_import:X-gk``,
        ruling **bank_import:R-IC**), and the surface is the case rather than a
        detour: this merchant HAS been answered for, so its row is where
        answers are changed -- and the flag has to survive the move, because
        that surface is the only one offering this owner the two options the
        door refuses.

        *It read the REGISTER from plan step ``bank_import:X-gf-2`` until
        ``bank_import:X-gi-3`` deleted it; the row is the same
        :class:`MerchantSummary` either way, which is why the assertions are
        unchanged.*
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        row = {
            entry.summary.merchant: entry.summary
            for entry in merchant_directory(
                seed_user["user"].id, seed_user["account"].id, {},
            ).entries
        }[CARD_MERCHANT]

        assert row.rule.answer is RuleAnswer.NEVER
        assert row.pays_an_account is True


class TestWhereABarredLineSAnswerIsCHANGED:
    """Plan step ``bank_import:X-gf-3a``: the door a barred line does not name.

    Since ruling **bank_import:R-GX** an ANSWERED merchant leaves the review
    screen's own control for the register, so a line parked by an answer the
    owner has come to disagree with had nowhere on that page to say so.  The
    fix is not a link, it is the QUESTION of whether a link would help -- and
    on the developer's own data 2026-08-27 it would not, on any of them: all
    nine parked lines name ``Capital One Credit Card``, which carries BOTH
    bars, and :func:`~._stating.state_rules` refuses every answer but *never a
    purchase* for such a merchant.  A link rendered unconditionally would have
    been the chooser-that-cannot-succeed shape on every line it appeared
    beside.
    """

    def test_an_answer_the_owner_could_CHANGE_names_where_to_change_it(
        self, app, db, seed_user,
    ):
        """An ordinary swipe merchant answered *never a purchase*.

        Nothing but the owner's own answer parks this line, so a different
        answer would open the create door -- and the register is the only
        surface that still offers them one.
        """
        statement = an_import(seed_user)
        _a_swipe(seed_user, statement)
        a_rule(seed_user, "Food Lion")
        db.session.commit()

        # **Off ``add_shut`` and not ``parked`` since plan step
        # ``bank_import:X-gj-4c``** (ruling **bank_import:R-JH**): a line
        # barred ONLY by the owner's own answer is inbox work, so the pass
        # files it in the list the inbox draws from.  What this case grades is
        # unchanged -- the value, its two bars and its door.
        barred = review_set(a_scope(seed_user)).add_shut[0]

        assert barred.barred_by is CreationBar.NEVER_A_PURCHASE
        assert barred.also_pays_an_account is False
        assert barred.answer_door == "Change what you have said about Food Lion"

    def test_an_answer_that_would_change_NOTHING_names_no_door(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL, and the case that is 9 of the developer's 9.

        Both bars hold.  The owner's answer is asked first and is what the
        sentence leads with, but unsaying it opens nothing: no answer lifts a
        source's filing, so sending them to restate it would be a chooser whose
        submission can never succeed.

        Delete the ``also_pays_an_account`` guard in
        :attr:`~._bars.BarredLine.answer_door` and only this case falls.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        parked = review_set(a_scope(seed_user)).parked[0]

        assert parked.barred_by is CreationBar.NEVER_A_PURCHASE
        assert parked.also_pays_an_account is True
        assert parked.answer_door is None

    def test_a_bar_the_owner_never_STATED_names_no_door_either(
        self, app, db, seed_user,
    ):
        """There is no answer to change: they never gave one.

        Distinct from the case above rather than a repeat of it -- that one has
        a stored answer the register would show, this one has none at all, and
        collapsing them would make the guard pass for the wrong reason.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.commit()

        parked = review_set(a_scope(seed_user)).parked[0]

        assert parked.barred_by is CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        assert parked.answer_door is None

    def test_the_reason_says_the_SECOND_bar_where_it_also_holds(
        self, app, db, seed_user,
    ):
        """The sentence stops implying that unsaying the answer would help.

        ``bar_for`` asks the owner's own answer first, which is right and is
        not what was wrong: what was wrong is that *you have said this is never
        a purchase* implies unsaying it would open the door, and for 9 of the
        developer's 9 parked lines it would not.  Both clauses, and the owner's
        own decision still leads.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        reason = review_set(a_scope(seed_user)).parked[0].reason

        assert reason.index("You have said") < reason.index("Your bank also")
        assert "which no answer lifts" in reason

    def test_a_bar_the_owner_ALONE_states_says_only_that(
        self, app, db, seed_user,
    ):
        """...and the clause is not printed where it would be false.

        Without this the composed sentence would tell an owner who answered
        *never* about an ordinary swipe merchant that their bank files it as an
        account payment, which it does not.
        """
        statement = an_import(seed_user)
        _a_swipe(seed_user, statement)
        a_rule(seed_user, "Food Lion")
        db.session.commit()

        # ``add_shut`` for the reason the case three above states.
        reason = review_set(a_scope(seed_user)).add_shut[0].reason

        assert "You have said" in reason
        assert "Your bank also" not in reason

    def test_the_DOOR_says_what_the_screen_says_about_both_bars(
        self, app, db, seed_user,
    ):
        """One wording, two registers -- extended to the second clause.

        A screen saying *no answer would open this* over a door saying only
        *you said never* is the drift this module's shared sentence exists to
        prevent: the owner would restate the answer, be refused, and have no
        way to tell which of the two surfaces was wrong.
        """
        statement = an_import(seed_user)
        line = _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.commit()

        with pytest.raises(ValidationError) as caught:
            statement_match._bars.reject_barred_line(  # pylint: disable=protected-access
                line, a_bars(seed_user),
            )

        assert "which no answer lifts" in str(caught.value)
        assert "Nothing was changed" in str(caught.value)
