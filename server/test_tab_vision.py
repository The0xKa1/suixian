"""The optional visual reader lives in its own environment."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import local_ai
from local_process import RecognitionCancelled
from musicxml_reference import RecognitionError

FIXTURES = Path(__file__).parent / "fixtures"


def example(pairs):
    return [[{"x": .5, "y": .1, "height": .2, "frets": pairs}]]


class GuitarTests(unittest.TestCase):
    def test_preserves_simultaneous_strings_and_unison(self):
        pairs = [[1, 0], [2, 5], [4, 12]]
        ref, count = local_ai.tab_reference(example(pairs), 1, 4)
        self.assertEqual(count, 1)
        event, = ref["events"]
        self.assertEqual(event["frets"], pairs)
        self.assertEqual(event["midi"], [62, 64])
        self.assertEqual((event["beat"], event["position"]), (4, 1.5))

    def test_rejects_invalid_string_fret_or_chord(self):
        for pairs in ([], [[0, 1]], [[7, 0]], [[1, 25]], [[2, -1]], [[1, 5], [1, 7]], [[True, 3]]):
            with self.subTest(pairs=pairs), self.assertRaises(RecognitionError):
                local_ai.tab_reference(example(pairs), 0, 0)

    def test_mixed_only_reads_tab_and_requires_review(self):
        data = {"mixed": True, "rows": example([[3, 1]])}
        with patch("local_ai.check_tuning"), patch("local_ai.recognize_tab") as old:
            (ref, _), review = local_ai.read_guitar(data, None, None, 0, 0)
            old.assert_not_called()
            self.assertTrue(review)
            self.assertEqual(ref["events"][0]["midi"], [56])

    def test_cancellation_not_treated_as_disagreement(self):
        with patch("local_ai.check_tuning"), patch("local_ai.recognize_tab", side_effect=RecognitionCancelled):
            with self.assertRaises(RecognitionCancelled):
                local_ai.read_guitar({"mixed": False, "rows": example([[3, 1]])}, None, None, 0, 0)

    def test_missing_model_uses_legacy_route(self):
        with patch("local_ai.available", return_value=False), patch("local_ai.run_local") as child:
            self.assertIsNone(local_ai.analyze(Path("sheet.png"), 2))
            child.assert_not_called()

    @unittest.skipUnless(local_ai.available(), "run npm run setup:ai")
    def test_installed_reader_routes_real_prints(self):
        result = local_ai.analyze(FIXTURES / "standard-tab.png", 30)
        self.assertEqual(result["kind"], "tab")
        self.assertFalse(result["mixed"])
        ref, _ = local_ai.tab_reference(result["rows"], 0, 0)
        expected = json.loads((FIXTURES / "standard-tab-expected.json").read_text())["midi"]
        self.assertEqual([e["midi"][0] for e in ref["events"]], expected)
        self.assertEqual(local_ai.analyze(FIXTURES / "cucaracha-first-system.png", 30)["kind"], "staff")

    @unittest.skipUnless(local_ai.available(), "run npm run setup:ai")
    def test_small_mixed_raster_reads_double_digits_and_chords(self):
        data = local_ai.analyze(FIXTURES / "mixed-tab-small.png", 20)
        self.assertTrue(data["mixed"])
        self.assertEqual([col["frets"] for col in data["rows"][0]],
                         [[[1, 0]], [[2, 12], [4, 2]], [[5, 4]]])

    @unittest.skipUnless(local_ai.available(), "run npm run setup:ai")
    def test_seven_strings_cannot_be_relabelled_as_six(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "strings.pgm"
            path.write_bytes(b"P5\n240 120\n255\n" + b"".join(
                bytes([0 if y in range(15, 106, 15) else 255]) * 240 for y in range(120)))
            with self.assertRaisesRegex(RecognitionError, "超过六条"):
                local_ai.analyze(path, 20)

    @unittest.skipUnless(local_ai.available(), "run npm run setup:ai")
    def test_corrupt_image_is_not_a_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.jpg"
            path.write_bytes(b"not an image")
            with self.assertRaisesRegex(RecognitionError, "解码失败"):
                local_ai.analyze(path, 20)

    def test_visual_techniques_never_get_default_pitches(self):
        for kind in ("harmonic", "bend", "mute"):
            rows = example([[2, -1 if kind == "mute" else 7], [5, 0]])
            rows[0][0]["techniques"] = [{"string": 2, "kind": kind}]
            ref, _ = local_ai.tab_reference(rows, 0, 0)
            self.assertNotIn("midi", ref["events"][0])

    def test_orphan_duplicate_and_unknown_techniques_rejected(self):
        for mark in ({"kind": "unknown", "string": 1}, {"kind": "pull", "string": 5},
                     {"kind": "tie", "string": True}, {"kind": "bend", "string": 1}):
            rows = example([[1, 5]])
            rows[0][0]["techniques"] = [mark] * (2 if mark["kind"] == "bend" else 1)
            with self.assertRaises(RecognitionError):
                local_ai.tab_reference(rows, 0, 0)

    def test_visual_only_page_makes_whole_document_a_preview(self):
        from omr_service import recognize
        first, second = example([[6, 2]]), example([[2, 7]])
        second[0][0]["techniques"] = [{"string": 2, "kind": "harmonic"}]
        data = [{"kind": "tab", "rows": r, "mixed": True} for r in (first, second)]
        with patch("omr_service.ready", return_value=True), patch("local_ai.check_tuning"), \
                patch("omr_service.decode_page", return_value=FIXTURES / "standard-tab.png"), \
                patch("local_ai.analyze", side_effect=data):
            result = recognize({"pages": [{}, {}]})
        self.assertTrue(result["reviewRequired"])
        self.assertNotIn("reference", result)
        self.assertEqual(result["notationSources"], [])
        self.assertEqual([c["position"] for c in result["tabPreview"]], [.5, 1.5])
        self.assertTrue(all("midi" not in c and "beat" not in c for c in result["tabPreview"]))

    def test_corrected_or_annotated_never_automatically_confirms(self):
        for corrected in (True, False):
            rows = example([[2, 5]])
            if not corrected:
                rows[0][0]["techniques"] = [{"string": 2, "kind": "hammer"}]
            with patch("local_ai.check_tuning"), patch("local_ai.recognize_tab") as old:
                (_, _), review = local_ai.read_guitar(
                    {"rows": rows, "corrected": corrected, "mixed": False}, None, None, 0, 0)
            self.assertTrue(review)
            old.assert_not_called()

    def test_standard_label_does_not_hide_capo_or_override_jumps(self):
        from types import SimpleNamespace
        from tab_ocr import check_tuning
        data = {"mixed": True, "rows": example([[3, 1]])}
        with patch("tab_ocr.shutil.which", return_value="tesseract"), patch("tab_ocr.run_local") as run:
            for label in ("Guitar Standard Tuning", "Standard Tuning\nCapo fret 2", "Drop D", "Open tuning"):
                run.return_value = SimpleNamespace(returncode=0, stdout=label)
                (reference, _), reason = local_ai.read_guitar(data, "page.png", None, 0, 0)
                self.assertTrue(reason)
                self.assertEqual("midi" in reference["events"][0], label == "Guitar Standard Tuning")
            for label in ("D.S.", "Standard tuning\nD.C.\nCapo"):
                run.return_value = SimpleNamespace(returncode=0, stdout=label)
                with self.assertRaisesRegex(RecognitionError, "跳转"):
                    check_tuning("page.png")


try:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "run with .tools/score-ai/venv/bin/python")
class PrintedTabTests(unittest.TestCase):
    @staticmethod
    def exercise(g=22, marks=False):
        # Original test pattern. The first double digit sits above two open
        # strings and must not be mistaken for the vertical TAB lettering.
        path = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
        if not path.exists():
            raise unittest.SkipTest("requires Arial on the supported macOS host")
        image = Image.new("L", (30*g, 11*g), 255)
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(path), round(.76*g/.72))
        for i in range(6):
            draw.line((g, g*(3+i), 29*g, g*(3+i)), fill=0, width=max(1, g//17))
        for x in (1, 29):
            draw.line((x*g, 3*g, x*g, 8*g), fill=0, width=max(1, g//12))
        events = [[[1, 12], [3, 0], [6, 0]], [[2, 2]], [[1, 5], [5, 3]], [[3, -1 if marks else 3]],
                  [[1, 7], [2, 8], [4, 2], [6, 1]], [[2, 2]], [[1, 9], [5, 0]], [[3, 4]]]
        for i, pairs in enumerate(events):
            for string, fret in pairs:
                x, y = (4+3*i)*g, (2+string)*g
                draw.rectangle((x-g*.95, y-.49*g, x+g*.95, y+.49*g), 255)
                draw.text((x, y), str(fret) if fret >= 0 else 'x', fill=0, font=font, anchor="mm")
        if marks:
            x, y = 10*g, 3*g
            draw.line([(x+.5*g, y-.12*g), (x+1.25*g, y-.28*g), (x+1.5*g, y-.5*g),
                       (x+1.65*g, y-.89*g), (x+1.65*g, y-1.45*g)], 0, width=max(1, g//14))
            draw.polygon([(x+1.65*g, y-1.63*g), (x+1.42*g, y-1.22*g), (x+1.88*g, y-1.22*g)], 0)
        return np.asarray(image), events

    def test_chords_bend_and_mute(self):
        from tab_vision import read_tab, systems
        image, expected = self.exercise(marks=True)
        ink = (image < 150).astype(np.uint8)
        row, = read_tab(ink, systems(ink))
        self.assertEqual([c["frets"] for c in row], expected)
        self.assertEqual(row[2]["techniques"], [{"string": 1, "kind": "bend"}])
        self.assertEqual(row[3]["techniques"], [{"string": 3, "kind": "mute"}])

    def test_rotated_chords_mapped_back_to_original(self):
        from ai_worker import inspect_page
        image, expected = self.exercise(g=30)
        h, w = image.shape
        rotation = cv2.getRotationMatrix2D((w/2, h/2), 4.7, 1)
        warped = cv2.warpAffine(image, rotation, (w, h), borderValue=255)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.png"
            cv2.imwrite(str(path), warped)
            reply = inspect_page(path)
        self.assertTrue(reply["corrected"])
        row, = reply["rows"]
        self.assertEqual([c["frets"] for c in row], expected)
        for i, col in enumerate(row):
            x, y = rotation @ [(4+3*i)*30, 5.5*30, 1]
            self.assertAlmostEqual(x, col["x"]*w, delta=3)
            self.assertAlmostEqual(y, (col["y"] + col["height"]/2)*h, delta=3)

    def test_two_augmentation_dots_do_not_form_an_open_fret(self):
        from tab_vision import read_tab, systems
        image, expected = self.exercise(g=24)
        ink = (image < 150).astype(np.uint8)
        for y in (60, 84, 108):
            cv2.circle(ink, (140, y), 3, 1, -1)
        row, = read_tab(ink, systems(ink))
        self.assertEqual([c["frets"] for c in row], expected)

    def test_diagonal_beam_has_no_fret_in_the_top_string(self):
        from tab_vision import read_tab, systems
        image, expected = self.exercise(g=24)
        ink = (image < 150).astype(np.uint8)
        cv2.line(ink, (135, 71), (162, 51), 1, 4)
        cv2.line(ink, (135, 71), (135, 115), 1, 1)
        row, = read_tab(ink, systems(ink))
        self.assertEqual([c["frets"] for c in row], expected)
