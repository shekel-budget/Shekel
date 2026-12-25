"""step#6768: each day of Books vs bank says two amounts more, and on his records each is nothing.

**The step's Decisions 3 and 9 of 2026-12-24** (that page, and money a typed balance had before the
bank posted it).  A day says ``early``, what a balance typed for it held and the bank posted
later, and ``caught_up``, what the bank posted on it that an earlier balance already had.  Both
are blank where the day's ``recorded`` is, before the books open.

**No other figure moves**, a balance, a statement or a page's among them.  Money counts from the
balance that had it only where the bank posted it later than that balance's day, by an answer or a
tick, or by the day a card's own line says a payment was sent.

Not stated here, so a run on a dump holding such money fails: ``early`` and ``caught_up`` then say
an amount, the balances between the two days move by it, and it is the owner's to be told of.
"""


def expected(figures, records):  # pylint: disable=unused-argument
    """Return *figures* with both amounts on every day compared.

    Pylint: ``unused-argument`` -- every step's function is asked the same way, and this one
    needs no record.
    """
    becomes = dict(figures)
    for name, value in figures.items():
        family, *_, figure = name.split("/")
        if family == "bank" and figure == "recorded":
            day = name.removesuffix(figure)
            nothing = value if value == "None" else "0.00"
            becomes[f"{day}early"] = becomes[f"{day}caught_up"] = nothing
    return becomes
