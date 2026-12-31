"""What a press answers with: exactly the lines it pressed, as the records hold them now.

One function draws a line for the page, for a press's answer and for the read that catches the
page up, so a line cannot say one thing after a press and another after a reload.
"""

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    Consent,
    OpenedAsk,
    ReviewedBatch,
    TransferCreation,
    apply_reviewed,
    refused_transfers,
    skip_line,
    unskip_line,
)
from app.services.statement_match._came_back import FormEcho, refusal_reasons
from app.services.statement_match._page import lines_now
from app.services.statement_match._waiting import Standing
from tests._empty import EMPTY_TUPLE
from tests._events import matched
from tests._made_transfers import a_card, a_savings_opening_after
from tests._plans import a_plan
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import counting_calls
from tests.test_services.test_statement_match.test_page._the_page import ids, the_page


def _two_lines(seed_user):
    """A $180.00 line his Electricity is suggested for, and a $31.34 one nothing answers."""
    statement = an_import(seed_user)
    a_plan(seed_user, "Electricity", "180.00")
    lines = [
        a_bank_line(seed_user, statement, amount="-180.00", merchant="Duke Energy"),
        a_bank_line(
            seed_user, statement, amount="-31.34", merchant="La Cocina", sequence_in_group=1,
        ),
    ]
    db.session.commit()
    return lines


def _now(seed_user, *lines, owner=None, account=None, echo=FormEcho()):
    """*lines* as they stand now."""
    ctx = BalanceContext.build((owner or seed_user)["user"].id)
    return lines_now(
        ctx, (account or seed_user["account"]).id, [line.id for line in lines], echo,
    )


def test_a_line_that_was_answered_is_done(seed_user):
    """The other line is not in the answer: it was not pressed."""
    power, _lunch = _two_lines(seed_user)
    skip_line(power.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    now = _now(seed_user, power)

    assert ids(now.done) == [power.id]
    assert now.waiting.lines == EMPTY_TUPLE


def test_a_line_that_was_refused_is_back_in_its_list(seed_user):
    """With the reason, and as the page itself would draw it."""
    _power, lunch = _two_lines(seed_user)
    echo = FormEcho(reasons={lunch.id: "Pick an envelope."})

    now = _now(seed_user, lunch, echo=echo)

    (line,) = now.waiting.lines
    assert (line.standing, line.refusal) == (Standing.UNANSWERED, "Pick an envelope.")
    assert now.done == EMPTY_TUPLE
    assert now.waiting.lines == the_page(seed_user, echo=echo).waiting.unanswered


def test_a_transfer_the_books_refuse_comes_back_as_it_was_left(seed_user):
    """He said the $180.00 is no Electricity but money sent to Savings, whose books open later.

    The line leaves the shared Yes, open on Transfer with Savings picked, and says why in the
    words of the door that refused it.
    """
    power, _lunch = _two_lines(seed_user)
    savings, _opened = a_savings_opening_after(seed_user, power.posted_on)
    db.session.commit()
    batch = ReviewedBatch(
        matches=(), creations=(), incomes=(), skips=(),
        transfers=(TransferCreation(line_id=power.id, other_account_id=savings.id),),
        consent=Consent.TICKED,
    )
    outcome = apply_reviewed(batch, a_scope(seed_user))
    db.session.commit()
    (item,) = outcome.refused

    (line,) = _now(seed_user, power, echo=FormEcho(
        refused_transfers=refused_transfers(batch, outcome), reasons=refusal_reasons(outcome),
    )).waiting.lines

    assert (line.standing, line.is_open) == (Standing.ALONE, True)
    assert line.refusal == item.reason
    assert line.choices.transfer.chosen.account_id == savings.id


def test_a_line_whose_answer_was_undone_waits_again(seed_user):
    """Its match is suggested for it again."""
    power, _lunch = _two_lines(seed_user)
    skipped = skip_line(power.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()
    unskip_line(skipped.skip_id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    assert ids(_now(seed_user, power).waiting.together) == [power.id]


def test_a_press_that_answered_everything_works_the_page_out_for_nothing(seed_user):
    """The review is most of what a page costs, and an answered line needs none of it."""
    power, lunch = _two_lines(seed_user)
    bill = a_plan(seed_user, "Lunch", "31.34")
    matched(lunch, bill)
    skip_line(power.id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    with counting_calls(("app.services.statement_match._page", "review_set")) as reviews:
        now = _now(seed_user, power, lunch)

    assert len(now.done) == 2
    assert reviews["review_set"] == 0


def test_a_line_opened_on_his_items_draws_them(seed_user):
    """*On my grid already* with no script: the page is asked to open that line.

    Electricity is not among them: it is suggested for the other line.
    """
    _power, lunch = _two_lines(seed_user)
    a_plan(seed_user, "Storage", "75.00")
    db.session.commit()

    now = _now(seed_user, lunch, echo=FormEcho(opened=OpenedAsk(line_id=lunch.id)))

    assert [row.name for row in now.opened.of(lunch.id).rows] == ["Storage"]


def test_another_accounts_line_and_another_owners_are_in_neither(seed_user, seed_second_user):
    """Asking for a line by its id tells nothing about one that is not his here."""
    power, lunch = _two_lines(seed_user)
    skip_line(lunch.id, seed_user["user"].id, seed_user["account"].id)
    card = a_card(seed_user)
    db.session.commit()

    on_the_card = _now(seed_user, power, lunch, account=card)
    a_strangers = _now(
        seed_user, power, lunch, owner=seed_second_user, account=seed_second_user["account"],
    )

    for now in (on_the_card, a_strangers):
        assert (now.done, now.waiting.lines) == (EMPTY_TUPLE, EMPTY_TUPLE)
