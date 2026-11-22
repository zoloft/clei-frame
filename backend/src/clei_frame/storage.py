"""SQLite storage.

One file holds the photo library, the settings changed through the API and the
small amount of run-time state that has to survive a power cut. A frame that
is switched off by cutting its power cannot be trusted with a half-written
manifest, so every change is one transaction.

Schema changes are migrations: an ordered list of SQL scripts, each bumping
``PRAGMA user_version``. Adding a table means appending to ``MIGRATIONS`` and
never editing an earlier entry.
"""

from __future__ import annotations

import functools
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1: the library, the settings overrides and the run-time state.
    """
    CREATE TABLE photos (
        id          TEXT PRIMARY KEY,
        title       TEXT NOT NULL DEFAULT '',
        original    TEXT NOT NULL,
        rendered    TEXT NOT NULL,
        thumbnail   TEXT NOT NULL,
        width       INTEGER NOT NULL,
        height      INTEGER NOT NULL,
        bytes       INTEGER NOT NULL,
        checksum    TEXT NOT NULL,
        position    INTEGER NOT NULL,
        added_at    REAL NOT NULL
    );
    CREATE UNIQUE INDEX photos_checksum ON photos (checksum);
    CREATE INDEX photos_position ON photos (position);

    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE state (
        key   TEXT PRIMARY KEY,
        value TEXT
    );
    """,
    # 2: clients that have paired, with hashed tokens.
    """
    CREATE TABLE clients (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        token_hash   TEXT NOT NULL UNIQUE,
        created_at   REAL NOT NULL,
        last_seen_at REAL
    );
    """,
]


@dataclass(frozen=True)
class Client:
    id: str
    name: str
    created_at: float
    last_seen_at: float | None


@dataclass(frozen=True)
class Photo:
    id: str
    title: str
    original: str
    rendered: str
    thumbnail: str
    width: int
    height: int
    bytes: int
    checksum: str
    position: int
    added_at: float


