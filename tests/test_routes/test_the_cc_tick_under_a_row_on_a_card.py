"""task#7053: under a bill that lives on a card, a purchase may go on the owner's OTHER cards.

ruling#3411 (Josh, 2026-11-10, answer A): *"The tick is drawn there when you
have another card, and offers the other cards. Tick CC on the Shell purchase
and the $60.00 is on the Amex: the Amex owes $60.00 and the Visa owes nothing
for it. The same as Credit on a bill."*  Until step#4602 the purchase list drew
no tick on such a row whatever cards the owner had, so a purchase that went on
the Amex could only be filed on the Visa, which then owed what the Amex really
owes.

The one example: Groceries lives on the Visa, $800.00 a paycheck, and $60.00 at
Shell went on the Amex.  Each card's books open owing $0.00.  What is graded is
what the add and edit forms draw and what a browser posts from them, read back
after a commit: the purchase's account and what each card then owes.

Adding one, "Paid with" lists the accounts themselves and posts the one picked; changing
one, its two halves are the row's own card and another, and post the tick (step#7758).
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import CardItemKindEnum
from app.extensions import db
from app.services.balance_at import BalanceContext, cash_balance_at
from app.utils.dates import display_today
from tests._card_items import charged_under
from tests._cards import add_card, add_savings
from tests._events import bought, event, purchases_of
from tests._popups import bills_popup
from tests._test_helpers import (
    current_pay_period,
    generate_row_of,
    make_expense_template,
)
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import (
    _add_form,
    _edit_form,
    _list,
)
from tests.test_routes.test_the_cc_tick_moves_a_recorded_purchase import (
    _halves,
    _ticked,
    _unticked,
)

_SIXTY = Decimal("60.00")
_NOTHING = Decimal("0.00")


def _bought_on(seed_user):
    """The first day of the bootstrap paycheck: before today, inside every account's books."""
    return seed_user["bootstrap_period"].start_date


def _groceries_on(seed_user, account, period=None):
    """A Projected $800.00 Groceries envelope living on *account*, committed.

    In the bootstrap paycheck, or *period* where a test has saved its own.
    """
    template = make_expense_template(
        db.session, seed_user, amount="800.00", name="Groceries",
        category_key="Groceries", is_envelope=True, account=account,
    )
    row = generate_row_of(template, period or seed_user["bootstrap_period"])
    db.session.commit()
    return row


def _archived(account):
    """Archive *account*, committed, and return it."""
    account.is_active = False
    db.session.commit()
    return account


def _shell(seed_user, row, account=None):
    """$60.00 at Shell under *row*, on its own account or *account*, committed; return its id."""
    recorded = bought(
        row, _SIXTY, _bought_on(seed_user), account=account, description="Shell",
    )
    db.session.commit()
    return recorded.ref


def _owed(seed_user, *accounts):
    """What each of *accounts* owes at the end of the day Shell was bought.

    Read on that day, so what Groceries has left to spend, planned from the next
    day on, is in none of them.
    """
    db.session.expire_all()
    day = _bought_on(seed_user)
    ctx = BalanceContext.build(seed_user["user"].id, as_of=day)
    return tuple(-cash_balance_at(account, ctx, day) for account in accounts)


def _account_of(purchase_id):
    """The account the stored purchase *purchase_id* is on."""
    db.session.expire_all()
    return event(purchase_id).side.account_id


def _shell_through_the_add_form(client, seed_user, row, change):
    """Type $60.00 at Shell into *row*'s add form, apply *change* to its fields, and Add."""
    typed = {
        "amount": "60.00", "description": "Shell",
        "purchased_on": _bought_on(seed_user).isoformat(),
    }
    fields, _offerable, url = _add_form(bills_popup(client, row), row.id)
    return client.post(url, data=MultiDict(change([
        (name, typed.get(name, value)) for name, value in fields
    ])))


def _which_card(page):
    """The names the edit form's "Which card" offers, in the order it lists them."""
    [options] = re.findall(
        r'<select name="card_account_id".*?</select>', page, flags=re.S,
    )
    return re.findall(r'<option value="\d+">([^<]+)</option>', options)


def _paid_with(client, row):
    """What the add form's "Paid with" offers under *row*, then what is behind its link."""
    page = bills_popup(client, row)
    form = page[page.index(f'<form class="item-window__buy purchase-form" id="buy-{row.id}"'):]
    form = form[:form.index("</form>")]
    return re.findall(rf'<label for="buy-{row.id}-with-\d+">([^<]*)</label>', form)


