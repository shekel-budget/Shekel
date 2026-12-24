"""
Shekel Budget App -- Tests for the figures a statute fixes (step#3408).

A statute's figure is stated once, with the years each of its values holds and
the latest year its statute was read for, and every tax year is assembled from
it.  What these grade is that shape: which value a year gets, that a malformed
figure cannot load, that an amendment moves only the years it reaches, and
that a year nobody read the statutes for is refused.

The shipped figures themselves are graded against their statutes when one is
stated or read again, and never restated here, where a test pinning them would
be a second copy of the law (``tests/test_tax_law.py`` says so of every year).
"""

import dataclasses
from decimal import Decimal

import pytest

from app.enums import FilingStatusEnum
from app.tax_law import (
    FEDERAL_STATUTES,
    LAW,
    ChildCredit,
    EnactedValue,
    FederalStatutes,
    PublishedYear,
    StatutoryFigure,
    year_law,
)
from tests._made_up_federal import made_up_federal

_FIRST = EnactedValue(2020, Decimal("0.0400"), "Made-up Code sec. 1")
_SECOND = EnactedValue(2024, Decimal("0.0300"), "Made-up Code sec. 1 as amended")


def _figure(**overrides):
    """Return a made-up figure, 4% from 2020 and 3% from 2024, with *overrides* applied."""
    fields = {"what": "made-up rate", "read_for": 2030, "enacted": (_FIRST, _SECOND)}
    fields.update(overrides)
    return StatutoryFigure(**fields)


class TestAYearGetsTheValueInForce:
    """A value holds from its first year until the next value's first year."""

    @pytest.mark.parametrize(("tax_year", "value"), [
        (2020, "0.0400"),  # the first value's first year
        (2023, "0.0400"),  # the last year before the second starts
        (2024, "0.0300"),  # the second's first year
        (2099, "0.0300"),  # no later value, so it holds on
    ])
    def test_each_side_of_a_change(self, tax_year, value):
        """4% through 2023, 3% from 2024, and nothing ends the 3%."""
        assert _figure().in_force(tax_year).value == Decimal(value)

    def test_a_year_before_the_first_value_is_refused(self):
        """No value is guessed for it: the earliest does not reach backwards."""
        with pytest.raises(
            ValueError, match="made-up rate: no value is stated for 2019, only from 2020",
        ):
            _figure().in_force(2019)

    def test_a_year_the_statute_was_not_read_for_still_has_a_value(self):
        """Whether an unread year may be priced is the caller's question, not the figure's."""
        assert _figure(read_for=2024).in_force(2025) is _SECOND

    def test_the_source_line_cites_the_provision_in_force_that_year(self):
        """The provision and what the figure is, never the figure itself (ruling#6776)."""
        figure = _figure()
        assert figure.source_line(2023) == "Made-up Code sec. 1 (made-up rate)"
        assert figure.source_line(2024) == "Made-up Code sec. 1 as amended (made-up rate)"


class TestAMalformedFigureCannotLoad:
    """Each refusal is its override's: :func:`_figure` loads as written, above."""

    def test_a_figure_with_no_value_is_refused(self):
        """It would have nothing to price any year on."""
        with pytest.raises(ValueError, match="made-up rate: .* at least one value"):
            _figure(enacted=())

    @pytest.mark.parametrize("enacted", [(_SECOND, _FIRST), (_FIRST, _FIRST)])
    def test_values_out_of_order_or_sharing_a_first_year_are_refused(self, enacted):
        """Two values starting in one year are two answers to one question."""
        with pytest.raises(ValueError, match="made-up rate: each value's first year is after"):
            _figure(enacted=enacted)

    def test_a_value_citing_nothing_is_refused(self):
        """Nobody could check it, though the figure's other value cites its own."""
        uncited = EnactedValue(2026, Decimal("0.0200"), "  ")
        with pytest.raises(ValueError, match="made-up rate: each value cites the provision"):
            _figure(enacted=(_FIRST, uncited))

    def test_a_figure_with_no_name_is_refused(self):
        """Its source line would read "sec. 1 ()"."""
        with pytest.raises(ValueError, match="says what it is"):
            _figure(what=" ")


