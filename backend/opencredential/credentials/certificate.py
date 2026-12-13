# SPDX-License-Identifier: AGPL-3.0-or-later
"""A certificate to print (PDF) and a badge image (PNG) for the holder of a badge.

The certificate is a copy for printing and for people who do not use digital wallets. It is not
the proof. The proof is the signed credential file, or the public page the QR code opens, and
the certificate says so.

The page is drawn entirely in code: a tinted panel with the badge artwork on a guilloche rosette
(or a plain star seal when there is no artwork) and what the badge is linked to; the statement,
the facts and the QR code on the right. There are no background images or templates to keep in
step with it, and every block shrinks or shortens to fit long names, titles and issuers.

The holder's name and the lines around it are set in Source Serif 4, everything else in Liberation
Sans, both bundled in ``fonts/`` so the result does not depend on fonts installed on the server.
A character Source Serif lacks is set in Liberation Sans. Characters neither has fall back, one
character at a time, to Droid Sans Fallback (Chinese and Japanese) and then Noto Emoji
(black-and-white emoji), also bundled.
Chinese and Japanese lines may break between any two characters. Scripts that need shaping or
right-to-left layout are not supported: :func:`printable` reports them so the caller can explain
instead of printing boxes.
"""

from __future__ import annotations

import io
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

import resvg_py
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from opencredential.brand import PRODUCT_NAME

FONT_DIR = Path(__file__).parent / "fonts"
REGULAR_FILE = FONT_DIR / "LiberationSans-Regular.ttf"
BOLD_FILE = FONT_DIR / "LiberationSans-Bold.ttf"
FAMILY = "Liberation Sans"
REGULAR = "OC-Sans"
BOLD = "OC-Sans-Bold"
#: Source Serif 4 (SIL OFL 1.1) for the holder's name and the lines around it.
SERIF = "OC-Serif"
SERIF_BOLD = "OC-Serif-Semibold"
SERIF_ITALIC = "OC-Serif-Italic"
MAIN_FILES = (
    (REGULAR, REGULAR_FILE),
    (BOLD, BOLD_FILE),
    (SERIF, FONT_DIR / "SourceSerif4-Regular.ttf"),
    (SERIF_BOLD, FONT_DIR / "SourceSerif4-Semibold.ttf"),
    (SERIF_ITALIC, FONT_DIR / "SourceSerif4-It.ttf"),
)
#: A serif font lacking a character tries the sans of the same weight before the fallbacks.
_SANS_OF = {SERIF: REGULAR, SERIF_ITALIC: REGULAR, SERIF_BOLD: BOLD}
#: Fallbacks, tried in order for a character the main font lacks (Apache-2.0 and OFL).
FALLBACK_FILES = (
    ("OC-CJK", FONT_DIR / "DroidSansFallbackFull.ttf"),
    ("OC-Emoji", FONT_DIR / "NotoEmoji-Regular.ttf"),
)
#: Invisible joiners and emoji/text style selectors: dropped, since we draw glyph by glyph.
_INVISIBLE = dict.fromkeys(map(ord, "‍︎️"))
#: Characters a line may break before or after without a space (Chinese, Japanese, full width).
_WIDE = "⺀-⿿　-ヿ㄀-ㇿ㐀-䶿一-鿿豈-﫿＀-￯"
_TOKENS = re.compile(rf"\s+|[{_WIDE}]|[^\s{_WIDE}]+")

#: Pixels along the longer side of a badge image made from an SVG.
IMAGE_SIDE = 1000

