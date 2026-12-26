"""AST helpers shared by more than one Shekel checker.

Kept in a single leaf module so each per-rule checker module depends only on
these primitives, never on a sibling checker module -- the package's SOLID
dependency direction is ``<rule module> -> _common``, and ``_common`` imports
nothing from the package. The names stay underscore-prefixed (package-private)
because they are an internal contract between the checker modules and their
unit tests, not a public API.
"""

from astroid import nodes

# The dynamic-attribute builtin whose literal-string form writes a column the
# AssignAttr visitor never sees.
_SETATTR_BUILTIN = "setattr"
# Bulk-write method names: the SQLAlchemy ``Query.update({...})`` /
# ``Update.values(...)`` forms that write columns without ever producing an
# AssignAttr.
_BULK_WRITE_METHODS = frozenset({"update", "values"})
_DICT_BUILTIN = "dict"


def _is_string_const(node: nodes.NodeNG) -> bool:
    """Return True if ``node`` is a string literal constant."""
    return isinstance(node, nodes.Const) and isinstance(node.value, str)


def _called_name_in(node: nodes.Call, names: frozenset[str]) -> str | None:
    """Return the called name if it is in ``names``, else ``None``.

    Matches the bare-name import form (``apply_status_change(...)``) and the
    attribute form (``status_seam.apply_status_change(...)``) alike; name
    matching keeps the checker fast, and the guarded names are distinctive
    enough to carry no realistic collision risk.  ``node`` is the call
    expression under inspection.
    """
    func = node.func
    if isinstance(func, nodes.Name) and func.name in names:
        return func.name
    if isinstance(func, nodes.Attribute) and func.attrname in names:
        return func.attrname
    return None


def _module_in_allowlist(node: nodes.NodeNG, modules: frozenset[str]) -> bool:
    """Return True if ``node``'s enclosing module is in ``modules``.

    Matches the enclosing module's fully-qualified name (``node.root().name``)
    against ``modules`` exactly, or as a package prefix (``<module>.`` ...) so a
    module later split into a package keeps its submodules inside the set.
    Matching the FULL path -- not the basename -- means a same-named module in
    another package (a hypothetical ``app/routes/balance_at.py``) is NOT matched,
    so an allowlist cannot be silently bypassed by a name collision (a false
    negative is the dangerous mode for a fence).  An empty / unresolvable name
    matches nothing, so the call fails closed (is flagged): the safe direction.
    The trailing dot in the prefix test is required so a sibling like
    ``app.services.balance_resolver_helpers`` does not match
    ``app.services.balance_resolver``.

    Args:
        node: Any AST node; its ``root()`` module name is the value tested.
        modules: The frozenset of fully-qualified module names that are exempt.

    Returns:
        ``True`` if the enclosing module is allowlisted, else ``False``.
    """
    name = node.root().name or ""
    return any(
        name == module or name.startswith(module + ".")
        for module in modules
    )


def _setattr_name(node: nodes.Call) -> str | None:
    """Return the attribute ``setattr(<x>, "name", ...)`` writes, ``None`` for any other call.

    Only the literal form is visible: a name worked out as the code runs, such as a loop over
    a form's fields, is not matched, and the loop's own exclusions govern it.
    """
    if not (
        isinstance(node.func, nodes.Name)
        and node.func.name == _SETATTR_BUILTIN
        and len(node.args) >= 2
        and _is_string_const(node.args[1])
    ):
        return None
    return node.args[1].value


def _bulk_written_names(node: nodes.Call) -> list[str]:
    """Return the columns a bulk ``.update(...)`` or ``.values(...)`` call names, in order.

    The forms of a payload that can be read off the call: a keyword (``.values(day=...)``), a
    dict written there, its keys strings, column attributes (``Transaction.status_id``) or
    bare names holding one, and ``dict(day=...)``.  A payload built elsewhere and passed by
    name is not visible.  Matched by the method's name, so a plain dict's
    ``.update(status_id=...)`` counts too: write the subscript form instead
    (``payload["status_id"] = ...``).
    """
    if not (
        isinstance(node.func, nodes.Attribute)
        and node.func.attrname in _BULK_WRITE_METHODS
    ):
        return []
    named = [keyword.arg for keyword in node.keywords or [] if keyword.arg]
    for arg in node.args:
        if isinstance(arg, nodes.Dict):
            named += [name for name in map(_key_name, (key for key, _ in arg.items)) if name]
        elif (
            isinstance(arg, nodes.Call)
            and isinstance(arg.func, nodes.Name)
            and arg.func.name == _DICT_BUILTIN
        ):
            named += [keyword.arg for keyword in arg.keywords or [] if keyword.arg]
    return named


def _key_name(key: nodes.NodeNG) -> str | None:
    """Return the column a bulk payload's *key* names, or ``None``."""
    if _is_string_const(key):
        return key.value
    if isinstance(key, nodes.Attribute):
        return key.attrname
    return key.name if isinstance(key, nodes.Name) else None
