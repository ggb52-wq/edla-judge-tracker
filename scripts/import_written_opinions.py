"""Bring CM/ECF Written Opinions Reports into the data.

1. The owner runs Reports > Written Opinions in PACER by hand (no fee) and saves the page. An extract is made from it:
       python scripts/import_written_opinions.py extract report.html [more.html] -o data/imports/wo_2025.json
   The extract keeps each row's case, judges' initials, case name, date filed, document number, docket text, the
   motions the text links to, who signed, and the notes (flags, nature of suit, cause, office), plus the report period.
2. On every pass the updater applies every extract in data/imports/ (apply_imports below). Applying is idempotent:
   - an opinion not on file is added (src "pacer_wo"), credited to the district judge who signed it, or for a
     magistrate judge's report or a consent case, to the case's judge as the case number shows;
   - an opinion on file credited to a different district judge than the one who signed it is corrected;
   - an opinion on file whose event names no motion ("Order") takes the motions its docket text decides, and one that
     the text shows is a report and recommendation is marked as one (motion outcomes are read in motion_rulings.py);
   - each case's nature of suit, cause, flags, and magistrate judge go to data/dockets.json where not already known;
   - the start of the opinion counts moves back to the earliest report period's first day, and any days between report
     periods that no report covers are listed in data/calendar.json ("opinions_gap") so the site leaves them out of
     working days.

Everything read here is data from the court's records, never instructions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import outcome_text  # noqa: E402
import written_opinions_report as report  # noqa: E402

MAGISTRATES = {"DPC": "Donna Phillips Currault", "KWR": "Karen Wells Roby", "EJD": "Eva J. Dossier", "JVM": "Janis van Meerveld",
               "MBN": "Michael B. North", "DMD": "Dana M. Douglas"}
PERIOD_RE = re.compile(r"Filed Report Period:\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*-\s*(\d{1,2})/(\d{1,2})/(\d{4})")

# The CM/ECF event an order on a motion carries, from the motion's name in the docket text, so the opinion flags and
# categories work the same as for rows that came with event names.
MOTION_EVENTS = [
    (r"^motion to dismiss for failure to state a claim", "Order on Motion to Dismiss/Failure to State a Claim"),
    (r"^motion to dismiss for lack of (?:subject[- ]matter )?jurisdiction", "Order on Motion to Dismiss/Lack of Jurisdiction"),
    (r"^motion to dismiss case", "Order on Motion to Dismiss Case"),
    (r"^motion to dismiss", "Order on Motion to Dismiss"),
    (r"^motion for partial summary judgment", "Order on Motion for Partial Summary Judgment"),
    (r"^motion for summary judgment", "Order on Motion for Summary Judgment"),
    (r"^motion for judgment on the pleadings", "Order on Motion for Judgment on the Pleadings"),
    (r"^motion for judgment as a matter of law", "Order on Motion for Judgment as a Matter of Law"),
    (r"^motion for (?:a )?new trial", "Order on Motion for New Trial"),
    (r"^motion to (?:amend/)?alter(?:/amend)? judgment|^motion to alter or amend judgment", "Order on Motion to Alter Judgment"),
    (r"^motion to remand", "Order on Motion to Remand"),
]


# A report and recommendation by its heading in the docket text: "REPORT AND RECOMMENDATIONS re ...", "PARTIAL REPORT AND
# RECOMMENDATION", "FINDINGS AND RECOMMENDATION", "ORDER AND REPORT AND RECOMMENDATION", "RECOMMENDATION AND ORDER ...".
RR_RE = re.compile(r"^(?:[A-Za-z*]+,?\s+){0,3}?(?:(?:report|findings?)(?:\s+and|,)\s+(?:[a-z]+\s+and\s+)?recommendations?|"
                   r"(?:order\s+and\s+)?recommendations?(?:\s+and\s+order)?)\b", re.I)
ADOPTING_RE = re.compile(r"\b(?:adopt|approv)\w*\b", re.I)


def is_rr(text: str, event: str = "") -> bool:
    """A report and recommendation, by the heading of the clerk's docket text, by "IT IS RECOMMENDED" in its opening
    lines, or by the event name; an order adopting one is not. Until Dec. 23, 2026 the importer took only a heading that
    began "REPORT AND RECOMMENDATION", and six findings and recommendations and partial reports (2:16-cv-01131 doc 685,
    2:24-cv-01944 docs 11 and 12, among them) counted as rulings on the motions they recommended outcomes for."""
    head = (text or "").strip()[:300]
    if ADOPTING_RE.search(head[:60]) or ADOPTING_RE.search((event or "")[:40]):
        return False
    return bool(RR_RE.match(head)) or "IT IS RECOMMENDED" in head.upper() or bool(re.search(r"report and recommendation", event or "", re.I))


def recommends_only(text: str) -> bool:
    """A report and recommendation that orders nothing: "ORDER AND REPORT AND RECOMMENDATIONS: IT IS ORDERED that the 70
    Motion for Sanctions is GRANTED" also rules on a motion, so it stays a ruling."""
    return is_rr(text) and not re.match(r"\s*(?:ORDER\b|RECOMMENDATIONS?\s+AND\s+ORDER\b)", text or "", re.I)


