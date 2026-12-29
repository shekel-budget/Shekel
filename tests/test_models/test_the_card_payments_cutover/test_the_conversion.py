"""What the conversion writes for each payment: what the doors writing that fact today write.

Migration ``078c307c3932``'s write (its docstring, "What each pair becomes"),
graded on payments planted as both banks record them and converted by the
shipped ``upgrade``:

* **each payment is a one-time transfer, settled, matched on both
  statements**: a twin of the same payment made through the doors
  (:func:`~._helpers.a_twin`) ends the same in every column of the six tables
  but each row's own id, instants and revision, the definition's name and the
  day of the side matched second, once ``7c2e9f4b1d60``, which every database
  runs after this revision, takes the date off the price it wrote;
* **each side is dated by its own line**: the conversion stored both days, and
  the doors store neither over a transfer that is Paid already (step#7252), so
  the two are held to what each side reads; and the transfer sits in the
  paycheck it left checking in;
* **the free name** numbers each definition past every name the owner holds,
  in the order the payments left checking;
* **the proof after the write**, the downgrade's hand revert, and the deferred
  rules' events, which a later migration of the same deploy needs fired.

**The example**: $612.40 the Visa shows arriving on Jan 8 2026 and Checking
shows leaving on Jan 12, in the Jan 2 paycheck.
"""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import event_of
from tests._explained import lines_explained_on
from tests.test_models._default_amount_drop import take_the_first_prices_dates_away

from ._helpers import (
    JAN_8,
    JAN_12,
    M,
    SIX_TWELVE,
    Statements,
    a_line,
    a_twin,
    database_today,
    scalar,
    the_columns_it_knew,
    transfers_into,
    upgrade,
)

#: ``078c307c3932`` runs below step#1034's column drop, whose columns its
#: statements name (``below_the_old_credit_drop``).
pytestmark = pytest.mark.usefixtures("below_the_old_credit_drop")

#: What a row's comparison with its twin's leaves out: its own id, the links
#: to the rows the twin and the conversion each wrote for themselves, the name
#: the free name numbers, the instants each was written at, and the revision
#: counter, which counts the writes a row took (the twin's transfer is
#: inserted, then settled by one match and re-dated by the other) and so is 1
#: on a row inserted as it stands.
_OWN = frozenset({
    "id", "transfer_template_id", "expense_transfer_id", "income_transfer_id",
    "match_id", "bank_statement_line_id", "transaction_entry_id", "rest_entry_id", "name",
    "created_at", "updated_at", "version_id",
})

#: A side's days, which a match reads off its line and stores only on a payment it makes: the
#: paying line's match paid the twin, and the card's then wrote nothing on it.
_READ_OFF_THE_LINE = ("settled_on", "settled_day_basis_id", "purchased_on")

_DEFINITION = (
    "SELECT d.* FROM budget.transfer_templates d JOIN budget.transfers x "
    "ON x.transfer_template_id = d.id WHERE x.id = :id"
)
_PRICES = (
    "SELECT v.* FROM budget.template_amount_versions v JOIN budget.transfers x "
    "ON x.transfer_template_id = v.transfer_template_id WHERE x.id = :id"
)
_TRANSFER = "SELECT x.* FROM budget.transfers x WHERE x.id = :id"
_SIDES = (
    "SELECT e.* FROM budget.transaction_entries e "
    "WHERE e.expense_transfer_id = :id OR e.income_transfer_id = :id"
)
_ITS_MATCHES = (
    "SELECT mm.match_id FROM budget.statement_match_members mm "
    "JOIN budget.transaction_entries e ON e.id = mm.transaction_entry_id "
    "WHERE e.expense_transfer_id = :id OR e.income_transfer_id = :id"
)
_MATCHES = f"SELECT m.* FROM budget.statement_matches m WHERE m.id IN ({_ITS_MATCHES})"
_MEMBERS = (
    "SELECT mm.*, mm.bank_statement_line_id IS NOT NULL AS names_a_line "
    "FROM budget.statement_match_members mm "
    f"WHERE mm.match_id IN ({_ITS_MATCHES})"
)
_CREATIONS = (
    "SELECT c.* FROM budget.statement_match_creations c "
    f"WHERE c.match_id IN ({_ITS_MATCHES})"
)


