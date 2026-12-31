"""A pass that could not finish looking withholds the swipe and says why: the near tier's undecided
line, an envelope the statement explains whole, and each bound the pass publishes.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import (
    DAY_WINDOW,
    BankLine,
    MerchantSection,
    ReviewBounds,
    ReviewSet,
    TransferEnds,
)
from app.services.statement_match._already_held import (
    HeldRows,
)

from tests._empty import EMPTY_LIST
from tests._ledger_rows import a_purchase
from tests._statement_rows import a_rule, an_import
from tests.test_services.test_statement_match._builders import (
    no_cash_back, nothing_said, nothing_to_turn_down,
)

from ._helpers import MERCHANT, _groceries, _swipe, _file, _purchases_in


class TestAPassThatCouldNotFinishLookingWITHHOLDS:
    """Developer ruling 2026-08-26: fail closed, and say what was dropped."""

    def test_a_line_the_near_tier_could_not_decide_is_withheld_with_a_reason(self, app, seed_user):
        """The `$356.61` shape, refused before an automatic door reaches it.

        Two of the owner's own Food Lion purchases sit within half a percent of
        the bank's line, so the near tier admits both and refuses to choose.
        The screen already prints *check the match form below before recording
        this as new spending* on such a line; this is that advice made
        structural for a door with nobody reading it.

        **The second Food Lion swipe is withheld TOO since plan step
        ``bank_import:X-f6b-2``**, by the other safeguard (ruling
        **bank_import:R-BI19**): the same two hand rows are named for its
        merchant and sit inside the envelope its rule would file it into, so
        it may be one of them logged at another amount.  *It read "the second
        swipe, whose figure no row is near, IS filed" until then*, which was
        the gap that ruling closes.  The gap is still asked FIRST, so the
        contested line keeps the near tier's own words.  A third swipe from a
        merchant whose envelope holds nothing IS filed -- so a door that
        withheld everything still fails this case.
        """
        with app.app_context():
            envelope = _groceries(seed_user)
            start = seed_user["bootstrap_period"].start_date
            for amount in ("178.32", "178.30"):
                a_purchase(
                    seed_user, envelope, amount=amount,
                    description="Food Lion", purchased_on=start,
                )
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            gas = _groceries(seed_user, name="Gas", amount="200.00")
            a_rule(seed_user, "BJ's Fuel", template_id=gas.template_id)
            statement = an_import(seed_user)
            _swipe(seed_user, statement, amount="-178.29", posted_on=start)
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start + timedelta(days=1), sequence_in_group=1,
            )
            _swipe(
                seed_user, statement, amount="-47.61", merchant="BJ's Fuel",
                posted_on=start + timedelta(days=1), sequence_in_group=2,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert filing.filed_count == 1
            withheld = {
                item.line.amount: item.reason for item in filing.withheld
            }
            assert set(withheld) == {Decimal("-178.29"), Decimal("-10.89")}
            assert "it could go with more than one line or item" in withheld[Decimal("-178.29")]
            assert withheld[Decimal("-10.89")] == (
                "your records already hold $356.62 leaving that no bank line "
                "explains, named for Food Lion or inside Groceries, so "
                "recording it automatically could count the same money twice"
            )
            # The two hand rows are untouched and nothing joined them; the
            # fuel swipe landed in Gas.
            assert sorted(p.amount for p in _purchases_in(envelope)) == [
                Decimal("178.30"), Decimal("178.32"),
            ]
            assert [p.amount for p in _purchases_in(gas)] == [
                Decimal("47.61"),
            ]

    def test_a_destination_this_statement_explains_whole_is_withheld(self, app, seed_user):
        """Ruling **R-FZ(d)**, applied from the other side of the order.

        That ruling settles a collision between two TICKED items in the
        PROPOSAL's favour.  Auto-apply files BEFORE the proposal is ticked, so
        the same answer has to be reached by withholding: an envelope the
        statement explains as a whole may not also take a purchase, or its
        recorded cost exceeds the line it was matched to.

        Measured 0 of 80 on the developer's own year -- because every hand
        purchase in his books carries a settle day, so the matcher names the
        PURCHASE.  **The shape is reachable rather than hypothetical**: an
        envelope holding UNPOSTED purchases is priced at the reservation they
        make, and a line equal to that figure matches the envelope WHOLE.  This
        case builds exactly that.
        """
        with app.app_context():
            envelope = _groceries(seed_user, amount="500.00")
            a_rule(seed_user, MERCHANT, template_id=envelope.template_id)
            statement = an_import(seed_user)
            start = seed_user["bootstrap_period"].start_date
            # An untouched Projected envelope reserves its whole estimate, so
            # a line at that figure pairs with the ROW itself.
            _swipe(seed_user, statement, amount="-500.00", posted_on=start)
            _swipe(
                seed_user, statement, amount="-10.89",
                posted_on=start + timedelta(days=1), sequence_in_group=1,
            )
            db.session.flush()

            filing = _file(seed_user, statement)
            db.session.flush()

            assert filing.filed_count == 0
            assert [item.line.amount for item in filing.withheld] == [
                Decimal("-10.89"),
            ]
            assert "the two can't be matched" in filing.withheld[0].reason
            assert _purchases_in(envelope) == EMPTY_LIST


class TestEveryBoundThePassPublishesWITHHOLDS:
    """The four arms of :meth:`ReviewSet.search_gap_for`, each shown FIRING.

    **Three of the four are unreachable from ordinary data and that is exactly
    why they are graded here.**  A crowded day needs more than
    :data:`~._propose.MAX_GROUP_DAY_ROWS` candidate rows sharing a bucket, and
    an unpriceable row, here or on another account, needs an amount model that
    cannot value it -- the first two measure ZERO on the developer's own 378 lines.  An arm nothing
    can reach is an arm nothing can catch breaking, so these build the published bound
    directly, on the value the pass hands out, rather than waiting for data
    that would make the defect expensive first.
    """

    @staticmethod
    def _a_review(**bounds):
        """Return a ReviewSet publishing *bounds* and nothing else."""
        return ReviewSet(
            # **No default on the dataclass, so every construction states it**
            # (plan step ``bank_import:X-gj-4b``): empty bars mean *nothing is
            # barred*, and that is the value that reads as safe.  This helper
            # exercises no SKIP and no card-payment merchant, so empty is honest.
            answers=nothing_said(),
            proposals=(), unmatched=(),
            held_rows=HeldRows(
                rows=(), on_other_accounts=(), account_name="Checking",
                cash_back=no_cash_back(), turned_away={},
            ),
            creatable=(), parked=(), add_shut=(),
            recordable_inflows=(),
            merchants=MerchantSection(merchants=(), templates=()),
            bounds=ReviewBounds(
                calendar_opens=None,
                before_calendar_count=0,
                before_calendar_last_day=None,
                crowded_days=bounds.get("crowded_days", ()),
                unpriceable_count=bounds.get("unpriceable_count", 0),
                unpriceable_elsewhere_count=bounds.get(
                    "unpriceable_elsewhere_count", 0,
                ),
            ),
            declined_lines=bounds.get("declined", {}),
            # No proposal, so no line to turn one down for (step#7759).
            if_turned_down=nothing_to_turn_down(),
            # No account a transfer may name (task#5274): these cases
            # exercise no TRANSFER.
            transfer_ends=TransferEnds(
                out_of_here=None, sources=(), destinations=(),
                day_refusals={},
            ),
        )

    @staticmethod
    def _a_line(day, line_id=7):
        """Return the bank line the arms are asked about."""
        return BankLine(
            line_id=line_id, posted_on=day, amount=Decimal("-10.89"),
            description="POINT OF SALE DEBIT L340 (Food Lion)",
            transaction_on=None, merchant_id=1, merchant="Food Lion",
        )

    def test_a_clean_pass_reports_no_gap(self):
        """The control that stops the four arms firing on everything."""
        day = date(2026, 8, 17)

        assert self._a_review().search_gap_for(self._a_line(day)) is None

    def test_an_undecided_near_line_reports_its_own_gap(self):
        """The measured arm: the near tier admitted a row and would not pick."""
        day = date(2026, 8, 17)

        gap = self._a_review(
            declined={7: "one of your own rows is close enough to this"},
        ).search_gap_for(
            self._a_line(day),
        )

        assert gap is not None and "close enough" in gap

    @pytest.mark.parametrize("offset", [0, DAY_WINDOW, -DAY_WINDOW])
    def test_a_crowded_day_inside_the_pairing_window_reports_a_gap(
        self, offset,
    ):
        """The group search skipped a day this line could have paired across.

        Measured on the WINDOW rather than on the line's own day, because that
        is the span :func:`~._propose._groups` pairs a line to a bucket over --
        a narrower test would clear a line the search never looked for a group
        for.  All three edges of the window, so a strict-vs-inclusive slip on
        either end is caught.
        """
        day = date(2026, 8, 17)
        crowded = day + timedelta(days=offset)

        gap = self._a_review(crowded_days=(crowded,)).search_gap_for(
            self._a_line(day),
        )

        assert gap is not None and f"{crowded:%b %-d}" in gap

    def test_a_crowded_day_beyond_the_window_reports_nothing(self):
        """...and one the line could never have paired across does not.

        Without this the arm would withhold every line on the account the
        moment one day anywhere got crowded, which is a bound that has stopped
        bounding anything.
        """
        day = date(2026, 8, 17)

        gap = self._a_review(
            crowded_days=(day + timedelta(days=DAY_WINDOW + 1),),
        ).search_gap_for(self._a_line(day))

        assert gap is None

    def test_an_unpriceable_row_withholds_every_line(self):
        """Account-wide blindness withholds account-wide.

        A row the amount model cannot value is absent from the candidate set
        entirely, so there is no line it can be said not to match -- which
        makes *no proposal claimed this* an answer about a search that could
        not be run.
        """
        day = date(2026, 8, 17)

        gap = self._a_review(unpriceable_count=2).search_gap_for(
            self._a_line(day),
        )

        assert gap is not None and "can't work out the amount of 2" in gap

    def test_an_unpriceable_row_on_another_account_withholds_every_line(self):
        """A line here could be its money too, and the sentence says where it is."""
        day = date(2026, 8, 17)

        gap = self._a_review(unpriceable_elsewhere_count=3).search_gap_for(
            self._a_line(day),
        )

        assert gap == (
            "Shekel can't work out the amount of 3 of the items on your other "
            "accounts, so it couldn't compare them with this line"
        )

    def test_the_two_counts_are_never_added(self):
        """One bill counted on both sides is one bill.

        Planned on this account and paid from another, and nothing can price
        it: each count holds it once, and two would be one too many.
        """
        day = date(2026, 8, 17)

        gap = self._a_review(
            unpriceable_count=1, unpriceable_elsewhere_count=1,
        ).search_gap_for(self._a_line(day))

        assert gap == (
            "Shekel can't work out the amount of 1 of your items on this "
            "account, so it couldn't compare it with this line"
        )
