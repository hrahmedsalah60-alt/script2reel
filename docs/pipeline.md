# How a script becomes a video

`script2reel` is five small stages. Each one writes files you can open and check
before the next stage runs, which is the whole point: when a render looks wrong,
you know which stage to look at.

```
script.md
   |
   +-- script.py    parse, validate, shot list -> shots.json
   |
   +-- tts.py       narration -> build/<ep>/voice/scene-001.wav ...
   |
   +-- captions.py  durations + text -> captions.srt, captions.ass
   |
   +-- render.py    segments -> concat -> captions + audio -> out/<ep>.mp4
   |
   +-- packaging.py title, description, chapters, keywords, thumbnail
```

## 1. Parse

`script.py` reads the markdown dialect into `Script` and `Scene` objects, checks
that every scene has narration or a duration, that media files exist, and that
motion names are known. Errors carry line numbers.

`shot_list()` turns the same data into the rows an image or video tool needs:
scene number, heading, shot description, motion, media path, word count and the
narration itself. That is the hand-off point to whatever generates your art.

## 2. Voice

`tts.py` writes one 16-bit mono 48 kHz wav per scene. Per-scene files are what
make the rest of the pipeline simple: the length of each wav is the length of
that scene, so the cut follows the voice instead of the voice being squeezed
into a fixed timeline.

`none` writes silence of the estimated length (words / 2.6 per second). That is
not a placeholder for laziness: it lets you time an entire episode, check the
pacing and render a cut before any voice exists, and it makes the pipeline
testable on a machine with no voice model installed.

## 3. Captions

Word timing inside a scene is proportional to a spoken weight (vowel count plus
word length), which is much closer to real speech than an even split. Words are
grouped into chunks of at most 9 words, 42 characters and 3.2 seconds, which is
the range that reads comfortably at 1080p.

Two outputs:

- `captions.srt` for uploading as a subtitle track
- `captions.ass` for burning, styled once for the whole episode: bold, white,
  outlined, bottom third, margins set as a fraction of frame height so the same
  style works at any resolution

`align_with_whisper()` replaces the estimate with word timings from
`faster-whisper` when that package is installed. It returns an empty list when it
is not, and the caller keeps the estimate.

## 4. Render

Three passes.

**Segments.** For each scene:

```
ffmpeg -i still.jpg -vf "scale=3840:2160:force_original_aspect_ratio=increase,
  crop=3840:2160,
  zoompan=z='min(1.0+step*on,1.16)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':
    d=FRAMES:s=1920x1080:fps=30" -frames:v FRAMES ...
```

Upscaling to twice the target before `zoompan` keeps the drift smooth instead of
stepping through pixels. `step` is `0.16 / frames`, so every zoom covers the same
amount no matter how long the scene is. Pans hold a fixed 1.12 zoom and move `x`
across the frame; `static` holds a barely-there 1.02 so the frame still feels
alive.

Video sources are looped with `-stream_loop -1` and trimmed to the scene length,
so a 4 second generated clip can cover a 9 second line.

**Join.** The concat demuxer joins segments without re-encoding (they share
codec, resolution and frame rate), and joins the voice wavs with a configurable
silence between scenes.

**Finish.** Captions are burned with libass, audio runs through `loudnorm` to
-16 LUFS (YouTube's reference), and the file is encoded to H.264/AAC with
`+faststart` so it plays before it finishes downloading.

The clean master (`out/<ep>-clean.mp4`) is written before captions are burned.
Shorts are cut from it, so a vertical crop never slices a 16:9 caption in half.

## 5. Shorts

`s2r short --start 21 --length 28` takes a window of the clean master, crops the
centre 9:16 (or pads it, with `--fit pad`), scales to 1080x1920, and burns a new
caption track generated for that window: uppercase, smaller relative size,
higher in frame so platform UI does not cover it.

## 6. Packaging

`package.md` collects the things you need at upload time and forget to prepare:
the title with its character count checked against YouTube's display width, a
description with the hook line and chapter timestamps computed from the real
scene starts, keywords ranked from the narration with stopwords removed, and the
scenes most likely to survive as a standalone short.

`thumbnail()` builds a 1280x720 thumbnail from one still: dark grade, accent bar,
and the title set in three lines at most, sized so it is readable on a phone.
