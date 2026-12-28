"""Amount-history route tests: the panel that shows a definition's recorded prices on its edit
form, and changes none of them.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.services import template_amount_service as tas

from ._helpers import (
    _salary_linked_template,
    _template_with_history,
)


# ── Helpers ──────────────────────────────────────────────────────────


def _panel_lines(html: str) -> list[list[str]]:
    """Return the history panel's lines, each as the texts its cells show.

    Split at each line's own class, the heading's dropped, and the tags taken
    out, so a line reads as the owner sees it.
    """
    _before, *lines = re.split(r'<div class="amount-ver amount-ver--(?!head)', html)
    shown = []
    for line in lines:
        cells = re.sub(r"<[^>]*>", "\n", line.split(">", 1)[1].split("</div>")[0])
        shown.append([cell.strip() for cell in cells.splitlines() if cell.strip()])
    return shown


# ── The panel ────────────────────────────────────────────────────────


class TestHistoryPanel:
    """What was recorded is visible on the form that recorded it."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_edit_form_renders_the_history(self, app, auth_client, seed_user):
        """Each recorded price and its date appear, newest first.

        A stored fact nobody can see is a fact nobody can find wrong, and until
        plan step X-au-e prices rows from this series a mistake would surface
        only once it started moving money.
        """
        with app.app_context():
            template = _template_with_history(seed_user, [
                (date(2026, 4, 1), "178.00"),
                (date(2026, 6, 1), "178.32"),
                (date(2026, 9, 1), "165.30"),
            ])

            resp = auth_client.get(f"/templates/{template.id}/edit")
            body = resp.get_data(as_text=True)

            assert resp.status_code == 200
            assert "Amount history" in body
            assert "Amount effective from" in body
            for figure in ("$178.00", "$178.32", "$165.30"):
                assert figure in body
            assert body.index("$165.30") < body.index("$178.00")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_definition_with_no_history_renders_no_panel(self, app, auth_client, seed_user):
        """A salary-linked template has no stated price, so there is none to show."""
        with app.app_context():
            template, _profile = _salary_linked_template(seed_user)

            resp = auth_client.get(f"/templates/{template.id}/edit")
            body = resp.get_data(as_text=True)

            assert resp.status_code == 200
            assert "Amount history" not in body

    def test_the_first_price_reads_starting_price(self, app):
        """The first price has no date, so its line says "Starting price" (ruling#6104).

        The panel is rendered on its own over a definition nobody saved: $100.00
        to start with and $120.00 from 2026-06-01, read on 2026-05-31, when the
        change is still ahead.  Each line is compared whole, badge to amount.
        Nothing in the panel is pressed: a price changes in the Amount box alone.
        """
        with app.app_context():
            template = TransactionTemplate(name="Geico")
            for effective_date, amount in (
                (None, "100.00"), (date(2026, 6, 1), "120.00"),
            ):
                template.amount_versions.append(TemplateAmountVersion(
                    series_number=1, effective_date=effective_date, amount=Decimal(amount),
                ))
            macros = app.jinja_env.get_template("_amount_macros.html").module

            panel = str(macros.amount_history(
                tas.build_amount_history(template, date(2026, 5, 31)),
            ))

            assert _panel_lines(panel) == [
                ["Scheduled", "Jun 1, 2026", "$120.00"],
                ["Current", "Starting price", "$100.00"],
            ]
            assert "<form" not in panel and "<button" not in panel
