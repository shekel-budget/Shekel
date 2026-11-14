"""
Shekel Budget App -- a one-time payment toward a card's statement

Task plan#4119 (rulings **plan#4116**, **plan#4117**, **plan#4118**): the card's
page warns of a statement the plan pays below its minimum, or in part, by its
due date, and offers what to pay by then: the minimum, the statement balance,
everything on the card, each the figure still to pay, or an amount typed.  The
owner picks one and the app picks none ("The app shouldn't make decisions
against the user", plan#4116).  This plans the one picked: a one-time payment
from the card payment's account into the card, dated the statement's due date,
in the paycheck holding it, which the card's next worked-out payment then
subtracts (rule **R-CC22**).

**A one-time definition, never a bare row** (ruling **R-BAL20**: every plan item
has exactly one definition; the card design,
``docs/design/credit_card_from_scratch.md`` 3.5: "a placed one-off into the card
is a second, rule-less definition ... and an extra payment").  It is the
transfer form's one-time shape, its row placed by the one act both doors take
(:func:`app.services.one_time_transfer.place_one_time_transfer`), and it is
dated the due date, never plan#2965's day: the due date is what the payment is
for.

**Its name says what it is for**: ``Pay <card> by <due date>``.  A definition's
name is unique to its owner (``uq_transfer_templates_user_name``), so a second
payment toward the same statement, the minimum and then the rest, is named
``Pay <card> by <due date> (2)``; each press plans one payment.

**The figures are the pass's, never the form's.**  The door re-reads the card's
statements still to fall due (:func:`app.services.balance_at.statements_to_fall_due`)
and plans the figure the pass reads now.  **The page sends back the figures it
drew**, the shape rulings **R-CC81** and **R-CC127** gave a withdrawal's
captions: what the door does is compared with what the page said, and refused
where they differ, so a page drawn before another change, and a second press of
one form, plan nothing.  A press lowers what is still to pay of the statement
by its own amount, so after it the page's figures are out of date by
construction.  Two presses at once are serialised on the card's payment row
(:func:`lock_card_payment`), so the second reads what the first planned.

Boundary discipline (``CLAUDE.md``): no Flask import; the caller owns the
transaction.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import CardPaymentModeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.card_payment_settings import CardPaymentSettings
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.balance_at import BalanceContext, StatementToFallDue
from app.services.one_time_transfer import place_one_time_transfer
from app.utils.money import ZERO

#: How a payment toward a statement names the day it is due, in its name and
#: in every sentence here.
DAY_IN_WORDS = "%b %-d, %Y"

#: A payment toward a statement's name: the card's and the due date's, in plain
#: words (plan#2933's rule for the card's own payment).
STATEMENT_PAYMENT_NAME = "Pay {card} by {due}"

#: The name of a second, third ... payment toward one statement.
_ANOTHER_PAYMENT_NAME = "{name} ({count})"

#: What the card's page posts for each choice: one of the three amounts the
#: card works out, by its figure still to pay, or ``None`` for an amount typed.
#: In the order ruling plan#4117 names them.
CHOICES: "dict[str, CardPaymentModeEnum | None]" = {
    "minimum": CardPaymentModeEnum.MINIMUM_PAYMENT,
    "statement": CardPaymentModeEnum.STATEMENT_BALANCE,
    "everything": CardPaymentModeEnum.CARD_BALANCE,
    "typed": None,
}

#: Each worked-out amount's :data:`CHOICES` token, the one inverse of it.
CHOICE_TOKENS: "dict[CardPaymentModeEnum, str]" = {
    mode: token for token, mode in CHOICES.items() if mode is not None
}

#: Each worked-out choice in plain words, as the page labels it.
CHOICE_LABELS: "dict[CardPaymentModeEnum, str]" = {
    CardPaymentModeEnum.MINIMUM_PAYMENT: "The minimum",
    CardPaymentModeEnum.STATEMENT_BALANCE: "The statement balance",
    CardPaymentModeEnum.CARD_BALANCE: "Everything on the card",
}

#: The refusal for an archived card, whose payment is archived with it.
ARCHIVED_CARD = (
    "'{card}' is archived, and its payment with it. Restore the card to plan "
    "a payment to it."
)

#: The refusal for a due date the card no longer lists.
NO_SUCH_STATEMENT = (
    "'{card}' has no statement still to fall due on {due}, so nothing was "
    "planned. Look at the card's page again."
)

#: The refusal for a statement the plan now pays in full: the page was stale.
PAID_IN_FULL_NOW = (
    "The statement due {due} is paid in full by its due date now, so nothing "
    "was planned. Look at the card's page again."
)

#: The refusal for figures that moved since the page drew them.
FIGURES_MOVED = (
    "What is left to pay of the statement due {due} has changed since the page "
    "showed it, so nothing was planned. Look at the figures again and choose."
)

#: The refusal for a worked-out choice with nothing left to pay.
NOTHING_LEFT_OF_IT = (
    "{choice} of the statement due {due} is already paid, so it is not one of "
    "the choices."
)

#: The refusal for a typed amount that is missing or not above $0.00.
TYPE_AN_AMOUNT = "Type an amount above $0.00 to pay by {due}."


@dataclass(frozen=True)
class StatementPaymentAsk:
    """What the card's page posted: the statement, the choice and its figures.

    Attributes:
        due_on: The due date the statement is listed under.
        choice: A :data:`CHOICES` token.
        typed: The amount typed, read only for the ``typed`` choice; ``None``
            when the box was left empty.
        shown: What the page showed still to pay of the statement, by amount,
            one key per :class:`~app.enums.CardPaymentModeEnum` member.
    """

    due_on: date
    choice: str
    typed: "Decimal | None"
    shown: "dict[CardPaymentModeEnum, Decimal]"

    @property
    def due_in_words(self) -> str:
        """The due date as every sentence here names it."""
        return self.due_on.strftime(DAY_IN_WORDS)


def lock_card_payment(card_id: int) -> "CardPaymentSettings | None":
    """Return the card's payment settings, locked until the transaction ends.

    Taken before the door reads the card's statements, so two presses at once
    are one after the other: the second waits for the first's commit, then
    reads the payment it planned (the module docstring).  Refreshed from the
    row, so nothing the session read before the lock answers for it.

    Args:
        card_id: ``budget.accounts.id`` of the card, owner-checked by the
            caller.

    Returns:
        The :class:`CardPaymentSettings` row, or ``None`` for a card with no
        payment, which no door makes (task plan#2933).
    """
    return (
        db.session.query(CardPaymentSettings)
        .filter_by(card_account_id=card_id)
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )


def amount_to_plan(
    card: Account,
    statements: "list[StatementToFallDue]",
    ask: StatementPaymentAsk,
) -> Decimal:
    """Return what the owner's choice plans toward the statement, or refuse.

    Asked before any write, in the order a stale or forged page can differ
    from the plan: the card, the statement, its shortfall, the figures the page
    drew, then the choice.

    Args:
        card: The card, owner-checked and revolving.
        statements: Its statements still to fall due, read by the door's pass
            after :func:`lock_card_payment`.
        ask: What the page posted.

    Returns:
        The amount, above $0.00: the chosen figure still to pay as the pass
        reads it, or the amount typed.

    Raises:
        ValidationError: With the sentence the owner reads, for an archived
            card, a due date not listed, a statement now paid in full, figures
            that changed since the page drew them, a worked-out choice with
            nothing left to pay, or a typed amount missing or not above $0.00.
    """
    due = ask.due_in_words
    if not card.is_active:
        raise ValidationError(ARCHIVED_CARD.format(card=card.name))
    statement = next(
        (each for each in statements if each.due_on == ask.due_on), None,
    )
    if statement is None:
        raise ValidationError(NO_SUCH_STATEMENT.format(card=card.name, due=due))
    if statement.shortfall is None:
        raise ValidationError(PAID_IN_FULL_NOW.format(due=due))
    if statement.still_to_pay != ask.shown:
        raise ValidationError(FIGURES_MOVED.format(due=due))
    mode = CHOICES[ask.choice]
    if mode is None:
        if ask.typed is None or ask.typed <= ZERO:
            raise ValidationError(TYPE_AN_AMOUNT.format(due=due))
        return ask.typed
    figure = statement.still_to_pay[mode]
    if figure <= ZERO:
        raise ValidationError(
            NOTHING_LEFT_OF_IT.format(choice=CHOICE_LABELS[mode], due=due),
        )
    return figure


def plan_statement_payment(
    settings: CardPaymentSettings,
    due_on: date,
    amount: Decimal,
    ctx: BalanceContext,
) -> Transfer:
    """Plan *amount* from the card payment's account into the card, due *due_on*.

    A one-time definition (the module docstring), priced at *amount* from the
    pass's day, and its one row dated *due_on* in the paycheck holding it.

    Args:
        settings: The card's payment settings, from :func:`lock_card_payment`;
            its definition names the account the payment comes out of and the
            card.
        due_on: The statement's due date, one the pass lists, so inside the
            saved schedule.
        amount: What :func:`amount_to_plan` settled.
        ctx: The door's read pass for the card's owner.

    Returns:
        The flushed :class:`~app.models.transfer.Transfer`.

    Raises:
        ValidationError: From ``transfer_service`` when the row cannot be made,
            as for an archived account the payment comes out of.
        RuntimeError: *due_on* falls in no saved paycheck, which no listed
            statement's due date can.
    """
    period = ctx.calendar().period_containing(due_on)
    if period is None:
        raise RuntimeError(
            f"Due date {due_on} is in none of user {ctx.user_id}'s saved "
            "paychecks, but a statement is listed only to the saved horizon."
        )
    payment = settings.template
    template = TransferTemplate(
        user_id=payment.user_id,
        from_account_id=payment.from_account_id,
        to_account_id=payment.to_account_id,
        name=_free_name(
            payment.user_id,
            STATEMENT_PAYMENT_NAME.format(
                card=payment.to_account.name, due=due_on.strftime(DAY_IN_WORDS),
            ),
        ),
    )
    db.session.add(template)
    template_amount_service.set_amount(template, amount, effective_on=ctx.as_of)
    db.session.flush()
    return place_one_time_transfer(template, period.period_id, ctx.scenario_id, due_on)


def _free_name(user_id: int, name: str) -> str:
    """Return *name*, or the first ``name (n)`` no transfer of the owner's has.

    Args:
        user_id: The owner, whose definition names are unique.
        name: The payment's name.

    Returns:
        A name no definition of the owner's holds.
    """
    taken = {
        held for (held,) in db.session.query(TransferTemplate.name).filter(
            TransferTemplate.user_id == user_id,
            TransferTemplate.name.startswith(name, autoescape=True),
        )
    }
    candidate, count = name, 1
    while candidate in taken:
        count += 1
        candidate = _ANOTHER_PAYMENT_NAME.format(name=name, count=count)
    return candidate
