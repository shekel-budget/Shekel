"""
Shekel Budget App -- an answered row takes the whole edit, not its price alone

Plan step **credit_card:CC-6**, its task#4809, part 2 (finding#2849;
ruling#4598 and **ruling#4961**).

**The failing control.**  A save that changes a recurring item's price stops to ask about
each row its owner changed by hand or deleted.  The answers were applied AFTER the save's
regeneration, which had skipped every such row, so a row answered "Follow the template"
took the new price and nothing else of the edit: where the edit moved the dates, the old
date's row stood beside the new one, two payments for one month, and a new name, category
or destination never reached it.

**The money unless a case says otherwise.**  Paydays are Jan 2 and every two weeks after;
today is Jan 10.  Checking opens at $1,000.00.  One payment a month from Feb 3, edited to
$250.00 on the 10th, so at the end of March checking has paid Feb 10 and Mar 10:
1,000 - 250 - 250 = $500.00.  A Mar 3 payment left beside them made it $250.00.  Every save
posts what its page renders.
"""

import html
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext, balance_at
from app.services.recurrence import ClosesOn
from app.services.recurring_definition import resolved_definition
from app.services.use_the_template import PassAhead
from tests._card_terms import a_visa
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    monthly_bill,
    monthly_transfer,
    price_read_at,
    row_answering,
    schedule_of,
)
from tests._statement_forms import form_fields
from tests._test_helpers import (
    bind_rule_to_loan,
    create_loan_account,
    LoanSpec,
    make_loan_payment_template,
    month_brought_back,
    restate_account_opening,
)
from tests._typed_balances import true_up_card
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._notices import LEFT_IN_PLACE
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_JAN_2 = date(2026, 1, 2)
_JAN_10 = date(2026, 1, 10)
_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_3 = date(2026, 2, 3)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_26 = date(2026, 2, 26)
_MAR_3 = date(2026, 3, 3)
_MAR_5 = date(2026, 3, 5)
_MAR_7 = date(2026, 3, 7)
_MAR_10 = date(2026, 3, 10)
_MAR_31 = date(2026, 3, 31)
_APR_3 = date(2026, 4, 3)
_INSTALLMENTS = [date(2026, 2, 15), date(2026, 3, 15), date(2026, 4, 15)]
_ON_THE_10TH = [_FEB_10, _MAR_10, date(2026, 4, 10), date(2026, 5, 10)]


@pytest.fixture(name="on_jan_10")
def _on_jan_10():
    """Today is Jan 10, inside the owner's first paycheck and before every row."""
    with held_at(_JAN_10):
        yield


@pytest.fixture(name="on_feb_1")
def _on_feb_1():
    """Today is Feb 1, ahead of the loan's first installment."""
    with held_at(_FEB_1):
        yield


@pytest.fixture(name="on_mar_7")
def _on_mar_7():
    """Today is Mar 7, inside Feb 27's paycheck: Mar 3's row is unpaid and still in reach."""
    with held_at(_MAR_7):
        yield


@pytest.fixture(name="on_feb_14")
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck and after Jan 30's has ended."""
    with held_at(_FEB_14):
        yield


def _paying(seed_user, kind):
    """A $200.00 *kind*, ``"transfer"`` (to savings) or ``"bill"``, monthly from Feb 3."""
    if kind == "transfer":
        return monthly_transfer(seed_user, empty_savings(seed_user), _FEB_3)
    return monthly_bill(seed_user, seed_user["account"], _FEB_3, price="200.00")


