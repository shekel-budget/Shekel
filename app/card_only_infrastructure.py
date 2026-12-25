"""Shared definitions for the rule that a card-only row names a credit card.

**Two tables hold rows only a revolving account may have**, and one rule
guards both, written once and installed once per table:

* ``budget.card_payment_settings``, a worked-out card payment (plan step
  ``credit_card:CC-6``, design 3.5; step#1033's design-loop comment of
  2026-11-02), :data:`CARD_PAYMENT_RULE`;
* ``budget.card_items``, the card's own items, the definitions its cash back,
  its interest and its fees are entries under (step#1247, ruling#6719),
  :data:`CARD_ITEM_RULE`.  Until that step the table held the Cash back item
  alone, as ``budget.card_cash_back_items`` (step#1038, ruling#5568), under
  :data:`CASH_BACK_RULE`, which the revisions of that day still install.

What makes an account a card is its type's ``has_revolving_credit`` flag
(:func:`app.services.account_projection.is_revolving`).  The doors refuse the
cases they can reach, each with a sentence: an account re-typed away from a
card while a payment or an item of the card names it
(:func:`app.utils.account_validation._validate_account_type_change`).  This
module is the backstop for every writer no door stands in front of -- a psql
session, a bulk statement, a seed.

**Each rule is its own functions and attachments, built from one
description** (:class:`CardOnlyRule`).  A migration installs the rule its
own point in history describes (``d1f4a7c2b8e5`` the payment's,
``b5c8e2d7f914`` the Cash back item's, ``c4d8f1a6e925`` the card items' in its
place), and the two scripts that build a database at head install
:data:`CARD_ONLY_RULES`.  One function checking both
tables would make the older revision install a body naming a table that does
not exist yet; one description instantiated per table keeps each revision's
SQL the SQL of its own day while the rule is still written once.

**The fact lives on three tables, so each rule takes three attachments**, the
lesson :mod:`app.deleted_row_infrastructure` records for two.  A card-only row
names an account, the account names its type, and the type carries the flag;
any one can move without the others:

* a card-only row is written, or re-pointed, onto a non-card (its row arm);
* the card is re-typed (its account arm);
* a type's flag is turned off (its type arm).  Only the seed sets the flag
  (``app/ref_seeds.py``), so this arm guards a changed seed or a hand edit.

The type is READ through the account, never copied onto the card-only row: a
composite key onto ``(account, type)`` would make this structural, at the
cost of a second home for each card's type (CLAUDE.md rule 14), which the
trigger does not need.

**The first two arms are deferred, and so graded on what the transaction
LEAVES.**  A writer may re-type a card and re-type it back, or delete the
card-only row after re-typing, inside one transaction; each re-reads the
state at commit rather than judging the row it fired for.

**The type arm is an ordinary trigger, checked at the end of its statement,
and names no column.**  An ``UPDATE OF has_revolving_credit`` list or a
``WHEN`` naming the flag would make the trigger DEPEND on the column, and
PostgreSQL then refuses to drop or retype it: every later migration of that
column would have to drop this rule first, and the bootstrap tests that
simulate a table behind its model (``tests/test_utils/test_db_errors.py``)
were refused exactly so.  So it fires on every update of a type row and asks
the flag itself, which costs one comparison per row, and immediate rather
than deferred because the seed rewrites every built-in type on every boot: a
deferred event per row would sit queued until commit, and a queued event
makes DDL on the table illegal until then.  A flag is turned off only after
the rows naming its cards are gone, in an earlier statement.

**The row arm LOCKS the card's account row**, ``FOR SHARE``, before it reads
the account's type, which serialises it with a concurrent re-type in either
order.  A re-type's ``UPDATE`` holds the account row until its commit, so a
card-only row's commit arriving while it is open waits, then reads the
committed type and refuses; a card-only row's commit that took the lock first
makes the re-type's ``UPDATE`` wait, and the re-type's own arm then sees the
committed row and refuses.  Without the lock each read the other's
uncommitted state as absent and both committed.  The lock is ``FOR SHARE``
because the arm runs at commit, after every write of its transaction, so
nothing later in it upgrades the lock.  **The TYPE row is not locked**: the
runtime role holds only ``SELECT`` on the ``ref`` schema
(``scripts/init_db_role.sql``), and a row lock needs ``UPDATE``.  So the type
arm is not serialised against the app's writes; its only writer is the seed,
which ``entrypoint.sh`` runs before the app serves a request.

**Three callers must produce identical infrastructure**, the contract
:mod:`app.append_only_infrastructure` states: the Alembic revision that
installs each rule, ``scripts/init_database.py`` (fresh database, no
migration chain) and ``scripts/build_test_template.py`` (re-applied
idempotently so the latest in-code definition wins).
``scripts/_template_checks.py`` counts :data:`CARD_ONLY_TRIGGERS` on every
database built at head.

**Caller contract: a rule's three tables must already exist.**
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

#: The table every rule's account arm attaches to.
_ACCOUNTS_TABLE = "budget.accounts"

#: The table every rule's type arm attaches to.
_TYPES_TABLE = "ref.account_types"


@dataclass(frozen=True)
class CardOnlyRule:
    """One table whose rows may name only a credit card, and its rule's names.

    Every card-only table names its card in a ``card_account_id`` column, so
    the column is the rule's, not a field.  Every name the rule installs is
    built from :attr:`stem` by one convention, so two rules cannot name a
    function or a trigger alike.

    Attributes:
        table: The card-only table, schema-qualified.
        stem: What the rule's names are built from: ``card_payment`` names
            ``budget.check_card_payment_card_revolves`` and the triggers
            ``ck_card_payment_card_revolves_on_*``.
        row_arm: The last word of the row arm's trigger name.
        holds: What the refused account holds, as the refusal words it,
            already quoted for a PL/pgSQL string literal.
        only_a_card: The rule in one clause, quoted likewise.
    """

    table: str
    stem: str
    row_arm: str
    holds: str
    only_a_card: str

    @property
    def check_function(self) -> str:
        """Return the function that checks one account, schema-qualified."""
        return f"budget.check_{self.stem}_card_revolves"

    @property
    def trigger_function(self) -> str:
        """Return the function every attachment runs, schema-qualified."""
        return f"budget.{self.stem}_card_revolves"

    def trigger(self, arm: str) -> str:
        """Return the name of the trigger of *arm*: the row's, ``account`` or ``type``."""
        return f"ck_{self.stem}_card_revolves_on_{arm}"

    @property
    def triggers(self) -> tuple[tuple[str, str], ...]:
        """Return ``(trigger name, schema-qualified table)`` for each attachment."""
        return (
            (self.trigger(self.row_arm), self.table),
            (self.trigger("account"), _ACCOUNTS_TABLE),
            (self.trigger("type"), _TYPES_TABLE),
        )


