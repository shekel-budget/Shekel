"""A settled row's purchases follow what its figure is, and the helper that marks a purchase
settled guards its own precondition.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from app.exceptions import ValidationError
from app import ref_cache
from app.enums import MovementFigureSourceEnum, StatusEnum
from app.services import status_seam
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._test_helpers import (
    typed,
    account_never_asserted,
    an_entered_day,
    purchases_of,
    reassert_balance_on,
    settle_instant_on,
    settlement_if_settling,
)
from tests._test_helpers import mark_purchase_settled

from ._helpers import _make_entry, _outstanding_debit


class TestTheMarkPurchaseSettledHelperGuardsItsPrecondition:
    """``tests._test_helpers.mark_purchase_settled`` -- the helper's own guard.

    A TEST helper, graded here because its failure mode is what finding
    N-132 / R8 is about and an untested failure mode is one a future edit
    weakens for free.  It is the successor to ``add_entry(..., is_cleared=True)``,
    and the flag it replaced was an UNCONDITIONAL claim that a purchase was
    inside the anchor -- so fixtures set it on accounts whose only assertion
    PREDATED the purchase by months, a state production cannot reach, and those
    fixtures passed for years while silently no longer discriminating the case
    they named.

    The helper does what the flag did AND asserts the precondition the flag let
    fixtures skip.  These are its two refusals, each with the failure message
    checked, because a helper that failed with a bare ``AssertionError`` would
    send the next reader hunting through the balance fold instead of at the
    fixture.
    """

    def test_it_refuses_when_the_assertion_predates_the_purchase(
        self, app, db, seed_user, seed_periods, seed_entry_template,
    ):
        """The N-132 shape itself: settled AFTER the account's latest assertion.

        The account asserts its balance for the first period's start day; a
        purchase settled a week later is not inside it, however the fixture is
        spelled, so a suite expecting the settled bucket is asking for a state
        its own account cannot be in.  The message names BOTH days so the fix
        -- assert again, or accept the outstanding bucket -- is visible without
        reading the helper.

        **The asserted day is stated here rather than inherited** (plan step
        X-f3c-2c): the seeded account carries only its ORIGINATION assertion,
        dated on the bootstrap day before the calendar, so a case that turns on
        which day was last asserted says which day that is.
        """
        with app.app_context():
            reassert_balance_on(
                db.session, seed_user["account"],
                settle_instant_on(seed_periods[0].start_date),
            )
            txn = seed_entry_template["transaction"]
            entry = _outstanding_debit(txn, seed_user)
            db.session.commit()
            too_late = seed_periods[0].start_date + timedelta(days=7)

            with pytest.raises(AssertionError) as excinfo:
                mark_purchase_settled(
                    db.session, seed_user["account"], entry,
                    settled_on=too_late,
                )

            message = str(excinfo.value)
            assert too_late.isoformat() in message
            assert seed_periods[0].start_date.isoformat() in message
            db.session.expire_all()
            assert db.session.get(
                TransactionEntry, entry.id,
            ).settled_on is None

    def test_it_refuses_when_the_account_has_asserted_nothing(
        self, app, db, seed_user, seed_periods, seed_entry_template,
    ):
        """No assertion at all means there is nothing to be inside of.

        ``ReconciledThrough.covers`` is total in both the argument and the
        boundary and answers False for a missing assertion, so a fixture that skipped this check would
        build a purchase the projection reads as outstanding while the test
        asserted the settled figure -- failing later, in the balance, with no
        indication that the ACCOUNT was the problem.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _outstanding_debit(txn, seed_user)
            # **Built rather than emptied** (plan step X-f3c-2c): an assertion
            # is append-only at the database tier, so an account that has
            # asserted nothing is one the assertion factory never touched.  The
            # guard reads the ACCOUNT it is handed, which is what lets this
            # case grade it against an account other than the purchase's.
            account = account_never_asserted(
                seed_user, db.session, name="Silent",
                opening_equity=Decimal("0.00"),
            )
            db.session.commit()

            with pytest.raises(AssertionError) as excinfo:
                mark_purchase_settled(db.session, account, entry)

            assert "has asserted no balance" in str(excinfo.value)

    def test_it_records_the_day_when_the_assertion_covers_it(
        self, app, db, seed_user, seed_periods, seed_entry_template,
    ):
        """The positive control: it still does what the flag did.

        Without this the two refusals above would be satisfied by a helper that
        refused everything.  A purchase settled on the account's own asserted
        day passes, and ``settled_on`` defaults to the purchase's own
        ``purchased_on`` -- "it posted the day I bought it", the shape a
        same-day debit has.  The asserted day is stated here for the reason the
        case above states it (plan step X-f3c-2c).
        """
        with app.app_context():
            reassert_balance_on(
                db.session, seed_user["account"],
                settle_instant_on(seed_periods[0].start_date),
            )
            txn = seed_entry_template["transaction"]
            entry = _outstanding_debit(
                txn, seed_user, purchased_on=seed_periods[0].start_date,
            )
            db.session.commit()

            mark_purchase_settled(db.session, seed_user["account"], entry)
            db.session.commit()

            db.session.expire_all()
            assert db.session.get(
                TransactionEntry, entry.id,
            ).settled_on == seed_periods[0].start_date


