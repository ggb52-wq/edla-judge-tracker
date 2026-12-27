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

    def test_a_tie_goes_to_the_newest_ruling(self):
        for paras, want in (([[0, 1], [0, 0]], True), ([[0, 0], [0, 1]], False)):
            blocks = [block("2:26-cv-00001|1", "2026-09-01", [S1, S2], paras=paras[0]),
                      block("2:25-cv-00002|1", "2025-09-01", [S1, S2], paras=paras[1])]
            st = ls.Standard("r56", blocks)
            order = [blocks[0]["units"][0]["g"], blocks[0]["units"][1]["g"]]
            self.assertEqual(st.breaks(order), [False, want])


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
SHORT = "District courts often give a plaintiff at least one chance to cure pleading defects before dismissing with prejudice."
LONG = ("Applying the rule, the court of appeals has observed that district courts often give a plaintiff at least one chance "
        "to cure pleading defects before dismissing with prejudice, unless it is plain that the defects are incurable or that "
        "the plaintiff is unwilling or unable to amend in a manner which avoids dismissal, because the liberal policy of the "
        "federal rules favors deciding each controversy on its merits rather than on technical mistakes made in drafting, "
        "and a careful judge weighs undue delay, bad faith, dilatory motive, repeated failures, and futility.")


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

    def contained_blocks(self):
        """SHORT stands after S1 and before S2 in two rulings, LONG (holding SHORT's words and many more) after S1 at a
        section's end in two others; the two share one neighbor and few words in all (Jaccard under SLOT_ONE)."""
        days = ["2026-08-%02d" % d for d in (20, 18, 16, 14, 12, 10, 8, 6)]
        rows = []
        for i, d in enumerate(days):
            texts = [S1, SHORT, S2] if i in (0, 3) else [S2, S1, LONG] if i in (1, 4) else [S1, S2]
            rows.append(block("2:26-cv-%05d|1" % (i + 1), d, texts))
        return rows

    def test_a_shorter_wording_held_in_a_longer_one_joins_it_in_one_place(self):
        blocks = self.contained_blocks()
        st = ls.Standard("r56", blocks)
        g, h = blocks[0]["units"][1]["g"], blocks[1]["units"][2]["g"]
        self.assertLess(ls.jaccard(st.words[g], st.words[h]), ls.SLOT_ONE)
        self.assertTrue(ls.contained(st, g, h, ls.SLOT_CONTAIN, ls.SLOT_CONTAIN_MIN)[0])
        out = drafted(st)
        self.assertIn(SHORT, out)                  # the newest ruling's wording
        self.assertNotIn(LONG, out)
        self.assertLess(out.index(S1), out.index(SHORT))
        share = ls.SLOT_CONTAIN
        try:
            ls.SLOT_CONTAIN = 2
            self.assertNotIn(SHORT, drafted(ls.Standard("r56", self.contained_blocks())))
        finally:
            ls.SLOT_CONTAIN = share

    def test_containment_needs_like_checklist_readings(self):
        blocks = self.contained_blocks()
        st = ls.Standard("r56", blocks)
        st.props[blocks[1]["units"][2]["g"]] = {"mixed"}    # the longer states a rule, the shorter only leads in
        self.assertNotIn(SHORT, drafted(st))

    def test_wordings_sharing_a_proposition_join_by_containment_in_the_draft_only(self):
        blocks = self.contained_blocks()
        st = ls.Standard("r56", blocks)
        g, h = blocks[0]["units"][1]["g"], blocks[1]["units"][2]["g"]
        st.props[g] = st.props[h] = {"cure"}
        self.assertFalse(st.alternative(g, h))
        self.assertEqual(len(ls.alt_classes(st, [g, h])), 2)
        self.assertEqual(ls.alt_classes(st, [g, h], contain=True), [[g, h]])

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

    def test_what_the_court_will_do_in_the_case_and_the_cases_parties(self):
        # Judge Morgan's spoliation section (Disedare v. Brumfield) and Judge Guidry's Rule 12(c) section: the court's
        # plan for the case before it, a plural role capitalized after "the", and a party's argument.
        for t in ("The Court will defer a determination of whether Rule 37(e)(2) sanctions are appropriate and, if so, "
                  "what instructions will be given to the jury.",
                  "The Court will first consider whether the parties agreed to arbitrate the dispute before the Court.",
                  "Rule 37(e)(2) permits the Court to presume the lost ESI was unfavorable to the Defendants.",
                  "A court reviews the movants\u2019 argument that the claims are prescribed under the same standard."):
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ("If the movant makes this prima facie showing, the Court will then assess six factors to determine "
                  "the necessity of the default judgment.",
                  "The Court can dismiss a claim under Rule 12(c) when the Plaintiff can prove no set of facts in support "
                  "of his claim that would entitle him to relief.",
                  "The court will not accept as true conclusory allegations or unwarranted deductions of fact.",
                  "When proceeding under the first option, if the nonmoving party cannot muster sufficient evidence to "
                  "dispute the movant\u2019s contention that there are no disputed facts, a trial would be useless."):
            self.assertTrue(ls.usable(unit(t)), t)

    def test_the_courts_own_order_and_a_motion_named_by_its_mover(self):
        # Judge Vance's reconsideration section (Hart v. Sunbelt Supply), Judge Lemelle's motion to compel, and Judge
        # Milazzo's protective-order section: the court's order in the case and a motion of the case.
        for t in ("Because the Court\u2019s order denying plaintiff\u2019s application for injunctive relief adjudicated "
                  "fewer than all the claims in the action, it is an interlocutory order, and Rule 54(b) governs the motion "
                  "for reconsideration.",
                  "The United States\u2019 Motion includes a certification as required by Rule 37(a)(1).",
                  "As such, the Court will analyze D.M.\u2019s Motion in accordance with her requested relief."):
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ("A party\u2019s motion to compel must include a certification that the movant has in good faith conferred "
                  "with the party failing to make disclosure.",
                  "The court\u2019s order granting a new trial must state the reasons for the ruling.",
                  "Under Rule 54(b), the trial court is free to reconsider and reverse its decision for any reason it "
                  "deems sufficient."):
            self.assertTrue(ls.usable(unit(t)), t)

    def test_a_rule_named_in_its_own_sentence_does_not_lean_back(self):
        self.assertFalse(ls.dangles("The rule against claim splitting prohibits a party from prosecuting multiple suits."))
        self.assertFalse(ls.dangles("The Rule 56(d) movant must set forth a plausible basis for believing that facts exist."))
        self.assertTrue(ls.dangles("The Rule states: any order may be revised before the entry of judgment."))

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


# Fix of round 4 (version choice): two versions of a section, each of three shared sentences.
X1 = "Removal statutes are construed against removal and doubts are resolved toward remand to state court."
X2 = "A federal district court must remand whenever it appears that subject matter jurisdiction is lacking."
X3 = "Jurisdiction is measured by the pleadings on file when the notice of removal was filed in that court."
Y1 = "Federal courts possess only the power that Congress has conferred by statute and the Constitution."
Y2 = "Any civil action within the original jurisdiction of district courts may be taken to federal court."
Y3 = "The party invoking removal jurisdiction carries the burden of establishing that jurisdiction exists."
P1 = "A stay pending appeal is an exercise of judicial discretion and is not a matter of right in any case."
P2 = "The court considers whether the applicant has made a strong showing of likely success on the merits."
Q1 = "A district court retains jurisdiction to rule on a motion for a stay pending an interlocutory appeal."
Q2 = "The party who seeks a stay bears the burden of establishing each of the four familiar prerequisites."


