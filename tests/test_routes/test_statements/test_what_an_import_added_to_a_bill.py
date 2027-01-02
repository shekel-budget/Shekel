"""What an import says of a charge it added to a paid bill: its message, Done, the log.

step#8039, ruling#8048: a charge that is exactly what was left of a bill he paid is added to the
bill at import, with an Undo.  Electric is planned at $120.00 and the bank took $70.00 of it on
the paycheck's first day.  Which charges are added is the service's own file
(``test_the_rest_of_a_bill.py``).
"""

from decimal import Decimal
import html

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.utils.log_events import EVT_STATEMENT_RULES_FILED
from tests._bank_page import BankPage
from tests._electric_in_parts import stands_at
from tests._events import match_on, payments_of, shown, undone_by
from tests._filed_lines import an_envelope
from tests._plans import a_plan, day_of
from tests._statement_rows import a_rule
from tests._test_helpers import LogCapture
from tests._undo_question import undo
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _flash_toasts, _payload

#: What the message ends with: where each line is, on the page the import lands on.
_WHERE = "  Each is under Done on this page, with an Undo."


def _taken_short(seed_user, name, planned, taken):
    """A bill the bank took less of than was planned, which paid it; committed."""
    bill = a_plan(seed_user, name, planned)
    shown(
        bill, on=day_of(seed_user), amount=-Decimal(taken),
        difference=Decimal(planned) - Decimal(taken),
    )
    db.session.commit()
    return bill


@pytest.fixture(name="electric")
def _electric(seed_user):
    """Electric, with $50.00 left of its $120.00."""
    return _taken_short(seed_user, "Electric", "120.00", "70.00")


def _import(client, seed_user, *lines):
    """Import *lines*, each ``(amount, store)`` on the paycheck's third day.

    Returns:
        The message, in the words he reads, and the page the import lands on.
    """
    answer = upload_statement(client, seed_user["account"].id, _payload(entries=[
        (day_of(seed_user, 2), amount, f"POINT OF SALE DEBIT L340 {store.upper()} ({store})")
        for amount, store in lines
    ]))
    page = BankPage.answering(client, answer)
    (said,) = [said for _, said in _flash_toasts(page.html) if "Recorded" in said]
    return html.unescape(said), page


_REST = ("-50.00", "Duke Energy")


class TestOneChargeThatIsTheRest:
    """A file of one line, and no rule anywhere."""

    @pytest.mark.usefixtures("electric")
    def test_the_message_names_the_bill_and_the_charge(self, auth_client, seed_user):
        """No rule filed it and no item matched it, and the message claims neither."""
        said, _ = _import(auth_client, seed_user, _REST)

        assert (
            "  1 of the new lines was exactly what was left of a bill you had paid, and was "
            f"added to it: Electric ($50.00).{_WHERE}"
        ) in said
        assert "standing rules" not in said
        assert "already had" not in said

    def test_done_says_it_and_its_undo_takes_the_charge_back(
        self, auth_client, seed_user, electric,
    ):
        """The bill stays Paid at $70.00, and the line offers what it is the rest of."""
        _, page = _import(auth_client, seed_user, _REST)

        (line_id,) = [one for one in page.ids("done") if "added at import" in page.row(one)]
        assert "Electric, added at import" in page.row(line_id)
        assert page.buttons(line_id) == ["Undo"]
        assert len(payments_of(electric)) == 2

        undo(
            auth_client, f"/accounts/{seed_user['account'].id}/statements/reconcile/release",
            match_id=undone_by(match_on(line_id)),
        )

        db.session.expire_all()
        assert len(payments_of(electric)) == 1
        assert stands_at(electric, StatusEnum.DONE)
        page = BankPage.opened(auth_client, seed_user["account"])
        assert "the rest of Electric, $50.00 of $120.00" in page.row(line_id)

    @pytest.mark.usefixtures("electric")
    def test_the_statements_page_lists_it(self, auth_client, seed_user):
        """By the bill's name, with what it is and what its Undo leaves."""
        _import(auth_client, seed_user, _REST)

        page = " ".join(auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements",
        ).get_data(as_text=True).split())

        listed = page[page.index('id="filed-at-import"'):]
        assert "<div>Electric</div>" in listed
        assert (
            "a line that was exactly what was left of a bill you had paid was added to that bill"
        ) in listed
        assert "A bill a charge was added to stays paid, without that charge." in listed


@pytest.mark.usefixtures("electric")
class TestBesideOthers:
    """A file of several lines."""

    def test_two_bills_are_each_named_with_their_charge(self, auth_client, seed_user):
        """$65.00 was taken of Water's $95.00, so $30.00 of it was left."""
        _taken_short(seed_user, "Water", "95.00", "65.00")

        said, _ = _import(auth_client, seed_user, _REST, ("-30.00", "City"))

        assert (
            "  2 of the new lines were exactly what was left of bills you had paid, and were "
            "added to them: "
        ) in said
        assert "Electric ($50.00)" in said
        assert "Water ($30.00)" in said

    def test_a_rules_sentence_leaves_it_out(self, auth_client, seed_user):
        """The rule filed $41.10 of the $91.10, and the log says each part."""
        a_rule(seed_user, "Kroger", template_id=an_envelope(seed_user).template_id)
        db.session.commit()

        with LogCapture("app.routes.accounts.statements") as events:
            said, _ = _import(auth_client, seed_user, _REST, ("-41.10", "Kroger"))

        assert (
            "added to it: Electric ($50.00).  Your standing rules filed 1 as purchases, -41.10 "
            f"in total.{_WHERE}"
        ) in said
        (event,) = events.find_all(EVT_STATEMENT_RULES_FILED)
        assert (
            event.filed_count, event.filed_total, event.bill_charge_count,
            event.bill_charges_total,
        ) == (2, "-91.10", 1, "-50.00")
