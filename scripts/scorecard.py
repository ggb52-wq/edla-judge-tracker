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
    a  every attorney on the moving side when every party on that side is a named movant and no record on the side names
       another party
    p  the attorneys whose record names a party matching the movant's name (shared distinctive words; a company by its
       first distinctive word, a person by surname), with their firm's other attorneys on that side whose record does not
       name a party
    s  every attorney on the moving side when that side has one party (the Westlaw party list, else the parties the
       records name), and that party does not have a different name than the movant
    f  every attorney on the moving side when they all practice at one firm and no record on that side names another
       party
    e  every attorney on the side when each of them appears for every party the records name there, those parties are the
       side's parties, and (for a movant named only by role) the opinion does not name another party on that side
  On the opposing side, s, f, or e. A cross-claim motion between parties on one side has no opposing counsel here.
  A movant the reader names without a side takes the side of the records that name it (record_side()).
  A relationship that ended (withdrawal, substitution, termination) before the ruling's date is left out, and so is one
  whose first dated source (a docket entry, a signed filing, a party list, a news report) comes after the ruling.
  A party the ruling calls self-represented ("pro se plaintiff Alford Lee Rose", "Plaintiff—now acting pro se") has no
  counsel tied: the Westlaw lists name a lawyer who withdrew before the ruling or enrolled after it, without dates
  (movant.pro_se_sides(), pro_se_cut()). A ruling that says counsel enrolled for a party is not read for this.
  `dated` marks a relationship whose first dated source comes on or before the ruling; the rest rest on a record read
  later (a Westlaw list read Dec. 18, 2026), which does not show when the attorney entered the case.

Coverage (`coverage.funnel` in data/scorecard.json)
  Every motion a written opinion decides, counted through the stages of FUNNEL by motion type, district judge, and the
  year in the case number: decided; granted, denied, or granted in part; in a case with counsel on file; moving party
  placed on a side; counsel tied. The Counsel page draws it beside the board, so a reader sees how many motions of each
  type the record scores and where the rest fall out.

Files
  data/scorecard.json        what the site reads: motions, ties, coverage (rewritten only when it changes)
  data/scorecard_state.json  the movant readings by ruling, so a ruling is read again only when its inputs change, and the
                             motion names of rulings the reader does not read (for the motion type in the coverage)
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

VERSION = 5          # raise when the reader or the rules change: every ruling is read again on the next pass
VOCAB_MIN = 5        # the fewest times a word is seen to be kept in the word-count cache (vocab())
VOCAB_REFRESH = 300  # texts added since the cache was built before it is built again
RESULT = {"granted": "won", "granted_leave": "won", "denied": "lost", "partial": "split"}
DATED_FIRST = 1 | 2 | 8 | 16 | 32 | 64 | 256    # the methods whose first date is a dated source (CN_DATED_FIRST in counsel.js)
ENDED = {"W", "S", "T"}
SIDE = {"plaintiff": "p", "defendant": "d"}
FULL = {"p": "plaintiff", "d": "defendant"}
# Roles whose motion is aimed at a party on the movant's own side: no opposing counsel is tied.
SAME_SIDE_ROLES = {"cross-claimant", "cross-defendant"}
# The stages a motion decided by written opinion passes on its way to the scorecard (coverage.funnel).
FUNNEL = ["decided", "scored", "counsel", "side", "tied"]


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


def record_side(rows: list[dict], mv_tokens: set) -> str | None:
    """p or d when the movant the reader named is a party the counsel records place on one side only."""
    if not mv_tokens:
        return None
    sides = {r["side"] for r in rows if r["party"] and covered(r["party"], mv_tokens)}
    return sides.pop() if len(sides) == 1 else None


ORG_WORD = re.compile(r"(?i)\b(?:l\.?l\.?c|inc|incorporated|corp|corporation|co|company|companies|ltd|limited|l\.?l\.?p|l\.?p|"
                      r"p\.?l\.?l\.?c|plc|a\.?p\.?c|n\.?a|group|holdings?|association|bank|trust|insurance|underwriters|parish|city|"
                      r"county|department|board|district|office|university|school|church|hospital|services?|authority|commission|"
                      r"agency|partners(?:hip)?|fund|foundation|society|union|council|systems?|industries|enterprises)\b\.?")


