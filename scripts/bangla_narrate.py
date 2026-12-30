"""Full Bengali narration of data/bangla-narration.txt via Gemini TTS. (v3)

What changed in v3 (slideshow-video support):
  * MARKERS: a paragraph that is just [[4]] is treated as "slide 4 changes
    here". It is NOT narrated; bangla_slideshow.py uses it to sync slides.
  * paragraphs.txt: each voice folder now records the start time of every
    paragraph (chunk boundaries exact, inside a chunk proportional), which
    the slideshow script converts into slide change times.
  Everything else (multi-voice, SRT, speed, no-leak API) is unchanged from v2.

What changed in v2 (feedback from the Dec 27 listening round):
  * SPEED: the old instruction said "slowly" - the style is now "natural
    flowing pace", which reads noticeably a touch faster (~0.9x feel).
  * NO INSTRUCTION LEAK: tries the newer /v1beta/interactions TTS API
    FIRST, where the style is passed as a speech_metadata annotation,
    not as text - so there is no English instruction the voice can read
    aloud by mistake. If that API is unavailable, it falls back to the
    old generateContent call with a much shorter instruction.
  * MULTIPLE VOICES IN ONE RUN: the VOICES env var accepts a comma-
    separated list (workflow input); every voice gets its own folder.
  * SRT: each voice folder gets narration.srt - chunk boundaries are
    exact (measured from the audio), cues inside a chunk are split by
    sentence and timed proportionally. Approximate, but very close for
    steady narration; adjust any odd cue by hand after review.

Outputs per voice, in out/bangla-narration/<Voice>/:
  narration-full.wav   whole script, chunks stitched with a natural pause
  chunk_NN.wav ...     one file per chunk (scene-sync material)
  narration.srt        timestamped Bengali subtitles
  chunks.txt, README.txt
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import time
import wave
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "bangla-narration.txt"
OUT = ROOT / "out" / "bangla-narration"

CHUNK_MAX = 800     # characters per TTS call
PAUSE_S = 0.6       # silence between chunks in the full file
CUE_MAX = 80        # max characters per subtitle cue
CALL_GAP_S = 3      # polite pause between API calls (free-tier quota)

DEFAULT_VOICES = "Despina, Gacrux, Rasalgethi, Vindemiatrix"
KNOWN_VOICES = {
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
}

# Newer API first (style as annotation, nothing to leak), then the old one.
INTERACTIONS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
STYLE = ("calm, deep, reverent spiritual documentary narration, "
         "natural flowing pace")
GEMINI_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts",
                 "gemini-2.5-flash-tts"]
FALLBACK_INSTRUCTION = ("Read the following Bengali text aloud in a calm, "
                        "deep, flowing spiritual documentary narration voice: ")

log = logging.getLogger("bangla-narration")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


# ---------------------------------------------------------------- voices

def parse_voices(raw: str) -> list[str]:
    voices: list[str] = []
    for v in (raw or "").split(","):
        v = v.strip().title()
        if v and v not in voices:
            voices.append(v)
    if not voices:
        voices = [v.strip() for v in DEFAULT_VOICES.split(",")]
    for v in voices:
        if v not in KNOWN_VOICES:
            log.warning("voice '%s' is not in the official 30-voice list - "
                        "trying anyway", v)
    return voices


# ----------------------------------------------------------------- audio

def _rate_from_mime(mime: str) -> int:
    rate = 24000
    if "rate=" in mime:
        try:
            rate = int(float(mime.split("rate=")[-1].split(";")[0]))
        except ValueError:
            pass
    return rate


def _parse_audio(raw: bytes, mime: str = "") -> tuple[bytes, int, int, int]:
    """Return (pcm, rate, channels, sample_width) from WAV or raw PCM."""
    if raw[:4] == b"RIFF":
        with wave.open(io.BytesIO(raw)) as w:
            params = w.getparams()
            return w.readframes(params.nframes), params.framerate, params.nchannels, params.sampwidth
    return raw, _rate_from_mime(mime), 1, 2


def _tts_interactions(key: str, text: str, voice: str) -> tuple[bytes, int, int, int]:
    """Newer TTS API: style travels as an annotation, never as spoken text."""
    last = ""
    for model in INTERACTIONS_MODELS:
        r = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": key},
            json={"model": model,
                  "input": [{"type": "user_input",
                             "content": [{"type": "text", "text": text,
                                          "annotations": [{"type": "speech_metadata",
                                                           "style": STYLE}]}]}],
                  "response_format": {"type": "audio"},
                  "generation_config": {"speech_config": [{"voice": voice}]}},
            timeout=300)
        if r.status_code != 200:
            last = f"interactions/{model}: HTTP {r.status_code} {r.text[:150]}"
            log.warning(last)
            continue
        data = None
        for step in r.json().get("steps", []):
            for c in step.get("content") or []:
                if c.get("type") == "audio" and c.get("data"):
                    data = c["data"]
        if not data:
            last = f"interactions/{model}: response had no audio block"
            log.warning(last)
            continue
        return _parse_audio(base64.b64decode(data))
    raise RuntimeError(last or "interactions API failed")


def _tts_generate_content(key: str, text: str, voice: str) -> tuple[bytes, int, int, int]:
    """Older API fallback, with a short instruction (less to leak)."""
    last = ""
    for model in GEMINI_MODELS:
        for attempt in range(2):
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": key},
                json={"contents": [{"parts": [{"text": FALLBACK_INSTRUCTION + text}]}],
                      "generationConfig": {"responseModalities": ["AUDIO"],
                                           "speechConfig": {"voiceConfig": {
                                               "prebuiltVoiceConfig": {"voiceName": voice}}}}},
                timeout=300)
            if r.status_code == 200:
                data = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
                return _parse_audio(base64.b64decode(data["data"]),
                                    data.get("mimeType", ""))
            last = f"{model}: HTTP {r.status_code} {r.text[:150]}"
            log.warning(last)
            if r.status_code in (429, 500, 503) and attempt == 0:
                log.info("transient error - waiting 30 s and retrying")
                time.sleep(30)
                continue
            break
    raise RuntimeError(last or "no Gemini TTS model answered")


_interactions_broken = False


def gemini_audio(key: str, text: str, voice: str) -> tuple[bytes, int, int, int]:
    global _interactions_broken
    if not _interactions_broken:
        try:
            return _tts_interactions(key, text, voice)
        except Exception as e:
            msg = str(e)
            if re.search(r"HTTP 4\d\d", msg):
                _interactions_broken = True  # permanent-looking: stop trying
                log.warning("interactions API unavailable (%s) - using "
                            "generateContent for the rest of this run", msg[:200])
            else:
                log.warning("interactions API hiccup (%s) - using "
                            "generateContent for this chunk", msg[:200])
    return _tts_generate_content(key, text, voice)


def _write_wav(path: Path, pcm: bytes, rate: int, ch: int, width: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)


# ---------------------------------------------------------------- chunks

def _sentences(paragraph: str) -> list[str]:
    out = []
    for seg in paragraph.split("ред"):
        seg = seg.strip()
        if seg:
            out.append(seg + "ред")
    return out


def parse_marked_text(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Split out [[N]] slide-marker paragraphs.

    A block that is only [[4]] means "slide 4 starts here" and is removed
    from the narrated text. Returns (clean_text, markers) where markers is
    a list of (slide_number, paragraph_index); paragraph_index refers to
    the CLEAN text's paragraph numbering (see paragraphs.txt).
    """
    blocks = re.split(r"\n\s*\n", text.strip())
    clean: list[str] = []
    markers: list[tuple[int, int]] = []
    pending: list[int] = []
    for b in blocks:
        m = re.fullmatch(r"\s*\[\[(\d+)\]\]\s*", b)
        if m:
            pending.append(int(m.group(1)))
            continue
        b = b.strip()
        if not b:
            continue
        pi = len(clean)
        clean.append(b)
        for n in pending:
            markers.append((n, pi))
        pending.clear()
    return "\n\n".join(clean), markers


