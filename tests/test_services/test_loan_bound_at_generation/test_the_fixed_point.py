"""One generate pass is a fixed point: the rows it writes do not move the bound they were written
under.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.services.recurrence import ClosesOn
from app.services.recurring_definition import resolved_definition
from tests._test_helpers import create_loan_account

from ._helpers import (
    ORIGINATION,
    PAYMENT_DAY,
    TERM_MONTHS,
    INSTALLMENTS,
    D47_PAYMENT,
    D47_PAYOFF,
    _ctx,
    _short_loan,
    _payment,
    _second_payment,
    _generate,
    _maintain,
    _occurrences_stored,
)


class TestOnePassIsAFixedPoint:
    """The bound is folded over the rows the pass writes, and it does not move.

    Since plan step R16-b-2 this is so by CONSTRUCTION rather than by the two
    tiers happening to agree: the ESTIMATED tier prices every occurrence a
    definition names that the schedule places and no row in any state
    answers (ruling **R-R64**), dated as its row would be (**R-R69**) and
    through the one function the written row is priced by (**R-R67**), for
    EVERY definition into the loan.  So a row this pass writes answers its
    occurrence at the cash and the date the estimate already carried, and
    the payoff read before the write is the payoff read after it.
    """

    def test_generating_the_rows_does_not_move_the_bound_they_were_written_under(
        self, app, db, seed_user, seed_periods,
    ):
        """Generate, re-read, maintain, generate again: same stop, no new row.

        Measured on the harness's first door before R16-b-2 as well:
        ``2029-02-22`` before and after 101 rows, 0 created on the second
        pass, for the loan's standing payment on the contract's own cadence.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            before = resolved_definition(template, _ctx(seed_user)).closing

            first = _generate(template, _ctx(seed_user))
            db.session.commit()
            after = resolved_definition(template, _ctx(seed_user)).closing
            maintained = _maintain(template, _ctx(seed_user))
            db.session.commit()
            again = _generate(template, _ctx(seed_user))
            db.session.commit()

            assert len(first) == len(INSTALLMENTS)
            assert after == before
            assert maintained == []
            assert again == []
            assert _occurrences_stored(template) == list(INSTALLMENTS)

    def test_a_second_definition_does_not_move_the_bound_either(
        self, app, db, seed_user, seed_periods,
    ):
        """Plan ledger row D47's shape, from generation's side.

        On the tree this module was first cut against, a second definition's
        rows moved the payoff EARLIER once written, because the estimate
        priced from the standing payment alone: the harness's fourth door
        landed two rows past the settled stop and the maintain pass retired
        them.  Since R16-b-2 the estimate sums the second definition too, so
        its rows are already priced before they exist.  The second payment
        here is a FULL one (:data:`D47_PAYMENT`), so the sum moves the payoff
        to 03-15 and the precondition is what an estimate blind to the
        second definition fails: an adversarial review of the re-cut planted
        that blindness and measured a ``$50.00`` second payment seeing
        nothing, because it leaves the payoff where the standing payment
        alone puts it.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            standing = _payment(db.session, seed_user, loan)
            standing.name = "The app-bounded payment"
            db.session.flush()
            second = _second_payment(
                db.session, seed_user, loan, amount=D47_PAYMENT,
            )
            db.session.commit()
            before = resolved_definition(standing, _ctx(seed_user)).closing
            assert before.derived == ClosesOn(on=D47_PAYOFF), (
                "precondition: the summed estimate closes the loan on 03-15 "
                "before any row exists; 04-15 is the standing payment alone"
            )

            first = _generate(standing, _ctx(seed_user))
            db.session.commit()
            first_second = _generate(second, _ctx(seed_user))
            db.session.commit()
            after = resolved_definition(standing, _ctx(seed_user)).closing
            maintained = _maintain(standing, _ctx(seed_user))
            maintained_second = _maintain(second, _ctx(seed_user))
            db.session.commit()

            assert sorted(row.occurs_on for row in first) == list(INSTALLMENTS[:2])
            assert sorted(row.occurs_on for row in first_second) == list(INSTALLMENTS[:2])
            assert after == before
            assert maintained == []
            assert maintained_second == []
            assert _occurrences_stored(standing) == list(INSTALLMENTS[:2])
            assert _occurrences_stored(second) == list(INSTALLMENTS[:2])

    def test_the_rounding_cent_is_stable_rather_than_a_break(
        self, app, db, seed_user, seed_periods,
    ):
        """Plan ledger row REC-517, pinned as the STABLE shape it is on this tree.

        ``$3,000.00`` at 5% over three months: the contract's last installment
        is ``$1,008.35`` and the level payment ``$1,008.34``.  The amount
        model's derive arm bills the level payment on every installment,
        the estimate is priced by that same arm (ruling **R-R67**), so three
        installments leave ``$0.01`` owing and the fold needs a fourth: the
        payoff reads 2026-05-15 -- ONE INSTALLMENT LATE, the contract's is
        2026-04-15 -- before any row exists, the pass writes four rows, the
        payoff still reads 2026-05-15, and a second pass writes nothing.
        **The date pinned here is the DEFECT's, deliberately**: plan step
        R16-f owns the residual (the contract bills it on the final
        installment) and re-pins this case at 2026-04-15 and three rows.
        What this module's first cut measured on the tree before R16-b-2 was
        the two tiers PARTING on that cent (payoff 04-15 before the rows,
        05-15 after); the cent is now one tier's, and it does not move.
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session, name="Leaves A Cent",
                principal=Decimal("3000.00"), rate=Decimal("0.05000"),
                term=TERM_MONTHS, origination_date=ORIGINATION,
                payment_day=PAYMENT_DAY,
            )
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            one_late = date(2026, 5, 15)
            before = resolved_definition(template, _ctx(seed_user)).closing
            assert before.derived == ClosesOn(on=one_late), (
                "REC-517: the level payment leaves a cent, so the fold needs a "
                "fourth installment -- R16-f re-pins this at 2026-04-15"
            )

            first = _generate(template, _ctx(seed_user))
            db.session.commit()
            after = resolved_definition(template, _ctx(seed_user)).closing
            again = _generate(template, _ctx(seed_user))
            db.session.commit()

            assert sorted(row.occurs_on for row in first) == [
                *INSTALLMENTS, one_late,
            ]
            assert after == before
            assert again == []
