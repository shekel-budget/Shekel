"""
Shekel Budget App -- every figure on a card's own page is a positive amount owed

Step#1035's task#5547, **ruling#5542** (amending R-CC57): the page partials a card shares
with checking state each balance as what the card owes ("$1,000.00 owed") or holds in
credit ("$60.00 credit"), and a difference between two balances keeps its sign in owed
terms.  Checking's page is held to what it was.

**The money**, one account of each kind, each opened Jan 10, a purchase settled Jan 15,
and a balance recorded for Jan 20.  Today is Jan 22, inside Jan 16's paycheck:

* a card opened owing $900.00 (held ``-900.00``), $90.00 bought: its books owe $990.00,
  and $1,000.00 is recorded (held ``-1,000.00``), so the correction and the outstanding
  difference are both ``-1,000.00 - -990.00 = -10.00`` held, ``$10.00`` owed more;
* a card opened holding an $80.00 credit (held ``+80.00``), $30.00 bought: its books hold a
  $50.00 credit, and a $60.00 credit is recorded, so ``60.00 - 50.00 = +10.00`` held,
  ``-$10.00`` in owed terms;
* a checking account opened at $500.00, $50.00 spent: its books hold $450.00, and $440.00
  is recorded, so ``440.00 - 450.00 = -10.00``, printed as it always was;
* a custom debt, the owner's own liability type that is no card (a "Family loan"), with the
  owing card's money: ``-10.00`` held, printed held as its cash page's band and chart are
  (R-CC57, task#5762), though its editor asks the amount owed (R-CC52).  Ruling#5542
  amended R-CC57 for a card's page alone.
"""

import html as html_lib
import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum
from app.extensions import db
from app.models.ref import AccountType
from tests._events import bought
from tests._test_helpers import (
    append_balance_assertion,
    create_account_via_service,
    settle_instant_on,
)
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _bought
from tests.test_services.test_card_bill_counts_from_its_date import _envelope
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card, _spent

_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)

class _Kind(NamedTuple):
    """One account the module builds: its type's name and its HELD figures."""

    kind: str
    opened: str
    spent: str
    recorded: str


_OWING = _Kind("Credit Card", "-900.00", "90.00", "-1000.00")
_IN_CREDIT = _Kind("Credit Card", "80.00", "30.00", "60.00")
_CHECKING = _Kind("Checking", "500.00", "50.00", "440.00")
_CUSTOM_DEBT = _Kind("Family loan", "-900.00", "90.00", "-1000.00")

_CARD_FOOTER = (
    "Correction is what you recorded as owed minus what the ledger owed just before it, "
    "so positive means you owed more than the ledger did."
)
_CHECKING_FOOTER = (
    "Correction is the balance you recorded minus what the ledger held just before it, "
    "so negative means your bank held less than the ledger did."
)


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck, from before the client signs in."""
    with _held_at(_JAN_22):
        yield


@pytest.fixture(name="a_custom_debt_type", autouse=True)
def _a_custom_debt_type(seed_user):
    """The owner's own Liability-category type, neither amortizing nor revolving."""
    family = AccountType(
        name=_CUSTOM_DEBT[0],
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
        user_id=seed_user["user"].id,
    )
    db.session.add(family)
    db.session.commit()
    assert (family.has_amortization, family.has_revolving_credit) == (False, False)
    return family


def _words(text):
    """*text* as one line, tags dropped and entities decoded."""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+([,.:)])", r"\1", " ".join(html_lib.unescape(text).split()))


def _account(seed_user, seed_periods, built: _Kind):
    """A *built* account opened Jan 10, its purchase settled Jan 15, its balance recorded Jan 20.

    Every figure is the HELD balance, negative while a card owes.
    """
    account = create_account_via_service(
        seed_user, db.session, built.kind, f"{built.kind} stated",
        Decimal(built.opened), _JAN_10,
    )
    db.session.commit()
    _spent(seed_user, account, seed_periods[0], built.spent, _JAN_15)
    append_balance_assertion(
        db.session, account, Decimal(built.recorded), settle_instant_on(_JAN_20),
    )
    db.session.commit()
    return account


def _get(client, path, **headers):
    """GET *path*, asserting it rendered, and return its text."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.data[:400]
    return response.get_data(as_text=True)


def _hero(page, hero_id):
    """The balance hero *hero_id*'s element on *page*, whitespace made single spaces.

    A card's is ``card-balance-hero``, on its own page since step#1035;
    checking's ``cash-balance-hero``.
    """
    match = re.search(rf'<div id="{hero_id}".*?</div>', page, re.DOTALL)
    assert match is not None, f"no {hero_id} on the page"
    return " ".join(match.group(0).split())


def _jan_20_row(card_html):
    """The Balance history row for Jan 20: its Recorded, Ledger and Correction cells."""
    rows = re.findall(r"<tr>(.*?)</tr>", card_html, re.DOTALL)
    found = [row for row in rows if "Jan 20, 2026" in row]
    assert len(found) == 1, found
    return [
        _words(cell) for cell in
        re.findall(r'<td class="text-end font-mono">(.*?)</td>', found[0], re.DOTALL)
    ]


def _opening_cell(card_html):
    """The Balance history's opening row: its Recorded cell."""
    foot = card_html[card_html.index("<tfoot"):card_html.index("</tfoot>")]
    return _words(re.findall(
        r'<td class="text-end font-mono">(.*?)</td>', foot, re.DOTALL,
    )[0])