def make_chunks(text: str):
    """Split clean text into narration chunks.

    Returns (chunks, chunk_pieces, paras):
      chunks       list of chunk texts (max CHUNK_MAX chars each)
      chunk_pieces parallel list; per chunk a list of
                   (paragraph_index, char_offset_in_chunk, piece_len)
      paras        the clean text's paragraphs, in order
    """
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    chunk_pieces: list[list[tuple[int, int, int]]] = []
    cur = ""
    pieces: list[tuple[int, int, int]] = []

    def flush() -> None:
        nonlocal cur, pieces
        if cur:
            chunks.append(cur.strip())
            chunk_pieces.append(pieces)
            cur, pieces = "", []

    for pi, para in enumerate(paras):
        parts = [para] if len(para) <= CHUNK_MAX else (_sentences(para) or [para])
        for piece in parts:
            while len(piece) > CHUNK_MAX:
                flush()
                chunks.append(piece[:CHUNK_MAX])
                chunk_pieces.append([(pi, 0, CHUNK_MAX)])
                piece = piece[CHUNK_MAX:]
            if not piece:
                continue
            if not cur:
                cur, pieces = piece, [(pi, 0, len(piece))]
            elif len(cur) + 1 + len(piece) <= CHUNK_MAX:
                pieces.append((pi, len(cur) + 1, len(piece)))
                cur += "\n" + piece
            else:
                flush()
                cur, pieces = piece, [(pi, 0, len(piece))]
    flush()
    return chunks, chunk_pieces, paras


