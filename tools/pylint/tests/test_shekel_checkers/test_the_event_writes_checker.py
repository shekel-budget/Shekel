"""The checker that keeps the one writer of money that moved."""

import ast

import astroid
import pytest
from pylint.testutils import CheckerTestCase

from shekel_checkers import ShekelMoneyMovedWriteChecker
from shekel_checkers.event_writes import (
    _A_TRANSFERS_AMOUNT,
    _EVENT_MODELS,
    _PLAN_COLUMN_WRITERS,
    _THEIR_COLUMNS,
)

from _repo_root import REPO_ROOT

_SOME_SERVICE = "app.services.reconcile_service._purchases"
_THE_WRITER = "app.services.money_writer._event"


class TestShekelMoneyMovedWriteChecker(CheckerTestCase):
    """``shekel-money-moved-write``: moved money is written by ``money_writer`` alone."""

    CHECKER_CLASS = ShekelMoneyMovedWriteChecker

    def _said(self, source: str, module: str = _SOME_SERVICE) -> list[str]:
        """Return what the checker names as written in *source*, one word per message."""
        self.walk(astroid.parse(source, module_name=module))
        messages = self.linter.release_messages()
        assert {message.msg_id for message in messages} <= {"shekel-money-moved-write"}
        return [message.args[0] for message in messages]

    @pytest.mark.parametrize(
        "column", sorted({*_THEIR_COLUMNS, *_PLAN_COLUMN_WRITERS, _A_TRANSFERS_AMOUNT}),
    )
    @pytest.mark.parametrize("written", [
        "entry.{0} = said",
        "entry.{0}, other = said, 1",
        "entry.{0} += said",
        "setattr(entry, '{0}', said)",
        "db.session.query(Anything).filter(this).update({{'{0}': said}})",
        "db.session.query(Anything).update({{Anything.{0}: said}})",
        "update(Anything).values({0}=said)",
        "update(Anything).values(dict({0}=said))",
    ])
    def test_each_column_each_way(self, column, written):
        """A column of moved money, written each way there is, in a service that is not the writer."""
        source = written.format(column)

        assert self._said(source) == [column]
        assert not self._said(source, _THE_WRITER)

    @pytest.mark.parametrize("model", sorted(_EVENT_MODELS))
    @pytest.mark.parametrize("built", ["{0}(amount=said)", "models.{0}()"])
    def test_a_row_built(self, model, built):
        """A row of any of the four tables, built outside the writer."""
        assert self._said(built.format(model)) == [model]
        assert not self._said(built.format(model), _THE_WRITER)

    @pytest.mark.parametrize("changed", [
        "db.session.query(TransactionEntry).filter(this).update({'amount': said})",
        "db.session.query(TransactionEntry).filter(this).delete(synchronize_session=False)",
        "db.session.query(models.StatementMatchMember).delete()",
        "db.session.execute(update(TransactionEntry).where(this).values(amount=said))",
        "db.session.execute(delete(TransactionEntry.__table__))",
        "db.session.execute(insert(TransactionEntry).values(rows))",
        "pg_insert(TransactionEntry.__table__)",
    ])
    def test_a_statement_that_changes_rows(self, changed):
        """The table named is enough: a statement can change an amount, which no column says."""
        assert self._said(changed) == ["a row of money that moved"]
        assert not self._said(changed, _THE_WRITER)

    @pytest.mark.parametrize("left_alone", [
        # Read, compared and passed on.
        "day = entry.settled_on",
        "found = entry.reconciled_by_id == balance.id",
        "made = Shown(settled_on=day, purchased_on=day)",
        "db.session.query(TransactionEntry).filter(this).all()",
        # A dict filled from a query of the table: the query is what it is handed.
        "held.update(db.session.query(TransactionEntry).filter(this))",
        # Columns other tables have as well: a name alone cannot say whose is written.
        "entry.amount = said",
        "account.account_id = said",
        # Other tables' rows, and columns whose names only end alike.
        "db.session.query(Transaction).filter(this).update({'is_deleted': True})",
        "db.session.query(BankStatementLine).delete()",
        "transfer.settled_figure_source_id = said",
        "setattr(entry, column, said)",
    ])
    def test_what_is_no_write_of_it(self, left_alone):
        """Reading is anyone's, and so is what the name does not settle."""
        assert not self._said(left_alone)

    def test_a_plans_own_column_in_the_modules_that_write_it(self):
        """The balance a transfer still to be paid comes after.

        Each module is let write its own columns and no other, and none can build a row.
        """
        for column, writers in _PLAN_COLUMN_WRITERS.items():
            for module in writers:
                assert not self._said(f"plan.{column} = said", module), (column, module)
                assert self._said("entry.purchased_on = said", module) == ["purchased_on"]
                assert self._said("TransactionEntry()", module) == ["TransactionEntry"]

    @pytest.mark.parametrize("column", ["settled_on", "settled_day_basis_id", "reconciled_by_id"])
    def test_no_module_writes_a_bill_rows_day_or_balance(self, column):
        """The bill row lost its own three at step#6236, so its status code writes none."""
        for module in (
            "app.services.status_seam._seam", "app.services.status_seam._covering",
        ):
            assert self._said(f"row.{column} = said", module) == [column], module

    def test_a_neighbour_of_a_module_let_through_is_not(self):
        """The next file in the same package, and a package whose name begins alike."""
        for module in (
            "app.services.status_seam._record",
            "app.services.transfer_service._status",
            "app.services.money_writer_helpers",
            "app.routes.money_writer",
        ):
            assert self._said("row.settled_on = day", module) == ["settled_on"], module


