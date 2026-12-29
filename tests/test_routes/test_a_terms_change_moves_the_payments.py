"""
Shekel Budget App -- a change of a card's terms moves its unpaid payments

Plan step **credit_card:CC-6**, its task#2675 (**ruling#2671**: "When you change the
card's terms, the unpaid payments move to the new dates"), and step#5216's task#6248
(**ruling#5682**: every payment keeps its statement, so none is created or dropped).
Pinned at both terms doors, through what the pages post:

* a correction, and a new version dated before a statement's close, move the
  unpaid payments; one dated after that close leaves that statement's payment;
* a paid payment never moves, and its statement is not asked for again;
* the page asks nothing: a typed amount moves with its payment, a deleted one
  stays deleted and its new date gets none, and one put in another paycheck, or
  whose new date has passed, keeps its day;
* the notice after the save names each of those, and the next payment due;
* only a payment repeating on this card's due dates moves; an archived one's
  line is restated, and bringing it back moves its rows;
* a save moving no date runs no pass, and a refusal rolls it all back.

**The calendar and the card** are ``test_due_date_repeat_read_pass``'s: ten
biweekly paychecks from Fri 2026-01-02 (P1 Jan 16-29, P3 Feb 13-26, P4 Feb
27-Mar 12, P5 Mar 13-26, P6 Mar 27-Apr 9, P7 Apr 10-23, P8 Apr 24-May 7, P9 May
8-21), and a card closing on the 5th, due on the 27th from Dec 1 2025, so Jan 27 is
the first payment and May 27 the fifth, past the last paycheck.  Today is Jan 3
unless a case says otherwise.  A due day of 20 falls on Jan 20, Feb 20, Mar 20, Apr
20 and May 20, the same five statements.
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.amount_ownership import AmountOwnership
from app.models.credit_card_params import CreditCardParams
from app.models.ref import AccountType
from app.models.scenario import Scenario
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import card_payment_lines, transfer_recurrence, transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.card_terms import load_card_term_versions
from app.services.cash_ledger import amounts_by_key
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import calendar_for
from app.services.recurrence import RecurrenceSpec, author_rule
from tests._card_payments import DUE_ON_THE_27TH, due_date_transfer
from tests._card_terms import TERMS_FROM, named_card, named_card_with_no_terms
from tests._events import transferred
from tests._test_helpers import (
    freeze_today,
    months_deleted,
    priced_alone,
    restate_account_opening,
    state_template_price,
)
from tests.test_routes._card_terms_page import emitted_form, terms_form
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_card_payment_doors import _flashes

#: The form's every control, due on the 20th from the first version's own day: the
#: two dates say the 20th and 15 days, so it still closes on the 5th.
_DUE_ON_20_FORM = {
    "effective_date": TERMS_FROM.isoformat(),
    "statement_closes_on": "2026-01-05",
    "payment_due_on": "2026-01-20",
    "min_payment_percent": "2.00",
    "min_payment_floor": "25.00",
    "cashback_rate": "1.50",
    "auto_redeem_threshold": "",
    "credit_limit": "",
}

#: The dates a due day of 20 falls on inside the saved horizon.
_DUE_ON_20 = [
    date(2026, 1, 20), date(2026, 2, 20), date(2026, 3, 20),
    date(2026, 4, 20), date(2026, 5, 20),
]


@pytest.fixture(name="today")
def _today():
    """The day every request and pass here is held at; a class may restate it.

    Jan 3, the first on which a card can be added: its balance is stated for the day
    before, and the pay calendar opens Jan 2.
    """
    return date(2026, 1, 3)


@pytest.fixture(autouse=True)
def _frozen(monkeypatch, today):
    """Hold every clock the doors and their passes read at *today*."""
    freeze_today(monkeypatch, today)


def _generated(seed_user, template):
    """Generate *template*'s rows for the whole horizon and commit."""
    transfer_recurrence.generate_for_template(
        template,
        GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
        seed_user["scenario"].id,
    )
    db.session.commit()


def _card_with_payment(seed_user, starts_on=date(2026, 1, 2)):
    """A card and one payment on its due dates from *starts_on*, its rows generated."""
    card = named_card(seed_user)
    template = due_date_transfer(seed_user, card, starts_on=starts_on)
    _generated(seed_user, template)
    return card, template


