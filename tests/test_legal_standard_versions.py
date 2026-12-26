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

    def test_first_person_anywhere(self):
        for t in ["We review the denial de novo.", "Our precedent holds that", "Under that standard, we must ask",
                  "A court has an obligation to satisfy ourselves that jurisdiction exists."]:
            self.assertTrue(ls.FIRST_PERSON_RE.search(t), t)
        for t in ["Weber v. X held that", "the U.S. Supreme Court", "Owens v. Ourso"]:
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


X = "The court does not weigh the evidence or make credibility determinations at this stage of the case."
W1 = "The court weighs the hardships each party would bear and the public interest before it grants relief."
W2 = "Before it grants relief, the court weighs the hardships each side would bear against the public interest."


def drafted(st):
    paras, *_ = ls.assemble(st)
    return [st.unit(st.version[g])["text"] for p in paras for g in p]


class Admission(unittest.TestCase):
    def test_a_sentence_the_three_newest_rulings_state_joins_the_draft(self):
        days = ["2026-08-%02d" % d for d in (20, 18, 16, 14, 12, 10, 8, 6)]
        blocks = [block("2:26-cv-%05d|1" % (i + 1), d, [S1, S2, X] if i < 3 else [S1, S2, S3]) for i, d in enumerate(days)]
        st = ls.Standard("r56", blocks)
        self.assertEqual(st.M, 8)
        self.assertIn(X, drafted(st))
        hold = ls.NEWEST_HOLD
        try:
            ls.NEWEST_HOLD = 100
            self.assertNotIn(X, drafted(ls.Standard("r56", [block(b["rid"], b["date"], [u["text"] for u in b["units"]])
                                                            for b in blocks])))
        finally:
            ls.NEWEST_HOLD = hold

    def test_two_wordings_in_one_place_join_when_each_falls_short(self):
        days = ["2026-08-%02d" % d for d in (20, 18, 16, 14, 12, 10, 8, 6)]
        middle = [W1, W2, None, W1, W2, None, None, None]
        blocks = [block("2:26-cv-%05d|1" % (i + 1), d, [S1] + ([w] if w else []) + [S2]) for i, (d, w) in enumerate(zip(days, middle))]
        st = ls.Standard("r56", blocks)
        out = drafted(st)
        self.assertIn(W1, out)                     # the newest ruling's wording prints
        self.assertNotIn(W2, out)
        self.assertLess(out.index(S1), out.index(W1))
        self.assertLess(out.index(W1), out.index(S2))

    def test_one_wording_short_of_the_pool_stays_out(self):
        days = ["2026-08-%02d" % d for d in (20, 18, 16, 14, 12, 10, 8, 6)]
        middle = [W1, None, None, W1, None, None, None, None]
        blocks = [block("2:26-cv-%05d|1" % (i + 1), d, [S1] + ([w] if w else []) + [S2]) for i, (d, w) in enumerate(zip(days, middle))]
        self.assertNotIn(W1, drafted(ls.Standard("r56", blocks)))

    def test_decrees_are_not_statements_of_the_law(self):
        for t in ("IT IS HEREBY ORDERED that Defendant's Motion is MOOT IN PART and DENIED IN PART.",
                  "IT I S HEREBY ORDERED that the motion is GRANTED.", "The motion is DENIED in all other respects."):
            self.assertFalse(ls.usable(unit(t)), t)
        self.assertTrue(ls.usable(unit(S1)))

    def test_a_wording_naming_one_cases_parties_is_docket_bound(self):
        named = ("Both requirements turn on the same question: whether the nondiverse defendants, Carey and Bazinet, "
                 "are improperly joined.")
        blocks = [block("2:26-cv-00001|1", "2026-08-20", [S1, named]), block("2:26-cv-00002|1", "2026-08-10", [S1, S2]),
                  block("2:26-cv-00003|1", "2026-08-01", [S1, S2])]
        st = ls.Standard("r56", blocks)
        self.assertTrue(ls.docket_bound(st, blocks[0]["units"][1]["g"]))
        self.assertFalse(ls.docket_bound(st, blocks[0]["units"][0]["g"]))


