"""What a block of code logs: one logger's records, kept for a test to read."""

import logging


class LogCapture:
    """Keep the records one logger takes while the block runs.

    A test names the logger that should speak, so an event of another module cannot satisfy it.
    The logger stops propagating meanwhile: the app's logging config puts a JSON handler on the
    root, which would print each record among the test's own output.
    """

    def __init__(self, logger_name: str, level: int = logging.DEBUG) -> None:
        """Name the logger to capture and the lowest *level* to keep."""
        self.records: list[logging.LogRecord] = []
        self._logger = logging.getLogger(logger_name)
        self._level = level
        self._handler = logging.Handler()
        self._handler.emit = self.records.append
        self._before = (self._logger.level, self._logger.propagate)

    def __enter__(self) -> "LogCapture":
        """Start capturing, the logger's own level and propagation set aside."""
        self._before = (self._logger.level, self._logger.propagate)
        self._logger.addHandler(self._handler)
        self._logger.setLevel(self._level)
        self._logger.propagate = False
        return self

    def __exit__(self, *exc) -> None:
        """Stop capturing, and put both back."""
        level, propagate = self._before
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(level)
        self._logger.propagate = propagate

    def find_all(self, event_name: str) -> list[logging.LogRecord]:
        """Every record whose ``event`` is *event_name*, in the order they were logged."""
        return [one for one in self.records if getattr(one, "event", None) == event_name]

    def find(self, event_name: str) -> logging.LogRecord | None:
        """The first record whose ``event`` is *event_name*, or ``None``, which leaves the
        failure's message to the test."""
        return next(iter(self.find_all(event_name)), None)

    def event_summary(self) -> list[tuple[str, str | None]]:
        """Each record's level and event, for a failure's message."""
        return [(one.levelname, getattr(one, "event", None)) for one in self.records]
