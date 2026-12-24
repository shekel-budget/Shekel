"""``tests/figures/expect.py`` run as the runner runs it: by path, as a child, on a real copy.

It applies one module of :mod:`tests.figures.moves` to a reading, handing it the records the
reading was taken from.
"""

import json
import runpy
import subprocess
import sys
from datetime import timedelta
from decimal import Decimal

import pytest

from app.services import (
    carry_forward_service,
    cash_anchor_service,
    transaction_service,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from app.services.statement_match import accept_match
from tests._cards import add_card, add_savings
from tests._events import paid
from tests._production_child import production_env
from tests._repo_root import REPO_ROOT
from tests._test_helpers import (
    add_entry,
    add_txn,
    an_entered_day,
    create_account_of_type,
    create_transfer,
    generate_row_of,
    make_expense_template,
    typed,
)
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are the one way a
# test stages a bank line, a scope and an accepted act as the app does.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
)
from tools.ci.exit_status import NOTHING_MEASURED

_MODULES = REPO_ROOT / "tests" / "figures" / "moves"

#: The groceries row ends 5.00 higher, found by the plan's own name in the records.
_MOVES = """
from decimal import Decimal
from tests.figures.names import figure_name, figure_text, plan_name


def expected(figures, records):
    (row,), = records.execute(
        "SELECT id FROM budget.transactions WHERE name = 'Weekly shop'").fetchall()
    name = figure_name("plan", plan_name(row), "spent")
    return {**figures, name: figure_text(Decimal(figures[name]) + 5)}
"""

_WRITES = """
def expected(figures, records):
    records.execute("UPDATE budget.transactions SET name = 'Moved'")
    return figures
"""


def _expect(db, tmp_path, module, figures):
    """Ask *module* what the reading *figures* becomes; the finished process, and its file."""
    (tmp_path / "moves.py").write_text(module, encoding="utf-8")
    (tmp_path / "reading.json").write_text(json.dumps(figures), encoding="utf-8")
    written = tmp_path / "expected.json"
    done = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / "tests" / "figures" / "expect.py"),
            *(str(tmp_path / name) for name in ("moves.py", "reading.json")), str(written),
        ],
        env=production_env(db.engine.url.render_as_string(hide_password=False)),
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=25, check=False,
    )
    return done, written


def test_the_whole_reading_is_written_as_the_module_says_it_becomes(db, world, tmp_path):
    """40.00 spent becomes 45.00, by the row the records name; the other figure stays."""
    spent = f"plan/row-{world.groceries}/spent"
    done, written = _expect(db, tmp_path, _MOVES, {spent: "40.00", "balance/1/x": "610.00"})
    assert done.returncode == 0, done.stderr
    assert written.read_text(encoding="utf-8") == (
        '{\n"balance/1/x": "610.00",\n' f'"{spent}": "45.00"\n' "}")


@pytest.mark.usefixtures("world")
@pytest.mark.parametrize("module, why", [
    (_WRITES, "cannot execute UPDATE in a read-only transaction"),
    ("def otherwise():\n    pass\n", "KeyError: 'expected'"),
    ("from decimal import Decimal\n\n\ndef expected(figures, records):\n"
     "    return {'a': Decimal('5.00')}\n", "Decimal is not JSON serializable"),
], ids=["it writes to the records", "it holds no such function", "an amount not written as text"])
def test_a_module_that_cannot_answer_ends_the_run_and_writes_nothing(db, tmp_path, module, why):
    """Exit 2, the reason on stderr."""
    done, written = _expect(db, tmp_path, module, {"a": "1.00"})
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert why in done.stderr
    assert not written.exists()


def _offer(name, amount, kind, is_income):
    """The figures of one settle offer that say its amount and which way it goes."""
    return {
        f"{name}/settle/amount": amount, f"{name}/settle/kind": kind,
        f"{name}/settle/is_income": str(is_income),
    }


