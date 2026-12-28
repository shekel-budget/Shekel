"""What a bank line fills is turned off on the item's page, which leads to the match (task#7262).

**ruling#7314** (the owner, 2026-12-27, of three mockups): *"B. Locked boxes"*.  A matched
item's amount and bank day are its line's (ruling#563), so each box stays where it is, turned
off, and a sentence names the line and leads to the match, which is undone first.  What the
line says nothing of stays open.  Where the line is other items' too, nothing takes this one
out of it, so no Undo, no Delete and no other account is offered.

Graded here is what each page draws and where its link leads.  That a change sent anyway is
refused is ``test_a_matched_item_keeps_the_banks_word``'s.

**The examples**: a $120.00 Hotel matched to its line; $500.00 from Checking to Savings; a
$12.34 Kroger purchase in Groceries; and one -$120.00 line that is a $70.00 Hotel and a $50.00
Parking, or one -$62.34 line that is Kroger and Parking.
"""

from __future__ import annotations

import html as html_lib
import re

import pytest

from app.extensions import db
from app.routes.accounts import statement_reconcile
from app.services.balance_at import BalanceContext
from app.services.bank_line_days import day_made
from app.services.statement_match import (
    AddPass,
    MintedEnvelopes,
    PurchaseCreation,
    ReviewedLine,
    ReviewScope,
    create_purchase_from_line,
)
from tests._cards import add_card, add_savings
from tests._events import events_of, matched, paid
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._undo_button import said, undo_button
from tests.test_routes.test_cc5_4a3_captions import (
    _day,
    _hotel,
    _matched_transfer,
    _popover,
    _settle,
    _transfer_popover,
)
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import (
    _KROGER_LINE,
    _edit_form,
    _groceries,
    _list,
    _matched_kroger,
    _purchase,
    _x,
)


def _boxes(page):
    """Every box of *page* a person sees, by name: whether it is a bank line's and turned off."""
    found = {}
    for tag in re.findall(r"<(?:input|select)\b[^>]*>", page, re.S):
        name = re.search(r'\bname="([^"]*)"', tag)
        if name is None or 'type="hidden"' in tag:
            continue
        locked, off = "bank-locked" in tag, re.search(r"\sdisabled\b", tag) is not None
        assert locked == off, f"a box looks locked and is not, or is and does not look it: {tag}"
        if locked:
            note = re.search(r'aria-describedby="([^"]*)"', tag).group(1)
            assert f'id="{note}"' in page, f"no sentence says why {name.group(1)} is turned off"
        found[name.group(1)] = locked
    return found


def _locked(page):
    """The names of the boxes *page* draws turned off, a bank line being where they come from."""
    return {name for name, locked in _boxes(page).items() if locked}


def _edit_boxes(page):
    """The purchase's edit form alone, of a list that draws the add form below it."""
    start = page.index("<form hx-patch")
    return page[start:page.index("</form>", start)]


def _ways_to_undo(page):
    """Where each "undo the match" on *page* leads, once each, down the page."""
    return list(dict.fromkeys(
        html_lib.unescape(href)
        for href in re.findall(r'<a href="([^"]*)">undo the match</a>', page)
    ))


def _deletes(page):
    """Whether *page* has a Delete button for its row."""
    return "Delete this row" in page


