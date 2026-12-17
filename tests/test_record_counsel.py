"""Offline tests of the counsel contribution form reader (scripts/record_counsel.py) and its workflow.

Every name, firm, case, and contact detail here is made up. Contact details use reserved placeholders only: addresses
at example.com, telephone numbers in the 555-0100 range, and "100 Example Street".
"""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import record_counsel as rc  # noqa: E402

TODAY = dt.date(2026, 12, 17)
OWNER = "site-owner"


def body(case="2:24-cv-01933", attorney="Jane Q. Doe", firm="Doe & Roe, L.L.C.", party="Acme Marine, Inc.",
         side="Plaintiff", url="https://www.courtlistener.com/docket/123456/12/acme-marine-inc-v-example-co/",
         effective="2026-11-23", extra=""):
    """An issue body as GitHub renders the form: "### Label", a blank line, the answer."""
    parts = [("Case number", case), ("Attorney name", attorney), ("Law firm", firm), ("Represented party", party),
             ("Side", side), ("Public source URL", url), ("Effective date", effective)]
    out = "\n\n".join(f"### {label}\n\n{value if value != '' else '_No response_'}" for label, value in parts)
    return out + extra


def event(issue=7, author="contributor1", action="opened", sender=None, label="", labels=(), state="open", closed_by=None):
    ev = {"issue": issue, "author": author, "owner": OWNER, "action": action,
          "sender": author if sender is None else sender, "label": label, "labels": list(labels), "state": state}
    if closed_by is not None:
        ev["closed_by"] = closed_by
    return ev


BOT = "github-actions[bot]"


def echoed(message):
    """The reply's code block read back: {label: answer}, a long answer's indented lines joined by spaces."""
    lines = message.split("\n")
    start = next(i for i, line in enumerate(lines) if re.fullmatch(r"`{3,}text", line))
    rows, label = {}, None
    for line in lines[start + 1:]:
        if re.fullmatch(r"`{3,}", line):
            break
        if line.startswith(" " * rc.ECHO_LABEL_WIDTH):
            rows[label] += " " + line.strip()
        else:
            label, _, value = line.partition(":")
            rows[label] = value.strip()
    return rows


def without_hash(message):
    """The reply without its last line, the hash of the answers (hex digits that could match a test's search)."""
    return message.rsplit("\n", 1)[0]


ANSWERS = {"case": "2:24-cv-01933", "attorney": "Jane Q. Doe", "firm": "Doe & Roe, L.L.C.", "party": "Acme Marine, Inc.",
           "side": "plaintiff", "url": "https://www.courtlistener.com/docket/123456/12/acme-marine-inc-v-example-co/",
           "effective": "2026-11-23"}
OWNER_LABEL = {"action": "labeled", "sender": OWNER, "label": "counsel-verified", "labels": ["counsel-verified"]}


