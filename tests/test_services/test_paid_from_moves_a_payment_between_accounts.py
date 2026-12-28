"""
Shekel Budget App -- "Paid from" on a paid item moves its payment, a card included (task#6501)

**ruling#6496**: correcting a payment already recorded may name the owner's
credit cards as well as their bank accounts, because the item was paid and the
box says which account it really went on.  The payment keeps its amount and its
day; only the account changes, in place, on any account: bank to card, card to
bank, and between two cards.  Paid on an item waiting to be paid, and a
purchase, keep ruling#3227's list, which holds no card but the item's own.

**The one example**: Checking opens at $1,000.00, the Visa and the Amex owe
$0.00, and an $80.00 bill is dated and paid Jan 3, in the Jan 2 paycheck.  On
Checking it leaves $920.00; on a card Checking holds $1,000.00 and that card
owes $80.00.  Savings opens on Jan 2, so a payment dated Jan 3 is inside its
books.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctTypeEnum, StatusEnum
from app.exceptions import NotFoundError, PageOutOfDate, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.entry_service import EntryDetails, create_entry
from app.services.grid_view_service import drawn_status
from app.services.match_press import NOTHING_SHOWN, Press, Shown
from app.services.statement_match import accept_match
from app.utils.dates import display_today
from tests._cards import DRAWN_CREDIT, DRAWN_PAID, add_card, add_savings
from tests._events import BankDay, HowKnown, events_of, payment_of
from tests._explained import lines_explained_on
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    create_account_of_type,
    generate_row_of,
    make_expense_template,
    typed,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_card_payment_price import _card
from tests.test_services.test_credit_puts_the_row_on_the_card import _card_opened_on

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line, a scope and an accepted act as the app does (``test_statement_reconcile``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
)

_ZERO = Decimal("0.00")
_EIGHTY = Decimal("80.00")
_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_SAVINGS_OPENS = date(2026, 1, 2)


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _bill(seed_user, period, **kwargs):
    """The $80.00 Pharmacy bill dated Jan 3 in *period*, committed."""
    row = add_txn(
        db.session, seed_user, period, "Pharmacy", _EIGHTY,
        due_date=_JAN_3, **kwargs,
    )
    db.session.commit()
    return row


def _paid(row, account):
    """Record *row* paid on *account* on Jan 3 as its button does, and commit.

    Paid from an account that holds cash; Credit onto a card.
    """
    if account.account_type_id == ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD):
        transaction_service.mark_as_credit(row, card_account_id=account.id)
    else:
        transaction_service.settle_transaction(
            row, tender_account_id=account.id,
            settle_day=an_entered_day(_JAN_3),
        )
    db.session.commit()
    return row


def _correct(row, account, *, status=StatusEnum.DONE, press=None, day=None):
    """Save *row*'s page with "Paid from" *account*, and commit."""
    transaction_service.apply_requested_status(
        row, _status(status), press=press,
        settle_day=None if day is None else an_entered_day(day),
        stated=transaction_service.StatedRecord(tender_account_id=account.id),
    )
    db.session.commit()


def _fresh(row_id):
    """The row, read again from the database."""
    db.session.expire_all()
    return db.session.get(Transaction, row_id)


def _payment(row_id):
    """The row's one payment, read again from the database, or ``None``."""
    return payment_of(_fresh(row_id))


def _assert_unmoved(row_id, account, *, status=StatusEnum.DONE):
    """Roll back; assert the row's $80.00 payment is still on *account*, dated Jan 3."""
    db.session.rollback()
    payment = _payment(row_id)
    row = db.session.get(Transaction, row_id)
    assert row.status_id == _status(status)
    assert (payment.side.account_id, payment.amount, payment.happened_on) == (
        account.id, _EIGHTY, _JAN_3,
    )


def _facts(row_id):
    """Every stored fact of a row and its payment, but which row and when it was written."""
    row = _fresh(row_id)
    payment = payment_of(row)
    apart = {"id", "created_at", "updated_at", "version_id", "template_id", "name"}
    return (
        {
            column.key: getattr(row, column.key)
            for column in Transaction.__mapper__.column_attrs
            if column.key.lstrip("_") not in apart
        },
        payment.sides, payment.held_happened_on,
        (payment.record.owner_id, payment.record.recorded_by_id),
        [(share.amount, share.said_by) for share in payment.shares],
    )