def _published(tax_year, **overrides):
    """Return what a made-up year's own documents print, with *overrides* applied."""
    fields = {
        "tax_year": tax_year,
        "sources": ("A made-up document",),
        "federal": {status: made_up_federal() for status in FilingStatusEnum},
        "child_credit": ChildCredit(
            amount=Decimal("1900.00"),
            refundable_cap=Decimal("1200.00"),
            withholding_amount=Decimal("1800.00"),
        ),
        "ss_wage_base": Decimal("150000.00"),
        "states": {},
    }
    fields.update(overrides)
    return PublishedYear(**fields)


def _one_value(what, value, section):
    """Return a figure at *value* from 2020 on, read for 2030."""
    return StatutoryFigure(
        what=what, read_for=2030,
        enacted=(EnactedValue(2020, Decimal(value), f"Made-up Code sec. {section}"),),
    )


def _statutes(**fica):
    """Return made-up statutes, five figures all different, with *fica* figures replaced.

    The Social Security rate is :func:`_figure`'s, 4% from 2020 and 3% from 2024.
    """
    figures = {
        "ss_rate": _figure(what="made-up Social Security"),
        "medicare_rate": _one_value("made-up Medicare", "0.0200", "2"),
        "medicare_surtax_rate": _one_value("made-up surtax", "0.0050", "3"),
        "medicare_surtax_threshold": _one_value("made-up threshold", "90000.00", "4"),
    }
    figures.update(fica)
    return FederalStatutes(
        federal_credits={
            "other_dependent_credit_amount": _one_value("made-up credit", "300.00", "5"),
        },
        fica=figures,
    )


class TestAYearIsItsDocumentsAndTheStatutesInForce:
    """``year_law`` puts each figure under its own name, from the source that states it."""

    def test_every_figure_lands_in_its_own_field(self):
        """Nine figures, no two equal, so one landing in another's field would show."""
        year = year_law(_published(2023), _statutes())

        credits_ = year.federal_credits
        assert credits_.child_credit_amount == Decimal("1900.00")
        assert credits_.child_credit_refundable_cap == Decimal("1200.00")
        assert credits_.withholding_child_credit_amount == Decimal("1800.00")
        assert credits_.other_dependent_credit_amount == Decimal("300.00")
        assert year.fica.ss_wage_base == Decimal("150000.00")
        assert year.fica.ss_rate == Decimal("0.0400")
        assert year.fica.medicare_rate == Decimal("0.0200")
        assert year.fica.medicare_surtax_rate == Decimal("0.0050")
        assert year.fica.medicare_surtax_threshold == Decimal("90000.00")

    def test_an_amendment_moves_the_years_it_reaches_and_no_other(self):
        """Social Security falls from 4% to 3% in 2024; 2023 keeps its 4% and its citation."""
        before, after = (year_law(_published(year), _statutes()) for year in (2023, 2024))

        assert (before.fica.ss_rate, after.fica.ss_rate) == (Decimal("0.0400"), Decimal("0.0300"))
        assert dataclasses.replace(before.fica, ss_rate=Decimal("0.0300")) == after.fica
        assert before.federal_credits == after.federal_credits
        assert "Made-up Code sec. 1 (made-up Social Security)" in before.statute_sources
        assert "Made-up Code sec. 1 as amended (made-up Social Security)" in after.statute_sources

    def test_the_statutes_are_cited_apart_from_the_years_own_documents(self):
        """One line a statute, the credit's first, and the year's own list left as it was."""
        year = year_law(_published(2023), _statutes())
        assert year.sources == ("A made-up document",)
        assert year.statute_sources == (
            "Made-up Code sec. 5 (made-up credit)",
            "Made-up Code sec. 1 (made-up Social Security)",
            "Made-up Code sec. 2 (made-up Medicare)",
            "Made-up Code sec. 3 (made-up surtax)",
            "Made-up Code sec. 4 (made-up threshold)",
        )

    def test_a_year_citing_no_document_of_its_own_is_still_refused(self):
        """The five statutes it cites do not stand in for the documents it was read from."""
        with pytest.raises(ValueError, match="the 2023 tax law cites no source"):
            year_law(_published(2023, sources=()), _statutes())

    def test_a_percent_written_for_a_statutes_rate_is_refused(self):
        """The rules a statute's figure fills still check it: 6.2 for 6.2%."""
        with pytest.raises(
            ValueError, match="the 2023 tax law: FICA medicare_rate 6.2 is not a fraction",
        ):
            year_law(_published(2023), _statutes(
                medicare_rate=_one_value("made-up Medicare", "6.2", "2"),
            ))

    @pytest.mark.parametrize(("slip", "said"), [
        ({"ss_wage_base": Decimal("150000.005")},
         "the 2023 tax law: FICA ss_wage_base 150000.005 has more than 2 decimal places"),
        ({"child_credit": ChildCredit(Decimal("1900.00"), Decimal("9100.00"))},
         "the 2023 tax law: federal child_credit_refundable_cap 9100.00 is above"),
    ])
    def test_a_slip_in_a_years_own_figure_names_the_year(self, slip, said):
        """The year is the file to open: the figure alone could be any year's."""
        with pytest.raises(ValueError, match=said):
            year_law(_published(2023, **slip), _statutes())

    def test_a_statutes_figure_left_out_is_refused(self):
        """No default fills it, so no year prices Medicare at a figure nobody stated."""
        statutes = _statutes()
        without = dict(statutes.fica)
        del without["medicare_rate"]
        with pytest.raises(TypeError, match="missing 1 required .* 'medicare_rate'"):
            year_law(_published(2023), dataclasses.replace(statutes, fica=without))

    def test_a_figure_no_rule_reads_is_refused(self):
        """A misspelled field would otherwise be cited on the page and price nothing."""
        with pytest.raises(TypeError, match="unexpected keyword argument 'medicare_rat'"):
            year_law(_published(2023), _statutes(
                medicare_rat=_one_value("made-up Medicare", "0.0200", "2"),
            ))


