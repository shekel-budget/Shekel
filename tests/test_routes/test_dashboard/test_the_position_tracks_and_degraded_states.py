"""The page-load-only position tracks (savings goals and debt), and the two degraded states the
page renders instead of the pulse: no projectable account, and no pay period covering today.
"""

from decimal import Decimal

from app.utils.dates import add_months, display_today


# ── Position tracks ──────────────────────────────────────────────────


class TestDashboardTracks:
    """The page-load-only position tracks (savings goals + debt)."""

    def test_savings_goal_track_renders(
        self, app, auth_client, seed_full_user_data_today, db,
    ):
        """An active savings goal renders its name, target, and rail marker.

        seed_full_user_data_today seeds an 'Emergency Fund' goal ($10,000
        target, no target_date and no recurring contribution to the goal
        account).  The Position tier renders the goal name, the $10,000.00
        target destination, and the you-are-here rail marker (positioned
        from progress_pct).  With no contribution the destination caption
        reads 'no recurring contribution'; with no target_date the pace
        pill is correctly absent.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Position" in html
            assert "Emergency Fund" in html
            assert "$10,000.00" in html
            assert "no recurring contribution" in html
            # The rail marker positions from the goal's progress percent.
            assert "data-rail-pct=" in html

    def test_goal_pace_pill_renders_when_target_date_set(
        self, app, auth_client, seed_user, seed_periods_today, db,
    ):
        """A goal with a target_date renders a pace verdict pill.

        pace is None without a target_date (so the pill is absent for the
        default fixture goal); a goal WITH a target_date resolves a pace
        from calculate_trajectory, and the pace_pill macro renders a
        verdict-pill chip.  This locks the pill rendering path.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.savings_goal import SavingsGoal
        from tests._test_helpers import create_savings_account

        with app.app_context():
            acct = create_savings_account(
                seed_user, db.session, "Goal Account",
                Decimal("2500.00"),
            )
            goal = SavingsGoal(
                user_id=seed_user["user"].id,
                account_id=acct.id,
                name="House Fund",
                target_amount=Decimal("10000.00"),
                # Relative to the APP's today, never a hard-coded calendar
                # date.  ``date(2027, 6, 1)`` was in the future when it was
                # written and becomes the PAST on 2027-06-01, after which
                # ``calculate_trajectory`` resolves no pace and the pill this
                # test exists to lock never renders -- so the test would have
                # started failing that morning.  Caught by the calendar sweep
                # at SHEKEL_FAKE_TODAY=2028-02-29.
                target_date=add_months(display_today(), 10),
            )
            db.session.add(goal)
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "House Fund" in html
            # A pace verdict pill renders (one of Ahead / On track / Behind).
            assert "verdict-pill" in html

    def test_debt_track_renders_marker_and_debt_free(
        self, app, auth_client, seed_user, seed_periods_today, db,
    ):
        """A loan renders the D10 debt track: hero figure, caption, percent rail.

        The D10 ruling (2026-07-09) INVERTED the track's presentation:
        the CURRENT total debt is now the hero figure (``track__pos-num``),
        the destination is its caption ("to $0 . loans paid off <Mon YYYY>",
        worded that way as of plan step X-q3 -- the date covers the debts
        that HAVE a payoff model), and the rail's here-label carries only the
        percent ("N% paid").
        The old anatomy (a "$X left" rail mid-label under a "$0" hero) is
        retired; the word "left" no longer appears in the track.

        A $1,000.00 auto loan (create_loan_account) with no recorded
        payments keeps its ledger-derived balance at the origination
        principal regardless of the wall-clock date (the balance is
        payment-record-driven, not schedule-elapsed), so the hero renders
        exactly $1,000.00 and the principal-paid fraction is exactly 0,
        making the rail label read "0% paid".  seed_user has no savings
        goals, so the debt hero is the page's only ``track__pos-num``.
        """
        # pylint: disable=import-outside-toplevel
        from tests._test_helpers import create_loan_account

        with app.app_context():
            create_loan_account(seed_user, db.session, name="Auto Loan")
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Debt payoff" in html
            # D10 hero: the CURRENT figure leads, in the pos-num slot
            # (asserted glued to its class so the pulse hero's identical
            # $1,000.00 elsewhere on the page cannot satisfy it).
            assert 'track__pos-num font-mono">$1,000.00' in html
            # D10 caption: the destination, then the projected arrival.
            assert "to $0" in html
            assert "loans paid off" in html
            # D10 rail label: only the percent -- exactly 0% with no
            # payments recorded against the $1,000.00 principal.
            assert "0% paid" in html
            # The route scales the principal-paid fraction to a percent on
            # the rail marker's data attribute.
            assert "data-rail-pct=" in html

    def test_debt_rail_renders_the_percent_not_the_raw_fraction(
        self, app, auth_client, seed_user, seed_periods_today, db,
    ):
        """The rail renders 60%, not 0.6 -- the scaled value, not the field.

        Plan step X-u made ``principal_paid_fraction`` a ``DebtSummary`` field,
        and the route's ``_DebtTrackView`` carries the summary WHOLE beside the
        percent it scales from it.  So the template can now reach the figure two
        ways, and only one of them is renderable: ``.principal_paid_pct`` is the
        0-100 float the rail positions from, while ``.summary
        .principal_paid_fraction`` is the ``Decimal`` in ``[0, 1]``.

        The existing marker test cannot tell them apart -- its fixture's
        fraction is exactly 0, which renders "0% paid" either way.  This one
        trues a $1,000.00 loan down to a known $400.00, so the fraction is
        (1000.00 - 400.00) / 1000.00 = 0.6 and the honest rail reads
        **60% paid** where a template reading the raw field would read "1% paid"
        (``"{:.0f}".format(0.6)``) and position the marker at 0.6% of the rail.
        """
        # pylint: disable=import-outside-toplevel
        from tests._test_helpers import create_loan_account, insert_trueup_event

        with app.app_context():
            acct = create_loan_account(
                seed_user, db.session, name="Trued Auto Loan",
            )
            insert_trueup_event(acct.loan_params, Decimal("400.00"))
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The fixture really is at $400.00 of $1,000.00, so the fraction is
            # 0.6 -- not the 0 the sibling test's fixture produces.
            assert 'track__pos-num font-mono">$400.00' in html
            assert "60% paid" in html
            assert 'data-rail-pct="60.0' in html
            # And the raw fraction is NOT what reached the rail.
            assert "1% paid" not in html
            assert 'data-rail-pct="0.6"' not in html

    def test_debt_track_renders_its_dti_badge_and_tooltip(
        self, app, auth_client, seed_user, seed_periods_today, db,
    ):
        """The debt track's DTI badge and tooltip reach the page.

        Plan step X-s3 re-pointed both from ``tracks.debt.dti_ratio`` /
        ``dti_label`` to ``tracks.debt.summary.dti.ratio`` / ``.label``, and
        X-s3's adversarial review measured that NOTHING covered them: the whole
        of this module passed with the badge and tooltip silently gone, because
        Jinja is on the default ``Undefined`` (no ``StrictUndefined``), so a
        wrong attribute path renders nothing rather than raising.  The
        ``/savings`` twin of this block was covered; this one was not.

        $78,000 / 26 = $3,000 gross biweekly -> $3,000 * 26 / 12 = $6,500
        gross monthly.  A $1,000 auto loan at 5% over 24 months carries a
        $43.87 monthly P&I, so DTI = 43.87 / 6500 * 100 = 0.7% -- 'healthy',
        which is the badge, and the figure the title attribute carries.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.ref import FilingStatus
        from app.models.salary_profile import SalaryProfile
        from tests._test_helpers import create_loan_account, start_test_pay_list

        with app.app_context():
            create_loan_account(
                seed_user, db.session, name="Auto Loan",
                principal=Decimal("1000.00"), rate=Decimal("0.05000"),
                term=24,
            )
            profile = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=seed_user["user"].id,
                scenario_id=seed_user["scenario"].id,
                filing_status_id=db.session.query(FilingStatus).first().id,
                name="DTI Salary",
                state_code="NC",
            )
            db.session.add(profile)
            start_test_pay_list(profile, Decimal("3000.00"))  # $78,000.00 a year / 26
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The tooltip carries the PITI total and the ratio, glued together
            # so a stray "0.7%" elsewhere cannot satisfy it.
            assert 'title="paying $43.87/mo -- DTI 0.7%"' in html
            # The band badge, from the label property derived off that ratio.
            assert "Healthy" in html

    def test_no_goals_no_debt_tracks_absent(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """No goals and no debt -> the tracks section is not rendered.

        The page guards the include on ``tracks.goals or tracks.debt``;
        seed_user has neither, so the Position header is absent.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            assert b"<h6>Position</h6>" not in resp.data


