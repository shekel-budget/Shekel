"""A bank line asked about against the rows on the owner's OTHER accounts (step#5197).

Which rows those are is ``test_rows_on_other_accounts``' subject.  Here is what
asks about them and on what evidence: ADD, a deposit, TRANSFER, and a merchant's
rule filing by itself at import.

**The shape that counts money twice.**  A $50.00 shop in Groceries is logged as
paid from Checking, which the form opens on, and the card's file brings its
$54.12.  Both are in one envelope, so added unasked Groceries shows $104.12
for one shop.

**What must NOT ask is half of the subject.**  Money arriving in another
account is mostly that account's own, so a deposit is asked about a row there
only by name or at exactly the bank's amount.

The seeded bootstrap paycheck runs 2024-01-05 to 2024-01-18.  The figures and
the names are made up.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from app.services.statement_match import (
    Consent,
    IncomeCreation,
    PurchaseCreation,
    ReviewedBatch,
    apply_reviewed,
    as_reviewed,
    file_new_swipes,
    review_set,
)
from app.services.statement_match._held_transfers import held_for_transfer
from app.services.statement_match._pairing import (  # pylint: disable=protected-access
    DAY_WINDOW,
)
from app.services.statement_match._reconcile import (  # pylint: disable=protected-access
    _unexamined,
)
from tests._cards import add_card, add_savings
from tests._test_helpers import typed

from ._builders import (
    a_bank_line,
    a_later_period,
    a_purchase,
    a_rule,
    a_scope,
    a_transaction,
    an_envelope,
    an_import,
    an_unpriced_bill,
    answered,
    as_shown,
)
from .test_transfer._helpers import make, transfers_of

MERCHANT = "Food Lion"

#: What Capital One calls cash back, which its own source alone is read for.
_CASH_BACK = "CREDIT-CASH BACK REWARD"

#: The day of every line and row here that does not say otherwise.
_DAY = date(2024, 1, 10)

#: Each account a statement can be for, or a row be written down on.
_ACCOUNTS = {
    "checking": lambda seed_user: seed_user["account"],
    "card": lambda seed_user: add_card(seed_user, "Everyday Card"),
    "savings": lambda seed_user: add_savings(seed_user, "Rainy Day"),
}


@pytest.fixture(name="card")
def _card(app, seed_user):  # pylint: disable=unused-argument
    """The owner's credit card, whose statement most of these lines are on."""
    return add_card(seed_user, "Everyday Card")


@pytest.fixture(name="groceries")
def _groceries(app, seed_user):  # pylint: disable=unused-argument
    """Groceries, on Checking, where a card's charge is filed too."""
    return an_envelope(seed_user)


def _a_line(seed_user, account, *, amount="-54.12", merchant=MERCHANT, **more):
    """Stage one line of *account*'s statement, a $54.12 Food Lion charge by default."""
    return a_bank_line(
        seed_user, more.pop("statement", None) or an_import(seed_user, account),
        amount=amount, merchant=merchant,
        posted_on=more.pop("posted_on", _DAY),
        description=f"POINT OF SALE ({merchant})", **more,
    )


def _capital_ones(seed_user, card):
    """Stage an import of *card*'s own file, whose cash back is known by its name."""
    return an_import(
        seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )


def _held(seed_user, account, line):
    """Return what the pass says the books may already hold *line* as, or ``None``.

    Raises:
        AssertionError: When neither ADD door would take the line, which a
            line with a suggestion of its own looks like: ``None`` would then
            say nothing about what is held.
    """
    review = review_set(a_scope(seed_user, account))
    for item in (*review.creatable, *review.recordable_inflows):
        if item.line.line_id == line.id:
            return item.already_held
    raise AssertionError(f"no ADD door takes line {line.id} in this pass")


def _found(held):
    """Return the rows found on other accounts as ``[(kind's id, figure, account)]``."""
    return [] if held is None else [
        (one.row.row_id, one.row.cash_amount, one.account_name)
        for one in held.on_other_accounts
    ]


