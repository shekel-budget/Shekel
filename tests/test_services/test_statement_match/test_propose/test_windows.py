"""When the app believes a row's money moved: a purchase is never offered before the day it was
made, a bill is bounded by its pay period, and a reconciled row is paired by its window.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.services.statement_match import DAY_WINDOW
from app.services.statement_match._subjects import CandidateRow, RowKind

from ._helpers import _offers, _period, _line, _bill


class TestAPurchaseIsNotOfferedBeforeItWasMade:
    """A purchase cannot reach the bank before the day it was bought.

    ``entry_service.update_entry`` refuses that write outright
    (``_reject_settled_before_purchase``), so a proposer blind to
    ``purchased_on`` renders an Accept button that can never succeed --
    measured at 23 such (line, undated purchase) pairs on the developer's own
    clone.  Found by adversarial security review 2026-08-17.

    **Plan step X-f6a-3a made the floor SATISFIABLE rather than merely
    refusing** (ruling **R-FW**): a match may move the purchase day onto the
    bank's own, so the pairing is offered and the correction is what the
    reviewer accepts.  The floor still refuses the pairing no write could
    legalise -- a line whose own stated transaction day is AFTER the day it
    posted, which 2 of 361 lines in the developer's OFX are.

    **Why the change is not a weakening.**  It is what stops the review screen
    presenting 14 lines worth `$1,028.66` as unexplained when the app already
    holds every one of them at the same amount and the same merchant, which is
    an invitation to record them a second time.
    """

    @staticmethod
    def _purchase(row_id, amount, purchased_on, settled_on=None):
        """Return one purchase candidate with a purchase day."""
        return CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=row_id, label="Kroger",
            cash_amount=Decimal(amount), settled_on=settled_on,
            is_settled=settled_on is not None, states_own_figure=True,
            parent_id=900, purchased_on=purchased_on,
        )

    def test_a_line_before_the_purchase_day_is_OFFERED_and_corrects_it(self):
        """The app's day is refuted by the owner's own assertion, so it moves.

        Ruling **R-FW**.  Accepting says *this line IS this purchase*, which
        says the purchase was made on or before the day the line posted -- so
        a recorded day after it is wrong, and the match corrects it rather than
        the screen leaving the line looking unexplained.
        """
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 1))],
            [self._purchase(10, "-25.00", date(2026, 5, 8))],
        )

        assert len(proposals) == 1
        assert proposals[0].made_on == date(2026, 5, 1)
        assert [row.row_id for row in proposals[0].redated_purchases] == [10]

    def test_it_corrects_to_the_day_the_bank_STATED(self):
        """Not to the day it cleared -- the two are different facts.

        Where the source states a transaction day, that is the day the purchase
        was MADE; the posted day is when the money left.  Recording the second
        as the first would date every card purchase to its clearing day.
        """
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 1),
                   transaction_on=date(2026, 4, 29))],
            [self._purchase(10, "-25.00", date(2026, 5, 8))],
        )

        assert proposals[0].made_on == date(2026, 4, 29)

    def test_a_line_no_write_could_legalise_is_still_refused(self):
        """The floor survives for the pairing the correction cannot fix.

        A source whose stated transaction day is AFTER its posting day exists
        -- 2 of 361 lines in the developer's own OFX -- and there is no day a
        match could write that satisfies ``settled_on >= purchased_on``.  So
        the proposer declines rather than rendering an Accept that raises.
        """
        assert _offers(
            [_line(1, "-25.00", date(2026, 5, 1),
                   transaction_on=date(2026, 5, 2))],
            [self._purchase(10, "-25.00", date(2026, 5, 8))],
        ) == []

    def test_a_purchase_the_bank_does_not_contradict_is_left_alone(self):
        """The bank corrects what it refutes, and nothing else.

        Measured on the developer's own statement: taking the bank's day
        unconditionally moves 27 of 44 matched purchases, 18 of them onto a
        CLEARING day because the source states no transaction day at all.
        Correcting only the contradicted ones moves 3.
        """
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 8),
                   transaction_on=date(2026, 5, 7))],
            [self._purchase(10, "-25.00", date(2026, 5, 1))],
        )

        assert len(proposals) == 1
        assert proposals[0].redated_purchases == ()

    def test_a_line_ON_the_purchase_day_is_offered(self):
        """The control: the floor is inclusive, as the door's own check is."""
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 8))],
            [self._purchase(10, "-25.00", date(2026, 5, 8))],
        )

        assert len(proposals) == 1

    def test_a_TRANSACTION_has_no_such_floor(self):
        """Only a purchase carries one; a bill may settle before its period.

        Recording money that moved before you started budgeting is a real
        thing to do, which ``status_seam.settle_day_for_status`` says in as
        many words -- so the floor must not leak onto the other kind.
        """
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 1))],
            [CandidateRow(
                version_id=1,
                kind=RowKind.TRANSACTION, row_id=10, label="Bill",
                cash_amount=Decimal("-25.00"), settled_on=None,
                is_settled=False, states_own_figure=True,
                period=_period(date(2026, 5, 8), date(2026, 5, 8)),
            )],
        )

        assert len(proposals) == 1


