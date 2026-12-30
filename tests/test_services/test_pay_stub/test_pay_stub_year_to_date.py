"""
Shekel Budget App -- the pay stub door's year-to-date column (step#2637, task#5252).

What :mod:`app.services.pay_stub_year_to_date` refuses through the door
(:mod:`app.services.pay_stub_service`), and what the door writes:

* the gross's and the four taxes' are required on every save: a new stub's,
  and an edit of a stub saved before the column existed (ruling#5249).  The
  pre-tax deductions', required beside them since step#7663, are graded in
  ``test_pay_stub_deductions_year_to_date.py``;
* none is below the figure for this paycheck it includes -- the gross's
  against the printed gross, asked only once that passed its own check -- and
  no tax's is above the year-to-date gross; each bound itself is admitted;
* the five are stored and read back, an edit of one alone writes the stub's
  row (its version guards the change), and the report says whether a saved
  stub records them.

The worked example is ``tests/test_services/test_pay_stub/_pay_stub_example.py``'s: the
03-27 stub prints a gross of ``$2,999.62`` and Medicare of ``$42.00``, and its
made-up year to date is ``$20,997.34`` gross, ``$1,050.00`` federal,
``$700.00`` state, ``$1,260.00`` Social Security and ``$294.00`` Medicare.
"""

import dataclasses
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.enums import WithholdingKindEnum
from app.exceptions import PayStubRefused
from app.extensions import db
from app.models.pay_stub import PayStub
from app.services import pay_stub_service
from app.services.pay_stub_service import StubFigures, TaxFigure
from tests._test_helpers import empty_pay_stub_year_to_date

from ._pay_stub_example import (
    GROSS,
    TAXES,
    TODAY,
    YTD_GROSS,
    example_figures,
    fresh_ctx,
    printed_totals,
    record_example,
    tax_id,
)

_MEDICARE = WithholdingKindEnum.MEDICARE
_FEDERAL = WithholdingKindEnum.FEDERAL_INCOME


def _with_tax_ytd(figures: StubFigures, member: WithholdingKindEnum,
                  ytd: Decimal | None) -> StubFigures:
    """*figures* with one tax's year-to-date figure replaced, its amount kept."""
    withholdings = dict(figures.withholdings)
    kind_id = tax_id(member)
    withholdings[kind_id] = TaxFigure(withholdings[kind_id].amount, ytd)
    return dataclasses.replace(figures, withholdings=withholdings)


def _refusals(world, figures, *, printed_gross=GROSS):
    """Record *figures*; return the door's refusal map, asserting nothing was written."""
    with pytest.raises(PayStubRefused) as refused:
        record_example(world, figures, printed_gross=printed_gross)
    db.session.rollback()
    assert db.session.query(PayStub).count() == 0
    return refused.value.errors


def _saved_before_the_column(world) -> int:
    """A stub of the worked example with no year-to-date figure, as one saved before it.

    Recorded through the door, then its five figures emptied past it
    (:func:`~tests._test_helpers.empty_pay_stub_year_to_date`).

    Returns:
        The stub's id.
    """
    stub_id = record_example(world).id
    empty_pay_stub_year_to_date(stub_id)
    db.session.expire_all()
    return stub_id


