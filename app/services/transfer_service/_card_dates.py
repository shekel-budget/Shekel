"""
Shekel Budget App -- Transfer Service: THE DATE A CARD KEEPS A PAYMENT ON

A payment into a card marked from the account that pays it -- ticked on that
account's reconcile panel, matched to its bank line, or pressed Paid -- says
when the money left THAT account, and nothing of when the card took it.  The
card dates the payment by the payment's own date (ruling#4823), so a card's side
with no day of its own keeps that date (**ruling#4906**, developer 2026-12-19),
and only a day a person types moves it.

**What it cost while the card's side copied the other side's day**
(task#4811; measured): $800 on the card Jan 3, $200 sent to it Jan 5, the card
trued up to $600 on Jan 6, the website already holding the $200.  Pressed Paid
on Jan 8, matched to checking's Jan 7 bank line, or ticked on checking's Jan 20
statement, the $200 was recorded after the true-up that held it, so the card
read $400 owed and its Jan 27 payment asked $400.

**Which balance a payment came after is stored, and read from then on**
(task#5093; :attr:`~app.models.transfer.Transfer.after_balance_id`).  Two days
cannot say it: a balance closes its own day, so $800 owed and typed Jan 17, and the
Jan 16 payoff marked paid that same day, read as already in the $800, and Jan 30
asked for the $800 a second time.  The plan knows the answer until the payment is
marked, so :func:`balance_it_came_after` writes it down in that act: the card's last
balance by the day the money left, where the plan had the payment outside it and its
dates alone would put it inside.  That is a payment he sends at the figure the card
worked out from the balance (ruling#4906's exception: "A payoff row you didn't type
over, when you trued up after its date: it still comes off the card on the day you
mark it"; one on the card's due dates that he moved is sent as a payoff is,
:func:`taken_on_its_due_date`), and any payment dated after the balance and sent early,
on its day.  **The plan answers only where nobody was asked.**  A payment planned by the
end of the paycheck after the balance's could be either (step#6682), so the person marking
it paid is asked and the key keeps the answer (ruling#5127, ruling#6698,
:mod:`._balance_question`); where nobody is asked, as for a bank line whose day has
answered, its dates and the plan place it.  *Until task#5093 the exception was decided
again at every save, from who had written the figure*, so correcting the amount put the
payment back in.  **The card's own line**, matched to a payment already paid, replaces the
day that said which balances it came after, so the last of them is written down in that act
too (step#6768).

This leaf READS those facts; the rule over the days is :mod:`._side_days`', which
stays pure.  Flask-isolated like the rest of the package, and it writes nothing.
"""

from dataclasses import dataclass
from datetime import date
from itertools import takewhile

from app.enums import SettledDayBasisEnum
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import money_writer
from app.services.balance_at import card_books_open_on, tick_day_on_a_card
from app.services.card_today import date_left_by_a_move
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    cash_anchor_facts,
    statement_coverage,
    transfer_amount_rule,
)
from app.services.money_moved import payment_of
from app.services.pay_calendar import calendar_for
from app.services.recurrence import cadence_at, follows_card_due_dates
from app.services.status_seam import Settlement
from app.services.transfer_legs import TransferLeg, transfer_sides
from app.services.transfer_service._side_days import (
    NO_DAYS,
    CardDate,
    PairCardDates,
    PairDays,
)
from app.utils.balance_predicates import settled_status_ids


def pair_card_dates(
    legs: "tuple[TransferLeg, TransferLeg]", after: CashAnchorFact | None,
) -> PairCardDates:
    """Return the date each side's card keeps this payment on, where the side is a card.

    Args:
        legs: The transfer's ``(expense, income)`` legs.
        after: The last balance of the to-side's card the payment is not in, or
            ``None``.  A card takes payments and sends none, so the from-side has
            no such balance.

    Returns:
        Each side's :class:`~._side_days.CardDate`, ``None`` for a side on any
        other account.
    """
    expense, income = legs
    # Off the RELATIONSHIPS: an endpoint move earlier in this act has assigned
    # them, and the columns read the old accounts until a flush.
    transfer = expense.transfer
    return PairCardDates(
        expense=_card_date(expense, transfer.from_account, None),
        income=_card_date(income, transfer.to_account, after),
    )


def _card_date(
    leg: TransferLeg, account: Account, after: CashAnchorFact | None,
) -> CardDate | None:
    """Return the date *account* keeps *leg*'s money on, or ``None`` off a card.

    Its own date is ``None`` for a payment with no date, and for one dated by the
    card's books' opening, on which no money can be recorded
    (``cash_ledger._books``): the side then takes the other side's day, as on every
    other account.  That moves the day and no figure: until it is marked paid a
    payment is inside no balance of the card's, its opening among them (step#6528), so
    it comes off the card once either way.  The day itself is the one the card's
    own reconcile panel records (``balance_at.tick_day_on_a_card``).
    """
    opened_on = card_books_open_on(account)
    if opened_on is None:
        return None
    own = tick_day_on_a_card(leg, opened_on=opened_on)
    if after is None:
        return CardDate(own=own, after=None)
    return CardDate(
        own=own, after=after.observed_on.civil, held_on=_held_since(account, after, own),
    )


