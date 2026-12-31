"""Render the explainer video for each university lesson.

Each lesson has a short script in scripts/university_videos/scripts/<id>.txt.
This tool turns it into a narrated, slide style video in the spirit of AWS
training courses: a title card, slides that build one point at a time as the
narrator reaches them, simple diagrams, a knowledge check with a pause to think,
and a recap.

Voice: Kokoro (open source, Apache 2.0) running offline, so no paid service is
used. Install with:  pip install kokoro-onnx soundfile pillow
and download kokoro-v1.0.int8.onnx and voices-v1.0.bin from the kokoro-onnx
GitHub releases into the folder given by --models.

Usage:
    python scripts/university_videos/render.py --models ~/tts f1 a4
    python scripts/university_videos/render.py --models ~/tts --all

Outputs go to university/videos/: <id>.mp4, <id>.vtt (captions) and <id>.json
(transcript), which the API serves to the signed in owner only.

Script format (one scene starts with "#"):
    # points | Slide heading        bullets build one by one
    > narration said before the bullets
    - Bullet text :: narration said as this bullet appears
    # flow | Heading                boxes joined by arrows
    # big | Main line | small line  one big statement or formula
    # compare | Heading | Left | Right   with "- L: text :: say" and "- R: text :: say"
    # check | Question              "o" options, "*" the right one, ">" asks, "!" explains
    # recap                         bullets again, as a summary
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parent / "scripts"
CONTENT = ROOT / "university" / "content" / "university.json"
OUT = ROOT / "university" / "videos"

W, H = 1280, 720
NAVY = (22, 33, 58)
NAVY2 = (38, 54, 94)
INK = (22, 33, 58)
MUTED = (95, 107, 128)
AMBER = (242, 169, 0)
PAPER = (247, 248, 250)
WHITE = (255, 255, 255)
LINE = (222, 226, 232)
GREEN = (29, 143, 78)
SOFT_GREEN = (226, 244, 233)
SOFT_AMBER = (255, 244, 214)
FONT_DIR = Path("/usr/share/fonts/opentype/inter")
VOICE = "af_heart"
GAP = 0.28  # silence between lines
SCENE_GAP = 0.55
THINK = 3.0  # seconds to think in a knowledge check


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    names = {"r": "Inter-Regular.otf", "m": "Inter-Medium.otf", "s": "Inter-SemiBold.otf", "b": "Inter-Bold.otf", "d": "InterDisplay-Bold.otf"}
    path = FONT_DIR / names[weight]
    if not path.exists():
        path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if weight in "bsd" else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    return ImageFont.truetype(str(path), size)


# ---------------------------------------------------------------- parsing


@dataclass
class Item:
    text: str
    say: str = ""
    side: str = ""
    correct: bool = False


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
            scene.items.append(Item(text=rest, say=say, side=side, correct=tag == "*"))
        else:
            raise ValueError(f"unknown line: {line}")
    return scenes


# ---------------------------------------------------------------- drawing helpers


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, width: int) -> list[str]:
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
    return lines


def fit(draw, text, weight, size, width, max_lines, min_size=18):
    while size > min_size:
        fnt = font(weight, size)
        lines = wrap(draw, text, fnt, width)
        if len(lines) <= max_lines:
            return fnt, lines
        size -= 2
    fnt = font(weight, min_size)
    return fnt, wrap(draw, text, fnt, width)


class Frame:
    def __init__(self, meta: dict, dark: bool = False) -> None:
        self.meta = meta
        self.img = Image.new("RGB", (W, H), NAVY if dark else PAPER)
        self.d = ImageDraw.Draw(self.img)
        self.dark = dark
        if not dark:
            self.chrome()

    def chrome(self) -> None:
        d = self.d
        d.rectangle([0, 0, W, 58], fill=NAVY)
        d.rounded_rectangle([24, 13, 56, 45], radius=7, fill=NAVY2, outline=AMBER, width=2)
        d.text((40, 29), "AH", font=font("b", 13), fill=AMBER, anchor="mm")
        d.text((70, 29), f"{self.meta['code']}  ·  Lesson {self.meta['n']}  ·  {self.meta['title']}", font=font("m", 17), fill=WHITE, anchor="lm")
        d.text((W - 24, 29), "Ali Hashmi Personal University", font=font("m", 15), fill=(190, 199, 218), anchor="rm")

    def heading(self, text: str, y: int = 96) -> int:
        fnt, lines = fit(self.d, text, "b", 40, W - 140, 2, 28)
        for i, ln in enumerate(lines):
            self.d.text((70, y + i * (fnt.size + 8)), ln, font=fnt, fill=INK)
        y2 = y + len(lines) * (fnt.size + 8) + 6
        self.d.rectangle([70, y2, 150, y2 + 5], fill=AMBER)
        return y2 + 34

    def progress(self, frac: float) -> None:
        self.d.rectangle([0, H - 6, W, H], fill=(214, 219, 228) if not self.dark else NAVY2)
        self.d.rectangle([0, H - 6, int(W * max(0.0, min(1.0, frac))), H], fill=AMBER)


# ---------------------------------------------------------------- scenes to frames


def draw_title(meta, sub: str) -> Image.Image:
    objectives = meta.get("objectives", [])
    f = Frame(meta, dark=True)
    d = f.d
    d.rounded_rectangle([70, 70, 120, 120], radius=11, fill=NAVY2, outline=AMBER, width=2)
    d.text((95, 95), "AH", font=font("b", 19), fill=AMBER, anchor="mm")
    d.text((136, 82), "Ali Hashmi Personal University", font=font("s", 20), fill=WHITE)
    d.text((136, 108), meta["track"], font=font("r", 16), fill=(176, 188, 212))
    d.text((70, 230), f"{meta['code']}  ·  LESSON {meta['n']}", font=font("b", 20), fill=AMBER)
    fnt, lines = fit(d, meta["title"], "d", 64, W - 160, 3, 40)
    y = 270
    for ln in lines:
        d.text((70, y), ln, font=fnt, fill=WHITE)
        y += fnt.size + 12
    if sub:
        sf, sl = fit(d, sub, "r", 26, W - 200, 2, 20)
        y += 14
        for ln in sl:
            d.text((70, y), ln, font=sf, fill=(205, 213, 230))
            y += sf.size + 8
    if objectives:
        y = max(y + 30, 500)
        d.text((70, y), "IN THIS LESSON YOU WILL", font=font("b", 15), fill=AMBER)
        y += 30
        for o in objectives[:3]:
            d.ellipse([72, y + 7, 82, y + 17], fill=AMBER)
            d.text((96, y), o, font=font("r", 21), fill=(220, 226, 238))
            y += 32
    return f.img


def draw_big(meta, main: str, sub: str, shown: bool = True) -> Image.Image:
    f = Frame(meta)
    d = f.d
    d.rounded_rectangle([110, 150, W - 110, H - 110], radius=26, fill=WHITE, outline=LINE, width=2)
    d.rectangle([110, 150, 122, H - 110], fill=AMBER)
    fnt, lines = fit(d, main, "d", 54, W - 330, 4, 30)
    total = len(lines) * (fnt.size + 14)
    sub_lines = []
    if sub:
        sf, sub_lines = fit(d, sub, "r", 26, W - 330, 3, 18)
        total += 24 + len(sub_lines) * (sf.size + 8)
    y = (150 + H - 110) // 2 - total // 2
    for ln in lines:
        d.text((W // 2 + 6, y), ln, font=fnt, fill=INK, anchor="ma")
        y += fnt.size + 14
    if sub_lines and shown:
        y += 24
        for ln in sub_lines:
            d.text((W // 2 + 6, y), ln, font=sf, fill=MUTED, anchor="ma")
            y += sf.size + 8
    return f.img


def draw_points(meta, heading: str, items: list[Item], shown: int, current: int, recap: bool = False) -> Image.Image:
    f = Frame(meta)
    d = f.d
    y = f.heading("Recap: what to remember" if recap else heading)
    n = max(1, len(items))
    size = 34 if n <= 3 else 31 if n <= 4 else 28 if n <= 5 else 25
    avail = H - 30 - y
    laid = []
    for i, item in enumerate(items):
        fnt, lines = fit(d, item.text, "s" if i == current else "m", size, W - 250, 2, 18)
        laid.append((fnt, lines, len(lines) * (fnt.size + 8) + 18))
    spare = avail - sum(b for _, _, b in laid)
    space = max(6, min(40, spare // n))
    for i, item in enumerate(items):
        if i >= shown:
            break
        fnt, lines, block = laid[i]
        if i == current:
            d.rounded_rectangle([60, y - 12, W - 70, y + block - 6], radius=14, fill=SOFT_AMBER)
        mid = y + int(fnt.size * 0.62)
        if recap:
            d.ellipse([82, mid - 15, 112, mid + 15], fill=GREEN)
            d.text((97, mid), "✓", font=font("b", 18), fill=WHITE, anchor="mm")
        else:
            d.rounded_rectangle([82, mid - 14, 110, mid + 14], radius=7, fill=AMBER)
            d.text((96, mid), str(i + 1), font=font("b", 17), fill=NAVY, anchor="mm")
        for j, ln in enumerate(lines):
            d.text((134, y + j * (fnt.size + 8)), ln, font=fnt, fill=INK if i == current or current < 0 else (60, 72, 96))
        y += block + space
    return f.img


def draw_flow(meta, heading: str, items: list[Item], shown: int, current: int) -> Image.Image:
    f = Frame(meta)
    d = f.d
    top = f.heading(heading)
    n = len(items)
    gap = 46
    bw = min(420, (W - 140 - gap * (n - 1)) // n)
    total = n * bw + (n - 1) * gap
    x0 = (W - total) // 2
    bh = 260
    y0 = max(top + 20, (top + H - 40) // 2 - bh // 2)
    for i, item in enumerate(items):
        x = x0 + i * (bw + gap)
        visible = i < shown
        if not visible:
            d.rounded_rectangle([x, y0, x + bw, y0 + bh], radius=18, outline=LINE, width=2)
            continue
        fill = SOFT_AMBER if i == current else WHITE
        d.rounded_rectangle([x, y0, x + bw, y0 + bh], radius=18, fill=fill, outline=AMBER if i == current else LINE, width=3 if i == current else 2)
        d.ellipse([x + bw // 2 - 22, y0 + 18, x + bw // 2 + 22, y0 + 62], fill=NAVY)
        d.text((x + bw // 2, y0 + 40), str(i + 1), font=font("b", 20), fill=AMBER, anchor="mm")
        title, _, detail = item.text.partition("/")
        tf, tl = fit(d, title.strip(), "b", 30, bw - 30, 2, 16)
        y = y0 + 78
        for ln in tl:
            d.text((x + bw // 2, y), ln, font=tf, fill=INK, anchor="ma")
            y += tf.size + 6
        if detail.strip():
            df, dl = fit(d, detail.strip(), "r", 21, bw - 36, 4, 13)
            y += 6
            for ln in dl:
                d.text((x + bw // 2, y), ln, font=df, fill=MUTED, anchor="ma")
                y += df.size + 5
        if i < n - 1 and i + 1 < shown:
            ax = x + bw + 8
            ay = y0 + bh // 2
            d.line([ax, ay, ax + gap - 16, ay], fill=AMBER, width=5)
            d.polygon([(ax + gap - 16, ay - 10), (ax + gap - 4, ay), (ax + gap - 16, ay + 10)], fill=AMBER)
    return f.img


def draw_compare(meta, heading: str, left: str, right: str, items: list[Item], shown: int, current: int) -> Image.Image:
    f = Frame(meta)
    d = f.d
    top = f.heading(heading)
    colw = (W - 140 - 30) // 2
    for c, (title, side) in enumerate([(left, "L"), (right, "R")]):
        x = 70 + c * (colw + 30)
        d.rounded_rectangle([x, top, x + colw, H - 40], radius=18, fill=WHITE, outline=LINE, width=2)
        d.rounded_rectangle([x, top, x + colw, top + 56], radius=18, fill=NAVY if c == 0 else NAVY2)
        d.rectangle([x, top + 36, x + colw, top + 56], fill=NAVY if c == 0 else NAVY2)
        d.text((x + 24, top + 28), title, font=font("b", 22), fill=AMBER if c == 1 else WHITE, anchor="lm")
        y = top + 78
        for idx, item in enumerate(items):
            if item.side != side or idx >= shown:
                continue
            fnt, lines = fit(d, item.text, "s" if idx == current else "r", 27, colw - 70, 3, 15)
            if idx == current:
                d.rounded_rectangle([x + 12, y - 8, x + colw - 12, y + len(lines) * (fnt.size + 6) + 6], radius=10, fill=SOFT_AMBER)
            d.ellipse([x + 22, y + int(fnt.size * 0.62) - 5, x + 32, y + int(fnt.size * 0.62) + 5], fill=AMBER)
            for j, ln in enumerate(lines):
                d.text((x + 44, y + j * (fnt.size + 6)), ln, font=fnt, fill=INK)
            y += len(lines) * (fnt.size + 6) + 22
    return f.img


def draw_check(meta, question: str, items: list[Item], reveal: bool, countdown: int | None = None) -> Image.Image:
    f = Frame(meta)
    d = f.d
    d.rounded_rectangle([70, 84, 300, 120], radius=18, fill=NAVY)
    d.text((185, 102), "KNOWLEDGE CHECK", font=font("b", 16), fill=AMBER, anchor="mm")
    qf, ql = fit(d, question, "b", 32, W - 150, 3, 20)
    y = 142
    for ln in ql:
        d.text((70, y), ln, font=qf, fill=INK)
        y += qf.size + 8
    y += 16
    letters = "ABCDE"
    for i, item in enumerate(items):
        of, ol = fit(d, item.text, "m", 23, W - 270, 2, 15)
        h = len(ol) * (of.size + 6) + 26
        good = reveal and item.correct
        dim = reveal and not item.correct
        d.rounded_rectangle([70, y, W - 70, y + h], radius=14, fill=SOFT_GREEN if good else WHITE, outline=GREEN if good else LINE, width=3 if good else 2)
        d.ellipse([88, y + h // 2 - 17, 122, y + h // 2 + 17], fill=GREEN if good else NAVY)
        d.text((105, y + h // 2), "✓" if good else letters[i], font=font("b", 17), fill=WHITE if good else AMBER, anchor="mm")
        for j, ln in enumerate(ol):
            d.text((142, y + 13 + j * (of.size + 6)), ln, font=of, fill=(150, 158, 172) if dim else INK)
        y += h + 12
    if countdown is not None:
        d.text((W - 70, 102), f"Pause and think · {countdown}", font=font("s", 18), fill=MUTED, anchor="rm")
    return f.img


def draw_end(meta, next_title: str | None) -> Image.Image:
    f = Frame(meta, dark=True)
    d = f.d
    d.text((70, 220), "LESSON COMPLETE", font=font("b", 22), fill=AMBER)
    d.text((70, 262), "Now read the lesson and take the quiz.", font=font("d", 46), fill=WHITE)
    d.text((70, 330), "Full marks on the quiz marks this lesson complete.", font=font("r", 24), fill=(205, 213, 230))
    if next_title:
        d.rounded_rectangle([70, 420, W - 70, 520], radius=18, fill=NAVY2)
        d.text((100, 448), "UP NEXT", font=font("b", 16), fill=AMBER)
        nf, nl = fit(d, next_title, "s", 28, W - 220, 1, 18)
        d.text((100, 474), nl[0], font=nf, fill=WHITE)
    d.text((70, H - 70), "Ali Hashmi Personal University", font=font("m", 16), fill=(150, 163, 190))
    return f.img


# ---------------------------------------------------------------- audio


class Voice:
    def __init__(self, models: Path) -> None:
        from kokoro_onnx import Kokoro

        self.k = Kokoro(str(models / "kokoro-v1.0.int8.onnx"), str(models / "voices-v1.0.bin"))

    def say(self, text: str, path: Path) -> float:
        import numpy as np
        import soundfile as sf

        samples, rate = self.k.create(speakable(text), voice=VOICE, speed=1.0, lang="en-us")
        samples = np.asarray(samples, dtype="float32")
        sf.write(str(path), samples, rate, subtype="PCM_16")
        return len(samples) / rate


def speakable(text: str) -> str:
    """Small fixes so the voice reads terms the way people say them."""
    fixes = {
        "FinOps": "Fin Ops",
        "AIB-C01": "A I B C zero one",
        "LLM": "L L M",
        "LLMs": "L L Ms",
        "RAG": "rag",
        "TCO": "T C O",
        "ROI": "R O I",
        "KPI": "K P I",
        "KPIs": "K P Is",
        "CoE": "C O E",
        "CAF": "caff",
        "GPU": "G P U",
        "GPUs": "G P Us",
        "SaaS": "sass",
        "ITAM": "I T A M",
        "ITFM": "I T F M",
        "ITSM": "I T S M",
        "PTU": "P T U",
        "p95": "p ninety five",
        "EC2": "E C 2",
        "AWS": "A W S",
        "API": "A P I",
        "APIs": "A P Is",
        "IPv4": "I P v4",
        "vs": "versus",
    }
    codes = {"FIN": "Fin", "AIF": "A I F", "ECO": "Eco", "AIS": "A I S", "MST": "M S T"}
    text = re.sub(r"\b(FIN|AIF|ECO|AIS|MST) (\d)0(\d)\b", lambda m: f"{codes[m.group(1)]} {m.group(2)} oh {m.group(3)}", text)
    for word, said in fixes.items():
        text = re.sub(rf"(?<![\w-]){re.escape(word)}(?![\w-])", said, text)
    return text


def silence(path: Path, seconds: float, rate: int = 24000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))


# ---------------------------------------------------------------- build one lesson


def lesson_meta(content: dict, lesson_id: str) -> tuple[dict, str | None]:
    for track in content["tracks"]:
        for i, lesson in enumerate(track["lessons"]):
            if lesson["id"] == lesson_id:
                nxt = track["lessons"][i + 1]["title"] if i + 1 < len(track["lessons"]) else None
                return {"code": track["code"], "track": track["title"], "n": i + 1, "title": lesson["title"], "minutes": lesson["minutes"], "objectives": lesson.get("objectives", [])}, nxt
    raise SystemExit(f"no lesson {lesson_id}")


def beats(scenes: list[Scene], meta: dict, nxt: str | None):
    """Yield (image_factory, narration or None, pause seconds, transcript paragraph key)."""
    for si, sc in enumerate(scenes):
        k = sc.kind
        if k == "title":
            img = draw_title(meta, sc.args[0] if sc.args else "")
            for line in sc.intro:
                yield img, line, 0, si
        elif k == "big":
            main, sub = sc.args[0], (sc.args[1] if len(sc.args) > 1 else "")
            lines = sc.intro + [i.say for i in sc.items if i.say] + sc.outro
            for li, line in enumerate(lines):
                yield draw_big(meta, main, sub, shown=li > 0 or len(lines) == 1), line, 0, si
        elif k in ("points", "recap"):
            heading = sc.args[0] if sc.args else ""
            recap = k == "recap"
            for line in sc.intro:
                yield draw_points(meta, heading, sc.items, 0, -1, recap), line, 0, si
            for i, item in enumerate(sc.items):
                yield draw_points(meta, heading, sc.items, i + 1, i, recap), item.say or item.text, 0, si
            for line in sc.outro:
                yield draw_points(meta, heading, sc.items, len(sc.items), -1, recap), line, 0, si
        elif k == "flow":
            heading = sc.args[0] if sc.args else ""
            for line in sc.intro:
                yield draw_flow(meta, heading, sc.items, 0, -1), line, 0, si
            for i, item in enumerate(sc.items):
                yield draw_flow(meta, heading, sc.items, i + 1, i), item.say or item.text.replace("/", ","), 0, si
            for line in sc.outro:
                yield draw_flow(meta, heading, sc.items, len(sc.items), -1), line, 0, si
        elif k == "compare":
            heading, left, right = (sc.args + ["", "", ""])[:3]
            for line in sc.intro:
                yield draw_compare(meta, heading, left, right, sc.items, 0, -1), line, 0, si
            for i, item in enumerate(sc.items):
                yield draw_compare(meta, heading, left, right, sc.items, i + 1, i), item.say or item.text, 0, si
            for line in sc.outro:
                yield draw_compare(meta, heading, left, right, sc.items, len(sc.items), -1), line, 0, si
        elif k == "check":
            q = sc.args[0]
            asked = sc.intro or ["Here's a quick check. Pause the video if you need more time."]
            for line in asked:
                yield draw_check(meta, q, sc.items, False), line, 0, si
            for c in (3, 2, 1):
                yield draw_check(meta, q, sc.items, False, c), None, THINK / 3, None
            for line in sc.answer:
                yield draw_check(meta, q, sc.items, True), line, 0, si
        else:
            raise SystemExit(f"unknown scene kind {k}")
    end_line = f"That's the video. Next, read the lesson and take the quiz. Up next: {nxt}." if nxt else "That's the video. Next, read the lesson and take the quiz. You've reached the end of this course."
    yield draw_end(meta, nxt), end_line, 0, "end"


def vtt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def caption_chunks(text: str, start: float, dur: float, limit: int = 84):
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


def build(lesson_id: str, voice: Voice, content: dict) -> list[str]:
    script = (SCRIPTS / f"{lesson_id}.txt").read_text("utf-8")
    scenes = parse(script)
    meta, nxt = lesson_meta(content, lesson_id)
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        plan = list(beats(scenes, meta, nxt))
        segments = []  # (image path, seconds)
        audio_files = []
        cues = []
        paragraphs: dict = {}
        t = 0.0
        last_scene = None
        for i, (img, line, pause, key) in enumerate(plan):
            if key != last_scene and i > 0 and line is not None:
                gap_path = tmp / f"g{i:04d}.wav"
                silence(gap_path, SCENE_GAP)
                audio_files.append(gap_path)
                segments.append([segments[-1][0], SCENE_GAP])
                t += SCENE_GAP
            if line is not None:
                last_scene = key
            png = tmp / f"f{i:04d}.png"
            img.save(png, optimize=False)
            wav = tmp / f"a{i:04d}.wav"
            if line is None:
                silence(wav, pause)
                dur = pause
            else:
                dur = voice.say(line, wav) + GAP
                with wave.open(str(wav), "rb") as src:
                    rate = src.getframerate()
                    frames = src.readframes(src.getnframes())
                with wave.open(str(wav), "wb") as dst:
                    dst.setnchannels(1)
                    dst.setsampwidth(2)
                    dst.setframerate(rate)
                    dst.writeframes(frames + b"\x00\x00" * int(rate * GAP))
                cues.extend(caption_chunks(line, t, dur - GAP))
                if key != "end":
                    paragraphs.setdefault(key, []).append(line)
            audio_files.append(wav)
            segments.append([png, dur])
            t += dur
        # images
        concat = tmp / "frames.txt"
        with concat.open("w") as fh:
            for png, dur in segments:
                fh.write(f"file '{png}'\nduration {dur:.3f}\n")
            fh.write(f"file '{segments[-1][0]}'\n")
        # audio
        alist = tmp / "audio.txt"
        alist.write_text("".join(f"file '{a}'\n" for a in audio_files))
        audio = tmp / "voice.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(alist), "-c", "copy", str(audio)], check=True)
        mp4 = OUT / f"{lesson_id}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat),
                "-i", str(audio),
                "-vf", "fps=12,format=yuv420p",
                "-c:v", "libx264", "-preset", "slow", "-tune", "stillimage", "-crf", "30", "-g", "240",
                "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-c:a", "aac", "-b:a", "56k", "-ac", "1", "-ar", "24000",
                "-movflags", "+faststart", "-shortest",
                str(mp4),
            ],
            check=True,
        )
    vtt = ["WEBVTT", ""]
    for n, (a, b, text) in enumerate(cues, 1):
        vtt += [str(n), f"{vtt_time(a)} --> {vtt_time(b)}", text, ""]
    (OUT / f"{lesson_id}.vtt").write_text("\n".join(vtt), "utf-8")
    transcript = [" ".join(v) for k, v in paragraphs.items()]
    (OUT / f"{lesson_id}.json").write_text(json.dumps({"transcript": transcript, "seconds": round(t, 1)}, ensure_ascii=False, indent=1), "utf-8")
    size = mp4.stat().st_size / 1e6
    print(f"{lesson_id}: {t / 60:.1f} min, {size:.1f} MB", flush=True)
    return transcript


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--models", type=Path, required=True, help="folder with the Kokoro model files")
    ap.add_argument("--preview", action="store_true", help="only write one frame per scene to /tmp/preview")
    args = ap.parse_args()
    content = json.loads(CONTENT.read_text("utf-8"))
    ids = sorted(p.stem for p in SCRIPTS.glob("*.txt")) if args.all else args.ids
    if args.preview:
        out = Path("/tmp/preview")
        out.mkdir(exist_ok=True)
        for lid in ids:
            meta, nxt = lesson_meta(content, lid)
            seen = set()
            for i, (img, line, pause, key) in enumerate(beats(parse((SCRIPTS / f"{lid}.txt").read_text()), meta, nxt)):
                img.save(out / f"{lid}_{i:03d}.png")
            print(lid, "preview frames written")
        return
    voice = Voice(args.models)
    for lid in ids:
        build(lid, voice, content)

if __name__ == "__main__":
    sys.exit(main())
