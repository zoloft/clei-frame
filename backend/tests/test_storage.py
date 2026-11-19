"""Photo library, settings overrides and state in SQLite."""

from __future__ import annotations

from pathlib import Path

import pytest

from clei_frame.storage import MIGRATIONS, Storage


@pytest.fixture
def storage(tmp_path: Path):
    database = Storage(tmp_path / "clei-frame.db")
    yield database
    database.close()


def add(storage: Storage, checksum: str, title: str = "") -> object:
    return storage.add_photo(
        title=title,
        original=f"original/{checksum}.jpg",
        rendered=f"rendered/{checksum}.png",
        thumbnail=f"thumb/{checksum}.png",
        width=1600,
        height=1200,
        size=1234,
        checksum=checksum,
    )


def test_schema_is_created(storage: Storage) -> None:
    assert storage.schema_version == len(MIGRATIONS)


def test_reopening_does_not_reapply_migrations(tmp_path: Path) -> None:
    path = tmp_path / "clei-frame.db"
    first = Storage(path)
    add(first, "aaa")
    first.close()

    second = Storage(path)
    try:
        assert second.schema_version == len(MIGRATIONS)
        assert [photo.checksum for photo in second.photos()] == ["aaa"]
    finally:
        second.close()


def test_photos_keep_insertion_order(storage: Storage) -> None:
    for checksum in ("a", "b", "c"):
        add(storage, checksum)
    assert [photo.checksum for photo in storage.photos()] == ["a", "b", "c"]
    assert [photo.position for photo in storage.photos()] == [0, 1, 2]


def test_the_same_file_twice_is_not_stored_twice(storage: Storage) -> None:
    first = add(storage, "same")
    second = add(storage, "same")
    assert first.id == second.id
    assert len(storage.photos()) == 1


def test_delete_renumbers(storage: Storage) -> None:
    add(storage, "a")
    middle = add(storage, "b")
    add(storage, "c")

    storage.delete_photo(middle.id)

    photos = storage.photos()
    assert [photo.checksum for photo in photos] == ["a", "c"]
    assert [photo.position for photo in photos] == [0, 1]


def test_deleting_the_current_photo_selects_another(storage: Storage) -> None:
    first = add(storage, "a")
    second = add(storage, "b")
    storage.set_current_photo(second.id)

    storage.delete_photo(second.id)

    assert storage.current_photo_id() == first.id


def test_deleting_the_last_photo_clears_the_current_one(storage: Storage) -> None:
    only = add(storage, "a")
    storage.set_current_photo(only.id)
    storage.delete_photo(only.id)
    assert storage.current_photo_id() is None


def test_reorder_requires_the_whole_library(storage: Storage) -> None:
    first = add(storage, "a")
    second = add(storage, "b")

    storage.reorder([second.id, first.id])
    assert [photo.checksum for photo in storage.photos()] == ["b", "a"]

    with pytest.raises(ValueError):
        storage.reorder([second.id])


def test_settings_overrides_round_trip(storage: Storage) -> None:
    storage.set_settings_overrides({"display.speed": "medium", "power.idle_seconds": 60})
    storage.set_settings_overrides({"display.speed": "normal"})
    assert storage.settings_overrides() == {
        "display.speed": "normal",
        "power.idle_seconds": 60,
    }


def test_byte_total(storage: Storage) -> None:
    add(storage, "a")
    add(storage, "b")
    assert storage.count_photo_bytes() == 2468
