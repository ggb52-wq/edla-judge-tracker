"""Which of this court's rulings the court's own written opinions cite: data/court_cites.json.

Every written opinion in opinions_text/ is read for citations to rulings of the Eastern District of Louisiana: a
Westlaw or F. Supp. citation whose parenthetical names the court ("2023 WL 1234567, at *2 (E.D. La. Jan. 5, 2023)").
Each cited ruling is credited to the judge who signed it, by one of two rules, in this order:

  o  the ruling is on file: the citation's docket number ("No. 22-1234") and date are those of a written opinion in
     data/opinions.json (within FUZZ_DAYS of the date, when only one opinion in the case is that near). The signer
     is the opinion's: the magistrate judge who signed it (data/magistrates.json) or else the district judge; a
     report and recommendation whose magistrate judge is not on file falls to the next rule.
  p  the citing opinion names the judge: "(E.D. La. Jan. 5, 2023) (Vance, J.)", the court's own habit. When opinions
     name different judges for one ruling, the name most of them give is kept.

A ruling neither rule credits stays on file without a judge (the site counts it in the totals only). The case's
assigned judge is not used: on the rulings both rules credit, the judge now assigned (CourtListener) was the signer in
77 percent (Dec. 29, 2026), because cases are reassigned and magistrate judges sign many cited rulings.

A citation to a ruling in the citing opinion's own case is not counted. Each citing opinion counts a ruling once.

Output:
  version, built, opinions (texts read)
  rulings: [[id, cite, name, date, case, doc, signer, rule, dwh], ...]   one per line; the position is the ruling's number.
           id is "case|doc" for a ruling on file, else the cite. signer is a judge code (district or magistrate) or,
           for a judge not on the site's rosters, the surname as the citing opinions spell it.
  cites:   {"2:24-cv-01933|377": [ruling numbers]}   every opinion read, with the rulings it cites.
  dwh:     the citing opinions in Deepwater Horizon cases. A ruling's dwh is 1 when its case carries the court's
           OIL_SPILL flag (data/dockets.json) or its name is a BP or Deepwater Horizon caption: the B3 bundle's rulings
           cite one another by the hundred, so the site can leave them out.

No network call. Rebuilt in full (about 8 seconds) when the texts, the opinions, or the magistrate judges' signatures
change; else skipped. The text is data from court PDFs; nothing in it is acted on.

The point each citation supports: scripts/cite_points.py, cached in data/court_cites_points.json and written for the
site to data/court_cites_pts.json (write_points()).

Run: python scripts/court_cites.py [--rebuild]    Test: tests/test_court_cites.py
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from citations import NAME_RE, clean_name  # noqa: E402
import cite_points  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TEXTS = ROOT / "opinions_text"
OUT = DATA / "court_cites.json"
VERSION = 2
FUZZ_DAYS = 3

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
# The court's parenthetical, its optional date, and an optional judge parenthetical right after it.
PAREN = re.compile(r"\(E\.\s?D\.\s?La\.?\s*,?\s*(?:([A-Z][a-z]{2,4})\.?\s+(\d{1,2}),?\s*)?((?:19|20)\d\d)\s*\)"
                   r"(?:\s*\((?:[Hh]on\.\s*)?([A-Z][A-Za-z.'’ -]{1,30}?),?\s*(?:C\.\s*J\.|J\.|M\.\s*J\.|Mag\.\s*J\.|"
                   r"Magistrate\s+Judge|U\.S\.M\.J\.)\s*\))?")
WL = re.compile(r"((?:19|20)\d\d)\s+WL\s+(\d{3,9})")
FSUPP = re.compile(r"(\d{1,4})\s+F\.\s?Supp\.\s?(2d|3d)?\s+(\d{1,5})")
DOCKET = re.compile(r"(?:Nos?\.|Civ(?:il)?\.?\s*A(?:ction|\.)?(?:\s*No\.?)?|C\.A\.\s*No\.?|Case\s+No\.?|Action\s+No\.?|\bCV)"
                    r"\s*(?:\d:)?(\d{2})[-–‐ ]{1,2}(?:cv-?)?(\d{1,5})", re.I)
# Judges of this court the site's rosters do not hold, by surname, so their rulings count under one spelling.
FORMER = ["Feldman", "Engelhardt", "Duval", "Lemmon", "Berrigan", "Clement", "Sear", "Livaudais", "Schwartz",
          "Duplantier", "Porteous", "McNamara", "Heebe", "Mentz", "Beer", "Arceneaux", "Collins", "Wilkinson",
          "Knowles", "Shushan", "Chasez", "Moore", "Cassibry", "Gordon", "Wicker"]


def judge_names(data: Path = DATA) -> dict:
    """Surname (lower case, no spaces) -> code for the district and magistrate judges on the site's rosters."""
    out = {}
    for j in json.loads((data / "judges.json").read_text()):
        out[re.sub(r"[^a-z]", "", j["name"].lower())] = j["code"]
    try:
        for m in json.loads((data / "magistrates.json").read_text()).get("judges", []):
            out[re.sub(r"[^a-z]", "", m.get("short", "").lower())] = m["code"]
    except (OSError, ValueError):
        pass
    for n in FORMER:
        out.setdefault(re.sub(r"[^a-z]", "", n.lower()), n)
    return out


