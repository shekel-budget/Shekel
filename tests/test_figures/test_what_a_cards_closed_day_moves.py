"""What step#7917's module says a reading becomes once a card's day goes by its bank's file.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up reading of the version
before, on January 24, 2026.  $0.00 was typed for the card on Jan 20 at noon, a $30.00 bill posted
that evening, and the file of Jan 24 shows it: so the card owes $30.00 more from Jan 20 on.  Its
next payment asked $45.00 on Jan 30, and asks $75.00.  Paychecks begin Jan 2, 16 and 30.
"""

import json
from decimal import Decimal

import pytest

from app.extensions import db
from tests._card_files import answered, feb, jan, visa_with_files
from tests._card_payments import (
    cancel_payment_due, one_off_payment, payday_payoff, payment_due, settle_payment,
)
from tests._empty import EMPTY_DICT
from tests._events import unmatched
from tests._held_clock import held_at
from tests.test_figures._expecting import MODULES, amounts, expect

_SAYS = MODULES / "a_cards_day_goes_by_its_banks_file.py"
_TODAY = jan(24)
_GONE = "not there"
_CALENDAR = "page/analytics/calendar"


@pytest.fixture(name="held", autouse=True)
def _held():
    """The day the reading is of, for the records made and for the module."""
    with held_at(_TODAY):
        yield


@pytest.fixture(name="visa")
def _visa(seed_user, seed_periods):
    """The card, which owes nothing when its books open."""
    return visa_with_files(seed_user, seed_periods)


def _put_right(card, more, less="-30.00", on=jan(20)):
    """The two lines of what a balance typed for *on* put the card's books right by."""
    return {
        f"line/linked-Liability-{card}/{on}/no-paycheck": more,
        f"line/anchor_equity-Equity-{card}/{on}/no-paycheck": less,
    }


@pytest.fixture(name="read")
def _read(visa):
    """What every reading has: the card's paychecks, its bank's figure and its $30.00 put right."""
    card = visa.card.id
    return {
        **_put_right(card, "30.00"),
        **{f"cash/{card}/paycheck-end/{end}": "0.00" for end in (jan(15), jan(29), feb(12))},
        **{f"paycheck/{card}/{payday}/net": "0.00" for payday in (jan(2), jan(16), jan(30))},
        f"bank/{card}/{jan(20)}/bank_balance": "-30.00",
    }


@pytest.fixture(name="payment")
def _payment(visa, seed_user):
    """Jan 30's payment of everything owed, the card's next one: the two before it are off."""
    payoff = payday_payoff(seed_user, visa.card)
    for payday in (jan(2), jan(16)):
        cancel_payment_due(payoff, payday)
    return payment_due(payoff, jan(30))


