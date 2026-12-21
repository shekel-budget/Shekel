"""What homelab-apply raises when it will not go on: its message says why."""


class Refusal(Exception):
    """homelab-apply refuses, for the reason its message gives."""
