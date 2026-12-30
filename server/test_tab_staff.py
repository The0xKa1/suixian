"""Geometric test marks, independent of the local sheet model and exercise cache."""
import unittest

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "requires the visual reader environment")
class StaffStepTests(unittest.TestCase):
    def setUp(self):
        from tab_staff import staff_steps
        self.read = staff_steps
        self.bands = [(y, y+2) for y in range(80, 161, 20)]
        self.ink = np.zeros((260, 390), np.uint8)
        for a, b in self.bands:
            self.ink[a:b] = 1
        # The first and last pairs have deliberately unequal horizontal spacing.
        self.xs = [40, 91, 180, 266, 343]
        self.columns = [dict(x=x/390, frets=[[1, 0]]) for x in self.xs]
        for x in self.xs:
            cv2.ellipse(self.ink, (x, 140), (12, 9), -25, 0, 360, 1, -1)
            self.ink[70:141, x+10:x+13] = 1

    def steps(self):
        return self.read(self.ink, self.bands, 20, self.columns)

    def beam(self):
        self.ink[70:79, 51:103] = 1
        self.ink[70:79, 277:355] = 1
        self.ink[85:94, 277:355] = 1

    def test_reads_beams_and_quarter_in_both_directions(self):
        self.beam()
        self.assertEqual(self.steps(), [.5, .5, 1, .25, .25])
        turned = cv2.rotate(self.ink, cv2.ROTATE_180)
        bands = [(260-b, 260-a) for a, b in self.bands[::-1]]
        columns = [dict(x=1-c["x"], frets=[[3, 2]]) for c in self.columns[::-1]]
        self.assertEqual(self.read(turned, bands, 20, columns), [.25, .25, 1, .5, .5])

    def test_tilted_beams_with_shared_bass_onsets(self):
        self.ink[52:71, 190:193] = 1
        cv2.fillConvexPoly(self.ink, np.array([(51, 70), (192, 52), (192, 61), (51, 79)]), 1)
        self.ink[63:71, 101:104] = 1
        self.ink[52:71, 276:279] = 1
        self.ink[52:62, 191:279] = 1
        self.ink[139:198, 29:32] = 1
        self.assertEqual(self.steps(), [.5] * 4 + [1.])

    def test_requires_heads_and_complete_alignment(self):
        self.assertEqual(self.steps(), [1.] * 5)
        self.columns[2]["x"] += .036
        self.assertIsNone(self.steps())
        del self.columns[2]
        self.assertIsNone(self.steps())
        self.ink.fill(0)
        for x in self.xs:
            self.ink[70:141, x+10:x+13] = 1
        self.assertIsNone(self.steps())

    def test_no_skipped_onset_inside_a_continuous_beam(self):
        self.ink[70:79, 51:355] = 1
        self.assertEqual(self.steps(), [.5] * 5)
        for i in range(len(self.columns)):
            with self.subTest(missing=i):
                remaining = self.columns[:i]+self.columns[i+1:]
                self.assertIsNone(self.read(self.ink, self.bands, 20, remaining))

    def test_hollow_stemmed_note_is_not_a_quarter(self):
        cv2.ellipse(self.ink, (180, 140), (9, 4), -25, 0, 360, 0, -1)
        self.assertIsNone(self.steps())

    def test_stemless_whole_chord_requires_holes_and_barlines(self):
        self.ink[70:79, 51:103] = 1
        self.ink[85:94, 51:103] = 1
        self.ink[70:79, 191:278] = 1
        self.ink[85:94, 191:278] = 1
        self.ink[:, 300:] = 0
        for a, b in self.bands:
            self.ink[a:b, 300:] = 1
        self.ink[80:161, 303:305] = 1
        self.ink[80:161, 383:386] = 1
        for y in (90, 130):
            cv2.ellipse(self.ink, (343, y), (16, 10), 8, 0, 360, 1, -1)
            cv2.ellipse(self.ink, (343, y), (8, 6), 8, 0, 360, 0, -1)
        self.assertEqual(self.steps(), [.25] * 4 + [4.])
        original = self.ink.copy()
        self.ink[:, 383:386] = 0
        self.assertIsNone(self.steps())
        self.ink = original
        self.ink[125:136, 339:348] = 1
        self.assertIsNone(self.steps())

    def test_triplet_group_and_standalone_rest_are_not_straight_eighths(self):
        self.ink[70:79, 51:192] = 1
        self.assertIsNone(self.steps())
        self.ink[:, 228:] = 0
        self.columns = self.columns[:3]
        self.assertIsNone(self.steps())
        self.ink[70:79, 112:181] = 0
        self.ink[101:110, 130:153] = 1
        self.assertIsNone(self.steps())

    def test_rejects_dots_rests_flags_and_broken_beams(self):
        self.beam()
        original = self.ink.copy()
        for x, y, w, h in [(199, 127, 6, 6), (220, 109, 16, 9), (193, 72, 10, 26)]:
            with self.subTest(x=x):
                self.ink = original.copy()
                self.ink[y:y+h, x:x+w] = 1
                self.assertIsNone(self.steps())
        self.ink = original.copy()
        self.ink[70:79, 68:80] = 0
        self.assertIsNone(self.steps())

    def test_rejects_missing_voice_and_unsupported_staves(self):
        self.beam()
        self.ink[70:131, 190:193] = 0
        self.ink[140:208, 168:171] = 1
        self.assertIsNone(self.steps())
        self.assertIsNone(self.read(self.ink, self.bands[:4], 20, self.columns))
        self.assertIsNone(self.read(self.ink, self.bands, 20, []))