def locked(method):
    """Serialise access to the connection.

    The connection is opened with ``check_same_thread=False`` so that photo
    rendering can happen in a worker thread while the event loop keeps serving
    requests. Both then share one connection, and SQLite needs the calls to be
    serialised. Re-entrant, because the methods call each other.
    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class Storage:
    """A thin, explicit wrapper around one SQLite database."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        # Power can vanish at any moment; this trades a little speed for a
        # database that is never corrupt.
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA synchronous = FULL")
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    # -- lifecycle ---------------------------------------------------------

    @locked
    def close(self) -> None:
        self._connection.close()

    @property
    @locked
    def schema_version(self) -> int:
        return int(self._connection.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        current = self.schema_version
        for target, script in enumerate(MIGRATIONS, start=1):
            if target <= current:
                continue
            # executescript() commits any transaction the connection already
            # has open, so the transaction is written into the script itself.
            self._connection.executescript(
                f"BEGIN;\n{script}\nPRAGMA user_version = {target};\nCOMMIT;"
            )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield self._connection
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        else:
            self._connection.execute("COMMIT")

    # -- photos ------------------------------------------------------------

    @locked
    def add_photo(
        self,
        *,
        title: str,
        original: str,
        rendered: str,
        thumbnail: str,
        width: int,
        height: int,
        size: int,
        checksum: str,
    ) -> Photo:
        """Insert a photo at the end of the library.

        A photo with the same checksum is returned as it is: uploading the same
        file twice is a normal accident, not an error.
        """
        existing = self.photo_by_checksum(checksum)
        if existing is not None:
            return existing

        position = int(
            self._connection.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 FROM photos"
            ).fetchone()[0]
        )
        photo = Photo(
            id=str(uuid.uuid4()),
            title=title,
            original=original,
            rendered=rendered,
            thumbnail=thumbnail,
            width=width,
            height=height,
            bytes=size,
            checksum=checksum,
            position=position,
            added_at=time.time(),
        )
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO photos
                    (id, title, original, rendered, thumbnail, width, height,
                     bytes, checksum, position, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    photo.id,
                    photo.title,
                    photo.original,
                    photo.rendered,
                    photo.thumbnail,
                    photo.width,
                    photo.height,
                    photo.bytes,
                    photo.checksum,
                    photo.position,
                    photo.added_at,
                ),
            )
        return photo

    @locked
    def photos(self) -> list[Photo]:
        rows = self._connection.execute("SELECT * FROM photos ORDER BY position").fetchall()
        return [Photo(**dict(row)) for row in rows]

    @locked
    def photo(self, photo_id: str) -> Photo | None:
        row = self._connection.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        return Photo(**dict(row)) if row else None

    @locked
    def photo_by_checksum(self, checksum: str) -> Photo | None:
        row = self._connection.execute(
            "SELECT * FROM photos WHERE checksum = ?", (checksum,)
        ).fetchone()
        return Photo(**dict(row)) if row else None

    @locked
    def update_photo_title(self, photo_id: str, title: str) -> Photo | None:
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE photos SET title = ? WHERE id = ?", (title[:120], photo_id)
            )
        return self.photo(photo_id) if cursor.rowcount else None

    def delete_photo(self, photo_id: str) -> Photo | None:
        photo = self.photo(photo_id)
        if photo is None:
            return None
        with self.transaction() as connection:
            connection.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
            connection.execute(
                "UPDATE photos SET position = position - 1 WHERE position > ?", (photo.position,)
            )
            if self.current_photo_id() == photo_id:
                remaining = self.photos()
                self._set_state(connection, "current_photo", remaining[0].id if remaining else None)
        return photo

    @locked
    def reorder(self, photo_ids: list[str]) -> None:
        """Set the library order to exactly ``photo_ids``."""
        known = {photo.id for photo in self.photos()}
        if set(photo_ids) != known:
            raise ValueError("the new order must list every photo exactly once")
        with self.transaction() as connection:
            for position, photo_id in enumerate(photo_ids):
                connection.execute(
                    "UPDATE photos SET position = ? WHERE id = ?", (position, photo_id)
                )

    @locked
    def count_photo_bytes(self) -> int:
        return int(
            self._connection.execute("SELECT COALESCE(SUM(bytes), 0) FROM photos").fetchone()[0]
        )

    # -- run-time state ----------------------------------------------------

    @locked
    def state_get(self, key: str) -> str | None:
        return self._get_state(key)

    @locked
    def state_set(self, key: str, value: str | None) -> None:
        with self.transaction() as connection:
            self._set_state(connection, key, value)

    @locked
    def current_photo_id(self) -> str | None:
        return self._get_state("current_photo")

    @locked
    def set_current_photo(self, photo_id: str | None) -> None:
        with self.transaction() as connection:
            self._set_state(connection, "current_photo", photo_id)

    def _get_state(self, key: str) -> str | None:
        row = self._connection.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_state(self, connection: sqlite3.Connection, key: str, value: str | None) -> None:
        connection.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    # -- paired clients ----------------------------------------------------

    def add_client(self, *, name: str, token_hash: str) -> Client:
        client = Client(id=str(uuid.uuid4()), name=name, created_at=time.time(), last_seen_at=None)
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO clients (id, name, token_hash, created_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, NULL)",
                (client.id, client.name, token_hash, client.created_at),
            )
        return client

    def clients(self) -> list[Client]:
        rows = self._connection.execute(
            "SELECT id, name, created_at, last_seen_at FROM clients ORDER BY created_at"
        ).fetchall()
        return [Client(**dict(row)) for row in rows]

    def client_by_token_hash(self, token_hash: str) -> Client | None:
        row = self._connection.execute(
            "SELECT id, name, created_at, last_seen_at FROM clients WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        return Client(**dict(row)) if row else None

    def touch_client(self, client_id: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE clients SET last_seen_at = ? WHERE id = ?", (time.time(), client_id)
            )

    def delete_client(self, client_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute("DELETE FROM clients WHERE id = ?", (client_id,))
        return cursor.rowcount > 0

    def client_count(self) -> int:
        return int(self._connection.execute("SELECT COUNT(*) FROM clients").fetchone()[0])

    # -- settings overrides ------------------------------------------------

    @locked
    def settings_overrides(self) -> dict[str, object]:
        rows = self._connection.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    @locked
    def set_settings_overrides(self, values: dict[str, object]) -> None:
        with self.transaction() as connection:
            for key, value in values.items():
                connection.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (key, json.dumps(value)),
                )
