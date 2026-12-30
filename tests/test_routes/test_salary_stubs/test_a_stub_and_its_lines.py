"""What a stub write moves, today's paycheck, and how a saved stub's lines read: the kind each is
printed under, the one-off sentence, and a line a stub names refusing its delete.
"""

import re

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.paycheck_line import PaycheckLine
from app.models.salary_profile import SalaryProfile
from app.services.balance_at import BalanceContext

from ._helpers import (
    _PAYDAY,
    _tax_field,
    _payload,
    _printed_under,
    _record,
    _stub,
    _ONE_OFF_SENTENCE,
)


def _todays_net(world):
    """Today's paycheck net, priced by a pass built now -- what a write must move."""
    db.session.expire_all()
    profile = db.session.get(SalaryProfile, world["profile_id"])
    ctx = BalanceContext.build(profile.user_id)
    period = ctx.calendar().period_containing(ctx.as_of)
    return ctx.paychecks().for_profile(profile).at(period).earnings.net_pay


class TestAStubWriteMovesTodaysPaycheck:
    """Each stub door moves today's paycheck, as a pass built after it prices it.

    Plan step salary:S11-c-2c: a stub prices the taxes of every paycheck on
    or after its payday (ruling R-SAL100), so recording, editing or switching
    one moves today's paycheck, the Recurring page's Amount for the salary
    row (``obligations_aggregator.todays_price``), as the calibration doors
    it replaced did.  The stub here is dated 03-13, the payday of today's
    paycheck (today is 03-20), so it prices that paycheck; every door is
    driven with the form the page emits (the worked example's payload,
    pinned to the rendered controls above).  The figure is the pricer's own,
    read by a pass built after the write, and each case proves the write
    moved it.  **These cases graded the doors' regeneration (review M3)
    through the amount it stored on the salary template, until plan step
    X-bp deleted that re-statement**: the paycheck is priced live, so what a
    stub write must do is reach the pricer, and a stub changes no row the
    regeneration redraws.
    """

    _TODAY_PAYDAY = "2026-03-13"

    def test_recording_a_stub_moves_the_paycheck_it_prices(self, auth_client, paid_world):
        """The formulas' net before; the stub-priced net after."""
        formulas_net = _todays_net(paid_world)

        response = _record(auth_client, paid_world, payday=self._TODAY_PAYDAY)

        assert response.status_code == 302
        assert _todays_net(paid_world) != formulas_net

    def test_editing_a_stub_moves_the_paycheck_it_now_prices(self, auth_client, paid_world):
        """Federal $150.00 -> $250.00 on the stub moves today's paycheck."""
        _record(auth_client, paid_world, payday=self._TODAY_PAYDAY)
        before = _todays_net(paid_world)
        stub = _stub()
        payload = _payload(paid_world, payday=self._TODAY_PAYDAY, printed_net="2002.62")
        payload[_tax_field(WithholdingKindEnum.FEDERAL_INCOME)] = "250.00"
        payload["version_id"] = str(stub.version_id)

        response = auth_client.post(f"/salary/stubs/{stub.id}/edit", data=payload)

        assert response.status_code == 302
        assert _todays_net(paid_world) != before

    def test_switching_a_stub_off_and_on_moves_each_paycheck(self, auth_client, paid_world):
        """Off: the formulas' net; on again: the stub's."""
        formulas_net = _todays_net(paid_world)
        _record(auth_client, paid_world, payday=self._TODAY_PAYDAY)
        stub_net = _todays_net(paid_world)
        assert stub_net != formulas_net
        stub_id = _stub().id

        off = auth_client.post(
            f"/salary/stubs/{stub_id}/pricing",
            data={"use_for_pricing": "off", "version_id": "1"},
        )
        assert off.status_code == 302
        assert _todays_net(paid_world) == formulas_net

        on = auth_client.post(
            f"/salary/stubs/{stub_id}/pricing",
            data={"use_for_pricing": "on", "version_id": "2"},
        )
        assert on.status_code == 302
        assert _todays_net(paid_world) == stub_net


def _selected(html, name):
    """The values of the options selected in the select named *name*."""
    start = html.index(f'name="{name}"')
    select = html[start:html.index("</select>", start)]
    return re.findall(r'<option value="([^"]+)" selected>', select)


