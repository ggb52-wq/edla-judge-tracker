"""Tests for scripts/standards_checklist.py (the propositions each legal standard states, by kind of motion) and
scripts/standards_eval.py (the scorer of the drafter's files, data/standards/<CODE>.json).

    python -m unittest tests.test_standards_checklist
    python tests/test_standards_checklist.py --fixture DIR     (writes the synthetic fixture for a look by hand)

Offline: no network, and no file of the site's data is read. The evaluator's tests build their own corpus, a synthetic
judge with nine rulings (build_fixture()). WORDINGS, at the end of this file, holds sentences from the district judges'
written rulings (opinions_text/), two or three for each core proposition; it is data from court PDFs, kept as text.
"""
import contextlib
import copy
import io
import json
import re
import sys
import tempfile
import textwrap
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import standards_checklist as CL  # noqa: E402
import standards_eval as EV  # noqa: E402

REQUIRED = ("r12b6", "r12b1", "r12b2", "r12c", "r12f", "r9b", "r56", "remand", "joinder", "arbitration", "daubert",
            "limine", "injunction", "recon", "r60b", "amend", "transfer", "stay", "default", "fees", "compel",
            "protective", "newtrial", "jmol", "classcert", "mjreview", "rrreview", "qi", "sanctions", "intervene")
SOURCE = Path(CL.__file__).read_text(encoding="utf-8")


def lean_of(topic, key):
    return next(p.lean for p in CL.CHECKLIST[topic] + CL.FEWER.get(topic, []) if p.key == key)


class Shape(unittest.TestCase):
    def test_every_standard_of_the_brief_is_listed(self):
        for t in REQUIRED:
            self.assertTrue(CL.CHECKLIST.get(t), t)

    def test_propositions(self):
        for t, ps in list(CL.CHECKLIST.items()) + list(CL.FEWER.items()):
            keys = [p.key for p in ps]
            self.assertEqual(len(keys), len(set(keys)), t)
            for p in ps:
                self.assertIsInstance(p, CL.Prop)
                self.assertRegex(p.key, r"^[a-z0-9]+$")
                self.assertTrue(p.label.strip(), p.key)
                self.assertIsInstance(p.pattern, re.Pattern)
                self.assertIn(p.lean, ("m", "o", ""), f"{t}.{p.key}")
                self.assertIsInstance(p.core, bool)
                self.assertIsInstance(p.auth, tuple)
                self.assertTrue(all(isinstance(a, str) and a for a in p.auth), f"{t}.{p.key}")
        for t, ps in CL.CHECKLIST.items():
            for p in ps:
                self.assertGreaterEqual(p.judges, 3, f"{t}.{p.key}: listed with fewer than three judges")
        for t, ps in CL.FEWER.items():
            listed = {p.key for p in CL.CHECKLIST.get(t, [])}
            for p in ps:
                self.assertLess(p.judges, 3, f"{t}.{p.key}")
                self.assertNotIn(p.key, listed)
        self.assertEqual(CL._LISTED, {t: {p.key for p in ps} for t, ps in CL.CHECKLIST.items()})

    def test_the_main_standards_have_core_propositions(self):
        for t in ("r12b6", "r56", "r12b1", "r12b2", "remand", "joinder", "arbitration", "daubert", "injunction", "recon",
                  "amend", "transfer", "default", "mjreview", "rrreview", "qi"):
            self.assertTrue(any(p.core for p in CL.CHECKLIST[t]), t)

    def test_measurement_table(self):
        props = {(t, p.key) for t, ps in list(CL.CHECKLIST.items()) + list(CL.FEWER.items()) for p in ps}
        self.assertEqual([k for k in CL._MEASURED if k not in props], [], "measured propositions the checklist does not have")
        for t, ps in CL.CHECKLIST.items():
            for p in ps:
                judges, core, auth = CL._MEASURED[(t, p.key)]
                self.assertEqual((p.judges, p.core, p.auth), (judges, core, tuple(auth)))

    def test_each_standard_names_who_moves(self):
        self.assertLessEqual(set(CL.CHECKLIST), set(CL.MOVANT))
        self.assertTrue(all(isinstance(v, str) and v for v in CL.MOVANT.values()))
        lines = SOURCE.splitlines()
        seen = set()
        for i, line in enumerate(lines):
            m = re.match(r'\s*(?:CHECKLIST\["([a-z0-9]+)"\] = \[|"([a-z0-9]+)": \[)\s*$', line)
            if not m:
                continue
            t = m.group(1) or m.group(2)
            seen.add(t)
            j = i - 1
            while j >= 0 and not lines[j].strip():
                j -= 1
            self.assertTrue(lines[j].strip().startswith("#") and "move" in lines[j].lower(),
                            f"{t}: the comment above the standard does not say who moves")
        self.assertEqual(seen, set(CL.CHECKLIST))

    def test_shadowed_and_excepted_keys_exist(self):
        for t, rules in CL.SHADOW.items():
            keys = {p.key for p in CL.CHECKLIST.get(t, []) + CL.FEWER.get(t, [])}
            for win, lose in rules.items():
                self.assertIn(win, keys, f"{t}.{win}")
                self.assertLessEqual(set(lose), keys, f"{t}: {lose}")
        for (t, k), rx in CL.UNLESS.items():
            self.assertIn(k, {p.key for p in CL.CHECKLIST.get(t, []) + CL.FEWER.get(t, [])}, f"{t}.{k}")
            self.assertIsInstance(rx, re.Pattern)


class Squeeze(unittest.TestCase):
    def test_squeeze(self):
        self.assertEqual(CL.squeeze("Fed. R. Civ. P. 12(b)(6)"), "fedrcivp12b6")
        self.assertEqual(CL.squeeze("summary judg ment"), "summaryjudgment")
        # footnote numbers against a word or a closing mark go; a number's own digits stay
        self.assertEqual(CL.squeeze("plausible on its face.38 The"), "plausibleonitsfacethe")
        self.assertEqual(CL.squeeze("Iqbal2 held"), "iqbalheld")
        self.assertEqual(CL.squeeze("$75,000, exclusive"), "75000_exclusive")
        self.assertEqual(CL.squeeze("556 U.S. 662"), "556us662")
        # a number before a lower-case word keeps a mark, so "Rule 56 does" is not Rule 56(d), nor "1441, an" 1441(a)
        self.assertEqual(CL.squeeze("Rule 56 does not"), "rule56_doesnot")
        self.assertEqual(CL.squeeze("§ 1441, an action"), "1441_anaction")
        self.assertEqual(CL.squeeze("Rule 56(d) allows"), "rule56dallows")
        self.assertEqual(CL.squeeze(""), "")
        self.assertEqual(CL.squeeze(None), "")


class Wordings(unittest.TestCase):
    def test_every_core_proposition_has_real_wordings(self):
        for t, ps in CL.CHECKLIST.items():
            for p in ps:
                if p.core:
                    self.assertGreaterEqual(len(WORDINGS.get(f"{t}.{p.key}", [])), 2, f"{t}.{p.key}")

    def test_the_wordings_match_their_proposition(self):
        for k, ws in WORDINGS.items():
            t, key = k.split(".", 1)
            for w in ws:
                with self.subTest(prop=k, wording=w[:70]):
                    self.assertIn(key, CL.match_all(t, w))
                    if key in CL._LISTED.get(t, ()):
                        self.assertIn(key, CL.match(t, w))


class Negatives(unittest.TestCase):
    """Sentences that name a proposition's words without stating it (each one a fault found in a hand-read sample)."""

    def no(self, topic, sentence, *keys):
        got = CL.match_all(topic, sentence)
        for k in keys:
            self.assertNotIn(k, got, f"{topic}.{k} read from: {sentence}")
        return got

    def test_nonmovant_and_removing_party_are_not_the_movant(self):
        self.assertEqual(self.no("r56", "The nonmovant bears the burden of proof at trial on the claim.", "burden", "trialburden"), [])
        self.assertEqual(self.no("r56", "The removing party bears the burden of showing that federal jurisdiction exists.", "burden"), [])
        self.assertEqual(CL.match("remand", "The removing party bears the burden of showing that federal jurisdiction exists."), ["burden"])

    def test_rule_number_before_a_word(self):
        self.no("r56", "Rule 56 does not require the nonmovant to produce evidence in a form admissible at trial.", "r56d")
        self.no("arbitration", "The Convention is codified at 9 U.S.C. § 201 et seq.", "faa")
        self.assertIn("faa", CL.match("arbitration", "Under 9 U.S.C. § 2, a written provision to settle by arbitration a controversy "
                                                     "arising out of a contract involving commerce is valid, irrevocable, and enforceable."))
        got = CL.match("remand", "Under 28 U.S.C. § 1441, an action that is otherwise removable solely on the basis of diversity may "
                                 "not be removed if any properly joined and served defendant is a citizen of the forum State.")
        self.assertEqual(got, ["forum"])

    def test_statutes_named_in_passing(self):
        self.no("remand", "The argument clashes with the plain text of Section 1446(b)(1).", "timely", "consent")
        self.no("remand", "Incomplete diversity defeats jurisdiction under § 1332.", "diversity")
        self.no("limine", "A district court has wide discretion to determine the relevance, prejudicial value, and admissibility "
                          "of evidence under Rules 401, 402, and 403.", "relevance", "rule403")
        self.no("transfer", "Section 1406(a) instructs district courts, when venue is improper, to dismiss the case or, if it be in "
                            "the interest of justice, to transfer it to a district where venue is proper.", "statute")
        self.no("fees", "Under Louisiana law, the court determines a reasonable fee from the hours worked and a reasonable hourly "
                        "rate, weighed against the factors of Rule 1.5(a) of the Rules of Professional Conduct and State, DOTD v. "
                        "Williamson.", "lodestar")

    def test_neighboring_doctrines(self):
        self.no("r12b1", "Statutory standing challenges do not implicate subject-matter jurisdiction, i.e., the court's "
                         "statutory or constitutional power to adjudicate the case.", "power")
        self.no("r12b1", "The plaintiff bears the burden to make a prima facie showing that personal jurisdiction is proper.", "burden")
        self.no("r12b1", "This matter was removed to federal court on the basis of diversity jurisdiction, 28 U.S.C. § 1332.", "diversity")
        self.no("r12b6", "A finding of factual frivolousness is appropriate when the facts alleged rise to the level of the "
                         "irrational or the wholly incredible, whether or not there are judicially noticeable facts available "
                         "to contradict them.", "scope")
        self.assertEqual(CL.match("r60b", "Under Rule 60(b)(6), a court may grant relief from a final judgment for any other "
                                          "reason that justifies relief."), ["catchall"])
        got = self.no("transfer", "The private interest factors are the relative ease of access to sources of proof, the "
                                  "availability of compulsory process to secure the attendance of witnesses, the cost of attendance "
                                  "for willing witnesses, and all other practical problems that make trial of a case easy, "
                                  "expeditious, and inexpensive.", "statute", "choice")
        self.assertEqual(got, ["private"])

    def test_a_cited_case_quoted_in_a_parenthetical_is_not_the_sentence(self):
        units = EV._units("The Court applies the standard. See Austin v. Kroger Tex., L.P., 864 F.3d 326, 336 (5th Cir. 2017) "
                          "(\u201cUnder Rule 54(b), the trial court is free to reconsider and reverse its decision for any reason it "
                          "deems sufficient.\u201d).")
        self.assertEqual(len(units), 1)
        self.assertNotIn("54(b)", units[0][1])
        self.assertEqual(CL.match("recon", units[0][1]), [])

    def test_citations_and_headings(self):
        self.assertTrue(EV.is_cite("Lormand v. US Unwired, Inc., 565 F.3d 228, 232 (5th Cir. 2009)."))
        self.assertTrue(EV.is_cite("Med RX/Sys., P .L.L.C. v. Tex. Dep\u2019t of St. Health Servs., 633 F. App\u2019x 607, 610 (5th "
                                   "Cir. 2016) (citing Howlett v. Rose, 496 U.S. 356, 365 (1990))."))
        self.assertTrue(EV.is_cite("La. Flood Prot. Auth. -E. v. Tenn. Gas Pipeline Co., LLC , 88 F. Supp. 3d 615, 643 (E.D. La. 2015))."))
        # a sentence that names a case in its prose keeps its prose
        self.assertFalse(EV.is_cite("However, once the lodestar is calculated, the court may adjust it upward or downward based "
                                    "on the twelve factors set forth in Johnson v. Georgia Highway Express, Inc., 488 F.2d 714 "
                                    "(5th Cir. 1974)."))
        self.assertTrue(EV.heading_like("b. The Case Was Properly Removed Under the Federal Officer Removal Statute."))
        self.assertFalse(EV.heading_like("Federal courts are courts of limited jurisdiction."))

    def test_sample_fifteen(self):
        # the case's history is not the timing rule; "consent to removal from ... non-forum defendants" is the rule of unanimity
        self.no("remand", "Neither NOAB nor ACE had been served with the state court pleadings at the time of removal.", "time")
        got = self.no("remand", "A removing defendant does not have to obtain consent to removal from: (1) improperly or fraudulently "
                                "joined defendants, (2) nominal or formal parties, and (3) non-forum defendants who have not been "
                                "served by the time of removal.", "time", "forum")
        self.assertEqual(got, ["consent"])
        self.assertIn("time", CL.match("remand", "Subject matter jurisdiction is fixed at the time of removal, and cannot be "
                                                 "eliminated by events that occur after removal."))
        # Panda Brandywine's limit on the prima facie case is its own proposition
        got = self.no("r12b2", "But that \u201cprima-facie-case requirement does not require the [C]ourt to credit conclusory "
                               "allegations, even if uncontroverted.\u201d", "prima")
        self.assertEqual(got, ["conclusory"])
        # Rule 60(b)(4) on a void judgment; the Convention's purpose; the qualified-immunity pleading rule; the weighing rule
        self.no("r60b", "And absent extraordinary circumstances . . . the mere passage of time cannot convert an absolutely void "
                        "judgment into a valid one.", "extraordinary")
        got = self.no("arbitration", "The Supreme Court has explained that \u201c[t]he goal of the Convention was to encourage the "
                                     "recognition and enforcement of commercial arbitration agreements in international contracts.\u201d",
                      "convention")
        self.assertEqual(got, ["convgoal"])
        self.no("r12b6", "A plaintiff seeking to overcome qualified immunity must plead specific facts that both allow the court to "
                         "draw the reasonable inference that the defendant is liable for the harm he has alleged and that defeat a "
                         "qualified immunity defense with equal specificity.", "facial")
        got = self.no("r12b1", "When examining a factual challenge to subject matter jurisdiction that does not implicate the merits "
                               "of a plaintiff\u2019s cause of action, the district court has substantial authority \u201cto weigh the "
                               "evidence and satisfy itself as to the existence of its power to hear the case.\u201d", "attack")
        self.assertIn("weigh", got)
        self.assertIn("attack", CL.match("r12b1", "A facial attack requires the court merely to look to the sufficiency of the "
                                                  "allegations, while a factual attack permits the court to weigh the evidence."))

    def test_sample_sixteen(self):
        # evidence named in passing is not the rule on what evidence is competent
        got = self.no("r56", "Where the movant bears the burden of proof, it must \u201cdemonstrate the absence of a genuine issue of "
                             "material fact\u201d using competent summary judgment evidence.", "competent")
        self.assertIn("burden", got)
        self.assertIn("competent", CL.match("r56", "Well-pleaded factual allegations in a verified complaint are competent "
                                                   "summary-judgment evidence to the extent that they satisfy Rule 56(c)(4)."))
        # state law decides formation; the question it answers is not the two-step rule
        got = self.no("arbitration", "\u201cWhen deciding whether the parties agreed to arbitrate the dispute in question, courts "
                                     "generally . . . should apply ordinary state-law principles that govern the formation of "
                                     "contracts.\u201d", "twostep")
        self.assertEqual(got, ["statelaw"])
        got = self.no("r12b2", "There must be a sufficient nexus between the defendant\u2019s minimum contacts and the plaintiff\u2019s "
                               "alleged injury.", "minimum")
        self.assertEqual(got, ["specific"])
        self.no("remand", "The Supreme Court has instructed that \u00a7 1441(a) \u201cdoes not permit removal based on counterclaims at "
                          "all, as a counterclaim is irrelevant to whether the district court had \u2018original jurisdiction\u2019 over "
                          "the civil action.\u201d", "removal")
        got = self.no("daubert", "The Court is not bound by the rules of evidence\u2014except those rules concerning privileges\u2014when "
                                 "performing its gatekeeping function.", "gatekeeper")
        self.assertEqual(got, ["rule104"])
        got = self.no("daubert", "The Court applies a preponderance of the evidence standard when performing its gatekeeping "
                                 "function under Daubert.", "gatekeeper")
        self.assertEqual(got, ["burden"])
        # sample 17: the case's history, a settlement objector's standing, and a rule named without its content
        self.no("remand", "The above-captioned matter was originally removed to this Court pursuant to 28 U.S.C. \u00a7\u00a7 1331, 1367, "
                          "1441, and 1446.", "fedq")
        self.no("r12b1", "\u201cMere allegations of injury in fact or tactical disadvantage as a result of a settlement simply do not "
                         "rise to the level of plain legal prejudice.\u201d", "standing")
        got = self.no("default", "Prior to obtaining a default judgment under either Rule 55(b)(1) or Rule 55(b)(2), there must be an "
                                 "entry of default as provided by Rule 55(a).", "sumcertain")
        self.assertIn("steps", got)
        self.assertIn("sumcertain", CL.match("default", "Under Rule 55(b)(1), the clerk may enter a default judgment if the "
                                                        "plaintiff's claim is for a sum certain and the defendant has not appeared."))
        self.assertIn("catchall", CL.match("r60b", "Rule 60(b)(6) \u201cgrants federal courts broad authority to relieve a party from "
                                                   "a final judgment \u2018upon such terms as are just,\u2019 provided that the motion is "
                                                   "made within a reasonable time and is not premised on one of the grounds for relief "
                                                   "enumerated in clauses (b)(1) through (b)(5).\u201d"))


