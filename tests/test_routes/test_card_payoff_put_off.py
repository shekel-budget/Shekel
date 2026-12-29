"""
Shekel Budget App -- a card's payment carried or moved to a later paycheck is put off

Plan step **credit_card:CC-6**, its task#4807 (**ruling#4909** and **ruling#4910**,
option A of each).  The payoff row asks for what the card owes when its paycheck starts, so
its figure is the paycheck's and a later paycheck has a row of its own.  Carry Forward and
the popup's Pay Period therefore cancel the row, and each unpaid one before the paycheck
chosen, and that paycheck's own row asks.  Typed over, paid, cancelled or gone, that row
stays so and the rest waits for the next one nobody changed.  An earlier paycheck is
refused.  The window and the popup say all of it before the press.

**The failing control** (measured on card/1033 at f855955ec, the task's probe).  The row
moved, so Jan 30's paycheck held two: with $50 bought Jan 31, Jan 30's own asked $800.00 and
the carried one, dated Feb 1, the $50.00, and checking read $150.00 on Feb 12 where it
keeps $200.00 until Feb 13.

**The money unless a case says otherwise.**  The card closes on the 5th and falls due on the
27th.  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27, and the payoff row repeats on
each, paying the card's whole balance.  Checking opens at $1,000.00 and $800 goes on the card
Jan 10, in Jan 2's paycheck, so Jan 16's row asks $800.00 until it is put off.  **A case's
clock is its fixture's**, asked for ahead of ``auth_client``, because a login followed by a
travel back answers 302.
"""

from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.balance_at import BalanceContext
from app.services.carry_forward_service import (
    BLOCK_EARLIER_PAYCHECK,
    PLAN_KIND_PAYOFF,
    preview_carry_forward,
)
from app.utils.balance_predicates import is_projected
from app.utils.log_events import EVT_TRANSFER_UPDATED
from tests._card_charges import plan_charge
from tests._card_payments import (
    checking_and_card,
    payday_payoff,
    settle_payment,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._held_clock import held_at
from tests._recurring_items import monthly_transfer, price_read_at, row_answering
from tests._test_helpers import LogCapture
from tests.test_routes.test_card_repeating_row_moved import (
    _date_box,
    _regenerate,
    _rendered,
    _save,
)

_ZERO = Decimal("0.00")
_FIFTY = Decimal("50.00")
_EIGHT_HUNDRED = Decimal("800.00")
_A_THOUSAND = Decimal("1000.00")
_JAN_2 = date(2026, 1, 2)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_1 = date(2026, 2, 1)
_FEB_12 = date(2026, 2, 12)
_FEB_13 = date(2026, 2, 13)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)

_EARLIER = (
    "A card's payment can't move to an earlier paycheck. To pay the card sooner, type "
    "a bigger amount on that paycheck's payment, or add a one-time transfer to the card."
)
_ONLY_THE_MOVE = "amount, date or status can't change in the same save"


@pytest.fixture(name="on_feb_1")
def _on_feb_1():
    """Today is Feb 1, inside Jan 30's paycheck, which is what Carry Forward carries to."""
    with held_at(_FEB_1):
        yield


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck."""
    with held_at(_JAN_22):
        yield


def _owed(seed_user, seed_periods, *, bought_jan_31=True):
    """The module's card and its payoff rows, $50 bought Jan 31 unless told not to.

    Returns:
        The card and the payment's definition, committed.
    """
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_10)
    if bought_jan_31:
        plan_charge(seed_user, card, seed_periods[2], "50.00", _JAN_31)
    return card, payday_payoff(seed_user, card)


def _carry(client, period):
    """Press Carry Forward on *period* and read every row back."""
    response = client.post(f"/pay-periods/{period.id}/carry-forward", data={})
    db.session.expire_all()
    return response


def _window(client, period):
    """The Carry Forward window's words, their spacing as a reader sees it."""
    page = client.get(f"/pay-periods/{period.id}/carry-forward-preview")
    assert page.status_code == 200
    return " ".join(page.data.decode().replace("&#39;", "'").split())


