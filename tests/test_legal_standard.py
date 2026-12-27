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


# ------------------------------------------------------------------------------------------------ round-4 citations

class HistoryCarriedTest(unittest.TestCase):
    def test_the_drafts_first_citation_carries_the_judges_history(self):
        # Judge Papillion's Crane: "abrogated on other grounds by Tuttle v. Gallegos" in her newest qualified-immunity
        # ruling; the wording chosen cites Crane without it.
        tuttle = {"rel": "abrogated on other grounds by", "c": [{"c": "180 F.4th 209", "pin": "", "sig": ""}], "h": 1}
        crane = cite("50 F.4th 453", "461")
        segs = ["X. ", crane, "."]
        out = ls.with_seealso(segs, [{"hist": "50 F.4th 453", "tail": tuttle}])
        self.assertEqual(out[1]["tail"], [tuttle])
        self.assertNotIn("tail", crane)                       # the reader's unit is left as it was
        # With a see-also citation too: the history goes to the judge's citation, the see-also after it.
        out = ls.with_seealso(segs, [{"hist": "50 F.4th 453", "tail": tuttle}, {"c": "555 U.S. 223", "pin": "232"}])
        self.assertEqual([x.get("c") for x in out if isinstance(x, dict)], ["50 F.4th 453", "555 U.S. 223"])
        self.assertEqual(out[1]["tail"], [tuttle])
        self.assertEqual((out[-3], out[-2]["sig"], out[-2]["add"]), ("; ", "See also", 1))


class RuleCiteTest(unittest.TestCase):
    def fake(self, chosen, others):
        units = [chosen] + others
        blocks = [{"rid": i, "units": [{"segs": u}]} for i, u in enumerate(units)]
        return SimpleNamespace(blocks=blocks, groups=[{"members": [(i, 0) for i in range(len(units))]}],
                               unit=lambda m: blocks[m[0]]["units"][m[1]])

    def test_a_quotation_the_wording_chosen_leaves_uncited(self):
        # Judge Milazzo's Rule 702 quotation: Jacobson's wording gives no citation, JRK's gives "Fed. R. Evid. 702."
        q = "Rule 702 provides: \u201cA witness may testify.\u201d"
        st = self.fake([q], [[q + " ", {"lit": "Fed. R. Evid. 702", "sig": ""}, "."]])
        self.assertEqual(ls.rule_cite(st, 0, [q]), [q + " ", {"lit": "Fed. R. Evid. 702", "sig": ""}, "."])
        # A unit with a citation of its own, or not a quotation, keeps its segments.
        self.assertEqual(ls.rule_cite(st, 0, ["Plain sentence."]), ["Plain sentence."])
        segs = [q + " ", cite("509 U.S. 579", "589"), "."]
        self.assertEqual(ls.rule_cite(st, 0, segs), segs)
        # Other copies that cite a case, or nothing: no citation added.
        st = self.fake([q], [[q + " ", cite("509 U.S. 579", "589"), "."], [q]])
        self.assertEqual(ls.rule_cite(st, 0, [q]), [q])


class PlainAddTest(unittest.TestCase):
    def test_an_authority_the_judge_cites_with_no_signal_joins_the_citations(self):
        # Judge Morgan cites Little for the sentence with no signal ("Hathaway ...; Little ..."): no "see also".
        segs = ["X. ", cite("37 F.3d 1069", "1075"), "."]
        out = ls.with_seealso(segs, [{"c": "476 F.3d 593", "pin": "598", "plain": 1}])
        self.assertEqual((out[2], out[3]["sig"], "plain" in out[3]), ("; ", "", False))
        # After a plain one, the others still go under "see also"; after a signal, a plain one does too.
        out = ls.with_seealso(segs, [{"c": "476 F.3d 593", "pin": "598", "plain": 1}, {"c": "477 U.S. 317", "pin": "322"}])
        self.assertEqual([x["sig"] for x in out if isinstance(x, dict)], ["", "", "See also"])
        out = ls.with_seealso(["X. ", cite("37 F.3d 1069", "1075", sig="See"), "."], [{"c": "476 F.3d 593", "pin": "598", "plain": 1}])
        self.assertEqual([x["sig"] for x in out if isinstance(x, dict)], ["See", "See also"])


