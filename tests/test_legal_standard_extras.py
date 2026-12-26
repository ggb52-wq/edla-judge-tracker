"""Tests for the optional paragraphs of scripts/legal_standard.py: the subjects (EXTRA_SUBJECTS, subjects_for()), the
test for a sentence that leans on the one before it (dangles()), alternative wordings joined by a shared pin cite
(Standard.alternative()), a sentence that repeats the draft (repeats_draft(), restates()), and a footnote number run
into a dollar amount (GLUED_NOTE_RE). The sentences are written for these tests; none is copied from an opinion. Run:
python -m unittest tests.test_legal_standard_f2
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import legal_standard as ls  # noqa: E402


def subject_of(text, topic="r12b6"):
    """The key of the first subject offered on the topic whose words the sentence holds, else None."""
    for key, _label, rx in ls.subjects_for(topic):
        if rx.search(text):
            return key
    return None


class Subjects(unittest.TestCase):
    def test_rule_9b_needs_the_rule(self):
        self.assertEqual(subject_of("Rule 9(b) requires a party to state with particularity the circumstances constituting fraud."), "r9b")
        self.assertEqual(subject_of("The plaintiff must plead the who, what, when, where, and how of the fraud."), "r9b")
        self.assertIsNone(subject_of("Rule 59(b) sets the time to file a motion for a new trial.", "r59e"))
        self.assertIsNone(subject_of("The party invoking jurisdiction must allege with sufficient particularity the facts creating it.", "remand"))

    def test_standing_needs_the_word(self):
        self.assertEqual(subject_of("A plaintiff must establish Article III standing for each claim.", "r12b1"), "standing")
        self.assertEqual(subject_of("The plaintiff must show an injury in fact that is concrete and particularized.", "r12b1"), "standing")
        self.assertIsNone(subject_of("Only injuries that cannot be redressed by a judicial remedy after a hearing justify an injunction.", "injunction"))

    def test_unopposed(self):
        self.assertEqual(subject_of("A court may not grant a summary judgment motion merely because it is unopposed.", "r56"), "unopposed")
        self.assertEqual(subject_of("When a party fails to file an opposition, the court may treat the motion as unopposed.", "r56"), "unopposed")
        self.assertEqual(subject_of("Under Local Rule 7.5, a memorandum in opposition is due eight days before the submission date.", "r56"), "unopposed")
        self.assertIsNone(subject_of("Summary judgment should be granted if the nonmoving party fails to respond in one or more of these ways.", "r56"))

    def test_amend_needs_amendment_near_futility(self):
        self.assertEqual(subject_of("Leave to amend may be denied when amendment would be futile.", "r12b6"), "amend")
        self.assertIsNone(subject_of("Lesser sanctions would be futile because the plaintiff has not responded to any order.", "r41b"))

    def test_subjects_by_standard(self):
        on_remand = {k for k, _l, _r in ls.subjects_for("remand")}
        on_r56 = {k for k, _l, _r in ls.subjects_for("r56")}
        self.assertTrue({"amount", "diversity", "officer"} <= on_remand)
        self.assertFalse({"amount", "diversity", "officer", "tro"} & on_r56)
        self.assertIn("tro", {k for k, _l, _r in ls.subjects_for("injunction")})
        self.assertEqual(subject_of("The removing defendant must show that the amount in controversy exceeds $75,000.", "remand"), "amount")
        self.assertEqual(subject_of("Diversity jurisdiction requires complete diversity between all plaintiffs and all defendants.", "remand"), "diversity")
        self.assertEqual(subject_of("Section 1442(a)(1) permits a federal officer to remove a suit against him.", "remand"), "officer")
        self.assertEqual(subject_of("A temporary restraining order preserves the status quo until a hearing.", "injunction"), "tro")


class Dangles(unittest.TestCase):
    LEANS = [
        "However, a court may not grant a default summary judgment.",
        "On the other hand, the doctrine protects officials who act reasonably.",
        "If, however, the nonmovant bears the burden of proof at trial, the movant may point to an absence of evidence.",
        "In a bench trial, however, the judge may weigh the evidence.",
        "As the removing party, it bears the burden of showing that removal was proper.",
        "That is, the official must have fair notice.",
        "This does not mean that a court will invent arguments for a party.",
        "According to those courts, the plaintiffs must be similarly situated.",
        "There are two limited exceptions to this general rule.",
        "Because of that limitation, a plaintiff must establish standing.",
        "The party moving for a stay bears the burden of establishing these elements.",
        "In determining whether the plaintiff has made such a prima facie showing, the court takes the allegations as true.",
        "For example, a motion to reconsider is not the place to rehash arguments.",
        "In fact, such stays are rare.",
    ]
    STANDS = [
        "This Court has wide discretion to control its docket.",
        "It is well settled that the movant bears the initial burden.",
        "The Fifth Circuit has held that courts must construe pro se filings liberally.",
        "Courts in this district evaluate a motion to reconsider under Rule 59(e).",
        "Qualified immunity protects all but the plainly incompetent or those who knowingly violate the law.",
        "Courts consider factors such as the movant's diligence.",
        "If a court dismisses under Rule 12(b)(1), it must do so without prejudice.",
        "When a party claims that a dispute is subject to arbitration, it must show a valid agreement.",
        "Fifth Circuit precedent instructs district courts to consider four factors.",
        "Second-guessing is not the role of a motion to reconsider.",
        "Dismissal without prejudice is not an adjudication on the merits, and, thus, courts have more discretion.",
        "\u201c[T]he court must accept as true all well-pleaded facts.\u201d",
    ]

    def test_leans(self):
        for t in self.LEANS:
            self.assertTrue(ls.dangles(t), t)

    def test_stands(self):
        for t in self.STANDS:
            self.assertFalse(ls.dangles(t), t)


class FakeStandard(ls.Standard):
    """A Standard built by hand: each group one unit with the given segments, rulings as sets of ruling ids."""

    def __init__(self, groups):
        self.topic = "transfer"
        self.blocks = [{"rid": f"r{i}", "units": [{"segs": segs}]} for i, (segs, _r, _p) in enumerate(groups)]
        self.groups = [{"reps": set(reps)} for _s, reps, _p in groups]
        self.version = [(i, 0) for i in range(len(groups))]
        self.props = [set(p) for _s, _r, p in groups]
        self.words = [ls.content_words(ls.prop_text(segs)) for segs, _r, _p in groups]


CLARKE = 900
OTHER = 901


class PinAlternatives(unittest.TestCase):
    def test_same_pin_same_rule_joins(self):
        st = FakeStandard([
            (["The movant alone bears the burden of presenting evidence and arguments to establish good cause. ",
              {"c": CLARKE, "pin": "508"}, "."], {"a"}, ()),
            (["It is the movant\u2019s burden alone to adduce evidence and arguments that clearly establish good cause. ",
              {"c": CLARKE, "pin": "at 508"}, "."], {"b"}, ()),
        ])
        self.assertTrue(st.alternative(0, 1))

    def test_same_pin_other_rule_stays_apart(self):
        st = FakeStandard([
            (["The movant alone bears the burden of presenting evidence and arguments to establish good cause. ",
              {"c": CLARKE, "pin": "508"}, "."], {"a"}, {"burden"}),
            (["Good cause requires the movant to show that the transferee venue is clearly more convenient. ",
              {"c": CLARKE, "pin": "508"}, "."], {"b"}, {"clearly"}),
        ])
        self.assertFalse(st.alternative(0, 1))

    def test_other_pin_or_together_stays_apart(self):
        segs = ["The movant alone bears the burden of presenting evidence and arguments to establish good cause. "]
        st = FakeStandard([
            (segs + [{"c": CLARKE, "pin": "508"}, "."], {"a"}, ()),
            (segs + [{"c": CLARKE, "pin": "512"}, "."], {"b"}, ()),
            (segs + [{"c": OTHER, "pin": "508"}, "."], {"c"}, ()),
            (segs + [{"c": CLARKE, "pin": "508"}, "."], {"a"}, ()),
        ])
        self.assertFalse(st.alternative(0, 1))     # another page
        self.assertFalse(st.alternative(0, 2))     # another authority
        self.assertFalse(st.alternative(0, 3))     # the two stand in one ruling


class Repeats(unittest.TestCase):
    def setUp(self):
        self.st = FakeStandard([
            (["Qualified immunity protects officials from liability unless they violate clearly established law."], {"a"}, {"doctrine"}),
            (["Qualified immunity shields officials from liability unless their conduct violates clearly established law."], {"b"}, {"doctrine"}),
            (["Qualified immunity shields officials from liability, and the plaintiff bears the burden to negate it."], {"c"}, {"doctrine", "burden"}),
        ])
        self.st.together = lambda a, b: 1.0       # no pair is an alternative: the repeat test alone decides

    def test_rule_the_draft_states_repeats(self):
        self.assertTrue(ls.repeats_draft(self.st, 1, [0], {"doctrine"}))

    def test_new_rule_does_not_repeat(self):
        self.assertFalse(ls.repeats_draft(self.st, 2, [0], {"doctrine"}))

    def test_restates(self):
        st = FakeStandard([
            (["All reasonable inferences are drawn in favor of the nonmoving party."], {"a"}, {"favorable"}),
            (["All reasonable inferences are drawn in favor of the nonmoving party, but conclusory allegations do not "
              "defeat the motion."], {"b"}, {"favorable", "conclusory"}),
            (["Conclusory allegations and unsupported assertions do not defeat the motion."], {"c"}, {"conclusory"}),
        ])
        self.assertTrue(ls.restates(st, 1, [0]))
        self.assertFalse(ls.restates(st, 2, [0]))


class GluedNote(unittest.TestCase):
    def test_glued(self):
        self.assertTrue(ls.GLUED_NOTE_RE.search("an amount in controversy exceeding $75,000.13 \u201cThe concept of complete diversity"))
        self.assertTrue(ls.GLUED_NOTE_RE.search("and the amount in controversy exceeds $75,000.30 Only if these requirements are met"))

    def test_amounts(self):
        self.assertFalse(ls.GLUED_NOTE_RE.search("the sum or value of $75,000.00, exclusive of interest and costs"))
        self.assertFalse(ls.GLUED_NOTE_RE.search("exceeds $75,000.00 by a preponderance of the evidence"))


class Retired(unittest.TestCase):
    def test_conley(self):
        self.assertTrue(ls.RETIRED_RE.search("A complaint should not be dismissed unless it appears beyond doubt that the plaintiff can prove no set of facts."))
        self.assertFalse(ls.RETIRED_RE.search("A claim may be supported by showing any set of facts consistent with the allegations in the complaint."))


class RunStandard(ls.Standard):
    """A Standard built by hand for extra_run(): blocks are rulings, each a list of (group, paragraph); texts[g] is
    group g's sentence (a string, or a list of segments), each group's wording the first block that holds it."""

    def __init__(self, texts, blocks, topic="r12b6"):
        self.topic = topic
        self.blocks = []
        self.where = [dict() for _ in texts]
        for bi, units in enumerate(blocks):
            rid = f"r{bi}"
            us = []
            for ui, (g, para) in enumerate(units):
                segs = texts[g] if isinstance(texts[g], list) else [texts[g]]
                t = ls.prop_text(segs)
                us.append({"g": g, "para": para, "segs": segs, "text": t, "keys": [], "page": 1, "specific": False,
                           "rec": False, "amb": False, "words": len(t.split())})
                self.where[g][rid] = (bi, ui)
            self.blocks.append({"rid": rid, "units": us})
        self.groups = [{"reps": set(self.where[g])} for g in range(len(texts))]
        self.sup = [len(self.where[g]) for g in range(len(texts))]
        self.version = [min(self.where[g].values()) if self.where[g] else None for g in range(len(texts))]
        self.props = [set() for _ in texts]
        self.words = [ls.content_words(ls.prop_text(self.unit(v)["segs"])) if v else frozenset() for v in self.version]
        self.alternative = lambda a, b: False


OUTSIDE = {k: r for k, _l, r in ls.subjects_for("r12b6")}


class RunStart(unittest.TestCase):
    """An optional paragraph starts at the sentence the judge opens the subject with (fix of Dec. 26, 2026)."""

    def test_walks_back_over_the_sentences_it_follows(self):
        texts = ["A court generally may not look past the complaint when it rules on a motion to dismiss.",
                 "There is, however, an exception to the general rule.",
                 "A court may rely on documents attached to the motion without converting the motion into one for summary judgment.",
                 "The pleading standard does not require detailed factual allegations."]
        blocks = [[(3, 0), (0, 1), (1, 1), (2, 1)], [(0, 0), (1, 0), (2, 0)], [(0, 2), (1, 2), (2, 2)]]
        st = RunStandard(texts, blocks)
        others = [r for k, r in OUTSIDE.items() if k != "outside"]
        groups, lead = ls.extra_run(st, 2, OUTSIDE["outside"], others, {3}, set(), [3], set())
        self.assertEqual(groups, [0, 1, 2])
        self.assertIsNone(lead)

    def test_does_not_walk_back_over_a_sentence_that_rarely_precedes(self):
        texts = ["Plausibility requires more than a sheer possibility that a defendant has acted unlawfully.",
                 "A court may rely on documents attached to the motion without converting the motion into one for summary judgment."]
        blocks = [[(0, 0), (1, 0)], [(0, 0)], [(0, 0)], [(1, 0)], [(0, 0), (1, 0)], [(0, 0)]]
        st = RunStandard(texts, blocks)
        groups, _lead = ls.extra_run(st, 1, OUTSIDE["outside"], [], set(), set(), [], set())
        self.assertEqual(groups, [1])

    def test_a_statute_named_in_the_text_marks_the_subject(self):
        segs = ["Before the en banc decision, precedent required a causal nexus to remove under ",
                {"lit": "28 U.S.C. \u00a7 1442", "in": 1}, "."]
        self.assertEqual(ls.prop_text(segs).count("1442"), 0)
        rx = dict((k, r) for k, _l, r in ls.subjects_for("remand"))["officer"]
        self.assertTrue(rx.search(ls.subject_text(segs)))

    def test_role_with_quoted_word_leans(self):
        self.assertTrue(ls.dangles("In this \u201cgatekeeping\u201d role, a district court must make certain that an expert employs the same rigor."))
        self.assertTrue(ls.dangles("In this capacity, the court acts as a gatekeeper."))
        self.assertFalse(ls.dangles("The district court acts in a gatekeeping role."))


class RunOn(unittest.TestCase):
    """An optional paragraph runs on into the judge's next paragraph while it stays on the subject (Dec. 26, 2026)."""
    TEXTS = ["The removing party must show that the amount in controversy exceeds $75,000.",
             "When the plaintiff alleges a figure above the threshold, that figure controls if made in good faith.",
             "Louisiana law ordinarily does not allow a plaintiff to plead a specific amount of damages.",
             "A plaintiff is, however, permitted to make a general allegation that the claim exceeds a particular amount.",
             "A notice of removal must be filed within thirty days of service of the petition.",
             "The court considers the claims in the petition as they existed at the time of removal."]

    def rx(self):
        return {k: r for k, _l, r in ls.subjects_for("remand")}["amount"]

    def test_runs_on_into_a_paragraph_on_the_subject(self):
        blocks = [[(0, 0), (1, 0), (2, 1), (3, 1), (4, 1)], [(0, 0), (1, 0), (2, 1), (3, 1), (4, 1)]]
        st = RunStandard(self.TEXTS, blocks, topic="remand")
        groups, _lead = ls.extra_run(st, 0, self.rx(), [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1, 2, 3])     # the timeliness sentence is off the subject: the run ends

    def test_does_not_run_on_into_a_paragraph_off_the_subject(self):
        blocks = [[(0, 0), (1, 0), (5, 1), (2, 1)], [(0, 0), (1, 0), (5, 1), (2, 1)]]
        st = RunStandard(self.TEXTS, blocks, topic="remand")
        groups, _lead = ls.extra_run(st, 0, self.rx(), [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1])

    def test_expletive_it_is_not_uncommon_stands(self):
        self.assertFalse(ls.dangles("It is not uncommon for a court to allow a plaintiff to amend before dismissing the action."))