def ver(rid, date, texts):
    b = block(rid, date, texts)
    b["topic"] = "remand"
    return b


class VersionChoice(unittest.TestCase):
    def test_the_newest_docket_alone_gives_way_to_four_after_it(self):
        X, Y = [X1, X2, X3], [Y1, Y2, Y3]
        blocks = [ver("2:26-cv-00001|1", "2026-10-01", X)]
        blocks += [ver(f"2:26-cv-0000{i}|1", f"2026-0{10 - i}-01", Y) for i in (2, 3, 4, 5)]
        blocks += [ver("2:24-cv-00009|1", "2024-01-01", X)]
        st = ls.Standard("remand", blocks)
        self.assertEqual({st.case[r] for r in st.template}, {"2:26-cv-00002", "2:26-cv-00003", "2:26-cv-00004", "2:26-cv-00005"})
        self.assertEqual(set(st.alt_template), {"2:26-cv-00001|1", "2:24-cv-00009|1"})
        paras, extras, *_ = ls.assemble(st)
        self.assertEqual({st.unit(st.version[g])["text"] for p in paras for g in p}, set(Y))
        alt = [e for e in extras if e["key"] == "alt"]
        self.assertEqual(len(alt), 1)
        self.assertEqual(alt[0]["label"], ls.ALT_LABEL)
        # X1 states the removal statute's strict construction, a rule repeats_draft() reads in the draft's Y3
        self.assertLessEqual({X2, X3}, {alt[0]["view"].unit(alt[0]["view"].version[g])["text"] for g in alt[0]["groups"]})
        self.assertEqual(alt[0]["n"], 2)

    def test_two_of_the_three_newest_dockets_keep_the_new_version(self):
        X, Y = [X1, X2, X3], [Y1, Y2, Y3]
        blocks = [ver("2:26-cv-00001|1", "2026-10-01", X), ver("2:26-cv-00002|1", "2026-09-01", Y),
                  ver("2:26-cv-00003|1", "2026-08-01", X)]
        blocks += [ver(f"2:25-cv-0000{i}|1", f"2025-0{10 - i}-01", Y) for i in (4, 5, 6, 7)]
        st = ls.Standard("remand", blocks)
        self.assertEqual({st.case[r] for r in st.template}, {"2:26-cv-00001", "2:26-cv-00003"})
        self.assertIsNotNone(st.alt_template)


class StaleVersion(unittest.TestCase):
    """Round 5: a version the judge no longer uses gives way to one ruling's section."""

    def blocks(self, old_year):
        X = [X1, X2, X3]
        blocks = [ver("2:26-cv-00001|1", "2026-08-06", [P1, P2]), ver("2:25-cv-00002|1", "2025-06-17", [Q1, Q2]),
                  ver("2:24-cv-00003|1", "2024-08-01", [Y1, Y2]), ver("2:23-cv-00004|1", "2023-08-07", [Y3, Q1])]
        blocks += [ver(f"2:22-cv-0000{i}|1", f"{old_year}-0{i}-03", X) for i in (8, 7, 6)]
        return blocks

    def test_a_version_older_than_the_four_newest_rulings_by_more_than_three_years(self):
        st = ls.Standard("remand", self.blocks(2022))
        self.assertIsNone(st.template)
        self.assertEqual({st.case[r] for r in st.stale}, {"2:22-cv-00008", "2:22-cv-00007", "2:22-cv-00006"})
        paras, extras, *_ = ls.assemble(st)
        texts = [st.unit(st.version[g])["text"] for p in paras for g in p]
        self.assertFalse(set(texts) & {X1, X2, X3})
        self.assertIsNotNone(st.fb_rank)        # one ruling's section, fallback()

    def test_within_three_years_the_version_stays(self):
        st = ls.Standard("remand", self.blocks(2024)[:1] + self.blocks(2024)[1:])
        self.assertIsNone(st.stale)
        self.assertEqual({st.case[r] for r in st.template}, {"2:22-cv-00008", "2:22-cv-00007", "2:22-cv-00006"})


class OneRuling(unittest.TestCase):
    def test_one_rulings_section_and_the_other_ruling_offered(self):
        blocks = [ver("2:26-cv-00001|1", "2026-10-01", [P1, P2]), ver("2:25-cv-00002|1", "2025-10-01", [Q1, Q2])]
        for b in blocks:
            b["topic"] = "stayappeal"
        st = ls.Standard("stayappeal", blocks)
        paras, extras, *_ = ls.assemble(st)
        self.assertEqual([st.unit(st.version[g])["text"] for p in paras for g in p], [P1, P2])
        alt = [e for e in extras if e["key"] == "alt"]
        self.assertEqual(len(alt), 1)
        self.assertEqual(alt[0]["label"], ls.ONE_ALT_LABEL)
        self.assertEqual([st.unit(st.version[g])["text"] for g in alt[0]["groups"]], [Q1, Q2])


HIS = ("A district court may dismiss a complaint if the plaintiff has not set forth factual allegations in support of "
       "his claim that would entitle him to relief.")
HER = ("A district court may dismiss a complaint if the plaintiff has not set forth factual allegations in support of "
       "her claim that would entitle her to relief.")
HER_ALTERED = ("“A motion to dismiss should be granted only if the plaintiff cannot prove any set of facts in support of "
               "[her] claim that would entitle plaintiff to relief.”")
HIS_SOURCE = ("“A motion to dismiss should be granted only if the plaintiff cannot prove any set of facts in support of "
              "his claim that would entitle plaintiff to relief.”")
COMMA = "Section 1442(a)(1), “is a pure jurisdictional statute in which the raising of a federal question controls.”"
NO_COMMA = "Section 1442(a)(1) “is a pure jurisdictional statute in which the raising of a federal question controls.”"
LONE = "The movant must still show that there is no genuine issue of material fact and that it is entitled to judgment."
MANY = ("Even in the context of unopposed motions for summary judgment, the movant must still show that there is no "
        "genuine issue of material fact and that it is entitled to judgment.")


