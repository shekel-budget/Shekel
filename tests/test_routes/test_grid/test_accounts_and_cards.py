"""Grid route tests: the grid reading checking and its cards, a row drawn from either side,
and the accounts Add Transaction offers.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.grid_view_service import leg_dom_id
from app import ref_cache
from app.enums import TxnTypeEnum
from app.services.balance_at import BalanceContext

from tests._grid_reads import by_id, cell_id, grid_page, phone_id, table_read
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    create_savings_account,
    create_transfer,
    one_off_row_of,
    leftover_answer_for,
)
from tests.figures.page import parsed
from tests.test_routes._add_window import AddWindow
from tests.test_routes._grid_rows import row_figures


def _card_example(seed_user, periods):
    """Build ruling R-CC23's worked example on a FUTURE paycheck; return its parts."""
    user_id = seed_user["user"].id
    scenario_id = seed_user["scenario"].id
    checking = seed_user["account"]
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Rewards Card",
        anchor_balance=Decimal("-500.00"),
    )
    paycheck = periods[6]
    assert paycheck.start_date > BalanceContext.build(user_id).as_of + timedelta(days=1)
    expense = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
    phone = one_off_row_of(
        paycheck, name="Phone on the card", amount=Decimal("45.00"),
        user_id=user_id, account_id=card.id, scenario_id=scenario_id,
        transaction_type_id=expense,
    )
    one_off_row_of(
        paycheck, name="Grocery", amount=Decimal("500.00"),
        user_id=user_id, account_id=checking.id, scenario_id=scenario_id,
        transaction_type_id=expense,
    )
    create_transfer(
        seed_user, checking, card, paycheck,
        amount=Decimal("165.00"), name="Card payment",
    )
    db.session.commit()
    # Ids, not rows: the request below closes the session, and a detached
    # row cannot answer ``.id`` afterwards.
    return checking.id, card.id, paycheck, phone.id


