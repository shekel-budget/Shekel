"""task#3143: a purchase on the card reads as on the card, in the cell and the list.

From task#2930's review (M5, reproduced): "on the card" had two spellings on
screen, and the grid's "on CC" figure read only the old one.  A purchase the CC
tick puts ON the card (task#2930 and task#3142) carries no CC flag,
so a $120.00 purchase ticked onto the Visa in an $800.00 Groceries envelope
titled the cell "$120.00 / $800.00 -- $680.00 remaining -- 1 entry", with no
"includes $120.00 on CC", and beside an old $100.00 flagged line and a $50.00
tick it said "includes $100.00 on CC", $50.00 short.  The purchase list drew no
CC badge on the ticked purchase; the badge is the account's own mark since
ruling#6691, in the credit colour with a card icon.

**One predicate now** (``movement_account.purchase_card``): a purchase on a
card other than the account its row lives on, which is what the edit form's tick
reads a purchase as.  The old flag was a
second arm until step#1034 put each flagged line on the card.  It
is NARROWER than the money side's "not on the row's account"
(``cash_ledger._cash_leg._moves_elsewhere``): a purchase paid from checking
under a row that lives on the Visa, or on Savings, has moved off its row's
account and is on no card, and the last class below grades that it is not
called one.

**The posted indicator does not read it** (the review of this task): a
purchase on a card is a movement ON the card, in flight there until its posting
day, so the list draws its indicator as it always did.

What is graded is what each screen draws: the desktop cell's title
(``/transactions/<id>/cell``), the window's purchase list (``/transactions/<id>/entries``)
the phone row's label on the grid's first render, and the list on a companion's page,
the path whose context the grid macro unpacks key by key.  The window marks a purchase
on a card with the card's icon, and one that has posted with a green check
(step#7758); the companion's list says each in words.
"""

from __future__ import annotations

import html as html_lib
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.account import Account
from tests._cards import add_card, add_savings
from tests._events import Plan, bought, purchases_of
from tests._test_helpers import (
    current_pay_period,
    generate_row_of,
    make_expense_template,
)

#: The mark a companion's list draws on a purchase on a card, up to the card's
#: name (ruling#6691: one mark, where a CC badge stood beside the account's).
_LISTS_CARD_MARK = '<span class="badge-credit" title="On '

#: What a companion's list says of a purchase whose posting day is not recorded.
_UNPOSTED = "Still outstanding"

#: The window's mark of a purchase on a card, up to the card's name.
_CARD_MARK = '<i class="bi bi-credit-card item-window__card" role="img" title="On '

#: The window's mark of a purchase that has posted.
_POSTED_MARK = "bi-check2"


def _bought_on(period):
    """The day after *period*'s payday: inside it, and before today."""
    return period.start_date + timedelta(days=1)


def _groceries(seed_user, period, *, account=None):
    """A Projected $800.00 Groceries envelope in *period*, on *account* or checking."""
    template = make_expense_template(
        db.session, seed_user, amount="800.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
        **({"account": account} if account is not None else {}),
    )
    row = generate_row_of(template, period)
    db.session.commit()
    return row


