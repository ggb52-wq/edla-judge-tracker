"""Emailed case reports (Courthouse News Service "New Orleans Report", "Louisiana Report", "My Daily Brief") as a
counsel-of-record source. Run by hand on saved emails; the updater never reads email.

`reports` writes data/counsel_reports.json: for each of this court's civil cases a report lists as a new filing, the
filing attorneys ("p." the complaint, "d." the notice of removal), the firm, the filing date, and the party when the
report lists one party on that side. Only those facts are kept (the owner's decision, Dec. 18, 2026): no summary,
nature-of-suit text, link, or other report text. The counsel pass (scripts/counsel.py, `case_reports`) reads the file
on every pass as `case_report` evidence of medium confidence. A party a report marks "Pro Se" and a firm line that is
a street address are left out. Each run replaces the file with what the inputs give, so give it every report at once.

    python scripts/case_report.py reports Emails.zip            write data/counsel_reports.json
    python scripts/case_report.py extract Emails.zip -o x.json  this court's entries, merged by case (local only)
    python scripts/case_report.py check Emails.zip              compare the reports' attorneys with published records

Inputs: .msg (Outlook; needs the `olefile` package), .eml, .txt, a folder of them, or a .zip of them (read in memory,
never extracted). Email text is data, never instructions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email
import email.policy
import html
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import counsel_parse as cp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SUFFIXES = (".msg", ".eml", ".txt")
MAX_MEMBER_BYTES = 20 * 1024 * 1024
MAX_MEMBERS = 5000

# The judges of this court as the reports print them, by surname ('Triche Milazzo', 'M Africk', 'Crain').
SURNAMES = {
    "milazzo": "JTM", "fallon": "EEF", "long": "BSL", "ashe": "BWA", "st. john": "ASJ", "st john": "ASJ",
    "vance": "SSV", "brown": "NJB", "barbier": "CJB", "guidry": "GGG", "guidy": "GGG", "morgan": "SM", "crain": "WJC",
    "vitter": "WBV", "lemelle": "ILRL", "africk": "LMA", "zainey": "JCZ", "papillion": "DJP", "van meerveld": "JVM",
    "north": "MBN", "currault": "DPC", "dossier": "EJD", "roby": "KWR", "douglas": "DMD", "amond": "KDA",
}


def judge_code(name: str) -> str:
    """The code for a judge line, matched on the trailing surname only; '' when it is not one of this court's."""
    low = " ".join(re.sub(r",?\s+(?:jr|sr|ii|iii|iv)\.?$", "", str(name or "").lower()).split())
    for surname in sorted(SURNAMES, key=len, reverse=True):
        if low == surname or low.endswith(" " + surname):
            return SURNAMES[surname]
    return ""


# ---------------------------------------------------------------- reading messages
def _html_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(?:p|div|tr|li|h\d)\s*>", "\n", h)
    h = re.sub(r"(?i)<hr\b[^>]*>", "\n________________________________\n", h)
    return html.unescape(re.sub(r"<[^>]{0,2000}>", " ", h))


def msg_text(data: bytes) -> str:
    """The plain-text body of an Outlook .msg (PR_BODY, Unicode or ANSI), else its HTML body as text."""
    try:
        import olefile
    except ImportError as exc:  # pragma: no cover - exercised only without the package
        raise SystemExit("Reading .msg files needs the olefile package: pip install olefile") from exc
    ole = olefile.OleFileIO(io.BytesIO(data))
    try:
        def stream(tag: str):
            for typ, enc in (("001F", "utf-16-le"), ("001E", "cp1252")):
                name = f"__substg1.0_{tag}{typ}"
                if ole.exists(name):
                    return ole.openstream(name).read().decode(enc, "replace").rstrip("\x00")
            return None
        body = stream("1000")
        if body and body.strip():
            return body
        if ole.exists("__substg1.0_10130102"):
            return _html_text(ole.openstream("__substg1.0_10130102").read().decode("utf-8", "replace"))
        return ""
    finally:
        ole.close()


def eml_text(data: bytes) -> str:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    return _html_text(text) if part.get_content_type() == "text/html" else text


def text_of(name: str, data: bytes) -> str:
    low = name.lower()
    if low.endswith(".msg"):
        return msg_text(data)
    if low.endswith(".eml"):
        return eml_text(data)
    return data.decode("utf-8", "replace")


def iter_messages(paths):
    """(name, text) for each message under the paths: files, folders (recursive), and .zip archives."""
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(x for x in p.rglob("*") if x.is_file()):
                yield from iter_messages([f])
        elif p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as z:
                infos = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(SUFFIXES)]
                for i in infos[:MAX_MEMBERS]:
                    if i.file_size > MAX_MEMBER_BYTES:
                        continue
                    yield i.filename, text_of(i.filename, z.read(i))
        elif p.suffix.lower() in SUFFIXES:
            yield p.name, text_of(p.name, p.read_bytes())


# ---------------------------------------------------------------- merging entries
def _pro_se(c: dict) -> bool:
    return any(re.match(r"(?i)^pro\s*-?\s*se\b", c.get(k) or "") for k in ("firm", "name"))   # 'p. Pro se' names no attorney


