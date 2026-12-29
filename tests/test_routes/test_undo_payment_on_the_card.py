"""
Shekel Budget App -- Undo payment on a row on the card, through the doors (task#3055)

A paid row's page draws one button that takes its payment back (step#6229,
ruling#6495): the row is Projected and its payment gone, so a later Paid
leaves checking (ruling#2887).  Its question says which payment goes and what
the row is after it, and where a match names the payment it names that bank
line, which the press frees and posts back (rulings R-CC80, R-CC127).  A row
on a card had a button and a door of its own, "Undo CC", until task#6502.

**The example**: a $800.00 Groceries row on checking in the paycheck holding
today, dated today, put on the Visa by the Credit press; the Visa's bank line
for it is matched on the card's statement screen.

**Where the Visa's payoff already sent the money, the card keeps it**
(task#3095, ruling#3955), and the page says by how much: the Visa added
by its door, the $800.00 Groceries in the last paycheck put on it, and this
paycheck's payoff, which works out the $800.00 owed, marked Paid on its payday.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transaction_service, transfer_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.statement_match import release_match
from app.utils.dates import display_today
from app.utils.log_events import EVT_CREDIT_UNMARKED
from tests._cards import add_card, add_card_by_its_door
from tests._empty import EMPTY_LIST
from tests._events import events_of, matched as matched_to, payment_of
from tests._explained import lines_explained_on
from tests._test_helpers import add_txn, an_entered_day, derived_span, LogCapture, on_both_sides
from tests.test_routes._undo_button import said, undo_button
from tests.test_routes.test_a_row_on_the_card_is_drawn_as_credit import (
    _TODAY_PERIOD,
    _fresh,
    _popover,
    _the_save,
)
from tests.test_routes.test_cc5_4a3_captions import _bank_lines_said

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line, a scope and an accepted act as the app does (``test_statement_reconcile``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    accepted_acts,
    an_import,
)

_EIGHT_HUNDRED = Decimal("800.00")


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _on_the_card(seed_user, periods, *, account=None):
    """The Visa, and $800.00 Groceries dated today put on it (living there if *account*)."""
    card = add_card(seed_user)
    db.session.commit()
    row = add_txn(
        db.session, seed_user, periods[_TODAY_PERIOD], "Groceries", _EIGHT_HUNDRED,
        due_date=display_today(), account=card if account == "card" else None,
    )
    db.session.commit()
    if account == "card":
        transaction_service.settle_transaction(row)
    else:
        transaction_service.mark_as_credit(row)
    db.session.commit()
    return card, row


def _paid_off_on_the_card(auth_client, seed_user, periods, *, lives_there=False):
    """The Visa by its door, $800.00 Groceries on it, and this paycheck's payoff Paid.

    The Visa's books open on the last paycheck's first day, owing $0.00; the
    Groceries row is in that paycheck, dated the day after, and goes on the
    Visa by Credit, or lives on the Visa and is Paid there the same day (*lives_there*).
    The door's payoff repeats from this paycheck, whose row
    works out the $800.00 owed the day before its payday and is marked Paid
    on that payday, so the Visa reads -800 + 800 = $0.00 today.

    Returns:
        ``(card, row)``.
    """
    last = derived_span(periods[_TODAY_PERIOD - 1]).start_date
    payday = derived_span(periods[_TODAY_PERIOD]).start_date
    card = add_card_by_its_door(auth_client, seed_user, owed_on=last)
    row = add_txn(
        db.session, seed_user, periods[_TODAY_PERIOD - 1], "Groceries",
        _EIGHT_HUNDRED, due_date=last + timedelta(days=1),
        account=card if lives_there else None,
    )
    db.session.commit()
    if lives_there:
        transaction_service.settle_transaction(row)
    else:
        transaction_service.mark_as_credit(row)
    db.session.commit()
    template = db.session.query(TransferTemplate).filter_by(newest_to_account_id=card.id).one()
    payoff = db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, pay_period_id=periods[_TODAY_PERIOD].id,
    ).one()
    transfer_service.settle_transfer(
        payoff.id, payoff.user_id,
        side_days=on_both_sides(
            payoff.from_account_id, payoff.to_account_id,
            an_entered_day(payday),
        ),
    )
    db.session.commit()
    assert _card_today(seed_user, card) == Decimal("0.00"), "precondition: paid off"
    return card, row


def _card_today(seed_user, card):
    """What *card* holds at the end of today, on a fresh pass as a page reads it."""
    ctx = BalanceContext.build(seed_user["user"].id)
    return cash_balance_at(card, ctx, ctx.as_of)


def _matched_on_the_card(seed_user, card, row):
    """Match the Visa's $800.00 GROCERIES line to *row*'s payment; return the line."""
    today = display_today()
    statement = an_import(
        seed_user, card, declared=(today - timedelta(days=60), today + timedelta(days=60)),
    )
    line = a_bank_line(
        seed_user, statement, amount="-800.00", posted_on=today, description="GROCERIES",
    )
    db.session.commit()
    matched_to(line, row)
    db.session.commit()
    assert lines_explained_on(card.id) == {line.id}, "precondition: matched on the Visa"
    return line


def _under(html, dom_id):
    """The text of the caption *dom_id*, or ``None`` when the page draws none."""
    marker = f'id="{dom_id}"'
    if marker not in html:
        return None
    caption = html[html.index(marker):]
    return said(caption[caption.index(">") + 1:caption.index("</div>")])


def _question(day=None):
    """The Groceries button's question, its payment on the Visa on *day* (today)."""
    day = day or display_today()
    return (
        f"Undo this payment? The $800.00 paid on {day.strftime('%b %-d')} from Visa is "
        "removed, and Groceries is waiting to be paid again at its planned $800.00."
    )


