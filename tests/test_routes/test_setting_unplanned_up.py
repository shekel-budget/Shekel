"""Setting money aside for what nobody has planned (step#6129, ruling#7573).

The form under New on the Recurring page: what it opens on, what one press of "Set it up"
saves, and what it refuses.  Then where the item shows once there is one: the New menu, its row
on the Recurring page and its edit form.  The average on both forms is graded in
``test_the_average_beside_unplanned.py``.

``seed_periods_today`` puts today in paycheck 4 of 10, so 5 is the next one.
"""

import re
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import (
    AcctTypeEnum,
    LeftoverAnswerEnum,
    RecurrenceUnitEnum,
)
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.recurrence import recurrence_spec
from app.utils.dates import day_with_year_if_not_this
from tests._cards import add_savings
from tests._definition_edits import as_flashed
from tests._definition_price import newest_price
from tests._dropdowns import read_dropdowns
from tests._statement_forms import form_fields
from tests._test_helpers import make_expense_template
from tests._unplanned import set_aside

_FORM = "/templates/unplanned/new"
_DOOR = "/templates/unplanned"

#: What each answer does for this money.
_CLOSES = "Carry Forward closes it, and what is left stays in checking."
_MOVES = (
    "Carry Forward moves what is left into the current paycheck. Putting it back yourself "
    "carries nothing."
)


def _open(client):
    """The form, as a browser that asks for it is shown it."""
    response = client.get(_FORM)
    assert response.status_code == 200
    return response.data.decode()


def _press(client, seed_user, **typed):
    """Press "Set it up" on the form as it opens, *typed* over it, and follow where it goes.

    The amount and the category open empty, so both are typed here unless a case types its own.
    """
    typed = {
        "amount": "350.00", "category_id": seed_user["categories"]["Groceries"].id, **typed,
    }
    fields = [pair for pair in form_fields(_open(client), _DOOR) if pair[0] not in typed]
    fields.extend(typed.items())
    return client.post(_DOOR, data=MultiDict(fields), follow_redirects=True)


def _items(seed_user):
    """Every item of the owner's that takes his one-time expenses, read afresh."""
    db.session.expire_all()
    return db.session.query(TransactionTemplate).filter_by(
        user_id=seed_user["user"].id, takes_one_time_expenses=True,
    ).all()


def _paychecks_of(item):
    """The paychecks *item* holds a row in, soonest first."""
    return [
        row.pay_period_id for row in db.session.query(Transaction)
        .filter_by(template_id=item.id, is_deleted=False).all()
    ]


def _dropdown(page, name):
    """The one dropdown of *page* that posts *name*."""
    found = [each for each in read_dropdowns(page).dropdowns if each.name == name]
    assert len(found) == 1
    return found[0]


class TestTheForm:
    """What it opens on."""

    def test_it_opens_with_the_name_and_nothing_he_has_to_say(
        self, auth_client, seed_periods_today,
    ):
        """The name is there to change; the amount and the category are his to give."""
        page = _open(auth_client)

        assert re.search(r'name="name"[^>]*value="Unplanned"', page)
        assert re.search(r'name="amount"[^>]*value=""', page)
        assert '<option value="" selected disabled>Choose one</option>' in page
        assert f"{len(seed_periods_today[:4])} finished paychecks" in page

    def test_it_starts_with_the_next_paycheck(self, auth_client, seed_periods_today):
        """This paycheck and each later one, in the order they come, on the next."""
        starts = _dropdown(_open(auth_client), "starts_with_period_id")

        said = [day_with_year_if_not_this(period.start_date) for period in seed_periods_today]
        assert starts.words == [
            f"{said[4]} (this paycheck)", f"{said[5]} (next paycheck)", *said[6:],
        ]
        assert starts.opens_on == f"{said[5]} (next paycheck)"

    @pytest.mark.usefixtures("seed_periods_today")
    def test_it_offers_the_two_answers_such_money_has(self, auth_client):
        """Never "Unpaid until paid": it is no bill.  It opens on Back to checking.

        Neither says he records purchases under it, as an envelope's do: they come out of it.
        """
        left_over = _dropdown(_open(auth_client), "leftover_answer_id")

        assert [(line.text, line.attributes["data-says"]) for line in left_over.lines] == [
            ("Back to checking", _CLOSES), ("Carries over", _MOVES),
        ]
        assert left_over.opens_on == "Back to checking"