#: A worked-out card payment's card (plan step ``credit_card:CC-6``).  Its
#: names are the ones revision ``d1f4a7c2b8e5`` installed.
CARD_PAYMENT_RULE = CardOnlyRule(
    table="budget.card_payment_settings",
    stem="card_payment",
    row_arm="settings",
    holds="a card payment''s settings",
    only_a_card="only a credit card can be a card payment''s card",
)

#: The card's one Cash back item (step#1038, ruling#5568), as revision
#: ``b5c8e2d7f914`` installed it.  **No database at head carries it**:
#: ``c4d8f1a6e925`` renamed the table and put :data:`CARD_ITEM_RULE` in its
#: place, and only those two revisions read this.
CASH_BACK_RULE = CardOnlyRule(
    table="budget.card_cash_back_items",
    stem="cash_back",
    row_arm="item",
    holds="a Cash back item",
    only_a_card="only a credit card can hold a Cash back item",
)

#: The card's own items: its cash back, its interest, its fees (step#1247).
CARD_ITEM_RULE = CardOnlyRule(
    table="budget.card_items",
    stem="card_item",
    row_arm="item",
    holds="an item only a card owns",
    only_a_card=(
        "only a credit card can hold a Cash back item, an Interest item or a "
        "Fees item"
    ),
)

#: Every rule a database at head carries, for the two scripts that build one.
CARD_ONLY_RULES: tuple[CardOnlyRule, ...] = (CARD_PAYMENT_RULE, CARD_ITEM_RULE)

#: ``(trigger name, schema-qualified table)`` for every attachment of every
#: rule at head.  Exported so the template check can count them.
CARD_ONLY_TRIGGERS: tuple[tuple[str, str], ...] = tuple(
    trigger for rule in CARD_ONLY_RULES for trigger in rule.triggers
)


def _firing(rule: CardOnlyRule) -> dict[str, tuple[str, str]]:
    """Return each attachment's kind and firing clause, by trigger name.

    Everything ``CREATE`` says before the name, and between the name and
    ``EXECUTE FUNCTION``.  The type arm names no column (the module docstring
    says why).

    Args:
        rule: The rule whose attachments these are.

    Returns:
        ``{trigger name: (kind, firing clause)}``, the clause's ``{table}``
        still to be filled.
    """
    return {
        rule.trigger(rule.row_arm): (
            "CONSTRAINT TRIGGER",
            "AFTER INSERT OR UPDATE OF card_account_id ON {table} "
            "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW",
        ),
        rule.trigger("account"): (
            "CONSTRAINT TRIGGER",
            "AFTER UPDATE OF account_type_id ON {table} "
            "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
            "WHEN (OLD.account_type_id IS DISTINCT FROM NEW.account_type_id)",
        ),
        rule.trigger("type"): (
            "TRIGGER",
            "AFTER UPDATE ON {table} FOR EACH ROW",
        ),
    }


