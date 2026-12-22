"""The SQLAlchemy hybrid model: every read of a hybrid is unknown to astroid (ruling#5564).

:mod:`shekel_checkers.sqlalchemy_hybrid` is a model, not a checker, so it is graded twice:
by what astroid answers for a read once it is installed, and by what pylint's own checkers
then report.  Each answer the model changes is paired with the same read of a method
decorated with something that is NOT SQLAlchemy's hybrid -- a local class of the same
name -- which keeps astroid's own answer, so a model that changed every decorated method,
or none, fails here.  The limit its docstring states (a hybrid spelled as an attribute is
not modelled) is graded too, since a sentence a model writes about itself is a claim no
other test reads, and so is why it answers "unknown" rather than "a property": a property
read through its class is a callable to pylint, and ``Transfer.amount == x`` is not.
"""

import astroid
import pytest
from astroid import MANAGER, nodes, util
from pylint.checkers.base.comparison_checker import ComparisonChecker
from pylint.checkers.typecheck import TypeChecker
from pylint.testutils import CheckerTestCase, UnittestLinter

import shekel_checkers
from shekel_checkers.sqlalchemy_hybrid import (
    _decorated_hybrid,
    register_hybrid_model,
    unknown_tip,
)

#: A descriptor class named as SQLAlchemy's is: through the class it applies the getter to
#: the class, through a row to the row.
HYBRID_CLASS = """
class hybrid_property:
    def __init__(self, fget):
        self.fget = fget

    def __get__(self, instance, owner):
        return self.fget(owner if instance is None else instance)
"""

#: The model every snippet reads, decorated with whatever ``hybrid_property`` is in scope.
MODEL = """
class Model:
    column = None

    @hybrid_property
    def figure(self):
        return self.column
"""

#: A model with a SQLAlchemy hybrid, spelled as every one in ``app/models`` is.
HYBRID_MODEL = "from sqlalchemy.ext.hybrid import hybrid_property\n" + MODEL

#: The same model, its decorator a local class of the same name: NOT SQLAlchemy's.
LOOKALIKE_MODEL = HYBRID_CLASS + MODEL


@pytest.fixture(autouse=True)
def _sqlalchemy_hybrid_stand_in():
    """Register :data:`HYBRID_CLASS` as the module ``sqlalchemy.ext.hybrid``, for one test.

    The model reads an import's NAME and never the module it names
    (:func:`shekel_checkers.sqlalchemy_hybrid._binds_hybrid`), so a stand-in grades it
    as the real module would.  Without one, a read that infers the decorator builds the
    real SQLAlchemy package, which the conftest's cleanup discards after every test:
    measured 2026-12-21, 2-3.5 s a test, 11 tests in 16.9 s.  The conftest drops the
    stand-in after the test, as it drops every module a test registered.
    """
    astroid.parse(HYBRID_CLASS, module_name="sqlalchemy.ext.hybrid")


@pytest.fixture(name="hybrid_model")
def _hybrid_model():
    """Install the model on astroid's manager for one test, and take it off after.

    The manager is process-global, so the transform this adds is removed again,
    leaving whatever was registered before.
    """
    register_hybrid_model(MANAGER)
    yield
    MANAGER.unregister_transform(nodes.FunctionDef, unknown_tip, _decorated_hybrid)


def _answers(source: str) -> list:
    """Return what astroid infers for the expression *source* marks with ``#@``.

    Args:
        source: A module whose last line is the read to infer, marked ``#@``.

    Returns:
        Every inferred value, in order.
    """
    return list(astroid.extract_node(source).infer())