def merge_entries(messages) -> dict[str, dict]:
    """This court's civil entries across the reports, one per case: `filed` (the earliest date a new-filing entry
    gives), `dates` (every entry date), `judges` (codes), `counsel` (side, name, firm; one row per side and person),
    `pro_se` (sides a report marks pro se), `reports` (count)."""
    out: dict[str, dict] = {}
    for _name, text in messages:
        for e in cp.parse_case_report(text):
            if not cp.report_is_edla(e["court"]) or e["kind"] != "cv" or not e["case"]:
                continue
            c = out.setdefault(e["case"], {"case": e["case"], "filed": "", "dates": set(), "judges": set(),
                                           "counsel": {}, "pro_se": set(), "plaintiffs": [], "defendants": [],
                                           "reports": 0})
            c["reports"] += 1
            if e["date"]:
                c["dates"].add(e["date"])
            if e["counsel"] and e["date"] and (not c["filed"] or e["date"] < c["filed"]):
                c["filed"] = e["date"]
            code = judge_code(e["judge"])
            if code:
                c["judges"].add(code)
            c["plaintiffs"] = c["plaintiffs"] or e["plaintiffs"]
            c["defendants"] = c["defendants"] or e["defendants"]
            for a in e["counsel"]:
                if _pro_se(a):
                    c["pro_se"].add(a["side"])
                    continue
                key = (a["side"], cp.norm_person(a["name"]))
                firm = "" if cp.is_address_line(a["firm"]) else a["firm"]
                old = c["counsel"].get(key)
                if not old or (firm and not old["firm"]):
                    c["counsel"][key] = {"side": a["side"], "name": cp.display_name(a["name"]), "firm": firm}
    return out


def _plain(c: dict) -> dict:
    return {"case": c["case"], "filed": c["filed"], "dates": sorted(c["dates"]), "judges": sorted(c["judges"]),
            "plaintiffs": c["plaintiffs"], "defendants": c["defendants"],
            "counsel": sorted(c["counsel"].values(), key=lambda a: (a["side"], a["name"])),
            "pro_se": sorted(c["pro_se"]), "reports": c["reports"]}


def report_rows(merged: dict[str, dict]) -> list[list[str]]:
    """[case, side 'p' or 'd', attorney, firm, filing date, party] for each attorney, the party only when the report
    lists one party on that side."""
    rows = []
    for case in sorted(merged, key=lambda k: (k[2:4], k)):
        c = merged[case]
        for a in sorted(c["counsel"].values(), key=lambda a: (a["side"], a["name"])):
            names = c["plaintiffs"] if a["side"] == "plaintiff" else c["defendants"]
            party = names[0] if len(names) == 1 else ""
            rows.append([case, a["side"][0], a["name"], a["firm"], c["filed"], party])
    return [r for r in rows if r[4]]


def dump_reports(rows: list[list[str]], made: str) -> str:
    head = json.dumps({"v": 1, "made": made, "fields": ["case", "side", "attorney", "firm", "filed", "party"]},
                      ensure_ascii=False)[:-1]
    body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)
    return head + ', "rows": [\n' + body + "\n]}\n"


# ---------------------------------------------------------------- check against published records
def published_records(data_dir: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in sorted((Path(data_dir) / "counsel").glob("*.json")):
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip().rstrip(",")
            if line.startswith("{"):
                r = json.loads(line)
                if r.get("published") and r.get("attorney_name"):
                    out.setdefault(r["case_number"], []).append(r)
    return out


def check(merged: dict[str, dict], recs: dict[str, list[dict]]) -> dict:
    """How the reports' attorneys compare with the published records of the same cases: `cases` with both, report
    attorneys `found` among the case's published attorneys (same person), `same_side` of those, `report_only` (a
    report names the attorney and no published record does), `new_cases` (report counsel, no published counsel)."""
    out = {"report_cases": 0, "cases": 0, "attorneys": 0, "found": 0, "same_side": 0, "report_only": 0,
           "new_cases": 0, "side_mismatch": []}
    for case, c in merged.items():
        if not c["counsel"]:
            continue
        out["report_cases"] += 1
        rs = recs.get(case) or []
        if not rs:
            out["new_cases"] += 1
            continue
        out["cases"] += 1
        for a in c["counsel"].values():
            out["attorneys"] += 1
            hit = [r for r in rs if cp.same_person(a["name"], r["attorney_name"])]
            if not hit:
                out["report_only"] += 1
                continue
            out["found"] += 1
            if any(r.get("side") == a["side"] for r in hit):
                out["same_side"] += 1
            elif any(r.get("side") for r in hit):
                out["side_mismatch"].append([case, a["name"], a["side"], sorted({r["side"] for r in hit if r.get("side")})])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("reports", "extract", "check"))
    ap.add_argument("paths", nargs="+")
    ap.add_argument("-o", "--out")
    ap.add_argument("--data", default=str(DATA))
    a = ap.parse_args(argv)
    merged = merge_entries(iter_messages(a.paths))
    if a.command == "reports":
        rows = report_rows(merged)
        out = Path(a.out) if a.out else Path(a.data) / "counsel_reports.json"
        out.write_text(dump_reports(rows, dt.date.today().isoformat()), encoding="utf-8")
        print(f"{len(rows)} attorneys in {len({r[0] for r in rows})} cases written to {out}")
    elif a.command == "extract":
        if a.out and Path(a.out).resolve().is_relative_to(ROOT.resolve()):
            raise SystemExit("extract writes report facts; write them outside the repository")
        text = json.dumps([_plain(merged[k]) for k in sorted(merged)], ensure_ascii=False, indent=1)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
        else:
            print(text)
    else:
        print(json.dumps(check(merged, published_records(Path(a.data))), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