class TestTheBalanceHero:
    """The page's headline figure, and the cell the editor's Cancel draws back.

    A card's hero is its own page's since step#1035 (``card.dashboard`` and
    ``card.balance_hero``), the word at half size beside the figure
    (ruling#5673); checking's is the cash detail page's, as it was.
    """

    @pytest.mark.parametrize("case", [
        (_OWING, "$1,000.00 owed", "Credit Card stated: $1,000.00 owed."),
        (_IN_CREDIT, "$60.00 credit", "Credit Card stated: $60.00 credit."),
    ], ids=["owing", "in_credit"])
    def test_a_cards_page_and_its_revert_state_it_alike(
        self, auth_client, seed_user, seed_periods, case,
    ):
        """Both draws read the figure in the page's words, with no negative ink.

        Owing is not negative in the words it is shown in.  *case* is the
        account, its hero's words and its aria text.
        """
        account, shown, aria = case
        stated = _account(seed_user, seed_periods, account)

        for page in (
            _get(auth_client, f"/accounts/{stated.id}/card"),
            _get(
                auth_client, f"/accounts/{stated.id}/card/balance-hero",
                **{"HX-Request": "true"},
            ),
        ):
            hero = _hero(page, "card-balance-hero")
            assert _words(hero) == shown
            assert aria in hero
            assert "nw-hero__num--neg" not in hero

    def test_checking_states_its_balance_as_it_did(
        self, auth_client, seed_user, seed_periods,
    ):
        """Checking's page and its revert read "$450.00"; the hook keeps the held one.

        By hand, what it opened with less its purchase: ``500.00 - 50.00``.  The
        ``440.00`` typed for it is a check, and moves nothing (ruling#5020).
        """
        stated = _account(seed_user, seed_periods, _CHECKING)

        for page in (
            _get(auth_client, f"/accounts/{stated.id}/details"),
            _get(
                auth_client, f"/accounts/{stated.id}/details/balance-hero",
                **{"HX-Request": "true"},
            ),
        ):
            hero = _hero(page, "cash-balance-hero")
            assert _words(hero) == "$450.00"
            assert "balance: $450." in hero
            assert 'data-current-balance="450.00"' in hero
            assert "nw-hero__num--neg" not in hero

    def test_a_custom_debt_states_its_held_balance(
        self, auth_client, seed_user, seed_periods,
    ):
        """A custom debt's cash page and its revert read "-$990.00", as its band does.

        Held ``-900.00 - 90.00 = -990.00`` in negative ink, with no word (R-CC57); the
        ``-1,000.00`` recorded for it is a check, as checking's is (ruling#5020).  The
        editor the hero opens still asks the amount owed (R-CC52).
        """
        stated = _account(seed_user, seed_periods, _CUSTOM_DEBT)

        for page in (
            _get(auth_client, f"/accounts/{stated.id}/details"),
            _get(
                auth_client, f"/accounts/{stated.id}/details/balance-hero",
                **{"HX-Request": "true"},
            ),
        ):
            hero = _hero(page, "cash-balance-hero")
            assert _words(hero) == "-$990.00"
            assert "balance: -$990." in hero
            assert 'data-current-balance="-990.00"' in hero
            assert "nw-hero__num--neg" in hero

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_owing_nothing_says_so(self, auth_client, seed_user):
        """Opened Jan 10 at $0.00 with nothing on it: "$0.00 owed", never "credit"."""
        card = create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), _JAN_10,
        )
        db.session.commit()

        hero = _hero(_get(auth_client, f"/accounts/{card.id}/card"), "card-balance-hero")

        assert _words(hero) == "$0.00 owed"


