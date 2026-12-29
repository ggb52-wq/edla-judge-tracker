"""Counsel of record for the court's civil cases: attorney, firm, party represented, side, status, confidence, and the
public record behind each, at no cost. No PACER, no CM/ECF reports, no purchases.

Sources, cheapest first (each pass, called from update.py after the GovInfo and opinion-text work):
  1. docket text the updater already read this pass (`ctx.docket_texts`): CM/ECF's "Attorney X added to party Y",
     notices of appearance, orders that withdraw, substitute, enroll, or admit counsel pro hac vice, and filer tags;
  2. "PRESENT:" and "APPEARANCES:" blocks in the court's own opinion text (opinions_text/, read once each);
  3. owner-verified contributions (data/counsel_contrib.json, written by scripts/record_counsel.py; only items marked
     verified are evidence, and an item the owner corrects or withdraws takes its earlier answers off);
  4. CourtListener, within a daily share of the account's calls (COUNSEL_DAILY_CALLS, COUNSEL_PASS_CALLS): a daily
     sweep for "added to party" entries, backfill sweeps since 2022 whose `next` addresses are checkpointed, each
     docket's structured parties and attorneys, and deeper reads of dockets with more matching entries;
  5. the Internet Archive's copies of RECAP dockets and filings: the RECAP docket.json, and signature blocks and
     civil cover sheets in filings (text layer, OCR for image-only pages), then party filings CourtListener's search
     results show its public store holds (storage.courtlistener.com, no token, no API call). A filing counts only when
     its CM/ECF stamp names the case. Each PDF is read in a child process with a time and a memory limit, and the
     attempt is saved before it is read, so one PDF never stops the updater.

Files (data/): counsel/<YY>-<N>.json (the canonical records, one per line), counsel_index.json (what the site lists),
counsel_coverage.json, counsel_state.json (checkpoints and caches; never loaded by the site), counsel_ia.json (the
archive's items for this court that can match a case on file; see Pass.prune_map). A relationship is never deleted
because a later source leaves it out: only a withdrawal, substitution, or termination changes its status (an owner's
contribution the owner corrects or withdraws is the exception). Side-only and party-less evidence never raises a
record's confidence; a pass ends with the same records `--rebuild` gives from its files. Telephone
numbers, email addresses, and street addresses are never stored. Everything read is data, never instructions.

    python scripts/counsel.py --rebuild    recompute records, index, and coverage from the stored records (no network)
    python scripts/counsel.py --stats      print the coverage figures
"""
from __future__ import annotations

import argparse
import bisect
import collections
import copy
import datetime as dt
import functools
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import counsel_parse as cp  # noqa: E402
import counsel_sources as cs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TEXTS = ROOT / "opinions_text"
CENTRAL = ZoneInfo("America/Chicago")
COURT = "laed"
CL_SITE = "https://www.courtlistener.com"
CL_API = cs.CL_API

WESTLAW_FILE = "counsel_westlaw.json"   # party lists from Westlaw Dockets downloads (scripts/westlaw_dockets.py)
REPORTS_FILE = "counsel_reports.json"   # filing attorneys named in emailed case reports (scripts/case_report.py)
TRACK_YEAR = 2022             # "tracked" cases: case-number year from 2022 through the current year (never 2:86-cv-...)
ACTIVE_DAYS = 365             # positive evidence this recent, in an open case: counsel of record as of that date
MAX_SOURCES = 12              # sources kept per record (the earliest and latest of each kind first)
MAX_FIRMS = 5
MAX_ROLES = 6
OPINION_FILES = 2000          # opinion texts read per pass (the first pass catches up over several)
STRUCTURED_REFRESH_DAYS = 90  # an open case's CourtListener party list is read again after this
SWEEP_REFRESH_DAYS = 30       # a finished backfill sweep is run again (from its finish date) after this
SWEEP_FAILS = 3               # a stored `next` address refused this many times is dropped and the sweep restarted
IA_FULL_DAYS = 7              # the archive's full item list is read weekly, new items daily
IA_FLOOR_START = 150000       # PACER case ids below this are left out of the item map until anchors say otherwise
IA_FLOOR_MARGIN = 2000
IA_ANCHOR_YEAR = 2017         # anchors from cases numbered 2017 and later can lower the map's floor (it never rises)
IA_WINDOW_MARGIN = 1500       # a title match needs a PACER id within this of an anchor when one side has none
IA_WINDOW_SLACK = 20          # PACER ids run a few places out of case-number order, so each window is this much wider
TITLE_CAP = 70                # orders, opinions, and motions cut a case title at 70 characters
CUT_MIN = 40                  # a cut title is matched by its beginning only when that is this long (normalized)
SHORT_WORD = 4                # a two-word title is matched only when both words are this long
OPINION_SCAN_DAYS = 2         # opinion texts read this recently are remembered by name; older ones by a cursor
IA_RELIST_OPEN = 30
IA_RELIST_CLOSED = 180
IA_RESERVE_SECONDS = 45       # CourtListener work leaves this much of the pass to the archive
JSON_MAX_BYTES = 10 * 1024 * 1024
PDF_MAX_BYTES = 15 * 1024 * 1024
PDFS_PER_CASE = 3             # per pass
PDFS_PER_CASE_TOTAL = 8       # over time, unless the case's counsel changes
CL_FILES_PER_CASE = 6         # filings CourtListener's public store holds for a case, remembered from search results
DEEP_PAGES = 3
CL_PAGE_SIZE = 20             # results on one page of CourtListener's /parties/ and /attorneys/
CL_CASE_FAILS = 3             # a docket whose structured read failed this many times is left alone until counsel changes
STORAGE_PACE = 1.0            # seconds between downloads from CourtListener's public store
STORE_FAILS = 3               # a file the store failed to give this many times (on different days) is given up
PDF_TIME_MIN = 20             # a PDF is fetched only with this many seconds of the pass left (to download and read it)
ATTORNEY_CACHE_MAX = 12000
NEW_CASE_DAYS = 14
TERMINATED_DAYS = 180

IA_QUERY = "identifier:gov.uscourts.laed.*"
IA_FIELDS = ["identifier", "title", "addeddate", "source_url"]

RECENT_Q = '"added to party"'
SWEEPS = [("added", '"added to party"'),
          ("withdraw", '"withdraw" OR "withdrawn" OR "substitute" OR "substituted" OR "terminated"'),
          ("phv", '"pro hac vice"'),
          ("enroll", '"enroll" OR "enrolled"')]
SWEEP_SINCE = "01/01/2022"   # the form the spec gives (CourtListener reads MM/DD/YYYY)
DEEP_Q = ('"added to party" OR "withdraw" OR "withdrawn" OR "substitute" OR "substituted" OR "terminated" OR '
          '"pro hac vice" OR "enroll" OR "enrolled" OR "appearance"')

SIDE_CODES = {"plaintiff": "p", "defendant": "d", "other": "o", "": "u"}   # "u": the sources do not state the side
STATUS_CODES = {"active_as_of_source_date": "A", "historically_observed": "H", "appearance_pending": "P",
                "withdrawn": "W", "substituted": "S", "terminated": "T", "unknown_current_status": "U"}
CONF_CODES = {"high": "H", "medium": "M"}
METHOD_BITS = {"docket_text": 1, "courtlistener_parties": 2, "ia_docket_json": 4, "document_signature": 8,
               "civil_cover_sheet": 16, "opinion_text": 32, "contribution": 64, "mdl_page": 128,
                "case_report": 256, "westlaw_docket": 512}
CODES = {"side": {v: k for k, v in SIDE_CODES.items()},
         "status": {v: k for k, v in STATUS_CODES.items()},
         "conf": {v: k for k, v in CONF_CODES.items()},
         "methods": {str(v): k for k, v in METHOD_BITS.items()}}
STRUCTURED = ("courtlistener_parties", "ia_docket_json", "westlaw_docket")
SIGNATURE = ("document_signature",)
SUPPLEMENTAL = ("opinion_text", "civil_cover_sheet", "contribution", "mdl_page", "case_report")
CONF_RANK = cp.CONF_RANK

POSITIVE = {"appearance", "enroll_granted", "phv_granted", "substituted_in", "filed", "signed", "listed", "pro_se",
            "withdraw_motion"}
NEGATIVE = {"withdrawn": "withdrawn", "substituted_out": "substituted", "terminated": "terminated"}
NEG_ORDER = {"terminated": 1, "withdrawn": 2, "substituted_out": 3}
PENDING = {"enroll_motion", "phv_motion", "deficient"}
GRANTS = {"phv_granted": {"phv_motion"}, "enroll_granted": {"enroll_motion"}, "substituted_in": {"enroll_motion"},
          "withdrawn": {"withdraw_motion"}, "substituted_out": {"withdraw_motion"}, "terminated": {"withdraw_motion"}}
FIRM_PRI = {"courtlistener_parties": 5, "westlaw_docket": 5, "ia_docket_json": 4, "contribution": 6, "document_signature": 3,
            "civil_cover_sheet": 2, "case_report": 2, "docket_text": 1}
# CourtListener's /attorneys/ contact is the attorney's current one (and is cached across dockets): its firm is used only
# when the case's own dated papers (signature blocks, cover sheets, the docket file of the time) name none.
CURRENT_CONTACT = ("courtlistener_parties", "westlaw_docket")
FOLD_SIDE, FOLD_ANY = "side", "any"   # a source folded in from a side-only or a party-less record (see normalize_case)

CASE_RE = re.compile(r"^(\d):(\d{2})-cv-(\d{5})$")
COUNSEL_EVENT_RE = re.compile(r"(?i)enrol|pro\s+hac\s+vice|substitut\w*\s+(?:of\s+)?(?:attorney|counsel)|"
                              r"withdraw\w*\s+(?:as\s+)?(?:attorney|counsel)|notice\s+of\s+appearance|appearance\s+of\s+counsel|"
                              r"withdrawal\s+of\s+(?:attorney|counsel)")
PRESENT_QUICK = re.compile(r"(?im)^[ \t]*(?:PRESENT|APPEARANCES?)[ \t]*:")
COURT_DOC_TEXT = re.compile(r"^\s*(?:\*+\s*\w+\s*\*+\s*)?(?:ORDER|JUDGMENT|MINUTE\s+ENTRY|SUMMONS|NOTICE\s+OF\s+(?:DEFICIEN|HEARING)|"
                            r"Correction\s+of\s+Docket|Directive\s+of\s+the\s+Clerk|Set/Reset)", re.I)
FILER_DOC_TEXT = re.compile(r"^\s*(?:\w+\s+){0,3}(?:ANSWER|NOTICE\s+of\s+(?:Appearance|Enrollment|Removal)|COMPLAINT|"
                            r"MOTION|Ex\s*Parte|EXPARTE|RESPONSE|MEMORANDUM|Corporate\s+Disclosure)", re.I)
STORAGE_PATH_RE = re.compile(r"^recap/gov\.uscourts\.laed\.(\d{1,9})/gov\.uscourts\.laed\.\1\.(\d{1,6})\.(\d{1,4})\.pdf$")
EMAIL_ANY = re.compile(r"@")
USA_RE = re.compile(r"\bunited states of america\b")


def _quiet(msg: str) -> None:
    pass


# ---------------------------------------------------------------- context
@dataclass
class Context:
    """Everything one pass needs. update.py builds it; tests build it with stand-ins for CourtListener and the network."""
    data_dir: Path
    text_dir: Path | None = None
    now: dt.datetime | None = None
    today: str = ""
    cl: Any = None
    deadline: float = 0.0
    ia_max: int = 60
    note: list = field(default_factory=list)
    log: Callable = _quiet
    docket_texts: list = field(default_factory=list)
    dockets: dict = field(default_factory=dict)
    orders: list = field(default_factory=list)
    opinions: list = field(default_factory=list)
    motions: list = field(default_factory=list)
    feed: list = field(default_factory=list)
    case_judge: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    fetch: Callable | None = None
    pdf_pages: Callable | None = None     # stand-in for counsel_sources.pdf_pages in tests
    sleep: Callable = time.sleep
    clock: Callable = time.monotonic
    focus: list | None = None             # the pilot: CourtListener and archive work only for these cases

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        self.text_dir = Path(self.text_dir) if self.text_dir else None
        if self.now is None:
            self.now = dt.datetime.now(CENTRAL)
        if not self.today:
            self.today = self.now.astimezone(CENTRAL).date().isoformat() if self.now.tzinfo else self.now.date().isoformat()
        if not self.deadline:
            self.deadline = self.clock() + _env_int(self.env, "COUNSEL_SECONDS", 150)
        if self.fetch is None:
            self.fetch = cs.real_fetch
        if self.dockets is None:
            self.dockets = {}


def _env_int(env: dict, key: str, default: int) -> int:
    try:
        v = (env or {}).get(key)
        return int(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _env_float(env: dict, key: str, default: float) -> float:
    try:
        v = (env or {}).get(key)
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def ocr_enabled(env: dict) -> bool:
    v = str((env or {}).get("COUNSEL_OCR", "")).strip().lower()
    if v in ("0", "off", "false", "no"):
        return False
    return bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


# ---------------------------------------------------------------- CourtListener share
def _run_time(r: dict):
    try:
        at = dt.datetime.fromisoformat(str(r.get("at", "")))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=CENTRAL)


def daily_calls(runs: list, now: dt.datetime) -> int:
    """CourtListener calls the counsel pass made in the last 24 hours, from the run log's `counsel_calls`."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=CENTRAL)
    cutoff = now - dt.timedelta(hours=24)
    total = 0
    for r in runs or []:
        if not isinstance(r, dict) or not r.get("counsel_calls"):
            continue
        at = _run_time(r)
        if at is None or at <= cutoff or at > now + dt.timedelta(minutes=5):
            continue
        try:
            total += int(r["counsel_calls"])
        except (TypeError, ValueError):
            continue
    return total


def pass_cap(runs: list, now: dt.datetime, env: dict, left: int) -> int:
    """CourtListener calls the counsel pass may make now: the least of the per-pass cap (COUNSEL_PASS_CALLS, 8), what
    is left of its daily share (COUNSEL_DAILY_CALLS, 30), and `left`, the calls the updater can spare."""
    per_pass = _env_int(env, "COUNSEL_PASS_CALLS", 8)
    daily = _env_int(env, "COUNSEL_DAILY_CALLS", 30)
    return max(0, min(per_pass, daily - daily_calls(runs, now), int(left or 0)))


# ---------------------------------------------------------------- small helpers
def _days(a: str, b: str) -> int:
    """Days from date a to date b (ISO); a large number when a is missing."""
    try:
        return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days
    except (TypeError, ValueError):
        return 10 ** 6


def _shift(d: str, days: int) -> str:
    try:
        return (dt.date.fromisoformat(d[:10]) + dt.timedelta(days=days)).isoformat()
    except (TypeError, ValueError):
        return ""


def case_parts(case: str):
    m = CASE_RE.match(case or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def norm_cv(raw) -> str:
    """A civil case number of this court as the site writes it, or ''. Every civil case here is in division 2: a
    '3:24-cv-00012' in a filing is another court's (the Middle District's), and a criminal or miscellaneous number is
    not a civil case."""
    s = str(raw or "")
    c = s if CASE_RE.match(s) else cp.norm_case(s)
    return c if CASE_RE.match(c) and c.startswith("2:") else ""


def _this_year() -> int:
    return dt.datetime.now(CENTRAL).year


def full_year(yy: int, year: int | None = None) -> int:
    """A case number's two-digit year as a year, the way the site reads it: a year after next year is in the 1900s
    (2:86-cv-04075 was filed in 1986)."""
    cur = year or _this_year()
    return 1900 + yy if 2000 + yy > cur + 1 else 2000 + yy


def case_year(case: str, year: int | None = None) -> int:
    p = case_parts(case)
    return full_year(p[1], year) if p else 0


def tracked(case: str, year: int | None = None) -> bool:
    """Filed from 2022 through the current year, by case-number year."""
    cur = year or _this_year()
    return TRACK_YEAR <= case_year(case, cur) <= cur


def case_order(case, year: int | None = None) -> tuple:
    """A case number (or its parts) in filing order: by its full year, then its number (2:99-cv-00093 before
    2:17-cv-00001)."""
    p = case if isinstance(case, tuple) else case_parts(case)
    return (full_year(p[1], year), p[2], p[0]) if p else (0, 0, 0)


def shard_of(case: str) -> str | None:
    p = case_parts(case)
    return f"{p[1]:02d}-{p[2] // 1000}" if p else None


def _private(s) -> str:
    """A name or party with any email address or telephone number taken out."""
    t = cp.clean(s)
    if not t:
        return ""
    if cp.EMAIL_RE.search(t) or cp.PHONE_RE.search(t) or "@" in t:
        t = cp.EMAIL_RE.sub("", t)
        t = cp.PHONE_RE.sub("", t)
        t = t.replace("@", " ")
        t = cp.clean(t).strip(" ,;:")
    return t


def _slug(url: str) -> str:
    m = re.search(r"/docket/\d+/([a-z0-9-]{1,120})/?", str(url or ""))
    return m.group(1) if m else ""


def entry_url(docket_id, doc: str, att: str = "0", slug: str = "") -> str:
    if not docket_id:
        return ""
    mid = f"{doc}/" + (f"{att}/" if att and att != "0" else "") if doc else ""
    return f"{CL_SITE}/docket/{int(docket_id)}/{mid}{slug or 'docket'}/"


def case_search_url(case: str) -> str:
    """CourtListener's public search page for the docket, for evidence that has no entry address."""
    return f"{CL_SITE}/?type=r&court={COURT}&docket_number={case}"


def json_line(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text() == text:
            return False
    except (FileNotFoundError, OSError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)
    return True


def _load_json(path: Path, empty):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError, OSError):
        return empty


@functools.lru_cache(maxsize=200000)
def _pkey(name: str) -> tuple:
    return cp.person_key(name)


@functools.lru_cache(maxsize=200000)
def _same_name(a: str, b: str) -> bool:
    return cp.same_person(a, b)


@functools.lru_cache(maxsize=200000)
def _npart(name: str) -> str:
    return cp.norm_party(name)


@functools.lru_cache(maxsize=100000)
def _same_party(a: str, b: str) -> bool:
    return cp.same_party(a, b)


def _desc(d: str) -> str:
    """A sort key that puts later dates first and missing dates last."""
    return "".join(chr(0x10FFFF - ord(ch)) for ch in d) if d else "\U0010FFFF"


def _tokens(name: str) -> int:
    return len(cp.norm_person(name).split())


def _initials(name: str) -> int:
    return sum(1 for t in cp.norm_person(name).split() if len(t) == 1)


# ---------------------------------------------------------------- the canonical records
def new_record(case: str) -> dict:
    return {"case_number": case, "court": COURT, "courtlistener_docket_id": None, "attorney_name": "",
            "attorney_normalized": "", "person_key": "", "courtlistener_attorney_id": None, "bar_number": None, "firm_name": None,
            "firms": [], "represented_party": "", "party_normalized": "", "party_type": "", "side": "",
            "representation_level": "district", "status": "unknown_current_status", "status_date": None,
            "first_observed_date": None, "last_observed_date": None, "last_checked_date": None, "confidence": "low",
            "published": False, "roles": [], "sources": []}


def _iso(d) -> str:
    d = str(d or "")[:10]
    return d if re.match(r"^\d{4}-\d{2}-\d{2}$", d) else ""


def source_of(ev: dict) -> dict:
    """The source a piece of evidence becomes. A structured listing for a party whose role on the docket has ended
    (`party_terminated`) is dated no later than that day and carries it as `ended`: the listing supports the
    relationship only while the party was in the case."""
    date = _iso(ev.get("date"))
    ended = _iso(ev.get("party_terminated")) if ev.get("event") in ("listed", "pro_se") else ""
    if ended and (not date or ended < date):
        date = ended
    s = {"source_type": ev.get("source_type") or "", "url": ev.get("url") or "", "document_number": str(ev.get("doc") or ""),
         "date": date, "event": ev.get("event") or "", "confidence": ev.get("confidence") or "low",
         "quote": cp.clip(cp.scrub(ev.get("quote") or ""))}
    if ev.get("archive_url"):
        s["archive_url"] = ev["archive_url"]
    if ev.get("ref"):
        s["ref"] = str(ev["ref"])
    if ended:
        s["ended"] = ended
    if ev.get("cid"):
        s["cid"] = str(ev["cid"])
    return s


PRO_SE_EVENTS = {"appearance", "filed", "signed", "listed", "pro_se"}


def _self_represented(attorney: str, party: str, side: str, known: list[dict]) -> str:
    """The party an 'attorney' is, when the attorney is the same person as the party the evidence names, or (for
    evidence naming no party) as one of the case's parties on a side the evidence does not contradict; else ''."""
    if not attorney:
        return ""
    if party:
        return party if _same_name(attorney, party) else ""
    hits = [k for k in known if (not side or not k.get("side") or k["side"] == side) and _same_name(attorney, k["name"])]
    return hits[0]["name"] if len(hits) == 1 else ""


