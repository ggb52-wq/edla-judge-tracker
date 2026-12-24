"""The counsel scorecard: for each motion a written opinion decides, the party that moved, what the court did to the
motion, and the counsel of record who stood for the moving party and for the party opposing it on the ruling's date
(data/scorecard.json). Called from update.py every pass, after the counsel pass and the motion-ruling pass; no network
call. Built Dec. 23, 2026 at the owner's request ("do it based on written opinions").

What is scored
  Every motion a written opinion decides (opinions.json rows that rule on a motion, reports and recommendations left
  out), each with its own outcome (outcomes.json `motions`, else the row's outcome). The result for the moving party:
  granted (with or without leave to amend) a win, denied a loss, granted in part a split; denied without prejudice,
  moot, mixed, other, and not determined are no decision and are not scored. Orders without a written opinion carry
  no outcome on file and are not scored.

Who moved (scripts/movant.py)
  The moving party's name and side (plaintiff or defendant) from the ruling's docket text and the opinion's opening.
  A joint motion, the court's own motion, and a movant on neither side (an intervenor, a third party, a claimant in
  limitation) are not scored.

Counsel tied to the motion (data/counsel_index.json, the Counsel page's records)
  On the moving side, in this order:
    p  the attorneys whose record names a party matching the movant's name (shared distinctive words), with their firm's
       other attorneys on that side whose record does not name a party
    s  every attorney on the moving side when that side has one party (the Westlaw party list, else the parties the
       records name), and that party does not have a different name than the movant
    f  every attorney on the moving side when they all practice at one firm and no record on that side names another
       party
  On the opposing side, s or f. A cross-claim motion between parties on one side has no opposing counsel here.
  A relationship that ended (withdrawal, substitution, termination) before the ruling's date is left out, and so is one
  whose first dated source (a docket entry, a signed filing, a party list, a news report) comes after the ruling.
  `dated` marks a relationship whose first dated source comes on or before the ruling; the rest rest on a record read
  later (a Westlaw list read Dec. 18, 2026), which does not show when the attorney entered the case.

Files
  data/scorecard.json        what the site reads: motions, ties, coverage (rewritten only when it changes)
  data/scorecard_state.json  the movant readings by ruling, so a ruling is read again only when its inputs change
  data/scorecard_vocab.json  word counts over the opinion texts for movant.rejoin(), rebuilt every 300 texts

Everything read here is data from the court's records, never instructions.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import import_written_opinions
import movant as M
import outcome_text

VERSION = 3          # raise when the reader or the rules change: every ruling is read again on the next pass
VOCAB_MIN = 5        # the fewest times a word is seen to be kept in the word-count cache (vocab())
VOCAB_REFRESH = 300  # texts added since the cache was built before it is built again
RESULT = {"granted": "won", "granted_leave": "won", "denied": "lost", "partial": "split"}
DATED_FIRST = 1 | 2 | 8 | 16 | 32 | 64 | 256    # the methods whose first date is a dated source (CN_DATED_FIRST in counsel.js)
ENDED = {"W", "S", "T"}
SIDE = {"plaintiff": "p", "defendant": "d"}
# Roles whose motion is aimed at a party on the movant's own side: no opposing counsel is tied.
SAME_SIDE_ROLES = {"cross-claimant", "cross-defendant"}


def _is_atty(name: str) -> bool:
    t = (name or "").strip()
    return bool(re.search(r"[a-z]{2}", t, re.I)) and not re.match(r"\d", t) and not re.match(r"(?i)pro\.?\s*se\b", t)


class Counsel:
    """The published counsel of record by case, from data/counsel_index.json."""

    def __init__(self, ix: dict):
        people = ix.get("people") or []
        firms = ix.get("firms") or []
        self.people = [(p[0] or "", p[1] or (p[0] or "").lower()) for p in people]
        self.firms = [(f[0] or "", f[1] or (f[0] or "").lower()) for f in firms]
        # The firm a relationship without one takes: the firm on the attorney's latest record that names one, on any side
        # (the Counsel page's rule, cnIndex() in counsel.js, so a motion counts for the firm whose page lists the case).
        latest: dict[int, tuple[str, int]] = {}
        rows = []
        for r in ix.get("rows") or []:
            if not isinstance(r, list) or len(r) < 11 or r[7] not in ("H", "M"):
                continue
            p = r[1] if isinstance(r[1], int) and 0 <= r[1] < len(self.people) else None
            if p is None or not self.people[p][0].strip():
                continue
            f = r[2] if isinstance(r[2], int) and 0 <= r[2] < len(self.firms) and self.firms[r[2]][0] else -1
            last = (r[9] or r[8] or "")[:10]
            if f >= 0 and (p not in latest or last > latest[p][0]):
                latest[p] = (last, f)
            if not _is_atty(self.people[p][0]) or r[5] not in ("p", "d"):
                continue
            rows.append({"case": r[0], "p": p, "f": f, "party": (r[3] or "").strip(), "side": r[5], "status": r[6],
                         "first": (r[8] or "")[:10], "last": last, "methods": r[10] if isinstance(r[10], int) else 0})
        self.by_case: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            if row["f"] < 0 and row["p"] in latest:
                row["f"] = latest[row["p"]][1]          # the firm the attorney's latest other record names
            row["ptoks"] = M.tokens(row["party"])
            self.by_case[row["case"]].append(row)

    def pn(self, row) -> str:
        return self.people[row["p"]][1]

    def fn(self, row) -> str:
        return self.firms[row["f"]][1] if row["f"] >= 0 else ""

    def unit(self, row) -> str:
        return "f:" + self.fn(row) if row["f"] >= 0 else "p:" + self.pn(row)


def at_ruling(rows: list[dict], date: str) -> list[dict]:
    """The relationships in force on the ruling's date, as far as the records show."""
    out = []
    for r in rows:
        if r["status"] in ENDED and r["last"] and r["last"] < date:
            continue
        if r["methods"] & DATED_FIRST and r["first"] and r["first"] > date:
            continue
        out.append(r)
    return out