def _on_the_visa(client, row, amount, description, bought_on):
    """Record a purchase paid with the owner's Visa, as the add form posts it; return it."""
    visa = db.session.query(Account).filter_by(user_id=row.user_id, name="Visa").one()
    response = client.post(
        f"/transactions/{row.id}/entries",
        data={
            "amount": amount,
            "direction": "charge",
            "description": description,
            "purchased_on": bought_on.isoformat(),
            "account_id": str(visa.id),
        },
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    return _the(row.id, description)


def _recorded(seed_user, row, amount, description, account=None):
    """Record a purchase bought in the bootstrap paycheck, paid from *account*.

    Its row's account by default.
    """
    bought(
        row, Decimal(amount), _bought_on(seed_user["bootstrap_period"]),
        account=account, description=description,
    )
    db.session.commit()


def _the(row_id, description):
    """The purchase *description* under *row_id*, as it is stored now."""
    db.session.expire_all()
    [found] = [
        one for one in purchases_of(Plan(row_id)) if one.description == description
    ]
    return found


def _words(page):
    """The page's text as one line of words, entities decoded: what a reader sees."""
    return " ".join(html_lib.unescape(page).split())


def _cell(client, row):
    """The desktop cell for *row*, as one line of words."""
    response = client.get(f"/transactions/{row.id}/cell")
    assert response.status_code == 200
    return _words(response.get_data(as_text=True))


def _list(client, row):
    """The purchase list for *row*, as a press in its window draws it."""
    response = client.get(f"/transactions/{row.id}/entries")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _line(page, description):
    """The window's line for the purchase *description*: the button that is the whole of it."""
    at = page.index(f'<span class="item-window__store">{description}<')
    start = page.rindex('<button type="button" class="item-window__purchase"', 0, at)
    return page[start:page.index("</button>", at)]


def _lists_row(page, description, *, after=0):
    """A companion's list's row for *description*: its two lines.

    Each display row opens with a ``<div>`` of the class ``purchase``; the row is the text from
    its opening to the next one, so what it holds is that purchase's alone, but for the last
    row's, which runs to the end of the page.  *after* starts the search there, for a page
    holding more than one list.
    """
    opener = '<div class="purchase '
    at = page.index(f"{description}\n", page.index(opener, after))
    start, following = page.rindex(opener, after, at), page.find(opener, at)
    return page[start:following if following != -1 else len(page)]


class TestTheCellCountsAPurchaseOnTheCardOnCC:
    """The cell's title and the phone card's label sum every purchase on a card."""

    def test_a_purchase_ticked_onto_the_card_is_included_on_cc(
        self, app, auth_client, seed_user,
    ):
        """$120.00 ticked onto the Visa in an $800.00 envelope: the title says so.

        Arithmetic: 800.00 - 120.00 = 680.00 remaining, and the one purchase,
        $120.00, is on the card.  Before task#3143 the title stopped at
        "1 entry": the sum read only the old flag, which the tick never writes.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period)
            _on_the_visa(auth_client, row, "120.00", "Kroger", _bought_on(period))

            assert (
                "$120.00 / $800.00 -- $680.00 remaining -- 1 entry -- "
                "includes $120.00 on CC"
            ) in _cell(auth_client, row)

    def test_a_checking_purchase_beside_a_tick_is_not_on_cc(
        self, app, auth_client, seed_user,
    ):
        """$30.00 on checking beside a $120.00 tick: only the tick is on CC.

        Arithmetic: 30.00 + 120.00 = 150.00 spent, 800.00 - 150.00 = 650.00
        remaining, $120.00 of it on the card.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period)
            _recorded(seed_user, row, "30.00", "Aldi")
            _on_the_visa(auth_client, row, "120.00", "Kroger", _bought_on(period))

            assert (
                "$150.00 / $800.00 -- $650.00 remaining -- 2 entries -- "
                "includes $120.00 on CC"
            ) in _cell(auth_client, row)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_phone_cards_label_on_the_grid_includes_the_on_the_visa(
        self, app, auth_client, seed_user,
    ):
        """The grid's first render: the phone card's label sums the tick on CC too.

        The label is ``render_one_card``'s, from the same sums the cell
        reads (``entry_service.build_entry_sums_dict``).  Arithmetic as the
        first case: 800.00 - 120.00 = 680.00.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            period = current_pay_period(seed_user["user"].id)
            row = _groceries(seed_user, period)
            _on_the_visa(auth_client, row, "120.00", "Kroger", period.start_date)

            response = auth_client.get("/grid")
            assert response.status_code == 200
            assert (
                "Groceries: $120.00 / $800.00 -- $680.00 remaining -- "
                "1 entry -- includes $120.00 on CC"
            ) in _words(response.get_data(as_text=True))


class TestThePurchaseListMarksAPurchaseOnTheCard:
    """The card's mark on every purchase on a card; the posted indicator on every purchase."""

    def test_a_ticked_purchase_has_the_mark_and_its_indicator(
        self, app, auth_client, seed_user,
    ):
        """The tick's purchase: marked as on the Visa, and its posted indicator.

        Before task#3143 it drew no badge.  The indicator stays: the purchase
        is a movement on the Visa, in flight there until its posting day is
        recorded, so whether it has posted is the card's to show.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period)
            _on_the_visa(auth_client, row, "120.00", "Kroger", _bought_on(period))

            kroger = _line(_list(auth_client, row), "Kroger")
            assert f'{_CARD_MARK}Visa"' in kroger
            assert _POSTED_MARK not in kroger

    def test_a_checking_purchase_has_the_indicator_and_no_mark(
        self, app, auth_client, seed_user,
    ):
        """A purchase on its row's checking: no mark, and the indicator drawn."""
        with app.app_context():
            add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period)
            _recorded(seed_user, row, "30.00", "Aldi")

            aldi = _line(_list(auth_client, row), "Aldi")
            assert _CARD_MARK not in aldi
            assert _POSTED_MARK not in aldi
            assert "Checking" not in aldi

    def test_a_purchase_on_an_archived_card_is_still_marked_and_on_it(
        self, app, auth_client, seed_user,
    ):
        """The Visa archived after the tick: no card is offered, and the purchase is still on it.

        With the owner's only card archived, ``tick_cards`` is empty, so the
        edit form asks what paid for this purchase only because it IS on a
        card (``PurchaseLine.on_a_card``), the card's half picked so an untouched Save
        leaves it there; its line keeps its mark.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period)
            kroger = _on_the_visa(auth_client, row, "120.00", "Kroger", _bought_on(period))
            visa_id, kroger_id = visa.id, kroger.ref
            assert auth_client.post(f"/accounts/{visa_id}/archive").status_code == 302

            assert _CARD_MARK in _line(_list(auth_client, row), "Kroger")
            response = auth_client.get(
                f"/transactions/{row.id}/entries",
                query_string={"editing": kroger_id},
            )
            assert response.status_code == 200
            page = response.get_data(as_text=True)
            start = page.index(f'id="purchase-{kroger_id}-form-on"')
            half = page[page.rindex("<input", 0, start):page.index(">", start) + 1]
            assert 'name="is_credit" value="true"' in half
            assert "checked" in half

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_companions_first_render_marks_the_tick(
        self, app, auth_client, companion_client, seed_user,
    ):
        """The list on their page, from the grid macro's unpacked context, marks it too."""
        with app.app_context():
            add_card(seed_user, "Visa")
            period = current_pay_period(seed_user["user"].id)
            row = _groceries(seed_user, period)
            _on_the_visa(auth_client, row, "120.00", "Kroger", period.start_date)
            row.template.companion_visible = True
            db.session.commit()

            response = companion_client.get("/companion/")
            assert response.status_code == 200
            page = response.get_data(as_text=True)
            # Their page draws each list under the ``tp`` prefix
            # (``companion/_paycheck.html``).
            kroger = _lists_row(
                page, "Kroger", after=page.index(f'id="entry-list-tp-{row.id}"'),
            )
            assert _LISTS_CARD_MARK in kroger
            assert _UNPOSTED in kroger