def _held_since(
    card: Account, after: CashAnchorFact, own: date | None,
) -> date | None:
    """Return the day of the first balance typed since *after* that holds a payment.

    Asked of the card's one clearing rule
    (:meth:`~app.services.cash_ledger.StatementCoverage.planned_anchor_holding`),
    the one the card's balances read for the payment once it is marked.

    Args:
        card: The card.
        after: The last balance the payment is not in.
        own: The payment's own date, or ``None``, which no balance holds it by.

    Returns:
        That balance's day, or ``None`` where none holds it.
    """
    if own is None:
        return None
    balances = statement_coverage(cash_anchor_facts(card.id))
    holder = balances.planned_anchor_holding(own, after.anchor_id)
    return None if holder is None else balances.day_of(holder).civil


def dated_from(transfer: Transfer) -> date:
    """Return the day *transfer* is planned for: its due date, else its paycheck's first.

    Args:
        transfer: The transfer.

    Returns:
        The day.
    """
    return planned_day(transfer.due_date, transfer.payday)


def planned_day(due: date | None, payday: date) -> date:
    """Return the day a transfer due on *due* is planned for in a paycheck opening *payday*.

    Asked of a transfer as it is stored (:func:`dated_from`), and of one as a save will
    leave it (``._update``), whose dates are not written yet.

    Args:
        due: The day it is due, or ``None`` for one naming no definition and no day.
        payday: The first day of its paycheck.

    Returns:
        The day.
    """
    return payday if due is None else due


def named_balance(transfer: Transfer) -> CashAnchorFact | None:
    """Return the balance *transfer* says its payment came after, or ``None``.

    Args:
        transfer: The transfer.

    Returns:
        The card's assertion its ``after_balance_id`` names.
    """
    if transfer.after_balance_id is None:
        return None
    return next(
        fact for fact in cash_anchor_facts(transfer.to_account_id)
        if fact.anchor_id == transfer.after_balance_id
    )


def say_it_is_not_in(transfer: Transfer, balance_id: int | None) -> None:
    """Write the last balance of its card *transfer*'s payment was not in.

    Of a payment not made yet it is said of a plan, and written here.  Of one made it is
    said of the money, and the writer writes it, forgetting that one of those balances was
    ever found to have it (step#6235's Decision).

    Args:
        transfer: The payment, in the status it is in before this act.
        balance_id: The balance, or ``None`` where its days alone place it.
    """
    made = None
    if transfer.status_id in settled_status_ids():
        # A close at ``$0.00`` made none either.
        made = transfer_sides(transfer)[1].record
    if made is None:
        transfer.after_balance_id = balance_id
    else:
        money_writer.not_in_balance(made.id, balance_id)


@dataclass(frozen=True)
class DatedPayment:
    """An act that leaves a transfer settled, as :func:`balance_it_came_after` reads it.

    Attributes:
        transfer: The transfer, at its status before the act.
        settlement: What the act records, or ``None`` when it records no figure.
        before: Each side's day as its record holds it before the act.
        by_date: Each side's day by the payment's dates alone.
        said_on_card: Whether a person said in the act that its balance holds the
            payment: by a day he typed for the card, by a tick on the card's own list,
            or by answering Yes beside the card's bank line.
    """

    transfer: Transfer
    settlement: Settlement | None
    before: PairDays
    by_date: PairDays
    said_on_card: bool

    @property
    def first_dated(self) -> bool:
        """Return whether the act marks the payment paid, for the first time or again."""
        return self.before == NO_DAYS

    @property
    def by_its_line(self) -> bool:
        """Return whether the act matches the card's own bank line."""
        return self.by_date.income.made_on is not None

    @property
    def replaces_a_day(self) -> bool:
        """Return whether the card's line takes the place of a day the books had.

        ``False`` over a day an undone match left behind, which was that line's and says
        nothing of the payment.
        """
        return (
            self.by_its_line and not self.first_dated
            and self.before.income.basis is not SettledDayBasisEnum.OBSERVED
        )

    def came_after(self, balance: CashAnchorFact) -> bool:
        """Return whether the plan says the payment, now marked paid, is not in *balance*.

        Only of one typed by the day the money had left, and only where the payment's day
        alone would put it inside.  **The card's own line says which balances have it as
        they are read** (:meth:`~app.services.cash_ledger.StatementCoverage.anchor_holding`),
        so of a payment it pays the plan's word is kept whatever day it states: a payoff of
        the $1,000.00 typed for Jan 17, sent that day and posted Jan 18.

        Args:
            balance: A balance typed for the card.
        """
        read_on = balance.observed_on.civil
        if self.by_its_line:
            by_then = read_on <= self.by_date.income.day
        else:
            by_then = self.by_date.income.day <= read_on <= self.by_date.expense.day
        return by_then and _planned_after(self.transfer, self.settlement, balance)