class TestTheBalanceHistory:
    """Recorded, ledger, correction and opening, and the footer that reads them."""

    @pytest.mark.parametrize(
        "case", [
            (_OWING, "card", ["$1,000.00 owed", "$990.00 owed", "$10.00"],
             "$900.00 owed", (_CARD_FOOTER,)),
            (_IN_CREDIT, "card", ["$60.00 credit", "$50.00 credit", "-$10.00"],
             "$80.00 credit", (_CARD_FOOTER,)),
            (_CHECKING, "details", ["$440.00"], "$500.00", ()),
            (_CUSTOM_DEBT, "details", ["-$1,000.00"], "-$900.00", ()),
        ], ids=["owing", "in_credit", "checking", "custom_debt"],
    )
    def test_each_figure_reads_in_the_pages_words(
        self, auth_client, seed_user, seed_periods, case,
    ):
        """The Jan 20 row, the opening and the footer, on the card and on the page.

        The page is the account's own: a card's since step#1035, checking's
        and a custom debt's the cash detail page.  *case* is the account, its
        page's path, the Jan 20 row's cells, the opening's cell and which of the
        two sentences explaining a correction it reads: a card's rows alone carry
        one, a balance typed for the others being a check (ruling#5020).
        """
        account, page, row, opening, explains = case
        stated = _account(seed_user, seed_periods, account)

        for card_html in (
            _get(auth_client, f"/accounts/{stated.id}/balance-history"),
            _get(auth_client, f"/accounts/{stated.id}/{page}"),
        ):
            assert _jan_20_row(card_html) == row
            assert _opening_cell(card_html) == opening
            words = _words(card_html)
            assert tuple(
                footer for footer in (_CARD_FOOTER, _CHECKING_FOOTER) if footer in words
            ) == explains


class TestTheOutstandingDifference:
    """Both sides, the opening they start from, the difference and its words."""

    @pytest.mark.parametrize("case", [
        (_OWING, ["$1,000.00 owed", "$990.00 owed", "$10.00"],
         "$900.00 owed at opening, plus every transaction",
         "You say you owe more than your records account for"),
        (_IN_CREDIT, ["$60.00 credit", "$50.00 credit", "-$10.00"],
         "$80.00 credit at opening, plus every transaction",
         "You say you owe less than your records account for"),
        (_CHECKING, ["$440.00", "$450.00", "-$10.00"],
         "$500.00 opening, plus everything you have recorded",
         "Your bank has less: something you spent is not recorded here"),
        (_CUSTOM_DEBT, ["-$1,000.00", "-$990.00", "-$10.00"],
         "-$900.00 opening, plus everything you have recorded",
         "More is owed at your bank: a charge is not recorded here"),
    ], ids=["owing", "in_credit", "checking", "custom_debt"])
    def test_each_figure_reads_in_the_pages_words(
        self, auth_client, seed_user, seed_periods, case,
    ):
        """You last recorded, your books produce, and the outstanding difference.

        *case* is the account, the three figures, the opening's words and the
        sentence under them.  An account a balance typed only checks has its own
        words (ruling#7032), a debt's saying what is owed.
        """
        account, figures, opening, sentence = case
        stated = _account(seed_user, seed_periods, account)

        card_html = _get(auth_client, f"/accounts/{stated.id}/outstanding-difference")

        assert [
            _words(cell) for cell in
            re.findall(r'<dd class="font-mono mb-0">(.*?)</dd>', card_html, re.DOTALL)
        ] == figures
        words = _words(card_html)
        assert opening in words
        assert sentence in words


class TestTheReconcileList:
    """"Your balance for Jan 20 is ...", over a $55.00 purchase still to tick."""

    @pytest.mark.parametrize(("typed", "shown"), [
        ("1000.00", "$1,000.00 owed"),
        ("-50.00", "$50.00 credit"),
    ], ids=["owing", "in_credit"])
    def test_a_card_states_the_balance_it_is_ticked_against(
        self, auth_client, seed_user, seed_periods, typed, shown,
    ):
        """Typed as owing $1,000.00, or as a $50.00 credit (``-50.00`` owed)."""
        card = _card(seed_user)
        _bought(seed_user, seed_periods, card, _JAN_18)
        _true_up(card, typed, _JAN_20)

        words = _words(_get(auth_client, f"/accounts/{card.id}/reconcile"))

        assert (
            f"Your balance for Jan 20 is {shown}. Tick everything your statement shows "
            "as posted: 1 purchase ($55.00) counting on top of that balance until ticked."
        ) in words

    def test_checking_states_what_was_typed(
        self, auth_client, seed_user, seed_periods,
    ):
        """$1,000.00 typed for Checking: a check, so what he typed and not his balance."""
        checking = seed_user["account"]
        row = _envelope(seed_user, seed_periods[1], "500.00")
        bought(row, Decimal("55.00"), _JAN_18)
        _true_up(checking, "-1000.00", _JAN_20)

        words = _words(_get(auth_client, f"/accounts/{checking.id}/reconcile"))

        assert (
            "You typed $1,000.00 for Jan 20. Tick everything your statement shows:"
        ) in words

    def test_a_custom_debt_states_its_held_balance(
        self, auth_client, seed_user, seed_periods,
    ):
        """A custom debt recorded at -1,000.00 held reads "-$1,000.00", with no word.

        Over a $55.00 purchase Jan 18 still to tick, filed under an envelope on
        the debt, as checking's above, so the panel asks.
        """
        stated = _account(seed_user, seed_periods, _CUSTOM_DEBT)
        row = _envelope(seed_user, seed_periods[1], "500.00", on_card=stated)
        bought(row, Decimal("55.00"), _JAN_18)
        db.session.commit()

        words = _words(_get(auth_client, f"/accounts/{stated.id}/reconcile"))

        assert "You typed -$1,000.00 for Jan 20." in words