class TestAnUndatedPurchaseIsBoundedByTheDayItWasMADE:
    """:data:`DAY_WINDOW` reaches a purchase through its OTHER clock.

    **Ruling R-FW removed the only bound an undated purchase had.**  Until
    X-f6a-3a a line posted before the purchase was made could never be
    accepted, so the proposer declined it; R-FW makes that pairing legal by
    CORRECTING the purchase day, and ``_day_distance`` answers ``None`` for a
    row with no ``settled_on`` -- so nothing bounded the pairing at all.
    Measured on the developer's own statement, the three worst then re-dated a
    purchase by 39, 40 and 59 days on an exact-amount coincidence, rewriting
    the one piece of evidence that would have exposed the mis-pairing.

    A purchase always carries ``purchased_on``, so "undated" is true of its
    CASH clock and false of the purchase.  Found by two independent adversarial
    reviews 2026-08-18.
    """

    @staticmethod
    def _undated_purchase(made_on):
        """Return an undated purchase made on *made_on*."""
        return CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=10, label="Kroger",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
            parent_id=900, purchased_on=made_on,
        )

    def test_a_line_two_months_from_the_purchase_is_not_offered(self):
        """The measured defect, as a control: a May line, a July purchase."""
        line = _line(1, "-25.00", date(2026, 6, 1),
                     transaction_on=date(2026, 5, 30))

        assert _offers([line], [self._undated_purchase(date(2026, 7, 27))]) == []

    def test_a_line_inside_the_window_still_is(self):
        """The 14 pairings the step exists for are 1 to 5 days out."""
        line = _line(1, "-25.00", date(2026, 4, 24),
                     transaction_on=date(2026, 4, 23))

        proposals = _offers(
            [line], [self._undated_purchase(date(2026, 4, 29))],
        )

        assert len(proposals) == 1
        assert proposals[0].made_on == date(2026, 4, 23)


