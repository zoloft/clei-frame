"""The few screens the frame draws that are not photos.

Text on a six-colour panel has to be quantised without dithering: dithering
turns letter edges into noise. Everything here is pure, like the photo
pipeline, and returns a palettised image ready for the display adapter.

Layout is measured rather than guessed: every string is fitted to the space it
has, and long strings wrap. A frame name or a Wi-Fi message that runs off the
edge of a 1600-pixel panel is a bug the user sees immediately.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

from clei_frame.imaging.palette import palette_image

BLACK = 0
WHITE = 1

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT_REGULAR = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"

MARGIN = 80


@dataclass(frozen=True)
class TextLine:
    text: str
    size: int
    bold: bool = False


def font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    """DejaVu at ``size`` pixels, with a sane fallback if it is missing."""
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size=size)


def fitting_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_size: int,
    *,
    bold: bool = False,
    min_size: int = 18,
) -> ImageFont.FreeTypeFont:
    """The largest font at which ``text`` fits ``max_width``."""
    size = max_size
    while size > min_size:
        candidate = font(size, bold=bold)
        if draw.textlength(text, font=candidate) <= max_width:
            return candidate
        size -= 4
    return font(min_size, bold=bold)


def wrap(
    draw: ImageDraw.ImageDraw, text: str, text_font: ImageFont.FreeTypeFont, max_width: int
) -> list[str]:
    """Break ``text`` into lines that fit ``max_width``."""
    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=text_font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def draw_lines(
    draw: ImageDraw.ImageDraw,
    lines: list[TextLine],
    size: tuple[int, int],
    *,
    top: int | None = None,
    spacing: int = 24,
) -> int:
    """Draw lines centred horizontally, returning the bottom edge."""
    width, height = size
    heights = []
    for line in lines:
        box = draw.textbbox((0, 0), line.text, font=font(line.size, bold=line.bold))
        heights.append(box[3] - box[1])

    total = sum(heights) + spacing * (len(lines) - 1)
    y = top if top is not None else (height - total) // 2

    for line, line_height in zip(lines, heights, strict=True):
        text_font = font(line.size, bold=line.bold)
        box = draw.textbbox((0, 0), line.text, font=text_font)
        x = (width - (box[2] - box[0])) // 2
        draw.text((x, y - box[1]), line.text, font=text_font, fill=(0, 0, 0))
        y += line_height + spacing
    return y


def finish(image: Image.Image, tone: float) -> Image.Image:
    """Palettise a screen without dithering."""
    return image.quantize(colors=6, palette=palette_image(tone), dither=Image.Dither.NONE)


def paragraphs(
    draw: ImageDraw.ImageDraw,
    text: list[str],
    text_font: ImageFont.FreeTypeFont,
    x: int,
    y: int,
    max_width: int,
    *,
    spacing: int = 12,
) -> int:
    """Draw wrapped paragraphs top-down, returning the bottom edge."""
    for paragraph in text:
        for line in wrap(draw, paragraph, text_font, max_width):
            draw.text((x, y), line, font=text_font, fill=(0, 0, 0))
            y += text_font.size + spacing
        y += spacing
    return y


def ready(name: str, detail: str, size: tuple[int, int], tone: float) -> Image.Image:
    """The screen shown when the frame has finished waking up."""
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    width, _ = size

    name_font = fitting_font(draw, name or "Clei Frame", width - 2 * MARGIN, 160, bold=True)
    detail_font = fitting_font(draw, detail, width - 2 * MARGIN, 64)

    total = name_font.size + detail_font.size + 40
    y = (size[1] - total) // 2

    draw.text(
        ((width - draw.textlength(name, font=name_font)) / 2, y),
        name,
        font=name_font,
        fill=(0, 0, 0),
    )
    y += name_font.size + 40
    draw.text(
        ((width - draw.textlength(detail, font=detail_font)) / 2, y),
        detail,
        font=detail_font,
        fill=(0, 0, 0),
    )
    return finish(image, tone)


def setup(payload: str, code: str, size: tuple[int, int], tone: float) -> Image.Image:
    """The pairing screen: a QR code on the left, a code to type on the right."""
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    width, height = size

    qr_side = height - 2 * MARGIN
    qr = qrcode.QRCode(box_size=10, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    qr_image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_image = qr_image.resize((qr_side, qr_side), Image.Resampling.NEAREST)
    image.paste(qr_image, (MARGIN, MARGIN))

    column_x = MARGIN + qr_side + 80
    column_width = width - column_x - MARGIN
    y = MARGIN + 40

    title_font = fitting_font(draw, "Set up this frame", column_width, 96, bold=True)
    y = paragraphs(draw, ["Set up this frame"], title_font, column_x, y, column_width)

    y += 30
    label_font = font(44)
    draw.text((column_x, y), "Code", font=label_font, fill=(0, 0, 0))
    y += label_font.size + 18

    code_font = fitting_font(draw, code, column_width, 150, bold=True)
    draw.text((column_x, y), code, font=code_font, fill=(0, 0, 0))
    y += code_font.size + 50

    body_font = font(44)
    paragraphs(
        draw,
        ["Open the companion app and scan the code."],
        body_font,
        column_x,
        y,
        column_width,
    )
    return finish(image, tone)


def info(title: str, lines: list[str], size: tuple[int, int], tone: float) -> Image.Image:
    """A panel of facts: address, version, battery, storage."""
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    width, _ = size
    inner = width - 2 * MARGIN

    title_font = fitting_font(draw, title, inner, 110, bold=True)
    y = MARGIN + 20
    draw.text((MARGIN, y), title, font=title_font, fill=(0, 0, 0))
    y += title_font.size + 50

    body_font = font(56)
    paragraphs(draw, lines, body_font, MARGIN, y, inner, spacing=10)
    return finish(image, tone)


def error(message: str, detail: str, size: tuple[int, int], tone: float) -> Image.Image:
    """Something is wrong, and the user cannot see a log."""
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    width, _ = size
    inner = width - 2 * MARGIN

    heading_font = fitting_font(draw, "Something went wrong", inner, 110, bold=True)
    message_font = fitting_font(draw, message, inner, 64)
    detail_font = font(40)

    y = MARGIN + 40
    draw.text((MARGIN, y), "Something went wrong", font=heading_font, fill=(0, 0, 0))
    y += heading_font.size + 40
    y = paragraphs(draw, [message], message_font, MARGIN, y, inner)
    paragraphs(draw, [detail], detail_font, MARGIN, y + 10, inner)
    return finish(image, tone)