def _press(seed_user, account, *creations, incomes=()):
    """Apply one pass over *account* exactly as submitted, answering for nothing."""
    return apply_reviewed(
        ReviewedBatch(
            transfers=(), consent=Consent.TICKED, matches=(), skips=(),
            creations=tuple(creations), incomes=tuple(incomes),
        ),
        a_scope(seed_user, account),
    )


def _into(envelope, line):
    """Return the ADD filing *line* in *envelope*, nothing answered."""
    return PurchaseCreation(
        line_id=line.id, transaction_id=envelope.id,
        reviewed_line=as_shown(line),
    )


def _spent_in(envelope):
    """Return each purchase in *envelope* as ``(figure, account id)``, smallest first."""
    db.session.flush()
    db.session.expire_all()
    return sorted(
        (entry.amount, entry.account_id)
        for entry in db.session.query(TransactionEntry).filter_by(
            transaction_id=envelope.id,
        )
    )


def _refusal(outcome):
    """Return the one refusal of a pass that did nothing else."""
    assert outcome.applied == (), outcome.applied
    [refusal] = outcome.refused
    return refusal.reason


class TestOneShopOnTwoAccounts:
    """$50.00 written down on one account, $54.12 at the bank on the other: one shop."""

    @pytest.mark.parametrize(("statement_on", "written_on"), [
        ("card", "checking"),
        ("checking", "card"),
        ("checking", "savings"),
    ])
    def test_ADD_is_refused_until_the_owner_says_it_is_separate(
        self, app, db, seed_user, groceries, statement_on, written_on,
    ):
        """Refused, Groceries holds $50.00; said to be separate, $104.12."""
        own = _ACCOUNTS[statement_on](seed_user)
        other = _ACCOUNTS[written_on](seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
            purchased_on=_DAY, account=other,
        )
        line = _a_line(seed_user, own)
        db.session.commit()
        written = [(Decimal("50.00"), other.id)]

        held = _held(seed_user, own, line)
        reason = _refusal(_press(seed_user, own, _into(groceries, line)))

        assert _found(held) == [(logged.id, Decimal("-50.00"), other.name)]
        assert held.named_for_merchant == held.inside_destination == ()
        assert (len(held.rows), held.total) == (1, Decimal("-50.00"))
        assert "your records already hold $50.00 leaving" in reason
        assert _spent_in(groceries) == written

        separate = answered(a_scope(seed_user, own), _into(groceries, line))
        assert _press(seed_user, own, *separate).recorded_count == 1
        assert _spent_in(groceries) == [
            *written, (Decimal("54.12"), own.id),
        ]

    @pytest.mark.parametrize(("statement_on", "written_on"), [
        ("card", "checking"),
        ("checking", "card"),
    ])
    def test_a_rule_does_not_file_it_as_the_file_is_imported(
        self, app, db, seed_user, groceries, statement_on, written_on,
    ):
        """The Food Lion rule waits; the Shell rule beside it files $30.00.

        The Shell charge is what says the door is open: nothing filed at all
        would look the same as the Food Lion charge being held back.
        """
        own = _ACCOUNTS[statement_on](seed_user)
        other = _ACCOUNTS[written_on](seed_user)
        gas = an_envelope(seed_user, name="Gas")
        a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
            purchased_on=_DAY, account=other,
        )
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id, account=own,
        )
        a_rule(seed_user, "Shell", template_id=gas.template_id, account=own)
        statement = an_import(seed_user, own)
        held_back = _a_line(seed_user, own, statement=statement)
        _a_line(
            seed_user, own, statement=statement, amount="-30.00",
            merchant="Shell",
        )
        db.session.commit()

        filing = file_new_swipes(a_scope(seed_user, own), statement.id)

        assert filing.filed_count == 1, filing.outcome.refused
        assert _spent_in(gas) == [(Decimal("30.00"), own.id)]
        assert _spent_in(groceries) == [(Decimal("50.00"), other.id)]
        [withheld] = filing.withheld
        assert withheld.line.line_id == held_back.id
        assert (
            f"your records already hold $50.00 leaving that no bank line "
            f"explains, on {other.name}, so recording it automatically could "
            f"count the same money twice"
        ) in withheld.reason

    def test_one_answer_covers_the_rows_on_BOTH_accounts(
        self, app, db, seed_user, card, groceries,
    ):
        """$12.00 on the card and $50.00 on Checking: $62.00, and both are answered for."""
        here = a_purchase(
            seed_user, groceries, amount="12.00", description=MERCHANT,
            purchased_on=_DAY, account=card,
        )
        there = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
            purchased_on=_DAY,
        )
        line = _a_line(seed_user, card)
        db.session.commit()

        held = _held(seed_user, card, line)

        assert [row.row_id for row in held.rows] == [here.id, there.id]
        assert held.total == Decimal("-62.00")
        own_row, other_row = (as_reviewed(row) for row in held.rows)
        assert not held.is_answered_by(frozenset({own_row}))
        assert not held.is_answered_by(frozenset({other_row}))
        assert held.is_answered_by(frozenset({own_row, other_row}))

    @pytest.mark.parametrize("edit", [
        {"figure": typed(Decimal("51.00"))},
        {"description": "Food Lion, big shop"},
    ])
    def test_a_row_edited_since_the_page_was_drawn_is_asked_about_again(
        self, app, db, seed_user, card, groceries, edit,
    ):
        """Its figure, or only its words: the box was ticked about the old row."""
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
            purchased_on=_DAY,
        )
        line = _a_line(seed_user, card)
        db.session.commit()
        [sent] = answered(a_scope(seed_user, card), _into(groceries, line))
        entry_service.update_entry(logged.id, seed_user["user"].id, **edit)
        db.session.commit()
        before = _spent_in(groceries)

        reason = _refusal(_press(seed_user, card, sent))

        assert "your records now hold" in reason
        assert _spent_in(groceries) == before
        again = answered(a_scope(seed_user, card), sent)
        assert _press(seed_user, card, *again).recorded_count == 1


