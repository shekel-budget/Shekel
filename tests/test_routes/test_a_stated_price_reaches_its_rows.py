"""A price stated on an edit form reaches every row due from its day (step#5313).

A definition's first price has no date, and every dated version is a change somebody
stated, so the price stated last from a day wins from that day until the next change.
Until step#5313 the first price was dated on the day the item was made, or on the due date
of the row it placed, and a price stated from any earlier day lost to it.

Each case drives the edit form as a browser posts it, for a bill and for a transfer, and
reads what the amount model prices the rows at.  Today is Feb 14, the owner is paid every
14 days from 2026-01-02, and checking holds $1,000.00.
"""
import html
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext, balance_at
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.template_amount_service import series_image
from tests._definition_edits import post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    monthly_bill,
    monthly_transfer,
    price_read_at,
    row_answering,
)
from tests._test_helpers import derived_span
from tests.test_routes._row_cards import placed_one_off
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _followed

_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)
_MAR_1 = date(2026, 3, 1)
_MAR_3 = date(2026, 3, 3)
_MAR_12 = date(2026, 3, 12)
_MAR_13 = date(2026, 3, 13)
_APR_1 = date(2026, 4, 1)
_APR_15 = date(2026, 4, 15)
_MAY_1 = date(2026, 5, 1)

_EACH_KIND = pytest.mark.parametrize("kind", ["bill", "transfer"])


@pytest.fixture(name="on_feb_14", autouse=True)
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck."""
    with held_at(_FEB_14):
        yield


def _noon_on(day):
    """Noon Eastern on *day*."""
    return datetime(day.year, day.month, day.day, 17, tzinfo=timezone.utc)


def _made_on(template, day):
    """Record *template*'s first price at noon Eastern on *day*, the day it was made."""
    first, = template.amount_versions
    assert first.effective_date is None
    first.created_at = _noon_on(day)
    db.session.commit()
    return template


def _monthly(seed_user, kind, starts_on, price, *, made_on=_FEB_13):
    """A monthly *kind* out of checking from *starts_on*, made on *made_on*."""
    if kind == "transfer":
        template = monthly_transfer(seed_user, empty_savings(seed_user), starts_on, price=price)
    else:
        template = monthly_bill(seed_user, seed_user["account"], starts_on, price=price)
    return _made_on(template, made_on)


def _once(seed_user, kind, period, price, *, made_on=_FEB_13):
    """A one-time *kind* due on *period*'s payday, made on *made_on*.

    A transfer's price is its definition's; a bill's amount is its own, so the day it was
    typed is the day the bill was added (step#6532).
    """
    if kind == "bill":
        row = placed_one_off(seed_user, period, amount=price)
        row.created_at = _noon_on(made_on)
        db.session.commit()
        return row.template
    transfer = place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=empty_savings(seed_user).id,
            name="Kayla's Kindle", amount=Decimal(price), category_id=None,
        ),
        derived_span(period), scenario_id=seed_user["scenario"].id,
    )
    return _made_on(transfer.template, made_on)


def _worth(template):
    """What each live row of *template* is priced at, by its due date."""
    if isinstance(template, TransferTemplate):
        rows = db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, is_deleted=False,
        )
    else:
        rows = db.session.query(Transaction).filter_by(
            template_id=template.id, is_deleted=False,
        )
    return {row.due_date: price_read_at(row, _FEB_14) for row in rows}


def _first_three(template):
    """What the three earliest rows of *template* are priced at, in date order."""
    worth = _worth(template)
    return [worth[day] for day in sorted(worth)[:3]]


def _entry_went(page, template, price, since):
    """Whether *page* says the save dropped the entry of *price* from *since*, and what to do."""
    return (
        f"'{template.name}' no longer lists {price} from {since}, because it is already "
        f"{price} by then. If you change the earlier amount and still want this one, enter "
        "it again."
    ) in html.unescape(page)


def _checking_pays_only(seed_user, figure):
    """Assert checking has paid *figure*, Feb 27's row, by the end of its paycheck."""
    assert balance_at(
        seed_user["account"],
        BalanceContext.build(seed_user["user"].id, as_of=_FEB_14), _MAR_12,
    ) == Decimal("1000.00") - Decimal(figure)


