"""The salary pages show what is taxed and never paid beside the gross (step#2638).

**ruling#5262**: "Gross stays $3,631.70, with '+ $4.14 taxed, not paid'
beside it so you can match it to the stub."  On the cockpit the hero's Gross
chip and the "Where this paycheck goes" card's footer say it, the card's on
every step, and the "Lines this paycheck" card lists the line under its own
heading with its own bar (``sal-ded-bar--imputed_income``, which
``salary.css`` styles: :mod:`tests.test_arch.test_every_line_kind_has_a_bar_style`).
The projection ledger's row adds up without it, its Gross is the money paid,
and a row whose paycheck carries the line states it beneath that Gross in the
same words (task#5495).

Every case prices under :data:`~tests._test_helpers.NO_TAX_LAW`, so no tax is
withheld and the deposit is the gross, 2,884.62 ($75,000.00 a year / 26, the
profile :func:`~tests._salary_profiles.day_job_profile` builds), with or without the line;
the tax charged on the amount is the engine's, graded by
``tests/test_services/test_the_taxed_not_paid_kind.py``.  Each case focuses a
saved period, so none depends on the day it runs.
"""

import re
from html import unescape

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from tests._salary_profiles import day_job_profile
from tests._test_helpers import (
    NO_TAX_LAW, make_flat_paycheck_line, make_line_cadence_rule,
)


#: What the cockpit states beside a 2,884.62 gross for a 4.14 line.
_BESIDE = "+ $4.14 taxed, not paid"


def _visible(html):
    """Return *html*'s visible text, entities decoded, one space apart."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _gross_chip(html):
    """Return the visible text of the hero's Gross chip."""
    match = re.search(
        r'<div class="pulse-chip">\s*<div class="pulse-chip__label">Gross</div>(.*?)'
        r'</div>\s*</div>',
        html, re.DOTALL,
    )
    return _visible(match.group(1))


def _card_footer(html):
    """Return the visible text of the "Where this paycheck goes" card's footer."""
    match = re.search(r'<div class="sal-comp-foot">(.*?)</div>', html, re.DOTALL)
    return _visible(match.group(1))


def _lines_card(html):
    """Return the HTML of the "Lines this paycheck" card."""
    return html[html.index('id="anatomy-lines"'):]


def _a_profile_with_the_line(seed_user):
    """The seeded owner's profile with a flat 4.14 "Taxed, not paid to you" line every paycheck."""
    profile = day_job_profile(seed_user)
    make_flat_paycheck_line(
        profile, "Imputed Income", "4.14", PaycheckLineKindEnum.IMPUTED_INCOME,
    )
    db.session.commit()
    return profile


