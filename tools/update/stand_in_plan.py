"""The plan as :func:`tools.update.host_teller.told` answers a teller on this computer, stood in
for in the tests of each command that tells through it (``test_host_alert.py``,
``test_scheduled_alert.py``, ``test_workflow_audit.py``), so no test reaches the plan.  How
``told`` runs ``quill alert`` is graded in ``test_host_teller.py``."""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping

from tools.update.teller import Untaken


def quill_alert(answer: str, sent: list[tuple[str, Mapping[str, object]]],
                refusal: Untaken | None = None, refusing: Collection[str] = ()
                ) -> Callable[[str, Mapping[str, object]], str]:
    """``quill alert`` as :func:`tools.update.host_teller.told` returns its answer: each teller
    and alert kept in ``sent``, in order, answered ``answer``; or ``refusal`` raised, for an
    alert told at one of the places ``refusing`` names where it names any, else for every
    alert."""
    def told(teller: str, inputs: Mapping[str, object]) -> str:
        """Keep the teller and the alert; answer it, or refuse it."""
        sent.append((teller, inputs))
        if refusal is not None and (not refusing or inputs["place"] in refusing):
            raise refusal
        return answer

    return told
