"""A line the card calls cash back is recorded only as a redemption (step#1038's task#6256).

Only an entry under the card's one Cash back item is a redemption (ruling#5568),
and the ADD door has always recorded a cash-back line as one.  The page's
suggestion, MATCH, the row a match can make of what is left over, and TRANSFER
each recorded the same money as something else, and the card's cash back then
still held what it had paid out.  The Decisions on step#1038 hold the measured
figures: the first's are :class:`TestTheMoney`, and the second's are
:class:`TestAnotherLineDoesNotClearTheWay`.

**The one card**: a Visa owing nothing, whose books open on Jan 4 2024 holding
$30.00 of cash back, redeemed by hand.  Its statement calls $25.00 cash back on
Jan 11.  Right is $25.00 in credit and $5.00 of cash back left.  The seeded
paycheck runs Jan 5 to Jan 18.  The figures are made up; ``CASH BACK`` is the
bank's own word.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import (
    StatementSourceEnum,
    StatusEnum,
)
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transfer import Transfer
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext, card_rewards
from app.services.card_terms import set_terms
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.services.transaction_service import delete_transaction, preview_deletion
from app.services.statement_match import (
    IncomeCreation,
    RowKind,
    file_new_swipes,
    review_set,
    Verb,
)
from app.services.statement_match._card_offers import card_offers
from app.services.statement_match._verbs import (
    MATCH_SHUT_NO_REDEMPTION,
    MATCH_SHUT_NO_ROWS,
    TRANSFER_SHUT_CASH_BACK,
)
from tests._card_items import redeemed_by_hand
from tests._empty import EMPTY_TUPLE
from tests._events import event, matches
from tests._filed_lines import add_income
from tests._ledger_rows import a_transaction
from tests._made_transfers import make_transfer
from tests._match_submission import a_submission
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, create_account_of_type

from ._on_two_accounts import held_as, press, refusal_of

_CASH_BACK = "CASH BACK"
_ZERO = Decimal("0.00")

#: The day the card's statement calls $25.00 cash back, and the day read after it.
_LINE_DAY = date(2024, 1, 11)
_AFTER = date(2024, 1, 14)

#: Why a cash-back line is matched to nothing else, which ends the page's advice.
_WHY = (
    "This card's statement calls this line cash back, so it can be matched "
    "only to cash back recorded under this card's Cash back item."
)


@pytest.fixture(name="card")
def _card(seed_user):
    """The module's Visa: $0.00 owed and $30.00 of cash back, redeemed by hand."""
    start = seed_user["bootstrap_period"].start_date
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=_ZERO, observed_on=start,
    )
    db.session.flush()
    set_terms(card.id, card.user_id, start - timedelta(days=30), {
        "payment_due_day": 27, "days_from_close_to_due": 22,
        "min_payment_percent": Decimal("0.0200"),
        "min_payment_floor": Decimal("25.00"),
        "cashback_rate": Decimal("0.0150"), "auto_redeem_threshold": None,
        "credit_limit": None,
    })
    standing = account_opening_fact(card.id)
    apply_opening_restatement(account=card, opening=BooksOpening(
        standing.opened_on, standing.opening_equity, rewards=Decimal("30.00"),
    ))
    db.session.commit()
    return card


def _line(seed_user, card, amount="25.00", *, merchant=_CASH_BACK, on=_LINE_DAY):
    """Commit one line of *card*'s statement: $25.00 of cash back unless told otherwise."""
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=on, description=merchant, merchant=merchant,
    )
    db.session.commit()
    return line


def _import_of(line):
    """Return the id of the one import that showed *line*."""
    [sighting] = line.sightings
    return sighting.import_id


def _income(seed_user, account, amount="25.00", *, on=_LINE_DAY, name="Rewards"):
    """Commit the money written down as income received in *account*."""
    row = a_transaction(
        seed_user, name=name, amount=amount, income=True,
        status=StatusEnum.RECEIVED, settled_on=on, account=account,
    )
    db.session.commit()
    return row


def _by_hand(seed_user, card, amount, *, on):
    """Commit a redemption the owner made on *card*, and return it."""
    return event(redeemed_by_hand(seed_user, card, amount, on=on).side.id)


