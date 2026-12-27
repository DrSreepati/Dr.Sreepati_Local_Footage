"""Full Bengali narration of data/bangla-narration.txt via Gemini TTS.

Reads the script text file from the repo, narrates it chunk by chunk with
the chosen Gemini voice, and produces:

  narration-full.wav   the whole script in one file (chunks stitched with
                       a natural pause between them)
  chunk_01.wav ...     one file per chunk (useful later for scene sync
                       and for re-running a single failed chunk)
  chunks.txt           which text went into which chunk
  README.txt

Set the voice with the VOICE environment variable (the workflow asks for
it as an input), default Charon. Every chunk is independent: a failed
chunk is logged, skipped in the full file, and reported at the end, so a
single API hiccup never destroys the whole run.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import wave
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "bangla-narration.txt"
OUT = ROOT / "out" / "bangla-narration"

CHUNK_MAX = 800     # characters per Gemini call (safe margin below limits)
PAUSE_S = 0.6       # seconds of silence between chunks in the full file
VOICE = os.environ.get("VOICE", "Charon").strip() or "Charon"

# Candidate models, newest first; the first that answers wins.
GEMINI_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-tts"]
INSTRUCTION = ("Narrate the following Bengali passage slowly, calmly and deeply, "
               "like a revered spiritual documentary narrator: ")

log = logging.getLogger("bangla-narration")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def _rate_from_mime(mime: str) -> int:
    rate = 24000
    if "rate=" in mime:
        try:
            rate = int(float(mime.split("rate=")[-1].split(";")[0]))
        except ValueError:
            pass
    return rate


def gemini_pcm(key: str, text: str) -> tuple[bytes, int]:
    """One Gemini TTS call with model fallback. Returns (pcm_bytes, rate)."""
    last = ""
    for model in GEMINI_MODELS:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": INSTRUCTION + text}]}],
                  "generationConfig": {"responseModalities": ["AUDIO"],
                                       "speechConfig": {"voiceConfig": {
                                           "prebuiltVoiceConfig": {"voiceName": VOICE}}}}},
            timeout=300)
        if r.status_code != 200:
            last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
            log.warning(last)
            continue
        data = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        return base64.b64decode(data["data"]), _rate_from_mime(data.get("mimeType", ""))
    raise RuntimeError(last or "no Gemini TTS model answered")


def _write_wav(path: Path, pcm: bytes, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def _sentences(paragraph: str) -> list[str]:
    """Split a too-long paragraph at Bengali dadi (ред), keeping it attached."""
    out = []
    for seg in paragraph.split("ред"):
        seg = seg.strip()
        if seg:
            out.append(seg + "ред")
    return out


def make_chunks(text: str) -> list[str]:
    """Merge paragraphs into narration chunks of at most CHUNK_MAX chars."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    cur = ""

    def flush() -> None:
        nonlocal cur
        if cur:
            chunks.append(cur.strip())
            cur = ""

    for para in paras:
        pieces = [para] if len(para) <= CHUNK_MAX else (_sentences(para) or [para])
        for piece in pieces:
            while len(piece) > CHUNK_MAX:  # pathological single sentence
                flush()
                chunks.append(piece[:CHUNK_MAX])
                piece = piece[CHUNK_MAX:]
            if not piece:
                continue
            if not cur:
                cur = piece
            elif len(cur) + 1 + len(piece) <= CHUNK_MAX:
                cur += "\n" + piece
            else:
                flush()
                cur = piece
    flush()
    return chunks


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        log.error("GEMINI_API_KEY not set - nothing to do")
        return 1
    if not SRC.is_file():
        log.error("missing %s - create it in the repo and paste the script text", SRC)
        return 1

    text = SRC.read_text(encoding="utf-8").strip()
    chunks = make_chunks(text)
    log.info("voice=%s, %d chars -> %d chunks (max %d chars)", VOICE, len(text), len(chunks), CHUNK_MAX)
    OUT.mkdir(parents=True, exist_ok=True)

    parts: list[tuple[str, bytes, int]] = []   # (chunk_no, pcm, rate)
    fails: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        no = f"{i:02d}"
        try:
            pcm, rate = gemini_pcm(key, chunk)
        except Exception as e:
            log.warning("chunk %s FAILED (%s)", no, str(e)[:300])
            fails.append(no)
            continue
        _write_wav(OUT / f"chunk_{no}.wav", pcm, rate)
        parts.append((no, pcm, rate))
        log.info("chunk %s/%d done (%.1fs audio)", no, len(chunks), len(pcm) / 2 / rate)

    if not parts:
        log.error("no chunk succeeded - check the log above")
        return 1

    # Stitch the full narration, with a pause between chunks.
    rates = {r for _, _, r in parts}
    full = OUT / "narration-full.wav"
    if len(rates) == 1:
        rate = rates.pop()
        silence = b"\x00" * (2 * int(rate * PAUSE_S))
        with wave.open(str(full), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            for i, (no, pcm, _r) in enumerate(parts):
                if i:
                    w.writeframes(silence)
                w.writeframes(pcm)
        log.info("wrote narration-full.wav (%d chunks, voice %s)", len(parts), VOICE)
    else:
        log.warning("chunks have different sample rates %s - skipped stitching; "
                    "use the chunk_*.wav files", sorted(rates))

    with open(OUT / "chunks.txt", "w", encoding="utf-8") as f:
        for i, chunk in enumerate(chunks, start=1):
            mark = "OK " if f"{i:02d}" not in fails else "FAIL"
            head = re.sub(r"\s+", " ", chunk)[:60]
            f.write(f"[{mark}] chunk_{i:02d}: {head}...\n")

    (OUT / "README.txt").write_text(
        f"BANGLA NARRATION\n=================\nVoice: {VOICE}\n"
        f"Source: data/bangla-narration.txt\n"
        f"Chunks: {len(chunks)} (failed: {', '.join(fails) or 'none'})\n\n"
        f"narration-full.wav = whole script in one file.\n"
        f"chunk_NN.wav = one file per chunk; chunks.txt shows which text is where.\n"
        f"If a chunk failed, re-run the workflow - Gemini is charged per call,\n"
        f"so re-running only costs the calls actually made.\n", encoding="utf-8")

    if fails:
        log.warning("failed chunks: %s (full file has a gap there)", ", ".join(fails))
    log.info("narration ready in %s", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
