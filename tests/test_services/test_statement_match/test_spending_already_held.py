"""Money going OUT that the books may already hold in another shape.

Ruling **bank_import:R-BI19**, plan step **bank_import:X-f6b-2**, finding
**N-381**.  The twin of ``test_income``'s safeguard class for the direction
that had NO per-line signal at all.

**The step's own acceptance shape.**  On the developer's 2026-09-15 import,
21 of the 150 undisposed lines were purchases he had logged by hand at another
amount or day and 10 were bills whose app amount differs.  A row more than
half a percent from the line is never admitted by the near tier and never
reported (``TOO_FAR`` is not published), so ``search_gap`` could not see it,
and a standing rule filed the swipe a SECOND time -- as the file was imported,
with no press and nobody reading the screen.  Measured on the production
restore (X-f6b-2's handoff s.3d-1): the fact fires on 14 of 51 creatable
outflows, 11 of them lines the gap does not reach, and needlessly on 1 of 20
accepted exact matches.

**What the ruling promises, and what each case below pins:**

* a hand-logged purchase NAMED for the line's merchant is found at ANY
  figure, and so is a bill so named;
* an unexplained purchase INSIDE the definition the owner's rule files this
  merchant into is found whatever it is called;
* the bound is the day window the pass already pairs across, and NOT the
  amount;
* a row that RECORDS money moving is found on a day the statements do not
  reach, and a plan out there is not (**ruling#4889**);
* a bill whose label does not name the merchant and no rule reaches is the
  known limit, pinned so it cannot be mistaken for a defect;
* an envelope still planned is not money the books hold, and neither is a
  card payback, whatever each is named; one marked paid with no purchase in
  it is;
* an ARRIVING row is not spending, and the screen and the door read ONE
  value;
* a REFUND is asked the same question with the sign turned (ruling#5151).

A row the app has suggested for another line is
``test_a_row_suggested_for_another_line``'s subject.

Every case runs the real pass (``review_set`` over ``a_scope``) rather than
the value alone, because what N-381 measured missing was the pass's answer.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.models.transaction_entry import TransactionEntry
from app.services import transaction_service
from app.services.statement_match import MatchCandidates, RowKind, review_set
from app.services.statement_match._pairing import (  # pylint: disable=protected-access
    DAY_WINDOW,
)

from tests._cards import add_savings
from tests._test_helpers import payback_row_of

from ._builders import (
    a_bank_line,
    a_later_period,
    a_purchase,
    a_rule,
    a_scope,
    a_transaction,
    an_envelope,
    an_import,
)

MERCHANT = "Food Lion"


def _a_swipe(seed_user, statement, *, amount="-54.12", merchant=MERCHANT, **kw):
    """Stage one unexplained outflow from *merchant* under *statement*.

    Args:
        seed_user: The seeded user bundle.
        statement: The import the line belongs to.
        amount: Signed, negative OUT of the account.
        merchant: What the bank names the merchant.
        **kw: Passed through to :func:`a_bank_line`.

    Returns:
        The staged line.
    """
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT L340 ({merchant})", **kw,
    )


def _the_fact_for(seed_user, line):
    """Return what the pass says the books may already hold *line* as.

    Args:
        seed_user: The seeded user bundle.
        line: The recorded outflow.

    Returns:
        The creatable line's ``already_held``, or ``None``.

    Raises:
        AssertionError: When the pass does not offer *line* to the create
            door at all -- which is what a PROPOSED line looks like, and a
            case about that state says so itself rather than reading
            ``None`` as *nothing held*.
    """
    review = review_set(a_scope(seed_user))
    for item in review.creatable:
        if item.line.line_id == line.id:
            return item.already_held
    raise AssertionError(
        f"line {line.id} is not creatable in this pass: "
        f"proposals={[p.lines[0].line_id for p in review.proposals]}"
    )


def _offered(seed_user, kind):
    """Return the rows of *kind* this pass searched, and what each is worth.

    A case that a row is NOT counted asserts this first: the fact is ``None``
    for a row the pass never offered too, and that case would measure nothing.

    Args:
        seed_user: The seeded user bundle.
        kind: The :class:`RowKind` to list.

    Returns:
        ``{row id: signed cash}`` over the rows nothing explains.
    """
    return {
        row.row_id: row.cash_amount
        for row in review_set(a_scope(seed_user)).held_rows.unexplained
        if row.kind is kind
    }


class TestAHandLoggedRowNamedForTheMerchantIsFound:
    """Shape (1): the merchant's name, at any figure."""

    def test_a_purchase_logged_at_ANOTHER_amount_is_named(
        self, app, db, seed_user,
    ):
        """`$50.00` logged for a `$54.12` swipe: 7.6% apart, the near tier's
        bound is 0.5%, and no rule is stated -- the row is found by name."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description="Food Lion",
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert [row.row_id for row in held.named_for_merchant] == [logged.id]
        assert held.inside_destination == ()
        assert held.total == Decimal("-50.00")
        assert held.why_it_could_double_count == (
            "your records already hold $50.00 leaving that no bank line "
            "explains, named for Food Lion, so recording it automatically "
            "could count the same money twice"
        )

    def test_a_BILL_named_for_the_merchant_at_another_figure_is_named(
        self, app, db, seed_user,
    ):
        """GEICO: a `$100.00` bill against the bank's `$101.37`, 1.37% out."""
        bill = a_transaction(seed_user, name="GEICO auto", amount="100.00")
        line = _a_swipe(
            seed_user, an_import(seed_user), amount="-101.37",
            merchant="GEICO",
        )

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert [row.label for row in held.named_for_merchant] == [bill.name]

    def test_NO_narrowing_by_amount_in_either_direction(
        self, app, db, seed_user,
    ):
        """The inflow's proof is not copied: the amount is what is wrong.

        A `$5.00` row is smaller than the swipe and a `$500.00` row is larger;
        the deposit-side proof would drop the first, and a mirror of it
        would drop the second.  Both are found.
        """
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="5.00", description="Food Lion",
        )
        a_purchase(
            seed_user, groceries, amount="500.00", description="Food Lion",
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert sorted(row.cash_amount for row in held.rows) == [
            Decimal("-500.00"), Decimal("-5.00"),
        ]


class TestARowInsideTheRulesEnvelopeIsFound:
    """Shape (2): the container's identity, whatever the row is called."""

    def test_a_purchase_called_ANYTHING_in_the_destination_is_named(
        self, app, db, seed_user,
    ):
        """``weekly shop`` in Groceries, under a Food Lion -> Groceries rule."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="150.00", description="weekly shop",
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert held.named_for_merchant == ()
        assert [row.row_id for row in held.inside_destination] == [logged.id]
        assert "inside Groceries" in held.why_it_could_double_count

    def test_a_purchase_in_ANOTHER_envelope_is_not(self, app, db, seed_user):
        """The container is the rule's, not the account's."""
        groceries = an_envelope(seed_user)
        gas = an_envelope(seed_user, name="Gas")
        a_purchase(seed_user, gas, amount="47.61", description="fill-up")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(seed_user, an_import(seed_user))

        assert _the_fact_for(seed_user, line) is None

    def test_a_line_NO_rule_reaches_has_no_container_to_look_in(
        self, app, db, seed_user,
    ):
        """Without a rule there is no destination, so only shape (1) can find
        anything -- and ``weekly shop`` does not name Food Lion."""
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="150.00", description="weekly shop",
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        assert _the_fact_for(seed_user, line) is None

    def test_a_row_found_BOTH_ways_is_counted_once(self, app, db, seed_user):
        """A ``Food Lion`` purchase inside Groceries under the Groceries rule."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description="Food Lion",
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert [row.row_id for row in held.named_for_merchant] == [logged.id]
        assert [row.row_id for row in held.inside_destination] == [logged.id]
        assert len(held.rows) == 1
        assert held.total == Decimal("-50.00")
        assert "named for Food Lion or inside Groceries" in (
            held.why_it_could_double_count
        )


class TestAPurchaseAndABillMayShareAnId:
    """They are rows of two tables, so an id alone names neither.

    Each test numbers its purchase after its bill.
    """

    @staticmethod
    def _numbered_after(db, purchase, bill):
        """Give *purchase* the id *bill* has in its own table."""
        db.session.query(TransactionEntry).filter_by(id=purchase.id).update(
            {"id": bill.id}, synchronize_session=False,
        )
        db.session.expire_all()

    def test_BOTH_are_named_and_counted(self, app, db, seed_user):
        """A bill named for Food Lion, and a purchase only the envelope finds."""
        groceries = an_envelope(seed_user)
        shop = a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
        )
        bill = a_transaction(seed_user, name="Food Lion club", amount="30.00")
        self._numbered_after(db, shop, bill)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert [(row.kind, row.row_id) for row in held.rows] == [
            (RowKind.TRANSACTION, bill.id), (RowKind.PURCHASE, bill.id),
        ]
        # -30.00 and -50.00.
        assert held.total == Decimal("-80.00")

    def test_a_suggestion_takes_the_PURCHASE_and_not_the_bill(
        self, app, db, seed_user,
    ):
        """Shell's `$50.00` charge is suggested the `$50.00` purchase alone."""
        bought = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
        )
        bill = a_transaction(seed_user, name="Food Lion club", amount="30.00")
        self._numbered_after(db, bought, bill)
        statement = an_import(seed_user)
        shell = _a_swipe(
            seed_user, statement, amount="-50.00", merchant="Shell",
        )
        line = _a_swipe(seed_user, statement, sequence_in_group=1)

        held = _the_fact_for(seed_user, line)

        [unexplained] = held.named_for_merchant
        [taken] = held.suggested_elsewhere
        assert (unexplained.kind, unexplained.row_id) == (
            RowKind.TRANSACTION, bill.id,
        )
        assert (taken.row.kind, taken.row.row_id) == (
            RowKind.PURCHASE, bill.id,
        )
        assert held.suggested_for(unexplained) is None
        assert held.suggested_for(taken.row).line_id == shell.id


