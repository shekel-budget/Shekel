"""
Shekel Budget App -- what Shekel showed, written down: ``budget.kept_forecasts`` and its two
parts (step#7101, task#7882)

What the database holds of a forecast kept on a payday: one a day an account, each thing its
balances are made of once, each amount still to come once a day; that no part of one is ever
changed or picked off, that all of it goes with its account, and that the revision that makes
the tables goes both ways, its way down refusing while a forecast is stored.

Every case that reaches the DEFERRED delete arm COMMITS: a deferred trigger fires at commit, so
one that asserted on the flush alone would grade nothing.  Figures are made up.  Drift between
the models and the migration is the test database builder's own refusal, and the census of the
append-only arms ``test_append_only``'s.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import exc, text

from app import ref_cache
from app.audit_infrastructure import AUDITED_TABLES
from app.enums import ItemlessMoneyEnum
from app.extensions import db
from app.models.account import Account
from app.models.kept_forecast import (
    KeptForecast,
    KeptForecastImmutableError,
    KeptForecastItem,
    KeptForecastMove,
)
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    refused_by_database_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "490b55ccd3b5_what_shekel_showed_is_written_down.py",
)

_JAN_16 = date(2026, 1, 16)
_FEB_3 = date(2026, 2, 3)
_FEB_10 = date(2026, 2, 10)
_LAST_SAVED_DAY = date(2026, 5, 21)

_PARTS = (KeptForecast, KeptForecastItem, KeptForecastMove)
_TABLES = tuple(part.__tablename__ for part in _PARTS)

#: A column of each table a statement typed by hand would change to make a forecast come true.
_FIGURES = {
    "kept_forecasts": "reaches_to = DATE '2027-01-01'",
    "kept_forecast_items": "moved = 9.99",
    "kept_forecast_moves": "amount = 9.99",
}


def _savings(seed_user, name="Savings"):
    """A committed savings account of *seed_user*'s."""
    account = create_account_of_type(seed_user, db.session, "Savings", name)
    db.session.commit()
    return account


def _forecast(account, *items, kept_on=_JAN_16, reaches_to=_LAST_SAVED_DAY):
    """Stage *account*'s forecast of *kept_on* holding *items*; returns it flushed."""
    forecast = KeptForecast(
        account_id=account.id, kept_on=kept_on, reaches_to=reaches_to, items=list(items),
    )
    db.session.add(forecast)
    db.session.flush()
    return forecast


def _bill(number, *moves, name="Electricity", moved="0.00", **which):
    """The bill of definition *number*, having moved *moved*, with *moves* still to come."""
    return KeptForecastItem(
        **({"transaction_template_id": number} | which),
        name=name, moved=Decimal(moved), moves=list(moves),
    )


def _opening(moved="1000.00", **which):
    """What the account opened with."""
    return KeptForecastItem(
        money_kind_id=ref_cache.itemless_money_kind_id(ItemlessMoneyEnum.OPENING),
        moved=Decimal(moved), **which,
    )


def _move(amount="-90.00", lands_on=_FEB_3, **occurrence):
    """One amount still to come, of the occurrence given."""
    return KeptForecastMove(amount=Decimal(amount), lands_on=lands_on, **occurrence)


def _kept(account):
    """A whole forecast, committed: the ids of itself, its bill and the bill's amount."""
    forecast = _forecast(account, _opening(), _bill(7, _move(place_in_line=3)))
    db.session.commit()
    bill = next(item for item in forecast.items if item.name is not None)
    return dict(zip(_TABLES, (forecast.id, bill.id, bill.moves[0].id), strict=True))


def _rows_left():
    """How many rows each of the three tables holds."""
    return [db.session.query(part).count() for part in _PARTS]


