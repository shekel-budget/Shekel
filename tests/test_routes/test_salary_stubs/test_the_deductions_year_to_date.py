"""The stub form's pre-tax deductions, each with its year to date (step#7663), through the routes.

Ruling#7701 put each pre-tax deduction's year to date beside it on the Pay
Stub page, in a "Pre-tax deductions" group that comes first and holds the ones
this paycheck did not take, each required on every save.  Which lines are
asked, and what is refused of a figure, is the service's
(``test_pay_stub_deductions_year_to_date.py``); this grades the page and the
reading of the form.

The figures are the service suite's worked example: on 03-27 Health's year to
date is ``$1,960.00``, Dental's ``$245.00``, and Vision's ``$0.00``, which the
app takes and the stub does not print.
"""

from datetime import date
from html import unescape

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.paycheck_line import PaycheckLine
from app.services import pay_stub_service
from app.services.pay_calendar import calendar_for
from app.services.recurrence import RecurrenceSpec, author_rule
from tests._test_helpers import (
    empty_pay_stub_deductions_year_to_date,
    empty_pay_stub_year_to_date,
    rebuild_calendar,
)

from ._helpers import (
    _PAYDAY,
    _control,
    _control_order,
    _feedback_after,
    _line_ytd_field,
    _payload,
    _printed_under,
    _record,
    _stub,
)

_PRE_TAX = PaycheckLineKindEnum.PRE_TAX_DEDUCTION
_POST_TAX = PaycheckLineKindEnum.POST_TAX_DEDUCTION

#: What a saved stub's page says while its deductions' year to date is missing
#: and its gross's and taxes' are not, and its two endings: one of a stub whose
#: tax year waits for the figures, and one of any other.
_DEDUCTIONS_MISSING = (
    "The year-to-date figures of this stub's pre-tax deductions aren't entered yet. Copy "
    "them from the stub's year-to-date column into the boxes below"
)
_THE_TAB_CAN = ", and the Taxes tab can work out your 2026 refund."
_NEXT_TIME = " the next time you save it."

#: The older note, of a stub that records none of the column.
_NONE_YET = "This stub's year-to-date figures aren't entered yet."


def _words(html: str) -> str:
    """The page's text with its whitespace run together and its entities read."""
    return " ".join(unescape(html).split())


def _new_form(client, world):
    """The entry form for the example's payday."""
    return client.get(
        f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}",
    ).data.decode()


def _row(stub, world, key):
    """``(amount, year to date)`` the stub stores for one line, or ``None`` with no row."""
    return {
        row.paycheck_line_id: (row.amount, row.ytd_amount) for row in stub.line_amounts
    }.get(world["lines"][key])


class TestTheGroup:
    """The pre-tax deductions first, each beside its year to date."""

    def test_each_box_follows_its_deduction_and_is_required(self, auth_client, world):
        """In order: a deduction's kind, its amount, its year to date; no other line has one.

        Dental is there on 03-27, which does not take it.
        """
        html = _new_form(auth_client, world)
        order = _control_order(html)
        lines = world["lines"]
        at = order.index(f"line-kind-{lines['health']}")
        assert order[at:at + 9] == [
            name for key in ("health", "vision", "dental") for name in (
                f"line-kind-{lines[key]}", f"line-{lines[key]}", _line_ytd_field(world, key),
            )
        ]
        assert sum(name.startswith("line-ytd-") for name in order) == 3
        dental = _line_ytd_field(world, "dental")
        assert f'<label for="{dental}" class="form-label">Dental, year to date</label>' in html
        assert " required" in _control(html, dental)
        assert " required" not in _control(html, f"line-{lines['dental']}")
        assert html.index("Pre-tax deductions</h6>") < html.index(
            "Your other paycheck lines on this payday</h6>"
        )

    def test_a_job_with_no_pre_tax_deduction_reads_as_it_did(self, auth_client, world):
        """The three filed as post-tax: no group, no box, and the older heading."""
        for key in ("health", "vision", "dental"):
            line = db.session.get(PaycheckLine, world["lines"][key])
            line.paycheck_line_kind_id = ref_cache.paycheck_line_kind_id(_POST_TAX)
        db.session.commit()
        html = _new_form(auth_client, world)
        assert "Pre-tax deductions</h6>" not in html
        assert "line-ytd-" not in html
        assert "Paycheck lines the app takes on this payday</h6>" in html
        assert "<summary>Your other paycheck lines (1)</summary>" in html