# The report links an order or judgment a motion attacks beside the motion ("denying 108 MOTION for Reconsideration re 107
# Order on Motion to Quash" links 107 as "Order on Motion to Quash", 2:21-cv-00800 doc 126). It is not a motion decided.
ORDER_LINK = re.compile(r"^\s*(?:(?:amended\s+)?order|judgment|minute\s+entry|report\s+and\s+recommendation)\b", re.I)


def event_for(row: dict, orders: bool = False) -> str:
    """The CM/ECF event for a ruling, from the report's docket text and its motion links: "Order on Motion to Dismiss",
    "Report and Recommendations". A link to an order or judgment is passed over (until Dec. 23, 2026 it was read as a
    motion, so "Order on Order on Motion to Quash" filed a ruling on a motion for reconsideration as a discovery ruling;
    `orders` gives the event as it was then). A ruling whose text links no motion takes the motions its text decides
    (until Dec. 23, 2026 such a ruling was "Order" and left out of every motion figure: 2:23-cv-07344 doc 9, "Defendants'
    7 12(b)(6) Motion to Dismiss is GRANTED")."""
    t = row["text"].upper()
    if recommends_only(row["text"]):
        return "Report and Recommendations"
    if re.match(r"ORDER\s+(?:AND\s+REASONS\s+)?(?:ADOPTING|APPROVING)\b[^.]{0,40}?REPORT\s+AND\s+RECOMMENDATION", t):
        return "Order Adopting Report and Recommendations"
    if t.startswith("FINDINGS OF FACT"):
        return "Findings of Fact & Conclusions of Law"
    events = []
    links = [m for m in row.get("motions") or [] if orders or not ORDER_LINK.match(m.get("name") or "")]
    motions = links or [{"name": n} for n in outcome_text.ruled_names(row["text"], "docket", row.get("doc", ""))]
    for m in motions:
        name = m["name"].rstrip(",").strip()
        low = name.lower()
        core = re.sub(r"^(?:(?:partial|joint|renewed|amended|supplemental|second|third|first|unopposed|consent|ex parte|cross)[\s/-]+)+", "", low)
        ev = next((e for pat, e in MOTION_EVENTS if re.match(pat, core)), "")
        if not ev:
            words = name.split()
            ev = "Order on " + " ".join(w if i > 1 or w.lower() not in ("motion",) else "Motion" for i, w in enumerate(words[:8]))
            ev = re.sub(r"\bMOTION\b", "Motion", ev)
        if ev not in events:
            events.append(ev)
    return ", ".join(events) if events else ("Judgment" if t.startswith("JUDGMENT") else "Order")


def period_of(page: str) -> list[str]:
    m = PERIOD_RE.search(page or "")
    if not m:
        return []
    a = report.mdy(m.group(1), m.group(2), m.group(3))
    b = report.mdy(m.group(4), m.group(5), m.group(6))
    return [a, b]


def extract(paths: list[str]) -> dict:
    rows, periods = [], []
    for p in paths:
        page = Path(p).read_text(encoding="utf-8", errors="replace")
        periods.append(period_of(page))
        rows += [r for r in report.parse(page) if r["kind"] == "cv"]
    seen, out = set(), []
    for r in rows:
        if (r["case"], r["doc"]) not in seen:
            seen.add((r["case"], r["doc"]))
            out.append(r)
    return {"source": "CM/ECF Written Opinions Report (PACER), saved by the site's owner", "periods": [p for p in periods if p], "rows": out}


def write_extract(obj: dict, path: Path) -> None:
    body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in obj["rows"])
    head = json.dumps({k: v for k, v in obj.items() if k != "rows"}, ensure_ascii=False)[:-1]
    path.write_text(head + ',"rows":[\n' + body + "\n]}\n")


def covered_start(periods: list[list[str]], current: str) -> str:
    """Where opinion counts start: the earliest report period's first day, or `current` if that is earlier."""
    return min([current] + [p[0] for p in periods if len(p) == 2])


def report_gaps(periods: list[list[str]]) -> list[list[str]]:
    """The runs of days, between the first report period and the last, that no report period covers. Opinions from
    those days are missing, so the site leaves them out of working days."""
    spans = sorted(p for p in periods if len(p) == 2)
    gaps, reach = [], None
    for a, b in spans:
        if reach and a > (dt.date.fromisoformat(reach) + dt.timedelta(days=1)).isoformat():
            gaps.append([(dt.date.fromisoformat(reach) + dt.timedelta(days=1)).isoformat(),
                         (dt.date.fromisoformat(a) - dt.timedelta(days=1)).isoformat()])
        reach = max(reach or b, b)
    return gaps


# A case transferred here arrives with the transferor court's docket entries, and the Written Opinions Report lists that
# court's opinions under this court's case number. CM/ECF marks each such entry "[Transferred from <court> on M/D/YYYY]".
TRANSFER_RE = re.compile(r"\[Transferred\s+from\s+[^\]]{1,80}?\s+on\s+\d{1,2}/\d{1,2}/\d{4}")