class SubjectsRound3(unittest.TestCase):
    """Subjects and labels (Dec. 26, 2026)."""

    def test_a_standard_is_not_offered_its_own_subject(self):
        self.assertNotIn("qi", {k for k, _l, _r in ls.subjects_for("qi")})
        self.assertNotIn("amend", {k for k, _l, _r in ls.subjects_for("amend")})
        self.assertIn("qi", {k for k, _l, _r in ls.subjects_for("r12b6")})

    def test_summary_judgment_nonmovant_is_not_matters_outside_the_pleadings(self):
        self.assertEqual(subject_of("The nonmovant must go beyond the pleadings and designate specific facts showing a genuine issue.", "r56"), "nonmovant")
        self.assertNotIn("outside", {k for k, _l, _r in ls.subjects_for("r56")})
        self.assertEqual(subject_of("A court may not consider matters outside the pleadings on a Rule 12(b)(6) motion.", "r12b6"), "outside")

    def test_cafa_and_federal_question(self):
        self.assertEqual(subject_of("The Class Action Fairness Act grants jurisdiction over class actions in which the amount in controversy exceeds $5,000,000.", "remand"), "cafa")
        self.assertEqual(subject_of("Courts can assert federal question jurisdiction when the claim arises under the Constitution, laws, or treaties.", "r12b1"), "fedq")
        self.assertEqual(subject_of("A federal officer may remove a case that ordinary federal question removal would not reach.", "remand"), "officer")

    def test_a_sentence_on_the_runs_subject_is_kept_though_it_names_another(self):
        texts = ["A federal officer may remove a suit brought against the officer in state court.",
                 "The statute permits a federal officer to remove a case even if no federal question is raised in the complaint.",
                 "Federal question jurisdiction exists when the claim arises under federal law."]
        blocks = [[(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)]]
        st = RunStandard(texts, blocks, topic="remand")
        subj = {k: r for k, _l, r in ls.subjects_for("remand")}
        groups, _lead = ls.extra_run(st, 0, subj["officer"], [r for k, r in subj.items() if k != "officer"], set(), set(), [], set())
        self.assertEqual(groups, [0, 1])

    def test_a_sentence_stating_the_same_rule_repeats(self):
        st = FakeStandard([
            (["A federal district court has subject matter jurisdiction over a state claim when the amount in controversy "
              "exceeds $75,000 and there is complete diversity of citizenship between the parties."], {"a"}, {"diversity"}),
            (["For diversity jurisdiction to exist, the amount in controversy must exceed $75,000, exclusive of interests "
              "and costs, and there must be complete diversity between the plaintiff and all defendants."], {"b"}, {"diversity"}),
        ])
        st.together = lambda a, b: 1.0
        self.assertGreaterEqual(ls.jaccard(st.words[0], st.words[1]), ls.SAME_RULE_WORDS)
        self.assertTrue(ls.repeats_draft(st, 1, [0], {"diversity"}))