# ── Degraded states ──────────────────────────────────────────────────


class TestDashboardDegraded:
    """The two degraded states the page renders instead of the pulse."""

    def test_no_account_neutral_empty_state(self, app, auth_client, seed_user, db):
        """No projectable account -> the setup copy, and no pulse region.

        Deactivate the only account; the page must render the empty state
        (Gate B7) rather than the pulse region.

        **The copy names the KIND that is missing since ledger row P65**
        (2026-08-18): "an account" was false for the owner this state is
        actually reachable by, who has entered one and had it refused.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.account import Account

        with app.app_context():
            account = db.session.get(Account, seed_user["account"].id)
            account.is_active = False
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "Add a spending account to see your dashboard" in html
            assert "End of this period" not in html

    def test_a_loan_only_owner_still_sees_their_debt_position(
        self, app, auth_client, seed_user, seed_periods_today, db,
    ):
        """One mortgage, no spending account -> the setup card AND the tracks.

        **Ledger row P65, ruled 2026-08-18 (developer)**, and measured on both
        sides of pay-calendar plan step C2-f2e, so it is a defect this page had
        rather than one that step introduced.  ``has_account`` is
        ``resolve_grid_account``, which REFUSES an amortizing account by design
        (ruling D4) because this page renders a cash-flow balance -- so an owner
        who has entered a mortgage and nothing else was told to set up an
        account, while ``compute_tracks_section`` computed their whole debt
        position and the template threw it away.

        The position tier reads no grid account and no pay period, which is why
        it can render beside the card rather than instead of it.  The figures
        are the loan's own: a $200,000.00 principal, so the debt track states
        that total.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.account import Account
        from tests._test_helpers import create_loan_account

        with app.app_context():
            create_loan_account(
                seed_user, db.session, name="Only Mortgage",
                principal=Decimal("200000.00"),
            )
            account = db.session.get(Account, seed_user["account"].id)
            account.is_active = False
            db.session.commit()

            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            # The page still cannot project, so the card and no pulse region.
            assert "Add a spending account to see your dashboard" in html
            assert "End of this period" not in html
            # And the position the owner HAS entered is on the page.
            assert "$200,000.00" in html

    def test_account_no_current_period_generate_cta(self, app, auth_client, seed_user):
        """Account but no pay period covers today -> the generate CTA.

        seed_user (no seed_periods_today) has only the 2024 bootstrap
        period, so no period contains today: the pulse producer returns
        None and the page renders the 'No pay period covers today' CTA.
        """
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "No pay period covers today" in html
            assert "Generate Pay Periods" in html
