"""ADD writes nothing for a line the books may already hold until it is answered for.

Card step#4856.  The page lists the rows a line could be and the day it showed
(``test_held_where_the_owner_files_it``, ``test_spending_already_held``); these
cases hold the two ADD doors to the answer.  The money in each is the same shape:
a charge added beside the row it already is counts twice, ``$104.12`` for one
``$54.12`` shop.

**A refusal case states what WOULD have been written** by pressing again with
the answer given, so none of them can pass on a line that was never addable.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service, statement_match
from app.services.statement_match import (
    AddPass,
    Consent,
    IncomeCreation,
    MintedEnvelopes,
    NewEnvelope,
    PurchaseCreation,
    ReviewedBatch,
    ReviewedLine,
    apply_reviewed,
    create_purchase_from_line,
    file_new_swipes,
    review_set,
)
from tests._test_helpers import state_template_price, typed

from ._builders import (
    a_bank_line,
    a_later_period,
    a_one_off_envelope,
    a_purchase,
    a_rule,
    a_scope,
    a_sighting,
    a_submission,
    a_transaction,
    an_envelope,
    an_import,
    answered,
    as_shown,
)

MERCHANT = "Food Lion"


def _a_charge(seed_user, statement, *, amount="-54.12", merchant=MERCHANT,
              days_in=0, **more):
    """Stage one bank line, *days_in* to the first paycheck."""
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        posted_on=(
            seed_user["bootstrap_period"].start_date + timedelta(days=days_in)
        ),
        description=f"POINT OF SALE DEBIT L340 ({merchant})", **more,
    )


def _into(envelope, line):
    """Return the ADD filing *line* in *envelope*, nothing answered."""
    return PurchaseCreation(
        line_id=line.id, transaction_id=envelope.id,
        reviewed_line=as_shown(line),
    )


def _press(seed_user, *creations, matches=(), incomes=(),
           consent=Consent.TICKED):
    """Apply one pass exactly as submitted: nothing here answers for anything."""
    return apply_reviewed(
        ReviewedBatch(
            transfers=(),
            consent=consent, matches=tuple(matches), skips=(),
            creations=tuple(creations), incomes=tuple(incomes),
        ),
        a_scope(seed_user),
    )


def _on_the_books(db):
    """Return every row an ADD could have written, as the database holds it."""
    db.session.flush()
    db.session.expire_all()
    return (
        sorted(
            (entry.id, entry.transaction_id, entry.amount, entry.version_id)
            for entry in db.session.query(TransactionEntry)
        ),
        sorted(
            (row.id, row.name, row.version_id)
            for row in db.session.query(Transaction)
        ),
        db.session.query(StatementMatch).count(),
    )


def _refused(outcome):
    """Return the one refusal of a pass that did nothing else."""
    assert outcome.applied == (), outcome.applied
    [refusal] = outcome.refused
    return refusal


@pytest.fixture(name="groceries")
def _groceries(app, seed_user):  # pylint: disable=unused-argument
    """The envelope the charges go in."""
    return an_envelope(seed_user)


@pytest.fixture(name="logged")
def _logged(app, seed_user, groceries):  # pylint: disable=unused-argument
    """``$50.00`` at Food Lion, written down by hand and matched to nothing."""
    return a_purchase(
        seed_user, groceries, amount="50.00", description=MERCHANT,
    )


@pytest.fixture(name="statement")
def _statement(app, seed_user):  # pylint: disable=unused-argument
    """The import the charges came in."""
    return an_import(seed_user)


class TestARowNobodyAnsweredFor:
    """`$50.00` written down, `$54.12` at the bank, one shop."""

    def test_the_charge_is_refused_and_NOTHING_is_written(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The sentence names the line, what the books hold, and what to do."""
        line = _a_charge(seed_user, statement)
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, _into(groceries, line)))

        assert _on_the_books(db) == before
        assert refusal.line_ids == (line.id,)
        assert refusal.reason == (
            f"Food Lion, $54.12 on {line.posted_on}, was not added: your "
            f"records already hold $50.00 leaving that no bank line "
            f"explains, and this line could be that money.  Nothing was "
            f"changed.  Match it to the row it is, or say it is separate from "
            f"all of them, then add it again."
        )

    def test_saying_it_is_SEPARATE_adds_it(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The same press with the box ticked: two purchases, `$104.12`."""
        line = _a_charge(seed_user, statement)
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        assert len(sent.separate_from) == 1

        outcome = _press(seed_user, sent)

        assert outcome.recorded_count == 1, outcome.refused
        assert sorted(
            entry.amount for entry in db.session.query(TransactionEntry)
        ) == [Decimal("50.00"), Decimal("54.12")]

    def test_a_NEW_envelope_is_not_made_for_a_refused_charge(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The door makes the envelope first, so the refusal must come sooner."""
        line = _a_charge(seed_user, statement)
        before = _on_the_books(db)
        minted = MintedEnvelopes.none_yet()

        with pytest.raises(ValidationError, match="was not added"):
            create_purchase_from_line(
                PurchaseCreation(
                    line_id=line.id, reviewed_line=as_shown(line),
                    new_envelope=NewEnvelope(
                        name="Food Lion runs",
                        category_id=seed_user["categories"]["Groceries"].id,
                    ),
                ),
                AddPass.after_the_matches(
                    a_scope(seed_user), filed_at_import=False,
                ),
                minted,
            )

        assert _on_the_books(db) == before

    def test_a_WEEKLY_SHOP_in_the_envelope_picked_is_asked_about(
        self, app, db, seed_user, groceries, statement,
    ):
        """No rule, and no store in its name: only the pick finds it."""
        a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
        )
        pets = an_envelope(seed_user, name="Pets")
        line = _a_charge(seed_user, statement)

        assert "$50.00 leaving" in _refused(
            _press(seed_user, _into(groceries, line)),
        ).reason
        assert _press(seed_user, _into(pets, line)).recorded_count == 1, (
            "filed where nothing waits, there is nothing to ask about"
        )

    def test_a_row_SUGGESTED_for_another_store_is_still_this_ones(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """A `$50.00` Shell charge takes the row by its figure alone."""
        _a_charge(seed_user, statement, amount="-50.00", merchant="Shell")
        line = _a_charge(seed_user, statement, sequence_in_group=1)
        pets = an_envelope(seed_user, name="Pets")

        refusal = _refused(_press(seed_user, _into(pets, line)))

        assert "$50.00 leaving" in refusal.reason


class TestMoneyComingIn:
    """Ruling#5150: asked about the same way."""

    def test_a_DEPOSIT_below_the_paycheck_written_down_is_refused(
        self, app, db, seed_user, statement,
    ):
        """`$2,473.38` expected and `$2,400.00` paid: one paycheck."""
        a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
        line = _a_charge(
            seed_user, statement, amount="2400.00", merchant="Some Employer",
        )
        deposit = IncomeCreation(
            line_id=line.id, reviewed_line=as_shown(line),
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, incomes=(deposit,)))

        assert _on_the_books(db) == before
        assert "already hold $2,473.38 arriving" in refusal.reason

        separate = answered(a_scope(seed_user), deposit)
        assert _press(seed_user, incomes=separate).deposited_count == 1

    def test_a_REFUND_already_written_down_is_refused(
        self, app, db, seed_user, groceries, statement,
    ):
        """`$18.06` written down and `$20.00` paid back: one refund.

        The owner has said where Food Lion's spending goes, which is what lets
        money from it be filed as a refund at all.
        """
        a_purchase(
            seed_user, groceries, amount="-18.06", description=MERCHANT,
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_charge(seed_user, statement, amount="20.00")
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, _into(groceries, line)))

        assert _on_the_books(db) == before
        assert "already hold $18.06 arriving" in refusal.reason

        separate = answered(a_scope(seed_user), _into(groceries, line))
        assert _press(seed_user, *separate).refunded_count == 1


