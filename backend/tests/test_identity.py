"""Device identity."""

from __future__ import annotations

import uuid

import pytest

from clei_frame.identity import Identity, derive_uuid, valid_hostname


def test_uuid_is_stable_for_a_serial() -> None:
    first = derive_uuid("00000000abcdef01")
    second = derive_uuid("00000000abcdef01")
    assert first == second
    uuid.UUID(first)  # parses


def test_different_boards_get_different_uuids() -> None:
    assert derive_uuid("00000000abcdef01") != derive_uuid("00000000abcdef02")


def test_fallback_is_used_without_a_serial() -> None:
    existing = str(uuid.uuid4())
    assert derive_uuid(None, fallback=existing) == existing


def test_identity_short_id_and_hostname() -> None:
    identity = Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d")
    assert identity.short_id == "1a2b3c4d"
    assert identity.hostname == "eink-1a2b3c4d"


@pytest.mark.parametrize(
    "name",
    ["eink-1a2b3c4d", "a", "a-b-c", "x" * 63],
)
def test_valid_hostnames(name: str) -> None:
    assert valid_hostname(name)


@pytest.mark.parametrize(
    "name",
    ["", "Eink", "eink_1", "-leading", "trailing-", "x" * 64, "with space", "with.dot"],
)
def test_invalid_hostnames(name: str) -> None:
    assert not valid_hostname(name)
