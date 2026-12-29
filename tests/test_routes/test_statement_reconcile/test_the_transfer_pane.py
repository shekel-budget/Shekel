"""The Transfer pane: the account it names, what it asks, and the press.

task#5274 of step#5047 (ruling#5048).  The door's own cases are
``test_services/test_statement_match/test_transfer``; what only a render and a
browser's own submission can grade is here: which accounts the picker offers,
what picking one draws beneath it (the transfers the line may already be, a
loan's month), and that the bytes the page and that fragment emit make the
transfer the pane describes.
"""

import html
import logging
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import Verb
from app.services.statement_match._verbs import (
    TRANSFER_SHUT_BY_A_PROPOSAL,
    TRANSFER_SHUT_NO_OTHER_END,
)
from app.utils.dates import display_today
from app.utils.log_events import EVT_STATEMENT_BATCH_APPLIED
from tests._empty import EMPTY_LIST
from tests._events import matches
from tests._made_transfers import (
    MOVED,
    a_card,
    a_savings,
    a_savings_opening_after,
    a_transfer_line,
    other_books_refusal,
    transfers_of,
)
from tests._plans import day_of
from tests._statement_forms import reconcile_form_fields
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    last_covered_day,
    LoanSpec,
    transfer_amount,
)
from tests.test_routes._reconcile_page import choosing, press_apply, reconcile_page


#: The loan case's dates (``test_transfer/test_into_a_loan.py``'s worked
#: figures): January paid, $400.00 leaving Checking on February 19, three
#: days before February's due day, so extra toward principal is offered too.
JANUARY = date(2026, 1, 22)
FEBRUARY = date(2026, 2, 22)
BANK_DAY = date(2026, 2, 19)


def _question_url(seed_user, line_id, account_id=None):
    """Return the Transfer pane's question route for *line_id*."""
    owner = account_id or seed_user["account"].id
    return (
        f"/accounts/{owner}/statements/reconcile/line/{line_id}/transfer"
    )


def _ask(client, seed_user, line, other_id, account_id=None):
    """Post the picker's change for *line* naming *other_id*, as htmx does."""
    return client.post(
        _question_url(seed_user, line.id, account_id),
        data={"csrf_token": "x", f"other_account-{line.id}": str(other_id)},
    )


def _options(page, line):
    """Return the ``(value, words)`` of every option in *line*'s picker."""
    start = page.index(f'name="other_account-{line.id}"')
    picker = page[start:page.index("</select>", start)]
    return [
        (chunk.split('"', 2)[1], chunk.split(">", 1)[1].split("<", 1)[0])
        for chunk in picker.split("<option value=")[1:]
    ]


def _pressed(page, line, other_id, pane=None):
    """Return the page's own fields with TRANSFER picked, *other_id* named and OK'd."""
    fields = reconcile_form_fields(page)
    if pane is not None:
        fields += reconcile_form_fields(pane)
    fields = choosing(fields, f"verb-{line.id}", Verb.TRANSFER.value)
    fields = choosing(fields, f"other_account-{line.id}", str(other_id))
    return fields + [("ok", str(line.id))]


class TestThePickerOffersTheAccountsATransferMayName:
    """Every other account for money leaving, and no card or loan as a source."""

    def test_money_leaving_offers_every_other_account_with_none_picked(
        self, auth_client, seed_user,
    ):
        """Savings and the card, never Checking itself, opening on neither (R-HS)."""
        savings, card = a_savings(seed_user), a_card(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert "Which account did it go to?" in page
        assert sorted(_options(page, line)) == sorted([
            ("", "-- choose the account --"),
            (str(savings.id), savings.name),
            (str(card.id), card.name),
        ])
        assert '<option value="" selected>' in page

    def test_money_arriving_never_came_from_a_card_or_a_loan(self, auth_client, seed_user):
        """No transfer may leave either, so only Savings is offered."""
        savings = a_savings(seed_user)
        a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert "Which account did it come from?" in page
        assert _options(page, line) == [
            ("", "-- choose the account --"), (str(savings.id), savings.name),
        ]

    def test_a_line_the_app_suggests_a_row_for_is_shut_and_asks_nothing(
        self, auth_client, seed_user,
    ):
        """A transfer making it twice would count the money twice: MATCH it."""
        savings = a_savings(seed_user)
        create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=MOVED,
            due_date=day_of(seed_user, 5),
        )
        line = a_transfer_line(seed_user)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert TRANSFER_SHUT_BY_A_PROPOSAL.split("  ", 1)[0] in page
        assert f'name="other_account-{line.id}"' not in page
        assert _ask(auth_client, seed_user, line, savings.id).status_code == 404


