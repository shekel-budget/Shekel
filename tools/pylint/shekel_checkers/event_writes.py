"""One writer for money that moved: ``shekel-money-moved-write`` (W9911).

A purchase, a payment, a transfer's two sides and what a bank line is matched to are
recorded, changed and removed by ``app.services.money_writer`` alone (step#6235).  Its acts do
what a bare write forgets: raise the version a page compares, free or keep the bank line, and
move the balance the money was in.  So a write anywhere else is refused.

**step#6236 takes three of the names out**, when the bill row's own copy of its settle day and
balance goes, and **step#6237 this module with the tables it names**: the new ones are
written by the writer from the first.
"""

from astroid import nodes

from pylint.checkers import BaseChecker

from ._common import (
    _bulk_written_names,
    _called_name_in,
    _module_in_allowlist,
    _setattr_name,
)

_WRITER_MODULES = frozenset({"app.services.money_writer"})

#: The models whose rows are money that moved, or what a bank line is matched to.
_EVENT_MODELS = frozenset({
    "TransactionEntry",
    "StatementMatch",
    "StatementMatchMember",
    "StatementMatchCreation",
})

#: The columns no other model has.  ``amount``, ``description``, ``account_id``, ``match_id``
#: and the owner are left out: other models have them, and a name alone cannot say whose is
#: written.
_THEIR_COLUMNS = frozenset({
    "covers_settlement",
    "created_definition_version_id",
    "created_version_id",
    "expense_transfer_id",
    "figure_source_id",
    "income_transfer_id",
    "purchased_on",
    "transaction_entry_id",
})

#: How much a paid transfer moved and who said so: one attribute over two columns, stored on
#: the transfer and on no other model until step#6237.
_A_TRANSFERS_AMOUNT = "settled_figure_pair"

#: The columns a PLAN has too, each with the modules that write the plan's own.  The bill
#: row's three go at step#6236.  The transfer's says which balance a payment still to be made
#: comes after, and stays.
_PLAN_COLUMN_WRITERS = {
    "settled_on": frozenset({"app.services.settle_day_writer"}),
    "settled_day_basis_id": frozenset({"app.services.settle_day_writer"}),
    "reconciled_by_id": frozenset({
        "app.services.status_seam._covering",
        "app.services.status_seam._seam",
    }),
    "after_balance_id": frozenset({
        "app.services.transfer_service._balance_question",
        "app.services.transfer_service._card_dates",
        "app.services.transfer_service._endpoints",
        "app.services.transfer_service._typed_balance",
    }),
}

#: The calls that name the table a statement is on, and the methods that then change it.
_STATEMENT_ON = frozenset({"query"})
_CHANGES_ROWS = frozenset({"update", "delete"})
#: The statements that change rows by themselves: ``update(TransactionEntry)``.
_CHANGING_STATEMENTS = frozenset({"update", "delete", "insert", "pg_insert"})


def _refused_here(node: nodes.NodeNG, column: str) -> bool:
    """Return whether *node*'s module may not write *column*.

    ``False`` for a column that is none of these tables', and in a module that writes a
    plan's column of the same name.
    """
    if column in _THEIR_COLUMNS or column == _A_TRANSFERS_AMOUNT:
        return True
    writers = _PLAN_COLUMN_WRITERS.get(column)
    return writers is not None and not _module_in_allowlist(node, writers)


def _names_an_event_model(node: nodes.Call) -> bool:
    """Return whether *node*'s first argument is one of :data:`_EVENT_MODELS`, or its table."""
    if not node.args:
        return False
    named = node.args[0]
    if isinstance(named, nodes.Attribute) and named.attrname == "__table__":
        named = named.expr
    if isinstance(named, nodes.Attribute):
        return named.attrname in _EVENT_MODELS
    return isinstance(named, nodes.Name) and named.name in _EVENT_MODELS


def _changes_event_rows(node: nodes.Call) -> bool:
    """Return whether *node* changes or deletes rows of these tables by a statement.

    ``query(TransactionEntry).filter(...).update({...})``, read back along the chain it is
    called on, and ``update(TransactionEntry)``.  ``held.update(query(TransactionEntry))``
    fills a dict, and is not one: the query is what it is handed.
    """
    if _called_name_in(node, _CHANGING_STATEMENTS) and _names_an_event_model(node):
        return True
    if not (
        isinstance(node.func, nodes.Attribute) and node.func.attrname in _CHANGES_ROWS
    ):
        return False
    link = node.func.expr
    while isinstance(link, (nodes.Call, nodes.Attribute)):
        if isinstance(link, nodes.Attribute):
            link = link.expr
            continue
        if _called_name_in(link, _STATEMENT_ON) and _names_an_event_model(link):
            return True
        link = link.func
    return False


class ShekelMoneyMovedWriteChecker(BaseChecker):
    """Refuse a write of money that moved outside ``app.services.money_writer``.

    Four forms are matched: a column set on a row, the same by a literal ``setattr``, a row
    built, and a statement that changes or deletes rows.

    What it cannot see, so a reader of the diff must:

    * a column other models have too (:data:`_THEIR_COLUMNS` says which), a relationship set
      (``row.account = x``), a column deleted, and a name worked out as the code runs;
    * a row deleted (``db.session.delete(row)``), or put on or taken off a plan's or a match's
      list (``plan.entries.remove(row)``);
    * a statement that names the table another way: the model under another name, one of its
      columns (``query(TransactionEntry.id)``), a method of its table, a bulk mapping, SQL text;
    * a call of ``settle_day_writer.record_settle_day`` on a payment, until step#6236.

    A plan still hands out its live rows (``leg.record``, a bill's ``entries``), so each of these
    can be written by mistake until step#6237 takes the table away.
    """

    name = "shekel-money-moved-write"
    msgs = {
        "W9911": (
            "%s is written outside app.services.money_writer; call the act that says what "
            "happened (record, edit, remove, move_account, state_bank_day, in_balance, "
            "attach, release)",
            "shekel-money-moved-write",
            "A purchase, a payment, a transfer's side and what a bank line is matched to have "
            "one writer, app.services.money_writer. Its acts raise the version an open page "
            "compares, free or keep the matched bank line, and move the balance the money "
            "was in; a bare write forgets all three. The modules that write a "
            "plan's own column of the same name are listed in the checker.",
        ),
    }

    def visit_assignattr(self, node: nodes.AssignAttr) -> None:
        """Flag ``<x>.settled_on = ...`` and the other columns, set on a row."""
        self._report_columns(node, [node.attrname])

    def visit_call(self, node: nodes.Call) -> None:
        """Flag a row built, a literal ``setattr``, and a statement that changes rows."""
        if _module_in_allowlist(node, _WRITER_MODULES):
            return
        built = _called_name_in(node, _EVENT_MODELS)
        if built is not None:
            self.add_message("shekel-money-moved-write", node=node, args=(built,))
        elif _changes_event_rows(node):
            self.add_message(
                "shekel-money-moved-write", node=node, args=("a row of money that moved",),
            )
        else:
            named = _setattr_name(node)
            self._report_columns(
                node, _bulk_written_names(node) if named is None else [named],
            )

    def _report_columns(self, node: nodes.NodeNG, columns: "list[str]") -> None:
        """Report the first of *columns* that *node*'s module may not write."""
        if _module_in_allowlist(node, _WRITER_MODULES):
            return
        for column in columns:
            if _refused_here(node, column):
                self.add_message("shekel-money-moved-write", node=node, args=(column,))
                return
