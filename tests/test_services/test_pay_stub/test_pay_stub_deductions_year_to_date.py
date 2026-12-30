"""
Shekel Budget App -- the pay stub door's pre-tax deductions, year to date (step#7663).

Ruling#7701 has each save of a stub state, beside each pre-tax deduction, what
the stub's year-to-date column prints for it, on a paycheck that did not take
it as well.  Through the door (:mod:`app.services.pay_stub_service`):

* **which deductions are asked for one**: each pre-tax line the app takes on a
  paycheck of the stub's year up to it, and each the stub prints under a
  pre-tax kind, whatever the line's own (:class:`TestWhichDeductionsAreAsked`);
* **what is refused**: a blank one, one below this paycheck's figure, and one
  above the year-to-date gross, each bound itself admitted
  (:class:`TestWhatAFigureMayBe`); and the same three of a one-off of a
  pre-tax kind (:class:`TestAPreTaxOneOff`);
* **what is stored**: a deduction this paycheck did not take keeps its year to
  date at ``$0.00``, and one stated as nothing at all stores no row
  (:class:`TestWhatTheDoorWrites`);
* **what the saved stub's page reports** (:class:`TestTheReport`).

The worked example is ``tests/test_services/test_pay_stub/_pay_stub_example.py``'s: on
03-27 Health takes ``$280.00`` with ``$1,960.00`` for the year, Dental
``$35.00`` with ``$245.00``, Vision nothing on either, and the year-to-date
gross is ``$20,997.34``.
"""

import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.enums import PaycheckLineKindEnum, RecurrenceUnitEnum
from app.exceptions import PayStubRefused
from app.extensions import db
from app.models.pay_stub import PayStub
from app.services import pay_stub_service
from app.services.pay_stub_service import LineFigure, OneOffFigure, StubFigures
from app.services.pay_stub_year_to_date import RecordedYearToDate
from app.services.recurrence import (
    NEVER_ENDS,
    EndsOnDate,
    RecurrenceSpec,
    author_rule,
)
from tests._test_helpers import (
    empty_pay_stub_deductions_year_to_date,
    empty_pay_stub_year_to_date,
    rebuild_calendar,
)

from ._pay_stub_example import (
    GROSS,
    NET,
    PAYDAY,
    TODAY,
    YTD_GROSS,
    example_figures,
    fresh_ctx,
    kind_id,
    printed_totals,
    printed_under,
    record_example,
)

_PRE_TAX = PaycheckLineKindEnum.PRE_TAX_DEDUCTION
_PRE_FICA = PaycheckLineKindEnum.PRE_FICA_DEDUCTION
_POST_TAX = PaycheckLineKindEnum.POST_TAX_DEDUCTION
_NOTHING = Decimal("0.00")


def _with_line(figures: StubFigures, world: dict, key: str, **changes) -> StubFigures:
    """*figures* with one line's ``amount`` or ``ytd`` replaced."""
    line_id = world["lines"][key].id
    line_amounts = dict(figures.line_amounts)
    line_amounts[line_id] = dataclasses.replace(line_amounts[line_id], **changes)
    return dataclasses.replace(figures, line_amounts=line_amounts)


def _taken(world, key, *, first, last=None):
    """Have the line taken on every paycheck from the payday *first* to the day *last*."""
    calendar = fresh_ctx(world).calendar()
    author_rule(RecurrenceSpec(
        user_id=world["user_id"], unit=RecurrenceUnitEnum.PERIOD, starts_on=first,
        end_bound=EndsOnDate(on=last) if last is not None else NEVER_ENDS,
    ), calendar, world["lines"][key])
    db.session.commit()


def _asked(world, day=PAYDAY, printed=None):
    """The names of the lines a stub of *day* is asked the year to date of."""
    lines = pay_stub_service.year_to_date_lines(
        world["profile"], fresh_ctx(world), day, printed or {},
    )
    return [line.name for line in lines]


def _refusals(world, figures, *, net=NET, gross=GROSS):
    """Record *figures*; return the door's refusal map, asserting nothing was written."""
    with pytest.raises(PayStubRefused) as refused:
        record_example(world, figures, printed_net=net, printed_gross=gross)
    db.session.rollback()
    assert db.session.query(PayStub).count() == 0
    return refused.value.errors


