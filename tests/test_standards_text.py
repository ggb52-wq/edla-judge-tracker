"""Tests for scripts/standards_text.py, the reader of the legal-standard sections of written opinions.

Every excerpt below was written for these tests in the layout pypdf gives the court's PDFs (a page number at the top of
each page, footnotes at the bottom, the CM/ECF stamp last); no opinion text is copied. Run:
python -m unittest tests.test_standards_text
"""
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import standards_text as st  # noqa: E402

STAMP = "Case 2:25-cv-01234-SSV-KWR     Document 20     Filed 07/31/26     Page {n} of {t}"

CAPTION = [
    "UNITED STATES DISTRICT COURT",
    "EASTERN DISTRICT OF LOUISIANA",
    "",
    "JOHN SMITH",
    "",
    " CIVIL ACTION",
    "VERSUS",
    "",
    " NO. 25-1234",
    "ACME MARINE, LLC",
    "",
    " SECTION “R” (4)",
    "ORDER AND REASONS",
    "",
]

SIGNATURE = [
    "New Orleans, Louisiana, this 31st day of July, 2026.",
    "",
    "_____________________________________",
    "SARAH S. VANCE",
    "UNITED STATES DISTRICT JUDGE",
]


def page(n, t, body, notes=()):
    out = [str(n), ""] + list(body)
    if notes:
        out += [""] + list(notes)
    out.append(STAMP.format(n=n, t=t))
    return "\n".join(out)


def ruling(*bodies):
    """A ruling of one page per body: (lines, notes) pairs or bare line lists."""
    t = len(bodies)
    pages = []
    for n, b in enumerate(bodies, 1):
        lines, notes = b if isinstance(b, tuple) else (b, ())
        pages.append(page(n, t, lines, notes))
    return "\n".join(pages)


def heads(doc):
    return [(p.label, p.text) for p in doc.paras if p.kind == "h"]


def text_of(block):
    return " ".join(u.text for para in block.paras for u in para)


SAMPLE = ruling(
    (CAPTION + [
        " Before the Court is the motion of defendant Acme Marine, LLC to dis-",
        "miss plaintiff’s complaint for failure to state a claim. 1  Plaintiff opposes the",
        "motion. 2  For the following reasons, the Court grants the motion.",
        "",
        "I. BACKGROUND",
        "T h i s  c a s e  a r i s e s  o u t  o f  a n  a c c i d e n t  o n  a  v e s s e l",
        "owned by Acme. Smith alleges that he was injured in 2019 while working on",
        "the vessel’s deck.3",
    ], ["1  R. Doc. 10.", "2  R. Doc. 12.", "3  R. Doc. 1 at 2–3."]),
    ([
        "II. LEGAL STANDARD",
        "To survive a Rule 12 (b)(6) motion to dismiss, the plaintiff must plead",
        "enough facts to “state a claim to relief that is plausible on its face.”",
        "Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). A claim is facially",
        "plausible when the plaintiff pleads facts that allow the court to “draw the",
        "reasonable inference that the defendant is liable for the misconduct alleged.”",
        "Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). The Court must accept all well-",
        "pleaded facts as true. Lormand v. US Unwired, Inc., 565 F.3d 228, 239 (5 th Cir. 2009).4",
        "",
        "III. DISCUSSION",
        "Smith’s complaint does not allege that Acme owned the vessel on the day he",
        "was hurt. Here, the complaint fails to state a claim.",
    ], ["4  The Court may also consider documents attached to the motion when they are",
        "referenced in the complaint and central to the claim. Collins v. Morgan"]),
    ([
        "IV. CONCLUSION",
        "The remaining arguments need not be reached.5  For the foregoing reasons,",
        "IT IS ORDERED that the motion is GRANTED.",
    ] + SIGNATURE, ["Stanley Witter Reynolds, 224 F.3d 496, 498–99 (5th Cir. 2000).",
                    "5  Acme raised two further grounds."]),
)


class ReadDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = st.read_doc(SAMPLE)
        cls.all_text = "\n".join(p.text for p in cls.doc.paras)

    def test_stamps_and_page_numbers_leave_the_text(self):
        self.assertEqual(self.doc.pages, 3)
        self.assertNotIn("Document 20", self.all_text)
        self.assertNotIn("Page 2 of 3", self.all_text)
        for p in self.doc.paras:
            self.assertFalse(re.fullmatch(r"\d+", p.text), p.text)

    def test_each_paragraph_keeps_its_page(self):
        by_text = {p.text: p.page for p in self.doc.paras}
        self.assertEqual(by_text["BACKGROUND"], 1)
        self.assertEqual(by_text["LEGAL STANDARD"], 2)
        self.assertEqual(by_text["CONCLUSION"], 3)

    def test_footnotes_are_taken_out_and_numbered(self):
        fn = self.doc.footnotes
        self.assertEqual(sorted(fn), [1, 2, 3, 4, 5])
        self.assertEqual(fn[1], "R. Doc. 10.")
        self.assertEqual(fn[3], "R. Doc. 1 at 2–3.")
        self.assertNotIn("R. Doc. 10", self.all_text)

    def test_a_footnote_carried_onto_the_next_page_stays_whole(self):
        fn = self.doc.footnotes
        self.assertIn("Collins v. Morgan Stanley Witter Reynolds, 224 F.3d 496", fn[4])
        self.assertEqual(fn[5], "Acme raised two further grounds.")

    def test_markers_go_only_where_a_footnote_has_the_number(self):
        intro = self.doc.paras[0].text
        self.assertIn("failure to state a claim. Plaintiff opposes the motion. For the following", intro)
        self.assertIn("injured in 2019 while", self.all_text)          # a year is not a marker
        self.assertTrue(self.all_text.count("the vessel’s deck.") == 1)
        self.assertIn("(5th Cir. 2009).", self.all_text)
        self.assertNotIn("2009).4", self.all_text)
        self.assertIn("need not be reached. For the foregoing", self.all_text)

    def test_line_end_hyphens(self):
        self.assertIn("to dismiss plaintiff’s complaint", self.all_text)
        self.assertIn("accept all well-pleaded facts", self.all_text)   # a real hyphen stays

    def test_spacing_artifacts(self):
        self.assertIn("This case arises out of an accident on a vessel owned by Acme.", self.all_text)
        self.assertIn("Rule 12(b)(6) motion", self.all_text)
        self.assertIn("(5th Cir. 2009)", self.all_text)

    def test_caption_title_and_signature_are_not_text_or_headings(self):
        self.assertIn("JOHN SMITH", self.doc.caption)
        self.assertEqual(self.doc.title, "ORDER AND REASONS")
        self.assertEqual(heads(self.doc), [("I.", "BACKGROUND"), ("II.", "LEGAL STANDARD"), ("III.", "DISCUSSION"),
                                           ("IV.", "CONCLUSION")])
        self.assertNotIn("SARAH S. VANCE", self.all_text)
        self.assertNotIn("UNITED STATES DISTRICT JUDGE", self.all_text)
        self.assertNotIn("31st day of July", self.all_text)

    def test_paragraphs_join_wrapped_lines(self):
        std = [p for p in self.doc.paras if p.text.startswith("To survive")]
        self.assertEqual(len(std), 1)
        self.assertTrue(std[0].text.endswith("(5th Cir. 2009)."))


def styled(head_lines):
    """A short ruling whose section headings are head_lines, each followed by a paragraph."""
    body = list(CAPTION) + [" Before the Court is a motion to dismiss filed by Acme Marine, LLC.", ""]
    for h in head_lines:
        body += [h, "The Court states the law that governs this part of the ruling in a sentence of some length.", ""]
    return st.read_doc(ruling(body + SIGNATURE))


class HeadingStyleTest(unittest.TestCase):
    def test_unnumbered_capitals(self):        # Judge Barbier's layout
        d = styled(["FACTS AND PROCEDURAL BACKGROUND", "LEGAL STANDARD", "DISCUSSION", "CONCLUSION"])
        self.assertEqual(heads(d), [("", "FACTS AND PROCEDURAL BACKGROUND"), ("", "LEGAL STANDARD"),
                                    ("", "DISCUSSION"), ("", "CONCLUSION")])

    def test_capitals_over_roman_title_case(self):   # Judge Morgan's layout
        d = styled(["BACKGROUND", "LEGAL STANDARD", "I. Rule 12(b)(1) Standard", "II. Rule 12(b)(6) Standard",
                    "LAW AND ANALYSIS"])
        self.assertEqual(heads(d), [("", "BACKGROUND"), ("", "LEGAL STANDARD"), ("I.", "Rule 12(b)(1) Standard"),
                                    ("II.", "Rule 12(b)(6) Standard"), ("", "LAW AND ANALYSIS")])

    def test_roman_over_lower_case_letters(self):    # Judge Guidry's layout
        d = styled(["I. BACKGROUND", "II. LAW AND ANALYSIS", "a. Summary Judgment Standard",
                    "b. Genuine Issues of Material Fact Exist"])
        self.assertEqual(heads(d), [("I.", "BACKGROUND"), ("II.", "LAW AND ANALYSIS"),
                                    ("a.", "Summary Judgment Standard"),
                                    ("b.", "Genuine Issues of Material Fact Exist")])
        levels = [p.level for p in d.paras if p.kind == "h"]
        self.assertLess(levels[1], levels[2])

    def test_title_case_roman(self):                 # Judge Zainey's layout
        d = styled(["I. Background", "II. Discussion"])
        self.assertEqual(heads(d), [("I.", "Background"), ("II.", "Discussion")])

    def test_roman_letters_and_lower_roman(self):    # Judge Lemelle's layout
        d = styled(["III. LAW AND ANALYSIS", "A. Legal Standard", "B. Analysis", "i. FMLA Interference and Retaliation",
                    "ii. Defamation"])
        self.assertEqual([h[0] for h in heads(d)], ["III.", "A.", "B.", "i.", "ii."])
        self.assertEqual(heads(d)[3][1], "FMLA Interference and Retaliation")

    def test_numbered_sub_headings(self):
        d = styled(["II. DISCUSSION", "A. Age Discrimination Claim", "1. Prima Facie Case", "2. Pretext"])
        self.assertEqual([h[0] for h in heads(d)], ["II.", "A.", "1.", "2."])

    def test_spacing_inside_labels_and_words(self):
        d = styled(["IV . Analysis", "CO NCLUSION"])
        hs = heads(d)
        self.assertEqual(hs[0], ("IV.", "Analysis"))
        self.assertEqual(st._heading_kind(hs[1][1]), "end")

    def test_a_short_citation_line_is_not_a_heading(self):
        body = list(CAPTION) + [
            "II. LEGAL STANDARD",
            "The Fifth Circuit has explained the rule this way:",
            "A court may dismiss a claim when the complaint does not plead facts that make the claim",
            "plausible, and a court does not accept legal conclusions as true.",
            "Id. at 5.",
            "Courts apply the rule to each claim separately.",
            "",
            "III. DISCUSSION",
            "Smith’s claim fails.",
        ] + SIGNATURE
        d = st.read_doc(ruling(body))
        self.assertEqual(heads(d), [("II.", "LEGAL STANDARD"), ("III.", "DISCUSSION")])
        self.assertFalse(any(p.text == "Id. at 5." for p in d.paras))

    def test_the_close_of_a_citation_cut_after_an_abbreviation_is_not_a_heading(self):
        body = list(CAPTION) + [
            "II. LEGAL STANDARD",
            "A complaint must plead facts that show the pleader is entitled to relief, and labels and conclusions",
            "will not do. Ashcroft v. Iqbal, 556 U.S. 662, 679 (2009) (quoting Fed. R. Civ.",
            "P. 8(a)(2)) (alteration omitted).",
            "In considering a Rule 12(b)(6) motion, a court first sets aside the complaint’s legal conclusions.",
            "",
            "III. DISCUSSION",
            "Smith’s claim fails.",
        ] + SIGNATURE
        d = st.read_doc(ruling(body))
        self.assertEqual(heads(d), [("II.", "LEGAL STANDARD"), ("III.", "DISCUSSION")])
        self.assertTrue(any("Fed. R. Civ. P. 8(a)(2)) (alteration omitted)." in p.text for p in d.paras))

    def test_a_heading_whose_record_cite_wraps(self):
        body = list(CAPTION) + [
            "III. ANALYSIS",
            "A. Defendant Michael Jones’s motion for summary judgment on every claim against him (Rec.",
            "Doc. 100)",
            "",
            "1. Qualified Immunity",
            "Jones contends that he is entitled to qualified immunity for each claim that Smith brings.",
        ] + SIGNATURE
        d = st.read_doc(ruling(body))
        self.assertEqual(heads(d), [
            ("III.", "ANALYSIS"),
            ("A.", "Defendant Michael Jones’s motion for summary judgment on every claim against him (Rec. Doc. 100)"),
            ("1.", "Qualified Immunity")])


class UnitTest(unittest.TestCase):
    def test_units_rebuild_the_paragraph(self):
        para = ("Summary judgment is appropriate when “there is no genuine dispute as to any material fact.” "
                "Fed. R. Civ. P. 56(a). A dispute is genuine when the evidence would allow a reasonable jury to "
                "return a verdict for the nonmoving party. Lincoln Prop. Co. v. Roche, 546 U.S. 81, 84 (2005); "
                "see also St. Paul Mercury Ins. Co. v. Williamson, 224 F.3d 425, 435 (5th Cir. 2000). The Court "
                "views the facts in the light most favorable to the nonmovant. Id. at 436. That same rule applies "
                "with respect to a motion to dismiss pursuant to F.R.C.P. Rule 12(b)(6). Judge Lance M. Africk "
                "noted as much.")
        units = st.split_units(para)
        self.assertEqual(" ".join(units), para)
        self.assertEqual(len(units), 5)
        self.assertTrue(units[0].endswith("Fed. R. Civ. P. 56(a)."))
        self.assertTrue(units[1].endswith("224 F.3d 425, 435 (5th Cir. 2000)."))
        self.assertTrue(units[2].endswith("Id. at 436."))
        self.assertTrue(units[3].endswith("F.R.C.P. Rule 12(b)(6)."))

    def test_short_forms_and_unclosed_parentheticals_attach(self):
        para = ("The burden rests on the party asserting jurisdiction. 688 F. Supp. 2d at 613. A non-party may "
                "not remove. Valencia v. Allstate Tex. Lloyd's, 976 F.3d 593, 595 (5th Cir. 2020) (citing Salazar v. "
                "Allstate Tex. Lloyd's, Inc., 455 F.3d 571, 575 (5th Cir. 2006). See id.")
        units = st.split_units(para)
        self.assertEqual(len(units), 2)
        self.assertTrue(units[1].endswith("See id."))

    def test_a_quotation_of_several_sentences_stays_one_unit(self):
        para = ("The court explained: “A party must act promptly. Delay defeats the request.” Smith v. Jones, 1 F.4th "
                "1, 2 (5th Cir. 2021). The rule is settled.")
        units = st.split_units(para)
        self.assertEqual(len(units), 2)
        self.assertTrue(units[0].startswith("The court explained: “A party must act promptly. Delay"))

    def test_sentences_keep_abbreviations(self):
        s = st.sentences("See Houston Indep. Sch. Dist. v. Bobby R., 200 F.3d 341 (5th Cir. 2000). The Court agrees.")
        self.assertEqual(len(s), 2)
        self.assertEqual(st.cite_kind(s[0]), "auth")
        self.assertEqual(st.cite_kind("R. Doc. 12 at 3."), "record")
        self.assertEqual(st.cite_kind("The Court agrees."), "")


class CaseTermsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        body = list(CAPTION) + [
            " Before the Court is the motion of defendant Bayou Towing Company (“Bayou”) to dismiss the claims of",
            "plaintiff Ama Asante-Chioke. Plaintiff Gelishia Harris’s Title VII claim is also before the Court.",
            "",
            "I. BACKGROUND",
            "The parties dispute the facts.",
        ] + SIGNATURE
        cls.doc = st.read_doc(ruling(body))
        cls.terms = st.case_terms(cls.doc, "Smith v. Acme Marine, LLC et al")

    def test_party_names_and_short_names(self):
        for t in ("Smith", "Acme", "Bayou", "Harris", "Chioke"):
            self.assertIn(t, self.terms)
        for t in ("Title", "VII", "LLC", "Plaintiff", "Court"):
            self.assertNotIn(t, self.terms)

    def test_is_specific(self):
        yes = [
            "Smith alleges that he was injured on the vessel.",
            "Plaintiff argues that the claim is timely.",
            "According to Plaintiff, the policy lapsed in May.",
            "The authorities relied on by both parties do not address the point.",
            "The Court’s prior Order dismissed the federal claims.",
            "The Court need not reach the second question.",
            "The Court will not grant Plaintiffs leave to amend.",
            "Here, the complaint pleads no facts about the vessel.",
            "The next task is determining whether Plaintiff has pleaded these allegations with particularity.",
            "Bayou moves to dismiss under Rule 12(b)(6).",
        ]
        no = [
            "A plaintiff must plead facts that make the claim plausible.",
            "The plaintiff bears the burden of proof at trial.",
            "Summary judgment is appropriate when there is no genuine dispute as to any material fact.",
            "Once the movant demonstrates the absence of a genuine dispute, the nonmovant must point to evidence.",
            "Courts freely give leave to amend when justice so requires.",
        ]
        for s in yes:
            self.assertTrue(st.is_specific(s, self.terms), s)
        for s in no:
            self.assertFalse(st.is_specific(s, self.terms), s)


