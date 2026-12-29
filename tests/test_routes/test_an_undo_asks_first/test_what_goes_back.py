"""What the question before an undo says of an item recorded before its match.

It reads as he entered it (step#7253, ruling#7558): its amount, what he did and the day, and
what of the bank's line said otherwise.  Each case stages one item and reads its row.

The figures are made up.  Days are counted from the seeded paycheck's first day.
"""

from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum
from app.services.statement_match import RowKind, accept_match
from tests._card_items import charged_under, redeemed_by_hand
from tests._events import bought, event, match_on, paid, purchases_of, shown, transferred
from tests._made_transfers import a_card, a_savings
from tests._match_submission import a_submission
from tests._plans import a_plan, day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_transfer
from tests.test_routes._undo_a_match import BACK, THE_SAME, ask_to_undo, said_day


@pytest.mark.parametrize("is_income, verb", [(False, "paid"), (True, "received")])
def test_a_payment_the_line_agrees_with(auth_client, seed_user, is_income, verb):
    """$115.00 of day 3 on a line of the same: nothing in it changes."""
    payment = paid(
        a_plan(seed_user, "Dues", "115.00", is_income=is_income), on=day_of(seed_user, 3),
    )
    moved = "115.00" if is_income else "-115.00"
    match = shown(payment, Decimal(moved), day_of(seed_user, 3))

    asked = ask_to_undo(auth_client, match)

    day = said_day(seed_user, 3)
    assert asked.title == "Undo this match?"
    assert asked.lines == [
        (day, "$115.00" if is_income else "-$115.00", "THE BANK'S WORDS"),
    ]
    assert asked.groups == {BACK: [("Dues", f"$115.00, {verb} {day}", THE_SAME)]}
    assert (asked.button, asked.is_danger) == ("Undo the match", False)


@pytest.mark.parametrize("amount, on, says", [
    ("-120.00", 3, "The bank's line says $120.00."),
    ("-115.00", 5, "The bank's line says {5}."),
    ("-120.00", 5, "The bank's line says $120.00 on {5}."),
])
def test_only_what_the_line_says_otherwise_is_told(auth_client, seed_user, amount, on, says):
    """$115.00 of day 3, on a line of another amount, another day, or both."""
    payment = paid(a_plan(seed_user, "Dues", "115.00"), on=day_of(seed_user, 3))
    apart = Decimal(amount) + Decimal("115.00")
    match = shown(payment, Decimal(amount), day_of(seed_user, on), difference=apart or None)

    assert ask_to_undo(auth_client, match).groups == {BACK: [(
        "Dues", f"$115.00, paid {said_day(seed_user, 3)}",
        says.replace("{5}", said_day(seed_user, 5)),
    )]}


@pytest.mark.parametrize("amount, verb", [("20.00", "bought"), ("-8.00", "refunded")])
def test_a_purchase_the_bank_had_not_taken(auth_client, seed_user, amount, verb):
    """$20.00 of day 1, or $8.00 given back, on a line of day 3: it waits to be posted again."""
    purchase = bought(
        a_plan(seed_user, "Groceries", "200.00", is_envelope=True), Decimal(amount),
        day_of(seed_user, 1), description="Kroger",
    )
    match = shown(purchase, -Decimal(amount), day_of(seed_user, 3))

    said = {"20.00": "$20.00", "-8.00": "-$8.00"}[amount]
    assert ask_to_undo(auth_client, match).groups == {BACK: [(
        "Groceries: Kroger", f"{said}, {verb} {said_day(seed_user, 1)}",
        f"Not posted yet. The bank's line says {said_day(seed_user, 3)}.",
    )]}


def test_a_purchase_he_gave_a_bank_day(auth_client, seed_user):
    """$20.00 of day 1 he said posted on day 2, on a line of day 3."""
    purchase = bought(
        a_plan(seed_user, "Groceries", "200.00", is_envelope=True), Decimal("20.00"),
        day_of(seed_user, 1), bank_day=day_of(seed_user, 2), description="Kroger",
    )
    match = shown(purchase, Decimal("-20.00"), day_of(seed_user, 3))

    assert ask_to_undo(auth_client, match).groups == {BACK: [(
        "Groceries: Kroger",
        f"$20.00, bought {said_day(seed_user, 1)}, posted {said_day(seed_user, 2)}",
        f"The bank's line says {said_day(seed_user, 3)}.",
    )]}