def _is_cancelled_at_home(row, period, day):
    """Whether *row* is cancelled in *period*, its own paycheck, on its own date, unheld."""
    db.session.refresh(row)
    return (
        row.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
        and row.pay_period_id == period.id
        and (row.due_date, row.occurs_on) == (day, day)
        and row.is_override is False
    )


def _asking(payoff):
    """The paydays whose payoff row is still unpaid, in order."""
    return [
        row.occurs_on
        for row in db.session.query(Transfer).filter_by(
            transfer_template_id=payoff.id, is_deleted=False,
        ).order_by(Transfer.occurs_on)
        if is_projected(row)
    ]


def _checking(seed_user, card, as_of, *days):
    """What checking holds at the end of each of *days*, read at *as_of*."""
    return tuple(checking_and_card(seed_user, card, as_of, day)[0] for day in days)


class _Captions(HTMLParser):
    """The popup's Pay Period captions: ``{paycheck id: (words, whether it is hidden)}``."""

    def __init__(self):
        super().__init__()
        self.said = {}
        self._reading = None

    def handle_starttag(self, tag, attrs):
        """Open a caption where the element names the paycheck it is for."""
        named = dict(attrs)
        if "data-for-pay-period" in named:
            self._reading = int(named["data-for-pay-period"])
            self.said[self._reading] = ("", "hidden" in named)

    def handle_data(self, data):
        """Read the open caption's words."""
        if self._reading is not None:
            words, hidden = self.said[self._reading]
            self.said[self._reading] = (words + data, hidden)

    def handle_endtag(self, tag):
        """Close the open caption."""
        self._reading = None


def _captions(client, row):
    """What *row*'s popup says each paycheck would do, off the page it renders."""
    page = client.get(f"/transfers/{row.id}/full-edit")
    assert page.status_code == 200
    reader = _Captions()
    reader.feed(page.data.decode())
    return reader.said