def record_from_evidence(ev: dict, known: list[dict]) -> dict | None:
    """A one-source record for a piece of evidence; the party name is the case's known spelling when one matches. An
    attorney who is the same person as the party represented is that party representing itself (a pro se record,
    attorney ''), whatever the source: a filer tag, a signature block, a cover sheet, or a party list."""
    case = norm_cv(ev.get("case"))
    if not case:
        return None
    pro_se = bool(ev.get("pro_se"))
    attorney = "" if pro_se else cp.attorney_name(_private(ev.get("attorney")))     # '' for text that is no person's name
    if not attorney and not pro_se:
        return None
    party = _private(ev.get("party"))
    side = ev.get("side") or ""
    event = ev.get("event") or ""
    self_party = _self_represented(attorney, party, side, known) if not pro_se else ""
    if self_party:
        pro_se, attorney, party = True, "", self_party
        if event in PRO_SE_EVENTS:
            event = "pro_se"
    if pro_se and not party:
        return None
    ptype = ev.get("party_type") or ""
    if party:
        k = canon_party(party, known)
        if k:
            party = k["name"]
            side = side or k.get("side") or ""
        party = cp.party_case(cp.cut_address(party))
    r = new_record(case)
    r.update({"attorney_name": attorney, "attorney_normalized": cp.norm_person(attorney) if attorney else "",
              "represented_party": party, "party_normalized": _npart(party) if party else "", "party_type": ptype,
              "side": side if side in ("plaintiff", "defendant", "other") else "",
              "courtlistener_docket_id": ev.get("docket_id") or None,
              "courtlistener_attorney_id": None if pro_se else ev.get("cl_attorney_id") or None,
              "bar_number": str(ev["bar"]) if ev.get("bar") and not pro_se else None,
              "roles": ["pro se"] if pro_se else [x for x in ev.get("roles") or [] if x][:MAX_ROLES]})
    firm = cp.display_firm(cp.firm_for(_private(ev.get("firm")), attorney)) if ev.get("firm") and not pro_se else ""
    src = source_of(dict(ev, event=event))
    if firm and cp.norm_firm(firm):
        r["firms"] = [{"name": firm, "date": src["date"], "source_type": ev.get("source_type") or "",
                       "support": {_firm_key(ev.get("source_type") or "", ev.get("cid")): src["date"]}}]
    r["sources"] = [src]
    if src["source_type"] == "contribution" and src.get("cid"):
        given = {k: [str(src["cid"])] for k in ("side", "party_type") if r.get(k)}
        if given:
            r["given_by"] = given           # taken back if the contribution is withdrawn (prune_contributions)
    return r


def canon_party(party: str, known: list[dict]) -> dict | None:
    if not party:
        return None
    n = _npart(party)
    for k in known:
        if k["norm"] == n:
            return k
    for k in known:
        if _same_party(party, k["name"]):
            return k
    return None


def known_parties(recs: list[dict], docket: dict | None) -> list[dict]:
    """The case's party names: CourtListener's list first, then names from structured sources, then the rest."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(name, side=""):
        name = _private(name)
        n = _npart(name)
        if not n or n in seen:
            return
        seen.add(n)
        out.append({"name": name, "norm": n, "side": side})
    for name in (docket or {}).get("parties") or []:
        add(name)
    ordered = sorted((r for r in recs if r["represented_party"]),
                     key=lambda r: (0 if any(s["source_type"] in STRUCTURED for s in r["sources"]) else 1,
                                    r["represented_party"]))
    for r in ordered:
        add(r["represented_party"], r["side"])
    for k in out:
        if not k["side"]:
            k["side"] = next((r["side"] for r in recs if r["side"] and r["represented_party"]
                              and (r["party_normalized"] == k["norm"] or _same_party(r["represented_party"], k["name"]))), "")
    return out


def _skey(s: dict) -> tuple:
    """What makes two sources the same source. A party list's entry is the same source when read again with the same
    supported date; a new date (the docket has newer entries) is a new observation."""
    if s["source_type"] in STRUCTURED and s["event"] in ("listed", "pro_se"):
        return (s["source_type"], s["event"], _url_key(s["url"]), s["date"])
    return (s["source_type"], s["document_number"], s["event"], s["date"], _url_key(s.get("archive_url") or s["url"]))


def _url_key(url: str) -> str:
    """A CourtListener entry's address without the case's slug: '/docket/70000001/5/docket/' (read before the slug was
    known) and '/docket/70000001/5/acme-v-roe/' are one entry."""
    m = CL_ENTRY_RE.match(str(url or ""))
    return f"{m.group(1)}/" if m else str(url or "")


CL_ENTRY_RE = re.compile(r"(https://www\.courtlistener\.com/docket/\d+/(?:\d+/(?:\d+/)?)?)[a-z0-9-]{1,200}/?$")


def own(s: dict) -> bool:
    """A source that itself ties the attorney to the record's party (or side): not one folded in from a side-only or a
    party-less record."""
    return not s.get("fold")


def add_source(rec: dict, s: dict) -> None:
    """Add a source, or fold it into the same source already on the record. A folded copy never raises the confidence
    of a source the record holds on its own; an own copy replaces a folded one."""
    k = _skey(s)
    for i, x in enumerate(rec["sources"]):
        if _skey(x) == k:
            if own(s) and not own(x):
                y = dict(s)
                for opt in ("archive_url", "ref", "ended", "cid"):
                    if x.get(opt) and not y.get(opt):
                        y[opt] = x[opt]
                y["url"] = y["url"] or x["url"]
            else:
                y = dict(x)
                if own(s) == own(x) and CONF_RANK.get(s["confidence"], 0) > CONF_RANK.get(y["confidence"], 0):
                    y["confidence"] = s["confidence"]
                for opt in ("archive_url", "ref", "ended", "cid"):
                    if s.get(opt) and not y.get(opt):
                        y[opt] = s[opt]
                if not y["url"] and s["url"]:
                    y["url"] = s["url"]
            rec["sources"][i] = y
            return
    rec["sources"].append(dict(s))


def _src_order(s: dict) -> tuple:
    return (s["date"] or "", s["source_type"], s["document_number"], s["event"], s["url"], s.get("fold") or "")


def cap_sources(srcs: list[dict]) -> list[dict]:
    """At most MAX_SOURCES sources. The sources the record's fields rest on stay first: the earliest dated (first
    observed), the newest of the attorney's own appearances (status and its date), the newest withdrawal, substitution,
    or termination, the newest pending motion, the newest motion an order refers to, and the most confident of the
    record's own (its confidence). Then the newest of each kind of source, then the rest, newest first."""
    srcs = sorted(srcs, key=_src_order)
    if len(srcs) <= MAX_SOURCES:
        return srcs
    keep: list[dict] = []

    def add(s):
        if s is not None and len(keep) < MAX_SOURCES and all(s is not k for k in keep):
            keep.append(s)

    def newest(pred):
        return max((s for s in srcs if pred(s)), key=lambda s: (s["date"] or "", CONF_RANK.get(s["confidence"], 0)), default=None)
    dated = [s for s in srcs if s["date"]]
    add(min(dated, key=lambda s: s["date"]) if dated else None)
    add(newest(lambda s: own(s) and not _weak(s) and s["event"] not in NEGATIVE and s["event"] not in PENDING))
    add(newest(lambda s: s["event"] in NEGATIVE))
    add(newest(lambda s: s["event"] in PENDING))
    add(newest(lambda s: bool(s.get("ref")) or s["event"] == "withdraw_motion"))
    add(max((s for s in srcs if own(s)), key=lambda s: (CONF_RANK.get(s["confidence"], 0), s["date"] or ""), default=None))
    by_date = sorted(srcs, key=lambda s: (0 if own(s) else 1, _desc(s["date"]), -CONF_RANK.get(s["confidence"], 0)))
    kinds = set()
    for s in by_date:                       # the newest of each kind of source
        k = (s["source_type"], s["event"], own(s))
        if k not in kinds:
            kinds.add(k)
            add(s)
    for s in by_date:
        add(s)
    return sorted(keep, key=_src_order)


def _firm_rank(f: dict) -> tuple:
    """Firms from the case's own dated papers first (newest first), then the attorney's current contact."""
    return (0 if f.get("source_type") in CURRENT_CONTACT else 1, f.get("date") or "", FIRM_PRI.get(f.get("source_type"), 0))


def _firm_key(source_type: str, cid=None) -> str:
    """A firm entry's provenance key: the source type, and for a contribution the item it came from."""
    return f"contribution|{cid}" if source_type == "contribution" and cid else source_type or ""


def _firm_support(f: dict) -> dict:
    """The sources behind a firm entry (`support`: provenance key to the latest date). An entry written before
    provenance was kept stands on its own label."""
    sup = f.get("support")
    if isinstance(sup, dict) and sup:
        return {str(k): str(v or "") for k, v in sorted(sup.items())}
    return {_firm_key(f.get("source_type") or ""): f.get("date") or ""}


def _firm_best(f: dict) -> None:
    """The entry's date and label from the best source behind it (as `_firm_rank` orders them)."""
    sup = f["support"]
    k = max(sorted(sup), key=lambda k: (_firm_rank({"source_type": k.split("|")[0], "date": sup[k]}), k))
    f["date"], f["source_type"] = sup[k], k.split("|")[0]


def merge_firms(rec: dict, firms: list[dict]) -> None:
    """Add `firms` to the record's. The same firm named by several sources is one entry, labeled and dated by its best
    source, that keeps every source behind it (`support`), so taking one source away (a withdrawn contribution) leaves
    the firm while another source still names it."""
    for f in firms or []:
        n = cp.norm_firm(f.get("name"))
        if not n:
            continue
        hit = next((x for x in rec["firms"] if cp.norm_firm(x["name"]) == n), None)
        if hit is None:
            g = dict(f)
            g["support"] = _firm_support(f)
            _firm_best(g)
            rec["firms"].append(g)
            continue
        sup = _firm_support(hit)
        for k, d in _firm_support(f).items():
            sup[k] = max(sup.get(k, d), d)
        hit["support"] = dict(sorted(sup.items()))
        _firm_best(hit)
    rec["firms"] = sorted(rec["firms"], key=_firm_rank, reverse=True)[:MAX_FIRMS]


def _structured_party(rec: dict) -> bool:
    return bool(rec["represented_party"]) and any(s["source_type"] in STRUCTURED for s in rec["sources"])


def absorb(base: dict, other: dict, folded: bool = False) -> None:
    """Fold `other` (the same person and the same party or side) into `base`. A record folded in from a side-only or a
    party-less record (`folded`) does not change the name the base record gives the attorney, so a later normalize,
    which unfolds it under the base record's name, gives the same name again."""
    for s in other["sources"]:
        add_source(base, s)
    merge_firms(base, other["firms"])
    base["roles"] = list(dict.fromkeys(base["roles"] + other["roles"]))[:MAX_ROLES]
    for k in ("courtlistener_docket_id", "courtlistener_attorney_id", "bar_number"):
        if not base.get(k) and other.get(k):
            base[k] = other[k]
    if not folded and other["attorney_name"] and _tokens(other["attorney_name"]) > _tokens(base["attorney_name"]):
        base["attorney_name"] = other["attorney_name"]
        base["attorney_normalized"] = cp.norm_person(other["attorney_name"])
    if other["represented_party"] and _structured_party(other) and not _structured_party(base):
        base["represented_party"] = other["represented_party"]
        base["party_normalized"] = other["party_normalized"]
        if other["party_type"]:
            base["party_type"] = other["party_type"]
    took = []
    if not base["party_type"] and other["party_type"]:
        base["party_type"] = other["party_type"]
        took.append("party_type")
    if not base["side"] and other["side"]:
        base["side"] = other["side"]
        took.append("side")
    # A side or party type that only a contribution gave is remembered (`given_by`), so withdrawing the contribution
    # takes it back (prune_contributions).
    for k in ("side", "party_type"):        # another source states the same: the field no longer rests on a contribution
        if (base.get("given_by") or {}).get(k) and other.get(k) == base[k] and not other.get("given_by", {}).get(k) \
                and any(x["source_type"] != "contribution" for x in other["sources"]):
            base["given_by"].pop(k)
    if "given_by" in base and not base["given_by"]:
        base.pop("given_by")
    cids = sorted({str(x.get("cid")) for x in other["sources"] if x["source_type"] == "contribution" and x.get("cid")})
    if took and cids and all(x["source_type"] == "contribution" for x in other["sources"]):
        base["given_by"] = {**(base.get("given_by") or {}), **{k: cids for k in took}}
    for k, pick in (("first_observed_date", min), ("last_checked_date", max)):
        vals = [v for v in (base.get(k), other.get(k)) if v]
        base[k] = pick(vals) if vals else None


def same_person_rec(a: dict, b: dict) -> bool:
    na, nb = a["attorney_name"], b["attorney_name"]
    if not na or not nb:
        return not na and not nb
    ia, ib = a.get("courtlistener_attorney_id"), b.get("courtlistener_attorney_id")
    if (ia and ib and ia == ib) or na == nb:
        return True                         # the same name is the same person, read as a name or not (no copy per pass)
    if _pkey(na) != _pkey(nb):
        return False
    return _same_name(na, nb)


def _contra(r: dict) -> bool:
    """Evidence whose side another source contradicts (`contra`, set by _resolve_sides): kept, never folded or shown."""
    return bool(r["sources"]) and all(s.get("contra") for s in r["sources"])


def party_match(a: dict, b: dict) -> bool:
    pa, pb = a["represented_party"], b["represented_party"]
    if _contra(a) != _contra(b):
        return False
    if not pa and not pb:
        return a["side"] == b["side"]
    if not pa or not pb:
        return False
    if a["side"] and b["side"] and a["side"] != b["side"] and a["party_normalized"] != b["party_normalized"]:
        return False
    return a["party_normalized"] == b["party_normalized"] or _same_party(pa, pb)


def _rec_rank(r: dict) -> tuple:
    return (1 if r.get("_unfolded") else 0, 0 if _structured_party(r) else 1,
            -_tokens(r["attorney_name"]) if r["attorney_name"] else 0,
            r["attorney_name"], r["represented_party"], r["side"],
            min((s["date"] for s in r["sources"] if s["date"]), default="9999"))


def own_conf(rec: dict) -> str:
    """A record's confidence from the sources that themselves tie the attorney to its party (or side)."""
    return max((s["confidence"] for s in rec["sources"] if own(s)), key=lambda c: CONF_RANK.get(c, 0), default="low")


def _unfold(recs: list[dict]) -> list[dict]:
    """Each folded source back on a record of its own: party-less, or side-only on the record's side. normalize_case then
    works out every fold afresh from the evidence, so it gives the same records however often it runs, and an order
    folded in before the motion it grants was read moves to the motion's party once the motion is on file. The firm
    that came with a folded source stays where it was."""
    out = []
    for r in recs:
        folded = [s for s in r["sources"] if not own(s)]
        if not folded:
            out.append(r)
            continue
        r["sources"] = [s for s in r["sources"] if own(s)]
        if r["sources"]:
            out.append(r)
        for s in folded:
            u = new_record(r["case_number"])
            for k in ("attorney_name", "attorney_normalized", "courtlistener_attorney_id", "bar_number",
                      "courtlistener_docket_id"):
                u[k] = r[k]
            u["side"] = r["side"] if s.get("fold") == FOLD_SIDE else ""
            u["sources"] = [{k: v for k, v in s.items() if k != "fold"}]
            u["_unfolded"] = True            # merged without renaming the record it joins; dropped by normalize_case
            out.append(u)
    return out


def _fill_party_sides(recs: list[dict], title: str) -> None:
    """A party record without a side takes it from another record of the same party, then from its party type, then
    from the caption (fill_sides)."""
    for r in recs:
        if r["represented_party"] and not r["side"]:
            r["side"] = next((m["side"] for m in recs if m["side"] and m["represented_party"]
                              and (m["party_normalized"] == r["party_normalized"]
                                   or _same_party(m["represented_party"], r["represented_party"]))), "")
            if not r["side"] and r["party_type"]:
                r["side"] = cp.side_of(r["party_type"])
    fill_sides(recs, title)


def _folded(r: dict, target: dict, how: str) -> dict:
    """A side-only or party-less record as it is folded into `target`: its sources marked as folded."""
    return {**r, "represented_party": target["represented_party"], "party_normalized": target["party_normalized"],
            "party_type": target["party_type"], "side": target["side"],
            "sources": [dict(s, fold=how) for s in r["sources"]]}


# A represented party that is no party: the clause after the party list ('Lanya S. Rush of the law firm of Baker
# Donelson ...', 'Plaintiffs and removed from the service list in this matter', '... before Clerk of Court. Any
# opposition should be filed within 14 days'), or the second line of a name set on two lines ('- Gulf Coast').
JUNK_PARTY_RE = re.compile(r"(?i)\bof\s+the\s+(?:law\s+)?firm\s+of\b|\bservice\s+list\b|\bbefore\s+(?:the\s+)?clerk\b|"
                           r"\bany\s+opposition\b|\bshould\s+be\s+filed\b|\b(?:granted|given)\s+leave\b|\bleave\s+to\s+"
                           r"withdraw\b|^\s*[-–,;]")


def _clean_firms(rec: dict) -> None:
    """The record's firms as firm_for reads them today, so a stored firm line that names several firms, the attorney's
    own name, or no firm at all is repaired on the next rebuild."""
    if not rec["firms"]:
        return
    old = rec["firms"]
    rec["firms"] = []
    merge_firms(rec, [dict(f, name=n) for f in old for n in [cp.display_firm(cp.firm_for(f["name"], rec["attorney_name"]))] if n])


def _own_structured(r: dict) -> bool:
    """The record rests on the docket's own party list or CM/ECF's 'added to party' entry."""
    return any(own(s) and ((s["source_type"] in STRUCTURED and s["event"] in ("listed", "terminated", "pro_se"))
                           or (s["source_type"] == "docket_text" and s["event"] == "appearance")) for s in r["sources"])


def _docket_pro_se(r: dict) -> bool:
    """A pro se record a docket's party list states (not one the merger inferred from a name)."""
    return any(own(s) and s["event"] == "pro_se" and (s["source_type"] in ("courtlistener_parties", "ia_docket_json")
                                                      or (s["source_type"] == "westlaw_docket" and "case list" not in s["quote"]))
               for s in r["sources"])


def _repair_parties(recs: list[dict]) -> None:
    """Parties that are no parties, and pro se records that are counsel, set right in the stored records:
    1. a party that reads as a clause (JUNK_PARTY_RE), or that is one of the case's attorneys ('Errol J. King, Jr', named
       in an order's next sentence) when no party list names that person and no record has that person pro se: the
       record keeps its evidence and loses the party;
    2. a pro se record for a 'party' who is an attorney in the case and whom no attorney represents ('s/ Hope Phelps' on
       a complaint she signed as counsel for Judith Santano): the evidence is the attorney's, with no party;
    3. an attorney record with no party for a person who is a party that counsel represents ('Kay Casanova' named as
       counsel in a news report of the complaint she filed with Paulo Casanova): that party appearing pro se."""
    akeys = {_pkey(r["attorney_name"]) for r in recs if r["attorney_name"]}
    atts = [r["attorney_name"] for r in recs if r["attorney_name"]]
    pro_se = [r["represented_party"] for r in recs if not r["attorney_name"] and r["represented_party"]]
    listed = [r["represented_party"] for r in recs if r["represented_party"] and _own_structured(r)]

    def is_attorney(p: str, other_than: str = "") -> str:
        if _pkey(p) not in akeys:
            return ""
        return next((a for a in atts if _same_name(a, p) and not (other_than and _same_name(a, other_than))), "")
    for r in recs:
        p = r["represented_party"]
        if not p or not r["attorney_name"]:
            continue
        if JUNK_PARTY_RE.search(p) or (not _own_structured(r) and is_attorney(p, r["attorney_name"])
                                        and not any(_same_name(x, p) for x in pro_se + listed)):
            r["represented_party"] = r["party_normalized"] = r["party_type"] = ""
    represented = [r["represented_party"] for r in recs if r["attorney_name"] and r["represented_party"]]
    for r in recs:
        p = r["represented_party"]
        if r["attorney_name"] or not p or _docket_pro_se(r):
            continue
        a = is_attorney(p)
        if a and not any(_same_name(x, p) or _same_party(x, p) for x in represented):
            ev = {"case_report": "filed", "westlaw_docket": "listed"}
            r.update(attorney_name=a, attorney_normalized=cp.norm_person(a), represented_party="", party_normalized="",
                     party_type="", roles=[x for x in r["roles"] if x != "pro se"])
            r["sources"] = [dict(s, event=ev.get(s["source_type"], "signed")) if s["event"] == "pro_se" else s
                            for s in r["sources"]]
    parties = [r for r in recs if r["attorney_name"] and r["represented_party"]]
    for r in recs:
        a = r["attorney_name"]
        if not a or r["represented_party"] or any(same_person_rec(r, m) for m in parties):
            continue
        hits = {m["represented_party"] for m in parties if (not r["side"] or not m["side"] or m["side"] == r["side"])
                and _same_name(a, m["represented_party"])}
        if len(hits) == 1:
            party = hits.pop()
            r.update(attorney_name="", attorney_normalized="", represented_party=party, party_normalized=_npart(party),
                     courtlistener_attorney_id=None, bar_number=None, firms=[], roles=["pro se"])
            r["sources"] = [dict(s, event="pro_se") if s["event"] in PRO_SE_EVENTS else s for s in r["sources"]]


def _filings(r: dict, kinds=None) -> set:
    return {(s["source_type"], s["document_number"], _url_key(s.get("archive_url") or s["url"]) if s["source_type"] != "case_report" else "")
            for s in r["sources"] if own(s) and (kinds is None or s["source_type"] in kinds)}


def _doc_no(r: dict) -> int:
    return min((int(s["document_number"]) for s in r["sources"] if own(s) and s["document_number"].isdigit()), default=10 ** 6)


def _caption_side(r: dict, left: str, right: str) -> str:
    n = r["party_normalized"] or _npart(r["represented_party"])
    if not n:
        return ""
    hit_l = bool(left) and (n == left or n.startswith(left + " ") or left.startswith(n + " "))
    hit_r = bool(right) and (n == right or n.startswith(right + " ") or right.startswith(n + " "))
    return "plaintiff" if hit_l and not hit_r else "defendant" if hit_r and not hit_l else ""


