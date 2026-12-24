"""Offline tests of the CourtListener bulk-snapshot reader (scripts/cl_bulk.py) and its uses: docket rows filled in
update.py, PACER ids in the counsel pass, and the Fifth Circuit backfill in court_info. Rows are shaped like the
Sept. 30, 2026 snapshot's."""
import bz2
import csv
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import cl_bulk  # noqa: E402
import court_info  # noqa: E402

HEAD = ["id", "court_id", "docket_number", "pacer_case_id", "assigned_to_str", "referred_to_str", "date_filed",
        "date_terminated", "nature_of_suit", "cause", "jury_demand", "jurisdiction_type", "case_name", "appeal_from_id"]
DOCKETS = [
    ["69112233", "laed", "2:24-cv-01873", "265432", "Lance M Africk", "Michael North", "2024-07-29", "",
     "Insurance", "28:1332 Diversity-Insurance Contract", "Plaintiff", "Diversity", "Trahant v. Mintz", ""],
    ["69112234", "laed", "2:24-cv-01873", "", "", "", "2024-07-29", "", "", "", "", "", "Trahant v. Mintz", ""],
    ["5000001", "laed", "2:89-cv-00012", "1001", "Marcel Livaudais", "", "1989-01-03", "1990-02-01", "", "", "", "",
     "Old v. Case", ""],
    ["5000002", "laed", "2:24-cr-00100", "1002", "Lance M Africk", "", "2024-03-01", "", "", "", "", "", "United States v. X", ""],
    ["5000003", "lawd", "6:24-cv-00100", "1003", "", "", "2024-03-01", "", "", "", "", "", "Other v. Court", ""],
    ["70000001", "ca5", "25-30193", "", "", "", "2025-04-01", "", "", "", "", "", "Trahant v. Mintz", "laed"],
    ["70000002", "ca5", "24-30315", "", "", "", "2024-05-01", "", "", "", "", "", "United States v. Akula", ""],
    ["70000003", "ca5", "24-60001", "", "", "", "2024-05-01", "", "", "", "", "", "Mississippi v. Y", ""],
    ["70000004", "ca5", "23-30100", "", "", "", "2023-05-01", "", "", "", "", "", "Shreveport v. Z", "lawd"],
]
CHEAD = ["id", "docket_id", "date_filed", "precedential_status", "case_name"]
CLUSTERS = [
    ["10900001", "70000001", "2026-02-11", "Unpublished", "Trahant v. Mintz"],
    ["10900000", "70000001", "2025-06-11", "Unpublished", "Trahant v. Mintz"],
    ["10872157", "70000002", "2026-06-08", "Published", "United States v. Akula"],
    ["10000001", "70000003", "2026-06-08", "Published", "Mississippi v. Y"],
    ["9000001", "70000002", "2021-06-08", "Published", "United States v. Akula"],
    ["9000002", "70000004", "2023-09-08", "Published", "Shreveport v. Z"],
]


def bz(head, rows) -> bytes:
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(head)
    w.writerows(rows)
    return bz2.compress(s.getvalue().encode())


