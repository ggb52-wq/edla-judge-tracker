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


if __name__ == "__main__":
    unittest.main()
