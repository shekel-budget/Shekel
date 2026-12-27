"""Plan step ``balance:X-bi-6-4d-2``, design D8: a side's record follows its transfer's status.

:mod:`app.side_band_infrastructure`'s deferred constraint trigger: a
transfer holds side records exactly while it is settled, and a
settled transfer records both sides or -- closed at ``$0.00`` -- neither
(rulings **R-BAL82**, **R-BAL90**, **R-BAL141**).  A record of a side nobody gave a
day states none (step#7250), and counts here as one that does.  A transfer that is not
settled holds no record and no figure at all: one under an unsettled
transfer (ruling **R-BAL79**'s "counted once" case) is refused here.  So is a
transfer whose ONE settled figure the records do not match (the figure arm,
rulings **R-BAL365**, **R-BAL366**): a figure above zero is recorded on both
sides, none or ``0.00`` on neither.

Each case plants its state the way a writer nobody enumerated would -- the
bare ORM and raw SQL, around every door -- and COMMITS, because the rule is
deferred: a case that only flushed would pass whatever the rule said.  Each
refusal sits beside the control that commits.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import MovementFigureSourceEnum, StatusEnum
from app.extensions import db as _db
from app.models.transaction_entry import TransactionEntry
from app.side_band_infrastructure import (
    ALL_ARMS,
    BAND_ARM,
    FIGURE_ARM,
    PAIR_ARM,
    ROW_ARM,
    SIDE_BAND_TRIGGERS,
    apply_side_band_infrastructure,
)
from tests._test_helpers import (
    an_observed_day,
    create_account_of_type,
    create_transfer,
    load_migration_module,
    refused_by_database_rule,
)

_MIGRATION = load_migration_module(
    "e616adf7fe22_a_transfer_side_s_payment_hangs_off_the_transfer.py",
)

#: The rule's two refusals, as the database words them.
_SETTLED_REFUSED = r"transfer \d+ is settled but holds 1 payment record"
_UNSETTLED_REFUSED = r"transfer \d+ is not settled but holds \d+ payment record"


def _day(seed_user):
    """A day after every account's books opened."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=1)