class TestWhatPickingAnAccountAsks:
    """The question route: nothing, the held rows, a loan's month, or a refusal."""

    def test_no_account_picked_draws_nothing(self, auth_client, seed_user):
        """The placeholder option clears what an earlier pick drew."""
        a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()

        response = _ask(auth_client, seed_user, line, "")

        assert response.status_code == 200
        assert response.get_data(as_text=True).strip() == ""

    def test_an_account_with_no_transfer_near_asks_nothing(self, auth_client, seed_user):
        """Savings is not a loan and holds nothing the line could be."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()

        response = _ask(auth_client, seed_user, line, savings.id)

        assert response.status_code == 200
        assert response.get_data(as_text=True).strip() == ""

    def test_a_transfer_the_line_may_already_be_is_asked_about(self, auth_client, seed_user):
        """$450.00 planned to Savings near the day, and the bank shows $500.00."""
        savings = a_savings(seed_user)
        create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("450.00"),
            due_date=day_of(seed_user, 5),
        )
        line = a_transfer_line(seed_user)
        db.session.commit()

        response = _ask(auth_client, seed_user, line, savings.id)
        pane = response.get_data(as_text=True)

        assert response.status_code == 200
        assert f'name="transfer_separate-{line.id}"' in pane
        assert "This is a separate transfer, not any of those rows." in pane

    def test_an_account_no_transfer_may_leave_is_refused_in_its_words(
        self, auth_client, seed_user,
    ):
        """Crafted: the picker never offers the card for money arriving."""
        # Savings opens the tab (task#5698: a shut line has no pane, 404).
        a_savings(seed_user)
        card = a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        response = _ask(auth_client, seed_user, line, card.id)

        assert response.status_code == 400
        assert "Cannot transfer money out of a credit card" in (
            response.get_data(as_text=True)
        )

    def test_another_owners_account_is_not_found(self, auth_client, seed_user, seed_second_user):
        """Its id answers as an account since deleted would: 404."""
        line = a_transfer_line(seed_user)
        db.session.commit()

        response = _ask(
            auth_client, seed_user, line, seed_second_user["account"].id,
        )

        assert response.status_code == 404

    def test_another_owners_line_is_not_found(
        self, second_auth_client, seed_user, seed_second_user,
    ):
        """The first owner's line, asked about from the second's session.

        The URL routes (the cases above answer 200 on it), so this 404 is the
        ownership check's, not the URL map's.
        """
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()

        assert _ask(
            second_auth_client, seed_user, line, savings.id,
        ).status_code == 404
        assert _ask(
            second_auth_client, seed_user, line, savings.id,
            account_id=seed_second_user["account"].id,
        ).status_code == 404


class TestThePressFromThePagesOwnBytes:
    """What a browser submits makes the transfer the pane describes."""

    def test_it_makes_the_transfer_settled_and_matches_the_line(self, auth_client, seed_user):
        """$500.00 from Checking to Savings, settled, the line matched to it."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)

        response = press_apply(
            auth_client, seed_user, _pressed(page, line, savings.id), page,
        )

        assert response.status_code == 200
        assert "1 bank line(s) recorded as a transfer" in (
            response.get_data(as_text=True)
        )
        (transfer,) = transfers_of(seed_user)
        assert transfer.from_account_id == seed_user["account"].id
        assert transfer.to_account_id == savings.id
        assert transfer_amount(transfer) == MOVED
        assert transfer.status.is_settled
        assert len(matches()) == 1

    def test_the_pass_is_logged_as_one_item_and_one_transfer(self, auth_client, seed_user, caplog):
        """The audit trail counts the press among the pass's acts and as a transfer.

        ``_statement_doors.submitted_item_count`` counts every kind the
        pass loaded and ``outcome_counts`` every count the outcome holds;
        a pass of one TRANSFER is one item and one transfer, nothing else.
        """
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)

        with caplog.at_level(logging.INFO):
            response = press_apply(
                auth_client, seed_user, _pressed(page, line, savings.id), page,
            )

        assert response.status_code == 200
        (record,) = [
            record for record in caplog.records
            if getattr(record, "event", None) == EVT_STATEMENT_BATCH_APPLIED
        ]
        assert (record.item_count, record.transferred_count) == (1, 1)
        assert (
            record.applied_count, record.refused_count,
            record.recorded_count, record.deposited_count,
            record.skipped_count, record.residual_count,
        ) == (1, 0, 0, 0, 0, 0)

    def test_with_no_account_picked_it_writes_nothing(self, auth_client, seed_user):
        """An OK on a pane with nothing chosen records nothing, as on ADD."""
        a_savings(seed_user)
        line = a_transfer_line(seed_user)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)

        response = press_apply(auth_client, seed_user, _pressed(page, line, ""), page)

        assert response.status_code == 200
        assert transfers_of(seed_user) == EMPTY_LIST
        assert not matches()

    def test_unanswered_it_is_refused_and_ticked_separate_it_is_made(self, auth_client, seed_user):
        """The $450.00 planned transfer is asked about, and the answer is read.

        Ticked, the line is a second transfer: $450.00 + $500.00 = $950.00
        leaves Checking (ruling#5258's worked case).
        """
        savings = a_savings(seed_user)
        create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("450.00"),
            due_date=day_of(seed_user, 5),
        )
        line = a_transfer_line(seed_user)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)
        pane = _ask(
            auth_client, seed_user, line, savings.id,
        ).get_data(as_text=True)
        fields = _pressed(page, line, savings.id, pane)

        refused = press_apply(auth_client, seed_user, fields, page, pane=pane)
        # A refused line is one entry of the pass's receipt, not the request's
        # failure: the page answers 200 and names it, and writes nothing.
        assert refused.status_code == 200
        said = " ".join(refused.get_data(as_text=True).split())
        assert "0 applied, 1 refused" in said
        assert "was not made a transfer" in said
        assert "say it is separate from all of them" in said
        assert len(transfers_of(seed_user)) == 1

        (separate,) = _separate_boxes(pane, line)
        made = press_apply(
            auth_client, seed_user, fields + [separate], page, pane=pane,
        )
        assert made.status_code == 200
        # The planned $450.00 stays, and the bank's $500.00 is a second one.
        assert sorted(transfer_amount(t) for t in transfers_of(seed_user)) == [
            Decimal("450.00"), MOVED,
        ]

    @pytest.mark.parametrize("answer,due", (
        (None, FEBRUARY), ("principal", BANK_DAY),
    ))
    def test_into_a_loan_the_month_the_pane_asks_is_the_month_it_pays(
        self, auth_client, seed_user, seed_periods, answer, due,
    ):
        """February arrives chosen; Extra toward principal is due on the bank's day.

        *answer* ``None`` presses what the pane drew chosen.
        """
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Car Loan", principal=Decimal("20300.00"), rate=Decimal("0.06000"), term=60,
                origination_date=date(2025, 12, 22), payment_day=22,
            ),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], loan, seed_periods[1],
            amount=Decimal("401.50"), settled_on=JANUARY, due_date=JANUARY,
        )
        line = a_transfer_line(seed_user, amount="-400.00", posted_on=BANK_DAY)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)
        pane = _ask(auth_client, seed_user, line, loan.id).get_data(as_text=True)

        assert f'value="{FEBRUARY.isoformat()}" checked' in " ".join(pane.split())
        assert "Extra toward principal" in pane
        fields = _pressed(page, line, loan.id, pane)
        if answer is not None:
            fields = choosing(fields, f"loan_month-{line.id}", answer)
        response = press_apply(auth_client, seed_user, fields, page, pane=pane)

        assert response.status_code == 200
        (_january, paid) = transfers_of(seed_user)
        assert paid.to_account_id == loan.id
        assert transfer_amount(paid) == Decimal("400.00")
        assert paid.due_date == due