class TestCarryForward:
    """ruling#4909: the paycheck carried to holds one payoff row, its own."""

    @pytest.mark.usefixtures("on_feb_1")
    @pytest.mark.parametrize("typed", [None, "300.00"], ids=["worked-out", "typed-over"])
    def test_the_paychecks_own_row_asks(
        self, auth_client, seed_user, seed_periods, typed,
    ):
        """Jan 16's carried on Feb 1: cancelled, Jan 30's asks $800.00 and Feb 13's $50.00.

        Checking is 1,000 - 800 = $200.00 through Feb 12 and 200 - 50 = $150.00 from Feb
        13.  Typed over at $300, Jan 16's is cancelled the same, its $300 with it.
        """
        card, payoff = _owed(seed_user, seed_periods)
        old = row_answering(payoff, _JAN_16)
        if typed is not None:
            # A figure typed raises the hold; the carry adds none of its own.
            type_over_payment(old, typed)

        assert _carry(auth_client, seed_periods[1]).status_code == 200

        assert old.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
        assert old.pay_period_id == seed_periods[1].id
        assert (old.due_date, old.occurs_on) == (_JAN_16, _JAN_16)
        assert old.is_override is (typed is not None)
        assert _asking(payoff)[:3] == [_JAN_2, _JAN_30, _FEB_13]
        assert price_read_at(row_answering(payoff, _JAN_30), _FEB_1) == _EIGHT_HUNDRED
        assert price_read_at(row_answering(payoff, _FEB_13), _FEB_1) == _FIFTY
        assert _checking(seed_user, card, _FEB_1, _FEB_12, _FEB_26) == (
            Decimal("200.00"), Decimal("150.00"),
        )

    @pytest.mark.usefixtures("on_feb_1")
    def test_an_unpaid_one_in_between_is_cancelled_with_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 2's carried on Feb 1 with Jan 16's unpaid: both cancelled, Jan 30's asks $800.00.

        Left unpaid, Jan 16's would ask the $800 and Jan 30's nothing, against the ruling's
        "the next paycheck's own payoff row asks for what is owed".
        """
        card, payoff = _owed(seed_user, seed_periods)

        said = _window(auth_client, seed_periods[0])
        assert _carry(auth_client, seed_periods[0]).status_code == 200

        assert "The Jan 2 and Jan 16 payments will be cancelled, not moved." in said
        assert _is_cancelled_at_home(row_answering(payoff, _JAN_2), seed_periods[0], _JAN_2)
        assert _is_cancelled_at_home(row_answering(payoff, _JAN_16), seed_periods[1], _JAN_16)
        assert _asking(payoff)[:2] == [_JAN_30, _FEB_13]
        assert price_read_at(row_answering(payoff, _JAN_30), _FEB_1) == _EIGHT_HUNDRED
        assert _checking(seed_user, card, _FEB_1, _FEB_12) == (Decimal("200.00"),)

    @pytest.mark.usefixtures("on_feb_1")
    @pytest.mark.parametrize(
        ("changed", "says", "waits", "until_feb_13"),
        [
            pytest.param(
                "typed",
                "The Jan 30 payment keeps the amount typed on it, and anything left "
                "waits for the Feb 13 payment.",
                "300.00", "500.00", id="typed",
            ),
            pytest.param(
                "paid",
                "The Jan 30 payment is already paid, so anything left waits for the "
                "Feb 13 payment.",
                "300.00", "500.00", id="paid",
            ),
            pytest.param(
                "cancelled",
                "The Jan 30 payment stays cancelled, so what the card owes waits for "
                "the Feb 13 payment.",
                "800.00", "1000.00", id="cancelled",
            ),
            pytest.param(
                "deleted",
                "The 01/30 - 02/12 paycheck has no payment to the card, so what the "
                "card owes waits for the Feb 13 payment.",
                "800.00", "1000.00", id="deleted",
            ),
        ],
    )
    def test_a_row_there_the_owner_changed_stays_and_the_rest_waits(
        self, auth_client, seed_user, seed_periods, changed, says, waits, until_feb_13,
    ):
        """Jan 30's own row typed or paid $500, cancelled or deleted: Feb 13's asks the rest.

        At $500: 800 - 500 = $300.00 waits, and checking holds 1,000 - 500 = $500.00 until
        Feb 13.  With none: the $800.00 waits and checking holds $1,000.00.  Either way
        Feb 13 leaves 1,000 - 800 = $200.00.
        """
        card, payoff = _owed(seed_user, seed_periods, bought_jan_31=False)
        own = row_answering(payoff, _JAN_30)
        if changed in ("typed", "paid"):
            type_over_payment(own, "500.00")
        if changed == "paid":
            settle_payment(own, _JAN_30)
        elif changed == "cancelled":
            transfer_service.update_transfer(
                own.id, own.user_id,
                status_id=ref_cache.status_id(StatusEnum.CANCELLED),
            )
        elif changed == "deleted":
            transfer_service.hide_transfer(own.id, own.user_id)
        db.session.commit()
        before = (own.status_id, own.is_deleted, own.version_id)

        said = _window(auth_client, seed_periods[1])
        assert _carry(auth_client, seed_periods[1]).status_code == 200

        assert says in said
        assert (own.status_id, own.is_deleted, own.version_id) == before
        assert _is_cancelled_at_home(row_answering(payoff, _JAN_16), seed_periods[1], _JAN_16)
        assert price_read_at(row_answering(payoff, _FEB_13), _FEB_1) == Decimal(waits)
        assert _checking(seed_user, card, _FEB_1, _FEB_12, _FEB_26) == (
            Decimal(until_feb_13), Decimal("200.00"),
        )

    @pytest.mark.usefixtures("on_feb_1")
    def test_the_rest_waits_for_the_first_row_nobody_changed(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 30's typed $500 and Feb 13's $100: the window names Feb 27's, which asks $200.00.

        800 - 500 - 100 = $200.00, the first later row still the card's to work out.
        """
        _, payoff = _owed(seed_user, seed_periods, bought_jan_31=False)
        type_over_payment(row_answering(payoff, _JAN_30), "500.00")
        type_over_payment(row_answering(payoff, _FEB_13), "100.00")

        said = _window(auth_client, seed_periods[1])
        assert _carry(auth_client, seed_periods[1]).status_code == 200

        assert (
            "The Jan 30 payment keeps the amount typed on it, and anything left waits "
            "for the Feb 27 payment."
        ) in said
        assert price_read_at(row_answering(payoff, _FEB_27), _FEB_1) == Decimal("200.00")

    @pytest.mark.usefixtures("on_feb_1")
    def test_the_window_says_so_and_writes_nothing(
        self, auth_client, seed_user, seed_periods,
    ):
        """The row under its own kind, what it cancels, what asks, and its own count."""
        _, payoff = _owed(seed_user, seed_periods)
        before = row_answering(payoff, _JAN_16).version_id

        said = _window(auth_client, seed_periods[1])
        preview = preview_carry_forward(
            seed_periods[1].id, seed_periods[2].id, seed_user["scenario"].id,
            balance_ctx=BalanceContext.build(seed_user["user"].id),
        )

        assert "Card payment" in said
        assert (
            "Put off this payment (<strong>$800.00</strong>)" in said
            or "Put off this payment ($800.00)" in said
        )
        assert (
            "until 01/30 - 02/12. The Jan 16 payment will be cancelled, not moved. The "
            "Jan 30 payment will ask for what the card owes then."
        ) in said
        assert "It will be dated" not in said
        assert "<strong>1</strong> card payment put off." in said
        assert [plan.kind for plan in preview.plans] == [PLAN_KIND_PAYOFF]
        assert (preview.payoff_count, preview.transfer_count) == (1, 0)
        assert preview.any_blocked is False
        db.session.expire_all()
        assert row_answering(payoff, _JAN_16).version_id == before
        assert _asking(payoff)[:3] == [_JAN_2, _JAN_16, _JAN_30]

    @pytest.mark.usefixtures("on_jan_22")
    def test_an_earlier_paycheck_blocks_the_batch(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 13's paycheck carried on Jan 22, to Jan 16's: blocked, the press writing nothing."""
        _, payoff = _owed(seed_user, seed_periods)
        before = _asking(payoff)

        said = _window(auth_client, seed_periods[3])
        preview = preview_carry_forward(
            seed_periods[3].id, seed_periods[1].id, seed_user["scenario"].id,
            balance_ctx=BalanceContext.build(seed_user["user"].id),
        )
        response = _carry(auth_client, seed_periods[3])

        assert _EARLIER in said
        assert [plan.block_reason_code for plan in preview.plans] == [BLOCK_EARLIER_PAYCHECK]
        assert (preview.any_blocked, preview.payoff_count) == (True, 0)
        assert response.status_code == 400
        assert response.data.decode() == _EARLIER
        assert _asking(payoff) == before
        assert row_answering(payoff, _FEB_13).pay_period_id == seed_periods[3].id

    @pytest.mark.usefixtures("on_feb_1")
    def test_a_later_pass_leaves_it_cancelled_and_adds_no_row(
        self, auth_client, seed_user, seed_periods,
    ):
        """Regenerated after the carry: Jan 16 holds its one cancelled row, Jan 30 one row."""
        _, payoff = _owed(seed_user, seed_periods)
        assert _carry(auth_client, seed_periods[1]).status_code == 200

        assert _regenerate(payoff, seed_user["scenario"].id) is None

        assert _is_cancelled_at_home(row_answering(payoff, _JAN_16), seed_periods[1], _JAN_16)
        assert db.session.query(Transfer).filter_by(
            transfer_template_id=payoff.id, pay_period_id=seed_periods[2].id,
        ).count() == 1
        assert price_read_at(row_answering(payoff, _JAN_30), _FEB_1) == _EIGHT_HUNDRED

    @pytest.mark.usefixtures("on_feb_1")
    def test_set_back_to_projected_every_figure_is_as_it_was(
        self, auth_client, seed_user, seed_periods,
    ):
        """Undone from the cancelled row's own popup: it asks $800.00 again, Jan 30's the $0.00."""
        card, payoff = _owed(seed_user, seed_periods)
        old, own = row_answering(payoff, _JAN_16), row_answering(payoff, _JAN_30)
        before = (price_read_at(old, _JAN_20), price_read_at(own, _JAN_20))
        assert before == (_EIGHT_HUNDRED, _ZERO)
        checking = _checking(seed_user, card, _JAN_20, _JAN_29, _FEB_12, _FEB_26)
        assert _carry(auth_client, seed_periods[1]).status_code == 200
        assert price_read_at(own, _JAN_20) == _EIGHT_HUNDRED

        response = _save(
            auth_client, old,
            status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        )

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert (price_read_at(old, _JAN_20), price_read_at(own, _JAN_20)) == before
        assert _checking(seed_user, card, _JAN_20, _JAN_29, _FEB_12, _FEB_26) == checking


class TestThePopup:
    """ruling#4910: the Pay Period box puts the payment off until the paycheck picked."""

    @pytest.mark.usefixtures("on_jan_22")
    def test_two_paychecks_ahead_it_cancels_the_one_between(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's moved to Feb 13's: its and Jan 30's cancelled, Feb 13's asks $850.00.

        800 + 50 = $850.00, so checking holds $1,000.00 until Feb 13 and 1,000 - 850 =
        $150.00 from it.  The grid reloads, three columns having changed.
        """
        card, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)

        response = _save(auth_client, row, pay_period_id=str(seed_periods[3].id))

        assert response.status_code == 200, response.data[:400]
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert _is_cancelled_at_home(row, seed_periods[1], _JAN_16)
        assert _is_cancelled_at_home(row_answering(payoff, _JAN_30), seed_periods[2], _JAN_30)
        assert _asking(payoff)[:3] == [_JAN_2, _FEB_13, _FEB_27]
        assert price_read_at(row_answering(payoff, _FEB_13), _JAN_22) == Decimal("850.00")
        assert _checking(seed_user, card, _JAN_22, _JAN_29, _FEB_12, _FEB_26) == (
            _A_THOUSAND, _A_THOUSAND, Decimal("150.00"),
        )

    @pytest.mark.usefixtures("on_jan_22")
    def test_one_paycheck_ahead_it_cancels_only_the_row_moved(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's moved to Jan 30's: Jan 30's asks the $800.00, Feb 13's the $50.00."""
        card, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)

        response = _save(auth_client, row, pay_period_id=str(seed_periods[2].id))

        assert response.status_code == 200, response.data[:400]
        assert _is_cancelled_at_home(row, seed_periods[1], _JAN_16)
        assert _asking(payoff)[:3] == [_JAN_2, _JAN_30, _FEB_13]
        assert price_read_at(row_answering(payoff, _JAN_30), _JAN_22) == _EIGHT_HUNDRED
        assert price_read_at(row_answering(payoff, _FEB_13), _JAN_22) == _FIFTY
        assert _checking(seed_user, card, _JAN_22, _JAN_29, _FEB_12) == (
            _A_THOUSAND, Decimal("200.00"),
        )

    @pytest.mark.usefixtures("on_jan_22")
    def test_one_in_between_typed_over_goes_and_one_paid_stays(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's moved to Feb 27's, Jan 30's typed $300 and Feb 13's typed $100 and paid.

        Jan 30's is unpaid, so it is cancelled with its typed figure.  Feb 13's money has
        gone, so it stays paid, and the popup names only the two it cancels.
        """
        _, payoff = _owed(seed_user, seed_periods)
        type_over_payment(row_answering(payoff, _JAN_30), "300.00")
        paid = row_answering(payoff, _FEB_13)
        type_over_payment(paid, "100.00")
        settle_payment(paid, _JAN_20)
        row = row_answering(payoff, _JAN_16)

        words, _hidden = _captions(auth_client, row)[seed_periods[4].id]
        response = _save(auth_client, row, pay_period_id=str(seed_periods[4].id))

        assert response.status_code == 200, response.data[:400]
        assert words.startswith("The Jan 16 and Jan 30 payments will be cancelled, not moved.")
        db.session.expire_all()
        assert _asking(payoff)[:2] == [_JAN_2, _FEB_27]
        assert paid.status_id == ref_cache.status_id(StatusEnum.DONE)

    @pytest.mark.usefixtures("on_jan_22")
    def test_each_row_it_cancels_is_logged(self, auth_client, seed_user, seed_periods):
        """Jan 16's moved to Feb 13's: one update event for it and one for Jan 30's."""
        _, payoff = _owed(seed_user, seed_periods)
        rows = [row_answering(payoff, day).id for day in (_JAN_16, _JAN_30)]

        with LogCapture("app.services.transfer_service") as log:
            response = _save(
                auth_client, row_answering(payoff, _JAN_16),
                pay_period_id=str(seed_periods[3].id),
            )

        assert response.status_code == 200, response.data[:400]
        updated = [
            record for record in log.records
            if getattr(record, "event", None) == EVT_TRANSFER_UPDATED
        ]
        assert [record.transfer_id for record in updated] == rows
        assert all("status_id" in record.fields_changed for record in updated)
        assert all("pay_period_id" not in record.fields_changed for record in updated)

    @pytest.mark.usefixtures("on_jan_22")
    def test_an_earlier_paycheck_is_refused(self, auth_client, seed_user, seed_periods):
        """Feb 13's moved to Jan 30's: a designed 400 saying what to do, and nothing written."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _FEB_13)
        before = (_asking(payoff), row.version_id)

        response = _save(auth_client, row, pay_period_id=str(seed_periods[2].id))

        assert response.status_code == 400
        assert _EARLIER in response.data.decode().replace("&#39;", "'")
        db.session.expire_all()
        assert (_asking(payoff), row.version_id) == before
        assert row.pay_period_id == seed_periods[3].id

    @pytest.mark.usefixtures("on_jan_22")
    @pytest.mark.parametrize("stated", ["amount", "paid"])
    def test_a_figure_or_a_status_saved_with_the_move_is_refused(
        self, auth_client, seed_user, seed_periods, stated,
    ):
        """$300 typed, or Paid picked, beside the move: refused, the row as it was."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)
        version = row.version_id
        typed = (
            {"amount": "300.00"} if stated == "amount"
            else {"status_id": str(ref_cache.status_id(StatusEnum.DONE))}
        )

        response = _save(
            auth_client, row, pay_period_id=str(seed_periods[2].id), **typed,
        )

        assert response.status_code == 400
        assert _ONLY_THE_MOVE in response.data.decode().replace("&#39;", "'")
        db.session.expire_all()
        assert row.version_id == version
        assert _asking(payoff)[:3] == [_JAN_2, _JAN_16, _JAN_30]

    @pytest.mark.usefixtures("on_jan_22")
    @pytest.mark.parametrize("moves", [False, True], ids=["alone", "with-the-move"])
    def test_a_date_is_never_the_owners_to_type(
        self, auth_client, seed_user, seed_periods, moves,
    ):
        """No date box on the row, and a crafted date is refused, beside a move or not."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)
        typed = {"pay_period_id": str(seed_periods[2].id)} if moves else {}

        assert _date_box(auth_client, row) is False
        response = _save(
            auth_client, row, due_date=_JAN_20.isoformat(),
            due_date_as_rendered=_JAN_16.isoformat(), **typed,
        )

        assert response.status_code == 400
        db.session.expire_all()
        assert (row.due_date, row.pay_period_id) == (_JAN_16, seed_periods[1].id)
        assert is_projected(row)

    @pytest.mark.usefixtures("on_jan_22")
    def test_a_cancelled_row_set_back_in_the_same_save_is_refused(
        self, auth_client, seed_user, seed_periods,
    ):
        """Cancelled, then posted Projected beside a later paycheck: refused, still cancelled.

        The popup disables the box on a cancelled row, so only a crafted request sends both;
        the move would cancel what the save asks to plan again.
        """
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)
        cancelled = str(ref_cache.status_id(StatusEnum.CANCELLED))
        assert _save(auth_client, row, status_id=cancelled).status_code == 200
        assert "pay_period_id" not in dict(_rendered(auth_client, row)[1])

        response = _save(
            auth_client, row, pay_period_id=str(seed_periods[2].id),
            status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        )

        assert response.status_code == 400
        assert _ONLY_THE_MOVE in response.data.decode().replace("&#39;", "'")
        assert _is_cancelled_at_home(row, seed_periods[1], _JAN_16)

    @pytest.mark.usefixtures("on_jan_22")
    def test_cancelled_and_a_note_may_be_saved_with_the_move(
        self, auth_client, seed_user, seed_periods,
    ):
        """Cancelled is what the move writes, and a note is kept on the row it cancels."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)

        response = _save(
            auth_client, row, pay_period_id=str(seed_periods[3].id),
            status_id=str(ref_cache.status_id(StatusEnum.CANCELLED)),
            notes="Waiting on the refund",
        )

        assert response.status_code == 200, response.data[:400]
        assert _is_cancelled_at_home(row, seed_periods[1], _JAN_16)
        assert row.notes == "Waiting on the refund"
        assert _is_cancelled_at_home(row_answering(payoff, _JAN_30), seed_periods[2], _JAN_30)

    @pytest.mark.usefixtures("on_jan_22")
    def test_a_save_in_its_own_paycheck_moves_nothing(
        self, auth_client, seed_user, seed_periods,
    ):
        """The box posts its own paycheck on every save: a note alone leaves it unpaid."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_16)

        response = _save(auth_client, row, notes="Ask about the fee")

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert (row.notes, row.is_override) == ("Ask about the fee", False)
        assert _asking(payoff)[:3] == [_JAN_2, _JAN_16, _JAN_30]


class TestThePopupSaysItFirst:
    """Each paycheck the box offers has its own words, all hidden until it is picked."""

    @pytest.mark.usefixtures("on_jan_22")
    def test_a_later_paycheck_names_the_rows_and_what_asks(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 30's popup: one paycheck ahead, two, the last one, an earlier, and its own.

        The last saved paycheck's own row still asks.  Its own paycheck has no words.
        """
        _, payoff = _owed(seed_user, seed_periods)

        said = _captions(auth_client, row_answering(payoff, _JAN_30))

        assert all(hidden for _words, hidden in said.values())
        assert said[seed_periods[3].id][0] == (
            "The Jan 30 payment will be cancelled, not moved. The Feb 13 payment will ask "
            "for what the card owes then."
        )
        assert said[seed_periods[4].id][0] == (
            "The Jan 30 and Feb 13 payments will be cancelled, not moved. The Feb 27 "
            "payment will ask for what the card owes then."
        )
        assert said[seed_periods[1].id][0] == _EARLIER
        assert seed_periods[2].id not in said
        # Every paycheck not yet over but the row's own (Jan 16's to the tenth).
        assert set(said) == {
            period.id for period in seed_periods[1:] if period.id != seed_periods[2].id
        }

    @pytest.mark.usefixtures("on_jan_22")
    def test_with_no_later_row_left_the_cards_next_payment_is_named(
        self, auth_client, seed_user, seed_periods,
    ):
        """The last saved paycheck's own row cancelled: nothing saved is left to name."""
        _, payoff = _owed(seed_user, seed_periods)
        last = row_answering(payoff, seed_periods[-1].start_date)
        transfer_service.update_transfer(
            last.id, last.user_id,
            status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        words, _hidden = _captions(
            auth_client, row_answering(payoff, _JAN_30),
        )[seed_periods[-1].id]

        assert words.endswith(
            "stays cancelled, so what the card owes waits for the card's next payment."
        )

    @pytest.mark.usefixtures("on_jan_22")
    def test_only_a_payoff_row_has_them(self, auth_client, seed_user, seed_periods):
        """A fixed transfer into the card moves (ruling#2991), so its popup says nothing."""
        card, _payment = _owed(seed_user, seed_periods)
        standing = monthly_transfer(seed_user, card, _JAN_30)

        assert not _captions(auth_client, row_answering(standing, _JAN_30))

    @pytest.mark.usefixtures("on_jan_22")
    def test_a_locked_box_has_none(self, auth_client, seed_user, seed_periods):
        """A cancelled row's box is disabled, so no paycheck can be picked to name."""
        _, payoff = _owed(seed_user, seed_periods)
        row = row_answering(payoff, _JAN_30)
        transfer_service.update_transfer(
            row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        assert not _captions(auth_client, row)
