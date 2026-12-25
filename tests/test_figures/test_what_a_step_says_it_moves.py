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
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.models.account import AccountAnchorHistory
from app.services import (
    carry_forward_service,
    cash_anchor_service,
    transaction_service,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from app.services.card_terms import set_terms
from app.services.statement_match import accept_match
from tests._card_items import below_the_card_items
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
from tests.test_services.test_due_date_repeat_read_pass import _terms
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


def test_a_card_says_its_interest(db, seed_user, world, tmp_path):
    """One page is new for each account, by step#1247's module, and nothing else moves.

    The card with terms was charged nothing, so its page says no amount.  A card with no terms
    and an account that is no card have none.  An account whose card page was not read gains none.
    """
    card, dormant = add_card(seed_user), add_card(seed_user, "No terms yet")
    db.session.flush()
    set_terms(card.id, card.user_id, None, _terms(due_day=27, days=22))
    db.session.commit()
    kept = {
        "balance/1/x": "610.00",
        f"page/accounts/{card.id}/card": "819.29, 0.00",
        f"page/accounts/{dormant.id}/card": "0.00",
        f"page/accounts/{world.checking}/card": "answered 404",
    }
    module = _MODULES / "a_card_says_its_interest.py"

    done, written = _expect(db, tmp_path, module.read_text(encoding="utf-8"), kept)

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        **kept,
        f"page/accounts/{card.id}/card/interest": "no amount",
        f"page/accounts/{dormant.id}/card/interest": "answered 404",
        f"page/accounts/{world.checking}/card/interest": "answered 404",
    }


_OPENS = _MODULES / "a_paid_page_opens_on_its_payment.py"


def _opens(db, tmp_path, pages, kept):
    """Ask step#6229's module what *pages*, each what one said, become; *kept* must stay.

    It reads the records of the version before that step, which kept a card's
    Cash back item in a table of its own, so it is handed them so.
    """
    with below_the_card_items(db.session):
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


