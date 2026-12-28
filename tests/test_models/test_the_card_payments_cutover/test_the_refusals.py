"""The conversion refuses, naming the lines, every payment it cannot record without a judgment.

Migration ``078c307c3932``'s refusals (its docstring, "Fail-closed, before any
write"), each planted in the shape it names and DRIVEN through
:func:`~._helpers.M.refuse_unpairable`, the module-level act its ``upgrade``
runs first.  The accepting cases come first: a database holding no payment
line passes, with or without a card, and one holding a payment both statements
show passes with its owner's one card, without which every refusal below could
be satisfied by a guard that refused everything.  Each refusal's own case
carries the control beside it where one clause decides it.

Which lines are a payment is each bank's own words (:class:`TestTheWords`):
a line counts only as the import of its own source names it.  A shape no door
writes is staged by SQL and says so; every other is written through the door,
or recorded by the statement builders as an import records it.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.services import transfer_service
from app.services.statement_match import accept_match, skip_line

# Pylint: ``shekel-private-module-import`` -- the words each source's statement
# is read by, which the migration restates, and the one way a test stages a bank
# import, a scope and a match as the app records them (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from app.services.statement_match._vocabulary import SOURCE_WORDS
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    create_account_of_type,
    create_account_via_service,
    create_transfer,
    run_migration_callable,
    with_the_archive_flag_back,
)
from tests.test_services.test_statement_match._builders import (
    a_scope,
    a_submission,
    an_import,
)

from ._helpers import (
    JAN_8,
    JAN_12,
    M,
    SIX_TWELVE,
    Statements,
    a_line,
    admitted,
    card_statement,
    checking_statement,
    database_today,
    refused,
    transfers_into,
    upgrade,
)

#: ``078c307c3932`` runs below step#1034's column drop, whose columns its
#: statements name (``below_the_old_credit_drop``).
pytestmark = pytest.mark.usefixtures("below_the_old_credit_drop")

_JAN_10 = date(2026, 1, 10)
_JAN_11 = date(2026, 1, 11)
_TWO_FIFTY = Decimal("250.00")
_UNPAIRED = "bank statement line(s) do not pair one to one, by amount"
_NO_PAYCHECK = "card payment(s) left checking on a day no saved paycheck holds"
_FROM_A_LOAN_OR_CARD = "card payment(s) were paid from a loan or a card"
_HELD = (
    "transfer(s) from the paying account into the card, in the paycheck a card "
    "payment left checking in, are not matched on both statements"
)


def _names(count, opening, *named):
    """A refusal's pattern: *count* first, then *opening*, then each of *named* in order."""
    return (
        rf"^{count} {re.escape(opening)}.*  {re.escape('; '.join(named))}\.  "
        "Diagnose with: "
    )


def _card_opening_on(seed_user, day):
    """A Visa owing nothing whose books open on *day*, through the create door, flushed."""
    return create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("0.00"), observed_on=day,
    )


