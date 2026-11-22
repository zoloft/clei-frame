"""Encrypting secrets for the frame.

The Wi-Fi passphrase is the one secret the app sends *to* the frame. The
transport is plain HTTP on the LAN (decision on O6), so the passphrase is
encrypted end to end instead:

1. the frame publishes an X25519 public key when a pairing window opens, and
   repeats it in the pairing response;
2. the app makes an ephemeral X25519 key pair, derives a key with
   HKDF-SHA256 from the shared secret, and seals the passphrase with
   ChaCha20-Poly1305;
3. the frame does the same in reverse.

The wire format is base64 of:

    ephemeral public key (32 bytes) | nonce (12) | ciphertext + tag

which is short enough for a Bluetooth characteristic and easy to reproduce in
Kotlin on the app side.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_BYTES = 12
PUBLIC_KEY_BYTES = 32
INFO = b"clei-frame-secret-v1"


class SecretError(ValueError):
    """The payload could not be opened."""


def _derive(shared: bytes, public_key: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=public_key,
        info=INFO,
    ).derive(shared)


@dataclass
class SecretBox:
    """The frame's side: publish a public key, open sealed payloads."""

    private_key: X25519PrivateKey = field(default_factory=X25519PrivateKey.generate)

    def public_key_bytes(self) -> bytes:
        return self.private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def public_key_b64(self) -> str:
        return base64.b64encode(self.public_key_bytes()).decode()

    def open(self, payload_b64: str) -> str:
        """Decrypt a sealed payload produced by the app."""
        try:
            payload = base64.b64decode(payload_b64, validate=True)
        except Exception as error:
            raise SecretError("payload is not base64") from error

        if len(payload) <= PUBLIC_KEY_BYTES + NONCE_BYTES:
            raise SecretError("payload is too short")

        ephemeral = payload[:PUBLIC_KEY_BYTES]
        nonce = payload[PUBLIC_KEY_BYTES : PUBLIC_KEY_BYTES + NONCE_BYTES]
        ciphertext = payload[PUBLIC_KEY_BYTES + NONCE_BYTES :]

        try:
            shared = self.private_key.exchange(X25519PublicKey.from_public_bytes(ephemeral))
            key = _derive(shared, self.public_key_bytes())
            return ChaCha20Poly1305(key).decrypt(nonce, ciphertext, None).decode()
        except Exception as error:
            raise SecretError("payload could not be decrypted") from error


def seal(recipient_public_key: bytes, plaintext: str) -> str:
    """The app's side, kept here so tests and tools can produce valid payloads."""
    ephemeral_private = X25519PrivateKey.generate()
    ephemeral_public = ephemeral_private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    shared = ephemeral_private.exchange(X25519PublicKey.from_public_bytes(recipient_public_key))
    key = _derive(shared, recipient_public_key)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = ChaCha20Poly1305(key).encrypt(nonce, plaintext.encode(), None)
    return base64.b64encode(ephemeral_public + nonce + ciphertext).decode()
