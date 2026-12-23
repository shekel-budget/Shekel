"""What the page says and does with money coming in on a credit card.

task#5052 of ``bank_import:X-hf`` (card step#1242), ruling#5048.
The service's half is ``test_statement_match/test_money_in_on_a_card.py``; what
only a render and a browser's own submission can grade is here: which pane each
kind of line gets, that this page calls none of it income, and that the bytes
the page emits do what the pane says.
"""

import logging
from datetime import timedelta
from decimal import Decimal
from html import unescape

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.models.transaction import Transaction
from app.services.card_cash_back import held_cash_back_item
from app.models.transaction_entry import TransactionEntry
from app.utils.log_events import EVT_STATEMENT_BATCH_APPLIED
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_forms import reconcile_form_fields
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_transaction,
    an_import,
    redeemed_by_hand,
    the_merchant_id,
)

from ._helpers import (
    _choosing,
    _consent_options,
    _line_token,
    _match_url,
    _open_url,
    _row_tokens,
    _url,
)

_PAYMENT = "CAPITAL ONE MOBILE PYMT"

#: The words of the ADD pane that offers a deposit as income.
_INCOME_WORDS = "Add records this as income"

#: The words of the ADD pane that records cash back as a redemption, with its
#: white space closed up as :func:`_said` closes it.
_REDEMPTION_WORDS = (
    "Add records this as cash back redeemed under this card's "
    "<strong>Cash back</strong> item, lowering what you owe on it,"
)

#: The words of the ADD pane for cash back the card took back (task#5679).
_TAKEN_BACK_WORDS = (
    "Add records this as cash back the card took back, under this card's "
    "<strong>Cash back</strong> item, raising what you owe on it,"
)


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-800.00"),
    )
    db.session.commit()
    return card


def _money_in(
    db, seed_user, card, merchant, amount,
    *, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
):
    """Commit one line of money coming in on the card's statement."""
    line = a_bank_line(
        seed_user,
        an_import(seed_user, card, source=source),
        amount=amount, merchant=merchant, description=merchant,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
    )
    db.session.commit()
    return line


def _rendered(auth_client, url):
    """Return a page's text with its line breaks closed up."""
    response = auth_client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _said(page):
    """Return *page* with every run of white space as one space."""
    return " ".join(page.split())


