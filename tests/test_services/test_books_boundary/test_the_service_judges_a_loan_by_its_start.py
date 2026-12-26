"""A configured loan's books start on its origination, at the Python tier.

Card step#2436, task#3964, **ruling#3954**: the service asks where an
account's books START (:func:`app.services.cash_ledger.books_start`) with the
balance's own dispatch, so it refuses exactly what the database tier
(``test_a_loan_opens_on_its_origination.py``) refuses.  Every loan here carries
an opening RECORD later than its origination, which is production's shape (the
Van Loan began 2023-02-14 and its record says 2026-04-22): a reader of the
record and a reader of the loan's start answer differently on every day
between the two, and each case is placed in that window or on its edge.

``books_start`` is the batch of one of
:func:`app.services.cash_ledger.books_starts` (card step#4524), whose own class
grades each account's answer inside a batch and what the batch costs.

The last class grades the refusal's sentence for each of the three starts
(task#4207): a loan not yet set up, and a cash account beside it, each
refused on its record's own day.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app import ref_cache
from app.enums import AcctTypeEnum
from app.exceptions import ValidationError
from app.models.account import Account
from app.services.cash_ledger import (
    BooksStart,
    BooksStartKind,
    account_opening_fact,
    books_start,
    books_starts,
    reject_movement_before_books_open,
    required_books_start,
)
from tests._events import all_events, side_on
from tests._test_helpers import (
    account_never_asserted,
    capture_sql_statements,
    create_account_of_type,
    create_account_via_service,
    create_loan_with_a_late_opening_record,
    create_settled_transfer,
)

from ._helpers import _ONE_DAY

#: The loan's origination: the seeded calendar's eve.
_ORIGINATED = date(2026, 1, 1)

#: Its opening RECORD, ten weeks later.
_RECORDED = date(2026, 3, 20)

#: A day inside ``seed_periods[5]`` (2026-03-13 to 03-26), after the
#: origination and before the record: the window the two readers disagree on.
_BETWEEN = date(2026, 3, 13)

#: What the loan originated owing.
_PRINCIPAL = Decimal("5000.00")


def _loan_with_a_late_record(db, seed_user):
    """Return a configured loan originated 2026-01-01, its record dated 2026-03-20.

    Args:
        db: The ``db`` fixture.
        seed_user: The seeded user bundle.

    Returns:
        The committed loan :class:`~app.models.account.Account`
        (:func:`~tests._test_helpers.create_loan_with_a_late_opening_record`).
    """
    return create_loan_with_a_late_opening_record(
        seed_user, db.session, principal=_PRINCIPAL, originated=_ORIGINATED,
        recorded=_RECORDED,
    )


def _record_day(loan):
    """Return the day *loan*'s governing opening record names.

    Args:
        loan: The loan account.

    Returns:
        The record's ``opened_on``.
    """
    return account_opening_fact(loan.id).opened_on


class TestTheStartFollowsTheBalancesDispatch:
    """``books_start`` asks both halves of a configured loan, as the balance does."""

    def test_a_configured_loan_starts_on_its_origination_owing_its_principal(
        self, app, db, seed_user,
    ):
        """The record says 2026-03-20; the loan's books start 2026-01-01 owing $5,000.00."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            expected = BooksStart(
                opened_on=_ORIGINATED, figure=_PRINCIPAL,
                kind=BooksStartKind.LOAN_TERMS,
            )
            assert required_books_start(loan.id) == expected
            assert books_start(loan.id) == expected
            # The control: the record is a different day, so the answer above
            # is the dispatch's and not the record's.
            assert _record_day(loan) == _RECORDED

    def test_terms_on_a_type_that_does_not_amortize_start_on_the_record(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL for the KIND half.

        Loan terms on an account whose type does not amortize are not a loan to
        the balance, so its books start on its record.  Re-typed inside the
        transaction and rolled back; the account is expired so its type is
        read again, as a later request would read it.
        """
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)
            db.session.execute(sa.text(
                "UPDATE budget.accounts SET account_type_id = :t WHERE id = :a"
            ), {
                "t": ref_cache.acct_type_id(AcctTypeEnum.CHECKING),
                "a": loan.id,
            })
            db.session.expire(loan)

            start = required_books_start(loan.id)

            assert start == BooksStart(
                opened_on=_RECORDED, figure=Decimal("0.00"),
                kind=BooksStartKind.RESTATABLE_OPENING,
            )
            db.session.rollback()

    def test_an_amortizing_account_without_terms_starts_on_its_record(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL for the TERMS half: a loan type whose terms were never
        entered is cash to the balance, and starts on its record, one only the
        loan's setup replaces (task#4207)."""
        with app.app_context():
            account = create_account_of_type(
                seed_user, db.session, AcctTypeEnum.AUTO_LOAN.value,
                "Not Set Up", anchor_balance=Decimal("250.00"),
            )
            db.session.commit()
            opening = account_opening_fact(account.id)

            assert required_books_start(account.id) == BooksStart(
                opened_on=opening.opened_on, figure=opening.opening_equity,
                kind=BooksStartKind.LOAN_NOT_SET_UP,
            )

    def test_an_account_with_no_record_and_no_terms_has_no_start(
        self, app, db, seed_user,
    ):
        """The two empty-state policies: ``None`` from the floor's producer, a
        refusal from the refusals', where the SQL tier answers NULL."""
        with app.app_context():
            account = account_never_asserted(seed_user, db.session, name="Bare")
            db.session.flush()

            assert books_start(account.id) is None
            with pytest.raises(RuntimeError, match="zero"):
                required_books_start(account.id)


class TestManyAccountsStartsAreReadAtOnce:
    """``books_starts`` answers each account its own start, in a fixed number of reads."""

    def test_each_account_in_a_batch_keeps_its_own_start(
        self, app, db, seed_user,
    ):
        """A loan, a loan not set up, checking and an account with no record, together.

        The loan starts on its origination, 2026-01-01 owing $5,000.00, though
        its record says 2026-03-20.  The other two start on their records, and
        only the one whose kind amortizes is a loan not set up.  The account
        with neither terms nor a record is absent, as ``books_start`` answers
        it ``None``.
        """
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)
            not_set_up = create_account_of_type(
                seed_user, db.session, AcctTypeEnum.AUTO_LOAN.value,
                "Not Set Up", anchor_balance=Decimal("250.00"),
            )
            bare = account_never_asserted(seed_user, db.session, name="Bare")
            db.session.flush()
            checking = seed_user["account"]
            unset_record = account_opening_fact(not_set_up.id)
            checking_record = account_opening_fact(checking.id)

            starts = books_starts([bare.id, checking.id, loan.id, not_set_up.id])

            assert starts == {
                loan.id: BooksStart(
                    opened_on=_ORIGINATED, figure=_PRINCIPAL,
                    kind=BooksStartKind.LOAN_TERMS,
                ),
                not_set_up.id: BooksStart(
                    opened_on=unset_record.opened_on,
                    figure=unset_record.opening_equity,
                    kind=BooksStartKind.LOAN_NOT_SET_UP,
                ),
                checking.id: BooksStart(
                    opened_on=checking_record.opened_on,
                    figure=checking_record.opening_equity,
                    kind=BooksStartKind.RESTATABLE_OPENING,
                ),
            }

    def test_a_batch_reads_accounts_terms_and_openings_once_each(
        self, app, db, seed_user,
    ):
        """Three statements for accounts the session does not hold, two once it does.

        Five accounts, one of them a loan, read on an empty session: the
        account rows, the loan terms, the opening records.  Asked again with
        the accounts held, the account rows are not read.  Without the loan
        and with the accounts held, the opening records alone.
        """
        with app.app_context():
            loan_id = _loan_with_a_late_record(db, seed_user).id
            cash_ids = [seed_user["account"].id] + [
                create_account_of_type(
                    seed_user, db.session, AcctTypeEnum.SAVINGS.value,
                    f"Savings {number}",
                ).id
                for number in range(3)
            ]
            db.session.commit()
            db.session.expunge_all()

            starts, unheld = capture_sql_statements(
                lambda: books_starts([loan_id, *cash_ids]),
            )
            held = list(db.session.query(Account).filter(
                Account.id.in_([loan_id, *cash_ids]),
            ))
            _again, with_accounts_held = capture_sql_statements(
                lambda: books_starts([loan_id, *cash_ids]),
            )
            _cash, without_the_loan = capture_sql_statements(
                lambda: books_starts(cash_ids),
            )
            _nothing, of_no_account = capture_sql_statements(
                lambda: books_starts([]),
            )

            assert set(starts) == {loan_id, *cash_ids}
            assert len(held) == 5
            assert len(unheld) == 3, unheld
            assert len(with_accounts_held) == 2, with_accounts_held
            assert len(without_the_loan) == 1, without_the_loan
            assert of_no_account == []

    def test_accounts_the_session_holds_expired_are_read_in_one_statement(
        self, app, db, seed_user,
    ):
        """Four held accounts, expired as a commit may leave them, cost one read.

        Two statements: the accounts and their opening records.  Handing back
        an expired account would refresh each on its own as its kind is read.
        """
        with app.app_context():
            ids = [seed_user["account"].id] + [
                create_account_of_type(
                    seed_user, db.session, AcctTypeEnum.SAVINGS.value,
                    f"Savings {number}",
                ).id
                for number in range(3)
            ]
            db.session.commit()
            held = db.session.query(Account).filter(Account.id.in_(ids)).all()
            db.session.expire_all()

            starts, statements = capture_sql_statements(
                lambda: books_starts(ids),
            )

            assert len(held) == 4
            assert set(starts) == set(ids)
            assert len(statements) == 2, statements