class TestTheBoundIsTheDayWindow:
    """The one bound, and it is the pass's own (``DAY_WINDOW``)."""

    def test_a_row_BEYOND_the_window_is_not_found(self, app, db, seed_user):
        """A row the pass would never pair is not one it warns about.

        **The row is asserted to be ON OFFER first**, so that this measures
        the window and not the row's absence from the rows searched (the
        trap ``test_income``'s twin case records).  A purchase is in that set
        on any day since **ruling#4889**; the second line, in the
        bootstrap period, kept the recorded span wide before it.
        """
        later = a_later_period(seed_user)
        start = seed_user["bootstrap_period"].start_date
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description="Food Lion",
            purchased_on=start,
        )
        statement = an_import(seed_user)
        _a_swipe(
            seed_user, statement, amount="-3.33", merchant="Kobo",
            posted_on=start,
        )
        far = start + timedelta(days=DAY_WINDOW + 1)
        assert far >= later.start_date, "the far day must be in a saved period"
        line = _a_swipe(seed_user, statement, posted_on=far, sequence_in_group=1)

        review = review_set(a_scope(seed_user))

        assert logged.id in {row.row_id for row in review.held_rows.unexplained}
        assert _the_fact_for(seed_user, line) is None

    def test_a_row_AT_the_window_s_edge_IS_found(self, app, db, seed_user):
        """The boundary from the other side, so the case above cannot pass
        on a value that returns ``None`` for everything."""
        a_later_period(seed_user)
        start = seed_user["bootstrap_period"].start_date
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="50.00", description="Food Lion",
            purchased_on=start,
        )
        statement = an_import(seed_user)
        # The span-keeping line, for the reason the case above gives.
        _a_swipe(
            seed_user, statement, amount="-3.33", merchant="Kobo",
            posted_on=start,
        )
        line = _a_swipe(
            seed_user, statement, posted_on=start + timedelta(days=DAY_WINDOW),
            sequence_in_group=1,
        )

        assert _the_fact_for(seed_user, line) is not None


