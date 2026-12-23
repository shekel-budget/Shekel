"""ADD's box, "this is a separate purchase": where it is drawn and what it sends.

Card step#4856, ruling#5151.  A line that could be a row the owner has already
written down is listed beside those rows, and ADD asks them to say it is none of
them.  What the box is worth is graded in
``test_statement_match/test_held_where_the_owner_files_it.py``; what only a
render and a browser's own submission can grade is here.
"""

import re
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.models.transaction_entry import TransactionEntry
from app.routes.accounts._statement_doors import submitted_batch
from app.schemas.validation.statement_reconcile import reconcile_payload
from app.schemas.validation.statements import StatementBatchSchema
from app.services.statement_match import (
    ReviewedRow,
    RowKind,
    as_reviewed,
    as_reviewed_line,
    review_set,
)
from app.utils.error_fragments import DESIGNED_FRAGMENT_HEADER
from tests._cards import add_card
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_forms import (
    reconcile_form_fields,
    reconcile_offerable,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_purchase,
    a_rule,
    a_scope,
    a_transaction,
    an_envelope,
    an_import,
)

from ._helpers import _choosing, _page, _post

MERCHANT = "Food Lion"


def _held_url(account_id, line_id):
    """Return where the ADD tab asks for its list again."""
    return f"/accounts/{account_id}/statements/reconcile/line/{line_id}/held"


def _a_charge(seed_user, statement=None, **overrides):
    """Stage a ``$54.12`` Food Lion charge, varied by *overrides*."""
    fields = {
        "amount": "-54.12", "merchant": MERCHANT,
        "posted_on": seed_user["bootstrap_period"].start_date,
        "description": f"POINT OF SALE DEBIT L340 ({MERCHANT})",
    }
    fields.update(overrides)
    return a_bank_line(
        seed_user, statement or an_import(seed_user), **fields,
    )


def _card(page, line_id):
    """Return one card's own markup out of the page."""
    found = re.search(
        rf'id="rec-card-{line_id}".*?</details>', page, flags=re.DOTALL,
    )
    assert found is not None, f"the page draws no card for line {line_id}"
    return found.group(0)


def _box(document, line_id):
    """Return the value of the ONE box *document* draws for a line, or ``None``."""
    values = [
        value for name, value in reconcile_offerable(document)
        if name == f"separate-{line_id}"
    ]
    assert len(values) <= 1, f"{len(values)} boxes for one line: {values}"
    return values[0] if values else None


def _is_ticked(document, line_id):
    """Return whether a browser would send that box as it stands."""
    return f"separate-{line_id}" in dict(reconcile_form_fields(document))


def _token(purchase, version_id=1):
    """Return a logged purchase as the page must carry it: money leaving."""
    return ReviewedRow(
        kind=RowKind.PURCHASE, row_id=purchase.id,
        cash_amount=-purchase.amount, version_id=version_id,
    ).token


class TestThePageDrawsTheBox:
    """On the card, beside the rows it is about."""

    def test_a_held_purchase_is_listed_with_one_UNTICKED_box(
        self, auth_client, db, seed_user,
    ):
        """The box is worth the row beside it, and sends nothing until ticked."""
        logged = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
        )
        line = _a_charge(seed_user)
        db.session.commit()

        card = _card(_page(auth_client, seed_user), line.id)

        assert _box(card, line.id) == _token(logged)
        assert not _is_ticked(card, line.id)
        assert "This is a separate purchase, not any of those rows." in card
        assert "Groceries: Food Lion -$50.00" in card

    def test_ONE_box_carries_every_row_listed(
        self, auth_client, db, seed_user,
    ):
        """Two purchases named for the store, one answer about both."""
        groceries = an_envelope(seed_user)
        logged = [
            a_purchase(
                seed_user, groceries, amount=amount, description=MERCHANT,
            )
            for amount in ("50.00", "12.00")
        ]
        line = _a_charge(seed_user)
        db.session.commit()

        card = _card(_page(auth_client, seed_user), line.id)

        assert set(_box(card, line.id).split(",")) == {
            _token(purchase) for purchase in logged
        }

    def test_a_card_with_nothing_held_draws_none(
        self, auth_client, db, seed_user,
    ):
        """The control, and the place a later list goes is there all the same."""
        an_envelope(seed_user)
        line = _a_charge(seed_user)
        db.session.commit()

        card = _card(_page(auth_client, seed_user), line.id)

        assert _box(card, line.id) is None
        assert f'id="held-{line.id}"' in card

    def test_a_REFUND_and_a_DEPOSIT_are_asked_in_their_own_words(
        self, auth_client, db, seed_user,
    ):
        """Neither is a purchase, and only the refund could name an envelope."""
        improvement = an_envelope(seed_user, name="Home Improvement")
        a_purchase(
            seed_user, improvement, amount="-20.00", description="Amazon",
        )
        a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
        statement = an_import(seed_user)
        refund = _a_charge(
            seed_user, statement, amount="28.29", merchant="Amazon",
            description="POINT OF SALE L340 (Amazon)",
        )
        deposit = _a_charge(
            seed_user, statement, amount="2600.00", merchant="Some Employer",
            description="ACH CREDIT PAYROLL",
        )
        a_rule(seed_user, "Amazon", template_id=improvement.template_id)
        db.session.commit()

        page = _page(auth_client, seed_user)

        assert "This is a separate refund, not any" in _card(page, refund.id)
        assert "This is separate income, not any" in _card(page, deposit.id)
        assert _box(_card(page, deposit.id), deposit.id) is not None

    def test_CASH_BACK_on_a_card_is_asked_as_a_redemption(
        self, auth_client, db, seed_user,
    ):
        """It lowers what the card is owed and is not income (ruling#5048).

        A redemption under the card's Cash back item since step#1038
        (ruling#5568, the owner's word that it changed), so the box says so.
        """
        card_account = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("-800.00"),
        )
        a_transaction(
            seed_user, name="Cash back", amount="14.00", income=True,
            account=card_account,
        )
        line = _a_charge(
            seed_user,
            an_import(
                seed_user, card_account,
                source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
            ),
            amount="15.00", merchant="CASH BACK", description="CASH BACK",
        )
        db.session.commit()

        page = auth_client.get(
            f"/accounts/{card_account.id}/statements/reconcile",
        ).get_data(as_text=True)

        card = _card(page, line.id)
        assert "Add records this as cash back redeemed under" in " ".join(
            card.split(),
        )
        assert "This is a separate redemption, not any of those rows." in card
        assert _box(card, line.id) is not None