class TestAYearNobodyReadTheStatutesForIsRefused:
    """A figure carries into a new year by itself, so adding the year asks for its statute."""

    def test_only_the_statutes_still_to_read_are_named(self):
        """Four are read for 2030 and one for 2029: 2030 names the one, with what to check."""
        statutes = _statutes(ss_rate=_figure(what="made-up Social Security", read_for=2029))
        with pytest.raises(ValueError) as refused:
            year_law(_published(2030), statutes)
        assert str(refused.value) == (
            "the 2030 tax law needs these statutes read for 2030: Made-up Code sec. 1 as "
            "amended (made-up Social Security), 0.0300, last read for 2029.  Read each one, "
            "then set its read_for to 2030 in app/tax_law/_federal_statutes.py.  Where one was "
            "amended, first add the new value after the ones already there, from the first tax "
            "year it applies to, and leave those as they are: earlier years are priced on them"
        )

    def test_a_year_every_statute_was_read_for_loads(self):
        """The control: all five read for 2030, so 2030 loads."""
        assert year_law(_published(2030), _statutes()).tax_year == 2030

    def test_the_year_after_the_shipped_figures_were_read_names_all_of_them(self):
        """Whoever adds the next year is sent to every federal statute, each by its section."""
        unread = max(figure.read_for for figure in FEDERAL_STATUTES.figures) + 1
        with pytest.raises(ValueError) as refused:
            year_law(_published(unread), FEDERAL_STATUTES)
        for section in ("24(h)(4)", "3101(a)", "3101(b)(1)", "3101(b)(2)", "3102(f)"):
            assert f"IRC sec. {section} (" in str(refused.value)


class TestTheShippedYearsReadTheStatutes:
    """What the app carries was assembled, so no year holds a figure of its own."""

    def test_every_year_holds_and_cites_the_figures_in_force(self):
        """Each statute's figure, in every year, is the one entry's value and line."""
        assert LAW.years
        for year in LAW.years:
            for rules, figures in (
                (year.federal_credits, FEDERAL_STATUTES.federal_credits),
                (year.fica, FEDERAL_STATUTES.fica),
            ):
                for field, figure in figures.items():
                    assert getattr(rules, field) is figure.in_force(year.tax_year).value
            assert year.statute_sources == tuple(
                figure.source_line(year.tax_year) for figure in FEDERAL_STATUTES.figures
            )