def _field(world, key):
    """The form field a refusal of the line's year to date is filed under."""
    return f"line-ytd-{world['lines'][key].id}"


def _stored_lines(stub_id):
    """``{line id: (amount, year to date)}`` of one stub, read by SQL."""
    return {
        line_id: (amount, ytd) for line_id, amount, ytd in db.session.execute(text(
            "SELECT paycheck_line_id, amount, ytd_amount "
            "FROM salary.pay_stub_line_amounts WHERE pay_stub_id = :id"
        ), {"id": stub_id})
    }


class TestWhichDeductionsAreAsked:
    """The pre-tax lines of the stub's year up to it, and those the stub prints as one."""

    def test_a_line_this_paycheck_does_not_take_is_asked(self, world):
        """Dental, a month's first paycheck only, is asked on 03-27; Roth and Phone never are."""
        assert _asked(world) == ["Health Insurance", "Vision", "Dental"]

    def test_a_line_that_ended_is_asked_until_the_year_turns(self, world):
        """Vision ends 2026-02-28: asked on 03-27 and on 2026's last payday, not in 2027.

        The seeded owner is paid every 14 days from 2026-01-02, so the year's
        26th payday is 01-02 + 25 x 14 days = 12-18, and the next, 2027-01-01,
        opens the new year.
        """
        _taken(world, "vision", first=date(2026, 1, 2), last=date(2026, 2, 28))
        assert "Vision" in _asked(world)
        assert "Vision" in _asked(world, date(2026, 12, 18))
        assert _asked(world, date(2027, 1, 1)) == ["Health Insurance", "Dental"]

    def test_a_line_starting_on_a_later_paycheck_is_not_asked(self, world):
        """Vision starts 2026-04-10: not asked on 03-27, asked on 04-10 itself."""
        _taken(world, "vision", first=date(2026, 4, 10))
        assert _asked(world) == ["Health Insurance", "Dental"]
        assert "Vision" in _asked(world, date(2026, 4, 10))

    @pytest.mark.parametrize("kind", [_PRE_TAX, _PRE_FICA])
    def test_the_kind_the_stub_prints_a_line_under_decides(self, world, kind):
        """Roth printed under either pre-tax kind is asked; Health printed as post-tax is not."""
        lines = world["lines"]
        assert _asked(world, printed={
            lines["roth"].id: kind_id(kind), lines["health"].id: kind_id(_POST_TAX),
        }) == ["Vision", "Dental", "Roth IRA"]

    def test_a_line_the_stub_prints_is_asked_though_the_app_takes_it_later(self, world):
        """Vision starts 2026-04-10 in the app, and the 03-27 stub prints it."""
        _taken(world, "vision", first=date(2026, 4, 10))
        assert "Vision" in _asked(
            world, printed={world["lines"]["vision"].id: kind_id(_PRE_TAX)},
        )


