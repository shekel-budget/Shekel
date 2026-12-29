"""One import, put to the package privacy checker in the module it is made in."""

from pathlib import Path

import astroid
from astroid import nodes
from pylint.testutils import CheckerTestCase

from shekel_checkers import ShekelPackagePrivacyChecker


def _import_statement(
    source: str,
    module_name: str,
    path: "str | None" = None,
    is_package: bool = False,
) -> nodes.NodeNG:
    """Return the last statement of *source* parsed inside *module_name*.

    Args:
        source: Python source whose final statement is the import under test.
        module_name: Dotted name given to the enclosing module.
        path: Optional file path recorded on the module (drives the
            physical-membership test).
        is_package: Mark the module as a package ``__init__`` (drives
            relative-import resolution depth).

    Returns:
        The final top-level statement node (an Import or ImportFrom).
    """
    module = astroid.parse(source, module_name=module_name, path=path)
    if is_package:
        module.package = True
    return module.body[-1]


class _Asked(CheckerTestCase):
    """What the checker refuses of one import, as ``(what is private, whose it is)``."""

    CHECKER_CLASS = ShekelPackagePrivacyChecker

    def refused(
        self, source: str, importer: str, path: "Path | None" = None,
    ) -> list[tuple[str, str]]:
        """Return what is refused of the import ``source`` made in ``importer``.

        Args:
            source: Python source whose final statement is the import.
            importer: Dotted name of the module it is in.
            path: That module's file, for a case that turns on one.

        Returns:
            The arguments of each message, in order.
        """
        node = _import_statement(source, importer, str(path) if path else None)
        if isinstance(node, nodes.Import):
            self.checker.visit_import(node)
        else:
            self.checker.visit_importfrom(node)
        return [message.args for message in self.linter.release_messages()]
