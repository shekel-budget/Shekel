"""
Shekel Budget App -- Action-card status-dropdown pre-hint tests.

Grid audit D2 (ruled 2026-07-11, both halves): besides the designed
error fragments, the action cards' status dropdowns disable options the
state machine would reject from the row's CURRENT status, so an illegal
transition cannot be picked instead of failing after Save.  These tests
pin the disabled-option rendering per card; the legality table itself is
covered by ``tests/test_services/test_state_machine.py``.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.ref import AccountType, TransactionType
from app.services import account_service, transfer_service
from app.models.amount_ownership import AmountOwnership
from tests._test_helpers import one_off_row_of


def _create_expense(seed_user, seed_periods_today, *, is_envelope=False):
    """Insert a projected one-off expense for a full-edit GET."""
    expense_type = (
        db.session.query(TransactionType).filter_by(name="Expense").one()
    )
    txn = one_off_row_of(
        seed_periods_today[0],
        name="Prehint Expense",
        amount=Decimal("42.00"),
        user_id=seed_periods_today[0].user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=expense_type.id,
        category_id=seed_user["categories"]["Groceries"].id,
        is_envelope=is_envelope,
    )
    db.session.commit()
    return txn


def _option_tag(html, status_id):
    """Return the Status box's ``<option>`` tag chunk for *status_id*.

    Read inside the Status box alone: another of the card's dropdowns has
    options with the same numbers ("Money left over", step#6530).  Splitting on ``<option`` keeps each option's attributes in one
    chunk regardless of attribute order or line wrapping, so the
    assertions below cannot false-positive on a neighbouring option.
    """
    before, found, after = html.partition('name="status_id"')
    assert found, f"the fragment has no Status box: {before[:200]}"
    for chunk in after.partition("</select>")[0].split("<option")[1:]:
        tag = chunk.split(">", 1)[0]
        if f'value="{status_id}"' in tag:
            return tag
    raise AssertionError(f"no option for status id {status_id} in fragment")


class TestTransactionCardPreHint:
    """The transaction card's dropdown disables illegal transitions."""

    def test_projected_offers_every_status_but_credit(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """From Projected, no option is disabled but the type mismatch, whose title says why.

        A planned row is the only one whose card draws a Status box: a paid
        one's shows its payment (ruling#6495) and a cancelled one's offers
        Undo cancel (ruling#6686).  The assertion is the one plan step
        **balance:X-am** makes possible: Projected reaches every status, so
        what is greyed on an EXPENSE card is ``Received`` -- which the state
        machine allows and ``transaction_service.offerable_status_ids``
        removes, because an expense settles as Paid.  Credit was greyed beside
        it from task#3057 until step#1034 took it off the list (ruling#5810).

        Asserting the whole set rather than one option is what catches a status
        added to the enum with nobody deciding whether Projected may reach it.
        """
        with app.app_context():
            txn = _create_expense(seed_user, seed_periods_today)

            resp = auth_client.get(f"/transactions/{txn.id}/full-edit")
            assert resp.status_code == 200
            html = resp.data.decode()

            disabled = {
                member.value for member in StatusEnum
                if "disabled" in _option_tag(
                    html, ref_cache.status_id(member),
                )
            }
            assert disabled == {"Received"}, (
                f"expense card disables {sorted(disabled)}; expected only the "
                "type-mismatched settled status"
            )
            assert "Not reachable from Projected" in _option_tag(
                html, ref_cache.status_id(StatusEnum.RECEIVED),
            ), "a disabled option says why"


class TestTransferCardPreHint:
    """The transfer card's dropdown excludes transaction-only statuses."""

    def test_transfer_disables_received(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Received is disabled on a transfer's dropdown.

        The transfer transition map excludes it entirely (an income display
        convention), so it is never selectable regardless of the current
        status.
        """
        with app.app_context():
            savings_type = (
                db.session.query(AccountType).filter_by(name="Savings").one()
            )
            savings = account_service.create_account(
                account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=savings_type.id,
                    name="Prehint Savings",
                    anchor_balance=Decimal("0"),
                ),
            )
            db.session.add(savings)
            db.session.flush()
            xfer = transfer_service.create_transfer(
                transfer_service.TransferSpec(
                    user_id=seed_user["user"].id,
                    from_account_id=seed_user["account"].id,
                    to_account_id=savings.id,
                    pay_period_id=seed_periods_today[0].id,
                    scenario_id=seed_user["scenario"].id,
                    amount_ownership=AmountOwnership.own(Decimal("75.00")),
                    status_id=ref_cache.status_id(StatusEnum.PROJECTED),
                    category_id=seed_user["categories"]["Rent"].id,
                    name="Prehint Transfer",
                ),
            )
            db.session.commit()

            resp = auth_client.get(f"/transfers/{xfer.id}/full-edit")
            assert resp.status_code == 200
            html = resp.data.decode()

            received_tag = _option_tag(
                html, ref_cache.status_id(StatusEnum.RECEIVED),
            )
            assert "disabled" in received_tag

            done_tag = _option_tag(html, ref_cache.status_id(StatusEnum.DONE))
            assert "disabled" not in done_tag
