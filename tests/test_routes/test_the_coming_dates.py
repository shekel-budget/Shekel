"""
Shekel Budget App -- the list of what is due next is what the save leaves

Step#5216, its task#5690 (**ruling#5860**).  An edit page lists the occurrences still to be
paid with the dates the save would leave them, and names the one that takes the date typed.
Each case states the list by hand, then saves the same form and holds the rows to it: a list
that parts from its save fails here, whichever of the two is wrong.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Each case is monthly on the 25th from Feb 25
unless it says otherwise, so its rows are Feb 25 (the 1st place), Mar 25 (2nd) and Apr 25
(3rd), over a $100.00 bill and over a transfer to savings.
"""

from datetime import date

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_form_refusals import bounds_are_the_loans
from app.schemas.validation import (
    TemplateUpdateSchema,
    TransferTemplateUpdateSchema,
)
from app.services.balance_at import BalanceContext
from app.services.coming_dates import ComingDates, coming_dates
from app.services.line_places import DefinitionLine
from app.services.recurring_definition import UnsavedDefinition
from app.utils.dates import display_today
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_a_line_re_dated import _monthly, _pay, _rows
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved, _url
from tests.test_routes.test_card_books_open_inside_a_paycheck import _card_opened
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_PAYCHECK,
    _set_up,
)
from tests.test_routes.test_card_repeating_row_moved import _move, _row_of, _standing
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_the_next_due_pick import _press