class FormsRound4Test(unittest.TestCase):
    def test_history_by_a_statute_is_the_cases_history(self):
        # Judge Brown's Douglass: "..., superseded by statute on other grounds, 28 U.S.C. § 636(b)(1)." in italics.
        out = ls.history_tails(["A rule. ", {"c": 3, "pin": "1428–29", "sig": "", "in": 1}, ", superseded by statute on other grounds, ",
                                {"lit": "28 U.S.C. § 636(b)(1)", "sig": ""}, "."])
        self.assertEqual(out, ["A rule. ", {"c": 3, "pin": "1428–29", "sig": "", "tail": [
            {"rel": "superseded by statute on other grounds", "c": [{"lit": "28 U.S.C. § 636(b)(1)", "sig": ""}], "h": 1}]}, "."])
        # Inside a textual sentence it stays marked as such.
        out = ls.history_tails(["As held in ", {"c": 3, "pin": "", "sig": "", "in": 1}, ", superseded by statute on other grounds, ",
                                {"lit": "28 U.S.C. § 636(b)(1)", "sig": ""}, ", the rule holds."])
        self.assertEqual(out[1].get("in"), 1)

    def test_emphasis_inside_a_parenthetical_of_other_changes(self):
        self.assertEqual(ls.drop_emphasis("(emphasis added; alterations omitted)"), "(alterations omitted)")
        self.assertEqual(ls.drop_emphasis("(internal quotation marks omitted; emphasis added)"), "(internal quotation marks omitted)")
        self.assertEqual(ls.drop_emphasis("(emphasis in original; citations omitted)"), "(emphasis omitted; citations omitted)")
        self.assertEqual(ls.drop_emphasis("(citation omitted)"), "(citation omitted)")

    def test_own_cite_moves_to_a_sentence_a_recent_ruling_holds(self):
        # Round 5, SSV recon 2.1: the first sentence's wording stands in a 2022 ruling alone; the ruling of Aug. 6, 2026
        # holds the second sentence.
        R = [{"date": "2026-11-20"}, {"date": "2022-08-03"}, {"date": "2026-08-06"}]
        mk = lambda: {"recon": {"paras": [{"u": [{"s": ["A."], "own": 1, "src": [[1, 3]]}, {"s": ["B."], "src": [[2, 5], [1, 3]]}, {"s": ["C."], "src": [[2, 5]]}]},
                                          {"u": [{"s": ["D."], "own": 1, "src": [[2, 6], [1, 4]]}, {"s": ["E."], "src": [[0, 2]]}]},
                                          {"u": [{"s": ["F."], "own": 1, "src": [[1, 4]]}, {"s": ["G."], "src": [[1, 5]]}]},
                                          {"u": [{"s": ["H."], "own": 1, "src": [[1, 4]]}, {"s": ["Rule 702."], "cur": 1, "src": [[2, 5]]}]}]}}
        T = mk()
        self.assertEqual(ls.own_later(T, R), 1)
        self.assertEqual([[i for i, u in enumerate(p["u"]) if u.get("own")] for p in T["recon"]["paras"]], [[1], [0], [0], [0]])
        T = mk()
        self.assertEqual(ls.own_later(T, [{}, {}, {}]), 0)            # no dates: as built
        self.assertEqual([[i for i, u in enumerate(p["u"]) if u.get("own")] for p in T["recon"]["paras"]], [[0], [0], [0], [0]])

    def test_authority_table_rows(self):
        # Round 5: no row without a name (JTM r12b6 "550 U.S. 547", DJP remand "502 U.S. 1049"); a decision cited by Westlaw
        # number and by reporter is one row (JTM recon: Austin, 6 and 3 rulings).
        ls.sc.reset()
        ls.sc.set_citations([("864 F.3d 326", "Austin v. Kroger Tex., L.P.", "5th Cir.", "2017"), ("910 F.2d 167", "Lavespere v. Niagara Mach. & Tool Works, Inc.", "5th Cir.", "1990")])
        try:
            w = ls.Writer("JTM", "Jane Triche Milazzo", {}, {}, {})
            rows = ls.auth_rows(w, {"910 F.2d 167": 9, "2017 WL 1379453": 6, "864 F.3d 326": 3, "502 U.S. 1049": 1}, {"864 F.3d 326", "910 F.2d 167"},
                                {"2017 WL 1379453": "864 F.3d 326"}, 12, lambda k: 0.5)
            self.assertEqual([(w.auth[i]["k"], n, d) for i, n, _s, d in rows], [("864 F.3d 326", 9, 1), ("910 F.2d 167", 9, 1)])
            self.assertTrue(all(w.auth[i]["n"] for i, *_ in rows))
            rows = ls.auth_rows(w, {"2017 WL 1379453": 6, "864 F.3d 326": 8}, {"864 F.3d 326"}, {"2017 WL 1379453": "864 F.3d 326"}, 12, lambda k: 0)
            self.assertEqual([n for _i, n, _s, _d in rows], [12])           # never more rulings than the standard has
        finally:
            ls.sc.reset()

    def test_authority_table_order_among_equals(self):
        # Round 6: among authorities cited in as many rulings, those the draft cites come first, then the larger share of
        # the court's rulings (the 30-row limit had cut Alvarez, Doe, and Holmes, which Judge Africk's fee draft cites)
        ls.sc.reset()
        many = [(f"{100 + i} F.3d {i + 1}", f"Party{chr(65 + i % 26)}{i} v. Other{i}", "5th Cir.", "2010") for i in range(ls.AUTH_LIST + 4)]
        ls.sc.set_citations(many)
        try:
            w = ls.Writer("LMA", "Lance M. Africk", {}, {}, {})
            keys = [k for k, *_ in many]
            last = max(keys)
            share = {keys[3]: 0.9, keys[5]: 0.6}
            rows = ls.auth_rows(w, {k: 1 for k in keys}, {last}, {}, 12, lambda k: share.get(k, 0.1))
            got = [w.auth[i]["k"] for i, *_ in rows]
            self.assertEqual(len(got), ls.AUTH_LIST)
            self.assertEqual(got[:3], [last, keys[3], keys[5]])
            # more rulings still come first
            rows = ls.auth_rows(w, {**{k: 1 for k in keys}, keys[7]: 2}, {last}, {}, 12, lambda k: share.get(k, 0.1))
            self.assertEqual([w.auth[i]["k"] for i, *_ in rows][:2], [keys[7], last])
        finally:
            ls.sc.reset()

    def test_parentheticals_in_the_file(self):
        # Round 5: rule 1.5(b)'s order at the time of writing (a cached reading holds the order of the code that read
        # it; WBV r56 1.5), the Bluebook's words for the omission (JTM r12b1), and the apostrophe the sentences print
        # (CJB daubert 4.2: "an expert's reliability" inside a quoted parenthetical).
        w = ls.Writer("WBV", "Wendy B. Vitter", {}, {}, {})
        q = {"rel": "quoting", "c": []}
        out = w.tails(["(internal quotations omitted)", q])
        self.assertEqual([x if isinstance(x, str) else x["rel"] for x in out], ["quoting", "(internal quotation marks omitted)"])
        self.assertEqual(w.tails(["(\u201c[A] trial judge has considerable leeway in determining how to test an expert's reliability.\u201d)"]),
                         ["(\u201c[A] trial judge has considerable leeway in determining how to test an expert\u2019s reliability.\u201d)"])
        self.assertEqual(w.tails(["(en banc)", "(citations omitted)"]), ["(en banc)", "(citations omitted)"])
        # rule 10.6.2 (DJP r56 2.3): the last member of "first citing ...; then citing ..." takes "and then"
        self.assertEqual(w.tails([{"x": ["first citing ", "A", "; then citing ", "B"]}]), [{"x": ["first citing A; and then citing B"]}])
        self.assertEqual(w.tails([{"x": ["first citing A; then quoting B; then citing ", "C"]}]), [{"x": ["first citing A; then quoting B; and then citing C"]}])
        self.assertEqual(w.tails([{"x": ["first citing A; and then citing B"]}]), [{"x": ["first citing A; and then citing B"]}])
        self.assertEqual(w.tails([{"x": ["holding so; then citing B"]}]), [{"x": ["holding so; then citing B"]}])

    def test_a_per_curiam_decision(self):
        real = ls.sc.authority
        ls.sc.authority = lambda key, names=None, judge=None: {"k": key, "n": {"572 U.S. 650": "Tolan v. Cotton"}.get(key, "Doe v. Roe")}
        try:
            self.assertEqual(ls.per_curiam("572 U.S. 650", []), ["(per curiam)"])
            self.assertEqual(ls.per_curiam("572 U.S. 650", ["(per curiam)", "(quoting X)"]), ["(per curiam)", "(quoting X)"])
            self.assertEqual(ls.per_curiam("572 U.S. 650", ["(citation omitted)"]), ["(per curiam)", "(citation omitted)"])
            self.assertEqual(ls.per_curiam("551 U.S. 89", []), [])          # the name does not match: nothing added
            self.assertEqual(ls.per_curiam("550 U.S. 544", []), [])
        finally:
            ls.sc.authority = real


