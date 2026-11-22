"""The photo library: files on disk plus rows in SQLite.

Adding a photo does the expensive work once — decode, fit, dither, thumbnail —
and keeps the result, so showing it later is a file read and an SPI transfer.
Files are named after the content checksum, so a photo interrupted half-way
through ingest leaves at most one stray file and never a row pointing at
nothing.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from clei_frame.imaging.pipeline import render
from clei_frame.paths import Paths
from clei_frame.storage import Photo, Storage

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


class UnsupportedPhoto(ValueError):
    """The file is not something the pipeline can render."""


@dataclass(frozen=True)
class LibrarySettings:
    size: tuple[int, int]
    tone: float
    fit: str


class Library:
    def __init__(self, storage: Storage, paths: Paths, settings: LibrarySettings) -> None:
        self._storage = storage
        self._paths = paths
        self._settings = settings

    # -- reading -----------------------------------------------------------

    def configure(self, *, tone: float, fit: str) -> None:
        """Apply new render settings; existing renders are left as they are."""
        self._settings = LibrarySettings(size=self._settings.size, tone=tone, fit=fit)

    def photos(self) -> list[Photo]:
        return self._storage.photos()

    def photo(self, photo_id: str) -> Photo | None:
        return self._storage.photo(photo_id)

    def current(self) -> Photo | None:
        current_id = self._storage.current_photo_id()
        if current_id is None:
            return None
        return self._storage.photo(current_id)

    def empty(self) -> bool:
        return not self.photos()

    # -- writing -----------------------------------------------------------

    def add(self, source: Path, *, title: str = "") -> tuple[Photo, bool]:
        """Add a photo. Returns the photo and whether it was new."""
        suffix = source.suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise UnsupportedPhoto(f"{suffix or 'no extension'} is not a supported image format")

        data = source.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()

        existing = self._storage.photo_by_checksum(checksum)
        if existing is not None:
            logger.info("photo already in the library: %s", existing.id)
            return existing, False

        original = self._paths.originals / f"{checksum}{suffix}"
        rendered = self._paths.rendered / f"{checksum}.png"
        thumbnail = self._paths.thumbnails / f"{checksum}.png"

        for directory in (self._paths.originals, self._paths.rendered, self._paths.thumbnails):
            directory.mkdir(parents=True, exist_ok=True)

        # Copy the source first, so the original survives even if rendering
        # fails, and so a retry does not need the caller's file.
        shutil.copyfile(source, original)
        try:
            result = render(
                original,
                self._settings.size,
                tone=self._settings.tone,
                fit=self._settings.fit,
            )
        except Exception:
            original.unlink(missing_ok=True)
            raise

        result.rendered.save(rendered, optimize=True)
        result.thumbnail.save(thumbnail, optimize=True)

        photo = self._storage.add_photo(
            title=title or source.stem,
            original=str(original.relative_to(self._paths.photos)),
            rendered=str(rendered.relative_to(self._paths.photos)),
            thumbnail=str(thumbnail.relative_to(self._paths.photos)),
            width=result.width,
            height=result.height,
            size=len(data),
            checksum=checksum,
        )
        logger.info("added photo %s (%s)", photo.id, photo.title)
        return photo, True

    def delete(self, photo_id: str) -> bool:
        photo = self._storage.delete_photo(photo_id)
        if photo is None:
            return False
        for relative in (photo.original, photo.rendered, photo.thumbnail):
            (self._paths.photos / relative).unlink(missing_ok=True)
        logger.info("deleted photo %s", photo_id)
        return True

    # -- navigating --------------------------------------------------------

    def mark_shown(self, photo_id: str) -> Photo:
        self._storage.set_current_photo(photo_id)
        photo = self._storage.photo(photo_id)
        if photo is None:
            raise KeyError(photo_id)
        return photo

    def neighbour(self, step: int) -> Photo | None:
        """The next or previous photo, wrapping around the library."""
        photos = self.photos()
        if not photos:
            return None

        current = self.current()
        if current is None:
            return photos[0]
        index = next((i for i, photo in enumerate(photos) if photo.id == current.id), -1)
        return photos[(index + step) % len(photos)]

    # -- paths -------------------------------------------------------------

    def rendered_path(self, photo: Photo) -> Path:
        return self._paths.photos / photo.rendered

    def thumbnail_path(self, photo: Photo) -> Path:
        return self._paths.photos / photo.thumbnail

    def original_path(self, photo: Photo) -> Path:
        return self._paths.photos / photo.original