def _reads(seed_user, card):
    """Return what the books say on Jan 14: ``(the card, its cash back)``.

    The card is signed as an account: a credit on it is above zero.
    """
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_AFTER)
    return (
        balance_at.balance_at(card, ctx, _AFTER),
        card_rewards(card, ctx).balance,
    )


def _match(seed_user, card, **members):
    """Match as the pane would submit it, and commit; a refusal rolls back."""
    scope = a_scope(seed_user, card)
    try:
        accepted = statement_match.accept_match(
            a_submission(scope, **members), scope,
        )
    except ValidationError:
        db.session.rollback()
        raise
    db.session.commit()
    return accepted


def _suggested(seed_user, card, line):
    """Return the subjects the page suggests for *line*, or ``None``."""
    for proposal in review_set(a_scope(seed_user, card)).proposals:
        if proposal.line.line_id == line.id:
            return [(row.kind, row.row_id) for row in proposal.rows]
    return None


def _offers(seed_user, card, line):
    """Return why each verb of *line*'s card is shut, ``None`` where it is open."""
    review = review_set(a_scope(seed_user, card))
    subject = review.card_subject(line.id)
    offers = card_offers(review, subject.line, None, subject.proposal)
    return {offer.verb: offer.waiting_for for offer in offers.verbs}


