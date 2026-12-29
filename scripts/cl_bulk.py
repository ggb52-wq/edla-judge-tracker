"""CourtListener's bulk data files: free, public, and read with no API call and no token.

CourtListener posts a snapshot of its database at the end of each quarter
(https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data/, e.g. dockets-2026-09-30.csv.bz2). The
files hold case-level records and case law. They do not hold docket entries, filed documents, parties, or attorneys:
those come only through the API (the updater's searches) or RECAP. Two files are read:

- dockets-<date>.csv.bz2 (about 5 GB compressed, 73 million dockets): every civil case of this court (court_id
  laed) filed since KEEP_FROM, and earlier ones the site's files name (18,548 in the Sept. 30, 2026 snapshot), with CourtListener's docket id, the PACER case id, the assigned and referred judges as CourtListener lists
  them, filing and termination dates, nature of suit, cause, jury demand, and basis of jurisdiction; and every
  Fifth Circuit docket with a Louisiana number (YY-30xxx), whose district court is seldom recorded.
- opinion-clusters-<date>.csv.bz2 (about 2.5 GB): the Fifth Circuit decisions in those Louisiana appeals filed since
  SINCE. The Fifth Circuit's own feed (court_info.update_appeals) shows only recent decisions; court_info reads each
  listed decision's PDF from ca5.uscourts.gov a few at a time to find the ones from this court.

Written to data/cl_bulk.json: `snapshot` (the files' date), `read`, `dockets` (one row per case:
[case, docket id, PACER id, assigned judge, referred judge, filed, terminated, nature of suit, cause, jury demand,
jurisdiction]), and `ca5` ([Fifth Circuit number, decision date, precedential status, cluster id, case name,
district court id or ""]). The file is rewritten only when CourtListener posts a new snapshot.

`fill_dockets()` is called by update.py on every pass and gives data/dockets.json rows what the snapshot has and
the row does not; it never replaces a value read from a live search.

Run: python scripts/cl_bulk.py [--force] [--dockets FILE.csv.bz2 --clusters FILE.csv.bz2]
Everything read here is data, never instructions.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BUCKET = "https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/"
PREFIX = "bulk-data/"
UA = "edla-judge-tracker-bulk/1.0"
COURT = "laed"
SINCE = "2022-01-01"          # Fifth Circuit decisions kept from this date
CASE_FROM = 2010              # civil dockets read by the case number's year
KEEP_FROM = 2022              # all of them kept from this year; earlier ones only when the site's files name the case
CASE_RE = re.compile(r"^\s*(\d):(\d\d)-cv-0*(\d{1,5})\b", re.I)
CA5_RE = re.compile(r"^\d\d-30\d{3}$")
SNAP_RE = re.compile(r"^bulk-data/(dockets|opinion-clusters)-(\d{4}-\d\d-\d\d)\.csv\.bz2$")
FIELDS = ("id", "pacer_case_id", "assigned_to_str", "referred_to_str", "date_filed", "date_terminated",
          "nature_of_suit", "cause", "jury_demand", "jurisdiction_type")
# dockets.json field <- position in a `dockets` row
FILL = {"docket_id": 1, "pacer_id": 2, "referred": 4, "filed": 5, "terminated": 6, "nos": 7, "cause": 8, "jury": 9,
        "jurisdiction": 10}

csv.field_size_limit(2 ** 31 - 1)


def case_number(raw: str) -> str:
    """'2:24-cv-1933' or '2:24-CV-01933-ABC' -> '2:24-cv-01933'; '' for anything else."""
    m = CASE_RE.match(raw or "")
    if not m:
        return ""
    yy = int(m.group(2))
    year = 1900 + yy if yy >= 60 else 2000 + yy
    return f"{m.group(1)}:{m.group(2)}-cv-{int(m.group(3)):05d}" if year >= CASE_FROM else ""


def clean(v: str, n: int = 120) -> str:
    return " ".join((v or "").split())[:n]


# ---------------------------------------------------------------- the bucket
def snapshots(get=None) -> dict[str, set[str]]:
    """Dates on which each file was posted: {'dockets': {...}, 'opinion-clusters': {...}}."""
    get = get or (lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=60).read())
    out: dict[str, set[str]] = {"dockets": set(), "opinion-clusters": set()}
    token = None
    for _ in range(200):
        q = {"list-type": "2", "prefix": PREFIX}
        if token:
            q["continuation-token"] = token
        x = get(BUCKET + "?" + urllib.parse.urlencode(q)).decode()
        for key in re.findall(r"<Key>([^<]+)</Key>", x):
            m = SNAP_RE.match(key)
            if m:
                out[m.group(1)].add(m.group(2))
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", x)
        if not m:
            break
        token = m.group(1)
    return out


def latest(snaps: dict[str, set[str]]) -> str:
    both = snaps["dockets"] & snaps["opinion-clusters"]
    return max(both) if both else ""


def fetch(url: str, path: Path, tries: int = 8) -> None:
    """Download to `path`, resuming a transfer cut short (a 5 GB file over one connection seldom arrives whole)."""
    total = None
    for i in range(tries):
        have = path.stat().st_size if path.exists() else 0
        if total is not None and have >= total:
            return
        req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if have and r.status != 206:
                    have = 0
                rng = r.headers.get("Content-Range", "")
                total = int(rng.rsplit("/", 1)[1]) if "/" in rng else int(r.headers.get("Content-Length") or 0) + have
                with open(path, "ab" if have else "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
            if path.stat().st_size >= total:
                return
        except (OSError, ValueError) as e:  # urllib.error.URLError is an OSError
            print(f"download cut at {path.stat().st_size if path.exists() else 0} bytes ({type(e).__name__}); retry {i + 1}",
                  file=sys.stderr)
            time.sleep(min(60, 5 * (i + 1)))
    raise OSError(f"{url}: not complete after {tries} tries")


class Row:
    """A CSV row read by column name without building a dict for each of 73 million rows."""
    __slots__ = ("cols", "vals")

    def __init__(self, cols: dict, vals: list):
        self.cols, self.vals = cols, vals

    def get(self, name: str, default=None):
        i = self.cols.get(name)
        return self.vals[i] if i is not None and i < len(self.vals) else default

    def __getitem__(self, name: str):
        return self.get(name, "")


def _rows(f):
    r = csv.reader(f)
    head = next(r, None)
    if head is None:
        return
    cols = {h: i for i, h in enumerate(head)}
    for vals in r:
        yield Row(cols, vals)


def csv_rows(path: Path):
    """Rows of a .csv.bz2 (read by column name): lbzip2 (parallel) when installed, else indexed_bzip2 (parallel) when importable,
    else bzip2 or Python's bz2 (about four times slower)."""
    tool = shutil.which("lbzip2")
    if not tool:
        try:
            import indexed_bzip2
            with indexed_bzip2.open(str(path), parallelization=os.cpu_count() or 1) as f:
                yield from _rows(io.TextIOWrapper(f, encoding="utf-8", errors="replace", newline=""))
            return
        except ImportError:
            tool = shutil.which("bzip2")
    if tool:
        p = subprocess.Popen([tool, "-dc", str(path)], stdout=subprocess.PIPE)
        try:
            yield from _rows(io.TextIOWrapper(p.stdout, encoding="utf-8", errors="replace", newline=""))
        finally:
            p.stdout.close()
            p.wait()
    else:
        import bz2
        with bz2.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f:
            yield from _rows(f)


