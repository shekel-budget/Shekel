"""The four verbs, and the ONE sentence a Reconcile card carries.

Plan step ``bank_import:X-gj-1a``; rulings **bank_import:R-HP**, **R-HR**,
**R-HW** and **R-HX**.

**No database.**  Both modules under test are pure -- plain values in, frozen
values out -- so every case here builds its own inputs and the whole module
runs without a clone.  That is deliberate rather than convenient: a case that
staged a world to assert on a string would be grading the fixture as much as
the function, and this project pays about 0.076 s per item for a clone it does
not need.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

# Pylint: ``shekel-private-module-import`` -- a test of a service's
# INTERNALS reaches for them by name, which is the convention this
# package's own test modules already keep (``test_bars``,
# ``test_candidates``, ``test_residual``).  The alternative is widening
# the package's public surface for the tests alone, which is the
# "surface nobody asked for" its ``__init__`` refuses in as many words.
# pylint: disable=shekel-private-module-import
from app.services.pay_calendar import DerivedPeriod
from app.services.statement_match._cards import (
    LineCard,
    Section,
)
from app.services.statement_match._panel import (
    AddAct,
    AddTab,
    VerbPanel,
)
from app.services.statement_match._creations import (
    NewEnvelope,
    PurchaseDestination,
)
from app.services.statement_match._offers import BankLine, MatchProposal
from app.services.statement_match._subjects import CandidateRow, RowKind
from app.services.statement_match._placement import (
    Placement,
    PlacementKind,
)
from app.services.statement_match._sentence import (
    NAMED_ROW_LIMIT,
    Ink,
    Span,
    choose,
    for_placement,
    for_proposal,
    for_skip,
)
from app.services.statement_match._verbs import (
    MATCH_SHUT_NO_ROWS,
    SKIP_SHUT_PAYS_AN_ACCOUNT,
    TRANSFER_SHUT_NO_OTHER_END,
    Verb,
    VerbOffer,
    offers_for,
)

from ._builders import the_bank_day

#: The marks a span may not OPEN with, because the template joins spans with a
#: single space and these must hug the word before them.  An opening bracket is
#: absent on purpose: ``Lowe's (2026-08-13 - 2026-08-26)`` is correct.
_HUGGING_MARKS = ",:;."


def _a_row(name="Data Manager", amount="-100.00", row_id=1):
    """Return one candidate row for a proposal to name.

    Args:
        name: Its own name, which is all a screen calls a row on its own account.
        amount: Its signed cash effect.
        row_id: Its id.

    Returns:
        The :class:`~app.services.statement_match.CandidateRow`.
    """
    return CandidateRow(
        kind=RowKind.TRANSACTION, row_id=row_id, name=name,
        cash_amount=Decimal(amount), bank_day=the_bank_day(date(2026, 8, 21)),
        version_id=1,
    )


def _a_line(amount="-100.00"):
    """Return one bank line.

    Args:
        amount: Its signed figure.

    Returns:
        The :class:`~app.services.statement_match.BankLine`.
    """
    return BankLine(
        line_id=7, posted_on=date(2026, 8, 21), amount=Decimal(amount),
        description="POINT OF SALE DEBIT", merchant="Lowe's",
    )


def _a_destination(name="Lowe's", is_settled=False):
    """Return one budget line a purchase could be filed into.

    Args:
        name: The row's own name, which is what a rule matches on.
        is_settled: Whether it has already closed.

    Returns:
        The :class:`~app.services.statement_match.PurchaseDestination`.
    """
    return PurchaseDestination(
        transaction_id=11, name=name, category_id=3,
        # The whole paycheck, as ``destinations_for`` reads it off the owner's
        # calendar (pay-calendar plan step C4-a-4).
        period=DerivedPeriod(
            period_id=5, period_index=2,
            start_date=date(2026, 8, 13), end_date=date(2026, 8, 26),
            end_is_projected=False,
        ),
        is_settled=is_settled,
        # Every destination names its DEFINITION (plan step balance:X-bi-7d-2).
        template_id=9,
    )


class TestEveryLineIsOfferedAllFourVerbs:
    """Ruling **R-HW**: the panel teaches the vocabulary, so none is absent."""

    def test_all_four_appear_in_the_enum_s_own_order(self):
        """The tab order is the enum's, whatever this build can act on."""
        offers = offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            )
        assert tuple(offer.verb for offer in offers) == tuple(Verb)

    @pytest.mark.parametrize("stated", (None, TRANSFER_SHUT_NO_OTHER_END))
    def test_transfer_carries_exactly_the_refusal_the_caller_stated(
        self, stated,
    ):
        """TRANSFER is open unless the CALLER states a refusal (task#5274).

        *It asserted TRANSFER shut, with ``TRANSFER_WAITS``, while the verb had
        no door*; step#5047 gave it one, and which lines it is shut for is the
        caller's fact (:mod:`._card_offers`), as SKIP's and ADD's are below.
        """
        offers = {
            offer.verb: offer
            for offer in offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=stated,
                skip_waits=None,
            )
        }
        assert offers[Verb.TRANSFER].waiting_for == stated
        assert offers[Verb.TRANSFER].is_open is (stated is None)
        assert offers[Verb.SKIP].is_open, (
            "SKIP has a door since X-gj-4b and must not be shut by default"
        )

    def test_skip_carries_exactly_the_refusal_the_caller_stated(self):
        """Ruling **bank_import:R-JI**, and the same shape ADD is graded on.

        The refusal is the CALLER's fact, never inferred here: the one class
        of line it is set for is a merchant a source files as paying an
        account the owner holds, which no argument of this function could
        derive.
        """
        offers = {
            offer.verb: offer
            for offer in offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=SKIP_SHUT_PAYS_AN_ACCOUNT,
            )
        }
        assert not offers[Verb.SKIP].is_open
        assert offers[Verb.SKIP].waiting_for == SKIP_SHUT_PAYS_AN_ACCOUNT

    def test_add_carries_exactly_the_refusal_the_caller_stated(self):
        """The mechanism's own value is what says whether ADD is open."""
        barred = "You have said Capital One is never a purchase."
        shut = {
            offer.verb: offer
            for offer in offers_for(
                add_waits=barred, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            )
        }[Verb.ADD]
        assert shut.waiting_for == barred
        assert not shut.is_open

    def test_match_carries_exactly_the_refusal_the_caller_stated(self):
        """An account whose every row is explained has nothing left to pair.

        Which sentence a pass with no row states is the caller's fact since
        task#6256 (``_card_offers``), graded through a pass in
        ``test_cash_back_is_matched_to_a_redemption.py``.
        """
        offers = {
            offer.verb: offer
            for offer in offers_for(
                add_waits=None, match_waits=MATCH_SHUT_NO_ROWS,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            )
        }
        assert offers[Verb.MATCH].waiting_for == MATCH_SHUT_NO_ROWS

    def test_openness_and_its_reason_are_one_field(self):
        """A verb cannot be open and carry a refusal at the same time."""
        assert VerbOffer(verb=Verb.ADD, waiting_for=None).is_open
        assert not VerbOffer(verb=Verb.ADD, waiting_for="no").is_open


