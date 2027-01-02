"""Money coming in on a credit card: a payment, a refund or cash back, never income.

task#5052 of ``bank_import:X-hf`` (card step#1242), ruling#5048.
Every unclaimed line of money coming in was offered as income, on a card as on
Checking.  On a card that is wrong three ways: a payment is the transfer that
paid it, a refund goes back into the envelope it was spent from, and cash back
is a credit on the card.  What tells them apart is the card's own statement, by
the names Capital One gives a payment and cash back.

The figures and the store are made up; the payment and cash back names are the
bank's own words.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum, TxnTypeEnum
from app import ref_cache
from app.exceptions import ValidationError
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.statement_match._waiting import Standing
from app.services.statement_match import (
    CreationBar,
    IncomeCreation,
    PurchaseCreation,
    RuleAnswer,
    file_new_swipes,
    merchant_directory,
    review_set,
    skip_line,
    state_rules,
    AddAct,
    awaiting_review_count,
)
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_events, event
from tests._filed_lines import add_income, add_purchase
from tests._ledger_rows import a_transaction
from tests._match_submission import a_submission
from tests._review_pass import a_scope, an_answers
from tests._statement_rows import a_bank_line, a_rule, a_statement, an_import
from tests._test_helpers import (
    a_later_period,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
    money_of,
)

from ._the_page import only_line, waiting

#: Capital One's own names, off the three real files.
_PAYMENT = "CAPITAL ONE MOBILE PYMT"
_CASH_BACK = ("CASH BACK", "CREDIT-CASH BACK REWARD")
_STORE = "Corner Market"

#: What the Groceries envelope plans, and what the card is opened owing.
_BUDGET = Decimal("200.00")
_OWED = Decimal("-800.00")


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _money_in(seed_user, card, merchant, amount, *, statement=None):
    """Stage and commit one line of money coming in on *card*'s OFX statement."""
    line = a_bank_line(
        seed_user,
        statement or an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=_day(seed_user),
        description=merchant, merchant=merchant,
    )
    db.session.commit()
    return line


def _paid(seed_user, card, amount="800.00"):
    """Plan a payment of *amount* from Checking to *card*."""
    transfer = create_transfer(
        seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
        amount=Decimal(amount),
    )
    db.session.commit()
    return transfer


def _groceries(seed_user):
    """The recurring Groceries envelope on Checking."""
    envelope = a_transaction(
        seed_user, name="Groceries", amount=str(_BUDGET), is_envelope=True,
    )
    db.session.commit()
    return envelope


def _balance(seed_user, account):
    """Return what the books say *account* holds two days after the line."""
    day = _day(seed_user, 7)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _income_rows():
    """Return every income row the app holds, on any account."""
    return db.session.query(Transaction).filter(
        Transaction.transaction_type_id
        == ref_cache.txn_type_id(TxnTypeEnum.INCOME),
    ).all()


def _record_as_income(seed_user, card, line):
    """Send *line* to the income door."""
    return add_income(
        seed_user, IncomeCreation(line_id=line.id), account=card,
    )


def _record_as_purchase(seed_user, card, line, **destination):
    """Send *line* to the purchase door."""
    return add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, **destination),
        account=card,
    )


def _other_ends(line):
    """Return the accounts *line*'s Transfer offers, whichever way the money went."""
    return [end.account_id for end in line.choices.transfer.accounts]


def _told_to_match(seed_user, card, line):
    """Return *line* as the page holds it, and the amounts of the transfers it is told to match.

    Those head the list of what the line could be.
    """
    (only,) = [
        one for one in waiting(seed_user, card).lines if one.line.line_id == line.id
    ]
    review = review_set(a_scope(seed_user, card))
    return only, [row.cash_amount for row in review.transfers_named_to(only.line)]


