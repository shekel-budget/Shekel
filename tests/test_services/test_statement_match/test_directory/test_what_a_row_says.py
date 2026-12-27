"""What one row of the directory says: the merchants no other surface shows, the phrase each
standing answer reads as, and the activity beside it.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum
from app.models.category import Category
from app.services.statement_match import RuleAnswer, review_set
from app.services.statement_match._directory import (
    NOT_SAID,
    MerchantActivity,
    merchant_activity,
    says_of,
)
from app.services.statement_match._bars import CreationBars
from app.services.statement_match._rules import RuleView
from app.services.statement_match._section import merchant_summary
from app.utils.dates import display_today

from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_merchant,
    a_rule,
    a_scope,
    a_sighting,
    a_transaction,
    an_import,
    an_unexplained_outflow,
    filed_by,
    the_merchant_id,
    the_accounts,
)

from ._helpers import _directory, _named, _says


class TestTheMerchantsNoOtherSurfaceShows:
    """The defect X-gk closes: a merchant with no answer AND no waiting line.

    **This is the union of the partial surfaces, measured.**  The inbox
    asks about a merchant only while this pass has an unexplained outflow for
    it AND nobody has answered (:class:`~._section.MerchantSection`); the
    register showed only the answered; the receipt offers only what a pass just
    filed.  A merchant that is unanswered and whose lines are all explained is
    on NONE of them.

    *The REGISTER went at plan step ``bank_import:X-gi-2`` (the screen) and
    ``X-gi-3`` (its model, ``answered_merchants``), so its case here went with
    it: an absence cannot be asserted of a surface that does not exist.  Two
    partial surfaces are left and this page is still the union.*
    """

    @pytest.fixture()
    def _a_merchant_off_every_surface(self, db, seed_user):
        """Stage a merchant with no answer and no unexplained line.

        Returns:
            Its name.
        """
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="-31.00", merchant="Audible",
        )
        # EXPLAINED, so the review pass has nothing to ask about: a create
        # arm exists only for a line no match claims.
        envelope = a_transaction(
            seed_user, name="Subscriptions", amount="100.00",
            is_envelope=True,
        )
        filed_by(seed_user, line, envelope, by_rule=False)
        db.session.commit()
        return "Audible"

    def test_the_QUEUE_does_not_ask_about_it(
        self, app, db, seed_user, _a_merchant_off_every_surface,
    ):
        """Surface one of two: the inbox asks nothing.

        **PAIRED with a merchant the queue DOES ask about**, without which the
        assertion passes on an empty set -- i.e. on a queue that asks about
        nothing at all, which is a different fact and the one this class must
        not rest on.  Found by adversarial test-quality review 2026-08-31.
        """
        with app.app_context():
            an_unexplained_outflow(seed_user, merchant="Bloom Pediatric Pa")
            db.session.commit()

            asked_about = {
                waiting.summary.merchant
                for waiting in review_set(a_scope(seed_user)).merchants.merchants
            }

            assert "Bloom Pediatric Pa" in asked_about, (
                "the queue asks about nothing, so this proves nothing"
            )
            assert _a_merchant_off_every_surface not in asked_about

    def test_the_DIRECTORY_shows_it_and_says_nothing_was_said(
        self, app, db, seed_user, _a_merchant_off_every_surface,
    ):
        """The whole point of the page: it is here, and it is askable."""
        with app.app_context():
            directory = _directory(seed_user)

            assert _a_merchant_off_every_surface in _named(directory)
            assert _says(
                directory, _a_merchant_off_every_surface,
            ) == NOT_SAID


class TestWhatARowSays:
    """The phrase a closed row prints, over every answer and their absence.

    **TOTAL by construction**: every member of
    :class:`~._rules.RuleAnswer` has a case here and so does the absence of a
    rule, so an answer added without a phrase fails rather than rendering
    an empty cell.
    """

    def test_every_answer_and_the_absence_has_a_phrase(self):
        """The totality control, over the enum itself.

        **It reads the ENUM rather than a list written here**, which is what
        makes it fire: a case listing the members by hand would go on passing
        when another was added, which is the one failure this class exists to
        catch.

        **It is a NECESSARY and not a sufficient control, and 2026-08-31
        measured the difference.**  Adding a member to the literal set below
        satisfies it whether or not the case beside it is written, so this
        guard says *somebody looked*, never *the arm is graded*.  Ruling
        **R-HT(a)**'s member was added here and its case was not, and a
        mutation making every income row read *-- archived* survived.  Both
        cases exist now; the guard is what makes their ABSENCE loud next time.

        **It fired on 2026-08-31** for ruling **R-HT(a)**'s
        ``INCOME_CATEGORY``, and what it caught was real: ``says_of`` ended on
        a bare ``return "Ask me every time"``, so the merchants page would have
        described a stored INCOME rule -- one filing money correctly -- as the
        answer the owner did not give.  That arm is named now and the
        fall-through is a raise.
        """
        assert {member.name for member in RuleAnswer} == {
            "TEMPLATE", "NEW_ENVELOPE", "INCOME_CATEGORY", "CARD_ITEM",
            "NEVER", "ALWAYS_ASK",
        }, (
            "RuleAnswer gained or lost a member; says_of needs an arm for it "
            "and this class needs a case"
        )

    def test_an_unanswered_merchant_says_it_has_not_been_answered(
        self, app, db, seed_user,
    ):
        """The absence is a PHRASE, not an empty cell."""
        with app.app_context():
            a_merchant(seed_user, "Dbcode. Io")
            db.session.commit()

            assert _says(_directory(seed_user), "Dbcode. Io") == NOT_SAID

    def test_a_TEMPLATE_answer_names_the_recurring_envelope(
        self, app, db, seed_user,
    ):
        """The commonest answer prints the container it names."""
        with app.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_rule(seed_user, "Walmart", template_id=envelope.template_id)
            db.session.commit()

            assert _says(_directory(seed_user), "Walmart") == "Groceries"

    def test_a_TEMPLATE_answer_the_picker_cannot_show_says_so(
        self, app, db, seed_user,
    ):
        """A stored answer whose template has stopped being offerable.

        **The firing control for the mark**: without it the row would print
        the envelope's name with nothing saying the picker no longer offers
        it, and the owner would read a live answer where the placement is in
        fact unresolvable.  Deactivating a template through the templates
        screen is what produces this, so it is live state.
        """
        with app.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_rule(seed_user, "Walmart", template_id=envelope.template_id)
            envelope.template.archive(display_today())
            db.session.commit()

            assert _says(_directory(seed_user), "Walmart") == (
                "Groceries -- no longer offered"
            )

    def test_a_NEW_ENVELOPE_answer_names_the_envelope_and_its_category(
        self, app, db, seed_user,
    ):
        """Both halves of the answer, because both are what was decided.

        The category is what every spending report groups by -- which is why
        the control's own category select carries no default -- so a phrase
        naming only the envelope would let an owner check half of what they
        said.
        """
        with app.app_context():
            category = seed_user["categories"]["Groceries"]
            a_rule(
                seed_user, "Speedway",
                envelope_name="Fuel", category_id=category.id,
            )
            db.session.commit()

            assert _says(
                _directory(
                    seed_user,
                    categories={category.id: category.display_name},
                ),
                "Speedway",
            ) == f'a new envelope called "Fuel", under {category.display_name}'

    def test_a_NEW_ENVELOPE_answer_under_an_ARCHIVED_category_says_so(
        self, app, db, seed_user,
    ):
        """Archiving leaves a stored answer the create door will refuse.

        **The firing control**: without the mark the row reads as a working
        answer, and the owner would have no way to see that the category it
        files under is gone until a placement was refused.
        """
        with app.app_context():
            name = seed_user["categories"]["Groceries"].display_name
            category_id = seed_user["categories"]["Groceries"].id
            a_rule(
                seed_user, "Speedway",
                envelope_name="Fuel", category_id=category_id,
            )
            # **RE-FETCHED inside this context before it is archived**, and
            # that is not a formality.  ``db.session`` is scoped to the APP
            # CONTEXT, so the row the ``seed_user`` fixture built belongs to
            # the session of the context that built it; assigning to that
            # object here leaves the mutation in a session this context never
            # commits, and the case would go on reading an ACTIVE category
            # while claiming to test an archived one.  Measured: the first
            # draft did exactly that and the phrase came back with no
            # category clause at all.
            db.session.get(Category, category_id).is_active = False
            db.session.commit()

            # The picker no longer offers it, so the route's own read of the
            # ACTIVE categories does not name it either -- which is exactly
            # the state this arm is for.
            assert _says(_directory(seed_user), "Speedway") == (
                f'a new envelope called "Fuel", under {name} -- archived'
            )

    def test_an_INCOME_answer_says_what_a_DEPOSIT_from_here_is(
        self, app, db, seed_user,
    ):
        """Ruling **R-HT(a)**'s answer, on the page whose subject is answers.

        **The case this class's own guard demanded and did not get** (mutation
        review 2026-08-31).  The guard's failure message reads *"``says_of``
        needs an arm for it AND this class needs a case"*; plan step
        ``bank_import:X-gj-2a`` added ``INCOME_CATEGORY`` to the expected set
        and stopped there, so the gate was satisfied by editing the value it
        compares against.  A row saying *Deposits are income under X* was
        graded nowhere.

        **The DIRECTION is what the phrase has to carry.**  Every other answer
        here says where this merchant's SPENDING goes; a phrase that read like
        those would tell the owner the opposite of what they decided.
        """
        with app.app_context():
            category = seed_user["categories"]["Groceries"]
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=category.id,
            )
            db.session.commit()

            assert _says(
                _directory(
                    seed_user,
                    categories={category.id: category.display_name},
                ),
                "Dividend Earned",
            ) == f"Deposits are income under {category.display_name}"

    def test_an_INCOME_answer_under_an_ARCHIVED_category_says_so(
        self, app, db, seed_user,
    ):
        """The mark, on the arm that files money automatically.

        Its new-envelope twin exists because an unmarked row reads as a working
        answer.  This one matters more: a rule with this answer files at IMPORT
        with no press, so an owner reading a working-looking row would expect
        deposits to be filing and they are not
        (``_placement._income_placement`` reports instead).
        """
        with app.app_context():
            name = seed_user["categories"]["Groceries"].display_name
            category_id = seed_user["categories"]["Groceries"].id
            a_rule(
                seed_user, "Dividend Earned", income_category_id=category_id,
            )
            # Re-fetched inside this context before archiving, for the reason
            # the new-envelope twin above states at length.
            db.session.get(Category, category_id).is_active = False
            db.session.commit()

            assert _says(_directory(seed_user), "Dividend Earned") == (
                f"Deposits are income under {name} -- archived"
            )

    @pytest.mark.parametrize("kind,phrase", (
        (CardItemKindEnum.INTEREST, "This card's Interest item"),
        (CardItemKindEnum.FEE, "This card's Fees item"),
    ))
    def test_a_CARDS_ITEM_answer_names_the_item(
        self, app, db, seed_user, kind, phrase,
    ):
        """step#1247, ruling#6720: the item, by the name it will be made under."""
        with app.app_context():
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Everyday Card",
                anchor_balance=Decimal("-100.00"),
            )
            a_rule(seed_user, "Interest Charge", card_item=kind, account=card)
            db.session.commit()

            assert _says(
                _directory(seed_user, account=card), "Interest Charge",
            ) == phrase

    def test_a_CARDS_ITEM_answer_off_a_card_says_it_no_longer_works(
        self, app, db, seed_user,
    ):
        """The account stopped being a card, so an import files nothing by it.

        The same mark the archived arms carry: an unmarked row would read as a
        rule that is still working.
        """
        with app.app_context():
            a_rule(
                seed_user, "Interest Charge", card_item=CardItemKindEnum.INTEREST,
            )
            db.session.commit()

            assert _says(_directory(seed_user), "Interest Charge") == (
                "Interest -- this account is not a credit card any more"
            )

    def test_a_NEVER_answer_says_never_a_purchase(self, app, db, seed_user):
        """The answer that BARS, stated as an answer rather than as a blank."""
        with app.app_context():
            a_rule(seed_user, "Capital One Credit Card")
            db.session.commit()

            assert _says(
                _directory(seed_user), "Capital One Credit Card",
            ) == "Never a purchase"

    def test_an_ALWAYS_ASK_answer_is_not_the_same_as_saying_nothing(
        self, app, db, seed_user,
    ):
        """Ruling **R-GS**'s fourth answer, and the distinction it exists for.

        *I have not decided* is a question still owed; *ask me every time* is a
        question already answered.  They have the same effect on money and
        different effects on what the owner is asked, so a phrase collapsing
        them would lose the one fact that separates them.
        """
        with app.app_context():
            a_rule(seed_user, "Amazon", always_ask=True)
            db.session.commit()

            says = _says(_directory(seed_user), "Amazon")

            assert says == "Ask me every time"
            assert says != NOT_SAID

    def test_the_phrase_is_read_off_the_ANSWER_and_not_off_a_column(
        self, app, db, seed_user,
    ):
        """``says_of`` branches on :class:`RuleAnswer`, never on a truth test.

        **The firing control for the arm ORDER.**  A ``never a purchase``
        answer stores ``never_a_purchase`` true and no container; an
        ``ask me every time`` answer stores neither.  A producer inferring the
        arm from ``envelope_name`` being unset -- the shape that made the
        existing-envelope destination unreachable from a browser one leaf
        earlier -- would answer these two identically.
        """
        with app.app_context():
            never = a_merchant(seed_user, "Bank Of America Online Pmt")
            asks = a_merchant(seed_user, "Anchor Disposal")
            a_rule(seed_user, "Bank Of America Online Pmt")
            a_rule(seed_user, "Anchor Disposal", always_ask=True)
            db.session.commit()

            view = RuleView.build(the_accounts(seed_user))
            bars = CreationBars.build(
                seed_user["user"].id, seed_user["account"].id, view.rules,
            )

            assert says_of(
                merchant_summary(
                    never.id, "Bank Of America Online Pmt", view, bars,
                ),
                view, {},
            ) != says_of(
                merchant_summary(asks.id, "Anchor Disposal", view, bars),
                view, {},
            )


