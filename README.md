# script2reel

Turn a written script into a finished narrated video: shot list, voiceover, synced
captions, ffmpeg assembly, thumbnail and publishing sheet. One small text file in,
one MP4 out. No API keys, no paid services, no accounts.

```bash
git clone https://github.com/hrahmedsalah60-alt/script2reel
cd script2reel
python -m script2reel.cli demo      # builds a 40 second sample with no assets and no voice engine
```

## The problem

Making a documentary or explainer video is mostly a chain of boring, breakable
steps: write the script, split it into shots, generate the art, record a voice,
cut the voice to the pictures, time the captions, render, then write the title,
description and chapters. Every AI video tool on the market wants to do all of
that inside its own editor and its own subscription, and many of them stop at a
30 second clip. The rest of us keep rebuilding the same pipeline out of ffmpeg
commands in a notebook.

script2reel is that pipeline, written down and tested. The approach comes from a
real documentary channel: 8 to 10 minute episodes, 100+ shots each, stills with
slow camera moves, a local voice model and burned captions. This repository is
that workflow turned into a tool anyone can run. It is deliberately boring:
plain Python, ffmpeg, text files you can diff, and no vendor.

## What it does

| Stage | Command | Output |
| --- | --- | --- |
| Parse the script | `s2r shots` | `shots.json`: one row per scene, ready to feed an image or video tool |
| Voiceover | `s2r build --engine piper` | one wav per scene, measured to the millisecond |
| Captions | part of `build` | `captions.srt` and burned-in `captions.ass` |
| Assembly | part of `build` | 1080p MP4 with motion, voice, captions, normalised audio |
| Shorts | `s2r short` | 9:16 vertical cut with its own captions |
| Packaging | `s2r package` | title check, description with chapters, keywords, thumbnail |

Everything is driven by one script file. Change the script, run `build` again,
get a new cut.

## Requirements

- Python 3.9 or newer (standard library only; no pip install needed)
- ffmpeg and ffprobe on your PATH, built with libx264 and libass
- A voice engine, if you want real narration (see [Voices](#voices))

macOS: `brew install ffmpeg`. Debian/Ubuntu: `sudo apt install ffmpeg`.

## Install

```bash
git clone https://github.com/hrahmedsalah60-alt/script2reel
cd script2reel
python -m script2reel.cli doctor     # checks ffmpeg, voice engines, fonts
```

Optional, to get the `s2r` command:

```bash
pip install -e .
s2r doctor
```

## The script format

One file, plain text, readable in any editor:

```markdown
---
title: The Free Trial That Renews Itself
aspect: 16:9
voice: kokoro:af_heart
---

## Scene 1 - Hook
motion: zoom-in
image: assets/01-hook.jpg
notes: A calendar page turning, a card being charged.
narration: |
  A free trial is not a gift. It is a decision you make once and forget
  about, and forgetting is the business model.
```

Scene keys:

| Key | Meaning |
| --- | --- |
| `narration` | what the voice says. An indented block, or one line |
| `image` | still for the scene. A slow camera move is applied to it |
| `video` | clip for the scene instead of a still (looped and trimmed to the voice) |
| `motion` | `zoom-in` (default), `zoom-out`, `pan-left`, `pan-right`, `static` |
| `duration` | seconds, only if the scene has no narration |
| `notes` | the shot description. Goes into `shots.json` for your image tool |
| `transition` | kept in the shot list for now; assembly cuts |

Front matter keys: `title`, `aspect` (`16:9`, `9:16`, `1:1`), `voice`, `series`.

JSON scripts work too, which is handy when another program writes them:

```json
{"title": "Episode", "scenes": [{"heading": "Hook", "narration": "Text.", "motion": "zoom-in"}]}
```

## Commands

```bash
s2r doctor                                  # what is installed and what is missing
s2r shots examples/demo/script.md --out shots.json
s2r build examples/demo/script.md --placeholders      # time the script before the art exists
s2r build examples/demo/script.md --engine piper --voice en_US-lessac-medium.onnx
s2r short examples/demo/script.md --start 21 --length 28
s2r package examples/demo/script.md
s2r demo                                    # 40 second sample, no assets, no voice engine
```

`build` writes:

```
build/<episode>/shots.json       shot list
build/<episode>/voice/*.wav      one file per scene
build/<episode>/captions.srt     subtitles you can upload
build/<episode>/captions.ass     the burned-in version
build/<episode>/package.md       title, description, chapters, keywords, short picks
out/<episode>.mp4                captioned master
out/<episode>-clean.mp4          same cut without captions (source for shorts)
out/<episode>-thumb.png          thumbnail
```

`--placeholders` fills scenes that have no art yet with plain colour cards, so
you can hear the pacing and fix the script before spending an hour on images.

## Voices

The engine is an adapter. Anything that writes a wav works.

| `--engine` | What it needs | Notes |
| --- | --- | --- |
| `none` | nothing | silence with the right length. For timing, tests, and silent cuts |
| `espeak` | `espeak-ng` | instant and robotic. Fine for scratch tracks |
| `piper` | `piper` plus an `.onnx` voice | natural, fast, offline, CPU only |
| `kokoro` | `pip install -e ".[kokoro]"` | natural, offline; 82M parameter model |
| `say` | macOS | built into macOS |
| `command` | your own tool | `--tts-cmd 'mytts --out {out} --text {text_file}'` |

Check the licence of the voice model, not just the engine: some popular models
are research-only and cannot be used in a monetised video. `docs/voice-licensing.md`
has the specifics and the questions to ask before you publish.

Captions come from the measured voice duration, so they stay in sync with any
engine, including one that does not report timings. For word-accurate timing
install `faster-whisper` (`pip install -e ".[align]"`) and call
`captions.align_with_whisper`.

## How the video is built

Three ffmpeg passes, each one inspectable:

1. **Segments.** Every scene becomes its own MP4: the still is upscaled, then
   `zoompan` drifts it slowly (or pans it) for exactly the length of that
   scene's voice line.
2. **Join.** Segments are concatenated with the concat demuxer; the voice wavs
   are concatenated with a short silence between scenes.
3. **Finish.** Captions are burned with libass, audio is normalised to -16 LUFS,
   and the result is encoded to H.264/AAC with `+faststart`.

Details and the exact filter chains are in `docs/pipeline.md`.

## Limits, stated honestly

- Stills with camera moves are not motion footage. If you need real movement,
  put generated or licensed clips in `video:` and the pipeline cuts them to the
  voice like anything else.
- Caption timing is estimated from text weight, not from forced alignment. It is
  good enough to read; it is not frame-accurate karaoke. Use whisper alignment if
  you need that.
- No transitions yet: every cut is a hard cut. That is deliberate for the
  documentary look, and it is the next thing on the list.
- One language per run, English-oriented caption chunking. The script format is
  not English-specific; the chunking heuristics assume spaces between words.

## Project layout

```
script2reel/
  cli.py         command line
  script.py      script parser, validation, shot list
  tts.py         voice engines
  captions.py    timing, SRT, ASS
  render.py      ffmpeg passes
  packaging.py   titles, chapters, keywords, thumbnail
examples/demo/   a real script to build
tests/           python only, no ffmpeg needed
docs/            pipeline notes and voice licensing
```

## Tests

```bash
python -m unittest discover -s tests
```

Parsing, timing, caption files, packaging and the voice adapters are covered.
Rendering is verified by building the demo.

## Contributing

Issues and pull requests are welcome. Small, focused changes with a test are the
easiest to accept. If you add a voice engine, keep it optional and document its
licence.

## License

MIT. See `LICENSE`.
