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
   derive-mode loan-payment transfer template and a card's worked-out payment
   all have an amount something else COMPUTES -- the paycheck calculator, P&I
   plus escrow, the card's own balance -- so a series over any of them would
   manufacture a price history nobody ever set.  None gets one.

2. **What a definition is worth on a date** (:func:`amount_as_of`).  The version
   with the greatest ``effective_date`` at or before the date, and before every
   dated version the FIRST price, the one version whose ``effective_date`` is
   NULL.  **The first price has no date because nobody stated one** (step#5313):
   it was the price until the first change, whenever that is, and a date stored
   on it said nothing until a price was stated from an earlier day, when it
   became a price change nobody had made and won on every row due from it.  With
   no date, the price stated last from a day wins from that day until the next
   change somebody stated.  ``None`` is reserved for the one honest gap, a
   definition with no first price.

3. **How an amount is stated.**  :func:`open_series` states the first price, once,
   with no date.  :func:`set_amount` states a price from a day, and it refuses a
   definition rule 1 gives no series (plan step X-bp).  A version already
   standing on that exact day is CORRECTED in place, and so is a first price
   recorded today and restated today: both correct one fact, and neither is a
   change.  **After every write, a version that states no change from the one
   before it is dropped** (:func:`_keep_only_changes`), so a rename, a cadence
   edit or a re-saved form leaves nothing behind, and a rise taken back leaves
   nothing standing on its day to outrank a later price.  **A ONE-OFF's price is
   corrected in place through a third door** (:func:`restate_in_effect`,
   plan step ``balance:X-bi-7b``, ruling **R-BAL29**): its series holds one
   version and a typed figure corrects the version the row's date reads,
   so the series never grows past one.

4. **How a mis-dated version is withdrawn** (:func:`delete_amount_version`).  A
   restatement writes a version at the date it NAMES, so it cannot fix one
   recorded against the wrong date; that is what this exists for.  The EARLIEST
   version is refused, because rule 2 answers every date before the series
   begins from it -- withdrawing it would silently reprice all of pre-history,
   and it also happens to be the only version of a one-version series, so an
   empty series is unreachable by hand.  A mis-dated earliest is corrected the
   way the model already allows: state the amount at the right date, which
   becomes the new earliest, then withdraw the old one.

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

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import inspect

from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.utils.dates import display_today, to_display_date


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


def owns_its_amount(template) -> bool:
    """Return True iff *template*'s amount is STATED rather than derived.

    The single eligibility predicate for the price series, applied identically
    by the write door, the backfill and every display.  Two kinds of recurring
    definition are refused a series, and both for the same reason -- their
    amount is a computation, so versioning it would record a history nobody
    stated:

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
        return not is_salary_linked_template(template)
    if template.card_payment_settings is not None:
        return False
    settings = template.settings
    return settings is None or not settings.derive_from_loan


def amount_versions(template) -> list[TemplateAmountVersion]:
    """Return *template*'s amount versions, oldest first.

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

    Returns:
        The template's versions ascending by ``(effective_date, id or 0)``, an
        undated one first; empty for a template that has none.
    """
    return sorted(
        template.amount_versions,
        key=lambda version: (
            version.effective_date is not None,
            version.effective_date,
            version.id or 0,
        ),
    )


def series_image(template) -> tuple[tuple[date | None, Decimal], ...]:
    """Return *template*'s price history as plain values, oldest first.

    ``((effective_date, amount), ...)`` off :func:`amount_versions`, for a
    caller that asks whether an act CHANGED the series: the update routes
    capture it before an edit and the conflict chooser compares it after
    (``routes/_recurrence_regenerate.PreEditTemplateState``, plan step
    X-bp).  **Values, not the version rows**, because a same-day restatement
    corrects a version IN PLACE (:func:`set_amount`), so an image holding the
    rows would read the edit's own figure back and see no change.

    Args:
        template: The transaction or transfer template to read.

    Returns:
        One ``(effective_date, amount)`` pair per version, ascending, the date
        ``None`` for the first price; empty for a template with no series.
    """
    return tuple(
        (version.effective_date, Decimal(str(version.amount)))
        for version in amount_versions(template)
    )


def amount_as_of(template, on_date: date) -> Decimal | None:
    """Return the amount *template* states for ``on_date``, or ``None``.

    Supersession resolution: the version with the greatest ``effective_date`` at
    or before ``on_date``, which is the one no later version has superseded, and
    the undated first price where every change is later than ``on_date``.  A
    definition with a first price is therefore priced on EVERY day, which
    generation needs: it writes rows into historical pay periods as readily as
    future ones, so answering "no amount" for an early day would refuse to price
    a row the app itself created.

    ``None`` means the series holds NO FIRST PRICE that answers, which is the
    one gap this function does not paper over: it is either a template whose
    amount is derived (:func:`owns_its_amount` is ``False``) or one whose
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

    Returns:
        The stated amount on ``on_date``, or ``None`` when no version answers it.
    """
    resolved = _version_in_effect(template, on_date)
    if resolved is None:
        return None
    return Decimal(str(resolved.amount))


def _version_in_effect(template, on_date: date) -> TemplateAmountVersion | None:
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

    Returns:
        The :class:`~app.models.template_amount_version.TemplateAmountVersion`
        in effect, or ``None`` when the template holds no first price and no
        version dated on or before *on_date*.
    """
    in_effect = [
        version for version in amount_versions(template)
        if version.effective_date is None or version.effective_date <= on_date
    ]
    return in_effect[-1] if in_effect else None


def _is_corrected_from(version: TemplateAmountVersion, effective_on: date) -> bool:
    """Whether a price stated from *effective_on* corrects *version* rather than joining it.

    *version* is the one in effect on that day (:func:`_version_in_effect`).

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


def _keep_only_changes(template) -> None:
    """Drop every version that states the price already in effect before it.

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
    """
    stated = None
    for version in amount_versions(template):
        amount = Decimal(str(version.amount))
        if amount == stated:
            template.amount_versions.remove(version)
        stated = amount


def _series_changed(template) -> None:
    """Bump *template*'s optimistic-lock counter: a price it has shown changed.

    **The definition's counter guards its PRICE, and its price is rows of
    another table.**  Every stale-form guard on a definition compares the
    counter its form shipped against ``template.version_id`` -- both edit
    forms, and a placed row's card (``routes/transactions/_gates
    ._stale_form_conflict``, which pins the definition's because a one-off's
    price lives there) -- and SQLAlchemy bumps the counter only on an UPDATE
    of the template's own row.  A version appended or corrected changes no
    column of that row, so a price-only save left the counter where it was
    and a second stale form saved over the first.  Until plan step X-bp the
    write also stored the ``default_amount`` copy on the template, and that
    UPDATE bumped the counter as a side effect; the column went, so the door
    states the bump itself.  Assigning the next value makes the flush
    ``UPDATE ... SET version_id = n + 1 WHERE id = ? AND version_id = n``:
    the mapper takes an assigned counter as the new value and still checks
    the loaded one, so a concurrent writer still raises ``StaleDataError``
    and an edit that also writes a column of the row bumps once.

    **Opening a series bumps nothing** (task#2734).  A form can hold the
    counter only of a price it was shown, and a series with no version in
    the database has shown none: a definition being created, which every
    create door prices in the request that INSERTs it, or a salary
    profile's definition, whose archive opens its series at today's
    paycheck (its edit form shows no Amount box while the profile prices
    it, ruling#2694).  This skipped only a definition not yet
    INSERTed until task#2734, so the three create doors that flush the
    definition before pricing it (both recurring forms and the one-off
    producer) sent an UPDATE taking ``version_id`` from 1 to 2, with an
    audit-log row for it.  The versions are read rather than the template
    because the one test covers both: a definition not yet INSERTed has
    no version in the database either.

    Args:
        template: The transaction or transfer template whose series changed.
    """
    if any(inspect(version).has_identity for version in template.amount_versions):
        template.version_id = template.version_id + 1


def _refuse_a_worked_out_amount(template, amount: Decimal) -> None:
    """Raise when *template*'s amount is a computation, so no price can be stated for it.

    **REFUSED since plan step X-bp**: there is no price to state, because the
    definition's rows are priced by a computation -- the paycheck engine, the
    loan's contract or the card's balance -- and the Recurring and savings pages
    read that computation live (``obligations_aggregator.todays_price``).  Both
    update doors refuse a typed amount for such a template before they reach a
    write door (``routes/_amount_version_actions.refuse_a_typed_worked_out_amount``),
    so a call for one is a caller's defect.

    Args:
        template: The transaction or transfer template being stated.
        amount: The amount, for the message.

    Raises:
        ValueError: *template* does not own its amount (:func:`owns_its_amount`).
    """
    if not owns_its_amount(template):
        raise ValueError(
            f"{type(template).__name__} {template.id} does not own its "
            f"amount (a salary profile's, a loan-tracking payment's or a "
            f"card's worked-out payment's), so {amount} cannot be stated for "
            f"it: its rows are priced by the computation, not by a price series."
        )


def open_series(template, amount: Decimal) -> None:
    """State *template*'s FIRST price, which has no date.

    The door every CREATE states its price through: the two recurring forms, the
    investment contribution, a loan payment whose base the operator typed, and
    the one-off and one-time transfer producers.  Rule 2 of the module docstring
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
            TemplateAmountVersion(effective_date=None, amount=amount),
        )


def set_amount(template, amount: Decimal, *, effective_on: date) -> None:
    """State *template*'s amount as ``amount``, in effect from ``effective_on``.

    **The door for a CHANGE of price**: the two edit forms, and a salary
    profile's archive, whose template starts owning its amount at that moment
    (today's paycheck becomes its price).  A series holding nothing yet, which
    only the archive can meet, takes *amount* as its first price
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
        standing = _version_in_effect(template, effective_on)
        if standing is not None and _is_corrected_from(standing, effective_on):
            standing.amount = amount
        else:
            template.amount_versions.append(
                TemplateAmountVersion(effective_date=effective_on, amount=amount),
            )
        _keep_only_changes(template)
        if series_image(template) != before:
            _series_changed(template)


def restate_in_effect(template, amount: Decimal, *, on: date) -> None:
    """Correct, IN PLACE, the version of *template*'s series that ``on`` reads.

    **A ONE-OFF's price is restated in place, never appended** (rulings
    **R-BAL21** and **R-BAL29**, plan step ``balance:X-bi-7b``).  A one-off
    is a rule-less definition whose series holds ONE version, its first price,
    and the row is priced through amount rule 3 by that series as of its own due
    date.  A figure typed for such a row at the grid is a correction of the one
    price the definition states, so the version the row's date READS takes the
    figure and the series stays one version.  :func:`set_amount` cannot say
    this: it states a price FROM a day, so on any day after the row was made it
    appends, and a row due before that day keeps the old figure.  This door
    finds the version :func:`amount_as_of` answers for ``on`` -- the same walk,
    :func:`_version_in_effect` -- and corrects THAT one, whatever the row's date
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
        template: The :class:`~app.models.transaction_template.TransactionTemplate`
            whose series is corrected -- a rule-less definition's at the one
            door that calls this today.
        amount: The corrected figure.
        on: The date whose version is corrected -- the row's own due date,
            AFTER whatever this same edit did to it.

    Raises:
        ValueError: No version answers *on*: *template* holds no first price.
            Every door that makes a definition states one
            (:func:`open_series`), so this names a state the app does not
            write rather than handling one.
    """
    with db.session.no_autoflush:
        before = series_image(template)
        in_effect = _version_in_effect(template, on)
        if in_effect is None:
            raise ValueError(
                f"Template {template.id} holds no first price, so there is "
                f"nothing in effect on {on} to restate."
            )
        in_effect.amount = amount
        _keep_only_changes(template)
        if series_image(template) != before:
            _series_changed(template)


def _may_withdraw(versions, index: int) -> bool:
    """Return whether ``versions[index]`` may be withdrawn from the series.

    **THE one statement of the withdrawal rule**, so
    :func:`delete_amount_version` and :func:`build_amount_history`'s
    ``is_deletable`` cannot disagree -- the UI offering a Remove the service
    then refuses is two spellings of one rule, which is what
    :class:`AmountVersionRow`'s docstring already claimed was not happening
    (``CLAUDE.md`` rule 14).  It was ``index > 0`` in the builder against a
    newest-price test in the service, and after plan step balance:X-au-e the
    two disagreed about every middle version as well as the newest.

    A version may go only when the version BEFORE it states the same amount:
    every date it answered is then answered identically without it, so no row,
    no projection and no balance can move.  The earliest version is never
    withdrawable -- :func:`amount_as_of` holds flat before it, so removing it
    re-anchors the whole pre-history.

    Args:
        versions: The template's versions, ascending (:func:`amount_versions`).
        index: The position of the version being considered.

    Returns:
        ``True`` when withdrawing it changes what the series answers on no
        date at all.
    """
    if index == 0:
        return False
    return Decimal(str(versions[index - 1].amount)) == Decimal(
        str(versions[index].amount),
    )


def delete_amount_version(template, version_id: int) -> bool:
    """Withdraw one amount version from *template*'s series.

    The correction path for a version recorded against the wrong DATE, which
    restating the amount cannot fix (a restatement writes a version at the date
    it names and leaves the mis-dated one standing).  Scoped to ``template``'s
    own versions, so the caller's ownership check on the template is the whole
    authorisation: a ``version_id`` belonging to anyone else simply is not found.

    **The EARLIEST version is refused**, for the reason :func:`amount_as_of`
    holds flat before it: that version answers every date before the series
    begins, so withdrawing it reprices all of pre-history without saying so.
    It is also the only version of a one-version series, which makes an EMPTY
    series -- the gap :func:`amount_as_of` reports as ``None`` -- unreachable by
    hand.  A mis-dated earliest is still correctable: state the amount at the
    right date, which becomes the new earliest, then withdraw the old one.

    **A withdrawal that would change the PRICE on ANY DATE is refused too**,
    and that is what keeps this a correction of the RECORD rather than a
    money-moving act.  Unlike every other amount-changing path in the app, this
    one runs no regeneration and offers no conflict chooser, so a moved price
    here moves silently.

    **The predicate compared only the NEWEST price until plan step
    balance:X-au-e, and that was a live defect the moment rows started
    resolving.**  While generation copied ``default_amount`` onto each row, a
    MIDDLE version's withdrawal moved no stored figure and the newest-price
    test was sufficient.  A generated row resolves through
    :func:`amount_as_of` on its own due date now, so withdrawing a middle
    version re-prices every row inside that version's window.  Measured on a
    production clone 2026-09-03: Geico's series was
    ``[2026-04-01 $178.00, 2026-06-01 $178.32, 2026-09-01 $165.30]``, the
    2026-06-01 entry was WITHDRAWABLE, and taking it moved one row from
    ``$178.32`` to ``$178.00`` under a flash reading only "Amount history entry
    removed".

    **The rule that replaces it is one sentence and subsumes the old one**: a
    version may be withdrawn only when the version BEFORE it states the same
    amount, so the series answers identically on every date once it is gone.
    For the newest entry that is exactly the old test -- its predecessor
    becomes the newest -- so the special case disappears rather than being kept
    beside the general one.

    **The correction path stays complete**, because a restatement is what
    changes a price and a withdrawal is what tidies the record afterwards.  An
    entry dated wrongly is repaired by stating the same amount at the right date
    -- which appends (:func:`set_amount`) and leaves the newest
    price untouched -- and then withdrawing the old entry, which is now neither
    earliest nor price-bearing.  Cancelling a SCHEDULED rise is a price change,
    so it belongs in the Amount field: restating the old figure on that date
    corrects the entry in place.

    Args:
        template: The transaction or transfer template that owns the version.
        version_id: The
            :class:`~app.models.template_amount_version.TemplateAmountVersion`
            primary key to withdraw.

    Returns:
        ``True`` when the version was removed; ``False`` when no such version
        belongs to this template, when it is the earliest one, or when
        withdrawing it would change what the series answers on any date.
    """
    versions = amount_versions(template)
    for index, version in enumerate(versions):
        if version.id != version_id:
            continue
        if not _may_withdraw(versions, index):
            return False
        template.amount_versions.remove(version)
        return True
    return False


@dataclass(frozen=True)
class AmountVersionRow:
    """One row of a recurring definition's price-history display.

    Every cell is precomputed here so the edit form renders without arithmetic
    and without comparing a status string ("templates display, never compute"),
    mirroring :class:`~app.services.escrow_calculator.EscrowVersionDisplay`.
    ``status_key`` is a CSS-modifier token and ``status_label`` its caption;
    ``is_deletable`` is :func:`delete_amount_version`'s own verdict for this row,
    read off the same rule rather than restated in the template.
    ``effective_date`` is ``None`` for the first price, which the panel's line
    reads as "Starting price" (ruling#6104).
    """

    id: int
    effective_date: date | None
    amount: Decimal
    status_key: str
    status_label: str
    is_deletable: bool


def _version_status(version, is_current: bool, is_earliest: bool,
                    on_date: date) -> tuple[str, str]:
    """Classify one amount version for the history display: ``(key, label)``.

    The version in effect on ``on_date`` is ``current``; a future-dated one is
    ``scheduled`` (a price change already queued); the oldest version, when it
    is neither, is ``earliest`` -- named because it is the one every date before
    the series answers from, and the one :func:`delete_amount_version` refuses.
    Anything else is a superseded ``past`` version.

    Args:
        version: The :class:`~app.models.template_amount_version.TemplateAmountVersion`.
        is_current: Whether this is the version in effect on ``on_date``
            (:func:`_version_in_effect`).
        is_earliest: Whether this is the oldest version of the series.
        on_date: Today (the cutoff the ``scheduled`` classification uses).

    Returns:
        ``(status_key, status_label)`` for the version.
    """
    if is_current:
        return ("current", "Current")
    if version.effective_date is not None and version.effective_date > on_date:
        return ("scheduled", "Scheduled")
    if is_earliest:
        return ("earliest", "Earliest")
    return ("past", "Past")


def build_amount_history(template, on_date: date) -> list[AmountVersionRow]:
    """Build a recurring definition's price history for display, NEWEST first.

    The edit form's read-and-correct surface for the series this module writes
    (developer, 2026-08-11).  Until plan step X-au-e prices rows from it, the
    series is a fact the app records and nothing renders, and a fact nobody can
    see is a fact nobody can find wrong -- a price stamped against a mistyped
    date would surface only once it started moving money.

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
        # using the $1,910.95 the loan derives, with a live Remove button beside
        # it.  A price nothing prices from is history, not a control.
        return []
    versions = amount_versions(template)
    in_effect = _version_in_effect(template, on_date)
    rows = []
    for index, version in enumerate(versions):
        status_key, status_label = _version_status(
            version, version is in_effect, index == 0, on_date,
        )
        rows.append(AmountVersionRow(
            id=version.id,
            effective_date=version.effective_date,
            amount=Decimal(str(version.amount)),
            status_key=status_key,
            status_label=status_label,
            is_deletable=_may_withdraw(versions, index),
        ))
    rows.reverse()
    return rows


__all__ = [
    "AmountVersionRow",
    "amount_as_of",
    "amount_versions",
    "build_amount_history",
    "delete_amount_version",
    "is_salary_linked_template",
    "open_series",
    "owns_its_amount",
    "restate_in_effect",
    "series_image",
    "set_amount",
]