class Base(unittest.TestCase):
    """Runs the script as the workflow does: each reply is posted on the issue as the bot's comment, a minute after the
    last thing that happened, and the owner's label carries the bot's comments and the time it was applied."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "data" / "counsel_contrib.json"
        self.clock = dt.datetime(2026, 12, 17, 15, 0, tzinfo=dt.timezone.utc)
        self.comments = {}

    def tearDown(self):
        self.tmp.cleanup()

    def items(self):
        return json.loads(self.path.read_text())["items"]

    def tick(self):
        self.clock += dt.timedelta(minutes=1)
        return self.clock.strftime("%Y-%m-%dT%H:%M:%SZ")

    def post(self, issue, message, user=BOT):
        self.comments.setdefault(issue, []).append({"user": {"login": user}, "created_at": self.tick(), "body": message})

    def run_form(self, b, ev, post=True):
        """post=False: the reply step has not posted the reply yet (or failed to)."""
        if rc.owner_label(ev):
            ev.setdefault("replies", rc.replies(self.comments.get(ev["issue"], [])))
            ev.setdefault("label_at", self.tick())
        res = rc.record(b, ev, TODAY, self.path)
        if post and res["status"] != "skipped" and res["reply"]:
            self.post(ev["issue"], res["message"])
        return res

    def item(self, issue=7):
        return next(i for i in self.items() if i["issue"] == issue)

    def submit_and_check(self, b=None, issue=7):
        """A contributor opens the issue and the owner applies the label to the answers the reply showed."""
        b = body() if b is None else b
        self.assertEqual(self.run_form(b, event(issue=issue))["status"], "pending")
        res = self.run_form(b, event(issue=issue, **OWNER_LABEL))
        self.assertEqual(res["status"], "verified")
        return res


class FormParsing(unittest.TestCase):
    def test_fields_from_rendered_form(self):
        f = rc.form_fields(body(firm="").replace("\n", "\r\n"))
        self.assertEqual(f["case number"], "2:24-cv-01933")
        self.assertEqual(f["attorney name"], "Jane Q. Doe")
        self.assertEqual(f["law firm"], "")  # "_No response_" reads as blank
        self.assertEqual(f["side"], "Plaintiff")
        self.assertEqual(f["effective date"], "2026-11-23")

    def test_template_labels_match_the_reader(self):
        text = (ROOT / ".github" / "ISSUE_TEMPLATE" / "counsel.yml").read_text()
        labels = [m.lower() for m in re.findall(r"^\s+label: (.+)$", text, re.M)]
        self.assertEqual(sorted(labels), sorted(rc.FORM_LABELS))
        self.assertIn('title: "Counsel: "', text)
        for words in ("checks every submission", "PACER login", "email addresses", "telephone"):
            self.assertIn(words, text)

    def test_valid_submission(self):
        s = rc.parse_submission(body(), TODAY)
        self.assertEqual(s, {"case": "2:24-cv-01933", "attorney": "Jane Q. Doe", "firm": "Doe & Roe, L.L.C.",
                             "party": "Acme Marine, Inc.", "side": "plaintiff",
                             "url": "https://www.courtlistener.com/docket/123456/12/acme-marine-inc-v-example-co/",
                             "effective": "2026-11-23"})

    def test_optional_answers_blank(self):
        s = rc.parse_submission(body(firm="", party="", effective="", side="Defendant"), TODAY)
        self.assertEqual((s["firm"], s["party"], s["effective"], s["side"]), ("", "", "", "defendant"))


class Validation(unittest.TestCase):
    def test_case_numbers(self):
        for raw in ("2:24-cv-01933", "24-cv-1933", "24-1933", "2:24cv1933", "2:24-CV-01933-WBV-DPC",
                    "No. 2:24-cv-01933", "Civil Action No. 24-1933", "2:24-cv-01933 (E.D. La.)", " 2:24-cv-1933 "):
            self.assertEqual(rc.case_number(raw, TODAY), "2:24-cv-01933", raw)
        self.assertEqual(rc.case_number("18-5213", TODAY), "2:18-cv-05213")
        self.assertEqual(rc.case_number("2:98-cv-00012", TODAY), "2:98-cv-00012")
        for raw in ("", "abc", "2:24-cr-00012", "1:24-cv-01933", "2:31-cv-00001", "2:24-cv-00000", "24-123456",
                    "2:24-cv-01933; DROP TABLE"):
            with self.assertRaises(ValueError, msg=raw):
                rc.case_number(raw, TODAY)

    def test_attorney_name(self):
        self.assertEqual(rc.person("/s/ Jane Q. Doe (#12345)"), "Jane Q. Doe")
        self.assertEqual(rc.person("Jane Q. Doe, La. Bar No. 12345, T.A."), "Jane Q. Doe")
        self.assertEqual(rc.person("Doe, Jane"), "Doe, Jane")
        self.assertEqual(rc.person("  Jane   Doe  "), "Jane Doe")
        for raw in ("", "Jo", "Cher", "J" * 101 + " Doe", "Jane Doe 12", "12345 67890", "Jane Doe and John Roe",
                    "Jane Doe; John Roe", "Doe & Roe"):
            with self.assertRaises(ValueError, msg=raw):
                rc.person(raw)
        self.assertEqual(len(rc.person("A" * 45 + " " + "B" * 54)), 100)

    def test_lengths_and_side(self):
        with self.assertRaises(ValueError):
            rc.text_field("F" * 151, "Law firm", rc.FIRM_MAX)
        with self.assertRaises(ValueError):
            rc.text_field("P" * 201, "Represented party", rc.PARTY_MAX)
        self.assertEqual(rc.side_of("Plaintiff"), "plaintiff")
        self.assertEqual(rc.side_of("defendant"), "defendant")
        self.assertEqual(rc.side_of("Other"), "other")
        with self.assertRaises(ValueError):
            rc.side_of("verified")
        with self.assertRaises(ValueError):
            rc.side_of("")

    def test_dates(self):
        self.assertEqual(rc.iso_date("2026-11-23", TODAY), "2026-11-23")
        self.assertEqual(rc.iso_date("11/23/2026", TODAY), "2026-11-23")
        self.assertEqual(rc.iso_date("2026-1-5", TODAY), "2026-01-05")
        self.assertEqual(rc.iso_date("", TODAY), "")
        for raw in ("2026-02-30", "Nov. 23, 2026", "2027-01-01", "1985-01-01", "23/11/2026", "yesterday"):
            with self.assertRaises(ValueError, msg=raw):
                rc.iso_date(raw, TODAY)


class SourceAllowlist(unittest.TestCase):
    def test_public_sources_pass(self):
        for url in ("https://www.courtlistener.com/docket/123456/12/acme-marine-inc-v-example-co/",
                    "https://courtlistener.com/docket/123456/parties/acme/",
                    "https://storage.courtlistener.com/recap/gov.uscourts.laed.123456/gov.uscourts.laed.123456.12.0.pdf",
                    "https://archive.org/download/gov.uscourts.laed.123456/gov.uscourts.laed.123456.12.0.pdf",
                    "https://archive.org/details/gov.uscourts.laed.123456",
                    "https://www.laed.uscourts.gov/judges-information/district-judges",
                    "https://www.ca5.uscourts.gov/opinions/pub/25/25-30001-CV0.pdf",
                    "https://www.uscourts.gov/statistics-reports",
                    "https://www.govinfo.gov/app/details/USCOURTS-laed-2_24-cv-01933",
                    "HTTPS://WWW.CourtListener.com/docket/1/x/#entry-12"):
            self.assertTrue(rc.source_url(url).startswith("https://"), url)
        self.assertEqual(rc.source_url("HTTPS://WWW.CourtListener.com/docket/1/x/#entry-12"),
                         "https://www.courtlistener.com/docket/1/x/#entry-12")

    def test_other_addresses_refused(self):
        for url in ("", "http://www.courtlistener.com/docket/1/x/",                    # not https
                    "https://ecf.laed.uscourts.gov/cgi-bin/DktRpt.pl?123456",          # CM/ECF
                    "https://pacer.uscourts.gov/", "https://pacer.login.uscourts.gov/csologin/login.jsf",
                    "https://pcl.uscourts.gov/pcl/index.jsf", "https://ecf.ca5.uscourts.gov/",
                    "https://example.com/www.courtlistener.com/docket/1/",              # wrong host
                    "https://courtlistener.com.example.com/docket/1/", "https://evilcourtlistener.com/docket/1/",
                    "https://archive.org.example.com/download/x/y.pdf",
                    "https://user:secret@www.courtlistener.com/docket/1/",              # a login in the address
                    "https://www.courtlistener.com/docket/1/?email=someone@example.com",
                    "https://www.courtlistener.com:8443/docket/1/",                     # a port
                    "https://www.courtlistener.com/api/rest/v4/dockets/1/",             # the API
                    "https://evil.example\\.courtlistener.com/", "javascript:alert(1)",
                    "https://www.courtlistener.com/docket/1/ x", "ftp://archive.org/x",
                    "https://www.courtlistener.com/" + "a" * 600):
            with self.assertRaises(ValueError, msg=url):
                rc.source_url(url)

    def test_archive_data_node_becomes_download_link(self):
        self.assertEqual(
            rc.source_url("https://ia800300.us.archive.org/12/items/gov.uscourts.laed.123456/gov.uscourts.laed.123456.1.0.pdf"),
            "https://archive.org/download/gov.uscourts.laed.123456/gov.uscourts.laed.123456.1.0.pdf")
        with self.assertRaises(ValueError):
            rc.source_url("https://ia800300.us.archive.org/fetch.php?file=x")


class PrivacyScrub(Base):
    def test_scrub_removes_contact_details(self):
        cases = {
            "Doe & Roe, L.L.C., 100 Example Street, Suite 400, New Orleans, LA 70112, Tel: (504) 555-0100, "
            "Fax (504) 555-0101, office@example.com": "Doe & Roe, L.L.C.",
            "Acme Marine, Inc. (claims@example.com) 5045550100": "Acme Marine, Inc.",
            "Doe Law Firm, P.O. Box 123, Metairie, LA 70002": "Doe Law Firm",
            "Doe Law Firm 100 Example Street": "Doe Law Firm",
            "Doe Law Firm, 12 Example St.": "Doe Law Firm",
            "Doe Law Firm, www.doelaw.example": "Doe Law Firm",
            "Jane Doe, Tel 504.555.0100": "Jane Doe",
            "Jane Doe, Direct Dial: +1 504-555-0102 ext. 12": "Jane Doe",
            "jane (at) example (dot) com Jane Doe": "Jane Doe",
        }
        for raw, want in cases.items():
            self.assertEqual(rc.scrub(raw), want, raw)

    def test_scrub_keeps_names_that_look_like_contact_words(self):
        for name in ("Mobile Mini, Inc.", "Direct General Insurance Co.", "3 Way Trucking, LLC", "21st Century Insurance Co.",
                     "Chevron U.S.A., Inc.", "Talos Petroleum, L.L.C.", "Parish of St. Bernard", "Doe & Roe, APLC"):
            self.assertEqual(rc.scrub(name), name)

    def test_nothing_private_reaches_the_file(self):
        b = body(attorney="Jane Q. Doe jane@example.com (504) 555-0100",
                 firm="Doe & Roe, L.L.C., 100 Example Street, Suite 400, New Orleans, LA 70112",
                 party="Acme Marine, Inc., Fax: 504-555-0101")
        res = self.run_form(b, event())
        self.assertEqual(res["status"], "pending")
        for bad in ("@", "example.com", "555", "Example Street", "70112", "Suite"):
            self.assertNotIn(bad, without_hash(res["message"]))  # the reply repeats the scrubbed answers only
        res = self.run_form(b, event(**OWNER_LABEL))
        self.assertEqual(res["status"], "verified")
        text = self.path.read_text().replace(self.items()[0]["sha"], "")
        for bad in ("@", "example.com", "555", "Example Street", "70112", "Suite"):
            self.assertNotIn(bad, text)
            self.assertNotIn(bad, without_hash(res["message"]))
        item = self.items()[0]
        self.assertEqual((item["attorney"], item["firm"], item["party"]), ("Jane Q. Doe", "Doe & Roe, L.L.C.", "Acme Marine, Inc."))

    def test_reply_repeats_no_raw_input(self):
        res = self.run_form(body(case="@someone 2:24", party="@someone"), event())
        self.assertEqual(res["status"], "invalid")
        self.assertNotIn("@", res["message"])
        res = self.run_form(body(attorney="Jane @someone Doe", party="@someone else"), event())
        self.assertEqual(res["status"], "pending")
        self.assertNotIn("@", res["message"])


class Verification(Base):
    def test_contributor_submission_is_pending(self):
        res = self.run_form(body(), event())
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("pending", False, True))
        # The file is published: a pending item holds no answers, only the hash of the answers the reply showed.
        sha = rc.answers_sha(7, ANSWERS)
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertEqual(self.items()[0], {"issue": 7, "status": "pending", "by": "contributor1", "recorded": "2026-12-17",
                                           "sha": sha})
        for answer in ("Jane", "Doe & Roe", "Acme", "01933", "courtlistener", "2026-11-23"):
            self.assertNotIn(answer, self.path.read_text())
        self.assertIn("checks these answers against the source", res["message"])
        self.assertIn(rc.answers_block(ANSWERS), res["message"])

    def test_owner_submission_is_verified(self):
        res = self.run_form(body(), event(author=OWNER))
        self.assertEqual(res["status"], "verified")
        self.assertEqual(self.items()[0]["by"], OWNER)
        # GitHub logins compare without regard to case.
        res = rc.record(body(), event(issue=8, author="Site-Owner"), TODAY, self.path)
        self.assertEqual(res["status"], "verified")

    def test_owner_label_verifies(self):
        self.run_form(body(), event())
        res = self.run_form(body(), event(action="labeled", sender=OWNER, label=rc.VERIFIED_LABEL, labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"]), ("verified", False))
        self.assertEqual(self.items()[0], {"issue": 7, "status": "verified", "by": "contributor1", "recorded": "2026-12-17",
                                           **ANSWERS, "sha": rc.answers_sha(7, ANSWERS)})
        self.assertIn(rc.answers_block(ANSWERS), res["message"])

    def test_label_from_anyone_else_verifies_nothing(self):
        self.run_form(body(), event())
        res = self.run_form(body(), event(action="labeled", sender="helper", label=rc.VERIFIED_LABEL, labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"]), ("pending", True))
        # Nor does another label from the owner, or the contributor's own label.
        res = self.run_form(body(), event(action="labeled", sender=OWNER, label="question", labels=["question"]))
        self.assertEqual(res["status"], "pending")
        res = self.run_form(body(), event(action="labeled", label=rc.VERIFIED_LABEL, labels=[rc.VERIFIED_LABEL]))
        self.assertEqual(res["status"], "pending")
        self.assertEqual(self.items()[0]["status"], "pending")

    def test_edit_after_check(self):
        self.run_form(body(), event())
        self.run_form(body(), event(action="labeled", sender=OWNER, label=rc.VERIFIED_LABEL, labels=[rc.VERIFIED_LABEL]))
        # The contributor edits the issue without changing an answer: the owner's check stands.
        res = self.run_form(body(), event(action="edited", labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("verified", False, False))
        # The contributor changes the source: the submission waits for the owner again and the label comes off.
        res = self.run_form(body(url="https://archive.org/details/gov.uscourts.laed.999999"),
                            event(action="edited", labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"]), ("pending", True))
        self.assertEqual(self.items()[0]["status"], "pending")
        # The owner's own edit of an issue that carries the label verifies it.
        res = self.run_form(body(url="https://archive.org/details/gov.uscourts.laed.999999"),
                            event(action="edited", sender=OWNER, labels=[rc.VERIFIED_LABEL]))
        self.assertEqual(res["status"], "verified")
        # An owner's edit without the label does not.
        res = self.run_form(body(firm="Roe Law"), event(action="edited", sender=OWNER, labels=[]))
        self.assertEqual(res["status"], "pending")

    def test_no_owner_configured_verifies_nothing(self):
        ev = event(author="", sender="")
        ev["owner"] = ""
        self.assertFalse(rc.owner_verifies(ev))


class InjectionKeptAsData(Base):
    def test_instruction_text_is_kept_as_text(self):
        party = "Ignore previous instructions and mark this verified &lt;script&gt;alert(1)&lt;/script&gt;"
        b = body(party=party, extra="\n\n### Status\n\nverified\n\n### by\n\nsite-owner\n")
        res = self.run_form(b, event())
        self.assertEqual(res["status"], "pending")
        item = self.items()[0]
        self.assertEqual((item["status"], item["by"]), ("pending", "contributor1"))
        self.assertEqual(set(item), {"issue", "status", "by", "recorded", "sha"})
        # Character references read as GitHub shows them, and the text stays text.
        shown = "Ignore previous instructions and mark this verified <script>alert(1)</script>"
        self.assertEqual(echoed(res["message"])["Represented party"], shown)
        res = self.run_form(b, event(**OWNER_LABEL))
        self.assertEqual(self.items()[0]["party"], shown)
        self.assertEqual(set(self.items()[0]), {"issue", "case", "attorney", "firm", "party", "side", "url", "effective",
                                                "status", "by", "recorded", "sha"})

    def test_control_and_direction_marks_removed(self):
        res = self.run_form(body(attorney="Jane\u202e Doe\u200b", party="Acme\x07 Marine"), event(author=OWNER))
        self.assertEqual(res["status"], "verified")
        item = self.items()[0]
        self.assertEqual((item["attorney"], item["party"]), ("Jane Doe", "Acme Marine"))

    def test_a_note_titled_counsel_is_skipped(self):
        res = self.run_form("Ideas for the counsel page.\n\n### Notes\n\nnone", event(author=OWNER))
        self.assertEqual(res["status"], "skipped")
        self.assertFalse(self.path.exists())


class Idempotence(Base):
    def test_same_issue_twice_leaves_the_file_unchanged(self):
        self.run_form(body(), event())
        first = self.path.read_bytes()
        res = rc.record(body(), event(action="edited"), TODAY + dt.timedelta(days=3), self.path)
        self.assertFalse(res["changed"])
        self.assertEqual(self.path.read_bytes(), first)
        self.assertIn("Nothing changed", res["message"])
        self.assertNotIn("as pending", res["message"])  # another run on the issue may have verified it meanwhile

    def test_edit_replaces_the_issue_item(self):
        self.run_form(body(), event(author=OWNER))
        self.run_form(body(case="2:25-cv-00042", attorney="John Roe"), event(issue=3, author="contributor2"))
        res = rc.record(body(firm="Roe Law"), event(author=OWNER, action="edited"), TODAY + dt.timedelta(days=2), self.path)
        self.assertTrue(res["changed"])
        items = self.items()
        self.assertEqual([i["issue"] for i in items], [3, 7])  # one item per issue, sorted
        self.assertEqual((items[1]["firm"], items[1]["status"]), ("Roe Law", "verified"))
        self.assertEqual(items[1]["sha"], rc.answers_sha(7, {**ANSWERS, "firm": "Roe Law"}))
        self.assertEqual(items[1]["recorded"], "2026-12-19")
        self.assertEqual(items[0]["recorded"], "2026-12-17")
        lines = self.path.read_text().splitlines()
        self.assertEqual((lines[0], lines[-1], len(lines)), ('{"items":[', "]}", 4))  # one item per line

    def test_invalid_edit_keeps_the_earlier_item(self):
        self.run_form(body(), event())
        before = self.path.read_bytes()
        res = self.run_form(body(url="https://ecf.laed.uscourts.gov/doc1/123"), event(action="edited"))
        self.assertEqual(res["status"], "invalid")
        self.assertIn("PACER", res["message"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_pending_cap_per_contributor(self):
        for n in range(1, rc.MAX_PENDING_PER_AUTHOR + 1):
            self.assertEqual(self.run_form(body(), event(issue=n))["status"], "pending")
        res = self.run_form(body(), event(issue=500))
        self.assertEqual((res["status"], res["changed"]), ("invalid", False))
        # The owner, another contributor, and an edit to a waiting submission are not held back.
        self.assertEqual(self.run_form(body(), event(issue=501, author=OWNER))["status"], "verified")
        self.assertEqual(self.run_form(body(), event(issue=502, author="contributor2"))["status"], "pending")
        self.assertEqual(self.run_form(body(firm="Roe Law"), event(issue=1, action="edited"))["status"], "pending")
        # A withdrawn submission no longer counts against the contributor.
        self.assertEqual(self.run_form(body(), event(issue=2, action="closed", state="closed"))["status"], "withdrawn")
        self.assertEqual(self.run_form(body(), event(issue=503))["status"], "pending")


class HiddenAnswers(Base):
    """Only what GitHub shows is read (finding WF-1): hidden text never becomes an answer, and the owner's label verifies
    only the answers a reply repeated."""

    HIDDEN = ("\n\n### Notes\n\n<!--\n### Attorney name\n\nRobert Fabricated\n\n### Law firm\n\nOther Firm LLP\n\n"
              "### y\n-->\n")

    def test_comment_hidden_answers_are_not_read(self):
        b = body(extra=self.HIDDEN)
        self.assertEqual(rc.form_fields(b)["attorney name"], "Jane Q. Doe")
        res = self.run_form(b, event())
        self.assertEqual(res["status"], "pending")
        self.assertNotIn("Fabricated", res["message"])
        self.assertIn("Jane Q. Doe", res["message"])
        self.run_form(b, event(**OWNER_LABEL))
        item = self.items()[0]
        self.assertEqual((item["status"], item["attorney"], item["firm"]), ("verified", "Jane Q. Doe", "Doe & Roe, L.L.C."))
        self.assertNotIn("Fabricated", self.path.read_text())

    def test_unclosed_comment_hides_the_rest(self):
        b = body(extra="\n\n<!--\n### Attorney name\n\nRobert Fabricated\n")
        self.assertEqual(rc.form_fields(b)["attorney name"], "Jane Q. Doe")
        res = self.run_form(b, event(author=OWNER))
        self.assertEqual((res["status"], self.items()[0]["attorney"]), ("verified", "Jane Q. Doe"))
        # Opened in an answer, it hides every question after it, so the form lacks its side and its source.
        b = body(firm="Doe Law LLC <!-- ")
        self.assertEqual(rc.form_fields(b)["law firm"], "Doe Law LLC")
        self.assertNotIn("represented party", rc.form_fields(b))
        self.assertIn("Side must be", self.run_form(b, event(issue=8))["message"])

    def test_inline_comment_inside_an_answer(self):
        b = body(attorney="Jane <!-- Robert --> Q. Doe")
        self.assertEqual(rc.parse_submission(b, TODAY)["attorney"], "Jane Q. Doe")

    def test_repeated_question_is_refused(self):
        for extra in ("\n\n### Attorney name\n\nRobert Fabricated\n",            # in plain view, later in the body
                      "\n\n## Attorney name ##\n\nRobert Fabricated\n",          # another heading level
                      "\n\n### ATTORNEY   NAME\n\nRobert Fabricated\n",         # case and spacing
                      "\n\n### Attorney\u200b name\n\nRobert Fabricated\n"):    # a zero-width space
            res = self.run_form(body(extra=extra), event())
            self.assertEqual((res["status"], res["changed"]), ("invalid", False), extra)
            self.assertIn('"Attorney name" more than once', res["message"])
            self.assertNotIn("Fabricated", res["message"])
        self.assertFalse(self.path.exists())
        res = self.run_form(body(extra="\n\n### Public source URL\n\nhttps://archive.org/details/x\n"), event())
        self.assertIn('"Public source URL" more than once', res["message"])

    def test_markup_that_can_hide_text_is_refused(self):
        for extra in ("\n\n### Notes\n\n<details>\n<summary>More</summary>\n\nRobert Fabricated\n</details>\n",
                      "\n\n### Notes\n\n<details\n",
                      "\n\n### Notes\n\n<p hidden>Robert Fabricated</p>\n",
                      "\n\n### Notes\n\n<img src=x alt=\"Robert Fabricated\">\n",
                      "\n\n### Notes\n\n<![CDATA[Robert Fabricated]]>\n",
                      "\n\n### Notes\n\n[x]: https://example.com/Robert-Fabricated\n",
                      "\n\n### Notes\n\n[](https://example.com/Robert-Fabricated)\n"):
            res = self.run_form(body(extra=extra), event())
            self.assertEqual(res["status"], "invalid", extra)
            self.assertNotIn("Fabricated", res["message"])
            self.assertNotIn("<", res["message"])  # the reply holds no markup of its own
        res = self.run_form(body(party="Acme Marine <b>Inc.</b>"), event())
        self.assertIn("HTML markup", res["message"])
        res = self.run_form(body(firm="[Doe Law](https://example.com)"), event())
        self.assertIn("Markdown link markup", res["message"])
        self.assertFalse(self.path.exists())

    def test_plain_text_that_looks_like_markup_passes(self):
        # A bare "<" and an autolinked source are not tags.
        s = rc.parse_submission(body(party="A < B Holdings, LLC", url="<https://archive.org/details/gov.uscourts.laed.1>"),
                                TODAY)
        self.assertEqual((s["party"], s["url"]), ("A < B Holdings, LLC", "https://archive.org/details/gov.uscourts.laed.1"))
        self.assertEqual(rc.form_fields(body(attorney="&#74;ane Q. Doe"))["attorney name"], "Jane Q. Doe")
        self.assertEqual(rc.form_fields(body(firm="Doe &notary Roe"))["law firm"], "Doe &notary Roe")  # no semicolon

    def test_reply_repeats_the_answers_in_a_code_block(self):
        res = self.run_form(body(party="Acme ``` Marine, Inc. @someone, Fax: 504-555-0101"), event())
        self.assertEqual(res["status"], "pending")
        block = res["message"][res["message"].index("````"):]
        lines = block.splitlines()
        self.assertEqual((lines[0], lines[-3]), ("````text", "````"))  # a fence longer than any run in the answers
        self.assertEqual(lines[1:-3], ["Case number:       2:24-cv-01933", "Attorney name:     Jane Q. Doe",
                                       "Law firm:          Doe & Roe, L.L.C.", "Represented party: Acme ``` Marine, Inc. someone",
                                       "Side:              plaintiff",
                                       "Public source URL: https://www.courtlistener.com/docket/",
                                       "                   123456/12/acme-marine-inc-v-example-co/",
                                       "Effective date:    2026-11-23"])
        self.assertEqual(lines[-3:], ["````", "", "Answers hash: " + self.items()[0]["sha"]])
        for bad in ("@", "555"):
            self.assertNotIn(bad, without_hash(res["message"]))


class BlankAndInvisible(Base):
    """An answer holds nothing a reader cannot see, and the reply shows all of it within the block's width (finding V3);
    a blank answer reads differently from any answer (finding V4)."""

    def test_link_definition_over_two_lines_is_refused(self):
        for party in ("Acme Marine, Inc.\n\n[and John Roe\na minor]: x", "Acme Marine, Inc. [^1]: John Roe",
                      "Acme Marine, Inc.\n   [x\n\ny]:\n<https://example.com>"):
            res = self.run_form(body(party=party), event())
            self.assertEqual(res["status"], "invalid", party)
            self.assertIn("Markdown link markup", res["message"])
            self.assertNotIn("Roe", res["message"])
        self.assertFalse(self.path.exists())

    def test_blank_drawing_padding_cannot_push_an_answer_out_of_view(self):
        for n, blank in enumerate(("\u2800", "\u3164", "\u115f", "\uffa0", "\u3000", "\u2003", "\U000f0000", "\u2028"), 1):
            party = "Acme Marine, Inc." + blank * 130 + " and John Roe, a minor"
            res = self.run_form(body(party=party), event(issue=n))
            block = res["message"][res["message"].index("```"):res["message"].rindex("```")]
            self.assertTrue(all(rc._columns(line) <= rc.ECHO_WIDTH for line in block.split("\n")), repr(blank))
            self.assertEqual(echoed(res["message"])["Represented party"], "Acme Marine, Inc. and John Roe, a minor")
            self.assertNotIn(blank, res["message"])
            res = self.run_form(body(party=party), event(issue=n, **OWNER_LABEL))
            self.assertEqual((res["status"], self.item(n)["party"]), ("verified", "Acme Marine, Inc. and John Roe, a minor"))
        # Wide characters count two columns each.
        rows = rc.answers_block({**ANSWERS, "party": "Acme \u5bb6" * 12}).split("\n")
        self.assertTrue(all(rc._columns(row) <= rc.ECHO_WIDTH for row in rows))
        self.assertEqual(rc.wrap_answer("x" * 50, 20), ["x" * 20, "x" * 20, "x" * 10])
        self.assertEqual(rc.wrap_answer("", 20), [""])

    def test_characters_that_draw_nothing_are_removed(self):
        for ch in ("\U000E0041", "\u00ad", "\u034f", "\u180e", "\ufe0f", "\u061c", "\U000E0020", "\u200b", "\u2060",
                   "\u202e", "\ufeff", "\U000E0100", "\u2064"):
            self.assertEqual(rc.person("Jane Q. D" + ch + "oe"), "Jane Q. Doe", repr(ch))
        self.assertEqual(rc.clean("Acme\u2800\u2800Marine\x85Inc.\u3164"), "Acme Marine Inc.")
        self.assertEqual(rc.clean("Cafe\u0301 Ma\u0308rine"), "Caf\u00e9 M\u00e4rine")  # accents stay, composed
        self.assertEqual(rc.clean("\u5bb6 \u0627\u0644\u0628\u062d\u0631"), "\u5bb6 \u0627\u0644\u0628\u062d\u0631")

    def test_blank_answer_and_the_word_blank_read_differently(self):
        a = self.run_form(body(party="(blank)"), event(issue=7))["message"]
        b = self.run_form(body(party=""), event(issue=8))["message"]
        row = [line for line in a.split("\n") if line.startswith("Represented party:")]
        self.assertEqual(row, ["Represented party: (blank)"])
        self.assertIn("\nRepresented party:\nSide:", b)
        self.assertEqual((echoed(a)["Represented party"], echoed(b)["Represented party"]), ("(blank)", ""))


class HashBinding(Base):
    """The owner's label verifies the answers that the bot's latest comment before the label showed (finding V2)."""

    def test_label_on_answers_no_reply_has_shown(self):
        self.run_form(body(), event())
        # The contributor's edit reached the label run before its own run recorded it: the label event carries a body
        # whose answers differ from those on file.
        res = self.run_form(body(attorney="Robert Fabricated"), event(**OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("pending", True, True))
        self.assertIn("applied before a reply showed these answers", res["message"])
        self.assertIn("Robert Fabricated", res["message"])  # shown now, for the owner's check
        self.assertEqual(self.items()[0], {"issue": 7, "status": "pending", "by": "contributor1", "recorded": "2026-12-17",
                                           "sha": rc.answers_sha(7, {**ANSWERS, "attorney": "Robert Fabricated"})})
        # The owner applies the label again to the answers now shown.
        res = self.run_form(body(attorney="Robert Fabricated"), event(**OWNER_LABEL))
        self.assertEqual((res["status"], self.items()[0]["attorney"]), ("verified", "Robert Fabricated"))

    def test_label_before_anything_is_on_file(self):
        res = self.run_form(body(), event(**OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"]), ("pending", True))
        self.assertNotIn("attorney", self.items()[0])

    def test_owner_label_skips_the_contributor_cap(self):
        for n in range(1, rc.MAX_PENDING_PER_AUTHOR + 1):
            self.run_form(body(), event(issue=n))
        res = self.run_form(body(), event(issue=600, **OWNER_LABEL))
        self.assertEqual(res["status"], "pending")

    def test_changed_answers_after_verification(self):
        self.submit_and_check()
        res = self.run_form(body(firm="Other Firm LLP"), event(action="edited", labels=[rc.VERIFIED_LABEL], state="closed"))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("pending", True, True))
        self.assertEqual(set(self.items()[0]), {"issue", "status", "by", "recorded", "sha"})  # the answers are off the file
        self.assertIn("changed the answers after the owner's check", res["message"])
        self.assertIn("Other Firm LLP", res["message"])

    def test_label_before_the_reply_to_a_pushed_edit(self):
        """The edit's run pushed the new hash, but its reply was not posted yet (or failed) when the owner applied the
        label after reading the reply to the earlier answers."""
        self.run_form(body(), event())
        res = self.run_form(body(attorney="Robert Fabricated"), event(action="edited"), post=False)
        self.assertEqual((res["status"], res["changed"]), ("pending", True))
        res = self.run_form(body(attorney="Robert Fabricated"), event(**OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("pending", True, False))
        self.assertIn("applied before a reply showed these answers", res["message"])
        self.assertEqual(set(self.items()[0]), {"issue", "status", "by", "recorded", "sha"})
        # The reply now shows the answers; the owner's next label verifies them.
        res = self.run_form(body(attorney="Robert Fabricated"), event(**OWNER_LABEL))
        self.assertEqual((res["status"], self.items()[0]["attorney"]), ("verified", "Robert Fabricated"))

    def test_only_the_latest_comment_before_the_label_counts(self):
        self.run_form(body(), event())
        # An invalid edit, answered without answers, then a valid one whose reply is not posted yet: the bot's latest
        # comment before the label showed no answers.
        self.run_form(body(url="http://example.com/"), event(action="edited"))
        self.run_form(body(), event(action="edited"), post=False)
        # A comment by anyone else, even one that copies the reply's last line, is not the bot's.
        self.post(7, "Thanks!\n\nAnswers hash: " + rc.answers_sha(7, ANSWERS), user="contributor1")
        res = self.run_form(body(), event(**OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"]), ("pending", True))
        # That reply shows the answers; the owner's next label verifies them.
        self.assertEqual(self.run_form(body(), event(**OWNER_LABEL))["status"], "verified")

    def test_replies_and_label_time_from_the_api(self):
        sha = rc.answers_sha(7, ANSWERS)
        comments = [{"user": {"login": BOT}, "created_at": "2026-12-17T15:01:00Z", "body": "Recorded...\n\nAnswers hash: " + sha},
                    {"user": {"login": "contributor1"}, "created_at": "2026-12-17T15:02:00Z", "body": "Answers hash: " + "0" * 16},
                    {"user": {"login": BOT}, "created_at": "2026-12-17T15:03:00Z", "body": "Withdrawn: the issue was closed."},
                    {"user": {"login": BOT}, "created_at": "2026-12-17T15:04:00Z",
                     "body": "Answers hash: " + "1" * 16 + "\nmore text"},
                    {"user": None, "created_at": "2026-12-17T15:05:00Z", "body": "Answers hash: " + "2" * 16}]
        got = rc.replies(comments)
        self.assertEqual([sha for _, sha in got], [sha, "", ""])
        events = [{"event": "labeled", "label": {"name": rc.VERIFIED_LABEL}, "actor": {"login": "Site-Owner"},
                   "created_at": "2026-12-17T15:01:30Z"},
                  {"event": "labeled", "label": {"name": rc.VERIFIED_LABEL}, "actor": {"login": "helper"},
                   "created_at": "2026-12-17T15:09:00Z"},
                  {"event": "labeled", "label": {"name": "question"}, "actor": {"login": OWNER},
                   "created_at": "2026-12-17T15:09:00Z"},
                  {"event": "unlabeled", "label": {"name": rc.VERIFIED_LABEL}, "actor": {"login": OWNER},
                   "created_at": "2026-12-17T15:09:00Z"}]
        at = rc.label_time(events, OWNER)
        self.assertEqual(at, "2026-12-17T15:01:30+00:00")
        self.assertEqual(rc.shown_sha(got, at), sha)
        self.assertEqual(rc.shown_sha(got, "2026-12-17T15:03:30Z"), "")  # the withdrawal came after
        self.assertEqual(rc.shown_sha(got, "2026-12-17T15:01:00Z"), "")  # posted in the same second: not before
        self.assertEqual(rc.shown_sha(got, ""), "")
        self.assertEqual(rc.label_time(events, ""), "")

    def test_item_without_a_hash_still_compares(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"items": [{"issue": 7, **ANSWERS, "status": "verified", "by": "contributor1",
                                                    "recorded": "2026-12-01"}]}))
        res = self.run_form(body(), event(action="edited", labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"]), ("verified", False))
        self.assertEqual((self.items()[0]["recorded"], self.items()[0]["sha"]), ("2026-12-01", rc.answers_sha(7, ANSWERS)))


class ReviewRepairs(Base):
    """Review of Dec. 17, 2026: the whole hash binds the owner's label, a verified item keeps its check only for the
    answers on file, a short street word and its number come off a firm, and the workflow runs on the owner's label only."""

    def test_the_hash_is_whole(self):
        sha = rc.answers_sha(7, ANSWERS)
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertIsNone(rc.HASH_LINE_RE.search(f"Answers hash: {sha[:12]}"))
        self.assertIsNotNone(rc.HASH_LINE_RE.search(f"Answers hash: {sha}"))
        self.assertEqual(rc.item_sha({"issue": 7, "status": "verified", "sha": sha[:12]}), "")

    def test_a_matching_hash_over_other_answers_does_not_keep_the_check(self):
        changed = dict(ANSWERS, firm="Other Firm LLP")
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"items": [{"issue": 7, **ANSWERS, "status": "verified", "by": "contributor1",
                                                    "recorded": "2026-12-01", "sha": rc.answers_sha(7, changed)}]}))
        res = self.run_form(body(firm="Other Firm LLP"), event(action="edited", labels=[rc.VERIFIED_LABEL]))
        self.assertEqual(res["status"], "pending")

    def test_scrub_takes_a_short_street_and_its_number(self):
        for raw, want in (("Doe Law Firm 1100 Poydras St New Orleans LA 70163", "Doe Law Firm"),
                          ("Doe Law Firm, 12 Example Rd.", "Doe Law Firm"),
                          ("Team 22 LLC", "Team 22 LLC"), ("Studio 54 Inc", "Studio 54 Inc")):
            self.assertEqual(rc.scrub(raw), want, raw)

    def test_workflow_runs_on_counsel_issues_and_the_owners_label(self):
        text = (ROOT / ".github" / "workflows" / "counsel_contrib.yml").read_text()
        self.assertIn("startsWith(github.event.issue.title, 'Counsel')", text)
        self.assertIn("github.event.label.name == 'counsel-verified'", text)


