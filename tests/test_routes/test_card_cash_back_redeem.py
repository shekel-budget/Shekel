"""
Shekel Budget App -- the card page's Redeem door (step#1038, task#5577)

ruling#5568: "a Redeem button adds one by hand".  The Cash back card on a
card's own page posts an amount and the day the owner redeemed it to
``card.redeem_cash_back``, which records an entry below zero under the card's
Cash back item (``card_cash_back.redeem_by_hand``, ruling#5812): a credit on
the card, on no bank day until the statement's cash-back line is matched to
it.  Every refusal is a sentence, flashed before anything is written.  One the
cash back does not cover is recorded, and the door says so (task#6168).  One
form records one redemption however often it is sent (task#6169).

**The one card**: a Visa with terms from 60 days back at 1.50%, its books
opened holding $3.00 of cash back, and $1,000 made and posted 3 days ago,
which earns 15.00: $18.00 from then on.  **Today is the display clock's**
(``display_today``), the one the page draws and the door judges by, so each
case holds on any day and in any process timezone it runs (CI's Kiritimati is
a day ahead of it).  The figures are invented, none the owner's.  Each case
posts the form as the page draws it.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import balance_at, entry_service
from app.services.balance_at import BalanceContext, card_rewards
from app.services.cash_ledger import account_opening_fact
from app.services.one_off import OneOffToPlace, item_for
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.services.statement_match import RowKind, file_new_swipes, review_set
from app.utils.dates import display_today
from tests._card_items import held_cash_back_item
from tests._empty import EMPTY_LIST
from tests._events import Plan, all_events, bought, event
from tests._request_race import race_two_requests, signed_in_clients
from tests._review_pass import a_scope
from tests._seed_owner_fixtures import build_periods_today
from tests._statement_forms import form_fields
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, leftover_answer_for
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_rewards_card import _card, _page, _posted

#: How every refusal ends.
_UNCHANGED = "  Nothing was changed."

_ZERO = Decimal("0.00")


def _words(day):
    """*day* as the door's sentences name it: ``Mar 20, 2026``."""
    return day.strftime("%b %-d, %Y")


def _door(card_id):
    """The Redeem door's path for the card *card_id*."""
    return f"/accounts/{card_id}/card/cash-back/redeem"


def _visa(seed_user, periods, *, threshold=None, opening="3.00", today=None):
    """The module's card, committed: $18.00 of cash back from 3 days ago.

    *threshold* is its automatic redemption (``None``: by hand), and *opening*
    the cash back its books opened holding (``None``: not stated, so the walk
    counts from $0.00 and $1,000 earns it $15.00).  *today* is the day "3 days
    ago" counts from, the display clock's where not given: a module reckoning
    its days by another clock gives its own, so the card is dated on one.
    """
    card = _card(seed_user, threshold=threshold, opening=opening)
    posted_on = (today or display_today()) - timedelta(days=3)
    _posted(seed_user, periods, card, "1000.00", posted_on)
    return card


def _form(client, card, amount):
    """*card*'s Redeem form as its page draws it now, every control, *amount* typed."""
    fields = MultiDict(form_fields(_page(client, card), _door(card.id)))
    fields["amount"] = amount
    return fields


def _redeem(client, card, amount, on=None):
    """Press Redeem on *card*'s page: a form drawn afresh, *amount* typed, *on* if given.

    Returns:
        The response, its redirect not followed.
    """
    fields = _form(client, card, amount)
    if on is not None:
        fields["redeems_on"] = on.isoformat()
    return client.post(_door(card.id), data=fields)


def _redemptions(card):
    """The events under *card*'s Cash back item, oldest first; none before one is made."""
    item = held_cash_back_item(card.id)
    if item is None:
        return []
    rows = {
        Plan(row.id) for row in db.session.query(Transaction).filter_by(template_id=item.id)
    }
    return [
        one for one in all_events() if any(share.plan in rows for share in one.shares)
    ]