class TestThePaymentMoves:
    """The same payment, its amount and day kept, on the account the box names."""

    def test_from_checking_to_a_card(self, seed_user, seed_periods):
        """$920.00 and $0.00 before; $1,000.00 and -$80.00 after: 1000 - 80, then 0 - 80."""
        card = _card(seed_user)
        checking = seed_user["account"]
        row = _paid(_bill(seed_user, seed_periods[0]), checking)
        before = _payment(row.id).ref
        assert _balances(seed_user, card, _JAN_10, _JAN_3) == (Decimal("920.00"), _ZERO)

        _correct(row, card)

        payment = _payment(row.id)
        assert (payment.ref, payment.side.account_id, payment.amount, payment.happened_on) == (
            before, card.id, _EIGHTY, _JAN_3,
        ), "the same payment, moved"
        assert _balances(seed_user, card, _JAN_10, _JAN_3) == (
            Decimal("1000.00"), Decimal("-80.00"),
        )
        assert drawn_status(db.session.get(Transaction, row.id)) == DRAWN_CREDIT

    def test_from_a_card_to_checking(self, seed_user, seed_periods):
        """$1,000.00 and -$80.00 before; $920.00 and $0.00 after: the card owes nothing."""
        card = _card(seed_user)
        row = _paid(_bill(seed_user, seed_periods[0]), card)
        before = _payment(row.id).ref
        assert _balances(seed_user, card, _JAN_10, _JAN_3) == (
            Decimal("1000.00"), Decimal("-80.00"),
        )

        _correct(row, seed_user["account"])

        payment = _payment(row.id)
        assert (payment.ref, payment.side.account_id, payment.amount, payment.happened_on) == (
            before, seed_user["account"].id, _EIGHTY, _JAN_3,
        )
        assert _balances(seed_user, card, _JAN_10, _JAN_3) == (Decimal("920.00"), _ZERO)
        assert drawn_status(db.session.get(Transaction, row.id)) == DRAWN_PAID

    def test_from_one_card_to_another(self, seed_user, seed_periods):
        """The Visa owes $80.00, then the Amex does; Checking holds $1,000.00 throughout."""
        visa = _card(seed_user)
        amex = add_card(seed_user, "Amex")
        row = _paid(_bill(seed_user, seed_periods[0]), visa)

        _correct(row, amex)

        payment = _payment(row.id)
        assert (payment.side.account_id, payment.amount, payment.happened_on) == (
            amex.id, _EIGHTY, _JAN_3,
        )
        assert _balances(seed_user, visa, _JAN_10, _JAN_3) == (Decimal("1000.00"), _ZERO)
        assert _balances(seed_user, amex, _JAN_10, _JAN_3) == (
            Decimal("1000.00"), Decimal("-80.00"),
        )

    def test_from_checking_to_savings(self, seed_user, seed_periods):
        """Between two bank accounts, as before task#6501: the $80.00 is Savings'."""
        savings = add_savings(seed_user, observed_on=_SAVINGS_OPENS)
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        _correct(row, savings)

        payment = _payment(row.id)
        assert (payment.side.account_id, payment.amount) == (savings.id, _EIGHTY)

    def test_a_bill_moved_to_a_card_is_the_bill_credit_puts_there(
        self, seed_user, seed_periods,
    ):
        """Two bills, one put on the Visa by Credit and one moved there: the same stored facts."""
        card = _card(seed_user)
        pressed = _paid(_bill(seed_user, seed_periods[0]), card)
        moved = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        _correct(moved, card)

        assert _facts(moved.id) == _facts(pressed.id)

    def test_a_deposit_moves_from_a_card_to_savings(self, seed_user, seed_periods):
        """A $25.00 refund received into the Visa, corrected to Savings (ruling#3310)."""
        card = _card(seed_user)
        savings = add_savings(seed_user, observed_on=_SAVINGS_OPENS)
        refund = add_txn(
            db.session, seed_user, seed_periods[0], "Refund", Decimal("25.00"),
            is_income=True, due_date=_JAN_3,
        )
        db.session.commit()
        transaction_service.settle_transaction(refund, tender_account_id=card.id)
        db.session.commit()

        _correct(refund, savings, status=StatusEnum.RECEIVED)

        payment = _payment(refund.id)
        assert (payment.side.account_id, payment.amount) == (savings.id, Decimal("25.00"))

    def test_a_bill_that_lives_on_a_card_moves_to_checking(self, seed_user, seed_periods):
        """An $80.00 bill planned on the Visa and Paid there, corrected to Checking."""
        card = _card(seed_user)
        row = _bill(seed_user, seed_periods[0], account=card)
        transaction_service.settle_transaction(row)
        db.session.commit()
        assert _payment(row.id).side.account_id == card.id, "CONTROL: paid on its own card"

        _correct(row, seed_user["account"])

        assert _payment(row.id).side.account_id == seed_user["account"].id

    def test_the_account_it_is_on_is_the_echo(self, seed_user, seed_periods):
        """The Visa named on a payment already there: nothing changes, nothing is refused."""
        card = _card(seed_user)
        row = _paid(_bill(seed_user, seed_periods[0]), card)

        _correct(row, card)

        _assert_unmoved(row.id, card)


