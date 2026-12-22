"""
Shekel Budget App -- the ONE producer of a one-time transfer (task#5266)

A transfer that does not repeat is a RULE-LESS definition plus the one
transfer it places (ruling **R-BAL20**, as plan step ``balance:X-ci-1``
applied it to transfers).  ``app.services.one_time_transfer`` is the one door
that mints that shape, for the Transfers page and for the Transfer button on a
bank line (step#5047), and these cases grade each clause its module docstring
states:

* the DEFINITION carries the owner, both accounts, the category and the name,
  is live, and has no rule (``recurs`` is ``False`` on it and on its
  transfer);
* its PRICE is one version stated from the day the transfer is made, never
  its due date, and an edit of the amount from a day between the two, or
  before a back-dated due date, reaches the transfer (the module docstring's
  worked example, run);
* the transfer is due on its paycheck's START unless a day is stated
  (**R-BAL22**) and answers that day as its occurrence (**R-BAL94**), is born
  Projected and unflagged, and is priced ``derived(TEMPLATE)``;
* a NAME the owner holds, archived or not, is refused before anything is
  written, another owner's is not, and :func:`free_name` numbers a taken one
  so two equal payments in one paycheck are two definitions;
* a refusal from ``transfer_service`` (a transfer out of a card) propagates
  to the caller, who rolls the flushed definition back;
* its REMOVAL takes the definition with the transfer only when that was the
  definition's last transfer and it has no rule.

Every case builds through the producer and reads back through the app's own
readers (``transfer_amount`` asks the amount model), never through a
hand-built row.
"""
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.exceptions import ConflictError, ValidationError as ShekelValidationError
from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services.amount_ownership import derived_ownership
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    free_name,
    place_one_time_transfer,
    remove_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.template_amount_service import amount_versions, set_amount
from tests._test_helpers import (
    create_account_of_type,
    create_savings_account,
    make_every_period_rule,
    transfer_amount,
)


def _savings(seed_user):
    """A savings account for the money to enter, committed."""
    savings = create_savings_account(
        seed_user, db.session, "One-Time Savings", Decimal("0.00"),
    )
    db.session.commit()
    return savings


def _spec(seed_user, to_account, **overrides):
    """Return a $500.00 card-payment spec from the seed account, with *overrides*."""
    fields = {
        "user_id": seed_user["user"].id,
        "from_account_id": seed_user["account"].id,
        "to_account_id": to_account.id,
        "name": "Card Payment",
        "amount": Decimal("500.00"),
        "category_id": seed_user["categories"]["Rent"].id,
    }
    fields.update(overrides)
    return OneTimeTransferToPlace(**fields)


def _period(seed_user, seed_periods_today, index):
    """Return the derived paycheck at *index* off the owner's calendar."""
    period = calendar_for(seed_user["user"].id).period_by_id(
        seed_periods_today[index].id,
    )
    assert period is not None
    return period


def _place(seed_user, spec, period, **kwargs):
    """Place *spec* in *period* in the baseline, made on the period's start unless told."""
    kwargs.setdefault("today", period.start_date)
    return place_one_time_transfer(
        spec, period, scenario_id=seed_user["scenario"].id, **kwargs,
    )


def _owned(model, seed_user):
    """Count *model* rows of the seed owner's, pending ones included (autoflush)."""
    return db.session.query(model).filter_by(
        user_id=seed_user["user"].id,
    ).count()