_FEB_25 = date(2026, 2, 25)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with _held_at(date(2026, 2, 16)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit form the case is over."""
    return request.param


def _listed(client, definition, **typed) -> ComingDates:
    """What the edit form lists with *typed* over what it renders."""
    page = client.get(f"{_url(definition)}/edit").data.decode()
    payload = [pair for pair in form_fields(page, _url(definition)) if pair[0] not in typed]
    schema = (
        TransferTemplateUpdateSchema() if isinstance(definition, TransferTemplate)
        else TemplateUpdateSchema()
    )
    data = schema.load(MultiDict([*payload, *typed.items()]))
    db.session.expire_all()
    ctx = BalanceContext.build(definition.user_id)
    return coming_dates(
        DefinitionLine.of(definition, ctx, display_today()), data["recurrence"],
        UnsavedDefinition(
            to_account_id=data.get(
                "to_account_id", getattr(definition, "to_account_id", None),
            ),
            account_id=data.get("account_id"),
            from_account_id=data.get("from_account_id"),
        ),
        dated_by_its_loan=bounds_are_the_loans(definition, ctx),
    )


def _short(day):
    """*day* as a case writes it: ``"Feb 25"``."""
    return None if day is None else f"{day:%b %-d}"


def _pairs(listed):
    """The list as ``(due now, due once saved)``."""
    return [(_short(one.due_now), _short(one.due_after)) for one in listed.dates]


def _holds(client, definition, expected, **typed):
    """Assert the list is *expected*, then that saving the same form leaves just those rows.

    *expected* is ``(due now, due once saved)`` pairs.  A date past the saved paychecks has no
    paycheck to sit in, so no row of its own yet: the list holds it and the save cannot.
    """
    listed = _listed(client, definition, **typed)
    assert listed.refusal is None
    assert _pairs(listed) == expected

    _saved(client, definition, **typed)

    assert sorted(
        (row.occurs_on, row.pay_period_id) for row in _rows(definition).values()
        if not row.is_deleted and not row.status.is_immutable
    ) == [
        (one.due_after, one.paycheck.period_id) for one in listed.dates
        if one.paycheck is not None
    ]
    return listed


def _takes_it(listed):
    """The place that takes the date typed, and the ones the owner may pick."""
    taking = [one.place_in_line for one in listed.dates if one.takes_the_date]
    return taking, [one.place_in_line for one in listed.dates if one.could_take_the_date]


@pytest.mark.usefixtures("seed_periods")
class TestTheDatesAreTheSaves:
    """What each coming one's date becomes, and that the save agrees."""

    def test_nothing_changed(self, auth_client, seed_user, kind):
        """The five next ones, on their own dates; May's and June's have no paycheck yet."""
        listed = _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), ("Apr 25", "Apr 25"),
            ("May 25", "May 25"), ("Jun 25", "Jun 25"),
        ])

        assert [one.paycheck is None for one in listed.dates] == [
            False, False, False, True, True,
        ]
        assert _takes_it(listed) == ([], [])

    def test_a_date_months_ahead(self, auth_client, seed_user, kind):
        """Apr 20 typed: the two before it stay, April's takes it, the later ones follow."""
        listed = _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), ("Apr 25", "Apr 20"),
            ("May 25", "May 20"), ("Jun 25", "Jun 20"),
        ], starts_on="2026-04-20")

        assert _takes_it(listed) == ([3], [1, 2, 3])

    def test_the_first_one_picked_for_it(self, auth_client, seed_user, kind):
        """The same date for February's: April's is due Jun 20, past the saved paychecks."""
        listed = _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Apr 20"), ("Mar 25", "May 20"), ("Apr 25", "Jun 20"),
            ("May 25", "Jul 20"), ("Jun 25", "Aug 20"),
        ], starts_on="2026-04-20", next_due_taken_by="1")

        assert _takes_it(listed) == ([1], [1, 2, 3])

    def test_the_day_a_later_one_leaves(self, auth_client, seed_user, kind):
        """Mar 25 typed for February's: March's follows to Apr 25, so Mar 25 is free."""
        listed = _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Mar 25"), ("Mar 25", "Apr 25"), ("Apr 25", "May 25"),
            ("May 25", "Jun 25"), ("Jun 25", "Jul 25"),
        ], starts_on="2026-03-25", next_due_taken_by="1")

        assert _takes_it(listed) == ([1], [1, 2])

    def test_a_date_gone_by(self, auth_client, seed_user, kind):
        """Feb 10 typed on Feb 16 is "the 10th": February's keeps Feb 25, and no pick is offered."""
        listed = _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 10"), ("Apr 25", "Apr 10"),
            ("May 25", "May 10"), ("Jun 25", "Jun 10"),
        ], starts_on="2026-02-10")

        assert _takes_it(listed) == ([], [])

    def test_a_paid_and_a_deleted_one(self, auth_client, seed_user, kind):
        """February is paid and March deleted: neither is listed, and neither comes back."""
        paying = _monthly(seed_user, kind, _FEB_25)
        _pay(auth_client, _row_of(paying, _FEB_25))
        _delete(auth_client, _row_of(paying, _MAR_25))

        _holds(auth_client, paying, [
            ("Apr 25", "Apr 28"), ("May 25", "May 28"), ("Jun 25", "Jun 28"),
            ("Jul 25", "Jul 28"), ("Aug 25", "Aug 28"),
        ], starts_on="2026-04-28")

    def test_one_moved_by_hand(self, auth_client, seed_user, seed_periods, kind):
        """April put in Apr 10's paycheck stays there, on its own day."""
        paying = _monthly(seed_user, kind, _FEB_25)
        _move(auth_client, _row_of(paying, _APR_25), seed_periods[7])

        listed = _holds(auth_client, paying, [
            ("Feb 25", "Feb 28"), ("Mar 25", "Mar 28"), ("Apr 25", "Apr 25"),
            ("May 25", "May 28"), ("Jun 25", "Jun 28"),
        ], starts_on="2026-02-28")

        assert listed.dates[2].paycheck.period_id == seed_periods[7].id

    def test_an_end_date(self, auth_client, seed_user, kind):
        """Stopped on Mar 31 the list ends at March's, and April's row goes."""
        _holds(auth_client, _monthly(seed_user, kind, _FEB_25), [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"),
        ], recurrence_end_mode="on_date", end_date="2026-03-31")

    def test_an_end_taken_away(self, auth_client, seed_user, kind):
        """Twice only, then for good: April's was in no plan, so it has no date now."""
        paying = _monthly(seed_user, kind, _FEB_25)
        _saved(
            auth_client, paying,
            recurrence_end_mode="after_occurrences", max_occurrences="2",
        )

        _holds(auth_client, paying, [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"), (None, "Apr 25"),
            (None, "May 25"), (None, "Jun 25"),
        ], recurrence_end_mode="never")

    def test_the_list_goes_on_past_the_one_typed_for(self, auth_client, seed_user, kind):
        """From Jan 25, still unpaid: April's is the 4th, so two after it make six."""
        listed = _holds(auth_client, _monthly(seed_user, kind, date(2026, 1, 25)), [
            ("Jan 25", "Jan 25"), ("Feb 25", "Feb 25"), ("Mar 25", "Mar 25"),
            ("Apr 25", "Apr 20"), ("May 25", "May 20"), ("Jun 25", "Jun 20"),
        ], starts_on="2026-04-20")

        assert _takes_it(listed) == ([4], [1, 2, 3, 4])

    def test_an_archived_one(self, auth_client, seed_user, kind):
        """Its unpaid rows are hidden and still owed once it is brought back."""
        paying = _monthly(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")

        listed = _listed(auth_client, paying, starts_on="2026-03-28")

        assert _pairs(listed) == [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 28"), ("Apr 25", "Apr 28"),
            ("May 25", "May 28"), ("Jun 25", "Jun 28"),
        ]

    def test_a_loans_own_payment(self, auth_client, seed_user):
        """Due the 25th into a loan due the 1st: any save of it puts it on the loan's days.

        The loan's next installment is Mar 1, March's; February's 1st has passed, so
        February stays on the 25th.
        """
        paying = _standing(
            seed_user, _loan(seed_user, date(2025, 12, 10)), _FEB_25, price="100.00",
        )

        _holds(auth_client, paying, [
            ("Feb 25", "Feb 25"), ("Mar 25", "Mar 1"), ("Apr 25", "Apr 1"),
            ("May 25", "May 1"), ("Jun 25", "Jun 1"),
        ], name="Renamed")


class TestABillMovedOntoACard:
    """The page knows whose form it is, so a move is dated from today (finding#4884).

    A bill every paycheck, moved from checking on Jan 22 to a card whose books open Jan 20.
    Jan 16's paycheck keeps its bill either way: it comes onto the card today, after the
    opening.
    """

    @pytest.mark.parametrize("ended", [False, True], ids=["its row there", "none yet"])
    def test_the_paycheck_in_progress_is_listed(
        self, seed_user, seed_periods, request, ended,
    ):
        """*ended*: it stopped on Jan 10, and the move starts it again."""
        del seed_periods
        with _held_at(date(2026, 1, 22)):
            client = request.getfixturevalue("auth_client")
            card = _card_opened(seed_user, date(2026, 1, 20))
            bill = _set_up(
                client, seed_user, seed_user["account"], _EVERY_PAYCHECK,
                starts_on="2026-01-02",
            )
            for row in _rows(bill).values():
                if row.occurs_on == date(2026, 1, 2):
                    _pay(client, row)
            if ended:
                _saved(client, bill, recurrence_end_mode="on_date", end_date="2026-01-10")
            moved = {"account_id": str(card.id), "recurrence_end_mode": "never"}

            listed = _listed(client, bill, **moved)
            assert [_short(one.due_after) for one in listed.dates] == [
                "Jan 16", "Jan 30", "Feb 13", "Feb 27", "Mar 13",
            ]
            assert [one.due_now is None for one in listed.dates] == [ended] * 5

            _saved(client, bill, **moved)
            assert [
                row.occurs_on for row in sorted(
                    _rows(bill).values(), key=lambda row: row.occurs_on,
                )
                if not row.is_deleted and not row.status.is_immutable
            ][:5] == [one.due_after for one in listed.dates]


@pytest.mark.usefixtures("seed_periods")
class TestASaveThatIsRefused:
    """The list says why, in the save's own words, and shows no dates."""

    def test_a_date_past_the_end(self, auth_client, seed_user, kind):
        """Stopped on Mar 31 with Apr 20 typed."""
        listed = _listed(
            auth_client, _monthly(seed_user, kind, _FEB_25), starts_on="2026-04-20",
            recurrence_end_mode="on_date", end_date="2026-04-10",
        )

        assert listed == ComingDates(refusal=(
            "This stops repeating on Apr 10, 2026, before the next due date you chose, "
            "Apr 20, 2026. Choose an earlier due date or a later end date."
        ))
