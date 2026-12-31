"""Migration ``e4a91c6d7f38``: money that moved leaves the old table for three, and comes back.

Production's rows were carried on a copy of its own and compared there (the migration's docstring
says what it was measured on).  Here are the shapes a record can have, each made by the app's own
doors, so that a change to the carry that no row of production's would show fails this file:

* **down** gives each the row the old table held, told value by value (:data:`_AS_THEY_WERE`):
  a carry wrong the same way in both directions comes back equal, and only this sees it;
* **down and up again** changes no row and no rule;
* each state that has no place on the other side is refused by name, and nothing is written.

Every day is counted from the owner's first payday, day 0.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.financial_event import EventSide
from app.services import money_writer
from app.services.transfer_legs import side_legs
from tests._events import (
    Event,
    bought,
    event,
    event_of,
    in_balance,
    match_on,
    matched,
    paid,
    shown,
    transferred,
)
from tests._filed_lines import a_purchase_in_a_minted_envelope
from tests._ledger_rows import an_assertion
from tests._plans import a_plan, day_of, savings_of
from tests._settle_days import an_entered_day
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    create_transfer,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "e4a91c6d7f38_money_that_moved_is_events_sides_and_shares.py",
)

#: The revisions since that changed these tables (step#6239) or point at one (step#7648), oldest
#: first.  The way down to this one takes them first, newest first, and the way up takes them last.
_LATER = tuple(load_migration_module(name) for name in (
    "a3f6c8e1d527_the_estimate_is_kept_beside_a_tax_payment.py",
    "dc7a2556c5de_a_share_says_whether_it_was_bought.py",
    "e1098f65e4e1_a_paid_plan_holds_a_payment.py",
))


class _Was(NamedTuple):
    """What one row of the old table says, its links told by whether they are there."""

    amount: str | None
    called: str
    happened: int
    bank_day: int | None = None
    known_by: str | None = None
    stated_by: str | None = "typed"
    is_payment: bool = False
    ticked: bool = False
    has_a_line: bool = False
    not_in_one: bool = False


def _paying(happened, **said):
    """The row of a transfer's paying side: no amount of its own, and nobody who stated it."""
    return _Was(None, "Transfer to Savings", happened, stated_by=None, is_payment=True, **said)


def _arriving(happened, **said):
    """The row of a transfer's receiving side."""
    return _Was(None, "Transfer from Checking", happened, stated_by=None, is_payment=True, **said)


#: Each record of :func:`_the_records`, as the old table held it.
_AS_THEY_WERE = {
    # Bought day 2.  The bank's day is the owner's word, a tick's (day 5's balance), or none.
    "waiting": _Was("25.00", "Kroger", 2),
    "refund": _Was("-5.00", "Kroger refund", 2),
    "cleared": _Was("12.00", "Aldi", 2, 3, "entered"),
    "ticked": _Was("7.00", "Lidl", 2, 5, "asserted", ticked=True),
    # He put down $10.00, and its line says $10.50: his stands beneath it, and no day of the
    # line's is stored.
    "corrected": _Was("10.00", "Walmart", 2, has_a_line=True),
    # Nobody but the line said a word of it: posted day 0, $33.00.
    "made": _Was(
        "33.00", "ACH DEBIT DUKEENERGY", 0, 0, "observed", "observed", has_a_line=True,
    ),
    # Paid from checking on day 3, by his word; by day 4's line alone, at its $61.25 and not the
    # $60.00 planned; and by day 5's tick alone.
    "rent": _Was("120.00", "Rent", 3, 3, "entered", is_payment=True),
    "phone": _Was(
        "61.25", "Phone", 4, 4, "observed", "observed", is_payment=True, has_a_line=True,
    ),
    "power": _Was("80.00", "Power", 5, 5, "asserted", is_payment=True, ticked=True),
    # Ticked in it too, so its amount was somebody's word before a line showed it on day 6.
    "water heater": _Was(
        "35.00", "Water heater", 5, 5, "asserted", is_payment=True, ticked=True,
        has_a_line=True,
    ),
    "salary": _Was("900.00", "Salary", 3, 3, "entered", is_payment=True),
    # One line of $75.00 on day 4 paid both: one says its own, and the other is what is left.
    "water": _Was(
        "30.00", "Water", 4, 4, "observed", "typed", is_payment=True, has_a_line=True,
    ),
    "gas": _Was(
        "45.00", "Gas", 4, 4, "observed", "observed", is_payment=True, has_a_line=True,
    ),
    # Pressed Paid on day 4, and neither bank's day said.
    "sent from": _paying(4),
    "sent to": _arriving(4),
    # The same, and savings had it on day 5, he says.
    "dated from": _paying(4),
    "dated to": _arriving(4, bank_day=5, known_by="entered"),
    # Only the two banks said so: checking's line on day 3, savings' on day 4.
    "shown from": _paying(3, bank_day=3, known_by="observed", has_a_line=True),
    "shown to": _arriving(4, bank_day=4, known_by="observed", has_a_line=True),
    # Only checking's balance of day 5 said so.
    "found from": _paying(5, bank_day=5, known_by="asserted", ticked=True),
    "found to": _arriving(5),
    # Pressed Paid on day 4, not out of checking's balance of day 1 and not in savings' of it.
    # The record said the first, and its transfer the second.
    "after from": _paying(4, not_in_one=True),
    "after to": _arriving(4),
}

