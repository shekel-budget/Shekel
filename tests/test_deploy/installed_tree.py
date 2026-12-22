"""The deploy's files as an installed tree lays them out, by their paths below the tree's root.

Production's package installs them so under ``/etc/shekel`` (``packages/shekel-prod``, whose
test holds the package to this layout), and the deploy's behaviour tests copy them so into each
tree they run (``test_shekel_deploy_behaviour``), so a deploy the behaviour tests pass is one
that runs from the files the package installs.  The layout is the deploy script's header's
("Where it runs"): the script, the four files it loads, the launcher production starts it
through and the emergency command's entry.  The restore the script's refusals name is the
tree's own, which the behaviour tests read and never run, so it is not here.
"""
from __future__ import annotations

import pathlib

from tests._repo_root import REPO_ROOT
from tests.test_deploy._repository import (
    DEPLOY_LAUNCHER, DEPLOY_LIB, DEPLOY_REFUSALS, DEPLOY_RUN, DEPLOY_SCRIPT,
)

#: Each file of the tree, by the repository's copy of it: the script, the three files it loads
#: from beside it, the container library at ``../scripts/`` from it and the launcher.  A tree's
#: settings file is its own (the behaviour tests write one into each tree), so it is not here.
TREE_FILES = {
    pathlib.Path("deploy") / "shekel-deploy.sh": DEPLOY_SCRIPT,
    pathlib.Path("deploy") / "_shekel_deploy_lib.sh": DEPLOY_LIB,
    pathlib.Path("deploy") / "_shekel_deploy_refusals.sh": DEPLOY_REFUSALS,
    pathlib.Path("deploy") / "_shekel_deploy_run.sh": DEPLOY_RUN,
    pathlib.Path("deploy") / "shekel-deploy-launcher.sh": DEPLOY_LAUNCHER,
    pathlib.Path("scripts") / "_container_lib.sh": REPO_ROOT / "scripts" / "_container_lib.sh",
}

#: Each link of the tree, by what it points to, as the repository holds it: the emergency
#: command's entry, the deploy started by another name (the script's header, "The signature
#: check is not an option").
TREE_LINKS = {
    pathlib.Path("deploy") / "shekel-deploy-unchecked.sh": pathlib.Path("shekel-deploy.sh"),
}
