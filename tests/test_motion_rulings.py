"""Offline tests of the per-motion outcome reader (outcome_text.read_ruling and its helpers) and of the pass that reads
every motion ruling again (motion_rulings), with docket text and order text modeled on rulings of this court."""
import copy
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import import_written_opinions as iw  # noqa: E402
import motion_rulings  # noqa: E402
import outcome_text as ot  # noqa: E402
import update  # noqa: E402


class Store:
    """The opinion text store (opinion_text.Store), holding the given texts as GovInfo copies."""
    def __init__(self, texts=None):
        self.texts = texts or {}

    def has(self, case, doc):
        return (case, doc) in self.texts

    def read(self, case, doc):
        return (self.texts[(case, doc)], "govinfo") if (case, doc) in self.texts else ("", "")


def ruling(text, event, r12=0, r56=0, source="docket", doc="99", motions=None, order_text=None):
    return ot.read_ruling(text, event, r12, r56, source, doc, motions, order_text)


class ReadRulingTest(unittest.TestCase):
    def test_rule12_motion_denied_as_moot(self):
        # Campbell v. Howard, 2:25-cv-01500 doc 7: counted as a granted Rule 12 ruling until Dec. 23, 2026.
        got = ruling("ORDER AND REASONS that 6 Motion to Dismiss Case is GRANTED and all claims are DISMISSED WITHOUT PREJUDICE; "
                     "FURTHER ORDERED that 5 Motion to Dismiss for Lack of Jurisdiction is DENIED AS MOOT. Signed by Judge Greg "
                     "Gerard Guidry on 12/1/2025. (lag)",
                     "Order on Motion to Dismiss Case, Order on Motion to Dismiss/Lack of Jurisdiction", 1, 0, doc="7",
                     motions=[{"doc": "6", "name": "Motion to Dismiss Case"},
                              {"doc": "5", "name": "Motion to Dismiss for Lack of Jurisdiction"}],
                     order_text="ORDER Considering the foregoing Joint Stipulation of Dismissal Without Prejudice (R. Doc. 6), IT "
                                "IS ORDERED that all claims are DISMISSED WITHOUT PREJUDICE.")
        self.assertEqual(got["outcome"], "moot")
        self.assertEqual(got["counted"], [("5", "moot")])
        self.assertEqual([(d, v) for d, v, _ in got["readings"]], [("6", "granted"), ("5", "moot")])
        self.assertEqual(got["rule41"], {"6"})
        self.assertFalse(got["rule41_only"])          # the Rule 12(b)(1) motion keeps it a Rule 12 ruling

    def test_two_motions_decided_differently(self):
        # 2:26-cv-01412 doc 82: one row for a motion to remand denied and a motion for partial summary judgment granted.
        got = ruling("ORDER AND REASONS: IT IS ORDERED that Plaintiffs' 19 Motion to Remand is DENIED. IT IS FURTHER ORDERED that "
                     "Defendant's 21 Motion for Partial Summary Judgment is GRANTED. Signed by Judge X on 6/1/2026. (ab)",
                     "Order on Motion to Remand, Order on Motion for Partial Summary Judgment", 0, 1, doc="82",
                     motions=[{"doc": "19", "name": "Motion to Remand"}, {"doc": "21", "name": "Motion for Partial Summary Judgment"}])
        self.assertEqual(got["outcome"], "granted")
        self.assertEqual(got["counted"], [("21", "granted")])
        self.assertEqual([(d, v) for d, v, _ in got["readings"]], [("19", "denied"), ("21", "granted")])

    def test_comma_joined_motions_read_one_by_one(self):
        # 2:25-cv-00558 doc 43: the first verdict ("DENIED AS MOOT") had been read for all three.
        got = ruling("ORDER AND REASONS that 15 Motion to Remand is DENIED. FURTHER ORDERED that 8 Motion for Judgment on the "
                     "Pleadings is DENIED AS MOOT, 34 Motion for Judgment on the Pleadings is GRANTED, and 37 Motion to Dismiss for "
                     "Failure to State a Claim is GRANTED. Signed by Judge X on 1/1/2026. (ab)",
                     "Order on Motion to Remand, Order on Motion for Judgment on the Pleadings, Order on Motion to "
                     "Dismiss/Failure to State a Claim", 1, 0, doc="43")
        self.assertEqual([(d, v) for d, v, _ in got["readings"]],
                         [("15", "denied"), ("8", "moot"), ("34", "granted"), ("37", "granted")])
        self.assertEqual(got["outcome"], "granted")    # the Rule 12 motions; the one denied as moot gives way

    def test_attachments_line_is_not_read(self):
        got = ruling("ORDER granting 25 Motion to Remand; denying 26 Motion for Attorney Fees. (Attachments: # 1 Remand Letter) (xyz)",
                     "Order on Motion to Remand, Order on Motion for Attorney Fees", doc="30")
        self.assertEqual((got["outcome"], got["counted"]), ("granted", [("25", "granted")]))

    def test_rule41_motions(self):
        def r41(text, motions, order_text=None):
            got = ruling(text, "Order on Motion to Dismiss", 1, 0, motions=motions, order_text=order_text)
            return got["rule41"], got["rule41_only"]
        # CM/ECF's own event for a Rule 41(b) motion.
        self.assertEqual(r41("ORDER AND REASONS granting 45 Motion to Dismiss for Lack of Prosecution. Signed by Judge X on 1/1/2026.",
                             [{"doc": "45", "name": "Motion to Dismiss for Lack of Prosecution"}]), ({"45"}, True))
        self.assertEqual(r41("ORDER granting 13 Motion for Voluntary Dismissal. Signed by Judge X on 1/1/2026. (ab)",
                             [{"doc": "13", "name": "Motion to Dismiss"}]), ({"13"}, True))
        # A Rule 12 ground in the motion's own words outweighs the event its filer picked (2:23-cv-07117 doc 61).
        self.assertEqual(r41("ORDER AND REASONS granting 56 Motion to Dismiss for Lack of Prosecution. Signed by Judge X on 1/1/2026.",
                             [{"doc": "56", "name": "Motion to Dismiss for Lack of Prosecution"}],
                             "ORDER & REASONS Before the Court is a renewed Motion to Dismiss for Failure to State a Claim and Want "
                             "of Prosecution pursuant to Federal Rules of Civil Procedure 12(b)(6) and 41(b) (R. Doc. 56). For the "
                             "following reasons, the motion is GRANTED."), (set(), False))
        # What a party did earlier is not the motion (2:23-cv-04754 doc 26, a Rule 12(b)(5) motion).
        self.assertEqual(r41("ORDER AND REASONS granting 24 Motion to Dismiss without prejudice. Signed by Judge X on 7/10/2024. (my)",
                             [{"doc": "24", "name": "Motion to Dismiss"}],
                             "ORDER & REASONS Before the Court is Defendant's motion to dismiss under Rule 12(b)(5) for insufficient "
                             "service of process. R. Doc. 24. Plaintiff has not responded. Mr. Clement named another insurer in the "
                             "suit and has since voluntarily dismissed that party. R. Doc. 24."), (set(), False))
        # A later sentence does not describe the motion (2:21-cv-02304 doc 53).
        self.assertEqual(r41("ORDER AND REASONS granting 34 Motion to Dismiss. Given Plaintiff's voluntary dismissal of the federal "
                             "claims, the state claims are dismissed. Signed by Judge X on 1/1/2026. (ab)",
                             [{"doc": "34", "name": "Motion to Dismiss"}]), (set(), False))
        # "Involuntary dismissal" is Rule 41(b), not a voluntary dismissal; both are Rule 41 motions.
        self.assertEqual(r41("ORDER and REASONS denying without prejudice 20 Motion to Dismiss for Involuntary Dismissal under Federal "
                             "Rule of Civil Procedure 41(b). Signed by Judge X on 11/20/2023. (cbs)",
                             [{"doc": "20", "name": "Motion to Dismiss"}]), ({"20"}, True))
        # A ruling whose text numbers no motion is read whole (2:22-cv-02377 doc 52).
        got = ruling("ORDER AND REASONS Before the Court is a Joint Motion to Dismiss Plaintiff's Lawsuit for Failure to Prosecute "
                     "filed by the Defendants. For these reasons, IT IS ORDERED that the motion is GRANTED.",
                     "Order on Motion to Dismiss", 1, 0, "order", "52")
        self.assertEqual((got["outcome"], got["rule41_only"]), ("granted", True))

    def test_verbs_the_first_reader_missed(self):
        c = ot.classify
        spaced = ("For the foregoing reasons,\nI T  I S  O R D E R E D  t h a t  t h e  m o t i o n  t o  d i s m i s s  i s  "
                  "G R A N T E D .\nNew Orleans, Louisiana, this 5th day of February, 2026.")
        self.assertEqual(c(spaced, "Order on Motion to Dismiss", 1, 0), "granted")          # 2:25-cv-02354 doc 52
        self.assertEqual(c("IT IS ORDERED that the Motion to Compel is DISMISSED WITHOUT PREJUDICE.", "Order on Motion to Compel"),
                         "denied_wop")
        self.assertEqual(c("IT IS ORDERED that the Motion to Compel is DISMISSED AS MOOT.", "Order on Motion to Compel"), "moot")
        review = "Order on Motion for Review of Magistrate Judge Decision"
        self.assertEqual(c("IT IS ORDERED that Defendants' objections to the Magistrate Judge's Order are OVERRULED, and the Order "
                           "is AFFIRMED.", review), "denied")
        self.assertEqual(c("The Magistrate Judge's ruling is neither clearly erroneous nor contrary to law. Accordingly, the Motion "
                           "for Review is DENIED.", review), "denied")
        self.assertEqual(c("IT IS ORDERED that this matter is STAYED and administratively closed.", "Order on Motion to Stay"), "granted")
        self.assertEqual(c("IT IS ORDERED that attorney's fees are fixed in the amount of $5,250.00.",
                           "Order on Motion for Attorney Fees"), "granted")
        # "Order Granting" names the order reconsidered; the motion was denied (13 Deepwater Horizon rulings read granted).
        self.assertEqual(c("ORDER AND REASONS denying 120 Motion to Reconsider Order Granting Summary Judgment. Signed by Judge "
                           "Wendy B Vitter on 3/2/2026. (jls)", "Order on Motion for Reconsideration", 0, 1, "docket"), "denied")

    def test_ruled_names(self):
        self.assertEqual(ot.ruled_names("ORDER AND REASONS: Defendants' 7 12(b)(6) Motion to Dismiss is GRANTED. Signed by Judge X on "
                                        "1/2/2026.", "docket", "9"), ["Motion to Dismiss"])
        self.assertEqual(ot.ruled_names("IT IS ORDERED that the Motion for Summary Judgment (R. Doc. 20) filed by Acme is GRANTED. IT "
                                        "IS FURTHER ORDERED that the Motion to Strike (R. Doc. 25) is DENIED.", "order", "30"),
                         ["Motion for Summary Judgment", "Motion to Strike"])


