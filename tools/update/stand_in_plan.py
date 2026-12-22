"""The plan as :func:`tools.update.host_teller.told` answers a teller on this computer, stood in
for in the tests of each command that tells through it (``test_host_alert.py``,
``test_scheduled_alert.py``, ``test_workflow_audit.py``), so no test reaches the plan.  How
``told`` runs ``quill alert`` is graded in ``test_host_teller.py``."""
from __future__ import annotations

from collections.abc import Collection, Mapping

from tools.update.teller import Untaken


class Plan:
    """``quill alert`` as :func:`tools.update.host_teller.told` returns its answer: each teller
    and alert kept in ``sent``, in order, answered ``answer``; or ``refusal`` raised, for an
    alert told at one of the places ``refusing`` names where it names any, else for every
    alert."""

    def __init__(self, answer: str, refusal: Untaken | None = None,
                 refusing: Collection[str] = ()) -> None:
        """Hold the answer, and the refusal and where it is raised, if any."""
        self.answer = answer
        self.refusal = refusal
        self.refusing = refusing
        self.sent: list[tuple[str, Mapping[str, object]]] = []

    def __call__(self, teller: str, inputs: Mapping[str, object]) -> str:
        """Keep the teller and the alert; answer it, or refuse it."""
        self.sent.append((teller, inputs))
        if self.refusal is not None and (not self.refusing or inputs["place"] in self.refusing):
            raise self.refusal
        return self.answer
