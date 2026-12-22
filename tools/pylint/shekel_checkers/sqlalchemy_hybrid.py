"""What a SQLAlchemy hybrid property is, as astroid reads it: unknown, on every read.

**Not a checker: a model the linter is taught** (step#4792, ruling#5564).  astroid
has no model of ``sqlalchemy.ext.hybrid.hybrid_property`` (its own SQLAlchemy
brain covers ``sessionmaker`` alone), so it reads a method decorated with one as
the bare getter: an unbound method through the class, a bound one through a row.
SQLAlchemy hands back neither.  Through the class a hybrid is its SQL expression,
the getter (or its ``.expression``) applied to the class; through a row it is the
getter's value.  So pylint's ``no-member`` read
``Transfer.amount_source_id.is_(None)`` as a method with no ``is_``, a false
positive: pylint excuses a member "a decorator may supply" on a decorated
function or bound method, never an unbound one (pylint 4.2.0,
``checkers/typecheck.py``).

**Measured 2026-12-21, step#4792's root-cause check.**  Under pylint 4.1.3 the
false positive had reached ``app/`` twice, each answered with a scoped disable
in ``app/services/statement_match`` (``_directory`` and ``_vocabulary``) that this
model deleted.  A third,
``tests/manual/_amount_resolver_perturbations.py``, passed 4.1.3 only because
astroid 4.3.4 cached the "uninferable" answer its spent inference budget made
(113 of 100 nodes), so ``no-member`` never saw the method; astroid 4.4 stops
caching such an answer (pylint-dev/pylint#11582), and the Monday lock refresh's
lint failed on that line.

**Every read is unknown** (ruling#5564): astroid answers a hybrid as
``Uninferable``, through the class and through a row alike, and pylint checks
nothing on an answer it cannot know.  That is never wrong, since astroid cannot
reach the value by either read (it cannot infer the getter's own target, the
double-underscored column).  What it gives up is every check pylint made on a
hybrid's value, of its members and of the arguments of a call on one
(``too-many-function-args``), and none was correct: each read the getter where
SQLAlchemy hands back an expression or a value, so it flagged ``.is_`` and a
typo of it alike.

**A hybrid is found by LOOKUP, never by inference.**  A method is modelled when
one of its decorators is a bare name whose binding in scope is
``from sqlalchemy.ext.hybrid import hybrid_property``, under that name or an
alias.  Inference would spend the caller's budget and, under astroid 4.3.4,
read the cache of answers a spent budget made, the mechanism that hid the line
above: a prototype that confirmed the decorator by inference missed
``_directory``'s site under pylint 4.1.3.  A lookup of the name's binding gives
the same answer on every run.

**Two spellings are not modelled**, and each keeps the false positive, which
fails loud.  One is a hybrid spelled as an attribute (``hybrid.hybrid_property``).
The other is SQLAlchemy's classic same-name form, a getter followed by a def of
the same name decorated ``@figure.expression`` or ``@figure.setter``: astroid
reads the class attribute as that last def, whose decorator is an attribute.
Each of the eight hybrids in ``app/models`` is a bare ``@hybrid_property``
getter, and the two with an expression add it as ``@name.inplace.expression``
on a def of another name, which leaves the getter the class attribute.

The package's :func:`~shekel_checkers.register` calls :func:`register_hybrid_model`,
so every pylint run that loads the plugin (``.pylintrc``'s ``load-plugins``) reads
hybrids this way.
"""

from collections.abc import Iterator

from astroid import inference_tip, nodes, util
from astroid.context import InferenceContext
from astroid.manager import AstroidManager

#: The module SQLAlchemy defines the hybrid descriptor in, as an import spells it.
HYBRID_MODULE = "sqlalchemy.ext.hybrid"

#: The descriptor's own name in :data:`HYBRID_MODULE`.
HYBRID_NAME = "hybrid_property"


def _binds_hybrid(decorator: nodes.NodeNG) -> bool:
    """Return whether *decorator* is a bare name bound to SQLAlchemy's hybrid.

    Args:
        decorator: One decorator expression of a function.

    Returns:
        ``True`` when it is a name whose binding, looked up in its own scope,
        is ``from sqlalchemy.ext.hybrid import hybrid_property``, aliased or
        not.  An attribute, a call, or a name bound any other way (a local
        class of the same name, say) answers ``False``.
    """
    if not isinstance(decorator, nodes.Name):
        return False
    _scope, bindings = decorator.lookup(decorator.name)
    return any(
        isinstance(binding, nodes.ImportFrom)
        and binding.modname == HYBRID_MODULE
        and binding.real_name(decorator.name) == HYBRID_NAME
        for binding in bindings
    )


def _decorated_hybrid(function: nodes.FunctionDef) -> bool:
    """Return whether one of *function*'s decorators is SQLAlchemy's hybrid.

    The transform's predicate, asked of every function astroid builds, so it
    reads no inference (see the module docstring).

    Args:
        function: A function astroid has built.

    Returns:
        Whether :func:`_binds_hybrid` holds for any of its decorators.
    """
    return function.decorators is not None and any(
        _binds_hybrid(decorator) for decorator in function.decorators.nodes
    )


def _unknown(
    _function: nodes.FunctionDef, _context: InferenceContext | None = None,
) -> Iterator[util.UninferableBase]:
    """Return what astroid reads a hybrid as: unknown, on every read.

    The inference tip.  astroid hands it the hybrid's getter and the read's
    inference context, and it reads neither: the answer is the same for every
    hybrid and every read of one (ruling#5564).

    Returns:
        An iterator over the one answer, ``Uninferable``.
    """
    return iter((util.Uninferable,))


#: The tip, built once, so :func:`register_hybrid_model` registers the same
#: transform every time and a test can unregister exactly the one it added.
unknown_tip = inference_tip(_unknown)


def register_hybrid_model(manager: AstroidManager) -> None:
    """Teach *manager* to read every SQLAlchemy hybrid as unknown.

    Args:
        manager: The astroid manager pylint builds every module with.
    """
    manager.register_transform(nodes.FunctionDef, unknown_tip, _decorated_hybrid)
