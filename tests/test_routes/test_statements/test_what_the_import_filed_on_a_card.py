"""What the import says it filed on a card, apart from what the owner's rules filed.

step#1038, task#5697, rulings#5675 and #5726.  The import records a card's
cash back with no rule of the owner's (ruling#5675), so every surface that
receipts what an import filed with no press says the cash back apart: the
import's message gives it its own sentence and figure, the list of what was
filed is named for WHEN ("Filed at import"), not for who, and its footer
never tells the owner to change an answer the merchants page refuses for a
cash-back merchant.

The figures and the store are made up; the cash back name is the bank's own
word.
"""

import logging
from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.routes.accounts._statement_receipt import filing_sentence
from app.services.card_cash_back import place_redemption
from app.services.statement_match import file_new_swipes
from app.utils.log_events import EVT_STATEMENT_RULES_FILED
from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_import import _ofx_builder as ofx
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_scope,
    a_transaction,
    an_import,
)

from ._helpers import _flash_toasts, _upload

#: Capital One's name for cash back, off the real files.
_CASH_BACK = "CASH BACK"

#: The store a rule of the owner's files.
_STORE = "Corner Market"

#: Where the receipt sends the owner, the list's one name on both pages.
_WHERE = (
    "  The most recent are under 'Filed at import' below, each with an undo; "
    "every one of them is on the Filed at import tab of the Reconcile screen."
)


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00, with no rule at all.

    Pylint: ``unused-argument`` -- ``app`` is asked for so the card is made
    inside the suite's app, as every fixture beside it is.
    """
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-800.00"),
    )
    db.session.commit()
    return card


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _cash_back_file(seed_user):
    """Return a card OFX holding one $25.00 line of cash back.

    It covers the seeded paycheck's first six days and states the card owing
    $775.00 on the last: -800.00 + 25.00.
    """
    day = _day(seed_user)
    return ofx.build(
        [ofx.line(day, "25.00", _CASH_BACK)],
        start=seed_user["bootstrap_period"].start_date, end=day,
        balance="-775.00", as_of=f"{day:%Y%m%d}170000.000",
    )


class _FilingEvents(logging.Handler):
    """Collect the import route's statement_rules_filed events for one block."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.records = []
        self._logger = logging.getLogger("app.routes.accounts.statements")
        self._prior_level = self._logger.level

    def emit(self, record):
        if getattr(record, "event", None) == EVT_STATEMENT_RULES_FILED:
            self.records.append(record)

    def __enter__(self):
        self._logger.addHandler(self)
        self._logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self)
        self._logger.setLevel(self._prior_level)


def _filed(seed_user, card, *lines):
    """Stage *lines* under one import of *card* and run its filing, as the route does.

    Args:
        seed_user: The seeded user bundle.
        card: The card.
        lines: ``(merchant, amount)`` pairs, each posted on :func:`_day`.

    Returns:
        The :class:`~app.services.statement_match.RuleFiling`.
    """
    statement = an_import(
        seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )
    for merchant, amount in lines:
        a_bank_line(
            seed_user, statement, amount=amount, posted_on=_day(seed_user),
            description=merchant, merchant=merchant,
        )
    db.session.commit()
    filing = file_new_swipes(a_scope(seed_user, card), statement.id)
    db.session.commit()
    return filing