class CaseWords(unittest.TestCase):
    P = ("Courts may take judicial notice of federal regulatory materials in the public record, without converting a "
         "Rule 12(b)(6) motion to a motion for summary judgment.")
    Q = ("Courts may also consider documents that are a matter of public record without converting a Rule 12(b)(6) "
         "motion to a motion for summary judgment.")

    def setUp(self):
        self._pages, self._words = ls.ruling_pages, dict(ls.COURT_WORDS)
        texts = {"2:26-cv-00830|33": "the device's regulatory history. " + self.P.lower() + " the regulatory record shows",
                 "2:26-cv-00700|20": self.Q.lower() + " the plaintiff's regulatory claim fails."}
        ls.ruling_pages = lambda rid: [(1, texts.get(rid, ""))]
        ls.COURT_WORDS.clear()
        ls.COURT_WORDS.update({"regulatory": 4, "materials": 182, "federal": 2000, "consider": 900, "documents": 700,
                               "matter": 1900, "take": 800, "judicial": 600, "notice": 500, "also": 2000})

    def tearDown(self):
        ls.ruling_pages = self._pages
        ls.COURT_WORDS.clear()
        ls.COURT_WORDS.update(self._words)

    def test_a_wording_with_words_of_its_case_gives_way(self):
        blocks = [block("2:26-cv-00830|33", "2026-08-18", [S1, self.P]), block("2:26-cv-00700|20", "2026-08-06", [S1, self.Q])]
        st = ls.Standard("r12b6", blocks)
        p, q = blocks[0]["units"][1]["g"], blocks[1]["units"][1]["g"]
        self.assertNotEqual(p, q)
        self.assertTrue(ls.case_bound(st, p, [q]))       # "regulatory": 4 dockets court-wide, twice in the analysis
        self.assertFalse(ls.case_bound(st, q, [p]))

    def test_a_word_used_once_outside_the_section_is_not_the_case(self):
        blocks = [block("2:26-cv-00700|20", "2026-08-06", [S1, self.Q]), block("2:26-cv-00830|33", "2026-08-18", [S1, self.P])]
        st = ls.Standard("r12b6", blocks)
        p, q = blocks[1]["units"][1]["g"], blocks[0]["units"][1]["g"]
        uses = ls.CASE_WORD_USES
        try:
            ls.CASE_WORD_USES = 3
            self.assertFalse(ls.case_bound(st, p, [q]))
        finally:
            ls.CASE_WORD_USES = uses


HUSS = ("To satisfy the reliability prong of the Daubert/Rule 702 analysis, a \u201cparty seeking to introduce expert "
        "testimony must show (1) the testimony is based upon sufficient facts or data, (2) the testimony is the product of "
        "reliable principles and methods, and (3) the witness has applied the principles and methods reliably to the "
        "facts of the case.\u201d")


class Families(unittest.TestCase):
    def fam(self, n, title="BP Exploration & Production, Inc. et al"):
        days = ["2023-0%d-1%d" % (m, m) for m in range(1, n + 1)]
        out = [block("2:17-cv-%05d|1" % (i + 1), d, [S1, S2, S3]) for i, d in enumerate(reversed(days))]
        for i, b in enumerate(out):
            b["title"] = "Plaintiff%d v. %s" % (i, title)
        return out

    def test_copies_across_a_family_of_related_cases_count_once(self):
        lead = block("2:26-cv-00001|1", "2026-01-22", [S1, S2, A])
        lead["title"] = "CMP, L.L.C. v. Board of Commissioners"
        blocks = [lead] + self.fam(4)
        st = ls.Standard("r56", blocks)
        self.assertEqual(len(st.reps), 2)
        self.assertEqual(st.copy[blocks[4]["rid"]], blocks[1]["rid"])   # the family's newest stands for it

    def test_two_cases_against_one_party_are_not_a_family(self):
        blocks = self.fam(2)
        st = ls.Standard("r56", blocks)
        self.assertEqual(len(st.reps), 2)

    def test_family_root(self):
        self.assertEqual(ls.family_root("Howard v. BP Exploration & Production, Inc. et al"), "bp exploration production")
        self.assertIsNone(ls.family_root("In re: Oil Spill by the Oil Rig Deepwater Horizon"))


