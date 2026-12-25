"""Turn narration into timed captions (SRT and burned-in ASS).

Timing comes from the voice track: every scene has a measured duration, and
its words are spread across that duration by an estimated speaking weight
(vowels plus word length). That is accurate enough for readable caption
chunks and needs no model. If you have ``faster-whisper`` installed you can
use ``--align whisper`` for word-accurate timing.
"""

from __future__ import annotations

import re
import wave
from dataclasses import dataclass
from pathlib import Path

VOWELS = "aeiouyAEIOUY"


@dataclass
class Cue:
    start: float
    end: float
    text: str


def spoken_weight(word: str) -> float:
    """Rough syllable weight, so long words get more of the scene's time."""
    letters = re.sub(r"[^A-Za-z']", "", word)
    if not letters:
        return 0.0
    syllables = sum(1 for ch in letters if ch in VOWELS)
    return max(1.0, syllables * 1.0 + len(letters) * 0.12)


def wav_duration(path: str | Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def time_cues(text: str, start: float, duration: float, max_chars: int = 42,
              max_words: int = 9, max_seconds: float = 3.2) -> list[Cue]:
    """Split narration into caption chunks and place them inside one scene."""
    words = text.split()
    if not words or duration <= 0:
        return []
    weights = [spoken_weight(w) for w in words]
    total = sum(weights) or 1.0
    cues: list[Cue] = []
    cursor = start
    chunk: list[str] = []
    chunk_weight = 0.0
    per_weight = duration / total

    def flush() -> None:
        nonlocal cursor, chunk, chunk_weight
        if not chunk:
            return
        span = chunk_weight * per_weight
        cues.append(Cue(start=cursor, end=min(start + duration, cursor + span), text=" ".join(chunk)))
        cursor += span
        chunk = []
        chunk_weight = 0.0

    for word, weight in zip(words, weights):
        candidate = " ".join(chunk + [word])
        too_long = (
            len(chunk) >= max_words
            or len(candidate) > max_chars
            or (chunk_weight + weight) * per_weight > max_seconds
        )
        if chunk and too_long:
            flush()
        chunk.append(word)
        chunk_weight += weight
    flush()

    if cues:
        cues[-1].end = max(cues[-1].end, start + duration)
    return cues


def time_script(scenes, durations: list[float], gap: float = 0.18) -> tuple[list[Cue], list[float]]:
    """Lay every scene's captions on the global timeline.

    ``durations`` are the measured voice durations. Returns the cues and the
    start time of each scene, which packaging uses for chapters.
    """
    cues: list[Cue] = []
    starts: list[float] = []
    clock = 0.0
    for scene, duration in zip(scenes, durations):
        starts.append(clock)
        cues.extend(time_cues(scene.narration, clock, duration))
        clock += duration + gap
    return cues, starts


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def _srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    whole = int(secs)
    millis = int(round((secs - whole) * 1000))
    if millis == 1000:
        whole, millis = whole + 1, 0
    return f"{int(hours):02d}:{int(minutes):02d}:{whole:02d},{millis:03d}"


def to_srt(cues: list[Cue]) -> str:
    lines = []
    for i, cue in enumerate(cues, start=1):
        lines.append(str(i))
        lines.append(f"{_srt_time(cue.start)} --> {_srt_time(cue.end)}")
        lines.append(cue.text)
        lines.append("")
    return "\n".join(lines)


def to_ass(cues: list[Cue], width: int, height: int, font: str = "DejaVu Sans",
           size_ratio: float = 0.052, uppercase: bool = False) -> str:
    """Burned-in captions: bottom third, bold, outlined, readable on any frame."""
    font_size = int(height * size_ratio)
    outline = max(2, int(font_size * 0.10))
    shadow = max(1, int(font_size * 0.05))
    margin_v = int(height * 0.09)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{font_size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,{int(width*0.07)},{int(width*0.07)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for cue in cues:
        text = cue.text.upper() if uppercase else cue.text
        text = text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        events.append(
            f"Dialogue: 0,{_ass_time(cue.start)},{_ass_time(cue.end)},Caption,,0,0,0,,{text}"
        )
    return header + "\n".join(events) + "\n"


def align_with_whisper(audio_path: str | Path, text: str, start: float) -> list[Cue]:
    """Optional word-accurate timing with faster-whisper.

    Returns an empty list when the package is not installed; callers fall back
    to estimated timing.
    """
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception:
        return []
    model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio_path), word_timestamps=True, language="en")
    cues: list[Cue] = []
    for segment in segments:
        for word in getattr(segment, "words", []) or []:
            cues.append(Cue(start=start + word.start, end=start + word.end, text=word.word.strip()))
    if not cues:
        return []
    merged: list[Cue] = []
    for cue in cues:
        if merged and len(merged[-1].text) + len(cue.text) < 40 and cue.end - merged[-1].start < 3.0:
            merged[-1].text = f"{merged[-1].text} {cue.text}"
            merged[-1].end = cue.end
        else:
            merged.append(Cue(start=cue.start, end=cue.end, text=cue.text))
    return merged