def _stored(sql, transfer_id):
    """Each row *sql* selects for *transfer_id*, by id, each column as stored but :data:`_OWN`."""
    return [
        {column: value for column, value in row.items() if column not in _OWN}
        for row in db.session.execute(text(
            f"SELECT to_jsonb(r) FROM ({sql}) r ORDER BY r.id"
        ), {"id": transfer_id}).scalars()
    ]


def _written_for(transfer_id):
    """Every row the six tables hold for transfer *transfer_id*, and the day each side reads."""
    written = {
        name: _stored(sql, transfer_id)
        for name, sql in (
            ("definition", _DEFINITION), ("prices", _PRICES),
            ("transfer", _TRANSFER), ("sides", _SIDES), ("matches", _MATCHES),
            ("members", _MEMBERS), ("creations", _CREATIONS),
        )
    }
    for side in written["sides"]:
        for column in _READ_OFF_THE_LINE:
            del side[column]
    payment = event_of(db.session.get(Transfer, transfer_id))
    return written | {
        "days": [side.bank_day for side in payment.sides], "happened": payment.held_happened_on,
    }


def _transfer(transfer_id):
    """``(name, status, figure, its source, due, occurs, paycheck)`` of *transfer_id*, by SQL."""
    return tuple(db.session.execute(text(
        "SELECT x.name, s.name, x.settled_figure, f.name, x.due_date, "
        "       x.occurs_on, x.pay_period_id "
        "FROM budget.transfers x JOIN ref.statuses s ON s.id = x.status_id "
        "JOIN ref.movement_figure_sources f ON f.id = x.settled_figure_source_id "
        "WHERE x.id = :id"
    ), {"id": transfer_id}).one())


def _sides(transfer_id):
    """``{account id: (settled_on, basis, matched line id)}`` of *transfer_id*'s side records."""
    return {
        account_id: (day, basis, line_id)
        for account_id, day, basis, line_id in db.session.execute(text(
            "SELECT e.account_id, e.settled_on, b.name, lm.bank_statement_line_id "
            "FROM budget.transaction_entries e "
            "JOIN ref.settled_day_bases b ON b.id = e.settled_day_basis_id "
            "JOIN budget.statement_match_members em ON em.transaction_entry_id = e.id "
            "JOIN budget.statement_match_members lm "
            "  ON lm.match_id = em.match_id AND lm.bank_statement_line_id IS NOT NULL "
            "WHERE e.expense_transfer_id = :id OR e.income_transfer_id = :id"
        ), {"id": transfer_id})
    }


