"""Backup codes, the inputs the service refuses, and the clearing of a user's two-factor row."""

import re
from datetime import datetime, timezone
from unittest.mock import patch

import bcrypt
import pytest

from app.models.user import MfaConfig
from app.services import mfa_service
from tests._empty import EMPTY_LIST


class TestBackupCodes:
    """Tests for backup code generation, hashing, and verification.

    Backup codes were upgraded from 32-bit (8 hex chars) to 112-bit
    (28 hex chars) entropy as part of remediation C-03 / finding F-004.
    The 112-bit width matches ASVS L2 V2.6.2 and resists offline GPU
    brute-force against bcrypt cost-12 hashes. Legacy codes enrolled
    before the upgrade remain valid until the user regenerates them
    because bcrypt is length-agnostic.
    """

    def test_generate_backup_codes_default_count(self):
        """generate_backup_codes() with no argument returns exactly 10 codes.

        The default count is the documented contract used by the
        ``/mfa/confirm`` and ``/mfa/regenerate-backup-codes`` routes.
        """
        codes = mfa_service.generate_backup_codes()
        assert len(codes) == 10

    def test_generate_backup_codes_explicit_count(self):
        """generate_backup_codes(n) returns exactly n codes for positive n."""
        for requested in (1, 5, 25):
            codes = mfa_service.generate_backup_codes(requested)
            assert len(codes) == requested, (
                f"Expected {requested} codes, got {len(codes)}"
            )

    def test_generate_backup_codes_length_and_format(self):
        """Each code is exactly 28 lowercase hex characters (112 bits).

        Width and character set together encode the entropy claim. 28
        hex chars * 4 bits/char = 112 bits, which is the ASVS L2 V2.6.2
        minimum for lookup secrets. Uppercase letters or non-hex chars
        would mean ``secrets.token_hex`` was replaced with a different
        encoder.
        """
        codes = mfa_service.generate_backup_codes()
        for code in codes:
            assert len(code) == 28, (
                f"Backup code must be 28 chars (112 bits); got {len(code)}: {code!r}"
            )
            assert re.fullmatch(r"[0-9a-f]{28}", code), (
                f"Backup code must be lowercase hex; got {code!r}"
            )

    def test_generate_backup_codes_entropy_unique_across_many_calls(self):
        """1000 generated codes contain no duplicates.

        With 112 bits of entropy the birthday-bound collision probability
        for 1000 samples is on the order of 10^-28 -- effectively zero.
        Any duplicate in a 1000-sample run indicates the entropy source
        regressed (e.g. someone replaced ``secrets.token_hex`` with a
        seeded PRNG) and would be a critical security defect for a
        money app.
        """
        sample_size = 1000
        codes = mfa_service.generate_backup_codes(sample_size)
        assert len(codes) == sample_size
        assert len(set(codes)) == sample_size, (
            "Duplicate backup codes generated -- entropy source is not "
            "behaving as a CSPRNG"
        )

    def test_generate_backup_codes_uses_secrets_token_hex_with_14_bytes(self):
        """generate_backup_codes() sources entropy from secrets.token_hex(14).

        Pins the implementation to the OS CSPRNG path with a 14-byte
        (112-bit) request. Catches a regression where someone swaps in
        ``random.choice``, ``hashlib.sha256(time.time())``, or any
        non-CSPRNG source, or where the byte count is reduced. The byte
        count is the entropy claim -- it is not an internal detail.
        """
        with patch.object(
            mfa_service.secrets, "token_hex", wraps=mfa_service.secrets.token_hex
        ) as spy:
            mfa_service.generate_backup_codes(count=10)

        assert spy.call_count == 10, (
            f"Expected 10 calls to secrets.token_hex, got {spy.call_count}"
        )
        for call in spy.call_args_list:
            args, kwargs = call
            byte_count = args[0] if args else kwargs.get("nbytes")
            assert byte_count == 14, (
                f"Expected secrets.token_hex(14); got token_hex({byte_count})"
            )

    def test_hash_and_verify_round_trip(self):
        """A freshly generated 28-char code matches its own bcrypt hash."""
        codes = mfa_service.generate_backup_codes()
        hashed = mfa_service.hash_backup_codes(codes, rounds=4)
        assert mfa_service.verify_backup_code(codes[0], hashed) == 0

    def test_verify_wrong_code_returns_negative(self):
        """verify_backup_code() returns -1 when no stored hash matches.

        Uses a 28-char string that is guaranteed not to collide with any
        randomly generated code (all 'z' is outside the [0-9a-f]
        alphabet, so it cannot equal any real backup code).
        """
        codes = mfa_service.generate_backup_codes()
        hashed = mfa_service.hash_backup_codes(codes, rounds=4)
        unrecognized = "z" * 28
        assert mfa_service.verify_backup_code(unrecognized, hashed) == -1

    def test_verify_returns_correct_index(self):
        """verify_backup_code() returns the index of the matching hash."""
        codes = mfa_service.generate_backup_codes()
        hashed = mfa_service.hash_backup_codes(codes, rounds=4)
        assert mfa_service.verify_backup_code(codes[2], hashed) == 2

    def test_verify_backup_code_accepts_legacy_8_char_codes(self):
        """Legacy 8-char codes from pre-C-03 enrollments still verify.

        Bcrypt hashes any byte string of any length up to 72 bytes, so a
        stored hash of an 8-char legacy code matches a freshly typed
        legacy code regardless of the new generator width. This is the
        compatibility guarantee documented in C-03: enrolled users do
        not get locked out -- they receive an in-app prompt to
        regenerate (delivered separately in C-16). Without this test,
        a future refactor that adds length validation to verify could
        silently break login for every pre-upgrade user.
        """
        legacy_code = "1a2b3c4d"
        assert len(legacy_code) == 8
        legacy_hash = bcrypt.hashpw(
            legacy_code.encode("utf-8"), bcrypt.gensalt(rounds=4)
        ).decode("utf-8")

        # Mixed list -- legacy hash at index 0, modern hashes after.
        modern_codes = mfa_service.generate_backup_codes(3)
        modern_hashes = mfa_service.hash_backup_codes(modern_codes, rounds=4)
        stored = [legacy_hash] + modern_hashes

        assert mfa_service.verify_backup_code(legacy_code, stored) == 0

    def test_verify_backup_code_rejects_legacy_code_of_wrong_value(self):
        """A typed legacy-length code that does not match any stored hash returns -1.

        Defends against the "any 8-char input matches" failure mode that
        would arise if length checks short-circuited verification.
        """
        legacy_code = "deadbeef"
        legacy_hash = bcrypt.hashpw(
            legacy_code.encode("utf-8"), bcrypt.gensalt(rounds=4)
        ).decode("utf-8")
        assert mfa_service.verify_backup_code("cafebabe", [legacy_hash]) == -1


