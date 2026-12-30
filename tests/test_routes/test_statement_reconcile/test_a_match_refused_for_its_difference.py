"""A match refused because nobody said what to do with its difference comes back as it was left.

task#7669 of step#1928.  An edit inside a card is what Apply does with it (ruling#7666), so rows
ticked and left, their sum not the bank's, are sent like any other card.  The door asks what to do
with the difference before it writes one, and the card that comes back has to hold the rows, both
totals and that question: until then it came back shut, holding the app's own suggestion.

**The example**, made up.  The bank deposits $2,573.43, and the paycheck's two rows are $2,473.38
and $100.00.  2,473.38 + 100.00 = $2,573.38, five cents short.

Every press posts what the page rendered, with each pane put in it where htmx puts it.
"""

import re
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatusEnum
from app.extensions import db
from app.services.row_valuation import settled_figure
from tests._events import matches
from tests._filed_lines import an_unexplained_outflow
from tests._ledger_rows import a_transaction
from tests._statement_forms import (
    card_markup,
    consent_options,
    pressing,
    reconcile_form_fields,
)
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests.test_routes._reconcile_page import (
    ReconcilePage,
    a_payroll_deposit,
    a_swipe_a_rule_files,
    apply_action,
    row_tokens,
    words_of,
)

_SALARY, _ALLOWANCE = "2473.38", "100.00"


def _card(page, line):
    """What a browser holds of *line*'s card: ``(open or not, tab, act, rows ticked, agreed)``."""
    markup = card_markup(page, line.id)
    fields = reconcile_form_fields(markup)
    said = dict(fields)
    return (
        f'id="rec-card-{line.id}"\n         open' in markup,
        said[f"tab-{line.id}"],
        said[f"act-{line.id}"],
        sorted(value.split(":")[2] for name, value in fields if name == f"rows-{line.id}"),
        said.get(f"consent-{line.id}"),
    )


def _sums(page, line):
    """What *line*'s pane says its two sides and their difference come to."""
    [sums] = re.findall(r'class="rec-sums small">(.*?)</div>', card_markup(page, line.id), re.S)
    return re.findall(r"\$[\d,.]+", sums)


def _applied_before_the_redraw(client, page, line, amount):
    """Tick the row of *amount* and press Apply before the pane is priced again; the answer.

    The pane still holds what was agreed to about the rows ticked before.
    """
    [token] = [
        token for token in row_tokens(page.page, line.id) if token.split(":")[2] == amount
    ]
    fields = pressing(reconcile_form_fields(page.page), line.id, "match")
    response = client.post(
        apply_action(page.page),
        data=MultiDict([("csrf_token", "x")] + fields + [(f"rows-{line.id}", token)]),
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    page.page = response.get_data(as_text=True)
    return words_of(page.page)


class TestItComesBackAsItWasLeft:
    """The rows, both totals and what the difference can become, and nothing sent by itself."""

    @pytest.mark.parametrize("script", [True, False], ids=["script", "no script"])
    def test_its_rows_are_ticked_and_the_next_press_records_it(
        self, auth_client, seed_user, script,
    ):
        """Refused for the five cents; then those are written to the salary row, and it is made."""
        line, salary, allowance = a_payroll_deposit(seed_user)
        page = ReconcilePage(auth_client, seed_user["account"]).picks(
            line, _SALARY, _ALLOWANCE,
        )
        said = page.applies(line, script=script)

        assert "0 applied, 1 refused" in said
        assert "Nothing was applied." in said
        assert "a difference of +0.05. Either correct the one you know is wrong, or choose" in said
        assert not matches()
        # Open on MATCH, both rows ticked, no act stated, and nothing agreed to for him.
        assert _card(page.page, line) == (True, "match", "", [_ALLOWANCE, _SALARY], None)
        assert _sums(page.page, line) == ["$2,573.43", "$2,573.38", "$0.05"]
        [to_the_salary] = [
            value for value in consent_options(page.page, line.id)
            if value.startswith(f"0.05@transaction:{salary.id}:")
        ]

        said = page.applies(line, script=script, **{f"consent__{line.id}": to_the_salary})
        assert "1 applied" in said
        assert len(matches()) == 1
        # 2,573.43 - 100.00 = $2,473.43 on the salary, and the allowance as it was.
        assert settled_figure(salary) == Decimal("2473.43")
        assert settled_figure(allowance) == Decimal("100.00")

    def test_a_card_not_sent_is_drawn_as_new(self, auth_client, seed_user):
        """Only what the press refused comes back: rows ticked on a card left out do not."""
        line, _, _ = a_payroll_deposit(seed_user)
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, _SALARY, _ALLOWANCE)
        page.applies()

        assert _card(page.page, line)[0] is False
        assert "rec-match-waiting" in card_markup(page.page, line.id)

    def test_match_pressed_with_no_row_ticked_comes_back_shut(self, auth_client, seed_user):
        """There was nothing of his to keep, and no difference to ask about."""
        line, _, _ = a_payroll_deposit(seed_user)
        page = ReconcilePage(auth_client, seed_user["account"])
        said = page.applies(line)

        assert "1 refused" in said
        assert _card(page.page, line)[0] is False

    def test_rows_that_move_money_the_other_way_come_back_shut(self, auth_client, seed_user):
        """No answer about the difference would record it, so nothing is asked."""
        line, _, _ = a_payroll_deposit(seed_user)
        a_transaction(seed_user, name="Water", amount="45.00")
        db.session.commit()
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, "-45.00")
        said = page.applies(line)

        assert "they are not the same movement" in said
        assert _card(page.page, line)[0] is False


    def test_a_press_that_applied_a_card_says_what_it_did_with_it(self, auth_client, seed_user):
        """The control for "Nothing was applied.": a paid bill on the bank's own day moves none."""
        day = seed_user["bootstrap_period"].start_date
        line = a_bank_line(seed_user, an_import(seed_user), amount="-180.00", posted_on=day)
        a_transaction(
            seed_user, name="Electricity", amount="180.00",
            status=StatusEnum.DONE, settled_on=day,
        )
        db.session.commit()
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, "-180.00")
        said = page.applies(line)

        assert "1 applied" in said
        assert "Everything that was applied confirmed a day you already had." in said
        assert "Nothing was applied." not in said