def _resolve_sides(recs: list[dict], title: str) -> None:
    """One attorney on both the plaintiff and the defendant side of a case, from sources that misread a side, set right
    before the records merge:
    1. within one filing, the parties an attorney signs for are on one side ('Attorneys for all Insurers ...' on a
       complaint, where the caption reader gave some insurers the defendant side): the side of a party the case's caption
       names first, else the side most of those parties have; with neither, the side is left unstated;
    2. across the case, when a party list or an 'added to party' entry puts the attorney on one side only, records on the
       other side that rest on weaker sources (a filer's 'by' clause, a signature block in a joint filing, a news report)
       lose their party and side; when neither side has such a source, the side more filings show wins, then the side of
       the earliest filing (the complaint or the notice of removal), and the records on the other side lose party and
       side. Those records keep their evidence as the attorney's appearances."""
    left, right = caption_parties(title or "")
    people: dict[tuple, list[dict]] = {}
    for r in recs:
        if r["attorney_name"] and r["side"] in ("plaintiff", "defendant"):
            people.setdefault(_pkey(r["attorney_name"]), []).append(r)
    for group in people.values():
        if len({r["side"] for r in group}) < 2:
            continue
        files: dict[tuple, list[dict]] = {}
        for r in group:
            for f in _filings(r, SIGNATURE):
                files.setdefault(f, []).append(r)
        for f, rs in sorted(files.items()):
            if len({r["side"] for r in rs if r["side"] in ("plaintiff", "defendant")}) < 2:
                continue
            caps = {c for c in (_caption_side(r, left, right) for r in rs) if c}
            count = {sd: sum(1 for r in rs if r["side"] == sd) for sd in ("plaintiff", "defendant")}
            win = caps.pop() if len(caps) == 1 else ("plaintiff" if count["plaintiff"] > count["defendant"] else
                                                      "defendant" if count["defendant"] > count["plaintiff"] else "")
            for r in rs:
                if r["side"] in ("plaintiff", "defendant") and r["side"] != win:
                    r["side"] = win
                    r["party_type"] = win if r["party_type"] and cp.side_of(r["party_type"]) != win else r["party_type"]
        sides = {sd: [r for r in group if r["side"] == sd] for sd in ("plaintiff", "defendant")}
        if not sides["plaintiff"] or not sides["defendant"]:
            continue
        strong = {sd: any(_own_structured(r) for r in rs) for sd, rs in sides.items()}
        if strong["plaintiff"] and strong["defendant"]:
            continue
        if strong["plaintiff"] or strong["defendant"]:
            win = "plaintiff" if strong["plaintiff"] else "defendant"
        else:
            n = {sd: len(set().union(*(_filings(r) for r in rs))) for sd, rs in sides.items()}
            first = {sd: min(_doc_no(r) for r in rs) for sd, rs in sides.items()}
            win = ("plaintiff" if n["plaintiff"] > n["defendant"] else "defendant" if n["defendant"] > n["plaintiff"] else
                   "plaintiff" if first["plaintiff"] < first["defendant"] else
                   "defendant" if first["defendant"] < first["plaintiff"] else "")
            if not win:
                continue
        for r in sides["defendant" if win == "plaintiff" else "plaintiff"]:
            r["represented_party"] = r["party_normalized"] = r["party_type"] = r["side"] = ""
            r.pop("given_by", None)
            r["sources"] = [dict(s, contra=1) for s in r["sources"]]


def normalize_case(recs: list[dict], title: str = "") -> list[dict]:
    """One record per person and party (or side), from the case's records (whatever was folded earlier is unfolded first,
    so the result depends only on the evidence). Then: party records missing a side take it from another record of the
    same party or the caption; an order that grants a motion named by number (`ref`) moves to the records of the motion's
    party; side-only evidence becomes a source on the person's party records on that side; evidence with neither party
    nor side goes to the person's only other record, and a withdrawal or termination without a party to every record of
    the person in the case. Side-only and party-less evidence is folded only into records that are high or medium on
    their own, and is marked as folded (`fold`): it can change a record's status, never its confidence (recompute)."""
    out: list[dict] = []
    work = _unfold(copy.deepcopy(recs))
    for r in work:
        _clean_firms(r)
    _repair_parties(work)
    _resolve_sides(work, title)
    for r in sorted(work, key=_rec_rank):
        hit = next((m for m in out if same_person_rec(m, r) and party_match(m, r)), None)
        if hit is None:
            out.append(r)
        else:
            absorb(hit, r, folded=bool(r.get("_unfolded")))
    for r in out:
        r.pop("_unfolded", None)
    _fill_party_sides(out, title)
    for r in out:
        if r["represented_party"] or _contra(r):
            continue
        keep = []
        for s in r["sources"]:
            if s.get("ref") and s["event"] in GRANTS:
                targets = [m for m in out if m is not r and m["represented_party"] and same_person_rec(m, r)
                           and any(own(x) and x["document_number"] == s["ref"] and x["event"] in GRANTS[s["event"]]
                                   for x in m["sources"])]
                if targets:
                    for m in targets:
                        add_source(m, s)
                        merge_firms(m, r["firms"])
                    continue
            keep.append(s)
        r["sources"] = keep
    for r in out:
        if r["represented_party"] or not r["side"] or not r["sources"]:
            continue
        targets = [m for m in out if m is not r and m["represented_party"] and m["side"] == r["side"] and m["sources"]
                   and same_person_rec(m, r) and own_conf(m) in ("high", "medium")]
        if targets:
            for m in targets:
                absorb(m, _folded(r, m, FOLD_SIDE), folded=True)
            r["sources"] = []
    for r in out:
        if r["represented_party"] or r["side"] or not r["sources"] or _contra(r):
            continue
        others = [m for m in out if m is not r and m["sources"] and same_person_rec(m, r) and not _contra(m)]
        qualified = [m for m in others if own_conf(m) in ("high", "medium")]
        if not qualified:
            continue                         # kept on the party-less record: low, never published
        if len(others) == 1:
            absorb(others[0], _folded(r, others[0], FOLD_ANY), folded=True)
            r["sources"] = []
        else:
            negs = [s for s in r["sources"] if s["event"] in NEGATIVE]
            if negs:
                for m in qualified:
                    for s in negs:
                        add_source(m, dict(s, fold=FOLD_ANY))
                r["sources"] = [s for s in r["sources"] if s["event"] not in NEGATIVE]
    return [r for r in out if r["sources"]]


def caption_parties(title: str) -> tuple[str, str]:
    """The first party named on each side of a caption, normalized: 'Jefferson Parish v. Anadarko E&P Onshore, LLC et al'
    -> ('jefferson parish', 'anadarko e and p onshore'). ('', '') for 'In re' captions and titles without 'v.'."""
    t = re.sub(r"(?i)\bet\s+al\b\.?", " ", cp.clean(title))
    parts = re.split(r"\s+(?:v|vs|versus)\.?\s+", t, maxsplit=1, flags=re.I)
    if len(parts) != 2:
        return "", ""
    return _npart(parts[0].strip(" ,;")), _npart(parts[1].strip(" ,;"))


def fill_sides(recs: list[dict], title: str) -> None:
    """A party record without a side takes it from the caption when the party is the first named on one side."""
    left, right = caption_parties(title or "")
    if not left and not right:
        return
    for r in recs:
        if r["side"] or not r["represented_party"]:
            continue
        n = r["party_normalized"] or _npart(r["represented_party"])
        if left and n == left and n != right:
            r["side"] = "plaintiff"
        elif right and n == right and n != left:
            r["side"] = "defendant"


def status_of(srcs: list[dict], today: str, closed: bool) -> tuple[str, str | None]:
    """The latest dated event decides: a withdrawal, substitution, or termination, unless a later positive event (not
    a structured listing, which can be stale) re-activates; positive evidence within ACTIVE_DAYS in an open case is
    counsel of record as of that date; older evidence, a closed case, or a party whose role on the docket ended
    (`ended`, from a party list) after the newest evidence, is historical; undated evidence is unknown; only motions or
    deficient filings are pending."""
    neg = [s for s in srcs if s["event"] in NEGATIVE]
    pos = [s for s in srcs if s["event"] in POSITIVE]
    pend = [s for s in srcs if s["event"] in PENDING]
    if neg:
        latest = max(neg, key=lambda s: (s["date"] or "", NEG_ORDER.get(s["event"], 0)))
        strong = [s for s in pos if s["date"] and latest["date"] and s["date"] > latest["date"]
                  and not _weak(s)]
        if not strong:
            return NEGATIVE[latest["event"]], latest["date"] or None
        pos = [s for s in pos if s["date"] and s["date"] > latest["date"]]
    if pos:
        newest = max((s["date"] for s in pos if s["date"]), default="")
        if not newest:
            return "unknown_current_status", None
        ended = max((s.get("ended") or "" for s in srcs), default="")
        if closed or (ended and newest <= ended):
            return "historically_observed", newest
        if newest >= _shift(today, -ACTIVE_DAYS):
            return "active_as_of_source_date", newest
        return "historically_observed", newest
    if pend:
        return "appearance_pending", max((s["date"] for s in pend if s["date"]), default="") or None
    return "unknown_current_status", None


def _weak(s: dict) -> bool:
    return s["event"] == "withdraw_motion" or (s["source_type"] in STRUCTURED and s["event"] == "listed")


def recompute(rec: dict, today: str, closed: bool, checked: str | None = None) -> None:
    rec["sources"] = cap_sources(rec["sources"])
    dates = sorted(s["date"] for s in rec["sources"] if s["date"])
    rec["first_observed_date"] = dates[0] if dates else None   # from the sources on file (cap_sources keeps the earliest)
    rec["last_observed_date"] = dates[-1] if dates else None
    if checked and (not rec.get("last_checked_date") or checked > rec["last_checked_date"]):
        rec["last_checked_date"] = checked
    conf = own_conf(rec)            # folded side-only or party-less sources never raise it
    if not rec["represented_party"] and not rec["side"]:
        conf = "low"
    if not rec["attorney_name"] and not rec["represented_party"]:
        conf = "low"
    rec["confidence"] = conf if conf in ("high", "medium", "low") else "low"
    # Published only with a source a reader can open and the words it rests on.
    rec["published"] = rec["confidence"] in ("high", "medium") and any(
        (s.get("url") or s.get("archive_url")) and s.get("quote") for s in rec["sources"])
    rec["status"], rec["status_date"] = status_of(rec["sources"], today, closed)
    rec["firm_name"] = rec["firms"][0]["name"] if rec["firms"] else None
    rec["attorney_normalized"] = cp.norm_person(rec["attorney_name"]) if rec["attorney_name"] else ""
    rec["party_normalized"] = _npart(rec["represented_party"]) if rec["represented_party"] else ""
    if not rec["side"] and rec["party_type"]:
        rec["side"] = cp.side_of(rec["party_type"])


def rec_sort_key(r: dict) -> tuple:
    return (r["case_number"], r["side"], r["represented_party"], r["attorney_name"], r["party_normalized"],
            r["attorney_normalized"], json_line(r["sources"][:1]))


# ---------------------------------------------------------------- the store
class Store:
    """data/counsel/<YY>-<N>.json, loaded whole: records by case, and the text each shard had when read."""

    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir) / "counsel"
        self.records: dict[str, list[dict]] = {}
        self.texts: dict[str, str] = {}
        self.broken: set[str] = set()
        if self.dir.exists():
            for p in sorted(self.dir.glob("*.json")):
                name = p.stem
                try:
                    text = p.read_text()
                    rows = json.loads(text)
                    if not isinstance(rows, list):
                        raise ValueError("not a list")
                except (OSError, ValueError) as e:  # never overwrite a shard that could not be read
                    self.broken.add(name)
                    print(f"counsel: {p.name} not read ({type(e).__name__}); left as it is", file=sys.stderr)
                    continue
                self.texts[name] = text
                for r in rows:
                    if isinstance(r, dict) and norm_cv(r.get("case_number")):
                        base = new_record(r["case_number"])
                        base.update(r)
                        base["case_number"] = norm_cv(r["case_number"])   # '2:26-cv-2690' joins its case and its shard
                        base["sources"] = [dict({"source_type": "", "url": "", "document_number": "", "date": "",
                                                 "event": "", "confidence": "low", "quote": ""}, **s)
                                           for s in r.get("sources") or [] if isinstance(s, dict)]
                        base["firms"] = [f for f in r.get("firms") or [] if isinstance(f, dict) and f.get("name")]
                        base["roles"] = [x for x in r.get("roles") or [] if isinstance(x, str)]
                        self.records.setdefault(base["case_number"], []).append(base)

    def all(self):
        for case in sorted(self.records):
            yield from self.records[case]

    def write(self) -> int:
        """Write every shard whose text changed; never one that could not be read."""
        shards: dict[str, list[dict]] = {}
        for case, recs in self.records.items():
            name = shard_of(case)
            if name and recs:
                shards.setdefault(name, []).extend(recs)
        written = 0
        for name in sorted(set(shards) | set(self.texts)):
            if name in self.broken:
                continue
            rows = sorted(shards.get(name, []), key=rec_sort_key)
            text = "[\n" + ",\n".join(json_line(r) for r in rows) + "\n]\n" if rows else "[\n]\n"
            if self.texts.get(name) != text and write_if_changed(self.dir / f"{name}.json", text):
                self.texts[name] = text
                written += 1
        return written


def load_state(data_dir: Path) -> dict:
    st = _load_json(Path(data_dir) / "counsel_state.json", {})
    if not isinstance(st, dict):
        st = {}
    for k, empty in (("cases", {}), ("sweeps", {}), ("attorneys", {}), ("ia_refresh", {}), ("pilot", {}),
                     ("counters", {}), ("inv_max", {}), ("new", {})):
        if not isinstance(st.get(k), dict):
            st[k] = empty
    st.setdefault("v", 1)
    st["opinion_scan"] = _scan_in(st.get("opinion_scan"), st.pop("opinion_scan_keys", None))
    for c in st["cases"].values():
        if isinstance(c, dict):
            _case_in(c)
    return st


def _scan_in(scan, old_keys) -> dict:
    """The opinion-text cursor: `at`, the [read date, key] of the last text in (read, key) order up to which every text
    was read, and `recent`, the texts past it already read, each with its read date. A state written before the cursor
    (a read date and every key read on that date) becomes the cursor at the start of that date, with those keys recent."""
    if isinstance(scan, str):
        return {"at": [scan, ""], "recent": {str(k): scan for k in old_keys or []} if scan else {}}
    if not isinstance(scan, dict):
        return {"at": ["", ""], "recent": {}}
    at = scan.get("at")
    at = [str(at[0]), str(at[1])] if isinstance(at, list) and len(at) == 2 else ["", ""]
    recent = scan.get("recent") if isinstance(scan.get("recent"), dict) else {}
    return {"at": at, "recent": {str(k): str(v) for k, v in recent.items()}}


def _case_in(c: dict) -> None:
    """A case's state as the pass uses it, from the shorter form dump_state writes (see _case_out)."""
    ia = c.get("ia")
    if isinstance(ia, dict):
        if isinstance(ia.get("id"), int):
            ia["id"] = f"{cs.IA_PREFIX}{ia['id']}"
        if ia.get("id"):
            ia.setdefault("verified", None)
        if isinstance(ia.get("rejected"), list):
            ia["rejected"] = [f"{cs.IA_PREFIX}{x}" if isinstance(x, int) else x for x in ia["rejected"]]
    if str(c.get("slug") or "").isdigit():      # an entry number once read as the slug
        c.pop("slug", None)


def _case_out(c: dict) -> dict:
    """A case's state as stored: an archive item by its PACER id (the identifier's number), no `verified` while a match
    is pending, and no item docket id that repeats the case's."""
    ia = c.get("ia")
    if not isinstance(ia, dict):
        return c
    out = dict(ia)
    m = cs.IDENT_RE.match(str(out.get("id") or ""))
    if m:
        out["id"] = int(m.group(1))
    if isinstance(out.get("rejected"), list):
        out["rejected"] = [int(cs.IDENT_RE.match(str(x)).group(1)) if cs.IDENT_RE.match(str(x)) else x
                           for x in out["rejected"]]
    if out.get("verified") is None:
        out.pop("verified", None)
    if out.get("did") and out["did"] == c.get("docket_id"):
        del out["did"]
    return {**c, "ia": out}