# ------------------------------------------------------------------ srt

def _cue_units(chunk: str) -> list[str]:
    text = re.sub(r"\s+", " ", chunk.replace("\n", " ")).strip()
    units: list[str] = []

    def push(piece: str) -> None:
        piece = piece.strip()
        if not piece:
            return
        if units and len(units[-1]) + 1 + len(piece) <= CUE_MAX:
            units[-1] = units[-1] + " " + piece
        else:
            units.append(piece)

    for sent in text.split("ред"):
        sent = sent.strip()
        if not sent:
            continue
        sent += "ред"
        while len(sent) > CUE_MAX:
            cut = sent.rfind(" ", 1, CUE_MAX)
            if cut <= 0:
                cut = CUE_MAX
            push(sent[:cut])
            sent = sent[cut:]
        push(sent)
    return units


def _fmt_ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(segments: list[dict], path: Path) -> int:
    """segments: [{'start': s, 'dur': s, 'text': chunk_text}] in order."""
    cues = []
    for seg in segments:
        units = _cue_units(seg["text"])
        total = sum(len(u) for u in units) or 1
        t = seg["start"]
        for u in units:
            d = seg["dur"] * len(u) / total
            cues.append((t, t + d, u))
            t += d
    with open(path, "w", encoding="utf-8") as f:
        for i, (a, b, u) in enumerate(cues, start=1):
            f.write(f"{i}\n{_fmt_ts(a)} --> {_fmt_ts(b)}\n{u}\n\n")
    return len(cues)


# ----------------------------------------------------------------- main

