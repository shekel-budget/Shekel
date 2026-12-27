"""The figure itself: a declared balance less what the account's books hold for that day."""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ForeignAccountError
from app.models.account import Account
from app.services import account_service, balance_at
from app.services.balance_at import BalanceContext
from app.services.balance_at._cash_fold import assembled_fold
from tests._dated_books import a_balance_typed_on, a_row_settled_on
from tests._test_helpers import account_never_asserted, create_account_of_type

from ._helpers import (
    _SEED_OPENING, _SEED_ASSERTED_ON, _SEED_BOOKS_OPEN_ON, _ZERO, _difference, _card_owing,
)


class TestAnAccountWhoseDeclarationMatchesItsBooks:
    """The healthy steady state, and the one every account is created in."""

    def test_the_seeded_account_starts_at_ZERO(
        self, app, seed_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """Opening $1,000.00, one assertion of $1,000.00, no postings between.

        The books produce ``1000.00 + 0.00 = 1000.00`` for 2024-01-05 and the
        owner declared ``1000.00`` for that day, so there is nothing the books
        cannot explain.
        """
        with app.app_context():
            difference = _difference(seed_user)

            assert difference is not None
            assert difference.opened_on == _SEED_BOOKS_OPEN_ON
            assert difference.opening_equity == _SEED_OPENING
            assert difference.asserted_on == _SEED_ASSERTED_ON
            assert difference.asserted == _SEED_OPENING
            assert difference.books == _SEED_OPENING
            assert difference.amount == _ZERO

    def test_a_BRAND_NEW_account_has_an_EMPTY_span(
        self, app, seed_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """``create_account`` opens the books and asserts on ONE day.

        The owner types one balance and it is both the opening equity and the
        origination assertion, so the books open ON the day the declaration is
        about and no day lies between them.  That is an ordinary state rather
        than a defect -- and it is the state finding **N-400** describes one
        step further, where a back-dated assertion lands strictly BELOW the
        books.
        """
        with app.app_context():
            checking_type = seed_user["account"].account_type_id
            fresh = account_service.create_account(
                account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=checking_type,
                    name="Fresh Checking",
                    anchor_balance=Decimal("250.00"),
                    observed_on=seed_periods[4].start_date,
                ),
            )
            db.session.commit()

            difference = _difference(seed_user, fresh)

            assert difference.opened_on == seed_periods[4].start_date
            assert difference.asserted_on == seed_periods[4].start_date
            assert difference.span.is_empty is True
            # One typed figure became both sides, so they agree by
            # construction.
            assert difference.asserted == Decimal("250.00")
            assert difference.books == Decimal("250.00")
            assert difference.amount == _ZERO


class TestTheFigureIsTheDeclarationLessTheBooks:
    """The subtraction itself, on money the books do not hold."""

    def test_a_settled_row_the_declaration_does_not_know_about(
        self, app, seed_user, seed_periods, db,
    ):
        """$150.00 spent, and the owner still declares $1,000.00.

        Books at 2026-03-03: ``1000.00 (opening) - 150.00 (the expense)
        = 850.00``.  Declared: ``1000.00``.  Outstanding difference:
        ``1000.00 - 850.00 = 150.00`` -- money the account holds that nothing
        recorded put there.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            db.session.commit()

            difference = _difference(seed_user)

            assert difference.asserted_on == date(2026, 3, 3)
            assert difference.asserted == Decimal("1000.00")
            assert difference.books == Decimal("850.00")
            assert difference.amount == Decimal("150.00")

    def test_the_span_runs_from_the_day_after_the_books_open(
        self, app, seed_user, seed_periods, db,
    ):
        """The days the difference accumulated over, and only those.

        An opening equity is the CLOSING balance for ``opened_on`` (ruling
        **R-HG**), so the first day the books can hold a movement is the one
        after it -- and the last is the day of the declaration the difference
        is measured against.
        """
        with app.app_context():
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            db.session.commit()

            span = _difference(seed_user).span

            assert span.first_day == date(2024, 1, 5)
            assert span.last_day == date(2026, 3, 3)
            assert span.is_empty is False

    def test_a_posting_AFTER_the_declaration_does_not_move_it(
        self, app, seed_user, seed_periods, db,
    ):
        """``SUM(postings <= that day)``, and the bound is load-bearing.

        The same $150.00 expense and the same $1,000.00 declaration for
        2026-03-03, plus $300.00 of income settled a week LATER.  That income
        is real and the account's balance today carries it -- but it is not
        part of what the 2026-03-03 declaration was checked against, so the
        difference stays ``$150.00`` rather than becoming ``-$150.00``.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            a_row_settled_on(
                seed_user, seed_periods[5], "300.00", date(2026, 3, 16),
                is_income=True,
            )
            db.session.commit()

            difference = _difference(seed_user)
            ctx = BalanceContext.build(seed_user["user"].id)

            assert difference.books == Decimal("850.00")
            assert difference.amount == Decimal("150.00")
            # The account really does hold the later money, and the $1,000.00
            # typed set nothing: 1000.00 - 150.00 + 300.00 = 1150.00.
            assert balance_at.cash_balance_at(
                seed_user["account"], ctx, date(2026, 3, 16),
            ) == Decimal("1150.00")


class TestItIsOneFigureAndNotThePerAssertionPlug:
    """Ruling R-FN's telescoping argument, graded rather than described."""

    def test_two_corrections_that_CANCEL_leave_nothing_outstanding(
        self, app, seed_user, seed_periods, db,
    ):
        """+$1,000.00 then -$1,000.00 on a card, and the books explain everything.

        2026-03-02: $500.00 spent on a card that owed nothing, and the owner declares
        that $500.00 is held on it.  The records held ``0.00 - 500.00 = -500.00`` just
        before, so that assertion's own correction is ``+1000.00``.

        2026-03-04: $200.00 refunded, and the owner declares $300.00 owed.  The
        running balance held ``500.00 + 200.00 = 700.00`` just before, so
        that assertion's correction is ``-1000.00``.

        The books for 2026-03-04 are ``0.00 - 500.00 + 200.00 = -300.00``,
        which is exactly what the owner declared -- so the OUTSTANDING
        difference is ``$0.00`` while neither per-assertion correction is
        anywhere near it.  A producer answering with the last correction would
        say ``-$1,000.00``; one answering with the largest would say
        ``+$1,000.00``.
        """
        with app.app_context():
            card = _card_owing(seed_user, db, "0.00")
            a_row_settled_on(
                seed_user, seed_periods[4], "500.00", date(2026, 3, 2), account=card,
            )
            a_balance_typed_on(
                seed_user, db, "500.00", date(2026, 3, 2), account=card,
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "200.00", date(2026, 3, 4),
                is_income=True, account=card,
            )
            a_balance_typed_on(
                seed_user, db, "-300.00", date(2026, 3, 4), account=card,
            )
            db.session.commit()

            ctx = BalanceContext.build(seed_user["user"].id)
            corrections = assembled_fold(card, ctx).corrections
            booked = {row.observed_on.civil: row.delta for row in corrections}

            # The per-assertion plugs are real and they are LARGE...
            assert booked[date(2026, 3, 2)] == Decimal("1000.00")
            assert booked[date(2026, 3, 4)] == Decimal("-1000.00")
            # ...and what the books cannot explain is none of them.
            difference = _difference(seed_user, card)
            assert difference.books == Decimal("-300.00")
            assert difference.amount == _ZERO


class TestTheBooksSideIsNotTheShippingFOLD:
    """The reset is what the books side must NOT apply."""

    def test_the_folded_balance_and_the_books_differ_on_an_asserted_day(
        self, app, seed_user, seed_periods, db,
    ):
        """A FIRING control over the producer this figure must not be read off.

        On a day carrying an assertion a card's cash fold answers with that
        assertion, because the replay RESETS the running total to it
        (``balance_at._assertions``).  Reading the difference off that fold
        would make it zero by construction; the books side is
        ``opening + SUM(postings)``: a card owing $1,000.00 and $150.00 more
        spent owes $1,150.00, where the owner declared $1,000.00.
        """
        with app.app_context():
            card = _card_owing(seed_user, db, "1000.00")
            a_row_settled_on(
                seed_user, seed_periods[4], "150.00", date(2026, 3, 3), account=card,
            )
            a_balance_typed_on(
                seed_user, db, "-1000.00", date(2026, 3, 3), account=card,
            )
            db.session.commit()

            ctx = BalanceContext.build(seed_user["user"].id)
            folded = balance_at.cash_balance_at(card, ctx, date(2026, 3, 3))
            difference = _difference(seed_user, card)

            assert folded == Decimal("-1000.00")
            assert difference.books == Decimal("-1150.00")
            assert folded - difference.books == difference.amount == Decimal("150.00")

    def test_checking_HOLDS_its_books_on_an_asserted_day(
        self, app, seed_user, seed_periods, db,
    ):
        """$1,000.00 opened and $150.00 spent: Checking holds $850.00, whatever was typed.

        The $1,000.00 typed for that day is a check (step#1226, ruling#5020), so the
        balance the screens show and the books the check is drawn against are one figure,
        and the $150.00 between them and what he typed is what is left to explain.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            db.session.commit()

            ctx = BalanceContext.build(seed_user["user"].id)
            folded = balance_at.cash_balance_at(
                seed_user["account"], ctx, date(2026, 3, 3),
            )
            difference = _difference(seed_user)

            assert folded == difference.books == Decimal("850.00")
            assert difference.amount == Decimal("150.00")


class TestTheQuestionDoesNotApplyToEveryAccount:
    """Two ``None`` answers, each a statement rather than a gap."""

    def test_a_MODELLED_account_answers_NOTHING(
        self, app, seed_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """An HYSA's assertion is mark-to-market, not a check against cash.

        Ruling **R-FO**: an account whose balance carries a modelled tier has
        no record of a price movement to discard, so the same subtraction there
        is its RETURN.  Captioning that as something the books cannot explain
        would name a model-vs-market gap as untracked spend -- on the
        developer's own Roth IRA it would read ``$4,523.33``.  Widening the
        question is finding **N-213**.
        """
        with app.app_context():
            hysa = create_account_of_type(
                seed_user, db.session, "HYSA", "Savings",
                anchor_balance=Decimal("5000.00"),
            )
            db.session.commit()

            assert _difference(seed_user, hysa) is None

    def test_an_account_that_has_ASSERTED_NOTHING_answers_NOTHING(
        self, app, seed_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """No declaration exists for the books to disagree with.

        Production-unreachable -- ``create_account`` writes an origination
        assertion and CHECKS that it landed -- and answered rather than raised,
        exactly as the walk answers it
        (:class:`~app.services.cash_ledger.CashLedgerWalk` documents both lists
        empty for this account).

        **The books are given and only the ASSERTION withheld**, which is what
        makes this case about the branch it names: an account with no OPENING
        record raises out of ``cash_ledger.account_opening_fact`` before the
        assertion question is ever reached, so withholding both would grade the
        wrong refusal.
        """
        with app.app_context():
            orphan = account_never_asserted(
                seed_user, db.session, name="Never asserted",
                opening_equity=Decimal("75.00"),
            )
            db.session.commit()

            assert _difference(seed_user, orphan) is None


class TestTheFigureIsScopedToItsOwnAccount:
    """One account's declaration is never measured against another's books."""

    def test_a_SECOND_account_answers_for_itself(
        self, app, seed_user, seed_periods, db,
    ):
        """Two Checking accounts, two different differences.

        The seeded account carries a ``$150.00`` difference; a second one built
        beside it carries none.  The producer takes the fold the read pass
        assembled for the account it was asked about, and that pass refuses a
        foreign account where it memoizes.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            other = create_account_of_type(
                seed_user, db.session, "Checking", "Second Checking",
                anchor_balance=Decimal("42.00"),
            )
            db.session.commit()

            seeded = _difference(seed_user)
            second = _difference(seed_user, other)

            assert seeded.asserted_on == date(2026, 3, 3)
            assert seeded.amount == Decimal("150.00")
            # The second account was created today with one typed figure, so
            # its own books explain its own declaration exactly.
            assert second.asserted_on != seeded.asserted_on
            assert second.amount == _ZERO

    def test_it_refuses_an_account_of_ANOTHER_owner(
        self, app, seed_user, seed_second_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """The read pass owns the ownership refusal, and it fires here too."""
        with app.app_context():
            intruder = BalanceContext.build(seed_second_user["user"].id)
            foreign = db.session.get(Account, seed_user["account"].id)

            with pytest.raises(ForeignAccountError):
                balance_at.cash_outstanding_difference(foreign, intruder)