class TestTheMoney:
    """The four ways to end the $25.00 line, each read off the card's own walk."""

    def test_add_leaves_five_dollars_of_cash_back(self, seed_user, card):
        """$0.00 owed - $25.00 = $25.00 in credit; $30.00 - $25.00 = $5.00 left."""
        line = _line(seed_user, card)

        add_income(seed_user, IncomeCreation(line_id=line.id), account=card)
        db.session.commit()

        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_match_to_an_income_row_is_refused(self, seed_user, card):
        """It left the card $25.00 in credit and still holding $30.00 of cash back.

        The page suggested this very match.  The row is the owner's record and
        stays; what is refused is saying that it is the redemption.
        """
        line = _line(seed_user, card)
        row = _income(seed_user, card)

        assert _suggested(seed_user, card, line) is None
        with pytest.raises(ValidationError) as refused:
            _match(seed_user, card, line=line, transactions=(row,))

        assert str(refused.value) == (
            "This card's statement calls this line cash back, so it can be "
            "matched only to cash back recorded under this card's Cash back "
            'item, and "Rewards" is not.  If they are the same money, delete '
            "that item, and then add the line here.  Nothing was changed."
        )
        assert not matches()

    def test_doing_what_the_refusal_says_comes_out_right(self, seed_user, card):
        """The row deleted and the line added: $25.00 in credit, $5.00 left, once."""
        line = _line(seed_user, card)
        row = _income(seed_user, card)
        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("30.00"))

        delete_transaction(row, seed_user["user"].id, named=preview_deletion(row).named)
        db.session.commit()
        add_income(seed_user, IncomeCreation(line_id=line.id), account=card)
        db.session.commit()

        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_what_is_left_over_may_not_become_a_row_outside_the_item(
        self, seed_user, card,
    ):
        """Two $10.00 redemptions and a $25.00 line leave $5.00.

        As a row with no category it left $30.00 - $20.00 = $10.00 of cash
        back where the card holds $5.00.  Put on one of the two they are
        $15.00 and $10.00, and $30.00 - $25.00 = $5.00.
        """
        line = _line(seed_user, card)
        first, second = (
            _by_hand(seed_user, card, "10.00", on=_LINE_DAY)
            for _ in range(2)
        )
        members = {"line": line, "entries": (first, second)}

        with pytest.raises(ValidationError) as refused:
            _match(seed_user, card, **members, residual="5.00")
        assert str(refused.value) == (
            "This card's statement calls this line cash back, so the "
            "difference cannot be recorded outside this card's Cash back "
            "item.  Put it on one of the items you ticked.  Nothing was changed."
        )

        _match(
            seed_user, card, **members, residual="5.00",
            attributed=(RowKind.PURCHASE, first),
        )
        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_a_press_that_says_nothing_of_the_difference_is_not_offered_a_new_row(
        self, seed_user, card,
    ):
        """The question every other match is asked names the choice this one lacks."""
        line = _line(seed_user, card)
        entries = tuple(
            _by_hand(seed_user, card, "10.00", on=_LINE_DAY)
            for _ in range(2)
        )

        with pytest.raises(ValidationError) as refused:
            _match(seed_user, card, line=line, entries=entries)

        assert "Put it on one of the items you ticked." in str(refused.value)
        assert "no category" not in str(refused.value)

    def test_two_redemptions_that_add_up_are_matched_with_nothing_asked(
        self, seed_user, card,
    ):
        """$10.00 + $15.00 = $25.00, so no row is made and none is refused."""
        line = _line(seed_user, card)
        entries = tuple(
            _by_hand(seed_user, card, amount, on=_LINE_DAY)
            for amount in ("10.00", "15.00")
        )

        _match(seed_user, card, line=line, entries=entries)

        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_the_pane_shows_that_choice_shut_with_the_doors_words(
        self, seed_user, card,
    ):
        """Three choices for the $5.00: the new row shut, each redemption open."""
        line = _line(seed_user, card)
        entries = tuple(
            _by_hand(seed_user, card, "10.00", on=_LINE_DAY)
            for _ in range(2)
        )
        scope = a_scope(seed_user, card)

        options = statement_match.preview_hand_build(
            a_submission(scope, line=line, entries=entries), scope,
        ).options

        assert [option.corrects is None for option in options] == [
            True, False, False,
        ]
        assert options[0].refusal.startswith(
            "This card's statement calls this line cash back, so the "
            "difference cannot be recorded outside"
        )
        assert [option.refusal for option in options[1:]] == [None, None]

    def test_the_pane_refuses_an_income_row_it_was_sent_and_offers_no_act(
        self, seed_user, card,
    ):
        """A pane drawn before the rule can still hold the row's tick."""
        line = _line(seed_user, card)
        row = _income(seed_user, card, "24.00")
        scope = a_scope(seed_user, card)

        totals = statement_match.preview_hand_build(
            a_submission(scope, line=line, transactions=(row,)), scope,
        )

        assert totals.options == EMPTY_TUPLE
        assert '"Rewards" is not' in totals.refusal

    def test_transfer_is_shut_and_its_door_refuses(self, seed_user, card):
        """It took $25.00 out of Checking that never left it, and kept the $30.00."""
        line = _line(seed_user, card)

        assert _offers(seed_user, card, line)[Verb.TRANSFER] == (
            TRANSFER_SHUT_CASH_BACK
        )
        with pytest.raises(ValidationError) as refused:
            make_transfer(seed_user, line, seed_user["account"], account=card)

        assert str(refused.value) == (
            f"{TRANSFER_SHUT_CASH_BACK}  Nothing was changed."
        )
        assert db.session.query(Transfer).count() == 0
        assert _reads(seed_user, card) == (_ZERO, Decimal("30.00"))