class TestAPaymentIsItsTransfer:
    """An $800.00 payment, $800.00 owed."""

    def test_it_is_proposed_and_the_match_settles_both_sides(self, seed_user, card):
        """The card 800 -> 0, Checking down 800, and no income anywhere."""
        checking = seed_user["account"]
        transfer = _paid(seed_user, card)
        line = _money_in(seed_user, card, _PAYMENT, "800.00")
        held = _balance(seed_user, checking)
        assert _balance(seed_user, card) == _OWED

        suggested = only_line(seed_user, card).suggested
        assert [row.transfer_id for row in suggested.proposal.rows] == [transfer.id]
        assert not suggested.asks

        scope = a_scope(seed_user, card)
        statement_match.accept_match(
            a_submission(scope, line=line, transfers=[transfer]), scope, filed_at_import=False,
        )
        db.session.commit()

        assert transfer.status.is_settled
        assert _balance(seed_user, card) == Decimal("0.00")
        assert _balance(seed_user, checking) == held - Decimal("800.00")
        assert _income_rows() == EMPTY_LIST
        assert review_set(a_scope(seed_user, card)).unmatched == EMPTY_TUPLE

    def test_with_no_transfer_it_says_to_make_one_and_offers_checking(self, seed_user, card):
        """It needs him, nothing records it as a purchase, and Transfer makes its transfer.

        *It said to add the transfer by hand first, while TRANSFER had no
        door* (task#5274 of step#5047, the developer's word 2026-12-21).
        """
        line = _money_in(seed_user, card, _PAYMENT, "800.00")

        review = review_set(a_scope(seed_user, card))
        assert [item.line.line_id for item in review.add_shut] == [line.id]
        assert review.recordable_inflows == EMPTY_TUPLE
        assert review.creatable == EMPTY_TUPLE
        assert review.parked == EMPTY_TUPLE

        only = only_line(seed_user, card)
        assert only.standing is Standing.UNANSWERED
        assert only.suggested is None
        assert only.choices.adding is None
        (reason,) = only.choices.reasons
        assert "add it first" not in reason
        assert "press Transfer and pick the account" in reason
        # Money ARRIVING on the card came from Checking, the one other
        # account, which a transfer may leave.
        assert only.choices.transfer.arriving
        assert _other_ends(only) == [seed_user["account"].id]

    def test_a_transfer_of_another_amount_is_there_to_match_by_hand(self, seed_user, card):
        """$750.00 planned and $800.00 paid: nothing suggested, and it heads the list."""
        planned = _paid(seed_user, card, "750.00")
        _money_in(seed_user, card, _PAYMENT, "800.00")

        only = only_line(seed_user, card)

        assert only.suggested is None
        assert only.choices.on_the_grid
        assert [
            row.transfer_id
            for row in review_set(a_scope(seed_user, card)).transfers_named_to(only.line)
        ] == [planned.id]

    def test_a_transfer_beyond_the_pairing_window_is_not_offered_as_it(
        self, seed_user, card, seed_periods,
    ):
        """A transfer in that does not fit THIS line does not head its list.

        task#5274: a line is told to be matched to a transfer that fits it,
        not to any transfer in that the page holds.  $800.00 planned for
        January 2 and the bank's $800.00 on February 13 are 42 days apart,
        past the 14-day window; the case above is the control inside it.

        **The January purchase is what makes this grade the window**: the
        rows a card's pass holds are bounded to the days its statement's
        lines span (``_reads._held_rows``), so with the payment alone the
        transfer was never held at all, and the case passed with the window
        test deleted (mutation, 2026-12-21).
        """
        create_transfer(
            seed_user, seed_user["account"], card, seed_periods[0],
            amount=Decimal("800.00"), due_date=seed_periods[0].start_date,
        )
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        a_bank_line(
            seed_user, statement, amount="-35.00",
            posted_on=seed_periods[0].start_date,
            description=_STORE, merchant=_STORE,
        )
        payment = a_bank_line(
            seed_user, statement, amount="800.00",
            posted_on=seed_periods[3].start_date,
            description=_PAYMENT, merchant=_PAYMENT,
        )
        db.session.commit()

        only, named = _told_to_match(seed_user, card, payment)

        assert only.suggested is None
        assert named == EMPTY_LIST

    @pytest.mark.parametrize("income", (False, True))
    def test_a_row_that_is_not_a_transfer_in_does_not_read_as_one(self, seed_user, card, income):
        """A planned fee or redemption is in the list, and he is not told it is the payment."""
        a_transaction(
            seed_user, name="Planned on the card", amount="95.00",
            account=card, income=income,
        )
        line = _money_in(seed_user, card, _PAYMENT, "800.00")

        only, named = _told_to_match(seed_user, card, line)

        assert only.choices.on_the_grid
        assert named == EMPTY_LIST

    @pytest.mark.parametrize("door", ("income", "purchase"))
    def test_both_create_doors_refuse_it_and_write_nothing(self, seed_user, card, door):
        """A stale page or a crafted body is refused with the same sentence."""
        envelope = _groceries(seed_user)
        line = _money_in(seed_user, card, _PAYMENT, "800.00")

        with pytest.raises(ValidationError, match="Match it to that transfer"):
            if door == "income":
                _record_as_income(seed_user, card, line)
            else:
                _record_as_purchase(
                    seed_user, card, line, transaction_id=envelope.id,
                )

        assert _income_rows() == EMPTY_LIST
        assert not all_events()

    @pytest.mark.parametrize("answer", ("income", "envelope"))
    def test_a_stored_rule_files_nothing_for_one(self, seed_user, card, answer):
        """No import files a payment, whatever a rule already says of it.

        Neither answer can be stated for one (the case below), so the rules are
        staged behind the door: a card imported before the words were known.
        """
        a_rule(
            seed_user, _PAYMENT, account=card,
            **(
                {"income_category_id": seed_user["categories"]["Salary"].id}
                if answer == "income"
                else {"template_id": _groceries(seed_user).template_id}
            ),
        )
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        _money_in(seed_user, card, _PAYMENT, "800.00", statement=statement)

        filing = file_new_swipes(a_scope(seed_user, card), statement.id)

        assert filing.filed_count == 0
        assert _income_rows() == EMPTY_LIST
        assert not all_events()

    def test_never_is_the_only_answer_one_takes(self, seed_user, card):
        """The rule door refuses the rest, and the merchants list says why."""
        envelope = _groceries(seed_user)
        _money_in(seed_user, card, _PAYMENT, "800.00")
        owner = seed_user["user"].id

        refused = state_rules(
            (a_statement(
                seed_user, _PAYMENT, RuleAnswer.TEMPLATE, account=card,
                template_id=envelope.template_id,
            ),),
            owner, card.id,
        )
        assert "matched to that transfer" in refused.refused[0]
        assert db.session.query(MerchantRule).count() == 0

        taken = state_rules(
            (a_statement(seed_user, _PAYMENT, RuleAnswer.NEVER, account=card),),
            owner, card.id,
        )
        db.session.commit()
        assert taken.refused == EMPTY_TUPLE
        (entry,) = merchant_directory(
            owner, card.id, {},
        ).entries
        assert entry.summary.pays_this_account
        assert entry.summary.takes_only_never
        assert not entry.summary.pays_an_account

        # Answered, the line still says what to do rather than what was said.
        (barred,) = review_set(a_scope(seed_user, card)).add_shut
        assert barred.barred_by is CreationBar.PAYS_THIS_ACCOUNT
        assert barred.answer_door is None

    def test_it_is_counted_and_may_be_skipped(self, seed_user, card):
        """The badge asks about it, and Skip is a door the owner has.

        R-JI shuts Skip for checking's end of a payment because the app cannot
        pair that line; it pairs this one, so the reason does not hold here.
        """
        line = _money_in(seed_user, card, _PAYMENT, "800.00")
        owner = seed_user["user"].id

        assert awaiting_review_count(card.id, BalanceContext.build(owner)) == 1
        assert only_line(seed_user, card).choices.may_skip

        skip_line(line.id, owner, card.id)
        db.session.commit()

        assert awaiting_review_count(card.id, BalanceContext.build(owner)) == 0

    @pytest.mark.parametrize("name,is_payment", (
        ("CAPITAL ONE ONLINE PYMT", True),
        ("CAPITAL ONE AUTOPAY PYMT", True),
        ("CAPITAL ONE CAFE", False),
        ("PYMT RETURNED", False),
    ))
    def test_the_words_that_name_one(self, seed_user, card, name, is_payment):
        """However it was made; a store with the bank's name is not one."""
        line = _money_in(seed_user, card, name, "800.00")

        bars = an_answers(seed_user, card).bars

        assert bars.pays_this_account(line.merchant_id) is is_payment