TOPIC_SENTENCES = {
    "r12b6": "To survive a Rule 12(b)(6) motion to dismiss, a complaint must state a claim to relief that is plausible on its face.",
    "r12b1": "A motion under Rule 12(b)(1) challenges the court's subject matter jurisdiction, and the party asserting jurisdiction bears the burden.",
    "r12b2": "When a nonresident defendant moves to dismiss for lack of personal jurisdiction under Rule 12(b)(2), the plaintiff must show minimum contacts with the forum.",
    "r12b5": "Under Rule 12(b)(5), a defendant may move to dismiss for insufficient service of process, and the serving party bears the burden of showing valid service.",
    "r12c": "A motion for judgment on the pleadings under Rule 12(c) is reviewed under the same standard as a Rule 12(b)(6) motion.",
    "r12e": "A party may move for a more definite statement under Rule 12(e) when a pleading is so vague or ambiguous that the party cannot reasonably prepare a response.",
    "r56": "Summary judgment is appropriate when there is no genuine dispute as to any material fact and the movant is entitled to judgment as a matter of law.",
    "remand": "A defendant may remove a civil action from state court under 28 U.S.C. § 1441, and the removal statute is strictly construed with any doubt resolved in favor of remand.",
    "joinder": "To establish improper joinder, the removing party must show that there is no reasonable basis to predict that the plaintiff might recover against the in-state defendant.",
    "arbitration": "The Federal Arbitration Act reflects a liberal federal policy favoring arbitration agreements, and courts ask whether the parties agreed to arbitrate the dispute.",
    "daubert": "Federal Rule of Evidence 702 governs the admissibility of expert testimony, and the court acts as a gatekeeper under Daubert to ensure reliability and relevance.",
    "injunction": "A party seeking a preliminary injunction must show a substantial likelihood of success on the merits, a substantial threat of irreparable injury, that the threatened injury outweighs any harm, and that the injunction will not disserve the public interest.",
    "recon": "A motion for reconsideration of an interlocutory order is governed by Rule 54(b), under which the court may revise its decision at any time before final judgment.",
    "amend": "Rule 15(a) provides that the court should freely give leave to amend when justice so requires, though leave may be denied for undue delay, bad faith, or futility.",
    "transfer": "Under 28 U.S.C. § 1404(a), a district court may transfer a civil action to any other district where it might have been brought for the convenience of parties and witnesses.",
    "default": "A default judgment under Rule 55 requires the entry of default by the clerk before the plaintiff may move the court for a default judgment.",
    "fees": "The lodestar is calculated by multiplying the number of hours reasonably expended by a reasonable hourly rate, and the court may adjust it under the Johnson factors.",
    "compel": "Under Rule 37(a), a party may move to compel discovery when the opposing party fails to answer interrogatories or produce documents within the scope of Rule 26(b)(1).",
    "protective": "Under Rule 26(c), the court may, for good cause, issue a protective order to protect a party from annoyance, embarrassment, oppression, or undue burden.",
    "qi": "Qualified immunity shields government officials from liability unless their conduct violated a clearly established constitutional right of which a reasonable person would have known.",
    "sanctions": "Rule 11(b) requires an attorney who signs a pleading to certify that it is not presented for any improper purpose, and a motion for Rule 11 sanctions must be served under the 21-day safe harbor of Rule 11(c)(2) before it is filed.",
    "stay": "A district court has the inherent power to stay proceedings to control its docket, and under Landis v. North American Co. the court weighs competing interests and maintains an even balance.",
    "rrreview": "The district judge must determine de novo any part of the magistrate judge's report and recommendation to which a party has properly objected under 28 U.S.C. § 636(b)(1).",
    "intervene": "Under Rule 24(a), a party may intervene as of right when it claims an interest relating to the property or transaction that is the subject of the action.",
    # the narrower standards split from a broader one (standards_text.SPLITS)
    "r59e": "A Rule 59(e) motion to alter or amend a judgment calls into question the correctness of a judgment and must be filed no later than 28 days after the entry of the judgment.",
    "r16b4": "Rule 16(b)(4) provides that a scheduling order may be modified only for good cause and with the judge's consent, which requires a showing that the deadlines cannot reasonably be met despite the diligence of the party needing the extension.",
    "r56d": "Under Rule 56(d), if a nonmovant shows by affidavit or declaration that it cannot present facts essential to justify its opposition, the court may defer considering a motion for summary judgment or allow time to take discovery.",
    "spoliation": "A party seeking an adverse inference for spoliation of evidence must show that the spoliating party controlled the evidence, had a duty to preserve it, and destroyed it in bad faith.",
    "fsc": "Under Atlantic Marine, a valid forum-selection clause is given controlling weight in all but the most exceptional cases, and the plaintiff's choice of forum merits no weight.",
    # split from stays, class certification, and sanctions in the second review (Dec. 26, 2026), and Rule 41(b)
    "stayappeal": "In deciding a motion to stay a judgment pending appeal, the court considers whether the stay applicant has made a strong showing that it is likely to succeed on the merits and whether it will be irreparably injured absent a stay.",
    "staydisc": "A trial court has broad discretion and inherent power to stay discovery until preliminary questions that may dispose of the case are determined.",
    "flsa": "Unlike a Rule 23 class action, a collective action under 29 U.S.C. § 216(b) of the FLSA binds only the similarly situated employees who opt in, and under Swales the court decides at the outset whether the employees are similarly situated.",
    "settlement": "Before approving the settlement of a class action under Rule 23(e), the court must find that the settlement is fair, reasonable, and adequate, weighing the Reed factors.",
    "r37b": "Rule 37(b) authorizes sanctions, including dismissal, when a party fails to obey an order to provide or permit discovery.",
    "s1927": "Under 28 U.S.C. § 1927, an attorney who multiplies the proceedings unreasonably and vexatiously may be required to satisfy the excess costs and attorney's fees, and the court's inherent power to sanction bad-faith conduct must be exercised with restraint.",
    "r41b": "Under Rule 41(b), a district court may dismiss an action sua sponte for failure to prosecute or to comply with a court order, and dismissal with prejudice requires a clear record of delay or contumacious conduct.",
}


class TopicTest(unittest.TestCase):
    def test_each_standard_names_its_topic(self):
        self.assertGreaterEqual(len(TOPIC_SENTENCES), 15)
        for key, text in TOPIC_SENTENCES.items():
            sc = st.topic_scores(text)
            best = max(sc, key=sc.get) if sc else None
            self.assertEqual(best, key, f"{key}: {dict(sc)}")

    def test_every_topic_key_reads_a_score(self):
        sc = st.topic_scores(TOPIC_SENTENCES["r56"])
        keys = [t[0] for t in st.TOPICS]
        self.assertEqual(keys[0], "r12b6")
        self.assertEqual(len(keys), len(set(keys)))
        for k in keys:
            self.assertIsInstance(sc[k], float)
        self.assertEqual(sc["remand"], 0.0)
        for t in st.TOPICS:
            self.assertEqual(len(t), 3)

    def test_the_heading_weighs_in(self):
        plain = st.topic_scores("The court considers the factors below.")
        headed = st.topic_scores("The court considers the factors below.", "Motion to Transfer Venue")
        self.assertEqual(plain.get("transfer", 0.0), 0.0)
        self.assertGreater(headed["transfer"], 0.0)


    def test_the_narrower_standards_have_their_own_keys(self):
        keys = [t[0] for t in st.TOPICS]
        for child, parent in (("r59e", "recon"), ("r16b4", "amend"), ("r56d", "r56"), ("spoliation", "sanctions"),
                              ("fsc", "transfer")):
            self.assertIn(child, keys)
            self.assertEqual(keys.index(child), keys.index(parent) + 1, child)   # listed after the standard it left
            self.assertIn(parent, st.SPLITS[child][0])
        # several standards split from one are listed together after it
        for parent, children in (("stay", ("stayappeal", "staydisc")), ("classcert", ("flsa", "settlement")),
                                 ("sanctions", ("spoliation", "r37b", "s1927"))):
            self.assertEqual(keys[keys.index(parent) + 1: keys.index(parent) + 1 + len(children)], list(children))
            for child in children:
                self.assertIn(parent, st.SPLITS[child][0])
        self.assertEqual([t[1] for t in st.TOPICS if t[0] == "sanctions"], ["Rule 11"])
        # a parent's own sentence does not read the narrower standard
        sc = st.topic_scores(TOPIC_SENTENCES["recon"])
        self.assertEqual(sc["r59e"], 0.0)
        self.assertGreater(sc["recon"], 0.0)


R59E = ("A Rule 59(e) motion calls into question the correctness of a judgment. Templet v. HydroChem Inc., 367 F.3d 473, 478 "
        "(5th Cir. 2004). Rule 59(e) serves the narrow purpose of allowing a party to correct manifest errors of law or fact "
        "or to present newly discovered evidence. Waltman v. Int'l Paper Co., 875 F.2d 468, 473 (5th Cir. 1989). A motion to "
        "alter or amend a judgment must be filed no later than 28 days after the entry of the judgment. Fed. R. Civ. P. 59(e).")
RECON_TAIL = ("Reconsideration is an extraordinary remedy that should be used sparingly. Templet, 367 F.3d at 479. Such a "
              "motion is not the proper vehicle for rehashing evidence, legal theories, or arguments that could have been "
              "offered or raised before the ruling. Id.")
R54B_FORM = ("Rule 54(b) provides that an order adjudicating fewer than all the claims may be revised at any time before the "
             "entry of a judgment adjudicating all the claims. Fed. R. Civ. P. 54(b). Under Rule 54(b), the court is free to "
             "reconsider and reverse its decision for any reason it deems sufficient. Austin v. Kroger Tex., L.P., 864 F.3d "
             "326, 336 (5th Cir. 2017). Courts in this district evaluate Rule 54(b) motions under the same standards that "
             "govern Rule 59(e) motions to alter or amend a final judgment. Castrillo v. Am. Home Mortg. Servicing, Inc., No. "
             "09-4369, 2010 WL 1424398, at *3 (E.D. La. Apr. 5, 2010).")
ATL_MARINE = ("A valid forum-selection clause is given controlling weight in all but the most exceptional cases. Atl. Marine "
              "Constr. Co. v. U.S. Dist. Ct. for the W. Dist. of Tex., 571 U.S. 49, 63 (2013). The plaintiff's choice of "
              "forum merits no weight, and the court must deem the private-interest factors to weigh entirely in favor of "
              "the preselected forum. Id. at 63-64. The court may consider arguments about public-interest factors only. Id. "
              "at 64.")
R16B4 = ("A scheduling order may be modified only for good cause and with the judge's consent. Fed. R. Civ. P. 16(b)(4). Good "
         "cause requires a showing that the deadlines cannot reasonably be met despite the diligence of the party needing the "
         "extension. S&W Enters., L.L.C. v. SouthTrust Bank of Ala., NA, 315 F.3d 533, 535 (5th Cir. 2003). Courts consider "
         "four factors: (1) the explanation for the failure to timely comply; (2) the importance of the modification; (3) "
         "the potential prejudice in allowing it; and (4) the availability of a continuance to cure such prejudice. Id. at 536.")
R15A = ("Rule 15(a) provides that the court should freely give leave when justice so requires. Fed. R. Civ. P. 15(a)(2). "
        "Leave to amend is by no means automatic, but the court must possess a substantial reason to deny it. Jones v. "
        "Robinson Prop. Grp., L.P., 427 F.3d 987, 994 (5th Cir. 2005). The court considers undue delay, bad faith or "
        "dilatory motive, repeated failure to cure deficiencies, undue prejudice to the opposing party, and futility of the "
        "amendment. Foman v. Davis, 371 U.S. 178, 182 (1962). When the deadline in a scheduling order has passed, Rule "
        "16(b)(4) governs. S&W Enters., L.L.C. v. SouthTrust Bank of Ala., NA, 315 F.3d 533, 536 (5th Cir. 2003).")


class SplitTest(unittest.TestCase):
    """A section of a broader standard that states a narrower one goes where most of its sentences point."""

    def topics(self, *paras):
        d = section_doc(("h", "II. LEGAL STANDARD"), *[("p", p) for p in paras], ("h", "III. DISCUSSION"),
                        ("p", "Smith's motion repeats the arguments in his opposition."))
        return [b.topic for b in st.standard_blocks(d)]

    def test_a_rule_59e_section(self):
        self.assertEqual(self.topics(R59E, RECON_TAIL), ["r59e"])

    def test_a_rule_54b_section_that_borrows_the_rule_59e_considerations(self):
        # Rule 54(b) named, then Rule 59(e)'s considerations borrowed: the section stays Rule 54(b)'s
        self.assertEqual(self.topics(R54B_FORM, RECON_TAIL), ["recon"])
        self.assertEqual(self.topics(R54B_FORM, R59E), ["recon"])

    def test_a_forum_selection_clause_section(self):
        self.assertEqual(self.topics(ATL_MARINE), ["fsc"])

    def test_a_scheduling_order_section(self):
        self.assertEqual(self.topics(R16B4), ["r16b4"])

    def test_one_sentence_of_the_narrower_standard_does_not_move_the_section(self):
        self.assertEqual(self.topics(R15A), ["amend"])

R12B1 = ("Federal Rule of Civil Procedure 12(b)(1) allows a party to move to dismiss for lack of subject matter "
         "jurisdiction. The party asserting jurisdiction bears the burden of proving that it exists. Ramming v. "
         "United States, 281 F.3d 158, 161 (5th Cir. 2001). A court may find a lack of subject matter jurisdiction "
         "on the complaint alone, the complaint supplemented by undisputed facts, or the complaint supplemented by "
         "undisputed facts and the court's resolution of disputed facts. Id.")
R12B6 = ("To survive a Rule 12(b)(6) motion to dismiss, a complaint must contain enough facts to state a claim to "
         "relief that is plausible on its face. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). The court "
         "accepts all well-pleaded facts as true and views them in the light most favorable to the plaintiff. "
         "Lormand v. US Unwired, Inc., 565 F.3d 228, 239 (5th Cir. 2009).")
R12B6_MORE = ("The factual allegations in the complaint must be enough to raise a right to relief above the speculative "
              "level. Twombly, 550 U.S. at 555. The court must accept all well-pleaded facts as true and must draw all "
              "reasonable inferences in favor of the plaintiff. Lormand v. U.S. Unwired, Inc., 565 F.3d 228, 232 (5th Cir. "
              "2009). However, conclusory allegations or legal conclusions masquerading as factual conclusions will not "
              "suffice to prevent a motion to dismiss. Beavers v. Metro. Life Ins. Co., 566 F.3d 436, 439 (5th Cir. 2009).")
R56_MORE = ("A dispute about a material fact is genuine if the evidence is such that a reasonable jury could return a verdict "
            "for the nonmoving party. Anderson v. Liberty Lobby, Inc., 477 U.S. 242, 248 (1986). The court views the "
            "evidence in the light most favorable to the nonmovant and draws all reasonable inferences in its favor. "
            "Reid v. State Farm Mut. Auto. Ins. Co., 784 F.2d 577, 578 (5th Cir. 1986). Unsubstantiated assertions and "
            "conclusory allegations do not defeat a motion for summary judgment. Hopper v. Frank, 16 F.3d 92, 97 (5th "
            "Cir. 1994).")
R56A = ("Summary judgment is appropriate when there is no genuine dispute as to any material fact and the movant is "
        "entitled to judgment as a matter of law. Fed. R. Civ. P. 56(a). A dispute is genuine if the evidence is such "
        "that a reasonable jury could return a verdict for the nonmoving party. Anderson v. Liberty Lobby, Inc., 477 "
        "U.S. 242, 248 (1986).")
R56B = ("If the nonmoving party will bear the burden of proof at trial, the movant may point to the absence of "
        "evidence supporting the nonmovant's case. Celotex Corp. v. Catrett, 477 U.S. 317, 325 (1986). The nonmovant "
        "must then designate specific facts showing a genuine issue for trial. Id. at 324.")


def wrap(text, width=90):
    """Text broken into lines as pypdf gives them."""
    out, line = [], ""
    for w in text.split(" "):
        if line and len(line) + 1 + len(w) > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}" if line else w
    return out + [line]


def section_doc(*parts):
    """A ruling from parts: ("h", heading) or ("p", paragraph text)."""
    body = list(CAPTION) + [" Before the Court is the motion of defendant Acme Marine, LLC, which Smith opposes.", ""]
    for kind, text in parts:
        body += [text, ""] if kind == "h" else wrap(text) + [""]
    return st.read_doc(ruling(body + ["IT IS ORDERED that the motion is GRANTED.", ""] + SIGNATURE))


