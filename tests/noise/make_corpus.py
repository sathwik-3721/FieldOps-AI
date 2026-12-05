"""Generates the clean reference clips with Gemini TTS on Vertex AI (run once; the clips are committed).

    uv run python tests/noise/make_corpus.py            # only missing clips
    uv run python tests/noise/make_corpus.py --force    # regenerate all

Output: tests/noise/audio_bench/clean/<id>.wav, 16 kHz mono PCM16 (what the PWA sends).
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import settings
from tests.noise.audio import resample, trim_silence, write_wav
from tests.noise.corpus import UTTERANCES

TTS_MODEL = "gemini-2.5-flash-tts"
TTS_LOCATION = "global"
CLEAN_DIR = Path(__file__).with_name("audio_bench") / "clean"
STYLE = "Read this as a maintenance technician giving a short radio report, at a normal pace: "


def synthesize(client, text: str, voice: str) -> np.ndarray:
    from google.genai import types

    resp = client.models.generate_content(
        model=TTS_MODEL,
        contents=STYLE + text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))
            ),
        ),
    )
    blob = resp.candidates[0].content.parts[0].inline_data
    rate = int(blob.mime_type.split("rate=")[1].split(";")[0]) if "rate=" in blob.mime_type else 24_000
    pcm = np.frombuffer(blob.data, dtype="<i2").astype(np.float64) / 32768.0
    return trim_silence(resample(pcm, rate))


def main() -> None:
    from google import genai

    force = "--force" in sys.argv
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    client = genai.Client(vertexai=True, project=settings.google_cloud_project, location=TTS_LOCATION)
    for u in UTTERANCES:
        out = CLEAN_DIR / f"{u.id}.wav"
        if out.exists() and not force:
            print(f"skip {out.name} (exists)")
            continue
        speech = synthesize(client, u.text, u.voice)
        out.write_bytes(write_wav(speech))
        print(f"wrote {out.name}: {len(speech) / 16000:.1f} s, voice {u.voice}")


if __name__ == "__main__":
    main()
