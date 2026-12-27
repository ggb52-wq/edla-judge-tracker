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
        # the rulings, newest first, each its own set of copies, none current: what order() and run_more() read
        self.reps = [b["rid"] for b in self.blocks]
        self.copy = {r: r for r in self.reps}
        self.place = {r: i for i, r in enumerate(self.reps)}
        self.current, self.cur_rids = set(), []
        self.csup = [0 for _ in texts]
        self.joined = {}        # assemble()'s wordings counted together, which order() reads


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


class Placement(unittest.TestCase):
    """Where an optional paragraph goes (round 4, Dec. 26, 2026)."""
    TEXTS = ["A district court may dismiss a complaint that fails to state a claim.",
             "The complaint must state a claim to relief that is plausible on its face.",
             "Federal courts are courts of limited jurisdiction.",
             "The federal officer removal statute reaches suits against persons acting under a federal officer.",
             "A defendant removing under the federal officer statute must show a colorable federal defense.",
             "Otherwise, if matters outside the pleading are presented, the motion is one for summary judgment.",
             "Leave to amend is freely given when justice so requires.",
             "Courts resolve factual disputes in favor of federal jurisdiction under the federal officer removal statute."]

    def st(self, blocks, topic="remand"):
        st = RunStandard(self.TEXTS, blocks, topic=topic)
        st.order = lambda gs: list(dict.fromkeys(gs))
        st.holders = lambda g: []
        return st

    def test_an_option_from_another_form_of_the_section_goes_after_the_draft(self):
        # rulings 0 and 1 hold the draft; rulings 2 and 3 hold the officer paragraph and nothing of the draft
        st = self.st([[(0, 0), (1, 1)], [(0, 0), (1, 1)], [(2, 0), (3, 1), (4, 1)], [(2, 0), (3, 1), (4, 1)]])
        self.assertEqual(ls.option_after(st, [[0], [1]], [3, 4], general=False), 1)

    def test_a_general_rule_that_opens_its_sections_goes_first(self):
        st = self.st([[(0, 0), (1, 1)], [(0, 0), (1, 1)], [(2, 0), (3, 1)], [(2, 0), (3, 1)]])
        self.assertTrue(ls.opens_section(st, 2))
        self.assertEqual(ls.option_after(st, [[0], [1]], [2]), -1)
        self.assertEqual(ls.option_after(st, [[0], [1]], [2], general=False), 1)

    def test_an_option_the_judge_states_first_goes_before_paragraph_one(self):
        st = RunStandard(self.TEXTS, [[(2, 0), (0, 1), (1, 1)], [(2, 0), (0, 1), (1, 1)]])
        st.order = lambda gs: [g for g in (2, 0, 1) if g in gs]
        self.assertEqual(ls.option_after(st, [[0, 1]], [2]), -1)

    def test_a_paragraph_leaning_on_the_draft_comes_first_after_it(self):
        st = self.st([[(0, 0), (6, 1), (5, 2)], [(0, 0), (6, 1), (5, 2)]], topic="r12b6")
        extras = [{"key": "amend", "after": 0, "groups": [6]}, {"key": "outside", "after": 0, "groups": [5]}]
        ls.order_options(st, [[0]], extras)
        self.assertEqual([e["key"] for e in extras], ["outside", "amend"])

    def test_a_cited_sentence_on_a_subject_joins_its_paragraph(self):
        st = self.st([[(0, 0), (1, 1)], [(0, 0), (1, 1)], [(7, 0), (3, 1), (4, 1)], [(7, 0), (3, 1), (4, 1)]])
        extras = [{"key": "officer", "label": "Federal officer removal", "after": 1, "n": 2, "groups": [3, 4]},
                  {"key": "cited", "label": "Authorities the judge cites most", "after": 1, "n": 2, "groups": [7]}]
        st.order = lambda gs: [g for g in (7, 3, 4, 0, 1) if g in gs]
        ls.settle_options(st, [[0], [1]], extras)
        self.assertEqual([(e["key"], e["groups"]) for e in extras], [("officer", [7, 3, 4])])


class RunsRound4(unittest.TestCase):
    """How far an optional paragraph runs (round 4, Dec. 26, 2026)."""

    def test_the_run_takes_a_sentence_the_other_rulings_state(self):
        texts = ["Courts liberally construe the briefs of pro se litigants.",
                 "This does not mean that a court will invent arguments on behalf of a pro se plaintiff.",
                 "Even a liberally construed pro se complaint must set forth facts giving rise to a claim."]
        # the newest ruling (the wording's source) stops after the second sentence; three others go on to the third
        st = RunStandard(texts, [[(0, 0), (1, 0)], [(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)]])
        rx = {k: r for k, _l, r in ls.subjects_for("r12b6")}["prose"]
        groups, _lead = ls.extra_run(st, 0, rx, [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1, 2])

    def test_the_run_goes_on_into_later_paragraphs_on_the_subject(self):
        texts = ["The federal officer removal statute reaches suits against persons acting under a federal officer.",
                 "A defendant removing under section 1442 must show a colorable federal defense.",
                 "The statute reaches a civil action relating to an act under color of federal office.",
                 "To be colorable, a defense under section 1442 need not be clearly sustainable.",
                 "Certainly, if a defense is plausible, it is colorable."]
        blocks = [[(0, 0), (1, 1), (2, 2), (3, 3), (4, 3)], [(0, 0), (1, 1), (2, 2), (3, 3), (4, 3)]]
        st = RunStandard(texts, blocks, topic="remand")
        rx = {k: r for k, _l, r in ls.subjects_for("remand")}["officer"]
        groups, _lead = ls.extra_run(st, 0, rx, [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1, 2, 3, 4])
        self.assertEqual(ls.option_breaks(st, groups), {1, 2, 3})

    def test_a_sentence_of_one_ruling_on_the_subject_stands_in_the_run(self):
        texts = ["The federal officer removal statute reaches suits against persons acting under a federal officer.",
                 "The federal officer removal statute is broadly construed in favor of a federal forum.",
                 "The court must remand a case in which the notice of removal was filed late."]
        st = RunStandard(texts, [[(0, 0), (1, 0), (2, 0)], [(0, 0)]], topic="remand")
        rx = {k: r for k, _l, r in ls.subjects_for("remand")}["officer"]
        groups, _lead = ls.extra_run(st, 0, rx, [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1])