def _row_of(redemption):
    """The budget row the event *redemption* is for now."""
    (share,) = event(redemption.ref).shares
    return db.session.get(Transaction, share.plan.id)


def _cash_back(card):
    """The card's cash back today, on a fresh pass."""
    return card_rewards(card, BalanceContext.build(card.user_id)).balance


def _recorded(amount, day):
    """The door's sentence for *amount* recorded for *day*."""
    return (
        f"Recorded a ${amount} cash back redemption on Visa for {_words(day)}.  "
        f"It lowers what the card owes from that day.  When you import the "
        f"statement that shows it, its line is offered as the match."
    )


def _already(amount, day):
    """What a form sent again answers: *amount* for *day* stands recorded, and nothing more."""
    return (
        f"The {amount} cash back redemption on Visa for {_words(day)} was already "
        f"recorded from this form, so nothing more was recorded.  To record "
        f"another, press Redeem and fill in the form again."
    )


def _short(day, by):
    """What a press answers where the cash back ends *day* $*by* below zero."""
    return (
        f"Visa's cash back ends {_words(day)} ${by} below zero, as this app "
        f"works it out.  The Cash back card on Visa's page lists what can cause "
        f"that."
    )


def _said(client, card):
    """What the last press said, and then the page it goes back to is drawn, as a browser does.

    Drawing it takes the messages off the session, so the next press's are its own.
    """
    said = _flashes(client)
    _page(client, card)
    return said


def _refused(client, card, response, sentence):
    """Assert *response* refused in *sentence* alone and the card holds no redemption."""
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/accounts/{card.id}/card")
    assert _flashes(client) == [sentence]
    assert _redemptions(card) == EMPTY_LIST