class TestARecordCountsOnADayTheStatementsDoNotReach:
    """**ruling#4889**: written down is held, whatever its day; planned is not.

    Each case has ONE recorded line, so the recorded span is that line's day
    alone and the row under test lies outside it.  Bounded by that span, a
    ``$50.00`` purchase dated two days after a ``$54.12`` swipe was not seen,
    and the swipe was filed beside it: ``$104.12`` for one purchase.
    """

    @pytest.mark.parametrize("days_from_the_line", [2, -2])
    def test_a_PURCHASE_dated_outside_the_span_is_held_and_offered(
        self, app, db, seed_user, days_from_the_line,
    ):
        """After the newest line and before the first one.  The MATCH pane
        offers the row too, since that is where the warning sends the owner."""
        day = seed_user["bootstrap_period"].start_date + timedelta(days=5)
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
            purchased_on=day + timedelta(days=days_from_the_line),
        )
        line = _a_swipe(seed_user, an_import(seed_user), posted_on=day)

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert [row.row_id for row in held.rows] == [logged.id]
        assert held.total == Decimal("-50.00")
        scope = a_scope(seed_user)
        review = review_set(scope)
        [offered] = [
            item.line for item in review.creatable
            if item.line.line_id == line.id
        ]
        assert logged.id in {
            row.row_id
            for row in MatchCandidates.of(scope, review, offered).in_period
        }

    def test_a_BILL_marked_paid_after_the_newest_line_is_held(
        self, app, db, seed_user,
    ):
        """Marked paid is a record of money moving, whatever kind the row is."""
        day = seed_user["bootstrap_period"].start_date + timedelta(days=5)
        a_transaction(
            seed_user, name="Food Lion order", amount="50.00",
            status=StatusEnum.DONE, settled_on=day + timedelta(days=2),
        )
        line = _a_swipe(seed_user, an_import(seed_user), posted_on=day)

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert held.total == Decimal("-50.00")

    def test_a_BILL_planned_for_the_next_paycheck_is_not(
        self, app, db, seed_user,
    ):
        """It is two days from the line and inside the window, and still only
        expected: one planned every paycheck would hold back each of its
        merchant's swipes for fourteen days before each."""
        later = a_later_period(seed_user)
        a_transaction(
            seed_user, name="Food Lion Plus", amount="9.99", period=later,
        )
        line = _a_swipe(
            seed_user, an_import(seed_user),
            posted_on=later.start_date - timedelta(days=2),
        )

        assert _the_fact_for(seed_user, line) is None

    def test_that_same_plan_IS_once_the_statements_reach_its_paycheck(
        self, app, db, seed_user,
    ):
        """The control: a second line in the plan's own paycheck, and the bank
        could have shown it.  So it is the span that kept it out above."""
        later = a_later_period(seed_user)
        a_transaction(
            seed_user, name="Food Lion Plus", amount="9.99", period=later,
        )
        statement = an_import(seed_user)
        _a_swipe(
            seed_user, statement, amount="-3.33", merchant="Kobo",
            posted_on=later.start_date,
        )
        line = _a_swipe(
            seed_user, statement, sequence_in_group=1,
            posted_on=later.start_date - timedelta(days=2),
        )

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert held.total == Decimal("-9.99")