class NumberedMotionsTest(unittest.TestCase):
    """Which docket numbers in a ruling are motions it decides (outcome_text.per_motion())."""

    def docs(self, text, own="99", source="docket"):
        return [(d, v) for d, v, _ in ot.per_motion(text, "Order on Motion", source, own)]

    def test_an_order_reconsidered_is_not_a_motion(self):
        # 2:17-cv-03034 doc 60: 57 is the order on the motion in limine, not a motion
        text = ("ORDER AND REASONS: IT IS ORDERED that 58 Motion for Reconsideration re 57 Order on Motion in Limine, "
                "Order on Motion for Summary Judgment is DENIED. Signed by Judge Carl Barbier on 10/26/2022.")
        self.assertEqual(self.docs(text), [("58", "denied")])
        self.assertEqual(self.docs("ORDER AND REASONS denying 60 Motion for Reconsideration re 59 Judgment, 58 Order on "
                                   "Motion in Limine. Signed by Judge X."), [("60", "denied")])
        self.assertEqual(self.docs("IT IS ORDERED that Plaintiff's Motion for Review of the Magistrate's Order, R. Doc. 122, is "
                                   "hereby DENIED. IT IS FURTHER ORDERED that Plaintiff's Motion to Expedite Consideration, R. Doc. "
                                   "126, is hereby DENIED as moot.", own="150", source="order"), [("122", "denied"), ("126", "moot")])
        # a motion's own name can end in "Order"
        self.assertEqual(self.docs("ORDER granting 45 Motion for Protective Order; denying 47 Motion for Order to Show Cause."),
                         [("45", "granted"), ("47", "denied")])
        self.assertEqual(self.docs("IT IS ORDERED that the Motion for Protective Order (R. Doc. 45) is GRANTED.", source="order"),
                         [("45", "granted")])

    def test_a_motion_named_inside_another(self):
        # 2:22-cv-02874 doc 135: the motion to strike was granted and 127 was stricken
        text = ("IT IS HEREBY ORDERED that the 129 Motion to Strike Salvage Plaintiffs' Late-Filed 127 Motion for Partial Summary "
                "Judgment is GRANTED and the Salvage Plaintiffs' FRCP 56(f) 127 Motion Partial [sic] Summary Judgment is hereby "
                "STRICKEN from the record. Signed by Judge Wendy B Vitter on 3/7/2024.")
        self.assertEqual(self.docs(text, own="135"), [("129", "granted")])
        text = "ORDER denying 128 MOTION for Extension of Time to File Response/Reply as to 112 MOTION for Summary Judgment."
        self.assertEqual(self.docs(text, own="135"), [("128", "denied")])

    def test_lists_and_dates(self):
        # 2:24-cv-02335 doc 22: "3" is the day of the month
        text = ("IT IS ORDERED that the December 3, 2024 9 Motion to Dismiss for Failure to State a Claim filed by Defendants is "
                "DENIED as moot. IT IS FURTHER ORDERED that the December 30, 2024 13 Motion to Dismiss filed by Defendants is GRANTED.")
        self.assertEqual(self.docs(text, own="22"), [("9", "moot"), ("13", "granted")])
        self.assertEqual(self.docs("IT IS HEREBY ORDERED that the 64 65 77 Motions to Dismiss are GRANTED in part and DENIED in part.",
                                   own="227"), [("64", "partial"), ("65", "partial"), ("77", "partial")])
        text = ("ORDER AND REASONS granting 53 MOTION to Dismiss for Lack of Jurisdiction by Norfolk Public School District, 77 MOTION "
                "to Dismiss filed by Samantha J. Bates 78 MOTION to Dismiss filed by Earnell D Patterson, Sr. as stated herein.")
        self.assertEqual(self.docs(text, own="124"), [("53", "granted"), ("77", "granted"), ("78", "granted")])

    def test_a_list_after_a_motion_for_leave(self):
        text = ("IT IS FURTHER ORDERED that Plaintiffs' 108 Motion for Leave to File and Plaintiff's 113 Motion for Summary "
                "Judgment are DENIED. IT IS FURTHER ORDERED that Plaintiffs' 85 Motion to Strike and Alternatively Continue is "
                "DENIED AS MOOT.")
        self.assertEqual(self.docs(text, own="118"), [("108", "denied"), ("113", "denied"), ("85", "moot")])

    def test_a_split_docket_number(self):
        text = "For the reasons set forth above,\nIT IS ORDERED that the Motion (R. Doc. 1 0) is GRANTED . Plaintiff's amended complaint shall be filed."
        self.assertEqual(self.docs(text, own="13", source="order"), [("10", "granted")])

    def test_a_verdict_on_the_claims_leaves_the_motion_to_the_clause(self):
        # 2:17-cv-03124 doc 57: the second motion took the verdict on the claims and was dropped
        text = ("ORDER Granting Defendant's 42 Motion in Limine and 43 Motion for Summary Judgment as set forth in document. The "
                "plaintiff's claims are dismissed with prejudice. Signed by Judge Jay C. Zainey on 7/14/2022. (ajn)")
        self.assertEqual(self.docs(text, own="57"), [("42", "granted"), ("43", "granted")])


    def test_motions_cited_by_footnote(self):
        # Lingle v. Sher Garner, 2:26-cv-00261 doc 63: the decree names each motion by a footnote marker glued to the word
        # before it, and the footnotes cite the record documents
        text = ("For the foregoing reasons, IT IS ORDERED that Defendants' Rule 12(b)(6) Motion to Dismiss First Amended "
                "Complaint136 is GRANTED. IT IS FURTHER ORDERED that Plaintiff's Motion for Leave to File Supplemental Memorandum "
                "Regarding New Circumstances137 is DENIED. IT IS FURTHER ORDERED that Plaintiff's Motion to Strike Exhibits "
                "Attached to Defendants' Motion to Dismiss First Amended Complaint 138 is DENIED.\n"
                "New Orleans, Louisiana, this 30th day of October, 2026.\n"
                "136 Rec. Doc. 22.\n137 Rec. Doc. 29.\n138 Rec. Doc. 25.\n")
        self.assertEqual(self.docs(text, own="63", source="order"), [("22", "granted"), ("29", "denied"), ("25", "denied")])
        # a rule number or a count is not a marker
        self.assertEqual(ot.footnoted("dismissed under Rule 12 is GRANTED", {"12": ["5"]}), "dismissed under Rule 12 is GRANTED")

    def test_each_motion_takes_its_own_verdict(self):
        # 2:21-cv-02280 doc 91: until Dec. 24, 2026 the second motion took the first one's verdict and read denied
        text = ("ORDER AND REASONS: IT IS ORDERED that Brooks's 59 motion for partial summary judgment is DENIED and Defendants' "
                "63 motion for partial summary judgment is GRANTED. Brooks's Section 1983 false-arrest claim against Deputy "
                "Kahrs is DIS MISSED WITHOUT PREJUDICE under Heck. Signed by Judge Brandon S. Long on 3/20/2025. (meb)")
        self.assertEqual(self.docs(text, own="91"), [("59", "denied"), ("63", "granted")])
        text = ("ORDER AND REASONS - The Court GRANTS the CDFI Fund's 19 motion for summary judgment, and DENIES OnPath's 52 "
                "motion for summary judgment. Plaintiff's complaint is hereby DISMISSED. Signed by Judge Sarah S. Vance.")
        self.assertEqual(self.docs(text, own="75"), [("19", "granted"), ("52", "denied")])
        # a run of verdicts before the number is one verdict
        text = ("ORDER AND REASONS granting in part and dismissing as moot in part 78 Motion in limine to exclude the opinions "
                "of Conn; dismissing as moot 79 Motion in limine to exclude the expert opinions of Andrews; granting 81 Motion "
                "for Summary Judgment. Signed by Judge Lance M Africk on 3/9/2023. (blg)")
        self.assertEqual(self.docs(text, own="96"), [("78", "partial"), ("79", "moot"), ("81", "granted")])

    def test_sentences_of_docket_text(self):
        # 2:21-cv-01302 doc 91: the report repeats two decretal sentences; until Dec. 24, 2026 they were read as one
        text = ("ORDER AND REASONS: defendants' Motion for Summary Judgment (Rec. Doc. 77 ) is GRANTED. Plaintiffs Motion for "
                "Partial Summary Judgment Against Defendants (Rec. Doc. 71 ) is DENIED as moot. Signed by Judge X. (ab)")
        self.assertEqual(self.docs(text, own="91"), [("77", "granted"), ("71", "moot")])
        # a later sentence that cites no motion states the detail of the one before it
        text = ("ORDER AND REASONS: IT IS ORDERED that Defendant Sonic's 10 Motion to Dismiss is GRANTED. Plaintiff may file an "
                "amended complaint within 14 days. Signed by Judge X. (ab)")
        self.assertEqual(self.docs(text, own="30"), [("10", "granted_leave")])
        # a dismissal of the case without prejudice is not the motion's
        text = ("ORDER AND REASONS: IT IS ORDERED that petitioner's 43 Motion for Reconsideration is DENIED. The petition for "
                "writ of habeas corpus is DISMISSED without prejudice. Signed by Judge X. (pp)")
        self.assertEqual(self.docs(text, own="46"), [("43", "denied")])

    def test_numbers_and_clauses_kept_together(self):
        # "101 and 103 Motions" is one list; a semicolon inside a citation does not end the clause
        self.assertEqual(self.docs("IT IS ORDERED that the 101 and 103 Motions to Dismiss are GRANTED.", own="142"),
                         [("101", "granted"), ("103", "granted")])
        self.assertEqual(self.docs("IT IS ORDERED that the Defendants' Motions for Summary Judgment (Rec. Doc. 255; Rec. Doc. "
                                   "262) are GRANTED.", own="283"), [("255", "granted"), ("262", "granted")])
        # a rule in a list of rules is not a docket number
        self.assertEqual(self.docs("IT IS ORDERED that Plaintiffs' Rule 59 or 60 motions (R. Docs. 460 ; 461 ) are DENIED.",
                                   own="501"), [("460", "denied"), ("461", "denied")])

    def test_moot_and_without_prejudice_belong_to_their_clause(self):
        # 2:23-cv-05837 doc 19: the alternative request was moot; the motion was denied without prejudice
        text = ("ORDER AND REASONS: IT IS ORDERED that Defendant Safeport Insurance Company's Rule 12(b)(6) 9 motion to dismiss "
                "for failure to state a claim is DENIED without prejudice, and Defendant's alternative request for a more "
                "definite statement under Rule 12(e) is DENIED as moot. Signed by Judge Brandon S. Long. (js)")
        self.assertEqual(self.docs(text, own="19"), [("9", "denied_wop")])
        # 2:22-cv-03376 doc 57: the verdict before the numbers, the detail after the motion's name
        text = ("ORDER AND REASONS denying 51 , 52 Motions to Exclude Expert Testimony without prejudice to the parties' rights "
                "to reassert the motions at trial. Signed by Judge Lance M Africk on 09/13/2023. (ko)")
        self.assertEqual(self.docs(text, own="57"), [("51", "denied_wop"), ("52", "denied_wop")])
        self.assertEqual(self.docs("ORDER AND REASONS: The court DENIES 23 Motion to amend the complaint as MOOT.", own="25"),
                         [("23", "moot")])

    def test_partial_grant_after_a_comma(self):
        # 2:24-cv-00592 doc 74
        text = ("ORDER AND REASONS: IT IS HEREBY ORDERED that Hallite Seals Americas, LLC's 34 Motion to Dismiss Third-Party "
                "Complaint of Hydradyne, LLC is GRANTED, in part, as to Hydradyne's detrimental reliance claim, and otherwise "
                "DENIED. Signed by Judge Wendy B Vitter on 3/27/2025. (mmv)")
        self.assertEqual(self.docs(text, own="74"), [("34", "partial")])

    def test_another_order_and_a_withdrawn_motion(self):
        # "order denying" describes another order; the ruling's own heading does not
        self.assertEqual(self.docs("IT IS ORDERED that Plaintiff's 30 Motion for Review of the magistrate judge's order "
                                   "denying him leave to amend is GRANTED.", own="40"), [("30", "granted")])
        # 2:25-cv-00631 doc 58: 43 was withdrawn on the defendants' motion, not decided
        text = ("ORDER AND REASONS: The Court GRANTS 50 plaintiff's motion to substitute real party in interest, GRANTS 45 "
                "defendants Absobeautly and Edwards's motion to withdraw document 43 MOTION to Dismiss for Failure to State a "
                "Claim, and DISMISSES as MOOT 46 motion of Absobeautly and Edwards to dismiss for lack of subject matter "
                "jurisdiction. Signed by Judge Sarah S Vance on 09/19/2025.(go)")
        self.assertEqual(self.docs(text, own="58"), [("50", "granted"), ("46", "moot")])