class TestWhatCountsForACharge:
    """The merchant's name, the envelope, or the bank's exact amount."""

    def test_a_purchase_in_the_RULES_envelope_counts_whatever_it_is_called(
        self, app, db, seed_user, card, groceries,
    ):
        """``weekly shop`` at $150.00 in Groceries counts; the one in Pets does not."""
        pets = an_envelope(seed_user, name="Pets")
        shop = a_purchase(
            seed_user, groceries, amount="150.00", description="weekly shop",
            purchased_on=_DAY,
        )
        a_purchase(
            seed_user, pets, amount="150.00", description="weekly shop",
            purchased_on=_DAY,
        )
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id, account=card,
        )
        line = _a_line(seed_user, card)

        assert _found(_held(seed_user, card, line)) == [
            (shop.id, Decimal("-150.00"), seed_user["account"].name),
        ]

    def test_the_envelope_PICKED_is_looked_in(
        self, app, db, seed_user, card, groceries,
    ):
        """No rule and no name: nothing is asked until Groceries is picked."""
        shop = a_purchase(
            seed_user, groceries, amount="150.00", description="weekly shop",
            purchased_on=_DAY,
        )
        pets = an_envelope(seed_user, name="Pets")
        line = _a_line(seed_user, card)

        review = review_set(a_scope(seed_user, card))

        assert _held(seed_user, card, line) is None
        assert review.held_if_added(_into(pets, line)) is None
        assert _found(review.held_if_added(_into(groceries, line))) == [
            (shop.id, Decimal("-150.00"), seed_user["account"].name),
        ]

    @pytest.mark.parametrize(("written", "asked"), [
        ("54.12", True), ("54.11", False), ("54.13", False),
    ])
    @pytest.mark.parametrize("kind", ["purchase", "paid bill", "planned bill"])
    def test_the_banks_EXACT_amount_counts_with_no_name_in_common(
        self, app, db, seed_user, card, kind, written, asked,
    ):
        """To the cent, and a cent either way is not it: recorded or only planned."""
        if kind == "purchase":
            row = a_purchase(
                seed_user, an_envelope(seed_user, name="Pets"), amount=written,
                description="weekly shop", purchased_on=_DAY,
            )
        elif kind == "paid bill":
            [row] = a_transaction(
                seed_user, name="Club dues", amount=written,
                status=StatusEnum.DONE, settled_on=_DAY,
            ).covering_movements
        else:
            row = a_transaction(seed_user, name="Club dues", amount=written)
        line = _a_line(seed_user, card)

        assert _found(_held(seed_user, card, line)) == ([
            (row.id, -Decimal(written), seed_user["account"].name),
        ] if asked else [])

    def test_a_planned_BILL_named_for_the_merchant_counts_at_any_figure(
        self, app, db, seed_user, card,
    ):
        """A $30.00 club bill planned on Checking, for the card's $54.12."""
        bill = a_transaction(seed_user, name="Food Lion club", amount="30.00")
        line = _a_line(seed_user, card)

        assert _found(_held(seed_user, card, line)) == [
            (bill.id, Decimal("-30.00"), seed_user["account"].name),
        ]

    def test_a_REFUND_is_asked_about_as_a_charge_is(
        self, app, db, seed_user, card, groceries,
    ):
        """$18.06 returned, logged on Checking; $20.00 back on the card: one refund."""
        refund = a_purchase(
            seed_user, groceries, amount="-18.06", description="returned",
            purchased_on=_DAY,
        )
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id, account=card,
        )
        line = _a_line(seed_user, card, amount="20.00")

        held = _held(seed_user, card, line)

        assert _found(held) == [
            (refund.id, Decimal("18.06"), seed_user["account"].name),
        ]
        assert held.total == Decimal("18.06")

    @pytest.mark.parametrize("why_not", [
        "it moves the other way",
        "it is an envelope still planned",
        "it is too far away",
    ])
    def test_a_row_that_could_not_be_the_line_does_not_count(
        self, app, db, seed_user, card, groceries, why_not,
    ):
        """Each names the merchant and is at $54.12, and none could be this charge.

        The row is asserted to be among those read first: a row that is not
        there at all would pass whatever the test asked of it.
        """
        a_later_period(seed_user)
        if why_not == "it is an envelope still planned":
            a_transaction(
                seed_user, name=MERCHANT, amount="54.12", is_envelope=True,
            )
        else:
            a_purchase(
                seed_user, groceries, description=MERCHANT,
                amount=(
                    "-54.12" if why_not == "it moves the other way" else "54.12"
                ),
                purchased_on=(
                    _DAY + timedelta(days=DAY_WINDOW + 1)
                    if why_not == "it is too far away" else _DAY
                ),
            )
        line = _a_line(seed_user, card)

        read = review_set(a_scope(seed_user, card)).held_rows.on_other_accounts
        assert MERCHANT in {one.row.name.split(": ")[-1] for one in read}
        assert _held(seed_user, card, line) is None


