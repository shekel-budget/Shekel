"""the real card payments become transfers, matched to both statements

Revision ID: 078c307c3932
Revises: 3dc073ccf390
Create Date: 2026-12-21
Review: Josh, 2026-12-21 (ruling#5552: the real card payments take the CC
Paybacks' place; ruling#5573: the release records them, each matched to its
line on both statements; ruling#5572: the card's books open on checking's
first day, so every payment checking holds pays the card)

**step#1034's second migration** (its task#5584), under **ruling#5552**,
**ruling#5573** and **ruling#5572**.  :mod:`3dc073ccf390` put the old Credit
rows on the card and deleted the CC Payback rows, which stood in for card
payments they never matched; this revision records the payments the two
banks show::

    budget.transfer_templates        +1 one-time definition per payment
    budget.template_amount_versions  +1 price per definition
    budget.transfers                 +1 settled transfer, checking -> card
    budget.transaction_entries       +2 side records, one per account
    budget.statement_matches         +2, one per statement
    budget.statement_match_members   +4, each a line and its side record

**Which lines are a payment.**  Each bank's own words, restated from
``app.services.statement_match._vocabulary.SOURCE_WORDS`` because a migration
imports nothing from ``app``: Capital One names a payment made TO its card
``CAPITAL ONE <how> PYMT`` (``capital_one_card_ofx``, by the merchant's name),
and SECU files a line that paid another account the owner holds under the
category ``Financial Services/Credit Card Payment`` (``secu_checking_csv``).
A line counts as either when ANY import of that source said so, as
``_vocabulary.filed_merchants`` reads it.  So:

* **the card's payment lines**: on an active credit card, posted after its
  books open, named a payment by the card's statement, and answered by
  nothing (no match member names it and it is not skipped);
* **the paying lines**: the unanswered lines SECU files as paying another
  account, of an owner holding an active credit card, posted after their own
  account's books open and after the card's (a payment by then is inside the
  card's opening balance, and its card line is out of the first set for the
  same reason).

**A line of EITHER set brings its owner in.**  Read from the card's lines
alone, an owner who had added the card and not imported its file was in no
set: the upgrade passed and recorded nothing, over the CC Paybacks
:mod:`3dc073ccf390` had just deleted (measured on production's dump of
2026-12-22).  Checking's lines are read whatever the card's statement shows,
so one with no partner refuses the release.

**A pair is one card line and one paying line of the same owner whose figures
cancel** (``card.amount = -paying.amount``, the card's line money arriving,
checking's money leaving).  Measured on production's dump of 2026-12-21: 22
payments on each statement in 2026, every amount once, checking 0 to 4 days
after the card; 17 inside both books from 2026-03-28.  Pairing by amount alone
is what that measurement licenses, so the rule refuses everywhere it is not
one to one.

**What each pair becomes: a one-time transfer** (ruling **R-BAL20**, ruling#489
applied to the transfer twin), the shape
``app.services.one_time_transfer.place_one_time_transfer`` writes for the
Transfers page's "Does not repeat" and for step#5047's Transfer button, settled
as ``transfer_service.settle_transfer`` settles it and matched on both
statements as ``statement_match._accept.record_match`` records a match::

    budget.transfer_templates    user_id = the owner; from = the paying account;
                                 to = the card; category NULL (a bank line says
                                 money moved, not what for); is_active true;
                                 sort_order 0; name = the FREE NAME below
    template_amount_versions     one: the line's figure, unsigned, effective
                                 the owner's today (America/New_York), the day
                                 the button states a price from
    budget.transfers             status Paid; the definition's name and id;
                                 amount NULL, amount_source template (priced by
                                 its definition, ruling R-FI); due_date =
                                 occurs_on = checking's day (ruling R-BAL94);
                                 settled_figure = the line's figure, source
                                 resolved (a settle stating no figure books the
                                 definition's price, ``_settle.settle``, and a
                                 bank figure equal to it is no correction);
                                 pay_period_id = the saved paycheck holding
                                 checking's day (ruling#5260: the paycheck it
                                 left checking in); scenario = the baseline;
                                 on_card_from, first_due_on, category_id,
                                 notes and after_balance_id NULL
    two side records             (``status_seam._side._cover_side``) one per
                                 side by its side link, on that side's account,
                                 owner and author the owner, no amount and no
                                 figure source (the figure is the transfer's,
                                 ruling R-BAL366), description the leg label
                                 (``transfer_legs.leg_label``: "Transfer to
                                 <card>", "Transfer from <checking>"),
                                 purchased_on = settled_on = THAT SIDE'S OWN
                                 LINE'S day, basis observed, no clearing link,
                                 covers_settlement true, is_credit false
    two statement matches        one per account, applied_by_rule false (the
                                 owner's release made them, no standing rule);
                                 each with two members, its line and that
                                 side's record.  No ``statement_match_creations``
                                 row: no act made the transfer, so an Undo
                                 frees the line and keeps the payment

**Each side is dated by its own line**, as matching each statement's line to
its side writes it: checking's side on checking's day, the card's on the
card's.  So ``after_balance_id`` is NULL:
``transfer_service._card_dates.balance_it_came_after`` names a balance only for
a payment the plan had after it whose dates put it inside, and a one-time
transfer due on the day it left checking is never that (its due date is the
day any balance it came after was typed by, so ``_planned_after`` is false).

**The free name** is ``one_time_transfer.free_name``'s (step#5047), restated:
"<paying account> to <card>", the name ``transfer_service.create_transfer``
gives a transfer nobody named, else " (2)", " (3)" and on, the first no
definition of the owner's holds, archived ones included
(``uq_transfer_templates_user_name``), its stem cut to fit the column.

**Fail-closed, before any write.**  Each refusal names its lines or rows and
the repair, in this order:

* an owner holding a line of either set and more than one active card: the
  paying lines are bounded by THE card's books, and which card a checking line
  paid is not a fact the pairing may guess;
* a line of either set that does not pair one to one: no partner, two lines
  of one amount, or a card line of money leaving under a payment's name (a
  payment returned).  Every checking line is this case where the card's file
  was never imported (ruling#5573: production is not left half converted);
* the transfer doors' own refusals, stated here as their rule: a paying
  account that is a loan or a card (``transfer_service._validation
  ._reject_unmodeled_source``: no transfer leaves either); an archived paying
  account (ruling#4561: every door refuses one); a day after the owner's
  today (``status_seam.reject_future_settle_day``); a day no saved paycheck
  holds (``statement_match._scope.ReviewScope.period_holding``, restated
  narrower: the day before the first payday, or on or after the last saved
  one's start, which a saved paycheck after it would bound); no baseline
  scenario (``scenario_resolver.require_baseline_scenario``);
* **ADD's question** (ruling#5258, ruling#5461, which the Transfer button
  asks): a live transfer from the paying account into the card, in the
  baseline, in the paycheck a pair left checking in, not matched on both
  statements.  It could be that payment, and recorded beside it the money
  would count twice.  "The same paycheck" is this rule's reading of the
  button's "near its day": a payoff row is one per paycheck.  A transfer
  matched on one statement only also leaves its line answered, and so its
  partner unpaired, which the refusal above names too.

**Proved after the write, and refused if false**: no card payment line of
these owners is left unanswered, and no paying line either, and each transfer
stands as written: its definition, its one price, both side records on their
days and each matched, in a match of two members, to its own line.

**The deferred rules' events are fired here**, for 3dc073ccf390's reason: a
later migration of the same deploy alters these tables, and PostgreSQL refuses
``ALTER TABLE`` on a table holding pending trigger events.  The side-record
band (both tables), the books boundary (side records) and the matched line's
books boundary (members) are set IMMEDIATE, which checks every queued event
now, and DEFERRED again, as they were declared.

**Why SQL and not ``transfer_service``** (``CLAUDE.md``, Architecture: every
write of a transfer goes through it): a migration imports nothing from
``app``, and ``create_transfer`` refuses a settled status (ruling
**R-BAL379**).  So this revision writes the rows the doors write, and its
tests grade them against a twin pair made through those doors.

**A database with no such line passes untouched**: every refusal and every
write reads none, so a fresh database, and every test database, migrates as
before.

**Measured** on a copy of production's dump of 2026-12-21, the card added by
the create route's acts as ruling#5572 states (its payoff rows planned from the
current paycheck on) and its 2026 file imported, migrated to 3dc073ccf390:
every refusal held no row, and the upgrade wrote 17 transfers, each matched on
both statements.  Read back through the app, checking's balance moved by each
payment between its statement balances and nowhere else, and the card's by the
payments' sum; :data:`HAND_REVERT_SQL` then left every row of the six tables it
touches as it was before the upgrade.  The figures are in the lane's record,
not here: this repository is public.

**The downgrade refuses.**  The pre-deploy dump is the restore; by hand,
:data:`HAND_REVERT_SQL` deletes what this upgrade wrote, found by the
transfers it INSERTed already settled, which no door of the app writes
(ruling **R-BAL379**).

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "078c307c3932"
down_revision = "3dc073ccf390"
branch_labels = None
depends_on = None


def _ref_id(table: str, name: str) -> str:
    """Return a scalar subquery for one ``ref`` row's id by its NAME.

    A migration resolves a ref row by its name because the id is assigned by
    the sequence and differs between databases; application code never does
    this (``app.ref_cache`` is that door).

    Args:
        table: The ``ref`` table, unqualified.
        name: The row's ``name``.

    Returns:
        The parenthesised subquery.
    """
    return f"(SELECT id FROM ref.{table} WHERE name = '{name}')"


_PAID = _ref_id("statuses", "Paid")
_CANCELLED = _ref_id("statuses", "Cancelled")
_OBSERVED = _ref_id("settled_day_bases", "observed")
_RESOLVED = _ref_id("movement_figure_sources", "resolved")
_PRICED_BY_ITS_DEFINITION = _ref_id("amount_sources", "template")
_SECU_CHECKING = _ref_id("statement_sources", "secu_checking_csv")
_CAPITAL_ONE_CARD = _ref_id("statement_sources", "capital_one_card_ofx")

#: SECU's category, verbatim, for a line that paid another account the owner
#: holds (``_vocabulary.SOURCE_WORDS``, ``account_payment_categories``).
_PAID_AN_ACCOUNT_YOU_HOLD = "Financial Services/Credit Card Payment"

#: Capital One's ``LIKE`` pattern for a payment made to its card
#: (``_vocabulary.SOURCE_WORDS``, ``payment_received_names``).
_A_PAYMENT_TO_THE_CARD = "CAPITAL ONE % PYMT"

#: The owner's civil today, as ``app.utils.dates.display_today`` reads it.
_TODAY = "(now() AT TIME ZONE 'America/New_York')::date"

#: ``budget.transfer_templates.name``'s length, the one statement of it a free
#: name is cut to (``one_time_transfer.free_name``).
_NAME_LENGTH = 200

#: The first number a taken name is given (``one_time_transfer._FIRST_NUMBERED``).
_FIRST_NUMBERED = 2


def _inside_books(account: str, day: str) -> str:
    """Return the predicate "*account*'s books may record money moving on *day*".

    The books-boundary triggers' own comparison (``budget.books_hold``, a
    strict ``>``) of the day their own function says the books open.  An
    account with no opening record bounds nothing there, so ``IS NOT FALSE``
    reads that NULL as inside, as the trigger does.

    Args:
        account: The SQL expression for the account's id.
        day: The SQL expression for the day.

    Returns:
        The predicate.
    """
    return (
        f"budget.books_hold(budget.account_books_opened_on({account}), {day}) "
        "IS NOT FALSE"
    )


def _unanswered(line: str) -> str:
    """Return the predicate "nothing answers the bank line *line*".

    A line is answered when a match member names it or it is skipped, the
    two acts the statements page records for a line.

    Args:
        line: The alias of a ``budget.bank_statement_lines`` row.

    Returns:
        The predicate.
    """
    return (
        "NOT EXISTS (SELECT 1 FROM budget.statement_match_members mm "
        f"            WHERE mm.bank_statement_line_id = {line}.id) "
        "AND NOT EXISTS (SELECT 1 FROM budget.statement_line_skips sk "
        f"                WHERE sk.bank_statement_line_id = {line}.id)"
    )


def _said_by(line: str, source: str, words: str) -> str:
    """Return the predicate "an import of *source* said *words* of *line*".

    The walk ``_vocabulary.filed_merchants`` reads: line, sighting, import,
    each pair joined on its account as well as its id, and the merchant the
    sighting named.

    Args:
        line: The alias of a ``budget.bank_statement_lines`` row.
        source: The SQL expression for the ``ref.statement_sources`` id.
        words: A predicate over the sighting ``s`` and its merchant ``m``.

    Returns:
        The predicate.
    """
    return (
        "EXISTS (SELECT 1 FROM budget.statement_line_sightings s "
        "        JOIN budget.statement_imports i "
        "          ON i.id = s.import_id AND i.account_id = s.account_id "
        "        LEFT JOIN budget.merchants m "
        "          ON m.id = s.merchant_id AND m.account_id = s.account_id "
        f"       WHERE s.line_id = {line}.id AND s.account_id = {line}.account_id "
        f"         AND i.source_id = {source} AND {words})"
    )


#: Each owner's active credit cards: what ``movement_account.owner_accounts``
#: reads as the owner's cards.
_ACTIVE_CARDS = (
    "SELECT a.id AS card_id, a.user_id AS owner_id FROM budget.accounts a "
    "JOIN ref.account_types k ON k.id = a.account_type_id "
    "WHERE k.has_revolving_credit AND a.is_active"
)

#: SECU's filing of a line as paying another account the owner holds.
_FILED_AS_PAYING = f"s.source_category = {_PAID_AN_ACCOUNT_YOU_HOLD!r}"

#: The card's payment lines (module docstring).
_CARD_LINES = (
    "SELECT l.id AS line_id, l.account_id AS card_id, a.user_id AS owner_id, "
    "       l.posted_on, l.amount "
    "FROM budget.bank_statement_lines l "
    "JOIN budget.accounts a ON a.id = l.account_id "
    "JOIN ref.account_types k ON k.id = a.account_type_id "
    "WHERE k.has_revolving_credit AND a.is_active "
    f"AND {_inside_books('l.account_id', 'l.posted_on')} "
    f"AND {_unanswered('l')} "
    f"AND {_said_by('l', _CAPITAL_ONE_CARD, f'm.name LIKE {_A_PAYMENT_TO_THE_CARD!r}')}"
)

#: The paying lines (module docstring), one row per line.  The join on the
#: active cards keeps them to owners holding one, so an owner whose card's
#: statement shows no payment is reached by checking's.  Read for its rows only
#: once an owner holding two cards is refused, so the join finds one card each.
_PAYING_LINES = (
    "SELECT l.id AS line_id, l.account_id AS paying_id, a.user_id AS owner_id, "
    "       l.posted_on, l.amount "
    "FROM budget.bank_statement_lines l "
    "JOIN budget.accounts a ON a.id = l.account_id "
    f"JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = a.user_id "
    f"WHERE {_inside_books('l.account_id', 'l.posted_on')} "
    f"AND {_inside_books('c.card_id', 'l.posted_on')} "
    f"AND {_unanswered('l')} "
    f"AND {_said_by('l', _SECU_CHECKING, _FILED_AS_PAYING)}"
)

#: Every owner the conversion reaches: whoever holds a line of either set.
_OWNERS_IN_SCOPE = (
    f"SELECT owner_id FROM ({_CARD_LINES}) c "
    f"UNION SELECT owner_id FROM ({_PAYING_LINES}) k"
)

_OWNERS_WITH_CARDS_SQL = (
    f"SELECT o.owner_id FROM ({_OWNERS_IN_SCOPE}) o "
    f"JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = o.owner_id "
    "GROUP BY o.owner_id HAVING COUNT(*) > 1 ORDER BY o.owner_id"
)

#: Both sets' lines, each with the figure its pair is keyed by: the card
#: line's own amount, a paying line's negated, so a pair is one key.
_KEYED_LINES = (
    "SELECT line_id, owner_id, amount AS figure, true AS on_card "
    f"FROM ({_CARD_LINES}) c "
    "UNION ALL "
    "SELECT line_id, owner_id, -amount, false "
    f"FROM ({_PAYING_LINES}) k"
)

#: How a refusal names a bank line: what the statements page shows of it.
_A_LINE = (
    "format('line %s on %s, posted %s, %s', l.id, a.name, l.posted_on, l.amount)"
)

_UNPAIRED_SQL = (
    f"WITH keyed AS ({_KEYED_LINES}), "
    "unpaired AS ("
    "  SELECT owner_id, figure FROM keyed GROUP BY owner_id, figure "
    "  HAVING COUNT(*) FILTER (WHERE on_card) <> 1 "
    "      OR COUNT(*) FILTER (WHERE NOT on_card) <> 1 "
    "      OR figure <= 0"
    ") "
    f"SELECT {_A_LINE} FROM keyed "
    "JOIN unpaired USING (owner_id, figure) "
    "JOIN budget.bank_statement_lines l ON l.id = keyed.line_id "
    "JOIN budget.accounts a ON a.id = l.account_id "
    "ORDER BY l.posted_on, l.id"
)

#: Each pair, with what its writes read.  Read only once the refusals above
#: have run, so each line meets exactly one partner.
_PAIRS = (
    "SELECT c.owner_id, c.card_id, c.line_id AS card_line_id, "
    "       c.posted_on AS card_day, k.paying_id, k.line_id AS paying_line_id, "
    "       k.posted_on AS paying_day, c.amount AS figure, "
    "       (SELECT p.id FROM budget.pay_periods p "
    "         WHERE p.user_id = c.owner_id AND p.start_date <= k.posted_on "
    "           AND EXISTS (SELECT 1 FROM budget.pay_periods q "
    "                        WHERE q.user_id = p.user_id "
    "                          AND q.start_date > k.posted_on) "
    "         ORDER BY p.start_date DESC LIMIT 1) AS period_id, "
    "       (SELECT b.id FROM budget.scenarios b "
    "         WHERE b.user_id = c.owner_id AND b.is_baseline) AS scenario_id "
    f"FROM ({_CARD_LINES}) c "
    f"JOIN ({_PAYING_LINES}) k "
    "  ON k.owner_id = c.owner_id AND k.amount = -c.amount"
)

#: A pair's checking line, as a refusal names it.
_PAYING_LINE = (
    f"SELECT {_A_LINE} FROM ({_PAIRS}) pr "
    "JOIN budget.bank_statement_lines l ON l.id = pr.paying_line_id "
    "JOIN budget.accounts a ON a.id = l.account_id "
    "JOIN ref.account_types k ON k.id = a.account_type_id "
)

_FROM_A_LOAN_OR_CARD_SQL = (
    f"{_PAYING_LINE} WHERE k.has_amortization OR k.has_revolving_credit "
    "ORDER BY l.posted_on, l.id"
)

_FROM_AN_ARCHIVED_ACCOUNT_SQL = (
    f"{_PAYING_LINE} WHERE NOT a.is_active ORDER BY l.posted_on, l.id"
)

_AFTER_TODAY_SQL = (
    f"{_PAYING_LINE} WHERE pr.card_day > {_TODAY} OR pr.paying_day > {_TODAY} "
    "ORDER BY l.posted_on, l.id"
)

_IN_NO_SAVED_PAYCHECK_SQL = (
    f"{_PAYING_LINE} WHERE pr.period_id IS NULL ORDER BY l.posted_on, l.id"
)

_OWNERS_WITHOUT_A_BASELINE_SQL = (
    f"SELECT DISTINCT pr.owner_id::text FROM ({_PAIRS}) pr "
    "WHERE pr.scenario_id IS NULL ORDER BY 1"
)


def _matched_side(transfer: str, side: str) -> str:
    """Return the predicate "*transfer*'s *side* record is a match member".

    Args:
        transfer: The alias of a ``budget.transfers`` row.
        side: ``expense`` or ``income``, the side link's prefix.

    Returns:
        The predicate.
    """
    return (
        "EXISTS (SELECT 1 FROM budget.transaction_entries e "
        "        JOIN budget.statement_match_members mm "
        "          ON mm.transaction_entry_id = e.id "
        f"       WHERE e.{side}_transfer_id = {transfer}.id)"
    )


_HELD_ALREADY_SQL = (
    "SELECT DISTINCT format('transfer %s, %s, in the paycheck from %s', "
    "                       x.id, x.name, p.start_date), x.id "
    f"FROM ({_PAIRS}) pr "
    "JOIN budget.transfers x "
    "  ON x.user_id = pr.owner_id AND x.from_account_id = pr.paying_id "
    " AND x.to_account_id = pr.card_id AND x.pay_period_id = pr.period_id "
    " AND x.scenario_id = pr.scenario_id "
    "JOIN budget.pay_periods p ON p.id = x.pay_period_id "
    f"WHERE NOT x.is_deleted AND x.status_id <> {_CANCELLED} "
    f"AND NOT ({_matched_side('x', 'expense')} AND {_matched_side('x', 'income')}) "
    "ORDER BY x.id"
)

_MATCH_BY_HAND = (
    "Import each account's newest statement, then match each line by hand on "
    "its account's statements page (a loan payment to that loan's payment; a "
    "card payment both statements show to one transfer into the card), and "
    "deploy again."
)


def _refuse_if_any(bind: sa.Connection, sql: str, sentence: str) -> None:
    """Refuse, naming what is at fault, when *sql* selects any row.

    Args:
        bind: A SQLAlchemy connection.
        sql: A SELECT whose first column names one line, row or owner, ordered.
        sentence: What they are and how each is repaired; the count is put
            first, the names after, the diagnostic query last.

    Raises:
        RuntimeError: When *sql* selects a row.
    """
    named = [str(row[0]) for row in bind.execute(sa.text(sql))]
    if named:
        raise RuntimeError(
            f"{len(named)} {sentence}  {'; '.join(named)}.  "
            f"Diagnose with: {sql}"
        )


def refuse_unpairable(bind: sa.Connection) -> None:
    """Refuse the conversion while any payment cannot be recorded without a judgment.

    **Module-level so a test can DRIVE each refusal** (3dc073ccf390's
    pattern).  The cards first, because the paying lines read the owner's one
    card; the pairing next, because every later refusal reads the pairs.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming the count, what is at fault, the repair and the
            diagnostic query.
    """
    _refuse_if_any(
        bind, _OWNERS_WITH_CARDS_SQL,
        "owner(s) holding a card payment line no match answers hold more than "
        "one active credit card (auth.users ids below), and which card each "
        "checking payment paid is not this conversion's to guess.  Archive "
        "every card but the one the payments went to, or match each card's "
        "payment lines on both statements by hand, then deploy again.  Owners:",
    )
    _refuse_if_any(
        bind, _UNPAIRED_SQL,
        "bank statement line(s) do not pair one to one, by amount, as a "
        "payment the card shows and the checking line that paid it: each has "
        "no partner, shares its amount with another line, or is money the "
        f"card gave back under a payment's name.  {_MATCH_BY_HAND}  Lines:",
    )
    _refuse_if_any(
        bind, _FROM_A_LOAN_OR_CARD_SQL,
        "card payment(s) were paid from a loan or a card, which no transfer "
        "leaves (transfer_service._validation._reject_unmodeled_source).  "
        f"{_MATCH_BY_HAND}  Lines:",
    )
    _refuse_if_any(
        bind, _FROM_AN_ARCHIVED_ACCOUNT_SQL,
        "card payment(s) were paid from an archived account, which records "
        "nothing new (ruling#4561).  Restore the account under Accounts, then "
        "deploy again.  Lines:",
    )
    _refuse_if_any(
        bind, _AFTER_TODAY_SQL,
        "card payment(s) are posted after today on one statement or the "
        "other, and nothing is recorded as moved on a day not yet come "
        "(status_seam.reject_future_settle_day).  Deploy again once that day "
        "has come.  Lines:",
    )
    _refuse_if_any(
        bind, _IN_NO_SAVED_PAYCHECK_SQL,
        "card payment(s) left checking on a day no saved paycheck holds with "
        "a later one saved, so they have no paycheck to go in.  Set up the "
        "pay schedule so the paychecks reach past each, then deploy again.  "
        "Lines:",
    )
    _refuse_if_any(
        bind, _OWNERS_WITHOUT_A_BASELINE_SQL,
        "owner(s) holding card payments hold no baseline scenario, which every "
        "recorded payment is made in (scenario_resolver.require_baseline_"
        "scenario).  Owners (auth.users ids):",
    )
    _refuse_if_any(
        bind, _HELD_ALREADY_SQL,
        "transfer(s) from the paying account into the card, in the paycheck a "
        "card payment left checking in, are not matched on both statements, "
        "so each could be that payment, and recording the payment beside it "
        "would count the money twice (ruling#5258, ruling#5461).  Match it to "
        "the payment's line on both statements if it is that payment, or "
        "delete it if it is not, then deploy again.  Transfers:",
    )


def card_payments(bind: sa.Connection) -> list[dict]:
    """Return what the conversion writes for each pair, in the order it writes them.

    Read after :func:`refuse_unpairable`, which leaves every line one partner,
    every pair a paycheck and a baseline, and no transfer held already.  In
    checking's day order, then by its line, so the free names number the
    payments in the order they left checking.

    Args:
        bind: A SQLAlchemy connection.

    Returns:
        One dict per pair: the owner, both accounts and their names, both
        lines and their days, the figure, the paycheck and the scenario.
    """
    return [
        dict(row) for row in bind.execute(sa.text(
            "SELECT pr.*, pa.name AS paying_name, ca.name AS card_name "
            f"FROM ({_PAIRS}) pr "
            "JOIN budget.accounts pa ON pa.id = pr.paying_id "
            "JOIN budget.accounts ca ON ca.id = pr.card_id "
            "ORDER BY pr.paying_day, pr.paying_line_id"
        )).mappings()
    ]


def free_name(wanted: str, taken: set[str]) -> str:
    """Return *wanted*, numbered if need be so *taken* does not hold it.

    ``one_time_transfer.free_name`` (step#5047), restated: *wanted* itself
    when free, else ``wanted (2)``, ``wanted (3)`` and on, the first free, its
    stem cut so the whole fits the column.

    Args:
        wanted: The name a definition would take.
        taken: Every definition name the owner holds.

    Returns:
        The free name.
    """
    name = wanted[:_NAME_LENGTH]
    number = _FIRST_NUMBERED
    while name in taken:
        suffix = f" ({number})"
        name = wanted[:_NAME_LENGTH - len(suffix)] + suffix
        number += 1
    return name


_TAKEN_NAMES_SQL = "SELECT name FROM budget.transfer_templates WHERE user_id = :owner_id"

_DEFINITION_SQL = (
    "INSERT INTO budget.transfer_templates "
    "  (user_id, from_account_id, to_account_id, name, is_active, sort_order, category_id) "
    "VALUES (:owner_id, :paying_id, :card_id, :name, true, 0, NULL) RETURNING id"
)

_PRICE_SQL = (
    "INSERT INTO budget.template_amount_versions "
    "  (transfer_template_id, effective_date, amount) "
    f"VALUES (:template_id, {_TODAY}, :figure) RETURNING id"
)

_TRANSFER_SQL = (
    "INSERT INTO budget.transfers "
    "  (user_id, from_account_id, to_account_id, pay_period_id, scenario_id,"
    "   status_id, transfer_template_id, name, amount, amount_source_id,"
    "   is_override, is_deleted, category_id, notes, due_date, occurs_on,"
    "   settled_figure, settled_figure_source_id, on_card_from, first_due_on,"
    "   after_balance_id) "
    "VALUES (:owner_id, :paying_id, :card_id, :period_id, :scenario_id,"
    f"   {_PAID}, :template_id, :name, NULL, {_PRICED_BY_ITS_DEFINITION},"
    "   false, false, NULL, NULL, :paying_day, :paying_day,"
    f"   :figure, {_RESOLVED}, NULL, NULL, NULL) "
    "RETURNING id"
)

_SIDE_SQL = (
    "INSERT INTO budget.transaction_entries "
    "  (expense_transfer_id, income_transfer_id, account_id, owner_id, user_id,"
    "   amount, figure_source_id, description, purchased_on, settled_on,"
    "   settled_day_basis_id, reconciled_by_id, covers_settlement, is_credit) "
    "VALUES (:expense_transfer_id, :income_transfer_id, :account_id, :owner_id,"
    "   :owner_id, NULL, NULL, :description, :day, :day,"
    f"   {_OBSERVED}, NULL, true, false) "
    "RETURNING id"
)

_MATCH_SQL = (
    "INSERT INTO budget.statement_matches (account_id, user_id, applied_by_rule) "
    "VALUES (:account_id, :owner_id, false) RETURNING id"
)

_MEMBERS_SQL = (
    "INSERT INTO budget.statement_match_members "
    "  (match_id, account_id, bank_statement_line_id, transaction_entry_id) "
    "VALUES (:match_id, :account_id, :line_id, NULL), "
    "       (:match_id, :account_id, NULL, :entry_id) "
    "RETURNING id"
)


def _one(bind: sa.Connection, sql: str, params: dict) -> int:
    """Run one INSERT and return the id of the one row it wrote.

    Args:
        bind: A SQLAlchemy connection.
        sql: An ``INSERT ... RETURNING id`` of one row.
        params: Its parameters.

    Returns:
        The new row's id.

    Raises:
        RuntimeError: When it wrote another number of rows than one.
    """
    ids = bind.execute(sa.text(sql), params).scalars().all()
    if len(ids) != 1:
        raise RuntimeError(
            f"{len(ids)} row(s) written for {params}, where one was planned, "
            f"so nothing was committed: {sql}"
        )
    return ids[0]


def _record_side(bind: sa.Connection, pair: dict, *, on_card: bool, transfer_id: int) -> None:
    """Write one side's record of *pair*'s transfer and match it to that side's line.

    Args:
        bind: A SQLAlchemy connection.
        pair: One of :func:`card_payments`' pairs.
        on_card: Whether this is the card's side (the income side) rather than
            the paying account's.
        transfer_id: The transfer the side belongs to.

    Raises:
        RuntimeError: When a statement wrote another number of rows than planned.
    """
    account_id = pair["card_id"] if on_card else pair["paying_id"]
    entry_id = _one(bind, _SIDE_SQL, {
        "expense_transfer_id": None if on_card else transfer_id,
        "income_transfer_id": transfer_id if on_card else None,
        "account_id": account_id,
        "owner_id": pair["owner_id"],
        "description": (
            f"Transfer from {pair['paying_name']}" if on_card
            else f"Transfer to {pair['card_name']}"
        ),
        "day": pair["card_day"] if on_card else pair["paying_day"],
    })
    match_id = _one(bind, _MATCH_SQL, {
        "account_id": account_id, "owner_id": pair["owner_id"],
    })
    members = bind.execute(sa.text(_MEMBERS_SQL), {
        "match_id": match_id, "account_id": account_id, "entry_id": entry_id,
        "line_id": pair["card_line_id"] if on_card else pair["paying_line_id"],
    }).scalars().all()
    if len(members) != 2:
        raise RuntimeError(
            f"{len(members)} member(s) written for match {match_id}, where two "
            f"were planned, so nothing was committed: {_MEMBERS_SQL}"
        )


def record(bind: sa.Connection, pairs: list[dict]) -> list[dict]:
    """Write each pair as its one-time transfer, settled and matched on both statements.

    One statement per planned row, each checked to have written exactly that
    row, so a statement that wrote none cannot pass silently.

    Args:
        bind: A SQLAlchemy connection.
        pairs: :func:`card_payments`' answer.

    Returns:
        Each pair with the ``name`` and ``transfer_id`` it was written with.

    Raises:
        RuntimeError: When a statement wrote another number of rows than planned.
    """
    taken: dict[int, set[str]] = {}
    written = []
    for pair in pairs:
        owner_id = pair["owner_id"]
        if owner_id not in taken:
            taken[owner_id] = set(bind.execute(
                sa.text(_TAKEN_NAMES_SQL), {"owner_id": owner_id},
            ).scalars())
        name = free_name(
            f"{pair['paying_name']} to {pair['card_name']}", taken[owner_id],
        )
        taken[owner_id].add(name)
        template_id = _one(bind, _DEFINITION_SQL, {**pair, "name": name})
        _one(bind, _PRICE_SQL, {"template_id": template_id, "figure": pair["figure"]})
        transfer_id = _one(bind, _TRANSFER_SQL, {
            **pair, "name": name, "template_id": template_id,
        })
        _record_side(bind, pair, on_card=False, transfer_id=transfer_id)
        _record_side(bind, pair, on_card=True, transfer_id=transfer_id)
        written.append({**pair, "name": name, "transfer_id": transfer_id})
    return written


def _side_as_written(side: str, account: str, day: str, line: str) -> str:
    """Return the predicate "transfer ``x``'s *side* record stands as written".

    Args:
        side: ``expense`` or ``income``.
        account: The parameter naming the side's account.
        day: The parameter naming its line's day.
        line: The parameter naming its line.

    Returns:
        The predicate: one record on *account*, dated *day* observed, no
        figure, no clearing link, in a match of two members with *line*.
    """
    return (
        "EXISTS (SELECT 1 FROM budget.transaction_entries e "
        f"       WHERE e.{side}_transfer_id = x.id AND e.account_id = {account} "
        "         AND e.owner_id = x.user_id AND e.user_id = x.user_id "
        "         AND e.amount IS NULL AND e.figure_source_id IS NULL "
        f"        AND e.purchased_on = {day} AND e.settled_on = {day} "
        f"        AND e.settled_day_basis_id = {_OBSERVED} "
        "         AND e.reconciled_by_id IS NULL AND e.covers_settlement "
        "         AND NOT e.is_credit AND e.transaction_id IS NULL "
        "         AND EXISTS (SELECT 1 FROM budget.statement_match_members lm "
        "                     JOIN budget.statement_match_members em "
        "                       ON em.match_id = lm.match_id "
        f"                    WHERE lm.bank_statement_line_id = {line} "
        "                       AND em.transaction_entry_id = e.id "
        "                       AND (SELECT COUNT(*) FROM budget.statement_match_members n "
        "                             WHERE n.match_id = lm.match_id) = 2))"
    )


_PAIR_AS_WRITTEN_SQL = (
    "SELECT x.user_id = :owner_id AND x.from_account_id = :paying_id "
    "   AND x.to_account_id = :card_id AND x.pay_period_id = :period_id "
    f"  AND x.scenario_id = :scenario_id AND x.status_id = {_PAID} "
    "   AND x.name = :name AND t.name = :name AND NOT x.is_deleted "
    f"  AND x.amount IS NULL AND x.amount_source_id = {_PRICED_BY_ITS_DEFINITION} "
    "   AND x.due_date = :paying_day AND x.occurs_on = :paying_day "
    f"  AND x.settled_figure = :figure AND x.settled_figure_source_id = {_RESOLVED} "
    "   AND x.after_balance_id IS NULL AND x.category_id IS NULL "
    "   AND t.from_account_id = :paying_id AND t.to_account_id = :card_id "
    "   AND t.category_id IS NULL AND t.is_active "
    "   AND (SELECT array_agg(v.amount) FROM budget.template_amount_versions v "
    "         WHERE v.transfer_template_id = t.id) = ARRAY[:figure]::numeric[] "
    "   AND (SELECT COUNT(*) FROM budget.transaction_entries e "
    "         WHERE e.expense_transfer_id = x.id OR e.income_transfer_id = x.id) = 2 "
    f"  AND {_side_as_written('expense', ':paying_id', ':paying_day', ':paying_line_id')} "
    f"  AND {_side_as_written('income', ':card_id', ':card_day', ':card_line_id')} "
    "FROM budget.transfers x "
    "JOIN budget.transfer_templates t ON t.id = x.transfer_template_id "
    "WHERE x.id = :transfer_id"
)


def refuse_unless_recorded(bind: sa.Connection, written: list[dict]) -> None:
    """Refuse unless no payment line is left unanswered and each pair stands as written.

    The proof of the total rule in both directions (module docstring), run
    after the write so a false claim aborts the transaction rather than
    shipping.  Both sets are asked of every owner, as the refusals read them.

    Args:
        bind: A SQLAlchemy connection.
        written: :func:`record`'s answer.

    Raises:
        RuntimeError: Naming the line left, or the pair written otherwise than
            planned.
    """
    left = bind.execute(sa.text(
        f"SELECT {_A_LINE} FROM budget.bank_statement_lines l "
        "JOIN budget.accounts a ON a.id = l.account_id "
        f"WHERE l.id IN (SELECT line_id FROM ({_CARD_LINES}) c "
        "               UNION ALL "
        f"               SELECT line_id FROM ({_PAYING_LINES}) k) "
        "ORDER BY l.posted_on, l.id"
    )).scalars().all()
    if left:
        raise RuntimeError(
            f"{len(left)} card payment line(s) are left unanswered after the "
            f"conversion, so nothing was committed: {'; '.join(left)}."
        )
    for pair in written:
        if not bind.execute(sa.text(_PAIR_AS_WRITTEN_SQL), pair).scalar():
            raise RuntimeError(
                f"budget.transfers {pair['transfer_id']} does not stand as the "
                f"conversion wrote it ({pair}), so nothing was committed."
            )


#: The deferred rules the writes queue events for: the side-record band (on
#: both tables), the books boundary on a side record, and a matched line's.
_DEFERRED_RULES = (
    "budget.ck_side_record_figure_on_insert",
    "budget.ck_side_record_band_on_insert",
    "budget.ck_movement_after_books_open",
    "budget.ck_matched_line_after_books_open",
)


def upgrade():
    """Refuse the unpairable, record each payment and match it, prove it, fire the rules."""
    bind = op.get_bind()
    refuse_unpairable(bind)
    written = record(bind, card_payments(bind))
    refuse_unless_recorded(bind, written)
    rules = ", ".join(_DEFERRED_RULES)
    bind.execute(sa.text(f"SET CONSTRAINTS {rules} IMMEDIATE"))
    bind.execute(sa.text(f"SET CONSTRAINTS {rules} DEFERRED"))
    print(
        f"step#1034: recorded {len(written)} card payment(s) as transfers into "
        "the card, each matched on both statements."
    )


#: The upgrade's writes deleted by hand.  Its transfers are the ones INSERTed
#: already settled, which no door of the app writes (ruling R-BAL379); every
#: audit row one transaction writes carries that transaction's start, so the
#: last such instant is the upgrade's.  In order: every match naming one of
#: their side records goes, its members and any creation record with it
#: (``ON DELETE CASCADE``); then the side records; then the transfers; then
#: their definitions, each definition's price with it (``ON DELETE CASCADE``).
HAND_REVERT_SQL = """\
CREATE TEMP TABLE card_payment_transfers ON COMMIT DROP AS
SELECT a.row_id AS id,
       (a.new_data->>'transfer_template_id')::integer AS template_id
  FROM system.audit_log a
 WHERE a.table_schema = 'budget' AND a.table_name = 'transfers'
   AND a.operation = 'INSERT'
   AND (a.new_data->>'status_id')::integer IN (
     SELECT id FROM ref.statuses WHERE is_settled)
   AND a.executed_at = (
     SELECT max(d.executed_at) FROM system.audit_log d
      WHERE d.table_schema = 'budget' AND d.table_name = 'transfers'
        AND d.operation = 'INSERT'
        AND (d.new_data->>'status_id')::integer IN (
          SELECT id FROM ref.statuses WHERE is_settled));

DELETE FROM budget.statement_matches m
 WHERE EXISTS (
   SELECT 1 FROM budget.statement_match_members mm
     JOIN budget.transaction_entries e ON e.id = mm.transaction_entry_id
    WHERE mm.match_id = m.id
      AND (e.expense_transfer_id IN (SELECT id FROM card_payment_transfers)
           OR e.income_transfer_id IN (SELECT id FROM card_payment_transfers)));

DELETE FROM budget.transaction_entries
 WHERE expense_transfer_id IN (SELECT id FROM card_payment_transfers)
    OR income_transfer_id IN (SELECT id FROM card_payment_transfers);

DELETE FROM budget.transfers
 WHERE id IN (SELECT id FROM card_payment_transfers);

DELETE FROM budget.transfer_templates
 WHERE id IN (SELECT template_id FROM card_payment_transfers);
"""


def downgrade():
    """Refuse: the restore is the pre-deploy dump, and the SQL that reverts it by hand is quoted.

    Raises:
        NotImplementedError: Always, naming the restore and the SQL that
            reverts it by hand.
    """
    raise NotImplementedError(
        "Refusing to revert 078c307c3932: it recorded each card payment both "
        "statements show as a settled transfer into the card, matched to its "
        "line on each, and its predecessor 3dc073ccf390 cannot be reverted "
        "without the dump either.  Restore the pre-deploy dump the deploy took "
        "(deploy/shekel-deploy.sh writes one before every deploy: "
        "~/shekel-backups/shekel_prod_predeploy_<label>_<ts>.dump).  Or, to "
        "keep what was entered since, delete what it wrote by hand, once every "
        "later revision is reverted and before 3dc073ccf390's own SQL, in one "
        "transaction (psql --single-transaction -f FILE), with FILE holding:\n"
        f"{HAND_REVERT_SQL}"
        "and then: UPDATE public.alembic_version SET version_num = '3dc073ccf390';"
    )
