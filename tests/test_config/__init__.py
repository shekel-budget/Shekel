"""
Shekel Budget App -- Configuration Tests

Tests for each configuration's defaults, fallbacks, and production validation.
Production's SECRET_KEY tests live in ``test_production_config.py``
(rejection of empty / placeholder / short keys, acceptance of valid
keys), and development's and the suite's loading without a fallback default in
``test_settings_every_config_shares.py``.  ``test_routes/test_errors.py``
also has a small overlap (DEBUG=False, dev-only placeholder rejection)
exercising the same code path through a different lens.

Extension-level posture (LoginManager session_protection, etc.) is
asserted alongside the configurations in this package so a single
regression gate covers every static security knob the app ships with.
"""