class TestWhatCountsForADeposit:
    """The payer's name or the bank's exact amount, and never any arriving row."""

    @pytest.mark.parametrize("written_on", ["checking", "savings"])
    def test_another_accounts_INTEREST_is_its_own(
        self, app, db, seed_user, written_on,
    ):
        """A $15.00 dividend on Checking beside $0.23 of interest received.

        On Checking itself the $0.23 is asked about, because no rule says what
        the $15.00 is; on Rainy Day it is not.
        """
        other = _ACCOUNTS[written_on](seed_user)
        a_transaction(
            seed_user, name="Interest", amount="0.23", income=True,
            status=StatusEnum.RECEIVED, settled_on=_DAY, account=other,
        )
        line = _a_line(
            seed_user, seed_user["account"], amount="15.00",
            merchant="Some Fund",
        )

        held = _held(seed_user, seed_user["account"], line)

        if written_on == "checking":
            assert held.total == Decimal("0.23")
            assert held.on_other_accounts == ()
        else:
            assert held is None

    @pytest.mark.parametrize(("name", "amount", "asked"), [
        ("Interest", "15.00", True),
        ("Interest", "14.99", False),
        ("Some Fund payout", "12.00", True),
    ])
    def test_the_exact_amount_and_the_payers_name_each_count(
        self, app, db, seed_user, name, amount, asked,
    ):
        """$15.00 from Some Fund: at $15.00, and at $12.00 under its name."""
        savings = _ACCOUNTS["savings"](seed_user)
        [received] = a_transaction(
            seed_user, name=name, amount=amount, income=True,
            status=StatusEnum.RECEIVED, settled_on=_DAY, account=savings,
        ).covering_movements
        line = _a_line(
            seed_user, seed_user["account"], amount="15.00",
            merchant="Some Fund",
        )

        assert _found(_held(seed_user, seed_user["account"], line)) == ([
            (received.id, Decimal(amount), savings.name),
        ] if asked else [])

    @pytest.mark.parametrize("paid", [True, False])
    def test_CASH_BACK_on_a_card_is_not_a_paycheck_on_checking(
        self, app, db, seed_user, card, paid,
    ):
        """$25.00 back on the card, and a $2,000.00 paycheck received or planned.

        No rule says what the cash back is, which is when any row arriving on
        the CARD would be asked about.
        """
        a_transaction(
            seed_user, name="Salary", amount="2000.00", income=True,
            status=StatusEnum.RECEIVED if paid else StatusEnum.PROJECTED,
            settled_on=_DAY if paid else None,
        )
        line = _a_line(
            seed_user, card, amount="25.00", merchant=_CASH_BACK,
            statement=_capital_ones(seed_user, card),
        )

        review = review_set(a_scope(seed_user, card))

        assert [
            one.row.cash_amount for one in review.held_rows.on_other_accounts
        ] == [Decimal("2000.00")]
        [cash_back] = review.recordable_inflows
        assert cash_back.line.line_id == line.id
        assert cash_back.already_held is None

    def test_a_deposit_written_down_elsewhere_is_refused_and_a_rule_waits(
        self, app, db, seed_user,
    ):
        """$300.00 received on Rainy Day and Checking's $312.00 from the same payer.

        By hand it is refused until it is answered for; the payer's rule files
        a $40.00 deposit from another payer and not this one.
        """
        savings = _ACCOUNTS["savings"](seed_user)
        a_transaction(
            seed_user, name="Acme refund", amount="300.00", income=True,
            status=StatusEnum.RECEIVED, settled_on=_DAY, account=savings,
        )
        for payer in ("Acme", "Beta"):
            a_rule(
                seed_user, payer,
                income_category_id=seed_user["categories"]["Salary"].id,
            )
        statement = an_import(seed_user)
        line = _a_line(
            seed_user, seed_user["account"], statement=statement,
            amount="312.00", merchant="Acme",
        )
        _a_line(
            seed_user, seed_user["account"], statement=statement,
            amount="40.00", merchant="Beta",
        )
        db.session.commit()

        filing = file_new_swipes(a_scope(seed_user), statement.id)

        assert (filing.filed_count, filing.filed_total) == (1, Decimal("40.00"))
        [withheld] = filing.withheld
        assert withheld.line.line_id == line.id
        assert "already hold $300.00 arriving" in withheld.reason
        assert f"on {savings.name}" in withheld.reason

        deposit = IncomeCreation(line_id=line.id, reviewed_line=as_shown(line))
        reason = _refusal(
            _press(seed_user, seed_user["account"], incomes=(deposit,)),
        )
        assert "already hold $300.00 arriving" in reason
        separate = answered(a_scope(seed_user), deposit)
        assert _press(
            seed_user, seed_user["account"], incomes=separate,
        ).deposited_count == 1


