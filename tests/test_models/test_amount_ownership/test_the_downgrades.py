"""Migration b3f7c2a9d514's downgrade guard, driven directly: it refuses to restore NOT NULL over
a derived transaction or transfer, and passes a population that owns its figures.
"""


import pytest

from app import ref_cache
from app.enums import AmountSourceEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from tests._test_helpers import load_migration_module, repriced_by_the_owner

from ._helpers import _make_transaction, _make_transfer


_MIGRATION = load_migration_module("b3f7c2a9d514_amount_ownership.py")


class TestTheDowngradeRefusesToInventAFigure:
    """Migration ``b3f7c2a9d514``'s only non-DDL logic, driven directly.

    ``refuse_rows_without_a_figure`` is module-level for exactly this reason (the
    pattern the previous revision uses for its backfill): a guard nothing
    exercises is a guard nobody has seen work, and this one stands between a
    downgrade and a ``NOT NULL`` restore it cannot satisfy honestly.

    Definition of Done item 7 asks for both directions.  The upgrade's DDL is
    exercised on every test-template rebuild -- ``scripts/build_test_template.py``
    replays the Alembic chain's upgrades rather than calling ``create_all`` --
    and the upgrade/downgrade round trip was run against a production clone (997
    transactions, 171 transfers) before this leaf shipped.  What no rebuild can
    reach is the refusal: a template build replays the upgrades over an empty
    database, and the cutovers that empty a figure (plan steps X-au-d..X-au-i,
    the first in the chain ``c9a4e7b21d58``) come after this revision in it.
    """

    def test_it_passes_when_every_row_owns_its_figure(self, app, seed_user, seed_periods):
        """The state the chain leaves: no row is derived, so a downgrade is safe."""
        with app.app_context():
            db.session.add(_make_transaction(seed_user, seed_periods))
            db.session.flush()

            # Returns None rather than raising -- the assertion is the absence of
            # a refusal, so the negative control below is what gives it meaning.
            assert _MIGRATION.refuse_rows_without_a_figure(
                db.session.connection()
            ) is None

    def test_it_refuses_and_names_a_derived_transaction(self, app, seed_user, seed_periods):
        """One derived row is enough to stop the downgrade, and it is NAMED.

        The id matters: the operator's next act is to downgrade the cutover that
        emptied that column, and a refusal that does not say which rows are
        derived cannot tell them which one.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods,
                amount_ownership=AmountOwnership.derived(
                    ref_cache.amount_source_id(AmountSourceEnum.TEMPLATE),
                ),
            )
            db.session.add(txn)
            db.session.flush()

            with pytest.raises(RuntimeError, match=str(txn.id)):
                _MIGRATION.refuse_rows_without_a_figure(db.session.connection())

    def test_it_refuses_a_derived_transfer_too(self, seed_full_user_data):
        """The second table is probed, not just the first.

        Both columns are in the guard's loop, and a guard that checked only
        ``transactions`` would let a downgrade fail mid-DDL on the transfers
        ``SET NOT NULL`` -- after it had already dropped the constraints.

        The fixture's own transaction is the ENGINE's row since plan step
        balance:X-cf and so is derived, which is the state the FIRST arm
        refuses; the guard raises at the first table it finds a NULL in, so
        that row would answer for the transfer's arm.  The owner re-prices it
        first -- the two acts the re-price door performs -- and the world is
        then the one this case is about: every transaction owns its figure
        and one transfer does not.

        **No transfer has a shadow since plan step balance:X-bi-6-4d-2**
        (``82f7b7ed4332``), and the engine's transfer is derived already, so
        the re-price alone leaves it the ONE row with no figure.  Until 4d-2
        each of its two shadows was given a figure of its own first, since
        they declared their parent and the guard reads transactions first;
        4d-2's leaf rebuilt them by that revision's downgrade only to hide them
        the same way, and its review measured the case grading its name
        identically without them, so they went.
        """
        fixture_row = seed_full_user_data["transaction"]
        repriced_by_the_owner(fixture_row, "1200.00")
        _make_transfer(seed_full_user_data)

        with pytest.raises(RuntimeError, match="budget.transfers.amount"):
            _MIGRATION.refuse_rows_without_a_figure(db.session.connection())