class TestAPaymentAndTheNextPaychecksPlan:
    """A card is paid once a paycheck, so the next plan is near every payment (step#5198).

    The seeded paycheck runs January 5 to 18, 2024, and payday is January 19.
    """

    @staticmethod
    def _planned_from_payday(seed_user, card):
        """Plan $450.00 to *card* in the paycheck after the seeded one, and return that one."""
        later = a_later_period(seed_user)
        create_transfer(
            seed_user, seed_user["account"], card, later, amount=Decimal("450.00"),
        )
        return later

    @staticmethod
    def _payment(seed_user, card, posted_on, *also):
        """Stage $300.00 paid to *card* on *posted_on*, beside *also* on the same file."""
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        for day in also:
            a_bank_line(
                seed_user, statement, amount="-9.00", posted_on=day,
                description=_STORE, merchant=_STORE,
            )
        line = a_bank_line(
            seed_user, statement, amount="300.00", posted_on=posted_on,
            description=_PAYMENT, merchant=_PAYMENT,
        )
        db.session.commit()
        return line

    @pytest.mark.parametrize("file_reaches_payday", (False, True))
    @pytest.mark.parametrize("days_before", (1, 14))
    def test_a_second_payment_is_not_told_to_match_it(
        self, seed_user, card, days_before, file_reaches_payday,
    ):
        """$300.00 in this paycheck, and only the next one's $450.00 is planned.

        Matched to that plan it would be used up, and the next payment left
        out of what is to come.  A $9.00 purchase on payday says nothing about
        which payment this was.
        """
        payday = self._planned_from_payday(seed_user, card).start_date
        line = self._payment(
            seed_user, card, payday - timedelta(days=days_before),
            *([payday] if file_reaches_payday else []),
        )

        only, named = _told_to_match(seed_user, card, line)

        assert only.suggested is None
        assert _other_ends(only) == [seed_user["account"].id]
        assert named == EMPTY_LIST

    def test_the_plan_of_its_own_paycheck_is_named_alone(self, seed_user, card):
        """$320.00 planned for this paycheck and $450.00 for the next."""
        payday = self._planned_from_payday(seed_user, card).start_date
        _paid(seed_user, card, "320.00")
        line = self._payment(seed_user, card, payday - timedelta(days=1))

        _only, named = _told_to_match(seed_user, card, line)

        assert named == [Decimal("320.00")]

    def test_one_already_recorded_is_named_from_the_paycheck_before(self, seed_user, card):
        """$320.00 marked Paid on January 18, and the card shows $300.00 on the 19th.

        It records money that moved, so it is not a plan of anything else.
        """
        payday = self._planned_from_payday(seed_user, card).start_date
        create_settled_transfer(
            seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
            amount=Decimal("320.00"), settled_on=payday - timedelta(days=1),
        )
        line = self._payment(seed_user, card, payday)

        _only, named = _told_to_match(seed_user, card, line)

        assert named == [Decimal("320.00"), Decimal("450.00")]


