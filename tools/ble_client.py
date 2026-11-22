#!/usr/bin/env python3
"""Talk to a frame over Bluetooth, the way the app will.

    python3 tools/ble_client.py --scan
    python3 tools/ble_client.py --info
    python3 tools/ble_client.py --pair 123456
    python3 tools/ble_client.py --command status --token <token>
    python3 tools/ble_client.py --benchmark --token <token>
    python3 tools/ble_client.py --upload photo.jpg --token <token>

Uses bleak (Linux backend: BlueZ over D-Bus). The framing is imported from the
backend package so the tool cannot drift from the protocol; the shared vectors
in api/ble-test-vectors.json keep the Kotlin app honest against the same bytes.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import sys
import time
from pathlib import Path

from bleak import BleakClient, BleakScanner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "src"))

from clei_frame.ble import framing

SERVICE_UUID = "c1e1f0a0-0001-4a00-8000-000000000000"
REQUEST_UUID = "c1e1f0a0-0002-4a00-8000-000000000000"
RESPONSE_UUID = "c1e1f0a0-0003-4a00-8000-000000000000"
INFO_UUID = "c1e1f0a0-0004-4a00-8000-000000000000"


class Link:
    """One connection: writes requests, collects notifications into messages."""

    def __init__(self, client: BleakClient, mtu: int = framing.DEFAULT_MTU) -> None:
        self._client = client
        self._mtu = mtu
        self._reassembler = framing.Reassembler()
        self._pending: asyncio.Queue[dict] = asyncio.Queue()

    async def start(self) -> None:
        await self._client.start_notify(RESPONSE_UUID, self._on_notify)

    async def stop(self) -> None:
        await self._client.stop_notify(RESPONSE_UUID)

    def _on_notify(self, _characteristic, data: bytearray) -> None:
        for message in self._reassembler.feed(bytes(data)):
            self._pending.put_nowait(message)

    async def request(self, message: dict) -> dict:
        """Send one message and wait for its answer.

        The timeout is inside ``asyncio.wait_for`` rather than a keyword
        argument, because ruff flags a bare ``timeout`` parameter on an async
        function and the rule is right: the deadline belongs to the wait.
        """
        frame = framing.encode(message)
        for piece in framing.split(frame, self._mtu):
            await self._client.write_gatt_char(REQUEST_UUID, piece, response=True)
        return await asyncio.wait_for(self._pending.get(), timeout=30.0)


async def find(address: str | None) -> str:
    if address:
        return address
    print("scanning for a frame...", flush=True)
    devices = await BleakScanner.discover(timeout=10, service_uuids=[SERVICE_UUID])
    if not devices:
        raise SystemExit("no frame found; is it awake and advertising?")
    device = devices[0]
    print(f"found {device.name} ({device.address})", flush=True)
    return device.address


async def connect(address: str | None) -> tuple[Link, BleakClient]:
    target = await find(address)
    client = BleakClient(target, timeout=20)
    await client.connect()
    if not client.is_connected:
        raise SystemExit(f"could not connect to {target}")
    mtu = 23
    try:
        mtu = max(23, client.mtu_size)
    except Exception:
        print("mtu not reported; assuming 23", flush=True)
    link = Link(client, mtu)
    await link.start()
    print(f"connected to {target}, mtu {mtu}", flush=True)
    return link, client


async def run(args) -> int:
    if args.scan:
        devices = await BleakScanner.discover(timeout=10, service_uuids=[SERVICE_UUID])
        for device in devices:
            print(f"{device.name}  {device.address}")
        return 0 if devices else 1

    link, client = await connect(args.address)
    try:
        if args.info:
            raw = await client.read_gatt_char(INFO_UUID)
            print(json.dumps(json.loads(raw), indent=2))
            return 0

        if args.pair:
            answer = await link.request(
                {"command": "pair", "args": {"code": args.pair, "client_name": "ble-client"}}
            )
            print(json.dumps(answer, indent=2))
            if answer.get("ok"):
                print(f"\ntoken: {answer['result']['token']}")
            return 0 if answer.get("ok") else 1

        if not args.token:
            print("this command needs --token", file=sys.stderr)
            return 2

        if args.command:
            answer = await link.request(
                {"token": args.token, "command": args.command, "args": json.loads(args.args)}
            )
            print(json.dumps(answer, indent=2))
            return 0 if answer.get("ok") else 1

        if args.benchmark:
            return await benchmark(link, args)

        if args.upload:
            return await upload(link, args)
    finally:
        await link.stop()
        await client.disconnect()

    print("nothing to do: give --info, --pair, --command, --benchmark or --upload", file=sys.stderr)
    return 2


async def benchmark(link: Link, args) -> int:
    """Measure the link the way the protocol doc promises."""
    rounds = args.rounds
    started = time.monotonic()
    for _ in range(rounds):
        answer = await link.request({"token": args.token, "command": "status", "args": {}})
        if not answer.get("ok"):
            print(json.dumps(answer), file=sys.stderr)
            return 1
    elapsed = time.monotonic() - started
    print(
        f"{rounds} round trips in {elapsed:.1f}s = {rounds / elapsed:.2f}/s "
        f"({elapsed / rounds * 1000:.0f} ms each)"
    )
    return 0


async def upload(link: Link, args) -> int:
    """Chunked upload, which is what a radio this slow actually needs."""
    data = await asyncio.to_thread(Path(args.upload).read_bytes)
    digest = hashlib.sha256(data).hexdigest()

    begin = await link.request(
        {
            "token": args.token,
            "command": "upload.begin",
            "args": {
                "size": len(data),
                "sha256": digest,
                "title": args.title or Path(args.upload).stem,
            },
        }
    )
    if not begin.get("ok"):
        print(json.dumps(begin), file=sys.stderr)
        return 1
    upload_id = begin["result"]["upload_id"]

    chunk = args.chunk
    started = time.monotonic()
    offset = 0
    while offset < len(data):
        piece = data[offset : offset + chunk]
        answer = await link.request(
            {
                "token": args.token,
                "command": "upload.chunk",
                "args": {
                    "upload_id": upload_id,
                    "offset": offset,
                    "data": base64.b64encode(piece).decode(),
                },
            }
        )
        if not answer.get("ok"):
            print(json.dumps(answer), file=sys.stderr)
            return 1
        offset = answer["result"]["received"]
        if offset % (chunk * 20) < chunk:
            print(f"  {offset}/{len(data)} bytes", flush=True)

    elapsed = time.monotonic() - started
    print(f"sent {len(data)} bytes in {elapsed:.1f}s = {len(data) / elapsed / 1024:.2f} KiB/s")

    commit = await link.request(
        {"token": args.token, "command": "upload.commit", "args": {"upload_id": upload_id}}
    )
    print(json.dumps(commit, indent=2))
    return 0 if commit.get("ok") else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--address", help="BLE address; omitted, scans for the service")
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--info", action="store_true")
    parser.add_argument("--pair", metavar="CODE")
    parser.add_argument("--token")
    parser.add_argument("--command")
    parser.add_argument("--args", default="{}")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--upload", metavar="FILE")
    parser.add_argument("--title")
    parser.add_argument("--chunk", type=int, default=180)
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