class CoreRepeats(unittest.TestCase):
    """"Other rules the judge states" leaves out a sentence that restates a draft sentence (Dec. 26, 2026)."""

    def setUp(self):
        self.st = FakeStandard([
            (["When a party makes specific written objections to the report, the district court must undertake a de novo "
              "review of the contested portions of the report. ", {"lit": "28 U.S.C. \u00a7 636(b)(1)(C)"}, "."], {"a"}, ()),
            (["The Court must review de novo the portions of the report to which a party objects. ",
              {"lit": "28 U.S.C. \u00a7 636(b)(1)"}, "."], {"b"}, {"denovo"}),
            (["The Court must review de novo the portions of the report to which a party objects. ",
              {"c": OTHER, "pin": "5"}, "."], {"c"}, {"denovo"}),
        ])
        for u in (b["units"][0] for b in self.st.blocks):
            u["keys"] = [x["c"] for x in u["segs"] if isinstance(x, dict) and "c" in x]

    def test_statute_sections(self):
        self.assertEqual(ls.authorities(self.st, 0), {"28 U.S.C. \u00a7 636"})

    def test_restates_with_the_same_authority(self):
        self.assertTrue(ls.restates_cited(self.st, 1, [0]))

    def test_other_authority_does_not_restate(self):
        self.assertFalse(ls.restates_cited(self.st, 2, [0]))


