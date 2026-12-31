"""Bank lines filed as purchases and income, through the doors a page's press goes through,
and the envelopes they are filed in.

A page states the day it showed for a line and the rows its owner said the line is not
(step#4856), and the doors refuse an ADD that states neither, so a case whose subject is
something else sends what a page drawn now would (:func:`answered`).
"""

from dataclasses import replace
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.services import statement_match
from app.services.one_off import OneOffToPlace, place_one_off
from app.services.pay_calendar import calendar_for
from app.services.statement_match import (
    AddPass,
    MintedEnvelopes,
    NewEnvelope,
    PurchaseCreation,
    as_reviewed,
    review_set,
)
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import leftover_answer_for, row_to_place


def answered(scope, *adds):
    """Return *adds* as a page drawn from *scope* sends them, every box ticked.

    The day is the bank's day now, and every row the page would list is
    answered for.  A line the page draws no card for (another account's, one
    already matched) states its day all the same, because a case about such a
    line is about the refusal that names it.

    Args:
        scope: The pass the page was drawn from.
        *adds: :class:`PurchaseCreation` and :class:`IncomeCreation` values
            naming a line and where it goes.

    Returns:
        Them, in the same order.
    """
    review = review_set(scope)

    def sent(add):
        """*add* as its page would send it: the line drawn, and the rows it is told apart from."""
        line = db.session.get(BankStatementLine, add.line_id)
        held = review.held_if_added(add)
        return replace(
            add,
            reviewed_line=None if line is None else as_shown(line),
            separate_from=frozenset(
                () if held is None else (as_reviewed(row) for row in held.rows)
            ),
        )

    return tuple(sent(add) for add in adds)


def turned_down(scope, add):
    """Return *add* as its page sends it once its line's own suggestion is turned down too.

    Args:
        scope: The pass the page was drawn from.
        add: The ADD, or a TRANSFER, naming a line the pass suggests a match for.

    Returns:
        *add*, answered for the rows of that suggestion as they stand now, beside the ones it
        says already.
    """
    proposal = review_set(scope).card_subject(add.line_id).proposal
    return replace(add, separate_from=add.separate_from | {
        as_reviewed(row) for row in proposal.rows
    })


def add_purchase(seed_user, creation, *, account=None, minted=None, scope=None):
    """Run the purchase door on *creation*, answered for as its page would.

    Args:
        seed_user: The seeded user bundle.
        creation: The line, and where it goes.
        account: The account whose statement it is; the checking one if
            ``None``.
        minted: What this press has already created, or ``None`` for a press
            holding this one line.
        scope: The pass, or ``None`` to derive one that sees the rows staged so
            far.

    Returns:
        The :class:`~app.services.statement_match.CreatedPurchase`.
    """
    scope = a_scope(seed_user, account) if scope is None else scope
    (sent,) = answered(scope, creation)
    return statement_match.create_purchase_from_line(
        sent, AddPass.after_the_matches(scope, filed_at_import=False),
        MintedEnvelopes.none_yet() if minted is None else minted,
    )


def add_income(seed_user, creation, *, account=None):
    """Run the income door on *creation*, answered for as its page would.

    Args:
        seed_user: The seeded user bundle.
        creation: The line.
        account: The account whose statement it is; the checking one if
            ``None``.

    Returns:
        The :class:`~app.services.statement_match.RecordedIncome`.
    """
    scope = a_scope(seed_user, account)
    (sent,) = answered(scope, creation)
    return statement_match.record_income_from_line(
        sent, AddPass.after_the_matches(scope, filed_at_import=False),
    )


def a_one_off_envelope(
    seed_user, name="Home Improvement", category=None, due_date=None, account=None,
):
    """Return a Projected envelope the owner made AT THE GRID, through the producer.

    The shape plan step ``balance:X-bi-7b`` introduced: a RULE-LESS definition
    plus its placed row (``one_off.place_one_off``, the door the grid's two
    create routes call), so the row carries a ``template_id`` and its
    ``recurs`` is ``False``.  Built through the producer rather than by hand
    so a case that grades how bank import reads such a row grades the row the
    app actually writes.  Committed, so a scope derived afterwards sees it.

    Args:
        seed_user: The seeded user bundle.
        name: The envelope's name -- the definition's, which the row reads.
        category: The category it files under; Groceries by default.
        due_date: The day the owner gave it, or ``None``.
        account: The account it is on; the seeded checking one by default.

    Returns:
        The placed :class:`~app.models.transaction.Transaction`.
    """
    category = category or seed_user["categories"]["Groceries"]
    period = calendar_for(seed_user["user"].id).period_by_id(
        seed_user["bootstrap_period"].id,
    )
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id,
            account_id=(account or seed_user["account"]).id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name=name,
            amount=Decimal("0.00"),
            category_id=category.id,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        ),
        period, row_to_place(due_date=due_date),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return row