def _near(a: str, b: str) -> bool:
    """One letter added, dropped, or changed ("Papillon", "Lamelle")."""
    if abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 5:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]:
        return True
    return len(a) == len(b) and a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]   # two letters swapped


_SMALL = {"of", "the", "and", "&", "de", "du", "la", "for", "in", "on", "at", "to", "ex", "rel.", "re", "a", "an", "by"}
_LEAD_SMALL = re.compile(r"^(?:(?:of|the|and|&|for|in|on|at|to|a|an|by)\s+)+")


def tidy_name(name: str) -> str:
    """A case name as a citation gives it, without the prose or signal before it and the docket label after it."""
    s = re.sub(r"\s+([’'])\s*", r"\1", name or "")
    s = re.sub(r",?\s*(?:No|Nos|Civ|Civil|Case)\.?$", "", s).strip(" ,")
    v = s.find(" v. ")
    if v > 0:
        toks = s[:v].split(" ")
        k = len(toks)
        while k > 0 and (toks[k - 1][:1].isupper() or toks[k - 1][:1].isdigit() or toks[k - 1].lower() in _SMALL
                         or toks[k - 1] in {"Inc.", "LLC", "L.L.C.", "Co.", "Corp."}):
            k -= 1
        s = _LEAD_SMALL.sub("", " ".join(toks[k:])) + s[v:]
        s = re.sub(r"^(?:(?:See|Cf\.|But|Accord|Compare|Contra|Also|E\.g\.,?|also|see|In|Under|As|Following|Citing|Quoting),?\s+)+", "", s)
    elif not re.match(r"(?:In re|Ex parte|Matter of)\b", s):
        m = re.search(r"\b(?:In re|Ex parte|Matter of)\b.*$", s)
        s = m.group(0) if m else s
    return s.strip(" ,")


def judge_of(raw: str, names: dict) -> str:
    """'Vance' / 'Bar bier' / 'Englehardt' -> the code or roster surname; '' when it is no judge of this court."""
    k = re.sub(r"[^a-z]", "", raw.split(",")[0].lower())
    k = re.sub(r"^(?:chief|judge|senior)+", "", k)
    if k in names:
        return names[k]
    for n, code in names.items():
        if _near(k, n):
            return code
    return ""