class TestWhatAForecastHolds:
    """One a day, and each thing in it once."""

    def test_what_it_was_written_with_is_what_it_reads(self, app, seed_user):
        """An opening, a bill part paid, a transfer of the bill's number, and one on its own."""
        with app.app_context():
            account = _savings(seed_user)
            _forecast(
                account,
                _opening(),
                _bill(
                    7, _move("-45.00", place_in_line=3), _move("0.00", _FEB_10, record_id=88),
                    moved="-180.00",
                ),
                _bill(
                    None, _move("200.00", place_in_line=3), name="To Savings",
                    transfer_template_id=7,
                ),
                _bill(None, _move("25.00"), name="Once", transfer_id=7),
            )
            db.session.commit()
            db.session.expire_all()

            forecast = db.session.query(KeptForecast).one()
            assert (forecast.account_id, forecast.kept_on, forecast.reaches_to) == (
                account.id, _JAN_16, _LAST_SAVED_DAY,
            )
            assert {
                (item.transaction_template_id, item.transfer_template_id, item.transfer_id,
                 item.money_kind_id is not None, item.name, item.moved): sorted(
                     (move.place_in_line or 0, move.record_id or 0, move.lands_on, move.amount)
                     for move in item.moves
                 )
                for item in forecast.items
            } == {
                (None, None, None, True, None, Decimal("1000.00")): [],
                (7, None, None, False, "Electricity", Decimal("-180.00")): [
                    (0, 88, _FEB_10, Decimal("0.00")), (3, 0, _FEB_3, Decimal("-45.00")),
                ],
                (None, 7, None, False, "To Savings", Decimal("0.00")): [
                    (3, 0, _FEB_3, Decimal("200.00")),
                ],
                (None, None, 7, False, "Once", Decimal("0.00")): [
                    (0, 0, _FEB_3, Decimal("25.00")),
                ],
            }

    def test_an_account_keeps_one_a_day(self, app, seed_user):
        """A second on Jan 16 is refused; another account's, and the next payday's, are not."""
        with app.app_context():
            account = _savings(seed_user)
            _forecast(account)
            _forecast(account, kept_on=date(2026, 1, 30))
            _forecast(seed_user["account"])
            db.session.commit()

            with pytest.raises(
                exc.IntegrityError, match="uq_kept_forecasts_account_id_kept_on",
            ):
                _forecast(account)
            db.session.rollback()
            assert _rows_left() == [3, 0, 0]

    def test_it_reaches_its_own_day_at_least(self, app, seed_user):
        """Read on the last saved day it says that day alone; a day short of it is refused."""
        with app.app_context():
            account = _savings(seed_user)
            _forecast(account, reaches_to=_JAN_16)
            db.session.commit()

            with pytest.raises(
                exc.IntegrityError, match="ck_kept_forecasts_reaches_its_own_day",
            ):
                _forecast(account, kept_on=_FEB_3, reaches_to=date(2026, 2, 2))
            db.session.rollback()

    @pytest.mark.parametrize(
        ("rule", "wrong"),
        [
            pytest.param(
                "ck_kept_forecast_items_is_one_thing",
                lambda: [_bill(7, transfer_template_id=7)],
                id="a bill and a transfer at once",
            ),
            pytest.param(
                "ck_kept_forecast_items_is_one_thing",
                lambda: [_bill(None)],
                id="nothing at all",
            ),
            pytest.param(
                "ck_kept_forecast_items_an_item_has_its_name",
                lambda: [_bill(7, name=None)],
                id="a bill with no name",
            ),
            pytest.param(
                "ck_kept_forecast_items_an_item_has_its_name",
                lambda: [_opening(name="Opening")],
                id="money no item holds, named",
            ),
            pytest.param(
                "uq_kept_forecast_items_once_a_forecast",
                lambda: [_bill(7), _bill(7, name="Electric")],
                id="one bill twice",
            ),
            pytest.param(
                "uq_kept_forecast_items_once_a_forecast",
                lambda: [_opening(), _opening("5.00")],
                id="the opening twice",
            ),
            pytest.param(
                "ck_kept_forecast_moves_one_occurrence",
                lambda: [_bill(7, _move(place_in_line=3, record_id=88))],
                id="an amount of two occurrences",
            ),
            pytest.param(
                "ck_kept_forecast_moves_positive_place_in_line",
                lambda: [_bill(7, _move(place_in_line=0))],
                id="a place before the first",
            ),
            pytest.param(
                "uq_kept_forecast_moves_once_a_day",
                lambda: [_bill(7, _move(place_in_line=3), _move("-1.00", place_in_line=3))],
                id="one occurrence twice on a day",
            ),
            pytest.param(
                "uq_kept_forecast_moves_once_a_day",
                lambda: [_bill(None, _move(), _move("-1.00"), transfer_id=7)],
                id="a transfer of its own twice on a day",
            ),
        ],
    )
    def test_a_part_that_makes_no_sense_is_refused(self, app, seed_user, rule, wrong):
        """Each by the rule that is there for it, and the forecast around it with it."""
        with app.app_context():
            account = _savings(seed_user)

            with pytest.raises(exc.IntegrityError, match=rule):
                _forecast(account, *wrong())
            db.session.rollback()

            assert _rows_left() == [0, 0, 0]