class TestEachFigureIsRequired:
    """Ruling#5249: the five on every save, worded by name under each box."""

    def test_a_new_stub_without_its_year_to_date_gross_is_refused(self, world):
        """The gross's box alone is named; nothing is written."""
        figures = dataclasses.replace(example_figures(world), ytd_gross=None)
        assert _refusals(world, figures) == {
            "ytd_gross": "Enter the stub's year-to-date gross.",
        }

    def test_a_new_stub_without_a_taxs_year_to_date_is_refused(self, world):
        """Medicare's year-to-date box alone is named, by the tax's own name."""
        figures = _with_tax_ytd(example_figures(world), _MEDICARE, None)
        assert _refusals(world, figures) == {
            f"tax-ytd-{tax_id(_MEDICARE)}": "Enter the stub's year-to-date Medicare.",
        }

    def test_a_missing_tax_is_refused_as_the_tax_and_not_its_year_to_date(self, world):
        """A tax the stub leaves out is the door's own refusal, and only that one.

        The net is not checked either, without a full set of taxes.
        """
        figures = example_figures(world)
        withholdings = dict(figures.withholdings)
        del withholdings[tax_id(_MEDICARE)]
        figures = dataclasses.replace(figures, withholdings=withholdings)
        assert _refusals(world, figures) == {
            f"tax-{tax_id(_MEDICARE)}": "Enter the stub's Medicare ($0.00 if none).",
        }

    def test_a_stub_saved_before_the_column_must_take_them_on_its_next_edit(self, world):
        """Its edit without them is refused by name, and with them saves all five.

        The refusal lists the gross, the four taxes and the three pre-tax
        deductions (step#7663), each under its own box.  The edit that
        supplies them writes them, read back afresh.
        """
        stub = db.session.get(PayStub, _saved_before_the_column(world))
        unchanged = pay_stub_service.figures_of(stub)
        assert unchanged.ytd_gross is None
        with pytest.raises(PayStubRefused) as refused:
            pay_stub_service.edit_stub(
                stub, unchanged, printed_totals(), fresh_ctx(world), TODAY,
            )
        db.session.rollback()
        assert refused.value.errors == {
            "ytd_gross": "Enter the stub's year-to-date gross.",
            f"tax-ytd-{tax_id(WithholdingKindEnum.FEDERAL_INCOME)}":
                "Enter the stub's year-to-date Federal income tax.",
            f"tax-ytd-{tax_id(WithholdingKindEnum.STATE_INCOME)}":
                "Enter the stub's year-to-date State income tax.",
            f"tax-ytd-{tax_id(WithholdingKindEnum.SOCIAL_SECURITY)}":
                "Enter the stub's year-to-date Social Security.",
            f"tax-ytd-{tax_id(_MEDICARE)}": "Enter the stub's year-to-date Medicare.",
            **{
                f"line-ytd-{world['lines'][key].id}":
                    f"Enter the stub's year-to-date {name} ($0.00 if none)."
                for key, name in (
                    ("health", "Health Insurance"), ("vision", "Vision"), ("dental", "Dental"),
                )
            },
        }

        stub = db.session.get(PayStub, stub.id)
        pay_stub_service.edit_stub(
            stub, example_figures(world), printed_totals(), fresh_ctx(world), TODAY,
        )
        db.session.commit()
        db.session.expire_all()
        saved = pay_stub_service.figures_of(db.session.get(PayStub, stub.id))
        assert saved.ytd_gross == YTD_GROSS
        assert {kind: tax.ytd for kind, tax in saved.withholdings.items()} == {
            tax_id(member): ytd for member, (_, ytd) in TAXES.items()
        }


class TestWhatAFigureMayBe:
    """None below this paycheck's figure; no tax above the year-to-date gross."""

    def test_the_gross_a_cent_below_the_printed_gross_is_refused(self, world):
        """``$2,999.61`` against a printed gross of ``$2,999.62``."""
        figures = dataclasses.replace(example_figures(world), ytd_gross=Decimal("2999.61"))
        assert _refusals(world, figures) == {
            "ytd_gross": (
                "The year-to-date gross, $2,999.61, is less than this paycheck's "
                "gross, $2,999.62.  The year to date includes this paycheck, so "
                "check both against the stub."
            ),
        }

    def test_the_gross_is_not_compared_with_a_printed_gross_that_failed_its_check(
        self, world,
    ):
        """A printed gross typed ``$3,999.62`` is refused, and the year to date is not.

        ``$2,999.62`` is below the mistyped ``$3,999.62`` but not below the
        gross the figures make, so blaming it would send the owner to the
        wrong box.
        """
        figures = dataclasses.replace(example_figures(world), ytd_gross=GROSS)
        errors = _refusals(world, figures, printed_gross=Decimal("3999.62"))
        assert "printed_gross" in errors
        assert "ytd_gross" not in errors

    def test_a_tax_a_cent_below_this_paychecks_is_refused(self, world):
        """Medicare's year to date ``$41.99`` against ``$42.00`` for this paycheck."""
        figures = _with_tax_ytd(example_figures(world), _MEDICARE, Decimal("41.99"))
        assert _refusals(world, figures) == {
            f"tax-ytd-{tax_id(_MEDICARE)}": (
                "The year-to-date Medicare, $41.99, is less than this paycheck's "
                "Medicare, $42.00.  The year to date includes this paycheck, so "
                "check both against the stub."
            ),
        }

    def test_a_tax_a_cent_above_the_year_to_date_gross_is_refused(self, world):
        """Federal's year to date ``$20,997.35`` against a gross of ``$20,997.34``."""
        figures = _with_tax_ytd(example_figures(world), _FEDERAL, Decimal("20997.35"))
        assert _refusals(world, figures) == {
            f"tax-ytd-{tax_id(_FEDERAL)}": (
                "The year-to-date Federal income tax, $20,997.35, is more than "
                "the year-to-date gross, $20,997.34.  No tax is taken from more "
                "pay than was paid, so check both against the stub."
            ),
        }

    def test_each_bound_itself_is_saved(self, world):
        """A year's first paycheck: each year to date EQUAL to this paycheck's figure.

        And a tax whose year to date equals the year-to-date gross.  Without
        this, a rule written one cent too tight would pass every refusal
        above.  Gross ``$2,999.62``, each tax its own amount, and federal
        raised to the gross itself.
        """
        figures = dataclasses.replace(example_figures(world), ytd_gross=GROSS)
        for member, (amount, _) in TAXES.items():
            figures = _with_tax_ytd(figures, member, amount)
        figures = _with_tax_ytd(figures, _FEDERAL, GROSS)
        stub_id = record_example(world, figures).id
        db.session.expire_all()
        saved = pay_stub_service.figures_of(db.session.get(PayStub, stub_id))
        assert saved.ytd_gross == GROSS
        assert saved.withholdings[tax_id(_FEDERAL)].ytd == GROSS
        assert saved.withholdings[tax_id(_MEDICARE)].ytd == Decimal("42.00")


