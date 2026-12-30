"""The entry flow, a record, an edit and the "Use for pricing" switch: each door writes through the
service, a refusal re-renders whole and writes nothing, and every door is the owner's.
"""

from datetime import date
from decimal import Decimal
from html import unescape

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.paycheck_line import PaycheckLine
from app.services import pay_stub_service
from tests._test_helpers import (
    make_flat_paycheck_line,
    make_line_cadence_rule,
    make_salary_profile,
)

from ._helpers import _PAYDAY, _tax_field, _payload, _record, _stub, _stub_on, _field_names


class TestTheEntryFlow:
    """R-SAL50: the payday first, then the form for that payday."""

    def test_step_one_asks_for_the_payday(self, auth_client, world):
        """No payday in the query: the date step."""
        response = auth_client.get(f"/salary/{world['profile_id']}/stubs/new")
        assert response.status_code == 200
        assert b"Which payday is the stub for?" in response.data

    def test_a_day_that_is_not_a_payday_is_refused_at_step_one(self, auth_client, world):
        """03-20 is inside a paycheck: step 1 again, with the reason, as a 422."""
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday=2026-03-20",
        )
        assert response.status_code == 422
        assert b"2026-03-20 is not one of your paydays." in response.data

    def test_a_payday_after_the_next_is_refused_at_step_one(self, auth_client, world):
        """04-10 has not been paid yet on 03-20 (R-SAL48)."""
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday=2026-04-10",
        )
        assert response.status_code == 422
        assert b"2026-04-10 has not been paid yet." in response.data

    def test_a_free_payday_lists_the_lines_the_app_takes_first(self, auth_client, world):
        """03-27: Phone, a month's first paycheck only here, is under the other lines.

        The three pre-tax lines come before both groups (ruling#7701), Dental,
        which 03-27 does not take either, among them.
        """
        make_line_cadence_rule(db.session.get(PaycheckLine, world["lines"]["phone"]), 12)
        db.session.commit()
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}",
        )
        assert response.status_code == 200
        html = response.data.decode()
        pre_tax, rest = html.split("Your other paycheck lines on this payday")
        taken, others = rest.split("Your other paycheck lines the app does not take that day (1)")
        for name, group in (
            ("Health Insurance", pre_tax), ("Vision", pre_tax), ("Dental", pre_tax),
            ("Roth IRA", taken), ("Phone Allowance", others),
        ):
            label = f'class="form-label">{name}</label>'
            assert [label in part for part in (pre_tax, taken, others)] == [
                part is group for part in (pre_tax, taken, others)
            ], name

    def test_the_payload_is_the_form_the_template_emits(self, auth_client, world):
        """Every name the rendered form carries, and no other, is posted."""
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}",
        )
        assert _field_names(response.data.decode()) == set(_payload(world))

    def test_a_held_payday_the_record_no_longer_holds_still_opens(
        self, auth_client, world,
    ):
        """A stub dated 03-20 (written past the door) opens instead of being refused."""
        stub = PayStub(salary_profile_id=world["profile_id"], payday=date(2026, 3, 20),
                       base_pay=Decimal("2884.62"))
        db.session.add(stub)
        db.session.commit()
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday=2026-03-20",
        )
        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/salary/stubs/{stub.id}")

    def test_a_held_payday_opens_its_stub(self, auth_client, world):
        """Entering 03-27 again goes to the saved stub (fork 4)."""
        assert _record(auth_client, world).status_code == 302
        response = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}",
        )
        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/salary/stubs/{_stub().id}")


