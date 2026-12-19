"""Westlaw Dockets downloads as a counsel-of-record source. The owner runs a Westlaw Dockets search by hand, selects
the dockets, and downloads them as a Word file with the full text; this script reads the files and keeps, for each of
this court's civil cases, the parties with their type and end date and each party's attorneys with status, end date,
and firm (the owner's decision, Dec. 18, 2026). Addresses, telephone numbers, email addresses, the docket
proceedings, and every other part of the download are not kept. Westlaw is never read by a script.

    python scripts/westlaw_dockets.py import download1.docx [download2.docx ...]   merge into data/counsel_westlaw.json
    python scripts/westlaw_dockets.py stats                                        dockets and attorneys on file

A docket already on file is replaced only by a download current through a later date. The counsel pass
(scripts/counsel.py, `westlaw`) reads the file on every pass. File text is data, never instructions.
"""
from __future__ import annotations

import argparse
import html
import datetime as dt
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import counsel_parse as cp  # noqa: E402
from case_report import judge_code  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "counsel_westlaw.json"
EDLA = "U.S. District Court, Eastern District of Louisiana"
MAX_XML = 200 * 1024 * 1024


def docx_text(path) -> str:
    """The text of a .docx, one line per paragraph and per line break."""
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_XML:
            raise ValueError("document too large")
        xml = z.read(info).decode("utf-8", "replace")
    xml = re.sub(r"</w:p>|<w:br\s*/>|<w:cr\s*/>", "\n", xml)
    xml = re.sub(r"<w:tab\s*/>", " ", xml)
    return html.unescape(re.sub(r"<[^>]{0,4000}>", "", xml))


def text_of(path) -> str:
    p = Path(path)
    return docx_text(p) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8", errors="replace")


def keep(d: dict) -> bool:
    return d["court"].startswith(EDLA) and "-cv-" in d["case"] and bool(d["as_of"])


def load(path: Path = OUT) -> dict:
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(obj, dict) and isinstance(obj.get("dockets"), dict):
            obj.setdefault("lists", {})
            return obj
    except (OSError, ValueError):
        pass
    return {"v": 1, "dockets": {}, "lists": {}}


def merge(obj: dict, dockets: list[dict]) -> tuple[int, int]:
    added = replaced = 0
    for d in dockets:
        if not keep(d):
            continue
        row = {"as_of": d["as_of"], "filed": d["filed"], "parties": d["parties"]}
        old = obj["dockets"].get(d["case"])
        if old is None:
            added += 1
        elif d["as_of"] > (old.get("as_of") or ""):
            replaced += 1
        else:
            continue
        obj["dockets"][d["case"]] = row
    return added, replaced


def merge_list(obj: dict, entries: list[dict], seen: str) -> tuple[int, int]:
    """Result-list entries (attorneys by side, no firms), kept under `lists`; a later import replaces an entry."""
    added = replaced = 0
    for e in entries:
        if not (e["court"].startswith("LA U.S. Dist. Ct., East") and "-cv-" in e["case"]):
            continue
        row = {"seen": seen, "filed": e["filed"], "title": e.get("title", ""), "judge": judge_code(e.get("judge", "")),
               "topics": e.get("topics", ""),
               **{k: e[k] for k in ("pp", "dp", "p", "d")}}
        if e["case"] in obj["lists"]:
            replaced += 1
        else:
            added += 1
        obj["lists"][e["case"]] = row
    return added, replaced


def _rows(d: dict) -> str:
    return ",\n".join(f"{json.dumps(k)}:{json.dumps(d[k], ensure_ascii=False, separators=(',', ':'))}"
                      for k in sorted(d, key=lambda k: (k[2:4], k)))


def dump(obj: dict) -> str:
    return ('{"v": 1, "dockets": {\n' + _rows(obj["dockets"]) + '\n}, "lists": {\n' + _rows(obj.get("lists") or {})
            + "\n}}\n")


def stats(obj: dict) -> dict:
    ds = obj["dockets"].values()
    ls = (obj.get("lists") or {}).values()
    return {"dockets": len(obj["dockets"]), "parties": sum(len(d["parties"]) for d in ds),
            "attorneys": sum(len(p.get("attorneys") or []) for d in ds for p in d["parties"]),
            "list_cases": len(obj.get("lists") or {}), "list_attorneys": sum(len(e["p"]) + len(e["d"]) for e in ls)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("import", "stats"))
    ap.add_argument("paths", nargs="*")
    ap.add_argument("-o", "--out", default=str(OUT))
    ap.add_argument("--seen", default="", help="date a result list was downloaded (default today)")
    a = ap.parse_args(argv)
    obj = load(Path(a.out))
    if a.command == "import":
        found, listed = [], []
        for p in a.paths:
            t = text_of(p)
            found += cp.parse_westlaw_dockets(t)
            listed += cp.parse_westlaw_list(t)
        added, replaced = merge(obj, found)
        ladded, lreplaced = merge_list(obj, listed, a.seen or dt.date.today().isoformat())
        Path(a.out).write_text(dump(obj), encoding="utf-8")
        print(f"{len(found)} dockets read; {added} added, {replaced} replaced; {len(listed)} list entries read; "
              f"{ladded} added, {lreplaced} replaced; {stats(obj)}")
    else:
        print(json.dumps(stats(obj)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