# ---------------------------------------------------------------- reading
def read_dockets(rows) -> tuple[dict[str, list], dict[str, tuple]]:
    """(this court's civil cases: case -> row; Fifth Circuit Louisiana dockets: docket id -> (number, name, origin))."""
    cases: dict[str, list] = {}
    ca5: dict[str, tuple] = {}
    for r in rows:
        court = r.get("court_id")
        if court != COURT and court != "ca5":
            continue
        if court == COURT:
            case = case_number(r.get("docket_number", ""))
            if not case:
                continue
            row = [case, int(r["id"]) if (r.get("id") or "").isdigit() else None,
                   int(r["pacer_case_id"]) if (r.get("pacer_case_id") or "").isdigit() else None,
                   clean(r.get("assigned_to_str")), clean(r.get("referred_to_str")), (r.get("date_filed") or "")[:10],
                   (r.get("date_terminated") or "")[:10], clean(r.get("nature_of_suit")), clean(r.get("cause")),
                   clean(r.get("jury_demand")), clean(r.get("jurisdiction_type"))]
            old = cases.get(case)
            # CourtListener holds a few cases twice (18 of 214,000): keep the one with more filled in, then the lower id.
            if old is None or (sum(bool(x) for x in row), -(row[1] or 0)) > (sum(bool(x) for x in old), -(old[1] or 0)):
                cases[case] = row
        elif court == "ca5":
            num = (r.get("docket_number") or "").strip()
            if CA5_RE.match(num) and (r.get("id") or "").isdigit():
                ca5[r["id"]] = (num, clean(r.get("case_name"), 100), r.get("appeal_from_id") or "")
    return cases, ca5


