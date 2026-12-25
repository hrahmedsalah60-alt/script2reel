"""Voiceover: turn narration into per-scene wav files.

script2reel never calls a paid API. Engines are adapters around tools you
already have, and every adapter writes 16-bit mono 48 kHz wav:

  none      silence with estimated length - lets you test the whole pipeline
  espeak    espeak-ng (robotic, but instant and offline)
  piper     piper with a local voice model (natural, offline)
  kokoro    Kokoro via the ``kokoro`` python package (natural, offline)
  say       macOS ``say``
  command   anything you like: --tts-cmd 'mytts --out {out} --text-file {text}'

Voice licensing matters as much as the engine: check the model's licence
before publishing. docs/voice-licensing.md covers the common ones.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 48000
WORDS_PER_SECOND = 2.6
ENGINES = ("none", "espeak", "piper", "kokoro", "say", "command")


class TTSError(RuntimeError):
    pass


def estimate_seconds(text: str) -> float:
    words = max(1, len(text.split()))
    return max(0.8, words / WORDS_PER_SECOND)


def write_silence(path: str | Path, seconds: float) -> float:
    frames = int(seconds * SAMPLE_RATE)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(b"\x00\x00" * frames)
    return seconds


def wav_seconds(path: str | Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def _run(cmd: list[str], what: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise TTSError(f"{what} failed ({proc.returncode}): {proc.stderr.strip()[:400]}")


def _to_wav(src: str | Path, out: str | Path) -> None:
    """Normalise any audio file the engine wrote into our wav format."""
    _run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(src),
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(out),
        ],
        "ffmpeg audio normalise",
    )


def available_engines() -> dict[str, bool]:
    found = {"none": True, "command": True}
    found["espeak"] = bool(shutil.which("espeak-ng") or shutil.which("espeak"))
    found["piper"] = bool(shutil.which("piper"))
    found["say"] = bool(shutil.which("say"))
    try:
        import kokoro  # noqa: F401
        found["kokoro"] = True
    except Exception:
        found["kokoro"] = False
    return found


def synthesize(text: str, out: str | Path, engine: str = "none", voice: str = "",
               rate: float = 1.0, command: str = "") -> float:
    """Write one wav for one scene and return its duration in seconds."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = text.strip()

    if not text:
        return write_silence(out, 0.4)

    if engine == "none":
        return write_silence(out, estimate_seconds(text))

    if engine == "espeak":
        exe = shutil.which("espeak-ng") or shutil.which("espeak")
        if not exe:
            raise TTSError("espeak-ng is not installed (apt install espeak-ng)")
        wpm = str(int(165 * rate))
        _run([exe, "-v", voice or "en-us", "-s", wpm, "-w", str(out), text], "espeak")
        return wav_seconds(out)

    if engine == "piper":
        exe = shutil.which("piper")
        if not exe:
            raise TTSError("piper is not installed (pip install piper-tts)")
        if not voice:
            raise TTSError("piper needs a voice model: --voice /path/to/en_US.onnx")
        raw = out.with_suffix(".raw.wav")
        proc = subprocess.run(
            [exe, "--model", voice, "--output_file", str(raw)],
            input=text, capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise TTSError(f"piper failed: {proc.stderr.strip()[:400]}")
        _to_wav(raw, out)
        raw.unlink(missing_ok=True)
        return wav_seconds(out)

    if engine == "kokoro":
        try:
            import numpy as np
            from kokoro import KPipeline
        except Exception as exc:  # pragma: no cover - optional dependency
            raise TTSError(f"kokoro is not installed: {exc}")
        pipeline = KPipeline(lang_code=(voice.split(":")[0] or "a"))
        voice_name = voice.split(":", 1)[1] if ":" in voice else (voice or "af_heart")
        chunks = []
        for _, _, audio in pipeline(text, voice=voice_name, speed=rate):
            chunks.append(np.asarray(audio, dtype=np.float32))
        if not chunks:
            raise TTSError("kokoro returned no audio")
        audio = np.concatenate(chunks)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
        with wave.open(str(out), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(24000)
            handle.writeframes(pcm.tobytes())
        normalised = out.with_suffix(".48k.wav")
        _to_wav(out, normalised)
        normalised.replace(out)
        return wav_seconds(out)

    if engine == "say":
        if not shutil.which("say"):
            raise TTSError("macOS 'say' is not available on this machine")
        tmp = out.with_suffix(".aiff")
        args = ["say", "-o", str(tmp)]
        if voice:
            args += ["-v", voice]
        args += [text]
        _run(args, "say")
        _to_wav(tmp, out)
        tmp.unlink(missing_ok=True)
        return wav_seconds(out)

    if engine == "command":
        if not command:
            raise TTSError("--tts-cmd is required with --tts command")
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as handle:
            handle.write(text)
            text_file = handle.name
        try:
            cmd = command.format(out=str(out), text_file=text_file, text=text)
            _run(["/bin/sh", "-c", cmd], "custom tts command")
            if not out.exists():
                raise TTSError(f"custom command did not write {out}")
            return wav_seconds(out)
        finally:
            Path(text_file).unlink(missing_ok=True)

    raise TTSError(f"unknown engine {engine!r}; choose from {', '.join(ENGINES)}")


def synth_all(script, out_dir: str | Path, engine: str, voice: str = "",
              rate: float = 1.0, command: str = "") -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for scene in script.scenes:
        path = out_dir / f"{scene.slug}.wav"
        if not path.exists() or path.stat().st_size == 0:
            synthesize(scene.narration, path, engine=engine, voice=voice, rate=rate, command=command)
        paths.append(path)
    return paths


def total_seconds(paths: list[Path], gap: float = 0.18) -> float:
    return sum(wav_seconds(p) for p in paths) + gap * max(0, len(paths) - 1)


def human_duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes}:{rest:04.1f}" if minutes else f"{rest:.1f}s"