def _matched(seed_user, row, account):
    """Match *row*'s payment on *account* to its -$80.00 bank line of Jan 3; return the line."""
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount="-80.00",
        posted_on=_JAN_3, description="PHARMACY",
    )
    db.session.commit()
    scope = a_scope(seed_user, account)
    accept_match(a_submission(scope, lines=[line], transactions=[row]), scope)
    db.session.commit()
    assert lines_explained_on(account.id) == {line.id}, "precondition: matched"
    return line


class TestAMatchedPayment:
    """Moving a payment a bank line explains frees that line, on a press that named it."""

    @pytest.mark.parametrize("was, now", [
        ("Checking", "Visa"), ("Visa", "Checking"), ("Visa", "Amex"),
    ])
    def test_it_moves_and_its_line_is_free(self, seed_user, seed_periods, was, now):
        """The $80.00 is on the new account; the old account's line is unmatched.

        It keeps Jan 3, the day that line showed, as undoing a match by hand leaves a payment
        its day (``statement_match/_release.py``; step#6237 settles whether both should).
        """
        accounts = {
            "Checking": seed_user["account"], "Visa": _card(seed_user),
            "Amex": add_card(seed_user, "Amex"),
        }
        row = _paid(_bill(seed_user, seed_periods[0]), accounts[was])
        line = _matched(seed_user, row, accounts[was])

        with Press(Shown(frozenset({line.id}))) as press:
            _correct(row, accounts[now], press=press)

        payment = _payment(row.id)
        assert (payment.side.account_id, payment.amount) == (accounts[now].id, _EIGHTY)
        assert payment.side.bank_day == BankDay(_JAN_3, HowKnown.BANK)
        assert lines_explained_on(accounts[was].id) == set()

    def test_a_page_that_did_not_name_the_line_moves_nothing(
        self, seed_user, seed_periods,
    ):
        """A press naming no line: refused (R-CC127), the payment and its match as they were."""
        card = _card(seed_user)
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])
        line = _matched(seed_user, row, seed_user["account"])
        before = _payment(row.id)

        with pytest.raises(PageOutOfDate), Press(NOTHING_SHOWN) as press:
            _correct(row, card, press=press)

        db.session.rollback()
        assert _payment(row.id) == before
        assert lines_explained_on(seed_user["account"].id) == {line.id}


class TestWhatIsRefused:
    """An account the box does not list, a day the card's opening holds, and the other acts."""

    def test_another_owners_card_is_not_found(
        self, seed_user, seed_periods, second_user,
    ):
        """One answer for "no such account" and "not yours" (R-CC11)."""
        theirs = create_account_of_type(
            second_user, db.session, "Credit Card", "Their Visa", anchor_balance=_ZERO,
        )
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        with pytest.raises(NotFoundError, match="Account not found."):
            _correct(row, theirs)

        _assert_unmoved(row.id, seed_user["account"])

    def test_an_archived_card_is_refused(self, seed_user, seed_periods):
        """The box lists active cards, and the door says why this one is not listed."""
        card = _card(seed_user)
        card.is_active = False
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        with pytest.raises(ValidationError, match="'Visa' is archived, so a payment cannot"):
            _correct(row, card)

        _assert_unmoved(row.id, seed_user["account"])

    def test_an_account_no_bill_is_paid_from_is_refused_naming_what_may_be(
        self, seed_user, seed_periods,
    ):
        """A 401(k): refused, the sentence listing a card, because on a paid row one may be."""
        savings_plan = create_account_of_type(
            seed_user, db.session, "401(k)", "Work 401(k)", anchor_balance=_ZERO,
        )
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])
        add_card(seed_user)
        db.session.commit()

        with pytest.raises(ValidationError, match="or a credit card.$"):
            _correct(row, savings_plan)

        _assert_unmoved(row.id, seed_user["account"])

    def test_beside_projected_it_is_refused(self, seed_user, seed_periods):
        """Checking beside Projected on a bill on the Visa: two contradictory things, refused."""
        card = _card(seed_user)
        row = _paid(_bill(seed_user, seed_periods[0]), card)

        with pytest.raises(ValidationError, match="Pharmacy is not settling"):
            _correct(row, seed_user["account"], status=StatusEnum.PROJECTED)

        _assert_unmoved(row.id, card)

    @pytest.mark.parametrize("was, pressed", [
        ("Visa", "Checking"), ("Checking", "Visa"), ("Checking", "Savings"),
    ])
    def test_paid_pressed_again_naming_another_account_is_refused(
        self, seed_user, seed_periods, was, pressed,
    ):
        """Paid on a bill already paid moves nothing, and says where to move it.

        A page drawn before another tab paid the bill can still press it.  The
        press answered OK and dropped the account until task#6501.
        """
        accounts = {
            "Checking": seed_user["account"], "Visa": _card(seed_user),
            "Savings": add_savings(seed_user, observed_on=_SAVINGS_OPENS),
        }
        row = _paid(_bill(seed_user, seed_periods[0]), accounts[was])

        with pytest.raises(ValidationError) as refused:
            transaction_service.settle_transaction(
                row, tender_account_id=accounts[pressed].id,
            )

        assert str(refused.value) == (
            f"Pharmacy is already paid from {accounts[was].name}. If it was paid from "
            f'{accounts[pressed].name}, change "Paid from" on it.'
        )
        _assert_unmoved(row.id, accounts[was])

    def test_paid_on_a_waiting_bill_may_not_name_a_card(self, seed_user, seed_periods):
        """The control for the list being by act: the same Visa, the bill not yet paid."""
        card = _card(seed_user)
        row = _bill(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match="Credit puts a bill on a card"):
            transaction_service.settle_transaction(row, tender_account_id=card.id)

        db.session.rollback()
        assert _payment(row.id) is None


