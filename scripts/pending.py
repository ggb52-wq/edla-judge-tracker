"""Each district judge's pending civil cases: data/pending.json.

The Federal Judicial Center's civil file (read weekly by scripts/idb.py into data/idb_pending.json) lists every civil
case of this court pending on the day the file stands at (`as_of`, Sept. 30, 2026 for the release of Nov. 24, 2026).
The FJC replaces that file about once a quarter, so this script carries the list forward to today from the docket
entries the site already has, with no network call:

  * a case filed after `as_of` (its number is past `top`, the highest number of that year the FJC file holds, or of a
    later year) and seen in any source the site reads is added;
  * a case closed after `as_of` is taken off: its latest status entry after `as_of` is a closing entry (CLOSE_RE: an
    order dismissing the case, a final judgment, a remand order, a transfer out of the district, the clerk's
    "Terminate Civil Case"), or CourtListener lists a termination date after `as_of`;
  * a case reopened after `as_of` (REOPEN_RE) whose latest status entry is the reopening is added back.

Closing and reopening entries from the court's RSS feed are kept here (`events`), because data/feed.json keeps 14 days
and the orders file keeps only orders. A party's notice or stipulation of dismissal, and an order on a motion to
remand, count only under the conditions stated at PARTY_RE and REMAND_RE. The judge of each case is the
district judge named on the latest dated entry on file, else in the judges' CJRA report, else on the Westlaw list, else in
CourtListener's record; a
member case of a multidistrict litigation without one goes to the judge with most of that MDL's member cases.

Checked on Dec. 22, 2026 against the FJC file itself: of 48 cases with a closing entry from Sept. 17 to Sept. 25, 2026,
46 were closed in the FJC file of Sept. 30; of 92 cases the FJC file closed from Sept. 17 to 30, 66 had a closing entry
on file (most of the rest closed on a party's notice or an order on a motion). So the carried-forward count runs above
the court's own as the months pass, and the next FJC release resets it. Every one of the 128 cases the judges reported
pending more than three years in the CJRA report of Sept. 30, 2026 is in the FJC's list.

Case names, party names, and docket text come from whoever files: they are kept as plain text, never followed.

Run: python scripts/pending.py [--feed FILE ...]   (FILE: saved copies of data/feed.json to read closing entries from)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

CLOSE_RE = re.compile(
    r"Order Dismissing Case|^Judgment\b(?!\s+under\s+Rule\s+54)(?!\s*-\s*Attorney)(?!\s+on\s+the\s+Pleadings)|^Judgment - (?:Default|Consent)\b"
    r"|Stipulation and Order of Dismissal|Case Transferred Out|Order Remanding Case to (?:State Court|Other Agency)"
    r"|Terminate Civil Case", re.I)
REOPEN_RE = re.compile(r"Order Reopening Case|Case Reopened", re.I)
# A party's notice or stipulation of dismissal closes the case only when it dismisses every claim, which the event name
# does not say: of 54 such entries in the feed from Oct. 18 to Dec. 22, 2026, 21 were followed by other filings in the
# case. One counts as closing (kind "p") only when no other docket entry in the case follows it and it is PARTY_DAYS old.
PARTY_RE = re.compile(r"^(?:Notice of Voluntary Dismissal|Stipulation of Dismissal)$", re.I)
PARTY_DAYS = 14
# An order on a motion to remand closes the case only when it grants the motion (outcomes.json).
REMAND_RE = re.compile(r"Order on Motion to Remand to State Court", re.I)
CASE_RE = re.compile(r"^(\d):(\d\d)-cv-(\d{5})$")
MAX_EVENTS = 20000


def status_kind(event: str) -> str:
    """"c" for an entry that closes the case, "r" for one that reopens it, "p" for a party's notice or stipulation of
    dismissal, "m" for an order on a motion to remand, "" for any other. A reopening named in the same entry as a
    closing wins (an order lifting a stay and reopening the case)."""
    e = event or ""
    if REOPEN_RE.search(e):
        return "r"
    if CLOSE_RE.search(e):
        return "c"
    if PARTY_RE.search(e.strip()):
        return "p"
    return "m" if REMAND_RE.search(e) else ""


def load(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return default


def num_key(case: str):
    """"2:26-cv-02214" -> (26, 2214); None for a number of another shape."""
    m = CASE_RE.match(case or "")
    return (int(m.group(2)), int(m.group(3))) if m else None


def is_after_top(case: str, top: str) -> bool:
    """True when the case number comes after the FJC file's highest number of its year (a case filed later)."""
    a, b = num_key(case), num_key(top)
    if not a or not b:
        return False
    return a[0] > b[0] if a[0] != b[0] else a[1] > b[1]


