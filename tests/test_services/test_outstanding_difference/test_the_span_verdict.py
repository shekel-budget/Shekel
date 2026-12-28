"""Whether a bank statement reconciles the span the figure covers, and every state it can take."""

from datetime import date
from decimal import Decimal

from app.services import bank_agreement
from app.services.balance_at import BalanceContext
from tests._dated_books import a_balance_typed_on, a_row_settled_on, an_account_opened_on
from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_import._placement_builder import _seed_import

from ._helpers import _ZERO, _difference, _resolved


class TestWhetherAStatementReconcilesTheSPAN:
    """The instrument's second half -- plan step X-f3c-3, ruling R-GY.

    A difference the books cannot explain means one thing over a span the bank
    has confirmed line by line and quite another over a span nobody has read,
    so the figure never travels without this beside it.

    **Every case here goes through the PUBLIC door**
    (``outstanding_difference.outstanding_difference``) rather than handing the
    fold a span of its own, which is what makes them grade the composition too:
    the span the verdict is about has to be the DIFFERENCE's own, and a test
    that supplied one could not tell a correct wiring from a wrong one.

    **Two are FIRING CONTROLS over the two zero-counts**, and each exists
    because the other cannot see its case.
    ``test_a_GAP_between_two_imports_is_not_reconciliation`` builds a span
    compared in full, agreeing on every day, whose middle two days no import
    covers.  ``test_imported_days_past_the_TWO_YEAR_drawing_bound_are_not_reconciliation``
    builds the mirror -- every day imported and every drawn day agreeing,
    while the comparison draws only the last two years.  *The mirror was built
    on days before the account's first cash fact until plan step
    balance:X-f3c-2b-2c (finding **BAL-616**, rulings **R-BAL285** and
    **R-BAL291**), which made every drawn day after the books open that an
    import covers a compared one: that fixture's days are all imported and
    drawn, so they are compared now, and its own case below says what it reads
    instead.*
    """

    def test_every_day_imported_compared_and_agreeing_RECONCILES(
        self, app, seed_user, seed_periods, db,
    ):
        """Books open 2026-03-01; two lines, two rows that match them.

        The span is 2026-03-02..2026-03-04.  The bank posts ``-50.00`` on the
        2nd and ``-25.00`` on the 4th; the app records ``50.00`` and ``25.00``
        of spend on those days; the 3rd is quiet on both sides.  Every day is
        inside the import's run, inside the drawn range and inside the app's
        records, and every residue is ``$0.00``.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, stated="1000.00",
                effective_on=date(2026, 3, 4), proved=True,
                period=(date(2026, 3, 2), date(2026, 3, 4)),
                lines=[(date(2026, 3, 2), "-50.00"),
                       (date(2026, 3, 4), "-25.00")],
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "50.00", date(2026, 3, 2),
                account=account,
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "25.00", date(2026, 3, 4),
                account=account,
            )
            a_balance_typed_on(
                seed_user, db, "425.00", date(2026, 3, 4),
                account=account,
            )
            db.session.commit()

            over = _resolved(seed_user, account).reconciliation

            assert (over.first_day, over.last_day) == (
                date(2026, 3, 2), date(2026, 3, 4),
            )
            assert over.day_count == 3
            assert over.compared == 3
            assert over.unchecked == 0
            assert over.unimported == 0
            assert over.disagreeing == 0
            assert over.reconciles is True

    def test_one_disagreeing_day_is_not_reconciliation(
        self, app, seed_user, seed_periods, db,
    ):
        """The same span, plus ``$10.00`` the app records and the bank does not.

        2026-03-03 carries a row and no line, so its residue is ``-10.00`` --
        while every other count stays clean, so the refusal is attributable to
        the day it happened on.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, stated="1000.00",
                effective_on=date(2026, 3, 4), proved=True,
                period=(date(2026, 3, 2), date(2026, 3, 4)),
                lines=[(date(2026, 3, 2), "-50.00"),
                       (date(2026, 3, 4), "-25.00")],
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "50.00", date(2026, 3, 2),
                account=account,
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "10.00", date(2026, 3, 3),
                account=account,
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "25.00", date(2026, 3, 4),
                account=account,
            )
            a_balance_typed_on(
                seed_user, db, "415.00", date(2026, 3, 4),
                account=account,
            )
            db.session.commit()

            over = _resolved(seed_user, account).reconciliation

            assert over.unchecked == 0
            assert over.unimported == 0
            assert over.disagreeing == 1
            assert over.reconciles is False

    def test_a_GAP_between_two_imports_is_not_reconciliation(
        self, app, seed_user, seed_periods, db,
    ):
        """A day between two imports is NOT COMPARED, and ``unimported`` says why.

        Books open 2026-02-28.  One import's lines run 2026-03-01..2026-03-02
        and the next's 2026-03-05..2026-03-06, so 2026-03-03 and 2026-03-04 sit
        inside neither run.  Every line has a matching row, and the books are
        quiet on those two days.  The bank may have posted lines nobody has
        imported in that gap, so its movement there is UNKNOWN, and a day only
        one record covers is never compared (finding **BAL-650**, ruling
        **R-BAL291**): 4 of the 6 days are compared and 2 are unchecked, and
        the 2 are exactly the ``unimported`` ones, which names the REASON.
        ``unchecked`` refuses the span too, so dropping either term leaves it
        unreconciled.  *Until plan step balance:X-f3c-2b-2c the gap days were
        compared against a bank movement of ``0.00`` nobody imported -- 6
        compared, 0 unchecked -- and the ``unimported`` term was the only thing
        between this span and "reconciled".*

        **Each import's stored period is its own LINE EXTREMES**, which is what
        the checking file declares; an adversarial review caught a first
        version seeding a period wider than its lines, which no reader could
        write until the card's (``test_bank_agreement/test_the_declared_days``).
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 2, 28))
            _seed_import(
                db, account, stated="1000.00",
                effective_on=date(2026, 3, 2), proved=True,
                lines=[(date(2026, 3, 1), "-50.00"),
                       (date(2026, 3, 2), "-20.00")],
                file_name="first.csv",
            )
            _seed_import(
                db, account,
                lines=[(date(2026, 3, 5), "-25.00"),
                       (date(2026, 3, 6), "-10.00")],
                file_name="second.csv",
            )
            for day, amount in (
                (date(2026, 3, 1), "50.00"), (date(2026, 3, 2), "20.00"),
                (date(2026, 3, 5), "25.00"), (date(2026, 3, 6), "10.00"),
            ):
                a_row_settled_on(
                    seed_user, seed_periods[4], amount, day,
                    account=account,
                )
            a_balance_typed_on(
                seed_user, db, "395.00", date(2026, 3, 6),
                account=account,
            )
            db.session.commit()

            over = _resolved(seed_user, account).reconciliation

            # Every day both records cover is clean...
            assert (over.first_day, over.last_day) == (
                date(2026, 3, 1), date(2026, 3, 6),
            )
            assert over.day_count == 6
            assert over.compared == 4
            assert over.disagreeing == 0
            # ...and the two days inside no statement's lines are the two
            # nothing compared: 6 - 4 = 2 unchecked, all of them unimported,
            # so none is an imported day left undrawn.
            assert over.imported == 4
            assert over.unimported == 2
            assert over.unchecked == 2
            assert over.imported_unchecked == 0
            assert over.reconciles is False

    def test_a_books_day_before_the_first_entry_is_COMPARED_not_unchecked(
        self, app, seed_user, seed_periods, db,
    ):
        """The fixture the mirror control used to stand on, and its answer now.

        ``create_account_of_type`` opens an account's books before every day a
        fixture could date -- 2026-01-01 here, the day before the owner's
        earliest pay period -- while its origination assertion sits on
        2026-03-19.  So the span runs 2026-01-02..2026-03-19 and an import
        covers every day of it.  Every one of the 77 is a day the books claim,
        so every one is compared (finding **BAL-616**, ruling **R-BAL285**):
        Jan 2's ``-40.00`` line has no row and DISAGREES, and the ``15.00``
        row matches Mar 19's line.  It still does not reconcile, now for the
        money the bank moved and the books never recorded.  *Before plan step
        balance:X-f3c-2b-2c it read 1 compared, 76 unchecked, 0 disagreeing:
        76 days fell before the first cash fact and were never compared.*
        """
        with app.app_context():
            late = create_account_of_type(
                seed_user, db.session, "Checking", "Late Checking",
                anchor_balance=Decimal("500.00"),
            )
            _seed_import(
                db, late, stated="500.00",
                effective_on=date(2026, 3, 19), proved=True,
                period=(date(2026, 1, 2), date(2026, 3, 19)),
                lines=[(date(2026, 1, 2), "-40.00"),
                       (date(2026, 3, 19), "-15.00")],
            )
            a_row_settled_on(
                seed_user, seed_periods[5], "15.00", date(2026, 3, 19),
                account=late,
            )
            db.session.commit()

            resolved = _resolved(seed_user, late)
            over = resolved.reconciliation

            assert resolved.difference.opened_on == date(2026, 1, 1)
            assert resolved.difference.asserted_on == date(2026, 3, 19)
            # 30 days of January from the 2nd, 28 of February, 19 of March.
            assert over.day_count == 77
            assert over.unimported == 0
            assert over.compared == 77
            assert over.unchecked == 0
            assert over.disagreeing == 1
            assert over.reconciles is False

    def test_imported_days_past_the_TWO_YEAR_drawing_bound_are_not_reconciliation(
        self, app, seed_user, seed_periods, db,
    ):
        """A FIRING control over the ``unchecked`` term.

        The seeded account's books open 2024-01-04 and a balance is declared
        for 2026-03-03, so the span is 2024-01-05..2026-03-03, 789 days.  One
        statement's lines run 2024-01-05..2026-03-03, so EVERY day of the span
        is imported (``unimported`` is zero).  The comparison draws at most
        the last 731 days (``bank_agreement._MAX_COMPARED_DAYS``), from
        2024-03-03, so 2024-01-05..2024-03-02 -- 27 + 29 + 2 = 58 days -- are
        imported and never compared.  Every drawn day agrees: the two 2026
        lines have their rows and the rest are quiet on both sides, while the
        2024 line sits among the undrawn days.  So ``unchecked`` is the ONLY
        reason this span does not reconcile; drop the term and it reads as
        reconciled.

        **Built on the drawing bound, not on a window wider than its lines.**
        Since plan step balance:X-f3c-2b-2c every drawn day after the books
        open that an import covers is compared (rulings **R-BAL285**,
        **R-BAL291**), so a books day goes imported and uncompared only where
        the comparison does not DRAW it; and it draws every day a file
        declares, line or none (**finding#1516**), so the bound is all
        that leaves one out.  One mis-dated line is enough to stretch a
        statement past the bound, which is why the page draws one.
        """
        with app.app_context():
            a_balance_typed_on(seed_user, db, "925.00", date(2026, 3, 3))
            _seed_import(
                db, seed_user["account"],
                lines=[(date(2024, 1, 5), "-5.00"),
                       (date(2026, 3, 2), "-50.00"),
                       (date(2026, 3, 3), "-25.00")],
            )
            a_row_settled_on(seed_user, seed_periods[4], "50.00", date(2026, 3, 2))
            a_row_settled_on(seed_user, seed_periods[4], "25.00", date(2026, 3, 3))
            db.session.commit()

            over = _resolved(seed_user).reconciliation
            agreement = bank_agreement.bank_agreement(
                seed_user["account"], BalanceContext.build(seed_user["user"].id),
            )

            # WHY the 58 are unchecked, read off the comparison itself: it
            # drew from 2024-03-03, so those days are not among its days at
            # all -- and every day it did draw is one both records cover.
            assert agreement.span.first_day == date(2024, 3, 3)
            assert all(day.compared for day in agreement.days)
            assert (over.first_day, over.last_day) == (
                date(2024, 1, 5), date(2026, 3, 3),
            )
            # 2024-01-05 through 2026-03-03 inclusive: 362 + 365 + 62.
            assert over.day_count == 789
            assert over.unimported == 0
            assert over.compared == 731
            assert over.unchecked == 58
            # All 58 are imported: 789 imported - 731 compared.
            assert over.imported_unchecked == 58
            # Every drawn day agrees, so nothing but ``unchecked`` is left to
            # refuse this span.
            assert over.disagreeing == 0
            assert over.reconciles is False

    def test_an_EMPTY_span_reconciles_NOTHING(
        self, app, seed_user, seed_periods, db,
    ):
        """A span with no day in it satisfies "nothing disagreed" for free.

        The state every account is CREATED in: the books open and the
        origination assertion lands on ONE day, so no day lies between them.
        Reported as zero days rather than as agreement, which is the difference
        between "the bank checked this and it is fine" and "there was nothing
        to check".
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, stated="1000.00",
                effective_on=date(2026, 3, 4), proved=True,
                lines=[(date(2026, 3, 2), "-50.00"),
                       (date(2026, 3, 4), "-25.00")],
            )
            db.session.commit()

            resolved = _resolved(seed_user, account)

            assert resolved.difference.span.is_empty is True
            assert resolved.reconciliation.day_count == 0
            assert resolved.reconciliation.compared == 0
            assert resolved.reconciliation.disagreeing == 0
            assert resolved.reconciliation.reconciles is False

    def test_an_account_with_NO_statement_has_NO_verdict(
        self, app, seed_user, seed_periods, db,
    ):
        """An absence, never an empty comparison.

        "Nobody has imported a statement" and "the statements say nothing
        disagrees" are different answers, and a surface printing the second for
        the first would tell an owner their books had been checked.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            db.session.commit()

            resolved = _resolved(seed_user)

            assert resolved.difference.amount == Decimal("150.00")
            assert resolved.reconciliation is None


class TestTheStatesADVERSARIALReviewAskedFor:
    """Four shapes the code reaches that its first build left ungraded."""

    def test_a_BACK_DATED_assertion_BELOW_the_books_never_governs(
        self, app, seed_user, seed_periods, db,
    ):
        """Finding N-400's state reaches this figure at all -- and it does not.

        Nothing bounds an assertion at its account's ``opened_on``
        (``anchor_service.resolve_observation_day`` bounds it at the calendar's
        floor and at today), so an owner CAN declare a balance for a day the
        books did not exist on.  Books open 2026-03-10 at ``$500.00``; a
        declaration of ``$600.00`` is then back-dated to 2026-03-05, below
        them.

        **It changes nothing here, and that is the finding.**  The walk orders
        by ``observed_on`` ascending, so the GOVERNING assertion is still the
        origination on 2026-03-10 -- a back-dated row cannot become the latest.
        A first version of this case asserted the opposite (that the span would
        INVERT and the figure would read ``$100.00``) and failed, which is how
        the claim was caught: ``BooksSpan.is_empty``'s docstring had named
        N-400 as one of its two states and no such state exists.

        So N-400 remains a defect about what the app will STORE -- owned by
        ``X-f3c-2b-3`` -- and not one about what this figure answers.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 10))
            a_balance_typed_on(
                seed_user, db, "600.00", date(2026, 3, 5),
                account=account,
            )
            db.session.commit()

            difference = _difference(seed_user, account)

            assert difference.opened_on == date(2026, 3, 10)
            # The ORIGINATION still governs, not the back-dated row.
            assert difference.asserted_on == date(2026, 3, 10)
            assert difference.asserted == Decimal("500.00")
            assert difference.books == Decimal("500.00")
            assert difference.amount == _ZERO
            # Empty because the books open ON the governing declaration's day,
            # which is the only way this state is reachable.
            assert difference.span.is_empty is True

    def test_TWO_assertions_on_ONE_day_take_the_LAST(
        self, app, seed_user, seed_periods, db,
    ):
        """The governing declaration is the last one TYPED, not the first.

        The shape this arc measured on production Checking 2026-04-15 -- three
        balances recorded in one day with no transaction between them.  The
        walk orders ``(observed_on, created_at, id)`` ascending, so
        ``anchor_facts[-1]`` is the row ``cash_ledger.resolve_anchor`` calls
        current; a producer taking the FIRST of the day would answer
        ``$900.00`` here.

        Books ``$1,000.00``, one ``$150.00`` expense, two declarations for
        2026-03-03: ``$900.00`` then ``$1,000.00``.  The books produce
        ``1000 - 150 = 850``, so the outstanding difference is ``$150.00`` and
        not ``$50.00``.
        """
        with app.app_context():
            a_row_settled_on(seed_user, seed_periods[4], "150.00", date(2026, 3, 3))
            a_balance_typed_on(
                seed_user, db, "900.00", date(2026, 3, 3),
            )
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            db.session.commit()

            difference = _difference(seed_user)

            assert difference.asserted_on == date(2026, 3, 3)
            assert difference.asserted == Decimal("1000.00")
            assert difference.books == Decimal("850.00")
            assert difference.amount == Decimal("150.00")

    def test_a_CREDIT_CARD_is_served_and_its_signs_are_LEDGER_NATIVE(
        self, app, seed_user, seed_periods, db,
    ):
        """A liability the cash detail page serves, and nothing else covered.

        ``classify_account`` answers PLAIN for a Credit Card -- it carries no
        amortization, interest, appreciation or parameters -- and
        ``_cash_page.cash_detail_wrong_type`` serves it, so this card renders
        there.  Every figure is LEDGER-NATIVE, so an owed balance is NEGATIVE
        on both sides.

        The books open at ``-$200.00`` owed; a ``$50.00`` purchase settles,
        taking them to ``-$250.00``; the owner declares ``-$300.00``.  The
        difference is ``-300 - (-250) = -50.00`` -- fifty dollars of spend the
        card has and the books do not, which is the same MEANING the sign
        carries on an asset and the opposite direction of travel.

        **The declaration is dated the FROZEN TODAY**, because
        ``create_account_of_type`` dates its origination assertion the day
        before -- so a declaration on an earlier day would not be the governing
        one and this case would grade the origination instead.
        """
        with app.app_context():
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Visa",
                anchor_balance=Decimal("-200.00"),
            )
            a_row_settled_on(
                seed_user, seed_periods[5], "50.00", date(2026, 3, 20),
                account=card,
            )
            a_balance_typed_on(
                seed_user, db, "-300.00", date(2026, 3, 20),
                account=card,
            )
            db.session.commit()

            difference = _difference(seed_user, card)

            assert difference.opening_equity == Decimal("-200.00")
            assert difference.asserted == Decimal("-300.00")
            assert difference.books == Decimal("-250.00")
            assert difference.amount == Decimal("-50.00")

    def test_a_span_of_TWO_YEARS_costs_no_day_list(
        self, app, seed_user, seed_periods, db,
    ):  # pylint: disable=unused-argument
        """The seeded account's own span is 789 days, and that is the ordinary case.

        Its books open 2024-01-04 and a declaration lands 2026-03-03, so the
        span is far wider than ``bank_agreement``'s two-year drawing bound --
        which is what makes ``unchecked`` the term that carries the answer on a
        production-shaped account rather than an exotic one.

        **``day_count`` is arithmetic and never a materialised list**: the
        span's first day is ``opened_on + 1``, and ``opened_on`` is
        user-supplied through the restatement form with no lower bound, so a
        mis-typed year would otherwise allocate tens of thousands of dates on
        every render of this card.
        """
        with app.app_context():
            a_balance_typed_on(
                seed_user, db, "1000.00", date(2026, 3, 3),
            )
            _seed_import(
                db, seed_user["account"], stated="1000.00",
                effective_on=date(2026, 3, 3), proved=True,
                lines=[(date(2026, 3, 2), "-50.00"),
                       (date(2026, 3, 3), "-25.00")],
            )
            db.session.commit()

            over = _resolved(seed_user).reconciliation

            # 2024-01-05 through 2026-03-03 inclusive: 362 + 365 + 62.
            assert over.day_count == 789
            assert over.compared == 2
            assert over.unchecked == 787
            assert over.reconciles is False
