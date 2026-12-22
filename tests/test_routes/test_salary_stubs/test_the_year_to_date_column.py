"""The stub form's year-to-date column (step#2637, task#5252) through the routes.

Each year-to-date box sits beside the figure the stub prints it beside: a
tax's beside the tax, the gross's beside the printed gross.  A refusal files
under the box it is about and keeps what was typed; a saved stub's page fills
the five boxes from what it records, and a stub saved before the column says
it has none until its next save, which must supply them (ruling#5249).

The figures are the service suite's worked example: a year-to-date gross of
``$20,997.34`` and Medicare's ``$294.00``.
"""

import re
from html import unescape

from app import ref_cache
from app.enums import WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from tests._test_helpers import empty_pay_stub_year_to_date

from ._helpers import _payload, _record, _stub, _tax_field, _ytd_field

#: The note a saved stub's page shows while it records no year-to-date figure.
_NONE_YET = "This stub's year-to-date figures aren't entered yet."


def _control_order(html: str) -> list[str]:
    """The stub form's control names in the order the page renders them, CSRF excepted."""
    start = html.index('<form method="POST"\n          action="/salary/')
    form = html[start:html.index("</form>", start)]
    return [name for name in re.findall(r'name="([^"]+)"', form) if name != "csrf_token"]


def _control(html: str, name: str) -> str:
    """The rendered ``<input>`` named *name*, up to its closing bracket."""
    tail = html[html.index(f'name="{name}"'):]
    return tail[:tail.index(">")]


def _feedback_after(html: str, name: str) -> str:
    """The text of the first invalid-feedback block after the control named *name*."""
    tail = html[html.index(f'name="{name}"'):]
    tail = tail[tail.index('<div class="invalid-feedback">'):]
    text_start = len('<div class="invalid-feedback">')
    return " ".join(unescape(tail[text_start:tail.index("</div>")]).split())


class TestEachBoxSitsBesideItsFigure:
    """The year-to-date boxes, placed where the stub prints them."""

    def test_each_tax_s_box_follows_the_tax_and_the_gross_s_the_printed_gross(
        self, auth_client, world,
    ):
        """Read off the rendered form, in order: ``tax-N`` then ``tax-ytd-N``, gross then its.

        Each is labelled by its tax's name, and required, as the gross's is.
        """
        html = auth_client.get(
            f"/salary/{world['profile_id']}/stubs/new?payday=2026-03-27",
        ).data.decode()
        order = _control_order(html)
        for member in WithholdingKindEnum:
            tax = _tax_field(member)
            assert order[order.index(tax) + 1] == _ytd_field(member), member
        assert order[order.index("printed_gross") + 1] == "ytd_gross"
        medicare = _ytd_field(WithholdingKindEnum.MEDICARE)
        assert f'<label for="{medicare}" class="form-label">Medicare, year to date</label>' in html
        assert '<label for="ytd_gross" class="form-label">Gross, year to date</label>' in html
        for name in ("ytd_gross", medicare):
            assert " required" in _control(html, name), name


class TestARefusalFilesUnderItsBox:
    """A missing or impossible figure re-renders the typed form, writing nothing."""

    def test_a_record_without_the_year_to_date_gross_is_refused_under_its_box(
        self, auth_client, world,
    ):
        """A 422, the message under the gross's box, every typed figure kept."""
        payload = _payload(world)
        payload["ytd_gross"] = ""
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        html = response.data.decode()
        assert _feedback_after(html, "ytd_gross") == "Enter the stub's year-to-date gross."
        assert "is-invalid" in _control(html, "ytd_gross")
        assert 'value="294.00"' in _control(html, _ytd_field(WithholdingKindEnum.MEDICARE))
        assert db.session.query(PayStub).count() == 0

    def test_a_tax_below_this_paycheck_s_is_refused_under_its_box(self, auth_client, world):
        """Medicare's year to date ``$41.99`` against ``$42.00``: its own box names it."""
        payload = _payload(world)
        medicare = _ytd_field(WithholdingKindEnum.MEDICARE)
        payload[medicare] = "41.99"
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        assert _feedback_after(response.data.decode(), medicare) == (
            "The year-to-date Medicare, $41.99, is less than this paycheck's "
            "Medicare, $42.00. The year to date includes this paycheck, so check "
            "both against the stub."
        )
        assert db.session.query(PayStub).count() == 0

    def test_an_unreadable_figure_is_refused_by_the_schema(self, auth_client, world):
        """``abc`` in a tax's year-to-date box is a 422 on that box, nothing written."""
        payload = _payload(world)
        state = _ytd_field(WithholdingKindEnum.STATE_INCOME)
        payload[state] = "abc"
        response = auth_client.post(f"/salary/{world['profile_id']}/stubs", data=payload)
        assert response.status_code == 422
        assert _feedback_after(response.data.decode(), state) == "Not a valid number."
        assert db.session.query(PayStub).count() == 0


class TestASavedStubsPage:
    """The page fills the five boxes, or says the stub records none."""

    def test_the_page_fills_the_boxes_from_what_the_stub_records(self, auth_client, world):
        """``$20,997.34`` and ``$294.00`` in their boxes, and no note of none."""
        _record(auth_client, world)
        html = auth_client.get(f"/salary/stubs/{_stub().id}").data.decode()
        assert 'value="20997.34"' in _control(html, "ytd_gross")
        assert 'value="294.00"' in _control(html, _ytd_field(WithholdingKindEnum.MEDICARE))
        assert _NONE_YET not in unescape(html)

    def test_a_stub_saved_before_the_column_says_so_and_its_next_edit_supplies_them(
        self, auth_client, world,
    ):
        """The note and empty boxes; an edit without the five refused; with them, saved.

        The refused edit names each of the five under its own box and writes
        nothing; the edit that supplies them saves, and the note is gone.
        """
        _record(auth_client, world)
        stub = _stub()
        empty_pay_stub_year_to_date(stub.id)
        html = auth_client.get(f"/salary/stubs/{stub.id}").data.decode()
        assert _NONE_YET in unescape(html)
        assert 'value=""' in _control(html, "ytd_gross")

        bare = {
            key: value for key, value in _payload(world).items()
            if key != "ytd_gross" and not key.startswith("tax-ytd-")
        }
        bare["version_id"] = str(_stub().version_id)
        refused = auth_client.post(f"/salary/stubs/{stub.id}/edit", data=bare)
        assert refused.status_code == 422
        refused_html = refused.data.decode()
        assert _feedback_after(refused_html, "ytd_gross") == (
            "Enter the stub's year-to-date gross."
        )
        assert _feedback_after(
            refused_html, _ytd_field(WithholdingKindEnum.SOCIAL_SECURITY),
        ) == "Enter the stub's year-to-date Social Security."
        assert _stub().ytd_gross is None

        payload = _payload(world)
        payload["version_id"] = str(_stub().version_id)
        assert auth_client.post(
            f"/salary/stubs/{stub.id}/edit", data=payload,
        ).status_code == 302
        saved = _stub()
        assert str(saved.ytd_gross) == "20997.34"
        medicare_id = ref_cache.withholding_kind_id(WithholdingKindEnum.MEDICARE)
        assert {w.withholding_kind_id: str(w.ytd_amount) for w in saved.withholdings}[
            medicare_id
        ] == "294.00"
        assert _NONE_YET not in unescape(
            auth_client.get(f"/salary/stubs/{stub.id}").data.decode(),
        )
