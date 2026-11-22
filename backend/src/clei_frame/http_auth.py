"""Pairing and bearer tokens.

The design is in `brain/security.md`. Two rules drive the code here:

* the pairing **code** is compared in constant time and dies with its window;
* a **token** is returned once, kept only as a hash, and looked up per request
  so revocation takes effect immediately.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from dataclasses import dataclass, field

from clei_frame.storage import Client, Storage

logger = logging.getLogger(__name__)

CODE_DIGITS = 6
CODE_LIFETIME_SECONDS = 300.0
MAX_ATTEMPTS = 5
TOKEN_BYTES = 32


def new_token() -> str:
    """A URL-safe bearer token: 32 random bytes, base64url."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """What is stored. A database copy must not yield working tokens."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


@dataclass
class PairingWindow:
    """A short-lived window during which a code shown on the panel is valid."""

    code: str = field(default_factory=new_code)
    lifetime: float = CODE_LIFETIME_SECONDS
    max_attempts: int = MAX_ATTEMPTS
    opened_at: float = field(default_factory=time.monotonic)
    attempts: int = 0
    closed: bool = False

    @property
    def expires_at(self) -> float:
        return self.opened_at + self.lifetime

    def reopen(self, code: str | None = None) -> str:
        """Start a fresh window with a new code, for a button or the CLI."""
        self.code = code or new_code()
        self.opened_at = time.monotonic()
        self.attempts = 0
        self.closed = False
        return self.code

    def is_open(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return not self.closed and self.attempts < self.max_attempts and now < self.expires_at

    def verify(self, candidate: str, now: float | None = None) -> bool:
        """Check a code, consuming an attempt either way."""
        if not self.is_open(now):
            return False

        self.attempts += 1
        if hmac.compare_digest(candidate.strip(), self.code):
            self.closed = True
            return True

        if self.attempts >= self.max_attempts:
            self.closed = True
            logger.warning("pairing window closed after %d failed attempts", self.attempts)
        return False


class TokenStore:
    """Issues and checks the tokens that paired clients use."""

    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def issue(self, client_name: str) -> tuple[str, Client]:
        """Create a client and return its token, which is never shown again."""
        token = new_token()
        client = self._storage.add_client(
            name=client_name.strip()[:80] or "device", token_hash=hash_token(token)
        )
        logger.info("paired client %s (%s)", client.id, client.name)
        return token, client

    def lookup(self, token: str) -> Client | None:
        """The client owning ``token``, updating its last-seen time."""
        client = self._storage.client_by_token_hash(hash_token(token))
        if client is not None:
            self._storage.touch_client(client.id)
        return client

    def clients(self) -> list[Client]:
        return self._storage.clients()

    def revoke(self, client_id: str) -> bool:
        removed = self._storage.delete_client(client_id)
        if removed:
            logger.info("revoked client %s", client_id)
        return removed

    def any_paired(self) -> bool:
        return self._storage.client_count() > 0