class ImporterTest(unittest.TestCase):
    def test_recommends_only(self):
        tail = " The undersigned recommends that the motion be granted."
        for heading in ("REPORT AND RECOMMENDATION", "PARTIAL REPORT AND RECOMMENDATION", "FINDINGS AND RECOMMENDATION"):
            self.assertTrue(iw.recommends_only(heading + tail), heading)
        for heading in ("ORDER AND REPORT AND RECOMMENDATIONS", "RECOMMENDATION AND ORDER", "ORDER AND REASONS"):
            self.assertFalse(iw.recommends_only(heading + tail), heading)

    def test_event_from_text_when_no_motion_is_linked(self):
        # 2:23-cv-07344 doc 9 had been "Order" and left out of every motion figure.
        self.assertEqual(iw.event_for({"text": "ORDER AND REASONS: Defendants' 7 12(b)(6) Motion to Dismiss is GRANTED. Signed by "
                                               "Judge X on 1/2/2026.", "motions": [], "doc": "9"}), "Order on Motion to Dismiss")

    def test_a_link_to_the_order_attacked_is_not_a_motion(self):
        # 2:21-cv-00800 doc 126 had been filed as a discovery ruling ("Order on Order on Motion to Quash").
        row = {"text": "ORDER AND REASONS denying 108 MOTION for Reconsideration re 107 Order on Motion to Quash for the reasons "
                       "set forth in document. Signed by Judge Sarah S. Vance on 8/3/2022. (mm)", "doc": "126",
               "motions": [{"doc": "108", "name": "MOTION for Reconsideration re"},
                           {"doc": "107", "name": "Order on Motion to Quash for the reasons"}]}
        self.assertEqual(iw.event_for(row), "Order on Motion for Reconsideration re")
        self.assertEqual(iw.event_for(row, orders=True), "Order on Motion for Reconsideration re, Order on Order on Motion to Quash for the reasons")