# ------------------------------------------------------------------------------------------------ round-4 asides (K4)

import tempfile  # noqa: E402
from unittest import mock  # noqa: E402

FLORES = ("In considering the record, the Court \u201cview[s] the evidence in the light most favorable to the nonmovant\u201d"
          "\u2014here, Pittman\u2014\u201cand draw[s] all reasonable inferences in that party\u2019s favor.\u201d ")
FLORES_CUT = ("In considering the record, the Court \u201cview[s] the evidence in the light most favorable to the nonmovant and "
              "draw[s] all reasonable inferences in that party\u2019s favor.\u201d ")


def aside_unit(text, segs=None):
    segs = segs or [text]
    t = ls.prop_text(segs)
    return {"text": text, "page": 4, "para": 0, "segs": segs, "keys": [], "rec": False, "amb": False, "specific": True,
            "sh": ls.shingles(t), "words": len(ls.WORD_RE.findall(t.lower())), "block": False}


class CutAsides(unittest.TestCase):
    """The fourth exception to the extractive rule: an aside on the judge's own case is cut from a general sentence."""

    def run_cut(self, units, title="Pittman v. United States Postal Service"):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "op.txt"
            p.write_text("PITTMAN\nVERSUS\nUNITED STATES POSTAL SERVICE\nORDER AND REASONS\n" + " ".join(u["text"] for u in units),
                         encoding="utf-8")
            per = {("BSL", "r56"): [{"rid": "2:25-cv-00787|36", "date": "2026-12-01", "units": units}]}
            with mock.patch.object(ls, "text_path", return_value=p):
                ls.cut_asides(per, {"2:25-cv-00787|36": {"case": "2:25-cv-00787", "doc": "36", "title": title}})
        return units

    def test_the_aside_is_cut_and_the_sentence_read_again(self):
        cite = {"c": "855 F. App\u2019x 203", "pin": "204", "sig": ""}
        u = aside_unit(FLORES + "Flores v. Wal-Mart Stores Texas, L.L.C., 855 F. App\u2019x 203, 204 (5th Cir. 2021).",
                       [FLORES, cite, "."])
        self.run_cut([u])
        self.assertTrue(u["cut"])
        self.assertEqual(u["segs"], [FLORES_CUT, cite, "."])
        self.assertFalse(u["specific"])               # read again without the aside: a general statement
        self.assertTrue(ls.usable(u))
        self.assertEqual(u["sh"], ls.shingles(ls.prop_text([FLORES_CUT])))

    def test_a_sentence_that_still_names_the_case_stays_out(self):
        t = "When, as here, Pittman has alleged an indeterminate amount of damages, the removing defendant must prove the amount."
        u = self.run_cut([aside_unit(t)])[0]
        self.assertTrue(u["cut"])
        self.assertTrue(u["specific"])                # "Pittman" is a word of the case
        self.assertFalse(ls.usable(u))

    def test_an_aside_inside_a_citation_is_not_cut(self):
        t = "The rule is settled. Smith v. Jones, 1 F.4th 1 (5th Cir. 2021) (where, as here, the plaintiff sued)."
        u = aside_unit(t, ["The rule is settled. ", {"c": "1 F.4th 1", "pin": "", "sig": "", "tail": ["(where, as here, the plaintiff sued)"]}, "."])
        self.run_cut([u])
        self.assertNotIn("cut", u)

    def test_the_unit_json_marks_the_rulings_that_add_the_aside(self):
        rows = ["2:25-cv-00787|36", "2:25-cv-00243|76", "2:24-cv-00001|9"]
        blocks = []
        for i, rid in enumerate(rows):
            plain = i == 2
            u = aside_unit(FLORES_CUT if plain else FLORES)
            if not plain:
                u.update({"text": FLORES_CUT, "segs": [FLORES_CUT], "cut": True, "specific": False,
                          "sh": ls.shingles(FLORES_CUT), "words": len(ls.WORD_RE.findall(FLORES_CUT.lower()))})
            else:
                u["specific"] = False
            blocks.append({"rid": rid, "date": "2026-12-0%d" % (3 - i), "topic": "r56", "units": [u]})
        st = ls.Standard("r56", blocks)

        class W:
            def segs(self, s):
                return s

            def r(self, rid):
                return rows.index(rid)
        d = ls.unit_json(W(), st, 0)
        self.assertEqual(d["cut"], 2)
        self.assertEqual(len(d["src"]), 3)
        self.assertIn("aside on the case left out", ls.support_tag(d))


