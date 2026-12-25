"""Everything around the video file: shot list, chapters, keywords, thumbnail.

None of this calls an API. It reads the script and the measured timings, and
writes the pieces a publishing workflow needs.
"""

from __future__ import annotations

import re
from pathlib import Path

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at",
    "for", "with", "from", "by", "as", "is", "are", "was", "were", "be", "been",
    "it", "its", "this", "that", "these", "those", "you", "your", "we", "our",
    "they", "their", "he", "she", "his", "her", "i", "my", "me", "not", "no",
    "do", "does", "did", "so", "than", "then", "there", "here", "what", "when",
    "which", "who", "how", "why", "will", "would", "can", "could", "should",
    "about", "into", "over", "under", "just", "more", "most", "very", "one",
    "two", "all", "any", "some", "out", "up", "down", "off", "every", "each",
}


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "episode"


def chapters(starts: list[float], headings: list[str]) -> list[str]:
    """YouTube chapter lines. The first chapter must start at 0:00."""
    lines = []
    for i, (start, heading) in enumerate(zip(starts, headings)):
        total = 0 if i == 0 else int(round(start))
        lines.append(f"{total // 60}:{total % 60:02d} {heading}")
    return lines


def keywords(text: str, limit: int = 15) -> list[str]:
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in STOPWORDS and len(w) > 2]
    counts: dict[str, int] = {}
    for word in words:
        counts[word] = counts.get(word, 0) + 1
    for first, second in zip(words, words[1:]):
        phrase = f"{first} {second}"
        counts[phrase] = counts.get(phrase, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    repeated = [word for word, count in ranked if count > 1]
    singles = [word for word, count in ranked if count == 1]
    return (repeated + singles)[:limit]


def title_checks(title: str) -> list[str]:
    notes = []
    if len(title) > 100:
        notes.append(f"title is {len(title)} characters; YouTube cuts it off at 100")
    elif len(title) > 70:
        notes.append(f"title is {len(title)} characters; only about 70 show on most screens")
    if title.isupper():
        notes.append("all-caps titles read as shouting; sentence case performs better")
    return notes


def shorts_picks(scenes, limit: int = 3) -> list[dict]:
    """Scenes most likely to stand alone as a vertical short."""
    scored = []
    for scene in scenes:
        words = len(scene.narration.split())
        if 25 <= words <= 110:
            scored.append({"heading": scene.heading, "words": words,
                           "seconds": round(words / 2.6), "narration": scene.narration})
    return scored[:limit]


def description(script, start_times: list[float], tags: list[str]) -> str:
    hook = script.scenes[0].narration if script.scenes else ""
    body = [
        hook,
        "",
        "Chapters:",
        *chapters(start_times, [scene.heading for scene in script.scenes]),
        "",
        "Made with script2reel - an open-source script-to-video pipeline.",
    ]
    if tags:
        body += ["", "Topics: " + ", ".join(tags)]
    return "\n".join(body)


def package_text(script, start_times: list[float], total: float) -> str:
    tags = keywords(" ".join(scene.narration for scene in script.scenes))
    notes = title_checks(script.title)
    lines = [
        f"# {script.title}",
        "",
        f"Runtime: {int(total // 60)}:{int(total % 60):02d} - "
        f"{len(script.scenes)} scenes - {script.aspect}",
        "",
        "## Title",
        script.title,
        "",
    ]
    lines += [f"- {note}" for note in notes] or ["- length is fine"]
    lines += ["", "## Description", "", description(script, start_times, tags), ""]
    lines += ["## Chapters", ""] + [f"- {c}" for c in chapters(start_times, [s.heading for s in script.scenes])]
    lines += ["", "## Keywords", "", ", ".join(tags), ""]
    picks = shorts_picks(script.scenes)
    if picks:
        lines += ["## Short candidates", ""]
        for pick in picks:
            lines.append(f"- {pick['heading']} (~{pick['seconds']}s, {pick['words']} words)")
        lines.append("")
    return "\n".join(lines)


FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


def find_font() -> str | None:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return path
    return None


def wrap(text: str, width: int = 16, max_lines: int = 3) -> list[str]:
    words, lines, current = text.split(), [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines


def thumbnail(source: Path, title: str, out: Path, workdir: Path, accent: str = "0xB3261E",
              width: int = 1280, height: int = 720) -> Path:
    """A readable thumbnail from one still: dark grade, accent bar, big title."""
    from .render import run

    font = find_font()
    lines = wrap(title.upper(), width=16, max_lines=3)
    size = 86 if len(lines) < 3 else 74
    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        "eq=brightness=-0.10:saturation=0.92",
        f"drawbox=x=0:y=0:w={width}:h={height}:color=black@0.42:t=fill",
        f"drawbox=x=72:y=132:w=176:h=10:color={accent}@1:t=fill",
    ]
    y = 180
    for i, line in enumerate(lines):
        text_file = workdir / f"thumb-line-{i}.txt"
        text_file.write_text(line, encoding="utf-8")
        font_arg = f"fontfile={font}:" if font else ""
        filters.append(
            f"drawtext={font_arg}textfile={text_file.name}:fontcolor=white:fontsize={size}:"
            f"x=72:y={y}:borderw=5:bordercolor=black@0.85:line_spacing=14"
        )
        y += size + 26
    filters.append(f"drawbox=x=72:y={y + 18}:w=420:h=8:color={accent}@1:t=fill")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(source.resolve()), "-vf", ",".join(filters),
         "-frames:v", "1", str(out.resolve())], "thumbnail", cwd=workdir)
    return out
