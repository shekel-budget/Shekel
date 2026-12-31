"""How the grid draws a tax return's two rows (a Decision on step#7648, task#7778).

Of a refund and the tax owed for one year, one comes to nothing every year: it draws no figure, as
a card's payment with nothing to pay does.  A year Shekel cannot work out yet draws none either,
and a small mark beside it says so.  A row marked paid at ``$0.00``, or typed at ``$0.00``, is its
owner's figure and prints.

``tests/_tax_returns.py``'s filer, **read on 2027-03-12**, the day a paycheck begins: 2026's
federal return gives $130.06 back, and the refund's row and the tax owed's are both in that
paycheck, on the 15th and the 16th.  The state's are in April's, which the phone's Plan tab draws:
$611.85 back.
"""

from datetime import date

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._grid_reads import by_id, grid_page
from tests._popups import bills_popup
from tests._statement_forms import form_fields
from tests._tax_returns import FEDERAL, STATE, row_of, tax_return_item, year_end_stub, years_of_pay
from tests._test_helpers import freeze_today
from tests._the_only import the_only
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed

_TODAY = date(2027, 3, 12)

_REFUND, _OWED = "Federal refund", "Federal tax owed"

#: Three paychecks, so the Plan tab's half-year holds April's and the table this one's.
_THREE = "?periods=3"


@pytest.fixture(name="job")
def _job(monkeypatch, seed_user):
    """The filer's job, today held first."""
    freeze_today(monkeypatch, _TODAY)
    return years_of_pay(seed_user, saved=40)


@pytest.fixture(name="rows")
def _rows(job, seed_user):
    """``{name: row}``: the federal pair in this paycheck, the state's in April's."""
    assert job.is_active
    made = [
        row_of(tax_return_item(seed_user, kind, date(2027, month, day), half))
        for kind, month in ((FEDERAL, 3), (STATE, 4))
        for half, day in ((TxnTypeEnum.INCOME, 15), (TxnTypeEnum.EXPENSE, 16))
    ]
    return {row.name: row for row in made}


def _not_worked_out(kind):
    """The sentence a row of *kind*'s return for 2026 says while the year isn't worked out."""
    return f"The {kind} return for 2026 isn't worked out yet, so nothing is counted for it."


def _seen(element):
    """The text of *element* that is drawn: none of what is held invisible or for a reader."""
    drawn = (
        held if isinstance(held, str) else _seen(held)
        for held in element.held
        if isinstance(held, str) or not {"invisible", "visually-hidden"} & held.classes
    )
    return " ".join(" ".join(drawn).split())


def _says(element):
    """What each mark in *element* says when it is pointed at."""
    return [
        child.attributes["data-bs-title"] for child in element.children
        if "text-accent" in child.classes
    ]


def _cell(page, row):
    """``(its label, what is drawn in it, what its marks say)`` of *row*'s cell in the table."""
    cell = dict(by_id(parsed(page)))[f"txn-cell-{row.id}-{row.pay_period_id}"]
    opener = the_only(list(cell.inside("txn-open")))
    chip = the_only(list(cell.inside("txn-chip")))
    return opener.attributes["aria-label"], _seen(opener), _says(chip)


def _phone_card(page, name):
    """``(its row, its figure, how many marks it has)`` of *name*'s card on a phone's list."""
    card = the_only([
        wrapper for wrapper in parsed(page).inside("mobile-card-wrapper")
        if name in " ".join(wrapper.texts())
    ])
    line = the_only(list(card.inside("mobile-txn-card")))
    figure = the_only(list(line.inside("font-mono")))
    return card, _seen(figure), len(list(line.inside("text-accent")))


def _said_in_its_window(client, row):
    """What the window a tap on *row*'s card opens says of the amount in its box.

    The box is described by it, so a screen reader reads the two together.
    """
    window = dict(by_id(parsed(bills_popup(client, row))))
    described = window[f"amount-{row.id}"].attributes.get("aria-describedby")
    return [] if described is None else [
        line.text() for said in described.split() for line in window[said].children
    ]


def _plan_row(page, row):
    """``(its figure, what its marks say)`` of *row*'s line in the Plan tab."""
    paycheck = dict(by_id(parsed(page)))[f"plan-period-{row.pay_period_id}"]
    line = the_only([
        line for line in paycheck.inside("list-group-item")
        if line.text().startswith(row.name)
    ])
    named, figure = line.children
    return _seen(figure), _says(named)