#: Colours. Text colours keep at least 7:1 contrast on white and on the panel; gold is only
#: ever a line or a mark, never the only carrier of meaning.
NAVY = HexColor("#13294B")
INK = HexColor("#1B2333")
MUTED = HexColor("#495467")
LABEL = HexColor("#6B4A00")  # dark gold, for small labels
GOLD = HexColor("#C2902F")
PANEL = HexColor("#F2F4F8")
GUILLOCHE = HexColor("#D5DCE8")
HAIRLINE = HexColor("#CBD2DD")

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class CertificateError(ValueError):
    """The certificate or image cannot be made; ``code`` says why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Certificate:
    badge_name: str
    issuer_name: str
    institution_name: str
    description: str
    issued_on: date | None
    valid_until: date | None
    expired: bool
    credential_id: str
    #: The holder's name, only when they asked for it to be printed.
    recipient_name: str | None
    #: The holder's public page for this badge, when they have turned one on.
    public_url: str | None
    #: The page where anyone can check a credential file.
    check_url: str
    image_png: bytes | None
    produced_on: date
    #: What the badge is linked to, as ``(heading, names)`` pairs, such as
    #: ``("Graduate attributes", ("Confidence",))``. Empty groups are left out.
    links: tuple[tuple[str, tuple[str, ...]], ...] = ()


@cache
def _fonts() -> dict[str, TTFont]:
    fonts = {}
    for name, path in MAIN_FILES:
        font = TTFont(name, str(path))
        pdfmetrics.registerFont(font)
        fonts[name] = font
    return fonts


@cache
def _fallbacks() -> tuple[TTFont, ...]:
    fonts = []
    for name, path in FALLBACK_FILES:
        if path.exists():
            font = TTFont(name, str(path))
            pdfmetrics.registerFont(font)
            fonts.append(font)
    return tuple(fonts)


def _font_for(ch: str, font: str) -> str | None:
    """The font that draws ``ch`` when the text is set in ``font``; ``None`` if none can."""
    if ch.isspace():
        return font
    code = ord(ch)
    mains = _fonts()
    for name in (font, _SANS_OF.get(font)):
        if name and code in mains[name].face.charToGlyph:
            return name
    for fallback in _fallbacks():
        if code in fallback.face.charToGlyph:
            return str(fallback.fontName)
    return None


def _runs(text: str, font: str) -> list[tuple[str, str]]:
    """``text`` cut into ``(piece, font)`` runs, each drawn by a font that has its glyphs."""
    runs: list[tuple[str, str]] = []
    for ch in text:
        use = _font_for(ch, font) or font
        if runs and runs[-1][1] == use:
            runs[-1] = (runs[-1][0] + ch, use)
        else:
            runs.append((ch, use))
    return runs


def _width(text: str, font: str, size: float) -> float:
    return float(sum(pdfmetrics.stringWidth(piece, f, size) for piece, f in _runs(text, font)))


def _draw(c: Canvas, x: float, y: float, text: str, font: str, size: float) -> None:
    for piece, f in _runs(text, font):
        c.setFont(f, size)
        c.drawString(x, y, piece)
        x += pdfmetrics.stringWidth(piece, f, size)
    c.setFont(font, size)


def _split(text: str, font: str, size: float, width: float) -> list[str]:
    """Lines no wider than ``width``, broken at spaces or between Chinese/Japanese characters."""
    lines: list[str] = []
    line = ""
    for token in _TOKENS.findall(text):
        if token.isspace():
            if line:
                line += " "
            continue
        if line.strip() and _width(line + token, font, size) > width:
            lines.append(line.rstrip())
            line = token
        else:
            line += token
    if line.strip():
        lines.append(line.rstrip())
    return lines


def tidy(text: str | None) -> str:
    """Composed characters and single spaces, so accents print as one glyph."""
    composed = unicodedata.normalize("NFC", text or "").translate(_INVISIBLE)
    return " ".join(composed.split())


def printable(text: str | None) -> bool:
    """True when every character of ``text`` can be printed correctly on the certificate."""
    for ch in tidy(text):
        if ch == " ":
            continue
        if unicodedata.category(ch)[0] in ("M", "C"):
            return False  # combining marks and control characters need shaping we do not do
        if unicodedata.bidirectional(ch) in ("R", "AL", "AN"):
            return False  # right-to-left scripts would print back to front
        if any(_font_for(ch, font) is None for font, _path in MAIN_FILES):
            return False
    return True


def badge_png(data: bytes, media_type: str, side: int = IMAGE_SIDE) -> bytes:
    """The badge artwork as a PNG. SVG artwork is drawn at ``side`` pixels wide."""
    if media_type == "image/png":
        if not data.startswith(PNG_SIGNATURE):
            raise CertificateError("IMAGE_UNREADABLE", "The badge image could not be read.")
        return data
    if media_type != "image/svg+xml":
        raise CertificateError("IMAGE_UNREADABLE", "The badge image could not be read.")
    try:
        png = resvg_py.svg_to_bytes(
            svg_string=data.decode("utf-8"),
            width=side,
            # Only the bundled font, so the same badge looks the same on every server. Artwork
            # that asks for Arial or Helvetica gets Liberation Sans, which has the same widths.
            skip_system_fonts=True,
            font_files=[str(REGULAR_FILE), str(BOLD_FILE)],
            font_family=FAMILY,
            sans_serif_family=FAMILY,
            serif_family=FAMILY,
            monospace_family=FAMILY,
            cursive_family=FAMILY,
            fantasy_family=FAMILY,
        )
    except (ValueError, UnicodeDecodeError) as exc:
        raise CertificateError("IMAGE_UNREADABLE", "The badge image could not be read.") from exc
    return bytes(png)


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _fit(
    text: str, font: str, sizes: tuple[float, ...], width: float, max_lines: int
) -> tuple[float, list[str]]:
    """The largest of ``sizes`` at which ``text`` fits in ``max_lines``; else shortened."""
    lines: list[str] = []
    for size in sizes:
        lines = _split(text, font, size, width)
        if len(lines) <= max_lines and all(_width(line, font, size) <= width for line in lines):
            return size, lines
    size = sizes[-1]
    kept = lines[:max_lines]
    last = kept[-1] if kept else ""
    while last and _width(last + "…", font, size) > width:
        last = last[:-1]
    if kept:
        kept[-1] = last.rstrip() + "…"
    return size, kept


def _lines(c: Canvas, lines: list[str], font: str, size: float, x: float, y: float) -> float:
    """Draw ``lines`` downwards from baseline ``y``; return the baseline after the last."""
    c.setFont(font, size)
    for line in lines:
        _draw(c, x, y, line, font, size)
        y -= size * 1.25
    return y


def _qr(c: Canvas, value: str, x: float, y: float, side: float) -> None:
    widget = QrCodeWidget(value, barLevel="M")
    x0, y0, x1, y1 = widget.getBounds()
    drawing = Drawing(side, side, transform=[side / (x1 - x0), 0, 0, side / (y1 - y0), 0, 0])
    drawing.add(widget)
    renderPDF.draw(drawing, c, x, y)


def _spaced(
    c: Canvas, x: float, y: float, text: str, font: str, size: float, space: float
) -> float:
    """Draw letter-spaced ``text`` (plain Latin only); return its width."""
    c.setFont(font, size)
    c.drawString(x, y, text, charSpace=space)
    return pdfmetrics.stringWidth(text, font, size) + space * (len(text) - 1)


def _rosette(c: Canvas, cx: float, cy: float, radius: float) -> None:
    """A fine-line guilloche rosette, drawn from a formula so there is no artwork to maintain."""
    c.saveState()
    c.setStrokeColor(GUILLOCHE)
    c.setLineWidth(0.4)
    steps = 720
    for ring in range(3):
        base = radius * (0.62 + 0.15 * ring)
        amp = radius * (0.10 - 0.02 * ring)
        lobes = 18 + 6 * ring
        for k in range(6):
            phase = 2 * math.pi * k / (6 * lobes)
            path = c.beginPath()
            for i in range(steps + 1):
                t = 2 * math.pi * i / steps
                r = base + amp * math.sin(lobes * t + phase * lobes)
                x, y = cx + r * math.cos(t), cy + r * math.sin(t)
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            path.close()
            c.drawPath(path, stroke=1, fill=0)
    c.setLineWidth(0.6)
    c.circle(cx, cy, radius * 0.96, stroke=1, fill=0)
    c.restoreState()


def _seal(c: Canvas, cx: float, cy: float) -> None:
    """Stands in for badge artwork that is missing or unreadable: a plain star seal."""
    c.saveState()
    c.setFillColor(NAVY)
    c.setStrokeColor(GOLD)
    c.setLineWidth(3)
    c.circle(cx, cy, 54, stroke=1, fill=1)
    c.setLineWidth(0.75)
    c.circle(cx, cy, 47, stroke=1, fill=0)
    star = c.beginPath()
    for i in range(10):
        r = 24 if i % 2 == 0 else 10
        a = math.pi / 2 + i * math.pi / 5
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        star.moveTo(x, y) if i == 0 else star.lineTo(x, y)
    star.close()
    c.setFillColor(GOLD)
    c.drawPath(star, stroke=0, fill=1)
    c.restoreState()


def render(cert: Certificate) -> bytes:
    """One A4 landscape page: a panel with the badge on the left, the award on the right."""
    _fonts()
    _fallbacks()
    width, height = landscape(A4)
    out = io.BytesIO()
    c = Canvas(out, pagesize=(width, height), lang="en-GB", pageCompression=1)
    c.setTitle(f"Badge certificate: {cert.badge_name}")
    c.setAuthor(cert.issuer_name)
    c.setSubject(f"Certificate for the badge {cert.badge_name}, issued by {cert.issuer_name}")
    c.setCreator(PRODUCT_NAME)

    edge = 16.0
    panel_right = 262.0

    # The panel: a light tint, so the page still prints well in black and white.
    c.setFillColor(PANEL)
    c.rect(edge, edge, panel_right - edge, height - 2 * edge, stroke=0, fill=1)
    c.setFillColor(GOLD)
    c.rect(panel_right - 1, edge + 5, 2, height - 2 * edge - 10, stroke=0, fill=1)
    c.setStrokeColor(NAVY)
    c.setLineWidth(1.25)
    c.rect(edge, edge, width - 2 * edge, height - 2 * edge)
    c.setLineWidth(0.4)
    c.rect(edge + 5, edge + 5, width - 2 * edge - 10, height - 2 * edge - 10)

    # Panel top: the product's name as a quiet wordmark.
    cx = (edge + panel_right) / 2
    words = [w.upper() for w in PRODUCT_NAME.rsplit(" ", 1)]
    y = height - 62
    c.setFillColor(GOLD)
    c.rect(cx - 14, y + 16, 28, 2, stroke=0, fill=1)
    c.setFillColor(NAVY)
    for word in words:
        w = pdfmetrics.stringWidth(word, BOLD, 9) + 1.8 * (len(word) - 1)
        _spaced(c, cx - w / 2, y, word, BOLD, 9, 1.8)
        y -= 12

    # The badge, on a rosette.
    links = [(heading, tuple(n for n in names if n)) for heading, names in cert.links]
    links = [(heading, names) for heading, names in links if names]
    # Higher up when the links below need the room; in the middle of the panel otherwise.
    badge_cy = height - 218 if links else height / 2 - 4
    _rosette(c, cx, badge_cy, 98)
    if cert.image_png:
        side = 148.0
        try:
            c.drawImage(
                ImageReader(io.BytesIO(cert.image_png)),
                cx - side / 2,
                badge_cy - side / 2,
                side,
                side,
                mask="auto",
                preserveAspectRatio=True,
                anchor="c",
            )
        except Exception:  # an unreadable image must not stop the certificate
            _seal(c, cx, badge_cy)
    else:
        _seal(c, cx, badge_cy)

    # Right side.
    left, right = panel_right + 46, width - 52
    text_width = right - left
    c.setFillColor(NAVY)
    _spaced(c, left, height - 66, "BADGE CERTIFICATE", BOLD, 9, 2.2)
    c.setFillColor(GOLD)
    c.rect(left, height - 76, 36, 1.5, stroke=0, fill=1)

    # Top right: who awarded it.
    issuer_width = 230.0
    c.setFillColor(NAVY)
    size, lines = _fit(cert.issuer_name, BOLD, (11, 10, 9), issuer_width, 2)
    y = height - 66
    for line in lines:
        _draw(c, right - _width(line, BOLD, size), y, line, BOLD, size)
        y -= size * 1.25
    if tidy(cert.institution_name).casefold() != tidy(cert.issuer_name).casefold():
        c.setFillColor(MUTED)
        size, lines = _fit(cert.institution_name, REGULAR, (9.5, 8.5), issuer_width, 1)
        for line in lines:
            _draw(c, right - _width(line, REGULAR, size), y, line, REGULAR, size)

    foot_top = 186.0
    middle_top, middle_bottom = height - 104, foot_top + 18

    # font, size, lines, colour, gap after, rule after
    Block = tuple[str, float, list[str], object, float, bool]
    blocks: list[Block] = []
    if cert.recipient_name:
        blocks.append((SERIF_ITALIC, 15, ["This certifies that"], MUTED, 8, False))
        size, lines = _fit(cert.recipient_name, SERIF_BOLD, (38, 33, 28, 24, 20), text_width, 2)
        blocks.append((SERIF_BOLD, size, lines, NAVY, 18, True))
        blocks.append((SERIF_ITALIC, 15, ["has earned the badge"], MUTED, 8, False))
    else:
        blocks.append(
            (
                SERIF_ITALIC,
                15,
                ["This certificate records the award of the badge"],
                MUTED,
                10,
                False,
            )
        )
    size, lines = _fit(cert.badge_name, BOLD, (25, 22, 19, 16), text_width, 3)
    blocks.append((BOLD, size, lines, INK, 12, False))

    def tall(items: list[Block]) -> float:
        return sum(len(ls) * s * 1.22 + gap for _f, s, ls, _c, gap, _r in items)

    # The description takes whatever room is left, up to four lines, and is left out when a
    # long name and a long title leave none.
    room = int((middle_top - middle_bottom - tall(blocks)) // (10.5 * 1.4))
    if cert.description and room >= 1:
        sizes = (11.5, 10.5) if room >= 4 else (10.5,)
        size, lines = _fit(cert.description, REGULAR, sizes, text_width, min(4, room))
        blocks.append((REGULAR, size, lines, MUTED, 0, False))
    y = middle_top - max(0.0, (middle_top - middle_bottom - tall(blocks)) / 2)
    for font, size, lines, colour, gap, rule in blocks:
        c.setFillColor(colour)
        y -= size * 0.95  # from the top of the line to its baseline
        leading = 1.4 if font == REGULAR else 1.22
        for line in lines:
            _draw(c, left, y, line, font, size)
            y -= size * leading
        y += size * leading - size * 0.25
        if rule:
            c.setFillColor(GOLD)
            c.rect(left, y - gap / 2 - 0.75, 48, 1.5, stroke=0, fill=1)
        y -= gap

    # Panel foot: what the badge is linked to (graduate attributes, hallmarks, categories),
    # drawn after the statement so it is read after it.
    inner_left, inner_width = edge + 26, panel_right - edge - 52
    y = badge_cy - 98 - 34
    for heading, names in links:
        if y < 70:
            break
        c.setFillColor(LABEL)
        size, lines = _fit(heading, BOLD, (8.5, 8), inner_width, 1)
        y = _lines(c, lines, BOLD, size, inner_left, y)
        c.setFillColor(INK)
        room = max(1, min(3, int((y - 52) // 12)))
        size, lines = _fit(" · ".join(names), REGULAR, (9.5, 8.5), inner_width, room)
        y = _lines(c, lines, REGULAR, size, inner_left, y - 1) - 8

    # Foot: the facts on the left, the QR code on the right.
    c.setStrokeColor(HAIRLINE)
    c.setLineWidth(0.75)
    c.line(left, foot_top, right, foot_top)

    qr_side = 88.0
    facts_right = right
    if cert.public_url:
        qr_x, qr_y = right - qr_side, foot_top - 16 - qr_side
        _qr(c, cert.public_url, qr_x, qr_y, qr_side)
        c.linkURL(cert.public_url, (qr_x, qr_y, qr_x + qr_side, qr_y + qr_side), relative=0)
        c.setFillColor(INK)
        c.setFont(BOLD, 8.5)
        c.drawCentredString(qr_x + qr_side / 2, qr_y - 11, "Scan to check this badge")
        facts_right = qr_x - 24

    issuer = cert.issuer_name
    if tidy(cert.institution_name).casefold() != tidy(cert.issuer_name).casefold():
        issuer = f"{cert.issuer_name}, {cert.institution_name}"
    expiry_label = "Expired on" if cert.expired else "Expires on"
    expiry = long_date(cert.valid_until) if cert.valid_until else "Does not expire"
    facts_width = facts_right - left
    gap = 16.0
    narrow = 86.0
    wide = facts_width - 2 * narrow - 2 * gap

    def fact(
        label: str, value: str, x: float, y: float, w: float, lines: int, link: str | None = None
    ) -> float:
        c.setFillColor(LABEL)
        c.setFont(BOLD, 7.5)
        c.drawString(x, y, label)
        c.setFillColor(INK)
        size, split = _fit(value, REGULAR, (9.5, 8.5, 7.5), w, lines)
        top = y - 12
        bottom = _lines(c, split, REGULAR, size, x, top)
        if link:
            c.linkURL(link, (x, bottom + size, x + w, top + size), relative=0)
        return bottom

    issued = long_date(cert.issued_on) if cert.issued_on else "Not recorded"
    y = foot_top - 20
    row = [
        ("Issued by", issuer, wide),
        ("Issued on", issued, narrow),
        (expiry_label, expiry, narrow),
    ]
    x = left
    lowest = y
    for label, value, w in row:
        lowest = min(lowest, fact(label, value, x, y, w, 2))
        x += w + gap
    y = min(lowest, y - 24) - 8
    y = fact("Credential ID", cert.credential_id, left, y, facts_width, 1) - 8
    if cert.public_url:
        fact("Check online", cert.public_url, left, y, facts_width, 1, cert.public_url)
    else:
        fact(
            "How to check",
            f"Ask the holder for the credential file, then check it at {cert.check_url}",
            left,
            y,
            facts_width,
            2,
        )

    # The honest note: what this page is, and where the proof lives.
    proof = "the signed credential file"
    if cert.public_url:
        proof = "the page behind the QR code, or the signed credential file"
    note = (
        f"Produced on {long_date(cert.produced_on)}. This certificate is a copy for printing. "
        f"The proof is {proof}, which shows whether the badge is still valid."
    )
    c.setFillColor(MUTED)
    size, lines = _fit(note, REGULAR, (7.5, 7), right - left, 2)
    _lines(c, lines, REGULAR, size, left, 36 if len(lines) == 1 else 36 + size * 1.25)

    c.showPage()
    c.save()
    return out.getvalue()