def dump_state(st: dict) -> str:
    """One case and one cached attorney per line, so a pass shows as a short diff. Cases with nothing recorded are left
    out."""
    head = {k: v for k, v in st.items() if k not in ("cases", "attorneys")}
    parts = ["{"]
    for k in sorted(head):
        parts.append(json.dumps(k) + ":" + json.dumps(head[k], ensure_ascii=False, sort_keys=True, separators=(",", ":")) + ",")
    att = st.get("attorneys") or {}
    keys = sorted(att, key=lambda x: (len(str(x)), str(x)))
    parts.append('"attorneys":{' + ("\n" if keys else "") + ",\n".join(
        json.dumps(str(k)) + ":" + json_line(att[k]) for k in keys) + ("\n" if keys else "") + "},")
    cases = {c: v for c, v in (st.get("cases") or {}).items() if v}
    parts.append('"cases":{' + ("\n" if cases else "") + ",\n".join(
        json.dumps(c) + ":" + json.dumps(_case_out(cases[c]), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for c in sorted(cases)) + ("\n" if cases else "") + "}}")
    return "\n".join(parts) + "\n"


def case_state(st: dict, case: str) -> dict:
    return st["cases"].setdefault(case, {})


def load_ia_map(data_dir: Path) -> dict:
    obj = _load_json(Path(data_dir) / "counsel_ia.json", {})
    items = {}
    for it in (obj.get("items") if isinstance(obj, dict) else None) or []:
        if isinstance(it, list) and len(it) >= 4 and isinstance(it[0], int):
            items[it[0]] = [it[0], it[1] if isinstance(it[1], int) else None, _title_alias(str(it[2] or "")), str(it[3] or "")]
    return {"refreshed": obj.get("refreshed", "") if isinstance(obj, dict) else "",
            "floor": obj.get("floor", IA_FLOOR_START) if isinstance(obj, dict) else IA_FLOOR_START, "items": items}


def dump_ia_map(m: dict) -> str:
    rows = [m["items"][k] for k in sorted(m["items"])]
    return ('{"refreshed":' + json.dumps(m.get("refreshed") or "") + ',"floor":' + json.dumps(int(m.get("floor") or 0))
            + ',"items":[' + ("\n" if rows else "") + ",\n".join(json_line(r) for r in rows) + ("\n" if rows else "") + "]}\n")


# ---------------------------------------------------------------- the cases on file
def _rows_of(x):
    if isinstance(x, dict):
        return x.get("cases") or x.get("items") or []
    return x or []


def inventory(ctx: Context) -> dict[str, dict]:
    """Every civil case on file (orders, opinions, motions, feed, dockets, case activity): title, open or closed, the
    latest activity, and the latest docket event about counsel. Orders, opinions, and motions cut a title at TITLE_CAP
    characters: such a title is marked `cut`, and gives way to a longer one that starts with it (the feed's)."""
    inv: dict[str, dict] = {}

    def add(case, title="", date="", event=""):
        c = norm_cv(case)
        if not c:
            return None
        info = inv.get(c)
        if info is None:
            info = inv[c] = {"title": "", "last": "", "counsel_event": "", "closed": False, "filed": "", "terminated": ""}
        if title and (not info["title"] or info.get("cut")):
            t = _private(title)[:160]
            if not info["title"] or (len(t) > len(info["title"]) and t.startswith(info["title"])):
                info["title"] = t
                if len(str(title)) == TITLE_CAP:
                    info["cut"] = True
                else:
                    info.pop("cut", None)
        d = str(date or "")[:10]
        if d > info["last"]:
            info["last"] = d
        if event and d and COUNSEL_EVENT_RE.search(str(event)) and d > info["counsel_event"]:
            info["counsel_event"] = d
        return info
    for r in ctx.orders or []:
        if isinstance(r, dict):
            add(r.get("case"), r.get("title"), r.get("date"), r.get("event"))
    for r in ctx.opinions or []:
        if isinstance(r, dict):
            add(r.get("case"), r.get("title"), r.get("date"), r.get("event"))
    for r in ctx.motions or []:
        if isinstance(r, dict):
            add(r.get("case"), r.get("title"), r.get("date"), r.get("event"))
    for r in ctx.feed or []:
        if isinstance(r, dict):
            add(r.get("case"), r.get("title"), str(r.get("at") or "")[:10], r.get("event"))
    act = _load_json(ctx.data_dir / "case_activity.json", {})
    for r in _rows_of(act):
        if isinstance(r, list) and r:
            add(r[0], "", r[2] if len(r) > 2 else "")
    for case, row in (ctx.dockets or {}).items():
        info = add(case)
        if info is None or not isinstance(row, dict):
            continue
        info["closed"] = bool(row.get("terminated")) or "CLOSED" in (row.get("flags") or [])
        info["filed"] = str(row.get("filed") or "")[:10]
        info["terminated"] = str(row.get("terminated") or "")[:10]
    return inv


def is_closed(ctx: Context, case: str, st: dict | None = None) -> bool:
    return closed_case(case, ctx.dockets, st)


def closed_case(case: str, dockets: dict | None, st: dict | None = None) -> bool:
    """Closed by dockets.json, or by the termination date a CourtListener search result gave (dateTerminated)."""
    row = (dockets or {}).get(case) or {}
    if row.get("terminated") or "CLOSED" in (row.get("flags") or []):
        return True
    return bool(((st or {}).get("cases") or {}).get(case, {}).get("terminated"))


def apply_learned(inv: dict, st: dict) -> None:
    """What CourtListener's search results taught about cases on file: a termination date closes the case."""
    for case, c in (st.get("cases") or {}).items():
        info = inv.get(case)
        if info is not None and isinstance(c, dict) and c.get("terminated"):
            info["closed"] = True
            info["terminated"] = info.get("terminated") or str(c["terminated"])[:10]


def repair_names(recs: list[dict]) -> list[dict]:
    """The case's records with each attorney's name put through the name gate (cp.attorney_name), so a record stored
    before the gate gives what a new reading would: a repaired name ('Trey Michael Williams, I' -> 'Trey Michael
    Williams'), or no record at all when the name is not a person's ('1,000.', 'Plaintiff', a caption, a date). A pro se
    record (no attorney) is kept as it is."""
    out = []
    for r in recs:
        if r.get("attorney_name"):
            name = cp.attorney_name(r["attorney_name"])
            if not name:
                continue
            if name != r["attorney_name"]:
                r["attorney_name"] = name
                r["attorney_normalized"] = cp.norm_person(name)
        out.append(r)
    return out


def settle(store: "Store", inv: dict, st: dict, today: str, dockets: dict | None) -> None:
    """Every case's records normalized (with its caption for sides) and recomputed, and each attorney's person key set:
    what a pass ends with, and what rebuild() does, so the two agree."""
    for case in list(store.records):
        recs = normalize_case(repair_names(store.records[case]), (inv.get(case) or {}).get("title", ""))
        closed = closed_case(case, dockets, st)
        checked = (st["cases"].get(case) or {}).get("checked")
        for r in recs:
            recompute(r, today, closed, checked)
        store.records[case] = recs
    assign_person_keys(store)


def note_new_cases(st: dict, inv: dict, today: str) -> None:
    """Cases numbered above the highest number of their year seen on an earlier pass are new filings."""
    prev = {k: int(v) for k, v in st["inv_max"].items() if str(v).isdigit() or isinstance(v, int)}
    first = not prev
    top: dict[str, int] = dict(prev)
    for case in inv:
        p = case_parts(case)
        yy = f"{p[1]:02d}"
        if not first and yy in prev and p[2] > prev[yy]:
            st["new"].setdefault(case, today)
        top[yy] = max(top.get(yy, 0), p[2])
    st["inv_max"] = {k: top[k] for k in sorted(top)}
    st["new"] = {c: d for c, d in st["new"].items() if _days(d, today) <= 30}


def case_summaries(store: Store) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for case, recs in store.records.items():
        s = {"att": False, "sides": set(), "firm": False, "pro_se": False}
        for r in recs:
            if not r["published"]:
                continue
            if not r["attorney_name"]:
                s["pro_se"] = True
                if r["side"]:
                    s["sides"].add(r["side"])
                continue
            s["att"] = True
            if r["side"] in ("plaintiff", "defendant"):
                s["sides"].add(r["side"])
            if r["firm_name"]:
                s["firm"] = True
        out[case] = s
    return out


def pilot_cases(data_dir: Path) -> set[str]:
    obj = _load_json(Path(data_dir) / "counsel_pilot.json", {})
    return {r.get("case") for r in (obj.get("sample") or []) if isinstance(r, dict) and r.get("case")} if isinstance(obj, dict) else set()


def report_rows(data_dir: Path) -> list[dict]:
    """The rows of data/counsel_reports.json: [case, side ('p' or 'd'), attorney, firm, date, party], checked."""
    obj = _load_json(Path(data_dir) / REPORTS_FILE, {})
    out = []
    for r in (obj.get("rows") if isinstance(obj, dict) else None) or []:
        if not isinstance(r, list) or len(r) < 6 or not all(isinstance(x, str) for x in r[:6]):
            continue
        case, side = norm_cv(r[0]), {"p": "plaintiff", "d": "defendant"}.get(r[1], "")
        if case and side and r[2].strip() and _iso(r[4]):
            out.append({"case": case, "side": side, "attorney": r[2].strip(), "firm": r[3].strip(), "date": _iso(r[4]),
                        "party": r[5].strip()})
    return out


def westlaw_dockets(data_dir: Path) -> dict[str, dict]:
    """data/counsel_westlaw.json: each case's docket as the latest Westlaw download read it."""
    obj = _load_json(Path(data_dir) / WESTLAW_FILE, {})
    out = {}
    for case, d in ((obj.get("dockets") if isinstance(obj, dict) else None) or {}).items():
        c = norm_cv(case)
        if c and isinstance(d, dict) and isinstance(d.get("parties"), list):
            out[c] = {"as_of": _iso(d.get("as_of")), "parties": d["parties"]}
    return out


def westlaw_lists(data_dir: Path) -> dict[str, dict]:
    """data/counsel_westlaw.json `lists`: each case's attorneys by side from a Westlaw Dockets result list."""
    obj = _load_json(Path(data_dir) / WESTLAW_FILE, {})
    out = {}
    for case, e in ((obj.get("lists") if isinstance(obj, dict) else None) or {}).items():
        c = norm_cv(case)
        if c and isinstance(e, dict) and _iso(e.get("seen")):
            out[c] = {"seen": _iso(e["seen"]), "title": str(e.get("title") or "") if isinstance(e.get("title"), str) else "",
                      **{k: [str(x) for x in (e.get(k) or []) if isinstance(x, str)] for k in ("pp", "dp", "p", "d")}}
    return out


def client_line(row: dict, recs: list[dict]) -> bool:
    """A report row whose 'attorney' is the party it names, beside a firm, in a case where a party list names counsel
    for that party on that side: the report put the client in the attorney line (2:25-cv-02555, Louise Wright, with
    Alvendia, Kelly & Demarest; Westlaw lists seven of the firm's attorneys for her). The row is not read as the party
    appearing pro se. A lawyer suing for himself beside his own firm, with no counsel listed, stays pro se."""
    party, att = row.get("party") or "", row.get("attorney") or ""
    if not (row.get("firm") and party and att and _same_name(att, party)):
        return False
    return any(m["attorney_name"] and m["represented_party"] and m["side"] == row["side"] and _own_structured(m)
               and (_same_name(m["represented_party"], party) or _same_party(m["represented_party"], party)) for m in recs)


def prune_client_lines(store: "Store", rows: list[dict]) -> set[str]:
    """Take off the case-report source of a pro se record that rests on a client line (client_line()). Records left
    with no source go when the case is normalized. Returns the cases changed."""
    changed = set()
    for row in rows:
        q = report_quote(row)
        for r in store.records.get(row["case"]) or []:
            if r["attorney_name"] or not _same_name(r["represented_party"] or "", row["party"]):
                continue
            keep = [x for x in r["sources"] if not (x["source_type"] == "case_report" and x.get("quote") == q)]
            if len(keep) != len(r["sources"]):
                r["sources"] = keep
                changed.add(row["case"])
    return changed


def report_quote(row: dict) -> str:
    d = dt.date.fromisoformat(row["date"])
    paper = "complaint" if row["side"] == "plaintiff" else "notice of removal"
    return (f"Named as {row['side']}'s counsel on the {paper} filed {SITE_MONTHS[d.month - 1]} {d.day}, {d.year}, in a "
            f"Courthouse News Service new-filing report")


SITE_MONTHS = ("Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")


def tier(case: str, info: dict, summ: dict | None, checked: str, pilot: set, st: dict, today: str) -> int:
    """0 pilot cases a method has not tried; 1 new filings; 2 a docket event about counsel since the method last looked;
    3 open cases with no attorney known; 4 open cases with one side known; 5 attorneys without a firm; 6 closed within
    180 days; 7 older closed cases missing counsel; 8 nothing missing."""
    if case in pilot and not checked:
        return 0
    filed = info.get("filed") or ""
    if case in st["new"] and _days(st["new"][case], today) <= NEW_CASE_DAYS or (filed and _days(filed, today) <= NEW_CASE_DAYS):
        return 1
    if info.get("counsel_event") and (not checked or info["counsel_event"] > checked):
        return 2
    summ = summ or {"att": False, "sides": set(), "firm": False, "pro_se": False}
    closed = info.get("closed")
    both = {"plaintiff", "defendant"} <= summ["sides"]
    if not closed and not summ["att"] and not summ["pro_se"]:
        return 3
    if not closed and not both:
        return 4
    if summ["att"] and not summ["firm"]:
        return 5
    if closed and info.get("terminated") and _days(info["terminated"], today) <= TERMINATED_DAYS and not both:
        return 6
    if closed and not both:
        return 7
    return 8


def verified_contributions(data_dir: Path) -> list[dict]:
    """The verified items of data/counsel_contrib.json, each with `cid`: the issue number and a hash of its answers, so
    an item the owner corrects gets a new `cid` and the evidence of its earlier answers can be taken off."""
    obj = _load_json(Path(data_dir) / "counsel_contrib.json", {})
    out = []
    for it in (obj.get("items") if isinstance(obj, dict) else None) or []:
        if not isinstance(it, dict) or it.get("status") != "verified":
            continue
        case = norm_cv(it.get("case"))
        if not case or not str(it.get("attorney") or "").strip():
            continue
        issue = it.get("issue") if isinstance(it.get("issue"), int) and not isinstance(it.get("issue"), bool) else None
        side = it.get("side") if it.get("side") in ("plaintiff", "defendant", "other") else ""
        url = str(it.get("url") or "")
        if not url.startswith("https://"):
            url = f"https://github.com/ggb52-wq/edla-judge-tracker/issues/{issue}" if issue else ""
        row = {"case": case, "attorney": str(it.get("attorney") or "").strip(), "firm": str(it.get("firm") or "").strip(),
               "party": str(it.get("party") or "").strip(), "side": side, "url": url,
               "effective": _iso(it.get("effective")), "issue": issue}
        digest = hashlib.sha1(json.dumps([row[k] for k in ("case", "attorney", "firm", "party", "side", "url", "effective")],
                                         ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
        row["cid"] = f"{issue or 0}:{digest}"
        out.append(row)
    return out


def prune_list_sources(store: "Store", live: dict) -> set[str]:
    """Take off every Westlaw case-list source that the current lists do not give: `live` maps (case, quote) to the
    attorney names the lists give, and a source stays when one of them names the record's attorney (the same spelling
    or, through cp.name_link(), a spelling the record took from another source: 'Stuart Daniel Kottle' on the list,
    'Stuart D. Kottle' on the record). Until Dec. 29, 2026 the key was the list's raw spelling, so every list source on
    a record spelled another way was taken off and added again on each pass, and the run note counted the records
    made again (160 a pass) as new. Records left with no source go when the case is normalized. Returns the cases
    changed."""
    changed = set()
    for case, recs in store.records.items():
        for r in recs:
            a = r["attorney_name"] or r["represented_party"]     # a lawyer the lists name who is the party: pro se
            keep = [x for x in r["sources"] if not (x["source_type"] == "westlaw_docket" and "Westlaw Dockets case list"
                                                    in (x.get("quote") or "") and
                                                    not _list_names(a, live.get((case, x.get("quote"))) or ()))]
            if len(keep) != len(r["sources"]):
                r["sources"] = keep
                changed.add(case)
    return changed


def _list_names(attorney: str, names) -> bool:
    """One of a list's names is the record's attorney."""
    if not attorney:
        return False
    key = cp.norm_person(attorney)
    return any(n and (cp.norm_person(n) == key or _same_name(n, attorney) or cp.name_link(n, attorney)) for n in names)


def prune_contributions(store: "Store", valid: set[str]) -> set[str]:
    """Take off every contribution source whose `cid` is not among `valid` (no current verified item supports it), and
    the support such a contribution gave a firm entry (an entry kept before provenance, labeled 'contribution', when
    the record is left with no contribution source). A firm entry left with no support goes; one that another source
    still supports stays, labeled and dated by that source. Records left with no source go when the case is
    normalized. Returns the cases changed."""
    changed = set()
    for case, recs in store.records.items():
        for r in recs:
            keep = [x for x in r["sources"] if x["source_type"] != "contribution" or x.get("cid") in valid]
            left = any(x["source_type"] == "contribution" for x in keep)
            firms, hit = [], len(keep) != len(r["sources"])
            for f in r["firms"]:
                sup = _firm_support(f)
                gone = [k for k in sup if (k.startswith("contribution|") and k.split("|", 1)[1] not in valid)
                        or (k == "contribution" and not left)]
                if not gone:
                    firms.append(f)
                    continue
                hit = True
                for k in gone:
                    del sup[k]
                if sup:
                    g = dict(f, support=sup)
                    _firm_best(g)
                    firms.append(g)
            given = r.get("given_by") or {}
            for k, cids in list(given.items()):
                if not any(c in valid for c in cids):      # the contribution that gave this field is withdrawn
                    r[k] = ""
                    del given[k]
                    hit = True
            if given:
                r["given_by"] = given
            else:
                r.pop("given_by", None)
            if not hit:
                continue
            r["sources"] = keep
            r["firms"] = sorted(firms, key=_firm_rank, reverse=True)
            changed.add(case)
    return changed


# ---------------------------------------------------------------- pass
class Pass:
    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.today = ctx.today
        self.st = load_state(ctx.data_dir)
        self.store = Store(ctx.data_dir)
        self.inv = inventory(ctx)
        apply_learned(self.inv, self.st)
        self.evidence: list[dict] = []
        self.touched: set[str] = set()
        self.checked: set[str] = set()
        self.notes: list[str] = []
        self.summary = {"cl_calls": 0, "ia_requests": 0, "pdfs": 0, "ocr_pages": 0, "evidence": 0, "records": 0,
                        "new_records": 0, "notes": self.notes}
        self.pilot = pilot_cases(ctx.data_dir)
        self.focus = {norm_cv(c) for c in ctx.focus} if ctx.focus else None
        self.court_docs = {(norm_cv(r.get("case")), str(r.get("doc") or "")) for r in list(ctx.orders or []) + list(ctx.opinions or [])
                           if isinstance(r, dict)}
        self.summ: dict[str, dict] = {}
        self.ia_map = None
        self.pdf_cases: dict[str, int] = {}
        self.ocr_left = 0

    # -- merging
    def add(self, evs: list[dict], docket_id=None) -> None:
        for ev in evs or []:
            if not isinstance(ev, dict):
                continue
            case = norm_cv(ev.get("case"))
            if not case:
                continue
            ev = dict(ev, case=case)
            if docket_id and not ev.get("docket_id"):
                ev["docket_id"] = docket_id
            did = ev.get("docket_id") or self.st["cases"].get(case, {}).get("docket_id") or \
                ((self.ctx.dockets or {}).get(case) or {}).get("docket_id")
            if isinstance(did, int) and did and not ev.get("docket_id"):
                ev["docket_id"] = did
            if not ev.get("url") and not ev.get("archive_url"):
                ev["url"] = entry_url(did, str(ev.get("doc") or ""), "0", self.st["cases"].get(case, {}).get("slug", "")) \
                    if did and ev.get("doc") else case_search_url(case)
            self.evidence.append(ev)

    def merge(self) -> None:
        if not self.evidence:
            return
        by_case: dict[str, list[dict]] = {}
        for ev in self.evidence:
            by_case.setdefault(ev["case"], []).append(ev)
        self.summary["evidence"] += len(self.evidence)
        self.evidence = []
        for case, evs in by_case.items():
            recs = self.store.records.get(case, [])
            before = len(recs)
            known = known_parties(recs, (self.ctx.dockets or {}).get(case))
            new = [r for r in (record_from_evidence(ev, known) for ev in evs) if r]
            if not new:
                continue
            recs = normalize_case(recs + new, (self.inv.get(case) or {}).get("title", ""))
            closed = is_closed(self.ctx, case, self.st)
            for r in recs:
                recompute(r, self.today, closed, self.st["cases"].get(case, {}).get("checked"))
            self.store.records[case] = recs
            self.summary["new_records"] += max(0, len(recs) - before)
            self.touched.add(case)
        self.summ = case_summaries(self.store)

    def mark_checked(self, case: str) -> None:
        case_state(self.st, case)["checked"] = self.today
        self.checked.add(case)

    def known(self, case: str) -> list[dict]:
        return known_parties(self.store.records.get(case, []), (self.ctx.dockets or {}).get(case))

    def time_left(self) -> float:
        return self.ctx.deadline - self.ctx.clock()

    # -- 1. docket text the updater read this pass
    def docket_texts(self) -> None:
        for t in self.ctx.docket_texts or []:
            if not isinstance(t, dict):
                continue
            case = norm_cv(t.get("case"))
            if not case or not t.get("text"):
                continue
            did = t.get("docket_id")
            if isinstance(did, int) and did:
                case_state(self.st, case).setdefault("docket_id", did)
            doc = str(t.get("doc") or "")
            url = t.get("url") or ""
            self.add(cp.parse_docket_text(t.get("text"), case, doc, str(t.get("date") or "")[:10], url),
                     docket_id=did if isinstance(did, int) else None)

    # -- 2. opinion text
    def opinion_text(self) -> None:
        """Each civil opinion text once, in (read date, key) order. The state keeps a cursor (every text up to it was
        read) and the texts past it already read, each with its read date; the cursor stops OPINION_SCAN_DAYS before
        today, because the updater can still add texts with a recent read date, so the list stays a few days long. A
        text read again by the updater (a newer read date) is read again here."""
        root = self.ctx.text_dir
        if not root:
            return
        index = _load_json(root / "index.json", {})
        if not isinstance(index, dict) or not index:
            return
        scan = self.st["opinion_scan"]
        at = tuple(scan["at"])
        recent = dict(scan["recent"])
        horizon = _shift(self.today, -OPINION_SCAN_DAYS)
        todo = sorted(x for x in ((str(v.get("read") or ""), k) for k, v in index.items()
                                  if isinstance(k, str) and "-cv-" in k and isinstance(v, dict)) if x > at)
        if not todo:
            return
        ops = {f"{o.get('case')}|{o.get('doc')}": o for o in self.ctx.opinions or [] if isinstance(o, dict)}
        limit = _env_int(self.ctx.env, "COUNSEL_OPINION_FILES", OPINION_FILES)
        n = found = 0
        for read, key in todo:
            if recent.get(key) != read:
                if n >= limit or self.time_left() <= 5:
                    break
                case, _, doc = key.partition("|")
                path = root / f"{case.replace(':', '_')}_{doc}.txt"
                try:
                    text = path.read_text(errors="replace")
                except OSError:
                    text = ""
                if text and PRESENT_QUICK.search(text):
                    o = ops.get(key) or {}
                    evs = cp.parse_opinion_counsel(text, case, doc, str(o.get("date") or "")[:10],
                                                   o.get("url") or o.get("pdf") or "")
                    found += len(evs)
                    self.add(evs)
                n += 1
            if read < horizon:
                at = (read, key)
                recent.pop(key, None)
            else:
                recent[key] = read
        self.st["opinion_scan"] = {"at": list(at), "recent": {k: r for k, r in sorted(recent.items())
                                                             if (r, k) > at and (index.get(k) or {}).get("read") == r}}
        if n:
            self.st["counters"]["opinion_texts_read"] = int(self.st["counters"].get("opinion_texts_read", 0)) + n
        if found:
            self.notes.append(f"{found} counsel listings from opinion text")

    # -- 3. owner-verified contributions
    def contributions(self) -> None:
        """Each verified item of data/counsel_contrib.json as evidence (pending and withdrawn items are not evidence).
        First, every contribution source no current verified item supports is taken off its record: an item the owner
        withdrew, or the earlier answers of an item the owner corrected (each source carries `cid`, the issue and a hash
        of the answers)."""
        items = verified_contributions(self.ctx.data_dir)
        for case in prune_contributions(self.store, {it["cid"] for it in items}):
            self.store.records[case] = normalize_case(self.store.records[case], (self.inv.get(case) or {}).get("title", ""))
            self.touched.add(case)
        for it in items:
            ev = cp.evidence(it["case"], attorney=cp.display_name(_private(it["attorney"])), firm=_private(it["firm"]),
                             party=_private(it["party"]), party_type=it["side"], side=it["side"], event="listed",
                             date=it["effective"], source_type="contribution", confidence="high", url=it["url"],
                             quote=f"Recorded by the site's owner from contribution #{it['issue']}" if it["issue"] else
                             "Recorded by the site's owner")
            ev["cid"] = it["cid"]
            self.add([ev])

    # -- 3b. emailed case reports
    def case_reports(self) -> None:
        """Each row of data/counsel_reports.json as evidence: the attorney a news service's new-filing report names as
        filing the complaint (plaintiff side) or the notice of removal (defendant side), medium confidence. The party
        is named only when the report lists one party on that side; else the record states the side alone. The source
        links CourtListener's public search for the case, and its quote names the report and its date."""
        rows = report_rows(self.ctx.data_dir)
        client = [r for r in rows if client_line(r, self.store.records.get(r["case"]) or [])]
        for case in prune_client_lines(self.store, client):
            self.store.records[case] = normalize_case(self.store.records[case], (self.inv.get(case) or {}).get("title", ""))
            self.touched.add(case)
        for row in rows:
            if row in client:
                continue
            self.add([cp.evidence(row["case"], attorney=cp.display_name(_private(row["attorney"])), firm=_private(row["firm"]),
                                  party=_private(row["party"]), party_type=row["side"], side=row["side"], event="filed",
                                  date=row["date"], source_type="case_report", confidence="medium",
                                  url=case_search_url(row["case"]), quote=report_quote(row))])

    # -- 3c. Westlaw Dockets downloads
    def westlaw(self) -> None:
        """Each docket of data/counsel_westlaw.json as a party list: every attorney tied to the party listed, high
        confidence, dated the day the docket was current through; an attorney's end date as a termination."""
        for case, d in westlaw_dockets(self.ctx.data_dir).items():
            self.add(cp.structured_from_westlaw(d.get("parties") or [], case, case_search_url(case), d.get("as_of") or ""))
        # Result lists name each side's attorneys without firms; a full docket of the same case supersedes its entry.
        full = westlaw_dockets(self.ctx.data_dir)
        evs = {case: cp.westlaw_list_evidence({**{k: [_private(x) for x in e[k]] for k in ("pp", "dp", "p", "d")},
                                                "title": _private(str(e.get("title") or ""))},
                                              case, case_search_url(case), e["seen"])
               for case, e in westlaw_lists(self.ctx.data_dir).items() if case not in full}
        # A list source the current lists no longer give (a later list, or a corrected reading of one) is taken off.
        live: dict[tuple, list] = {}
        for c, rows in evs.items():
            for ev in rows:
                n = cp.attorney_name(_private(ev["attorney"])) or _private(ev["attorney"])
                live.setdefault((c, ev["quote"]), []).append(n)
        for case in prune_list_sources(self.store, live):
            self.store.records[case] = normalize_case(self.store.records[case], (self.inv.get(case) or {}).get("title", ""))
            self.touched.add(case)
        for rows in evs.values():
            self.add(rows)

    # -- 4. CourtListener
    def cl_work(self) -> None:
        cl = self.ctx.cl
        if cl is None or not getattr(cl, "token", True):
            return
        start = getattr(cl, "calls", 0)
        reserve = IA_RESERVE_SECONDS if self.ctx.ia_max > 0 else 0
        stop = False
        self.done_struct: set[str] = set()
        self.done_deep: set[str] = set()
        self.struct_failed = 0
        self.cl_allow = getattr(cl, "budget", 0) - start      # this pass's calls

        def can_call() -> bool:
            return (getattr(cl, "budget", 0) - getattr(cl, "calls", 0)) > 0 and self.time_left() > reserve

        rec = self.st["sweeps"].setdefault("recent", {"q": RECENT_Q})
        if can_call() and (rec.get("next") or rec.get("last_recent") != self.today):
            since = _shift(rec.get("last_recent") or _shift(self.today, -2), -1)
            if not rec.get("next"):
                rec["since"] = since
            params = {"type": "r", "q": RECENT_Q, "court": COURT, "docket_number": "cv",
                      "entry_date_filed_after": rec.get("since") or since}
            while can_call():
                r = self._sweep_page("recent", params)
                if r == "stopped":
                    stop = True
                    break
                if not self.st["sweeps"]["recent"].get("next"):
                    self.st["sweeps"]["recent"]["last_recent"] = self.today
                    break
        steps = [self._structured_step, self._backfill_step, self._deep_step]
        while not stop and can_call():
            worked = False
            for step in steps:
                if not can_call():
                    break
                r = step()
                if r == "stopped":
                    stop = True
                    break
                worked = worked or r in ("worked", "failed")
                self.merge()
            if not worked:
                break
        self.merge()
        self.summary["cl_calls"] = getattr(cl, "calls", 0) - start

    def _call(self, fn, *args):
        cl = self.ctx.cl
        before = getattr(cl, "calls", 0)
        data = fn(cl, *args)
        failed = data is None and getattr(cl, "calls", 0) > before
        return data, failed

    def _sweep_page(self, name: str, params: dict) -> str:
        sw = self.st["sweeps"].setdefault(name, {})
        nxt = sw.get("next")
        if nxt and not str(nxt).startswith(CL_API):
            nxt = sw["next"] = None
        data, failed = self._call(cs.cl_search_page, nxt or params)
        if data is None:
            if failed:
                sw["fails"] = int(sw.get("fails", 0)) + 1
                if nxt and sw["fails"] >= SWEEP_FAILS:
                    sw["next"] = None
                    sw["fails"] = 0
                    self.notes.append(f"Counsel sweep {name}: stored page refused {SWEEP_FAILS} times; restarted")
            return "stopped"
        sw["fails"] = 0
        sw.setdefault("started", self.today)
        sw["pages"] = int(sw.get("pages", 0)) + 1
        results = data.get("results") or []
        self.learn(results, query=name)
        n = data.get("next")
        # A page without results ends the sweep even when it names a next page: following such links spends calls on nothing.
        sw["next"] = n if n and results and str(n).startswith(CL_API) else None
        if not sw["next"] and name != "recent":
            sw["finished"] = self.today
        return "worked"

    def _backfill_step(self) -> str:
        for name, q in SWEEPS:
            sw = self.st["sweeps"].setdefault(name, {"q": q})
            if sw.get("finished") and not sw.get("next"):
                if _days(sw["finished"], self.today) < SWEEP_REFRESH_DAYS:
                    continue
                sw.update({"since": _shift(sw["finished"], -2), "finished": None, "pages": 0, "started": self.today})
            params = {"type": "r", "q": q, "court": COURT, "docket_number": "cv", "filed_after": SWEEP_SINCE}
            if sw.get("since"):
                params["entry_date_filed_after"] = sw["since"]
            sw["q"] = q
            return self._sweep_page(name, params)
        return "idle"

    def learn(self, results: list, query: str = "") -> None:
        """What a search answer teaches: each docket's id, PACER id, slug, and attorney count, and the evidence in the
        docket text of every entry it carries (type r nests entries; type rd answers are entries)."""
        for res in results:
            if not isinstance(res, dict):
                continue
            case = norm_cv(res.get("docketNumber") or res.get("docket_number"))
            if not case:
                continue
            c = case_state(self.st, case)
            did = res.get("docket_id")
            if isinstance(did, int) and did:
                c["docket_id"] = did
            pid = res.get("pacer_case_id")
            try:
                pid = int(pid) if pid not in (None, "") else None
            except (TypeError, ValueError):
                pid = None
            if pid:
                c["pacer_id"] = pid
            slug = _slug(res.get("docket_absolute_url") or "")
            if slug:
                c["slug"] = slug
            clst = c.setdefault("cl", {})
            if isinstance(res.get("attorney"), list):
                clst["attorneys_listed"] = len([a for a in res["attorney"] if a])
            if isinstance(res.get("party"), list):
                clst["parties_listed"] = len([a for a in res["party"] if a])
            if "dateTerminated" in res:          # a docket result; an entry result (type rd) does not carry it
                term = _iso(res.get("dateTerminated"))
                if term and term <= self.today:
                    c["terminated"] = term
                    info = self.inv.get(case)
                    if info is not None:
                        info["closed"] = True
                        info["terminated"] = info.get("terminated") or term
                else:
                    c.pop("terminated", None)
            meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
            if meta.get("more_docs") and "recap_documents" in res:
                clst["more_docs"] = True
            clst["dt"] = self.today
            self.mark_checked(case)
            docs = res.get("recap_documents") if "recap_documents" in res else [res]
            for d in docs or []:
                if not isinstance(d, dict):
                    continue
                text = d.get("description") or ""
                doc = str(d.get("document_number") or d.get("entry_number") or "")
                filed = _iso(d.get("entry_date_filed"))
                if filed and filed <= self.today and filed > (clst.get("last") or ""):
                    clst["last"] = filed             # the latest filing CourtListener holds, as far as known
                self.note_file(case, c, d, doc, text)
                if not text:
                    continue
                url = CL_SITE + d["absolute_url"] if str(d.get("absolute_url") or "").startswith("/docket/") else \
                    entry_url(c.get("docket_id"), doc, str(d.get("attachment_number") or "0"), c.get("slug", ""))
                self.add(cp.parse_docket_text(text, case, doc, filed, url),
                         docket_id=c.get("docket_id"))

    def note_file(self, case: str, c: dict, d: dict, doc: str, text: str) -> None:
        """A party's filing CourtListener's public store holds (`is_available`, `filepath_local`), remembered for the
        archive phase, which reads it from the store when the archive does not have it: [doc, att, path, rank], at most
        CL_FILES_PER_CASE, best first (the complaint or notice of removal, then answers, notices, and motions). Court
        papers are left out, by the docket text and by the orders and opinions on file. The path must be this court's,
        for the case's own PACER id when it is known. Only cases on file, and not once the case has PDFS_PER_CASE_TOTAL
        filings read unless its counsel changed since (the rule `storage_case` reads by)."""
        if not d.get("is_available") or not doc or case not in self.inv:
            return
        path = str(d.get("filepath_local") or "")
        if path.startswith(cs.CL_STORAGE):
            path = path[len(cs.CL_STORAGE):]
        m = STORAGE_PATH_RE.match(path)
        if not m or str(int(m.group(2))) != doc:
            return
        pid = c.get("pacer_id")
        if isinstance(pid, int) and int(m.group(1)) != pid:
            return
        att = str(int(m.group(3)))
        if att != str(int(d.get("attachment_number") or 0)):
            return
        if (att == "0" and (case, doc) in self.court_docs) or (att != "0" and doc != "1"):
            return
        if text and COURT_DOC_TEXT.match(text):
            return
        if not text and (doc, att) != ("1", "0"):
            return
        clst = c.setdefault("cl", {})
        key = f"{doc}.{att}"
        done_ia = (c.get("ia") or {}).get("done") or []
        if key in (clst.get("read") or []) or f"{key}.pdf" in done_ia:
            return
        event = self.inv[case].get("counsel_event") or ""
        if len(clst.get("read") or []) + len([x for x in done_ia if str(x).endswith(".pdf")]) >= PDFS_PER_CASE_TOTAL \
                and not (event and event > (clst.get("store") or "")):
            return
        rank = 0 if (doc, att) == ("1", "0") else 1 if att == "0" and FILER_DOC_TEXT.match(text) else 2 if att == "0" else 3
        files = [f for f in clst.get("files") or [] if isinstance(f, list) and len(f) == 4 and f"{f[0]}.{f[1]}" != key]
        files.append([doc, att, path, rank])
        clst["files"] = sorted(files, key=lambda f: (f[3], int(f[0]), int(f[1])))[:CL_FILES_PER_CASE]

    def _queue_struct(self) -> list[str]:
        """Cases on file whose CourtListener party list is due: never read, a docket event about counsel since the last
        read, or an open case read STRUCTURED_REFRESH_DAYS ago. A case outside the inventory (known only from a search
        result) is never queued. A docket whose read failed is tried again on a later day, and after CL_CASE_FAILS
        failures only when a docket event about counsel is newer than the last try."""
        out = []
        for case, c in self.st["cases"].items():
            if case in self.done_struct or case not in self.inv or (self.focus is not None and case not in self.focus):
                continue
            did = c.get("docket_id") or ((self.ctx.dockets or {}).get(case) or {}).get("docket_id")
            clst = c.get("cl") or {}
            listed = clst.get("attorneys_listed")
            if listed is None:
                listed = len(((self.ctx.dockets or {}).get(case) or {}).get("attorneys") or [])
            if not did or not listed:
                continue
            info = self.inv[case]
            fails, tried = int(clst.get("fails") or 0), clst.get("tried") or ""
            if fails and (tried == self.today or (fails >= CL_CASE_FAILS and not (info.get("counsel_event") or "") > tried)):
                continue
            got = clst.get("parties") or ""
            if got:
                fresh_event = info.get("counsel_event") and info["counsel_event"] > got
                stale_open = not info.get("closed") and _days(got, self.today) >= STRUCTURED_REFRESH_DAYS
                if not fresh_event and not stale_open:
                    continue
            out.append(case)
        for case, row in (self.ctx.dockets or {}).items():
            if case in self.st["cases"] or case in self.done_struct or not isinstance(row, dict) or case not in self.inv:
                continue
            if self.focus is not None and case not in self.focus:
                continue
            if row.get("docket_id") and row.get("attorneys") and norm_cv(case):
                out.append(case)
        return sorted(set(out), key=lambda c: self._order(c, ((self.st["cases"].get(c) or {}).get("cl") or {}).get("parties") or ""))

    def _order(self, case: str, checked: str) -> tuple:
        """Tier first (see `tier`), then tracked cases (numbered 2022 through this year) before older ones, then the
        latest activity, newest first."""
        info = self.inv.get(case) or {"closed": is_closed(self.ctx, case, self.st)}
        t = tier(case, info, self.summ.get(case), checked, self.pilot, self.st, self.today)
        return (t, 0 if tracked(case, int(self.today[:4])) else 1, _desc(info.get("last") or ""), case)

    def _stop_reason(self) -> bool:
        """After a CourtListener read came back empty: True when the client stopped calling (the pass's calls spent, a
        long throttle, the run's time) rather than the docket's read failing."""
        cl = self.ctx.cl
        return bool(getattr(cl, "calls", 0) >= getattr(cl, "budget", 0) or getattr(cl, "throttled", False)
                    or getattr(cl, "out_of_time", False) or getattr(cl, "last_status", 0) == 429)

    def _struct_pages(self, case: str, c: dict) -> tuple[int, int]:
        """The pages of /parties/ and /attorneys/ a docket's read takes, from the counts its search result gave (20 a
        page, at most CL_MAX_PAGES each), or more when an earlier read ran out of calls part way."""
        clst = c.get("cl") or {}
        row = (self.ctx.dockets or {}).get(case) or {}

        def pages(n) -> int:
            return min(cs.CL_MAX_PAGES, max(1, -(-int(n or 1) // CL_PAGE_SIZE)))
        np_ = pages(clst.get("parties_listed") or len(row.get("parties") or []) or 1)
        na = pages(clst.get("attorneys_listed") or len(row.get("attorneys") or []) or 1)
        need = int(clst.get("need") or 0)
        if need > np_ + na:
            np_ = min(cs.CL_MAX_PAGES, max(np_, need - na))
            na = min(cs.CL_MAX_PAGES, max(na, need - np_))
        return np_, na

    def _structured_step(self) -> str:
        """One docket's party and attorney lists. A docket is started only when the calls left cover the pages it takes
        (a docket that takes more than the pass's whole allowance is read in part, the first pages of each list). A read
        that fails is recorded on the case (`fails`, `tried`) and the step answers "failed", so the other steps still run;
        two failures in one pass end the structured reads for the pass. Answers "stopped" only when the client stopped."""
        if getattr(self, "struct_failed", 0) >= 2:
            return "idle"
        cl = self.ctx.cl
        left = getattr(cl, "budget", 0) - getattr(cl, "calls", 0)
        case = None
        for cand in self._queue_struct():
            np_, na = self._struct_pages(cand, case_state(self.st, cand))
            if np_ + na <= left:
                case, mp, ma = cand, cs.CL_MAX_PAGES, cs.CL_MAX_PAGES
                break
            if np_ + na > getattr(self, "cl_allow", 0) and left >= 2:
                case = cand
                mp = max(1, min(np_, left - 1))
                ma = max(1, min(na, left - mp))
                break
        if case is None:
            return "idle"
        c = case_state(self.st, case)
        did = int(c.get("docket_id") or ((self.ctx.dockets or {}).get(case) or {}).get("docket_id"))
        c["docket_id"] = did
        clst = c.setdefault("cl", {})
        clst["tried"] = self.today
        start = getattr(cl, "calls", 0)

        def fail() -> str:
            if self._stop_reason():
                used = getattr(cl, "calls", 0) - start
                if used:
                    clst["need"] = max(int(clst.get("need") or 0), used + 1)
                return "stopped"
            clst["fails"] = int(clst.get("fails") or 0) + 1
            self.done_struct.add(case)
            self.struct_failed = getattr(self, "struct_failed", 0) + 1
            self.notes.append(f"CourtListener party list for {case} not read (try {clst['fails']})")
            return "failed"
        parties, _ = self._call(cs.cl_parties, did, mp)
        if parties is None:
            return fail()
        ids = set()
        for p in parties:
            for a in p.get("attorneys") or []:
                if isinstance(a, dict):
                    a_did = a.get("docket_id")
                    if not isinstance(a_did, int):
                        m = re.search(r"/dockets/(\d+)/", str(a.get("docket") or ""))
                        a_did = int(m.group(1)) if m else None
                    if a_did is not None and a_did != did:
                        continue            # another docket's relationship: its lawyer needs no lookup here
                    aid = a.get("attorney_id")
                    if not isinstance(aid, int):
                        m = re.search(r"/attorneys/(\d+)/", str(a.get("attorney") or ""))
                        aid = int(m.group(1)) if m else None
                    if aid:
                        ids.add(aid)
        cache = self.st["attorneys"]
        if ids and all(str(i) in cache for i in ids):
            attorneys = [{"id": i, "name": cache[str(i)][0], "contact_raw": cache[str(i)][1] if len(cache[str(i)]) > 1 else "",
                          "parties_represented": []} for i in sorted(ids)]
        elif ids:
            attorneys, _ = self._call(cs.cl_attorneys, did, ma)
            if attorneys is None:
                return fail()
            for a in attorneys:
                if isinstance(a, dict) and isinstance(a.get("id"), int):
                    contact = str(a.get("contact_raw") or "")
                    firm = "PRO SE" if re.search(r"(?i)\bpro\s*se\b", contact) else cp.firm_from_contact(contact)
                    cache[str(a["id"])] = [cp.display_name(_private(a.get("name"))), _private(firm)]
            if len(cache) > ATTORNEY_CACHE_MAX:
                for k in sorted(cache, key=lambda x: int(x) if str(x).isdigit() else 0)[: len(cache) - ATTORNEY_CACHE_MAX]:
                    del cache[k]
        else:
            attorneys = []
        slug = c.get("slug") or ""
        url = f"{CL_SITE}/docket/{did}/parties/{slug or 'docket'}/"
        # The list is as of the latest date CourtListener's own record supports, never the day it was read (reading the
        # same list again does not make it newer): the latest filing it is known to hold, or the day it shows the case
        # terminated (it has a docket sheet from then). Without either the listing is undated.
        as_of = max((d for d in (clst.get("last"), c.get("terminated")) if d), default="")
        evs = cp.structured_from_courtlistener(parties, attorneys, did, case, url=url, as_of=as_of)
        self.add(evs, docket_id=did)
        clst["parties"] = self.today
        for k in ("fails", "need"):
            clst.pop(k, None)
        self.mark_checked(case)
        self.done_struct.add(case)
        return "worked"

    def _deep_step(self) -> str:
        """The entries about counsel in one docket whose search result had more entries than it showed (`more_docs`):
        cases on file only, at most DEEP_PAGES pages. The read is done (`more_docs` off, `deep` dated) only once its
        last page is read. A read the pass's calls cut off part way keeps its place (`deep_next`, the next page, and
        `deep_pages`, the pages read), and the next pass goes on from there. A failed read is recorded on the case
        (`deep_fails`), keeping its place when a later page failed (a stored place that fails at once is dropped, so
        the next try starts over); after CL_CASE_FAILS the docket is left alone."""
        q = sorted((case for case, c in self.st["cases"].items()
                    if (c.get("cl") or {}).get("more_docs") and c.get("docket_id") and case not in self.done_deep
                    and case in self.inv and (self.focus is None or case in self.focus)
                    and not ((c.get("cl") or {}).get("deep_fails") and (c.get("cl") or {}).get("deep_tried") == self.today)),
                   key=lambda case: (0 if (self.st["cases"][case].get("cl") or {}).get("deep_next") else 1,
                                     self._order(case, ((self.st["cases"][case].get("cl") or {}).get("deep") or ""))))
        if not q:
            return "idle"
        case = q[0]
        c = self.st["cases"][case]
        clst = c["cl"]
        clst["deep_tried"] = self.today
        params = {"type": "rd", "q": f"({DEEP_Q}) AND docket_id:{int(c['docket_id'])}", "court": COURT}
        saved = clst.get("deep_next")
        saved = saved if isinstance(saved, str) and saved.startswith(CL_API) else None
        pages = max(0, int(clst.get("deep_pages") or 0)) if saved else 0
        url, read = saved, 0
        while True:
            data, _ = self._call(cs.cl_search_page, url or params)
            if data is None:
                break
            pages += 1
            read += 1
            # A document result (type rd) does not carry the case number (CLAUDE.md); the query's docket_id filter names
            # the docket, so each row is the case's own, and a row that names another docket is left out.
            did = int(c["docket_id"])
            self.learn([dict(r, docketNumber=case) for r in data.get("results") or []
                        if isinstance(r, dict) and r.get("docket_id") in (None, did)], query="deep")
            n = data.get("next")
            if not n or not str(n).startswith(CL_API) or pages >= DEEP_PAGES:
                url = None
                break
            url = n
        self.done_deep.add(case)
        if data is not None:
            clst["more_docs"] = False
            clst["deep"] = self.today
            for k in ("deep_fails", "deep_next", "deep_pages"):
                clst.pop(k, None)
            return "worked"
        if self._stop_reason():
            self.done_deep.discard(case)
            if url:
                clst["deep_next"], clst["deep_pages"] = url, pages
            return "stopped"
        if read:
            clst["deep_next"], clst["deep_pages"] = url, pages     # a later page failed: the next try goes on from it
        else:
            clst.pop("deep_next", None)                             # page 1, or the stored place, failed: start over
            clst.pop("deep_pages", None)
        clst["deep_fails"] = int(clst.get("deep_fails") or 0) + 1
        if clst["deep_fails"] >= CL_CASE_FAILS:
            clst["more_docs"] = False
            for k in ("deep_fails", "deep_next", "deep_pages"):
                clst.pop(k, None)
        return "failed"

    # -- 5. the Internet Archive
    def ia_work(self) -> None:
        ctx = self.ctx
        if ctx.ia_max <= 0 or self.time_left() <= 5:
            return
        ia = cs.IA(ctx.fetch, ctx.deadline, ctx.ia_max, pace=_env_float(ctx.env, "COUNSEL_IA_PACE", 1.0),
                   sleep=ctx.sleep, clock=ctx.clock)
        self.ia = ia
        self.ia_map = load_ia_map(ctx.data_dir)
        try:
            before = (self.ia_map.get("floor"), dict(self.ia_map["items"]))
            self.refresh_map(ia)
            dropped = self.prune_map()
            if (self.ia_map.get("floor"), self.ia_map["items"]) != before:
                self.ia_map["refreshed"] = self.today    # the day the list last changed, so a quiet day rewrites nothing
                ctx.log(f"  counsel: archive list {len(self.ia_map['items'])} items kept, {dropped} that can match no case left out")
            self.match_cases()
            pdf_cap = _env_int(ctx.env, "COUNSEL_PDFS", 12)
            self.ocr_left = _env_int(ctx.env, "COUNSEL_OCR_PAGES", 8) if ocr_enabled(ctx.env) or ctx.pdf_pages else 0
            for case in self.ia_queue():
                if ia.stopped or self.time_left() <= 10:
                    break
                self.ia_case(ia, case, pdf_cap)
                self.merge()
            self.storage_work(pdf_cap)
        finally:
            self.summary["ia_requests"] = ia.requests
            if ia.stopped and ia.stopped not in ("request cap", "time") and not ia.stopped.startswith("scrape:"):
                self.notes.append(f"Internet Archive stopped ({ia.stopped})")

    def ia_floor(self) -> int:
        """The lowest PACER id the item map keeps: the lowest id among the anchors (CourtListener's PACER ids, and archive
        items verified for a case) of cases numbered IA_ANCHOR_YEAR or later by full year, less IA_FLOOR_MARGIN. It only
        ever goes down (never above the stored floor or IA_FLOOR_START), so a new anchor never drops the items of older
        cases that are verified or can still be matched."""
        year = int(self.today[:4])
        pids = [pid for p, pid in self._anchors() if full_year(p[1], year) >= IA_ANCHOR_YEAR]
        stored = (self.ia_map or {}).get("floor")
        stored = stored if isinstance(stored, int) and not isinstance(stored, bool) and stored > 0 else IA_FLOOR_START
        computed = max(1, min(pids) - IA_FLOOR_MARGIN) if pids else IA_FLOOR_START
        return min(computed, stored, IA_FLOOR_START)

    def _map_items(self, got: list, floor: int) -> None:
        items = self.ia_map["items"]
        for it in got:
            m = cs.IDENT_RE.match(str(it.get("identifier") or ""))
            if not m:
                continue
            pid = int(m.group(1))
            if pid < floor:
                continue
            dm = re.search(r"courtlistener\.com/docket/(\d+)", str(it.get("source_url") or ""))
            did = int(dm.group(1)) if dm else None
            title = it.get("title")
            title = title[0] if isinstance(title, list) and title else title
            row = [pid, did, title_norm(str(title or "")), str(it.get("addeddate") or "")[:10]]
            old = items.get(pid)
            if old and row[1] is None:
                row[1] = old[1]
            items[pid] = row

    def refresh_map(self, ia: cs.IA) -> None:
        """The archive's item list: new items daily (the items added since two days before the last daily read), and the
        whole list weekly. The weekly read keeps its place (`cursor`, and `count`, the items read so far) in the state,
        so a pass that runs out of time or requests stops part way and the next pass goes on from there; the daily read
        still runs while the weekly one is under way. A read the archive answers wrongly is not used. A weekly read
        whose page the archive answers wrongly or refuses outright (an HTTP 4xx), or whose place was kept IA_FULL_DAYS
        or more (`cursor_from`, the day it began), starts over from page 1."""
        rf = self.st["ia_refresh"]
        floor = self.ia_floor()
        if rf.get("full") and rf.get("recent") != self.today:
            q = f"{IA_QUERY} AND addeddate:[{_shift(rf.get('recent') or rf['full'], -2)} TO *]"
            for got, _ in ia.scrape_pages(q, IA_FIELDS):
                self._map_items(got, floor)
            if ia.stopped.startswith("scrape:"):
                self.notes.append(f"Internet Archive item list not used ({ia.stopped})")
                return
            if not ia.scrape_complete:
                return
            rf["recent"] = self.today
        if not (not rf.get("full") or _days(rf["full"], self.today) >= IA_FULL_DAYS or rf.get("cursor")):
            return
        cursor = rf.get("cursor") if isinstance(rf.get("cursor"), str) else None
        began = (_iso(rf.get("cursor_from")) or self.today) if cursor else self.today
        if cursor and _days(began, self.today) >= IA_FULL_DAYS:
            self.notes.append(f"Internet Archive item list: the weekly read begun {began} started over")
            cursor = None                   # a place kept a week or more: the archive may no longer know it
            for k in ("cursor", "count", "cursor_from"):
                rf.pop(k, None)
        count = int(rf.get("count") or 0) if cursor else 0
        began = began if cursor else self.today
        if cursor:
            rf["cursor_from"] = began       # a place kept before its date was: dated the first day it is seen
        errors = len(ia.errors)
        for got, nxt in ia.scrape_pages(IA_QUERY, IA_FIELDS, cursor=cursor):
            self._map_items(got, floor)
            count += len(got)
            if nxt:
                rf["cursor"], rf["count"], rf["cursor_from"] = nxt, count, began
        refused = not ia.scrape_complete and not ia.stopped and len(ia.errors) > errors
        if ia.stopped.startswith("scrape:") or refused:
            # A wrong answer, or a request the archive refused outright (an HTTP 4xx, such as a place it no longer
            # knows): the read starts over from page 1 on the next pass, rather than asking for the same page again.
            self.notes.append(f"Internet Archive item list not used ({ia.stopped or ia.errors[-1]})")
            for k in ("cursor", "count", "cursor_from"):
                rf.pop(k, None)
            return
        if not ia.scrape_complete:
            return
        for k in ("cursor", "count", "cursor_from"):
            rf.pop(k, None)
        self.ia_map["items"] = {k: v for k, v in self.ia_map["items"].items() if k >= floor}
        self.ia_map["floor"] = floor
        rf["recent"] = rf["full"] = self.today

    def _did(self, case: str):
        did = (self.st["cases"].get(case) or {}).get("docket_id") or ((self.ctx.dockets or {}).get(case) or {}).get("docket_id")
        return did if isinstance(did, int) and did else None

    def _pid(self, case: str):
        """The case's PACER id: from CourtListener's search results (state), else its quarterly bulk snapshot
        (dockets.json `pacer_id`, scripts/cl_bulk.py)."""
        pid = (self.st["cases"].get(case) or {}).get("pacer_id")
        if not isinstance(pid, int):
            pid = ((self.ctx.dockets or {}).get(case) or {}).get("pacer_id")
        return pid if isinstance(pid, int) and pid else None

    def _anchors(self) -> list[tuple]:
        """(case parts, PACER id) of every case whose PACER id is known, by case number."""
        anchors = []
        for case, c in self.st["cases"].items():
            p = case_parts(case)
            if not p:
                continue
            pid = self._pid(case)
            iast = c.get("ia") or {}
            if not isinstance(pid, int) and iast.get("verified") is True:
                m = cs.IDENT_RE.match(iast.get("id", ""))
                pid = int(m.group(1)) if m else None
            if isinstance(pid, int):
                anchors.append((p, pid))
        year = int(self.today[:4])
        return sorted(anchors, key=lambda a: (case_order(a[0], year), a[1]))

    @staticmethod
    def window(anchors: list[tuple], keys: list, p: tuple):
        """The PACER ids a case's item may have: between the ids of the nearest anchors on each side (in either order,
        since ids run a little out of case-number order), widened by IA_WINDOW_SLACK; None without an anchor."""
        i = bisect.bisect_left(keys, p)
        lo = anchors[i - 1][1] if i > 0 else None
        hi = anchors[i][1] if i < len(anchors) else None
        if lo is None and hi is None:
            return None
        lo = lo if lo is not None else hi - IA_WINDOW_MARGIN
        hi = hi if hi is not None else lo + IA_WINDOW_MARGIN
        return min(lo, hi) - IA_WINDOW_SLACK, max(lo, hi) + IA_WINDOW_SLACK

    def match_cases(self) -> None:
        """Each case to its archive item: by CourtListener's PACER id or docket id first; else by title, when exactly
        one item with the case's title has a PACER id inside the case's window (see `window`). A title cut at
        TITLE_CAP characters is matched by its beginning (`cut_fits`) when no item has it whole, leaving out items whose
        title is another case's. An item that names another CourtListener docket than the case's is never a candidate.
        Title matches are claims only: ia_case uses one after a CM/ECF stamp or the docket.json names the case."""
        items = self.ia_map["items"]
        if not items:
            return
        by_did = {}
        for pid, row in items.items():
            if row[1]:
                by_did.setdefault(row[1], pid)
        cases = [c for c in sorted(set(self.inv) | set(self.st["cases"])) if case_parts(c)]
        for case in cases:
            c = self.st["cases"].get(case, {})
            iast = c.get("ia") or {}
            pid = self._pid(case)
            did = self._did(case)
            hit = pid if isinstance(pid, int) and pid in items else by_did.get(did) if did else None
            if hit is None:
                continue
            ident = f"{cs.IA_PREFIX}{hit}"
            if iast.get("id") != ident or iast.get("how") != "docket_id":
                new = {"id": ident, "how": "docket_id", "verified": True}
                if iast.get("id") == ident:
                    new = {**iast, **new}
                case_state(self.st, case)["ia"] = new
        anchors = self._anchors()          # after the docket-id matches, so this pass's count
        year = int(self.today[:4])
        keys = [case_order(a[0], year) for a in anchors]
        index = TitleIndex(items)
        title_count: dict[str, int] = {}
        for info in self.inv.values():
            if info.get("title"):
                tn = title_norm(info["title"])
                title_count[tn] = title_count.get(tn, 0) + 1
        claims: dict[int, list[str]] = {}
        for case in cases:
            c = self.st["cases"].get(case, {})
            iast = c.get("ia") or {}
            if (iast.get("id") and iast.get("verified") is not False) or isinstance(c.get("pacer_id"), int):
                continue
            info = self.inv.get(case) or {}
            tn = title_norm(info.get("title") or "")
            if not tn or title_count.get(tn, 0) != 1:
                continue
            win = self.window(anchors, keys, case_order(case, year))
            if win is None:
                continue
            gate = (*win, set(iast.get("rejected") or []), self._did(case))
            cands = [x for x in index.exact(tn) if _candidate(items[x], *gate)] if title_ok(tn) else []
            if not cands and info.get("cut"):
                cut = cut_head(tn)
                if cut:
                    cands = [x for t in index.completing(*cut) if t not in title_count
                             for x in index.exact(t) if _candidate(items[x], *gate)]
            if len(cands) == 1:
                claims.setdefault(cands[0], []).append(case)
        taken = {(c.get("ia") or {}).get("id") for c in self.st["cases"].values()
                 if (c.get("ia") or {}).get("id") and (c.get("ia") or {}).get("verified") is not False}
        taken |= {f"{cs.IA_PREFIX}{c['pacer_id']}" for c in self.st["cases"].values() if isinstance(c.get("pacer_id"), int)}
        for pid, claimed in claims.items():
            ident = f"{cs.IA_PREFIX}{pid}"
            if len(claimed) != 1 or ident in taken:
                continue
            c = case_state(self.st, claimed[0])
            old = c.get("ia") or {}
            c["ia"] = {"id": ident, "how": "title", "verified": None, **({"rejected": old["rejected"]} if old.get("rejected") else {})}

    def prune_map(self) -> int:
        """Keep only the items that can match a case on file: those the state names, those whose CourtListener docket
        id is known for a case, and those whose title is one match_cases can use (a case's own title, or the whole of a
        case's cut title). An item left out returns with the weekly full list once a case can match it. Returns the
        number left out. The titles of other matters (criminal cases, warrants, miscellaneous matters) are never kept,
        even on a pass that has no case titles on file."""
        items = self.ia_map["items"]
        keep: set[int] = set()
        dids = {r.get("docket_id") for r in (self.ctx.dockets or {}).values() if isinstance(r, dict)}
        for c in self.st["cases"].values():
            dids |= {c.get("docket_id"), (c.get("ia") or {}).get("did")}
            if isinstance(c.get("pacer_id"), int):
                keep.add(c["pacer_id"])
            m = cs.IDENT_RE.match(str((c.get("ia") or {}).get("id") or ""))
            if m:
                keep.add(int(m.group(1)))
        dids.discard(None)
        index = TitleIndex(items)
        norms = [(title_norm(info.get("title") or ""), info.get("cut")) for info in self.inv.values()]
        count = collections.Counter(tn for tn, _ in norms if tn)
        titles: set[str] = set()
        for tn, cut in norms:
            if not tn or count[tn] != 1:         # a title two cases share matches neither
                continue
            if title_ok(tn):
                titles.add(tn)
            head = cut_head(tn) if cut else None
            if head:
                titles.update(index.completing(*head))
        for pid, row in items.items():
            if row[1] in dids or row[2] in titles:
                keep.add(pid)
        drop = [pid for pid in items if pid not in keep]
        for pid in drop:
            del items[pid]
        return len(drop)

    def ia_queue(self) -> list[str]:
        out = []
        added = {f"{cs.IA_PREFIX}{pid}": row[3] for pid, row in self.ia_map["items"].items()}
        for case, c in self.st["cases"].items():
            iast = c.get("ia") or {}
            if not iast.get("id") or iast.get("verified") is False:
                continue
            if self.focus is not None and case not in self.focus:
                continue
            listed = iast.get("listed") or ""
            info = self.inv.get(case) or {"closed": is_closed(self.ctx, case, self.st)}
            if listed:
                every = IA_RELIST_CLOSED if info.get("closed") else IA_RELIST_OPEN
                due = (_days(listed, self.today) >= every or (info.get("counsel_event") or "") > listed
                       or (added.get(iast["id"]) or "") > listed)
                if not due:
                    continue
            out.append(case)
        return sorted(out, key=lambda c: self._order(c, (self.st["cases"][c].get("ia") or {}).get("listed") or ""))

    def reject(self, case: str, why: str) -> None:
        c = case_state(self.st, case)
        iast = c.get("ia") or {}
        rej = sorted(set(iast.get("rejected") or []) | ({iast["id"]} if iast.get("id") else set()))
        c["ia"] = {"id": iast.get("id", ""), "how": iast.get("how", ""), "verified": False, "rejected": rej,
                   "listed": self.today}
        self.st["counters"]["ia_rejected"] = int(self.st["counters"].get("ia_rejected", 0)) + 1
        self.ctx.log(f"  counsel: archive item for {case} rejected ({why})")

    def verify(self, case: str) -> None:
        c = case_state(self.st, case)
        iast = c.get("ia") or {}
        if iast.get("verified") is not True:
            iast["verified"] = True
            m = cs.IDENT_RE.match(iast.get("id", ""))
            if m and not isinstance(c.get("pacer_id"), int):
                c["pacer_id"] = int(m.group(1))
            if iast.get("did") and not c.get("docket_id"):
                c["docket_id"] = iast["did"]

    def ia_case(self, ia: cs.IA, case: str, pdf_cap: int) -> None:
        c = case_state(self.st, case)
        iast = c["ia"]
        ident = iast["id"]
        listed_before = iast.get("listed")
        meta = ia.metadata(ident)
        if meta is None:
            if not ia.stopped:
                iast["listed"] = self.today
                if iast.get("how") == "title":
                    self.reject(case, "no such item")
            return
        iast["listed"] = self.today
        self.mark_checked(case)
        md = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
        src = md.get("source_url")
        src = src[0] if isinstance(src, list) and src else src
        # The slug follows the docket id, after any entry number (".../docket/15951551/1/muslow-v-louisiana-state-.../").
        sm = re.search(r"courtlistener\.com/docket/(\d+)(?:/(?:\d+/)*(?=[a-z0-9-]*[a-z])([a-z0-9-]{1,120}))?", str(src or ""))
        item_did = int(sm.group(1)) if sm else None
        known_did = c.get("docket_id") or ((self.ctx.dockets or {}).get(case) or {}).get("docket_id")
        if item_did and known_did and item_did != known_did:
            if iast.get("how") == "title":
                self.reject(case, "the item is another CourtListener docket")
                return
        if sm and sm.group(2):
            c["slug"] = sm.group(2)
        if item_did:
            iast["did"] = item_did
        if iast.get("verified") is True and item_did and not c.get("docket_id"):
            c["docket_id"] = item_did
        did = c.get("docket_id") or known_did or (item_did if iast.get("verified") is True else None)
        files = {}
        for f in meta.get("files") or []:
            if isinstance(f, dict) and cs.FILE_RE.match(str(f.get("name") or "")):
                files[f["name"]] = f
        done = list(iast.get("done") or [])
        prefix = ident + "."
        hints: dict[str, str] = {}
        # The RECAP docket.json: parties and attorneys, and the docket text of its entries.
        dj = next((n for n in sorted(files) if n.startswith(prefix) and n.endswith("docket.json")), None)
        if dj:
            size = _int(files[dj].get("size"))
            mtime = str(files[dj].get("mtime") or "")
            if (size is None or size <= JSON_MAX_BYTES) and (dj[len(prefix):] not in done or mtime != iast.get("json_mtime", "")):
                raw = ia.download(ident, dj, JSON_MAX_BYTES)
                if raw is not None:
                    try:
                        obj = json.loads(raw)
                    except (ValueError, TypeError):
                        obj = None
                    if isinstance(obj, dict):
                        if norm_cv(obj.get("docket_number")) != case:
                            if iast.get("how") == "title":
                                self.reject(case, "docket.json names another case")
                                return
                        else:
                            if iast.get("how") == "title":
                                self.verify(case)
                            if isinstance(obj.get("id"), int) and not c.get("docket_id"):
                                c["docket_id"] = obj["id"]
                            did = c.get("docket_id") or did
                            evs, texts = cp.structured_from_ia_docket(obj, case)
                            self.add(evs, docket_id=c.get("docket_id"))
                            for t in texts:
                                hints[t["doc"]] = t["text"]
                                self.add(cp.parse_docket_text(t["text"], case, t["doc"], t["date"], t.get("url") or ""),
                                         docket_id=c.get("docket_id"))
                            iast["json"] = self.today
                            iast["json_mtime"] = mtime
                            if dj[len(prefix):] not in done:
                                done.append(dj[len(prefix):])
        iast["done"] = done
        if iast.get("verified") is False:
            return
        # Filings: only while the case is missing counsel (or is in the pilot).
        info = self.inv.get(case) or {"closed": is_closed(self.ctx, case, self.st)}
        t = tier(case, info, self.summ.get(case), iast.get("pdf") or "", self.pilot, self.st, self.today)
        pdf_done = [x for x in done if x.endswith(".pdf")]
        if t > 7 and case not in self.pilot:
            return
        if len(pdf_done) >= PDFS_PER_CASE_TOTAL and not (info.get("counsel_event") and info["counsel_event"] > (iast.get("pdf") or "")):
            return
        rx = re.compile(rf"^{re.escape(prefix)}(\d+)\.(\d+)\.pdf$")
        cands = []
        read_store = set((c.get("cl") or {}).get("read") or [])
        for name, f in files.items():
            m = rx.match(name)
            if not m or name[len(prefix):] in done or f"{int(m.group(1))}.{int(m.group(2))}" in read_store:
                continue
            doc, att = str(int(m.group(1))), str(int(m.group(2)))
            size = _int(f.get("size"))
            if size is not None and size > PDF_MAX_BYTES:
                continue
            if att == "0" and (case, doc) in self.court_docs:
                continue
            if att != "0" and doc != "1":
                continue
            text = hints.get(doc, "")
            if att == "0" and text and COURT_DOC_TEXT.match(text):
                continue
            rank = 0 if (doc, att) == ("1", "0") else 1 if att == "0" and FILER_DOC_TEXT.match(text) else \
                2 if att == "0" else 3
            cands.append((rank, int(doc), int(att), name, doc, att))
        cands.sort()
        n = 0

        def cut() -> None:
            # The pass stopped (time, or the archive) before this listing's filings were read: the item stays due, so
            # the next pass lists it again and reads them, rather than waiting IA_RELIST_OPEN days.
            if listed_before:
                iast["listed"] = listed_before
            else:
                iast.pop("listed", None)
        for _, _, _, name, doc, att in cands:
            if n >= PDFS_PER_CASE or self.pdf_cases.get(case, 0) >= PDFS_PER_CASE or self.summary["pdfs"] >= pdf_cap:
                break
            if ia.stopped or self.time_left() <= PDF_TIME_MIN:
                cut()
                break
            data = self.fetch_pdf(ia, ident, name)
            if data is None:
                if ia.stopped:
                    cut()
                    break
                continue
            n += 1
            self.summary["pdfs"] += 1
            self.pdf_cases[case] = self.pdf_cases.get(case, 0) + 1
            self.st["counters"]["pdfs"] = int(self.st["counters"].get("pdfs", 0)) + 1
            done.append(name[len(prefix):])
            iast["done"] = done
            before = iast.get("pdf")
            iast["pdf"] = self.today
            # The attempt is on file before the PDF is parsed. The listing is written as not yet done, so a pass stopped
            # while parsing (killed for time or memory) leaves the item due and the next pass reads its other filings.
            was = iast.get("listed")
            cut()
            self.checkpoint()
            iast["listed"] = was
            pages = self.parse_pdf(data, name)
            if pages is None:                # no time left to read it: the file waits for the next pass
                done.remove(name[len(prefix):])
                iast["done"] = done
                if before:
                    iast["pdf"] = before
                else:
                    iast.pop("pdf", None)
                self.summary["pdfs"] -= 1
                self.pdf_cases[case] -= 1
                self.st["counters"]["pdfs"] = int(self.st["counters"].get("pdfs", 0)) - 1
                cut()
                return
            ok = stamp_check(pages, case)
            if ok is False:
                # Only a main document rejects a title match: an exhibit often copies a filing from another case (an
                # earlier removal of the same suit), and its text layer can lose the header naming this one.
                if iast.get("how") == "title" and att == "0":
                    self.reject(case, f"{name} is stamped for another case")
                    return
                continue
            if ok is True and iast.get("how") == "title":
                self.verify(case)
            if iast.get("how") == "title" and iast.get("verified") is not True:
                continue
            self.read_filing(case, pages, doc, att, ident, name, did, c.get("slug") or "")

    def fetch_pdf(self, ia: cs.IA, ident: str, name: str) -> bytes | None:
        """CourtListener's public copy first (the same file, no archive request), then the archive's."""
        data = None
        left = int(self.time_left()) - 5
        if left >= 5 and not getattr(self, "_storage_stopped", ""):
            try:
                data = self.ctx.fetch(f"{cs.CL_STORAGE}recap/{ident}/{name}", {"User-Agent": cs.UA}, min(120, left), PDF_MAX_BYTES)
            except Exception as e:  # noqa: BLE001 - any failure falls back to the archive
                self._store_refused(e)
                data = None
        if isinstance(data, (bytes, bytearray)):
            self._store_misses = 0
        if not isinstance(data, (bytes, bytearray)) or not bytes(data[:5]) == b"%PDF-" or len(data) > PDF_MAX_BYTES:
            data = ia.download(ident, name, PDF_MAX_BYTES)
            if data is not None and bytes(data[:5]) != b"%PDF-":
                data = None
        return bytes(data) if data is not None else None

    def parse_pdf(self, data: bytes, name: str) -> list[str] | None:
        """A PDF's page texts (counsel_sources.pdf_pages: a child process with a time and a memory limit, then OCR within
        the pass's OCR allowance). A PDF that cannot be read gives no pages; nothing it does stops the pass. None when
        the pass had no time left to read it (cs.NoTime): the caller puts the file back for a later pass."""
        reader = self.ctx.pdf_pages or cs.pdf_pages
        try:
            pages, used = reader(data, ocr=self.ocr_left > 0, ocr_pages=min(4, self.ocr_left), deadline=self.ctx.deadline)
        except cs.NoTime:
            self.notes.append(f"PDF {name} left for the next pass (no time to read it)")
            return None
        except Exception as e:  # noqa: BLE001 - one bad PDF never stops the pass
            self.notes.append(f"PDF {name} not read ({type(e).__name__})")
            pages, used = [], 0
        self.ocr_left -= used
        self.summary["ocr_pages"] += used
        self.st["counters"]["ocr_pages"] = int(self.st["counters"].get("ocr_pages", 0)) + used
        return [p if isinstance(p, str) else "" for p in pages or []]

    def checkpoint(self) -> None:
        """The records so far and the state, written now. Called before each PDF is parsed, with the file already marked
        as tried, so a pass stopped while parsing it (killed for time or memory) leaves the attempt on file and the next
        pass goes on to the next file."""
        self.merge()
        try:
            self.store.write()
            write_if_changed(self.ctx.data_dir / "counsel_state.json", dump_state(self.st))
        except OSError as e:
            self.ctx.log(f"  counsel: state not saved before a PDF ({type(e).__name__})")

    # -- 5b. filings in CourtListener's public store that the archive does not have
    def storage_queue(self) -> list[str]:
        out = [case for case, c in self.st["cases"].items()
               if (c.get("cl") or {}).get("files") and case in self.inv and (self.focus is None or case in self.focus)]
        return sorted(out, key=lambda case: self._order(case, (self.st["cases"][case].get("cl") or {}).get("store") or ""))

    def storage_work(self, pdf_cap: int) -> None:
        """Party filings CourtListener's search results showed it holds (`note_file`), read from its public store
        (storage.courtlistener.com: no token, no CourtListener call) when the archive's item does not list them: within
        the pass's PDF cap, at most PDFS_PER_CASE a case, and only while the case is missing counsel. A file is used
        only when its CM/ECF stamp names the case."""
        for case in self.storage_queue():
            if self.summary["pdfs"] >= pdf_cap or self.time_left() <= PDF_TIME_MIN or getattr(self, "_storage_stopped", ""):
                break
            self.storage_case(case, pdf_cap)
            self.merge()

    def storage_case(self, case: str, pdf_cap: int) -> None:
        """A case's noted store files, best first. A file is marked read (`read`) once it is downloaded, before it is
        parsed. A download that fails is tried again on a later day (`store_fails`: [failures, last day]), and given up
        (marked read) after STORE_FAILS; a download the pass's time cut short, or a file the pass had no time to parse,
        stays noted for the next pass. A case that has reached PDFS_PER_CASE_TOTAL filings keeps no noted files until
        its counsel changes (a later search result notes them again)."""
        c = case_state(self.st, case)
        clst = c["cl"]
        iast = c.get("ia") or {}
        read = list(clst.get("read") or [])
        done_ia = set(iast.get("done") or [])
        files = [f for f in clst.get("files") or [] if isinstance(f, list) and len(f) == 4
                 and f"{f[0]}.{f[1]}" not in read and f"{f[0]}.{f[1]}.pdf" not in done_ia]
        fails = {k: v for k, v in (clst.get("store_fails") or {}).items()
                 if isinstance(v, list) and len(v) == 2 and k in {f"{f[0]}.{f[1]}" for f in files}}

        def save() -> None:
            if files:
                clst["files"] = files
            else:
                clst.pop("files", None)
            if fails:
                clst["store_fails"] = fails
            else:
                clst.pop("store_fails", None)
        save()
        if not files:
            return
        info = self.inv.get(case) or {"closed": is_closed(self.ctx, case, self.st)}
        t = tier(case, info, self.summ.get(case), clst.get("store") or "", self.pilot, self.st, self.today)
        if t > 7 and case not in self.pilot:
            return                          # nothing missing: the files wait for a change
        pdf_total = len(read) + len([x for x in done_ia if x.endswith(".pdf")])
        newer_event = bool(info.get("counsel_event")) and info["counsel_event"] > (clst.get("store") or "")
        if pdf_total >= PDFS_PER_CASE_TOTAL and not newer_event:
            files.clear()                   # the case's filings are read as far as they will be
            fails.clear()
            save()
            return
        did = self._did(case)
        slug = c.get("slug") or ""
        for f in list(files):
            if self.pdf_cases.get(case, 0) >= PDFS_PER_CASE or self.summary["pdfs"] >= pdf_cap \
                    or self.time_left() <= PDF_TIME_MIN:
                break
            doc, att, path, _ = f
            key = f"{doc}.{att}"
            if (fails.get(key) or [0, ""])[1] == self.today:
                continue                    # failed today: tried again on a later day
            m = STORAGE_PATH_RE.match(str(path))
            if not m:
                files.remove(f)
                save()
                continue
            data, why = self.fetch_storage(path)
            if data is None:
                if why in ("time", "stopped"):
                    break
                n = int((fails.get(key) or [0, ""])[0]) + 1
                if why == "failed" and n < STORE_FAILS:
                    fails[key] = [n, self.today]
                else:                       # not a PDF, too large, or failed STORE_FAILS times: given up
                    files.remove(f)
                    fails.pop(key, None)
                    read.append(key)
                    clst["read"] = read
                save()
                continue
            files.remove(f)
            fails.pop(key, None)
            read.append(key)
            before = clst.get("store")
            clst["read"], clst["store"] = read, self.today
            save()
            self.summary["pdfs"] += 1
            self.pdf_cases[case] = self.pdf_cases.get(case, 0) + 1
            self.st["counters"]["storage_pdfs"] = int(self.st["counters"].get("storage_pdfs", 0)) + 1
            self.checkpoint()                # the attempt is on file before the PDF is parsed
            name = path.rsplit("/", 1)[-1]
            pages = self.parse_pdf(data, name)
            if pages is None:                # no time left to read it: the file waits for the next pass
                read.remove(key)
                clst["read"] = read
                if not read:
                    clst.pop("read", None)
                if before:
                    clst["store"] = before
                else:
                    clst.pop("store", None)
                files.insert(0, f)
                save()
                self.summary["pdfs"] -= 1
                self.pdf_cases[case] -= 1
                self.st["counters"]["storage_pdfs"] = int(self.st["counters"].get("storage_pdfs", 0)) - 1
                break
            if stamp_check(pages, case) is not True:
                continue
            self.read_filing(case, pages, doc, att, f"{cs.IA_PREFIX}{m.group(1)}", name, did, slug, arch=cs.CL_STORAGE + path)

    def fetch_storage(self, path: str) -> tuple[bytes | None, str]:
        """One file from CourtListener's public store, STORAGE_PACE seconds after the last; only this court's RECAP
        paths. The request carries the User-Agent only (the CourtListener token goes to its API alone). (data, "") or
        (None, why): "time" (no time left in the pass to wait for the pace), "failed" (the request failed: tried again
        on a later day), or "bad" (not a PDF, or too large)."""
        if not STORAGE_PATH_RE.match(str(path or "")):
            return None, "bad"
        if getattr(self, "_storage_stopped", ""):
            return None, "stopped"
        last = getattr(self, "_storage_last", None)
        if last is not None:
            wait = STORAGE_PACE - (self.ctx.clock() - last)
            if wait > 0:
                if self.time_left() - wait <= 10:
                    return None, "time"
                self.ctx.sleep(wait)
        self._storage_last = self.ctx.clock()
        left = int(self.time_left()) - 5
        if left < 5:
            return None, "time"
        try:
            data = self.ctx.fetch(cs.CL_STORAGE + path, {"User-Agent": cs.UA}, min(120, left), PDF_MAX_BYTES)
        except ValueError:                  # larger than allowed
            return None, "bad"
        except Exception as e:  # noqa: BLE001 - a file not fetched is tried again on a later day
            if self._store_refused(e):
                return None, "stopped"
            return None, "failed"
        self._store_misses = 0
        if not isinstance(data, (bytes, bytearray)) or bytes(data[:5]) != b"%PDF-" or len(data) > PDF_MAX_BYTES:
            return None, "bad"
        return bytes(data), ""

    def _store_refused(self, e: BaseException) -> bool:
        """Whether the store's answer stops it for the rest of the pass: HTTP 429 or a server error, or a third request
        in a row that did not come back (a timeout, a dropped connection). Noted once for the run."""
        code = getattr(e, "code", None)
        self._store_misses = getattr(self, "_store_misses", 0) + (0 if isinstance(code, int) and code < 500 else 1)
        why = f"HTTP {code}" if code == 429 or (isinstance(code, int) and code >= 500) else \
            ("three requests in a row failed" if self._store_misses >= 3 else "")
        if why:
            self._storage_stopped = why
            self.notes.append(f"CourtListener's file store stopped for the pass ({why})")
        return bool(why)

    def read_filing(self, case, pages, doc, att, ident, name, did, slug, arch: str | None = None) -> None:
        if not pages:
            return
        stamp = next((s for p in pages for s in cp.cmecf_stamps(p) if s["case"] == case), None)
        date = stamp["filed"] if stamp else ""
        info = cp.classify_document(pages[0])
        if info["court_paper"]:
            return
        c = case_state(self.st, case)
        holder = c["ia"] if isinstance(c.get("ia"), dict) and c["ia"].get("id") else c.setdefault("cl", {})
        if (doc, att) == ("1", "0"):
            holder["doc1"] = info["kind"]
        doc1 = (c.get("ia") or {}).get("doc1") or (c.get("cl") or {}).get("doc1") or ""
        arch = arch or cs.archive_url(ident, name)
        url = entry_url(did, doc, att, slug) if did else arch
        first = (pages[0] or "")[:3000]
        if info["kind"] == "civil_cover_sheet" or re.search(r"(?i)civil\s+cover\s+sheet|\bJS\s*-?\s*44\b", first):
            side = {"complaint": "plaintiff", "amended_complaint": "plaintiff",
                    "notice_of_removal": "defendant"}.get(doc1, "")
            evs = cp.parse_cover_sheet("\n".join(pages), case, doc, date, url, side=side)
        elif att != "0":
            if not (info["state_court"] or info["kind"] == "state_petition"):
                return
            evs = cp.parse_signature_text(pages, case, doc, date, url, kind=info["kind"], attachment=int(att),
                                          parties=self.known(case))
            for ev in evs:
                ev["confidence"] = "low"
        else:
            evs = cp.parse_signature_text(pages, case, doc, date, url, kind=info["kind"], attachment=0,
                                          parties=self.known(case))
        if att != "0" and doc1 == "notice_of_removal" and info["kind"] != "civil_cover_sheet":
            for ev in evs:
                ev["confidence"] = "low"
        for ev in evs:
            ev["archive_url"] = arch
        self.add(evs, docket_id=did)

    # -- 6. files
    def finish(self) -> None:
        self.merge()
        settle(self.store, self.inv, self.st, self.today, self.ctx.dockets)
        self.summ = case_summaries(self.store)
        self.store.write()
        write_index(self.ctx.data_dir, self.store, self.ctx.now)
        write_coverage(self.ctx.data_dir, self.store, self.inv, self.st, self.ctx, self.summary)
        if self.ia_map is not None:
            write_if_changed(self.ctx.data_dir / "counsel_ia.json", dump_ia_map(self.ia_map))
        write_if_changed(self.ctx.data_dir / "counsel_state.json", dump_state(self.st))
        self.summary["records"] = sum(len(v) for v in self.store.records.values())


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def stamp_check(pages, case: str):
    """True when a CM/ECF stamp on the pages names the case; False when stamps were read and none names it; None when
    no stamp was read (an image-only PDF without OCR)."""
    stamps = [s for p in pages or [] for s in cp.cmecf_stamps(p)]
    if not stamps:
        return None
    return any(s["case"] == case for s in stamps)


def title_norm(title: str) -> str:
    """'Sierra Club v. Bradford et al' -> 'sierra club v bradford'; entity words and 'et al' dropped on both sides, HTML
    entities ('Henry&#039;s', as some docket titles carry them) read as the characters they stand for, and 'United States
    of America' written 'United States', as CourtListener's case names write it."""
    t = cp._ascii(cp.clean(html.unescape(str(title or "")))).lower()
    t = cp.EMAIL_RE.sub(" ", t)
    t = cp.PHONE_RE.sub(" ", t)
    t = re.sub(r"\bet\s+al\b\.?", " ", t).replace("&", " and ")
    sides = re.split(r"\s+vs?\.?\s+", t, maxsplit=1)
    out = []
    for s in sides:
        s = re.sub(r"(?<=\w)\.(?=\w)", "", s).replace("'", "").replace("’", "")
        toks = [x for x in re.findall(r"[a-z0-9]+", s) if x not in cp.ENTITY_WORDS and x != "the"]
        out.append(" ".join(toks))
    return _title_alias(" v ".join(x for x in out if x) if len(out) > 1 and all(out) else (out[0] if out else ""))


def _title_alias(tn: str) -> str:
    """A normalized title with 'united states of america' as 'united states' (also applied to item titles on file)."""
    return USA_RE.sub("united states", tn)


def title_ok(tn: str) -> bool:
    """A normalized title distinctive enough to match on: three words besides 'v', or two of four letters or more
    ('guidry v walmart', not 'doe v roe'). Checked on the pilot's data (Dec. 2026): each of the 596 cases matched by
    docket id, matched by title instead between the other anchors, found its own item in 402 three-word and 119
    two-word cases, and another case's item in none."""
    words = [w for w in tn.split() if w != "v"]
    return len(words) >= 3 or (len(words) == 2 and min(len(w) for w in words) >= SHORT_WORD)


def _dropped_prefix(piece: str) -> bool:
    """Whether a cut-off last word could be the start of a word title_norm drops ('e' of 'et al', 'l' of 'L.L.C.')."""
    return any(w.startswith(piece) for w in (*cp.ENTITY_WORDS, "the", "et", "al"))


def cut_head(tn: str) -> tuple[str, str] | None:
    """A cut title's whole words and its last, perhaps partial, word; None when the whole words are fewer than
    CUT_MIN characters or not distinctive enough to match on (title_ok)."""
    head, _, last = tn.rpartition(" ")
    if len(head) < CUT_MIN or not title_ok(head) or not last:
        return None
    return head, last


def cut_fits(full: str, head: str, last: str) -> bool:
    """Whether an archive title can be the whole of a cut title: it starts with the cut title's whole words, and the next
    word starts with the cut-off piece, unless that piece could begin a word the normalized title drops."""
    if full == head:
        return _dropped_prefix(last)
    if not full.startswith(head + " "):
        return False
    return full[len(head) + 1:].split(" ", 1)[0].startswith(last) or _dropped_prefix(last)


def _candidate(row: list, lo: int, hi: int, rejected: set, did) -> bool:
    """An item inside the window, not already rejected for the case, and not another CourtListener docket than the
    case's own."""
    pid, other = row[0], row[1]
    return lo < pid < hi and f"{cs.IA_PREFIX}{pid}" not in rejected and not (did and other and other != did)


class TitleIndex:
    """The archive's items by normalized title: exact titles, and the titles a cut title can be the beginning of."""

    def __init__(self, items: dict):
        self.by_title: dict[str, list[int]] = {}
        for pid, row in items.items():
            if row[2]:
                self.by_title.setdefault(row[2], []).append(pid)
        self.titles = sorted(self.by_title)

    def exact(self, tn: str) -> list[int]:
        return self.by_title.get(tn, [])

    def completing(self, head: str, last: str) -> list[str]:
        out = []
        i = bisect.bisect_left(self.titles, head)
        while i < len(self.titles) and self.titles[i].startswith(head):
            if cut_fits(self.titles[i], head, last):
                out.append(self.titles[i])
            i += 1
        return out


# ---------------------------------------------------------------- site index and coverage
def methods_of(rec: dict) -> int:
    bits = 0
    for s in rec["sources"]:
        bits |= METHOD_BITS.get(s["source_type"], 0)
    return bits


def best_url(rec: dict) -> str:
    order = ["docket_text", "courtlistener_parties", "ia_docket_json", "document_signature", "civil_cover_sheet",
             "opinion_text", "contribution", "mdl_page", "case_report", "westlaw_docket"]
    srcs = sorted((s for s in rec["sources"] if s.get("url") or s.get("archive_url")),
                  key=lambda s: (-CONF_RANK.get(s["confidence"], 0),
                                 order.index(s["source_type"]) if s["source_type"] in order else 99,
                                 _desc(s["date"] or "")))
    if not srcs:
        return ""
    return srcs[0].get("url") or srcs[0].get("archive_url") or ""


def name_variant_key(r: dict) -> str:
    """The spelling of a record's attorney that counsel_index.json keys people by: the normalized name with its
    generation ('lawrence j centola iii' and 'lawrence j centola' with 'jr' are two people, 'lawrence j centola' with
    no suffix a third spelling)."""
    if not r.get("attorney_name"):
        return ""
    suffix = _suffix(r["attorney_name"])
    return r["attorney_normalized"] + (" " + suffix if suffix else "")


@functools.lru_cache(maxsize=200000)
def _suffix(name: str) -> str:
    return cp.name_suffix(name)


@functools.lru_cache(maxsize=200000)
def _name_link(a: str, b: str) -> str:
    return cp.name_link(a, b)


def _bar_key(bar) -> str:
    """'06332' and '6332' are one bar roll number."""
    return str(bar or "").strip().lstrip("0")


def people_keys(recs: list[dict]) -> dict[str, str]:
    """Each spelling of an attorney (name_variant_key) to the key of its person. Spellings with the same surname are
    one person when every pair agrees (cp.name_link) and their bar numbers do not differ, and a spelling that fits two
    people stays apart; a spelling joins a person when it is the same name as one of the person's spellings or other
    evidence ties it to one of them. Two spellings with the same first and last name and agreeing middle names ('Ryan Seidemann',
    'Ryan Michael Seidemann') are one person on the names alone. An initial or a short form of the given name, or a
    leading initial dropped ('E. Madison Barton', 'Alex Saunders', 'J. Megan Daily'), joins a fuller spelling only with
    other evidence of the same person: the same bar number, a firm in common, or a case in common read from different
    sources (one source, a document or a list, naming both spellings in one case names two people). A spelling that fits
    two people goes to the one with its bar number. The key is the fullest spelling's."""
    groups: dict[str, dict[str, dict]] = {}
    for r in recs:
        if not r["attorney_name"]:
            continue
        toks = r["attorney_normalized"].split()
        if not toks:
            continue
        vk = name_variant_key(r)
        v = groups.setdefault(toks[-1], {}).setdefault(vk, {"name": r["attorney_name"], "bars": set(), "firms": set(),
                                                            "cases": {}})
        if _tokens(r["attorney_name"]) > _tokens(v["name"]):
            v["name"] = r["attorney_name"]
        if r["bar_number"]:
            v["bars"].add(_bar_key(r["bar_number"]))
        for f in [r.get("firm_name")] + [x.get("name") for x in r.get("firms") or []]:
            n = cp.norm_firm(f) if f else ""
            if n:
                v["firms"].add(n)
        v["cases"].setdefault(r["case_number"], set()).update((s["source_type"], _url_key(s.get("url") or ""),
                                                              s["document_number"]) for s in r["sources"])

    def evidence(a: dict, b: dict) -> bool:
        if a["bars"] & b["bars"] or a["firms"] & b["firms"]:
            return True
        return any(not (a["cases"][c] & b["cases"][c]) for c in a["cases"].keys() & b["cases"].keys())

    def fullness(vk: str) -> tuple:
        # Fuller spellings first, and a given name before its short form, so 'David Lanser' joins 'David Joseph Lanser'
        # before 'Dave Lanser' is placed.
        toks = vk.split()
        return (-len(toks), sum(1 for t in toks if len(t) == 1), 1 if toks[0] in cp.NICKNAME_FORMS else 0, vk)
    out: dict[str, str] = {}
    for variants in groups.values():
        clusters: list[dict] = []
        for vk in sorted(variants, key=fullness):
            v = variants[vk]
            fits = []
            for c in clusters:
                if c["bars"] and v["bars"] and not (c["bars"] & v["bars"]):
                    continue
                links = [_name_link(variants[m]["name"], v["name"]) for m in c["members"]]
                if not all(links):
                    continue
                if "same" not in links and not any(evidence(variants[m], v) for m in c["members"]):
                    continue
                fits.append(c)
            if len(fits) > 1 and v["bars"]:              # the bar number tells which of two people it is
                fits = [c for c in fits if c["bars"] & v["bars"]] or fits
            if len(fits) == 1:
                fits[0]["members"].append(vk)
                fits[0]["bars"] |= v["bars"]
            else:
                clusters.append({"members": [vk], "bars": set(v["bars"])})
        for c in clusters:
            for m in c["members"]:
                out[m] = c["members"][0]
    return out


def assign_person_keys(store: Store) -> dict[str, str]:
    """Each record's `person_key`: the key counsel_index.json lists the attorney under (people_keys over the published
    records). An unpublished record whose name is no published variant keeps its own normalized name; a pro se record
    has none."""
    pkey_of = people_keys([r for r in store.all() if r["published"]])
    for r in store.all():
        r["person_key"] = pkey_of.get(name_variant_key(r), name_variant_key(r)) if r["attorney_name"] else ""
    return pkey_of


FIRM_PREFIX_MIN = 3     # words a firm key needs before a longer key that continues it is taken as the same firm


def _continues(short: list[str], long_: list[str]) -> bool:
    """`long_` continues `short`: every word of `short` begins `long_` ('gordon arata montgomery barnett' and
    'gordon arata montgomery barnett mccollam duplantis eagan'), the last one possibly cut ('... duplantis ea')."""
    if len(short) < FIRM_PREFIX_MIN or len(long_) < len(short) or short == long_:
        return False
    if long_[: len(short)] == short:
        return True
    return long_[: len(short) - 1] == short[:-1] and long_[len(short) - 1].startswith(short[-1])


def firm_groups(firms) -> dict[str, str]:
    """Firm keys that name the same firm as a longer key: a name cut at a line's end ('Gordon, Arata, Montgomery,
    Barnett, McCollam, Duplantis & Ea') or the firm's name before partners were added ('Robichaux, Mize, Wadsack &
    Richardson' and '..., Richardson & Watson'), each to the longest key that continues it. A key that two different
    longer keys continue ('City of New Orleans') stays apart."""
    keys = sorted(firms)
    split = {k: k.split() for k in keys}
    out: dict[str, str] = {}
    for k in keys:
        longer = [l for l in keys if _continues(split[k], split[l])]
        if not longer:
            continue
        top = max(longer, key=lambda l: (len(split[l]), l))
        if all(l == top or _continues(split[l], split[top]) for l in longer):
            out[k] = top
    return out


def build_index(store: Store, now: dt.datetime) -> dict:
    people: dict[str, dict] = {}
    firms: dict[str, dict] = {}
    rows = []
    pro_se = set()
    pubs = [r for r in store.all() if r["published"]]
    pkey_of = assign_person_keys(store)
    for r in pubs:
        if not r["attorney_name"]:
            pro_se.add(r["case_number"])
            continue
        p = people.setdefault(pkey_of[name_variant_key(r)], {"names": {}, "bars": {}})
        p["names"][r["attorney_name"]] = p["names"].get(r["attorney_name"], 0) + 1
        if r["bar_number"]:
            p["bars"][r["bar_number"]] = p["bars"].get(r["bar_number"], 0) + 1
        if r["firm_name"]:
            n = cp.norm_firm(r["firm_name"])
            if n:
                f = firms.setdefault(n, {})
                f[r["firm_name"]] = f.get(r["firm_name"], 0) + 1

    def top(d: dict) -> str:
        return sorted(d.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))[0][0]

    def top_name(d: dict) -> str:
        # The fullest spelling: most words, then fewest initials ('Thomas Massa Discon' over 'Thomas M. Discon'), then
        # a generation stated, then the most often seen.
        return sorted(d.items(), key=lambda kv: (-_tokens(kv[0]), _initials(kv[0]), 0 if _suffix(kv[0]) else 1, -kv[1],
                                                 -len(kv[0]), kv[0]))[0][0]
    pkeys = sorted(people, key=lambda k: (top_name(people[k]["names"]).lower(), k))
    pidx = {k: i for i, k in enumerate(pkeys)}
    fcanon = firm_groups(firms)
    for k, c in fcanon.items():             # a name cut short, or the firm's earlier shorter name, joins the full name
        for name, n in firms.pop(k).items():
            firms[c][name] = firms[c].get(name, 0) + n
    fkeys = sorted(firms, key=lambda k: (top(firms[k]).lower(), k))
    fidx = {k: i for i, k in enumerate(fkeys)}
    for r in sorted(pubs, key=rec_sort_key):
        if not r["attorney_name"]:
            continue
        fn = cp.norm_firm(r["firm_name"]) if r["firm_name"] else ""
        fn = fcanon.get(fn, fn)
        rows.append([r["case_number"], pidx[pkey_of[name_variant_key(r)]], fidx.get(fn, -1), r["represented_party"],
                     r["party_type"], SIDE_CODES.get(r["side"], "u"), STATUS_CODES.get(r["status"], "U"),
                     CONF_CODES.get(r["confidence"], "M"), r["first_observed_date"] or "", r["last_observed_date"] or "",
                     methods_of(r), best_url(r)])
    return {"v": 1, "updated": now.isoformat(timespec="minutes"),
            "people": [[top_name(people[k]["names"]), k, top(people[k]["bars"]) if people[k]["bars"] else None] for k in pkeys],
            "firms": [[top(firms[k]), k] for k in fkeys],
            "rows": rows, "pro_se": sorted(pro_se), "codes": CODES}


def dump_index(idx: dict) -> str:
    head = {k: idx[k] for k in ("v", "updated")}
    parts = [json_line(head)[:-1] + ","]
    for k in ("people", "firms", "rows"):
        vals = idx[k]
        parts.append(json.dumps(k) + ":[" + ("\n" if vals else "") + ",\n".join(json_line(v) for v in vals)
                     + ("\n" if vals else "") + "],")
    parts.append('"pro_se":' + json_line(idx["pro_se"]) + ",")
    if idx.get("info"):
        parts.append('"info":{' + ",\n".join(json.dumps(k) + ":" + json_line(v) for k, v in idx["info"].items()) + "},")
    parts.append('"codes":' + json_line(idx["codes"]) + "}")
    return "\n".join(parts) + "\n"


def _same_but_updated(path: Path, obj: dict) -> bool:
    old = _load_json(path, None)
    if not isinstance(old, dict):
        return False
    a = {k: v for k, v in old.items() if k != "updated"}
    b = json.loads(json.dumps({k: v for k, v in obj.items() if k != "updated"}))
    return a == b


def case_info(data_dir: Path) -> dict:
    """Judge code, title, filing date (ISO, else blank), and Westlaw's practice area for cases a Westlaw list names, for cases the site's other
    data does not place."""
    obj = _load_json(Path(data_dir) / WESTLAW_FILE, {})
    out = {}
    for case, e in ((obj.get("lists") if isinstance(obj, dict) else None) or {}).items():
        c = norm_cv(case)
        if c and isinstance(e, dict) and (e.get("judge") or e.get("title") or e.get("topics")):
            filed = str(e.get("filed") or "")
            out[c] = [str(e.get("judge") or ""), _private(str(e.get("title") or ""))[:200],
                      filed if re.fullmatch(r"\d{4}-\d{2}-\d{2}", filed) else "", str(e.get("topics") or "")[:120]]
    return dict(sorted(out.items()))


def write_index(data_dir: Path, store: Store, now: dt.datetime) -> bool:
    idx = build_index(store, now)
    idx["info"] = case_info(data_dir)
    path = Path(data_dir) / "counsel_index.json"
    if _same_but_updated(path, idx):
        return False
    return write_if_changed(path, dump_index(idx))


def sources_checked(case: str, st: dict, dockets: dict | None, sweeps_done: bool, year: int) -> bool:
    """True when every source that applies to the case has looked at it: the docket-text sweeps (cases numbered 2022 and
    later: every sweep finished, or the case seen in a search result), CourtListener's party list (when it lists
    attorneys for a known docket: read), the archive's item (when one is matched: listed), and the party filings
    CourtListener's store holds (none waiting to be read). A party list left alone after CL_CASE_FAILS failed reads,
    and store files beyond the case's PDFS_PER_CASE_TOTAL filings, will not be read: they leave nothing waiting."""
    c = st["cases"].get(case) or {}
    clst = c.get("cl") or {}
    row = (dockets or {}).get(case) or {}
    if tracked(case, year) and not (sweeps_done or clst.get("dt")):
        return False
    did = c.get("docket_id") or row.get("docket_id")
    listed = clst.get("attorneys_listed")
    if listed is None:
        listed = len(row.get("attorneys") or [])
    if did and listed and not clst.get("parties") and int(clst.get("fails") or 0) < CL_CASE_FAILS:
        return False
    iast = c.get("ia") or {}
    if iast.get("id") and iast.get("verified") is not False and not iast.get("listed"):
        return False
    read = len(clst.get("read") or []) + len([x for x in iast.get("done") or [] if str(x).endswith(".pdf")])
    return not clst.get("files") or read >= PDFS_PER_CASE_TOTAL


def coverage(store: Store, inv: dict, st: dict, runs: list | None = None, now: dt.datetime | None = None,
             this_pass: int = 0, dockets: dict | None = None) -> dict:
    """Counts of cases (and relationships) by what is known of their counsel, for tracked cases (numbered 2022 through
    this year) and for every civil case on file. Each case is in one of four groups: with an attorney published
    (`with_attorney`), with only parties representing themselves (`pro_se_only`), checked by every source that applies
    with nothing published (`no_information`), and not yet checked (`awaiting`); the four add up to `total`."""
    now = now or dt.datetime.now(CENTRAL)
    year = now.year
    # Every case on file, and every case a published counsel record names (cases known only from a Westlaw list or a
    # news report), so the counts agree with counsel_index.json.
    universe = sorted(set(inv) | {c for c, recs in store.records.items()
                                  if norm_cv(c) == c and any(r["published"] for r in recs)}, key=case_order)
    groups = {"tracked": [c for c in universe if tracked(c, year)], "all": universe}
    sweeps_done = all((st["sweeps"].get(n) or {}).get("finished") for n, _ in SWEEPS)
    out: dict[str, Any] = {"v": 1, "updated": now.isoformat(timespec="minutes")}
    for gname, cases in groups.items():
        g = {"total": len(cases), "with_attorney": 0, "with_plaintiff_counsel": 0, "with_defense_counsel": 0,
             "with_both": 0, "with_firm": 0, "pro_se_cases": 0, "by_method": {m: 0 for m in METHOD_BITS},
             "only_method": {m: {"relationships": 0, "cases": 0} for m in METHOD_BITS}, "structured_cases": 0,
             "docket_text_cases": 0, "signature_cases": 0, "supplemental_cases": 0, "pro_se_only": 0, "no_information": 0,
             "awaiting": 0,
             "relationships": 0, "relationships_low": 0}
        for case in cases:
            recs = store.records.get(case, [])
            pubs = [r for r in recs if r["published"]]
            atts = [r for r in pubs if r["attorney_name"]]
            g["relationships"] += len(atts)
            g["relationships_low"] += len([r for r in recs if not r["published"]])
            sides = {r["side"] for r in atts}
            if atts:
                g["with_attorney"] += 1
            if "plaintiff" in sides:
                g["with_plaintiff_counsel"] += 1
            if "defendant" in sides:
                g["with_defense_counsel"] += 1
            if {"plaintiff", "defendant"} <= sides:
                g["with_both"] += 1
            if any(r["firm_name"] for r in atts):
                g["with_firm"] += 1
            if any(not r["attorney_name"] for r in pubs):
                g["pro_se_cases"] += 1
            # Methods count the cases in which they name counsel (a pro se party is counted under pro_se_cases), so a
            # method's count never exceeds with_attorney, the figure the site divides it by.
            types = set()
            for r in atts:
                rt = {s["source_type"] for s in r["sources"] if s["source_type"] in METHOD_BITS}
                types |= rt
                if len(rt) == 1:
                    g["only_method"][next(iter(rt))]["relationships"] += 1
            for m in types:
                g["by_method"][m] += 1
            if len(types) == 1:
                g["only_method"][next(iter(types))]["cases"] += 1
            if types & set(STRUCTURED):
                g["structured_cases"] += 1
            if "docket_text" in types:
                g["docket_text_cases"] += 1
            if types & set(SIGNATURE):
                g["signature_cases"] += 1
            if types & set(SUPPLEMENTAL):
                g["supplemental_cases"] += 1
            if pubs and not atts:
                g["pro_se_only"] += 1
            elif not pubs:
                g["no_information" if sources_checked(case, st, dockets, sweeps_done, year) else "awaiting"] += 1
        out[gname] = g
    out["sweeps"] = {n: {k: (st["sweeps"].get(n) or {}).get(k) for k in ("pages", "started", "finished")}
                     | {"in_progress": bool((st["sweeps"].get(n) or {}).get("next"))}
                     for n in ["recent"] + [n for n, _ in SWEEPS]}
    out["sweeps"]["recent"]["last_recent"] = (st["sweeps"].get("recent") or {}).get("last_recent")
    ia_cases = [c.get("ia") or {} for c in st["cases"].values() if (c.get("ia") or {}).get("id")]
    out["ia"] = {"mapped": len([x for x in ia_cases if x.get("verified") is not False]),
                 "verified": len([x for x in ia_cases if x.get("verified") is True]),
                 "rejected": len([x for x in ia_cases if x.get("verified") is False]),
                 "listed": len([x for x in ia_cases if x.get("listed")]),
                 "docket_json": len([x for x in ia_cases if x.get("json")]),
                 "pdfs_read": int(st["counters"].get("pdfs", 0)), "storage_pdfs": int(st["counters"].get("storage_pdfs", 0)),
                 "ocr_pages": int(st["counters"].get("ocr_pages", 0)),
                 "full_list": st["ia_refresh"].get("full"), "new_items": st["ia_refresh"].get("recent")}
    out["opinion_texts_read"] = int(st["counters"].get("opinion_texts_read", 0))
    out["cl_calls_24h"] = daily_calls(runs or [], now) + int(this_pass or 0)
    return out


def write_coverage(data_dir: Path, store: Store, inv: dict, st: dict, ctx: Context, summary: dict) -> bool:
    runs = _load_json(Path(data_dir) / "runs.json", [])
    cov = coverage(store, inv, st, runs if isinstance(runs, list) else [], ctx.now, summary.get("cl_calls", 0), ctx.dockets)
    path = Path(data_dir) / "counsel_coverage.json"
    if _same_but_updated(path, cov):
        return False
    return write_if_changed(path, json.dumps(cov, ensure_ascii=False, indent=1) + "\n")


# ---------------------------------------------------------------- the pass
def run_pass(ctx: Context) -> dict:
    """One pass: free sources, then CourtListener within its budget, then the archive within its request cap; then
    the records, index, coverage, state, and item map are written where they changed. Each step is wrapped, so one
    failure does not stop the rest. Returns {"cl_calls", "ia_requests", "pdfs", "ocr_pages", "evidence", "records",
    "new_records", "notes"}."""
    p = Pass(ctx)
    if p.store.broken:
        # A shard that could not be read is left as it is, and so is everything else: a pass on part of the store would
        # publish an index without that shard's records and move the state past evidence it could not write.
        msg = f"Counsel pass skipped: {', '.join(sorted(p.store.broken))}.json in data/counsel could not be read"
        ctx.note.append(msg)
        ctx.log(msg)
        return p.summary
    try:
        note_new_cases(p.st, p.inv, p.today)
    except Exception as e:  # noqa: BLE001
        p.notes.append(f"Counsel inventory failed ({type(e).__name__})")
    p.summ = case_summaries(p.store)
    steps = [("docket text", p.docket_texts), ("opinion text", p.opinion_text), ("contributions", p.contributions),
             ("case reports", p.case_reports), ("Westlaw dockets", p.westlaw),
             ("CourtListener", p.cl_work), ("Internet Archive", p.ia_work)]
    try:
        for name, fn in steps:
            if p.time_left() <= 0 and name in ("CourtListener", "Internet Archive"):
                continue
            try:
                fn()
                p.merge()
            except Exception as e:  # noqa: BLE001 - one source's failure never stops the others
                p.notes.append(f"Counsel {name} failed ({type(e).__name__}: {str(e)[:100]})")
                p.evidence = [ev for ev in p.evidence if isinstance(ev, dict)]
    finally:
        try:
            p.finish()
        except Exception as e:  # noqa: BLE001
            p.notes.append(f"Counsel files not written ({type(e).__name__}: {str(e)[:100]})")
    s = p.summary
    line = (f"Counsel: {s['evidence']} evidence rows, {s['new_records']} new relationships"
            + (f"; CourtListener {s['cl_calls']} calls" if s["cl_calls"] else "")
            + (f"; Internet Archive {s['ia_requests']} requests" if s["ia_requests"] else "")
            + (f", {s['pdfs']} PDFs" if s["pdfs"] else "") + (f" ({s['ocr_pages']} OCR pages)" if s["ocr_pages"] else ""))
    if s["evidence"] or s["cl_calls"] or s["ia_requests"]:
        ctx.note.append(line)
    ctx.note.extend(p.notes)
    ctx.log(line)
    return s


# ---------------------------------------------------------------- rebuild, stats, and the pilot
def _load_rows(path: Path) -> list:
    obj = _load_json(path, [])
    return obj if isinstance(obj, list) else []


def offline_context(data_dir: Path = DATA, text_dir: Path | None = TEXTS, **kw) -> Context:
    data_dir = Path(data_dir)
    dockets = {r["case"]: r for r in _load_rows(data_dir / "dockets.json") if isinstance(r, dict) and r.get("case")}
    return Context(data_dir=data_dir, text_dir=text_dir, cl=None, ia_max=0, dockets=dockets,
                   orders=_load_rows(data_dir / "orders.json"), opinions=_load_rows(data_dir / "opinions.json"),
                   motions=_load_rows(data_dir / "motions.json"), feed=_load_rows(data_dir / "feed.json"), **kw)


def rebuild(data_dir: Path = DATA, now: dt.datetime | None = None) -> dict:
    """Recompute every record (merging, folding, statuses), the index, and the coverage from the stored records and
    state. No network."""
    ctx = offline_context(data_dir, None, **({"now": now, "today": now.astimezone(CENTRAL).date().isoformat()} if now else {}))
    store = Store(ctx.data_dir)
    st = load_state(ctx.data_dir)
    inv = inventory(ctx)
    apply_learned(inv, st)
    prune_contributions(store, {it["cid"] for it in verified_contributions(ctx.data_dir)})
    settle(store, inv, st, ctx.today, ctx.dockets)
    written = store.write()
    write_index(ctx.data_dir, store, ctx.now)
    write_coverage(ctx.data_dir, store, inv, st, ctx, {"cl_calls": 0})
    return {"records": sum(len(v) for v in store.records.values()), "shards_written": written}


def stats(data_dir: Path = DATA) -> dict:
    ctx = offline_context(data_dir, None)
    store = Store(ctx.data_dir)
    runs = _load_rows(Path(data_dir) / "runs.json")
    st = load_state(ctx.data_dir)
    inv = inventory(ctx)
    apply_learned(inv, st)
    return coverage(store, inv, st, runs, ctx.now, 0, ctx.dockets)


def ia_matches(data_dir: Path = DATA) -> dict[str, str]:
    """Each case with an archive item on file and how it was matched ('docket_id' or 'title'), rejected ones left out."""
    st = load_state(data_dir)
    return {case: (c.get("ia") or {}).get("how") for case, c in st["cases"].items()
            if (c.get("ia") or {}).get("id") and (c.get("ia") or {}).get("verified") is not False}


def pilot_run(cases: list[str], data_dir: Path = DATA, deadline: float | None = None, fetch=None) -> dict:
    """The free methods for the pilot's cases now: opinion text and the archive (no CourtListener calls)."""
    ctx = offline_context(data_dir, TEXTS, focus=list(cases), fetch=fetch,
                          deadline=deadline or time.monotonic() + 3600)
    ctx.ia_max = _env_int(dict(os.environ), "COUNSEL_IA_REQUESTS", 600)
    ctx.env = {**dict(os.environ), "COUNSEL_PDFS": os.environ.get("COUNSEL_PDFS", "300")}
    res = run_pass(ctx)
    return {"at": ctx.now.isoformat(timespec="minutes"), **{k: v for k, v in res.items() if k != "notes"},
            "notes": list(res.get("notes") or [])}


def pilot_report(cases: list[str], data_dir: Path = DATA) -> dict:
    """For the pilot's cases: each method's cases and relationships (published), the cases and relationships it alone
    supports, and the cases each pair of methods both reach."""
    store = Store(data_dir)
    cases = [norm_cv(c) for c in cases if norm_cv(c)]
    per = {m: {"cases": set(), "relationships": 0, "only_cases": set(), "only_relationships": 0} for m in METHOD_BITS}
    with_any = set()
    for case in cases:
        types_case = set()
        for r in store.records.get(case, []):
            if not r["published"]:
                continue
            with_any.add(case)
            rt = {s["source_type"] for s in r["sources"] if s["source_type"] in METHOD_BITS}
            types_case |= rt
            for m in rt:
                per[m]["cases"].add(case)
                per[m]["relationships"] += 1
            if len(rt) == 1:
                per[next(iter(rt))]["only_relationships"] += 1
        if len(types_case) == 1:
            per[next(iter(types_case))]["only_cases"].add(case)
    overlap = {}
    names = list(METHOD_BITS)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            n = len(per[a]["cases"] & per[b]["cases"])
            if n:
                overlap[f"{a}+{b}"] = n
    return {"cases": len(cases), "with_counsel": len(with_any),
            "methods": {m: {"cases": len(v["cases"]), "relationships": v["relationships"],
                            "only_cases": len(v["only_cases"]), "only_relationships": v["only_relationships"]}
                        for m, v in per.items()},
            "overlap": overlap}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Counsel of record: rebuild the records and index, or print coverage.")
    ap.add_argument("--rebuild", action="store_true", help="recompute records, index, and coverage (no network)")
    ap.add_argument("--stats", action="store_true", help="print the coverage figures")
    ap.add_argument("--data-dir", default=str(DATA))
    args = ap.parse_args(argv)
    data_dir = Path(args.data_dir)
    if args.rebuild:
        print(json.dumps(rebuild(data_dir)))
    if args.stats or not args.rebuild:
        cov = stats(data_dir)
        t = cov["tracked"]
        print(f"Tracked cases (filed since 2022): {t['total']}; counsel identified in {t['with_attorney']}; "
              f"both sides in {t['with_both']}; pro se in {t['pro_se_cases']}; no information in {t['no_information']}")
        print(json.dumps(cov, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
