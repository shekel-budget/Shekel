"""A pass carries the skip verb (plan step bank_import:X-gj-4b, ruling bank_import:R-JG), and a
rule-consented pass may not skip.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.statement_line_skip import StatementLineSkip
from app.services.statement_match import Consent, ReviewedBatch, SkipRequest

from tests._filed_lines import an_envelope, an_unexplained_outflow

from ._helpers import _batch


class TestAPassCarriesTheSKIPVerb:
    """Plan step ``bank_import:X-gj-4b``, ruling **bank_import:R-JG**.

    The fourth act class a reviewed pass can hold, and the only one that
    writes no money at all.  What these cases hold is that the outcome tells
    the truth about it: an act that moved nothing is still an act, and a repeat
    changed nothing and says so.
    """

    def test_it_records_the_decision_and_counts_it(self, seed_user):
        """The ordinary press."""
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Kroger", amount="-41.18",
        )
        db.session.commit()

        outcome = _batch(seed_user, skips=(SkipRequest(line_id=line.id),))

        assert outcome.skipped_count == 1
        assert outcome.refused_count == 0
        assert db.session.query(StatementLineSkip).count() == 1

    def test_it_moves_no_money_and_keeps_the_banks_figure(self, seed_user):
        """One act, named by its line with the bank's own `-$41.18`, and no money counted."""
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Kroger", amount="-41.18",
        )
        db.session.commit()

        outcome = _batch(seed_user, skips=(SkipRequest(line_id=line.id),))

        (item,) = outcome.applied
        assert (item.line_ids, item.amount) == ((line.id,), Decimal("-41.18"))
        assert outcome.settled_count == 0
        assert outcome.recorded_count == 0
        assert outcome.deposited_count == 0
        assert outcome.residual_total == Decimal("0.00")

    def test_a_repeat_is_applied_reports_itself_and_counts_nothing(self, seed_user):
        """``was_already_skipped`` is a fact about a PRESS, not about a row.

        A second press states the same decision, so it is an outcome rather
        than a refusal -- and it wrote nothing, so counting it would claim a
        record changed when none did.
        """
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Kroger", amount="-41.18",
        )
        db.session.commit()
        _batch(seed_user, skips=(SkipRequest(line_id=line.id),))

        again = _batch(seed_user, skips=(SkipRequest(line_id=line.id),))

        assert again.refused_count == 0
        assert again.applied_count == 1
        assert again.skipped_count == 0
        assert again.already_skipped_count == 1
        assert db.session.query(StatementLineSkip).count() == 1

    def test_a_line_the_door_refuses_is_one_refusal_and_the_rest_land(self, seed_user):
        """The savepoint policy, on the fourth act class.

        A card payment (**R-JI**) and an ordinary line in one press: the first
        is refused in the door's own words, the second still lands.
        """
        an_envelope(seed_user)
        barred = an_unexplained_outflow(
            seed_user, merchant="Capital One Credit Card", amount="-793.23",
            source_category="Financial Services/Credit Card Payment",
        )
        ordinary = an_unexplained_outflow(
            seed_user, merchant="Kroger", amount="-41.18",
        )
        db.session.commit()

        outcome = _batch(seed_user, skips=(
            SkipRequest(line_id=barred.id),
            SkipRequest(line_id=ordinary.id),
        ))

        assert outcome.skipped_count == 1
        assert outcome.refused_count == 1
        assert "another account you hold" in outcome.refused[0].reason
        assert db.session.query(StatementLineSkip).count() == 1


class TestARuleConsentedPassMayNotSkip:
    """Plan step ``bank_import:X-gj-4b``, and the refusal is the STORE's.

    Ruling **R-GH** would permit it on its own terms -- a skip creates a
    decision and modifies no row the owner made by hand.  What refuses it is
    that ``budget.statement_line_skips`` carries no ``filed_at_import``
    column, so nothing could record that an import performed the act.
    """

    @pytest.mark.usefixtures("seed_user")
    def test_it_is_refused_at_the_value(self):
        """A programming error, so a ``ValueError`` and not a refusal
        sentence: no wire value reaches the consent field."""
        with pytest.raises(ValueError) as caught:
            ReviewedBatch(
                transfers=(),
                consent=Consent.STANDING,
                matches=(), creations=(), incomes=(),
                skips=(SkipRequest(line_id=1),),
            )

        assert "filed_at_import" in str(caught.value)

    @pytest.mark.usefixtures("seed_user")
    def test_a_ticked_pass_carrying_the_same_skip_is_legal(self):
        """FIRING CONTROL: the refusal is keyed on the CONSENT and not on the
        act class, so the identical batch under a tick constructs."""
        batch = ReviewedBatch(
            transfers=(),
            consent=Consent.TICKED,
            matches=(), creations=(), incomes=(),
            skips=(SkipRequest(line_id=1),),
        )

        assert batch.item_count == 1
