"""Checks data/splits.json against the opinions on file (Splits page)."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUSES = {"Direct conflict", "Difference in approach", "Resolved"}
FORMER = {"MVL", "MLCF"}  # Lemmon, Feldman: off the current rosters
MOTIONS = {"r12", "r56", "discovery", "daubert", "limine", "injunction", "remand", "arbitration",
           "reconsideration", "stay", "default", "fees", "othermotion"}
FIELDS = {"id", "issue", "area", "motions", "status", "status_date", "summary", "positions",
          "controlling", "outside", "last_verified"}


def squeeze(s):
    return re.sub(r"\s+", "", s)


def opinion_keys():
    keys = set()
    for line in (ROOT / "data/opinions.json").open():
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            o = json.loads(line)
            keys.add(o["case"] + "|" + o["doc"])
    return keys


def text_of(case, doc):
    p = ROOT / "opinions_text" / f"{case.replace(':', '_')}_{doc}.txt"
    return p.read_text(encoding="utf-8") if p.exists() else None


def cited(entry):
    for p in entry["positions"]:
        for o in p["opinions"]:
            yield o
    for o in (entry.get("resolution") or {}).get("opinions", []):
        yield o


class Splits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = (ROOT / "data/splits.json").read_text(encoding="utf-8").splitlines()
        cls.entries = json.loads("\n".join(cls.lines))
        cls.keys = opinion_keys()
        codes = {j["code"] for j in json.loads((ROOT / "data/judges.json").read_text())}
        codes |= {j["code"] for j in json.loads((ROOT / "data/magistrates.json").read_text())["judges"]}
        cls.codes = codes | FORMER

    def test_one_entry_per_line(self):
        body = [l for l in self.lines if l not in ("[", "]")]
        self.assertEqual(len(body), len(self.entries))

    def test_fields_and_ids(self):
        ids = [e["id"] for e in self.entries]
        self.assertEqual(len(ids), len(set(ids)))
        for e in self.entries:
            self.assertTrue(FIELDS <= set(e), e["id"])
            self.assertRegex(e["id"], r"^[a-z0-9-]+$")
            self.assertRegex(e["status_date"], r"^\d{4}-\d\d-\d\d$")
            self.assertRegex(e["last_verified"], r"^\d{4}-\d\d-\d\d$")
            self.assertTrue(set(e["motions"]) <= MOTIONS, e["id"])

    def test_status_valid(self):
        for e in self.entries:
            self.assertIn(e["status"], STATUSES, e["id"])

    def test_opinions_exist(self):
        for e in self.entries:
            for o in cited(e):
                self.assertIn(o["case"] + "|" + o["doc"], self.keys, e["id"])

    def test_quotes_in_text(self):
        for e in self.entries:
            for o in cited(e):
                t = text_of(o["case"], o["doc"])
                self.assertIsNotNone(t, f"{o['case']} doc {o['doc']} has no text")
                self.assertIn(squeeze(o["quote"]), squeeze(t), f"{e['id']}: {o['case']} doc {o['doc']}")
                self.assertLess(len(o["quote"].split()), 40, o["quote"])

    def test_signers_valid(self):
        for e in self.entries:
            for o in cited(e):
                self.assertIn(o["signer"], self.codes, f"{e['id']}: {o['case']} doc {o['doc']}")

    def test_positions(self):
        for e in self.entries:
            for p in e["positions"]:
                self.assertTrue(p["label"] and p["opinions"], e["id"])
            if e["status"] == "Resolved":
                self.assertGreaterEqual(len(e["positions"]), 1, e["id"])
                res = e.get("resolution") or {}
                self.assertTrue(res.get("text"), e["id"])
                if len(e["positions"]) < 2:
                    self.assertTrue(e["controlling"] or res.get("opinions"), e["id"])
            else:
                self.assertGreaterEqual(len(e["positions"]), 2, e["id"])

    def test_two_judges_verified(self):
        for e in self.entries:
            judges = {o["signer"] for o in cited(e)}
            self.assertGreaterEqual(len(judges), 2, e["id"])

    def test_outside_authorities_name_the_citing_opinion(self):
        for e in self.entries:
            for c in e["controlling"] + e["outside"]:
                self.assertRegex(c["cited_in"], r"^\d:\d\d-cv-\d{5} doc \d+$")
                case, doc = c["cited_in"].split(" doc ")
                self.assertIn(case + "|" + doc, self.keys)


if __name__ == "__main__":
    unittest.main()
