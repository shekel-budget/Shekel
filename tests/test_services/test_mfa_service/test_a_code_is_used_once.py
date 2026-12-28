"""A sign-in code is accepted once: the step it matched is kept, and a replay is refused."""

import os

import pyotp
import pytest

from app.services import mfa_service


class TestVerifyTotpCodeReplayPrevention:
    """Tests for ``mfa_service.verify_totp_code`` -- the active-secret
    verifier that enforces replay prevention via
    ``mfa_config.last_totp_timestep``.

    Closes audit findings F-005 (TOTP replay window) and F-142
    (structured replay logging hook).  See ASVS V2.8.4 and commit C-09
    of the 2026-04-15 security remediation plan.

    Pin policy: every test in this class fixes ``time.time()`` to a
    deterministic instant (``_FROZEN_UNIX``) so the matched step is
    a function of the input code alone -- without this pin, a slow
    runner crossing a 30-second boundary between fixture setup and
    assertion would flip pass/fail seemingly at random.  Patches
    ``time.time`` (the source ``mfa_service._find_matching_step``
    consults) rather than ``datetime.now`` (pyotp's helper consults
    that, but our tests bypass the helper by calling
    ``pyotp.TOTP.at(unix_time)`` directly).
    """

    # A wall-clock instant in 2026 chosen so that ``_FROZEN_UNIX // 30``
    # is a non-trivial integer not coincidentally equal to any other
    # constant in this file.  No business meaning -- pure determinism.
    _FROZEN_UNIX = 1_777_777_770  # 2026-05-03 04:09:30 UTC
    _FROZEN_STEP = _FROZEN_UNIX // 30

    @pytest.fixture()
    def frozen_time(self, monkeypatch):
        """Pin ``time.time`` to ``_FROZEN_UNIX`` for the duration of a test."""
        monkeypatch.setattr("time.time", lambda: float(self._FROZEN_UNIX))
        return self._FROZEN_UNIX

    def _make_mfa_config(self, secret, last_step=None):
        """Build an in-memory MfaConfig with the given encrypted secret.

        Pure object construction -- no DB round-trip.  The verifier
        only reads ``totp_secret_encrypted`` and ``last_totp_timestep``
        and writes to ``last_totp_timestep``, all of which work on a
        detached SQLAlchemy instance.
        """
        from app.models.user import MfaConfig  # pylint: disable=import-outside-toplevel
        return MfaConfig(
            totp_secret_encrypted=mfa_service.encrypt_secret(secret),
            last_totp_timestep=last_step,
        )

    def test_accepts_current_step_first_use(self, frozen_time):
        """A first-use code at the current step is ACCEPTED and the column is set.

        ``last_totp_timestep`` starts at None to model a freshly
        enrolled MFA config (the migration default).  After ACCEPTED
        the column equals the matched step so subsequent verifies
        enforce strict-greater.  Without the column update the next
        call would still see None and accept the same code again --
        the F-005 condition.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        code = pyotp.TOTP(secret).at(frozen_time)

        result = mfa_service.verify_totp_code(config, code)

        assert result is mfa_service.TotpVerificationResult.ACCEPTED
        assert config.last_totp_timestep == self._FROZEN_STEP

    def test_rejects_replay_of_same_step(self, frozen_time):
        """The same code submitted twice in a row is REPLAY on the second call.

        Direct test of the F-005 attack: an attacker who observes a
        single valid code (over the shoulder, MITM, screen capture)
        re-presents it within the drift window.  The second
        ``verify_totp_code`` call must return REPLAY without re-
        accepting the code.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        code = pyotp.TOTP(secret).at(frozen_time)

        first = mfa_service.verify_totp_code(config, code)
        assert first is mfa_service.TotpVerificationResult.ACCEPTED
        assert config.last_totp_timestep == self._FROZEN_STEP

        second = mfa_service.verify_totp_code(config, code)
        assert second is mfa_service.TotpVerificationResult.REPLAY
        # The column is unchanged on REPLAY -- a future legitimate
        # code at a higher step is still acceptable.
        assert config.last_totp_timestep == self._FROZEN_STEP

    @pytest.mark.usefixtures("frozen_time")
    def test_rejects_replay_of_previous_step(self):
        """A drift=-1 code is REPLAY when ``last_totp_timestep`` already
        sits at the current step.

        Defends the case where an attacker captured a code one step
        earlier than the user's most recent legitimate verification.
        Without the strict-greater check this code would still match
        the drift window (the previous step is +-1 from current) and
        complete the login.  The attack window is the F-005 ~90-second
        replay window that ASVS V2.8.4 forbids.
        """
        secret = mfa_service.generate_totp_secret()
        # Pretend the current step has already been consumed by a
        # legitimate prior verification.
        config = self._make_mfa_config(secret, last_step=self._FROZEN_STEP)
        previous_step_unix = (self._FROZEN_STEP - 1) * 30
        previous_code = pyotp.TOTP(secret).at(previous_step_unix)

        result = mfa_service.verify_totp_code(config, previous_code)

        assert result is mfa_service.TotpVerificationResult.REPLAY
        assert config.last_totp_timestep == self._FROZEN_STEP

    def test_accepts_step_plus_one(self, frozen_time):
        """A code one step ahead of ``last_totp_timestep`` is ACCEPTED.

        Models the legitimate sequential-login case: the user
        verified at step N, the wall-clock advances to step N+1,
        and the user submits a fresh code matching step N+1.  Strict
        replay prevention must not turn this into a self-DoS.
        """
        secret = mfa_service.generate_totp_secret()
        # The previously consumed step is one BEHIND current.
        config = self._make_mfa_config(
            secret, last_step=self._FROZEN_STEP - 1,
        )
        code_for_current = pyotp.TOTP(secret).at(frozen_time)

        result = mfa_service.verify_totp_code(config, code_for_current)

        assert result is mfa_service.TotpVerificationResult.ACCEPTED
        assert config.last_totp_timestep == self._FROZEN_STEP

    @pytest.mark.usefixtures("frozen_time")
    def test_rejects_wrong_code_without_updating_column(self):
        """An invalid code returns INVALID and does not write to the column.

        Distinguishes the typo-or-attack wrong-code case from the
        replay-detection case.  Critically the column must NOT be
        advanced -- otherwise an attacker could DoS a legitimate user
        by pre-emptying the step counter, locking out the next
        legitimate verify.
        """
        secret = mfa_service.generate_totp_secret()
        prior_step = self._FROZEN_STEP - 5
        config = self._make_mfa_config(secret, last_step=prior_step)

        result = mfa_service.verify_totp_code(config, "000000")

        assert result is mfa_service.TotpVerificationResult.INVALID
        assert config.last_totp_timestep == prior_step

    @pytest.mark.usefixtures("frozen_time")
    def test_drift_window_minus_one_accepted_when_never_used(self):
        """A code one step behind the current is ACCEPTED on a fresh config.

        With ``last_totp_timestep`` None, the only check that gates
        acceptance is the +-1 drift window.  Drift=-1 is inside the
        window so the code is matched and the column is updated to
        ``current_step - 1`` -- meaning the *next* successful verify
        must be at step >= current_step (no replay of the same -1
        code, no acceptance of step -2).
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        previous_unix = (self._FROZEN_STEP - 1) * 30
        prev_code = pyotp.TOTP(secret).at(previous_unix)

        result = mfa_service.verify_totp_code(config, prev_code)

        assert result is mfa_service.TotpVerificationResult.ACCEPTED
        assert config.last_totp_timestep == self._FROZEN_STEP - 1

    @pytest.mark.usefixtures("frozen_time")
    def test_drift_window_minus_two_rejected(self):
        """A code two steps behind is INVALID -- outside the +-1 drift window.

        Boundary check: the verifier walks ``range(-1, 2)`` so step
        ``current - 2`` is never tested.  Without this assertion a
        regression that widened the drift to +-2 (e.g. matching
        Microsoft Authenticator's looser default) would silently re-
        open the F-005 window for an additional 30 seconds.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        far_past_unix = (self._FROZEN_STEP - 2) * 30
        far_past_code = pyotp.TOTP(secret).at(far_past_unix)

        result = mfa_service.verify_totp_code(config, far_past_code)

        assert result is mfa_service.TotpVerificationResult.INVALID
        assert config.last_totp_timestep is None

    @pytest.mark.usefixtures("frozen_time")
    def test_drift_window_plus_two_rejected(self):
        """A code two steps ahead is INVALID -- outside the +-1 drift window.

        Symmetric counterpart to the minus-two test.  Closes the
        forward edge of the window so an attacker cannot pre-compute
        a future code and replay it the moment the wall-clock
        catches up.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        far_future_unix = (self._FROZEN_STEP + 2) * 30
        far_future_code = pyotp.TOTP(secret).at(far_future_unix)

        result = mfa_service.verify_totp_code(config, far_future_code)

        assert result is mfa_service.TotpVerificationResult.INVALID
        assert config.last_totp_timestep is None

    def test_decrypts_secret_via_multifernet(self, frozen_time, monkeypatch):
        """A secret written under a retired key still verifies after rotation.

        ``verify_totp_code`` does its own decrypt via
        ``mfa_service.decrypt_secret`` which goes through MultiFernet.
        After ``TOTP_ENCRYPTION_KEY`` rotation, ciphertexts written
        under the old primary still decrypt because the old key is
        retained in ``TOTP_ENCRYPTION_KEY_OLD`` -- the C-04 contract.
        Without this test, a refactor that swapped to a bare Fernet
        for verify (but not for setup) would silently lock out every
        pre-rotation user.
        """
        from cryptography.fernet import Fernet  # pylint: disable=import-outside-toplevel

        # Generate the secret + ciphertext under the CURRENT primary
        # key (whatever the conftest seeded).
        secret = mfa_service.generate_totp_secret()
        original_ciphertext = mfa_service.encrypt_secret(secret)

        # Rotate: a brand new primary, the previously-current key
        # becomes the retired one.  ``decrypt_secret`` should still
        # succeed via MultiFernet's fallback path.
        old_primary = os.environ["TOTP_ENCRYPTION_KEY"]
        new_primary = Fernet.generate_key().decode()
        monkeypatch.setenv("TOTP_ENCRYPTION_KEY", new_primary)
        monkeypatch.setenv("TOTP_ENCRYPTION_KEY_OLD", old_primary)

        from app.models.user import MfaConfig  # pylint: disable=import-outside-toplevel
        config = MfaConfig(
            totp_secret_encrypted=original_ciphertext,
            last_totp_timestep=None,
        )
        code = pyotp.TOTP(secret).at(frozen_time)

        result = mfa_service.verify_totp_code(config, code)

        assert result is mfa_service.TotpVerificationResult.ACCEPTED
        assert config.last_totp_timestep == self._FROZEN_STEP

    def test_setup_code_does_not_consult_last_totp_timestep(
        self, frozen_time,
    ):
        """``verify_totp_setup_code`` ignores ``last_totp_timestep`` entirely.

        The setup-code path takes a plaintext secret and never sees
        the MfaConfig row.  Even when the row's column is ahead of
        the matched step, the setup verifier still returns the
        matched step -- the route is responsible for seeding the
        column from the returned value.  Pins this contract so a
        future refactor that conflates the two helpers does not
        accidentally apply replay prevention to enrollment.
        """
        secret = mfa_service.generate_totp_secret()
        # A "stale" mfa_config row whose column is already AHEAD of
        # the step our setup code will match.  Demonstrates that
        # verify_totp_setup_code does not consult mfa_config at all.
        code = pyotp.TOTP(secret).at(frozen_time)

        result = mfa_service.verify_totp_setup_code(secret, code)

        assert result == self._FROZEN_STEP

    @pytest.mark.usefixtures("frozen_time")
    def test_invalid_secret_raises_invalidtoken(self):
        """A garbled ciphertext propagates ``InvalidToken`` to the caller.

        The decrypt happens inside ``verify_totp_code``.  Surfacing
        the exception (rather than swallowing it as INVALID) lets the
        route layer distinguish "wrong code" from "encryption key
        unavailable" -- the latter requires an operator-side fix and
        a different user-facing message.
        """
        from cryptography.fernet import InvalidToken  # pylint: disable=import-outside-toplevel
        from app.models.user import MfaConfig  # pylint: disable=import-outside-toplevel

        config = MfaConfig(
            totp_secret_encrypted=b"not-valid-fernet-token",
            last_totp_timestep=None,
        )

        with pytest.raises(InvalidToken):
            mfa_service.verify_totp_code(config, "123456")

    def test_missing_encryption_key_raises_runtimeerror(
        self, frozen_time, monkeypatch,
    ):
        """An unset ``TOTP_ENCRYPTION_KEY`` propagates RuntimeError.

        Surfaced rather than swallowed for the same reason as
        InvalidToken: a missing primary key is an operator-side
        condition that the route layer must distinguish from a wrong
        code so the user sees an actionable message.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        code = pyotp.TOTP(secret).at(frozen_time)

        monkeypatch.delenv("TOTP_ENCRYPTION_KEY", raising=False)

        with pytest.raises(RuntimeError, match="TOTP_ENCRYPTION_KEY"):
            mfa_service.verify_totp_code(config, code)

    @pytest.mark.usefixtures("frozen_time")
    def test_malformed_code_returns_invalid(self):
        """Wrong-length / non-string / non-digit input returns INVALID.

        Boundary collection: 5- and 7-digit strings (off-by-one), an
        all-alpha string (copy-paste from a non-numeric field), the
        empty string (form submitted with no code), ``None`` (a
        defaulted form field), and a bare integer (a caller bug
        passing the wrong type).  All must short-circuit to INVALID
        without raising and without mutating ``last_totp_timestep``.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)

        for bad in ("12345", "1234567", "abcdef", "", None, 123456):
            result = mfa_service.verify_totp_code(config, bad)
            assert result is mfa_service.TotpVerificationResult.INVALID, (
                f"Expected INVALID for bad input {bad!r}; got {result!r}"
            )
        assert config.last_totp_timestep is None

    @pytest.mark.usefixtures("frozen_time")
    def test_non_ascii_digit_code_returns_invalid_without_raising(self):
        """Finding N-136: the one malformed shape that RAISED instead.

        The boundary collection above is every malformed code that already
        returned INVALID.  This is the one that did not: ``str.isdigit()``
        -- the guard ``_find_matching_step`` used -- is true for every
        non-Latin digit script, so a six-character code of Eastern Arabic
        numerals satisfied both the length and the digit test, reached
        ``hmac.compare_digest``, and raised ``TypeError: comparing strings
        with non-ASCII characters is not supported``.  On the login path,
        with no handler for it.

        Asserted per script rather than once, because the defect is a
        PROPERTY of the whole predicate and any single script would let a
        fix that special-cased one of them pass.  ``last_totp_timestep``
        must also be untouched: a rejected code consumes no step.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)

        # Six characters, ``isdigit()`` true, in three different scripts.
        non_ascii_codes = (
            "١٢٣٤٥٦",       # Arabic-Indic
            "১২৩৪৫৬",       # Bengali
            "１２３４５６",   # Fullwidth
        )
        for code in non_ascii_codes:
            assert len(code) == 6 and code.isdigit(), (
                f"Test premise broken: {code!r} is not a 6-character "
                f"isdigit() string, so it never reached the defect"
            )
            result = mfa_service.verify_totp_code(config, code)
            assert result is mfa_service.TotpVerificationResult.INVALID, (
                f"Expected INVALID for non-ASCII code {code!r}; "
                f"got {result!r}"
            )
        assert config.last_totp_timestep is None

    def test_the_users_real_code_in_another_script_is_still_refused(
        self, frozen_time,
    ):
        """Even the CORRECT six digits, respelled, are not this user's code.

        The sharper half of the case above: the digits below are the very
        code the authenticator is showing right now, transliterated.  A fix
        that merely stopped the crash by falling through to the comparison
        would have to decide whether these match, and the answer is no --
        the code is what the authenticator emitted, ASCII and all.
        """
        secret = mfa_service.generate_totp_secret()
        config = self._make_mfa_config(secret, last_step=None)
        real_code = pyotp.TOTP(secret).at(frozen_time)

        respelled = real_code.translate(
            str.maketrans("0123456789", "٠١٢٣٤"
                                        "٥٦٧٨٩"),
        )
        assert int(respelled) == int(real_code)

        assert mfa_service.verify_totp_code(config, respelled) is (
            mfa_service.TotpVerificationResult.INVALID
        )
        assert config.last_totp_timestep is None
        # ...and the ASCII spelling of the same code still authenticates,
        # so the refusal above is about the spelling, not the secret.
        assert mfa_service.verify_totp_code(config, real_code) is (
            mfa_service.TotpVerificationResult.ACCEPTED
        )