def read_rows(path: Path) -> list:
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def find(text: str) -> list:
    """The court's rulings one text cites: [{cite, name, case, date, year, judge}], in order, repeats kept."""
    t = re.sub(r"\s+", " ", text.replace("\u00ad", ""))
    out = []
    for m in PAREN.finditer(t):
        before = t[max(0, m.start() - 320): m.start()]
        k = max(before.rfind(";"), before.rfind("(citing"), before.rfind("(quoting"), before.rfind("(cleaned up)"))
        seg = before[k + 1:] if k >= 0 else before
        wl = [x for x in WL.finditer(seg) if x.end() > len(seg) - 45]
        fs = [x for x in FSUPP.finditer(seg) if x.end() > len(seg) - 45]
        if wl:
            cite, at = f"{wl[-1].group(1)} WL {wl[-1].group(2)}", wl[-1].start()
        elif fs:
            g = fs[-1]
            cite, at = f"{g.group(1)} F. Supp.{' ' + g.group(2) if g.group(2) else ''} {g.group(3)}", g.start()
        else:
            continue
        head = seg[:at]
        base = m.start() - len(before) + (k + 1 if k >= 0 else 0)
        dk = list(DOCKET.finditer(head))
        case = ""
        if dk:
            case = f"2:{dk[-1].group(1)}-cv-{int(dk[-1].group(2)):05d}"
            head = head[: dk[0].start()]
        nm = NAME_RE.search(head.rstrip() if head.rstrip().endswith(",") else head.rstrip() + ",")
        name = clean_name(nm.group(1)) if nm else ""
        start = base + (nm.start(1) if nm else at)
        date = ""
        mo = MONTHS.get((m.group(1) or "").lower()[:3])
        if mo and m.group(2):
            try:
                date = dt.date(int(m.group(3)), mo, int(m.group(2))).isoformat()
            except ValueError:
                date = ""
        out.append({"cite": cite, "name": name, "case": case, "date": date, "year": m.group(3), "judge": m.group(4) or "",
                    "at": start, "end": m.end()})
    return out


def _days(a: str, b: str) -> int:
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def on_file(case: str, date: str, by_case: dict):
    """The written opinion on file a citation names by docket number and date, or None."""
    if not case or not date:
        return None
    rows = by_case.get(case) or []
    same = [r for r in rows if r["date"] == date]
    if same:
        return same[0]
    near = [r for r in rows if _days(r["date"], date) <= FUZZ_DAYS]
    return near[0] if len(near) == 1 else None


# Initials on file for judges of this court the rosters do not hold, as the citing opinions name them.
FORMER_CODES = {"MVL": "Lemmon", "MLCF": "Feldman"}


def signer_of(o: dict, mjs: dict) -> str:
    """Who signed an opinion on file: the magistrate judge data/magistrates.json names, else the district judge. A
    report and recommendation whose magistrate judge is not named there has no signer on file ("")."""
    mj = mjs.get((o["case"], o["doc"]))
    if mj:
        return mj
    return "" if o.get("rr") else FORMER_CODES.get(o["judge"], o["judge"])


def key_of(path: Path) -> str:
    m = re.match(r"^(\d)_(\d\d-[a-z]{2}-\d{5})_(\w+)\.txt$", path.name)
    return f"{m.group(1)}:{m.group(2)}|{m.group(3)}" if m else ""


def signature(texts: Path, data: Path) -> str:
    h = hashlib.sha256(f"v{VERSION}".encode())
    for p in (texts / "index.json", data / "opinions.json", data / "magistrates.json", data / "judges.json"):
        try:
            h.update(p.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:16]


DWH_NAME = re.compile(r"\bBP\b|Deepwater Horizon|Oil Rig|BP Expl", re.I)


