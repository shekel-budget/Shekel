"""task#3142: ticking or un-ticking CC on a recorded purchase moves it.

ruling#2888 (developer 2026-11-04): "the tick stays the one control, with a
pick only for two or more cards".  On the edit form the tick says where the
purchase's money went, as the add form's does (task#2930), so
changing it MOVES the purchase -- onto the owner's card, back to its row's
account, or between cards -- through the one write of a movement's account
(``money_writer.move_account``): the day it ends with graded on the new account's
books, every match naming it withdrawn under the save's press, its clearing
link released.  The edit form names the lines a move would unmatch before the
press and posts them back (rulings R-CC80, R-CC127); a companion's move that
would free one is refused naming the purchase (R-CC132).  CC-380's case, a tick
on a bank-matched purchase admitted with the match standing, is the first arm.

What is graded is what the edit form POSTS -- read off the rendered page,
control by control -- and what the door does with it, read back after a commit.
"""

from __future__ import annotations

import ast
import html as html_lib
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, money_moved, transaction_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.row_valuation import settled_figure
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import bought, event, match_on, matched, shown, unmatched
from tests._explained import lines_explained_on
from tests._test_helpers import an_entered_day, create_account_of_type, derived_span, typed
from tests._two_sizes import says_on_a_computer
from tests.test_routes._undo_button import said
from tests.test_routes.test_cc5_4a3_captions import _claimed, _day
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import (
    _KROGER_LINE,
    _committed,
    _edit_form,
    _groceries,
    _list,
    _matched_kroger,
    _purchase,
)
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are
# the one way a test stages a bank line, a scope and an accepted act as the
# app does; the convention ``test_statement_reconcile`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_bank_line, an_import


def _ticked(fields):
    """The form's controls with CC ticked, as a browser posts them: box, then hidden twin."""
    if ("is_credit", "true") in fields:
        return list(fields)
    at = fields.index(("is_credit", "false"))
    return [*fields[:at], ("is_credit", "true"), *fields[at:]]


def _unticked(fields):
    """The form's controls with CC left off: the hidden twin alone posts."""
    return [pair for pair in fields if pair != ("is_credit", "true")]


def _picked(fields, card_id):
    """The form's controls with "Which card" set to *card_id*."""
    return [
        ("card_account_id", str(card_id)) if name == "card_account_id"
        else (name, value)
        for name, value in fields
    ]


def _save(client, txn, entry, change=lambda fields: fields):
    """Open *entry*'s edit form, apply *change* to what it would post, and Save it."""
    fields, url = _edit_form(_list(client, txn.id, editing=entry.ref))
    return client.patch(url, data=MultiDict(change(fields)))


def _stored(entry_id):
    """*entry_id* as committed: its account and its posting day."""
    _committed()
    side = event(entry_id).side
    return side.account_id, side.bank_day.day if side.bank_day else None


def _held(seed_user, *accounts):
    """What each of *accounts* holds by the paycheck's end, read the day the Kroger was bought."""
    day = _day(seed_user)
    ctx = BalanceContext.build(seed_user["user"].id, as_of=day)
    paid_up_to = derived_span(seed_user["bootstrap_period"]).end_date
    return tuple(cash_balance_at(account, ctx, paid_up_to) for account in accounts)


def _swipe(seed_user, txn, card):
    """A $12.34 Kroger bought on *card* under *txn*, through the add door's CC tick."""
    entry = entry_service.create_entry(
        txn.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal("12.34")), description="Kroger",
            purchased_on=_day(seed_user), on_card=True, card_account_id=card.id,
        ),
    )
    db.session.commit()
    return event(entry.side.id)


def _caption(page):
    """The page's text as one line of words, entities decoded: what a reader sees."""
    return " ".join(html_lib.unescape(page).split())