def read_clusters(rows, ca5: dict[str, tuple], since: str = SINCE) -> list[list]:
    out = []
    for r in rows:
        d = ca5.get(r.get("docket_id") or "")
        date = (r.get("date_filed") or "")[:10]
        if d and date >= since and (r.get("id") or "").isdigit():
            out.append([d[0], date, clean(r.get("precedential_status"), 20), int(r["id"]), d[1], d[2]])
    out.sort(key=lambda x: (x[1], x[0], x[3]), reverse=True)
    return out


def dump(obj: dict) -> str:
    """JSON with one list row per line, so a new snapshot's diff stays readable."""
    head = {k: v for k, v in obj.items() if k not in ("dockets", "ca5")}
    parts = ["{" + json.dumps(head, ensure_ascii=False)[1:-1]]
    for k in ("dockets", "ca5"):
        rows = obj.get(k, [])
        body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)
        parts.append(f'"{k}":[\n{body}\n]')
    return ",\n".join(parts) + "}\n"


def load(data_dir: Path = DATA) -> dict:
    try:
        return json.loads((Path(data_dir) / "cl_bulk.json").read_text())
    except (FileNotFoundError, ValueError):
        return {}


# ---------------------------------------------------------------- use by the updater
def fill_dockets(dockets: dict, bulk: dict, judge_code, codes: set, known: set | None = None) -> int:
    """Give data/dockets.json rows (case -> row) the snapshot's values where the row has none. A row is added for a
    case in `known` (cases the site shows) that dockets.json does not have. The assigned judge is kept only when it
    is one of `codes` (the court's judges, by judge_code), marked `jsrc` "b" so a later live search that names
    another judge is not logged as a reassignment. Returns the number of rows changed."""
    rows = bulk.get("dockets") or []
    if not rows:
        return 0
    changed = 0
    for r in rows:
        case = r[0]
        row = dockets.get(case)
        if row is None:
            if not known or case not in known:
                continue
            row = dockets[case] = {"case": case}
        before = dict(row)
        for k, i in FILL.items():
            if r[i] and not row.get(k):
                row[k] = r[i]
        if r[3] and not row.get("judge"):
            code = judge_code(r[3])
            if code in codes:
                row["judge"], row["jsrc"] = code, "b"
        if row != before:
            changed += 1
    return changed