class BlockTest(unittest.TestCase):
    def test_a_heading_names_the_standard(self):
        blocks = st.standard_blocks(st.read_doc(SAMPLE))
        self.assertEqual([(b.topic, b.method) for b in blocks], [("r12b6", "heading")])
        b = blocks[0]
        self.assertEqual(b.heading, "LEGAL STANDARD")
        self.assertTrue(text_of(b).startswith("To survive a Rule 12(b)(6) motion"))
        self.assertNotIn("Collins", text_of(b))            # footnotes are not part of a block
        self.assertNotIn("Smith’s complaint", text_of(b))
        self.assertGreater(b.conf, 0.5)
        self.assertEqual(b.paras[0][0].page, 2)

    def test_one_block_per_sub_heading(self):
        d = section_doc(("h", "I. BACKGROUND"), ("p", "Smith worked on Acme's vessel and was hurt in 2024."),
                        ("h", "II. LEGAL STANDARD"), ("h", "A. Rule 12(b)(1)"), ("p", R12B1),
                        ("h", "B. Rule 12(b)(6)"), ("p", R12B6), ("h", "III. DISCUSSION"),
                        ("p", "Smith's complaint pleads no facts about the vessel's owner."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method, b.heading) for b in blocks],
                         [("r12b1", "heading", "Rule 12(b)(1)"), ("r12b6", "heading", "Rule 12(b)(6)")])

    def test_two_standards_in_one_section_split_by_paragraph(self):
        remand = ("A defendant may remove a civil action from state court if the federal court would have had original "
                  "jurisdiction. 28 U.S.C. § 1441(a). The removing party bears the burden of showing that federal "
                  "jurisdiction exists and that removal was proper, and any doubt is resolved in favor of remand. "
                  "Manguno v. Prudential Prop. & Cas. Ins. Co., 276 F.3d 720, 723 (5th Cir. 2002).")
        joinder = ("A removing party may establish improper joinder by showing that there is no reasonable basis to "
                   "predict that the plaintiff might be able to recover against the in-state defendant. Smallwood v. "
                   "Ill. Cent. R.R. Co., 385 F.3d 568, 573 (5th Cir. 2004) (en banc). The court may conduct a Rule "
                   "12(b)(6)-type analysis of the complaint to decide whether it states a claim against the in-state "
                   "defendant. Id.")
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", remand), ("p", joinder), ("h", "III. DISCUSSION"),
                        ("p", "Smith's petition names Acme's captain, who lives in Louisiana."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method) for b in blocks], [("remand", "split"), ("joinder", "split")])
        self.assertEqual(blocks[0].end, blocks[1].start)

    def test_a_lead_block_ends_where_the_ruling_turns_to_the_case(self):
        d = section_doc(("h", "I. BACKGROUND"), ("p", "Smith worked on Acme's vessel and was hurt in 2024."),
                        ("h", "II. LAW AND ANALYSIS"), ("p", R56A), ("p", R56B),
                        ("p", "Here, Smith points to his own deposition, in which he testified that the deck was wet. "
                              "Acme offers no evidence that it was dry."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method) for b in blocks], [("r56", "lead")])
        self.assertEqual(len(blocks[0].paras), 2)
        self.assertNotIn("deposition", text_of(blocks[0]))

    def test_a_lead_block_may_open_after_the_parties_positions(self):
        d = section_doc(("h", "II. DISCUSSION"),
                        ("p", "Acme moves to dismiss, arguing that Smith pleads no facts about the vessel's owner."),
                        ("p", "In opposition, Smith argues that the complaint names Acme as the owner and operator."),
                        ("p", R12B6),
                        ("p", "Here, the complaint states only that Acme owned a vessel."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method) for b in blocks], [("r12b6", "lead")])
        self.assertTrue(text_of(blocks[0]).startswith("To survive"))

    def test_the_last_paragraph_is_cut_where_it_turns_to_the_case(self):
        mixed = R56B + " Here, Smith testified that the deck was wet, and Acme offers nothing to the contrary."
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R56A), ("p", mixed), ("h", "III. DISCUSSION"),
                        ("p", "Smith's evidence shows a genuine dispute."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r56"])
        self.assertTrue(text_of(blocks[0]).endswith("Id. at 324."))

    def test_the_block_ends_before_a_paragraph_on_the_case(self):
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R56A),
                        ("p", "Smith argues that Acme's captain saw the spill. Acme responds that the captain was "
                              "ashore. Smith has offered the captain's log."),
                        ("p", R56B), ("h", "III. DISCUSSION"), ("p", "Smith's evidence shows a genuine dispute."))
        blocks = st.standard_blocks(d)
        self.assertEqual(blocks[0].topic, "r56")
        self.assertNotIn("captain", text_of(blocks[0]))

    def test_substantive_law_after_the_standard_is_its_own_block(self):
        md = [
            "To make out a prima facie case of discrimination, a plaintiff must show that she belongs to a protected "
            "class, that she was qualified for the position, that she suffered an adverse employment action, and that "
            "others outside the class were treated more favorably. McDonnell Douglas Corp. v. Green, 411 U.S. 792, "
            "802 (1973).",
            "If the plaintiff makes that showing, the employer must articulate a legitimate, nondiscriminatory reason "
            "for its decision. Tex. Dep't of Cmty. Affs. v. Burdine, 450 U.S. 248, 254 (1981).",
            "The plaintiff must then show that the employer's reason is a pretext for discrimination. Reeves v. "
            "Sanderson Plumbing Prods., Inc., 530 U.S. 133, 143 (2000).",
        ]
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R56A), ("p", R56B), ("p", md[0]), ("p", md[1]),
                        ("p", md[2]), ("h", "III. DISCUSSION"), ("p", "Smith's evidence shows a genuine dispute."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r56", "other"])
        self.assertEqual(len(blocks[0].paras), 2)

    def test_the_law_of_the_claim_after_the_standard_is_its_own_block(self):
        # Savoie (2:15-cv-01220 doc 800): one paragraph on the law of an asbestos claim, then a sentence on what
        # defeats summary judgment in such a case
        claim = ("In an asbestos exposure case under Louisiana law, the claimant must demonstrate that (1) he had "
                 "significant exposure to the product complained of, and that (2) this exposure was a substantial "
                 "factor in bringing about his injury. Rando v. Anco Insulations Inc., 2008-1163 (La. 5/22/09), 16 So. "
                 "3d 1065, 1091. The plaintiff bears the burden of proof on both elements. Vodanovich v. A.P. Green "
                 "Indus., Inc., 2003-1079 (La. App. 4 Cir. 3/3/04), 869 So. 2d 930, 932.")
        defeat = ("To defeat a motion for summary judgment concerning the plaintiff's exposure to asbestos, a plaintiff "
                  "need only show that a reasonable jury could conclude that it is more likely than not that he inhaled "
                  "the defendant's asbestos fibers. Held v. Avondale Indus., Inc., 95-1018 (La. App. 5 Cir. 4/30/96), "
                  "672 So. 2d 1106, 1109.")
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R56A), ("p", R56B), ("p", claim), ("p", defeat),
                        ("h", "III. DISCUSSION"), ("p", "Smith worked beside the insulators at Acme's shipyard."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r56", "other"])
        self.assertNotIn("asbestos", text_of(blocks[0]))
        # a paragraph of other law within the standard that does not open on the claim's law stays
        self.assertTrue(st._CLAIM_LAW_RX.match("Under Louisiana law, in an asbestos exposure case, the claimant must show"))
        self.assertFalse(st._CLAIM_LAW_RX.match("Under Louisiana law, attorney's fees are recoverable only where"))

    def test_the_decree_ends_a_section(self):
        d = section_doc(("h", "II. LAW AND ANALYSIS"), ("p", R56A), ("p", R56B),
                        ("p", "Accordingly, IT IS ORDERED that the motion for summary judgment is DENIED."),
                        ("p", R12B6))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r56"])

    def test_the_rule_for_pro_se_pleadings_closes_the_standard(self):
        status = ("In the instant case, Smith is proceeding pro se. “While pro se complaints are held to less "
                  "stringent standards than those drafted by a lawyer, conclusory allegations or legal conclusions "
                  "masquerading as factual conclusions will not suffice to prevent a motion to dismiss.” Bell v. State "
                  "Prison Offs., No. 23-30339, 2024 WL 2863293, at *3 (5th Cir. June 6, 2024).")
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R12B6), ("p", status), ("h", "III. DISCUSSION"),
                        ("p", "Smith's complaint pleads no facts about the vessel's owner."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method) for b in blocks], [("r12b6", "heading")])
        self.assertEqual(len(blocks[0].paras), 2)
        self.assertTrue(blocks[0].paras[1][0].text.startswith("“While pro se complaints"))  # the status sentence is out
        rule = ("While a pro se litigant’s pleadings are held to “less stringent standards than formal pleadings "
                "drafted by lawyers,” Haines v. Kerner, 404 U.S. 519, 520 (1972), “a pro se litigant is not exempt "
                "from compliance with relevant rules of procedural and substantive law.” Birl v. Estelle, 660 F.2d "
                "592, 593 (5th Cir. 1981).")
        d = section_doc(("h", "II. ANALYSIS"), ("p", R12B6), ("p", rule), ("h", "A. Negligence Claim"),
                        ("p", "Here, the complaint states only that Acme owned a vessel."))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.method) for b in blocks], [("r12b6", "lead")])
        self.assertIn("Haines", text_of(blocks[0]))

    def test_a_paragraph_that_states_its_standard_in_full_leaves_the_reconsideration_block(self):
        # Sunland (2:23-cv-01665 doc 82): the reconsideration standard, then the Rule 12(b)(6) standard in full
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", R54B_FORM), ("p", R12B6 + " " + R12B6_MORE),
                        ("h", "III. DISCUSSION"), ("p", "Smith's motion repeats the arguments the Court rejected."))
        self.assertEqual([b.topic for b in st.standard_blocks(d)], ["recon", "r12b6"])
        # under a heading on reconsideration, paragraphs that state only the Rule 56 standard make one block
        # (2:19-cv-02340 doc 223)
        d = section_doc(("h", "II. LEGAL STANDARD"), ("h", "A. Motion to Reconsider Motions for Partial Summary Judgment"),
                        ("p", R56A), ("p", R56B + " " + R56_MORE), ("h", "III. DISCUSSION"),
                        ("p", "Smith's motion repeats the arguments the Court rejected."))
        self.assertEqual([b.topic for b in st.standard_blocks(d)], ["r56"])

    def test_a_paragraph_on_rule_12b1_turns_to_rule_12b6(self):
        # Chase Catering (2:25-cv-02359 doc 19): a sentence that compares the standards does not hold the turn back
        both = ("In deciding a motion to dismiss for lack of subject matter jurisdiction under Federal Rule of Civil "
                "Procedure 12(b)(1), the district court is free to weigh the evidence and resolve factual disputes in "
                "order to satisfy itself that it has the power to hear the case. Montez v. Dep't of Navy, 392 F.3d 147, "
                "149 (5th Cir. 2004). The party asserting jurisdiction must carry the burden of proof for a Rule "
                "12(b)(1) motion to dismiss. Randall D. Wolcott, M.D., P.A. v. Sebelius, 635 F.3d 757, 762 (5th Cir. "
                "2011). The standard of review for a motion to dismiss under Rule 12(b)(1) is the same as that for a "
                "motion to dismiss pursuant to Rule 12(b)(6). United States v. City of New Orleans, No. 02-3618, 2003 WL "
                "22208578, at *1 (E.D. La. Sept. 19, 2003). If a court lacks subject matter jurisdiction, it should "
                "dismiss without prejudice. In re Great Lakes Dredge & Dock Co., 624 F.3d 201, 209 (5th Cir. 2010). "
                "When a Rule 12(b)(1) motion is filed in conjunction with other Rule 12 motions, the court should "
                "consider the Rule 12(b)(1) jurisdictional attack before addressing any attack on the merits. Id. "
                + R12B6 + " " + R12B6_MORE)
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", both), ("h", "III. DISCUSSION"),
                        ("p", "Smith's complaint pleads no facts about the vessel's owner."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r12b1", "r12b6"])
        self.assertTrue(text_of(blocks[1]).startswith("To survive a Rule 12(b)(6) motion"))

    def test_one_sentence_of_the_standard_before_the_case_closes_the_run(self):
        # Hamm (2:20-cv-01515 doc 357): "Thus, when read together, Rules 23(a) and 23(b)(3) establish six
        # requirements ...", then the Court's holdings on the case
        r23 = ("Rule 23(b)(3) permits certification if the questions of law or fact common to "
               "class members predominate over any questions affecting only individual members, and if a class action "
               "is superior to other available methods for fairly and efficiently adjudicating the controversy. Fed. R. "
               "Civ. P. 23(b)(3). The predominance inquiry tests whether proposed classes are sufficiently cohesive to "
               "warrant adjudication by representation. Amchem Prods., Inc. v. Windsor, 521 U.S. 591, 623 (1997).")
        six = ("Thus, when read together, Rules 23(a) and 23(b)(3) establish six requirements for claims to be "
               "certified as a class action: (1) numerosity, (2) commonality, (3) typicality, (4) adequacy, (5) "
               "predominance, and (6) superiority. Turner v. Murphy Oil USA, Inc., 234 F.R.D. 597, 603 (E.D. La. "
               "2006). The Court has held that Plaintiffs have established the first four requirements. Smith's "
               "proposed class meets each of them.")
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", r23), ("p", six), ("h", "III. DISCUSSION"),
                        ("p", "Smith's class members all bought the same policy."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["classcert"])
        self.assertIn("six requirements", text_of(blocks[0]))
        self.assertNotIn("first four", text_of(blocks[0]))
        # not after a paragraph that itself turns to the case: a block trims its last paragraph alone
        turned = r23 + " Here, Smith's class members bought different policies, and the Court so found."
        d = section_doc(("h", "II. LEGAL STANDARD"), ("p", turned), ("p", six), ("h", "III. DISCUSSION"),
                        ("p", "Smith's class members all bought the same policy."))
        blocks = st.standard_blocks(d)
        self.assertNotIn("six requirements", text_of(blocks[0]))
        self.assertNotIn("different policies", text_of(blocks[0]))

    def test_an_indented_quotation_after_a_colon_is_set_in_quotation_marks(self):
        # Kittrell (2:24-cv-02947 doc 50): Rule 702(a)-(d) indented, without quotation marks, after the court's colon
        lead = ["Rule 702 provides that an expert witness “qualified . . . by knowledge, skill,",
                "experience, training, or education may testify in the form of an opinion” when all of",
                "the following requirements are met:"]
        rule = ["(a) the expert’s scientific, technical, or other specialized",
                "knowledge will help the trier of fact to understand the",
                "evidence or to determine a fact in issue;",
                "(b) the testimony is based on sufficient facts or data;",
                "(c) the testimony is the product of reliable principles",
                "and methods; and",
                "(d) the expert’s opinion reflects a reliable application of",
                "the principles and methods to the facts of the case.1"]
        after = wrap("The district court acts as a gatekeeper and must ensure that expert testimony is both reliable "
                     "and relevant. Daubert v. Merrell Dow Pharms., Inc., 509 U.S. 579, 589 (1993).")
        background = ("Smith worked as a deckhand on a vessel that Acme Marine owned and operated in the Gulf of Mexico. He "
                      "alleges that he slipped on a wet deck in 2024 and injured his back, and he retained an engineer who "
                      "inspected photographs of the deck and opined that its coating was worn. Acme moves to exclude the "
                      "engineer's opinions, arguing that he never inspected the vessel or tested the coating himself.")

        def first_unit(lines):
            body = list(CAPTION) + [" Before the Court is the motion of defendant Acme Marine, LLC, which Smith opposes.",
                                    "", "I. BACKGROUND"] + wrap(background) + ["", "II. LEGAL STANDARD"] + lines + after + \
                ["", "III. DISCUSSION", "Smith's expert did not inspect the vessel.", "",
                 "IT IS ORDERED that the motion is GRANTED.", ""] + SIGNATURE
            return st.standard_blocks(st.read_doc(ruling((body, ["1  Fed. R. Evid. 702."]))))[0].paras[0][0]

        u = first_unit(lead + rule)
        self.assertTrue(u.block)
        self.assertIn("requirements are met: “(a) the expert’s scientific", u.text)
        self.assertTrue(u.text.endswith("to the facts of the case.” Fed. R. Evid. 702."))
        # the same words at the full width of the page are the court's own list
        u = first_unit(lead + wrap(" ".join(rule)))
        self.assertFalse(u.block)
        self.assertNotIn("“(a)", u.text)
        # indented sub-items of a list the paragraph already runs ("(B) ... may:") open no quotation
        r19 = wrap("A party is “required” under Rule 19(a) if: (A) in that person’s absence, the court cannot accord "
                   "complete relief among existing parties; or (B) that person claims an interest relating to the "
                   "subject of the action and is so situated that disposing of the action in the person’s absence may:", 88)
        sub = ["(i) as a practical matter impair or impede the person’s",
               "ability to protect the interest; or",
               "(ii) leave an existing party subject to a substantial risk",
               "of incurring double, multiple, or otherwise inconsistent",
               "obligations because of the interest.1"]
        u = first_unit(r19 + sub)
        self.assertFalse(u.block)
        self.assertNotIn("“(i)", u.text)

    def test_a_ruling_without_a_standard_has_no_block(self):
        d = section_doc(("p", "The Court, having considered the record, the applicable law, and the Report and "
                              "Recommendation of the Magistrate Judge, to which no objection was filed, adopts it."))
        self.assertEqual(st.standard_blocks(d), [])


# ------------------------------------------------------------------------------------------- after the review

# corpus word counts for the repairs below (a fixed copy, so the tests do not depend on data/scorecard_vocab.json)
REPAIR_WORDS = {
    "a": 303339, "are": 43315, "at": 180652, "bears": 2206, "civil": 24929, "court": 145181, "finds": 7221,
    "in": 224717, "is": 161167, "liable": 4166, "mart": 593, "martin": 1421, "moving": 5829, "of": 467654, "p": 25921,
    "party": 31720, "procedu": 46, "procedure": 7759, "re": 6517, "rehabili": 26, "rehabilitate": 47, "reliable": 1522,
    "removing": 1244, "rule": 32785, "store": 923, "tate": 344, "th": 69924, "that": 257186, "the": 852758,
    "there": 17057, "they": 16116, "this": 77293, "to": 406477, "wal": 518, "witness": 2983, "federal": 28141,
    "state": 44682, "astate": 27,
}


class FixedWords:
    def __init__(self, counts):
        self.counts = counts

    def get(self, w):
        return self.counts.get(w.lower(), 0)


class RepairTest(unittest.TestCase):
    def test_words_split_by_a_space_are_rejoined(self):
        w = FixedWords(REPAIR_WORDS)
        for raw, fixed in [("Federal Rule of Civil Procedu re 56", "Federal Rule of Civil Procedure 56"),
                           ("Th is Court finds th at the", "This Court finds that the"),
                           ("the re moving party bears", "the removing party bears"),
                           ("to rehabili tate the witness", "to rehabilitate the witness")]:
            self.assertEqual(st.repair_words(raw, w), fixed)
        for kept in ("they a re liable", "at p. 68 of the", "Wal-Mart in the store"):
            self.assertEqual(st.repair_words(kept, w), kept)

    def test_citation_spacing(self):
        for raw, fixed in [("F ED. R. C IV. P. 8(a)(2).", "FED. R. CIV. P. 8(a)(2)."),
                           ("L A. CODE CIV. PROC. art. 1672.", "LA. CODE CIV. PROC. art. 1672."),
                           ("2016 WL 9412 669, at *3.", "2016 WL 9412669, at *3."),
                           ("Twombly, 55 0 U.S. 544, 570.", "Twombly, 550 U.S. 544, 570."),
                           ("showing of partiality. ’” Id.", "showing of partiality.’” Id."),
                           ("; s ee also Celotex", "; see also Celotex"),
                           ("Iqbal, 556 U.S.at 678.", "Iqbal, 556 U.S. at 678.")]:
            self.assertEqual(st.clean_text(raw), fixed)

    def test_spaces_before_a_colon_a_slash_and_a_bracketed_mark(self):
        for raw, fixed in [("the court must consider : \u201c(1) whether", "the court must consider: \u201c(1) whether"),
                           ("La. R.S. 9 :2800", "La. R.S. 9:2800"),
                           ("the Daubert /Rule 702 analysis and /or", "the Daubert/Rule 702 analysis and/or"),
                           ("color of such office [.]\u201d 28 U.S.C.", "color of such office[.]\u201d 28 U.S.C.")]:
            self.assertEqual(st.clean_text(raw), fixed)

    def test_a_bracketed_letter_split_from_its_word(self):
        w = FixedWords(REPAIR_WORDS)
        self.assertEqual(st.repair_words("that \u201c[t] he plain language", w), "that \u201c[t]he plain language")
        self.assertEqual(st.repair_words("\u201c[T] he party invoking", w), "\u201c[T]he party invoking")
        for kept in ("\u201c[a] party may", "it require[s] the party", "[A] state court"):
            self.assertEqual(st.repair_words(kept, w), kept)

    def test_an_abbreviation_with_periods_inside_ends_no_line(self):
        self.assertFalse(st._line_ends_sentence("Holmes v. Reddoch, 2022 WL 16712872 at *2 (E.D.La."))
        self.assertFalse(st._line_ends_sentence("FEDERAL PRACTICE AND PROCEDURE \u00a7 3707, at 590 (5th ed."))
        self.assertTrue(st._line_ends_sentence("The motion is denied."))

    def test_a_date_parenthetical_carried_into_the_next_paragraph(self):
        self.assertTrue(st._continues("Rule 54(b). Holmes v. Reddoch, 2022 WL 16712872 at *2 (E.D.La.",
                                      "Nov. 4, 2022). While Rules 59 and 60 apply to final judgments only, ..."))
        self.assertTrue(st._continues("\u00a7 3707, at 590 (5th ed.", "2023); see also Durbois, 37 F.4th at 1057."))
        self.assertFalse(st._continues("The motion is denied.", "2023 was the year the rule changed."))

    def test_a_paragraph_that_opens_on_the_interests_just_stated_carries_on(self):
        # 2:25-cv-00725 doc 33: a short last line, then "In light of these interests, ..."; 2:25-cv-01097 doc 31 has
        # the same words in one paragraph
        lines = ["Qualified immunity balances two important interests—the need to hold public officials accountable",
                 "when they exercise power irresponsibly and the need to shield officials from harassment, distraction,",
                 "and liability when they perform their duties reasonably. Id.",
                 "In light of these interests, the Supreme Court established in Saucier v. Katz a two-prong sequence",
                 "for resolving government officials' qualified immunity claims. Id. at 232.",
                 "",
                 "When the defense of qualified immunity is raised in a motion to dismiss, the court looks to the",
                 "defendant's conduct as alleged in the complaint. Behrens v. Pelletier, 516 U.S. 299, 309 (1996)."]
        d = st.read_doc(ruling(list(CAPTION) + lines + ["", "IT IS ORDERED that the motion is GRANTED.", ""] + SIGNATURE))
        ps = [p.text for p in d.paras if p.kind == "p"]
        self.assertTrue(any("reasonably. Id. In light of these interests" in t for t in ps))
        self.assertFalse(any("Id. at 232. When the defense" in t for t in ps))

    def test_a_sentence_opened_in_lower_case_after_a_pin_cite(self):
        got = st.sentences("the transfer is \u201c[f]or the convenience of parties.\u201d Id. at 315. when the transferee "
                           "venue is not clearly more convenient, the plaintiff\u2019s choice should be respected.")
        self.assertEqual(got[-1], "when the transferee venue is not clearly more convenient, the plaintiff\u2019s choice "
                                  "should be respected.")
        self.assertEqual(len(st.sentences("See Smith, 545 F.3d at 315. the next words are a citation\u2019s.")), 2)
        self.assertEqual(len(st.sentences("The court looked at 5. and then it stopped.")), 1)

    def test_a_bare_id_before_a_heading_keeps_its_period(self):
        self.assertEqual(st.clean_text("The court may treat it as a motion for summary judgment. Id"),
                         "The court may treat it as a motion for summary judgment. Id.")
        self.assertEqual(st._heading_of("IV. ANALYSIS", "into a motion for summary judgment. Id", False,
                                        "The Court turns to the motion.", 90), ("IV.", "ANALYSIS", "lab"))

    def test_a_spaced_wordperfect_close_mark(self):
        self.assertEqual(st._wordperfect("to Astate a claim to relief that is plausible on its face. @ Id.",
                                         FixedWords(REPAIR_WORDS)),
                         "to “state a claim to relief that is plausible on its face.” Id.")


class CiteKindTest(unittest.TestCase):
    def test_citation_sentences(self):
        for c in ["Id. at 249 n.4.",
                  "Anderson v. Liberty Lobby, Inc., 477 U.S. 242, 248, 106 S. Ct. 2505, 91 L. Ed. 2d 202 (1986).",
                  "Smith v. Jones, Civ. A. No. 21-1234, 2022 WL 123456, at *2 (E.D. La. Jan. 5, 2022).",
                  "10A Charles Alan Wright & Arthur R. Miller, Federal Practice and Procedure § 2727 (4th ed. 2016).",
                  "Compare Smith v. Jones, 1 F.4th 1, 2 (5th Cir. 2021), with Doe v. Roe, 2 F.4th 3, 4 (5th Cir. 2022).",
                  "Marbury v. Madison, 5 U.S. (1 Cranch) 137, 177 (1803).",
                  "Doe v. Roe, 123 F. App’x 456, 458 (5th Cir. 2005).",
                  "La. C.C. 2045.",
                  "Cooper T. Smith Stevedoring Co. v. Liberty Mut. Ins. Co., 1 F.4th 1 (5th Cir. 2021)."]:
            self.assertEqual(len(st.sentences(c)), 1, c)
            self.assertEqual(st.cite_kind(c), "auth", c)
        self.assertEqual(st.cite_kind("Wright and Miller explain that the rule is flexible."), "")

    def test_history_as_amended_on_rehearing_stays_with_the_cite(self):
        c = ("Frank v. Bear Stearns & Co., 128 F.3d 919, 924 (5th Cir. 1997), as amended on denial of reh’g (Dec. 19, "
             "1997).")
        self.assertEqual(len(st.sentences(c)), 1)
        self.assertEqual(st.cite_kind(c), "auth")
        self.assertEqual(st.cite_kind("The court, as amended in 2009, held the rule applies."), "")

    def test_abbreviations_in_names_and_codes_end_no_sentence(self):
        s = st.sentences("See Courville v. Allied Pros. Ins. Co., 123 So. 3d 456, 460 (La. App. 3 Cir. 2013). The "
                         "rule applies.")
        self.assertEqual(len(s), 2)
        s = st.sentences("Interpretation of a contract is the determination of the common intent of the parties. "
                         "La. C.C. 2045. Courts read the words.")
        self.assertEqual([st.cite_kind(x) for x in s], ["", "auth", ""])

    def test_an_unclosed_quotation_ends_at_the_next_one(self):
        s = st.sentences("Breaux said “Therefore, even when work settings differ, it does not matter. “Not material to "
                         "the merits questions in this case.” Spillers v. La. PHS, LLC, 2022 WL 1675950 (W.D. La. May "
                         "10, 2022). Similarly situated plaintiffs need not be identical.")
        self.assertEqual(len(s), 4)
        self.assertTrue(s[0].endswith("it does not matter."))


class NoteCiteTest(unittest.TestCase):
    def test_footnotes_on_each_phrase_join_into_one_citation_sentence(self):
        self.assertEqual(st._join_note_cites(["Iqbal, 556 U.S. at 678.", "Twombly, 550 U.S. at 557.", "Id."]),
                         "Iqbal, 556 U.S. at 678; Twombly, 550 U.S. at 557.")
        self.assertEqual(st._join_note_cites(["Iqbal, 556 U.S. at 678.", "Twombly, 550 U.S. at 557.", "Id. at 557."]),
                         "Iqbal, 556 U.S. at 678; Twombly, 550 U.S. at 557.")
        self.assertEqual(st._join_note_cites(["Iqbal, 556 U.S. at 678.", "Twombly, 550 U.S. at 557", "Id. at 570."]),
                         "Iqbal, 556 U.S. at 678; Twombly, 550 U.S. at 557; id. at 570.")

    def test_an_unsignaled_note_comes_before_a_signaled_one(self):
        # rule 1.3: a citation without a signal comes first; Id. keeps its place after the cite it refers to
        self.assertEqual(st._join_note_cites(["See Gen. Elec. Co. v. Joiner, 522 U.S. 136, 146 (1997); Seatrax, Inc. v. "
                                              "Sonbeck Int’l, Inc., 200 F.3d 358, 371 (5th Cir. 2000).",
                                              "Moore v. Ashland Chem. Inc., 151 F.3d 269, 276 (5th Cir. 1998) (en banc)."]),
                         "Moore v. Ashland Chem. Inc., 151 F.3d 269, 276 (5th Cir. 1998) (en banc); see Gen. Elec. Co. v. "
                         "Joiner, 522 U.S. 136, 146 (1997); Seatrax, Inc. v. Sonbeck Int’l, Inc., 200 F.3d 358, 371 (5th "
                         "Cir. 2000).")
        self.assertEqual(st._join_note_cites(["See Iqbal, 556 U.S. at 678.", "Id. at 679."]),
                         "See Iqbal, 556 U.S. at 678; id. at 679.")

    def test_a_note_that_completes_a_case_name(self):
        self.assertTrue(st._bare_note("509 U.S. 579 (1993)."))
        self.assertFalse(st._bare_note("Daubert, 509 U.S. at 589."))
        t = "the Court applies Daubert v. Merrell Dow Pharms., Inc. and Kumho Tire Co. v. Carmichael. The rule"
        self.assertEqual(st._name_insert(t, t.index(" and Kumho"), "509 U.S. 579 (1993)."),
                         (54, ", 509 U.S. 579 (1993),"))

    def test_in_a_block_each_sentence_takes_its_notes(self):
        body = CAPTION + [
            " Before the Court is the motion of defendant Acme Marine, LLC to dismiss, which Smith opposes.", "",
            "II. LEGAL STANDARD",
            "A complaint must contain “enough facts to state a claim to relief that is plausible on its face.” 1  The Court",
            "need not accept “threadbare recitals of the elements of a cause of action, supported by mere conclusory",
            "statements”2 or “naked assertion[s]”3 devoid of “further factual enhancement.”4 The Court accepts all",
            "well-pleaded facts as true and views them in the light most favorable to the plaintiff.5", "",
            "III. DISCUSSION", "Smith’s complaint does not allege that Acme owned the vessel.", ""]
        notes = ["1  Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007).", "2  Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).",
                 "3  Twombly, 550 U.S. at 557.", "4  Id.", "5  Lormand v. US Unwired, Inc., 565 F.3d 228, 239 (5th Cir. 2009)."]
        d = st.read_doc(ruling((body + ["IT IS ORDERED that the motion is GRANTED.", ""] + SIGNATURE, notes)))
        units = [u.text for b in st.standard_blocks(d) for para in b.paras for u in para]
        self.assertEqual(len(units), 3)
        self.assertTrue(units[0].endswith("on its face.” Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007)."))
        self.assertTrue(units[1].endswith("“further factual enhancement.” Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); "
                                          "Twombly, 550 U.S. at 557."))
        self.assertTrue(units[2].endswith("Lormand v. US Unwired, Inc., 565 F.3d 228, 239 (5th Cir. 2009)."))

    def test_a_marker_after_a_quotation_left_open_ends_the_sentence(self):
        body = CAPTION + [
            " Before the Court is the motion of plaintiff John Smith for leave to amend, which Acme opposes.", "",
            "II. LEGAL STANDARD",
            "Federal Rule of Civil Procedure 16(b)(4) provides that a scheduling order “may be modified only for good",
            "cause and with the judge’s consent.1 “The good cause standard requires the party seeking relief to show that",
            "the deadlines cannot reasonably be met despite the diligence of the party needing the extension.”2 Courts",
            "consider four factors in deciding whether good cause exists.3", "",
            "III. DISCUSSION", "Smith’s motion comes two months after the deadline.", ""]
        notes = ["1  Fed. R. Civ. P. 16(b)(4).",
                 "2  S&W Enters., L.L.C. v. SouthTrust Bank of Ala., NA, 315 F.3d 533, 535 (5th Cir. 2003).",
                 "3  Squyres v. Heico Cos., L.L.C., 782 F.3d 224, 237 (5th Cir. 2015)."]
        d = st.read_doc(ruling((body + ["IT IS ORDERED that the motion is GRANTED.", ""] + SIGNATURE, notes)))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["r16b4"])
        units = [u.text for para in blocks[0].paras for u in para]
        self.assertEqual(len(units), 3)
        self.assertTrue(units[0].endswith("judge’s consent. Fed. R. Civ. P. 16(b)(4)."))
        self.assertTrue(units[1].startswith("“The good cause standard"))