class SingleQuotes(unittest.TestCase):
    """A single quotation mark that a double quotation opens and does not close, or closes without opening, is a
    slip (flawed); a single closing mark that may be an apostrophe is not read as one."""

    def test_slips(self):
        for t in ("Rule 54(b) “authorizes the district court to ‘revise[ ] at any time’ ‘any order or other decision . . . "
                  "[that] does not end the action.” Id.",
                  "“‘[T]he power to reconsider is not cabined by the heightened standards for reconsideration’ governing "
                  "final orders.’”",
                  "Instead the removing defendant must show the connection “is not ‘tenuous, remote, or peripheral.’’”"):
            self.assertTrue(ls.single_slip(t), t)
            self.assertTrue(ls.flawed({"segs": [t]}), t)

    def test_apostrophes_and_closed_quotations(self):
        for t in ("“authorizes the district court to ‘revise[ ] at any time’ ‘any order or other decision . . . [that] "
                  "does not end the action.’”",
                  "“‘the parties’ rights are fixed.’”",
                  "“the court views the evidence in the light most favorable to the plaintiffs’ claims.”",
                  "“at the request of the defendants’”",
                  "“A party’s ‘conclusory allegations’ and the parties’ ‘unsubstantiated assertions’ do not suffice.”",
                  "The court’s ‘inherent power’ is broad.",
                  "“" + "the parties’ " * 20000 + "”"):
            self.assertFalse(ls.single_slip(t), t[:80])

    def test_a_clean_copy_of_the_sentence_prints(self):
        bad = ("“Rule 54(b) authorizes the district court to ‘revise[ ] at any time’ ‘any order or other decision . . . "
               "[that] does not end the action.”")
        good = bad[:-1] + "’”"
        def unit(t):
            return {"text": t, "page": 1, "para": 0, "segs": [t], "keys": [], "rec": False, "amb": False,
                    "specific": False, "sh": ls.shingles(t), "words": len(ls.WORD_RE.findall(t.lower())), "block": False}
        blocks = [{"rid": "2:26-cv-0000%d|1" % i, "date": "2026-0%d-01" % (9 - i), "topic": "recon",
                   "units": [unit(good if i == 1 else bad)]} for i in (1, 2, 3)]
        st = ls.Standard("recon", blocks)
        g = blocks[0]["units"][0]["g"]
        self.assertEqual(st.unit(st.version[g])["text"], good)