def test_a_card_names_its_charges(db, seed_user, world, tmp_path):
    """The same four offers on checking and on a card, by step#4572's module.

    An 800.00 bill and a 60.00 envelope go out, a 250.00 transfer and a 15.00 row come in.
    Checking pays 800 + 60 = 860.00 in 2 payments and takes in 250 + 15 = 265.00 in 2 deposits.
    The card is charged the 860.00, paid the 250.00 and refunded the 15.00.  Savings' empty list
    says no total, and what was bought on the card stays as it is.
    """
    card = add_card(seed_user).id
    db.session.commit()
    offers = {
        name: value for account in (world.checking, card) for name, value in {
            **_offer(f"outstanding/{account}/row-1", "800.00", "BILL", False),
            **_offer(f"outstanding/{account}/row-2", "60.00", "ENVELOPE", False),
            **_offer(f"outstanding/{account}/transfer-3-on-{account}", "250.00", "TRANSFER", True),
            **_offer(f"outstanding/{account}/row-4", "15.00", "DEPOSIT", True),
        }.items()
    }
    kept = {
        **offers, "balance/1/x": "610.00",
        **{f"outstanding/{account}/purchase_count": "1" for account in (card, world.savings)},
        f"outstanding/{card}/row-2/bought/2026-12-01": "60.00",
    }
    by_direction = {
        f"outstanding/{account}/{total}": value
        for account, values in (
            (world.checking, ("2", "860.00", "2", "265.00")),
            (card, ("2", "860.00", "2", "265.00")),
            (world.savings, ("0", "0.00", "0", "0.00")),
        )
        for total, value in zip(
            ("payment_count", "payment_total", "deposit_count", "deposit_total"), values,
        )
    }
    module = _MODULES / "a_card_names_its_charges.py"

    done, written = _expect(
        db, tmp_path, module.read_text(encoding="utf-8"), {**kept, **by_direction},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept,
        **{
            f"outstanding/{account}/settles/{noun}/{part}": value
            for account, noun, count, total in (
                (world.checking, "PAYMENT", "2", "860.00"),
                (world.checking, "DEPOSIT", "2", "265.00"),
                (card, "CHARGE", "2", "860.00"),
                (card, "PAYMENT", "1", "250.00"),
                (card, "REFUND", "1", "15.00"),
            )
            for part, value in (("count", count), ("total", total))
        },
    }


_OPENS = _MODULES / "a_paid_page_opens_on_its_payment.py"


