"""A bank's card-payment line is one row on the card's payment: N-311 re-measured.

Plan step **credit_card:CC-6**, its task#4120, finding#1311 (**N-311**).
The finding was measured on 2026-08-16, on the old Credit workflow: it booked one
payback row per card purchase and settled them in batches, while the bank shows one
ACH per real payment, so only 1 of 9 bank card payments had a set of rows summing
to it.  On the card's payment each real payment is one row: the payoff row each
payday at the card's worked-out figure, that row typed over, or an extra payment
beside it.  So each case draws the account's Reconcile page as a browser asks for
it, reads the one row the page proposes for each bank line, presses Apply with
each card's OK ticked, and reads what each row settled at.

**The money**, unless a case says otherwise: $500.00 charged to the Visa on Jan 5
and recorded, and its everything-on-the-card payment from checking each payday, so
Jan 16's row asks $500.00 and Jan 30's $0.00.  **The clock is Feb 2, 2026**, after
every bank line.  **Both statements show the payment**: checking's as money
leaving, the card's as money arriving, each against one leg of the one row.

**A line SECU files as a card payment is proposed its transfer like any line**
(ruling#5257, step#5047): ruling bank_import:R-HQ parked it on the Transfers tab, as
money paid to an account the owner holds, until then, and it is parked there now
only where the app suggests no transfer for it
(:class:`TestALineTheBankFilesAsACardPayment`, rewritten by ruling#5705).
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import time_machine

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import statement_match
from app.services.statement_match import RowKind
from tests._card_charges import post_charge
from tests._card_payments import (
    one_off_payment,
    payment_due,
    type_over_payment,
    worked_out_payment,
)
from tests._card_terms import a_visa
from tests._events import event_of
from tests._statement_forms import pressing, reconcile_form_fields
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._not_in_the_balance import says_it_is_not_in
from tests.test_routes._reconcile_page import (
    CARD_PAYMENT,
    press_apply,
    reconcile_page,
    reconcile_url,
)

_FEB_2 = datetime(2026, 2, 2, 17, 0, tzinfo=timezone.utc)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_30 = date(2026, 1, 30)


@pytest.fixture(name="read_on_feb_2", autouse=True)
def _read_on_feb_2():
    """Hold both clocks at Feb 2, 2026, after every bank line a case records."""
    with time_machine.travel(_FEB_2, tick=False):
        yield


@pytest.fixture(name="template")
def _template(seed_user, seed_periods):
    """$500.00 recorded on the Visa Jan 5, and its payment each payday."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
    return worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)


@dataclass(frozen=True)
class _Statement:
    """One account's statement, and the sign its bank gives a payment to the card.

    Attributes:
        account: The account whose statement it is.
        sign: ``-1`` on checking, the money leaving; ``1`` on the card, the money
            arriving.
    """

    account: Account
    sign: Decimal

    def shows(self, seed_user, payments):
        """Record the bank's line for each ``(figure, posted_on)`` in *payments*.

        Returns:
            The recorded lines, in *payments*' order, committed.
        """
        statement = an_import(seed_user, account=self.account)
        lines = [
            a_bank_line(
                seed_user, statement,
                amount=str(self.sign * Decimal(figure)), posted_on=posted_on,
                description="ACH VISA ONLINE PMT", sequence_in_group=index,
            )
            for index, (figure, posted_on) in enumerate(payments)
        ]
        db.session.commit()
        return lines


@pytest.fixture(name="statement", params=("checking", "card"))
def _statement(request, seed_user, template):
    """Checking's statement, or the card's: each case runs on both."""
    if request.param == "checking":
        return _Statement(account=seed_user["account"], sign=Decimal("-1"))
    return _Statement(
        account=db.session.get(Account, template.newest_to_account_id), sign=Decimal("1"),
    )


def _the_page(auth_client, account):
    """Return *account*'s Reconcile page, as a browser first draws it."""
    response = auth_client.get(reconcile_url(account.id))
    assert response.status_code == 200, response.status_code
    return response.get_data(as_text=True)


def _proposed(page, line):
    """Return the rows *page* proposes for *line*, read off its card's own fields.

    An unopened card carries its proposal's rows as the hidden ``rows-<line>``
    fields its OK submits, so these are what Apply books the line against.
    """
    return [
        statement_match.ReviewedRow.from_token(value)
        for name, value in reconcile_form_fields(page)
        if name == f"rows-{line.id}"
    ]


def _apply_all(auth_client, seed_user, statement, page, lines):
    """Press every card *lines* name on *page*, then Apply once.

    Returns:
        The response, its status graded with its body in the message.
    """
    fields = reconcile_form_fields(page)
    for line in lines:
        fields = pressing(fields, line.id)
    applied = press_apply(auth_client, seed_user, fields, page, account=statement.account)
    assert applied.status_code == 200, applied.get_data(as_text=True)
    return applied


def _settled_figure(row):
    """Return what *row* settled at, read fresh."""
    db.session.expire_all()
    return event_of(db.session.get(Transfer, row.id)).amount


