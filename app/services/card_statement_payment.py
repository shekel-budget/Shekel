"""
Shekel Budget App -- a one-time payment toward a card's statement

Tasks plan#4119 and plan#4185 (rulings **plan#4116**, **plan#4117**,
**plan#4118**, **plan#4195**): the card's page warns of a statement the plan pays
below its minimum, or in part, by its due date, and offers what to pay by then:
the minimum, the statement balance, everything on the card, each at what pays
it in full by then, or an amount typed.  The owner picks one and the app picks
none ("The app shouldn't make decisions against the user", plan#4116).  This
plans the one picked: a one-time payment from the card payment's account into
the card, dated the statement's due date, in the paycheck holding it, which the
card's own payment then counts (rule **R-CC22**).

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
and what can be planned toward the one named
(:func:`app.services.balance_at.statement_choices`), and plans the figure the
pass reads now: what pays that amount in full by the due date, counting what the
card's own payment then drops by (ruling **plan#4195**).  **The page sends back
the figures it drew**, the shape rulings **R-CC81** and **R-CC127** gave a
withdrawal's captions: what the door does is compared with what the page said,
and refused where they differ, so a page drawn before another change, and a
second press of one form, plan nothing.  That holds for a press of any amount:
two payments dated one day count as one of their sum, so a press lowers each
figure offered by its own amount, to $0.00 at the least, and after it the page's
figures are out of date by construction.  **Two presses at once are one after
the other** on the owner's write lock, which every signed-in request's writing
transaction takes before it reads any of the owner's data
(:mod:`app.db_transaction`; plan step ``balance:X-bn``, rulings **R-CC106** and
**R-CC114**), so the second reads what the first planned.

**A statement due on a day whose balance is already stated takes no payment.**
A payment dated by the card's last true-up is inside that figure (ruling
**plan#2963**), so one planned for that day pays none of the statement: checking
would send it while the card went on owing what was stated, which its next
payment would then pay again.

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
from app.services.balance_at import (
    BalanceContext,
    statement_choices,
    statements_to_fall_due,
)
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

#: The refusal for a statement due on a day whose balance is already stated.
DUE_DATE_STATED = (
    "The balance you entered for {due} already counts any payment made that "
    "day, so a payment dated {due} cannot be planned. After you pay, enter "
    "the card's new balance."
)


@dataclass(frozen=True)
class StatementPaymentAsk:
    """What the card's page posted: the statement, the choice and its figures.

    Attributes:
        due_on: The due date the statement is listed under.
        choice: A :data:`CHOICES` token.
        typed: The amount typed, read only for the ``typed`` choice; ``None``
            when the box was left empty.
        shown: The figures the page drew for the statement's choices, by
            amount, one key per :class:`~app.enums.CardPaymentModeEnum` member
            (:attr:`~app.services.balance_at.StatementChoices.figures`).
    """

    due_on: date
    choice: str
    typed: "Decimal | None"
    shown: "dict[CardPaymentModeEnum, Decimal]"

    @property
    def due_in_words(self) -> str:
        """The due date as every sentence here names it."""
        return self.due_on.strftime(DAY_IN_WORDS)


def amount_to_plan(
    card: Account, ctx: BalanceContext, ask: StatementPaymentAsk,
) -> Decimal:
    """Return what the owner's choice plans toward the statement, or refuse.

    Asked before any write, in the order a stale or forged page can differ
    from the plan: the card, the statement, its shortfall, whether a payment
    can be planned toward it at all, the figures the page drew, then the
    choice.

    Args:
        card: The card, owner-checked and revolving.
        ctx: The door's read pass, which every figure is read from.
        ask: What the page posted.

    Returns:
        The amount, above $0.00: the chosen figure as the pass reads it, or
        the amount typed.

    Raises:
        ValidationError: With the sentence the owner reads, for an archived
            card, a due date not listed, a statement now paid in full, a due
            date whose balance is already stated, figures that changed since
            the page drew them, a worked-out choice with nothing left to pay,
            or a typed amount missing or not above $0.00.
    """
    due = ask.due_in_words
    if not card.is_active:
        raise ValidationError(ARCHIVED_CARD.format(card=card.name))
    statement = next(
        (
            each for each in statements_to_fall_due(card, ctx)
            if each.due_on == ask.due_on
        ),
        None,
    )
    if statement is None:
        raise ValidationError(NO_SUCH_STATEMENT.format(card=card.name, due=due))
    if statement.shortfall is None:
        raise ValidationError(PAID_IN_FULL_NOW.format(due=due))
    choices = statement_choices(card, ctx, statement)
    if choices.due_date_stated:
        raise ValidationError(DUE_DATE_STATED.format(due=due))
    figures = choices.figures
    if figures != ask.shown:
        raise ValidationError(FIGURES_MOVED.format(due=due))
    mode = CHOICES[ask.choice]
    if mode is None:
        if ask.typed is None or ask.typed <= ZERO:
            raise ValidationError(TYPE_AN_AMOUNT.format(due=due))
        return ask.typed
    figure = figures[mode]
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
        settings: The card's payment settings; its definition names the
            account the payment comes out of and the card.
        due_on: The statement's due date, one the pass lists, so inside the
            saved schedule.
        amount: What :func:`amount_to_plan` settled.
        ctx: The door's read pass for the card's owner.

    Returns:
        The flushed :class:`~app.models.transfer.Transfer`.

    Raises:
        ValidationError: From ``transfer_service`` when the row cannot be made
            (:func:`~app.services.one_time_transfer.place_one_time_transfer`).
            An archived account the payment comes out of is not refused;
            ruling plan#4561 has every door refuse one, by step plan#4559.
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
