"""Tests that need nothing but python: parsing, timing, packaging."""

import json
import tempfile
import unittest
from pathlib import Path

from script2reel import captions, packaging, script as scriptmod, tts

SAMPLE = """---
title: Test Episode
aspect: 16:9
---

## Scene 1 - One
motion: zoom-in
narration: |
  First line of narration here.
  And a second sentence.

## Scene 2 - Two
motion: pan-left
duration: 3
narration: Second scene talks about money and time.
"""


class ParseTests(unittest.TestCase):
    def test_front_matter_and_scenes(self):
        parsed = scriptmod.parse_markdown(SAMPLE)
        self.assertEqual(parsed.title, "Test Episode")
        self.assertEqual(len(parsed.scenes), 2)
        self.assertEqual(parsed.scenes[0].motion, "zoom-in")
        self.assertIn("second sentence", parsed.scenes[0].narration)
        self.assertEqual(parsed.scenes[1].duration, 3.0)
        self.assertEqual(parsed.width, 1920)

    def test_text_before_first_scene_is_an_error(self):
        with self.assertRaises(scriptmod.ScriptError):
            scriptmod.parse_markdown("stray text\n## Scene 1\nnarration: hi")

    def test_unknown_motion_is_an_error(self):
        with self.assertRaises(scriptmod.ScriptError):
            scriptmod.parse_markdown("## S\nmotion: spin\nnarration: hi")

    def test_unclosed_front_matter(self):
        with self.assertRaises(scriptmod.ScriptError):
            scriptmod.parse_markdown("---\ntitle: x\n## Scene 1\nnarration: hi")

    def test_json_script(self):
        payload = {"title": "J", "scenes": [{"heading": "A", "narration": "hello there"}]}
        parsed = scriptmod.parse_json(json.dumps(payload))
        self.assertEqual(parsed.scenes[0].narration, "hello there")

    def test_validate_flags_missing_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.md"
            path.write_text("## Scene 1\nimage: nope.jpg\nnarration: hi\n", encoding="utf-8")
            with self.assertRaises(scriptmod.ScriptError):
                scriptmod.load(path)

    def test_shot_list(self):
        parsed = scriptmod.parse_markdown(SAMPLE)
        rows = scriptmod.shot_list(parsed)
        self.assertEqual([r["scene"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["slug"], "scene-001")


class CaptionTests(unittest.TestCase):
    def test_cues_cover_the_scene(self):
        cues = captions.time_cues("one two three four five six seven eight nine ten", 0.0, 6.0)
        self.assertTrue(cues)
        self.assertAlmostEqual(cues[0].start, 0.0, places=3)
        self.assertAlmostEqual(cues[-1].end, 6.0, places=2)
        for first, second in zip(cues, cues[1:]):
            self.assertLessEqual(first.end, second.start + 1e-6)

    def test_empty_text_has_no_cues(self):
        self.assertEqual(captions.time_cues("", 0, 3), [])

    def test_script_timeline_offsets_scenes(self):
        parsed = scriptmod.parse_markdown(SAMPLE)
        cues, starts = captions.time_script(parsed.scenes, [2.0, 3.0], gap=0.5)
        self.assertEqual(starts, [0.0, 2.5])
        self.assertLessEqual(cues[-1].end, 5.5)

    def test_srt_and_ass_render(self):
        cues = [captions.Cue(0.0, 1.5, "hello"), captions.Cue(1.5, 3.0, "world")]
        srt = captions.to_srt(cues)
        self.assertIn("00:00:00,000 --> 00:00:01,500", srt)
        ass = captions.to_ass(cues, 1920, 1080)
        self.assertIn("Dialogue: 0,0:00:00.00,0:00:01.50", ass)
        self.assertIn("PlayResX: 1920", ass)


class PackagingTests(unittest.TestCase):
    def test_chapters_start_at_zero(self):
        lines = packaging.chapters([0.0, 65.4, 130.0], ["Hook", "Two", "Three"])
        self.assertEqual(lines[0], "0:00 Hook")
        self.assertEqual(lines[1], "1:05 Two")

    def test_keywords_skip_stopwords(self):
        words = packaging.keywords("the trial is a trial and the trial renews", limit=5)
        self.assertIn("trial", words)
        self.assertNotIn("the", words)

    def test_wrap_limits_lines(self):
        lines = packaging.wrap("one two three four five six seven eight", width=10, max_lines=2)
        self.assertLessEqual(len(lines), 2)

    def test_title_length_note(self):
        self.assertTrue(packaging.title_checks("x" * 120))


class VoiceTests(unittest.TestCase):
    def test_silence_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            tts.write_silence(path, 1.25)
            self.assertAlmostEqual(captions.wav_duration(path), 1.25, places=2)

    def test_estimate_grows_with_text(self):
        self.assertLess(tts.estimate_seconds("one word"), tts.estimate_seconds("one two three four"))


if __name__ == "__main__":
    unittest.main()
