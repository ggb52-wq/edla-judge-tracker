"""Version choice, sentence filters, and holders in scripts/legal_standard.py: synthetic sections, no data files."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import legal_standard as ls  # noqa: E402


def unit(text, page=1, para=0, keys=()):
    segs = [text]
    t = ls.prop_text(segs)
    return {"text": text, "page": page, "para": para, "segs": segs, "keys": list(keys), "rec": False, "amb": False,
            "specific": False, "sh": ls.shingles(t), "words": len(ls.WORD_RE.findall(t.lower())), "block": False}


def block(rid, date, texts, paras=None):
    paras = paras or [0] * len(texts)
    return {"rid": rid, "date": date, "topic": "r56", "units": [unit(t, para=p) for t, p in zip(texts, paras)]}


OLD_702 = ("Rule 702 provides that a witness who is qualified as an expert by knowledge, skill, experience, training, or "
           "education may testify in the form of an opinion or otherwise if: (a) the expert's specialized knowledge will "
           "help the trier of fact; (b) the testimony is based on sufficient facts or data; (c) the testimony is the "
           "product of reliable principles and methods; and (d) the expert has reliably applied the principles and "
           "methods to the facts of the case.")
NEW_702 = ("Rule 702 provides that a witness who is qualified as an expert by knowledge, skill, experience, training, or "
           "education may testify in the form of an opinion or otherwise if the proponent demonstrates to the court that "
           "it is more likely than not that: (a) the expert's specialized knowledge will help the trier of fact; (b) the "
           "testimony is based on sufficient facts or data; (c) the testimony is the product of reliable principles and "
           "methods; and (d) the expert's opinion reflects a reliable application of the principles and methods to the "
           "facts of the case.")


class Rule702(unittest.TestCase):
    def test_old_text_gives_way_where_the_judge_quotes_the_amended_rule(self):
        blocks = [block("2:24-cv-00001|10", "2025-03-01", [NEW_702]), block("2:22-cv-00002|20", "2022-05-01", [OLD_702])]
        ls.mark_superseded(blocks)
        new, old = blocks[0]["units"][0], blocks[1]["units"][0]
        self.assertFalse(new["superseded"] or new["stale"])
        self.assertTrue(old["superseded"])
        self.assertFalse(ls.usable(old))

    def test_old_text_stays_marked_where_the_judge_never_quotes_the_amended_rule(self):
        blocks = [block("2:24-cv-00001|10", "2025-03-01", [OLD_702]), block("2:22-cv-00002|20", "2022-05-01", [OLD_702])]
        ls.mark_superseded(blocks)
        u = blocks[0]["units"][0]
        self.assertTrue(u["stale"])
        self.assertFalse(u["superseded"])

    def test_amended_text_before_the_amendment_does_not_count(self):
        blocks = [block("2:23-cv-00001|10", "2023-06-01", [NEW_702]), block("2:22-cv-00002|20", "2022-05-01", [OLD_702])]
        ls.mark_superseded(blocks)
        self.assertTrue(blocks[1]["units"][0]["stale"])

    def test_paraphrases_of_old_subsection_d(self):
        for t in ["(4) the principles and methods employed by the expert have been reliably applied to the facts of the case",
                  "(d) the expert has reliably applied those principles and methods.",
                  "(3) the witness has applied the principles and methods reliably to the facts of the case."]:
            self.assertTrue(ls.OLD_702_RE.search(t), t)
        for t in ["(3) the expert must reliably apply the principles and methods to the facts of the case",
                  "whether that reasoning or methodology \u201ccan be reliably applied to the facts of the case.\u201d"]:
            self.assertFalse(ls.OLD_702_RE.search(t), t)
        self.assertTrue(ls.NEW_702_RE.search("must \u201creflect[] a reliable application of the principles and methods"))


class Filters(unittest.TestCase):
    def test_back_reference(self):
        for t in ["As noted above, the court must", "As previously stated, the movant", "As noted, a court",
                  "as discussed in Part II, the rule", "as noted in the Court's prior order"]:
            self.assertTrue(ls.BACKREF_RE.search(t), t)
        for t in ["As noted in Daubert, the court acts as a gatekeeper.",
                  "Lester v. Wells Fargo Bank, N.A., 805 F. App'x 288 (5th Cir. 2020), superseded on other grounds as noted in Lester",
                  "As explained by the Fifth Circuit, the inquiry is flexible."]:
            self.assertFalse(ls.BACKREF_RE.search(t), t)

    def test_first_person_as_subject(self):
        for t in ["We review the denial de novo.", "Our precedent holds that", "Under that standard, we must ask"]:
            self.assertTrue(ls.FIRST_PERSON_RE.search(t), t)
        for t in ["A court has an obligation to satisfy ourselves that jurisdiction exists.", "Weber v. X held that"]:
            self.assertFalse(ls.FIRST_PERSON_RE.search(t), t)

    def test_expletive_it_is_not_an_anaphor(self):
        for t in ["It is well settled that", "It is long \u201caxiomatic", "It is the movant\u2019s burden to", "It is not enough"]:
            self.assertFalse(ls.ANAPHOR_RE.match(t), t)
        for t in ["It provides that:", "It requires", "This standard applies"]:
            self.assertTrue(ls.ANAPHOR_RE.match(t), t)

    def test_case_name_run_into_the_next_sentence_is_a_slip(self):
        u = unit("Danziger & De Llano, L.L.P. v. Margan Verkamp, L.L.C., as controverted by opposing affidavits, must be "
                 "taken as true, and all conflicts in the facts must be resolved in favor of plaintiffs.")
        self.assertTrue(ls.flawed(u))
        for t in ["In Austin v. Kroger Texas, L.P., the Fifth Circuit clarified the relationship, explaining that X.",
                  "Smith v. Jones, the Fifth Circuit held, controls."]:
            self.assertFalse(ls.flawed(unit(t)), t)


A = "The burden then shifts to the nonmoving party, who must set out specific facts showing a genuine dispute of material fact exists."
B = "The burden then shifts to the nonmoving party, who must set out specific facts showing a genuine issue of fact exists."
S1 = "Summary judgment is appropriate when the movant shows that there is no genuine dispute as to any material fact."
S2 = "A fact is material if it might affect the outcome of the suit under the governing law in the case at hand."
S3 = "The court views the evidence in the light most favorable to the nonmoving party and draws reasonable inferences."


class Versions(unittest.TestCase):
    def test_two_newest_rulings_outvote_older_ones(self):
        blocks = [block("2:26-cv-00001|1", "2026-03-01", [S1, A]), block("2:26-cv-00002|1", "2026-02-01", [S1, A]),
                  block("2:25-cv-00003|1", "2025-06-01", [S1, B]), block("2:25-cv-00004|1", "2025-05-01", [S1, B]),
                  block("2:25-cv-00005|1", "2025-04-01", [S1, B])]
        st = ls.Standard("r56", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertEqual(blocks[2]["units"][1]["g"], g)
        self.assertEqual(st.unit(st.version[g])["text"], A)

    def test_one_newest_ruling_does_not_outvote_three(self):
        blocks = [block("2:26-cv-00001|1", "2026-03-01", [S1, A]), block("2:25-cv-00003|1", "2025-06-01", [S1, B]),
                  block("2:25-cv-00004|1", "2025-05-01", [S1, B]), block("2:25-cv-00005|1", "2025-04-01", [S1, B])]
        st = ls.Standard("r56", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertEqual(st.unit(st.version[g])["text"], B)

    def test_a_version_in_one_docket_counts_its_second_ruling(self):
        blocks = [block("2:25-cv-04587|%d" % d, "2026-01-%02d" % d, [S1, S2, S3]) for d in (8, 5, 3)]
        blocks += [block("2:22-cv-00009|1", "2022-06-01", [A]), block("2:22-cv-00010|1", "2022-05-01", [A])]
        st = ls.Standard("r56", blocks)
        self.assertEqual(len(st.cur_rids), 2)
        self.assertEqual({st.case[r] for r in st.cur_rids}, {"2:25-cv-04587"})
        paras, *_ = ls.assemble(st)
        drafted = {st.unit(st.version[g])["text"] for p in paras for g in p}
        self.assertEqual(drafted, {S1, S2, S3})

    def test_without_a_version_one_ruling_a_docket(self):
        blocks = [block("2:25-cv-04587|8", "2026-01-08", [S1]), block("2:25-cv-04587|5", "2026-01-05", [S2]),
                  block("2:22-cv-00009|1", "2022-06-01", [S3])]
        st = ls.Standard("r56", blocks)
        self.assertIsNone(st.template)
        self.assertEqual(len({st.case[r] for r in st.cur_rids}), len(st.cur_rids))


class Ordinals(unittest.TestCase):
    def test_first_stays_when_second_follows(self):
        first = "First, the court must determine whether the expert is qualified to testify on the subject at issue."
        mid = "A district court should refuse to allow an expert witness to testify if the witness is not qualified."
        second = "Second, the court must determine whether the testimony will assist the trier of fact to understand the evidence."
        blocks = [block("2:26-cv-00001|1", "2026-03-01", [S1, first, mid, second]),
                  block("2:26-cv-00002|1", "2026-02-01", [S2, first, second])]
        st = ls.Standard("daubert", blocks)
        gf, gs = blocks[0]["units"][1]["g"], blocks[0]["units"][3]["g"]
        order = [blocks[0]["units"][0]["g"], gf, gs]
        self.assertEqual(ls.strips(st, order), [False, False, False])

    def test_second_goes_without_first(self):
        first = "First, the court must determine whether the expert is qualified to testify on the subject at issue."
        mid = "A district court should refuse to allow an expert witness to testify if the witness is not qualified."
        second = "Second, the court must determine whether the testimony will assist the trier of fact to understand the evidence."
        blocks = [block("2:26-cv-00001|1", "2026-03-01", [first, mid, second])]
        st = ls.Standard("daubert", blocks)
        order = [blocks[0]["units"][1]["g"], blocks[0]["units"][2]["g"]]
        self.assertEqual(ls.strips(st, order), [True, True])


class Breaks(unittest.TestCase):
    def test_three_newest_rulings_decide_a_break(self):
        newer = [block("2:26-cv-0000%d|1" % i, "2026-0%d-01" % (9 - i), [S1, S2], paras=[0, 1]) for i in (1, 2, 3)]
        older = [block("2:24-cv-0000%d|1" % i, "2024-0%d-01" % (9 - i), [S1, S2], paras=[0, 0]) for i in (1, 2, 3, 4, 5)]
        st = ls.Standard("r56", newer + older)
        order = [newer[0]["units"][0]["g"], newer[0]["units"][1]["g"]]
        self.assertEqual(st.breaks(order), [False, True])


class TextHolders(unittest.TestCase):
    def setUp(self):
        self._pages = ls.ruling_pages
        ls._RUNS.clear()

    def tearDown(self):
        ls.ruling_pages = self._pages
        ls._RUNS.clear()

    def test_page_after_a_stamp_and_sentence_bounds(self):
        pages = {"2:26-cv-00001|1": [(1, "background facts.\n"),
                                     (2, "the motion is ripe. summary judgment is appropriate when the movant shows that\n"),
                                     (3, "there is no genuine dispute as to any material fact. celotex corp. v. catrett, 477 u.s. 317.")]}
        ls.ruling_pages = lambda rid: pages.get(rid, [])
        run = ls.hold_run(unit(S1))
        self.assertEqual(ls.text_holds("2:26-cv-00001|1", run), 2)
        self.assertEqual(ls.text_holds("2:26-cv-00001|1", run, ["477us"]), 2)
        self.assertIsNone(ls.text_holds("2:26-cv-00001|1", run, ["550us"]))

    def test_part_of_a_longer_sentence_does_not_hold(self):
        pages = {"r|1": [(1, "the rule is settled: courts agree that summary judgment is appropriate when the movant shows "
                              "that there is no genuine dispute as to any material fact, and only then.")]}
        ls.ruling_pages = lambda rid: pages.get(rid, [])
        self.assertIsNone(ls.text_holds("r|1", ls.hold_run(unit(S1))))

    def test_holders_credit_a_newer_ruling_whose_text_states_the_sentence(self):
        blocks = [block("2:26-cv-00001|1", "2026-03-01", [S2]), block("2:25-cv-00002|1", "2025-03-01", [S1, S2]),
                  block("2:25-cv-00003|1", "2025-02-01", [S1, S2])]
        pages = {"2:26-cv-00001|1": [(1, "facts.\n"), (2, "however, summary judgment is appropriate when the movant shows that "
                                                          "there is no genuine dispute as to any material fact. id.")]}
        ls.ruling_pages = lambda rid: pages.get(rid, [])
        st = ls.Standard("r56", blocks)
        g = blocks[1]["units"][0]["g"]
        self.assertEqual(st.holders(g)[0], ("2:26-cv-00001|1", 2))


if __name__ == "__main__":
    unittest.main()
