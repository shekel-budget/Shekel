"""The one fixture every case of this package starts from."""

import pytest

from ._world import a_world


@pytest.fixture(name="world")
def _world(seed_user, seed_second_user):
    """Money of each kind, recorded by the app: :func:`._world.a_world`."""
    return a_world(seed_user, seed_second_user)