class TestSettingItUp:
    """One press saves one expense, set aside in every paycheck from the one picked."""

    def test_it_is_set_aside_from_the_next_paycheck_on(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The form as it opens, with $350.00 and a category typed."""
        page = _press(auth_client, seed_user)

        assert as_flashed("'Unplanned' is set up.") in page.data
        [item] = _items(seed_user)
        assert (item.name, item.is_income, item.companion_visible) == ("Unplanned", False, False)
        assert newest_price(item) == Decimal("350.00")
        assert item.category_id == seed_user["categories"]["Groceries"].id
        assert item.newest_account_id == seed_user["account"].id
        assert item.leftover_answer_id == ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.BACK_TO_CHECKING,
        )
        spec = recurrence_spec(item.recurrence_rule)
        assert (spec.unit, spec.interval_n, spec.stated_day) == (
            RecurrenceUnitEnum.PERIOD, 1, seed_periods_today[5].start_date,
        )
        assert sorted(_paychecks_of(item)) == [period.id for period in seed_periods_today[5:]]

    def test_every_choice_he_changes_is_what_is_saved(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Another name, category, first paycheck and answer, this paycheck among them."""
        _press(
            auth_client, seed_user, name="Surprises", amount="280.50",
            category_id=seed_user["categories"]["Car Payment"].id,
            starts_with_period_id=seed_periods_today[4].id,
            leftover_answer_id=ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER),
        )

        [item] = _items(seed_user)
        assert (item.name, newest_price(item)) == ("Surprises", Decimal("280.50"))
        assert item.category_id == seed_user["categories"]["Car Payment"].id
        assert item.leftover_answer_id == ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.CARRIES_OVER,
        )
        assert sorted(_paychecks_of(item)) == [period.id for period in seed_periods_today[4:]]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_it_goes_on_the_account_his_grid_opens_on(self, auth_client, seed_user):
        """A second checking account the grid was set to open on, not the first one."""
        joint = add_savings(seed_user, "Joint")
        joint.account_type_id = ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
        seed_user["settings"].default_grid_account_id = joint.id
        db.session.commit()

        _press(auth_client, seed_user)

        [item] = _items(seed_user)
        assert item.newest_account_id == joint.id


