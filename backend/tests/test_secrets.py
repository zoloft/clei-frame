"""Sealed secrets: the frame opens what the app seals."""

from __future__ import annotations

import base64

import pytest

from clei_frame.net.secrets import PUBLIC_KEY_BYTES, SecretBox, SecretError, seal


def test_the_frame_can_open_what_an_app_seals() -> None:
    frame = SecretBox()
    payload = seal(frame.public_key_bytes(), "hunter2")

    assert frame.open(payload) == "hunter2"


def test_the_payload_carries_no_plaintext() -> None:
    frame = SecretBox()
    payload = seal(frame.public_key_bytes(), "correct horse battery staple")

    decoded = base64.b64decode(payload)
    assert b"horse" not in decoded
    assert len(decoded) > PUBLIC_KEY_BYTES


def test_two_frames_cannot_open_each_others_secrets() -> None:
    frame_a = SecretBox()
    frame_b = SecretBox()
    payload = seal(frame_a.public_key_bytes(), "secret")

    with pytest.raises(SecretError):
        frame_b.open(payload)


def test_a_tampered_payload_is_rejected() -> None:
    frame = SecretBox()
    payload = bytearray(base64.b64decode(seal(frame.public_key_bytes(), "secret")))
    payload[-1] ^= 0xFF

    with pytest.raises(SecretError):
        frame.open(base64.b64encode(bytes(payload)).decode())


def test_garbage_is_rejected_with_a_clear_error() -> None:
    frame = SecretBox()
    for payload in ("not base64!", "", base64.b64encode(b"short").decode()):
        with pytest.raises(SecretError):
            frame.open(payload)


def test_the_same_plaintext_seals_differently_each_time() -> None:
    frame = SecretBox()
    first = seal(frame.public_key_bytes(), "same")
    second = seal(frame.public_key_bytes(), "same")

    assert first != second, "a fresh ephemeral key and nonce must be used every time"
    assert frame.open(first) == frame.open(second) == "same"


def test_the_public_key_is_published_as_base64() -> None:
    frame = SecretBox()
    decoded = base64.b64decode(frame.public_key_b64())
    assert len(decoded) == PUBLIC_KEY_BYTES