class TestWhatEachKindOfLineIsOffered:
    """One pane each, and none of them is income."""

    def test_a_PAYMENT_opens_its_TRANSFER_pane_and_offers_no_ADD(
        self, auth_client, db, seed_user, card,
    ):
        """No ADD control could record it; its Transfer pane picks Checking.

        *It asserted the card said to add the transfer by hand first, while
        TRANSFER had no door* (task#5274 of step#5047, the developer's word
        2026-12-21).
        """
        line = _money_in(db, seed_user, card, _PAYMENT, "800.00")

        page = _rendered(auth_client, _url(card.id))

        assert "pick the account it came from" in _said(page)
        assert "add it first" not in _said(page)
        assert "Which account did it come from?" in _said(page)
        assert f'name="other_account-{line.id}"' in page
        assert (
            f'<option value="{seed_user["account"].id}">Checking</option>'
            in page
        )
        assert _INCOME_WORDS not in page
        assert f'name="destination-{line.id}"' not in page

    def test_CASH_BACK_is_a_redemption_the_pages_own_bytes_record(
        self, auth_client, db, seed_user, card,
    ):
        """The page is read and posted back as a browser would.

        A redemption under the card's Cash back item since step#1038
        (ruling#5568, the owner's word that it changed).
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        page = _rendered(auth_client, _url(card.id))
        assert _REDEMPTION_WORDS in _said(page)
        assert _INCOME_WORDS not in page

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.account_id == card.id
        assert row.template_id == held_cash_back_item(card.id).id
        assert row.status.is_settled
        assert row.category_id is None

    def test_a_TICKED_redemption_s_receipt_line_names_the_item(
        self, auth_client, db, seed_user, card,
    ):
        """What the press did says cash back, under the item, and never a deposit.

        step#1038, task#5697: the deposit line's caption (money "your records
        did not hold") is false of a row of the card's Cash back item, so a
        redemption is a line of its own.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        page = _rendered(auth_client, _url(card.id))

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        said = _said(answered.get_data(as_text=True))
        assert answered.status_code == 200
        assert (
            "<li>1 bank line(s) recorded as the card's cash back, under its "
            "Cash back item.</li>"
        ) in said
        assert "recorded as money that arrived" not in said

    def test_the_pass_s_event_counts_the_redemption(
        self, auth_client, db, seed_user, card, caplog,
    ):
        """A press that recorded $15.00 of cash back and nothing else logs it.

        Every other count is zero, so without its own the event said one act
        landed and nothing was recorded, over money it had moved.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        page = _rendered(auth_client, _url(card.id))

        with caplog.at_level(
            logging.INFO, logger="app.routes.accounts.statement_reconcile",
        ):
            auth_client.post(
                _url(card.id),
                data=MultiDict(
                    reconcile_form_fields(page) + [("ok", str(line.id))],
                ),
            )

        (event,) = [
            record for record in caplog.records
            if getattr(record, "event", None) == EVT_STATEMENT_BATCH_APPLIED
        ]
        assert (
            event.applied_count, event.redeemed_count, event.deposited_count,
            event.uncategorized_count,
        ) == (1, 1, 0, 0)

    @pytest.mark.parametrize(
        "ruled, clause", [(False, ", 1 of them with no category yet"), (True, "")],
    )
    def test_a_TICKED_deposit_s_receipt_line_counts_what_has_no_category(
        self, auth_client, db, seed_user, ruled, clause,
    ):
        """The deposit line says it of the ones that have none, and of no other.

        finding#5658: it said "They have no category yet" over a deposit the
        owner's rule had just filed.
        """
        account = seed_user["account"]
        name = "Dividend Paid"
        if ruled:
            a_rule(
                seed_user, name, account=account,
                income_category_id=seed_user["categories"]["Salary"].id,
            )
        line = _money_in(
            db, seed_user, account, name, "15.00",
            source=StatementSourceEnum.SECU_CHECKING_CSV,
        )
        page = _rendered(auth_client, _url(account.id))

        answered = auth_client.post(
            _url(account.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        assert (
            "<li>1 bank line(s) recorded as money that arrived and your "
            f"records did not hold{clause}.</li>"
        ) in _said(answered.get_data(as_text=True))

    def test_a_REDEMPTION_pane_says_the_items_category_and_never_a_rules(
        self, auth_client, db, seed_user, card,
    ):
        """A rule naming a category for cash back changes neither the pane nor the row.

        step#1038: the row is filed under the Cash back item's own category
        (none, until the owner gives it one), whatever was answered.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        no_category = "with <strong>no category</strong> until you give it one."
        a_rule(
            seed_user, "CASH BACK", account=card,
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        db.session.commit()

        page = _rendered(auth_client, _url(card.id))
        said = _said(page)
        assert (
            f'{_REDEMPTION_WORDS} dated <span class="font-mono">'
            f"{line.posted_on}</span>, {no_category}"
        ) in said

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.template_id == held_cash_back_item(card.id).id
        assert row.category_id is None

    def test_cash_back_TAKEN_BACK_raises_what_is_owed_and_picks_no_envelope(
        self, auth_client, db, seed_user, card,
    ):
        """task#5679: the pane says which way it goes, and its bytes record it.

        An envelope stands ready on the card's budget, so a pane that offered
        this as a purchase would have one to offer.
        """
        a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        line = _money_in(db, seed_user, card, "CASH BACK", "-15.00")
        page = _rendered(auth_client, _url(card.id))
        said = _said(page)
        assert f'{_TAKEN_BACK_WORDS} dated <span class="font-mono">' in said
        assert _REDEMPTION_WORDS not in said
        assert "-- choose where this goes --" not in page

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        assert (
            "<li>1 bank line(s) recorded as the card's cash back, under its "
            "Cash back item.</li>"
        ) in _said(answered.get_data(as_text=True))
        (entry,) = db.session.query(TransactionEntry).all()
        assert entry.transaction.template_id == held_cash_back_item(card.id).id
        assert entry.amount == Decimal("15.00")

    def test_the_pane_says_which_CATEGORY_the_press_files_it_under(
        self, auth_client, db, seed_user,
        card,  # pylint: disable=unused-argument
    ):
        """None until the owner's rule names one, and then that one.

        Interest on Checking.  The income pane said *no category* over a rule
        that names one.  Cash back on the card was this case's other arm until
        step#1038 made it a redemption, filed under its item's category and
        never a rule's (the case above).
        """
        account = seed_user["account"]
        name = "Dividend Paid"
        line = _money_in(
            db, seed_user, account, name, "15.00",
            source=StatementSourceEnum.SECU_CHECKING_CSV,
        )
        no_category = "with <strong>no category</strong> until you give it one."
        assert no_category in _said(_rendered(auth_client, _url(account.id)))

        category = seed_user["categories"]["Salary"]
        a_rule(
            seed_user, name, account=account, income_category_id=category.id,
        )
        db.session.commit()
        page = _rendered(auth_client, _url(account.id))
        said = _said(page)
        assert no_category not in said
        assert f"under <strong>{category.display_name}</strong>." in said

        answered = auth_client.post(
            _url(account.id),
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )

        assert answered.status_code == 200
        (row,) = db.session.query(Transaction).all()
        assert row.category_id == category.id

    def test_a_REFUND_goes_into_the_envelope_the_owner_picks(
        self, auth_client, db, seed_user, card,
    ):
        """Checking's envelope, offered and taken with no rule stated."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        line = _money_in(db, seed_user, card, "Corner Market", "35.00")
        page = _rendered(auth_client, _url(card.id))
        assert "Add records this as a refund back into a budget line" in _said(
            page,
        )
        assert _INCOME_WORDS not in page

        answered = auth_client.post(
            _url(card.id),
            data=MultiDict(_choosing(
                reconcile_form_fields(page) + [("ok", str(line.id))],
                f"destination-{line.id}", str(envelope.id),
            )),
        )

        assert answered.status_code == 200
        (entry,) = db.session.query(TransactionEntry).all()
        assert entry.transaction_id == envelope.id
        assert entry.account_id == card.id
        assert entry.amount == Decimal("-35.00")


class TestTheMerchantsListSaysWhy:
    """The one control that could have answered for a payment."""

    def test_a_card_payment_takes_only_never_and_the_row_says_so(
        self, auth_client, db, seed_user, card,
    ):
        """No income option is rendered; a store's row beside it has them."""
        _money_in(db, seed_user, card, _PAYMENT, "800.00")
        _money_in(db, seed_user, card, "Corner Market", "35.00")
        income = 'label="Money coming IN from this merchant"'

        def row(merchant):
            merchant_id = the_merchant_id(seed_user, merchant, account=card)
            return _said(_rendered(
                auth_client,
                f"/accounts/{card.id}/statements/merchants?edit={merchant_id}",
            ))

        payment, store = row(_PAYMENT), row("Corner Market")

        assert "matched to the transfer that paid it" in payment
        assert income not in payment
        assert "matched to the transfer that paid it" not in store
        assert income in store


class TestTheMerchantsPageSaysCashBackTakesOnlyNever:
    """step#1038: the row says why, and offers no income answer."""

    def test_the_row_says_why_and_offers_no_income_category(
        self, auth_client, db, seed_user, card,
    ):
        """Every other answer would be refused, so none is offered as a choice."""
        _money_in(db, seed_user, card, "CASH BACK", "15.00")
        merchant_id = the_merchant_id(seed_user, "CASH BACK", account=card)
        url = f"/accounts/{card.id}/statements/merchants?edit={merchant_id}"

        page = _rendered(auth_client, url)

        assert (
            "This card's statement calls this cash back, so each one is "
            "recorded under the card's Cash back item by itself."
        ) in _said(page)
        assert "Money coming IN from this merchant" not in page


class TestACashBackLinesOtherPanes:
    """MATCH lists the card's redemptions alone, and TRANSFER is shut (task#6256)."""

    @staticmethod
    def _pane(auth_client, card, line, **more):
        """Return *line*'s MATCH pane as htmx fetches it, white space closed up."""
        page = _rendered(auth_client, _url(card.id))
        answered = auth_client.post(
            _match_url(card.id, line.id),
            data=MultiDict([
                ("csrf_token", "x"),
                (f"line-{line.id}", _line_token(page, line.id)),
                *((f"q-{line.id}", said) for said in more.get("query", ())),
                *((f"rows-{line.id}", row) for row in more.get("rows", ())),
            ]),
        )
        assert answered.status_code == 200
        return answered.get_data(as_text=True)

    def test_MATCH_lists_the_redemption_and_not_the_income_beside_it(
        self, auth_client, db, seed_user, card,
    ):
        """$12.00 redeemed by hand and $14.00 of income, for a $15.00 line.

        A search for the income row says no cash back matches, where the
        ordinary sentence, "no unexplained row matches", would be false.
        """
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        redeemed_by_hand(seed_user, card, "12.00", on=line.posted_on)
        a_transaction(
            seed_user, name="Rewards", amount="14.00", income=True, account=card,
        )
        db.session.commit()

        pane = self._pane(auth_client, card, line)
        assert len(_row_tokens(pane, line.id)) == 1
        assert "Redeemed by hand" in pane
        assert "Rewards" not in pane
        assert (
            "This card's statement calls this line cash back, so only cash "
            "back already recorded for this card is listed."
        ) in _said(pane)

        searched = _said(self._pane(auth_client, card, line, query=("Rewards",)))
        assert "No cash back with no bank line yet matches that." in searched
        assert "No unexplained row on this account matches that." not in searched

    def test_what_two_redemptions_leave_over_offers_no_new_row(
        self, auth_client, db, seed_user, card,
    ):
        """$5.00 + $6.00 for $15.00 leaves $4.00: three choices drawn, the first shut."""
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        for amount in ("5.00", "6.00"):
            redeemed_by_hand(seed_user, card, amount, on=line.posted_on)
        rows = _row_tokens(self._pane(auth_client, card, line), line.id)
        assert len(rows) == 2

        pane = self._pane(auth_client, card, line, rows=rows)

        assert len(_consent_options(pane, line.id)) == 3
        assert pane.count("disabled>") == 1
        assert (
            "the difference cannot become a row outside this card's Cash back "
            "item. Put it on one of the rows you ticked."
        ) in unescape(_said(pane))

    def test_with_no_redemption_the_card_says_why_MATCH_and_TRANSFER_are_shut(
        self, auth_client, db, seed_user, card,
    ):
        """An income row waits on the card, so "no unexplained row" would be false."""
        a_transaction(
            seed_user, name="Rewards", amount="15.00", income=True, account=card,
        )
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")

        page = _rendered(auth_client, _url(card.id))
        said = _said(page)

        assert (
            "so it can be matched only to cash back already recorded for this "
            "card, and there is none left for this line."
        ) in said
        assert "Your records hold no unexplained row" not in said
        assert "so it did not move between your accounts." in said
        assert f'name="other_account-{line.id}"' not in page
        assert (
            "delete that row, and then record this line here."
        ) in said
        assert "Change that row on the grid" not in said

    def test_the_question_a_TRANSFER_pane_asks_is_not_answered_for_one(
        self, auth_client, db, seed_user, card,
    ):
        """No pane is drawn, so its own route answers as for any line without one."""
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        refund = _money_in(db, seed_user, card, "Hardware Store", "14.00")
        checking = seed_user["account"].id

        asked = {
            one.id: auth_client.post(
                f"/accounts/{card.id}/statements/reconcile/line/{one.id}"
                f"/transfer",
                data={"csrf_token": "x", f"other_account-{one.id}": checking},
            ).status_code
            for one in (line, refund)
        }

        assert asked == {line.id: 404, refund.id: 200}

    def test_opened_with_no_script_its_own_suggestion_is_all_there_is(
        self, auth_client, db, seed_user, card,
    ):
        """The redemption is drawn ticked, and nothing else is left to pick."""
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")
        redeemed_by_hand(seed_user, card, "15.00", on=line.posted_on)

        page = _rendered(auth_client, _open_url(card.id, line.id))

        assert "Redeemed by hand" in page
        assert (
            "No cash back recorded for this card is left to pick."
        ) in _said(page)
        assert "Nothing on this account is still unexplained" not in page

    def test_a_pane_whose_form_was_REFUSED_still_says_what_it_lists(
        self, auth_client, db, seed_user, card,
    ):
        """A tick no page could send: the pane comes back with the refusal in it."""
        line = _money_in(db, seed_user, card, "CASH BACK", "15.00")

        answered = auth_client.post(
            _match_url(card.id, line.id),
            data=MultiDict([
                ("csrf_token", "x"), (f"rows-{line.id}", "not a row"),
            ]),
        )

        assert answered.status_code == 400
        said = _said(answered.get_data(as_text=True))
        assert "so only cash back already recorded for this card is listed." in said
        assert "is still unexplained" not in said
