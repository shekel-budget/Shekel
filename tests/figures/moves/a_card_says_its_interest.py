"""step#1247: a card's page says what interest was charged, in a section with its own address.

**ruling#6786**, and the step's Decisions of 2026-12-24.  Interest is worked out at each close and
owed from that day, and a card whose statements were each paid in full is charged none.  So no
balance, total, ledger line or page moves, and one page is new for each account,
``/accounts/<id>/card/interest``: a card with terms says no amount there, and any other account,
a card with no terms included, has no such page.

A card a close did charge is not stated here, so a run on a dump holding one fails on every figure
the interest moves.  Each is a real balance the release moves, which is the owner's to be told.
"""

_CONFIGURED = """
SELECT a.id, t.has_revolving_credit AND EXISTS (
    SELECT FROM budget.credit_card_params c WHERE c.account_id = a.id
)
FROM budget.accounts a JOIN ref.account_types t ON t.id = a.account_type_id
"""


def expected(figures, records):
    """Return *figures* with the Interest page of each account whose card page was read."""
    said = {
        f"page/accounts/{account}/card": "no amount" if has_terms else "answered 404"
        for account, has_terms in records.execute(_CONFIGURED)
    }
    return figures | {
        f"{page}/interest": answer for page, answer in said.items() if page in figures
    }