class TestWhatIsNotSpendingTheBooksHold:
    """The rows the fact never names, each for its own reason."""

    def test_an_ENVELOPE_named_for_the_merchant_is_not_money_the_books_hold(
        self, app, db, seed_user,
    ):
        """An envelope holding a purchase is not named beside it.

        Both new-envelope forms offer the MERCHANT as the envelope's name,
        so an envelope called ``Food Lion`` holding a ``Food Lion``
        purchase is the ordinary case.  The envelope is worth ``$0.00`` to
        the offer (ruling **R-BAL81**: its purchases are the candidates), so
        it is not a candidate at all, and the purchase is the only money the
        books hold here.  Counted beside it, the fact would say `$100.00`
        for one `$50.00` purchase.
        """
        food_lion = an_envelope(seed_user, name=MERCHANT)
        logged = a_purchase(
            seed_user, food_lion, amount="50.00", description=MERCHANT,
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert [row.row_id for row in held.rows] == [logged.id], (
            "the envelope holding this purchase was named beside it"
        )
        assert held.total == Decimal("-50.00")

    def test_an_EMPTY_envelope_named_for_the_merchant_is_a_plan(
        self, app, db, seed_user,
    ):
        """`$500.00` set aside for Food Lion, and nothing bought yet.

        With no purchase to be worth, the envelope IS a candidate and states
        its own figure, so neither of those keeps it out: that it is an
        envelope still planned does.  Counted, it would hold back every Food
        Lion swipe of the paycheck until the first one was recorded by hand.
        """
        planned = an_envelope(seed_user, name=MERCHANT)
        line = _a_swipe(seed_user, an_import(seed_user))

        assert _offered(seed_user, RowKind.TRANSACTION) == {
            planned.id: Decimal("-500.00"),
        }
        assert _the_fact_for(seed_user, line) is None

    def test_that_same_envelope_marked_PAID_with_no_purchase_is_held(
        self, app, db, seed_user,
    ):
        """The control: marked paid, it records `$60.00` that left the account."""
        paid = a_transaction(
            seed_user, name=MERCHANT, amount="60.00", is_envelope=True,
            status=StatusEnum.DONE,
            settled_on=seed_user["bootstrap_period"].start_date,
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        held = _the_fact_for(seed_user, line)

        assert held is not None
        assert [row.transaction_id for row in held.rows] == [paid.id]
        assert held.total == Decimal("-60.00")

    def test_an_empty_envelope_paid_from_ANOTHER_account_and_REOPENED_is_a_plan(
        self, app, db, seed_user,
    ):
        """A $500.00 Savings envelope paid from Checking, then reopened: not held.

        Checking's statement offers the payment a reopened envelope keeps, with
        no day, rather than the row, which is on Savings (ruling R-CC137).  It
        is still only planned, whichever of the two shapes it is offered in, so
        a $54.12 swipe at the store is not told the books may hold it.  The case
        paid it from the card until ruling#5019 (no door pays an envelope
        from a card).
        """
        envelope = an_envelope(seed_user, name=MERCHANT)
        savings = add_savings(seed_user)
        envelope.account_id = savings.id
        envelope.template.account_id = savings.id
        db.session.flush()
        transaction_service.settle_transaction(
            envelope, tender_account_id=seed_user["account"].id,
        )
        db.session.flush()
        transaction_service.apply_requested_status(
            envelope, ref_cache.status_id(StatusEnum.PROJECTED),
        )
        db.session.flush()
        (payment,) = envelope.covering_movements
        assert (payment.account_id, payment.settled_on) == (
            seed_user["account"].id, None,
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        assert _offered(seed_user, RowKind.SETTLEMENT) == {
            payment.id: Decimal("-500.00"),
        }
        assert _the_fact_for(seed_user, line) is None

    def test_a_card_PAYBACK_named_for_the_merchant_is_not(
        self, app, db, seed_user,
    ):
        """What a payback is worth is the card spending it repays.

        ``CC Payback: Food Lion`` names the merchant and is money leaving in
        the paycheck the line falls in, and the swipe it repays went on the
        card.  A checking swipe is never that money in another shape.
        """
        envelope = an_envelope(seed_user, name=MERCHANT)
        later = a_later_period(seed_user)
        payback = payback_row_of(
            db.session, seed_user, envelope, Decimal("60.00"),
            seed_user["bootstrap_period"].start_date,
        )
        line = _a_swipe(
            seed_user, an_import(seed_user), posted_on=later.start_date,
        )

        assert MERCHANT in payback.name
        assert _offered(seed_user, RowKind.TRANSACTION) == {
            payback.id: Decimal("-60.00"),
        }
        assert _the_fact_for(seed_user, line) is None

    def test_an_ARRIVING_row_is_not_spending(self, app, db, seed_user):
        """A ``Food Lion`` refund is money arriving: the other fact's."""
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="-20.00", description="Food Lion",
        )
        line = _a_swipe(seed_user, an_import(seed_user))

        assert _the_fact_for(seed_user, line) is None

    def test_a_row_a_PROPOSAL_claims_is_not_asked_about(
        self, app, db, seed_user,
    ):
        """The false-positive control: an exact match is the proposer's.

        A `$54.12` ``Food Lion`` purchase and a `$54.12` line are paired by
        the exact tier, so that line is not creatable at all and the row is
        spoken for; a second Food Lion swipe finds nothing, because the only
        row named for its merchant is already explained.

        The envelope's second purchase, ``Kobo``, is the control: it names
        another merchant and stays unexplained, so the fact's silence is about
        what each row is named and not about an empty list.
        """
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="54.12", description="Food Lion",
        )
        a_purchase(seed_user, groceries, amount="30.00", description="Kobo")
        statement = an_import(seed_user)
        exact = _a_swipe(seed_user, statement, amount="-54.12")
        other = _a_swipe(
            seed_user, statement, amount="-10.89", sequence_in_group=1,
        )

        review = review_set(a_scope(seed_user))

        [proposal] = [
            p for p in review.proposals
            if exact.id in {line.line_id for line in p.lines}
        ]
        assert [row.label for row in proposal.rows] == ["Groceries: Food Lion"]
        assert _the_fact_for(seed_user, other) is None

    def test_a_bill_whose_label_does_NOT_name_the_merchant_is_the_known_limit(
        self, app, db, seed_user,
    ):
        """``Car insurance`` against a GEICO line, no rule: nothing fires.

        Pinned because the ruling states it: such a bill is caught only by
        the near tier's 0.5% bound (**R-GD(b)**), and a period-wide amount-
        blind bill list was the rejected shape that warns on every swipe.
        """
        a_transaction(seed_user, name="Car insurance", amount="100.00")
        line = _a_swipe(
            seed_user, an_import(seed_user), amount="-101.37",
            merchant="GEICO",
        )

        assert _the_fact_for(seed_user, line) is None


class TestTheScreenAndTheDoorReadOneValue:
    """Finding **N-359**'s rule, one direction over."""

    def test_the_withheld_sentence_IS_the_fact_s_own_clause(
        self, app, db, seed_user,
    ):
        """Under a rule, the verdict quotes the value the card carries."""
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="50.00", description="Food Lion",
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(seed_user, an_import(seed_user))

        review = review_set(a_scope(seed_user))
        [item] = [c for c in review.creatable if c.line.line_id == line.id]

        assert item.verdict is not None
        assert item.verdict.withheld == item.already_held.why_it_could_double_count
        assert item.already_held.why_it_could_double_count in item.warning


class TestARefundIsAskedTheChargesOwnQuestion:
    """Ruling#5151: the same test with the sign turned.

    A refund a rule claims files as a negative purchase in that envelope
    (ruling **R-II**), so it is looked for where a charge is: by the store's
    name, and in the envelope the rule names.  Until then it was asked for any
    money arriving in its own paycheck, which missed a refund logged in the
    paycheck before and stopped for a paycheck that was no refund.
    """

    @pytest.mark.parametrize("called, found", [
        (MERCHANT, "named for Food Lion"),
        ("returned the grill", "inside Groceries"),
    ])
    def test_a_refund_logged_in_the_paycheck_BEFORE_is_found(
        self, app, db, seed_user, called, found,
    ):
        """`$18.06` written down on a paycheck's last day; `$20.00` arrives in
        the next one, whose own Groceries envelope the rule files into."""
        later = a_later_period(seed_user)
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="-18.06", description=called,
            purchased_on=later.start_date - timedelta(days=1),
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        refund = _a_swipe(
            seed_user, an_import(seed_user), amount="20.00",
            posted_on=later.start_date + timedelta(days=1),
        )

        held = _the_fact_for(seed_user, refund)

        assert held is not None
        assert [row.row_id for row in held.rows] == [logged.id]
        assert held.total == Decimal("18.06")
        assert held.which == "arriving that no bank line explains"
        assert found in held.why_it_could_double_count

    def test_a_paycheck_is_not_a_refund(self, app, db, seed_user):
        """Money arriving that is neither named for the store nor in the
        envelope, at a figure the refund covers."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        interest = a_transaction(
            seed_user, name="Interest", amount="15.00", income=True,
        )
        refund = _a_swipe(seed_user, an_import(seed_user), amount="20.00")

        review = review_set(a_scope(seed_user))
        assert interest.id in {
            row.transaction_id for row in review.held_rows.unexplained
        }
        assert _the_fact_for(seed_user, refund) is None

    def test_a_CHARGE_in_the_envelope_is_not_the_refund(
        self, app, db, seed_user,
    ):
        """The direction: a `$20.00` purchase from the store left the account."""
        groceries = an_envelope(seed_user)
        a_purchase(
            seed_user, groceries, amount="21.40", description=MERCHANT,
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        refund = _a_swipe(seed_user, an_import(seed_user), amount="20.00")

        assert _the_fact_for(seed_user, refund) is None


class TestARuleThatCannotFileHereStillNamesItsEnvelope:
    """The rule's envelope is searched where this paycheck has none to take it.

    The merchant files in Groceries and the line's own paycheck holds no
    Groceries row, so the rule files nothing and the owner would pick some
    other envelope by hand.  The purchase they logged is in LAST paycheck's
    Groceries.
    """

    def test_the_purchase_logged_in_it_is_found(self, app, db, seed_user):
        """``weekly shop``, which no name reaches."""
        later = a_later_period(seed_user)
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
            purchased_on=later.start_date - timedelta(days=1),
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_swipe(
            seed_user, an_import(seed_user),
            posted_on=later.start_date + timedelta(days=1),
        )

        [item] = [
            item for item in review_set(a_scope(seed_user)).creatable
            if item.line.line_id == line.id
        ]

        assert item.placement.unresolved_reason is not None, (
            "the case is about a rule that files nothing here"
        )
        assert item.already_held is not None
        assert [row.row_id for row in item.already_held.rows] == [logged.id]
        assert "inside Groceries" in (
            item.already_held.why_it_could_double_count
        )