class TestWhatTheProducerMints:
    """``place_one_time_transfer``: the definition, its price, its transfer."""

    def test_the_definition_carries_what_the_caller_said_and_has_no_rule(
        self, app, seed_user, seed_periods_today,
    ):
        """Owner, accounts, category, name; live; no rule, on it or its transfer."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _place(
                seed_user, _spec(seed_user, savings),
                _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()

            definition = db.session.get(TransferTemplate, xfer.transfer_template_id)
            assert (
                definition.user_id, definition.from_account_id,
                definition.to_account_id, definition.category_id,
                definition.name,
            ) == (
                seed_user["user"].id, seed_user["account"].id, savings.id,
                seed_user["categories"]["Rent"].id, "Card Payment",
            )
            assert definition.is_active is True
            assert definition.recurrence_rule is None
            assert definition.recurs is False
            assert xfer.recurs is False
            assert xfer.template is definition

    def test_a_definition_may_carry_no_category(
        self, app, seed_user, seed_periods_today,
    ):
        """The column is nullable, and the button may know no category."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _place(
                seed_user, _spec(seed_user, savings, category_id=None),
                _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()

            assert xfer.template.category_id is None
            assert xfer.category_id is None
            assert transfer_amount(xfer) == Decimal("500.00")

    def test_the_transfer_is_projected_unflagged_and_priced_by_its_definition(
        self, app, seed_user, seed_periods_today,
    ):
        """Projected, ``is_override`` False, ``derived(TEMPLATE)``, in its paycheck."""
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 5)
            xfer = _place(seed_user, _spec(seed_user, savings), period)
            db.session.commit()

            assert xfer.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert xfer.is_override is False
            assert xfer.amount_ownership == derived_ownership(
                AmountSourceEnum.TEMPLATE,
            )
            assert (
                xfer.user_id, xfer.from_account_id, xfer.to_account_id,
                xfer.pay_period_id, xfer.scenario_id, xfer.name,
                xfer.category_id,
            ) == (
                seed_user["user"].id, seed_user["account"].id, savings.id,
                period.period_id, seed_user["scenario"].id, "Card Payment",
                seed_user["categories"]["Rent"].id,
            )
            assert transfer_amount(xfer) == Decimal("500.00")

    def test_it_is_due_on_its_paychecks_start_and_answers_that_day(
        self, app, seed_user, seed_periods_today,
    ):
        """R-BAL22 with no day stated, and ``occurs_on = due_date`` (R-BAL94)."""
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 5)
            xfer = _place(seed_user, _spec(seed_user, savings), period)
            db.session.commit()

            assert xfer.due_date == period.start_date
            assert xfer.occurs_on == period.start_date

    def test_a_stated_day_is_its_due_date_and_its_occurrence(
        self, app, seed_user, seed_periods_today,
    ):
        """The button states the bank's day: three days into the paycheck here."""
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 5)
            bank_day = period.start_date + timedelta(days=3)
            xfer = _place(
                seed_user, _spec(seed_user, savings), period, due_date=bank_day,
            )
            db.session.commit()

            assert xfer.due_date == bank_day
            assert xfer.occurs_on == bank_day
            assert xfer.pay_period_id == period.period_id


class TestThePrice:
    """One version, stated from the day the transfer is made."""

    def test_the_one_version_is_dated_on_the_day_it_is_made(
        self, app, seed_user, seed_periods_today,
    ):
        """Made 12 days before its due date: the version says the made day."""
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 6)
            made_on = period.start_date - timedelta(days=12)
            xfer = _place(
                seed_user, _spec(seed_user, savings), period, today=made_on,
            )
            db.session.commit()

            versions = amount_versions(xfer.template)
            assert [
                (version.effective_date, Decimal(str(version.amount)))
                for version in versions
            ] == [(made_on, Decimal("500.00"))]

    def test_an_edit_between_the_made_day_and_the_due_date_reaches_it(
        self, app, seed_user, seed_periods_today,
    ):
        """The module docstring's first worked case, run.

        Made 12 days before it is due, at $500.00; the amount edited to
        $600.00 from 5 days before it is due.  The series is then
        {made: 500.00, due - 5: 600.00}, and the transfer reads the version
        in effect on its due date: due - 5's $600.00.  Dated on the due
        date instead, the series would be {due - 5: 600.00, due: 500.00}
        and the transfer would still read $500.00.
        """
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 6)
            due = period.start_date
            xfer = _place(
                seed_user, _spec(seed_user, savings), period,
                today=due - timedelta(days=12),
            )
            db.session.commit()

            set_amount(
                xfer.template, Decimal("600.00"),
                effective_on=due - timedelta(days=5),
            )
            db.session.commit()

            assert transfer_amount(xfer) == Decimal("600.00")

    def test_an_edit_from_before_a_back_dated_due_date_reaches_it(
        self, app, seed_user, seed_periods_today,
    ):
        """The module docstring's second worked case, run.

        Due 11 days before it is made, at $500.00; the amount edited to
        $600.00 from 5 days before it is due.  The series is then
        {due - 5: 600.00, made: 500.00}, and on the due date the version in
        effect is due - 5's: $600.00.
        """
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 6)
            due = period.start_date
            xfer = _place(
                seed_user, _spec(seed_user, savings), period,
                today=due + timedelta(days=11),
            )
            db.session.commit()

            set_amount(
                xfer.template, Decimal("600.00"),
                effective_on=due - timedelta(days=5),
            )
            db.session.commit()

            assert transfer_amount(xfer) == Decimal("600.00")


