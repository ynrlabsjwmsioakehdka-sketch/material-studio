"""Stroke-order glyph data for Chinese characters (hanzi-writer-data), with cache.

The data lives in a 1024x1024 box whose baseline sits at y=900 (y grows up).
Every character is a list of ``medians``: one polyline per stroke, in writing
order - exactly what the pen has to follow to draw a character stroke by stroke.
"""
from __future__ import annotations

import json
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DATA_DIR = Path(__file__).resolve().parent.parent / 'data' / 'glyphs'
SOURCES = (
    'https://unpkg.com/hanzi-writer-data@2.0.1/{name}.json',
    'https://cdn.jsdelivr.net/npm/hanzi-writer-data@2.0.1/{name}.json',
    'https://fastly.jsdelivr.net/npm/hanzi-writer-data@2.0.1/{name}.json',
)
UNIT = 1024.0
BASELINE = 0.0        # this dataset puts the writing baseline at the box bottom
EM = 0.79          # ink height (about 810 of 1024 units) / box

_FALLBACK_FONT = Path('C:/Windows/Fonts/simkai.ttf')
_SPRITES: dict = {}
_MISSING: set = set()


def available_font() -> Path | None:
    return _FALLBACK_FONT if _FALLBACK_FONT.exists() else None


def _cache_path(char: str) -> Path:
    return DATA_DIR / f'{ord(char):04X}.json'


def load(char: str):
    """Return ``{'strokes': [...], 'medians': [[[x, y], ...], ...]}`` or None."""
    path = _cache_path(char)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            path.unlink(missing_ok=True)
    if char in _MISSING:
        return None
    name = urllib.parse.quote(char)
    for source in SOURCES:
        for attempt in range(2):
            try:
                request = urllib.request.Request(
                    source.format(name=name), headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(request, timeout=15) as response:
                    payload = response.read()
                data = json.loads(payload)
                if not data.get('medians'):
                    raise ValueError('empty medians')
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
                return data
            except Exception:  # noqa: BLE001 - any network/parse failure means "try next"
                time.sleep(0.3 * (attempt + 1))
    _MISSING.add(char)
    return None


def is_wide(char: str) -> bool:
    return unicodedata.east_asian_width(char) in ('W', 'F')


def advance(char: str, size: float) -> float:
    return size * (1.0 if is_wide(char) else 0.6)


def strokes(char: str, x: float, y: float, size: float, scale: float = 1.0):
    """Stroke polylines in canvas space. ``y`` is the baseline."""
    data = load(char)
    if not data:
        return None
    k = size / (UNIT * EM) * scale
    out = []
    for median in data['medians']:
        points = [(x + px * k, y + (BASELINE - py) * k) for px, py in median]
        if len(points) == 1:
            points.append(points[0])
        out.append(points)
    return out


def sprite(char: str, size: int, color: tuple = (40, 38, 36)) -> Image.Image | None:
    """Font-rendered fallback for punctuation and latin glyphs without stroke data.

    The image is a standard box whose baseline sits at ``0.88 * size`` from the
    top, so it lands on the pen line exactly like a stroke glyph does.
    """
    font_path = available_font()
    if not font_path:
        return None
    key = (char, size, color)
    if key in _SPRITES:
        return _SPRITES[key]
    font = ImageFont.truetype(str(font_path), int(size * 0.95))
    width = int(advance(char, size)) + 6
    height = int(size * 1.08)
    baseline = size * 0.88
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(image).text((2, baseline), char, font=font, fill=color + (255,), anchor='ls')
    _SPRITES[key] = image
    return image