@pytest.mark.usefixtures("seed_periods")
class TestWhatPasses:
    """No payment line, with or without a card; a payment both statements show; books' edges."""

    def test_no_payment_line_passes_and_the_upgrade_writes_nothing(self, seed_user, capsys):
        """A card purchase and a grocery line on checking, no payment: admitted, nothing written.

        Every test database is this case: the chain's template is built over
        no rows, so a refusal that asked for a payment line would refuse each.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        statements.card_shows("-45.00", JAN_8, merchant="KROGER #412")
        statements.paying_shows("-80.00", JAN_12, category="Food/Groceries")
        db.session.commit()

        admitted()
        upgrade()

        assert transfers_into(card) == EMPTY_LIST
        assert (
            "step#1034: recorded 0 card payment(s) as transfers into the card"
        ) in capsys.readouterr().out

    def test_with_no_card_a_line_paying_another_account_passes(self, seed_user):
        """Checking's $531.94 filed as paying another account, and no card: no owner is in scope.

        A loan payment is filed so too; the conversion reaches only an owner
        holding an active card.
        """
        Statements(
            owner=seed_user, card=None, paying=checking_statement(seed_user),
        ).paying_shows("-531.94", JAN_12)
        db.session.commit()

        admitted()
        upgrade()

        assert db.session.execute(text("SELECT count(*) FROM budget.transfers")).scalar() == 0

    def test_a_payment_both_statements_show_passes(self, seed_user):
        """The Visa's $612.40 on Jan 8, Checking's on Jan 12, the owner's one card: admitted."""
        Statements.of(seed_user, add_card(seed_user)).payment()

        admitted()

    def test_a_payment_on_the_cards_opening_day_is_inside_its_opening(self, seed_user):
        """The Visa's books open Jan 10: $250.00 shown that day is not converted, Jan 11's is.

        A payment by the day the card's opening balance is true is inside that
        balance, on either statement.
        """
        card = _card_opening_on(seed_user, _JAN_10)
        statements = Statements.of(seed_user, card)
        statements.payment(_TWO_FIFTY, card_on=_JAN_10, paid_on=_JAN_10)
        statements.payment(card_on=_JAN_11, paid_on=_JAN_11)

        admitted()
        upgrade()

        assert db.session.execute(text(
            "SELECT settled_figure FROM budget.transfers WHERE to_account_id = :card"
        ), {"card": card.id}).scalars().all() == [SIX_TWELVE]

    def test_a_line_by_its_own_accounts_opening_day_pays_nothing(self, seed_user):
        """Savings opens its books Jan 12 and shows the $612.40 leaving it that day.

        Inside Savings' opening balance, the line is no paying line, so the
        Visa's Jan 8 line has no partner and is named.
        """
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("0.00"), observed_on=JAN_12,
        )
        card_line, _ = Statements.of(seed_user, add_card(seed_user), savings).payment()

        refused(_names(1, _UNPAIRED, a_line(card_line, "Visa")))

    def test_a_refused_upgrade_writes_nothing(self, seed_user):
        """A card line with no partner: the upgrade raises, and no transfer is written."""
        card = add_card(seed_user)
        Statements.of(seed_user, card).card_shows(SIX_TWELVE, JAN_8)
        db.session.commit()

        with pytest.raises(RuntimeError, match=re.escape(_UNPAIRED)):
            run_migration_callable(with_the_archive_flag_back(M.upgrade), db.session)
        db.session.rollback()

        assert transfers_into(card) == EMPTY_LIST


@pytest.mark.usefixtures("seed_periods")
class TestTheCard:
    """An owner holding a payment line holds one active credit card."""

    def test_two_active_cards_are_refused_and_an_archived_one_is_not_counted(
        self, auth_client, seed_user,
    ):
        """A Visa and an Amex: refused, since which one checking paid is a judgment.

        Archived through its door, the Amex is no card the payment went to,
        and the $250.00 payment its own statement shows is no payment line.
        """
        visa = add_card(seed_user, "Visa")
        amex = add_card(seed_user, "Amex")
        Statements.of(seed_user, visa).payment()
        Statements.of(seed_user, amex).card_shows(_TWO_FIFTY, JAN_8)
        db.session.commit()

        refused(_names(
            1, "owner(s) holding a card payment line no match answers hold more "
            "than one active credit card", str(seed_user["user"].id),
        ))
        db.session.rollback()

        assert auth_client.post(f"/accounts/{amex.id}/archive").status_code == 302

        admitted()

    def test_two_cards_are_refused_on_a_checking_line_alone(self, seed_user):
        """A Visa and an Amex, neither's file imported: checking's $612.40 paid one of them."""
        add_card(seed_user, "Visa")
        add_card(seed_user, "Amex")
        Statements(
            owner=seed_user, card=None, paying=checking_statement(seed_user),
        ).paying_shows(-SIX_TWELVE, JAN_12)
        db.session.commit()

        refused(_names(
            1, "owner(s) holding a card payment line no match answers hold more "
            "than one active credit card", str(seed_user["user"].id),
        ))


