"""What one purchase SAYS, and which account that names -- the doors' input.

Split from :mod:`._doors` at task#2930, whose CC tick took that module
past pylint's 1,000-line ceiling: the purchase's content
(:class:`EntryDetails`) and the rule that turns what it says about its money
into an account (:func:`purchase_account_id`) are one value and its one reading,
and neither writes.  The edit door's twin is :func:`tick_edit`
(task#3142): what the CC tick on a recorded purchase asks of it.  What day a card's own
charge was charged on (:func:`charged_on`) is the add door's too, and the edit door asks
what its save leaves of the posting day in one place (:func:`posting_day_update`), a
corrected date's among it (:func:`day_with_a_new_date`, and :func:`day_beneath_its_line`
while a bank line is matched).  :mod:`._doors` reads them all, and nothing here reads back.

Architecture:
  - No Flask imports.
  - Reads the named account and the owner's accounts; never writes.
"""

from dataclasses import dataclass, replace
from datetime import date

from app.enums import CardItemKindEnum, SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.transaction import Transaction
from app.services.balance_at import card_books_open_on, purchase_day_on_a_card
from app.services.card_item import item_kind_of_row
from app.services.entry_service._refusals import (
    _reject_tick_beside_another_account,
)
from app.services.money_moved import Share, put_down
from app.services.movement_account import (
    admitted_purchase_account_id,
    purchase_card,
    the_card,
)
from app.services.settle_day import SettleDay, settle_day_of
from app.services.stated_figure import StatedFigure

#: The card's items whose entries are money its company moves on its own, on the day its
#: statement prints: never a purchase the company may not have taken yet.
_CHARGED_BY_THE_CARD = frozenset({CardItemKindEnum.INTEREST, CardItemKindEnum.FEE})


@dataclass(frozen=True)
class EntryDetails:
    """The content of a purchase entry -- the add-purchase form's inputs.

    The user-supplied fields of a purchase (what was
    bought, how much, when, and which account paid it), bundled so
    ``create_entry`` takes them as one cohesive argument distinct from the
    routing/ownership context (the parent transaction and the acting user).

    Fields:
        figure:      What the purchase cost and WHO WROTE the figure, as one
            :class:`~app.services.stated_figure.StatedFigure` (plan step
            **X-bi-3e-1**, ruling **R-BAL69**): ``typed`` from the add-purchase
            form, ``observed`` from ``statement_match._create._born_purchase``,
            where the bank line IS the figure.  Its amount is SIGNED --
            POSITIVE for a charge and NEGATIVE for a REFUND (ruling
            **bank_import:R-II**).  **It said *Positive* until plan step
            ``bank_import:X-gj-2b-3``, and its own caller contradicted it**:
            the born-purchase builder passes ``-Decimal(str(line.amount))``,
            which for a merchant credit is negative.  What refuses a negative
            is the hand-entry FORM (``EntryCreateSchema``'s ``Range(min=0.01)``),
            where a typed negative is a typo -- not this value, and not the
            table, whose only rule is ``<> 0``
            (:func:`~._refusals._reject_zero_amount`).
        description: Store name or brief note (1--200 chars).
        purchased_on: Date the purchase HAPPENED.  Backdating is ordinary; a
            date after the user's today is refused (ruling R-M, see
            :func:`~._refusals._reject_future_purchase_date`).
        on_card:     Whether the owner ticked CC: the purchase went on a
            credit card, and the door files it ON the card
            (task#2930, ruling#2888), dated ``purchased_on`` there as every
            swipe in flight is.  Which card is
            ``movement_account.the_card``'s: the owner's one card, or the one
            *card_account_id* names when there are two or more.  The edit
            door's tick moves a recorded purchase the same way
            (:func:`tick_edit`).  A tick beside an ``account_id`` other than
            the row's is refused
            (:func:`~._refusals._reject_tick_beside_another_account`): the
            tick and "Paid from" would each say where the money went.
        card_account_id: The card the owner picked beside the tick, or
            ``None``: the form draws the pick only for two or more cards.  A
            pick without the tick is refused
            (:func:`purchase_account_id`).

        settle_day: The day the BANK took the money and HOW that day is
            known (:class:`app.services.settle_day.SettleDay`), when the caller
            already knows it, else ``None`` -- which is the state every
            hand-typed purchase is born in, but for a card's own interest or
            fee, which the door dates by :attr:`purchased_on`
            (:func:`charged_on`).  The one caller that supplies one
            is ``statement_match._create.create_purchase_from_line``, and its
            basis is always ``observed``: the bank line IS why the purchase
            exists.

        account_id: The account the purchase's money MOVED THROUGH (plan step
            ``credit_card:CC-5-2``, ruling **R-CC15**; the movement folds on
            its own account, **R-BAL75**), or ``None`` for its row's -- where
            the row is EXPECTED to be paid from, which is every purchase's
            account until the owner has another account that holds cash, and
            the one every caller but the add-purchase form states.  A
            purchase paid from Savings in a checking envelope names Savings
            here: the envelope's spend grows by the purchase whatever account
            it moved through, checking's fold sees nothing on that day, and
            Savings' fold sees the purchase.  The door gates it against the
            ROW's owner, never the caller (a companion records the purchase
            on the owner's account, ruling **R-CC11**), and admits exactly
            what the two add forms offer -- the row's own account, every
            account of the owner's that holds cash, and their other cards
            (``movement_account.purchase_accounts``; see
            :func:`purchase_account_id`).  A swipe on a card is this field from
            a phone's form and *on_card*, the CC tick, from the popup's.

    **The posting day was deliberately NOT here until plan step
    ``bank_import:X-f6a-3b``, and the premise that kept it out was true only of
    the doors that existed then.**  It read: *the day the bank took the money is
    an observation, and at the moment a purchase is recorded there is nothing to
    have observed.*  That is exactly right for the add-purchase form, and false
    for a purchase created FROM a bank statement line -- there the observation is
    what caused the record to exist, and it is the more reliable of the two days
    (**R-FW**).

    Recording it here rather than through a follow-up :func:`update_entry` is
    the difference between one act and two: between them a purchase the bank
    has already taken would look outstanding, and that state would stay
    committed if anything after the first call refused.
    """

    figure: StatedFigure
    description: str
    purchased_on: date
    on_card: bool = False
    card_account_id: int | None = None
    settle_day: SettleDay | None = None
    account_id: int | None = None


