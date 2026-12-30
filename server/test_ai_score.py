"""The local model is optional. Exercise its decoded interface with short synthetic examples."""
import unittest
import xml.etree.ElementTree as ET

from ai_score import convert
from musicxml_reference import parse_reference, RecognitionError


def row(sequence):
    pitches = sequence.split()
    tokens = [token.replace("C4_", "L0_").replace("E4_", "L1_").replace("G4_", "L2_")
              for token in pitches]
    return dict(pitches=pitches, tokens=tokens, written=tokens.copy(), sure=[0.99] * len(tokens))


HEAD = "clef-G2 key-0 time-4/4 "
BAR = "note-C4_4 note-E4_4 note-G4_2 barline"


class AiScoreTests(unittest.TestCase):
    def test_measure_attributes_and_courtesy_key(self):
        lines = [row(HEAD + BAR + " key-2b time-3/4 note-C4_2. barline key-1#"),
                 row("clef-G2 key-1# rest-measure barline time-2/4 multirest count-2 "
                     "barline note-C4_4 note-E4_4 barline-end")]
        xml = convert(lines)
        root = ET.fromstring(xml)
        self.assertEqual([n.text for n in root.findall(".//fifths")], ["0", "-2", "1"])
        self.assertEqual([n.text for n in root.findall(".//beats")], ["4", "3", "2"])
        self.assertEqual(len(root.findall(".//measure")), 6)
        ref, total = parse_reference(xml.encode())
        self.assertEqual(total, 16)
        self.assertEqual([e["beat"] for e in ref["events"]], [0, 1, 2, 4, 14, 15])
        # No change to the model output when checking the courtesy key.
        self.assertEqual(lines[0]["pitches"][-1], "key-1#")

    def test_refuse_unconfirmed_or_misplaced_changes(self):
        for change in ["time-3/4 " + BAR, "key-2b key-1# " + BAR, "time-0/4 " + BAR,
                       "note-C4_2 time-2/4 note-G4_2 barline", "key-1b barline", "key-2b"]:
            with self.subTest(change=change), self.assertRaises(RecognitionError):
                convert([row(HEAD + BAR + " " + change)])
        with self.assertRaises(RecognitionError):
            convert([row(HEAD + BAR + " key-1#"), row("clef-G2 key-2b " + BAR)])
        with self.assertRaisesRegex(RecognitionError, "延音"):
            convert([row(HEAD + BAR + " note-C4_2 tie rest-2 barline note-C4_2 rest-2 barline")])

    def test_ties_on_one_member_of_a_chord_cross_a_staff_break(self):
        xml = convert([row(HEAD + "note-C4_2 note-E4_2 tie chord note-G4_2 barline"),
                       row("clef-G2 key-0 note-E4_4 chord note-C4_4 note-G4_2. barline-end")])
        ref, total = parse_reference(xml.encode(), 2, 7)
        self.assertEqual(total, 8)
        self.assertEqual([(e["beat"], e["midi"], e["durationBeats"]) for e in ref["events"]],
                         [(7, [60], 2), (9, [64, 67], 3), (11, [60], 1), (12, [67], 3)])
        self.assertTrue(all("cursor" not in e for e in ref["events"]))
        root = ET.fromstring(xml)
        self.assertEqual([e.get("type") for e in root.findall(".//notations/tied")], ["start", "stop"])
        self.assertEqual(len(root.findall(".//dot")), 1)

    def test_expand_measured_rests_and_keep_clef_change(self):
        xml = convert([row("clef-F4 key-3b time-6/8 rest-measure barline multirest count-2 clef-G2 "
                           "barline note-C4_4 note-E4_4 note-G4_4 barline rest-1 barline-end")])
        root = ET.fromstring(xml)
        self.assertEqual(len(root.findall(".//rest[@measure='yes']")), 4)
        self.assertEqual([e.text for e in root.findall(".//clef/sign")], ["F", "G"])
        self.assertEqual(root.findtext(".//fifths"), "-3")
        ref, total = parse_reference(xml.encode())
        self.assertEqual((total, ref["events"][0]["beat"]), (15, 9))

    def test_chord_in_triplet_and_grace(self):
        source = row("clef-C3 time-C| grace-C4_16 note-C4_4:3 chord note-G4_4:3 "
                     "note-E4_4:3 note-G4_4:3 rest-2 barline-double")
        source["written"] = [token.removesuffix(":3") for token in source["tokens"]]
        xml = convert([source])
        root = ET.fromstring(xml)
        self.assertEqual(root.findtext(".//beats"), "2")
        self.assertEqual(root.findtext(".//beat-type"), "2")
        self.assertEqual(len(root.findall(".//time-modification")), 4)
        self.assertEqual(len(root.findall(".//grace")), 1)
        self.assertEqual([x.get("type") for x in root.findall(".//tuplet")], ["start", "stop"])
        ref, total = parse_reference(xml.encode())
        self.assertEqual(total, 4)
        self.assertEqual([e["beat"] for e in ref["events"]], [0, 0.666667, 1.333333])

    def test_accidentals_and_jump_precedence(self):
        source = row("clef-G2 time-C note-C#4_4 note-C4_4 note-G4_2 barline")
        source["tokens"][2:4] = ["acc-#", "note-L0_4", "acc-n", "note-L0_4"]
        source["written"] = source["tokens"].copy()
        source["sure"] = [0.9] * len(source["tokens"])
        ref, _ = parse_reference(convert([source]).encode())
        self.assertEqual([e["midi"] for e in ref["events"]], [[61], [60], [67]])
        with self.assertRaisesRegex(RecognitionError, "反复"):
            convert([row(HEAD + "rest-8 barline"), row("clef-G2 " + BAR + " repeat-end")])

    def test_refuse_ambiguous_duration_or_unsafe_constructs(self):
        for sequence in [
            "repeat-start " + BAR, BAR + " repeat-end", "ending " + BAR, "D.S. " + BAR,
            "segno " + BAR, "coda " + BAR, "<unknown> " + BAR, "tremolo " + BAR,
            "chord " + BAR, "tie " + BAR, "note-C4_4 tie note-E4_4 rest-2 barline",
            "note-C4_1 tie barline", "note-C4_4 tie rest-4 note-C4_2 barline",
            "note-C4_1 chord note-E4_2 barline", "note-C4_4:3 note-C4_2:3 rest-2 barline",
            "rest-4 barline", "rest-2 rest-1 barline", "multirest barline", "multirest count-0 barline",
            "multirest count-9 count-9 count-9 barline", "multirest count-2 rest-4 barline",
            "rest-measure rest-4 barline", "note-C4_0 barline", "note-C4_4:0 barline",
            "note-C4_4 note-E4_4 note-G4_2", "note-A9_1 barline", "barline " + BAR,
        ]:
            with self.subTest(sequence=sequence), self.assertRaises(RecognitionError):
                convert([row(HEAD + BAR + " " + sequence)])

    def test_reject_bad_input_and_disappearing_tokens(self):
        for invalid in [[], [None], [{}], [row("")], [row("clef-G2 " + BAR)], [row("time-C " + BAR)],
                        [row(HEAD + BAR), row("clef-F4 key-0 " + BAR)],
                        [row(HEAD + BAR), row("clef-G2 key-1b " + BAR)]]:
            with self.subTest(invalid=invalid), self.assertRaises(RecognitionError):
                convert(invalid)
        for field, value in [("sure", float("nan")), ("tokens", "repeat-end"),
                             ("written", "repeat-start"), ("tokens", "note-L1_1"), ("written", "<unknown>")]:
            invalid = row(HEAD + BAR)
            invalid[field][3] = value
            with self.subTest(field=field, value=value), self.assertRaises(RecognitionError):
                convert([invalid])