def side_parties(case: str, side: str, wl_lists: dict, wl_dockets: dict, rows: list[dict]) -> list[str] | None:
    """The parties on one side: the Westlaw party list, else a Westlaw docket's parties, else the parties every record on
    that side names. None when not known."""
    w = wl_lists.get(case)
    if w and (w.get("pp") or w.get("dp")):
        return list(w.get("pp" if side == "p" else "dp") or [])
    d = wl_dockets.get(case)
    if d and d.get("parties"):
        want = "plaintiff" if side == "p" else "defendant"
        return [p.get("name", "") for p in d["parties"]
                if want in (p.get("type") or "").lower() and not re.search(r"counter|third|cross", (p.get("type") or "").lower())]
    on = [r for r in rows if r["side"] == side]
    if on and all(r["party"] for r in on):
        return sorted({r["party"] for r in on})
    return None


def covered(party: str, mv_tokens: set) -> bool:
    """True when the movant's words name the party: its last distinctive word (a person's surname: "James M. Garner" is
    named by "James Garner", not by "James Smith"), else any distinctive word of it."""
    pt = M.tokens(party)
    if not pt:
        return False
    words = [w.strip("'-") for w in re.findall(r"[A-Za-z][A-Za-z'&\-]{2,}", (party or "").lower())]
    last = words[-1] if words else ""
    return last in mv_tokens if last in pt else bool(pt & mv_tokens)


