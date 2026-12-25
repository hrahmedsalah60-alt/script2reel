"""Assembly with ffmpeg: stills with motion, voice track, burned captions.

Three passes, each one easy to inspect on its own:

1. per-scene segment  - image with a slow camera move, or a video clip, cut
                        to the measured voice length
2. concat + audio     - segments joined, voice wavs joined with a short gap
3. final mux          - captions burned in, audio normalised, mp4 out
"""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

FPS = 30
ZOOM_AMOUNT = 0.16
SAMPLE_RATE = 48000


class RenderError(RuntimeError):
    pass


def check() -> list[str]:
    """Return the problems that would stop a render (empty means ready)."""
    problems = []
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            problems.append(f"{tool} not found on PATH")
    return problems


def run(args: list[str], what: str, cwd: Path | None = None) -> None:
    proc = subprocess.run(args, capture_output=True, text=True, cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise RenderError(f"{what} failed ({proc.returncode}):\n{proc.stderr.strip()[:800]}")


def probe_duration(path: str | Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def motion_filter(motion: str, width: int, height: int, seconds: float, fps: int = FPS) -> str:
    frames = max(2, int(round(seconds * fps)))
    step = ZOOM_AMOUNT / frames
    top = 1.0 + ZOOM_AMOUNT
    upscale = f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,crop={width * 2}:{height * 2}"

    if motion == "static":
        return f"{upscale},zoompan=z='1.02':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
    if motion == "zoom-out":
        return (
            f"{upscale},zoompan=z='max({top}-{step:.6f}*on,1.0)':"
            f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
        )
    if motion == "pan-left":
        return (
            f"{upscale},zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':"
            f"y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
        )
    if motion == "pan-right":
        return (
            f"{upscale},zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':"
            f"y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
        )
    # default: zoom-in
    return (
        f"{upscale},zoompan=z='min(1.0+{step:.6f}*on,{top})':"
        f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
    )


def build_segment(source: str | Path, motion: str, seconds: float, out: str | Path,
                  width: int, height: int, fps: int = FPS) -> Path:
    source, out = Path(source), Path(out)
    frames = max(2, int(round(seconds * fps)))
    if source.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"}:
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},format=yuv420p"
        )
        args = ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(source),
                "-t", f"{seconds:.3f}", "-vf", vf]
    else:
        args = ["ffmpeg", "-y", "-v", "error", "-i", str(source),
                "-vf", motion_filter(motion, width, height, seconds, fps),
                "-frames:v", str(frames)]
    args += ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-pix_fmt", "yuv420p", "-r", str(fps), str(out)]
    run(args, f"segment {out.name}")
    return out


def write_silence(path: str | Path, seconds: float, sample_rate: int = SAMPLE_RATE) -> Path:
    path = Path(path)
    frames = max(1, int(seconds * sample_rate))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(b"\x00\x00" * frames)
    return path


def concat_segments(segments: list[Path], out: Path, workdir: Path) -> Path:
    listing = workdir / "segments.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in segments), encoding="utf-8")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing.name,
         "-c", "copy", str(Path(out).resolve())], "concat segments", cwd=workdir)
    return out


def concat_audio(voices: list[Path], out: Path, gap: float, workdir: Path) -> Path:
    if len(voices) == 1:
        shutil.copyfile(voices[0], out)
        return out
    silence = write_silence(workdir / "gap.wav", gap)
    pieces: list[str] = []
    for i, voice in enumerate(voices):
        pieces.append(f"file '{Path(voice).name}'")
        if i != len(voices) - 1:
            pieces.append(f"file '{silence.name}'")
    listing = workdir / "voices.txt"
    listing.write_text("\n".join(pieces) + "\n", encoding="utf-8")
    # copy the wavs next to the listing so relative names resolve
    for voice in voices:
        target = workdir / Path(voice).name
        if Path(voice).resolve() != target.resolve():
            shutil.copyfile(voice, target)
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing.name,
         "-c:a", "pcm_s16le", str(Path(out).resolve())], "concat voice", cwd=workdir)
    return out


def finalise(video: Path, audio: Path, captions: Path | None, out: Path, workdir: Path,
             loudnorm: bool = True) -> Path:
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(Path(video).resolve()),
            "-i", str(Path(audio).resolve())]
    if captions is not None:
        args += ["-vf", f"ass={Path(captions).resolve()}"]
    args += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "medium",
             "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    if loudnorm:
        args += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
    args += ["-shortest", "-movflags", "+faststart", str(Path(out).resolve())]
    run(args, "final mux", cwd=workdir)
    return out


def vertical(src: Path, out: Path, start: float, seconds: float, captions: Path | None,
             workdir: Path, width: int = 1080, height: int = 1920, fit: str = "crop") -> Path:
    """Cut a 9:16 short out of the finished video, captions burned again."""
    if fit == "pad":
        base = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black")
    else:
        base = f"crop=ih*9/16:ih,scale={width}:{height}"
    vf = base + (f",ass={Path(captions).resolve()}" if captions is not None else "")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
         "-i", str(Path(src).resolve()), "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "19",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", str(Path(out).resolve())],
        "vertical short", cwd=workdir)
    return out


def burn(video: Path, captions: Path, out: Path, workdir: Path) -> Path:
    """Burn captions onto a finished video without touching its audio."""
    run(["ffmpeg", "-y", "-v", "error", "-i", str(Path(video).resolve()),
         "-vf", f"ass={Path(captions).resolve()}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "copy", "-movflags", "+faststart", str(Path(out).resolve())],
        "burn captions", cwd=workdir)
    return out
