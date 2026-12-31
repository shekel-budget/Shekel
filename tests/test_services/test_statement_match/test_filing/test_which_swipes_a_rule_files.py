"""Which card swipes a standing rule files by itself: a new one, from a merchant whose answer names
a container, on a day a saved paycheck holds; and what the filing does to the balance.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.services import transaction_service

from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import BankDay, HowKnown, matches, payment_of, purchases_of
from tests._ledger_rows import a_purchase, a_transaction
from tests._statement_rows import a_rule, an_import
from tests._test_helpers import last_covered_day, resolved_amount, is_an_envelope, a_later_period

from ._helpers import MERCHANT, _groceries, _swipe, _file, _balance_on, _purchases_in, _story


class TestARuleFilesANewSwipeByItself:
    """The money property: consent given once files a line with no press."""

    def test_a_template_answer_files_the_swipe_and_moves_the_balance(self, app, seed_user):
        """Ruling **R-GH**'s worked example, end to end.

        The `$10.89` Food Lion swipe becomes a Groceries purchase dated the day
        the bank posted it, with nobody ticking anything -- and the BALANCE
        falls by exactly what the bank took, which is the fact that makes this
        a money door rather than a bookkeeping one.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            _swipe(seed_user, statement, posted_on=day)
            db.session.flush()
            before = _balance_on(seed_user, day + timedelta(days=2))

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert filing.filed_total == Decimal("-10.89")
            purchases = _purchases_in(envelope)
            assert [p.amount for p in purchases] == [Decimal("10.89")]
            assert purchases[0].side.bank_day == BankDay(day, HowKnown.BANK)
            assert _balance_on(seed_user, day + timedelta(days=2)) == (
                before - Decimal("10.89")
            )

    def test_the_act_records_that_a_rule_performed_it(self, app, seed_user):
        """Ruling **R-GT**: which consent this act had is stored, not derived.

        It is the whole reason the column exists -- the receipt and the review
        screen's badge partition on it -- and until this step every act on the
        developer's own database was a tick.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement)
            db.session.flush()

            _file(seed_user, statement)
            db.session.flush()

            (match,) = matches()
            assert match.filed_at_import is True

    def test_a_new_envelope_answer_mints_the_container_and_files_into_it(self, app, seed_user):
        """The second of the two container answers (ruling **R-GI**).

        Developer ruling 2026-08-26: it files too, rather than waiting for
        ``X-f6c`` to give the answer a template identity -- Amazon is 26 lines
        and `$1,323.06` of the developer's own year.
        """
        with app.app_context():
            a_rule(
                seed_user, "Amazon", envelope_name="Amazon",
                category_id=seed_user["categories"]["Groceries"].id,
            )
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-31.56", merchant="Amazon")
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert filing.outcome.envelopes_created == 1
            minted = (
                db.session.query(Transaction)
                .filter(Transaction.name == "Amazon")
                .one()
            )
            assert minted.tracks_purchases is True and is_an_envelope(minted.template) is True
            # Nothing budgeted it, so it budgets nothing and records only its
            # own purchases (``_container._NO_BUDGET``) -- priced by its
            # rule-less DEFINITION's one version since leaf 7b-3 of
            # balance:X-bi-7b (ruling R-BAL24), where it carried OWN $0.00.
            assert minted.is_placed is True
            assert minted.estimated_amount is None
            assert resolved_amount(minted) == Decimal("0.00")
            assert [p.amount for p in _purchases_in(minted)] == [
                Decimal("31.56"),
            ]
            # And the answer NAMES the definition from now on (N-328): the
            # stored rule's NEW-ENVELOPE columns became the TEMPLATE one.
            stored = db.session.query(MerchantRule).one()
            assert stored.template_id == minted.template_id
            assert stored.envelope_name is None
            assert stored.category_id is None

    def test_three_swipes_on_one_answer_share_one_minted_envelope(self, app, seed_user):
        """Finding **N-327**, on the door that has no press to bound it.

        The within-request registry is what stops a rule fragmenting its own
        budget line, and an import is one request -- so a pass filing three
        Amazon swipes into one period makes ONE Amazon envelope holding three
        purchases, not three envelopes.
        """
        with app.app_context():
            a_rule(
                seed_user, "Amazon", envelope_name="Amazon",
                category_id=seed_user["categories"]["Groceries"].id,
            )
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            for index, amount in enumerate(("-31.56", "-10.65", "-35.20")):
                _swipe(
                    seed_user, statement, amount=amount, merchant="Amazon",
                    posted_on=start + timedelta(days=index),
                    sequence_in_group=index,
                )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 3, "withheld": [], "refused": [],
            }
            assert filing.outcome.envelopes_created == 1
            minted = (
                db.session.query(Transaction)
                .filter(Transaction.name == "Amazon")
                .all()
            )
            assert len(minted) == 1
            # 31.56 + 10.65 + 35.20 = 77.41
            assert sum(p.amount for p in _purchases_in(minted[0])) == (
                Decimal("77.41")
            )

    def test_it_files_into_an_envelope_that_has_already_closed(self, app, seed_user):
        """Developer ruling 2026-08-26, on measurement.

        Of the 80 lines a rule would file on the developer's own year, 33 go
        into an envelope he had already marked paid and **ZERO** into one still
        open -- he settles ahead of the bank.  Ruling **R-FX** admits it on
        exactly these terms: the row's recorded figure IS its purchases, so a
        new one raises that cost by exactly what the bank showed.  A door that
        refused this would file nothing for Groceries, Gas or Kayla's.

        **The purchase that closed the envelope is EXPLAINED by the bank**
        (a second line for exactly its figure, which the exact tier pairs),
        since plan step ``bank_import:X-f6b-2``: ruling **bank_import:R-BI19**
        withholds a filing into an envelope holding a purchase no bank line
        explains, so this case now says what it always meant -- a CLOSED
        envelope takes the filing -- with the other safeguard out of the way.
        The withheld shape is the next case's.  The closed envelope is not
        itself a candidate for that second line: holding a purchase, it is
        worth ``$0.00`` to the offer (ruling **R-BAL81**).
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_purchase(
                seed_user, envelope, amount="130.11", description="Sams",
            )
            transaction_service.settle_from_entries(envelope)
            db.session.flush()
            assert envelope.status.is_settled is True
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-10.89")
            _swipe(
                seed_user, statement, amount="-130.11", merchant="Sam's Club",
                sequence_in_group=1,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            # 130.11 + 10.89: a ``purchases`` close IS its entries, so the row
            # now records the swipe the bank showed after it was closed.
            assert sorted(p.amount for p in _purchases_in(envelope)) == [
                Decimal("10.89"), Decimal("130.11"),
            ]

    def test_it_leaves_one_paid_at_a_single_amount_to_its_owner(self, app, seed_user):
        """Groceries paid at $500.00, and a $10.89 swipe that would take its place.

        Nobody presses anything at an import, so nothing is filed and the $500.00 stands: the
        line waits (a Decision on step#6239).
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            transaction_service.settle_transaction(envelope)
            db.session.flush()
            assert payment_of(envelope).amount == Decimal("500.00")
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-10.89")
            db.session.flush()

            assert _story(_file(seed_user, statement)) == {
                "filed": 0, "withheld": [], "refused": [],
            }
            assert purchases_of(envelope) == EMPTY_TUPLE
            assert payment_of(envelope).amount == Decimal("500.00")

    def test_an_envelope_holding_a_purchase_no_line_explains_withholds(self, app, seed_user):
        """Ruling **bank_import:R-BI19**, plan step ``bank_import:X-f6b-2``.

        The case above with the bank's `$130.11` line absent: the envelope's
        own ``Sams`` purchase is money the books already hold that no bank
        line explains, and the `$10.89` swipe the rule would file into the
        same envelope may be that purchase logged at another amount -- the
        21-of-150 shape the developer's 2026-09-15 import measured.  Until
        this step the door filed it (the case above was written against that
        door) and the near tier, whose figure bound the `$130.11` fails by
        a mile, reported nothing.  The clause names WHERE to look.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_purchase(
                seed_user, envelope, amount="130.11", description="Sams",
            )
            transaction_service.settle_from_entries(envelope)
            db.session.flush()
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-10.89")
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 0,
                "withheld": [
                    "your records already hold $130.11 leaving that no bank "
                    "line explains, inside Groceries, so recording it "
                    "automatically could count the same money twice",
                ],
                "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("130.11"),
            ]


    def test_a_purchase_dated_after_the_newest_line_withholds(self, app, seed_user):
        """**ruling#4889**'s example: `$50.00` logged two days after the
        bank's only line, `$54.12`.  Filed, Groceries would hold `$104.12` for
        one purchase; withheld, it holds the `$50.00` the owner wrote."""
        with app.app_context():
            envelope = _groceries(seed_user)
            day = seed_user["bootstrap_period"].start_date + timedelta(days=3)
            a_purchase(
                seed_user, envelope, amount="50.00", description=MERCHANT,
                purchased_on=day + timedelta(days=2),
            )
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-54.12", posted_on=day)
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 0,
                "withheld": [
                    "your records already hold $50.00 leaving that no bank "
                    "line explains, named for Food Lion or inside Groceries, "
                    "so recording it automatically could count the same money "
                    "twice",
                ],
                "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("50.00"),
            ]

    @pytest.mark.parametrize("bill, filed, withheld", [
        ("Food Lion Plus", 0, [
            "your records already hold $9.99 leaving that no bank line "
            "explains, named for Food Lion, so recording it automatically "
            "could count the same money twice",
        ]),
        ("Delivery plan", 1, []),
    ])
    def test_a_bill_planned_for_the_next_paycheck_withholds_by_its_name(
        self, app, seed_user, bill, filed, withheld,
    ):
        """**ruling#7803**: two days before its paycheck, a bill named for the
        store holds the `$54.12` back for the owner, and any other does not."""
        with app.app_context():
            envelope = _groceries(seed_user)
            later = a_later_period(seed_user)
            a_transaction(
                seed_user, name=bill, amount="9.99", period=later,
            )
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(
                seed_user, statement, amount="-54.12",
                posted_on=later.start_date - timedelta(days=2),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": filed, "withheld": withheld, "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == (
                [Decimal("54.12")] * filed
            )

    def test_an_empty_envelope_named_for_the_merchant_takes_both_swipes(self, app, seed_user):
        """An envelope with nothing bought from it yet is a plan, not money.

        `$500.00` set aside for Food Lion and two Food Lion swipes: both are
        filed, `$10.89` + `$54.12` = `$65.01`.  Counting the empty envelope as
        money the books already hold withheld the pair, each with *your
        records already hold $500.00 leaving*.
        """
        with app.app_context():
            envelope = _groceries(seed_user, name=MERCHANT)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-10.89")
            _swipe(
                seed_user, statement, amount="-54.12", sequence_in_group=1,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 2, "withheld": [], "refused": [],
            }
            assert filing.filed_total == Decimal("-65.01")
            assert sorted(p.amount for p in _purchases_in(envelope)) == [
                Decimal("10.89"), Decimal("54.12"),
            ]


class TestOnlyANewSwipeIsFiled:
    """Ruling **R-GI**: a rule applies to NEW swipe lines and nothing else."""

    def test_a_line_an_earlier_import_recorded_is_left_alone(self, app, seed_user):
        """The freshness rule, with its positive control beside it.

        Two swipes, one recorded by the import being filed and one by an
        earlier import.  Only the fresh one is filed -- and asserting that
        needs BOTH, because "one purchase exists" is equally true of a door
        that files everything and one that files nothing.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            earlier = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            _swipe(seed_user, earlier, amount="-12.23", posted_on=start)
            statement = an_import(seed_user)
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start + timedelta(days=1),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("10.89"),
            ]

    def test_running_the_door_twice_files_nothing_the_second_time(self, app, seed_user):
        """Idempotency, which is what makes a re-import safe.

        The second pass sees the same import id and the same lines -- but the
        first pass MATCHED them, so they are no longer unexplained and no rule
        can reach them.  A door without that property would double the money
        every time the owner re-uploaded an overlapping export.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement)
            db.session.flush()

            first = _file(seed_user, statement)
            db.session.flush()
            second = _file(seed_user, statement)
            db.session.flush()

            assert first.filed_count == 1
            assert _story(second) == {
                "filed": 0, "withheld": [], "refused": [],
            }
            assert second.says_nothing is True
            assert len(_purchases_in(envelope)) == 1