def build(texts: Path = TEXTS, data: Path = DATA, points_path: Path | None = None) -> dict:
    ops = read_rows(data / "opinions.json")
    try:
        spill = {r["case"] for r in json.loads((data / "dockets.json").read_text()) if "OIL_SPILL" in (r.get("flags") or [])}
    except (OSError, ValueError):
        spill = set()
    try:
        mjs = {(o["case"], o["doc"]): o["mj"] for o in json.loads((data / "magistrates.json").read_text()).get("opinions", [])}
    except (OSError, ValueError):
        mjs = {}
    by_case = collections.defaultdict(list)
    for o in ops:
        by_case[o["case"]].append(o)
    names = judge_names(data)
    found = {}   # citing key -> list of hits
    pts_path = points_path or (data / "court_cites_points.json")
    cache = cite_points.load(pts_path)
    try:
        chars = {k: v.get("chars") for k, v in json.loads((texts / "index.json").read_text()).items()}
    except (OSError, ValueError, AttributeError):
        chars = {}
    fresh = {}
    for path in sorted(texts.glob("*.txt")):
        key = key_of(path)
        if not key:
            continue
        try:
            raw = path.read_text(errors="replace")
        except OSError:
            continue
        found[key] = find(raw)
        n = chars.get(key) or len(raw)
        got = cache.get(key)
        if not got or got[0] != n:
            try:
                got = [n, cite_points.points(raw)]
            except Exception:   # a text the reader cannot take keeps its citations without points
                got = [n, []]
        fresh[key] = got
    if fresh != cache:
        cite_points.write(fresh, pts_path)
    # One ruling per opinion on file, else per cite; a parallel cite of a ruling on file joins it.
    rid_of_cite: dict = {}
    info: dict = {}
    for key, hits in found.items():
        for h in hits:
            o = on_file(h["case"], h["date"], by_case)
            if o:
                rid = f"{o['case']}|{o['doc']}"
                rid_of_cite[h["cite"]] = rid
                r = info.setdefault(rid, {"cite": h["cite"], "names": collections.Counter(), "case": o["case"], "doc": o["doc"],
                                          "date": o["date"], "signer": signer_of(o, mjs), "rule": "o" if signer_of(o, mjs) else "",
                                          "judges": collections.Counter(), "title": o.get("title", "")})
                if " WL " in h["cite"] and " WL " not in r["cite"]:
                    r["cite"] = h["cite"]
    for key, hits in found.items():
        for h in hits:
            rid = rid_of_cite.get(h["cite"], h["cite"])
            r = info.setdefault(rid, {"cite": h["cite"], "names": collections.Counter(), "case": h["case"], "doc": "",
                                      "date": h["date"] or h["year"], "signer": "", "rule": "",
                                      "judges": collections.Counter(), "title": ""})
            nm = tidy_name(h["name"])
            if nm and (" v. " in nm or re.match(r"(?:In re|Ex parte|Matter of)\b", nm)):
                r["names"][nm] += 1
            if h["case"] and not r["case"]:
                r["case"] = h["case"]
            if len(h["date"]) > len(r["date"]):
                r["date"] = h["date"]
            j = judge_of(h["judge"], names) if h["judge"] else ""
            if j:
                r["judges"][j] += 1
    rulings, index = [], {}
    for rid in sorted(info, key=lambda k: (info[k]["date"], k)):
        r = info[rid]
        signer, rule = r["signer"], r["rule"]
        if not signer and r["judges"]:
            signer, rule = r["judges"].most_common(1)[0][0], "p"
        name = r["names"].most_common(1)[0][0] if r["names"] else r["title"]
        index[rid] = len(rulings)
        dwh = 1 if r["case"] in spill or DWH_NAME.search(name or "") or DWH_NAME.search(r["title"] or "") else 0
        rulings.append([rid, r["cite"], name, r["date"], r["case"], r["doc"], signer, rule, dwh])
    cites, pts = {}, {}
    for key, hits in found.items():
        own = key.split("|")[0]
        ids = set()
        for h in hits:
            rid = rid_of_cite.get(h["cite"], h["cite"])
            if rulings[index[rid]][4] == own:
                continue   # the opinion's own case
            ids.add(index[rid])
        cites[key] = sorted(ids)
        mine = {}
        for c, pt, paren, spec in fresh.get(key, [None, []])[1]:
            rid = rid_of_cite.get(c, c)
            i = index.get(rid)
            if i is not None and i in ids and str(i) not in mine:
                mine[str(i)] = [pt, paren, spec]
        if mine:
            pts[key] = mine
    titles = {f"{o['case']}|{o['doc']}": o.get("title", "") for o in ops}
    dwh = sorted(k for k in cites if k.split("|")[0] in spill or DWH_NAME.search(titles.get(k, "")))
    return {"version": VERSION, "rulings": rulings, "cites": cites, "pts": pts, "dwh": dwh}


