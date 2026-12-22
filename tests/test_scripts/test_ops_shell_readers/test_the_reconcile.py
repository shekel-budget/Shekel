"""The reconcile script reads a key's first line, and the .env it writes holds what the compose
files require.
"""

from __future__ import annotations

import re

import pytest

# Pylint: ``shekel-private-module-import`` -- the deploy tests' one parse of a compose file,
# which reads production's override and its ``!override`` tag: a restatement here would
# parse its copy.
# pylint: disable-next=shekel-private-module-import
from tests.test_deploy._compose import load_compose

from ._helpers import _RECONCILE, _RECONCILED_COMPOSE, _extract_env_value, _strings


class TestReconcileReadsTheFirstLineOfAKey:
    """``extract_env_value``: the first ``KEY=`` line's value, or nothing."""

    @pytest.mark.parametrize(
        ("env", "key", "value"),
        [
            ("A=1\nKEY=first\nKEY=second\n", "KEY", "first"),
            ("KEY=a=b=c\n", "KEY", "a=b=c"),
            ("KEY_OLD=old\nKEY=new\n", "KEY", "new"),
            ("  KEY=indented\nKEY=flush\n", "KEY", "flush"),
            ("A=1\nKEY=no-newline", "KEY", "no-newline"),
            ("KEY=\n", "KEY", ""),
            ("A=1\n", "KEY", ""),
        ],
        ids=[
            "first-of-two", "value-holds-equals", "a-longer-key-is-not-it",
            "an-indented-line-is-not-it", "last-line-unterminated",
            "empty-value", "absent",
        ],
    )
    def test_it_prints_the_value(self, tmp_path, env, key, value):
        """The value after the first ``=``, of the first matching line."""
        result = _extract_env_value(env, key, tmp_path)
        assert result.returncode == 0, result.stderr
        assert result.stdout == value, result.stdout

    def test_a_missing_file_is_an_empty_value_not_a_failure(self, tmp_path):
        """Never a non-zero status (OPS/SH-12): the callers' own dies explain."""
        result = _extract_env_value(None, "KEY", tmp_path)
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""

    def test_an_unreadable_file_is_an_empty_value_not_a_failure(self, tmp_path):
        """A directory where ``.env`` should be reads as no value, too."""
        (tmp_path / ".env").mkdir()
        result = _extract_env_value(None, "KEY", tmp_path)
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""


class TestTheReconciledEnvHoldsWhatComposeRequires:
    """The ``.env`` the reconcile writes (its step 4 heredoc) assigns every
    variable the compose files it copies in (its step 7) require with
    ``${VAR:?...}``, so the stack it leaves parses.  A renamed variable is the
    case this guards: the pin became ``SHEKEL_IMAGE`` (ruling D11), and a
    reconcile still writing ``SHEKEL_IMAGE_DIGEST`` would leave production's
    compose refusing to parse."""

    def test_every_required_variable_is_written(self):
        """The heredoc's assignments cover the compose files' required names,
        the pin among them, each read from the files' parsed values (so a
        comment that spells ``${VAR:?...}`` is not one) rather than listed
        here."""
        script = _RECONCILE.read_text(encoding="utf-8")
        heredoc = re.search(
            r'^cat >"\$PROD_ROOT/\.env" <<ENVEOF\n(.*?)^ENVEOF$',
            script, flags=re.S | re.M,
        )
        assert heredoc is not None, "the reconcile no longer writes .env by its heredoc"
        written = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", heredoc.group(1), flags=re.M))
        required = {
            name
            for path in _RECONCILED_COMPOSE
            for value in _strings(load_compose(path))
            for name in re.findall(r"\$\{([A-Z][A-Z0-9_]*):\?", value)
        }
        assert "SHEKEL_IMAGE" in required, sorted(required)
        missing = required - written
        assert not missing, (
            f"the reconcile's .env leaves out {sorted(missing)}, which the compose files "
            f"it copies in require: production's compose would refuse to parse"
        )