class LayoutTest(unittest.TestCase):
    def test_pages_whose_stamp_heads_them(self):
        stamp = "Case 2:25-cv-01260-SSV-KWR     Document 20     Filed 07/31/26     Page {n} of {t}"
        raw = "\n".join([stamp.format(n=1, t=2)] + CAPTION + [
            "Before the Court is the motion of defendant Acme Marine, LLC to dismiss. The motion is opposed and the",
            "Court has considered the briefs.", "", stamp.format(n=2, t=2), "2", "", "II. LEGAL STANDARD",
            "To survive a Rule 12(b)(6) motion to dismiss, the plaintiff must plead enough facts to state a claim to",
            "relief that is plausible on its face. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007).", ""])
        self.assertTrue(st._stamps_head_pages(raw))
        d = st.read_doc(raw)
        self.assertEqual(d.pages, 2)
        self.assertEqual([(p.page, p.kind) for p in d.paras], [(1, "p"), (2, "h"), (2, "p")])
        self.assertFalse(st._stamps_head_pages(SAMPLE))

    def test_headings_that_name_a_rule_or_statute_alone(self):
        self.assertEqual(st._heading_of("1. 12(b)(1)", "The motion is ripe.", False,
                                        "Rule 12(b)(1) permits a party to move.", 90), ("1.", "12(b)(1)", "lab"))
        self.assertEqual(st._heading_of("II. 28 U.S.C. § 1292", "The motion is ripe.", False,
                                        "Section 1292(b) permits an appeal.", 90), ("II.", "28 U.S.C. § 1292", "lab"))
        self.assertEqual(st._heading_of("B. The Magistrate Judge’s Report and Recommendation", "The motion is ripe.",
                                        False, "The Court reviews it.", 90),
                         ("B.", "The Magistrate Judge’s Report and Recommendation", "lab"))

    def test_a_judges_title_in_a_sentence_is_no_signature(self):
        self.assertTrue(st._title_in_sentence("When designated by a district court to do so, a United States "
                                              "Magistrate Judge may consider"))
        self.assertFalse(st._title_in_sentence("UNITED STATES DISTRICT JUDGE"))
        d = section_doc(("h", "II. LEGAL STANDARD"),
                        ("p", "When designated by a district court to do so, a United States Magistrate Judge may "
                              "consider dispositive pretrial motions and submit proposed findings and recommendations. "
                              "28 U.S.C. § 636(b)(1)(B). The district judge reviews de novo those parts of the report "
                              "to which a party objects. Id. § 636(b)(1)(C)."),
                        ("h", "III. DISCUSSION"), ("p", "Smith objects to the report."))
        text = " ".join(p.text for p in d.paras)
        self.assertIn("a United States Magistrate Judge may consider dispositive pretrial motions", text)


class SpecificTest(unittest.TestCase):
    def test_sentences_on_the_case(self):
        yes = [
            "Accordingly, a Rule 59(e) analysis is applicable.",
            "Step two is satisfied because the Arbitration Provision contains a valid delegation clause.",
            "All three requirements are met here.",
            "The parties expressly incorporated the AAA Rules into their agreement.",
            "In March 2022, another section of this court stayed a related matter pending appeal.",
            "However, in October 2023, the Fifth Circuit resolved the issue in the opposite manner.",
            "First, the new evidence is not “newly discovered” as contemplated by Rule 59(e).",
            "Second, and more importantly, even were the Court to consider the evidence now proffered, it would not help.",
            "Even if the Court were to consider the late affidavit, it would not create a genuine dispute.",
            "The parties agree that the policy applies. Doc. 64 at pp. 13-16.",
        ]
        no = [
            "A court considers whether (1) the motion is necessary to correct a manifest error of law or fact, (2) the "
            "movant presents newly discovered or previously unavailable evidence, (3) the motion is necessary to "
            "prevent manifest injustice, or (4) the motion is justified by an intervening change in the controlling law.",
            "Exercising personal jurisdiction over the defendant does not offend traditional notions of fair play and "
            "substantial justice.",
            "The second prong is met where the movant shows a likelihood of success on the merits.",
            "In 2010, Rule 26(a)(2)(C) was added to require a summary of a non-retained expert's opinions.",
            "In December 2015, Rule 26(b)(1) was amended to restore proportionality.",
            "First, a Rule 59(e) motion is not the proper vehicle for rehashing evidence.",
        ]
        for s in yes:
            self.assertTrue(st.is_specific(s, set()), s)
        for s in no:
            self.assertFalse(st.is_specific(s, set()), s)

    def test_accordingly_the_court_states_a_rule_or_rules_on_the_motion(self):
        rule = [
            "Accordingly, the Court \u201cmust presume that a suit lies outside [its] limited jurisdiction,\u201d Howery v. "
            "Allstate Ins. Co., 243 F.3d 912, 916 (5th Cir. 2001).",
            "Accordingly, the Court may consider matters outside the pleadings, such as testimony and affidavits.",
            "Accordingly, the Court can dismiss a claim under Rule 12(c) when the plaintiff can prove no set of facts.",
            "Accordingly, the court reviews the bankruptcy court\u2019s conclusions of law de novo and findings of fact "
            "for clear error.",
        ]
        ruling_ = [
            "Accordingly, the Court finds that it has personal jurisdiction over the defendant.",
            "Accordingly, the Court will consider all of the evidence in the record in deciding the motion.",
            "Accordingly, the Court considers the motion under Federal Rule of Civil Procedure 59(e).",
            "Accordingly, the Court will only address the lodestar calculation.",
            "Accordingly, the Court reviews the Order for clear error.",
            "Accordingly, IT IS ORDERED that the motion is GRANTED.",
        ]
        for s in rule:
            self.assertFalse(st.is_specific(s, set()), s)
        for s in ruling_:
            self.assertTrue(st.is_specific(s, set()), s)

    def test_a_statutes_name_after_a_title_word_is_no_party(self):
        d = st.read_doc(ruling(CAPTION + [
            " Before the Court is the motion of plaintiff John Smith to remand. The Federal Officer Removal Statute",
            "authorizes removal of a suit by an officer of the United States. 28 U.S.C. \u00a7 1442(a)(1). Officer Jones",
            "arrested Smith.", ""] + SIGNATURE))
        terms = st.case_terms(d, "Smith v. Acme Marine, LLC")
        self.assertNotIn("Removal", terms)
        self.assertNotIn("Statute", terms)
        self.assertIn("Jones", terms)
        self.assertFalse(st.is_specific("The Federal Officer Removal Statute authorizes removal of a suit by an officer "
                                        "of the United States. 28 U.S.C. \u00a7 1442(a)(1).", terms))


def opening_doc(opening, *later):
    body = list(CAPTION) + [" " + opening, ""]
    for text in later:
        body += wrap(text) + [""]
    return st.read_doc(ruling(body + ["IT IS ORDERED that the motion is DENIED.", ""] + SIGNATURE))


