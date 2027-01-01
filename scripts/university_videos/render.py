"""Render the narrated lesson videos for Ali Hashmi Personal University.

Each lesson has a script in scripts/university_videos/scripts/<id>.txt. This
tool voices it, lays the scenes out on a timeline, draws every frame with the
HTML motion engine in scripts/university_videos/engine/ (isometric
illustrations, kinetic charts, case files with sources) in headless Chromium,
and mixes voice, an original ambient music bed and light sound design.

Voice: Kokoro (open source, Apache 2.0) running offline, voice af_heart, so no
paid service is used. Fonts: Inter, Fraunces, JetBrains Mono (SIL OFL).
Icons: Lucide (ISC). Music and sound effects are synthesized here.

Setup:
    pip install playwright kokoro-onnx soundfile numpy
    put kokoro-v1.0.onnx and voices-v1.0.bin (kokoro-onnx releases) in --models
    point --chrome at a Chromium binary if Playwright's own is not installed

Usage:
    python scripts/university_videos/render.py o2            render one lesson
    python scripts/university_videos/render.py --all         render every lesson
    python scripts/university_videos/render.py --frames o2 12.5 40   stills for review
    python scripts/university_videos/render.py --check       parse every script

Outputs go to university/videos/: <id>.mp4, <id>.vtt, <id>.jpg, <id>.json.

Script format (one scene per "==" header, attributes as key="value"):
    == case company="Snap" year="2017" kind="SEC filing" stat="$2,000,000,000" chapter="Inside real companies"
    > narration said before the items
    - item label | optional detail | key=value :: narration said as the item appears
    o wrong option / * right option / ! explanation :: narration   (check scenes)
    // comment
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "scripts"
ENGINE = HERE / "engine" / "engine.html"
CONTENT = ROOT / "university" / "content" / "university.json"
OUT = ROOT / "university" / "videos"
CACHE = Path.home() / ".cache" / "university-tts"

W, H, FPS = 1280, 720, 30
VOICE, SPEED = "af_heart", 1.06
SR = 24000
LEAD, GAP, TAIL, THINK = 0.45, 0.2, 0.4, 4.0
# "// pace: slow" in a script: a calmer voice and longer pauses so each picture can sink in
SLOW = {"speed": 0.95, "lead": 0.7, "gap": 0.55, "tail": 1.3}


def is_slow(text: str) -> bool:
    return bool(re.search(r"^//\s*pace:\s*slow", text, re.M))

# ---------------------------------------------------------------- script parsing

ATTR = re.compile(r"""(\w+)=("([^"]*)"|'([^']*)'|\S+)""")


def _val(raw: str, q1: str, q2: str) -> str:
    return q1 if raw.startswith('"') else q2 if raw.startswith("'") else raw


@dataclass
class Line:
    text: str
    item: int | None = None
    role: str = "pre"  # pre, item, after, ask, explain
    t: float = 0.0
    dur: float = 0.0
    wav: np.ndarray | None = None


@dataclass
class Scene:
    type: str
    data: dict
    items: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    start: float = 0.0
    end: float = 0.0
    marks: dict = field(default_factory=dict)


def parse_item(left: str, split: bool = False) -> dict:
    parts = [p.strip() for p in left.split(" | ")]
    it: dict = {"label": parts[0]}
    if split and it["label"][:2] in ("L:", "R:"):
        it["side"], it["label"] = it["label"][0], it["label"][2:].strip()
    for p in parts[1:]:
        kv = ATTR.findall(p)
        if kv and re.fullmatch(r"""(\s*\w+=("[^"]*"|'[^']*'|\S+))+\s*""", p):
            for k, raw, q1, q2 in kv:
                it[k] = _val(raw, q1, q2)
        elif "detail" not in it:
            it["detail"] = p
    return it


def parse(text: str) -> list[Scene]:
    scenes: list[Scene] = []
    cur: Scene | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        if line.startswith("=="):
            head = line[2:].strip()
            typ, _, rest = head.partition(" ")
            data = {k: _val(v, q1, q2) for k, v, q1, q2 in ATTR.findall(rest)}
            cur = Scene(typ, data)
            if typ == "check":
                cur.data.setdefault("options", [])
            scenes.append(cur)
            continue
        if cur is None:
            raise ValueError(f"line {n}: text before the first scene")
        tag, body = line[:1], line[1:].strip()
        if tag == ">":
            role = "ask" if cur.type == "check" else ("after" if cur.items else "pre")
            cur.lines.append(Line(body, None, role))
        elif tag == "-":
            left, *rest = re.split(r"\s+::(?:\s+|$)", body, maxsplit=1)
            narr = rest[0] if rest else ""
            it = parse_item(left, cur.type == "split")
            cur.items.append(it)
            cur.lines.append(Line(narr.strip(), len(cur.items) - 1, "item"))
        elif tag in ("o", "*") and cur.type == "check":
            if tag == "*":
                cur.data["answer"] = len(cur.data["options"])
            cur.data["options"].append(body)
        elif tag == "!" and cur.type == "check":
            shown, *rest = re.split(r"\s+::(?:\s+|$)", body, maxsplit=1)
            narr = rest[0] if rest else ""
            cur.data["explain"] = shown.strip()
            cur.lines.append(Line((narr or shown).strip(), None, "explain"))
        else:
            raise ValueError(f"line {n}: cannot read {line[:40]!r}")
    return scenes


