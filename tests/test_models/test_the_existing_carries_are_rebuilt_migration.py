"""The carries made before the link are rebuilt from the change log, exactly or not at all.

**task#3995** under plan step **balance:X-ax**, **ruling#3981**:
migration ``5d7c1e9a3b84`` finds every carry-forward ``system.audit_log`` still
holds from before task#3989, links its envelope to the row it was folded into,
and gives that row back the amount it had before, so the amount model adds the
carried money as it does for a carry made today.

**The history is written the way the old code wrote it.**  :func:`_fold` settles
the envelope through the app's own close and writes the next paycheck's row as
``carry_forward_service`` did until task#3989: its resolved amount plus what
rolled, as its own figure, under ``is_override``, in ONE commit.  The database's
audit trigger records it, so what the migration reads is a log no case wrote by
hand, and each case's later edits are commits of their own.

Every envelope budgets ``$100.00`` unless its case says otherwise, and every
figure is worked by hand in the case that asserts it.  What a row is worth is
read through the amount model (:func:`_state`), never off a column.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.models.amount_ownership import AmountOwnership
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction import Transaction
from app.services import status_seam, template_amount_service, transaction_service
from app.services.amount_ownership import (
    declare_derived,
    derived_ownership,
    state_own_amount,
)
from tests._test_helpers import (
    add_entry,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    resolved_amount,
    run_migration_callable,
)
from tests._test_helpers import clear_the_schedule

_MIGRATION = load_migration_module(
    "5d7c1e9a3b84_the_existing_carries_are_rebuilt.py",
)
_LINK_MIGRATION = load_migration_module(
    "0ec92ce1634b_a_carry_names_the_row_it_rolled_into.py",
)

#: A day in ``seed_periods``' first paycheck, for every purchase a case records.
_DAY = date(2026, 1, 5)


class _State(NamedTuple):
    """What one row reads as: its worth, how it owns its amount, and its link."""

    worth: Decimal
    own_figure: Decimal | None
    is_override: bool
    rolled_into_id: int | None


def _envelope(db_session, seed_user, name="Spending Money"):
    """Return an every-paycheck envelope definition budgeting `$100.00`."""
    return make_expense_template(
        db_session, seed_user, "100.00",
        name=name, category_key="Groceries", is_envelope=True,
    )


def _spend(db_session, seed_user, row, *amounts) -> list:
    """Record a purchase of each of *amounts* on *row*; return every entry it holds, in order.

    Expires the row's entries, so the settle that follows reads all of them.
    """
    for amount in amounts:
        add_entry(db_session, seed_user, row, Decimal(amount), _DAY)
    db_session.flush()
    db_session.expire(row, ["entries"])
    return sorted(row.entries, key=lambda entry: entry.id)


def _bump(target, rolled) -> None:
    """Write what the old carry wrote on its target: its amount plus *rolled*, its own."""
    state_own_amount(target, resolved_amount(target) + Decimal(rolled))
    target.is_override = True


def _fold(db_session, source, target, rolled) -> None:
    """Carry *source* into *target* as the code before task#3989 did, in one commit.

    Args:
        db_session: The test session; what it holds is committed first, so the
            carry is a database transaction of its own.
        source: The Projected envelope, its purchases recorded.
        target: The row the unspent budget lands in.
        rolled: That unspent budget, worked by the case.
    """
    db_session.commit()
    transaction_service.settle_from_entries(source)
    _bump(target, rolled)
    db_session.commit()


def _first_price_from(db_session, template, day) -> None:
    """Date *template*'s one stated price from *day*, as a first price was at this revision.

    ``None`` takes the date away again, as ``7c2e9f4b1d60`` does on the way to
    head, whose app reads the row afterwards.
    """
    version, = template.amount_versions
    version.effective_date = day
    db_session.flush()


def _new_row(source, period, ownership, *, is_override) -> Transaction:
    """Return an unflushed row of *source*'s definition in *period*, as a carry made one.

    The two rows the old carry built itself: its override row, and a rule-less
    definition's placed row before its figure was written.
    """
    return Transaction(
        series_number=1, user_id=source.user_id, template_id=source.template_id,
        pay_period_id=period.id, scenario_id=source.scenario_id,
        account_id=source.account_id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        name=source.name, category_id=source.category_id,
        transaction_type_id=source.transaction_type_id,
        amount_ownership=ownership, due_date=period.start_date,
        is_override=is_override,
    )


def _upgrade(db_session) -> None:
    """Run the revision's own ``upgrade`` and commit it."""
    run_migration_callable(_MIGRATION.upgrade, db_session)
    db_session.commit()


