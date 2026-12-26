"""The legal-standard drafter (scripts/legal_standard.py): holders, "see also" additions, and the published files.

The tests of version choice and sentence filters are in test_legal_standard_versions.py, and those of the optional
paragraphs and alternative wordings in test_legal_standard_extras.py.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import legal_standard as ls  # noqa: E402


def unit(text):
    return {"segs": [text], "text": text}


class HoldKeys(unittest.TestCase):
    """A ruling holds the draft's sentence only in the draft's words."""

    def same(self, a, b):
        return bool(ls.hold_keys(unit(a)) & ls.hold_keys(unit(b)))

    def test_pdf_breaks_hyphens_and_can_not_read_as_written(self):
        self.assertTrue(self.same("A court must d raw all inferences for the n onmoving party.",
                                  "A court must draw all inferences for the non-moving party."))
        self.assertTrue(self.same("The court can not weigh the evidence.", "The court cannot weigh the evidence."))

    def test_leading_connective_and_articles_pass(self):
        self.assertTrue(self.same("However, the court must accept the facts as true.",
                                  "The court must accept the facts as true."))
        self.assertTrue(self.same("A court must accept all well-pleaded facts as true.",
                                  "The court must accept all well-pleaded facts as true."))

    def test_a_changed_word_does_not_hold(self):
        self.assertFalse(self.same("A court must accept all well-pleaded facts as true and liberally construe all factual "
                                   "allegations in the light most favorable to the plaintiff.",
                                   "A court must accept all well-pleaded facts as true and construe all factual "
                                   "allegations in the light most favorable to the plaintiff."))
        self.assertFalse(self.same("The plaintiff must show that his claim is plausible.",
                                   "The plaintiff must show that her claim is plausible."))

    def test_citations_are_not_words_of_the_sentence(self):
        a = {"segs": ["The court must accept the facts as true. ", {"c": 1, "pin": "774"}, "."], "text": ""}
        b = {"segs": ["The court must accept the facts as true. ", {"c": 2, "pin": "437"}, "."], "text": ""}
        self.assertTrue(ls.hold_keys(a) & ls.hold_keys(b))


class SeeAlso(unittest.TestCase):
    def test_added_citations_join_the_last_citation_sentence_and_are_marked(self):
        segs = ["The court must accept the facts as true. ", {"c": 1, "pin": "774", "sig": ""}, "."]
        out = ls.with_seealso(segs, [{"c": 2, "pin": "437"}, {"c": 3, "pin": "638"}])
        cites = [s for s in out if isinstance(s, dict)]
        self.assertEqual([c["c"] for c in cites], [1, 2, 3])
        self.assertEqual(cites[1]["sig"], "See also")
        self.assertEqual(cites[2]["sig"], "")
        self.assertEqual([bool(c.get("add")) for c in cites], [False, True, True])
        self.assertEqual(out[-1], ".")
        self.assertEqual(ls.with_seealso(segs, []), segs)

    def test_court_order_within_a_signal(self):
        ranks = {}
        for key, k, p in [(1, "550 U.S. 544", "2007"), (2, "378 F.3d 433", "5th Cir. 2004"),
                          (3, "726 F.3d 631", "5th Cir. 2013"), (4, "2017 WL 615414", "E.D. La. Feb. 15, 2017")]:
            ranks[key] = (k, p)
        real = ls.sc.authority

        def fake(key, names=None):
            k, p = ranks[key]
            return {"k": k, "p": p, "n": "", "s": "", "d": ""}
        ls.sc.authority = fake
        try:
            order = sorted(ranks, key=ls.cite_rank)
        finally:
            ls.sc.authority = real
        self.assertEqual(order, [1, 3, 2, 4])


class PublishedFiles(unittest.TestCase):
    """data/standards/ as the site reads it: every index row has its file, and every index into the file's tables
    stands."""

    DIR = ROOT / "data" / "standards"

    def test_files(self):
        index = self.DIR / "index.json"
        if not index.exists():
            self.skipTest("no drafts on file")
        ix = json.loads(index.read_text(encoding="utf-8"))
        self.assertEqual(ix.get("v"), 1)
        keys = {t[0] if isinstance(t, list) else t.get("key") for t in ix["topics"]}
        for code, topics in ix["judges"].items():
            F = json.loads((self.DIR / f"{code}.json").read_text(encoding="utf-8"))
            nr, na = len(F["rulings"]), len(F["auth"])
            self.assertEqual(set(topics), set(F["topics"]), code)
            for key, T in F["topics"].items():
                self.assertIn(key, keys, (code, key))
                row = topics[key]
                self.assertEqual(row[:2], [T["n"], T["latest"]], (code, key))
                self.assertEqual(len(row) == 3, bool(T.get("one")), (code, key))
                units = [u for p in T["paras"] for u in p["u"]] + [u for e in T.get("extra") or [] for u in e["u"]]
                self.assertTrue(T["paras"], (code, key))
                for u in units:
                    self.assertTrue(u["s"], (code, key))
                    for ri, page in u.get("src") or []:
                        self.assertTrue(0 <= ri < nr, (code, key))
                    if u.get("own"):
                        self.assertTrue(u.get("src"), (code, key))
                    for s in u["s"]:
                        if isinstance(s, dict) and s.get("c") is not None:
                            self.assertTrue(0 <= s["c"] < na, (code, key))
                for a, n, share, flag in T["auth"]:
                    self.assertTrue(0 <= a < na and n >= 1 and 0 <= share <= 1 and flag in (0, 1), (code, key))
                for ri in T["recent"]:
                    self.assertTrue(0 <= ri < nr, (code, key))


if __name__ == "__main__":
    unittest.main()
