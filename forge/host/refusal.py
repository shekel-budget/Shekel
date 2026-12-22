"""What homelab-apply raises when it stops: its message says why."""


class Refusal(Exception):
    """homelab-apply stops before the install, or when pacman fails it, for the reason its message
    gives."""


class Unfinished(Exception):
    """homelab-apply installed the commit, and a step after the install failed: its message says
    which."""