def tie(C: Counsel, rows: list[dict], side: str, mv_tokens: set, named: bool, parties: list[str] | None,
        moving: bool) -> tuple[list[dict], str]:
    """The relationships on one side tied to the motion, and how (a, p, s, f, or "" when none)."""
    on = [r for r in rows if r["side"] == side]
    if not on:
        return [], ""
    # Every party on the side is a named movant ("by which Defendants Sher Garner Cahill Richter Klein & Hilbert LLC, James
    # Garner, Joshua Force, and Stuart Kottle seek dismissal", Lingle v. Sher Garner, 2:26-cv-00261 doc 63): every lawyer on
    # the side represents a movant, though the records name no party for the lawyer.
    if moving and named and mv_tokens and parties and all(covered(x, mv_tokens) for x in parties) \
            and not any(r["party"] and not covered(r["party"], mv_tokens) for r in on):
        return on, "a"
    if moving and named and mv_tokens:
        hit = [r for r in on if r["ptoks"] and r["ptoks"] & mv_tokens]
        if hit:
            units = {C.unit(r) for r in hit}
            return hit + [r for r in on if not r["party"] and C.unit(r) in units and r not in hit], "p"
    others = [r for r in on if r["party"] and not (moving and named and r["ptoks"] & mv_tokens)]
    if parties is not None and len(parties) == 1:
        sole = M.tokens(parties[0])
        if not moving or not named or not mv_tokens or not sole or sole & mv_tokens:
            return on, "s"
    if not (moving and others) and len({C.unit(r) for r in on}) == 1:
        return on, "f"
    return [], ""


def motions_of(row: dict) -> list[tuple[str, str]]:
    """(docket number, outcome) of each motion the ruling decides."""
    if row.get("motions"):
        return [(str(m[0]), str(m[1])) for m in row["motions"] if m and len(m) >= 2]
    return [(str(row.get("motion_doc") or ""), str(row.get("outcome") or ""))]


def kind_of(o: dict, doc: str, name: str, single: bool, counted: str, opinion_flags) -> str:
    """The motion category of one motion, as the site files rulings (motionCategory() in shared.js): the ruling's own
    for a ruling on one motion and for the motion a ruling is counted for (`counted`, its outcome row's motion_doc);
    else the category of the event the Written Opinions Report gives a ruling on that motion alone. A Rule 41 motion
    filed as a motion to dismiss is not a Rule 12 motion."""
    if single or not name or (doc and doc == counted):
        if single or (doc and doc == counted) or doc == "":
            return outcome_text.category(o.get("event", ""), int(o.get("r12") or 0), int(o.get("r56") or 0))
        return "othermotion"
    plain = outcome_text.motion_name(name) or name
    event = import_written_opinions.event_for({"text": "", "motions": [{"name": plain}], "doc": ""})
    f = opinion_flags(event)
    r12 = int(f.get("r12") or 0) and doc not in (o.get("r41") or []) and not outcome_text.VOLUNTARY_RE.search(name) \
        and not outcome_text.PROSECUTE_RE.search(name)
    return outcome_text.category(event, int(r12), int(f.get("r56") or 0))


def _words(o, w, text, multi):
    """{docket number: the decretal words naming that motion} and {docket number: the motion's name}."""
    names = {str(m["doc"]): m.get("name", "") for m in (w or {}).get("motions", []) if m.get("doc")}
    words: dict[str, str] = {}
    if multi:
        for src, body in (("docket", (w or {}).get("text", "")), ("order", text)):
            if not body:
                continue
            for d, _, wd in outcome_text.per_motion(body, o.get("event", ""), src, o["doc"]):
                words.setdefault(d, wd)
                names.setdefault(d, outcome_text.motion_name(wd) or "")
    return words, names


def _key(o, row, w, text, wl) -> str:
    return "|".join([str(VERSION), str(row.get("rv", "")), json.dumps(motions_of(row)), str(len(text or "")),
                     str(len((w or {}).get("text", ""))), str(len((wl or {}).get("pp") or []) + len((wl or {}).get("dp") or [])),
                     o.get("title", "")[:80], o.get("event", "")[:160]])