class SubjectsRound4(unittest.TestCase):
    """Subject patterns (round 4, Dec. 26, 2026)."""

    def test_movant_who_carries_the_burden_at_trial(self):
        self.assertEqual(subject_of("If the movant carries the burden of proof at trial, it must come forward with evidence on every element.", "r56"), "trialburden")

    def test_confining_review_to_the_pleadings(self):
        self.assertEqual(subject_of("In resolving a Rule 12(b)(6) motion, the Court must limit itself to the contents of the pleadings, including attachments thereto."), "outside")
        self.assertEqual(subject_of("In evaluating a complaint under Rule 12(b)(6), the district court should confine itself to the pleadings."), "outside")
        self.assertEqual(subject_of("The court may also consider documents attached to either a motion to dismiss or an opposition to that motion."), "outside")
        self.assertIsNone(subject_of("The complaint must contain enough facts to state a claim to relief that is plausible on its face."))

    def test_the_new_york_convention(self):
        self.assertEqual(subject_of("The Convention is an international treaty that provides citizens of signatory countries the right to enforce arbitration agreements.", "arbitration"), "convention")
        self.assertNotIn("convention", {k for k, _l, _r in ls.subjects_for("r12b6")})
        self.assertIsNone(subject_of("There is a strong federal policy favoring arbitration.", "arbitration"))

class OptionWording(unittest.TestCase):
    """The wording an optional paragraph takes: the sentence the judge's current rulings repeat, a sentence on the
    subject alone, a wording two rulings state (round-4 fix 6, Dec. 26, 2026)."""

    def standard(self, texts, blocks, last, current=()):
        st = RunStandard(texts, blocks, topic="remand")
        st.last = list(last)
        st.rsup = list(st.sup)
        st.current = set(current)
        st.recent = set(st.reps)
        return st

    def test_the_sentence_the_current_rulings_repeat_goes_first(self):
        texts = ["In resolving a motion to dismiss, the Court must limit itself to the contents of the pleadings.",
                 "In resolving a motion to dismiss, the Court is generally limited to the contents of the pleadings."]
        blocks = [[(0, 0)], [(1, 0)], [(1, 0)], [(1, 0)]]
        st = self.standard(texts, blocks, ["2026-12-01", "2025-03-01"], current={"r1", "r2", "r3"})
        self.assertEqual(ls.option_classes(st, [0, 1], 1), [[1], [0]])
        st.current = set()
        st.recent = set()
        self.assertEqual(ls.option_classes(st, [0, 1], 1), [[0], [1]])     # no pool to count: the newest first

    def test_a_sentence_on_another_subject_offered_gives_way(self):
        texts = ["For diversity jurisdiction to exist, the amount in controversy must exceed $75,000, and there must be complete diversity between plaintiffs and defendants.",
                 "Having a plaintiff and a defendant who are citizens of the same state ordinarily destroys complete diversity."]
        blocks = [[(0, 0)], [(0, 0)], [(0, 0)], [(1, 0)], [(1, 0)]]
        st = self.standard(texts, blocks, ["2026-12-01", "2026-06-01"], current={"r0", "r1", "r2", "r3", "r4"})
        amount = dict((k, r) for k, _l, r in ls.subjects_for("remand"))["amount"]
        self.assertTrue(amount.search(texts[0]))
        self.assertEqual(ls.option_classes(st, [0, 1], 1, [amount]), [[1], [0]])
        self.assertEqual(ls.option_classes(st, [0, 1], 1), [[0], [1]])

    def test_a_wording_two_rulings_state_before_a_newer_one(self):
        texts = ["Courts apply less stringent standards to parties proceeding pro se than to parties represented by counsel.",
                 "The Court applies less stringent standards to pro se litigants than to parties represented by counsel."]
        blocks = [[(0, 0)], [(1, 0)], [(1, 0)]]
        st = self.standard(texts, blocks, ["2026-12-01", "2025-03-01"])
        st.alternative = lambda a, b: True
        self.assertEqual(ls.option_classes(st, [0, 1], 1), [[1, 0]])

class OptionConnective(unittest.TestCase):
    """An optional paragraph's first sentence keeps its connective when the draft paragraph it follows ends on the
    sentence before it in its source (round-4 fix 7, Dec. 26, 2026: Judge Brown's "However, 'where the movant bears
    the burden of proof at trial ...'")."""

    def test_kept_after_the_sentence_it_follows(self):
        texts = ["Moreover, the nonmoving party may not rest upon mere allegations or denials in its pleadings.",
                 "However, where the movant bears the burden of proof at trial, the movant must establish every essential element.",
                 "Hearsay evidence that cannot be presented in an admissible form may not be considered."]
        blocks = [[(0, 0), (1, 0)], [(2, 0), (1, 0)], [(2, 0), (1, 0)]]
        st = RunStandard(texts, blocks, topic="r56")
        self.assertEqual(st.before_in_source(1), 0)
        self.assertEqual(ls.strips(st, [1], 0), [False])
        self.assertEqual(ls.strips(st, [1]), [True])           # before the first paragraph, or after another
        self.assertEqual(ls.strips(st, [1], 2), [True])

    def test_closing_word(self):
        self.assertTrue(ls.CLOSING_WORD_RE.match("Finally, \u201c[a] document filed pro se is to be liberally construed.\u201d"))
        self.assertFalse(ls.CLOSING_WORD_RE.match("However, where the movant bears the burden of proof at trial"))