class ActorTermsTest(unittest.TestCase):
    def test_a_party_named_only_by_the_name_it_goes_by(self):
        d = opening_doc("Before the Court is the motion to remand filed by plaintiff Jane Roe, which the defendant "
                        "opposes. Walmart removed the case from state court on the basis of diversity jurisdiction.",
                        "Walmart argues that the amount in controversy exceeds $75,000.",
                        "Walmart has not carried its burden, and the case must return to state court.")
        self.assertIn("Walmart", st.case_terms(d, "Roe v. ABC Insurance Co. et al"))
        self.assertTrue(st.is_specific("Walmart fails to carry its heavy burden.", st.case_terms(d, "")))
        # the reader's own blocks leave such names out: a judge may weave a party's name into a standard
        self.assertNotIn("Walmart", st._case_terms(d, "Roe v. ABC Insurance Co. et al"))

    def test_names_that_are_no_party(self):
        d = opening_doc("Before the Court is the Motion for Summary Judgment filed by defendant Acme Marine, LLC. "
                        "Plaintiff filed a charge with the EEOC, and the EEOC requested information from Acme. Kroger "
                        "removed a similar case. See Allen v. Kroger Co., 1 F.4th 1, 2 (5th Cir. 2021).",
                        "Summary judgment is appropriate when there is no genuine dispute of material fact. A court "
                        "grants summary judgment only when the record allows no other result, and summary judgment is "
                        "not a substitute for trial.",
                        "The EEOC must serve notice of the charge, and the EEOC may sue. Allen, 1 F.4th at 3. Kroger, "
                        "1 F.4th at 4.")
        terms = st.case_terms(d, "Smith v. Acme Marine, LLC")
        for t in ("Summary Judgment", "Summary", "EEOC", "Kroger"):
            self.assertNotIn(t, terms)

    def test_the_cases_own_instrument(self):
        d = opening_doc("Before the Court is the motion of defendant Acme Marine, LLC to compel arbitration under "
                        "the employment agreement’s arbitration clause (the “Arbitration Provision”), which plaintiff "
                        "John Smith opposes.")
        self.assertIn("Arbitration Provision", st.case_terms(d, ""))
        self.assertIn("Arbitration Provision", st._case_terms(d, ""))


STAY = ("In deciding whether to stay a matter pending appeal, a court considers four factors: (1) whether the stay "
        "applicant has made a strong showing that it is likely to succeed on the merits; (2) whether the applicant will be "
        "irreparably injured absent a stay; (3) whether issuance of the stay will substantially injure the other parties; "
        "and (4) where the public interest lies. Nken v. Holder, 556 U.S. 418, 434 (2009). The first two factors are the "
        "most critical. Id. The party who seeks a stay bears the burden of establishing these prerequisites. Ruiz v. "
        "Estelle, 666 F.2d 854, 856 (5th Cir. 1982).")
SCREEN = ("Under 28 U.S.C. § 1915(e)(2)(B), the Court must dismiss a complaint filed in forma pauperis at any time if it "
          "determines that the action is frivolous or malicious or fails to state a claim on which relief may be "
          "granted. A complaint is frivolous if it lacks an arguable basis in law or fact. Neitzke v. Williams, 490 U.S. "
          "319, 325 (1989).")
END = [("h", "III. DISCUSSION"), ("p", "Smith's complaint pleads no facts about the vessel's owner.")]


class MisfiledTest(unittest.TestCase):
    def topics(self, *parts):
        return [b.topic for b in st.standard_blocks(section_doc(*parts))]

    def test_a_screening_standard_is_not_rule_12(self):
        more = (" A complaint lacks an arguable basis in law if it rests on an indisputably meritless legal theory. Id. "
                "at 327. The Court applies the Rule 12(b)(6) standard in deciding whether a complaint states a claim. "
                "Hale v. King, 642 F.3d 492, 497 (5th Cir. 2011).")
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("p", SCREEN + more), *END), ["other"])
        blocks = st.standard_blocks(section_doc(("h", "II. LEGAL STANDARD"), ("p", SCREEN), ("p", R12B6), *END))
        self.assertEqual([b.topic for b in blocks], ["r12b6"])
        self.assertNotIn("in forma pauperis", text_of(blocks[0]))

    def test_rule_54b_certification_is_no_reconsideration(self):
        cert = ("Under Rule 54(b), when an action presents more than one claim for relief, the court may direct entry of "
                "a final judgment as to one or more, but fewer than all, claims or parties only if the court expressly "
                "determines that there is no just reason for delay. Fed. R. Civ. P. 54(b). Certification under Rule "
                "54(b) is reserved for the infrequent harsh case. PYCA Indus., Inc. v. Harrison Cnty. Waste Water Mgmt. "
                "Dist., 81 F.3d 1412, 1421 (5th Cir. 1996).")
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("p", cert), *END), ["interlocutory"])

    def test_expert_disclosures_and_habeas_rule_11_are_other_law(self):
        disclose = ("Rule 26(a)(2) requires a party to disclose the identity of any witness it may use at trial to present "
                    "expert testimony. Fed. R. Civ. P. 26(a)(2)(A). A retained expert must provide a written report. Fed. "
                    "R. Civ. P. 26(a)(2)(B). A party that fails to disclose a witness as Rule 26(a) requires may not use "
                    "that witness unless the failure was substantially justified or is harmless. Fed. R. Civ. P. 37(c)(1).")
        habeas = ("Rule 11(a) of the Rules Governing Section 2254 Cases requires the district court to issue or deny a "
                  "certificate of appealability when it enters a final order adverse to the applicant. A certificate may "
                  "issue only if the applicant has made a substantial showing of the denial of a constitutional right. 28 "
                  "U.S.C. § 2253(c)(2).")
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("p", disclose), *END), ["other"])
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("p", habeas), *END), ["other"])

    def test_the_jurisdiction_a_removal_rests_on_is_the_removal_standard(self):
        juris = ("Federal courts have original jurisdiction over civil actions between citizens of different states when "
                 "the amount in controversy exceeds $75,000, exclusive of interest and costs. 28 U.S.C. § 1332(a). "
                 "Complete diversity requires that no plaintiff be a citizen of the same state as any defendant. Harvey "
                 "v. Grey Wolf Drilling Co., 542 F.3d 1077, 1079 (5th Cir. 2008).")
        remand = ("A defendant may remove a civil action from state court if the federal court would have had original "
                  "jurisdiction. 28 U.S.C. § 1441(a). The removing party bears the burden of showing that federal "
                  "jurisdiction exists and that removal was proper, and any doubt is resolved in favor of remand. "
                  "Manguno v. Prudential Prop. & Cas. Ins. Co., 276 F.3d 720, 723 (5th Cir. 2002).")
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("h", "B. Subject Matter Jurisdiction"), ("p", juris),
                                     *END), ["r12b1"])
        self.assertEqual(self.topics(("h", "II. LEGAL STANDARD"), ("h", "A. Removal"), ("p", remand),
                                     ("h", "B. Subject Matter Jurisdiction"), ("p", juris), *END), ["remand", "remand"])

    def test_the_history_of_the_litigation_ends_the_standard(self):
        hist = ("In March 2022, Judge Vance stayed a related matter pending appeal to the Fifth Circuit. Parish v. Riverwood "
                "Prod. Co., No. 18-5217, 2022 WL 843118, at *3 (E.D. La. Mar. 22, 2022). Judge Vance reasoned that the "
                "stay applicant had made a strong showing that it was likely to succeed on the merits because the "
                "appeal raised a serious legal question. Id. Absent a stay, the applicant would be irreparably injured, "
                "and a stay pending appeal would not substantially injure the other parties. Id. The public interest "
                "also favored a stay. Id.")
        hist2 = ("However, in October 2023, the Fifth Circuit applied the same four factors to deny a stay in a related "
                 "case. Parish v. Chevron USA, Inc., 84 F.4th 362, 373 (5th Cir. 2023). It held that mere litigation "
                 "expense is not irreparable harm. Id. at 375.")
        blocks = st.standard_blocks(section_doc(("h", "I. BACKGROUND"), ("p", "Smith sued Acme, and Acme removed the case."),
                                                ("h", "II. REQUEST FOR A STAY PENDING APPEAL"), ("p", STAY), ("p", hist),
                                                ("p", hist2), *END))
        self.assertEqual([b.topic for b in blocks], ["stayappeal"])    # Nken's four factors: a stay pending appeal
        self.assertEqual(len(blocks[0].paras), 1)
        self.assertNotIn("March 2022", text_of(blocks[0]))

    def test_the_analysis_under_a_law_and_analysis_heading_is_no_standard(self):
        first = ("First, the new evidence is not “newly discovered” as contemplated by Rule 59(e). Rather, the evidence "
                 "is “merely newly produced.” Johnson Waste Materials v. Marshall, 611 F.2d 593, 598 (5th Cir. 1980). In "
                 "fact, movants concede as much. They state in their motion that they knew the evidence existed. Indeed, "
                 "their motion indicates that they sought the evidence only after reviewing the Court's order. While the "
                 "Court acknowledges the barriers that movants face as pro se litigants, movants cannot avoid the fact "
                 "that the evidence could have been discovered with due diligence. Trevino v. City of Fort Worth, 944 "
                 "F.3d 567, 570 (5th Cir. 2019).")
        second = ("Second, and more importantly, even were the Court to consider the evidence now proffered by movants, "
                  "it hurts rather than helps them. A Rule 59(e) motion calls into question the correctness of a "
                  "judgment. Templet v. HydroChem Inc., 367 F.3d 473, 478 (5th Cir. 2004).")
        self.assertEqual(self.topics(("h", "I. BACKGROUND"), ("p", "The Court entered a consent judgment, and movants ask "
                                                                   "the Court to alter it."),
                                     ("h", "II. LAW AND ANALYSIS"), ("p", first), ("p", second)), [])


# ------------------------------------------------------------------------------------------- after the second review

STAY_APPEAL = ("A stay pending appeal is an extraordinary remedy. In deciding whether to stay a judgment pending appeal, a "
               "court considers four factors: (1) whether the stay applicant has made a strong showing that it is likely "
               "to succeed on the merits; (2) whether the applicant will be irreparably injured absent a stay; (3) whether "
               "issuance of the stay will substantially injure the other parties; and (4) where the public interest lies. "
               "Nken v. Holder, 556 U.S. 418, 434 (2009). The party who seeks a stay bears the burden of establishing these "
               "prerequisites. Ruiz v. Estelle, 666 F.2d 854, 856 (5th Cir. 1982).")
LANDIS = ("A district court has the inherent power to stay proceedings in order to control its docket. Landis v. N. Am. Co., "
          "299 U.S. 248, 254 (1936). How this can best be done calls for the exercise of judgment, which must weigh competing "
          "interests and maintain an even balance. Id. at 254-55. The party seeking a stay must make out a clear case of "
          "hardship or inequity in being required to go forward. Id. at 255.")
STAY_DISCOVERY = ("A trial court has broad discretion and inherent power to stay discovery until preliminary questions that "
                  "may dispose of the case are determined. Petrus v. Bowen, 833 F.2d 581, 583 (5th Cir. 1987). Good cause "
                  "may exist to stay discovery while a motion to dismiss is pending when the motion may dispose of the "
                  "entire case. Fed. R. Civ. P. 26(c)(1).")
FLSA = ("The Fair Labor Standards Act allows employees to bring a collective action on behalf of other employees who are "
        "similarly situated. 29 U.S.C. § 216(b). Unlike a Rule 23 class action, a collective action binds only the employees "
        "who opt in by filing a written consent. Id. Under Swales v. KLLM Transport Services, L.L.C., 985 F.3d 430, 441 (5th "
        "Cir. 2021), the court decides at the outset whether the employees are similarly situated before notice issues.")
SETTLEMENT = ("Rule 23(e) requires the court's approval of a settlement of a certified class action, and the court may "
              "approve it only after finding that it is fair, reasonable, and adequate. Fed. R. Civ. P. 23(e)(2). The court "
              "weighs the six factors set out in Reed v. General Motors Corp., 703 F.2d 170, 172 (5th Cir. 1983), beginning "
              "with whether there was fraud or collusion behind the settlement. Id.")
R37B = ("Rule 37(b) authorizes sanctions when a party fails to obey an order to provide or permit discovery. Fed. R. Civ. P. "
        "37(b)(2)(A). The sanctions available include striking pleadings, rendering a default judgment, and dismissing the "
        "action in whole or in part. Id. Dismissal is appropriate only when the failure to comply results from willfulness or "
        "bad faith and a lesser sanction would not achieve the deterrent purpose of Rule 37. Smith v. Smith, 145 F.3d 335, 344 "
        "(5th Cir. 1998).")
S1927 = ("Section 1927 provides that an attorney who multiplies the proceedings in any case unreasonably and vexatiously may "
         "be required to satisfy the excess costs, expenses, and attorney's fees reasonably incurred because of such conduct. "
         "28 U.S.C. § 1927. The court also has inherent power to sanction bad-faith conduct, but that power must be exercised "
         "with restraint and discretion. Chambers v. NASCO, Inc., 501 U.S. 32, 44 (1991).")
RULE11 = ("Rule 11(b) provides that an attorney who presents a pleading to the court certifies that it is not being presented "
          "for any improper purpose and that its legal contentions are warranted by existing law. Fed. R. Civ. P. 11(b). A "
          "motion for sanctions under Rule 11 must be made separately from any other motion and may not be filed until 21 "
          "days after service under the safe harbor of Rule 11(c)(2). Fed. R. Civ. P. 11(c)(2).")
R41B = ("Rule 41(b) allows a district court to dismiss an action for failure to prosecute or to comply with a court order, on "
        "a defendant's motion or on its own motion. Fed. R. Civ. P. 41(b). Dismissal with prejudice is appropriate only when "
        "there is a clear record of delay or contumacious conduct by the plaintiff and lesser sanctions would not serve the "
        "best interests of justice. Berry v. CIGNA/RSI-CIGNA, 975 F.2d 1188, 1191 (5th Cir. 1992). A dismissal under Rule "
        "41(b) operates as an adjudication on the merits. Fed. R. Civ. P. 41(b).")


