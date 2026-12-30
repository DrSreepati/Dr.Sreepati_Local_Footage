"""Bengali slideshow video: slides + stock clips + narration + subtitles. (v3)

v3: AUTO STOCK FOOTAGE. The workflow input stock_keywords can FILL EMPTY
    NUMBERED SLOTS with clips downloaded from Pexels/Pixabay at render
    time, so nothing has to be uploaded to the repo:

      stock_keywords: "02: Ganga river, 05: temple bells"

    Rule: LOCAL FILES ALWAYS WIN. If data/slides/ already has a file for
    slot 04, the keyword "04: ..." is skipped. Only empty slots fetch.
    Each entry is "slot number: search keyword"; Pexels is tried first
    (new /v1/videos/ API path), Pixabay is the fallback. Downloaded clips
    land in data/slides/ as NN.mp4 and are credited in
    out/bangla-video/stock-credits.txt (paste those lines into your
    YouTube description - Pexels/Pixabay do not require it, but it is
    good practice). No keyword input = exactly the v2 behaviour.

v2: data/slides/ accepts mixed media next to the slide images:
    images (.png/.jpg/.jpeg/.webp) get the Ken Burns zoom, video clips
    (.mp4/.mov/.webm/.mkv) are shown as moving footage - trimmed to
    their slot if too long, freeze-frame padded if too short, always
    muted (the narration is the audio track). Name files so the sort
    order is the on-screen order: 01.png, 02.mp4, 03.png, ... (unique,
    zero-padded numbers).

One workflow run produces the finished video:

  1. Fills empty slide slots from stock_keywords (if given).
  2. Narrates data/bangla-narration.txt with ONE Gemini voice by calling
     bangla_narrate.py v3 (audio, SRT, paragraph timings, full WAV).
  3. Reads slides from data/slides/ (images + clips, sorted by name).
  4. Syncs slides to the narration:
       - a paragraph that is just [[4]] in bangla-narration.txt means
         "slide 4 appears HERE" (it is never narrated);
       - slides without a marker are interpolated evenly between the
         marked ones, so every slide still gets a sensible slot.
  5. Renders each slide for its slot (Ken Burns for images, motion for
     clips), letterboxed to 1920x1080 25fps, concatenates, muxes the
     narration, and burns the Bengali subtitles when BURN_SUBS=true.

Outputs, in out/bangla-video/:
  bangla-slideshow-<Voice>.mp4   finished video
  narration.srt                   subtitles (separate copy)
  slides.txt                      which slide starts at which time
  stock-credits.txt               sources of the auto-downloaded clips
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bangla_narrate as bn   # same folder; v3 with paragraphs.txt + markers

log = logging.getLogger("bangla-slideshow")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv")
SLIDES_DIR = bn.ROOT / "data" / "slides"
VIDEO_OUT = bn.ROOT / "out" / "bangla-video"
W, H, FPS = 1920, 1080, 25
TAIL_S = 1.2          # hold the last slide a moment after narration ends
MIN_SLIDE_S = 0.8     # never show a slide for less than this
SUB_STYLE = ("FontName=Noto Sans Bengali,FontSize=20,PrimaryColour=&H00FFFFFF,"
             "OutlineColour=&HAA000000,BorderStyle=1,Outline=1,Shadow=1,MarginV=30")

# ---- auto stock footage settings -------------------------------------
MAX_DL_MB = 120            # never download a rendition bigger than this
PICK_MIN_W, PICK_MAX_W = 1280, 1920   # preferred rendition resolution
CLIP_MIN_S, CLIP_MAX_S = 5, 30        # preferred clip duration (slots trim)


# ------------------------------------------------------------ stock clips

def parse_stock_keywords(raw: str) -> list[tuple[int, str]]:
    """"02: Ganga river, 05: temple bells" -> [(2, 'Ganga river'), ...].
    Also accepts '[[02]]: keyword'. Entries without a slot number or
    without a keyword are logged and skipped."""
    out: list[tuple[int, str]] = []
    for item in re.split(r"[,\n]", raw):
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            log.warning("stock entry '%s' ignored - use the form '02: Ganga river'", item)
            continue
        num_s, kw = item.split(":", 1)
        try:
            num = int(num_s.strip().strip("[]"))
        except ValueError:
            log.warning("stock entry '%s' ignored - slot number not understood", item)
            continue
        kw = kw.strip()
        if kw:
            out.append((num, kw))
    return out


def _slot_files(num: int) -> list[Path]:
    """Local media files that already occupy slot <num> (02.png, 2.mp4...)."""
    want = str(num)
    out = []
    if not SLIDES_DIR.is_dir():
        return out
    for p in SLIDES_DIR.iterdir():
        if p.suffix.lower() not in IMAGE_EXTS + VIDEO_EXTS:
            continue
        if p.stem == want or p.stem.lstrip("0") == want:
            out.append(p)
    return out


def _pick_pexels_file(files: list[dict]) -> dict | None:
    """Best MP4 rendition: largest width within 1280..1920, else closest."""
    mp4s = [f for f in files
            if str(f.get("file_type") or "").endswith("mp4") and f.get("link")]
    in_range = [f for f in mp4s if PICK_MIN_W <= int(f.get("width") or 0) <= PICK_MAX_W]
    if in_range:
        return max(in_range, key=lambda f: int(f.get("width") or 0))
    smaller = [f for f in mp4s if int(f.get("width") or 0) < PICK_MIN_W]
    if smaller:
        return max(smaller, key=lambda f: int(f.get("width") or 0))
    bigger = [f for f in mp4s if int(f.get("width") or 0) > PICK_MAX_W]
    if bigger:
        return min(bigger, key=lambda f: int(f.get("width") or 0))
    return None


def _pexels_find(key: str, kw: str) -> tuple[str, str, str] | None:
    """Search Pexels (new /v1/videos/ path). Returns (download, page, author)."""
    r = requests.get("https://api.pexels.com/v1/videos/search",
                     params={"query": kw, "orientation": "landscape",
                             "per_page": 15},
                     headers={"Authorization": key}, timeout=30)
    r.raise_for_status()
    vids = (r.json() or {}).get("videos") or []
    usable = [v for v in vids if CLIP_MIN_S <= int(v.get("duration") or 0) <= CLIP_MAX_S] or vids
    for v in usable:
        f = _pick_pexels_file(v.get("video_files") or [])
        if f:
            author = (v.get("user") or {}).get("name") or "unknown"
            return f["link"], v.get("url") or "", author
    return None


def _pixabay_find(key: str, kw: str) -> tuple[str, str, str] | None:
    """Search Pixabay videos. Returns (download, page, author)."""
    r = requests.get("https://pixabay.com/api/videos/",
                     params={"key": key, "q": kw, "per_page": 15}, timeout=30)
    r.raise_for_status()
    hits = (r.json() or {}).get("hits") or []
    usable = [h for h in hits if CLIP_MIN_S <= int(h.get("duration") or 0) <= CLIP_MAX_S] or hits
    for h in usable:
        rend = h.get("videos") or {}
        best = None
        for name in ("large", "medium", "small", "tiny"):
            f = rend.get(name) or {}
            w = int(f.get("width") or 0)
            if f.get("url") and PICK_MIN_W <= w <= PICK_MAX_W:
                best = f
                break
        if best is None:
            for name in ("large", "medium", "small", "tiny"):
                f = rend.get(name) or {}
                if f.get("url"):
                    best = f
                    break
        if best:
            return best["url"], h.get("pageURL") or "", h.get("user") or "unknown"
    return None


def _download(url: str, dest: Path) -> None:
    """Stream the clip to NN.part, sanity-check it, rename to NN.mp4."""
    tmp = dest.with_suffix(".part")
    n = 0
    with requests.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        cl = int(r.headers.get("Content-Length") or 0)
        if cl and cl > MAX_DL_MB * 1024 * 1024:
            raise RuntimeError(f"rendition is {cl >> 20} MB - over the {MAX_DL_MB} MB limit")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                if chunk:
                    f.write(chunk)
                    n += len(chunk)
    if n < 50_000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"downloaded only {n} bytes")
    with open(tmp, "rb") as f:
        head = f.read(16)
    if b"ftyp" not in head:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("downloaded file is not an MP4/MOV")
    tmp.rename(dest)


def fetch_stock_clips() -> list[str]:
    """Fill every empty numbered slot named in STOCK_KEYWORDS with a clip
    from Pexels (first) or Pixabay (fallback). Returns credit lines."""
    credits: list[str] = []
    raw = os.environ.get("STOCK_KEYWORDS") or ""
    if not raw.strip():
        return credits
    pexels_key = os.environ.get("PEXELS_API_KEY") or ""
    pixabay_key = os.environ.get("PIXABAY_API_KEY") or ""
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    for num, kw in parse_stock_keywords(raw):
        if _slot_files(num):
            log.info("slot %02d: a local file already exists - keyword '%s' skipped", num, kw)
            continue
        dest = SLIDES_DIR / f"{num:02d}.mp4"
        got = False
        for source, key, find in (("Pexels", pexels_key, _pexels_find),
                                  ("Pixabay", pixabay_key, _pixabay_find)):
            if not key:
                continue
            try:
                found = find(key, kw)
                if not found:
                    log.warning("slot %02d: %s found nothing for '%s'", num, source, kw)
                    continue
                dl_url, page, author = found
                _download(dl_url, dest)
            except Exception as e:
                log.warning("slot %02d: %s failed - %s", num, source, str(e)[:200])
                continue
            log.info("slot %02d: saved %s from %s for '%s'", num, dest.name, source, kw)
            credits.append(f"slot {num:02d} '{kw}' -> {dest.name} [{source}] "
                           f"{page} (by {author})")
            got = True
            time.sleep(1)          # polite pause between API searches
            break
        if not got:
            log.warning("slot %02d: no stock clip for '%s' - that slot will not exist", num, kw)
    return credits


# ------------------------------------------------------------- timing

def _wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def _fmt_clock(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def read_paragraph_times(vdir: Path) -> list[float]:
    starts: list[float] = []
    p = vdir / "paragraphs.txt"
    for line in p.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            starts.append(float(parts[1]))
    return starts


def compute_slide_starts(total: float, markers: list[tuple[int, int]],
                         pstarts: list[float], n: int) -> list[float]:
    """Slide 1 starts at 0; [[k]] anchors slide k to its paragraph; the rest
    are interpolated evenly between anchors (and the end of the narration)."""
    anchors = {1: 0.0}
    for sno, pi in markers:
        if 1 < sno <= n and pi < len(pstarts):
            anchors[sno] = pstarts[pi]
    # keep only anchors whose times increase with slide number
    clean: dict[int, float] = {}
    last_t = -1.0
    for k in sorted(anchors):
        if anchors[k] > last_t:
            clean[k] = anchors[k]
            last_t = anchors[k]
        else:
            log.warning("marker for slide %d is out of order - ignored", k)
    keys = sorted(clean)
    starts = [0.0] * n
    for i in range(1, n + 1):
        if i in clean:
            starts[i - 1] = clean[i]
            continue
        prev = max((k for k in keys if k < i), default=1)
        nxt = min((k for k in keys if k > i), default=None)
        if nxt is None:
            # spread slides prev..n evenly until the end of the narration
            slots = n - prev + 1
            span = max(1.0, total - clean[prev]) / slots
            starts[i - 1] = min(clean[prev] + span * (i - prev), total - MIN_SLIDE_S)
        else:
            a, b = clean[prev], clean[nxt]
            starts[i - 1] = a + (b - a) * (i - prev) / (nxt - prev)
    return starts


# ------------------------------------------------------------- rendering

def _run(cmd: list[str], cwd: Path | None = None) -> None:
    log.info("$ %s", " ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        log.error("%s\n%s", r.stdout[-1500:], r.stderr[-1500:])
        raise RuntimeError(f"command failed: {cmd[0]} (exit {r.returncode})")


def render_segment(src: Path, dur: float, out: Path, zoom_in: bool) -> None:
    if src.suffix.lower() in VIDEO_EXTS:
        # stock footage: keep the motion, fit the slot, always muted
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,"
              f"fps={FPS},tpad=stop_mode=clone:stop_duration=600,"
              f"format=yuv420p")
        _run(["ffmpeg", "-y", "-loglevel", "error", "-i", src,
              "-vf", vf, "-an", "-t", f"{dur:.3f}",
              "-c:v", "libx264", "-preset", "medium", "-crf", "20",
              "-r", FPS, out])
        return
    frames = max(1, int(round(dur * FPS)))
    rate = 0.10 / frames            # total zoom of 1.10x across the slide
    z = f"1+{rate:.8f}*on" if zoom_in else f"max(1.10-{rate:.8f}*on,1.0)"
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
          f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
          f"d={frames}:s={W}x{H}:fps={FPS},format=yuv420p")
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", src,
          "-vf", vf, "-frames:v", frames,
          "-c:v", "libx264", "-preset", "medium", "-crf", "20",
          "-r", FPS, out])


def build_video(voice: str, vdir: Path, slides: list[Path],
               starts: list[float], total: float, burn: bool) -> Path:
    VIDEO_OUT.mkdir(parents=True, exist_ok=True)
    tmp = VIDEO_OUT / "parts"
    tmp.mkdir(exist_ok=True)

    durs = []
    for i in range(len(slides)):
        end = starts[i + 1] if i + 1 < len(slides) else total
        durs.append(max(MIN_SLIDE_S, end - starts[i]))
    durs[-1] += TAIL_S  # hold the last slide after the narration ends

    segs = []
    for i, (media, dur) in enumerate(zip(slides, durs), start=1):
        seg = tmp / f"seg_{i:03d}.mp4"
        kind = "clip" if media.suffix.lower() in VIDEO_EXTS else "image"
        log.info("slide %d/%d: %s (%s) for %.1fs", i, len(slides), media.name, kind, dur)
        render_segment(media, dur, seg, zoom_in=(i % 2 == 1))
        segs.append(seg)

    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{s.resolve()}'\n" for s in segs), encoding="utf-8")
    body = tmp / "body.mp4"
    _run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
          "-i", lst, "-c", "copy", body])

    wav = vdir / "narration-full.wav"
    srt = vdir / "narration.srt"
    final = VIDEO_OUT / f"bangla-slideshow-{voice}.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", body, "-i", wav]
    if burn and srt.is_file():
        cmd += ["-vf", f"subtitles=narration.srt:force_style='{SUB_STYLE}'"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-shortest", final]
    _run(cmd, cwd=vdir)   # cwd here so the subtitles filter finds narration.srt

    slides_map = VIDEO_OUT / "slides.txt"
    with open(slides_map, "w", encoding="utf-8") as f:
        f.write(f"video: {final.name} | narration: {total:.1f}s | voice: {voice}\n")
        for media, t in zip(slides, starts):
            f.write(f"{_fmt_clock(t)}  {media.name}\n")
    if srt.is_file():
        (VIDEO_OUT / "narration.srt").write_bytes(srt.read_bytes())
    return final


# ----------------------------------------------------------------- main

def main() -> int:
    voice = (os.environ.get("VOICES") or "Despina").split(",")[0].strip().title()
    burn = (os.environ.get("BURN_SUBS") or "true").strip().lower() in ("1", "true", "yes", "y")
    stock_raw = (os.environ.get("STOCK_KEYWORDS") or "").strip()
    if not os.environ.get("GEMINI_API_KEY"):
        log.error("GEMINI_API_KEY not set - nothing to do")
        return 1
    if not bn.SRC.is_file():
        log.error("missing %s - create it and paste the script text", bn.SRC)
        return 1
    if not SLIDES_DIR.is_dir() and not stock_raw:
        log.error("missing data/slides/ - in the repo: Add file > Create new file, "
                  "type data/slides/.gitkeep, commit, then open that folder and "
                  "Upload files (your slides and clips)")
        return 1

    log.info("filling empty slide slots from stock keywords (local files win) ...")
    credits = fetch_stock_clips()

    slides = sorted(p for p in SLIDES_DIR.iterdir()
                    if p.suffix.lower() in IMAGE_EXTS or p.suffix.lower() in VIDEO_EXTS)
    if not slides:
        log.error("no images (png/jpg) or clips (mp4/mov/webm/mkv) in data/slides/")
        return 1
    widths = {len(p.stem) for p in slides if p.stem.isdigit()}
    if len(widths) > 1:
        log.warning("slide numbers have different digit widths (e.g. 9.png next to "
                    "10.png) - zero-pad ALL names (01..10) or the order will be wrong")

    os.environ["VOICES"] = voice          # single voice for the video
    log.info("narrating with voice %s ...", voice)
    if bn.main() != 0:
        log.error("narration failed - see log above")
        return 1

    vdir = bn.OUT / voice
    wav = vdir / "narration-full.wav"
    if not wav.is_file():
        log.error("narration-full.wav missing (chunks had mixed formats?) - "
                  "re-run the workflow")
        return 1
    total = _wav_seconds(wav)
    _, markers = bn.parse_marked_text(bn.SRC.read_text(encoding="utf-8"))
    pstarts = read_paragraph_times(vdir)
    starts = compute_slide_starts(total, markers, pstarts, len(slides))
    log.info("video plan: %d slides over %.1fs narration, %d slide markers",
             len(slides), total, len(markers))

    final = build_video(voice, vdir, slides, starts, total, burn)
    log.info("DONE: %s", final)

    if credits:
        VIDEO_OUT.mkdir(parents=True, exist_ok=True)
        (VIDEO_OUT / "stock-credits.txt").write_text(
            "Stock clips downloaded by the last run (local files always win;\n"
            "paste these lines into your YouTube description - not required\n"
            "by Pexels/Pixabay, but good practice):\n\n"
            + "\n".join(credits) + "\n", encoding="utf-8")
        log.info("wrote stock-credits.txt (%d auto-fetched clips)", len(credits))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
