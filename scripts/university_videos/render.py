"""Render the animated explainer video for each university lesson.

Each lesson has a short script in scripts/university_videos/scripts/<id>.txt.
This tool turns it into a narrated, visual-first video in the spirit of AWS
training courses and good YouTube explainers: picture scenes, icon cards that
pop in as the narrator reaches them, animated flow diagrams, bar and donut
charts that grow, numbers that count up, worked formulas, a knowledge check
with a countdown, and a recap. On-screen text is kept to short labels; the
narration carries the detail, and captions come with every video.

Imagery: Noto Color Emoji (Google, SIL Open Font License 1.1) for pictures.
Voice: Kokoro (open source, Apache 2.0) running offline, so no paid service is
used. Install with:  pip install kokoro-onnx soundfile pillow numpy
and download kokoro-v1.0.int8.onnx and voices-v1.0.bin from the kokoro-onnx
GitHub releases into the folder given by --models.

Usage:
    python scripts/university_videos/render.py --models ~/tts f1 a4
    python scripts/university_videos/render.py --models ~/tts --all
    python scripts/university_videos/render.py --preview f1   (frames only, no voice)

Outputs go to university/videos/: <id>.mp4, <id>.vtt (captions), <id>.jpg
(poster) and <id>.json (transcript, chapters and takeaways). The API serves
them to the signed in owner only.

Script format: a scene starts with "#", fields are split by "|".
    # title | subtitle | 🍽️ 🧾 ☁️          hero card, emojis are the picture
    # scene | 🍽️ 🧾 😱 | short caption     big pictures pop in, one per line of narration
    # cards | Heading                       "- 🤝 Label :: narration" icon cards
    # flow | Heading                        "- 📊 Label / detail :: narration" joined by arrows
    # bars | Heading | $                    "- 🧑 Label = 66 :: narration" growing bar chart
    # donut | Heading | %                   "- Label = 87 :: narration" donut chart
    # stat | 98% | label | 📈               a number that counts up
    # compare | Heading | 😀 Left | 😬 Right   "- L: label :: narration", "- R: ..."
    # formula | expression | example         "- step :: narration" worked steps
    # check | Question                      "o" option, "*" right option, ">" asks, "!" explains
    # recap                                 "- label :: narration" checklist
Lines starting with ">" are narration said before the items (or after them,
once items have started). "//" starts a comment.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parent / "scripts"
CONTENT = ROOT / "university" / "content" / "university.json"
OUT = ROOT / "university" / "videos"

W, H = 1280, 720
FPS = 24
NAVY = (22, 33, 58)
DEEP = (13, 22, 42)
NAVY2 = (40, 58, 102)
INK = (22, 33, 58)
MUTED = (100, 112, 134)
AMBER = (242, 169, 0)
PAPER = (245, 247, 251)
WHITE = (255, 255, 255)
LINE = (224, 229, 237)
GREEN = (29, 143, 78)
SOFT_GREEN = (225, 245, 233)
SOFT_AMBER = (255, 243, 210)
PALETTE = [(59, 130, 246), (18, 181, 166), (242, 169, 0), (232, 93, 80), (139, 92, 246), (29, 143, 78), (236, 72, 153)]
FONT_DIR = Path("/usr/share/fonts/opentype/inter")
EMOJI_FONT = Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")
VOICE = "af_heart"
SPEED = 1.05
GAP = 0.25
SCENE_GAP = 0.5
THINK = 3.0


def hexrgb(value: str, default=AMBER):
    try:
        value = value.lstrip("#")
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))
    except (ValueError, AttributeError):
        return default


@lru_cache(maxsize=64)
def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    names = {"r": "Inter-Regular.otf", "m": "Inter-Medium.otf", "s": "Inter-SemiBold.otf", "b": "Inter-Bold.otf", "d": "InterDisplay-Bold.otf", "x": "InterDisplay-ExtraBold.otf"}
    path = FONT_DIR / names[weight]
    if not path.exists():
        path = FONT_DIR / "Inter-Bold.otf"
    if not path.exists():
        path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    return ImageFont.truetype(str(path), size)


@lru_cache(maxsize=16)
def _emoji_base(char: str) -> Image.Image:
    fnt = ImageFont.truetype(str(EMOJI_FONT), 109)
    canvas = Image.new("RGBA", (300, 160), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).text((10, 10), char, font=fnt, embedded_color=True)
    return canvas.crop(canvas.getbbox() or (0, 0, 1, 1))


@lru_cache(maxsize=1024)
def emoji(char: str, size: int) -> Image.Image:
    """A colour emoji as an RGBA image whose longer side is `size`."""
    img = _emoji_base(char)
    scale = size / max(img.height, img.width, 1)
    return img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)


def ease_out(t: float) -> float:
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


def ease_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def wrap(draw, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for word in words:
        test = f"{cur} {word}".strip()
        if draw.textlength(test, font=fnt) <= width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def fit(draw, text, weight, size, width, max_lines, min_size=16):
    while size > min_size:
        fnt = font(weight, size)
        lines = wrap(draw, text, fnt, width)
        if len(lines) <= max_lines:
            return fnt, lines
        size -= 2
    fnt = font(weight, min_size)
    return fnt, wrap(draw, text, fnt, width)


EMOJI_RE = re.compile(r"^((?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u2190-\u21FF\u3297\u3299\u00A9\u00AE][\uFE0F\u200D\U0001F3FB-\U0001F3FF\U0001F000-\U0001FAFF\u2600-\u27BF]*)+)\s*")


def split_emoji(text: str) -> tuple[str, str]:
    m = EMOJI_RE.match(text)
    if m:
        return m.group(1).strip(), text[m.end():].strip()
    return "", text.strip()


# ---------------------------------------------------------------- parsing


@dataclass
class Item:
    text: str
    say: str = ""
    side: str = ""
    correct: bool = False
    value: float | None = None
    raw_value: str = ""


@dataclass
class Scene:
    kind: str
    args: list[str]
    intro: list[str] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    outro: list[str] = field(default_factory=list)
    answer: list[str] = field(default_factory=list)


def parse(text: str) -> list[Scene]:
    scenes: list[Scene] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("#"):
            parts = [p.strip() for p in line[1:].split("|")]
            scenes.append(Scene(kind=parts[0].lower(), args=parts[1:]))
            continue
        if not scenes:
            raise ValueError(f"text before the first scene: {line}")
        scene = scenes[-1]
        tag, rest = line[0], line[1:].strip()
        if tag == ">":
            (scene.outro if scene.items else scene.intro).append(rest)
        elif tag == "!":
            scene.answer.append(rest)
        elif tag in "-o*":
            say = ""
            if "::" in rest:
                rest, say = [x.strip() for x in rest.split("::", 1)]
            side = ""
            if scene.kind == "compare" and rest[:2] in ("L:", "R:"):
                side, rest = rest[0], rest[2:].strip()
            item = Item(text=rest, say=say, side=side, correct=tag == "*")
            if scene.kind in ("bars", "donut") and "=" in rest:
                label, _, val = rest.rpartition("=")
                item.text = label.strip()
                item.raw_value = val.strip()
                item.value = float(re.sub(r"[^0-9.\-]", "", val) or 0)
            scene.items.append(item)
        else:
            raise ValueError(f"unknown line: {line}")
    return scenes


# ---------------------------------------------------------------- canvas


class Canvas:
    def __init__(self, meta: dict, dark: bool = False) -> None:
        self.meta = meta
        self.accent = meta.get("accent", AMBER)
        self.img = Image.new("RGB", (W, H), DEEP if dark else PAPER)
        self.d = ImageDraw.Draw(self.img, "RGBA")
        self.dark = dark
        self.backdrop()

    def backdrop(self) -> None:
        d = self.d
        if self.dark:
            for i in range(0, H, 4):
                c = tuple(int(DEEP[k] + (NAVY2[k] - DEEP[k]) * i / H) for k in range(3))
                d.rectangle([0, i, W, i + 4], fill=c)
            d.ellipse([W - 520, -260, W + 260, 520], fill=(255, 255, 255, 10))
            d.ellipse([-200, H - 260, 300, H + 240], fill=(*self.accent, 26))
        else:
            d.ellipse([W - 360, -220, W + 200, 300], fill=(*self.accent, 20))
            d.ellipse([-180, H - 200, 220, H + 200], fill=(59, 130, 246, 14))
            chip = f"{self.meta['code']} · Lesson {self.meta['n']}"
            cw = d.textlength(chip, font=font("s", 15))
            d.rounded_rectangle([28, 22, 52 + cw, 52], radius=15, fill=NAVY)
            d.text((40, 37), chip, font=font("s", 15), fill=WHITE, anchor="lm")
            d.text((W - 30, 37), "Ali Hashmi Personal University", font=font("m", 14), fill=MUTED, anchor="rm")

    def heading(self, text: str, y: int = 74) -> int:
        if not text:
            return y
        fnt, lines = fit(self.d, text, "d", 42, W - 160, 2, 28)
        for i, ln in enumerate(lines):
            self.d.text((W // 2, y + i * (fnt.size + 6)), ln, font=fnt, fill=INK, anchor="ma")
        y2 = y + len(lines) * (fnt.size + 6) + 8
        self.d.rounded_rectangle([W // 2 - 36, y2, W // 2 + 36, y2 + 6], radius=3, fill=self.accent)
        return y2 + 30

    def paste_emoji(self, char: str, cx: float, cy: float, size: int, scale: float = 1.0) -> None:
        if not char or scale <= 0.05:
            return
        img = emoji(char, max(4, int(size * scale)))
        self.img.paste(img, (int(cx - img.width / 2), int(cy - img.height / 2)), img)

    def disk(self, cx, cy, r, fill=WHITE, outline=None, width=0, shadow=True):
        if r <= 1:
            return
        if shadow:
            self.d.ellipse([cx - r + 4, cy - r + 10, cx + r + 4, cy + r + 10], fill=(22, 33, 58, 24))
        self.d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=outline, width=width)

    def card(self, box, fill=WHITE, outline=LINE, width=2, radius=22, shadow=True):
        x0, y0, x1, y1 = box
        if x1 - x0 < 4 or y1 - y0 < 4:
            return
        radius = min(radius, int((x1 - x0) / 2), int((y1 - y0) / 2))
        if shadow:
            self.d.rounded_rectangle([x0 + 3, y0 + 8, x1 + 3, y1 + 8], radius=radius, fill=(22, 33, 58, 20))
        self.d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)

    def progress(self, frac: float) -> None:
        self.d.rectangle([0, H - 6, W, H], fill=(255, 255, 255, 30) if self.dark else (214, 220, 230))
        self.d.rectangle([0, H - 6, int(W * max(0.0, min(1.0, frac))), H], fill=self.accent)


def label_lines(d, text, cx, y, width, size=26, weight="s", color=INK, max_lines=2):
    fnt, lines = fit(d, text, weight, size, width, max_lines, 14)
    for ln in lines:
        d.text((cx, y), ln, font=fnt, fill=color, anchor="ma")
        y += fnt.size + 5
    return y


# ---------------------------------------------------------------- scene drawers
# Each drawer takes (canvas, scene, shown, current, t): shown is how many items
# are visible, current is the item being introduced (or -1) and t (0..1) is its
# entrance animation.


def draw_title(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d, meta = cv.d, cv.meta
    sub = sc.args[0] if sc.args else ""
    pics = (sc.args[1].split() if len(sc.args) > 1 else [])[:3]
    d.rounded_rectangle([70, 70, 116, 116], radius=11, fill=NAVY2, outline=AMBER, width=2)
    d.text((93, 93), "AH", font=font("b", 17), fill=AMBER, anchor="mm")
    d.text((132, 78), "Ali Hashmi Personal University", font=font("s", 19), fill=WHITE)
    d.text((132, 102), meta["track"], font=font("r", 15), fill=(176, 188, 212))
    chip = f"{meta['code']}  ·  LESSON {meta['n']}"
    cw = d.textlength(chip, font=font("b", 16)) + 28
    d.rounded_rectangle([70, 196, 70 + cw, 230], radius=17, fill=cv.accent)
    d.text((84, 213), chip, font=font("b", 16), fill=DEEP, anchor="lm")
    fnt, lines = fit(d, meta["title"], "x", 58, 640, 3, 36)
    y = 252
    for ln in lines:
        d.text((70, y), ln, font=fnt, fill=WHITE)
        y += fnt.size + 10
    if sub:
        sf, sl = fit(d, sub, "r", 24, 620, 2, 18)
        y += 8
        for ln in sl:
            d.text((70, y), ln, font=sf, fill=(205, 213, 230))
            y += sf.size + 6
    objectives = meta.get("objectives", [])[:3]
    if objectives:
        y = max(y + 26, 520)
        for o in objectives:
            d.ellipse([72, y + 6, 84, y + 18], fill=cv.accent)
            of, ol = fit(d, o, "m", 19, 600, 1, 14)
            d.text((98, y), ol[0], font=of, fill=(222, 228, 240))
            y += 32
    spots = [(985, 300, 150), (1120, 485, 100), (845, 505, 92)]
    appear = t if current >= 0 else 1.0
    for i, ch in enumerate(pics):
        cx, cy, r = spots[i]
        k = ease_back(max(0.0, min(1.0, appear * 1.5 - i * 0.25)))
        if k <= 0.02:
            continue
        d.ellipse([cx - r * k, cy - r * k, cx + r * k, cy + r * k], fill=(255, 255, 255, 235 if i == 0 else 210))
        cv.paste_emoji(ch, cx, cy, int(r * 1.15), k)


def draw_scene(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    pics = sc.args[0].split() if sc.args else []
    caption = sc.args[1] if len(sc.args) > 1 else ""
    n = max(1, len(pics))
    r = 150 if n <= 2 else 125 if n == 3 else 100
    gap = 80 if n <= 3 else 46
    total = n * 2 * r + (n - 1) * gap
    x0 = (W - total) // 2 + r
    cy = 320 if caption else 360
    for i, ch in enumerate(pics):
        if i >= shown:
            break
        k = ease_back(t) if i == current else 1.0
        cx = x0 + i * (2 * r + gap)
        if i > 0:
            ax = cx - r - gap + 14
            cv.d.line([ax, cy, ax + gap - 34, cy], fill=cv.accent, width=5)
            cv.d.polygon([(ax + gap - 34, cy - 11), (ax + gap - 18, cy), (ax + gap - 34, cy + 11)], fill=cv.accent)
        cv.disk(cx, cy, int(r * k), fill=WHITE, outline=cv.accent if i == current else LINE, width=5 if i == current else 2)
        cv.paste_emoji(ch, cx, cy, int(r * 1.2), k)
    if caption:
        fnt, lines = fit(cv.d, caption, "d", 40, W - 220, 2, 24)
        y = cy + r + 46
        for ln in lines:
            cv.d.text((W // 2, y), ln, font=fnt, fill=INK, anchor="ma")
            y += fnt.size + 8


def draw_cards(cv: Canvas, sc: Scene, shown: int, current: int, t: float, recap: bool = False) -> None:
    d = cv.d
    top = cv.heading("What to remember" if recap else (sc.args[0] if sc.args else ""))
    items = sc.items
    n = len(items)
    if recap:
        rowh = min(100, (H - 30 - top) // max(1, n))
        for i, item in enumerate(items):
            if i >= shown:
                break
            k = ease_out(t) if i == current else 1.0
            y = top + i * rowh
            x = 190 - int((1 - k) * 60)
            pic, label = split_emoji(item.text)
            cv.card([x, y, W - 190, y + rowh - 16], fill=SOFT_GREEN if i == current else WHITE, outline=GREEN if i == current else LINE, radius=18, shadow=False)
            cv.paste_emoji(pic or "✅", x + 48, y + (rowh - 16) // 2, 48, ease_back(t) if i == current else 1)
            fnt, lines = fit(d, label, "s", 28, W - 520, 1, 16)
            d.text((x + 96, y + (rowh - 16) // 2), lines[0], font=fnt, fill=INK, anchor="lm")
        return
    cols = {1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 6: 3, 7: 4, 8: 4}.get(n, 4)
    rows = math.ceil(n / cols)
    gap = 26
    cw = min(310, (W - 140 - (cols - 1) * gap) // cols)
    avail = H - 36 - top
    ch = min(300 if rows == 1 else 245, (avail - (rows - 1) * gap) // rows)
    y0 = top + max(0, (avail - (rows * ch + (rows - 1) * gap)) // 2)
    for i, item in enumerate(items):
        r_, c_ = divmod(i, cols)
        row_n = min(cols, n - r_ * cols)
        x = (W - (row_n * cw + (row_n - 1) * gap)) // 2 + c_ * (cw + gap)
        y = y0 + r_ * (ch + gap)
        if i >= shown:
            d.rounded_rectangle([x, y, x + cw, y + ch], radius=22, outline=LINE, width=2)
            continue
        k = ease_back(t) if i == current else 1.0
        cx, cy = x + cw // 2, y + ch // 2
        active = i == current
        cv.card([cx - cw * k / 2, cy - ch * k / 2, cx + cw * k / 2, cy + ch * k / 2], fill=WHITE, outline=cv.accent if active else LINE, width=4 if active else 2)
        if k < 0.6:
            continue
        pic, label = split_emoji(item.text)
        es = int(min(ch * 0.42, 112))
        cv.paste_emoji(pic or "⭐", cx, int(y + ch * 0.37), es, k)
        label_lines(d, label, cx, int(y + ch * 0.66), cw - 30, 24 if cols <= 3 else 21, "b" if active else "s", INK if active or current < 0 else (72, 84, 106))


def draw_flow(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    top = cv.heading(sc.args[0] if sc.args else "")
    items = sc.items
    n = len(items)
    r = 96 if n <= 2 else 86 if n == 3 else 74 if n == 4 else 60
    slot = (W - 120) // max(1, n)
    cy = top + max(r + 16, (H - 40 - top) // 2 - 60)
    for i, item in enumerate(items):
        cx = 60 + slot * i + slot // 2
        pic, rest = split_emoji(item.text)
        title, _, detail = rest.partition("/")
        if 0 < i < shown:
            prev = 60 + slot * (i - 1) + slot // 2
            k = ease_out(t * 1.8) if i == current else 1.0
            x1, x2 = prev + r + 12, cx - r - 16
            d.line([x1, cy, x1 + (x2 - x1) * k, cy], fill=cv.accent, width=6)
            if k > 0.95:
                d.polygon([(x2 - 6, cy - 12), (x2 + 8, cy), (x2 - 6, cy + 12)], fill=cv.accent)
        if i >= shown:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=LINE, width=3)
            continue
        k = ease_back(max(0.0, t * 1.4 - 0.35)) if i == current else 1.0
        if k <= 0.03:
            continue
        active = i == current
        cv.disk(cx, cy, int(r * k), fill=SOFT_AMBER if active else WHITE, outline=cv.accent if active else LINE, width=5 if active else 2)
        cv.paste_emoji(pic or "⭐", cx, cy, int(r * 1.05), k)
        if k > 0.7:
            y = label_lines(d, title.strip(), cx, cy + r + 22, slot - 20, 26 if n <= 4 else 21, "b")
            if detail.strip():
                label_lines(d, detail.strip(), cx, y + 2, slot - 28, 19 if n <= 4 else 16, "r", MUTED, 3)


def fmt_value(value: float, unit: str) -> str:
    if unit == "%":
        return f"{value:,.0f}%"
    if unit == "$":
        return f"${value:,.0f}" if abs(value) >= 10 else f"${value:,.2f}"
    if unit == "x":
        return f"{value:,.1f}x"
    return f"{value:,.0f}{(' ' + unit) if unit else ''}"


def draw_bars(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    top = cv.heading(sc.args[0] if sc.args else "")
    unit = sc.args[1] if len(sc.args) > 1 else ""
    items = sc.items
    n = len(items)
    vmax = max([abs(i.value or 0) for i in items] + [1])
    base = H - 130
    hmax = base - top - 60
    slot = min(250, (W - 200) // max(1, n))
    x0 = (W - slot * n) // 2
    d.line([x0 - 20, base, x0 + slot * n + 20, base], fill=LINE, width=3)
    for i, item in enumerate(items):
        if i >= shown:
            continue
        k = ease_out(t) if i == current else 1.0
        bw = int(slot * 0.56)
        cx = x0 + slot * i + slot // 2
        h = max(4, int(hmax * abs(item.value or 0) / vmax * k))
        color = PALETTE[i % len(PALETTE)]
        if current >= 0 and i != current:
            color = tuple(int(c * 0.55 + 255 * 0.45) for c in color)
        d.rounded_rectangle([cx - bw // 2, base - h, cx + bw // 2, base], radius=min(12, h // 2), fill=color)
        has_unit = bool(re.search(r"[^0-9.,\s-]", item.raw_value or ""))
        shown_val = item.raw_value if k >= 0.999 and has_unit else fmt_value((item.value or 0) * k, unit)
        d.text((cx, base - h - 12), shown_val, font=font("d", 30), fill=INK, anchor="mb")
        pic, label = split_emoji(item.text)
        if pic:
            cv.paste_emoji(pic, cx, base + 34, 40)
            label_lines(d, label, cx, base + 60, slot - 12, 18, "s", INK, 2)
        else:
            label_lines(d, label, cx, base + 16, slot - 12, 20, "s", INK, 2)


def show_value(item: Item, unit: str) -> str:
    if item.raw_value and re.search(r"[^0-9.,\s-]", item.raw_value):
        return item.raw_value
    return fmt_value(item.value or 0, unit)


def draw_donut(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    top = cv.heading(sc.args[0] if sc.args else "")
    unit = sc.args[1] if len(sc.args) > 1 else ""
    items = sc.items
    total = sum(abs(i.value or 0) for i in items) or 1
    r = min(195, (H - 60 - top) // 2)
    cx, cy = 400, top + (H - 40 - top) // 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=LINE)
    start = -90.0
    for i, item in enumerate(items):
        if i >= shown:
            break
        span = 360 * abs(item.value or 0) / total
        d.pieslice([cx - r, cy - r, cx + r, cy + r], start, start + span * (ease_out(t) if i == current else 1.0), fill=PALETTE[i % len(PALETTE)])
        start += span
    d.ellipse([cx - r * 0.58, cy - r * 0.58, cx + r * 0.58, cy + r * 0.58], fill=PAPER)
    focus = items[current] if 0 <= current < len(items) else None
    if focus:
        d.text((cx, cy - 8), show_value(focus, unit), font=font("x", 44), fill=INK, anchor="mm")
        short = split_emoji(focus.text)[1].split(",")[0]
        fnt, lines = fit(d, short, "m", 18, int(r * 1.0), 2, 13)
        if len(lines) > 2:
            lines = lines[:2]
            lines[1] = lines[1].rstrip(" .") + "…"
        for k, line in enumerate(lines):
            d.text((cx, cy + 30 + k * 20), line, font=fnt, fill=MUTED, anchor="mm")
    y = cy - min(len(items), 6) * 40
    for i, item in enumerate(items):
        if i >= shown:
            break
        color = PALETTE[i % len(PALETTE)]
        active = i == current
        d.rounded_rectangle([680, y, 1190, y + 64], radius=16, fill=WHITE, outline=color if active else LINE, width=3 if active else 1)
        pic, label = split_emoji(item.text)
        if pic:
            cv.paste_emoji(pic, 718, y + 32, 34)
        else:
            d.rounded_rectangle([706, y + 20, 730, y + 44], radius=6, fill=color)
        fnt, lines = fit(d, label, "s" if active else "m", 22, 300, 1, 14)
        d.text((750, y + 32), lines[0], font=fnt, fill=INK, anchor="lm")
        d.text((1170, y + 32), show_value(item, unit), font=font("b", 22), fill=color if active else INK, anchor="rm")
        y += 80


def draw_stat(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    raw = sc.args[0] if sc.args else "0"
    label = sc.args[1] if len(sc.args) > 1 else ""
    pic = sc.args[2] if len(sc.args) > 2 else ""
    m = re.search(r"\d[\d,]*\.?\d*", raw)
    k = ease_out(t) if current >= 0 else 1.0
    text = raw
    if m and k < 0.999:
        target = float(m.group().replace(",", ""))
        decimals = len(m.group().split(".")[1]) if "." in m.group() else 0
        text = raw[: m.start()] + f"{target * k:,.{decimals}f}" + raw[m.end():]
    fnt = font("x", 150)
    while d.textlength(raw, font=fnt) > W - (480 if pic else 200) and fnt.size > 60:
        fnt = font("x", fnt.size - 8)
    tw = d.textlength(raw, font=fnt)
    cx = W // 2 + (110 if pic else 0)
    if pic:
        px = int(cx - tw / 2 - 150)
        cv.disk(px, 290, 110, fill=WHITE, outline=cv.accent, width=4)
        cv.paste_emoji(pic, px, 290, 135, ease_back(t) if current >= 0 else 1)
    d.text((cx, 290), text, font=fnt, fill=INK, anchor="mm")
    if label:
        label_lines(d, label, W // 2, 440, W - 260, 32, "s", MUTED, 3)


def draw_compare(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    top = cv.heading(sc.args[0] if sc.args else "")
    sides = [split_emoji(sc.args[1] if len(sc.args) > 1 else ""), split_emoji(sc.args[2] if len(sc.args) > 2 else "")]
    colw = (W - 160 - 40) // 2
    for c, (pic, title) in enumerate(sides):
        x = 80 + c * (colw + 40)
        tint = (59, 130, 246) if c == 0 else cv.accent
        cv.card([x, top, x + colw, H - 36], fill=WHITE, outline=LINE, radius=26)
        d.rounded_rectangle([x, top, x + colw, top + 92], radius=26, fill=(*tint, 44))
        d.rectangle([x + 2, top + 60, x + colw - 2, top + 92], fill=(*tint, 44))
        if pic:
            cv.paste_emoji(pic, x + 58, top + 46, 58)
        fnt, lines = fit(d, title, "d", 28, colw - 130, 1, 16)
        d.text((x + (108 if pic else 28), top + 46), lines[0], font=fnt, fill=INK, anchor="lm")
        y = top + 116
        for idx, item in enumerate(sc.items):
            if item.side != ("L" if c == 0 else "R") or idx >= shown:
                continue
            k = ease_out(t) if idx == current else 1.0
            ipic, label = split_emoji(item.text)
            xx = x + 22 + int((1 - k) * 40)
            fnt, lines = fit(d, label, "b" if idx == current else "m", 26, colw - 118, 2, 15)
            hh = len(lines) * (fnt.size + 6) + 22
            if idx == current:
                d.rounded_rectangle([x + 12, y - 8, x + colw - 12, y + hh - 6], radius=14, fill=SOFT_AMBER)
            if ipic:
                cv.paste_emoji(ipic, xx + 24, y + hh // 2 - 7, 38)
            else:
                d.ellipse([xx + 14, y + hh // 2 - 17, xx + 34, y + hh // 2 + 3], fill=tint)
            for j, ln in enumerate(lines):
                d.text((xx + 58, y + 4 + j * (fnt.size + 6)), ln, font=fnt, fill=INK)
            y += hh + 8


def draw_formula(cv: Canvas, sc: Scene, shown: int, current: int, t: float) -> None:
    d = cv.d
    expr = sc.args[0] if sc.args else ""
    sub = sc.args[1] if len(sc.args) > 1 else ""
    top = 84
    cv.card([90, top, W - 90, top + 210], fill=DEEP, outline=DEEP, radius=28)
    cv.paste_emoji("🧮", 150, top + 52, 50)
    d.text((190, top + 52), "THE FORMULA", font=font("b", 15), fill=AMBER, anchor="lm")
    fnt, lines = fit(d, expr, "d", 50, W - 300, 2, 24)
    y = top + 125 - (len(lines) - 1) * (fnt.size // 2 + 4)
    for ln in lines:
        d.text((W // 2, y), ln, font=fnt, fill=WHITE, anchor="mm")
        y += fnt.size + 8
    if sub:
        label_lines(d, sub, W // 2, top + 228, W - 260, 24, "m", MUTED, 2)
    y = top + 300
    for i, item in enumerate(sc.items):
        if i >= shown:
            break
        k = ease_out(t) if i == current else 1.0
        active = i == current
        pic, label = split_emoji(item.text)
        fnt, lines = fit(d, label, "b" if active else "m", 30, W - 400, 1, 16)
        x = 180 + int((1 - k) * 50)
        d.rounded_rectangle([x - 30, y - 8, W - 180, y + 52], radius=14, fill=SOFT_AMBER if active else WHITE, outline=cv.accent if active else LINE, width=2)
        if pic:
            cv.paste_emoji(pic, x + 4, y + 22, 34)
        d.text((x + (42 if pic else 0), y + 22), lines[0], font=fnt, fill=INK, anchor="lm")
        y += 72


def draw_check(cv: Canvas, sc: Scene, shown: int, current: int, t: float, reveal: bool = False, countdown: float | None = None) -> None:
    d = cv.d
    q = sc.args[0] if sc.args else ""
    cv.paste_emoji("🎉" if reveal else "🤔", 150, 170, 116, ease_back(t) if reveal and current >= 0 else 1)
    d.rounded_rectangle([250, 96, 470, 130], radius=17, fill=NAVY)
    d.text((360, 113), "QUICK CHECK", font=font("b", 15), fill=AMBER, anchor="mm")
    qf, ql = fit(d, q, "d", 34, W - 470, 3, 20)
    y = 146
    for ln in ql:
        d.text((250, y), ln, font=qf, fill=INK)
        y += qf.size + 6
    y = max(y + 26, 290)
    for i, item in enumerate(sc.items):
        good = reveal and item.correct
        dim = reveal and not item.correct
        of, ol = fit(d, item.text, "s" if good else "m", 25, W - 340, 2, 15)
        h = len(ol) * (of.size + 6) + 30
        d.rounded_rectangle([140, y, W - 140, y + h], radius=16, fill=SOFT_GREEN if good else WHITE, outline=GREEN if good else LINE, width=4 if good else 2)
        d.ellipse([160, y + h // 2 - 19, 198, y + h // 2 + 19], fill=GREEN if good else NAVY)
        d.text((179, y + h // 2), "✓" if good else "ABCDE"[i], font=font("b", 18), fill=WHITE if good else AMBER, anchor="mm")
        for j, ln in enumerate(ol):
            d.text((220, y + 15 + j * (of.size + 6)), ln, font=of, fill=(165, 172, 186) if dim else INK)
        y += h + 14
    if countdown is not None:
        cx, cy, r = W - 140, 150, 50
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=LINE, width=10)
        d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * max(0.001, 1 - countdown), fill=cv.accent, width=10)
        d.text((cx, cy), str(max(1, math.ceil(THINK * (1 - countdown) - 1e-6))), font=font("x", 40), fill=INK, anchor="mm")
        d.text((cx, cy + r + 22), "think", font=font("m", 16), fill=MUTED, anchor="mm")


def draw_end(cv: Canvas, nxt: str | None) -> None:
    d = cv.d
    cv.paste_emoji("🎓", W - 250, 300, 220)
    d.text((80, 200), "LESSON COMPLETE", font=font("b", 22), fill=AMBER)
    d.text((80, 240), "Now try the quiz.", font=font("x", 60), fill=WHITE)
    d.text((80, 322), "Full marks marks this lesson complete.", font=font("r", 24), fill=(205, 213, 230))
    if nxt:
        d.rounded_rectangle([80, 420, 840, 520], radius=20, fill=(255, 255, 255, 26))
        d.text((110, 446), "UP NEXT", font=font("b", 15), fill=AMBER)
        nf, nl = fit(d, nxt, "s", 28, 700, 1, 16)
        d.text((110, 472), nl[0], font=nf, fill=WHITE)
    d.text((80, H - 56), "Pictures: Noto Color Emoji (OFL 1.1). Voice: Kokoro (Apache 2.0).", font=font("r", 14), fill=(140, 153, 180))


# ---------------------------------------------------------------- beats


@dataclass
class Beat:
    draw: object
    dark: bool
    line: str | None
    pause: float
    anim: float
    scene: object
    chapter: str = ""
    blip: bool = False


def scene_chapter(sc: Scene) -> str:
    k = sc.kind
    if k == "title":
        return "Introduction"
    if k == "check":
        return "Quick check"
    if k == "recap":
        return "Recap"
    if k == "stat":
        return sc.args[1] if len(sc.args) > 1 else "Key number"
    if k == "scene":
        return sc.args[1] if len(sc.args) > 1 and sc.args[1] else "The big picture"
    if k == "formula":
        return "The formula"
    return sc.args[0] if sc.args else k.title()


def beats_for(scenes: list[Scene], meta: dict, nxt: str | None) -> list[Beat]:
    out: list[Beat] = []
    for si, sc in enumerate(scenes):
        k = sc.kind
        first = len(out)

        def add(draw, line, anim=0.45, dark=False, pause=0.0, blip=False, si=si):
            out.append(Beat(draw=draw, dark=dark, line=line, pause=pause, anim=anim, scene=si, blip=blip))

        if k == "title":
            for i, line in enumerate(sc.intro):
                add(lambda cv, t, sc=sc, i=i: draw_title(cv, sc, 0, 0 if i == 0 else -1, t), line, 1.1 if i == 0 else 0, True, blip=i == 0)
        elif k == "scene":
            pics = sc.args[0].split() if sc.args else []
            lines = sc.intro + sc.outro
            n, L, prev = max(1, len(pics)), max(1, len(lines)), 0
            for li, line in enumerate(lines):
                cnt = min(n, math.ceil((li + 1) * n / L))
                new = cnt > prev
                add(lambda cv, t, sc=sc, cnt=cnt, cur=(cnt - 1 if new else -1): draw_scene(cv, sc, cnt, cur, t), line, 0.55 if new else 0, blip=new)
                prev = cnt
        elif k in ("cards", "recap", "flow", "bars", "donut", "compare", "formula"):
            fn = {"cards": draw_cards, "flow": draw_flow, "bars": draw_bars, "donut": draw_donut, "compare": draw_compare, "formula": draw_formula}.get(k)
            if k == "recap":
                fn = lambda cv, sc, s, c, t: draw_cards(cv, sc, s, c, t, recap=True)  # noqa: E731
            anim = 0.95 if k in ("bars", "donut", "flow") else 0.5
            for line in sc.intro:
                add(lambda cv, t, sc=sc, fn=fn: fn(cv, sc, 0, -1, 1.0), line, 0)
            for i, item in enumerate(sc.items):
                add(lambda cv, t, sc=sc, fn=fn, i=i: fn(cv, sc, i + 1, i, t), item.say or split_emoji(item.text)[1].replace("/", ","), anim, blip=True)
            for line in sc.outro:
                add(lambda cv, t, sc=sc, fn=fn: fn(cv, sc, len(sc.items), -1, 1.0), line, 0)
        elif k == "stat":
            for li, line in enumerate(sc.intro + sc.outro):
                add(lambda cv, t, sc=sc, li=li: draw_stat(cv, sc, 1, 0 if li == 0 else -1, t), line, 1.3 if li == 0 else 0, blip=li == 0)
        elif k == "check":
            for line in sc.intro or ["Quick check. Pause the video if you need more time."]:
                add(lambda cv, t, sc=sc: draw_check(cv, sc, 0, -1, 1.0), line, 0)
            add(lambda cv, t, sc=sc: draw_check(cv, sc, 0, -1, 1.0, countdown=t), None, THINK, pause=THINK)
            for ai, line in enumerate(sc.answer):
                add(lambda cv, t, sc=sc, ai=ai: draw_check(cv, sc, 0, 0 if ai == 0 else -1, t, reveal=True), line, 0.5 if ai == 0 else 0, blip=ai == 0)
        else:
            raise SystemExit(f"unknown scene kind {k}")
        if len(out) > first:
            out[first].chapter = scene_chapter(sc)
    end_line = f"That's it for this video. Now try the quiz to lock it in. Up next: {nxt}." if nxt else "That's it for this video, and for this course. Now try the quiz to lock it in."
    out.append(Beat(draw=lambda cv, t: draw_end(cv, nxt), dark=True, line=end_line, pause=0, anim=0, scene="end", chapter="Wrap up"))
    return out


def render_frame(meta: dict, beat: Beat, t: float, frac: float) -> Image.Image:
    cv = Canvas(meta, dark=beat.dark)
    beat.draw(cv, t)
    cv.progress(frac)
    return cv.img


# ---------------------------------------------------------------- audio


class Voice:
    def __init__(self, models: Path) -> None:
        from kokoro_onnx import Kokoro

        self.k = Kokoro(str(models / "kokoro-v1.0.int8.onnx"), str(models / "voices-v1.0.bin"))

    def say(self, text: str):
        import numpy as np

        samples, rate = self.k.create(speakable(text), voice=VOICE, speed=SPEED, lang="en-us")
        return np.asarray(samples, dtype="float32"), rate


def speakable(text: str) -> str:
    """Small fixes so the voice reads terms the way people say them."""
    fixes = {
        "FinOps": "Fin Ops", "AIB-C01": "A I B C zero one", "LLM": "L L M", "LLMs": "L L Ms", "RAG": "rag",
        "TCO": "T C O", "ROI": "R O I", "KPI": "K P I", "KPIs": "K P Is", "CoE": "C O E", "CAF": "caff",
        "GPU": "G P U", "GPUs": "G P Us", "SaaS": "sass", "ITAM": "I T A M", "ITFM": "I T F M", "ITSM": "I T S M",
        "PTU": "P T U", "p95": "p ninety five", "EC2": "E C 2", "AWS": "A W S", "API": "A P I", "APIs": "A P Is",
        "IPv4": "I P v4", "vs": "versus", "SCI": "S C I", "GHG": "G H G", "EU": "E U",
    }
    codes = {"FIN": "Fin", "AIF": "A I F", "ECO": "Eco", "AIS": "A I S", "MST": "M S T"}
    text = re.sub(r"\b(FIN|AIF|ECO|AIS|MST) (\d)0(\d)\b", lambda m: f"{codes[m.group(1)]} {m.group(2)} oh {m.group(3)}", text)
    text = re.sub(r"\bGRN 351\b", "Green three five one", text)
    for word, said in fixes.items():
        text = re.sub(rf"(?<![\w-]){re.escape(word)}(?![\w-])", said, text)
    return text


def blip(rate: int):
    """A soft, short pop that marks something appearing on screen."""
    import numpy as np

    n = int(rate * 0.09)
    tt = np.arange(n) / rate
    tone = np.sin(2 * np.pi * (660 + 500 * tt / 0.09) * tt) * np.exp(-tt * 45)
    return (tone * 0.08).astype("float32")


# ---------------------------------------------------------------- build one lesson


def lesson_meta(content: dict, lesson_id: str) -> tuple[dict, str | None]:
    for track in content["tracks"]:
        for i, lesson in enumerate(track["lessons"]):
            if lesson["id"] == lesson_id:
                nxt = track["lessons"][i + 1]["title"] if i + 1 < len(track["lessons"]) else None
                return {
                    "code": track["code"], "track": track["title"], "n": i + 1, "title": lesson["title"],
                    "minutes": lesson["minutes"], "objectives": lesson.get("objectives", []),
                    "accent": hexrgb(track.get("color", "#f2a900")),
                }, nxt
    raise SystemExit(f"no lesson {lesson_id}")


def vtt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def caption_chunks(text: str, start: float, dur: float, limit: int = 74):
    words = text.split()
    chunks, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 > limit and cur:
            chunks.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        chunks.append(cur)
    total = sum(len(c) for c in chunks) or 1
    t = start
    for c in chunks:
        d = dur * len(c) / total
        yield t, t + d, c
        t += d


def build(lesson_id: str, voice: Voice, content: dict) -> None:
    import numpy as np
    import soundfile as sf

    scenes = parse((SCRIPTS / f"{lesson_id}.txt").read_text("utf-8"))
    meta, nxt = lesson_meta(content, lesson_id)
    plan = beats_for(scenes, meta, nxt)
    OUT.mkdir(parents=True, exist_ok=True)
    rate = 24000
    # 1) voice for every beat, so the timeline is known before anything is drawn
    parts, timeline, t, last_scene = [], [], 0.0, None
    for beat in plan:
        if beat.line is None:
            clip = np.zeros(int(rate * beat.pause), dtype="float32")
        else:
            clip, rate = voice.say(beat.line)
            clip = np.concatenate([clip, np.zeros(int(rate * GAP), dtype="float32")])
            if last_scene is not None and beat.scene != last_scene and timeline:
                parts.append(np.zeros(int(rate * SCENE_GAP), dtype="float32"))
                timeline[-1]["dur"] += SCENE_GAP
                t += SCENE_GAP
            last_scene = beat.scene
        dur = len(clip) / rate
        timeline.append({"start": t, "dur": dur})
        parts.append(clip)
        t += dur
    total = t
    track = np.concatenate(parts)
    for beat, slot in zip(plan, timeline):
        if beat.blip:
            s = int(slot["start"] * rate)
            b = blip(rate)[: max(0, len(track) - s)]
            track[s : s + len(b)] += b
    # 2) frames: a short animation at the start of each beat, then one held frame
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        wav = tmp / "voice.wav"
        sf.write(str(wav), np.clip(track, -1, 1), rate, subtype="PCM_16")
        entries, n = [], 0
        for beat, slot in zip(plan, timeline):
            frames = int(min(beat.anim, slot["dur"]) * FPS) if beat.anim else 0
            for f in range(frames):
                p = tmp / f"{n:05d}.png"
                render_frame(meta, beat, (f + 1) / frames, (slot["start"] + f / FPS) / total).save(p, compress_level=1)
                entries.append((p, 1 / FPS))
                n += 1
            hold = slot["dur"] - frames / FPS
            if hold > 0.005:
                p = tmp / f"{n:05d}.png"
                render_frame(meta, beat, 1.0, (slot["start"] + frames / FPS) / total).save(p, compress_level=1)
                entries.append((p, hold))
                n += 1
        render_frame(meta, plan[0], 1.0, 0).resize((960, 540), Image.LANCZOS).save(OUT / f"{lesson_id}.jpg", quality=84)
        concat = tmp / "frames.txt"
        with concat.open("w") as fh:
            for p, dur in entries:
                fh.write(f"file '{p}'\nduration {dur:.4f}\n")
            fh.write(f"file '{entries[-1][0]}'\n")
        mp4 = OUT / f"{lesson_id}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat), "-i", str(wav),
                "-vf", f"fps={FPS},format=yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-tune", "animation", "-crf", "30", "-g", "120",
                "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-ar", "24000",
                "-movflags", "+faststart", "-shortest", str(mp4),
            ],
            check=True,
        )
    # 3) captions, transcript, chapters and takeaways
    cues, paragraphs, chapters = [], {}, []
    for beat, slot in zip(plan, timeline):
        if beat.chapter:
            chapters.append({"t": round(slot["start"], 1), "title": beat.chapter})
        if beat.line:
            cues.extend(caption_chunks(beat.line, slot["start"], slot["dur"] - GAP))
            if beat.scene != "end":
                paragraphs.setdefault(beat.scene, []).append(beat.line)
    vtt = ["WEBVTT", ""]
    for i, (a, b, text) in enumerate(cues, 1):
        vtt += [str(i), f"{vtt_time(a)} --> {vtt_time(b)}", text, ""]
    (OUT / f"{lesson_id}.vtt").write_text("\n".join(vtt), "utf-8")
    recap = next((s for s in scenes if s.kind == "recap"), None)
    info = {
        "transcript": [" ".join(v) for v in paragraphs.values()],
        "seconds": round(total, 1),
        "chapters": chapters,
        "takeaways": [split_emoji(i.text)[1] for i in recap.items] if recap else [],
    }
    (OUT / f"{lesson_id}.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), "utf-8")
    print(f"{lesson_id}: {total / 60:.1f} min, {mp4.stat().st_size / 1e6:.1f} MB", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--models", type=Path, help="folder with the Kokoro model files")
    ap.add_argument("--preview", action="store_true", help="write the end frame of every beat to /tmp/preview")
    args = ap.parse_args()
    content = json.loads(CONTENT.read_text("utf-8"))
    ids = sorted(p.stem for p in SCRIPTS.glob("*.txt")) if args.all else args.ids
    if args.preview:
        out = Path("/tmp/preview")
        out.mkdir(exist_ok=True)
        for lid in ids:
            meta, nxt = lesson_meta(content, lid)
            plan = beats_for(parse((SCRIPTS / f"{lid}.txt").read_text("utf-8")), meta, nxt)
            for i, beat in enumerate(plan):
                render_frame(meta, beat, 1.0, i / len(plan)).save(out / f"{lid}_{i:03d}.png")
                if beat.anim:
                    render_frame(meta, beat, 0.4, i / len(plan)).save(out / f"{lid}_{i:03d}m.png")
            print(lid, len(plan), "beats")
        return
    if not args.models:
        ap.error("--models is required to render")
    voice = Voice(args.models)
    for lid in ids:
        build(lid, voice, content)


if __name__ == "__main__":
    sys.exit(main())