class TestTheSentenceOpensOnTheVerb:
    """Ruling **R-HR**: one sentence, and its first word is the decision."""

    def test_a_proposal_opens_on_match(self):
        """A tier's suggestion states the verb before anything else."""
        spans = for_proposal(MatchProposal(
            lines=(_a_line(),), rows=(_a_row(),), day_gap=0,
        ))
        assert spans[0].text == Verb.MATCH.word
        assert spans[0].ink is Ink.VERB

    def test_a_placed_line_opens_on_add(self):
        """A rule's destination is an ADD, stated as such."""
        spans = for_placement(Placement(
            merchant="Lowe's", kind=PlacementKind.RECORD_IN,
            destination=_a_destination(),
        ))
        assert spans[0].text == Verb.ADD.word

    def test_the_period_span_is_BRACKETED_and_carries_the_paycheck(self):
        """The whole span, asserted rather than left to the hugging-mark rule.

        This module composes the period text ITSELF rather than emitting
        :attr:`~app.services.statement_match.PurchaseDestination.label`, and
        that is a second spelling of one string -- deliberate, because the name
        must be emphasised and the period must not, and stated at the site.
        What made it a risk is that nothing asserted the RESULT: dropping the
        brackets left every case here green, because the hugging-mark contract
        only refuses a leading comma or full stop and ``2026`` is neither.
        Named by adversarial test-quality review 2026-08-31.

        Both ends and both brackets, because a span that lost one end would
        name a paycheck the owner does not have.
        """
        spans = for_placement(Placement(
            merchant="Lowe's", kind=PlacementKind.RECORD_IN,
            destination=_a_destination(),
        ))

        assert spans[-1].text == "(2026-08-13 - 2026-08-26)"
        assert spans[-1].ink is Ink.PLAIN

    def test_a_line_with_no_suggestion_opens_on_choose_in_the_accent(self):
        """Ruling **R-HX**: the app asks rather than proposing a guess."""
        spans = choose()
        assert spans[0].text == "Choose"
        assert spans[0].ink is Ink.CHOOSE
        assert not any(span.text == Verb.ADD.word for span in spans)

    def test_a_recorded_skip_opens_on_the_PAST_tense_verb(self):
        """Plan step ``bank_import:X-gj-4c-2``, ruling **R-JG**.

        The Skipped tab is the same card one tense over, so its first word is
        ``Skipped`` and not ``Skip`` -- a present-tense verb on a settled card
        describes work still to do, which is the whole reason
        :attr:`~app.services.statement_match._verbs.Verb.past` exists.

        **The whole sentence is asserted, not only the opener.**  This composer
        takes no argument, so every span of it is a decision made once at the
        site; a case that graded the first word alone would leave the rest
        ungraded forever -- which is what
        :meth:`TestTheSentenceOpensOnTheVerb
        .test_the_period_span_is_BRACKETED_and_carries_the_paycheck` was added
        to correct one composer over.
        """
        spans = for_skip()

        assert spans[0].text == Verb.SKIP.past == "Skipped"
        assert spans[0].ink is Ink.VERB
        assert [(span.text, span.ink) for span in spans] == [
            ("Skipped", Ink.VERB),
            ("as", Ink.PLAIN),
            ("explained by nothing", Ink.STRONG),
        ]
        assert all(span.money is None for span in spans)


