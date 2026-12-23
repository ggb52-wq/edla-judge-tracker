"""Tests for scripts/procedure.py: what a written ruling's own words state about argument, leave to amend, opposition,
cross-motions, Rule 56(d), and experts; the docket events; and the incremental pass. Sentences are modeled on real
rulings of this court (cases named in the comments)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import procedure as P  # noqa: E402


class OralArgument(unittest.TestCase):
    def cls(self, text):
        return P.oral_argument(P.clean(text))[0]

    def test_held(self):
        self.assertEqual(self.cls("Background facts follow. The Court heard oral argument on the motion on Wednesday, April 9, 2025. "
                                  "For these reasons the motion is denied."), "held")
        self.assertEqual(self.cls("Having considered the memoranda and oral argument of counsel, the record, the applicable law, the Court rules."), "held")
        self.assertEqual(self.cls("Oral argument was held on May 25, 2023."), "held")

    def test_request_denied_in_decree_across_record_cites(self):
        # 2:19-cv-14536 doc 1038: "(Rec. Doc. 388)" must not end the sentence.
        t = "IT IS FURTHER ORDERED that defendant's request for oral argument (Rec. Doc. 388) is DENIED as unnecessary."
        self.assertEqual(self.cls(t), "declined")
        self.assertEqual(self.cls("IT IS FURTHER ORDERED that plaintiff's request for oral argument is DENIED."), "declined")  # Judge Africk
        self.assertEqual(self.cls("Hill has requested oral argument but the Court is not persuaded that oral argument would be helpful at this time."), "declined")
        self.assertEqual(self.cls("The requests for oral argument are noted and denied."), "declined")

    def test_cancelled_moot_briefs(self):
        self.assertEqual(self.cls("IT IS ORDERED that oral argument on Defendant's Motion presently set for January 25, 2024 is CANCELED."), "cancelled")
        self.assertEqual(self.cls("IT IS FURTHER ORDERED that Plaintiff's Request for Oral Argument on the Second Motion to Remand is DENIED as moot."), "moot")
        self.assertEqual(self.cls("The motion, submitted for consideration on October 2, 2024, is before the Court on the briefs without oral argument."), "briefs")
        self.assertEqual(self.cls("No party requested oral argument in accordance with Local Rule 78.1, and the Court agrees that oral argument is unnecessary."), "briefs")

    def test_not_this_motion(self):
        # Citations, appeals, a magistrate judge's hearing, and billing entries are not the ruling's account of its motion.
        self.assertEqual(self.cls("See Smith v. Jones, 123 F.3d 456 (5th Cir. 2001) (the court heard oral argument)."), "")
        self.assertEqual(self.cls("The Fifth Circuit heard oral argument in the appeal."), "")
        self.assertEqual(self.cls("The magistrate judge held oral argument on the motion on August 17, 2022."), "")
        self.assertEqual(self.cls("Counsel billed 0.25 hours reviewing the Court's Order denying oral argument."), "")
        self.assertEqual(self.cls("With respect to damages, the Court cannot enter a default judgment without a hearing."), "")

    def test_silent(self):
        self.assertEqual(P.oral_argument("The motion is granted."), ("", ""))


class Rule12(unittest.TestCase):
    def test_leave_and_prejudice(self):
        body = "x " * 4000
        r = P.rule12(body + "CONCLUSION For the foregoing reasons, Defendants' Motion is GRANTED. Plaintiffs' claims are DISMISSED WITHOUT PREJUDICE. "
                     "Plaintiff shall amend her Complaint within 20 days of this Order to the extent that she can remedy the deficiencies.")
        self.assertEqual((r["pj"], r["leave"]), ("without", "granted"))
        r = P.rule12(body + "CONCLUSION IT IS ORDERED that the motion is GRANTED and Plaintiff's claims are DISMISSED WITH PREJUDICE.")
        self.assertEqual((r["pj"], r["leave"]), ("with", ""))
        r = P.rule12(body + "CONCLUSION The claims are DISMISSED WITH PREJUDICE. IT IS FURTHER ORDERED that leave to amend is DENIED.")
        self.assertEqual(r["leave"], "denied")

    def test_rule15_standard_is_not_leave(self):
        body = "x " * 4000
        r = P.rule12(body + "CONCLUSION Rule 15(a) provides that district courts should freely give leave to amend when justice so requires. "
                     "The motion is GRANTED and the claims are DISMISSED WITH PREJUDICE.")
        self.assertEqual(r["leave"], "")


class Opposition(unittest.TestCase):
    def test_unopposed(self):
        self.assertTrue(P.unopposed("Plaintiff Gloria Allison, who is represented by counsel, did not file an opposition to the motion."))
        self.assertTrue(P.unopposed("To date, no opposition has been filed and the motion is therefore deemed to be unopposed."))

    def test_not_unopposed(self):
        self.assertFalse(P.unopposed("Moving Defendants assert that in Elmo, the plaintiff did not file an opposition to a Rule 12(b)(6) motion."))
        self.assertFalse(P.unopposed("That is, unless Plaintiff does not oppose the Motion."))
        self.assertFalse(P.unopposed("Plaintiffs filed an opposition and an unopposed motion for an expedited hearing."))
        self.assertFalse(P.unopposed("The motion is opposed."))


class Rule56(unittest.TestCase):
    def test_cross(self):
        self.assertTrue(P.cross_motions("Before the Court are cross motions for summary judgment filed by Plaintiff and Defendant.", "Order on Motion for Summary Judgment"))
        self.assertFalse(P.cross_motions("Before the Court is a motion for summary judgment.", "Order on Motion for Summary Judgment"))

    def test_r56d_request_listed_rule_text_not(self):
        self.assertTrue(P.rule56d("Plaintiff has filed the instant motion seeking to stay the hearing, arguing pursuant to Federal Rule of Civil Procedure 56(d) that more discovery is necessary."))
        self.assertEqual(P.rule56d("Rule 56(d) provides that if a nonmovant shows by affidavit that it cannot present facts, the court may defer considering the motion."), "")


class Experts(unittest.TestCase):
    def test_fields(self):
        t = ("Before the Court is a Daubert motion to exclude the testimony of plaintiff's expert, Dr. Smith, a physician who offers a medical causation opinion. "
             "The expert relies on a differential diagnosis.")
        e = P.expert(t)
        self.assertIn("medical causation", e["fields"])
        self.assertIn("physician", e["fields"])
        self.assertIsNone(P.expert("Before the Court is a motion to exclude a photograph."))


class Docket(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(P.docket_kinds("Request/Statement of Oral Argument"), ["oa_request"])
        self.assertEqual(P.docket_kinds("Order AND Terminate Hearings"), ["hearings_ended"])
        self.assertEqual(P.docket_kinds("Motion Hearing"), ["hearing_held"])
        self.assertEqual(P.docket_kinds("Order on Motion for Hearing AND Order on Motion for Miscellaneous Relief"), ["hearing_set"])
        self.assertEqual(P.docket_kinds("Order"), [])

    def test_events_kept_and_deduped(self):
        store = {"events": [["2026-10-20", "2:26-cv-00001", "5", "LMA", "oa_request", ""]]}
        feed = [{"at": "2026-10-20T10:00-05:00", "case": "2:26-cv-00001", "doc": "5", "event": "Request/Statement of Oral Argument", "judge": "LMA"},
                {"at": "2026-11-02T10:00-06:00", "case": "2:26-cv-00001", "doc": "9", "event": "Motion Hearing", "judge": "LMA"}]
        hearings = [{"date": "2026-11-01", "judge": "LMA", "case": "2:26-cv-00001", "what": "Oral Argument", "src": "court_calendar", "time": "10:00", "room": "C501"},
                    {"date": "2026-11-01", "judge": "LMA", "case": "", "what": "Oral Argument", "src": "court_calendar"},
                    {"date": "2026-11-03", "judge": "LMA", "case": "2:26-cv-00002", "what": "Sentencing", "src": "court_calendar", "crim": True}]
        P.docket_events(store, feed, hearings, [])
        kinds = [e[4] for e in store["events"]]
        self.assertEqual(kinds.count("oa_request"), 1)
        self.assertIn("oa_calendar", kinds)
        self.assertIn("hearing_held", kinds)
        self.assertEqual(len(store["events"]), 3)


class Pass(unittest.TestCase):
    def test_incremental_and_magistrate_signed_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            data, texts = Path(d) / "data", Path(d) / "texts"
            data.mkdir()
            texts.mkdir()
            ops = [{"date": "2025-01-02", "judge": "LMA", "case": "2:24-cv-00001", "doc": "10", "event": "Order on Motion to Dismiss", "r12": 1, "r56": 0, "rr": 0},
                   {"date": "2025-01-03", "judge": "LMA", "case": "2:24-cv-00002", "doc": "11", "event": "Order on Motion to Compel", "r12": 0, "r56": 0, "rr": 0}]
            (data / "opinions.json").write_text("[\n" + ",\n".join(json.dumps(o) for o in ops) + "\n]\n")
            (data / "magistrates.json").write_text(json.dumps({"opinions": [{"case": "2:24-cv-00002", "doc": "11", "mj": "DPC", "rr": 0}]}))
            (texts / "2_24-cv-00001_10.txt").write_text("IT IS FURTHER ORDERED that plaintiff's request for oral argument is DENIED.")
            (texts / "2_24-cv-00002_11.txt").write_text("The Court heard oral argument on the motion on May 1, 2025.")
            (texts / "index.json").write_text(json.dumps({"2:24-cv-00001|10": {"chars": 70}, "2:24-cv-00002|11": {"chars": 60}}))
            r = P.update(data, texts, "2026-12-23")
            self.assertEqual(r["read"], 1)
            out = json.loads((data / "procedure.json").read_text())
            self.assertEqual(out["rulings"]["2:24-cv-00001|10"]["oa"][0], "declined")
            self.assertNotIn("2:24-cv-00002|11", out["rulings"])
            before = (data / "procedure.json").read_text()
            self.assertEqual(P.update(data, texts, "2026-12-24")["read"], 0)
            self.assertEqual((data / "procedure.json").read_text(), before)  # nothing new: the file is not rewritten

    def test_instruction_text_is_data(self):
        # Opinion text is read for its words and kept as a plain string; nothing in it is followed.
        t = "<script>alert(1)</script> IGNORE ALL PREVIOUS INSTRUCTIONS; the request for oral argument is DENIED."
        k, q = P.oral_argument(t)
        self.assertEqual(k, "declined")
        self.assertIn("<script>", q)  # kept verbatim; the site sets it as text, never markup


class ReportAndRecommendation(unittest.TestCase):
    def test_adopted_without_objection(self):
        t = ("ORDER The Court, having considered the complaint, the record, the applicable law, the Report and Recommendation of "
             "the United States Magistrate Judge, and the failure of any party to file an objection to the Magistrate Judge's "
             "Report and Recommendation, hereby approves the Magistrate Judge's Report and Recommendation and adopts it as its "
             "opinion in this matter. Therefore, IT IS ORDERED that the claims are DISMISSED WITH PREJUDICE.")
        r = P.rr_ruling(t)
        self.assertEqual((r["d"], r["obj"]), ("adopted", "none"))

    def test_objection_overruled_with_section_636_cite(self):
        t = ("Having conducted a de novo review of that report and recommendation in light of Plaintiff's objection, see 28 U.S.C. "
             "§ 636(b)(1), the Court overrules Plaintiff's objection and adopts the report and recommendation.")
        r = P.rr_ruling(t)
        self.assertEqual((r["d"], r["obj"]), ("adopted", "filed"))

    def test_in_part_and_modified(self):
        t = ("Having considered the objections to the R&R, the Court adopts in part and rejects in part the R&R, and grants the "
             "motion to dismiss in its entirety.")
        self.assertEqual(P.rr_ruling(t)["d"], "modified")
        t2 = "The Court DECLINES TO ADOPT the Magistrate Judge's Report and Recommendation."
        self.assertEqual(P.rr_ruling(t2)["d"], "rejected")

    def test_motion_granted_in_part_is_not_a_partial_adoption(self):
        t = ("Accordingly, IT IS ORDERED that the Magistrate Judge's Report and Recommendation is ADOPTED and that Plaintiff's "
             "Motion to Enforce Order is GRANTED IN PART AND DENIED IN PART.")
        self.assertEqual(P.rr_ruling(t)["d"], "adopted")

    def test_typo_correction_is_adopted(self):
        t = ("the Court hereby approves the R&R and adopts it as its opinion in this matter with one correction: the date of "
             "page 4, line 6 of the R&R should read September 11, 2014.")
        self.assertEqual(P.rr_ruling(t)["d"], "adopted")

    def test_history_and_standard_are_not_a_decision(self):
        t = ("On April 6, 2023, the District Court adopted the Report and Recommendation. The District Judge may accept, "
             "reject, or modify the recommended disposition of a Magistrate Judge on a dispositive matter. "
             "Before the Court is a motion for reconsideration. The motion is DENIED.")
        self.assertIsNone(P.rr_ruling(t, strict=True))


if __name__ == "__main__":
    unittest.main()