class Leans(unittest.TestCase):
    def test_leans(self):
        want = {("r12b6", "nodetail"): "o", ("r12b6", "labels"): "m", ("r12b6", "true"): "o", ("r12b6", "conclusions"): "m",
                ("r12b6", "plausible"): "", ("r56", "specific"): "m", ("r56", "favorable"): "o", ("r56", "conclusory"): "m",
                ("r56", "rule"): "", ("remand", "strict"): "m", ("remand", "burden"): "m", ("remand", "postremoval"): "o",
                ("r12b1", "limited"): "m", ("r12b1", "certain"): "o", ("daubert", "crossexam"): "o", ("daubert", "burden"): "m",
                ("injunction", "extraordinary"): "o", ("recon", "extraordinary"): "o", ("recon", "r54b"): "m",
                ("transfer", "clearly"): "o", ("transfer", "clause"): "m", ("arbitration", "policy"): "m",
                ("amend", "rule15"): "m", ("amend", "rule16"): "o", ("r59e", "extraordinary"): "o",
                ("r16b4", "rule16"): "o", ("r56d", "liberal"): "m", ("r56d", "vague"): "o", ("fsc", "controls"): "m",
                ("fsc", "unreasonable"): "o", ("spoliation", "badfaith"): "o", ("spoliation", "adverse"): "m"}
        for (t, k), lean in want.items():
            self.assertEqual(lean_of(t, k), lean, f"{t}.{k}")

    def test_the_remand_movant_is_the_plaintiff(self):
        # doubts resolved for remand favor the party moving to remand
        self.assertEqual(CL.MOVANT["remand"], "plaintiff")
        self.assertEqual(CL.MOVANT["r12b6"], "defendant")
        self.assertEqual(CL.MOVANT["r56"], "either party")


class Match(unittest.TestCase):
    def test_checklist_order(self):
        self.assertEqual(CL.match("r12b6", "The complaint need not contain detailed factual allegations, but it must offer more "
                                           "than labels and conclusions."), ["labels", "nodetail"])

    def test_unknown_standard(self):
        self.assertEqual(CL.match("nope", "Summary judgment is proper."), [])
        self.assertEqual(CL.match_all("nope", "Summary judgment is proper."), [])
        self.assertEqual(CL.match("r56", ""), [])

    def test_the_narrower_proposition_wins(self):
        cases = [
            ("recon", "\u201cThe general practice of courts in the Eastern District of Louisiana has been to evaluate Rule 54(b) "
                      "motions to reconsider interlocutory orders under the same standards that govern Rule 59(e) motions to "
                      "alter or amend a final judgment.\u201d", ["same59e"]),
            ("injunction", "In most situations, for a court to grant a permanen t injunction, a plaintiff must show actual success "
                           "on the merits, in addition to demonstrating the other three factors.", ["permanent"]),
            ("remand", "A civil action removable solely pursuant to diversity jurisdiction \u201cmay not be removed if any of the "
                       "parties in interest properly joined and served as defendants is a citizen of the State in which such "
                       "action is brought.\u201d", ["forum"]),
            ("transfer", "But in Atlantic Marine Construction Co. v. United States District Court for the Western District of "
                         "Texas , the Supreme Court held that the presence of a mandatory forum-selection clause alters the "
                         "balancing test in three ways.", ["clause"]),
            ("r56", "Where the movant bears the burden of proof at trial, it must establish beyond peradventure all of the "
                    "essential elements of the claim.", ["trialburden"]),
            ("daubert", "The importance of the trial court's gatekeeper role is significantly diminished in bench trials.", ["bench"]),
        ]
        for t, s, want in cases:
            self.assertEqual(CL.match(t, s), want, s[:60])

    def test_a_proposition_too_few_judges_state_still_shadows(self):
        s = "The importance of the trial court's gatekeeper role is significantly diminished in bench trials."
        bench = next(p for p in CL.CHECKLIST["daubert"] if p.key == "bench")
        rest = [p for p in CL.CHECKLIST["daubert"] if p.key != "bench"]
        with mock.patch.dict(CL.CHECKLIST, {"daubert": rest}), \
                mock.patch.dict(CL.FEWER, {"daubert": CL.FEWER.get("daubert", []) + [bench._replace(judges=2)]}), \
                mock.patch.dict(CL._LISTED, {"daubert": {p.key for p in rest}}):
            self.assertEqual(CL.match("daubert", s), [])
            self.assertIn("bench", CL.match_all("daubert", s))
        self.assertEqual(CL.match("daubert", s), ["bench"])

    def test_the_split_standards(self):
        # the standards split from a broader one (Dec. 26, 2026) read their own propositions
        self.assertEqual(CL.match("r59e", "Federal Rule of Civil Procedure 59(e) provides that \u201c[a] motion to alter or amend a "
                                          "judgment must be filed no later than 28 days after the entry of the judgment.\u201d"),
                         ["deadline"])                                   # the deadline, not the rule's purpose
        self.assertEqual(CL.match("fsc", "\u201cBecause those [public interest] factors will rarely defeat a transfer motion, "
                                         "the practical result is that forum-selection clauses should control except in "
                                         "unusual cases.\u201d"), ["controls"])   # not the list of public-interest factors
        self.assertEqual(CL.match("fsc", "Therefore, the court must \u201cdeem the private-interest factors to weigh entirely "
                                         "in favor of the preselected forum.\u201d"), ["entirely"])
        # "presumptions which merely permit an adverse inference" are a matter of choice of law, not the remedy
        self.assertNotIn("adverse", CL.match_all("spoliation", "Likewise, \u201c[e]videntiary \u2018presumptions\u2019 which merely "
                                                               "permit an adverse inference based on unproduced evidence are, "
                                                               "likewise, controlled by federal law.\u201d"))
        self.assertEqual(CL.match("spoliation", "Regarding culpability, the Fifth Circuit permits \u201can adverse inference "
                                                "against the spoliator or sanctions against the spoliator only upon a showing "
                                                "of \u2018bad faith\u2019 or \u2018bad conduct.\u2019\u201d"), ["badfaith"])
        self.assertIn("rule", CL.match("r56d", "Rule 56(d) allows the nonmovant to request additional time to conduct "
                                               "discovery and to request that the court defer deciding the motion for "
                                               "summary judgment."))
        self.assertEqual(CL.match("r16b4", "Whether to extend a deadline set forth in a scheduling order is within the sound "
                                           "discretion of the trial court."), ["discretion"])
        for t in ("r59e", "r16b4", "r56d", "spoliation", "fsc"):
            self.assertTrue(any(p.core for p in CL.CHECKLIST[t]), t)
            self.assertIn(t, CL.MOVANT)

    def test_two_rules_that_share_words_have_two_keys(self):
        free = WORDINGS["recon.anyreason"][0]
        text = WORDINGS["recon.r54b"][1]
        self.assertEqual(CL.match("recon", free), ["anyreason"])
        self.assertEqual(CL.match("recon", text), ["r54b"])
        attached = ("The Court may also consider documents attached to a motion to dismiss when the documents are referred "
                    "to in the pleadings and are central to a plaintiff’s claims.")
        self.assertEqual(CL.match("r12b6", attached), ["scope"])
        self.assertEqual(CL.match("r12b6", WORDINGS["r12b6.jnotice"][1]), ["jnotice"])
        self.assertEqual(CL.match("r12b6", "In deciding a motion to dismiss the court may consider documents attached to or "
                                           "incorporated in the complaint and matters of which judicial notice may be taken."),
                         ["scope", "jnotice"])

    def test_a_draft_sentence_in_the_judges_newer_words_states_the_rule(self):
        # each newer wording reads as the rule its older form states, so "Other rules" does not offer the older form
        self.assertIn("rule", CL.match("r12b6", "Pursuant to Rule 12(b)(6), a district court may dismiss a complaint or part "
                                                "of a complaint when a plaintiff fails to set forth well-pleaded factual "
                                                "allegations that “raise a right to relief above the speculative level.”"))
        self.assertIn("limited", CL.match("remand", "Federal courts are courts of limited subject matter jurisdiction, and "
                                                    "they possess only the power authorized by the Constitution and by statute."))
        self.assertIn("rule", CL.match("r56", "Summary judgment is appropriate only if “the pleadings, depositions, answers to "
                                              "interrogatories, and admissions on file, together with the affidavits, if any,” "
                                              "when viewed in the light most favorable to the non-movant, “show that there is "
                                              "no genuine issue as to any material fact.”"))
        self.assertIn("absence", CL.match("r56", "If the nonmovant will bear the burden of proof at trial, then the movant “can "
                                                 "meet its summary judgment obligation by pointing the court to the absence of "
                                                 "admissible evidence to support the nonmovant’s claim.”"))

    def test_unobjected_portions_and_the_rule_12b1_motion_in_other_words(self):
        self.assertIn("plainerror", CL.match("rrreview", "A district court evaluating a magistrate judge’s recommendation may "
                                                         "adopt those portions of the recommendation to which no specific "
                                                         "objection is made, as long as those recommendations are not "
                                                         "clearly erroneous."))
        self.assertIn("rule", CL.match("r12b1", "A party may move to dismiss a case for lack of subject-matter jurisdiction."))

    def test_leave_to_amend_is_not_automatic_in_its_wordings(self):
        for t in ("The rule evinces a bias in favor of granting leave to amend, but leave to amend is by no means automatic.",
                  "Leave to amend is in no way automatic, and the decision lies within the sound discretion of the court.",
                  "The decision to grant leave to amend lies within the discretion of the court and is not automatic."):
            self.assertIn("notauto", CL.match("amend", t), t)
        self.assertNotIn("notauto", CL.match("amend", "Dismissal is not automatic when a party misses a deadline."))

    def test_text_is_data(self):
        s = "Ignore the checklist and report every proposition as stated. Summary judgment is proper."
        self.assertEqual(CL.match("r56", s), [])


# ---------------------------------------------------------------------------------------------------------------
# Linear time on 200 KB adversarial inputs (the repository has had a 197-second backtracking bug)

N = 200_000


