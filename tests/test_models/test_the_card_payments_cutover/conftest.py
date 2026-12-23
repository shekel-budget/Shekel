"""What every module of this package starts from: the tables its revision wrote into."""

import pytest

from tests._test_helpers import number_an_older_writers_rows


@pytest.fixture(autouse=True)
def _older_rows_are_numbered(app, db):  # pylint: disable=unused-argument
    """The revision under test writes rows and prices that name no price series."""
    number_an_older_writers_rows(db.session)
