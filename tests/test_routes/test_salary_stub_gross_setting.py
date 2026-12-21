"""
Shekel Budget App -- the pay stub door and the job's gross setting (plan step salary:S11-c-2b).

The job's answer to "my stub's gross includes after-tax earnings"
(**R-SAL102**) reaches the door, the line under the gross box says what this
job's gross counts, a refusal naming the setting ends in a link to it
(**R-SAL104**, **R-SAL106**), and both links open a new tab (**R-SAL107**) --
changing the setting there leaves the open stub form submittable.  The words
are **R-SAL114** to **R-SAL117**'s (the approved list, **R-SAL115**).

Split out of ``test_salary_stubs.py`` at task#5277 (plan step salary
**step#2638**), a pure move: the suite had passed 1,000 lines.  The worked
example it posts is in ``tests/test_routes/_salary_stub_example.py``.
"""

from decimal import Decimal
from html import unescape

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.salary_profile import SalaryProfile
from tests._form_controls import rendered_form_controls

# The worked example's fixtures and helpers have one home (task#5277), shared
# with test_salary_stubs.py; each is imported under the name this suite always
# used, and importing a fixture's function registers it here.
# Pylint: ``unused-import`` -- importing ``freeze_fixture`` and
# ``world_fixture`` IS their use: pytest finds a fixture by the module-level name.
from tests.test_routes._salary_stub_example import (  # pylint: disable=unused-import
    PAYDAY as _PAYDAY,
    freeze_fixture,
    payload as _payload,
    stub as _stub,
    world_fixture,
)


def _say_yes(world):
    """Set the world's job to "my stub's gross includes after-tax earnings" (R-SAL102)."""
    db.session.get(SalaryProfile, world["profile_id"]).stub_gross_includes_after_tax = True
    db.session.commit()


def _reimbursed_payload(world, printed_gross, *, roth="110.00", printed_net="2067.62"):
    """The worked example with a $20.00 AFTER-TAX one-off "Reimbursement" for Retro pay.

    gross (base + Phone) 2884.62 + 60.00 = 2944.62; net 2944.62 - 315.00 -
    472.00 - 110.00 + 20.00 = 2067.62.  A stub whose gross holds the
    reimbursement prints 2964.62.
    """
    payload = _payload(world, one_off=("Reimbursement", "20.00"), printed_net=printed_net,
                       printed_gross=printed_gross, roth=roth)
    after_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.AFTER_TAX_EARNING)
    payload["one_off_kind"] = [str(after_tax), ""]
    return payload


def _setting_link(world, words):
    """The anchor the stub form draws to the profile's setting, worded *words*.

    Both setting links open a new tab (ruling R-SAL107).
    """
    return (
        f'<a href="/salary/{world["profile_id"]}/edit#stub_gross_includes_after_tax" '
        f'target="_blank" rel="noopener">{words}</a>'
    )


def _say(client, world, answer):
    """Switch the job's answer through the PROFILE's own door, as another tab would."""
    profile = db.session.get(SalaryProfile, world["profile_id"])
    response = client.post(f"/salary/{world['profile_id']}", data={
        "name": profile.name, "version_id": profile.version_id,
        "stub_gross_includes_after_tax": answer,
    })
    assert response.status_code == 302