class TestARefusalFilesUnderItsBox:
    """A missing or impossible figure re-renders the typed form, writing nothing."""

    def test_a_missing_one_is_refused_under_its_box(self, auth_client, world):
        """A 422, the message under Dental's box, and every typed figure kept."""
        dental = _line_ytd_field(world, "dental")
        response = _record(auth_client, world, **{dental: ""})
        assert response.status_code == 422
        html = response.data.decode()
        assert _feedback_after(html, dental) == (
            "Enter the stub's year-to-date Dental ($0.00 if none)."
        )
        assert "is-invalid" in _control(html, dental)
        assert 'value="1960.00"' in _control(html, _line_ytd_field(world, "health"))
        assert 'value="35.00"' in _control(html, f"line-{world['lines']['dental']}")
        assert db.session.query(PayStub).count() == 0

    @pytest.mark.parametrize("typed, words", [
        ("abc", "Not a valid number."),
        ("279.99", "The year-to-date Health Insurance, $279.99, is less than this paycheck's "
                   "Health Insurance, $280.00. The year to date includes this paycheck, so "
                   "check both against the stub."),
    ])
    def test_an_unreadable_or_impossible_one_is_refused_under_its_box(
        self, auth_client, world, typed, words,
    ):
        """``abc``, and a cent below this paycheck's ``$280.00``."""
        health = _line_ytd_field(world, "health")
        response = _record(auth_client, world, **{health: typed})
        assert response.status_code == 422
        assert _feedback_after(response.data.decode(), health) == words
        assert db.session.query(PayStub).count() == 0


    def test_an_edit_onto_a_later_payday_shows_the_box_it_refuses(
        self, auth_client, world, seed_user,
    ):
        """The 03-13 stub moved onto 03-27, where Vision starts: refused under Vision's box.

        The refused page is drawn for the stub's saved payday, on which no
        year to date is asked of Vision, so its box is there for the refusal.
        """
        line = db.session.get(PaycheckLine, world["lines"]["vision"])
        author_rule(RecurrenceSpec(
            user_id=seed_user["user"].id, unit=RecurrenceUnitEnum.PERIOD,
            starts_on=date(2026, 3, 27),
        ), calendar_for(seed_user["user"].id), line)
        db.session.commit()
        vision = _line_ytd_field(world, "vision")
        assert _record(
            auth_client, world, payday="2026-03-13", **{vision: ""},
        ).status_code == 302
        stub = _stub()
        assert vision not in _control_order(
            auth_client.get(f"/salary/stubs/{stub.id}").data.decode(),
        )
        payload = {**_payload(world, **{vision: ""}), "version_id": str(stub.version_id)}
        refused = auth_client.post(f"/salary/stubs/{stub.id}/edit", data=payload)
        assert refused.status_code == 422
        assert _feedback_after(refused.data.decode(), vision) == (
            "Enter the stub's year-to-date Vision ($0.00 if none)."
        )


class TestALineThisPaycheckDidNotTake:
    """A blank amount beside a year to date is ``$0.00``; both ``$0.00`` is no row."""

    def test_its_year_to_date_alone_is_saved_and_read_back(self, auth_client, world):
        """Dental's amount blank, ``$245.00`` for the year; the net is up its ``$35.00``.

        The saved page fills both boxes, the amount's with the ``$0.00`` the
        stub now records.
        """
        response = _record(
            auth_client, world,
            **{f"line-{world['lines']['dental']}": "", "printed_net": "2137.62"},
        )
        assert response.status_code == 302, response.data.decode()[:2000]
        stored = _row(_stub(), world, "dental")
        assert [str(figure) for figure in stored] == ["0.00", "245.00"]
        html = auth_client.get(response.headers["Location"]).data.decode()
        assert 'value="245.00"' in _control(html, _line_ytd_field(world, "dental"))
        assert 'value="0.00"' in _control(html, f"line-{world['lines']['dental']}")

    def test_one_stated_as_nothing_shows_as_nothing_and_saves_again(self, auth_client, world):
        """Vision's ``$0.00`` stores no row, and its box is filled, so the page re-saves as it is.

        The re-save posts what the saved page shows and writes nothing.
        """
        _record(auth_client, world)
        stub = _stub()
        assert _row(stub, world, "vision") is None
        html = auth_client.get(f"/salary/stubs/{stub.id}").data.decode()
        assert 'value="0.00"' in _control(html, _line_ytd_field(world, "vision"))
        assert 'value=""' in _control(html, f"line-{world['lines']['vision']}")
        payload = {**_payload(world), "version_id": str(stub.version_id)}
        assert auth_client.post(
            f"/salary/stubs/{stub.id}/edit", data=payload,
        ).status_code == 302
        assert _stub().version_id == 1