#: What each transfer said of its own: its amount, who stated it, and whether it named a balance
#: of savings' that it was not in.
_TRANSFERS_WERE = {
    "sent": (Decimal("300.00"), "typed", False),
    "dated": (Decimal("50.00"), "typed", False),
    "shown": (Decimal("40.00"), "observed", False),
    "found": (Decimal("20.00"), "typed", False),
    "after": (Decimal("15.00"), "typed", True),
    # Marked Paid at $0.00, so nothing moved; and not paid at all.
    "nothing": (Decimal("0.00"), "typed", False),
    "unpaid": (None, None, False),
}


class _Books(NamedTuple):
    """The ids of what :func:`_the_records` made, each by its name there."""

    records: dict[str, int]
    transfers: dict[str, int]
    owner: dict

    def named(self, name: str) -> dict[str, int]:
        """Bind *name*'s record as ``:id``."""
        return {"id": self.records[name]}


def _purchases(owner: dict) -> dict[str, Event]:
    """Record a purchase of each shape but the ticked one's tick, by its name here."""
    groceries = a_plan(owner, "Groceries", "200.00", is_envelope=True)
    day_2 = day_of(owner, 2)
    bank_took = {"cleared": day_of(owner, 3)}
    held = {
        name: bought(
            groceries, Decimal(_AS_THEY_WERE[name].amount), day_2,
            description=_AS_THEY_WERE[name].called, bank_day=bank_took.get(name),
        )
        for name in ("waiting", "refund", "cleared", "ticked", "corrected")
    }
    shown(
        held["corrected"], Decimal("-10.50"), day_of(owner, 3), difference=Decimal("-0.50"),
    )
    line, _ = a_purchase_in_a_minted_envelope(owner, amount="-33.00")
    [made] = match_on(line.id).event_refs
    return held | {"made": event(made)}


def _payments(owner: dict) -> dict[str, Event]:
    """Pay a bill of each shape but the ticked one, and a paycheck, by its name here."""
    day_3, day_4 = day_of(owner, 3), day_of(owner, 4)
    plans = {
        name: a_plan(owner, name.title(), amount, is_income=name == "salary")
        for name, amount in (
            ("rent", "120.00"), ("phone", "60.00"), ("salary", "900.00"), ("water", "30.00"),
            ("gas", "45.00"),
        )
    }
    paid(plans["rent"], on=day_3)
    paid(plans["salary"], on=day_3)
    shown(plans["phone"], Decimal("-61.25"), day_4, difference=Decimal("-1.25"))
    matched(
        a_bank_line(owner, an_import(owner), amount="-75.00", posted_on=day_4),
        plans["water"], plans["gas"],
    )
    return {name: event_of(plan) for name, plan in plans.items()}


def _transfers(owner: dict, savings) -> dict:
    """Send savings a transfer of each shape but the ticked one's tick, by its name here."""
    typed = [
        an_assertion(owner, observed_on=day_of(owner, 1), balance=balance, account=account)
        for balance, account in (("1000.00", owner["account"]), ("500.00", savings))
    ]
    plans = {
        name: create_transfer(
            owner, owner["account"], savings, owner["bootstrap_period"],
            amount=Decimal(amount),
        )
        for name, amount in (
            ("sent", "300.00"), ("dated", "50.00"), ("shown", "40.00"), ("found", "20.00"),
            ("after", "15.00"), ("nothing", "10.00"), ("unpaid", "70.00"),
        )
    }
    day_4 = day_of(owner, 4)
    for name in ("sent", "dated", "after"):
        transferred(plans[name], on=day_4)
    transferred(plans["nothing"], amount=Decimal("0.00"))
    _, dated = side_legs(plans["dated"])
    money_writer.state_bank_day({dated.record.id: an_entered_day(day_of(owner, 5))})
    for leg, balance in zip(side_legs(plans["after"]), typed, strict=True):
        money_writer.not_in_balance(leg.record.id, balance.id)
    shown(plans["shown"], Decimal("-40.00"), day_of(owner, 3), account=owner["account"])
    shown(plans["shown"], Decimal("40.00"), day_4, account=savings)
    return plans