class TestTheJobsGrossSetting:
    """R-SAL102, R-SAL104 to R-SAL107 and R-SAL110 at the stub door and on the profile page.

    In the words of R-SAL114 to R-SAL116.
    """

    def test_a_refusal_naming_the_setting_links_to_it(self, auth_client, world):
        """A "no" job, gross 2964.62 holding the reimbursement: a 422 asking both, with the link.

        The setting's sentence ends in its link, then the full stop, inside
        the printed gross's own feedback (rulings R-SAL114 to R-SAL116), after
        the question whether the stub lists an amount taxed but not paid to
        you (ruling#5392, which added it), and nothing is written.
        """
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_reimbursed_payload(world, "2964.62"),
        )
        assert response.status_code == 422
        page = unescape(response.data.decode())
        start = page.index("Base pay plus your taxable earnings come to $2,944.62")
        feedback = " ".join(page[start:page.index("</div>", start)].split())
        assert (
            "$20.00 less, the same as your untaxed earnings. Check the Gross Pay you "
            "typed. If it's right, is one of those earnings taxed on your stub? Then "
            "choose Taxable earning for it. Or does the stub list an amount it taxes "
            "but doesn't pay you, such as imputed income? Enter it and choose Taxed, "
            "not paid to you for it. Or, if your stub counts untaxed pay in its "
            "Gross Pay, " + _setting_link(world, "change that on your salary profile") + "."
        ) in feedback
        assert db.session.query(PayStub).count() == 0

    def test_a_yes_job_whose_gross_leaves_them_out_is_linked_to_the_setting(
        self, auth_client, world,
    ):
        """"yes", the stub prints 2944.62 (no reimbursement in it), net exact.

        The refusal names the typed gross or the setting, the setting's
        sentence ending in the link (worded by R-SAL114 and R-SAL115).
        """
        _say_yes(world)
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_reimbursed_payload(world, "2944.62"),
        )
        assert response.status_code == 422
        page = unescape(response.data.decode())
        start = page.index(
            "Base pay plus your earnings, taxable and untaxed, come to $2,964.62",
        )
        feedback = " ".join(page[start:page.index("</div>", start)].split())
        assert (
            "$20.00 more, the same as your untaxed earnings. Check the Gross Pay you "
            "typed. If it's right, your stub leaves untaxed pay out of its Gross Pay: "
            + _setting_link(world, "change that on your salary profile") + "."
        ) in feedback

    def test_a_new_stub_form_survives_the_setting_changed_elsewhere(self, auth_client, world):
        """R-SAL107: refused on "no", the job switched in another tab, the SAME form saves.

        The refused page's own form -- every control it re-renders, read off
        the page before the switch -- is what is posted after it: the form
        carries nothing that pins the profile, and the door reads the answer
        afresh.
        """
        url = f"/salary/{world['profile_id']}/stubs"
        refused = auth_client.post(url, data=_reimbursed_payload(world, "2964.62"))
        assert refused.status_code == 422
        original = rendered_form_controls(refused.data.decode(), url)
        assert original["printed_gross"] == ["2964.62"]
        _say(auth_client, world, "true")
        assert auth_client.post(url, data=original).status_code == 302
        assert [(o.name, o.amount) for o in _stub().one_offs] == [
            ("Reimbursement", Decimal("20.00")),
        ]

    def test_an_edit_form_survives_the_setting_changed_elsewhere(self, auth_client, world):
        """R-SAL107 on the edit door: the stub's own version is all its form pins.

        Recorded on "yes" (gross 2964.62).  Its page's form is read off the
        page and typed into -- Roth 110 -> 100, which moves the net to
        2077.62, and the gross a "no" job checks, base + Phone = 2944.62 --
        then the job is switched to "no" elsewhere, and exactly that form is
        posted: saved, not stale.
        """
        _say_yes(world)
        url = f"/salary/{world['profile_id']}/stubs"
        assert auth_client.post(
            url, data=_reimbursed_payload(world, "2964.62"),
        ).status_code == 302
        stub = _stub()
        edit_url = f"/salary/stubs/{stub.id}/edit"
        original = rendered_form_controls(
            auth_client.get(f"/salary/stubs/{stub.id}").data.decode(), edit_url,
        )
        original[f"line-{world['lines']['roth']}"] = ["100.00"]
        original["printed_gross"] = ["2944.62"]
        original["printed_net"] = ["2077.62"]
        _say(auth_client, world, "false")
        response = auth_client.post(edit_url, data=original)
        assert response.status_code == 302
        roth = world["lines"]["roth"]
        assert {r.paycheck_line_id: r.amount for r in _stub().line_amounts}[roth] == (
            Decimal("100.00")
        )

    def test_a_yes_job_records_that_stub(self, auth_client, world):
        """The same form on a "yes" job saves: base + taxable + after-tax is 2964.62."""
        _say_yes(world)
        response = auth_client.post(
            f"/salary/{world['profile_id']}/stubs",
            data=_reimbursed_payload(world, "2964.62"),
        )
        assert response.status_code == 302
        assert [(o.name, o.amount) for o in _stub().one_offs] == [
            ("Reimbursement", Decimal("20.00")),
        ]

    def test_the_line_under_the_gross_box_says_what_this_job_counts(self, auth_client, world):
        """"no": the taxable earnings; "yes": taxed and untaxed; both link the setting.

        Worded by R-SAL114 (the approved list, R-SAL115); either adds any
        amounts taxed but not paid to you (ruling#5392, which changed it).
        """
        url = f"/salary/{world['profile_id']}/stubs/new?payday={_PAYDAY}"
        link = _setting_link(world, "change that")

        def help_line(page):
            """The line under the gross box, its whitespace collapsed."""
            start = page.index("Checks your typing and isn't saved.")
            return " ".join(page[start:page.index("</div>", start)].split())

        opening = "Checks your typing and isn't saved. Base pay plus your "
        closing = (
            " should equal it, because your salary profile says that's what your "
            f"stub's Gross Pay includes ({link})."
        )
        page = auth_client.get(url).data.decode()
        not_paid = " and any amounts taxed but not paid to you"
        assert help_line(page) == f"{opening}taxable earnings{not_paid}{closing}"
        _say_yes(world)
        page = auth_client.get(url).data.decode()
        assert help_line(page) == (
            f"{opening}earnings, taxable and untaxed,{not_paid}{closing}"
        )

    def test_the_link_lands_on_the_setting(self, auth_client, world):
        """The profile page carries the control the link's fragment names."""
        page = auth_client.get(f"/salary/{world['profile_id']}/edit").data.decode()
        assert 'id="stub_gross_includes_after_tax"' in page