def test_the_half_that_comes_to_nothing_draws_no_figure(rows, auth_client):
    """The refund prints $130; the tax owed prints nothing, and its label and tick stay."""
    page = grid_page(auth_client, _THREE)

    label, drawn, notes = _cell(page, rows[_REFUND])
    assert "Federal refund: $130.06 -- Projected" in label
    assert (drawn, notes) == ("$130", EMPTY_LIST)

    label, drawn, notes = _cell(page, rows[_OWED])
    assert "Federal tax owed: $0.00 -- Projected" in label
    assert (drawn, notes) == ("", EMPTY_LIST)
    assert f'hx-post="/transactions/{rows[_OWED].id}/mark-done"' in page


def test_a_phone_draws_it_the_same_way(rows, auth_client):
    """This paycheck's cards, and April's lines on the Plan tab."""
    page = grid_page(auth_client, _THREE)

    assert _phone_card(page, _REFUND)[1:] == ("$130", 0)
    assert _phone_card(page, _OWED)[1:] == ("", 0)
    for name in (_REFUND, _OWED):
        assert _said_in_its_window(auth_client, rows[name]) == EMPTY_LIST
    assert _plan_row(page, rows["State refund"]) == ("$612", EMPTY_LIST)
    assert _plan_row(page, rows["State tax owed"]) == ("", EMPTY_LIST)


def test_a_year_not_worked_out_says_so_wherever_it_is_drawn(rows, job, auth_client):
    """The job off, all four rows draw no figure and a mark says which return and year.

    A phone has no pointer to hold over the mark, so there the item's window says it.
    """
    job.is_active = False
    db.session.commit()
    page = grid_page(auth_client, _THREE)

    for name in (_REFUND, _OWED):
        label, drawn, notes = _cell(page, rows[name])
        assert f"{name}: $0.00 -- Projected" in label
        assert (drawn, notes) == ("", [_not_worked_out("federal")])
        assert _phone_card(page, name)[1:] == ("", 1)
        assert _said_in_its_window(auth_client, rows[name]) == [_not_worked_out("federal")]
    for name in ("State refund", "State tax owed"):
        assert _plan_row(page, rows[name]) == ("", [_not_worked_out("state")])


def test_which_half_is_blank_follows_the_return(rows, job, auth_client):
    """A stub makes 2026 $20.00 owed: the bill prints it and the refund is the blank one."""
    year_end_stub(job, "8100.00")
    page = grid_page(auth_client, _THREE)

    assert _cell(page, rows[_OWED])[1] == "$20"
    assert _cell(page, rows[_REFUND])[1:] == ("", EMPTY_LIST)


def test_marked_paid_the_blank_one_prints_its_zero(rows, job, auth_client):
    """Paid at $0.00 is a record of paying nothing, so the cell a click swaps in prints it.

    And it waits for no year, so with the job off no mark says it does.
    """
    answer = auth_client.post(f"/transactions/{rows[_OWED].id}/mark-done")
    assert answer.status_code == 200
    job.is_active = False
    db.session.commit()

    label, drawn, notes = _cell(grid_page(auth_client, _THREE), rows[_OWED])
    assert "Federal tax owed: $0.00 -- Paid" in label
    assert (drawn, notes) == ("$0 \N{CHECK MARK}", EMPTY_LIST)


def test_a_zero_he_typed_prints(rows, job, auth_client):
    """The refund typed at $0.00 is his figure, and says nothing of the year even with none."""
    row, door = rows[_REFUND], f"/transactions/{rows[_REFUND].id}"
    drawn = auth_client.get(f"{door}/quick-edit").get_data(as_text=True)
    typed = {**dict(form_fields(drawn, door, attribute="hx-patch")), "estimated_amount": "0.00"}
    assert typed["estimated_amount_as_rendered"] == "130.06"
    assert auth_client.patch(door, data=typed).status_code == 200
    job.is_active = False
    db.session.commit()

    assert _cell(grid_page(auth_client, _THREE), row)[1:] == ("$0", EMPTY_LIST)


def test_a_companion_shown_one_is_told_too(app, rows, job, seed_companion):
    """A row of theirs opens no window, so what a tap unfolds under it says the sentence."""
    assert seed_companion
    rows[_REFUND].template.companion_visible = True
    job.is_active = False
    db.session.commit()

    page = sign_in_seed_companion(app).get("/companion/")
    assert page.status_code == 200
    card, *drawn = _phone_card(page.get_data(as_text=True), _REFUND)
    assert drawn == ["", 1]
    unfolded = the_only(list(card.inside("mobile-card-expansion")))
    assert [
        line.text() for line in unfolded.inside("text-muted") if line.tag == "p"
    ] == [_not_worked_out("federal")]