@pytest.mark.usefixtures("seed_periods_today")
class TestWhatItRefuses:
    """Each is said on the page it lands on, and nothing is saved."""

    @pytest.mark.parametrize("typed", [
        pytest.param({"amount": ""}, id="no amount"),
        pytest.param({"category_id": ""}, id="no category"),
        pytest.param({"amount": "-1.00"}, id="an amount below zero"),
    ])
    def test_a_box_left_empty_or_wrong(self, auth_client, seed_user, typed):
        """The browser holds these; one sent anyway is refused in the app's usual words."""
        page = _press(auth_client, seed_user, **typed)

        assert b"Please correct the highlighted errors and try again." in page.data
        assert not _items(seed_user)

    def test_a_bills_answer(self, auth_client, seed_user):
        """The form does not offer it, so only a hand-made request sends it."""
        _press(auth_client, seed_user, leftover_answer_id=ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        ))

        assert not _items(seed_user)

    def test_a_paycheck_that_is_not_his(self, auth_client, seed_user, seed_second_periods):
        """Another owner's paycheck is as unknown to him as one that never was."""
        page = _press(
            auth_client, seed_user, starts_with_period_id=seed_second_periods[0].id,
        )

        assert (
            b"The paycheck picked under Starts with is not on your schedule." in page.data
        )
        assert not _items(seed_user)

    def test_a_category_that_is_not_his(self, auth_client, seed_user, seed_second_user):
        """Another owner's category is refused as it is on the recurring form."""
        page = _press(
            auth_client, seed_user,
            category_id=seed_second_user["categories"]["Groceries"].id,
        )

        assert b"Invalid category." in page.data
        assert not _items(seed_user)

    def test_a_grid_that_opens_on_savings(self, auth_client, seed_user):
        """The balance it protects is a checking account's."""
        seed_user["settings"].default_grid_account_id = add_savings(seed_user).id
        db.session.commit()

        page = _press(auth_client, seed_user)

        assert as_flashed(
            "'Unplanned' is the money you set aside for one-time expenses, so it has to be on "
            "a checking account.",
        ) in page.data
        assert not _items(seed_user)
        assert db.session.query(Transaction).count() == 0

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_name_he_has_already(self, auth_client, seed_user):
        """A bill of his called that, in the category picked: one name is one item."""
        make_expense_template(
            db.session, seed_user, name="unplanned", amount="20.00", category_key="Groceries",
        )
        db.session.commit()

        page = _press(auth_client, seed_user)

        assert as_flashed(
            f"You already have unplanned on {seed_user['account'].name}. Use another name.",
        ) in page.data
        assert not _items(seed_user)
        assert as_flashed("'Odds and ends' is set up.") in _press(
            auth_client, seed_user, name="Odds and ends",
        ).data

    def test_a_second_one(self, auth_client, seed_user, seed_periods_today):
        """While he has one, neither the form nor its press makes another."""
        fields = MultiDict([
            *form_fields(_open(auth_client), _DOOR),
            ("amount", "350.00"),
            ("category_id", seed_user["categories"]["Groceries"].id),
        ])
        item, _rows = set_aside(seed_user, seed_periods_today[5], name="Surprises")

        for page in (
            auth_client.get(_FORM, follow_redirects=True),
            auth_client.post(_DOOR, data=fields, follow_redirects=True),
        ):
            assert as_flashed(
                "You already set money aside for one-time expenses, as 'Surprises', and there "
                "can be only one at a time. Archive 'Surprises' first.",
            ) in page.data
        assert [each.id for each in _items(seed_user)] == [item.id]

    def test_an_owner_with_no_account_to_set_it_aside_in(self, auth_client, seed_user):
        """Every account closed: the page says where to add one."""
        seed_user["account"].is_active = False
        db.session.commit()

        page = auth_client.get(_FORM, follow_redirects=True)

        assert b"Unplanned is money set aside in a checking account" in page.data


class TestWhereItShows:
    """The New menu, its row on the Recurring page, and its edit form."""

    def test_new_offers_it_while_there_is_none(self, auth_client, seed_user, seed_periods_today):
        """Gone from the menu once it is set up, and back once it is archived."""
        def offered():
            return f'href="{_FORM}"' in auth_client.get("/templates").data.decode()

        assert offered()
        item, _rows = set_aside(seed_user, seed_periods_today[5])
        assert not offered()
        auth_client.post(f"/templates/{item.id}/archive")
        assert offered()

    def test_its_row_says_what_it_is_for_and_offers_no_bills_answer(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """An ordinary envelope's row says nothing of it and offers all three answers."""
        set_aside(seed_user, seed_periods_today[5])
        make_expense_template(
            db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            is_envelope=True,
        )
        db.session.commit()

        page = auth_client.get("/templates").data.decode()

        its_own, gas = (
            re.search(rf'<tr[^>]*data-sort-name="{name}".*?</tr>', page, re.DOTALL).group(0)
            for name in ("unplanned", "gas")
        )
        assert "One-time expenses come out of it" in its_own
        assert "One-time expenses" not in gas
        assert _answers_offered(its_own) == ["Back to checking", "Carries over"]
        assert _answers_offered(gas) == [
            "Back to checking", "Carries over", "Unpaid until paid",
        ]

    def test_its_edit_form_offers_no_bills_answer(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The answer a save would refuse is not one it shows."""
        item, _rows = set_aside(seed_user, seed_periods_today[5])

        page = auth_client.get(f"/templates/{item.id}/edit").data.decode()

        assert re.findall(
            r'leftover-choice__name">([^<]+)<.*?leftover-choice__says">([^<]+)<',
            page, re.DOTALL,
        ) == [("Back to checking", _CLOSES), ("Carries over", _MOVES)]


def _answers_offered(row):
    """The answers the menu under an expense's name lists, in its order."""
    return re.findall(r'hx-post="[^"]*/leftover-answer">([^<]+)</button>', row)