def _check_function_sql(rule: CardOnlyRule) -> str:
    """Return the ``CREATE`` of *rule*'s check: does a card-only row name a non-card?

    The account is locked and read first, its type's flag second, each in a
    statement of its own: under ``READ COMMITTED`` each statement reads what
    is committed when it starts, so the flag is read after any wait for the
    lock.  An account deleted later in the transaction took its card-only row
    with it (each table's owner key cascades), so it has nothing left to
    check.

    Args:
        rule: The rule.

    Returns:
        The SQL.
    """
    return f"""
CREATE OR REPLACE FUNCTION {rule.check_function}(p_account_id integer)
RETURNS void AS $$
DECLARE
    v_type_id integer;
    v_revolving boolean;
BEGIN
    SELECT a.account_type_id INTO v_type_id
    FROM budget.accounts a
    WHERE a.id = p_account_id
    FOR SHARE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT t.has_revolving_credit INTO v_revolving
    FROM ref.account_types t
    WHERE t.id = v_type_id;
    IF v_revolving THEN
        RETURN;
    END IF;
    IF EXISTS (
        SELECT 1 FROM {rule.table} s
        WHERE s.card_account_id = p_account_id
    ) THEN
        RAISE EXCEPTION
            'account % has {rule.holds} but its type % is not '
            'a revolving credit type: {rule.only_a_card} '
            '(rule {rule.check_function})',
            p_account_id, v_type_id;
    END IF;
END;
$$ LANGUAGE plpgsql
"""


def _trigger_function_sql(rule: CardOnlyRule) -> str:
    """Return the ``CREATE`` of *rule*'s trigger function: which accounts to check.

    Args:
        rule: The rule.

    Returns:
        The SQL: the accounts each attachment's row can affect, each checked.
    """
    return f"""
CREATE OR REPLACE FUNCTION {rule.trigger_function}()
RETURNS TRIGGER AS $$
DECLARE
    v_account_id integer;
BEGIN
    IF TG_TABLE_NAME = 'account_types' THEN
        IF NOT (OLD.has_revolving_credit AND NOT NEW.has_revolving_credit) THEN
            RETURN NULL;
        END IF;
        FOR v_account_id IN
            SELECT s.card_account_id
            FROM {rule.table} s
            JOIN budget.accounts a ON a.id = s.card_account_id
            WHERE a.account_type_id = NEW.id
        LOOP
            PERFORM {rule.check_function}(v_account_id);
        END LOOP;
    ELSIF TG_TABLE_NAME = 'accounts' THEN
        PERFORM {rule.check_function}(NEW.id);
    ELSE
        PERFORM {rule.check_function}(NEW.card_account_id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""


def apply_card_only_rule(
    executor: Callable[[str], object], rule: CardOnlyRule,
) -> None:
    """Idempotently install *rule*'s two functions and three attachments.

    The functions are created or replaced, then every attachment is dropped
    and made again -- PostgreSQL has no ``CREATE TRIGGER IF NOT EXISTS`` -- so
    a second run leaves exactly what the first did.

    **Nothing to legalise first**: each revision that installs a rule creates
    its card-only table empty in the same transaction.

    Args:
        executor: Single-argument callable that runs a SQL string --
            ``op.execute`` inside a migration, ``lambda s:
            session.execute(text(s))`` elsewhere.  Errors propagate; the
            caller owns the transaction.
        rule: The rule to install.
    """
    executor(_check_function_sql(rule))
    executor(_trigger_function_sql(rule))
    firing = _firing(rule)
    for name, table in rule.triggers:
        kind, clause = firing[name]
        executor(f"DROP TRIGGER IF EXISTS {name} ON {table}")
        executor(
            f"CREATE {kind} {name} {clause.format(table=table)} "
            f"EXECUTE FUNCTION {rule.trigger_function}()"
        )


def remove_card_only_rule(
    executor: Callable[[str], object], rule: CardOnlyRule,
) -> None:
    """Drop every attachment of *rule*, then both its functions.

    Every statement uses ``IF EXISTS``, so this is idempotent and a clean
    no-op on a database that never carried the rule.

    Args:
        executor: As :func:`apply_card_only_rule`.
        rule: The rule to remove.
    """
    for name, table in rule.triggers:
        executor(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    executor(f"DROP FUNCTION IF EXISTS {rule.trigger_function}()")
    executor(f"DROP FUNCTION IF EXISTS {rule.check_function}(integer)")
