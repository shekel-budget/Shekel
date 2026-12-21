"""How a person names a card (:func:`tools.quill._names.card_named`; ruling#5033, ruling#5034,
ruling#5035): by its kind and its number, and by each older name, which states no kind."""
from __future__ import annotations

import pytest

from tools.quill._names import KINDS, LARGEST_CARD, Named, card_named


@pytest.mark.parametrize("kind", KINDS)
def test_an_id_names_its_card_by_its_kind_and_its_number(kind):
    """Each kind's id is read and written the same, its word in any case, the space around it
    aside: a phone capitalises the first letter typed."""
    assert card_named(f"{kind}#7") == Named(7, kind)
    assert card_named(f" {kind.capitalize()}#7\n") == Named(7, kind)
    assert str(Named(7, kind)) == f"{kind}#7"


@pytest.mark.parametrize("text", ["plan#7", "Plan#7", "#7", "7", " 7 "])
def test_a_name_of_before_the_kinds_is_read_and_states_none(text):
    """``plan#7``, ``#7`` and ``7`` are read for good (ruling#5035), and are written as the
    number alone, never ``plan#7`` again."""
    assert card_named(text) == Named(7)
    assert str(card_named(text)) == "7"


@pytest.mark.parametrize("text", [
    "", "step", "step#", "step#0", "step#07", "step#x", "step 7", "step#7 x", "steps#7",
    "card#7", "outcome#7", "step##7", "step#-7", "step#\u0667", "0", "-7", "7\n8",
    str(LARGEST_CARD + 1), "9" * 5000])
def test_any_other_text_names_no_card(text):
    """No number, a leading zero, a word that is no kind, more than one name, and a number past
    the plan's largest (ruling plan#4288): none names a card, and none raises."""
    assert card_named(text) is None


def test_the_plans_largest_number_names_a_card():
    """The boundary the refusal above stands past."""
    assert card_named(f"step#{LARGEST_CARD}") == Named(LARGEST_CARD, "step")