def _said(document):
    """Return *document* as the owner reads it: unescaped, its whitespace one space."""
    return " ".join(html.unescape(document).split())


def _first_box_of(document, element_id):
    """Return what *document* draws inside *element_id* up to its first closing div.

    The question element holds either nothing, so its own ``</div>`` comes
    first, or the refusal's alert, whose sentence closes the first ``div``
    inside it: so a sentence found here is the one drawn under the picker,
    never the receipt's copy above the cards.
    """
    start = document.index(f'id="{element_id}"')
    return _said(document[start:].split("</div>", 1)[0])


class TestALineTheDoorRefusesWhateverIsPickedHasNoPane:
    """task#5698: shut in the door's own words, no picker, and no question to ask."""

    def test_a_line_the_bank_posts_after_today(self, auth_client, seed_user):
        """A pending item three days out: nothing has moved to record."""
        savings = a_savings(seed_user)
        day = display_today() + timedelta(days=3)
        line = a_transfer_line(seed_user, posted_on=day)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert _said(
            f"Your bank posts this line on {day.isoformat()}, which has not "
            "happened yet.  A row records the day its money moved, so there "
            "is nothing to record until then."
        ) in _said(page)
        assert f'name="other_account-{line.id}"' not in page
        assert _ask(auth_client, seed_user, line, savings.id).status_code == 404

    def test_a_line_no_saved_paycheck_holds(self, auth_client, seed_user):
        """400 days past the last saved paycheck, and before today."""
        savings = a_savings(seed_user)
        beyond = last_covered_day(seed_user["bootstrap_period"]) + timedelta(
            days=400,
        )
        assert beyond < display_today()
        line = a_transfer_line(seed_user, posted_on=beyond)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert _said(
            f"No pay period covers {beyond.isoformat()}, so there is no "
            "budget for this transfer to belong to.  Extend your pay schedule "
            "to cover that day first."
        ) in _said(page)
        assert f'name="other_account-{line.id}"' not in page
        assert _ask(auth_client, seed_user, line, savings.id).status_code == 404

    def test_a_line_no_account_of_the_owners_could_have_sent(self, auth_client, seed_user):
        """$500.00 into Checking, and the only other account is a card.

        No transfer may leave a card, so nothing can be picked; the card's
        id, crafted, asks of a line with no pane.  Where Savings makes the
        tab open, the same crafted id is the door's 400 in its own words
        (``TestWhatPickingAnAccountAsks``).
        """
        card = a_card(seed_user)
        line = a_transfer_line(seed_user, amount=str(MOVED))
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert _said(TRANSFER_SHUT_NO_OTHER_END) in _said(page)
        assert f'name="other_account-{line.id}"' not in page
        assert _ask(auth_client, seed_user, line, card.id).status_code == 404