class TestARedemptionIsStillItsMatch:
    """Recorded by hand first, the redemption is what the line is."""

    def test_it_is_suggested_and_matching_it_counts_it_once(
        self, seed_user, card,
    ):
        """$30.00 - $25.00 = $5.00 before the match and after it."""
        entry = _by_hand(seed_user, card, "25.00", on=_LINE_DAY)
        line = _line(seed_user, card)

        assert _suggested(seed_user, card, line) == [
            (RowKind.PURCHASE, entry.ref),
        ]
        _match(seed_user, card, line=line, entries=(entry,))

        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_it_is_suggested_over_an_income_row_on_the_lines_own_day(
        self, seed_user, card,
    ):
        """The nearer row would win on its day; it is not one the line may take."""
        _income(seed_user, card)
        entry = _by_hand(
            seed_user, card, "25.00", on=_LINE_DAY - timedelta(days=4),
        )
        line = _line(seed_user, card)

        assert _suggested(seed_user, card, line) == [
            (RowKind.PURCHASE, entry.ref),
        ]

    def test_the_cash_back_line_has_it_before_a_refund_of_the_same_figure(
        self, seed_user, card,
    ):
        """One redemption, two $25.00 lines, the refund's on the redemption's day."""
        entry = _by_hand(
            seed_user, card, "25.00", on=_LINE_DAY - timedelta(days=3),
        )
        refund = _line(
            seed_user, card, merchant="Hardware Store",
            on=_LINE_DAY - timedelta(days=3),
        )
        line = _line(seed_user, card)

        assert _suggested(seed_user, card, line) == [
            (RowKind.PURCHASE, entry.ref),
        ]
        assert _suggested(seed_user, card, refund) is None

    def test_a_line_its_source_does_not_call_cash_back_may_take_it(
        self, seed_user, card,
    ):
        """The rule runs from the line to the row: the name can be one nobody knows.

        A $30.00 line that IS cash back waits beside it, so this is graded
        through the search that puts the cash-back lines first.
        """
        entry = _by_hand(seed_user, card, "25.00", on=_LINE_DAY)
        _line(seed_user, card, "30.00")
        line = _line(seed_user, card, merchant="REWARDS CREDIT")

        assert _suggested(seed_user, card, line) == [
            (RowKind.PURCHASE, entry.ref),
        ]
        _match(seed_user, card, line=line, entries=(entry,))

        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_cash_back_taken_back_is_matched_to_its_own_entry_and_not_to_a_bill(
        self, seed_user, card,
    ):
        """$25.00 out: an entry above zero under the item, never a $25.00 bill."""
        bill = a_transaction(
            seed_user, name="Water", amount="25.00", account=card,
            status=StatusEnum.DONE, settled_on=_LINE_DAY,
        )
        db.session.commit()
        line = _line(seed_user, card, "-25.00")

        assert _suggested(seed_user, card, line) is None
        with pytest.raises(ValidationError, match='"Water" is not'):
            _match(seed_user, card, line=line, transactions=(bill,))

        entry = _by_hand(seed_user, card, "-25.00", on=_LINE_DAY)
        assert _suggested(seed_user, card, line) == [
            (RowKind.PURCHASE, entry.ref),
        ]


class TestWhatTheMatchTabSays:
    """MATCH is open where a redemption waits, and says why where none does."""

    def test_an_income_row_alone_leaves_it_shut_for_want_of_a_redemption(
        self, seed_user, card,
    ):
        """"No unexplained row" would be false: Rewards is one."""
        _income(seed_user, card)
        line = _line(seed_user, card)

        assert _offers(seed_user, card, line)[Verb.MATCH] == (
            MATCH_SHUT_NO_REDEMPTION
        )

    def test_a_redemption_at_another_figure_opens_it_and_is_all_it_offers(
        self, seed_user, card,
    ):
        """$20.00 recorded for a $25.00 line; the income row is not listed."""
        _income(seed_user, card)
        entry = _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        line = _line(seed_user, card)

        assert _offers(seed_user, card, line)[Verb.MATCH] is None
        review = review_set(a_scope(seed_user, card))
        assert [
            (row.kind, row.row_id) for row in review.held_rows.offered_to(
                review.card_subject(line.id).line,
            )
        ] == [(RowKind.PURCHASE, entry.ref)]

    def test_the_pane_opens_on_it_alone_though_the_card_names_the_income_too(
        self, seed_user, card,
    ):
        """MATCH opens with the rows a card names (ruling#7804), of those it may match."""
        income = _income(seed_user, card, "24.00")
        entry = _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        line = _line(seed_user, card)
        named = held_as(seed_user, card, line).rows
        assert {(row.kind, row.transaction_id or row.row_id) for row in named} == {
            (RowKind.SETTLEMENT, income.id), (RowKind.PURCHASE, entry.ref),
        }
        scope = a_scope(seed_user, card)
        review = review_set(scope)
        subject = review.card_subject(line.id)

        pane = statement_match.opened_match(scope, review, statement_match.MatchAsk(
            subject=subject,
            submitted=statement_match.proposed_submission(subject), query="",
            reach=statement_match.MatchReach.THE_PERIOD,
            picks=statement_match.CardPicks(),
        ))

        assert [(row.kind, row.row_id) for row in pane.rows] == [
            (RowKind.PURCHASE, entry.ref),
        ]

    def test_any_other_line_is_told_the_books_hold_nothing(
        self, seed_user, card,
    ):
        """A refund on an empty card keeps the sentence it always had."""
        line = _line(seed_user, card, merchant="Hardware Store")

        assert _offers(seed_user, card, line)[Verb.MATCH] == MATCH_SHUT_NO_ROWS