def purchase_account_id(txn: Transaction, details: EntryDetails) -> int:
    """Return the account the new purchase's money moved through, gated.

    Plan step ``credit_card:CC-5-2``, the FIRST door that writes a movement
    onto another account than its row's (ruling **R-BAL76** dropped the key
    that forbade it at ``CC-5-1``).  ``None`` is the row's own account --
    today's behaviour for every caller, and the add-purchase form's when the
    owner has no other account that holds cash (ruling **R-CC34**: the
    picker renders only when there is a choice).

    **The gate itself is**
    :func:`app.services.movement_account.admitted_purchase_account_id`
    **since plan step ``CC-5-3``**: the ONE spelling of which accounts a
    purchase may name (``purchase_accounts``: the row's own, every account of
    the ROW OWNER's that holds cash, and their other cards, which are what the
    two add forms offer; the popup's "Paid from" lists no card, ruling#3227),
    beside the settle verb's in one module.  Its argument -- the owner gate over
    ``txn.user_id`` (ruling **R-CC11**), the 404, the refusals and why the
    books boundary is not asked there -- is that module's docstring; this door's own half is
    the ``None`` arm and the tick's.  The review of this leaf's first cut found the door
    admitting every non-loan account under a docstring that claimed parity
    with the picker; the grid half (the second commit of CC-5-2) made the
    predicate one function rather than two spellings that agreed, and
    ``CC-5-3`` moved it out of this module rather than copy it for the
    second door.

    **A ticked purchase names the owner's card** (task#2930,
    ruling#2888): the card ``movement_account.the_card`` answers, the
    one answer the row's Credit press asks too, against the ROW's owner, so
    a companion's tick files on the owner's card (ruling **R-CC11**).  The
    tick beside a "Paid from" naming another account than the row's is
    refused first: the two controls would each say where the money went.  **A card picked with the
    tick left off is refused too** (the review of task#2930, M4): the pick
    names which card only for a purchase ticked onto one, so alone it says
    two things at once, and filing the purchase on checking would ignore
    what the owner chose.

    Args:
        txn: The parent row, already proven the caller's.
        details: The submission; ``details.account_id``, or the tick and its
            pick, are what is gated.

    Returns:
        The ``budget.accounts.id`` to write onto the purchase.

    Raises:
        NotFoundError: The account, or the picked card, does not exist or is
            not the ROW's owner's.
        ValidationError: The account is archived, or is neither the row's own,
            one that holds cash nor a card; or, ticked, the owner
            has no card, picked an account that is not a card, has two or
            more cards and picked none, or set "Paid from" to another account
            too; or a card is picked with the tick left off.
    """
    _reject_pick_without_tick(
        details.description, details.on_card, details.card_account_id,
    )
    if details.on_card:
        _reject_tick_beside_another_account(
            txn.account_id if details.account_id is None else details.account_id,
            txn.account_id,
        )
        return the_card(
            txn, details.card_account_id,
            what=details.description, again="tick the credit card box",
        ).id
    if details.account_id is None:
        return txn.account_id
    return admitted_purchase_account_id(txn, details.account_id)