class TestALineReFiled:
    """The box follows the heading the stub prints the line under (**R-SAL58**)."""

    def test_one_moved_to_pre_tax_comes_back_with_its_box(self, auth_client, world):
        """Roth filed as pre-tax: refused by name, its box drawn beside it, and then saved.

        The form drew no box for it, so nothing is posted for one the first
        time.  Its ``$110.00`` leaves the deposit either way, so the net holds.
        """
        roth = _line_ytd_field(world, "roth")
        payload = _printed_under(world, _payload(world), roth=_PRE_TAX)
        door = f"/salary/{world['profile_id']}/stubs"
        refused = auth_client.post(door, data=payload)
        assert refused.status_code == 422
        html = refused.data.decode()
        assert _feedback_after(html, roth) == (
            "Enter the stub's year-to-date Roth IRA ($0.00 if none)."
        )
        order = _control_order(html)
        assert order[order.index(f"line-{world['lines']['roth']}") + 1] == roth

        saved = auth_client.post(door, data={**payload, roth: "770.00"})
        assert saved.status_code == 302, saved.data.decode()[:2000]
        assert [str(figure) for figure in _row(_stub(), world, "roth")] == ["110.00", "770.00"]

    def test_one_moved_off_pre_tax_stores_no_year_to_date(self, auth_client, world):
        """Health filed as post-tax with its box still filled: the figure is not kept."""
        payload = _printed_under(world, _payload(world), health=_POST_TAX)
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 302, response.data.decode()[:2000]
        amount, ytd = _row(_stub(), world, "health")
        assert (str(amount), ytd) == ("280.00", None)


class TestAOneOff:
    """A one-off's box is drawn, and its figure kept, under a pre-tax kind alone."""

    @staticmethod
    def _with_extra(world, kind=_PRE_TAX, ytd=""):
        """The example's form with a ``$55.00`` one-off "Extra 401k" in place of its "Retro pay".

        gross 2884.62 + 60.00 = 2944.62; net 2944.62 - 315.00 - 55.00 - 472.00
        - 110.00 = 1992.62, under any kind that leaves the deposit.
        """
        payload = _payload(
            world, one_off=("Extra 401k", "55.00"),
            printed_gross="2944.62", printed_net="1992.62",
        )
        payload["one_off_kind"] = [str(ref_cache.paycheck_line_kind_id(kind)), ""]
        payload["one_off_ytd"] = [ytd, ""]
        return payload

    def test_one_this_paycheck_did_not_take_is_entered_at_nothing(self, auth_client, world):
        """The page says how, and it saves so: ``$0.00`` beside ``$165.00`` for the year.

        gross 2884.62 + 60.00 = 2944.62; net 2944.62 - 315.00 - 472.00 -
        110.00 = 2047.62.
        """
        assert (
            "If the stub prints only a year to date for a one-time pre-tax deduction, enter "
            "it at 0.00 with its year to date."
        ) in _words(_new_form(auth_client, world))
        payload = self._with_extra(world, ytd="165.00")
        payload["one_off_amount"] = ["0.00", ""]
        payload["printed_net"] = "2047.62"
        saved = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert saved.status_code == 302, saved.data.decode()[:2000]
        assert [(str(o.amount), str(o.ytd_amount)) for o in _stub().one_offs] == [
            ("0.00", "165.00"),
        ]

    def test_a_blank_row_hides_its_box(self, auth_client, world):
        """A new form's two rows post the field, blank, and show no box for it."""
        html = _new_form(auth_client, world)
        assert html.count('<input type="hidden" name="one_off_ytd" value="">') == 2
        assert "One-off year to date" not in html

    def test_a_pre_tax_one_without_it_comes_back_with_its_box(self, auth_client, world):
        """Refused by name under its row, the box drawn there; filled, it saves and shows."""
        door = f"/salary/{world['profile_id']}/stubs"
        refused = auth_client.post(door, data=self._with_extra(world))
        assert refused.status_code == 422
        html = refused.data.decode()
        assert "Enter the stub's year-to-date Extra 401k ($0.00 if none)." in unescape(html)
        assert html.count('aria-label="One-off year to date"') == 1

        saved = auth_client.post(door, data=self._with_extra(world, ytd="165.00"))
        assert saved.status_code == 302, saved.data.decode()[:2000]
        assert [str(o.ytd_amount) for o in _stub().one_offs] == ["165.00"]
        page = auth_client.get(saved.headers["Location"]).data.decode()
        assert 'value="165.00"' in _control(page, "one_off_ytd")

    def test_an_unreadable_one_is_refused_by_its_name(self, auth_client, world):
        """``-1`` in the box: the row's message names the field."""
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs", data=self._with_extra(world, ytd="-1"),
        )
        assert response.status_code == 422
        assert "Year to date: " in unescape(response.data.decode())
        assert db.session.query(PayStub).count() == 0

    def test_one_moved_off_pre_tax_stores_none(self, auth_client, world):
        """Filed as post-tax with its box still filled: the figure is not kept."""
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=self._with_extra(world, _POST_TAX, ytd="165.00"),
        )
        assert response.status_code == 302, response.data.decode()[:2000]
        assert [o.ytd_amount for o in _stub().one_offs] == [None]