@pytest.fixture(name="books")
def _the_records(seed_user, seed_second_user):
    """A record of each shape, made by the app, the first by somebody else's login."""
    savings = savings_of(seed_user)
    events = _purchases(seed_user) | _payments(seed_user)
    plans = _transfers(seed_user, savings)
    bills = {
        "power": a_plan(seed_user, "Power", "80.00"),
        "water heater": a_plan(seed_user, "Water heater", "35.00"),
    }
    of_day_5 = an_assertion(seed_user, observed_on=day_of(seed_user, 5), balance="640.00")
    for what in (events["ticked"], *bills.values(), plans["found"]):
        in_balance(of_day_5, what)
    shown(event_of(bills["water heater"]), Decimal("-35.00"), day_of(seed_user, 6))
    db.session.execute(text(
        "UPDATE budget.financial_events SET form_key = gen_random_uuid(), recorded_by_id = :who "
        "WHERE id = (SELECT event_id FROM budget.financial_event_sides WHERE id = :id)"
    ), {"id": events["waiting"].ref, "who": seed_second_user["user"].id})
    db.session.commit()
    records = {name: one.ref for name, one in events.items()} | {
        name: event_of(bill).ref for name, bill in bills.items()
    }
    for name, plan in plans.items():
        if plan.event is not None:
            paying, arriving = side_legs(plan)
            records |= {f"{name} from": paying.record.id, f"{name} to": arriving.record.id}
    return _Books(records, {name: plan.id for name, plan in plans.items()}, seed_user)


def _read(sql: str, **bound: object) -> list[dict]:
    """The rows *sql* finds, each by its columns' names."""
    return [dict(row) for row in db.session.execute(text(sql), bound).mappings()]


#: Every table a record is written on, on this side of the migration.
_TABLES = (
    "financial_events", "financial_event_sides", "financial_event_shares", "statement_matches",
    "statement_match_creations", "transfers", "transactions", "bank_statement_lines",
)

#: Every rule on them and every column, in PostgreSQL's own words, whatever schema holds it.
_RULES = """
SELECT 'column' AS kind, format('%s.%s.%s', table_schema, table_name, column_name) AS name,
       format('%s %s %s %s %s', data_type, character_maximum_length, is_nullable,
              column_default, generation_expression) AS says
  FROM information_schema.columns WHERE table_schema IN ('budget', 'ref')
UNION ALL
SELECT 'constraint', format('%s.%s', conrelid::regclass, conname), pg_get_constraintdef(oid)
  FROM pg_constraint WHERE connamespace IN ('budget'::regnamespace, 'ref'::regnamespace)
UNION ALL
SELECT 'index', format('%s.%s', schemaname, indexname), indexdef
  FROM pg_indexes WHERE schemaname IN ('budget', 'ref')
UNION ALL
SELECT 'trigger', format('%s.%s', tgrelid::regclass, tgname), pg_get_triggerdef(oid)
  FROM pg_trigger WHERE NOT tgisinternal
UNION ALL
SELECT 'function', oid::regprocedure::text, pg_get_functiondef(oid)
  FROM pg_proc WHERE pronamespace = 'budget'::regnamespace
 ORDER BY 1, 2
"""


def _rows() -> dict[str, list[dict]]:
    """Every row of :data:`_TABLES`, an event and its share under the number a carry gives them.

    That is its first side's, a transfer's paying one, so that whatever named a record of the
    old table still finds it.  Every other column is as it is stored.
    """
    held = {table: _read(f"SELECT * FROM budget.{table} ORDER BY id") for table in _TABLES}
    first = {
        side["event_id"]: side["id"] for side in held["financial_event_sides"]
        if side["side_end"] != "to"
    }
    share = {one["id"]: first[one["event_id"]] for one in held["financial_event_shares"]}
    named = {
        ("financial_events", "id"): first, ("financial_event_shares", "id"): share,
        ("statement_matches", "rest_event_id"): first,
        ("statement_matches", "rest_share_id"): share,
        ("statement_match_creations", "event_id"): first,
        ("financial_event_sides", "event_id"): first,
        ("financial_event_shares", "event_id"): first,
    }
    for (table, column), number in named.items():
        for row in held[table]:
            row[column] = None if row[column] is None else number[row[column]]
    return {table: sorted(rows, key=lambda row: row["id"]) for table, rows in held.items()}


