"""Parse and validate an episode script.

A script is one small text file. Front matter between ``---`` lines holds
episode-level settings; every scene starts with ``## Heading`` and holds
``key: value`` lines. ``narration:`` takes an indented block.

    ---
    title: The Free Trial That Renews Itself
    aspect: 16:9
    ---

    ## Scene 1 - Hook
    image: assets/01.jpg
    motion: zoom-in
    narration: |
      Every year, free trials quietly move billions of dollars.

JSON scripts (``{"title": ..., "scenes": [...]}``) are also accepted, which is
handy when another program generates the script.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ASPECTS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

MOTIONS = ("zoom-in", "zoom-out", "pan-left", "pan-right", "static")

SCENE_RE = re.compile(r"^##\s+(?P<head>.+?)\s*$")
KEY_RE = re.compile(r"^(?P<key>[A-Za-z_]+):\s*(?P<value>.*)$")


class ScriptError(ValueError):
    """Raised with a line number when a script cannot be parsed."""


@dataclass
class Scene:
    index: int
    heading: str
    narration: str = ""
    image: str | None = None
    video: str | None = None
    motion: str = "zoom-in"
    transition: str = "cut"
    duration: float | None = None
    notes: str = ""

    @property
    def slug(self) -> str:
        return f"scene-{self.index:03d}"

    @property
    def source(self) -> str | None:
        return self.video or self.image


@dataclass
class Script:
    title: str
    scenes: list[Scene]
    aspect: str = "16:9"
    voice: str = ""
    series: str = ""
    source_path: Path | None = None
    meta: dict = field(default_factory=dict)

    @property
    def width(self) -> int:
        return ASPECTS[self.aspect][0]

    @property
    def height(self) -> int:
        return ASPECTS[self.aspect][1]

    @property
    def base_dir(self) -> Path:
        return self.source_path.parent if self.source_path else Path(".")

    def resolve(self, relative: str) -> Path:
        path = Path(relative)
        return path if path.is_absolute() else (self.base_dir / path)


def _clean_block(lines: list[str]) -> str:
    """Join an indented block, dropping the common indent and blank edges."""
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    indent = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
    out = [l[indent:].rstrip() for l in lines]
    return "\n".join(out).strip()


def _to_scene(index: int, heading: str, body: list[tuple[int, str]]) -> Scene:
    scene = Scene(index=index, heading=heading)
    narration: list[str] = []
    i = 0
    while i < len(body):
        lineno, raw = body[i]
        if not raw.strip():
            i += 1
            continue
        match = KEY_RE.match(raw.strip())
        if not match:
            raise ScriptError(
                f"line {lineno}: expected 'key: value' inside scene "
                f"'{heading}', got: {raw.strip()!r}"
            )
        key = match.group("key").lower()
        value = match.group("value").strip()
        i += 1
        block: list[str] = []
        while i < len(body) and (not body[i][1].strip() or body[i][1].startswith((" ", "\t"))):
            block.append(body[i][1])
            i += 1
        text = value if value and value != "|" else _clean_block(block)

        if key == "narration":
            narration.append(text)
        elif key == "image":
            scene.image = text
        elif key == "video":
            scene.video = text
        elif key == "motion":
            if text not in MOTIONS:
                raise ScriptError(
                    f"line {lineno}: unknown motion {text!r}; use one of {', '.join(MOTIONS)}"
                )
            scene.motion = text
        elif key == "transition":
            scene.transition = text
        elif key == "duration":
            try:
                scene.duration = float(text)
            except ValueError:
                raise ScriptError(f"line {lineno}: duration must be seconds, got {text!r}")
        elif key == "notes":
            scene.notes = text
        else:
            scene.notes = (scene.notes + " " + f"{key}: {text}").strip()

    scene.narration = " ".join(part.replace("\n", " ") for part in narration).strip()
    scene.narration = re.sub(r"\s+", " ", scene.narration)
    return scene


def parse_markdown(text: str, source_path: Path | None = None) -> Script:
    lines = text.splitlines()
    meta: dict[str, str] = {}
    start = 0

    # Front matter.
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                for raw in lines[1:i]:
                    match = KEY_RE.match(raw.strip())
                    if match:
                        meta[match.group("key").lower()] = match.group("value").strip()
                start = i + 1
                break
        else:
            raise ScriptError("front matter opened with '---' but never closed")

    scenes: list[Scene] = []
    heading: str | None = None
    body: list[tuple[int, str]] = []

    for lineno in range(start, len(lines)):
        raw = lines[lineno]
        match = SCENE_RE.match(raw)
        if match:
            if heading is not None:
                scenes.append(_to_scene(len(scenes) + 1, heading, body))
            heading = match.group("head")
            body = []
        elif heading is not None:
            body.append((lineno + 1, raw))
        elif raw.strip():
            raise ScriptError(
                f"line {lineno + 1}: text before the first '## Scene' heading: {raw.strip()!r}"
            )
    if heading is not None:
        scenes.append(_to_scene(len(scenes) + 1, heading, body))

    if not scenes:
        raise ScriptError("no scenes found; each scene starts with a '## Heading' line")

    title = meta.get("title") or scenes[0].heading
    aspect = meta.get("aspect", "16:9")
    if aspect not in ASPECTS:
        raise ScriptError(f"unknown aspect {aspect!r}; use one of {', '.join(ASPECTS)}")
    script = Script(
        title=title,
        scenes=scenes,
        aspect=aspect,
        voice=meta.get("voice", ""),
        series=meta.get("series", ""),
        source_path=source_path,
        meta=meta,
    )
    return script


def parse_json(text: str, source_path: Path | None = None) -> Script:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScriptError(f"invalid JSON script: {exc}")
    scenes = [
        Scene(
            index=i + 1,
            heading=item.get("heading", f"Scene {i + 1}"),
            narration=item.get("narration", ""),
            image=item.get("image"),
            video=item.get("video"),
            motion=item.get("motion", "zoom-in"),
            transition=item.get("transition", "cut"),
            duration=item.get("duration"),
            notes=item.get("notes", ""),
        )
        for i, item in enumerate(data.get("scenes", []))
    ]
    if not scenes:
        raise ScriptError("JSON script has no scenes")
    aspect = data.get("aspect", "16:9")
    if aspect not in ASPECTS:
        raise ScriptError(f"unknown aspect {aspect!r}")
    return Script(
        title=data.get("title", scenes[0].heading),
        scenes=scenes,
        aspect=aspect,
        voice=data.get("voice", ""),
        series=data.get("series", ""),
        source_path=source_path,
        meta=data,
    )


def load(path: str | Path) -> Script:
    path = Path(path)
    if not path.exists():
        raise ScriptError(f"script not found: {path}")
    text = path.read_text(encoding="utf-8")
    script = parse_json(text, path) if path.suffix.lower() == ".json" else parse_markdown(text, path)
    validate(script)
    return script


def validate(script: Script) -> None:
    problems: list[str] = []
    for scene in script.scenes:
        if not scene.narration and scene.duration is None:
            problems.append(f"{scene.heading}: needs narration or an explicit duration")
        if scene.image and scene.video:
            problems.append(f"{scene.heading}: set either image or video, not both")
        if scene.source and not script.resolve(scene.source).exists():
            problems.append(f"{scene.heading}: media not found: {scene.source}")
    if problems:
        raise ScriptError("script has problems:\n  - " + "\n  - ".join(problems))


def shot_list(script: Script) -> list[dict]:
    """The shot list: one row per scene, ready to hand to an image or video tool."""
    rows = []
    for scene in script.scenes:
        rows.append(
            {
                "scene": scene.index,
                "slug": scene.slug,
                "heading": scene.heading,
                "shot": scene.notes or scene.heading,
                "motion": scene.motion,
                "media": scene.source,
                "words": len(scene.narration.split()),
                "narration": scene.narration,
            }
        )
    return rows