def title_of(r: dict) -> str:
    """"LANDRY v. CSX TRANSPORTATION, INC." from the FJC's party fields, words in title case."""
    def tc(s: str) -> str:
        return " ".join(w if len(w) <= 3 and w.isupper() and w in ("LLC", "INC", "USA", "LLP", "CO") else w.capitalize() for w in s.split())
    p, d = (r.get("plt") or "").strip(), (r.get("def") or "").strip()
    return (tc(p) + " v. " + tc(d)) if p and d else tc(p or d)


def merge_events(old: list, feed: list[dict], orders: list[dict], floor: str) -> list:
    """Status entries after `floor` as [case, date, kind, event, doc], one per case, doc, and event, sorted."""
    seen = {}
    for r in old:  # read again, so a change to the patterns reaches the entries already kept
        k = status_kind(r[3]) if len(r) == 5 else ""
        if k and r[1] > floor:
            seen[(r[0], r[4], r[3])] = [r[0], r[1], k, r[3], r[4]]
    for r in feed:
        k = status_kind(r.get("event", ""))
        date = (r.get("at") or "")[:10]
        if k and r.get("case") and date > floor:
            seen.setdefault((r["case"], str(r.get("doc", "")), r["event"]), [r["case"], date, k, r["event"][:120], str(r.get("doc", ""))])
    for r in orders:
        k = status_kind(r.get("event", ""))
        if k and r.get("case") and r.get("date", "") > floor:
            seen.setdefault((r["case"], str(r.get("doc", "")), r["event"]), [r["case"], r["date"], k, r["event"][:120], str(r.get("doc", ""))])
    return sorted(seen.values(), key=lambda r: (r[1], r[0], r[4]))[-MAX_EVENTS:]


def judges_of(D: dict) -> dict:
    """Case -> the district judge named on its latest dated entry, else on the Westlaw list, else in CourtListener's record."""
    codes = {j["code"] for j in D["judges"]}
    best: dict[str, tuple[str, str]] = {}

    def put(case, judge, date):
        if judge in codes and case and date >= best.get(case, ("", ""))[0]:
            best[case] = (date, judge)
    for name in ("orders", "opinions", "motions"):
        for r in D[name]:
            put(r.get("case"), r.get("judge"), r.get("date", ""))
    for r in D["feed"]:
        put(r.get("case"), r.get("judge"), (r.get("at") or "")[:10])
    for c, j, d in (D["case_activity"].get("cases") or []):
        put(c, j, d)
    out = {c: j for c, (d, j) in best.items()}
    # The judges' own CJRA report names the judge of every case pending more than three years (data/cjra.json).
    for r in (D.get("cjra") or {}).get("cases") or []:
        if r.get("case") not in out and r.get("judge") in codes:
            out[r["case"]] = r["judge"]
    for c, v in (D["westlaw"].get("lists") or {}).items():
        if c not in out and v.get("judge") in codes:
            out[c] = v["judge"]
    for r in D["dockets"]:
        if r.get("case") not in out and r.get("judge") in codes:
            out[r["case"]] = r["judge"]
    return out


def titles_of(D: dict) -> dict:
    out = {}
    for c, v in (D["westlaw"].get("lists") or {}).items():
        if v.get("title"):
            out[c] = v["title"]
    for name in ("orders", "opinions", "motions", "feed"):
        for r in D[name]:
            if r.get("case") and r.get("title") and r["case"] not in out:
                out[r["case"]] = r["title"]
    return out


