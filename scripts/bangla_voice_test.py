"""Bengali voice comparison for the Dharma Path channel.

Generates ONE Bengali paragraph with every candidate narration engine,
male and female voice each, so the creator can listen and choose:

  1. Gemini TTS     (GEMINI_API_KEY, free tier)          -> .wav
  2. Sarvam Bulbul  (SARVAM_API_KEY, free credits)        -> .mp3/.wav
  3. Edge TTS       (no key, free endpoint, bn-BD voices) -> .mp3

Manual workflow: .github/workflows/bangla-voice-test.yml
No video, no AI-image quota. Every sample is independent: one failing
engine never blocks the others, and a README.txt explains each file.
"""
from __future__ import annotations

import asyncio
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

# The SAME paragraph for every engine, so the comparison is fair. It stresses
# the terms that matter: সনাতন ধর্ম, উপনিষদ, মোক্ষ, ভগবদ্গীতা, ব্রহ্মজ্ঞান, আত্মা.
TEXT = (
    "সনাতন ধর্ম কোনো একজন প্রতিষ্ঠাতার শিক্ষা নয়, বরং হাজার বছরের ঋষি, দার্শনিক ও "
    "শিক্ষকদের অন্বেষণের নাম। উপনিষদ আমাদের জিজ্ঞাসা করে: আমি কে? জন্ম ও মৃত্যুর এই "
    "চক্র থেকে মুক্তি, অর্থাৎ মোক্ষ, কীভাবে সম্ভব? ভগবদ্গীতা বলে, কর্ম করো, ফলের "
    "আসক্তি ছেড়ে দাও। যেমন নদী সাগরে মিলিয়ে যায়, তেমনি আত্মা ব্রহ্মজ্ঞানে লীন হলে "
    "আর ফেরা নেই।"
)

# Gemini prebuilt studio voices (Kore = firm, Charon = informative) and
# candidate models, newest first; the first that answers wins.
GEMINI_VOICES = {"female": "Kore", "male": "Charon"}
GEMINI_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-tts"]

# Sarvam Bulbul v3 speaker candidates (docs.sarvam.ai, Dec 2026): the first
# voice that works wins. The *_bn_* personas are Bengali-tuned, so they go first.
SARVAM_SPEAKERS = {"female": ["roopa_bn_conversational", "rupali", "kavitha"],
                   "male": ["arnab_bn_conversation", "anand", "shubh"]}

# Microsoft's Bangladeshi Bengali neural voices (the known-good fallback).
EDGE_VOICES = {"male": "bn-BD-PradeepNeural", "female": "bn-BD-NabanitaNeural"}


def _pcm_to_wav(pcm: bytes, path: Path, mime: str = "") -> None:
    rate = 24000
    if "rate=" in mime:
        try:
            rate = int(float(mime.split("rate=")[-1].split(";")[0]))
        except ValueError:
            pass
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    log.info("wrote %s (%.1fs)", path.name, len(pcm) / 2 / rate)


def gemini_sample(key: str, voice: str, path: Path) -> None:
    """Gemini TTS: instruction prompt + text, answer is raw PCM in base64."""
    prompt = ("Narrate the following Bengali passage slowly, warmly and deeply, "
              "like a philosophical documentary narrator: " + TEXT)
    last = ""
    for model in GEMINI_MODELS:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"responseModalities": ["AUDIO"],
                                       "speechConfig": {"voiceConfig": {
                                           "prebuiltVoiceConfig": {"voiceName": voice}}}}},
            timeout=180)
        if r.status_code != 200:
            last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
            log.warning(last)
            continue
        data = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        _pcm_to_wav(base64.b64decode(data["data"]), path, data.get("mimeType", ""))
        return
    raise RuntimeError(last or "no Gemini TTS model answered")