class PartySubjects(unittest.TestCase):
    """A draft sentence on pro se filings that a current ruling for a party with counsel leaves out goes to the
    optional paragraph on pro se pleadings (round-4 fix 8, Dec. 26, 2026: Judge Morgan's rulings on reports and
    recommendations)."""

    def standard(self, blocks):
        texts = ["A district court may adopt those portions of the recommendation to which no specific objection is made.",
                 "However, a document filed pro se, including an objection to a report and recommendation, is to be liberally construed.",
                 "The Court may then accept, reject, or modify the recommended disposition."]
        st = RunStandard(texts, blocks, topic="rrreview")
        st.cur_rids = list(st.reps)
        st.current = set(st.cur_rids)
        return st

    def test_left_out_by_a_ruling_with_nothing_on_pro_se(self):
        st = self.standard([[(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)], [(0, 0), (2, 0)]])
        self.assertEqual(ls.party_subject_sentences(st, [0, 1, 2]), {1})

    def test_stays_when_every_current_ruling_speaks_to_pro_se(self):
        st = self.standard([[(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)]])
        self.assertEqual(ls.party_subject_sentences(st, [0, 1, 2]), set())

    def test_a_subject_of_the_law_is_not_a_party_subject(self):
        self.assertNotIn("outside", ls.PARTY_SUBJECTS)
        self.assertIn("prose", ls.PARTY_SUBJECTS)


if __name__ == "__main__":
    unittest.main()


def cited_unit(text, key, para=0):
    segs = [text + " ", {"c": key, "pin": "1"}, "."]
    t = ls.prop_text(segs)
    return {"text": text, "page": 1, "para": para, "segs": segs, "keys": [key], "rec": False, "amb": False,
            "specific": False, "sh": ls.shingles(t), "words": len(ls.WORD_RE.findall(t.lower())), "block": False}


BURDEN = "The party seeking to invoke the power of the court bears the burden of proving that personal jurisdiction exists."
PRIMA = "When the court rules without an evidentiary hearing, the plaintiff need only make a prima facie showing of jurisdiction."
TRUE = ("Uncontroverted allegations in the complaint must be taken as true, and conflicts between the facts in the parties\u2019 "
        "affidavits are resolved in the plaintiff\u2019s favor.")
TWO_A = ("A federal court may exercise personal jurisdiction over a nonresident defendant if the forum state\u2019s long-arm "
         "statute confers personal jurisdiction over that defendant and the exercise of personal jurisdiction comports with "
         "the Due Process Clause.")
TWO_B = "Louisiana\u2019s long-arm statute reaches to the extent the Fourteenth Amendment allows."


def r12b2_blocks(newest, older):
    """Three rulings sharing the draft's three sentences; the newest adds a rule in its own words at the end, the
    second in other words at the start (another place of the section, so the two wordings do not join the draft)."""
    def blk(rid, date, extra, first=False):
        units = [cited_unit(BURDEN, "1 F.3d 1"), cited_unit(PRIMA, "2 F.3d 2"), cited_unit(TRUE, "3 F.3d 3")]
        more = [cited_unit(t, k) for t, k in extra]
        units = more + units if first else units + more
        return {"rid": rid, "date": date, "topic": "r12b2", "units": units}
    return [blk("2:26-cv-00001|10", "2026-09-01", newest), blk("2:26-cv-00002|10", "2026-06-01", older, first=True),
            blk("2:25-cv-00003|10", "2025-06-01", [])]


class CoreRules(unittest.TestCase):
    def test_a_rule_stated_in_other_words_in_each_ruling_is_offered(self):
        blocks = r12b2_blocks([(TWO_A, "587 F.3d 753")], [(TWO_B, "248 F.3d 1205")])
        st = ls.Standard("r12b2", blocks)
        paras, extras, *_ = ls.assemble(st)
        core = [e for e in extras if e["key"] == "core"]
        self.assertEqual(len(core), 1)
        g = core[0]["groups"][0]
        self.assertEqual(st.props[g], {"twostep"})
        self.assertEqual(st.sup[g], 1)
        # the wordings stand in one ruling each: the version's newest, the first ruling's
        self.assertEqual(g, blocks[0]["units"][3]["g"])

    def test_a_rule_of_one_ruling_is_not_offered(self):
        blocks = r12b2_blocks([(TWO_A, "587 F.3d 753")], [])
        st = ls.Standard("r12b2", blocks)
        _paras, extras, *_ = ls.assemble(st)
        self.assertFalse([e for e in extras if e["key"] == "core"])

    def test_a_sentence_of_one_ruling_needs_its_authority_and_no_list(self):
        self.assertTrue(ls.CORE_LIST_RE.search("The fourth requirement is that the party must have been diligent."))
        self.assertTrue(ls.CORE_LIST_RE.search("A valid clause requires the court to adjust its analysis in three ways."))
        self.assertFalse(ls.CORE_LIST_RE.search("A court may consider three factors in deciding the motion."))


LITTLE = "The nonmovant cannot defeat summary judgment with conclusory allegations, unsubstantiated assertions, or only a scintilla of evidence."
DOUBT = "This burden is not met by some metaphysical doubt as to the material facts or by conclusory allegations."


class RepeatsByAuthority(unittest.TestCase):
    def standard(self, key):
        blocks = [{"rid": "2:26-cv-0000%d|10" % i, "date": "2026-0%d-01" % (9 - i), "topic": "r56",
                   "units": [cited_unit(LITTLE, "37 F.3d 1069")] + ([cited_unit(DOUBT, key)] if i == 2 else [])}
                  for i in range(1, 4)]
        st = ls.Standard("r56", blocks)
        return st, blocks[0]["units"][0]["g"], blocks[1]["units"][1]["g"]

    def test_rules_the_draft_states_with_its_authority_repeat(self):
        st, a, b = self.standard("37 F.3d 1069")
        self.assertLess(ls.jaccard(st.words[a], st.words[b]), ls.SAME_RULE_WORDS)
        self.assertTrue(st.props[a] & st.props[b])
        self.assertTrue(ls.repeats_draft(st, b, [a], st.props[a] | st.props[b]))
        # a rule the draft does not state keeps the sentence
        self.assertFalse(ls.repeats_draft(st, b, [a], set(st.props[a])))

    def test_another_authority_does_not_repeat(self):
        st, a, b = self.standard("288 F.3d 721")
        self.assertFalse(ls.repeats_draft(st, b, [a], st.props[a] | st.props[b]))


