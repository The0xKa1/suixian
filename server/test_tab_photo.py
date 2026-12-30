"""Geometric regressions. Synthetic distortion tests are not camera accuracy tests."""
from pathlib import Path
import unittest

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "run with .tools/score-ai/venv/bin/python")
class TabPhotoTests(unittest.TestCase):
    def setUp(self):
        from tab_photo import rectify_tab
        self.rectify = rectify_tab

    @staticmethod
    def sheet(lines):
        image = np.full((340, 960), 250, np.uint8)
        for y in lines:
            cv2.line(image, (40, y), (920, y), 20, 2)
        for x in (40, 480, 920):
            cv2.line(image, (x, lines[0]), (x, lines[-1]), 20, 2)
        return image

    @staticmethod
    def tilt(gray, angle=6):
        h, w = gray.shape
        mat = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        return cv2.warpAffine(gray, mat, (w, h), borderValue=255)

    def test_flat_print_and_blank_are_unchanged(self):
        self.assertIsNone(self.rectify(self.sheet(range(100, 250, 25))))
        self.assertIsNone(self.rectify(np.zeros((250, 500), np.uint8)))

    def test_straight_strings_take_precedence_over_diagonal_marks(self):
        from unittest.mock import patch
        source = self.sheet(range(100, 250, 25))
        for x in range(50, 880, 70):
            cv2.line(source, (x, 65), (x+50, 70), 0, 2)
        with patch("tab_photo._family", return_value=(.002, 0., 125., 5000.)):
            self.assertIsNone(self.rectify(source))

    def test_faint_small_jpeg_retains_gray_levels_and_original_coordinates(self):
        lines = np.arange(100, 178, 13)
        source = np.full((232, 375), 255, np.uint8)
        for y in lines:
            cv2.line(source, (34, y), (320, y), 165, 1)
        for x in (34, 320):
            cv2.line(source, (x, lines[0]), (x, lines[-1]), 25, 2)
        transform = cv2.getPerspectiveTransform(
            np.float32([[0, 0], [375, 0], [375, 232], [0, 232]]),
            np.float32([[18, 23], [360, 10], [385, 210], [12, 254]]))
        image = cv2.warpPerspective(source, transform, (410, 270),
                                    borderValue=250, flags=cv2.INTER_CUBIC)
        image = np.uint8(image * np.linspace(.65, 1, 410))
        encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 84])[1]
        straight, inverse = self.rectify(cv2.imdecode(encoded, 0))
        self.assertGreater(len(np.unique(straight)), 64)
        self.assertGreater(straight.shape[1], image.shape[1])
        edges = np.flatnonzero(np.diff(np.r_[False, (straight < 196).mean(axis=1) > .4, False].astype(int)))
        centers = (edges.reshape(-1, 2).sum(axis=1) - 1) / 2
        self.assertEqual(len(centers), 6)
        samples = np.float64([[[x, y] for x in (160, 420)] for y in centers])
        recovered = cv2.perspectiveTransform(samples, np.linalg.inv(transform) @ inverse)
        self.assertLess(np.max(abs(recovered[:, :, 1] - lines[:, None])), 1.5)

    def test_close_five_line_systems_and_seven_strings_are_not_tab(self):
        for lines in [range(80, 220, 20), range(80, 280, 20),
                      [*range(60, 160, 20), *range(169, 269, 20)]]:
            with self.subTest(lines=lines):
                self.assertIsNone(self.rectify(self.tilt(self.sheet(lines))))

    def test_thin_shadow_below_staff_is_not_a_sixth_string(self):
        from tab_photo import _six_lines
        gray = np.full((320, 500), 255, np.uint8)
        for y in range(50, 200, 30):
            gray[y:y+6, 40:460] = 10
        gray[202, 50:450] = 145
        self.assertFalse(_six_lines(gray))

    def test_known_mixed_fixture_retains_both_staves(self):
        from tab_vision import systems
        path = Path(__file__).parent / 'fixtures' / 'mixed-tab-small.png'
        source = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        image = self.tilt(cv2.copyMakeBorder(source, 50, 50, 20, 20, cv2.BORDER_CONSTANT, value=255), -5)
        result, _ = self.rectify(image)
        self.assertEqual([len(b) for b, _ in systems(result < 196)], [5, 6])

    def test_perspective_shadow_and_pixel_inverse(self):
        lines = range(100, 250, 25)
        source = self.sheet(lines)
        matrix = cv2.getPerspectiveTransform(
            np.float32([[0, 0], [960, 0], [960, 340], [0, 340]]),
            np.float32([[55, 60], [948, 12], [980, 312], [23, 400]]))
        image = cv2.warpPerspective(source, matrix, (1000, 420), borderValue=250)
        image = np.uint8(image * np.linspace(.55, 1, 1000))
        saved = image.copy()
        straight, inverse = self.rectify(image)
        self.assertTrue(np.array_equal(saved, image))
        self.assertEqual(straight.dtype, np.uint8)
        self.assertEqual(inverse.shape, (3, 3))
        # Compare actual band centres to their known source lines at left and right.
        edges = np.flatnonzero(np.diff(np.r_[False, (straight < 150).mean(axis=1) > .4, False].astype(int)))
        centers = (edges.reshape(-1, 2).sum(axis=1) - 1) / 2
        self.assertEqual(len(centers), 6)
        samples = np.float64([[[x, y] for x in (180, 820)] for y in centers])
        recovered = cv2.perspectiveTransform(samples, np.linalg.inv(matrix) @ inverse)
        self.assertLess(np.max(abs(recovered[:, :, 1] - np.array(lines)[:, None])), 1.5)