class TestASettledRowsPurchasesFollowItsFigure:
    """Ruling **plan#4901**: what a settled row's figure IS decides, not that it settled.

    * Closed FROM its purchases, the row stores no figure of its own: an add, a
      change or a removal moves what it cost by exactly what the purchase
      moved, and what it carried to the next paycheck follows
      (``test_carry_forward_service/test_a_carry_follows_its_source.py``).  All
      three are admitted.
    * Closed at one FIXED figure, the figure would not move with them, so all
      three are refused with one sentence
      (:func:`~app.services.entry_service.closed_purchases_refusal`).

    Finding **N-229** refused every re-price under a settled row, and ruling
    **R-GE** then let a bank statement alone make one, because a carry was
    settled at what was spent and the next paycheck kept a stored leftover: the
    same dollars counted twice.  The carry is worked out from the source's
    record now (ruling **plan#3973**), so there is nothing to count twice, and
    deleting the purchase and adding it again always reached the same end.
    """

    @staticmethod
    def _close(txn):
        """Move *txn* Projected -> Paid through the real seam."""
        status_seam.apply_status_change(
            txn, ref_cache.status_id(StatusEnum.DONE),
            settlement=settlement_if_settling(txn, ref_cache.status_id(StatusEnum.DONE)),
        )
        db.session.flush()

    def test_a_typed_re_price_moves_the_rows_figure(
        self, app, db, seed_user, seed_entry_template,
    ):
        """A `$50.00` purchase corrected to `$500.00` makes the row `$500.00`.

        Refused until ruling **plan#4901**.  The figure says a person typed it.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            entry = _make_entry(txn, seed_user["user"], amount="50.00")
            self._close(txn)
            assert settled_figure(txn) == Decimal("50.00")

            entry_service.update_entry(
                entry.id, seed_user["user"].id, figure=typed(Decimal("500.00")),
            )
            db.session.flush()

            assert entry.amount == Decimal("500.00")
            assert entry.figure_source_id == ref_cache.movement_figure_source_id(
                MovementFigureSourceEnum.TYPED,
            )
            assert settled_figure(txn) == Decimal("500.00")
            assert txn.covering_movements == []

    @pytest.mark.parametrize("change", [
        {"figure": typed(Decimal("60.00"))},
        {"settle_day": an_entered_day(display_today())},
        {"description": "Food Lion"},
    ], ids=["amount", "bank_day", "description"])
    def test_a_fixed_figure_refuses_every_change(
        self, app, db, seed_user, seed_entry_template, change,
    ):
        """A purchase beside a `$500.00` fixed figure, which no door files.

        Built past the doors, since the add door refuses it
        (``test_a_row_closed_at_a_fixed_figure_refuses_a_late_purchase``): the
        edit door asks the same rule, so nothing about such a purchase can be
        changed while the row stands settled.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            self._close(txn)
            assert settled_figure(txn) == Decimal("500.00")
            entry = _make_entry(txn, seed_user["user"], amount="50.00")

            with pytest.raises(ValidationError, match="records a fixed figure"):
                entry_service.update_entry(
                    entry.id, seed_user["user"].id, **change,
                )

            # No rollback: the guard runs BEFORE anything is staged.
            assert entry.amount == Decimal("50.00")
            assert entry.settled_on is None
            assert entry.description == "Kroger"

    def test_delete_of_an_undated_purchase_is_admitted(
        self, app, db, seed_user, seed_entry_template,
    ):
        """An UNDATED purchase CAN be removed from a settled ``purchases`` row.

        **The refusal's SENTENCE moved twice and then its arm was lifted.**
        Plan step ``bank_import:X-f6f`` gave the ARCHIVE one of its own; plan
        step **balance:X-am** deleted the archive and that sentence; and plan
        step ``balance:X-bi-4a`` lifted the arithmetic arm itself (ruling
        **R-BAL77**): removing an UNDATED debit purchase used to shrink what
        the row recorded as costing on a past day, because the row's own leg
        booked it on the close day.  A plan row books nothing of its own
        now, so the removal removes a movement in flight and nothing else --
        the ordinary direction of every other removal.  The STORED-figure
        refusal beside it stands
        (``test_a_row_closed_at_a_fixed_figure_refuses_a_late_purchase``).
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            entry = _make_entry(txn, seed_user["user"], amount="50.00")
            self._close(txn)
            entry_id = entry.id

            entry_service.delete_entry(entry_id, seed_user["user"].id)
            db.session.flush()
            assert db.session.get(TransactionEntry, entry_id) is None

    def test_a_row_closed_at_a_fixed_figure_refuses_a_late_purchase(
        self, app, db, seed_user, seed_entry_template,
    ):
        """Closed holding no purchase, the row records its `$500.00` estimate.

        A late `$50.00` purchase would be counted beside that figure, so the
        row is left exactly as the close left it, with no purchase recorded.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            self._close(txn)
            recorded_before = settled_figure(txn)

            with pytest.raises(ValidationError, match="has settled"):
                entry_service.create_entry(
                    transaction_id=txn.id,
                    user_id=seed_user["user"].id,
                    details=entry_service.EntryDetails(
                        figure=typed(Decimal("50.00")),
                        description="Late purchase",
                        purchased_on=display_today(),
                    ),
                )

            assert settled_figure(txn) == recorded_before
            # No purchase landed; the covering movement is not one (X-bi-3a).
            assert purchases_of(txn.id) == []

    def test_the_BANK_POSTING_DAY_is_still_recordable(
        self, app, db, seed_user, seed_entry_template,
    ):
        """The day the BANK took a purchase changes nothing about what the row COST.

        Recording it changes no total: a purchase is a movement of its own
        and the row books nothing (ruling **R-BAL80**), so what the family
        moves is the same before and after -- the purchase leaves the
        in-flight tier for the dated stream.  (Through plan step ``X-bi-3e``
        the row's own leg subtracted every POSTED purchase from the close, so
        the two summed to the row's whole debit either way.)  What moves is
        the DAY, which is what a paper statement is reconciled against.

        Refusing it would strand already-spent money on the day the envelope
        happened to be closed, with no door to correct it: measured on the
        2026-08-17 production dump, 28 closed envelopes hold 61 debit purchases
        carrying no posting day, ``$4,360.07`` between them.

        That split is this step's own three-lifetime model read one level down.
        A purchase's amount is WHAT MOVED and its posting day is an ASSERTION
        about when -- the same two facts ``settled_amount`` and ``settled_on``
        are on the parent, with the same answer: the assertion may be recorded,
        corrected and withdrawn long after the figure is final.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            entry = _make_entry(txn, seed_user["user"], amount="50.00")
            self._close(txn)
            recorded_before = settled_figure(txn)
            posted_on = display_today()

            entry_service.update_entry(
                entry.id, seed_user["user"].id, settle_day=an_entered_day(posted_on),
            )
            db.session.flush()

            assert entry.settled_on == posted_on
            # What the row COST is untouched.
            assert settled_figure(txn) == recorded_before

            # And it can be WITHDRAWN again, which is what "the statement does
            # not actually show it" means.
            entry_service.update_entry(
                entry.id, seed_user["user"].id, settle_day=None,
            )
            db.session.flush()
            assert entry.settled_on is None
            assert settled_figure(txn) == recorded_before

    def test_a_posting_day_edit_that_also_RE_PRICES_lands_whole(
        self, app, db, seed_user, seed_entry_template,
    ):
        """The edit form sends the day and the amount together, and both land.

        `$50.00` corrected to `$55.00` with the day the bank took it.  Refused
        until ruling **plan#4901**.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            entry = _make_entry(txn, seed_user["user"], amount="50.00")
            self._close(txn)
            posted_on = display_today()

            entry_service.update_entry(
                entry.id, seed_user["user"].id,
                settle_day=an_entered_day(posted_on),
                figure=typed(Decimal("55.00")),
            )
            db.session.flush()

            assert entry.amount == Decimal("55.00")
            assert entry.settled_on == posted_on
            assert settled_figure(txn) == Decimal("55.00")

    def test_the_PURCHASE_DAY_is_recordable_on_a_closed_row(
        self, app, db, seed_user, seed_entry_template,
    ):
        """The day a purchase was MADE is the BUDGET clock, and prices nothing.

        It was refused until plan step ``bank_import:X-f6a-3b``.  Ruling
        **R-FW**'s purchase-day correction submits this field beside
        ``settled_on`` in ONE ``update_entry`` call, so on the developer's own
        statement 13 of the 15 corrections the review screen offered were
        refused: the screen rendered an Accept button that could never succeed.
        """
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            made_on = display_today() - timedelta(days=5)
            entry = _make_entry(
                txn, seed_user["user"], amount="50.00", purchased_on=made_on,
            )
            self._close(txn)
            recorded_before = settled_figure(txn)

            corrected = made_on - timedelta(days=3)
            entry_service.update_entry(
                entry.id, seed_user["user"].id, purchased_on=corrected,
            )
            db.session.flush()

            assert entry.purchased_on == corrected
            # What the row COST is untouched.
            assert settled_figure(txn) == recorded_before

    def test_the_DESCRIPTION_is_editable_on_a_closed_row(
        self, app, db, seed_user, seed_entry_template,
    ):
        """Renaming a purchase changes no figure and no derivation."""
        with app.app_context():
            txn = db.session.get(
                Transaction, seed_entry_template["transaction"].id,
            )
            entry = _make_entry(txn, seed_user["user"], amount="50.00")
            self._close(txn)
            recorded_before = settled_figure(txn)

            entry_service.update_entry(
                entry.id, seed_user["user"].id, description="Food Lion",
            )
            db.session.flush()

            assert entry.description == "Food Lion"
            assert settled_figure(txn) == recorded_before