def _live_dates(template):
    """The dates of *template*'s rows that are not deleted, ascending."""
    db.session.expire_all()
    return sorted(
        row.occurs_on for row in db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, is_deleted=False,
        )
    )


def _row_on(template, day):
    """*template*'s one row answering *day*."""
    db.session.expire_all()
    return db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, occurs_on=day,
    ).one()


def _typed_over(seed_user, template, day, figure="300.00"):
    """Type *figure* over the payment on *day*, as the grid's edit does; its id."""
    row = _row_on(template, day)
    transfer_service.update_transfer(
        row.id, seed_user["user"].id,
        amount_ownership=AmountOwnership.own(Decimal(figure)), is_override=True,
    )
    db.session.commit()
    return row.id


def _deleted(seed_user, template, day):
    """Delete the payment on *day*, as its delete door does; its place in the line."""
    row = _row_on(template, day)
    place = row.place_in_line
    transfer_service.delete_a_month(row.id, seed_user["user"].id)
    db.session.commit()
    return place


def _corrected(auth_client, card, **typed):
    """Save the card's terms due on the 20th, *typed* over the form; what it said after.

    The page asks nothing, so the first post is the save.
    """
    response = auth_client.post(
        f"/accounts/{card.id}/card/terms", data={**_DUE_ON_20_FORM, **typed},
    )
    assert response.status_code == 302
    with auth_client.session_transaction() as session:
        said = [message for _category, message in session.pop("_flashes")]
    assert said[0].startswith("Card terms saved. Your next statement closes ")
    return said[1:]


def _starts(template):
    """``(date, place)`` where *template*'s line starts, read back."""
    db.session.expire_all()
    return template.recurrence_rule.newest.starts_on, template.recurrence_rule.newest.from_place


def _figure(row_id, seed_user):
    """What the row with *row_id* is worth."""
    db.session.expire_all()
    return priced_alone(
        amounts_by_key, db.session.get(Transfer, row_id),
        BalanceContext.build(seed_user["user"].id).amounts(),
    )


def _due_days(card):
    """The card's versions as ``(effective date, due day)``, read fresh."""
    db.session.expire_all()
    return [
        (version.effective_date, version.payment_due_day)
        for version in load_card_term_versions(card.id)
    ]