class Placement(unittest.TestCase):
    """Superseded Rule 702 template sentences and back-referring paragraphs (Dec. 26, 2026)."""

    def test_old_702_only(self):
        texts = ["The court considers whether the theory has been tested and subjected to peer review.",
                 "The proponent must show by a preponderance that the testimony is reliable."]
        st = RunStandard(texts, [[(0, 0), (1, 0)], [(0, 0), (1, 0)], [(1, 0)]], topic="daubert")
        st.blocks[0]["units"][1]["superseded"] = True
        st.blocks[1]["units"][1]["superseded"] = True
        self.assertTrue(ls.old_702_only(st, 0))      # stated only in rulings that quote the old rule
        self.assertFalse(ls.old_702_only(st, 1))     # the third ruling quotes the amended rule

    def test_place_after_keeps_a_back_referring_paragraph_with_the_one_before(self):
        texts = ["Rule 702 provides that a qualified witness may testify in the form of an opinion.",
                 "The current version of Rule 702 reflects the decisions in Daubert and Kumho Tire.",
                 "Second, the court considers whether the testimony is relevant.",
                 "The district court has broad latitude in deciding how to test reliability."]
        st = RunStandard(texts, [[(0, 0), (1, 1), (2, 2), (3, 3)]], topic="daubert")
        paras = [[0], [1], [2], [3]]
        self.assertEqual(ls.place_after(st, paras, 0), 2)
        self.assertEqual(ls.place_after(st, paras, 2), 2)


