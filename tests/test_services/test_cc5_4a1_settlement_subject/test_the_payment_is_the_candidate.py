"""The card's screen offers the payment movement as its candidate, and a row is offered once: as
its payment while it is paid, as itself while it is not.

A Checking bill goes on the card by a Credit press (:func:`._helpers._on_the_card`):
since ruling#3227 "Paid from" names a cash account, never a card.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_match import StatementMatch
from app.services import pay_calendar, status_seam
from app.services.statement_match import (
    RowKind,
    accept_match,
)
from app.services.statement_match._claims import unexplained
from app.services.transaction_service import settle_transaction
from app.services.ledger_lines import linked_key
from tests._explained import lines_explained_on, payment_is_explained
from tests._ledger_reads import ledger_net
from tests._test_helpers import (
    an_entered_day,
    state_template_price,
    typed,
    undo_payment,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    a_transaction,
    accepted_acts,
    an_import,
)

from ._helpers import (
    _HOTEL,
    _card,
    _hotel_bill,
    _movement,
    _on_the_card,
    _first_day,
    _offered_for,
    _per_day,
    _accept,
    _members_of,
    _savings,
)


class TestThePaymentIsTheCardScreensCandidate:
    """R-CC40's second half, under R-CC43: the card's screen offers the payment."""

    def test_the_card_screen_offers_the_bill_as_its_payment_and_checking_does_not(
        self, app, seed_user,
    ):
        """One subject for the bill, on the account its money moved through."""
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            _on_the_card(txn, card, _first_day(seed_user))
            movement = _movement(txn)

            assert _offered_for(seed_user, checking, txn) == []
            (offered,) = _offered_for(seed_user, card, txn)
            assert offered.kind is RowKind.SETTLEMENT
            assert offered.row_id == movement.id
            assert offered.parent_id == txn.id
            assert offered.cash_amount == -_HOTEL
            assert offered.is_settled is True
            assert offered.bank_day.civil == txn.settled_on == movement.settled_on
            assert offered.bank_day.basis is SettledDayBasisEnum.ENTERED
            assert offered.label == f"Hotel (budgeted on {checking.name})"
            # Both homes' counters (the review's L2: the row can change
            # without its movement changing).
            assert offered.version_id == movement.version_id + txn.version_id
            assert offered.purchased_on is None
            calendar = pay_calendar.calendar_for(seed_user["user"].id)
            assert offered.period == calendar.period_by_id(txn.pay_period_id)
            # The window is the ROW's: a point at its settle day, as the row's
            # own candidate carried through ``CC-5-3``.
            assert offered.expected_window == (txn.settled_on, txn.settled_on)

    def test_accepting_it_on_the_card_dates_the_bill_by_the_cards_line(
        self, app, seed_user,
    ):
        """The developer's worked case: accept dates the bill; nothing counted twice."""
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            scenario_id = seed_user["scenario"].id
            card_ledger = linked_key(card)
            checking_ledger = linked_key(checking)
            # The two ledgers BEFORE the bill exists: each holds its opening.
            card_before = ledger_net(db.session, card_ledger, scenario_id)
            checking_before = ledger_net(db.session, checking_ledger, scenario_id)
            settled_day = _first_day(seed_user)
            bank_day = settled_day + timedelta(days=2)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            _on_the_card(txn, card, settled_day)
            movement_id = _movement(txn).id
            line = a_bank_line(
                seed_user, an_import(seed_user, card), amount="-120.00",
                posted_on=bank_day, description="GROCERIES",
            )
            db.session.commit()

            accepted = _accept(seed_user, card, [line], [txn])

            db.session.expire_all()
            txn = db.session.get(type(txn), txn.id)
            movement = _movement(txn)
            assert accepted.corrected_count == 1 and accepted.settled_count == 0
            assert txn.settled_on == bank_day
            assert txn.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.OBSERVED,
            )
            # The movement FOLLOWED the row: same id, the bank's day, still on
            # the card, no clearing link written by the matcher (ruling R-FV).
            assert movement.id == movement_id
            assert movement.settled_on == bank_day
            assert movement.account_id == card.id
            assert movement.reconciled_by_id is None and txn.reconciled_by_id is None
            # The card's actual equals the bank; checking never moved.
            assert status_seam.covered_cash_leg(txn, card.id) == -_HOTEL
            assert status_seam.covered_cash_leg(txn, checking.id) == Decimal("0")
            assert _per_day(card.id, scenario_id).get(bank_day) == -_HOTEL
            assert settled_day not in _per_day(card.id, scenario_id)
            assert _per_day(checking.id, scenario_id) == {}
            # The posted ledger: the card carries the payment ONCE, checking
            # nothing -- the accept re-dated the one posting, it added none.
            assert ledger_net(
                db.session, card_ledger, scenario_id,
            ) == card_before - _HOTEL
            assert ledger_net(
                db.session, checking_ledger, scenario_id,
            ) == checking_before

    def test_the_door_settles_the_payments_row_and_not_the_row_sharing_its_id(
        self, app, seed_user,
    ):
        """A SETTLEMENT's ``row_id`` is a MOVEMENT id; the door reads the row through it.

        **A Projected row is BUILT to share the payment movement's id**, the
        state production reaches wherever the two tables' counters cross.  A
        door that looked a row up by the movement's id then FINDS a row here,
        where elsewhere in this package it finds none (eight other cases fail
        on that).  Here it is asked to settle that Projected row with a settle
        day, and the accept refuses with a ``ValidationError`` -- measured by
        the review of ruling ``balance:R-BAL356``, with ``_moving.py`` reading
        ``row.row_id`` where it reads ``row.transaction_id``.  The restart is
        needed because rows and movements are numbered from ranges of their
        own in the test database (that ruling): no row holds a movement's id
        unless a case makes one.  Before the ranges both tables started at 1,
        the first movement and the first row coincided, and the same mutation
        settled the right row by coincidence -- measured: it survived every
        case in this module until this one.  The tail reads that neither the
        sharing row nor the three decoys (which made the ids diverge then) was
        settled; no mutant is known to fail those reads.
        """
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            bank_day = _first_day(seed_user)
            decoys = [
                a_transaction(seed_user, name=f"Decoy {n}", amount="10.00")
                for n in range(3)
            ]
            db.session.commit()
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            _on_the_card(txn, card, bank_day)
            movement = _movement(txn)
            assert movement.id != txn.id
            # The next row takes the movement's id (``setval`` with
            # ``is_called`` false hands out the given value next).
            db.session.execute(
                db.text("SELECT setval(CAST(:seq AS regclass), :v, false)"),
                {"seq": "budget.transactions_id_seq", "v": movement.id},
            )
            sharing = a_transaction(seed_user, name="Sharing", amount="10.00")
            db.session.commit()
            assert sharing.id == movement.id and sharing.id != txn.id
            assert sharing.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            line = a_bank_line(
                seed_user, an_import(seed_user, card), amount="-120.00",
                posted_on=bank_day + timedelta(days=1),
            )
            db.session.commit()

            _accept(seed_user, card, [line], [txn])

            db.session.expire_all()
            assert db.session.get(type(txn), txn.id).settled_on == bank_day + timedelta(days=1)
            sharing = db.session.get(type(txn), movement.id)
            assert sharing.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert sharing.settled_on is None
            assert all(
                db.session.get(type(txn), decoy.id).settled_on is None
                for decoy in decoys
            )
            assert _offered_for(seed_user, checking, txn) == []

    def test_the_member_names_the_movement_on_the_cards_account(
        self, app, seed_user,
    ):
        """What the act records: the movement, held to the card by its key.

        Since ``CC-5-4a-2`` the member table has no row column, so "no member
        names the row" is the schema's; the assertion that said so went with it.
        Developer confirmation 2026-09-22 (rule 5): "Confirm all four groups -- all four are
        rule-5 re-expressions under R-CC45."
        """
        with app.app_context():
            card = _card(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            _on_the_card(txn, card, _first_day(seed_user))
            line = a_bank_line(
                seed_user, an_import(seed_user, card), amount="-120.00",
                posted_on=_first_day(seed_user),
            )
            db.session.commit()

            accepted = _accept(seed_user, card, [line], [txn])

            members = _members_of(accepted.match_id)
            assert {m.account_id for m in members} == {card.id}
            assert {m.transaction_entry_id for m in members} == {
                None, _movement(txn).id,
            }
            assert {m.bank_statement_line_id for m in members} == {None, line.id}
            assert payment_is_explained(txn)
            assert lines_explained_on(card.id) == {line.id}
            assert [
                row for row in unexplained(a_scope(seed_user, card).candidates.rows)
                if row.transaction_id == txn.id
            ] == [], "a bill's one payment is matched, so the bill is offered no more"

    def test_the_register_reads_it_as_the_bill(
        self, app, seed_user,
    ):
        """The accepted list on the tender, Checking, of a Savings bill: its name, its figure."""
        with app.app_context():
            checking = seed_user["account"]
            txn = _hotel_bill(
                seed_user, seed_user["bootstrap_period"], account=_savings(seed_user),
            )
            bank_day = _first_day(seed_user)
            settle_transaction(
                txn, settle_day=an_entered_day(bank_day), tender_account_id=checking.id,
            )
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user, checking), amount="-120.00",
                posted_on=bank_day,
            )
            db.session.commit()
            _accept(seed_user, checking, [line], [txn])

            (group,) = accepted_acts(seed_user, checking)
            (row,) = group.rows
            assert row.label == "Hotel"
            assert row.cash_amount == -_HOTEL
            assert row.settled_on == bank_day
            assert group.agrees is True
            assert group.created_every_row is False


