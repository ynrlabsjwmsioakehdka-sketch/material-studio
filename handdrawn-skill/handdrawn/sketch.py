"""Hand-drawn explainer engine: paper, inked strokes, stroke-order glyphs, pen, captions.

Everything is authored in a logical 1280x720 space and rendered at ``ss`` times
that resolution, so lines stay soft while the geometry stays readable.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from PIL import Image, ImageDraw, ImageFont

from .paper import make_paper
from . import glyph as glyph_mod

INK = (41, 38, 35)
RED = (176, 54, 44)
YELLOW = (243, 202, 78)
BLUE = (141, 168, 194)
GREY = (128, 120, 108)
PAPER_INK = (32, 30, 28)

CAPTION_FONT = Path('C:/Windows/Fonts/msyh.ttc')


def baseline_of(top: float, size: float) -> float:
    """Baseline y so that a line of text has its ink top at ``top``."""
    return top + size * 1.02


# ---------------------------------------------------------------- geometry

def _resample(a, b, step=18.0):
    distance = math.dist(a, b)
    count = max(2, int(distance / step) + 2)
    return [(a[0] + (b[0] - a[0]) * i / (count - 1),
             a[1] + (b[1] - a[1]) * i / (count - 1)) for i in range(count)]


def wobble(a, b, amp=1.4, seed=0):
    """A straight hand-drawn line, gently off-true."""
    rng = random.Random(seed)
    points = _resample(a, b)
    length = math.dist(a, b) or 1.0
    nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
    phase = rng.uniform(0, math.tau)
    out = []
    for i, (x, y) in enumerate(points):
        t = i / (len(points) - 1)
        offset = (math.sin(t * math.pi + phase) * 0.7 + math.sin(t * 3.1 * math.pi + phase * 1.7) * 0.3) * amp
        out.append((x + nx * offset, y + ny * offset))
    return out


def wobble_curve(p0, p1, p2, amp=1.6, seed=0, steps=48):
    rng = random.Random(seed)
    phase = rng.uniform(0, math.tau)
    points = []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        offset = math.sin(t * math.pi * 2 + phase) * amp * math.sin(t * math.pi)
        points.append((x, y + offset))
    return points


def wobble_ellipse(cx, cy, rx, ry=None, amp=1.8, seed=0, start=-2.2, sweep=None, steps=110):
    """An open, slightly too-far hand-drawn circle."""
    ry = rx if ry is None else ry
    sweep = math.tau * 1.02 if sweep is None else sweep
    rng = random.Random(seed)
    phase = rng.uniform(0, math.tau)
    wobble_amount = amp / max(rx, ry, 1.0)
    points = []
    for i in range(steps + 1):
        t = i / steps
        angle = start + sweep * t
        grow = 1.0 + wobble_amount * (math.sin(angle * 2.0 + phase) * 0.9
                                      + math.sin(angle * 3.0 + phase * 2.1) * 0.45)
        points.append((cx + math.cos(angle) * rx * grow, cy + math.sin(angle) * ry * grow))
    return points


def wobble_rect(x0, y0, x1, y1, amp=1.5, seed=0):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    points = []
    for index in range(len(corners) - 1):
        points.extend(wobble(corners[index], corners[index + 1], amp=amp, seed=seed + index)[:-1])
    points.append(points[0])
    return points


def arrow_head(tip, origin, size=15.0, spread=0.42):
    angle = math.atan2(tip[1] - origin[1], tip[0] - origin[0])
    left = (tip[0] - math.cos(angle - spread) * size, tip[1] - math.sin(angle - spread) * size)
    right = (tip[0] - math.cos(angle + spread) * size, tip[1] - math.sin(angle + spread) * size)
    return [left, tip, right]


# ------------------------------------------------------------- path slicing

def path_length(points):
    return sum(math.dist(points[i], points[i + 1]) for i in range(len(points) - 1))


def slice_path(points, fraction):
    fraction = max(0.0, min(1.0, fraction))
    if fraction >= 1.0 or len(points) < 2:
        return list(points)
    total = path_length(points)
    if total <= 0:
        return list(points[:1])
    target = total * fraction
    walked = 0.0
    out = [points[0]]
    for i in range(1, len(points)):
        piece = math.dist(points[i - 1], points[i])
        if walked + piece >= target:
            ratio = (target - walked) / piece if piece else 0.0
            out.append((points[i - 1][0] + (points[i][0] - points[i - 1][0]) * ratio,
                        points[i - 1][1] + (points[i][1] - points[i - 1][1]) * ratio))
            return out
        out.append(points[i])
        walked += piece
    return out


def hatch_ellipse(cx, cy, rx, ry, step=7.5, half=None, seed=0, jitter=0.5):
    """Serpentine fill path clipped to an ellipse (optionally one half)."""
    rng = random.Random(seed)
    rows = []
    y = cy - ry * 0.93
    while y <= cy + ry * 0.93:
        dy = (y - cy) / ry
        span = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
        if half == 'right':
            x0, x1 = cx, cx + span
        elif half == 'left':
            x0, x1 = cx - span, cx
        else:
            x0, x1 = cx - span, cx + span
        if x1 - x0 > 1.2:
            rows.append([(x0, y + rng.uniform(-jitter, jitter)), (x1, y + rng.uniform(-jitter, jitter))])
        y += step
    if rng.random() < 0.5:
        rows = [row[::-1] for row in rows][::-1]
    points = []
    for row in rows:
        if points:
            points.append(row[0])
        points.extend(row)
    return points


# ------------------------------------------------------------------ actions

@dataclass
class Action:
    start: float
    dur: float
    kind: str = 'stroke'
    pts: list = field(default_factory=list)
    width: float = 4.5
    color: tuple = INK
    taper: bool = True
    caps: bool = True
    closed: bool = False
    sprite: Image.Image | None = None
    sprite_pos: tuple = (0, 0)
    text: str = ''
    angle: float | None = None


@dataclass
class Caption:
    text: str
    start: float
    end: float
    size: int = 23


class Scene:
    """One page of the explainer: actions on a paper sheet, plus a caption bar."""

    def __init__(self, duration: float, paper_seed: int = 11):
        self.duration = duration
        self.paper_seed = paper_seed
        self.actions: list[Action] = []
        self.captions: list[Caption] = []

    # -- low level ---------------------------------------------------------
    def add(self, **kwargs) -> Action:
        action = Action(**kwargs)
        self.actions.append(action)
        return action

    def stroke(self, pts, start, dur=0.4, width=4.5, color=INK, taper=True, closed=False,
               caps=True):
        return self.add(start=start, dur=dur, pts=list(pts), width=width,
                        color=color, taper=taper, closed=closed, caps=caps)

    # -- shapes ------------------------------------------------------------
    def line(self, a, b, start, dur=0.3, width=4.5, color=INK, amp=1.4, seed=0):
        return self.stroke(wobble(a, b, amp=amp, seed=seed), start, dur, width, color)

    def curve(self, p0, p1, p2, start, dur=0.4, width=4.0, color=INK, amp=1.6, seed=0):
        return self.stroke(wobble_curve(p0, p1, p2, amp=amp, seed=seed), start, dur, width, color)

    def circle(self, cx, cy, r, start, dur=0.8, width=4.5, color=INK,
               amp=1.8, seed=0, ry=None, closed=False):
        return self.stroke(wobble_ellipse(cx, cy, r, ry, amp=amp, seed=seed),
                           start, dur, width, color, closed=closed)

    def arrow(self, a, b, start, dur=0.42, width=4.0, color=INK, head=15.0, seed=0):
        shaft = wobble(a, b, amp=1.2, seed=seed)
        self.stroke(shaft, start, dur * 0.72, width, color)
        tip = shaft[-1]
        origin = shaft[max(0, len(shaft) - 6)]
        self.stroke(arrow_head(tip, origin, head), start + dur * 0.7, dur * 0.3, width, color)
        return shaft

    def disc(self, cx, cy, r, start, dur=1.1, fill=YELLOW, outline=INK,
             width=4.0, half=None, hatch=None, seed=0):
        """A filled hand-drawn disc (sun, moon, earth). ``fill=None`` keeps it empty."""
        hatch = hatch or max(3.6, r * 0.16)
        self.stroke(wobble_ellipse(cx, cy, r, r, amp=min(2.0, r * 0.07), seed=seed, sweep=math.tau * 1.02),
                    start, dur * 0.55, width, outline)
        if fill is None:
            return
        self.stroke(hatch_ellipse(cx, cy, r * 0.9, r * 0.9, step=hatch, half=half, seed=seed + 1),
                    start + dur * 0.45, dur * 0.55, hatch * 0.85, fill, taper=False, caps=False)

    def disc_lit(self, cx, cy, r, start, dur=1.0, lit=1.0, side='right', fill=YELLOW,
                 outline=INK, width=4.0, hatch=None, seed=0):
        """A disc with a lit fraction: lit=0 new moon, lit=0.5 quarter (``side``), lit=1 full."""
        hatch = hatch or max(3.6, r * 0.16)
        if lit <= 0.02:
            self.stroke(wobble_ellipse(cx, cy, r, r, amp=min(2.0, r * 0.07), seed=seed),
                        start, dur * 0.6, width, outline)
            self.stroke(hatch_ellipse(cx, cy, r * 0.88, r * 0.88, step=hatch, seed=seed + 1),
                        start + dur * 0.5, dur * 0.5, hatch * 0.8, (198, 192, 180),
                        taper=False, caps=False)
            return
        if lit >= 0.98:
            self.disc(cx, cy, r, start, dur, fill, outline, width, None, hatch, seed)
            return
        self.disc(cx, cy, r, start, dur, fill, outline, width, side, hatch, seed)

    # -- text --------------------------------------------------------------
    def label(self, text, x, baseline, size, start, color=INK,
              per_stroke=0.075, gap=0.045, width_ratio=0.088):
        """Write text stroke by stroke; returns the x after the last glyph."""
        cursor = x
        for char in text:
            polylines = glyph_mod.strokes(char, cursor, baseline, size)
            if polylines is None:
                self.add(start=start, dur=max(0.12, per_stroke * 2.4), kind='text',
                         pts=[(cursor, baseline)], width=size, color=color, text=char)
                start += per_stroke * 2
                cursor += glyph_mod.advance(char, size)
                continue
            for points in polylines:
                self.stroke(points, start, per_stroke, width=size * width_ratio, color=color)
                start += per_stroke
            start += gap
            cursor += glyph_mod.advance(char, size)
        return cursor

    def title(self, text, x, baseline, size, start, color=INK, underline=None, **kwargs):
        end = self.label(text, x, baseline, size, start, color=color, **kwargs)
        if underline:
            y = baseline + size * 0.10
            self.line((x, y), (end - size * 0.14, y + 1), start + 0.05, 0.45,
                      3.0, underline, amp=1.6, seed=3)
        return end

    @staticmethod
    def text_width(text, size):
        return sum(glyph_mod.advance(char, size) for char in text)

    def label_center(self, text, cx, baseline, size, start, **kwargs):
        return self.label(text, cx - self.text_width(text, size) / 2.0, baseline, size, start, **kwargs)

    # -- caption -----------------------------------------------------------
    def caption(self, text, start, end, size=23):
        self.captions.append(Caption(text, start, end, size))

    def last_action_end(self):
        return max((a.start + a.dur for a in self.actions), default=0.0)


class Timeline:
    def __init__(self, scenes: Sequence[Scene]):
        self.scenes = list(scenes)
        self.offsets = []
        cursor = 0.0
        for scene in self.scenes:
            self.offsets.append(cursor)
            cursor += scene.duration
        self.duration = cursor

    def at(self, time):
        for index in range(len(self.scenes) - 1, -1, -1):
            if time >= self.offsets[index]:
                return self.scenes[index], time - self.offsets[index], index
        return self.scenes[0], time, 0


# ------------------------------------------------------------------ drawing

class Painter:
    """Draws one frame of a scene at ``scale`` times the logical resolution."""

    def __init__(self, scale: int = 2, size=(1280, 720)):
        self.k = scale
        self.size = size
        self.caption_font = ImageFont.truetype(str(CAPTION_FONT), 23 * scale) if CAPTION_FONT.exists() else None
        self._papers: dict[int, Image.Image] = {}

    def paper(self, scene: Scene) -> Image.Image:
        if scene.paper_seed not in self._papers:
            self._papers[scene.paper_seed] = make_paper(
                (self.size[0] * self.k, self.size[1] * self.k), scene.paper_seed)
        return self._papers[scene.paper_seed]

    # -- primitives --------------------------------------------------------
    def _polyline(self, draw, points, width, color, taper=True, caps=True):
        k = self.k
        scaled = [(x * k, y * k) for x, y in points]
        width = max(1, int(round(width * k)))
        count = len(scaled) - 1
        if count <= 0:
            radius = width / 2.0
            x, y = scaled[0]
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=color)
            return
        for i in range(count):
            t = (i + 0.5) / count
            if taper:
                factor = 0.74 + 0.26 * math.sin(math.pi * min(1.0, t * 1.15)) - 0.16 * t
            else:
                factor = 1.0
            segment_width = max(1, int(round(width * factor)))
            draw.line([scaled[i], scaled[i + 1]], fill=color, width=segment_width, joint='curve')
            if not caps:
                continue
            radius = segment_width / 2.0
            x, y = scaled[i]
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=color)

    def _text(self, base, action, progress):
        """A glyph the stroke data does not cover (punctuation, digits): font ink, wiped in."""
        k = self.k
        if not CAPTION_FONT.exists():
            return
        font = ImageFont.truetype(str(glyph_mod.available_font()), max(6, int(action.width * k)))
        x, y = action.pts[0]
        width = int(glyph_mod.advance(action.text, action.width) * k) + 10
        height = int(action.width * 1.2 * k) + 10
        layer = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((4, height - 5), action.text, font=font,
                                   fill=action.color + (255,), anchor='ld')
        mask = Image.new('L', (width, height), 0)
        front = progress * (width + height * 0.5)
        slant = height * 0.5
        ImageDraw.Draw(mask).polygon([(0, 0), (front + slant, 0), (front - slant, height), (0, height)],
                                     fill=255)
        layer.putalpha(Image.composite(layer.getchannel('A'), Image.new('L', (width, height), 0), mask))
        base.alpha_composite(layer, (int(x * k) - 4, int(y * k) - (height - 5)))

    def draw_pen(self, draw, tip, angle):
        k = self.k
        length, thickness = 96 * k, 13 * k
        body = [(26 * k, 0), (26 * k, -thickness * 0.55), (length, -thickness * 0.5),
                (length + 6 * k, 0), (length, thickness * 0.5), (26 * k, thickness * 0.55)]
        nib = [(0, 0), (26 * k, -thickness * 0.5), (26 * k, thickness * 0.5)]
        band = [(length - 22 * k, -thickness * 0.52), (length - 12 * k, -thickness * 0.5),
                (length - 12 * k, thickness * 0.5), (length - 22 * k, thickness * 0.52)]

        def place(points):
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            return [(tip[0] * k + px * cos_a - py * sin_a, tip[1] * k + px * sin_a + py * cos_a)
                    for px, py in points]

        draw.polygon(place(nib), fill=(196, 199, 202))
        draw.polygon(place([(0, 0), (9 * k, -3 * k), (9 * k, 3 * k)]), fill=(28, 28, 30))
        draw.polygon(place(body), fill=(44, 44, 47))
        draw.polygon(place(band), fill=(120, 122, 126))

    def render_scene(self, scene: Scene, local_time: float) -> Image.Image:
        base = self.paper(scene).convert('RGBA').copy()
        draw = ImageDraw.Draw(base)
        active = None
        for action in scene.actions:
            if local_time < action.start:
                continue
            progress = 1.0 if action.dur <= 0 else min(1.0, (local_time - action.start) / action.dur)
            if action.kind == 'text':
                self._text(base, action, progress)
                continue
            points = slice_path(action.pts, progress)
            if len(points) >= 2:
                self._polyline(draw, points, action.width, action.color, action.taper, action.caps)
            if active is None or action.start > active[0]:
                active = (action.start, points, local_time - action.start, action.dur)
        if active:
            _, points, elapsed, duration = active
            if points and len(points) >= 2 and elapsed <= duration + 0.14:
                tip = points[-1]
                previous = points[max(0, len(points) - 4)]
                angle = math.atan2(tip[1] - previous[1], tip[0] - previous[0])
                if math.dist(tip, previous) < 0.01:
                    angle = -0.6
                self.draw_pen(draw, tip, angle)
        self._draw_captions(base, scene, local_time)
        return base

    def _draw_captions(self, base, scene, local_time):
        if not self.caption_font:
            return
        draw = ImageDraw.Draw(base)
        for caption in scene.captions:
            if not (caption.start <= local_time <= caption.end):
                continue
            text = caption.text
            font = ImageFont.truetype(str(CAPTION_FONT), caption.size * self.k)
            box = draw.textbbox((0, 0), text, font=font)
            text_w, text_h = box[2] - box[0], box[3] - box[1]
            padding_x, padding_y = 16 * self.k, 7 * self.k
            bar_w = text_w + padding_x * 2
            bar_h = text_h + padding_y * 2
            x0 = (self.size[0] * self.k - bar_w) / 2
            y0 = (self.size[1] - 44) * self.k - bar_h
            draw.rounded_rectangle([x0, y0, x0 + bar_w, y0 + bar_h], radius=bar_h * 0.22,
                                   fill=(18, 18, 18, 232))
            draw.text((x0 + padding_x - box[0], y0 + padding_y - box[1]), text,
                      font=font, fill=(248, 246, 240))


class Renderer:
    def __init__(self, size=(1280, 720), scale=2, fps=30):
        self.size = size
        self.scale = scale
        self.fps = fps
        self.painter = Painter(scale, size)

    def render(self, timeline: Timeline, out_path, progress=None):
        import imageio_ffmpeg

        out_path = str(out_path)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        total = max(1, int(round(timeline.duration * self.fps)))
        writer = imageio_ffmpeg.write_frames(
            out_path, self.size, fps=self.fps, codec='libx264',
            pix_fmt_in='rgb24', pix_fmt_out='yuv420p', macro_block_size=1,
            output_params=['-preset', 'medium', '-crf', '19'])
        writer.send(None)
        try:
            for index in range(total):
                time = index / self.fps
                scene, local_time, _ = timeline.at(time)
                frame = self.painter.render_scene(scene, local_time)
                frame = frame.convert('RGB').resize(self.size, Image.LANCZOS)
                writer.send(frame.tobytes())
                if progress and index % 15 == 0:
                    progress(index, total)
        finally:
            writer.close()
        return out_path







