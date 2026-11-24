#!/usr/bin/env python3
"""Talk to a frame over Bluetooth, the way the app will.

    python3 tools/ble_client.py --scan
    python3 tools/ble_client.py --info
    python3 tools/ble_client.py --pair 123456
    python3 tools/ble_client.py --pair 123456 --wifi "My network" --wifi-country DE
    python3 tools/ble_client.py --command status
    python3 tools/ble_client.py --command logs
    python3 tools/ble_client.py --benchmark
    python3 tools/ble_client.py --upload photo.jpg

Pairing saves the token in ~/.config/clei-frame/tokens.json, by Bluetooth
address, and later commands use it; --token overrides it.

Uses bleak (Linux backend: BlueZ over D-Bus). The framing is imported from the
backend package so the tool cannot drift from the protocol; the shared vectors
in api/ble-test-vectors.json keep the Kotlin app honest against the same bytes.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import hashlib
import json
import os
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


TOKEN_FILE = Path(
    os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config", "clei-frame", "tokens.json"
)


def saved_tokens() -> dict[str, str]:
    """Tokens from earlier pairings, by Bluetooth address."""
    try:
        return json.loads(TOKEN_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_token(address: str, token: str) -> None:
    """Keep the token: it is shown once, and a frame with no network and no
    token can only be recovered with a card reader."""
    tokens = saved_tokens()
    tokens[address.upper()] = token
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.touch(mode=0o600)
    TOKEN_FILE.chmod(0o600)
    TOKEN_FILE.write_text(json.dumps(tokens, indent=2) + "\n")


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

    async def write(self, message: dict, *, response: bool = True) -> None:
        """Send one message without waiting for its answer."""
        frame = framing.encode(message)
        for piece in framing.split(frame, self._mtu):
            await self._client.write_gatt_char(REQUEST_UUID, piece, response=response)

    async def drain(self, count: int) -> dict:
        """Wait for ``count`` answers, returning the last one."""
        answer: dict = {}
        for _ in range(count):
            answer = await asyncio.wait_for(self._pending.get(), timeout=60.0)
        return answer

    async def request(self, message: dict, patience: float = 30.0) -> dict:
        """Send one message and wait ``patience`` seconds for its answer."""
        frame = framing.encode(message)
        for piece in framing.split(frame, self._mtu):
            await self._client.write_gatt_char(REQUEST_UUID, piece, response=True)
        return await asyncio.wait_for(self._pending.get(), timeout=patience)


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


async def connect(address: str | None, mtu_override: int = 0) -> tuple[Link, BleakClient]:
    target = await find(address)
    client = BleakClient(target, timeout=20)
    await client.connect()
    if not client.is_connected:
        raise SystemExit(f"could not connect to {target}")
    # bleak reports 23 as a default unless asked; the negotiated value is
    # larger on most controllers and worth a lot of throughput.
    mtu = 23
    try:
        await client._acquire_mtu()
        mtu = max(23, client.mtu_size)
    except Exception as error:
        print(f"mtu not negotiable here ({error}); assuming 23", flush=True)

    if mtu_override:
        # BlueZ accepts far more than it reports; --probe-writes finds the real
        # limit, and this flag is how a measurement becomes a setting.
        mtu = max(23, mtu_override)
    link = Link(client, mtu)
    await link.start()
    print(f"connected to {target}, mtu {mtu}", flush=True)
    return link, client


async def join_wifi(link: Link, client: BleakClient, args, paired_key: str | None) -> int:
    """Seal the passphrase to the frame's key and join, with no network yet."""
    try:
        from clei_frame.net.secrets import seal
    except ImportError as error:  # pragma: no cover - host environment
        print(f"sealing a password needs cryptography: {error}", file=sys.stderr)
        return 2

    key = paired_key
    if not key:
        raw = await client.read_gatt_char(INFO_UUID)
        key = json.loads(raw).get("key")
    if not key:
        print("the frame did not publish a sealing key", file=sys.stderr)
        return 1

    password = os.environ.get("CLEI_FRAME_WIFI_PASSWORD")
    if password is None:
        password = getpass.getpass(f"Wi-Fi password for {args.wifi}: ")
    print("joining; the frame answers once it has an address, or after 45 s", flush=True)

    answer = await link.request(
        {
            "token": args.token,
            "command": "wifi.join",
            "args": {
                "ssid": args.wifi,
                "password": seal(base64.b64decode(key), password),
                "country": args.wifi_country,
            },
        },
        # The frame waits up to 45 s for the network before it answers.
        patience=90.0,
    )
    print(json.dumps(answer, indent=2))
    if not answer.get("ok"):
        print("\nwhy: tools/ble_client.py --command logs", file=sys.stderr)
    return 0 if answer.get("ok") else 1


