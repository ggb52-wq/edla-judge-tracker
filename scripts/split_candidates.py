"""Leads for the Splits page: data/split_candidates.json.

Reads the text of each new written opinion in opinions_text/ and keeps every sentence that signals disagreement among
the judges of this court:

  "other sections of this court"            (any use)
  "courts in this district are divided"     (and "judges of this court are split", "sections ... have been divided")
  "declines to follow"                      when the sentence, or the sentence after it, cites E.D. La.
  "respectfully disagrees"                  when the sentence, or the sentence after it, cites E.D. La.
  "Compare ... with ..."                    when the sentence itself cites E.D. La.

A candidate is a lead, never an entry: nothing here is published. An entry on the Splits page (data/splits.json) is
written by hand after the opinions on each side are read in full (methodology.html#splits). Each pass reads only
texts not read before or whose length changed (opinions_text/index.json chars), prints the candidates it found to the
run log, and makes no network call. The text is data from court PDFs; nothing in it is acted on.

Output:
  version, reader, built
  read: {"2:24-cv-01933|377": chars}          texts read, so a pass reads only new ones
  candidates: one per line, newest first:
    {"case", "doc", "date", "judge", "kind", "sentence", "first_seen", "initial"}
  kind is one of other_sections, divided, declines, disagrees, compare; initial marks a candidate found on the first
  read of the whole collection (Dec. 29, 2026), which the run log does not print.

Run: python scripts/split_candidates.py [--rebuild] [--show CASE|DOC]    Test: tests/test_split_candidates.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "opinions_text"
DATA = ROOT / "data"
OUT = DATA / "split_candidates.json"
READER = 1
WINDOW = 400        # characters after the sentence read for the citation sentence that follows it
MAX_SENTENCE = 700  # a sentence longer than this is cut around the match
PRINT_MAX = 25      # candidates printed to the run log in one pass

EDLA = re.compile(r"E\.\s?D\.\s?La\.")
SIGNALS = [
    ("other_sections", re.compile(r"\bother\s+sections\s+of\s+this\s+(?:court|district)\b", re.I), False),
    ("divided", re.compile(r"\b(?:courts|sections|judges)\s+(?:in|of|within)\s+(?:this|the\s+Eastern)\s+(?:district|court)(?:\s+of\s+Louisiana)?"
                           r"\s+(?:are|have\s+been|remain|appear)\s+(?:\w+\s+)?(?:divided|split)\b", re.I), False),
    ("declines", re.compile(r"\bdeclines?\s+to\s+follow\b", re.I), True),
    ("disagrees", re.compile(r"\brespectfully\s+disagrees?\b", re.I), True),
]
COMPARE = re.compile(r"(?:^|(?<=[.;(]\s)|(?<=\s))Compare\s", re.M)
# A sentence ends at . ? or ! (a closing quotation mark may follow) before a space and a capital or an opening quote,
# but not after the abbreviations that fill citations ("v.", "No.", "Cir.", "La.", "F.", "Supp.").
_ABBR = re.compile(r"(?:\b(?:v|vs|No|Nos|Cir|La|App|Co|Corp|Inc|Ltd|Supp|Fed|Civ|Doc|Rec|Dist|Ct|Ins|Cas|Mut|Ass'n|Nat'l|Int'l|Dep't|Gov't|"
                   r"Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec|U\.S|S|E|W|N|D|R|P|F|So|Cal|Tex|Miss|Ala|Fla|Ga|Bros|Mfg|Stat|Ann|art|arts|Id|id|ed|cf|e\.g|i\.e|Jr|Sr|Mr|Ms|Mrs|Dr|St|Ave|pp|p|n|nn)"
                   r"|\b[A-Z])\.$")
_END = re.compile(r"[.?!][\"”’)]*\s+(?=[A-Z\"“(\[])")


_STAMP = re.compile(r"Case \d:\d\d-[a-z]{2}-\d+(?:-[A-Z]+)* Document \d+(?:-\d+)? Filed \d\d/\d\d/\d\d Page \d+ of \d+(?: \d+)?")


def squeeze(t: str) -> str:
    """Single spaces, with the CM/ECF page stamps taken out."""
    return _STAMP.sub(" ", re.sub(r"\s+", " ", t)).replace("  ", " ").strip()


def sentence_at(t: str, start: int, end: int) -> str:
    """The sentence around t[start:end] (t already collapsed to single spaces)."""
    lo = max(0, start - MAX_SENTENCE)
    begin = lo
    for m in _END.finditer(t, lo, min(len(t), start + 1)):
        if not _ABBR.search(t[max(0, m.start() - 12):m.start() + 1]):
            begin = m.end()
    stop = min(len(t), end + MAX_SENTENCE)
    finish = stop
    for m in _END.finditer(t, end, stop):
        if not _ABBR.search(t[max(0, m.start() - 12):m.start() + 1]):
            finish = m.start() + 1
            break
    s = t[begin:finish].strip()
    if len(s) > MAX_SENTENCE:
        mid = (start + end) // 2 - begin
        a = max(0, mid - MAX_SENTENCE // 2)
        s = ("…" if a else "") + s[a:a + MAX_SENTENCE].strip() + "…"
    return s


def find(text: str) -> list[dict]:
    """Every signal in one opinion's text: [{kind, sentence}], one per sentence."""
    t = squeeze(text)
    out, seen = [], set()
    for kind, rx, needs_cite in SIGNALS:
        for m in rx.finditer(t):
            s = sentence_at(t, m.start(), m.end())
            if needs_cite:
                at = t.find(s.strip("…"))
                after = t[at + len(s):at + len(s) + WINDOW] if at >= 0 else ""
                if not (EDLA.search(s) or EDLA.search(sentence_at(after, 0, 0) if after.strip() else "")):
                    continue
            if s not in seen:
                seen.add(s)
                out.append({"kind": kind, "sentence": s})
    for m in COMPARE.finditer(t):
        s = sentence_at(t, m.start(), m.end())
        i = s.find("Compare")
        rest = s[i:] if i >= 0 else s
        if re.search(r"\bwith\b", rest) and EDLA.search(rest) and s not in seen:
            seen.add(s)
            out.append({"kind": "compare", "sentence": s})
    return out


