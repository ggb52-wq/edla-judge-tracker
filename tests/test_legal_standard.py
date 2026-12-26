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


# ------------------------------------------------------------------------------------------------ round-3 citation forms

import collections  # noqa: E402
from types import SimpleNamespace  # noqa: E402


def fake_st(units_by_rid, current=None):
    """A Standard stand-in: one block per ruling (newest first), each with the given units; one group of every
    ruling's first unit."""
    blocks = [{"rid": rid, "units": [{"segs": segs} for segs in units]} for rid, units in units_by_rid]
    rids = [rid for rid, _u in units_by_rid]
    return SimpleNamespace(blocks=blocks, copy={r: r for r in rids}, place={r: i for i, r in enumerate(rids)},
                           current=set(current if current is not None else rids), reps=rids,
                           groups=[{"members": [(i, 0) for i in range(len(blocks))]}])


def cite(key, pin, f="F", **kw):
    return dict({"c": key, "pin": pin, "sig": "", "f": f}, **kw)


class StatuteTitles(unittest.TestCase):
    def test_a_title_the_judges_rulings_do_not_give_the_section(self):
        titles = {"1332": collections.Counter({"28": 9, "23": 1}), "1983": collections.Counter({"42": 3, "28": 2})}
        self.assertEqual(ls.statute_title("23 U.S.C. § 1332", titles), "28 U.S.C. § 1332")
        self.assertEqual(ls.statute_title("23 U.S.C. § 1332(a)(1)", titles), "28 U.S.C. § 1332(a)(1)")
        self.assertEqual(ls.statute_title("28 U.S.C. § 1332", titles), "28 U.S.C. § 1332")
        # two titles the judge's rulings both give: left as written
        self.assertEqual(ls.statute_title("28 U.S.C. § 1983", titles), "28 U.S.C. § 1983")
        self.assertEqual(ls.statute_title("Fed. R. Civ. P. 56(a)", titles), "Fed. R. Civ. P. 56(a)")

    def test_counted_once_a_ruling(self):
        b = [{"rid": "r1", "units": [{"segs": [{"lit": "28 U.S.C. § 1332(a)"}, {"lit": "28 U.S.C. § 1332"}]}]},
             {"rid": "r2", "units": [{"segs": [{"c": 1, "tail": [{"rel": "citing", "c": [{"lit": "23 U.S.C. § 1332"}]}]}]}]}]
        self.assertEqual(ls.statute_titles([b])["1332"], collections.Counter({"28": 1, "23": 1}))


class PinVotes(unittest.TestCase):
    def test_the_page_most_of_the_versions_rulings_give(self):
        st = fake_st([("scott", [["X. ", cite("565 F.3d 228", "232"), "."]]), ("davis", [["X. ", cite("565 F.3d 228", "239, 244"), "."]]),
                      ("hilton", [["X. ", cite("565 F.3d 228", "239, 244"), "."]])])
        out = ls.vote_pins(st, 0, ["X. ", cite("565 F.3d 228", "232"), "."])
        self.assertEqual(out[1]["pin"], "239, 244")

    def test_the_newest_ruling_breaks_a_tie(self):
        st = fake_st([("new", [["X. ", cite("565 F.3d 228", "240"), "."]]), ("old", [["X. ", cite("565 F.3d 228", "232"), "."]])])
        self.assertEqual(ls.vote_pins(st, 0, ["X. ", cite("565 F.3d 228", "232"), "."])[1]["pin"], "240")

    def test_rulings_of_another_version_do_not_vote(self):
        st = fake_st([("a", [["X. ", cite("565 F.3d 228", "232"), "."]]), ("b", [["X. ", cite("565 F.3d 228", "239"), "."]]),
                      ("c", [["X. ", cite("565 F.3d 228", "239"), "."]])], current=["a"])
        self.assertEqual(ls.vote_pins(st, 0, ["X. ", cite("565 F.3d 228", "232"), "."])[1]["pin"], "232")

    def test_an_id_and_a_citation_without_a_page_keep_theirs(self):
        st = fake_st([("a", [["X. ", cite("565 F.3d 228", "239"), "."]]), ("b", [["X. ", cite("565 F.3d 228", "239"), "."]])])
        out = ls.vote_pins(st, 0, ["X. ", cite("565 F.3d 228", "232", f="I"), " ", cite("565 F.3d 228", ""), "."])
        self.assertEqual([out[1]["pin"], out[3]["pin"]], ["232", ""])


