"""Where the backend keeps its files.

All paths are derived from one root so that tests can point the whole backend
at a temporary directory, and so that the layout is described in one place.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """File layout of an installed frame.

    ``root`` is ``/`` on a real frame and a temporary directory in tests.
    """

    root: Path = Path("/")

    @classmethod
    def from_env(cls) -> Paths:
        """Root from ``CLEI_FRAME_ROOT``, else ``/``."""
        return cls(root=Path(os.environ.get("CLEI_FRAME_ROOT", "/")))

    @property
    def etc(self) -> Path:
        return self.root / "etc" / "clei-frame"

    @property
    def var(self) -> Path:
        return self.root / "var" / "lib" / "clei-frame"

    @property
    def run(self) -> Path:
        return self.root / "run" / "clei-frame"

    @property
    def config_file(self) -> Path:
        return self.etc / "config.toml"

    @property
    def database(self) -> Path:
        return self.var / "clei-frame.db"

    @property
    def photos(self) -> Path:
        return self.var / "photos"

    @property
    def originals(self) -> Path:
        return self.photos / "original"

    @property
    def rendered(self) -> Path:
        return self.photos / "rendered"

    @property
    def thumbnails(self) -> Path:
        return self.photos / "thumb"

    @property
    def control_socket(self) -> Path:
        return self.run / "api.sock"

    def create_directories(self) -> None:
        """Create everything the daemon writes to."""
        for directory in (
            self.var,
            self.originals,
            self.rendered,
            self.thumbnails,
            self.run,
        ):
            directory.mkdir(parents=True, exist_ok=True)