def vocab(data: Path, root) -> Counter:
    """movant.VOCAB from its cache (data/scorecard_vocab.json), built again from the opinion texts when the cache is
    missing or VOCAB_REFRESH texts behind (a build reads every text, about 15 seconds). The cache leaves out counts under
    VOCAB_MIN: movant._should_join joins only into a word seen 20 times or more, and a half seen fewer than 5 times
    decides the same as a half never seen."""
    paths = sorted(Path(root).glob("*.txt"))
    path = data / "scorecard_vocab.json"
    try:
        c = json.loads(path.read_text())
        if isinstance(c, dict) and isinstance(c.get("words"), dict) and len(paths) - int(c.get("texts") or 0) < VOCAB_REFRESH:
            return Counter(c["words"])
    except (OSError, ValueError, TypeError):
        pass
    keep = {k: n for k, n in sorted(M.build_vocab(paths).items()) if n >= VOCAB_MIN}
    path.write_text(json.dumps({"texts": len(paths), "words": keep}, ensure_ascii=False, separators=(",", ":")) + "\n")
    return Counter(keep)


def build(opinions: list[dict], outcomes: dict, wo: dict, store, counsel_index: dict, westlaw: dict, state: dict,
          rules_on_motion, opinion_flags, get_vocab=None) -> tuple[dict, dict, Counter]:
    """The scorecard and the reader's state. `state` is the last state (data/scorecard_state.json), {} on the first
    run. get_vocab returns movant.VOCAB, called the first time a ruling is read (default: built from the texts).
    Returns (scorecard, state, counts)."""
    C = Counsel(counsel_index or {})
    wl_lists = (westlaw or {}).get("lists") or {}
    wl_dockets = (westlaw or {}).get("dockets") or {}
    old = (state or {}).get("rulings") or {}
    keep: dict[str, list] = {}
    stats: Counter = Counter()
    motions, ties = [], []
    vocab_ready = bool(M.VOCAB)
    for o in sorted(opinions, key=lambda x: (x.get("date", ""), x["case"], int(x["doc"]) if str(x["doc"]).isdigit() else 0)):
        key = f"{o['case']}|{o['doc']}"
        row = outcomes.get(key)
        if not row or not rules_on_motion(o):
            continue
        stats["rulings"] += 1
        w = wo.get((o["case"], o["doc"]))
        wl = wl_lists.get(o["case"])
        mlist = motions_of(row)
        single = len(mlist) == 1
        # Read only what the scorecard can use: a ruling with a scored outcome in a case with counsel on file.
        if not any(v in RESULT for _, v in mlist) or o["case"] not in C.by_case:
            continue
        text = None
        k = None
        cached = old.get(key)
        if cached:
            text = store.read(o["case"], o["doc"])[0] if store is not None else ""
            k = _key(o, row, w, text, wl)
        if cached and cached[0] == k:
            got = cached[1]
        else:
            if text is None:
                text = store.read(o["case"], o["doc"])[0] if store is not None else ""
            k = k or _key(o, row, w, text, wl)
            if not vocab_ready:
                if get_vocab is not None:
                    M.VOCAB = get_vocab()
                elif store is not None:
                    M.VOCAB = M.build_vocab(sorted(Path(store.root).glob("*.txt")))
                vocab_ready = True
            words, names = _words(o, w, text, not single)
            read = M.read(text, (w or {}).get("text", ""), o.get("title", ""), wl, [d for d, _ in mlist], words)
            got = {d: [read[d]["side"], read[d]["movant"], int(read[d]["named"]), read[d]["source"], read[d]["pattern"],
                       read[d].get("roles", []), names.get(d, "")] for d, _ in mlist}
            stats["read"] += 1
        keep[key] = [k, got]
        rows = at_ruling(C.by_case.get(o["case"], []), o.get("date", ""))
        for d, v in mlist:
            stats["motions"] += 1
            if v not in RESULT:
                continue
            side, name, named, source, pattern, roles, mname = got.get(d) or ["unknown", "", 0, "", "", [], ""]
            s = SIDE.get(side)
            stats["scored outcome"] += 1
            if not s:
                stats["movant side not plaintiff or defendant"] += 1
                continue
            mv = M.tokens(name) if named else set()
            parties_m = side_parties(o["case"], s, wl_lists, wl_dockets, rows)
            mrows, mhow = tie(C, rows, s, mv, bool(named), parties_m, True)
            other = "d" if s == "p" else "p"
            orows, ohow = ([], "") if set(roles or []) & SAME_SIDE_ROLES else \
                tie(C, rows, other, set(), False, side_parties(o["case"], other, wl_lists, wl_dockets, rows), False)
            if not mrows and not orows:
                stats["no counsel tied"] += 1
                continue
            # an attorney on both sides of one motion is a records error: left out
            both = {C.pn(r) for r in mrows} & {C.pn(r) for r in orows}
            i = len(motions)
            motions.append([o["case"], o["doc"], d, o.get("date", ""), o.get("judge", ""),
                            kind_of(o, d, mname, single, str(row.get("motion_doc") or ""), opinion_flags), v, s, name[:120], source])
            seen = set()
            for role, how, lst in (("m", mhow, mrows), ("o", ohow, orows)):
                for r in lst:
                    pn = C.pn(r)
                    if pn in both or (pn, role) in seen:
                        continue
                    seen.add((pn, role))
                    dated = int(bool(r["methods"] & DATED_FIRST) and bool(r["first"]) and r["first"] <= o.get("date", ""))
                    ties.append([i, pn, C.fn(r), role, how, dated])
            stats["motions tied"] += 1
            stats["movant counsel tied"] += bool(mrows)
            stats["opposing counsel tied"] += bool(orows)
    per = Counter(t[1] for t in ties)
    cov = {"rulings": stats["rulings"], "motions": stats["motions"], "scored_outcome": stats["scored outcome"],
           "tied": stats["motions tied"], "movant_tied": stats["movant counsel tied"], "opposing_tied": stats["opposing counsel tied"],
           "attorneys": len(per), "attorneys_5": sum(1 for v in per.values() if v >= 5), "attorneys_10": sum(1 for v in per.values() if v >= 10)}
    card = {"v": VERSION, "fields": {"motions": ["case", "ruling", "motion", "date", "judge", "kind", "outcome", "movant_side", "movant", "source"],
                                     "ties": ["motion", "attorney", "firm", "role", "basis", "dated"]},
            "coverage": cov, "motions": motions, "ties": ties}
    return card, {"v": VERSION, "rulings": keep}, stats


