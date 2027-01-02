"""The page's pulse region: the hero's figure, the still-due totals, the chart's JSON, the STREET
band's boxes, the peak chip, the next period's caption link, and the hero's captions
(staleness, a negative balance's sign).
"""

import html as html_mod
import json
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.models.amount_ownership import AmountOwnership
from app.models.ref import AccountType
from app.models.transaction import Transaction
from app.services import account_service, transfer_service
from app.utils.dates import display_today
from tests._events import bought, paid
from tests._test_helpers import (
    one_off_row_of,
    last_covered_day,
    add_anchor_history as _add_anchor_history,
    add_txn as _add_txn,
    create_savings_account,
    current_pay_period,
    generate_row_of,
    make_expense_template,
    restate_opening_equity,
    stored_transfer_of_no_item,
)
from tests._unplanned import bought_once, set_aside


def _the_pages_day(seed_user):
    """The day the page calls today: its read pass's, whatever timezone the process is in."""
    return BalanceContext.build(seed_user["user"].id).as_of


def _street_boxes(client):
    """What each box of the street says, first day to last, each as one line of words."""
    page = client.get("/dashboard").data.decode()
    return [
        " ".join(re.sub(r"<[^>]+>", " ", box).split())
        for box in re.findall(r'<li class="street__day.*?>(.*?)</li>', page, flags=re.DOTALL)
    ]


def _called_out(client):
    """How the street calls out each item in it: ``{name: (the colour's class, the word)}``."""
    says = {}
    for state, due in re.findall(
        r'<div class="street__due(?: street__due--([\w-]+))?">(.*?)</div>',
        client.get("/dashboard").data.decode(), flags=re.DOTALL,
    ):
        word = re.search(r'"(?:street__overdue|visually-hidden)">([\w ]+)<', due)
        for name in re.findall(r'<span class="street__bill">(\w+)', due):
            says[name] = (state, word.group(1) if word else "")
    return says


# ── Page rendering: the pulse region ────────────────────────────────