class TestNegativeAndBoundaryPaths:
    """Negative-path and boundary-condition tests for MFA service functions.

    Covers: corrupted/empty ciphertext, wrong-length TOTP codes, non-numeric
    codes, empty-string codes, zero/negative backup code counts, and empty
    secret round-trip encryption.
    """

    def test_decrypt_corrupted_ciphertext(self):
        """Decrypting corrupted ciphertext raises InvalidToken.

        Corrupted database entries (disk errors, migration bugs) must produce
        a clear error, not silently return garbage that gets used as a TOTP secret.
        """
        from cryptography.fernet import InvalidToken

        with pytest.raises(InvalidToken):
            mfa_service.decrypt_secret(b"not-valid-fernet-token")

    def test_decrypt_empty_bytes(self):
        """Decrypting empty bytes raises InvalidToken.

        Empty ciphertext could happen if the database column was cleared
        without proper cleanup.
        """
        from cryptography.fernet import InvalidToken

        with pytest.raises(InvalidToken):
            mfa_service.decrypt_secret(b"")

    def test_verify_totp_setup_code_wrong_length_five_digits(self):
        """A 5-digit code is rejected (returns None, does not crash).

        A user manually typing a code could miss a digit.  The setup-
        code helper short-circuits to None for any input that does
        not match the configured 6-digit width, never invoking pyotp.
        """
        secret = mfa_service.generate_totp_secret()
        result = mfa_service.verify_totp_setup_code(secret, "12345")
        assert result is None

    def test_verify_totp_setup_code_non_numeric(self):
        """A non-numeric code is rejected (returns None, does not crash).

        Copy-paste errors could insert non-numeric characters.  The
        helper rejects anything that is not exclusively ASCII digits.
        """
        secret = mfa_service.generate_totp_secret()
        result = mfa_service.verify_totp_setup_code(secret, "abcdef")
        assert result is None

    def test_verify_totp_setup_code_empty_string(self):
        """An empty-string code is rejected (returns None, does not crash).

        Empty form submission must be handled gracefully without
        invoking pyotp.
        """
        secret = mfa_service.generate_totp_secret()
        result = mfa_service.verify_totp_setup_code(secret, "")
        assert result is None

    def test_generate_backup_codes_zero_count(self):
        """generate_backup_codes(0) returns an empty list, not a crash.

        A misconfiguration passing count=0 must produce an empty list.
        range(0) produces an empty iterator.
        """
        result = mfa_service.generate_backup_codes(0)
        assert result == EMPTY_LIST

    def test_generate_backup_codes_negative_count(self):
        """generate_backup_codes(-1) returns an empty list, not a crash.

        range(-1) produces an empty iterator, same as range(0).
        """
        result = mfa_service.generate_backup_codes(-1)
        assert result == EMPTY_LIST

    def test_verify_totp_setup_code_seven_digits(self):
        """A 7-digit code is rejected (returns None).

        Authenticator apps produce 6-digit codes.  More digits must
        be rejected before the timing-sensitive comparison runs.
        """
        secret = mfa_service.generate_totp_secret()
        result = mfa_service.verify_totp_setup_code(secret, "1234567")
        assert result is None

    def test_encrypt_empty_string_secret(self):
        """Encrypting an empty string round-trips correctly.

        Edge case where a secret field is cleared but encrypt is still called.
        Fernet encrypts empty strings without error.
        """
        encrypted = mfa_service.encrypt_secret("")
        decrypted = mfa_service.decrypt_secret(encrypted)
        assert decrypted == ""

    def test_get_totp_uri_format_with_explicit_issuer(self):
        """get_totp_uri produces a well-formed otpauth:// URI with explicit issuer.

        Malformed URIs would produce unscannable QR codes, locking users
        out of MFA setup.
        """
        secret = mfa_service.generate_totp_secret()
        uri = mfa_service.get_totp_uri(secret, "user@example.com", issuer="Shekel")

        assert uri.startswith("otpauth://totp/")
        # Issuer appears in the URI.
        assert "Shekel" in uri
        # Email appears (URL-encoded @ is %40).
        assert "user%40example.com" in uri or "user@example.com" in uri


