"""What a pass says it did: each effect counted, and which way the money went."""

from datetime import timedelta
from decimal import Decimal

from app.enums import StatusEnum
from app.extensions import db
from app.services.row_valuation import settled_figure
from app.services.statement_match import IncomeCreation, NewEnvelope, SkipRequest
from app.services.statement_match._outcome import FiledMerchant

from tests._filed_lines import an_envelope
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, a_rule, an_import, the_merchant_id

from ._helpers import _batch, _match, _creation


class TestEachEffectIsCounted:
    """A pass that reports only "done" is a pass nobody can check."""

    def test_it_counts_each_effect_separately(self, app, seed_user):
        """Settling, re-dating and recording are three different acts.

        A single "3 items applied" would hide which: settling books money the
        projection was holding forward, moving a day moves money already
        booked, and recording adds a movement the app did not have.
        """
        with app.app_context():
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            settle_line = a_bank_line(
                seed_user, statement, amount="-180.00", posted_on=day,
            )
            projected = a_transaction(
                seed_user, name="Electricity", amount="180.00",
            )
            correct_line = a_bank_line(
                seed_user, statement, amount="-42.00", posted_on=day,
                sequence_in_group=1,
            )
            settled = a_transaction(
                seed_user, name="Water", amount="42.00",
                status=StatusEnum.DONE, settled_on=day + timedelta(days=2),
            )
            swipe = a_bank_line(
                seed_user, statement, amount="-9.99", posted_on=day,
                sequence_in_group=2,
            )

            outcome = _batch(
                seed_user,
                matches=[
                    _match(
                        seed_user, line=settle_line,
                        transactions=[projected],
                    ),
                    _match(
                        seed_user, line=correct_line, transactions=[settled],
                    ),
                ],
                creations=[_creation(
                    swipe,
                    new_envelope=NewEnvelope(
                        name="Amazon",
                        category_id=seed_user["categories"]["Groceries"].id,
                    ),
                )],
            )

            assert outcome.applied_count == 3
            assert outcome.settled_count == 1
            assert outcome.corrected_count == 1
            assert outcome.recorded_count == 1
            assert outcome.envelopes_created == 1

    def test_only_the_create_arm_names_the_merchant_it_filed_for(self, app, seed_user):
        """``AppliedItem.merchant`` is the create door's fact and nobody else's.

        Plan step ``bank_import:X-gx``, finding **BI-495**: the page's offer
        to remember a store is a filter over the items that name a merchant,
        so a match, an income or a skip that named one would be asked about
        as spending.  Four arms, one merchant-bearing creation, one
        merchant-less creation: exactly one item carries a
        :class:`FiledMerchant`, and it is the line's own merchant as the door
        read it.  FIRING CONTROL: pass ``merchant=None`` from the creations
        arm and the named line's item reads ``None``.
        """
        with app.app_context():
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            matched_line = a_bank_line(
                seed_user, statement, amount="-180.00", posted_on=day,
                merchant="Duke Energy",
            )
            projected = a_transaction(
                seed_user, name="Electricity", amount="180.00",
            )
            named = a_bank_line(
                seed_user, statement, amount="-9.99", posted_on=day,
                sequence_in_group=1, merchant="Amazon",
            )
            nameless = a_bank_line(
                seed_user, statement, amount="-4.50", posted_on=day,
                sequence_in_group=2,
            )
            deposit = a_bank_line(
                seed_user, statement, amount="0.15", posted_on=day,
                sequence_in_group=3, merchant="Dividend Earned",
                description="DIVIDEND EARNED (Dividend Earned)",
            )
            to_skip = a_bank_line(
                seed_user, statement, amount="-1.00", posted_on=day,
                sequence_in_group=4, merchant="Walmart",
            )
            envelope = an_envelope(seed_user)
            db.session.commit()

            outcome = _batch(
                seed_user,
                matches=[_match(
                    seed_user, line=matched_line, transactions=[projected],
                )],
                creations=[
                    _creation(named, transaction_id=envelope.id),
                    _creation(nameless, transaction_id=envelope.id),
                ],
                incomes=[IncomeCreation(line_id=deposit.id)],
                skips=[SkipRequest(line_id=to_skip.id)],
            )

            assert outcome.applied_count == 5, outcome.refused
            by_line = {item.line_ids: item.merchant for item in outcome.applied}
            assert by_line == {
                (matched_line.id,): None,
                (named.id,): FiledMerchant(
                    merchant_id=the_merchant_id(seed_user, "Amazon"),
                    name="Amazon",
                ),
                (nameless.id,): None,
                (deposit.id,): None,
                (to_skip.id,): None,
            }

    def test_a_pass_that_only_confirms_counts_no_change(self, app, seed_user):
        """An applied item is not the same as a changed record.

        A match on a row already carrying the bank's own day writes no column,
        so an outcome that called each applied item a change would claim work
        that did not happen -- the distinction ``AcceptedMatch`` already draws
        for one act.
        """
        with app.app_context():
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            line = a_bank_line(
                seed_user, statement, amount="-180.00", posted_on=day,
            )
            row = a_transaction(
                seed_user, name="Electricity", amount="180.00",
                status=StatusEnum.DONE, settled_on=day,
            )

            outcome = _batch(seed_user, matches=[
                _match(seed_user, line=line, transactions=[row]),
            ])

            assert outcome.applied_count == 1
            assert (outcome.settled_count, outcome.corrected_count) == (0, 0)
            assert (outcome.redated_count, outcome.repriced_count) == (0, 0)

    def test_a_pass_that_only_reprices_counts_the_figure_it_moved(self, app, seed_user):
        """A pass that rewrites what a payment cost says so.

        Plan step **bank_import:X-f6d-1**, found by adversarial design review
        2026-08-22.  ``_apply_day`` decides its outcome on the DAY, so a
        repricing whose row ALREADY carries the bank's day reports
        ``"unchanged"`` and lands in neither the settled nor the corrected
        tally.  With no count of its own, the pass would say it had only
        confirmed a day.

        The fixture is the case above with ONE difference -- the figures
        disagree by four cents -- which is what makes it a control on the
        amount rather than on anything else.
        """
        with app.app_context():
            statement = an_import(seed_user)
            day = seed_user["bootstrap_period"].start_date
            line = a_bank_line(
                seed_user, statement, amount="-180.04", posted_on=day,
                merchant="Duke",
            )
            row = a_transaction(
                seed_user, name="Duke Energy", amount="180.00",
                status=StatusEnum.DONE, settled_on=day,
            )

            # -180.04 bank against a -180.00 row is -0.04, and every match
            # carries the difference it was reviewed against since plan step
            # bank_import:X-gj-1b.
            outcome = _batch(seed_user, matches=[
                _match(
                    seed_user, line=line, transactions=[row],
                    residual="-0.04",
                ),
            ])

            assert outcome.applied_count == 1
            assert outcome.settled_count == 0
            assert outcome.corrected_count == 0
            assert outcome.redated_count == 0
            assert outcome.repriced_count == 1
            db.session.expire_all()
            assert settled_figure(row) == Decimal("180.04")

    def test_an_empty_pass_is_not_an_error(self, app, seed_user):
        """A pass with no act in it is an outcome like any other."""
        with app.app_context():
            outcome = _batch(seed_user)

            assert outcome.applied_count == 0
            assert outcome.refused_count == 0


