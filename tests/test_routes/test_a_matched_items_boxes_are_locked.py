"""What a bank line fills is turned off in the item's window, which leads to the match (task#7262).

**ruling#7314** (the owner, 2026-12-27, of three mockups): *"B. Locked boxes"*.  A matched
item's amount, bank day and account are its line's (ruling#563), so each box stays where it is,
turned off, and a sentence names the line and leads to the match, which is undone first.  Nor is
the item undone or deleted while the line is matched to it (**ruling#7558**), so each of those
says why when it is pressed (**ruling#7757**).  What the line says nothing of stays open.

Graded here is what each window draws and where its link leads; what the sentence says is
``test_cc5_4a3_captions``'s.  That a press sent anyway is refused is
``test_a_matched_item_keeps_the_banks_word``'s and ``test_an_undo_waits_for_its_match``'s.

**The examples**: a $120.00 Hotel matched to its line; $500.00 from Checking to Savings; a
$12.34 Kroger purchase in Groceries; and one -$120.00 line that is a $70.00 Hotel and a $50.00
Parking, or one -$62.34 line that is Kroger and Parking.
"""

from __future__ import annotations

import html as html_lib
import re

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.routes.accounts import statement_reconcile
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    AddPass,
    MintedEnvelopes,
    PurchaseCreation,
    ReviewedLine,
    ReviewScope,
    create_purchase_from_line,
)
from tests._cards import add_card, add_savings
from tests._events import events_of, matched, matches
from tests._ledger_rows import a_transaction
from tests._popup_presses import committed
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._undo_button import said, undo_button, why_not
from tests.test_routes.test_cc5_4a3_captions import (
    _day,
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
    """Where each link to a match on *page* leads, once each, down the page."""
    return list(dict.fromkeys(
        html_lib.unescape(href)
        for href in re.findall(r'<a [^>]*?href="([^"]*/statements/reconcile[^"]*)"', page)
    ))


def _deletes(page):
    """Whether *page* has a button that deletes its row, and not the reason it cannot be."""
    deletes = re.search(r'hx-delete="/transactions/\d+"', page) is not None
    assert deletes != bool(why_not(page, "Delete it")), "it deletes, or it says why not"
    return deletes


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
    """Bills paid from Checking, a savings account beside it to pay from."""

    @pytest.fixture(autouse=True)
    def another_account(self, app, seed_user):
        """An account the payment could be moved to, so "Paid from" is drawn."""
        with app.app_context():
            add_savings(seed_user, observed_on=seed_user["bootstrap_period"].start_date)
            db.session.commit()
            yield

    @pytest.mark.parametrize("bills", [
        (("Hotel", "120.00"),), (("Hotel", "70.00"), ("Parking", "50.00")),
    ], ids=["alone on its line", "sharing its line"])
    def test_nothing_of_a_matched_payment_can_change(self, auth_client, seed_user, bills):
        """Its amount, account and day are locked, Undo and Delete held back: one match."""
        paid_bills = [_a_paid_bill(seed_user, *of) for of in bills]
        _sharing(seed_user, "-120.00", *paid_bills)

        page = _popover(auth_client, paid_bills[0].id)

        assert _locked(page) == {"settled_amount", "tender_account_id", "settled_on"}
        assert f'value="{bills[0][1]}"' in page
        assert f'value="{_day(seed_user).isoformat()}"' in page
        assert undo_button(page) is None
        assert not _deletes(page)
        assert len(_ways_to_undo(page)) == 1

    def test_unmatched_every_box_is_open(self, auth_client, seed_user):
        """The control: the same bill with no line."""
        page = _popover(auth_client, _a_paid_bill(seed_user, "Hotel", "120.00").id)

        assert not _locked(page)
        assert not _ways_to_undo(page)
        assert undo_button(page) is not None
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
        """The other side's day is the owner's still, and either's match holds the payment."""
        with app.app_context():
            xfer, lines = _matched_transfer(seed_user, legs=legs)

            page = _transfer_popover(auth_client, xfer.id)

            assert _locked(page) == locked
            assert len(_ways_to_undo(page)) == len(lines)
            assert (undo_button(page) is None) == bool(legs)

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

    @pytest.mark.parametrize("shared", [False, True], ids=["alone", "with parking"])
    @pytest.mark.parametrize("on_a_card, way", [
        (False, "put this on a card or delete it, "),
        (True, "take this off Visa or delete it, "),
    ])
    def test_matched_it_stays_where_it_is(
        self, auth_client, seed_user, on_a_card, way, shared,
    ):
        """No CC box and no X, and the form says what waits for the match to be undone.

        Its name and the day it was bought are open, being nothing the bank says.
        """
        visa = add_card(seed_user)
        envelope = _groceries(seed_user)
        things = [_purchase(seed_user, envelope, "12.34", "Kroger")]
        if shared:
            things.append(_purchase(seed_user, envelope, "50.00", "Parking"))
        if on_a_card:
            things = [_on_the_card(auth_client, envelope, one) for one in things]
        figure = "62.34" if shared else "12.34"
        line = a_bank_line(
            seed_user, an_import(seed_user, *([visa] if on_a_card else [])),
            amount=f"-{figure}", posted_on=_day(seed_user), description="KROGER",
        )
        db.session.commit()
        matched(line, *things)
        db.session.commit()

        form = _list(auth_client, envelope.id, editing=things[0].ref)

        assert _locked(_edit_boxes(form)) == {"amount", "direction", "settled_on"}
        assert _boxes(_edit_boxes(form)).keys() - _locked(_edit_boxes(form)) == {
            "description", "purchased_on",
        }
        sharing = ", which this shares with 1 other item" if shared else ""
        assert (
            f"The amount and the day it posted come from the bank's {line.posted_on:%-m/%-d} "
            f"-${figure} line{sharing}. To change them, {way}undo the match first."
        ) in said(form)
        assert _x(_list(auth_client, envelope.id), envelope.id, things[0].ref) is None

    def test_with_no_card_its_form_speaks_of_none(self, app, auth_client, seed_user):
        """No tick was ever offered, so there is no card to put it on."""
        with app.app_context():
            envelope, kroger, _line = _matched_kroger(seed_user)

            form = said(_list(auth_client, envelope.id, editing=kroger.ref))

            assert "To change them or delete it, undo the match first." in form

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


class TestAnEnvelope:
    """Groceries, with purchases the bank's lines are matched to, and closed with them."""

    @staticmethod
    def _bought_and_matched(seed_user, count, held):
        """Groceries holding *held* purchases of $10.00, the first *count* each on its own line."""
        envelope, statement = _groceries(seed_user), an_import(seed_user)
        for number in range(held):
            purchase = _purchase(seed_user, envelope, "10.00", f"Store {number}")
            if number < count:
                line = a_bank_line(
                    seed_user, statement, amount="-10.00", posted_on=_day(seed_user),
                    description=f"STORE {number}", sequence_in_group=number,
                )
                db.session.commit()
                matched(line, purchase)
        db.session.commit()
        return envelope, f"{_day(seed_user):%-m/%-d} -$10.00"

    @pytest.mark.parametrize("count, held, why", [
        (1, 1, "Its purchase is matched to a bank line. Undo the match first."),
        (2, 2, "Its 2 purchases are matched to bank lines. Undo both matches first: {}, {}."),
        (1, 3, "1 of its 3 purchases is matched to a bank line. Undo the match first."),
        (2, 3, "2 of its 3 purchases are matched to bank lines. Undo both matches first: "
               "{}, {}."),
    ])
    def test_its_matched_purchases_hold_its_delete(
        self, auth_client, seed_user, count, held, why,
    ):
        """Two matches are told apart by their lines' day and figure; each leads to its undo."""
        envelope, named = self._bought_and_matched(seed_user, count, held)

        page = _popover(auth_client, envelope.id)

        assert not _deletes(page)
        assert why_not(page, "Delete it") == why.format(named, named)
        assert len(_ways_to_undo(page)) == count

    def test_one_line_that_is_two_of_its_purchases_is_one_match(
        self, app, auth_client, seed_user,
    ):
        """Kroger and Parking are one -$62.34 line, so one undo frees both, and it says so.

        The line holds nothing but this envelope's own purchases, so none is said to share it.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            _sharing(seed_user, "-62.34", *(
                _purchase(seed_user, envelope, amount, name)
                for amount, name in (("12.34", "Kroger"), ("50.00", "Parking"))
            ))

            page = _popover(auth_client, envelope.id)

            assert why_not(page, "Delete it") == (
                "Its 2 purchases are matched to a bank line. Undo the match first."
            )
            assert len(_ways_to_undo(page)) == 1

    def test_it_is_closed_and_reopened_with_them_and_not_deleted(
        self, app, auth_client, seed_user,
    ):
        """Neither moves a purchase, so neither waits for a match (ruling#563)."""
        with app.app_context():
            envelope, _named = self._bought_and_matched(seed_user, 2, 2)
            before = events_of(envelope), matches()

            closed = auth_client.post(f"/transactions/{envelope.id}/mark-done")

            assert closed.status_code == 200
            committed()
            assert db.session.get(Transaction, envelope.id).status.is_settled
            page = _popover(auth_client, envelope.id)
            assert undo_button(page).words == "Reopen"
            assert not _deletes(page)
            assert not _locked(page), "its day closed is no bank line's"

            assert undo_button(page).press(auth_client).status_code == 200

            committed()
            opened = db.session.get(Transaction, envelope.id)
            assert not opened.status.is_settled
            assert (events_of(opened), matches()) == before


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
            reviewed_line=ReviewedLine(line_id=line.id, happened_on=line.days.made_on),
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

        ways = _ways_to_undo(_edit_boxes(
            _list(auth_client, older.transaction_id, editing=older.entry_id),
        ))

        assert len(ways) == 1
        address, _hash, card = ways[0].partition("#")
        assert auth_client.get(address).get_data(as_text=True).count(f'id="{card}"') == 1
        listed_alone = auth_client.get(address.replace("&all=1", "")).get_data(as_text=True)
        assert f'id="{card}"' not in listed_alone, "the control: it is not among the newest"