def _reject_pick_without_tick(
    what: str, on_card: bool, card_account_id: int | None,
) -> None:
    """Refuse a "Which card" pick posted with the CC tick left off, at either door.

    The review of task#2930 (M4): the pick names which card only for a
    purchase ticked onto one, so alone it says two things at once, and
    filing the purchase where it stands would ignore what the owner chose.
    One sentence for the add door (:func:`purchase_account_id`) and the edit
    door (:func:`tick_edit`).

    Args:
        what: The purchase's description, for the sentence.
        on_card: Whether the tick was posted ticked.
        card_account_id: The card picked, or ``None``.

    Raises:
        ValidationError: When a card is picked and the tick is not.
    """
    if not on_card and card_account_id is not None:
        raise ValidationError(
            f"A card is picked for {what} but the credit card box is not "
            "ticked: tick the box to put it on that card, or set 'Which card' back."
        )


def tick_edit(
    entry: Share, on_card: bool | None, card_account_id: int | None,
) -> int | None:
    """Return the account the edit form's CC tick and its pick MOVE *entry* to.

    task#3142, ruling#2888 ("the tick stays the one control,
    with a pick only for two or more cards"): the tick on a recorded
    purchase says where its money went, as the add form's does, so changing
    it MOVES the purchase.  It reads the purchase as the form drew it
    (``movement_account.purchase_card``), so an untouched Save moves nothing:

    * **on no card, ticked**: onto the card ``movement_account.the_card``
      answers -- the owner's one card, or the one the pick names -- against
      the ROW's owner, so a companion's tick moves it onto the owner's card
      (ruling **R-CC11**).  Its refusals are the add tick's: no card, two or
      more and none picked, a pick that is not the owner's (404) or not a
      card;
    * **on a card, un-ticked**: back to the account its row lives on;
    * **on a card, ticked**: where the pick names another card, onto it; with
      no pick (one card, or an archived card the pick does not offer), it
      stays;
    * **on no card, un-ticked**: it stays -- a purchase "Paid from" another
      account than a card keeps it, the edit form having no "Paid from".

    A pick with the tick off is refused at either door
    (:func:`_reject_pick_without_tick`), except a pick naming the card the
    purchase is ON: the form draws the pick with that card selected, so a
    Save that changed only the tick posts it back.  ``on_card`` absent -- a
    partial update such as the statement matcher's -- asks nothing.

    Args:
        entry: The purchase as recorded.
        on_card: The tick as posted, or ``None`` when not submitted.
        card_account_id: The card picked, or ``None``.

    Returns:
        The account the tick moves the purchase to, through
        ``money_writer.move_account`` -- onto the card, back to its
        row's account, or to another card -- or ``None`` where it stays.

    Raises:
        NotFoundError: The picked card is not an account of the row's owner.
        ValidationError: On the refusals above.
    """
    row, held_on = entry.plan, entry.side.account_id
    card = purchase_card(row, db.session.get(Account, held_on))
    # The pick is drawn with the purchase's own card selected, so a Save that
    # changed only the tick posts that card back: the box untouched, not a
    # pick (``settle_day.submitted_settle_day``'s echo rule, one control over).
    echoed = card is not None and card_account_id == card.id
    _reject_pick_without_tick(
        entry.name, bool(on_card), None if echoed else card_account_id,
    )
    if on_card is None:
        return None
    if not on_card:
        return None if card is None else row.account_id
    if card is not None and (card_account_id is None or echoed):
        return None
    target = the_card(
        row, card_account_id, what=entry.name, again="tick the credit card box",
    )
    return None if target.id == held_on else target.id