class TestNoOneClickOKWhereTheBooksMayHoldIt:
    """A rule names a home, so the card would otherwise carry its own OK."""

    @pytest.mark.parametrize("held", (True, False))
    def test_the_summary_offers_an_OK_only_with_nothing_held(
        self, auth_client, db, seed_user, held,
    ):
        """And with something held, the card opens on the pane that lists it."""
        groceries = an_envelope(seed_user)
        if held:
            a_purchase(
                seed_user, groceries, amount="50.00", description=MERCHANT,
            )
        line = _a_charge(seed_user)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        db.session.commit()

        card = _card(_page(auth_client, seed_user), line.id)

        assert ("data-rec-one-click" in card) is not held
        assert ("ok", str(line.id)) in reconcile_offerable(card), (
            "the panel's own button still needs the box it points at"
        )
        assert (f"verb-{line.id}", "add") in reconcile_form_fields(card)


class TestPickingAnotherEnvelopeAsksAgain:
    """The server answers; nothing on the page works it out."""

    @pytest.fixture(name="household")
    def _household(self, app, seed_user):  # pylint: disable=unused-argument
        """An envelope holding ``$50.00`` under another store's name."""
        household = an_envelope(seed_user, name="Household")
        a_purchase(seed_user, household, amount="50.00", description="Target")
        return household

    @staticmethod
    def _asked(auth_client, seed_user, line, fields):
        """Post one card's fields to the list's own door, and return it."""
        return auth_client.post(
            _held_url(seed_user["account"].id, line.id),
            data=MultiDict(fields),
        )

    def test_the_select_asks_the_door_and_fills_the_cards_own_element(
        self, auth_client, db, seed_user,
    ):
        """The wiring a browser follows, whose target is on the page."""
        an_envelope(seed_user)
        line = _a_charge(seed_user)
        db.session.commit()

        card = _card(_page(auth_client, seed_user), line.id)
        select = re.search(r"<select[^>]*data-destination[^>]*>", card).group(0)

        assert f'hx-post="{_held_url(seed_user["account"].id, line.id)}"' in select
        assert f'hx-target="#held-{line.id}"' in select
        assert card.count(f'id="held-{line.id}"') == 1

    def test_the_rows_in_the_envelope_PICKED_come_back(
        self, auth_client, db, seed_user, household,
    ):
        """A card with no box gets one, and the page submits it when ticked."""
        line = _a_charge(seed_user)
        db.session.commit()
        page = _page(auth_client, seed_user)
        card = _card(page, line.id)
        assert _box(card, line.id) is None

        answered = self._asked(auth_client, seed_user, line, _choosing(
            reconcile_form_fields(card), f"destination-{line.id}",
            str(household.id),
        ))

        assert answered.status_code == 200
        pane = answered.get_data(as_text=True)
        assert "Household: Target -$50.00" in pane
        assert not _is_ticked(pane, line.id)

        pressed = _post(
            auth_client, seed_user,
            _choosing(
                reconcile_form_fields(page), f"destination-{line.id}",
                str(household.id),
            ) + [
                ("ok", str(line.id)),
                (f"separate-{line.id}", _box(pane, line.id)),
            ],
            page, pane=pane,
        )

        assert pressed.status_code == 200
        filed = db.session.query(TransactionEntry).filter_by(
            description=MERCHANT,
        ).one()
        assert filed.transaction_id == household.id
        assert filed.amount == Decimal("54.12")

    @pytest.mark.parametrize("picked", ("", "new"))
    def test_an_envelope_that_holds_nothing_empties_the_list(
        self, auth_client, db, seed_user, household, picked,
    ):
        """Moving off Household leaves nothing to ask about."""
        line = _a_charge(seed_user)
        db.session.commit()

        answered = self._asked(
            auth_client, seed_user, line, [(f"destination-{line.id}", picked)],
        )

        assert answered.status_code == 200
        assert answered.get_data(as_text=True).strip() == ""

    def test_an_answer_STANDS_while_it_covers_every_row_and_not_after(
        self, auth_client, db, seed_user, household,
    ):
        """R-BI3: what was submitted comes back where it is still on offer.

        The owner ticks the box over the ``$61.00`` their rule's envelope
        holds.  Moving to Pets, which holds nothing, leaves the same one row,
        and their answer with it.  Moving to Household adds a row they were
        never asked about, so the box is theirs to tick again.
        """
        groceries = an_envelope(seed_user)
        a_purchase(seed_user, groceries, amount="61.00", description="Aldi")
        pets = an_envelope(seed_user, name="Pets")
        line = _a_charge(seed_user)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        db.session.commit()
        card = _card(_page(auth_client, seed_user), line.id)
        ticked = reconcile_form_fields(card) + [
            (f"separate-{line.id}", _box(card, line.id)),
        ]

        def after_picking(envelope):
            answered = self._asked(auth_client, seed_user, line, _choosing(
                ticked, f"destination-{line.id}", str(envelope.id),
            ))
            assert answered.status_code == 200
            return answered.get_data(as_text=True)

        assert _is_ticked(after_picking(pets), line.id)
        moved = after_picking(household)
        assert not _is_ticked(moved, line.id)
        assert "Household: Target" in moved and "Groceries: Aldi" in moved

    def test_a_body_no_page_wrote_is_refused_where_the_list_goes(
        self, auth_client, db, seed_user,
    ):
        """400, marked so htmx draws the sentence rather than dropping it."""
        line = _a_charge(seed_user)
        db.session.commit()

        answered = self._asked(
            auth_client, seed_user, line, [(f"destination-{line.id}", "-7")],
        )

        assert answered.status_code == 400
        assert answered.headers[DESIGNED_FRAGMENT_HEADER] == "1"
        assert "That is not a place a purchase can go." in answered.get_data(
            as_text=True,
        )

    def test_a_line_that_is_not_this_accounts_to_ADD_is_a_404(
        self, auth_client, db, seed_user, seed_second_user, household,
    ):
        """Someone else's charge, asked about on the owner's own account and on
        theirs; and one the app has since suggested a match for.  The same body
        about the owner's own open charge is answered, so the door is there.
        """
        statement = an_import(seed_user)
        line = _a_charge(seed_user, statement)
        suggested = _a_charge(
            seed_user, statement, amount="-50.00", merchant="Target",
            sequence_in_group=1,
        )
        theirs = _a_charge(seed_second_user)
        db.session.commit()

        def status(account_id, asked):
            return auth_client.post(
                _held_url(account_id, asked.id),
                data={f"destination-{asked.id}": str(household.id)},
            ).status_code

        mine = seed_user["account"].id
        assert status(mine, line) == 200
        assert status(mine, suggested) == 404
        assert status(mine, theirs) == 404
        assert status(seed_second_user["account"].id, theirs) == 404