class TestAnUnsettledBillIsBoundedByItsPayPeriod:
    """Finding **N-312**, and the bound the developer ruled for it 2026-08-19.

    A row the app has never marked as paid carries no observation of when its
    money moved, and until plan step ``bank_import:X-f6a-3c`` that was read as
    *no bound at all*: any bank line sharing its amount could claim it, from
    any date whatever.

    **Measured on the developer's own production clone.**  The account holds
    610 unsettled transactions, 600 of them projections budgeted past the
    statement's last day, and up to 92 of them share one amount -- 24 identical
    `$1,910.95` mortgage transfers spanning 2026-08-27 to 2028-07-27, chosen
    between by ROW ID rather than by date.  It never fired on the first import
    only because a settled row won every amount race; remove the settled
    partner from an amount group and **44 of the statement's own lines** pair
    with a projection budgeted 48 to 148 days later, the worst a 2026-04-01
    line taking a mortgage transfer budgeted 2026-08-27.  That is the second
    import's ordinary state, and settling next month's projection against this
    month's line files real money under the wrong paycheck.

    **The bound is the row's own PAY PERIOD**, widened by :data:`DAY_WINDOW` at
    each end, and not the statement's covered span: the span is a property of
    how much history the owner happened to export, and on this data it would
    still admit a 2026-04-17 line claiming a row budgeted 2026-08-13, 118 days
    out.  Under the pay-period rule all 44 are refused, the 124 proposals the
    screen offers are unchanged, and the 4 pairings that remain reachable
    through the unsettled arm are purchases 1 to 3 days before their line.
    """

    def test_a_TRANSACTION_is_bounded_by_its_PAY_PERIOD(self):
        """**This assertion is INVERTED from what it said before X-f6a-3c**,
        on the developer's ruling of 2026-08-19, because the behaviour it
        pinned is finding **N-312**.

        It used to assert that a bill has no distance bound at all, on the
        reasoning that ``expected_on`` is a pay-period start rather than an
        observation, so bounding a bill would refuse the arm that settles a row
        nobody has marked as having happened.  Re-measured on the developer's
        own clone at X-f6a-3c: **every one of the 51 rows that arm settles is a
        PURCHASE**, already bounded by the day it was made, and 0 proposals
        name an unsettled transaction on either the first pass or the second --
        while removing the settled partner from an amount group makes **44 of
        the statement's own lines** pair with a projection budgeted 48 to 148
        days later.  The bound is the row's own PAY PERIOD, which is the whole
        of what the app asserts about when that money moves.

        BOTH directions, because the two halves are different code and only
        one of them is the shape the 44 measured pairings are.  **The lower
        half is theirs**: those lines post BEFORE the paycheck the row is
        budgeted in, because 600 of the account's unsettled rows are
        projections dated past the statement's last day.  A mutation dropping
        the lower bound alone left this file green until adversarial financial
        review 2026-08-19 built the case.
        """
        # The 44's own shape: an April line against an August paycheck.
        assert _offers(
            [_line(1, "-25.00", date(2026, 4, 1))],
            [_bill(10, "-25.00",
                   period=(date(2026, 8, 27), date(2026, 9, 9)))],
        ) == []
        # And the mirror: an August line against a January paycheck.
        assert _offers(
            [_line(1, "-25.00", date(2026, 8, 1))],
            [_bill(10, "-25.00",
                   period=(date(2026, 1, 1), date(2026, 1, 14)))],
        ) == []

    def test_a_line_inside_that_period_settles_the_bill(self):
        """The control the bound has to survive: inside the paycheck, offered.

        A statement is evidence that money moved, so a line landing inside the
        paycheck a bill is budgeted in settles it -- which is the whole point
        of admitting unsettled rows as candidates at all.  Same bill and same
        amount as the refusal above; only the pay period moves.
        """
        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 8))], [_bill(10, "-25.00")],
        )

        assert len(proposals) == 1
        assert proposals[0].day_gap is None, (
            "the app recorded no day, so the distance is UNKNOWN rather "
            "than zero"
        )

    def test_the_line_takes_the_NEAREST_legal_bill_not_the_lowest_id(self):
        """A monthly commitment has an instance in every paycheck.

        The bound widened by :data:`DAY_WINDOW` legitimately admits two
        ADJACENT instances for one line, so bounding without ordering leaves
        the choice to ``row_id`` -- which is the second half of the same
        defect and files the money under the wrong paycheck.

        **Measured on a simulated NEXT statement** built from the developer's
        own recurring amounts against their real unsettled rows: taking the
        lowest id lands **5 of 17** proposals on a paycheck that does not
        cover the line's own day, including a `$2,562.67` deposit and a
        `-$500.00` Groceries envelope both settled against 2026-08-27..09-09
        instead of 2026-09-10..09-23.  Taking the nearest window lands 0 of 17
        outside.

        The earlier instance here has the LOWER id, so a first-legal-by-id
        pass takes it.
        """
        line = _line(1, "-500.00", date(2026, 9, 16))
        earlier = _bill(10, "-500.00",
                        period=(date(2026, 8, 27), date(2026, 9, 9)))
        later = _bill(11, "-500.00",
                      period=(date(2026, 9, 10), date(2026, 9, 23)))

        proposals = _offers([line], [earlier, later])

        assert len(proposals) == 1
        assert proposals[0].rows[0].row_id == later.row_id, (
            "both are legal through the 14-day slack; the one whose own "
            "paycheck covers the bank's day is the one the money belongs to"
        )

    def test_it_maximises_PAIRS_before_it_minimises_distance(self):
        """A proposal the owner never sees cannot be reviewed.

        The unsettled arm was a greedy loop -- first by ``row_id``, then
        briefly nearest-first -- and a greedy pass takes the best partner for
        the line in front of it and can strand a later line whose only legal
        partner it just took.  Here row 2 is nearer to line 1 and is line 2's
        ONLY legal partner, so a greedy nearest-first pass offers one proposal
        where the table offers two.  It is the rule
        :func:`~._propose._least_cost_pairing` states in bold for the dated
        arm, now shared with this one.  Found by adversarial design review
        2026-08-19.
        """
        made_early = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=1, label="Kroger",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
            parent_id=900, purchased_on=date(2026, 4, 21),
        )
        made_late = CandidateRow(
            version_id=1,
            kind=RowKind.PURCHASE, row_id=2, label="Kroger",
            cash_amount=Decimal("-25.00"), settled_on=None, is_settled=False,
            states_own_figure=True,
            parent_id=900, purchased_on=date(2026, 5, 7),
        )

        proposals = _offers(
            [_line(1, "-25.00", date(2026, 5, 1)),
             _line(2, "-25.00", date(2026, 5, 21))],
            [made_early, made_late],
        )

        assert {p.lines[0].line_id: p.rows[0].row_id for p in proposals} == {
            1: 1, 2: 2,
        }

    def test_the_nearest_rule_does_not_reach_past_the_bound(self):
        """The control: nearest is a preference among LEGAL rows, not a bound.

        The nearer row here is outside the window entirely, so the further
        LEGAL one is still what is offered -- a distance rule that quietly
        admitted an illegal row would undo R-FY.
        """
        line = _line(1, "-500.00", date(2026, 9, 16))
        legal = _bill(10, "-500.00",
                      period=(date(2026, 9, 10), date(2026, 9, 23)))
        nearer_but_illegal = _bill(11, "-500.00",
                                   period=(date(2027, 1, 1), date(2027, 1, 14)))

        proposals = _offers([line], [nearer_but_illegal, legal])

        assert len(proposals) == 1
        assert proposals[0].rows[0].row_id == legal.row_id

    def test_the_bound_runs_to_the_period_END_and_not_its_START(self):
        """The firing control for ``expected_through``.

        A bill budgeted 2026-05-01..2026-05-14 and paid on 2026-05-24 is ten
        days past the paycheck it was budgeted in -- an ordinary late payment,
        and inside :data:`DAY_WINDOW` of the period's END.  Measured against
        its START it is 23 days out and would be refused, so a rule reading
        ``expected_on`` as a point rather than as the opening of a span throws
        this pairing away.  Every one of the developer's 62 pay periods is 14
        days long, so the two readings differ by a fortnight on every bill.
        """
        assert len(_offers(
            [_line(1, "-25.00", date(2026, 5, 24))], [_bill(10, "-25.00")],
        )) == 1
        # ...and it does END.  One day past the slack is refused, so the
        # widened span is a bound rather than a licence.
        assert _offers(
            [_line(1, "-25.00", date(2026, 5, 29))], [_bill(10, "-25.00")],
        ) == []