class TestDashboardPulseRendering:
    """The rebuilt page renders the pulse region (canvas / street / chips)."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_root_serves_dashboard(self, app, auth_client):
        """GET / returns 200 with the pulse hero label."""
        with app.app_context():
            resp = auth_client.get("/")
            assert resp.status_code == 200
            assert b"End of this period" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_dashboard_url_still_works(self, app, auth_client):
        """GET /dashboard returns 200 with the same pulse content.

        Re-pointed off the removed "Due Soon" header (audit "Rebuild
        decisions" anatomy item 3) to the surviving street-band head, which
        labels the day-by-day per-bill surface.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            assert b"This period, day by day" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_root_does_not_contain_grid(self, app, auth_client):
        """GET / does NOT contain grid-specific content."""
        with app.app_context():
            resp = auth_client.get("/")
            assert resp.status_code == 200
            assert b"grid-table" not in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_dashboard_has_open_grid_link(self, app, auth_client):
        """The pulse sky carries an 'Open Grid' link to the working surface."""
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            assert b"Open Grid" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_hero_money_string_renders(self, app, auth_client):
        """The hero shows the as-of-today balance via the money macro.

        seed_user's account is anchored at $1,000.00 with no transactions,
        so the as-of-today projected balance is exactly $1,000.00, rendered
        ``$1,000.00`` by the shared money macro.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The click-to-edit hero control carries the figure.
            assert 'id="balance-display"' in html
            assert "$1,000.00" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_still_due_total_renders(self, app, auth_client, seed_user):
        """The still-due-this-period total renders the floored remaining sum.

        Current period bills (B4a remaining basis, transfers included):
          * untracked Rent $300.00 -> contributes effective $300.00.
        Still-due total = $300.00, rendered ``$300.00``.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            _add_txn(
                db.session, seed_user, cur, "Rent", "300.00",
                due_date=cur.start_date + timedelta(days=2),
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Still due this period" in html
            # The total appears in the sky chip and the street head -- the
            # period's single still-due figure.  (The "Due Soon" header that
            # also carried it was removed: audit "Rebuild decisions" anatomy
            # item 3.)
            assert "$300.00" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_still_due_floors_over_budget_envelope_and_includes_transfer(
        self, app, auth_client, seed_user,
    ):
        """Still-due = floored-remaining for tracked rows + transfer included.

        Hand-computed current-period total (B4a remaining floored at zero,
        B4b transfers included):
          * untracked Rent $300.00          -> $300.00
          * over-budget envelope ($100 est,  -> $0.00 (floored, not -$30)
            $130 entries)
          * projected transfer-out $200.00   -> $200.00 (included)
        Total = 300.00 + 0.00 + 200.00 = $500.00.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)

            _add_txn(
                db.session, seed_user, cur, "Rent", "300.00",
                due_date=cur.start_date + timedelta(days=2),
            )

            # Over-budget tracked envelope: $100 budget, $130 spent.  The
            # definition's own row (the engine's, plan step balance:X-cf-4),
            # due on the paycheck's start as an every-paycheck row is.
            template = make_expense_template(
                db.session, seed_user, amount="100.00", name="Groceries",
                category_key="Groceries", is_envelope=True,
            )
            envelope = generate_row_of(template, cur)
            bought(envelope, Decimal("130.00"), cur.start_date, description="overspend")

            # Projected transfer-out from checking -> savings, $200.00.
            savings_type = (
                db.session.query(AccountType).filter_by(name="Savings").one()
            )
            savings = account_service.create_account(
                account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=savings_type.id,
                    name="Sweep",
                    anchor_balance=Decimal("0.00"),
                ),
            )
            db.session.add(savings)
            db.session.flush()
            transfer_service.create_transfer(
                transfer_service.TransferSpec(
                    user_id=seed_user["user"].id,
                    from_account_id=seed_user["account"].id,
                    to_account_id=savings.id,
                    pay_period_id=cur.id,
                    scenario_id=seed_user["scenario"].id,
                    amount_ownership=AmountOwnership.own(Decimal("200.00")),
                    status_id=ref_cache.status_id(StatusEnum.PROJECTED),
                    category_id=None,
                    due_date=cur.start_date + timedelta(days=4),
                ),
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # 300.00 + 0.00 (floored) + 200.00 = 500.00.
            assert "$500.00" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_chart_json_present_and_first_value_equals_hero(self, app, auth_client):
        """data-chart JSON is present; its first value equals the hero figure.

        With no transactions, the as-of-today hero ($1,000.00) equals the
        current period's projected end balance, which is the chart's first
        point by construction.  The route serializes that to a float, so
        the chart's first value is ``1000.0``.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The canvas carries the serialized chart contract.  Jinja
            # HTML-escapes the JSON string into the attribute, so unescape
            # before parsing (the established chart-JSON route-test pattern).
            match = re.search(r"data-chart='([^']*)'", html)
            assert match is not None, "data-chart attribute missing"
            chart = json.loads(html_mod.unescape(match.group(1)))
            assert chart["labels"], "chart has no labels"
            assert chart["values"], "chart has no values"
            # First value == hero == $1,000.00 -> 1000.0 (float boundary).
            assert chart["values"][0] == 1000.0
            # The hero money string is on the page for the same figure.
            assert "$1,000.00" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_due_soon_rows_render_with_dual_entry_amount(self, app, auth_client, seed_user):
        """Dated rows render in the STREET's boxes; a tracked row shows dual amount.

        A tracked envelope ($500 budget, $200 entries) renders its dual
        ``$200.00 / $500.00`` amount, and a plain bill renders its single
        amount.  Re-pointed off the removed Due Soon list (audit "Rebuild
        decisions" anatomy item 3) to the STREET band, which now carries
        the per-bill rows via the SAME money-macro output: both bills are
        dated, so both render in it.
        """

        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            _add_txn(
                db.session, seed_user, cur, "Rent", "1200.00",
                due_date=cur.start_date + timedelta(days=1),
            )
            # The tracked definition's own row (the engine's, plan step
            # balance:X-cf-4): dated on the paycheck's start, so in a box of
            # the STREET like the Rent beside it.
            template = make_expense_template(
                db.session, seed_user, amount="500.00", name="Groceries",
                category_key="Groceries", is_envelope=True,
            )
            tracked = generate_row_of(template, cur)
            bought(tracked, Decimal("200.00"), cur.start_date, description="groceries")
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Rent" in html
            assert "Groceries" in html
            # Plain bill single amount; tracked bill dual amount -- both in
            # the STREET.
            assert "$1,200.00" in html
            assert "$200.00 / $500.00" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_due_soon_excludes_settled_bill(self, app, auth_client, seed_user):
        """A settled (done) expense is not drawn in the STREET -- it is paid.

        Re-pointed off the removed Due Soon list (audit "Rebuild decisions"
        anatomy item 3): a paid row drops out of the unpaid-rows query that
        feeds the street, so its name never reaches the response.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            _add_txn(
                db.session, seed_user, cur, "Already Paid", "500.00",
                status_enum=StatusEnum.DONE, settled_amount="500.00",
                due_date=cur.start_date,
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            assert "Already Paid" not in resp.data.decode()

    @pytest.mark.usefixtures("seed_periods_today")
    def test_due_soon_empty_state(self, app, auth_client):
        """No current-period bills -> page renders, $0.00 totals, empty boxes.

        Re-pointed under the audit's "Rebuild decisions" anatomy item 3:
        the removed Due Soon list took its "No upcoming bills" empty-state
        copy with it.  What is true now is asserted instead -- the page
        renders, the still-due total floors to $0.00 (sky chip + street
        head), and the STREET draws its days with no bill in any (the
        ``street__due`` group is the discriminator; the last box's period end
        is outside one) and no "anytime this period" shelf.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Still due this period" in html
            assert "$0.00" in html
            # No bill in any box and no undated shelf with zero due rows.
            assert html.count('<li class="street__day') == 14
            assert "street__due" not in html
            assert "Anytime this period" not in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_an_undated_transfer_sits_on_the_shelf(self, app, auth_client, seed_user):
        """A $50.00 transfer to savings with no due date and no item: on the shelf at $50.00.

        It has no day to be drawn on, so no box holds it.  One of an item is drawn on its
        paycheck's first day (``test_the_street_and_due_soon.py``).
        """
        with app.app_context():
            savings = create_savings_account(
                seed_user, db.session, "Rainy Day", Decimal("0.00"),
            )
            stored_transfer_of_no_item(
                seed_user, savings,
                current_pay_period(seed_user["user"].id),
                amount=Decimal("50.00"),
            )
            db.session.commit()

            html = auth_client.get("/dashboard").data.decode()

            shelf = html[html.index("Anytime this period:"):]
            shelf = " ".join(shelf[:shelf.index("</div>")].split())
            assert "Transfer to Rainy Day" in shelf
            assert '<span class="font-mono">$50.00</span>' in shelf
            assert "street__due" not in html

    def test_peak_chip_renders_highest_point_ahead(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The peak chip renders 'Highest point ahead' + money + grid link.

        A $1,200.00 projected income two periods out (offset 2) lifts that
        period's projected end balance -- and every period from it forward,
        which carries the windfall -- to 1,000.00 + 1,200.00 = $2,200.00,
        the highest point in the otherwise-flat horizon.  The peak is the
        FIRST period to reach it (offset 2; the earlier flat periods stay
        at 1,000.00).  The peak chip mirrors the trough: the label
        'Highest point ahead', the $2,200.00 money string, and the grid
        deep-link at the peak's offset (``/grid?offset=2`` -- a distinct
        offset no other chip emits, so the link proves the PEAK chip
        rendered).

        NOTE: the peak chip template markup is being added in parallel by
        the design session.  Until that lands this test FAILS (the producer
        already supplies ``pulse.peak``); the failure is expected-pending-
        template, not a producer defect.
        """
        with app.app_context():
            # POSITIONAL, not resolved through the app's own search (plan step
            # C2-f1).  ``seed_periods_today`` puts today in index 4; the peak
            # chip's ``offset=2`` is what this asserts, so a fixture that
            # picked its period with ``period_starting_after`` -- the same
            # search the producer walks -- would move WITH a defect in it and
            # the test would still pass.  Never a producer as its own oracle
            # (``docs/plans/verification.md`` #2).
            cur = seed_periods_today[4]
            assert cur.start_date <= date.today() <= last_covered_day(cur)
            peak_period = seed_periods_today[6]
            one_off_row_of(
                peak_period,
                name="Windfall",
                amount=Decimal("1200.00"),
                user_id=peak_period.user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Highest point ahead" in html
            # 1,000.00 anchor + 1,200.00 income = $2,200.00.
            assert "$2,200.00" in html
            # The peak's grid deep-link at offset 2 (distinct from any other
            # chip's link), proving the PEAK chip rendered it.
            assert 'href="/grid?offset=2"' in html

    def test_next_period_total_renders_in_chip_caption_link(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The next-period still-due total is the still-due chip caption link.

        Re-pointed off the removed Due Soon section's next-period footer
        line (audit "Rebuild decisions" anatomy item 3, consequence (a):
        the next-period TOTAL moves into the still-due chip as a caption
        link to ``grid.index?offset=1``).  A $175.00 projected bill in the
        NEXT period appears only as that caption total -- its row lives on
        the grid -- so the chip reads "next period $175.00 . view in grid"
        and links to ``/grid?offset=1``.
        """
        with app.app_context():
            # POSITIONAL -- see the peak test above for why the fixture does
            # not ask the search this asserts on.
            cur = seed_periods_today[4]
            assert cur.start_date <= date.today() <= last_covered_day(cur)
            nxt = seed_periods_today[5]
            _add_txn(
                db.session, seed_user, nxt, "Next Period Bill", "175.00",
                due_date=nxt.start_date + timedelta(days=1),
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The chip caption link carries the next-period total and the
            # grid deep-link (the template renders lowercase "next period").
            assert "next period" in html
            assert "$175.00" in html
            assert "view in grid" in html
            assert 'href="/grid?offset=1"' in html
            # The next-period bill's ROW is NOT on the dashboard (grid only).
            assert "Next Period Bill" not in html


# ── The street: its boxes, and what each bill in one says ───────────


class TestTheStreetsBoxes:
    """What each day's box of the street says, and which bills it calls out."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_bill_due_on_the_last_day_shares_its_box_with_the_periods_end(
        self, app, auth_client, seed_user,
    ):
        """$250.00 due the last day: the bill, then what the period ends with, $750.00.

        $1,000.00 less the $250.00.  Both were pinned to one point of the line, the
        bill below it and the end above, so that neither printed over the other.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            _add_txn(
                db.session, seed_user, cur, "End Day Bill", "250.00",
                due_date=last_covered_day(cur),
            )
            db.session.commit()

            boxes = _street_boxes(auth_client)

            day = last_covered_day(cur).strftime("%a %-d")
            assert boxes[-1].endswith("End Day Bill $250.00 Period ends $750.00")
            assert day in boxes[-1]
            assert not any("Period ends" in box for box in boxes[:-1])

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_late_bill_says_its_own_date_and_no_other_bill_does(
        self, app, auth_client, seed_user,
    ):
        """Due twelve days before the paycheck, beside one due the day after payday.

        Its owner pays it, so in the first box it has "overdue" and its own due date over it
        alone: the box's date is not the bill's.  Drawn at the end of the line until
        ruling#7060, with nothing saying when it was due.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            late = cur.start_date - timedelta(days=12)
            _add_txn(
                db.session, seed_user, cur, "Late Bill", "80.00", due_date=late,
            ).template.paid_by_hand = True
            _add_txn(
                db.session, seed_user, cur, "Next Day", "20.00",
                due_date=cur.start_date + timedelta(days=1),
            )
            db.session.commit()

            boxes = _street_boxes(auth_client)

            assert boxes[0].endswith(
                f"overdue due {late.strftime('%b %-d')} Late Bill $80.00"
            )
            assert "Next Day $20.00" in boxes[1]
            assert "due " not in boxes[1].replace("overdue", "")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_where_one_bill_is_due_another_day_each_date_is_said(
        self, app, auth_client, seed_user,
    ):
        """Late, due twelve days before the paycheck, shares payday's box with one due that day.

        Said over Late alone, its date read as the payday bill's too: they stand one under the
        other (step#1253, whose closed bank puts Saturday's bill beside Monday's).
        """
        with app.app_context():
            payday = current_pay_period(seed_user["user"].id).start_date
            late = payday - timedelta(days=12)
            for name, due_date in (("Late Bill", late), ("Payday Bill", payday)):
                _add_txn(
                    db.session, seed_user, current_pay_period(seed_user["user"].id), name,
                    "80.00", due_date=due_date, is_envelope=True,
                )
            db.session.commit()

            assert _street_boxes(auth_client)[0].endswith(
                f"due {late.strftime('%b %-d')} Late Bill $80.00 "
                f"due {payday.strftime('%b %-d')} Payday Bill $80.00"
            )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_one_box_is_today_and_it_says_so(self, app, auth_client, seed_user):
        """In words and to a screen reader, not by its shade alone."""
        with app.app_context():
            boxes = _street_boxes(auth_client)
            today = _the_pages_day(seed_user)

            assert [box for box in boxes if "Today," in box] == [
                f"Today, {today.strftime('%a %-d')}"
            ]
            page = auth_client.get("/dashboard").data.decode()
            assert re.findall(r'<li class="([^"]*)" aria-current="date"', page) == [
                "street__day street__day--today"
            ]
            assert page.count('aria-current="date"') == 1
            assert page.count("street__day--today") == 1

    @pytest.mark.usefixtures("seed_periods_today")
    def test_only_the_bills_he_pays_are_called_out(self, app, auth_client, seed_user):
        """Overdue from the day after its due date, and to pay until then; nothing else is.

        Six $10.00 bills, three of them his to pay: due yesterday, today and in four days, two
        on each day (step#7066, ruling#7694).  One due today is still on time.
        """
        with app.app_context():
            cur, today = current_pay_period(seed_user["user"].id), _the_pages_day(seed_user)
            for name, days in (("yesterday", -1), ("today", 0), ("fourth", 4)):
                for who in ("Mine", "Auto"):
                    _add_txn(
                        db.session, seed_user, cur, f"{who}_{name}", "10.00",
                        due_date=today + timedelta(days=days),
                    ).template.paid_by_hand = who == "Mine"
            db.session.commit()

            assert _called_out(auth_client) == {
                "Mine_yesterday": ("late", "overdue"), "Auto_yesterday": ("", ""),
                "Mine_today": ("to-pay", "to pay"), "Auto_today": ("", ""),
                "Mine_fourth": ("to-pay", "to pay"), "Auto_fourth": ("", ""),
            }

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_money_set_aside_for_one_time_expenses_is_never_overdue(
        self, auth_client, seed_user,
    ):
        """Due the same day as a late bill he pays: "overdue" is over the bill alone (step#6129).

        The $10.00 bill and an $80.00 order came out of its $350.00, so it is listed at
        350 - 10 - 80 = $260.00 and that alone.
        """
        cur, yesterday = (
            current_pay_period(seed_user["user"].id), _the_pages_day(seed_user) - timedelta(days=1)
        )
        _item, (row,) = set_aside(seed_user, cur)
        row.stated_due_date = yesterday
        _add_txn(
            db.session, seed_user, cur, "Late", "10.00", due_date=yesterday,
        ).template.paid_by_hand = True
        bought_once(seed_user, cur, "Order", "80.00", planned="80.00")
        paid(db.session.query(Transaction).filter_by(name="Order").one())
        db.session.commit()

        assert _called_out(auth_client) == {"Late": ("late", "overdue"), "Unplanned": ("", "")}
        assert any(box.endswith("Unplanned $260.00") for box in _street_boxes(auth_client))

    @pytest.mark.usefixtures("seed_periods_today")
    def test_an_envelope_spent_past_its_budget_is_marked(self, app, auth_client, seed_user):
        """$130.00 of $100.00 is marked, and $100.00 of $100.00, spent whole, is not."""
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            for name, spent in (("Over", "130.00"), ("Whole", "100.00")):
                bought(_add_txn(
                    db.session, seed_user, cur, name, "100.00",
                    due_date=cur.start_date, is_envelope=True,
                ), Decimal(spent), cur.start_date)
            db.session.commit()

            page = auth_client.get("/dashboard").data.decode()

            assert re.findall(r'<span class="(street__bill[^"]*)">(\w+)', page) == [
                ("street__bill street__bill--over", "Over"), ("street__bill", "Whole"),
                ("street__bill", "Period"),
            ]


# ── Hero captions: staleness, money-macro negative formatting ───────


class TestHeroCaptions:
    """The hero's last-checked caption (staleness) and money formatting."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_stale_anchor_caption_warns(self, app, auth_client, seed_user):
        """An anchor older than the threshold renders the stale caption.

        The seeded account asserts on the owner's bootstrap day, which is
        years before the 20-days-ago row appended here, so that row is the
        latest.  20 > 14 (default threshold), so the caption carries the stale
        class + icon.  The balance typed is Checking's own $1,000.00, so it
        matched, and the words are that it was last checked then (ruling#7032).

        *It used to DELETE the origination first, on the ground that the
        factory wrote it "at NOW".  Neither half survives plan step X-f3c-2c:
        the row is dated on the bootstrap day rather than now, and the table is
        append-only, so nothing may delete it.*
        """
        with app.app_context():
            _add_anchor_history(
                db.session, seed_user["account"], "1000.00", days_ago=20,
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            checked_on = display_today() - timedelta(days=20)
            assert f"last checked {checked_on.strftime('%b %-d')}" in html
            assert "matched your bank" not in html
            # The stale fragment carries the warning class on the caption.
            assert "pulse-stale" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_negative_balance_uses_sign_before_dollar(self, app, auth_client, seed_user):
        """A negative as-of-today balance renders -$X.XX, never $-X.XX.

        Checking holds $100.00, and a $500.00 projected expense due TODAY drives
        the as-of-today balance to 100.00 - 500.00 = -$400.00.  The shared
        money macro must place the sign before the dollar symbol.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            account = seed_user["account"]
            restate_opening_equity(db.session, account, Decimal("100.00"))
            _add_txn(
                db.session, seed_user, cur, "Big Bill", "500.00",
                due_date=date.today(),
            )
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "-$400.00" in html
            assert "$-400.00" not in html