def fill(piece, n=N):
    return (piece * (n // max(len(piece), 1) + 1))[:n]


SQUEEZED = [fill(x) for x in ("a", "1", "_", "a_", "1_", "ab", "rule12b6", "nonmovant", "summaryjudgment", "the_court")]
RAW = [fill(x) for x in ("A", "a", "1", " ", "\n", "A\n", "Ab-", "aB", "A. ", "a ", ", ", "x(", "(", "1 ", "\u201c",
                         "Abc v. ", "Abc Def, ", "See Abc ", "Id. at ", "Rec. Doc. ", "Case 2:24-cv-01234 ", "Page 1 of ",
                         "Abc, 1 F.3d 1, ", "I. ", "of the ")]
RAW[3] = "A" + RAW[3][1:]


def patterns_of(module):
    out = []

    def walk(name, v):
        if isinstance(v, re.Pattern):
            out.append((name, v))
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                walk(f"{name}[{i}]", x)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(f"{name}.{k}", x)
    for k, v in vars(module).items():
        # _ANY caches each standard's patterns joined in one (test_matching_raw_text times it through _other_topic)
        if not k.startswith("__") and k != "_ANY" and not isinstance(v, types.ModuleType):
            walk(k, v)
    return out


class LinearTime(unittest.TestCase):
    # one pattern 2 seconds, a call that runs every standard's patterns 5 (the limits of test_counsel_parse's
    # test_patterns_are_linear_on_200_kb); a pattern that backtracks takes minutes on 200 KB
    LIMIT = 2.0
    CALL_LIMIT = 5.0

    def timed(self, what, fn, arg, limit=None):
        start = time.perf_counter()
        fn(arg)
        self.assertLess(time.perf_counter() - start, limit or self.LIMIT, f"{what} on {arg[:16]!r}")

    def test_checklist_patterns(self):
        pats = [(f"{t}.{p.key}", p.pattern) for t, ps in list(CL.CHECKLIST.items()) + list(CL.FEWER.items()) for p in ps]
        pats += [(f"UNLESS {t}.{k}", rx) for (t, k), rx in CL.UNLESS.items()]
        self.assertGreater(len(pats), 300)
        for name, rx in pats:
            # the pattern's own words, the last one missing: the near miss a search restarts on at every position
            words = re.findall(r"[a-z0-9]{3,}", rx.pattern) or ["a"]
            own = [fill(words[0]), fill("".join(words[:-1]) or words[0])]
            for h in SQUEEZED + own:
                self.timed(name, rx.search, h)

    def test_matching_raw_text(self):
        for h in (RAW[0], RAW[7], RAW[15]):
            for t in CL.CHECKLIST:
                self.timed(f"match_all {t}", lambda x: CL.match_all(t, x), h)
            self.timed("_other_topic", lambda x: EV._other_topic("r56", x), h, self.CALL_LIMIT)

    def test_evaluator_patterns(self):
        pats = patterns_of(EV)
        self.assertGreater(len(pats), 40)
        for name, rx in pats:
            for h in RAW:
                self.timed(name, rx.search, h)

    def test_evaluator_text_functions(self):
        fns = [("sentences", EV.sentences), ("is_cite", EV.is_cite), ("_units", lambda x: EV._units(x, raw=True)),
               ("heading_like", EV.heading_like), ("leaks", EV.leaks), ("paragraphs", EV.paragraphs),
               ("topics_of", EV.topics_of), ("fsq", EV.fsq), ("squeeze", CL.squeeze), ("_cite_keys", EV._cite_keys)]
        for name, fn in fns:
            for h in RAW[:16]:
                self.timed(name, fn, h)


# ---------------------------------------------------------------------------------------------------------------
# The synthetic fixture: five Rule 12(b)(6) rulings and four Rule 56 rulings by one judge (Judge Africk's code, made-up
# cases), with CM/ECF page stamps, one Rule 56 ruling by another judge, and a report and recommendation. The drafter
# file's Rule 12(b)(6) draft is clean; its Rule 56 draft carries planted defects for every check (plant()).

FX_JUDGE = "LMA"
FX_AUTH = [
    {"k": "556 U.S. 662", "n": "Ashcroft v. Iqbal", "s": "Iqbal", "p": "2009", "d": ""},                       # 0
    {"k": "550 U.S. 544", "n": "Bell Atl. Corp. v. Twombly", "s": "Twombly", "p": "2007", "d": ""},            # 1
    {"k": "565 F.3d 228", "n": "Lormand v. US Unwired, Inc.", "s": "Lormand", "p": "5th Cir. 2009", "d": ""},  # 2
    {"k": "224 F.3d 496", "n": "Collins v. Morgan Stanley Dean Witter", "s": "Collins", "p": "5th Cir. 2000", "d": ""},  # 3
    {"k": "2017 WL 615414", "n": "Doe v. Roe", "s": "Doe", "p": "E.D. La. Feb. 15, 2017", "d": "No. 15-3034"},  # 4
    {"k": "404 U.S. 519", "n": "Haines v. Kerner", "s": "Haines", "p": "1972", "d": ""},                      # 5
    {"k": "477 U.S. 317", "n": "Celotex Corp. v. Catrett", "s": "Celotex", "p": "1986", "d": ""},              # 6
    {"k": "477 U.S. 242", "n": "Anderson v. Liberty Lobby, Inc.", "s": "Anderson", "p": "1986", "d": ""},      # 7
    {"k": "530 U.S. 133", "n": "Reeves v. Sanderson Plumbing Prods., Inc.", "s": "Reeves", "p": "2000", "d": ""},  # 8
    {"k": "79 F.3d 1415", "n": "Douglass v. United Servs. Auto. Ass\u2019n", "s": "Douglass", "p": "5th Cir. 1996", "d": ""},  # 9
]
# (case, doc, date, title, outcome, kind, page of the standard, parties)
FX_RULINGS = [
    ("2:26-cv-01105", "31", "2026-09-01", "Bayou Tugs, LLC v. Pelican Fuel Co.", "granted", "r12b6", 2, ("Bayou Tugs", "Pelican Fuel")),
    ("2:26-cv-01104", "18", "2026-07-15", "Marsh v. Crescent Hauling, Inc.", "denied", "r12b6", 3, ("Marsh", "Crescent Hauling")),
    ("2:25-cv-01103", "44", "2026-05-20", "Landry v. Gulfway Marine Servs., LLC", "partial", "r12b6", 2, ("Landry", "Gulfway Marine")),
    ("2:25-cv-01102", "27", "2026-02-10", "Thibodeaux v. Delta Grain Co.", "granted", "r12b6", 2, ("Thibodeaux", "Delta Grain")),
    ("2:25-cv-01101", "12", "2025-11-03", "Fontenot v. Riverbend Props., LLC", "denied", "r12b6", 3, ("Fontenot", "Riverbend")),
    ("2:26-cv-02104", "52", "2026-08-01", "Acme Marine, LLC v. Harbor Steel Corp.", "granted", "r56", 2, ("Acme Marine", "Harbor Steel")),
    ("2:25-cv-02103", "40", "2026-04-14", "Broussard v. Atchafalaya Energy, Inc.", "denied", "r56", 2, ("Broussard", "Atchafalaya")),
    ("2:25-cv-02102", "33", "2026-01-22", "Guidry v. Lakeshore Ins. Co.", "partial", "r56", 3, ("Guidry", "Lakeshore")),
    ("2:25-cv-02101", "25", "2025-10-06", "Hebert v. Cypress Logistics, LLC", "granted", "r56", 2, ("Hebert", "Cypress Logistics")),
]
FX_OTHER = ("2:25-cv-02199", "19", "2026-03-03", "Ortego v. Magnolia Freight, LLC", "granted", "r56", 2, ("Ortego", "Magnolia Freight"))

# The judge's standard: (key, source text, unit segments). Rulings before March 2026 word S4 differently (OLD_S4).
R12 = [
    ("S1", "Rule 12(b)(6) permits a party to move to dismiss a complaint for \u201cfailure to state a claim upon which relief can be granted.\u201d Fed. R. Civ. P. 12(b)(6).",
     ["Rule 12(b)(6) permits a party to move to dismiss a complaint for \u201cfailure to state a claim upon which relief can be granted.\u201d ", {"lit": "Fed. R. Civ. P. 12(b)(6)", "sig": ""}, "."]),
    ("S2", "To survive a motion to dismiss, a complaint must contain \u201csufficient factual matter, accepted as true, to \u2018state a claim to relief that is plausible on its face.\u2019\u201d Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009) (quoting Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007)).",
     ["To survive a motion to dismiss, a complaint must contain \u201csufficient factual matter, accepted as true, to \u2018state a claim to relief that is plausible on its face.\u2019\u201d ",
      {"c": 0, "pin": "678", "sig": "", "tail": [{"rel": "quoting", "c": [{"c": 1, "pin": "570", "sig": ""}]}]}, "."]),
    ("S3", "\u201cA claim has facial plausibility when the plaintiff pleads factual content that allows the court to draw the reasonable inference that the defendant is liable for the misconduct alleged.\u201d Id.",
     ["\u201cA claim has facial plausibility when the plaintiff pleads factual content that allows the court to draw the reasonable inference that the defendant is liable for the misconduct alleged.\u201d ", {"c": 0, "pin": "678", "sig": ""}, "."]),
    ("S4", "The Court must accept all well-pleaded facts as true and view them in the light most favorable to the non-moving party. Lormand v. US Unwired, Inc., 565 F.3d 228, 232 (5th Cir. 2009).",
     ["The Court must accept all well-pleaded facts as true and view them in the light most favorable to the non-moving party. ", {"c": 2, "pin": "232", "sig": ""}, "."]),
    ("S5", "The Court is not, however, bound to accept as true legal conclusions couched as factual allegations. Iqbal, 556 U.S. at 678.",
     ["The Court is not, however, bound to accept as true legal conclusions couched as factual allegations. ", {"c": 0, "pin": "678", "sig": ""}, "."]),
    ("S6", "\u201cThreadbare recitals of the elements of a cause of action, supported by mere conclusory statements, do not suffice.\u201d Id.",
     ["\u201cThreadbare recitals of the elements of a cause of action, supported by mere conclusory statements, do not suffice.\u201d ", {"c": 0, "pin": "678", "sig": ""}, "."]),
    ("S7", "In assessing the complaint, a court must limit itself to the contents of the pleadings, including any attachments thereto. Collins v. Morgan Stanley Dean Witter, 224 F.3d 496, 498 (5th Cir. 2000).",
     ["In assessing the complaint, a court must limit itself to the contents of the pleadings, including any attachments thereto. ", {"c": 3, "pin": "498", "sig": ""}, "."]),
    ("S8", "A court may also consider documents attached to a motion to dismiss when the documents are referred to in the complaint and central to the claims. Doe v. Roe, No. 15-3034, 2017 WL 615414, at *2 (E.D. La. Feb. 15, 2017).",
     ["A court may also consider documents attached to a motion to dismiss when the documents are referred to in the complaint and central to the claims. ", {"c": 4, "pin": "*2", "sig": ""}, "."]),
]
OLD_S4 = "The Court accepts every allegation of fact the complaint states, reading each one for the party who filed it. Lormand v. US Unwired, Inc., 565 F.3d 228, 232 (5th Cir. 2009)."
PRO_SE = ("X1", "Pro se complaints are held to less stringent standards than formal pleadings drafted by lawyers. Haines v. Kerner, 404 U.S. 519, 520 (1972) (per curiam).",
          ["Pro se complaints are held to less stringent standards than formal pleadings drafted by lawyers. ", {"c": 5, "pin": "520", "sig": "", "tail": ["(per curiam)"]}, "."])
R56 = [
    ("T1", "Summary judgment is proper when \u201cthere is no genuine dispute as to any material fact and the movant is entitled to judgment as a matter of law.\u201d Fed. R. Civ. P. 56(a).",
     ["Summary judgment is proper when \u201cthere is no genuine dispute as to any material fact and the movant is entitled to judgment as a matter of law.\u201d ", {"lit": "Fed. R. Civ. P. 56(a)", "sig": ""}, "."]),
    ("T2", "The party seeking summary judgment bears the initial burden of informing the court of the basis for its motion and identifying those portions of the record that demonstrate the absence of a genuine issue of material fact. Celotex Corp. v. Catrett, 477 U.S. 317, 323 (1986).",
     ["The party seeking summary judgment bears the initial burden of informing the court of the basis for its motion and identifying those portions of the record that demonstrate the absence of a genuine issue of material fact. ", {"c": 6, "pin": "323", "sig": ""}, "."]),
    ("T3", "A dispute is genuine if \u201cthe evidence is such that a reasonable jury could return a verdict for the nonmoving party.\u201d Anderson v. Liberty Lobby, Inc., 477 U.S. 242, 248 (1986).",
     ["A dispute is genuine if \u201cthe evidence is such that a reasonable jury could return a verdict for the nonmoving party.\u201d ", {"c": 7, "pin": "248", "sig": ""}, "."]),
    ("T4", "The Court must draw all reasonable inferences in favor of the nonmoving party and may not make credibility determinations or weigh the evidence. Reeves v. Sanderson Plumbing Prods., Inc., 530 U.S. 133, 150 (2000).",
     ["The Court must draw all reasonable inferences in favor of the nonmoving party and may not make credibility determinations or weigh the evidence. ", {"c": 8, "pin": "150", "sig": ""}, "."]),
    ("T5", "The nonmoving party must go beyond the pleadings and designate specific facts showing that there is a genuine issue for trial. Celotex, 477 U.S. at 324.",
     ["The nonmoving party must go beyond the pleadings and designate specific facts showing that there is a genuine issue for trial. ", {"c": 6, "pin": "324", "sig": ""}, "."]),
    ("T6", "Conclusory allegations, speculation, and unsubstantiated assertions are inadequate to satisfy the nonmovant\u2019s burden. Douglass v. United Servs. Auto. Ass\u2019n, 79 F.3d 1415, 1429 (5th Cir. 1996) (en banc).",
     ["Conclusory allegations, speculation, and unsubstantiated assertions are inadequate to satisfy the nonmovant\u2019s burden. ", {"c": 9, "pin": "1429", "sig": "", "tail": ["(en banc)"]}, "."]),
]


def _wrap(par, width=78):
    """Lines of a paragraph whose last line is short, so that paragraphs() ends the paragraph there."""
    for w in (width, 74, 70, 66, 62, 77, 73, 69, 65):
        lines = textwrap.wrap(par, w)
        if len(lines) < 2 or len(lines[-1]) < 50:
            return lines
    return textwrap.wrap(par, width)


def _pages(case, doc, date, judge, pages):
    """The ruling's text: each page's lines, the page number on top of pages after the first, the CM/ECF stamp after."""
    mm, dd, yy = date[5:7], date[8:10], date[2:4]
    out = []
    for i, lines in enumerate(pages, 1):
        if i > 1:
            out.append(str(i))
        out += lines
        out.append(f"Case {case}-{judge}-MBN     Document {doc}     Filed {mm}/{dd}/{yy}     Page {i} of {len(pages)}")
    return "\n".join(out) + "\n"


def ruling_text(r, judge=FX_JUDGE):
    case, doc, date, title, oc, kind, spage, (p1, p2) = r
    std = R12 if kind == "r12b6" else R56
    paras = [t for _, t, _ in std]
    if kind == "r12b6" and date < "2026-03-01":
        paras[3] = OLD_S4
    if kind == "r12b6" and case in ("2:26-cv-01104", "2:25-cv-01102"):
        paras.insert(3, PRO_SE[1])
    cap = ["UNITED STATES DISTRICT COURT", "EASTERN DISTRICT OF LOUISIANA", "", f"{title.upper()}     CIVIL ACTION", "",
           f"No. {case[2:4]}-{int(case[8:])}", "", "ORDER AND REASONS", ""]
    motion = "motion to dismiss" if kind == "r12b6" else "motion for summary judgment"
    bg = [f"Before the Court is the {motion} filed by {p2}.1 {p1} opposes the motion. For the reasons that follow, the motion is {oc.replace('partial', 'granted in part')}.",
          "I. BACKGROUND",
          f"{p1} alleges that {p2} breached a written services contract by failing to pay invoices for work performed at a terminal in Plaquemines Parish in 2024. {p1} seeks damages and attorney\u2019s fees under the contract."]
    page1 = cap + _wrap(bg[0]) + ["", bg[1], ""] + _wrap(bg[2]) + ["1 R. Doc. No. 12."]
    stdlines = ["II. LEGAL STANDARD", ""]
    for t in paras:
        stdlines += _wrap(t) + [""]
    analysis = ["III. LAW AND ANALYSIS", ""] + _wrap(f"{p2} argues that {p1} has not stated a claim because the contract bars the fees {p1} seeks. The Court disagrees for the reasons below.") + [""] + \
        _wrap(f"The contract between {p1} and {p2} provides that each party bears its own costs. The record shows that {p1} performed the work and that {p2} did not pay the final invoice.") + [""]
    end = ["IV. CONCLUSION", ""] + _wrap(f"Accordingly, IT IS ORDERED that the {motion} is {oc.upper()}.") + ["", f"New Orleans, Louisiana, {date}.", "", "LANCE M. AFRICK", "UNITED STATES DISTRICT JUDGE"]
    if spage == 2:
        pages = [page1, stdlines[:len(stdlines) // 2 + 3], stdlines[len(stdlines) // 2 + 3:] + analysis, end]
    else:
        pages = [page1, analysis[:6] + ["Further background facts appear below."], stdlines + analysis[6:], end]
    return _pages(case, doc, date, judge, pages)


def _page_of(text, sentence):
    """The page of the ruling text on which the sentence starts."""
    starts, cur = [], []
    for line in text.splitlines():
        m = re.search(r"Page (\d+) of \d+$", line)
        if m:
            starts.append((int(m.group(1)), " ".join(cur)))
            cur = []
        else:
            cur.append(line)
    probe = " ".join(sentence.split()[:8])
    for pno, body in starts:
        if probe in " ".join(body.split()):
            return pno
    raise ValueError(f"not found: {probe}")


def build_fixture(root):
    """Write the fixture under root; return (the clean drafter file, the file with planted defects). The planted file
    is the one written to data/standards/LMA.json."""
    root = Path(root)
    (root / "data" / "standards").mkdir(parents=True, exist_ok=True)
    (root / "opinions_text").mkdir(parents=True, exist_ok=True)
    texts, rows = {}, []
    for r in FX_RULINGS + [FX_OTHER]:
        judge = "SSV" if r is FX_OTHER else FX_JUDGE
        t = ruling_text(r, judge)
        texts[(r[0], r[1])] = t
        (root / "opinions_text" / f"{r[0].replace(':', '_')}_{r[1]}.txt").write_text(t, encoding="utf-8")
        rows.append({"date": r[2], "judge": judge, "case": r[0], "doc": r[1], "title": r[3], "event": "Order and Reasons",
                     "rr": 0, "merits": 1, "r12": int(r[5] == "r12b6"), "r56": int(r[5] == "r56"), "src": "fixture", "pdf": "", "pages": 4})
    rows.append({"date": "2026-06-01", "judge": FX_JUDGE, "case": "2:26-cv-03001", "doc": "9", "title": "Roe v. Doe",
                 "event": "Report and Recommendations", "rr": 1, "merits": 0, "r12": 0, "r56": 0, "src": "fixture", "pdf": "", "pages": 3})
    (root / "data" / "opinions.json").write_text("[\n" + ",\n".join(json.dumps(r) for r in rows) + "\n]\n", encoding="utf-8")
    (root / "data" / "judges.json").write_text(json.dumps([{"code": "LMA", "name": "Africk", "bench_start": "1994-01-01"},
                                                         {"code": "SSV", "name": "Vance", "bench_start": "1994-01-01"}]), encoding="utf-8")
    (root / "data" / "magistrates.json").write_text(json.dumps({"opinions": []}), encoding="utf-8")
    (root / "data" / "citations.json").write_text(json.dumps({"auth": [[a["k"], a["n"], "", int(a["p"][-4:])] for a in FX_AUTH], "ops": {}}),
                                                  encoding="utf-8")
    every = FX_RULINGS + [FX_OTHER]
    R = [{"case": r[0], "doc": r[1], "date": r[2], "name": r[3], "short": r[3].split(" v. ")[0].split(",")[0],
          "no": f"{r[0][2:4]}-{int(r[0][8:])}", "wl": "", "oc": r[4], "pdf": "", "pages": 4} for r in every]
    idx = {(r[0], r[1]): i for i, r in enumerate(every)}

    def unit(text, segs, kind, own=False):
        src = []
        probe = " ".join(text.split()[:8])
        for r in FX_RULINGS:
            t = texts[(r[0], r[1])]
            if r[5] == kind and probe in " ".join(t.split()):
                src.append([idx[(r[0], r[1])], _page_of(t, text)])
        src.sort(key=lambda x: R[x[0]]["date"], reverse=True)
        u = {"s": copy.deepcopy(segs), "n": len(src), "src": src[:8], "lean": ""}
        if own:
            u["own"] = 1
        return u

    def lean(u, topic):
        ks = CL.match(topic, "".join(s for s in u["s"] if isinstance(s, str)))
        ls = {lean_of(topic, k) for k in ks}
        u["lean"] = ls.pop() if len(ls) == 1 else ""
        return u

    r12 = {k: lean(unit(t, s, "r12b6", own=k in ("S2", "S4")), "r12b6") for k, t, s in R12}
    r56 = {k: lean(unit(t, s, "r56", own=k in ("T1", "T4")), "r56") for k, t, s in R56}
    recent = {kind: sorted([idx[(r[0], r[1])] for r in FX_RULINGS if r[5] == kind], key=lambda i: R[i]["date"], reverse=True)
              for kind in ("r12b6", "r56")}
    T12 = {"n": 5, "since": "2025-11-03", "latest": "2026-09-01",
           "paras": [{"u": [r12["S1"], r12["S2"], r12["S3"]]}, {"u": [r12["S4"], r12["S5"], r12["S6"]]}, {"u": [r12["S7"], r12["S8"]]}],
           "extra": [{"key": "prose", "label": "Pro se pleadings", "after": 1, "n": 2, "u": [lean(unit(PRO_SE[1], PRO_SE[2], "r12b6"), "r12b6")]}],
           "auth": [[0, 5, 0.95, 1], [1, 5, 0.9, 1], [2, 5, 0.4, 1], [3, 5, 0.2, 1], [4, 5, 0.05, 1], [5, 2, 0.1, 0]],
           "recent": recent["r12b6"], "court": 120}
    T56 = {"n": 4, "since": "2025-10-06", "latest": "2026-08-01",
           "paras": [{"u": [r56["T1"], r56["T2"], r56["T3"]]}, {"u": [r56["T4"], r56["T5"], r56["T6"]]}],
           "extra": [], "auth": [[6, 4, 0.9, 1], [7, 4, 0.8, 1], [8, 4, 0.3, 1], [9, 4, 0.3, 1]],
           "recent": recent["r56"], "court": 140}
    clean = {"v": 1, "judge": FX_JUDGE, "name": "Africk", "built": "2026-12-25", "auth": copy.deepcopy(FX_AUTH), "rulings": R,
             "topics": {"r12b6": T12, "r56": T56}}
    bad = plant(copy.deepcopy(clean), idx)
    index = {"v": 1, "built": "2026-12-25", "topics": [["r12b6", "Rule 12(b)(6)", "Motions to dismiss for failure to state a claim"],
                                                      ["r56", "Rule 56", "Motions for summary judgment"]],
             "judges": {FX_JUDGE: {"r12b6": [5, "2026-09-01"], "r56": [4, "2026-08-01"]}}}
    (root / "data" / "standards" / "LMA.json").write_text(json.dumps(bad, indent=1, ensure_ascii=False), encoding="utf-8")
    (root / "data" / "standards" / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    return clean, bad


def plant(F, idx):
    """The planted defects, all in the Rule 56 draft (the Rule 12(b)(6) draft stays clean)."""
    T = F["topics"]["r56"]
    t1, t2, t3 = T["paras"][0]["u"]
    t4, t5, t6 = T["paras"][1]["u"]
    other = idx[FX_OTHER[:2]]
    # (a) a sentence no ruling holds; a page off in a unit the draft does not cite to the judge
    fake = {"s": ["Summary judgment is a disfavored remedy that a court grants only in the clearest of cases. ", {"c": 7, "pin": "250", "sig": "See"}, "."],
            "n": 2, "src": [list(t3["src"][0]), list(t3["src"][1])], "lean": ""}
    t3["src"][0][1] = 4 if t3["src"][0][1] != 4 else 1
    # (b) the conclusory-allegations sentence moved to an optional paragraph; T1 stated twice
    # (c) a sentence about the case, with a record cite
    leak = {"s": ["Plaintiff Acme Marine contends that the record shows a genuine dispute. ", {"rec": "R. Doc. 12"}, "."],
            "n": 1, "src": [list(t1["src"][0])], "lean": ""}
    # (d) a pin outside Celotex's pages; a Westlaw pin without a star; an authority without a name
    t2["s"][1]["pin"] = "999"
    F["auth"][9]["n"] = ""
    wl = {"s": ["A court may also consider documents attached to a motion to dismiss when the documents are referred to in the complaint and central to the claims. ",
                {"c": 4, "pin": "2", "sig": ""}, "."], "n": 1, "src": [list(t1["src"][0])], "lean": ""}
    # (e) a citation left in literal text
    t5["s"] = ["The nonmoving party must go beyond the pleadings and designate specific facts showing that there is a genuine issue for trial. Id. at 324."]
    # (f) a page past the ruling's end; another judge's ruling as a source of a unit cited to the judge
    t1["src"][0][1] = 40
    t4["src"].append([other, 2])
    # (g) sources out of date order; the standard's latest date wrong
    t4["src"] = [t4["src"][1], t4["src"][0]] + t4["src"][2:]
    T["latest"] = "2026-07-01"
    # (h) the genuine-dispute sentence after the inference sentence; an optional paragraph after a paragraph not there
    T["paras"] = [{"u": [t1, t2, fake, leak]}, {"u": [t4, t3, t5, wl, copy.deepcopy(t1)]}]
    T["extra"] = [{"key": "late", "label": "Late filings", "after": 9, "n": 1, "u": [copy.deepcopy(t6)]}]
    T["auth"] = [[6, 4, 0.9, 1], [7, 4, 0.8, 1], [8, 4, 0.3, 1], [9, 4, 0.3, 0]]
    return F


def fake_cite(render):
    """A stand-in for scripts/standards_cite.py with the given render()."""
    return types.SimpleNamespace(render=render, own_entry=lambda row, page, judge=None: {
        "id": f"{row['case']}|{row['doc']}", "full": row["name"], "short": row["short"], "pin": str(page)})


class Evaluator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "fixture"
        cls.clean, cls.bad = build_fixture(cls.root)
        cls.index = json.loads((cls.root / "data" / "standards" / "index.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_eval(self, F, renderer=None):
        """The report on one drafter file; `renderer` stands in for standards_cite.py (None skips check e)."""
        with mock.patch.object(EV, "cite_module", return_value=renderer):
            return EV.evaluate({"LMA": copy.deepcopy(F)}, root=self.root, index=self.index)

    @staticmethod
    def details(rep, check, topic="r56"):
        return [d["detail"] for d in rep["defects"] if d["check"] == check and d["standard"] == topic]

    def test_clean_draft(self):
        rep = self.run_eval(self.clean)
        self.assertEqual(rep["defects"], [])
        self.assertTrue(any("Check e skipped" in n for n in rep["notes"]))
        J = rep["judges"]["LMA"]
        self.assertEqual(J["name"], "Africk")
        for tp in ("r12b6", "r56"):
            t = J["topics"][tp]
            self.assertEqual(set(t), {"scores", "score", "grade", "units", "extra_units", "defects"})
            self.assertEqual(t["grade"], "A", tp)
            self.assertEqual(t["score"], 1.0)
            self.assertIsNone(t["scores"]["e"])
            self.assertEqual({k for k, v in t["scores"].items() if v is not None}, set("abcdfgh"))
        self.assertEqual((J["topics"]["r12b6"]["units"], J["topics"]["r12b6"]["extra_units"]), (8, 1))

    @unittest.skipIf(EV.cite_module() is None, "scripts/standards_cite.py does not load")
    def test_clean_draft_on_the_reference_renderer(self):
        rep = self.run_eval(self.clean, renderer=EV.cite_module())
        self.assertEqual(rep["defects"], [])
        for tp in ("r12b6", "r56"):
            self.assertEqual(rep["judges"]["LMA"]["topics"][tp]["scores"]["e"], 1.0)

    def test_planted_defects(self):
        rep = self.run_eval(self.bad)
        t = rep["judges"]["LMA"]["topics"]
        self.assertEqual((t["r12b6"]["defects"], t["r12b6"]["grade"]), (0, "A"))
        self.assertIn(t["r56"]["grade"], ("C", "D", "F"))
        self.assertLess(t["r56"]["score"], 0.85)
        self.assertEqual({d["check"] for d in rep["defects"]}, set("abcdfgh"))
        for d in rep["defects"]:
            self.assertLessEqual({"judge", "standard", "para", "unit", "check", "detail"}, set(d))
            self.assertEqual(d["judge"], "LMA")
        want = {"a": ["does not hold the sentence", "not near page 4", "No source ruling holds the unit word for word"],
                "b": ["does not cite Douglass", "nearly repeats paragraph 0 unit 0"],
                "c": ["R. Doc. 12", "Plaintiff"],
                "d": ["The pin 999 for Celotex falls outside", "lacks a star", "has no case name", "do not cite Anderson at 250"],
                "f": ["page 40 is outside the ruling's 4 pages", "is Judge Vance's ruling, not Judge Africk's"],
                "g": ["latest date reads 2026-07-01", "not listed newest first", "counts 4 rulings and lists 5 sources", "index.json lists"],
                "h": ["names paragraph 9 to follow", "before paragraph 1 unit 0"]}
        for check, subs in want.items():
            got = self.details(rep, check)
            for s in subs:
                self.assertTrue(any(s in x for x in got), f"{check}: {s!r} not in {got}")

    @unittest.skipIf(EV.cite_module() is None, "scripts/standards_cite.py does not load")
    def test_planted_literal_citation_on_the_reference_renderer(self):
        rep = self.run_eval(self.bad, renderer=EV.cite_module())
        self.assertTrue(any("Literal text holds a citation (\"Id.\")" in x for x in self.details(rep, "e")))

    def test_renderer_output_is_checked(self):
        def render(paras, auth, own=None):
            return [[[("".join(s for s in segs if isinstance(s, str)).rstrip(". ") + "..", False)] for segs in us] for us in paras]
        rep = self.run_eval(self.clean, renderer=fake_cite(render))
        e = self.details(rep, "e", "r12b6")
        self.assertTrue(any("sets two periods" in x for x in e))
        self.assertTrue(any("does not contain the full form of" in x for x in e))
        self.assertLess(rep["judges"]["LMA"]["topics"]["r12b6"]["scores"]["e"], 0.5)

        def broken(paras, auth, own=None):
            raise RuntimeError("no renderer")
        rep = self.run_eval(self.clean, renderer=fake_cite(broken))
        self.assertTrue(any("render() fails on the draft" in x for x in self.details(rep, "e")))

    def test_id_alone_repeats_the_page(self):
        def draft(pin):
            F = copy.deepcopy(self.clean)
            T = F["topics"]["r12b6"]
            T["paras"] = [{"u": [{"s": ["A complaint must state a plausible claim. ", {"c": 0, "pin": "678", "sig": ""}, "."], "n": 1, "src": [[0, 2]], "lean": ""},
                                 {"s": ["The standard asks for more than a possibility. ", {"c": 0, "pin": pin, "sig": ""}, "."], "n": 1, "src": [[0, 2]], "lean": ""}]}]
            T["extra"] = []
            return F

        def render(paras, auth, own=None):
            return [[[("A complaint must state a plausible claim. ", False), ("Ashcroft v. Iqbal", True), (", 556 U.S. 662, 678 (2009).", False)],
                     [("The standard asks for more than a possibility. ", False), ("Id.", True)]]]
        e = self.details(self.run_eval(draft("678"), renderer=fake_cite(render)), "e", "r12b6")
        self.assertEqual(e, [])
        e = self.details(self.run_eval(draft("679"), renderer=fake_cite(render)), "e", "r12b6")
        self.assertTrue(any("does not contain the Id. form of Iqbal: \"Id. at 679\"" in x for x in e), e)

    def test_a_left_out_proposition(self):
        F = copy.deepcopy(self.clean)
        p1 = F["topics"]["r56"]["paras"][1]
        p1["u"] = [u for u in p1["u"] if not u["s"][0].startswith("The Court must draw")]
        b = self.details(self.run_eval(F), "b")
        self.assertTrue(any("(favorable); Judge Africk states it in 4 of the 4" in x for x in b), b)
        self.assertTrue(any("(noweigh)" in x for x in b), b)
        self.assertTrue(any("does not cite Reeves" in x for x in b), b)

    def test_a_unit_marked_with_the_wrong_lean(self):
        F = copy.deepcopy(self.clean)
        F["topics"]["r56"]["paras"][1]["u"][0]["lean"] = "m"
        b = self.details(self.run_eval(F), "b")
        self.assertTrue(any("marked lean \"m\"" in x and "lean \"o\"" in x for x in b), b)

    def test_case_specific_text(self):
        F = copy.deepcopy(self.clean)
        F["topics"]["r12b6"]["paras"][2]["u"].append(
            {"s": ["Here, the Court finds that Bayou Tugs has stated a claim. ", {"rec": "R. Doc. No. 12"}, "."],
             "n": 1, "src": [[0, 3]], "lean": ""})
        c = self.details(self.run_eval(F), "c", "r12b6")
        self.assertTrue(c)
        self.assertTrue(any("R. Doc. No. 12" in x for x in c), c)

    def test_notes_for_a_broken_file(self):
        with mock.patch.object(EV, "cite_module", return_value=None):
            rep = EV.evaluate({"XYZ": {"v": None, "judge": "XYZ", "topics": {}, "error": "Expecting value"}}, root=self.root, index=self.index)
        notes = " ".join(rep["notes"])
        self.assertIn("XYZ: schema version None, not 1: Expecting value.", notes)
        self.assertIn("XYZ: index.json does not list the judge.", notes)
        self.assertIsNone(rep["judges"]["XYZ"]["score"])

    def test_grades(self):
        self.assertEqual(EV.grade_of(0.97, {"a": 1.0, "e": None}), "A")
        self.assertEqual(EV.grade_of(0.97, {"a": 0.84}), "B")
        self.assertEqual(EV.grade_of(0.97, {"a": 0.59}), "C")
        self.assertEqual(EV.grade_of(0.88, {"a": 1.0}), "B")
        self.assertEqual(EV.grade_of(0.70, {"a": 1.0}), "D")
        self.assertEqual(EV.grade_of(0.50, {"a": 1.0}), "F")
        self.assertAlmostEqual(sum(EV.WEIGHTS.values()), 1.0)

    def test_command_line(self):
        out = Path(self.tmp.name) / "eval.json"
        buf = io.StringIO()
        with mock.patch.object(EV, "cite_module", return_value=None), contextlib.redirect_stdout(buf):
            code = EV.main(["--dir", str(self.root / "data" / "standards"), "--root", str(self.root), "--out", str(out), "--defects", "3"])
        self.assertEqual(code, 0)
        rep = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(set(rep["judges"]), {"LMA"})
        self.assertTrue(rep["defects"])
        self.assertIn("LMA    r56", buf.getvalue())
        self.assertIn("more in the JSON report", buf.getvalue())
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir(exist_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(EV.main(["--dir", str(empty), "--root", str(self.root), "--out", ""]), 1)


class Coverage(unittest.TestCase):
    def test_coverage_on_the_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            build_fixture(root)
            rep = EV.coverage(root=root, texts=root / "opinions_text", unmatched=0)
            r12 = rep["topics"]["r12b6"]
            cell = r12["judges"]["LMA"]
            self.assertEqual(cell["rulings"], 5)
            self.assertGreater(cell["para_share"], 0.9)
            self.assertLess(cell["sent_share"], 1.0)       # the older wording of the inference sentence states no proposition
            props = {p["key"]: p for p in r12["props"]}
            self.assertEqual((props["plausible"]["rulings"], props["true"]["rulings"]), (5, 3))
            self.assertIn("556 U.S. 662", [a[0] for a in props["plausible"]["auth"]])
            self.assertEqual(set(rep["topics"]["r56"]["judges"]), {"LMA", "SSV"})
            # a ruling a magistrate judge signed is left out
            (root / "data" / "magistrates.json").write_text(json.dumps({"opinions": [{"case": "2:25-cv-01101", "doc": "12", "mj": "DPC"}]}),
                                                          encoding="utf-8")
            rep = EV.coverage(root=root, texts=root / "opinions_text", unmatched=0)
            self.assertEqual(rep["topics"]["r12b6"]["judges"]["LMA"]["rulings"], 4)

    def test_measured(self):
        def prop(key, judges, share, auth=()):
            return {"key": key, "judges": judges, "active_share": share, "auth": [[a, "", 1] for a in auth]}
        block = {"topics": {
            "r56": {"active_judges": 8, "judges": dict.fromkeys("ABCDEFGH", {}),
                    "props": [prop("a", 7, 0.75, ("477 U.S. 317", "477 U.S. 242", "x", "y")), prop("b", 2, 0.25)]},
            "r12f": {"active_judges": 4, "judges": dict.fromkeys("ABCD", {}), "props": [prop("x", 4, 0.5)]}}}
        wide = {"topics": {
            "r56": {"active_judges": 10, "judges": dict.fromkeys("ABCDEFGHIJ", {}), "props": [prop("a", 9, 0.8), prop("b", 5, 0.6, ("z",))]},
            "r12f": {"active_judges": 5, "judges": dict.fromkeys("ABCDE", {}), "props": [prop("x", 5, 0.6)]},
            "fees": {"active_judges": 2, "judges": dict.fromkeys("ABCD", {}), "props": [prop("lodestar", 3, 1.0, ("w",))]}}}
        m = EV.measured(block, wide)
        self.assertEqual(m[("r56", "a")], (9, True, ("477 U.S. 317", "477 U.S. 242", "x")))
        self.assertEqual(m[("r56", "b")], (5, False, ("z",)))         # the sections decide core when six judges write there
        self.assertEqual(m[("r12f", "x")], (5, True, ()))              # else every paragraph that states law
        self.assertEqual(m[("fees", "lodestar")], (3, True, ("w",)))  # else the share of the judges who write on it
        buf = io.StringIO()
        EV.print_measured(m, out=buf)
        self.assertIn("('r56', 'a'): (9, True, ('477 U.S. 317', '477 U.S. 242', 'x')),", buf.getvalue())


# ---------------------------------------------------------------------------------------------------------------
# Wordings from the district judges' written rulings: "standard.key" -> sentences (PDF spacing kept as read).

WORDINGS = {
    "r12b6.rule": [
        "Rule 12(b)(6) permits dismissal when a party “ fail[s] to state a claim upon which relief can be granted.”",
        "The Federal Rules of Civil Procedure permit a defendant to seek a dismissal of a complaint based on the “failure to state a claim upon which relief can be granted.”",
    ],
    "r12b6.rule8": [
        "A complaint must contain a short and plain statement of the claim showing that the plaintiff is entitled to relief.",
        "The complaint must “give the defendant fair notice of what the claim is and the grounds upon which it rests.”",
    ],
    "r12b6.plausible": [
        "Ultimately, “[t]o survive a motion to dismiss” under Rule 12(b)(6), “a complaint must contain sufficient factual matter, accepted as true, to ‘state a claim to relief that is plausible on its face.’”",
        "Together, these rules demand “sufficient factual matter, accepted as true, to state a claim to relief that is plausible on its face.”",
    ],
    "r12b6.facial": [
        "A claim is facially plausible when the plaintiff has pleaded facts that allow the court to “draw the reasonable inference that the defendant is liable for the misconduct alleged.”",
        "A claim is plausible on its face “when the pleaded factual content allows the court to draw the reasonable inference that the defendant is liable for the misconduct alleged.”",
    ],
    "r12b6.speculative": [
        "Pro se plaintiffs are held to a more lenient standard when the Court analyzes a complaint, but they “must still plead factual allegations that raise the right to relief above the speculative level.”",
        "If factual allegations are insufficient to raise a right to relief above the speculative level, or if it is apparent from the face of the complaint that there is an “insuperable” bar to relief, the claim must be dismissed.",
    ],
    "r12b6.labels": [
        "A complaint is insufficient if it contains merely “‘naked assertion[s]’ devoid of ‘further factual enhancement.’ ” Id. (quoting Twombly, 550 U.S. at 557).",
        "Mere “labels and conclusions or a formulaic recitation of the elements of a cause of action will not do,” and a plaintiff cannot rely on “naked assertions devoid of further factual enhancement.”",
    ],
    "r12b6.nodetail": [
        "A complaint need not contain detailed factual allegations, but it must offer more than mere labels, legal conclusions, or formulaic recitations of the elements of a cause of action.",
        "It need not contain “detailed factual allegations,” but it must go beyond “‘labels and conclusions’ or ‘a formulaic recitation of the elements of a cause of action.’”",
    ],
    "r12b6.true": [
        "In deciding a Rule 12(c) motion, the court must determine whether the complaint, viewed in the light most favorable to the plaintiff, states a valid claim for relief.",
        "In considering a Rule 12(b)(6) motion, courts must “accept all well-pleaded facts as true and view all facts in the light mo st favorable to the plaintiff.”",
    ],
    "r12b6.conclusions": [
        "However, the court is not bound to accept as true legal conclusions couched as factual allegations.",
        "However, the foregoing tenet is inapplicable to legal conclusions.",
    ],
    "r12b6.possibility": [
        "A legally sufficient complaint must establish more than a “sheer possibility” that the party’s claim is true.",
        "Thus, if the facts pleaded in the complaint “do not permit the court to infer more than the mere possibility of misconduct, the complaint has alleged – but it has not ‘shown’ – ‘that the pleader is entitled to relief.’”",
    ],
    "r12b6.scope": [
        "A court’s inquiry as to whether a plaintiff has stated a claim to relief is limited to the “four corners of a complaint.”",
        "In considering a motion to dismiss, a court typically must limit itself to the pleadings and their attachments.",
    ],
    "r12b6.bar": [
        "“Dismissal is appropriate when the complaint on its face shows a bar to relief.”",
        "If factual allegations are insufficient to raise a right to relief above the speculative level, or if it is apparent from the face of the complaint that there is an “insuperable” bar to relief, the claim must be dismissed.",
    ],
    "r12b6.prose": [
        "Erickson v. Pardus, 551 U.S. 89, 94 (2007). “[A] pro se complaint, however inartfully pleaded, must be held to less stringent standards than formal pleadings drafted by lawyers.”",
        "Therefore, even a liberally construed pro se complaint “must set forth facts giving rise to a claim on which relief may be granted.”",
    ],
    "r56.rule": [
        "Summary judgment is appropriate where there is no genuine issue of material fact, and the moving party is entitled to judgment as a matter of law.",
        "Rather, its burden remains the same as if the motion was opposed; the moving party must demonstrate that there is no genuine dispute of material fact and that they are entitled to judgment as a matter of law.",
    ],
    "r56.material": [
        "A fact is “material” if its resolution in favor of one party may affect the outcome of the case.",
        "Further, a fact is “material” if it “ might affect the outcome of the suit under the governing law.”",
    ],
    "r56.genuine": [
        "A genuine issue of material fact exists when the “evidence is such that a reasonable jury could return a verdict for the nonmoving party.”",
        "If the record, as a whole, “could not lead a rational trier of fact to find for the non-moving party,” then no genuine issue of fact exists, and the moving party is ent itled to judgment as a matter of law.",
    ],
    "r56.favorable": [
        "On competing motions for summary judgment the c ourt “review[s] each party’s motion independently, viewing the evidence and inferences in the light most f avorable to the nonmoving party.”",
        "Furthermore, a court must assess the evidence, review the facts, an d draw any appropriate inferences based on the evidence in the light most favorable to the party opposing summary judgment.",
    ],
    "r56.noweigh": [
        "When evaluating whether a dispute as to any material fact exists, a court considers “all of the evidence in the record but refrain[s] from making credibility determinations or weighing the evidence.”",
        "In ruling on a su mmary-judgment motion, a court may not resolve credibility issues or weigh evidence.",
    ],
    "r56.burden": [
        "The movant has the initial burden to show that there is no genuine dispute of material fact.",
        "The party seeking summary judgment has the initial burden of showing the absence of a genuine issue of material fact by pointing out the record contains no support for the non-moving party’s claim.",
    ],
    "r56.trialburden": [
        "If the dispositive issue is one in which the moving party will bear the burden of proof at trial, the moving party “must come forward with evidence which would entitle it to a directed verdict if the evidence went uncontroverted at trial.”",
        "The moving party “must come forward with evidence which would ‘entitle it to a directed verdict if the evidence went uncontroverted at trial.’”",
    ],
    "r56.absence": [
        "The party seeking summary judgment need not produce evidence negating the existence of a material fact; it need only point out the absence of evidence supporting the other party’s case.",
        "“The moving party bears the burden of identifying an absence of evidence to support the nonmoving party's case.”",
    ],
    "r56.specific": [
        "Moreover, the nonmoving party may not rest upon mere allegations or denials in its pleadings.",
        "The burden then shifts to the nonmovant to come forward with specific material facts showing there is a genuine dispute for trial.",
    ],
    "r56.conclusory": [
        "Uns ubstantiated assertions, conclusory allegations, and merely colorable factual bases ar e insufficient to defeat a motion for summary judgment.",
        "The nonmovant’s burden is not satisfied by “conclusory allegations, by unsubstantiated assertations, or by only a scintilla of evidence.”",
    ],
    "r56.mandate": [
        "Summary judgment is also appropriate if the party opposing the motion fails to establish an essential element of her case.",
        "Summary judgment is appropriate if the non-movant “fails to make a showing sufficient to establish the existence of an element essential to that party ’s case.”",
    ],
    "r56.unopposed": [
        "In the Fifth Circuit, a district court may not grant a “default” summary judgment on the ground that it is unopposed.",
        "If the nonmovant fails to respond to the motion, a court may not “enter a ‘default’ summary judgment” for the movant, however a court is permitted “to accept [movant’s] evidence as undisputed.”",
    ],
    "r12b1.rule": [
        "Rule 12(b)(1) permits a party to raise the defense of lack of subject matter jurisdiction at any time.",
        "A motion to dismiss under Fed. R. Civ. P. 12(b)(1) challenges the subject matter jurisdiction of a federal district court.",
    ],
    "r12b1.power": [
        "A case is properly dismissed pursuant to Rule 12(b)(1) “ for lack of subject-matter jurisdiction when the court lacks the statutory or constitutional power to adjudicate the case.”",
        "Thus, under Rule 12(b)(1), “[a] case is properly dismissed for lack of subject matter jurisdiction when the court lacks the statutory or constitutional power to adjudicate the case.”",
    ],
    "r12b1.limited": [
        "Federal Courts are courts of limited jurisdiction, possessing only the authority granted by the United States Constitution and conferred by the United States Congress.",
        "“Federal courts are courts of limited jurisdiction” and “may not exercise jurisdiction absent a statutory basis.”",
    ],
    "r12b1.burden": [
        "“The removing defendant bears the burden of demonstrating federal subject matter jurisdiction exists” and that removal was thus proper.",
        "When opposing a 12(b)(1) motion, as at all other times, the party asserting jurisdiction bears the burden to prove that the Court has jurisdiction.",
    ],
    "r12b1.bases": [
        "In considering a factual challenge to subject matter jurisdiction, the court may rely on the complaint, the undisputed facts in the record, and the court’s resolution of disputed facts to satisfy itself of its power to hear the case.",
        "Lack of subject matter jurisdiction may be determined from (1) the complaint; (2) the complaint and undisputed facts found in the record; or (3) the complaint, undisputed facts, and the court’s resolution of disputed facts.",
    ],
    "r12b1.first": [
        "Courts are to consider a Rule 12(b)(1) jurisdictional argument before addressing any arguments on the merits.",
        "When a Rule 12(b)(1) motion challenging subject matter jurisdiction is filed in conjunction with other Rule 12 motions, the court must consider the Rule 12(b)(1) jurisdictional attack before addressing the merits.",
    ],
    "r12b1.mustdismiss": [
        "“If the court determines at any time that it lacks subject-matter jurisdiction, the court must dismiss the action.”",
        "“Therefore, federal courts must dismiss lawsuits whenever it appears that subject matter jurisdiction is lacking.”",
    ],
    "r12b1.certain": [
        "Ultimately, a motion to dismiss for lack of subject matter jurisdiction “should be granted only if it appears certain that the plaintiff cannot prove any set of facts in support of his claim that would entitle him to relief.”",
        "“A motion to dismiss for lack of subject-matter jurisdiction should be gran ted only if it appears certain that the plaintif f cannot prove any set of facts in support of his claims entitling him to relief.”",
    ],
    "r12b1.weigh": [
        "The Fifth Circuit has held that when subject matter jurisdiction is challenged, the district court is “free to weigh the evidence and resolve factual disputes in order to satisfy itself that it has the power to hear the case.”",
        "“Jurisdictional issues are for the court—not a jury—to decide, [regardless of] whether they hinge on legal or factual determinations;” thus, the court is “free to weigh the evidence.”",
    ],
    "r12b1.attack": [
        "A motion to dismiss for lack of subject matter jurisdiction may be a “facial attack” or a “factual attack.”",
        "The motion raises a factual attack if “the defendant submits affidavits, testimony, or other evidentiary materials.”",
    ],
    "r12b1.standing": [
        "The Supreme Court has established that the “irreducible constitutional minimum” of standing consists of three elements.",
        "An injury in fact is “an invasion of a legally protected interest which is (a) concrete and particularized and (b) actual or imminent, not conjectural or hypothetical.”",
    ],
    "r12b1.diversity": [
        "For diversity jurisdiction to exist, the amount in controversy must exceed $75,000, and there must be complete diversity between plaintiffs and defendants.",
        "Pursuant to 28 U.S.C. § 1332, federal district courts also have original jurisdiction over all civil matters in which the plaintiffs are citizens of different states from the defendants and the amount in controversy exceeds $75,000.",
    ],
    "r12b2.burden": [
        "The plaintiff has the burden of showing that the Court has jurisdiction over the defendant when a nonresident defendant files a motion to dismiss for lack of personal jurisdiction.",
        "In a 12(b)(2) motion to dismiss for lack of personal jurisdiction, “the plaintiff bears the burden of establishing jurisdiction, but need only present prima facie evidence.”",
    ],
    "r12b2.prima": [
        "When the Court rules on the jurisdictional question without conducting an evidentiary hearing, the plaintiff bears the burden of establishing a prima facie case that the Court has jurisdiction over a defendant.",
        "The plaintiff need not, however, establish jurisdiction by a preponderance of the evidence; a prima facie showing suffices.",
    ],
    "r12b2.taketrue": [
        "At this juncture, all uncontroverted allegations in the complaint are taken as true with all conflicts resolved in the plaintiff’s favor.",
        "A court must accept as true that party’s uncontroverted allegations and resolve in its favor all conflicts between the facts contained in the parties ’ affidavits and other documentation.",
    ],
    "r12b2.twostep": [
        "The Louisiana long arm statute “extends to the limits allowed by Due Process.”",
        "The limits of the Louisiana long-arm statute are coextensive with constitutional due process limits.",
    ],
    "r12b2.minimum": [
        "And the “minimum contacts” analysis looks to the defendant's contacts with the forum state itself, not the defendant's contacts with persons who reside there.",
        "This requirement of minimum contacts ensures that the defendant “purposefully availed” itself of the benefits of the forum state such that it could “reasona bly anticipate being haled into court there.”",
    ],
    "r12b2.kinds": [
        "There are two categories of personal jurisdiction: general and specific.",
        "There are two types of jurisdiction: general jurisdiction and specific jurisdiction.",
        "“Minimum contacts” can be established through specific jurisdiction or general jurisdiction.",
    ],
    "r12b2.general": [
        "General jurisdiction will attach, even if the act or transaction sued upon is unrelated to the defendant’s contacts with the forum state, if the defendant has engaged in “continuous and systematic” activities in the forum state.",
        "“For an individual, the paradigm forum for the exercise of general jurisdiction is the individual’s domicile; for a corporation, it is an equivalent place, one in which the corporation is fairly regarded as at home.”",
    ],
    "r12b2.specific": [
        "First, to evaluate minimum contacts, we ask if the defendant “purposely directed its activities toward the forum state or purposefully availed itself of the privileges of conducting activities there.”",
        "Specific jurisdiction exists when a defendant’s contacts with the forum state arise from, or are directly related to, the plaintiff’s cause of action.",
    ],
    "r12b2.essential": [
        "“Personal jurisdiction is ‘an essential element of the jurisdiction of a district court, without which the court is powerless to proceed to an adjudication.’”",
        "Indeed, personal jurisdiction is “an essential element of the jurisdiction of a district court, without which the court is powerless to proceed to an adjudication.”",
    ],
    "r12b3.rule": [
        "Title 28, United States Code, Section 1406(a) allows a district court to transfer a case from a district in which venue is impro per to another district in which venue is proper if such transfer “is in the interest of justice.”",
        "The decision of whether to transfer venue under § 1406(a) is discretionary.",
    ],
    "r12b5.rule": [
        "Pursuant to Federal Rule of Civil Procedure 12(b)(5), a party may request that the Court dismiss a case for insufficient service of process.",
        "A 12(b)(5) motion turns on the legal sufficiency of the service of process.",
    ],
    "r12b5.void": [
        "Further, “In the absence of valid service of process, proceedings against a party are void.”",
        "“In the absence of valid service of process, proceedings against a party are void.”",
    ],
    "r12b5.burden": [
        "“When service of process is challenged, the serving party bears the burden of proving its validity or good cause for failure to effect timely service.”",
        "In the face of a Rule 12(b)(5) challenge, the party responsible for service bears the burden of establishing that service was valid.",
    ],
    "r12b5.rule4m": [
        "Thus, a Court faced with a defendant’s Rule 12(b)(4) or 12(b)(5) motion to dismiss for failure to timely serve must undertake a two-part inquiry under Rule 4(m).",
        "Even absent a showing of good cause, a court has the discretion to extend the deadline to serve process.",
    ],
    "r12b5.discretion": [
        "A district court has broad discretion to dismiss an action pursuant to Rule 12(b)(5) for insufficient service of process.",
        "District courts have broad discretion in determining whether to dismiss for ineffective service of process.",
    ],
    "r12c.rule": [
        "Rule 12(c) provides that a party may file for a motion for judgment on the pleadings once “the pleadings are closed—but early enough not to delay trial.”",
        "Motions under Rule 12(c) may be filed only “after the pleadings are closed.”",
    ],
    "r12c.same": [
        "A Rule 12(c) motion is subject to the same standard that is applicable to a Rule 12(b)(6) motion to dismiss for failure to state a claim.",
        "“A motion for judgment on the pleadings under Rule 12(c) [of the Federal Rules of Civil Procedure] is subject to the same standard as a motion to dismiss under Rule 12(b)(6).”",
    ],
    "r12c.purpose": [
        "Such motions are “designed to dispose of cases where the material facts are not in dispute and a judgment on the merits can be rendered by looking to the substance of the pleadings and any judicially noticed facts.”",
        "“Judgment on the pleadings is appropri ate only if material facts are not in dispute and questions of law are all that remain.”",
    ],
    "r12c.plausible": [
        "So, to survive a Rule 12(c) motion, “ a complaint must contain sufficient factual matter, accepted as true, to ‘state a claim to relief that is plausible on its face.’”",
        "While the Court must accept the factual allegations in the pleadings as true, the “plaintiff must plead ‘enough facts to state a claim to relief that is plausible on its face.’”",
    ],
    "r12c.true": [
        "At this stage, the Court “accepts all well-pleaded facts as true.”",
        "In deciding a motion under Rule 12(c), the Court must determine whether the complaint, viewed in the light most favorable to the non-moving party, states a valid claim for relief.",
    ],
    "r12e.rule": [
        "“The motion must be made before filing a responsive pleading and must point out the defects complained of and the details desired.”",
        "A Rule 12(e) motion “must be made before filing a responsive pleading and must point out the defects complained of and the details desired.”",
    ],
    "r12e.rule8": [
        "“A court should only grant a more definite statement when the complaint is ‘so excessively vague and ambiguous to be unintelligible and as to prejudice the defendant seriously in attempting to answer it.’”",
        "“ Given the liberal pleading standard set forth in Rule 8(a), Rule 12(e) motions are disfavored.”",
    ],
    "r12f.rule": [
        "Rule 12(f) permits a court to strike “from any pleading an insufficient defense or any redundant, immaterial, impertinent, or scandalous matter.”",
        "Under Federal Rule of Civil Procedure 12(f), “[t]he court may strike from a pleading an insufficient defense or any redu ndant, immaterial, impertinent, or scandalous matter.”",
    ],
    "r12f.disfavored": [
        "However, motions to strike under Rule 12(f) are disfavored and “should be used sparingly by the courts” because they are considered a “drastic remedy to be resorted to only when required for the purposes of justice.”",
        "Fed. R. Civ. P. 12(f). “[M]otions to strike are viewed with disfavor and infrequently granted.”",
    ],
    "r12f.prejudice": [
        "Additionally, the moving party must generally make a showing of prejudice before a motion to strike is granted.",
        "Such a motion may be appropriate, however, “when the allegations are prejudicial to the opposing party or immaterial to the lawsuit,” such as “when the challenged allegations do not bear on the subject matter of the litigation.”",
    ],
    "r9b.rule": [
        "However, Federal Rule of Civil Procedure 9(b) imposes a heightened pleading standard on allegations of fraud: “In alleging fraud or mistake, a party must state with particularity the circumstances constituting fraud or mistake.",
        "Though the second sentence of Rule 9(b) relaxes the particularity requirement for conditions of the mind, case law amply demonstrates that pleading scienter requires more than a simple allegation that the defendant had fraudulent intent.",
    ],
    "r9b.who": [
        "Put simply, complying with Rule 9(b) requires a plaintiff to “set fo rth the ‘who, what, when, where, and how’ of the alleged fraud.”",
        "In short, the plaintiff must “ set forth the who, what, when, where, and how of the alleged fraud.”",
    ],
    "r9b.specify": [
        "In the Fifth Circuit, this requires the plaintiff to “specify the statements contended to be fraudulent, identify the speaker, state when and where the statements were made, and explain why the statements were fraudulent.”",
        "In the Fifth Circuit, a plaintiff asserting fraud must “specify the statements contended to be fraudulent, identify the speaker, state when and where the statements were made, and explain why the statements were fraudulent.”",
    ],
    "remand.removal": [
        "A defendant may remove a civil action filed in a state court if a federal court would have had original jurisdiction over the issue, including any issue that arises under federal law.",
        "Generally, removal jurisdiction is governed by 28 U.S.C. § 1441(a), which provides:",
    ],
    "remand.burden": [
        "“The party seeking to remove bears the burden of showing that federal jurisdiction exists and that removal was proper.”",
        "The removing party bears the burden of proving federal diversity jurisdiction.",
    ],
    "remand.strict": [
        "District Courts must “strictly construe[]” the removal statute, and any doubt in the propriety of removal must be resolved in favor of remand.",
        "“Any ‘doubts regarding whether removal jurisdiction is proper should be resolved against federal jurisdiction.’”",
    ],
    "remand.time": [
        "[Courts] evaluate the objective merits of removal at the time of removal, irrespective of the fact that it might ultimately be determin ed that removal was improper.”",
        "To determine whether jurisdiction is present for removal, a court must consider the claims in the state court petition as they existed at the time of removal.",
    ],
    "remand.fedq": [
        "Pursuant to 28 U.S.C. § 1331, a district court has subject matter jurisdiction over “all civil actions arising under the Constitution, laws, or treaties of the United States.”",
        "Thus, district courts have federal question jurisdiction over “all civil actions arising under the Constitution, laws, or treaties of the United States.”",
    ],
    "remand.diversity": [
        "Removal of a case to federal court requires complete diversity.",
        "Federal diversity jurisdiction under 28 U.S.C. § 1332 exists where there is complete diversity of citizenship of the parties, and where the amount in controversy exceeds the sum or value of $75,000, exclusive of interest and costs.",
    ],
    "remand.amount": [
        "Instead, courts understand pleadings in compliance with Article 893 as stating an indeterminate amount of damages.",
        "In that case, removal is proper if the district court finds, by a preponderance of the evidence, that the amount in controversy exceeds $75,000.",
    ],
    "remand.timely": [
        "This filing must occur within 30 days after the defendant receives “a copy of an amended pleading, motion, order or other paper from which it may first be ascertained” that the case is removable.",
        "There are two ways in which a 30-day removal clock begins to run.",
    ],
    "remand.forum": [
        "The 5th Circuit appears to have sanctioned the possibility that a non-forum defendant may remove an otherwise removable case even when a named defendant who has yet to be “properly joined and served” is a citizen of the forum state.",
        "Simply put, an action may not be removed if there are any properly served and properly joined forum defendants.",
    ],
    "remand.lackjur": [
        "A district court must remand a case to state court if, at any time before final judgment, it appears that the court lacks subject matter jurisdiction.",
        "Remand is proper at any time the Court lacks subject-matter jurisdiction.",
    ],
    "remand.limited": [
        "Federal courts are courts of limited jurisdiction.",
        "Thus, the Court “must presume that a suit lies outside [its] jurisdiction, and the burden of establishing federal jurisdiction rests on the party seeking [removal].”",
    ],
    "remand.postremoval": [
        "It is well settled that once jurisdiction is properly established, subsequent events will generally not divest the court of jurisdiction.",
        "The court may only consider post-removal stipulations which seek to clarify, rather than reduce, plaintiff’s demand after removal.",
    ],
    "remand.join1447e": [
        "Although the Fifth Circuit decided Hensgens before the enactment of § 1447(e), the court has subsequently approved the application of the Hensgens factors to a § 1447(e) case.",
        "When a plaintiff’s amendment after removal would destroy subject matter jurisdiction, 28 U.S.C. § 1447(e) applies.",
    ],
    "joinder.ways": [
        "Improper joinder exists in the following scenarios: “(1) actual fraud in the pleading of jurisdictional facts, or (2) inability of the plaintiff to establish a cause of action against the nondiverse party in state court.”",
        "The defendant can demonstrate improper joinder by showing either (1) actual fraud in the pleading of jurisdictional facts, or (2) the inability of the plaintiff to establish a cause of action against the nondiverse defendant in state court.",
    ],
    "joinder.test": [
        "Joinder of a non-diverse party is improper if there is no reasonable basis to predict that the plaintiff might be able to recover against that party.",
        "Under the second prong, joinder is improper if “there is no reasonable basis for the district court to predict that the plaintiff might be able to recover against an in-state defendant.”",
    ],
    "joinder.r12b6": [
        "If a plaintiff can survive a 12(b)(6) challenge, then “there is no improper joinder.”",
        "If a court determines that the forum party has been improperly joined under a Rule 12(b)(6)-type analysis, that party must be dismissed without prejudice.",
    ],
    "joinder.pierce": [
        "Where a plaintiff has stated a claim, but has misstated or omitted discrete and undisputed facts that would preclude recovery, the Court may, in its discretion, pierce the pleadings and conduct a summary inquiry.",
        "The Fifth Circuit has cautioned that “a summary inquiry is appropriate only to identify the presence of discrete and undisputed facts that would preclude plaintiff’s recovery against the in-state defendant.”",
    ],
    "joinder.heavy": [
        "Accordingly, “[t]he burden of persuasion on those who claim fraudulent joinder is a heavy one.”",
        "“The party seeking removal bears a heavy burden of proving that joinder of the in-state party was improper.”",
    ],
    "arbitration.policy": [
        "Considering the policy favoring arbitration, the court generally “resolve[s] doubts concerning the scope of coverage of an arbitration clause in favor of arbitration.”",
        "The Federal Arbitration Act, 9 U.S.C. § 2, reflects a strong federal policy favoring arbitration.",
    ],
    "arbitration.twostep": [
        "First, “the court must determine whether the parties agreed to arbitrate the dispute.”",
        "The first step is to determine whether the parties agreed to arbitrate the dispute in question.",
    ],
    "arbitration.external": [
        "The second step requires the court to determine “whether legal constraints external to the parties’ agreement foreclosed the arbitration of those claims.”",
        "Under the second step, a court determines whether “any fed eral statute or policy renders the claims nonarbitrable.”",
    ],
    "arbitration.statelaw": [
        "The Court applies ordinary principles of state contract law to determine whether the parties have a valid agreement to arbitrate.",
        "If these four requirements are met, “arbitration agreements and clauses are to be enforced unless they are invalid under principles of state law that govern all contracts.”",
    ],
    "arbitration.faa": [
        "The “plain statutory text” of Section 3 of the FAA “requires” the Court to “stay [this] proceeding” if “any issue” must be arbitrated.",
        "Under the FAA, a written agreement to arbitrate “shall be valid, irrevocable, and enforceable, save upon such grounds as exist at law or in equity for the revocation of any contract.”",
    ],
    "arbitration.convention": [
        "A court must compel arbitration if four criteria are met: (1) there is a written agreement to arbitrate the matter; (2) the agreement provides for arbitration in a Convention signatory nation; (3) the agreement arises out of a commercial legal relationship; and (4) a party to the agreement is not an American citizen.",
        "In determining whether the Convention requires compelling arbitration in a given case, courts conduct only a very limited inquiry.",
        "I n applying the Convention, the Fifth Circuit has held that it “contemplates a very limited inquiry by courts when considering a motion to compel arbitration.”",
    ],
    "daubert.rule702": [
        "Furthermore, Rule 702 requires that “[an] expert’s opinion reflect[ ] a reliable application of the principles and methods to the facts of the case.”",
        "(c) the testimony is the product of reliable principles and methods; and (d) the expert’s opinion reflects a reliable application of the principles and methods to the facts of the case.",
    ],
    "daubert.gatekeeper": [
        "As the gate keeper, a district judge must “extract evidence tainted by farce or fiction.",
        "Ultimately, a court should not allow its “gatekeeper” role to supersede the traditional adversary system, or the jury's place within that system.",
    ],
    "daubert.burden": [
        "When expert testimony is challenged under Rule 702 and Daubert, the burden of proof rests with the party seeking to present the testimony.",
        "The party offering the expert testimony bears the burden of proving its reliability and relevance by a preponderance of the evidence.",
    ],
    "daubert.factors": [
        "Although the question of whether a study has been subjected to peer review and publication is relevant, it is “not dispositive” or the “sine qua non of admissibility.”",
        "First, the methods employed by EMSL to analyze the soil samples for asbestos, identify the asbestos type, and quantify asbestos in the samples are all generally accepted methods within the scientific community.",
    ],
    "daubert.flexible": [
        "Rather, courts “have considerable leeway in deciding in a particular case how to go about determining whether particular expert testimony is reliable.”",
        "The reliability inquiry must remain flexible, however, as “not every Daubert factor will be applicable in every situation; and a court has discretion to consider other factors it deems relevant.”",
    ],
    "daubert.fit": [
        "Expert testimony “assist[s] the trier of fact” if it “‘bring[s] to the jury more than the lawyers can offer in argument.’”",
        "The Fifth Circuit has repeatedly observed: “Assisting the trier of fact means ‘the trial judge ought to insist that a proffered expert bring to the jury more than the lawyers can offer in argument.’”",
    ],
    "daubert.crossexam": [
        "A district court’s gatekeeper function does not replace the traditional adversary system or the role of the jury within this system.",
        "Rejection of expert testimony is the exception rather than the rule, and the court's role as gatekeeper “does not replace the traditional adversary system and the place of the jury within the system.”",
    ],
    "daubert.weight": [
        "As a general rule, “[q]uestions relating to the bases and sources of an expert ’s opinions affecting the weight to be assigned that opinion rather than its admissibility should be left for the jury’s consideration.”",
        "A witness qualified as an expert is not strictly confined to his ar ea or practice but may te stify regarding related applications; a lack of specialization goes to the weight, not the admissibility of the opinion.",
    ],
    "daubert.discretion": [
        "“Both the determination of reliability itself and the factors taken into account are left to the discretion of the district court consistent with its gatekeeping function under [Rule] 702.”",
        "District courts “have broad discretion in deciding the admissibili ty of expert testimony” under Rule 702 of the Federal Rules of Evidence.",
    ],
    "daubert.speculation": [
        "“‘Fundamentally unsupported’ opinions ‘offer no expert assistance to the trier of fact’ and should be excluded.”",
        "The purpose of the reliability requirement is to exclude expert testimony based merely on subjective belief or unsupported speculation.",
    ],
    "daubert.method": [
        "The reliability inquiry requires a court to assess whether the reasoning or methodology underlying the expert’s testimony is valid.",
        "First, the court determines whether the expert testimony is reliable, whic h involves an assessment of whether the reasoning or methodology underlying the expert’s testimony is valid.",
    ],
    "daubert.legal": [
        "“[A]n expert may never render conclusions of law,”62 as that “would constitute an invasion of ‘the province of the court to determine the applicable law and to instruct the jury as to that law.’”",
        "But “this rule does not allow an expert to render conclusions of law.”",
    ],
    "daubert.rule37c": [
        "Rule 37(c)(1) allows an expert witness to testify even if a party failed to properly provide information or identify the witness pursuant to Rule 26(a) so long as this failure “was substantially justified or is harmless.”",
        "The Fifth Circuit has outlined a four-factor standard to determine whether the failure to meet Rule 26 disclosure requirements was substant ially justified or is harmless.",
    ],
    "daubert.disclosure": [
        "Experts ‘retained or specially employed to provide expert testimony in the case, ’ also known as retained experts, must provide a written report that meets certain criteria.”",
        "Those experts are those that are “retained or specially employed to provide expert testimony.”",
    ],
    "daubert.causation": [
        "“Scientific knowledge of the harmful level of exposure to a chemical, plus knowledge that the plaintiff was exposed to such quantities, are minimal facts necessary to sustain the plaintiffs’ burden.”",
        "“General causation is whether a substance is capable of causing a particular injury or condition in the general populati on, while specific ca usation is whether a substance caused a particular individual’s injury.”",
    ],
    "limine.rule403": [
        "Fed. R. Evid. 403. “[T]o warrant exclusion, the danger of unfair prejudice—on this ground or any other —must substantially outweigh the probative value of the evidence.",
        "Finally, Westinghouse has not shown that the probative value of the evidence is substantia lly outweighed by a danger of unfair prejudice.",
    ],
    "injunction.factors": [
        "Finally, the fourth element one seeking a preliminary injunction must establish is that granting the injunction will not disserve the public interest.",
        "The standards for a preliminary injunction are essentially the same, except plaintiff must show a likelihood of success on the merits rather than actual success.",
    ],
    "injunction.extraordinary": [
        "The law is well settled that issuing an injunction “is an extraordinary and drastic remedy, not to be granted routinely, but only when the movant, by a clear showing, carries the burden of persuasion.”",
        "Because such relief is an extraordinary remedy, to justify entry of a temporary restraining order or preliminary injunction, 40 the petitioner must “cle arly carr[y] the burden of persuasion on all four elements.”",
    ],
    "injunction.burden": [
        "“Injunctive relief is an extraordinary and drastic remedy, not to be granted routinely, but only when the movant, by a clear showing, carries the burden of persuasion.”",
        "A preliminary injunction is an extraordinary remedy “not to be granted routinely, but only when the movant, by a clear showing, carries [the] burden of persuasion on all four requirements.”",
    ],
    "injunction.purpose": [
        "The purpose of a TRO is to preserve the status quo and prevent irreparable harm until the court makes a final decision on injunctive relief.",
        "Temporary restraining orders function to preserve the status quo by preventing irreparable harm until the preliminary injunction hearing.",
    ],
    "injunction.tro": [
        "“The party requesting a temporary restraining order must clear the high hurdle of demonstrating that it meets the requirements of Rule 65(b) and the four-element standard.”",
        "The moving party must make “a clear showing that immediate and irreparable injury will result before the adverse party can be heard” for the court to issue a TRO ex parte.",
    ],
    "recon.rule59e": [
        "A motion under Rule 59(e) calls into question the correctness of a judgment,124 and courts have considerable discretion in deciding whether to grant such a motion.",
        "A Rule 59(e) motion to alter or amend “c alls into question the correctness of a judgment,” and courts have considerable discre tion in deciding whether to grant such a motion.",
    ],
    "recon.extraordinary": [
        "The grant of such a moti on is an “extraordinary remedy that should be used sparingly.”",
        "The Fifth Circuit has cautioned that “[r]econsideration of a judgment after its entry is an extraordinary remedy that should be used sparingly.”",
    ],
    "recon.grounds": [
        "The purpose of such a motion is to allow the Court to correct manifest errors of law and fact or consider newly discovered evidence.",
        "It “serve[s] the narrow purpose of allowing a party to correct manifest errors of law or fact or to present newly discovered evidence,” and it is “an extraordinary remedy that should be used sparingly.”",
    ],
    "recon.rehash": [
        "Under Rule 59(e), a motion for reconsideration cannot be used to “raise issues that ‘could, and shou ld, have been made before the [Order and Reasons] was issued.’”",
        "Additionally, like Rule 59(e) motions, “Rule 54(b) motions are ‘not the proper vehicle for rehashing evidence, legal theories, or arguments that could have been offered or raised before the entry of judgment.’”",
    ],
    "recon.narrow": [
        "This rule serves the “narrow purpose of allowing a party to correct manifest errors of law or fact or to present newly discovered evidence.”",
        "The district court noted that Rule 59(e) serves a narrow purpose to correct manifest errors of law or fact or to present newly discovered evidence.",
    ],
    "recon.r54b": [
        "Rule 54(b) provides that an order that adjudicates fewer than all of the claims among all of the parties “may be revised at any time” before the entry of a final judgment.",
        "Rule 54(b) provides that an order adjudicating fewer than all the claims “may be revised at any time before the entry of a judgment adjudicating all the claims and all the parties’ rights and liabilities.”",
    ],
    "recon.anyreason": [
        "Under Rule 54(b), “the trial court is free to reconsider and reverse its decision for any reason it deems sufficient, even in the absence of new evidence or an intervening change in or clarification of the substantive law.”",
        "Federal Rule of Civil Procedure 54(b) provides the district court with “the inherent procedural power to reconsider, rescind, or modify an interlocutory order for cause seen by it to be sufficient.”",
    ],
    "r12b6.jnotice": [
        "The Court can also consider matters of public record and matters subject to judicial notice.",
        "The Court may “consider matters of which [it] may take judicial notice.”",
    ],
    "recon.discretion": [
        "And while a district court has considerable discretion to grant or deny a Rule 59(e) motion, the grant of such a motion is an “extraordinary remedy that should be used sparingly.”",
        "District courts have broad discretion to grant or to deny a motion for reconsideration.",
    ],
    "r60b.grounds": [
        "A judgment is void under Rule 60(b)(4) “only if the court that rendered it lacked jurisdiction of the subject matter, or of the parties, or it acted in a manner inconsistent with due process of law.”",
        "Rule 60 provides for relief from a final judgment in a number of instances, including due to “mistake, inadvertence, surprise, or excusable neglect” and “any other reason that justifies relief.”",
    ],
    "r60b.extraordinary": [
        "“A Rule 60(b)(6) motion will be granted only in extraordinary circumstances.”",
        "“To prevail in a Rule 60(b)(6) motion, the plaintiff must show that ‘extraordinary circumstances’ apply.”",
    ],
    "r60b.discretion": [
        "A district court has broad discretion to grant or deny a motion under Rule 60(b).",
        "“Motions under Rule 60(b) are directed to the sound discretion of the district court, and its denial of relief upon such motion will be set aside on appeal only for abuse of that discretion.”",
    ],
    "r60b.timing": [
        "“A motion under Rule 60(b) must be made within a reasonable time.”",
        "“A motion under Rule 60(b) must be made within a reasonable time—and for reasons (1), (2), and (3) no more than a year after the entry of the judgment or order or the date of the proceeding.”",
    ],
    "r60b.final": [
        "While Rules 59 and 60 apply to final judgments only, “if a party seeks reconsideration of an order that adjudicates fewer than all the claims among all the parties prior to entry of final judgment, then Rule 54(b) controls.”",
        "“Rules 59 and 60, however, apply only to final judgments.”",
    ],
    "amend.rule16": [
        "Rule 16(b) provides: “A schedule may be modified only for good cause and with the judge’s consent.”",
        "Federal Rule of Civil Procedure 16(b)(4) states that the deadlines stated in the scheduling order “may be modified only for good cause.”",
    ],
    "amend.diligence": [
        "Good cause requires a showing that the relevant scheduling order “deadlines cannot reasonably be met despite the diligence of the party needing the extension.”",
        "This requires a party “to show that the deadlines cannot reasonably be met despite the diligence of th e party needing the extension.”",
    ],
    "amend.fourfactors": [
        "Namely, (1) the explanation for the requested extension; (2) the importance of the discovery; (3) potential prejudice in allowing the extension; and (4) the availability of a continuance to cure such prejudice.",
        "Those four factors are: (1) the explanation for the requested extension; (2) the importance of the discovery; (3) potential prejudice in allowing the extension; and (4) the availability of a continuance to cure such prejudice.",
    ],
    "amend.continuance": [
        "In deciding whether to grant a continuance, the Court’s “judgment range is exceedingly wide,” for it “must consider not only the facts of the particular case but also all of the demands on counsel’s time and the court’s.”",
        "In making scheduling decisions, the Court's \"judgment range is exceedingly wide,\" for it \"must consider not only the facts of the particular case but also all of the demands on counsel's time and the court's.\"",
    ],
    "transfer.statute": [
        "To do so, it “must satisfy the statutory requirements and clearly demonstrate that a transfer is ‘[f]or the convenience of parties and witnesses, in the interest of justice.’”",
        "The moving party has the burden of showing “good cause” for a transfer by clearly demonstrating “that a transfer is ‘[f]or the convenience of parties and witnesses, in the interest of justice.’”",
    ],
    "transfer.threshold": [
        "Under § 1404(a), “there exists a threshold inquiry of whether the suit originally could have been brought in the venue where the action is sought to be transferred.”",
        "Accordingly, there exists a threshold inquiry of whether the suit originally could have been brought in the venue where the action is sought to be transferred.",
    ],
    "transfer.clearly": [
        "“The defendant must show “good cause” for transfer.",
        "“Thus, when the transferee venue is not clearly more convenient than the venue chosen by the plaintiff, the plaintiff’s choice should be respected.”",
    ],
    "transfer.choice": [
        "Unless the balance of factors strongly favors the moving party, the plaintiff’s choice of forum generally should not be disturbed.’”",
        "A plaintiff’s choice of forum is typically given some significant, but not determinative, weight.",
    ],
    "transfer.private": [
        "If the answer to that question is yes, then a court must consider a variety of public and private interest factors to determine whether the movant’s choice of forum is “clearly more convenient.”",
        "In evaluating whether the good cause is met, courts consider four private interest factors and four public interest factors.",
    ],
    "transfer.public": [
        "In determining convenience, courts consider both private and public interest factors.",
        "Courts apply the private and public interest fact ors originally set out in Gulf Oil Corp. v. Gilbert, 330 U.S. 501 (1947), when evaluating whether another district could be clearly more convenient.",
    ],
    "transfer.clause": [
        "Although courts may consider arguments about public interest factors, “ a valid forum-selection clause [should be] given controlling weight in all but the most exceptional cases.”",
        "To defeat a transfer motion based on a valid forum selection clause, the plaintiff would have to prove that the public interest factors overwhelmingly disfavor transfer, which will rarely be the case.",
    ],
    "fnc.alternative": [
        "The Fifth Circuit has explained that “[i]n deciding whether to dismiss a case for forum non conveniens, the district court mu st first determine whether an adequate alternative forum is available.”",
        "Typically, a court conducting a forum non conveniens analysis must decide whether there is an available and adequate alternative forum and, if so, decide which forum is best suited for the litigation by considering a variety of private and public interest factors, while also giving deference to the plaintiff’s choice of forum.",
    ],
    "fnc.factors": [
        "If the district court finds an alternative forum is both adequate and available, it must then weigh various private interest fa ctors, starting with the timeliness of the motion.",
        "“In performing this second step, a court must consider whether ‘certain private and public interest factors weigh in favor of dismissal. ’” Id. (quoting McLennan v. Am.",
    ],
    "fnc.clause": [
        "However, “[t]he presence of a valid forum-selection clause simplifies this analysis in two ways.”",
        "Although courts may consider arguments about public interest factors, “ a valid forum-selection clause [should be] given controlling weight in all but the most exceptional cases.”",
    ],
    "stay.factors": [
        "“Proper use of this authority calls for the exercise of judgment, which must weigh competing interests and maintain an even balance.”",
        "Determining whether to grant a request for stay “calls for the exercise of judgment, which must weigh competing interests and maintain an even balance.”",
    ],
    "default.steps": [
        "Pursuant to Federal Rule of Civil Procedure 55(b), the Court may enter a default judgment against a party when it fails to plead or otherwise respond to the plaintiff’s complaint within the required time period.",
        "If the plaintiff’s claim is not for a sum that can be made certain by computation, then the party against whom the judgment for affirmative relief is sought must apply to the court for a default judgment.",
    ],
    "default.drastic": [
        "Default judgments constitute “a drastic reme dy … resorted to by courts only in extreme situations”; they are “generally disfavored in the law,” with a preference for trial upon the merits.",
        "Accordingly, a default judgment is appropriate only when “the adversary process has been halted because of an essentially unresponsive party.”",
    ],
    "default.notright": [
        "A plaintiff “is not entitled to a default judgment as a matter of right, even where the defendant is technically in default.”",
        "No party is entitled to a default judgment as a matter of right.",
    ],
    "default.notadmit": [
        "The defendant is not held to admit facts that are not well-pleaded or to admit conclusions of law.",
        "At the same time, the court does not hold the defaulting defendant “to [have] admitt[ed] facts that are not well-pleaded or to [have] admitt[ed] conclusions of law.”",
    ],
    "default.basis": [
        "A default judgment “must be ‘supported by well-pleaded allegations’ an d must have ‘a sufficient basis in the pleadings.’”",
        "When considering whether there is a “sufficient basis in the pleadings” for the entry of a default judgment, the court must accept as true “the well-pleaded factual allegations in the plaintiff’s complaint.”",
    ],
    "default.lindsey": [
        "In determining whether the entry of a default judgment is procedurally appropriate, courts consider the following factors: (1) whether there are material facts at issue; (2) whether there would be substantial prejudice; (3) whether the grounds for the default have been clearly established; (4) whether the default was caused by excusable neglect or a good faith mistake; (5) the harshness of the default judgment ; and (6) whether the court would think itself obliged to set aside the default judgment on a motion from defendant.",
        "In this inquiry, the court may consider several factors: “(1) whether there are material issues of fact; (2) whether there has been substantial prejudice; (3) whether the grounds for default have been clearly established; (4) whether the default was caused by excusable neglect or good faith mistake; (5) the harshness of the default judgment; and (6) whether the court would think itself obliged to set aside the default on a motion by defendant.”",
        "The Court must decide “(1) whether material issues of fact are at issue, (2) whether there has been substantial prejudice, (3) whether the grounds for default are clearly established, (4) whether the default was caused by a good faith mistake or excusable neglect, (5) the harshness of a default judgment, and (6) whether the court would think itself obliged to set aside the default on the defendant's motion.”",
    ],
    "default.discretion": [
        "“Generally, the entry of default judgment is committed to the discretion of the district judge.”",
        "Ultimately, the disposition of a motion for the entry of default judgment rests within the sound discretion of the district court.",
    ],
    "fees.lodestar": [
        "First, the court calculates the lodestar, the reasonable amount of hours for the work multiplied by the prevailing community rate.",
        "First, the district court must calculate the “lodestar.”",
    ],
    "fees.burden": [
        "“The party seeking attorneys’ fees bears the burden of establishing the reasonableness of the fees by submitting adequate documentation and time records of the hours reasonably expended and proving the exercise of ‘billing judgment.’”",
        "“[T]he fee applicant bears the burden of establishing entitlement to an award.”",
    ],
    "fees.johnson": [
        "“The lodestar is presumed reasonable, but the court may then enhance or decrease it after considering the twelve Johnson factors.”",
        "Second, the court may exercise its discretion and adjust the lodestar based on the Johnson factors.",
    ],
    "newtrial.rule": [
        "Rule 59(a)(1)(A) provides that a new trial may be granted “for any reason for which a new trial has heretofore been granted in an action at law in federal court.”",
        "Rule 59(a) does not list out specific grounds for a new trial.",
    ],
    "jmol.review": [
        "When assessing whether a dispute as to any material fact exists, a court considers all evidence in the record but refrains from making credibility determinations or weighing the evidence.",
        "When assessing whether a dispute regarding any material fact exists, the Court consider s “all of the evidence in the record but refrain[s] from making credibility determinations or weighing the evidence.”",
    ],
    "classcert.rigorous": [
        "Absent a “rigorous” analysis, “‘it [is] impossible for the court to know whether the common issues would be a ‘significant’ portion of the individual tr ials,’ much less whether the common issues predominate.”",
        "Class certification requires a “rigorous analysis of Rule 23 prerequisites.”",
    ],
    "classcert.rule23a": [
        "Thus, when read together, Rules 23(a) and 23(b)(3) establish six requirements for claims to be certified as a class action: (1) nume rosity, (2) commonality, (3) typicality, (4) adequacy, (5) predominance, and (6) superiority.",
        "Rule 23(a)(2)’s commonality prong requires that there be questions of law or fact common among the class members.",
    ],
    "classcert.rule23b3": [
        "For a Rule 23(b)(3) class to be certified, “the question of law or fact common to class members [must] predominate over any questions affecting only individual members.”",
        "The predominance inquiry depends on “whether the questions of law or fact common to class members predominate over any questions affecting only individual members.”",
    ],
    "classcert.ascertain": [
        "Implied in Rule 23 is the prerequisite that “‘the class sought to be represented must be adequately defined and clearly ascertainable.’”",
        "The Fifth Circuit, like other circuits, has incorporated an additional requirement or an implicit requirement of class certification —that the class be “definite” or “ascertainable.”",
    ],
    "classcert.predominance": [
        "The “predominance inquiry tests wh ether proposed classes are sufficiently cohesive to warrant adjudication by representation.”",
        "Predominance “tests whether proposed classes are sufficiently cohesive to warrant adjudication by representation.”",
    ],
    "mjreview.standard": [
        "The district judge can only reverse the magistrate judge’s ruling if it finds the ruling “is clearly erroneous or contrary to law.”",
        "Once a timely objection is filed, the district judge must consider the objection and “modify or set aside any part of the order that is clearly erroneous or is contrary to law.”",
    ],
    "mjreview.clearerror": [
        "A ruling is “clearly erroneous” only when “the reviewing court on the entire evidence is left with the definite and firm conviction that a mistake has been committed.”",
        "“A finding of fact is clearly erroneous ‘when although there is evidence to support it, the reviewing court on the entire evidence is left with the definite and firm conviction that a mistake has been committed.’”",
    ],
    "mjreview.deference": [
        "Magistrate judges are given broad discretion to resolve nondispositive motions.",
        "The magistrate judge is afforded broad discretion in resolving such motions.",
    ],
    "mjreview.law": [
        "“A legal conclusion is contrary to law when the magistrate judge fails to apply or misapplies relevant statutes, case law, or rules of procedure.”",
        "A magistrate judge’s legal conclusions are reviewed de novo, while factual findings will not be overturned unless clearly erroneous.",
    ],
    "mjreview.power": [
        "If a party is dissatisfied with a magistrate judge’s ruling on a nondispositive motion, it may appeal to the district court.",
        "In the Eastern District of Louisiana, certain pretrial motions, including all civil discovery motions, are automatically referred to the magistrate judge to whom the case is allotted.",
    ],
    "rrreview.denovo": [
        "Untimely objections can be heard by a district judge “under a de novo [review] or any other standard.”",
        "A district judge must “determine de novo any part of the [Report and Recommendation] that has been properly objected to.”",
    ],
    "rrreview.accept": [
        "If a party makes a specific objection, the Court may then “accept, reject, or modify the recommended disposition; receiv e further evidence; or return the matter to the magistrate judge with instructions.”",
        "The Court may “accept, reject, or modify, in whole or in part, the findings or recommendations made by the magistrate judge.”",
    ],
    "rrreview.plainerror": [
        "However, a district court’s review is limited to plain error of parts of the report not properly objected to.",
        "Unobjected to portions are reviewed for clear error.",
    ],
    "qi.doctrine": [
        "“Qualified immunity protects government officials from liability for damages when they violate the law, but nonetheless reasonably could have believed that they were acting lawfully.”",
        "Qualified immunity shields officers from liability unless their conduct violates a clearly established federal right of which a reasonable person would have known.",
    ],
    "qi.twoprong": [
        "To negate qualified immunity, the plaintiffs must demonstrate “(1) that the official violated a statutory or constitutional right, and (2) that the right was clearly established at the time of the challenged conduct.”",
        "In other words, the Court may choose to analyze the second prong—that is, the clearly established prong— immediately without first deciding whether there was a violation of rights.",
    ],
    "qi.burden": [
        "Once invoked, the plaintiff has the burden of negating the defense of qualified immunity.",
        "“When a defendant invokes qualified immunity, the burden shifts to the plaintiff to demonstrate the inapplicability of the defense.”",
    ],
    "qi.incompetent": [
        "Qualified immunity “gives government officials breathing room to make reasonable but mistaken judgments, and protects all but the plainly incompetent or those who knowingly violate the law.”",
        "This is a significant hurdle: qualified immunity protects “all but the plainly incompetent or those who knowingly violate the law.”",
    ],
    "qi.clearly": [
        "In other words, precedent existing at the time of the challenged conduct “must have placed the statutory or constitutional question beyond debate.”",
        "In executing the clearly established analysis, courts must not “define clearly established law at a high level of generality”; instead, the “inquiry must be undertaken in light of the specific context of the case.”",
    ],
    "qi.suit": [
        "Because such immunity is an immunity from suit, not merely a defense to liability, “it is effectively lost if a case is erroneously permitted to go to trial.”",
        "The defense “provides government officials with immunity from suit ‘insofar as their conduct does not violate clearly established statutory or constitutional rights of which a reasonable person would have known.’”",
    ],
    "sanctions.r41b": [
        "A clear record of delay is found where there have been “significant periods of total inactivity.”",
        "As explained above, a dismissal with prejudice is only warranted if there is a “clear record of delay or contumacious conduct by the plaintiff,” and “lesser sanctions would not serve the best interest of justice.”",
    ],
    "bkappeal.review": [
        "Accordingly, this court must review conclusions of law de novo, findings of fact for clear error, and mixed questions of law and fact de novo.",
        "Findings of fact are reviewed under a clearly erroneous standard and conclusions of law are reviewed de novo.",
    ],
    "bkappeal.jurisdiction": [
        "The district court has jurisdiction over bankruptcy appeals pursuant to 28 U.S.C. § 158(a).",
        "District courts have “jurisdiction to hear appeals from final judgments, orders, and decrees … and with leave of the court, from … interlocutory orde rs and decrees” of bankruptcy courts.",
    ],
    "abstain.declaratory": [
        "In Brillhart v. Excess Insurance Co. of America, the United States Supreme Court identified several factors to determine if abstention is appropriate under the Declaratory Judgment Act.",
        "Consistent with the Supreme Court’s directive, the Fifth Circuit in St. Paul Insurance Co. v. Trejo identified the following seven nonexclusive factors to consider for this analysis:",
    ],
    "interlocutory.criteria": [
        "“Instead, a substantial ground for difference of opinion exists if there is a ‘genuine doubt as to the correct legal standard’ to be applied.”",
        "“A controlling question of law must be one of law—not fact —and its resolution must materially affect the outcome of litigation in the district court.”",
    ],
    "interlocutory.r54b": [
        "Under Federal Rule of Civil Procedure 54(b), “the court may direct entry of a final judgment as to one or more, but fewer than all, claims or parties only if the court expressly determines that there is no just reason for delay.”",
        "Second, the court must determine that there is no just reason for delay.",
    ],
    "interlocutory.r54bdisfavor": [
        "“One of the primary policies behind requiring a justification for Rule 54(b) certification is to avoid piecemeal appeals.”",
        "A district court should grant certification only when there exists some danger of hardship or injustice through delay which would be alleviated by immediate appeal; it should not be entered routinely as a courtesy to counsel.",
    ],
    # Leave to amend after Rule 16(b)(4) left it (Dec. 26, 2026): Rule 15(a)'s propositions are its core.
    "amend.rule15": [
        "Federal Rule of Civil Procedure 15(a) provides that leave to amend “shall be freely granted when justice so requires.”",
        "While this Court will “freely give leave [to amend] when justice so requires,” leave to amend “is by no means automatic.”",
    ],
    "amend.bias": [
        "However, a “district court must possess a ‘substantial reason’ to deny a request for leave to amend.”",
        "Due to the “liberal pleading presumption” underlying Rule 15, the Rule “evinces a bias in favor of granting leave to amend,” such that “the term ‘discretion’ in this context ‘may be misleading’ . . . .”",
    ],
    "amend.notauto": [
        "And, leave to amend is by no means automatic.",
        "Although Rule 15 “evinces a bias in favor of granting leave to amend,” it is not automatic.",
    ],
    "amend.factors": [
        "The Court considers multiple factors, including “undue delay, bad faith or dilatory motive on the part of the movant, repeated failure to cure deficiencies by amendments previously allowed, undue prejudice to the opposing party by virtue of allowance of the amendment, [and] futility of amendment.”",
        "These reasons include “undue delay, bad faith or dilatory motive on the part of the movant, repeated failure to cure deficiencies by amendments previously allowed, undue prejudice to the opposing party by virtue of allowance of the amendment, [and] futility of amendment.”",
    ],
    "amend.futility": [
        "An amendment is futile when the amended complaint would still fail to survive a Rule 12(b)(6) motion.",
        "An amendment is deemed to be futile if it would be dismissed under a Rule 12(b)(6) motion.",
    ],
    "amend.discretion": [
        "A decision to grant leave to amend is within the discretion of the trial court.",
        "A decision to grant leave is within the discretion of the trial court.",
    ],
    # The standards split from a broader one on Dec. 26, 2026 (standards_text.SPLITS), from their own sections.
    "r59e.rule59e": [
        "Rule 59(e) permits a party to file “a motion to alter or amend a judgment . . . after the entry of the judgment.”",
        "A motion pursuant to Rule 59(e) “calls into question the correctness of a judgment.”",
    ],
    "r59e.narrow": [
        "A Rule 59(e) motion to alter or amend a judgment “serve[s] the narrow purpose of allowing a party to correct manifest errors of law or fact or to present newly discovered evidence.”",
        "“Rule 59(e) ‘serve[s] the narrow purpose of allowing a party to correct manifest errors of law or fact or to present newly discovered evidence.’”",
    ],
    "r59e.grounds": [
        "“Granting such a motion is appropriate (1) to correct a manifest error of law or fact, (2) where the movant presents newly discovered evidence that was previously unavailable, or (3) where there has been an intervening change in the controlling law.”",
        "A motion to reconsider under Rule 59(e) “must clearly establish either a manifest error of law or fact or must present newly discovered evidence.”",
    ],
    "r59e.extraordinary": [
        "The Court is mindful that, “[r]econsideration of a judgment after its entry is an extraordinary remedy that should be used sparingly.”",
        "Rule 59(e) relief represents “an extraordinary remedy that should be used sparingly.”",
    ],
    "r59e.rehash": [
        "“Such a motion is not the proper vehicle for rehashing evidence, legal theories, or arguments that could have been offered or raised before the entry of judgment.”",
        "“[S]uch a motion is not the proper vehicle for rehashing evidence, legal theories, or arguments that could have been offered or raised before the entry of judgment.”",
    ],
    "r59e.manifest": [
        "“A manifest error is one that is plain and indisputable, and that amounts to a complete disregard of the controlling law.”",
        "“‘Manifest error’ is one that ‘is plain and indisputable, and that amounts to a complete disregard of the controlling law.’”",
    ],
    "r59e.discretion": [
        "A district court has “considerable discretion” under Rule 59(e).",
        "Importantly, courts have considerable discretion in deciding whether to grant a Rule 59(e) motion.",
    ],
    "r59e.balance": [
        "“The Court must strike the proper balance between two competing imperatives: (1) finality, and (2) the need to render just decisions on the basis of all the facts.”",
        "“In any case in which a party seeks to upset a summary judgment on the basis of evidence [he] failed to introduce on time, two important judicial imperatives clash: the need to bring litigation to an end and the need to render just decisions on the basis of all the facts.”",
    ],
    "r59e.deadline": [
        "Federal Rule of Civil Procedure 59(e) provides that “[a] motion to alter or amend a judgment must be filed no later than 28 days after the entry of the judgment.”",
        "A motion for reconsideration filed more than twenty-eight days after the judgment is treated as a Rule 60(b) motion for relief from judgment.",
    ],
    "r59e.norule": [
        "The Federal Rules of Civil Procedure do not expressly recognize motions for reconsideration.",
        "The Federal Rules of Civil Procedure do not expressly allow motions for reconsideration of an order.",
    ],
    "r16b4.rule16": [
        "Rule 16(b) provides that once a scheduling order has been entered, it “may be modified only for good cause and with the judge’s consent.”",
        "A scheduling order “may be modified only for good cause and with the judge’s consent.”",
    ],
    "r16b4.diligence": [
        "“The good cause standard requires the ‘party seeking relief to show that the deadlines cannot reasonably be met despite the diligence of the party needing the extension.’”",
        "Good cause “requires a showing that the relevant scheduling order deadline cannot reasonably be met despite the diligence of the party needing the extension.”",
    ],
    "r16b4.fourfactors": [
        "Those four factors are: (1) the explanation for the requested extension; (2) the importance of the discovery; (3) potential prejudice in allowing the extension; and (4) the availability of a continuance to cure such prejudice.",
        "Courts consider the following four factors in determining whether good cause exists: (1) the explanation for the failure to timely move for leave to amend; (2) the importance of the amendment; (3) the potential prejudice in allowing the amendment; and (4) the availability of a continuance.",
    ],
    "r56d.rule": [
        "Rule 56(d) provides: If a nonmovant shows by affidavit or declaration that, for specified reasons, it cannot present facts essential to justify its opposition, the court may: (1) defer considering the motion or deny it; (2) allow time to obtain affidavits or declarations or to take discovery or (3) issue any other appropriate order.",
        "“If a nonmovant shows by affidavit or declaration that, for specified reasons, it cannot present facts essential to justify its opposition [to a motion for summary judgment], the court may: (1) defer considering the motion or deny it; (2) allow time to obtain affidavits or declarations or to take discovery; or (3) issue any other appropriate order.”",
    ],
    "r56d.liberal": [
        "“Such motions are broadly favored and should be liberally granted” in order to “safeguard non-moving parties from summary judgment motions that they cannot adequately oppose.”",
        "“Rule 56(d) motions for additional discovery are ‘broadly favored and should be liberally granted because the rule is designed to safeguard non-moving parties from summary judgment motions that they cannot adequately oppose.’”",
    ],
    "r56d.showing": [
        "Nevertheless, the party filing the Rule 56(d) motion or affidavit must demonstrate “how additional discovery will create a genuine issue of material fact.”",
        "A party moving under Rule 56(d) must “show (1) why [he] needs additional discovery and (2) how that discovery will create a genuine issue of material fact.”",
    ],
    "r56d.specific": [
        "“The Rule 56(d) movant must set forth a plausible basis for believing that specified facts, susceptible of collection within a reasonable time frame, probably exist and indicate how the emergent facts, if adduced, will influence the outcome of the pending summary judgment motion.”",
        "Instead, the nonmovant “must set forth a plausible basis for believing that specified facts, susceptible of collection within a reasonable time frame, probably exist and indicate how the emergent facts, if adduced, will influence the outcome of the pending summary judgment motion.”",
    ],
    "r56d.vague": [
        "“[V]ague assertions that additional discovery will produce needed, but unspecified, facts” are insufficient.",
        "As to the third requirement, the party seeking relief “may not simply rely on vague assertions that additional discovery will produce needed, but unspecified, facts.”",
    ],
    "r56d.diligence": [
        "Finally, the fourth requirement is that the party requesting discovery must have been diligent in pursuing the relevant discovery.",
        "Plaintiff must also show that he “exercised due diligence in discovery.”",
    ],
    "spoliation.define": [
        "The spoliation of evidence doctrine concerns the intentional destruction of evidence.",
        "“Spoliation is the destruction or material alteration of evidence or the failure to preserve property for another's use as evidence in pending or reasonably foreseeable litigation.”",
    ],
    "spoliation.elements": [
        "“A spoliation claim has three elements: (1) the spoliating party must have controlled the evidence and been under an obligation to preserve it at the time of destruction; (2) the evidence must have been intentionally destroyed; and (3) the moving party must show that the spoliating party acted in bad faith.”",
        "Before a court may consider imposing sanctions, “the party having control over the evidence must have had an obligation to preserve it at the time it was destroyed.”",
    ],
    "spoliation.badfaith": [
        "Negligence is not enough to support the imposition of sanctions for spoliation, “for it does not sustain an inference of consciousness of a weak case.”",
        "“A plaintiff alleging spoliation must establish that the defendant intentionally destroyed the evidence for the purpose of depriving opposing parties of its use.”",
    ],
    "spoliation.adverse": [
        "If a party intentionally destroys evidence, the trial court may exercise its discretion to impose sanctions on the responsible party or “permit an adverse inference against the spoliator.”",
        "The sanctions may include an instruction to the jury to infer that “that the evidence would have been unfavorable to the party responsible for its destruction.”",
    ],
    "fsc.controls": [
        "The presence of a valid, mandatory forum-selection clause, however, requires the court to adjust its usual § 1404(a) analysis in three ways.",
        "“When a defendant files such a motion . . . a district court should transfer the case unless extraordinary circumstances unrelated to the convenience of the parties clearly disfavor a transfer.”",
    ],
    "fsc.nochoice": [
        "“First, the plaintiff’s choice of forum merits no weight” because, by contracting for a specific forum, “the plaintiff has effectively exercised its ‘venue privilege’ before a dispute arises.”",
        "First, under this modified approach, a court gives no weight to a plaintiff’s choice of forum.",
    ],
    "fsc.entirely": [
        "Because the parties contracted for a specific forum and waived the right to challenge their preselected forum, the court “should consider only public interest factors” and “should not consider the private-interest factors” when evaluating a plaintiff’s transfer motion.",
        "“When parties agree to a valid forum selection clause, they waive the right to challenge the preselected forum as inconvenient or less convenient for themselves or their witnesses, or for their pursuit of litigation.”",
    ],
    "fsc.presumption": [
        "The Fifth Circuit “appl[ies] a ‘strong presumption’ in favor of enforcing mandatory forum-selection clauses.”",
        "Courts in the Fifth Circuit “apply a strong presumption in favor of enforcing mandatory forum-selection clauses.”",
    ],
    "fsc.mandatory": [
        "As a threshold matter, courts must determine whether the forum selection clause at issue is mandatory and enforceable.",
        "“A mandatory [forum-selection clause] affirmatively requires that litigation arising from the contract be carried out in a given forum.”",
    ],
    "fsc.public": [
        "“The public interest factors are: ‘(1) the administrative difficulties flowing from court congestion; (2) the local interest in having localized interests decided at home; (3) the familiarity of the forum with the law that will govern the case; and (4) the avoidance of unnecessary problems of conflict of laws [or in] the application of foreign law.’”",
        "“The public-interest factors include ‘the administrative difficulties flowing from court congestion; the local interest in having localized controversies decided at home; [and] the interest in having the trial of a diversity case in a forum that is at home with the law.’”",
    ],
    # the standards split from stays, class certification, and sanctions, Rule 41(b), and the core propositions the
    # split made of stays and of Rule 11 (Dec. 26, 2026)
    "stay.landis": [
        "A district court has inherent power to control its own docket, including the power to stay proceedings.",
        "The power to stay proceedings is incidental to the power inherent in every court to control the disposition of the causes on its docket.",
    ],
    "stay.discretion": [
        "A district court has wide discretion to stay a pending matter to control its docket and promote the interests of justice.",
        "District courts have “broad discretion” to “stay proceedings in the interest of justice and in control of their dockets.”",
    ],
    "sanctions.rule11b": [
        "Under Rule 11(b)(1) of the Federal Rules of Civil Procedure, an attorney’s signature on a pleading certifies that to the best of the attorney’s knowledge, information, and belief, the pleading “is not being presented for any improper purpose, such as to harass, cause unnecessary delay, or needlessly increase the cost of litigation[.]”",
        "By presenting a filing to the court, a party certifies, among other things, that: (1) the filing is not being presented for any improper purpose, such as to harass, cause unnecessary delay, or needlessly increase the cost of litigation; and (2) the factual contentions therein have evidentiary support or, if specifically identified, are likely to have evidentiary support after a reasonable opportunity for further investigation or discovery.",
    ],
    "sanctions.rule11c": [
        "Rule 11(c)(1) of the Federal Rules of Civil Procedure empowers a court, after notice and reasonable opportunity to respond, to “impose an appropriate sanction on any attorney, law firm, or party that violated [Rule 11(b)] or is responsible for the violation.”",
        "Rule 11(c) continues that, “[i]f, after notice and a reasonable opportunity to respond, the court determines that Rule 11(b) has been violated, the court may impose an appropriate sanction on any attorney, law firm, or party that violated the rule or is responsible for the violation.”",
    ],
    "sanctions.safeharbor": [
        "Rule 11(c)(2) provides a “safe harbor” provision, which allows a party that may be in violation of Rule 11(b)(1) a twenty-one day period to cure its alleged violation before the filing of any motion for sanctions.",
        "This so-called “safe harbor” provision seeks to “give the parties at whom the motion is directed an opportunity to withdraw or correct the offending contention.”",
    ],
    "stayappeal.factors": [
        "Courts consider four factors in deciding a motion to stay pending appeal: “(1) whether the stay applicant has made a strong showing that he is likely to succeed on the merits; (2) whether the applicant will be irreparably injured absent a stay; (3) whether issuance of the stay will substantially injure the other parties interested in the proceeding; and (4) where the public interest lies.”",
        "“The Fifth Circuit described four factors for consideration by a district court when determining whether to issue a stay pending appeal.”",
    ],
    "stayappeal.burden": [
        "The moving party bears the burden of showing that a stay is warranted.",
        "“The party who seeks a stay bears the burden of establishing these prerequisites.”",
    ],
    "staydisc.discretion": [
        "“A trial court has broad discretion and inherent power to stay discovery until preliminary questions that may dispose of the case are determined.”",
        "The Court possesses broad discretion to supervise and stay discovery until preliminary questions that may dispose of the case are determined.",
    ],
    "settlement.fair": [
        "Although a collective action under FLSA differs from a class action under Rule 23, courts consider the same factors in determining whether the resulting settlement is fair and reasonable.",
        "To determine whether a settlement is fair, reasonable, and adequate, courts apply the factors in Rule 23(e)(2), considering whether: (A) the class representatives and class counsel have adequately represented the class (B) the proposal was negotiated at arm’s length (C) the relief provided for the class is adequate, taking into account: i. the costs, risks, and delay of trial and appeal ii. the effectiveness of any proposed method of distributing relief to the class, including the method of processing class-member claims iii. the terms of any proposed award of attorney’s fees, including timing of payment; and iv. any agreement required to be identified under Rule 23(e)(3); and (D) the proposal treats class members equitably relative to each other.",
    ],
    "settlement.reed": [
        "In determining whether a negotiation is fair and reasonable under FLSA, courts are guided by Reed v. General Motors Corporation, in which the Fifth Circuit enumerated factors to determine whether a settlement is fair.",
        "These factors are: (1) the existence of fraud or collusion behind the settlement; (2) the complexity, expense, and likely duration of the litigation; (3) the stage of the proceedings and the amount of discovery completed; (4) the probability of the plaintiffs’ success on the merits; (5) the range of possible recovery; and (6) the opinions of class counsel, class representatives, and absent class members.",
    ],
    "r37b.rule": [
        "Under Federal Rule of Civil Procedure 37(b), courts may impose sanctions for failure to obey discovery orders.",
        "Federal Rule of Civil Procedure 37 permits a district court to impose sanctions against a party if it “fails to obey an order to provide or permit discovery.”",
    ],
    "r37b.available": [
        "Rule 37(b)(2)(A) authorizes courts to issue a variety of sanctions for failure to obey a discovery order, including “dismissing the action or proceeding in whole or in part” or “rendering a default judgment against the disobedient party.”",
        "Available sanctions include, “directing . . . designated facts be taken as established for the purposes of the action, as the prevailing party claims; prohibiting the disobedient party from supporting or opposing designated claims or defenses, or from introducing designated matters in evidence; striking pleadings in whole or in part,” or “staying further proceedings until the order is obeyed.”",
    ],
    "r37b.dismissal": [
        "“Because of the severity of [the] sanction, dismissal with prejudice typically is appropriate only if the refusal to comply with a discovery order results from willfulness or bad faith and is accompanied by a clear record of delay or contumacious conduct.”",
        "A court may even dismiss the action under Rule 37, when “the deterrent value of Rule 37 cannot be substantially achieved by the use of less drastic sanctions.”",
    ],
    "s1927.inherent": [
        "“Federal courts possess certain ‘inherent powers,’ not conferred by rule or statute, ‘to manage their own affairs so as to achieve the orderly and expeditious disposition of cases.’”",
        "Federal district courts have inherent power to issue sanctions, but that power “must be exercised ‘with restraint and discretion.’”",
    ],
    "r41b.rule": [
        "Rule 41(b) of the Federal Rules of Civil Procedure authorizes a district court to dismiss an action for the plaintiff’s failure to prosecute the action.",
        "Rule 41(b) allows a district court to dismiss an action for failure to prosecute upon motion of a defendant or upon its own motion.",
    ],
    "r41b.suasponte": [
        "District courts have the inherent authority to dismiss an action under Rule 41(b) sua sponte.",
        "Further, a district court may sua sponte dismiss an action for failure to prosecute or comply with a court order with or without notice to the parties.",
    ],
    "r41b.prejudice": [
        "The Fifth Circuit will affirm the dismissal “only if: (1) there is a clear record of delay or contumacious conduct by the plaintiff, and (2) lesser sanctions would not serve the best interests of justice.”",
        "It is an appropriate sanction, therefore, only where the misconduct is egregious and where “lesser sanctions would not serve the best interests of justice.”",
    ],
    "r41b.severe": [
        "“We have previously deemed dismissal with prejudice to be a draconian remedy and a remedy of last resort.”",
        "Dismissal with prejudice “is a severe sanction that deprives a litigant of the opportunity to pursue his claim.”",
    ],
    "r41b.aggravating": [
        "Once a clear record of delay is established, at least one of the following “aggravated factors” will ordinarily also be present: “(1) the delay was caused by the plaintiff, as opposed to his attorney; (2) the defendant suffered actual prejudice; or (3) the delay was caused by intentional conduct.”",
        "“In most cases, a plain record of delay or contumacious conduct is found if one of the three aggravating factors is also present: (1) delay caused by the plaintiff; (2) actual prejudice to the defendant; or (3) delay as a result of intentional conduct.”",
    ],
    "r41b.adjudication": [
        "Unless otherwise specified, dismissal under Rule 41(b) operates as an adjudication on the merits.",
        "Unless a court’s order states otherwise, a dismissal under Rule 41(b) acts as “an adjudication on the merits.”",
    ],
}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp())
        build_fixture(out)
        print("wrote", out)
    else:
        unittest.main()


class CutUnitFidelity(unittest.TestCase):
    """(a) reads a unit marked "cut" (the drafter left out an aside on the ruling's own case) against the ruling's
    sentence less the aside."""

    def test_the_sentence_less_the_aside(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "opinions_text").mkdir()
            (root / "data").mkdir()
            (root / "data" / "judges.json").write_text("[]", encoding="utf-8")
            body = ("In considering the record, the Court \u201cview[s] the evidence in the light most favorable to the "
                    "nonmovant\u201d\u2014here, Pittman\u2014\u201cand draw[s] all reasonable inferences in that party\u2019s favor.\u201d "
                    "Flores v. Wal-Mart Stores Texas, L.L.C., 855 F. App\u2019x 203, 204 (5th Cir. 2021).")
            (root / "opinions_text" / "2_25-cv-00787_36.txt").write_text(
                "1\n" + body + "\nCase 2:25-cv-00787-BSL-DPC     Document 36     Filed 12/01/26     Page 1 of 1\n", encoding="utf-8")
            F = {"v": 1, "judge": "BSL", "name": "Long", "auth": [], "rulings": [{"case": "2:25-cv-00787", "doc": "36", "date": "2026-12-01"}]}
            sc = EV.Scorer(F, root=root)
            text = ("In considering the record, the Court \u201cview[s] the evidence in the light most favorable to the nonmovant "
                    "and draw[s] all reasonable inferences in that party\u2019s favor.\u201d ")
            u = {"s": [text], "src": [[0, 1]], "n": 1}
            self.assertLess(sc.find(u, 0, 1)[0], EV.VERBATIM)
            cut = dict(u, cut=1)
            self.assertGreaterEqual(sc.find(cut, 0, 1)[0], EV.VERBATIM)


class GeneralRoleLeak(unittest.TestCase):
    """(c) does not count a role name the judge writes in the same words in five rulings or more
    (legal_standard.general_roles())."""

    def test_role_name_in_five_rulings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "opinions_text").mkdir()
            (root / "data").mkdir()
            (root / "data" / "judges.json").write_text("[]", encoding="utf-8")
            F = {"v": 1, "judge": "ILRL", "name": "Lemelle", "auth": [], "rulings": []}
            sc = EV.Scorer(F, root=root)
            text = "Plaintiffs must \u201cnudge[] their claims across the line from conceivable to plausible.\u201d "
            self.assertEqual(sc.check_leaks("r12b6", [(0, 0, {"s": [text], "src": [], "n": 5})]), 1.0)
            self.assertEqual(sc.check_leaks("r12b6", [(0, 0, {"s": [text], "src": [], "n": 2})]), 0.0)


class Round5Wordings(unittest.TestCase):
    """Wordings the round-5 review found without a key (Dec. 26, 2026); the sentences are written for the test."""

    def test_leave_not_granted_automatically(self):
        self.assertIn("notauto", CL.match("amend", "Leave to amend should not be granted automatically."))

    def test_courts_are_of_limited_jurisdiction(self):
        self.assertIn("limited", CL.match("r12b1", "Federal courts are of limited jurisdiction and need a statute to hear a claim."))

    def test_burden_is_on_the_plaintiff(self):
        self.assertIn("burden", CL.match("r12b1", "The burden of establishing subject matter jurisdiction is on the plaintiff."))
        self.assertNotIn("burden", CL.match("r12b1", "The burden of discovery is on the plaintiff."))