class Reported(unittest.TestCase):
    def setUp(self):
        self.real = ls.sc.authority
        table = {"2017 WL 1379453": {"n": "Austin v. Kroger Tex., L.P.", "p": "5th Cir. 2017"},
                 "864 F.3d 326": {"n": "Austin v. Kroger Tex., L.P.", "p": "5th Cir. 2017"},
                 "910 F.2d 167": {"n": "Lavespere", "p": "5th Cir. 1990"}}
        ls.sc.authority = lambda key, names=None: dict(table.get(key, {}), k=key)

    def tearDown(self):
        ls.sc.authority = self.real

    def test_a_westlaw_citation_the_judges_other_rulings_give_in_a_reporter(self):
        st = fake_st([("new", [["X. ", cite("2017 WL 1379453", "*9"), "."]]),
                      ("old", [["X. ", cite("864 F.3d 326", "336"), "."]])], current=["new"])
        out = ls.vote_pins(st, 0, ["X. ", cite("2017 WL 1379453", "*9", tail=["(quoting Lavespere)"]), "."])
        self.assertEqual((out[1]["c"], out[1]["pin"], out[1]["tail"]), ("864 F.3d 326", "336", ["(quoting Lavespere)"]))
        self.assertEqual(st.twins, {"2017 WL 1379453": "864 F.3d 326"})
        self.assertTrue(ls.same_decision("2017 WL 1379453", "864 F.3d 326"))
        self.assertFalse(ls.same_decision("2017 WL 1379453", "910 F.2d 167"))

    def test_the_id_after_it_takes_the_reporters_page(self):
        st = fake_st([("new", [["X. ", cite("2017 WL 1379453", "*9", f="I", ip=1), "."]]),
                      ("old", [["X. ", cite("864 F.3d 326", "337", f="I"), "."]])], current=["new"])
        out = ls.vote_pins(st, 0, ["X. ", cite("2017 WL 1379453", "*9", f="I", ip=1), "."])
        self.assertEqual((out[1]["c"], out[1]["pin"], "ip" in out[1]), ("864 F.3d 326", "337", False))

    def test_without_a_reporter_citation_the_westlaw_one_stays(self):
        st = fake_st([("new", [["X. ", cite("2017 WL 1379453", "*9"), "."]])])
        self.assertEqual(ls.vote_pins(st, 0, ["X. ", cite("2017 WL 1379453", "*9"), "."])[1]["c"], "2017 WL 1379453")


class History(unittest.TestCase):
    def test_the_history_most_of_the_judges_full_citations_give(self):
        little = {"rel": "abrogated on other grounds by", "c": [{"c": "37 F.3d 1069", "pin": "", "sig": ""}], "h": 1}
        st = fake_st([("a", [["X. ", cite("910 F.2d 167", "174", tail=[little]), "."]]),
                      ("b", [["Y. ", cite("910 F.2d 167", "185"), "."]]),
                      ("c", [["Z. ", cite("910 F.2d 167", "174", tail=[little]), "."]])])
        self.assertEqual(ls.history_of(st, "910 F.2d 167"), little)
        self.assertIsNone(ls.history_of(st, "550 U.S. 544"))