# ---------------------------------------------------------------- speech text

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words_int(n: int) -> str:
    if n < 0:
        return "minus " + words_int(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words_int(n % 100))
    for size, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= size:
            return words_int(n // size) + " " + name + ("" if n % size == 0 else " " + words_int(n % size))
    return str(n)


def words_num(s: str) -> str:
    s = s.replace(",", "")
    if "." in s:
        a, b = s.split(".", 1)
        return words_int(int(a or 0)) + " point " + " ".join(ONES[int(c)] for c in b)
    return words_int(int(s))


def year_words(y: int) -> str:
    if 2000 <= y <= 2009:
        return words_int(y)
    return words_int(y // 100) + " " + (("oh " + ONES[y % 100]) if y % 100 < 10 else words_int(y % 100))


SAY = [
    (r"\bFinOps\b", "fin ops"), (r"\bGreenOps\b", "green ops"), (r"\bDevOps\b", "dev ops"), (r"\bFOCUS\b", "focus"),
    (r"\bAWS\b", "A W S"), (r"\bGPUs\b", "G P Us"), (r"\bGPU\b", "G P U"), (r"\bLLMs\b", "L L Ms"), (r"\bLLM\b", "L L M"),
    (r"\bSaaS\b", "sass"), (r"\bEC2\b", "E C 2"), (r"\bS3\b", "S 3"), (r"\bTCO\b", "T C O"), (r"\bROI\b", "R O I"),
    (r"\bKPIs?\b", lambda m: "K P I" + ("s" if m.group(0).endswith("s") else "")), (r"\bDAU\b", "daily active user"),
    (r"\bAPIs\b", "A P Is"), (r"\bAPI\b", "A P I"), (r"\bPII\b", "P I I"), (r"\bCFO\b", "C F O"), (r"\bCTO\b", "C T O"), (r"\bCEO\b", "C E O"),
    (r"\bSEC\b", "S E C"), (r"\bIPO\b", "I P O"), (r"\bRIs\b", "R Is"), (r"\bCUR\b", "C U R"), (r"\bCPU\b", "C P U"), (r"\bvCPU\b", "v C P U"),
    (r"\bAI\b", "A I"), (r"\bML\b", "M L"), (r"\bQ([1-4])\b", r"Q \1"), (r"\bPUE\b", "P U E"), (r"\bkWh\b", "kilowatt hours"),
    (r"\bPB\b", "petabytes"), (r"\bTB\b", "terabytes"), (r"\bGB\b", "gigabytes"), (r"\bNetflix's\b", "Netflix's"), (r"\bp95\b", "P ninety five"),
    (r"\bGPT-4o\b", "G P T four o"), (r"\bGPT-(\d)", r"G P T \1"), (r"\bGPT\b", "G P T"), (r"\bIPv4\b", "I P v four"), (r"\bbps\b", "basis points"),
    (r"\bvs\.?\b", "versus"), (r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"&", " and "),
]


NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"


def spoken(text: str) -> str:
    t = text.replace("*", "")
    for pat, rep in SAY:
        t = re.sub(pat, rep, t)
    t = re.sub(r"\b(19|20)(\d\d)\b(?![,.]?\d)", lambda m: year_words(int(m.group(0))), t)

    def money(m):
        num, scale = m.group(1), (m.group(2) or "").strip()
        scale = {"K": "thousand", "k": "thousand", "M": "million", "B": "billion", "bn": "billion"}.get(scale, scale)
        if "." in num and not scale:
            a, b = num.replace(",", "").split(".")
            cents = int(b[:2].ljust(2, "0"))
            return f"{words_int(int(a or 0))} dollars and {words_int(cents)} cents" if int(a or 0) else f"{words_int(cents)} cents"
        return f"{words_num(num)} {scale + ' ' if scale else ''}dollars"
    t = re.sub(r"\$(" + NUM + r")(?:\s?(thousand|million|billion|trillion|bn|[KMB])\b)?", money, t)
    t = re.sub(r"(" + NUM + r")\s?%", lambda m: words_num(m.group(1)) + " percent", t)
    t = re.sub(r"\b(" + NUM + r")x\b", lambda m: words_num(m.group(1)) + " times", t)
    t = re.sub(r"(?<![\w.])(" + NUM + r")", lambda m: words_num(m.group(1)), t)
    t = re.sub(r"(?<=[A-Za-z])(\d+)", lambda m: " " + words_num(m.group(1)), t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- voice

_tts = None


def tts(text: str, models: Path, speed: float | None = None) -> np.ndarray:
    speed = speed or SPEED
    global _tts
    say = spoken(text)
    key = hashlib.sha1(f"{VOICE}|{speed}|{say}".encode()).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{key}.npy"
    if path.exists():
        return np.load(path)
    if _tts is None:
        from kokoro_onnx import Kokoro
        _tts = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    audio, sr = _tts.create(say, voice=VOICE, speed=speed, lang="en-us")
    audio = np.asarray(audio, dtype=np.float32)
    env = np.abs(audio) > 0.01
    if env.any():
        a, b = np.argmax(env), len(env) - np.argmax(env[::-1])
        audio = audio[max(0, a - int(0.03 * SR)): min(len(audio), b + int(0.06 * SR))]
    np.save(path, audio)
    return audio


# ---------------------------------------------------------------- timeline

def lesson_meta(lesson_id: str) -> dict:
    data = json.loads(CONTENT.read_text("utf-8"))
    flat = [(t, l) for t in data["tracks"] for l in t["lessons"]]
    for i, (track, lesson) in enumerate(flat):
        if lesson["id"] == lesson_id:
            n = track["lessons"].index(lesson) + 1
            nxt = flat[i + 1][1]["title"] if i + 1 < len(flat) else ""
            return {"id": lesson_id, "code": track["code"], "course": track["title"], "color": track.get("color", "#2f6fed"),
                    "title": lesson["title"], "n": n, "of": len(track["lessons"]), "next": nxt}
    raise KeyError(lesson_id)


def build_timeline(lesson_id: str, models: Path, silent: bool = False) -> tuple[dict, list[Scene]]:
    text = (SCRIPTS / f"{lesson_id}.txt").read_text("utf-8")
    scenes = parse(text)
    meta = lesson_meta(lesson_id)
    slow = is_slow(text)
    lead, gap, tail, speed = (SLOW["lead"], SLOW["gap"], SLOW["tail"], SLOW["speed"]) if slow else (LEAD, GAP, TAIL, SPEED)
    t = 0.35
    for sc in scenes:
        sc.start = t
        t += 0.3 if sc.type == "hook" else lead
        last_beat = t
        for ln in sc.lines:
            if ln.role == "explain":
                sc.marks["ask"] = t - gap + 0.1
                t += float(sc.data.get("think", THINK))
                sc.marks["reveal"] = t
                t += 0.5
            if ln.text:
                ln.wav = np.zeros(int(SR * 0.6 * max(1, len(ln.text) / 18)), np.float32) if silent else tts(ln.text, models, speed)
                ln.dur = len(ln.wav) / SR
            ln.t = t
            if ln.item is not None:
                sc.items[ln.item]["t"] = round(t, 3)
                last_beat = t
            if ln.role == "after" and "after" not in sc.marks:
                sc.marks["after"] = t
            t += ln.dur + (gap if ln.text else 0.75)
            if ln.text and ln.text.rstrip()[-1:] in ".?!":
                t += 0.08
        if sc.type == "title":
            t = max(t, sc.start + 4.2)
        if sc.type == "outro":
            t = max(t, sc.start + 4.5)
        sc.end = t + (tail if sc.type in ("term", "mindmap", "roadmap", "iso", "formula", "case") else (tail + lead) / 2 if slow else tail)
        t = sc.end
    duration = scenes[-1].end + 0.5
    chapters, last = [], None
    for sc in scenes:
        title = sc.data.get("chapter")
        if title and title != last:
            chapters.append({"t": round(sc.start, 2), "title": title})
            last = title
    tl = {"meta": meta, "duration": round(duration, 3), "fps": FPS, "chapters": chapters, "scenes": []}
    for sc in scenes:
        d = dict(sc.data)
        if sc.type == "case" and d.get("url") and not d.get("domain"):
            d["domain"] = re.sub(r"^https?://(www\.)?", "", d["url"]).split("/")[0]
        if sc.type == "outro" and "next" not in d:
            d["next"] = meta["next"]
        tl["scenes"].append({"type": sc.type, "start": round(sc.start, 3), "end": round(sc.end, 3), "data": d, "items": sc.items, "marks": sc.marks})
    return tl, scenes


# ---------------------------------------------------------------- audio

def synth_music(seconds: float, seed: int, sr: int = 48000) -> np.ndarray:
    """An original, quiet ambient bed: slow pads on a four chord loop, a soft sub and a few bell notes."""
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    out = np.zeros((2, n), np.float32)
    prog = [[50, 57, 62, 65, 69], [46, 53, 58, 62, 65], [43, 50, 55, 58, 62], [45, 52, 57, 60, 64]]  # Dm9, Bb, Gm, Am
    key_shift = [0, 2, -2, 3][seed % 4]
    bar = 8.0
    f = lambda m: 440.0 * 2 ** ((m + key_shift - 69) / 12)
    for ci in range(int(seconds / bar) + 2):
        chord = prog[ci % 4]
        a = int(max(0, (ci * bar - 2.0)) * sr)
        b = min(n, int((ci * bar + bar + 2.5) * sr))
        if a >= n:
            break
        tt = t[a:b] - (ci * bar - 2.0)
        env = np.clip(tt / 2.5, 0, 1) * np.clip((bar + 4.5 - tt) / 2.5, 0, 1)
        env = env * env * (3 - 2 * env)
        for j, m in enumerate(chord):
            fr = f(m)
            for side, det in ((0, -0.18), (1, 0.18)):
                ph = rng.uniform(0, 2 * np.pi)
                w = np.sin(2 * np.pi * (fr + det) * tt + ph) + 0.18 * np.sin(2 * np.pi * 2 * (fr + det) * tt + ph) + 0.06 * np.sin(2 * np.pi * 3 * fr * tt)
                out[side, a:b] += (0.05 if j else 0.07) * env * w
        sub = f(chord[0] - 12)
        out[:, a:b] += 0.06 * env * np.sin(2 * np.pi * sub * tt)
        for k in range(2):
            st = int((ci * bar + 1.0 + k * 4.0 + rng.uniform(0, 0.6)) * sr)
            if st >= n:
                continue
            L = min(n - st, int(3.2 * sr))
            bt = np.arange(L) / sr
            note = f(chord[rng.integers(1, len(chord))] + 12)
            bell = (np.sin(2 * np.pi * note * bt) + 0.3 * np.sin(2 * np.pi * note * 2.01 * bt)) * np.exp(-bt * 1.6) * 0.045
            out[k % 2, st:st + L] += bell
            out[1 - k % 2, st:st + L] += bell * 0.6
    # gentle low-pass and a long synthetic reverb
    out = np.stack([_lowpass(out[c], 2600, sr) for c in range(2)])
    ir_len = int(2.8 * sr)
    ir = rng.standard_normal((2, ir_len)).astype(np.float32) * np.exp(-np.arange(ir_len) / sr * 2.2)
    ir[:, : int(0.02 * sr)] *= np.linspace(0, 1, int(0.02 * sr))
    wet = np.stack([_fftconv(out[c], ir[c])[:n] for c in range(2)])
    wet /= (np.max(np.abs(wet)) + 1e-9)
    dry = out / (np.max(np.abs(out)) + 1e-9)
    mix = 0.55 * dry + 0.45 * wet
    fade = np.clip(t / 3.0, 0, 1) * np.clip((seconds - t) / 3.5, 0, 1)
    return (mix * fade * 0.5).astype(np.float32)


def _lowpass(x: np.ndarray, fc: float, sr: int = 48000) -> np.ndarray:
    n = 1 << int(math.ceil(math.log2(len(x) + 1)))
    X = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1 / sr)
    X /= np.sqrt(1 + (f / fc) ** 4)
    return np.fft.irfft(X, n)[: len(x)].astype(np.float32)


def _fftconv(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = 1 << int(math.ceil(math.log2(len(a) + len(b))))
    return np.fft.irfft(np.fft.rfft(a, n) * np.fft.rfft(b, n), n)[: len(a) + len(b) - 1].astype(np.float32)


def sfx_track(tl: dict, sr: int = 48000) -> np.ndarray:
    n = int(tl["duration"] * sr)
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(7)

    def put(at, sig):
        i = int(at * sr)
        if 0 <= i < n:
            L = min(len(sig), n - i)
            out[i:i + L] += sig[:L]

    def whoosh(d=0.55, g=0.12):
        L = int(d * sr); x = rng.standard_normal(L).astype(np.float32)
        tt = np.arange(L) / L
        # sweep a resonant band by mixing differently smoothed noise
        lo = _lowpass(x, 700, sr); hi = x - _lowpass(x, 2600, sr)
        sig = (lo * (1 - tt) + hi * tt) * np.sin(np.pi * tt) ** 1.6
        return g * sig / (np.max(np.abs(sig)) + 1e-9)

    def tick(fr=1250, d=0.06, g=0.08):
        L = int(d * sr); tt = np.arange(L) / sr
        return g * np.sin(2 * np.pi * fr * tt) * np.exp(-tt * 70)

    def chime(g=0.12):
        L = int(1.2 * sr); tt = np.arange(L) / sr
        s = np.zeros(L, np.float32)
        for k, fr in enumerate((880.0, 1318.5)):
            st = int(k * 0.11 * sr)
            s[st:] += (np.sin(2 * np.pi * fr * tt[: L - st]) * np.exp(-tt[: L - st] * 4.5)).astype(np.float32)
        return g * s

    wh = whoosh()
    for i, sc in enumerate(tl["scenes"]):
        if i:
            put(sc["start"] - 0.18, wh)
        if sc["type"] in ("case", "cards", "flow", "recap", "split", "formula"):
            for it in sc["items"]:
                if "t" in it:
                    put(it["t"] - 0.02, tick(1100 + 90 * (hash(it["label"]) % 4), g=0.045))
        if sc["type"] == "check" and sc["marks"].get("reveal"):
            a, r = sc["marks"]["ask"], sc["marks"]["reveal"]
            k = a
            while k < r - 0.5:
                put(k, tick(900, 0.05, 0.05)); k += 1.0
            put(r, chime())
        if sc["type"] == "hook":
            L = int(2.5 * sr); tt = np.arange(L) / sr
            put(sc["start"] + 0.2, (0.16 * np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 1.8)).astype(np.float32))
    return out


def write_wav(path: Path, x: np.ndarray, sr: int):
    import soundfile as sf
    sf.write(str(path), x.T if x.ndim == 2 else x, sr, subtype="PCM_16")


def mix_audio(tl: dict, scenes: list[Scene], work: Path, seed: int) -> Path:
    n = int(tl["duration"] * SR)
    voice = np.zeros(n, np.float32)
    for sc in scenes:
        for ln in sc.lines:
            if ln.wav is not None:
                i = int(ln.t * SR)
                L = min(len(ln.wav), n - i)
                voice[i:i + L] += ln.wav[:L]
    write_wav(work / "voice.wav", voice, SR)
    write_wav(work / "music.wav", synth_music(tl["duration"], seed), 48000)
    write_wav(work / "sfx.wav", sfx_track(tl), 48000)
    out = work / "audio.m4a"
    fc = ("[0:a]aresample=48000,highpass=f=75,equalizer=f=200:t=q:w=1.2:g=1.5,equalizer=f=3600:t=q:w=1.5:g=2.2,"
          "deesser=i=0.35,acompressor=threshold=-20dB:ratio=2.6:attack=6:release=90:makeup=3dB,pan=stereo|c0=c0|c1=c0,asplit=2[v][vsc];"
          "[1:a]volume=-17dB[m];[m][vsc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=600[md];"
          "[2:a]pan=stereo|c0=c0|c1=c0,volume=-2dB[fx];"
          "[v][md][fx]amix=inputs=3:normalize=0,pan=mono|c0=0.5*c0+0.5*c1,loudnorm=I=-16:TP=-2.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(work / "voice.wav"), "-i", str(work / "music.wav"), "-i", str(work / "sfx.wav"),
                    "-filter_complex", fc, "-map", "[a]", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-ar", "48000", str(out)], check=True)
    return out


# ---------------------------------------------------------------- frames

ARGS = ["--no-sandbox", "--disable-setuid-sandbox", "--no-zygote", "--disable-gpu", "--disable-gpu-compositing",
        "--font-render-hinting=none", "--hide-scrollbars", "--mute-audio", "--allow-file-access-from-files"]


def chrome_path(arg: str | None) -> str | None:
    for p in [arg, "/tmp/chromium", str(Path.home() / "chromium" / "chrome-bin")]:
        if p and Path(p).exists():
            return p
    return None


async def _open(pw, tl, chrome):
    b = await pw.chromium.launch(executable_path=chrome, args=ARGS) if chrome else await pw.chromium.launch(args=ARGS)
    page = await b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
    await page.goto(ENGINE.as_uri())
    await page.evaluate("tl => window.__load(tl)", tl)
    await page.wait_for_timeout(150)
    cdp = await page.context.new_cdp_session(page)
    return b, page, cdp


async def _segment(pw, tl, chrome, frames: range, path: Path, q: int):
    b, page, cdp = await _open(pw, tl, chrome)
    enc = await asyncio.create_subprocess_exec("ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                                               "-c:v", "libx264", "-preset", "slow", "-crf", "28", "-tune", "animation", "-pix_fmt", "yuv420p", "-g", str(FPS * 4), str(path),
                                               stdin=asyncio.subprocess.PIPE)
    for f in frames:
        await page.evaluate(f"window.__render({f / FPS:.5f})")
        r = await cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": q, "optimizeForSpeed": True})
        enc.stdin.write(base64.b64decode(r["data"]))
        await enc.stdin.drain()
    enc.stdin.close()
    await enc.wait()
    await b.close()


async def render_frames(tl: dict, work: Path, chrome: str | None, workers: int) -> Path:
    from playwright.async_api import async_playwright
    total = int(math.ceil(tl["duration"] * FPS))
    step = int(math.ceil(total / workers))
    segs = [work / f"seg{i}.mp4" for i in range(workers)]
    async with async_playwright() as pw:
        await asyncio.gather(*[_segment(pw, tl, chrome, range(i * step, min(total, (i + 1) * step)), segs[i], 93) for i in range(workers) if i * step < total])
    lst = work / "segs.txt"
    lst.write_text("".join(f"file '{s}'\n" for s in segs if s.exists()))
    video = work / "video.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)], check=True)
    return video


async def stills(tl: dict, times: list[float], out_dir: Path, chrome: str | None) -> list[Path]:
    from playwright.async_api import async_playwright
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    async with async_playwright() as pw:
        b, page, cdp = await _open(pw, tl, chrome)
        for t in times:
            await page.evaluate(f"window.__render({t:.4f})")
            p = out_dir / f"{tl['meta']['id']}_{t:06.2f}.jpg"
            r = await cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 88})
            p.write_bytes(base64.b64decode(r["data"]))
            paths.append(p)
        await b.close()
    return paths


# ---------------------------------------------------------------- captions and metadata

def vtt_time(s: float) -> str:
    h, rem = divmod(max(0.0, s), 3600)
    m, sec = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{sec:06.3f}"


def chunks(text: str, limit: int = 84) -> list[str]:
    words, out, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > limit and cur:
            out.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
        if cur.endswith((".", "?", "!")) and len(cur) > limit * 0.55:
            out.append(cur); cur = ""
    if cur:
        out.append(cur)
    return out


def write_vtt(scenes: list[Scene], path: Path):
    cues = ["WEBVTT", ""]
    k = 1
    for sc in scenes:
        for ln in sc.lines:
            if not ln.text:
                continue
            parts = chunks(ln.text.replace("*", ""))
            total = sum(len(p) for p in parts)
            t = ln.t
            for p in parts:
                d = ln.dur * len(p) / total
                cues += [str(k), f"{vtt_time(t)} --> {vtt_time(t + d)}", p, ""]
                t += d; k += 1
    path.write_text("\n".join(cues), "utf-8")


def write_meta(tl: dict, scenes: list[Scene], path: Path):
    transcript = [" ".join(ln.text.replace("*", "") for ln in sc.lines if ln.text) for sc in scenes]
    takeaways = [it["label"].replace("*", "") for sc in scenes if sc.type == "recap" for it in sc.items]
    cases = []
    for sc in scenes:
        if sc.type == "case":
            d = sc.data
            cases.append({"company": d.get("company", ""), "year": d.get("year", ""), "kind": d.get("kind", ""), "headline": d.get("headline", "").replace("*", ""),
                          "facts": [it["label"].replace("*", "") for it in sc.items], "source": d.get("source", ""), "url": d.get("url", ""), "t": round(sc.start, 2)})
    clean = lambda x: (x or "").replace("*", "")
    terms = [{"term": clean(sc.data.get("term")), "sub": clean(sc.data.get("sub")), "icon": sc.data.get("icon", "book-open"),
              "rows": [{"label": it["label"], "text": clean(it.get("detail"))} for it in sc.items], "t": round(sc.start, 2)} for sc in scenes if sc.type == "term"]
    mm = next((sc for sc in scenes if sc.type == "mindmap"), None)
    mindmap = {"center": clean(mm.data.get("center")), "title": clean(mm.data.get("title")),
               "branches": [{"label": clean(it["label"]), "detail": clean(it.get("detail")), "icon": it.get("icon", "circle-dot")} for it in mm.items]} if mm else None
    rm = next((sc for sc in scenes if sc.type == "roadmap"), None)
    roadmap = [{"label": clean(it["label"]), "detail": clean(it.get("detail")), "icon": it.get("icon", "flag")} for it in rm.items] if rm else []
    info = {"transcript": [x for x in transcript if x], "seconds": round(tl["duration"], 1), "chapters": tl["chapters"], "takeaways": takeaways, "cases": cases,
            "terms": terms, "mindmap": mindmap, "roadmap": roadmap, "voice": f"Kokoro {VOICE}", "engine": "premium-v4" if terms or mm else "premium-v3"}
    path.write_text(json.dumps(info, indent=1, ensure_ascii=False), "utf-8")



TYPES = {"hook", "title", "case", "term", "mindmap", "roadmap", "iso", "flow", "bars", "line", "layers", "donut", "split", "formula", "stat", "cards", "quote", "check", "recap", "outro"}
ART = {"platform", "box", "server", "db", "gpu", "coins", "building", "cloud", "person", "monitor", "tokens", "invoice", "turbine", "tree", "bucket", "lock", "chip"}


def lint(lesson_id: str) -> list[str]:
    """Catch script mistakes before a render: unknown scenes, icons or art, missing sources, overlong text."""
    icons_js = (HERE / "engine" / "icons.js").read_text("utf-8")
    icons = set(json.loads(icons_js[icons_js.index("=") + 1: icons_js.rindex(";")]))
    out = []
    try:
        scenes = parse((SCRIPTS / f"{lesson_id}.txt").read_text("utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"cannot parse: {e}"]
    types = [s.type for s in scenes]
    for need in ("hook", "title", "case", "check", "recap", "outro"):
        if need not in types:
            out.append(f"missing a {need} scene")
    if types and types[0] != "hook":
        out.append("the first scene must be the hook")
    for i, s in enumerate(scenes, 1):
        where = f"scene {i} ({s.type})"
        if s.type not in TYPES:
            out.append(f"{where}: unknown scene type")
        for k in ("icon", "kindicon"):
            if s.data.get(k) and s.data[k] not in icons:
                out.append(f"{where}: unknown icon {s.data[k]!r}")
        for it in s.items:
            if it.get("icon") and it["icon"] not in icons:
                out.append(f"{where}: unknown icon {it['icon']!r}")
            if len(it.get("label", "")) > 95:
                out.append(f"{where}: item label over 95 characters: {it['label'][:40]!r}")
            if len(it.get("detail", "")) > 110:
                out.append(f"{where}: item detail over 110 characters")
        if s.data.get("art"):
            for obj in s.data["art"].split(";"):
                name = obj.strip().split("@")[0].split()[0] if obj.strip() else ""
                if name and name not in ART and name != "none":
                    out.append(f"{where}: unknown art object {name!r}")
        if len(s.data.get("title", "").replace("*", "")) > 60:
            out.append(f"{where}: title over 60 characters")
        if s.type == "case":
            for k in ("company", "year", "kind", "headline", "source", "url"):
                if not s.data.get(k):
                    out.append(f"{where}: case needs {k}")
            if not s.data.get("url", "").startswith("https://"):
                out.append(f"{where}: case url must start with https://")
            if len(s.items) > 3:
                out.append(f"{where}: keep case facts to 3")
        if s.type == "check":
            if len(s.data.get("options", [])) != 4 or "answer" not in s.data or not s.data.get("explain"):
                out.append(f"{where}: check needs 4 options, one marked *, and a ! explanation")
        if s.type in ("cards",) and len(s.items) > 4:
            out.append(f"{where}: at most 4 cards")
        if s.type == "flow" and len(s.items) > 5:
            out.append(f"{where}: at most 5 flow steps")
        if s.type in ("bars", "donut") and len(s.items) > 6:
            out.append(f"{where}: at most 6 bars or segments")
        if s.type in ("bars", "donut") and any("value" not in it for it in s.items):
            out.append(f"{where}: every bar or segment needs value=")
        if s.type == "recap" and not (3 <= len(s.items) <= 5):
            out.append(f"{where}: recap needs 3 to 5 items")
        if s.type == "line" and not s.data.get("points"):
            out.append(f"{where}: line needs points=")
        if s.type == "layers" and not (s.data.get("points") and s.data.get("cuts")):
            out.append(f"{where}: layers needs points= and cuts=")
        for ln in s.lines:
            if "\u2014" in ln.text or "\u2013" in ln.text:
                out.append(f"{where}: no dashes in narration")
    words = sum(len(l.text.split()) for s in scenes for l in s.lines)
    slow = is_slow((SCRIPTS / f"{lesson_id}.txt").read_text("utf-8"))
    lo, hi = (600, 1400) if slow else (340, 560)
    if not lo <= words <= hi:
        out.append(f"narration is {words} words, aim for {lo} to {hi}")
    if slow and not {"term", "mindmap", "roadmap"} <= set(types):
        out.append("a slow lesson needs term, mindmap and roadmap scenes")
    return out


# ---------------------------------------------------------------- main

def render(lesson_id: str, models: Path, chrome: str | None, workers: int):
    tl, scenes = build_timeline(lesson_id, models)
    with tempfile.TemporaryDirectory(prefix=f"uv_{lesson_id}_") as tmp:
        work = Path(tmp)
        seed = int(hashlib.sha1(lesson_id.encode()).hexdigest(), 16) % 1000
        audio = mix_audio(tl, scenes, work, seed)
        video = asyncio.run(render_frames(tl, work, chrome, workers))
        OUT.mkdir(parents=True, exist_ok=True)
        mp4 = OUT / f"{lesson_id}.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", str(mp4)], check=True)
        title = next((s for s in tl["scenes"] if s["type"] == "title"), tl["scenes"][0])
        poster = asyncio.run(stills(tl, [title["start"] + min(3.2, title["end"] - title["start"] - 0.2)], work, chrome))[0]
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(poster), "-q:v", "3", str(OUT / f"{lesson_id}.jpg")], check=True)
    write_vtt(scenes, OUT / f"{lesson_id}.vtt")
    write_meta(tl, scenes, OUT / f"{lesson_id}.json")
    print(f"{lesson_id}: {tl['duration']:.1f}s, {mp4.stat().st_size / 1e6:.1f} MB")