class TestAPayment:
    """A one-time transfer, settled at the line's figure, matched on both statements."""

    def test_it_is_the_payment_the_doors_make(self, seed_user, seed_periods):
        """The twin, the same payment made and matched through the doors, ends the same.

        Both in the Jan 2 paycheck.  The twin is matched on both statements, so
        it answers its own lines and is no transfer held already; the
        conversion's definition takes the next free name.  Read plainly: Paid
        at $612.40 ``resolved``, due and occurring Jan 12, checking's side on
        Jan 12 and the Visa's on Jan 8, each ``observed`` and matched to its own
        line, which each statement's matcher reads as matched.  The doors write
        a first price with no date, and the conversion's loses the date it was
        written with on the way to head (``7c2e9f4b1d60``).
        """
        card = add_card(seed_user)
        checking = seed_user["account"]
        statements = Statements.of(seed_user, card)
        twin_lines = statements.payment(sequence=1)
        twin = a_twin(statements, seed_periods[0], twin_lines, "Checking to Visa")
        card_line, checking_line = statements.payment()
        twin_id = twin.id

        upgrade()
        take_the_first_prices_dates_away(db.session)

        [_, converted] = transfers_into(card)
        assert converted != twin_id
        assert _written_for(converted) == _written_for(twin_id)
        assert _transfer(converted) == (
            "Checking to Visa (2)", "Paid", SIX_TWELVE, "resolved", JAN_12,
            JAN_12, seed_periods[0].id,
        )
        assert _sides(converted) == {
            checking.id: (JAN_12, "observed", checking_line.id),
            card.id: (JAN_8, "observed", card_line.id),
        }
        assert card_line.id in lines_explained_on(card.id)
        assert checking_line.id in lines_explained_on(checking.id)

    def test_it_sits_in_the_paycheck_it_left_checking_in(self, seed_user, seed_periods):
        """The Visa shows it Jan 14, in the Jan 2 paycheck; Checking Jan 17, in the Jan 16 one.

        The transfer goes in the Jan 16 paycheck, due Jan 17, and each side
        keeps its own line's day.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        card_line, checking_line = statements.payment(
            card_on=date(2026, 1, 14), paid_on=date(2026, 1, 17),
        )

        upgrade()

        [converted] = transfers_into(card)
        assert _transfer(converted)[4:] == (
            date(2026, 1, 17), date(2026, 1, 17), seed_periods[1].id,
        )
        assert _sides(converted) == {
            seed_user["account"].id: (date(2026, 1, 17), "observed", checking_line.id),
            card.id: (date(2026, 1, 14), "observed", card_line.id),
        }

    @pytest.mark.usefixtures("seed_periods")
    def test_it_is_priced_by_its_definition_from_today(self, seed_user):
        """One price, $612.40, effective the database's today, the day the migration prices from.

        The transfer states no amount of its own: it reads its definition's
        series.  At head that one price is the first and holds no date
        (``7c2e9f4b1d60``), so it answers Jan 12 too.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        statements.payment()
        before = database_today()

        upgrade()

        [converted] = transfers_into(card)
        [(effective, amount)] = db.session.execute(text(
            "SELECT v.effective_date, v.amount FROM budget.template_amount_versions v "
            "JOIN budget.transfers x ON x.transfer_template_id = v.transfer_template_id "
            "WHERE x.id = :id"
        ), {"id": converted}).all()
        assert before <= effective <= database_today()
        assert amount == SIX_TWELVE
        assert scalar(
            "SELECT amount FROM budget.transfers WHERE id = :id", id=converted,
        ) is None
        definition = db.session.get(TransferTemplate, scalar(
            "SELECT transfer_template_id FROM budget.transfers WHERE id = :id",
            id=converted,
        ))
        take_the_first_prices_dates_away(db.session)
        db.session.expire_all()
        assert template_amount_service.series_image(definition) == ((None, SIX_TWELVE),)
        assert template_amount_service.amount_as_of(definition, JAN_12) == SIX_TWELVE


class TestTheFreeName:
    """Each definition takes the first name no definition of the owner's holds."""

    @pytest.mark.usefixtures("seed_periods")
    def test_past_every_name_held_in_the_order_they_left_checking(self, seed_user):
        """"Checking to Visa" archived and "(2)" held: Jan 12's payment is "(3)", Jan 20's "(4)".

        Jan 20's is planted first, so its lines are the older: the order is
        checking's day, not the lines' ids.
        """
        card = add_card(seed_user)
        owner_id = seed_user["user"].id
        for name, is_active in (("Checking to Visa", False), ("Checking to Visa (2)", True)):
            db.session.add(TransferTemplate(
                user_id=owner_id, newest_from_account_id=seed_user["account"].id,
                newest_to_account_id=card.id, name=name,
                archived_on=None if is_active else display_today(),
            ))
        statements = Statements.of(seed_user, card)
        statements.payment(
            Decimal("250.00"), card_on=date(2026, 1, 19), paid_on=date(2026, 1, 20),
        )
        statements.payment()

        upgrade()

        assert {
            _transfer(transfer_id)[4]: _transfer(transfer_id)[0]
            for transfer_id in transfers_into(card)
        } == {JAN_12: "Checking to Visa (3)", date(2026, 1, 20): "Checking to Visa (4)"}

    @pytest.mark.parametrize(("wanted", "taken", "expected"), (
        ("Checking to Visa", set(), "Checking to Visa"),
        ("Checking to Visa", {"Checking to Visa"}, "Checking to Visa (2)"),
        ("C" * 100 + " to " + "V" * 100, set(), "C" * 100 + " to " + "V" * 96),
        (
            "C" * 100 + " to " + "V" * 100, {"C" * 100 + " to " + "V" * 96},
            "C" * 100 + " to " + "V" * 92 + " (2)",
        ),
    ))
    def test_it_fits_the_column(self, wanted, taken, expected):
        """Two account names of 100 characters make 204: cut to the column's 200, numbered too."""
        assert M.free_name(wanted, taken) == expected