class SecondReviewTest(unittest.TestCase):
    """Faults the second review of the drafts found (Dec. 26, 2026)."""

    def topics(self, *paras):
        return [b.topic for b in self.blocks(*paras)]

    def blocks(self, *paras):
        return st.standard_blocks(section_doc(("h", "II. LEGAL STANDARD"), *[("p", p) for p in paras], *END))

    def test_the_kinds_of_stays_class_motions_and_sanctions(self):
        for text, want in ((STAY_APPEAL, "stayappeal"), (LANDIS, "stay"), (STAY_DISCOVERY, "staydisc"), (FLSA, "flsa"),
                           (SETTLEMENT, "settlement"), (R37B, "r37b"), (S1927, "s1927"), (RULE11, "sanctions"),
                           (R41B, "r41b")):
            self.assertEqual(self.topics(text), [want], want)

    def test_a_rule_37b_section_that_joins_rule_41b(self):
        text = ("Under Rule 37(b), if a party fails to obey an order to provide or permit discovery, the court may issue "
                "further just orders, including dismissing the action in whole or in part. Fed. R. Civ. P. 37(b)(2)(A)(v). "
                "Because dismissal is the most severe sanction, the failure to comply with a discovery order must result "
                "from willfulness or bad faith. Smith v. Smith, 145 F.3d 335, 344 (5th Cir. 1998). The court must also find "
                "that a lesser sanction would not achieve the deterrent purpose of Rule 37 and that the violation prejudiced "
                "the opposing party's preparation for trial. Id. The Rules also provide that a defendant may move to dismiss "
                "an action if the plaintiff fails to prosecute or to comply with a court order. Fed. R. Civ. P. 41(b). "
                "Dismissal with prejudice under Rule 41(b) requires a clear record of delay or contumacious conduct by the "
                "plaintiff. Berry v. CIGNA/RSI-CIGNA, 975 F.2d 1188, 1191 (5th Cir. 1992).")
        blocks = self.blocks(text)
        self.assertEqual([b.topic for b in blocks], ["r37b", "r41b"])
        self.assertNotIn("41(b)", text_of(blocks[0]))

    def test_a_paragraph_that_states_two_standards_in_turn(self):
        # Rule 12(b)(1), then Rule 12(b)(6), in one paragraph under one heading: a block for each
        text = ("Federal Rules of Civil Procedure 12(b)(1) and 12(b)(6) allow a party to move to dismiss for lack of subject "
                "matter jurisdiction or for failure to state a claim. A motion under Rule 12(b)(1) challenges the court's "
                "subject matter jurisdiction, and the party asserting jurisdiction bears the burden of proving that it "
                "exists. Ramming v. United States, 281 F.3d 158, 161 (5th Cir. 2001). A court may find a lack of subject "
                "matter jurisdiction on the complaint alone, the complaint supplemented by undisputed facts, or the "
                "complaint supplemented by undisputed facts and the court's resolution of disputed facts. Id. " + R12B6 +
                " A claim is facially plausible when the plaintiff pleads facts that allow the court to draw the reasonable "
                "inference that the defendant is liable for the misconduct alleged. Ashcroft v. Iqbal, 556 U.S. 662, 678 "
                "(2009). But the court does not accept as true conclusory allegations, unwarranted factual inferences, or "
                "legal conclusions. Plotkin v. IP Axess Inc., 407 F.3d 690, 696 (5th Cir. 2005).")
        blocks = self.blocks(text)
        self.assertEqual([b.topic for b in blocks], ["r12b1", "r12b6"])
        self.assertTrue(text_of(blocks[1]).startswith("To survive a Rule 12(b)(6) motion"))
        # removal, then improper joinder: the joinder standard takes the sentences that state it
        text = ("A defendant may remove a civil action from state court if the federal court would have had original "
                "jurisdiction. 28 U.S.C. § 1441(a). The removing party bears the burden of showing that federal "
                "jurisdiction exists and that removal was proper, and any doubt is resolved in favor of remand. Manguno v. "
                "Prudential Prop. & Cas. Ins. Co., 276 F.3d 720, 723 (5th Cir. 2002). A removing party may establish "
                "improper joinder by showing that there is no reasonable basis to predict that the plaintiff might be able to "
                "recover against the in-state defendant. Smallwood v. Ill. Cent. R.R. Co., 385 F.3d 568, 573 (5th Cir. 2004) "
                "(en banc). The court may conduct a Rule 12(b)(6)-type analysis of the complaint to decide whether it states "
                "a claim against the in-state defendant. Id. In the few cases in which a plaintiff has misstated or omitted "
                "discrete facts, the court may pierce the pleadings and conduct a summary inquiry. Id. at 573-74. The burden "
                "of proving improper joinder rests on the removing party, and the court resolves all contested facts and "
                "ambiguities in state law in the plaintiff's favor. Travis v. Irby, 326 F.3d 644, 649 (5th Cir. 2003).")
        blocks = self.blocks(text)
        self.assertEqual([(b.topic, len(b.paras[0])) for b in blocks], [("remand", 2), ("joinder", 4)])

    def test_fraud_on_the_court_is_rule_60(self):
        rule = ("Rule 60(b) allows a court to relieve a party from a final judgment for mistake, newly discovered evidence, "
                "or fraud, among other reasons. Fed. R. Civ. P. 60(b). Rule 60(d)(3) adds that the rule does not limit a "
                "court's power to set aside a judgment for fraud on the court. Fed. R. Civ. P. 60(d)(3).")
        demanding = ("The standard for fraud on the court is demanding. Jackson v. Thaler, 348 F. App'x 29, 34 (5th Cir. "
                     "2009). Only the most egregious misconduct, such as bribery of a judge or the fabrication of evidence "
                     "by a party in which an attorney is implicated, will do. Id.")
        burden = "The movant must establish fraud on the court by clear and convincing evidence. Id."
        blocks = self.blocks(rule, demanding, burden)
        self.assertEqual([(b.topic, len(b.paras)) for b in blocks], [("r60b", 3)])

    def test_a_block_quotation_is_set_in_quotation_marks(self):
        rule = ("Federal Rule of Evidence 702 provides: A witness who is qualified as an expert by knowledge, skill, "
                "experience, training, or education may testify in the form of an opinion or otherwise if the proponent "
                "demonstrates to the court that it is more likely than not that: (a) the expert's scientific, technical, or "
                "other specialized knowledge will help the trier of fact to understand the evidence or to determine a fact "
                "in issue; (b) the testimony is based on sufficient facts or data; (c) the testimony is the product of "
                "reliable principles and methods; and (d) the expert's opinion reflects a reliable application of the "
                "principles and methods to the facts of the case. Fed. R. Evid. 702. The court acts as a gatekeeper to "
                "ensure that expert testimony is both reliable and relevant. Daubert v. Merrell Dow Pharms., Inc., 509 U.S. "
                "579, 589 (1993).")
        blocks = self.blocks(rule)
        self.assertEqual([b.topic for b in blocks], ["daubert"])
        us = blocks[0].paras[0]
        self.assertEqual([u.block for u in us], [True, False])
        self.assertTrue(us[0].text.startswith("Federal Rule of Evidence 702 provides: “A witness who is qualified"))
        self.assertTrue(us[0].text.endswith("to the facts of the case.” Fed. R. Evid. 702."))
        self.assertTrue(us[1].text.startswith("The court acts as a gatekeeper"))
        # a quotation already marked, and the court's own sentence after the rule, are left as they are
        rule = ("Rule 26(c) provides: “The court may, for good cause, issue an order to protect a party or person from "
                "annoyance, embarrassment, oppression, or undue burden or expense.” Fed. R. Civ. P. 26(c)(1). The party "
                "seeking the order bears the burden of showing “good cause.” In re Terra Int'l, Inc., 134 F.3d 302, 306 "
                "(5th Cir. 1998).")
        us = self.blocks(rule)[0].paras[0]
        self.assertEqual([u.block for u in us], [False, False])
        self.assertEqual(us[0].text.count("“"), 1)

    def test_sentences_on_the_case(self):
        for s in ("Although Plaintiff recites a long history of the litigation in her motion, it is not clear what "
                  "misconduct she means.",
                  "Plaintiff describes no bribery, no fabrication of evidence, and no other egregious misconduct.",
                  "The Magistrate Judge recommended that the motion be granted.",
                  "Although this issue has not been raised by any party, the Court must consider its jurisdiction.",
                  "The deadline for amendments has passed. (Id. at 4)."):
            self.assertTrue(st.is_specific(s, set()), s)
        for s in ("A complaint that merely recites the elements of a cause of action does not state a claim.",
                  "A plaintiff who describes the conduct only in general terms has not pleaded fraud with particularity.",
                  "The Convention on the Recognition and Enforcement of Foreign Arbitral Awards of June 10, 1958 governs."):
            self.assertFalse(st.is_specific(s, set()), s)

    def test_a_capital_letter_printed_on_its_own_line(self):
        w = FixedWords({"federal": 28141, "background": 3000, "a": 303339, "motion": 40000, "b": 9000, "and": 300000,
                        "band": 40})
        self.assertEqual(st._join_split_initials(["B. F", "ederal Rule of Civil Procedure 41(b) Standard", "I. B",
                                                  "ackground", "A", "motion to dismiss tests the complaint.", "Exhibit",
                                                  "B", "and the record."], w),
                         ["B. Federal Rule of Civil Procedure 41(b) Standard", "I. Background", "A",
                          "motion to dismiss tests the complaint.", "Exhibit", "B", "and the record."])

    def test_a_rule_cite_in_small_capitals_cut_at_a_line_end(self):
        body = list(CAPTION) + [
            "II. LEGAL STANDARD",
            "Summary judgment is appropriate when the record shows that",
            "there is no genuine dispute as to any material fact and the movant is entitled to judgment. See FED.",
            "R. CIV. P. 56(a).",
            "A dispute is genuine if a reasonable jury could return a verdict for the nonmoving party.",
            "",
            "III. DISCUSSION",
            "Smith’s claim fails.",
        ] + SIGNATURE
        d = st.read_doc(ruling(body))
        self.assertEqual(heads(d), [("II.", "LEGAL STANDARD"), ("III.", "DISCUSSION")])
        self.assertTrue(any("See FED. R. CIV. P. 56(a)." in p.text for p in d.paras))

    def test_spacing_dashes_and_apostrophes(self):
        for raw, fixed in [("the record evidence ––that is, the deposition–– shows", "the record evidence—that is, the deposition—shows"),
                           ("the party--or its counsel--must", "the party—or its counsel—must"),
                           ("Tex. Dep’ t of Cmty. Affs.", "Tex. Dep’t of Cmty. Affs."),
                           ("authority to “revise[ ] at any time” its orders", "authority to “revise[ ] at any time” its orders"),
                           ("( the record)", "(the record)")]:
            self.assertEqual(st.clean_text(raw), fixed)
        for kept in ("Smith v. Jones, 577 U.S. ––, 136 S. Ct. 1, 2 (2016).", "Smith v. Jones, ––– U.S. ––––, 2026 WL 1 (2026).",
                     "Smith v. Jones, --- F.4th ---, 2026 WL 1."):
            self.assertEqual(st.clean_text(kept), kept)
        w = FixedWords({"the": 852758, "then": 40000, "n": 500, "nonmoving": 3000, "party": 31720, "next": 30000,
                        "ext": 30, "in": 224717, "section": 9000})
        self.assertEqual(st.repair_words("the n onmoving party", w), "the nonmoving party")
        self.assertEqual(st.repair_words("in the n ext section", w), "in the next section")


ADVERSARIAL = {
    "letters": "a" * 200_000,
    "spaces": " " * 200_000,
    "newlines": "\n" * 200_000,
    "labels": "A. " * 66_000,
    "parens": "(" * 200_000,
    "digits": "1 " * 100_000,
    "versus": "v. " * 66_000,
    "quotes": "“" * 200_000,
    "dots": ". " * 100_000,
    "capitals": "PLAINTIFF " * 20_000,
    "roles": "Plaintiff argues that " * 9_000,
    "cites": "Smith v. Jones, 123 F.3d 456 (5th Cir. 2000). " * 4_300,
    "hyphens": "a-\n" * 66_000,
    "spaced": "T h i s  " * 20_000,
    "rules": "Rule 12(b)(6) “The Court” " * 7_600,
    "underscores": "_" * 200_000,
    "tail": "a" * 199_999 + "!",
}


def module_patterns():
    found, seen = [], set()

    def walk(obj, path, depth):
        if id(obj) in seen or depth > 4:
            return
        seen.add(id(obj))
        if isinstance(obj, re.Pattern):
            found.append((path, obj))
        elif isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{path}[{k!r}]", depth + 1)
        elif isinstance(obj, (list, tuple, set, frozenset)):
            for i, v in enumerate(obj):
                walk(v, f"{path}[{i}]", depth + 1)

    for name, val in vars(st).items():
        if not name.startswith("__"):
            walk(val, name, 0)
    return found


class LinearTimeTest(unittest.TestCase):
    def test_every_pattern_is_linear_on_200_kb(self):
        pats = module_patterns()
        self.assertGreater(len(pats), 100)
        for path, p in pats:
            for name, text in ADVERSARIAL.items():
                t0 = time.perf_counter()
                p.search(text)
                dt = time.perf_counter() - t0
                self.assertLess(dt, 1.0, f"{path} on {name}: {dt:.2f}s ({p.pattern[:80]})")

    def test_the_reader_is_linear_on_200_kb(self):
        for name in ("spaced", "roles", "cites", "labels", "dots", "capitals"):
            raw = "\n".join(ADVERSARIAL[name][i:i + 90] for i in range(0, 200_000, 90))
            t0 = time.perf_counter()
            d = st.read_doc(raw)
            st.standard_blocks(d)
            self.assertLess(time.perf_counter() - t0, 30.0, name)

    def test_case_terms_are_linear_on_200_kb(self):
        for name in ("spaced", "roles", "cites", "labels", "dots", "capitals", "versus"):
            raw = "\n".join(ADVERSARIAL[name][i:i + 90] for i in range(0, 200_000, 90))
            d = st.read_doc(raw)
            t0 = time.perf_counter()
            st.case_terms(d, "Smith v. Jones")
            self.assertLess(time.perf_counter() - t0, 10.0, name)
        raw = "\n".join(f"Acme{chr(65 + i % 26)}{chr(65 + i // 26 % 26)} argues that the claim fails. Acme v. Jones, 1 F.3d "
                        f"2 (5th Cir. 2000)." for i in range(3000))
        d = st.read_doc(raw)
        t0 = time.perf_counter()
        st.case_terms(d, "")
        self.assertLess(time.perf_counter() - t0, 10.0)