class OldRuleText(unittest.TestCase):
    def test_a_courts_statement_of_the_reliability_prong_is_not_the_rules_text(self):
        self.assertFalse(ls.quotes_old_702(HUSS))
        self.assertTrue(ls.quotes_old_702(OLD_702))
        self.assertTrue(ls.quotes_old_702(
            "The admissibility of expert testimony is governed by Rule 702 of the Federal Rules of Evidence, which provides "
            "that: \u201cIf scientific, technical, or other specialized knowledge will assist the trier of fact, a witness "
            "qualified as an expert ... may testify thereto in the form of an opinion or otherwise.\u201d"))

    def test_the_huss_sentence_stays_where_the_judge_quotes_the_amended_rule(self):
        blocks = [block("2:26-cv-00001|1", "2026-01-22", [NEW_702, HUSS]), block("2:23-cv-00002|1", "2023-05-31", [OLD_702, HUSS])]
        ls.mark_superseded(blocks)
        self.assertFalse(blocks[0]["units"][1]["superseded"])
        self.assertFalse(blocks[1]["units"][1]["superseded"])
        self.assertTrue(blocks[1]["units"][0]["superseded"])


class FakeWriter:
    def segs(self, segs, unit=True):
        return list(segs)

    def r(self, rid):
        return rid


class CurrentRule(unittest.TestCase):
    PARA = ("Federal Rule of Evidence 702 provides that a witness who is qualified as an expert may testify if: (1) the "
            "expert's specialized knowledge will help the trier of fact; (2) the testimony is based on sufficient facts or "
            "data; (3) the testimony is the product of reliable principles and methods; and (4) the principles and methods "
            "employed by the expert have been reliably applied to the facts of the case.")

    def drafted_unit(self, text):
        blocks = [block("2:23-cv-%05d|1" % i, "2023-0%d-01" % i, [text, S1]) for i in (3, 2, 1)]
        st = ls.Standard("daubert", blocks)
        g = blocks[0]["units"][0]["g"]
        return ls.unit_json(FakeWriter(), st, g, own=True)

    def test_the_judges_quotation_of_the_old_text_prints_the_current_rule(self):
        d = self.drafted_unit(OLD_702)
        self.assertEqual(d.get("stale"), "702")
        self.assertEqual(d.get("cur"), 1)
        self.assertEqual(d.get("block"), 1)
        self.assertNotIn("own", d)
        text = "".join(x for x in d["s"] if isinstance(x, str))
        self.assertIn("if the proponent demonstrates to the court that it is more likely than not that", text)
        self.assertIn("reflects a reliable application of the principles and methods", text)
        self.assertIn({"lit": "Fed. R. Evid. 702", "sig": ""}, d["s"])

    def test_a_paraphrase_of_the_old_rule_stays_the_judges_and_marked(self):
        d = self.drafted_unit(self.PARA)
        self.assertEqual(d.get("stale"), "702")
        self.assertNotIn("cur", d)
        self.assertIn("employed by the expert have been reliably applied", "".join(x for x in d["s"] if isinstance(x, str)))


class SentenceRules(unittest.TestCase):
    def test_first_person_anywhere_outside_a_quotation(self):
        self.assertFalse(ls.usable(unit("Federal courts have a constitutional obligation to satisfy ourselves that "
                                        "jurisdiction is proper before engaging in the merits.")))
        self.assertFalse(ls.usable(unit("Under that standard, we review the ruling for abuse of discretion.")))
        self.assertTrue(ls.usable(unit("The Fifth Circuit has explained that \u201cwe review the ruling for abuse of "
                                       "discretion.\u201d")))
        u = unit("We have held that a district court must state its reasons for the ruling on the record.")
        u["block"] = True
        self.assertTrue(ls.usable(u))                # a block quotation is the Fifth Circuit's words
        self.assertTrue(ls.usable(unit("The burden is on the party seeking removal under 28 U.S.C. \u00a7 1441.")))

    def test_an_opening_the_rule_refers_back(self):
        self.assertTrue(ls.dangles("The rule allows a defendant to seek dismissal of a complaint."))
        self.assertTrue(ls.ANAPHOR_RE.match("The rule allows a defendant to seek dismissal of a complaint."))
        self.assertFalse(ls.dangles("The rule of lenity applies only to criminal statutes."))

    def test_a_sentence_leaning_on_a_dropped_lead_stays_out_of_a_one_ruling_draft(self):
        b = block("2:25-cv-00001|1", "2025-03-14", [
            "Fed. R. Civ. P. 54(b) governs reconsideration of interlocutory orders and permits revision before judgment.",
            "In this case, the plaintiff filed the motion after the deadline the Court set in its order.",
            "The rule allows a defendant to seek dismissal of a complaint for failure to state a claim.",
            "A complaint must contain sufficient factual matter, accepted as true, to state a plausible claim."])
        st = ls.Standard("recon", [b, block("2:22-cv-00002|1", "2022-01-01", [S1, S2])])
        texts = [st.unit(st.version[g])["text"] for g in ls.fallback(st)]
        self.assertNotIn("The rule allows a defendant to seek dismissal of a complaint for failure to state a claim.", texts)
        self.assertIn("A complaint must contain sufficient factual matter, accepted as true, to state a plausible claim.", texts)

    def test_a_continuation_of_a_pro_se_lead_goes_with_its_subject(self):
        lead = "Because D'Aquin proceeds pro se, his filings are construed liberally, with less stringent standards."
        cont = "However, liberal construction cannot be used to expand jurisdiction which the court does not possess."
        blocks = [block("2:26-cv-00188|33", "2026-10-27", [S1, lead, cont], paras=[0, 1, 1]),
                  block("2:26-cv-00189|20", "2026-09-27", [S1, lead, cont], paras=[0, 1, 1])]
        st = ls.Standard("r12b1", blocks)
        g = blocks[0]["units"][2]["g"]
        self.assertTrue(ls.orphaned(st, g, [blocks[0]["units"][0]["g"]]))
        self.assertFalse(ls.orphaned(st, g, [blocks[0]["units"][0]["g"], blocks[0]["units"][1]["g"]]))


