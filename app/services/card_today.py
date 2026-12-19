"""
Shekel Budget App -- today, for a row on a card, and the row a move re-dated

**Ruling plan#2965**: a row on a card with no date typed takes today's date once
its paycheck has started.  **Ruling plan#2976**: a row moved on a card keeps or
takes its date by today.  :mod:`app.services.one_off` states both rules and reads no
clock, so each door that adds or moves a row resolves the day here: the grid's two
create doors (``routes/transactions/create.py``), the transfer form's one-time
transfer (``routes/transfers/_instances.py``), the popover's move
(``routes/transactions/_field_updates.py``), the transfer door
(``transfer_service._placed``) and Carry Forward (``carry_forward_service``).  It is
a service because the last two are.

**Ruling plan#2991**: a repeating row on a card moves by the same rule, and since
ruling plan#4823 so does the card's worked-out payment, which plan#2991 had left on
its old date: carried into a later paycheck with a figure typed over it, the card's
own row there asked for the same money again.
:func:`card_today_of_repeating_row` is which rows that is.  Such a move writes the
row's date and never the occurrence it answers, and it raises the row's hold
(``is_override``), which is what keeps every pass off that date.  Nothing stored says
"moved", so :func:`date_left_by_a_move` tells a moved row from a typed-over one by where
the row sits and what it is dated.  It opens the row's date box and decides what the
conflict chooser's "use" hands back.  It lives below :mod:`app.services.one_off` because
the engine's chooser asks it, and ``one_off`` imports the engine.

**Rulings plan#4836 and plan#4837**: a repeating row saves the day it came onto its card
(``on_card_from``) and is due the later of that day and the one its rule gives it.
:func:`day_on_a_card` is that rule and :func:`rule_day_of_row` is it read off a stored
row, for every reader that asks what day a row's repeat gives it; which day a row came
onto its card is :mod:`app.services.card_row_dates`'s.
"""

from datetime import date

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.pay_calendar import DerivedPeriod, PayCalendar, calendar_for
from app.services.recurrence import compute_due_date, period_of_occurrence
from app.utils.dates import display_today


def today_on_a_card(account: Account, *, is_envelope: bool = False) -> date | None:
    """Return the owner's day when *account* is a card that counts the row, else ``None``.

    What a door hands :mod:`app.services.one_off` as its ``card_today``, so that "is
    this row on a card" is asked one way at every door.

    Args:
        account: The account the row is on, or a transfer's destination, with its
            ``account_type`` loaded (:func:`~app.services.account_projection.is_revolving`).
        is_envelope: Whether the row is an envelope.  No card counts from an envelope's
            date (``balance_at._cash_plan._day_it_counts_from``), so it takes the rule
            a row off a card takes.

    Returns:
        :func:`~app.utils.dates.display_today` for a row a card counts from its date,
        ``None`` for any other.
    """
    return display_today() if is_revolving(account) and not is_envelope else None


def day_on_a_card(day: date, since: date | None) -> date:
    """Return the day a row due on *day* is dated, on a card since *since*.

    **A card counts a row from its date** (ruling plan#2926) and a true-up holds what is
    dated on or before it (ruling plan#2963), so a row dated before it came onto the card
    is one a true-up made in between takes for money already in the card's balance, and it
    is never paid.  A row is therefore dated no earlier than the day it came on (rulings
    **plan#2965**, **plan#4836**).  $100 set up on Jan 22 in Jan 16's paycheck, the card
    trued up to $0 on Jan 20: dated Jan 16 the true-up holds it and Jan 30 pays $0.00;
    dated Jan 22 Jan 30 pays $100.00.

    Args:
        day: The day it would be due off a card: its paycheck's first day, or the one
            its rule gives it.
        since: The day it came onto the card, or ``None`` for a row no card counts from
            its date.

    Returns:
        The later of the two, or *day* where *since* is ``None``.
    """
    return day if since is None else max(day, since)


def rule_day_of_row(row: Transaction | Transfer, period: DerivedPeriod) -> date:
    """Return the day repeating *row*'s rule dates it, sitting in *period*.

    What the passes wrote, read back: the rule's day for the occurrence the row answers,
    no earlier than the day the row came onto its card (:func:`day_on_a_card`).  A reader
    asking the rule alone would call a row the card dated a moved one.

    Args:
        row: A row answering an occurrence, its ``template`` and rule loaded or loadable.
        period: The paycheck to date it in: its own, or one it is moving to.

    Returns:
        The day.
    """
    return day_on_a_card(
        compute_due_date(row.template.recurrence_rule, row.occurs_on, period),
        row.on_card_from,
    )