async def run(args) -> int:
    if args.scan:
        devices = await BleakScanner.discover(timeout=10, service_uuids=[SERVICE_UUID])
        for device in devices:
            print(f"{device.name}  {device.address}")
        return 0 if devices else 1

    link, client = await connect(args.address, args.mtu)
    try:
        if args.info:
            raw = await client.read_gatt_char(INFO_UUID)
            print(json.dumps(json.loads(raw), indent=2))
            return 0

        paired_key = None
        if args.pair:
            answer = await link.request(
                {"command": "pair", "args": {"code": args.pair, "client_name": "ble-client"}}
            )
            print(json.dumps(answer, indent=2))
            if not answer.get("ok"):
                return 1
            args.token = answer["result"]["token"]
            paired_key = answer["result"].get("key")
            save_token(client.address, args.token)
            print(f"\ntoken: {args.token}\nsaved in {TOKEN_FILE}")
            if not args.wifi:
                return 0

        if args.probe_writes:
            return await probe_writes(link, client)

        if not args.token:
            args.token = saved_tokens().get(client.address.upper())
            if args.token:
                print(f"using the token saved for {client.address}", flush=True)
        if not args.token:
            print("this command needs --token, or --pair once", file=sys.stderr)
            return 2

        if args.wifi:
            return await join_wifi(link, client, args, paired_key)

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


async def probe_writes(link: Link, client: BleakClient) -> int:
    """Find the largest write the link actually accepts.

    BlueZ reports 23 for the MTU on this path whether or not the controllers
    negotiated more, so the only trustworthy answer is to try it.
    """
    print(f"reported mtu: {client.mtu_size}")
    largest = 0
    for size in (20, 40, 60, 100, 140, 180, 220, 244, 300, 400):
        try:
            await client.write_gatt_char(REQUEST_UUID, bytes(size), response=True)
        except Exception as error:
            print(f"  {size:<4} rejected: {error}")
            break
        largest = size
        print(f"  {size:<4} accepted")
    print(f"largest accepted write: {largest} bytes (frame payload {largest} bytes)")
    return 0 if largest else 1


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
    pending = 0
    while offset < len(data):
        piece = data[offset : offset + chunk]
        message = {
            "token": args.token,
            "command": "upload.chunk",
            "args": {
                "upload_id": upload_id,
                "offset": offset,
                "data": base64.b64encode(piece).decode(),
            },
        }

        if args.window > 0:
            # Write without waiting: the ATT layer would otherwise ack every
            # 20-byte piece, which on this link is slower than the payload.
            await link.write(message, response=args.response)
            pending += 1
            if pending >= args.window:
                answer = await link.drain(pending)
                pending = 0
                if not answer.get("ok"):
                    print(json.dumps(answer), file=sys.stderr)
                    return 1
        else:
            answer = await link.request(message)
            if not answer.get("ok"):
                print(json.dumps(answer), file=sys.stderr)
                return 1

        offset += len(piece)
        if offset % (chunk * 20) < chunk:
            print(f"  {offset}/{len(data)} bytes", flush=True)

    if pending:
        answer = await link.drain(pending)
        if not answer.get("ok"):
            print(json.dumps(answer), file=sys.stderr)
            return 1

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
    parser.add_argument(
        "--wifi",
        metavar="SSID",
        help="pair (or use --token), seal the passphrase and join this network",
    )
    parser.add_argument("--wifi-country", default="", metavar="CC")
    parser.add_argument("--command")
    parser.add_argument("--args", default="{}")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument(
        "--probe-writes",
        action="store_true",
        help="find the largest ATT write the link accepts",
    )
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--upload", metavar="FILE")
    parser.add_argument("--title")
    parser.add_argument("--chunk", type=int, default=180)
    parser.add_argument(
        "--mtu",
        type=int,
        default=0,
        help="split frames at this size instead of the reported MTU (see --probe-writes)",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=0,
        help="chunks to pipeline before waiting; 0 waits after every chunk",
    )
    parser.add_argument(
        "--response",
        action="store_true",
        help="ask the ATT layer to acknowledge every write (slower, useful for debugging)",
    )
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