class TestAPurchaseNamesACard:
    """The list a purchase may name is not the one its row's payment may."""

    def test_under_a_paid_envelope_it_is_filed_as_the_tick_files_it(
        self, seed_user, seed_periods,
    ):
        """An envelope paid from its $30.00 purchase takes $20.00 on the card, named or ticked.

        The row is paid, so the list cannot be read off the row for every act.  A
        purchase naming a card was refused, and told to use CC, until step#7082's
        Decision made one group of buttons of the phone's form.  $80.00 is planned, so
        checking is out the $30.00 and the Visa owes $20.00 twice, $40.00.
        """
        card = _card(seed_user)
        template = make_expense_template(
            db.session, seed_user, amount="80.00", name="Groceries", is_envelope=True,
        )
        row = generate_row_of(template, seed_periods[0])
        db.session.commit()
        owner_id = seed_user["user"].id
        bought = EntryDetails(
            figure=typed(Decimal("30.00")), description="Market",
            purchased_on=_JAN_3,
        )
        create_entry(row.id, owner_id, bought)
        transaction_service.settle_transaction(row)
        db.session.commit()
        twenty = replace(bought, figure=typed(Decimal("20.00")))

        create_entry(row.id, owner_id, replace(twenty, account_id=card.id))
        create_entry(row.id, owner_id, replace(twenty, on_card=True))
        db.session.commit()

        assert sorted(
            (one.side.account_id, one.amount) for one in events_of(_fresh(row.id))
        ) == sorted([
            (seed_user["account"].id, Decimal("30.00")),
            (card.id, Decimal("20.00")), (card.id, Decimal("20.00")),
        ])


class TestADayTheCardsOpeningHolds:
    """A payment dated by the day a card's books open cannot be told apart from its balance."""

    def test_it_is_refused_with_the_first_day_that_works(self, seed_user, seed_periods):
        """The Visa opened Jan 9 owing $0.00, the bill paid Jan 3: refused, and told Jan 10."""
        card = _card_opened_on(seed_user, date(2026, 1, 9))
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        with pytest.raises(ValidationError) as refused:
            _correct(row, card)

        assert str(refused.value).endswith(
            "If that balance left this out, date it 2026-01-10 or later, once that day "
            "has come."
        )
        _assert_unmoved(row.id, seed_user["account"])

    def test_a_later_day_in_the_same_save_lands(self, seed_user, seed_periods):
        """The Visa and Jan 10 in one save: the $80.00 is on the Visa, dated Jan 10."""
        card = _card_opened_on(seed_user, date(2026, 1, 9))
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        _correct(row, card, day=_JAN_10)

        payment = _payment(row.id)
        assert (payment.side.account_id, payment.amount, payment.happened_on) == (
            card.id, _EIGHTY, _JAN_10,
        )

    def test_an_earlier_day_in_the_same_save_is_refused(self, seed_user, seed_periods):
        """The Visa opened Jan 2, the bill paid Jan 3, saved with Jan 2: the new day is graded."""
        card = _card_opened_on(seed_user, date(2026, 1, 2))
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])

        with pytest.raises(ValidationError, match="left this out, date it 2026-01-03 or later"):
            _correct(row, card, day=date(2026, 1, 2))

        _assert_unmoved(row.id, seed_user["account"])

    def test_on_the_day_the_card_opens_it_waits_for_tomorrow(self, seed_user, seed_periods):
        """The Visa opened today: no day that has come works, so it says to wait for one."""
        today = display_today()
        card = _card_opened_on(seed_user, today)
        row = _paid(_bill(seed_user, seed_periods[0]), seed_user["account"])
        tomorrow = (today + timedelta(days=1)).isoformat()

        with pytest.raises(ValidationError) as refused:
            _correct(row, card)

        assert str(refused.value).endswith(
            f"date it {tomorrow} or later, once that day has come."
        )

        _assert_unmoved(row.id, seed_user["account"])