class TestMoneyOutUnderThePaymentsNameIsAPaymentReturned:
    """$800.00 back out under the name a payment came in by (task#5115).

    It bought nothing, so ADD stays shut.  It is not a payment either, and no
    transfer to the card could match it: the app refuses one going out of a card
    (``transfer_service``), so nothing here may tell the owner to add one, and
    TRANSFER says the app cannot record it (task#5274).
    """

    def test_it_is_not_told_to_add_a_transfer(self, seed_user, card):
        """Nothing records it, no transfer may leave a card, and Skip is what it always has."""
        _money_in(seed_user, card, _PAYMENT, "-800.00")

        (barred,) = review_set(a_scope(seed_user, card)).add_shut
        assert barred.barred_by is CreationBar.PAYMENT_RETURNED
        assert barred.answer_door is None

        only = only_line(seed_user, card)
        assert only.suggested is None
        assert only.choices.adding is None
        (reason,) = only.choices.reasons
        assert "a payment that was returned" in reason
        assert "The app cannot record that yet" in reason
        assert "press Transfer" not in reason
        assert only.choices.transfer is None
        assert only.choices.may_skip

    def test_a_planned_payment_does_not_make_it_read_as_one(self, seed_user, card):
        """A transfer INTO the card is waiting, and this line is not it."""
        _paid(seed_user, card)
        line = _money_in(seed_user, card, _PAYMENT, "-800.00")

        only, named = _told_to_match(seed_user, card, line)

        assert only.suggested is None
        assert named == EMPTY_LIST

    @pytest.mark.parametrize("door,said", (
        ("income", "ARRIVING"), ("purchase", "a payment that was returned"),
    ))
    def test_both_create_doors_refuse_it_and_write_nothing(self, seed_user, card, door, said):
        """Filed in Groceries it would be $800.00 of spending nobody did."""
        envelope = _groceries(seed_user)
        line = _money_in(seed_user, card, _PAYMENT, "-800.00")

        with pytest.raises(ValidationError, match=said):
            if door == "income":
                _record_as_income(seed_user, card, line)
            else:
                _record_as_purchase(
                    seed_user, card, line, transaction_id=envelope.id,
                )

        assert _income_rows() == EMPTY_LIST
        assert not all_events()