def _the_pair(seed_user, card, period, lines, transfer_id, **changed):
    """What :func:`~._helpers.M.record` returns for the payment *lines* show, with *changed*."""
    card_line, checking_line = lines
    return {
        "owner_id": seed_user["user"].id, "card_id": card.id,
        "card_line_id": card_line.id, "card_day": card_line.posted_on,
        "paying_id": seed_user["account"].id, "paying_line_id": checking_line.id,
        "paying_day": checking_line.posted_on, "figure": SIX_TWELVE,
        "period_id": period.id, "scenario_id": seed_user["scenario"].id,
        "name": "Checking to Visa", "transfer_id": transfer_id, **changed,
    }


class TestTheProof:
    """The write is proved before it commits, and a false proof aborts it."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_line_left_unanswered_is_refused(self, seed_user):
        """Nothing recorded for the owner: both of the payment's lines are named."""
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        card_line, checking_line = statements.payment()

        with pytest.raises(RuntimeError, match=(
            r"^2 card payment line\(s\) are left unanswered after the conversion, "
            rf"so nothing was committed: {a_line(card_line, 'Visa')}; "
            rf"{a_line(checking_line, 'Checking')}\.$"
        )):
            M.refuse_unless_recorded(
                db.session.connection(), [{"owner_id": seed_user["user"].id}],
            )

    @pytest.mark.parametrize("changed", (
        {"figure": Decimal("612.41")},
        {"card_day": date(2026, 1, 9)},
        {"paying_day": date(2026, 1, 13)},
        {"name": "Checking to Visa (2)"},
    ), ids=("figure", "card's day", "checking's day", "name"))
    def test_a_payment_written_otherwise_than_planned_is_refused(
        self, seed_user, seed_periods, changed,
    ):
        """After the upgrade the plan as written stands, and one fact changed in it does not."""
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        lines = statements.payment()
        upgrade()
        [converted] = transfers_into(card)
        the_columns_it_knew()
        bind = db.session.connection()
        M.refuse_unless_recorded(
            bind, [_the_pair(seed_user, card, seed_periods[0], lines, converted)],
        )

        with pytest.raises(RuntimeError, match=(
            rf"^budget\.transfers {converted} does not stand as the conversion wrote it"
        )):
            M.refuse_unless_recorded(bind, [
                _the_pair(seed_user, card, seed_periods[0], lines, converted, **changed),
            ])

    def test_a_stored_figure_written_otherwise_is_refused(self, seed_user, seed_periods):
        """The transfer's settled figure moved to $612.41 after the write (staged by SQL).

        The plan is true and its price still $612.40, so only the stored figure
        refuses it.
        """
        card = add_card(seed_user)
        lines = Statements.of(seed_user, card).payment()
        upgrade()
        [converted] = transfers_into(card)
        the_columns_it_knew()
        db.session.execute(text(
            "UPDATE budget.transfers SET settled_figure = 612.41 WHERE id = :id"
        ), {"id": converted})

        with pytest.raises(RuntimeError, match=(
            rf"^budget\.transfers {converted} does not stand as the conversion wrote it"
        )):
            M.refuse_unless_recorded(
                db.session.connection(),
                [_the_pair(seed_user, card, seed_periods[0], lines, converted)],
            )
        db.session.rollback()

    def test_a_write_reaching_no_row_is_refused(self):
        """A statement that writes no row, where one was planned, is refused."""
        with pytest.raises(
            RuntimeError, match=r"^0 row\(s\) written for \{\}, where one was planned",
        ):
            # Pylint: ``protected-access`` -- every statement the upgrade runs
            # writes its row or fails a key, so a write reaching none is staged here.
            M._one(  # pylint: disable=protected-access
                db.session.connection(), "SELECT 1 WHERE false", {},
            )


#: The six tables the upgrade writes.
_WRITTEN = (
    "transfer_templates", "template_amount_versions", "transfers",
    "transaction_entries", "statement_matches", "statement_match_members",
)


def _every_row():
    """Every row of the six tables, each column as stored, by id, by SQL."""
    return [
        db.session.execute(text(
            f"SELECT to_jsonb(r) FROM budget.{table} r ORDER BY r.id"
        )).scalars().all()
        for table in _WRITTEN
    ]