class CommandLineTest(unittest.TestCase):
    def test_prints_the_blocks_of_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "2_25-cv-01234_20.txt"
            path.write_text(SAMPLE, encoding="utf-8")
            out = subprocess.run([sys.executable, str(ROOT / "scripts" / "standards_text.py"), str(path)],
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("r12b6", out.stdout)
        self.assertIn("To survive a Rule 12(b)(6) motion", out.stdout)


STAY_LAW = ("“Under the collateral order doctrine, a small class of interlocutory orders that conclusively determine "
            "important issues separate from the merits of the action are deemed final for purposes of appeal.” Cantu v. "
            "Rocha, 77 F.3d 795, 802 (5th Cir. 1996). “Interlocutory appeal is the exception, not the rule.” Id. "
            "“Appeals from district court orders denying summary judgment on the basis of qualified immunity are "
            "immediately appealable under the collateral order doctrine, when based on an issue of law.” Id. (citing "
            "Mitchell v. Forsyth, 472 U.S. 511, 526 (1985)).")
STAY_NKEN = ("In deciding whether to issue a stay of proceedings, the court must consider: “(1) whether the stay "
             "applicant has made a strong showing that he is likely to succeed on the merits; (2) whether the applicant "
             "will be irreparably injured absent a stay; (3) whether issuance of the stay will substantially injure the "
             "other parties interested in the proceeding; and (4) where the public interest lies.” Nken v. Holder, 556 "
             "U.S. 418, 434 (2009). “The first two factors of the traditional standard are the most critical.” Id. The "
             "third and fourth factors do not defeat the stay request in light of the Court's weighing of the first two "
             "factors. Id. at 435.")


class ThirdReviewTest(unittest.TestCase):
    """The round-3 review's findings on the section reader."""

    def test_a_role_in_a_relative_clause_is_the_rules(self):
        rule = ("The movant must show that the movant’s threatened injury outweighs the threatened harm to the party "
                "whom the movant seeks to enjoin. PCI Transp., Inc. v. Fort Worth & W. R.R. Co., 418 F.3d 535, 545 "
                "(5th Cir. 2005).")
        self.assertFalse(st.is_specific(rule, set()))
        self.assertTrue(st.is_specific("In its motion, the movant seeks to enjoin the sale of the vessel.", set()))

    def test_the_law_after_a_turn_to_the_case_stays(self):
        d = section_doc(
            ("h", "I. BACKGROUND"), ("p", "Smith sued Acme in 2024. Acme moved for Rule 11 sanctions."),
            ("h", "II. LAW AND ANALYSIS"),
            ("p", "Rule 11 of the Federal Rules of Civil Procedure governs the imposition of sanctions for improper "
                  "pleadings. Fed. R. Civ. P. 11(b). A party seeking sanctions must file a motion for sanctions "
                  "separately from any other motion. Fed. R. Civ. P. 11(c)(2)."),
            ("p", "Any motion for sanctions “must be served under Rule 5, but it must not be filed or be presented to "
                  "the court if the challenged paper is withdrawn or appropriately corrected within 21 days after "
                  "service.” Fed. R. Civ. P. 11(c)(2). This safe harbor provision gives the party at whom the motion "
                  "is directed an opportunity to withdraw the paper. Elliott v. Tilton, 64 F.3d 213, 216 (5th Cir. "
                  "1995). Here, nothing in the record shows that Acme served its sanctions motion on Smith before "
                  "filing it. The Fifth Circuit has made clear that “the plain language of the rule indicates that "
                  "this notice and opportunity prior to filing is mandatory.” Id. Acme has not offered evidence that "
                  "it served the motion. Acme’s motion for Rule 11 sanctions therefore fails."))
        blocks = st.standard_blocks(d)
        self.assertEqual([b.topic for b in blocks], ["sanctions"])
        txt = text_of(blocks[0])
        self.assertIn("this notice and opportunity prior to filing is mandatory", txt)
        self.assertNotIn("Here, nothing in the record", txt)
        self.assertNotIn("Acme has not offered", txt)

    def test_the_law_after_a_turn_needs_its_own_authority(self):
        terms = {"Acme"}
        u = lambda t: st.Unit(t, 2)
        units = [u("Rule 11 governs sanctions for improper pleadings. Fed. R. Civ. P. 11(b)."),
                 u("A motion for sanctions must be served before it is filed. Fed. R. Civ. P. 11(c)(2)."),
                 u("Here, Acme did not serve its motion before filing it. R. Doc. 12 at 3."),
                 u("The Fifth Circuit has held that the notice and opportunity prior to filing is mandatory. Id."),
                 u("Acme has not offered evidence that it served the motion."),
                 u("Acme’s motion therefore fails.")]
        # the sentence on the case cites the record, so the "Id." after it is the record: nothing after the turn stays
        self.assertEqual(st._cut_at_turn(units, terms), units[:2])

    def test_a_lead_block_carries_on_after_a_paragraph_about_the_case(self):
        d = section_doc(
            ("h", "I. BACKGROUND"), ("p", "Smith sued Acme in 2024, and the Court denied Acme summary judgment."),
            ("h", "II. MOTION TO STAY PENDING APPEAL"), ("p", STAY_LAW),
            ("p", "Here, Acme argues that it is entitled to qualified immunity because its captain was not present. "
                  "In denying the motion for summary judgment, this Court found that a reasonable juror could find "
                  "otherwise. Acme seeks review of that ruling. Nevertheless, the Court weighs whether Acme has met "
                  "the four factors."),
            ("p", STAY_NKEN),
            ("h", "A. Acme presents a substantial case on the merits"),
            ("p", "As to the first factor, Acme need only present a substantial case on the merits. Acme does so."))
        blocks = st.standard_blocks(d)
        self.assertEqual(len(blocks), 1)
        txt = text_of(blocks[0])
        self.assertIn("Interlocutory appeal is the exception", txt)
        self.assertIn("whether the stay applicant has made a strong showing", txt)
        self.assertIn("are the most critical", txt)
        self.assertNotIn("do not defeat the stay request", txt)     # the paragraph turns to the case there
        self.assertNotIn("Acme argues", txt)
        self.assertNotIn("As to the first factor", txt)

    def test_the_drafters_cut_takes_every_aside_on_the_case_alone(self):
        wide = lambda t: st.strip_asides(t, wide=True)
        # set off by commas, after a conjunction (its comma goes) or a phrase (one comma stays)
        self.assertEqual(wide("When, as here, the plaintiff has alleged an indeterminate amount of damages, the removing "
                              "defendant must prove the amount."),
                         "When the plaintiff has alleged an indeterminate amount of damages, the removing defendant must prove the amount.")
        self.assertEqual(wide("If the nonmovant will bear the burden of proof at trial, as Harrison will here, the movant "
                              "meets its initial burden by pointing to an absence of evidence."),
                         "If the nonmovant will bear the burden of proof at trial, the movant meets its initial burden by "
                         "pointing to an absence of evidence.")
        self.assertEqual(wide("Often, as is the case here, a dispute arises over finality."), "Often, a dispute arises over finality.")
        # a quotation broken off for the aside runs on when it goes on in lower case
        self.assertEqual(wide("the Court \u201cview[s] the evidence in the light most favorable to the nonmovant\u201d\u2014here, "
                              "Pittman\u2014\u201cand draw[s] all reasonable inferences in that party\u2019s favor.\u201d"),
                         "the Court \u201cview[s] the evidence in the light most favorable to the nonmovant and draw[s] all "
                         "reasonable inferences in that party\u2019s favor.\u201d")
        self.assertEqual(wide("\u201c[W]here the nonmovant bears the burden of proof at trial,\u201d as Plaintiff does on the "
                              "asbestos claims here, \u201cthe movant may merely point to an absence of evidence.\u201d"),
                         "\u201c[W]here the nonmovant bears the burden of proof at trial, the movant may merely point to an "
                         "absence of evidence.\u201d")
        # taken up again past words it skips ("a" before "\u00a7 1404(a)" in Atlantic Marine): the aside stays
        t = ("Third, \u201cwhen a party files suit in a different forum,\u201d as Plaintiff did here, \u201c\u00a7 1404(a) transfer "
             "of venue will not carry with it the original venue\u2019s choice-of-law rules.\u201d")
        self.assertEqual(wide(t), t)
        # the default reading (is_specific) is unchanged, and a sentence that opens on the case is no aside
        self.assertEqual(st.strip_asides("When, as here, the plaintiff alleges damages, the rule applies."),
                         "When, as here, the plaintiff alleges damages, the rule applies.")
        for t in ("Here, Plaintiff alleges that the defendant breached.", "A short delay\u2014here, two seconds\u2014is not unreasonable."):
            self.assertEqual(wide(t), t)
        # each pattern runs in linear time
        import time
        for big in ("x, as " * 30000, ", as here" * 20000, "\u2014here, " * 20000, "(here, A " * 20000,
                    "the nonmovant\u201d\u2014here, Pittman\u2014\u201cand " * 5000):
            t0 = time.time()
            wide(big)
            self.assertLess(time.time() - t0, 2.0)

    def test_an_aside_naming_the_party_leaves_the_rule_general(self):
        rule = ("The proponent of federal court jurisdiction—in this case, the Plaintiff—bears the burden of "
                "establishing subject matter jurisdiction. See Physicians Hosps. of Am. v. Sebelius, 691 F.3d 649, 652 "
                "(5th Cir. 2012).")
        self.assertFalse(st.is_specific(rule, {"Smith"}))
        unit = st.Unit(rule, 3)
        self.assertEqual(len(unit.aside), 1)
        a, b = unit.aside[0]
        self.assertEqual(rule[a:b], "—in this case, the Plaintiff—")
        self.assertTrue(st.strip_asides(rule).startswith(
            "The proponent of federal court jurisdiction bears the burden of establishing"))
        self.assertEqual(st.strip_asides("The removing party (here, Acme) bears the burden."),
                         "The removing party bears the burden.")
        self.assertEqual(st.strip_asides("The party seeking remand—here, Plaintiff Smith—must show it."),
                         "The party seeking remand must show it.")
        # a date, a number, or a thing is no party; a sentence that opens on the case stays the case's
        for t in ("A short delay—here, two seconds—is not unreasonable.",
                  "The operative pleading—here, the original petition—controls."):
            self.assertEqual(st.aside_spans(t), ())
        self.assertTrue(st.is_specific("In this case, the Plaintiff bears the burden of establishing jurisdiction.",
                                       set()))
        d = section_doc(("h", "I. BACKGROUND"), ("p", "Smith worked on Acme's vessel and was hurt in 2024."),
                        ("h", "II. LEGAL STANDARD"),
                        ("p", R12B1 + " " + rule), ("h", "III. DISCUSSION"),
                        ("p", "Smith's complaint pleads no facts about the vessel's owner."))
        units = [u for b in st.standard_blocks(d) for para in b.paras for u in para]
        held = [u for u in units if u.text.startswith("The proponent")]
        self.assertEqual(len(held), 1)
        self.assertEqual(len(held[0].aside), 1)

    def test_a_capital_heading_word_split_across_lines(self):
        d = st.read_doc(ruling(CAPTION + [
            " Before the Court is Acme's motion to exclude Smith's expert, which Smith opposes.",
            "",
            "LEGAL STANDA",
            "RD",
            "The admissibility of expert testimony is governed by Federal Rule of Evidence 702. Daubert v.",
            "Merrell Dow Pharms., Inc., 509 U.S. 579, 589 (1993).",
            ""] + SIGNATURE))
        self.assertIn(("", "LEGAL STANDARD"), heads(d))
        self.assertTrue(any(p.text.startswith("The admissibility of expert testimony") for p in d.paras))

    def test_a_heading_that_states_a_finding_is_an_issue(self):
        self.assertEqual(st._heading_kind("No Clearly Established Right"), "issue")
        self.assertEqual(st._heading_kind("NO GENUINE DISPUTE OF MATERIAL FACT"), "issue")
        self.assertEqual(st._heading_kind("Qualified Immunity"), "topic")
        qi = ("Qualified immunity shields officers from civil liability so long as their conduct does not violate "
              "clearly established statutory or constitutional rights of which a reasonable person would have known. "
              "Pearson v. Callahan, 555 U.S. 223, 231 (2009). A right is clearly established when every reasonable "
              "official would understand that what he is doing violates that right. Ashcroft v. al-Kidd, 563 U.S. 731, "
              "741 (2011).")
        d = section_doc(("h", "I. LEGAL STANDARDS"), ("h", "A. Qualified Immunity"), ("p", qi),
                        ("h", "II. LAW AND ANALYSIS"), ("h", "A. No Constitutional Violation"),
                        ("p", "Smith has not shown that Acme's deputy used excessive force on June 3, 2024."),
                        ("h", "B. No Clearly Established Right"),
                        ("p", "Because the Court finds that the deputy did not violate Smith's rights, the Court need "
                              "not reach the second prong. The Court nonetheless addresses it."),
                        ("p", qi))
        blocks = st.standard_blocks(d)
        self.assertEqual([(b.topic, b.heading) for b in blocks], [("qi", "Qualified Immunity")])

    def test_a_footnote_number_after_a_rule_number(self):
        d = st.read_doc(ruling((CAPTION + [
            " Before the Court is the plaintiffs' motion to certify a class, which Acme opposes.",
            "",
            "I. LEGAL STANDARD"] + [f"A class action is an exception to the usual rule of litigation.{n}"
                                    for n in range(1, 12)] + [
            "The district court must conduct a rigorous analysis under Rule 23 before certifying a class",
            "and must make specific findings regarding how the case satisfies or fails to satisfy the",
            "requirements of Rule 23.12",
            "A. Rule 23(a)",
            "To certify a class, the court must first consider whether the prerequisites of Rule",
            "23(a) have been met.",
            ""] + SIGNATURE, [f"{n} Id. at {700 + n}." for n in range(1, 13)])))
        self.assertIn(("A.", "Rule 23(a)"), heads(d))
        p = next(p for p in d.paras if "The district court must" in p.text)
        self.assertTrue(p.text.endswith("requirements of Rule 23."), p.text)
        self.assertIn(12, [n for _, n in p.notes])

    def test_an_enumeration_after_a_parenthetical_keeps_its_space(self):
        self.assertEqual(st.clean_text("the facts (taken as true) (3) state a claim"),
                         "the facts (taken as true) (3) state a claim")
        self.assertEqual(st.clean_text("Rule 12 (b) (6) and Rule 23(b) (3)"), "Rule 12(b)(6) and Rule 23(b)(3)")

    def test_a_block_quotation_after_a_bare_colon(self):
        units = [st.Unit("To determine convenience, the court must examine the private and public interest factors, "
                         "none of which are given dispositive weight: The private interest factors are: (1) the "
                         "relative ease of access to sources of proof; (2) the availability of compulsory process to "
                         "secure the attendance of witnesses; (3) the cost of attendance for willing witnesses; and (4) "
                         "all other practical problems that make trial of a case easy, expeditious and inexpensive.", 3),
                 st.Unit("The public interest factors are: (1) the administrative difficulties flowing from court "
                         "congestion; and (2) the local interest in having localized interests decided at home. In re "
                         "Volkswagen of Am., Inc., 545 F.3d 304, 315 (5th Cir. 2008).", 3)]
        out = st._mark_quotes(units)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].block)
        self.assertIn("dispositive weight: “The private interest factors are:", out[0].text)
        self.assertIn("decided at home.” In re Volkswagen", out[0].text)
        # the court's own enumeration, or a passage that quotes in its own marks, is no block quotation
        own = [st.Unit("The Court weighs the factors as the Fifth Circuit directs: The first factor looks to whether "
                       "the plaintiff “will suffer irreparable harm” absent relief, and the court then asks whether the "
                       "balance of hardships and the public interest favor the relief sought.", 3),
               st.Unit("The court then weighs the remaining factors together and in light of the record as a whole. "
                       "Smith v. Jones, 545 F.3d 304, 315 (5th Cir. 2008).", 3)]
        self.assertEqual([u.block for u in st._mark_quotes(own)], [False, False])

    def test_a_spaced_hyphen_at_a_line_end_before_a_clause_is_a_dash(self):
        w = st._Words({})
        para = st._make_para([("by setting forth the facts in controversy -", 1),
                              ("preferably in the removal petition, but sometimes by affidavit-that support", 1),
                              ("a finding of the requisite amount. Simon v. Wal -", 1), ("Mart Stores, Inc.", 1)], w)
        self.assertEqual(para.text, "by setting forth the facts in controversy—preferably in the removal petition, but "
                                    "sometimes by affidavit—that support a finding of the requisite amount. Simon v. "
                                    "Wal-Mart Stores, Inc.")

    def test_the_law_after_a_turn_is_not_its_application(self):
        u = lambda t: st.Unit(t, 3)
        units = [u("Rule 16(b)(4) allows a scheduling order to be modified only for good cause. Fed. R. Civ. P. "
                   "16(b)(4)."),
                 u("Acme's explanation for its failure to comply with the scheduling order is unsatisfactory."),
                 u("There is no dispute that Acme had the expert report when it filed its first motion."),
                 u("The first factor of the Rule 16(b)(4) analysis therefore weighs against granting leave. Squyres v. "
                   "Heico Cos., L.L.C., 782 F.3d 224, 237 (5th Cir. 2015).")]
        self.assertEqual(st._cut_at_turn(units, {"Acme"}), units[:1])

    def test_a_lead_block_does_not_carry_on_past_its_own_turn_to_the_case(self):
        d = section_doc(
            ("h", "I. BACKGROUND"), ("p", "Smith sued Acme in 2024, and the Court denied Acme summary judgment."),
            ("h", "II. MOTION TO STAY PENDING APPEAL"),
            ("p", STAY_LAW + " Here, Acme's appeal raises a question of law. Acme's captain was not present. Acme "
                  "asks for a stay until the appeal is decided."),
            ("p", "Here, Acme argues that it is entitled to qualified immunity because its captain was not present. "
                  "Acme seeks review of that ruling."),
            ("p", STAY_NKEN))
        txt = " ".join(text_of(b) for b in st.standard_blocks(d))
        self.assertNotIn("whether the stay applicant has made a strong showing", txt)

    def test_a_colon_in_a_citation_opens_no_quotation(self):
        units = [st.Unit("The Supreme Court in Daubert set forth the following non-exclusive list of factors to "
                         "consider in determining the reliability of expert testimony: (1) whether the theory has been "
                         "tested; (2) whether the theory has been subject to peer review and publication; (3) the known "
                         "or potential rate of error; and (4) the general acceptance of the methodology in the "
                         "scientific community. In re: Vioxx Prods. Liab. Litig., 401 F. Supp. 2d 565, 573 (E.D. La. "
                         "2005).", 3),
                 st.Unit("Whether some or all of these factors apply in a particular case depends on the facts, the "
                         "expert’s particular expertise, and the subject of his testimony. In re: Vioxx, 401 F. Supp. "
                         "2d at 573 (citing Kumho Tire Co. v. Carmichael, 526 U.S. 137, 150 (1999)).", 3)]
        self.assertEqual([u.block for u in st._mark_quotes(units)], [False, False])
        treatise = [st.Unit("As on a motion to dismiss, the Court accepts as true the plausible factual allegations in "
                            "the non-moving party’s pleadings. Doe v. MySpace, Inc., 528 F.3d 413, 418 (5th Cir. "
                            "2008); see generally 5C Charles Alan Wright & Arthur R. Miller, Federal Practice & "
                            "Procedure: Civil \u00a7 1368 (3d ed.).", 3),
                    st.Unit("In deciding this motion, the Court must look only to the pleadings, but the pleadings "
                            "include exhibits attached to the pleadings and documents the complaint refers to and "
                            "relies on. Great Plains Trust Co. v. Morgan Stanley Dean Witter & Co., 313 F.3d 305, 313 "
                            "(5th Cir. 2002).", 3)]
        self.assertEqual([u.block for u in st._mark_quotes(treatise)], [False, False])

    def test_a_resumed_paragraph_does_not_apply_the_rule(self):
        d = section_doc(
            ("h", "I. BACKGROUND"), ("p", "Smith sued Acme in 2024, and the Court dismissed the suit in 2025."),
            ("h", "A. Rule 60(b)(3)"),
            ("p", "A party complaining of misconduct under Rule 60(b)(3) \u201cmust establish, by clear and convincing "
                  "evidence, (1) that the adverse party engaged in fraud or other misconduct, and (2) that this "
                  "misconduct prevented the moving party from fully and fairly presenting his case.\u201d Hernandez v. "
                  "Results Staffing, Inc., 907 F.3d 354, 364 (5th Cir. 2018)."),
            ("p", "Second, Smith has not satisfied the \u201cclear and convincing evidence\u201d standard. See "
                  "Hernandez, 907 F.3d at 364. Smith provides minimal specificity regarding the threats he alleges he "
                  "received. His barebones allegations do not amount to clear and convincing evidence."),
            ("p", "Rule 60(b)(3) relief is therefore unavailable to plaintiff."))
        txt = " ".join(text_of(b) for b in st.standard_blocks(d))
        self.assertIn("must establish, by clear and convincing evidence", txt)
        self.assertNotIn("therefore unavailable", txt)


class OrHereAsideRound5(unittest.TestCase):
    def test_an_aside_that_opens_or_here_between_dashes_is_cut(self):
        t = ("Thus, a counterclaim\u2014or, here, a third-party petition\u2014\u201cis irrelevant to whether the court [would have] "
             "original jurisdiction over the civil action.\u201d")
        self.assertEqual(len(st.case_asides(t)), 1)
        self.assertEqual(st.strip_asides(t, wide=True),
                         "Thus, a counterclaim \u201cis irrelevant to whether the court [would have] original jurisdiction over "
                         "the civil action.\u201d")
        # a dash pair without "here" stays
        self.assertEqual(st.case_asides("A counterclaim\u2014or a third-party petition\u2014is irrelevant in this case."), [])


class Round6ReaderTest(unittest.TestCase):
    """Reader slips found in the round-6 review."""

    def test_letters_after_a_bracketed_letter_are_the_rest_of_its_word(self):
        # "[i]s an" had been joined as "[i]san" (Judge Milazzo's Rule 59(e) draft): "s an" read as a split "san"
        w = FixedWords(dict(REPAIR_WORDS, san=400, an=90000, the=900000, to=800000, othe=0, tothe=0, nor=5000, on=300000, fit=900,
                            tall=300, at=400000, all=200000, without=30000, witho=0, ut=3, th=40, e=500, he=90000))
        for kept in ("under Rule 59(e) \u201c[i]s an extraordinary remedy", "\u201c[t]o the extent", "\u201c[o]n or before",
                     "\u201c[i]f it appears", "\u201c[a]t all times"):
            self.assertEqual(st.repair_words(kept, w), kept)
        for raw, fixed in [("\u201c[T]h e Court", "\u201c[T]he Court"), ("\u201c[w]itho ut regard", "\u201c[w]ithout regard")]:
            self.assertEqual(st.repair_words(raw, w), fixed)

    def test_two_section_signs_and_small_capitals_without_the_period(self):
        self.assertEqual(st.clean_text("28 U.S.C. \u00a7 \u00a7 1441(a) and 1332."), "28 U.S.C. \u00a7\u00a7 1441(a) and 1332.")
        self.assertEqual(st.clean_text("FED R. CIV. P. 23(b)(3)."), "FED. R. CIV. P. 23(b)(3).")
        self.assertEqual(st.clean_text("FED R. EVID. 401."), "FED. R. EVID. 401.")
        self.assertEqual(st.clean_text("FED. R. CIV. P. 8(a)."), "FED. R. CIV. P. 8(a).")
        self.assertEqual(st.clean_text("THE FED R. CIV. P. 8(a)."), "THE FED. R. CIV. P. 8(a).")
        self.assertEqual(st.cite_kind(st.clean_text("FED R. CIV. P. 23(b)(3).")), "auth")
        # the citation joins its sentence
        units = st.split_units(st.clean_text(
            "\u201cA civil action may be removed on the basis of diversity.\u201d Int\u2019l Energy Ventures Mgmt., L.L.C. v. United "
            "Energy Grp., Ltd., 818 F.3d 193, 199 (5th Cir. 2016); 28 U.S.C. \u00a7 \u00a7 1441(a) and 1332."))
        self.assertEqual(len(units), 1)

    def test_slips_of_one_or_two_characters(self):
        self.assertEqual(st.clean_text("Saizan v. Delta Concrete Products Co. Inc., 448 F.3d 975 (5th. Cir. 2006)."),
                         "Saizan v. Delta Concrete Products Co. Inc., 448 F.3d 975 (5th Cir. 2006).")
        self.assertEqual(st.clean_text("146 So. 3d 758 (La. App. 4th. Cir. 2014)."), "146 So. 3d 758 (La. App. 4th Cir. 2014).")
        self.assertEqual(st.clean_text("the Fifth. Cir. held"), "the Fifth. Cir. held")
        # a dash the text layer gives as the letter B, in a pin range only
        self.assertEqual(st.clean_text("Williams v. Taylor, 529 U.S. 362, 405B06 (2000)."), "Williams v. Taylor, 529 U.S. 362, 405\u201306 (2000).")
        self.assertEqual(st.clean_text("Murphree, 326 U.S. 438, 444B45 (1946)."), "Murphree, 326 U.S. 438, 444\u201345 (1946).")
        for kept in ("U.S.S.G. \u00a7 2B1.1(b)(1).", "Exhibit 12B3 shows", "Form 10B5, at 3.", "La. R.S. 9:2800B."):
            self.assertEqual(st.clean_text(kept), kept)
        self.assertEqual(st.clean_text("(2) newly discovered evidence; (3)fraud (whether previously called intrinsic)"),
                         "(2) newly discovered evidence; (3) fraud (whether previously called intrinsic)")
        for kept in ("Rule 12(b)(6) motion", "28 U.S.C. \u00a7 1915(e)(2)(B)(ii).", "Rule 23(b)(3)\u2019s test", "\u00a7 1332(d)(2)(A)"):
            self.assertEqual(st.clean_text(kept), kept)
        self.assertEqual(st.clean_text("(explaining that\u00a7 1334(c)(1) is a statute"), "(explaining that \u00a7 1334(c)(1) is a statute")
        self.assertEqual(st.clean_text("28 U.S.C. \u00a7\u00a7 1441(a) and 1332."), "28 U.S.C. \u00a7\u00a7 1441(a) and 1332.")

    def test_pins_the_pdf_split_and_other_slips_in_citations(self):
        for raw, fixed in [
                ("relief.\u201d Ashcroft v. Iqbal, 556 U.S. 662, 67 7\u201378 (2009) (quoting Twombly).",
                 "relief.\u201d Ashcroft v. Iqbal, 556 U.S. 662, 677\u201378 (2009) (quoting Twombly)."),
                ("Helicopteros, 466 U.S. at 41 4-16 (1984).", "Helicopteros, 466 U.S. at 414-16 (1984)."),
                ("Allstate Ins. Co., 668 F. Supp. 2d 780, 81 3\u201314 (E.D. La. 2009).", "Allstate Ins. Co., 668 F. Supp. 2d 780, 813\u201314 (E.D. La. 2009)."),
                ("Cole, 599 So. 2d at 10 77-80.", "Cole, 599 So. 2d at 1077-80."),
                ("Hendy, 555 F. App\u2019x at 22 5-27; Gilmore", "Hendy, 555 F. App\u2019x at 225-27; Gilmore"),
                ("Big Lots Stores, Inc., 251 F.R.D. 213, 2 15-216 (E.D. La. 2008).", "Big Lots Stores, Inc., 251 F.R.D. 213, 215-216 (E.D. La. 2008)."),
                ("Doe v. Archdiocese, 2020 WL 4593443, at *3-(E.D. La. Aug. 11, 2020).", "Doe v. Archdiocese, 2020 WL 4593443, at *3 (E.D. La. Aug. 11, 2020)."),
                ("Shepherd v. Int\u2019l Paper Co., 372 F.3d 326, 328 n.l (5th Cir. 2004).", "Shepherd v. Int\u2019l Paper Co., 372 F.3d 326, 328 n.1 (5th Cir. 2004)."),
                ("Fagan v. Lawrence Nathan Assocs., Inc., 957 F. Supp. 2d. 784, 796 (E.D. La. 2013).",
                 "Fagan v. Lawrence Nathan Assocs., Inc., 957 F. Supp. 2d 784, 796 (E.D. La. 2013)."),
                ("State v. Smith, 5 So. 3d. 795 (La. 2009).", "State v. Smith, 5 So. 3d 795 (La. 2009).")]:
            self.assertEqual(st.clean_text(raw), fixed)
        # no reporter's page before the numbers, a range that runs down, or a page far from the first page: left alone
        for kept in ("see Exhibits 1, 2 3-4 and", "Smith, 5 F.3d 100, 12 5-3 (1990)", "on June 5, 20 22-23 the", "Rule 4, 12 5-6.",
                     "Smith, 5 F.3d 100, 9 5-96 (1990)", "28 U.S.C. \u00a7 1332, 13 4-5.", "R. Doc. 423 at 1 3-14.", "a channel. 12 boats"):
            self.assertEqual(st.clean_text(kept), kept)

    def test_a_footnote_of_the_page_cited_is_no_marker(self):
        # "at *1 n.1" had been read as the ruling's footnote marker 1; the marker itself stayed in its sentence
        # ("(citing 9 U.S.C. § 9).1 Arbitration is", Judge Lemelle's arbitration paragraph) and the "1" of another
        # ruling's "328 n.1 (5th Cir. 2004)" was cut (Judge Guidry's Rule 59(e) section)
        txt = ("Larpenter, No. 16-15778, 2017 WL 2773662, at *1 n.1 (E.D. La. May 3, 2017). The Act provides jurisdiction.\u201d "
               "Warren v. Geller, 386 F. Supp. 3d 744, 754 (E.D. La. 2019) (citing 9 U.S.C. \u00a7 9).1 Arbitration is")
        b, e = st._find_marker(txt, 1, 0)
        self.assertEqual(txt[b - 3:e + 12], "9).1 Arbitration")
        txt = "See Shepherd v. Int\u2019l Paper Co., 372 F.3d 326, 328 n.1 (5th Cir. 2004). A party must file."
        self.assertIsNone(st._find_marker(txt, 1, 0))
        txt = "See Shepherd, 372 F.3d at 328 nn. 1 & 2. A party must file.1 The rule"
        b, e = st._find_marker(txt, 1, 0)
        self.assertEqual(txt[b - 5:e], "file.1")

    def test_a_sentence_about_a_statute_as_amended_is_no_citation(self):
        # Judge Morgan's Dufrene v. Pinnacle Energy: ", as amended" had been read as subsequent history, and the
        # sentence joined to the sentence before it
        s = ("28 U.S.C. \u00a7 1441(a), as amended, currently states: \u201cExcept as otherwise expressly provided by Act of "
             "Congress, any civil action may be removed.\u201d")
        self.assertEqual(st.cite_kind(s), "")
        self.assertEqual(st.cite_kind("28 U.S.C. \u00a7 1441(a), as amended, provides that a defendant may remove."), "")
        self.assertEqual(st.cite_kind("Smith v. Jones, 1 F.3d 2, 3 (5th Cir. 1999), as amended (Jan. 2, 2000)."), "auth")
        self.assertEqual(st.cite_kind("28 U.S.C. \u00a7 1441(a), as amended."), "auth")
        units = st.split_units("Federal law allows for state civil suits to be removed to federal courts in certain instances. "
                               "28 U.S.C. \u00a7 1441(a). " + s)
        self.assertEqual(len(units), 2)
        self.assertTrue(units[1].startswith("28 U.S.C. \u00a7 1441(a), as amended, currently states:"))