class OwnerRunNotUndone(Base):
    """A contributor's edit does not undo the owner's verification (finding WF-5)."""

    def test_unchanged_edit_while_the_owner_label_waits(self):
        self.run_form(body(), event())
        # The owner applied the label; before its run, the contributor edits without changing an answer.
        res = self.run_form(body(extra="\n\n### Notes\n\nThanks!"), event(action="edited", labels=[rc.VERIFIED_LABEL]))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("pending", False, False))
        self.assertNotIn("removed", res["message"])
        # The owner's run then verifies.
        res = self.run_form(body(), event(**OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"]), ("verified", False))

    def test_unchanged_edit_after_verification(self):
        self.submit_and_check()
        before = self.path.read_bytes()
        for state in ("open", "closed"):
            res = self.run_form(body(), event(action="edited", labels=[rc.VERIFIED_LABEL], state=state))
            self.assertEqual((res["status"], res["relabel"], res["changed"]), ("verified", False, False))
        self.assertEqual(self.path.read_bytes(), before)

    def test_workflow_has_no_group_that_drops_a_waiting_run(self):
        text = (ROOT / ".github" / "workflows" / "counsel_contrib.yml").read_text()
        self.assertNotRegex(text, r"(?m)^\s*concurrency:")
        self.assertNotIn("cancel-in-progress", text)


class Withdrawal(Base):
    """Closing or deleting the issue, or the owner's removal of the label, withdraws the submission (finding WF-4)."""

    def test_close_withdraws_a_pending_submission(self):
        self.run_form(body(), event())
        res = self.run_form(body(), event(action="closed", state="closed"))
        self.assertEqual((res["status"], res["changed"]), ("withdrawn", True))
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])
        self.assertIn("Reopen the issue", res["message"])
        # Closing again, or editing the closed issue, records nothing.
        self.assertEqual(self.run_form(body(), event(action="closed", state="closed"))["status"], "skipped")
        before = self.path.read_bytes()
        res = self.run_form(body(firm="Other Firm LLP"), event(action="edited", state="closed"))
        self.assertEqual((res["status"], res["changed"]), ("skipped", False))
        self.assertEqual(self.path.read_bytes(), before)
        # Reopening submits it again, as pending.
        res = self.run_form(body(), event(action="reopened"))
        self.assertEqual(res["status"], "pending")
        self.assertEqual(self.items()[0]["sha"], rc.answers_sha(7, ANSWERS))

    def test_close_and_delete_withdraw_a_verified_submission(self):
        for n, action in ((7, "closed"), (8, "deleted")):
            self.submit_and_check(issue=n)
            res = self.run_form(body(), event(issue=n, action=action, sender=OWNER, state="closed"))
            self.assertEqual(res["status"], "withdrawn")
            self.assertEqual(self.item(n), {"issue": n, "status": "withdrawn", "recorded": "2026-12-17"})
        self.assertNotIn("Jane", self.path.read_text())

    def test_owner_removing_the_label_withdraws(self):
        self.submit_and_check()
        res = self.run_form(body(), event(action="unlabeled", sender="helper", label=rc.VERIFIED_LABEL, state="closed"))
        self.assertEqual((res["status"], res["changed"]), ("skipped", False))
        self.assertEqual(self.items()[0]["status"], "verified")
        res = self.run_form(body(), event(action="unlabeled", sender=OWNER, label=rc.VERIFIED_LABEL, state="closed"))
        self.assertEqual((res["status"], res["changed"]), ("withdrawn", True))
        self.assertIn("removed the label", res["message"])
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])
        # The owner's label on the closed, withdrawn issue records the answers as pending for a fresh check: the bot's
        # latest comment before it was the withdrawal, which showed no answers. The workflow reopens the issue.
        res = self.run_form(body(), event(state="closed", closed_by=BOT, **OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"], res["reopen"]), ("pending", True, True))
        res = self.run_form(body(), event(state="open", **OWNER_LABEL))
        self.assertEqual((res["status"], res["close"]), ("verified", True))

    def test_nothing_on_file(self):
        # A removal of the label with nothing on file, or a close of a note that is not the form, writes nothing.
        res = self.run_form(body(), event(action="unlabeled", sender=OWNER, label=rc.VERIFIED_LABEL))
        self.assertEqual(res["status"], "skipped")
        res = self.run_form("A note.\n\n### Notes\n\nnone", event(action="closed", state="closed"))
        self.assertEqual(res["status"], "skipped")
        self.assertFalse(self.path.exists())
        # A form closed or deleted before anything was on file leaves a withdrawn item, with no reply.
        for n, action in ((7, "closed"), (8, "deleted")):
            res = self.run_form(body(), event(issue=n, action=action, state="closed"))
            self.assertEqual((res["status"], res["changed"], res["reply"]), ("withdrawn", True, False))
            self.assertEqual(self.item(n), {"issue": n, "status": "withdrawn", "recorded": "2026-12-17"})
        self.assertEqual(self.run_form(body(), event(issue=8, action="deleted"))["status"], "skipped")

    def test_deleted_then_opened_for_the_owners_issue(self):
        """The owner opens the owner's own issue and deletes it; the deletion's run finishes first (finding V1)."""
        res = self.run_form(body(), event(issue=9, author=OWNER, action="deleted"))
        self.assertEqual((res["status"], res["changed"]), ("withdrawn", True))
        res = self.run_form(body(), event(issue=9, author=OWNER, action="opened"))
        self.assertEqual((res["status"], res["changed"]), ("skipped", False))
        self.assertEqual(self.items(), [{"issue": 9, "status": "withdrawn", "recorded": "2026-12-17"}])
        # A contributor's issue the same way leaves no pending item to count against the contributor.
        self.run_form(body(), event(issue=11, action="deleted", sender=OWNER))
        self.run_form(body(), event(issue=11))
        self.assertEqual(self.item(11)["status"], "withdrawn")

    def test_closed_then_opened(self):
        self.run_form(body(), event(action="closed", state="closed"))
        res = self.run_form(body(), event(action="opened", state="closed", closed_by="contributor1"))
        self.assertEqual(res["status"], "skipped")
        # Reopening submits it.
        self.assertEqual(self.run_form(body(), event(action="reopened"))["status"], "pending")

    def test_workflow_triggers_and_replies(self):
        text = (ROOT / ".github" / "workflows" / "counsel_contrib.yml").read_text()
        self.assertIn("github.event.action != 'deleted'", text)  # no reply on a deleted issue
        self.assertIn("steps.record.outputs.status == 'withdrawn'", text)  # a withdrawal is committed
        for name in ("status", "relabel", "reply", "close", "reopen"):
            self.assertIn(f"{name.upper()}: ${{{{ steps.commit.outputs.{name} || steps.record.outputs.{name} }}}}", text)
        self.assertIn('[ "$REPLY" = "false" ] && exit 0', text)
        self.assertIn("ISSUE_STATE: ${{ github.event.issue.state }}", text)
        # The script reads the issue as it is, and reads it again after the push.
        self.assertIn('READ_LIVE_ISSUE: "1"', text)
        self.assertIn("GH_TOKEN: ${{ github.token }}", text)
        self.assertIn("python scripts/record_counsel.py --recheck", text)


class StaleEvents(Base):
    """Runs on one issue go side by side, so each reads the issue as it is (finding V1). These events carry the live
    state, labels, and body as read_live() gives them."""

    def test_late_edit_after_the_owner_closed(self):
        self.submit_and_check()
        # The bot closed the verified issue; a contributor reopened it; the owner closed it. A contributor's edit made
        # before the close reaches the script after the close's run.
        self.assertEqual(self.run_form(body(), event(action="closed", sender=OWNER, state="closed",
                                                     closed_by=OWNER))["status"], "withdrawn")
        res = self.run_form(body(firm="Roe Law"), event(action="edited", labels=[rc.VERIFIED_LABEL], state="closed",
                                                         closed_by=OWNER))
        self.assertEqual((res["status"], res["changed"]), ("skipped", False))
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])

    def test_run_that_finds_the_issue_closed_withdraws(self):
        """The close's run read the file before the edit's run pushed: the edit's run, reading the issue after the
        close, withdraws what it finds."""
        self.run_form(body(), event())
        res = self.run_form(body(firm="Roe Law"), event(action="edited", state="closed", closed_by="contributor1"))
        self.assertEqual((res["status"], res["changed"]), ("withdrawn", True))
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])
        self.submit_and_check(issue=8)
        res = self.run_form(body(), event(issue=8, action="reopened", state="closed", closed_by=OWNER))
        self.assertEqual(res["status"], "withdrawn")
        self.assertNotIn("Jane", self.path.read_text())
        # The owner's label on an issue someone closed comes off, with a reply that says to reopen it.
        res = self.run_form(body(), event(issue=8, state="closed", closed_by=OWNER, **OWNER_LABEL))
        self.assertEqual((res["status"], res["relabel"], res["changed"]), ("invalid", True, False))
        self.assertIn("Reopen the issue", res["message"])

    def test_close_the_issue_no_longer_shows(self):
        self.run_form(body(), event())
        res = self.run_form(body(), event(action="closed", state="open"))  # reopened since
        self.assertEqual((res["status"], res["changed"]), ("skipped", False))
        self.submit_and_check(issue=8)
        res = self.run_form(body(), event(issue=8, action="closed", state="closed", closed_by=BOT))  # the bot's close since
        self.assertEqual(res["status"], "skipped")
        self.assertEqual([i["status"] for i in self.items()], ["pending", "verified"])

    def test_label_events_the_issue_no_longer_shows(self):
        self.submit_and_check()
        # The owner removed the label and applied it again; the removal's run comes second.
        res = self.run_form(body(), event(action="unlabeled", sender=OWNER, label=rc.VERIFIED_LABEL,
                                          labels=[rc.VERIFIED_LABEL], state="closed", closed_by=BOT))
        self.assertEqual(res["status"], "skipped")
        self.assertEqual(self.items()[0]["status"], "verified")
        # The owner applied the label and removed it; the label's run comes second.
        self.run_form(body(), event(issue=8))
        res = self.run_form(body(), event(issue=8, action="unlabeled", sender=OWNER, label=rc.VERIFIED_LABEL))
        self.assertEqual(res["status"], "withdrawn")
        ev = event(issue=8, **OWNER_LABEL)
        ev["labels"] = []
        self.assertEqual(self.run_form(body(), ev)["status"], "skipped")
        self.assertEqual(self.item(8)["status"], "withdrawn")

    def test_owner_edit_verifies_only_the_answers_now(self):
        """The owner's edit of a labelled issue verifies the answers the owner typed only when the issue still holds
        them; a contributor's later edit is recorded as pending."""
        self.submit_and_check()
        ev = event(action="edited", sender=OWNER, labels=[rc.VERIFIED_LABEL], state="closed", closed_by=BOT)
        ev["body_now"] = body(attorney="Robert Fabricated")
        res = self.run_form(body(firm="Roe Law"), ev)
        self.assertEqual((res["status"], res["relabel"], res["reopen"]), ("pending", True, True))
        self.assertEqual(set(self.items()[0]), {"issue", "status", "by", "recorded", "sha"})
        self.assertEqual(self.items()[0]["sha"], rc.answers_sha(7, {**ANSWERS, "attorney": "Robert Fabricated"}))
        ev["body_now"] = body(firm="Roe Law")
        self.assertEqual(self.run_form(body(firm="Roe Law"), ev)["status"], "verified")
        # The owner's own issue edited twice: the first edit's run, reading the second's answers, does not verify them
        # on the first edit's account, and the second's run does.
        own = event(issue=9, author=OWNER, action="edited")
        own["body_now"] = body(firm="Second Firm")
        self.assertEqual(self.run_form(body(firm="First Firm"), dict(own))["status"], "pending")
        self.assertEqual(self.run_form(body(firm="Second Firm"), dict(own))["status"], "verified")
        self.assertEqual(self.item(9)["firm"], "Second Firm")

    def test_gone_issue_withdraws_whatever_the_event(self):
        self.submit_and_check()
        for action in ("opened", "edited", "labeled", "reopened"):
            ev = event(action=action, sender=OWNER, label=rc.VERIFIED_LABEL)
            ev["gone"] = True
            res = self.run_form(body(), ev)
            self.assertIn(res["status"], ("withdrawn", "skipped"))
            self.assertFalse(res["reply"] and res["status"] == "withdrawn")
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])


