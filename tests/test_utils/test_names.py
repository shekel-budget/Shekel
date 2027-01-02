"""When two names are one: :mod:`app.utils.names`, in Python and in the database (step#6532)."""

import pytest

from app.extensions import db
from app.utils.names import name_key, name_key_clause


@pytest.mark.parametrize("typed, same_as", [
    ("Lowe's", "Lowe's"),
    ("LOWE'S", "Lowe's"),
    ("  Lowe's ", "Lowe's"),
    ("LOWES  14", "Lowes 14"),
    ("Lowes \t\n 14", "Lowes 14"),
    ("CAFÉ", "café"),
])
@pytest.mark.usefixtures("seed_user")
def test_capitals_and_extra_spaces_make_no_other_name(typed, same_as):
    """Both ways of asking say it is the same name, and compare it in the same form."""
    assert name_key(typed) == name_key(same_as)
    assert db.session.query(name_key_clause(typed)).scalar() == name_key(typed)


@pytest.mark.parametrize("name, other", [
    ("Lowes 14", "Lowes14"),
    ("Lowe's", "Lowes"),
    ("Straße", "Strasse"),
    ("Kobo", "Kobo Plus"),
])
@pytest.mark.usefixtures("seed_user")
def test_anything_else_is_another_name(name, other):
    """Both ways of asking tell the two apart."""
    assert name_key(name) != name_key(other)
    assert db.session.query(
        name_key_clause(name) == name_key_clause(other),
    ).scalar() is False
