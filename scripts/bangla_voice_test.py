"""Bengali voice comparison ROUND 2 - Gemini prebuilt voices only.

Round 1 (Dec 27, 2026) decided: Gemini > Edge. So this round tests 8 MORE
Gemini prebuilt studio voices, on a short excerpt from the creator's own
sadhu-bhasha Gita script, so the final voice is chosen on the actual
narration material (including Sanskrit shlokas written in Bengali).

The 30 prebuilt voices are language-independent: every one of them speaks
Bengali; the official list only describes their tone
(https://ai.google.dev/gemini-api/docs/speech-generation). These 8 suit
spiritual documentary narration:

  deeper / informative side: Sadaltager (Knowledgeable), Rasalgethi
    (Informative), Gacrux (Mature), Schedar (Even)
  warm / gentle side:        Sulafat (Warm), Vindemiatrix (Gentle),
    Despina (Smooth), Achernar (Soft)

Round-1 samples (Kore = Firm, Charon = Informative) are still valid
comparisons: same engine, same style of instruction, same text length.

Manual workflow: .github/workflows/bangla-voice-test.yml (UNCHANGED - just
replace this file and re-run "Bangla voice test").
No video, no AI-image quota. One failing voice never blocks the others.
"""
from __future__ import annotations

import base64
import logging
import os
import wave
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "bangla-voices"

log = logging.getLogger("bangla-voices")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

# An excerpt FROM THE CREATOR'S OWN SCRIPT, so the comparison uses the real
# material: sadhu bhasha plus embedded Sanskrit shlokas.
TEXT = (
    "গীতা কলিহত জীবের একমাত্র নিস্তার তরণী। গীতাধ্যান গীতাজ্ঞান দিবে বল, দিবে ভরসা, "
    "করিবে মানবকে দুর্ভাবনামুক্ত। যাহাকে পাইবার সত্য সমাচার এতাবৎ কাল কেহ দিতে পারেন নাই, "
    "মুনি ঋষিগণ যাহাকে জানাইতে গিয়া অকুণ্ঠকণ্ঠে স্বীকার করিয়াছেন, “যতো বাচো নিবর্ত্তন্তে "
    "অপ্রাপ্য মনসা সহ”। ভূমায় বসিয়া করেন সঙ্কল্প, “একোহহম বহুস্যাম্”, আমি একা, হইব বহু। "
    "সুতরাং ভূমা সর্ব্বসঙ্কল্পের একক নিকেতন।"
)

# Gemini prebuilt studio voices to compare, with their official tone labels.
VOICES = [
    ("Sadaltager", "Knowledgeable - জ্ঞানী, গভীর"),
    ("Rasalgethi", "Informative - তথ্যভিত্তিক, স্থির"),
    ("Gacrux", "Mature - প্রাপ্তবয়স্ক, ভারী"),
    ("Schedar", "Even - সমান নিষ্পন্ন"),
    ("Sulafat", "Warm - উষ্ণ"),
    ("Vindemiatrix", "Gentle - কোমল"),
    ("Despina", "Smooth - মসৃণ"),
    ("Achernar", "Soft - নরম"),
]

# Candidate models, newest first; the first that answers wins.
GEMINI_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-tts"]

INSTRUCTION = ("Narrate the following Bengali passage slowly, calmly and deeply, "
               "like a revered spiritual documentary narrator: ")


def _rate_from_mime(mime: str) -> int:
    rate = 24000
    if "rate=" in mime:
        try:
            rate = int(float(mime.split("rate=")[-1].split(";")[0]))
        except ValueError:
            pass
    return rate


def gemini_sample(key: str, voice: str, path: Path) -> None:
    """Gemini TTS: instruction prompt + text, answer is raw PCM in base64."""
    last = ""
    for model in GEMINI_MODELS:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": INSTRUCTION + TEXT}]}],
                  "generationConfig": {"responseModalities": ["AUDIO"],
                                       "speechConfig": {"voiceConfig": {
                                           "prebuiltVoiceConfig": {"voiceName": voice}}}}},
            timeout=180)
        if r.status_code != 200:
            last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
            log.warning(last)
            continue
        data = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        pcm = base64.b64decode(data["data"])
        rate = _rate_from_mime(data.get("mimeType", ""))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        log.info("wrote %s (voice %s, %.1fs)", path.name, voice, len(pcm) / 2 / rate)
        return
    raise RuntimeError(last or "no Gemini TTS model answered")


def _readme(files: list[str]) -> str:
    lines = [f"  {f}" for f in files]
    return f"""BANGLA VOICE COMPARISON ROUND 2 - Gemini only
==============================================
All files narrate the SAME excerpt from the creator's own sadhu-bhasha
script (including the shlokas "যতো বাচো নিবর্ত্তন্তে" and "একোহহম বহুস্যাম্").

Voices tested (official tone labels):
{chr(10).join("  " + v + " : " + d for v, d in VOICES)}

Files:
{chr(10).join(lines)}

Listen for:
  1. sadhu bhasha reading style (does it feel like a sacred text, not news?)
  2. pronunciation of the Sanskrit shlokas inside the Bengali text
  3. depth, warmth and steadiness over a long documentary

Round-1 notes: Kore (firm) and Charon (informative) samples from the
previous run are still comparable - same engine, same instruction style.
Pick ONE voice and tell the assistant; it becomes the channel default.
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        log.error("GEMINI_API_KEY not set - nothing to do")
        return 1
    fails: list[str] = []
    for voice, _desc in VOICES:
        try:
            gemini_sample(key, voice, OUT / f"gemini_{voice}.wav")
        except Exception as e:
            log.warning("sample FAILED: gemini_%s (%s)", voice, str(e)[:300])
            fails.append(voice)
    made = sorted(p.name for p in OUT.iterdir()
                 if p.is_file() and p.suffix.lower() == ".wav" and p.name.startswith("gemini_"))
    if made:
        (OUT / "README.txt").write_text(_readme(made), encoding="utf-8")
    log.info("samples ready: %s", ", ".join(made) or "NONE")
    if fails:
        log.warning("failed voices: %s", ", ".join(fails))
    return 0 if made else 1


if __name__ == "__main__":
    raise SystemExit(main())