class TestTheEditFormDrawsTheTickAsTheDoorReadsIt:
    """``movement_account.purchase_card``: the tick and the pick drawn as the purchase is."""

    def test_with_no_card_a_checking_purchase_has_no_tick(
        self, app, auth_client, seed_user,
    ):
        """No card: the door could only refuse a tick, so none is drawn."""
        with app.app_context():
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            fields, _url = _edit_form(_list(auth_client, txn.id, editing=kroger.ref))
            assert all(name != "is_credit" for name, _value in fields)

    def test_one_card_draws_the_tick_off_and_names_the_card(
        self, app, auth_client, seed_user,
    ):
        """One card and a checking purchase: the tick unticked, titled for the card, no pick."""
        with app.app_context():
            add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            page = _list(auth_client, txn.id, editing=kroger.ref)
            fields, _url = _edit_form(page)
            assert ("is_credit", "true") not in fields
            assert ("is_credit", "false") in fields
            assert all(name != "card_account_id" for name, _value in fields)
            assert 'title="Bought on Visa"' in page

    def test_a_purchase_on_a_card_is_drawn_ticked_with_its_card_picked(
        self, app, auth_client, seed_user,
    ):
        """Two cards and a purchase on the Amex: ticked, and the pick names the Amex."""
        with app.app_context():
            add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, amex)
            fields, _url = _edit_form(_list(auth_client, txn.id, editing=swipe.ref))
            assert ("is_credit", "true") in fields
            assert ("card_account_id", str(amex.id)) in fields

    def test_an_untouched_save_moves_nothing(self, app, auth_client, seed_user):
        """Saved as drawn, a purchase stays on the Amex: the form draws what the door reads."""
        with app.app_context():
            add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, amex)

            response = _save(auth_client, txn, swipe)

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(swipe.ref) == (amex.id, None)


