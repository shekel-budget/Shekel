"""Plan step ``credit_card:CC-5-2``, the GRID half: the picker and the name.

The purchase door took an account of its own in the first half of this step
(``tests/test_services/test_cc5_2_purchase_account_door.py``).  This module
grades the SURFACE that writes it and the surfaces that read it:

* the add-purchase form's **account picker** renders from the door's own
  tuple (:func:`app.services.movement_account.paid_from_accounts`,
  ruling#3227: the row's own account, then every cash account of the owner's,
  never a card other than the row's own) in the popup, and only when there is
  a choice (ruling **R-CC34**); and a phone's form, on every surface that draws
  a card, offers the same accounts and the owner's cards as one group of
  **"Paid with" buttons** (step#7082's Decision, ruling#7345);
* the entry list **names the account** a purchase moved through when it is
  not the row's own (ruling **R-CC15**);
* that name's account read costs **no query** for a movement on a member of
  the owner's set, measured, so the grid's row query gains no eager load.

Every surface test plants the same world: the owner's checking account, a
Savings account, one card, one checking envelope in today's paycheck.  The
card is planted so the picker's leaving it out is the rule's answer and not
the absence of a card; the card's own control is the CC tick
(``test_the_cc_tick_moves_a_recorded_purchase.py``).  A purchase on the card
is recorded by that tick here.
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.services import entry_service
from app.services.movement_account import (
    owner_accounts,
    paid_from_accounts,
    purchase_accounts,
    purchase_choices,
    purchase_row_accounts,
)
from app.utils.dates import display_today
from tests._events import Plan, event, events_of
from tests._test_helpers import (
    capture_sql_statements,
    create_account_of_type,
    generate_row_of,
    make_expense_template,
    typed,
)

_CHIP = 'class="flag-chip'
_PICKER = '<select name="account_id" aria-label="Paid from"'


def _card(seed_user, name="Rewards Card"):
    """A credit card that owes ``$500.00``."""
    return create_account_of_type(
        seed_user, db.session, "Credit Card", name,
        anchor_balance=Decimal("-500.00"),
    )


def _savings(seed_user, name="Rainy Day"):
    """An active Savings account of the owner's: cash, so "Paid from" lists it."""
    return create_account_of_type(seed_user, db.session, "Savings", name)


def _envelope(
    seed_user, period, *, name="Groceries", companion_visible=False, account=None,
):
    """A ``$500`` Groceries envelope in *period*, on checking unless told."""
    template = make_expense_template(
        db.session, seed_user, amount="500.00", name=name,
        category_key="Groceries", is_envelope=True,
        companion_visible=companion_visible,
        **({} if account is None else {"account": account}),
    )
    row = generate_row_of(template, period)
    db.session.commit()
    return row


class _Scene(NamedTuple):
    """The ids of an envelope and the three accounts its owner may pay from."""

    checking: int
    card: int
    savings: int
    row: int


def _checking_a_card_and_savings(seed_user, period, *, on_savings=False):
    """An envelope in *period* whose owner has checking, a Rewards Card and Rainy Day.

    Returns ids, since its callers read them outside the app context these are made in.
    """
    card, savings = _card(seed_user), _savings(seed_user)
    row = _envelope(seed_user, period, account=savings if on_savings else None)
    return _Scene(seed_user["account"].id, card.id, savings.id, row.id)


def _swipe(
    row, user_id, account_id=None, amount="60.00", description="Kroger", *,
    card=None,
):
    """Record a purchase through the door, dated today so it sits in its paycheck.

    "Paid from" *account_id*, or the row's account; given *card*, ticked CC
    with *card* picked, which is how a purchase goes on a card.
    """
    recorded = entry_service.create_entry(
        row.id, user_id,
        entry_service.EntryDetails(
            figure=typed(Decimal(amount)), description=description,
            purchased_on=display_today(), account_id=account_id,
            on_card=card is not None,
            card_account_id=None if card is None else card.id,
        ),
    )
    return event(recorded.side.id)


def _inline_list(html, txn_id, prefix="tp"):
    """The inline entries partial of one mobile card, through its add form."""
    start = html.index(f'id="entry-list-{prefix}-{txn_id}"')
    return html[start:html.index("</form>", start) + len("</form>")]


