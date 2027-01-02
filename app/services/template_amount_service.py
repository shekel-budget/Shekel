"""
Shekel Budget App -- A recurring definition's amount, as a dated series

The ONE place a transaction template's or transfer template's amount is stated,
read as-of a date, and corrected.  Plan step **X-au-a**, rule 1 of ruling
**R-FI**: every financial quantity that VARIES OVER TIME is a dated series
resolved as-of, and a template's ``default_amount`` was the last such quantity
in this app carried as a bare scalar (plan step X-bp dropped it, rulings
**R-IY** and **R-BAL16**).  The model is
:class:`~app.models.template_amount_version.TemplateAmountVersion`; its
docstring holds the supersession argument and this one holds the rules.

**Four rules, and each answers a question the scalar could not.**

1. **Which definitions have a series** (:func:`owns_its_amount`).  A version
   records an amount somebody STATED.  A salary-linked transaction template, a
   tax return's, a derive-mode loan-payment transfer template and a card's
   worked-out payment all have an amount something else COMPUTES -- the paycheck
   calculator, the tax year's refund, P&I plus escrow, the card's own balance --
   so a series over any of them would
   manufacture a price history nobody ever set.  None gets one.

2. **What a definition is worth on a date** (:func:`amount_as_of`).  The version
   with the greatest ``effective_date`` at or before the date, and before every
   dated version the FIRST price, the one version whose ``effective_date`` is
   NULL.  **The first price has no date because nobody stated one** (step#5313):
   it was the price until the first change, whenever that is, and a date stored
   on it said nothing until a price was stated from an earlier day, when it
   became a price change nobody had made and won on every row due from it.  With
   no date, the price stated last from a day wins from that day until the next
   change somebody stated.  ``None`` is reserved for a definition with no first
   price: a one-time bill's item (:func:`states_no_price`), whose purchases each have an
   amount of their own (step#6532).

3. **How an amount is stated.**  :func:`open_series` states the first price, once,
   with no date.  :func:`set_amount` states a price from a day, and it refuses a
   definition rule 1 gives no series (plan step X-bp).  A version already
   standing on that exact day is CORRECTED in place, and so is a first price
   recorded today and restated today: both correct one fact, and neither is a
   change.  **After every write, a version that states no change from the one
   before it is dropped** (:func:`_keep_only_changes`), so a rename, a cadence
   edit or a re-saved form leaves nothing behind, and a rise taken back leaves
   nothing standing on its day to outrank a later price.  **A ONE-TIME TRANSFER's price
   is corrected in place through a third door** (:func:`restate_in_effect`,
   ruling **R-BAL92**): its series holds one
   version and a typed figure corrects the version the row's date reads,
   so the series never grows past one.  **A price that starts with a paycheck goes with
   it** when the paydays change (:func:`redate_changes`, step#7747), which states none.

4. **Whose price it is.**  A definition has one series for each schedule it has had, and a
   transfer one for before its first (step#5216's task#6205 and task#6441): a schedule added, or a
   change of how often it repeats, opens the next
   (:func:`open_next_series`), and an amount changed in the same save is the new
   schedule's alone (:func:`state_an_edits_amount`).  A row reads the series it
   names, so rent of $1,200.00 still due from the monthly schedule stays
   $1,200.00 when the rent becomes $600.00 a paycheck; every reader with no row
   reads the current one (:func:`current_series`).

**Nothing in a series is removed by hand** (step#5313).  A version that states
no change is dropped as the write that made it so is saved, and removing any
other would move a price, which is stated rather than removed.  (An amount stated for
a new schedule replaces that schedule's own later changes, copied from the old one, whose
rows still read theirs.)  So a change
recorded from the wrong day is put right by stating prices: moved EARLIER, by
stating its amount from the earlier day, which leaves the later one stating no
change; moved LATER, by stating the old amount from the wrong day, which takes
the change back, and then the new one from the right day.  Taking back a change
that a later one ENDED takes the end too: $100.00, $120.00 from June, $100.00
from September, with June's taken back, is $100.00 throughout, so moving that
rise to July means stating September's $100.00 again.  The edit forms name the
entry that went (``routes/_edit_form_amount.say_which_later_entry_went``).

**Back-dating is allowed, and deliberately** (developer, 2026-08-11).  Stating
that a premium rose last April moves no money that has already moved: a settled
row owns the figure it was booked at, and this series only ever prices rows that
are still projected.  The forward-only guard the loan escrow screen applies
(:func:`app.services.escrow_calculator._after_forward_boundary`) does NOT
transfer, because an escrow version edit really does move a settled payment's
principal/interest split and a template amount does not.

**Additive at X-au-a, and the only price since X-bp.**  ``default_amount``
stayed authoritative at X-au-a, with no row priced from this table; plan step
**X-au-b** built the resolver that reads it, **X-au-e** and **X-au-f-2** cut
generated rows over, and **X-bp** re-pointed the column's last readers and
dropped it.  A definition with no first price is not silently wrong --
:func:`amount_as_of` answers ``None`` and the resolver REFUSES rather than
fall back, so a writer that forgets :func:`open_series` fails loud instead of
publishing a plausible figure.

Boundary discipline: no Flask import.  Inputs are ORM rows and plain data,
outputs are plain data (``CLAUDE.md::Architecture``).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import inspect

from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.utils.dates import display_today, to_display_date
from app.utils.effective_dated import history_status


#: The number of a definition's first price series.  Each later one is the next.
FIRST_SERIES = 1


def is_salary_linked_template(template) -> bool:
    """Return True iff an ACTIVE salary profile drives this template's amounts.

    A salary-linked template's instance amounts are paycheck-calculated per
    period (``salary_row_pricing.SalaryPricing``), so it states no price of its
    own.  :func:`owns_its_amount` refuses such a template a price series on this
    answer, and that refusal is also why its edit never asks the conflict
    chooser's question: the edit writes the series nothing, and the chooser
    asks only when the series changed (plan step X-bp; the update route
    passed this predicate as a flag to the chooser until then).

    It lives HERE rather than in ``recurrence_engine`` (its original home, plan
    step R2e-1) because the dependency has to run this way round: plan step
    X-au-e makes the recurrence engine READ this module's series, and a
    predicate in the engine that this module imported would close that loop.

    **It reads the RELATIONSHIP, not a fresh SELECT, and an adversarial review
    is why.**  Archiving a salary profile is exactly the moment a template stops
    being salary-linked and starts owning its own amount, so ``delete_profile``
    states that amount through the write door in the same unit of work -- and
    that door suppresses autoflush to protect the optimistic-lock counter.  A
    predicate issuing its own query would therefore read the profile as still
    ACTIVE: until plan step X-bp the door then recorded nothing, leaving an
    eligible template with an EMPTY series (measured: 58 rows on production's
    one salary template), and since X-bp it refuses, so every archive would
    fail.  The collection is
    identity-mapped, so a pending ``is_active = False`` is already visible here.

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`
            to test.

    Returns:
        ``True`` when an active :class:`~app.models.salary_profile.SalaryProfile`
        names this template.
    """
    return any(profile.is_active for profile in template.salary_profiles)


def is_tax_return_template(template) -> bool:
    """Return whether *template*'s money is a tax return's: a year's refund, or the tax owed.

    The one reading of ``budget.transaction_templates.tax_return_kind_id`` as a question
    (step#7648): what prices its rows, whether it states a price, and what its form says all
    ask it here.

    Args:
        template: A definition of either kind, or ``None`` for a row whose definition was
            deleted in this session.  A transfer's names no tax return.
    """
    return getattr(template, "tax_return_kind_id", None) is not None


def owns_its_amount(template) -> bool:
    """Return True iff *template*'s amount is STATED rather than derived.

    The single eligibility predicate for the price series, applied identically
    by the write door, the backfill and every display.  Four kinds of recurring
    definition are refused a series, and all for the same reason -- their
    amount is a computation, so versioning it would record a history nobody
    stated:

    * a **tax return's** transaction template, whose rows are each worth that
      tax year's refund, or the tax owed (:func:`is_tax_return_template`);
    * a **salary-linked** transaction template, whose rows the paycheck
      calculator prices per period (:func:`is_salary_linked_template`);
    * a **derive-mode loan-payment** transfer template, whose projected cash
      amount rule 4 computes live from the loan
      (``cash_ledger._loan_pricing``);
    * a **card's worked-out payment**, a transfer template carrying card-payment
      settings, whose amount the card rule works out inside the card's balance
      on every read (``balance_at._card_payment``; ruling#2666 and
      ruling#2667: such a definition stores no figure, and a fixed payment is a
      plain transfer that carries no settings).

    A MANUAL loan payment is NOT refused: there the operator owns the base cash
    (amount rule 4's MANUAL arm, which resolves the parent transfer's own
    figure since plan step X-au-g-2c-2), which is exactly a stated
    amount.  The distinction is read live off the settings row rather than
    remembered, so a template that is switched between the two modes gains or
    loses its series at that moment; the versions it already holds stay as the
    record of what was stated while it was manual.

    Args:
        template: A :class:`~app.models.transaction_template.TransactionTemplate`
            or :class:`~app.models.transfer_template.TransferTemplate`.

    Returns:
        ``True`` when the template may carry amount versions.
    """
    if isinstance(template, TransactionTemplate):
        return not (
            is_tax_return_template(template) or is_salary_linked_template(template)
        )
    if template.card_payment_settings is not None:
        return False
    settings = template.settings
    return settings is None or not settings.derive_from_loan


def states_no_price(template) -> bool:
    """Return whether *template* is a one-time bill's item, which states no price.

    Each of its purchases has an amount of its own (step#6532,
    ``ck_transactions_added_row_owns_its_amount``), and its first schedule's amount is its
    first price (:func:`set_amount`).  A one-time transfer's definition states its one
    transfer's.

    Args:
        template: The transaction or transfer template to read.
    """
    return (
        isinstance(template, TransactionTemplate)
        and not template.recurs and not template.amount_versions
    )


def current_series(template) -> int:
    """Return the number of the price series *template* states its price in now.

    The highest among its prices, so it is worked out and never stored
    (step#5216's task#6205).  What a row written now takes
    (``Transaction.series_number``), and what every reader with no row reads: the edit
    form's Amount box and history, the Recurring page, an occurrence not written yet.

    Args:
        template: The transaction or transfer template to read.

    Returns:
        The number; :data:`FIRST_SERIES` for a template holding no price, whose amount
        is worked out (:func:`owns_its_amount`) or not stated yet.
    """
    return max(
        (version.series_number for version in template.amount_versions),
        default=FIRST_SERIES,
    )


def amount_versions(
    template, series_number: int | None = None,
) -> list[TemplateAmountVersion]:
    """Return the amount versions of one of *template*'s series, oldest first.

    Every read and write of a price goes through here, so none can mix the prices of two
    schedules (the model's docstring says why a definition can have several series).

    Sorted here rather than by a relationship ``order_by`` so a version appended
    in this session -- which the collection would append at the tail regardless
    of its date -- still reads in date order to every caller.  ``id`` breaks a
    tie that the partial unique indexes make unreachable in the database but
    which two pending inserts in one session could still produce.

    The first price, whose ``effective_date`` is ``None``, sorts before every
    dated version.  The key's leading flag is what says so, and it also keeps
    ``None`` from ever being compared with a date.

    Args:
        template: The transaction or transfer template to read.
        series_number: Which series: a row's own (``Transaction.series_number``), or
            ``None``, a reader with no row, for the current one (:func:`current_series`).

    Returns:
        The series' versions ascending by ``(effective_date, id or 0)``, an
        undated one first; empty for a template that has none.
    """
    number = current_series(template) if series_number is None else series_number
    return sorted(
        (
            version for version in template.amount_versions
            if version.series_number == number
        ),
        key=lambda version: (
            version.effective_date is not None,
            version.effective_date,
            version.id or 0,
        ),
    )


def series_image(
    template, series_number: int | None = None,
) -> tuple[tuple[date | None, Decimal], ...]:
    """Return one of *template*'s price series as plain values, oldest first.

    ``((effective_date, amount), ...)`` off :func:`amount_versions`, for a
    caller that asks what an act CHANGED in the series: the write doors here, and
    the update routes, which capture it before an edit and name what it dropped after
    (``routes/_edit_form_amount.say_which_later_entry_went``).  **Values, not the
    version rows**, because a same-day restatement
    corrects a version IN PLACE (:func:`set_amount`), so an image holding the
    rows would read the edit's own figure back and see no change.

    Args:
        template: The transaction or transfer template to read.
        series_number: See :func:`amount_versions`.

    Returns:
        One ``(effective_date, amount)`` pair per version, ascending, the date
        ``None`` for the first price; empty for a template with no series.
    """
    return tuple(
        (version.effective_date, Decimal(str(version.amount)))
        for version in amount_versions(template, series_number)
    )


def amount_as_of(
    template, on_date: date, series_number: int | None = None,
) -> Decimal | None:
    """Return the amount *template* states for ``on_date``, or ``None``.

    Supersession resolution: the version with the greatest ``effective_date`` at
    or before ``on_date``, which is the one no later version has superseded, and
    the undated first price where every change is later than ``on_date``.  A
    definition with a first price is therefore priced on EVERY day, which
    generation needs: it writes rows into historical pay periods as readily as
    future ones, so answering "no amount" for an early day would refuse to price
    a row the app itself created.

    ``None`` means the series holds NO FIRST PRICE that answers, which is the
    one gap this function does not paper over: it is a template whose
    amount is derived (:func:`owns_its_amount` is ``False``), a one-time bill's
    item (:func:`states_no_price`), or one whose
    creator did not state an amount through :func:`open_series`.  The amount
    model refuses rather than falling back
    (``cash_ledger._definition_cash._stated_amount``), so that gap surfaces as
    a refusal instead of a plausible wrong figure.

    Args:
        template: The transaction or transfer template to resolve.
        on_date: The date to resolve the stated amount for.  For a generated
            row this is the row's own DUE date, never its pay period's bounds
            (developer, 2026-08-11; the rule ruling D5 already applies to a loan
            payment's escrow).
        series_number: See :func:`amount_versions`.  A written row's own, so a bill an
            old schedule left due keeps that schedule's price (**ruling#4960**).

    Returns:
        The stated amount on ``on_date``, or ``None`` when no version answers it.
    """
    resolved = version_in_effect(template, on_date, series_number)
    if resolved is None:
        return None
    return Decimal(str(resolved.amount))


def version_in_effect(
    template, on_date: date, series_number: int | None = None,
) -> TemplateAmountVersion | None:
    """Return the version that answers ``on_date``, or ``None`` when none does.

    **The ONE walk behind rule 2**, shared by :func:`amount_as_of` (which
    reads its amount), :func:`set_amount` and :func:`restate_in_effect` (which
    correct it in place) and :func:`build_amount_history` (which marks it
    Current), so what a row is priced at, what a restatement corrects and what
    the panel calls current cannot be different versions.  The version with the
    greatest ``effective_date`` at or before ``on_date``, the undated first
    price standing before every date.

    Args:
        template: The transaction or transfer template to resolve.
        on_date: The date to resolve for.
        series_number: See :func:`amount_versions`.

    Returns:
        The :class:`~app.models.template_amount_version.TemplateAmountVersion`
        in effect, or ``None`` when the series holds no first price and no
        version dated on or before *on_date*.
    """
    in_effect = [
        version for version in amount_versions(template, series_number)
        if version.effective_date is None or version.effective_date <= on_date
    ]
    return in_effect[-1] if in_effect else None


def _is_corrected_from(version: TemplateAmountVersion, effective_on: date) -> bool:
    """Whether a price stated from *effective_on* corrects *version* rather than joining it.

    *version* is the one in effect on that day (:func:`version_in_effect`).

    * **A dated version standing on that very day is corrected.**  Two prices from
      one day are one fact and its correction, and the partial unique index makes
      the second unrepresentable anyway.
    * **The first price is corrected when it was recorded today and the price is
      stated from today**: a figure typed wrong and put right the same day.
      Worked: a bill made today at $1,000.00 by mistake for $100.00, with a row
      due last week, put right today.  Corrected, last week's row reads $100.00;
      joined, it would keep $1,000.00.  From the next day on, the first price is
      history and the new figure is a change to it.

    Both halves of the second are needed.  A price typed today from the day a
    bill was made, months ago, is a change from that day, and one typed from
    today on a bill made months ago is a change from today: correcting the first
    price for either would re-price every row before it.

    Args:
        version: The version in effect on *effective_on*.
        effective_on: The day the new price is stated from.

    Returns:
        ``True`` when *version* takes the new amount in place.
    """
    if version.effective_date is None:
        return effective_on == display_today() == to_display_date(version.created_at)
    return version.effective_date == effective_on


def _keep_only_changes(template, series_number: int | None = None) -> None:
    """Drop every version of a series that states the price already in effect before it.

    A dated version is a price CHANGE (rule 2), and one whose amount is the
    version's before it changes nothing on any day, so dropping it moves no
    price.  Keeping it would: it goes on standing on its day, and a price stated
    later from an earlier day would lose to it there.  Worked: $100.00, raised to
    $120.00 from 06-01 and then taken back to $100.00 from 06-01, leaves the
    first price alone, so $110.00 stated from 05-01 holds past June.

    Called after every write, so at most the versions next to the one written can
    match; the whole series is walked because that states the rule rather than
    where it can break.  The first price has none before it and always stays.

    Args:
        template: The transaction or transfer template just written.
        series_number: The series written, as :func:`amount_versions` takes it.
    """
    stated = None
    for version in amount_versions(template, series_number):
        amount = Decimal(str(version.amount))
        if amount == stated:
            template.amount_versions.remove(version)
        stated = amount


def _series_changed(template) -> None:
    """Bump *template*'s optimistic-lock counter: a price it has shown changed.

    **The definition's counter guards its PRICE, and its price is rows of
    another table.**  Every stale-form guard on a definition compares the
    counter its form shipped against ``template.version_id`` -- both edit
    forms, and a one-time transfer's card.  Until plan step X-bp the write also stored the
    ``default_amount`` copy on the template, and that UPDATE bumped the counter
    as a side effect; the column went, so the door states the bump itself
    (:meth:`~app.models.mixins.OptimisticLockMixin.bump_for_its_rows`).

    **Opening a series bumps nothing** (task#2734).  A form can hold the
    counter only of a price it was shown, and a series with no version in
    the database has shown none: a definition being created, which every
    create door prices in the request that INSERTs it, or a salary
    profile's definition, whose archive opens its series at today's
    paycheck (its edit form shows no Amount box while the profile prices
    it, ruling#2694).  This skipped only a definition not yet
    INSERTed until task#2734, so the create doors that flush the
    definition before pricing it sent an UPDATE taking ``version_id`` from 1 to 2, with an
    audit-log row for it.  The versions are read rather than the template
    because the one test covers both: a definition not yet INSERTed has
    no version in the database either.  **Every series is read here, not the current
    one**: the first change of a series :func:`open_next_series` has just opened
    changes a price the form was shown, though none of that series is saved yet.

    Args:
        template: The transaction or transfer template whose series changed.
    """
    if any(inspect(version).has_identity for version in template.amount_versions):
        template.bump_for_its_rows()


def _refuse_a_worked_out_amount(template, amount: Decimal) -> None:
    """Raise when *template*'s amount is a computation, so no price can be stated for it.

    **REFUSED since plan step X-bp**: there is no price to state, because the
    definition's rows are priced by a computation -- the paycheck engine, the
    tax year's refund, the loan's contract or the card's balance -- and the
    Recurring and savings pages read that computation live
    (``definition_price.todays_price``).  Both update doors refuse a typed amount
    for such a template before they reach a write door
    (``routes/_edit_form_amount.refuse_a_typed_worked_out_amount``), so a call for
    one is a caller's defect.

    Args:
        template: The transaction or transfer template being stated.
        amount: The amount, for the message.

    Raises:
        ValueError: *template* does not own its amount (:func:`owns_its_amount`).
    """
    if not owns_its_amount(template):
        raise ValueError(
            f"{type(template).__name__} {template.id} does not own its "
            f"amount (a salary profile's, a tax return's, a loan-tracking "
            f"payment's or a card's worked-out payment's), so {amount} cannot "
            f"be stated for it: its rows are priced by the computation, not by a price series."
        )


def open_series(template, amount: Decimal) -> None:
    """State *template*'s FIRST price, which has no date.

    The door every CREATE states its price through: the two recurring forms, the
    investment contribution, a loan payment whose base the operator typed, and
    the one-time transfer producer.  Rule 2 of the module docstring
    says why the first price names no day.  **It takes no day, so a create door
    has none to choose wrong**: each chose one until step#5313 -- the day the item
    was made, or the due date of the row it placed -- and a price then stated from
    any earlier day lost to it on every row due from it.

    Appended through the relationship, so a template that has not been flushed
    yet still records it.  It bumps no counter, for
    :func:`_series_changed`'s reason: no form has been shown a price yet.

    Args:
        template: The transaction or transfer template being created.
        amount: Its first price.

    Raises:
        ValueError: *template* does not own its amount
            (:func:`_refuse_a_worked_out_amount`), or it holds a version
            already, so this is not its first price and :func:`set_amount` is
            the door.
    """
    with db.session.no_autoflush:
        _refuse_a_worked_out_amount(template, amount)
        if template.amount_versions:
            raise ValueError(
                f"{type(template).__name__} {template.id} already states a "
                f"price, so {amount} is not its first.  A change is stated from "
                f"a day, through set_amount."
            )
        template.amount_versions.append(
            TemplateAmountVersion(
                series_number=FIRST_SERIES, effective_date=None, amount=amount,
            ),
        )


def open_next_series(template) -> int:
    """Start *template*'s next price series, a copy of the current one, and return its number.

    **What a schedule that begins does to its definition's prices**, one added or one
    repeating at another rhythm (:func:`app.services.line_start.begin_the_line`, its one
    caller; step#5216's task#6205 and task#6441).  A price belongs to one schedule, so the
    unpaid bills there were go on reading the series they name and the new schedule's rows
    read this one.  Until the new schedule states an amount of its own the two say the
    same, dated changes included: $1,200.00 rising to $1,300.00 from June rises in both.
    From then on each is free to differ, so the copy is no second home for one fact.

    Each copy keeps the time its original was RECORDED (``created_at``), which
    :func:`_is_corrected_from` reads: a first price typed months ago is not one typed
    wrong today.

    It bumps no counter: every price a form was shown still stands.

    Args:
        template: The transaction or transfer template, its rule written.

    Returns:
        The number its rows take from now on (:func:`current_series`): a one-time
        bill's item has no price to copy, so its first schedule's is the first, which
        the save then states.  One whose amount
        is worked out opens none and keeps the number it has: a computation prices its
        rows, and any version it holds is dormant (:func:`owns_its_amount`).
    """
    with db.session.no_autoflush:
        if owns_its_amount(template):
            number = current_series(template) + 1
            template.amount_versions.extend([
                TemplateAmountVersion(
                    series_number=number, effective_date=version.effective_date,
                    amount=version.amount, created_at=version.created_at,
                )
                for version in amount_versions(template)
            ])
        return current_series(template)


def an_edit_starts(template, effective_on: date, *, series_before: int) -> date:
    """Return the first day due an edit of *template* is for: its amount, and a transfer's goals.

    The day typed, or today where it was blank.  Beside a change of how often it repeats, or a
    schedule added, that is the new schedule's first date where it comes before today, which can
    be the payday just gone, so no date of the new schedule reads the old one's amount.

    Args:
        template: The transaction or transfer template being edited, its rule rewritten.
        effective_on: The form's "Amount effective from", or today where it was blank.
        series_before: The definition's :func:`current_series` before the edit.
    """
    today = display_today()
    if effective_on > today or current_series(template) == series_before:
        return effective_on
    return min(today, template.recurrence_rule.newest.starts_on)


def state_an_edits_amount(
    template, amount: Decimal, effective_on: date, *, series_before: int,
    adds_a_schedule: bool,
) -> date | None:
    """State the amount an edit form posts, and return the day it starts.

    **The door both edit forms state their Amount box through.**  The box opens on
    today's price and is posted with every save, so an amount the definition already
    costs on *effective_on* states nothing.

    **Beside a change of how often it repeats, or a schedule added, the amount is the new
    schedule's** (step#5216's task#6205 and task#6441): :func:`open_next_series` has
    opened a series for it, which no old bill reads.  Rent of $1,200.00 due Dec 15 and
    unpaid, made $600.00 every paycheck on Dec 10, still owes $1,200.00 on Dec 15 and
    $600.00 from Jan 9.  In that series:

    * the amount starts on the day :func:`an_edit_starts` says;
    * every change the old schedule had stated for later is dropped: a rise to $1,300.00 a
      month from June is not a rise to $1,300.00 a paycheck.

    **A transfer's first price typed today and put right beside a schedule added is put
    right in both series** (:func:`_is_corrected_from`, step#5313): it was typed wrong, so
    the rows from before the schedule read the amount too.  A one-time $162.25 typed today,
    due yesterday and made to repeat at $200.00, is $200.00 throughout.  Not beside a change
    of how often it repeats, where the old amount was the old schedule's.  A bill's own
    amount is judged on the day it was added (``line_start._keeps_its_price``).

    Args:
        template: The transaction or transfer template being edited, its rule rewritten.
        amount: The amount posted.
        effective_on: The form's "Amount effective from", or today where it was blank.
        series_before: The definition's :func:`current_series` before the edit.
        adds_a_schedule: Whether the edit gives a schedule to a definition that had none.

    Returns:
        The first day *amount* is in effect, or ``None`` where it changes nothing.

    Raises:
        ValueError: See :func:`set_amount`.
    """
    with db.session.no_autoflush:
        if amount_as_of(template, effective_on) == amount:
            return None
        if current_series(template) == series_before:
            set_amount(template, amount, effective_on=effective_on)
            return effective_on
        _refuse_a_worked_out_amount(template, amount)
        starts = an_edit_starts(template, effective_on, series_before=series_before)
        standing = version_in_effect(template, effective_on, series_before)
        if (
            adds_a_schedule and standing.effective_date is None
            and _is_corrected_from(standing, effective_on)
        ):
            standing.amount = amount
            _keep_only_changes(template, series_before)
            starts = effective_on
        for version in amount_versions(template):
            if version.effective_date is not None and version.effective_date > starts:
                template.amount_versions.remove(version)
        _state_from(template, amount, starts)
        _series_changed(template)
        return starts


def set_amount(template, amount: Decimal, *, effective_on: date) -> None:
    """State *template*'s amount as ``amount``, in effect from ``effective_on``.

    **The door for a CHANGE of price**: the two edit forms
    (:func:`state_an_edits_amount`), and a salary
    profile's archive, whose template starts owning its amount at that moment
    (today's paycheck becomes its price).  A series holding nothing yet, which
    the archive and a one-time bill's first schedule meet, takes *amount* as its first price
    (:func:`open_series`), so its day is not recorded.

    What *amount* does to a series, in order:

    1. The version in effect on *effective_on* is CORRECTED in place where the
       new figure corrects it rather than changing it
       (:func:`_is_corrected_from`).
    2. Otherwise a version is appended on that day.
    3. Whatever then states no change is dropped (:func:`_keep_only_changes`):
       the version just appended, where the series already answered *amount*,
       or a later one it overtook.

    So a price stated from a day holds from that day until the next change
    somebody stated, and never loses to one nobody did.  Worked, a yearly bill
    made at $100.00, its amount changed to $120.00 on 12-22 and next due 01-15:
    the series reads $120.00 on 01-15.  With a rise to $130.00 already stated
    from 06-01, rows before June read $120.00 and later ones $130.00.

    **It reads under ``no_autoflush``, and that is a correctness requirement
    rather than a tuning choice.**  Both templates carry an optimistic-lock
    ``version_id_col``, so EVERY separate UPDATE of the row bumps the counter --
    and the eligibility read below queries ``salary_profiles`` while the
    caller's edit of the template is already dirty.  Left to autoflush, that
    query would flush the edit on its own and the caller's later field write
    would flush again, bumping the counter TWICE for one edit and breaking the
    guarantee the stale-form guard rests on (measured: ``version_id`` went from
    1 to 3 on a single rename-plus-amount submit, while this door also wrote
    the scalar copy).  Suppressing the flush lets the caller's one flush carry
    every field of the edit, which is what it did before this door existed.

    Args:
        template: The transaction or transfer template whose amount is stated.
        amount: The stated amount.
        effective_on: The date the amount takes effect.  Back-dating is legal
            and deliberate: a settled row owns the figure it was booked at, so
            restating a past price moves no money that has already moved.

    Raises:
        ValueError: *template* does not own its amount
            (:func:`_refuse_a_worked_out_amount`).
    """
    with db.session.no_autoflush:
        _refuse_a_worked_out_amount(template, amount)
        if not template.amount_versions:
            open_series(template, amount)
            return
        before = series_image(template)
        _state_from(template, amount, effective_on)
        if series_image(template) != before:
            _series_changed(template)


def _state_from(template, amount: Decimal, effective_on: date) -> None:
    """Write *amount* into the current series from *effective_on*, and drop what it leaves idle.

    The three acts :func:`set_amount` lists, for it and for
    :func:`state_an_edits_amount`, each of which says once that the series changed.

    Args:
        template: The transaction or transfer template, which owns its amount.
        amount: The stated amount.
        effective_on: The day it takes effect.
    """
    standing = version_in_effect(template, effective_on)
    if standing is not None and _is_corrected_from(standing, effective_on):
        standing.amount = amount
    else:
        template.amount_versions.append(
            TemplateAmountVersion(
                series_number=current_series(template),
                effective_date=effective_on, amount=amount,
            ),
        )
    _keep_only_changes(template)


def redate_changes(
    template, days: Mapping[TemplateAmountVersion, date],
) -> None:
    """Put each dated price of *template* on its day in *days*: the paydays it is by have moved.

    No price is stated: $60.00 from Dec 31's paycheck is from Dec 30, the day it came.
    **The latest first, and one that would start on or after the next goes**, as a change of
    the answer for money left over does (:meth:`~app.utils.leftover.LeftoverSetting.redated`):
    the next is what its owner last said of every bill from there on.

    A price already on a day one goes to is written over, since a new row for that day would
    meet the old one's key.

    Args:
        template: The transaction or transfer template.
        days: Every dated price it has, whichever series it is in, with its day.
    """
    with db.session.no_autoflush:
        for number in {version.series_number for version in days}:
            wanted: dict[date, tuple[Decimal, datetime]] = {}
            dated = [
                version for version in amount_versions(template, number) if version in days
            ]
            for version in reversed(dated):
                if not wanted or days[version] < min(wanted):
                    wanted[days[version]] = (version.amount, version.created_at)
            for version in dated:
                if version.effective_date in wanted:
                    version.amount, version.created_at = wanted.pop(version.effective_date)
                else:
                    template.amount_versions.remove(version)
            template.amount_versions.extend(
                TemplateAmountVersion(
                    series_number=number, effective_date=day,
                    amount=amount, created_at=recorded,
                )
                for day, (amount, recorded) in wanted.items()
            )
            _keep_only_changes(template, number)
        _series_changed(template)


def restate_in_effect(
    template, amount: Decimal, *, on: date, series_number: int,
) -> None:
    """Correct, IN PLACE, the version of a row's own series that ``on`` reads.

    **A ONE-TIME TRANSFER's price is restated in place, never appended** (rulings
    **R-BAL21** and **R-BAL92**).  Its definition
    holds ONE version, its first price,
    and the transfer is priced through amount rule 3 by that series as of its own due
    date.  A figure typed for such a row at the grid is a correction of the one
    price the definition states, so the version the row's date READS takes the
    figure and the series stays one version.  :func:`set_amount` cannot say
    this: it states a price FROM a day, so on any day after the row was made it
    appends, and a row due before that day keeps the old figure.  This door
    finds the version :func:`amount_as_of` answers for ``on`` -- the same walk,
    :func:`version_in_effect` -- and corrects THAT one, whatever the row's date
    has done since.  Where the definition's own form has since stated a change,
    the figure corrects the version the row reads, and a change it leaves
    stating nothing is dropped (:func:`_keep_only_changes`).

    A no-op when the version already states *amount*; it reads under the
    same ``no_autoflush`` as :func:`set_amount`, for the same reason (the
    optimistic-lock counter must bump once per edit, not once per read).

    Not an arm inside :func:`set_amount`: a second meaning behind a flag
    is the override-parameter shape rule 1 forbids, and the two answer
    different questions -- one STATES a price from a date, this CORRECTS the
    price a date already reads.  Both are the series' own write doors,
    which is why this lives here and not in the one-off module (a door
    across modules would need this module's private helpers).

    Args:
        template: The :class:`~app.models.transfer_template.TransferTemplate`
            whose series is corrected, one with no schedule.
        amount: The corrected figure.
        on: The date whose version is corrected -- the row's own due date,
            AFTER whatever this same edit did to it.
        series_number: The series the row reads (``Transfer.series_number``).

    Raises:
        ValueError: No version answers *on*: *template* holds no first price.
            Every door that makes a transfer's definition states one
            (:func:`open_series`), so this names a state the app does not
            write rather than handling one.
    """
    with db.session.no_autoflush:
        before = series_image(template, series_number)
        in_effect = version_in_effect(template, on, series_number)
        if in_effect is None:
            raise ValueError(
                f"Template {template.id} holds no first price, so there is "
                f"nothing in effect on {on} to restate."
            )
        in_effect.amount = amount
        _keep_only_changes(template, series_number)
        if series_image(template, series_number) != before:
            _series_changed(template)


@dataclass(frozen=True)
class AmountVersionRow:
    """One row of a recurring definition's price-history display.

    Every cell is precomputed here so the edit form renders without arithmetic
    and without comparing a status string ("templates display, never compute"),
    mirroring :class:`~app.services.escrow_calculator.EscrowVersionDisplay`.
    ``status_key`` is a CSS-modifier token and ``status_label`` its caption.
    ``effective_date`` is ``None`` for the first price, which the panel's line
    reads as "Starting price" (ruling#6104).
    """

    effective_date: date | None
    amount: Decimal
    status_key: str
    status_label: str


def build_amount_history(template, on_date: date) -> list[AmountVersionRow]:
    """Build a recurring definition's price history for display, NEWEST first.

    What the edit form shows of the series this module writes (developer,
    2026-08-11).  The series prices the definition's rows, and a price nobody can
    see is one nobody can find wrong: one stated from a mistyped day would show
    only in the rows it priced.  The panel only shows it; the form's Amount box
    is where a price is stated (rule 3).

    Newest first because the current price is what a reader came for; the
    resolution order is ascending and stays inside :func:`amount_versions`.

    Args:
        template: The transaction or transfer template to display.
        on_date: Today -- the date the ``current`` / ``scheduled`` split and the
            in-effect lookup resolve against.

    Returns:
        One :class:`AmountVersionRow` per version, descending by effective date,
        the undated first price last;
        empty for a template with no series, and empty for one whose amount is
        DERIVED even when it holds versions from an earlier mode.
    """
    if not owns_its_amount(template):
        # Eligibility is read LIVE, so a manual loan payment switched to derive
        # mode keeps the versions it recorded while it was manual -- correctly,
        # as the record of what was stated then.  Rendering them would state
        # something false: an adversarial review measured the transfer edit form
        # offering "Current $531.94" from that dormant series while the app was
        # using the $1,910.95 the loan derives.
        return []
    versions = amount_versions(template)
    in_effect = version_in_effect(template, on_date)
    rows = []
    for version in versions:
        status_key, status_label = history_status(
            version, in_effect=in_effect, earliest=versions[0], on_date=on_date,
        )
        rows.append(AmountVersionRow(
            effective_date=version.effective_date,
            amount=Decimal(str(version.amount)),
            status_key=status_key,
            status_label=status_label,
        ))
    rows.reverse()
    return rows


__all__ = [
    "FIRST_SERIES",
    "AmountVersionRow",
    "amount_as_of",
    "amount_versions",
    "an_edit_starts",
    "build_amount_history",
    "current_series",
    "is_salary_linked_template",
    "is_tax_return_template",
    "open_next_series",
    "open_series",
    "owns_its_amount",
    "redate_changes",
    "restate_in_effect",
    "series_image",
    "set_amount",
    "state_an_edits_amount",
    "states_no_price",
    "version_in_effect",
]