class Fragments(unittest.TestCase):
    """An optional paragraph does not open on a fragment (Dec. 26, 2026)."""

    def test_case_framing(self):
        self.assertTrue(ls.CASE_FRAME_RE.match("Because plaintiff is a pro se litigant, the Court will apply less stringent standards."))
        self.assertFalse(ls.CASE_FRAME_RE.match("Courts liberally construe the briefs of pro se litigants."))

    def test_meets_that_burden_leans(self):
        self.assertTrue(ls.dangles("If a defendant meets that burden, the plaintiff must prove to a legal certainty that the recovery will not exceed the amount."))
        self.assertFalse(ls.dangles("A defendant meets the burden by showing that the amount in controversy is facially apparent."))

    def test_does_not_lean_on_a_sentence_of_one_ruling(self):
        texts = ["Both of the attached documents are appropriately considered here in this matter.",
                 "This does not mean that a court will invent arguments on behalf of a pro se plaintiff."]
        st = RunStandard(texts, [[(0, 0), (1, 0)], [(1, 0)]])
        rx = {k: r for k, _l, r in ls.subjects_for("r12b6")}["prose"]
        self.assertEqual(ls.extra_run(st, 1, rx, [], set(), set(), [], set()), (None, None))

    def test_a_stripped_sequence_word_still_leans(self):
        texts = ["First, the Court may consider documents attached to the motion that are central to the claim.",
                 "Second, the Court may consider a matter subject to judicial notice under Rule 201."]
        st = RunStandard(texts, [[(0, 0), (1, 0)], [(0, 0), (1, 0)]])
        rx = {k: r for k, _l, r in ls.subjects_for("r12b6")}["notice"]
        groups, _lead = ls.extra_run(st, 1, rx, [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1])


if __name__ == "__main__":
    unittest.main()