class TestTheTickMovesThePurchase:
    """Onto the card, back to checking, between cards: one write."""

    def test_ticking_moves_a_checking_purchase_onto_the_card(
        self, app, auth_client, seed_user,
    ):
        """$12.34 Kroger ticked: on the Visa from the day it was bought, off checking.

        The envelope holds 300.00 - 12.34 = 287.66 on checking either way; what
        moves is which account the 12.34 is in flight on.  Checking opens at
        $1,000.00 and the Visa owing $0.00, so by the end of the paycheck
        checking holds 1,000.00 - 287.66 - 12.34 = 700.00 before the Save and
        1,000.00 - 287.66 = 712.34 after it, and the Visa owes 0.00 before and
        12.34 after.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            scenario_id = seed_user["scenario"].id
            assert [m.side.id for m in money_moved.on_its_way(
                seed_user["account"].id, scenario_id,
            )] == [kroger.ref]
            checking = seed_user["account"]
            assert _held(seed_user, checking, visa) == (Decimal("700.00"), Decimal("0.00"))

            response = _save(auth_client, txn, kroger, _ticked)

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(kroger.ref) == (visa.id, None)
            assert [
                (m.side.id, m.amount, m.happened.day)
                for m in money_moved.on_its_way(visa.id, scenario_id)
            ] == [(kroger.ref, Decimal("-12.34"), _day(seed_user))]
            assert money_moved.on_its_way(
                seed_user["account"].id, scenario_id,
            ) == EMPTY_LIST
            assert _held(seed_user, checking, visa) == (
                Decimal("712.34"), Decimal("-12.34"),
            )

    def test_un_ticking_moves_a_card_purchase_back_with_its_pick_posted(
        self, app, auth_client, seed_user,
    ):
        """Two cards: the pick still posts the Amex when only the tick changed; that is no pick.

        The form draws "Which card" with the purchase's card selected, so an
        un-tick posts it back (``_details.tick_edit``'s echo rule); refusing it
        as "a card is picked but the box is not ticked" would refuse every un-tick.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, amex)
            fields, url = _edit_form(_list(auth_client, txn.id, editing=swipe.ref))
            assert ("card_account_id", str(amex.id)) in _unticked(fields)

            response = auth_client.patch(url, data=MultiDict(_unticked(fields)))

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(swipe.ref) == (txn.account_id, None)

    def test_picking_another_card_moves_it_there(self, app, auth_client, seed_user):
        """The Visa purchase re-picked as the Amex is on the Amex."""
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, visa)

            response = _save(
                auth_client, txn, swipe, lambda fields: _picked(fields, amex.id),
            )

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(swipe.ref) == (amex.id, None)

    def test_another_card_picked_with_the_tick_off_is_refused(
        self, app, auth_client, seed_user,
    ):
        """The Amex picked and the box un-ticked on a Visa purchase says two things: refused."""
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, visa)

            response = _save(
                auth_client, txn, swipe,
                lambda fields: _unticked(_picked(fields, amex.id)),
            )

            assert response.status_code == 400
            assert "A card is picked for Kroger but the credit card box is not ticked" in (
                html_lib.unescape(response.get_data(as_text=True))
            )
            assert _stored(swipe.ref) == (visa.id, None)

    def test_an_edit_form_drawn_before_the_deploy_is_refused_and_moves_nothing(
        self, app, auth_client, seed_user,
    ):
        """The old form ticked its box only for the flag: saved over a card purchase, refused.

        The review of task#3142 (M2).  A grid tab open across the deploy
        draws the Visa purchase's box off and posts no ``tick_drawn``; read
        as the new tick it would be an un-tick and move the purchase onto
        checking while the owner only renamed it.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, visa)
            fields, url = _edit_form(_list(auth_client, txn.id, editing=swipe.ref))
            old_form = [
                ("description", "Kroger #2") if name == "description"
                else (name, value)
                for name, value in _unticked(fields) if name != "tick_drawn"
            ]

            response = auth_client.patch(url, data=MultiDict(old_form))

            assert response.status_code == 422
            assert "drawn before the CC box started moving purchases" in (
                html_lib.unescape(response.get_data(as_text=True))
            )
            assert _stored(swipe.ref) == (visa.id, None)
            assert event(swipe.ref).description == "Kroger"

    def test_another_owners_card_picked_is_not_found_and_moves_nothing(
        self, app, auth_client, seed_user, seed_second_user,
    ):
        """A pick naming another owner's card, or no account at all: a 404, nothing written."""
        with app.app_context():
            add_card(seed_user, "Visa")
            add_card(seed_user, "Amex")
            theirs = add_card(seed_second_user, "Their Visa")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")

            for named in (theirs.id, theirs.id + 1_000_000):
                response = _save(
                    auth_client, txn, kroger,
                    lambda fields, named=named: _picked(_ticked(fields), named),
                )
                assert response.status_code == 404
                assert "Account not found." in response.get_data(as_text=True)
            assert _stored(kroger.ref) == (txn.account_id, None)

    def test_two_cards_and_no_pick_is_refused_in_words(
        self, app, auth_client, seed_user,
    ):
        """A checking purchase ticked with "Which card" on its prompt: the door asks which."""
        with app.app_context():
            add_card(seed_user, "Visa")
            add_card(seed_user, "Amex")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")

            response = _save(auth_client, txn, kroger, _ticked)

            assert response.status_code == 400
            assert "You have 2 credit cards: pick the one Kroger went on." in (
                response.get_data(as_text=True)
            )
            assert _stored(kroger.ref) == (txn.account_id, None)

    def test_a_paid_envelope_recording_its_purchases_draws_the_tick_and_moves_one(
        self, app, auth_client, seed_user,
    ):
        """Groceries paid from its $12.34 Kroger: the tick is drawn, and moves Kroger to the Visa.

        ruling#5018, under ruling#4901: a paid envelope that records
        its purchases takes an add, a correction and a delete in place, and
        the tick is a correction of which account a purchase's money went
        through.  This case refused the tick on any paid envelope until the
        merge of ruling#4901 (task#5011).  Groceries still records what its
        purchases add up to, 12.34, and stays Paid; what moves is the account
        the 12.34 is in flight on, checking's to the Visa's.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            transaction_service.apply_requested_status(
                db.session.get(Transaction, txn.id),
                ref_cache.status_id(StatusEnum.DONE),
            )
            db.session.commit()
            scenario_id = seed_user["scenario"].id
            fields, url = _edit_form(_list(auth_client, txn.id, editing=kroger.ref))
            assert ("is_credit", "false") in fields
            assert ("is_credit", "true") not in fields

            response = auth_client.patch(url, data=MultiDict(_ticked(fields)))

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(kroger.ref) == (visa.id, None)
            paid = db.session.get(Transaction, txn.id)
            assert paid.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert settled_figure(paid) == Decimal("12.34")
            assert [
                (m.side.id, m.amount)
                for m in money_moved.on_its_way(visa.id, scenario_id)
            ] == [(kroger.ref, Decimal("-12.34"))]
            assert money_moved.on_its_way(
                seed_user["account"].id, scenario_id,
            ) == EMPTY_LIST

class TestThePostingDayGoesWithTheOldAccount:
    """``_details.settle_day_after_move``: a day the save did not move is the old account's.

    The form says so before the Save, in ruling#7061's words; it cleared the day
    without a word until then.
    """

    @staticmethod
    def _posted(txn, seed_user, **account):
        """A $12.34 Kroger under *txn*, posted the day after it was bought."""
        kroger = bought(
            txn, Decimal("12.34"), _day(seed_user),
            bank_day=_day(seed_user) + timedelta(days=1), description="Kroger", **account,
        )
        db.session.commit()
        return kroger, (_day(seed_user) + timedelta(days=1)).strftime("%b %-d")

    def test_the_form_says_the_day_is_cleared_before_the_save(
        self, app, auth_client, seed_user,
    ):
        """One card: the account it leaves, the day and the card it would go to, all named.

        The tick is described by the sentence, so it is read out with the box.
        """
        with app.app_context():
            add_card(seed_user, "Capital One")
            txn = _groceries(seed_user)
            kroger, day = self._posted(txn, seed_user)

            page = _list(auth_client, txn.id, editing=kroger.ref)

            assert (
                f"Moving this to another account clears its Posted day ({day}), because that "
                "day was Checking's. If you know when Capital One took it, type that day."
            ) in _caption(page)
            note = f"cc-clears-entry-list-{txn.id}-{kroger.ref}"
            assert f'id="{note}"' in page
            assert f'aria-describedby="{note}"' in page

    def test_off_the_card_the_day_was_the_cards(self, app, auth_client, seed_user):
        """On the one card, un-ticking is the only move, so the row's account is named."""
        with app.app_context():
            card = add_card(seed_user, "Capital One")
            txn = _groceries(seed_user)
            kroger, day = self._posted(txn, seed_user, account=card)

            assert (
                f"clears its Posted day ({day}), because that day was Capital One's. If you "
                "know when Checking took it, type that day."
            ) in _caption(_list(auth_client, txn.id, editing=kroger.ref))

    def test_with_two_accounts_it_could_go_to_neither_is_named(
        self, app, auth_client, seed_user,
    ):
        """Two cards to pick from: which one took it is not known until one is picked."""
        with app.app_context():
            add_card(seed_user, "Capital One")
            add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger, _ = self._posted(txn, seed_user)

            assert (
                "If you know when the new account took it, type that day."
            ) in _caption(_list(auth_client, txn.id, editing=kroger.ref))

    @pytest.mark.parametrize("held", ["a day and no card", "a card and no day"])
    def test_with_no_day_or_no_card_nothing_is_said(
        self, app, auth_client, seed_user, held,
    ):
        """A purchase with no Posted day, or that nothing can move, has none to lose."""
        with app.app_context():
            txn = _groceries(seed_user)
            if held == "a card and no day":
                add_card(seed_user, "Capital One")
                kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            else:
                kroger, _ = self._posted(txn, seed_user)

            page = _list(auth_client, txn.id, editing=kroger.ref)

            assert 'name="settled_on"' in page, "the form is open"
            assert "clears its Posted day" not in page

    def test_a_posted_purchase_moved_onto_the_card_loses_its_day_and_link(
        self, app, auth_client, seed_user,
    ):
        """Posted on checking the day after it was bought, ticked: on the Visa from its own date.

        A checking true-up's day says nothing of when the card took it, and
        a purchase on a card counts from the day it was bought
        (ruling#2926, task#2958), so the day and the link go with checking.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = bought(
                txn, Decimal("12.34"), _day(seed_user),
                bank_day=_day(seed_user) + timedelta(days=1), description="Kroger",
            )
            db.session.commit()

            response = _save(auth_client, txn, kroger, _ticked)

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(kroger.ref) == (visa.id, None)
            moved = event(kroger.ref).side
            assert (moved.bank_day, moved.in_balance_id) == (None, None)

    def test_a_day_typed_in_the_same_save_is_kept_for_the_new_account(
        self, app, seed_user,
    ):
        """The owner's word for the card, typed with the tick, stands, entered."""
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            typed_day = an_entered_day(_day(seed_user) + timedelta(days=1))

            entry_service.update_entry(
                kroger.ref, seed_user["user"].id,
                on_card=True, settle_day=typed_day,
            )

            assert _stored(kroger.ref) == (visa.id, typed_day.day)

    def test_a_typed_day_the_cards_books_do_not_reach_is_refused(
        self, app, seed_user,
    ):
        """The day graded on the CARD's books, before anything is written."""
        with app.app_context():
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            cards_opening = account_opening_fact(card.id).opened_on
            txn = _groceries(seed_user)
            kroger = event(entry_service.create_entry(
                txn.id, seed_user["user"].id, entry_service.EntryDetails(
                    figure=typed(Decimal("12.34")), description="Kroger",
                    purchased_on=cards_opening - timedelta(days=1),
                ),
            ).side.id)
            db.session.commit()

            with pytest.raises(ValidationError, match=r"books open on"):
                entry_service.update_entry(
                    kroger.ref, seed_user["user"].id, on_card=True,
                    settle_day=an_entered_day(cards_opening),
                )
            db.session.rollback()
            assert _stored(kroger.ref) == (txn.account_id, None)