class TestTheUnpaidPaymentsMove:
    """The ruling's first sentence: the payments follow the terms, with nothing to ask."""

    def test_a_correction_moves_every_unpaid_payment(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Due day 27 corrected to 20 on the same date: every row is on a 20th.

        The second-time trap too: the door read the versions before its write
        and the write goes around the ORM, so a held row would answer with the
        old day and read as no change at all.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            assert _live_dates(template) == DUE_ON_THE_27TH
            february = _row_on(template, date(2026, 2, 27)).id

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The next payment is due Jan 20, 2026.",
            ]

            assert _due_days(card) == [(TERMS_FROM, 20)]
            assert _live_dates(template) == _DUE_ON_20
            moved = _row_on(template, date(2026, 2, 20))
            assert moved.id == february
            assert moved.due_date == date(2026, 2, 20)
            assert moved.pay_period_id == seed_periods[3].id
            assert moved.is_override is False

    @pytest.mark.parametrize(("effective_date", "due"), [
        (TERMS_FROM.isoformat(), "Jan 20, 2026"), ("2026-03-01", "Jan 27, 2026"),
    ])
    @pytest.mark.usefixtures("seed_periods")
    def test_the_save_names_the_next_statement_by_the_terms_it_left(
        self, app, auth_client, seed_user, effective_date, due,
    ):
        """The one closing Jan 5 (Jan 27 less 22 days, Jan 20 less 15) is due as it closes.

        Corrected from the start it is due Jan 20; from Mar 1 it is the old terms' still.
        """
        with app.app_context():
            card, _template = _card_with_payment(seed_user)

            auth_client.post(
                f"/accounts/{card.id}/card/terms",
                data={**_DUE_ON_20_FORM, "effective_date": effective_date},
            )

            assert _flashes(auth_client)[0] == (
                f"Card terms saved. Your next statement closes Jan 5, 2026 and is due {due}."
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_first_payment_whose_new_date_is_before_the_start_is_still_the_first(
        self, app, auth_client, seed_user,
    ):
        """Starting Jan 21: Jan 27's statement is due Jan 20 and stays the first payment.

        Read from Jan 21 on under the new terms, the first due date is Feb 20, so a start
        left where it was would drop January's payment, or pay February's as if it were it.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user, date(2026, 1, 21))
            assert _live_dates(template) == DUE_ON_THE_27TH
            january = _row_on(template, date(2026, 1, 27)).id

            _corrected(auth_client, card)

            assert _live_dates(template) == _DUE_ON_20
            assert _row_on(template, date(2026, 1, 20)).id == january
            assert _starts(template) == (date(2026, 1, 20), 1)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_version_this_session_still_holds_does_not_hide_the_correction(
        self, app, auth_client, seed_user,
    ):
        """A held version is refreshed: the door's write goes around the ORM.

        The session's identity map is weak, so the door's own read is usually
        gone by the time it reads again and only a holder makes this bite (the
        test shares the request's session).  Unrefreshed, the held row answers
        the old due day, the two readings compare equal, and nothing moves.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            held = load_card_term_versions(card.id)

            auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert held[0].payment_due_day == 20
            assert _live_dates(template) == _DUE_ON_20

    @pytest.mark.usefixtures("seed_periods")
    def test_a_version_dated_before_a_close_moves_that_statements_payment(
        self, app, auth_client, seed_user,
    ):
        """From Mar 1: the Mar 5 close falls due Mar 20, and the two before stand."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)

            auth_client.post(
                f"/accounts/{card.id}/card/terms",
                data={**_DUE_ON_20_FORM, "effective_date": "2026-03-01"},
            )

            assert _live_dates(template) == [
                date(2026, 1, 27), date(2026, 2, 27), date(2026, 3, 20),
                date(2026, 4, 20), date(2026, 5, 20),
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_version_dated_after_a_close_leaves_that_statements_payment(
        self, app, auth_client, seed_user,
    ):
        """From Mar 10: the Mar 5 close stands, due Mar 27; April's is the first to move."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)

            auth_client.post(
                f"/accounts/{card.id}/card/terms",
                data={**_DUE_ON_20_FORM, "effective_date": "2026-03-10"},
            )

            assert _live_dates(template) == [
                date(2026, 1, 27), date(2026, 2, 27), date(2026, 3, 27),
                date(2026, 4, 20), date(2026, 5, 20),
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_paid_payment_never_moves(
        self, app, auth_client, seed_user,
    ):
        """Jan 27 paid, then the correction: it stays, and no payment is asked for Jan 20.

        The statement closing Jan 5 was due Jan 27 and is now due Jan 20.  It is paid, so
        the four after it are what is left to pay, and checking, $1,000.00 less the $200.00
        paid, ends January at $800.00 (finding#2850: a second payment took it to $600.00).
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            paid = _row_on(template, date(2026, 1, 27))
            paid_id = paid.id
            transferred(paid)
            db.session.commit()

            auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            db.session.expire_all()
            stays = db.session.get(Transfer, paid_id)
            assert stays.occurs_on == date(2026, 1, 27)
            assert stays.due_date == date(2026, 1, 27)
            assert stays.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert _live_dates(template) == [date(2026, 1, 27), *_DUE_ON_20[1:]]
            assert balance_at(
                seed_user["account"], BalanceContext.build(seed_user["user"].id),
                date(2026, 1, 31),
            ) == Decimal("800.00")
            assert _flashes(auth_client)[-1] == (
                "Pay the Visa: The next payment is due Feb 20, 2026."
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_removing_a_version_moves_the_payments_back(
        self, app, auth_client, seed_user,
    ):
        """The Mar 1 version removed: its statements fall due on the 27th again."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            auth_client.post(
                f"/accounts/{card.id}/card/terms",
                data={**_DUE_ON_20_FORM, "effective_date": "2026-03-01"},
            )
            march = load_card_term_versions(card.id)[1]

            response = auth_client.post(
                f"/accounts/{card.id}/card/terms/{march.id}/delete",
            )

            assert response.status_code == 302
            assert _due_days(card) == [(TERMS_FROM, 27)]
            assert _live_dates(template) == DUE_ON_THE_27TH


class TestAPaymentItsEndHasStopped:
    """It follows the terms too, so "Never" goes on with each statement's own payment."""

    @pytest.fixture(name="today")
    def _today(self):
        """March's has passed, and Apr 27's is the next statement due."""
        return date(2026, 3, 28)

    @pytest.mark.usefixtures("seed_periods")
    def test_never_goes_on_from_the_statement_it_would_have_paid(
        self, app, auth_client, seed_user,
    ):
        """From Jan 21, ended Jan 31; then due the 20th, and "Never" (step#5216).

        April's statement is place 4: the first is due Jan 20 now.  Read from Jan 21 under the
        new terms the first due date is Feb 20, so a line left as it was called April's its third.
        Feb 27's payment, unpaid in a paycheck that has ended, stays due whatever the end is
        (ruling#4960).
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user, date(2026, 1, 21))
            _saved(
                auth_client, template,
                recurrence_end_mode="on_date", end_date="2026-01-31",
            )
            left = [date(2026, 1, 27), date(2026, 2, 27)]
            assert _live_dates(template) == left

            _corrected(auth_client, card)

            assert _live_dates(template) == left
            assert _starts(template) == (date(2026, 1, 20), 1)
            _saved(auth_client, template, recurrence_end_mode="never")
            assert _row_on(template, date(2026, 4, 20)).place_in_line == 4


class TestOnlyThePaymentsFollowingTheseDatesMove:
    """Which definitions the doors reach, and when they reach none."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_monthly_transfer_into_the_card_stays_on_its_own_day(
        self, app, auth_client, seed_user,
    ):
        """A repeat stating its own day does not follow the card's dates."""
        with app.app_context():
            card, _template = _card_with_payment(seed_user)
            monthly = TransferTemplate(
                user_id=seed_user["user"].id,
                newest_from_account_id=seed_user["account"].id,
                newest_to_account_id=card.id,
                name="Monthly extra",
            )
            db.session.add(monthly)
            db.session.flush()
            state_template_price(monthly, Decimal("50.00"))
            author_rule(
                RecurrenceSpec(
                    user_id=seed_user["user"].id,
                    unit=RecurrenceUnitEnum.MONTH,
                    starts_on=date(2026, 2, 3),
                ),
                calendar_for(monthly.user_id),
                monthly,
            )
            db.session.flush()
            _generated(seed_user, monthly)
            before = _live_dates(monthly)
            assert before

            auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert _live_dates(monthly) == before

    @pytest.mark.usefixtures("seed_periods")
    def test_another_cards_payment_stays_on_its_cards_dates(
        self, app, auth_client, seed_user,
    ):
        """The Visa's change of terms reaches no payment into the Amex."""
        with app.app_context():
            visa, _template = _card_with_payment(seed_user)
            amex = named_card(seed_user, name="Amex")
            into_amex = due_date_transfer(seed_user, amex, name="Pay the Amex")
            _generated(seed_user, into_amex)

            auth_client.post(
                f"/accounts/{visa.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert _live_dates(into_amex) == DUE_ON_THE_27TH

    @pytest.mark.usefixtures("seed_periods")
    def test_an_archived_payment_is_not_regenerated(
        self, app, auth_client, seed_user,
    ):
        """An archived payment's rows stay as the archive left them; its line is restated.

        The page says nothing of it: the archive hid its payments, and it said "The Jan 27,
        2026 payment you deleted stays deleted" of each.

        It starts Jan 21, so Jan 27's payment is its first and is Jan 20's now.  Brought
        back, its payments are each due on a 20th, that one among them.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user, date(2026, 1, 21))
            assert auth_client.post(
                f"/transfers/{template.id}/archive",
            ).status_code == 302
            db.session.expire_all()
            rows = db.session.query(Transfer).filter_by(
                transfer_template_id=template.id,
            ).all()
            as_found = sorted((r.id, r.occurs_on, r.is_deleted) for r in rows)
            assert as_found

            response = auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert response.status_code == 302
            _the_archive, terms_saved = _flashes(auth_client)
            assert terms_saved.startswith("Card terms saved. Your next statement closes ")
            assert _due_days(card) == [(TERMS_FROM, 20)]
            db.session.expire_all()
            assert sorted(
                (r.id, r.occurs_on, r.is_deleted)
                for r in db.session.query(Transfer).filter_by(
                    transfer_template_id=template.id,
                )
            ) == as_found
            assert _starts(template) == (date(2026, 1, 20), 1)

            assert auth_client.post(
                f"/transfers/{template.id}/unarchive",
            ).status_code == 302
            assert _live_dates(template) == _DUE_ON_20

    @pytest.mark.usefixtures("seed_periods")
    def test_a_save_that_moves_no_date_runs_no_pass(
        self, app, auth_client, seed_user, monkeypatch,
    ):
        """A new credit limit: nothing regenerated, nothing asked, the terms saved."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            _typed_over(seed_user, template, date(2026, 2, 27))

            def no_pass(*_args, **_kwargs):
                raise AssertionError("a save moving no date ran the maintain pass")

            monkeypatch.setattr(card_payment_lines, "follow_the_terms", no_pass)
            response = auth_client.post(
                f"/accounts/{card.id}/card/terms",
                data={
                    **_DUE_ON_20_FORM, "payment_due_on": "2026-01-27",
                    "credit_limit": "9000.00",
                },
            )

            assert response.status_code == 302
            db.session.expire_all()
            version = db.session.query(CreditCardParams).filter_by(
                account_id=card.id,
            ).one()
            assert version.credit_limit == Decimal("9000.00")
            assert _live_dates(template) == DUE_ON_THE_27TH

    @pytest.mark.usefixtures("seed_periods")
    def test_an_owner_with_no_baseline_scenario_still_saves(
        self, app, auth_client, seed_user,
    ):
        """No baseline: no pass can run, the terms are saved and the line is restated."""
        with app.app_context():
            card, template = _card_with_payment(seed_user, date(2026, 1, 21))
            scenario = db.session.get(Scenario, seed_user["scenario"].id)
            scenario.is_baseline = False
            db.session.commit()

            response = auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert response.status_code == 302
            assert _due_days(card) == [(TERMS_FROM, 20)]
            assert _live_dates(template) == DUE_ON_THE_27TH
            assert _starts(template) == (date(2026, 1, 20), 1)

    @pytest.mark.usefixtures("seed_periods")
    def test_the_first_terms_of_a_dormant_card_ask_nothing(
        self, app, auth_client, seed_user,
    ):
        """No terms, so no repeat could follow them: the save only saves."""
        with app.app_context():
            dormant = named_card_with_no_terms(seed_user)
            db.session.commit()

            response = auth_client.post(
                f"/accounts/{dormant.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert response.status_code == 302
            assert _due_days(dormant) == [(TERMS_FROM, 20)]


class TestATypedAmountMovesWithItsPayment:
    """Nothing is asked: moving the payment keeps the amount, and leaves no second one."""

    @pytest.mark.usefixtures("seed_periods")
    def test_it_is_the_one_payment_on_the_new_date(
        self, app, auth_client, seed_user,
    ):
        """Feb 27's $300.00 is due Feb 20, the one February payment, and is named."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            typed = _typed_over(seed_user, template, date(2026, 2, 27))

            assert _corrected(auth_client, card) == [
                "Pay the Visa: Your $300.00 payment is now due Feb 20, 2026. "
                "The next payment is due Jan 20, 2026.",
            ]

            assert _due_days(card) == [(TERMS_FROM, 20)]
            assert _live_dates(template) == _DUE_ON_20
            assert _row_on(template, date(2026, 2, 20)).id == typed
            assert _figure(typed, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_correction_of_the_starting_terms_moves_it_too(
        self, app, auth_client, seed_user,
    ):
        """Terms with no date, corrected by a form with none: Feb 27's is due Feb 20.

        The form copies a statement that has closed, as a first save's does: closed Dec
        5 and due Dec 20, which says the 20th and 15 days as the dated form does.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            load_card_term_versions(card.id)[0].effective_date = None
            db.session.commit()
            typed = _typed_over(seed_user, template, date(2026, 2, 27))
            undated = {
                **_DUE_ON_20_FORM,
                "statement_closes_on": "2025-12-05", "payment_due_on": "2025-12-20",
            }
            del undated["effective_date"]

            response = auth_client.post(f"/accounts/{card.id}/card/terms", data=undated)

            assert response.status_code == 302
            assert _flashes(auth_client)[1:] == [
                "Pay the Visa: Your $300.00 payment is now due Feb 20, 2026. "
                "The next payment is due Jan 20, 2026.",
            ]
            assert _due_days(card) == [(None, 20)]
            assert _live_dates(template) == _DUE_ON_20
            assert _figure(typed, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_on_a_date_that_did_not_move_it_is_not_named(
        self, app, auth_client, seed_user,
    ):
        """From Mar 1: Feb 27 is still a due date, so its $300.00 stands unmentioned."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            typed = _typed_over(seed_user, template, date(2026, 2, 27))

            assert _corrected(auth_client, card, effective_date="2026-03-01") == [
                "Pay the Visa: The next payment is due Jan 27, 2026.",
            ]

            assert date(2026, 3, 20) in _live_dates(template)
            assert _row_on(template, date(2026, 2, 27)).id == typed
            assert _figure(typed, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_second_change_moves_it_again(self, app, auth_client, seed_user):
        """To the 20th and then the 22nd: one February payment each time, still $300.00."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            typed = _typed_over(seed_user, template, date(2026, 2, 27))
            _corrected(auth_client, card)

            assert _corrected(auth_client, card, payment_due_on="2026-01-22") == [
                "Pay the Visa: Your $300.00 payment is now due Feb 22, 2026. "
                "The next payment is due Jan 22, 2026.",
            ]

            assert _due_days(card) == [(TERMS_FROM, 22)]
            assert _row_on(template, date(2026, 2, 22)).id == typed
            assert _figure(typed, seed_user) == Decimal("300.00")
            assert _live_dates(template) == [
                date(2026, 1, 22), date(2026, 2, 22), date(2026, 3, 22), date(2026, 4, 22),
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_removing_a_version_moves_it_back(self, app, auth_client, seed_user):
        """The Mar 1 version removed: Apr 20's $300.00 is due Apr 27, nothing asked."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            _corrected(auth_client, card, effective_date="2026-03-01")
            typed = _typed_over(seed_user, template, date(2026, 4, 20))
            march = load_card_term_versions(card.id)[1]

            response = auth_client.post(
                f"/accounts/{card.id}/card/terms/{march.id}/delete",
            )

            assert response.status_code == 302
            assert _flashes(auth_client)[-2:] == [
                "Card terms removed.",
                "Pay the Visa: Your $300.00 payment is now due Apr 27, 2026. "
                "The next payment is due Jan 27, 2026.",
            ]
            assert _due_days(card) == [(TERMS_FROM, 27)]
            assert _live_dates(template) == DUE_ON_THE_27TH
            assert _row_on(template, date(2026, 4, 27)).id == typed
            assert _figure(typed, seed_user) == Decimal("300.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_each_payment_into_the_card_is_moved_and_named(
        self, app, auth_client, seed_user,
    ):
        """Two payments into one card: $300.00 to Feb 20 and $111.00 to Mar 20."""
        with app.app_context():
            card, first = _card_with_payment(seed_user)
            second = due_date_transfer(seed_user, card, name="Second payment")
            _generated(seed_user, second)
            february = _typed_over(seed_user, first, date(2026, 2, 27))
            march = _typed_over(seed_user, second, date(2026, 3, 27), "111.00")

            assert sorted(_corrected(auth_client, card)) == [
                "Pay the Visa: Your $300.00 payment is now due Feb 20, 2026. "
                "The next payment is due Jan 20, 2026.",
                "Second payment: Your $111.00 payment is now due Mar 20, 2026. "
                "The next payment is due Jan 20, 2026.",
            ]

            assert _live_dates(first) == _DUE_ON_20
            assert _live_dates(second) == _DUE_ON_20
            assert _figure(february, seed_user) == Decimal("300.00")
            assert _figure(march, seed_user) == Decimal("111.00")


class TestADeletedPaymentStaysDeleted:
    """Its statement keeps it, so the new date gets no payment in its place."""

    @pytest.mark.usefixtures("seed_periods")
    def test_its_new_date_gets_no_payment(self, app, auth_client, seed_user):
        """Feb 27's was deleted: nothing is due Feb 20, and the notice says so."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            gone = _deleted(seed_user, template, date(2026, 2, 27))

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The Feb 27, 2026 payment you deleted stays deleted, so "
                "none is due Feb 20, 2026. The next payment is due Jan 20, 2026.",
            ]

            assert _live_dates(template) == [
                date(2026, 1, 20), date(2026, 3, 20), date(2026, 4, 20), date(2026, 5, 20),
            ]
            assert months_deleted(template) == [(gone, None)]

    @pytest.mark.usefixtures("seed_periods")
    def test_typed_over_and_then_deleted_it_is_a_deleted_one(
        self, app, auth_client, seed_user,
    ):
        """Its $300.00 is not named as due: to the owner it is a deleted payment."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            _typed_over(seed_user, template, date(2026, 2, 27))
            gone = _deleted(seed_user, template, date(2026, 2, 27))

            said = " ".join(_corrected(auth_client, card))

            assert "The Feb 27, 2026 payment you deleted stays deleted" in said
            assert "$300.00" not in said
            assert months_deleted(template) == [(gone, None)]
            assert date(2026, 2, 20) not in _live_dates(template)

    @pytest.mark.usefixtures("seed_periods")
    def test_on_a_date_that_did_not_move_it_is_not_named(
        self, app, auth_client, seed_user,
    ):
        """From Mar 1: Feb 27 is still a due date and its deletion holds."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            gone = _deleted(seed_user, template, date(2026, 2, 27))

            assert _corrected(auth_client, card, effective_date="2026-03-01") == [
                "Pay the Visa: The next payment is due Jan 27, 2026.",
            ]

            assert months_deleted(template) == [(gone, None)]
            assert date(2026, 2, 27) not in _live_dates(template)


class TestAPaymentThatKeepsItsDay:
    """Each unpaid one that does not move is named, with why."""

    def test_one_put_in_another_paycheck_stays_where_it_was_put(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Feb 27's put in Mar 13's paycheck is still there, and February gets no other."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            typed = _typed_over(seed_user, template, date(2026, 2, 27))
            transfer_service.update_transfer(
                typed, seed_user["user"].id,
                pay_period_id=seed_periods[5].id, is_override=True,
            )
            db.session.commit()
            put_on = db.session.get(Transfer, typed).due_date

            said = " ".join(_corrected(auth_client, card))

            assert f"The payment due {put_on:%b %-d, %Y} stays where you put it." in said
            stays = db.session.get(Transfer, typed)
            assert stays.pay_period_id == seed_periods[5].id
            assert stays.due_date == put_on
            assert _figure(typed, seed_user) == Decimal("300.00")
            assert _live_dates(template) == [
                date(2026, 1, 20), date(2026, 2, 27),
                date(2026, 3, 20), date(2026, 4, 20), date(2026, 5, 20),
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_one_whose_new_date_is_past_the_saved_paychecks_stays(
        self, app, auth_client, seed_user,
    ):
        """Due on the 20th, May 20's $300.00 would move to May 27, after the last paycheck.

        The paychecks end May 21.  A payment nobody typed on goes, and is written again
        when they reach May 27; this one holds what its owner typed.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            _corrected(auth_client, card)
            typed = _typed_over(seed_user, template, date(2026, 5, 20))

            assert _corrected(auth_client, card, payment_due_on="2026-01-27") == [
                "Pay the Visa: The payment due May 20, 2026 stays because its new date, "
                "May 27, 2026, is after your last saved paycheck. "
                "The next payment is due Jan 27, 2026.",
            ]
            assert _live_dates(template) == [*DUE_ON_THE_27TH, date(2026, 5, 20)]
            assert _figure(typed, seed_user) == Decimal("300.00")


class TestInALaterPaycheck:
    """Feb 14, in Feb 13's paycheck: Jan 27's own, Jan 16 to 29, has ended."""

    @pytest.fixture(name="today")
    def _today_is_feb_14(self):
        """Held at Feb 14."""
        return date(2026, 2, 14)

    def test_one_left_over_from_an_ended_paycheck_keeps_its_place(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Jan 27's $300.00, put in Feb 13's paycheck today, is still due today.

        It is dated the day it was moved, Feb 14 (ruling#2965), and its statement's new
        date, Jan 20, asks for nothing more.  Its amount stands: nothing is asked.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            left_over = _typed_over(seed_user, template, date(2026, 1, 27))
            transfer_service.update_transfer(
                left_over, seed_user["user"].id,
                pay_period_id=seed_periods[3].id, is_override=True,
            )
            db.session.commit()

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The payment due Feb 14, 2026 stays where you put it. "
                "The next payment is due Feb 14, 2026.",
            ]

            stays = db.session.get(Transfer, left_over)
            assert stays.due_date == date(2026, 2, 14)
            assert stays.pay_period_id == seed_periods[3].id
            assert _figure(left_over, seed_user) == Decimal("300.00")
            assert _live_dates(template) == [date(2026, 1, 27), *_DUE_ON_20[1:]]


class TestOnADayBetweenTheTwoDates:
    """Jan 22: the 20th has passed and the 27th has not."""

    @pytest.fixture(name="today")
    def _today_is_jan_22(self):
        """Held at Jan 22, in Jan 16's paycheck."""
        return date(2026, 1, 22)

    @pytest.mark.usefixtures("seed_periods")
    def test_an_unpaid_one_keeps_its_day(self, app, auth_client, seed_user):
        """Jan 27's statement was due Jan 20: it is still owed, on Jan 27 (ruling#5204)."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The payment due Jan 27, 2026 stays because its new date, "
                "Jan 20, 2026, has passed. The next payment is due Jan 27, 2026.",
            ]

            assert _live_dates(template) == [date(2026, 1, 27), *_DUE_ON_20[1:]]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_deleted_one_is_named_without_the_passed_date(
        self, app, auth_client, seed_user,
    ):
        """Jan 27's was deleted: nothing is due on either day, and Jan 20 is over."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            _deleted(seed_user, template, date(2026, 1, 27))

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The Jan 27, 2026 payment you deleted stays deleted. "
                "The next payment is due Feb 20, 2026.",
            ]

            assert _live_dates(template) == _DUE_ON_20[1:]


class TestOnTheDayTheBooksOpen:
    """Jan 20: the card is added today, and its corrected due date is today."""

    @pytest.fixture(name="today")
    def _today_is_jan_20(self):
        """Held at Jan 20, the day the card's opening balance is stated for."""
        return date(2026, 1, 20)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_date_the_opening_balance_covers_moves_no_payment(
        self, app, auth_client, seed_user,
    ):
        """$200.00 due Jan 27 stays: on Jan 20 the card's opening balance would hold it.

        Moved there it would be counted inside the balance typed today, so the card
        would never read it and the statement would look unpaid.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            restate_account_opening(db.session, card, date(2026, 1, 20))
            db.session.commit()

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The payment due Jan 27, 2026 stays because its new date, "
                "Jan 20, 2026, is already counted in an opening balance. "
                "The next payment is due Jan 27, 2026.",
            ]

            assert _live_dates(template) == [date(2026, 1, 27), *_DUE_ON_20[1:]]


class TestRecordsAndRefusals:
    """The owner's records go with their payment, and a refusal moves nothing."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_holding_a_note_moves_with_it(
        self, app, auth_client, seed_user,
    ):
        """Its statement is due Feb 20 now, so the payment is, with its note."""
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            row = _row_on(template, date(2026, 2, 27))
            noted = row.id
            transfer_service.update_transfer(
                noted, seed_user["user"].id, notes="Confirmed with the bank",
            )
            db.session.commit()

            said = " ".join(_corrected(auth_client, card))

            assert LEFT_IN_PLACE not in said
            assert _live_dates(template) == _DUE_ON_20
            moved = _row_on(template, date(2026, 2, 20))
            assert moved.id == noted
            assert moved.notes == "Confirmed with the bank"

    @pytest.mark.usefixtures("seed_periods")
    def test_a_refused_row_rolls_the_change_back_whole(
        self, app, auth_client, seed_user,
    ):
        """The paying account became a card: the new rows are refused, in words.

        The account-type door has no refusal for the SOURCE of a due-date
        repeat, so a definition can stand whose new rows the transfer service
        will not write.  The terms stay as they were, and so do the rows.
        """
        with app.app_context():
            card, template = _card_with_payment(seed_user)
            source = db.session.get(Account, template.newest_from_account_id)
            source.account_type_id = db.session.query(AccountType).filter_by(
                name="Credit Card",
            ).one().id
            db.session.commit()

            response = auth_client.post(
                f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
            )

            assert response.status_code == 422
            form = html.unescape(terms_form(response.text))
            assert "Nothing was saved. Could not move this card's payments: " in form
            assert {
                name: text for name, text in emitted_form(form).items()
                if name in _DUE_ON_20_FORM
            } == _DUE_ON_20_FORM
            assert _due_days(card) == [(TERMS_FROM, 27)]
            assert _live_dates(template) == DUE_ON_THE_27TH
