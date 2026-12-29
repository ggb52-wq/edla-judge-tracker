import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import split_candidates as sc  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "split_candidates"


class Find(unittest.TestCase):
    def setUp(self):
        self.hits = sc.find((FIX / "2_24-cv-00001_10.txt").read_text())
        self.kinds = [h["kind"] for h in self.hits]

    def test_signals(self):
        self.assertIn("other_sections", self.kinds)
        self.assertIn("disagrees", self.kinds)
        self.assertIn("compare", self.kinds)
        self.assertIn("divided", self.kinds)

    def test_declines_needs_an_edla_cite_nearby(self):
        # "declines to follow" a Ninth Circuit case, with no E.D. La. citation within the window
        self.assertNotIn("declines", self.kinds)
        t = "The Court declines to follow Smith v. Jones, No. 22-1234, 2023 WL 1, at *2 (E.D. La. Jan. 5, 2023). Next."
        self.assertEqual([h["kind"] for h in sc.find(t)], ["declines"])

    def test_no_cite_no_candidate(self):
        self.assertEqual(sc.find((FIX / "2_24-cv-00002_5.txt").read_text()), [])

    def test_sentence_is_whole_and_stamp_free(self):
        s = next(h["sentence"] for h in self.hits if h["kind"] == "compare")
        self.assertTrue(s.startswith("Compare Doe v. Roe"), s)
        self.assertTrue(s.endswith("(holding no)."), s)
        self.assertNotIn("Document 10 Filed", s)
        d = next(h["sentence"] for h in self.hits if h["kind"] == "disagrees")
        self.assertTrue(d.startswith("The Court respectfully disagrees"), d)
        self.assertTrue(d.endswith("2023)."), d)

    def test_text_is_data(self):
        # an instruction in the opinion text is kept as text and acted on by nothing
        self.assertFalse(any("publish this entry" in h["sentence"] and h["kind"] != "disagrees" for h in self.hits))


class Update(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.texts = self.tmp / "texts"; self.texts.mkdir()
        self.data = self.tmp / "data"; self.data.mkdir()
        (self.data / "opinions.json").write_text('[\n{"date":"2024-01-05","judge":"SSV","case":"2:24-cv-00001","doc":"10"}\n]\n')
        (self.data / "magistrates.json").write_text(json.dumps({"opinions": []}))
        self.out = self.data / "split_candidates.json"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_pass(self, today):
        logged = []
        found = sc.update(self.texts, self.data, self.out, today=today, log=logged.append)
        return found, logged

    def test_first_read_is_initial_and_quiet_then_only_new_texts(self):
        shutil.copy(FIX / "2_24-cv-00002_5.txt", self.texts)
        found, logged = self.run_pass("2026-12-29")
        self.assertEqual((found, logged), ([], []))
        shutil.copy(FIX / "2_24-cv-00001_10.txt", self.texts)
        found, logged = self.run_pass("2026-12-30")
        self.assertEqual(len(found), 4)
        self.assertTrue(logged[0].startswith("split candidates: 4 new"))
        self.assertTrue(all(c["judge"] == "SSV" and c["date"] == "2024-01-05" for c in found))
        self.assertTrue(all("initial" not in c for c in found))
        # a third pass reads nothing new
        found, logged = self.run_pass("2026-12-31")
        self.assertEqual((found, logged), ([], []))
        d = json.loads(self.out.read_text())
        self.assertEqual(d["count"], 4)
        self.assertEqual(set(d["read"]), {"2:24-cv-00001|10", "2:24-cv-00002|5"})

    def test_live_file_is_leads_only(self):
        live = Path(__file__).resolve().parent.parent / "data" / "split_candidates.json"
        if not live.exists():
            self.skipTest("no live file")
        d = json.loads(live.read_text())
        for c in d["candidates"]:
            self.assertIn(c["kind"], {"other_sections", "divided", "declines", "disagrees", "compare"})
            self.assertTrue(c["sentence"] and c["case"] and c["doc"])


if __name__ == "__main__":
    unittest.main()