def charged_on(txn: Transaction, details: EntryDetails) -> SettleDay | None:
    """Return the posting day the new entry is born with, or ``None`` while it has none.

    The caller's where it states one; and **for interest or a fee under a card's own
    item, the day it was charged** (step#1247's Decision).  A purchase waits on top of
    the balance typed for a card because its company may not have taken it yet
    (ruling#5060).  The company makes these itself, on the day its statement prints, so
    the day the owner gives is the one day there is, and a balance typed on or after it
    holds the charge.  Worked: $819.94 typed on Feb 10, then $19.94 of interest recorded
    for Feb 5: the card owes $819.94, where on top it owed $839.88.

    Args:
        txn: The row the entry is under.
        details: What the entry says.

    Returns:
        The day and how it is known: ``entered``, on the owner's word, where it is the
        charge's own date.
    """
    if details.settle_day is not None:
        return details.settle_day
    if item_kind_of_row(txn) not in _CHARGED_BY_THE_CARD:
        return None
    return SettleDay(day=details.purchased_on, basis=SettledDayBasisEnum.ENTERED)


def _day_its_date_gives(entry: Share, made_on: date) -> SettleDay | None:
    """Return the posting day *entry*'s own date gives it, were that date *made_on*.

    Two entries on a card hold a posting day that is their own date said again: a purchase
    ticked on the card's list, which records the day the card counts it from
    (``balance_at.purchase_day_on_a_card``, task#2958) and says a balance is how it is
    known (``asserted``, step#6891); and a charge the card makes itself, while its posting
    day is the day it was recorded with (:func:`charged_on`).

    Args:
        entry: The entry as stored.
        made_on: The date.

    Returns:
        The day, known as the stored one is; ``None`` for any other entry, whose posting
        day is a fact of its own or has not been seen.
    """
    recorded = settle_day_of(entry.side.bank_day)
    if recorded is None:
        return None
    if recorded.basis is SettledDayBasisEnum.ASSERTED:
        opened_on = card_books_open_on(db.session.get(Account, entry.side.account_id))
        return None if opened_on is None else replace(
            recorded, day=purchase_day_on_a_card(made_on, opened_on),
        )
    if (
        item_kind_of_row(entry.plan) in _CHARGED_BY_THE_CARD
        and recorded == SettleDay(entry.happened.day, SettledDayBasisEnum.ENTERED)
    ):
        return replace(recorded, day=made_on)
    return None


def day_with_a_new_date(
    entry: Share, valid_updates: dict,
) -> SettleDay | None:
    """Return the posting day a corrected date moves *entry* to.

    The posting day such an entry holds is its date said again
    (:func:`_day_its_date_gives`), so a corrected date corrects it too.  A charge
    recorded for Feb 27 and put right to Feb 5 is held by a balance typed on Feb 10
    again.  $800.00 bought and ticked Jan 6, put right to Jan 4, is on the statement
    that closed Jan 5: left posted Jan 6, the payment due Jan 27 asked $0.00
    (finding#3043).

    **Only where the two are still that one day**: a day a bank line showed, one the owner
    typed, and one cleared are each their own, and stay.

    **A tick stays with the day it moves.**  It says which balance typed holds the
    purchase (ruling#5060), whatever its date; without it a balance typed earlier could
    take it in.  A date after that balance's day is one it cannot hold, so none is
    moved there, and the door refuses the date beside the day the tick recorded
    (``_refusals._reject_settled_before_purchase``).

    Args:
        entry: The entry as stored.
        valid_updates: The submission, already narrowed to updatable fields.

    Returns:
        The day the save moves it to; ``None`` where it moves none.
    """
    made_on = valid_updates.get("purchased_on", entry.happened.day)
    recorded = settle_day_of(entry.side.bank_day)
    given = _day_its_date_gives(entry, made_on)
    if (
        made_on == entry.happened.day
        or given is None
        or valid_updates.get("settle_day", recorded) != recorded
    ):
        return None
    if entry.side.balance_id is not None and given.day > db.session.get(
        AccountAnchorHistory, entry.side.balance_id,
    ).observed_on:
        return None
    return given