def _down() -> None:
    """Take the database to the revision before this one."""
    def each():
        """In one transaction, so a refusal leaves every table where it was."""
        for later in reversed(_LATER):
            later.downgrade()
        _MIGRATION.downgrade()

    run_migration_callable(each, db.session)


def _up() -> None:
    """Bring it back."""
    def each():
        """In one transaction, as the way down is."""
        _MIGRATION.upgrade()
        for later in _LATER:
            later.upgrade()

    run_migration_callable(each, db.session)


def _this_one_down() -> None:
    """Take this revision's own step down, for what a later one refuses before it."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _is_refused(step: Callable[[], None], saying: str) -> None:
    """Expect *step* to refuse, *saying* so, and to leave every table where it was.

    Args:
        step: :func:`_down`, :func:`_up` or :func:`_this_one_down`.
        saying: Part of what it says.
    """
    before = _read(_RULES)
    with pytest.raises(RuntimeError) as caught:
        step()
    db.session.rollback()
    assert saying in str(caught.value)
    assert _read(_RULES) == before


def test_down_gives_each_record_the_row_it_had(books):
    """Value by value: what moved, both days and how the bank's is known, and who stated it."""
    _down()

    first = day_of(books.owner)
    held = {row.pop("id"): _Was(**row) for row in _read("""
        SELECT entries.id, amount::text AS amount, description AS called,
               purchased_on - :first AS happened, settled_on - :first AS bank_day,
               bases.name AS known_by, sources.name AS stated_by,
               covers_settlement AS is_payment, reconciled_by_id IS NOT NULL AS ticked,
               EXISTS (SELECT 1 FROM budget.statement_match_members AS members
                        WHERE members.transaction_entry_id = entries.id) AS has_a_line,
               after_balance_id IS NOT NULL AS not_in_one
          FROM budget.transaction_entries AS entries
          LEFT JOIN ref.settled_day_bases AS bases ON bases.id = settled_day_basis_id
          LEFT JOIN ref.movement_figure_sources AS sources ON sources.id = figure_source_id
    """, first=first)}
    assert {name: held.pop(ref) for name, ref in books.records.items()} == _AS_THEY_WERE
    assert not held


def test_down_gives_each_transfer_its_amount(books):
    """What moved and who stated it, $0.00 for one closed at nothing, and the balance named."""
    _down()

    held = {row["id"]: (row["settled_figure"], row["name"], row["named"]) for row in _read("""
        SELECT transfers.id, settled_figure, sources.name, after_balance_id IS NOT NULL AS named
          FROM budget.transfers
          LEFT JOIN ref.movement_figure_sources AS sources
            ON sources.id = settled_figure_source_id
    """)}
    assert {name: held[ref] for name, ref in books.transfers.items()} == _TRANSFERS_WERE


def test_down_and_up_again_changes_no_row_and_no_rule(books):
    """Every column of every table a record is written on, and every rule the database holds."""
    assert books.records.keys() == _AS_THEY_WERE.keys()
    rows, rules = _rows(), _read(_RULES)

    _down()
    _up()

    assert _rows() == rows
    assert _read(_RULES) == rules


def test_the_next_record_takes_the_next_id(books):
    """Each table goes on from the highest id it was given, down and up."""
    _down()
    _up()

    bought(
        a_plan(books.owner, "Dining", "50.00", is_envelope=True), Decimal("9.00"),
        day_of(books.owner, 2),
    )
    db.session.commit()
    for table in ("financial_events", "financial_event_sides", "financial_event_shares"):
        [ids] = _read(f"SELECT COUNT(*) AS held, MAX(id) AS last FROM budget.{table}")
        [before] = _read(
            f"SELECT MAX(id) AS last FROM budget.{table} WHERE id < :last", last=ids["last"],
        )
        assert ids["last"] == before["last"] + 1


