"""A set door keeps each refusal with its item (step#4093, ruling#4557).

Each set door -- what an item's amount IS, what it is WORTH, what a settle
would BOOK -- walks its whole set through one body and reads it two ways:
its own form refuses the set at the first refusal in item order, and its
per-item form (``..._or_none``) answers ``None`` for a refused item alone.
These cases grade both readings over one set holding a refused item between
two priced ones, and that the own form still stops at its first refusal:
an item after it is never priced, so a different refusal a later item would
raise cannot overtake it.
"""

import pytest

from app.exceptions import AmountUnresolvable, UnsupportedStateError
from app.extensions import db as _db
from app.services import transaction_service
from app.services.cash_ledger import (
    amounts_by_key,
    amounts_by_key_or_none,
    contributions_by_key,
    contributions_by_key_or_none,
)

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
    "contributions": (contributions_by_key, contributions_by_key_or_none),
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
    _db.session.commit()
    return rows


@pytest.mark.usefixtures("app", "db")
class TestARefusedItemAnswersAlone:
    """The per-item form answers ``None`` for the refused row and prices its neighbours."""

    @pytest.mark.parametrize("door", sorted(_PAIRS))
    def test_a_refused_row_between_two_priced_ones_is_none_alone(
        self, seed_user, seed_periods, door,
    ):
        """``$178.00``, ``None``, ``$165.30``; the own form refuses the same set.

        A Projected expense row owns no record and settles from no purchase,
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


@pytest.mark.usefixtures("app", "db")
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
        _db.session.commit()
        own, per_item = _PAIRS[door]
        basis = _basis_for(seed_user)

        with pytest.raises(AmountUnresolvable, match="holds NO FIRST PRICE"):
            own([refused, paycheck], basis)
        with pytest.raises(UnsupportedStateError, match="is in 'QQ'"):
            per_item([refused, paycheck], basis)