class TestASpanCarriesWordsOrAFigureAndNeverBoth:
    """The invariant that lets a template ask one question per span."""

    def test_words_and_figure_are_exclusive_by_construction(self):
        """The two constructors are the only way one is made."""
        words = Span.words("off by", Ink.MUTED)
        figure = Span.figure(Decimal("0.05"), Ink.STRONG)
        assert words.money is None and words.text == "off by"
        assert figure.text is None and figure.money == Decimal("0.05")

    def test_money_is_never_formatted_into_the_sentence(self):
        """A service that formatted `$0.05` would be a second formatter."""
        spans = for_proposal(MatchProposal(
            lines=(_a_line("-100.05"),), rows=(_a_row(),), day_gap=0,
        ))
        assert any(span.money == Decimal("-0.05") for span in spans)
        assert not any("$" in (span.text or "") for span in spans)

    @pytest.mark.parametrize("spans", [
        choose(),
        for_proposal(MatchProposal(
            lines=(BankLine(
                line_id=7, posted_on=date(2026, 8, 21),
                amount=Decimal("-100.05"), description="D",
            ),),
            rows=(CandidateRow(
                kind=RowKind.TRANSACTION, row_id=1, name="Data Manager",
                cash_amount=Decimal("-100.00"),
                bank_day=the_bank_day(date(2026, 8, 21)),
                version_id=1,
            ),),
            day_gap=0,
        )),
        for_placement(Placement(
            merchant="Lowe's", kind=PlacementKind.RECORD_IN,
            # The SAME construction :func:`_a_destination` returns, called
            # rather than spelled a second time: this case's whole subject is
            # the leading character of a period span, and two spellings of one
            # value is how a case and its helper come to describe two rows.
            destination=_a_destination(),
        )),
        # The Skipped tab's sentence (plan step ``bank_import:X-gj-4c-2``).
        # It joins the sweep for the reason every other composer is here: this
        # contract is what lets the template join spans with one space, and a
        # composer outside the sweep is one nothing holds to it.
        for_skip(),
    ])
    def test_no_span_opens_with_a_mark_that_must_hug_the_word_before(
        self, spans,
    ):
        """The template joins with one space, so ``, 2026-08-13`` renders wrong.

        Measured on the developer's own data before this contract existed: the
        card read ``Add to Lowe's , 2026-08-13 - 2026-08-26``.
        """
        for span in spans:
            if span.text:
                assert span.text[0] not in _HUGGING_MARKS, span.text


