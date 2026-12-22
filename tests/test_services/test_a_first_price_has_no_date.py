"""
Shekel Budget App -- A price series that opens with an undated first price (step#5313)

A definition's first price names no day it began: its ``effective_date`` is
``None``, and every dated version is a change somebody stated (the card's
Decision).  :mod:`app.services.template_amount_service` reads such a series, and
these cases state what each reader answers for one, for both kinds of
definition.

The definitions here are never saved: each case is about what a reader says of a
series, and none needs the database to say it.  The figures are made up:
``$100.00`` to start with, ``$120.00`` from 2026-06-01, ``$130.00`` from
2026-09-01.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service as tas

_JUNE = date(2026, 6, 1)
_SEPTEMBER = date(2026, 9, 1)


@pytest.fixture(
    name="definition", params=[TransactionTemplate, TransferTemplate],
    ids=["transaction", "transfer"],
)
def _definition(app, request):
    """Yield an unsaved definition of each kind, holding no price yet."""
    with app.app_context():
        yield request.param(name="Geico")


def _state(definition, *versions):
    """Append ``(effective_date, amount)`` *versions* in the order given."""
    for effective_date, amount in versions:
        definition.amount_versions.append(TemplateAmountVersion(
            effective_date=effective_date, amount=Decimal(amount),
        ))


def _three_prices(definition):
    """Give *definition* the module's three prices, the first one appended LAST.

    The collection keeps append order, so a reader that forgot to sort, or that
    sorted the undated version anywhere but first, answers from the wrong one.
    """
    _state(
        definition,
        (_SEPTEMBER, "130.00"), (_JUNE, "120.00"), (None, "100.00"),
    )


class TestTheSeriesReadsItsFirstPrice:
    """The undated version sorts first and answers every day before a change."""

    def test_it_sorts_before_every_dated_version(self, definition):
        """Oldest first: the first price, then June's, then September's."""
        _three_prices(definition)

        assert tas.series_image(definition) == (
            (None, Decimal("100.00")),
            (_JUNE, Decimal("120.00")),
            (_SEPTEMBER, Decimal("130.00")),
        )

    @pytest.mark.parametrize("on_date, expected", [
        (date(2000, 1, 1), "100.00"),
        (date(2026, 5, 31), "100.00"),
        (date(2026, 6, 1), "120.00"),
        (date(2026, 8, 31), "120.00"),
        (date(2026, 9, 1), "130.00"),
        (date(2100, 12, 31), "130.00"),
    ])
    def test_it_answers_until_the_first_change(
        self, definition, on_date, expected,
    ):
        """$100.00 through 05-31, $120.00 from 06-01, $130.00 from 09-01."""
        _three_prices(definition)

        assert tas.amount_as_of(definition, on_date) == Decimal(expected)

    def test_alone_it_answers_every_day(self, definition):
        """A definition nobody has repriced is worth its first price on any day."""
        _state(definition, (None, "100.00"))

        for on_date in (date(2000, 1, 1), _JUNE, date(2100, 12, 31)):
            assert tas.amount_as_of(definition, on_date) == Decimal("100.00")


class TestTheWriteDoorsReadIt:
    """Stating a price over an undated first price compares against that price."""

    def test_the_same_price_from_a_day_writes_nothing(self, definition):
        """$100.00 from 2026-04-01 is what the series already answers there.

        A series of dated versions records a new EARLIEST even at an unchanged
        amount; no date is earlier than a first price that has none.
        """
        _state(definition, (None, "100.00"))

        tas.set_amount(
            definition, Decimal("100.00"), effective_on=date(2026, 4, 1),
        )

        assert tas.series_image(definition) == ((None, Decimal("100.00")),)

    def test_a_new_price_from_a_day_joins_it(self, definition):
        """$120.00 from 06-01 is a change: the first price stands before it."""
        _state(definition, (None, "100.00"))

        tas.set_amount(definition, Decimal("120.00"), effective_on=_JUNE)

        assert tas.series_image(definition) == (
            (None, Decimal("100.00")), (_JUNE, Decimal("120.00")),
        )

    def test_a_figure_typed_on_a_row_corrects_the_first_price_it_reads(
        self, definition,
    ):
        """A row due 05-07 reads the first price, so that is what is corrected."""
        _state(definition, (_JUNE, "120.00"), (None, "100.00"))

        tas.restate_in_effect(
            definition, Decimal("105.00"), on=date(2026, 5, 7),
        )

        assert tas.series_image(definition) == (
            (None, Decimal("105.00")), (_JUNE, Decimal("120.00")),
        )


class TestTheHistoryPanelsRows:
    """The panel's rows, newest first, with the first price last and undated."""

    @staticmethod
    def _shown(definition, on_date):
        """The rows' ``(effective_date, amount, status_label)``, as listed."""
        return [
            (row.effective_date, row.amount, row.status_label)
            for row in tas.build_amount_history(definition, on_date)
        ]

    def test_alone_it_is_current(self, definition):
        """One price, no change: Current on any day."""
        _state(definition, (None, "100.00"))

        assert self._shown(definition, date(2026, 7, 1)) == [
            (None, Decimal("100.00"), "Current"),
        ]

    def test_it_is_current_while_every_change_is_ahead(self, definition):
        """On 05-31 both changes are Scheduled and the first price is in effect."""
        _three_prices(definition)

        assert self._shown(definition, date(2026, 5, 31)) == [
            (_SEPTEMBER, Decimal("130.00"), "Scheduled"),
            (_JUNE, Decimal("120.00"), "Scheduled"),
            (None, Decimal("100.00"), "Current"),
        ]

    def test_it_is_earliest_once_a_change_has_begun(self, definition):
        """On 07-01 June's price is in effect and the first price is behind it."""
        _three_prices(definition)

        assert self._shown(definition, date(2026, 7, 1)) == [
            (_SEPTEMBER, Decimal("130.00"), "Scheduled"),
            (_JUNE, Decimal("120.00"), "Current"),
            (None, Decimal("100.00"), "Earliest"),
        ]

    def test_the_price_every_day_reads_is_current_though_dated_ahead(
        self, definition,
    ):
        """A series of dated versions alone: the walk's answer is the Current one.

        A bill at $100.00 dated 2027-01-15 is worth $100.00 on 2026-12-22,
        because the series holds flat before its earliest version.  The panel
        marked no line Current for one until step#5313: it asked its own copy
        of the walk, which had no answer before the first date.
        """
        _state(
            definition,
            (date(2027, 6, 1), "120.00"), (date(2027, 1, 15), "100.00"),
        )
        today = date(2026, 12, 22)

        assert tas.amount_as_of(definition, today) == Decimal("100.00")
        assert self._shown(definition, today) == [
            (date(2027, 6, 1), Decimal("120.00"), "Scheduled"),
            (date(2027, 1, 15), Decimal("100.00"), "Current"),
        ]