def _paid_with_account(account):
    """The add form's fields with *account* picked, which posts alone."""
    def picked(fields):
        assert [name for name, _value in fields].count("account_id") == 1
        return [
            (name, str(account.id) if name == "account_id" else value) for name, value in fields
        ]
    return picked


class TestTheAddFormOffersTheOtherCards:
    """``movement_account.credit_cards``: the owner's cards less the one the row lives on."""

    def test_the_owners_only_card_has_no_other_beside_it(self, auth_client, seed_user):
        """Groceries on the Visa, the only card: checking is behind the link, and no card is."""
        row = _groceries_on(seed_user, add_card(seed_user, "Visa"))

        assert _paid_with(auth_client, row) == ["Visa", "Checking"]

    def test_the_one_other_card_takes_the_purchase(self, auth_client, seed_user):
        """The Visa and the Amex: the $60.00 is owed on the Amex, and the row says so."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        row = _groceries_on(seed_user, visa)

        assert _paid_with(auth_client, row) == ["Visa", "Amex", "Checking"]
        response = _shell_through_the_add_form(
            auth_client, seed_user, row, _paid_with_account(amex),
        )

        assert response.status_code == 200, response.get_data(as_text=True)
        assert 'title="On Amex"' in response.get_data(as_text=True)
        assert _owed(seed_user, visa, amex) == (_NOTHING, _SIXTY)

    def test_sent_as_drawn_the_purchase_is_on_the_rows_card(self, auth_client, seed_user):
        """The form sent as drawn: Shell is on the Visa, which owes the $60.00."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        row = _groceries_on(seed_user, visa)

        response = _shell_through_the_add_form(auth_client, seed_user, row, list)

        assert response.status_code == 200, response.get_data(as_text=True)
        assert _owed(seed_user, visa, amex) == (_SIXTY, _NOTHING)

    def test_two_other_cards_are_both_offered(self, auth_client, seed_user):
        """The Visa, the Amex and a Discover: all three are offered, and the Discover takes one."""
        visa, amex, discover = (
            add_card(seed_user, name) for name in ("Visa", "Amex", "Discover")
        )
        row = _groceries_on(seed_user, visa)

        assert _paid_with(auth_client, row) == ["Visa", "Amex", "Discover", "Checking"]
        response = _shell_through_the_add_form(
            auth_client, seed_user, row, _paid_with_account(discover),
        )

        assert response.status_code == 200, response.get_data(as_text=True)
        assert _owed(seed_user, visa, amex, discover) == (_NOTHING, _NOTHING, _SIXTY)

    def test_an_archived_other_card_is_not_offered(self, auth_client, seed_user):
        """The Amex archived: the Visa is the only card left."""
        visa = add_card(seed_user, "Visa")
        _archived(add_card(seed_user, "Amex"))
        row = _groceries_on(seed_user, visa)

        assert _paid_with(auth_client, row) == ["Visa", "Checking"]


class TestTheEditFormMovesItBetweenThem:
    """The edit form's two halves, under Groceries on the Visa."""

    def test_ticking_moves_it_onto_the_other_card(self, auth_client, seed_user):
        """Shell filed on the Visa, the other half picked: the $60.00 leaves it for the Amex."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        row = _groceries_on(seed_user, visa)
        shell = _shell(seed_user, row)
        assert _owed(seed_user, visa, amex) == (_SIXTY, _NOTHING)
        page = _list(auth_client, row.id, editing=shell)
        fields, url = _edit_form(page)
        assert ("is_credit", "true") not in fields
        assert _halves(page) == ["Visa", "Amex"]

        response = auth_client.patch(url, data=MultiDict(_ticked(fields)))

        assert response.status_code == 200, response.get_data(as_text=True)
        assert _account_of(shell) == amex.id
        assert _owed(seed_user, visa, amex) == (_NOTHING, _SIXTY)

    def test_none_of_two_other_cards_picked_is_refused_in_words(
        self, auth_client, seed_user,
    ):
        """The card's half with "Which card" on its prompt: the count is of the other two."""
        visa, amex, discover = (
            add_card(seed_user, name) for name in ("Visa", "Amex", "Discover")
        )
        row = _groceries_on(seed_user, visa)
        shell = _shell(seed_user, row)
        page = _list(auth_client, row.id, editing=shell)
        assert _which_card(page) == ["Amex", "Discover"]
        fields, url = _edit_form(page)

        response = auth_client.patch(url, data=MultiDict(_ticked(fields)))

        assert response.status_code == 400
        assert (
            "Groceries lives on Visa, and you have 2 other credit cards: pick "
            "the one Shell went on."
        ) in response.get_data(as_text=True)
        assert _owed(seed_user, visa, amex, discover) == (_SIXTY, _NOTHING, _NOTHING)

    def test_un_ticking_puts_it_back_on_the_rows_card(self, auth_client, seed_user):
        """Shell on the Amex, un-ticked: it goes back to the Visa, not to checking."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        row = _groceries_on(seed_user, visa)
        shell = _shell(seed_user, row, amex)
        fields, url = _edit_form(_list(auth_client, row.id, editing=shell))
        assert ("is_credit", "true") in fields

        response = auth_client.patch(url, data=MultiDict(_unticked(fields)))

        assert response.status_code == 200, response.get_data(as_text=True)
        assert _account_of(shell) == visa.id
        assert _owed(seed_user, visa, amex) == (_SIXTY, _NOTHING)

    def test_a_purchase_on_an_archived_card_is_still_drawn_ticked(
        self, auth_client, seed_user,
    ):
        """The Amex archived after Shell went on it: ticked and named, so it can come off."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        row = _groceries_on(seed_user, visa)
        shell = _shell(seed_user, row, amex)
        _archived(amex)

        page = _list(auth_client, row.id, editing=shell)
        fields, url = _edit_form(page)
        assert ("is_credit", "true") in fields
        assert 'title="On Amex"' in page
        response = auth_client.patch(url, data=MultiDict(_unticked(fields)))

        assert response.status_code == 200, response.get_data(as_text=True)
        assert _owed(seed_user, visa, amex) == (_SIXTY, _NOTHING)