class TestWhatTransferOffersAnOrdinaryLine:
    """Which accounts, which turns on whose statement it is."""

    def test_money_out_of_a_card_is_offered_none(self, seed_user, card):
        """No transfer may leave a card: money going out of it is spending on it."""
        _money_in(seed_user, card, _STORE, "-35.00")

        assert only_line(seed_user, card).choices.transfer is None

    def test_money_into_a_card_may_have_come_from_checking(self, seed_user, card):
        """A line of money arriving may be a payment the statement did not name."""
        _money_in(seed_user, card, _STORE, "35.00")

        only = only_line(seed_user, card)

        assert only.choices.transfer.arriving
        assert _other_ends(only) == [seed_user["account"].id]

    def test_on_checking_it_offers_the_card_the_money_may_have_paid(self, seed_user, card):
        """Money leaving Checking may go to the card: a card may be paid."""
        a_bank_line(
            seed_user, an_import(seed_user), amount="-35.00",
            posted_on=_day(seed_user), description=_STORE, merchant=_STORE,
        )
        db.session.commit()

        only = only_line(seed_user)

        assert not only.choices.transfer.arriving
        assert _other_ends(only) == [card.id]


class TestARefundGoesBackToAnEnvelope:
    """$35.00 back from a store on a card owing $800.00."""

    def test_the_owner_names_the_envelope_with_no_rule_stated(self, seed_user, card):
        """Groceries 200 -> 235, the card -800 -> -765, Checking still."""
        checking = seed_user["account"]
        envelope = _groceries(seed_user)
        line = _money_in(seed_user, card, _STORE, "35.00")
        held = _balance(seed_user, checking)

        only = only_line(seed_user, card)
        assert only.choices.adding.tab.act is AddAct.PURCHASE
        assert [one.value for one in only.choices.adding.envelopes] == [str(envelope.id)]
        # Nobody has said where it goes, so nothing is suggested.
        assert (only.suggested, only.suggested_add) == (None, None)

        created = _record_as_purchase(
            seed_user, card, line, transaction_id=envelope.id,
        )
        db.session.commit()

        db.session.expire_all()
        refund = event(created.entry_id)
        assert refund.amount == Decimal("-35.00")
        assert refund.side.account_id == card.id
        assert money_of(
            db.session.get(Transaction, envelope.id),
        ).left == Decimal("235.00")
        assert _balance(seed_user, card) == Decimal("-765.00")
        assert _balance(seed_user, checking) == held
        assert _income_rows() == EMPTY_LIST

    def test_the_income_door_refuses_it(self, seed_user, card):
        """The door that would have booked it as income sends it back."""
        line = _money_in(seed_user, card, _STORE, "35.00")

        with pytest.raises(ValidationError, match="REFUND"):
            _record_as_income(seed_user, card, line)

        assert _income_rows() == EMPTY_LIST

    def test_an_income_answer_the_owner_gave_still_holds(self, seed_user, card):
        """*Never by default* is not *never*: a stated answer is an answer."""
        category = seed_user["categories"]["Salary"]
        a_rule(seed_user, _STORE, account=card, income_category_id=category.id)
        line = _money_in(seed_user, card, _STORE, "35.00")

        recorded = _record_as_income(seed_user, card, line)
        db.session.commit()

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.account_id == card.id
        assert row.category_id == category.id

    def test_a_merchant_answered_never_is_barred_there(self, seed_user, card):
        """The owner's answer is why nothing records it, with where to change it."""
        a_rule(seed_user, _STORE, account=card)
        line = _money_in(seed_user, card, _STORE, "35.00")

        (barred,) = review_set(a_scope(seed_user, card)).add_shut
        assert barred.barred_by is CreationBar.NEVER_A_PURCHASE
        assert barred.answer_door is not None
        with pytest.raises(ValidationError, match="never a purchase"):
            _record_as_income(seed_user, card, line)


