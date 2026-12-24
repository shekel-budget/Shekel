"""
Shekel Budget App -- the card terms tests' form, their card, and how they read its page

Shared by the four modules that grade the card's terms through its page
(``test_card_terms.py``, ``test_card_terms_first_save.py``,
``test_card_terms_versions.py`` and ``test_a_refused_card_terms_save.py``),
split from one at step#6149, and by those that read its form or a whole region
of the same page.
"""

import html
import re
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.credit_card_params import CreditCardParams
from tests._test_helpers import create_account_of_type

#: A whole valid form, as the browser posts it.  Its statement closed Feb 20 and
#: is due Mar 15: 8 days left of February and 15 of March, 23.
TERMS_FORM = {
    "effective_date": "2026-01-01",
    "statement_closes_on": "2026-02-20",
    "payment_due_on": "2026-03-15",
    "min_payment_percent": "2.5",
    "min_payment_floor": "25.00",
    "cashback_rate": "1.5",
    "auto_redeem_threshold": "25.00",
    "credit_limit": "5000.00",
}

#: What :data:`TERMS_FORM` stores.
TERMS_STORED = {
    "effective_date": date(2026, 1, 1),
    "payment_due_day": 15,
    "days_from_close_to_due": 23,
    "min_payment_percent": Decimal("0.0250"),
    "min_payment_floor": Decimal("25.00"),
    "cashback_rate": Decimal("0.0150"),
    "auto_redeem_threshold": Decimal("25.00"),
    "credit_limit": Decimal("5000.00"),
}


def a_card(owner, name="Visa"):
    """A Credit Card account of *owner*'s (a ``seed_user``-shaped dict), no terms."""
    account = create_account_of_type(owner, db.session, "Credit Card", name)
    db.session.commit()
    return account


def terms_of(account):
    """The account's terms versions, the starting terms first (a list, so a duplicate shows)."""
    db.session.expire_all()
    return db.session.query(CreditCardParams).filter_by(
        account_id=account.id,
    ).order_by(CreditCardParams.effective_date.asc().nulls_first()).all()


def rendered_values(page):
    """Each terms control on *page* that holds something, keyed by its ``name``.

    Read off the form's own controls (:func:`emitted_form`), so an assertion is
    tied to the control rather than to a substring anywhere on the page.
    """
    return {
        name: value for name, value in emitted_form(terms_form(page)).items()
        if name in TERMS_FORM and value
    }


def first_match(pattern, page):
    """The first match of *pattern* on *page* (across lines), or ``None`` with none."""
    match = re.search(pattern, page, re.DOTALL)
    return None if match is None else match.group(0)


def whole_div(opening, page):
    """The ``div`` that *opening* starts on *page*, through its own closing tag.

    *opening* occurs once on *page*.  The element ends where its ``div`` tags
    balance, so a region is read whole wherever the page's layout puts it.
    """
    assert page.count(opening) == 1, opening
    start = page.index(opening)
    depth = 0
    for tag in re.finditer(r"<div\b|</div>", page[start:]):
        depth += 1 if tag.group(0) == "<div" else -1
        if depth == 0:
            return page[start:start + tag.end()]
    raise AssertionError(f"{opening} is never closed")


def emitted_form(fragment):
    """Every control the fragment's one form submits: name to value.

    Read off each ``<input>`` tag of the form, its ``value`` decoded and an
    absent one read as empty, so a POST built from this is the browser's
    submit and not a hand-picked payload.
    """
    form = fragment.split("<form", 1)[1].split("</form>", 1)[0]
    controls = {}
    for tag in re.findall(r"<input\b[^>]*>", form):
        name = re.search(r'name="([^"]+)"', tag)
        value = re.search(r'value="([^"]*)"', tag)
        controls[name.group(1)] = html.unescape(value.group(1)) if value else ""
    return controls


def terms_form(page):
    """The terms form's own markup on *page*, which draws several forms."""
    form = first_match(r'<form id="card-terms-form".*?</form>', page)
    assert form is not None
    return form


def post_terms(client, account_id, **overrides):
    """POST the form with *overrides* applied (``None`` drops a key)."""
    form = {**TERMS_FORM, **overrides}
    form = {k: v for k, v in form.items() if v is not None}
    return client.post(f"/accounts/{account_id}/card/terms", data=form)


def card_page(client, account):
    """The card's own page of *account*, as text with entities decoded."""
    response = client.get(f"/accounts/{account.id}/card")
    assert response.status_code == 200
    return html.unescape(response.data.decode())
