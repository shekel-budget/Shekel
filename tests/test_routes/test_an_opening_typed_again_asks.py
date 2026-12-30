"""
Shekel Budget App -- typing what an account was opened with again asks about its transfers

step#7251, task#7399.  "When the books opened", on an account's edit page, is where an opening
balance is corrected.  Whether the new one already had a transfer's money is a new question.

**The example** is the one he was shown, made up.  Savings was opened with $1,000.00 on Jan 16 and
$200.00 went to it from checking that day.  He said it was already in the $1,000.00, and now types
$800.00.  Not in it: 800 + 200 = $1,000.00.  Already in it: $800.00.

* **ruling#7408**, the words, and what he said before under them.
* What he typed is still in the boxes while it asks.

**The failing control** is the page before the piece: the save was refused with nowhere to answer,
and the figure he typed was gone.

Every save posts what the page rendered.  What each answer does to every figure is graded in
:mod:`tests.test_services.test_typing_an_opening_again_asks`.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import money_writer, transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_anchor_service import apply_anchor_true_up
from app.services.cash_ledger import account_opening_fact, governing_anchor
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service import BalanceAnswer
from tests._events import event_of, side_on
from tests._held_clock import held_at
from tests._settle_days import press_paid_on_transfer
from tests._statement_forms import form_fields, reconcile_offerable
from tests._test_helpers import create_account_via_service, create_transfer

_JAN_15, _JAN_16, _JAN_17, _JAN_19 = (date(2026, 1, day) for day in (15, 16, 17, 19))

_REFUSED = "Nothing was saved. Say whether the new balance already counts each of these transfers."


@pytest.fixture(name="today", autouse=True)
def _on_jan_19():
    """Today is Jan 19, from before the client signs in."""
    with held_at(_JAN_19):
        yield


class _EditPage:
    """An account opened on Jan 16, its $200.00 marked Paid, and its edit page."""

    def __init__(self, client, seed_user, paychecks):
        """No account opened yet but checking."""
        self.client, self.seed_user, self.paychecks = client, seed_user, paychecks
        self.checking = seed_user["account"]
        self.account = self.page = None

    def open(self, kind="Savings", figure="1000.00"):
        """Add the account as the app adds one."""
        self.account = create_account_via_service(
            self.seed_user, db.session, kind, f"The {kind}", Decimal(figure), _JAN_16,
        )
        db.session.commit()

    def moved(self, had=None, *, out=False, amount="200.00", on=_JAN_16):
        """Plan money into the account, or out of it, and mark it Paid; its id.

        *had* is what he said as he marked it Paid, or ``None`` for one marked before the app
        asked.
        """
        ends = (self.account, self.checking) if out else (self.checking, self.account)
        transfer = create_transfer(
            self.seed_user, *ends, self.paychecks[0 if on == _JAN_15 else 1],
            amount=Decimal(amount), due_date=on,
        )
        db.session.commit()
        opened_with = account_opening_fact(self.account.id).balance_id
        if had is None:
            press_paid_on_transfer(transfer)
        else:
            transfer_service.update_transfer(
                transfer.id, transfer.user_id, status_id=ref_cache.status_id(StatusEnum.DONE),
                opening_answers=(BalanceAnswer(opened_with, had),),
            )
        db.session.commit()
        return transfer.id

    def visit(self):
        """Open the page."""
        response = self.client.get(f"/accounts/{self.account.id}/edit")
        assert response.status_code == 200
        self.page = response.get_data(as_text=True)

    @property
    def boxes(self):
        """What the opening's form posts as it stands."""
        return dict(form_fields(self.page, f"/accounts/{self.account.id}/opening"))

    def saves(self, **put):
        """Save the opening with *put* over what the form holds; the answer.

        A name is written with ``__`` for ``-``, and a radio's value must be one it offers.
        """
        fields = self.boxes
        offered = reconcile_offerable(self.page)
        for name, value in put.items():
            name = name.replace("__", "-")
            assert (name, value) in offered or (name, None) in offered, (name, value)
            fields[name] = value
        response = self.client.post(f"/accounts/{self.account.id}/opening", data=fields)
        self.page = response.get_data(as_text=True)
        db.session.expire_all()
        return response

    def asked(self, transfer_id):
        """The question about one transfer: its words, and what Yes and No post."""
        [drawn] = [
            each for each in re.findall(r"<fieldset.*?</fieldset>", self.page, re.S)
            if f'name="opening_answer-{transfer_id}"' in each
        ]
        return _words(drawn), re.findall(r'value="([^"]+)"', drawn)

    def reads(self):
        """What the account holds today."""
        return balance_at(
            self.account, BalanceContext.build(self.seed_user["user"].id), _JAN_19,
        )


