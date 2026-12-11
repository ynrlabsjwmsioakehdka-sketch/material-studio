"""Procedural aged-paper background for hand-drawn explainer frames."""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

BASE = (246, 237, 220)


def _blur(values: np.ndarray, radius: float, gain: float = 12.0) -> np.ndarray:
    """Blur a zero-mean float field through an 8-bit carrier (L mode blurs, F does not)."""
    carrier = np.clip(values * gain + 128.0, 0, 255).astype(np.uint8)
    blurred = np.asarray(Image.fromarray(carrier, 'L').filter(ImageFilter.GaussianBlur(radius)),
                         dtype=np.float32)
    return (blurred - 128.0) / gain


def make_paper(size, seed: int = 11) -> Image.Image:
    """A warm paper sheet: soft vignette, grain, fibres and faint stains."""
    width, height = size
    rng = np.random.default_rng(seed)

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx / width - 0.5) * 2.0
    ny = (yy / height - 0.5) * 2.0

    vignette = 1.0 - 0.085 * (nx ** 2 + ny ** 2)
    wash = 0.5 + 0.5 * np.sin(nx * 2.3 + seed * 0.7) * np.cos(ny * 1.9 - seed * 0.3)
    fibre = rng.normal(0.0, 1.0, (height, width)).astype(np.float32)
    fibre = _blur(fibre, 1.1)

    base = np.asarray(BASE, dtype=np.float32)
    image = base[None, None, :] * (vignette * (1.0 - 0.010 * wash))[..., None]
    image += fibre[..., None] * 3.0
    image = np.clip(image, 0, 255).astype(np.uint8)
    paper = Image.fromarray(image, 'RGB')

    # Long paper fibres.
    overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for _ in range(int(width * height / 9000)):
        x = rng.uniform(0, width)
        y = rng.uniform(0, height)
        angle = rng.uniform(0, math.tau)
        length = rng.uniform(12, 120)
        x2 = x + math.cos(angle) * length
        y2 = y + math.sin(angle) * length
        alpha = int(rng.uniform(8, 26))
        draw.line([(x, y), (x2, y2)], fill=(176, 160, 132, alpha), width=1)
    paper = Image.alpha_composite(paper.convert('RGBA'), overlay)

    # A few soft age stains.
    stains = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(stains)
    for _ in range(7):
        cx = rng.uniform(0, width)
        cy = rng.uniform(0, height)
        rx = rng.uniform(width * 0.05, width * 0.18)
        ry = rx * rng.uniform(0.6, 1.4)
        sdraw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(186, 158, 112, 14))
    stains = stains.filter(ImageFilter.GaussianBlur(width * 0.02))
    paper = Image.alpha_composite(paper, stains)

    return paper.convert('RGB')


