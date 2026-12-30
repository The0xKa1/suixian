"""Two-voice geometry and timing checks. No external scores required."""

import unittest
from unittest.mock import patch

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2, "requires the visual reader environment")
class VoiceTests(unittest.TestCase):
    def setUp(self):
        import tab_voices

        self.reader = tab_voices
        self.staff = ([(y, y + 1) for y in range(90, 171, 20)], 20)
        self.tab = ([(y, y + 1) for y in range(300, 451, 30)], 30)
        self.ink = np.zeros((500, 550), np.uint8)
        for a, b in self.staff[0] + self.tab[0]:
            self.ink[a:b] = 1
        for x in (10, 535):
            self.bar(x)
        self.cols = []
        for x in (65, 158, 305, 446):
            self.cols.append(dict(x=x / 550, frets=[[1, 0], [5, 0]]))
            for y in (110, 180):
                cv2.ellipse(self.ink, (x, y), (12, 9), -25, 0, 360, 1, -1)
            self.ink[45:111, x + 10 : x + 13] = 1
            self.ink[180:244, x - 12 : x - 9] = 1

    def bar(self, x):
        self.ink[90:171, x : x + 2] = 1
        self.ink[300:451, x : x + 2] = 1

    def detect(self):
        return self.reader.intervals(self.ink, self.staff, self.tab, self.cols)

    def test_opposite_rests_and_alternating_bass(self):
        merge = self.reader.merge_measure
        parts = [{0: -1, 1: 1, 2: -1, 3: 1}, {0: 2, 2: 2}]
        self.assertEqual(merge(parts, 4, [1, 3, 1, 3], set()), [1] * 4)
        dotted = [{0: -1, 1: 0.5, 2: -1, 3: 0.5}, {0: 1.5, 2: 1.5}]
        self.assertEqual(merge(dotted, 4, [1] * 4, set()), [1, 0.5, 1, 0.5])
        self.assertEqual(merge(dotted[::-1], 4, [1] * 4, set()), [1, 0.5, 1, 0.5])

    def test_one_held_voice_does_not_suppress_new_bass(self):
        merge = self.reader.merge_measure
        parts = [{0: 1, 1: 0.5, 2: 0.5, 3: 1, 4: 1}, {0: 2, 3: 2}]
        self.assertEqual(merge(parts, 5, [2, 1, 1, 1, 1], {(0, 3)}), [1, 0.5, 0.5, 1, 1])
        self.assertIsNone(merge(parts, 5, [2, 1, 1, 1, 1], set()))

    def test_no_invented_attack_or_padding(self):
        for high, low in [
            ({0: -1, 1: 1}, {0: -2}),
            ({0: 1}, {0: 2}),
            ({0: 1, 1: 1}, {0: 3}),
            ({0: 2}, {1: 1}),
        ]:
            with self.subTest(high=high, low=low):
                self.assertIsNone(self.reader.merge_measure([high, low], 2, [2, 2], set()))

    def test_spacing_does_not_set_timing(self):
        self.assertEqual(self.detect(), {(0, 4): [dict(step=1)] * 4})
        self.ink[45:99, 168:171] = 0
        self.assertEqual(self.detect(), {})

    def test_bar_alignment_and_scope(self):
        self.ink[300:451, 231:233] = 1
        self.assertEqual(self.detect(), {})
        self.bar(231)
        self.ink[45:99, 168:171] = 0
        self.assertEqual(self.detect(), {(2, 4): [dict(step=1)] * 2})

    def test_parentheses_need_matching_fret_bar_and_arc(self):
        self.cols[1]["frets"] = [[5, 0]]

        def check(*held):
            return self.reader.check_continuations(self.ink, self.staff, self.tab, self.cols, held)

        hold = (158, 1, 0)
        self.bar(113)
        self.assertFalse(check(hold))
        cv2.ellipse(self.ink, (111, 110), (33, 16), 0, 195, 345, 1, 2)
        self.assertTrue(check(hold))
        self.assertFalse(check((158, 1, 1)))
        self.assertFalse(check(hold, hold))
        self.ink[300:451, 113:115] = 0
        self.assertFalse(check(hold))

    def test_tie_merges_only_with_both_arcs_and_equal_written_steps(self):
        Stem = self.reader.Stem
        timeline = [dict(x=x / 550, frets=[[1, 0]], rhythm={"step": 0.5}) for x in (65, 158)]
        timeline[1]["techniques"] = [{"kind": "tie", "string": 1}]
        stems = {j: Stem(x + 11, 45, 110, -1, 0.5, 1) for j, x in enumerate((65, 158))}

        def read():
            with patch("tab_voices.scan", return_value=([stems, {}], [], self.ink, None, 90)):
                return self.reader.merge_tied_columns(self.ink, self.staff, self.tab, timeline)

        self.assertIsNone(read())
        cv2.ellipse(self.ink, (111, 110), (33, 16), 0, 195, 345, 1, 2)
        self.assertEqual(read(), [dict(x=65 / 550, frets=[[1, 0]], rhythm={"step": 1})])
        timeline[1]["rhythm"]["step"] = 1
        self.assertIsNone(read())
        timeline[1]["rhythm"]["step"] = 0.5
        timeline[1]["frets"] = [[1, 1]]
        self.assertIsNone(read())
        timeline[1]["frets"] = [[1, 0]]
        del timeline[1]["techniques"]
        self.assertIsNone(read())

    def test_tied_chord_needs_independent_curves(self):
        self.cols[0]["frets"] = [[1, 0], [2, 0], [5, 0]]
        self.cols[1]["frets"] = [[5, 0]]
        self.bar(113)

        def check():
            return self.reader.check_continuations(
                self.ink, self.staff, self.tab, self.cols, [(158, 1, 0), (158, 2, 0)]
            )

        cv2.ellipse(self.ink, (111, 110), (33, 16), 0, 195, 345, 1, 2)
        self.assertFalse(check())
        cv2.ellipse(self.ink, (111, 123), (33, 16), 0, 15, 165, 1, 2)
        self.assertTrue(check())

    def test_trailing_silence_stays_out_of_the_middle(self):
        parts = [{0: -0.5, 1: 1.5, 3: 1}, {0: 1, 2: 1, 3: 1, 4: 1}]
        self.assertEqual(self.reader._trailing_silence(parts, 5, [1, 1, 1, 2, 1], set()), [0.5, 0.5, 1, 1, 1])
        parts[0][1] = 1
        self.assertIsNone(self.reader._trailing_silence(parts, 5, [1, 1, 1, 2, 1], set()))

    def test_dotted_eighth_requires_support_from_the_other_voice(self):
        from ai_worker import _check_written_steps

        for c, s in zip(self.cols, [0.5, 0.5, 0.25, 0.5]):
            c["rhythm"] = dict(step=s)

        def check(values):
            with patch("ai_worker.intervals", return_value={(0, 4): [dict(step=s) for s in values]}):
                _check_written_steps(self.ink, self.staff, self.tab, self.cols)

        check([0.5, 1, 0.25, 0.75])
        self.assertEqual(self.cols[-1]["rhythm"]["step"], 0.5)
        check([0.5, 0.5, 0.25, 0.75])
        self.assertEqual(self.cols[-1]["rhythm"]["step"], 0.75)

    def test_group_of_three_needs_explicit_mark(self):
        Stem = self.reader.Stem
        up = {i: Stem(55 + 68 * i, 45, 110, -1, 0.5, 1) for i in range(6)}
        down = {i: Stem(35 + 68 * i, 175, 110, 1) for i in (0, 3)}
        self.assertIsNone(self.reader._shared_groups([up, down], 0, 6, self.ink, 20))
        with patch("tab_voices._triplet", return_value=True):
            self.assertEqual(self.reader._shared_groups([up, down], 0, 6, self.ink, 20), [1 / 3] * 6)

    def test_counter_check_preserves_zero_and_uses_two_thresholds(self):
        from tab_vision import check_fret_counters

        bands = [(y, y + 2) for y in range(20, 121, 20)]
        image = np.full((150, 240), 255, np.uint8)
        for a, b in bands:
            image[a:b] = 180
        columns = []
        for x, tone in [(40, 255), (80, 0), (120, 160)]:
            columns.append({"x": x / 240, "frets": [[1, 0]]})
            image[11:31, x - 8 : x + 9] = 255
            cv2.rectangle(image, (x - 5, 14), (x + 5, 28), 0, 1)
            cv2.line(image, (x - 4, 21), (x + 4, 21), tone, 1)
        check_fret_counters(image, (bands, 20), columns)
        self.assertEqual([c["frets"][0][1] for c in columns], [0, 8, 0])

    def test_tick_clock_closes_mixed_tuplets_without_rounding(self):
        from local_ai import checked_rhythm

        merge = self.reader.merge_measure
        steps = [2 / 3, 1 / 3, 1 / 6, 1 / 6, 1 / 3, 1 / 3] * 2
        parts = [dict(enumerate(steps)), dict.fromkeys([0, 2, 6, 8], 1)]
        sizes = [2, 1, 2, 1, 1, 1] * 2
        self.assertEqual(merge(parts, len(steps), sizes, set()), steps)
        self.assertEqual(checked_rhythm({"step": 2 / 3}), {"step": 2 / 3})
        parts[0][0] = 0.667
        self.assertIsNone(merge(parts, len(steps), sizes, set()))

    def test_unequal_tuplets_need_print_and_independent_bass(self):
        import tab_meter

        Stem = self.reader.Stem
        up = {i: Stem(72 + 65 * i, 62, 142, -1) for i in range(6)}
        parts = [dict(enumerate([1, 0.5, 0.25, 0.25, 0.5, 0.5])), {0: 1, 2: 1}]

        def read(three):
            return tab_meter.scale_tuplets(parts, [up, {}], self.ink, 20, 0, 6, lambda *_: three)

        self.assertIsNone(read(True))
        # Lower counter and an upper hook. A stem or an 0 cannot stand in for 6.
        x = round((up[2].x + up[5].x) / 2)
        cv2.ellipse(self.ink, (x, 42), (7, 8), 0, 0, 360, 1, 3)
        cv2.line(self.ink, (x - 7, 42), (x - 7, 35), 1, 3)
        cv2.line(self.ink, (x - 7, 35), (x + 6, 25), 1, 3)
        self.assertIsNone(read(False))
        scaled = read(True)
        self.assertIsNotNone(scaled)
        self.assertEqual(list(scaled[0].values()), [2 / 3, 1 / 3, 1 / 6, 1 / 6, 1 / 3, 1 / 3])
        parts[1][2] = 2
        self.assertIsNone(read(True))

    def test_cross_bar_curve_requires_same_level_and_two_shoulders(self):
        from tab_meter import continuation

        a = self.reader.Stem(70, 40, 113, -1, 0.5, 1)
        b = self.reader.Stem(176, 40, 113, -1, 0.5, 1)
        self.assertFalse(continuation(self.ink, a, b, 20))
        blank = np.zeros_like(self.ink)
        cv2.line(blank, (110, 70), (110, 151), 1, 2)
        cv2.ellipse(blank, (114, 105), (42, 22), 0, 190, 350, 1, 2)
        self.assertTrue(continuation(blank, a, b, 20))
        b.head += 10
        self.assertFalse(continuation(blank, a, b, 20))

    def test_two_lobes_and_tail_for_sixteenth_rest(self):
        from tab_meter import sixteenth_rest

        mark = np.zeros((52, 25), np.uint8)
        cv2.line(mark, (23, 0), (4, 51), 1, 3)
        cv2.rectangle(mark, (8, 2), (21, 10), 1, -1)
        self.assertFalse(sixteenth_rest(mark, 20))
        cv2.rectangle(mark, (0, 22), (14, 30), 1, -1)
        self.assertTrue(sixteenth_rest(mark, 20))
        mark[-4:] = 0
        self.assertFalse(sixteenth_rest(mark, 20))

    def test_intervening_rest_cannot_make_up_a_missing_attack(self):
        Stem = self.reader.Stem
        high = {
            i: Stem(x, 41, 120, -1, d)
            for i, (x, d) in enumerate([(60, 1), (155, 0.5), (311, 0.5), (460, 1.5)])
        }
        low = {i: Stem(40 + i * 80, 228, 164, 1, d) for i, d in [(0, 2), (2, 2)]}

        def read(rest):
            return self.reader._measure(
                [high, low],
                [{}, {}],
                np.zeros_like(self.ink),
                20,
                self.cols,
                0,
                4,
                np.array([65, 158, 305, 446]),
                90,
                rest,
            )

        self.assertIsNone(read({}))
        self.assertEqual(read({1: 0.5}), [1.5, 0.5, 0.5, 1.5])
        self.assertIsNone(read({2: 0.5}))
        self.assertIsNone(read({3: 0.5}))
        high[2].duration = 1
        high[3].duration = 0.5
        high[1].duration = 1
        self.assertEqual(read({3: 0.5}), [1, 1, 1.5, 0.5])

    def test_contrast_conflict_omits_measure(self):
        from ai_worker import _polyphonic

        a, b = [dict(step=1)] * 2, [dict(step=0.5)] * 2
        with patch("ai_worker.intervals", side_effect=[{(0, 2): a, (2, 4): a}, {(0, 2): b}, {}]):
            _polyphonic(self.ink, self.staff, self.tab, self.cols)
        self.assertEqual([c.get("rhythm") for c in self.cols], [None, None, *a])

    def test_overlapping_splits_on_different_passes_are_ambiguous(self):
        from ai_worker import _polyphonic

        with patch(
            "ai_worker.intervals",
            side_effect=[{(0, 2): [dict(step=1)] * 2}, {(0, 4): [dict(step=1)] * 4}, {}],
        ):
            _polyphonic(self.ink, self.staff, self.tab, self.cols)
        self.assertFalse(any("rhythm" in c for c in self.cols))

    def test_preserves_prior_tab_reading(self):
        from ai_worker import complete_intervals

        self.cols[1]["rhythm"] = {"step": 0.25}
        with patch("ai_worker.intervals") as read:
            complete_intervals(self.ink, [self.staff, self.tab], [self.cols], False)
            read.assert_not_called()
        self.assertEqual([c.get("rhythm") for c in self.cols], [None, {"step": 0.25}, None, None])

    def test_unmarked_triplets_need_aligned_quarters_and_three_note_beams(self):
        from tab_meter import repeated_triplets

        fast = {i: self.reader.Stem(i, 10, 30, -1, 0.5, 1) for i in range(12)}
        slow = {i: self.reader.Stem(i, 70, 40, 1) for i in [0, 3, 9]}

        def test(links=True):
            return repeated_triplets(
                [slow, fast],
                [{6: 1}, {}],
                0,
                12,
                [2, 1, 1] * 4,
                self.ink,
                10,
                lambda _, a, b, gap: int(not links or b.x % 3 != 0),
            )

        self.assertTrue(test())
        self.assertFalse(test(False))
        slow[3].duration = 1.5
        self.assertFalse(test())
        del slow[3]
        self.assertFalse(test())

    def test_printed_lower_triplet_precedes_regular_eighth_pattern(self):
        high = {i: self.reader.Stem(30 + 35 * i, 40, 100, -1, 2) for i in (0, 6)}
        low = {i: self.reader.Stem(30 + 35 * i, 250, 170, 1, 0.5, 1) for i in range(12)}
        columns = [dict(frets=[[1, 0], [4, 0]] if i in high else [[4, 0]]) for i in range(12)]

        def read():
            return self.reader._measure(
                [high, low],
                [{}, {}],
                np.zeros_like(self.ink),
                20,
                columns,
                0,
                12,
                np.arange(12) * 35 + 30,
                90,
            )

        with patch("tab_voices.lower_triplets", return_value=dict.fromkeys(range(12), 1 / 3)):
            self.assertEqual(read(), [1 / 3] * 12)
            high[6].duration = 1
            self.assertIsNone(read())

    def test_marked_triplet_groups_are_not_six_regular_eighths(self):
        xs = np.arange(12) * 40 + 30
        stems = {i: self.reader.Stem(x, 60, 120, -1, 0.5, 1) for i, x in enumerate(xs)}

        def read():
            return self.reader._beamed_row([stems, {}], [{}] * 12, [0, 6, 12], self.ink, 90, 20, xs, 535)

        with patch("tab_voices._links", side_effect=lambda _, a, b, g: int((b.x - 30) % 120 != 0)):
            with patch("tab_voices._triplet", return_value=True):
                self.assertEqual(read()[0, 6], [{"step": 1 / 3}] * 6)
            with patch("tab_voices._triplet", side_effect=[True, False, False, False]):
                self.assertEqual(read(), {})
            with patch("tab_voices._triplet", return_value=False):
                self.assertEqual(read()[0, 6], [{"step": 0.5}] * 6)

    def test_bar_without_attacks_cannot_disappear_from_the_clock(self):
        self.bar(205)
        self.bar(285)
        with patch("tab_voices.paired_rests", return_value=[((231, 126, 18, 50), None, 1)]):
            with patch("tab_voices.scan") as scan:
                self.assertEqual(self.detect(), {})
                scan.assert_not_called()

    def test_common_rest_inside_an_eighth_pattern(self):
        def read(marks):
            steps = {(a, a + 6): [dict(step=0.5) for i in range(6)] for a in (0, 6)}
            return self.reader._beamed_pauses(steps, marks, np.arange(12) * 40 + 25, [5, 245, 485], 10)

        rests = [((80, 10, 10, 15), None, 1), ((320, 10, 10, 15), None, 1)]
        self.assertEqual(read(rests)[0, 6][1], dict(step=1.5, rest=1))
        self.assertFalse(read(rests[:1]))
        self.assertFalse(read([(box, 0, 1) for box, _, _ in rests]))

    def test_long_bass_curve_requires_pitch_and_both_sides(self):
        from tab_meter import sustained_bass, chord_curves

        stems = {i: self.reader.Stem(x, 205, 105, 1, 2) for i, x in [(0, 40), (3, 450)]}
        xs = [40, 180, 360, 450]
        band = np.zeros_like(self.ink)
        band[119:121, 40:450] = 1
        self.assertFalse(sustained_bass(band, xs, 20, stems, 0, 3))
        self.assertEqual(chord_curves(band, 20), 0)
        band[:] = 0
        for y in [110, 70]:
            cv2.ellipse(band, (245, y), (210, 20), 0, 0, 180, 1, 2)
        band[:, 400:402] = 1
        self.assertTrue(sustained_bass(band, xs, 20, stems, 0, 3))
        self.assertEqual(chord_curves(band[:, 65:425], 20), 2)
        stems[3].head += 10
        self.assertFalse(sustained_bass(band, xs, 20, stems, 0, 3))