def _card_header(html, txn_id, prefix="tp"):
    """The mobile card's header, before its expansion (and its entry list)."""
    start = html.index(f'id="card-{prefix}-{txn_id}"')
    return html[start:html.index("mobile-card-expansion", start)]


def _display_row(html, txn_id, entry_id):
    """One purchase's display row: from its ``<div`` to its own edit control."""
    edit = f"/transactions/{txn_id}/entries?editing={entry_id}"
    end = html.index(edit)
    start = html.rindex('<div class="d-flex justify-content-between align-items-center', 0, end)
    return html[start:end]


def _picker(block):
    """The picker's ``<select>`` element in *block*, or ``None``."""
    match = re.search(r"<select name=\"account_id\".*?</select>", block, re.S)
    return None if match is None else match.group(0)


def _buttons(block):
    """``[(account id, picked, label), ...]`` of a phone form's "Paid with", in order.

    Those behind the form's link are among them, last.
    """
    return [
        (int(value), bool(picked), label.strip())
        for value, picked, label in re.findall(
            r'<input type="radio" class="btn-check" autocomplete="off" name="account_id" '
            r'value="(\d+)"\s+id="[^"]*"( checked)?>\s*<label [^>]*><i [^>]*></i>([^<]*)</label>',
            block,
        )
    ]


def _options(select):
    """``[(value, selected, label), ...]`` of one ``<select>``, in order."""
    return [
        (int(value), bool(selected), label)
        for value, selected, label in re.findall(
            r'<option value="(\d+)"( selected)?>([^<]*)</option>', select,
        )
    ]