@pytest.mark.parametrize(("then", "stated_by"), [
    ("", "resolved"), ("UPDATE {table} SET {amount} = {amount} + 1 WHERE id = :id", "typed"),
], ids=["as it was", "another amount since"])
def test_who_stated_an_amount_is_read_out_of_the_audit_log(books, then, stated_by):
    """The new tables do not keep it, and the log does, for as long as the amount is that one."""
    _down()
    kept = (
        ("budget.transaction_entries", "amount", "figure_source_id", books.records["rent"]),
        ("budget.transfers", "settled_figure", "settled_figure_source_id",
         books.transfers["sent"]),
    )
    for table, _, source, ref in kept:
        db.session.execute(text(
            f"UPDATE {table} SET {source} = "
            "(SELECT id FROM ref.movement_figure_sources WHERE name = 'resolved') WHERE id = :id"
        ), {"id": ref})
    _up()
    if then:
        for share in ("rent", "sent from"):
            db.session.execute(text(
                "UPDATE budget.financial_event_shares SET amount = amount + 1 WHERE event_id = "
                "(SELECT event_id FROM budget.financial_event_sides WHERE id = :id)"
            ), books.named(share))
    _down()

    for table, _, source, ref in kept:
        assert _read(
            f"SELECT sources.name FROM {table} AS held "
            "JOIN ref.movement_figure_sources AS sources "
            f"ON sources.id = held.{source} WHERE held.id = :id", id=ref,
        ) == [{"name": stated_by}]


class TestUpRefuses:
    """A stored row with no place in the new tables, each written around the app."""

    def test_a_match_of_two_bank_lines(self, books):
        """No page ever offered one."""
        _down()
        line = a_bank_line(books.owner, an_import(books.owner), amount="-3.00",
                           posted_on=day_of(books.owner, 3))
        db.session.execute(text(
            "INSERT INTO budget.statement_match_members "
            "(match_id, account_id, bank_statement_line_id) "
            "SELECT match_id, account_id, :line FROM budget.statement_match_members "
            "WHERE transaction_entry_id = :id"
        ), books.named("corrected") | {"line": line.id})
        _is_refused(_up, "is of 2 bank lines")

    def test_a_payment_its_plan_would_call_a_purchase(self, books):
        """The mark said one thing and the plan's own state another."""
        _down()
        db.session.execute(text("ALTER TABLE budget.transaction_entries DISABLE TRIGGER USER"))
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET covers_settlement = TRUE WHERE id = :id"
        ), books.named("cleared"))
        _is_refused(
            _up,
            f"record {books.records['cleared']} of Groceries",
        )

    def test_a_day_the_new_tables_would_not_read_back(self, books):
        """Ticked in day 5's balance and dated day 4: a tick keeps no day of its own now."""
        _down()
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = settled_on - 1 WHERE id = :id"
        ), books.named("ticked"))
        _is_refused(
            _up,
            f") is dated {day_of(books.owner, 4)} on {books.owner['account'].name} (asserted) "
            f"and would read {day_of(books.owner, 5)}",
        )


class TestDownRefuses:
    """An event the old table has no row for, which no door makes yet."""

    def test_money_for_two_plans(self, books):
        """Rent's payment is Power's too."""
        db.session.execute(text(
            "INSERT INTO budget.financial_event_shares (event_id, owner_id, transaction_id, "
            "amount, is_purchase) "
            "SELECT rent.event_id, rent.owner_id, power.transaction_id, 5.00, FALSE "
            "FROM budget.financial_event_shares AS rent, budget.financial_event_shares AS power "
            "JOIN budget.financial_event_sides AS side ON side.event_id = power.event_id "
            "WHERE side.id = :power AND rent.event_id = "
            "(SELECT event_id FROM budget.financial_event_sides WHERE id = :id)"
        ), books.named("rent") | {"power": books.records["power"]})
        _is_refused(_this_one_down, "it is for several plans")

    def test_a_bill_paid_in_two_parts(self, books):
        """Rent holds a second payment."""
        first = db.session.get_one(EventSide, books.records["rent"]).event
        rent = first.shares[0].transaction
        money_writer.record(
            rent,
            (money_writer.NewSide(rent.account_id, an_entered_day(day_of(books.owner, 3))),),
            money_writer.NewEvent(
                Decimal("5.00"), rent.user_id, is_purchase=False, name=rent.name,
            ),
        )
        db.session.commit()
        _is_refused(_this_one_down, "its plan holds several payments")
