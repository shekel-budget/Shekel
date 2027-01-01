"""What step#7759's module says the Reconcile pages say, once every bank line has an answer.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up owner's bank files, and
then against the pages themselves.  The seeded checking opens at $1,000.00 on Jan 5, 2024.
"""

import json
from datetime import date

from app.extensions import db
from app.services.statement_match import IncomeCreation, PurchaseCreation, skip_line
from tests._filed_lines import add_income, add_purchase, an_envelope
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_card
from tests._statement_rows import a_bank_line, an_import, seed_import
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, expect

_MODULE = MODULES / "reconcile_saves_each_answer_as_it_is_pressed.py"
_JAN_6, _JAN_7, _JAN_8, _JAN_9 = (date(2024, 1, day) for day in (6, 7, 8, 9))
_WINDOWS = {"": {}, "/everything": {"all": 1}, "/skipped": {"skipped": 1}}


def _page_of(account):
    """The name the reader gives *account*'s Reconcile page as it opens."""
    return f"page/accounts/{account.id}/statements/reconcile"


def _says_now(client, account):
    """What *account*'s page and its two windows say, as the reader has them."""
    said = {}
    for window, query in _WINDOWS.items():
        response = client.get(
            f"/accounts/{account.id}/statements/reconcile",
            headers={"HX-Request": "true"}, query_string=query,
        )
        assert response.status_code == 200
        amounts = figures_text(amounts_on(parsed(response.get_data(as_text=True))))
        said[f"{_page_of(account)}{window}"] = amounts or "no amount"
    return said


def _compared(account, day, **says):
    """The two balances of one day, as the ``bank`` family has them; ``None`` where none."""
    figures = ("gap", "bank_balance", "app_balance", "off_by", "waiting_through")
    return {f"bank/{account.id}/{day}/{figure}": says.get(figure, "None") for figure in figures}


def _before(account, **on_jan_9):
    """What the version before said: a day compared before Jan 9, one after with no balance of
    the bank's, and the page with its tabs."""
    page = _page_of(account)
    return {
        **_compared(account, _JAN_8, gap="9.00", bank_balance="9.00", app_balance="0.00"),
        **_compared(account, _JAN_9, **on_jan_9),
        **_compared(account, "2024-01-10", app_balance="8.00"),
        page: "1.00, 2.00, 3.00", f"{page}/to-explain": "1.00, 2.00, 3.00",
        f"{page}/explained": "4.00", f"{page}/opens-on": "to-explain",
    }


def _becomes(tmp_path, before):
    """What the module says *before* becomes."""
    done, written = expect(tmp_path, _MODULE.read_text(encoding="utf-8"), before)
    assert done.returncode == 0, done.stderr
    return json.loads(written.read_text(encoding="utf-8"))


def _checked_again(before, account, now):
    """The whole reading: *before* without the old page, and *now* in its place."""
    page = _page_of(account)
    return {
        **{name: value for name, value in before.items() if not name.startswith(page)},
        **now, f"{page}/opens-on": "none of its windows",
    }


def test_checking_seven_dollars_apart(auth_client, seed_user, tmp_path):
    """$20.00 of groceries answered before the last import; since it $50.00 in, and $7.00 skipped.

    1,000 - 20 + 50 = $1,030.00 of the app's, and 1,000 - 20 + 50 - 7 = $1,023.00 of the bank's:
    $7.00 apart.  The skip is the newest answer, then the deposit, then the groceries.
    """
    checking = seed_user["account"]
    groceries = a_bank_line(
        seed_user, an_import(seed_user, declared=(_JAN_6, _JAN_6)), amount="-20.00",
        merchant="Kroger", posted_on=_JAN_6,
    )
    db.session.commit()
    add_purchase(seed_user, PurchaseCreation(
        line_id=groceries.id, transaction_id=an_envelope(seed_user).id,
    ))
    db.session.commit()
    newest = seed_import(
        checking, stated="1023.00", effective_on=_JAN_9, period=(_JAN_7, _JAN_9),
    )
    deposit = a_bank_line(seed_user, newest, amount="50.00", merchant="Refund", posted_on=_JAN_7)
    fee = a_bank_line(seed_user, newest, amount="-7.00", merchant="Unknown", posted_on=_JAN_8)
    db.session.commit()
    add_income(seed_user, IncomeCreation(line_id=deposit.id))
    db.session.commit()
    skip_line(fee.id, seed_user["user"].id, checking.id)
    db.session.commit()
    before = _before(
        checking, gap="7.00", bank_balance="1023.00", app_balance="1030.00", off_by="7.00",
        waiting_through="0.00",
    )

    page, new = _page_of(checking), "7.00, 7.00, 50.00, 50.00"
    now = {
        page: f"7.00, 1023.00, 1030.00, {new}",
        f"{page}/everything": f"7.00, 1023.00, 1030.00, {new}, 20.00, 20.00",
        f"{page}/skipped": "7.00, 7.00",
    }
    assert _becomes(tmp_path, before) == _checked_again(before, checking, now)
    assert _says_now(auth_client, checking) == now


def test_a_card_that_agrees_but_for_what_is_not_posted(auth_client, seed_user, tmp_path):
    """It owed $500.00.  $30.00 of groceries is posted and answered; $12.00 is not posted yet.

    The bank says $530.00 owed and the app $542.00, which differ by the $12.00 alone, so the page
    says the bank's figure and the $12.00.  Nothing was put aside.
    """
    card = a_card(seed_user)
    envelope = an_envelope(seed_user)
    statement = seed_import(
        card, stated="-530.00", effective_on=_JAN_9, period=(_JAN_7, _JAN_9),
    )
    line = a_bank_line(seed_user, statement, amount="-30.00", merchant="Kroger", posted_on=_JAN_7)
    db.session.commit()
    add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, transaction_id=envelope.id), account=card,
    )
    a_purchase(seed_user, envelope, amount="12.00", description="Publix", account=card)
    db.session.commit()
    before = _before(
        card, gap="-12.00", bank_balance="-530.00", app_balance="-542.00", off_by="0.00",
        waiting_through="-12.00",
    )

    page, on_top = _page_of(card), "530.00, 12.00"
    now = {
        page: f"{on_top}, 30.00, 30.00",
        f"{page}/everything": f"{on_top}, 30.00, 30.00",
        f"{page}/skipped": "no amount",
    }
    assert _becomes(tmp_path, before) == _checked_again(before, card, now)
    assert _says_now(auth_client, card) == now


def test_a_page_refused_and_an_account_with_no_import(seed_user, tmp_path):
    """The one the app refuses is refused in both windows, and one with no import says nothing."""
    checking, card = seed_user["account"], a_card(seed_user)
    db.session.commit()
    refused, empty = _page_of(card), _page_of(checking)
    before = {
        refused: "answered 404", f"{refused}/explained": "answered 404",
        empty: "no amount", f"{empty}/explained": "no amount", f"{empty}/opens-on": "explained",
        "balance/1/x": "610.00",
    }

    assert _becomes(tmp_path, before) == {
        refused: "answered 404", f"{refused}/everything": "answered 404",
        f"{refused}/skipped": "answered 404",
        empty: "no amount", f"{empty}/everything": "no amount", f"{empty}/skipped": "no amount",
        f"{empty}/opens-on": "none of its windows",
        "balance/1/x": "610.00",
    }