class TestWhatCountsForATransfer:
    """The merchant's name and nothing else (ruling#5461)."""

    def test_a_row_NAMED_for_it_is_asked_about_and_answered_for(
        self, app, db, seed_user, card,
    ):
        """$480.00 "Capital One payment" on Rainy Day, $500.00 leaving Checking."""
        savings = _ACCOUNTS["savings"](seed_user)
        [paid] = a_transaction(
            seed_user, name="Capital One payment", amount="480.00",
            status=StatusEnum.DONE, settled_on=_DAY, account=savings,
        ).covering_movements
        line = _a_line(
            seed_user, seed_user["account"], amount="-500.00",
            merchant="Capital One",
        )
        db.session.commit()
        review = review_set(a_scope(seed_user))
        held = held_for_transfer(
            review, review.card_subject(line.id).line, card,
        )

        assert _found(held) == [(paid.id, Decimal("-480.00"), savings.name)]
        with pytest.raises(ValidationError, match=r"already hold \$480\.00 leaving"):
            make(seed_user, line, card)
        db.session.rollback()
        assert transfers_of(seed_user) == []

        make(
            seed_user, line, card,
            separate_from=frozenset(as_reviewed(row) for row in held.rows),
        )
        assert len(transfers_of(seed_user)) == 1

    def test_the_exact_AMOUNT_alone_is_not(
        self, app, db, seed_user, card,
    ):
        """$500.00 of rent from Rainy Day, the day $500.00 went to the card."""
        a_transaction(
            seed_user, name="Rent", amount="500.00", status=StatusEnum.DONE,
            settled_on=_DAY, account=_ACCOUNTS["savings"](seed_user),
        )
        line = _a_line(
            seed_user, seed_user["account"], amount="-500.00",
            merchant="Capital One",
        )

        read = review_set(a_scope(seed_user)).held_rows.on_other_accounts
        assert [one.row.cash_amount for one in read] == [Decimal("-500.00")]
        make(seed_user, line, card)
        assert len(transfers_of(seed_user)) == 1