def an_envelope(seed_user, name="Groceries"):
    """Return a Projected envelope a purchase may join.

    Args:
        seed_user: The seeded user bundle.
        name: The envelope's name.

    Returns:
        The staged :class:`~app.models.transaction.Transaction`.
    """
    return a_transaction(
        seed_user, name=name, amount="500.00", is_envelope=True,
    )


def an_unexplained_outflow(
    seed_user, merchant="Amazon", amount="-57.96", sequence=0,
    source_category=None,
):
    """Record one unexplained outflow from *merchant*.

    **Shared by the two route modules** since plan step ``bank_import:X-gf-2``
    (finding **N-33**'s shape): the queue asks about a merchant with no answer
    and the register shows one already answered, and both need a line for it.

    Args:
        seed_user: The seeded user bundle.
        merchant: What the bank names the merchant, which is the rule key.
        amount: Signed, negative OUT of the account.
        sequence: The ordinal completing the line's identity.
        source_category: The BANK's own category string, verbatim, or ``None``
            for a source stating none.  Ruling **R-GJ** reads it for one narrow
            purpose: a merchant a source files as a payment to a credit card
            has no create arm until the owner answers for it.

    Returns:
        The staged
        :class:`~app.models.statement_import.BankStatementLine`.
    """
    statement = an_import(seed_user)
    return a_bank_line(
        seed_user, statement, amount=amount,
        posted_on=seed_user["bootstrap_period"].start_date,
        description=f"POINT OF SALE DEBIT L340 THING ({merchant})",
        merchant=merchant, sequence_in_group=sequence,
        source_category=source_category,
    )


def filed_by(seed_user, line, envelope, *, by_rule, adds=None):
    """Record one bank *line* as a purchase in *envelope*, and say WHO did it.

    **The one fact under test in several places is ``by_rule``** (ruling
    **bank_import:R-GT**): it is whether the statements page lists the act
    among those an import filed by itself.  Staged through the real
    create door rather than by writing the two rows, so a case cannot pass
    against a shape the door would never produce.

    **It takes the LINE rather than making one**, because every caller of this
    cares WHICH import recorded it -- :func:`an_unexplained_outflow` stages a
    fresh import per line, which is the opposite of what a case about one
    import's own lines needs.

    Args:
        seed_user: The seeded user bundle.
        line: The recorded :class:`~app.models.statement_import
            .BankStatementLine` to file.  Must already be COMMITTED, because
            the scope is derived from the database.
        envelope: The budget line to file it into.
        by_rule: Whether a STANDING RULE performed the act rather than a
            person ticking it.
        adds: What the pass's ADDs read
            (:class:`~app.services.statement_match.AddPass`), or ``None`` to
            derive one.

            **It exists so a caller staging MANY acts can derive ONCE**, and
            that is a cost already paid for: at 51 rows a per-row derivation ran
            the pass 53 times and made that the slowest test in the suite, timing
            it out in CI at the 30 s per-test budget.  A caller staging one line
            takes the default.

            **It is also what the app does.**  A press reads ONE and files
            every line of a pass against it; a fresh pass per line is a shape
            no door has, so a case built that way is measuring something the
            app never does.

    Returns:
        The created purchase.
    """
    if adds is None:
        adds = AddPass.after_the_matches(
            a_scope(seed_user), filed_at_import=by_rule,
        )
    return statement_match.create_purchase_from_line(
        PurchaseCreation(
            line_id=line.id, transaction_id=envelope.id,
            # What the page showed.  A rule reads none, and is asked for none.
            reviewed_line=as_shown(line),
        ),
        adds, MintedEnvelopes.none_yet(),
    )


def a_purchase_in_a_minted_envelope(seed_user, amount="-25.00", statement=None):
    """Record one bank line as a purchase in an envelope the create door mints.

    A one-off "Public Library" Groceries envelope, minted by
    ``statement_match.create_purchase_from_line`` with the line's purchase
    filed in it: the act, its two creation records, the envelope and the
    purchase, as the door writes them.  The staging the withdrawal and
    row-delete cases share (CC-5-4a-4's third review, L5).  Flushes.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        amount: The bank line's signed amount.
        statement: The import that shows the line; a new one when ``None``,
            so a case adding a second line to the same statement passes it.

    Returns:
        ``(line, created)`` -- the bank line and the door's result.
    """
    line = a_bank_line(
        seed_user, statement or an_import(seed_user), amount=amount,
        posted_on=seed_user["bootstrap_period"].start_date,
    )
    created = statement_match.create_purchase_from_line(
        PurchaseCreation(
            line_id=line.id,
            new_envelope=NewEnvelope(
                name="Public Library",
                category_id=seed_user["categories"]["Groceries"].id,
            ),
            reviewed_line=as_shown(line),
        ),
        AddPass.after_the_matches(a_scope(seed_user), filed_at_import=False),
        MintedEnvelopes.none_yet(),
    )
    db.session.flush()
    return line, created