class TestTheKindAStubPrints:
    """R-SAL58: each line's kind is the one the STUB prints it under, pre-set to the line's."""

    def test_the_new_form_presets_each_line_to_its_own_kind(self, auth_client, world):
        """All five lines, taken or not, offer their own kind selected."""
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}",
        )
        html = response.data.decode()
        for key, line_id in world["lines"].items():
            assert _selected(html, f"line-kind-{line_id}") == [str(world["kinds"][key])], key

    def test_a_line_printed_under_another_heading_is_recorded_and_reported(
        self, auth_client, world,
    ):
        """Phone posted as an AFTER-TAX earning: stored so, listed, and pre-set so on its page.

        The net is $2,102.62 either way (an earning joins the deposit whether
        taxed or not, once the taxes are typed), and R-SAL99 reads the printed
        gross as base pay plus the TAXABLE earnings, $2,939.62 here, so the
        record passes both checks and the REPORT is what shows the heading
        differs.
        """
        after_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.AFTER_TAX_EARNING)
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_printed_under(
                world, _payload(world, printed_gross="2939.62"),
                phone=PaycheckLineKindEnum.AFTER_TAX_EARNING,
            ),
        )
        assert response.status_code == 302
        phone = world["lines"]["phone"]
        assert {
            r.paycheck_line_id: r.paycheck_line_kind_id for r in _stub().line_amounts
        }[phone] == after_tax
        page = auth_client.get(response.headers["Location"]).data.decode()
        assert "$2,102.62" in page
        assert "4 paycheck lines" in page
        assert "After-tax earning</span> on the stub" in page
        assert "kind differs" in page
        assert _selected(page, f"line-kind-{phone}") == [str(after_tax)]

    def test_a_line_whose_kind_and_figure_both_differ_says_so(self, auth_client, world):
        """Phone printed as an AFTER-TAX earning of $65.00; the app takes $60.00 taxable.

        gross 2884.62 + 55.00 = 2939.62; net 2939.62 - 315.00 - 472.00 - 110.00
        + 65.00 = 2107.62: the printed gross and net the record carries.
        """
        phone = world["lines"]["phone"]
        payload = _printed_under(
            world, _payload(world, printed_net="2107.62", printed_gross="2939.62"),
            phone=PaycheckLineKindEnum.AFTER_TAX_EARNING,
        )
        payload[f"line-{phone}"] = "65.00"
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 302
        page = auth_client.get(response.headers["Location"]).data.decode()
        assert "$2,107.62" in page
        assert "kind and figure differ" in page

    def test_a_filled_line_without_its_kind_is_refused_on_that_field(
        self, auth_client, world,
    ):
        """A crafted post dropping Phone's kind is a 422 on that select, and nothing is written."""
        payload = _payload(world)
        phone = world["lines"]["phone"]
        del payload[f"line-kind-{phone}"]
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        html = response.data.decode()
        select = html[html.index(f'name="line-kind-{phone}"') - 200:]
        assert "is-invalid" in select[:select.index("</select>")]
        assert "Not a valid id." in html
        assert db.session.query(PayStub).count() == 0

    def test_the_stub_page_keeps_its_kinds_after_its_line_is_re_kinded(
        self, auth_client, world,
    ):
        """Finding SAL-567: Phone's LINE turns post-tax; the stub still nets $2,102.62.

        Its page lists the heading mismatch, and its form offers the kind the
        STUB recorded, not the line's new one.
        """
        taxable = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.TAXABLE_EARNING)
        _record(auth_client, world)
        phone = world["lines"]["phone"]
        db.session.get(PaycheckLine, phone).paycheck_line_kind_id = (
            ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.POST_TAX_DEDUCTION)
        )
        db.session.commit()
        page = auth_client.get(f"/salary/stubs/{_stub().id}").data.decode()
        assert "$2,102.62" in page
        assert "Taxable earning</span> on the stub" in page
        assert "Post-tax deduction</span> in the app" in page
        assert _selected(page, f"line-kind-{phone}") == [str(taxable)]