def test_a_paid_card_payments_page_asks_about_the_paying_account(
    db, seed_user, seed_periods_today, tmp_path,
):
    """2,000.00 is typed for checking the day 300.00 is for the card: step#6528's module says both.

    The 2,000.00 comes just after the 300.00, on a page that asked before too.  It is not said of
    a payment sent the day after that balance, nor of one the bank's own line dates before it;
    the same line on the balance's day leaves it open.  Each account's statement states another
    balance for the next day, which nobody typed and no question is about.
    """
    read_on = seed_periods_today[3].start_date
    checking = seed_user["account"]
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=Decimal("0.00"), observed_on=seed_periods_today[0].start_date,
    )
    paychecks = iter(seed_periods_today)

    def page_of(sent, line=False):
        """The page of 120.00 the card had by the balance's day, *sent* from checking."""
        xfer = create_transfer(
            seed_user, checking, card, next(paychecks), Decimal("100.00"), due_date=read_on,
        )
        db.session.commit()
        transfer_service.settle_transfer(
            xfer.id, xfer.user_id, submitted=typed(Decimal("120.00")),
            side_days=(
                transfer_service.SideDay(checking.id, an_entered_day(sent)),
                transfer_service.SideDay(card.id, an_entered_day(read_on)),
            ),
        )
        db.session.commit()
        if line:
            shown = a_bank_line(
                seed_user, an_import(seed_user), amount="-120.00", posted_on=sent,
                description=f"VISA PMT {xfer.id}",
            )
            db.session.commit()
            scope = a_scope(seed_user)
            accept_match(a_submission(scope, lines=[shown], transfers=[xfer]), scope)
            db.session.commit()
        return f"page/transfers/transfer-{xfer.id}/full-edit"

    before = read_on - timedelta(days=1)
    moves = {
        page_of(before): ("120.00, 120.00, 100.00", "120.00, 120.00, 300.00, 2000.00, 100.00"),
        # Asked about the card already, as a payoff's was.
        page_of(before): (
            "120.00, 120.00, 300.00, 100.00", "120.00, 120.00, 300.00, 2000.00, 100.00"),
        page_of(read_on + timedelta(days=1)): (
            "120.00, 120.00, 100.00", "120.00, 120.00, 300.00, 100.00"),
        page_of(before, line=True): (
            "120.00, 120.00, 120.00, 120.00, 0.00, 100.00",
            "120.00, 120.00, 120.00, 300.00, 120.00, 0.00, 100.00"),
        page_of(read_on, line=True): (
            "120.00, 120.00, 120.00, 120.00, 0.00, 100.00",
            "120.00, 120.00, 120.00, 300.00, 2000.00, 120.00, 0.00, 100.00"),
    }
    for account, holds in ((card, "-300.00"), (checking, "2000.00")):
        cash_anchor_service.apply_anchor_true_up(
            account=account, new_balance=Decimal(holds), observed_on=read_on)
        statement = an_import(seed_user, account)
        statement.stated_balance = Decimal("1.00")
        statement.stated_balance_on = read_on + timedelta(days=1)
        db.session.flush()
        db.session.add(AccountAnchorHistory(
            account_id=account.id, anchor_balance=statement.stated_balance,
            observed_on=statement.stated_balance_on, statement_import_id=statement.id,
        ))
    db.session.commit()

    done, written = _expect(
        db, tmp_path,
        (_MODULES / "a_paid_card_payment_asks_about_the_balance.py").read_text(encoding="utf-8"),
        {page: said for page, (said, _) in moves.items()},
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == {
        page: after for page, (_, after) in moves.items()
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


_DRAWN = _MODULES / "a_cancelled_item_is_drawn.py"


def _cancelled(db, seed_user, period, name, amount, **more):
    """Add a one-off called *name*, planned at *amount* in *period* and cancelled."""
    return add_txn(
        db.session, seed_user, period, name, Decimal(amount),
        status_enum=StatusEnum.CANCELLED, **more,
    )


@pytest.fixture(name="grid")
def _grid(db, seed_user, seed_periods_today):
    """A grid of two paychecks, this one and the next, by the name of each item on it.

    Every item but Food, a repeating Rent and one Gas is cancelled.  Another Rent, no part of the
    repeating one, is a row of its own; the two Gases share a cell; Dues is in the first paycheck
    of the ten, which only the whole schedule draws.
    """
    first, now, later = (seed_periods_today[at] for at in (0, 4, 5))
    settings = seed_user["settings"]
    settings.default_grid_account_id = seed_user["account"].id
    settings.grid_default_periods = 2
    savings = add_savings(seed_user, observed_on=first.start_date)
    items = {
        "bonus": _cancelled(
            db, seed_user, now, "Bonus", "200.00", is_income=True, category_key="Salary"),
        "one rent": _cancelled(db, seed_user, now, "Rent", "90.00", category_key="Rent"),
        "no gas": _cancelled(db, seed_user, later, "Gas", "25.00", category_key="Car Payment"),
        "dues": _cancelled(db, seed_user, first, "Dues ", "12.50"),
        "gas": add_txn(
            db.session, seed_user, later, "Gas", Decimal("30.00"), category_key="Car Payment"),
        "food": add_txn(
            db.session, seed_user, now, "Food", Decimal("100.00"), category_key="Groceries"),
        "rent": generate_row_of(
            make_expense_template(db.session, seed_user, amount="250.00", name="Rent"), now),
        "transfer": create_transfer(
            seed_user, seed_user["account"], savings, later, Decimal("75.00"),
            due_date=later.start_date),
    }
    items["one rent"].notes = "Paid $5.00 late"
    transfer_service.update_transfer(
        items["transfer"].id, seed_user["user"].id,
        status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()
    return items


def _on_the_grid(account, period, plan, says, shows, filed):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """The three figures of one cell.

    Pylint: ``too-many-arguments`` (6/5), ``too-many-positional-arguments`` (6/5) -- where the
    cell is and what it says.
    """
    cell = f"cell/{account}/{period.start_date}/{plan}"
    return {f"{cell}/says": says, f"{cell}/shows": shows, f"{cell}/filed": filed}


def _amounts(*parts):
    """Several runs of amounts as one figure."""
    return ", ".join(part for part in parts if part)


def _that_stay(seed_user, periods, grid):
    """What the reading of *grid* says that no cancelled item moves: the cells drawn before, the
    plans, the totals, and what a step that touches none of it must leave alone."""
    checking, savings = seed_user["account"].id, grid["transfer"].to_account_id
    now, later = periods[4], periods[5]
    plan = {name: f"row-{item.id}" for name, item in grid.items()}
    transfer = f"plan/transfer-{grid['transfer'].id}"
    return {
        **_on_the_grid(checking, later, plan["gas"], "Gas: $30.00 -- Projected", "$30",
                       "Auto: Car Payment / Gas"),
        **_on_the_grid(checking, now, plan["food"],
                       "Food: $40.00 / $100.00 -- $60.00 remaining -- 1 entry", "$40 / $100",
                       "Family: Groceries / Food"),
        **_on_the_grid(checking, now, plan["rent"], "Rent: $250.00 -- Projected", "$250",
                       "Home: Rent / Rent"),
        **{f"plan/{plan[name]}/budgeted": amount for name, amount in (
            ("bonus", "200.00"), ("one rent", "90.00"), ("no gas", "35.00"), ("dues", "12.50"))},
        f"plan/{plan['no gas']}/carried-from-row-1": "10.00",
        f"{transfer}-on-{checking}/budgeted": "75.00",
        f"{transfer}-on-{savings}/budgeted": "75.00",
        # Asked for alone it draws six paychecks, however many the owner has chosen for the grid.
        "page/grid/subtotal-rows": _amounts(
            *["0.00"] * 6, "350.00", "30.00", *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4),
        f"page/grid/subtotal-rows/on-{checking}": _amounts(
            *["0.00"] * 10, *["0.00"] * 4, "350.00", "30.00", *["0.00"] * 4,
            *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4),
        f"page/grid/subtotal-rows/on-{savings}": _amounts(*["0.00"] * 30),
        f"page/transactions/{plan['one rent']}/quick-edit": "90.00, 90.00",
        "balance/1/x": "610.00",
    }


#: What the table says of Gas, Food and the repeating Rent, each label's amounts, its hover's and
#: those drawn; Food's bar is 40.00 full.
_GAS, _RENT = "30.00, 30.00, 30.00", "250.00, 250.00, 250.00"
_FOOD = "40.00, 100.00, 60.00, 40.00, 100.00, 60.00, 40.00, 100.00, 40.00"
#: What the phone's list says of Food, a purchase of 40.00 and the 60.00 left after its own.
_FOOD_LISTED = "40.00, 100.00, 60.00, 40.00, 100.00, 40.00, 60.00"
#: What the table of the whole schedule on Checking ends with: ten totals of the expenses, ten of
#: the net, and the ten balances.
_WHOLE_TOTALS = ", ".join([
    *["0.00"] * 4, "350.00", "30.00", *["0.00"] * 4,
    *["0.00"] * 4, "-350.00", "-30.00", *["0.00"] * 4,
    *["1000.00"] * 4, "650.00", *["620.00"] * 5,
])
_TEN_ZEROS = ", ".join(["0.00"] * 10)
#: The page of the whole schedule on Checking before: the first paycheck, the phone's, is empty.
_WHOLE_BEFORE = ", ".join([
    "1000.00", _TEN_ZEROS, _GAS, _FOOD, _RENT, _WHOLE_TOTALS, "0.00", "0.00", "0.00", "1000.00"])
#: The page as it opens before, on this paycheck and the next.
_OPENS_BEFORE = ", ".join([
    "1000.00, 0.00, 0.00", _GAS, _FOOD, _RENT, "350.00, 30.00, -350.00, -30.00, 650.00, 620.00",
    "0.00, 350.00", _FOOD_LISTED, "250.00, 250.00, -350.00, 650.00, 30.00, 30.00"])


def _becomes(db, tmp_path, kept, pages):
    """Ask step#6583's module what the *kept* figures and *pages* become."""
    done, written = _expect(db, tmp_path, _DRAWN.read_text(encoding="utf-8"), {**kept, **pages})
    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    assert {name: said.pop(name) for name in kept} == kept
    return said


def test_a_cancelled_item_gets_a_cell_and_its_place_on_the_page(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """The page as it opens, on this paycheck and the next, and the cells of the whole schedule.

    **The table**, by category, then name.  Bonus is the one row of the income, before its
    totals.  In Auto the 30.00 Gas that counts comes before the cancelled one, planned at 25.00
    with 10.00 carried in, so 35.00.  The cancelled Rent, whose note says 5.00, was made before
    the repeating one, so its row is above.  The transfer, in no category, is last.

    **The phone** lists this paycheck: Bonus after the income's total, then Food with its
    purchase, and the 90.00 Rent, whose label leaves out the note, before the 250.00.

    Dues is in the first paycheck, so it has a cell and is not on this page.  Its name was typed
    with a space after it, which its row's label does not show.
    """
    checking = seed_user["account"].id
    first, now, later = (seed_periods_today[at] for at in (0, 4, 5))

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE, f"page/grid/on-{checking}": _WHOLE_BEFORE,
    })

    assert said["page/grid"] == _amounts(
        "1000.00", "200.00, 200.00", "0.00, 0.00", _GAS, "35.00, 35.00", _FOOD,
        "90.00, 5.00, 90.00, 5.00", _RENT, "75.00, 75.00",
        "350.00, 30.00, -350.00, -30.00, 650.00, 620.00", "0.00", "200.00",
        "350.00", _FOOD_LISTED, "90.00", "250.00, 250.00", "-350.00, 650.00", "30.00, 30.00")
    assert {name: words for name, words in said.items() if name.startswith("cell/")} == {
        **_on_the_grid(checking, now, f"row-{grid['bonus'].id}", "Bonus: $200.00 -- Cancelled",
                       "Cancelled", "Income: Salary / Bonus"),
        **_on_the_grid(checking, now, f"row-{grid['one rent'].id}",
                       "Rent: $90.00 -- Cancelled -- Paid $5.00 late", "Cancelled",
                       "Home: Rent / Rent"),
        **_on_the_grid(checking, later, f"row-{grid['no gas'].id}", "Gas: $35.00 -- Cancelled",
                       "Cancelled", "Auto: Car Payment / Gas"),
        **_on_the_grid(checking, first, f"row-{grid['dues'].id}", "Dues : $12.50 -- Cancelled",
                       "Cancelled", "Uncategorized:  / Dues"),
        **_on_the_grid(checking, later, f"transfer-{grid['transfer'].id}-on-{checking}",
                       "Transfer to Savings: $75.00 -- Cancelled", "Cancelled",
                       "Uncategorized:  / Savings"),
    }


def test_a_cancelled_item_is_on_the_whole_schedule_of_each_account(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """Checking draws Dues too, above the transfer in the table and alone in the phone's list.

    Savings draws the transfer as income, "from" Checking, in the table alone: the phone lists the
    first paycheck.
    """
    checking, savings = seed_user["account"].id, grid["transfer"].to_account_id
    zeros = _amounts(_TEN_ZEROS, _TEN_ZEROS, _TEN_ZEROS, *["500.00"] * 10)
    ends = "0.00, 0.00, 0.00, 500.00"

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE, f"page/grid/on-{checking}": _WHOLE_BEFORE,
        f"page/grid/on-{savings}": _amounts("500.00", zeros, ends),
    })

    assert said[f"page/grid/on-{checking}"] == _amounts(
        "1000.00", "200.00, 200.00", _TEN_ZEROS, _GAS, "35.00, 35.00", _FOOD,
        "90.00, 5.00, 90.00, 5.00", _RENT, "12.50, 12.50", "75.00, 75.00", _WHOLE_TOTALS,
        "0.00", "0.00", "12.50", "0.00", "1000.00")
    assert said[f"page/grid/on-{savings}"] == _amounts("500.00", "75.00, 75.00", zeros, ends)
    cell = f"cell/{savings}/{seed_periods_today[5].start_date}/transfer-{grid['transfer'].id}"
    assert {name: words for name, words in said.items() if name.startswith(cell)} == {
        f"{cell}-on-{savings}/says": "Transfer from Checking: $75.00 -- Cancelled",
        f"{cell}-on-{savings}/shows": "Cancelled",
        f"{cell}-on-{savings}/filed": "Uncategorized:  / Checking",
    }


def test_a_cancelled_items_own_pages_say_its_plan_once(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """Its cell asked for alone draws no amount; its card has no box and no amount in a question.

    The Rent's note says 5.00.  The Gas was 25.00, with 10.00 carried in and 35.00 in the
    question.
    """
    own = {name: f"page/transactions/row-{item.id}" for name, item in grid.items()}
    card = f"page/transfers/transfer-{grid['transfer'].id}/full-edit"

    said = _becomes(db, tmp_path, _that_stay(seed_user, seed_periods_today, grid), {
        "page/grid": _OPENS_BEFORE,
        f"page/grid/on-{seed_user['account'].id}": _WHOLE_BEFORE,
        f"{own['bonus']}/cell": "200.00, 200.00, 200.00",
        f"{own['no gas']}/cell": "35.00, 35.00, 35.00",
        f"{own['dues']}/cell": "12.50, 12.50, 12.50",
        f"{own['one rent']}/cell": "90.00, 5.00, 90.00, 5.00, 90.00",
        f"{own['one rent']}/full-edit": "90.00, 90.00, 5.00, 90.00",
        f"{own['no gas']}/full-edit": "25.00, 10.00, 25.00, 35.00",
        f"{own['bonus']}/full-edit": "200.00, 200.00, 200.00",
        f"{own['dues']}/full-edit": "12.50, 12.50, 12.50",
        card: "75.00, 75.00",
    })

    assert {name: words for name, words in said.items() if name.startswith("page/trans")} == {
        f"{own['bonus']}/cell": "200.00, 200.00", f"{own['bonus']}/full-edit": "200.00",
        f"{own['one rent']}/cell": "90.00, 5.00, 90.00, 5.00",
        f"{own['one rent']}/full-edit": "90.00, 5.00",
        f"{own['no gas']}/cell": "35.00, 35.00", f"{own['no gas']}/full-edit": "25.00, 10.00",
        f"{own['dues']}/cell": "12.50, 12.50", f"{own['dues']}/full-edit": "12.50",
        card: "75.00",
    }


def test_a_grid_that_does_not_say_what_its_cells_do_ends_the_run(
    db, seed_user, seed_periods_today, tmp_path, grid,
):
    """The page says 31.00 where the cell of Gas says 30.00: it says so, and writes nothing."""
    done, written = _expect(db, tmp_path, _DRAWN.read_text(encoding="utf-8"), {
        **_that_stay(seed_user, seed_periods_today, grid),
        f"page/grid/on-{seed_user['account'].id}": _amounts(
            "1000.00", *["0.00"] * 10, "31.00, 31.00, 31.00"),
    })
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert "the page does not say [Decimal('30.00'), Decimal('30.00'), Decimal('30')]" in (
        done.stderr)
    assert not written.exists()


_GOES_BACK = _MODULES / "carry_forward_lets_money_go_back.py"


@pytest.fixture(name="envelopes")
def _envelopes(db, seed_user, seed_periods_today):
    """Four envelopes in the next paycheck, made in this order, and what this one holds of each.

    Food, 100.00, and Gas, 80.00, have nothing spent and an open envelope in this paycheck too.
    Groceries, 600.00, has 52.10 spent, and this paycheck's is paid.  Clothes, 50.00, is in no
    other paycheck.  The records are the earlier version's, which said on each item whether it
    was an envelope: the yes or no the update deletes, put back here.
    """
    now, later = seed_periods_today[4], seed_periods_today[5]
    items = {
        name: make_expense_template(
            db.session, seed_user, amount=amount, name=name, category_key="Groceries",
            is_envelope=True,
        )
        for name, amount in (
            ("Food", "100.00"), ("Gas", "80.00"), ("Groceries", "600.00"), ("Clothes", "50.00"))
    }
    rows = {name: generate_row_of(item, later) for name, item in items.items()}
    here = {name: generate_row_of(items[name], now) for name in ("Food", "Gas", "Groceries")}
    db.session.flush()
    add_entry(db.session, seed_user, here["Groceries"], Decimal("600.00"), now.start_date)
    transaction_service.settle_transaction(here["Groceries"])
    db.session.execute(text(
        "ALTER TABLE budget.transaction_templates ADD COLUMN is_envelope boolean"))
    db.session.execute(text(
        "UPDATE budget.transaction_templates d SET is_envelope = a.is_pooled "
        "FROM ref.leftover_answers a WHERE a.id = d.leftover_answer_id"))
    db.session.commit()
    return rows, here


def _planned(row, budgeted, **purchases):
    """The figures of one envelope: its plan, and what was spent and is left where any was."""
    return {
        f"plan/row-{row.id}/{figure}": amount
        for figure, amount in {"budgeted": budgeted, **purchases}.items()
    }


def _windows(db, tmp_path, kept, pages):
    """Ask step#6530's module what the windows *pages* become; the *kept* figures must stay."""
    done, written = _expect(
        db, tmp_path, _GOES_BACK.read_text(encoding="utf-8"), {**kept, **pages},
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(written.read_text(encoding="utf-8"))
    assert {name: said.pop(name) for name in kept} == kept
    return said


def test_an_envelope_that_goes_back_closes_first_and_carries_nothing(
    db, seed_periods_today, tmp_path, envelopes,
):
    """The next paycheck's window, before and after, with a 250.00 bill below the envelopes.

    Before: Food carries 100.00 onto 100.00, so to 200.00; Gas 80.00 onto 80.00, so to 160.00.
    Groceries, 52.10 of 600.00 spent, has 547.90 and no open envelope to go into; Clothes, 50.00.

    After: Gas closes at 0.00 and 80.00 stays, Groceries at 52.10 and 547.90 stays, both above
    Food and Clothes, which say what they did.  This paycheck's own window has nothing to say.
    """
    rows, here = envelopes
    now, later = (
        f"page/pay-periods/{seed_periods_today[at].start_date}/carry-forward-preview"
        for at in (4, 5)
    )

    said = _windows(db, tmp_path, {
        **_planned(rows["Food"], "100.00"), **_planned(rows["Gas"], "80.00"),
        **_planned(rows["Groceries"], "600.00", spent="52.10", left="547.90"),
        **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
        now: "no amount", "balance/1/x": "610.00",
    }, {later: _amounts(
        "0.00, 100.00, 200.00, 100.00", "0.00, 80.00, 160.00, 80.00", "52.10, 547.90",
        "0.00, 50.00", "250.00",
    )})

    assert said == {later: _amounts(
        "0.00, 80.00", "52.10, 547.90", "0.00, 100.00, 200.00, 100.00", "0.00, 50.00", "250.00",
    )}


@pytest.mark.parametrize("spent, left", [("80.00", "0.00"), ("85.00", "-5.00")])
def test_one_with_nothing_left_says_what_was_spent_alone(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    db, seed_periods_today, tmp_path, envelopes, spent, left,
):
    """Gas of 80.00, spent to the cent or 5.00 over, said its plan too, and now does not.

    Pylint: ``too-many-arguments`` (6/5), ``too-many-positional-arguments`` (6/5) -- four
    fixtures and the two facts of a case.
    """
    rows, here = envelopes
    later = f"page/pay-periods/{seed_periods_today[5].start_date}/carry-forward-preview"

    said = _windows(db, tmp_path, {
        **_planned(rows["Food"], "100.00"),
        **_planned(rows["Gas"], "80.00", spent=spent, left=left),
        **_planned(rows["Groceries"], "600.00"), **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
    }, {later: _amounts(
        "0.00, 100.00, 200.00, 100.00", f"{spent}, 80.00", "0.00, 600.00", "0.00, 50.00",
    )})

    assert said == {later: _amounts(
        spent, "0.00, 600.00", "0.00, 100.00, 200.00, 100.00", "0.00, 50.00",
    )}


def test_a_window_that_says_otherwise_is_left_for_the_run_to_name(
    db, seed_periods_today, tmp_path, envelopes,
):
    """It says 81.00 of Gas where the plan says 80.00, so no new reading of it is made up."""
    rows, here = envelopes
    later = f"page/pay-periods/{seed_periods_today[5].start_date}/carry-forward-preview"

    _windows(db, tmp_path, {
        **_planned(rows["Food"], "100.00"), **_planned(rows["Gas"], "80.00"),
        **_planned(rows["Groceries"], "600.00"), **_planned(rows["Clothes"], "50.00"),
        **_planned(here["Food"], "100.00"), **_planned(here["Gas"], "80.00"),
        later: _amounts(
            "0.00, 100.00, 200.00, 100.00", "0.00, 81.00, 162.00, 81.00", "0.00, 600.00",
            "0.00, 50.00"),
    }, {})