class QuotationSlips(unittest.TestCase):
    def test_nested_quotation_marks_the_wrong_way_round(self):
        out = ls.quote_period(["where the judge is the trier of fact, \u2018\u201cthe district court has somewhat greater "
                               "discretion\u201d\u2019 when considering a motion. ", {"c": 1, "pin": "293", "sig": ""}, "."])
        self.assertIn("\u201c\u2018the district court has somewhat greater discretion\u2019\u201d", out[0])
        out = ls.quote_period(["\u201cOrdinarily, \u2018credibility determinations\u2019 are jury functions.\u201d ",
                               {"c": 1, "pin": "293", "sig": ""}, "."])
        self.assertTrue(out[0].startswith("\u201cOrdinarily, \u2018credibility"))

    def test_a_closing_parenthesis_nothing_opened(self):
        out = ls.quote_period(["\u201cOrdinarily, jury functions.\u201d ", {"c": 1, "pin": "293", "sig": "",
                               "tail": [{"rel": "quoting", "c": [{"c": 2, "pin": "255", "sig": ""}]}]}, ")."])
        self.assertEqual(out[-1], ".")
        # a parenthesis the sentence opened is closed as written
        out = ls.quote_period(["The rule (as Smith states, ", {"c": 1, "pin": "2", "sig": ""}, ") applies."])
        self.assertEqual(out[-1], ") applies.")


class CloseQuotesTest(unittest.TestCase):
    """A quotation the judge opens and does not close closes at the end of its sentence (close_quotes)."""

    def test_an_open_quotation_closes_at_the_sentence_end(self):
        # Judge Vitter's Rule 54(b) rulings: "which \u201cshould be used sparingly." with no closing mark
        u1 = {"s": ["Reconsideration under Rule 59(e) has been described as an \u201cextreme remedy\u201d which \u201cshould be used sparingly."]}
        u2 = {"s": ["Courts have considerable discretion in deciding a Rule 59(e) motion. ", {"c": 1, "pin": "479", "sig": ""}, "."]}
        ls.close_quotes([u1, u2])
        self.assertTrue(u1["s"][0].endswith(" sparingly.\u201d"))
        u = {"s": ["A party must show \u201ca manifest error of law. ", {"c": 2, "pin": "3", "sig": ""}, "."]}
        ls.close_quotes([u])
        self.assertEqual(u["s"][0], "A party must show \u201ca manifest error of law.\u201d ")

    def test_a_quotation_of_two_sentences_and_a_block_stay(self):
        a = {"s": ["The court said \u201cthis is one sentence. "]}
        b = {"s": ["And this is another.\u201d ", {"c": 1, "pin": "2", "sig": ""}, "."]}
        ls.close_quotes([a, b])
        self.assertEqual(a["s"][0], "The court said \u201cthis is one sentence. ")
        blk = {"s": ["Rule 702 provides: \u201cA witness may testify."], "block": 1}
        ls.close_quotes([blk])
        self.assertEqual(blk["s"][0], "Rule 702 provides: \u201cA witness may testify.")
        # a citation inside the sentence follows the open quotation: the sentence does not end there
        c = {"s": ["Under \u201cthe rule in ", {"c": 1, "pin": "2", "sig": "", "in": 1}, ", courts act."]}
        ls.close_quotes([c])
        self.assertEqual(c["s"][0], "Under \u201cthe rule in ")


class Rule702LeadTest(unittest.TestCase):
    """The words before the amended Rule 702 text (lead_702)."""

    def test_the_judges_lead_in_or_the_default(self):
        self.assertEqual(ls.lead_702("Rule 702 of the Federal Rules of Evidence governs the admissibility of expert witness testimony: "
                                     "A witness who is qualified as an expert by knowledge"),
                         "Rule 702 of the Federal Rules of Evidence governs the admissibility of expert witness testimony:")
        # a sentence that runs into the earlier text: the amended text cannot finish it
        self.assertEqual(ls.lead_702("Rule 702 provides that an expert witness \u201cqualified . . . by knowledge, skill, experience, "
                                     "training, or education may testify\u201d if: (a)"), ls.LEAD_702_DEFAULT)
        self.assertEqual(ls.lead_702(""), "Federal Rule of Evidence 702 provides:")
