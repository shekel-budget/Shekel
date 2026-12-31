"""A paid envelope's purchases are corrected in place, and the next paycheck follows.

Plan step balance:X-ax, task#4898 (ruling#4901).  An envelope paid from its purchases
is worth their sum, so its purchase list offers what an unpaid one's does: add, correct, delete.
One paid at a typed Actual is closed, and its list says why and what to do instead, in the
purchase doors' own sentence (``entry_service.closed_purchases_refusal``).

The edit card's Status box says what setting a carried envelope back takes out of the next
paycheck, before the Save.

Every correction posts what the rendered form holds, as a browser does, with the one field the
owner changed.  Every figure is worked by hand from two `$500.00` budgets, one per paycheck, with
`$57.96` spent in the first: `$442.04` is carried, and the next is worth ``500 + 442.04 =
$942.04``.
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    carry_forward_service,
    entry_service,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.row_valuation import settled_figure
from tests._events import bought, event, matches, shown, unmatched
from tests._popups import bills_popup
from tests._statement_forms import form_fields
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    resolved_amount,
)
from tests.test_routes._undo_button import undo_button


def _carry(seed_user, source_period, target_period):
    """Carry *source_period*'s unpaid rows into *target_period* and commit."""
    carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()


def _envelopes(seed_user, periods, spent="57.96"):
    """Return ``(source, target, purchase)``, the source holding one purchase, unpaid."""
    template = make_expense_template(
        db.session, seed_user, amount="500.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
    )
    source = generate_row_of(template, periods[0])
    target = generate_row_of(template, periods[1])
    purchase = bought(source, Decimal(spent), date(2026, 1, 5), description="Kroger")
    db.session.commit()
    return source, target, purchase


def _carried(seed_user, periods, spent="57.96"):
    """The same three, with the source paid by the carry."""
    source, target, purchase = _envelopes(seed_user, periods, spent)
    _carry(seed_user, periods[0], periods[1])
    assert source.rolled_into is target, "fixture: the carry is linked"
    assert resolved_amount(target) == Decimal("1000.00") - Decimal(spent)
    return source, target, purchase


def _list(client, row, **query):
    """Return *row*'s purchase list as a press in its window draws it."""
    response = client.get(f"/transactions/{row.id}/entries", query_string=query)
    assert response.status_code == 200
    return response.data.decode()


def _purchases_part(client, row):
    """Return the part of *row*'s window that adds a purchase and lists them, to its end."""
    page = bills_popup(client, row)
    return page[page.index(f'<div id="purchases-{row.id}"'):]


def _said(page):
    """Return *page* unescaped with its whitespace collapsed, to read a sentence in."""
    return " ".join(html.unescape(page).split())


def _save(client, row, purchase, **changed):
    """Open *purchase*'s edit form, change the named fields, and press Save.

    The form is named by its whole ``hx-patch``, as the window draws it, and the Save goes
    there, as a browser's does (ruling#4560: a part of an address names no form).
    """
    door = f"/transactions/{row.id}/entries/{purchase.ref}"
    held = form_fields(
        _list(client, row, editing=purchase.ref), door, attribute="hx-patch",
    )
    names = [name for name, _value in held]
    assert set(changed) <= set(names), f"the form renders only {names}"
    sent = {}
    for name, value in held:
        sent.setdefault(name, []).append(changed.get(name, value))
    response = client.patch(door, data=sent)
    assert response.status_code == 200, response.data.decode()
    db.session.expire_all()