class TestWhatWasAgreedToIsAnotherFigure:
    """A row ticked after the agreement, and Apply pressed before the pane was priced again."""

    def test_the_difference_is_another_one(self, auth_client, seed_user):
        """$100.05 was agreed to over the salary alone; with the allowance it is $0.05."""
        line, _, _ = a_payroll_deposit(seed_user)
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, _SALARY)
        page.redraws(line, **{f"consent__{line.id}": "100.05"})
        assert _card(page.page, line)[-1] == "100.05"
        said = _applied_before_the_redraw(auth_client, page, line, _ALLOWANCE)

        assert "+100.05 and now comes to +0.05. Choose again what to do with" in said
        assert "Reload the page" not in said
        assert not matches()
        assert _card(page.page, line) == (True, "match", "", [_ALLOWANCE, _SALARY], None)

    def test_there_is_no_difference_now(self, auth_client, seed_user):
        """$2,573.38 is the two rows exactly, so the next press alone records it."""
        line, salary, _ = a_payroll_deposit(seed_user, amount="2573.38")
        page = ReconcilePage(auth_client, seed_user["account"]).picks(line, _SALARY)
        page.redraws(line, **{f"consent__{line.id}": "100.00"})
        said = _applied_before_the_redraw(auth_client, page, line, _ALLOWANCE)

        assert "+100.00 and now adds up exactly. Press Match again to record it." in said
        assert "Reload the page" not in said
        assert _card(page.page, line) == (True, "match", "", [_ALLOWANCE, _SALARY], "0.00")

        assert "1 applied" in page.applies(line)
        assert settled_figure(salary) == Decimal("2473.38")


class TestTheAppsOwnSuggestion:
    """The card's sentence stays the app's, so nothing presses it for rows that are the owner's."""

    @staticmethod
    def _offers(page, line):
        """Whether *line*'s card has the one-click OK, and whether an "OK all" reaches it."""
        markup = card_markup(page.page, line.id)
        return "data-rec-one-click" in markup, "data-sweep-class" in markup

    def test_a_suggested_match_whose_owner_picked_another_row(self, auth_client, seed_user):
        """The Water bill is suggested and the Gas ticked: its OK would send the Gas."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-45.00", description="CITY WATER",
            posted_on=seed_user["bootstrap_period"].start_date,
        )
        a_transaction(seed_user, name="Water", amount="45.00")
        a_transaction(seed_user, name="Gas", amount="40.00")
        db.session.commit()
        page = ReconcilePage(auth_client, seed_user["account"])
        assert self._offers(page, line) == (True, True)
        said = page.picks(line, "-40.00").applies(line)
        # -45.00 less -40.00 is -5.00, and one row has one thing to do about it.
        assert (
            "a difference of -5.00. Tick the box to write your bank's figure to it. "
            "Nothing was changed."
        ) in said

        assert _card(page.page, line) == (True, "match", "", ["-40.00"], None)
        assert self._offers(page, line) == (False, False)
        # A fresh page is the suggestion again.
        fresh = ReconcilePage(auth_client, seed_user["account"])
        assert _card(fresh.page, line)[3] == ["-45.00"]
        assert self._offers(fresh, line) == (True, True)

    def test_a_rule_that_files_the_line(self, auth_client, seed_user):
        """It opens on the tab it was left on, not on the rule's Add, and no other card does."""
        envelope, line = a_swipe_a_rule_files(seed_user)
        beside = an_unexplained_outflow(seed_user, merchant="Food Lion", amount="-54.12")
        a_rule(seed_user, "Food Lion", template_id=envelope.template_id)
        a_transaction(seed_user, name="Paint", amount="30.00")
        db.session.commit()
        page = ReconcilePage(auth_client, seed_user["account"])
        assert _card(page.page, line)[:2] == (False, "add")
        assert self._offers(page, line) == (True, True)
        page.picks(line, "-30.00").applies(line)

        assert _card(page.page, line) == (True, "match", "", ["-30.00"], None)
        assert self._offers(page, line) == (False, False)
        assert _card(page.page, beside)[:2] == (False, "add")
        assert self._offers(page, beside) == (True, True)
