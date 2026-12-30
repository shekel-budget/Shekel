"""
Shekel Budget App -- a card's one payment, made with the card

Plan step **credit_card:CC-6**, task#2933 (ruling#2888, ruling#2926,
ruling#2669): **every card has one payment**, a payoff row each payday from the
owner's primary account covering everything on the card, made by the door that
brings the card into being.  The amount is the card's to work out
(:attr:`~app.enums.CardPaymentModeEnum.CARD_BALANCE`, which reads no terms, so
a card with none works): the rows store no figure, and a row reads $0.00 when
nothing is owed.

**It stops and starts with the card** (task#3697): the account's archive
and unarchive doors (:mod:`app.routes.accounts.lifecycle`) archive and restore
it through the transfers' own acts, and an archived account re-typed into a
card has the payment made here archived at once.

**Two calls, because the refusals come before any write.**  :func:`plan_payoff`
answers who pays and what the payment is called, or refuses with a sentence,
while nothing is written yet: a card the owner cannot pay from anywhere is not
made at all, and the database's own refusals (``uq_transfer_templates_user_name``,
the from-side rule ``transfer_service`` holds) are never what an owner meets.
:func:`make_payoff` then writes the payment for a card that exists.  The doors
are account creation and a re-type into a card; both call these two and nothing
else, so the two cannot come to disagree about what a card's payment is.

**The payer is the primary**, the account the grid opens on
(:func:`app.services.account_resolver.resolve_grid_account` with no override,
the bill form's default payer for the same reason, task#2931): the caller
resolves it before the card's write and hands it in, as the read pass is the
caller's.  It must be able to pay a card, so an account that holds no cash (a
card, or with no active checking account the 401(k), brokerage account or
property the grid falls back to, task#5095) is refused rather than
replaced by a guess, by the fact "Paid from" lists accounts by
(``ref.account_types.is_liquid``, ``movement_account.paid_from_accounts``), and
so is the account a re-type would make a card while the grid opens on it: the
owner picks the grid's account, not the re-type.

**It starts in the current paycheck** (ruling#2669): the repeat starts on the
pass's day, and a pay-period repeat normalises that onto the paycheck holding
it, so its first occurrence is that paycheck's payday.  No row lands on or
before an account's books opening (rulings R-PC85, R-PC86), so the first row
follows from when the card's books open.  A card added today opens today, so
its first row is the next payday: measured through the create door, a card
added on Nov 13 owing $500.00 in the paycheck that began Nov 9 is paid
$500.00 on Nov 23, then $0.00 (``test_the_card_payoff``).  An account re-typed
into a card is paid from the current paycheck's payday when its books opened
before that payday, as a payment set up by hand is, and from the next when they
opened later.

**It switches to a payment scheduled with the card company and back**
(task#2679; ruling#2888, ruling#2889): the same payment, its
settings' mode changed and its repeat rewritten when the repeat's kind changes
(:func:`switch_payment`), so the one-per-card key that held the payoff row's
place holds the scheduled payment's.  A card has one of four payments
(:data:`PAYMENT_CHOICES`): payoff rows, or the statement balance, the minimum
or everything on the card on each statement's due date.  The rows follow
through the maintain pass, which is the door's to run, because a row the
owner typed over is asked about first.

Boundary discipline: no Flask import; the caller owns the transaction.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from app import ref_cache
from app.enums import CardPaymentModeEnum, RecurrenceUnitEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_payment_settings import CardPaymentSettings
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence, transfer_service
from app.services._recurrence_common import holds_a_note
from app.services.balance_at import BalanceContext
from app.services.card_terms import is_configured_card
from app.services.cash_ledger import AmountRule, transfer_amount_rule
from app.services.definition_accounts import accounts_of
from app.services.generation_schedule import GenerationSchedule
from app.services.line_places import DefinitionLine, dates_of_the_deleted
from app.services.line_start import begin_the_line
from app.services.new_rhythm import NewRhythm, TakesOver, end_the_old_line
from app.services.old_card_payment import is_an_old_payment
from app.services.planned_rows_books import revert_refusal
from app.services.recurrence import (
    RecurrenceSpec,
    author_rule,
    follows_card_due_dates,
    reauthor_rule,
    recurrence_spec,
)
from app.utils.balance_predicates import is_cancelled, is_projected_clause

#: The payment's name: plain words with the card's own name in them, never an
#: id (task#2933).
PAYOFF_NAME = "Pay off {card}"

#: The refusal when the owner has no account the grid can open on.
NO_ACCOUNT_TO_PAY_FROM = (
    "'{card}' needs an account to pay it from: a card's payment comes out of "
    "a checking or savings account each payday, and you have no active one. "
    "Add one first."
)

#: The refusal when the primary holds no cash: a card, a retirement or
#: investment account, a property.
PRIMARY_CANNOT_PAY_A_CARD = (
    "'{card}' needs an account to pay it from: a card's payment comes out of "
    "the account the grid opens on, and that is '{primary}', which holds no "
    "cash. Choose a checking or savings account as the grid's account in "
    "Settings first, or add one."
)

#: The refusal when a re-type would make the primary itself a card.
PRIMARY_CANNOT_BECOME_A_CARD = (
    "'{card}' cannot become a credit card while the grid opens on it: a "
    "card's payment comes out of the account the grid opens on each payday. "
    "Choose another checking or savings account as the grid's account in "
    "Settings first."
)

#: The refusal when the payment's name is taken by another recurring transfer.
PAYOFF_NAME_TAKEN = (
    "'{card}' pays off through a recurring transfer named '{name}', and one "
    "of that name already exists. Rename that transfer first."
)

#: The refusal of a scheduled payment on a card with no terms: its dates are
#: the statements' due dates, which the terms decide.
SCHEDULED_NEEDS_TERMS = (
    "'{card}' has no terms yet, so it has no statement due dates for a "
    "scheduled payment to fall on. Save the card's terms first."
)

#: The refusal of a change to an archived card's payment, archived with it
#: (task#3697).
ARCHIVED_CARD_PAYMENT = (
    "'{card}' is archived, and its payment with it. Restore the card to "
    "change its payment."
)


@dataclass(frozen=True)
class PaymentShape:
    """One payment a card can have: how much, and on which repeat.

    Attributes:
        mode: The amount the card works out.
        unit: The repeat: each payday (``PERIOD``) or each statement's due
            date (``DUE_DATE``), always every 1.
    """

    mode: CardPaymentModeEnum
    unit: RecurrenceUnitEnum

    @property
    def is_scheduled(self) -> bool:
        """Return whether this is a payment scheduled with the card company.

        Returns:
            ``True`` when it falls on each statement's due date.
        """
        return follows_card_due_dates(self.unit)


#: Payoff rows: everything on the card, each payday (ruling#2888,
#: ruling#2910), the payment a card is made with.
PAYOFF_ROWS = PaymentShape(CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD)

#: The four payments a card can have, by the token the card's page posts:
#: payoff rows, or one of the three amounts on each statement's due date, as
#: the owner scheduled it with the card company (ruling#2888,
#: ruling#2889).
PAYMENT_CHOICES: dict[str, PaymentShape] = {
    "payoff": PAYOFF_ROWS,
    "statement": PaymentShape(
        CardPaymentModeEnum.STATEMENT_BALANCE, RecurrenceUnitEnum.DUE_DATE,
    ),
    "minimum": PaymentShape(
        CardPaymentModeEnum.MINIMUM_PAYMENT, RecurrenceUnitEnum.DUE_DATE,
    ),
    "everything": PaymentShape(
        CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.DUE_DATE,
    ),
}


@dataclass(frozen=True)
class OldPayments:
    """What a switch did with the payments of the schedules before it, by the day each is due.

    Only those their owner would look for (step#4601's Decision): one they moved, one
    holding a note, one due before today, and one that was cancelled.  The plain ones to
    come are what the switch says it replaces, and go without a list.

    Attributes:
        removed: The days of the unpaid ones removed, in order.
        cancelled: The days of the unpaid ones cancelled to keep their note, in order.
        planned_again: The days of those an earlier switch left cancelled and this one
            set back to unpaid, in order.
    """

    removed: tuple[date, ...] = ()
    cancelled: tuple[date, ...] = ()
    planned_again: tuple[date, ...] = ()


@dataclass(frozen=True)
class RepeatChange:
    """A switch that rewrote the payment's repeat.

    Attributes:
        after: The repeat it has now, as stored.
        left: The ids of the payments the switch took out of the old repeat's line
            (:func:`~app.services.new_rhythm.end_the_old_line`) that the new one's did not
            take in (:func:`~app.services.line_start.begin_the_line`): each is on a day the
            new repeat has nothing for, or beside the one it has.
        old: What it did with the old payments (:func:`_settle_the_old_ones`).
    """

    after: RecurrenceSpec
    left: frozenset[int]
    old: OldPayments


@dataclass(frozen=True)
class Payoff:
    """What a card's payment will be, settled before anything is written.

    Attributes:
        payer: The account the payment comes out of, the owner's primary.
        name: The payment's name, :data:`PAYOFF_NAME` for the card.
    """

    payer: Account
    name: str


def card_payment_on(card_id: int) -> CardPaymentSettings | None:
    """Return the worked-out payment naming *card_id*, or ``None``.

    At most one can (``uq_card_payment_settings_card_account_id``), and an
    archived one still does: its settings row stays.

    Args:
        card_id: ``budget.accounts.id`` of the card, owner-checked by the
            caller.

    Returns:
        The :class:`CardPaymentSettings` row, or ``None`` when no payment
        names the account.
    """
    return (
        db.session.query(CardPaymentSettings)
        .filter_by(card_account_id=card_id)
        .one_or_none()
    )


def payer_account_id(card: Account) -> int:
    """Return the account that pays *card*: the one its payment comes out of.

    Where an envelope made for a charge on the card goes (step#5116, a recorded
    Decision): the account the money will leave.  The payment's NEWEST account, not the
    one on the charge's day: the merchant's answer comes to name that envelope for every
    later paycheck, and an account the card has left would be the wrong home for it.  A
    transfer out of a card is refused when it is made (``transfer_service._validation``);
    an account re-typed as a card while it pays one is step#6728's to refuse.

    Args:
        card: The card, owner-checked by the caller.

    Returns:
        ``budget.accounts.id`` of the payer.

    Raises:
        RuntimeError: When no payment names the card, which no door makes: each gives a
            card its payment as it makes one (:func:`make_payoff`).  Raised rather than
            answered with another account, which would be a guess about whose money it is.
    """
    payment = card_payment_on(card.id)
    if payment is None:
        raise RuntimeError(
            f"Card {card.id} ({card.name!r}) has no payment, so nothing says which "
            "account pays it.  Every door that makes a card makes its payment."
        )
    return payment.template.newest_from_account_id


def card_ids_with_a_payment(accounts: Iterable[Account]) -> frozenset[int]:
    """Return the ids of *accounts* that are cards with a payment of their own.

    What the transfer forms say beside a destination (task#4046): a
    transfer into such a card is an extra payment, which the card's own
    payment works out what is left after (ruling R-CC22).  Read off the
    settings rows, the fact the sentence states, in one query; every active
    card has one (task#2933), and an archived card's payment keeps its
    row (:func:`card_payment_on`).

    Args:
        accounts: The accounts a form offers, the owner's.

    Returns:
        The ids of those a card payment names.
    """
    return frozenset(
        card_id for (card_id,) in db.session.query(
            CardPaymentSettings.card_account_id,
        ).filter(
            CardPaymentSettings.card_account_id.in_(
                [account.id for account in accounts],
            ),
        )
    )


def plan_payoff(
    user_id: int,
    card_name: str,
    primary: Account | None,
    *,
    card_id: int | None = None,
) -> Payoff:
    """Return who pays a card and what its payment is called, or refuse.

    Asked before the card's own write, so a refusal leaves nothing behind.

    Args:
        user_id: The card's owner.
        card_name: The card's name, as it will be (a create) or is (a re-type).
        primary: The owner's primary account, resolved by the caller; ``None``
            when the owner has none.
        card_id: The account becoming a card, for a re-type; ``None`` for a
            card not yet made.  The primary may be that account, which a
            re-type is about to make a card.

    Returns:
        The :class:`Payoff` :func:`make_payoff` writes.

    Raises:
        ValidationError: When there is no primary, when the primary is the
            account becoming a card or holds no cash, or when the payment's
            name is already a recurring transfer's.
    """
    if primary is None:
        raise ValidationError(NO_ACCOUNT_TO_PAY_FROM.format(card=card_name))
    if primary.id == card_id:
        raise ValidationError(PRIMARY_CANNOT_BECOME_A_CARD.format(card=card_name))
    if not primary.account_type.is_liquid:
        raise ValidationError(PRIMARY_CANNOT_PAY_A_CARD.format(
            card=card_name, primary=primary.name,
        ))
    name = PAYOFF_NAME.format(card=card_name)
    taken = db.session.query(
        db.session.query(TransferTemplate)
        .filter_by(user_id=user_id, name=name)
        .exists()
    ).scalar()
    if taken:
        raise ValidationError(PAYOFF_NAME_TAKEN.format(card=card_name, name=name))
    return Payoff(payer=primary, name=name)


def make_payoff(
    card: Account, payoff: Payoff, ctx: BalanceContext,
) -> TransferTemplate:
    """Write *card*'s payment: its definition, its settings, its repeat, its rows.

    Each payday from the paycheck holding the pass's day (ruling#2669), the
    whole balance worked out, no figure stated (ruling#2667).  Built in the
    order the doors build a definition: the template and its settings, then
    the repeat authored onto it, then the rows ``transfer_recurrence`` writes
    through ``transfer_service``.

    Args:
        card: The card, flushed, of a revolving type.
        payoff: What :func:`plan_payoff` settled for it.
        ctx: The caller's read pass for the card's owner, built after the card
            exists.

    Returns:
        The flushed payment :class:`TransferTemplate`.

    Raises:
        ValidationError: From ``transfer_service`` when a row cannot be made.
        NotFoundError: From ``transfer_service`` when an account it names is
            gone.
    """
    template = TransferTemplate(
        user_id=card.user_id,
        newest_from_account_id=payoff.payer.id,
        newest_to_account_id=card.id,
        name=payoff.name,
    )
    template.card_payment_settings = CardPaymentSettings(
        user_id=card.user_id,
        mode_id=ref_cache.card_payment_mode_id(PAYOFF_ROWS.mode),
    )
    db.session.add(template)
    db.session.flush()
    author_rule(
        _repeat_from_this_paycheck(card.user_id, PAYOFF_ROWS.unit, ctx),
        ctx.calendar(),
        template,
    )
    transfer_recurrence.generate_for_template(
        template, GenerationSchedule.for_pass(ctx), ctx.scenario_id,
    )
    return template


def _repeat_from_this_paycheck(
    user_id: int, unit: RecurrenceUnitEnum, ctx: BalanceContext,
) -> RecurrenceSpec:
    """Return a card payment's repeat, starting in the current paycheck.

    ruling#2669: a passed payday or due date in the paycheck holding the
    pass's day is placed now.  A payday repeat states the day itself, which
    the repeat normalises onto that paycheck's payday.  A due-date repeat's
    first date is a bound, the first day it covers (``recurrence``'s
    ``_resolution`` says why), so it states that paycheck's first day, and a
    statement due earlier in the paycheck is paid now rather than a month
    later.  A day in no paycheck (past the saved schedule) covers from the day
    itself, as the payday repeat's own normalisation would find no paycheck
    to move it onto either.

    Args:
        user_id: The payment's owner.
        unit: Each payday or each statement's due date.
        ctx: The read pass, its day and calendar the owner's.

    Returns:
        The :class:`RecurrenceSpec` to author, every 1 and never ending.
    """
    starts_on = ctx.as_of
    if follows_card_due_dates(unit):
        period = ctx.calendar().period_containing(ctx.as_of)
        if period is not None:
            starts_on = period.start_date
    return RecurrenceSpec(user_id=user_id, unit=unit, starts_on=starts_on)


def current_choice(settings: CardPaymentSettings) -> str:
    """Return the :data:`PAYMENT_CHOICES` token of the payment *settings* names.

    Its mode and its repeat's kind together.  **Every card's payment is one of
    the four**: this module alone sets how one repeats, every 1, and what else
    rewrites a repeat (a change of paydays or of the card's terms) moves its
    start and its end; the transfer's own form refuses any part of it
    (``routes.transfers._helpers.card_payment_repeat_refusal``).

    Args:
        settings: The card's payment settings, its definition loaded.

    Returns:
        The token.

    Raises:
        RuntimeError: The payment is none of the four, which no door makes.
            Naming one anyway would tell the owner the card is paid as it is
            not.
    """
    mode = ref_cache.card_payment_mode_member(settings.mode_id)
    template = settings.template
    repeat = (
        recurrence_spec(template.recurrence_rule) if template.recurs else None
    )
    if repeat is not None and repeat.interval_n == 1:
        shape = PaymentShape(mode, repeat.unit)
        for token, choice in PAYMENT_CHOICES.items():
            if choice == shape:
                return token
    how_often = (
        "never" if repeat is None else f"every {repeat.interval_n} {repeat.unit.name}"
    )
    raise RuntimeError(
        f"Card payment '{template.name}' (transfer template {template.id}) pays "
        f"{mode.name} and repeats {how_often}, which is none of the payments a "
        f"card can have: {', '.join(PAYMENT_CHOICES)}."
    )


def switch_refusal(card: Account, shape: PaymentShape) -> str | None:
    """Return why *card*'s payment cannot become *shape*, or ``None``.

    Asked before :func:`switch_payment` writes anything, so a refusal is a
    sentence rather than the database's.

    Args:
        card: The card, owner-checked and revolving.
        shape: The payment the owner chose.

    Returns:
        :data:`ARCHIVED_CARD_PAYMENT` for an archived card, whose payment is
        archived with it; :data:`SCHEDULED_NEEDS_TERMS` for a scheduled
        payment on a dormant card (its dates are the terms' due dates, and its
        statement and minimum amounts read the terms too); else ``None``.
    """
    if not card.is_active:
        return ARCHIVED_CARD_PAYMENT.format(card=card.name)
    if shape.is_scheduled and not is_configured_card(card):
        return SCHEDULED_NEEDS_TERMS.format(card=card.name)
    return None


def switch_payment(
    settings: CardPaymentSettings, shape: PaymentShape, ctx: BalanceContext,
) -> RepeatChange | None:
    """Make the card's payment *shape*: its mode, and its repeat when its kind changes.

    The rows follow through the maintain pass, which the door runs so that rows the
    owner typed over can be asked about first.  **But for the old ones with no amount
    typed on them**, which are settled here (:func:`_settle_the_old_ones`): the pass keeps
    one its owner moved or wrote a note on, and one from a paycheck that has ended, and it
    leaves a cancelled one as it is.  A change of amount alone moves no row,
    because no row stores a worked-out figure (ruling#2667), so it needs no pass.

    The repeat is re-authored in place (``recurrence.reauthor_rule``), so the rule keeps
    its id and every row its lineage.  **It is a change of how often the payment repeats**
    (step#5216, ruling#5684): the new dates start in the current paycheck, at the place
    :meth:`~app.services.new_rhythm.NewRhythm.place_of_a_cards_payment` answers, and the
    rows from there on leave the old line
    (:func:`~app.services.new_rhythm.end_the_old_line`).  The new line takes in the one
    that answers each of its dates (:func:`~app.services.line_start.begin_the_line`), and
    the pass retires the rest or the door asks about them.  *ctx* may be the pass the door
    goes on to regenerate with: it memoizes a rule's resolution by what the rule says,
    never by its id (``balance_at._recurrence_memos.resolved_recurrence_of``), so a pass
    built before this write reads the rewritten repeat.

    Args:
        settings: The card's payment settings, its definition loaded.
        shape: The payment the owner chose, which :func:`switch_refusal`
            accepted.
        ctx: The read pass for the card's owner.

    Returns:
        The :class:`RepeatChange` when the repeat was rewritten, or ``None``
        when only the amount changed.
    """
    settings.mode_id = ref_cache.card_payment_mode_id(shape.mode)
    template = settings.template
    rule = template.recurrence_rule
    if recurrence_spec(rule).unit is shape.unit:
        return None
    spec = _repeat_from_this_paycheck(template.user_id, shape.unit, ctx)
    line = DefinitionLine.of(template, ctx, ctx.as_of)
    if line is not None:
        rhythm = NewRhythm(
            line=line, spec=spec, definition=template, phase_is_stated=False,
        )
        begins = rhythm.place_of_a_cards_payment()
        spec = replace(
            spec, starts_at_place=begins, kept_through=line.kept_through(
                begins,
                leaves=TakesOver(begins, rhythm.resolved.newest.starts_on).replaces_place,
            ),
        )
    deleted_on = dates_of_the_deleted(template, ctx)
    reauthor_rule(rule, spec, ctx.calendar())
    if line is None:
        return RepeatChange(
            after=recurrence_spec(rule), left=frozenset(), old=OldPayments(),
        )
    left = end_the_old_line(template, deleted_on)
    taken = begin_the_line(
        template, ctx, accounts=accounts_of(template), typed_place=None, left=left,
    )
    return RepeatChange(
        after=recurrence_spec(rule), left=left - taken,
        old=_settle_the_old_ones(template, taken - left, ctx.as_of),
    )


def _settle_the_old_ones(
    template: TransferTemplate, taken_back: frozenset[int], today: date,
) -> OldPayments:
    """Leave the card's payment no unpaid row but its present repeat's and those typed over.

    step#4601's Decisions: a payment with no amount typed on it asks for whatever the card
    owes, so an old one beside the present repeat's is a second payment for the same money
    (finding#4927, :mod:`app.services.old_card_payment`), and one the new repeat takes back
    is its own again (:func:`_plan_again`).

    Args:
        template: The card's payment, its repeat rewritten and its line begun
            (:func:`~app.services.line_start.begin_the_line`), so each row says which
            repeat it is of.
        taken_back: The ids of the rows the line took in that this switch did not take out
            of the one before: an earlier switch had.
        today: The owner's day.

    Returns:
        The :class:`OldPayments`.
    """
    planned_again = _plan_again(template, taken_back)
    removed, cancelled = _take_the_old_ones_off(template, today)
    return OldPayments(
        removed=removed, cancelled=cancelled, planned_again=planned_again,
    )


def _plan_again(
    template: TransferTemplate, taken_back: frozenset[int],
) -> tuple[date, ...]:
    """Set back to unpaid each cancelled payment the new repeat took back.

    An earlier switch cancels a payment to keep its note, and an undo cancels an old paid
    one, each because another schedule's asked for the money
    (:mod:`app.services.old_card_payment`).  That reason ends when its date is the
    schedule's again; left cancelled, it answers the date and nothing pays it.  **Whose
    cancel it was is not stored**, so one its owner cancelled before the earlier switch is
    planned again too, and the page names each (step#4601's Decision).

    Args:
        template: The card's payment.
        taken_back: See :func:`_settle_the_old_ones`.

    Returns:
        The day each is due, in order.  One with an amount typed on it is not among them,
        since only its owner cancels that; nor one its accounts' books hold
        (:func:`~app.services.planned_rows_books.revert_refusal`), a day on which no
        payment is planned.
    """
    days = []
    for row_id in taken_back:
        row = db.session.get(Transfer, row_id)
        if (
            not is_cancelled(row)
            or transfer_amount_rule(row) is not AmountRule.CARD_PAYMENT
            or revert_refusal(row) is not None
        ):
            continue
        transfer_service.update_transfer(
            row.id, template.user_id,
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        )
        days.append(row.due_date)
    return tuple(sorted(days))


def _take_the_old_ones_off(
    template: TransferTemplate, today: date,
) -> tuple[tuple[date, ...], tuple[date, ...]]:
    """Remove the card's old unpaid payments, or cancel one to keep its note.

    One from a paycheck that has ended goes too, which narrows **ruling#4960** for this
    payment alone: the card still owes the money, and its next payment asks for it.

    Args:
        template: The card's payment (:func:`_settle_the_old_ones`).
        today: The owner's day.

    Returns:
        The days of those removed worth naming, and of those cancelled, each in order.
    """
    old = [
        row for row in db.session.query(Transfer).filter(
            Transfer.transfer_template_id == template.id,
            Transfer.user_id == template.user_id,
            Transfer.is_deleted.is_(False),
            is_projected_clause(Transfer),
        )
        if is_an_old_payment(row)
    ]
    removed, cancelled = [], []
    for row in sorted(old, key=lambda row: (row.due_date, row.id)):
        if holds_a_note(row):
            cancelled.append(row.due_date)
            transfer_service.update_transfer(
                row.id, template.user_id,
                status_id=ref_cache.status_id(StatusEnum.CANCELLED),
            )
            continue
        if row.is_override or row.due_date < today:
            removed.append(row.due_date)
        transfer_service.delete_transfer(row.id, template.user_id)
    return tuple(removed), tuple(cancelled)