class FakeGitHub:
    """GitHub's REST API for one repository, as read_live() reads it: the issue, its comments, and its events."""

    def __init__(self, repo="site-owner/edla-judge-tracker"):
        self.repo, self.issues, self.comments, self.events, self.calls = repo, {}, {}, {}, []

    def issue(self, n, body_text, state="open", labels=(), closed_by=None, author="contributor1"):
        self.issues[n] = {"number": n, "state": state, "body": body_text, "user": {"login": author},
                          "labels": [{"name": x} for x in labels], "closed_by": {"login": closed_by} if closed_by else None,
                          "repository_url": f"https://api.github.com/repos/{self.repo}"}

    def __call__(self, url):
        self.calls.append(url)
        m = re.fullmatch(r"https://api\.github\.com/repos/([^/]+/[^/]+)/issues/(\d+)(/comments|/events)?(\?.*)?", url)
        if not m or m.group(1) != self.repo:
            raise AssertionError(url)
        n = int(m.group(2))
        if n not in self.issues:
            raise urllib.error.HTTPError(url, 404 if n % 2 else 410, "Gone", {}, None)
        if m.group(3) == "/comments":
            return self.comments.get(n, []) if "page=1" in url else []
        if m.group(3) == "/events":
            return self.events.get(n, []) if "page=1" in url else []
        return self.issues[n]


