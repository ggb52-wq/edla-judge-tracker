import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import cite_points as cp  # noqa: E402

CITE = "Smith v. Jones Co., No. 22-1234, 2023 WL 1234567, at *2 (E.D. La. Jan. 5, 2023) (Vance, J.)"


def spans_point(text):
    t = cp._norm(text)
    at = t.index("Smith v.")
    return cp._from_spans(cp._spans(t), t, at)


class Points(unittest.TestCase):
    def test_citation_sentence_supports_the_sentence_before(self):
        t = "The duty to defend is broader than the duty to indemnify. See " + CITE + "."
        self.assertEqual(spans_point(t), "The duty to defend is broader than the duty to indemnify.")

    def test_string_cite_led_by_another_case(self):
        t = ("A party waives arbitration by substantially invoking the judicial process. Tenneco Resins, Inc. v. Davy Int'l, "
             "770 F.2d 416 (5th Cir. 1985) (holding that a party did not waive); " + CITE + ".")
        self.assertEqual(spans_point(t), "A party waives arbitration by substantially invoking the judicial process.")

    def test_citation_inside_a_sentence_of_text(self):
        t = "In " + CITE + ", the court held that the duty to defend is broader than the duty to indemnify."
        self.assertTrue(spans_point(t).startswith("In Smith v. Jones Co."))

    def test_explanatory_parenthetical(self):
        t = "Rule. " + CITE + " (citation omitted) (holding that conclusory allegations do not suffice). Next."
        end = t.index("(Vance, J.)") + len("(Vance, J.)")
        self.assertEqual(cp.explain(t, end), "holding that conclusory allegations do not suffice")

    def test_specific_sentence_is_marked(self):
        self.assertTrue(cp.SPECIFIC.search("Here, Plaintiff fails to allege any facts."))
        self.assertFalse(cp.SPECIFIC.search("A plaintiff must allege facts that raise a right to relief."))

    def test_long_sentence_is_cut(self):
        s = cp._clean("word " * 200, cp.st._Words(lambda: {}))
        self.assertLessEqual(len(s), cp.MAX_CHARS + 2)
        self.assertTrue(s.endswith("…"))


if __name__ == "__main__":
    unittest.main()
