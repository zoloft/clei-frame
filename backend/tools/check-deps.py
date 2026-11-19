#!/usr/bin/env python3
"""Check that debian/control lists exactly the runtime dependencies.

Two lists describe what the package needs: `apt-dependencies.txt`, which the
development container installs, and the `Depends:` field in `debian/control`,
which dpkg enforces. They must not drift.

Run by `make lint`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def apt_packages() -> set[str]:
    packages = set()
    for line in (BACKEND / "apt-dependencies.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            packages.add(line)
    return packages


def control_depends() -> set[str]:
    control = (BACKEND / "debian" / "control").read_text()
    # Only the binary stanza has a Depends field.
    match = re.search(r"^Package: clei-frame$.*?^Depends:(.*?)(?=^\S)", control, re.M | re.S)
    if not match:
        raise SystemExit("could not find the Depends field for clei-frame in debian/control")

    packages = set()
    for entry in match.group(1).replace("\n", " ").split(","):
        entry = entry.strip()
        if not entry:
            continue
        name = re.split(r"[\s(]", entry, maxsplit=1)[0]
        if name.startswith("${"):
            continue
        packages.add(name)
    return packages


def main() -> int:
    wanted = apt_packages()
    declared = control_depends()

    missing = sorted(wanted - declared)
    extra = sorted(declared - wanted)

    if not missing and not extra:
        print(f"debian/control matches apt-dependencies.txt ({len(wanted)} packages)")
        return 0

    for name in missing:
        print(f"missing from debian/control Depends: {name}", file=sys.stderr)
    for name in extra:
        print(f"in debian/control but not in apt-dependencies.txt: {name}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