def day_beneath_its_line(entry_id: int, made_on: date) -> SettleDay | None:
    """Return the posting day a corrected date moves a purchase to, beneath its bank line.

    :func:`day_with_a_new_date` asked of the purchase as it was put down
    (``money_moved.put_down``).  While a line is matched the line's day is shown, and undoing
    the match shows this one: $800.00 bought and ticked Jan 6, matched, and put right to
    Jan 4, is on the statement that closed Jan 5 with the match undone too (step#7253).

    Args:
        entry_id: The purchase, proven the owner's.
        made_on: The day it is now said to be bought.

    Returns:
        The day, or ``None`` where the date moves none.
    """
    return day_with_a_new_date(put_down(entry_id), {"purchased_on": made_on})


def posting_day_update(
    entry: Share, valid_updates: dict, *, moves: bool,
) -> "dict[str, SettleDay | None]":
    """Return what a save's other changes make of *entry*'s posting day, as an update.

    Two of them do: the CC tick's move to another account
    (:func:`settle_day_after_move`), and a corrected date on an entry whose posting day
    is that date said again (:func:`day_with_a_new_date`).

    Args:
        entry: The entry as stored.
        valid_updates: The submission, already narrowed to updatable fields.
        moves: Whether the save moves the entry to another account.

    Returns:
        ``{"settle_day": ...}``, the pair or ``None`` for no day; empty where they leave
        the day to what the submission says of it.
    """
    if moves:
        return {"settle_day": settle_day_after_move(entry, valid_updates)}
    corrected = day_with_a_new_date(entry, valid_updates)
    return {} if corrected is None else {"settle_day": corrected}


def settle_day_after_move(
    entry: Share, valid_updates: dict,
) -> SettleDay | None:
    """Return the posting day a purchase the CC tick MOVES ends the save with.

    Decided under R-BAL207 at task#3142 (an edge of a path not yet
    released): **a posting day the save did not move is the OLD account's,
    and the move voids it**.  It records the day that account's bank took the
    money, so it is no fact about the new account, whatever its basis: a day
    a checking statement's line was observed on, or a checking true-up
    bounded, says nothing of when the card took it.  Kept, it would date the
    purchase on the card by checking's day, where a purchase on a card counts
    from the day it was bought, marked or not (ruling#2926, task#2958):
    bought Jan 4 and taken from checking Jan 6, a Visa closing on the 5th
    would carry it on the Feb 5 statement, due Feb 27, not Jan 27's.  Voided,
    it is in flight on the new account from its own date, as every purchase
    put there is, until that account's statement shows it.  A day the save
    DID move is the owner's word for the new account, typed in the same Save,
    and is kept: the books boundary grades it there
    (``money_writer.move_account``).  Read by the edit door
    (``_doors.update_entry``, through :func:`posting_day_update`) before its two day
    rules, so they are checked on the day the save leaves.

    The edit form posts its Posted box on every Save, prefilled, so a day
    equal to the stored one is the box coming back untouched
    (``settle_day.submitted_settle_day``'s echo rule), not a restatement.

    Args:
        entry: The purchase as stored.
        valid_updates: The submission, already narrowed to updatable fields.

    Returns:
        The day the save typed, where it moved one; else ``None``.
    """
    if "settle_day" not in valid_updates:
        return None
    typed, recorded = valid_updates["settle_day"], entry.side.bank_day
    if typed is None or (recorded is not None and typed.day == recorded.civil):
        return None
    return typed
