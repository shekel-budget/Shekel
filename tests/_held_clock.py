"""Both clocks held at noon Eastern on a day, for a page read on it."""

from contextlib import contextmanager
from datetime import datetime, timezone

import time_machine

from tests._seed_owner_fixtures import log_in_seed_user


def held_at(day):
    """Hold both clocks at noon Eastern on *day*."""
    return time_machine.travel(
        datetime(day.year, day.month, day.day, 17, tzinfo=timezone.utc), tick=False,
    )


@contextmanager
def signed_in_on(client, day):
    """Hold both clocks at noon on *day*, *client* signed in again: its session has idled out."""
    with held_at(day):
        log_in_seed_user(client)
        yield
