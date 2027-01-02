"""The loads: the event tables read into shares, and nothing above this names them.

**Whose money, in which tier, in which scenario** are the only questions a
load of an account's money asks, each one clause here: an account's own
(:func:`_on_account`) or every account one owner holds (:func:`_of_owner`); given
a day (:func:`_given_a_day`) or not; and the plan's
scenario (:func:`_in_scenario`).  :func:`shares_of` asks none of them: it reads
again the sides a caller names.

**An event is for a plan row or is a transfer's**, so each load has
two arms and joins them into one list.  A transfer's side always has a day, given or
worked out (:mod:`._worked_out`), so money on its way has the first arm alone.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date
from typing import NamedTuple

from sqlalchemy import ColumnElement, not_, or_, select
from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.orm.interfaces import LoaderOption

from app.extensions import db
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import pays_a_card
from app.services.transfer_legs import (
    PlanItem,
    TransferLeg,
    movement_parent,
    recorded_transfer_legs,
)
from app.utils.amount_relationships import transfer_period_load_option
from app.utils.dates import utc_instant

from ._counted import definitions_of_pay
from ._days import Days, days_of_a_rows
from ._figure import movement_cash_leg
from ._given import days_given
from ._share import MoneyKind, Share, Side
from ._worked_out import days_of_legs


class Recorded(NamedTuple):
    """One share of an event as it is stored, on one account its money moved through.

    Attributes:
        share: How much was for the plan.
        side: The account.
        plan: The plan: its row, or the leg of its transfer on that account.
    """

    share: EventShare
    side: EventSide
    plan: PlanItem

    @classmethod
    def for_row(cls, share: EventShare, plan: Transaction) -> Recorded:
        """Return a purchase or a payment recorded for a plan row, which has one side.

        Args:
            share: The share, its event reachable.
            plan: The row.
        """
        (side,) = share.event.sides
        return cls(share, side, plan)

    @classmethod
    def for_leg(cls, leg: TransferLeg) -> Recorded:
        """Return one account's part of a paid transfer, whose one share is on both.

        Args:
            leg: The leg, its transfer's money recorded.
        """
        (share,) = leg.record.event.shares
        return cls(share, leg.record, leg)


def _on_account(account_id: int) -> ColumnElement[bool]:
    """Return the clause of the sides ON *account_id*.

    **The side's own account, never its plan's** (ruling **R-BAL75**): money
    moved through the account the money moved through, whatever the plan was
    filed under.
    """
    return EventSide.account_id == account_id


def _of_owner(owner_id: int) -> ColumnElement[bool]:
    """Return the clause of one owner's sides.

    Held by its key to the owner of its account
    (``fk_financial_event_sides_account``), so these are exactly the union of
    :func:`_on_account` over the accounts the owner holds.
    """
    return EventSide.owner_id == owner_id


def _given_a_day() -> ColumnElement[bool]:
    """Return the clause of the sides with something that gives a bank day (ruling **R-FM**).

    A bank line, a day its owner typed, or a tick: what :func:`~._given.days_given` answers
    from, in SQL.  Of a plan row's money, a payment always has one and a purchase once the bank
    has been seen to take it.  It is not asked of a transfer's side, which always has a day.
    """
    return or_(
        EventSide.match_id.isnot(None),
        EventSide.stated_bank_day.isnot(None),
        EventSide.in_balance_id.isnot(None),
    )


def _in_scenario(
    plan: type[Transaction] | type[Transfer], scenario_id: int,
) -> ColumnElement[bool]:
    """Return the clause of the money whose *plan* is in *scenario_id*.

    **The one place money that moved is read by scenario** (the Decision on
    step#6231).  Only a baseline exists, so nothing is hidden.  Counting money
    in every scenario instead waits for someone to say what a what-if copies:
    while a purchase uses up a budget only under its own plan row, a copy of the
    plans alone would count a $40.00 purchase from a $400.00 envelope beside the
    whole $400.00.

    Args:
        plan: The table the money is for.
        scenario_id: The scenario read.
    """
    return plan.scenario_id == scenario_id


def _share(stored: Recorded, days: Days, pay: Collection[int]) -> Share:
    """Return *stored* as the share it is: the one place stored money becomes one.

    Args:
        stored: The money.
        days: Its two days (:mod:`._days`, and :mod:`._worked_out` for a transfer's).
        pay: The definitions that are pay (:func:`~._counted.definitions_of_pay`).

    Returns:
        The :class:`~._share.Share`.
    """
    side, plan = stored.side, stored.plan
    event = side.event
    of_a_leg = isinstance(plan, TransferLeg)
    return Share(
        side=Side(
            id=side.id,
            account_id=side.account_id,
            bank_day=days.bank_day,
            balance_id=side.in_balance_id,
            after_balance_id=plan.after_balance_id if of_a_leg else None,
            sent_on=side.line_spent_on if _arrives_on_a_card(plan) else None,
            recorded_at=(
                None if event.created_at is None else utc_instant(event.created_at)
            ),
        ),
        plan=plan,
        amount=movement_cash_leg(plan, stored.share),
        kind=_kind_of(stored, pay),
        happened=days.happened,
        name=plan.name if of_a_leg else event.description,
        version=event.version_id,
    )


def _kind_of(stored: Recorded, pay: Collection[int]) -> MoneyKind:
    """Return whether *stored* is a purchase, a payment or pay.

    Args:
        stored: The money.
        pay: The definitions that are pay.
    """
    if stored.share.is_purchase:
        return MoneyKind.PURCHASE
    if not isinstance(stored.plan, TransferLeg) and stored.plan.template_id in pay:
        return MoneyKind.PAY
    return MoneyKind.PAYMENT


def _arrives_on_a_card(plan: PlanItem) -> bool:
    """Return whether *plan* is a payment as it arrives on a card, whose line says it was sent.

    The card's website drops as soon as he pays and its file posts the payment a day or more
    later (ruling#6700), so a balance typed in between already has it.  $800.00 typed for Jan
    17 after $200.00 was sent that day and posted Jan 18: the $800.00 had the $200.00
    (step#6768).  The card's own line states both days.

    **Only a payment into a card, and only by its own bank line.**  On every other account a
    balance drops as the bank posts, and a purchase on a card is in a balance by its tick
    (ruling#5060).

    Args:
        plan: What the money is for.
    """
    return (
        isinstance(plan, TransferLeg) and plan.is_income
        and pays_a_card(plan.transfer.to_account)
    )


def shares_for(recorded: Collection[Recorded]) -> list[Share]:
    """Return stored money as the shares it is.

    **The one door to a share**, so none is built without the day a tick gives
    (step#7254, :func:`~._given.days_given`), nor without working out the days of a transfer,
    whose two accounts are asked together (:func:`~._worked_out.days_of_legs`), nor without
    asking whether it was pay (:func:`~._counted.definitions_of_pay`).  Each asks the
    database once for them all, and not at all where nothing here needs it: a caller with many
    asks once, never one at a time.

    Args:
        recorded: The money.

    Returns:
        The shares, in the order given.
    """
    recorded = list(recorded)
    of_rows = [stored for stored in recorded if not isinstance(stored.plan, TransferLeg)]
    given = dict(zip(of_rows, days_given(stored.side for stored in of_rows), strict=True))
    of_legs = days_of_legs(
        stored.plan for stored in recorded if isinstance(stored.plan, TransferLeg)
    )
    pay = definitions_of_pay(stored.plan for stored in of_rows)
    return [
        _share(stored, (
            of_legs[stored.plan.cell_key] if isinstance(stored.plan, TransferLeg)
            else days_of_a_rows(
                stored.side, given[stored], is_purchase=stored.share.is_purchase,
            )
        ), pay)
        for stored in recorded
    ]


def shares_in_hand(sides: Iterable[EventSide]) -> list[Share]:
    """Return stored sides already in hand as their shares.

    Args:
        sides: The sides, each with its event and its plan reachable
            (:func:`app.services.transfer_legs.movement_parent`).

    Returns:
        The shares, in the order given.
    """
    return shares_for([
        Recorded.for_leg(plan) if isinstance(plan, TransferLeg)
        else Recorded.for_row(side.event.shares[0], plan)
        for side, plan in ((side, movement_parent(side)) for side in sides)
    ])


def share_of(side: EventSide) -> Share:
    """Return one stored side already in hand as its share: :func:`shares_in_hand` of one.

    Args:
        side: The side.

    Returns:
        The :class:`~._share.Share`.
    """
    (share,) = shares_in_hand((side,))
    return share


def _row_shares(
    *of: ColumnElement[bool], options: tuple[LoaderOption, ...] = (),
) -> list[Share]:
    """Return the shares recorded against PLAN ROWS, each with its row loaded.

    The row, the event and its one side ride along on the joins that scope the query
    (``contains_eager``), so no share costs a second SELECT for its direction, its days or its
    paycheck.  The
    row's STATE is not asked, cancelled and deleted included (step#6230): what
    the bank did is no fact about the plan.

    Args:
        *of: Which money: this module's clauses.
        options: What else the caller reads off each row, loaded with it.

    Returns:
        The shares, unordered.
    """
    stored = (
        db.session.query(EventShare)
        .join(FinancialEvent, FinancialEvent.id == EventShare.event_id)
        .join(EventSide, EventSide.event_id == FinancialEvent.id)
        .join(Transaction, Transaction.id == EventShare.transaction_id)
        .options(
            contains_eager(EventShare.event).contains_eager(FinancialEvent.sides),
            contains_eager(EventShare.transaction).options(*options),
        )
        .filter(*of)
    )
    return shares_for([Recorded.for_row(share, share.transaction) for share in stored])


def _side_shares(
    *of: ColumnElement[bool], options: tuple[LoaderOption, ...] = (),
) -> list[Share]:
    """Return the shares that are one side of a TRANSFER, each with its transfer loaded.

    :func:`_row_shares` for the other kind of plan, and it asks nothing of the
    transfer's state either.

    Args:
        *of: Which money: this module's clauses.
        options: What else the caller reads off each transfer, loaded with it.

    Returns:
        The shares, ascending by side.
    """
    return shares_for([
        Recorded.for_leg(leg) for leg in recorded_transfer_legs(*of, options=options)
    ])


def _moved(whose: ColumnElement[bool], scenario_id: int) -> list[Share]:
    """Return every share the bank was seen to take, over plan rows and transfers.

    Args:
        whose: :func:`_on_account` or :func:`_of_owner`.
        scenario_id: The scenario read.

    Returns:
        The shares, unordered.
    """
    return (
        _row_shares(whose, _given_a_day(), _in_scenario(Transaction, scenario_id))
        + _side_shares(whose, _in_scenario(Transfer, scenario_id))
    )


def recorded_on(
    account_ids: Collection[int], scenario_id: int,
) -> list[Share]:
    """Return everything recorded on any of *account_ids*, seen by the bank or not.

    :func:`moved_on` and :func:`on_its_way` in one read, over several accounts at
    once, for the match page: a bank line is offered whatever the owner recorded
    on the account, and a purchase the bank has not been seen to take is what it
    most often shows.  Whether a line already explains one is
    :func:`~._explained.explained`'s to say, afresh at each act.

    A plan row's definition is loaded with it, which is what says it is an
    envelope (``Transaction.tracks_purchases``).

    Args:
        account_ids: The accounts the money is on.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` for each, ascending by side.
    """
    whose = EventSide.account_id.in_(account_ids)
    return sorted(
        _row_shares(
            whose, _in_scenario(Transaction, scenario_id),
            options=(joinedload(Transaction.template),),
        )
        + _side_shares(whose, _in_scenario(Transfer, scenario_id)),
        key=lambda share: share.side.id,
    )


def transferred_on(account_id: int, scenario_id: int) -> list[Share]:
    """Return *account_id*'s side of each transfer that moved money, either way.

    The part of :func:`recorded_on` a bank line that pays another of the owner's
    accounts could be, read without the rest: the grid's badge asks it on every
    page.  :func:`reached_by_transfer` is the arriving half.

    Args:
        account_id: The account the money is on.
        scenario_id: The budget scenario its transfers are in.

    Returns:
        One :class:`~._share.Share` per transfer, its ``plan`` the
        :class:`~app.services.transfer_legs.TransferLeg` on this account,
        ascending by side.
    """
    return _side_shares(
        _on_account(account_id), _in_scenario(Transfer, scenario_id),
    )


def every_transfer_on(account_id: int) -> list[Share]:
    """Return *account_id*'s side of each transfer that moved money, in every scenario.

    :func:`transferred_on` for an account's opening, which is one for them all.

    Args:
        account_id: The account the money is on.

    Returns:
        One :class:`~._share.Share` per transfer, ascending by side, its paycheck loaded.
    """
    return _side_shares(
        _on_account(account_id), options=(transfer_period_load_option(),),
    )


def shares_of(side_ids: Collection[int]) -> dict[int, Share]:
    """Return the shares of the sides named, as they are stored now.

    For an act that decides on a few records a page named: it reads them again,
    with this request's own changes to them saved first, and a side no longer
    there is absent.  It asks no scenario and no account, since the ids say which
    records are meant; whose they are is the caller's to have settled.

    Args:
        side_ids: The sides (:attr:`~._share.Side.id`).

    Returns:
        ``{side id: its share}``; empty, with no query, when none is named.
    """
    if not side_ids:
        return {}
    named = EventSide.id.in_(side_ids)
    return {
        share.side.id: share
        for share in _row_shares(named) + _side_shares(named)
    }


def share_owned_by(owner_id: int, side_id: int) -> Share | None:
    """Return the share of the side named, where *owner_id* owns its record.

    For a door handed an id by a page: one that is not theirs answers as one that is
    not there, so the door cannot say it exists.

    Args:
        owner_id: Whose budget the door acts on.
        side_id: The side (:attr:`~._share.Side.id`).

    Returns:
        The share as it is stored now, or ``None``.
    """
    theirs = (EventSide.id == side_id, _of_owner(owner_id))
    found = _row_shares(*theirs) + _side_shares(*theirs)
    return found[0] if found else None


def moved_on(account_id: int, scenario_id: int) -> list[Share]:
    """Return the money the bank was seen to take through *account_id*.

    What a balance is the sum of, over the account's opening (ruling
    **R-BAL80**): every purchase and payment with a bank day, whatever became of
    its plan, and nothing else.  It takes no window of days or paychecks, because
    a balance over part of the money is a balance of another account.

    Args:
        account_id: The account the money moved through.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` for each, ascending by the bank's day and
        then by side.  The second key moves no figure, since a day is summed
        whole, and keeps the list the same on every read.
    """
    return _in_bank_order(_moved(_on_account(account_id), scenario_id))


def _in_bank_order(shares: list[Share]) -> list[Share]:
    """Return *shares*, each with a bank day, ascending by that day and then by side."""
    return sorted(
        shares, key=lambda share: (share.side.bank_day, share.side.id),
    )


def moved_for_owner(owner_id: int, scenario_id: int) -> list[Share]:
    """Return the money the bank was seen to take through every account of one owner.

    :func:`moved_on` over all of an owner's accounts in the same two statements,
    for the worked-out ledger, which books each share's lines and walks each
    account from one load (ruling#2623).

    Args:
        owner_id: The owner.
        scenario_id: The budget scenario the plans are in.

    Returns:
        One :class:`~._share.Share` for each, ascending by side.
    """
    return sorted(
        _moved(_of_owner(owner_id), scenario_id), key=lambda share: share.side.id,
    )


def reached_by_transfer(
    account_ids: Collection[int], scenario_id: int,
) -> list[Share]:
    """Return the money that reached any of *account_ids* by transfer.

    What a loan's payments and an investment's contributions are: the arriving
    side of a transfer, and nothing else the bank took through the account.
    Money that LEFT it, and a bill or a purchase recorded on it, are in
    :func:`moved_on` and are no payment into it.

    One statement for any number of accounts, and one for the paychecks of the
    transfers found, which every reader of a payment into an account orders by.

    Args:
        account_ids: The accounts the money reached.
        scenario_id: The budget scenario its transfers are in.

    Returns:
        One :class:`~._share.Share` per transfer, its ``plan`` the arriving
        :class:`~app.services.transfer_legs.TransferLeg`, ascending by side.
    """
    return _side_shares(
        EventSide.account_id.in_(account_ids),
        EventSide.to_transfer_id.isnot(None),
        _in_scenario(Transfer, scenario_id),
        options=(transfer_period_load_option(),),
    )


def first_day_worked_out_on(account_id: int) -> date | None:
    """Return the first day money is worked out to have moved on *account_id*, or ``None``.

    Of the transfers' sides there with no bank line and no day he typed, in every scenario, a
    tick's among them.  The database holds no such day, or for a payment ticked on a card's list
    a later one (:mod:`._given`), so what it refuses of an opening it cannot refuse of these: the
    doors that date an account's opening ask here as well
    (``cash_ledger.earliest_recorded_movement_day``).

    Args:
        account_id: The account.
    """
    return min(
        (
            share.side.bank_day.civil
            for share in _side_shares(
                _on_account(account_id),
                EventSide.match_id.is_(None), EventSide.stated_bank_day.is_(None),
            )
        ),
        default=None,
    )


def by_account(shares: list[Share]) -> dict[int, list[Share]]:
    """Return an owner's shares filed under the account each moved through.

    Args:
        shares: What :func:`moved_for_owner` returned.

    Returns:
        ``{account id: its shares}``, each list equal to :func:`moved_on`'s for
        that account, its order included.  An account nothing moved through is
        absent.
    """
    filed: dict[int, list[Share]] = {}
    for share in shares:
        filed.setdefault(share.side.account_id, []).append(share)
    return {
        account_id: _in_bank_order(held) for account_id, held in filed.items()
    }


def on_its_way(account_id: int, scenario_id: int) -> list[Share]:
    """Return the money spent through *account_id* that the bank has not been seen to take.

    A purchase recorded with no bank day (ruling **R-BAL77**): it happened, so no
    budget holds it back any more, and it has not left the account, so no
    balance at the bank counts it.  The forecast does.  :func:`moved_on` and this
    split one set, so no money is in both or in neither.

    Args:
        account_id: The account the money will leave.
        scenario_id: The budget scenario its plans are in.

    Returns:
        One :class:`~._share.Share` per purchase, its side holding no bank day,
        ascending by side.
    """
    return sorted(
        _row_shares(
            _on_account(account_id), not_(_given_a_day()),
            _in_scenario(Transaction, scenario_id),
        ),
        key=lambda share: share.side.id,
    )


def rows_moving_money_on(*account_ids: int) -> ColumnElement[bool]:
    """Return the clause selecting the plan rows with money on any of *account_ids*.

    A row with some money on one of the accounts, on its way or taken,
    WHATEVER account the row is filed on: a Savings bill paid from checking has
    its money on checking.  A screen that counts an account's money loads such a
    row though it is on no account of the set (ruling#4938), so a figure its
    totals count has a line.  The scenario is the loader's own
    (``cash_flow_set._scoped``).

    Args:
        account_ids: The accounts the money moved on, at least one.

    Returns:
        A SQLAlchemy boolean clause over :class:`~app.models.transaction.Transaction`.
    """
    return Transaction.shares.any(
        EventShare.event_id.in_(
            select(EventSide.event_id).where(EventSide.account_id.in_(account_ids))
        )
    )