CASE = "2:25-cv-00100"


def opinion(doc, event="Order", **kw):
    return {"case": CASE, "doc": doc, "date": "2026-06-01", "event": event, "judge": "BSL", "src": kw.pop("src", "pacer_wo"),
            **update.opinion_flags(event), **kw}


class NameEventsTest(unittest.TestCase):
    def name(self, opinions, orders=(), wo=None, texts=None):
        return motion_rulings.name_events(opinions, list(orders), wo or {}, Store(texts), update.opinion_flags)

    def test_feed_event_first(self):
        ops = [opinion("20")]
        stats = self.name(ops, [{"case": CASE, "doc": "20", "event": "Order on Motion to Dismiss"}])
        self.assertEqual((ops[0]["event"], ops[0]["r12"], ops[0]["merits"], stats["orders"]), ("Order on Motion to Dismiss", 1, 1, 1))

    def test_docket_text_then_order_text(self):
        ops = [opinion("9"), opinion("30")]
        wo = {(CASE, "9"): {"case": CASE, "doc": "9", "motions": [],
                            "text": "ORDER AND REASONS: Defendants' 7 12(b)(6) Motion to Dismiss is GRANTED. Signed by Judge X."}}
        texts = {(CASE, "30"): "ORDER AND REASONS IT IS ORDERED that the Motion for Summary Judgment (R. Doc. 20) filed by "
                               "Acme is GRANTED."}
        stats = self.name(ops, wo=wo, texts=texts)
        self.assertEqual((ops[0]["event"], ops[0]["r12"]), ("Order on Motion to Dismiss", 1))
        self.assertEqual((ops[1]["event"], ops[1]["r56"]), ("Order on Motion for Summary Judgment", 1))
        self.assertEqual((stats["docket"], stats["text"]), (1, 1))

    def test_event_built_from_an_order_link_is_built_again(self):
        w = {"case": CASE, "doc": "79", "motions": [{"doc": "74", "name": "Motion for Reconsideration re"},
                                                    {"doc": "73", "name": "Order on Motion in Limine,"}],
             "text": "ORDER AND REASONS granting in part and denying in part 74 Motion for Reconsideration re 73 Order on Motion in "
                     "Limine, as set forth in document. Signed by Judge Barry W Ashe on 10/2/2025. (meb)"}
        was = iw.event_for(w, orders=True)
        ops = [opinion("79", was), opinion("80", "Order on Motion in Limine")]
        stats = self.name(ops, wo={(CASE, "79"): w, (CASE, "80"): {**w, "doc": "80"}})
        self.assertEqual((ops[0]["event"], stats["relinked"]), ("Order on Motion for Reconsideration re", 1))
        self.assertEqual(ops[1]["event"], "Order on Motion in Limine")      # an event from elsewhere stays
        self.assertIn("events built again", motion_rulings.summary(Counter(), stats))

    def test_left_as_it_is(self):
        ops = [opinion("40"), opinion("41"), opinion("42")]
        orders = [{"case": CASE, "doc": "41", "event": "Judgment"}]
        texts = {(CASE, "40"): "ORDER The Court, having considered the Report and Recommendation of the Magistrate Judge, approves "
                               "and adopts the Report and Recommendation. IT IS ORDERED that the Motion to Dismiss is GRANTED.",
                 (CASE, "41"): "IT IS ORDERED that the Motion to Dismiss is GRANTED.",
                 (CASE, "42"): "IT IS ORDERED that the parties shall appear for a status conference."}
        self.name(ops, orders, texts=texts)
        self.assertEqual([o["event"] for o in ops], ["Order", "Order", "Order"])