class TestASavedStubsPage:
    """The page says which of the stub's figures are missing, and what they are for."""

    def _page(self, client):
        """The one stub's page, as text."""
        return _words(client.get(f"/salary/stubs/{_stub().id}").data.decode())

    def test_a_whole_stub_says_nothing(self, auth_client, world):
        """No note of either kind."""
        _record(auth_client, world)
        page = self._page(auth_client)
        assert _DEDUCTIONS_MISSING not in page
        assert _NONE_YET not in page

    def test_one_without_its_deductions_says_so_and_its_boxes_are_empty(
        self, auth_client, world, seed_user,
    ):
        """The gross's and taxes' entered: the deductions' note, and the older one gone.

        The records open on 03-13, so 2026's refund waits for these figures.
        Vision's box is empty too: nothing says the stub printed ``$0.00``.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 3, 13), 10, 14)
        _record(auth_client, world)
        empty_pay_stub_deductions_year_to_date(_stub().id)
        page = self._page(auth_client)
        assert _DEDUCTIONS_MISSING + _THE_TAB_CAN in page
        assert _NONE_YET not in page
        html = auth_client.get(f"/salary/stubs/{_stub().id}").data.decode()
        for key in ("health", "vision", "dental"):
            assert 'value=""' in _control(html, _line_ytd_field(world, key)), key

    def test_one_whose_year_waits_for_nothing_is_promised_nothing(self, auth_client, world):
        """The records hold 2026 from 01-02, so the tab has its refund: no copying for it."""
        _record(auth_client, world)
        empty_pay_stub_deductions_year_to_date(_stub().id)
        page = self._page(auth_client)
        assert _DEDUCTIONS_MISSING + _NEXT_TIME in page
        assert "Taxes tab can work out" not in page

    def test_one_not_used_for_pricing_is_promised_nothing(self, auth_client, world, seed_user):
        """The tab starts from a stub used for pricing alone, so 2026 waits for another."""
        rebuild_calendar(seed_user["user"].id, date(2026, 3, 13), 10, 14)
        _record(auth_client, world)
        stub = _stub()
        empty_pay_stub_deductions_year_to_date(stub.id)
        pay_stub_service.set_use_for_pricing(stub, False)
        db.session.commit()
        page = self._page(auth_client)
        assert _DEDUCTIONS_MISSING + _NEXT_TIME in page
        assert "Taxes tab can work out" not in page

    def test_one_recording_none_of_the_column_keeps_the_older_note(self, auth_client, world):
        """Every figure of the column missing is one fact, said once."""
        _record(auth_client, world)
        empty_pay_stub_year_to_date(_stub().id)
        page = self._page(auth_client)
        assert _NONE_YET in page
        assert _DEDUCTIONS_MISSING not in page