class TestPaidFromAccountsIsTheDoorsOwnTuple:
    """``movement_account.paid_from_accounts``: one spelling, the door's and the picker's."""

    def test_the_rows_own_account_first_then_every_cash_account_never_a_card(
        self, app, seed_user, seed_periods_today,
    ):
        """Checking row: (Checking, Rainy Day).  Card row: (Rewards Card, Checking, Rainy Day).

        ruling#3227: the row's own account, then every active account of
        the owner's that holds cash, in account order; never a card other
        than the row's own, which is Credit's and the CC tick's
        (``OwnerAccounts.cards``).
        """
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            savings = _savings(seed_user)
            on_checking = _envelope(seed_user, seed_periods_today[4])
            on_card = _envelope(seed_user, seed_periods_today[4], account=card)
            owner = owner_accounts(seed_user["user"].id)
            assert [a.id for a in owner.cash] == [checking.id, savings.id]
            assert [a.id for a in owner.cards] == [card.id]

            assert [a.id for a in paid_from_accounts(on_checking, owner)] == [
                checking.id, savings.id,
            ]
            assert [a.id for a in paid_from_accounts(on_card, owner)] == [
                card.id, checking.id, savings.id,
            ]

    def test_only_an_active_account_that_holds_cash_or_is_a_card_is_offered(self, seed_user):
        """An archived one, a loan and a 401(k) are held, to name a purchase by, and never
        offered.
        """
        checking = seed_user["account"]
        kinds = {
            name: create_account_of_type(seed_user, db.session, kind, name)
            for name, kind in (
                ("Rainy Day", "Savings"), ("Old Savings", "Savings"),
                ("Visa", "Credit Card"), ("Old Visa", "Credit Card"),
                ("House", "Mortgage"), ("Retirement", "401(k)"),
            )
        }
        for name in ("Old Savings", "Old Visa"):
            kinds[name].is_active = False
        db.session.commit()

        owner = owner_accounts(seed_user["user"].id)

        assert {account.name for account in owner.cash} == {checking.name, "Rainy Day"}
        assert [account.name for account in owner.cards] == ["Visa"]
        assert {account.name for account in owner.by_id.values()} == {checking.name, *kinds}
        assert all(account.id == key for key, account in owner.by_id.items())

    def test_a_row_on_savings_offers_its_own_account_then_the_other_cash(
        self, app, seed_user, seed_periods_today,
    ):
        """A Savings envelope: (Rainy Day, Checking) -- what the door admits.

        The row's own account is always admitted (first, the default), and so
        is every other cash account, so a hotel deposit paid from checking
        against a savings envelope can say so.  The card is not offered.  The
        DOOR test grades the same tuple's refusals
        (``test_cc5_2_purchase_account_door.py``).
        """
        with app.app_context():
            checking = seed_user["account"]
            _card(seed_user)
            savings = _savings(seed_user)
            row = _envelope(seed_user, seed_periods_today[4], account=savings)

            assert [
                a.id for a in paid_from_accounts(row, owner_accounts(seed_user["user"].id))
            ] == [savings.id, checking.id]

    def test_no_other_cash_account_means_the_rows_own_account_alone(
        self, app, seed_user, seed_periods_today,
    ):
        """Checking and a card: the one choice is the row's, so no picker is drawn (R-CC34)."""
        with app.app_context():
            _card(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            assert [
                a.id for a in paid_from_accounts(row, owner_accounts(seed_user["user"].id))
            ] == [row.account_id]

    def test_the_doors_read_the_pickers_function(self, app):
        """Source gate for rule 14: every writer asks its act's gate, which reads its picker's
        tuple.

        The door's membership test and the picker's tuple would AGREE if
        spelled twice, which is exactly why no behavioural test can tell one
        function from two spellings -- so the census is of the source.  **The
        spelling moved at plan step ``credit_card:CC-5-3``** (the census
        followed the leaf): the ONE gate is
        ``movement_account.admitted_movement_account_id``, which reads the
        tuple exactly once, and every writer of a movement onto another
        account -- the purchase door, the settle verb's tender and the settled
        row's "Paid from" correction -- calls it and spells nothing of its
        own.  Delete the call from any of the three, or re-spell the predicate
        in one, and this fails while every write still lands.  The developer
        confirmed this re-expression on 2026-09-21 (rule 5): "The census
        follows the leaf: one shared gate, both doors graded, no door spells
        the rule itself."

        **It followed the leaf again at task#2930**: the purchase
        door's call moved to ``entry_service/_details.py`` with the purchase's
        content.  **And at task#3232** the tuple became
        ``paid_from_accounts`` over the owner's ``owner_accounts``
        (ruling#3227), which the two pickers read too: the popover's
        (``routes/transactions/forms.py``) and the purchase forms'
        (``movement_account.purchase_choices``).  So the count is of the GATE
        FUNCTION's own body, the one place the predicate is asked.

        **And at task#6501** (ruling#6496) the list became the ACT's: a payment
        already recorded may name a card and a purchase may not.  Two gates
        over one membership test (``_admitted``), each handed the tuple its
        own picker draws.

        **And at step#7082**, whose Decision gives a phone's form one group of
        buttons for the cash and the cards, the purchase's list became
        ``purchase_accounts``.  Since step#5116 it and a bank statement's side of
        the rule are worked out from one function; that it is the two tuples the
        forms draw is asked by the case below.
        """
        services = Path(app.root_path) / "services"
        module = (services / "movement_account.py").read_text(encoding="utf-8")
        tree = ast.parse(module)
        bodies = {
            node.name: ast.get_source_segment(module, node) for node in tree.body
            if isinstance(node, ast.FunctionDef)
        }
        assert bodies["_admitted"].count(
            "listed(txn, owner_accounts(txn.user_id))",
        ) == 1
        assert "_admitted(txn, account_id, purchase_accounts," in (
            bodies["admitted_purchase_account_id"]
        )
        for side in ("purchase_accounts", "purchase_row_accounts"):
            assert "_purchase_accounts_of(" in bodies[side], side
        assert "_admitted(txn, account_id, payment_accounts," in (
            bodies["admitted_payment_account_id"]
        )
        assert "paid_from_accounts(txn, owner)" in bodies["purchase_choices"]
        assert "credit_cards(txn, owner)" in bodies["purchase_choices"]
        forms = (
            Path(app.root_path) / "routes/transactions/forms.py"
        ).read_text(encoding="utf-8")
        assert "movement_account.payment_accounts(txn, owner)" in forms
        writers = {
            "entry_service/_details.py": "admitted_purchase_account_id(",
            "transaction_service/_settle.py": "admitted_payment_account_id(",
            "transaction_service/_door.py": "admitted_payment_account_id(",
        }
        for door, gate in writers.items():
            source = (services / door).read_text(encoding="utf-8")
            assert gate in source, door
        # The purchase door's own module still writes the movement's account
        # (the review of task#2930, L4), so it is held to spelling none of
        # the rule beside the three that call the gate.
        for door in (*writers, "entry_service/_doors.py"):
            source = (services / door).read_text(encoding="utf-8")
            assert "paid_from_accounts(" not in source, door
            assert "payment_accounts(" not in source, door
            assert "is_liquid" not in source, door

    def test_the_door_admits_exactly_the_tuple(
        self, app, seed_user, seed_periods_today,
    ):
        """Every member of the tuple is writable, and the forms draw no other account.

        The parity is graded by WRITING through the door with each account the
        tuple names, on a row on Savings with Checking, an HYSA and a card
        beside it, so "the row's own", "the other cash" and "the cards" are four
        accounts.  The forms draw them as two lists, "Paid from" and the CC tick's.
        """
        with app.app_context():
            _card(seed_user)
            savings = _savings(seed_user)
            create_account_of_type(seed_user, db.session, "HYSA", "High Yield")
            row = _envelope(seed_user, seed_periods_today[4], account=savings)
            owner = owner_accounts(seed_user["user"].id)
            offered = purchase_accounts(row, owner)
            assert len(offered) == 4
            drawn = purchase_choices(row, owner)
            assert offered == (*drawn.accounts, *drawn.cards)
            for account in offered:
                written = _swipe(row, seed_user["user"].id, account_id=account.id)
                assert written.side.account_id == account.id
            db.session.commit()
            assert sorted(
                one.side.account_id for one in events_of(row)
            ) == sorted(a.id for a in offered)


    def test_the_two_sides_of_the_rule_agree(self, app, seed_user, seed_periods_today):
        """Which rows an account's purchases may go under is this tuple read backwards.

        Every account against a row on every account (step#5116): Checking, two cards,
        Savings and a 401(k), which only its own rows take.  A bank statement asks from the
        account and the forms from the row.
        """
        with app.app_context():
            accounts = [
                seed_user["account"], _card(seed_user), _card(seed_user, "Second Card"),
                _savings(seed_user),
                create_account_of_type(seed_user, db.session, "401(k)", "Work Plan"),
            ]
            rows = [
                _envelope(
                    seed_user, seed_periods_today[4], name=f"On {account.name}",
                    account=account,
                )
                for account in accounts
            ]
            owner = owner_accounts(seed_user["user"].id)

            from_the_row = {
                (paid_from.id, row.account_id)
                for row in rows for paid_from in purchase_accounts(row, owner)
            }
            from_the_account = {
                (account.id, holds.id)
                for account in accounts for holds in purchase_row_accounts(account, owner)
            }
            assert from_the_account == from_the_row
            # Four accounts that may pay for a row on any of the five, and the 401(k) its own.
            assert len(from_the_row) == 4 * 5 + 1


class TestThePickerRendersOnEverySurface:
    """The popup's ``<select name="account_id">``, and a phone card's buttons."""

    def test_the_grids_phone_form_offers_checking_the_card_and_the_other_cash(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Checking picked, the one card as "Credit card", then Rainy Day behind the link.

        The select listed Checking and Rainy Day beside a CC tick until step#7082.
        """
        with app.app_context():
            ids = _checking_a_card_and_savings(seed_user, seed_periods_today[4])
            response = auth_client.get("/grid?periods=1&offset=0")
        assert response.status_code == 200
        form = _inline_list(response.get_data(as_text=True), ids.row)
        assert _picker(form) is None and 'name="is_credit"' not in form
        shown, behind_the_link = form.split('<div class="collapse"')
        assert _buttons(shown) == [
            (ids.checking, True, "Checking"), (ids.card, False, "Credit card"),
        ]
        assert _buttons(behind_the_link) == [(ids.savings, False, "Rainy Day")]

    def test_the_popups_form_offers_the_cash_with_the_rows_account_selected(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Checking selected, then Rainy Day; the Rewards Card is the CC tick's, not offered."""
        with app.app_context():
            checking = seed_user["account"]
            _card(seed_user)
            savings = _savings(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            ids = (checking.id, savings.id, row.id)
            popup = auth_client.get(f"/transactions/{ids[2]}/entries")
        checking_id, savings_id, _ = ids
        body = popup.get_data(as_text=True)
        assert _options(_picker(body)) == [
            (checking_id, True, "Checking"),
            (savings_id, False, "Rainy Day"),
        ]
        assert 'name="is_credit"' in body and not _buttons(body)

    def test_without_another_cash_account_the_form_carries_no_account_control(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Ruling R-CC34: one choice, no control -- the door's ``None`` arm files it.

        The popup, with checking and a card: the card is not "Paid from"'s
        (ruling#3227), so the one choice is checking.  A phone's form, whose
        "Paid with" names the card too (step#7082), with checking alone.
        """
        with app.app_context():
            row = _envelope(seed_user, seed_periods_today[4])
            row_id = row.id
            page = auth_client.get("/grid?periods=1&offset=0")
            _card(seed_user)
            db.session.commit()
            refresh = auth_client.get(f"/transactions/{row_id}/entries")
        assert page.status_code == 200 and refresh.status_code == 200
        inline = _inline_list(page.get_data(as_text=True), row_id)
        assert 'hx-post="/transactions/' in inline and "/entries" in inline
        assert 'name="account_id"' not in inline
        assert 'name="account_id"' not in refresh.get_data(as_text=True)

    def test_the_htmx_refresh_carries_the_same_buttons_the_page_does(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """``GET /transactions/<id>/entries?host=tp`` -- what replaces a card's list."""
        with app.app_context():
            _card(seed_user)
            _savings(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            row_id = row.id
            page = auth_client.get("/grid?periods=1&offset=0")
            refresh = auth_client.get(f"/transactions/{row_id}/entries?host=tp")
        assert refresh.status_code == 200
        on_page = _buttons(_inline_list(page.get_data(as_text=True), row_id))
        assert len(on_page) == 3
        assert _buttons(refresh.get_data(as_text=True)) == on_page

    def test_the_companion_page_offers_the_owners_checking_and_card(
        self, app, seed_user, seed_periods_today, companion_client,
    ):
        """A companion records the OWNER's purchase (R-CC11), on the owner's accounts.

        The companion owns no account, so a form resolved for the requester
        would be empty and the control would vanish; it is resolved for the
        row's owner.  Rainy Day is the owner's alone to pick (step#7082, Josh's
        words of 2026-12-27: "She and I only pay from Checking or Credit Card").
        """
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            _savings(seed_user)
            row = _envelope(
                seed_user, seed_periods_today[4], companion_visible=True,
            )
            ids = (checking.id, card.id, row.id, seed_periods_today[4].id)
            response = companion_client.get(f"/companion/period/{ids[3]}")
        checking_id, card_id, row_id, _ = ids
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        form = _inline_list(html, row_id)
        assert _buttons(form) == [
            (checking_id, True, "Checking"), (card_id, False, "Credit card"),
        ]
        assert "Rainy Day" not in form
        # The card's header names no account (ruling#6211); its form does.
        assert _CHIP not in _card_header(html, row_id)

    def test_the_companions_refresh_carries_the_owners_picker_too(
        self, app, seed_user, seed_periods_today, companion_client,
    ):
        """``GET /transactions/<id>/entries`` as the companion: resolved for ``txn.user_id``.

        The refresh is what replaces the companion's list after every act
        they take; resolved for ``current_user`` it would find no account
        and hide the control the page had just drawn.
        """
        with app.app_context():
            checking = seed_user["account"]
            _card(seed_user)
            savings = _savings(seed_user)
            row = _envelope(
                seed_user, seed_periods_today[4], companion_visible=True,
            )
            ids = (checking.id, savings.id, row.id)
            response = companion_client.get(f"/transactions/{ids[2]}/entries")
        checking_id, savings_id, _ = ids
        assert response.status_code == 200
        select = _picker(response.get_data(as_text=True))
        assert select is not None
        assert _options(select) == [
            (checking_id, True, "Checking"),
            (savings_id, False, "Rainy Day"),
        ]

    def test_on_an_outside_overrides_grid_the_picker_is_still_the_owners(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """``?account_id=<savings>``: the view collapses to Savings; the form does not.

        The page shows Savings' rows behind Savings' balance line, and its
        ``cash_flow`` is the one-account view.  A Savings envelope's form
        still offers all three, its own picked, because what a purchase may name is
        read from the OWNER's accounts and the door admits exactly that --
        ``owner_accounts``, beside the view.  Rendered from the view instead,
        the control would vanish on this page and appear on the refresh.
        """
        with app.app_context():
            ids = _checking_a_card_and_savings(
                seed_user, seed_periods_today[4], on_savings=True,
            )
            response = auth_client.get(
                f"/grid?periods=1&offset=0&account_id={ids.savings}",
            )
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert _buttons(_inline_list(html, ids.row)) == [
            (ids.savings, True, "Rainy Day"),
            (ids.card, False, "Credit card"),
            (ids.checking, False, "Checking"),
        ]

    def test_the_mobile_card_fragment_carries_the_buttons(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A card-targeted refusal re-renders the still-projected card with its form.

        ``settled_amount=-1`` is refused at the schema tier (422) and the
        response is the card itself (``render=mobile_card``), add form
        included.
        """
        with app.app_context():
            ids = _checking_a_card_and_savings(seed_user, seed_periods_today[4])
            response = auth_client.post(
                f"/transactions/{ids.row}/mark-done",
                data={
                    "render": "mobile_card", "card_prefix": "tp",
                    "can_edit": "1", "settled_amount": "-1",
                },
            )
        assert response.status_code == 422
        body = response.get_data(as_text=True)
        assert f'id="card-tp-{ids.row}"' in body
        assert _buttons(_inline_list(body, ids.row)) == [
            (ids.checking, True, "Checking"),
            (ids.card, False, "Credit card"),
            (ids.savings, False, "Rainy Day"),
        ]

    def test_a_purchase_posted_through_the_picker_lands_on_savings_and_is_named(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Round trip: the form's control, the door, the list's name.

        The refreshed list names Rainy Day beside the purchase paid from it
        and nothing beside a purchase on the row's own account (ruling
        R-CC15).
        """
        with app.app_context():
            _card(seed_user)
            savings = _savings(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            ids = (savings.id, row.id)
            today = display_today().isoformat()
            swipe = auth_client.post(
                f"/transactions/{ids[1]}/entries",
                data={
                    "amount": "60.00", "description": "Kroger",
                    "purchased_on": today, "account_id": str(ids[0]),
                },
            )
            own = auth_client.post(
                f"/transactions/{ids[1]}/entries",
                data={
                    "amount": "15.00", "description": "Pharmacy",
                    "purchased_on": today,
                },
            )
        savings_id, row_id = ids
        assert swipe.status_code == 200 and own.status_code == 200
        with app.app_context():
            entries = {
                one.description: (one.ref, one.side.account_id)
                for one in events_of(Plan(row_id))
            }
        assert {d: a for d, (_, a) in entries.items()} == {
            "Kroger": savings_id, "Pharmacy": seed_user["account"].id,
        }
        html = own.get_data(as_text=True)
        # Each display row sliced by ITS OWN edit control: the two purchases
        # share a date, and ``entries`` orders by ``purchased_on`` alone, so
        # their order on the page is not one this test may lean on.
        kroger = _display_row(html, row_id, entries["Kroger"][0])
        assert kroger.count(_CHIP) == 1
        assert 'title="On Rainy Day">Rainy Day</span>' in kroger
        assert _CHIP not in _display_row(html, row_id, entries["Pharmacy"][0])


def _folded(text):
    """Return *text* with each expanded ``IN (...)`` bind list folded to one spelling.

    SQLAlchemy renders ``column.in_(ids)`` as ``IN (%(name_1)s::INTEGER,
    %(name_2)s::INTEGER, ...)`` -- one bind per id, each with the bind cast
    the psycopg 3 dialect writes (psycopg2's wrote none; plan step
    balance:X-dj) -- so the SAME statement over more ids has a longer text.
    Folded, two renders' statements compare as statements rather than as id
    counts (plan step credit_card:CC-5-4a-5b).  The cast is optional and
    must repeat on every bind of one list.
    """
    return re.sub(
        r"IN \(%\((\w+?)_\d+\)s((?:::[\w ]+(?:\([\d, ]+\))?)?)"
        r"(?:, %\(\1_\d+\)s\2)*\)",
        r"IN (%(\1_*)s\2)",
        text,
    )


class TestTheNamesAccountReadCostsNoQuery:
    """The eager-load measurement: a movement on a set member reads its account from the identity
    map.
    """

    @staticmethod
    def _statements_for_grid(auth_client, url="/grid?periods=1&offset=0"):
        """The SQL statements one read of the grid runs."""
        response, statements = capture_sql_statements(lambda: auth_client.get(url))
        assert response.status_code == 200
        return statements

    def test_a_card_swipe_adds_no_statement_to_the_grid_render(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Same render, with and without the swipe: the same statement count.

        ``TransactionEntry.account`` is a lazy many-to-one (its ``joined``
        load widened the fold's ``_movements_of`` at CC-5-1's review).  A
        lazy many-to-one checks the identity map first, and the card is
        already in it -- ``resolve_cash_flow_set`` and ``owner_accounts``
        loaded it for the page -- so the phone card's purchase list, which
        names the account (``entry.account.name``), costs nothing.  If it cost a
        query the count would rise by one here, and this is what decides
        that ``routes/grid/_items.py`` gains no ``selectinload`` on the
        movement's account.
        """
        with app.app_context():
            card = _card(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            _swipe(row, seed_user["user"].id, amount="15.00", description="Pharmacy")
            db.session.commit()
            before = self._statements_for_grid(auth_client)
            _swipe(row, seed_user["user"].id, card=card)
            db.session.commit()
            after = self._statements_for_grid(auth_client)
        assert len(after) == len(before), (
            f"{len(before)} statements without the swipe, {len(after)} with it"
        )

    def test_a_swipe_on_an_archived_card_adds_no_statement_either(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An account no box offers is in the page's one read of the owner's accounts too.

        A card archived after its swipes leaves the set, and until step#6232 the
        page then read it for itself, one statement more than the render without
        the swipes.  ``owner_accounts`` holds every account of the owner's now, so
        two swipes, in two envelopes, add none.

        **Both renders see the SAME archived card**: archiving changes the
        set and with it the page's own statement count (53 to 48 on the
        first cut of this test, which compared a live card to an archived
        one and read the lazy load as a saving), so the card is archived
        before EACH render and un-archived only to record the swipes, which
        the door refuses on an archived account.
        """
        with app.app_context():
            card = _card(seed_user)
            row = _envelope(seed_user, seed_periods_today[4])
            other = _envelope(seed_user, seed_periods_today[4], name="Dining")
            for each in (row, other):
                _swipe(each, seed_user["user"].id, amount="15.00", description="Pharmacy")
            db.session.commit()
            card_id = card.id
            assert auth_client.post(f"/accounts/{card_id}/archive").status_code == 302
            assert db.session.get(Account, card_id).is_active is False
            before = self._statements_for_grid(auth_client)

            assert auth_client.post(f"/accounts/{card_id}/unarchive").status_code == 302
            _swipe(row, seed_user["user"].id, card=card)
            _swipe(
                other, seed_user["user"].id, card=card,
                amount="20.00", description="Gas",
            )
            db.session.commit()
            assert auth_client.post(f"/accounts/{card_id}/archive").status_code == 302
            assert db.session.get(Account, card_id).is_active is False
            after = self._statements_for_grid(auth_client)
        # Told by the STATEMENTS, not the count alone (the review of the leaf that
        # wrote this): one added and one gone would leave the count as it was.
        #
        # An expanded ``IN (...)`` bind list is FOLDED before the texts are
        # compared (plan step credit_card:CC-5-4a-5b, ruling R-CC133 under
        # rule 5, "Fold id lists"): the purchase list's one read of which
        # purchases a match names binds every purchase id on the page, so its
        # text grows with them while it stays ONE statement per render.
        assert sorted(_folded(text) for text, _ in after) == sorted(
            _folded(text) for text, _ in before
        )