class TestWhatAFigureMayBe:
    """Asked by name, never below this paycheck's figure, never above the year's gross."""

    def test_a_blank_one_is_refused_by_name(self, world):
        """Dental's year to date left blank: its box alone is named."""
        figures = _with_line(example_figures(world), world, "dental", ytd=None)
        assert _refusals(world, figures) == {
            _field(world, "dental"): "Enter the stub's year-to-date Dental ($0.00 if none).",
        }

    def test_a_line_the_form_left_out_is_refused_by_name(self, world):
        """Vision taken and nothing stated for it: a blank is not a figure."""
        figures = example_figures(world)
        del figures.line_amounts[world["lines"]["vision"].id]
        assert _refusals(world, figures) == {
            _field(world, "vision"): "Enter the stub's year-to-date Vision ($0.00 if none).",
        }

    def test_a_cent_below_this_paychecks_is_refused(self, world):
        """Health's ``$279.99`` for the year against ``$280.00`` for this paycheck."""
        figures = _with_line(
            example_figures(world), world, "health", ytd=Decimal("279.99"),
        )
        assert _refusals(world, figures) == {
            _field(world, "health"): (
                "The year-to-date Health Insurance, $279.99, is less than this "
                "paycheck's Health Insurance, $280.00.  The year to date includes "
                "this paycheck, so check both against the stub."
            ),
        }

    def test_a_cent_above_the_year_to_date_gross_is_refused(self, world):
        """Health's ``$20,997.35`` against a year-to-date gross of ``$20,997.34``."""
        figures = _with_line(
            example_figures(world), world, "health", ytd=Decimal("20997.35"),
        )
        assert _refusals(world, figures) == {
            _field(world, "health"): (
                "The year-to-date Health Insurance, $20,997.35, is more than the "
                "year-to-date gross, $20,997.34.  No deduction is taken from more "
                "pay than was paid, so check both against the stub."
            ),
        }

    @pytest.mark.parametrize("ytd", [Decimal("280.00"), YTD_GROSS])
    def test_each_bound_itself_is_saved(self, world, ytd):
        """This paycheck's own ``$280.00``, and the year-to-date gross itself."""
        stub = record_example(
            world, _with_line(example_figures(world), world, "health", ytd=ytd),
        )
        assert _stored_lines(stub.id)[world["lines"]["health"].id] == (Decimal("280.00"), ytd)

    def test_a_line_re_filed_as_pre_tax_is_asked_and_one_re_filed_away_is_not(self, world):
        """Roth printed as pre-tax needs its year to date; Health printed as post-tax does not.

        Roth's ``$110.00`` moves into the pre-tax deductions and Health's
        ``$280.00`` out of them.  Both leave the deposit either way, so the
        printed net still holds.
        """
        figures = printed_under(world, example_figures(world), roth=_PRE_TAX, health=_POST_TAX)
        figures = _with_line(figures, world, "health", ytd=None)
        assert _refusals(world, figures) == {
            _field(world, "roth"): "Enter the stub's year-to-date Roth IRA ($0.00 if none).",
        }


class TestAPreTaxOneOff:
    """An amount no paycheck line holds, under a pre-tax kind, states its year to date too."""

    @staticmethod
    def _figures(world, kind=_PRE_TAX, amount="55.00", ytd="55.00"):
        """The example with a one-off "Extra 401k" of *kind* in place of its "Retro pay"."""
        return example_figures(world, one_offs=(
            OneOffFigure("Extra 401k", kind_id(kind), Decimal(amount), ytd and Decimal(ytd)),
        ))

    @pytest.mark.parametrize("kind", [_PRE_TAX, _PRE_FICA])
    def test_it_is_stored_beside_its_amount(self, world, kind):
        """``$55.00`` this paycheck and ``$165.00`` for the year.

        gross 2884.62 + 60.00 = 2944.62; pre-tax 315.00 + 55.00 = 370.00;
        net 2944.62 - 370.00 - 472.00 - 110.00 = 1992.62.
        """
        stub = record_example(
            world, self._figures(world, kind, ytd="165.00"),
            printed_net=Decimal("1992.62"), printed_gross=Decimal("2944.62"),
        )
        db.session.expire_all()
        assert [(o.amount, o.ytd_amount) for o in stub.one_offs] == [
            (Decimal("55.00"), Decimal("165.00")),
        ]

    def test_it_is_refused_by_name_under_its_row(self, world):
        """Blank, a cent below its own figure, and a cent above the year-to-date gross."""
        shown = {"net": Decimal("1992.62"), "gross": Decimal("2944.62")}
        assert _refusals(world, self._figures(world, ytd=None), **shown) == {
            "one_off:0": "Enter the stub's year-to-date Extra 401k ($0.00 if none).",
        }
        below = _refusals(world, self._figures(world, ytd="54.99"), **shown)
        assert below.keys() == {"one_off:0"}
        assert below["one_off:0"].startswith(
            "The year-to-date Extra 401k, $54.99, is less than this paycheck's Extra 401k, $55.00."
        )
        above = _refusals(world, self._figures(world, ytd="20997.35"), **shown)
        assert above.keys() == {"one_off:0"}
        assert above["one_off:0"].startswith(
            "The year-to-date Extra 401k, $20,997.35, is more than the year-to-date gross, "
        )

    def test_one_of_no_pre_tax_kind_is_not_asked(self, world):
        """The example's taxable "Retro pay" states none, and the stub saves."""
        stub = record_example(world)
        assert [o.ytd_amount for o in stub.one_offs] == [None]

    def test_a_name_that_clashes_is_the_message_its_row_shows(self, world):
        """Named like the Dental line AND without its year to date: the name comes first.

        A row holds one message, and entered on the line instead the one-off
        needs no year to date at all.
        """
        figures = example_figures(world, one_offs=(
            OneOffFigure("dental", kind_id(_PRE_TAX), Decimal("55.00")),
        ))
        assert _refusals(
            world, figures, net=Decimal("1992.62"), gross=Decimal("2944.62"),
        ) == {"one_off:0": (
            "'dental' is your paycheck line 'Dental'; enter it on the line instead."
        )}