def build(D: dict, old: dict, today: str) -> dict:
    """data/pending.json from the loaded files (D) and the last copy (old)."""
    P = D["idb_pending"]
    as_of, base = P.get("as_of", ""), {r["case"]: r for r in P.get("rows", [])}
    if not as_of or not base:
        return {**old, "built": today} if old else {}
    top = max((c for c in base if num_key(c) and num_key(c)[0] == int(as_of[2:4])), key=num_key, default="")
    top = P.get("top") or top
    events = merge_events(old.get("events", []) if old.get("as_of") == as_of else [], D["feed"], D["orders"], as_of)
    # The latest status entry of each case. A remand order counts once outcomes.json reads it as granted; a party's
    # dismissal once nothing follows it (case_activity.json's latest entry is the same day or earlier) for PARTY_DAYS.
    oc = {(r.get("case"), str(r.get("doc"))): r.get("outcome", "") for r in D.get("outcomes", [])}
    latest = {c: d for c, _, d in (D["case_activity"].get("cases") or [])}
    old_enough = (dt.date.fromisoformat(today) - dt.timedelta(days=PARTY_DAYS)).isoformat()
    last: dict[str, list] = {}
    for r in events:
        if r[2] == "m":
            if oc.get((r[0], r[4])) != "granted":
                continue
            r = [r[0], r[1], "c", r[3], r[4]]
        elif r[2] == "p":
            if r[1] > old_enough or latest.get(r[0], "") > r[1]:
                continue
            r = [r[0], r[1], "c", r[3], r[4]]
        last[r[0]] = r
    # Status entries the orders and the feed did not show: CourtListener's termination date.
    for r in D["dockets"]:
        t = r.get("terminated") or ""
        if t > as_of and t <= today and (r["case"] not in last or last[r["case"]][1] < t):
            last[r["case"]] = [r["case"], t, "c", "Terminated (CourtListener)", ""]
    known = set()
    for name in ("orders", "opinions", "motions", "feed"):
        known.update(r.get("case", "") for r in D[name])
    known.update(c for c, _, _ in (D["case_activity"].get("cases") or []))
    known.update((D["westlaw"].get("lists") or {}).keys())
    known.update(r.get("case", "") for r in D["dockets"])
    filed = {c: v.get("filed", "") for c, v in (D["westlaw"].get("lists") or {}).items()}
    filed.update({r["case"]: r["filed"] for r in D["dockets"] if r.get("filed")})
    judge, title = judges_of(D), titles_of(D)
    nos_dk = {r["case"]: r.get("nos", "") for r in D["dockets"] if r.get("nos")}
    rows, closed = [], []
    for c in sorted(set(base) | {c for c in known if CASE_RE.match(c or "") and is_after_top(c, top)} | {c for c, r in last.items() if r[2] == "r"}):
        st = last.get(c)
        src = "f" if c in base else "r" if st and st[2] == "r" and not is_after_top(c, top) else "n"
        if st and st[2] == "c":
            if c in base:
                closed.append([c, st[1], st[3], judge.get(c, "")])
            continue
        b = base.get(c, {})
        row = [c, judge.get(c, ""), title.get(c) or title_of(b), b.get("filed") or filed.get(c, ""), b.get("nos") or nos_dk.get(c, ""), src]
        if b.get("mdl"):
            row.append(b["mdl"])
        rows.append(row)
    # A member case of a multidistrict litigation goes to the judge who has most of the MDL's member cases on file.
    by_mdl: dict = {}
    for r in rows:
        if len(r) > 6 and r[1]:
            by_mdl.setdefault(r[6], {}).setdefault(r[1], 0)
            by_mdl[r[6]][r[1]] += 1
    for r in rows:
        if len(r) > 6 and not r[1] and by_mdl.get(r[6]):
            r[1] = max(by_mdl[r[6]].items(), key=lambda kv: kv[1])[0]
    return {"v": 1, "built": today, "as_of": as_of, "fjc_modified": P.get("modified", ""), "fjc_pending": len(base), "top": top,
            "cases": rows, "closed": sorted(closed, key=lambda r: (r[1], r[0])), "events": events}


def save(path: Path, obj: dict) -> None:
    """One case or entry per line, so a day's diff shows only what changed."""
    head = json.dumps({k: v for k, v in obj.items() if k not in ("cases", "closed", "events")}, ensure_ascii=False, separators=(",", ":"))[:-1]
    part = lambda k: ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in obj.get(k, []))  # noqa: E731
    path.write_text(head + ',"cases":[\n' + part("cases") + '\n],"closed":[\n' + part("closed") + '\n],"events":[\n' + part("events") + "\n]}\n", encoding="utf-8")


def load_all(data: Path = DATA, extra_feed: list[dict] | None = None) -> dict:
    return {
        "idb_pending": load(data / "idb_pending.json", {}), "judges": load(data / "judges.json", []),
        "orders": load(data / "orders.json", []), "opinions": load(data / "opinions.json", []), "motions": load(data / "motions.json", []),
        "feed": load(data / "feed.json", []) + (extra_feed or []), "case_activity": load(data / "case_activity.json", {}),
        "westlaw": load(data / "counsel_westlaw.json", {}), "dockets": load(data / "dockets.json", []),
        "outcomes": load(data / "outcomes.json", []), "cjra": load(data / "cjra.json", {}),
    }


def update(data: Path = DATA, today: str | None = None, extra_feed: list[dict] | None = None) -> dict:
    today = today or dt.date.today().isoformat()
    path = data / "pending.json"
    old = load(path, {})
    out = build(load_all(data, extra_feed), old, today)
    if out:
        save(path, out)
    return out


def main(argv: list[str]) -> int:
    extra = []
    for i, a in enumerate(argv):
        if a == "--feed":
            extra.extend(load(Path(argv[i + 1]), []))
    out = update(extra_feed=extra)
    if not out:
        print("No FJC pending list on file (data/idb_pending.json); run scripts/idb.py first.")
        return 0
    print(f"{len(out['cases'])} cases pending ({out['fjc_pending']} in the FJC file as of {out['as_of']}, {len(out['closed'])} of them closed since); "
          f"{sum(1 for r in out['cases'] if not r[1])} without a judge on file; {len(out['events'])} status entries kept")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