class TestTheImportMessage:
    """The flash an import leaves, and the event it logs."""

    def test_a_card_with_NO_RULE_is_never_told_its_rules_filed_anything(
        self, auth_client, db, seed_user, card,
    ):
        """The real upload: cash back gets its own sentence, and no rule is named.

        Before task#5697 this read "Your standing rules filed 1 as income,
        +25.00 in total" on a card holding no rule.  The event names the cash
        back apart from what was filed in all.
        """
        with _FilingEvents() as events:
            response = _upload(
                auth_client, card.id, _cash_back_file(seed_user),
                source="capital_one_card_ofx", filename="card.ofx",
            )

        assert response.status_code == 200
        (message,) = [
            said for _, said in _flash_toasts(response.get_data(as_text=True))
            if "cash back" in said
        ]
        assert (
            "  Recorded 1 line(s) of this card&#39;s cash back under its Cash "
            "back item, +25.00 in total." + _WHERE.replace("'", "&#39;")
        ) in message, message
        assert "standing rules" not in message.lower()
        (event,) = events.records
        assert (
            event.filed_count, event.filed_total,
            event.redeemed_count, event.redeemed_total,
        ) == (1, "25.00", 1, "25.00")

    def test_a_rule_filed_swipe_and_cash_back_are_two_sentences_each_its_figure(
        self, app, db, seed_user, card,
    ):
        """A $40.00 swipe the owner's rule files and $25.00 of cash back.

        Each sentence carries its own figure, read off the acts that landed:
        the rules' -40.00 and the cash back's +25.00, which net to the -15.00
        the pass filed in all (-40.00 + 25.00).  The cash back is no rule's,
        so it is not "1 as income" in the rules' sentence.
        """
        envelope = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        a_rule(seed_user, _STORE, template_id=envelope.template_id, account=card)
        db.session.commit()

        filing = _filed(
            seed_user, card, (_STORE, "-40.00"), (_CASH_BACK, "25.00"),
        )

        assert filing_sentence(filing) == (
            "  Your standing rules filed 1 as purchases, -40.00 in total."
            "  Recorded 1 line(s) of this card's cash back under its Cash back "
            "item, +25.00 in total." + _WHERE
        )
        assert (
            filing.rules_total, filing.redeemed_total, filing.filed_total,
        ) == (Decimal("-40.00"), Decimal("25.00"), Decimal("-15.00"))
        assert (
            filing.outcome.recorded_count, filing.outcome.deposited_count,
            filing.outcome.redeemed_count, filing.filed_count,
        ) == (1, 0, 1, 2)

    def test_cash_back_held_back_is_left_for_review_under_a_lead_in_true_of_it(
        self, app, db, seed_user, card,
    ):
        """$5.00 recorded by hand the day $25.00 arrives: held back, and no rule named.

        The lead-in said "line(s) your rules answer for" over a line no rule
        answers for; it is true of a rule's line and of cash back alike now,
        and the reason says which it was.
        """
        place_redemption(
            card,
            a_scope(seed_user, card).period_holding(
                _day(seed_user), "this redemption",
            ),
            on=_day(seed_user), amount=Decimal("5.00"),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()

        said = filing_sentence(_filed(seed_user, card, (_CASH_BACK, "25.00")))

        assert said.startswith(
            "  1 line(s) this import would have filed were left for you to "
            "review instead: This card's statement calls this cash back, and "
            "your records already hold $5.00 arriving",
        ), said
        assert "your rules" not in said.lower()
        assert "Recorded" not in said


class TestTheFiledAtImportList:
    """The statements page's list of what an import filed with no press."""

    def test_its_footer_says_what_filed_cash_back_and_offers_no_answer_to_change(
        self, auth_client, db, seed_user, card,
    ):
        """A card whose only filed act is a redemption.

        The footer said "These became purchases ... because you had already
        said where that merchant's spending goes" and told the owner to change
        the merchant's answer, which the merchants page refuses for cash back
        (task#5635).
        """
        _filed(seed_user, card, (_CASH_BACK, "25.00"))

        response = auth_client.get(f"/accounts/{card.id}/statements")
        page = " ".join(response.get_data(as_text=True).split())

        assert response.status_code == 200
        assert '<i class="bi bi-signpost-split"></i> Filed at import' in page
        assert (
            "a line its statement calls cash back was recorded as the "
            "card's cash back."
        ) in page
        assert "A card's cash back is always recorded this way." in page
        assert "These became purchases" not in page
        assert "Filed by your rules" not in page