def _downgrade(db_session) -> None:
    """Run the revision's own ``downgrade`` and commit it."""
    run_migration_callable(_MIGRATION.downgrade, db_session)
    db_session.commit()


def _state(db_session, row_id: int) -> _State:
    """Return what row *row_id* reads as, from a fresh load."""
    db_session.expire_all()
    row = db_session.get(Transaction, row_id)
    return _State(
        resolved_amount(row), row.estimated_amount, row.is_override, row.rolled_into_id,
    )


def _stored_rows(db_session) -> list:
    """Return every column this revision may write, for every transaction."""
    return db_session.execute(text(
        "SELECT id, estimated_amount, amount_source_id, is_override, rolled_into_id "
        "  FROM budget.transactions ORDER BY id"
    )).all()


def _set_back(source) -> None:
    """Set a settled envelope back to Projected, through the app's status seam."""
    status_seam.apply_status_change(source, ref_cache.status_id(StatusEnum.PROJECTED))


@pytest.fixture(name="carried")
def _carried(db, seed_user, seed_periods):
    """A generated envelope that spent `$40.00`, and the next paycheck's generated row.

    Not yet carried: the unspent budget is `100 - 40 = $60.00`, so a fold into
    the next row writes `100 + 60 = $160.00`.
    """
    template = _envelope(db.session, seed_user)
    source = generate_row_of(template, seed_periods[0])
    target = generate_row_of(template, seed_periods[1])
    _spend(db.session, seed_user, source, "40.00")
    return source, target


class TestEachKindOfTarget:
    """The target's own amount comes back as it was, and it is worth what it was."""

    def test_a_generated_row_is_priced_by_its_definition_again(self, db, carried):
        """Derived before the carry: derived again, unflagged, `100 + 60 = $160.00`."""
        source, target = carried
        _fold(db.session, source, target, "60.00")
        assert _state(db.session, target.id) == (Decimal("160.00"), Decimal("160.00"), True, None)

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, False, None)
        assert _state(db.session, source.id) == (Decimal("100.00"), None, False, target.id)

    def test_a_row_that_stored_its_definitions_price_is_derived(self, db, carried):
        """A figure with no flag is the copy every generated row held before c8f3a5d2e714.

        `$100.00` stored and unflagged, then the same `$60.00`: that revision
        emptied every such copy, and passed this row over because the carry had
        flagged it.
        """
        source, target = carried
        state_own_amount(target, Decimal("100.00"))
        _fold(db.session, source, target, "60.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, False, None)

    def test_a_figure_the_owner_typed_is_kept(self, db, carried):
        """Typed `$250.00`, then `$60.00` folded in: its own is `$250.00`, worth `$310.00`."""
        source, target = carried
        state_own_amount(target, Decimal("250.00"))
        target.is_override = True
        _fold(db.session, source, target, "60.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (
            Decimal("310.00"), Decimal("250.00"), True, None,
        )

    def test_a_generated_row_moved_before_the_carry_keeps_its_flag(self, db, carried):
        """Derived but flagged, the state a move leaves: both come back."""
        source, target = carried
        target.is_override = True
        _fold(db.session, source, target, "60.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, True, None)

    def test_a_generated_row_moved_since_the_carry_keeps_its_flag(
        self, db, seed_periods, carried,
    ):
        """The carry had already flagged it, so the move's own flag is in no image.

        Unflagged, the next generation pass would take the moved row for one it
        may put back.
        """
        source, target = carried
        _fold(db.session, source, target, "60.00")
        target.pay_period_id = seed_periods[2].id
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, True, None)

    def test_a_row_the_carry_made_owns_nothing(self, db, seed_user, seed_periods):
        """Inserted at `$60.00` under the flag: its own is `$0.00`, worth `$60.00`."""
        source = generate_row_of(_envelope(db.session, seed_user), seed_periods[0])
        _spend(db.session, seed_user, source, "40.00")
        db.session.commit()
        transaction_service.settle_from_entries(source)
        target = _new_row(
            source, seed_periods[1], AmountOwnership.own(Decimal("60.00")), is_override=True,
        )
        db.session.add(target)
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("60.00"), Decimal("0.00"), True, None)
        assert _state(db.session, source.id).rolled_into_id == target.id

    def test_a_row_the_rule_generated_in_the_carry_is_derived(
        self, db, seed_user, seed_periods,
    ):
        """The carry asked the rule for the row, then folded `$60.00` in: `$160.00`.

        The rule would have written this row in any case, so its definition
        prices it, where the row above exists only for what rolled.
        """
        template = _envelope(db.session, seed_user)
        source = generate_row_of(template, seed_periods[0])
        _spend(db.session, seed_user, source, "40.00")
        db.session.commit()
        transaction_service.settle_from_entries(source)
        target = generate_row_of(template, seed_periods[1])
        _bump(target, "60.00")
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, False, None)

    def test_a_row_placed_for_a_definition_with_no_rule_owns_nothing(
        self, db, seed_user, seed_periods,
    ):
        """Inserted derived like the one above, but no rule budgets it: worth `$60.00`.

        The log's two images are the same shape as the generated row's; that the
        definition has no rule is what tells them apart, and reading it as
        derived would add a `$100.00` nobody budgeted.
        """
        template = _envelope(db.session, seed_user)
        source = generate_row_of(template, seed_periods[0])
        clear_the_schedule(template)
        _spend(db.session, seed_user, source, "40.00")
        db.session.commit()
        transaction_service.settle_from_entries(source)
        target = _new_row(
            source, seed_periods[1], derived_ownership(AmountSourceEnum.TEMPLATE),
            is_override=False,
        )
        db.session.add(target)
        db.session.flush()
        state_own_amount(target, Decimal("60.00"))
        target.is_override = True
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("60.00"), Decimal("0.00"), True, None)