def _words(page):
    """The words of *page*, its tags gone and its spaces as a browser shows them."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", page)).split()).replace(" .", ".")


@pytest.fixture(name="edit")
def _edit(auth_client, seed_user, seed_periods):
    """An owner whose account is about to be opened."""
    return _EditPage(auth_client, seed_user, seed_periods)


@pytest.fixture(name="savings")
def _savings(edit):
    """Savings opened with $1,000.00, and its page."""
    edit.open()
    return edit


@pytest.mark.parametrize("before, said_before", [
    (True, " Before, you said it was already in the $1,000.00."),
    (False, " Before, you said it was not in the $1,000.00."),
    (None, ""),
])
def test_it_asks_and_keeps_what_he_typed(savings, before, said_before):
    """$800.00 typed: the page comes back with it, the question under it and nothing chosen."""
    moved = savings.moved(before)
    savings.visit()

    response = savings.saves(opening_equity="800.00")

    assert response.status_code == 400
    words, _ = savings.asked(moved)
    assert words == (
        "Is the $200.00 from Checking (Jan 16) already in the $800.00 you typed for Jan 16?"
        f"{said_before} Yes, it is already in it No, not in it"
    )
    assert _REFUSED in _words(savings.page)
    assert savings.boxes["opening_equity"] == "800.00"
    assert f"opening_answer-{moved}" not in savings.boxes
    # The card still says what stands.
    assert "books open on Jan 16, 2026 holding $1,000.00" in _words(savings.page)


@pytest.mark.parametrize("opened_on", [_JAN_15, _JAN_16, _JAN_17])
@pytest.mark.parametrize("answer, reads", [(0, "800.00"), (1, "1000.00")], ids=["Yes", "No"])
def test_the_answer_is_what_savings_reads(savings, opened_on, answer, reads):
    """$800.00, typed for the same day, an earlier one or a later: 800, or 800 + 200.

    The $200.00 was planned for Jan 15, so each of those days could have had it.
    """
    moved = savings.moved(True, on=_JAN_15)
    savings.visit()
    savings.saves(opening_equity="800.00", opened_on=opened_on.isoformat())
    _, choices = savings.asked(moved)

    response = savings.saves(**{f"opening_answer__{moved}": choices[answer]})

    assert response.status_code == 302
    opening = account_opening_fact(savings.account.id)
    assert (opening.opening_equity, opening.opened_on) == (Decimal("800.00"), opened_on)
    assert savings.reads() == Decimal(reads)


def test_money_that_left_it(savings):
    """Out of savings, in the words of money that leaves: 800, or 800 - 200 = $600.00."""
    moved = savings.moved(False, out=True)
    savings.visit()
    savings.saves(opening_equity="800.00")
    words, choices = savings.asked(moved)

    savings.saves(**{f"opening_answer__{moved}": choices[1]})

    assert words == (
        "Was the $200.00 to Checking (Jan 16) already out of the $800.00 you typed for Jan 16? "
        "Before, you said it was not yet out of the $1,000.00. "
        "Yes, it was already out No, not yet"
    )
    assert savings.reads() == Decimal("600.00")


def test_only_the_day_changed(savings):
    """The same $1,000.00 typed for Jan 15: what he said before is told by its day."""
    moved = savings.moved(True, on=_JAN_15)
    savings.visit()

    savings.saves(opened_on=_JAN_15.isoformat())

    words, _ = savings.asked(moved)
    assert (
        "already in the $1,000.00 you typed for Jan 15? "
        "Before, you said it was already in the $1,000.00 for Jan 16."
    ) in words


def test_another_figure_typed_since_he_answered(savings):
    """A Yes about $800.00 is none about $900.00: asked again, of the $900.00."""
    moved = savings.moved(True)
    savings.visit()
    savings.saves(opening_equity="800.00")
    _, choices = savings.asked(moved)

    response = savings.saves(
        opening_equity="900.00", **{f"opening_answer__{moved}": choices[0]},
    )

    assert response.status_code == 400
    assert "already in the $900.00 you typed for Jan 16?" in savings.asked(moved)[0]
    assert f"opening_answer-{moved}" not in savings.boxes
    assert savings.boxes["opening_equity"] == "900.00"
    assert account_opening_fact(savings.account.id).opening_equity == Decimal("1000.00")


def test_of_two_the_answered_one_keeps_its_answer(savings):
    """And the cursor starts on the one that waits."""
    first, second = savings.moved(True), savings.moved(True, amount="50.00")
    savings.visit()
    savings.saves(opening_equity="800.00")
    assert re.findall(r'id="([^"]+)"[^>]* autofocus', savings.page) == [
        f"opening-answer-{first}-in",
    ]
    _, choices = savings.asked(first)

    savings.saves(**{f"opening_answer__{first}": choices[1]})

    assert savings.boxes[f"opening_answer-{first}"] == choices[1]
    assert f"opening_answer-{second}" not in savings.boxes
    assert re.findall(r'id="([^"]+)"[^>]* autofocus', savings.page) == [
        f"opening-answer-{second}-in",
    ]


def test_a_card_keeps_its_cash_back(edit):
    """Opened owing $800.00.  $700.00 and $12.00 of cash back typed: owes 700 - 200 = $500.00."""
    edit.open("Credit Card", "-800.00")
    moved = edit.moved()
    edit.visit()

    edit.saves(opening_equity="700.00", opening_rewards="12.00")
    words, choices = edit.asked(moved)
    assert "Is the $200.00 from Checking (Jan 16) already in the $700.00 you typed" in words
    assert (edit.boxes["opening_equity"], edit.boxes["opening_rewards"]) == ("700.00", "12.00")

    assert edit.saves(**{f"opening_answer__{moved}": choices[1]}).status_code == 302
    assert account_opening_fact(edit.account.id).opening_rewards == Decimal("12.00")
    assert edit.reads() == Decimal("-500.00")


def test_a_figure_below_zero(savings):
    """Overdrawn by $50.00 that day, the $200.00 already in it."""
    moved = savings.moved(False)
    savings.visit()
    savings.saves(opening_equity="-50.00")
    _, choices = savings.asked(moved)

    assert savings.saves(**{f"opening_answer__{moved}": choices[0]}).status_code == 302
    assert savings.reads() == Decimal("-50.00")


@pytest.mark.parametrize("answer, reads, says", [
    (0, "800.00", "that figure plus everything you have recorded since."),
    (1, "1000.00", "that figure, with everything you have recorded since and each transfer "
     "you said it does not count."),
], ids=["Yes", "No"])
def test_what_it_says_the_balance_is(edit, answer, reads, says):
    """A second checking account at $1,000.00 with the $200.00 in it, typed again as $800.00.

    A No leaves it at 800 + 200 = $1,000.00, so nothing may say that it moved by the change.
    """
    edit.open("Checking")
    moved = edit.moved(True)
    edit.visit()
    assert "changing it changes your balance by the same amount" in _words(edit.page)

    edit.saves(opening_equity="800.00")
    asking = _words(edit.page)
    _, choices = edit.asked(moved)
    edit.saves(**{f"opening_answer__{moved}": choices[answer]})
    edit.visit()

    assert "changes your balance" not in asking
    assert (
        "This account's balance is this figure, with everything you have recorded since and "
        "each transfer you say it does not count."
    ) in asking
    assert f"Your balance is now {says}" in _words(edit.page)
    assert edit.reads() == Decimal(reads)


def test_nothing_to_ask_saves_at_once(savings):
    """No transfer near its day: $800.00 is saved, and no question is drawn on any visit."""
    savings.visit()

    assert "opening_answer-" not in savings.page
    assert savings.saves(opening_equity="800.00").status_code == 302
    assert savings.reads() == Decimal("800.00")


class TestWhatItSaysMayBeDatedByThatDay:
    """The card's first sentence: today's, until he says a transfer was not in the balance."""

    _TODAYS = (
        "anything that moved by then is already inside it -- which is why nothing this account "
        "records may be dated on or before it."
    )
    _BUT_FOR_ONE = (
        "anything that moved by then is already inside it, unless you said a transfer was not. "
        "Nothing else this account records may be dated on or before it."
    )

    def _says(self, edit):
        """Which of the two the page says, by name, and never both."""
        edit.visit()
        words = _words(edit.page)
        (said,) = [
            name for name, sentence in (("today's", self._TODAYS), ("but for", self._BUT_FOR_ONE))
            if sentence in words
        ]
        return said

    @staticmethod
    def _said_not_in_it(savings, *, out=False):
        """Plan $200.00 into savings, or out of it, and say the $1,000.00 had not got it."""
        ends = (savings.account, savings.checking)
        transfer = create_transfer(
            savings.seed_user, *(ends if out else ends[::-1]), savings.paychecks[1],
            amount=Decimal("200.00"), due_date=_JAN_16,
        )
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, opening_answers=(
                BalanceAnswer(account_opening_fact(savings.account.id).balance_id, False),
            ),
        )
        db.session.commit()
        return transfer

    @pytest.mark.parametrize("out", [False, True], ids=["in", "out"])
    @pytest.mark.parametrize("had, says", [
        (None, "today's"), (True, "today's"), (False, "but for"),
    ])
    def test_a_transfer_marked_paid(self, savings, out, had, says):
        """Nobody said, he said it was in it, and he said it was not."""
        assert self._says(savings) == "today's"

        savings.moved(had, out=out)

        assert self._says(savings) == says

    @pytest.mark.parametrize("out", [False, True], ids=["in", "out"])
    def test_one_still_to_be_paid(self, savings, out):
        """His No is on the transfer until it is Paid."""
        self._said_not_in_it(savings, out=out)

        assert self._says(savings) == "but for"

    def test_one_cancelled(self, savings):
        """It will move nothing."""
        transfer = self._said_not_in_it(savings)
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        assert self._says(savings) == "today's"

    def test_one_hidden_with_its_archived_item(self, savings):
        """No page shows it, so this one does not speak of it."""
        transfer = self._said_not_in_it(savings)
        transfer_service.hide_transfer(transfer.id, transfer.user_id)
        db.session.commit()

        assert self._says(savings) == "today's"

    def test_the_other_accounts_answer_is_not_its_own(self, savings):
        """$200.00 between two opened that day: in what one opened with, still in the other's."""
        left = savings.account
        savings.open("Money Market")
        reached = savings.account
        transfer = create_transfer(
            savings.seed_user, left, reached, savings.paychecks[1],
            amount=Decimal("200.00"), due_date=_JAN_16,
        )
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, status_id=ref_cache.status_id(StatusEnum.DONE),
            opening_answers=tuple(
                BalanceAnswer(account_opening_fact(account.id).balance_id, had)
                for account, had in ((left, False), (reached, True))
            ),
        )
        db.session.commit()

        assert self._says(savings) == "today's"
        savings.account = left
        assert self._says(savings) == "but for"

    def test_nor_beside_its_own_about_a_later_balance(self, savings):
        """Not in what savings opened with, nor out of a balance typed for checking since."""
        moved = db.session.get(Transfer, savings.moved(False))
        apply_anchor_true_up(
            account=savings.checking, new_balance=Decimal("1000.00"), observed_on=_JAN_17,
        )
        money_writer.not_in_balance(
            transfer_sides(moved)[0].record.id, governing_anchor(savings.checking.id).anchor_id,
        )
        db.session.commit()
        savings.account = savings.checking

        assert self._says(savings) == "today's"

    def test_not_out_of_one_typed_since_either(self, savings):
        """Money still in a balance typed the next day was still in the one before it."""
        moved = db.session.get(Transfer, savings.moved(False, out=True))
        apply_anchor_true_up(
            account=savings.account, new_balance=Decimal("1000.00"), observed_on=_JAN_17,
        )
        money_writer.not_in_balance(
            transfer_sides(moved)[0].record.id, governing_anchor(savings.account.id).anchor_id,
        )
        db.session.commit()

        assert self._says(savings) == "but for"

    def test_a_card_payment_long_after_it_opened(self, edit):
        """Not in a balance typed for the card since: no word on what it was opened with."""
        edit.open("Credit Card", "-800.00")
        payment = edit.moved(on=_JAN_17)
        apply_anchor_true_up(
            account=edit.account, new_balance=Decimal("-600.00"), observed_on=_JAN_19,
        )
        last = governing_anchor(edit.account.id).anchor_id
        transfer_service.update_transfer(
            payment, edit.seed_user["user"].id, balance_answer=BalanceAnswer(last, False),
        )
        db.session.commit()
        paid = db.session.get(Transfer, payment)
        assert side_on(event_of(paid), edit.account).after_balance_id == last

        assert self._says(edit) == "today's"