def balance_it_came_after(payment: DatedPayment) -> CashAnchorFact | None:
    """Return the last balance typed for the card that *payment* is not in, or ``None``.

    What the act stores on the transfer (the module docstring).  Worked out twice in a
    payment's life, and at every other save the transfer keeps what it says, so a
    corrected amount moves nothing and a revert and a second Paid lose nothing:

    * **as it is marked paid**, from the plan (:meth:`DatedPayment.came_after`).  What a
      person says in the act itself, an answer or a day, the transfer already holds by now
      (:func:`~._balance_question.said_of_the_card`), so nothing is worked out where they
      said the balance holds it;
    * **as the card's own line is matched to one already paid**, from the books
      (:func:`_last_without_it`).

    ``None``, whatever the transfer says, for a close at ``$0.00``, which moved no
    money.

    Args:
        payment: The act.

    Returns:
        The assertion, or ``None``: off a card, and for a payment its dates place.
    """
    transfer = payment.transfer
    if card_books_open_on(transfer.to_account) is None:
        return None
    if payment.settlement is not None and payment.settlement.amount == 0:
        return None
    if payment.replaces_a_day:
        return _last_without_it(transfer)
    if not payment.first_dated or payment.said_on_card:
        return named_balance(transfer)
    return next(
        (
            fact for fact in reversed(cash_anchor_facts(transfer.to_account.id))
            if fact.anchor_id == transfer.after_balance_id or payment.came_after(fact)
        ),
        None,
    )


def _last_without_it(transfer: Transfer) -> CashAnchorFact | None:
    """Return the last balance of the card a paid *transfer* is not in, as the books stand.

    Asked as the card's own line is matched, which replaces the day that says so
    (step#6768).  $800.00 typed for Jan 17 and $200.00 marked Paid on Jan 18, so $600.00
    owed; the line says it was sent on Jan 17.  That day does not say the hour, so the
    payment stays where the books had it, and by the line's day alone the $800.00 would
    take it in: $800.00 owed.

    Args:
        transfer: A payment marked Paid, its records as the act finds them.

    Returns:
        The balance before the first one that holds it, by the card's one clearing rule;
        ``None`` where the first typed does.
    """
    facts = cash_anchor_facts(transfer.to_account.id)
    holder = statement_coverage(facts).anchor_holding(
        payment_of(transfer_sides(transfer)[1]).side,
    )
    without = list(takewhile(lambda fact: fact.anchor_id != holder, facts))
    return without[-1] if without else None


def _planned_after(
    transfer: Transfer, settlement: Settlement | None, balance: CashAnchorFact,
) -> bool:
    """Return whether the plan had *transfer*'s money still to leave after *balance*.

    True for one dated after it (:func:`dated_from`), and for one the owner sends himself
    (not :func:`taken_on_its_due_date`: a payoff each payday, or one he moved) at the
    figure the card worked out from its last balance: not typed over on the row, which
    then owns its amount, and neither typed nor read off a bank line as it was marked
    (:attr:`~app.services.status_seam.Settlement.stated`).
    """
    if dated_from(transfer) > balance.observed_on.civil:
        return True
    return (
        transfer_amount_rule(transfer) is AmountRule.CARD_PAYMENT
        and settlement is not None
        and not settlement.stated
        and not taken_on_its_due_date(transfer)
    )


def taken_on_its_due_date(transfer: Transfer) -> bool:
    """Return whether the card company takes *transfer* by itself, on its due date.

    True for one repeating on each statement's due date (**ruling#2889**), left where its
    repeat put it.  **One the owner moved is one he sends** (step#6885), like any other
    payment into a card: $800.00 due Jan 27, moved on Jan 14 to pay early, is not taken on
    either day.  Read as taken, it was recorded inside the $800.00 typed for the card that
    day, and the next due date asked for it again.

    Asked of the unit it was planned under, by its place (step#5218: one left from before
    its repeat changed is what it was), through the one statement of which unit a card's
    terms date (``recurrence.follows_card_due_dates``), and of the row through the one of
    which was moved (:func:`~app.services.card_today.date_left_by_a_move`).

    Args:
        transfer: The transfer being written, holding the paycheck and the dates the act
            leaves it with, its definition loaded or loadable.

    Returns:
        ``True`` for such a payment.  ``False`` for a transfer with no rule: a one-time
        transfer, or a cleared cadence's survivor.

    Raises:
        RecurrenceResolutionError: When the stored rule names a unit this
            application does not model (``recurrence.cadence_at``).
    """
    if not transfer.recurs:
        return False
    return follows_card_due_dates(
        cadence_at(transfer.template.recurrence_rule, transfer.place_in_line).unit,
    ) and not date_left_by_a_move(transfer, calendar_for(transfer.user_id))