class TestTheGridReadsCheckingAndItsCards:
    """Plan step credit_card:CC-4-1's rows, and task#2932's totals.

    Developer ruling ``credit_card:R-CC16``: a plan item's ``account_id`` is
    the account its money is expected to move through, so the phone bill that
    is always paid by card is a row ON the card and the grid draws checking's
    and its cards' rows as ONE paycheck.  Ruling ``credit_card:R-CC23``: a
    transfer between two members shows once, from the balance line's side.
    Developer ruling#2926 (task#2932): the grid's Total Income,
    Total Expenses and Net Cash Flow are the BALANCE account's own -- what
    leaves it and what comes in -- so "On other accounts" is gone.

    The tests drive the live routes over R-CC23's worked example -- phone
    ``$45`` on the card, grocery ``$500`` on checking, a ``$165`` card payment
    in the same paycheck -- and read the figures the seam's test
    hand-computed (from checking's side ``Total Expenses $665``; from the
    card's side ``Total Income $165`` and ``Total Expenses $45``).  CC-4-1's
    subtotals summed both accounts (``$710`` with ``$45`` on other accounts).
    """

    _ROW = "On other accounts"

    @staticmethod
    def _tfoot(html):
        """Return the sticky footer's HTML, closing tag included."""
        end = html.index("</tfoot>") + len("</tfoot>")
        return html[html.index("<tfoot"):end]

    @staticmethod
    def _rows_of(tfoot):
        """Return the footer's rows, without its own tag: the read's says where it goes."""
        return tfoot[tfoot.index("<tr"):]

    @staticmethod
    def _figures(html, label):
        """Return every money figure in the ``<tr>`` labelled *label*
        (:func:`~tests.test_routes._grid_rows.row_figures`).
        """
        return row_figures(html, label)

    def test_the_page_shows_the_cards_row_and_the_balance_accounts_own_subtotals(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The phone bill renders as a grid row; the subtotals are checking's alone.

        ``periods=1&offset=2`` renders ONE column, the fixture paycheck
        (period 6: today sits in period 4, so an offset of two from the
        current column reaches it), and every figure below is read off its
        own labelled row.
        """
        with app.app_context():
            checking, card, paycheck, phone = _card_example(seed_user, seed_periods_today)
            del checking, card
            phone_cell = cell_id(db.session.get(Transaction, phone))
            response = auth_client.get("/grid?periods=1&offset=2")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        # The window's one column is the fixture paycheck.
        assert paycheck.start_date.strftime("%-m/%-d") in html
        # The card's row is on the paycheck grid.
        assert f'id="{phone_cell}"' in html
        assert "Phone on the card" in html
        # What leaves checking: the $500 grocery and the $165 payment; the
        # card's $45 phone bill is drawn and counted on the card alone.
        assert self._figures(html, "Total Income") == ["$0"]
        assert self._figures(html, "Total Expenses") == ["$665"]
        assert self._figures(html, "Net Cash Flow") == ["-$665"]
        footer = self._tfoot(html)
        assert self._ROW not in footer
        # Checking's balance line moves by its own net: -665 off the seeded
        # $1,000.00 opening.
        assert self._figures(footer, "Projected End Balance") == ["$335"]

    def test_the_self_refresh_partials_agree_with_the_page(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The table's read after a change draws the SAME rows (step#7148)."""
        with app.app_context():
            _card_example(seed_user, seed_periods_today)
            page = grid_page(auth_client, "?periods=1&offset=2")
            read = table_read(auth_client, "?periods=1&offset=2")

        assert self._ROW not in read
        assert self._figures(read, "Total Expenses") == ["$665"]
        # The page's footer and the read's are the same rendered rows.
        assert self._rows_of(self._tfoot(page)) == self._rows_of(self._tfoot(read))

    def test_the_mobile_summary_partial_reads_the_net_of_checking(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """``/grid/phone`` reads checking's own net for its one period."""
        with app.app_context():
            checking, card, paycheck, phone = _card_example(seed_user, seed_periods_today)
            del checking, card, phone
            period_id = paycheck.id
            response = auth_client.get(
                f"/grid/phone?period_id={period_id}",
            )
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        # The mobile bars are ``<div>``s, not ``<tr>``s: read each labelled
        # bar to its closing ``</div>`` the way ``_figures`` reads a row.
        def bar_figures(label):
            start = html.index(label)
            return re.findall(r"-?\$[\d,]+", html[start:html.index("</div>", start)])
        assert bar_figures("Net Cash Flow") == ["-$665"]
        assert self._ROW not in html

    def test_an_override_naming_the_card_moves_the_balance_line_and_the_totals(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """``?account_id=<card>``: the card's balance, header and totals; the same rows.

        From the card's side the totals are the card's own: the payment in,
        Total Income ``$165``, and the phone bill out, Total Expenses ``$45``;
        checking's grocery is drawn and counted nowhere here.
        """
        with app.app_context():
            checking, card, paycheck, phone = _card_example(seed_user, seed_periods_today)
            phone_cell = cell_id(db.session.get(Transaction, phone))
            del checking, paycheck
            response = auth_client.get(f"/grid?periods=1&offset=2&account_id={card}")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "Rewards Card balance" in html
        assert f'id="{phone_cell}"' in html
        assert "Grocery" in html
        assert self._figures(html, "Total Income") == ["$165"]
        assert self._figures(html, "Total Expenses") == ["$45"]
        assert self._figures(html, "Net Cash Flow") == ["$120"]
        footer = self._tfoot(html)
        assert self._ROW not in footer
        # The card's line: -500 opening, then -45 + 165 = +120 -> -$380.
        assert self._figures(footer, "Projected End Balance") == ["-$380"]

    def test_an_override_outside_the_set_is_the_single_account_grid_as_before(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """``?account_id=<savings>``: no card row, no "On other accounts"."""
        with app.app_context():
            checking, card, paycheck, phone = _card_example(seed_user, seed_periods_today)
            del checking, card, paycheck
            phone_cell = cell_id(db.session.get(Transaction, phone))
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("5000.00"),
            )
            db.session.commit()
            savings_id = savings.id
            response = auth_client.get(f"/grid?periods=1&offset=2&account_id={savings_id}")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert 'aria-label="Savings: your bank should show $5,000.00 today.' in html
        assert phone_cell not in html
        assert "Grocery" not in html
        assert self._ROW not in self._tfoot(html)

    def test_an_owner_with_no_card_sees_no_row_and_the_same_subtotals(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The pre-card grid: one member, no such row, checking's own figures."""
        with app.app_context():
            paycheck = seed_periods_today[6]
            one_off_row_of(
                paycheck, name="Grocery", amount=Decimal("500.00"),
                user_id=seed_user["user"].id, account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            )
            db.session.commit()
            response = auth_client.get("/grid?periods=1&offset=2")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert self._ROW not in html
        assert "bi-wallet2" not in self._tfoot(html)
        assert self._figures(html, "Total Expenses") == ["$500"]


class TestTheCardsRowsSeenFromEachSide:
    """Checking and its card as one paycheck, drawn from either member's balance line.

    The grid reads checking and its cards as one paycheck (CC-4-1), so the
    phone bill that lives on the card is a row on checking's grid, and a
    transfer between two members shows once, from the balance line's side
    (ruling R-CC23).  The transfer cell is the one fragment drawn AGAINST the
    balance line, for its direction arrow, so it is what shows which line a
    fragment resolved off the page's address.

    Until step#6210 a row on another account carried a badge naming it, and
    these cases read the line off that; ruling#6211 took the badge off.
    """

    _INCOMING = "bi-arrow-down-left"
    _OUTGOING = "bi-arrow-up-right"

    @staticmethod
    def _world(seed_user, periods):
        """CC-4-1's worked example, plus the ids of every row it planted.

        Returns ``(card_id, transfer_id, rows)`` where ``rows`` maps
        ``"phone"`` / ``"grocery"`` to the two one-offs' transaction ids,
        ``"phone_cell"`` / ``"grocery_cell"`` to their cells' ids, ``"phone_row"`` to
        the phone bill's on a phone, and
        ``"checking_leg"`` / ``"card_leg"`` to those of the payment's two LEGS
        (plan step balance:X-bi-6-1: the grid draws a transfer's leg off its
        parent, so the leg's cell is keyed by the transfer and the account).
        Ids, not rows: the request that follows closes the session.
        """
        checking, card, paycheck, phone = (
            _card_example(seed_user, periods)
        )
        payment = (
            db.session.query(Transfer)
            .filter_by(pay_period_id=paycheck.id, is_deleted=False).one()
        )
        grocery = (
            db.session.query(Transaction)
            .filter_by(pay_period_id=paycheck.id, name="Grocery").one().id
        )
        return card, payment.id, {
            "phone": phone, "grocery": grocery,
            "phone_cell": cell_id(db.session.get(Transaction, phone)),
            "phone_row": phone_id(db.session.get(Transaction, phone)),
            "grocery_cell": cell_id(db.session.get(Transaction, grocery)),
            "checking_leg": leg_dom_id(payment.id, checking, paycheck.id),
            "card_leg": leg_dom_id(payment.id, card, paycheck.id),
        }

    def test_both_rows_are_drawn_from_either_side_and_the_payment_from_the_lines_own(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Phone and Grocery on both grids; the payment is each line's own leg, never the far.

        Seen from checking the payment is checking's leg; seen from the card,
        the card's.
        """
        with app.app_context():
            card, _, rows = self._world(seed_user, seed_periods_today)
            from_checking = auth_client.get("/grid?periods=1&offset=2")
            from_card = auth_client.get(f"/grid?periods=1&offset=2&account_id={card}")
        for response, near, far in (
            (from_checking, "checking_leg", "card_leg"),
            (from_card, "card_leg", "checking_leg"),
        ):
            html = response.get_data(as_text=True)
            assert response.status_code == 200
            assert f'id="{rows["phone_cell"]}"' in html
            assert f'id="{rows["grocery_cell"]}"' in html
            assert f'id="{rows[near]}"' in html
            assert f'id="{rows[far]}"' not in html

    def test_the_transfer_cell_reads_the_pages_own_side_off_the_current_url(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """On the card's balance line the payment's re-drawn cell is INCOMING.

        htmx sends the page's URL as ``HX-Current-URL`` with every request;
        the fragment resolves its balance line from that URL's ``account_id``
        through the SAME call the page makes.  Developer ruling 2026-09-18
        (CC-4-2's review, M1): one producer for page and fragment.

        The card LEG's re-drawn cell is the TRANSFER door's response since
        plan step balance:X-bi-6-1 (a leg has no transaction cell to GET):
        the Mark Paid its cell posts, carrying ``leg_account_id``, returns
        that leg's cell.
        """
        with app.app_context():
            card, xfer_id, _ = self._world(seed_user, seed_periods_today)
            headers = {
                "HX-Request": "true",
                "HX-Current-URL":
                    f"http://localhost/grid?periods=1&offset=2&account_id={card}",
            }
            card_leg = auth_client.post(
                f"/transfers/instance/{xfer_id}/mark-done",
                data={"leg_account_id": str(card)}, headers=headers,
            )
            arrow = auth_client.get(f"/transfers/cell/{xfer_id}", headers=headers)
        assert card_leg.status_code == 200, card_leg.get_data(as_text=True)
        assert f'data-leg-account-id="{card}"' in card_leg.get_data(as_text=True)
        assert arrow.status_code == 200
        assert self._INCOMING in arrow.get_data(as_text=True)
        assert self._OUTGOING not in arrow.get_data(as_text=True)

    def test_a_current_url_naming_a_refused_or_absent_account_is_the_primary(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The page's own fall-through: a loan, junk, no ``account_id``, a bad URL: checking.

        From checking the payment is OUTGOING.  A loan on the line would draw
        no arrow at all, being at neither end of it.
        """
        with app.app_context():
            _, xfer_id, _ = self._world(seed_user, seed_periods_today)
            loan = create_loan_account(seed_user, db.session).id
            db.session.commit()
            answers = [
                auth_client.get(
                    f"/transfers/cell/{xfer_id}", headers={"HX-Current-URL": url},
                )
                for url in (
                    f"http://localhost/grid?account_id={loan}",
                    "http://localhost/grid?account_id=junk",
                    "http://localhost/grid?periods=6",
                    "http://localhost/dashboard",
                    # A URL urlsplit refuses: the render must not 500 after
                    # the commit it follows.
                    "http://[",
                )
            ]
        for answer in answers:
            assert answer.status_code == 200
            assert self._OUTGOING in answer.get_data(as_text=True)
            assert self._INCOMING not in answer.get_data(as_text=True)

    def test_a_mark_paid_answers_the_card_rows_own_phone_card(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Paid on a phone's row of the card: that one row, refused or settled.

        Posts what the row's button emits (``render``, ``card_prefix``): the
        same row under a banner on a refused figure (the designed 422), the
        settled one on success.
        """
        with app.app_context():
            _, _, rows = self._world(seed_user, seed_periods_today)
            form = {"render": "mobile_card", "card_prefix": "tp"}
            # A figure the schema refuses: the designed 422 re-renders THIS card
            # with the per-field message in its banner and settles nothing.
            refused = auth_client.post(
                f"/transactions/{rows['phone']}/mark-done",
                data={**form, "settled_amount": "not money"},
            )
            settled = auth_client.post(f"/transactions/{rows['phone']}/mark-done", data=form)
        banner = refused.get_data(as_text=True)
        assert refused.status_code == 422, banner
        assert 'role="alert"' in banner
        assert f'id="{rows["phone_row"]}"' in banner
        body = settled.get_data(as_text=True)
        assert settled.status_code == 200, body
        assert f'id="{rows["phone_row"]}"' in body

    def test_the_companion_sees_the_owners_row_on_the_card(
        self, app, seed_user, seed_periods_today, companion_client,
    ):
        """The companion reads the owner's plan across every account, and no account is named."""
        with app.app_context():
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            paycheck = seed_periods_today[6]
            one_off_row_of(
                paycheck, name="Phone on the card", amount=Decimal("45.00"),
                user_id=seed_user["user"].id, account_id=card.id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                companion_visible=True,
            )
            db.session.commit()
            period_id = paycheck.id
            response = companion_client.get(f"/companion/period/{period_id}")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "Phone on the card" in html
        assert "Rewards Card" not in html


class TestTheWindowOffersTheSet:
    """Plan step credit_card:CC-4-2: the account picker of a new row in Add Transaction.

    Ruling ``credit_card:R-CC16``: "the create popover takes an account
    (default: the balance line's)".  The window draws a
    ``<select name="account_id">`` over the set's members -- checking and its
    cards -- with the balance line's selected, and a hidden input when the set
    is one account.  The create door gains no refusal: a foreign account was 404
    and a loan 422 before that step and still are.
    """

    @staticmethod
    def _control(client, **opened_on):
        """A new row's account: the one it holds, and each it offers, none where it is hidden."""
        window = AddWindow(client, **opened_on).new_row("Phone")
        (held,) = [value for name, value in window.sends() if name == "account_id"]
        picker = dict(by_id(parsed(window.html))).get("add_txn_account")
        return int(held), None if picker is None else [
            (int(choice.attributes["value"]), choice.text()) for choice in picker.children
        ]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_it_offers_the_set_with_the_balance_line_selected(self, auth_client, seed_user):
        """Opened from checking's grid: both members, checking selected; from the card's, it is."""
        checking = seed_user["account"]
        assert self._control(auth_client, grid_account_id=checking.id) == (checking.id, None)
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Rewards Card",
            anchor_balance=Decimal("-500.00"),
        )
        db.session.commit()
        both = [(checking.id, checking.name), (card.id, "Rewards Card")]

        assert self._control(auth_client, grid_account_id=checking.id) == (checking.id, both)
        assert self._control(auth_client, grid_account_id=card.id) == (card.id, both)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_savings_page_is_its_own_set_of_one_even_beside_a_card(
        self, auth_client, seed_user,
    ):
        """An account outside the set heads a set of one: no picker."""
        create_account_of_type(
            seed_user, db.session, "Credit Card", "Rewards Card",
            anchor_balance=Decimal("-500.00"),
        )
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("5000.00"),
        )
        db.session.commit()

        assert self._control(auth_client, grid_account_id=savings.id) == (savings.id, None)

    def test_it_opens_on_no_account_but_the_one_named(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A loan on the URL is not found, and the door refuses a new row on one with a 422.

        Developer ruling 2026-09-18 (CC-4-2's review, L1): a WRITE form never
        re-targets silently.  A first draft fell through to the primary's set the
        way the grid page does for the same crafted URL.  A page left open while
        its account was archived in another tab asks the same.
        """
        loan = create_loan_account(seed_user, db.session)
        db.session.commit()

        assert auth_client.get(
            "/transactions/add", query_string={"grid_account_id": loan.id},
        ).status_code == 404
        refused = auth_client.post("/transactions", data={
            "name": "Phone",
            "account_id": loan.id,
            "category_id": seed_user["categories"]["Groceries"].id,
            "pay_period_id": seed_periods_today[6].id,
            "scenario_id": seed_user["scenario"].id,
            "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            "leftover_answer_id": leftover_answer_for(),
            "estimated_amount": "45.00",
        })
        assert refused.status_code == 422, refused.get_data(as_text=True)

    def test_creating_on_the_card_lands_the_row_there(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The member picked is the row's account, and checking is where none is."""
        paycheck = seed_periods_today[6].id
        checking = seed_user["account"]
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Rewards Card",
            anchor_balance=Decimal("-500.00"),
        )
        db.session.commit()
        of_a_new_row = {
            "estimated_amount": "45.00", "pay_period_id": paycheck,
            "category_id": seed_user["categories"]["Groceries"].id,
            "leftover_answer_id": leftover_answer_for(),
        }

        for name, picked in (("Phone", {"account_id": card.id}), ("Lamp", {})):
            saved = AddWindow(auth_client).new_row(name).add(**of_a_new_row, **picked)
            assert saved.status_code == 201, saved.get_data(as_text=True)

        assert {
            row.name: row.account_id
            for row in db.session.query(Transaction).filter_by(pay_period_id=paycheck)
        } == {"Phone": card.id, "Lamp": checking.id}