class SameRule(unittest.TestCase):
    def test_two_wordings_of_one_rule_never_stated_together_print_once(self):
        long = ("Rule 60(c) explains that a motion for relief based on these grounds must be made within a reasonable "
                "time and for reasons (1), (2), and (3) no more than a year after the entry of the judgment.")
        short = "A motion under Rule 60(b) must be made within a reasonable time."
        lead = "Rule 60(b) provides that a court may relieve a party from a final judgment for enumerated reasons."
        blocks = [block("2:26-cv-00001|1", "2026-08-01", [lead, long]), block("2:26-cv-00002|1", "2026-07-01", [lead, long]),
                  block("2:26-cv-00003|1", "2026-06-01", [lead, short]), block("2:26-cv-00004|1", "2026-05-01", [lead, short])]
        st = ls.Standard("r60b", blocks)
        a, b = blocks[0]["units"][1]["g"], blocks[2]["units"][1]["g"]
        if st.props[a] and st.props[a] == st.props[b]:
            self.assertTrue(ls.same_rule(st, a, b))
        self.assertFalse(ls.same_rule(st, a, blocks[0]["units"][0]["g"]))

    def test_the_optional_duplicate_threshold_is_not_shadowed(self):
        self.assertEqual(ls.DUP_WORDS, 0.6)


if __name__ == "__main__":
    unittest.main()


Z = "The Fifth Circuit has held that the notice and the opportunity to correct before a sanctions motion is filed are mandatory."


class CutSection(unittest.TestCase):
    """A small pool: a sentence of the newest ruling's section that the other ruling states just past its own section."""

    def setUp(self):
        self._pages = ls.ruling_pages
        ls._RUNS.clear()

    def tearDown(self):
        ls.ruling_pages = self._pages
        ls._RUNS.clear()

    def standard(self, keys=("64 F.3d 213",)):
        new = block("2:25-cv-00001|1", "2025-08-21", [S1, S2, Z])
        old = block("2:24-cv-00002|1", "2024-02-27", [S1, S2])
        new["units"][2]["keys"] = list(keys)
        for u in old["units"]:
            u["page"] = 2
        return ls.Standard("r56", [new, old])

    def holds_on(self, page):
        text = ("here, the motion was filed the day it was served. " + Z.lower() + " elliott v. tilton, 64 f.3d 213, 216.")
        pages = {"2:24-cv-00002|1": [(1, "facts.\n"), (2, (S1 + " " + S2).lower() + "\n")] +
                 [(p, "the court turns to the motion.\n") for p in range(3, page)] + [(page, text)]}
        ls.ruling_pages = lambda rid: pages.get(rid, [])
        ls._RUNS.clear()

    def test_the_sentence_just_past_a_cut_section_counts(self):
        self.holds_on(3)
        st = self.standard()
        self.assertEqual(st.M, 2)
        self.assertIn(Z, drafted(st))

    def test_the_same_words_farther_on_are_reasoning(self):
        self.holds_on(9)
        self.assertNotIn(Z, drafted(self.standard()))

    def test_a_sentence_without_authority_does_not_count(self):
        self.holds_on(3)
        self.assertNotIn(Z, drafted(self.standard(keys=())))
