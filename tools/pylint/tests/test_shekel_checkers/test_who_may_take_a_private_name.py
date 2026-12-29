"""Who may take what an owner keeps private, by ``shekel-private-module-import``.

An owner's own tests are inside it: those of a package of ``app``, or of one file,
which are in ``tests/`` under its name (step#7456).  An underscore in a public file
says who a NAME is for: in ``app`` that file alone (step#7456), in ``tests`` the
files of its folder (step#7458).  What a private FILE is to the packages around it
is ``test_the_package_privacy_checker.py``'s.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from ._asked_of_an_import import _Asked

#: A private module of a package, and a name of it, as a test may reach for it.
_KERNEL = "from app.services.balance_at._kernel import build_account_balance_map"
_KERNEL_REFUSED = [("app.services.balance_at._kernel", "app.services.balance_at")]


@pytest.fixture(name="app_tree")
def _app_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An ``app`` package on disk, for the cases that turn on real files of it.

    ``app.dgate_pages`` holds two public files, ``writes`` with a private name
    and ``closes`` beside it, a private one, ``_shared``, and a private folder,
    ``_kept``, with a public file in it.  No real package of ``app`` has that name,
    so nothing astroid remembers of it can stand in for one.

    Returns:
        The folder of ``app.dgate_pages``.
    """
    pages = tmp_path / "app" / "dgate_pages"
    (pages / "_kept").mkdir(parents=True)
    (tmp_path / "app" / "__init__.py").write_text("", encoding="utf-8")
    (pages / "__init__.py").write_text("", encoding="utf-8")
    (pages / "writes.py").write_text("_settle = object()\n", encoding="utf-8")
    (pages / "closes.py").write_text("", encoding="utf-8")
    (pages / "_shared.py").write_text("_card = object()\n", encoding="utf-8")
    (pages / "_kept" / "__init__.py").write_text("", encoding="utf-8")
    (pages / "_kept" / "leaf.py").write_text("_card = object()\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    return pages


@pytest.fixture(scope="module", name="tests_tree")
def _tests_tree(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """A ``tests`` package on disk: whose a name is turns on which of its paths are files.

    ``tests.test_dgate_pages`` is a folder whose ``__init__`` and whose public file
    ``test_writes`` each hold a private name.  No real folder of ``tests`` has that
    name, so nothing astroid remembers of it can stand in for this one.

    **One tree for every case here, never one a test**: astroid keeps, as long as
    the process lives, the first file it found by each name, and a passed test's
    ``tmp_path`` goes as it ends, so a second case would be answered with a file
    that is gone.
    """
    root = tmp_path_factory.mktemp("dgate_tests")
    pages = root / "tests" / "test_dgate_pages"
    pages.mkdir(parents=True)
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "conftest.py").write_text("_owner = object()\n", encoding="utf-8")
    (pages / "__init__.py").write_text("_page = object()\n", encoding="utf-8")
    (pages / "test_writes.py").write_text("_settle = object()\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(root))
        yield


class TestAnOwnersOwnTests(_Asked):
    """The tests of a package, or of one file, are inside it; every other test is a stranger."""

    @pytest.mark.parametrize("source, importer", [
        # The folder that has the package's name, at any depth, and its own __init__.
        (_KERNEL, "tests.test_services.test_balance_at.test_forward"),
        (_KERNEL, "tests.test_services.test_balance_at.test_loans.test_terms"),
        (_KERNEL, "tests.test_services.test_balance_at"),
        ("import app.services.balance_at._kernel",
         "tests.test_services.test_balance_at.test_forward"),
        ("from app.services.balance_at import _inputs_for",
         "tests.test_services.test_balance_at.test_forward"),
        # One test file, where that is all the owner has.
        ("from app.utils.sign_in import _is_breached", "tests.test_utils.test_sign_in"),
        # A private file of app.services is for every service, and so for every service's tests.
        ("from app.services._recurrence_common import Step",
         "tests.test_services.test_balance_at.test_forward"),
    ])
    def test_reach_what_it_keeps_private(self, source: str, importer: str) -> None:
        """Each is where the app's own shape says that owner's tests are."""
        assert not self.refused(source, importer)

    @pytest.mark.parametrize("importer", [
        "tests.test_services.test_cash_fold",
        # A name that only begins with the owner's.
        "tests.test_services.test_balance_at_the_horizon",
        # The right name in another part's folder, and one level up.
        "tests.test_routes.test_balance_at.test_forward",
        "tests.test_balance_at",
        # What several tests share is nobody's own test.
        "tests._test_helpers._read_passes",
        "tests.conftest",
        # Tests filed by the app's name without the prefix.
        "tests.services.balance_at",
    ])
    def test_elsewhere_are_refused(self, importer: str) -> None:
        """A test of another subject asks the package's public surface, as the app does."""
        assert self.refused(_KERNEL, importer) == _KERNEL_REFUSED

    def test_a_files_tests_are_not_its_neighbours(self) -> None:
        """A private name is for that file's tests, not for the tests of the file beside it."""
        assert self.refused(
            "from app.utils.sign_in import _is_breached", "tests.test_utils.test_dates",
        ) == [("app.utils.sign_in._is_breached", "app.utils.sign_in")]

    def test_the_app_itself_has_none(self) -> None:
        """All of ``tests/`` would be the home of ``app``, so it has none and each is refused."""
        assert self.refused("from app import _register", "tests.test_config") == [
            ("app._register", "app")]

    def test_no_other_tree_has_any(self) -> None:
        """Only ``app`` keeps its tests under its own names in ``tests/``."""
        assert self.refused(
            "from tools.quill._git import run", "tests.test_quill.test_run",
        ) == [("tools.quill._git", "tools.quill")]


class TestAPrivateNameOfTheApp(_Asked):
    """An underscore in a public file of ``app`` means that file, whoever asks from outside."""

    @pytest.mark.parametrize("source, importer, private, owner", [
        ("from app.utils.sign_in import _is_breached", "app.routes.auth",
         "app.utils.sign_in._is_breached", "app.utils.sign_in"),
        ("from app.utils.sign_in import _is_breached as asked", "app.routes.auth",
         "app.utils.sign_in._is_breached", "app.utils.sign_in"),
        # The file beside it is outside it too, by either spelling.
        ("from app.utils.sign_in import _is_breached", "app.utils.dates",
         "app.utils.sign_in._is_breached", "app.utils.sign_in"),
        ("from .sign_in import _is_breached", "app.utils.dates",
         "app.utils.sign_in._is_breached", "app.utils.sign_in"),
        # A name a package's __init__ defines or passes on is the package's.
        ("from app.routes.grid import _row_label", "app.routes.savings",
         "app.routes.grid._row_label", "app.routes.grid"),
        ("from app import _register", "scripts.seed_user", "app._register", "app"),
    ])
    def test_is_refused_outside_its_file(
        self, source: str, importer: str, private: str, owner: str,
    ) -> None:
        """The message names the name and the file it belongs to."""
        assert self.refused(source, importer) == [(private, owner)]

    def test_each_one_is_reported(self) -> None:
        """One statement can take several, and what is public beside them is left alone."""
        assert self.refused(
            "from app.utils.sign_in import _is_breached, sign_in, _attempts", "app.routes.auth",
        ) == [("app.utils.sign_in._is_breached", "app.utils.sign_in"),
              ("app.utils.sign_in._attempts", "app.utils.sign_in")]

    @pytest.mark.parametrize("source, importer", [
        ("from app.routes.grid import _row_label", "app.routes.grid.page"),
        ("from app import _register", "app.routes.grid"),
        ("from app.utils.sign_in import sign_in", "app.routes.auth"),
        ("from app import __version__", "scripts.seed_user"),
    ])
    def test_is_its_owners_to_use(self, source: str, importer: str) -> None:
        """A package's files use the names of its ``__init__``; public names are anyone's."""
        assert not self.refused(source, importer)

    def test_a_file_in_the_same_folder_is_outside_it(self, app_tree: Path) -> None:
        """A module has no folder of its own, so a sibling's file is no way in.

        The trap of asking one question of packages and files alike: the folder
        ``writes.py`` is in is its package's, and read as the file's own it lets
        ``closes.py`` take what ``writes.py`` keeps private.
        """
        assert self.refused(
            "from app.dgate_pages.writes import _settle",
            "app.dgate_pages.closes", app_tree / "closes.py",
        ) == [("app.dgate_pages.writes._settle", "app.dgate_pages.writes")]

    @pytest.mark.parametrize("private", ["_shared", "_kept.leaf"])
    def test_a_private_files_names_are_its_packages(
        self, app_tree: Path, private: str,
    ) -> None:
        """What a private file defines, the files of its package pass round freely.

        So is a public file's inside a private folder: the folder is what is private.
        """
        assert not self.refused(
            f"from app.dgate_pages.{private} import _card",
            "app.dgate_pages.closes", app_tree / "closes.py",
        )


@pytest.mark.usefixtures("tests_tree")
class TestAPrivateNameOfTheTests(_Asked):
    """An underscore in a public file of ``tests`` means that folder (step#7458)."""

    @pytest.mark.parametrize("source, importer, private, owner", [
        # Another subject's folder, a folder's own neighbour, and what every test shares.
        ("from tests.test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_other.test_reads",
         "tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
        ("from tests.test_dgate_pages.test_writes import _settle as settle",
         "tests.test_dgate_alone",
         "tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
        ("from ..test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_other.test_reads",
         "tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
        ("from tests.test_dgate_pages.test_writes import _settle", "tests._shared",
         "tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
        # A name that only begins with the folder's.
        ("from tests.test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_pages_again.test_reads",
         "tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
        # What a folder's __init__ defines is that folder's, not the one's it is in.
        ("from tests.test_dgate_pages import _page", "tests.test_dgate_alone",
         "tests.test_dgate_pages._page", "tests.test_dgate_pages"),
        # A file nobody can find has no folder to share it with.
        ("from tests.test_dgate_pages.test_gone import _settle",
         "tests.test_dgate_pages.test_reads",
         "tests.test_dgate_pages.test_gone._settle", "tests.test_dgate_pages.test_gone"),
    ])
    def test_is_refused_outside_its_folder(
        self, source: str, importer: str, private: str, owner: str,
    ) -> None:
        """The message names the name and the folder it belongs to."""
        assert self.refused(source, importer) == [(private, owner)]

    def test_each_one_is_reported(self) -> None:
        """One statement can take several, and what is public beside them is left alone."""
        assert self.refused(
            "from tests.test_dgate_pages.test_writes import _settle, settle, _close",
            "tests.test_dgate_alone",
        ) == [("tests.test_dgate_pages.test_writes._settle", "tests.test_dgate_pages"),
              ("tests.test_dgate_pages.test_writes._close", "tests.test_dgate_pages")]

    @pytest.mark.parametrize("source, importer", [
        # The file beside it, by either spelling, its folder's conftest and a folder inside.
        ("from tests.test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_pages.test_reads"),
        ("from .test_writes import _settle", "tests.test_dgate_pages.test_reads"),
        ("from tests.test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_pages.conftest"),
        ("from tests.test_dgate_pages.test_writes import _settle",
         "tests.test_dgate_pages.test_deep.test_reads"),
        ("from tests.test_dgate_pages import _page", "tests.test_dgate_pages.test_reads"),
        # A file of tests/ itself has every test's folder, and a public name is anyone's.
        ("from tests.conftest import _owner", "tests.test_dgate_other.test_reads"),
        ("from tests.test_dgate_pages.test_writes import settle", "tests.test_dgate_alone"),
    ])
    def test_is_its_folders_to_use(self, source: str, importer: str) -> None:
        """The tests of one subject are often several files, and share what they build with."""
        assert not self.refused(source, importer)

    def test_a_private_file_is_its_folders_whatever_the_name(self) -> None:
        """A public name of another folder's private file is refused for the file, once."""
        assert self.refused(
            "from tests.test_dgate_pages._helpers import a_card, _settle",
            "tests.test_dgate_alone",
        ) == [("tests.test_dgate_pages._helpers", "tests.test_dgate_pages")]