class TestItIsNeverChanged:
    """The database refuses every edit, and lets a forecast go with its account alone."""

    @pytest.mark.parametrize("table", _TABLES)
    def test_an_edit_typed_by_hand_is_refused(self, app, seed_user, table):
        """The row is there and the statement names it: one that matched none would pass."""
        with app.app_context():
            row_id = _kept(_savings(seed_user))[table]

            with refused_by_database_rule(f"{table} is append-only; UPDATE rejected"):
                db.session.execute(text(
                    f"UPDATE budget.{table} SET {_FIGURES[table]} WHERE id = :i"
                ), {"i": row_id})
            db.session.rollback()

    @pytest.mark.parametrize("table", _TABLES)
    def test_no_part_is_picked_off_while_its_account_stands(self, app, seed_user, table):
        """Refused at COMMIT, and the whole forecast is still there."""
        with app.app_context():
            row_id = _kept(_savings(seed_user))[table]

            db.session.execute(
                text(f"DELETE FROM budget.{table} WHERE id = :i"), {"i": row_id},
            )
            with refused_by_database_rule(f"{table} is append-only; DELETE rejected"):
                db.session.commit()
            db.session.rollback()

            assert _rows_left() == [1, 2, 1]

    @pytest.mark.parametrize("part", _PARTS)
    def test_the_app_names_the_refusal(self, app, seed_user, part):
        """An edit and a delete through the models each raise Shekel's own error."""
        with app.app_context():
            row_id = _kept(_savings(seed_user))[part.__tablename__]

            row = db.session.get(part, row_id)
            row.id = row_id + 1000
            with pytest.raises(KeptForecastImmutableError, match="UPDATE rejected"):
                db.session.flush()
            db.session.rollback()

            db.session.delete(db.session.get(part, row_id))
            with pytest.raises(KeptForecastImmutableError, match="DELETE rejected"):
                db.session.flush()
            db.session.rollback()

    def test_an_account_takes_its_forecasts_with_it(self, app, seed_user):
        """All three rows of its own go, at COMMIT, and another account's stay."""
        with app.app_context():
            going = _savings(seed_user, "Going")
            going_id = going.id
            _kept(going)
            _kept(_savings(seed_user, "Staying"))
            db.session.expunge_all()

            db.session.execute(
                text("DELETE FROM budget.accounts WHERE id = :i"), {"i": going_id},
            )
            db.session.commit()

            assert db.session.get(Account, going_id) is None
            assert _rows_left() == [1, 2, 1]


class TestAuditAndMigration:
    """The audit trigger, and the revision's round trip on this test's clone."""

    #: What the revision makes, by name: the tables, their triggers, and the shared function.
    _CENSUS = text(
        "SELECT "
        "(SELECT array_agg(table_schema || '.' || table_name ORDER BY table_name) "
        " FROM information_schema.tables "
        " WHERE table_name LIKE 'kept_forecast%' OR table_name = 'itemless_money_kinds'), "
        "(SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        " WHERE c.relname LIKE 'kept_forecast%' AND t.tgname LIKE 'ck\\_append\\_only%'), "
        "(SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'audit\\_kept\\_forecast%'), "
        "(SELECT count(*) FROM pg_proc WHERE proname = 'refuse_append_only_change')"
    )
    _AT_HEAD = (
        [
            "ref.itemless_money_kinds", "budget.kept_forecast_items",
            "budget.kept_forecast_moves", "budget.kept_forecasts",
        ],
        9, 3, 1,
    )

    @pytest.mark.parametrize("table", _TABLES)
    def test_each_part_is_in_the_change_log(self, app, seed_user, table):
        """The row's INSERT is recorded once, under its own id."""
        with app.app_context():
            assert ("budget", table) in AUDITED_TABLES
            row_id = _kept(_savings(seed_user))[table]

            assert db.session.execute(text(
                "SELECT operation FROM system.audit_log "
                "WHERE table_name = :t AND row_id = :i"
            ), {"t": table, "i": row_id}).scalars().all() == ["INSERT"]

    def test_the_revision_goes_both_ways(self, app):
        """Down drops all it made and keeps the shared function; up makes it all again."""
        with app.app_context():
            assert tuple(db.session.execute(self._CENSUS).one()) == self._AT_HEAD
            run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == (None, 0, 0, 1)
            run_migration_callable(_MIGRATION.upgrade, db.session)
            db.session.commit()
            assert tuple(db.session.execute(self._CENSUS).one()) == self._AT_HEAD

    def test_the_way_down_refuses_while_a_forecast_is_stored(self, app, seed_user):
        """It names the account and how many it holds, and drops nothing."""
        with app.app_context():
            account = _savings(seed_user)
            _kept(account)
            _forecast(account, kept_on=date(2026, 1, 30))
            db.session.commit()

            with pytest.raises(
                RuntimeError, match=rf"are stored \(account {account.id} \(2\)\)",
            ):
                run_migration_callable(_MIGRATION.downgrade, db.session)
            db.session.rollback()

            assert tuple(db.session.execute(self._CENSUS).one()) == self._AT_HEAD
            assert _rows_left() == [2, 2, 1]
