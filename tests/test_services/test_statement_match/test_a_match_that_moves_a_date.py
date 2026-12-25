"""The page says, before the press, that a match will move a purchase's date.

finding#4861, built by step#4856.  Matching a bank line to a purchase dated
after the bank posted that line moves the purchase's own date back (ruling
**R-FW**), undoing the match does not put it back, and only the receipt said
so.  Three things say it now and each is graded here: the card's one sentence,
the row in the MATCH pane, and the caption of the bulk control the match
answers to.

**The promise is graded against the WRITE** in
:class:`TestThePageAndTheDoorAgree`, which reads what the page says, accepts
the match, and compares the row.  Every other case is a pure value, built by
hand, because a sentence needs no database.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.services import statement_match
from app.services.pay_calendar import DerivedPeriod
from app.services.statement_match import MatchSubmission, Tab
# Pylint: ``shekel-private-module-import`` -- a test of a service's INTERNALS
# reaches for them by name, the convention this package's test modules keep.
# pylint: disable=shekel-private-module-import
from app.services.statement_match._dating import row_days
from app.services.statement_match._offers import BankLine, MatchProposal
from app.services.statement_match._reconcile import SWEEP_LABELS
from app.services.statement_match._sentence import Ink, for_proposal
from app.services.statement_match._subjects import CandidateRow, RowKind

from tests._events import event
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase,
    a_scope,
    a_transaction,
    an_import,
)
from tests.test_services.test_statement_match.test_reconcile._helpers import (
    _cards,
    _page,
)

#: The paycheck the purchases here are budgeted in.
_PERIOD = DerivedPeriod(
    period_id=9, period_index=8,
    start_date=date(2026, 7, 16), end_date=date(2026, 7, 29),
    end_is_projected=False,
)
#: The day the bank posted the line, inside that paycheck.
_POSTED = date(2026, 7, 20)


def _line(posted_on=_POSTED, amount="-25.00", transaction_on=None):
    """Return one bank line, posted on *posted_on*."""
    return BankLine(
        line_id=1, posted_on=posted_on, amount=Decimal(amount),
        description="POINT OF SALE DEBIT", merchant="Food Lion",
        transaction_on=transaction_on,
    )


def _purchase(purchased_on, row_id=10, amount="-25.00", period=_PERIOD):
    """Return one purchase nobody has settled, dated *purchased_on*."""
    return CandidateRow(
        version_id=1, kind=RowKind.PURCHASE, row_id=row_id,
        name=f"Groceries: Food Lion {row_id}", cash_amount=Decimal(amount),
        settled_on=None, is_settled=False,
        parent_id=900, purchased_on=purchased_on, period=period,
    )


def _proposal(rows, line=None, day_gap=None):
    """Return a match of one line to *rows*, as a tier would offer it."""
    return MatchProposal(
        lines=(line if line is not None else _line(),), rows=tuple(rows),
        day_gap=day_gap,
    )


def _said(proposal):
    """Return the card's sentence as the template joins it, figures left out."""
    return " ".join(
        span.text for span in for_proposal(proposal) if span.text is not None
    )