class TestAGroupNamesItsRowsAndNeverHidesTheRest:
    """A cap that does not say it is a cap reads as the whole list."""

    def test_one_row_is_named_outright(self):
        """No count is printed where there is nothing to count."""
        spans = for_proposal(MatchProposal(
            lines=(_a_line(),), rows=(_a_row("Duke Energy"),), day_gap=0,
        ))
        assert any(span.text == "Duke Energy" for span in spans)
        assert not any("rows" in (span.text or "") for span in spans)

    def test_a_group_states_how_many_and_names_them(self):
        """Ruling **R-GD**'s group, as the reader needs to check it."""
        rows = tuple(
            _a_row(name=name, row_id=index)
            for index, name in enumerate(
                ("Data Manager", "Health Insurance Allowance"),
            )
        )
        spans = for_proposal(MatchProposal(
            lines=(_a_line("-200.00"),), rows=rows, day_gap=0,
        ))
        said = " ".join(span.text or "" for span in spans)
        assert "2 rows" in said
        assert "Data Manager + Health Insurance Allowance" in said

    def test_the_rows_it_could_not_name_are_COUNTED_and_not_dropped(self):
        """Past the limit the sentence says how many it did not name."""
        rows = tuple(
            _a_row(name=f"Row {index}", row_id=index)
            for index in range(NAMED_ROW_LIMIT + 2)
        )
        spans = for_proposal(MatchProposal(
            lines=(_a_line(),), rows=rows, day_gap=0,
        ))
        said = " ".join(span.text or "" for span in spans)
        assert f"{NAMED_ROW_LIMIT + 2} rows" in said
        assert "and 2 more" in said


class TestTheDifferenceIsNamedOnlyWhereMoneyMoves:
    """Ruling **R-GD(a)**: a near miss re-prices, and the card says so."""

    def test_a_balanced_proposal_states_no_difference(self):
        """Nothing is printed where there is nothing to accept."""
        spans = for_proposal(MatchProposal(
            lines=(_a_line("-100.00"),), rows=(_a_row("R", "-100.00"),),
            day_gap=0,
        ))
        assert all(span.money is None for span in spans)

    def test_a_repricing_proposal_names_what_it_would_change(self):
        """The figure the owner is accepting, as a figure and not a string."""
        spans = for_proposal(MatchProposal(
            lines=(_a_line("-100.05"),), rows=(_a_row("R", "-100.00"),),
            day_gap=0,
        ))
        figures = [span.money for span in spans if span.money is not None]
        assert figures == [Decimal("-0.05")]


class TestARuleThatNamesNoHomeGetsNoSentence:
    """Substituting a destination is how a suggestion becomes a guess."""

    def test_an_unresolved_placement_is_REFUSED_rather_than_guessed_at(self):
        """:mod:`._placement` reports every way a rule fails to reach a line."""
        with pytest.raises(ValueError) as refused:
            for_placement(Placement(
                merchant="Lowe's", kind=PlacementKind.UNRESOLVED,
                unresolved_reason="That template has no row in this period.",
            ))
        assert "no row in this period" in str(refused.value)

    def test_a_new_envelope_says_it_is_new_and_says_when_it_JOINS_one(self):
        """Finding **N-327**: the card says so BEFORE the press, not after."""
        placement = Placement(
            merchant="Lowe's", kind=PlacementKind.CREATE_NEW,
            new_envelope=NewEnvelope(name="Home Improvement", category_id=3),
            joins_new=True,
        )
        said = " ".join(span.text or "" for span in for_placement(placement))
        assert "a new envelope" in said
        assert "Home Improvement" in said
        assert "joining the one this pass creates" in said