class TestARowIsOfferedOnce:
    """As its payment, on the account that moved the money, or as itself on its own."""

    def test_an_undone_bill_paid_elsewhere_is_offered_as_itself_on_its_own_screen(
        self, app, seed_user,
    ):
        """Planned on Savings, paid from Checking at a typed $130.00, undone, re-planned $160.00.

        The undo removes the payment and its typed figure, so Checking
        offers nothing and Savings offers the bill at its plan, `-$160.00`,
        across its paycheck's days.  While a revert kept the payment the two
        were the other way round (rulings **R-CC42**, **R-CC137**).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"], account=savings)
            settle_transaction(
                txn, submitted=typed(Decimal("130.00")),
                settle_day=an_entered_day(_first_day(seed_user)),
                tender_account_id=checking.id,
            )
            db.session.commit()
            undo_payment(txn)
            state_template_price(txn.template, Decimal("160.00"))
            db.session.commit()

            assert _offered_for(seed_user, checking, txn) == []
            (offered,) = _offered_for(seed_user, savings, txn)
            assert (offered.kind, offered.row_id) == (RowKind.TRANSACTION, txn.id)
            assert offered.cash_amount == Decimal("-160.00")
            assert offered.is_settled is False
            assert offered.bank_day is None
            calendar = pay_calendar.calendar_for(seed_user["user"].id)
            period = calendar.period_by_id(txn.pay_period_id)
            assert offered.expected_window == (period.start_date, period.end_date)

    def test_a_payments_form_is_stale_once_its_row_is_renamed(
        self, app, seed_user,
    ):
        """The row's counter rides the settlement's revision (the review's L2)."""
        with app.app_context():
            checking = seed_user["account"]
            bank_day = _first_day(seed_user)
            txn = _hotel_bill(
                seed_user, seed_user["bootstrap_period"], account=_savings(seed_user),
            )
            settle_transaction(
                txn, settle_day=an_entered_day(bank_day), tender_account_id=checking.id,
            )
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user, checking), amount="-120.00",
                posted_on=bank_day,
            )
            db.session.commit()
            scope = a_scope(seed_user, checking)
            stale = a_submission(scope, lines=[line], transactions=[txn])
            assert {row.kind for row in stale.rows} == {RowKind.SETTLEMENT}
            movement_version = _movement(txn).version_id

            txn.name = "Hotel (renamed)"
            db.session.commit()

            assert _movement(txn).version_id == movement_version, (
                "the rename touched the row alone; the movement did not move"
            )
            with pytest.raises(ValidationError, match="reviewed against different"):
                accept_match(stale, a_scope(seed_user, checking))
            db.session.rollback()
            assert db.session.query(StatementMatch).count() == 0

    def test_a_settled_row_on_its_own_screen_is_offered_as_its_payment_only(
        self, app, seed_user,
    ):
        """The universal subject: on checking too, a settled bill is its payment."""
        with app.app_context():
            checking = seed_user["account"]
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            settle_transaction(txn, settle_day=an_entered_day(_first_day(seed_user)))
            db.session.commit()

            (offered,) = _offered_for(seed_user, checking, txn)

            assert offered.kind is RowKind.SETTLEMENT
            assert offered.row_id == _movement(txn).id
            assert offered.label == "Hotel"
            assert offered.cash_amount == -_HOTEL