class RereadTest(unittest.TestCase):
    def reread(self, opinions, outcomes, wo, texts=None, force=False):
        return motion_rulings.reread(opinions, outcomes, wo, Store(texts), "2026-12-23", update.rules_on_motion,
                                     update.opinion_flags, force)

    def wo(self, doc, text, motions):
        return {(CASE, doc): {"case": CASE, "doc": doc, "text": text, "motions": motions}}

    def test_reads_once_per_reader_and_source(self):
        ops = [opinion("7", "Order on Motion to Dismiss Case, Order on Motion to Dismiss/Lack of Jurisdiction")]
        wo = self.wo("7", "ORDER AND REASONS that 6 Motion to Dismiss Case is GRANTED; FURTHER ORDERED that 5 Motion to Dismiss for "
                          "Lack of Jurisdiction is DENIED AS MOOT. Signed by Judge X on 12/1/2025. (lag)",
                     [{"doc": "6", "name": "Motion to Dismiss Case"}, {"doc": "5", "name": "Motion to Dismiss for Lack of Jurisdiction"}])
        # The order's text shows that motion 6 is the parties' stipulation of dismissal, a Rule 41 filing.
        texts = {(CASE, "7"): "ORDER Considering the foregoing Joint Stipulation of Dismissal Without Prejudice (R. Doc. 6), IT IS "
                              "ORDERED that all claims are DISMISSED WITHOUT PREJUDICE."}
        outcomes = {f"{CASE}|7": {"case": CASE, "doc": "7", "outcome": "granted", "src": "docket_text", "at": "2026-01-01",
                                  "motion_doc": "6", "motion_filed": "2025-11-20"}}
        stats = self.reread(ops, outcomes, wo, texts)
        row = outcomes[f"{CASE}|7"]
        self.assertEqual((row["outcome"], row["src"], row["motion_doc"], row["at"], row["rv"]),
                         ("moot", "docket_text", "5", "2026-12-23", f"{motion_rulings.READER}wt"))
        self.assertEqual(row["motions"], [["6", "granted"], ["5", "moot"]])
        self.assertNotIn("motion_filed", row)          # the filing date was the other motion's
        self.assertEqual((ops[0]["r12"], stats["read"], stats["changed"], stats["motion_doc"]), (1, 1, 1, 1))
        before = copy.deepcopy(outcomes)
        self.assertEqual(self.reread(ops, outcomes, wo, texts), {})
        self.assertEqual(outcomes, before)

    def test_a_change_in_the_motions_decided_counts_as_changed(self):
        # The ruling's outcome stays granted in part; the outcome of each motion it decides is read for the first time.
        ops = [opinion("30", "Order on Motion to Dismiss, Order on Motion for Partial Summary Judgment")]
        wo = self.wo("30", "ORDER AND REASONS: 19 Motion to Dismiss is DENIED; 21 Motion for Partial Summary Judgment is GRANTED. "
                           "Signed by Judge X on 12/1/2025. (lag)",
                     [{"doc": "19", "name": "Motion to Dismiss"}, {"doc": "21", "name": "Motion for Partial Summary Judgment"}])
        outcomes = {f"{CASE}|30": {"case": CASE, "doc": "30", "outcome": "mixed", "src": "docket_text", "at": "2026-01-01"}}
        stats = self.reread(ops, outcomes, wo)
        row = outcomes[f"{CASE}|30"]
        self.assertEqual(row["motions"], [["19", "denied"], ["21", "granted"]])
        self.assertEqual(stats["changed"], 1)
        outcomes[f"{CASE}|30"] = {**row, "motions": [["19", "granted"], ["21", "granted"]], "rv": "1"}
        prior = outcomes[f"{CASE}|30"]["outcome"]
        stats = self.reread(ops, outcomes, wo)
        self.assertEqual(outcomes[f"{CASE}|30"]["outcome"], prior)
        self.assertEqual(stats["changed"], 1)          # the outcome stayed; the reading of motion 19 changed

    def test_motion_filed_kept_with_its_motion(self):
        ops = [opinion("30", "Order on Motion to Compel")]
        wo = self.wo("30", "ORDER granting 25 Motion to Compel. Signed by Judge X on 6/1/2026. (ab)", [{"doc": "25", "name": "Motion to Compel"}])
        outcomes = {f"{CASE}|30": {"case": CASE, "doc": "30", "outcome": "granted", "src": "docket_text", "at": "2026-06-02",
                                   "motion_doc": "25", "motion_filed": "2026-05-01"}}
        self.reread(ops, outcomes, wo)
        row = outcomes[f"{CASE}|30"]
        self.assertEqual((row["at"], row["motion_filed"]), ("2026-06-02", "2026-05-01"))

    def test_hand_entries_and_rulings_on_no_motion(self):
        ops = [opinion("50", "Order on Motion to Compel"), opinion("51", "Report and Recommendations")]
        outcomes = {f"{CASE}|50": {"case": CASE, "doc": "50", "outcome": "partial", "src": "manual", "at": "2026-01-01"},
                    f"{CASE}|51": {"case": CASE, "doc": "51", "outcome": "granted", "src": "docket_text", "at": "2026-01-01"}}
        wo = {**self.wo("50", "ORDER denying 45 Motion to Compel.", [{"doc": "45", "name": "Motion to Compel"}]),
              **self.wo("51", "REPORT AND RECOMMENDATIONS re 40 Motion to Dismiss.", [])}
        stats = self.reread(ops, outcomes, wo)
        self.assertEqual(outcomes[f"{CASE}|50"]["outcome"], "partial")
        self.assertNotIn(f"{CASE}|51", outcomes)
        self.assertEqual(stats["dropped"], 1)

    def test_rule41_ruling_leaves_rule12_and_returns(self):
        ops = [opinion("21", "Order on Motion to Dismiss")]
        wo = self.wo("21", "ORDER AND REASONS granting 20 Motion to Dismiss for Lack of Prosecution. Signed by Judge X on 1/1/2026.",
                     [{"doc": "20", "name": "Motion to Dismiss for Lack of Prosecution"}])
        outcomes = {}
        stats = self.reread(ops, outcomes, wo)
        self.assertEqual((ops[0]["r12"], ops[0]["merits"], ops[0]["r41"], stats["rule41"]), (0, 0, ["20"], 1))
        self.assertEqual(outcomes[f"{CASE}|21"]["outcome"], "granted")
        # Read again with a Rule 12 ground in the docket text: the Rule 12 flag comes back.
        wo[(CASE, "21")]["text"] = "ORDER AND REASONS granting 20 Motion to Dismiss for Failure to State a Claim. Signed by Judge X."
        wo[(CASE, "21")]["motions"] = [{"doc": "20", "name": "Motion to Dismiss for Failure to State a Claim"}]
        self.reread(ops, outcomes, wo, force=True)
        self.assertEqual((ops[0]["r12"], ops[0]["merits"], "r41" in ops[0]), (1, 1, False))

    def test_motion_numbers_that_stay_and_go(self):
        # a lone Rule 41 motion keeps its number (2:25-cv-01176 doc 27), without a Written Opinions Report link
        ops = [opinion("27", "Order on Motion to Dismiss")]
        texts = {(CASE, "27"): "IT IS ORDERED that Defendant's Motion to Dismiss for Lack of Prosecution (Rec. Doc. 25) is GRANTED. "
                               "The above-captioned matter is DISMISSED WITHOUT PREJUDICE for failure to prosecute."}
        outcomes = {f"{CASE}|27": {"case": CASE, "doc": "27", "outcome": "granted", "src": "govinfo_text", "at": "2026-11-14",
                                   "motion_doc": "2", "motion_filed": "2025-06-10"}}
        self.reread(ops, outcomes, {}, texts)
        row = outcomes[f"{CASE}|27"]
        self.assertEqual((row["outcome"], row["motion_doc"], "motion_filed" in row), ("granted", "25", False))
        # the number on file stays while the ruling decides that motion with the ruling's outcome, beside another
        ops = [opinion("34", "Order on Motion for Summary Judgment")]
        wo = self.wo("34", "ORDER AND REASONS: The Court GRANTS 31 defendants' motion for summary judgment and DENIES as moot 26 "
                           "defendants' motion to dismiss. Signed by Judge X.", [])
        outcomes = {f"{CASE}|34": {"case": CASE, "doc": "34", "outcome": "granted", "src": "docket_text", "at": "2026-06-02",
                                   "motion_doc": "31", "motion_filed": "2026-03-01"}}
        self.reread(ops, outcomes, wo)
        row = outcomes[f"{CASE}|34"]
        self.assertEqual((row["motion_doc"], row["motion_filed"]), ("31", "2026-03-01"))
        self.assertEqual(row["motions"], [["31", "granted"], ["26", "moot"]])

    def test_order_text_states_leave_to_amend(self):
        ops = [opinion("23", "Order on Motion to Dismiss")]
        wo = self.wo("23", "ORDER granting 22 Partial Motion to Dismiss. Signed by Judge X on 1/1/2026. (ab)",
                     [{"doc": "22", "name": "Partial Motion to Dismiss"}])
        texts = {(CASE, "23"): "IT IS ORDERED that the Partial Motion to Dismiss (R. Doc. 22) is GRANTED. Plaintiff may amend the "
                               "complaint within 21 days."}
        outcomes = {}
        self.reread(ops, outcomes, wo, texts)
        row = outcomes[f"{CASE}|23"]
        self.assertEqual((row["outcome"], row["src"], row["motion_doc"], row["rv"]),
                         ("granted_leave", "govinfo_text", "22", f"{motion_rulings.READER}wt"))


if __name__ == "__main__":
    unittest.main()
