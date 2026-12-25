"""Command line entry point: s2r <command>."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from . import captions as caps
from . import packaging, render, script as scriptmod, tts

DEMO_SCRIPT = """---
title: The Free Trial That Renews Itself
series: DEMO
aspect: 16:9
---

## Scene 1 - Hook
motion: zoom-in
notes: A calendar page turning, a card being charged.
narration: |
  A free trial is not a gift. It is a decision you make once and forget
  about, and forgetting is the business model.

## Scene 2 - The trick
motion: pan-right
notes: A phone screen with a countdown timer.
narration: |
  Thirty days sounds generous. But the clock starts the moment you sign up,
  not the moment you start using it, and the reminder email lands three days
  before the charge.

## Scene 3 - The maths
motion: zoom-out
notes: Coins stacking, then a single coin rolling away.
narration: |
  Twelve dollars a month is a small number. Twelve months is a hundred and
  forty four dollars, and most people never add it up.

## Scene 4 - What to do
motion: static
notes: A hand cancelling a subscription, seen from behind.
narration: |
  Put the end date in your calendar the day you sign up. If the trial is
  worth keeping, you will still want it in thirty days.
"""


def _slug(script) -> str:
    return packaging.slugify(script.title)


def _voice_from_script(script, args):
    engine = args.engine
    voice = args.voice
    spec = getattr(script, "voice", "") or ""
    if ":" in spec:
        head, tail = spec.split(":", 1)
        if head in tts.ENGINES:
            engine = engine or head
            voice = voice or tail
    return engine or "none", voice or ""


def _ensure_media(script, build_dir: Path, placeholders: bool) -> list[Path]:
    sources: list[Path] = []
    missing = []
    for scene in script.scenes:
        if scene.source is None:
            missing.append(scene)
            sources.append(None)  # type: ignore[arg-type]
            continue
        path = script.resolve(scene.source)
        if not path.exists():
            missing.append(scene)
            sources.append(None)  # type: ignore[arg-type]
            continue
        sources.append(path)
    if not missing:
        return sources
    if not placeholders:
        names = ", ".join(scene.heading for scene in missing)
        raise SystemExit(
            f"missing media for: {names}\n"
            f"Add an 'image:' or 'video:' line to each scene, or run with "
            f"--placeholders to time the script before the art exists."
        )
    cards = build_dir / "cards"
    cards.mkdir(parents=True, exist_ok=True)
    for i, scene in enumerate(script.scenes):
        if sources[i] is not None:
            continue
        card = cards / f"{scene.slug}.png"
        if not card.exists():
            colour = ["0x1b1b1f", "0x22242a", "0x2a2226", "0x1f2626"][i % 4]
            render.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", f"color=c={colour}:s={script.width}x{script.height}:d=1",
                 "-frames:v", "1", str(card.resolve())],
                "placeholder card",
            )
        sources[i] = card
    return sources


def cmd_doctor(args) -> int:
    print(f"script2reel {__version__}")
    problems = render.check()
    print(f"ffmpeg: {'ok' if not problems else 'MISSING'}")
    for problem in problems:
        print(f"  - {problem}")
    engines = tts.available_engines()
    print("voice engines:")
    for name, ok in engines.items():
        print(f"  {name:8s} {'ready' if ok else 'not installed'}")
    font = packaging.find_font()
    print(f"thumbnail font: {font or 'none found (thumbnails still render with a default font)'}")
    return 1 if problems else 0


def cmd_shots(args) -> int:
    script = scriptmod.load(args.script)
    rows = scriptmod.shot_list(script)
    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"wrote {args.out} ({len(rows)} shots)")
    else:
        for row in rows:
            print(f"{row['scene']:02d}  {row['heading']}")
            print(f"    shot:   {row['shot']}")
            print(f"    motion: {row['motion']}   words: {row['words']}")
            if row["media"]:
                print(f"    media:  {row['media']}")
    return 0


def _load_voice(script, build_dir: Path, args):
    engine, voice = _voice_from_script(script, args)
    voice_dir = build_dir / "voice"
    voices = tts.synth_all(script, voice_dir, engine, voice=voice,
                           rate=args.rate, command=args.tts_cmd or "")
    return voices, engine


def cmd_build(args) -> int:
    script = scriptmod.load(args.script)
    problems = render.check()
    if problems:
        raise SystemExit("cannot render: " + "; ".join(problems))

    slug = _slug(script)
    build_dir = Path(args.build_dir or f"build/{slug}")
    out_dir = Path(args.out_dir or "out")
    build_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    (build_dir / "shots.json").write_text(
        json.dumps(scriptmod.shot_list(script), indent=2, ensure_ascii=False), encoding="utf-8")

    voices, engine = _load_voice(script, build_dir, args)
    durations = [caps.wav_duration(p) for p in voices]
    cues, starts = caps.time_script(script.scenes, durations, gap=args.gap)

    ass_path = build_dir / "captions.ass"
    ass_path.write_text(caps.to_ass(cues, script.width, script.height), encoding="utf-8")
    (build_dir / "captions.srt").write_text(caps.to_srt(cues), encoding="utf-8")

    sources = _ensure_media(script, build_dir, args.placeholders)
    seg_dir = build_dir / "segments"
    seg_dir.mkdir(exist_ok=True)
    segments = []
    for scene, source, duration in zip(script.scenes, sources, durations):
        segments.append(render.build_segment(
            source, scene.motion, duration, seg_dir / f"{scene.slug}.mp4",
            script.width, script.height))
    silent = render.concat_segments(segments, seg_dir / "video.mp4", seg_dir)
    audio = render.concat_audio(voices, build_dir / "voice.wav", args.gap, build_dir)
    clean = render.finalise(silent, audio, None, out_dir / f"{slug}-clean.mp4", seg_dir)
    final = render.burn(clean, ass_path, out_dir / f"{slug}.mp4", build_dir)

    total = tts.total_seconds(voices, args.gap)
    (build_dir / "package.md").write_text(
        packaging.package_text(script, starts, total), encoding="utf-8")
    thumb_source = next((p for p in sources if p), None)
    if thumb_source:
        try:
            packaging.thumbnail(thumb_source, script.title,
                                out_dir / f"{slug}-thumb.png", build_dir)
        except render.RenderError as exc:
            print(f"thumbnail skipped: {exc}", file=sys.stderr)

    print(f"script:   {args.script}")
    print(f"voice:    {engine} -> {len(voices)} scenes, {tts.human_duration(total)}")
    print(f"captions: {len(cues)} cues ({build_dir / 'captions.srt'})")
    print(f"video:    {final}  ({render.probe_duration(final):.1f}s)")
    print(f"clean:    {clean}")
    print(f"package:  {build_dir / 'package.md'}")
    return 0


def cmd_short(args) -> int:
    script = scriptmod.load(args.script)
    slug = _slug(script)
    build_dir = Path(args.build_dir or f"build/{slug}")
    out_dir = Path(args.out_dir or "out")
    if not build_dir.exists():
        raise SystemExit(f"no build directory at {build_dir}; pass --build-dir")
    master = out_dir / f"{slug}-clean.mp4"
    if not master.exists():
        raise SystemExit(f"build the episode first: s2r build {args.script}")
    end = args.end or (args.start + args.length)
    window = end - args.start

    voices = sorted((build_dir / "voice").glob("*.wav"))
    durations = [caps.wav_duration(p) for p in voices]
    cues, _ = caps.time_script(script.scenes, durations, gap=args.gap)
    slice_cues = [
        caps.Cue(start=c.start - args.start, end=c.end - args.start, text=c.text)
        for c in cues if c.end > args.start and c.start < end
    ]
    short_ass = build_dir / "short.ass"
    short_ass.write_text(
        caps.to_ass(slice_cues, 1080, 1920, size_ratio=0.040, uppercase=True), encoding="utf-8")
    out = out_dir / f"{slug}-short-{int(args.start)}-{int(end)}.mp4"
    render.vertical(master, out, args.start, window, short_ass, build_dir, fit=args.fit)
    print(f"short: {out} ({window:.1f}s)")
    return 0


def cmd_package(args) -> int:
    script = scriptmod.load(args.script)
    slug = _slug(script)
    build_dir = Path(args.build_dir or f"build/{slug}")
    voices = sorted((build_dir / "voice").glob("*.wav"))
    if not voices:
        raise SystemExit("no voice track yet: run s2r build first")
    durations = [caps.wav_duration(p) for p in voices]
    _, starts = caps.time_script(script.scenes, durations, gap=args.gap)
    text = packaging.package_text(script, starts, sum(durations))
    path = build_dir / "package.md"
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"\nwrote {path}")
    return 0


def cmd_demo(args) -> int:
    build_dir = Path(args.build_dir or "build/demo")
    build_dir.mkdir(parents=True, exist_ok=True)
    script_path = build_dir / "script.md"
    script_path.write_text(DEMO_SCRIPT, encoding="utf-8")
    return cmd_build(argparse.Namespace(
        script=str(script_path), build_dir=str(build_dir), out_dir=args.out_dir or "out",
        engine="none", voice=None, rate=1.0, tts_cmd=None, gap=0.18, placeholders=True))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="s2r",
        description="Turn a written script into a finished narrated video: shot list, "
                    "voiceover, synced captions, ffmpeg assembly, thumbnails.",
    )
    parser.add_argument("--version", action="version", version=f"script2reel {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check ffmpeg, voice engines and fonts").set_defaults(func=cmd_doctor)

    shots = sub.add_parser("shots", help="print or write the shot list")
    shots.add_argument("script")
    shots.add_argument("--out", help="write JSON here instead of printing")
    shots.set_defaults(func=cmd_shots)

    build = sub.add_parser("build", help="voice + captions + render + packaging")
    build.add_argument("script")
    build.add_argument("--engine", choices=tts.ENGINES, help="voice engine (default: none)")
    build.add_argument("--voice", help="voice name or model path for the engine")
    build.add_argument("--rate", type=float, default=1.0, help="speaking rate multiplier")
    build.add_argument("--tts-cmd", help="command template for --engine command")
    build.add_argument("--gap", type=float, default=0.18, help="silence between scenes")
    build.add_argument("--placeholders", action="store_true",
                       help="generate colour cards for scenes with no media")
    build.add_argument("--build-dir")
    build.add_argument("--out-dir")
    build.set_defaults(func=cmd_build)

    short = sub.add_parser("short", help="cut a 9:16 short out of a built episode")
    short.add_argument("script")
    short.add_argument("--start", type=float, required=True)
    short.add_argument("--end", type=float)
    short.add_argument("--length", type=float, default=30.0)
    short.add_argument("--fit", choices=("crop", "pad"), default="crop")
    short.add_argument("--gap", type=float, default=0.18)
    short.add_argument("--build-dir")
    short.add_argument("--out-dir")
    short.set_defaults(func=cmd_short)

    package = sub.add_parser("package", help="rewrite the title/description/keywords sheet")
    package.add_argument("script")
    package.add_argument("--gap", type=float, default=0.18)
    package.add_argument("--build-dir")
    package.set_defaults(func=cmd_package)

    demo = sub.add_parser("demo", help="build a 4-scene sample with no media and no voice engine")
    demo.add_argument("--build-dir")
    demo.add_argument("--out-dir")
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
