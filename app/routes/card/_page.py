"""
Shekel Budget App -- Card route package: what the card's page shows of it.

The context of the four cards a card's own page shows below its band
(``card.dashboard``, step#1035; developer ruling **R-CC25** put the first of them
on the cash detail page until then).  Three are each a summary whose button opens
its form (ruling#5674): the Card terms card with the APR (plan steps
credit_card:CC-2 and CC-3), the Payment card (task#2679) and the Cash back card
(step#1038, task#5576); the fourth, Interest (task#6726), has no form.  The page's
route composes it (:func:`card_page_context`), and the partials render it:
``accounts/_card_terms.html``, ``accounts/_card_payment.html``,
``accounts/_card_rewards.html`` and ``accounts/_card_interest.html``.

**And the warnings above the band** (task#4119): each statement the plan
pays below its minimum by its due date, and the nearest it pays in part, with
what it offers to pay (:func:`statements_due_context`; task#4185,
ruling#4195: what pays each amount in full; task#4189: which are drawn),
drawn by ``accounts/_card_statements_due.html`` on the page and by the
fragment that redraws it (``card.statements_due``).

It moved here from ``routes/accounts/detail.py`` with the payment's half,
because both halves are the card's and that module was at the 1,000-line
ceiling.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.enums import CardPaymentModeEnum
from app.models.account import Account
from app.models.credit_card_params import CreditCardParams
from app.routes.card._terms_form import TermsForm, form_on_the_page
from app.services import card_apr, card_payoff, card_statement_payment
from app.services.card_cash_back import short_in_words
from app.services.card_cash_back_reading import cash_back_check
from app.services.balance_at import (
    BalanceContext,
    StatementChoices,
    StatementShortfall,
    StatementToFallDue,
    card_rewards,
    statement_choices,
    statements_to_fall_due,
)
from app.services.card_interest_section import interest_section
from app.services.card_statement import next_statement, terms_in_effect
from app.utils.dates import display_today

#: The hidden field each figure the warning drew for a choice is posted back
#: in, by amount (``StatementPaymentSchema``'s ``shown_*`` fields), ``0.00``
#: for an amount it did not offer, so the door can compare what the page said
#: with what its pass reads (:attr:`StatementChoices.figures`).
SHOWN_FIELDS: dict[CardPaymentModeEnum, str] = {
    mode: f"shown_{token}"
    for mode, token in card_statement_payment.CHOICE_TOKENS.items()
}


@dataclass(frozen=True)
class PaymentOnPage:
    """The card's payment, as its Payment card shows it.

    Attributes:
        name: The payment's name, as the Recurring page lists it.
        payer: The name of the account it comes out of.
        choice: The :data:`~app.services.card_payoff.PAYMENT_CHOICES` token
            of the payment it is, which the form starts from; ``None`` for a
            repeat the card's page did not set (no door makes one).
    """

    name: str
    payer: str
    choice: str | None


@dataclass(frozen=True)
class StatementChoice:
    """One amount a short statement offers to pay, as its radio is drawn.

    Attributes:
        token: The :data:`~app.services.card_statement_payment.CHOICES` token
            the radio posts.
        label: Its words.
        figure: What a payment dated the due date must be for it to be paid
            in full by then (ruling#4195).
        above_what_is_left: How much :attr:`figure` is above what is left of
            the amount, the card's own payment then paying less
            (task#4189); ``None`` where it is what is left.
    """

    token: str
    label: str
    figure: Decimal
    above_what_is_left: Decimal | None


@dataclass(frozen=True)
class StatementWarning:
    """A statement the plan pays short by its due date, as its warning is drawn.

    Attributes:
        statement: The statement, its figures the seam's.
        below_the_minimum: Whether some of its minimum is still to pay (the
            warning), else it is paid in part (the softer note).
        stated_note: Where its due date's balance is already stated
            (:attr:`StatementChoices.due_date_stated`), so no payment can be
            planned toward it, the sentence drawn in place of the form: the
            door's own refusal
            (:data:`~app.services.card_statement_payment.DUE_DATE_STATED`), so
            the two say one thing.  ``None`` otherwise.
        choices: The amounts it offers, in ruling#4117's order, each with
            something left to pay; the amount typed is always offered besides.
        shown: The hidden fields the form posts back, each choice's figure
            under its :data:`SHOWN_FIELDS` name.
        enough_for_the_minimum: What meets the minimum where less of the
            statement is owed now than is left of it
            (:attr:`StatementChoices.enough_for_the_minimum`), else ``None``.
        later_in_part: The due dates of the later statements paid in part
            that are folded into this one's note, it being the nearest
            (:func:`_drawn`); empty for every other warning.
    """

    statement: StatementToFallDue
    below_the_minimum: bool
    stated_note: str | None
    choices: tuple[StatementChoice, ...]
    shown: tuple[tuple[str, Decimal], ...]
    enough_for_the_minimum: Decimal | None
    later_in_part: tuple[date, ...]


def _warning(
    statement: StatementToFallDue,
    choices: StatementChoices,
    later_in_part: tuple[date, ...],
) -> StatementWarning:
    """Return *statement*'s warning, which must be short.

    Args:
        statement: A statement whose ``shortfall`` is not ``None``.
        choices: What can be planned toward it, from the same pass.
        later_in_part: The later statements paid in part folded into it.

    Returns:
        The :class:`StatementWarning`.
    """
    figures = choices.figures
    return StatementWarning(
        statement=statement,
        below_the_minimum=(
            statement.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        ),
        stated_note=(
            card_statement_payment.DUE_DATE_STATED.format(
                due=statement.due_on.strftime(card_statement_payment.DAY_IN_WORDS),
            )
            if choices.due_date_stated else None
        ),
        choices=tuple(
            StatementChoice(
                token=card_statement_payment.CHOICE_TOKENS[mode],
                label=card_statement_payment.CHOICE_LABELS[mode],
                figure=figure,
                above_what_is_left=choices.above_what_is_left.get(mode),
            )
            for mode, figure in choices.offered
        ),
        shown=tuple(
            (field, figures[mode]) for mode, field in SHOWN_FIELDS.items()
        ),
        enough_for_the_minimum=choices.enough_for_the_minimum,
        later_in_part=later_in_part,
    )


def _drawn(
    short: list[StatementToFallDue],
) -> list[tuple[StatementToFallDue, tuple[date, ...]]]:
    """Return the short statements drawn, each with the later ones folded into it.

    task#4189.  **Every statement below its minimum is drawn**: each is a
    missed minimum, a late fee, so none is folded away.  **Of those paid in
    part only the nearest is**, the later ones named in its note by their due
    dates.  A scheduled minimum pays every statement to the saved horizon in
    part (about 24 over two years), and each note would say the one thing,
    that the card charges interest on the rest; and each later statement holds
    what the nearer ones leave unpaid, so its figures move with what is
    planned toward them, and a form drawn for it would offer what a choice
    above it changes.  Once the nearest is paid in full, the next is nearest.

    **A statement is its close, not its due date**: under a change of terms
    that cuts a cycle one statement is listed under two due dates (the seam's
    :class:`~app.services.balance_at.StatementToFallDue`), so a later listing
    of the nearest is no other statement, and a later one listed twice is
    named once, by the first due date it is listed under.

    Args:
        short: The statements paid short, nearest due date first.

    Returns:
        ``(statement, the later due dates folded into it)`` for each drawn,
        nearest first.
    """
    drawn: list[StatementToFallDue] = []
    nearest_in_part: StatementToFallDue | None = None
    folded: dict[date, date] = {}
    for statement in short:
        if statement.shortfall is StatementShortfall.PAID_IN_PART:
            if nearest_in_part is not None:
                if statement.closes != nearest_in_part.closes:
                    folded.setdefault(statement.closes, statement.due_on)
                continue
            nearest_in_part = statement
        drawn.append(statement)
    return [
        (
            statement,
            tuple(sorted(folded.values())) if statement is nearest_in_part else (),
        )
        for statement in drawn
    ]


def statements_due_context(account: Account, ctx: BalanceContext) -> dict:
    """The warnings' context: each statement short by its due date, and the door.

    ruling#4116 and ruling#4118: a statement whose minimum is not all paid
    by its due date is warned of, and one paid in part is noted more softly; a
    statement paid in full is not drawn, and of those paid in part only the
    nearest, the rest named in its note (:func:`_drawn`).  Nearest due date
    first, as the seam lists them, each named by the due date it is listed
    under, with what can be planned toward it (ruling#4195): one whose due
    date's balance is already stated draws a sentence in place of the form.

    Args:
        account: A card (an account of another kind lists no statement).
        ctx: The page's read pass.

    Returns:
        ``card_statements_due``, the :class:`StatementWarning` list, and
        ``card_plan_from``: the name of the account a planned payment comes
        out of, the card payment's, which the form says; ``None`` when no form
        is drawn, for an archived card or one with no payment, the two the
        door refuses.
    """
    warnings = [
        _warning(statement, statement_choices(account, ctx, statement), later)
        for statement, later in _drawn([
            statement for statement in statements_to_fall_due(account, ctx)
            if statement.shortfall is not None
        ])
    ]
    settings = card_payoff.card_payment_on(account.id) if warnings else None
    plan_from = (
        settings.template.from_account.name
        if settings is not None and account.is_active else None
    )
    return {"card_statements_due": warnings, "card_plan_from": plan_from}


def _payment_on_page(account: Account) -> PaymentOnPage | None:
    """Return *account*'s payment for its Payment card, or ``None``.

    Args:
        account: A card.

    Returns:
        The :class:`PaymentOnPage`, or ``None`` for a card with no payment,
        which no door makes (task#2933) and whose card says so.
    """
    settings = card_payoff.card_payment_on(account.id)
    if settings is None:
        return None
    template = settings.template
    return PaymentOnPage(
        name=template.name,
        payer=template.from_account.name,
        choice=card_payoff.current_choice(settings),
    )


def cash_back_context(account: Account, ctx: BalanceContext) -> dict:
    """The Cash back card's figures: what the card holds, and the check of it.

    One builder for the page and for the fragment that redraws them
    (``card.cash_back``), so a redraw cannot disagree with the page.  The cash
    back is the seam's (:func:`~app.services.balance_at.card_rewards`), and the
    check is the newest reading beside the walk's figure for its day
    (:func:`~app.services.card_cash_back_reading.cash_back_check`, task#5578).

    Args:
        account: A card with terms.
        ctx: The request's read pass.

    Returns:
        ``card_rewards`` (:class:`~app.services.balance_at.CardRewards`),
        ``card_cash_back_short`` (the sentence saying which redemption the cash
        back does not cover, ``None`` while it covers them all; task#6168) and
        ``card_cash_back_check``
        (:class:`~app.services.card_cash_back_reading.CashBackCheck`, ``None``
        before the card's first reading).
    """
    rewards = card_rewards(account, ctx)
    return {
        "card_rewards": rewards,
        "card_cash_back_short": short_in_words(account, rewards),
        "card_cash_back_check": cash_back_check(account, rewards),
    }


def interest_context(account: Account, ctx: BalanceContext) -> dict:
    """The Interest section's one key (task#6726, ruling#6786).

    One builder for the page and for the fragment that redraws the section
    (``card.interest``), so a redraw cannot disagree with the page.

    Args:
        account: A card with terms.
        ctx: The request's read pass.

    Returns:
        ``card_interest``, the
        :class:`~app.services.card_interest_section.InterestSection`.
    """
    return {"card_interest": interest_section(account, ctx)}


def card_page_context(
    account: Account,
    ctx: BalanceContext,
    versions: list[CreditCardParams],
    sent_back: TermsForm | None = None,
) -> dict:
    """The card's cards' context: the terms and the APR, the payment, the cash back, the interest.

    Two states under one key shape.  A dormant card carries its ``None`` terms
    and its payment: the terms partial renders the terms form blank and no APR
    section, so the APR series is not read -- whatever rows the account holds
    are unread while it is dormant, and the doors are gated the same way (plan
    step credit_card:CC-3, developer ruling **R-CC28**); and the payment
    partial offers payoff rows alone, a scheduled payment's dates being the
    terms'.  It derives no cash back either, which the terms partial says, so
    the Cash back card is not drawn, and closes no statement, so nor is the
    Interest one.  A configured card carries the terms and APR in force on the
    pass's own day (``ctx.as_of``), both dated series newest first (step#2331,
    **ruling#2333**), its payment, its cash back (:func:`cash_back_context`)
    and its interest (:func:`interest_context`).  The APR in effect is its row
    (:class:`~app.services.card_apr.CardApr`), so the summary states the day
    it took effect beside the rate.

    A card with no terms is the opposite disposition to the interest-bearing
    account's params, and deliberately so (plan step credit_card:CC-2, design
    3.4): an interest-bearing account's params row is written by every door
    that makes it interest-bearing, so a missing one is corrupt data and the
    page refuses; a card's terms are written by the OWNER alone (the terms
    door), so none is the ordinary state of a card not yet configured.

    Args:
        account: The card being rendered.
        ctx: The page's read pass.
        versions: The card's terms versions, which the page's request reads
            once (:func:`app.services.card_terms.load_card_term_versions`);
            empty for a dormant card.
        sent_back: The terms form to draw where its save was refused
            (:func:`~app.routes.card._terms_form.form_sent_back`), or
            ``None`` for the one the page opens with.

    Returns:
        ``card_terms``, ``card_term_versions``, ``card_aprs``,
        ``card_apr_today`` and ``card_payment``; ``terms_form``, the
        :class:`~app.routes.card._terms_form.TermsForm` drawn; and
        ``card_next_statement``, when the open statement closes and falls due
        (:func:`~app.services.card_statement.next_statement`), ``None``
        for a dormant card;
        :func:`statements_due_context`'s two keys: no warning for a dormant
        card, which has no statements; and, for a card with terms,
        :func:`cash_back_context`'s three and its Redeem form's two:
        ``card_redeem_today`` (the owner's today) and ``card_redeem_form_key``
        (a one-time key, new each time the page is drawn), and
        :func:`interest_context`'s one.
    """
    payment = _payment_on_page(account)
    terms_form = sent_back or form_on_the_page(versions, ctx.as_of)
    if not versions:
        return {"card_terms": None, "card_term_versions": [],
                "terms_form": terms_form, "card_next_statement": None,
                "card_aprs": [], "card_apr_today": None,
                "card_payment": payment,
                "card_statements_due": [], "card_plan_from": None}
    aprs = card_apr.load_card_aprs(account.id)
    return {
        "card_terms": terms_in_effect(versions, ctx.as_of),
        "card_term_versions": versions[::-1],
        "terms_form": terms_form,
        "card_next_statement": next_statement(versions, ctx.as_of),
        "card_aprs": aprs,
        "card_apr_today": card_apr.apr_in_effect(aprs, ctx.as_of),
        "card_payment": payment,
        # The Redeem form's day: the clock its door refuses a later one on.
        "card_redeem_today": display_today(),
        # Its one-time key, by which the door knows this form sent again.
        "card_redeem_form_key": uuid4(),
        **cash_back_context(account, ctx),
        **interest_context(account, ctx),
        **statements_due_context(account, ctx),
    }