class TestTheOKControlFollowsTheDOORAndNotTheSentence:
    """Ruling **R-HW**, and the defect it would otherwise ship."""

    def _card(self, suggested, offers):
        """Return a card carrying *suggested* and *offers* and nothing else.

        Args:
            suggested: The verb the sentence opens on, or ``None``.
            offers: The four verb offers.

        Returns:
            The :class:`~app.services.statement_match._cards.LineCard`.
        """
        return LineCard(
            line=_a_line(), section=Section.NOTHING, suggested=suggested,
            sentence=choose(), already_held=None, risk_class=None,
            panel=VerbPanel(
                offers=offers, notes=(), answer_door=None, add=None,
                proposal=None, transfer=None,
            ),
        )

    def test_a_card_suggesting_TRANSFER_offers_no_OK(self):
        """Its door is open, and it names an account nobody has picked.

        task#5274: one click consents only to what is pre-filled (ruling
        **R-HS**), and nothing justifies an account, so the card takes its OK
        in the pane where the owner picks one.  *It graded a Transfers card
        whose verb had no door*, which step#5047 ended: measured 2026-08-29,
        9 of the developer's 27 unexplained lines were parked card payments.
        """
        card = self._card(
            Verb.TRANSFER, offers_for(
                add_waits="barred", match_waits=None,
                transfer_waits=None,
                skip_waits=None,
            ),
        )
        assert card.panel.offer_for(Verb.TRANSFER).is_open
        assert not card.offers_ok
        assert card.takes_ok
        assert card.opens_on is Verb.TRANSFER

    def test_a_card_whose_verb_HAS_a_door_offers_it(self):
        """The ordinary case still works."""
        card = self._card(
            Verb.ADD, offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            ),
        )
        assert card.offers_ok

    def test_a_card_with_no_suggestion_offers_none(self):
        """*Choose* opens the panel; the two controls are exclusive."""
        card = self._card(
            None, offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            ),
        )
        assert not card.offers_ok

    def test_a_card_the_books_may_ALREADY_hold_offers_none(self):
        """Ruling#5151: one click would add what could be counted twice.

        It still TAKES an OK, from the panel, where the rows are listed, and it
        opens on the ADD pane that lists them.
        """
        card = replace(
            self._card(
                Verb.ADD, offers_for(
                    add_waits=None, match_waits=None,
                    transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                    skip_waits=None,
                ),
            ),
            already_held=object(),
        )

        assert not card.offers_ok
        assert card.takes_ok
        assert card.opens_on is Verb.ADD


class TestNoSweptCardCarriesASentenceOrMoneyAtRisk:
    """The developer's ruling of 2026-08-28, restated as a predicate.

    The retired queue's ``_sweeps_for`` kept it by giving sweeps to one
    evidence group only -- a coupling to a grouping ruling **R-HP** has since
    replaced.  Stated on the value, it survives the regrouping, and it
    outlived that producer: plan step ``bank_import:X-gi-3`` deleted it.
    """

    def _card(self, *, notes=(), already_held=None, risk="into_open"):
        """Return a card that would otherwise be sweepable.

        Args:
            notes: What the pass owes the reader about this line.
            already_held: The money-at-risk signal, or ``None``.
            risk: The raw sweep partition value.

        Returns:
            The :class:`~app.services.statement_match._cards.LineCard`.
        """
        return LineCard(
            line=_a_line(), section=Section.BY_RULE, suggested=Verb.ADD,
            sentence=choose(), already_held=already_held,
            risk_class=risk,
            panel=VerbPanel(
                offers=offers_for(
                add_waits=None, match_waits=None,
                transfer_waits=TRANSFER_SHUT_NO_OTHER_END,
                skip_waits=None,
            ),
                notes=notes, answer_door=None,
                add=AddTab(
                    act=AddAct.PURCHASE,
                    destinations=(_a_destination(),), placement=None,
                    # Required since plan step ``bank_import:X-gj-2b-3``: a
                    # defaulted direction silently means CHARGE, which is the
                    # sentence the field exists to stop printing over a refund.
                    records_a_refund=False,
                    income_category=None,
                ),
                proposal=None, transfer=None,
            ),
        )

    def test_a_clean_card_is_swept_by_its_own_risk_class(self):
        """Ruling **R-FZ(c)**: one control per class, never a tick-all."""
        assert self._card().sweep_class == "into_open"

    def test_a_card_carrying_a_WITHHELD_sentence_is_not_swept(self):
        """A bulk click may not reach a line the pass would not file."""
        card = self._card(notes=("A rule named a row this statement explains.",))
        assert card.sweep_class is None

    def test_a_card_whose_books_ALREADY_hold_income_is_not_swept(self):
        """The one money-at-risk signal this build has."""
        held = object()
        assert self._card(already_held=held).sweep_class is None

    def test_a_card_suggesting_TRANSFER_is_not_swept(self):
        """A sweep cannot pick the account a transfer names (task#5274).

        *It graded a door that did not exist*; the door exists now, and the
        sweep stays off it because no account is pre-picked.
        """
        card = LineCard(
            line=_a_line(), section=None, suggested=Verb.TRANSFER,
            sentence=choose(), already_held=None,
            risk_class="into_open",
            panel=VerbPanel(
                offers=offers_for(
                    add_waits="barred", match_waits=None,
                    transfer_waits=None,
                    skip_waits=None,
                ),
                notes=(), answer_door=None, add=None,
                proposal=None, transfer=None,
            ),
        )
        assert card.sweep_class is None