def card_today_of_repeating_row(
    row: Transaction | Transfer, *, account: Account | None = None,
) -> date | None:
    """Return the owner's day when a move re-dates repeating *row*, else ``None``.

    **Ruling plan#2991**: a repeating bill or a standing transfer on a card, and the
    card's worked-out payment (ruling plan#4823), which is a transfer into it.
    ``None`` for a row with no rule, off a card, and an envelope
    (:func:`today_on_a_card`).

    **A worked-out payment was excluded until plan#4823**, because its date is what
    prices it (ruling plan#2671).  That is why it must move: left on its old date in
    a paycheck that had ended, the fold read it at its new paycheck's first day only
    while it stayed worked out and unmarked.  $800 bought Jan 10 and the card trued
    up to $800 owed on Jan 20: Jan 16's payoff row, carried into Jan 30's paycheck on
    Feb 1 with $800 typed over it, counted from Jan 16, inside that true-up, so Jan
    30's own row asked $800 too and checking paid $1,600 for $800 owed.  Dated Feb 1,
    the $800 typed over it pays the card and Jan 30's row asks nothing.

    Args:
        row: The row.
        account: For a transfer, the account the save leaves it paying into, when an
            endpoint move in the same save changes it; ``None`` reads the row's own.

    Returns:
        The owner's day, or ``None`` when a move leaves this row's date alone.
    """
    if not row.recurs:
        return None
    if isinstance(row, Transfer):
        return today_on_a_card(row.to_account if account is None else account)
    return today_on_a_card(row.account, is_envelope=row.tracks_purchases)


def date_left_by_a_move(row: Transaction | Transfer, calendar: PayCalendar) -> bool:
    """Whether held, repeating *row* was moved rather than only typed over.

    **Only a held row can be**, because a move raises the hold and a row with none is the
    rule's: its next pass dates it, whatever its paycheck.  Read by position alone this
    froze every row of a rule whose funding was edited.  Among held rows, read from what
    is stored, since a move writes no marker and the hold is also a typed-over row's:

    * **It sits outside the paycheck its occurrence falls in.**  Its date may be the
      rule's, as a bought bill carried forward keeps it.
    * **It sits in that paycheck on another date than its repeat gives it**
      (:func:`rule_day_of_row`): moved away and back with a date that had passed, which
      stays.

    **What it cannot tell.**  A row typed over and never moved reads ``True`` once its
    rule's funding is edited, because the paycheck the rule names moved out from under
    it.  Its date box opens, which it need not use, and "use" hands back its figure and
    leaves its date (:attr:`~app.services.definition_unarchive.UseRestore.keep_their_hold`).

    ``False`` for a row answering no occurrence, which has nothing to compare, and a row
    :func:`card_today_of_repeating_row` leaves alone.

    Args:
        row: The row, its ``template`` and rule loaded or loadable.
        calendar: The owner's calendar.

    Returns:
        ``True`` when the row's date is the owner's to type.
    """
    if (
        not row.is_override
        or row.occurs_on is None
        or card_today_of_repeating_row(row) is None
    ):
        return False
    rule = row.template.recurrence_rule
    own = period_of_occurrence(rule, row.occurs_on, calendar)
    if own is None or row.pay_period_id != own.period_id:
        return True
    return row.due_date != rule_day_of_row(row, own)


def a_save_may_date(row: Transaction | Transfer, period_id_after: int) -> bool:
    """Whether a save leaving repeating *row* in *period_id_after* may state its date.

    The two PATCH doors' backstop for the box their popovers render.  **Ruling
    plan#2991**: true where the save moves the row, because a date typed beside a move
    stands, and where an earlier move left its date.

    Args:
        row: A repeating row, before any write.
        period_id_after: The paycheck the save leaves it in.

    Returns:
        ``True`` when the save's date is the owner's to state.
    """
    if card_today_of_repeating_row(row) is None:
        return False
    if period_id_after != row.pay_period_id:
        return True
    return date_left_by_a_move(row, calendar_for(row.user_id))