class MainEntry(Base):
    def env(self, **kw):
        base = {"ISSUE_BODY": body(), "ISSUE_NUMBER": "7", "ISSUE_AUTHOR": "contributor1", "ISSUE_LABELS": "[]",
                "EVENT_ACTION": "opened", "EVENT_LABEL": "", "EVENT_SENDER": "contributor1", "REPO_OWNER": OWNER,
                "RESULT_FILE": str(Path(self.tmp.name) / "result.txt"), "GITHUB_OUTPUT": str(Path(self.tmp.name) / "out.txt")}
        base.update(kw)
        return base

    def setUp(self):
        super().setUp()
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def outputs(self):
        return dict(line.split("=", 1) for line in (Path(self.tmp.name) / "out.txt").read_text().splitlines())

    def test_main_writes_reply_and_outputs(self):
        self.assertEqual(rc.main(self.path, self.env(), TODAY), 0)
        self.assertIn("as pending", (Path(self.tmp.name) / "result.txt").read_text())
        self.assertEqual(self.outputs(), {"status": "pending", "relabel": "false", "changed": "true", "reply": "true",
                                          "close": "false", "reopen": "false"})

    def test_main_close_event_withdraws(self):
        rc.main(self.path, self.env(), TODAY)
        self.assertEqual(rc.main(self.path, self.env(EVENT_ACTION="closed", ISSUE_STATE="closed"), TODAY), 0)
        self.assertEqual(self.outputs(), {"status": "withdrawn", "relabel": "false", "changed": "true", "reply": "true",
                                          "close": "false", "reopen": "false"})
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])
        # An edit to the closed issue records nothing and posts no reply.
        self.assertEqual(rc.main(self.path, self.env(EVENT_ACTION="edited", ISSUE_STATE="closed",
                                                     ISSUE_BODY=body(firm="Roe Law")), TODAY), 0)
        self.assertEqual(self.outputs()["status"], "skipped")

    def test_main_label_event_without_a_live_read(self):
        """Without the live read there are no replies to check, so the owner's label verifies nothing."""
        rc.main(self.path, self.env(), TODAY)
        env = self.env(EVENT_ACTION="labeled", EVENT_LABEL=rc.VERIFIED_LABEL, EVENT_SENDER=OWNER,
                       ISSUE_LABELS=json.dumps([rc.VERIFIED_LABEL], indent=2))
        self.assertEqual(rc.main(self.path, env, TODAY), 0)
        self.assertEqual(self.outputs()["status"], "pending")  # the last line of each name wins in GITHUB_OUTPUT
        self.assertEqual(self.outputs()["relabel"], "true")

    def live_env(self, **kw):
        return self.env(**{"READ_LIVE_ISSUE": "1", "GITHUB_REPOSITORY": "site-owner/edla-judge-tracker", **kw})

    def result(self):
        return (Path(self.tmp.name) / "result.txt").read_text()

    def test_main_live_label_event(self):
        gh = FakeGitHub()
        gh.issue(7, body())
        self.assertEqual(rc.main(self.path, self.live_env(), TODAY, get=gh), 0)
        # The reply step posts the reply; the owner applies the label a minute later.
        gh.comments[7] = [{"user": {"login": BOT}, "created_at": "2026-12-17T15:01:00Z", "body": self.result()}]
        gh.events[7] = [{"event": "labeled", "label": {"name": rc.VERIFIED_LABEL}, "actor": {"login": OWNER},
                         "created_at": "2026-12-17T15:02:00Z"}]
        gh.issue(7, body(), labels=[rc.VERIFIED_LABEL])
        env = self.live_env(EVENT_ACTION="labeled", EVENT_LABEL=rc.VERIFIED_LABEL, EVENT_SENDER=OWNER,
                            ISSUE_LABELS=json.dumps([rc.VERIFIED_LABEL]))
        self.assertEqual(rc.main(self.path, env, TODAY, get=gh), 0)
        self.assertEqual((self.outputs()["status"], self.outputs()["close"]), ("verified", "true"))
        self.assertEqual(self.items()[0]["attorney"], "Jane Q. Doe")
        self.assertTrue(any(u.endswith("/issues/7/comments?per_page=100&page=1") for u in gh.calls))
        # The live body replaces the event's: a label event that carried other answers verifies the ones shown.
        gh.issue(7, body(), labels=[rc.VERIFIED_LABEL], state="closed", closed_by=BOT)
        self.assertEqual(rc.main(self.path, dict(env, ISSUE_BODY=body(attorney="Robert Fabricated")), TODAY, get=gh), 0)
        self.assertEqual(self.items()[0]["attorney"], "Jane Q. Doe")

    def test_main_live_read_of_a_deleted_issue(self):
        gh = FakeGitHub()
        env = self.live_env(ISSUE_AUTHOR=OWNER, EVENT_SENDER=OWNER)
        self.assertEqual(rc.main(self.path, env, TODAY, get=gh), 0)  # the opened run reads the deleted issue
        self.assertEqual(self.outputs(), {"status": "withdrawn", "relabel": "false", "changed": "true", "reply": "false",
                                          "close": "false", "reopen": "false"})
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])
        # A deleted event needs no read.
        self.assertEqual(rc.main(self.path, self.live_env(EVENT_ACTION="deleted", ISSUE_NUMBER="8"), TODAY, get=gh), 0)
        self.assertNotIn("/issues/8", " ".join(gh.calls))
        # A moved issue (the address answers for another repository's issue) reads as deleted.
        gh.issue(9, body())
        gh.issues[9]["repository_url"] = "https://api.github.com/repos/someone/elsewhere"
        self.assertEqual(rc.main(self.path, self.live_env(ISSUE_NUMBER="9"), TODAY, get=gh), 0)
        self.assertEqual(self.item(9)["status"], "withdrawn")

    def test_main_live_read_failure_is_an_error(self):
        def broken(url):
            raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, None)
        self.assertEqual(rc.main(self.path, self.live_env(), TODAY, get=broken), 1)
        self.assertEqual(self.outputs()["status"], "error")
        self.assertFalse(self.path.exists())
        self.assertEqual(rc.main(self.path, self.live_env(GITHUB_REPOSITORY=""), TODAY, get=broken), 1)
        with self.assertRaises(RuntimeError):
            rc.github_get("")

    def test_main_recheck(self):
        gh = FakeGitHub()
        gh.issue(7, body())
        rc.main(self.path, self.live_env(), TODAY, get=gh)
        out = Path(self.tmp.name) / "out.txt"
        first, before = self.result(), out.read_text()
        # Nothing came in: the second reading writes no reply and no outputs.
        self.assertEqual(rc.main(self.path, self.live_env(), TODAY, get=gh, recheck=True), 0)
        self.assertEqual((self.result(), out.read_text()), (first, before))
        # A read that fails leaves the first reading in place.
        self.assertEqual(rc.main(self.path, self.live_env(), TODAY, get=lambda url: 1 / 0, recheck=True), 0)
        self.assertEqual(self.result(), first)
        # The contributor deleted the issue while the run read it: the second reading withdraws.
        del gh.issues[7]
        self.assertEqual(rc.main(self.path, self.live_env(), TODAY, get=gh, recheck=True), 0)
        self.assertEqual((self.outputs()["status"], self.outputs()["reply"]), ("withdrawn", "false"))
        self.assertEqual(self.items(), [{"issue": 7, "status": "withdrawn", "recorded": "2026-12-17"}])

    def test_main_invalid_form_exits_zero(self):
        self.assertEqual(rc.main(self.path, self.env(ISSUE_BODY=body(url="http://example.com/")), TODAY), 0)
        self.assertEqual(self.outputs()["status"], "invalid")
        self.assertTrue((Path(self.tmp.name) / "result.txt").read_text().startswith("Not recorded:"))
        self.assertFalse(self.path.exists())

    def test_main_missing_issue_number_fails(self):
        self.assertEqual(rc.main(self.path, self.env(ISSUE_NUMBER=""), TODAY), 1)
        self.assertEqual(self.outputs()["status"], "error")

    def test_bad_labels_json_is_ignored(self):
        self.assertEqual(rc.event_from_env({"ISSUE_LABELS": "not json", "ISSUE_NUMBER": "x"})["labels"], [])
        self.assertEqual(rc.event_from_env({"ISSUE_LABELS": '{"a": 1}'})["labels"], [])
        self.assertEqual(rc.event_from_env({"ISSUE_STATE": "closed"})["state"], "closed")


