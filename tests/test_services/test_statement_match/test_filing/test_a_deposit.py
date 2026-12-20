"""A standing rule and a deposit: filed as income where the owner's answer names a category, and
withheld where the books may already hold it or the pass did not finish looking.
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import SettledDayBasisEnum
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.statement_match import rule_filed_acts

from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_rule,
    a_transaction,
    an_import,
)
from tests._test_helpers import resolved_amount

from ._helpers import _file, _balance_on, _story


class TestAStandingRuleFilesADepositByItself:
    """Ruling **R-HT(a)**, plan step ``bank_import:X-gj-2a``.

    **The money property in the other direction**: an INCOME answer is consent
    given once, so a deposit from that signature becomes an income row at
    import with no press -- the same act class **R-GH** consents to, because it
    CREATES a row from a new bank line and modifies nothing the owner made by
    hand.

    Measured on the developer's own account 2026-08-31: five ``Dividend
    Earned`` deposits worth `$0.79` dissolve under this rule, and they are 5 of
    the 16 lines his inbox holds.
    """

    def _deposit(self, seed_user, statement, *, amount="0.15", **kwargs):
        """Stage one recorded deposit from the ruled signature."""
        return a_bank_line(
            seed_user, statement, amount=amount, merchant="Dividend Earned",
            description="DIVIDEND EARNED (Dividend Earned)", **kwargs,
        )

    def test_an_income_answer_files_the_deposit_and_moves_the_balance(
        self, app, db, seed_user,
    ):
        """The whole act: the row, its category, its day, and the money.

        **The balance is asserted rather than the row alone**, which is the rule
        of this class's outflow twin, ``TestARuleFilesANewSwipeByItself`` in
        ``test_which_swipes_a_rule_files.py``: a row written with the wrong sign,
        the wrong day or a status the walk ignores is a row that exists and
        changes nothing.
        """
        with app.app_context():
            category = seed_user["categories"]["Salary"]
            a_rule(
                seed_user, "Dividend Earned", income_category_id=category.id,
            )
            statement = an_import(seed_user)
            # **PAST the anchor day, exactly as this class's outflow twin
            # stages it.**  The seeded account asserts `$1,000.00` on the
            # bootstrap period's first day, and a pre-cutover assertion RESETS
            # the walk -- so a row settled on that day is absorbed by the
            # assertion and the balance does not move, which would make this
            # case fail for a reason that is not about the rule.
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            self._deposit(seed_user, statement, amount="0.15", posted_on=day)
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            # POSITIVE, where the outflow twin's is negative: the receipt's
            # figure is the bank's own direction and this door now nets both.
            assert filing.filed_total == Decimal("0.15")
            recorded = (
                db.session.query(Transaction)
                .filter(
                    Transaction.account_id == seed_user["account"].id,
                    Transaction.category_id == category.id,
                )
                .all()
            )
            assert len(recorded) == 1
            # Priced by the definition the door mints (balance:X-bi-7b, R-BAL21).
            assert resolved_amount(recorded[0]) == Decimal("0.15")
            assert recorded[0].settled_on == day
            assert recorded[0].settled_day_basis_id == (
                ref_cache.settled_day_basis_id(SettledDayBasisEnum.OBSERVED)
            )
            # THE MONEY: the deposit is IN the balance, on the bank's own day.
            assert _balance_on(seed_user, day + timedelta(days=2)) == (
                before + Decimal("0.15")
            )

    def test_the_act_records_that_a_RULE_performed_it(
        self, app, db, seed_user,
    ):
        """**R-GT**: the receipt and the Filed-by-rules tab both read this.

        Without it the act lands on the Explained tab as though the owner had
        ticked it, and ``rule_filed_acts`` -- the receipt's own reader -- finds
        nothing to show an undo for.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            statement = an_import(seed_user)
            self._deposit(
                seed_user, statement,
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.flush()

            _file(seed_user, statement)
            db.session.flush()

            acts = rule_filed_acts(
                seed_user["user"].id, seed_user["account"].id,
            )
            assert len(acts) == 1

    def test_an_UNANSWERED_deposit_is_left_alone_and_is_not_withheld(
        self, app, db, seed_user,
    ):
        """The absence of a rule is not this pass withholding anything.

        A receipt reading *your rules withheld this* about a signature the
        owner has never answered for is false, and it is the sentence that
        makes a real withholding unreadable.
        """
        with app.app_context():
            statement = an_import(seed_user)
            self._deposit(
                seed_user, statement,
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.flush()

            filing = _file(seed_user, statement)

            assert _story(filing) == {
                "filed": 0, "withheld": [], "refused": [],
            }

    def test_an_ACCOUNT_WITH_ONLY_AN_INCOME_RULE_still_files(
        self, app, db, seed_user,
    ):
        """The pre-check's own case, and it would fail SILENTLY if wrong.

        ``_has_a_filing_rule`` short-circuits before the pass is derived at
        all, so an account whose only rules answer DEPOSITS would have filed
        nothing with no refusal, no withholding and nothing on the receipt --
        a door that returned early has nothing to report.  Staging an account
        that holds NO container rule is what makes this case grade the
        short-circuit rather than the arm downstream of it.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            statement = an_import(seed_user)
            self._deposit(
                seed_user, statement,
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert filing.filed_count == 1


class TestARuleWithholdsADepositTheBooksMayAlreadyHold:
    """The narrowing that makes filing a deposit SAFE (**R-GH**, **R-HT(a)**).

    **Recording a deposit the books already hold is the only way this door can
    count money twice**, and the outflow half's narrowing does not cover it:
    that one withholds where the pass did not finish LOOKING, which is a fact
    about a search.  A deposit's hazard is that its own pay period already
    holds unexplained income which could BE it.

    Under a human tick the card renders that warning and the person decides.
    There is no person here, so the rule withholds wherever the card would have
    warned -- and the sentence says which rows, so the owner can go and look.

    **Measured on the developer's own account 2026-08-31, over all 16
    recordable inflows**: quiet for the five dividends (`$0.12`-`$0.22`) and
    the three merchant credits (`$11.73`-`$28.29`), and firing for the seven
    payroll deposits and the `$200.00` member deposit -- whose period holds a
    `$2,473.38` row and a `$100.00` row, so `$200.00` is not provably outside
    them.  So it holds back exactly the line whose books cannot be shown to be
    missing it, and costs this step nothing it was built for.
    """

    def test_a_deposit_its_period_may_already_hold_is_WITHHELD(
        self, app, db, seed_user,
    ):
        """The money property: no row is written, and the receipt says why."""
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            # An unexplained income row of $100.00 in the SAME period, so a
            # $150.00 deposit is not provably outside it.
            a_transaction(
                seed_user, name="Some income", amount="100.00",
                income=True,
            )
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="150.00",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=day,
            )
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            filing = _file(seed_user, statement)
            db.session.flush()

            story = _story(filing)
            assert story["filed"] == 0
            assert story["refused"] == []
            assert len(story["withheld"]) == 1
            assert "count the same money twice" in story["withheld"][0]
            # **The FIGURE as money.**  This sentence is composed in a SERVICE,
            # so no template filter reaches it: it read a bare ``100.00``
            # beside a card reading ``$100.00`` until plan step
            # ``bank_import:X-gj-2b`` gave the fact ONE composer
            # (``ArrivalsAlreadyHeld.why_it_could_double_count``), which the
            # refund half reads too.
            assert "$100.00" in story["withheld"][0]
            assert "holds 100.00" not in story["withheld"][0]
            # THE MONEY: nothing moved.
            assert _balance_on(seed_user, day + timedelta(days=2)) == before

    def test_a_deposit_SMALLER_than_every_such_row_is_still_filed(
        self, app, db, seed_user,
    ):
        """The guard is a PROOF, not a threshold, and this is its other side.

        A deposit smaller than the SMALLEST unexplained income row in its
        period cannot be any subset of them, every one being positive -- so
        there is nothing for the owner to check and withholding it would be the
        warn-on-every-row shape this package measures money going through.
        **This is the case the whole step exists for**: the developer's five
        dividends sit in periods holding payroll rows worth thousands.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            a_transaction(
                seed_user, name="Payroll", amount="2473.38",
                income=True,
            )
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="0.15",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=day,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }

    def test_the_bound_is_the_SMALLEST_row_and_not_the_largest(
        self, app, db, seed_user,
    ):
        """The `min` this class's docstring rests on, graded at last.

        **Both cases above stage a period holding exactly ONE unexplained
        income row, where ``min`` and ``max`` are the same number** -- so the
        PROOF the guard rests on (*a deposit smaller than the smallest of them
        cannot be any subset of them, every one being positive*) was asserted
        by neither.  A mutation review flipped that ``min`` to ``max`` and this
        class stayed green; a pre-existing case elsewhere caught it, which is
        not the same as this class grading its own claim.

        Two rows and a deposit BETWEEN them is the discriminating shape, and it
        is the developer's own: his `$200.00` member deposit sits in a period
        holding `$2,473.38` and `$100.00`.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            a_transaction(
                seed_user, name="Big", amount="2473.38", income=True,
            )
            a_transaction(
                seed_user, name="Small", amount="100.00", income=True,
            )
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="200.00",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=day,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            # Under `max` the deposit is BELOW 2473.38 and would be filed;
            # under `min` it is at or above 100.00 and is withheld.
            story = _story(filing)
            assert story["filed"] == 0, story
            assert "count the same money twice" in story["withheld"][0]

    def test_the_DOORS_own_refusal_is_reported_as_a_withholding(
        self, app, db, seed_user,
    ):
        """A day the door refuses is a SENTENCE, not a refusal on the receipt.

        The branch that asks ``inflow.withheld`` before the rule's own
        narrowings was reachable by no case (mutation review 2026-08-31):
        deleting it left the deposit to reach the door and be REFUSED there
        instead, which files nothing either way but reports it as a failure
        rather than as something left for the owner.  The receipt's two
        registers mean different things and this is the one written for a
        person.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="0.15",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=date(2029, 1, 3),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            story = _story(filing)
            assert story["filed"] == 0
            assert story["refused"] == [], (
                "a day the pass can see is not a door refusal"
            )
            assert len(story["withheld"]) == 1
            assert "has not happened yet" in story["withheld"][0]

    def test_an_ARCHIVED_income_category_is_REPORTED_and_files_nothing(
        self, app, db, seed_user,
    ):
        """A rule naming a retired category is reported, never substituted for.

        Filing into a category the owner has archived would resurrect it
        silently; falling back to NO category would file the money somewhere
        they did not name, under a receipt saying their rule ran.  Both are the
        substitution :mod:`~._placement` refuses, so the answer is a sentence.
        """
        with app.app_context():
            category_id = seed_user["categories"]["Salary"].id
            a_rule(
                seed_user, "Dividend Earned", income_category_id=category_id,
            )
            # **Re-fetched INSIDE this context, never assigned on the bundle's
            # own object.**  ``seed_user`` was built in a different app
            # context, so mutating the instance it holds leaves the change in a
            # session this context never flushes -- and the case would go on
            # reading an ACTIVE category while claiming to test an archived
            # one.  Measured: the first draft did exactly that, and the deposit
            # was filed.  ``test_directory`` records the same trap.
            db.session.get(Category, category_id).is_active = False
            db.session.flush()
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="0.15",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=(
                    seed_user["bootstrap_period"].start_date
                    + timedelta(days=3)
                ),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            story = _story(filing)
            assert story["filed"] == 0
            assert len(story["withheld"]) == 1
            assert "archived" in story["withheld"][0]


class TestARuleWithholdsADepositThePassDidNotFinishLookingAt:
    """Ruling **R-GH**'s FIRST narrowing, in the inflow direction.

    **This class exists because the narrowing was missing and the omission
    moved money** (adversarial code review 2026-08-31).  ``_inflow_filings``
    asked only whether the deposit's own pay period already held unexplained
    income, and its docstring claimed that was *the only way this door can
    count money twice*.  It is not: ``_verdict.ruled`` withholds an outflow
    whenever the pass did not finish LOOKING, and a deposit has the same
    hazard.

    **The two guards have DISJOINT fail sets, which is why one cannot stand in
    for the other.**  ``arrivals_already_held_in`` tests the ROW's own span
    (``expected_on .. expected_through``), so it sees only rows in the
    deposit's pay period; the near tier reaches ACROSS periods by
    ``DAY_WINDOW``.  A candidate row one period over is invisible to the first
    and visible to the second -- which is the state this case stages.
    """

    def test_a_deposit_a_tier_DECLINED_to_conclude_about_is_not_filed(
        self, app, db, seed_user,
    ):
        """The money property: no row is written where the pass hedged.

        Two of the owner's own income rows sit either side of the deposit's
        figure, so the near tier CONTESTS it and declines rather than picking
        one -- the developer's own measured *Apple Music* shape, in the inflow
        direction.  The rows are in the period BEFORE the deposit, so the
        double-count guard is silent about them and only the search gap sees
        the collision.
        """
        with app.app_context():
            a_rule(
                seed_user, "Dividend Earned",
                income_category_id=seed_user["categories"]["Salary"].id,
            )
            # Two candidate rows in the BOOTSTRAP period, either side of the
            # figure, so no tier can choose between them.
            a_transaction(
                seed_user, name="Maybe this one", amount="1496.00",
                income=True,
            )
            a_transaction(
                seed_user, name="Or this one", amount="1504.00", income=True,
            )
            later = a_later_period(seed_user)
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="1500.00",
                merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
                posted_on=later.start_date,
            )
            db.session.flush()
            before = _balance_on(seed_user, later.start_date)

            filing = _file(seed_user, statement)
            db.session.flush()

            story = _story(filing)
            assert story["filed"] == 0, story
            assert len(story["withheld"]) == 1
            assert "did not finish looking" in story["withheld"][0]
            # THE MONEY: nothing was written, so nothing can be counted twice.
            assert _balance_on(seed_user, later.start_date) == before