def judge_code(name):
    return {"africk": "LMA", "livaudais": "ML"}.get(next((w for w in ("africk", "livaudais") if w in (name or "").lower()), ""), "")


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "d.csv.bz2").write_bytes(bz(HEAD, DOCKETS))
        (self.tmp / "c.csv.bz2").write_bytes(bz(CHEAD, CLUSTERS))

    def test_case_number(self):
        self.assertEqual(cl_bulk.case_number("2:24-CV-1873-LMA-MBN"), "2:24-cv-01873")
        self.assertEqual(cl_bulk.case_number("2:89-cv-00012"), "")       # before CASE_FROM
        self.assertEqual(cl_bulk.case_number("2:24-cr-00100"), "")

    def test_build(self):
        out = cl_bulk.build(self.tmp / "d.csv.bz2", self.tmp / "c.csv.bz2", "2026-09-30", "2026-12-24")
        self.assertEqual(out["snapshot"], "2026-09-30")
        # This court's civil cases only; of the two rows for one case, the fuller one.
        self.assertEqual(out["dockets"], [["2:24-cv-01873", 69112233, 265432, "Lance M Africk", "Michael North", "2024-07-29", "",
                                           "Insurance", "28:1332 Diversity-Insurance Contract", "Plaintiff", "Diversity"]])
        # Louisiana appeals (YY-30xxx) decided since SINCE, newest first; Mississippi and earlier decisions left out.
        self.assertEqual([(d[0], d[1], d[5]) for d in out["ca5"]],
                         [("24-30315", "2026-06-08", ""), ("25-30193", "2026-02-11", "laed"), ("25-30193", "2025-06-11", "laed"),
                          ("23-30100", "2023-09-08", "lawd")])
        path = self.tmp / "cl_bulk.json"
        path.write_text(cl_bulk.dump(out))
        self.assertEqual(json.loads(path.read_text()), out)
        self.assertEqual(cl_bulk.load(self.tmp), out)
        self.assertEqual(cl_bulk.load(self.tmp / "missing"), {})

    def test_python_bz2_fallback(self):
        with mock.patch.object(cl_bulk.shutil, "which", lambda name: None), mock.patch.dict(sys.modules, {"indexed_bzip2": None}):
            rows = list(cl_bulk.csv_rows(self.tmp / "c.csv.bz2"))
        self.assertEqual(len(rows), len(CLUSTERS))

    def test_latest(self):
        listing = (b"<ListBucketResult><Key>bulk-data/dockets-2026-06-30.csv.bz2</Key><Key>bulk-data/dockets-2026-09-30.csv.bz2</Key>"
                   b"<Key>bulk-data/opinion-clusters-2026-06-30.csv.bz2</Key><Key>bulk-data/opinion-clusters-2026-09-30.csv.bz2</Key>"
                   b"<Key>bulk-data/dockets-2026-12-31.csv.bz2</Key><Key>bulk-data/opinions-2026-12-31.csv.bz2</Key></ListBucketResult>")
        snaps = cl_bulk.snapshots(lambda url: listing)
        self.assertEqual(cl_bulk.latest(snaps), "2026-09-30")             # both files must be posted


class FillTest(unittest.TestCase):
    BULK = {"dockets": [["2:24-cv-01873", 69112233, 265432, "Lance M Africk", "Michael North", "2024-07-29", "", "Insurance",
                         "28:1332", "Plaintiff", "Diversity"],
                        ["2:25-cv-00001", 1, 2, "Marcel Livaudais", "", "2025-01-02", "", "", "", "", ""],
                        ["2:25-cv-00002", 3, 4, "Lance M Africk", "", "2025-01-02", "", "", "", "", ""]]}

    def test_fill_keeps_live_values(self):
        dockets = {"2:24-cv-01873": {"case": "2:24-cv-01873", "nos": "Contract: Insurance", "referred": "Michael B. North"}}
        n = cl_bulk.fill_dockets(dockets, self.BULK, judge_code, {"LMA"}, {"2:25-cv-00001"})
        self.assertEqual(n, 2)
        row = dockets["2:24-cv-01873"]
        self.assertEqual((row["nos"], row["referred"]), ("Contract: Insurance", "Michael B. North"))   # never replaced
        self.assertEqual((row["docket_id"], row["pacer_id"], row["filed"], row["judge"], row["jsrc"]),
                         (69112233, 265432, "2024-07-29", "LMA", "b"))
        self.assertNotIn("terminated", row)                               # empty in the snapshot
        self.assertNotIn("judge", dockets["2:25-cv-00001"])                # not one of the court's judges
        self.assertNotIn("2:25-cv-00002", dockets)                         # not a case the site shows
        self.assertEqual(cl_bulk.fill_dockets(dockets, self.BULK, judge_code, {"LMA"}, {"2:25-cv-00001"}), 0)

    def test_live_search_replaces_bulk_judge_without_reassignment(self):
        dockets = {"2:24-cv-01873": {"case": "2:24-cv-01873", "judge": "LMA", "jsrc": "b"}}
        court_info.note_docket(dockets, "2:24-cv-01873", "SSV", {}, "2026-12-24")
        self.assertEqual(dockets["2:24-cv-01873"].get("reassigned"), None)
        self.assertEqual(dockets["2:24-cv-01873"]["judge"], "SSV")
        self.assertNotIn("jsrc", dockets["2:24-cv-01873"])
        court_info.note_docket(dockets, "2:24-cv-01873", "LMA", {}, "2026-12-25")
        self.assertEqual(dockets["2:24-cv-01873"]["reassigned"], [{"date": "2026-12-25", "from": "SSV", "to": "LMA"}])


