"""``money_writer.Made``: a match's record names exactly one thing it brought into existence.

What the record stores of each kind, and what its undo does with it, is graded through the
doors in ``test_statement_match``.
"""

import pytest

from app.services.money_writer import Made


@pytest.mark.parametrize("named", [
    {},
    {"side_id": 1, "transaction_id": 2},
    {"transaction_id": 2, "transfer_id": 3},
])
def test_a_record_naming_none_or_two_is_refused(named):
    """The table holds one subject to a record, so a door naming none or two is a bug."""
    with pytest.raises(ValueError, match="made one thing by each record"):
        Made(**named)


@pytest.mark.parametrize("named", [
    {"side_id": 1}, {"transaction_id": 2}, {"transfer_id": 3},
])
def test_a_record_of_one_thing_stands(named):
    """The control: each kind alone is what a match writes."""
    (kind, thing_id), = named.items()
    assert getattr(Made(**named), kind) == thing_id
