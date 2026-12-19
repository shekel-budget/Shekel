"""Balance-at seam tests: the forward view, what every account holds at forward dates.

Moved from ``test_liability.py`` at plan task plan#4146, when the debts-only
``liability_owed_at_dates`` became the kind-blind and sign-blind
:func:`~app.services.balance_at.forward_balances` (ruling plan#4141).  Every
moved case asserts the dollars it asserted there, stated as the balance the
account HOLDS rather than what it OWES, and the two no-baseline cases expect
the refusal (ruling plan#4136).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import BaselineMissingError
from app.services import balance_at
from app.services.scenario_resolver import get_baseline_scenario
from app.services.balance_at import BalanceContext
from tests._test_helpers import (
    all_periods,
    create_account_of_type,
    insert_trueup_event,
    make_investment_account,
    make_loan_payment_template,
    one_off_row_of,
)

from ._helpers import _no_baseline, _owed_today, _make_mortgage


class TestForwardBalances:
    """``forward_balances``: the seam's FORWARD multi-date, multi-account view.

    The seam entry that closed the W9906 fence hole
    (``docs/audits/balance_architecture/followup_fence_loan_owed_at_dates.md``):
    the horizon liability band used to reach past the seam into
    ``net_worth_kernel.loan_owed_at_dates`` and hold half the boundary rule (the
    non-amortizing flat carry) itself.  Since plan step credit_card:CC-1 (ruling
    R-CC14) the view is kind-blind -- every account's future is the
    kind-correct read, a loan's schedule or any other account's replay -- and
    since plan task plan#4146 it is sign-blind (ruling plan#4141), answering
    what each account HOLDS, and refuses a missing baseline (ruling plan#4136).
    These tests pin both arms of that read, the one-read-per-account shape, the
    one feed load for the set, the today-point source, the held sign, and the
    forward-only domain.
    """

    def test_amortizing_loan_amortizes_across_future_dates(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A mortgage's held balance strictly rises toward zero across future dates.

        A mortgage originated a year ago whose $200,000 balance is stated
        TODAY, at setup -- the mid-life-import shape, recorded the way the
        setup door records it (plan step R20: a ``tracking_start``).  The
        assertion is what makes it amortize: since plan step R16-b-2 (ruling
        R-R71) the plan charges every contractual installment after the
        loan's LATEST assertion, so with only its origination anchor the year
        of unrecorded installments would stand as arrears and the debt would
        GROW (the shape
        :meth:`test_forward_held_credits_only_future_installments_not_overdue_ones`
        pins).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365), tracked_from=date.today(),
            )
            today = date.today()
            samples = [
                today,
                date(today.year + 1, 12, 31),
                date(today.year + 2, 12, 31),
            ]

            # The caller hands the HELD balance (ruling R-CC47, plan step
            # credit_card:CC-5-5c): -200,000.00 is what a loan owing $200,000
            # holds, and the view returns what it holds at every date.
            held = balance_at.forward_balances(
                [acct], bctx, samples,
                {acct.id: Decimal("-200000.00")},
            )

            series = held[acct.id]
            assert len(series) == len(samples)
            # Today is the caller's confirmed held balance; each later year end
            # has had another year of scheduled principal applied, so the held
            # balance rises monotonically toward zero (the debt falls).
            assert series[0] == Decimal("-200000.00")
            assert series[1] > series[0]
            assert series[2] > series[1]

    def test_today_point_is_the_callers_confirmed_balance(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The today point comes from *current_balances*, never a schedule walk.

        Load-bearing: the caller's current balance is the ledger-confirmed figure
        the net-worth hero renders, so a band built on this reconciles with the
        hero at index 0 by construction.  A schedule walk at ``today`` would
        instead report the balance net of any OVERDUE unconfirmed payment (the
        due-basis rows stay in the forward walk), UNDERSTATING the debt.

        Pinned by passing a current balance the schedule could not possibly
        produce: it must come back at index 0.  The balance is passed HELD
        (ruling R-CC47, plan step credit_card:CC-5-5c) -- ``-sentinel``, a loan
        owing the sentinel -- and the view returns it as handed.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            sentinel = Decimal("123456.78")

            held = balance_at.forward_balances(
                [acct], bctx, [date.today()], {acct.id: -sentinel},
            )

            assert held[acct.id] == [-sentinel]

    def test_a_card_with_no_rows_reads_its_opening_flat(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A revolving Credit Card with nothing planned reads its fold: the opening, flat.

        The CONTROL for the case below.  Since plan step credit_card:CC-1
        (ruling R-CC14) the view reads every non-loan account's replay at each
        future date rather than holding it flat; a card with no rows folds to
        its asserted ``-500.00`` on every day, so the figures here are the ones
        the old flat hold gave -- which is exactly why this case alone cannot
        tell the two rules apart, and the sibling with planned rows can.  Also
        pins the sign convention: a card owing $500 HOLDS ``-500.00``, and the
        view returns that held figure (ruling plan#4141); a consumer wanting
        what it owes crosses it through ``liability_sign.owed``.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()
            today = bctx.as_of
            samples = [today, date(today.year + 1, 12, 31),
                       date(today.year + 5, 12, 31)]

            held = balance_at.forward_balances(
                [card], bctx, samples, {card.id: Decimal("-500.00")},
            )

            # -500.00 at every sample: today from the caller, the future from
            # a fold that holds no row to move it.
            assert held[card.id] == [Decimal("-500.00")] * 3

    def test_a_cards_planned_rows_move_it_across_the_horizon(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A card's projected purchase and payment move its held balance by date.

        THE rule plan step credit_card:CC-1 ships (ruling ``credit_card:R-CC14``,
        design ``credit_card_from_scratch.md`` 3.1): a non-loan account's
        forward model is its fold -- opening plus recorded movements plus the
        still-projected plan -- read at each future sample date, where the
        seam used to hold a card flat "because it has no forward model".  This
        test REPLACES ``test_non_amortizing_liability_holds_flat``, which pinned
        that flat hold; the developer ruled the behaviour changed (R-CC14,
        2026-09-18), the one exception CLAUDE.md rule 5 allows.

        The card is asserted at ``-500.00``.  A ``$120.00`` purchase is planned
        in period 6 and a ``$200.00`` payment (an income row on the card) in
        period 8; the samples are today, the START of period 7 (after the
        purchase, before the payment) and the year end after next (after
        both).  Hand-computed, the card HOLDS the fold (ruling plan#4141)::

            today                 caller's -500.00
            period 7 start        -500.00 - 120.00 = -620.00
            Dec 31 next year      -620.00 + 200.00 = -420.00

        The second future point differs from the first, so a view that read
        ONE forward figure and repeated it, or that still held flat, fails
        here.  Every future point also equals the kind-correct scalar's own
        answer at that date: the view and ``balance_at`` are readings of ONE
        dispatch (``_kind_correct._account_balances_at_dates``), so the horizon
        cannot drift from the account page.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            scenario = get_baseline_scenario(user_id)
            bctx = BalanceContext.build(user_id)
            periods = seed_periods_today
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            one_off_row_of(
                periods[6],
                name="Groceries on the card",
                amount=Decimal("120.00"),
                user_id=user_id,
                account_id=card.id,
                scenario_id=scenario.id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            )
            one_off_row_of(
                periods[8],
                name="Card payment",
                amount=Decimal("200.00"),
                user_id=user_id,
                account_id=card.id,
                scenario_id=scenario.id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            )
            db.session.commit()
            today = bctx.as_of
            between = periods[7].start_date
            assert periods[6].start_date < between <= periods[8].start_date - timedelta(days=1)
            assert between > today
            year_end = date(today.year + 1, 12, 31)
            samples = [today, between, year_end]

            held = balance_at.forward_balances(
                [card], bctx, samples, {card.id: Decimal("-500.00")},
            )

            assert held[card.id] == [
                Decimal("-500.00"), Decimal("-620.00"), Decimal("-420.00"),
            ]
            # The same dispatch answers the scalar, so the view's future
            # points ARE the account page's figures for those days.
            for sample, held_on in zip(samples[1:], held[card.id][1:]):
                assert held_on == balance_at.balance_at(card, bctx, sample)

    def test_an_asset_reads_what_it_holds(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A checking account's planned expense moves its held balance by date.

        The view is kind-blind and sign-blind since plan task plan#4146 (ruling
        plan#4141), so an asset reads its replay in the one held sign, positive
        while it holds money.  A checking account asserted at ``1,000.00``
        plans a ``$120.00`` expense in period 6; hand-computed::

            today                 caller's 1,000.00
            period 7 start        1,000.00 - 120.00 = 880.00

        The future point also equals the kind-correct scalar's own answer at
        that date, the reading the account page shows.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            scenario = get_baseline_scenario(user_id)
            bctx = BalanceContext.build(user_id)
            periods = seed_periods_today
            checking = create_account_of_type(
                seed_user, db.session, "Checking", "Bills Checking",
                anchor_balance=Decimal("1000.00"),
            )
            one_off_row_of(
                periods[6],
                name="Car repair",
                amount=Decimal("120.00"),
                user_id=user_id,
                account_id=checking.id,
                scenario_id=scenario.id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            )
            db.session.commit()
            today = bctx.as_of
            between = periods[7].start_date
            assert between > today

            held = balance_at.forward_balances(
                [checking], bctx, [today, between],
                {checking.id: Decimal("1000.00")},
            )

            assert held[checking.id] == [Decimal("1000.00"), Decimal("880.00")]
            assert held[checking.id][1] == balance_at.balance_at(
                checking, bctx, between,
            )

    def test_no_baseline_refuses_a_card_with_planned_rows(
        self, app, db, seed_user, seed_periods_today,
    ):
        """With no baseline scenario the view refuses, even for a card with rows planned.

        Ruling plan#4136: the view refuses a missing baseline like every other
        seam read, raising into ruling R-BW's one handler.  It held the card
        flat at what it owed today until plan task plan#4146.  Pinned on a card
        carrying planned rows so that the case is not vacuous -- under a
        baseline those rows move the view (the sibling above), so a flat answer
        here would be a wrong figure, not a degenerate right one.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            scenario = get_baseline_scenario(user_id)
            periods = seed_periods_today
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            one_off_row_of(
                periods[6],
                name="Groceries on the card",
                amount=Decimal("120.00"),
                user_id=user_id,
                account_id=card.id,
                scenario_id=scenario.id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            )
            db.session.commit()
            no_baseline = _no_baseline(user_id)
            today = no_baseline.as_of
            samples = [today, periods[7].start_date, date(today.year + 1, 12, 31)]

            with pytest.raises(BaselineMissingError):
                balance_at.forward_balances(
                    [card], no_baseline, samples, {card.id: Decimal("-500.00")},
                )

    def test_each_account_is_folded_once_per_pass(
        self, app, db, seed_user, seed_periods_today, monkeypatch,
    ):
        """The view reads each account's producer ONCE over the whole future axis.

        Plan step credit_card:CC-1's condition on its own shape: the view hands
        the kind-correct dispatch the LIST of future dates, so a loan costs one
        ``positions`` walk and a card one ``fold_asset_balances`` assembly, not
        one per sample date.  Counted on the two producers the dispatch reaches,
        with the dates each was handed, because a per-date loop would return the
        identical figures and only the count can see it.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            mortgage, params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            insert_trueup_event(
                params, Decimal("200000.00"), anchor_date=date.today(),
            )
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()
            today = bctx.as_of
            future = [
                date(today.year + 1, 12, 31),
                date(today.year + 2, 12, 31),
                date(today.year + 3, 12, 31),
            ]
            samples = [today, *future]

            # Pylint: ``import-outside-toplevel`` -- the private seam modules
            # are reached only here, to count the producers' calls.
            # pylint: disable=import-outside-toplevel
            from app.services.balance_at import _asset_fold, _kind_correct

            positions_calls: list[list[date]] = []
            fold_calls: list[list[date]] = []
            real_positions = _kind_correct.positions
            real_fold = _asset_fold.fold_asset_balances

            def counting_positions(account, ctx, dates):
                positions_calls.append(list(dates))
                return real_positions(account, ctx, dates)

            def counting_fold(account, ctx, dates, inputs):
                fold_calls.append(list(dates))
                return real_fold(account, ctx, dates, inputs)

            monkeypatch.setattr(_kind_correct, "positions", counting_positions)
            monkeypatch.setattr(
                _asset_fold, "fold_asset_balances", counting_fold,
            )

            # Both current balances are HELD (R-CC47): the loan owing $200,000
            # holds -200,000.00, the card owing $500 holds -500.00.
            held = balance_at.forward_balances(
                [mortgage, card], bctx, samples,
                {mortgage.id: Decimal("-200000.00"), card.id: Decimal("-500.00")},
            )

            assert positions_calls == [future], positions_calls
            assert fold_calls == [future], fold_calls
            assert len(held[mortgage.id]) == len(held[card.id]) == 4

    def test_the_feeds_load_once_for_the_account_set(
        self, app, db, seed_user, seed_periods_today, monkeypatch,
    ):
        """Every account's contribution feed loads in ONE batch, and answers as the scalar does.

        Plan task plan#4146: the view loads the whole set's modelled-contribution
        feeds through ``_inputs._contribution_inputs_for_accounts`` once, as
        ``build_maps`` does for the period map, where a read through the
        single-account ``balance_at_dates`` loads one per account.  Counted at
        the investment-params loader that both paths reach, with the accounts
        each call was handed: the per-account path makes four calls of one
        account here, the batch path one call of four.

        Two 401(k)s at a 7% assumed return carry the feed that matters: their
        params are what make them grow.  Each future point must equal the
        single-account scalar's answer at that date, so the batch cannot hand
        an account a different feed than its own read would.  The growth
        assertion keeps that comparison from going vacuous: a feed that lost
        its params would hold the account flat.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            first = make_investment_account(
                seed_user, db.session, periods[0], Decimal("10000.00"),
                name="401k A",
            )
            second = make_investment_account(
                seed_user, db.session, periods[0], Decimal("20000.00"),
                name="401k B",
            )
            mortgage, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365), tracked_from=date.today(),
            )
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()
            accounts = [first, second, mortgage, card]
            today = bctx.as_of
            future = [date(today.year + 1, 12, 31), date(today.year + 2, 12, 31)]
            current = {
                account.id: balance_at.balance_at(account, bctx, today)
                for account in accounts
            }

            # Pylint: ``import-outside-toplevel`` -- the private seam module is
            # reached only here, to count the loader's calls.
            # pylint: disable=import-outside-toplevel
            from app.services.balance_at import _inputs

            loader_calls: list[list[int]] = []
            real_loader = _inputs.load_investment_params_for_accounts

            def counting_loader(loaded):
                loader_calls.append([account.id for account in loaded])
                return real_loader(loaded)

            monkeypatch.setattr(
                _inputs, "load_investment_params_for_accounts", counting_loader,
            )
            held = balance_at.forward_balances(
                accounts, bctx, [today, *future], current,
            )
            monkeypatch.undo()

            assert loader_calls == [[account.id for account in accounts]], (
                loader_calls
            )
            for account in (first, second):
                series = held[account.id]
                assert series[0] == current[account.id]
                assert series[0] < series[1] < series[2], series
                for sample, held_on in zip(future, series[1:]):
                    assert held_on == balance_at.balance_at(
                        account, bctx, sample,
                    )

    def test_no_baseline_scenario_refuses_every_account(
        self, app, db, seed_user, seed_periods_today,
    ):
        """``scenario=None`` is refused, an amortizing mortgage included.

        Ruling plan#4136: with no baseline no loan is resolvable and no plan can
        be folded, and the view answers that the way every other seam read
        does, by raising into ruling R-BW's one handler.  It was the one public
        seam entry that did NOT raise until plan task plan#4146, holding every
        liability flat at what it owed today; no page reached that state,
        because the page's other balance reads refuse first.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            today = date.today()
            samples = [today, date(today.year + 1, 12, 31)]

            # Passed HELD (R-CC47): a loan owing $200,000 holds -200,000.00.
            with pytest.raises(BaselineMissingError):
                balance_at.forward_balances(
                    [acct], _no_baseline(user_id), samples,
                    {acct.id: Decimal("-200000.00")},
                )

    def test_no_baseline_refuses_even_a_read_with_nothing_ahead(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A no-baseline read of today alone is refused too: the view's own guard.

        The two cases above would raise without the view's guard, from the
        producers beneath it (measured at plan task plan#4146 by deleting the
        guard: both still passed).  A read whose only sample is today asks the
        producers nothing, so only the guard at the view's door can refuse it,
        and ruling plan#4136 says a missing baseline is refused like every other
        seam read, whatever the read would have computed.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()
            no_baseline = _no_baseline(user_id)

            with pytest.raises(BaselineMissingError):
                balance_at.forward_balances(
                    [card], no_baseline, [no_baseline.as_of],
                    {card.id: Decimal("-500.00")},
                )

    def test_an_account_missing_from_current_balances_is_zero(
        self, app, db, seed_user, seed_periods_today,
    ):
        """An account absent from *current_balances* reads 0, not a KeyError."""
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()

            held = balance_at.forward_balances(
                [card], bctx, [date.today()], {},
            )

            assert held[card.id] == [Decimal("0")]

    def test_past_sample_date_raises(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A past date is a LEDGER read, not a projection -- the seam refuses it.

        The forward-only domain is a runtime invariant, not a docstring note.  A
        consumer that wants a loan's past balance must ask ``balance_at``, which
        folds an amortizing account's recorded events for its past (the only
        complete record -- it books the true-ups that have no schedule row).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            yesterday = date.today() - timedelta(days=1)

            # Passed HELD (R-CC47), like every caller's current balance: a
            # loan owing $200,000 holds -200,000.00.
            with pytest.raises(ValueError, match="FORWARD"):
                balance_at.forward_balances(
                    [acct], bctx, [yesterday, date.today()],
                    {acct.id: Decimal("-200000.00")},
                )

    def test_projection_is_joined_by_date_not_by_position(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Sample dates are joined BY DATE, so their ORDER cannot mis-value the view.

        The dispatch's returned values must never be consumed positionally.  If
        they were, de-duplicating or sorting the sample dates inside the view
        -- a natural optimization, since the schedule walk is the expensive part
        -- would silently shift every point of the band with no crash and no
        failing test.

        Pinned by passing the samples OUT of chronological order: the +2y point
        must still hold MORE (owe less) than the +1y point, whatever order they
        arrive in.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            today = date.today()
            plus_one = date(today.year + 1, 12, 31)
            plus_two = date(today.year + 2, 12, 31)

            # Deliberately unsorted: today, +2y, +1y.  The current balance is
            # passed HELD (R-CC47): a loan owing $200,000 holds -200,000.00.
            held = balance_at.forward_balances(
                [acct], bctx, [today, plus_two, plus_one],
                {acct.id: Decimal("-200000.00")},
            )

            series = held[acct.id]
            assert series[0] == Decimal("-200000.00")
            # series[1] is the +2y sample and series[2] the +1y sample, so the
            # LATER date must hold strictly more (owe less) -- the opposite of
            # what a positional join against a sorted dispatch would return.
            assert series[1] > series[2], (
                "the +2y sample owes more than the +1y sample: the forward "
                "projection was joined by POSITION, not by date"
            )

    def test_mixed_account_set_in_one_call(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A loan and a card in ONE call: both arms of the read coexist in one result.

        The batch shape the sole caller actually passes.  The amortizing account
        must amortize while the card -- which carries no planned row here --
        folds to its asserted figure at every date, in the same result dict.
        The mortgage's $200,000 is stated today, at setup, so that it
        amortizes (see :meth:`test_amortizing_loan_amortizes_across_future_dates`).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365), tracked_from=date.today(),
            )
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            db.session.commit()
            today = date.today()
            samples = [today, date(today.year + 1, 12, 31)]

            # Both current balances are HELD (R-CC47): the loan owing $200,000
            # holds -200,000.00, the card owing $500 holds -500.00.
            held = balance_at.forward_balances(
                [acct, card], bctx, samples,
                {acct.id: Decimal("-200000.00"), card.id: Decimal("-500.00")},
            )

            assert set(held) == {acct.id, card.id}
            # The loan amortizes (its held balance rises toward zero); the
            # card's fold holds no row, so it reads its asserted -500.00 at
            # every date.
            assert held[acct.id][1] > held[acct.id][0]
            assert held[card.id] == [Decimal("-500.00"), Decimal("-500.00")]

    def test_forward_held_credits_only_future_installments_not_overdue_ones(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The view's forward point folds the PLAN, not the contractual schedule (B-9).

        A mortgage originated a year ago with NO payment records carries a year of
        overdue unconfirmed installments.  The retired forward walk credited every
        one of them, reporting the loan paid down for installments nobody made
        (finding B-9); the view now folds the forward PLAN -- here a manual
        $1,000.00 recurring payment, below the $1,083.33 a month of interest --
        so its forward point owes STRICTLY MORE than the contractual walk.  Until
        plan step recurrence:R16-f the loan had no recurring payment and its plan
        billed no missed installment; such a loan is planned as its contract line
        now (rulings plan#3982, plan#3983), crediting each installment as the
        walk does, so it cannot tell the two apart.

        **And the skipped year is CHARGED** (plan step R16-b-2, ruling R-R71,
        finding D53): the plan charges every contractual installment after the
        loan's latest assertion -- here its origination -- whether or not a
        payment lands in it, so the twelve unpaid months' interest stands when
        the first plan payment arrives, that payment clears interest before
        principal, and the shortfall capitalizes.  The forward point therefore
        owes MORE than today's balance, not less (the months before the
        owner's schedule opens are charged and paid by nothing, and the
        payment is below the interest after them).  Until R16-b-2 this asserted
        the opposite ("still amortizes below today's balance"), which was B-9's
        "an overdue slot with no record holds flat" -- a rule about what an
        unpaid installment PAYS that had been read as a rule about what an
        unpaid month CHARGES.

        The caller hands the view the balance the loan HOLDS (ruling R-CC47,
        plan step credit_card:CC-5-5c): ``-200,000.00``, a loan owing
        $200,000.  Handed ``+200,000.00`` -- the owed sign this case passed
        before CC-5-5c -- the today point reads a $200,000 CREDIT, and the
        "holds less than today" assertion below holds for any forward figure
        below that.  The today point is pinned first so the comparison cannot
        go vacuous that way again.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            acct, _params = _make_mortgage(
                db, seed_user,
                all_periods(user_id)[0],
                Decimal("200000.00"), date.today() - timedelta(days=365),
            )
            make_loan_payment_template(
                db.session, seed_user, acct, amount="1000.00",
                derive_from_loan=False,
            )
            db.session.commit()
            today = date.today()
            far_out = date(today.year + 1, 12, 31)

            # Passed HELD (R-CC47): a loan owing $200,000 holds -200,000.00.
            held = balance_at.forward_balances(
                [acct], bctx, [today, far_out],
                {acct.id: Decimal("-200000.00")},
            )
            # Non-vacuity: today's point is the -$200,000 the loan holds, so the
            # comparison with the forward point below measures arrears and not
            # the sign of the caller's figure.
            assert held[acct.id][0] == Decimal("-200000.00")

            # The contract line's installments, each split as if paid on its
            # due date (ruling plan#4029; ``state.schedule``'s unconfirmed rows
            # until plan step recurrence:R16-f deleted them).
            forward_rows = balance_at.loan_contract_installments(acct, bctx)
            # The fixture really is in the hazardous state: a year of overdue
            # unconfirmed installments the retired walk would have credited.
            overdue = [r for r in forward_rows if r.due_date <= today]
            assert len(overdue) > 6, "expected a run of overdue unconfirmed rows"
            due_by = [r for r in forward_rows if r.due_date <= far_out]
            contractual_walk = (
                due_by[-1].balance_after if due_by
                else _owed_today(acct, bctx)
            )

            # The view pays what the owner pays, below the interest, so its
            # forward point owes strictly more than the contractual walk: it
            # holds strictly less than minus that walk's owed figure.
            assert held[acct.id][1] < -contractual_walk
            # And it CHARGES every one of the skipped months (R-R71), so the
            # arrears capitalize at the first plan payment and the forward point
            # holds less (owes more) than today's balance.
            assert held[acct.id][1] < held[acct.id][0]

    def test_today_point_ignores_overdue_rows_that_would_understate_the_debt(
        self, app, db, seed_user, seed_periods_today,
    ):
        """An OVERDUE unpaid payment must not shrink the today point.

        This fixture is the real hazard, not a contrived one: the mortgage was
        originated a year ago with NO payments recorded, so its schedule carries
        a dozen UNCONFIRMED rows already past due.  The retired forward walk
        deliberately kept overdue rows in its walk (the project's due-basis
        treatment), so a schedule walk AT TODAY reports the balance net of
        payments that were never made -- thousands of dollars less than the loan
        actually owes.

        The seam must not do that.  Its today point is the caller's
        ledger-confirmed balance, full stop.  Pinned by asserting the two
        differ: the contractual schedule walk (recomputed inline as an independent
        oracle) understates, and the seam does not follow it.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            bctx = BalanceContext.build(user_id)
            periods = all_periods(user_id)
            acct, _params = _make_mortgage(
                db, seed_user, periods[0], Decimal("200000.00"),
                date.today() - timedelta(days=365),
            )
            today = date.today()
            confirmed = Decimal("200000.00")

            # The contract line's installments, each split as if paid on its
            # due date (ruling plan#4029; ``state.schedule``'s unconfirmed rows
            # until plan step recurrence:R16-f deleted them).
            forward_rows = balance_at.loan_contract_installments(acct, bctx)
            overdue = [row for row in forward_rows if row.due_date <= today]
            # The fixture really is in the hazardous state.
            assert overdue, "expected overdue unconfirmed rows in this fixture"
            # The contractual walk (last unconfirmed row on-or-before today),
            # recomputed inline -- the understating value the seam must NOT follow.
            walk_at_today = overdue[-1].balance_after
            assert walk_at_today < confirmed, (
                "a schedule walk at today should understate the debt here"
            )

            # ``confirmed`` is what the loan OWES; the caller hands the view the
            # balance it HOLDS (R-CC47), which is its negation.
            held = balance_at.forward_balances(
                [acct], bctx, [today], {acct.id: -confirmed},
            )

            # The seam reports the confirmed held balance, not what the
            # schedule wishes was paid.
            assert held[acct.id] == [-confirmed]
            assert held[acct.id][0] != -walk_at_today