class TestWhatTheOwnerIsTold:
    """Any row but a redemption is one to delete, wherever it is."""

    def test_income_on_checking_is_deleted_and_never_moved_to_the_card(
        self, seed_user, card,
    ):
        """The card's text: moving it and matching it left the money in the cash back."""
        _income(seed_user, seed_user["account"])
        line = _line(seed_user, card)

        held = held_as(seed_user, card, line)

        assert held.listed_rows == EMPTY_TUPLE
        assert held.what_to_do == (
            "Rewards ($25.00) is on Checking.  If this line is that money, "
            f"delete that item, and then record this line here.  {_WHY}"
        )
        assert held.check_first == (
            "Check those items before recording it as something new."
        )

    def test_each_row_is_told_its_own_act(self, seed_user, card):
        """A $20.00 redemption to match; income on the card and Checking to delete."""
        _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        _income(seed_user, card, "24.00")
        _income(seed_user, seed_user["account"], name="Bonus")
        line = _line(seed_user, card)

        held = held_as(seed_user, card, line)

        # 20.00 + 24.00 + 25.00 = 69.00
        assert (len(held.rows), held.total) == (3, Decimal("69.00"))
        assert held.what_to_do == (
            "Cash back: Redeemed by hand ($20.00) is on Visa.  If this line "
            "is that money, match it to that item instead of recording it "
            "here.  Rewards ($24.00) is on Visa.  Bonus ($25.00) is on "
            "Checking.  If this line is one of those, delete that item, and "
            f"then record this line here.  {_WHY}"
        )

    def test_redemptions_alone_keep_the_words_every_line_has(
        self, seed_user, card,
    ):
        """Nothing to delete, so it is told to match, and a receipt adds nothing."""
        _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        line = _line(seed_user, card)

        held = held_as(seed_user, card, line)

        assert held.what_to_do == (
            "If this line is those, match it against them instead of "
            "recording it here."
        )
        assert held.said_once == EMPTY_TUPLE

    def test_the_add_refusal_says_the_same_and_how_to_say_it_is_separate(
        self, seed_user, card,
    ):
        """An ADD that answered for nothing is told what the card said."""
        _income(seed_user, card)
        line = _line(seed_user, card)

        reason = refusal_of(press(
            seed_user, card,
            incomes=(IncomeCreation(
                line_id=line.id,
                reviewed_line=as_shown(line),
            ),),
        ))

        assert (
            "Rewards ($25.00) is on Visa.  If this line is that money, delete "
            f"that item, and then record this line here.  {_WHY}  If this line "
            "is separate, say so, then "
        ) in reason