def covered(party: str, mv_tokens: set) -> bool:
    """True when the movant's words name the party: a person by the last distinctive word (the surname: "James M. Garner"
    is named by "James Garner", not by "James Smith"), a company or public body by its first distinctive word ("Artist
    Publishing Group, LLC" is not named by "Sony/ATV Music Publishing LLC", 2:23-cv-01308 doc 70), else any distinctive
    word."""
    pt = M.tokens(party)
    if not pt:
        return False
    words = [w.strip("'-") for w in re.findall(r"[A-Za-z][A-Za-z'&\-]{2,}", (party or "").lower())]
    if ORG_WORD.search(party or ""):
        first = next((w for w in words if w in pt), "")
        return first in mv_tokens
    last = words[-1] if words else ""
    return last in mv_tokens if last in pt else bool(pt & mv_tokens)


def _party_key(x: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (x or "").lower())).strip()


def _forms(w: str) -> set:
    """A distinctive word as itself, without a possessive's "s", and without its apostrophes and hyphens."""
    w = re.sub(r"'s$", "", w)
    return {w, w.replace("'", "").replace("-", "")}


def _parts(w: str) -> set:
    """The parts of a word joined by an apostrophe or a hyphen, three letters or more."""
    return {p for p in re.split(r"['\-]", re.sub(r"'s$", "", w)) if len(p) >= 3}


def _unlisted(listed: set, known: set) -> set:
    """The words of the parties the opinion lists on a side (role_sides()) that the records' parties do not use. A word
    the records use in another form counts as used: "Roger Dale Ramsey's motion" where the records name Roger Dale Ramsey
    (2:23-cv-00632 doc 19), and "Ochsner -Acadia, LLC" in the opinion where the records name Ochsner-Acadia LLC (Hamm v.
    Acadia Healthcare, 2:20-cv-01515 doc 258). A word joined by a hyphen or an apostrophe counts as used when the records
    use each of its parts: the records keep a party's name as filed, and "O’Neil" there gives only "neil"."""
    have = set()
    for k in known:
        have |= _forms(k) | _parts(k)
    return {w for w in listed if not (_forms(w) & have) and not (_parts(w) and _parts(w) <= have)}


def tie(C: Counsel, rows: list[dict], side: str, mv_tokens: set, named: bool, parties: list[str] | None,
        moving: bool, listed=None) -> tuple[list[dict], str]:
    """The relationships on one side tied to the motion, and how (a, p, s, f, e, or "" when none). listed() gives the
    distinctive words of the parties the opinion names with a role of this side."""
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
    # Every lawyer on the side appears for every party the records name there, and those parties are the side's parties:
    # whichever of them moved or opposed, these lawyers represented it ("Defendants" in McDonnel Group v. Starr Surplus Lines,
    # 2:18-cv-01380 doc 995: Carroll Warren & Parker, Bagneris Pieksen, and Clifton Decker for both Lexington and Starr).
    if on and all(r["party"] for r in on):
        names = {_party_key(r["party"]) for r in on}
        per: dict[str, set] = defaultdict(set)
        for r in on:
            per[C.pn(r)].add(_party_key(r["party"]))
        known = set().union(*[r["ptoks"] for r in on])
        # A movant named only by role ("Defendants") is taken for one of those parties only when the opinion names no other
        # party on the side: in Greenwald v. Landry (2:22-cv-02371 doc 98) the records name only the city defendants, and the
        # state defendants moved.
        unlisted = moving and not (named and mv_tokens) and listed is not None and bool(_unlisted(listed(), known))
        if len(names) >= 2 and all(v == names for v in per.values()) and (
                not parties or all(covered(x, known) for x in parties)) and (
                not (moving and named and mv_tokens) or any(r["ptoks"] & mv_tokens for r in on)) and not unlisted:
            return on, "e"
    return [], ""


def pro_se_cut(rows: list[dict], names: list[str] | None) -> list[dict]:
    """The relationships left on a side whose party the ruling calls self-represented (movant.pro_se_sides()): none when
    the ruling gives the role alone ("Plaintiff—now acting pro se"), else those whose record names another party on the
    side. Whitfield v. Pere Antoine (2:24-cv-00806 doc 128) rules on motions against "pro se Plaintiff" and her former
    lawyer, whom a Westlaw list names as her attorney."""
    if not names:
        return rows
    if "" in names:
        return []
    toks = [t for t in (M.tokens(n) for n in names) if t]
    return [r for r in rows if r["party"] and not any(covered(r["party"], t) for t in toks)]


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


def _yy(case: str) -> str:
    """The year in a case number, as written there ("22" for 2:22-cv-01205)."""
    m = re.match(r"\d:(\d\d)-", case or "")
    return m.group(1) if m else ""