class TestARowOnAnotherAccountIsAskedAboutToo:
    """A card's page, and a purchase written down as paid from Checking (step#5197)."""

    @pytest.fixture(name="card_account")
    def _card_account(self, app, seed_user):  # pylint: disable=unused-argument
        """The owner's credit card, whose statement the charge is on."""
        return add_card(seed_user, "Everyday Card")

    def test_the_card_lists_it_and_the_press_carries_the_answer(
        self, auth_client, db, seed_user, card_account,
    ):
        """$50.00 on Checking for the card's $54.12: listed, refused, then answered."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        line = _a_charge(seed_user, an_import(seed_user, card_account))
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id,
            account=card_account,
        )
        db.session.commit()
        page = auth_client.get(
            f"/accounts/{card_account.id}/statements/reconcile",
        ).get_data(as_text=True)
        card = _card(page, line.id)

        assert _box(card, line.id) == _token(logged)
        assert (
            "Your records already hold 1 row(s) totalling -$50.00 leaving that "
            "you have matched to no bank line. Groceries: Food Lion ($50.00) is "
            "on Checking. If this line is that money, do not add it too. Change "
            "that row on the grid so it is on Everyday Card, and you can match "
            "it here. If the row gives you no way to change its account, delete "
            "it and record it once on Everyday Card."
        ) in " ".join(card.split())
        assert "data-rec-one-click" not in card

        def recorded():
            db.session.expire_all()
            return sorted(
                entry.amount for entry in db.session.query(TransactionEntry)
            )

        unanswered = reconcile_form_fields(page) + [("ok", str(line.id))]
        refused = _post(
            auth_client, seed_user, unanswered, page, account=card_account,
        )
        assert "was not added" in refused.get_data(as_text=True)
        assert recorded() == [Decimal("50.00")]

        _post(
            auth_client, seed_user,
            unanswered + [(f"separate-{line.id}", _box(card, line.id))],
            page, account=card_account,
        )
        assert recorded() == [Decimal("50.00"), Decimal("54.12")]

    @pytest.mark.parametrize("on_checking", ["Target", MERCHANT])
    def test_picking_an_envelope_finds_this_accounts_purchases_and_loses_no_other(
        self, auth_client, db, seed_user, card_account, on_checking,
    ):
        """$50.00 on the card and $60.00 on Checking, both in Household.

        The pick finds the card's own, whatever it is called.  The one on
        Checking is listed for its name alone (ruling#6153), and then
        whichever envelope is picked.
        """
        household = an_envelope(seed_user, name="Household")
        here = a_purchase(
            seed_user, household, amount="50.00", description="Target",
            account=card_account,
        )
        there = a_purchase(
            seed_user, household, amount="60.00", description=on_checking,
        )
        line = _a_charge(seed_user, an_import(seed_user, card_account))
        db.session.commit()

        def after_picking(value):
            answered = auth_client.post(
                _held_url(card_account.id, line.id),
                data={f"destination-{line.id}": value},
            )
            assert answered.status_code == 200
            return answered.get_data(as_text=True)

        elsewhere, picked = after_picking("new"), after_picking(str(household.id))

        assert "Household: Target" in picked
        assert "Household: Target" not in elsewhere
        if on_checking == MERCHANT:
            named = "Household: Food Lion ($60.00) is on Checking."
            assert named in elsewhere and named in picked
            assert _box(elsewhere, line.id) == _token(there)
            assert _token(here) in _box(picked, line.id)
            assert _token(there) in _box(picked, line.id)
        else:
            assert elsewhere.strip() == ""
            assert "Checking" not in picked
            assert _box(picked, line.id) == _token(here)


class TestThePressCarriesWhatTheCardShowed:
    """The page's own bytes, read by Apply's own reader into the act."""

    @staticmethod
    def _batch(page, extra):
        """Return the batch Apply would build from *page* with *extra* pressed."""
        payload, silent = reconcile_payload(
            MultiDict(reconcile_form_fields(page) + extra),
        )
        assert silent == ()
        return submitted_batch(StatementBatchSchema().load(payload))

    @pytest.mark.parametrize("ticked", (True, False))
    def test_a_purchase_carries_the_line_and_only_a_TICKED_answer(
        self, auth_client, db, seed_user, ticked,
    ):
        """The day is the header's and the rows are the box's."""
        groceries = an_envelope(seed_user)
        a_purchase(seed_user, groceries, amount="50.00", description=MERCHANT)
        line = _a_charge(seed_user)
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        db.session.commit()
        page = _page(auth_client, seed_user)
        item = review_set(a_scope(seed_user)).creatable_line(line.id)

        batch = self._batch(page, [("ok", str(line.id))] + (
            [(f"separate-{line.id}", _box(page, line.id))] if ticked else []
        ))

        [creation] = batch.creations
        assert creation.transaction_id == groceries.id
        assert creation.reviewed_line == as_reviewed_line(item.line)
        assert creation.separate_from == (
            frozenset(as_reviewed(row) for row in item.already_held.rows)
            if ticked else frozenset()
        )
        assert item.already_held.is_answered_by(
            creation.separate_from,
        ) is ticked

    def test_a_deposit_carries_them_too(self, auth_client, db, seed_user):
        """The income door is asked about what it was shown as well."""
        a_transaction(seed_user, name="Salary", amount="2473.38", income=True)
        line = _a_charge(
            seed_user, amount="2600.00", merchant="Some Employer",
            description="ACH CREDIT PAYROLL",
        )
        db.session.commit()
        page = _page(auth_client, seed_user)
        [inflow] = review_set(a_scope(seed_user)).recordable_inflows

        [income] = self._batch(page, [
            ("ok", str(line.id)),
            (f"separate-{line.id}", _box(page, line.id)),
        ]).incomes

        assert income.reviewed_line == as_reviewed_line(inflow.line)
        assert inflow.already_held.is_answered_by(income.separate_from)