class TestWhatChangedSinceThePageWasDrawn:
    """The page is what was answered; the books are what is added to."""

    def test_a_row_logged_at_ANOTHER_amount_is_asked_about(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The box was ticked over `$50.00`; `$12.00` was written since."""
        line = _a_charge(seed_user, statement)
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        a_purchase(
            seed_user, groceries, amount="12.00", description=MERCHANT,
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        # 50.00 + 12.00, and "now" because a box WAS ticked.
        assert "your records now hold $62.00 leaving" in refusal.reason

    def test_a_row_logged_at_the_EXACT_amount_is_offered_instead(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """It becomes the line's own suggestion and leaves the list.

        Every row left on the list was answered for, so the list alone would
        add this charge beside the `$54.12` it is.
        """
        line = _a_charge(seed_user, statement)
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        exact = a_purchase(
            seed_user, groceries, amount="54.12", description=MERCHANT,
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        assert "the app now suggests this line is" in refusal.reason
        assert "($54.12)" in refusal.reason
        assert "Match it to that instead." in refusal.reason
        db.session.delete(exact)
        db.session.flush()
        assert _press(seed_user, sent).recorded_count == 1, (
            "the answer covers every row but the one written since"
        )

    @pytest.mark.parametrize("edit", [
        {"figure": typed(Decimal("51.00"))},
        {"description": "Food Lion, big shop"},
    ])
    def test_a_row_EDITED_since_is_asked_about_again(
        self, app, db, seed_user, groceries, logged, statement, edit,
    ):
        """Its figure, or only its words: the answer was about the old row."""
        line = _a_charge(seed_user, statement)
        db.session.commit()
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        entry_service.update_entry(logged.id, seed_user["user"].id, **edit)
        db.session.commit()
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        assert "your records now hold" in refusal.reason
        assert _press(
            seed_user, *answered(a_scope(seed_user), sent),
        ).recorded_count == 1

    def test_a_BILL_whose_price_was_restated_is_asked_about_again(
        self, app, db, seed_user, groceries, statement,
    ):
        """Its row is untouched: only what it comes to has moved.

        A planned bill is worth what its recurring definition says, so a new
        price there moves the figure and not the row's own revision.  Only the
        figure in the answer can see it.
        """
        bill = a_transaction(seed_user, name="Food Lion club", amount="30.00")
        line = _a_charge(seed_user, statement)
        db.session.commit()
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        [answered_for] = sent.separate_from
        state_template_price(
            bill.template, Decimal("35.00"),
            effective_on=seed_user["bootstrap_period"].start_date,
        )
        db.session.commit()
        assert bill.version_id == answered_for.version_id, (
            "the revision has not moved, so the figure alone is what is graded"
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        assert "your records now hold $35.00 leaving" in refusal.reason
        assert _press(
            seed_user, *answered(a_scope(seed_user), sent),
        ).recorded_count == 1

    def test_a_row_that_has_GONE_needs_no_answer(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """Answering for a row that is no longer there refuses nothing."""
        line = _a_charge(seed_user, statement)
        [sent] = answered(a_scope(seed_user), _into(groceries, line))
        db.session.delete(logged)
        db.session.flush()

        assert _press(seed_user, sent).recorded_count == 1


class TestTheDayThePageShowed:
    """R-BI14: the bank's day dates the purchase and picks its paycheck."""

    def test_a_day_the_bank_RESTATED_is_refused(
        self, app, db, seed_user, groceries, statement,
    ):
        """Shown as made the day it posted; a later import says the day before."""
        line = _a_charge(seed_user, statement, days_in=3)
        sent = _into(groceries, line)
        a_sighting(
            seed_user, an_import(seed_user), line, merchant=MERCHANT,
            transaction_on=line.posted_on - timedelta(days=1),
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        assert f"it was shown as {line.posted_on}" in refusal.reason
        assert f"now states {line.transaction_on}" in refusal.reason
        assert _press(
            seed_user, replace(sent, reviewed_line=as_shown(line)),
        ).recorded_count == 1

    @pytest.mark.parametrize("shown", ["nothing", "another line's"])
    def test_a_page_that_states_no_day_FOR_THIS_LINE_is_refused(
        self, app, db, seed_user, groceries, statement, shown,
    ):
        """A page drawn before the check, and a body naming some other line."""
        line = _a_charge(seed_user, statement)
        other = _a_charge(
            seed_user, statement, amount="-20.00", sequence_in_group=1,
        )
        sent = replace(
            _into(groceries, line),
            reviewed_line=None if shown == "nothing" else as_shown(other),
        )
        before = _on_the_books(db)

        refusal = _refused(_press(seed_user, sent))

        assert _on_the_books(db) == before
        assert "did not say which day it showed you" in refusal.reason
        assert "Reload the page" in refusal.reason

    def test_a_DEPOSIT_is_held_to_its_day_too(
        self, app, db, seed_user, statement,
    ):
        """The second door, through the one refusal both call."""
        line = _a_charge(
            seed_user, statement, amount="500.00", merchant="Some Employer",
        )
        stale = ReviewedLine(
            line_id=line.id, happened_on=line.posted_on - timedelta(days=1),
        )

        refusal = _refused(_press(seed_user, incomes=(
            IncomeCreation(line_id=line.id, reviewed_line=stale),
        )))

        assert "the bank has restated the day" in refusal.reason
        assert db.session.query(Transaction).count() == 0

    def test_a_line_already_MATCHED_says_that_and_not_its_day(
        self, app, db, seed_user, groceries, statement,
    ):
        """The door's own refusals come first: reloading would not help."""
        line = _a_charge(seed_user, statement)
        sent = _into(groceries, line)
        assert _press(seed_user, sent).recorded_count == 1

        refusal = _refused(_press(seed_user, replace(sent, reviewed_line=None)))

        assert "did not say which day" not in refusal.reason
        assert "already" in refusal.reason


class TestOnePress:
    """The matches land, then the review is read, then the ADDs run."""

    @staticmethod
    def _shop_and_match(seed_user, groceries, logged, statement):
        """Stage a `$50.00` Shell line matched to the row, and Food Lion's."""
        exact = _a_charge(
            seed_user, statement, amount="-50.00", merchant="Shell",
        )
        line = _a_charge(seed_user, statement, sequence_in_group=1)
        match = a_submission(
            a_scope(seed_user), lines=[exact], entries=[logged],
        )
        return exact, _into(groceries, line), match

    def test_a_row_MATCHED_in_the_same_press_is_not_asked_about(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """It is the other charge now, so it cannot be this one.

        Pressed on its own the same ADD is refused, which the case after this
        one shows: the row only stops counting because the match landed.
        """
        exact, sent, match = self._shop_and_match(
            seed_user, groceries, logged, statement,
        )

        outcome = _press(seed_user, sent, matches=(match,))

        assert outcome.refused == ()
        assert [item.line_ids for item in outcome.applied] == [
            (exact.id,), (sent.line_id,),
        ]

    def test_a_review_read_BEFORE_the_match_is_not_what_it_asks(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The caller's own reading still names the row the match has taken."""
        _exact, sent, match = self._shop_and_match(
            seed_user, groceries, logged, statement,
        )
        scope = a_scope(seed_user)
        earlier = review_set(scope)
        assert earlier.held_if_added(sent) is not None

        outcome = apply_reviewed(
            ReviewedBatch(
                transfers=(),
                matches=(match,), creations=(sent,), incomes=(), skips=(),
                consent=Consent.TICKED,
            ),
            scope,
            earlier,
        )

        assert outcome.refused == ()

    def test_a_row_whose_match_was_REFUSED_still_is(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The match named the row as it used to be, so it did not land."""
        exact, sent, match = self._shop_and_match(
            seed_user, groceries, logged, statement,
        )
        [row] = match.rows
        stale = replace(match, rows=frozenset(
            {replace(row, version_id=row.version_id + 1)},
        ))

        outcome = _press(seed_user, sent, matches=(stale,))

        assert outcome.applied == ()
        assert [item.line_ids for item in outcome.refused] == [
            (exact.id,), (sent.line_id,),
        ]
        assert "$50.00 leaving" in outcome.refused[1].reason

    def test_TWO_charges_from_one_store_are_not_each_other(
        self, app, db, seed_user, groceries, statement,
    ):
        """The first ADD writes a Food Lion purchase the second never meets.

        It is written already matched to its own line.  Asked about it, the
        second would be refused in every press that adds two.
        """
        first = _a_charge(seed_user, statement)
        second = _a_charge(
            seed_user, statement, amount="-20.00", sequence_in_group=1,
        )

        outcome = _press(
            seed_user, _into(groceries, first), _into(groceries, second),
        )

        assert outcome.recorded_count == 2, outcome.refused

    def test_one_refused_ADD_does_not_cost_the_other(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """Each is answered for on its own."""
        first = _a_charge(seed_user, statement)
        second = _a_charge(
            seed_user, statement, amount="-60.00", sequence_in_group=1,
        )
        [sent] = answered(a_scope(seed_user), _into(groceries, second))

        outcome = _press(seed_user, _into(groceries, first), sent)

        assert [item.line_ids for item in outcome.applied] == [(second.id,)]
        assert [item.line_ids for item in outcome.refused] == [(first.id,)]


class TestAnEnvelopeThisPressSettled:
    """One press asks what two would, once it knows which envelope a new one is.

    Food Lion's rule asks for a new envelope Shop, and the owner has made a
    one-off of that name.  The first charge of a press goes into it and the rule
    names it from then on, so a second charge drawn as a new envelope, in the
    next paycheck, goes into the same Shop.
    """

    @pytest.fixture(name="later")
    def _later(self, app, seed_user):  # pylint: disable=unused-argument
        """The paycheck after the one Shop was made in."""
        return a_later_period(seed_user)

    @pytest.fixture(name="shop")
    def _shop(self, app, seed_user):  # pylint: disable=unused-argument
        """The one-off, and the rule that asks for an envelope of its name."""
        shop = a_one_off_envelope(seed_user, name="Shop")
        a_rule(
            seed_user, MERCHANT, envelope_name=shop.name,
            category_id=shop.category_id,
        )
        return shop

    @pytest.fixture(name="charges")
    def _charges(self, seed_user, statement, shop, later):
        """``$20.00`` and ``$54.12``, each side of the payday.

        Shop holds a ``$50.00`` weekly shop made the day of the first.
        """
        payday_eve = later.start_date - timedelta(days=1)
        a_purchase(
            seed_user, shop, amount="50.00", description="weekly shop",
            purchased_on=payday_eve,
        )
        days = (payday_eve - seed_user["bootstrap_period"].start_date).days
        return (
            _a_charge(seed_user, statement, amount="-20.00", days_in=days),
            _a_charge(seed_user, statement, days_in=days + 1),
        )

    def _second_of(self, seed_user, *adds):
        """Press *adds* as the page sends them; return the refused one's reason."""
        outcome = _press(seed_user, *answered(a_scope(seed_user), *adds))
        assert [item.line_ids for item in outcome.applied] == [
            (adds[0].line_id,),
        ]
        [refusal] = outcome.refused
        assert refusal.line_ids == (adds[1].line_id,)
        return refusal.reason

    def test_the_second_charge_is_asked_about_what_is_in_it(
        self, app, db, seed_user, shop, charges,
    ):
        """`$50.00` and `$54.12` for one shop, and the page had nothing to ask."""
        first, second = charges
        joining = PurchaseCreation(line_id=second.id, new_envelope=NewEnvelope(
            name=shop.name, category_id=shop.category_id,
        ))
        [drawn] = answered(a_scope(seed_user), joining)
        assert not drawn.separate_from

        reason = self._second_of(seed_user, _into(shop, first), joining)

        assert "already hold $50.00 leaving" in reason
        [separate] = answered(a_scope(seed_user), PurchaseCreation(
            line_id=second.id, template_id=shop.template_id,
        ))
        assert _press(seed_user, separate).recorded_count == 1

    def test_and_wherever_else_the_owner_files_it(
        self, app, db, seed_user, shop, charges, later,
    ):
        """Its rule names Shop now, so Shop is searched beside the one picked."""
        first, second = charges
        pets = a_transaction(
            seed_user, name="Pets", is_envelope=True, period=later,
        )

        reason = self._second_of(
            seed_user, _into(shop, first), _into(pets, second),
        )

        assert "already hold $50.00 leaving" in reason

    @staticmethod
    def _another_store_wanting(seed_user, statement, charges, wanted):
        """Return Lowe's ``$60.00`` on the second day, typed as *wanted*.

        No rule answers for Lowe's, so only the owner's own answer can lead to
        Shop.
        """
        line = a_bank_line(
            seed_user, statement, amount="-60.00", merchant="Lowe's",
            posted_on=charges[1].posted_on,
            description="POINT OF SALE (Lowe's)",
        )
        return PurchaseCreation(line_id=line.id, new_envelope=wanted)

    def test_a_store_with_no_rule_is_asked_through_the_owners_answer(
        self, app, db, seed_user, statement, shop, charges,
    ):
        """Typed under the same name and category, it goes into the same Shop."""
        elsewhere = self._another_store_wanting(
            seed_user, statement, charges, NewEnvelope(
                name=shop.name, category_id=shop.category_id,
            ),
        )

        reason = self._second_of(seed_user, _into(shop, charges[0]), elsewhere)

        assert "already hold $50.00 leaving" in reason

    def test_a_new_envelope_of_ANOTHER_category_is_another_envelope(
        self, app, db, seed_user, statement, shop, charges,
    ):
        """Shop under Rent is made for it, and holds nothing to be asked about."""
        elsewhere = self._another_store_wanting(
            seed_user, statement, charges, NewEnvelope(
                name=shop.name,
                category_id=seed_user["categories"]["Rent"].id,
            ),
        )

        outcome = _press(seed_user, *answered(
            a_scope(seed_user), _into(shop, charges[0]), elsewhere,
        ))

        assert outcome.refused == ()
        assert outcome.recorded_count == 2

    def test_an_IMPORT_files_the_first_and_leaves_the_second(
        self, app, db, seed_user, statement, shop, later,
    ):
        """The weekly shop is near the second charge and not near the first."""
        a_purchase(
            seed_user, shop, amount="50.00", description="weekly shop",
            purchased_on=later.start_date + timedelta(days=1),
        )
        first = _a_charge(seed_user, statement, amount="-20.00")
        second = _a_charge(
            seed_user, statement, days_in=(
                later.start_date - seed_user["bootstrap_period"].start_date
            ).days,
        )

        filing = file_new_swipes(a_scope(seed_user), statement.id)

        assert [item.line_ids for item in filing.outcome.applied] == [
            (first.id,),
        ]
        [refusal] = filing.outcome.refused
        assert refusal.line_ids == (second.id,)
        assert "already hold $50.00 leaving" in refusal.reason


class TestARulesOwnFiling:
    """No page and no answers, so what stops it is the books alone."""

    def test_it_files_with_NO_day_and_no_answer(
        self, app, db, seed_user, groceries, statement,
    ):
        """The same act a page would be refused for."""
        line = _a_charge(seed_user, statement)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)

        file_new_swipes(a_scope(seed_user), statement.id)

        entry = db.session.query(TransactionEntry).one()
        assert (entry.transaction_id, entry.amount) == (
            groceries.id, Decimal("54.12"),
        )
        match = db.session.query(StatementMatch).one()
        assert match.filed_at_import is True
        assert line.id in {
            member.bank_statement_line_id for member in match.members
        }

    def test_it_works_the_review_out_ONCE(
        self, app, db, seed_user, groceries, statement, monkeypatch,
    ):
        """What the rule files is checked against the reading it chose from."""
        _a_charge(seed_user, statement)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        scope = a_scope(seed_user)
        searches = []
        real = statement_match._cash_back_lines.propose

        def _counted(*args, **kwargs):
            searches.append(args)
            return real(*args, **kwargs)

        monkeypatch.setattr(
            statement_match._cash_back_lines, "propose", _counted,
        )

        filing = file_new_swipes(scope, statement.id)

        assert filing.filed_count == 1
        assert len(searches) == 1

    def test_a_row_that_COULD_be_the_charge_stops_a_rule_too(
        self, app, db, seed_user, groceries, logged, statement,
    ):
        """The door's own word, for a pass that offered it all the same."""
        line = _a_charge(seed_user, statement)
        before = _on_the_books(db)

        refusal = _refused(_press(
            seed_user,
            PurchaseCreation(line_id=line.id, transaction_id=groceries.id),
            consent=Consent.STANDING,
        ))

        assert _on_the_books(db) == before
        assert "$50.00 leaving" in refusal.reason


class TestAReviewThatNeverSawTheLine:
    """Nothing to check it against is not a pass."""

    def test_it_RAISES_rather_than_adding(
        self, app, db, seed_user, groceries, statement,
    ):
        """A review read before the line was imported holds no card for it."""
        scope = a_scope(seed_user)
        stale = AddPass.after_the_matches(scope, filed_at_import=False)
        line = _a_charge(seed_user, statement)

        with pytest.raises(RuntimeError, match="holds no card for it"):
            create_purchase_from_line(
                _into(groceries, line), stale, MintedEnvelopes.none_yet(),
            )

        assert db.session.query(TransactionEntry).count() == 0
