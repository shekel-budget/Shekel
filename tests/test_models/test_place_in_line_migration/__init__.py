"""Migration ``6b51949c2c1b`` (step#5216, task#5687): each row keyed by its place in its schedule's
line.

The frozen walk it numbers each row's date with, by hand per unit, with its two refusals
(``test_the_frozen_walk``); the backfill and the downgrade, run on rows the application wrote,
and the keys and CHECKs it leaves (``test_the_backfill_and_its_keys``).
"""