def test_only_the_day_it_was_bought_differs(auth_client, seed_user):
    """$20.00 he said he bought and saw post on day 5, on two lines, of days 3 and 5.

    It cannot have been bought after the first of them, so its page says day 3.
    """
    purchase = bought(
        a_plan(seed_user, "Groceries", "200.00", is_envelope=True), Decimal("20.00"),
        day_of(seed_user, 5), bank_day=day_of(seed_user, 5), description="Kroger",
    )
    statement = an_import(seed_user)
    lines = [
        a_bank_line(seed_user, statement, amount=amount, posted_on=day_of(seed_user, on))
        for amount, on in (("-12.00", 3), ("-8.00", 5))
    ]
    scope = a_scope(seed_user)
    accept_match(a_submission(scope, lines=lines, entries=[purchase]), scope)

    entered = said_day(seed_user, 5)
    assert ask_to_undo(auth_client, match_on(lines[0].id)).groups == {BACK: [(
        "Groceries: Kroger", f"$20.00, bought {entered}, posted {entered}",
        f"The bank's lines say it was bought {said_day(seed_user, 3)}.",
    )]}


def test_one_side_of_a_transfer(auth_client, seed_user):
    """$50.00 he said moved on day 3, on checking's line of day 5."""
    transfer = create_transfer(
        seed_user, seed_user["account"], a_savings(seed_user), seed_user["bootstrap_period"],
        Decimal("50.00"),
    )
    transferred(transfer, on=day_of(seed_user, 3))
    match = shown(
        transfer, Decimal("-50.00"), day_of(seed_user, 5), account=seed_user["account"],
    )

    assert ask_to_undo(auth_client, match).groups == {BACK: [(
        "Transfer to Rainy Day", f"$50.00, moved {said_day(seed_user, 3)}",
        f"The bank's line says {said_day(seed_user, 5)}.",
    )]}


@pytest.mark.parametrize("kind, amount", [
    (CardItemKindEnum.INTEREST, "19.94"), (CardItemKindEnum.FEE, "29.00"),
])
def test_a_cards_own_charge(auth_client, seed_user, kind, amount):
    """Interest or a fee he put on the card's list, on the card's line two days later.

    The card's list counts a charge from the day it was made, so it is posted that day.
    """
    [charge] = purchases_of(charged_under(
        seed_user, [seed_user["bootstrap_period"]], a_card(seed_user), kind,
        (amount, day_of(seed_user, 3), None),
    ))
    match = shown(charge, -Decimal(amount), day_of(seed_user, 5))

    [(_, said, why)] = ask_to_undo(auth_client, match).groups[BACK]

    made = said_day(seed_user, 3)
    assert said == f"${amount}, charged {made}, posted {made}"
    assert why == f"The bank's line says {said_day(seed_user, 5)}."


def test_a_cards_cash_back(auth_client, seed_user):
    """$12.00 he redeemed on day 3, on the card's line two days later."""
    card = a_card(seed_user)
    redeemed = redeemed_by_hand(seed_user, card, "12.00", on=day_of(seed_user, 3))
    match = shown(
        event(redeemed.side.id), Decimal("12.00"), day_of(seed_user, 5), account=card,
    )

    [(_, said, why)] = ask_to_undo(auth_client, match).groups[BACK]

    assert said == f"-$12.00, received {said_day(seed_user, 3)}"
    assert why == f"Not posted yet. The bank's line says {said_day(seed_user, 5)}."


def test_its_share_of_a_line_two_bills_are_on(auth_client, seed_user):
    """Two $100.00 bills paid on day 0, on one line of $205.00: Water takes the $5.00.

    Gas is $100.00 on that line as it was, so nothing is said of its amount.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-205.00", posted_on=day_of(seed_user, 2),
    )
    bills = [a_plan(seed_user, name, "100.00") for name in ("Gas", "Water")]
    [_, water] = [paid(bill, on=day_of(seed_user, 0)) for bill in bills]
    scope = a_scope(seed_user)
    accept_match(a_submission(
        scope, lines=[line], transactions=bills, residual=Decimal("-5.00"),
        attributed=(RowKind.SETTLEMENT, water),
    ), scope)

    asked = ask_to_undo(auth_client, match_on(line.id))

    entered, shown_on = said_day(seed_user, 0), said_day(seed_user, 2)
    assert asked.groups == {BACK: [
        ("Gas", f"$100.00, paid {entered}", f"The bank's line says {shown_on}."),
        (
            "Water", f"$100.00, paid {entered}",
            f"Its share of the bank's line is $105.00, on {shown_on}.",
        ),
    ]}
