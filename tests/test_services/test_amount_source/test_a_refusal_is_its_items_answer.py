"""A set door keeps each refusal with its item (step#4093, ruling#4557).

Each set door -- what an item's amount IS, what of it is still TO COME, what a
settle would BOOK -- walks its whole set through one body and reads it two ways:
its own form refuses the set at the first refusal in item order, and its
per-item form (``..._or_none``) answers ``None`` for a refused item alone.
These cases grade both readings over one set holding a refused item between
two priced ones, and that the own form still stops at its first refusal:
an item after it is never priced, so a different refusal a later item would
raise cannot overtake it.
"""

from decimal import Decimal

import pytest

from app.exceptions import AmountUnresolvable, UnsupportedStateError
from app.extensions import db
from app.services import transaction_service
from app.services.cash_ledger import (
    amounts_by_key,
    amounts_by_key_or_none,
    money_by_key,
    money_by_key_or_none,
    remaining_by_key,
    remaining_by_key_or_none,
)

from app.services.planned_and_spent import PlannedAndSpent

from ._helpers import (
    _NEW_PRICE,
    _OLD_PRICE,
    _PAYCHECK_UNDER_NEW_PRICE,
    _PAYCHECK_UNDER_OLD_PRICE,
    _basis_for,
    _priced_template,
    _salary_template,
    _seriesless_template,
    _template_row,
)

#: Each door's own form beside its per-item form.
_PAIRS = {
    "amounts": (amounts_by_key, amounts_by_key_or_none),
    "remaining": (remaining_by_key, remaining_by_key_or_none),
    "settle": (
        transaction_service.settle_amounts_by_key,
        transaction_service.settle_amounts_by_key_or_none,
    ),
}


def _a_refusal_between_two_prices(seed_user, seed_periods):
    """Three Projected expense rows, committed: priced, refused, priced.

    The first and third price off one definition's series, under its old
    price and its new one; the middle row's definition states no price at
    all, which amount rule 3 refuses ("holds NO FIRST PRICE").
    """
    priced = _priced_template(seed_user)
    rows = [
        _template_row(seed_periods[_PAYCHECK_UNDER_OLD_PRICE], priced),
        _template_row(seed_periods[0], _seriesless_template(seed_user)),
        _template_row(seed_periods[_PAYCHECK_UNDER_NEW_PRICE], priced),
    ]
    db.session.commit()
    return rows


class TestARefusedItemAnswersAlone:
    """The per-item form answers ``None`` for the refused row and prices its neighbours."""

    @pytest.mark.parametrize("door", sorted(_PAIRS))
    def test_a_refused_row_between_two_priced_ones_is_none_alone(
        self, seed_user, seed_periods, door,
    ):
        """``$178.00``, ``None``, ``$165.30``; the own form refuses the same set.

        A Projected expense row holds no money and settles from no purchase,
        so all three doors answer its series price: the old ``$178.00`` in
        the first paycheck and the new ``$165.30`` in the sixth.
        """
        first, refused, third = _a_refusal_between_two_prices(
            seed_user, seed_periods,
        )
        own, per_item = _PAIRS[door]
        basis = _basis_for(seed_user)

        assert per_item([first, refused, third], basis) == {
            first.id: _OLD_PRICE,
            refused.id: None,
            third.id: _NEW_PRICE,
        }
        with pytest.raises(AmountUnresolvable, match="holds NO FIRST PRICE"):
            own([first, refused, third], basis)

    def test_so_is_one_whose_three_figures_are_asked_for(self, seed_user, seed_periods):
        """``$178.00`` and ``$165.30`` planned with nothing spent, and ``None`` between them."""
        first, refused, third = _a_refusal_between_two_prices(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        nothing = Decimal("0.00")

        assert money_by_key_or_none([first, refused, third], basis) == {
            first.id: PlannedAndSpent(planned=_OLD_PRICE, spent=nothing, taken=nothing),
            refused.id: None,
            third.id: PlannedAndSpent(planned=_NEW_PRICE, spent=nothing, taken=nothing),
        }
        with pytest.raises(AmountUnresolvable, match="holds NO FIRST PRICE"):
            money_by_key([first, refused, third], basis)


class TestTheOwnFormStopsAtItsFirstRefusal:
    """An item after the first refusal is never priced by a door's own form."""

    @pytest.mark.parametrize("door", sorted(_PAIRS))
    def test_a_later_items_other_refusal_never_overtakes_the_first(
        self, seed_user, seed_periods, door,
    ):
        """A refused row, then a paycheck whose profile is in an unlisted state.

        The own form raises the first row's ``AmountUnresolvable``, so it
        never priced the paycheck; the per-item form prices every item, and
        the paycheck's ``UnsupportedStateError`` is no item's answer, so it
        propagates.
        """
        refused = _template_row(
            seed_periods[0], _seriesless_template(seed_user),
        )
        salary, profile = _salary_template(seed_user)
        profile.state_code = "QQ"
        paycheck = _template_row(seed_periods[0], salary)
        db.session.commit()
        own, per_item = _PAIRS[door]
        basis = _basis_for(seed_user)

        with pytest.raises(AmountUnresolvable, match="holds NO FIRST PRICE"):
            own([refused, paycheck], basis)
        with pytest.raises(UnsupportedStateError, match="is in 'QQ'"):
            per_item([refused, paycheck], basis)