def _names_unread(o, row, w, wl, store, mlist, single, counted, cached, keep, key) -> dict:
    """{docket number: motion name} for a ruling the movant reader does not read, as _words() gives them, for the motion
    type in the coverage: only a ruling on several motions needs the names (kind_of), and only when the Written Opinions
    Report does not name each motion; then the names read from the texts are kept under the ruling's key."""
    need = [d for d, _ in mlist if d and d != counted]
    if single or not need:
        return {}
    names = {str(m["doc"]): m.get("name", "") for m in (w or {}).get("motions", []) if m.get("doc")}
    if all(names.get(d) for d in need):
        return names
    text = store.read(o["case"], o["doc"])[0] if store is not None else ""
    k = _key(o, row, w, text, wl)
    got = cached[1] if cached and cached[0] == k else _words(o, w, text, True)[1]
    keep[key] = [k, got]
    return got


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
    old_names = (state or {}).get("names") or {}
    keep: dict[str, list] = {}
    keep_names: dict[str, list] = {}
    stats: Counter = Counter()
    motions, ties = [], []
    funnel: dict[tuple, list] = {}
    span = {"from": ""}
    vocab_ready = bool(M.VOCAB)

    def need_vocab():
        """movant.VOCAB, loaded once. The movant reader and listed_on() both read text through movant.normalize(), which
        rejoins split words by it, so a pass that reads no ruling loads it too: without it, the first pass after the
        readings read "Ro ger Dale Ramsey" where the reading's pass read "Roger Dale Ramsey" (2:23-cv-00632 doc 19), and
        the two passes tied different counsel."""
        nonlocal vocab_ready
        if vocab_ready:
            return
        if get_vocab is not None:
            M.VOCAB = get_vocab()
        elif store is not None:
            M.VOCAB = M.build_vocab(sorted(Path(store.root).glob("*.txt")))
        vocab_ready = True

    def stage(o, kind, n):
        """One motion through the first n stages of FUNNEL."""
        f = funnel.setdefault((kind, o.get("judge") or "", _yy(o["case"])), [0] * len(FUNNEL))
        for i in range(n):
            f[i] += 1
        d = o.get("date") or ""
        if d and (not span["from"] or d < span["from"]):
            span["from"] = d
    for o in sorted(opinions, key=lambda x: (x.get("date", ""), x["case"], int(x["doc"]) if str(x["doc"]).isdigit() else 0)):
        if not rules_on_motion(o):
            continue
        key = f"{o['case']}|{o['doc']}"
        row = outcomes.get(key)
        if not row:
            # an outcome the readers have not read: one motion, of the ruling's own type, not scored
            stage(o, kind_of(o, "", "", True, "", opinion_flags), 1)
            continue
        stats["rulings"] += 1
        w = wo.get((o["case"], o["doc"]))
        wl = wl_lists.get(o["case"])
        mlist = motions_of(row)
        single = len(mlist) == 1
        counted = str(row.get("motion_doc") or "")
        # Read only what the scorecard can use: a ruling with a scored outcome in a case with counsel on file. The rest
        # count in the coverage by motion type.
        if not any(v in RESULT for _, v in mlist) or o["case"] not in C.by_case:
            names = _names_unread(o, row, w, wl, store, mlist, single, counted, old_names.get(key), keep_names, key)
            for d, v in mlist:
                stage(o, kind_of(o, d, names.get(d, ""), single, counted, opinion_flags), 2 if v in RESULT else 1)
            continue
        text = None
        k = None
        cached = old.get(key)
        if cached:
            text = store.read(o["case"], o["doc"])[0] if store is not None else ""
            k = _key(o, row, w, text, wl)
        if cached and cached[0] == k:
            got = cached[1]
            prose = cached[2] if len(cached) > 2 and isinstance(cached[2], dict) else \
                M.pro_se_sides(text, (w or {}).get("text", ""))
        else:
            if text is None:
                text = store.read(o["case"], o["doc"])[0] if store is not None else ""
            k = k or _key(o, row, w, text, wl)
            need_vocab()
            words, names = _words(o, w, text, not single)
            read = M.read(text, (w or {}).get("text", ""), o.get("title", ""), wl, [d for d, _ in mlist], words)
            got = {d: [read[d]["side"], read[d]["movant"], int(read[d]["named"]), read[d]["source"], read[d]["pattern"],
                       read[d].get("roles", []), names.get(d, "")] for d, _ in mlist}
            prose = M.pro_se_sides(text, (w or {}).get("text", ""))
            stats["read"] += 1
        keep[key] = [k, got, prose]
        rows = at_ruling(C.by_case.get(o["case"], []), o.get("date", ""))
        listed_cache: dict = {}

        def listed_on(sd, text=text):
            if "v" not in listed_cache:
                need_vocab()
                t = M.normalize(text or "", limit=M.READ_CHARS)
                rs = M.role_sides(t, M.body_start_of(t)) if t else {}
                listed_cache["v"] = {"p": {w for w, x in rs.items() if x == "plaintiff"}, "d": {w for w, x in rs.items() if x == "defendant"}}
            return listed_cache["v"][sd]
        for d, v in mlist:
            stats["motions"] += 1
            side, name, named, source, pattern, roles, mname = got.get(d) or ["unknown", "", 0, "", "", [], ""]
            kind = kind_of(o, d, mname, single, counted, opinion_flags)
            if v not in RESULT:
                stage(o, kind, 1)
                continue
            s = SIDE.get(side)
            if not s and side == "unknown" and named and name:
                s = record_side(rows, M.tokens(name))
            stats["scored outcome"] += 1
            if not s:
                stats["movant side not plaintiff or defendant"] += 1
                stage(o, kind, 3)
                continue
            mv = M.tokens(name) if named else set()
            parties_m = side_parties(o["case"], s, wl_lists, wl_dockets, rows)
            mrows, mhow = tie(C, rows, s, mv, bool(named), parties_m, True, listed=lambda sd=s: listed_on(sd))
            other = "d" if s == "p" else "p"
            orows, ohow = ([], "") if set(roles or []) & SAME_SIDE_ROLES else \
                tie(C, rows, other, set(), False, side_parties(o["case"], other, wl_lists, wl_dockets, rows), False)
            # a party the ruling calls self-represented: its lawyers in the records had left the case or came later
            cut_m, cut_o = pro_se_cut(mrows, prose.get(FULL[s])), pro_se_cut(orows, prose.get(FULL[other]))
            stats["pro se ties dropped"] += len(mrows) - len(cut_m) + len(orows) - len(cut_o)
            mrows, orows = cut_m, cut_o
            # an attorney on both sides of one motion is a records error: left out
            both = {C.pn(r) for r in mrows} & {C.pn(r) for r in orows}
            i = len(motions)
            got_ties, seen = [], set()
            for role, how, lst in (("m", mhow, mrows), ("o", ohow, orows)):
                for r in lst:
                    pn = C.pn(r)
                    if pn in both or (pn, role) in seen:
                        continue
                    seen.add((pn, role))
                    dated = int(bool(r["methods"] & DATED_FIRST) and bool(r["first"]) and r["first"] <= o.get("date", ""))
                    got_ties.append([i, pn, C.fn(r), role, how, dated])
            if not got_ties:
                stats["no counsel tied"] += 1
                stage(o, kind, 4)
                continue
            motions.append([o["case"], o["doc"], d, o.get("date", ""), o.get("judge", ""), kind, v, s, name[:120], source])
            ties.extend(got_ties)
            stage(o, kind, 5)
            stats["motions tied"] += 1
            stats["movant counsel tied"] += any(t[3] == "m" for t in got_ties)
            stats["opposing counsel tied"] += any(t[3] == "o" for t in got_ties)
    per = Counter(t[1] for t in ties)
    cov = {"rulings": stats["rulings"], "motions": stats["motions"], "scored_outcome": stats["scored outcome"],
           "tied": stats["motions tied"], "movant_tied": stats["movant counsel tied"], "opposing_tied": stats["opposing counsel tied"],
           "attorneys": len(per), "attorneys_5": sum(1 for v in per.values() if v >= 5), "attorneys_10": sum(1 for v in per.values() if v >= 10),
           "funnel": {"from": span["from"], "fields": ["kind", "judge", "year", *FUNNEL], "rows": [[*k, *v] for k, v in sorted(funnel.items())]}}
    card = {"v": VERSION, "fields": {"motions": ["case", "ruling", "motion", "date", "judge", "kind", "outcome", "movant_side", "movant", "source"],
                                     "ties": ["motion", "attorney", "firm", "role", "basis", "dated"]},
            "coverage": cov, "motions": motions, "ties": ties}
    return card, {"v": VERSION, "rulings": keep, "names": keep_names}, stats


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
