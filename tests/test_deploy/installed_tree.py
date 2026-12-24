"""The deploy's files as an installed tree lays them out, by their paths below the tree's root.

Production's package installs them so under ``/etc/shekel`` (``packages/homelab-shekel``, whose
test holds the package to this layout), and the deploy's behaviour tests copy them so into each
tree they run (``test_shekel_deploy_behaviour``), so a deploy the behaviour tests pass is one
that runs from the files the package installs.  The layout is the deploy script's header's
("Where it runs"): the script, the six files it loads, the launcher production starts it
through, the entries of the emergency command and the two restores, and the restore those run,
``scripts/restore.sh``, with the library it loads.
"""
from __future__ import annotations

import pathlib

from tests._repo_root import REPO_ROOT
from tests.test_deploy._repository import (
    DEPLOY_LAUNCHER, DEPLOY_LIB, DEPLOY_MAJOR, DEPLOY_REFUSALS, DEPLOY_RESTORE, DEPLOY_RUN,
    DEPLOY_SCRIPT,
)

#: Each file of the tree, by the repository's copy of it: the script, the five files it loads
#: from beside it, the container library at ``../scripts/`` from it, the launcher, and the
#: restore and its library beside the container library.  A tree's settings file is its own (the
#: behaviour tests write one into each tree), so it is not here.
TREE_FILES = {
    pathlib.Path("deploy") / "shekel-deploy.sh": DEPLOY_SCRIPT,
    pathlib.Path("deploy") / "_shekel_deploy_lib.sh": DEPLOY_LIB,
    pathlib.Path("deploy") / "_shekel_deploy_refusals.sh": DEPLOY_REFUSALS,
    pathlib.Path("deploy") / "_shekel_deploy_run.sh": DEPLOY_RUN,
    pathlib.Path("deploy") / "_shekel_deploy_major.sh": DEPLOY_MAJOR,
    pathlib.Path("deploy") / "_shekel_deploy_restore.sh": DEPLOY_RESTORE,
    pathlib.Path("deploy") / "shekel-deploy-launcher.sh": DEPLOY_LAUNCHER,
    pathlib.Path("scripts") / "_container_lib.sh": REPO_ROOT / "scripts" / "_container_lib.sh",
    pathlib.Path("scripts") / "restore.sh": REPO_ROOT / "scripts" / "restore.sh",
    pathlib.Path("scripts") / "_backup_lib.sh": REPO_ROOT / "scripts" / "_backup_lib.sh",
}

#: Each link of the tree, by what it points to, as the repository holds it: the emergency
#: command's entry and the two restores', the deploy started by other names (the script's header,
#: "The signature check is not an option", and its restores).
TREE_LINKS = {
    pathlib.Path("deploy") / "shekel-deploy-unchecked.sh": pathlib.Path("shekel-deploy.sh"),
    pathlib.Path("deploy") / "shekel-restore.sh": pathlib.Path("shekel-deploy.sh"),
    pathlib.Path("deploy") / "shekel-restore-unchecked.sh": pathlib.Path("shekel-deploy.sh"),
}