class TestTheNamesAreTheTablesOwn:
    """The checker's lists against the code they are about, so neither can go stale unseen."""

    @staticmethod
    def _columns() -> dict[str, set[str]]:
        """Each column's name, with the models and shared parts of models that state it."""
        stated: dict[str, set[str]] = {}
        for path in sorted((REPO_ROOT / "app" / "models").rglob("*.py")):
            for one in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(one, ast.ClassDef):
                    continue
                for line in one.body:
                    if (
                        isinstance(line, ast.Assign)
                        and isinstance(line.value, ast.Call)
                        and isinstance(line.value.func, ast.Attribute)
                        and line.value.func.attr == "Column"
                    ):
                        stated.setdefault(line.targets[0].id, set()).add(one.name)
        return stated

    def test_a_column_said_to_be_theirs_alone_is(self):
        """No other model states one, so refusing its name refuses no one else's write."""
        stated = self._columns()

        assert {name: stated.get(name, set()) - _EVENT_MODELS for name in _THEIR_COLUMNS} == {
            name: set() for name in _THEIR_COLUMNS
        }
        assert all(stated.get(name) for name in _THEIR_COLUMNS), "each is a column still"

    def test_each_model_and_each_module_let_through_is_there(self):
        """A model renamed or a file moved would leave a line that guards nothing."""
        models = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (REPO_ROOT / "app" / "models").glob("*.py")
        )
        for model in _EVENT_MODELS:
            assert f"\nclass {model}(" in models, model
        for column, writers in _PLAN_COLUMN_WRITERS.items():
            for module in writers:
                path = REPO_ROOT.joinpath(*module.split(".")).with_suffix(".py")
                assert f".{column} = " in path.read_text(encoding="utf-8"), (column, module)

    def test_a_transfers_amount_is_stored_under_that_name_on_it_alone(self):
        """One model has it, so refusing the name refuses no one else's write."""
        having = [
            path.name for path in (REPO_ROOT / "app" / "models").rglob("*.py")
            if f"\n    {_A_TRANSFERS_AMOUNT} = " in path.read_text(encoding="utf-8")
        ]

        assert having == ["transfer.py"]
