"""The checker that has a test name the empty answer it expects."""

import ast

import astroid
import pytest
from pylint.testutils import CheckerTestCase

from shekel_checkers import ShekelEmptyAnswerChecker

from _repo_root import REPO_ROOT

_A_TEST = "tests.test_services.test_card_statement"


class TestShekelEmptyAnswerChecker(CheckerTestCase):
    """``shekel-bare-empty-comparison``: no bare empty literal is compared with in the tests."""

    CHECKER_CLASS = ShekelEmptyAnswerChecker

    def _said(self, source: str, module: str = _A_TEST) -> list[str]:
        """Return the name the checker asks for in *source*, one per message."""
        self.walk(astroid.parse(source, module_name=module))
        messages = self.linter.release_messages()
        assert {message.msg_id for message in messages} <= {"shekel-bare-empty-comparison"}
        return [message.args[0] for message in messages]

    @pytest.mark.parametrize("literal, named", [
        ("[]", "EMPTY_LIST"), ("()", "EMPTY_TUPLE"), ("{}", "EMPTY_DICT"),
    ])
    @pytest.mark.parametrize("compared", [
        "assert rows == {0}",
        "assert rows != {0}",
        "assert {0} == rows",
        "assert rows_of(owner).shown == {0}, 'said'",
        "assert first == second == {0}",
        "assert all(row.lines == {0} for row in rows)",
    ])
    def test_each_empty_each_way(self, compared, literal, named):
        """Each kind of empty literal, on either side, in a chain and inside an expression."""
        assert self._said(compared.format(literal)) == [named]

    @pytest.mark.parametrize("compared", [
        "assert rows == EMPTY_LIST",
        "assert not made",
        "assert rows == [1]",
        "assert rows == (1,)",
        "assert rows == {'a': 1}",
        "assert rows == set()",
        "assert rows == ([], {})",
        "assert text == ''",
        "assert rows is not None",
        "rows = []",
    ])
    def test_what_is_left_alone(self, compared):
        """A named empty, a full literal, an empty of another kind and a literal not compared."""
        assert not self._said(compared)

    @pytest.mark.parametrize("module, judged", [
        ("tests._cards", True),
        ("tests.manual.verify_line_cadence_form", False),
        ("app.services.card_statement", False),
        ("tools.pylint.tests.test_disables", False),
        ("tests_of_another_kind.test_it", False),
    ])
    def test_which_modules_are_judged(self, module, judged):
        """Every module of ``tests`` but ``tests/manual/``, and none outside it."""
        assert bool(self._said("assert rows == []", module)) is judged

    def test_the_names_are_the_ones_the_tests_have(self):
        """``tests/_empty.py`` gives each name asked for the empty of its kind."""
        module = ast.parse((REPO_ROOT / "tests" / "_empty.py").read_text(encoding="utf-8"))
        held = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in module.body if isinstance(node, ast.Assign)
        }
        assert held == {"EMPTY_LIST": [], "EMPTY_TUPLE": (), "EMPTY_DICT": {}}
        for name, empty in held.items():
            assert self._said(f"assert rows == {empty!r}") == [name]
