"""Audio helpers for the noise benchmark: WAV I/O, resampling, synthetic factory noise and SNR mixing.

Everything is deterministic (seeded), so the noisy clips can be rebuilt from the committed clean clips.
"""

import io
import wave

import numpy as np

RATE = 16_000  # what the PWA records and sends (frontend/src/lib/audio.ts)


def read_wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data)) as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 1 and w.getframerate() == RATE
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768.0


def write_wav(x: np.ndarray) -> bytes:
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def resample(x: np.ndarray, src_rate: int, dst_rate: int = RATE) -> np.ndarray:
    """Linear-interpolation resampling (same approach as the PWA's downsampler)."""
    if src_rate == dst_rate:
        return x
    n = round(len(x) * dst_rate / src_rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)


def trim_silence(x: np.ndarray, threshold: float = 0.01, pad_s: float = 0.15) -> np.ndarray:
    idx = np.flatnonzero(np.abs(x) > threshold)
    if idx.size == 0:
        return x
    pad = int(pad_s * RATE)
    return x[max(0, idx[0] - pad): idx[-1] + pad]


def factory_noise(n: int, seed: int) -> np.ndarray:
    """Synthetic factory floor: brown rumble, 50 Hz mains hum with harmonics, a motor whine that wanders
    in pitch, broadband compressor hiss, and random metallic impacts. Normalised to unit RMS."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / RATE

    brown = np.cumsum(rng.standard_normal(n))
    brown -= np.convolve(brown, np.ones(801) / 801, mode="same")  # remove drift, keep low rumble
    hum = sum(a * np.sin(2 * np.pi * f * t + rng.uniform(0, 2 * np.pi))
              for f, a in ((50, 1.0), (100, 0.6), (150, 0.4), (250, 0.2)))
    whine_f = 420 + 25 * np.sin(2 * np.pi * 0.3 * t)
    whine = 0.5 * np.sin(2 * np.pi * np.cumsum(whine_f) / RATE)
    hiss = np.convolve(rng.standard_normal(n), np.ones(3) / 3, mode="same")
    impacts = np.zeros(n)
    for start in rng.integers(0, max(1, n - 2000), size=max(1, n // RATE * 2)):
        decay = np.exp(-np.arange(2000) / 180.0)
        impacts[start:start + 2000] += rng.uniform(1.5, 3.0) * decay * np.sin(2 * np.pi * 2300 * np.arange(2000) / RATE)

    parts = [brown, hum, whine, hiss, impacts]
    mix = sum(p / (np.sqrt(np.mean(p**2)) + 1e-12) * w for p, w in zip(parts, (1.0, 0.7, 0.4, 0.8, 0.5)))
    return mix / np.sqrt(np.mean(mix**2))


def mix_at_snr(speech: np.ndarray, snr_db: float | None, seed: int, lead_s: float = 0.5) -> np.ndarray:
    """Speech over factory noise at the given SNR (None = clean). Speech power is measured on the speech
    samples only. Noise also runs for `lead_s` before and after, like a real recording."""
    lead = int(lead_s * RATE)
    padded = np.concatenate([np.zeros(lead), speech, np.zeros(lead)])
    if snr_db is None:
        return padded
    p_speech = np.mean(speech**2)
    noise = factory_noise(len(padded), seed) * np.sqrt(p_speech / 10 ** (snr_db / 10))
    out = padded + noise
    peak = np.max(np.abs(out))
    return out / peak * 0.95 if peak > 0.95 else out