KUMHO_A = ("The Supreme Court extended Daubert to experts who testify from technical knowledge, noting that the gatekeeping "
           "requirement \u201cis to make certain that an expert, whether basing testimony upon professional studies or "
           "personal experience, employs in the courtroom the same level of intellectual rigor that characterizes the "
           "practice of an expert in the relevant field.\u201d")
KUMHO_B = ("In sum, the district court must ensure \u201cthat an expert, whether basing testimony upon professional studies or "
           "personal experiences, employs in the courtroom the same level of intellectual rigor that characterizes the "
           "practice of an expert in the relevant field.\u201d")
OTHER_Q = ("The court must ensure \u201cthat any and all scientific testimony or evidence admitted is not only relevant, but "
           "reliable, and that the expert has applied the method to the facts.\u201d")


class SameQuote(unittest.TestCase):
    def standard(self, second, key="526 U.S. 137"):
        blocks = [{"rid": "2:26-cv-0000%d|10" % i, "date": "2026-0%d-01" % (9 - i), "topic": "daubert",
                   "units": [cited_unit(KUMHO_A, "526 U.S. 137"), cited_unit(BURDEN, "1 F.3d 1"), cited_unit(second, key)]}
                  for i in range(1, 4)]
        st = ls.Standard("daubert", blocks)
        return st, [u["g"] for u in blocks[0]["units"]]

    def test_the_same_passage_quoted_twice_is_drafted_once(self):
        st, (a, _m, b) = self.standard(KUMHO_B)
        self.assertTrue(ls.same_quote(st, a, b))
        out = [g for p in ls.assemble(st)[0] for g in p]
        self.assertIn(a, out)                 # the first in the judge's order stays
        self.assertNotIn(b, out)

    def test_another_passage_or_authority_is_not_the_same_quotation(self):
        st, (a, _m, b) = self.standard(OTHER_Q)
        self.assertFalse(ls.same_quote(st, a, b))
        st, (a, _m, b) = self.standard(KUMHO_B, key="509 U.S. 579")
        self.assertFalse(ls.same_quote(st, a, b))


class RunsRound5(unittest.TestCase):
    """Where an optional paragraph starts and ends (round 5, Dec. 26, 2026)."""
    AMOUNT = ["The removing defendant's burden of showing the amount in controversy depends on what the complaint alleges.",
              "Thus, the plaintiff remains the master of the complaint.",
              "Louisiana law ordinarily does not allow a plaintiff to plead a specific amount of damages.",
              "The defendant must then prove the amount in controversy by a preponderance of the evidence.",
              "The removal statute is strictly construed."]

    def rx(self, key="amount", topic="remand"):
        return {k: r for k, _l, r in ls.subjects_for(topic)}[key]

    def test_the_sentence_the_same_rulings_hold_right_before_joins(self):
        texts = ["The burden then shifts to the party opposing the motion to identify specific evidence in the record.",
                 "Speculative theories cannot defeat a motion for summary judgment.",
                 "The movant has the initial burden."]
        st = RunStandard(texts, [[(2, 0), (0, 0), (1, 0)], [(2, 0), (0, 0), (1, 0)], [(2, 0), (0, 0), (1, 0)]], topic="r56")
        st.props[0] = st.props[1] = {"specific"}    # a rule the subject's sentences state, in the same rulings
        groups, _lead = ls.extra_run(st, 1, self.rx("nonmovant", "r56"), [], {2}, set(), [2], set())
        self.assertEqual(groups, [0, 1])
        st = RunStandard(texts, [[(2, 0), (0, 0), (1, 0)], [(2, 0), (0, 0), (1, 0)], [(2, 0), (0, 0), (1, 0)]], topic="r56")
        st.props[0], st.props[1] = {"policy"}, {"specific"}     # a rule of its own stays for "Other rules the judge states"
        groups, _lead = ls.extra_run(st, 1, self.rx("nonmovant", "r56"), [], {2}, set(), [2], set())
        self.assertEqual(groups, [1])

    def test_a_sentence_other_rulings_hold_elsewhere_does_not_join(self):
        texts = ["The burden then shifts to the party opposing the motion to identify specific evidence in the record.",
                 "Speculative theories cannot defeat a motion for summary judgment.",
                 "The movant has the initial burden."]
        st = RunStandard(texts, [[(2, 0), (0, 0), (1, 0)], [(1, 0)], [(1, 0)], [(0, 0), (2, 0)], [(0, 0), (2, 0)]], topic="r56")
        st.props[0] = st.props[1] = {"specific"}
        groups, _lead = ls.extra_run(st, 1, self.rx("nonmovant", "r56"), [], {2}, set(), [2], set())
        self.assertEqual(groups, [1])

    def test_the_walk_back_crosses_into_the_paragraph_before_on_the_subject(self):
        blocks = [[(4, 0), (0, 1), (1, 1), (2, 2), (3, 2)], [(4, 0), (0, 1), (1, 1), (2, 2), (3, 2)]]
        st = RunStandard(self.AMOUNT, blocks, topic="remand")
        groups, _lead = ls.extra_run(st, 2, self.rx(), [], {4}, set(), [4], set())
        self.assertEqual(groups, [0, 1, 2, 3])
        self.assertEqual(ls.option_breaks(st, groups), {2})

    def test_the_walk_back_does_not_cross_into_a_paragraph_off_the_subject(self):
        texts = list(self.AMOUNT)
        texts[0] = "A defendant may remove a civil action over which the district courts have original jurisdiction."
        blocks = [[(0, 1), (1, 1), (2, 2), (3, 2)], [(0, 1), (1, 1), (2, 2), (3, 2)]]
        st = RunStandard(texts, blocks, topic="remand")
        groups, _lead = ls.extra_run(st, 2, self.rx(), [], set(), set(), [], set())
        self.assertEqual(groups, [2, 3])

    def test_finally_at_the_start_of_the_judges_paragraph_does_not_drop_it(self):
        texts = ["The burden then shifts to the nonmoving party.",
                 "Finally, a party is not entitled to summary judgment simply because the motion is unopposed.",
                 "Rather, the moving party must still show that no material fact is in dispute."]
        st = RunStandard(texts, [[(0, 0), (1, 1), (2, 1)], [(0, 0), (1, 1), (2, 1)]], topic="r56")
        groups, lead = ls.extra_run(st, 1, self.rx("unopposed", "r56"), [], {0}, set(), [0], set())
        self.assertEqual(groups, [1, 2])
        self.assertIsNone(lead)
        # inside a paragraph the sequence word still leans on the item before it
        st = RunStandard(texts, [[(0, 0), (1, 0), (2, 0)], [(1, 0), (2, 0)]], topic="r56")
        st.sup[0] = 1
        self.assertEqual(ls.extra_run(st, 1, self.rx("unopposed", "r56"), [], set(), set(), [], set()), (None, None))

    def test_the_run_goes_on_through_a_sentence_the_same_rulings_hold(self):
        texts = ["A court may not look beyond the pleadings on a motion to dismiss.",
                 "If the court considers matters outside the pleadings, the motion must be converted into a motion for summary judgment.",
                 "If conversion to summary judgment is appropriate, the court must notify the parties.",
                 "A notice of removal must be filed within thirty days of service."]
        blocks = [[(0, 0), (1, 1), (2, 1), (3, 1)], [(0, 0), (1, 1), (2, 1), (3, 1)]]
        st = RunStandard(texts, blocks)
        groups, _lead = ls.extra_run(st, 0, OUTSIDE["outside"], [], set(), set(), [], set())
        self.assertEqual(groups, [0, 1, 2])     # the removal sentence shares no words with the run: it ends there

    def test_movant_who_also_carries_the_burden_at_trial(self):
        self.assertEqual(subject_of("When the movant also carries the burden of proof at trial, its burden is even higher.", "r56"), "trialburden")