class TestTheMovementRefusalJudgesALoanByItsStart:
    """``reject_movement_before_books_open`` and the writer that reaches it."""

    def test_a_day_after_the_origination_and_before_the_record_is_accepted(
        self, app, db, seed_user,
    ):
        """The record would refuse 2026-03-13; the loan's start does not."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            assert _BETWEEN <= _record_day(loan)
            reject_movement_before_books_open(loan.id, _BETWEEN)

    def test_the_origination_day_is_refused_naming_the_loans_start(
        self, app, db, seed_user,
    ):
        """FIRING CONTROL: the start day itself is inside the loan's full amount
        (ruling#4040), and the sentence names the loan, not an opening."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            with pytest.raises(ValidationError) as refused:
                reject_movement_before_books_open(loan.id, _ORIGINATED)

            assert str(refused.value) == (
                "Money cannot have moved on 2026-01-01: Test Loan started on "
                "2026-01-01 owing $5,000.00, and that is what it owed at the "
                "end of its first day -- so anything that moved by then is "
                "already inside it.  Date it after 2026-01-01."
            )

    def test_the_day_after_the_origination_is_accepted(
        self, app, db, seed_user,
    ):
        """The other side of the edge, so neither case passes off by one."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            reject_movement_before_books_open(loan.id, _ORIGINATED + _ONE_DAY)

    def test_a_payment_settled_inside_the_window_commits(
        self, app, db, seed_user, seed_periods,
    ):
        """Through the transfer writer: a $50.00 payment settled 2026-03-13 into
        the loan lands and commits, the database agreeing at COMMIT.  Before
        task#3964 the leg's settle (``status_seam._side``) read the
        record and refused it."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            create_settled_transfer(
                seed_user, db.session, seed_user["account"], loan,
                seed_periods[5], amount=Decimal("50.00"), settled_on=_BETWEEN,
            )
            db.session.commit()

            [moved] = all_events()
            assert side_on(moved, loan).bank_day.day == _BETWEEN

    def test_a_payment_settled_on_the_origination_is_refused_before_commit(
        self, app, db, seed_user, seed_periods,
    ):
        """FIRING CONTROL through the same writer: the service refuses with the
        loan's sentence, so no write reaches the database's backstop."""
        with app.app_context():
            loan = _loan_with_a_late_record(db, seed_user)

            with pytest.raises(
                ValidationError, match=r"Test Loan started on 2026-01-01",
            ):
                create_settled_transfer(
                    seed_user, db.session, seed_user["account"], loan,
                    seed_periods[0], amount=Decimal("50.00"),
                    settled_on=_ORIGINATED,
                )
            db.session.rollback()

            assert not all_events()