class TestAnAnswerlessMerchantIsLeftForTheOwner:
    """The three answers that place nothing, and the bar beside them."""

    @pytest.mark.parametrize("answer", ["none", "always_ask", "never"])
    def test_a_merchant_with_no_container_answer_files_nothing(self, app, seed_user, answer):
        """A rule that names no container REACHES nothing (ruling **R-GS**).

        *You have not said*, *ask me every time* and *never a purchase* place
        no money -- the first two because they name no destination and the
        third because it BARS one (ruling **R-GJ**).  All three leave the line
        on the review screen, and none of them is this pass WITHHOLDING
        anything, so none is reported as a withheld line.

        The answered Food Lion swipe files beside it in every arm, so the empty
        assertion cannot pass on a door that filed nothing at all.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            if answer == "always_ask":
                a_rule(seed_user, "Lowe's", always_ask=True)
            elif answer == "never":
                a_rule(seed_user, "Lowe's")
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            _swipe(
                seed_user, statement, amount="-55.47", merchant="Lowe's",
                posted_on=start,
            )
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start + timedelta(days=1),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("10.89"),
            ]

    def test_a_template_answer_that_reaches_no_row_here_files_nothing(self, app, seed_user):
        """An UNRESOLVED placement is not an act (``_placement``'s rule).

        The rule names a template whose row is in the BOOTSTRAP period, and the
        swipe falls in the next one, which holds none.  Substituting a
        different destination is how a suggestion becomes a guess.  It is not a
        WITHHELD line either: nothing about this pass's search is in doubt, the
        answer simply does not reach here.
        """
        with app.app_context():
            envelope = _groceries(seed_user, name="Gas", amount="120.00")
            period = a_later_period(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=period.start_date + timedelta(days=1),
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 0, "withheld": [], "refused": [],
            }
            assert _purchases_in(envelope) == EMPTY_LIST


class TestALineOutsideTheCalendarIsLeftAlone:
    """A swipe with no paycheck to belong to is not filed anywhere."""

    def test_a_swipe_past_the_last_saved_period_files_nothing(self, app, seed_user):
        """It is SKIPPED rather than refused, and that is the honest answer.

        A purchase is budgeted in the period holding the day it was made, so a
        swipe past the last saved payday has no budget for a rule to file it
        into -- and there is no destination to resolve, which is what
        ``_leftovers._one_creatable`` answers with no placement at all.  A door
        that guessed the nearest period would file already-spent money against
        the wrong paycheck.

        The in-calendar swipe files beside it, so the empty half cannot pass on
        a door that did nothing.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            _swipe(seed_user, statement, amount="-10.89", posted_on=start)
            beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(
                days=400,
            )
            _swipe(seed_user, statement, amount="-12.23", posted_on=beyond)
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert _story(filing) == {
                "filed": 1, "withheld": [], "refused": [],
            }
            assert [p.amount for p in _purchases_in(envelope)] == [
                Decimal("10.89"),
            ]