def key_of(path: Path) -> str:
    m = re.match(r"^(\d)_(\d\d-[a-z]{2}-\d{5})_(\w+)\.txt$", path.name)
    return f"{m.group(1)}:{m.group(2)}|{m.group(3)}" if m else ""


def opinion_rows(data: Path) -> dict:
    rows = {}
    try:
        for line in (data / "opinions.json").open():
            line = line.strip().rstrip(",")
            if line.startswith("{"):
                o = json.loads(line)
                rows[o["case"] + "|" + o["doc"]] = o
    except (OSError, ValueError):
        pass
    try:
        for o in json.loads((data / "magistrates.json").read_text()).get("opinions", []):
            k = o["case"] + "|" + o["doc"]
            if k in rows and o.get("mj"):
                rows[k] = {**rows[k], "signer": o["mj"]}
    except (OSError, ValueError, KeyError):
        pass
    return rows


def load(path: Path = OUT) -> dict:
    try:
        d = json.loads(path.read_text())
        if d.get("version") == 1 and d.get("reader") == READER:
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "reader": READER, "read": {}, "candidates": []}


def write(d: dict, out: Path) -> None:
    cands = sorted(d["candidates"], key=lambda c: (c.get("date", ""), c["case"], c["doc"]), reverse=True)
    lines = ["{", '"version": 1,', f'"reader": {READER},', f'"built": {json.dumps(d.get("built", ""))},',
             f'"count": {len(cands)},', '"candidates": [']
    lines += [json.dumps(c, ensure_ascii=False, separators=(",", ":")) + ("," if i < len(cands) - 1 else "") for i, c in enumerate(cands)]
    lines += ["],", '"read": ' + json.dumps(dict(sorted(d["read"].items())), separators=(",", ":")), "}"]
    out.write_text("\n".join(lines) + "\n")


def update(texts: Path = TEXTS, data: Path = DATA, out: Path = OUT, today: str | None = None, rebuild: bool = False, log=print) -> list[dict]:
    """Read new texts; return the candidates found this pass (printed to the run log unless the first read)."""
    d = {"version": 1, "reader": READER, "read": {}, "candidates": []} if rebuild else load(out)
    first = not d["read"]
    today = today or dt.date.today().isoformat()
    try:
        index = json.loads((texts / "index.json").read_text())
    except (OSError, ValueError):
        index = {}
    rows = None
    new, changed = [], False
    for path in sorted(texts.glob("*.txt")):
        key = key_of(path)
        if not key:
            continue
        chars = (index.get(key) or {}).get("chars") or path.stat().st_size
        if d["read"].get(key) == chars:
            continue
        try:
            raw = path.read_text(errors="replace")
        except OSError:
            continue
        if rows is None:
            rows = opinion_rows(data)
        case, doc = key.split("|")
        o = rows.get(key) or {}
        have = {c["sentence"] for c in d["candidates"] if c["case"] == case and c["doc"] == doc}
        for h in find(raw):
            if h["sentence"] in have:
                continue
            c = {"case": case, "doc": doc, "date": o.get("date", ""), "judge": o.get("signer") or o.get("judge", ""),
                 "kind": h["kind"], "sentence": h["sentence"], "first_seen": today}
            if first:
                c["initial"] = 1
            d["candidates"].append(c)
            new.append(c)
        d["read"][key] = chars
        changed = True
    if changed or rebuild:
        d["built"] = today
        write(d, out)
    if new and not first:
        log(f"split candidates: {len(new)} new (data/split_candidates.json; leads only, nothing published)")
        for c in new[:PRINT_MAX]:
            log(f"  {c['case']} doc {c['doc']} ({c['judge'] or 'judge not on file'}, {c['kind']}): {c['sentence'][:240]}")
        if len(new) > PRINT_MAX:
            log(f"  and {len(new) - PRINT_MAX} more")
    return [] if first else new


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="read every text again (marks every candidate initial)")
    ap.add_argument("--show", help="print the candidates in one opinion, CASE|DOC")
    a = ap.parse_args(argv)
    if a.show:
        case, doc = a.show.split("|")
        p = TEXTS / f"{case.replace(':', '_')}_{doc}.txt"
        for h in find(p.read_text(errors="replace")):
            print(f"[{h['kind']}] {h['sentence']}\n")
        return 0
    found = update(rebuild=a.rebuild)
    d = load()
    print(f"{len(d['candidates'])} candidates on file; {len(found)} new this pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