@pytest.mark.usefixtures("seed_periods")
class TestThePairing:
    """One card line and one checking line of one owner per figure, money arriving on the card."""

    def test_a_card_payment_with_no_checking_line_is_refused(self, seed_user):
        """The Visa shows $612.40 arriving, and Checking shows nothing leaving."""
        line = Statements.of(seed_user, add_card(seed_user)).card_shows(SIX_TWELVE, JAN_8)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(line, "Visa")))

    def test_a_checking_payment_with_no_card_line_is_refused(self, seed_user):
        """Beside a pair, Checking's $531.94 paid another account the Visa does not show.

        The unmatched loan payment is this case: it is matched by hand first.
        """
        statements = Statements.of(seed_user, add_card(seed_user))
        statements.payment()
        line = statements.paying_shows("-531.94", JAN_12)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(line, "Checking")))

    def test_a_card_whose_file_was_never_imported_is_refused(self, seed_user):
        """The Visa added and no statement of its own: checking's payment has no partner.

        ruling#5573: the release records the payments or does not install.  The
        control archives the Visa: with no active card, the line pays an account
        the conversion does not reach, and it is admitted.
        """
        card = add_card(seed_user)
        line = Statements(
            owner=seed_user, card=None, paying=checking_statement(seed_user),
        ).paying_shows(-SIX_TWELVE, JAN_12)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(line, "Checking")))
        db.session.rollback()

        db.session.execute(text(
            "UPDATE budget.accounts SET is_active = false WHERE id = :card"
        ), {"card": card.id})

        admitted()

    def test_two_card_lines_of_one_amount_are_refused(self, seed_user):
        """$612.40 arriving on Jan 8 and again on Jan 9, leaving checking once: all three named."""
        statements = Statements.of(seed_user, add_card(seed_user))
        card_line, checking_line = statements.payment()
        again = statements.card_shows(SIX_TWELVE, date(2026, 1, 9))
        db.session.commit()

        refused(_names(
            3, _UNPAIRED, a_line(card_line, "Visa"), a_line(again, "Visa"),
            a_line(checking_line, "Checking"),
        ))

    def test_two_whole_payments_of_one_amount_are_refused(self, seed_user):
        """$612.40 twice on both statements: by amount, neither pairs with one line alone."""
        statements = Statements.of(seed_user, add_card(seed_user))
        first = statements.payment()
        second = statements.payment(card_on=date(2026, 1, 22), paid_on=date(2026, 1, 23))

        refused(_names(
            4, _UNPAIRED, a_line(first[0], "Visa"), a_line(first[1], "Checking"),
            a_line(second[0], "Visa"), a_line(second[1], "Checking"),
        ))

    def test_money_leaving_the_card_under_a_payments_name_is_refused(self, seed_user):
        """A payment returned: $612.40 leaving the Visa, and its mirror arriving in checking.

        Their figures cancel as a pair's do, so only the direction refuses it.
        """
        statements = Statements.of(seed_user, add_card(seed_user))
        card_line = statements.card_shows(-SIX_TWELVE, JAN_8)
        checking_line = statements.paying_shows(SIX_TWELVE, JAN_12)
        db.session.commit()

        refused(_names(
            2, _UNPAIRED, a_line(card_line, "Visa"), a_line(checking_line, "Checking"),
        ))

    def test_another_owners_line_is_no_partner(self, seed_user, seed_second_user):
        """Each owner's card shows the figure the other's checking paid: all four named.

        The owner's Visa $612.40 and Checking -$250.00; the second owner's Amex
        $250.00 and Checking -$612.40.  By amount alone they would pair across
        the two owners.
        """
        mine = Statements.of(seed_user, add_card(seed_user, "Visa"))
        theirs = Statements.of(seed_second_user, add_card(seed_second_user, "Amex"))
        lines = (
            mine.card_shows(SIX_TWELVE, JAN_8), theirs.card_shows(_TWO_FIFTY, JAN_8),
            mine.paying_shows(-_TWO_FIFTY, JAN_12), theirs.paying_shows(-SIX_TWELVE, JAN_12),
        )
        db.session.commit()

        refused(_names(
            4, _UNPAIRED, *(
                a_line(line, name)
                for line, name in zip(lines, ("Visa", "Amex", "Checking", "Checking"))
            ),
        ))

    def test_a_skipped_line_is_answered_and_its_partner_is_refused(self, seed_user):
        """Two payments, the Visa's Jan 22 line skipped through its door: checking's is named.

        A skipped line is answered, so it is no payment line, and the checking
        line that paid it has no partner left.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        statements.payment()
        skipped, left = statements.payment(
            _TWO_FIFTY, card_on=date(2026, 1, 22), paid_on=date(2026, 1, 23),
        )
        skip_line(skipped.id, seed_user["user"].id, card.id)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(left, "Checking")))


@pytest.mark.usefixtures("seed_periods")
class TestTheWords:
    """A line is a payment only as an import of its own source names it."""

    def test_the_words_are_the_vocabularys(self):
        """The migration's two restated words are each source's whole vocabulary for them.

        A migration imports nothing from ``app``, so it restates them; a word
        the vocabulary held and the migration did not would leave a payment
        unconverted.
        """
        # Pylint: ``protected-access`` -- the restated words are the module's
        # private constants, and their agreement with the vocabulary is the claim.
        # pylint: disable=protected-access
        restated = (M._A_PAYMENT_TO_THE_CARD, M._PAID_AN_ACCOUNT_YOU_HOLD)
        assert SOURCE_WORDS[
            StatementSourceEnum.CAPITAL_ONE_CARD_OFX
        ].payment_received_names == (restated[0],)
        assert SOURCE_WORDS[
            StatementSourceEnum.SECU_CHECKING_CSV
        ].account_payment_categories == {restated[1]}

    @pytest.mark.parametrize("merchant", ("CREDIT-CASH BACK REWARD", "CAPITAL ONE PYMT"))
    def test_a_card_line_named_otherwise_is_no_payment(self, seed_user, merchant):
        """Cash back, or a name without the word for how it was paid: checking's line is alone.

        The Visa's $612.40 is no payment line, so it is not named, and the
        checking line that paid the Visa has no partner.
        """
        statements = Statements.of(seed_user, add_card(seed_user))
        statements.card_shows(SIX_TWELVE, JAN_8, merchant=merchant)
        left = statements.paying_shows(-SIX_TWELVE, JAN_12)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(left, "Checking")))

    def test_a_card_line_named_a_payment_by_another_source_is_no_payment(self, seed_user):
        """The Visa's payment line read by an import of SECU's CSV: checking's line is alone."""
        _, left = Statements(
            owner=seed_user, card=an_import(seed_user, account=add_card(seed_user)),
            paying=checking_statement(seed_user),
        ).payment()

        refused(_names(1, _UNPAIRED, a_line(left, "Checking")))

    @pytest.mark.parametrize(("source", "category"), (
        (StatementSourceEnum.SECU_CHECKING_CSV, "Transfers/Transfer"),
        (StatementSourceEnum.CAPITAL_ONE_CARD_OFX, "Financial Services/Credit Card Payment"),
    ), ids=("another category", "another source"))
    def test_a_checking_line_filed_otherwise_pays_nothing(self, seed_user, source, category):
        """Checking's line filed otherwise, or so filed by another source: the Visa's is named."""
        card = add_card(seed_user)
        statements = Statements(
            owner=seed_user, card=card_statement(seed_user, card),
            paying=an_import(seed_user, source=source),
        )
        card_line = statements.card_shows(SIX_TWELVE, JAN_8)
        statements.paying_shows(-SIX_TWELVE, JAN_12, category=category)
        db.session.commit()

        refused(_names(1, _UNPAIRED, a_line(card_line, "Visa")))