class TestAOneTimeItem:
    """One row at $162.25, due Feb 27, two weeks after the edit."""

    @_EACH_KIND
    def test_made_to_repeat_at_a_new_amount_every_row_reads_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """It repeats every paycheck from Feb 27 at $200.00, and checking pays $200.00 for Feb 27.

        A bill's price was dated on Feb 27, its due date, so that row stayed at $162.25.
        """
        template = _once(seed_user, kind, seed_periods[4], "162.25")

        save_edit(
            auth_client, template, amount="200.00", interval_n="1",
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
            starts_on=_FEB_27.isoformat(),
        )

        worth = _worth(template)
        assert sorted(worth)[:2] == [_FEB_27, _MAR_13]
        assert set(worth.values()) == {Decimal("200.00")}
        _checking_pays_only(seed_user, "200.00")

    @_EACH_KIND
    def test_made_today_and_due_yesterday_every_row_reads_the_amount_typed_today(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Added today at $162.25, due on Feb 13's payday, and made to repeat from it at $200.00.

        Both figures were typed today, so the second corrects the first.  A bill's price
        was dated on Feb 13, its due date, so that row stayed at $162.25 and checking read
        $837.75 on Feb 26.
        """
        template = _once(
            seed_user, kind, seed_periods[3], "162.25", made_on=_FEB_14,
        )

        save_edit(
            auth_client, template, amount="200.00", interval_n="1",
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
            starts_on=_FEB_13.isoformat(),
        )

        worth = _worth(template)
        assert sorted(worth)[:2] == [_FEB_13, _FEB_27]
        assert set(worth.values()) == {Decimal("200.00")}
        assert series_image(template) == ((None, Decimal("200.00")),)
        assert balance_at(
            seed_user["account"],
            BalanceContext.build(seed_user["user"].id, as_of=_FEB_14), _FEB_26,
        ) == Decimal("800.00")

    @pytest.mark.parametrize("effective_from", ["", "2026-02-10"])
    def test_a_transfers_amount_edited_reaches_its_row(
        self, auth_client, seed_user, seed_periods, effective_from,
    ):
        """$200.00 from today, or from Feb 10, before the transfer was made on Feb 13.

        Its price was dated on Feb 13, so the second left the row at $162.25.  (A one-time
        BILL's form takes no save without a repeat; its amount is typed on the grid.)
        """
        template = _once(seed_user, "transfer", seed_periods[4], "162.25")

        save_edit(auth_client, template, amount="200.00", effective_from=effective_from)

        assert _worth(template) == {_FEB_27: Decimal("200.00")}
        _checking_pays_only(seed_user, "200.00")


@_EACH_KIND
@pytest.mark.usefixtures("seed_periods")
class TestAYearlyItem:
    """Every 12 months from Apr 15, so one row two months after the edit."""

    def test_its_amount_edited_from_today_reaches_the_next_one(
        self, auth_client, seed_user, kind,
    ):
        """$100.00 made on Feb 13, changed to $120.00 today: Apr 15's reads $120.00."""
        template = _monthly(seed_user, kind, _APR_15, "100.00")
        save_edit(auth_client, template, interval_n="12")
        assert _worth(template) == {_APR_15: Decimal("100.00")}

        save_edit(auth_client, template, amount="120.00")

        assert _worth(template) == {_APR_15: Decimal("120.00")}


@_EACH_KIND
@pytest.mark.usefixtures("seed_periods")
class TestAFigureTypedWrong:
    """Put right the day it was typed it corrects the first price; later it is a change."""

    def test_put_right_the_same_day_it_was_never_the_price(
        self, auth_client, seed_user, kind,
    ):
        """Made today at $1,000.00 for $100.00, with a row due Feb 5: every row reads $100.00."""
        template = _monthly(seed_user, kind, _FEB_5, "1000.00", made_on=_FEB_14)

        save_edit(auth_client, template, amount="100.00")

        worth = _worth(template)
        assert min(worth) == _FEB_5 and len(worth) > 1
        assert set(worth.values()) == {Decimal("100.00")}
        assert series_image(template) == ((None, Decimal("100.00")),)

    def test_put_right_the_next_day_it_is_a_change_from_that_day(
        self, auth_client, seed_user, kind,
    ):
        """Made yesterday, the first price is history: Feb 5's row keeps $1,000.00."""
        template = _monthly(seed_user, kind, _FEB_5, "1000.00", made_on=_FEB_13)

        save_edit(auth_client, template, amount="100.00")

        worth = _worth(template)
        assert worth.pop(_FEB_5) == Decimal("1000.00")
        assert set(worth.values()) == {Decimal("100.00")}
        assert series_image(template) == (
            (None, Decimal("1000.00")), (_FEB_14, Decimal("100.00")),
        )

    def test_a_change_from_before_the_day_it_was_made_holds_from_then_on(
        self, auth_client, seed_user, kind,
    ):
        """Made today at $100.00, then $120.00 typed as from Feb 4.

        Every row is due after Feb 4, so every row reads $120.00.  Dated on the day it was
        made, the first price took Mar 5's row and every later one back to $100.00.
        """
        template = _monthly(seed_user, kind, _FEB_5, "100.00", made_on=_FEB_14)

        save_edit(auth_client, template, amount="120.00", effective_from="2026-02-04")

        worth = _worth(template)
        assert min(worth) == _FEB_5 and len(worth) > 1
        assert set(worth.values()) == {Decimal("120.00")}


@_EACH_KIND
@pytest.mark.usefixtures("seed_periods")
class TestAScheduledRise:
    """Due Mar 3, Apr 3 and May 3 at $100.00, with $130.00 stated from Apr 1."""

    @staticmethod
    def _with_a_rise(auth_client, seed_user, kind):
        """The definition, its rise stated through the form."""
        template = _monthly(seed_user, kind, _MAR_3, "100.00")
        save_edit(
            auth_client, template,
            amount="130.00", effective_from=_APR_1.isoformat(),
        )
        assert series_image(template) == (
            (None, Decimal("100.00")), (_APR_1, Decimal("130.00")),
        )
        assert _first_three(template) == [
            Decimal("100.00"), Decimal("130.00"), Decimal("130.00"),
        ]
        return template

    def test_it_stands_when_todays_price_changes(self, auth_client, seed_user, kind):
        """$110.00 from today holds until April, and April's row still reads $130.00."""
        template = self._with_a_rise(auth_client, seed_user, kind)

        page = save_edit(auth_client, template, amount="110.00")

        assert _first_three(template) == [
            Decimal("110.00"), Decimal("130.00"), Decimal("130.00"),
        ]
        assert "no longer lists" not in page

    def test_cancelled_it_leaves_nothing_on_its_day(self, auth_client, seed_user, kind):
        """$100.00 stated from Apr 1 takes the rise back, and $110.00 from Mar 1 then holds.

        A $100.00 left standing on Apr 1 would take April's row back to it.  The save
        says nothing of the rise: taking it back is what was asked.
        """
        template = self._with_a_rise(auth_client, seed_user, kind)

        page = save_edit(
            auth_client, template, amount="100.00", effective_from=_APR_1.isoformat(),
        )
        assert series_image(template) == ((None, Decimal("100.00")),)
        assert "no longer lists" not in page

        save_edit(
            auth_client, template, amount="110.00", effective_from=_MAR_1.isoformat(),
        )
        assert _first_three(template) == [Decimal("110.00")] * 3

    def test_brought_forward_it_is_one_rise(self, auth_client, seed_user, kind):
        """$130.00 stated from Mar 1 replaces the rise standing on Apr 1, and says so."""
        template = self._with_a_rise(auth_client, seed_user, kind)

        page = save_edit(
            auth_client, template, amount="130.00", effective_from=_MAR_1.isoformat(),
        )
        assert _entry_went(page, template, "$130.00", "Apr 1, 2026")

        assert series_image(template) == (
            (None, Decimal("100.00")), (_MAR_1, Decimal("130.00")),
        )
        assert _first_three(template) == [Decimal("130.00")] * 3

    def test_put_off_it_is_one_rise(self, auth_client, seed_user, kind):
        """$100.00 stated from Apr 1, then $130.00 from May 1, moves the rise a month later.

        Due Mar 3, Apr 3 and May 3, so only May's row reads $130.00.  Nothing in the
        history is removed by hand, and these two saves are what does it.
        """
        template = self._with_a_rise(auth_client, seed_user, kind)

        save_edit(
            auth_client, template, amount="100.00", effective_from=_APR_1.isoformat(),
        )
        save_edit(
            auth_client, template, amount="130.00", effective_from=_MAY_1.isoformat(),
        )

        assert series_image(template) == (
            (None, Decimal("100.00")), (_MAY_1, Decimal("130.00")),
        )
        assert _first_three(template) == [
            Decimal("100.00"), Decimal("100.00"), Decimal("130.00"),
        ]


@_EACH_KIND
@pytest.mark.usefixtures("seed_periods")
class TestATemporaryPrice:
    """Due Mar 3, Apr 3 and May 3 at $100.00, but $80.00 from Mar 1 until May 1.

    Two entries: $80.00 from Mar 1, and $100.00 again from May 1.  Taking March's back
    leaves May's repeating the price before it, so May's goes with it.
    """

    @staticmethod
    def _with_a_dip(auth_client, seed_user, kind):
        """The definition, both entries stated through the form."""
        template = _monthly(seed_user, kind, _MAR_3, "100.00")
        for amount, since in (("80.00", _MAR_1), ("100.00", _MAY_1)):
            page = save_edit(
                auth_client, template, amount=amount, effective_from=since.isoformat(),
            )
            assert "no longer lists" not in page
        assert _first_three(template) == [
            Decimal("80.00"), Decimal("80.00"), Decimal("100.00"),
        ]
        return template

    def test_moved_to_april_the_save_names_the_end_it_dropped(
        self, auth_client, seed_user, kind,
    ):
        """It really starts Apr 1: March's is taken back, and the save names May's $100.00.

        Doing what the message says, May's entry typed again after April's, puts all three
        rows right: $100.00, $80.00, $100.00.
        """
        template = self._with_a_dip(auth_client, seed_user, kind)

        page = save_edit(
            auth_client, template, amount="100.00", effective_from=_MAR_1.isoformat(),
        )
        assert series_image(template) == ((None, Decimal("100.00")),)
        assert _entry_went(page, template, "$100.00", "May 1, 2026")

        for amount, since in (("80.00", _APR_1), ("100.00", _MAY_1)):
            save_edit(
                auth_client, template, amount=amount, effective_from=since.isoformat(),
            )
        assert _first_three(template) == [
            Decimal("100.00"), Decimal("80.00"), Decimal("100.00"),
        ]

    def test_called_off_no_end_is_left_to_undo_a_later_price(
        self, auth_client, seed_user, kind,
    ):
        """It never happens: March's is taken back, and $110.00 typed today holds past May."""
        template = self._with_a_dip(auth_client, seed_user, kind)

        save_edit(
            auth_client, template, amount="100.00", effective_from=_MAR_1.isoformat(),
        )
        save_edit(auth_client, template, amount="110.00")

        assert _first_three(template) == [Decimal("110.00")] * 3

    def test_a_save_that_stops_to_ask_says_nothing_yet(
        self, auth_client, seed_user, kind,
    ):
        """Mar 3's row was typed over, so the save asks about it before it is made.

        The page it stops on has saved nothing, so May's entry still stands; the answer
        makes the save, and the page after it names the entry.
        """
        template = self._with_a_dip(auth_client, seed_user, kind)
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "130.00")
        typed = {"amount": "100.00", "effective_from": _MAR_1.isoformat()}

        asked = post_edit(auth_client, template, **typed).data.decode()
        assert "conflict_apply" in asked and "no longer lists" not in asked

        _followed(auth_client, template, row, **typed)
        page = auth_client.get("/templates").data.decode()
        assert page.count("no longer lists") == 1
        assert _entry_went(page, template, "$100.00", "May 1, 2026")
