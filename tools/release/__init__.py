"""What a release carries, and what may be cleaned up after it: the ``/release`` skill's
tested half (step X-cx's L9a, card ``step#9``).  Nothing here writes to GitHub or
deploys; ``plan`` reads the tracker's cards.

Its surface outside the package: :func:`repository`, the GitHub repository a checkout's
``origin`` names, which the deploy's tests hold the deploy script's one name to, the
:class:`ReleaseError` it raises, and :data:`HOST`, the units on this host whose runs the release
check reads, which ``forge/updates``' tests hold the unit files to."""

from tools.release._model import ReleaseError
from tools.release._updates import HOST, repository

__all__ = ["HOST", "ReleaseError", "repository"]
