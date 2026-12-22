"""Trials in terminated civil cases, from the Federal Judicial Center's Integrated Database (IDB): data/idb_trials.json.

The FJC posts every federal civil case since 1988 as one public file (cv88on.zip, about 330 MB, tab-delimited, replaced
each quarter, sometimes under a new name such as cv88on_0.zip, so the address is read from the FJC's page). There is no
API, so this script asks the server for the file's Last-Modified date and, only when that has
changed, downloads the file, reads it straight out of the zip, and keeps this court's rows (DISTRICT 3L) terminated on
or after SINCE whose disposition is a jury verdict (DISP 7), a directed verdict (8), or a court trial (9). The zip is
never kept. Free, public, no key; no CourtListener or PACER use. Run weekly by .github/workflows/idb.yml.

The same read keeps every case of this court that the file lists as pending (STATUSCD "S", TAPEYEAR 2099, TERMDATE
01/01/1900) in data/idb_pending.json, with `as_of`, the latest filing or termination date the file holds for this court
(the day the file's count of pending cases stands at). scripts/pending.py carries that list forward to today.

The clerk's closing codes are the source, so a row is marked `trial` only when it carries a trial date or a trial-stage
procedural code (PROCPROG 6 to 9); the rest (a prisoner complaint closed as "directed verdict") are kept and marked
otherwise. The public file has no judge. Party names come from whoever filed: they are stored as plain text, never
followed as instructions.

Run: python scripts/idb.py [--force] [--file cv88on.zip]
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
URL = "https://www.fjc.gov/sites/default/files/idb/textfiles/cv88on.zip"
PAGE = "https://www.fjc.gov/research/idb/civil-cases-filed-terminated-and-pending-sy-1988-present"
USER_AGENT = "edla-judge-tracker (github.com/ggb52-wq/edla-judge-tracker)"
# The FJC renames the file when it replaces it: cv88on.zip became cv88on_0.zip on Nov. 24, 2026, the old address answered
# 404, and the weekly run reported "could not reach the file" and finished green. The address is now read from the FJC's
# page; only a link of this exact shape on the FJC's own site is followed.
FILE_RE = re.compile(r'href="(https://www\.fjc\.gov/sites/default/files/idb/textfiles/cv88on(?:_\d{1,3})?\.zip)"')
DISTRICT = "3L"            # the IDB's code for the Eastern District of Louisiana
SINCE = "2020-01-01"       # terminations on or after this day
DISPOSITIONS = {"7": "jury", "8": "directed", "9": "bench"}
TRIAL_STAGES = {"6", "7", "8", "9"}     # PROCPROG: during or after a court trial or a jury trial
MAX_ROWS = 5000
MAX_PENDING = 20000


def iso(mdy: str) -> str:
    """"06/27/2022" -> "2022-06-27"; "" for a blank or malformed date."""
    try:
        return dt.datetime.strptime((mdy or "").strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return ""


def _int(v: str):
    try:
        n = int((v or "").strip())
    except ValueError:
        return None
    return None if n < 0 else n     # -8 is the IDB's "missing"


def case_number(office: str, docket: str) -> str:
    """OFFICE 2 and DOCKET 2100872 -> "2:21-cv-00872"; "" when the docket is not seven digits."""
    d = (docket or "").strip()
    o = (office or "").strip()
    if not (d.isdigit() and len(d) == 7 and o.isdigit()):
        return ""
    return f"{o}:{d[:2]}-cv-{d[2:]}"


def row_of(r: dict) -> dict | None:
    """One kept row from an IDB record, or None when the record is not one this file keeps."""
    if (r.get("DISTRICT") or "").strip() != DISTRICT or (r.get("DISP") or "").strip() not in DISPOSITIONS:
        return None
    term = iso(r.get("TERMDATE", ""))
    case = case_number(r.get("OFFICE", ""), r.get("DOCKET", ""))
    if not case or term < SINCE:
        return None
    began, ended = iso(r.get("TRIBEGAN", "")), iso(r.get("TRIALEND", ""))
    stage = (r.get("PROCPROG") or "").strip()
    out = {
        "case": case, "filed": iso(r.get("FILEDATE", "")), "term": term, "kind": DISPOSITIONS[r["DISP"].strip()],
        "trial": bool(began or ended or stage in TRIAL_STAGES),
        "began": began, "ended": ended, "stage": _int(stage), "origin": _int(r.get("ORIGIN", "")),
        "plt": (r.get("PLT") or "").strip()[:60], "def": (r.get("DEF") or "").strip()[:60],
        "judgment": _int(r.get("JUDGMENT", "")), "noj": _int(r.get("NOJ", "")), "amount": _int(r.get("AMTREC", "")),
        "demanded": _int(r.get("DEMANDED", "")), "nos": _int(r.get("NOS", "")), "juris": _int(r.get("JURIS", "")),
        "jury": (r.get("JURY") or "").strip() if (r.get("JURY") or "").strip() in ("B", "P", "D", "N") else "",
        "prose": _int(r.get("PROSE", "")), "classact": 1 if (r.get("CLASSACT") or "").strip() == "1" else 0,
        "joined": iso(r.get("DJOINED", "")), "pretrial": iso(r.get("PRETRIAL", "")),
    }
    return {k: v for k, v in out.items() if v not in ("", None) or k in ("plt", "def")}


def pending_of(r: dict) -> dict | None:
    """A pending case from an IDB record ({case, filed, nos, origin, mdl, plt, def, ...}), or None when it is not one."""
    if (r.get("DISTRICT") or "").strip() != DISTRICT or (r.get("STATUSCD") or "").strip() != "S":
        return None
    case = case_number(r.get("OFFICE", ""), r.get("DOCKET", ""))
    if not case:
        return None
    out = {"case": case, "filed": iso(r.get("FILEDATE", "")), "nos": _int(r.get("NOS", "")), "origin": _int(r.get("ORIGIN", "")),
           "mdl": _int(r.get("MDLDOCK", "")), "plt": (r.get("PLT") or "").strip()[:60], "def": (r.get("DEF") or "").strip()[:60],
           "juris": _int(r.get("JURIS", "")), "prose": _int(r.get("PROSE", "")), "classact": 1 if (r.get("CLASSACT") or "").strip() == "1" else 0}
    return {k: v for k, v in out.items() if v not in ("", None, 0) or k in ("plt", "def")}


def read_lines(lines, pending: list | None = None, dates: list | None = None) -> list[dict]:
    """Kept rows from the file's lines (header first, tab-delimited). A line is split only when it is this court's.
    With `pending`, this court's pending cases are appended to it; with `dates`, the latest filing or termination date
    this court's rows hold is put in dates[0], and its highest case number of that date's year in dates[1]."""
    header = None
    rows = []
    mark = "\t" + DISTRICT + "\t"
    for line in lines:
        if header is None:
            header = [h.strip().strip('"').upper() for h in line.rstrip("\r\n").split("\t")]
            if "DISTRICT" not in header or "DISP" not in header:
                raise ValueError("not the IDB civil layout: " + line[:120])
            continue
        if mark not in line[:16]:
            continue
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) != len(header):
            continue
        rec = dict(zip(header, parts))
        if dates is not None:
            if not dates:
                dates[:] = ["", "", {}]
            for d in (iso(rec.get("FILEDATE", "")), iso(rec.get("TERMDATE", ""))):
                if d > dates[0] and d < "2099":
                    dates[0] = d
            c = case_number(rec.get("OFFICE", ""), rec.get("DOCKET", ""))
            if c and c[-5:] > dates[2].get(c[2:4], "")[-5:]:
                dates[2][c[2:4]] = c
            dates[1] = dates[2].get(dates[0][2:4], "")
        if pending is not None:
            p = pending_of(rec)
            if p and len(pending) < MAX_PENDING:
                pending.append(p)
        row = row_of(rec)
        if row:
            rows.append(row)
            if len(rows) >= MAX_ROWS and pending is None:
                break
    rows.sort(key=lambda r: (r["term"], r["case"], r.get("filed", "")))
    return rows


def read_zip(path: Path, pending: list | None = None, dates: list | None = None) -> list[dict]:
    with zipfile.ZipFile(path) as z:
        name = next((i.filename for i in z.infolist() if i.filename.lower().endswith(".txt")), None)
        if name is None:
            raise ValueError("no .txt file in the zip")
        with z.open(name) as raw:
            return read_lines(io.TextIOWrapper(raw, encoding="latin-1", newline=""), pending, dates)


def file_url(page_html: str | None = None) -> str:
    """The file's current address, from the link on the FJC's page; the fixed address when the page cannot be read."""
    if page_html is None:
        try:
            req = urllib.request.Request(PAGE, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                page_html = r.read(2_000_000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - the fixed address is tried instead
            return URL
    found = FILE_RE.search(page_html)
    return found.group(1) if found else URL


def last_modified(url: str = URL) -> str:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.headers.get("Last-Modified", "") or r.headers.get("Content-Length", "")


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)


def save(path: Path, data: dict) -> None:
    rows = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in data["rows"])
    head = json.dumps({k: v for k, v in data.items() if k != "rows"}, ensure_ascii=False, separators=(",", ":"))[:-1]
    path.write_text(head + ',"rows":[\n' + rows + "\n]}\n", encoding="utf-8")


def today_iso() -> str:
    return dt.date.today().isoformat()


def main(argv: list[str]) -> int:
    path = DATA / "idb_trials.json"
    try:
        old = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        old = {}
    local = Path(argv[argv.index("--file") + 1]) if "--file" in argv else None
    url = file_url()
    try:
        stamp = last_modified(url)
    except urllib.error.HTTPError as e:
        print(f"Could not reach the FJC file at {url}: {e}", flush=True)
        # Not found means the file has moved and the page did not give its new address: fail the run so that it is seen.
        return 1 if e.code == 404 else 0
    except Exception as e:  # noqa: BLE001 - keep the last copy when the FJC's site is down
        print(f"Could not reach the FJC file: {e}", flush=True)
        return 0
    ppath = DATA / "idb_pending.json"
    if old.get("modified") == stamp and old.get("since") == SINCE and ppath.exists() and "--force" not in argv:
        print(f"FJC file unchanged ({stamp}).", flush=True)
        return 0
    tmp = None
    try:
        if local is None:
            fd, name = tempfile.mkstemp(suffix=".zip")
            os.close(fd)
            tmp = Path(name)
            print(f"Downloading {url} ({stamp})", flush=True)
            download(url, tmp)
        pending, dates = [], []
        rows = read_zip(local or tmp, pending, dates)
    except Exception as e:  # noqa: BLE001
        print(f"Could not read the FJC file: {e}", flush=True)
        return 0
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    if not rows and old.get("rows"):
        print("The file gave no rows for this court; keeping the last copy.", flush=True)
        return 0
    save(path, {"source": url, "page": PAGE, "modified": stamp, "read": today_iso(), "since": SINCE, "district": DISTRICT, "rows": rows})
    if pending:
        pending.sort(key=lambda r: r["case"])
        save(ppath, {"source": url, "modified": stamp, "read": today_iso(), "district": DISTRICT, "as_of": dates[0] if dates else "",
                     "top": dates[1] if dates else "", "rows": pending})
        print(f"{len(pending)} cases pending as of {dates[0] if dates else '?'}", flush=True)
    print(f"{len(rows)} rows ({sum(1 for r in rows if r['trial'])} with a trial date or trial-stage code), terminated {SINCE} to "
          f"{max((r['term'] for r in rows), default='')}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