@pytest.mark.usefixtures("hybrid_model")
class TestWhatAstroidReadsAHybridAs:
    """Every read of a SQLAlchemy hybrid is unknown; a lookalike keeps astroid's answer."""

    def test_a_hybrid_read_through_its_class_is_unknown(self) -> None:
        """``Model.figure`` is the SQL expression, which astroid cannot know."""
        assert _answers(HYBRID_MODEL + "Model.figure #@") == [util.Uninferable]

    def test_a_lookalike_read_through_its_class_is_still_a_method(self) -> None:
        """A decorator of the same name that is not SQLAlchemy's is not modelled."""
        answers = _answers(LOOKALIKE_MODEL + "Model.figure #@")
        assert [type(answer) for answer in answers] == [astroid.UnboundMethod]

    def test_a_hybrid_read_through_a_row_is_unknown(self) -> None:
        """``Model().figure`` is the getter's value, which astroid cannot know either."""
        assert _answers(HYBRID_MODEL + "Model().figure #@") == [util.Uninferable]

    def test_a_lookalike_read_through_a_row_is_still_a_bound_method(self) -> None:
        """The row read of a decorator that is not SQLAlchemy's keeps astroid's answer."""
        answers = _answers(LOOKALIKE_MODEL + "Model().figure #@")
        assert [type(answer) for answer in answers] == [astroid.BoundMethod]

    def test_a_hybrid_imported_under_an_alias_is_modelled(self) -> None:
        """The import's real name decides, not the local one."""
        source = HYBRID_MODEL.replace(
            "import hybrid_property", "import hybrid_property as hybrid",
        ).replace("@hybrid_property", "@hybrid")
        assert "@hybrid\n" in source
        assert _answers(source + "Model.figure #@") == [util.Uninferable]

    def test_a_hybrid_spelled_as_an_attribute_is_not_modelled(self) -> None:
        """The stated limit: ``@hybrid.hybrid_property`` keeps astroid's answer."""
        source = HYBRID_MODEL.replace(
            "from sqlalchemy.ext.hybrid import hybrid_property",
            "from sqlalchemy.ext import hybrid",
        ).replace("@hybrid_property", "@hybrid.hybrid_property")
        assert "@hybrid.hybrid_property\n" in source
        answers = _answers(source + "Model.figure #@")
        assert [type(answer) for answer in answers] == [astroid.UnboundMethod]


def test_the_plugins_register_installs_the_model() -> None:
    """pylint's entry point, :func:`shekel_checkers.register`, is what installs it."""
    before = _answers(HYBRID_MODEL + "Model.figure #@")
    shekel_checkers.register(UnittestLinter())
    try:
        after = _answers(HYBRID_MODEL + "Model.figure #@")
    finally:
        MANAGER.unregister_transform(nodes.FunctionDef, unknown_tip, _decorated_hybrid)
    assert [type(answer) for answer in before] == [astroid.UnboundMethod]
    assert after == [util.Uninferable]


class _ReportedSymbols:
    """What a :class:`~pylint.testutils.CheckerTestCase`'s checker reports over a module."""

    def _symbols(self, source: str) -> list[str]:
        """Return the symbols the checker reports walking *source*.

        Args:
            source: A whole module.

        Returns:
            Each message's symbol, in order.
        """
        self.walk(astroid.parse(source))
        return [message.msg_id for message in self.linter.release_messages()]


@pytest.mark.usefixtures("hybrid_model")
class TestNoMemberOnAHybrid(_ReportedSymbols, CheckerTestCase):
    """``no-member`` is silent on a hybrid's SQL operator, and still speaks on a lookalike's."""

    CHECKER_CLASS = TypeChecker

    def test_a_hybrids_operator_through_its_class_is_not_flagged(self) -> None:
        """``Model.figure.is_(None)`` is the query every hybrid exists for."""
        assert not self._symbols(HYBRID_MODEL + "Model.figure.is_(None)\n")

    def test_a_lookalikes_operator_through_its_class_is_flagged(self) -> None:
        """The false positive the model removes, on what it does not model."""
        assert self._symbols(LOOKALIKE_MODEL + "Model.figure.is_(None)\n") == ["no-member"]


@pytest.mark.usefixtures("hybrid_model")
class TestComparingAHybrid(_ReportedSymbols, CheckerTestCase):
    """A hybrid compared through its class is no callable, where a plain property is one."""

    CHECKER_CLASS = ComparisonChecker

    def test_a_hybrid_compared_through_its_class_is_not_a_callable(self) -> None:
        """``Model.figure == 1`` is a SQL comparison, as ``Transfer.amount == x`` is."""
        assert not self._symbols(HYBRID_MODEL + "print(Model.figure == 1)\n")

    def test_a_plain_property_compared_through_its_class_is_one(self) -> None:
        """Why the model answers "unknown" and not "a property".

        astroid reads a property through its class as the property object, which is a
        function to this checker: a property model flagged
        ``Transfer.amount == data["amount"]`` (``app/routes/transfers/mutations.py``).
        """
        source = HYBRID_MODEL.replace("@hybrid_property", "@property")
        assert self._symbols(source + "print(Model.figure == 1)\n") == [
            "comparison-with-callable",
        ]
