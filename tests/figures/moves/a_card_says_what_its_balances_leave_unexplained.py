"""step#7183: a card's page says what its typed balances leave unexplained, and asks about it.

**Ruling#7208.**  A balance typed for a card lower than its records come to can hold a payment
nobody marked Paid.  The card's page asks about it, and the grid says so under the balance of the
account the payment leaves.  With no payment to ask about, it says what the balances typed since
its latest statement closed went down by.  Each card gains the figures ``unexplained`` and
``went_down``, which are ``None`` where its records explain its balances, and nothing else moves.

Not stated here, so a run on a dump holding one fails: a card whose balances do leave something
unexplained.  From the deploy on, its page and the grid ask about a payment of the owner's, which
is theirs to be told first.
"""


def expected(figures, _records):
    """Return *figures* with nothing unexplained on the page of each card that was read."""
    cards = {name.split("/")[1] for name in figures if name.startswith("card/")}
    return figures | {
        f"card/{card}/{figure}": "None" for card in cards
        for figure in ("unexplained", "went_down")
    }