def _transfer(seed_user):
    """A Projected $500.00 Checking -> Savings transfer, committed."""
    savings = create_account_of_type(
        seed_user, _db.session, "Savings", "Band Savings",
        anchor_balance=Decimal("2000.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], amount=Decimal("500.00"),
    )
    _db.session.commit()
    return xfer


def _set_status(xfer, status):
    """Write *xfer*'s status in raw SQL, around the seam."""
    _db.session.execute(
        text("UPDATE budget.transfers SET status_id = :status WHERE id = :id"),
        {"status": ref_cache.status_id(status), "id": xfer.id},
    )


def _set_figure(xfer, figure):
    """Write *xfer*'s settled figure (and a source for it) in raw SQL, around the seam.

    The figure is the transfer's one home (ruling **R-BAL366**), so a state
    planted with records states it here; the band's figure arm grades it
    beside the band at commit.
    """
    _db.session.execute(
        text(
            "UPDATE budget.transfers SET settled_figure = :figure, "
            "settled_figure_source_id = :source WHERE id = :id"
        ),
        {
            "figure": figure,
            "source": ref_cache.movement_figure_source_id(
                MovementFigureSourceEnum.RESOLVED,
            ),
            "id": xfer.id,
        },
    )


def _clear_figure(xfer):
    """Empty *xfer*'s settled figure and its source in raw SQL, as an undo does."""
    _db.session.execute(
        text(
            "UPDATE budget.transfers SET settled_figure = NULL, "
            "settled_figure_source_id = NULL WHERE id = :id"
        ),
        {"id": xfer.id},
    )


def _record(xfer, seed_user, *, income=False, dated=True):
    """Stage one side's payment record of *xfer*, dated on :func:`_day` or not at all.

    It states no figure: a side's record never does (ruling **R-BAL366**);
    :func:`_set_figure` plants the transfer's.
    """
    day = _day(seed_user)
    entry = TransactionEntry(
        expense_transfer_id=None if income else xfer.id,
        income_transfer_id=xfer.id if income else None,
        account_id=xfer.to_account_id if income else xfer.from_account_id,
        owner_id=xfer.user_id,
        user_id=xfer.user_id,
        description="Band record",
        purchased_on=day,
        covers_settlement=True,
        settled_on=day if dated else None,
        settled_day_basis_id=an_observed_day(day).basis_id if dated else None,
    )
    _db.session.add(entry)
    return entry


def _commit_refused(match):
    """Expect the next COMMIT to be refused by the band rule's *match*, then roll back."""
    with refused_by_database_rule(match):
        _db.session.commit()
    _db.session.rollback()


class TestAnUnsettledTransferHoldsNoRecord:
    """Out of the settled band, neither side holds a record."""

    @pytest.mark.parametrize("dated", [True, False], ids=["dated", "no-day"])
    def test_a_record_under_a_projected_transfer_is_refused(
        self, app, seed_user, dated,
    ):
        """R-BAL79's drift: money moved on a transfer that has not settled."""
        del app
        xfer = _transfer(seed_user)
        _record(xfer, seed_user, dated=dated)
        _commit_refused(_UNSETTLED_REFUSED)

    def test_reverting_a_transfer_whose_records_stay_dated_is_refused(
        self, app, seed_user,
    ):
        """The transfers attachment: the status leaves the band, the records do not."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        _record(xfer, seed_user)
        _record(xfer, seed_user, income=True)
        _set_figure(xfer, Decimal("500.00"))
        _db.session.commit()

        _set_status(xfer, StatusEnum.PROJECTED)
        _commit_refused(_UNSETTLED_REFUSED)

    def test_an_undo_taking_both_off_in_one_transaction_commits(
        self, app, seed_user,
    ):
        """CONTROL: the writer's own undo, status, figure and both records in one unit."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        expense = _record(xfer, seed_user)
        income = _record(xfer, seed_user, income=True)
        _set_figure(xfer, Decimal("500.00"))
        _db.session.commit()

        _set_status(xfer, StatusEnum.PROJECTED)
        for record in (expense, income):
            _db.session.delete(record)
        _clear_figure(xfer)
        _db.session.commit()


class TestASettledTransferRecordsBothSidesOrNeither:
    """In the settled band, each side holds one record, or neither side holds one."""

    @pytest.mark.parametrize("dated", [True, False], ids=["dated", "no-day"])
    def test_a_record_on_one_side_only_is_refused(self, app, seed_user, dated):
        """Money that left Checking and never arrived anywhere."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        _record(xfer, seed_user, dated=dated)
        _commit_refused(_SETTLED_REFUSED)

    def test_a_paid_transfer_with_no_records_commits(self, app, seed_user):
        """CONTROL: the $0.00 close stores no record on either side, and its figure 0.00."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        _set_figure(xfer, Decimal("0.00"))
        _db.session.commit()

    @pytest.mark.parametrize(
        "dated", [(True, True), (True, False), (False, True), (False, False)],
        ids=["both-dated", "only-the-paying", "only-the-arriving", "neither"],
    )
    def test_a_paid_transfer_recorded_on_both_sides_commits(self, app, seed_user, dated):
        """CONTROL: the settled shapes a settle writes, whichever sides were given a day."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        _record(xfer, seed_user, dated=dated[0])
        _record(xfer, seed_user, income=True, dated=dated[1])
        _set_figure(xfer, Decimal("500.00"))
        _db.session.commit()


class TestTheFigureAgreesWithTheRecords:
    """The figure arm: a figure above zero is recorded on both sides, none or 0.00 on neither.

    Rulings **R-BAL365** and **R-BAL366**.  Each state passes the band (no
    record off a settled transfer, both or neither on it), so the
    figure arm's own words are what refuses it; the band's controls above
    are this arm's controls too (both sides dated at ``500.00``, a ``$0.00``
    close storing ``0.00``).
    """

    def test_a_settled_transfer_storing_no_figure_is_refused(self, app, seed_user):
        """A close of nothing that does not say it moved nothing: settled, no figure."""
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, StatusEnum.DONE)
        _commit_refused(r"transfer \d+ is settled but stores no settled figure")

    def test_a_transfer_not_settled_storing_zero_is_refused(self, app, seed_user):
        """R-BAL365: the revert of a $0.00 close clears its figure, so a re-settle re-prices."""
        del app
        xfer = _transfer(seed_user)
        _set_figure(xfer, Decimal("0.00"))
        _commit_refused(
            r"transfer \d+ is not settled but stores a settled figure of 0\.00",
        )

    @pytest.mark.parametrize(
        ("status", "figure", "records", "words"),
        [
            (StatusEnum.PROJECTED, "500.00", 0, r"of 500\.00 but holds 0"),
            (StatusEnum.CANCELLED, "500.00", 0, r"of 500\.00 but holds 0"),
            (StatusEnum.DONE, "500.00", 0, r"of 500\.00 but holds 0"),
            (StatusEnum.DONE, "0.00", 2, r"of 0\.00 but holds 2"),
        ],
        ids=["a-waiting-transfers-figure", "a-cancelled-transfers-figure",
             "a-paid-figure-no-record", "zero-two-records"],
    )
    def test_a_figure_its_records_do_not_match_is_refused(
        self, app, seed_user, status, figure, records, words,
    ):
        """Records and figure out of step: refused whichever way, by the record count.

        The first two are what an undo must not leave: a figure on a transfer
        that is not paid (step#6229).
        """
        del app
        xfer = _transfer(seed_user)
        _set_status(xfer, status)
        _set_figure(xfer, Decimal(figure))
        for income in (False, True)[:records]:
            _record(xfer, seed_user, income=income)
        _commit_refused(rf"transfer \d+ stores a settled figure {words}")

    def test_a_transfer_inserted_settled_storing_no_figure_is_refused(
        self, app, seed_user,
    ):
        """The transfers INSERT attachment: no status write follows to ask the rule.

        A copy of a committed Projected transfer, inserted Paid in raw SQL
        (its plan amount moved off the original's so the ad-hoc de-dupe
        index takes it).
        """
        del app
        xfer = _transfer(seed_user)
        _db.session.execute(
            text(
                "INSERT INTO budget.transfers "
                "SELECT (jsonb_populate_record(NULL::budget.transfers, "
                "to_jsonb(x) || jsonb_build_object("
                "'id', nextval(pg_get_serial_sequence('budget.transfers', 'id')), "
                "'status_id', :status, 'amount', 777.00))).* "
                "FROM budget.transfers x WHERE x.id = :id"
            ),
            {"status": ref_cache.status_id(StatusEnum.DONE), "id": xfer.id},
        )
        _commit_refused(r"transfer \d+ is settled but stores no settled figure")


class TestTheRulesAttachments:
    """The attachments the database carries are the ones the module names."""

    def test_the_constant_names_every_attachment_and_all_but_one_have_a_when(self, app):
        """pg_trigger agrees with SIDE_BAND_TRIGGERS; each is deferred, and all but one guarded.

        The one without a ``WHEN`` is the figure arm's transfer INSERT: a
        ``WHEN`` cannot read whether a status settles (the module docstring).
        """
        del app
        found = _db.session.execute(text(
            "SELECT t.tgname, c.relnamespace::regnamespace::text || '.' "
            "|| c.relname, t.tgqual IS NOT NULL, t.tgdeferrable, "
            "t.tginitdeferred "
            "FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE t.tgname = ANY(:names) AND NOT t.tgisinternal "
            "ORDER BY t.tgname"
        ), {"names": [name for name, _table in SIDE_BAND_TRIGGERS]}).all()
        assert [(row[0], row[1]) for row in found] == sorted(SIDE_BAND_TRIGGERS)
        assert all(row[3] and row[4] for row in found), found
        assert [row[0] for row in found if not row[2]] == [
            "ck_side_record_figure_on_insert",
        ], found

    def test_an_unknown_arm_is_refused(self):
        """A revision cannot name an arm the module does not build."""
        with pytest.raises(ValueError, match="unknown arm"):
            apply_side_band_infrastructure(lambda _sql: None, arms=("nope",))

    def test_the_figure_arm_alone_is_refused(self):
        """The figure arm reads record counts one other arm takes: with none, it is refused."""
        with pytest.raises(ValueError, match="must name exactly one of"):
            apply_side_band_infrastructure(lambda _sql: None, arms=(FIGURE_ARM,))

    def test_both_arms_that_count_are_refused(self):
        """A database holds one rule for a transfer's records, and never two."""
        with pytest.raises(ValueError, match="must name exactly one of"):
            apply_side_band_infrastructure(lambda _sql: None, arms=(BAND_ARM, PAIR_ARM))

    def test_the_row_arm_leaves_the_transfer_arms_text_alone(self):
        """The row arm has a function of its own, whichever arm counts the records."""
        texts = []
        for arms in ((BAND_ARM, FIGURE_ARM), (BAND_ARM, FIGURE_ARM, ROW_ARM)):
            emitted = []
            apply_side_band_infrastructure(emitted.append, arms=arms)
            texts.append(emitted[0])
        assert texts[0] == texts[1]
        assert "refuse_a_side_record_off_its_band_for" in texts[0]

    def test_the_bands_revision_installs_its_own_text(self):
        """A replay of ``e616adf7fe22``'s ``(BAND_ARM,)`` installs the band's function byte for byte.

        The sha256 is of the check function's text as ``b361dd9e8`` shipped
        it with that revision, and as it stood at ``ba1551508`` -- measured on
        both.  The figure arm composes onto it, never edits it.
        """
        installed = []
        apply_side_band_infrastructure(installed.append, arms=(BAND_ARM,))
        assert hashlib.sha256(installed[0].encode()).hexdigest() == (
            "a0c1f8604d577e066ee75d68bb1b134e1c16d4ca5f84cb2d5e02bc6de1c88652"
        )
        created = [
            sql.split()[3] for sql in installed
            if sql.startswith("CREATE CONSTRAINT TRIGGER")
        ]
        assert created == [
            name for name, _table in SIDE_BAND_TRIGGERS if "_band_" in name
        ], installed


class TestTheRevisionsCensus:
    """``e616adf7fe22`` refuses to install the rule over a stored transfer it would refuse."""

    def test_an_off_band_transfer_refuses_the_revision(self, app, seed_user):
        """A dated record under a Projected transfer, staged but not committed, is named."""
        del app
        xfer = _transfer(seed_user)
        _record(xfer, seed_user)
        _db.session.flush()
        with pytest.raises(RuntimeError, match=rf"\({xfer.id}, False, 1, 0\)"):
            _MIGRATION.refuse_off_band_transfers(_db.session.connection())
        _db.session.rollback()

    def test_a_clean_database_passes_the_census(self, app, seed_user):
        """CONTROL: a settled pair, in band, refuses nothing."""
        del app
        settled = _transfer(seed_user)
        _set_status(settled, StatusEnum.DONE)
        _record(settled, seed_user)
        _record(settled, seed_user, income=True)
        _set_figure(settled, Decimal("500.00"))
        _db.session.commit()
        _MIGRATION.refuse_off_band_transfers(_db.session.connection())
