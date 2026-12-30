"""Generated geometry and voice clocks, independent of the evaluation images."""

import unittest
from unittest.mock import patch

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "requires visual reader")
class LayoutTests(unittest.TestCase):
    def setUp(self):
        import tab_voices as v

        self.v = v
        self.staff = ([(y, y + 1) for y in range(90, 171, 20)], 20)
        self.tab = ([(y, y + 1) for y in range(300, 451, 30)], 30)
        self.ink = np.zeros((500, 550), np.uint8)
        for a, b in self.staff[0] + self.tab[0]:
            self.ink[a:b] = 1
        for x in (10, 113, 535):
            self.ink[90:171, x : x + 2] = 1
            self.ink[300:451, x : x + 2] = 1
        self.cols = [dict(x=x / 550, frets=[[1, 0], [5, 0]]) for x in (65, 158)]

    def test_clef_spine_requires_opening_bar_cap_bowls_and_margin(self):
        def bars(x):
            return self.v.shared_bars(self.ink, self.staff, self.tab, x)

        self.ink[300:451, 42:44] = 1
        self.assertIsNone(bars(95))
        self.ink[301:305, 30:57] = 1
        self.assertIsNone(bars(95))
        for y in (410, 436):
            cv2.ellipse(self.ink, (43, y), (17, 13), 0, -90, 90, 1, 3)
        self.assertEqual(bars(95), [10.5, 113.5, 535.5])
        self.assertIsNone(bars(38))
        self.ink[300:451, 285:287] = 1
        self.assertIsNone(bars(95))

    def test_coloured_annotations_near_black_digits_only(self):
        from tab_layout import clear_fingerings

        image = np.zeros_like(self.ink) + 255
        for x in (100, 260):
            cv2.rectangle(image, (x, 318), (x + 16, 340), 0, 2)
        color = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        for x in (100, 260):
            color[320:339, x + 2 : x + 15] = [30, 210, 40]
        old = image.copy()
        clear_fingerings(image, color, self.tab)
        np.testing.assert_array_equal(old, image)
        for x in (100, 260):
            image[321:343, x + 26 : x + 30] = 0
        clear_fingerings(image, color, self.tab)
        self.assertFalse((image[:, 95:120] == 0).any())
        self.assertTrue((image[321:343, 126:130] == 0).all())

    def test_cross_bar_continuation_preserves_new_bass(self):
        from ai_worker import fold_continuations

        for x in (65, 158):
            for y in (110, 180):
                cv2.ellipse(self.ink, (x, y), (12, 9), -25, 0, 360, 1, -1)
            self.ink[45:111, x + 10 : x + 13] = 1
            self.ink[180:244, x - 12 : x - 9] = 1

        def candidates():
            return self.v.tied_strings(self.ink, self.staff, self.tab, self.cols)

        self.assertFalse(candidates())
        cv2.ellipse(self.ink, (111, 110), (33, 16), 0, 195, 345, 1, 2)
        self.assertFalse(candidates())
        cv2.ellipse(self.ink, (111, 300), (35, 17), 0, 200, 340, 1, 2)
        self.cols[1]["frets"][0][1] = 2
        self.assertFalse(candidates())
        self.cols[1]["frets"][0][1] = 0
        self.assertEqual(candidates(), {(1, 1)})
        self.cols[1].update(techniques=[dict(kind="tie", string=1)], rhythm={"step": 1})
        fold_continuations((1 - self.ink) * 255, [self.staff, self.tab], [self.cols])
        self.assertEqual(self.cols[1]["frets"], [[5, 0]])
        self.assertNotIn("techniques", self.cols[1])
        self.assertEqual(self.cols[1]["rhythm"], {"step": 1})

    def test_disagreement_preserves_repeated_digit(self):
        from ai_worker import fold_continuations

        with patch("ai_worker.tied_strings", side_effect=[{(1, 1)}, set()]):
            fold_continuations(self.ink, [self.staff, self.tab], [self.cols])
        self.assertEqual(self.cols[1]["frets"], self.cols[0]["frets"])

    def test_central_rest_does_not_create_an_attack(self):
        note = self.v.Stem(0, 0, 0, 1)
        voices = [{0: note, 1: note}, {0: note, 1: note}]
        self.assertEqual(
            self.v.silent_intervals(voices, [{}, {}], {1: [[1, 1]]}, self.cols, 0, 2),
            [dict(step=2, rest=1), dict(step=1)],
        )
        for pauses in ({0: [[1, 1]]}, {1: [[1, None]]}, {1: [[0.5, 1]]}):
            self.assertIsNone(self.v.silent_intervals(voices, [{}, {}], pauses, self.cols, 0, 2))

    def test_staggered_rests_only_count_the_overlap(self):
        note = self.v.Stem(0, 0, 0, 1)
        half = self.v.Stem(0, 0, 0, 1, 0.5)
        for upper, lower in ((0.5, 1), (1, 0.5)):
            voices = [{0: note}, {0: note}]
            voices[int(upper > lower)][1] = half
            self.assertEqual(
                self.v.silent_intervals(voices, [{}, {}], {1: [[upper, lower]]}, self.cols, 0, 2),
                [dict(step=1.5, rest=0.5), dict(step=0.5)],
            )

    def test_paired_rest_at_played_column_is_local(self):
        matches = [((56, 140, 18, 30), 0, 0.5), ((182, 180, 16, 40), None, 1.0)]
        result = self.v._silent_columns(matches, np.array([65.0, 158.0]), 10, 535, 20)
        self.assertEqual(result, {2: [[1.0, 1.0]]})
        self.assertIsNone(self.v._silent_columns(matches + matches, np.array([65.0, 158.0]), 10, 535, 20))

    def test_long_chord_arcs_not_ledger_lines(self):
        a, b = self.v.Stem(70, 30, 175, -1), self.v.Stem(260, 30, 175, -1)
        for y in (100, 135, 180):
            self.ink[y : y + 3, 80:225] = 1
        self.assertEqual(self.v._long_arcs(self.ink, a, b, 20), 0)
        self.ink.fill(0)
        for y in (100, 135, 180):
            cv2.ellipse(self.ink, (153, y), (77, 10), 0, 180, 360, 1, 2)
        self.assertEqual(self.v._long_arcs(self.ink, a, b, 20), 3)
        b.head += 12
        self.assertFalse(self.v._long_arcs(self.ink, a, b, 20))

    def test_bar_removal_requires_two_matching_reads(self):
        from ai_worker import _check_faint_bars

        row = [dict(x=x / 550, frets=[[1, 0]]) for x in (70, 113, 155, 270, 340)]
        other = [row[0], *row[2:]]
        tab = self.tab[0], 15

        def check():
            _check_faint_bars((1 - self.ink) * 255, [self.staff, tab], [row])

        with patch("ai_worker.read_tab", side_effect=[[other], [row]]):
            check()
        self.assertEqual(len(row), 5)
        with patch("ai_worker.read_tab", return_value=[other]):
            check()
        self.assertEqual(row, other)

    def test_dense_ledger_lines_require_full_tab_below(self):
        from tab_vision import systems
        from musicxml_reference import RecognitionError

        scan = np.zeros((470, 600), np.uint8)
        for y in range(60, 181, 20):
            scan[y, : 600 if y <= 140 else 270] = 1
        with self.assertRaises(RecognitionError):
            systems(scan)
        for y in range(260, 411, 30):
            scan[y] = 1
        self.assertEqual([len(s) for s, g in systems(scan)], [5, 6])
        scan[217:220, :340] = 1
        self.assertEqual([len(s) for s, g in systems(scan)], [5, 6])
        scan[160] = scan[180] = 1
        with self.assertRaises(RecognitionError):
            systems(scan)

    def test_shared_stem_needs_curved_evidence_above_the_head(self):
        a, b = self.v.Stem(100, 20, 215, -1, 0.5, 1), self.v.Stem(300, 20, 215, -1, 0.5, 1)
        self.ink.fill(0)
        self.ink[96:100, 106:264] = 1
        self.assertFalse(self.v._shared_stem_arc(self.ink, a, b, 20))
        self.ink.fill(0)
        cv2.ellipse(self.ink, (188, 100), (85, 11), 0, 180, 360, 1, 2)
        self.assertTrue(self.v._shared_stem_arc(self.ink, a, b, 20))
        a.beams = 0
        self.assertFalse(self.v._shared_stem_arc(self.ink, a, b, 20))

    def test_dotted_pairs_need_two_contrasts(self):
        from ai_worker import _check_written_steps

        row = [dict(x=i / 5, frets=[[1, 0], [3, 2]], rhythm={"step": 0.5}) for i in range(1, 5)]
        with patch("ai_worker.dotted_pairs", side_effect=[{0, 2}, {0}]):
            _check_written_steps(self.ink, self.staff, self.tab, row)
        self.assertEqual([c["rhythm"]["step"] for c in row], [0.5] * 4)
        with patch("ai_worker.dotted_pairs", side_effect=[{0, 2}, {0, 2}]):
            _check_written_steps(self.ink, self.staff, self.tab, row)
        self.assertEqual([c["rhythm"]["step"] for c in row], [0.25, 0.75, 0.25, 0.75])

    def test_uniform_beams_do_not_imply_a_missing_rest(self):
        values = {j: self.v.Stem(50, 40, 110, -1, 0.5, 1) for j in range(14)}

        def detect():
            return self.v._beamed_row([values, {}], self.cols * 7, [0, 8, 14], self.ink, 90, 20, [420], 535)

        self.assertIsNone(detect())
        with patch("tab_voices._closing_sequence", return_value=[1.0]):
            self.assertEqual(detect()[8, 14][-1], {"step": 1.5, "rest": 1.0})
            values[2].beams = 0
            self.assertIsNone(detect())

    def test_whole_rest_opposite_quarter_and_half(self):
        ink = np.zeros_like(self.ink)
        bass = self.v.Stem(80, 300, 230, 1)
        cv2.rectangle(ink, (345, 219), (370, 229), 1, -1)
        cv2.polylines(ink, [np.array([[170, 200], [185, 217], [169, 240], [184, 258]])], False, 1, 6)

        def closing():
            return self.v._closing_bass(ink, 90, 20, 80, 500, bass)

        self.assertFalse(closing())
        cv2.rectangle(ink, (250, 110), (277, 119), 1, -1)
        self.assertTrue(closing())
        bass.duration = 2
        self.assertFalse(closing())

    def test_staff_only_arc_requires_two_beamed_notes_and_crossing(self):
        a, b = self.v.Stem(150, 35, 150, -1, 0.25, 2), self.v.Stem(250, 45, 150, -1, 0.5, 1)
        ink = np.zeros_like(self.ink)

        def tie():
            return self.v._upper_arc(ink, a, b, 20, 190)

        ink[116:119, 157:222] = 1
        self.assertFalse(tie())
        ink.fill(0)
        cv2.ellipse(ink, (190, 138), (36, 23), 0, 180, 360, 1, 2)
        self.assertTrue(tie())
        self.assertFalse(self.v._upper_arc(ink, a, b, 20, 120))
        b.head += 10
        self.assertFalse(tie())