def narrate_voice(key: str, voice: str, chunks: list[str],
                  chunk_pieces: list | None = None,
                  paras: list[str] | None = None) -> bool:
    outv = OUT / voice
    outv.mkdir(parents=True, exist_ok=True)
    parts: list[dict] = []
    fails: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        no = f"{i:02d}"
        try:
            pcm, rate, ch, width = gemini_audio(key, chunk, voice)
        except Exception as e:
            log.warning("[%s] chunk %s FAILED (%s)", voice, no, str(e)[:300])
            fails.append(no)
            continue
        _write_wav(outv / f"chunk_{no}.wav", pcm, rate, ch, width)
        parts.append({"no": no, "ci": i - 1, "pcm": pcm, "rate": rate, "ch": ch,
                      "width": width, "dur": len(pcm) / (rate * ch * width),
                      "text": chunk})
        log.info("[%s] chunk %s/%d done (%.1fs audio)", voice, no,
                 len(chunks), parts[-1]["dur"])
        time.sleep(CALL_GAP_S)

    if not parts:
        log.error("[%s] every chunk failed - check the log above", voice)
        return False

    # stitched full file + segment timeline (pause between chunks)
    uniform = len({(p["rate"], p["ch"], p["width"]) for p in parts}) == 1
    rate = parts[0]["rate"]
    full = outv / "narration-full.wav"
    if uniform:
        silence = b"\x00" * int(rate * parts[0]["ch"] * parts[0]["width"] * PAUSE_S)
        with wave.open(str(full), "wb") as w:
            w.setnchannels(parts[0]["ch"])
            w.setsampwidth(parts[0]["width"])
            w.setframerate(rate)
            for i, p in enumerate(parts):
                if i:
                    p["start"] = prev_end + PAUSE_S
                    w.writeframes(silence)
                else:
                    p["start"] = 0.0
                w.writeframes(p["pcm"])
                prev_end = p["start"] + p["dur"]
        total = prev_end
        log.info("[%s] wrote narration-full.wav (%.1fs = %.1f min)", voice,
                 total, total / 60)
    else:
        log.warning("[%s] chunks differ in sample format - full file skipped; "
                    "use chunk_*.wav", voice)
        t = 0.0
        for i, p in enumerate(parts):
            p["start"] = t
            t += p["dur"] + (PAUSE_S if i else 0.0)
        total = t

    ncues = write_srt(parts, outv / "narration.srt")
    log.info("[%s] wrote narration.srt (%d cues)", voice, ncues)

    # paragraph start times (slide-sync material for bangla_slideshow.py)
    if chunk_pieces is not None and paras is not None:
        para_start: dict[int, float] = {}
        for p in parts:
            clen = max(1, len(p["text"]))
            for pi, off, _plen in chunk_pieces[p["ci"]]:
                t = p["start"] + p["dur"] * off / clen
                if pi not in para_start or t < para_start[pi]:
                    para_start[pi] = t
        with open(outv / "paragraphs.txt", "w", encoding="utf-8") as f:
            for pi, para in enumerate(paras):
                prev = re.sub(r"\s+", " ", para)[:40]
                f.write(f"{pi}\t{para_start.get(pi, 0.0):.3f}\t{prev}\n")
        log.info("[%s] wrote paragraphs.txt (%d paragraphs)", voice, len(paras))

    with open(outv / "chunks.txt", "w", encoding="utf-8") as f:
        for i in range(1, len(chunks) + 1):
            mark = "OK " if f"{i:02d}" not in fails else "FAIL"
            head = re.sub(r"\s+", " ", chunks[i - 1])[:60]
            f.write(f"[{mark}] chunk_{i:02d}: {head}...\n")
    (outv / "README.txt").write_text(
        f"BANGLA NARRATION - voice {voice}\n"
        f"Source: data/bangla-narration.txt\n"
        f"Chunks: {len(chunks)} (failed: {', '.join(fails) or 'none'})\n"
        f"Full length: {total / 60:.1f} min\n\n"
        f"narration-full.wav = whole script in one file.\n"
        f"chunk_NN.wav = per-chunk audio; chunks.txt maps text to chunks.\n"
        f"narration.srt = Bengali subtitles. Chunk boundaries are exact;\n"
        f"cues inside a chunk are proportional estimates - review and\n"
        f"nudge any odd timestamp by hand before burning subtitles in.\n",
        encoding="utf-8")
    if fails:
        log.warning("[%s] failed chunks: %s (full file has a gap there)",
                    voice, ", ".join(fails))
    return True


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        log.error("GEMINI_API_KEY not set - nothing to do")
        return 1
    if not SRC.is_file():
        log.error("missing %s - create it in the repo and paste the script text", SRC)
        return 1

    voices = parse_voices(os.environ.get("VOICES") or DEFAULT_VOICES)
    text, _markers = parse_marked_text(SRC.read_text(encoding="utf-8"))
    chunks, chunk_pieces, paras = make_chunks(text)
    log.info("voices: %s | %d chars -> %d chunks (max %d chars)",
             ", ".join(voices), len(text), len(chunks), CHUNK_MAX)
    OUT.mkdir(parents=True, exist_ok=True)

    ok_voices = []
    for voice in voices:
        log.info("=== narrating with %s ===", voice)
        if narrate_voice(key, voice, chunks, chunk_pieces, paras):
            ok_voices.append(voice)
    if not ok_voices:
        log.error("no voice produced audio - check the log above")
        return 1
    log.info("done: %s", ", ".join(ok_voices))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