class AddedAuthorities(unittest.TestCase):
    """Round 5: an authority added to a draft sentence (assemble(), with_seealso())."""

    QUOTED = "\u201cFederal courts are courts of limited jurisdiction.\u201d "

    def test_plain_needs_the_drafts_own_quotation(self):
        vq = ls.quoted_run({"segs": [self.QUOTED, cite("511 U.S. 375", "377"), "."]})
        self.assertEqual(vq, "federalcourtsarecourtsoflimitedjurisdiction")
        # Ditcharo: the sentence without quotation marks, Manguno after it with no signal
        x = cite("276 F.3d 720", "723")
        bare = {"segs": ["Federal courts are courts of limited jurisdiction. ", cite("511 U.S. 375", "377"), "; ", x, "."]}
        self.assertFalse(ls.cites_plain(bare, x, vq))
        # other quoted words (Namer: the general practice, without "Rule 54(b)")
        other = {"segs": ["\u201cFederal courts are courts of limited subject matter jurisdiction.\u201d ", x, "."]}
        self.assertFalse(ls.cites_plain(other, x, vq))
        # the same quotation, no signal: a source of the quotation in the judge's own ruling
        same = {"segs": [self.QUOTED, cite("511 U.S. 375", "377"), "; ", x, "."]}
        self.assertTrue(ls.cites_plain(same, x, vq))
        # a draft sentence that quotes nothing takes the authority as the judge cites it
        self.assertTrue(ls.cites_plain(same, x, ""))
        y = cite("276 F.3d 720", "723", sig="See also")
        self.assertFalse(ls.cites_plain({"segs": [self.QUOTED, cite("511 U.S. 375", "377"), "; ", y, "."]}, y, vq))

    def test_an_add_that_is_not_plain_goes_under_see_also_after_a_quotation(self):
        out = ls.with_seealso([self.QUOTED, cite("511 U.S. 375", "377"), "."], [{"c": "276 F.3d 720", "pin": "723"}])
        self.assertEqual(out[-2]["sig"], "See also")
        self.assertEqual(out[-2]["add"], 1)

    def test_the_sentence_most_of_the_judges_rulings_cite_it_for(self):
        m = cite("276 F.3d 720", "723")
        st = SimpleNamespace(
            blocks=[{"rid": r, "units": [{"segs": ["Limited. ", m, "."]}, {"segs": ["Strictly construed. ", m, "."]}]} for r in "ab"]
            + [{"rid": "c", "units": [{"segs": ["Limited."]}, {"segs": ["Strictly construed. ", m, "."]}]}],
            copy={"a": "a", "b": "a", "c": "c"},
            groups=[{"members": [(0, 0), (1, 0), (2, 0)]}, {"members": [(0, 1), (1, 1), (2, 1)]}])
        self.assertEqual(ls.cited_elsewhere(st, "276 F.3d 720", {0}), 2)     # a and its copy b count once
        self.assertEqual(ls.cited_elsewhere(st, "276 F.3d 720", {0, 1}), 0)
        self.assertEqual(ls.cited_elsewhere(st, "276 F.3d 720", {1}), 1)

    def test_the_judges_own_page_for_the_rule(self):
        lead = "Once the moving party carries that burden, the nonmoving party must come forward with specific facts showing a genuine dispute for trial. "
        doubt = "These facts must create more than some metaphysical doubt as to the material facts. "
        k = "475 U.S. 574"
        units = [(r, [[lead, cite(k, "587"), "."], [doubt, cite(k, "586"), "."]]) for r in ("a", "b", "c")]
        units.append(("d", [["If the moving party meets its burden, the nonmoving party must come forward with specific facts showing a genuine issue for trial. ",
                             cite(k, "586", sig="See also"), "."]]))
        st = fake_st(units)
        st.topic = "r56"
        for b in st.blocks:
            for u in b["units"]:
                u["text"] = ls.prop_text(u["segs"])
        words = ls.content_words("If the moving party meets its burden, the nonmoving party must come forward with specific facts showing a genuine issue for trial.")
        self.assertEqual(ls.own_rule_pin(st, k, words), "587")
        # no sentence of the judge's that cites it states the rule: the court-wide vote decides (None here)
        self.assertIsNone(ls.own_rule_pin(st, k, ls.content_words("A court may take judicial notice of public records.")))