class TestWhatTheDoorWrites:
    """Each year to date beside its amount; a deduction stated as nothing stores no row."""

    def test_each_is_stored_beside_its_amount_and_only_the_pre_tax_ones(self, world):
        """Read by SQL: Health and Dental with theirs, Roth and Phone without, Vision no row."""
        lines = world["lines"]
        assert _stored_lines(record_example(world).id) == {
            lines["health"].id: (Decimal("280.00"), Decimal("1960.00")),
            lines["dental"].id: (Decimal("35.00"), Decimal("245.00")),
            lines["roth"].id: (Decimal("110.00"), None),
            lines["phone"].id: (Decimal("60.00"), None),
        }

    def test_a_deduction_this_paycheck_did_not_take_keeps_its_year_to_date(self, world):
        """Dental at ``$0.00`` with ``$245.00`` for the year: a row, and the net up ``$35.00``."""
        figures = _with_line(example_figures(world), world, "dental", amount=_NOTHING)
        stub = record_example(world, figures, printed_net=NET + 35)
        assert _stored_lines(stub.id)[world["lines"]["dental"].id] == (
            _NOTHING, Decimal("245.00"),
        )

    def test_one_stated_as_nothing_leaves_its_line_deletable(self, world):
        """Vision at ``$0.00`` for both is not on the stub, so the line may still be deleted.

        Nor does re-saving the same figures write anything: the version
        stays 1.
        """
        stub = record_example(world)
        assert pay_stub_service.line_delete_refusal(world["lines"]["vision"]) is None
        pay_stub_service.edit_stub(
            stub, example_figures(world), printed_totals(), fresh_ctx(world), TODAY,
        )
        db.session.commit()
        assert stub.version_id == 1

    def test_an_edit_to_nothing_removes_the_row(self, world):
        """Dental re-stated as ``$0.00`` for both: its row goes, and the net rises ``$35.00``."""
        stub = record_example(world)
        figures = _with_line(
            example_figures(world), world, "dental", amount=_NOTHING, ytd=_NOTHING,
        )
        pay_stub_service.edit_stub(
            stub, figures, printed_totals(NET + 35), fresh_ctx(world), TODAY,
        )
        db.session.commit()
        assert world["lines"]["dental"].id not in _stored_lines(stub.id)
        assert stub.version_id == 2

    def test_an_edit_of_one_year_to_date_alone_writes_the_stub_row(self, world):
        """Health's ``$1,960.00`` becomes ``$1,960.50``: the version moves 1 -> 2, once."""
        stub = record_example(world)
        figures = _with_line(
            example_figures(world), world, "health", ytd=Decimal("1960.50"),
        )
        for _ in range(2):
            pay_stub_service.edit_stub(
                stub, figures, printed_totals(), fresh_ctx(world), TODAY,
            )
            db.session.commit()
            assert stub.version_id == 2
        assert _stored_lines(stub.id)[world["lines"]["health"].id][1] == Decimal("1960.50")

    def test_figures_of_reads_back_what_was_stated(self, world):
        """A saved stub's figures carry each year to date, a one-off's among them."""
        figures = dataclasses.replace(
            example_figures(world),
            one_offs=(OneOffFigure("Extra 401k", kind_id(_PRE_TAX), Decimal("55.00"),
                                   Decimal("165.00")),),
        )
        stub = record_example(
            world, figures, printed_net=Decimal("1992.62"), printed_gross=Decimal("2944.62"),
        )
        db.session.expire_all()
        saved = pay_stub_service.figures_of(db.session.get(PayStub, stub.id))
        assert saved.one_offs == figures.one_offs
        health = world["lines"]["health"]
        assert saved.line_amounts[health.id] == LineFigure(
            health.paycheck_line_kind_id, Decimal("280.00"), Decimal("1960.00"),
        )