class TestTheName:
    """A taken name is refused unwritten; ``free_name`` numbers one."""

    def test_a_name_the_owner_holds_is_refused_before_anything_is_written(
        self, app, seed_user, seed_periods_today,
    ):
        """``ConflictError``, and the counts read through autoflush stay put.

        Counted WITHOUT a rollback first, so a definition the producer had
        added or flushed before raising would be counted: a rollback would
        take such a row back and make the case pass either way.
        """
        with app.app_context():
            savings = _savings(seed_user)
            _place(
                seed_user, _spec(seed_user, savings),
                _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()

            with pytest.raises(ConflictError, match="'Card Payment'"):
                _place(
                    seed_user,
                    _spec(seed_user, savings, amount=Decimal("75.00")),
                    _period(seed_user, seed_periods_today, 6),
                )

            assert _owned(TransferTemplate, seed_user) == 1
            assert _owned(Transfer, seed_user) == 1

    def test_an_archived_definitions_name_is_taken_too(
        self, app, seed_user, seed_periods_today,
    ):
        """``uq_transfer_templates_user_name`` covers archived definitions."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _place(
                seed_user, _spec(seed_user, savings),
                _period(seed_user, seed_periods_today, 5),
            )
            xfer.template.is_active = False
            db.session.commit()

            with pytest.raises(ConflictError):
                _place(
                    seed_user, _spec(seed_user, savings),
                    _period(seed_user, seed_periods_today, 6),
                )
            assert _owned(TransferTemplate, seed_user) == 1

    def test_another_owners_name_is_free(
        self, app, seed_user, seed_periods_today, seed_second_user,
    ):
        """Names are unique per owner: the second user's is no refusal, and not numbered."""
        with app.app_context():
            db.session.add(TransferTemplate(
                user_id=seed_second_user["user"].id,
                from_account_id=seed_second_user["account"].id,
                to_account_id=create_savings_account(
                    seed_second_user, db.session, "Theirs", Decimal("0.00"),
                ).id,
                name="Card Payment",
            ))
            db.session.commit()
            savings = _savings(seed_user)
            spec = _spec(seed_user, savings)

            # The other owner holds ``Card Payment``; this owner holds none.
            assert free_name(seed_user["user"].id, spec.name) == spec.name
            xfer = _place(
                seed_user, spec, _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()

            assert xfer.template.name == spec.name

    def test_free_name_numbers_a_taken_name_from_two(
        self, app, seed_user, seed_periods_today,
    ):
        """Free: itself.  Taken: ``(2)``.  Both taken: ``(3)``."""
        with app.app_context():
            savings = _savings(seed_user)
            owner = seed_user["user"].id
            assert free_name(owner, "Card Payment") == "Card Payment"

            _place(
                seed_user, _spec(seed_user, savings),
                _period(seed_user, seed_periods_today, 5),
            )
            assert free_name(owner, "Card Payment") == "Card Payment (2)"

            _place(
                seed_user, _spec(seed_user, savings, name="Card Payment (2)"),
                _period(seed_user, seed_periods_today, 5),
            )
            assert free_name(owner, "Card Payment") == "Card Payment (3)"

    def test_free_name_cuts_the_stem_so_the_name_fits_its_column(
        self, app, seed_user, seed_periods_today,
    ):
        """A 250-character wish: cut to 200; taken, 196 characters and `` (2)``."""
        with app.app_context():
            savings = _savings(seed_user)
            owner = seed_user["user"].id
            wanted = "x" * 250

            first = free_name(owner, wanted)
            assert first == "x" * 200
            _place(
                seed_user, _spec(seed_user, savings, name=first),
                _period(seed_user, seed_periods_today, 5),
            )

            second = free_name(owner, wanted)
            # 200 - len(" (2)") = 196 characters of the stem, then the number.
            assert second == "x" * 196 + " (2)"
            assert len(second) == 200
            xfer = _place(
                seed_user, _spec(seed_user, savings, name=second),
                _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()
            assert xfer.template.name == second

    def test_two_equal_payments_in_one_paycheck_are_two_transfers(
        self, app, seed_user, seed_periods_today,
    ):
        """step#5047, item 7: same accounts, amount and day, two definitions.

        Each is named by :func:`free_name`, as the button names its own, so
        neither the name constraint nor the occurrence index (keyed on the
        definition) is reached.
        """
        with app.app_context():
            savings = _savings(seed_user)
            period = _period(seed_user, seed_periods_today, 5)
            bank_day = period.start_date + timedelta(days=2)
            placed = []
            for _ in range(2):
                spec = _spec(
                    seed_user, savings,
                    name=free_name(seed_user["user"].id, "Card Payment"),
                )
                placed.append(_place(seed_user, spec, period, due_date=bank_day))
            db.session.commit()

            assert [xfer.template.name for xfer in placed] == [
                "Card Payment", "Card Payment (2)",
            ]
            assert placed[0].transfer_template_id != placed[1].transfer_template_id
            assert [
                (xfer.pay_period_id, xfer.due_date, transfer_amount(xfer))
                for xfer in placed
            ] == [(period.period_id, bank_day, Decimal("500.00"))] * 2


class TestARefusalOfTheTransfer:
    """``transfer_service`` refuses; the caller rolls the definition back."""

    def test_a_transfer_out_of_a_card_raises_for_the_caller_to_roll_back(
        self, app, seed_user, seed_periods_today,
    ):
        """Ruling CC-10's refusal propagates, after the definition was flushed.

        The definition IS pending when the refusal raises -- the docstring
        says so, and the count below grades it -- which is why every caller
        rolls back; after the rollback nothing of the owner's is left.
        """
        with app.app_context():
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Visa",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()

            with pytest.raises(ShekelValidationError, match="out of a credit card"):
                _place(
                    seed_user,
                    _spec(
                        seed_user, seed_user["account"],
                        from_account_id=card.id, name="Cash Advance",
                    ),
                    _period(seed_user, seed_periods_today, 5),
                )
            assert _owned(TransferTemplate, seed_user) == 1

            db.session.rollback()
            assert _owned(TransferTemplate, seed_user) == 0
            assert _owned(Transfer, seed_user) == 0


class TestTheRemoval:
    """``remove_one_time_transfer``: the transfer goes, and its definition only with its LAST.

    ``_is_last_transfer_of_its_definition``, the transfer twin of ruling
    **R-BAL23** (a definition with no rule and no transfer defines nothing):
    the definition goes when the transfer was its only one, and stays while
    it holds another transfer or carries a rule.  The undo of the Transfer
    button's act (step#5047) is its one caller, and the button's definition
    only ever holds its one transfer, so each case below but the first
    builds a shape the undo never meets, to grade the predicate itself
    (task#5699: its mutation to ``True`` failed no test).
    """

    def test_its_LAST_transfer_takes_the_definition_and_its_price(
        self, app, seed_user, seed_periods_today,
    ):
        """Placed alone: transfer, definition and price version all go."""
        with app.app_context():
            xfer = _place(
                seed_user, _spec(seed_user, _savings(seed_user)),
                _period(seed_user, seed_periods_today, 5),
            )
            db.session.commit()

            remove_one_time_transfer(xfer, seed_user["user"].id)
            db.session.commit()

            assert _owned(Transfer, seed_user) == 0
            assert _owned(TransferTemplate, seed_user) == 0
            assert db.session.query(TemplateAmountVersion).filter(
                TemplateAmountVersion.transfer_template_id.isnot(None),
            ).count() == 0

    def test_a_definition_holding_ANOTHER_transfer_stays(
        self, app, seed_user, seed_periods_today,
    ):
        """A second transfer of the same rule-less definition, a paycheck later, keeps it."""
        with app.app_context():
            first = _place(
                seed_user, _spec(seed_user, _savings(seed_user)),
                _period(seed_user, seed_periods_today, 5),
            )
            definition_id = first.transfer_template_id
            later = _period(seed_user, seed_periods_today, 6)
            other = transfer_service.create_transfer(
                transfer_service.TransferSpec(
                    user_id=seed_user["user"].id,
                    from_account_id=first.from_account_id,
                    to_account_id=first.to_account_id,
                    pay_period_id=later.period_id,
                    scenario_id=seed_user["scenario"].id,
                    amount_ownership=derived_ownership(AmountSourceEnum.TEMPLATE),
                    status_id=ref_cache.status_id(StatusEnum.PROJECTED),
                    category_id=first.category_id,
                    name=first.name,
                    transfer_template_id=definition_id,
                    due_date=later.start_date,
                    occurs_on=later.start_date,
                ),
            )
            db.session.commit()

            remove_one_time_transfer(first, seed_user["user"].id)
            db.session.commit()

            assert db.session.get(TransferTemplate, definition_id) is not None
            assert [
                (xfer.id, xfer.transfer_template_id)
                for xfer in db.session.query(Transfer).filter_by(
                    user_id=seed_user["user"].id,
                )
            ] == [(other.id, definition_id)]

    def test_a_definition_with_a_RULE_stays(
        self, app, seed_user, seed_periods_today,
    ):
        """Given a cadence, the transfer is one occurrence of its rule, which outlives it."""
        with app.app_context():
            xfer = _place(
                seed_user, _spec(seed_user, _savings(seed_user)),
                _period(seed_user, seed_periods_today, 5),
            )
            definition_id = xfer.transfer_template_id
            make_every_period_rule(db.session, xfer.template)
            db.session.commit()
            assert xfer.is_placed is False

            remove_one_time_transfer(xfer, seed_user["user"].id)
            db.session.commit()

            assert _owned(Transfer, seed_user) == 0
            definition = db.session.get(TransferTemplate, definition_id)
            assert definition is not None
            assert definition.recurs is True
