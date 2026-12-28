"""Plan step X-au-g-2c-3a: a loan's cash is divided in exactly ONE place.

Finding **N-409** was not a typo in one branch.  Four producers each stated
"cash covers interest and escrow first, the rest pays the debt down", and one of
them -- ``loan_payment_service._engine_prep``'s escrow floor -- disagreed, so a
``$1,700.00`` payment against a ``$1,910.95`` installment read as exactly on
schedule while the balance seam put the owner ``$210.95`` further behind.

**The duplication was FORCED BY THE LAYERING rather than chosen**, which is what
these tests pin.  The rule lived in ``loan_ledger._split`` (import closure 23
modules); ``amortization_engine`` (closure 2) and ``rate_period_engine``
(closure 3) sit BELOW it, so reaching it was the cycle ``loan_ledger._split ->
rate_period_engine -> amortization_engine``.  Each restated it instead.  The
remedy was to move :func:`~app.utils.money.apply_payment_cash` down beside
the CHARGE half, shared from that leaf since E-24 (``accrue_monthly_interest``
until plan step recurrence:R16-d, :func:`~app.utils.money.installment_interest`
since) -- so both halves of a loan payment's arithmetic are reachable from
every walk.

:class:`TestTheAllocationSitsBelowEveryWalk` pins that the shared rule is still
reachable from every walk: it fails if the rule is moved back up, which is the
state that MADE restating it necessary.

*A second class, ``TestEveryWalkAllocatesThroughTheOneRule``, held each
producer's split EQUAL to the shared rule's over a swept input space, so a
producer restating the rule, however subtly, failed it.  Its last producer was
the contract's forward projection (``amortization_engine._projection``'s
``_apply_contractual_payment`` and the ``is_last_month`` closing rule beside
it), until plan step recurrence:R16-f (ruling R-R53) deleted that walk: the
one replay (``loan_ledger.replay_loan_events``) is the rule's one caller, and
it closes a loan by its own closing payment (``loan_ledger.ClosingCash``),
graded in ``test_a_closing_payment_in_the_replay``.  The class went with the
arm it graded, as the override arm's test went at plan step R7d-g-3 (ruling
**R-R88**).*
"""

import ast
import pathlib

import pytest

from tests._repo_root import REPO_ROOT

# Anchored to THIS file, not the working directory: the closure tests below
# walk the tree, and a relative path would silently grade an empty set from
# any cwd but the repo root.
APP_ROOT = REPO_ROOT / "app"


class TestTheAllocationSitsBelowEveryWalk:
    """The shared rule stays reachable from every walk that needs it."""

    @staticmethod
    def _closure(start: str) -> set[str]:
        """Return *start*'s transitive ``app.`` import closure, by package."""
        def package(path: pathlib.Path) -> str:
            parts = list(
                path.resolve().relative_to(APP_ROOT.parent).with_suffix("").parts
            )
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if len(parts) >= 3 and parts[1] in {
                    "services", "utils", "models", "routes"}:
                return ".".join(parts[:3])
            return ".".join(parts)

        def normalise(name: str) -> str:
            parts = name.split(".")
            if len(parts) >= 3 and parts[1] in {
                    "services", "utils", "models", "routes"}:
                return ".".join(parts[:3])
            return name

        edges: dict[str, set[str]] = {}
        for path in APP_ROOT.rglob("*.py"):
            source = package(path)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            # ``ast.walk``, not ``tree.body``: a FUNCTION-LOCAL import is the
            # one shape that keeps the coupling while dodging the cycle
            # Python would otherwise raise, so it is the regression this has
            # to see.  ``from app.services import x`` also has to be joined
            # with its alias -- its ``node.module`` is bare ``app.services``,
            # which a prefix test on ``"app.services."`` silently misses.
            for node in ast.walk(tree):
                targets: set[str] = set()
                if isinstance(node, ast.ImportFrom) and node.level == 0:
                    if node.module and node.module.startswith("app"):
                        targets.add(node.module)
                        targets.update(
                            f"{node.module}.{alias.name}"
                            for alias in node.names
                        )
                elif isinstance(node, ast.Import):
                    targets.update(
                        alias.name for alias in node.names
                        if alias.name.startswith("app")
                    )
                for target in targets:
                    if target.startswith("app"):
                        edges.setdefault(source, set()).add(normalise(target))
        seen: set[str] = set()
        stack = [start]
        while stack:
            for dependency in edges.get(stack.pop(), ()):
                if dependency not in seen:
                    seen.add(dependency)
                    stack.append(dependency)
        return seen

    def test_the_rule_depends_on_nothing_in_services(self):
        """``app.utils.money`` is a LEAF, which is what makes it reachable.

        The moment it imports a service, some walk below that service can no
        longer call it and has to restate the rule -- exactly the state
        ``loan_ledger._split`` was in.
        """
        closure = self._closure("app.utils.money")
        offenders = {name for name in closure
                     if name == "app.services"
                     or name.startswith("app.services.")}
        assert not offenders, (
            f"app.utils.money reaches {sorted(offenders)}; the allocation is "
            "no longer below every walk"
        )

    @pytest.mark.parametrize("walk", [
        "app.services.loan_ledger",
        "app.services.balance_at",
    ])
    def test_every_walk_can_reach_the_rule(self, walk):
        """Each loan walk imports the leaf the rule lives in.

        Two since plan step recurrence:R16-f deleted the amortization engine's
        contractual projection, which made the engine no walk; it went from
        three when plan step recurrence:R16-e deleted the rate engine's
        ``replay_schedule``, its row step and its entry here going with it
        (ruling#3382).
        """
        assert "app.utils.money" in self._closure(walk), (
            f"{walk} cannot reach app.utils.money, so it cannot call the one "
            "allocation and will have to restate it"
        )
