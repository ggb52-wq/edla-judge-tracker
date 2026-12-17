"""Pilot of the counsel-of-record methods on a stratified sample of about 100 civil cases (data/counsel_pilot.json).

The owner asked (Dec. 16, 2026) for a pilot on about 100 cases spread across filing years, kinds of case, and open and
closed cases before the full pipeline runs, comparing the methods: CourtListener docket text, CourtListener's structured
parties and attorneys, the Internet Archive's RECAP docket.json, signature blocks in free filings (text layer and OCR),
civil cover sheets, and opinion text. This script

  select   picks the sample (deterministic: the same data gives the same cases) and writes it to the pilot file;
  run      processes the sample's cases through scripts/counsel.py's free methods now (no CourtListener calls: those run in
           production, where pilot cases are first in the queue, tier 0, within the daily share);
  report   computes, for the sample, each method's cases, relationships, overlap, and its contribution after the others.

Nothing here buys a document or calls PACER. The report counts what the canonical records in data/counsel/ show for the
sample's cases, so it is recomputed as production work adds CourtListener evidence for them.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PILOT = DATA / "counsel_pilot.json"
CENTRAL = ZoneInfo("America/Chicago")
CASE_RE = re.compile(r"^(\d):(\d\d)-cv-(\d{5})$")
REGRESSION = "2:26-cv-02690"   # Sierra Club v. Bradford: Shannon C. Burr, Gordon Rees Scully Mansukhani, LLP, for Sierra Club
COUNSEL_EVENTS = re.compile(r"withdraw|enroll|substitut|pro hac vice|appear", re.I)
PRO_SE_CAUSES = ("28:2254", "28:2241", "42:1983")   # habeas and prisoner civil rights: mostly unrepresented plaintiffs
TARGET = 100


def _rows(path: Path):
    """A data file's rows: a JSON list, or one JSON object per line."""
    if not path.exists():
        return []
    text = path.read_text()
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else data
    except json.JSONDecodeError:
        return [json.loads(l.rstrip(",")) for l in text.splitlines() if l.strip().startswith("{")]


def _rank(case: str, salt: str) -> str:
    """A stable pseudo-random order: the same case and stratum always sort the same way."""
    return hashlib.sha1(f"{salt}|{case}".encode()).hexdigest()


def profile(data_dir: Path = DATA) -> dict[str, dict]:
    """Each civil case on file with the facts the strata use."""
    dockets = {r["case"]: r for r in _rows(data_dir / "dockets.json") if isinstance(r, dict) and r.get("case")}
    cases: dict[str, dict] = {}

    def add(case: str) -> dict | None:
        m = CASE_RE.match(case or "")
        if not m:
            return None
        return cases.setdefault(case, {"case": case, "year": 2000 + int(m.group(2)), "counsel_motion": False})

    for name in ("orders", "opinions", "motions", "feed"):
        for r in _rows(data_dir / f"{name}.json"):
            if isinstance(r, dict):
                p = add(r.get("case", ""))
                if p and name in ("motions", "feed") and COUNSEL_EVENTS.search(r.get("event", "")):
                    p["counsel_motion"] = True
    act = _rows(data_dir / "case_activity.json")
    for r in (act.get("cases", []) if isinstance(act, dict) else act):
        if isinstance(r, list) and r:
            add(r[0])
    for case, d in dockets.items():
        p = add(case)
        if not p:
            continue
        flags = d.get("flags") or []
        p.update({"nos": d.get("nos") or "", "cause": d.get("cause") or "", "docket_id": d.get("docket_id"),
                  "closed": "CLOSED" in flags or bool(d.get("terminated")), "cl_attorneys": len(d.get("attorneys") or []),
                  "flags": flags, "removal": (d.get("cause") or "").startswith("28:1441") or "REMAND" in flags,
                  "pro_se_likely": (d.get("cause") or "").startswith(PRO_SE_CAUSES),
                  "mdl": bool({"OIL_SPILL", "TAXOTERE", "TAXOTERE_EYE", "IDA_CMO", "ASBEST", "MASTER"} & set(flags))})
    for p in cases.values():
        p.setdefault("closed", False)
        p.setdefault("nos", "")
        p.setdefault("cl_attorneys", 0)
        p.setdefault("removal", False)
        p.setdefault("pro_se_likely", False)
        p.setdefault("mdl", False)
    return cases


