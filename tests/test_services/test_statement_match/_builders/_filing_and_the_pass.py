"""The envelopes a purchase joins, the acts that file a bank line, and the review pass.

The acts go through the create door.  With them, an unexplained outflow, the owner's pay
periods, the review pass itself and its creation bars, amount basis and merchant answers,
and the register's accepted acts.
"""

from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import derived_amount_basis
from app.services import statement_match
from app.services.statement_match import (
    AddPass,
    CreationBars,
    MerchantAnswers,
    MintedEnvelopes,
    NewEnvelope,
    PurchaseCreation,
    ReviewScope,
    RuleView,
    ReviewedLine,
)
from app.services.statement_match._accounts import PassAccounts
from app.services.statement_match._cash_back_lines import CashBackLines
from app.services.statement_match._vocabulary import FiledMerchants
from app.services.bank_line_days import day_made
from app.services.one_off import OneOffToPlace, place_one_off
from app.services.pay_calendar import calendar_for
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import last_covered_day, leftover_answer_for



def a_one_off_envelope(
    seed_user, name="Home Improvement", category=None, due_date=None,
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
            account_id=seed_user["account"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name=name,
            amount=Decimal("0.00"),
            category_id=category.id,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        ),
        period,
        scenario_id=seed_user["scenario"].id, due_date=due_date,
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


def as_shown(line):
    """Return *line* as a page drawn now would send it back: its id and its day.

    Args:
        line: The bank line row.

    Returns:
        The :class:`~app.services.statement_match.ReviewedLine`.
    """
    return ReviewedLine(line_id=line.id, happened_on=day_made(line))


def filed_by(seed_user, line, envelope, *, by_rule, adds=None):
    """Record one bank *line* as a purchase in *envelope*, and say WHO did it.

    **The one fact under test in several places is ``by_rule``** (ruling
    **bank_import:R-GT**): it decides which settled tab holds the act, and it
    is what the hero's *N filed at import* counts.  Staged through the real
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
            that is a cost the register's own bound case has already paid for
            in as many words: at 51 rows a per-row derivation ran the pass 53
            times and made that the slowest test in the suite, timing it out in
            CI at the 30 s per-test budget.  A caller staging one line takes
            the default and reads exactly as before.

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


def filed_acts(seed_user, how_many, *, by_rule):
    """Record *how_many* bank lines as purchases, each in its OWN envelope.

    The staging both of ruling **R-GX**'s bound cases need (plan step
    ``bank_import:X-gj-1c``): the settled tabs bound at
    :data:`~app.services.statement_match.REGISTER_LIMIT`, so a case about the
    bound has to hold one act more than that, and it is stated once here
    rather than twice because the two cases differ only in which tier they
    then read -- the service's page value, or the rendered route.

    **Each act gets an envelope of its own, and that was a MEASUREMENT rather
    than a style choice.**  ``posting_service.sync_transaction_postings``
    reconciled a transaction's whole purchase FAMILY on every entry change
    (ruling **R-FM**) until task#3097 took it out of the entry doors,
    so filing the *k*-th purchase into an envelope that already held *k-1* of
    them called ``_posting_purchases.emit_purchase_deltas`` *k* times --
    quadratic in the number of acts.  Measured 2026-08-31 on this box, 51
    acts: **1,326 emit calls (51x52/2) and 4.50 s into one envelope, against
    51 calls and 1.13 s spread across 51**.  CI then pinned ``-n 12`` on a
    hosted runner with ``nproc`` far under 12 (its shards run ``-n logical``
    since ``bank_import:X-gy``), and that oversubscription multiplied
    the concentrated shape past ``pytest.ini``'s 30 s per-test budget: four
    cases timed out at 28.94-29.03 s having taken 4.7 s here.  **The app's
    quadratic was real and was NOT this fixture's to fix** -- it is finding
    **N-406**, filed with this measurement -- but an envelope holding 51
    purchases in one pay period is a shape the app does not produce either:
    measured on a clone of the developer's own database 2026-08-31, the
    largest budget line holds **13** and the mean over the 63 rows carrying
    any is **2.92**.  The fixture was paying for a concentration it never had
    to stage.

    **Nothing about the bound depends on WHERE the money landed**, which is
    why spreading it costs no coverage: the settled tabs render one unnamed
    section whatever the destinations are
    (:func:`~app.services.statement_match._card_sections.act_sections`), and both
    cases assert over counts of acts.

    Args:
        seed_user: The seeded user bundle.
        how_many: How many acts to stage.
        by_rule: Whether a STANDING RULE performed them rather than a person
            ticking them (ruling **bank_import:R-GT**), which is what decides
            WHICH settled tab holds them.

    Returns:
        The created purchases, in the order they were filed.
    """
    pots = [
        an_envelope(seed_user, name=f"Envelope {ordinal}")
        for ordinal in range(how_many)
    ]
    lines = [
        an_unexplained_outflow(
            seed_user, merchant=f"Shop {ordinal}", amount="-10.00",
            sequence=ordinal,
        )
        for ordinal in range(how_many)
    ]
    db.session.commit()
    # ONE derivation for all of them, which is what the app does and what
    # keeps this affordable -- see :func:`filed_by`.
    adds = AddPass.after_the_matches(
        a_scope(seed_user), filed_at_import=by_rule,
    )
    purchases = [
        filed_by(seed_user, line, pot, by_rule=by_rule, adds=adds)
        for pot, line in zip(pots, lines)
    ]
    db.session.commit()
    return purchases


def a_later_period(seed_user):
    """Stage and return the pay period AFTER the bootstrap one.

    On the owner's own calendar, because a period the calendar does not know is
    not a period the offer set can reach -- a case built on one would pass for
    the wrong reason.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The staged :class:`~app.models.pay_period.PayPeriod`.
    """
    bootstrap = seed_user["bootstrap_period"]
    period = PayPeriod(
        user_id=seed_user["user"].id,
        start_date=last_covered_day(bootstrap) + timedelta(days=1),
    )
    db.session.add(period)
    db.session.flush()
    return period


def a_payday_on(seed_user, start_date):
    """Stage and return one pay period of the owner's, OPENING on *start_date*.

    :func:`a_later_period`'s general form, and it exists for the shape that
    helper cannot build: it opens the next period the day after the bootstrap's
    stored ``end_date``, where the derived end (the day before the NEXT payday)
    and the stored one COINCIDE -- so a case asserting on a derived span and
    built on it would pass against the stored column it is meant to catch.

    Its own stored ``end_date`` is a fortnight, which is what keeps the owner's
    cadence at 14 while this row is the last one: no seeded owner has a
    ``budget.pay_schedule`` row, so
    ``pay_schedule_service.resolve_schedule`` infers the cadence from the last
    period's stored LENGTH.

    ``period_index`` is the next free one rather than a position, because the
    derivation renumbers by payday order anyway and the column only has to
    satisfy ``uq_pay_periods_user_index`` -- which is what lets a caller stage
    paydays whose id order and date order disagree.

    Args:
        seed_user: The seeded user bundle.
        start_date: The payday this period opens on.

    Returns:
        The staged :class:`~app.models.pay_period.PayPeriod`.
    """
    period = PayPeriod(user_id=seed_user["user"].id, start_date=start_date)
    db.session.add(period)
    db.session.flush()
    return period


def a_scope(seed_user, account=None):
    """Return the derived pass these doors act inside.

    **Built at the point of USE, never once per test**, and that is the
    property under test as much as a convenience:
    :class:`~app.services.statement_match.ReviewScope` holds the account's rows
    and their prices as they stood when it was derived, so a case that stages a
    row and then re-uses an older scope is asserting against a state the app
    would never have.  Every call here therefore re-derives.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.ReviewScope`.
    """
    return ReviewScope.build(
        BalanceContext.build(seed_user["user"].id),
        (account or seed_user["account"]).id,
    )


def the_accounts(seed_user, account=None):
    """Return whose statement a pass reads and where its spending is budgeted.

    Args:
        seed_user: The seeded user bundle.
        account: The account the statement is for; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match._accounts.PassAccounts` the
        pass itself derives.
    """
    return PassAccounts.of(
        seed_user["user"].id, (account or seed_user["account"]).id,
    )


def accepted_acts(seed_user, account=None):
    """Return the accepted acts the REGISTER lists, whole and unbounded.

    Plan step ``bank_import:X-gf-2``.  These were ``review_set(scope).accepted``
    until the register took them off the review screen (ruling
    **bank_import:R-GX**), and going through the settled tabs' own reader
    rather than around it is the point: it is what the surface renders, bound
    and ordered as the surface orders it.  *It went through
    ``register_set(...).accepted`` until plan step ``bank_import:X-gi-3``
    deleted that assembly with the register's model; ``accepted_register`` is
    the half it was assembled from, and the value returned is unchanged.*

    **Unbounded on purpose.**  A case here stages two or three acts, so the
    bound could never fire -- and passing ``None`` says the assertion is about
    the acts and not about the cut, which is
    ``TestTheRegisterBoundsWhatItRenders``'s own subject.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.AcceptedGroup` values, every
        act that no longer holds first and then newest first.  **That ORDER is
        not what ``review_set(scope).accepted`` gave**, which was plain
        newest-first: a case staging several acts and indexing ``[0]`` is
        asking for a different one than it used to.  No case does today, and
        the register's order is the one the screen renders.
    """
    return statement_match.accepted_register(
        seed_user["user"].id, (account or seed_user["account"]).id, None,
    ).shown


def a_bars(seed_user, account=None):
    """Return the pass's creation BARS, for a test calling the door directly.

    Ruling **R-GJ**, plan step ``bank_import:X-ga``.
    :func:`~app.services.statement_match.apply_reviewed` derives one per
    REQUEST and threads it, so a case calling
    :func:`~app.services.statement_match.create_purchase_from_line` on its own
    is standing in for that caller and must supply the same thing.

    **DERIVED rather than an empty value**, and that is the property under test
    as much as a convenience: a helper that handed the door a
    ``CreationBars`` with nothing in it would make every case here blind to the
    refusal the step exists to add, which is exactly the *fixture that bypasses
    the production door* shape this suite has been burned by before.  Built at
    the point of USE, for the reason :func:`a_scope` is.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.CreationBars`.
    """
    return CreationBars.build(
        seed_user["user"].id, (account or seed_user["account"]).id,
    )


def no_bars():
    """Return bars that bar nothing, for a case whose subject is not a bar.

    Returns:
        A :class:`~app.services.statement_match.CreationBars` over an account
        that is not a card, whose merchants nobody has answered *never* for and
        no source says anything about.
    """
    return CreationBars(
        never=frozenset(),
        filed=FiledMerchants(
            account_payments=frozenset(), payments_received=frozenset(),
            cash_back=frozenset(),
        ),
        on_a_card=False,
    )


def no_cash_back():
    """Return the cash-back rule of a statement with no such line.

    Returns:
        A :class:`~app.services.statement_match._cash_back_lines.CashBackLines`
        under which every line may be matched to every row.  It never reads
        its account's item, since no line of it is cash back.
    """
    return CashBackLines(filed=no_bars().filed, account_id=0)


def nothing_said():
    """Return the answers of an owner who has given none, over :func:`no_bars`.

    Returns:
        A :class:`~app.services.statement_match.MerchantAnswers` holding no
        rule and barring nothing.
    """
    return MerchantAnswers(
        view=RuleView(
            rules={}, template_names={}, active_categories={},
            stale_templates={}, stale_categories={},
            placeable={}, item_choices={},
        ),
        bars=no_bars(),
    )


def an_answers(seed_user, account=None):
    """Return what the owner has said about this account's merchants.

    The :class:`~app.services.statement_match.MerchantAnswers` the pass derives
    once and every act reads -- the stated rules AND ruling **R-GJ**'s bars,
    from one read.  :func:`a_bars` is still here for the cases that assert on
    the bars alone; this is what the write doors take (plan step
    ``bank_import:X-gj-2b-2``).

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.MerchantAnswers`.
    """
    return MerchantAnswers.build(the_accounts(seed_user, account))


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


def a_basis(seed_user):
    """Return the pass's amount basis, for a test calling a producer directly.

    :meth:`~app.services.statement_match.ReviewScope.build` derives one per
    pass and threads it (plan step X-au-j); a case that calls
    :func:`~app.services.statement_match.candidates_for` on its own is standing
    in for that caller and must supply the same thing.  Built from the seeded
    scenario rather than resolved, because these fixtures own it.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The :class:`~app.services.cash_ledger.AmountBasis` for that owner.
    """
    return derived_amount_basis(seed_user["user"].id, seed_user["scenario"].id)
