"""The weekly dependency update (ruling#2351, ruling#2448-ruling#2450), each module run by a
job of ``.github/workflows/updates.yml``: the Monday lock refresh (``refresh``), which asks uv
whether the week's lock installs (``install``), by the job that holds no secret and runs package
code, writing the folder ``folder`` lays out; the publish of that folder (``publish``) and the
daily queue (``queue``), by the jobs that hold the update App's token (``app``) and run main's
own code and no package code but the ``landing`` group's, installed from main's lock, each file
checked against its hash; the daily issue saying a release is due (``due``, ruling#2829) on
that code and that group with no App's token; and the alert of a failed run (``alert``), which
``.github/workflows/docker-publish.yml``'s weekly rebuild runs too (ruling#3724). The queue
and the alert tell the plan tracker through what its tellers share (``teller``). What the queue
decides is one module (``judge``), and what the publish decides another (``publishing``), each
of which this computer's Gitea asks too (step#4379): its queue (``gitea_queue``, by Gitea's API,
``gitea``), its publish (``gitea_publish``) and the notice that a release is due
(``release_told``), the queue and the notice telling the plan through the installed ``quill``
(``host_teller``), as does the alert of a failed run there (``host_alert``).  Each runs there
from ``forge/updates/update.sh``, at the commit of ``dev`` its run read (ruling#5023), the
refresh as an account of its own that holds no token; the alert alone runs from a copy
``forge/updates/install.sh`` installs (ruling#5159).
Beside them, the daily scan of the image production is running and its judge (``scan``,
ruling#3720, ruling#3825), with what it saw (``scan_seen``) and the readers each part shares
(``_scan_data``), which the scan's command runs on this host and tells the plan tracker through
the installed ``quill`` (``scan_alerts``, ruling#4317), and no job of the workflow runs:
the scan's findings stay off GitHub (ruling#3785).  So too the daily workflow audit, zizmor's
online checks of the workflows (``workflow_audit``, ruling#5134), run on this host from a clone of
its own (``forge/scheduled-checks/``), its failure told by the alert of a failed run there
(``host_alert``)."""