def _opens(db, tmp_path, pages, kept):
    """Ask step#6229's module what *pages*, each what one said, become; *kept* must stay."""
    done, written = _expect(
        db, tmp_path, _OPENS.read_text(encoding="utf-8"), {**kept, **pages},
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    assert {name: said.pop(name) for name in kept} == kept
    return said


def _matched_line(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    db, seed_user, account, day, amount, words, **parents,
):
    """Commit a line of *amount* the bank words as *words*, matched to the parent named.

    Pylint: ``too-many-arguments`` (6/5), ``too-many-positional-arguments`` (6/5) -- the
    session, the owner, and the four facts of a bank line.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount, posted_on=day, description=words,
    )
    db.session.commit()
    scope = a_scope(seed_user, account)
    accept_match(a_submission(scope, lines=[line], **parents), scope)
    db.session.commit()


@pytest.mark.parametrize("on_a_card, before, after", [
    (False,
     "115.00, 115.00, 120.00, 0.00, -120.00, -120.00, 120.00, -120.00",
     "120.00, 115.00, 120.00, 120.00, 120.00, 0.00, 115.00, 120.00, -120.00"),
    (True,
     "-120.00, 115.00, 115.00, 120.00, 120.00, -120.00",
     "120.00, 115.00, 120.00, 120.00, 120.00, 115.00, 120.00, -120.00"),
], ids=["from checking", "put on a card"])
def test_a_paid_bills_page_opens_on_its_payment(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    db, seed_user, seed_periods_today, tmp_path, on_a_card, before, after,
):
    """Electric, planned 115.00 and paid 120.00, matched to the bank's -120.00.

    Pylint: ``too-many-arguments`` (7/5), ``too-many-positional-arguments`` (7/5) -- four
    fixtures and the three facts of a case.

    Undo asks about the 120.00, the 115.00 it goes back to and the 120.00 line; the box holds
    120.00, its line is 120.00 and, from checking alone, 0.00 unmatches it; the plan is 115.00;
    the delete question names the 120.00 and the -120.00, as it did.
    """
    period = seed_periods_today[4]
    account = add_card(seed_user) if on_a_card else seed_user["account"]
    row = add_txn(
        db.session, seed_user, period, "Electric", Decimal("115.00"), due_date=period.start_date,
    )
    db.session.commit()
    if on_a_card:
        transaction_service.mark_as_credit(row, day=period.start_date)
        db.session.commit()
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(figure=typed(Decimal("120.00"))),
        )
    else:
        paid(row, on=period.start_date, amount=Decimal("120.00"))
    db.session.commit()
    _matched_line(
        db, seed_user, account, period.start_date, "-120.00", "POWER CO", transactions=[row],
    )
    page = f"page/transactions/row-{row.id}/full-edit"

    said = _opens(db, tmp_path, {page: before}, {
        f"plan/row-{row.id}/budgeted": "115.00", "balance/1/x": "610.00",
        "page/grid": "115.00, 120.00",
    })

    assert said == {page: after}


def test_a_paid_bills_page_names_a_line_other_items_keep(
    db, seed_user, seed_periods_today, tmp_path,
):
    """Hotel, planned 115.00 and paid 120.00, and Parking, 30.00, are one bank line of -150.00.

    Each page asks about its own payment and plan, then the 150.00 that stays matched to the
    other; its box holds its payment, under it the 150.00 and the 0.00 that takes it out of the
    match; then its plan.  The delete question named no bank line, and still names none.
    """
    period = seed_periods_today[4]
    hotel, parking = (
        add_txn(db.session, seed_user, period, name, Decimal(planned), due_date=period.start_date)
        for name, planned in (("Hotel", "115.00"), ("Parking", "30.00"))
    )
    db.session.commit()
    paid(hotel, on=period.start_date, amount=Decimal("120.00"))
    paid(parking, on=period.start_date, amount=Decimal("30.00"))
    db.session.commit()
    _matched_line(
        db, seed_user, seed_user["account"], period.start_date, "-150.00", "HOTEL",
        transactions=[hotel, parking],
    )
    of_hotel, of_parking = (
        f"page/transactions/row-{row.id}/full-edit" for row in (hotel, parking)
    )

    said = _opens(db, tmp_path, {
        of_hotel: "115.00, 115.00, 120.00, 120.00", of_parking: "30.00, 30.00, 30.00, 30.00",
    }, {
        f"plan/row-{hotel.id}/budgeted": "115.00", f"plan/row-{parking.id}/budgeted": "30.00",
    })

    assert said == {
        of_hotel: "120.00, 115.00, 150.00, 120.00, 150.00, 0.00, 115.00, 120.00",
        of_parking: "30.00, 30.00, 150.00, 30.00, 150.00, 0.00, 30.00, 30.00",
    }


@pytest.mark.parametrize("later_is_paid", [False, True])
def test_a_paid_envelopes_page_says_what_it_holds_back(
    db, seed_user, seed_periods_today, tmp_path, later_is_paid,
):
    """Food of 100.00 spends 60.00 and carries 40.00 into the next, which spends 50.00.

    While the next is open, reopening the first holds its 40.00 back again and takes 40.00 out of
    the next.  Once the next is paid the first cannot be reopened, so its page asks nothing; the
    next, planned at 100.00 with the 40.00 carried in, would hold back 140 - 50 = 90.00.
    """
    first, later = seed_periods_today[3], seed_periods_today[4]
    food = make_expense_template(
        db.session, seed_user, amount="100.00", name="Food", category_key="Groceries",
        is_envelope=True,
    )
    closed, following = generate_row_of(food, first), generate_row_of(food, later)
    add_entry(db.session, seed_user, closed, Decimal("60.00"), first.start_date)
    db.session.commit()
    carry_forward_service.carry_forward_unpaid(
        first.id, later.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    add_entry(db.session, seed_user, following, Decimal("50.00"), later.start_date)
    db.session.commit()
    pages = {f"page/transactions/row-{closed.id}/full-edit": (
        "100.00, 100.00, 60.00, -60.00" if later_is_paid
        else "100.00, 100.00, 40.00, 60.00, 40.00, -60.00")}
    after = {f"page/transactions/row-{closed.id}/full-edit": (
        "100.00, 60.00, -60.00" if later_is_paid
        else "40.00, 40.00, 100.00, 60.00, 40.00, -60.00")}
    kept = {
        f"plan/row-{closed.id}/budgeted": "100.00", f"plan/row-{closed.id}/left": "40.00",
        f"plan/row-{following.id}/budgeted": "140.00", f"plan/row-{following.id}/left": "90.00",
        f"plan/row-{following.id}/carried-from-row-{closed.id}": "40.00",
    }
    page = f"page/transactions/row-{following.id}/full-edit"
    if later_is_paid:
        transaction_service.settle_transaction(following)
        db.session.commit()
        pages[page] = "100.00, 40.00, 100.00, 50.00, -50.00"
        after[page] = "90.00, 100.00, 40.00, 50.00, -50.00"
    else:
        kept[page] = "140.00, 100.00, 40.00"

    assert _opens(db, tmp_path, pages, kept) == after


def test_a_paid_transfers_page_opens_on_its_payment(db, seed_user, seed_periods_today, tmp_path):
    """500.00 to savings, matched on checking to a line the bank words with a number in it.

    Undo asks about the 500.00 and its line; the box holds 500.00, and beside it is the balance
    of 800.00 the page asks about; then the line, the 0.00 that unmatches it and the plan.
    """
    period = seed_periods_today[4]
    savings = add_savings(seed_user, observed_on=seed_periods_today[0].start_date)
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, period, Decimal("500.00"),
        due_date=period.start_date,
    )
    db.session.commit()
    day = an_entered_day(period.start_date)
    transfer_service.settle_transfer(xfer.id, xfer.user_id, side_days=tuple(
        transfer_service.SideDay(account, day)
        for account in (xfer.from_account_id, xfer.to_account_id)
    ))
    db.session.commit()
    _matched_line(
        db, seed_user, seed_user["account"], period.start_date, "-500.00", "ACH 20.36",
        transfers=[xfer],
    )
    page = f"page/transfers/transfer-{xfer.id}/full-edit"

    said = _opens(
        db, tmp_path,
        {page: "500.00, 500.00, 500.00, 0.00, 20.36, -500.00, 800.00"},
        {f"plan/transfer-{xfer.id}-on-{xfer.from_account_id}/budgeted": "500.00"},
    )

    assert said == {page: "500.00, 500.00, 500.00, 800.00, 500.00, 0.00, 500.00"}


def test_a_paid_card_payments_page_asks_about_the_balance(
    db, seed_user, seed_periods_today, tmp_path,
):
    """300.00 is typed for the card: step#6528's module puts it on the pages that now ask.

    120.00 paid by that day, planned at 100.00: the 300.00 goes after what Undo asks (the 120.00
    and its bank lines) and the box's 120.00, whether the payment has two lines, one or none.
    What stays: a payoff that asks already, a payment the card counts the day after the balance,
    one into savings, and one still unpaid.
    """
    read_on = seed_periods_today[3].start_date
    opened_on = seed_periods_today[0].start_date
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("0.00"), observed_on=opened_on,
    )
    savings = add_savings(seed_user, observed_on=opened_on)

    # Each in a paycheck of its own: two alike in one are refused as the same transfer.
    paychecks = iter(seed_periods_today)

    def page_of(account, day):
        """The page of 120.00 paid into *account* on *day*, or still unpaid where it is None."""
        xfer = create_transfer(
            seed_user, seed_user["account"], account, next(paychecks), Decimal("100.00"),
            due_date=read_on,
        )
        db.session.commit()
        if day is not None:
            transfer_service.settle_transfer(
                xfer.id, xfer.user_id, submitted=typed(Decimal("120.00")),
                side_days=tuple(
                    transfer_service.SideDay(side, an_entered_day(day))
                    for side in (xfer.from_account_id, xfer.to_account_id)),
            )
            db.session.commit()
        return f"page/transfers/transfer-{xfer.id}/full-edit"

    moves = {
        page_of(card, read_on): (
            "120.00, 120.00, 120.00, 120.00, 120.00, 120.00, 0.00, 100.00",
            "120.00, 120.00, 120.00, 120.00, 300.00, 120.00, 120.00, 0.00, 100.00"),
        page_of(card, read_on - timedelta(days=1)): (
            "120.00, 120.00, 120.00, 120.00, 0.00, 100.00",
            "120.00, 120.00, 120.00, 300.00, 120.00, 0.00, 100.00"),
        page_of(card, read_on - timedelta(days=2)): (
            "120.00, 120.00, 100.00", "120.00, 120.00, 300.00, 100.00"),
    }
    kept = {
        page_of(card, read_on): "120.00, 120.00, 300.00, 100.00",
        page_of(card, read_on + timedelta(days=1)): "120.00, 120.00, 100.00",
        page_of(savings, read_on): "120.00, 120.00, 100.00",
        "balance/1/x": "610.00",
    }
    cash_anchor_service.apply_anchor_true_up(
        account=card, new_balance=Decimal("-300.00"), observed_on=read_on)
    kept[page_of(card, None)] = "100.00, 100.00, 100.00"
    module = _MODULES / "a_paid_card_payment_asks_about_the_balance.py"

    done, written = _expect(
        db, tmp_path, module.read_text(encoding="utf-8"),
        {**kept, **{page: before for page, (before, _) in moves.items()}},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept, **{page: after for page, (_, after) in moves.items()},
    }


class _BeforeTheStep:
    """The records of a version that let a cancelled item keep its payment, which none can now.

    Row 7, on account 1 and cancelled, kept 43.06; row 8 kept what it was planned at.
    """

    def execute(self, query):
        """Answer the query for payments with those two, and every other with nothing."""
        kept = [(70, 7, None, Decimal("43.06"), 1), (80, 8, None, Decimal("25.00"), 1)]
        return kept if "settled_figure" in query else []


def test_a_cancelled_item_no_longer_says_the_amount_it_kept():
    """Planned 40.00, it had kept 43.06: its own pages say the 40.00 alone, and no other moves.

    Nor does a list's offer say whether its tick closes an envelope.
    """
    before = {
        "plan/row-7/budgeted": "40.00", "plan/row-8/budgeted": "25.00",
        "page/transactions/row-7/cell": "40.00, 43.06, 43.06",
        "page/transactions/row-7/full-edit": "40.00, 40.00, 43.06, 40.00",
        "page/transactions/row-8/cell": "25.00, 25.00", "page/grid": "40.00, 43.06",
        "outstanding/1/row-9/settle/closes_envelope": "True",
        "outstanding/1/row-9/settle/kind": "ENVELOPE",
    }

    after = runpy.run_path(str(_OPENS))["expected"](before, _BeforeTheStep())

    assert after == {
        "plan/row-7/budgeted": "40.00", "plan/row-8/budgeted": "25.00",
        "page/transactions/row-7/cell": "40.00",
        "page/transactions/row-7/full-edit": "40.00, 40.00, 40.00",
        "page/transactions/row-8/cell": "25.00, 25.00", "page/grid": "40.00, 43.06",
        "outstanding/1/row-9/settle/kind": "ENVELOPE",
    }