class TestARowElsewhereThatNothingCanPrice:
    """It could be the line's money and no figure says so, so no rule files past it."""

    @pytest.mark.parametrize("unpriced", [True, False])
    def test_it_stops_every_rule_and_no_press(
        self, app, db, seed_user, card, groceries, unpriced,
    ):
        """A bill on Checking with no price stated, over a card's charge and its cash back.

        Without the bill both rules file: $54.12 spent and $25.00 back.  With
        it both wait, and pressing ADD on the charge still records it.
        """
        if unpriced:
            an_unpriced_bill(seed_user, seed_user["account"])
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id, account=card,
        )
        a_rule(
            seed_user, _CASH_BACK, account=card,
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        statement = _capital_ones(seed_user, card)
        charge = _a_line(seed_user, card, statement=statement)
        _a_line(
            seed_user, card, statement=statement, amount="25.00",
            merchant=_CASH_BACK,
        )
        db.session.commit()
        said = (
            "1 row(s) on your other accounts could not be priced, so the app "
            "could not compare them against this line"
        )
        panel = _unexamined(review_set(a_scope(seed_user, card)))

        filing = file_new_swipes(a_scope(seed_user, card), statement.id)

        if not unpriced:
            assert (filing.filed_count, filing.withheld) == (2, ())
            assert panel == ()
            return
        assert filing.filed_count == 0
        assert [said in one.reason for one in filing.withheld] == [True, True]
        assert panel == (
            "1 of the rows on your other accounts could not be priced, so the "
            "app could not check whether a line here is one of them.",
        )
        assert _press(
            seed_user, card, _into(groceries, charge),
        ).recorded_count == 1
