#!/usr/bin/env python3
"""Panel bring-up experiment for the Inky Impression 13.3".

Renders a test pattern, sends it to the panel and records what the BUSY line
does, with timestamps. Used by plan tasks M1-03 to M1-06 to find a
configuration in which the panel refreshes reliably.

Run it on the Raspberry Pi, from the lab virtual environment:

    python panel_test.py --pattern bars
    python panel_test.py --pattern solid --colour black --repeat 5
    python panel_test.py --pattern photo --photo sample.jpg --speed fast
    python panel_test.py --pattern bars --busy-pin 19 --spi-hz 2000000

Every run writes the exact image that was sent to ``out/`` as a PNG, so the
result can be compared against the panel without guessing.

Nothing here is used by the backend; it is an experiment that must be
repeatable.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from gpiod.line import Value
from inky.inky_el133uf1 import Inky
from PIL import Image, ImageDraw, ImageFont

# Inky Impression 13.3" pins, in BCM numbering. The Witty Pi drives GPIO17
# (SYS_UP), which is also the panel's BUSY line: --busy-pin exists to test a
# reroute.
CS0_PIN = 26
CS1_PIN = 16
DC_PIN = 22
RESET_PIN = 27
LED_PIN = 13
DEFAULT_BUSY_PIN = 17

WIDTH, HEIGHT = 1600, 1200

COLOURS = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "yellow": (255, 255, 0),
    "red": (255, 0, 0),
    "blue": (0, 0, 255),
    "green": (0, 255, 0),
}

SPEEDS = {"normal": Inky.NORMAL, "medium": Inky.MEDIUM, "fast": Inky.FAST}


@dataclass
class BusyTrace:
    """Records transitions of the BUSY line while the panel works."""

    interval: float = 0.005
    samples: int = 0
    transitions: list[tuple[float, str]] = field(default_factory=list)

    def start(self, request, offset: int) -> threading.Thread:
        thread = threading.Thread(target=self._run, args=(request, offset), daemon=True)
        thread.start()
        return thread

    def _run(self, request, offset: int) -> None:
        t0 = time.monotonic()
        last = None
        while True:
            value = request.get_value(offset)
            state = "active" if value == Value.ACTIVE else "inactive"
            self.samples += 1
            if state != last:
                self.transitions.append((time.monotonic() - t0, state))
                last = state
            time.sleep(self.interval)


def render_bars() -> Image.Image:
    """Six vertical colour bands: the six primaries the panel can show."""
    image = Image.new("RGB", (WIDTH, HEIGHT), COLOURS["white"])
    draw = ImageDraw.Draw(image)
    names = ["black", "white", "yellow", "red", "blue", "green"]
    band = WIDTH // len(names)
    for index, name in enumerate(names):
        draw.rectangle([index * band, 0, (index + 1) * band, HEIGHT], fill=COLOURS[name])
    return image


def render_gradient() -> Image.Image:
    """Smooth greys and colours: shows dithering quality and banding."""
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    half = HEIGHT // 2
    for x in range(WIDTH):
        level = int(255 * x / (WIDTH - 1))
        draw.line([(x, 0), (x, half)], fill=(level, level, level))
    stops = [
        COLOURS["black"],
        COLOURS["blue"],
        COLOURS["green"],
        COLOURS["yellow"],
        COLOURS["white"],
    ]
    for x in range(WIDTH):
        pos = x / (WIDTH - 1) * (len(stops) - 1)
        left = stops[int(pos)]
        right = stops[min(int(pos) + 1, len(stops) - 1)]
        frac = pos - int(pos)
        colour = tuple(int(left[i] + (right[i] - left[i]) * frac) for i in range(3))
        draw.line([(x, half), (x, HEIGHT)], fill=colour)
    return image


def render_solid(colour: str) -> Image.Image:
    """One flat colour: useful for ghosting tests with --repeat."""
    return Image.new("RGB", (WIDTH, HEIGHT), COLOURS[colour])


def render_photo(path: Path) -> Image.Image:
    """A real photo, cropped to fill the panel."""
    with Image.open(path) as source:
        return source.convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


def add_label(image: Image.Image, text: str) -> Image.Image:
    """Print a caption so several runs on a photo are told apart."""
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 96)
    except OSError:
        font = ImageFont.load_default()
    box = draw.textbbox((0, 0), text, font=font)
    pad = 24
    draw.rectangle(
        [0, HEIGHT - (box[3] - box[1]) - 2 * pad, WIDTH, HEIGHT],
        fill=COLOURS["white"],
    )
    draw.text(
        (pad, HEIGHT - (box[3] - box[1]) - 2 * pad + pad), text, fill=COLOURS["black"], font=font
    )
    return image


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--pattern", choices=["bars", "gradient", "solid", "photo"], default="bars")
    parser.add_argument(
        "--colour", choices=sorted(COLOURS), default="black", help="for --pattern solid"
    )
    parser.add_argument("--photo", type=Path, help="for --pattern photo")
    parser.add_argument(
        "--text", default="", help="caption drawn at the bottom, for telling runs apart"
    )
    parser.add_argument("--speed", choices=sorted(SPEEDS), default="normal")
    parser.add_argument("--saturation", type=float, default=0.5)
    parser.add_argument("--busy-pin", type=int, default=DEFAULT_BUSY_PIN)
    parser.add_argument(
        "--timed",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="ignore the BUSY line and wait this long after DRF instead "
        "(0 = trust BUSY, the driver default)",
    )
    parser.add_argument(
        "--monitor",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="after DRF, poll BUSY in the main thread for this long, printing "
        "every transition, then continue",
    )
    parser.add_argument(
        "--debounce",
        type=int,
        default=0,
        metavar="MS",
        help="wait for BUSY to be continuously high for this long before "
        "sending POF (0 = use the driver's own logic)",
    )
    parser.add_argument(
        "--no-trace",
        action="store_true",
        help="do not poll the BUSY line from a second thread (it can race the driver's SPI writes)",
    )
    parser.add_argument(
        "--spi-hz", type=int, default=0, help="override the SPI clock (driver default: 10000000)"
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument(
        "--no-show", action="store_true", help="render and save only, do not touch the panel"
    )
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args()

    if args.pattern == "photo" and not args.photo:
        parser.error("--pattern photo needs --photo")
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    if args.pattern == "bars":
        image = render_bars()
    elif args.pattern == "gradient":
        image = render_gradient()
    elif args.pattern == "solid":
        image = render_solid(args.colour)
    else:
        image = render_photo(args.photo)  # type: ignore[arg-type]
    if args.text:
        image = add_label(image, args.text)

    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"{args.pattern}-{args.colour if args.pattern == 'solid' else ''}"
    source_png = args.out / f"{stem.strip('-')}-source.png"
    image.save(source_png)

    if args.no_show:
        print(f"rendered {source_png} ({image.size[0]}x{image.size[1]}), panel untouched")
        return 0

    print(f"busy pin={args.busy_pin} speed={args.speed} spi_hz={args.spi_hz or 'driver default'}")
    display = Inky(busy_pin=args.busy_pin, speed=SPEEDS[args.speed])
    if args.timed:
        # The panel drives BUSY low instead of high on this stack, so the
        # driver returns before the refresh has begun. Substitute fixed
        # waits; the BUSY trace below still records what the line does.
        print(f"ignoring BUSY, waiting {args.timed:.0f}s for the refresh instead")
        display._busy_wait = lambda timeout=None: time.sleep(1.0)
        display._refresh_wait = lambda timeout=None: time.sleep(args.timed)
    elif args.monitor:
        # Poll in the main thread: a second thread reading the same request
        # races the driver's SPI writes.
        monitor_seconds = args.monitor

        def monitor_refresh(timeout=None):
            start = time.monotonic()
            last = None
            while (elapsed := time.monotonic() - start) < monitor_seconds:
                high = display._gpio.get_value(display.busy_pin) == Value.ACTIVE
                state = "high" if high else "low"
                if state != last:
                    print(f"    BUSY {state:<4} at {elapsed * 1000:7.1f} ms")
                    last = state
                time.sleep(0.02)
            print(f"    stopped watching after {monitor_seconds:.0f}s")

        display._refresh_wait = monitor_refresh
    elif args.debounce:
        # The panel's BUSY line is high when it is ready and pulses low while
        # it works, but the driver can catch a brief high between internal
        # phases and return too early. Require the line to stay high.
        stable_seconds = args.debounce / 1000

        def debounced_refresh(timeout=90.0):
            start = time.monotonic()
            high_since = None
            while time.monotonic() - start < timeout:
                high = display._gpio.get_value(display.busy_pin) == Value.ACTIVE
                now = time.monotonic()
                if not high:
                    high_since = None
                elif high_since is None:
                    high_since = now
                elif now - high_since >= stable_seconds:
                    print(f"    BUSY stayed high after {(now - start):.1f}s")
                    return
                time.sleep(0.02)
            print(f"    gave up waiting after {timeout:.0f}s")

        display._refresh_wait = debounced_refresh
    display.set_image(image, saturation=args.saturation)
    rendered_png = args.out / f"{stem.strip('-')}-rendered.png"
    Image.fromarray(display.buf.astype("uint8")).save(rendered_png)
    print(f"rendered {rendered_png}")

    results = []
    for run in range(1, args.repeat + 1):
        # setup() is idempotent and only the first call opens SPI; the clock
        # can only be changed afterwards, which is why this is not an
        # Inky() argument.
        display.setup()
        if args.spi_hz:
            display._spi_bus.max_speed_hz = args.spi_hz
        trace = BusyTrace()
        thread = None if args.no_trace else trace.start(display._gpio, display.busy_pin)
        t0 = time.monotonic()
        display.show()
        elapsed = time.monotonic() - t0
        if thread is not None:
            thread.join(timeout=0)
        busy_ms = [round(at * 1000, 1) for at, value in trace.transitions if value == "inactive"]
        results.append(
            {
                "run": run,
                "seconds": round(elapsed, 2),
                "busy_assertions": len(busy_ms),
                "busy_asserted_at_ms": busy_ms[:5],
                "busy_cleared_at_ms": [
                    round(at * 1000, 1) for at, value in trace.transitions if value == "active"
                ][:5],
                "samples": trace.samples,
            }
        )
        print(
            f"run {run}: show() returned after {elapsed:.2f}s, "
            f"busy asserted {len(busy_ms)} time(s) at {busy_ms[:3]} ms"
        )

    if args.json:
        print(
            json.dumps(
                {
                    "args": vars(args) | {"out": str(args.out), "photo": str(args.photo)},
                    "runs": results,
                },
                default=str,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