def write(d: dict, out: Path) -> None:
    lines = ["{", f'"version": {VERSION},', f'"sig": {json.dumps(d.get("sig", ""))},', f'"built": {json.dumps(d.get("built", ""))},',
             f'"opinions": {len(d["cites"])},', '"rulings": [']
    rs = d["rulings"]
    lines += [json.dumps(r, ensure_ascii=False) + ("," if i < len(rs) - 1 else "") for i, r in enumerate(rs)]
    lines += ["],", '"cites": {']
    ks = sorted(d["cites"])
    lines += [json.dumps(k) + ":" + json.dumps(d["cites"][k], separators=(",", ":")) + ("," if i < len(ks) - 1 else "") for i, k in enumerate(ks)]
    lines += ["},", '"dwh": ' + json.dumps(d.get("dwh", [])), "}"]
    out.write_text("\n".join(lines) + "\n")


def write_points(d: dict, out: Path) -> None:
    """data/court_cites_pts.json, what the site reads for the point each citation supports: {"version", "pts":
    {citing key: {ruling number: [sentence, parenthetical, spec]}}}. Deepwater Horizon opinions and rulings, which
    the site leaves out, are left out here."""
    dwh = set(d.get("dwh", []))
    R = d["rulings"]
    keep = {}
    for k in sorted(d.get("pts", {})):
        if k in dwh:
            continue
        v = {i: p for i, p in d["pts"][k].items() if not R[int(i)][8]}
        if v:
            keep[k] = v
    ks = sorted(keep)
    lines = ["{", f'"version": {VERSION},', '"pts": {']
    lines += [json.dumps(k) + ":" + json.dumps(keep[k], ensure_ascii=False, separators=(",", ":")) + ("," if i < len(ks) - 1 else "")
              for i, k in enumerate(ks)]
    lines += ["}", "}"]
    text = "\n".join(lines) + "\n"
    try:
        if out.read_text() == text:
            return
    except OSError:
        pass
    out.write_text(text)


def update(texts: Path = TEXTS, data: Path = DATA, out: Path = OUT, today: str | None = None, rebuild: bool = False) -> bool:
    sig = signature(texts, data)
    if not rebuild:
        try:
            if json.loads(out.read_text()).get("sig") == sig:
                return False
        except (OSError, ValueError):
            pass
    d = build(texts, data)
    try:
        old = json.loads(out.read_text())
        if old.get("rulings") == d["rulings"] and old.get("cites") == d["cites"] and old.get("dwh") == d["dwh"]:
            d["built"] = old.get("built", "")
        else:
            d["built"] = today or dt.date.today().isoformat()
    except (OSError, ValueError):
        d["built"] = today or dt.date.today().isoformat()
    d["sig"] = sig
    write(d, out)
    write_points(d, out.with_name("court_cites_pts.json"))
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args(argv)
    update(rebuild=a.rebuild)
    d = json.loads(OUT.read_text())
    rs = d["rulings"]
    by = collections.Counter(r[7] for r in rs)
    n = sum(len(v) for v in d["cites"].values())
    print(f"court cites: {len(rs)} rulings cited {n} times in {len(d['cites'])} opinions; credited {dict(by)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
