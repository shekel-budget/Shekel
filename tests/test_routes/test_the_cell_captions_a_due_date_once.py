"""The day a grid cell says its item is due: one rule, two surfaces, no query.

``grid/_transaction_cell.html`` says `` -- due m/d`` when a row's ``due_date``
is not the PAYDAY of the paycheck it is filed in, in the title and the label a
screen reader reads.  **It was a line under the amount until step#7066**, whose
decision keeps a line there for a bill its owner pays by hand alone
(ruling#7687, ruling#7694; ``test_grid/test_the_bills_he_pays_are_lit.py``).
Two surfaces draw that
cell -- the desktop grid's row macro on a page render, and
``routes/_render_helpers.render_transaction_cell`` on every HTMX swap -- and
until pay-calendar plan step **C4-a-1** both answered the question the same
wrong way: the template read ``t.pay_period.start_date``, a lazy relationship
load issued from inside the render.

**Nothing graded any of it**, which is why this file exists.  ``grep -rn "Due:"
tests/`` came back empty the day C4-a-1 changed the line, so the whole
11,250-test suite was green either way.

**And the first fix was a bare context variable, which an adversarial review
measured as no fix at all**: Jinja's default ``Undefined`` compares unequal to
a date WITHOUT raising, so a surface that forgot to publish the payday
captioned every dated row silently.  A map each surface published, which raised
when one did not, held it from then until step#6533.  The cell now asks
``grid_view_service.due_caption`` of the part it draws, which carries its own
paycheck, so a surface has nothing to forget.

Three properties:

* a row due AWAY from its payday says its day, on BOTH surfaces, and draws no
  line for it on either;
* a row due ON its payday says none, on both;
* and the page's ``budget.pay_periods`` query count does not grow when the same
  rows are spread across more paychecks, which is what keeps the template off
  the database.
"""

from datetime import date, timedelta

from app.extensions import db
from tests._test_helpers import (
    add_txn,
    capture_sql_statements,
    freeze_today,
)

_ONE_DAY = timedelta(days=1)

#: The day every render below is taken on -- inside ``seed_periods``' first
#: paycheck (2026-01-02 .. 2026-01-15), so the grid draws that column.
_RENDER_DAY = date(2026, 1, 5)


def _pay_period_selects(statements):
    """Return the captured statements that SELECT from ``budget.pay_periods``.

    Args:
        statements: ``(statement, parameters)`` pairs from
            :func:`~tests._test_helpers.capture_sql_statements`.

    Returns:
        The subset whose text reads that table.  A joined load counts: the
        point is how many times the render asks the table anything, not how it
        spells the ask.
    """
    return [
        text for text, _ in statements
        if "budget.pay_periods" in text
        and text.lstrip().upper().startswith("SELECT")
    ]