class TestNothingHeldBackIsFiledInstead:
    """An import still records no cash-back line over a row that could be it."""

    def _file(self, seed_user, card, line):
        """Run the filing of *line*'s import, returning its one withheld line."""
        filing = file_new_swipes(
            a_scope(seed_user, card), _import_of(line),
        )
        db.session.commit()
        assert filing.filed_count == 0
        [withheld] = filing.withheld
        return withheld

    def test_income_the_page_used_to_suggest_is_named_and_waits(
        self, seed_user, card,
    ):
        """The receipt says what to do once, after the line, and never to match it."""
        _income(seed_user, card)
        line = _line(seed_user, card)

        withheld = self._file(seed_user, card, line)

        assert withheld.reason == (
            "This card's statement calls this cash back, and your records "
            "already hold $25.00 arriving that no bank line explains, dated "
            "near it, so recording it automatically could count the same money "
            "twice.  Check those items before recording it as something new."
        )
        assert withheld.said_once == (
            "If a cash back line is one you have already recorded as cash "
            "back, match it to that item.  If it is money you wrote down as "
            "something else, delete that item, and then add the line: it can be "
            "matched only to cash back recorded under this card's Cash back "
            "item.  If it is separate, say so when you add it.",
        )

    def test_income_planned_in_a_paycheck_no_line_reaches_is_named_too(
        self, seed_user, card,
    ):
        """$25.00 planned for the paycheck after the statement's newest line.

        Near enough to be the line's money, wherever the statement ends.  Until
        step#5198 the double-count list left a plan that far out alone, and
        only the search found it, by suggesting it.
        """
        row = a_transaction(
            seed_user, name="Rewards", amount="25.00", income=True,
            period=a_later_period(seed_user), account=card,
        )
        db.session.commit()
        line = _line(seed_user, card)

        held = held_as(seed_user, card, line)

        assert [item.row_id for item in held.rows] == [row.id]
        assert held.what_to_do == (
            "Rewards ($25.00) is planned on Visa in the 01/19 - 02/01 "
            "paycheck.  If this line is that money, delete that item, and then "
            f"record this line here.  {_WHY}"
        )
        self._file(seed_user, card, line)

    def test_income_of_that_figure_too_far_away_leaves_the_search_unfinished(
        self, seed_user, card,
    ):
        """The day window refused it before the rule and refuses it still."""
        _income(seed_user, card, on=_LINE_DAY + timedelta(days=20))
        line = _line(seed_user, card)

        assert "did not finish looking for a row" in self._file(
            seed_user, card, line,
        ).reason

    def test_with_nothing_near_it_is_filed_with_no_press(self, seed_user, card):
        """The control: $25.00 in credit and $5.00 of cash back left."""
        line = _line(seed_user, card)

        filing = file_new_swipes(
            a_scope(seed_user, card), _import_of(line),
        )
        db.session.commit()

        assert (filing.filed_count, filing.withheld) == (1, ())
        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("5.00"))

    def test_the_redemption_a_search_declined_is_what_the_line_is_told_of(
        self, seed_user, card,
    ):
        """$25.00 redeemed 20 days on, and $25.10 of income on the day.

        The search among the redemptions declines the first for its day, and
        the one over every row the second for its name.  The reason kept is
        the redemption's: that row the line may still be matched to by hand.
        """
        a_later_period(seed_user)  # The paycheck the redemption's day is in.
        _income(seed_user, card, "25.10")
        line = _line(seed_user, card)
        assert "its name doesn't say this store" in review_set(
            a_scope(seed_user, card),
        ).declined_lines[line.id]
        away = _LINE_DAY + timedelta(days=20)
        _by_hand(seed_user, card, "25.00", on=away)

        assert "for exactly this amount, but its date is too far" in (
            review_set(a_scope(seed_user, card)).declined_lines[line.id]
        )