class TestTheCardSaysItBesideItsOneClickOK:
    """The card's one sentence (ruling **R-HR**), which the OK sits beside."""

    def test_it_says_from_which_day_to_which(self):
        """Dated 07-23, posted 07-20: it moves back to the day it posted."""
        spans = for_proposal(_proposal([_purchase(date(2026, 7, 23))]))

        assert [(span.text, span.ink) for span in spans] == [
            ("Match", Ink.VERB),
            ("Groceries: Food Lion 10", Ink.STRONG),
            ("moving its purchase date from", Ink.MUTED),
            ("2026-07-23 to 2026-07-20", Ink.STRONG),
        ]

    def test_it_names_the_day_the_bank_STATED_where_it_states_one(self):
        """The swipe day 07-18, not the 07-20 it cleared: what the door writes."""
        said = _said(_proposal(
            [_purchase(date(2026, 7, 23))],
            line=_line(transaction_on=date(2026, 7, 18)),
        ))

        assert said.endswith("from 2026-07-23 to 2026-07-18")

    @pytest.mark.parametrize(
        "purchased_on", [date(2026, 7, 20), date(2026, 7, 17)],
        ids=["the-day-it-posted", "before-it-posted"],
    )
    def test_it_says_nothing_where_the_bank_contradicts_nothing(
        self, purchased_on,
    ):
        """The control: a date on or before the posting day stands."""
        said = _said(_proposal([_purchase(purchased_on)]))

        assert said == "Match Groceries: Food Lion 10"

    def test_it_says_where_the_new_day_leaves_the_envelopes_paycheck(self):
        """Budgeted 07-16 to 07-29 and moved to 07-15, one day before it opens."""
        said = _said(_proposal(
            [_purchase(date(2026, 7, 17))], line=_line(date(2026, 7, 15)),
        ))

        assert said.endswith(
            "from 2026-07-17 to 2026-07-15 (outside its envelope's paycheck)"
        )

    def test_the_first_day_of_that_paycheck_is_still_in_it(self):
        """The boundary: 07-16 opens the paycheck, so nothing is said of it."""
        said = _said(_proposal(
            [_purchase(date(2026, 7, 17))], line=_line(date(2026, 7, 16)),
        ))

        assert said.endswith("from 2026-07-17 to 2026-07-16")

    def test_a_row_whose_paycheck_nothing_names_claims_nothing_about_it(self):
        """Unreachable through the offer set, and stated rather than raised."""
        said = _said(_proposal([_purchase(date(2026, 7, 23), period=None)]))

        assert said.endswith("from 2026-07-23 to 2026-07-20")

    def test_a_GROUP_says_how_many_move_and_from_which_days(self):
        """Three purchases, -10.00 and -8.00 and -7.00 for the -25.00 line.

        One was made the day before it posted and stays; the others go to the
        day it posted.
        """
        said = _said(_proposal([
            _purchase(date(2026, 7, 24), row_id=10, amount="-10.00"),
            _purchase(date(2026, 7, 19), row_id=11, amount="-8.00"),
            _purchase(date(2026, 7, 22), row_id=12, amount="-7.00"),
        ]))

        assert said.endswith(
            "moving 2 purchase date(s) from 2026-07-22 and 2026-07-24 "
            "to 2026-07-20"
        )

    def test_a_group_counts_the_ones_that_leave_their_paycheck(self):
        """Posted 07-15: both move there, and only one is budgeted from 07-16."""
        earlier = DerivedPeriod(
            period_id=8, period_index=7,
            start_date=date(2026, 7, 2), end_date=date(2026, 7, 15),
            end_is_projected=False,
        )

        said = _said(_proposal(
            [
                _purchase(date(2026, 7, 17), row_id=10, amount="-15.00"),
                _purchase(
                    date(2026, 7, 17), row_id=11, amount="-10.00",
                    period=earlier,
                ),
            ],
            line=_line(date(2026, 7, 15)),
        ))

        assert said.endswith(
            "moving 2 purchase date(s) from 2026-07-17 to 2026-07-15 "
            "(outside its envelope's paycheck for 1 of them)"
        )

    def test_a_near_miss_says_BOTH_things_it_changes(self):
        """The amount, off by -$0.05, and the date."""
        spans = for_proposal(_proposal(
            [_purchase(date(2026, 7, 23), amount="-24.95")],
        ))

        assert [span.money for span in spans if span.money is not None] == [
            Decimal("-0.05"),
        ]
        assert spans[-1].text == "2026-07-23 to 2026-07-20"


class TestEachRowSaysItWhetherTickedOrNot:
    """The MATCH pane, whose rows the owner can tick by hand."""

    def test_the_row_says_from_which_day_to_which(self):
        """In the pane's own register, beside ``purchased 07/23``."""
        days = row_days(_purchase(date(2026, 7, 23)), _line())

        assert days.moves == (
            "a match moves its purchase date from 07/23 to 07/20"
        )

    def test_it_says_where_the_new_day_leaves_the_envelopes_paycheck(self):
        """Budgeted 07-16 to 07-29 and moved to 07-15."""
        days = row_days(
            _purchase(date(2026, 7, 17)), _line(date(2026, 7, 15)),
        )

        assert days.moves == (
            "a match moves its purchase date from 07/17 to 07/15, "
            "outside its envelope's paycheck"
        )

    def test_a_move_into_ANOTHER_YEAR_carries_both_years(self):
        """A hand-ticked row can be any age, so 12/30 alone could be any year."""
        days = row_days(
            _purchase(date(2027, 1, 2), period=None), _line(date(2026, 12, 30)),
        )

        assert days.moves == (
            "a match moves its purchase date from 01/02/27 to 12/30/26"
        )

    def test_a_purchase_the_bank_does_not_contradict_says_nothing(self):
        """The control: made the day before it posted."""
        assert row_days(_purchase(date(2026, 7, 19)), _line()).moves is None

    def test_a_row_with_no_purchase_date_says_nothing(self):
        """A bill budgeted in a paycheck the bank's day comes before."""
        bill = CandidateRow(
            version_id=1, kind=RowKind.TRANSACTION, row_id=10,
            name="Electricity", cash_amount=Decimal("-25.00"),
            settled_on=None, is_settled=False,
            period=_PERIOD,
        )

        assert row_days(bill, _line(date(2026, 7, 10))).moves is None

    def test_a_line_the_bank_dates_impossibly_promises_no_move(self):
        """Made 07-21 and posted 07-20: the door refuses the match whole.

        So a sentence promising a move would be false.  The refusal is graded
        in :class:`TestThePageAndTheDoorAgree`.
        """
        days = row_days(
            _purchase(date(2026, 7, 23)),
            _line(transaction_on=date(2026, 7, 21)),
        )

        assert days.moves is None