def _dump(card: dict) -> str:
    lines = ["{"]
    head = {k: v for k, v in card.items() if k not in ("motions", "ties")}
    for k, v in head.items():
        lines.append(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    for k in ("motions", "ties"):
        rows = card.get(k) or []
        lines.append(f"{json.dumps(k)}: [")
        lines.append(",\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
        lines.append("]," if k == "motions" else "]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def run(data: Path, opinions, outcomes, wo, store, today: str, rules_on_motion, opinion_flags) -> str:
    """One pass: read what changed, write the files when they change, and return a run note ("" when nothing changed)."""
    load = lambda name, default: json.loads((data / name).read_text()) if (data / name).exists() else default  # noqa: E731
    card, state, stats = build(opinions, outcomes, wo, store, load("counsel_index.json", {}), load("counsel_westlaw.json", {}),
                               load("scorecard_state.json", {}), rules_on_motion, opinion_flags,
                               get_vocab=(lambda: vocab(data, store.root)) if store is not None else None)
    path = data / "scorecard.json"
    old = load("scorecard.json", {})
    same = {k: v for k, v in old.items() if k != "updated"} == json.loads(json.dumps(card))
    if not same:
        card = {"v": card["v"], "updated": today, **{k: v for k, v in card.items() if k != "v"}}
        path.write_text(_dump(card))
    spath = data / "scorecard_state.json"
    if load("scorecard_state.json", {}) != json.loads(json.dumps(state)):
        spath.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n")
    if same:
        return ""
    c = card["coverage"]
    return (f"Scorecard: {c['tied']} motions tied to counsel ({stats['read']} rulings read), "
            f"{c['attorneys']} attorneys")
