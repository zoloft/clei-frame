#!/usr/bin/env python3
"""Browse for Clei Frames on the local network.

What the companion app does first, in a form that can be run from a shell:

    python3 tools/mdns-smoke.py            # browse for 5 seconds
    python3 tools/mdns-smoke.py --seconds 15

Prints one line per frame: instance name, address, port, and the TXT records
(id, name, version, paired) that the app uses before connecting.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

SERVICE_TYPE = "_clei-frame._tcp.local."


def describe(name: str, info) -> str:
    properties = {
        key.decode(): value.decode() if isinstance(value, bytes) else value
        for key, value in (info.properties or {}).items()
    }
    addresses = ", ".join(".".join(str(byte) for byte in address) for address in info.addresses)
    return (
        f"{name}  {addresses}:{info.port}"
        f"  id={properties.get('id', '?')}"
        f"  name={properties.get('name', '?')}"
        f"  version={properties.get('version', '?')}"
        f"  paired={properties.get('paired', '?')}"
    )


async def browse(seconds: float) -> int:
    zeroconf = AsyncZeroconf()
    found: list[str] = []
    pending: list[asyncio.Task] = []

    async def resolve(zc, service_type: str, name: str) -> None:
        """Resolution is a separate async call; the browser only reports a name."""
        info = AsyncServiceInfo(service_type, name)
        if await info.async_request(zc, 3000) and info.addresses:
            line = describe(name, info)
            found.append(line)
            print(line, flush=True)

    def on_change(*, zeroconf, service_type, name, state_change) -> None:
        # zeroconf calls handlers with keyword arguments only, from the loop.
        if state_change is ServiceStateChange.Added:
            pending.append(asyncio.create_task(resolve(zeroconf, service_type, name)))

    browser = AsyncServiceBrowser(zeroconf.zeroconf, SERVICE_TYPE, handlers=[on_change])
    try:
        await asyncio.sleep(seconds)
    finally:
        await browser.async_cancel()
        await zeroconf.async_close()

    if not found:
        print(f"no {SERVICE_TYPE} services found in {seconds:.0f}s", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seconds", type=float, default=5.0)
    args = parser.parse_args()
    return asyncio.run(browse(args.seconds))


if __name__ == "__main__":
    sys.exit(main())