class TestNoBulkControlMovesADateUnannounced:
    """Ruling **R-FZ(c)**'s classes, asked about the purchase's own date."""

    @pytest.mark.parametrize(
        "purchased_on, amount, expected",
        [
            (date(2026, 7, 19), "-25.00", "settle"),
            (date(2026, 7, 23), "-25.00", "redate"),
            (date(2026, 7, 19), "-24.95", "reprice"),
            (date(2026, 7, 23), "-24.95", "reprice_redate"),
        ],
        ids=["neither", "the-date", "the-amount", "both"],
    )
    def test_the_two_effects_make_four_classes(
        self, purchased_on, amount, expected,
    ):
        """One purchase, unsettled, over the two facts that decide its class."""
        proposal = _proposal([_purchase(purchased_on, amount=amount)])

        assert proposal.review_class == expected

    def test_a_purchase_the_panel_had_SETTLED_is_not_swept_as_a_day_move(self):
        """Its posting day moves too, which was all its old class said.

        Settled 07-25 against a line posted 07-20, a gap of 5 days, which
        ``"correct"`` captions *move a day onto the bank's*.
        """
        settled = CandidateRow(
            version_id=1, kind=RowKind.PURCHASE, row_id=10, name="Food Lion",
            cash_amount=Decimal("-25.00"), settled_on=date(2026, 7, 25),
            is_settled=True, parent_id=900,
            purchased_on=date(2026, 7, 23), period=_PERIOD,
        )

        assert _proposal([settled], day_gap=5).review_class == "redate"

    def test_every_class_that_moves_a_date_SAYS_so(self):
        """A class with no caption has no control, and these two have both."""
        labels = dict(SWEEP_LABELS)

        assert labels["redate"] == (
            "that change the date you recorded for a purchase"
        )
        assert labels["reprice_redate"] == (
            "that change an amount and the date you recorded for a purchase"
        )


class TestThePageAndTheDoorAgree:
    """What the page says will happen, against what accepting then writes."""

    @staticmethod
    def _staged(seed_user, db, transaction_on=None, days_late=3):
        """Stage a `$25.00` purchase dated *days_late* after its line posted.

        Returns:
            ``(purchase, line)``.
        """
        bank_day = seed_user["bootstrap_period"].start_date + timedelta(days=6)
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=days_late),
        )
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-25.00",
            posted_on=bank_day,
            transaction_on=(
                None if transaction_on is None
                else bank_day + timedelta(days=transaction_on)
            ),
        )
        db.session.commit()
        return purchase, line

    @staticmethod
    def _accept(seed_user, rows, line):
        """Accept a match of *line* to *rows* through the real door."""
        return statement_match.accept_match(
            MatchSubmission(
                lines=frozenset({statement_match.as_reviewed_line(line)}),
                rows=frozenset(
                    statement_match.as_reviewed(row) for row in rows
                ),
            ),
            a_scope(seed_user),
        )

    @pytest.mark.parametrize(
        "transaction_on", [None, -2], ids=["posted-only", "swipe-stated"],
    )
    def test_the_card_the_row_and_the_write_name_one_day(
        self, app, db, seed_user, transaction_on,
    ):
        """Through the page's producer, then through the accept door."""
        purchase, line = self._staged(seed_user, db, transaction_on)
        typed = event(purchase.ref).happened_on
        page = _page(seed_user, Tab.TO_EXPLAIN)
        [card] = [
            card for card in _cards(page) if card.line.line_id == line.id
        ]
        [row] = card.panel.proposal.rows
        in_the_pane = row_days(row, card.line).moves

        accepted = self._accept(seed_user, [row], card.line)

        assert accepted.redated_count == 1
        written = event(purchase.ref).happened_on
        assert written == line.posted_on + timedelta(days=transaction_on or 0)
        assert card.sentence[-1].text == f"{typed} to {written}"
        assert in_the_pane == (
            f"a match moves its purchase date from {typed:%m/%d} "
            f"to {written:%m/%d}"
        )

    def test_a_line_the_bank_dates_impossibly_is_refused_whole(
        self, app, db, seed_user,
    ):
        """Made a day after it posted: the pane promises no move, and none lands."""
        purchase, line = self._staged(seed_user, db, transaction_on=1)
        typed = event(purchase.ref).happened_on
        review = statement_match.review_set(a_scope(seed_user))
        [row] = review.held_rows.offered_to(
            review.card_subject(line.id).line,
        )

        with pytest.raises(ValidationError):
            self._accept(
                seed_user, [row], review.card_subject(line.id).line,
            )
        db.session.rollback()

        assert event(purchase.ref).happened_on == typed

    def test_the_inbox_offers_it_under_its_own_control(
        self, app, db, seed_user,
    ):
        """One line, one bulk control, and its caption names the date."""
        self._staged(seed_user, db)

        page = _page(seed_user, Tab.TO_EXPLAIN)

        assert [(s.css_class, s.count, s.label) for s in page.sweeps] == [
            ("redate", 1, "that change the date you recorded for a purchase"),
        ]

    def test_undoing_the_match_leaves_the_date_where_it_moved_to(
        self, app, db, seed_user,
    ):
        """Why the page says it first: the undo does not put it back."""
        purchase, line = self._staged(seed_user, db)
        [proposal] = statement_match.review_set(a_scope(seed_user)).proposals
        accepted = self._accept(seed_user, proposal.rows, proposal.lines[0])
        db.session.commit()

        statement_match.release_match(
            accepted.match_id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        assert event(purchase.ref).happened_on == line.posted_on