class TestAPaidEnvelopeIsCorrectedInPlace:
    """Add, correct and delete on an envelope its carry paid."""

    def test_a_correction_moves_the_next_paycheck_in_one_step(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """`$57.96` was `$67.96`: `$942.04` becomes ``500 + (500 - 67.96) = $932.04``."""
        with app.app_context():
            source, target, purchase = _carried(seed_user, seed_periods)

            _save(auth_client, source, purchase, amount="67.96")

            assert settled_figure(source) == Decimal("67.96")
            assert source.rolled_into is target
            assert resolved_amount(target) == Decimal("932.04")

    def test_the_window_adds_one_and_opens_each_to_change_or_delete(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """What an unpaid envelope's has, the add form one press away, and no notice."""
        with app.app_context():
            source, _target, purchase = _carried(seed_user, seed_periods)

            page = _purchases_part(auth_client, source)

            form = page.index(f'hx-post="/transactions/{source.id}/entries"')
            assert "Add a purchase" in page[:form]
            assert f'hx-get="/transactions/{source.id}/entries?editing={purchase.ref}"' in page
            assert "has settled" not in page
            assert (
                f'hx-delete="/transactions/{source.id}/entries/{purchase.ref}"'
                in _list(auth_client, source, editing=purchase.ref)
            )

    def test_marked_paid_without_a_carry_is_open_too(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Paid by hand from `$57.96`: corrected to `$67.96`, and the next keeps `$500.00`."""
        with app.app_context():
            source, target, purchase = _envelopes(seed_user, seed_periods)
            transaction_service.settle_transaction(source)
            db.session.commit()

            _save(auth_client, source, purchase, amount="67.96")

            assert settled_figure(source) == Decimal("67.96")
            assert resolved_amount(target) == Decimal("500.00")


class TestASaveThatLeavesTheAmountAlone:
    """The form posts the amount it opened with; that is nobody typing it."""

    def _shown_by_the_bank(self, seed_user, periods):
        """Return ``(source, purchase)``: `$57.96` as the bank's line says it.

        The owner had typed `$57.90`, and took the bank's 6 cents more with the match.
        """
        source, _target, purchase = _carried(seed_user, periods)
        entry_service.update_entry(
            purchase.ref, seed_user["user"].id, figure=Decimal("57.90"),
        )
        shown(
            event(purchase.ref), Decimal("-57.96"), date(2026, 1, 6),
            difference=Decimal("-0.06"),
        )
        db.session.commit()
        assert event(purchase.ref).amount == Decimal("57.96")
        return source, purchase

    def test_a_rename_leaves_what_he_typed_beneath_the_line(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Renamed alone: the `$57.96` shown is the line's, and an undo shows `$57.90`."""
        with app.app_context():
            source, purchase = self._shown_by_the_bank(seed_user, seed_periods)

            _save(auth_client, source, purchase, description="Kroger fuel")

            renamed = event(purchase.ref)
            assert renamed.description == "Kroger fuel"
            assert renamed.amount == Decimal("57.96")
            unmatched(matches()[0])
            db.session.commit()
            assert event(purchase.ref).amount == Decimal("57.90")

    def test_a_changed_amount_is_the_owners(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The control: a figure the owner did type is kept, its match undone (ruling#563)."""
        with app.app_context():
            source, purchase = self._shown_by_the_bank(seed_user, seed_periods)
            unmatched(matches()[0])
            db.session.commit()

            _save(auth_client, source, purchase, amount="67.96")

            corrected = event(purchase.ref)
            assert corrected.amount == Decimal("67.96")

    def test_a_charge_turned_refund_is_a_change(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The same `57.96` with Refund chosen is ``-$57.96``, not the stored figure."""
        with app.app_context():
            source, target, purchase = _carried(seed_user, seed_periods)

            _save(
                auth_client, source, purchase, direction=entry_service.REFUND,
            )

            assert event(purchase.ref).amount == Decimal("-57.96")
            # 500 + (500 - -57.96)
            assert resolved_amount(target) == Decimal("1057.96")


class TestAnEnvelopePaidAtATypedActual:
    """Its figure would not move with its purchases, so the list is closed."""

    def test_the_list_says_so_and_offers_no_add_form(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Paid holding no purchase: the way through is to mark it paid again."""
        with app.app_context():
            _source, target, _purchase = _envelopes(seed_user, seed_periods)
            transaction_service.settle_transaction(target)
            db.session.commit()
            assert settled_figure(target) == Decimal("500.00")

            page = _purchases_part(auth_client, target)

            assert "/entries" not in page
            said = _said(page)
            assert (
                "Groceries has settled and records a fixed figure, so no "
                "purchase can be added to it, changed or removed"
            ) in said
            assert "make the change, and mark it paid again" in said
            assert "next paycheck" not in said

    def test_a_carried_one_is_told_to_carry_it_again(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Nothing spent, carried whole, then `$20.00` typed as its Actual.

        Marking it paid again would leave the `$480.00` it carried out of the
        next paycheck, so the remedy is to carry it forward again.
        """
        with app.app_context():
            source, target, purchase = _envelopes(seed_user, seed_periods)
            entry_service.delete_entry(purchase.ref, seed_user["user"].id)
            db.session.commit()
            _carry(seed_user, seed_periods[0], seed_periods[1])
            response = auth_client.patch(
                f"/transactions/{source.id}", data={"settled_amount": "20.00"},
            )
            assert response.status_code == 200, response.data.decode()
            db.session.expire_all()
            assert resolved_amount(target) == Decimal("980.00")

            page = _purchases_part(auth_client, source)

            assert "/entries" not in page
            said = _said(page)
            assert "make the change, and carry it forward again" in said
            assert "mark it paid again" not in said

    def test_following_that_remedy_keeps_the_money(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Set back, a `$57.96` purchase added, carried again: `$942.04`.

        What the sentence promises, done through the doors it names.
        """
        with app.app_context():
            source, target, purchase = _envelopes(seed_user, seed_periods)
            entry_service.delete_entry(purchase.ref, seed_user["user"].id)
            db.session.commit()
            _carry(seed_user, seed_periods[0], seed_periods[1])
            auth_client.patch(
                f"/transactions/{source.id}", data={"settled_amount": "20.00"},
            )

            set_back = auth_client.patch(f"/transactions/{source.id}", data={
                "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
            })
            assert set_back.status_code == 200, set_back.data.decode()
            added = auth_client.post(f"/transactions/{source.id}/entries", data={
                "amount": "57.96", "direction": "charge",
                "description": "Kroger", "purchased_on": "2026-01-05",
            })
            assert added.status_code == 200, added.data.decode()
            db.session.expire_all()
            _carry(seed_user, seed_periods[0], seed_periods[1])

            assert settled_figure(source) == Decimal("57.96")
            assert resolved_amount(target) == Decimal("942.04")


class TestReopenSaysWhatItUndoes:
    """The envelope's page, before the press that clears the carry (ruling#3977).

    ruling#4901 put these words in the Status box, which said what setting the
    envelope back would do; Reopen took its place (ruling#6495) and asks them.
    """

    @staticmethod
    def _button(client, row):
        """Return *row*'s Undo button, ``None`` where its page draws none."""
        response = client.get(f"/transactions/{row.id}/full-edit")
        assert response.status_code == 200
        return undo_button(response.data.decode())

    def test_it_names_the_money_and_the_paycheck(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """`$442.04` out of the next paycheck, and which press puts it back.

        `$500.00` less the `$57.96` spent is held back again too.
        """
        with app.app_context():
            source, target, _purchase = _carried(seed_user, seed_periods)
            payday = seed_periods[1].start_date.strftime("%b %-d")

            assert self._button(auth_client, source).question == (
                "Reopen Groceries? Its 1 purchase stays, and the $442.04 left of its "
                f"budget is held back again. The $442.04 it carried into the {payday} "
                "paycheck comes out of that paycheck. Marking it paid again does not "
                "put it back; carrying it forward again does."
            )
            assert self._button(auth_client, target) is None, "CONTROL: it is not paid"

    @pytest.mark.parametrize("then", ["paid", "paid_and_carried_on"])
    def test_it_is_silent_once_the_next_one_is_paid(
        self, app, auth_client, seed_user, seed_periods, then,
    ):
        """The undo is refused there, so the reason stands where the button would."""
        with app.app_context():
            source, target, _purchase = _carried(seed_user, seed_periods)
            if then == "paid":
                transaction_service.settle_transaction(target)
                db.session.commit()
            else:
                generate_row_of(source.template, seed_periods[2])
                _carry(seed_user, seed_periods[1], seed_periods[2])
                db.session.expire_all()
                assert db.session.get(
                    Transaction, target.id,
                ).rolled_into_id is not None

            assert self._button(auth_client, source) is None
            page = auth_client.get(f"/transactions/{source.id}/full-edit")
            assert "Undo or reopen that one first" in _said(page.data.decode())

    def test_it_is_silent_where_nothing_was_carried(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Spent whole and linked, carrying `$0.00`; and paid with no carry at all."""
        with app.app_context():
            whole, _target, _purchase = _carried(
                seed_user, seed_periods, spent="500.00",
            )
            assert "it carried into" not in self._button(auth_client, whole).question

            alone, _next, _bought = _envelopes(seed_user, seed_periods[3:5])
            transaction_service.settle_transaction(alone)
            db.session.commit()
            assert "it carried into" not in self._button(auth_client, alone).question