class TestTheDowngrade:
    """The restore is the dump, and the SQL that deletes what the upgrade wrote is quoted."""

    def test_it_refuses_naming_the_restore_and_the_sql_that_reverts_it(self):
        """The downgrade raises, naming the pre-deploy dump and quoting :data:`HAND_REVERT_SQL`."""
        with pytest.raises(NotImplementedError, match="Restore the pre-deploy dump") as raised:
            M.downgrade()
        assert M.HAND_REVERT_SQL in str(raised.value)
        assert (
            "UPDATE public.alembic_version SET version_num = '3dc073ccf390';"
        ) in str(raised.value)

    def test_the_sql_it_quotes_deletes_every_row_the_upgrade_wrote_and_no_other(
        self, seed_user, seed_periods,
    ):
        """Upgraded, then reverted by hand: the six tables as they were, every column.

        Two payments converted, and beside them the twin, made through the
        doors and settled by its match: settled by an update rather than
        inserted so, it is no row the SQL takes.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        a_twin(
            statements, seed_periods[0], statements.payment(sequence=1), "Checking to Visa",
        )
        statements.payment()
        statements.payment(
            Decimal("250.00"), card_on=date(2026, 1, 19), paid_on=date(2026, 1, 20),
        )
        before = _every_row()

        upgrade()
        assert len(transfers_into(card)) == 3
        db.session.connection().exec_driver_sql(M.HAND_REVERT_SQL)
        db.session.commit()

        assert _every_row() == before

    @pytest.mark.usefixtures("seed_periods")
    def test_it_takes_the_last_upgrade_and_keeps_an_earlier_ones(self, seed_user):
        """Upgraded over Jan 12's payment, then over Jan 20's: the revert takes Jan 20's alone.

        Each run's rows carry its own transaction's instant, and the SQL takes
        the last.
        """
        card = add_card(seed_user)
        statements = Statements.of(seed_user, card)
        statements.payment()
        upgrade()
        [earlier] = transfers_into(card)
        statements.payment(
            Decimal("250.00"), card_on=date(2026, 1, 19), paid_on=date(2026, 1, 20),
        )
        before = _every_row()

        upgrade()
        assert len(transfers_into(card)) == 2
        db.session.connection().exec_driver_sql(M.HAND_REVERT_SQL)
        db.session.commit()

        assert _every_row() == before
        assert transfers_into(card) == [earlier]


def _upgrade_uncommitted():
    """Run the revision's ``upgrade`` on the test connection and leave its transaction open."""
    with patch.object(M.op, "get_bind", return_value=db.session.connection()):
        M.upgrade()


#: Each table a deferred rule queues an event on for the upgrade's rows: the
#: side-record figure (transfers), the side-record band and the books boundary
#: (side records), and the matched line's books boundary (members).
_QUEUED_ON = ("transfers", "transaction_entries", "statement_match_members")


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("table", _QUEUED_ON)
class TestTheRulesEventsAreFired:
    """A later migration of the same deploy may alter each table the upgrade queued events on."""

    def test_the_upgrade_leaves_no_pending_event_to_refuse_an_alter(self, seed_user, table):
        """Converted and not yet committed, as a deploy's migrations run: the ALTER is legal."""
        card = add_card(seed_user)
        Statements.of(seed_user, card).payment()
        the_columns_it_knew()

        _upgrade_uncommitted()
        db.session.execute(text(
            f"ALTER TABLE budget.{table} ADD COLUMN probe_after_the_conversion integer"
        ))

        db.session.rollback()

    def test_without_firing_them_the_alter_is_refused(self, seed_user, table):
        """The control: the same writes, their events left queued: PostgreSQL refuses the ALTER."""
        card = add_card(seed_user)
        Statements.of(seed_user, card).payment()
        the_columns_it_knew()
        bind = db.session.connection()
        M.refuse_unpairable(bind)
        M.record(bind, M.card_payments(bind))

        with pytest.raises(DBAPIError, match="pending trigger events"):
            db.session.execute(text(
                f"ALTER TABLE budget.{table} ADD COLUMN probe_after_the_conversion integer"
            ))

        db.session.rollback()
