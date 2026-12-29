"""Dec. 29, 2026 fixes: list sources kept across spellings (no records made again each pass), a news report's client
line not read as the party pro se, and counsel cases among the cases the bulk snapshot fills."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from test_counsel import Base  # noqa: E402
import cl_bulk  # noqa: E402

CASE = "2:25-cv-02555"


class Repeats(Base):
    def lists(self, p, d, pp=("Louise Wright",), dp=("Acme Insurance Co.",)):
        (self.data / "counsel_westlaw.json").write_text(json.dumps({"dockets": {}, "lists": {CASE: {
            "seen": "2026-12-18", "filed": "2025-12-26", "pp": list(pp), "dp": list(dp), "p": list(p), "d": list(d),
            "title": "Wright v. Acme Insurance Co."}}}))

    def reports(self, *rows):
        (self.data / "counsel_reports.json").write_text(json.dumps({"rows": [list(r) for r in rows]}))

    def test_second_pass_makes_no_record_again(self):
        # "Trey Michael Williams, I" is stored as "Trey Michael Williams"; the old key took the source off each pass.
        self.lists(["Roderick Alvendia"], ["Trey Michael Williams, I", "Steven Barth Witman"])
        self.reports([CASE, "d", "Steven B. Witman", "", "2025-12-26", ""])
        self.preset_state()
        self.run_pass()
        first = sorted((r["attorney_name"], r["side"]) for r in self.records(CASE))
        res, _ = self.run_pass()
        self.assertEqual(res["new_records"], 0)
        self.assertEqual(sorted((r["attorney_name"], r["side"]) for r in self.records(CASE)), first)

    def test_client_line_is_not_pro_se(self):
        self.lists(["Roderick Alvendia", "Jeanne K. Demarest"], ["Steven Barth Witman"])
        self.reports([CASE, "p", "Louise Wright", "Alvendia,Kelly & Demarest, LLC", "2025-12-26", "Louise Wright"])
        self.preset_state()
        self.run_pass()
        self.run_pass()
        recs = self.records(CASE)
        self.assertFalse([r for r in recs if not r["attorney_name"]])
        self.assertNotIn(CASE, self.index()["pro_se"])

    def test_lawyer_for_himself_stays_pro_se(self):
        # No counsel listed for the party: the report's line is the lawyer appearing for himself.
        self.lists([], ["Steven Barth Witman"], pp=("Tucker H McGill",))
        self.reports([CASE, "p", "Tucker H. McGill", "Houghtaling Law Firm, LLC", "2026-06-24", "Tucker H McGill"])
        self.preset_state()
        self.run_pass()
        self.assertIn(CASE, self.index()["pro_se"])

    def test_known_cases_include_counsel_index(self):
        (self.data / "counsel_index.json").write_text(json.dumps(
            {"rows": [["2:23-cv-00001", 1, 2, "A B"]], "pro_se": ["2:23-cv-00002"], "info": {"2:23-cv-00003": []}}))
        self.assertTrue({"2:23-cv-00001", "2:23-cv-00002", "2:23-cv-00003"} <= cl_bulk.known_cases(self.data))


if __name__ == "__main__":
    unittest.main()