class TestTheActivityBesideTheAnswer:
    """How much of the bank's record names a merchant, and when it last did.

    **What makes a bank abbreviation answerable** (developer, 2026-08-31): the
    developer's own unanswered set holds ``Dbcode. Io`` and ``Fid Bkg Svc Llc
    Moneyline``, and a count with a day is what identifies one of those.
    """

    def test_it_counts_every_line_the_merchant_names(
        self, app, db, seed_user,
    ):
        """EXPLAINED or not -- this is the bank's record, not a review pass.

        The register carries no count deliberately, because counting WAITING
        lines is the pass's work and a surface with no pass would be stating a
        figure it cannot know.  This is the other question.
        """
        with app.app_context():
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            for offset in range(3):
                a_bank_line(
                    seed_user, statement, amount="-18.00",
                    posted_on=day + timedelta(days=offset),
                    sequence_in_group=offset, merchant="Duke Energy",
                )
            db.session.commit()

            entry = next(
                one for one in _directory(seed_user).entries
                if one.summary.merchant == "Duke Energy"
            )

            assert entry.activity.line_count == 3
            assert entry.activity.last_seen == day + timedelta(days=2)

    def test_a_merchant_that_has_OUTLIVED_its_lines_carries_no_count(
        self, app, db, seed_user,
    ):
        """An ANSWERED merchant row survives the lines that prompted it.

        Deleting the import that recorded them sweeps only the merchants no
        answer is about, so this is real state.  It is ABSENT from the
        activity read and paired to a zero by the directory, which is what
        keeps the zero stated in exactly one place.
        """
        with app.app_context():
            a_rule(seed_user, "Rainbow Lanes Fam", always_ask=True)
            db.session.commit()

            entry = next(
                one for one in _directory(seed_user).entries
                if one.summary.merchant == "Rainbow Lanes Fam"
            )

            assert entry.activity == MerchantActivity(0, None)

    def test_a_line_two_imports_named_two_ways_counts_ONCE_for_the_earliest(
        self, app, db, seed_user,
    ):
        """The count is of LINES by the line's merchant, not of sightings.

        A line's merchant is the earliest surviving sighting that names one
        (ruling **R-BI16**), so a line the CSV called ``Duke Energy`` and a
        later source called ``DUKE ENERGY BILL`` is one line of ``Duke
        Energy``'s, and the later word's merchant has no line at all here --
        the directory pairs it to zero, exactly as it does an answered
        merchant that outlived its lines.  A read grouped over the sightings
        would count the line twice, once under each word.
        """
        with app.app_context():
            earlier = an_import(
                seed_user, created_at=datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
            )
            later = an_import(
                seed_user, created_at=datetime(2026, 3, 2, 12, tzinfo=timezone.utc),
            )
            day = seed_user["bootstrap_period"].start_date
            line = a_bank_line(
                seed_user, earlier, amount="-18.00", posted_on=day,
                merchant="Duke Energy",
            )
            a_sighting(seed_user, later, line, merchant="DUKE ENERGY BILL")
            db.session.commit()

            counted = merchant_activity(seed_user["account"].id)

            assert counted == {
                the_merchant_id(seed_user, "Duke Energy"): MerchantActivity(
                    line_count=1, last_seen=day,
                ),
            }
            assert the_merchant_id(seed_user, "DUKE ENERGY BILL") not in counted

    def test_the_read_is_scoped_to_the_account(self, app, db, seed_user):
        """A second account's lines are not counted against this one's.

        ``bank_statement_lines`` carries no ``user_id``: it is account-scoped
        exactly as ``merchants`` is, so the account IS the ownership statement
        and a missing clause here would count a sibling account's record.
        """
        with app.app_context():
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="-9.00", merchant="Target",
            )
            db.session.commit()

            counted = merchant_activity(seed_user["account"].id)
            elsewhere = merchant_activity(seed_user["account"].id + 9_999)

            assert counted[the_merchant_id(seed_user, "Target")].line_count == 1
            assert elsewhere == {}
