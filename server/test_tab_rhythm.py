"""Isolated musical marks and onset arithmetic without any score cache."""
import unittest
from unittest.mock import patch

import local_ai
from musicxml_reference import RecognitionError

try:
    import cv2
    import numpy as np
    import tab_rhythm as rhythm
except ImportError:
    cv2 = None


def column(x, **extra):
    return {"frets": [[1, 7]], "x": x, "y": .2, "height": .4, **extra}


class TimingTests(unittest.TestCase):
    def test_rest_and_offset_do_not_add_an_attack(self):
        row = [column(.2, rhythm={"step": 1.5, "rest": .5}), column(.7, rhythm={"step": .25})]
        with patch("local_ai.check_tuning"):
            (ref, total), review = local_ai.read_guitar({"rows": [row]}, None, None, 0, 3)
        self.assertTrue(review)
        self.assertEqual(total, 1.75)
        self.assertEqual([(c["beat"], c["durationBeats"]) for c in ref["events"]], [(3, 1), (4.5, .25)])

    def test_partial_does_not_fill_an_unknown_interval(self):
        row = [column(.2, rhythm={"step": .5}), column(.7)]
        ref, _ = local_ai.tab_reference([row], 0, 0)
        self.assertNotIn("rhythm", ref["events"][1])
        self.assertEqual(ref["events"][1]["beat"], 1)

    def test_bad_timing_is_rejected(self):
        for value in (True, {}, {"step": .3}, {"step": 1, "rest": 1}, {"step": float("inf")},
                      {"step": True}, {"step": 0}, {"step": .5, "rest": -1}, {"step": 1, "tempo": 2}):
            with self.subTest(value=value), self.assertRaises(RecognitionError):
                local_ai.tab_reference([[column(.2, rhythm=value)]], 0, 0)

    def test_triplet_is_a_rational_interval(self):
        cols = [column(x, rhythm={"step": 1/3}) for x in (.2,.4,.7)]
        ref, total = local_ai.tab_reference([cols], 0, 0)
        self.assertEqual(total, 1)
        self.assertEqual(ref['events'][2]['beat'], 2/3)


@unittest.skipUnless(cv2, "requires the visual reader environment")
class SymbolTests(unittest.TestCase):
    def setUp(self):
        self.ink = np.zeros((280, 320), np.uint8)
        self.bands = [(a, a+2) for a in range(80, 181, 20)]
        for a,b in self.bands:
            self.ink[a:b] = 1

    def test_rest_and_real_seven(self):
        cv2.circle(self.ink, (70, 84), 3, 1, -1)
        cv2.line(self.ink, (70, 86), (78, 86), 1, 2)
        cv2.line(self.ink, (79, 81), (72, 104), 1, 2)
        cv2.line(self.ink, (120, 92), (131, 92), 1, 2)
        cv2.line(self.ink, (131, 92), (124, 108), 1, 2)
        marks = rhythm.separate(self.ink, self.bands, 20)
        self.assertEqual(len(marks.rests), 1)
        self.assertFalse(marks.masked[:, 118:135].any())
        self.assertTrue(marks.masked[:, 68:81].any())

    def test_cross_string_hook(self):
        self.ink[91:151, 110:112] = 1
        cv2.polylines(self.ink, [np.array([(111, 99),(118, 107),(121, 119),(119, 130)])], False, 1, 2)
        marks = rhythm.separate(self.ink, self.bands, 20)
        self.assertEqual(len(marks.flags), 1)
        self.assertFalse(marks.rests)
        self.assertEqual(rhythm.stem_value(marks, 111, 161, -1, 20), .5)

    def test_two_beams(self):
        self.ink[27:70, 110:112] = 1
        self.ink[27:32, 110:170] = 1
        self.ink[39:44, 110:170] = 1
        marks = rhythm.separate(self.ink, self.bands, 20)
        self.assertEqual(rhythm.stem_value(marks, 111, 81, -1, 20), .25)

    def test_detached_beam_with_and_without_triplet_mark(self):
        self.ink[186:217,[60,120,180]] = 1
        self.ink[210:217,60:181] = 1
        self.ink[222:236,115:125] = 1
        for label,expected in [(3,1/3), (2,None)]:
            groups = rhythm.detached_groups(self.ink,self.bands,20,lambda glyph: label)
            cols = [column(x/320,rhythm={"step":.5}) for x in (60,120,180)]
            rhythm.apply_detached(cols,groups,320,20)
            self.assertEqual([c.get("rhythm",{}).get("step") for c in cols],[expected]*3)

    def test_wide_beam_does_not_add_a_seventh_string(self):
        from tab_vision import systems
        self.ink[195:206, 45:285] = 1
        self.assertEqual(systems(self.ink),[(self.bands,20.)])
        self.ink[195:206] = 0
        self.ink[200:202] = 1
        with self.assertRaises(RecognitionError):
            systems(self.ink)

    def test_interleaved_dotted_voice(self):
        self.assertEqual(rhythm.align_voices([{-1: .5, 1: 1}, {-1: 1.5}, {1: 1}]), [.5,.5,1])
        self.assertIsNone(rhythm.align_voices([{-1: .5, 1: 1}, {1: .5}]))
        self.assertIsNone(rhythm.align_voices([{-1: .5}, {}]))

    def test_intermediate_and_final_rest(self):
        cols = [column(.25), column(.75)]
        marks = rhythm.separate(self.ink, self.bands, 20)
        marks.rests = [(160, 92), (280, 92)]
        with patch("tab_rhythm.voice_values", return_value={-1: .5}):
            rhythm.annotate_rhythm(self.ink, self.bands, 20, cols, [{}, {}], marks)
        self.assertEqual([c["rhythm"] for c in cols], [{"step": 1, "rest": .5}]*2)

    def test_blank_stem_area_never_infers_a_beat_from_spacing(self):
        cols = [column(.25), column(.75)]
        marks = rhythm.separate(self.ink, self.bands, 20)
        rhythm.annotate_rhythm(self.ink, self.bands, 20, cols,
                               [{1: (75, 85, False)}, {1: (235,245,False)}], marks)
        self.assertFalse(any("rhythm" in c for c in cols))

    def test_whole_measure_rest_requires_matching_surrounding_bars(self):
        self.ink[80:181, [10, 112, 200, 300]] = 1
        self.ink[121:128, 146:161] = 1
        marks = rhythm.separate(self.ink, self.bands, 20)
        self.assertTrue(marks.blocks)
        for end, expected in ((.5, {"step": 1.5, "rest": 1}), (1, None)):
            cols = [column(x) for x in (.1, .25, .7, .84)]
            with patch("tab_rhythm.voice_values", side_effect=[{-1: v} for v in (.5,.5,.5,end)]):
                rhythm.annotate_rhythm(self.ink, self.bands, 20, cols, [{}]*4, marks)
            self.assertEqual(cols[1].get("rhythm"), expected)

    def test_half_notes_and_dots_are_not_counted_as_extra_hits(self):
        self.ink[29:69, 107:109] = 1
        self.ink[29:69, 113:115] = 1
        self.ink[69:74, 125:130] = 1
        m = rhythm.separate(self.ink, self.bands, 20)
        self.assertEqual(rhythm.voice_values(m, self.bands, 20, {1:(106,116,False)}), {-1:3.})