class TestAMatchedPurchaseNamesItsLineFirst:
    """CC-380's case: the move frees the purchase's line, named before the press."""

    def test_the_tick_names_the_line_and_its_save_frees_it(
        self, app, auth_client, seed_user,
    ):
        """Kroger matched to its checking line: the caption names it, the save frees it."""
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn, kroger, line = _matched_kroger(seed_user)
            page = _list(auth_client, txn.id, editing=kroger.ref)
            assert (
                f"come from the bank's {_day(seed_user):%-m/%-d} -$12.34 line."
            ) in said(page)
            assert (
                "Ticking CC puts this on Visa, unmatches it from that line, and clears the "
                "day it posted, because that day was Checking's. If you had entered a "
                "different amount or day bought, it goes back to yours. You can type Visa's "
                "day after you save."
            ) in says_on_a_computer(page)
            fields, url = _edit_form(page)
            assert ("shown_lines", str(line.id)) in fields

            response = auth_client.patch(url, data=MultiDict(_ticked(fields)))

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(kroger.ref)[0] == visa.id
            assert not _claimed(seed_user, line)

    @pytest.mark.parametrize(("typed_over", "owes_from"), [(None, 3), (1, 1)])
    def test_the_card_owes_what_he_entered_from_the_day_he_bought_it(
        self, app, auth_client, seed_user, typed_over, owes_from,
    ):
        """Bought day 3 for $12.34 by his word; checking's line made and posted it day 2, $13.84.

        The page shows the bank's day 2 and $13.84, and the form posts day 2 back with the
        tick.  The Visa owes $12.34 from day 3, or from the day he types in that same save.
        """
        with app.app_context():
            first = _day(seed_user)
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            kroger = bought(txn, Decimal("12.34"), first + timedelta(days=3))
            shown(
                kroger, Decimal("-13.84"), first + timedelta(days=2),
                difference=Decimal("-1.50"),
            )
            db.session.commit()
            fields, url = _edit_form(_list(auth_client, txn.id, editing=kroger.ref))
            assert ("purchased_on", (first + timedelta(days=2)).isoformat()) in fields
            if typed_over is not None:
                fields = [
                    (name, (first + timedelta(days=typed_over)).isoformat())
                    if name == "purchased_on" else (name, value) for name, value in fields
                ]

            response = auth_client.patch(url, data=MultiDict(_ticked(fields)))

            assert response.status_code == 200, response.get_data(as_text=True)
            _committed()
            ctx = BalanceContext.build(seed_user["user"].id, as_of=first + timedelta(days=5))
            assert [
                cash_balance_at(visa, ctx, first + timedelta(days=day)) for day in range(5)
            ] == [
                Decimal("-12.34") if day >= owes_from else Decimal("0.00") for day in range(5)
            ]

    def test_an_untouched_save_of_a_matched_purchase_keeps_its_match(
        self, app, auth_client, seed_user,
    ):
        """The caption's lines posted with no move: no match step is reached, so none is graded."""
        with app.app_context():
            add_card(seed_user, "Visa")
            txn, kroger, line = _matched_kroger(seed_user)

            response = _save(auth_client, txn, kroger)

            assert response.status_code == 200, response.get_data(as_text=True)
            account_id, _posted = _stored(kroger.ref)
            assert account_id == txn.account_id
            assert _claimed(seed_user, line)

    def test_a_form_drawn_before_the_match_is_refused_and_nothing_moves(
        self, app, auth_client, seed_user,
    ):
        """The form named no line; the move would free one: out of date, nothing saved."""
        with app.app_context():
            add_card(seed_user, "Visa")
            txn, kroger, line = _matched_kroger(seed_user)
            fields, url = _edit_form(_list(auth_client, txn.id, editing=kroger.ref))
            stale = [
                ("shown_lines", "") if name == "shown_lines" else (name, value)
                for name, value in _ticked(fields)
            ]

            response = auth_client.patch(url, data=MultiDict(stale))

            assert response.status_code == 400
            assert "Nothing was saved: this page was out of date." in (
                response.get_data(as_text=True)
            )
            account_id, _posted = _stored(kroger.ref)
            assert account_id == txn.account_id
            assert _claimed(seed_user, line)

    def test_a_companions_tick_is_refused_naming_the_purchase(
        self, app, companion_client, seed_user,
    ):
        """A companion is shown no line, and no tick; one from before the match is refused."""
        with app.app_context():
            add_card(seed_user, "Visa")
            txn, kroger, line = _matched_kroger(seed_user, companion_visible=True)
            unmatched(match_on(line.id))
            db.session.commit()
            before = _list(companion_client, txn.id, editing=kroger.ref)
            matched(line, kroger)
            db.session.commit()
            page = _list(companion_client, txn.id, editing=kroger.ref)
            assert all(name != "is_credit" for name, _value in _edit_form(page)[0])
            assert _KROGER_LINE not in page and "unmatches" not in page
            fields, url = _edit_form(before)
            assert all(name != "shown_lines" for name, _value in fields)

            response = companion_client.patch(url, data=MultiDict(_ticked(fields)))

            assert response.status_code == 400
            assert (
                "Kroger is matched to a line on the bank statement, so only "
                "the account owner can move it onto or off a card."
                in html_lib.unescape(response.get_data(as_text=True))
            )
            account_id, _posted = _stored(kroger.ref)
            assert account_id == txn.account_id
            assert _claimed(seed_user, line)

    def test_un_ticking_a_purchase_matched_on_the_card_names_the_cards_line(
        self, app, auth_client, seed_user,
    ):
        """A Visa purchase matched to the Visa's line: moving it off the Visa frees that line."""
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = _groceries(seed_user)
            swipe = _swipe(seed_user, txn, visa)
            line = a_bank_line(
                seed_user, an_import(seed_user, visa), amount="-12.34",
                posted_on=_day(seed_user), description=_KROGER_LINE,
            )
            db.session.commit()
            matched(line, swipe)
            db.session.commit()
            page = _list(auth_client, txn.id, editing=swipe.ref)
            assert (
                "Moving this off Visa, by un-ticking CC, unmatches it from that line, and "
                "clears the day it posted, because that day was Visa's. If you had entered a "
                "different amount or day bought, it goes back to yours. You can type "
                "Checking's day after you save."
            ) in says_on_a_computer(page)
            fields, url = _edit_form(page)
            assert ("shown_lines", str(line.id)) in fields

            response = auth_client.patch(url, data=MultiDict(_unticked(fields)))

            assert response.status_code == 200, response.get_data(as_text=True)
            assert _stored(swipe.ref)[0] == txn.account_id
            assert line.id not in lines_explained_on(visa.id)


class TestTheMoveIsOneWrite:
    """Rule 14: the two doors that move a movement's account reach one function."""

    def test_both_doors_call_the_one_write_and_neither_assigns_the_column(self, app):
        """Source census: the seam's re-point and the edit door call ``move_account``.

        Behaviour cannot tell one write from two spellings that agree, so the
        census is of the source: each door calls the shared write, and neither
        assigns a movement's ``account_id`` itself (the create door's
        constructor keyword is a new movement's, not a move).
        """
        services = Path(app.root_path) / "services"
        for door in ("status_seam/_covering.py", "entry_service/_doors.py"):
            source = (services / door).read_text(encoding="utf-8")
            assert "money_writer.move_account(" in source, door
            assigned = [
                node for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Assign)
                for target in node.targets
                if isinstance(target, ast.Attribute) and target.attr == "account_id"
            ]
            assert not assigned, door
