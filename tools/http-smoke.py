#!/usr/bin/env python3
"""Hit a running frame's HTTP API and report what a client would see.

Used by tools/smoke-sim.sh against the simulator, and runnable against a real
frame: `python3 tools/http-smoke.py http://192.168.1.71:8080`.

Two things are checked, and they are the two that matter: the frame answers at
all, and it refuses to hand out private state without a token.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def open_url(url: str, timeout: float = 2):
    """Only http(s) is allowed; this tool is pointed at a frame or localhost."""
    scheme = urllib.parse.urlparse(url).scheme
    if scheme not in ("http", "https"):
        raise SystemExit(f"refusing to open a {scheme or 'relative'} URL")
    return urllib.request.urlopen(url, timeout=timeout)  # noqa: S310


def wait_for(base: str, path: str, attempts: int = 40) -> Any:
    """Poll until the API answers, because a simulator boots in a second or two."""
    for _ in range(attempts):
        try:
            with open_url(base + path) as response:
                return json.load(response)
        except Exception:
            time.sleep(0.5)
    raise SystemExit(f"the API never answered at {base}{path}")


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"

    info = wait_for(base, "/v1/info")
    print(
        f"info        {info['hostname']}  paired={info['paired']}"
        f"  pairing_open={info['pairing_open']}"
    )

    try:
        open_url(base + "/v1/status")
    except urllib.error.HTTPError as error:
        content_type = error.headers.get("content-type", "")
        body = error.read()[:90].decode(errors="replace")
        print(f"protected   {error.code} {content_type}")
        print(f"problem     {body}")
    else:
        print("protected   UNEXPECTED 200 - the status route is open")

    return 0


if __name__ == "__main__":
    sys.exit(main())