class TestOnACardIsNarrowerThanOffItsRowsAccount:
    """A purchase off its row's account and on no card is not on CC; one on another card is."""

    def test_checking_under_a_row_on_the_card_is_not_on_cc(
        self, app, auth_client, seed_user,
    ):
        """Groceries on the Visa, one purchase paid from checking: no CC anywhere.

        ``_moves_elsewhere`` is true of it (checking is not the row's account)
        and it is on no card, so the cell says nothing on CC, and the list names
        checking beside no card's mark.
        Arithmetic: 800.00 - 45.00 = 755.00 remaining.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period, account=visa)
            _recorded(
                seed_user, row, "45.00", "Target",
                account=seed_user["account"],
            )

            cell = _cell(auth_client, row)
            assert "$45.00 / $800.00 -- $755.00 remaining -- 1 entry" in cell
            assert "on CC" not in cell
            target = _line(_list(auth_client, row), "Target")
            assert _CARD_MARK not in target
            assert "<small>Checking</small>" in target

    def test_a_purchase_on_the_cards_own_row_is_not_on_cc(
        self, app, auth_client, seed_user,
    ):
        """Groceries on the Visa, a purchase on the Visa: no CC anywhere.

        The tick on a row that lives on a card offers the owner's other cards
        alone (``movement_account.credit_cards``), so a mark here would name a
        card that the purchase's own edit form has no tick to take it off.
        Arithmetic: 800.00 - 60.00 = 740.00.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period, account=visa)
            _recorded(seed_user, row, "60.00", "Shell")

            cell = _cell(auth_client, row)
            assert "$60.00 / $800.00 -- $740.00 remaining -- 1 entry" in cell
            assert "on CC" not in cell
            assert _CARD_MARK not in _line(_list(auth_client, row), "Shell")

    def test_checking_under_a_row_on_savings_is_not_on_cc(
        self, app, auth_client, seed_user,
    ):
        """Groceries on Savings, one purchase paid from checking: no CC anywhere.

        "Paid from" offers a Savings row Checking too (ruling#3227), so
        this purchase has moved off its row's account and is on no card.
        Arithmetic: 800.00 - 45.00 = 755.00 remaining.
        """
        with app.app_context():
            add_card(seed_user, "Visa")
            savings = add_savings(seed_user)
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period, account=savings)
            _recorded(
                seed_user, row, "45.00", "Target",
                account=seed_user["account"],
            )

            cell = _cell(auth_client, row)
            assert "$45.00 / $800.00 -- $755.00 remaining -- 1 entry" in cell
            assert "on CC" not in cell
            target = _line(_list(auth_client, row), "Target")
            assert _CARD_MARK not in target
            assert "<small>Checking</small>" in target, (
                "the list must name the account that paid, which is not the row's"
            )

    def test_another_card_under_a_row_on_the_card_is_on_cc(
        self, app, auth_client, seed_user,
    ):
        """Groceries on the Visa, $50.00 on the Visa and $30.00 on the Amex: $30.00 on CC.

        The Amex purchase is on a card other than its row's account, so the
        list marks it and the cell counts it; the Visa purchase is on its
        row's account, so neither does.
        The cell's figure is the sum of what the list marks, one predicate
        for both (``movement_account.purchase_card``).  Arithmetic: 50.00 + 30.00
        = 80.00 spent, 800.00 - 80.00 = 720.00 remaining, 30.00 on CC.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            amex = add_card(seed_user, "Amex")
            period = seed_user["bootstrap_period"]
            row = _groceries(seed_user, period, account=visa)
            _recorded(seed_user, row, "50.00", "Shell")
            _recorded(seed_user, row, "30.00", "Kroger", account=amex)

            assert (
                "$80.00 / $800.00 -- $720.00 remaining -- 2 entries -- "
                "includes $30.00 on CC"
            ) in _cell(auth_client, row)
            page = _list(auth_client, row)
            assert _CARD_MARK in _line(page, "Kroger")
            assert _CARD_MARK not in _line(page, "Shell")