class Round6SweepTest(unittest.TestCase):
    """Slips found by reading drafts no reviewer had read (the second sweep of round 6)."""

    def test_and_all_any_after_a_stray_space(self):
        w = FixedWords(dict(REPAIR_WORDS, **{"and": 300000, "all": 200000, "any": 90000, "nd": 300, "ll": 40, "ny": 500,
                                             "an": 90000, "order": 60000, "n": 9000, "norder": 0, "d": 4000, "part": 30000,
                                             "apart": 900, "way": 20000, "away": 700, "no": 90000, "ano": 0}))
        for raw, fixed in [("(quotation a nd alteration omitted)", "(quotation and alteration omitted)"),
                           ("examine[s] a ll factual allegations", "examine[s] all factual allegations"),
                           ("without a ny showing of need", "without any showing of need"),
                           ("may issue a n order compelling discovery", "may issue an order compelling discovery")]:
            self.assertEqual(st.repair_words(raw, w), fixed)
        for kept in ("see a n. 4 below", "is a part of the record", "is a way to test the pleading", "a no-fault rule"):
            self.assertEqual(st.repair_words(kept, w), kept)

    def test_a_capital_a_and_the_rest_of_as_or_at(self):
        # "A s a defense to § 1983 claims, government officials may invoke qualified immunity" (Judge Vitter)
        w = FixedWords(dict(REPAIR_WORDS, **{"as": 200000, "s": 30000, "t": 9000, "trial": 30000, "rial": 0, "atrial": 0,
                                             "an": 90000, "n": 9000, "initial": 9000, "party": 31720}))
        self.assertEqual(st.repair_words("A s a defense to \u00a7 1983 claims, government officials may invoke", w),
                         "As a defense to \u00a7 1983 claims, government officials may invoke")
        self.assertEqual(st.repair_words("A t the hearing, the court ruled", w), "At the hearing, the court ruled")
        self.assertEqual(st.repair_words("A trial court may exclude the evidence", w), "A trial court may exclude the evidence")
        self.assertEqual(st.repair_words("Exhibit A s 4 and 5", w), "Exhibit A s 4 and 5")
        self.assertEqual(st.repair_words("Schedule A t. 3", w), "Schedule A t. 3")

    def test_a_footnote_number_set_against_a_bracketed_number(self):
        # "within [twenty-eight]30 days" (Judge Lemelle's Rule 59(e) section): 30 is the footnote; a reporter-like
        # word after the number ("days") had kept the reader from taking it
        txt = "must be filed within [twenty-eight]30 days after the entry of judgment.31 Rule 59(e) serves"
        b, e = st._find_marker(txt, 30, 0)
        self.assertEqual(txt[b - 14:e], "[twenty-eight]30")
        self.assertIsNone(st._find_marker("the party waited 30 days after the entry of judgment.", 30, 0))
        self.assertIsNone(st._find_marker("See Smith v. Jones, 30 F.3d 100, 102 (5th Cir. 1994).", 30, 0))

    def test_a_footnote_number_before_a_louisiana_statute(self):
        # "the McCarran-Ferguson Act,17 La. R.S. 22:868" (Judge Morgan): "17 La." read as a volume and reporter
        txt = "reverse-preempted under the McCarran-Ferguson Act,17 La. R.S. 22:868 provides that no insurance contract"
        b, e = st._find_marker(txt, 17, 0)
        self.assertEqual(txt[b - 4:e], "Act,17")
        txt = "the merchant is liable under the law.37 La. R.S. 9:2800.6 governs a claim against a merchant."
        b, e = st._find_marker(txt, 37, 0)
        self.assertEqual(txt[b - 4:e], "law.37")
        # a real volume keeps its number: a space before it, or a federal code after it
        self.assertIsNone(st._find_marker("Under the Act, 17 La. R.S. 22:868 controls.", 17, 0))
        self.assertIsNone(st._find_marker("under the Copyright Act,17 U.S.C. \u00a7 101, a work is protected.", 17, 0))
        self.assertIsNone(st._find_marker("See State v. Smith,17 La. 100 (1841).", 17, 0))

    def test_a_westlaw_number_without_its_year_takes_the_year_of_the_date(self):
        # Judge Lemelle's reconsideration section: "AIG Specialty Ins. Co. v. Agee, No. 22-5410, WL 8283602, at *2
        # (E.D. La. Nov. 30, 2023)" was not read as a citation, and the "see also" citation after it took its place
        for raw, fixed in [
                ("AIG Specialty Ins. Co. v. Agee, No. 22-5410, WL 8283602, at *2 (E.D. La. Nov. 30, 2023).",
                 "AIG Specialty Ins. Co. v. Agee, No. 22-5410, 2023 WL 8283602, at *2 (E.D. La. Nov. 30, 2023)."),
                ("Smith v. Jones, No. 18-100, WL 1642136 * 2-3 (E.D. La. May 1, 2019).",
                 "Smith v. Jones, No. 18-100, 2019 WL 1642136 * 2-3 (E.D. La. May 1, 2019)."),
                ("Doe v. Roe, No. 20-30001, WL 1234567 (5th Cir. 2021).", "Doe v. Roe, No. 20-30001, 2021 WL 1234567 (5th Cir. 2021).")]:
            self.assertIn(fixed.split(", No.")[1].split(" (")[0], st.clean_text(raw))
            self.assertIn(" WL ", st.clean_text(raw))
        for kept in ("See id., WL 8283602, at *2.", "Smith v. Jones, No. 18-100, 2019 WL 1642136, at *2 (E.D. La. May 1, 2019).",
                     "available on Westlaw, WL 123, as the parties note (see the record)."):
            self.assertEqual(st.clean_text(kept), kept)

    def test_an_opening_single_mark_typed_as_a_closing_one(self):
        self.assertEqual(st.clean_text("(\u201c\u2019[R]easonable\u2019 fees are those that are adequate.\u201d)"),
                         "(\u201c\u2018[R]easonable\u2019 fees are those that are adequate.\u201d)")
        self.assertEqual(st.clean_text("\u201c\u2019The burden is on the movant.\u2019\u201d"),
                         "\u201c\u2018The burden is on the movant.\u2019\u201d")
        # a closing single mark and a closing double mark stay
        self.assertEqual(st.clean_text("held that \u2018the claim fails.\u2019\u201d Id."), "held that \u2018the claim fails.\u2019\u201d Id.")

    def test_the_first_step_of_the_arbitration_test_is_a_rule(self):
        # "whether the parties agreed to arbitrate" is the test's own question, in eight wordings by seven judges; the
        # drafts of Judges Barbier, Milazzo, and Vance had gone from "a two-step inquiry" straight to "This determination
        # involves two separate inquiries", the first step's sentence left out as a statement about the parties
        for general in ("The Court must first determine whether the parties agreed to arbitrate the dispute. Id.",
                        "First, the Court must determine whether the parties agreed to arbitrate the disputes in question. Id.",
                        "First, a court determines whether the parties agreed to arbitrate. Id.",
                        "The Court first inquires whether the parties agreed to arbitrate the dispute at issue. Id.",
                        "During the first step, the court evaluates whether the parties agreed to arbitrate the dispute. Id."):
            self.assertFalse(st.is_specific(general, set()), general)
        for about_the_case in ("The parties agreed to arbitrate any dispute arising under the contract. Id.",
                               "The question is whether the parties agree that the clause applies.",
                               "Here, the parties agreed to arbitrate their dispute."):
            self.assertTrue(st.is_specific(about_the_case, set()), about_the_case)

    def test_a_sentence_never_ends_at_v(self):
        # "Id. (citing Collins v)." had closed a sentence of Judge Guidry's Rule 12(c) draft
        for t in ("The Court can dismiss a claim under Rule 12(c) when the Plaintiff can prove no set of facts. Id. (citing "
                  "Collins v. A.B.C. Marine Towing, L.L.C., U.S. Dist. LEXIS 86515, at *6 (E.D. La. June 30, 2015)).",
                  "In Wright v. AT & T Mobility, LLC, another judge of the Eastern District remanded the case.",
                  "In RSUI Indemnity Co. v. The Lynd Co., the Texas Supreme Court provided general norms."):
            self.assertFalse([s for s in st.sentences(t) if s.rstrip().endswith(" v.")], st.sentences(t))
        self.assertEqual(len(st.sentences("See Smith v. Jones, 1 F.3d 2, 3 (5th Cir. 1999). The rule is settled.")), 2)

    def test_a_heading_that_names_the_standards_application_heads_the_analysis(self):
        # "Application of the Rule 12(c) Standard": its paragraphs on claim splitting were read as the Rule 12(c) section
        for h in ("Application of the Rule 12(c) Standard", "B. Application of the Rule 12(c) Standard",
                  "Applying the Rule 12(b)(6) Standard", "The bankruptcy court applied the correct legal standard."):
            self.assertEqual(st._heading_kind(h), "turn", h)
        for h in ("Legal Standard", "Applicable Law", "APPLICABLE LEGAL STANDARD", "Rule 12(c) Standard", "Standard of Review",
                  "Standards Applicable to a Motion to Dismiss", "Standard Applied to Motions to Dismiss"):
            self.assertEqual(st._heading_kind(h), "std", h)

    def test_the_forums_long_arm_statute_and_a_question_before_a_court(self):
        # Judge Fallon's personal-jurisdiction section, the same words in three dockets: without them the draft's "As
        # such, the two inquiries fold into one" and "These contacts, ties, and relations" had nothing to refer to
        for general in ("Here, Louisiana\u2019s long-arm statute, La. R.S. 13:3201, extends jurisdiction to the constitutional "
                        "limit, providing that a court \u201cmay exercise personal jurisdiction over a nonresident on any basis "
                        "consistent with . . . the Constitution of the United States.\u201d La. R.S. 13:3201(B).",
                        "The sole question before the court, then, is whether the defendant has meaningful \u201ccontacts, "
                        "ties, or relations\u201d with Louisiana, such that the exercise of jurisdiction over the defendant "
                        "would not offend constitutional due process. Int\u2019l Shoe Co. v. Washington, 326 U.S. 310, 319 (1945)."):
            self.assertFalse(st.is_specific(general, set()), general)
        for about_the_case in ("The sole question before the Court is whether the removal was timely.",
                               "Here, the long-arm statute does not reach the defendant.",
                               "Here, Louisiana\u2019s long-arm statute does not reach the insurer.",
                               "Here, the contract was signed in Texas."):
            self.assertTrue(st.is_specific(about_the_case, set()), about_the_case)

    def test_what_follows_if_the_court_finds_is_a_rule(self):
        # the second step of the same test and its like: a condition, not a finding (12 sentences of four judges)
        for general in ("If the Court finds the parties agreed to arbitrate, it must then proceed to the second step of the "
                        "analysis and consider whether any federal statute or policy renders the claims non-arbitrable. Id.",
                        "If the Court concludes that it is appropriate to enter a default judgment, it must then \u201cfix the "
                        "amount which the plaintiff is lawfully entitled to recover and give judgment accordingly.\u201d Id.",
                        "Both motions must be denied if the court finds that there is a genuine dispute of material fact.",
                        "If the Court finds that the dispute is subject to arbitration, and a party has requested a stay "
                        "pending arbitration, the Court must issue a stay rather than dismiss the case. Id."):
            self.assertFalse(st.is_specific(general, set()), general)
        for about_the_case in ("The Court finds that the parties agreed to arbitrate.",
                               "Accordingly, the Court concludes that remand is required.",
                               "Because the Court finds no error, the motion fails.",
                               "Even if the Court finds that the clause applies, the defense was waived by the delay.",
                               "Here, the Court finds the first factor met."):
            self.assertTrue(st.is_specific(about_the_case, set()), about_the_case)

    def test_a_sentence_ends_at_a_short_form_with_an_ampersand(self):
        # "R&R." had read as an abbreviation: the two sentences of Judge Vance's orders on a report were one
        self.assertEqual(st.sentences("No party objected to the R&R. The Court thus reviews the R&R for clear error."),
                         ["No party objected to the R&R.", "The Court thus reviews the R&R for clear error."])
        self.assertEqual(len(st.sentences("Plaintiffs never requested any discovery from D&L. Id. at 2.")), 2)
        self.assertEqual(len(st.sentences("The objections do not address the R&R. See Rec. Doc. 14.")), 2)
        # a name goes on
        self.assertEqual(len(st.sentences("In Wright v. AT&T Mobility, LLC, another judge remanded the case.")), 1)

    def test_a_closing_parenthesis_typed_as_a_period(self):
        raw = ("Turner v. Avery, 198 B.R. 192, 196 (E.D. La. 1996) (quoting 11 WRIGHT AND MILLER\u2019S FEDERAL PRACTICE & "
               "PROCEDURE \u00a7 2803 (2d ed.)., aff'd sub nom. Matter of Avery, 109 F.3d 765 (5th Cir. 1997).")
        self.assertIn("\u00a7 2803 (2d ed.)), aff'd sub nom.", st.clean_text(raw))
        kept = "See 11 Wright & Miller, Federal Practice & Procedure \u00a7 2803 (2d ed.). The rule is settled."
        self.assertEqual(st.clean_text(kept), kept)

    def test_assign_split_by_the_extraction(self):
        self.assertIn("this rule \u201cassign[s] to the trial judge the task",
                      st.clean_text("As the Supreme Court has explained, this rule \u201cas sign[s] to the trial judge the task of "
                                    "ensuring that an expert\u2019s testimony both rests on a reliable foundation.\u201d"))

    def test_a_role_in_a_relative_clause_of_the_rule(self):
        # Judge Morgan's preliminary-injunction section had lost its four-part test: "the party the plaintiff seeks to enjoin"
        test = ("A plaintiff seeking a preliminary injunction must establish (1) a substantial likelihood of success on the "
                "merits; (2) a substantial threat of irreparable injury if the injunction is not granted; (3) that the "
                "plaintiff\u2019s threatened injury outweighs the threatened harm to the party the plaintiff seeks to enjoin; "
                "and (4) that granting the preliminary injunction will not disserve the public interest.")
        self.assertFalse(st.is_specific(test, set()))
        self.assertFalse(st.is_specific(test.replace("the party the plaintiff seeks", "the party whom the plaintiff seeks"), set()))
        for about_the_case in ("The plaintiff seeks to enjoin the enforcement of the ordinance.",
                               "In this motion the plaintiff seeks a preliminary injunction against the parish."):
            self.assertTrue(st.is_specific(about_the_case, set()), about_the_case)


if __name__ == "__main__":
    unittest.main()