def remix(lesson_id: str, models: Path):
    """Rebuild only the sound track and put it under the existing picture (no frames are drawn)."""
    mp4 = OUT / f"{lesson_id}.mp4"
    tl, scenes = build_timeline(lesson_id, models)
    have = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                capture_output=True, text=True, check=True).stdout.strip())
    if abs(have - tl["duration"]) > 0.25:
        raise SystemExit(f"{lesson_id}: timeline is {tl['duration']:.2f}s but the video is {have:.2f}s, render it again instead")
    with tempfile.TemporaryDirectory(prefix=f"uv_{lesson_id}_") as tmp:
        work = Path(tmp)
        seed = int(hashlib.sha1(lesson_id.encode()).hexdigest(), 16) % 1000
        audio = mix_audio(tl, scenes, work, seed)
        tmp_mp4 = work / "out.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp4), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", str(tmp_mp4)], check=True)
        tmp_mp4.replace(mp4)
    print(f"{lesson_id}: new sound, {mp4.stat().st_size / 1e6:.1f} MB")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lessons", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--models", default=next((p for p in [str(Path.home() / "tts"), "/home/user/tts"] if Path(p, "voices-v1.0.bin").exists()), str(Path.home() / "tts")))
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--frames", action="store_true", help="lesson id then times: write stills to /tmp/uv-frames")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--audio-only", action="store_true", help="rebuild the sound track only and keep the existing picture")
    a = ap.parse_args()
    chrome = chrome_path(a.chrome)
    if a.check:
        ids = a.lessons or [p.stem for p in sorted(SCRIPTS.glob("*.txt"))]
        bad = 0
        for lid in ids:
            problems = lint(lid)
            sc = parse((SCRIPTS / f"{lid}.txt").read_text("utf-8"))
            words = sum(len(l.text.split()) for s in sc for l in s.lines)
            print(f"{lid}: {len(sc)} scenes, {words} words, about {words / 2.85 + len(sc) * 1.2:.0f}s" + ("" if not problems else "\n  - " + "\n  - ".join(problems)))
            bad += bool(problems)
        sys.exit(1 if bad else 0)
    if a.frames:
        lid, times = a.lessons[0], [float(x) for x in a.lessons[1:]]
        tl, _ = build_timeline(lid, Path(a.models))
        if not times:
            times = [round(s["start"] + min(2.6, (s["end"] - s["start"]) * 0.85), 2) for s in tl["scenes"]]
        for p in asyncio.run(stills(tl, times, Path("/tmp/uv-frames"), chrome)):
            print(p)
        return
    ids = [p.stem for p in sorted(SCRIPTS.glob("*.txt"))] if a.all else a.lessons
    for lid in ids:
        if a.audio_only:
            remix(lid, Path(a.models))
        else:
            render(lid, Path(a.models), chrome, a.workers)


if __name__ == "__main__":
    main()