class TestRecording:
    """The record door: written on a clean form, refused whole on a bad one."""

    def test_a_clean_form_records_the_stub_and_shows_its_report(self, auth_client, world):
        """Saved, redirected to its page, which reports three disagreeing lines."""
        response = _record(auth_client, world)
        assert response.status_code == 302
        stub = _stub()
        assert stub.payday == date(2026, 3, 27)
        assert stub.salary_profile_id == world["profile_id"]
        assert len(stub.line_amounts) == 4
        assert [o.name for o in stub.one_offs] == ["Retro pay"]
        page = auth_client.get(response.headers["Location"])
        assert page.status_code == 200
        assert b"$2,102.62" in page.data
        assert b"3 paycheck lines" in page.data

    def test_a_wrong_printed_net_rerenders_the_typed_form_and_writes_nothing(
        self, auth_client, world,
    ):
        """$2,102.63 is refused as a 422 that keeps every figure typed."""
        response = _record(auth_client, world, printed_net="2102.63")
        assert response.status_code == 422
        assert b"The lines add up to $2,102.62, but the stub prints $2,102.63" in response.data
        assert b'value="110.00"' in response.data
        assert b'value="Retro pay"' in response.data
        assert db.session.query(PayStub).count() == 0

    def test_a_gross_typed_as_base_pay_is_refused_with_its_reason(self, auth_client, world):
        """R-SAL99 (SAL-590): the printed gross in the Base pay box is named, nothing written.

        Base pay 2999.62 + Phone 60.00 + Retro pay 55.00 = 3114.62 against the
        printed 2999.62: the $115.00 of earnings is counted twice, and asked
        about with its twin, an earning the stub does not print (R-SAL111), by
        the base pay the stub shows (R-SAL112) once both typed totals are
        checked (R-SAL120; worded by R-SAL114 and R-SAL117).  It names no
        setting, so the page draws no link to it: the line under the gross box
        holds the page's only one (delta review LOW-1).
        """
        payload = _payload(world)
        payload["base_pay"] = "2999.62"
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        html = response.data.decode()
        assert (
            "Base pay plus your taxable earnings come to $3,114.62, but the stub's Gross "
            "Pay is $2,999.62.  Check the Gross Pay and Net Pay you typed.  If they're "
            "right, what base pay does the stub show?  $2,884.62: you typed the Gross Pay "
            "into Base pay.  Type $2,884.62 there instead.  $2,999.62: you entered extra "
            "pay this stub doesn't list.  Remove it."
        ) in unescape(html)
        assert html.count(
            f'href="/salary/{world["profile_id"]}/edit#stub_gross_includes_after_tax"',
        ) == 1
        gross_input = html[html.index('name="printed_gross"'):]
        gross_input = gross_input[:gross_input.index(">")]
        assert "is-invalid" in gross_input
        assert 'value="2999.62"' in gross_input
        base_input = html[html.index('name="base_pay"'):]
        assert 'value="2999.62"' in base_input[:base_input.index(">")]
        assert db.session.query(PayStub).count() == 0

    def test_a_form_without_its_printed_gross_is_refused_on_that_field(
        self, auth_client, world,
    ):
        """The box is required: a post without it is a 422 naming it, never a 500."""
        payload = _payload(world)
        del payload["printed_gross"]
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        html = response.data.decode()
        gross_input = html[html.index('name="printed_gross"'):]
        assert "is-invalid" in gross_input[:gross_input.index(">")]
        assert db.session.query(PayStub).count() == 0

    def test_a_missing_tax_is_refused(self, auth_client, world):
        """Every tax is required ($0.00 allowed)."""
        payload = _payload(world)
        payload[_tax_field(WithholdingKindEnum.MEDICARE)] = ""
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        assert b"Enter the stub&#39;s Medicare ($0.00 if none)." in response.data
        assert db.session.query(PayStub).count() == 0

    def test_a_one_off_named_like_a_line_is_refused_on_its_row(self, auth_client, world):
        """'health insurance' is refused, and the message sits in that row."""
        response = _record(auth_client, world, one_off=("health insurance", "0.00"),
                           printed_net="2047.62", printed_gross="2944.62")
        assert response.status_code == 422
        html = response.data.decode()
        row = html.index('value="health insurance"')
        message = html.index("enter it on the line instead.")
        next_row = html.index('name="one_off_name"', row)
        assert row < message < next_row
        assert db.session.query(PayStub).count() == 0

    def test_a_held_payday_is_refused_with_a_link_and_the_typed_figures(
        self, auth_client, world,
    ):
        """R-SAL52: a second 03-27 form (Roth 100) is refused; the stub keeps Roth 110."""
        _record(auth_client, world)
        response = _record(auth_client, world, roth="100.00", printed_net="2112.62")
        assert response.status_code == 422
        html = response.data.decode()
        assert "Your 2026-03-27 stub was entered while this form was open" in html
        assert f'href="/salary/stubs/{_stub().id}"' in html
        roth = world["lines"]["roth"]
        roth_input = html[html.index(f'name="line-{roth}"'):]
        roth_input = roth_input[:roth_input.index(">")]
        assert 'value="100.00"' in roth_input
        assert "110.00" not in roth_input
        assert {r.paycheck_line_id: r.amount for r in _stub().line_amounts}[roth] == (
            Decimal("110.00")
        )

    def test_a_record_racing_past_the_check_meets_the_same_refusal(
        self, auth_client, world, monkeypatch,
    ):
        """Two records of 03-27 that both pass the check: the unique key answers R-SAL52."""
        _record(auth_client, world)
        monkeypatch.setattr(pay_stub_service, "stub_on", lambda profile, day: None)
        response = _record(auth_client, world, roth="100.00", printed_net="2112.62")
        assert response.status_code == 422
        assert b"Your 2026-03-27 stub was entered while this form was open" in response.data
        monkeypatch.undo()
        assert db.session.query(PayStub).count() == 1

    def test_a_date_past_the_calendar_is_refused_not_a_crash(self, auth_client, world):
        """9999-12-31 would overflow the calendar's projection; it is a 422."""
        url = f"/salary/{world['profile_id']}/stubs"
        assert auth_client.get(f"{url}/new?payday=9999-12-31").status_code == 422
        assert _record(auth_client, world, payday="9999-12-31").status_code == 422
        assert db.session.query(PayStub).count() == 0

    def test_an_input_for_another_profiles_line_is_not_read(
        self, auth_client, world, seed_user,
    ):
        """A posted field named for a foreign line is ignored, never stored."""
        other = make_salary_profile(seed_user, db.session, name="Side Job")
        db.session.flush()
        foreign = make_flat_paycheck_line(
            other, "Foreign", "1.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        )
        db.session.commit()
        payload = _payload(world)
        payload[f"line-{foreign.id}"] = "1.00"
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 302
        assert foreign.id not in {row.paycheck_line_id for row in _stub().line_amounts}

    def test_another_owners_profile_is_not_found(self, auth_client, world, victim):
        """The owner's record and entry requests on the SECOND owner's profile 404.

        Paired with the same two routes on the owner's own profile succeeding,
        so the 404 is the ownership gate's and not the URL map's.
        """
        foreign = f"/salary/{victim['profile_id']}/stubs"
        refused = auth_client.post(foreign, data=_payload(world))
        assert refused.status_code == 404, refused.headers.get("Location")
        assert auth_client.get(f"{foreign}/new?payday={_PAYDAY}").status_code == 404
        assert db.session.query(PayStub).filter_by(
            salary_profile_id=victim["profile_id"],
        ).count() == 1
        own = f"/salary/{world['profile_id']}/stubs"
        assert auth_client.get(f"{own}/new?payday={_PAYDAY}").status_code == 200
        assert _record(auth_client, world).status_code == 302


class TestEditing:
    """The edit door, version-checked."""

    def _edit(self, client, world, stub, **overrides):
        """POST the edit door with the stub's current version unless overridden."""
        payload = _payload(world, **{k: v for k, v in overrides.items() if k != "version_id"})
        payload["version_id"] = str(overrides.get("version_id", stub.version_id))
        return client.post(f"/salary/stubs/{stub.id}/edit", data=payload)

    def test_the_payload_is_the_form_the_edit_page_emits(self, auth_client, world):
        """The saved stub's page renders the same controls plus the version."""
        _record(auth_client, world)
        page = auth_client.get(f"/salary/stubs/{_stub().id}")
        assert _field_names(page.data.decode()) == set(_payload(world)) | {"version_id"}

    def test_the_edit_form_asks_for_the_printed_totals_again(self, auth_client, world):
        """R-SAL42, R-SAL99: neither printed total is stored, so a saved stub's form asks both."""
        _record(auth_client, world)
        html = auth_client.get(f"/salary/stubs/{_stub().id}").data.decode()
        for name in ("printed_gross", "printed_net"):
            control = html[html.index(f'name="{name}"'):]
            assert 'value=""' in control[:control.index(">")], name

    def test_an_edit_rewrites_the_stub(self, auth_client, world):
        """Roth 110 -> 100, so the stub nets $2,112.62."""
        _record(auth_client, world)
        response = self._edit(auth_client, world, _stub(), roth="100.00",
                              printed_net="2112.62")
        assert response.status_code == 302
        roth = world["lines"]["roth"]
        assert {r.paycheck_line_id: r.amount for r in _stub().line_amounts}[roth] == (
            Decimal("100.00")
        )

    def test_a_stale_invalid_form_is_turned_away_as_stale(self, auth_client, world):
        """A version-1 form with an unreadable base pay, after the stub moved to 2: stale.

        The route refuses 'abc' itself, so were the fields read first the
        answer would be a 422 re-render re-pinned to version 2, and that
        form's next save would overwrite the other edit unseen.
        """
        _record(auth_client, world)
        stub = _stub()
        assert self._edit(auth_client, world, stub, roth="100.00",
                          printed_net="2112.62").status_code == 302
        payload = _payload(world)
        payload["base_pay"] = "abc"
        payload["version_id"] = "1"
        response = auth_client.post(f"/salary/stubs/{stub.id}/edit", data=payload)
        assert response.status_code == 302
        roth = world["lines"]["roth"]
        assert {r.paycheck_line_id: r.amount for r in _stub().line_amounts}[roth] == (
            Decimal("100.00")
        )

    def test_an_edit_onto_a_held_payday_links_that_stub(self, auth_client, world):
        """Moving the 03-27 stub onto 03-13, which holds one, is refused with its link."""
        _record(auth_client, world, payday="2026-03-13")
        held = _stub_on(date(2026, 3, 13))
        _record(auth_client, world)
        stub = _stub_on(date(2026, 3, 27))
        response = self._edit(auth_client, world, stub, payday="2026-03-13")
        assert response.status_code == 422
        assert b"Your 2026-03-13 stub already exists" in response.data
        assert f'href="/salary/stubs/{held.id}"'.encode() in response.data

    def test_a_form_without_its_version_is_a_bad_request(self, auth_client, world):
        """The edit form always carries its version; one without is refused."""
        _record(auth_client, world)
        response = auth_client.post(f"/salary/stubs/{_stub().id}/edit", data=_payload(world))
        assert response.status_code == 400

    def test_a_stale_version_is_a_conflict_and_writes_nothing(self, auth_client, world):
        """A form claiming version 7 of a version-1 stub is turned away."""
        _record(auth_client, world)
        response = self._edit(auth_client, world, _stub(), roth="100.00",
                              printed_net="2112.62", version_id=7)
        assert response.status_code == 302
        roth = world["lines"]["roth"]
        assert {r.paycheck_line_id: r.amount for r in _stub().line_amounts}[roth] == (
            Decimal("110.00")
        )

    def test_another_owners_stub_is_not_found(self, auth_client, world, victim):
        """The SECOND owner's stub 404s on view and edit; the owner's own is served."""
        _record(auth_client, world)
        own = db.session.query(PayStub).filter_by(
            salary_profile_id=world["profile_id"],
        ).one()
        payload = _payload(world)
        payload["version_id"] = "1"
        assert auth_client.get(f"/salary/stubs/{victim['stub_id']}").status_code == 404
        assert auth_client.post(
            f"/salary/stubs/{victim['stub_id']}/edit", data=payload,
        ).status_code == 404
        db.session.expire_all()
        assert db.session.get(PayStub, victim["stub_id"]).base_pay == Decimal("1000.00")
        assert auth_client.get(f"/salary/stubs/{own.id}").status_code == 200


class TestTheSwitch:
    """R-SAL51 (a): each stub's own "Use for pricing" button."""

    def _switch(self, client, stub_id, state, version):
        """POST the switch."""
        return client.post(
            f"/salary/stubs/{stub_id}/pricing",
            data={"use_for_pricing": state, "version_id": str(version)},
        )

    def test_off_then_on_keeps_the_stub(self, auth_client, world):
        """Off keeps the stub; on restores the switch; nothing is deleted."""
        _record(auth_client, world)
        stub = _stub()
        assert self._switch(auth_client, stub.id, "off", 1).status_code == 302
        assert _stub().use_for_pricing is False
        assert self._switch(auth_client, stub.id, "on", 2).status_code == 302
        assert _stub().use_for_pricing is True
        assert db.session.query(PayStub).count() == 1

    def test_a_stale_switch_is_a_conflict(self, auth_client, world):
        """A button rendered at version 5 moves nothing."""
        _record(auth_client, world)
        assert self._switch(auth_client, _stub().id, "off", 5).status_code == 302
        assert _stub().use_for_pricing is True

    def test_a_malformed_switch_is_a_bad_request(self, auth_client, world):
        """A state other than on/off is refused before any read of it."""
        _record(auth_client, world)
        assert self._switch(auth_client, _stub().id, "maybe", 1).status_code == 400

    def test_another_owners_switch_is_not_found(self, auth_client, world, victim):
        """The SECOND owner's switch 404s and stays on; the owner's own turns."""
        _record(auth_client, world)
        own_id = db.session.query(PayStub).filter_by(
            salary_profile_id=world["profile_id"],
        ).one().id
        assert self._switch(auth_client, victim["stub_id"], "off", 1).status_code == 404
        db.session.expire_all()
        assert db.session.get(PayStub, victim["stub_id"]).use_for_pricing is True
        assert self._switch(auth_client, own_id, "off", 1).status_code == 302


    def test_the_profile_page_lists_the_stub_with_its_button(self, auth_client, world):
        """The Pay stubs card: the payday, its net and the switch."""
        _record(auth_client, world)
        page = auth_client.get(f"/salary/{world['profile_id']}/edit")
        assert page.status_code == 200
        assert b"Pay stubs" in page.data
        assert b"2026-03-27" in page.data
        assert b"$2,102.62 net" in page.data
        assert b"Used for pricing: turn off" in page.data


def _two_one_offs(world, first, second, **overrides):
    """The worked example posting two one-off rows, each ``(name, kind member, amount)``.

    A new stub's form renders two one-off rows, so two is all a browser can
    post on it.
    """
    payload = _payload(world, **overrides)
    payload["one_off_name"] = [first[0], second[0]]
    payload["one_off_kind"] = [
        str(ref_cache.paycheck_line_kind_id(first[1])),
        str(ref_cache.paycheck_line_kind_id(second[1])),
    ]
    payload["one_off_amount"] = [first[2], second[2]]
    return payload


class TestAnAmountTaxedButNotPaid:
    """The form records a "Taxed, not paid to you" amount and words its slips (ruling#5392)."""

    def test_the_form_records_one_against_the_gross_that_holds_it(self, auth_client, world):
        """Retro pay and a $4.14 "Group life" of the kind: Gross Pay 3003.76, Net Pay 2102.62.

        2999.62 + 4.14 = 3003.76; the net leaves the amount out.
        """
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_two_one_offs(
                world,
                ("Retro pay", PaycheckLineKindEnum.TAXABLE_EARNING, "55.00"),
                ("Group life", PaycheckLineKindEnum.IMPUTED_INCOME, "4.14"),
                printed_gross="3003.76",
            ),
        )
        assert response.status_code == 302, response.data.decode()[:2000]
        imputed = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.IMPUTED_INCOME)
        assert sorted(
            (o.name, o.paycheck_line_kind_id, o.amount) for o in _stub().one_offs
        ) == [
            ("Group life", imputed, Decimal("4.14")),
            ("Retro pay", ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.TAXABLE_EARNING),
             Decimal("55.00")),
        ]

    def test_the_take_back_line_entered_too_is_asked_under_the_net_box(
        self, auth_client, world,
    ):
        """Group life, and its take-back as a $4.14 post-tax one-off: a 422 under Net Pay.

        Gross Pay 2884.62 + 60.00 + 4.14 = 2948.76, exact.  The stub's net is
        2944.62 - 315.00 - 472.00 - 110.00 = 2047.62; the lines take 4.14 more,
        2043.48, short by exactly what is marked Taxed, not paid to you.
        Nothing is written.
        """
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_two_one_offs(
                world,
                ("Group life", PaycheckLineKindEnum.IMPUTED_INCOME, "4.14"),
                ("Group life offset", PaycheckLineKindEnum.POST_TAX_DEDUCTION, "4.14"),
                printed_gross="2948.76", printed_net="2047.62",
            ),
        )
        assert response.status_code == 422
        html = unescape(response.data.decode())
        assert (
            "The lines add up to $2,043.48, but the stub prints $2,047.62 (a difference "
            "of $4.14), the same as what you marked Taxed, not paid to you.  Did you also "
            "enter the stub's line that takes it back out, as a deduction?  Remove that "
            "line: the app already keeps it out of your Net Pay.  Or is it paid to you?  "
            "Then choose Taxable earning for it."
        ) in html
        net_input = html[html.index('name="printed_net"'):]
        assert "is-invalid" in net_input[:net_input.index(">")]
        assert "is-invalid" not in _gross_input(html)
        assert db.session.query(PayStub).count() == 0


def _gross_input(html):
    """The printed-gross input's own tag."""
    tag = html[html.index('name="printed_gross"'):]
    return tag[:tag.index(">")]