class TestCashBackIsACreditOnTheCard:
    """$15.00 of cash back on a card owing $800.00."""

    @pytest.mark.parametrize("name", _CASH_BACK)
    def test_it_lowers_what_the_card_owes(self, seed_user, card, name):
        """The card -800 -> -785 and Checking still, by either of its names.

        A redemption since step#1038 (ruling#5568, the owner's word that it
        changed): an entry under the card's Cash back item, which
        ``test_cash_back_redemptions`` grades.
        """
        checking = seed_user["account"]
        line = _money_in(seed_user, card, name, "15.00")
        held = _balance(seed_user, checking)

        only = only_line(seed_user, card)
        assert only.choices.adding.tab.act is AddAct.REDEMPTION
        assert only.suggested is None

        recorded = _record_as_income(seed_user, card, line)
        db.session.commit()

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.account_id == card.id
        assert recorded.amount == Decimal("15.00")
        assert _balance(seed_user, card) == Decimal("-785.00")
        assert _balance(seed_user, checking) == held

    def test_with_no_rule_the_purchase_door_does_not_take_it(self, seed_user, card):
        """Cash back is not a refund of anything until the owner says so."""
        envelope = _groceries(seed_user)
        line = _money_in(seed_user, card, _CASH_BACK[0], "15.00")

        with pytest.raises(ValidationError, match="not a refund"):
            _record_as_purchase(
                seed_user, card, line, transaction_id=envelope.id,
            )

        assert not all_events()


class TestABankAccountIsUnchanged:
    """The control: the same three names on Checking are what they were."""

    @pytest.mark.parametrize("name", (_PAYMENT, _CASH_BACK[0], _STORE))
    @pytest.mark.usefixtures("card")
    def test_money_in_is_offered_as_income(self, seed_user, name):
        """A card beside it changes nothing about Checking's deposits."""
        a_bank_line(
            seed_user, an_import(seed_user), amount="35.00",
            posted_on=_day(seed_user), description=name, merchant=name,
        )
        db.session.commit()

        assert only_line(seed_user).choices.adding.tab.act is AddAct.INCOME
