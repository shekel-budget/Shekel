"""What this repository keeps of the plan's tooling: CI's landing check (:mod:`landing`), the
commit hook that names each commit's task (:mod:`commit_hook`), the session-start hook's
release line (:mod:`release_due`), and what the release and update tools read of git and GitHub
through :mod:`door`.

The plan is read and written by the installed ``quill``, whose code is another repository,
``~/projects/shekel-tracker``.  The client that kept the plan on GitHub lived here until step#4282;
``git show cbc743679:tools/quill/<file>`` prints any file of it.
"""