def _sharing(seed_user, amount, *what):
    """One line of *amount*, on the day after the payday, that is all of *what*."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=amount, posted_on=_day(seed_user),
        description="TWO THINGS",
    )
    db.session.commit()
    matched(line, *what)
    db.session.commit()
    return line


def _a_paid_bill(seed_user, name, amount):
    """*name*, *amount*, paid from Checking the day after the payday."""
    bill = a_transaction(seed_user, name=name, amount=amount, template=False)
    db.session.commit()
    _settle(seed_user, bill)
    return bill


class TestABill:
    """Hotel, paid from Checking, a savings account beside it to pay from."""

    @pytest.fixture(autouse=True)
    def another_account(self, app, seed_user):
        """An account the payment could be moved to, so "Paid from" is drawn."""
        with app.app_context():
            add_savings(seed_user, observed_on=seed_user["bootstrap_period"].start_date)
            db.session.commit()
            yield

    def test_alone_on_its_line_its_amount_and_day_are_locked(self, auth_client, seed_user):
        """Where it was paid from stays open, and so do Undo payment and Delete."""
        hotel, _line = _hotel(seed_user)

        page = _popover(auth_client, hotel.id)

        assert _locked(page) == {"settled_amount", "settled_on"}
        assert _boxes(page)["tender_account_id"] is False
        assert 'value="120.00"' in page and f'value="{_day(seed_user).isoformat()}"' in page
        assert undo_button(page) is not None
        assert _deletes(page)

    def test_sharing_its_line_nothing_of_the_payment_can_change(self, auth_client, seed_user):
        """Its account too, and the reason stands once: no Undo, no Delete, no second sentence."""
        bills = [_a_paid_bill(seed_user, *of) for of in (("Hotel", "70.00"), ("Parking", "50.00"))]
        _sharing(seed_user, "-120.00", *bills)

        page = _popover(auth_client, bills[0].id)

        assert _locked(page) == {"settled_amount", "tender_account_id", "settled_on"}
        assert undo_button(page) is None
        assert not _deletes(page)
        assert page.count("undo the match") == 1

    def test_unmatched_every_box_is_open(self, auth_client, seed_user):
        """The control: the same bill with no line."""
        page = _popover(auth_client, _a_paid_bill(seed_user, "Hotel", "120.00").id)

        assert not _locked(page)
        assert not _ways_to_undo(page)
        assert _deletes(page)


class TestATransfer:
    """$500.00 from Checking to Savings, marked Paid."""

    @pytest.mark.parametrize("legs, locked", [
        ((), set()),
        (("checking",), {"settled_amount", "settled_on_from"}),
        (("savings",), {"settled_amount", "settled_on_to"}),
        (("checking", "savings"), {"settled_amount", "settled_on_from", "settled_on_to"}),
    ], ids=["neither", "checking", "savings", "both"])
    def test_a_line_locks_the_amount_and_its_own_sides_day(
        self, app, auth_client, seed_user, legs, locked,
    ):
        """The other side's day is the owner's still, and Undo payment undoes both."""
        with app.app_context():
            xfer, lines = _matched_transfer(seed_user, legs=legs)

            page = _transfer_popover(auth_client, xfer.id)

            assert _locked(page) == locked
            assert len(_ways_to_undo(page)) == len(lines)
            assert undo_button(page) is not None

    def test_each_side_leads_to_its_own_accounts_match(self, app, auth_client, seed_user):
        """Checking's line is undone on Checking's Reconcile page, and Savings' on its own."""
        with app.app_context():
            xfer, _lines = _matched_transfer(seed_user, legs=("checking", "savings"))

            ways = _ways_to_undo(_transfer_popover(auth_client, xfer.id))

            assert [way.partition("?")[0] for way in ways] == [
                f"/accounts/{account_id}/statements/reconcile"
                for account_id in (xfer.from_account_id, xfer.to_account_id)
            ]


class TestAPurchase:
    """Kroger, $12.34 in Groceries, its edit form and its place in the list."""

    def test_alone_on_its_line_it_can_still_go_on_a_card(self, app, auth_client, seed_user):
        """Its name, the day it was bought and the CC box are open, and its X is drawn."""
        with app.app_context():
            add_card(seed_user)
            envelope, kroger, _line = _matched_kroger(seed_user)

            form = _list(auth_client, envelope.id, editing=kroger.ref)

            assert _locked(_edit_boxes(form)) == {"amount", "direction", "settled_on"}
            assert {"description", "purchased_on", "is_credit"} <= _boxes(_edit_boxes(form)).keys()
            assert _x(_list(auth_client, envelope.id), envelope.id, kroger.ref) is not None

    @pytest.mark.parametrize("on_a_card, way_off", [
        (False, "or to move this to a card, "), (True, "or to move this off Visa, "),
    ])
    def test_sharing_its_line_it_stays_where_it_is(
        self, app, auth_client, seed_user, on_a_card, way_off,
    ):
        """No CC box and no X, each with its reason: the line is Parking's too."""
        with app.app_context():
            visa = add_card(seed_user)
            envelope = _groceries(seed_user)
            kroger = _purchase(seed_user, envelope, "12.34", "Kroger")
            other = _purchase(seed_user, envelope, "50.00", "Parking")
            line = a_bank_line(
                seed_user, an_import(seed_user, *([visa] if on_a_card else [])),
                amount="-62.34", posted_on=_day(seed_user), description="TWO THINGS",
            )
            db.session.commit()
            if on_a_card:
                kroger, other = (
                    _on_the_card(auth_client, envelope, one) for one in (kroger, other)
                )
            matched(line, kroger, other)
            db.session.commit()
            day = f"{line.posted_on:%-m/%-d}"

            form = _list(auth_client, envelope.id, editing=kroger.ref)
            listed = _list(auth_client, envelope.id)

            assert _locked(_edit_boxes(form)) == {"amount", "direction", "settled_on"}
            assert "is_credit" not in dict(_edit_form(form)[0])
            assert (
                f"The amount and the day it posted come from the bank's {day} -$62.34 line, "
                f"which this shares with 1 other item. To change them, {way_off}"
                "undo the match first."
            ) in said(form)
            assert _x(listed, envelope.id, kroger.ref) is None
            assert (
                f"Shares the bank's {day} -$62.34 line with 1 other item. To delete it, "
                "undo the match first."
            ) in said(listed)

    def test_a_companion_is_told_who_can_change_it_and_shown_no_line(
        self, app, companion_client, seed_user,
    ):
        """The boxes are locked for them too, with no line named and no way to undo it."""
        with app.app_context():
            add_card(seed_user)
            envelope, kroger, _line = _matched_kroger(seed_user, companion_visible=True)

            form = _list(companion_client, envelope.id, editing=kroger.ref)

            assert _locked(_edit_boxes(form)) == {"amount", "direction", "settled_on"}
            assert "is_credit" not in dict(_edit_form(form)[0])
            assert (
                "Matched to the bank statement: only the account owner can change its amount "
                "or the day it posted."
            ) in said(form)
            assert not _ways_to_undo(form)
            assert _KROGER_LINE not in form


