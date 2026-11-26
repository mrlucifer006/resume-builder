import os
import tempfile
from pathlib import Path


class TempHome:
    """Context manager that sets RB_HOME to a temporary directory and restores it on exit."""

    def __init__(self) -> None:
        self._tmpdir: tempfile.TemporaryDirectory | None = None
        self._prev: str | None = None

    def __enter__(self) -> Path:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._prev = os.environ.get("RB_HOME")
        os.environ["RB_HOME"] = self._tmpdir.name
        return Path(self._tmpdir.name)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._prev is None:
            os.environ.pop("RB_HOME", None)
        else:
            os.environ["RB_HOME"] = self._prev
        if self._tmpdir is not None:
            self._tmpdir.cleanup()
