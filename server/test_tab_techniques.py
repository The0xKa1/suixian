"""Local, synthetic geometry checks for TAB articulation marks."""
import unittest

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "run with .tools/score-ai/venv/bin/python")
class TechniqueTests(unittest.TestCase):
    def setUp(self):
        import tab_techniques
        self.reader = tab_techniques
        self.ink = np.zeros((270, 380), np.uint8)
        self.bands = [(y, y+1) for y in range(120, 221, 20)]
        for y, _ in self.bands:
            self.ink[y] = 1

    def marks(self, frets, string=3):
        cols = [{"x": x/380, "frets": [[string, fret]]} for x, fret in frets]
        boxes = [{string: (x-6, x+6, False)} for x, _ in frets]
        self.reader.annotate(self.ink, self.bands, 20, cols, boxes)
        return [(i, t["kind"]) for i, c in enumerate(cols) for t in c.get("techniques", [])]

    def test_long_arc_and_shallow_slide(self):
        x = np.arange(71, 271)
        t = (x-70)/200
        y = np.rint(160 - 20*(.84 + .94*4*t*(1-t))).astype(int)
        self.ink[y, x] = 1
        self.assertEqual(self.marks([(70, 10), (270, 7)]), [(1, "pull")])
        self.ink[y, x] = 0
        cv2.line(self.ink, (80, 165), (260, 155), 1)
        self.assertEqual(self.marks([(70, 7), (270, 10)]), [(1, "slideUp")])

    def test_letter_must_agree_with_moving_string(self):
        self.ink[94:110, 104:106] = self.ink[94:110, 114:116] = 1
        self.ink[101:103, 104:116] = 1
        self.assertEqual(self.marks([(80, 3), (140, 5)]), [(1, "hammer")])
        self.assertEqual(self.marks([(80, 5), (140, 3)]), [])

    def test_palm_mute_respects_extent_and_original_frets(self):
        self.ink[87:107, 70:73] = self.ink[87:98, 80:83] = 1
        self.ink[87:90, 70:83] = self.ink[95:98, 70:83] = 1
        self.ink[87:107, 91:94] = self.ink[87:107, 109:112] = 1
        cv2.polylines(self.ink, [np.int32([[93,87], [101,104], [109,87]])], False, 1, 2)
        for x in (124, 158, 192):
            self.ink[96:98, x:x+10] = 1
        self.assertEqual(self.marks([(73, 0), (145, 0), (245, 0)], 6), [(0, "mute"), (1, "mute")])

    def test_bend_needs_an_arrow_not_a_measure_count(self):
        self.ink[159:162, 79:135] = 1
        self.ink[94:161, 133:136] = 1
        cv2.putText(self.ink, "4", (128, 100), cv2.FONT_HERSHEY_SIMPLEX, .56, 1, 1)
        self.assertFalse(self.reader._wide_bend(self.ink, 79, 160, 20, 120))
        self.ink[:120] = 0
        self.ink[95:125, 133:136] = 1
        cv2.fillConvexPoly(self.ink, np.int32([[134,82],[129,95],[139,95]]), 1)
        cv2.ellipse(self.ink, (79, 95), (55, 65), 0, 0, 90, 1, 2)
        self.assertTrue(self.reader._wide_bend(self.ink, 79, 160, 20, 120))

    def test_diamond_requires_staff_context(self):
        cv2.fillConvexPoly(self.ink, np.int32([[144,24], [152,34], [144,44], [136,34]]), 1)
        self.assertEqual(self.marks([(144, 12)]), [])
        for y in range(16, 73, 14):
            self.ink[y] = 1
        self.assertEqual(self.marks([(144, 12)]), [(0, "harmonic")])
