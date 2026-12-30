"""An ADD the app refuses, from the page's own form and back onto it.

Card step#4856.  What refuses one and where it is aimed again are graded in
``test_statement_match`` (``test_what_add_refuses``,
``test_an_add_that_came_back``).  These cases press what a browser would send,
and press again from the page that answers.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from tests._empty import EMPTY_LIST
from tests._events import all_events
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._statement_forms import reconcile_form_fields, reconcile_offerable
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests.test_routes._reconcile_page import choosing, press_apply, reconcile_page, reconcile_url


MERCHANT = "Food Lion"


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """Where the charge goes."""
    return an_envelope(seed_user)


@pytest.fixture(name="line")
def _line(request, seed_user):
    """A ``$54.12`` Food Lion charge, and an inbox with nothing beside it."""
    request.getfixturevalue("groceries")
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-54.12", merchant=MERCHANT,
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=1),
        description=f"POINT OF SALE DEBIT L340 ({MERCHANT})",
    )
    db.session.commit()
    return line


def _card(page, line_id):
    """Return one card's own markup out of the page."""
    found = re.search(
        rf'<details class="rec-card"\s+id="rec-card-{line_id}".*?</details>',
        page, flags=re.DOTALL,
    )
    assert found is not None, f"the page draws no card for line {line_id}"
    return found.group(0)


def _is_open(card):
    """Return whether the card's own element is drawn open."""
    return re.search(r"<details[^>]*?\sopen[\s>]", card) is not None


def _filed_in(page, line, destination, *more):
    """Return the whole form with *line* OK'd to be added to *destination*."""
    fields = choosing(
        reconcile_form_fields(page), f"destination-{line.id}", destination,
    )
    return choosing(fields, f"verb-{line.id}", "add") + [
        ("ok", str(line.id)), *more,
    ]


def _box(card, line):
    """Return the box this card draws, as a press that ticks it sends it."""
    [ticked] = [
        pair for pair in reconcile_offerable(card)
        if pair[0] == f"separate-{line.id}"
    ]
    return ticked


def _amounts():
    """Return every purchase on the books, by amount."""
    db.session.expire_all()
    return sorted(one.amount for one in all_events())


def _pressed(auth_client, seed_user, fields, page):
    """Press Apply and return the page that answers."""
    response = press_apply(auth_client, seed_user, fields, page)
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestARowLoggedWhileThePageWasOpen:
    """The page listed nothing; by the press there is `$50.00` it could be."""

    @pytest.fixture(name="answered")
    def _answered(self, auth_client, seed_user, groceries, line):
        """The first press: refused, and the page that answers it."""
        page = reconcile_page(auth_client, seed_user)
        assert f"separate-{line.id}" not in {
            name for name, _ in reconcile_offerable(page)
        }
        a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
        )
        db.session.commit()
        return _pressed(
            auth_client, seed_user,
            _filed_in(page, line, str(groceries.id)), page,
        )

    def test_nothing_is_added_and_the_receipt_says_why(self, line, answered):
        """The sentence, and the one purchase the owner had made."""
        assert _amounts() == [Decimal("50.00")]
        said = " ".join(answered.split())
        assert f"Food Lion, $54.12 on {line.posted_on}, was not added" in said
        assert "your records already hold $50.00 leaving" in said

    def test_the_card_comes_back_open_on_add_as_it_was_left(
        self, groceries, line, answered,
    ):
        """The envelope picked, the row listed, its box and its OK unticked."""
        card = _card(answered, line.id)
        fields = reconcile_form_fields(card)

        assert _is_open(card)
        assert (f"verb-{line.id}", "add") in fields
        assert (f"destination-{line.id}", str(groceries.id)) in fields
        assert "Groceries: weekly shop -$50.00" in card
        assert f"separate-{line.id}" not in dict(fields)
        assert "ok" not in dict(fields)

    def test_ticking_its_box_and_pressing_again_adds_it_once(
        self, auth_client, seed_user, line, answered,
    ):
        """From the page that answered, with nothing picked again."""
        card = _card(answered, line.id)

        after = _pressed(
            auth_client, seed_user,
            reconcile_form_fields(answered) + [
                ("ok", str(line.id)), _box(card, line),
            ],
            answered,
        )

        assert _amounts() == [Decimal("50.00"), Decimal("54.12")]
        assert f'id="rec-card-{line.id}"' not in after

    def test_pressing_again_without_the_box_is_refused_again(
        self, auth_client, seed_user, line, answered,
    ):
        """The control: the box is what the second press turned on."""
        _pressed(
            auth_client, seed_user,
            reconcile_form_fields(answered) + [("ok", str(line.id))],
            answered,
        )

        assert _amounts() == [Decimal("50.00")]