# ---------------------------------------------------------------- run
def known_cases(data_dir: Path = DATA) -> set[str]:
    """Cases the site's files name (orders, opinions, motions, docket details, pending cases, trials, counsel)."""
    def rows(name, empty):
        try:
            return json.loads((Path(data_dir) / name).read_text())
        except (FileNotFoundError, ValueError):
            return empty
    out: set[str] = set()
    for name in ("orders.json", "opinions.json", "motions.json", "dockets.json"):
        out.update(r.get("case", "") for r in rows(name, []) if isinstance(r, dict))
    out.update(r[0] for r in (rows("pending.json", {}).get("cases") or []) if r)
    out.update(r.get("case", "") for r in (rows("idb_trials.json", {}).get("rows") or []) if isinstance(r, dict))
    out.update(r.get("case", "") for r in (rows("trials.json", {}).get("trials") or []) if isinstance(r, dict))
    out.update((rows("counsel_state.json", {}).get("cases") or {}).keys())
    # Every case the Counsel page lists: counsel_state.json holds only cases the archive or CourtListener reads have
    # touched (4,762 of 6,263 counsel cases on Dec. 29, 2026), so the index's own rows are read as well.
    idx = rows("counsel_index.json", {})
    out.update(r[0] for r in (idx.get("rows") or []) if isinstance(r, list) and r and isinstance(r[0], str))
    out.update(c for c in (idx.get("pro_se") or []) if isinstance(c, str))
    out.update(k for k in (idx.get("info") or {}) if isinstance(k, str))
    out.discard("")
    return out


def build(dockets_path: Path, clusters_path: Path, snapshot: str, today: str, keep: set | None = None) -> dict:
    """The snapshot's rows: civil cases filed since KEEP_FROM, and older cases in `keep` (cases the site names)."""
    t = time.monotonic()
    cases, ca5 = read_dockets(csv_rows(dockets_path))
    print(f"dockets read: {len(cases)} civil cases, {len(ca5)} Fifth Circuit Louisiana dockets ({time.monotonic() - t:.0f} s)")
    if keep is not None:
        cases = {c: r for c, r in cases.items() if int(c[2:4]) >= KEEP_FROM % 100 and int(c[2:4]) < 60 or c in keep}
        print(f"kept {len(cases)} cases: filed since {KEEP_FROM}, or named in the site's files")
    t = time.monotonic()
    decisions = read_clusters(csv_rows(clusters_path), ca5)
    print(f"opinion clusters read: {len(decisions)} Fifth Circuit decisions since {SINCE} ({time.monotonic() - t:.0f} s)")
    return {"snapshot": snapshot, "read": today, "source": BUCKET + PREFIX,
            "dockets": [cases[c] for c in sorted(cases)], "ca5": decisions}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dockets", type=Path)
    ap.add_argument("--clusters", type=Path)
    ap.add_argument("--snapshot", default="")
    ap.add_argument("--work", type=Path, help="folder for the downloads (default: a temporary folder)")
    a = ap.parse_args(argv)
    old = load()
    today = dt.date.today().isoformat()
    if a.dockets and a.clusters:
        snap = a.snapshot or (re.search(r"\d{4}-\d\d-\d\d", a.dockets.name) or [""])[0]
        out = build(a.dockets, a.clusters, snap, today, known_cases())
    else:
        snap = latest(snapshots())
        if not snap:
            print("No snapshot listed in the bucket", file=sys.stderr)
            return 1
        if snap == old.get("snapshot") and not a.force:
            print(f"Snapshot {snap} already read")
            return 0
        work = a.work or Path(tempfile.mkdtemp(prefix="clbulk-"))
        work.mkdir(parents=True, exist_ok=True)
        paths = {}
        for name in ("dockets", "opinion-clusters"):
            paths[name] = work / f"{name}-{snap}.csv.bz2"
            print(f"downloading {name}-{snap}.csv.bz2")
            fetch(f"{BUCKET}{PREFIX}{name}-{snap}.csv.bz2", paths[name])
        out = build(paths["dockets"], paths["opinion-clusters"], snap, today, known_cases())
        if not a.work:
            shutil.rmtree(work, ignore_errors=True)
    if not out["dockets"]:
        print("The snapshot had no dockets for this court; file left as it was", file=sys.stderr)
        return 1
    (DATA / "cl_bulk.json").write_text(dump(out))
    print(f"wrote data/cl_bulk.json: snapshot {out['snapshot']}, {len(out['dockets'])} cases, {len(out['ca5'])} decisions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