class BackfillTest(unittest.TestCase):
    DECISIONS = [["24-30315", "2026-06-08", "Published", 10872157, "United States v. Akula", ""],
                 ["25-30193", "2026-02-11", "Unpublished", 10900001, "Trahant v. Mintz", "laed"],
                 ["25-30193", "2025-06-11", "Unpublished", 10900000, "Trahant v. Mintz", "laed"],
                 ["23-30100", "2023-09-08", "Published", 9000002, "Shreveport v. Z", "lawd"]]

    def get(self, url, *a):
        self.got.append(url)
        if url.endswith("25-30193.0.pdf"):
            return b"%PDF trahant"
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def test_backfill(self):
        self.got, appeals, done, note = [], [], {}, []
        info = {"district": "Eastern District of Louisiana", "usdc": "2:24-cv-01873", "disposition": "Affirmed", "pages": 7}
        with mock.patch.object(court_info, "read_ca5_pdf", lambda data: info):
            n = court_info.backfill_appeals(appeals, done, self.DECISIONS, self.get, "2026-12-24", note)
        self.assertEqual(n, 1)
        # Akula: no civil PDF at any address; Trahant read once (latest decision); the W.D. La. appeal never asked for.
        self.assertEqual(done, {"24-30315": ["2026-12-24", "none"], "25-30193": ["2026-12-24", "cv"]})
        self.assertFalse(any("23-30100" in u for u in self.got))
        a = appeals[0]
        self.assertEqual((a["ca5"], a["case"], a["date"], a["kind"], a["src"], a["disposition"]),
                         ("25-30193", "2:24-cv-01873", "2026-02-11", "Unpublished Opinion", "cl_bulk", "Affirmed"))
        self.assertEqual(a["pdf"], "https://www.ca5.uscourts.gov/opinions/unpub/25/25-30193.0.pdf")
        self.got = []
        self.assertEqual(court_info.backfill_appeals(appeals, done, self.DECISIONS, self.get, "2026-12-25", note), 0)
        self.assertEqual(self.got, [])                                    # each appeal tried once

    def test_stops_on_network_trouble(self):
        def get(url, *a):
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
        done, note = {}, []
        court_info.backfill_appeals([], done, self.DECISIONS, get, "2026-12-24", note)
        self.assertEqual(done, {})                                        # tried again next pass
        self.assertEqual(note, ["Fifth Circuit backfill stopped (HTTP 503)"])

    def test_budget(self):
        self.got, done = [], {}
        court_info.backfill_appeals([], done, self.DECISIONS, self.get, "2026-12-24", [], gets=2)
        self.assertEqual(len(self.got), 2)
        self.assertEqual(done, {})                                        # Akula's last addresses not yet asked

    def test_update_appeals_reports_the_snapshot(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 24, 7, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
        self.got = []

        def get(url, *a):
            if url == court_info.CA5_FEED:
                return b"<rss><channel></channel></rss>"
            return self.get(url)
        info = {"district": "Eastern District of Louisiana", "usdc": "2:24-cv-01873", "disposition": "Affirmed", "pages": 7}
        bulk = {"snapshot": "2026-09-30", "read": "2026-12-24", "ca5": self.DECISIONS}
        with mock.patch.object(court_info, "read_ca5_pdf", lambda data: info):
            out = court_info.update_appeals({}, get, now, [], bulk)
        self.assertEqual(out["bulk"], {"snapshot": "2026-09-30", "read": "2026-12-24", "appeals": 2, "tried": 2, "since": "2023-09-08"})
        self.assertEqual([a["ca5"] for a in out["appeals"]], ["25-30193"])
        with mock.patch.object(court_info, "read_ca5_pdf", lambda data: info):
            self.assertIs(court_info.update_appeals(out, get, now, [], bulk), out)   # nothing new: no rewrite


if __name__ == "__main__":
    unittest.main()