class TestTheTransferDoorsRefusals:
    """What ``transfer_service`` and the matcher refuse, stated as the migration's own rule."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_from_a_loan_is_refused(self, seed_user):
        """The loan's statement shows the $612.40 leaving it: no transfer leaves a loan."""
        loan = create_account_of_type(seed_user, db.session, "Auto Loan", "Van Loan")
        _, line = Statements.of(seed_user, add_card(seed_user), loan).payment()

        refused(_names(1, _FROM_A_LOAN_OR_CARD, a_line(line, "Van Loan")))

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_from_another_card_is_refused(self, auth_client, seed_user):
        """An archived Amex's statement, read as SECU's, shows the $612.40 leaving it.

        Archived, it is no second card for the first refusal; it is still a card.
        """
        visa = add_card(seed_user, "Visa")
        amex = add_card(seed_user, "Amex")
        db.session.commit()
        assert auth_client.post(f"/accounts/{amex.id}/archive").status_code == 302
        _, line = Statements.of(seed_user, visa, amex).payment()

        refused(_names(1, _FROM_A_LOAN_OR_CARD, a_line(line, "Amex")))

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_from_an_archived_account_is_refused(self, auth_client, seed_user):
        """An archived Savings paid the $612.40: an archived account records nothing new."""
        card = add_card(seed_user)
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Savings", anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        assert auth_client.post(f"/accounts/{savings.id}/archive").status_code == 302
        _, line = Statements.of(seed_user, card, savings).payment()

        refused(_names(
            1, "card payment(s) were paid from an archived account", a_line(line, "Savings"),
        ))

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("ahead", ("card", "checking"))
    def test_a_day_not_yet_come_is_refused(self, seed_user, ahead):
        """One statement shows the payment tomorrow, by the database's clock the migration reads.

        Checking's line is named, as every refusal of a pair names it.
        """
        today = database_today()
        tomorrow = today + timedelta(days=1)
        _, line = Statements.of(seed_user, add_card(seed_user)).payment(
            card_on=tomorrow if ahead == "card" else today,
            paid_on=tomorrow if ahead == "checking" else today,
        )

        refused(_names(1, "card payment(s) are posted after today", a_line(line, "Checking")))

    def test_a_day_before_the_first_payday_is_refused(self, seed_user, request):
        """Checking paid it Dec 31 2025, and the first saved paycheck opens Jan 2 2026.

        The Visa is made with its books open Dec 1 2025, then the pay calendar
        is reset to start Jan 2 through its door (the ``seed_periods``
        fixture's), so both lines are inside both accounts' books and before
        every paycheck: the one way an account's books precede the calendar,
        since the create door refuses an opening before it.
        """
        card = _card_opening_on(seed_user, date(2025, 12, 1))
        db.session.commit()
        request.getfixturevalue("seed_periods")
        _, line = Statements.of(seed_user, card).payment(
            card_on=date(2025, 12, 30), paid_on=date(2025, 12, 31),
        )

        refused(_names(1, _NO_PAYCHECK, a_line(line, "Checking")))

    def test_a_day_in_the_last_saved_paycheck_is_refused(self, seed_user, seed_periods):
        """Checking paid it May 8, the last saved paycheck's payday: no later one bounds it.

        The control is every other case here: a day in a saved paycheck with a
        later one saved.
        """
        _, line = Statements.of(seed_user, add_card(seed_user)).payment(
            card_on=date(2026, 5, 7), paid_on=seed_periods[-1].start_date,
        )

        refused(_names(1, _NO_PAYCHECK, a_line(line, "Checking")))

    @pytest.mark.usefixtures("seed_periods")
    def test_an_owner_with_no_baseline_is_refused(self, seed_user):
        """The owner's scenario no longer the baseline (staged by SQL: no door unsets one)."""
        Statements.of(seed_user, add_card(seed_user)).payment()
        db.session.execute(text(
            "UPDATE budget.scenarios SET is_baseline = false WHERE id = :id"
        ), {"id": seed_user["scenario"].id})

        refused(_names(
            1, "owner(s) holding card payments hold no baseline scenario",
            str(seed_user["user"].id),
        ))


