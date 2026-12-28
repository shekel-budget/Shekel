"""The helpers and constants every part of this package shares."""

import pytest

from app.config import CONFIGURATION_NAMES, _DATABASE_URL_SENTINEL, configuration
from tests._configurations import production_environment


# Where the configurations beside Valkey name their store (ruling#2633),
# written out here so a moved address fails a test rather than passing on its
# own constant.
_STORE_SOCKET = "valkey+unix:///run/valkey/valkey.sock"


# Helper URIs for the sentinel tests.  Constructed at module import so
# the sentinel substring inside them comes from the production
# constant -- a refactor that renames the sentinel constant cannot
# silently drift these fixtures out of sync.
_SENTINEL_DATABASE_URL = (
    f"postgresql://shekel_user:{_DATABASE_URL_SENTINEL}@localhost:5432/shekel"
)


_SENTINEL_TEST_DATABASE_URL = (
    f"postgresql://shekel_user:{_DATABASE_URL_SENTINEL}@localhost:5433/shekel_test"
)


_CLEAN_DATABASE_URL = (
    "postgresql://shekel_user:real-password-not-the-sentinel@localhost:5432/shekel"
)


_CLEAN_TEST_DATABASE_URL = (
    "postgresql://shekel_user:real-password-not-the-sentinel@localhost:5433/shekel_test"
)


#: Every configuration, by name, for a test each must pass.
in_every_configuration = pytest.mark.parametrize("name", sorted(CONFIGURATION_NAMES))


def built(monkeypatch, name, **changes):
    """Build the configuration *name* in an environment every configuration builds from.

    Args:
        monkeypatch: The test's ``monkeypatch``.
        name: One of ``app.config.CONFIGURATION_NAMES``.
        **changes: The variables that differ from it, ``None`` for unset.

    Returns:
        Its settings.
    """
    production_environment(monkeypatch, **changes)
    return configuration(name)