class TestClearMfaMaterial:
    """Tests for clear_mfa_material() and has_mfa_material().

    The field-set rule of the one reset act, which scripts/reset_mfa.py
    and the owner's Reset of a companion's two-factor run.  Both functions are pure in-place row
    operations, so the tests construct in-memory MfaConfig instances
    (no DB) mirroring the state-machine policy tests.
    """

    # One realistic value per material field.  The completeness test
    # below pins this dict against the service's own field set so a
    # future MfaConfig material column cannot be added to one without
    # the other.
    _MATERIAL_VALUES = {
        "totp_secret_encrypted": b"encrypted-active-secret",
        "backup_codes": ["$2b$12$hashA", "$2b$12$hashB"],
        "confirmed_at": datetime(2026, 1, 5, tzinfo=timezone.utc),
        "last_totp_timestep": 59_000_000,
        "pending_secret_encrypted": b"encrypted-pending-secret",
        "pending_secret_expires_at": datetime(2026, 6, 1, tzinfo=timezone.utc),
    }

    def _full_config(self):
        """An enabled MfaConfig carrying every material field."""
        return MfaConfig(user_id=1, is_enabled=True, **self._MATERIAL_VALUES)

    def test_value_map_matches_service_field_set(self):
        """The test's field/value map covers exactly the service's set.

        Guards the guard: if _MFA_MATERIAL_FIELDS gains a column, this
        fails until the tests exercise it too.
        """
        # Pylint: protected-access -- pinning the private field set is
        # the point; a public re-export would be API surface for one test.
        assert set(self._MATERIAL_VALUES) == set(
            mfa_service._MFA_MATERIAL_FIELDS  # pylint: disable=protected-access
        )

    def test_clear_nulls_every_material_field_and_disables(self):
        """clear_mfa_material() nulls all material and flips is_enabled.

        The full-disable contract both consumers rely on: no
        decryptable or verifiable secret material may remain at rest,
        including an in-flight pending-setup ciphertext.
        """
        config = self._full_config()

        mfa_service.clear_mfa_material(config)

        assert config.is_enabled is False
        for field in self._MATERIAL_VALUES:
            assert getattr(config, field) is None, field

    def test_has_mfa_material_false_on_clean_row(self):
        """A fully-reset row reports no material."""
        config = MfaConfig(user_id=1, is_enabled=False)
        assert mfa_service.has_mfa_material(config) is False

    def test_has_mfa_material_false_after_clear(self):
        """clear_mfa_material() leaves the row reporting no material --
        the two functions agree because they read one field set."""
        config = self._full_config()
        mfa_service.clear_mfa_material(config)
        assert mfa_service.has_mfa_material(config) is False

    @pytest.mark.parametrize("field", sorted(_MATERIAL_VALUES))
    def test_has_mfa_material_true_for_each_single_field(self, field):
        """Any single lingering material field is detected.

        The pending_secret_encrypted case is the one the reset script
        historically missed: an abandoned /mfa/setup leaves only the
        pending ciphertext + expiry behind, and the residue check must
        flag it so the emergency reset scrubs it.
        """
        config = MfaConfig(
            user_id=1, is_enabled=False,
            **{field: self._MATERIAL_VALUES[field]},
        )
        assert mfa_service.has_mfa_material(config) is True

    def test_is_enabled_alone_is_not_material(self):
        """is_enabled is workflow state, not material -- a row that is
        (corruptly) enabled with no stored material reports False, and
        callers must check the flag separately."""
        config = MfaConfig(user_id=1, is_enabled=True)
        assert mfa_service.has_mfa_material(config) is False