def _a_held_payment(seed_user, card, period, *, name, **kwargs):
    """$612.40 from Checking (or *from_account*) into *card*, Projected in *period*, due Jan 10."""
    return create_transfer(
        seed_user, kwargs.pop("from_account", seed_user["account"]), card, period,
        SIX_TWELVE, due_date=_JAN_10, name=name, **kwargs,
    )


class TestATransferHeldAlready:
    """A live transfer into the card in the payment's paycheck could be it (ruling#5258)."""

    def test_a_projected_one_in_the_paycheck_is_refused(self, seed_user, seed_periods):
        """$612.40 from Checking into the Visa, Projected in Jan 12's paycheck, Jan 2's."""
        card = add_card(seed_user)
        held = _a_held_payment(seed_user, card, seed_periods[0], name="Pay the Visa")
        Statements.of(seed_user, card).payment()

        refused(_names(
            1, _HELD, f"transfer {held.id}, Pay the Visa, in the paycheck from 2026-01-02",
        ))

    def test_one_matched_on_one_statement_alone_is_refused(self, seed_user, seed_periods):
        """$612.40 into the Visa matched to Checking's Jan 6 line, the Visa's Jan 5 line skipped.

        Its own card line answered by the skip, nothing pairs it, yet it is
        matched on Checking's statement alone: it could still be Jan 12's
        payment, in its paycheck, and is named.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        card_line, checking_line = statements.payment(
            card_on=date(2026, 1, 5), paid_on=date(2026, 1, 6),
        )
        held = _a_held_payment(seed_user, card, seed_periods[0], name="Pay the Visa")
        db.session.commit()
        scope = a_scope(seed_user)
        accept_match(a_submission(scope, lines=[checking_line], transfers=[held]), scope)
        skip_line(card_line.id, seed_user["user"].id, card.id)
        db.session.commit()
        statements.payment()

        refused(_names(
            1, _HELD, f"transfer {held.id}, Pay the Visa, in the paycheck from 2026-01-02",
        ))

    def test_one_cancelled_or_in_another_paycheck_is_not(self, seed_user, seed_periods):
        """The same transfer cancelled through its door; one Projected in the Jan 16 paycheck."""
        card = add_card(seed_user)
        held = _a_held_payment(seed_user, card, seed_periods[0], name="Pay the Visa")
        _a_held_payment(seed_user, card, seed_periods[1], name="Pay the Visa later")
        db.session.commit()
        transfer_service.update_transfer(
            held.id, held.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        Statements.of(seed_user, card).payment()

        admitted()

    def test_one_deleted_or_in_a_what_if_is_not(self, seed_user, seed_periods):
        """The same transfer deleted through its door; and one Projected in a what-if scenario."""
        card = add_card(seed_user)
        held = _a_held_payment(seed_user, card, seed_periods[0], name="Pay the Visa")
        what_if = Scenario(user_id=seed_user["user"].id, name="What-if", is_baseline=False)
        db.session.add(what_if)
        db.session.flush()
        _a_held_payment(
            seed_user, card, seed_periods[0], name="Pay the Visa, what-if", scenario=what_if,
        )
        db.session.commit()
        transfer_service.hide_transfer(held.id, held.user_id)
        Statements.of(seed_user, card).payment()

        admitted()

    def test_one_from_another_account_is_not(self, seed_user, seed_periods):
        """$612.40 from Savings into the Visa, Projected in the Jan 2 paycheck: not the payment."""
        card = add_card(seed_user)
        _a_held_payment(
            seed_user, card, seed_periods[0], name="Pay the Visa from Savings",
            from_account=create_account_of_type(seed_user, db.session, "Savings", "Savings"),
        )
        Statements.of(seed_user, card).payment()

        admitted()