class TestWhatElseComesBack:
    """What was typed and ticked, wherever it is still on offer."""

    def test_a_new_envelopes_name_and_category(self, auth_client, seed_user, groceries, line):
        """Neither is the page's own default for this line."""
        a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        db.session.commit()
        rent = str(seed_user["categories"]["Rent"].id)
        page = reconcile_page(auth_client, seed_user)
        fields = _filed_in(page, line, "new")
        for name, value in (("envelope_name", "Shop"), ("category_id", rent)):
            assert (f"{name}-{line.id}", value) not in fields
            fields = choosing(fields, f"{name}-{line.id}", value)

        came_back = reconcile_form_fields(
            _card(_pressed(auth_client, seed_user, fields, page), line.id),
        )

        assert (f"destination-{line.id}", "new") in came_back
        assert (f"envelope_name-{line.id}", "Shop") in came_back
        assert (f"category_id-{line.id}", rent) in came_back
        assert db.session.query(Transaction).filter_by(name="Shop").count() == 0

    def test_a_name_left_blank_comes_back_blank(self, auth_client, seed_user, line):
        """Refused for having no name: pressed again it must not make an envelope called None."""
        rent = str(seed_user["categories"]["Rent"].id)
        page = reconcile_page(auth_client, seed_user)
        fields = _filed_in(page, line, "new")
        for name, value in (("envelope_name", ""), ("category_id", rent)):
            fields = choosing(fields, f"{name}-{line.id}", value)

        answered = _pressed(auth_client, seed_user, fields, page)

        assert "A new envelope needs both a name and a category" in " ".join(answered.split())
        came_back = reconcile_form_fields(_card(answered, line.id))
        assert (f"envelope_name-{line.id}", "") in came_back
        assert (f"category_id-{line.id}", rent) in came_back

    def test_a_box_ticked_over_every_row_still_listed_stays_ticked(
        self, auth_client, seed_user, groceries, line,
    ):
        """Refused for its day alone: the owner's answer about the rows holds."""
        a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)
        ticked = _box(_card(page, line.id), line)
        stale = (line.posted_on - timedelta(days=1)).isoformat()

        answer = _pressed(
            auth_client, seed_user,
            choosing(
                _filed_in(page, line, str(groceries.id), ticked),
                f"line-{line.id}", f"{line.id}:{stale}",
            ),
            page,
        )

        assert "the bank has restated the day" in answer
        assert _amounts() == [Decimal("50.00")]
        fields = reconcile_form_fields(_card(answer, line.id))
        assert ticked in fields
        assert (f"line-{line.id}", f"{line.id}:{line.posted_on}") in fields

    def test_a_deposit_with_its_rows(self, auth_client, seed_user):
        """`$2,473.38` written down, `$2,400.00` paid in."""
        deposit = a_bank_line(
            seed_user, an_import(seed_user), amount="2400.00",
            merchant="Some Employer", description="ACH CREDIT PAYROLL",
            posted_on=seed_user["bootstrap_period"].start_date,
        )
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)
        a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
        db.session.commit()

        answer = _pressed(
            auth_client, seed_user,
            choosing(
                reconcile_form_fields(page), f"verb-{deposit.id}", "add",
            ) + [("ok", str(deposit.id))],
            page,
        )
        card = _card(answer, deposit.id)

        assert "already hold $2,473.38 arriving" in answer
        assert _is_open(card)
        assert "This is separate income, not any" in card

        _pressed(
            auth_client, seed_user,
            reconcile_form_fields(answer) + [
                ("ok", str(deposit.id)), _box(card, deposit),
            ],
            answer,
        )
        assert sorted(
            row.name for row in db.session.query(Transaction).filter(
                Transaction.name.in_(("Salary", "Some Employer")),
            )
        ) == ["Salary", "Some Employer"]


class TestAPageDrawnBeforeThis:
    """Its form carries no day at all."""

    def test_it_is_refused_and_the_answer_can_be_pressed(
        self, auth_client, seed_user, groceries, line,
    ):
        """One more press, not a dead end."""
        page = reconcile_page(auth_client, seed_user)
        old = [
            pair for pair in _filed_in(page, line, str(groceries.id))
            if pair[0] != f"line-{line.id}"
        ]

        answer = _pressed(auth_client, seed_user, old, page)

        assert "did not say which day it showed you" in answer
        assert _amounts() == EMPTY_LIST

        _pressed(
            auth_client, seed_user,
            reconcile_form_fields(answer) + [("ok", str(line.id))], answer,
        )
        assert _amounts() == [Decimal("54.12")]


class TestACardTheLinkHadOpened:
    """``?open=`` draws a card on MATCH; its owner has since pressed ADD."""

    def test_a_refused_add_opens_it_on_add(self, auth_client, seed_user, groceries, line):
        """Drawn by the link it opens on MATCH, which is the control."""
        page = auth_client.get(
            f"{reconcile_url(seed_user['account'].id)}?open={line.id}",
        ).get_data(as_text=True)
        assert (f"verb-{line.id}", "match") in reconcile_form_fields(page)
        a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        db.session.commit()

        response = press_apply(
            auth_client, seed_user,
            _filed_in(page, line, str(groceries.id)), page, opened=line.id,
        )

        assert response.status_code == 200
        card = _card(response.get_data(as_text=True), line.id)
        assert _is_open(card)
        assert (f"verb-{line.id}", "add") in reconcile_form_fields(card)
        assert (f"verb-{line.id}", "match") not in reconcile_form_fields(card)


class TestARulesPickAndTheOwners:
    """One option is selected, and it is the owner's."""

    def test_the_owners_pick_stands_over_the_rules(self, auth_client, seed_user, groceries, line):
        """The rule names Groceries, and they filed this one under Pets."""
        pets = an_envelope(seed_user, name="Pets")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        db.session.commit()
        page = reconcile_page(auth_client, seed_user)
        assert (f"destination-{line.id}", str(groceries.id)) in (
            reconcile_form_fields(page)
        )
        a_purchase(seed_user, pets, amount="50.00", description="Target")
        db.session.commit()

        card = _card(
            _pressed(
                auth_client, seed_user,
                _filed_in(page, line, str(pets.id)), page,
            ),
            line.id,
        )

        select = re.search(
            r"<select[^>]*data-destination.*?</select>", card, flags=re.DOTALL,
        ).group(0)
        assert re.findall(r'value="([^"]*)" selected', select) == [str(pets.id)]
        assert "data-rec-one-click" not in card