class TestTheReport:
    """What the saved stub's page says is entered, and which lines it compares."""

    def _report(self, world, stub):
        """The stub's report, freshly read."""
        db.session.expire_all()
        return pay_stub_service.stub_report(
            world["profile"], db.session.get(PayStub, stub.id), fresh_ctx(world),
        )

    def test_it_tells_the_deductions_missing_from_the_whole_column_missing(self, world):
        """All entered; the deductions' emptied, the gross's and taxes' kept; then all emptied.

        The records hold 2026 from its first payday, 01-02, so the year waits
        for no stub.
        """
        stub = record_example(world)
        assert self._report(world, stub).year_to_date == RecordedYearToDate(True, True, False)

        empty_pay_stub_deductions_year_to_date(stub.id)
        assert self._report(world, stub).year_to_date == RecordedYearToDate(True, False, False)

        empty_pay_stub_year_to_date(stub.id)
        assert self._report(world, stub).year_to_date == RecordedYearToDate(False, False, False)

    def test_a_year_the_records_open_inside_waits_for_a_stub(self, world):
        """The records open on 03-13: 2026 waits for the 03-27 stub's deductions.

        Not for a stub switched off, which starts no year; and not once a
        stub of 03-13 with its whole column has started it.
        """
        rebuild_calendar(world["user_id"], date(2026, 3, 13), 10, 14)
        stub = record_example(world)
        empty_pay_stub_deductions_year_to_date(stub.id)
        db.session.commit()
        assert self._report(world, stub).year_to_date.tax_year_waits is True

        pay_stub_service.set_use_for_pricing(db.session.get(PayStub, stub.id), False)
        db.session.commit()
        assert self._report(world, stub).year_to_date.tax_year_waits is False

        pay_stub_service.set_use_for_pricing(db.session.get(PayStub, stub.id), True)
        record_example(world, example_figures(world, payday=date(2026, 3, 13)))
        db.session.commit()
        assert self._report(world, stub).year_to_date == RecordedYearToDate(True, False, False)

    def test_a_year_to_date_alone_is_no_disagreement(self, world):
        """Dental on 03-27 at ``$0.00`` with ``$245.00``: the app does not take it either.

        No money moved on it on either side, so the comparison leaves it out,
        where a ``$35.00`` Dental is listed as not taken this payday.
        """
        figures = _with_line(example_figures(world), world, "dental", amount=_NOTHING)
        report = self._report(world, record_example(world, figures, printed_net=NET + 35))
        assert [line.name for line in report.lines] == [
            "Health Insurance", "Vision", "Roth IRA", "Phone Allowance",
        ]
        assert report.disagreements == 2

    def test_a_year_to_date_alone_under_another_kind_is_listed(self, world):
        """The same Dental printed under the other pre-tax kind: its kind differs, so it shows."""
        figures = printed_under(
            world, _with_line(example_figures(world), world, "dental", amount=_NOTHING),
            dental=_PRE_FICA,
        )
        report = self._report(world, record_example(world, figures, printed_net=NET + 35))
        dental = {line.name: line for line in report.lines}["Dental"]
        assert (dental.on_stub, dental.in_app, dental.kind_agrees) == (None, None, False)
        assert report.disagreements == 3

    def test_a_deduction_the_app_takes_and_the_stub_did_not_disagrees(self, world):
        """Health at ``$0.00`` with its year to date, beside the app's ``$280.00``."""
        figures = _with_line(example_figures(world), world, "health", amount=_NOTHING)
        report = self._report(world, record_example(world, figures, printed_net=NET + 280))
        health = {line.name: line for line in report.lines}["Health Insurance"]
        assert (health.on_stub, health.in_app, health.agrees) == (None, Decimal("280.00"), False)