def select(cases: dict[str, dict], ia: dict[str, str] | None = None, target: int = TARGET, older: int = 6) -> list[dict]:
    """The sample: 20 cases from each filing year 2022 to 2026, chosen so that every stratum below has cases in it, plus
    `older` cases filed before 2022 whose Internet Archive item may hold a docket.json (those files stop in 2020).

    `ia` maps a case to how its Internet Archive item was found ("docket_id" or "title"), when it was.
    Strata (minimum counts across the 2022-2026 cases): open and closed in each year; CourtListener already lists
    attorneys (the structured baseline); an archive item found by docket number, by title, and none; removals; habeas and
    prisoner cases (pro se); a motion or order about counsel (enroll, withdraw, substitute, pro hac vice); MDL and mass
    cases; no nature of suit on file. Sierra Club v. Bradford is always in (the regression case)."""
    ia = ia or {}
    pool = [p for p in cases.values() if 2022 <= p["year"] <= 2026]
    for p in pool:
        p["ia"] = ia.get(p["case"], "")
    needs = [
        ("cl_attorneys", lambda p: p["cl_attorneys"] > 0, 20),
        ("ia_docket_id", lambda p: p["ia"] == "docket_id", 20),
        ("ia_title", lambda p: p["ia"] == "title", 20),
        ("ia_none", lambda p: not p["ia"], 12),
        ("removal", lambda p: p["removal"], 10),
        ("pro_se_likely", lambda p: p["pro_se_likely"], 8),
        ("counsel_motion", lambda p: p["counsel_motion"], 15),
        ("mdl", lambda p: p["mdl"], 6),
        ("no_nos", lambda p: not p["nos"], 5),
    ]
    per_year = target // 5
    chosen: dict[str, set[str]] = {}

    def take(p: dict, why: str) -> None:
        chosen.setdefault(p["case"], set()).add(why)

    if REGRESSION in cases:
        take(cases[REGRESSION], "regression")
    # Each stratum's minimum first, spread over the years in turn, then open and closed cases to fill each year.
    for name, test, want in needs:
        have = sum(1 for c in chosen if test(cases[c]))
        for year in (2022, 2023, 2024, 2025, 2026) * want:
            if have >= want:
                break
            if sum(1 for c in chosen if cases[c]["year"] == year) >= per_year:
                continue
            cand = sorted((p for p in pool if p["year"] == year and test(p) and p["case"] not in chosen),
                          key=lambda p: _rank(p["case"], name))
            if cand:
                take(cand[0], name)
                have += 1
    for year in (2022, 2023, 2024, 2025, 2026):
        for closed in (False, True):
            want = per_year // 2
            have = sum(1 for c in chosen if cases[c]["year"] == year and cases[c]["closed"] == closed)
            cand = sorted((p for p in pool if p["year"] == year and p["closed"] == closed and p["case"] not in chosen),
                          key=lambda p: _rank(p["case"], f"fill{year}{closed}"))
            for p in cand[:max(0, want - have)]:
                if sum(1 for c in chosen if cases[c]["year"] == year) < per_year:
                    take(p, "open" if not closed else "closed")
    old = sorted((p for p in cases.values() if 2017 <= p["year"] <= 2021 and ia.get(p["case"]) == "docket_id"),
                 key=lambda p: _rank(p["case"], "older"))
    for p in old[:older]:
        take(p, "older_docket_json")
    out = []
    for case in sorted(chosen):
        p = cases[case]
        out.append({"case": case, "year": p["year"], "closed": p["closed"], "nos": p["nos"], "cause": p.get("cause", ""),
                    "docket_id": p.get("docket_id"), "cl_attorneys": p["cl_attorneys"], "ia": ia.get(case, ""),
                    "strata": sorted(chosen[case] | {name for name, test, _ in needs if p.get("ia") is not None and test(p)})})
    return out


def load_pilot(path: Path = PILOT) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_pilot(data: dict, path: Path = PILOT) -> None:
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--target", type=int, default=TARGET)
    sub.add_parser("run").add_argument("--seconds", type=int, default=3600)
    sub.add_parser("report")
    args = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import counsel  # noqa: E402 - the pipeline the pilot exercises

    if args.cmd == "select":
        cases = profile()
        ia = counsel.ia_matches(DATA) if hasattr(counsel, "ia_matches") else {}
        sample = select(cases, ia, args.target)
        pilot = load_pilot()
        pilot.update({"selected": dt.datetime.now(CENTRAL).date().isoformat(), "sample": sample})
        save_pilot(pilot)
        print(f"{len(sample)} cases selected")
        return 0
    if args.cmd == "run":
        pilot = load_pilot()
        res = counsel.pilot_run([r["case"] for r in pilot.get("sample", [])], DATA, deadline=time.monotonic() + args.seconds)
        pilot["runs"] = (pilot.get("runs") or []) + [res]
        save_pilot(pilot)
        print(json.dumps(res, indent=1))
        return 0
    pilot = load_pilot()
    pilot["report"] = counsel.pilot_report([r["case"] for r in pilot.get("sample", [])], DATA)
    save_pilot(pilot)
    print(json.dumps(pilot["report"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