class TestAnUntouchedSaveMovesNothing:
    """The form draws what the door reads, wherever the purchase is (task#3146's fourth point)."""

    def _saved_as_drawn(self, client, row, purchase_id):
        """Open the purchase's edit form and Save it with nothing changed; its account after."""
        fields, url = _edit_form(_list(client, row.id, editing=purchase_id))
        response = client.patch(url, data=MultiDict(fields))
        assert response.status_code == 200, response.get_data(as_text=True)
        return _account_of(purchase_id)

    def test_on_an_archived_card_beside_two_active_ones(self, auth_client, seed_user):
        """Shell on an archived Amex, a Visa and a Discover active: the pick is on its prompt."""
        amex = add_card(seed_user, "Amex")
        add_card(seed_user, "Visa")
        add_card(seed_user, "Discover")
        row = _groceries_on(seed_user, seed_user["account"])
        shell = _shell(seed_user, row, amex)
        _archived(amex)

        assert self._saved_as_drawn(auth_client, row, shell) == amex.id
        assert _owed(seed_user, amex) == (_SIXTY,)

    def test_on_another_account_that_is_no_card(self, auth_client, seed_user):
        """Shell paid from Savings under a checking row: un-ticked, and it stays on Savings."""
        add_card(seed_user, "Visa")
        savings = add_savings(seed_user)
        row = _groceries_on(seed_user, seed_user["account"])
        shell = _shell(seed_user, row, savings)

        assert self._saved_as_drawn(auth_client, row, shell) == savings.id

    @pytest.mark.parametrize("others", [1, 2], ids=["no_pick", "a_pick"])
    def test_on_another_card_under_a_row_on_a_card(self, auth_client, seed_user, others):
        """Shell on the Amex under Groceries on the Visa stays there, a pick drawn or not."""
        visa, amex = add_card(seed_user, "Visa"), add_card(seed_user, "Amex")
        if others == 2:
            add_card(seed_user, "Discover")
        row = _groceries_on(seed_user, visa)
        shell = _shell(seed_user, row, amex)

        assert self._saved_as_drawn(auth_client, row, shell) == amex.id
        assert _owed(seed_user, visa, amex) == (_NOTHING, _SIXTY)


@pytest.mark.parametrize("kind", list(CardItemKindEnum), ids=lambda kind: kind.name.lower())
def test_a_cards_own_item_offers_no_other_card(
    auth_client, seed_user, seed_periods_today, kind,
):
    """The Visa's Interest, Fees and Cash back beside an Amex: neither form offers it.

    What such a row lists is money the Visa itself moved (step#1038, step#1247),
    so no other card can have charged it.  Groceries beside them on the same card
    offers the Amex, so it is the item and not the card that withholds it.
    """
    visa = add_card(seed_user, "Visa")
    add_card(seed_user, "Amex")
    row = charged_under(
        seed_user, seed_periods_today, visa, kind, ("29.00", display_today(), None),
    )
    [entry] = purchases_of(row)

    assert "Amex" not in bills_popup(auth_client, row)
    assert "Paid with" not in _list(auth_client, row.id, editing=entry.ref)
    beside = _groceries_on(
        seed_user, visa, current_pay_period(seed_user["user"].id),
    )
    assert "Amex" in _paid_with(auth_client, beside)