class TestTheOneOffSentence:
    """R-SAL123's rule on the saved stub's page, in R-SAL126's words (plan step S11-c-2c).

    The page shows the sentence exactly when the engine's picker treats the
    stub as one of other lines: a one-off of a kind a tax formula reads -- a
    taxable earning or a pre-tax deduction -- carrying money.  The service flag
    behind it is graded in ``test_pay_stub_service.py``; this grades what the
    page RENDERS, which the delta review measured no test reading (three
    template mutations survived every stub test).  No earlier wording is on
    the page: fork 8b's "matches no normal paycheck", R-SAL123's "with your
    usual lines" (false for a switched-off stub and for a paycheck whose lines
    are not the usual ones) and R-SAL125's "with the same lines as that
    paycheck" (false where both stubs carry such a one-off).  R-SAL126 gives
    the gist in plain words and leaves the exact answer to the card that
    names each paycheck's stub; the developer refused a full statement of the
    rule as too long for the page.
    """

    @pytest.mark.parametrize(("kind", "amount", "gross", "net", "shown"), [
        # gross 2884.62 + Phone 60.00 + 55.00 = 2999.62;
        # net 2999.62 - 315.00 - 472.00 - 110.00 = 2102.62
        (PaycheckLineKindEnum.TAXABLE_EARNING, "55.00", "2999.62", "2102.62", True),
        # gross 2884.62 + 60.00 = 2944.62; net 2944.62 - 315.00 - 55.00 - 472.00 - 110.00
        # = 1992.62
        (PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "55.00", "2944.62", "1992.62", True),
        # gross 2944.62; net 2944.62 - 315.00 - 472.00 - 110.00 - 55.00 = 1992.62
        (PaycheckLineKindEnum.POST_TAX_DEDUCTION, "55.00", "2944.62", "1992.62", False),
        # gross 2944.62 (outside it on a "no" job); net 2944.62 - 315.00 - 472.00
        # - 110.00 + 55.00 = 2102.62
        (PaycheckLineKindEnum.AFTER_TAX_EARNING, "55.00", "2944.62", "2102.62", False),
        # a $0.00 one-off moves no tax: gross 2944.62; net 2944.62 - 315.00 - 472.00
        # - 110.00 = 2047.62
        (PaycheckLineKindEnum.TAXABLE_EARNING, "0.00", "2944.62", "2047.62", False),
    ])
    def test_the_sentence_shows_only_under_a_one_off_that_changes_the_taxes(
        self, auth_client, world, kind, amount, gross, net, shown,
    ):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        """Recorded through the door with a one-off of *kind*, the saved page says so or not.

        Pylint: ``too-many-arguments`` / ``too-many-positional-arguments`` --
        two fixtures and the five columns of one parametrized case.
        """
        payload = _payload(world, one_off=("Thing", amount), printed_gross=gross,
                           printed_net=net)
        payload["one_off_kind"] = [str(ref_cache.paycheck_line_kind_id(kind)), ""]
        if kind is PaycheckLineKindEnum.PRE_TAX_DEDUCTION:
            # Asked of a pre-tax kind alone (step#7663): its first time this year.
            payload["one_off_ytd"] = [amount, ""]
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 302, response.data.decode()[:2000]
        page = auth_client.get(response.headers["Location"])
        assert page.status_code == 200
        assert b"One-offs on this stub:" in page.data
        assert (_ONE_OFF_SENTENCE in page.data) is shown
        assert b"matches no normal paycheck" not in page.data
        assert b"with your usual lines" not in page.data
        assert b"with the same lines as that paycheck" not in page.data


class TestTheLineDelete:
    """Fork 10: a line a stub names is refused, worded by R-SAL51 (c)."""

    def test_a_line_a_stub_names_is_refused_and_stays(self, auth_client, world):
        """Health Insurance is on the 03-27 stub."""
        _record(auth_client, world)
        health = world["lines"]["health"]
        response = auth_client.post(
            f"/salary/lines/{health}/delete", follow_redirects=True,
        )
        assert response.status_code == 200
        assert b"Health Insurance is on your 2026-03-27 stub; end it instead." in response.data
        db.session.expire_all()
        assert db.session.get(PaycheckLine, health) is not None

    def test_the_refusal_shows_inside_the_htmx_swap(self, auth_client, world):
        """The trash button posts over HTMX; the refusal is in the swapped section."""
        _record(auth_client, world)
        health = world["lines"]["health"]
        response = auth_client.post(
            f"/salary/lines/{health}/delete", headers={"HX-Request": "true"},
        )
        assert response.status_code == 200
        html = response.data.decode()
        assert 'id="lines-section"' in html
        assert "Health Insurance is on your 2026-03-27 stub; end it instead." in html
        db.session.expire_all()
        assert db.session.get(PaycheckLine, health) is not None

    def test_a_line_no_stub_names_is_still_deleted(self, auth_client, world):
        """Vision is on no stub."""
        _record(auth_client, world)
        vision = world["lines"]["vision"]
        assert auth_client.post(f"/salary/lines/{vision}/delete").status_code == 302
        db.session.expire_all()
        assert db.session.get(PaycheckLine, vision) is None