class TestEachStartsRefusalNamesItsOwnDoor:
    """The movement refusal sends the owner to the one door that moves its start.

    task#4207 (the card's adversarial review's L7).  Each case refuses
    money on the day the books start, which every start holds (ruling
    **R-HG**; ruling#4040 for a loan), so only the sentence differs.  A
    set-up loan's sentence is graded above, in
    ``test_the_origination_day_is_refused_naming_the_loans_start``.
    """

    def test_a_payment_into_a_loan_not_set_up_is_sent_to_its_setup(
        self, app, db, seed_user, seed_periods,
    ):
        """$50.00 paid into an Auto Loan with no terms on its record's own day.

        Before this task the sentence said "Restate the account's opening",
        which the restatement door refuses for every amortizing account, so
        the owner was sent to a door that answers no.  Through the transfer
        writer, as a payment recorded before the loan is set up is recorded,
        and nothing reaches the database.
        """
        with app.app_context():
            account = create_account_via_service(
                seed_user, db.session, "Auto Loan", "Not Set Up",
                anchor_balance=Decimal("0"), observed_on=_RECORDED,
            )
            db.session.commit()
            assert required_books_start(account.id).kind is (
                BooksStartKind.LOAN_NOT_SET_UP
            )

            with pytest.raises(ValidationError) as refused:
                create_settled_transfer(
                    seed_user, db.session, seed_user["account"], account,
                    seed_periods[5], amount=Decimal("50.00"),
                    settled_on=_RECORDED,
                )
            db.session.rollback()

            assert str(refused.value) == (
                "Money cannot have moved on 2026-03-20: Not Set Up is not set "
                "up yet, so its books open on 2026-03-20, and the balance they "
                "open with is the closing balance for that day -- so anything "
                "that moved by then is already inside it.  Set up the loan on "
                "its own page, entering the day it started as its origination "
                "date: its books then start on that day.  The payment is "
                "Checking to Not Set Up."
            )
            assert not all_events()

    def test_a_cash_account_keeps_the_restate_sentence(
        self, app, db, seed_user,
    ):
        """A Checking account opened Mar 20 holding $1,000.00 is sent to the restatement.

        The control for the case above: the kind half of the dispatch is what
        parts the two sentences, and an account that is no loan keeps the
        sentence naming the door that accepts it.
        """
        with app.app_context():
            account = create_account_via_service(
                seed_user, db.session, "Checking", "Cash",
                anchor_balance=Decimal("1000.00"), observed_on=_RECORDED,
            )
            db.session.commit()

            with pytest.raises(ValidationError) as refused:
                reject_movement_before_books_open(account.id, _RECORDED)

            assert str(refused.value) == (
                "Money cannot have moved on 2026-03-20: Cash's books "
                "open on 2026-03-20 with $1,000.00, and that figure is the "
                "closing balance for its own day -- so anything that moved by "
                "then is already inside it.  Date it after 2026-03-20, or restate "
                "that opening to an earlier day if the records really do start "
                "before it."
            )

    @pytest.mark.parametrize("held,opens_with", [
        ("-1250.00", "$1,250.00 owed"),
        ("0.00", "$0.00 owed"),
        ("50.00", "$50.00 credit"),
    ])
    def test_a_card_is_told_what_it_owed_and_about_a_charge_left_out(
        self, app, db, seed_user, held, opens_with,
    ):
        """A Visa opened Mar 20: named, its balance as its own page states it.

        And the day after, since only the owner knows whether a charge made by then
        was in the balance the company showed.  It read "this account's books open on
        2026-03-20 holding $-1,250.00" (finding#5448).
        """
        with app.app_context():
            card = create_account_via_service(
                seed_user, db.session, "Credit Card", "Visa",
                anchor_balance=Decimal(held), observed_on=_RECORDED,
            )
            db.session.commit()

            with pytest.raises(ValidationError) as refused:
                reject_movement_before_books_open(card.id, _BETWEEN)

            assert str(refused.value) == (
                f"Money cannot have moved on 2026-03-13: Visa's books open on "
                f"2026-03-20 with {opens_with}, and that figure is the closing "
                "balance for its own day -- so anything that moved by then is "
                "already inside it.  Restate that opening to an earlier day if "
                "the records really do start before it.  If that balance left this "
                "out, date it 2026-03-21 or later, once that day has come."
            )