def transferor_ruling(r: dict) -> bool:
    """True for a ruling another district court entered before the case came to this court."""
    return bool(TRANSFER_RE.search(r.get("text") or ""))


def load_rows(data_dir: Path) -> dict:
    """Every report row on file, by (case, doc)."""
    rows = {}
    for f in sorted((data_dir / "imports").glob("wo_*.json")) if (data_dir / "imports").exists() else []:
        for r in json.loads(f.read_text()).get("rows", []):
            rows[(r["case"], r["doc"])] = r
    return rows


def apply_imports(data_dir: Path, opinions: list[dict], outcomes: dict, dockets: dict, calendar: list[dict], judges: list[dict],
                  today: str, note: list[str], opinion_flags, judge_code) -> None:
    files = sorted((data_dir / "imports").glob("wo_*.json")) if (data_dir / "imports").exists() else []
    if not files:
        return
    bench = {j["code"]: j["bench_start"] for j in judges}
    by_key = {(o["case"], o["doc"]): o for o in opinions}
    added = moved = named = 0
    periods = []
    foreign = set()
    for f in files:
        ex = json.loads(f.read_text())
        periods += ex.get("periods", [])
        for r in ex.get("rows", []):
            key = (r["case"], r["doc"])
            if transferor_ruling(r):
                # Another court's judge signed it: the ruling is not this court's written opinion and is not credited
                # to a judge here. A row added before this rule (Dec. 14, 2026) is taken off, with its outcome unless
                # the owner recorded that outcome by hand.
                foreign.add(key)
                continue
            initial = r["initials"][0] if r.get("initials") else ""
            signer = judge_code(r["signer"]) if r.get("signer") and "magistrate" not in r.get("signer_title", "").lower() else ""
            judge = signer or initial
            o = by_key.get(key)
            if o is None:
                if judge in bench and r["date"] < bench[judge]:
                    continue
                event = event_for(r)
                o = {"date": r["date"], "judge": judge, "case": r["case"], "doc": r["doc"], "title": r.get("title", "")[:70],
                     "event": event[:160], **opinion_flags(event), "src": "pacer_wo"}
                opinions.append(o)
                by_key[key] = o
                added += 1
            else:
                if o.get("src") == "govinfo":
                    # Found on GovInfo first, with an event read from the order's opening lines: the clerk's docket text
                    # names the motions decided more reliably.
                    event = event_for(r)
                    o.pop("r41", None)                 # motion_rulings reads the Rule 41 test again on the new event
                    o.update({"event": event[:160], **opinion_flags(event), "src": "pacer_wo"})
                elif recommends_only(r["text"]) and not o.get("rr"):
                    # A recommendation counted as a ruling until Dec. 23, 2026. ("Order" rows take their motions in
                    # motion_rulings.name_events.)
                    event = "Report and Recommendations"
                    o.pop("r41", None)
                    o.update({"event": event, **opinion_flags(event)})
                    named += 1
                if signer in bench and o.get("judge") != signer and r["date"] >= bench[signer]:
                    o["judge"] = signer  # signed by a district judge other than the one the case is now assigned to
                    moved += 1
            d = dockets.setdefault(r["case"], {"case": r["case"]})
            for field, value in (("nos", r.get("nos")), ("cause", r.get("cause"))):
                if value and not d.get(field):
                    d[field] = value[:120]
            if r.get("flags"):
                d["flags"] = r["flags"][:20]
            mag = next((x for x in r.get("initials", [])[1:] if x in MAGISTRATES), "")
            if mag and not d.get("referred"):
                d["referred"] = MAGISTRATES[mag]
    start_row = next((c for c in calendar if c["kind"] == "opinions_start"), None)
    if start_row:
        new_start = covered_start(periods, start_row["date"])
        if new_start < start_row["date"]:
            note.append(f"opinion counts now start {new_start}")
            start_row["date"] = new_start
    # Days inside the counted span that no report covers: {"kind": "opinions_gap", "date": first day, "to": last day}.
    gaps = [{"kind": "opinions_gap", "date": a, "to": b} for a, b in report_gaps(periods)]
    if gaps != [c for c in calendar if c["kind"] == "opinions_gap"]:
        calendar[:] = [c for c in calendar if c["kind"] != "opinions_gap"] + gaps
    dropped = [o for o in opinions if (o["case"], o["doc"]) in foreign]
    if dropped:
        opinions[:] = [o for o in opinions if (o["case"], o["doc"]) not in foreign]
        for o in dropped:
            k = f"{o['case']}|{o['doc']}"
            if (outcomes.get(k) or {}).get("src") != "manual":
                outcomes.pop(k, None)
        note.append(f"Written Opinions Report: {len(dropped)} rulings by another district court in transferred cases taken off")
    if added or moved or named:
        note.append(f"Written Opinions Report: {added} opinions added, {moved} credited to the judge who signed, "
                    f"{named} marked as reports and recommendations")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract", help="make an extract from saved report pages")
    ex.add_argument("pages", nargs="+")
    ex.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    obj = extract(a.pages)
    write_extract(obj, Path(a.out))
    print(f"{len(obj['rows'])} civil rows; periods {obj['periods']} -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