def _on_the_card(auth_client, envelope, purchase):
    """Tick CC on *purchase* through its edit form; return it as it is then."""
    fields, url = _edit_form(_list(auth_client, envelope.id, editing=purchase.ref))
    sent = {**dict(fields), "is_credit": "true"}
    assert auth_client.patch(url, data=sent).status_code == 200
    db.session.expire_all()
    return next(one for one in events_of(envelope) if one.ref == purchase.ref)


class TestAnEnvelopesDelete:
    """Groceries, deleted with the purchases under it."""

    def test_a_purchase_whose_line_is_something_elses_too_holds_it(
        self, app, auth_client, seed_user,
    ):
        """Kroger and Parking, a bill of its own, are one line: the Delete says so instead."""
        with app.app_context():
            envelope = _groceries(seed_user)
            kroger = _purchase(seed_user, envelope, "12.34", "Kroger")
            parking = a_transaction(seed_user, name="Parking", amount="50.00")
            line = _sharing(seed_user, "-62.34", kroger, paid(parking, on=_day(seed_user)))

            page = _popover(auth_client, envelope.id)

            assert not _deletes(page)
            assert (
                f"A purchase here shares the bank's {line.posted_on:%-m/%-d} -$62.34 line with "
                "1 other item. To delete this row, undo the match first."
            ) in said(page)

    def test_a_line_that_is_all_its_own_goes_with_it(self, app, auth_client, seed_user):
        """Both of the line's purchases are here, so the delete frees it, and is offered."""
        with app.app_context():
            envelope = _groceries(seed_user)
            _sharing(seed_user, "-62.34", *(
                _purchase(seed_user, envelope, amount, name)
                for amount, name in (("12.34", "Kroger"), ("50.00", "Parking"))
            ))

            assert _deletes(_popover(auth_client, envelope.id))


def _two_lines_filed(seed_user, *, by_rule):
    """Two of the bank's lines recorded as Groceries purchases, the older match first.

    Args:
        seed_user: The seeded user bundle.
        by_rule: Whether a rule of his did it as the file came in, rather than his press.
    """
    envelope, statement = _groceries(seed_user), an_import(seed_user)
    lines = [
        a_bank_line(seed_user, statement, amount=amount, posted_on=_day(seed_user))
        for amount in ("-10.00", "-20.00")
    ]
    db.session.commit()
    adds = AddPass.after_the_matches(
        ReviewScope.build(
            BalanceContext.build(seed_user["user"].id), seed_user["account"].id,
        ),
        filed_at_import=by_rule,
    )
    purchases = [
        create_purchase_from_line(PurchaseCreation(
            line_id=line.id, transaction_id=envelope.id,
            reviewed_line=ReviewedLine(line_id=line.id, happened_on=day_made(line)),
        ), adds, MintedEnvelopes.none_yet())
        for line in lines
    ]
    db.session.commit()
    return purchases


@pytest.mark.parametrize("by_rule", [False, True], ids=["accepted by him", "filed at import"])
def test_undo_the_match_opens_the_reconcile_page_at_that_match(
    app, auth_client, seed_user, monkeypatch, by_rule,
):
    """On its own tab, past the newest that tab lists by itself, and one card answers to it."""
    monkeypatch.setattr(statement_reconcile, "REGISTER_LIMIT", 1)
    with app.app_context():
        older, _newer = _two_lines_filed(seed_user, by_rule=by_rule)

        ways = _ways_to_undo(_list(auth_client, older.transaction_id, editing=older.entry_id))

        assert len(ways) == 1
        address, _hash, card = ways[0].partition("#")
        assert auth_client.get(address).get_data(as_text=True).count(f'id="{card}"') == 1
        listed_alone = auth_client.get(address.replace("&all=1", "")).get_data(as_text=True)
        assert f'id="{card}"' not in listed_alone, "the control: it is not among the newest"