class TestEachPaymentIsOneRow:
    """Each bank line is proposed with the one row that is that payment, and books it.

    The existing route case
    (``test_a_worked_out_payment_at_each_door.TestTheScreensThatReadThePass``)
    opens a payoff row's card on checking and ticks the one row its pane offers;
    these read the proposal the unopened card carries instead, which is the
    pairing N-311 measured, on both statements and for each shape a real payment
    takes.
    """

    def test_the_payoff_row_at_its_worked_out_figure(
        self, auth_client, seed_user, template, statement,
    ):
        """One $500.00 line, proposed with Jan 16's row at its worked-out $500.00.

        Jan 16's row asks what the card owed at the end of Jan 15, $500.00;
        Jan 30's asks 500 - 500 = $0.00 and is proposed for nothing.
        """
        payoff = payment_due(template, _JAN_16)
        (line,) = statement.shows(seed_user, [("500.00", _JAN_16)])
        page = _the_page(auth_client, statement.account)

        assert [
            (row.subject, row.cash_amount) for row in _proposed(page, line)
        ] == [((RowKind.LEG, payoff.id), statement.sign * Decimal("500.00"))]

        _apply_all(auth_client, seed_user, statement, page, [line])

        assert _settled_figure(payoff) == Decimal("500.00")

    def test_a_typed_over_row_and_the_next_that_picks_up_the_rest(
        self, auth_client, seed_user, template, statement,
    ):
        """$300.00 typed over Jan 16's $500.00: two lines, $300.00 and $200.00, two rows.

        Typed over, Jan 16's row is the owner's $300.00; Jan 30's asks what the card
        owed at the end of Jan 29 less the $300.00 not yet inside it, 500 - 300 =
        $200.00.  The bank shows each payment as it was sent.
        """
        typed = payment_due(template, _JAN_16)
        type_over_payment(typed, "300.00")
        says_it_is_not_in(auth_client, typed)
        rest = payment_due(template, _JAN_30)
        lines = statement.shows(
            seed_user, [("300.00", _JAN_16), ("200.00", _JAN_30)],
        )
        page = _the_page(auth_client, statement.account)

        assert [
            [(row.subject, row.cash_amount) for row in _proposed(page, line)]
            for line in lines
        ] == [
            [((RowKind.LEG, typed.id), statement.sign * Decimal("300.00"))],
            [((RowKind.LEG, rest.id), statement.sign * Decimal("200.00"))],
        ]

        _apply_all(auth_client, seed_user, statement, page, lines)

        assert (_settled_figure(typed), _settled_figure(rest)) == (
            Decimal("300.00"), Decimal("200.00"),
        )

    def test_an_extra_beside_the_payoff_row_in_one_paycheck(
        self, auth_client, seed_user, seed_periods, template, statement,
    ):
        """$100.00 extra dated Jan 20 beside Jan 16's row: two lines, $400.00 and $100.00.

        A row repeating each payday counts money dated anywhere in its own
        paycheck, so Jan 16's row asks 500 - 100 = $400.00, and the two together
        are what the card owed.  Each line is proposed with its own row, never the
        two rows as a group against one line.
        """
        payoff = payment_due(template, _JAN_16)
        extra = one_off_payment(
            seed_user, db.session.get(Account, template.newest_to_account_id),
            seed_periods[1], "100.00", _JAN_20,
        )
        says_it_is_not_in(auth_client, extra)
        lines = statement.shows(
            seed_user, [("400.00", _JAN_16), ("100.00", _JAN_20)],
        )
        page = _the_page(auth_client, statement.account)

        assert [
            [(row.subject, row.cash_amount) for row in _proposed(page, line)]
            for line in lines
        ] == [
            [((RowKind.LEG, payoff.id), statement.sign * Decimal("400.00"))],
            [((RowKind.LEG, extra.id), statement.sign * Decimal("100.00"))],
        ]

        _apply_all(auth_client, seed_user, statement, page, lines)

        assert (_settled_figure(payoff), _settled_figure(extra)) == (
            Decimal("400.00"), Decimal("100.00"),
        )


class TestALineTheBankFilesAsACardPayment:
    """SECU's own card-payment line on checking: proposed the one row, and booked by its OK.

    SECU files a card payment under ``Financial Services/Credit Card Payment``,
    and ruling bank_import:R-HQ held such a line on the Transfers tab rather than
    proposing it, as money paid to an account the owner holds
    (``statement_match._bars.is_a_holding_state``).  Ruling#5257 (step#5047) gives
    it to the proposer: where the app holds its transfer it is suggested that
    transfer's side like any line, and only one with nothing to match stays on the
    Transfers tab.  Ruling#5705 rewrote this case from the hold to that: the line
    leaves the Transfers tab, its unopened card carries the one row, and its OK
    books it.  Whether the category list the hold reads goes once the card's
    payment is a transfer stays the cutover's (finding#1292, N-337, and
    question#2424, both owned by credit_card:CC-7, step#1034).
    """

    def test_it_is_proposed_the_payoff_row_and_booked_by_its_ok(
        self, auth_client, seed_user, template,
    ):
        """A -$500.00 card-payment line: off Transfers, proposed Jan 16's row, booked."""
        payoff = payment_due(template, _JAN_16)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-500.00", posted_on=_JAN_16,
            description="ACH VISA ONLINE PMT", merchant="Visa",
            source_category=CARD_PAYMENT,
        )
        db.session.commit()

        parked = reconcile_page(auth_client, seed_user, "transfers")
        assert f'id="rec-card-{line.id}"' not in parked, "the line is on Transfers"

        page = _the_page(auth_client, seed_user["account"])
        assert [
            (row.subject, row.cash_amount) for row in _proposed(page, line)
        ] == [((RowKind.LEG, payoff.id), Decimal("-500.00"))]

        checking = _Statement(account=seed_user["account"], sign=Decimal("-1"))
        _apply_all(auth_client, seed_user, checking, page, [line])

        assert _settled_figure(payoff) == Decimal("500.00")