def sarvam_sample(key: str, speakers: list[str], stem: Path) -> None:
    """Sarvam Bulbul (docs.sarvam.ai, Dec 2026): header style and speaker
    support vary, so try in order. Current REST API: POST /text-to-speech
    (no /v1 prefix; the old /v1/text-to-speech returns 404)."""
    last = ""
    for speaker in speakers:
        body = {"text": TEXT, "language_code": "bn-IN", "speaker": speaker,
                "pace": 0.9, "model": "bulbul:v3"}
        for headers in ({"api-subscription-key": key}, {"Authorization": f"Bearer {key}"}):
            r = requests.post("https://api.sarvam.ai/text-to-speech",
                              json=body, headers=headers, timeout=120)
            if r.status_code == 200:
                audio = base64.b64decode(r.json()["audios"][0])
                ext = "wav" if audio[:4] == b"RIFF" else "mp3"
                path = stem.with_suffix("." + ext)
                path.write_bytes(audio)
                log.info("wrote %s (speaker %s)", path.name, speaker)
                return
            last = f"speaker {speaker}: HTTP {r.status_code} {r.text[:200]}"
            log.warning(last)
    raise RuntimeError(last or "no Sarvam speaker worked")


def edge_sample(voice: str, path: Path) -> None:
    """Edge TTS: Microsoft's free neural endpoint, no key needed."""
    import edge_tts  # installed by the test workflow only

    async def run() -> None:
        await edge_tts.Communicate(TEXT, voice, rate="-10%").save(str(path))

    asyncio.run(run())
    log.info("wrote %s (voice %s)", path.name, voice)


def _readme(files: list[str]) -> str:
    return f"""BANGLA VOICE COMPARISON - Dharma Path
=====================================
All files narrate the SAME Bengali paragraph, so listen for:
  1. pronunciation of সনাতন ধর্ম, উপনিষদ, মোক্ষ, ভগবদ্গীতা, ব্রহ্মজ্ঞান, আত্মা
  2. natural flow and pauses (not a newsreader, a documentary narrator)
  3. depth/warmth, and whether the voice suits a 10-minute philosophy video

Files:
{chr(10).join("  " + f for f in files)}

Notes:
  - 1_gemini_*    : Google Gemini TTS (free tier). If the voice accidentally speaks
                    English instructions at the start, note it - it is fixable.
  - 2_sarvam_*    : Sarvam Bulbul, built for Indian languages (free signup credits).
  - 3_edge_*      : Microsoft Edge TTS bn-BD neural voices (free, always available).
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    gkey = os.environ.get("GEMINI_API_KEY")
    skey = os.environ.get("SARVAM_API_KEY")
    fails: list[str] = []

    def guard(name: str, fn) -> None:
        try:
            fn()
        except Exception as e:
            log.warning("sample FAILED: %s (%s)", name, str(e)[:300])
            fails.append(name)

    if gkey:
        for gender, voice in GEMINI_VOICES.items():
            guard(f"gemini_{gender}",
                  lambda g=gender, v=voice: gemini_sample(gkey, v, OUT / f"1_gemini_{g}_{v.lower()}.wav"))
    else:
        log.warning("GEMINI_API_KEY not set -> Gemini samples skipped")

    if skey:
        for gender, speakers in SARVAM_SPEAKERS.items():
            guard(f"sarvam_{gender}",
                  lambda s=speakers, g=gender: sarvam_sample(skey, s, OUT / f"2_sarvam_{g}"))
    else:
        log.warning("SARVAM_API_KEY not set -> Sarvam samples skipped "
                    "(sign up at dashboard.sarvam.ai, free credits, then add the secret)")

    for gender, voice in EDGE_VOICES.items():
        guard(f"edge_{gender}",
              lambda v=voice, g=gender: edge_sample(v, OUT / f"3_edge_{g}_{v.split('-')[2]}.mp3"))

    made = sorted(p.name for p in OUT.iterdir() if p.is_file() and p.suffix.lower() in (".wav", ".mp3"))
    if made:
        (OUT / "README.txt").write_text(_readme(made), encoding="utf-8")
    log.info("samples ready: %s", ", ".join(made) or "NONE")
    if fails:
        log.warning("failed samples: %s", ", ".join(fails))
    return 0 if made else 1


if __name__ == "__main__":
    raise SystemExit(main())