def _said(tmp_path, figures):
    """What the module makes of *figures*: each one that is not as it was."""
    done, written = expect(tmp_path, _SAYS.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    became = json.loads(written.read_text(encoding="utf-8"))
    return {
        name: became.get(name, _GONE) for name in {**figures, **became}
        if became.get(name) != figures.get(name)
    }


def _beside_the_bank(card, day, **said):
    """What the reading says of one day of the card beside its bank, nothing where not said."""
    nothing = dict.fromkeys((
        "bank_lines", "recorded", "waiting", "early", "caught_up", "residue", "asserted",
        "bank_balance", "app_balance", "gap", "off_by", "waiting_through",
    ), "0.00")
    return {f"bank/{card}/{day}/{of}": amount for of, amount in {**nothing, **said}.items()}


def _asks(payment, checking, card, amount):
    """What the reading says of the payment: what it takes from checking and gives the card."""
    return {
        f"plan/transfer-{payment.id}-on-{account}/{of}": said
        for account, held in ((checking, f"-{amount}"), (card, amount))
        for of, said in (("budgeted", amount), ("counts", amount), ("held", held))
    }


def test_the_card_owes_the_banks_figure_from_that_day(visa, read, tmp_path):
    """$30.00 more from Jan 20 on, asked about on any day, and nothing is put right any more.

    The typed $0.00 took $30.00 off a ledger that said $30.00.  The bank's figure takes nothing
    off, so the correction's two lines go, and the card is its bank's to the cent each day.  The
    balance sheet owes $30.00 more, and what the correction was worth is gone from it.
    """
    visa.types_0_and_30_posts_that_evening()
    card = visa.card.id
    of, owed = f"bank/{card}", f"linked-Liability-{card}"
    owned = f"anchor_equity-Equity-{card}"
    apart = {"app_balance": "0.00", "bank_balance": "-30.00", "gap": "30.00", "off_by": "30.00"}

    assert _said(tmp_path, {
        **read,
        **dict.fromkeys((
            f"balance/{card}/{jan(19)}", f"balance/{card}/{jan(20)}",
            f"cash/{card}/each-day/{_TODAY}",
            f"past/{card}/{jan(18)}/next-day", f"past/{card}/{jan(19)}/next-day",
            f"past/{card}/{jan(10)}/paycheck-end", f"past/{card}/{jan(17)}/paycheck-end",
            f"past/{card}/{jan(10)}/today", f"card/{card}/owes/{jan(19)}",
            f"card/{card}/owes/{jan(20)}",
        ), "0.00"),
        **_beside_the_bank(card, jan(19)),
        **_beside_the_bank(card, jan(20), bank_lines="-30.00", recorded="-30.00",
                           asserted="30.00", **apart),
        **_beside_the_bank(card, jan(21), **apart),
        **{f"{of}/in-all/{total}": "30.00"
           for total in ("asserted_total", "asserted_gross", "standing_gap")},
        f"{of}/in-all/constant_offset": "None",
        f"sheet/{jan(10)}/liabilities/{owed}": "5.00",
        f"sheet/{jan(10)}/liabilities/{owed}/called": "Visa",
        f"sheet/{jan(20)}/liabilities/total": "100.00", f"sheet/{jan(20)}/equity/total": "900.00",
        f"sheet/{jan(20)}/equity/{owned}": "30.00",
        f"sheet/{jan(20)}/equity/{owned}/called": "Visa -- Opening",
    }) == {
        f"balance/{card}/{jan(20)}": "-30.00", f"cash/{card}/each-day/{_TODAY}": "-30.00",
        f"cash/{card}/paycheck-end/{jan(29)}": "-30.00",
        f"cash/{card}/paycheck-end/{feb(12)}": "-30.00",
        f"past/{card}/{jan(19)}/next-day": "-30.00",
        f"past/{card}/{jan(17)}/paycheck-end": "-30.00", f"past/{card}/{jan(10)}/today": "-30.00",
        f"card/{card}/owes/{jan(20)}": "30.00",
        **{f"{of}/{day}/app_balance": "-30.00" for day in (jan(20), jan(21))},
        **{f"{of}/{day}/{figure}": "0.00"
           for day in (jan(20), jan(21)) for figure in ("gap", "off_by")},
        f"{of}/{jan(20)}/asserted": "0.00",
        **{f"{of}/in-all/{total}": "0.00" for total in (
            "asserted_total", "asserted_gross", "standing_gap", "constant_offset")},
        **_put_right(card, _GONE, _GONE),
        f"sheet/{jan(20)}/liabilities/{owed}": "30.00",
        f"sheet/{jan(20)}/liabilities/{owed}/called": "Visa",
        f"sheet/{jan(20)}/liabilities/total": "130.00", f"sheet/{jan(20)}/equity/total": "870.00",
        f"sheet/{jan(20)}/equity/{owned}": _GONE, f"sheet/{jan(20)}/equity/{owned}/called": _GONE,
    }


def test_its_payment_asks_what_is_owed_and_checking_has_less(
    visa, seed_user, payment, read, tmp_path,
):
    """$75.00 on Jan 30 where it asked $45.00: checking has $925.00 after it, and had $955.00.

    The card owes nothing from Jan 30 on, as before.  Its paycheck of Jan 16 took in no $30.00 of
    its typed balance now: it began at 0.00, its bills of 75.00 left it at -75.00, and the
    correction had put it at -45.00.  A payment of $50.00 on the 28th is $50.00, as it was.
    """
    visa.types_0_and_30_posts_that_evening()
    extra = one_off_payment(seed_user, visa.card, visa.periods[1], "50.00", jan(28))
    card, checking = visa.card.id, seed_user["account"].id
    on_checking, on_card = (f"transfer-{payment.id}-on-{one}" for one in (checking, card))
    of, paid = f"paycheck/{card}/{jan(16)}", f"paycheck/{card}/{jan(30)}"
    pays = f"paycheck/{checking}/{jan(30)}"

    assert _said(tmp_path, {
        **read, **_asks(payment, checking, card, "45.00"),
        **_asks(extra, checking, card, "50.00"),
        f"cell/{checking}/{jan(30)}/{on_checking}/says": "Visa: $45.00 -- Projected",
        f"cell/{card}/{jan(30)}/{on_card}/shows": "$45",
        f"cash/{card}/paycheck-end/{jan(29)}": "-45.00",
        f"cash/{checking}/each-day/{jan(29)}": "1000.00",
        f"cash/{checking}/each-day/{jan(30)}": "955.00",
        f"past/{checking}/{jan(28)}/next-day": "1000.00",
        f"past/{checking}/{jan(20)}/last-saved": "955.00",
        f"{of}/net": "-75.00", f"{of}/book_vs_bank": "30.00", f"{of}/balance": "-45.00",
        f"{of}/period_timing": "0.00",
        f"{paid}/income": "45.00", f"{paid}/net": "45.00", f"{paid}/balance": "0.00",
        f"{paid}/period_timing": "0.00",
        f"{pays}/expense": "45.00", f"{pays}/net": "-45.00", f"{pays}/balance": "955.00",
        f"{pays}/period_timing": "0.00",
    }) == {
        **_put_right(card, _GONE, _GONE), **_asks(payment, checking, card, "75.00"),
        f"cell/{checking}/{jan(30)}/{on_checking}/says": "Visa: $75.00 -- Projected",
        f"cell/{card}/{jan(30)}/{on_card}/shows": "$75",
        f"cash/{card}/paycheck-end/{jan(29)}": "-75.00",
        f"cash/{checking}/each-day/{jan(30)}": "925.00",
        f"past/{checking}/{jan(20)}/last-saved": "925.00",
        f"{of}/book_vs_bank": "0.00", f"{of}/balance": "-75.00",
        f"{paid}/income": "75.00", f"{paid}/net": "75.00",
        f"{pays}/expense": "75.00", f"{pays}/net": "-75.00", f"{pays}/balance": "925.00",
    }


def test_one_still_unpaid_after_its_day_leaves_the_next(
    visa, seed_user, payment, read, tmp_path,
):
    """On Jan 31 the payment of the 30th is listed unpaid, and leaves checking on February 1.

    So both accounts are as the version before has them but for the $30.00: the card owes $75.00
    on Jan 31.  It is counted in what its latest statement was paid with, due February 2.
    """
    visa.types_0_and_30_posts_that_evening()
    card, checking = visa.card.id, seed_user["account"].id
    listed, latest = f"outstanding/{checking}", f"card/{card}/latest"

    with held_at(jan(31)):
        said = _said(tmp_path, {
            **read, **_asks(payment, checking, card, "45.00"),
            f"cash/{card}/each-day/{jan(31)}": "-45.00", f"cash/{card}/each-day/{feb(1)}": "0.00",
            f"cash/{checking}/each-day/{jan(31)}": "1000.00",
            f"cash/{checking}/each-day/{feb(1)}": "955.00",
            f"{listed}/transfer-{payment.id}-on-{checking}/settle/amount": "45.00",
            f"{listed}/settles/PAYMENT/total": "145.00",
            f"{latest}/closes": str(jan(5)), f"{latest}/due_on": str(feb(2)),
            f"{latest}/paid_with/payments": "45.00",
        })

    assert said == {
        **_put_right(card, _GONE, _GONE), **_asks(payment, checking, card, "75.00"),
        f"paycheck/{card}/{jan(30)}/net": "30.00",
        f"cash/{card}/paycheck-end/{jan(29)}": "-30.00",
        f"cash/{card}/each-day/{jan(31)}": "-75.00",
        f"cash/{checking}/each-day/{feb(1)}": "925.00",
        f"{listed}/transfer-{payment.id}-on-{checking}/settle/amount": "75.00",
        f"{listed}/settles/PAYMENT/total": "175.00",
        f"{latest}/paid_with/payments": "75.00",
    }


@pytest.fixture(name="paid")
def _paid(visa, seed_user):
    """On Jan 31, the payment of the 30th is Paid, and Feb 13's is the card's next."""
    visa.types_0_and_30_posts_that_evening()
    payoff = payday_payoff(seed_user, visa.card)
    for payday in (jan(2), jan(16)):
        cancel_payment_due(payoff, payday)
    with held_at(jan(31)):
        settle_payment(payment_due(payoff, jan(30)), jan(30))
        yield payment_due(payoff, jan(30)), payment_due(payoff, feb(13))


@pytest.mark.parametrize("says", [
    # What the bank had is what was paid, so there is no estimate to say beside it.
    ("75.00", ("$75.00 (est: $45.00)", "$45 $75", "45.00, 75.00", "45.00, 75.00, 45.00"),
     ("$75.00", "$75", "75.00", "75.00, 75.00")),
    ("70.00", ("$70.00 (est: $45.00)", "$45 $70", "45.00, 70.00", "45.00, 70.00, 45.00"),
     ("$70.00 (est: $75.00)", "$75 $70", "75.00, 70.00", "75.00, 70.00, 75.00")),
])
def test_a_payment_already_paid_says_what_it_would_have_asked(paid, read, tmp_path, says):
    """It asked $45.00, and would have asked $75.00: what was paid of it stays what was paid.

    So its cell and its windows say the one beside the other, and the $30.00 is the next one's to
    ask: $60.00 where it asked $30.00.
    """
    [payment, after], (sent, was, now) = paid, says
    card, checking = payment.to_account_id, payment.from_account_id
    its, page = f"transfer-{payment.id}", "page/transfers"
    cell = f"cell/{checking}/{jan(30)}/{its}-on-{checking}"

    def reading(asked, said):
        """What the reading says of it where it asks *asked*."""
        text, shows, drawn, form = said
        return {
            **{f"plan/{its}-on-{account}/budgeted": asked for account in (checking, card)},
            f"{cell}/says": f"Visa: {text} -- Paid", f"{cell}/shows": f"{shows} \N{CHECK MARK}",
            f"{page}/cell/{its}": amounts(sent, *([] if asked == sent else [asked]), drawn),
            f"{page}/quick-edit/{its}": amounts(asked, asked),
            f"{page}/{its}/full-edit": amounts(sent, form),
        }

    assert _said(tmp_path, {
        **read, **reading("45.00", was),
        **{f"plan/{its}-on-{account}/counts": sent for account in (checking, card)},
        **_asks(after, checking, card, "30.00"), f"cash/{checking}/each-day/{jan(31)}": "925.00",
    }) == {
        **_asks(after, checking, card, "60.00"),
        **_put_right(card, _GONE, _GONE), f"cash/{card}/paycheck-end/{jan(29)}": "-30.00",
        f"cash/{card}/paycheck-end/{feb(12)}": "-30.00", **reading("75.00", now),
    }


def test_what_is_owed_since_a_payment_is_the_next_ones_to_pay(paid, read, tmp_path):
    """$75.00 paid of the bank's $75.00, and $40.00 bought since: $40.00 is owed, and was $10.00.

    The version before had the card $30.00 in credit after the payment.  Its limit is $1,000.00.
    The next payment, of Feb 13, asks the $40.00.  And nothing typed as owed today is what the
    records say now, with the $40.00 no bank has shown yet said last; it was the payment's
    question before, since the records still owed.
    """
    _, payment = paid
    card, checking = payment.to_account_id, payment.from_account_id
    of, page = f"card/{card}", f"page/accounts/{card}"
    asks = f"{page}/anchor-difference/typed-0.00"

    def reading(owed, left, percent):
        """What the reading says where *owed* is owed."""
        return {
            **_asks(payment, checking, card, owed), f"cash/{card}/each-day/{jan(31)}": f"-{owed}",
            f"{of}/owed": owed, f"{of}/credit_used/owed": owed, f"{of}/credit_used/left": left,
            f"{of}/credit_used/percent": percent, f"{of}/pays_it/amount": owed,
            f"{page}/card/balance-hero": amounts(owed, left),
        }

    said = _said(tmp_path, {
        **read, **reading("10.00", "990.00", "1.00"), asks: "no amount",
        f"bank/{card}/in-all/waiting_total": "-40.00",
        f"{of}/owed_on": str(jan(31)), f"{of}/credit_used/limit": "1000.00",
        f"{of}/pays_it/dated_on": str(feb(13)),
    })

    assert said == {
        **_put_right(card, _GONE, _GONE), **reading("40.00", "960.00", "4.00"),
        f"cash/{card}/paycheck-end/{jan(29)}": "-30.00",
        f"cash/{card}/paycheck-end/{feb(12)}": "-30.00",
        asks: "0.00, 0.00, 0.00, 40.00",
    }


@pytest.mark.usefixtures("payment")
def test_a_balance_typed_since_stands_until_its_own_day_is_closed(
    visa, seed_user, read, tmp_path,
):
    """$80.00 typed on Jan 24, the file's last day: the card owes it, as it did, from that day.

    So the payment asks what it did, and checking holds what it did.  Jan 24's correction was
    -35.00, off a ledger of $45.00, and is -5.00 off one of $75.00: the history says $35.00 and
    $5.00 more owed.  Beside the bank, which has no balance for Jan 24, only what Jan 20 put right
    is counted, and it is 30.00 no more.
    """
    visa.types_0_and_30_posts_that_evening()
    visa.types("80.00", _TODAY)
    card = visa.card.id
    bank, page = f"bank/{card}", f"page/accounts/{card}"
    of_none = dict.fromkeys(("bank_lines", "residue", "bank_balance", "gap", "off_by"), "None")
    before = "0.00, 0.00, 0.00"

    assert _said(tmp_path, {
        **read,
        f"cash/{card}/each-day/{jan(23)}": "-45.00", f"cash/{card}/each-day/{_TODAY}": "-80.00",
        f"cash/{seed_user['account'].id}/each-day/{jan(30)}": "920.00",
        **_put_right(card, "-35.00", "35.00", on=_TODAY),
        **_beside_the_bank(card, jan(20), bank_lines="-30.00", recorded="-30.00", asserted="30.00",
                           bank_balance="-30.00", gap="30.00", off_by="30.00"),
        **_beside_the_bank(card, _TODAY, asserted="-35.00", app_balance="-80.00",
                           waiting_through="-12.00", **of_none),
        **{f"{bank}/in-all/{total}": "30.00"
           for total in ("asserted_total", "asserted_gross", "standing_gap")},
        f"{page}/balance-history": amounts("80.00, 45.00, 35.00, 0.00, 30.00, -30.00", before),
        f"{page}/statements/agreement": amounts(
            "30.00, 30.00, 30.00", "-30.00, -30.00, 30.00, -30.00, 0.00, 30.00",
            "0.00, -35.00, -80.00",
        ),
    }) == {
        f"cash/{card}/each-day/{jan(23)}": "-75.00", **_put_right(card, _GONE, _GONE),
        **_put_right(card, "-5.00", "5.00", on=_TODAY),
        f"{bank}/{jan(20)}/app_balance": "-30.00",
        **{f"{bank}/{jan(20)}/{of}": "0.00" for of in ("asserted", "gap", "off_by")},
        f"{bank}/{_TODAY}/asserted": "-5.00",
        **{f"{bank}/in-all/{total}": "0.00" for total in (
            "asserted_total", "asserted_gross", "standing_gap", "constant_offset")},
        f"{page}/balance-history": amounts(
            "80.00, 75.00, 5.00, 0.00, 30.00, 30.00, 0.00", before,
        ),
        f"{page}/statements/agreement": amounts(
            "0.00, 0.00, 0.00", "-30.00, -30.00, -30.00, -30.00, 0.00", "0.00, -5.00, -80.00",
        ),
    }


def test_money_back_that_evening_explains_the_next_balance(visa, read, tmp_path):
    """$30.00 typed on Jan 20 and given back that evening, and $0.00 typed on Jan 24.

    The version before had $30.00 owed on the 24th, $30.00 more than was typed, and nothing to
    explain it.  By the bank the card owes nothing from Jan 20, so there is nothing to explain.
    """
    [refund] = visa.buys(("-30.00", jan(20)))
    visa.types("30.00", jan(20))
    [line] = visa.file("0.00", (jan(20), "30.00"), through=_TODAY)
    answered(line, refund)
    visa.types("0.00", _TODAY)
    card = visa.card.id
    of = f"card/{card}/unexplained"
    said = {f"{of}/by": "30.00", f"{of}/on": str(_TODAY), f"{of}/asks/{jan(30)}": "30.00"}

    assert _said(tmp_path, {
        **read, f"bank/{card}/{jan(20)}/bank_balance": "0.00",
        **_put_right(card, "-60.00", "60.00"), **_put_right(card, "30.00", on=_TODAY), **said,
    }) == {
        **_put_right(card, "-30.00", "30.00"), **_put_right(card, _GONE, _GONE, on=_TODAY),
        **dict.fromkeys(said, _GONE), of: "None",
    }


@pytest.mark.parametrize("why", ["its line is nobody's", "no line explains what was typed"])
def test_a_day_that_goes_by_what_was_typed_moves_nothing(visa, read, tmp_path, why):
    """The day's line is not matched; or $10.00 was typed after, and the files end too soon.

    $10.00 typed and $30.00 held is $20.00 apart, and the one line of the day is $30.00.
    """
    if why == "its line is nobody's":
        unmatched(visa.types_0_and_30_posts_that_evening())
        db.session.commit()
    else:
        visa.types_0_and_30_posts_that_evening(then_types="10.00")

    assert _said(tmp_path, {
        **read, f"cash/{visa.card.id}/each-day/{_TODAY}": "0.00",
        f"page/accounts/{visa.card.id}/balance-history": "0.00, 30.00, 30.00, 0.00",
    }) == EMPTY_DICT


def test_the_cards_pages_say_the_banks_figure(visa, read, tmp_path):
    """Its history has the bank's $30.00 beside the $0.00 typed, and the box about it goes.

    The line of what it owes, drawn as it is and with no sign, is $0.00 and $45.00 and becomes
    $30.00 and $75.00.  Beside its bank, Jan 20 was $30.00 apart and is nothing apart, with no
    correction to name; and its Reconcile page has one figure to say where it had three.
    """
    visa.types_0_and_30_posts_that_evening()
    card = visa.card.id
    of, bank = f"page/accounts/{card}", f"bank/{card}"
    # The one typed before it, and what the card's books opened with, stay as they are.
    before = "0.00, 0.00, 0.00, 9.00"
    box, history = "0.00, 0.00, 30.00, 30.00", amounts("0.00, 30.00, -30.00", before)
    told = amounts("0.00, 30.00, 30.00, 0.00", before)

    said = _said(tmp_path, {
        **read,
        f"card/{card}/owes/{jan(20)}": "0.00", f"card/{card}/owes/{jan(22)}": "45.00",
        **_beside_the_bank(
            card, jan(20), bank_lines="-30.00", recorded="-30.00", asserted="30.00",
            app_balance="0.00", bank_balance="-30.00", gap="18.00", off_by="30.00",
            waiting_through="-12.00",
        ),
        **{f"{bank}/in-all/{total}": "30.00"
           for total in ("asserted_total", "asserted_gross", "standing_gap")},
        f"{of}/outstanding-difference": box, f"{of}/balance-history": history,
        f"{of}/anchor-display": "0.00, 0.00",
        f"{of}/card/band": "7.00, 0.00, 45.00, 5.00, 0.00, 45.00, 6.00",
        f"{of}/card": amounts("7.00, 0.00, 45.00, 5.00, 0.00, 45.00, 6.00", box, history),
        f"{of}/statements/agreement":
            "1.00, 30.00, 30.00, 30.00, 2.00, -30.00, -30.00, 30.00, -30.00, 0.00, 18.00, -12.00",
        f"{of}/statements/reconcile": "30.00, 30.00, 0.00, 12.00, 64.00",
    })

    assert {name: value for name, value in said.items() if name.startswith("page/")} == {
        f"{of}/outstanding-difference": "no amount", f"{of}/balance-history": told,
        f"{of}/anchor-display": "-30.00, -30.00",
        f"{of}/card/band": "7.00, 30.00, 75.00, 5.00, 30.00, 75.00, 6.00",
        f"{of}/card": amounts("7.00, 30.00, 75.00, 5.00, 30.00, 75.00, 6.00", told),
        f"{of}/statements/agreement":
            "1.00, 0.00, 0.00, 0.00, 2.00, -30.00, -30.00, -30.00, -30.00, -12.00, -12.00",
        f"{of}/statements/reconcile": "30.00, 12.00, 64.00",
    }


@pytest.fixture(name="paying")
def _paying(visa, seed_user, payment, read):
    """A reading in which checking ends its two paychecks with 1,000.00 and 955.25."""
    visa.types_0_and_30_posts_that_evening()
    card, checking = visa.card.id, seed_user["account"].id
    held = {
        jan(29): "1000.00", **{jan(day): "955.25" for day in (30, 31)}, feb(12): "955.25",
    }
    return {
        **read, **_asks(payment, checking, card, "45.00"),
        **{f"cash/{checking}/paycheck-end/{day}": held[day] for day in (jan(29), feb(12))},
        **{f"cash/{checking}/each-day/{jan(day)}": held.get(jan(day), "1000.00")
           for day in range(1, 32)},
    }


def _pages(tmp_path, figures, pages):
    """What the module makes of *pages*, read with *figures*."""
    said = _said(tmp_path, {**figures, **pages})
    return {name: said.get(name, value) for name, value in pages.items()}


def test_the_pages_of_the_account_that_pays_say_what_is_left(seed_user, payment, paying, tmp_path):
    """955.25 is 925.25, to the cent and to the dollar, and the payment's 45.00 is 75.00.

    The dashboard's second amount is what has still to leave in this paycheck, which the payment
    of the next is not in, so it stays; so does a 45.00 that is no payment, on the grid.
    """
    checking, sent = seed_user["account"].id, f"transfer-{payment.id}"
    rows = ("income", "expense", "net", "book_vs_bank", "period_timing", "balance")
    figures = {
        **paying, **{f"paycheck/{checking}/{payday}/{row}": "0.00"
                     for payday in (jan(2), jan(16), jan(30)) for row in rows},
    }
    figures |= {
        f"paycheck/{checking}/{payday}/{row}": said for payday, row, said in (
            (jan(16), "expense", "46.00"), (jan(16), "balance", "1000.00"),
            (jan(30), "expense", "45.00"), (jan(30), "balance", "955.25"),
        )
    }

    assert _pages(tmp_path, figures, {
        f"page/accounts/{checking}/details": "1000.00, 955.25, 955.00, 45.00, 3.00",
        f"page/accounts/{checking}/reconcile": "955.25, 45.00",
        "page/dashboard": "1000.00, 160.00, 955.25, 160.00, 45.00",
        f"page/transfers/cell/{sent}": "45.00, 45.00",
        "page/grid": amounts(
            "1000.00, 1000.00, 45.00, 0.00", "45.00, 45.00, 45.00", "46.00, 45.00",
            "1000.00, 955.00", "45.00, 955.25",
        ),
    }) == {
        f"page/accounts/{checking}/details": "1000.00, 925.25, 925.00, 75.00, 3.00",
        f"page/accounts/{checking}/reconcile": "955.25, 75.00",
        "page/dashboard": "1000.00, 160.00, 925.25, 160.00, 75.00",
        f"page/transfers/cell/{sent}": "75.00, 75.00",
        "page/grid": amounts(
            "1000.00, 1000.00, 45.00, 0.00", "75.00, 75.00, 75.00", "46.00, 75.00",
            "1000.00, 925.00", "75.00, 925.25",
        ),
    }


@pytest.mark.parametrize("counted, now", [
    # Third of its day's items, so drawn.
    (("200.00, 60.00, 45.00", "200.00, 60.00, 45.00"),
     ("200.00, 60.00, 75.00", "200.00, 60.00, 75.00")),
    # Fourth, so counted with the fifth: -(45.00 + 10.00), and -(75.00 + 10.00).
    (("200.00, 60.00, 50.00, -55.00", "200.00, 60.00, 50.00, 45.00, 10.00"),
     ("200.00, 60.00, 50.00, -85.00", "200.00, 60.00, 50.00, 75.00, 10.00")),
])
def test_the_calendar_says_the_payment_and_what_it_leaves(paying, tmp_path, counted, now):
    """January ends at 925.25, its lowest, with 575.00 out still to come where 545.00 was.

    Its head says today's balance, what came in and went out so far and is still to come, where it
    ends and its lowest.  The year's page says January's 600.00 in, and 100.00 and that out, as the
    year's too: 645.00 out was 45.00 more than came in, and 675.00 is 75.00 more.
    """
    def month(ends, out, drawn):
        """January's page, where it ends at *ends* with *out* still to go out."""
        of_the_30th, details = drawn
        return amounts(
            f"1000.00, 600.00, 100.00, 0.00, {out}, {ends}, {ends}",
            amounts(*["1000.00"] * 29, ends, ends), "500.00",
            amounts(*["1000.00"] * 29), of_the_30th, *[f"{Decimal(ends):.0f}.00"] * 2, details,
        )

    def year(*january_and_all):
        """A year's page: January's in, out and what is left, 11 months of nothing, the year's."""
        january, in_all = january_and_all
        return amounts(january, *["0.00"] * 33, in_all)

    pages = {
        _CALENDAR: month("955.25", "545.00", counted),
        f"{_CALENDAR}/month-2026-01": month("955.25", "545.00", counted),
        f"{_CALENDAR}/year-2026": year("600.00, 645.00, -45.00", "600.00, 645.00, -45.00"),
    }

    assert _pages(tmp_path, {**paying, f"{_CALENDAR}/opens-on": "month-2026-01"}, pages) == {
        _CALENDAR: month("925.25", "575.00", now),
        f"{_CALENDAR}/month-2026-01": month("925.25", "575.00", now),
        f"{_CALENDAR}/year-2026": year("600.00, 675.00, -75.00", "600.00, 675.00, -75.00"),
    }


def test_the_savings_page_draws_both_charts_again(paying, tmp_path):
    """Worth, owned, owed and to spend are as of Jan 29, before the payment: 30.00 more is owed.

    The first chart has the two paychecks' ends, and the second today's and two December 31s, each
    as what everything comes to, cash, a house and what is owed.  After the payment the 30.00 is
    off checking, and the card owes nothing.
    """
    page = "page/savings"

    assert _pages(tmp_path, paying, {page: amounts(
        "5955.00, 6000.00, 45.00, 1000.00",
        "5955.00, 5955.25", "1000.00, 955.25", "5000.00, 5000.00", "45.00, 0.00",
        "5955.00, 6055.25, 6155.25", "1000.00, 955.25, 955.25", "5000.00, 5100.00, 5200.00",
        "45.00, 0.00, 0.00",
        "5955.00, 955.00",
    )}) == {page: amounts(
        "5925.00, 6000.00, 75.00, 1000.00",
        "5925.00, 5925.25", "1000.00, 925.25", "5000.00, 5000.00", "75.00, 0.00",
        "5925.00, 6025.25, 6125.25", "1000.00, 925.25, 925.25", "5000.00, 5100.00, 5200.00",
        "75.00, 0.00, 0.00",
        "5925.00, 925.00",
    )}


def test_a_page_that_is_not_as_it_is_read_ends_the_run(visa, read, tmp_path):
    """The card's Reconcile page opens with 31.00 apart where the two are 30.00, so nothing is."""
    visa.types_0_and_30_posts_that_evening()
    card = visa.card.id

    done, written = expect(tmp_path, _SAYS.read_text(encoding="utf-8"), {
        **read,
        **_beside_the_bank(card, jan(20), bank_balance="-30.00", gap="30.00", off_by="30.00"),
        **{f"bank/{card}/in-all/{total}": "0.00"
           for total in ("asserted_total", "asserted_gross", "standing_gap")},
        f"page/accounts/{card}/statements/reconcile": "31.00, 30.00, 0.00",
    })

    assert done.returncode == 1, done.stderr
    assert "does not open with how far apart the card and its bank are" in done.stderr
    assert not written.exists()