class TestWhatTheDoorWrites:
    """The five are stored, an edit of one writes the stub's row, and the report says."""

    def test_a_record_stores_the_five_on_their_rows(self, world):
        """Read back by SQL, not through the session's identity map."""
        stub_id = record_example(world).id
        assert db.session.execute(text(
            "SELECT ytd_gross FROM salary.pay_stubs WHERE id = :id"
        ), {"id": stub_id}).scalar() == YTD_GROSS
        stored = dict(db.session.execute(text(
            "SELECT withholding_kind_id, ytd_amount FROM salary.pay_stub_withholdings "
            "WHERE pay_stub_id = :id"
        ), {"id": stub_id}).all())
        assert stored == {tax_id(member): ytd for member, (_, ytd) in TAXES.items()}

    def test_an_edit_of_one_tax_s_year_to_date_alone_writes_the_stub_row(self, world):
        """The stub's version moves 1 -> 2, so it guards a year-to-date-only edit.

        Medicare's year to date ``$294.00`` -> ``$294.50``; nothing else moves.
        Re-saving the same figures after it writes nothing: the version stays 2.
        """
        stub = record_example(world)
        assert stub.version_id == 1
        figures = _with_tax_ytd(example_figures(world), _MEDICARE, Decimal("294.50"))
        pay_stub_service.edit_stub(stub, figures, printed_totals(), fresh_ctx(world), TODAY)
        db.session.commit()
        db.session.expire_all()
        stub = db.session.get(PayStub, stub.id)
        assert stub.version_id == 2
        assert pay_stub_service.figures_of(stub).withholdings[
            tax_id(_MEDICARE)
        ].ytd == Decimal("294.50")

        pay_stub_service.edit_stub(stub, figures, printed_totals(), fresh_ctx(world), TODAY)
        db.session.commit()
        db.session.expire_all()
        assert db.session.get(PayStub, stub.id).version_id == 2

    def test_the_report_says_a_recorded_stub_records_them(self, world):
        """``True`` once the door has saved the five."""
        entered = record_example(world)
        assert pay_stub_service.stub_report(
            world["profile"], entered, fresh_ctx(world),
        ).year_to_date.everything is True

    def test_the_report_of_a_stub_saved_before_the_column_says_none(self, world):
        """The same stub, its five emptied past the door, reports none entered."""
        stub = db.session.get(PayStub, _saved_before_the_column(world))
        assert pay_stub_service.stub_report(
            world["profile"], stub, fresh_ctx(world),
        ).year_to_date.everything is False

    def test_the_report_counts_a_tax_s_figure_as_well_as_the_gross(self, world):
        """The gross recorded and Medicare's year to date not: not entered.

        The door writes all five or refuses, so only a write past it leaves
        this state; it is the case the report's second arm reads.
        """
        stub_id = record_example(world).id
        db.session.execute(text(
            "UPDATE salary.pay_stub_withholdings SET ytd_amount = NULL "
            "WHERE pay_stub_id = :id AND withholding_kind_id = :kind"
        ), {"id": stub_id, "kind": tax_id(_MEDICARE)})
        db.session.commit()
        db.session.expire_all()
        stub = db.session.get(PayStub, stub_id)
        assert stub.ytd_gross == YTD_GROSS
        assert pay_stub_service.stub_report(
            world["profile"], stub, fresh_ctx(world),
        ).year_to_date.everything is False
