import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import court_cites as cc  # noqa: E402


def rows(path, items):
    path.write_text("[\n" + ",\n".join(json.dumps(x) for x in items) + "\n]\n")


class Find(unittest.TestCase):
    def test_westlaw_with_docket_date_and_judge(self):
        t = ("See Smith v. Jones Co., No. 22-1234, 2023 WL 1234567, at *2 (E.D. La. Jan. 5, 2023) (Vance, J.); "
             "Doe v. Roe, 646 F. Supp. 2d 804, 806 (E.D. La. 2009).")
        h = cc.find(t)
        self.assertEqual([x["cite"] for x in h], ["2023 WL 1234567", "646 F. Supp. 2d 804"])
        self.assertEqual(h[0]["case"], "2:22-cv-01234")
        self.assertEqual(h[0]["date"], "2023-01-05")
        self.assertEqual(h[0]["judge"], "Vance")
        self.assertEqual(h[0]["name"], "Smith v. Jones Co.")
        self.assertEqual(h[1]["year"], "2009")

    def test_other_courts_are_not_read(self):
        self.assertEqual(cc.find("Smith v. Jones, 2023 WL 1234567, at *2 (M.D. La. Jan. 5, 2023)."), [])

    def test_judge_names(self):
        names = {"vance": "SSV", "barbier": "CJB", "engelhardt": "Engelhardt", "papillion": "DJP"}
        self.assertEqual(cc.judge_of("Bar bier", names), "CJB")
        self.assertEqual(cc.judge_of("Englehardt", names), "Engelhardt")
        self.assertEqual(cc.judge_of("Papillon", names), "DJP")
        self.assertEqual(cc.judge_of("Somebody", names), "")

    def test_tidy_name(self):
        self.assertEqual(cc.tidy_name("Court has jurisdiction. See Fountain v. New Orleans Pub. Serv., Inc."), "Fountain v. New Orleans Pub. Serv., Inc.")
        self.assertEqual(cc.tidy_name("Dawkins v. BP Expl. & Prod., Inc., No."), "Dawkins v. BP Expl. & Prod., Inc.")


class Build(unittest.TestCase):
    def test_credit_rules(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); texts = d / "t"; texts.mkdir()
            (d / "judges.json").write_text(json.dumps([{"code": "SSV", "name": "Vance"}, {"code": "CJB", "name": "Barbier"}]))
            (d / "magistrates.json").write_text(json.dumps({"judges": [{"code": "KWR", "short": "Roby"}],
                                                            "opinions": [{"case": "2:22-cv-00002", "doc": "9", "mj": "KWR"}]}))
            (d / "dockets.json").write_text("[]")
            rows(d / "opinions.json", [
                {"date": "2023-01-05", "judge": "SSV", "case": "2:22-cv-01234", "doc": "40", "title": "Smith v. Jones"},
                {"date": "2023-03-01", "judge": "SSV", "case": "2:22-cv-00002", "doc": "9", "title": "A v. B"},
                {"date": "2024-02-01", "judge": "CJB", "case": "2:23-cv-00500", "doc": "12", "title": "C v. D"},
                {"date": "2024-02-02", "judge": "CJB", "case": "2:22-cv-01234", "doc": "60", "title": "Smith v. Jones"}])
            cite = ("Smith v. Jones, No. 22-1234, 2023 WL 1234567, at *2 (E.D. La. Jan. 6, 2023); "
                    "A v. B, No. 22-2, 2023 WL 222, at *1 (E.D. La. Mar. 1, 2023) (Barbier, J.); "
                    "Old v. Case, No. 05-77, 2006 WL 999, at *3 (E.D. La. May 2, 2006) (Lemelle, J.); "
                    "Older v. Case, 2001 WL 5555 (E.D. La. May 2, 2001) (Vance, J.).")
            (texts / "2_23-cv-00500_12.txt").write_text(cite)
            (texts / "2_22-cv-01234_60.txt").write_text(cite)
            out = d / "court_cites.json"
            self.assertTrue(cc.update(texts, d, out, "2026-12-29"))
            got = json.loads(out.read_text())
            R = {r[0]: r for r in got["rulings"]}
            self.assertEqual(R["2:22-cv-01234|40"][6:8], ["SSV", "o"])     # on file, one day off
            self.assertEqual(R["2:22-cv-00002|9"][6:8], ["KWR", "o"])      # the magistrate judge signed it
            self.assertEqual(R["2001 WL 5555"][6:8], ["SSV", "p"])         # named by the citing opinion
            self.assertEqual(R["2006 WL 999"][6:8], ["", ""])              # a name off the rosters is not credited
            n = {k: len(v) for k, v in got["cites"].items()}
            self.assertEqual(n, {"2:23-cv-00500|12": 4, "2:22-cv-01234|60": 3})   # its own case's ruling left out
            self.assertFalse(cc.update(texts, d, out, "2026-12-30"))       # nothing changed


if __name__ == "__main__":
    unittest.main()