def _paying_off_a_loan(seed_user):
    """$1,200.00 at 3% from Jan 15, $402.00 typed for the 15th: three payments clear it."""
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Closes In April", principal=Decimal("1200.00"), rate=Decimal("0.03000"), term=3,
            origination_date=date(2026, 1, 15), payment_day=15,
        ),
    )
    template = make_loan_payment_template(
        db.session, seed_user, loan, amount="402.00", derive_from_loan=False,
        cadence=MONTHLY, fires_on_day=15,
    )
    bind_rule_to_loan(template.recurrence_rule, loan.id)
    db.session.commit()
    transfer_recurrence.generate_for_template(
        template, schedule_of(template.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return template


def _stops_on(template):
    """The day the loan *template* pays off stops it, on a fresh pass."""
    closing = resolved_definition(
        template, BalanceContext.build(template.user_id),
    ).closing
    return closing.derived


def _type_over(client, row, figure, **typed):
    """Type *figure* over *row*'s amount in its popover."""
    field = "amount" if isinstance(row, Transfer) else "estimated_amount"
    response = _save(client, row, **{field: figure}, **typed)
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)
    assert row.is_override is True


def _url(template):
    """The door *template*'s edit form posts to."""
    kind = "transfers" if isinstance(template, TransferTemplate) else "templates"
    return f"/{kind}/{template.id}"


def _answered(client, template, answers, **typed):
    """Save the edit, answer the page it stops on, and return the page that lands.

    *answers* is ``{control name: "use" | "keep"}``, each a control the page must render.
    """
    url = _url(template)
    asked = form_fields(post_edit(client, template, **typed).data.decode(), url)
    assert set(answers) <= set(dict(asked)), "the page did not ask that question"
    payload = [pair for pair in asked if pair[0] not in answers]
    payload.extend(answers.items())
    response = client.post(url, data=MultiDict(payload), follow_redirects=True)
    assert response.status_code == 200
    db.session.expire_all()
    return " ".join(html.unescape(response.data.decode()).split())


def _follow(row):
    """The "Follow the template" answer for *row*."""
    return {f"conflict_decision_{row.id}": "use"}


def _checking(seed_user, day, as_of=_JAN_10):
    """Checking's balance at the end of *day*, read on *as_of*."""
    return balance_at(
        seed_user["account"],
        BalanceContext.build(seed_user["user"].id, as_of=as_of), day,
    )


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
@pytest.mark.parametrize("kind", ["transfer", "bill"])
class TestTheDatesMoved:
    """The month the row answered is paid once, on its new date."""

    def test_a_typed_over_row_followed_leaves_one_payment(
        self, auth_client, seed_user, kind,
    ):
        """finding#2849: Mar 3 typed to $300.00, followed, is replaced by Mar 10."""
        template = _paying(seed_user, kind)
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00")

        _answered(
            auth_client, template, _follow(row), amount="250.00", starts_on="2026-02-10",
        )

        assert _live_dates(template) == _ON_THE_10TH
        assert _checking(seed_user, _MAR_31) == Decimal("500.00")

    def test_a_deleted_month_brought_back_leaves_one_payment(
        self, auth_client, seed_user, kind,
    ):
        """Mar 3 deleted, then the 10th typed: March is not owed, and comes back as Mar 10's."""
        template = _paying(seed_user, kind)
        delete_by_its_popover(auth_client, row_answering(template, _MAR_3))
        save_edit(auth_client, template, amount="250.00", starts_on="2026-02-10")
        assert _live_dates(template) == [day for day in _ON_THE_10TH if day.month != 3]

        month_brought_back(template, date(2026, 3, 10))

        assert _live_dates(template) == _ON_THE_10TH
        assert _checking(seed_user, _MAR_31) == Decimal("500.00")

    def test_a_noted_row_followed_moves_with_its_note_at_the_new_price(
        self, auth_client, seed_user, kind,
    ):
        """The note is the owner's and belongs to March's bill, which is now due Mar 10.

        ruling#5682: what was done to an occurrence goes with it when its date moves.  Until
        then the row stayed on Mar 3 (ruling#4961) beside a second March bill on Mar 10, and
        March sent $500.00.  Paid once, checking ends March at 1,000 - 250 - 250 = $500.00.
        """
        template = _paying(seed_user, kind)
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00", notes="call them")

        page = _answered(
            auth_client, template, _follow(row), amount="250.00", starts_on="2026-02-10",
        )

        moved = row_answering(template, _MAR_10)
        assert (moved.id, moved.is_override, moved.notes) == (row.id, False, "call them")
        assert price_read_at(moved, _JAN_10) == Decimal("250.00")
        assert _live_dates(template) == _ON_THE_10TH
        assert _checking(seed_user, _MAR_31) == Decimal("500.00")
        # Nothing was left behind, so the page does not say something was.
        assert LEFT_IN_PLACE not in page


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
class TestEverythingElseTheEditChanged:
    """A followed row whose date stands is brought into line as any other row is."""

    def test_a_transfer_takes_its_name_category_and_destination(
        self, auth_client, seed_user,
    ):
        """Mar 3 typed to $300.00, followed and moved: $250.00 to the new savings, renamed.

        Whether it moves is a question of its own (task#6540).
        """
        template = _paying(seed_user, "transfer")
        other = empty_savings(seed_user, "Holiday")
        category = seed_user["categories"]["Rent"]
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00")

        _answered(
            auth_client, template, {**_follow(row), f"conflict_account_{row.id}": "use"},
            amount="250.00", name="Holiday money",
            to_account_id=str(other.id), category_id=str(category.id),
        )

        kept = row_answering(template, _MAR_3)
        assert (kept.id, kept.is_override) == (row.id, False)
        assert (kept.name, kept.to_account_id, kept.category_id) == (
            "Holiday money", other.id, category.id,
        )
        assert price_read_at(kept, _JAN_10) == Decimal("250.00")
        # Feb 3 and Mar 3 both reach the new account: 250 + 250.
        assert balance_at(
            other, BalanceContext.build(seed_user["user"].id, as_of=_JAN_10), _MAR_31,
        ) == Decimal("500.00")

    def test_a_bill_takes_its_name_and_category(self, auth_client, seed_user):
        """The same for a bill, whose row is named and filed by its bill."""
        template = _paying(seed_user, "bill")
        category = seed_user["categories"]["Groceries"]
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00")

        _answered(
            auth_client, template, _follow(row), amount="250.00", name="Films",
            category_id=str(category.id),
        )

        kept = row_answering(template, _MAR_3)
        assert (kept.id, kept.is_override, kept.name, kept.category_id) == (
            row.id, False, "Films", category.id,
        )
        assert price_read_at(kept, _JAN_10) == Decimal("250.00")


class TestARowItsOwnerPutSomewhere:
    """A row kept on its old account, or moved on a card, is held there while it has a place."""

    @pytest.mark.usefixtures("on_jan_10", "seed_periods")
    @pytest.mark.parametrize("dates_moved", [False, True])
    def test_a_bills_row_kept_on_its_old_account(
        self, auth_client, seed_user, dates_moved,
    ):
        """"Keep on Checking" with "Follow": held there at $250.00, its date moved or not.

        With the dates moved, March's bill is the same row, now due Mar 10, and it is on
        checking because its owner said so (ruling#5682: what was done to an occurrence
        goes with it).  Every other row is on savings either way, so checking ends March at
        1,000 - 250 = $750.00.
        """
        template = _paying(seed_user, "bill")
        savings = empty_savings(seed_user)
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00")
        moved = {"starts_on": "2026-02-10"} if dates_moved else {}

        _answered(
            auth_client, template,
            {**_follow(row), f"conflict_account_{row.id}": "keep"},
            amount="250.00", account_id=str(savings.id), **moved,
        )

        if dates_moved:
            assert _live_dates(template) == _ON_THE_10TH
        kept = row_answering(template, _MAR_10 if dates_moved else _MAR_3)
        assert (kept.id, kept.account_id, kept.is_override) == (
            row.id, seed_user["account"].id, True,
        )
        assert price_read_at(kept, _JAN_10) == Decimal("250.00")
        assert _checking(seed_user, _MAR_31) == Decimal("750.00")

    @pytest.mark.usefixtures("on_mar_7", "seed_periods")
    def test_a_row_the_new_accounts_books_hold(self, auth_client, seed_user):
        """The new account opens Mar 5, after Mar 3; March's bill moves to Mar 10 with it.

        Where it is due once the save has moved it is after those books opened, so the page
        offers to move it (ruling#5682), and March is paid once, from the new account.
        """
        template = monthly_bill(seed_user, seed_user["account"], _MAR_3, price="200.00")
        later = _account_opened_on(seed_user, "Later", _MAR_5)
        row = row_answering(template, _MAR_3)
        _type_over(auth_client, row, "300.00")

        _answered(
            auth_client, template,
            {**_follow(row), f"conflict_account_{row.id}": "use"},
            amount="250.00", account_id=str(later.id), starts_on="2026-03-10",
        )

        assert _live_dates(template) == _ON_THE_10TH[1:]
        assert _checking(seed_user, _MAR_31, _MAR_7) == Decimal("1000.00")

    @pytest.mark.usefixtures("on_mar_7", "seed_periods")
    def test_a_date_the_books_drop_still_stands(self, seed_user):
        """Asked of the act itself: the bill is on books opened Mar 5, its Mar 3 row is not.

        The rule still names Mar 3 and those books alone drop it, so the row keeps its hold
        and its place on checking.  Both edit doors refuse a save that would leave this.
        """
        template = monthly_bill(seed_user, seed_user["account"], _MAR_3, price="200.00")
        row = row_answering(template, _MAR_3)
        row.is_override = True
        template.newest_account_id = _account_opened_on(seed_user, "Later", _MAR_5).id
        db.session.commit()

        recurrence_engine.resolve_conflicts(
            [row.id], "update", BalanceContext.build(template.user_id),
            PassAhead(_MAR_7),
        )
        db.session.commit()

        assert (row.is_override, row.account_id) == (True, seed_user["account"].id)

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_leftover_kept_on_its_old_account(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 30's bill, moved unpaid into Feb 13's paycheck and typed over, its own over.

        The bill goes to savings, on the 10th, at $120.00.  No pass deletes a row left over
        from an ended paycheck (ruling#4960), so this one stays at $100.00, its price
        on Jan 30, and on checking where its owner kept it, through a later rename too.
        """
        template = monthly_bill(seed_user, seed_user["account"], _JAN_30)
        savings = empty_savings(seed_user)
        row = _move(auth_client, row_answering(template, _JAN_30), seed_periods[3])
        _type_over(auth_client, row, "130.00")

        _answered(
            auth_client, template,
            {**_follow(row), f"conflict_account_{row.id}": "keep"},
            amount="120.00", account_id=str(savings.id), starts_on="2026-03-10",
        )
        post_edit(auth_client, template, name="Renamed")

        db.session.expire_all()
        kept = row_answering(template, _JAN_30)
        assert (kept.id, kept.account_id, kept.pay_period_id, kept.is_override) == (
            row.id, seed_user["account"].id, seed_periods[3].id, True,
        )
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert _checking(seed_user, _MAR_31, _FEB_14) == Decimal("900.00")

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_leftover_moved_on_a_card(self, auth_client, seed_user, seed_periods):
        """Jan 30's $100.00 charge, moved to Feb 13's paycheck and typed as charged Feb 13.

        Typed over at $130.00 too, and followed.  The card is trued up at $0.00 on Feb 10,
        so it owes the $100.00 from Feb 13.
        Followed with the dates moved, the charge keeps its typed date: put back on Jan 30
        it would be inside the true-up, and the card would owe it nowhere.
        """
        card = a_visa(seed_user)
        template = monthly_bill(seed_user, card, _JAN_30)
        true_up_card(card, "0.00", _FEB_10)
        row = _move(auth_client, row_answering(template, _JAN_30), seed_periods[3])
        assert _save(auth_client, row, due_date=_FEB_13.isoformat()).status_code == 200
        _type_over(auth_client, row, "130.00")

        # The box opens on Feb 28, "the 30th", which a browser clears with the date typed.
        _answered(
            auth_client, template, _follow(row), amount="120.00", starts_on="2026-03-10",
            repeats_on="",
        )

        kept = row_answering(template, _JAN_30)
        assert (kept.id, kept.due_date, kept.pay_period_id, kept.is_override) == (
            row.id, _FEB_13, seed_periods[3].id, True,
        )
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert balance_at(
            card, BalanceContext.build(seed_user["user"].id, as_of=_FEB_14), _FEB_26,
        ) == Decimal("-100.00")


class TestThePassReadsWhatTheAnswersWrote:
    """The regeneration opens a read pass of its own, after the answers are written."""

    @pytest.mark.usefixtures("on_feb_1", "seed_periods")
    def test_a_followed_loan_payment_moves_the_payoff_back(self, auth_client, seed_user):
        """$1,200.00 at 3%, $402.00 on the 15th: Feb, Mar and Apr clear it.

        Feb typed to $900.00 leaves 1,200 + 3 - 900 = $303.00, which March's clears, so the
        payment stops at Mar 15.  Followed at $405.00 it leaves $798.00 and March $395.00, so
        April's payment is owed again.  Read before the answer, the payoff is still March
        and the pass deletes it.
        """
        paying = _paying_off_a_loan(seed_user)
        assert _live_dates(paying) == _INSTALLMENTS
        row = row_answering(paying, _INSTALLMENTS[0])
        _type_over(auth_client, row, "900.00")
        assert _stops_on(paying) == ClosesOn(on=_INSTALLMENTS[1])

        _answered(auth_client, paying, _follow(row), amount="405.00")

        assert _live_dates(paying) == _INSTALLMENTS
        assert price_read_at(row_answering(paying, _INSTALLMENTS[0]), _FEB_1) == Decimal("405.00")
        assert _stops_on(paying) == ClosesOn(on=_INSTALLMENTS[2])


class TestARefusedSaveUndoesTheAnswers:
    """The refusal is asked of the rows as the answers leave them, and takes them back."""

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_followed_row_the_new_account_would_count_twice_stays_where_it_is(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 30's $200.00 to savings, typed over in Feb 13's paycheck; the transfer moves.

        It goes to an account opened Feb 10, on the 10th from March.  Left over from an ended
        paycheck the row stays on Jan 30, inside the new account's opening, and would be
        counted there twice.  So the page offers no move and says why, and followed for its
        amount it is $200.00 again, Jan 30's price, still to savings and still held there.
        Until task#6540 following it sent it with its transfer, and the save was refused.
        """
        savings = empty_savings(seed_user)
        template = monthly_transfer(seed_user, savings, _JAN_30)
        row = _move(auth_client, row_answering(template, _JAN_30), seed_periods[3])
        _type_over(auth_client, row, "210.00")
        later = _account_opened_on(seed_user, "Later", _FEB_10)
        edit = {
            "amount": "250.00", "to_account_id": str(later.id), "starts_on": "2026-03-10",
        }

        asked = " ".join(html.unescape(
            post_edit(auth_client, template, **edit).data.decode(),
        ).split())
        assert (
            "Stays on Checking → Savings: Later's books open Feb 10, 2026, "
            "so moving it there would count it twice."
        ) in asked
        assert f"conflict_account_{row.id}" not in asked
        page = _answered(auth_client, template, _follow(row), **edit)

        assert "This change cannot be saved" not in page
        kept = row_answering(template, _JAN_30)
        assert (kept.id, kept.to_account_id, kept.is_override) == (
            row.id, savings.id, True,
        )
        assert price_read_at(kept, _FEB_14) == Decimal("200.00")
        assert template.newest_to_account_id == later.id

    @pytest.mark.usefixtures("on_mar_7", "seed_periods")
    def test_the_rows_stay_as_they_were_and_nothing_else_is_said(
        self, auth_client, seed_user,
    ):
        """The bill is moving to savings when savings' opening is restated to Mar 5.

        The page was rendered before the restatement, so its Apply reaches the refusal, of
        Feb 3's unpaid row, with its answer applied: Apr 3, typed to $300.00, followed and
        moved to savings.  It goes back.
        """
        template = _paying(seed_user, "bill")
        savings = empty_savings(seed_user)
        typed = row_answering(template, _APR_3)
        _type_over(auth_client, typed, "300.00")
        url = _url(template)
        asked = form_fields(post_edit(
            auth_client, template, amount="250.00", account_id=str(savings.id),
        ).data.decode(), url)
        restate_account_opening(db.session, savings, _MAR_5)
        db.session.commit()

        answers = {
            **_follow(typed), f"conflict_account_{typed.id}": "use",
        }
        assert set(answers) <= set(dict(asked)), "the page did not ask that question"
        payload = [pair for pair in asked if pair[0] not in answers]
        payload.extend(answers.items())
        page = auth_client.post(
            url, data=MultiDict(payload), follow_redirects=True,
        ).data.decode()

        assert "This change cannot be saved" in page
        assert LEFT_IN_PLACE not in page
        db.session.expire_all()
        checking_id = seed_user["account"].id
        assert (typed.is_override, typed.account_id) == (True, checking_id)
        assert price_read_at(typed, _MAR_7) == Decimal("300.00")
        assert template.newest_account_id == checking_id
