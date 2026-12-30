"""
Shekel Budget App -- A transfer LEG: the value, its label and its identity.

The half of :mod:`app.services.transfer_legs` that holds the VALUE: the
:class:`TransferLeg` every reader holds a transfer's side as (reading its
:attr:`~TransferLeg.record` off the transfer's event, **ruling#1984**), the one composition of
a leg's LABEL (:func:`leg_label`), the one statement of a leg's IDENTITY beside a plan
row's (:func:`cell_key`, :func:`key_order`, :func:`is_leg_key`, ruling
**R-BAL87**), the one answer to which row PRICES and FILES an item
(:func:`parent_of`, **ruling#1983**) and to which item a parent is
priced AS (:func:`item_of`, ruling#4123), and the one construction of a leg from its parent
(:func:`transfer_side_leg`, :func:`leg_of` from an account, and
:func:`side_legs` for both sides), and the one read of the records a pair of
sides holds (:func:`held_records`).
The package docstring carries the argument.  The functions these definitions
name by bare name (:func:`recorded_transfer_legs`, :func:`preload_side_records`,
:func:`grid_transfer_legs`, :func:`movement_parent`) live in :mod:`._records`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.category import Category
from app.models.financial_event import EventSide
from app.models.pay_period import PayPeriod
from app.models.ref import Status
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.balance_predicates import is_projected

#: The two label prefixes :func:`leg_label` composes with.  Published so the
#: one reader that PARSES a label back out (``grid_view_service
#: ._short_display_name``, the grid's row label) strips exactly what was
#: composed rather than a literal of its own -- the coupling
#: ``transfer_service._create.shadow_names`` reported and left for this leaf
#: (that writer went with the twin rows' mirrors at plan step
#: ``balance:X-bi-6-4d-2``'s leaf 3b).
TRANSFER_TO_PREFIX = "Transfer to "
TRANSFER_FROM_PREFIX = "Transfer from "


def leg_label(from_account: Account, to_account: Account) -> tuple[str, str]:
    """Return the ``(expense, income)`` leg labels for two endpoints.

    ONE composition: "Transfer to <to-account>" is what the from-side shows
    (its money leaves for that account), "Transfer from <from-account>" what
    the to-side shows.  :attr:`TransferLeg.name` reads it off the parent's
    endpoints at render time, and nothing stores it:
    ``transfer_service._create.shadow_names`` wrote the same pair onto the two
    shadow rows until plan step ``balance:X-bi-6-4d-2`` deleted them, and its
    leaf 3b deleted that writer.

    Args:
        from_account: The source account, the expense leg's.
        to_account: The destination account, the income leg's.

    Returns:
        ``(expense_label, income_label)``.
    """
    return (
        f"{TRANSFER_TO_PREFIX}{to_account.name}",
        f"{TRANSFER_FROM_PREFIX}{from_account.name}",
    )


@dataclass(frozen=True)
class TransferLeg:  # pylint: disable=too-many-public-methods
    """One side of a transfer, as the account on that side sees it.

    Pylint: ``too-many-public-methods`` (24/20) -- each answers a question a
    plan ROW answers (the grid's, the dashboard's, the fold's, since leaf
    ``X-bi-6-4a`` the owner's ``user_id``, since
    **ruling#1983** the fragment renderers' ``purchases``, and since
    **ruling#1984** the side's :attr:`record`, read where it was stored,
    and since task#5093 the balance its money came after),
    derived from the parent, its endpoints or its event,
    so every reader asks a row and a leg the same question.  Fewer would put a
    shape branch back at each reader's site, the thing :attr:`tracks_purchases`
    says this class exists to stop.

    The value every plan reader folds in place of the shadow row it used to
    load, and since leaf ``X-bi-6-1`` the value the grid draws in a
    transfer's cell.  It is a PROJECTION of the parent, so the parent is the
    only thing it stores: the two derived fields say which account is looking
    and from which side, and everything else is read off the row.  The
    display-facing properties below (``name``, ``status``, ``category`` and
    their kin) are the parent's columns read through the leg, so a template
    that draws a row and a leg asks each the same question; a leg that CARRIED
    any of them would be a shadow row in memory.  So does its :attr:`record`,
    since **ruling#1984**: it was a field a loader filled until then,
    ``None`` both for a side holding none and for a side whose loader never
    asked (finding **BAL-649**).

    Attributes:
        transfer: The parent :class:`~app.models.transfer.Transfer`.  Its
            ``status_id``, ``pay_period_id``, ``due_date``, ``scenario_id`` and
            ``is_deleted`` are the leg's; its amount is what
            the amount model answers for it
            (:func:`app.services.cash_ledger.amounts_by_key`, which prices a
            leg as its transfer).
        account_id: The account this leg is on -- the parent's
            ``from_account_id`` or ``to_account_id``.
        is_income: ``True`` on the to-side (money arrives), ``False`` on the
            from-side (money leaves).  The split the two shadows' transaction
            TYPES carried until plan step ``balance:X-bi-6-4d-2`` deleted
            them, stated here from the columns that decide it.
    """

    transfer: Transfer
    account_id: int
    is_income: bool

    @property
    def record(self) -> EventSide | None:
        """The account's own side of what moved, read off its transfer's event, or ``None``.

        Where and when this account's money moved, never how much: the event's one share says
        that (:attr:`~app.models.transfer.Transfer.settled_figure`).  ``None`` for a transfer
        not paid, one whose payment was undone, or one closed at ``$0.00`` (ruling
        **R-BAL82**): none of them has an event.

        **Read where it is stored and stored nowhere else** (**ruling#1984**, finding
        **BAL-649**), so "holds none" and "nobody loaded it" are never one answer: a reader of
        many legs loads their events first (:func:`~._records.preload_side_records`), and one
        that forgot costs a query, never a wrong answer.  And it is read live, so what the
        writer records or removes is what the next read sees.
        """
        event = self.transfer.event
        if event is None:
            return None
        # By the link that says which end it is.  ``side_end`` says so too, but the database
        # works that one out, so a side made in this save has none yet.
        (record,) = [
            side for side in event.sides
            if (side.to_transfer_id is not None) == self.is_income
        ]
        return record

    @property
    def is_expense(self) -> bool:
        """``True`` on the from-side: the reduction's other arm."""
        return not self.is_income

    @property
    def cell_key(self) -> tuple[int, int]:
        """The leg's identity on a grid: ``(transfer id, account id)``.

        The key every price map the grid publishes (``budgets``,
        ``payment_notes``) holds a leg under, beside
        the plain rows' own ``id`` -- a tuple cannot collide with an ``int``,
        so one map serves both shapes.  Ruling **R-BAL87**.
        """
        return (self.transfer.id, self.account_id)

    @property
    def account(self) -> Account:
        """The account this leg is on, as a row: the parent's endpoint."""
        return (
            self.transfer.to_account if self.is_income
            else self.transfer.from_account
        )

    @property
    def name(self) -> str:
        """The leg's label, composed from the endpoints' CURRENT names."""
        expense, income = leg_label(
            self.transfer.from_account, self.transfer.to_account,
        )
        return income if self.is_income else expense

    @property
    def status_id(self) -> int:
        """The parent's status: a transfer's status lives in ONE row."""
        return self.transfer.status_id

    @property
    def status(self) -> Status:
        """The parent's :class:`~app.models.ref.Status` row."""
        return self.transfer.status

    @property
    def category_id(self) -> int | None:
        """The parent's category, which is where the grid files the leg."""
        return self.transfer.category_id

    @property
    def category(self) -> Category | None:
        """The parent's :class:`~app.models.category.Category` row."""
        return self.transfer.category

    @property
    def scenario_id(self) -> int:
        """The parent's scenario."""
        return self.transfer.scenario_id

    @property
    def user_id(self) -> int:
        """The parent's owner: whose ledger a leg's money is booked in.

        Read off the transfer, the one home a transfer's owner has.  The
        stored ledger's writer stamped it as each entry's header owner
        (``_posting_write.emit_typed_source_deltas``) until
        task#3133 deleted it.
        """
        return self.transfer.user_id

    @property
    def is_deleted(self) -> bool:
        """The parent's soft-delete flag: a leg cannot be deleted alone."""
        return self.transfer.is_deleted

    @property
    def is_override(self) -> bool:
        """The parent's override flag (the pencil marker on a grid cell)."""
        return self.transfer.is_override

    @property
    def notes(self) -> str | None:
        """The parent's notes: a leg has none of its own."""
        return self.transfer.notes

    @property
    def template_id(self) -> None:
        """``None``: a leg names no transaction definition.

        The grid's row-key contract (``grid_view_service.build_row_keys``)
        asks every item it files whether a recurring definition generated it;
        a transfer's rule is its ``transfer_template_id``, which is not a row
        key on the transaction grid, so a leg answers as a one-off does.
        """
        return None

    @property
    def recurs(self) -> bool:
        """``False``: see :attr:`template_id`."""
        return False


    @property
    def pay_period_id(self) -> int:
        """The period the parent is filed in -- the leg's budget column."""
        return self.transfer.pay_period_id

    @property
    def pay_period(self) -> PayPeriod:
        """The parent's :class:`~app.models.pay_period.PayPeriod` row."""
        return self.transfer.pay_period

    @property
    def due_date(self) -> date | None:
        """The parent's due date, or ``None`` for an undated transfer."""
        return self.transfer.due_date

    @property
    def after_balance_id(self) -> int | None:
        """The last balance typed for this leg's account that its money is not in, or ``None``.

        Each side's own fact, of its own account's balance.  Once the money moved it is kept
        on the side (:attr:`~app.models.financial_event.EventSide.after_balance_id`), and until
        then on the transfer, one column for each account
        (:attr:`~app.models.transfer.Transfer.after_balance_id` for the one it is to reach and
        :attr:`~app.models.transfer.Transfer.paying_after_balance_id` for the one it is to
        leave).  One still to be paid has no side, so a list of them is asked this without a
        read of each.

        **A bank line that dates the money before the balance it leaves answers it**: it was out
        of that balance (:func:`was_out_by_then`).  Read each time and erasing nothing
        (step#7252), as a card's own line is (``typed_balances``), so undoing the match gives
        back what he said.
        """
        record = None if is_projected(self.transfer) else self.record
        if record is None:
            return (
                self.transfer.after_balance_id if self.is_income
                else self.transfer.paying_after_balance_id
            )
        said = record.after_balance_id
        if self.is_income or not was_out_by_then(said, record.line_day):
            return said
        return None

    @property
    def tracks_purchases(self) -> bool:
        """``False``: a transfer's leg is not an envelope.

        The question the dashboard's bill surfaces ask of every item they
        price (``dashboard_service._bills``, ``_pulse._row_still_due``), stated
        here from what a leg IS rather than answered by a branch at each of
        those sites (leaf ``X-bi-6-1b``).  A shadow row answered the same
        ``False`` through ``Transaction.tracks_purchases``' link-less arm
        (ruling **R-BAL73**).  A reader that draws a purchase LIST asks this
        first; the one that sums whatever purchases an item holds asks
        :attr:`purchases`.
        """
        return False

    @property
    def purchases(self) -> tuple[()]:
        """``()``: a leg holds no purchase, because its transfer holds none.

        What ``Transaction.purchases`` answers for a plan row -- what a person
        recorded against it, less its payment --
        asked of a leg, which has nothing recorded against it but its
        :attr:`record`.  Read off the parent (``Transfer.purchases``), the
        one statement of that fact, as every money fact of a leg is.  It is
        asked because the entry-sums builder
        (``entry_service.build_entry_sums_dict``) sums whatever purchases an
        item holds without asking :attr:`tracks_purchases`, so one cell
        renderer and one card renderer draw a row and a leg through the one
        call (``routes._render_helpers.render_transaction_cell``,
        ``routes._mobile_card.render_mobile_card``, **ruling#1983**),
        where each leg renderer passed an empty map by hand until then.
        """
        return self.transfer.purchases


#: A plan item as the display readers hold one: a plan row, or one side of a
#: transfer read off its parent.  The grid's window, the dashboard's bills,
#: the calendar's day cells and the Spending report's expenses are each a
#: list of these since leaves ``X-bi-6-1`` and ``X-bi-6-1b``.
PlanItem = Transaction | TransferLeg

#: A plan item's PARENT: the row that stores its money facts once.  A plan row
#: is its own parent; a transfer leg's is its transfer (:func:`parent_of`).
#: Every pricing rule is a question about a parent (**ruling#1983**,
#: "price the parent, draw the side"), so both legs of one transfer are
#: valued by the one stored row and cannot show two figures.
PlanParent = Transaction | Transfer


def parent_of(item: PlanItem) -> PlanParent:
    """Return the parent whose money facts price *item*, and the row it is filed as.

    **The ONE place a row and a leg are told apart for PRICING**
    (**ruling#1983**), beside :func:`cell_key`, the one place they are told
    apart for identity.  A page keys a map by the side and values it by the
    parent, ``{cell_key(item): value(parent_of(item))}``: a leg is a
    projection of its transfer that stores no money, and every one of its
    pricing questions (the plan amount, the recorded figure) is a question
    about the transfer.  A plan row stores its own money facts, so it is its
    own parent.  **The parent is also the row an item is FILED as**: a leg's
    period is its transfer's, and the calendar places a mapped row
    (``pay_calendar.FiledRow.for_row``), so the cash fold's plan files each
    item under this answer (``balance_at._cash_plan._cash_plan``).

    Args:
        item: A row or a leg.

    Returns:
        *item* for a row, its :attr:`TransferLeg.transfer` for a leg.
    """
    if isinstance(item, TransferLeg):
        return item.transfer
    return item


def item_of(parent: PlanParent) -> PlanItem:
    """Return the plan item a set door prices *parent* as, for a surface holding a parent.

    The inverse of :func:`parent_of` for the surfaces that hold a PARENT and
    no side: a template edit's conflict chooser, a transfer's own fragments.
    **Pricing one parent is private to the
    amount model** (step#4093, ruling#4123): such a surface
    asks a set door with a set of one, and the doors take plan items, keyed
    by :func:`cell_key`.  A plan row is its own item.  A transfer is asked as
    its from-side leg (:func:`transfer_side_leg`), which a door values as the
    transfer (**ruling#1983**), so either side would read the same
    figure and the from-side is the one spelling.  Building it reads only
    the transfer's own columns, so it costs no query.

    Args:
        parent: A row or a transfer.

    Returns:
        *parent* for a row, its from-side :class:`TransferLeg` for a
        transfer.  :func:`cell_key` of the answer is where a door's map holds
        the parent's figure.
    """
    if isinstance(parent, Transfer):
        return transfer_side_leg(parent, is_income=False)
    return parent


def is_leg_key(key: int | tuple[int, int]) -> bool:
    """Return ``True`` iff *key* is a transfer leg's :func:`cell_key`.

    The ONE test of a key's shape (finding **BAL-552**): a leg's key is the
    ``(transfer id, account id)`` pair and a row's its ``int`` id, so a reader
    holding only a key -- :func:`key_order`, the reconcile panel's tick form
    (``reconcile_service.TickForm.of``) -- asks this rather than spelling the
    tuple test again.

    Args:
        key: A :func:`cell_key` value.

    Returns:
        ``True`` for a leg's pair, ``False`` for a row's id.
    """
    return isinstance(key, tuple)


def cell_key(item: PlanItem) -> int | tuple[int, int]:
    """Return the key a surface publishes *item*'s per-item facts under.

    **The ONE place a row and a leg are told apart for identity** (leaf
    ``X-bi-6-1``, ruling **R-BAL87**): a plan row is keyed by its ``id`` and
    a transfer leg by :attr:`TransferLeg.cell_key`, the ``(transfer id,
    account id)`` pair.  An ``int`` and a tuple cannot collide, so a page's
    ``budgets`` and ``payment_notes`` maps, the
    dashboard's ``contributions`` and the calendar's hold both shapes in one
    dict and every reader subscripts them with the same expression -- the
    Jinja global of the same name (``app.jinja_filters``) is this function.
    It lived in ``grid_view_service`` until leaf ``X-bi-6-1b`` gave it three
    readers below the grid; the leaf both shapes are defined against is its
    home.

    Args:
        item: A row or a leg.

    Returns:
        ``item.id`` for a row, ``item.cell_key`` for a leg.
    """
    if isinstance(item, TransferLeg):
        return item.cell_key
    return item.id


def key_order(key: int | tuple[int, int]) -> tuple[int, int, int]:
    """Return a TOTAL order over :func:`cell_key` values, for a mixed sort.

    A row's key is an ``int`` and a leg's a pair, and Python refuses to
    compare the two, so a reader that ranks rows and legs together on their
    identity -- the Spending report's surprises, whose cap follows a rank
    that must be a function of the data (finding **P74**) -- orders by this:
    every row before every leg, rows by id, legs by ``(transfer id, account
    id)``.  The ONE spelling of that order (leaf ``X-bi-6-1b``).

    Args:
        key: A :func:`cell_key` value.

    Returns:
        A three-int tuple that sorts as stated.
    """
    if is_leg_key(key):
        return (1, key[0], key[1])
    return (0, key, 0)


def expense_legs(legs: Iterable[TransferLeg]) -> list[TransferLeg]:
    """Return the legs on which money LEAVES: the from-side of each transfer.

    The ONE spelling of "a transfer's spending half" (leaf ``X-bi-6-1b``):
    the dashboard's bills and the Spending report each draw a transfer only
    from the side its money leaves -- an obligation the paycheck owes, money
    that went -- as the transfer-out shadow row's expense TYPE selected it
    before them; the income leg on the other endpoint is neither.

    Args:
        legs: The legs a set drew, either side.

    Returns:
        Those with :attr:`TransferLeg.is_expense`, in the order given.
    """
    return [leg for leg in legs if leg.is_expense]


def leg_of(transfer: Transfer, account_id: int) -> TransferLeg:
    """Return *transfer*'s leg on *account_id*, refusing an account on neither side.

    A leg from an ACCOUNT asking for it (the other doors, from a SIDE, are
    :func:`transfer_side_leg` itself and, from a movement's link,
    :func:`recorded_transfer_legs`); every one builds through
    :func:`transfer_side_leg`.  ``ck_transfers_different_accounts`` makes the
    two sides distinct, so an account is on at most one of them and the
    answer is never ambiguous.

    Args:
        transfer: The parent transfer.
        account_id: The account asking for its leg.

    Returns:
        The :class:`TransferLeg` on that side.

    Raises:
        ValueError: When *account_id* is neither side of *transfer*.  A
            reader that asks for a leg an account is not on has paired a
            transfer with the wrong account, and a wrong answer here is money
            on the wrong balance.
    """
    if account_id == transfer.to_account_id:
        return transfer_side_leg(transfer, is_income=True)
    if account_id == transfer.from_account_id:
        return transfer_side_leg(transfer, is_income=False)
    raise ValueError(
        f"account {account_id} is on neither side of transfer {transfer.id} "
        f"(from {transfer.from_account_id} to {transfer.to_account_id}): "
        "there is no leg of it for that account to fold"
    )


def transfer_side_leg(transfer: Transfer, *, is_income: bool) -> TransferLeg:
    """Return *transfer*'s leg on one SIDE, its account that side's endpoint.

    **The one construction of a** :class:`TransferLeg` (leaf ``X-bi-6-4a``).
    Its callers reach a side three ways, because they start from three
    different facts: :func:`leg_of` from an ACCOUNT asking for its leg (the
    grid, the fold's plan half), :func:`recorded_transfer_legs` and
    :func:`movement_parent` from a MOVEMENT whose link names its side
    (:func:`_leg_is_income`), and the transfer service from the side ITSELF
    (the status applier through :func:`side_legs`, the pair -- through
    :func:`~._records.transfer_sides`, which loads both sides' records
    first, wherever the act reads them, since **ruling#2136**).  Either way
    the account is the endpoint on that side, so
    ``ck_transfers_different_accounts`` keeps the pair ``(transfer,
    account)`` a leg's identity (:attr:`TransferLeg.cell_key`).

    **Keyed by the SIDE and never by an account**, which is what makes it
    safe inside an act that moves an endpoint: ``_endpoints._apply_endpoint_move``
    assigns the transfer's account RELATIONSHIP, and ``from_account_id`` reads
    the old account until a flush, so a read keyed by that column found the
    record only when some lazy load happened to autoflush first (leaf
    ``X-bi-6-4d-1``'s adversarial review measured the miss).  The side's
    record is read off the side's own list (:attr:`TransferLeg.record`,
    **ruling#1984**), so no read of it names an account.  It was a
    loader in ``_records`` running its own query per side, beside a private
    twin of this construction, until that ruling made the record a read of
    the transfer's list: nothing was left to it but this.

    Args:
        transfer: The parent transfer.
        is_income: ``True`` for the to-side, ``False`` for the from-side.

    Returns:
        The :class:`TransferLeg`.
    """
    return TransferLeg(
        transfer=transfer,
        account_id=(
            transfer.to_account_id if is_income else transfer.from_account_id
        ),
        is_income=is_income,
    )


def side_legs(transfer: Transfer) -> tuple[TransferLeg, TransferLeg]:
    """Return *transfer*'s ``(expense, income)`` legs, loading nothing.

    The pair as values, each built by :func:`transfer_side_leg`: a leg reads
    its record off its transfer's list for its side only when asked
    (:attr:`TransferLeg.record`), so building the pair costs no query.
    :func:`~._records.transfer_sides` is this pair with both lists loaded in
    ONE statement, for an act that reads them; the status writer builds this
    one for a move that reads none (**ruling#2136**,
    ``transfer_service._status.apply_status_to_all_three``).

    Args:
        transfer: The parent transfer.

    Returns:
        ``(expense leg, income leg)``.
    """
    return (
        transfer_side_leg(transfer, is_income=False),
        transfer_side_leg(transfer, is_income=True),
    )


def held_records(legs: Iterable[TransferLeg]) -> list[EventSide]:
    """Return the records *legs*' sides hold, in the order given, a side holding none skipped.

    The ONE read of what a transfer's sides hold (rule 14): the status
    seam's Transfer arm asks it of the pair an act found -- whether the pair
    holds any (``status_seam._side.sync_side_records``) and, for a ``$0.00``
    close, which records the one removal act takes off the books
    (``_withdraw_sides``) -- and the transfer popover asks it of the same pair
    to say what that close would withdraw
    (``routes/transfers/forms._payment_withdrawal``), so the preview and the
    write read one list.  Each record is read live off its side's list
    (:attr:`TransferLeg.record`).

    Args:
        legs: The sides to read: :func:`side_legs`' pair, or
            :func:`~._records.transfer_sides`' with both lists loaded.

    Returns:
        Each side's record, in the order of *legs*; ``[]`` when none holds one.
    """
    return [leg.record for leg in legs if leg.record is not None]


def was_out_by_then(balance_id: int | None, day: date | None) -> bool:
    """Return whether *day* shows money left before the balance it was said to be still in.

    $200.00 not yet out of the $2,000.00 typed for Jan 14, and the bank's own line then
    dates it Jan 13: the $2,000.00 had already lost it.  A line of Jan 14 itself does not
    say the hour, so what the owner said stands (ruling#6700's rule for a card).

    Args:
        balance_id: The balance the money is said not to be out of yet, or ``None``.
        day: The day its account gives the money, or ``None``.
    """
    if balance_id is None or day is None:
        return False
    # Asked of a record half made, which a flush would show the database as it stands.
    with db.session.no_autoflush:
        named = db.session.get_one(AccountAnchorHistory, balance_id)
    return day < named.observed_on