class TestARebuiltCarryFollowsItsEnvelope:
    """What changed on an envelope since its carry reaches the row it rolled into."""

    def test_a_chain_with_a_later_purchase(self, db, seed_user, seed_periods):
        """Three paychecks, and `$30.00` found on the first after both carries.

        As carried: A spent 20, so B was `100 + 80 = 180`; B spent 50, so C was
        `100 + 130 = 230`.  With A at 50: B is `100 + 50 = $150.00` and C is
        `100 + (150 - 50) = $200.00`.
        """
        template = _envelope(db.session, seed_user)
        first, second, third = (generate_row_of(template, p) for p in seed_periods[:3])
        _spend(db.session, seed_user, first, "20.00")
        _fold(db.session, first, second, "80.00")
        _spend(db.session, seed_user, second, "50.00")
        _fold(db.session, second, third, "130.00")
        assert _state(db.session, third.id).worth == Decimal("230.00")
        _spend(db.session, seed_user, first, "30.00")
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, first.id) == (Decimal("100.00"), None, False, second.id)
        assert _state(db.session, second.id) == (Decimal("150.00"), None, False, third.id)
        assert _state(db.session, third.id) == (Decimal("200.00"), None, False, None)

    def test_each_row_is_priced_on_its_own_due_date(
        self, db, seed_user, seed_periods,
    ):
        """`$100.00`, raised to `$120.00` from the second paycheck and `$150.00` from the third.

        The envelope spent 40 of 100 and the next row's own is 120, so the carry
        wrote `120 + 60 = $180.00`, and that is still what the row is worth.
        """
        template = _envelope(db.session, seed_user)
        _first_price_from(db.session, template, seed_periods[0].start_date)
        for amount, period in (("120.00", seed_periods[1]), ("150.00", seed_periods[2])):
            template_amount_service.set_amount(
                template, Decimal(amount), effective_on=period.start_date,
            )
        source, target = (generate_row_of(template, p) for p in seed_periods[:2])
        _spend(db.session, seed_user, source, "40.00")
        _fold(db.session, source, target, "60.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("180.00"), None, False, None)
        _downgrade(db.session)
        assert _state(db.session, target.id).own_figure == Decimal("180.00")

    def test_rows_due_before_the_first_price_take_it(self, db, seed_periods, carried):
        """The only price is dated after both rows are due: it held before that day too.

        `100 + (100 - 40) = $160.00`, as the app priced them.
        """
        source, target = carried
        _fold(db.session, source, target, "60.00")
        _first_price_from(db.session, source.template, seed_periods[3].start_date)

        _upgrade(db.session)

        _first_price_from(db.session, target.template, None)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, False, None)

    def test_a_purchase_removed_and_one_recosted_since(
        self, db, seed_user, seed_periods,
    ):
        """Spent 20 and 15 at the carry: `100 + 65 = 165`.  Now 25: `100 + 75 = $175.00`.

        The proof needs the `$35.00` the envelope held that day, which no live
        row adds up to any more.
        """
        template = _envelope(db.session, seed_user)
        source, target = (generate_row_of(template, p) for p in seed_periods[:2])
        kept, removed = _spend(db.session, seed_user, source, "20.00", "15.00")
        _fold(db.session, source, target, "65.00")
        kept.amount = Decimal("25.00")
        db.session.delete(removed)
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("175.00"), None, False, None)

    def test_purchases_older_than_the_log(self, db, seed_user, seed_periods):
        """The log no longer holds the purchases' own inserts, as after a prune.

        Spent 20, 15 and 5 at the carry: `100 + 60 = 160`.  The 20 was re-cost
        to 25 since, so its day's figure is what that write found; nothing has
        written the 15 since, so it is the live row's; the 5 was deleted since,
        so it is what the delete found.  And `$10.00` was added since, which the
        carry never saw.  Now `25 + 15 + 10 = 50` spent: `100 + 50 = $150.00`.
        """
        template = _envelope(db.session, seed_user)
        source, target = (generate_row_of(template, p) for p in seed_periods[:2])
        recosted, _, removed = _spend(
            db.session, seed_user, source, "20.00", "15.00", "5.00",
        )
        _fold(db.session, source, target, "60.00")
        db.session.execute(text(
            "DELETE FROM system.audit_log WHERE table_name = 'transaction_entries'"
        ))
        db.session.commit()
        recosted.amount = Decimal("25.00")
        db.session.delete(removed)
        _spend(db.session, seed_user, source, "10.00")
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("150.00"), None, False, None)

    @pytest.mark.parametrize("together", [True, False], ids=["one-carry", "two-carries"])
    def test_two_envelopes_into_one_row(
        self, db, seed_user, seed_periods, together,
    ):
        """Unspent 60 and 30 into one row: `100 + 60 + 30 = $190.00`, both linked.

        Its own amount is the one before the FIRST: the second carry found the
        first one's `$160.00` there.
        """
        template = _envelope(db.session, seed_user)
        first, second, target = (generate_row_of(template, p) for p in seed_periods[:3])
        _spend(db.session, seed_user, first, "40.00")
        _spend(db.session, seed_user, second, "70.00")
        if together:
            db.session.commit()
            transaction_service.settle_from_entries(first)
            transaction_service.settle_from_entries(second)
            _bump(target, "90.00")
            db.session.commit()
        else:
            _fold(db.session, first, target, "60.00")
            _fold(db.session, second, target, "30.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("190.00"), None, False, None)
        assert _state(db.session, first.id).rolled_into_id == target.id
        assert _state(db.session, second.id).rolled_into_id == target.id

    def test_an_envelope_set_back_and_carried_again_is_linked_once(self, db, carried):
        """The old code counted its `$60.00` twice: `100 + 60 + 60 = 220`.

        Linked once, the row is worth `100 + 60 = $160.00`.
        """
        source, target = carried
        _fold(db.session, source, target, "60.00")
        _set_back(source)
        _fold(db.session, source, target, "60.00")
        assert _state(db.session, target.id).worth == Decimal("220.00")

        _upgrade(db.session)

        assert _state(db.session, target.id) == (Decimal("160.00"), None, False, None)
        assert _state(db.session, source.id).rolled_into_id == target.id


class TestWhatIsNotACarry:
    """Writes that share a commit with a settle, and are left alone."""

    @pytest.mark.parametrize("stored", [None, "100.00"], ids=["derived", "template-copy"])
    def test_rows_generated_beside_a_settle(
        self, db, seed_user, seed_periods, stored,
    ):
        """A bank import settles one row of a definition and adds others: no link.

        The added row holds no flag, which a fold always set: it states no
        figure, or, before ``c8f3a5d2e714``, held its definition's price.
        """
        template = _envelope(db.session, seed_user)
        source = generate_row_of(template, seed_periods[0])
        _spend(db.session, seed_user, source, "40.00")
        db.session.commit()
        transaction_service.settle_from_entries(source)
        added = generate_row_of(template, seed_periods[1])
        if stored is not None:
            state_own_amount(added, Decimal(stored))
        db.session.commit()
        before = _stored_rows(db.session)

        _upgrade(db.session)

        assert _stored_rows(db.session) == before

    def test_a_carry_the_app_already_linked(self, db, seed_user, seed_periods):
        """Today's carry makes its row at `$0.00` under the flag, beside its link.

        Read as a fold, it would be a carry that wrote `$0.00` where `$60.00`
        rolled, and would stop the revision.
        """
        source = generate_row_of(_envelope(db.session, seed_user), seed_periods[0])
        _spend(db.session, seed_user, source, "40.00")
        db.session.commit()
        target = _new_row(
            source, seed_periods[1], AmountOwnership.own(Decimal("0.00")), is_override=True,
        )
        db.session.add(target)
        transaction_service.settle_from_entries(source, rolled_into=target)
        db.session.commit()
        before = _stored_rows(db.session)

        _upgrade(db.session)

        assert _stored_rows(db.session) == before
        assert _state(db.session, target.id).worth == Decimal("60.00")

    def test_a_target_deleted_since_is_named_and_passed_over(
        self, db, carried, capsys,
    ):
        """The money went with the row (ruling#3979): the envelope stays unlinked."""
        source, target = carried
        _fold(db.session, source, target, "60.00")
        target_id = target.id
        db.session.delete(target)
        db.session.commit()

        _upgrade(db.session)

        assert _state(db.session, source.id).rolled_into_id is None
        assert (
            f"1 carried-into row(s) deleted since, nothing to rebuild: [{target_id}]"
            in capsys.readouterr().out
        )


def _type_over(db_session, source, target, _periods):
    """The owner typed a figure over the carried one."""
    del db_session, source
    state_own_amount(target, Decimal("175.00"))


def _hand_back(db_session, source, target, _periods):
    """The owner took the template's amount on the carried-into row."""
    del db_session, source
    declare_derived(target, AmountSourceEnum.TEMPLATE)
    target.is_override = False


def _revert(db_session, source, target, _periods):
    """The envelope was set back to Projected."""
    del db_session, target
    _set_back(source)


def _delete_source(db_session, source, target, _periods):
    """The envelope was deleted, its purchases taken off the books first as the app does."""
    del target
    for entry in list(source.entries):
        db_session.delete(entry)
    db_session.flush()
    source.is_deleted = True


def _carry_elsewhere(db_session, source, target, periods):
    """The envelope was set back, then carried into a later row."""
    _set_back(source)
    later = generate_row_of(target.template, periods[2])
    _fold(db_session, source, later, "60.00")


def _reprice(db_session, source, target, _periods):
    """The definition's price was corrected for the days both rows are due."""
    del target
    for version in db_session.query(TemplateAmountVersion).filter_by(
        transaction_template_id=source.template_id,
    ):
        version.amount = Decimal("90.00")


def _unprice(db_session, source, target, _periods):
    """The definition states no price at all."""
    del target
    db_session.query(TemplateAmountVersion).filter_by(
        transaction_template_id=source.template_id,
    ).delete()


class TestWhatTheLogCannotRebuildStopsIt:
    """Never a guess: the revision names the row and writes nothing."""

    @pytest.mark.parametrize(("since", "reason"), [
        (_type_over, "its figure was written again after the carry"),
        (_hand_back, "its figure was written again after the carry"),
        (_revert, "envelope {source} is no longer paid"),
        (_delete_source, "envelope {source} is no longer paid"),
        (_carry_elsewhere, "envelope {source} was carried into more than one row"),
        (_reprice, "do not add up to the figure the carry wrote"),
        (_unprice, "envelope {source}'s definition states no price"),
    ])
    def test_it_names_the_row_and_writes_nothing(
        self, db, seed_periods, carried, since, reason,
    ):
        """One carry, one thing done since that the log cannot settle."""
        source, target = carried
        _fold(db.session, source, target, "60.00")
        source_id, target_id = source.id, target.id
        since(db.session, source, target, seed_periods)
        db.session.commit()
        before = _stored_rows(db.session)

        with pytest.raises(RuntimeError) as excinfo:
            _upgrade(db.session)
        db.session.rollback()

        message = str(excinfo.value)
        assert f"row {target_id} (carried from {source_id}): " in message
        assert reason.format(source=source_id) in message
        assert _stored_rows(db.session) == before

    def test_it_names_every_row_at_once_and_keeps_the_sound_one_waiting(
        self, db, seed_user, seed_periods,
    ):
        """Three carries, two of them written over since: both named, none rebuilt."""
        targets = []
        for name in ("Gas", "Food", "Clothes"):
            template = _envelope(db.session, seed_user, name)
            source, target = (generate_row_of(template, p) for p in seed_periods[:2])
            _spend(db.session, seed_user, source, "40.00")
            _fold(db.session, source, target, "60.00")
            targets.append(target)
        state_own_amount(targets[0], Decimal("175.00"))
        state_own_amount(targets[2], Decimal("175.00"))
        db.session.commit()
        ids = [target.id for target in targets]
        before = _stored_rows(db.session)

        with pytest.raises(RuntimeError) as excinfo:
            _upgrade(db.session)
        db.session.rollback()

        message = str(excinfo.value)
        assert message.startswith("X-ax: 2 past carry-forward(s) cannot be rebuilt")
        assert f"row {ids[0]} " in message and f"row {ids[2]} " in message
        assert f"row {ids[1]} " not in message
        assert _stored_rows(db.session) == before


class TestTheDowngradeFoldsEveryCarryBack:
    """Each row is worth what it was the moment before, stored as its own figure."""

    @pytest.mark.usefixtures("below_the_old_credit_drop")
    def test_a_chain_folds_to_todays_totals(self, db, seed_user, seed_periods):
        """The chain of :class:`TestARebuiltCarryFollowsItsEnvelope`: `$150.00`, `$200.00`.

        Today's totals and not the `$180.00` and `$230.00` the old carries
        wrote.  No link is left, so ``0ec92ce1634b`` downgrades behind it,
        below step#1034's drop, which took one of its CHECKs
        (``below_the_old_credit_drop``).
        """
        template = _envelope(db.session, seed_user)
        first, second, third = (generate_row_of(template, p) for p in seed_periods[:3])
        _spend(db.session, seed_user, first, "20.00")
        _fold(db.session, first, second, "80.00")
        _spend(db.session, seed_user, second, "50.00")
        _fold(db.session, second, third, "130.00")
        _spend(db.session, seed_user, first, "30.00")
        db.session.commit()
        _upgrade(db.session)

        _downgrade(db.session)

        assert _state(db.session, first.id) == (Decimal("100.00"), None, False, None)
        assert _state(db.session, second.id) == (
            Decimal("150.00"), Decimal("150.00"), True, None,
        )
        assert _state(db.session, third.id) == (
            Decimal("200.00"), Decimal("200.00"), True, None,
        )
        run_migration_callable(_LINK_MIGRATION.downgrade, db.session)
        run_migration_callable(_LINK_MIGRATION.upgrade, db.session)

    def test_a_carry_the_app_linked_is_folded_too(self, db, seed_user, seed_periods):
        """Today's carry beside an overspent one: `0 + 60 + 0 = $60.00`.

        The envelope that spent `$130.00` of its `$100.00` is linked and carries
        nothing, never `-$30.00`.
        """
        template = _envelope(db.session, seed_user)
        source, overspent = (generate_row_of(template, p) for p in seed_periods[:2])
        _spend(db.session, seed_user, source, "40.00")
        _spend(db.session, seed_user, overspent, "130.00")
        target = _new_row(
            source, seed_periods[2], AmountOwnership.own(Decimal("0.00")), is_override=True,
        )
        db.session.add(target)
        transaction_service.settle_from_entries(source, rolled_into=target)
        transaction_service.settle_from_entries(overspent, rolled_into=target)
        db.session.commit()

        _downgrade(db.session)

        assert _state(db.session, target.id) == (
            Decimal("60.00"), Decimal("60.00"), True, None,
        )
        assert _state(db.session, source.id).rolled_into_id is None
        assert _state(db.session, overspent.id).rolled_into_id is None

    def test_a_chain_with_no_price_refuses_and_writes_nothing(self, db, carried):
        """A carried row whose definition states no price has no total to write back."""
        source, target = carried
        transaction_service.settle_from_entries(source, rolled_into=target)
        _unprice(db.session, source, target, None)
        db.session.commit()
        before = _stored_rows(db.session)

        with pytest.raises(RuntimeError) as excinfo:
            _downgrade(db.session)
        db.session.rollback()

        assert str([source.id, target.id]) in str(excinfo.value)
        assert _stored_rows(db.session) == before

    def test_going_forward_again_rebuilds_what_has_not_moved(self, db, carried):
        """Up, down and up over an envelope unchanged since: the same rebuilt row."""
        source, target = carried
        _fold(db.session, source, target, "60.00")
        _upgrade(db.session)
        rebuilt = _stored_rows(db.session)

        _downgrade(db.session)
        assert _state(db.session, target.id) == (Decimal("160.00"), Decimal("160.00"), True, None)
        _upgrade(db.session)

        assert _stored_rows(db.session) == rebuilt
