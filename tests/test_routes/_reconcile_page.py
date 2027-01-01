"""An account's Reconcile page as its owner matches its bank lines to items of his.

:class:`ReconcilePage` is the page he holds while he works on it: a line's *On my grid already*
list fetched, items ticked, the questions under them answered (:func:`card_answer`), Match
pressed, and each line drawn again where it stood.  What it sends is what
:class:`~tests._bank_page.BankPage` reads off the page, so nothing is sent that a
browser could not send.
"""

from app.enums import StatementSourceEnum
from app.extensions import db
from app.services.transfer_service import BalanceAnswer
from tests._empty import EMPTY_LIST
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_bank_line, an_import
from tests._bank_page import BankPage


def a_payroll_deposit(seed_user, amount="2573.43"):
    """Stage one deposit against a salary and a flat allowance.

    Args:
        seed_user: The seeded user bundle.
        amount: What the bank deposited.  The two items come to $2,573.38, so the default is
            $0.05 more.

    Returns:
        ``(line, salary, allowance)``.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=amount,
        posted_on=seed_user["bootstrap_period"].start_date,
        description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
    )
    salary = a_transaction(seed_user, name="Data Manager", amount="2473.38", income=True)
    allowance = a_transaction(
        seed_user, name="Health Insurance Allowance", amount="100.00", income=True,
    )
    db.session.commit()
    return line, salary, allowance


def payment_on_the_cards_statement(seed_user, card, on):
    """The $200.00 as the card's own statement shows it."""
    shown = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount="200.00", posted_on=on, description="CAPITAL ONE MOBILE PYMT",
        merchant="CAPITAL ONE MOBILE PYMT",
    )
    db.session.commit()
    return shown


class ReconcilePage:
    """An account's Reconcile page as its owner has it.

    Attributes:
        page: What the browser holds now, a
            :class:`~tests._bank_page.BankPage`.
        script: Whether the page's script is running.  With none, a list of his items is the one
            ``?open=`` draws in the page, and a press is answered with a page.
    """

    def __init__(self, client, account, *, script=True, **asked):
        """Open *account*'s page at the address *asked* spells."""
        self.script = script
        self.page = BankPage.opened(client, account, **asked)
        assert self.page.status == 200

    def picks(self, line, *amounts, **said):
        """Open *line*'s list of items with exactly those of *amounts* ticked.

        Args:
            line: The bank line.
            amounts: The items' amounts as the page signs them.
            said: What to answer with that tick, by the field's name.
        """
        self.redraws(line)
        values = [
            value for value in self.page.boxes(line.id, f"rows-{line.id}")
            if value.split(":")[2] in amounts
        ]
        assert len(values) == len(amounts), self.page.boxes(line.id, f"rows-{line.id}")
        return self.redraws(line, **{f"rows-{line.id}": values}, **said)

    def redraws(self, line, **said):
        """Fetch *line*'s list again, with *said* chosen, as a tick or a search does."""
        self.page = self.page.look(line.id, typed=said)
        assert self.page.status == 200, self.page.html[:400]
        return self

    def says(self, line):
        """Everything *line* says, its list and the questions in it among them."""
        return self.page.says(line.id)

    def posts(self, line):
        """What pressing Match on *line* would send, by name; the last of a name sent twice."""
        return dict(self.page.sent("Match", line.id, script=self.script)[1])

    def agrees_to(self, line):
        """Press Yes on *line*, which has one of its own, and hold it to being done."""
        self.page = self.page.press("Yes", line.id, script=self.script)
        assert self.page.refusals(line.id) == EMPTY_LIST
        assert line.id in self.page.ids("done")
        db.session.expire_all()

    def matches(self, line, **said):
        """Press Match on *line* with *said* chosen, and hold it to being done."""
        self._press(line, said)
        assert self.page.refusals(line.id) == EMPTY_LIST
        assert line.id in self.page.ids("done")

    def is_refused(self, line, **said):
        """Press Match on *line* with *said* chosen, hold it to a refusal, and return why."""
        self._press(line, said)
        assert line.id not in self.page.ids("done")
        assert self.page.refusals(line.id), "it is not done, and says nothing of why"
        return self.page.refusals(line.id)[0]

    def _press(self, line, said):
        """Press Match on *line*, and put what answers where the browser puts it."""
        stood = self.page
        answer = stood.press("Match", line.id, typed=said, script=self.script)
        assert answer.status == 200, answer.html[:400]
        self.page = answer if not self.script else BankPage(
            answer.client, answer.html, answer.status,
            fetched_into=(stood.tree, stood.line(line.id)),
        )
        db.session.expire_all()


def card_answer(line, payment, balance, already_in):
    """What choosing Yes or No about the card's *balance* sends on *line*'s form."""
    return {
        f"balance_answer-{line.id}-{payment.id}": [BalanceAnswer(balance, already_in).posted],
    }


def checking_answer(line, payment, balance, already_out):
    """What the answer about checking's *balance* sends there."""
    return {
        f"paying_balance_answer-{line.id}-{payment.id}":
            [BalanceAnswer(balance, already_out).posted],
    }