class TestAnAccountWhoseBooksStartAfterTheLine:
    """task#5698: picking it says why it cannot be that one, before Apply."""

    @staticmethod
    def _rainy_day_opening_after(seed_user):
        """Return Savings opening the day after the line, the line, and the sentence."""
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.commit()
        return savings, line, other_books_refusal(day, opened)

    def test_picking_it_draws_the_doors_refusal(self, auth_client, seed_user):
        """A 400 the pane swaps in, with no *Nothing was changed.*: nothing was pressed."""
        savings, line, sentence = self._rainy_day_opening_after(seed_user)

        response = _ask(auth_client, seed_user, line, savings.id)
        drawn = _said(response.get_data(as_text=True))

        assert response.status_code == 400
        assert _said(sentence) in drawn
        assert "Nothing was changed" not in drawn

    def test_a_press_naming_it_comes_back_with_the_refusal_under_the_picker(
        self, auth_client, seed_user,
    ):
        """The press is refused, and the card comes back on Rainy Day, refused.

        The page drawn after the press asks the same question of the same
        account (task#5524), so it draws the same refusal there, and the
        page answers rather than failing.
        """
        savings, line, sentence = self._rainy_day_opening_after(seed_user)
        page = reconcile_page(auth_client, seed_user)

        response = press_apply(
            auth_client, seed_user, _pressed(page, line, savings.id), page,
        )
        answer = response.get_data(as_text=True)

        assert response.status_code == 200
        assert "0 applied, 1 refused" in _said(answer)
        assert f'<option value="{savings.id}" selected>' in answer
        assert _said(sentence) in _first_box_of(
            answer, f"transfer-question-{line.id}",
        )
        assert transfers_of(seed_user) == EMPTY_LIST

def _separate_boxes(pane, line):
    """Return the ``(name, value)`` of *line*'s separate box in *pane*, ticked."""
    marker = f'name="transfer_separate-{line.id}"'
    start = pane.index(marker)
    value = pane[start:].split('value="', 1)[1].split('"', 1)[0]
    return [(f"transfer_separate-{line.id}", value)]
