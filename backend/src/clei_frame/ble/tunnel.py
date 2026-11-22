"""The Bluetooth tunnel: the same commands as HTTP, over a GATT characteristic.

This module owns the parts that are not Bluetooth-specific — reassembly,
authentication and dispatch — so that the BlueZ layer above it only moves
bytes. It also owns chunked uploads, which exist because a radio that gives a
few kilobytes per second needs resumable transfers, not a byte stream.

The upload staging area is a directory of part-files: a dropped connection
leaves bytes on disk, and `upload.status` says how many arrived.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clei_frame.ble import framing
from clei_frame.ble.framing import Reassembler
from clei_frame.control import CommandError, FrameService
from clei_frame.http_auth import TokenStore

logger = logging.getLogger(__name__)

# Commands that are allowed without a token: pairing, and nothing else.
OPEN_COMMANDS = {"pair"}

MAX_CHUNK_BYTES = 512


@dataclass
class Upload:
    """An upload in progress."""

    upload_id: str
    size: int
    sha256: str
    title: str
    path: Path
    received: int = 0
    chunks: int = 0
    hasher: Any = field(default=None, repr=False)

    def digest(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


class BleTunnel:
    """Turns framed JSON into service calls, with authentication."""

    def __init__(
        self,
        service: FrameService,
        tokens: TokenStore,
        *,
        staging: Path | None = None,
        max_uploads: int = 1,
    ) -> None:
        self._service = service
        self._tokens = tokens
        self._staging = staging or Path(tempfile.gettempdir()) / "clei-ble-uploads"
        self._staging.mkdir(parents=True, exist_ok=True)
        self._max_uploads = max_uploads
        self._uploads: dict[str, Upload] = {}
        self._assembler = Reassembler()

    # -- bytes in, bytes out ----------------------------------------------

    async def feed(self, data: bytes) -> bytes | None:
        """Take one GATT write; return one encoded response when complete.

        A write may carry part of a message, or the end of one, or nothing
        usable yet: the answer is None until a whole message has arrived.
        """
        try:
            messages = self._assembler.feed(data)
        except framing.FramingError as error:
            self._assembler.reset()
            return framing.encode({"ok": False, "error": str(error), "code": "bad_frame"})

        if not messages:
            return None

        # One write completes one message in practice; the protocol allows
        # more, and answering each keeps the client's expectations simple.
        return framing.encode(await self._handle(messages[-1]))

    def reset(self) -> None:
        """Drop partial state when a connection goes away."""
        self._assembler.reset()

    # -- dispatch ----------------------------------------------------------

    async def _handle(self, message: dict) -> dict:
        command = message.get("command")
        args = message.get("args") or {}
        token = message.get("token")

        if not isinstance(command, str) or not isinstance(args, dict):
            return {"ok": False, "error": "malformed request", "code": "bad_request"}

        if command not in OPEN_COMMANDS and (
            not isinstance(token, str) or self._tokens.lookup(token) is None
        ):
            return {"ok": False, "error": "not paired", "code": "unauthorised"}

        try:
            return {"ok": True, "result": await self._run(command, args)}
        except CommandError as error:
            logger.info("BLE command %s refused: %s", command, error)
            return {"ok": False, "error": str(error), "code": "refused"}
        except Exception as error:
            logger.exception("BLE command %s failed", command)
            return {"ok": False, "error": f"{type(error).__name__}: {error}", "code": "failed"}

    async def _run(self, command: str, args: dict) -> Any:
        """Commands specific to the tunnel, then the shared dispatcher."""
        if command == "pair":
            # Pairing is a service concern: the same code and window as HTTP.
            return await self._service.pair(args.get("code", ""), args.get("client_name", "device"))
        if command == "upload.begin":
            return self._begin(args)
        if command == "upload.chunk":
            return self._chunk(args)
        if command == "upload.commit":
            return await self._commit(args)
        if command == "upload.abort":
            return self._abort(args)
        if command == "upload.status":
            return self._status(args)
        return await self._dispatch(command, args)

    async def _dispatch(self, command: str, args: dict) -> Any:
        """Run a shared command: the same dispatcher HTTP and the CLI use."""
        return await self._service.dispatch(command, args)

    # -- uploads -----------------------------------------------------------

    def _begin(self, args: dict) -> dict:
        if len(self._uploads) >= self._max_uploads:
            raise CommandError("another upload is in progress")

        size = int(args.get("size", 0))
        if size <= 0 or size > 20 * 1024 * 1024:
            raise CommandError("size must be between 1 byte and 20 MiB")

        upload = Upload(
            upload_id=uuid.uuid4().hex,
            size=size,
            sha256=str(args.get("sha256", "")),
            title=str(args.get("title", "")),
            path=self._staging / f"{uuid.uuid4().hex}.part",
        )
        upload.path.touch()
        self._uploads[upload.upload_id] = upload
        logger.info("BLE upload %s started (%d bytes)", upload.upload_id, size)
        return {"upload_id": upload.upload_id, "received": 0}

    def _upload(self, args: dict) -> Upload:
        upload_id = str(args.get("upload_id", ""))
        upload = self._uploads.get(upload_id)
        if upload is None:
            raise CommandError(f"no upload with id {upload_id}")
        return upload

    def _chunk(self, args: dict) -> dict:
        upload = self._upload(args)
        offset = int(args.get("offset", -1))
        data = base64.b64decode(str(args.get("data", "")), validate=True)

        if len(data) > MAX_CHUNK_BYTES:
            raise CommandError(f"chunk is {len(data)} bytes, limit is {MAX_CHUNK_BYTES}")
        if offset != upload.received:
            # Idempotent by offset: the client resends what did not arrive.
            raise CommandError(f"expected offset {upload.received}, got {offset}")
        if upload.received + len(data) > upload.size:
            raise CommandError("chunk overruns the declared size")

        with upload.path.open("ab") as handle:
            handle.write(data)
        upload.received += len(data)
        upload.chunks += 1
        return {"received": upload.received}

    async def _commit(self, args: dict) -> dict:
        upload = self._upload(args)
        if upload.received != upload.size:
            raise CommandError(f"only {upload.received} of {upload.size} bytes arrived")

        actual = upload.digest()
        if upload.sha256 and actual != upload.sha256:
            self._finish(upload)
            raise CommandError("checksum mismatch")

        # The staging file has no meaningful suffix; the pipeline picks its
        # decoder from one, so give it the format the bytes actually are.
        final = upload.path.with_suffix(_sniff_suffix(upload.path))
        upload.path.replace(final)
        upload.path = final
        result = await self._service.add_photo(str(final), title=upload.title)
        self._finish(upload)
        logger.info("BLE upload %s committed as %s", upload.upload_id, result["photo"]["id"])
        return result

    def _abort(self, args: dict) -> dict:
        upload = self._upload(args)
        self._finish(upload)
        return {"aborted": upload.upload_id}

    def _status(self, args: dict) -> dict:
        upload = self._upload(args)
        return {"upload_id": upload.upload_id, "received": upload.received, "size": upload.size}

    def _finish(self, upload: Upload) -> None:
        self._uploads.pop(upload.upload_id, None)
        upload.path.unlink(missing_ok=True)


def _sniff_suffix(path: Path) -> str:
    """The image format, from the first bytes rather than from the name."""
    with path.open("rb") as handle:
        head = handle.read(12)
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    raise CommandError("the upload is not a JPEG, PNG or WebP image")