class TestAnActSaysWhichWayTheMoneyWENT:
    """An act's amount is the bank's own, and a refund is counted as one.

    Plan step ``bank_import:X-gj-2b``, ruling **R-II**.  A purchase is stored
    signed the other way from the bank's line, so an act that took the
    purchase's sign would say the bank TOOK the money it gave back, and an
    import's total would add two directions at once.

    **Both directions**, so a figure with a fixed sign fails one of them.
    """

    def _applied(self, seed_user, line, envelope):
        """Apply one creation and return what the pass did."""
        outcome = _batch(seed_user, creations=[
            _creation(line, transaction_id=envelope.id),
        ])
        assert outcome.applied_count == 1, outcome.refused
        return outcome

    def test_a_refund_reads_as_money_the_bank_gave_back(self, app, seed_user):
        """The line the merchant credit arrives on."""
        with app.app_context():
            envelope = a_transaction(
                seed_user, name="Amazon", amount="0.00", is_envelope=True,
            )
            a_rule(seed_user, "Amazon", template_id=envelope.template_id)
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="42.00",
                merchant="Amazon",
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()

            outcome = self._applied(seed_user, line, envelope)

            assert outcome.applied[0].amount == Decimal("42.00")
            assert (outcome.refunded_count, outcome.recorded_count) == (1, 0)

    def test_an_ordinary_swipe_still_reads_as_money_the_bank_took(self, app, seed_user):
        """The control, so the direction is read off the line and not fixed."""
        with app.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="60.00", is_envelope=True,
            )
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-10.89",
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            db.session.commit()

            outcome = self._applied(seed_user, line, envelope)

            assert outcome.applied[0].amount == Decimal("-10.89")
            assert (outcome.refunded_count, outcome.recorded_count) == (0, 1)