class CitedNumbers(unittest.TestCase):
    """The authority table marks an authority as cited in the draft only when a printed sentence cites it."""

    def test_numbers_of_the_printed_citations(self):
        units = [{"s": ["A. ", {"c": 3, "pin": "1", "sig": "", "tail": [{"rel": "quoting", "c": [{"c": 7, "pin": "", "sig": ""}]},
                                                                      {"x": ["see ", {"c": 9, "pin": "", "sig": ""}]}]}, ".",
                        {"c": None, "amb": True, "raw": "x"}, {"lit": "Fed. R. Civ. P. 8", "sig": ""}]},
                 {"s": ["B. ", {"c": 0, "pin": "", "sig": "See"}]}]
        self.assertEqual(ls.cited_numbers(units), {0, 3, 7, 9})
        self.assertEqual(ls.cited_numbers([{"s": ["No citation."]}, {}]), set())


class CutTitles(unittest.TestCase):
    """A PACER title cut at 70 characters, completed from the ruling's caption (round 6, second sweep)."""

    HEAD = ["UNITED STATES DISTRICT COURT", "EASTERN DISTRICT OF LOUISIANA"]

    def test_united_states_and_us_are_one_spelling(self):
        cap = self.HEAD + ["TERREBONNE PARISH", "CONSOLIDATED GOVERNMENT", "CIVIL ACTION", "VERSUS", "NO. 21-701",
                           "U.S. DEPARTMENT OF", "TRANSPORTATION, ET AL.", "SECTION \u201cR\u201d (2)"]
        self.assertEqual(ls.named("Terrebonne Parish Consolidated Government v. United States Department ", cap),
                         ("Terrebonne Parish Consolidated Government v. U.S. Department of Transportation", True))
        self.assertEqual(ls._us_words(["united", "states", "department"]), ["u", "s", "department"])
        self.assertEqual(ls._us_words(["states", "united"]), ["states", "united"])

    def test_the_titles_party_inside_the_captions(self):
        # the caption names the official first; the magistrate judge's name, written without the middle initial,
        # is no part of the party ("MAGISTRATE JUDGE MICHAEL" / "NORTH")
        cap = self.HEAD + ["GULF STATES REGIONAL CENTER, LLC CIVIL ACTION NO: 23-CV-1354", "VERSUS      JUDGE DARREL JAMES PAPILLION",
                           "UR JADDOU, DIRECTOR OF MAGISTRATE JUDGE MICHAEL", "UNITED STATES CITIZENSHIP   NORTH",
                           "AND IMMIGRATION SERVICES"]
        self.assertEqual(ls.caption_parties(cap)[1], "UR JADDOU, DIRECTOR OF UNITED STATES CITIZENSHIP AND IMMIGRATION SERVICES")
        self.assertEqual(ls.named("Gulf States Regional Center, LLC v. United States Citizenship and Immi", cap),
                         ("Gulf States Regional Center, LLC v. United States Citizenship and Immigration Services", True))
        self.assertEqual(ls.inner_party("United States Citizenship and Immi",
                                        "UR JADDOU, DIRECTOR OF UNITED STATES CITIZENSHIP AND IMMIGRATION SERVICES, ET AL."),
                         "UNITED STATES CITIZENSHIP AND IMMIGRATION SERVICES")
        self.assertEqual(ls.inner_party("Bureau of Alcohol", "UNITED STATES OF AMERICA"), "")
        self.assertEqual(ls.inner_party("United States", "THE UNITED STATES OF AMERICA"), "")       # two words: no

    def test_a_title_cut_inside_a_word_takes_the_captions_defendant(self):
        cap = self.HEAD + ["LAVELL HAMMOND, ET AL. CIVIL ACTION", "VERSUS NO. 23-986", "UNITED STATES OF AMERICA SECTION \u201cO\u201d"]
        self.assertEqual(ls.named("Hammond et al v. U.S. Bureau of Alcohol, Tobacco, Firearms And Explosi", cap)[0],
                         "Hammond et al v. United States of America")
        # a title that ends on a whole word stays, whatever the caption's defendant
        cap = self.HEAD + ["NIA GATES, ET AL. CIVIL ACTION NO: 22-CV-1727", "VERSUS JUDGE DARREL JAMES PAPILLION",
                           "AUTOLIV ASP, INC., ET AL. MAGISTRATE JUDGE KAREN", "WELLS ROBY"]
        title = "Gates et al v. Volkswagen Group of America, Chattanooga Operations LLC"
        self.assertEqual(ls.named(title, cap), (title, False))

    def test_a_judges_name_in_the_party_is_no_party(self):
        self.assertTrue(ls.judge_in("ALLIED TRUST INSURANCE COMPANY EVA J. DOSSIER"))
        self.assertTrue(ls.judge_in("AMERICAN BANKERS INSURANCE COMPANY OF FLORIDA MEERVELD"))
        self.assertFalse(ls.judge_in("UNITED STATES OF AMERICA"))
        cap = self.HEAD + ["JAMES LUMAR CIVIL ACTION", "VERSUS NO. 25-1264", "ALLIED TRUST INSURANCE COMPANY EVA J. DOSSIER"]
        title = "Lumar v. Certain Underwriters at Lloyds London Subscribing to Policy No"
        self.assertEqual(ls.named(title + "s", cap)[0], title + "s")


if __name__ == "__main__":
    unittest.main()