class WordingClasses(unittest.TestCase):
    def test_pronoun_variants_are_one_wording_and_print_the_form_most_rulings_use(self):
        self.assertEqual(ls.wording_class(unit(HIS)), ls.wording_class(unit(HER)))
        self.assertNotEqual(ls.letters_of(unit(HIS)), ls.letters_of(unit(HER)))
        # the two newest rulings write "her ... her"; three older ones "his ... him"
        blocks = [block("2:26-cv-00001|1", "2026-11-25", [S1, HER]), block("2:26-cv-00002|1", "2026-10-01", [S1, HER]),
                  block("2:25-cv-00003|1", "2025-06-01", [S1, HIS]), block("2:25-cv-00004|1", "2025-05-01", [S1, HIS]),
                  block("2:25-cv-00005|1", "2025-04-01", [S1, HIS])]
        st = ls.Standard("r12b6", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertEqual(blocks[2]["units"][1]["g"], g)
        self.assertEqual(st.unit(st.version[g])["text"], HIS)

    def test_a_bracketed_pronoun_gives_way_to_the_quoted_sources_words(self):
        blocks = [block("2:26-cv-00001|1", "2026-11-25", [S1, HER_ALTERED]),
                  block("2:26-cv-00002|1", "2026-10-01", [S1, HER_ALTERED]),
                  block("2:25-cv-00003|1", "2025-06-01", [S1, HIS_SOURCE])]
        st = ls.Standard("r12b1", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertEqual(st.unit(st.version[g])["text"], HIS_SOURCE)

    def test_punctuation_variants_count_together(self):
        self.assertEqual(ls.wording_class(unit(COMMA)), ls.wording_class(unit(NO_COMMA)))
        self.assertEqual(ls.letters_of(unit("[T]he court")), ls.letters_of(unit("The court")))

    def test_one_current_ruling_alone_does_not_decide_the_wording(self):
        old = [block("2:2%d-cv-%05d|1" % (2 + i % 3, i + 3), "202%d-0%d-01" % (2 + i % 3, 1 + i % 8), [S1, MANY])
               for i in range(6)]
        blocks = [block("2:26-cv-00001|1", "2026-01-14", [S1, LONE])] + sorted(old, key=lambda b: b["date"], reverse=True)
        st = ls.Standard("r56", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertTrue(all(b["units"][1]["g"] == g for b in blocks))
        st.current = {"2:26-cv-00001|1"}            # the current version: the one ruling with its own wording
        self.assertEqual(st.unit(st._version(g))["text"], MANY)
        st.current = {"2:26-cv-00001|1", blocks[1]["rid"]}
        self.assertEqual(st._vote([m for m in st.groups[g]["members"]], lambda m: st.unit(m)["text"])[LONE], 1.0)

    def test_alternative_wordings_go_to_the_one_the_newest_rulings_state(self):
        days = ["2026-%02d-01" % m for m in (12, 9, 6, 5, 4, 3, 2, 1)]
        middle = [W1, W1, W2, W2, W2, None, None, None]
        blocks = [block("2:26-cv-%05d|1" % (i + 1), d, [S1] + ([w] if w else []) + [S2]) for i, (d, w) in enumerate(zip(days, middle))]
        st = ls.Standard("r56", blocks)
        g1, g2 = blocks[0]["units"][1]["g"], blocks[2]["units"][1]["g"]
        vote = ls.recency_vote(st, [g1, g2])
        self.assertGreater(vote[g1], vote[g2])      # 1 + 0.7 against 0.49 + 0.343 + 0.24
        self.assertAlmostEqual(vote[g1], 1.7)


INTURN = ("28 U.S.C. \u00a7 1404(a), in turn, instructs that \u201c[f]or the convenience of parties and witnesses, in the interest "
          "of justice, a district court may transfer any civil action to any other district or division where it might "
          "have been brought.\u201d")
PROVIDES = ("28 U.S.C. \u00a7 1404(a) provides: \u201cFor the convenience of parties and witnesses, in the interest of justice, a "
            "district court may transfer any civil action to any other district or division where it might have been "
            "brought.\u201d")
NUDGE = "Plaintiffs must \u201cnudge[] their claims across the line from conceivable to plausible.\u201d"


class Leakage(unittest.TestCase):
    def test_a_back_reference_dangles_in_any_case(self):
        for t in ("Under that rule, a case otherwise removable may not be removed.",
                  "under that rule, a case otherwise removable may not be removed.", INTURN,
                  "The court, in turn, weighs the factors."):
            self.assertTrue(ls.dangles(t), t)
        for t in ("Under the forum-defendant rule, a case otherwise removable may not be removed.", PROVIDES,
                  "Summary judgment is appropriate if the movant shows that there is no genuine dispute.",
                  "A party, such as a plaintiff, must plead facts."):
            self.assertFalse(ls.dangles(t), t)

    def test_the_basis_the_case_asserts_is_not_the_standard(self):
        for t in ("The asserted basis for original jurisdiction is diversity jurisdiction.",
                  "The basis for original jurisdiction is diversity jurisdiction."):
            self.assertFalse(ls.usable(unit(t)), t)
        self.assertTrue(ls.usable(unit("The basis for federal jurisdiction is determined at the time of removal.")))

    def test_a_role_name_the_judge_writes_in_five_dockets_is_general(self):
        for n, want in ((5, True), (4, False)):
            per = {("ILRL", "r12b6"): [block("2:2%d-cv-%05d|1" % (i % 5, i + 1), "2026-0%d-01" % (1 + i), [S1, NUDGE])
                                       for i in range(n)]}
            self.assertFalse(ls.usable(per[("ILRL", "r12b6")][0]["units"][1]))
            ls.general_roles(per)
            self.assertEqual(ls.usable(per[("ILRL", "r12b6")][0]["units"][1]), want)

    def test_the_drafts_first_sentence_stands_alone(self):
        blocks = [block("2:26-cv-00753|35", "2026-12-23", [INTURN, S2, S3]),
                  block("2:24-cv-02608|18", "2025-03-25", [PROVIDES, S2, S3]),
                  block("2:22-cv-03664|11", "2022-12-14", [S2, S3])]
        st = ls.Standard("transfer", blocks)
        g = blocks[0]["units"][0]["g"]
        self.assertEqual(blocks[1]["units"][0]["g"], g)
        self.assertEqual(st.unit(st.version[g])["text"], INTURN)      # the newest ruling's wording wins the vote
        out = drafted(st)
        self.assertEqual(out[0], PROVIDES)


class WordingClassesRound5(unittest.TestCase):
    def test_a_hyphen_a_closed_compound_and_a_broken_word_are_one_wording(self):
        a = unit("The evidence may not persuade the reasonable fact-finder to return a verdict before the entry of a final judgment.")
        b = unit("The evidence may not persuade the reasonable factfinder to return a verdict before the entry of a final judgment.")
        c = unit("The evidence may not persuade the reasonable factfinder to return a verdict before the entry of a final ju dg me nt.")
        d = unit("The evidence may not persuade the reasonable jury to return a verdict before the entry of a final judgment.")
        self.assertEqual(ls.wording_class(a), ls.wording_class(b))
        self.assertEqual(ls.wording_class(b), ls.wording_class(c))
        self.assertNotEqual(ls.wording_class(a), ls.wording_class(d))
        his = unit("A plaintiff must plead facts in support of his claim.")
        her = unit("A plaintiff must plead facts in support of her claim.")
        self.assertEqual(ls.wording_class(his), ls.wording_class(her))

    def test_an_uncited_rule_quotation_votes_and_takes_the_rules_citation(self):
        new = "Federal Rule of Civil Procedure 12(b)(6) allows for dismissal of a complaint for \u201cfailure to state a claim upon which relief can be granted.\u201d"
        old = "Rule 12(b)(6) of the Federal Rules of Civil Procedure allows for dismissal of a complaint for \u201cfailure to state a claim upon which relief can be granted.\u201d "
        blocks = [block(f"2:26-cv-0000{i}|1", f"2026-0{9 - i}-01", [new, Y1, Y2]) for i in (1, 2, 3)]
        for i in (4, 5):
            b = block(f"2:23-cv-0000{i}|1", f"2023-0{9 - i}-01", [old, Y1, Y2])
            b["units"][0]["segs"] = [old, {"lit": "Fed. R. Civ. P. 12(b)(6)", "sig": ""}, "."]
            blocks.append(b)
        for b in blocks:
            b["topic"] = "r12b6"
        st = ls.Standard("r12b6", blocks)
        g = blocks[0]["units"][0]["g"]
        self.assertEqual(blocks[4]["units"][0]["g"], g)
        self.assertEqual(st.unit(st.version[g])["text"], new)
        segs = ls.rule_cite(st, g, st.unit(st.version[g])["segs"])
        self.assertEqual(segs[-2], {"lit": "Fed. R. Civ. P. 12(b)(6)", "sig": ""})
        # an uncited sentence that is not a quotation still gives way to a cited copy
        self.assertFalse(ls.uncited_quotation(unit("A court accepts all well-pleaded facts as true.")))

    def test_a_rule_number_the_pdf_split_is_a_slip(self):
        self.assertTrue(ls.flawed(unit("An order may be revised at any time before the entry of a final judgment. Fed. R. Civ. P. 5 4(b).")))
        self.assertFalse(ls.flawed(unit("An order may be revised at any time under Rule 54(b) and Rules 59 and 60.")))
        self.assertEqual(ls.tidy("a final judgment. Fed. R. Civ. P. 5 4(b)."), "a final judgment. Fed. R. Civ. P. 54(b).")
        cut = unit("An order may be revised at any time before the entry of a final judgment. ")
        cut["segs"] = [cut["text"], {"lit": "Fed. R. Civ. P. 5", "sig": ""}, " 4(b)."]
        self.assertTrue(ls.flawed(cut))
        cut["segs"] = [cut["text"], {"lit": "Fed. R. Civ. P. 54(b)", "sig": ""}, "."]
        self.assertFalse(ls.flawed(cut))
        self.assertEqual(ls.tidy("under Rules 59 and 60, and 28 U.S.C. § 1332(a)"), "under Rules 59 and 60, and 28 U.S.C. § 1332(a)")


class CaseSentencesRound5(unittest.TestCase):
    def test_the_rulings_plan_and_the_courts_acts_in_the_case(self):
        for t in ["This Part will address the IDEA and ADA claims in turn.",
                  "Although the Court heard evidence at the preliminary injunction hearing, the Court considers that evidence only "
                  "where relevant to the preliminary injunction analysis and not in evaluating the sufficiency of the pleadings.",
                  "The Court held an evidentiary hearing on the motion."]:
            self.assertTrue(ls.FINDING_RE.search(t), t)
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ["In Twombly, the Court held that a complaint must state a plausible claim.",
                  "This section of the statute addresses removal by a federal officer.",
                  "The court may hold a hearing to receive evidence before it rules on the motion."]:
            self.assertFalse(ls.FINDING_RE.search(t), t)

    def test_a_cross_reference_to_the_rulings_own_text(self):
        t = ("Where the jurisdictional question is confined to the pleadings, the Rule 12(b)(6) standard, set forth more fully "
             "below, applies.")
        self.assertTrue(ls.BACKREF_RE.search(t))
        self.assertFalse(ls.usable(unit(t)))
        self.assertFalse(ls.BACKREF_RE.search("The standard set forth in Twombly applies to every complaint."))


class DroppedConnective(unittest.TestCase):
    """Round 6, fix 1: a unit whose leading connective the draft leaves out carries the words in "lc"."""
    HOWEVER = "However, courts should use caution because the exclusion of expert testimony is the exception."

    def drafted(self, strip):
        blocks = [block("2:26-cv-%05d|1" % i, "2026-0%d-01" % i, [S1, self.HOWEVER, S2]) for i in (3, 2, 1)]
        st = ls.Standard("daubert", blocks)
        return ls.unit_json(FakeWriter(), st, blocks[0]["units"][1]["g"], strip=strip)

    def test_the_words_left_out_are_marked_and_the_sentence_is_the_judges(self):
        d = self.drafted(True)
        self.assertEqual(d.get("lc"), "However")
        self.assertTrue(d["s"][0].startswith("Courts should use caution because"))
        # put back, the mark gives the judge's sentence
        self.assertEqual(d["lc"] + ", " + d["s"][0][0].lower() + d["s"][0][1:], self.HOWEVER)

    def test_a_connective_that_stays_is_not_marked(self):
        d = self.drafted(False)
        self.assertNotIn("lc", d)
        self.assertTrue(d["s"][0].startswith("However, courts"))

    def test_the_words_as_the_judge_wrote_them_without_the_comma(self):
        self.assertEqual(ls.dropped_connective(["In addition, the court may consider documents."]), "In addition")
        self.assertEqual(ls.dropped_connective(["First, the movant must show a likelihood of success."]), "First")
        self.assertEqual(ls.dropped_connective(["Thus \u201c[t]he court must accept the facts.\u201d"]), "Thus")
        self.assertEqual(ls.dropped_connective(["The court must accept the facts as true."]), "")
        self.assertEqual(ls.dropped_connective([{"c": 1}, "."]), "")
        # the mark is set exactly when strip_connective() changes the sentence
        for t in ("However, the court may not weigh evidence.", "Furthermore, \u201ca court\u201d may not.", "The court may."):
            self.assertEqual(bool(ls.dropped_connective([t])), ls.strip_connective([t]) != [t])


IS_LAW = ("Rule 72(a) provides that a district judge may modify or set aside any part of the order that is clearly "
          "erroneous or is contrary to law.")
OR_LAW = ("Rule 72(a) provides that a district judge may modify or set aside any part of the order that is clearly "
          "erroneous or contrary to law.")
SLIP_LAW = ("Rule 72(a) provides that a district judge may \u201cmodify or set aside any part of the order that is clearly "
            "erroneous or is contrary to the law.")


class StaleCopies(unittest.TestCase):
    """Round 6, fix 2: a copy more than VOTE_YEARS older than the sentence's newest copy does not vote on its wording."""

    def standard(self, copies):
        blocks = [block("2:%s-cv-%05d|1" % (d[2:4], i + 1), d, [S1, w]) for i, (d, w) in enumerate(copies)]
        st = ls.Standard("mjreview", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertTrue(all(b["units"][1]["g"] == g for b in blocks))
        return st, g

    def printed(self, copies):
        st, g = self.standard(copies)
        return st.unit(st.version[g])["text"]

    def test_the_copies_that_vote(self):
        self.assertEqual(ls.fresh_copies({"a": "2026-11-16", "b": "2023-07-28", "c": "2023-07-17"}), {"a"})
        self.assertEqual(ls.fresh_copies({"a": "2026-11-16", "b": "2023-11-17"}), {"a", "b"})
        # the sentence's newest copy may be one the draft cannot print (Hampton, Feb. 11, 2026, its citation split off)
        self.assertEqual(ls.fresh_copies({"a": "2025-08-18", "b": "2022-12-08"}, "2026-02-11"), {"a"})
        # no copy is that new: every copy votes
        self.assertEqual(ls.fresh_copies({"a": "2022-08-03", "b": "2022-03-15"}, "2026-08-06"), {"a", "b"})

    def test_two_copies_more_than_three_years_older_do_not_outvote_the_newest(self):
        self.assertEqual(self.printed([("2026-11-16", IS_LAW), ("2023-07-28", OR_LAW), ("2023-07-17", OR_LAW)]), IS_LAW)

    def test_two_copies_within_three_years_still_outvote_it(self):
        self.assertEqual(self.printed([("2026-11-16", IS_LAW), ("2025-07-28", OR_LAW), ("2024-07-17", OR_LAW)]), OR_LAW)

    def test_a_slip_in_the_one_new_copy_leaves_the_vote_to_the_clean_copies(self):
        # the newest copy carries a slip (a quotation never closed); the clean copies are all too old to vote, so all
        # of them vote: two of one wording outvote the newest clean copy
        st, g = self.standard([("2026-08-06", SLIP_LAW), ("2022-08-03", IS_LAW), ("2022-06-17", OR_LAW),
                               ("2022-03-15", OR_LAW)])
        st.current, st.recent = set(), set(st.reps)
        self.assertEqual(st.unit(st._version(g))["text"], OR_LAW)

    def alternatives(self, days, middle):
        blocks = [block("2:26-cv-%05d|1" % (i + 1), d, [S1, w, S2]) for i, (d, w) in enumerate(zip(days, middle))]
        st = ls.Standard("r56", blocks)
        return st, blocks[middle.index(W1)]["units"][1]["g"], blocks[middle.index(W2)]["units"][1]["g"]

    def test_old_rulings_do_not_vote_for_another_wording(self):
        st, g1, g2 = self.alternatives(["2026-11-16", "2023-07-28", "2023-07-17"], [W1, W2, W2])
        self.assertNotEqual(g1, g2)
        vote = ls.recency_vote(st, [g1, g2])
        self.assertAlmostEqual(vote[g1], 1.0)
        self.assertAlmostEqual(vote[g2], 0.0)       # 0.7 + 0.49 before the bound

    def test_an_old_ruling_still_counts_for_the_newest_rulings_wording(self):
        st, g1, g2 = self.alternatives(["2026-12-03", "2025-11-14", "2024-03-21", "2023-06-29"], [W1, W2, W2, W1])
        vote = ls.recency_vote(st, [g1, g2])
        self.assertAlmostEqual(vote[g1], 1 + 0.7 ** 3)
        self.assertAlmostEqual(vote[g2], 0.7 + 0.49)
        self.assertEqual(ls.fresh_reps(st, [g1, g2])[g1], st.groups[g1]["reps"])

    def test_the_newest_wording_of_a_sentence_two_rulings_state_recurs(self):
        import types
        st = types.SimpleNamespace(sup=[1, 2, 1], joined={0: [0, 1]})
        self.assertTrue(ls.recurs(st, 0))           # drafted in the newest ruling's wording; another wording stands in two
        self.assertTrue(ls.recurs(st, 1))
        self.assertFalse(ls.recurs(st, 2))

    def test_a_hyphen_the_pdf_set_apart_is_a_slip(self):
        self.assertTrue(ls.flawed(unit("First, a court may conduct a Rule 12(b)(6) -type analysis of the complaint.")))
        self.assertFalse(ls.flawed(unit("First, a court may conduct a Rule 12(b)(6)-type analysis of the complaint.")))
        self.assertFalse(ls.flawed(unit("The court weighs pre- and post-judgment interest - both of them - in the award.")))




class CaseSentencesRound6(unittest.TestCase):
    """Round 6, fix 3: a filing of the case as the subject, and what the court has done in the case."""

    def test_a_filing_of_the_case_that_says_or_fails_to_say(self):
        for t in ("The Notice of Removal sets forth no facts in controversy to support a finding that the jurisdictional "
                  "amount for federal subject matter jurisdiction is satisfied.",
                  "The Complaint does not allege the citizenship of each member of the limited liability company.",
                  "However, the Petition is silent as to the amount of damages sought by the three claimants.",
                  "The Amended Complaint alleges that the vessel was unseaworthy when it left the dock that morning.",
                  "The motion seeks reconsideration of the order that dismissed the claims against the insurer."):
            self.assertFalse(ls.usable(unit(t)), t)

    def test_a_rule_about_a_filing_stays(self):
        for t in ("The complaint must contain sufficient factual matter, accepted as true, to state a claim to relief.",
                  "The complaint need not contain detailed factual allegations to survive a motion to dismiss.",
                  "The motion raises a factual attack if \u201cthe defendant submits affidavits, testimony, or other evidentiary materials.\u201d",
                  "A motion to dismiss raises a facial attack if defendant\u2019s motion attacks the ability of the complaint itself "
                  "to establish subject matter jurisdiction.",
                  "If the party seeking arbitration argues there is a delegation clause, \u201cthe only question, after finding that "
                  "there is in fact a valid agreement, is whether the purported delegation clause is in fact a delegation clause.\u201d",
                  "Where the complaint alleges fraud, the plaintiff must plead the circumstances with particularity."):
            self.assertTrue(ls.usable(unit(t)), t)

    def test_what_the_court_has_done_in_the_case(self):
        for t in ("This Court has already issued a scheduling order in accordance with Rule 16(b).",
                  "However, a stay pursuant to \u00a7 1892.2 would force the Court to modify the scheduling order notwithstanding "
                  "Rule 16(b)\u2019s requirement of good cause.",
                  "The Court has already considered several Johnson factors in its initial lodestar calculation."):
            self.assertFalse(ls.usable(unit(t)), t)
        self.assertTrue(ls.usable(unit("The Supreme Court has previously held that a district court has broad discretion.")))
        self.assertTrue(ls.usable(unit("The court has broad discretion to control its docket and to modify a schedule.")))


class OtherProcedure(unittest.TestCase):
    """Round 6, fix 4: a wording that names a rule of another procedure gives way to a general wording of its place."""
    RULE_F = ("\u201cAs is the case with \u00a7 1404, district courts enjoy broad discretion in deciding whether to order a "
              "[venue] transfer under Rule F(9).\u201d")
    GENERAL = "District courts have broad discretion in deciding whether to transfer venue under the statute."

    def view(self, texts):
        import types
        units = [unit(t) for t in texts]
        return types.SimpleNamespace(version=[(0, i) for i in range(len(units))], unit=lambda nu: units[nu[1]])

    def test_the_general_wording_of_the_place_stays(self):
        st = self.view([self.RULE_F, self.GENERAL])
        self.assertEqual(ls.general_wordings(st, [0, 1]), [1])

    def test_without_a_general_wording_the_sentence_stays(self):
        st = self.view([self.RULE_F, "In a limitation action the court weighs the same factors as under the statute."])
        self.assertEqual(ls.general_wordings(st, [0, 1]), [0, 1])
        self.assertEqual(ls.general_wordings(self.view([self.GENERAL, S1]), [0, 1]), [0, 1])


class PronounMarks(unittest.TestCase):
    """Round 6, fix 6: the pronouns the judge fits to the party are listed in the unit's "pn"."""

    def test_pronouns_other_copies_write_otherwise_are_marked(self):
        blocks = [block("2:26-cv-00001|1", "2026-11-25", [S1, HIS]), block("2:26-cv-00002|1", "2026-10-01", [S1, HER]),
                  block("2:25-cv-00003|1", "2025-06-01", [S1, HIS])]
        st = ls.Standard("r12b6", blocks)
        g = blocks[0]["units"][1]["g"]
        self.assertEqual(st.unit(st.version[g])["text"], HIS)
        d = ls.unit_json(FakeWriter(), st, g)
        self.assertEqual(d.get("pn"), ["his", "him"])
        self.assertEqual("".join(x for x in d["s"] if isinstance(x, str)), HIS)      # no sentence changes
        # a sentence every copy writes alike carries no mark
        self.assertNotIn("pn", ls.unit_json(FakeWriter(), st, blocks[0]["units"][0]["g"]))

    def test_copies_that_agree_carry_no_mark(self):
        blocks = [block("2:26-cv-00001|1", "2026-11-25", [S1, HIS]), block("2:25-cv-00003|1", "2025-06-01", [S1, HIS])]
        st = ls.Standard("r12b6", blocks)
        self.assertEqual(ls.pronoun_marks(st, blocks[0]["units"][1]["g"]), [])


class CaseSentencesSweep(unittest.TestCase):
    """Round 6, second sweep: sentences about the case that whole one-ruling sections carried into drafts."""

    FOUND = (
        # Judge Morgan, arbitration under the Convention
        "The agreement provides for arbitration in a Convention signatory nation.",
        "Second, the agreement provides for arbitration in a Convention signatory nation.",
        "The second criterion is fulfilled, as Tennessee is located in the United States, a signatory nation to the Convention.",
        "The agreement also satisfies the third prong, as it \u201carises out of a commercial legal relationship\u201d\u2014a "
        "contract for insurance coverage.",
        # Judge Brown, permissive abstention
        "The fifth factor weighs against abstention because there will not be duplicative litigation if the case remains in "
        "this Court.",
        "Finally, the eighth factor weighs against abstention because there is not the possibility of an inconsistent result "
        "if all matters are litigated in this Court.",
        "Therefore, each of the eight factors is either neutral or weighs against abstention.",
        # Judge Lemelle, Brillhart abstention
        "The Court also possesses authority to grant declaratory relief, meeting the second prong of Orix.",
        "The fourth factor does not weigh in favor of dismissal.",
        "The fifth factor of convenience again does not weigh in favor of dismissal.",
        # Judge Vance
        "The second factor, whether the plaintiff filed suit in anticipation of a lawsuit filed by the defendant, weighs "
        "against abstention.",
    )
    GENERAL = (
        "If all four requirements are met, the court must order arbitration unless the agreement is \u201cnull and void, "
        "inoperative or incapable of being performed.\u201d",
        "If these four criteria are satisfied, \u201c[c]ourts are required to \u2018rigorously enforce arbitration agreements "
        "according to their terms.\u2019\u201d",
        "When the four factors required for the Convention are satisfied, \u201cthe Court is required to compel arbitration.\u201d",
        "When a district court dismisses with prejudice all claims against a defendant, that defendant is no longer a party "
        "to the litigation and thus meets the first requirement of Rule 54(b).",
        "A court may abstain from exercising jurisdiction if any of these prongs are satisfied.",
        "Dismissal of claims is the most severe sanction and is appropriate only if several factors are met.",
        "The \u201cfair notice\u201d pleading requirement is met \u201cif the defendant sufficiently articulated the defense so "
        "that the plaintiff was not a victim of unfair surprise.\u201d",
        "When the cause of action relates to the defendant\u2019s purposeful contact with the forum, the \u201cminimum "
        "contacts\u201d requirement is met.",
        "The first factor is satisfied when the movant shows a substantial case on the merits.",
        "Accordingly, when the other factors weigh strongly in favor of an injunction, \u201ca showing of some likelihood of "
        "success on the merits will justify temporary injunctive relief.\u201d",
        "The party seeking class certification bears the burden of demonstrating that the requirements of Rule 23 have been "
        "satisfied.",
        "An agreement in writing includes an arbitral clause in a contract signed by the parties.",
    )

    def test_a_part_of_a_test_found_met_and_a_factor_weighed(self):
        for t in self.FOUND:
            self.assertTrue(ls.applied(ls.outside_quotes(t)), t)
            self.assertFalse(ls.usable(unit(t)), t)

    def test_a_rule_about_a_part_of_a_test_stays(self):
        for t in self.GENERAL:
            self.assertFalse(ls.applied(ls.outside_quotes(t)), t)
            self.assertTrue(ls.usable(unit(t)), t)

    def test_this_is_a_case_of_some_kind(self):
        for t in ("Although this is a diversity of citizenship case in which Louisiana law provides the substantive law, "
                  "\u201cthe Federal Rules of Evidence govern the admissibility of evidence in the federal courts.\u201d",
                  "This is a maritime personal injury case.", "This is an action for damages under the Jones Act."):
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ("This is a case-by-case inquiry that turns on the facts.", "This is a heavy burden.",
                  "This is a question of law for the court to decide."):
            self.assertTrue(ls.usable(unit(t)), t)

    def test_the_rulings_plan_and_what_the_parties_accept(self):
        for t in ("The Court considers each of these steps in turn.", "The Court will address each factor in turn.",
                  "As both parties acknowledge, the first three Trejo factors do not apply.",
                  "The parties do not dispute that the agreement is in writing."):
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ("A motion is decided on the papers unless the parties agree otherwise.",
                  "The court considers each factor in turn when deciding whether to stay the action."):
            self.assertTrue(ls.usable(unit(t)), t)

    def test_the_tail_of_a_citation_and_a_heading_are_no_sentences(self):
        for t in ("L. Rev. 954, 955 (1933)).", "552, 554 (1872)).", "July 24, 1998).", "I, \u00a7 2).",
                  "Cir. 2024); Bolden v. City of Topeka, Kan., 441 F.3d 1129, 1148-49 (10th Cir. 2006)."):
            self.assertTrue(ls.citation_fragment(unit(t)), t)
            self.assertFalse(ls.usable(unit(t)), t)
        # a sentence whose own citation closes one parenthesis too many, and a list numbered "1)", are sentences
        for t in ("Rule 404(b) bars such evidence (with exceptions).", "The court may do so (and often does).",
                  "See Fed. R. Evid. 404(b)(2).",
                  "Legal conclusions must be supported by factual allegations. Id. (quoting Iqbal, 556 U.S. at 679)).",
                  "Step 5: does the impairment prevent the claimant from performing any other work? See Wren, 925 F.2d at 125 "
                  "(summarizing 20 C.F.R. \u00a7 404.1520(b)\u2013(f)) (2019)).",
                  "The factors are: 1) the prejudice to the opposing party; 2) the length of the delay.",
                  "The court weighs a) the importance of the testimony and b) the prejudice to the opposing party."):
            self.assertFalse(ls.citation_fragment(unit(t)), t)
        for t in ("B. \u00a7 1983 and the Qualified Immunity Claim.", "A. Motion to Dismiss Under Rule 12(b)(1).", "II. Legal Standard."):
            self.assertTrue(ls.heading_unit(unit(t)), t)
            self.assertFalse(ls.usable(unit(t)), t)
        for t in ("A. No insurance contract delivered or issued for delivery in this state shall contain any condition "
                  "depriving the courts of this state of jurisdiction.",
                  "D. The provisions of Subsection A of this Section shall not prohibit a forum or venue selection clause "
                  "in a policy form that is not subject to approval.",
                  "Rule 56 governs summary judgment."):
            self.assertFalse(ls.heading_unit(unit(t)), t)

    def test_an_opening_clause_that_leans_on_the_sentence_before(self):
        for t in ("If they are, the Court can \u201cdisregard\u201d their Louisiana citizenship in its jurisdictional analysis.",
                  "If so, then the second inquiry is whether any federal statute or policy renders the claim non-arbitrable.",
                  "When filed after, the motion falls under Rule 60(b).", "If not, the inquiry ends."):
            self.assertTrue(ls.dangles(t), t)
        for t in ("If the motion is filed within twenty-eight days of the judgment, the motion falls under Rule 59(e).",
                  "If it is facially apparent that the claims exceed $75,000, the removal is proper.",
                  "When a party moves for summary judgment, the court views the evidence in the light most favorable to the nonmovant.",
                  "Once a scheduling order\u2019s deadline has passed, Rule 16(b) governs amendment of the pleadings."):
            self.assertFalse(ls.dangles(t), t)


class Round6Reading(unittest.TestCase):
    """Faults found by reading the last builds of round 6 against the rulings."""

    ANSWER = "If they are, the Court can disregard their Louisiana citizenship in its jurisdictional analysis of the case."
    Q1 = "Both requirements turn on one question: whether the nondiverse defendants, Carey and Bazinet, are improperly joined."
    Q2 = "The motion to remand turns on whether the forum defendant, a Louisiana pharmacy, was improperly joined in the suit."
    FIRST = "The first inquiry is whether the party has agreed to arbitrate the dispute that the complaint raises."
    THEN = "If so, then the second inquiry is whether any federal statute or policy renders the claim nonarbitrable."

    def test_an_answer_stays_out_without_the_sentence_it_answers(self):
        # Judge Long's improper-joinder draft had opened "If they are, the Court can “disregard” their Louisiana
        # citizenship": each ruling asks its own question about its own defendants first
        blocks = [block("2:25-cv-01807|18", "2026-07-24", [self.Q1, self.ANSWER, S1, S2]),
                  block("2:24-cv-02304|27", "2025-06-17", [self.Q2, self.ANSWER, S1, S2])]
        got = drafted(ls.Standard("joinder", blocks))
        self.assertNotIn(self.ANSWER, got)
        self.assertEqual(got, [S1, S2])

    def test_an_answer_stays_after_the_sentence_it_answers(self):
        blocks = [block("2:26-cv-00685|13", "2026-07-28", [S1, self.FIRST, self.THEN, S2]),
                  block("2:25-cv-00100|20", "2025-06-17", [S1, self.FIRST, self.THEN, S2])]
        st = ls.Standard("arbitration", blocks)
        self.assertEqual(drafted(st), [S1, self.FIRST, self.THEN, S2])
        gs = [u["g"] for u in blocks[0]["units"]]
        # ... and goes when the draft does not hold that sentence right before it
        self.assertEqual(ls.answered(st, [gs[0], gs[2], gs[3]]), [gs[0], gs[3]])
        self.assertEqual(ls.answered(st, gs), gs)
        for t in ("If it is clear from the record, the court may dismiss.", "If the movant carries its burden, the burden shifts.",
                  "When they are properly joined, the Court considers their citizenship.", "If so ordered, the party must respond."):
            self.assertFalse(ls.ANSWER_OPEN_RE.match(t), t)
        for t in ("If it does not, the motion must be denied.", "“If not, the inquiry ends.”",
                  "When filed after, the motion falls under Rule 60(b)."):
            self.assertTrue(ls.ANSWER_OPEN_RE.match(t), t)

    def test_a_paragraph_starts_where_the_rulings_next_section_starts(self):
        # one ruling, two sections on the standard; the second opens with a sentence about the case, which the draft
        # leaves out: the next sentence starts a paragraph (Judge Lemelle's abstention draft had run the two together)
        about = "Here, the trustee filed the adversary proceeding two years after the plan was confirmed by the court."
        first = block("2:25-cv-00533|28", "2025-10-10", [S1, S2])
        second = block("2:25-cv-00533|28", "2025-10-10", [about, S3, X])
        second["units"][0]["specific"] = True
        st = ls.Standard("abstain", [first, second])
        order = [u["g"] for u in first["units"]] + [u["g"] for u in second["units"][1:]]
        self.assertEqual(st.breaks(order), [False, False, True, False])
        # a draft sentence before it in its paragraph: no break
        second2 = block("2:25-cv-00533|28", "2025-10-10", [W1, S3, X])
        st = ls.Standard("abstain", [block("2:25-cv-00533|28", "2025-10-10", [S1, S2]), second2])
        order = [u["g"] for u in st.blocks[0]["units"]] + [u["g"] for u in second2["units"]]
        self.assertEqual(st.breaks(order), [False, False, True, False, False])
        # two rulings, neither holding both sentences: the wording's own place decides, as before
        a = block("2:26-cv-00001|1", "2026-09-01", [S1, S2])
        b = block("2:25-cv-00002|1", "2025-09-01", [about, S3])
        b["units"][0]["specific"] = True
        st = ls.Standard("abstain", [a, b])
        order = [u["g"] for u in a["units"]] + [b["units"][1]["g"]]
        self.assertEqual(st.breaks(order), [False, False, False])

    def test_a_condition_on_what_the_court_finds_is_a_rule(self):
        for t in ("If the Court finds the parties agreed to arbitrate, it must then proceed to the second step of the analysis.",
                  "Once the Court finds that a valid agreement exists, the burden shifts to the party opposing arbitration.",
                  "Both motions must be denied if the Court finds that there is a genuine dispute of material fact."):
            self.assertFalse(ls.FINDING_RE.search(t), t)
            self.assertTrue(ls.usable(unit(t)), t)
        for t in ("The Court finds that the parties agreed to arbitrate.", "Because the Court finds no error, the motion fails.",
                  "Even if the Court finds that the clause applies, the defense was waived by the delay of two years."):
            self.assertTrue(ls.FINDING_RE.search(t), t)
            self.assertFalse(ls.usable(unit(t)), t)

    def test_the_forums_long_arm_statute_is_no_word_of_the_case(self):
        t = ("Here, Louisiana\u2019s long-arm statute extends jurisdiction to the constitutional limit, providing that a court "
             "\u201cmay exercise personal jurisdiction over a nonresident on any basis consistent with . . . the Constitution.\u201d")
        self.assertFalse(ls.HERE_RE.search(ls.outside_quotes(t)))
        self.assertTrue(ls.usable(unit(t)))
        for about in ("Here, Louisiana\u2019s long-arm statute does not reach the insurer.", "Here, the clause is mandatory.",
                      "The clause here is mandatory."):
            self.assertTrue(ls.HERE_RE.search(ls.outside_quotes(about)), about)

    RULE = "Rule 41(b) provides that a defendant may move to dismiss the action if the plaintiff fails to prosecute it."
    AUTH = "This authority is based on the power of district courts to manage their own affairs and their dockets."
    WITH = "A dismissal is with prejudice if the statute of limitations may prevent the party from refiling the suit."

    def lean_blocks(self, newest, newest_paras=None):
        return [block("2:23-cv-02951|22", "2025-01-06", newest, paras=newest_paras),
                block("2:22-cv-05038|26", "2024-05-01", [self.RULE, self.WITH, S1, S2], paras=[0, 1, 1, 1]),
                block("2:22-cv-03277|23", "2023-05-09", [self.RULE, self.WITH, S1, S2], paras=[0, 1, 1, 1])]

    def test_a_leaning_sentence_stays_next_to_the_sentence_it_follows(self):
        # Judge Fallon's Rule 41(b) draft had "A dismissal is with prejudice ..." between the rule's words and "This
        # authority is based on ...", which the newest ruling writes right after the rule
        blocks = self.lean_blocks([self.RULE, self.AUTH, S1, S2])
        st = ls.Standard("r41b", blocks)
        g = {u["text"]: u["g"] for b in blocks for u in b["units"]}
        apart = [g[self.RULE], g[self.WITH], g[self.AUTH], g[S1], g[S2]]
        self.assertEqual(ls.lean_close(st, apart), [g[self.RULE], g[self.AUTH], g[self.WITH], g[S1], g[S2]])
        # a sentence that does not lean stays where the order puts it
        self.assertEqual(ls.lean_close(st, [g[self.RULE], g[self.WITH], g[S1], g[S2]]), [g[self.RULE], g[self.WITH], g[S1], g[S2]])

    def test_a_leaning_sentence_stays_where_a_ruling_states_it(self):
        # a ruling states it after the sentence the order puts before it
        blocks = self.lean_blocks([self.RULE, self.AUTH, S1, S2])
        blocks.append(block("2:21-cv-00009|9", "2021-03-01", [self.RULE, self.WITH, self.AUTH, S1]))
        st = ls.Standard("r41b", blocks)
        g = {u["text"]: u["g"] for b in blocks for u in b["units"]}
        apart = [g[self.RULE], g[self.WITH], g[self.AUTH], g[S1], g[S2]]
        self.assertEqual(ls.lean_close(st, apart), apart)
        # the judge starts a paragraph between the two
        blocks = self.lean_blocks([self.RULE, self.AUTH, S1, S2], [0, 1, 1, 1])
        st = ls.Standard("r41b", blocks)
        g = {u["text"]: u["g"] for b in blocks for u in b["units"]}
        apart = [g[self.RULE], g[self.WITH], g[self.AUTH], g[S1], g[S2]]
        self.assertEqual(ls.lean_close(st, apart), apart)

    def test_the_order_on_a_report_is_no_standard(self):
        # Judge Vance's draft on review of a report had been the two sentences of the orders adopting one: "No party
        # objected to the R&R. ... The Court adopts the R&R as its opinion."
        for about in ("No party objected to the R&R.", "No objection was filed.", "No objections have been filed.",
                      "No party has filed an objection to the report.", "Therefore, the Court adopts the R&R as its opinion.",
                      "Therefore, the Court adopts Magistrate Judge North\u2019s R&R as its opinion.",
                      "The Court hereby approves and adopts the Report and Recommendation."):
            self.assertTrue(ls.FINDING_RE.search(about), about)
            self.assertFalse(ls.usable(unit(about)), about)
        for rule in ("When no timely objection is filed, the court need only satisfy itself that there is no clear error on "
                     "the face of the record.",
                     "The Court applies de novo review to the parts of the R&R to which the parties objected.",
                     "The Court is limited to plain-error review of any part of the R&R not subject to a proper objection.",
                     "A district court may adopt the report and recommendation when no party objects to it."):
            self.assertFalse(ls.FINDING_RE.search(rule), rule)
            self.assertTrue(ls.usable(unit(rule)), rule)

    def test_the_courts_plan_and_a_party_named_after_that(self):
        # the last sentence of Judge Morgan's preliminary-injunction section, once that section became the draft
        plan = ("Although the Court notes that Plaintiff\u2019s failure to demonstrate a substantial likelihood of success on "
                "the merits precludes the issuance of a preliminary injunction, the Court will nonetheless briefly address "
                "the remaining requirements for a preliminary injunction.")
        self.assertTrue(ls.FINDING_RE.search(plan))
        self.assertTrue(ls.ROLE_NAME_RE.search(plan))
        for about in (plan, "The Court will therefore consider the requirements together.",
                      "Further, the Court notes that Plaintiff has already filed an Amended Complaint.",
                      "The record does not reflect that Defendants complied with this procedural prerequisite."):
            self.assertFalse(ls.usable(unit(about)), about)
        for rule in ("The Court will not \u201cpre-try\u201d the case, but the Court may, in its discretion, \u201cpierce the "
                     "pleadings\u201d and consider summary judgment type evidence.",
                     "If the movant makes a prima facie showing, the Court will then assess six factors to determine the "
                     "necessity of the default judgment.",
                     "The rule requires that a plaintiff plead facts that state a claim to relief that is plausible."):
            self.assertTrue(ls.usable(unit(rule)), rule)

    BK = ["Federal Rule of Civil Procedure 59(a)(1)(B), made applicable to bankruptcies via Federal Rule of Bankruptcy "
          "Procedure 9023, permits a court to grant a new trial after a nonjury trial for any reason recognized in equity.",
          "A motion for a new trial in a nonjury case must be based on a manifest error of law or a mistake of fact."]
    GEN = ["Rule 59(a)(1)(A) provides that a new trial may be granted after a jury trial for any reason recognized at law.",
           "A district court has discretion to grant a new trial when it is necessary to prevent an injustice to a party."]

    def new_trial(self, newest):
        blocks = [block("2:26-cv-00765|11", "2026-10-16", newest), block("2:23-cv-04129|189", "2026-05-08", self.GEN)]
        for b in blocks:
            b["topic"] = "newtrial"
        return ls.Standard("newtrial", blocks)

    def test_a_section_for_another_procedure_comes_after_the_general_one(self):
        # Judge Morgan's new-trial draft had been the section of a bankruptcy appeal (In re Coupel), the newest ruling
        st = self.new_trial(self.BK)
        self.assertEqual(drafted(st), self.GEN)
        self.assertEqual([rid for rid, _gs in st.fb_rank], ["2:23-cv-04129|189", "2:26-cv-00765|11"])
        gs = {rid: g for rid, g in st.fb_rank}
        self.assertTrue(ls.other_procedure(st, gs["2:26-cv-00765|11"]))
        self.assertFalse(ls.other_procedure(st, gs["2:23-cv-04129|189"]))
        # without the words of another procedure the newest of two like sections stays first
        plain = ["Rule 59 permits a court to grant a new trial after a nonjury trial for any reason recognized in equity.",
                 self.BK[1]]
        st = self.new_trial(plain)
        self.assertEqual(drafted(st), plain)
        for t in ("made applicable to bankruptcies via Federal Rule of Bankruptcy Procedure 9023",
                  "applicable in adversary proceedings", "Bankruptcy Rule 7056 incorporates Rule 56",
                  "under Supplemental Rule F(9)", "in a limitation action"):
            self.assertTrue(ls.OTHER_PROCEDURE_RE.search(t), t)
        for t in ("the law applicable to the claim", "a rule applicable to all civil actions"):
            self.assertFalse(ls.OTHER_PROCEDURE_RE.search(t), t)


if __name__ == "__main__":
    unittest.main()