class TestAnotherLineDoesNotClearTheWay:
    """What another line is suggested never lets an import file the cash back.

    Every case is one import of two lines, filed with no press.  The first
    cases filed the cash back at 0c1516db9, which let every other line choose
    its row before a cash-back line was compared with it: $50.00 in credit on
    a card given $25.00.
    """

    @staticmethod
    def _import(seed_user, card, *lines):
        """Commit one import of ``(merchant, amount, day)`` lines; return it and them."""
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        staged = [
            a_bank_line(
                seed_user, statement, amount=amount, posted_on=on,
                description=merchant, merchant=merchant,
            )
            for merchant, amount, on in lines
        ]
        db.session.commit()
        return statement, staged

    @staticmethod
    def _filed(seed_user, card, statement):
        """File *statement* as the import does; return what was filed and what waits."""
        filing = file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()
        return filing.filed_count, [held.line.line_id for held in filing.withheld]

    @pytest.mark.parametrize("named, row_name, other, days_off", [
        (_CASH_BACK, "Rewards", "Hardware Store", 7),
        (_CASH_BACK, "Rewards", "Hardware Store", -3),
        (_CASH_BACK, "Rewards", "CAPITAL ONE MOBILE PYMT", 5),
        ("CREDIT-CASH BACK REWARD", "Cash back", "Hardware Store", 5),
    ])
    def test_a_farther_line_of_the_figure_does_not_take_the_income_row(
        self, seed_user, card, named, row_name, other, days_off,
    ):
        """The nearer line is the cash back's, so the row stays its warning."""
        row = _income(seed_user, card, name=row_name)
        statement, (line, _) = self._import(
            seed_user, card,
            (named, "25.00", _LINE_DAY),
            (other, "25.00", _LINE_DAY + timedelta(days=days_off)),
        )

        assert self._filed(seed_user, card, statement) == (0, [line.id])
        held = held_as(seed_user, card, line)
        assert held.total == Decimal("25.00")
        assert held.what_to_do.startswith(f"{row.name} ($25.00) is on Visa.")
        assert _reads(seed_user, card) == (Decimal("25.00"), Decimal("30.00"))

    @pytest.mark.parametrize("row_name", ["Rewards", "Cash back"])
    def test_a_group_two_lines_could_each_be_is_named_once(
        self, seed_user, card, row_name,
    ):
        """$20.00 + $30.00 = $50.00, and both $50.00 lines come to it.

        The refund is still suggested the two; the cash back is told of them,
        and they are $50.00 and not $100.00.  One called "Cash back" is found
        by the bank's own name for the line as well, and still counts once.
        """
        _income(seed_user, card, "20.00", name=row_name)
        _income(seed_user, card, "30.00", name="Bonus")
        statement, (line, refund) = self._import(
            seed_user, card,
            (_CASH_BACK, "50.00", _LINE_DAY),
            ("Hardware Store", "50.00", _LINE_DAY + timedelta(days=1)),
        )

        assert self._filed(seed_user, card, statement) == (0, [line.id])
        held = held_as(seed_user, card, line)
        assert (len(held.rows), held.total) == (2, Decimal("50.00"))
        assert len(_suggested(seed_user, card, refund)) == 2

    def test_a_redemption_suggested_for_a_refund_is_still_the_cash_backs(
        self, seed_user, card,
    ):
        """$20.00 redeemed by hand, a $20.00 refund, and $25.00 of cash back.

        The bank's name for it is nowhere in the row's, so only what the row
        IS says so.  It was filed beside it: 30.00 - 20.00 - 25.00 = -$15.00.
        """
        entry = _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        statement, (line, refund) = self._import(
            seed_user, card,
            ("CREDIT-CASH BACK REWARD", "25.00", _LINE_DAY),
            ("Hardware Store", "20.00", _LINE_DAY),
        )
        assert _suggested(seed_user, card, refund) == [
            (RowKind.PURCHASE, entry.ref),
        ]

        assert self._filed(seed_user, card, statement) == (0, [line.id])
        assert _offers(seed_user, card, line)[Verb.MATCH] is None
        held = held_as(seed_user, card, line)
        assert held.why_it_could_double_count == (
            "your records already hold $20.00 arriving that you have matched "
            "to no bank line, suggested for another line, so recording it "
            "automatically could count the same money twice"
        )
        assert _reads(seed_user, card) == (Decimal("20.00"), Decimal("10.00"))

    def test_one_suggested_for_another_cash_back_line_stays_that_ones(
        self, seed_user, card,
    ):
        """Both lines are cash back, so the $20.00 one keeps the $20.00 redemption.

        The $25.00 line has none left and nothing near it, so it is filed.
        The card paid out $45.00 of the $30.00 the app knew of: -$15.00.
        """
        _by_hand(seed_user, card, "20.00", on=_LINE_DAY)
        statement, (line, _) = self._import(
            seed_user, card,
            ("CREDIT-CASH BACK REWARD", "25.00", _LINE_DAY),
            (_CASH_BACK, "20.00", _LINE_DAY),
        )
        assert _offers(seed_user, card, line)[Verb.MATCH] == (
            MATCH_SHUT_NO_REDEMPTION
        )

        assert self._filed(seed_user, card, statement) == (1, [])
        assert _reads(seed_user, card) == (Decimal("45.00"), Decimal("-15.00"))