class TestARedemptionIsRecorded:
    """An entry under the card's Cash back item, on the day the owner redeemed it."""

    @pytest.mark.parametrize("threshold", [None, Decimal("25.00")])
    def test_ten_of_its_eighteen_dollars_today(
        self, auth_client, seed_user, seed_periods_today, threshold,
    ):
        """$10.00 today: one entry of -$10.00, $8.00 left, the card owing $10.00 less.

        18.00 - 10.00 = $8.00.  With $25.00 in force the card has not reached
        it, so redeeming by hand reads the same with or without a threshold.
        """
        today = display_today()
        card = _visa(seed_user, seed_periods_today, threshold=threshold)
        later = today + timedelta(days=2)
        ctx = BalanceContext.build(seed_user["user"].id)
        owed_before = balance_at.balance_at(card, ctx, later)

        resp = _redeem(auth_client, card, "10.00")

        assert resp.status_code == 302
        assert resp.headers["Location"].endswith(f"/accounts/{card.id}/card")
        assert _flashes(auth_client) == [_recorded("10.00", today)]
        (redemption,) = _redemptions(card)
        row = _row_of(redemption)
        assert redemption.side.account_id == card.id
        assert redemption.amount == Decimal("-10.00")
        assert redemption.happened_on == today
        # On no statement yet.
        assert redemption.side.bank_day is None
        assert row.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        # The redemption is a record of its own and no payment of the row's, so the row says
        # the day it was closed.
        assert row.closed_on == today
        assert _cash_back(card) == Decimal("8.00")
        owed_after = balance_at.balance_at(
            card, BalanceContext.build(seed_user["user"].id), later,
        )
        # A card is held negative: what it owes rises by the credit, -X + 10.00.
        assert owed_after - owed_before == Decimal("10.00")

    def test_the_page_draws_the_form_and_then_the_new_figure(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The form posts an amount and today's day; after $10.00 the card reads $8.00."""
        card = _visa(seed_user, seed_periods_today)

        drawn = form_fields(_page(auth_client, card), _door(card.id))
        _redeem(auth_client, card, "10.00")

        assert [name for name, _value in drawn] == [
            "csrf_token", "form_key", "amount", "redeems_on",
        ]
        assert dict(drawn)["redeems_on"] == display_today().isoformat()
        assert dict(drawn)["amount"] == ""
        assert 'id="card-rewards-balance">$8.00</dd>' in _page(auth_client, card)

    def test_two_on_one_day_are_two_redemptions(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$5.00 and $5.00 again today: two entries in one row, 18.00 - 10.00 = $8.00."""
        card = _visa(seed_user, seed_periods_today)

        _redeem(auth_client, card, "5.00")
        _redeem(auth_client, card, "5.00")

        first, second = _redemptions(card)
        assert (first.amount, second.amount) == (Decimal("-5.00"), Decimal("-5.00"))
        assert _row_of(first).id == _row_of(second).id
        assert _cash_back(card) == Decimal("8.00")


class TestOneTheCashBackDoesNotCoverIsRecorded:
    """task#6168: the card company paid it, so it is recorded, and the door says what is short."""

    @pytest.mark.parametrize("opening, amount", [("3.00", "18.01"), (None, "15.01")])
    def test_more_than_the_card_holds_that_day(
        self, auth_client, seed_user, seed_periods_today, opening, amount,
    ):
        """$1,000 earns $15.00, with $3.00 at the opening or none stated: a cent more than that."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today, opening=opening)

        resp = _redeem(auth_client, card, amount)

        assert resp.status_code == 302
        assert _flashes(auth_client) == [_recorded(amount, today), _short(today, "0.01")]
        assert [one.amount for one in _redemptions(card)] == [-Decimal(amount)]
        assert _cash_back(card) == Decimal("-0.01")

    def test_one_earned_on_a_purchase_no_statement_has_shown_yet(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$18.00 held and $1,000 bought 2 days ago, not shown: $33.00 the card paid is recorded.

        The purchase earns its $15.00 when it posts, so today reads 18.00 - 33.00
        = -$15.00, and tomorrow, the first day it can be seen to post, $0.00.
        """
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        (posted,) = all_events()
        bought(_row_of(posted), Decimal("1000.00"), today - timedelta(days=2))
        db.session.commit()

        _redeem(auth_client, card, "33.00")

        assert _flashes(auth_client) == [
            _recorded("33.00", today), _short(today, "15.00"),
        ]
        # Held at this module's day: a pass left to itself reads the process's.
        rewards = card_rewards(card, BalanceContext.build(card.user_id, as_of=today))
        assert rewards.balance == Decimal("-15.00")
        assert rewards.balance_on(today + timedelta(days=1)) == _ZERO

    def test_one_the_card_made_by_itself_gives_way_to_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$18.00 and $500 more 3 days ago at 1.50%: $25.50, $25.00 of it redeemed the day after.

        The page says $0.50 is left, and the $25.00 no record shows may be the one
        being recorded (task#6167), so $25.50 is covered, and one cent more
        leaves the day at 25.50 - 25.50 - 0.01 = -$0.01.
        """
        today = display_today()
        card = _visa(seed_user, seed_periods_today, threshold=Decimal("25.00"))
        _posted(
            seed_user, seed_periods_today, card, "500.00", today - timedelta(days=3),
        )
        assert _cash_back(card) == Decimal("0.50")

        _redeem(auth_client, card, "25.50")

        assert _flashes(auth_client) == [_recorded("25.50", today)]
        assert _cash_back(card) == _ZERO

        # Its page takes the flash above.
        _redeem(auth_client, card, "0.01")

        assert _flashes(auth_client) == [_recorded("0.01", today), _short(today, "0.01")]

    def test_one_dated_before_a_redemption_it_leaves_too_little_for(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$18.00 redeemed today; then $5.00 yesterday leaves today $5.00 short.

        Yesterday holds $18.00, so $5.00 is covered that day, but today then
        ends at 18.00 - 5.00 - 18.00 = -$5.00: the same money redeemed twice,
        as when a redemption the statement brought in is recorded again by
        hand, dated before it.
        """
        today = display_today()
        yesterday = today - timedelta(days=1)
        card = _visa(seed_user, seed_periods_today)
        _redeem(auth_client, card, "18.00")

        _redeem(auth_client, card, "5.00", yesterday)

        assert _flashes(auth_client) == [
            _recorded("5.00", yesterday), _short(today, "5.00"),
        ]
        assert [(one.amount, one.happened_on) for one in _redemptions(card)] == [
            (Decimal("-18.00"), today), (Decimal("-5.00"), yesterday),
        ]


class TestTheDoorRefuses:
    """Each refusal is a sentence, and nothing is written."""

    @pytest.mark.parametrize("amount", ["0.00", "-5.00"])
    def test_an_amount_not_above_zero(
        self, auth_client, seed_user, seed_periods_today, amount,
    ):
        """$0.00 and below redeem nothing."""
        card = _visa(seed_user, seed_periods_today)

        resp = _redeem(auth_client, card, amount)

        _refused(
            auth_client, card, resp,
            f"A redemption is cash back the card pays out, so its amount must be "
            f"more than $0.00, and {amount} is not.{_UNCHANGED}",
        )

    @pytest.mark.parametrize("days_before", [0, 2])
    def test_a_day_the_books_opening_already_holds(
        self, auth_client, seed_user, seed_periods_today, days_before,
    ):
        """Books restated to open 10 days back holding $3.00: that day and before are refused.

        The purchase 3 days ago is after it, so the card still holds $18.00
        today: the refusal is the day's, not the figure's.
        """
        card = _visa(seed_user, seed_periods_today, opening=None)
        opened_on = display_today() - timedelta(days=10)
        apply_opening_restatement(account=card, opening=BooksOpening(
            opened_on, account_opening_fact(card.id).opening_equity,
            rewards=Decimal("3.00"),
        ))
        db.session.commit()
        assert _cash_back(card) == Decimal("18.00")

        resp = _redeem(
            auth_client, card, "1.00", opened_on - timedelta(days=days_before),
        )

        _refused(
            auth_client, card, resp,
            f"Visa's books open on {_words(opened_on)}, and the cash back it held "
            f"that day already counts every redemption made by then.  Date this "
            f"redemption after {_words(opened_on)}.{_UNCHANGED}",
        )

    def test_a_name_an_item_of_the_owners_has(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One name is one item (step#6532): the card's own would be a second Cash back on it."""
        card = _visa(seed_user, seed_periods_today)
        item_for(OneOffToPlace(
            user_id=seed_user["user"].id, account_id=card.id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name="Cash back", category_id=None, leftover_answer_id=leftover_answer_for(),
        ), display_today())
        db.session.commit()

        resp = _redeem(auth_client, card, "10.00")

        _refused(
            auth_client, card, resp,
            "You already have Cash back on Visa. Rename it, then try again.",
        )

    def test_a_day_no_pay_period_covers(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """400 days back is before the saved schedule's start: no budget holds it."""
        card = _visa(seed_user, seed_periods_today)
        far = display_today() - timedelta(days=400)

        resp = _redeem(auth_client, card, "1.00", far)

        _refused(
            auth_client, card, resp,
            f"No pay period covers {far.isoformat()}, so there is no budget for "
            f"this redemption to belong to.  Extend your pay schedule to cover "
            f"that day first.{_UNCHANGED}",
        )

    def test_a_day_to_come(self, auth_client, seed_user, seed_periods_today):
        """Tomorrow: a redemption is recorded once made, as every entry is (R-M)."""
        card = _visa(seed_user, seed_periods_today)
        today = display_today()
        tomorrow = today + timedelta(days=1)

        resp = _redeem(auth_client, card, "1.00", tomorrow)

        _refused(
            auth_client, card, resp,
            f"{_words(tomorrow)} has not come yet, and a redemption is recorded "
            f"once you have made it.  Record it here that day, or date it "
            f"{_words(today)} or before.{_UNCHANGED}",
        )

    def test_a_blank_amount_is_refused_by_the_form(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The amount box left empty: the form's own refusal, and nothing written."""
        card = _visa(seed_user, seed_periods_today)

        resp = _redeem(auth_client, card, "")

        _refused(
            auth_client, card, resp,
            "Please correct the highlighted errors and try again.",
        )


class TestTheGate:
    """Not a card, not the owner's, or a card with no terms: 404, and nothing written."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_checking_is_404(self, auth_client, seed_user):
        """The door at Checking's id."""
        checking = seed_user["account"]

        resp = auth_client.post(
            _door(checking.id),
            data={"amount": "1.00", "redeems_on": display_today().isoformat()},
        )

        assert resp.status_code == 404
        assert held_cash_back_item(checking.id) is None

    def test_another_owners_card_is_404(
        self, auth_client, second_auth_client, seed_user, seed_periods_today,
    ):
        """The second owner posts to the first owner's card, as its page would."""
        card = _visa(seed_user, seed_periods_today)
        fields = form_fields(_page(auth_client, card), _door(card.id))

        resp = second_auth_client.post(
            _door(card.id), data={**dict(fields), "amount": "1.00"},
        )

        assert resp.status_code == 404
        assert _redemptions(card) == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_card_with_no_terms_is_404(self, auth_client, seed_user):
        """A dormant card earns no cash back, and its page draws no form."""
        card = create_account_of_type(seed_user, db.session, "Credit Card", "Amex")
        db.session.commit()

        resp = auth_client.post(
            _door(card.id),
            data={"amount": "1.00", "redeems_on": display_today().isoformat()},
        )

        assert resp.status_code == 404
        assert _door(card.id) not in _page(auth_client, card)
        assert held_cash_back_item(card.id) is None


class TestOneFormRecordsOneRedemption:
    """task#6169: a form sent again records nothing more, and says what it recorded."""

    def test_the_same_form_sent_twice(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$5.00 of $18.00, one form posted twice: one entry, 18.00 - 5.00 = $13.00."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        form = _form(auth_client, card, "5.00")

        auth_client.post(_door(card.id), data=form)
        assert _said(auth_client, card) == [_recorded("5.00", today)]
        again = auth_client.post(_door(card.id), data=form)

        assert again.status_code == 302
        assert again.headers["Location"].endswith(f"/accounts/{card.id}/card")
        assert _said(auth_client, card) == [_already("$5.00", today)]
        (redemption,) = _redemptions(card)
        assert redemption.amount == Decimal("-5.00")
        assert _cash_back(card) == Decimal("13.00")

    def test_two_forms_drawn_before_either_is_sent(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Two tabs, $5.00 in each: two redemptions, 18.00 - 5.00 - 5.00 = $8.00."""
        card = _visa(seed_user, seed_periods_today)
        forms = [_form(auth_client, card, "5.00") for _tab in range(2)]

        for form in forms:
            auth_client.post(_door(card.id), data=form)

        assert forms[0]["form_key"] != forms[1]["form_key"]
        assert [one.amount for one in _redemptions(card)] == [
            Decimal("-5.00"), Decimal("-5.00"),
        ]
        assert _cash_back(card) == Decimal("8.00")

    def test_sent_again_with_another_amount_it_names_what_stands(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$5.00 recorded, then the same form with $7.00 and yesterday: $5.00 today stands."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        form = _form(auth_client, card, "5.00")
        auth_client.post(_door(card.id), data=form)
        _said(auth_client, card)
        form["amount"] = "7.00"
        form["redeems_on"] = (today - timedelta(days=1)).isoformat()

        auth_client.post(_door(card.id), data=form)

        assert _said(auth_client, card) == [_already("$5.00", today)]
        (redemption,) = _redemptions(card)
        assert (redemption.amount, redemption.happened_on) == (Decimal("-5.00"), today)
        assert _cash_back(card) == Decimal("13.00")

    def test_sent_again_it_says_what_is_short(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$20.00 of $18.00: a browser shows the second answer alone, so it says -$2.00 too."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        form = _form(auth_client, card, "20.00")

        auth_client.post(_door(card.id), data=form)
        assert _said(auth_client, card) == [_recorded("20.00", today), _short(today, "2.00")]
        auth_client.post(_door(card.id), data=form)

        assert _said(auth_client, card) == [_already("$20.00", today), _short(today, "2.00")]
        assert _cash_back(card) == Decimal("-2.00")

    def test_a_refused_press_uses_no_key_up(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$0.00 is refused; the same form with $5.00 then records it: $13.00."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        form = _form(auth_client, card, "0.00")
        _refused(
            auth_client, card, auth_client.post(_door(card.id), data=form),
            f"A redemption is cash back the card pays out, so its amount must be "
            f"more than $0.00, and 0.00 is not.{_UNCHANGED}",
        )
        _said(auth_client, card)
        form["amount"] = "5.00"

        auth_client.post(_door(card.id), data=form)

        assert _said(auth_client, card) == [_recorded("5.00", today)]
        assert _cash_back(card) == Decimal("13.00")

    def test_a_deleted_redemptions_form_records_it_again(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The key goes with the entry: $5.00, deleted, its form sent again: one, $13.00."""
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        # Another redemption keeps the item and its row: 18.00 - 1.00 = $17.00.
        _redeem(auth_client, card, "1.00")
        form = _form(auth_client, card, "5.00")
        auth_client.post(_door(card.id), data=form)
        _kept, deleted = _redemptions(card)
        entry_service.delete_entry(deleted.ref, seed_user["user"].id)
        db.session.commit()
        assert _cash_back(card) == Decimal("17.00")
        _said(auth_client, card)

        auth_client.post(_door(card.id), data=form)

        assert _said(auth_client, card) == [_recorded("5.00", today)]
        assert [one.amount for one in _redemptions(card)] == [
            Decimal("-1.00"), Decimal("-5.00"),
        ]
        assert _cash_back(card) == Decimal("12.00")

    def test_another_owners_key_answers_nothing(
        self, auth_client, second_auth_client, seed_user, seed_periods_today,
        seed_second_user,
    ):
        """The first owner's used key on the second's card: their own $2.00 is recorded.

        It names nothing of the first owner's $5.00, and moves neither card's
        cash back but its own: 18.00 - 5.00 = $13.00, and 3.00 - 2.00 = $1.00.
        """
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        used = _form(auth_client, card, "5.00")
        auth_client.post(_door(card.id), data=used)
        build_periods_today(seed_second_user)
        other = _card(seed_second_user, threshold=None, opening="3.00")
        form = _form(second_auth_client, other, "2.00")
        form["form_key"] = used["form_key"]

        second_auth_client.post(_door(other.id), data=form)

        assert _said(second_auth_client, other) == [_recorded("2.00", today)]
        assert _cash_back(other) == Decimal("1.00")
        assert _cash_back(card) == Decimal("13.00")

    @pytest.mark.parametrize("key", [None, "", "not-a-key"])
    def test_a_form_with_no_key_is_refused(
        self, auth_client, seed_user, seed_periods_today, key,
    ):
        """No key, a blank one or one that is no key: refused, and nothing written."""
        card = _visa(seed_user, seed_periods_today)
        form = _form(auth_client, card, "5.00")
        del form["form_key"]
        if key is not None:
            form["form_key"] = key

        resp = auth_client.post(_door(card.id), data=form)

        _refused(
            auth_client, card, resp,
            "Please correct the highlighted errors and try again.",
        )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_form_is_drawn_fresh_on_back(self, auth_client, seed_user):
        """The browser refills nothing in the form, or Back would put a used key back."""
        card = _card(seed_user, threshold=None, opening="3.00")

        page = _page(auth_client, card)

        start = page.index('id="card-rewards-redeem"')
        tag = page[page.rindex("<form", 0, start):page.index(">", start)]
        assert 'autocomplete="off"' in tag


class TestTwoPressesAtOnce:
    """Two presses at once are one after the other on the owner's write lock."""

    def test_one_form_pressed_twice_at_once(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A double click: two requests of one $10.00 form record one, 18.00 - 10.00 = $8.00.

        The second waits for the first's commit and then finds its key recorded.
        """
        with app.app_context():
            card = _visa(seed_user, seed_periods_today)
            card_id, owner_id = card.id, seed_user["user"].id
            one, two = signed_in_clients(app)
            form = _form(auth_client, card, "10.00")
            # Each client's own token: it is the session's, not the press's.
            forms = [
                MultiDict({
                    **form.to_dict(),
                    "csrf_token": _form(client, card, "")["csrf_token"],
                })
                for client in (one, two)
            ]

            first, second = race_two_requests(
                owner_id,
                lambda: one.post(_door(card_id), data=forms[0]),
                lambda: two.post(_door(card_id), data=forms[1]),
            )

            assert second.waited
            assert first.response.status_code == 302
            assert second.response.status_code == 302
            today = display_today()
            assert _flashes(one) == [_recorded("10.00", today)]
            assert _flashes(two) == [_already("$10.00", today)]
            assert [one.amount for one in _redemptions(card)] == [Decimal("-10.00")]
            assert _cash_back(card) == Decimal("8.00")

    @pytest.mark.usefixtures("auth_client")
    def test_the_second_waits_and_counts_the_first(self, app, seed_user, seed_periods_today):
        """Two clients press $10.00 today at once: the first leaves $8.00, the second -$2.00.

        The second waits for the first's commit, then walks the cash back with
        its entry counted: 18.00 - 10.00 - 10.00 = -$2.00, which its message says
        and the first's does not.  The harness's control is that the second is
        seen waiting on the owner's key.
        """
        with app.app_context():
            card = _visa(seed_user, seed_periods_today)
            card_id, owner_id = card.id, seed_user["user"].id
            one, two = signed_in_clients(app)
            forms = [
                MultiDict(form_fields(_page(client, card), _door(card_id)))
                for client in (one, two)
            ]
            for form in forms:
                form["amount"] = "10.00"

            first, second = race_two_requests(
                owner_id,
                lambda: one.post(_door(card_id), data=forms[0]),
                lambda: two.post(_door(card_id), data=forms[1]),
            )

            assert second.waited
            assert first.response.status_code == 302
            assert second.response.status_code == 302
            today = display_today()
            assert _flashes(one) == [_recorded("10.00", today)]
            assert _flashes(two) == [_recorded("10.00", today), _short(today, "2.00")]
            assert [one.amount for one in _redemptions(card)] == [
                Decimal("-10.00"), Decimal("-10.00"),
            ]
            assert _cash_back(card) == Decimal("-2.00")


class TestTheImportOffersItAsTheLinesMatch:
    """The statement's cash-back line is offered the redemption, never recorded beside it."""

    @pytest.mark.parametrize("posted_after", [0, 2])
    def test_the_line_is_paired_with_the_redemption(
        self, auth_client, seed_user, seed_periods_today, posted_after,
    ):
        """$10.00 redeemed by hand 3 days ago; the statement shows it that day or 2 days after.

        The import files nothing: it suggests the redemption as the line's
        match, so the cash back still reads 18.00 - 10.00 = $8.00.
        """
        today = display_today()
        card = _visa(seed_user, seed_periods_today)
        credited = today - timedelta(days=3)
        _redeem(auth_client, card, "10.00", credited)
        (redeemed,) = _redemptions(card)
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
            declared=(today - timedelta(days=30), today),
        )
        line = a_bank_line(
            seed_user, statement, amount="10.00",
            posted_on=credited + timedelta(days=posted_after),
            description="CASH BACK", merchant="CASH BACK",
        )
        db.session.commit()

        filing = file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()

        assert filing.says_nothing is True
        assert _redemptions(card) == [redeemed]
        (proposal,) = review_set(a_scope(seed_user, card)).proposals
        assert proposal.line.line_id == line.id
        assert [(row.kind, row.row_id) for row in proposal.rows] == [
            (RowKind.PURCHASE, redeemed.ref),
        ]
        assert _cash_back(card) == Decimal("8.00")