def _frees():
    """What the question adds where the Visa's GROCERIES line is matched."""
    day = display_today()
    return (
        f" The bank's {day.month}/{day.day} $800.00 line will be unexplained again on "
        "your statement screen."
    )


class TestTheButtonSaysWhatItDoes:
    """Undo payment, its question and the caption under the boxes."""

    def test_a_matched_card_line_is_named_and_posted_back(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The question and the caption name the Visa's line; the button posts its id."""
        card, row = _on_the_card(seed_user, seed_periods_today)
        line = _matched_on_the_card(seed_user, card, row)
        day = display_today()

        html = _popover(auth_client, row.id)
        button = undo_button(html)

        assert button.words == "Undo payment"
        assert button.question == _question() + _frees()
        assert button.values["shown_lines"] == str(line.id)
        assert _bank_lines_said(html) == [
            f"From the bank's {day.month}/{day.day} $800.00 line. To change these, undo the "
            "match first. Another account unmatches it."
        ]

    def test_nothing_matched_names_no_line(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No match names the payment: the question stops at the plan, and no line is posted."""
        _card, row = _on_the_card(seed_user, seed_periods_today)

        html = _popover(auth_client, row.id)
        button = undo_button(html)

        assert button.question == _question()
        assert button.values["shown_lines"] == ""
        assert not _bank_lines_said(html)

    def test_a_bill_that_lives_on_the_card_is_undone_the_same_way(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The Visa's own bill, matched: the same question, its line freed, still the Visa's."""
        card, row = _on_the_card(seed_user, seed_periods_today, account="card")
        line = _matched_on_the_card(seed_user, card, row)

        html = _popover(auth_client, row.id)
        button = undo_button(html)

        assert button.question == _question() + _frees()
        assert button.values["shown_lines"] == str(line.id)
        (caption,) = _bank_lines_said(html)
        assert caption.endswith("Another account unmatches it.")
        assert button.press(auth_client).status_code == 200
        after = _fresh(row.id)
        assert not events_of(after)
        assert after.account_id == card.id
        assert lines_explained_on(card.id) == set()


class TestARowOnTheCardCannotRecordNothing:
    """$0.00 typed in "Amount paid", with the page's own Save (task#5095)."""

    def _saved_at(self, auth_client, row_id, figure):
        """The page's Save with *figure* typed in its "Amount paid" box."""
        save = _the_save(_popover(auth_client, row_id))
        assert save["settled_amount"] == "800.00", "precondition: the box shows what it recorded"
        save["settled_amount"] = figure
        return auth_client.patch(f"/transactions/{row_id}", data=save)

    def _payments(self, row_id):
        """What happened on the row, as ``(account id, amount)``."""
        return [(one.side.account_id, one.amount) for one in events_of(_fresh(row_id))]

    def test_zero_is_refused_and_the_payment_stays_on_the_card(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """400 naming the undo, the $800.00 still on the Visa.

        Taken, it withdrew the payment, the one record of the card, and the
        next figure typed left checking: an $80.00 row read checking $920.00
        and the Visa $0.00.
        """
        card, row = _on_the_card(seed_user, seed_periods_today)

        response = self._saved_at(auth_client, row.id, "0.00")

        assert response.status_code == 400
        assert (
            "Groceries is on Visa, so its amount cannot be $0.00. If nothing went "
            "on the card, undo the payment; if something did, type what it cost."
        ) in response.get_data(as_text=True)
        assert self._payments(row.id) == [(card.id, _EIGHT_HUNDRED)]

    def test_any_other_figure_corrects_it_on_the_card(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$0.01 typed: 200, one cent on the Visa."""
        card, row = _on_the_card(seed_user, seed_periods_today)

        assert self._saved_at(auth_client, row.id, "0.01").status_code == 200

        assert self._payments(row.id) == [(card.id, Decimal("0.01"))]

    def test_a_bill_that_lives_on_the_card_may_record_zero(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$0.00 withdraws its payment, and $80.00 typed next is on the Visa again, its own."""
        card, row = _on_the_card(seed_user, seed_periods_today, account="card")

        assert self._saved_at(auth_client, row.id, "0.00").status_code == 200
        assert self._payments(row.id) == EMPTY_LIST

        save = _the_save(_popover(auth_client, row.id))
        save["settled_amount"] = "80.00"
        assert auth_client.patch(f"/transactions/{row.id}", data=save).status_code == 200
        assert self._payments(row.id) == [(card.id, Decimal("80.00"))]


class TestThePageSaysWhatTheCardKeeps:
    """Where the payoff already sent the money: in the question, and under the boxes."""

    def test_a_payoff_marked_paid_says_the_card_keeps_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Without the Groceries' payment the Visa holds 0 + 800 = $800.00, said for both acts."""
        _card, row = _paid_off_on_the_card(auth_client, seed_user, seed_periods_today)

        html = _popover(auth_client, row.id)

        assert undo_button(html).question == (
            _question(payment_of(row).happened_on) + " Visa will be $800.00 in credit."
        )
        assert _under(html, f"left-in-credit-{row.id}") == (
            "Without this payment Visa is $800.00 in credit."
        )

    @pytest.mark.parametrize("matched", [False, True])
    def test_the_press_leaves_the_card_holding_that_figure(
        self, auth_client, seed_user, seed_periods_today, matched,
    ):
        """Undo pressed: the Visa reads the question's $800.00, its payoff kept.

        Matched, the question names the line last and the press frees it, which
        moves nothing: the card's balance reads no match
        (``cash_ledger.walk_cash_ledger`` walks movements, assertions and the
        opening).
        """
        card, row = _paid_off_on_the_card(auth_client, seed_user, seed_periods_today)
        line = _matched_on_the_card(seed_user, card, row) if matched else None
        button = undo_button(_popover(auth_client, row.id))
        assert button.question.endswith(
            " Visa will be $800.00 in credit." + (_frees() if matched else ""),
        )
        assert button.values["shown_lines"] == (str(line.id) if matched else "")

        assert button.press(auth_client).status_code == 200

        assert lines_explained_on(card.id) == set()
        assert _card_today(seed_user, card) == _EIGHT_HUNDRED

    def test_the_cards_own_bill_says_it_for_a_move_and_not_for_an_undo(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The Visa's own $800.00 bill: undone it is the Visa's to pay again, -800 + 800 = 0."""
        card, row = _paid_off_on_the_card(
            auth_client, seed_user, seed_periods_today, lives_there=True,
        )

        html = _popover(auth_client, row.id)
        button = undo_button(html)

        assert _under(html, f"left-in-credit-{row.id}") == (
            "Without this payment Visa is $800.00 in credit."
        )
        assert button.question == _question(payment_of(row).happened_on)
        assert button.press(auth_client).status_code == 200
        assert _card_today(seed_user, card) == Decimal("0.00")


class TestTheUndoPress:
    """The Undo button pressed on a row on the card."""

    def test_the_press_takes_the_row_off_the_card(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """200: Projected, the payment gone, and the cell offers the Paid tick."""
        _card, row = _on_the_card(seed_user, seed_periods_today)

        response = undo_button(_popover(auth_client, row.id)).press(auth_client)

        assert response.status_code == 200
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.PROJECTED)
        assert after.closed_on is None
        assert not events_of(after)
        body = response.get_data(as_text=True)
        assert "st-credit" not in body
        assert "paybtn" in body

    def test_naming_the_line_frees_it(self, auth_client, seed_user, seed_periods_today):
        """The line posted back: 200, the match withdrawn, the payment gone."""
        card, row = _on_the_card(seed_user, seed_periods_today)
        _matched_on_the_card(seed_user, card, row)

        response = undo_button(_popover(auth_client, row.id)).press(auth_client)

        assert response.status_code == 200
        assert lines_explained_on(card.id) == set()
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.PROJECTED)
        assert not events_of(after)

    def test_a_page_drawn_before_the_match_is_refused_and_moves_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Matched in another tab since: refused for the line it did not name, nothing moved.

        A match writes nothing on the payment (step#7252), so the page is out of date only in
        what it says of the bank.
        """
        card, row = _on_the_card(seed_user, seed_periods_today)
        stale = undo_button(_popover(auth_client, row.id))
        line = _matched_on_the_card(seed_user, card, row)

        response = stale.press(auth_client)

        assert response.status_code == 400
        assert "this page did not mention" in response.get_data(as_text=True)
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.DONE)
        assert [one.side.account_id for one in events_of(after)] == [card.id]
        assert lines_explained_on(card.id) == {line.id}

    def test_a_press_naming_no_line_is_redrawn_and_the_second_goes_ahead(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The line left out: nothing moved, the page redrawn naming it, and its button works."""
        card, row = _on_the_card(seed_user, seed_periods_today)
        line = _matched_on_the_card(seed_user, card, row)
        button = undo_button(_popover(auth_client, row.id))
        button.values["shown_lines"] = ""

        response = button.press(auth_client)

        redrawn = response.get_data(as_text=True)
        assert response.status_code == 400
        assert response.headers["HX-Retarget"] == f"#txn-full-edit-{row.id}"
        assert "this page did not mention" in redrawn
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.DONE)
        assert [one.side.account_id for one in events_of(after)] == [card.id]
        assert lines_explained_on(card.id) == {line.id}

        fresh = undo_button(redrawn)
        assert fresh.values["shown_lines"] == str(line.id)
        assert fresh.press(auth_client).status_code == 200
        assert not events_of(_fresh(row.id))

    def test_a_page_naming_a_line_released_since_is_refused_and_logs_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The page named the Visa's line; another tab undid the match: refused, unlogged.

        The undo itself frees nothing now, so it runs and owes its
        ``credit_unmarked`` to the press, which then refuses the page for
        naming a line it no longer frees (ruling R-CC127): the row stays Paid
        on the card and no event says it was taken off.
        """
        card, row = _on_the_card(seed_user, seed_periods_today)
        _matched_on_the_card(seed_user, card, row)
        stale = undo_button(_popover(auth_client, row.id))
        (act,) = accepted_acts(seed_user, card)
        release_match(act.match_id, seed_user["user"].id, card.id)
        db.session.commit()

        with LogCapture("app.services.status_seam._covering") as cap:
            response = stale.press(auth_client)

        assert "Nothing was saved" in response.get_data(as_text=True)
        assert cap.find(EVT_CREDIT_UNMARKED) is None
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.DONE)
        assert [one.side.account_id for one in events_of(after)] == [card.id]


class TestAPageDrawnBeforeTheButton:
    """An open page from before task#6502, whose Status box posts Projected with its Save."""

    def test_its_save_takes_the_row_off_the_card(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Status = Projected: 200, Projected, the payment gone, the match withdrawn."""
        card, row = _on_the_card(seed_user, seed_periods_today)
        _matched_on_the_card(seed_user, card, row)
        payload = _the_save(_popover(auth_client, row.id))
        assert "status_id" not in payload, "the page of today posts none"
        payload["status_id"] = str(_status(StatusEnum.PROJECTED))

        response = auth_client.patch(f"/transactions/{row.id}", data=payload)

        assert response.status_code == 200
        after = _fresh(row.id)
        assert after.status_id == _status(StatusEnum.PROJECTED)
        assert after.closed_on is None
        assert not events_of(after)
        assert lines_explained_on(card.id) == set()