class TestTheCaptionShowsOnlyWhenTheDueDateIsNotThePayday:
    """The rule itself, on the page and on the fragment."""

    def test_the_page_captions_a_row_due_away_from_its_payday(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """Payday 2026-01-02, due 2026-01-08: the label says so, and no line does."""
        freeze_today(monkeypatch, _RENDER_DAY)
        add_txn(
            db.session, seed_user, seed_periods[0], "away from payday",
            "25.00", due_date=date(2026, 1, 8),
        )
        db.session.commit()

        with app.app_context():
            response = auth_client.get("/grid?periods=3")

        assert response.status_code == 200
        assert b'aria-label="away from payday: $25.00 -- Projected -- due 1/8"' in response.data
        assert b"Due:" not in response.data and b"bill-words" not in response.data

    def test_the_page_captions_nothing_for_a_row_due_on_its_payday(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """Payday 2026-01-02, due 2026-01-02: no caption at all.

        **This is the assertion that fails when the DECISION goes wrong** --
        when a surface publishes a map built against the wrong paydays, or
        against a row set that does not include this row.  A test asserting
        only the POSITIVE case above would pass in either state.  The map being
        absent ENTIRELY is caught one class down, where it raises.
        """
        freeze_today(monkeypatch, _RENDER_DAY)
        add_txn(
            db.session, seed_user, seed_periods[0], "on the payday",
            "25.00", due_date=seed_periods[0].start_date,
        )
        db.session.commit()

        with app.app_context():
            response = auth_client.get("/grid?periods=3")

        assert response.status_code == 200
        assert b'aria-label="on the payday: $25.00 -- Projected"' in response.data
        assert b" -- due " not in response.data

    def test_the_fragment_captions_a_row_due_away_from_its_payday(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """The HTMX cell swap answers the page's question the same way.

        The two surfaces resolve the payday differently by design -- the page
        macro is already drawing that paycheck's column, and the fragment
        resolves it through the owner's calendar -- so what they must agree on
        is the ANSWER, which is what these two fragment tests grade.
        """
        freeze_today(monkeypatch, _RENDER_DAY)
        txn = add_txn(
            db.session, seed_user, seed_periods[0], "away from payday",
            "25.00", due_date=date(2026, 1, 8),
        )
        db.session.commit()

        with app.app_context():
            response = auth_client.get(f"/transactions/{txn.id}/cell")

        assert response.status_code == 200
        assert b'aria-label="away from payday: $25.00 -- Projected -- due 1/8"' in response.data
        assert b"Due:" not in response.data and b"bill-words" not in response.data

    def test_the_fragment_captions_nothing_for_a_row_due_on_its_payday(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """The fragment's half of the negative case (see the page's)."""
        freeze_today(monkeypatch, _RENDER_DAY)
        txn = add_txn(
            db.session, seed_user, seed_periods[0], "on the payday",
            "25.00", due_date=seed_periods[0].start_date,
        )
        db.session.commit()

        with app.app_context():
            response = auth_client.get(f"/transactions/{txn.id}/cell")

        assert response.status_code == 200
        assert b'aria-label="on the payday: $25.00 -- Projected"' in response.data
        assert b" -- due " not in response.data


def test_spreading_the_rows_over_six_paychecks_adds_no_query(
    app, auth_client, seed_user, seed_periods, monkeypatch,
):
    """One paycheck's rows, then six paychecks' rows: the same query count.

    The template does not query, and this is what says so.  Asserted as an
    INVARIANT between two renders rather than as a count, because a count is a
    number someone has to maintain and every legitimate change to the route
    breaks it.  What cannot legitimately change is that drawing rows from six
    paychecks asks ``budget.pay_periods`` no more often than drawing rows from
    one: the render derives the owner's calendar, and everything after that
    reads the value.

    **What this guards is the INTERMEDIATE state, and saying so is the
    point.**  It passes on the merge base too, and that is not a defect in
    it: there the template DOES read ``t.pay_period`` per cell, but the
    cash-ledger loader's ``joinedload(pay_period)`` had already warmed
    SQLAlchemy's identity map for those very rows, so the reads cost
    nothing extra and the count is flat either way.  Measured 2026-08-27 on
    the merge base: 29 statements and 4 ``budget.pay_periods`` reads for
    BOTH renders.

    Delete that eager load without moving the template -- which is the
    half-done shape of this change, and the one a future edit is most
    likely to land in -- and the counts diverge: 30 statements / 3 reads for
    one paycheck against 35 / 8 for six.  **That** is what fails here, and
    it is worth guarding precisely because neither half alone looks wrong.

    (``expire_all`` runs before the second render and does NOT make the
    template's read visible on its own: that render's own cash fold reloads
    the rows before the first cell is drawn.  This docstring claimed
    otherwise until an adversarial review measured it.)
    """
    freeze_today(monkeypatch, _RENDER_DAY)
    for index in range(6):
        add_txn(
            db.session, seed_user, seed_periods[0], f"first paycheck {index}",
            "25.00", due_date=date(2026, 1, 8),
        )
    db.session.commit()

    with app.app_context():
        one_paycheck, narrow = capture_sql_statements(
            lambda: auth_client.get("/grid?periods=6"),
        )
    assert one_paycheck.status_code == 200

    for index in range(6):
        add_txn(
            db.session, seed_user, seed_periods[index], f"spread {index}",
            "25.00", due_date=seed_periods[index].start_date + _ONE_DAY,
        )
    db.session.commit()
    db.session.expire_all()

    with app.app_context():
        six_paychecks, wide = capture_sql_statements(
            lambda: auth_client.get("/grid?periods=6"),
        )
    assert six_paychecks.status_code == 200

    # Not vacuous: the second render really did draw more rows, in more
    # columns, than the first.
    assert six_paychecks.data.count(b" -- due ") > one_paycheck.data.count(
        b" -- due ",
    )
    assert len(_pay_period_selects(wide)) == len(
        _pay_period_selects(narrow),
    )