class TestTheCockpit:
    """The hero chip, the card's footer and the lines card, on the page and on a step."""

    def test_the_gross_chip_and_the_footer_state_it_beside_the_gross(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """Gross 2,884.62 with "+ $4.14 taxed, not paid" beside it, in the chip and the footer.

        The footer's line adds up: 2,884.62 + 4.14 - 0.00 pre-tax =
        2,888.76 taxable.  The hero's net is the gross, the money paid: no
        tax is withheld under this law, and the 4.14 is never paid.
        """
        tax_law(NO_TAX_LAW)
        with app.app_context():
            _a_profile_with_the_line(seed_user)
            resp = auth_client.get(f"/salary?period={seed_periods[5].id}")
            assert resp.status_code == 200
            html = resp.data.decode()

            assert _gross_chip(html) == f"$2,884.62 {_BESIDE}"
            assert _card_footer(html).startswith(
                f"Gross $2,884.62 {_BESIDE} · taxable $2,888.76 "
            )
            hero = re.search(r'<div class="nw-hero__num font-mono">(.*?)</div>', html)
            assert hero.group(1) == "$2,884.62"

    def test_the_lines_card_lists_it_under_its_own_heading_and_bar(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """The line sits under "Taxed, not paid to you", its bar the kind's own class.

        The only line, so it is the largest and its bar is 100.0.
        """
        tax_law(NO_TAX_LAW)
        with app.app_context():
            _a_profile_with_the_line(seed_user)
            html = auth_client.get(f"/salary?period={seed_periods[5].id}").data.decode()
            card = _lines_card(html)

            assert re.search(
                r'<div class="sal-grp-label">Taxed, not paid to you</div>\s*'
                r'<div class="sal-ded-row">\s*'
                r'<span class="sal-ded-name">Imputed Income</span>\s*'
                r'<div class="sal-ded-track" aria-hidden="true">\s*'
                r'<div class="sal-ded-bar sal-ded-bar--imputed_income"\s*'
                r'data-progress-pct="100.0"></div>\s*</div>\s*'
                r'<span class="sal-ded-amt font-mono">\$4.14</span>',
                card,
            )

    def test_a_step_to_another_paycheck_says_it_too(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """The anatomy fragment, the card a step swaps in, carries the footer's words."""
        tax_law(NO_TAX_LAW)
        with app.app_context():
            profile = _a_profile_with_the_line(seed_user)
            resp = auth_client.get(f"/salary/{profile.id}/anatomy/{seed_periods[6].id}")
            assert resp.status_code == 200
            assert _card_footer(resp.data.decode()).startswith(
                f"Gross $2,884.62 {_BESIDE} · taxable $2,888.76 "
            )

    def test_a_profile_with_no_such_line_states_nothing(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """No line of the kind: the chip is its gross alone, the footer as it was."""
        tax_law(NO_TAX_LAW)
        with app.app_context():
            day_job_profile(seed_user)
            html = auth_client.get(f"/salary?period={seed_periods[5].id}").data.decode()

            assert _gross_chip(html) == "$2,884.62"
            assert _card_footer(html).startswith("Gross $2,884.62 · taxable $2,884.62 ")
            assert "taxed, not paid" not in html


def _a_profile_with_the_line_twice_a_month(seed_user):
    """The seeded owner's profile with a flat 4.14 line taken at most twice a month.

    The cadence of the owner's own stubs, which leave the line off a month's
    third paycheck: of :func:`seed_periods`' paydays from 2026-01-02 every
    14 days, it skips 2026-01-30 (``seed_periods[2]``), January's third.
    """
    profile = day_job_profile(seed_user)
    line = make_flat_paycheck_line(
        profile, "Imputed Income", "4.14", PaycheckLineKindEnum.IMPUTED_INCOME,
    )
    make_line_cadence_rule(line, 24)
    db.session.commit()
    return profile


def _ledger_row_cells(html, period):
    """Return the visible text of *period*'s ledger row's figure cells.

    Annual salary, Gross, Pre-Tax, Taxes, Post-Tax, After-Tax and Net, in
    that order: each ``text-end`` cell of the row whose label links to
    *period*.
    """
    row = re.search(rf'period={period.id}".*?</tr>', html, re.DOTALL).group(0)
    cells = re.findall(r'<td class="text-end[^"]*">\s*(.*?)\s*</td>', row, re.DOTALL)
    return [_visible(cell) for cell in cells]


class TestTheProjectionLedger:
    """A ledger row adds up without the amount, and states it beside its Gross, the money paid."""

    def test_a_row_with_the_line_states_it_beside_its_gross(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """2026-01-16 carries the line: Gross 2,884.62 with "+ $4.14 taxed, not paid".

        The Gross is the money paid and the row adds up without the 4.14:
        Gross - pre-tax - taxes - post-tax + after-tax = net:
        2,884.62 - 0 - 0.00 - 0 + 0 = 2,884.62 (no tax under this law).
        """
        tax_law(NO_TAX_LAW)
        with app.app_context():
            profile = _a_profile_with_the_line_twice_a_month(seed_user)
            resp = auth_client.get(f"/salary/{profile.id}/projection")
            assert resp.status_code == 200

            assert _ledger_row_cells(resp.data.decode(), seed_periods[1]) == [
                "$75,000.12", f"$2,884.62 {_BESIDE}", "--", "-$0.00", "--", "--",
                "$2,884.62",
            ]

    def test_a_row_without_the_line_states_nothing(
        self, app, auth_client, seed_user, seed_periods, tax_law,
    ):
        """2026-01-30, January's third paycheck, skips the line: its Gross stands alone.

        The same ledger as the row that carries it, so each row reads its own
        paycheck: 2,884.62 - 0 - 0.00 - 0 + 0 = 2,884.62.
        """
        tax_law(NO_TAX_LAW)
        with app.app_context():
            profile = _a_profile_with_the_line_twice_a_month(seed_user)
            html = auth_client.get(f"/salary/{profile.id}/projection").data.decode()

            assert _ledger_row_cells(html, seed_periods[2]) == [
                "$75,000.12", "$2,884.62", "--", "-$0.00", "--", "--", "$2,884.62",
            ]