class SubjectRepeats(unittest.TestCase):
    """A sentence that adds the subject's own rule to a rule the draft states is not a repeat (round 5)."""
    TEXTS = ["The removing party bears the burden of demonstrating that federal jurisdiction exists.",
             "On a motion to remand, the removing party bears the burden of establishing the citizenship of the parties to show complete diversity.",
             "The removing party bears the burden of showing that federal jurisdiction exists and that removal was proper."]

    def test_a_sentence_on_the_subject_does_not_repeat_the_general_rule(self):
        st = RunStandard(self.TEXTS, [[(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (2, 0)]], topic="remand")
        st.props[0], st.props[1], st.props[2] = {"burden"}, {"burden", "diversity"}, {"burden"}
        rx = {k: r for k, _l, r in ls.subjects_for("remand")}["diversity"]
        covered = {"burden", "diversity"}
        self.assertTrue(ls.repeats_draft(st, 1, [0], covered))            # read without its subject, the rule again
        self.assertFalse(ls.repeats_draft(st, 1, [0], covered, rx))       # on diversity, beside a general sentence
        self.assertTrue(ls.repeats_draft(st, 2, [0], covered, rx))        # a general sentence still repeats

    def test_a_sentence_that_leans_on_the_paragraphs_sentence_carries_its_subject(self):
        texts = ["Summary judgment is proper when the moving party shows that no material fact is in dispute.",
                 "A party is not entitled to summary judgment simply because the motion is unopposed.",
                 "Rather, its burden stays the same: the moving party must show that no material fact is in dispute."]
        st = RunStandard(texts, [[(0, 0), (1, 1), (2, 1)], [(0, 0), (1, 1), (2, 1)]], topic="r56")
        st.props[0] = st.props[2] = {"rule"}
        rx = {k: r for k, _l, r in ls.subjects_for("r56")}["unopposed"]
        self.assertTrue(ls.repeats_draft(st, 2, [0], {"rule"}))
        groups, _lead = ls.extra_run(st, 1, rx, [], {0}, set(), [0], {"rule"})
        self.assertEqual(groups, [1, 2])


class ParagraphBefore(unittest.TestCase):
    def test_a_statute_item_does_not_open_the_paragraph(self):
        texts = ["(g) Where the action removable under section 1442(a) seeks testimony, the notice is due in 30 days.",
                 "Section 1442(a)(1) is a pure jurisdictional statute.",
                 "The removal statute is strictly construed."]
        st = RunStandard(texts, [[(2, 0), (0, 1), (1, 2)], [(2, 0), (0, 1), (1, 2)]], topic="remand")
        rx = {k: r for k, _l, r in ls.subjects_for("remand")}["officer"]
        groups, _lead = ls.extra_run(st, 1, rx, [], {2}, set(), [2], set())
        self.assertEqual(groups, [1])


# ---- Round 6: alternative sections (alt_paragraph(), alt_current(), states_standard())

def plain_unit(text, para=0, keys=()):
    segs = [text]
    t = ls.prop_text(segs)
    return {"text": text, "page": 1, "para": para, "segs": segs, "keys": list(keys), "rec": False, "amb": False,
            "specific": False, "sh": ls.shingles(t), "words": len(ls.WORD_RE.findall(t.lower())), "block": False}


def plain_block(rid, date, texts, topic="remand", paras=None, keys=None):
    paras = paras or [0] * len(texts)
    keys = keys or [()] * len(texts)
    return {"rid": rid, "date": date, "topic": topic, "units": [plain_unit(t, p, k) for t, p, k in zip(texts, paras, keys)]}


RX = ["Removal statutes are construed against removal and doubts are resolved toward remand to state court.",
      "A federal district court must remand whenever it appears that subject matter jurisdiction is lacking.",
      "Jurisdiction is measured by the pleadings on file when the notice of removal was filed in that court."]
RY = ["Federal courts possess only the power that Congress has conferred by statute and the Constitution.",
      "Any civil action within the original jurisdiction of district courts may be taken to federal court.",
      "The party invoking removal jurisdiction carries the burden of establishing that jurisdiction exists."]


def two_versions(old_year, paras=None):
    """Four rulings of 2026 state version RY (the draft) and two older rulings state version RX."""
    blocks = [plain_block(f"2:26-cv-0000{i}|1", f"2026-0{10 - i}-01", RY, paras=paras) for i in (1, 2, 3, 4)]
    blocks += [plain_block(f"2:22-cv-0000{i}|1", f"{old_year}-0{i}-03", RX) for i in (8, 7)]
    return blocks


class AlternativeSections(unittest.TestCase):
    def alt(self, st):
        paras, extras, *_ = ls.assemble(st)
        return paras, [e for e in extras if e["key"] == "alt"], extras

    def test_the_alternative_section_goes_after_the_last_paragraph(self):
        st = ls.Standard("remand", two_versions(2025, paras=[0, 0, 1]))
        paras, alt, extras = self.alt(st)
        self.assertEqual(len(paras), 2)
        self.assertEqual(len(alt), 1)
        self.assertEqual(alt[0]["label"], ls.ALT_LABEL)
        self.assertEqual(alt[0]["after"], len(paras) - 1)
        self.assertIs(extras[-1], alt[0])

    def test_a_second_version_the_judge_stopped_using_is_not_offered(self):
        st = ls.Standard("remand", two_versions(2022))
        self.assertIsNotNone(st.alt_template)
        self.assertFalse(ls.alt_current(st, st.alt_template))
        self.assertEqual(self.alt(st)[1], [])
        st = ls.Standard("remand", two_versions(2024))
        self.assertTrue(ls.alt_current(st, st.alt_template))
        self.assertEqual(len(self.alt(st)[1]), 1)

    RECON = ["A motion to reconsider an interlocutory order is governed by Rule 54(b) of the Federal Rules.",
             "The district court may revise an interlocutory order at any time before it enters final judgment."]
    SERVICE = ["Service of the summons must be completed within ninety days after the complaint is filed in the district court.",
               "A district court extends the time for service when the serving party establishes good cause for the delay."]

    def one_ruling(self, keys_new=None, keys_old=None):
        return ls.Standard("recon", [
            plain_block("2:26-cv-00001|9", "2026-10-01", self.RECON, topic="recon", keys=keys_new),
            plain_block("2:25-cv-00002|9", "2025-10-01", self.SERVICE, topic="recon", keys=keys_old)])

    def test_a_section_that_does_not_state_the_standard_is_not_offered(self):
        st = self.one_ruling()
        self.assertFalse(any(st.props[u["g"]] for u in st.blocks[1]["units"]))
        self.assertFalse(ls.states_standard(st, "2:25-cv-00002|9"))
        paras, alt, _extras = self.alt(st)
        self.assertEqual([st.unit(st.version[g])["text"] for p in paras for g in p], self.RECON)
        self.assertEqual(alt, [])

    def test_a_section_citing_an_authority_of_another_ruling_is_offered(self):
        st = self.one_ruling(keys_new=[("1 F.3d 1",), ()], keys_old=[(), ("1 F.3d 1",)])
        self.assertTrue(ls.states_standard(st, "2:25-cv-00002|9"))
        _paras, alt, _extras = self.alt(st)
        self.assertEqual(len(alt), 1)
        self.assertEqual(alt[0]["label"], ls.ONE_ALT_LABEL)
        self.assertEqual([st.unit(st.version[g])["text"] for g in alt[0]["groups"]], self.SERVICE)


class AlternativeSectionContents(unittest.TestCase):
    """Round 6, fix 3: what an alternative section holds."""

    A = ["A sentence on the first prong of the inquiry that the draft does not state at all.",
         "The plaintiff carries the additional burden on the second prong of the inquiry.",
         "The touchstone of this inquiry is the objective reasonableness of the conduct.",
         "A sentence on a wholly different matter that the draft does not state either."]

    def test_a_sentence_the_next_one_leans_on_is_kept(self):
        full, kept = [10, 11, 12, 13], [10, 12, 13]
        texts = dict(zip(full, self.A))

        class View:
            version = {g: (0, g) for g in full}

            def unit(self, v):
                return {"segs": [texts[v[1]]]}
        before = lambda g: full[full.index(g) - 1] if full.index(g) else None  # noqa: E731
        self.assertEqual(ls.lean_back(View(), full, kept, before), full)
        # a sentence that does not lean leaves the one before it out
        self.assertEqual(ls.lean_back(View(), full, [10, 13], before), [10, 13])
        # a sentence in another paragraph is not the one before it
        self.assertEqual(ls.lean_back(View(), full, kept, lambda g: None), kept)

    Z = ["Federal courts hold only the power that the Constitution and Congress have conferred upon them.",
         "The party who invokes removal jurisdiction bears the burden of establishing that jurisdiction exists.",
         "Any civil action within the original jurisdiction of the district courts may be taken to federal court.",
         "A notice of removal must be filed within thirty days after receipt of the initial pleading.",
         "Removal is a statutory privilege that a defendant may waive by its conduct in the state court."]

    def other_version(self, texts):
        blocks = [plain_block(f"2:26-cv-0000{i}|1", f"2026-0{10 - i}-01", RY) for i in (1, 2, 3, 4)]
        blocks += [plain_block(f"2:25-cv-0000{i}|1", f"2025-0{i}-03", texts) for i in (8, 7)]
        st = ls.Standard("remand", blocks)
        paras, extras, *_ = ls.assemble(st)
        alt = [e for e in extras if e["key"] == "alt"]
        return paras, [[e["view"].unit(e["view"].version[g])["text"] for g in e["groups"]] for e in alt]

    def test_less_than_half_left_offers_the_version_whole(self):
        # of the other version's five sentences the draft states two (one in other words) and "Other rules the judge
        # states" holds a third: two of five are left, so the version is offered whole, in its own order
        _paras, alt = self.other_version(self.Z)
        self.assertEqual(alt, [self.Z])

    def test_half_or_more_left_offers_what_is_left(self):
        _paras, alt = self.other_version(self.Z[:1] + self.Z[2:])
        self.assertEqual(alt, [[self.Z[0], self.Z[4]]])

    def test_a_fragment_is_not_taken_back(self):
        self.assertTrue(ls.ALT_FRAGMENT_RE.match("n.l (5th Cir. 2004)."))
        self.assertFalse(ls.ALT_FRAGMENT_RE.match("“[A] court should compel arbitration.”"))
        self.assertTrue(ls.ALT_GLUED_RE.search("District courts have wide discretion under Rules 401 and 402.36 A district court’s ruling is reviewed."))
        self.assertFalse(ls.ALT_GLUED_RE.search("The amount in controversy must exceed $75,000. A court looks to the petition."))

    def test_a_section_for_a_special_ground_is_no_alternative(self):
        officer = ["Section 1442(a)(1) permits a federal officer to remove a suit brought against the officer in state court.",
                   "The federal officer removal statute is construed broadly in favor of a federal forum for the officer."]
        general = ["A defendant may remove a civil action of which the district courts have original jurisdiction.",
                   "An untimely notice of removal is a procedural defect that requires remand to the state court."]
        blocks = [plain_block("2:26-cv-00011|1", "2026-12-01", officer), plain_block("2:26-cv-00012|1", "2026-11-01", general)]
        blocks += [plain_block(f"2:26-cv-0000{i}|1", f"2026-0{10 - i}-01", RY) for i in (1, 2, 3, 4)]
        st = ls.Standard("remand", blocks)
        self.assertTrue(ls.special_section(st, "2:26-cv-00011|1"))
        self.assertFalse(ls.special_section(st, "2:26-cv-00012|1"))
        _paras, extras, *_ = ls.assemble(st)
        alt = [e for e in extras if e["key"] == "alt"]
        self.assertEqual(len(alt), 1)
        self.assertEqual(alt[0]["label"], ls.ONE_ALT_LABEL)
        self.assertEqual([st.unit(st.version[g])["text"] for g in alt[0]["groups"]], general)


class ThinNewestSection(unittest.TestCase):
    """Round 6, reading: a newest section of a sentence or two gives way to the next ruling's section."""

    THIN = ["Any ambiguities are construed against removal because the removal statute is strictly construed in favor of remand."]
    GENERAL = ["A defendant may remove a civil action of which the district courts have original jurisdiction.",
               "A motion to remand on the basis of a procedural defect must be made within thirty days of removal.",
               "A federal court may not exercise supplemental jurisdiction over a claim that was never removed."]

    def alt(self, newest, second=None):
        blocks = [plain_block("2:26-cv-00011|1", "2026-12-01", newest)]
        if second:
            blocks.append(plain_block("2:26-cv-00012|1", "2026-11-01", second))
        blocks += [plain_block(f"2:26-cv-0000{i}|1", f"2026-0{10 - i}-01", RY) for i in (1, 2, 3, 4)]
        st = ls.Standard("remand", blocks)
        _paras, extras, *_ = ls.assemble(st)
        return st, [[st.unit(st.version[g])["text"] for g in e["groups"]] for e in extras if e["key"] == "alt"]

    def test_a_thin_newest_section_gives_way_to_the_next_rulings(self):
        # Judge Guidry's ruling of Mar. 27, 2026 (two usable sentences on arbitration) had hidden the section of Jan. 30
        st, alt = self.alt(self.THIN, self.GENERAL)
        self.assertTrue(ls.states_standard(st, "2:26-cv-00011|1"))
        self.assertTrue(ls.states_standard(st, "2:26-cv-00012|1"))
        self.assertLess(len(ls.section_groups(st, "2:26-cv-00011|1")), ls.THIN_SECTION)
        self.assertEqual(alt, [self.GENERAL])

    def test_a_newest_section_of_three_sentences_stays(self):
        st, alt = self.alt(self.GENERAL, self.THIN + ["Removal jurisdiction is determined as of the time the case was removed."])
        self.assertEqual(alt, [self.GENERAL])

    def test_a_thin_newest_section_with_no_other_section_after_it_is_as_before(self):
        # the next ruling is of the version the draft follows: one sentence is no alternative section
        _st, alt = self.alt(self.THIN)
        self.assertEqual(alt, [])


class LeadSentences(unittest.TestCase):
    """Round 6, fix 4: optional paragraphs that lean on a sentence they do not hold."""

    K = "Federal courts are courts of limited jurisdiction and possess only the power that Congress confers."
    W = ("While federal courts must presume that a suit lies outside this limited jurisdiction, they resolve factual "
         "disputes in favor of the federal forum under the federal officer removal statute.")
    O = "The federal officer removal statute is construed broadly in favor of a federal forum for the officer."

    def standard(self, last=None):
        texts = [self.K, self.W, self.O]
        blocks = [plain_block("2:26-cv-00021|1", "2026-10-01", texts), plain_block("2:26-cv-00022|1", "2026-09-01", texts),
                  plain_block("2:25-cv-00023|1", "2025-09-01", last or texts)]
        st = ls.Standard("remand", blocks)
        return st, blocks[0]["units"][0]["g"], blocks[0]["units"][1]["g"]

    def test_the_paragraph_takes_the_sentence_its_first_sentence_points_to(self):
        st, k, w = self.standard()
        self.assertEqual(ls.lead_sentence(st, {"groups": [w]}, [], {k}), k)
        # a sentence no other optional paragraph holds, or one the draft states, is left to the walk back
        self.assertIsNone(ls.lead_sentence(st, {"groups": [w]}, [], set()))
        self.assertIsNone(ls.lead_sentence(st, {"groups": [w]}, [k], {k}))

    def test_not_when_a_ruling_states_the_first_sentence_without_it(self):
        st, k, w = self.standard(last=[self.W, self.O])
        self.assertIsNone(ls.lead_sentence(st, {"groups": [w]}, [], {k}))

    def test_not_when_the_first_sentence_does_not_point_to_its_words(self):
        st, k, _w = self.standard()
        o = st.blocks[0]["units"][2]["g"]
        self.assertFalse(any(ls.content_words(m.group(1)) <= st.words[k] and ls.content_words(m.group(1))
                             for m in ls.LEAD_REF_RE.finditer(self.O)))
        self.assertIsNone(ls.lead_sentence(st, {"groups": [o]}, [], {k}))

    def test_half_of_the_rulings_hold_the_paragraph_before(self):
        P = "In an earlier decision the Fifth Circuit summarized the framework for the amount in controversy."
        Q = "The removing defendant bears the burden of proving that the amount in controversy exceeds $75,000."
        Q2 = "A party who removes must prove by a preponderance that more than $75,000 is at stake in the suit."
        F = "Post-removal affidavits may be considered only when the jurisdictional amount was ambiguous at removal."
        blocks = [plain_block("2:26-cv-00031|1", "2026-10-01", [P, Q, F], paras=[0, 0, 1]),
                  plain_block("2:26-cv-00032|1", "2026-09-01", [P, Q, F], paras=[0, 0, 1]),
                  plain_block("2:25-cv-00033|1", "2025-09-01", [Q2, F], paras=[0, 1]),
                  plain_block("2:25-cv-00034|1", "2025-08-01", [F])]
        st = ls.Standard("remand", blocks)
        q, f = blocks[0]["units"][1]["g"], blocks[0]["units"][2]["g"]
        self.assertFalse(ls.stands_before(st, q, f))
        self.assertTrue(ls.stands_before(st, q, f, share=ls.LEAD_SHARE))

    D = ["Federal courts are courts of limited jurisdiction and possess only the power that Congress confers.",
         "The party asserting jurisdiction bears the burden of proof on a Rule 12(b)(1) motion to dismiss.",
         "A court may dismiss for lack of subject matter jurisdiction on the complaint alone or on the record."]
    L = "A facial attack challenges only the sufficiency of the jurisdictional allegations of the complaint."
    S = "In the case of a facial attack, the court accepts the allegations of the complaint as true."

    def attack(self, lead):
        def blk(rid, date, more):
            return {"rid": rid, "date": date, "topic": "r12b1",
                    "units": [cited_unit(t, f"{i + 1} F.3d {i + 1}") for i, t in enumerate(self.D)] + more}
        blocks = [blk("2:26-cv-00041|1", "2026-10-01", [lead, cited_unit(self.S, "9 F.3d 9", para=1)]),
                  blk("2:26-cv-00042|1", "2026-09-01", [cited_unit(self.S, "9 F.3d 9", para=1)]),
                  blk("2:26-cv-00043|1", "2026-08-01", []), blk("2:26-cv-00044|1", "2026-07-01", []),
                  blk("2:26-cv-00045|1", "2026-06-01", [])]
        st = ls.Standard("r12b1", blocks)
        _paras, extras, *_ = ls.assemble(st)
        return [[st.unit(st.version[g])["text"] for g in e["groups"]] for e in extras if e["key"] == "attack"]

    def test_a_cited_sentence_of_one_ruling_on_the_subject_stands_before_the_run(self):
        self.assertEqual(self.attack(cited_unit(self.L, "8 F.3d 8", para=1)), [[self.L, self.S]])

    def test_an_uncited_sentence_of_one_ruling_does_not(self):
        self.assertEqual(self.attack(plain_unit(self.L, para=1)), [[self.S]])


class DashSlip(unittest.TestCase):
    def test_a_letter_for_a_dash(self):
        self.assertTrue(ls.dash_slip("by setting forth the facts in controversy B preferably in the removal petition, but "
                                     "sometimes by affidavit B that support a finding of the requisite amount"))
        self.assertFalse(ls.dash_slip("Plan B was adopted after the hearing on the motion."))


class OtherRulesPlace(unittest.TestCase):
    """Round 6, fix 6: "Other rules the judge states" follows the paragraph of the draft sentence it follows."""

    def test_the_draft_sentence_the_rulings_hold_right_before(self):
        A, B, C, X = RY[0], RY[1], RY[2], "A notice of removal must be filed within thirty days after receipt of the initial pleading."
        blocks = [plain_block("2:26-cv-00051|1", "2026-10-01", [A, X, B, C], paras=[0, 0, 1, 1]),
                  plain_block("2:26-cv-00052|1", "2026-09-01", [A, X, B, C], paras=[0, 0, 1, 1]),
                  plain_block("2:26-cv-00053|1", "2026-08-01", [A, B, C], paras=[0, 1, 1]),
                  plain_block("2:26-cv-00054|1", "2026-07-01", [X, A, B, C], paras=[0, 1, 2, 2])]
        st = ls.Standard("remand", blocks)
        a, x = blocks[0]["units"][0]["g"], blocks[0]["units"][1]["g"]
        flat = [u["g"] for u in blocks[2]["units"]]
        self.assertEqual(ls.follows_draft(st, x, flat), a)
        self.assertTrue(ls.closes_paragraph(st, x))
        self.assertFalse(ls.closes_paragraph(st, blocks[0]["units"][2]["g"]))
        # one ruling of three is not half of them with two at least
        st2 = ls.Standard("remand", blocks[1:])
        x2 = blocks[1]["units"][1]["g"]
        self.assertIsNone(ls.follows_draft(st2, x2, [u["g"] for u in blocks[2]["units"]]))