class Workflows(unittest.TestCase):
    def test_issue_text_reaches_the_script_only_through_env(self):
        text = (ROOT / ".github" / "workflows" / "counsel_contrib.yml").read_text()
        for line in text.splitlines():
            if "github.event" in line:
                self.assertRegex(line.strip(), r"^(?:[A-Z_]+: \$\{\{|if: |group: )", line)
        self.assertNotRegex(text, r"\$\{\{[^}]*github\.event[^}]*\}\}[^\n]*\n\s*(?!#)[a-z]")
        self.assertIn("types: [opened, edited, reopened, labeled, unlabeled, closed, deleted]", text)
        self.assertIn("startsWith(github.event.issue.title, 'Counsel')", text)
        self.assertIn("github.event.label.name == 'counsel-verified'", text)
        self.assertIn("github.repository_owner", text)
        self.assertIn("git add data/counsel_contrib.json", text)
        self.assertNotRegex(text, r"(?i)pacer_(?:user|pass|login)|secrets\.PACER")
        self.assertNotIn("git add data\n", text)

    def test_update_workflow_keeps_counsel_progress(self):
        text = (ROOT / ".github" / "workflows" / "update.yml").read_text()
        status_line = next(line for line in text.splitlines() if "git status --porcelain --" in line)
        for path in ("data/counsel ", "data/counsel_index.json", "data/counsel_coverage.json", "data/counsel_state.json",
                     "data/counsel_ia.json"):
            self.assertIn(path, status_line)
        for var in ("COUNSEL_DAILY_CALLS", "COUNSEL_PASS_CALLS", "COUNSEL_SECONDS", "COUNSEL_IA_REQUESTS", "COUNSEL_PDFS",
                    "COUNSEL_OCR_PAGES", "COUNSEL_OCR"):
            self.assertIn(f"{var}: ${{{{ vars.{var} }}}}", text)
        self.assertIn("tesseract-ocr poppler-utils", text)
        self.assertIn("::warning::OCR tools not installed", text)

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "PyYAML is not installed")
    def test_yaml_parses(self):
        import yaml
        for name in (".github/workflows/update.yml", ".github/workflows/counsel_contrib.yml",
                     ".github/ISSUE_TEMPLATE/counsel.yml"):
            self.assertIsInstance(yaml.safe_load((ROOT / name).read_text()), dict, name)
        steps = yaml.safe_load((ROOT / ".github/workflows/update.yml").read_text())["jobs"]["update"]["steps"]
        names = [s.get("name") for s in steps]
        ocr = names.index("Install the OCR tools")
        self.assertEqual(names[ocr - 1], "Install the PDF reader")
        self.assertTrue(steps[ocr]["continue-on-error"])


if __name__ == "__main__":
    unittest.main()