def _ticked(row_id, amount, made_on, asserted_for, label=None):
    """Return one PURCHASE ticked on the reconcile panel.

    The shape the whole class below is about: ``settled_on`` is the day the
    OWNER asserted a balance for, not a day any statement showed, so the row's
    window spans from the day it was made to that assertion.  Every such row on
    an account shares one ``settled_on`` -- all 61 of the developer's carry
    ``2026-08-18`` -- which is precisely what made the ordering defect below
    invisible to a suite that built one row at a time.
    """
    return CandidateRow(
        version_id=1,
        kind=RowKind.PURCHASE, row_id=row_id,
        label=label or f"Groceries: purchase {row_id}",
        cash_amount=Decimal(amount), settled_on=asserted_for, is_settled=True,
        states_own_figure=True,
        parent_id=900, purchased_on=made_on,
        settle_day_basis=SettledDayBasisEnum.ASSERTED,
    )


class TestReconciledRowsArePairedByTheirWINDOW:
    """Same amount, same assertion day, different purchase days.

    **The population this arc actually has.**  A reconcile tick stamps one day
    onto every row it settles, so an account's reconciled purchases are a block
    of rows sharing ``settled_on`` and differing only in the day they were
    made.  Nothing below can be graded by a case holding one such row, which is
    why the defect these tests pin shipped: the four accessor-level tests in
    ``test_candidates`` all passed against it.

    Found by three independent adversarial reviews, 2026-08-22.
    """

    _MADE = [date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1)]
    _ASSERTED = date(2026, 8, 18)

    def _pass(self, row_ids):
        """Return (line day, row purchase day) pairs for one proposing pass.

        *row_ids* is given explicitly because the defect was an ordering one:
        the rows were sorted on a key that had stopped describing where their
        windows sit, so the answer depended on insertion order alone.
        """
        rows = [
            _ticked(row_id, "-1910.95", made, self._ASSERTED)
            for row_id, made in zip(row_ids, self._MADE)
        ]
        lines = [
            _line(i, "-1910.95", made + timedelta(days=1))
            for i, made in enumerate(self._MADE, start=1)
        ]
        return [
            (p.lines[0].posted_on, p.rows[0].expected_on)
            for p in _offers(lines, rows)
        ]

    def test_every_line_is_paired_with_the_purchase_it_actually_was(self):
        """Three identical amounts months apart, each to its own month."""
        for posted_on, made_on in self._pass([10, 20, 30]):
            assert posted_on.month == made_on.month

    def test_the_answer_does_not_depend_on_the_rows_own_IDS(self):
        """The property the ordering defect broke.

        ``_least_cost_pairing`` requires its rows ASCENDING by the window they
        occupy.  While every settled row's window WAS its settle day, sorting
        on ``settled_on`` satisfied that by accident; once a ticked purchase's
        window opened at its purchase day, the key collapsed to ``row_id`` --
        the file order the whole assignment exists to eliminate.  Measured
        before the fix on five identical `$1,910.95` transfers: 3 of 5 lines
        paired, 1 of those to the right month, 2 left unexplained -- and an
        unexplained line is what the merchant policy offers to RECORD.
        """
        ascending = self._pass([10, 20, 30])
        descending = self._pass([30, 20, 10])

        assert ascending == descending
        assert len(ascending) == 3

    def test_a_ticked_purchase_pairs_BEYOND_the_window_from_its_settle_day(
        self,
    ):
        """The headline claim, asserted at the proposer rather than below it.

        137 days from the assertion day and one day from the purchase.  Under
        the old point rule this pass returned nothing at all, which is the
        state that sent the line to the record-a-purchase path.
        """
        row = _ticked(10, "-18.64", date(2026, 4, 1), self._ASSERTED)
        line = _line(1, "-18.64", date(2026, 4, 2))

        proposals = _offers([line], [row])

        assert len(proposals) == 1
        assert abs((self._ASSERTED - line.posted_on).days) > DAY_WINDOW

    def test_a_ticked_purchase_can_be_GROUPED_as_well_as_paired(self):
        """The group pass must honour the same window the pair pass does.

        ``_day_buckets`` filed every settled row under its settle day alone,
        so a ticked purchase's span was visible to ``_within_window`` and
        invisible to grouping -- the disagreement that function's own docstring
        calls "not a bound".  Two ticked purchases summing to one line prove
        both passes now read one window.
        """
        rows = [
            _ticked(10, "-18.64", date(2026, 4, 1), self._ASSERTED),
            _ticked(11, "-6.36", date(2026, 4, 2), self._ASSERTED),
        ]
        line = _line(1, "-25.00", date(2026, 4, 2))

        proposals = _offers([line], rows)

        assert len(proposals) == 1
        assert {r.row_id for r in proposals[0].rows} == {10, 11}
