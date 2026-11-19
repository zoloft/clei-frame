"""The control socket: the CLI's only way in, and the basis for HTTP and BLE."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio
from PIL import Image

from clei_frame.config import Settings
from clei_frame.control import CommandError, FrameService, request, serve
from clei_frame.domain.jobs import Worker
from clei_frame.domain.library import Library, LibrarySettings
from clei_frame.hw.display import SimulatorDisplay
from clei_frame.identity import Identity
from clei_frame.paths import Paths
from clei_frame.storage import Storage


@pytest_asyncio.fixture
async def service(tmp_path: Path):
    paths = Paths(root=tmp_path)
    paths.create_directories()
    storage = Storage(paths.database)
    display = SimulatorDisplay(tmp_path / "frames")
    worker = Worker()
    await worker.start()

    frame_service = FrameService(
        paths=paths,
        storage=storage,
        library=Library(storage, paths, LibrarySettings(size=display.size, tone=0.5, fit="cover")),
        display=display,
        worker=worker,
        settings=Settings(),
        identity=Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"),
    )
    frame_service.test_image = photo_file(tmp_path / "photo.jpg")  # type: ignore[attr-defined]

    server = await serve(paths.control_socket, frame_service)
    try:
        yield frame_service
    finally:
        server.close()
        await server.wait_closed()
        await worker.stop()
        storage.close()


def photo_file(path: Path) -> Path:
    Image.new("RGB", (800, 600), (20, 140, 90)).save(path)
    return path


@pytest.mark.asyncio
async def test_status_describes_the_frame(service: FrameService) -> None:
    result = await request(service.paths.control_socket, "status")

    assert result["identity"]["hostname"] == "eink-1a2b3c4d"
    assert result["display"]["size"] == [1600, 1200]
    assert result["display"]["speed"] == "normal"
    assert result["photos"]["count"] == 0


@pytest.mark.asyncio
async def test_adding_the_first_photo_shows_it(service: FrameService) -> None:
    source = service.test_image  # type: ignore[attr-defined]
    result = await request(service.paths.control_socket, "photos.add", path=str(source))

    assert result["created"] is True
    photo = result["photo"]
    assert photo["width"] == 1600

    listing = await request(service.paths.control_socket, "photos.list")
    assert [entry["id"] for entry in listing["photos"]] == [photo["id"]]

    status = await request(service.paths.control_socket, "status")
    assert status["photos"]["current"]["id"] == photo["id"]
    assert status["photos"]["count"] == 1

    # The panel was actually driven, and the files are where the database says.
    assert service.display.last_frame is not None
    stored = service.library.photo(photo["id"])
    assert stored is not None
    assert service.library.rendered_path(stored).exists()
    assert service.library.thumbnail_path(stored).exists()


@pytest.mark.asyncio
async def test_adding_the_same_photo_twice_is_not_an_error(service: FrameService) -> None:
    source = service.test_image  # type: ignore[attr-defined]
    first = await request(service.paths.control_socket, "photos.add", path=str(source))
    second = await request(service.paths.control_socket, "photos.add", path=str(source))

    assert second["created"] is False
    assert first["photo"]["id"] == second["photo"]["id"]
    assert (await request(service.paths.control_socket, "status"))["photos"]["count"] == 1


@pytest.mark.asyncio
async def test_next_and_previous_wrap(service: FrameService, tmp_path: Path) -> None:
    first = await request(
        service.paths.control_socket, "photos.add", path=str(photo_file(tmp_path / "a.jpg"))
    )
    second = await request(
        service.paths.control_socket, "photos.add", path=str(photo_file(tmp_path / "b.png"))
    )

    shown = await request(service.paths.control_socket, "display.next")
    assert shown["shown"]["id"] == second["photo"]["id"]

    shown = await request(service.paths.control_socket, "display.next")
    assert shown["shown"]["id"] == first["photo"]["id"], "next must wrap around"

    shown = await request(service.paths.control_socket, "display.previous")
    assert shown["shown"]["id"] == second["photo"]["id"]


@pytest.mark.asyncio
async def test_delete_removes_the_row_and_the_files(service: FrameService) -> None:
    source = service.test_image  # type: ignore[attr-defined]
    added = await request(service.paths.control_socket, "photos.add", path=str(source))
    photo = service.library.photo(added["photo"]["id"])
    assert photo is not None
    rendered = service.library.rendered_path(photo)

    await request(service.paths.control_socket, "photos.delete", id=photo.id)

    assert not rendered.exists()
    assert (await request(service.paths.control_socket, "status"))["photos"]["count"] == 0


@pytest.mark.asyncio
async def test_unknown_command_is_refused(service: FrameService) -> None:
    with pytest.raises(CommandError, match="unknown command"):
        await request(service.paths.control_socket, "no.such.thing")


@pytest.mark.asyncio
async def test_missing_argument_is_refused(service: FrameService) -> None:
    with pytest.raises(CommandError, match="missing argument"):
        await request(service.paths.control_socket, "display.show")


@pytest.mark.asyncio
async def test_malformed_request_gets_an_error_not_a_crash(service: FrameService) -> None:
    import asyncio

    reader, writer = await asyncio.open_unix_connection(str(service.paths.control_socket))
    writer.write(b"this is not json\n")
    await writer.drain()
    line = await reader.readline()
    writer.close()
    await writer.wait_closed()

    assert json.loads(line) == {"ok": False, "error": "malformed request"}


@pytest.mark.asyncio
async def test_screens_can_be_drawn(service: FrameService) -> None:
    result = await request(service.paths.control_socket, "screen", kind="ready", detail="Ready")
    assert result == {"screen": "ready"}
    assert service.display.last_frame is not None
