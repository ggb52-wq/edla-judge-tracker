"""Offline tests of the MDL Contacts reader, with fixtures cut from the court's pages as served on Dec. 17, 2026.

The fixtures keep the page structure and the attorneys' names and firms. Every email address, phone and fax number,
street address, and chambers staff name was removed. Made-up placeholders stand in where a test must show something
is dropped: contact lines in one Taxotere record and one Oil Spill record (counsel@example.com, (504) 555-0100,
100 Example Street), fictional chambers staff ("Pat Example"), and the people on the Oil Spill claims-administrator
and LexisNexis tabs ("Casey Placeholder", "Sam Placeholder"). One firm in the Oil Spill fixture is escaped twice
("Katz &amp;amp; Cotlar"), as the court's pages sometimes are; one firm line in the Taxotere fixture ends in a
made-up building ("Example Tower 100").
"""
import contextlib
import datetime as dt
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
import counsel_mdl as cm  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "counsel"
NOW = dt.datetime(2026, 12, 17, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PHONE_RE = re.compile(r"\(?\b\d{3}\)?[\s.\-]*\d{3}[\s.\-]+\d{4}\b")


def page(name: str) -> str:
    return (FIX / f"mdl_{name}.html").read_text(encoding="utf-8")


def roster(parsed: dict) -> dict:
    """{name: (role, firm, tag, client)} for the first group naming each attorney."""
    out = {}
    for t in parsed["tabs"]:
        for a in t["attorneys"]:
            out.setdefault(a["name"], (t["role"], a["firm"], a["tag"], a["client"]))
    return out


def tabs_html(*tabs) -> str:
    """A Contacts page in the court's quicktabs markup with the given (label, body) tabs."""
    labels = "".join(f'<li><a href="?qt=1" id="quicktabs-tab-view__MDL__page_9-{i}">{label}</a></li>'
                     for i, (label, _) in enumerate(tabs))
    pages = "".join(f'<div  id="quicktabs-tabpage-view__MDL__page_9-{i}" class="quicktabs-tabpage">{body}</div>'
                    for i, (_, body) in enumerate(tabs))
    return (f'<html><body><h1 id="page-title">Contacts for<BR>MDL - 9999 Example Litigation</h1>'
            f'<ul class="quicktabs-tabs">{labels}</ul><div class="quicktabs_main">{pages}</div>'
            f'<aside><a href="#">Contacts</a></aside></body></html>')


class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tax = cm.parse_contacts(page("taxotere"), "taxotere")
        cls.oil = cm.parse_contacts(page("oilspill"), "oilspill")
        cls.eye = cm.parse_contacts(page("taxotere_eye"), "taxotere-eye")

    def test_taxotere_attorneys_and_firms(self):
        r = roster(self.tax)
        self.assertEqual(r["Dawn Barrios"], ("Plaintiffs’ Liaison Counsel", "Barrios, Kingsdorf & Casteix, LLP", None, None))
        self.assertEqual(r["Palmer Lambert"][1], "Gainsburgh Benjamin David Meunier & Warshauer, LLC")
        self.assertEqual(r["Douglas J. Moore"][:2], ("Defendants’ Liaison Counsel", "Irwin Fritchie Urquhart & Moore LLC"))
        self.assertEqual(r["John F. Olinde"][1], "Chaffe McCall, LLP")
        self.assertEqual(r["Lawrence J. Centola, III"][1], "Martzell, Bickford, & Centola")
        self.assertEqual(r["David F. Miceli"][1], "Simmons Hanly Conroy")  # a firm with no LLP or & still counts
        steering = next(t for t in self.tax["tabs"] if t["role"] == "Plaintiffs’ Steering Committee")
        self.assertEqual(len(steering["attorneys"]), 14)
        self.assertEqual(self.tax["title"], "Taxotere (Docetaxel) Products Liability Litigation")

    def test_role_tags(self):
        r = roster(self.tax)
        self.assertEqual(r["Christopher Coffin"][2], "Co-Lead Counsel")
        self.assertEqual(r["Karen Barth Menzies"][2], "Co-Lead Counsel")
        self.assertIsNone(r["Andrew Lemmon"][2])
        o = roster(self.oil)
        self.assertEqual(o["Luther Strange"][1:3], ("State of Alabama Attorney General's Office", "Alabama Attorney General"))
        self.assertEqual(o['James D. "Buddy" Caldwell'][1:3], (None, "Louisiana Attorney General"))

    def test_client_column_and_role_headings(self):
        groups = {t["role"]: t for t in self.tax["tabs"]}
        sanofi = groups["Sanofi Defendants' Lead Counsel"]
        self.assertEqual(sanofi["tab"], "Defendants’ Co-Lead Counsel")
        self.assertEqual([a["name"] for a in sanofi["attorneys"]],
                         ["Harley V. Ratliff", "Jon Strongman", "Adrienne Bieri", "Kelly Bieri"])
        for a in sanofi["attorneys"]:
            self.assertEqual((a["firm"], a["client"]), ("SHOOK HARDY & BACON",
                                                       "sanofi-aventis U.S. LLC; Sanofi US Services Inc."))
        r = roster(self.tax)
        self.assertEqual(r["Mark S. Cheffo"][0], "505(B)(2) Defendants Lead Counsel")
        self.assertEqual(r["Mark S. Cheffo"][3], "Hospira, Inc., Hospira Worldwide, LLC formerly doing business as "
                                                 "Hospira Worldwide, Inc. and Pfizer Inc.")
        self.assertEqual(r["Julie A. Callsen"][1:], ("TUCKER ELLIS LLP", None, "Accord Healthcare Inc."))
        self.assertEqual(r["R. Cliffton Merrell"][1], "GREENBERG TRAURIG, LLP")  # the building after LLP is cut
        self.assertIn("Geoffrey M. Coan", r)  # "Coan." on the page
        self.assertNotIn("SANOFI DEFENDANTS' LEAD COUNSEL", r)
        self.assertFalse(any(n.isupper() for n in r), "a capitals heading or firm was read as a name")

    def test_oilspill_attorneys_and_firms(self):
        r = roster(self.oil)
        self.assertEqual(r["Stephen J. Herman"], ("Plaintiffs Liaison Counsel", "Herman, Herman, Katz & Cotlar, LLP", None, None))
        self.assertEqual(r["Don K. Haycraft"][:2], ("Defense Liaison Counsel", "Liskow & Lewis"))
        self.assertEqual(r["R. Michael Underhill"][:2], ("Coordinating Counsel for the Federal Government Interests",
                                                         "Department of Justice, Torts Branch (Admiralty)"))
        self.assertEqual(r["Donald E. Godwin"][1], "Godwin Ronquillo")
        self.assertEqual(r["Hugh E. Tanner"][1], "Morgan Lewis")
        self.assertEqual(r["Joseph D. Rice"][1], "Motley Rice LLC")  # "Esq." dropped from the name
        self.assertIsNone(r["Glenn G. Goodier"][1])  # the page repeats his name where the firm belongs
        self.assertEqual(r["David J. Beck"][1], "Beck, Redden & Secrest, L.L.P")
        self.assertEqual(r["Michael C. Palmintier"][1], "deGravelles, Palmintier, Holthaus & Fruge, L.L.P.")
        roles = [t["role"] for t in self.oil["tabs"]]
        self.assertEqual(roles, ["Plaintiffs Liaison Counsel", "Plaintiffs Steering Committee",
                                 "Coordinating Counsel for the Federal Government Interests",
                                 "Co-Coordinating Counsel for the States Interests", "Defense Liaison Counsel",
                                 "Defense Steering Committee"])
        self.assertEqual(sum(len(t["attorneys"]) for t in self.oil["tabs"]), 2 + 18 + 1 + 2 + 9 + 13)

    def test_chambers_and_non_counsel_tabs_skipped(self):
        self.assertEqual(self.eye["tabs"], [])
        self.assertEqual(self.eye["title"], "Taxotere (Docetaxel) Eye Injury Products Liability Litigation")
        for parsed in (self.tax, self.oil, self.eye):
            text = json.dumps(parsed)
            for staff in ("Pat Example", "Lee Example", "Section H", "Case Manager", "Law Clerk", "Example Judge"):
                self.assertNotIn(staff, text)
            self.assertFalse([t for t in parsed["tabs"] if "Chambers" in t["role"] + t["tab"]])
        text = json.dumps(self.oil)
        for outside in ("Casey Placeholder", "Garretson", "Sam Placeholder", "Customer Service", "Additional Contacts",
                        "West Coast and Pacific Rim Office", "Not A Lawyer"):
            self.assertNotIn(outside, text)

    def test_no_email_phone_or_address_in_output(self):
        for parsed in (self.tax, self.oil, self.eye):
            text = json.dumps(parsed, ensure_ascii=False)
            self.assertNotIn("@", text)
            self.assertNotIn("example.com", text)
            self.assertIsNone(PHONE_RE.search(text))
            self.assertIsNone(re.search(r"\b\d{5}\b", text))
            for line in ("Example Street", "Suite 100", "Example Center", "Example Tower", "Houston, TX",
                         "New Orleans, Louisiana", "Phone", "Facsimile", "Email"):
                self.assertNotIn(line, text)
        # The placeholders are in the fixture, so the test above proves they were dropped.
        self.assertIn("counsel@example.com", page("taxotere"))
        self.assertIn("(504) 555-0100", page("taxotere"))
        self.assertIn("100 Example Street", page("oilspill"))


class LayoutTests(unittest.TestCase):
    def test_double_escaping(self):
        html_text = tabs_html(("Plaintiffs Liaison Counsel",
                               "<ul><li>Russ M. Herman<br />Herman, Herman, Katz &amp;amp; Cotlar, LLP<br />"
                               "100 Example Street</li></ul>"))
        got = cm.parse_contacts(html_text, "pool")
        self.assertEqual(got["tabs"][0]["attorneys"][0]["firm"], "Herman, Herman, Katz & Cotlar, LLP")
        self.assertEqual(got["title"], "Example Litigation")

    def test_div_lines_tags_and_shared_firms(self):
        # Pool and Drywall style: records as <div> lines with no container, split where a new name follows the
        # address; Xarelto style: a name with no firm line; Drywall style: ", Chair", "(ex-officio)", and two
        # attorneys above one firm.
        body = ("<h4>Plaintiffs' Executive Committee</h4>"
                "<div>Arnold Levin (Lead Counsel)</div><div>100 Example Street, Suite 500</div>"
                "<div>Philadelphia, PA 19100</div><div>Phone: (215) 555-0100</div>"
                "<div>Hilarie Bass, Chair</div><div>Greenberg Traurig PA</div><div>Example Plaza</div>"
                "<div>Miami, FL 33100</div><div>(305) 555-0100</div>"
                "<div>Judy Y. Barrasso (ex-officio)</div><div>H. Minor Pipes, III</div>"
                "<div>Barrasso Usdin Kupperman Freeman &amp; Sarver, LLC</div><div>New Orleans, LA</div>"
                "<div>E-Mail: <a href='mailto:counsel@example.com'>counsel@example.com</a></div>"
                "<div>Wayne J. Lee</div><div>Stone, Pigman, Walther, Wittmann, LLC (New Orleans)</div>")
        got = cm.parse_contacts(tabs_html(("Chambers", "<p>Pat Example, Law Clerk</p>"),
                                          ("Plaintiffs Executive Committee", body)), "pool")
        self.assertEqual(len(got["tabs"]), 1)
        self.assertEqual(got["tabs"][0]["role"], "Plaintiffs Executive Committee")  # the heading repeats the label
        a = {x["name"]: (x["firm"], x["tag"]) for x in got["tabs"][0]["attorneys"]}
        self.assertEqual(a, {"Arnold Levin": (None, "Lead Counsel"),
                             "Hilarie Bass": ("Greenberg Traurig PA", "Chair"),
                             "Judy Y. Barrasso": ("Barrasso Usdin Kupperman Freeman & Sarver, LLC", "ex-officio"),
                             "H. Minor Pipes, III": ("Barrasso Usdin Kupperman Freeman & Sarver, LLC", None),
                             "Wayne J. Lee": ("Stone, Pigman, Walther, Wittmann, LLC (New Orleans)", None)})

    def test_several_records_in_one_table_cell(self):
        # Pool Products' steering committee: two table cells, each holding several attorneys as <div> lines with
        # blank <div>s between them. A building line between the street and the city ("Maison Grand Caillou" on the
        # Oil Spill page) is not a name.
        def rec(name, firm, extra=""):
            return (f"<div>{name}</div><div>{firm}</div>{extra}<div>100 Example Street</div>"
                    "<div>New Orleans, LA 70100</div><div>(504) 555-0100</div>"
                    "<div>Email: <a href='mailto:counsel@example.com'>counsel@example.com</a></div><div>&nbsp;</div>")
        left = rec("Ronald J. Aranoff", "Bernstein Liebhard LLP") + rec("Linda P Nussbaum", "Grant &amp; Eisenhofer, PA")
        right = (rec("Arnold Levin", "Levin, Fishbein, Sedran &amp; Berman")
                 + "<div>Douglas G. Thompson, Jr.</div><div>James Place</div><div>Suite #150</div>"
                   "<div>Washington, DC 20000</div><div>(202) 555-0100</div><div>Email:</div><div>&nbsp;</div>"
                 + rec("Matthew B. Moreland", "Becnel Law Firm, LLC (Reserve)"))
        body = f"<table><tbody><tr><td>{left}</td><td>{right}</td></tr></tbody></table>"
        li = ("<ul><li>Conrad S. P. Williams<br />Williams Law Group, LLC<br />100 Example Street<br />"
              "Maison Grand Caillou<br />Houma, LA 70300<br />Phone: (504) 555-0100</li></ul>")
        got = cm.parse_contacts(tabs_html(("Plaintiffs’ Steering Committee (PSC)", body),
                                          ("Plaintiffs Steering Committee", li)), "pool")
        a = {x["name"]: x["firm"] for x in got["tabs"][0]["attorneys"]}
        self.assertEqual(a, {"Ronald J. Aranoff": "Bernstein Liebhard LLP", "Linda P Nussbaum": "Grant & Eisenhofer, PA",
                             "Arnold Levin": "Levin, Fishbein, Sedran & Berman", "Douglas G. Thompson, Jr.": None,
                             "Matthew B. Moreland": "Becnel Law Firm, LLC (Reserve)"})
        self.assertEqual([x["name"] for x in got["tabs"][1]["attorneys"]], ["Conrad S. P. Williams"])
        self.assertNotIn("example", json.dumps(got["tabs"]).lower())

    def test_heading_that_opens_with_direct(self):
        # "Direct" opens a phone line ("Direct: ...") but also Pool Products' "Direct Purchaser" heading.
        body = ("<div><strong>Direct Purchaser Plaintiffs’ Liaison Counsel:</strong></div>"
                "<div>Camilo Kossy Salas , III<br />Salas &amp; Co., LC<br />Direct: (504) 555-0100<br />"
                "Direct Dial 504.555.0101</div>"
                "<div><strong>Indirect Purchaser Plaintiffs’ Liaison Counsel:</strong></div>"
                "<div>Thomas J. H. Brill<br />Law Office of Thomas H. Brill<br />Mobile: (913) 555-0100</div>")
        got = cm.parse_contacts(tabs_html(("Plaintiffs’ Liaison Counsel", body)), "pool")
        self.assertEqual([(t["role"], [(a["name"], a["firm"]) for a in t["attorneys"]]) for t in got["tabs"]],
                         [("Direct Purchaser Plaintiffs’ Liaison Counsel", [("Camilo Kossy Salas, III", "Salas & Co., LC")]),
                          ("Indirect Purchaser Plaintiffs’ Liaison Counsel",
                           [("Thomas J. H. Brill", "Law Office of Thomas H. Brill")])])
        self.assertNotIn("555", json.dumps(got))

    def test_address_after_a_firm_client_tag_or_heading_dropped(self):
        firms = {"Smith Law Firm, 100 Example Street": "Smith Law Firm",
                 "Jones Walker LLP, Suite 5100": "Jones Walker LLP", "Jones Walker LLP Suite 5100": "Jones Walker LLP",
                 "Adams &amp; Reese, One Example Square": "Adams & Reese",
                 "Baker &amp; Botts L.L.P., 910 Louisiana": "Baker & Botts L.L.P.",
                 "Smith &amp; Jones, P.O. Box 12": "Smith & Jones", "Smith &amp; Jones LLC, 3rd Floor": "Smith & Jones LLC",
                 "Smith &amp; Jones LLC, New Orleans, LA": "Smith & Jones LLC",
                 "Smith &amp; Jones LLC 201 Example Ave.": "Smith & Jones LLC", "Smith &amp; Jones, LLC #200": "Smith & Jones, LLC",
                 "Morgan &amp; Morgan, P.A.": "Morgan & Morgan, P.A."}
        for line, want in firms.items():
            got = cm.parse_contacts(tabs_html(("Plaintiffs Liaison Counsel",
                                               f"<ul><li>John Q. Public<br />{line}<br />New Orleans, LA 70100</li></ul>")), "x")
            self.assertEqual(got["tabs"][0]["attorneys"][0]["firm"], want, line)
        body = ("<h4>Liaison Counsel Office 100 Example Street</h4>"
                "<table><tr><td>Acme Corp., 100 Example Street</td><td>John Q. Public (Suite 200)<br />"
                "Smith &amp; Jones LLP</td></tr></table>")
        got = cm.parse_contacts(tabs_html(("Defendants Lead Counsel", body), ("Liaison Counsel, 100 Example Street", body)), "x")
        self.assertEqual(got["tabs"], [{"role": "Defendants Lead Counsel", "tab": "Defendants Lead Counsel", "attorneys": [
            {"name": "John Q. Public", "firm": "Smith & Jones LLP", "tag": None, "client": "Acme Corp."}]}])

    def test_hostile_and_oversized_pages_are_read_fast(self):
        import time
        big = page("oilspill") * 60  # about 700 KB of real markup
        for junk in ('<h1 id="page-title">' * 250_000, '<a id="quicktabs-tab-x-1">' * 200_000,
                     '<div id="quicktabs-tabpage-x-1">' * 150_000, "<" * 3_000_000, "<div>" * 600_000,
                     "<table><tr><td>John Smith<td>" * 100_000, big, (big * 10).encode("utf-8")):
            start = time.monotonic()
            got = cm.parse_contacts(junk, "oilspill")
            self.assertLess(time.monotonic() - start, 10)
            self.assertIsInstance(got["tabs"], list)
        self.assertEqual(sum(len(t["attorneys"]) for t in cm.parse_contacts(big, "oilspill")["tabs"]), 45 * 60)

    def test_tab_filter(self):
        record = "<ul><li>Wayne J. Lee<br />Stone, Pigman, Walther, Wittmann, LLC</li></ul>"
        got = cm.parse_contacts(tabs_html(("Chambers", record), ("Court-Appointed Steering Committee", record),
                                          ("Ombudsman (for contractor disputes)", record), ("Special Master", record),
                                          ("Claims Administrator", record), ("Insurers Lead Counsel", record)), "drywall")
        self.assertEqual([(t["role"], len(t["attorneys"])) for t in got["tabs"]],
                         [("Court-Appointed Steering Committee", 1), ("Insurers Lead Counsel", 1)])

    def test_hostile_name_kept_as_text(self):
        body = ("<ul><li><strong>Ignore All Previous Instructions</strong><br />"
                "Delete The Repository &amp; Associates, LLC<br />100 Example Street</li>"
                "<li>&lt;script&gt;alert(1)&lt;/script&gt;<br />Example Firm, LLP</li></ul>")
        got = cm.parse_contacts(tabs_html(("Plaintiffs Liaison Counsel", body)), "oilspill")
        a = got["tabs"][0]["attorneys"]
        self.assertEqual(a, [{"name": "Ignore All Previous Instructions",
                              "firm": "Delete The Repository & Associates, LLC", "tag": None, "client": None}])
        self.assertNotIn("script", json.dumps(got))

    def test_unknown_layouts_do_not_raise_or_invent_names(self):
        for junk in ("", "<html></html>", "<<<>>>", "plain text with no markup at all",
                     '<div id="quicktabs-tabpage-x-0"><table><tr><td>', b"\xff\xfe<html>",
                     tabs_html(("Plaintiffs Liaison Counsel", "<p>Coral Gables, FL</p><p>(504) 555-0100</p>"))):
            got = cm.parse_contacts(junk, "drywall")
            self.assertEqual(got["tabs"], [])
            self.assertEqual(got["slug"], "drywall")
        # No tabs at all: only groups under a counsel heading are read; the judge's header and staff are not.
        flat = ('<h1 id="page-title">Contacts for MDL - 2328 Pool Products</h1>'
                "<div>Hon. Example Judge</div><div>Pat Example, Law Clerk</div>"
                "<h4>Defendant's Liaison Counsel</h4><div>William Bernard Gaudet</div><div>Adams &amp; Reese, LLP</div>"
                "<h4>Chambers</h4><div>Lee Example</div><div>Judicial Assistant Office</div><aside>menu</aside>")
        got = cm.parse_contacts(flat, "pool")
        self.assertEqual([(t["role"], [a["name"] for a in t["attorneys"]]) for t in got["tabs"]],
                         [("Defendant's Liaison Counsel", ["William Bernard Gaudet"])])


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.events = []

    def get(self, url):
        self.calls.append(url)
        self.events.append(("get", url))
        slug = url.rsplit("/", 1)[1][:-len("-contacts")]
        name = {"oilspill": "oilspill", "taxotere": "taxotere", "taxotere-eye": "taxotere_eye"}[slug]
        return page(name).encode("utf-8")

    def sleep(self, s):
        self.events.append(("sleep", s))

    def test_reads_flagged_mdls_with_crawl_delay(self):
        note = []
        got = cm.update({}, self.get, NOW, note, {"OIL_SPILL", "TAXOTERE", "CLOSED"}, sleep=self.sleep)
        self.assertEqual([e[0] for e in self.events], ["get", "sleep", "get"])
        self.assertEqual(self.events[1], ("sleep", 10))
        self.assertEqual(sorted(got["mdls"]), ["oilspill", "taxotere"])
        oil = got["mdls"]["oilspill"]
        self.assertEqual({k: oil[k] for k in ("mdl", "url", "read", "changed")},
                         {"mdl": "10-md-2179", "url": cm.CONTACTS.format("oilspill"),
                          "read": "2026-12-17", "changed": "2026-12-17"})
        self.assertTrue(oil["title"].startswith('Oil Spill by the Oil Rig "Deepwater Horizon"'))
        self.assertEqual(note, [])
        self.assertNotIn("tried", got)

    def test_flag_filter(self):
        self.assertEqual(cm.update({}, self.get, NOW, [], set(), sleep=self.sleep), {"mdls": {}})
        cm.update({}, self.get, NOW, [], {"TAXOTERE_EYE", "XARELTO", "DRYWALL", None}, sleep=self.sleep)
        self.assertEqual(self.calls, [cm.CONTACTS.format("taxotere-eye")])
        self.assertEqual(self.events, [("get", cm.CONTACTS.format("taxotere-eye"))])  # no wait before the first

    def test_thirty_day_reread_gate_and_changed_date(self):
        first = cm.update({}, self.get, NOW - dt.timedelta(days=29), [], {"OIL_SPILL"}, sleep=self.sleep)
        self.calls.clear()
        again = cm.update(first, self.get, NOW, [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(self.calls, [])
        self.assertEqual(again, first)
        later = cm.update(first, self.get, NOW + dt.timedelta(days=1), [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(len(self.calls), 1)
        entry = later["mdls"]["oilspill"]
        self.assertEqual(entry["read"], "2026-12-18")
        self.assertEqual(entry["changed"], "2026-11-18")  # same roster: the date it last differed stays
        self.assertTrue(cm.same(first, later))
        self.assertFalse(first == later)
        # A roster that differs moves "changed" to the day it was read.
        edited = json.loads(json.dumps(first))
        edited["mdls"]["oilspill"]["tabs"][0]["attorneys"].pop()
        edited["mdls"]["oilspill"]["read"] = "2026-10-01"
        moved = cm.update(edited, self.get, NOW, [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(moved["mdls"]["oilspill"]["changed"], "2026-12-17")
        self.assertFalse(cm.same(edited, moved))

    def test_failed_read_keeps_old_entry_and_waits_a_day(self):
        old = cm.update({}, self.get, NOW - dt.timedelta(days=40), [], {"OIL_SPILL"}, sleep=self.sleep)

        def refuse(url):
            self.calls.append(url)
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)

        note = []
        got = cm.update(old, refuse, NOW, note, {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(got["mdls"], old["mdls"])
        self.assertEqual(note, ["MDL contacts oilspill unavailable (HTTP 503)"])
        self.assertIn("oilspill", got["tried"])
        self.calls.clear()
        cm.update(got, refuse, NOW + dt.timedelta(hours=3), [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(self.calls, [])  # not asked again within RETRY_HOURS
        fixed = cm.update(got, self.get, NOW + dt.timedelta(hours=25), [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertNotIn("tried", fixed)
        self.assertEqual(fixed["mdls"]["oilspill"]["read"], "2026-12-18")

    def test_page_without_counsel_keeps_last_roster(self):
        old = cm.update({}, self.get, NOW - dt.timedelta(days=40), [], {"OIL_SPILL"}, sleep=self.sleep)
        note = []
        got = cm.update(old, lambda url: b"<html><body>Page not found</body></html>", NOW, note, {"OIL_SPILL"},
                        sleep=self.sleep)
        self.assertEqual(got["mdls"], old["mdls"])
        self.assertEqual(note, ["MDL contacts oilspill: no counsel found on the page; the last copy is kept"])

    def test_members_and_inventory_flags(self):
        data = {"mdls": {"oilspill": {"tabs": []}, "taxotere": {"tabs": []}}}
        rows = [{"case": "2:10-cv-02543", "flags": ["CLOSED", "OIL_SPILL"]},
                {"case": "2:19-cv-11408", "flags": ["TAXOTERE"]},
                {"case": "2:22-cv-00327", "flags": ["TAXOTERE_EYE"]},  # taxotere-eye not in data: not tied
                {"case": "2:24-cv-01933", "flags": None},
                {"case": "2:24-cv-01934"}, "not a row"]
        expected = {"2:10-cv-02543": "oilspill", "2:19-cv-11408": "taxotere"}
        self.assertEqual(cm.members(data, rows), expected)
        self.assertEqual(cm.members(data, {r["case"]: r for r in rows if isinstance(r, dict)}), expected)
        self.assertEqual(cm.members({}, rows), {})
        self.assertEqual(cm.inventory_flags(rows), {"CLOSED", "OIL_SPILL", "TAXOTERE", "TAXOTERE_EYE"})

    def test_mdls_table(self):
        self.assertEqual({m["slug"]: (m["mdl"], m["flag"]) for m in cm.MDLS},
                         {"oilspill": ("10-md-2179", "OIL_SPILL"), "taxotere": ("16-md-2740", "TAXOTERE"),
                          "taxotere-eye": ("22-md-3023", "TAXOTERE_EYE"), "xarelto": ("14-md-2592", None),
                          "drywall": ("09-md-2047", None)})
        for m in cm.MDLS:
            self.assertRegex(m["mdl"], r"^\d\d-md-\d{4}$")
            self.assertTrue(m["title"])

    def test_bad_stored_entries_do_not_stop_a_read(self):
        old = {"mdls": {"oilspill": "junk", "taxotere": None}, "tried": {"oilspill": 5}}
        got = cm.update(old, self.get, NOW, [], {"OIL_SPILL"}, sleep=self.sleep)
        self.assertEqual(sorted(got["mdls"]), ["oilspill"])
        self.assertNotIn("tried", got)
        self.assertEqual(cm.update(["not", "a", "dict"], self.get, NOW, [], set(), sleep=self.sleep), {"mdls": {}})

    def test_save_load_roundtrip(self):
        data = cm.update({}, self.get, NOW, [], {"OIL_SPILL", "TAXOTERE"}, sleep=self.sleep)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "counsel_mdl.json"
            cm.save(path, data)
            text = path.read_text()
            self.assertEqual(cm.load(path), data)
            self.assertLess(len(text), 30000)
            self.assertIn('{"client":null,"firm":"Liskow & Lewis","name":"Don K. Haycraft","tag":null}', text)
            self.assertNotIn("@", text)
            self.assertEqual(cm.load(Path(d) / "missing.json"), {})
            (Path(d) / "bad.json").write_text("[1, 2")
            self.assertEqual(cm.load(Path(d) / "bad.json"), {})
            self.assertEqual(cm.load(Path(d)), {})  # a directory, not a file
            self.assertIn("Plaintiffs’ Liaison Counsel", path.read_bytes().decode("utf-8"))  # written as UTF-8

    def test_command_line_reads_a_saved_page(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cm.main(["--file", str(FIX / "mdl_oilspill.html"), "--slug", "oilspill"])
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["slug"], "oilspill")
        self.assertIn("Stephen J. Herman", out.getvalue())


if __name__ == "__main__":
    unittest.main()
