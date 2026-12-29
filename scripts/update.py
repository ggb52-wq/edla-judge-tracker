#!/usr/bin/env python3
"""Append new E.D. La. civil orders and written opinions to the tracker's data files.

Sources
  1. EDLA CM/ECF public RSS feed (every docket entry, last ~130 entries, no judge names).
  2. CourtListener REST API v4 (RECAP dockets built from the same feed, with the
     assigned judge, full event type, and the "free on PACER" flag that marks the
     entries PACER lists on its Written Opinions Report).

Run by .github/workflows/update.yml. Needs the COURTLISTENER_TOKEN environment
variable (a free CourtListener API key). Without it, only unambiguous RSS orders
for cases already in the data are added.

Everything read from the feed or the API is treated as data. Titles and event
text are stored as plain strings and never interpreted.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

import govinfo
import court_info
import hearings
import import_written_opinions
import magistrates
import motion_rulings
import opinion_text
import pending as pending_cases
import procedure
import court_cites
import readability
import split_candidates
import scorecard
import search_index
import citations
import cl_bulk
import counsel
import counsel_appellate
import counsel_mdl
import trade_secrets
import trials
from outcome_text import classify, motion_doc

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CENTRAL = ZoneInfo("America/Chicago")
RSS_URL = "https://ecf.laed.uscourts.gov/cgi-bin/rss_outside.pl"
FEED_DAYS = 14          # how far back data/feed.json keeps the RSS feed
FEED_MAX = 6000         # and at most this many entries
ACTIVE_DAYS = 60        # data/case_activity.json keeps each civil case's latest docket entry over this many days
CL_BASE = "https://www.courtlistener.com/api/rest/v4/"
USER_AGENT = "edla-judge-tracker (github.com/ggb52-wq/edla-judge-tracker)"
CL_SITE = "https://www.courtlistener.com"
CL_CALL_BUDGET = 360    # absolute ceiling per run; the real budget comes from CourtListener's limits (see limits())
SEARCH_RESERVE = 12     # calls a search for new entries needs; a run that cannot afford one saves its calls for the next
SEARCH_KEEP = 24        # calls the lookups and gap reads leave on the account, by CourtListener's own count, for the next search
LINK_RECHECK_DAYS = 7
OPINION_LOOKBACK_DAYS = 5   # written opinions are marked free on PACER a day or more after they are filed
OPINION_CHECK_MINUTES = 180 # how often to ask CourtListener for newly marked written opinions (it marks them each morning)
OPINION_RESERVE = 4         # calls a written-opinion check needs (the query and a docket lookup or two)
OPINION_OVERLAP_HOURS = 24  # each check looks back this far before the last complete one
OPINION_MAX_DAYS = 3        # and never further back than this: a wider query timed out on every pass (Oct. 22, 2026), and GovInfo covers a longer gap
ORDER_WINDOW_DAYS = 3       # the order search reads at most this many days back; the RSS feed covers the rest
SEARCH_MAX_CALLS = 40       # one order search never spends more than this, so a bad day cannot eat the whole allowance
LIMIT_MARGIN = 8            # calls kept back from the hourly and daily limits: CourtListener counts calls this log does not (timeouts, other use),
                            # and one refused call at the limit locked the account out for 13.8 hours on Oct. 22, 2026
RUN_SECONDS = 11 * 60   # CourtListener calls stop after this, so the run saves well inside the workflow's 20-minute timeout
# The court's feed keeps 24 hours of entries. When the feed went unread for longer than GAP_HOURS, the entries filed in
# between are in no later read of it; the days are listed in data/calendar.json ("feed_gap") and read from CourtListener,
# which keeps this court's entries as the feed showed them. First used for Dec. 7 to 13, 2026: a run stuck in GitHub's
# queue stopped the checks for seven days, and the order search, which looks back ORDER_WINDOW_DAYS, would have left
# Dec. 7 to 10 with the orders of one morning.
GAP_HOURS = 26
GAP_MAX_CALLS = 30      # calls one pass may spend reading a gap from CourtListener (more for one day known to need more)
GAP_MIN_CALLS = 8       # a pass with fewer calls left does not start on a gap day (one read of a weekday is 7 or 8 pages)
GAP_RETRY_MINUTES = 60  # after a gap read that failed (not one that was only short of calls), the next one waits this long
GAP_MAX_FAILS = 2       # refused requests (HTTP 400, 403, 404) before one of the gap's two reads is given up
GAP_PAGE_LIMIT = 60     # pages for one day of one read (20 cases a page)
GAP_HOLD_DAYS = 6       # days after a gap is found that the link lookups stand aside for its reads; then an unfinished read of the motions is closed
GAP_YIELD_HOURS = 3     # a gap's reads leave SEARCH_KEEP calls for the next search only when the search is due within this many hours
GAP_TIMEOUT = 90        # seconds a gap read waits for one page: at 45, two of the first four reads lost a page to a timeout (Dec. 16, 2026)
MAX_FAILURES = 5        # consecutive failed lookups before a run gives up on CourtListener for the rest of the run
RETRY_AFTER_MAX = 60    # longest wait honored on an HTTP 429
LOW_COVERAGE = 50
CL_STORAGE = "https://storage.courtlistener.com/"
DOC_PATH_RE = re.compile(r"^/docket/\d+/\d+/[a-z0-9-]+/$")
PDF_PATH_RE = re.compile(r"^recap/gov\.uscourts\.laed\.\d+/gov\.uscourts\.laed\.\d+\.\d+\.\d+\.pdf$")

# ---------------------------------------------------------------- judges
SURNAME_CODES = {
    "milazzo": "JTM", "fallon": "EEF", "long": "BSL", "ashe": "BWA", "st. john": "ASJ",
    # CourtListener lists Judge St. John as "Anna John" (seen from Oct. 19, 2026). Without this entry the name fell through to
    # its initials, "AJ", a code no judge has, and 34 orders and 21 motions were filed under it until Nov. 30, 2026.
    "st john": "ASJ", "anna john": "ASJ", "vance": "SSV", "brown": "NJB", "barbier": "CJB", "guidry": "GGG",
    "morgan": "SM", "crain": "WJC", "vitter": "WBV", "lemelle": "ILRL", "africk": "LMA",
    "zainey": "JCZ", "papillion": "DJP", "van meerveld": "JVM", "north": "MBN",
    "currault": "DPC", "dossier": "EJD", "roby": "KWR", "lemmon": "MVL", "jackson": "BAJ",
}


def judge_code(name: str | None) -> str:
    if not name:
        return ""
    low = name.lower()
    for surname, code in SURNAME_CODES.items():
        if re.search(r"\b" + re.escape(surname) + r"\b", low):
            return code
    parts = [p for p in re.split(r"[\s.]+", name) if p and p[0].isalpha()]
    return "".join(p[0].upper() for p in parts)


# ---------------------------------------------------------------- classification
ORDER_PREFIXES = (
    "order", "text order", "scheduling order", "judgment", "set hearings", "set/reset",
    "~util", "terminate hearings", "terminate deadlines", "case transferred out",
    "report and recommendations", "pauper order", "contempt order", "certificate of appealability",
)
RSS_UNAMBIGUOUS = {
    "order", "text order", "scheduling order", "judgment", "order dismissing case", "set hearings",
    "terminate hearings", "case transferred out - district", "report and recommendations",
}
R12 = {
    "order on motion to dismiss/failure to state a claim", "order on motion to dismiss",
    "order on motion to dismiss/lack of jurisdiction", "order on motion for judgment on the pleadings",
    "order on motion to dismiss case", "order on motion to dismiss case as frivolous",
}
R56 = {"order on motion for summary judgment", "order on motion for partial summary judgment"}
TRIAL = {
    "findings of fact & conclusions of law", "order on motion for judgment as a matter of law",
    "order on motion for new trial", "order on motion to alter judgment",
}


def split_events(text: str) -> list[str]:
    # CM/ECF joins events with " AND "; rows from the Written Opinions Report join one per motion with ", Order on".
    return [e.strip() for e in re.split(r"\s+AND\s+|\s+/\s+|,\s+(?=Order on\b)", text or "") if e.strip()]


def is_order(text: str) -> bool:
    # "Judgment on the Pleadings" alone is the motion's own entry, not a judgment.
    return any(e.lower().startswith(ORDER_PREFIXES) and not e.lower().startswith("judgment on the pleadings") for e in split_events(text))


def opinion_flags(description: str) -> dict:
    ev = [e.lower() for e in split_events(description)]
    rr = int(any(e == "report and recommendations" for e in ev))
    r12 = any(e in R12 for e in ev)
    r56 = any(e in R56 for e in ev)
    merits = int(not rr and (r12 or r56 or any(e in TRIAL for e in ev)))
    return {"rr": rr, "merits": merits, "r12": int(bool(merits and r12)), "r56": int(bool(merits and r56))}


CASE_RE = re.compile(r"(\d:\d\d-([a-z]{2})-\d{5})")

# A motion's own docket entry: "Motion to Dismiss", "Ex Parte/Consent Motion for Extension", "Joint Motion to Continue".
# Responses, replies, orders, and notices that mention a motion are not motions.
MOTION_EVENT_RE = re.compile(r"^(?:[\w./-]+\s){0,2}motion\s+(?:to|for|in)\b", re.I)
# The court's RSS feed usually names a motion by its relief alone: "[Compel]", "[Continue]", "[Leave to File Document]",
# "[Extension of Deadlines AND Continue]". Same list as RELIEF_RE in assets/js/shared.js.
RELIEF_RE = re.compile(
    r"^(?:continue|expedite|reconsideration|extension of (?:time|deadlines)|leave to (?:file|amend|appeal|proceed)|dismiss|"
    r"(?:partial )?summary judgment|judgment on the pleadings|compel|protective order|remand|stay|withdraw as attorney|"
    r"enroll as counsel|substitute attorney|appear pro hac vice|default judgment|entry of default|quash|strike|in limine|"
    r"exclude|intervene|amend|seal|attorney fees|sanctions|new trial|transfer|consolidate|miscellaneous relief|"
    r"preliminary injunction|temporary restraining order|reopen|set aside|recuse|sever|bifurcate|certify class|vacate|"
    r"substitute party|appoint counsel|proceed in forma pauperis)\b", re.I)
# Not a motion: an order anywhere in the entry, or a filing that answers one ("Reply to Response to Motion"). Only the
# event's first words count for the second kind, since motions name them too ("Extension of Time to File Response/Reply",
# "Motion for Leave to File Reply", "Motion to Quash Notice of Deposition"). Same rule as isMotionEvent in assets/js/.
NOT_MOTION_RE = re.compile(r"order|judgment entered|^(?:response|reply|opposition|notice|memorand)", re.I)
# The order search's words: entries the court's "order" category covers, as CourtListener's short descriptions name them.
ORDER_QUERY = ("short_description:order OR short_description:judgment OR short_description:hearing OR "
               "short_description:hearings OR short_description:transferred OR short_description:recommendations")
# The words of a motion's name as the court's feed gives it ("Compel", "Leave to File Document", "Appear Pro Hac Vice"),
# one for every name the feed has shown (tests/test_update.py checks the names on file against this list). Used to read
# the motions of a day the feed went unread (read_gap). Orders on motions match too; is_motion_event leaves them out.
MOTION_WORDS = ("motion", "miscellaneous", "hac", "leave", "extension", "enroll", "continue", "dismiss", "substitute", "pauperis",
                "expedite", "compel", "withdraw", "summary", "stay", "seal", "amend", "limine", "default", "appoint", "sanctions",
                "vacate", "reconsideration", "reopen", "intervene", "remand", "strike", "fees", "consolidate", "injunction",
                "pleadings", "quash", "transfer", "exclude", "recuse", "sever", "bifurcate", "certify")
MOTION_QUERY = " OR ".join(f"short_description:{w}" for w in MOTION_WORDS)
# EDLA docket text: "Motion(s) will be submitted on 11/4/2026" or "set for submission on 11/4/2026".
MOTION_TEXT_QUERY = 'description:"submitted on" OR description:"set for submission"'
SUBMISSION_RE = re.compile(r"submi(?:tted|ssion)\s+(?:on\s+)?(\d{1,2})/(\d{1,2})/(\d{2,4})", re.I)


def is_motion_event(event: str) -> bool:
    e = event or ""
    if NOT_MOTION_RE.search(e):
        return False
    return bool(MOTION_EVENT_RE.match(e)) or any(RELIEF_RE.match(p.strip()) for p in re.split(r"\s+AND\s+|\s+/\s+", e))


def submission_date(text: str) -> str:
    """The submission date named in a motion's docket text, as YYYY-MM-DD, or ""."""
    m = SUBMISSION_RE.search(text or "")
    if not m:
        return ""
    mo, d, y = (int(x) for x in m.groups())
    y = y + 2000 if y < 100 else y
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return ""


def base_case(text: str) -> tuple[str, str]:
    m = CASE_RE.search(text or "")
    return (m.group(1), m.group(2)) if m else ("", "")


# ---------------------------------------------------------------- io helpers
def load(name: str):
    return json.loads((DATA / f"{name}.json").read_text())


def save(name: str, rows) -> None:
    # One row per line keeps git diffs small and readable.
    body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)
    (DATA / f"{name}.json").write_text("[\n" + body + "\n]\n")


def http_get(url: str, headers: dict | None = None, timeout: int = 45, max_bytes: int | None = None) -> bytes:
    """The body of a GET. With max_bytes, a longer body is refused (ValueError) after reading one byte past the limit,
    so a mislabeled file cannot fill the runner's memory."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if max_bytes is None:
            return resp.read()
        body = read_capped(resp, max_bytes, timeout)
        if len(body) > max_bytes:
            raise ValueError(f"response over {max_bytes} bytes")
        return body


def read_capped(resp, max_bytes: int, seconds: float) -> bytes:
    """At most max_bytes + 1 bytes of a response, in pieces, given up (TimeoutError) once the whole transfer has taken
    `seconds`: urlopen's timeout bounds each read, not a slow download of many reads."""
    start, parts, size = time.monotonic(), [], 0
    while size <= max_bytes:
        if time.monotonic() - start > seconds:
            raise TimeoutError(f"transfer over {seconds} seconds")
        chunk = resp.read(min(1 << 16, max_bytes + 1 - size))
        if not chunk:
            break
        parts.append(chunk)
        size += len(chunk)
    return b"".join(parts)


def err_name(e: BaseException) -> str:
    """An error's name for the run note, with the status for an HTTP error ("HTTP 403"): the court's servers refused every
    request of one GitHub runner on Dec. 14, 2026, and "HTTPError" alone did not say how."""
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def log(msg: str) -> None:
    """Progress line for the workflow log, written at once so a stopped run still shows how far it got."""
    print(f"{dt.datetime.now(CENTRAL):%H:%M:%S} {msg}", flush=True)


def limits() -> dict:
    """CourtListener's rate limits for this key. The defaults are a free account's (5 a minute, 50 an hour,
    125 a day); a membership raises them, and the workflow passes the new numbers as repository variables."""
    env = lambda k, d: int(os.environ.get(k) or d)  # noqa: E731
    return {"minute": env("COURTLISTENER_PER_MINUTE", 5), "hour": env("COURTLISTENER_PER_HOUR", 50),
            "day": env("COURTLISTENER_PER_DAY", 125), "search_minutes": env("COURTLISTENER_SEARCH_MINUTES", 720),
            # Off unless a repository variable turns it on: the query timed out on every attempt (CLAUDE.md, scripts/update.py: written-opinion check).
            "opinion_check": os.environ.get("COURTLISTENER_OPINION_CHECK", "").lower() in ("1", "true", "yes", "on")}


def run_time(r: dict) -> dt.datetime | None:
    try:
        at = dt.datetime.fromisoformat(r.get("at", ""))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=CENTRAL)


def calls_since(runs: list[dict], now: dt.datetime, minutes: int) -> int:
    """CourtListener calls made by runs that started within the last `minutes`, from the run log."""
    cutoff = now - dt.timedelta(minutes=minutes)
    total = 0
    for r in runs:
        at = run_time(r)
        if at is None or at <= cutoff:
            continue
        n = r.get("cl_calls")
        if n is None:  # runs logged before cl_calls existed
            m = re.search(r"CourtListener (\d+) calls", r.get("note", ""))
            n = int(m.group(1)) if m else 0
        total += int(n)
    return total


def last_search(runs: list[dict]) -> dt.datetime | None:
    return max((run_time(r) for r in runs if r.get("searched") and run_time(r)), default=None)


def last_search_try(runs: list[dict]) -> dt.datetime | None:
    """The last order search started, finished or not. A search cut short keeps its window, but it does not start over on the
    next pass: on Oct. 21, 2026 it did, and spent about 100 calls re-reading the same entries."""
    return max((run_time(r) for r in runs if r.get("search_tried") and run_time(r)), default=None)


def last_opinion_check(runs: list[dict]) -> dt.datetime | None:
    return max((run_time(r) for r in runs if r.get("op_checked") and run_time(r)), default=None)


def last_opinion_try(runs: list[dict]) -> dt.datetime | None:
    """The last opinion check started, finished or not: one that times out is not asked again on the next pass, or it spends a
    call and 100 seconds every 15 minutes (it did, Oct. 19 to 22, 2026)."""
    return max((run_time(r) for r in runs if r.get("op_tried") and run_time(r)), default=None)


class CourtListener:
    def __init__(self, token: str | None, budget: int = CL_CALL_BUDGET, interval: float = 12.0):
        self.token = token
        self.budget = min(budget, CL_CALL_BUDGET)  # calls this run may make
        self.interval = interval                   # seconds between calls, from the per-minute limit
        self.calls = 0
        self.errors: list[str] = []
        self.deadline = time.monotonic() + RUN_SECONDS
        self.out_of_time = False
        self.throttled = False       # CourtListener asked for a wait longer than a run can afford; no more calls this run
        self.failed = False          # a call this run wanted went unanswered: no token, refused, or failed
        self.paused_until: dt.datetime | None = None
        self.truncated = False       # a paged read stopped at its page limit
        self.last_status = 0         # HTTP status of the last call refused (0 after a call that was answered)
        self.count = None            # the "count" of the last answer that carried one (search results)

    def get(self, path_or_url: str, params: dict | None = None, timeout: int = 45) -> dict | None:
        if not self.token:
            self.failed = True
            return None
        if self.calls >= self.budget or self.throttled:
            # Not a failure: a search that kept its window for want of calls would try again every pass and never finish.
            return None
        if time.monotonic() >= self.deadline:
            self.out_of_time = True
            return None
        url = path_or_url if path_or_url.startswith("http") else CL_BASE + path_or_url
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        for attempt in range(3):
            self.calls += 1
            try:
                data = json.loads(http_get(url, {"Authorization": f"Token {self.token}"}, timeout))
                self.last_status = 0
                if isinstance(data, dict) and isinstance(data.get("count"), int):
                    self.count = data["count"]
                return data
            except urllib.error.HTTPError as e:
                self.last_status = e.code
                if e.code == 429:
                    try:
                        asked = int(e.headers.get("Retry-After", "60"))
                    except ValueError:
                        asked = RETRY_AFTER_MAX
                    if asked > RETRY_AFTER_MAX:
                        # Too long to wait inside any run: stop calling and say so, so the log shows the throttle.
                        self.throttled = True
                        self.paused_until = dt.datetime.now(CENTRAL) + dt.timedelta(seconds=asked)
                        self.errors.append(f"CourtListener throttled (retry after {asked}s)")
                        log(f"  CourtListener asked for a {asked}s wait; stopping its calls for this run")
                        return None
                    if time.monotonic() + asked >= self.deadline:
                        self.out_of_time = True
                        self.errors.append("CourtListener HTTP 429")
                        return None
                    if attempt < 2:
                        time.sleep(asked)
                        continue
                self.errors.append(f"CourtListener HTTP {e.code}")
                self.failed = True
                return None
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
                # Also a connection dropped mid-response (RemoteDisconnected, IncompleteRead, a reset): an error that
                # escaped here would end the pass before the run log recorded the calls already made.
                self.errors.append(f"CourtListener {type(e).__name__}")
                self.failed = True
                return None
            finally:
                time.sleep(self.interval)
        return None

    def paged(self, path: str, params: dict, limit_pages: int = 10, timeout: int = 45):
        data = self.get(path, params, timeout)
        pages = 0
        while data:
            yield from data.get("results", [])
            pages += 1
            nxt = data.get("next")
            if not nxt:
                break
            if pages >= limit_pages:
                self.errors.append("CourtListener results past the page limit not read")
                self.truncated = True
                break
            if not str(nxt).startswith(CL_BASE):  # the token goes only to CourtListener's own API
                self.failed = True
                break
            data = self.get(nxt, timeout=timeout)


def usage_left(obj) -> dict:
    """Calls left on the account from CourtListener's api-usage answer: {"minute": n, "hour": n, "day": n}, with a window
    the answer does not show left out. The answer lists each limit of the "user" scope (the one every search and lookup
    counts against) with its rate ("125/day"), window in seconds, and calls remaining; the walk finds those rows
    wherever they sit, so a change in the answer's layout gives {} (and the run log's count stands), never a wrong number."""
    out: dict[str, int] = {}
    names = {60: "minute", 3600: "hour", 86400: "day"}
    by_rate = {"min": "minute", "minute": "minute", "hour": "hour", "day": "day"}

    def walk(x, in_user: bool) -> None:
        if isinstance(x, dict):
            scope = x.get("scope")
            left = x.get("remaining")
            if isinstance(left, int) and not isinstance(left, bool) and (scope == "user" or (scope is None and in_user)):
                name = names.get(x.get("window_seconds")) or by_rate.get(str(x.get("rate", "")).rpartition("/")[2].strip().lower())
                if name:
                    out[name] = min(out.get(name, left), 0 if x.get("blocked") is True else left)
            for k, v in x.items():
                walk(v, in_user or k == "user")
        elif isinstance(x, list):
            for v in x:
                walk(v, in_user)

    walk(obj, False)
    return out


def account_usage(token: str | None, note: list[str]) -> dict | None:
    """What CourtListener itself counts as left on this key (see usage_left). The run log counts only this updater's calls,
    and the key is also used outside it: on Dec. 13, 2026, with the updater stopped, the account still showed 109 of its
    125 daily calls used. The api-usage endpoint has its own small limit and does not count against the key's calls.

    {} means the run log's count stands (no token, an answer in another layout, or the endpoint refused the key). None
    means CourtListener did not answer (a timeout, a dropped connection, HTTP 429 or 5xx): the pass then makes no
    CourtListener call. On Dec. 14, 2026 three passes went on by the run log's count after such a failure; their calls
    failed too (a search cut short, HTTP 503), and the third was refused at the limit with a wait of 2.3 hours."""
    if not token:
        return {}
    try:
        return usage_left(json.loads(http_get(CL_BASE + "api-usage/", {"Authorization": f"Token {token}"}, 20)))
    except urllib.error.HTTPError as e:
        note.append(f"CourtListener usage not read (HTTP {e.code})")
        return None if e.code == 429 or e.code >= 500 else {}
    except ValueError as e:   # an answer that is not JSON
        note.append(f"CourtListener usage not read ({type(e).__name__})")
        return {}
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        note.append(f"CourtListener usage not read ({type(e).__name__})")
        return None


# ---------------------------------------------------------------- the feed's gaps
def rss_read(r: dict) -> bool:
    """Whether a logged pass read the court's feed (rows before the field existed: no "RSS unavailable" in the note)."""
    return r["rss_ok"] if "rss_ok" in r else "RSS unavailable" not in r.get("note", "")


def note_gap(calendar: list[dict], runs: list[dict], now: dt.datetime, note: list[str]) -> None:
    """List the days the feed went unread: from the day of the last pass that read it to the day 24 hours before this one
    (the feed shows 24 hours, so entries older than that are in no later read of it, whenever the feed is next read).
    Each stretch is one calendar row, {"kind": "feed_gap", "date": first day, "to": last day, "found": today, "v": 2};
    `orders` and `motions` are added as CourtListener supplies the days' orders and then their motions, and `filled`
    when both are in (see read_gap). The first day was read in part and is read again in full. While the feed stays unread (the court's servers refusing the runner, say) the row's last day moves
    forward each day, so the site keeps reading the docket from CourtListener, a day behind."""
    last = max((run_time(r) for r in runs if rss_read(r) and run_time(r)), default=None)
    if last is None or now - last <= dt.timedelta(hours=GAP_HOURS):
        return
    first, to = last.date().isoformat(), (now - dt.timedelta(hours=24)).date().isoformat()
    for g in calendar:
        if g.get("kind") == "feed_gap" and g["date"] <= to and first <= g["to"]:   # the same stretch, found again
            if to > g["to"] and not g.get("gave_up"):
                g["to"] = to
                g.pop("filled", None)
            return
    calendar.append({"kind": "feed_gap", "date": first, "to": to, "found": now.date().isoformat(), "v": 2})
    note.append(f"Feed unread since {last:%m/%d %H:%M}; {first} to {to} to be read from CourtListener")


GAP_READS = (("orders", ORDER_QUERY), ("motions", MOTION_QUERY))   # a gap's two reads, in this order


def gap_upgrade(g: dict) -> bool:
    """Bring a gap row written by the first reader (Dec. 14 to 16, 2026) to the present one. That reader asked for every
    document of a day (type rd) and marked the day `read`, but CourtListener's document results carry no case number
    ("excluding docket metadata", its documentation says), so every row was dropped: Dec. 7 and 8, 2026 were marked
    read with no entry recovered, at 24 calls a day. Such a row starts over. Returns whether the row changed."""
    if g.get("v") == 2:
        return False
    for k in ("read", "mode", "need", "at", "fails", "filled", "gave_up"):
        g.pop(k, None)
    g["v"] = 2
    return True


def gap_days(g: dict, read: str) -> list[str]:
    """The days of a gap that one of its reads ("orders" or "motions") has not yet supplied, oldest first."""
    last = g.get(read, "")
    d = dt.date.fromisoformat(last) + dt.timedelta(days=1) if last else dt.date.fromisoformat(g["date"])
    out = []
    while d.isoformat() <= g["to"]:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def gap_reads(g: dict) -> list[str]:
    """The reads a gap still wants, in order: each of "orders" and "motions" that has a day left and that CourtListener
    has not refused."""
    return [read for read, _ in GAP_READS if not g.get(read + "_refused") and gap_days(g, read)]


def gap_need(g: dict) -> int:
    """Calls the gap's next day is known to need (0 when not yet asked): the page count CourtListener gave for that day
    on a pass that could not afford it. A pass with fewer calls left does not ask again."""
    reads, need = gap_reads(g), g.get("need") or []
    if reads and len(need) == 3 and need[0] == reads[0] and gap_days(g, reads[0])[:1] == [need[1]]:
        return int(need[2])
    return 0


def gap_mark(g: dict, read: str, day: str) -> list | None:
    """Where an earlier read of this day was cut: [cursor of the page that did not come, pages read, pages in all] from
    the row's `at` ([read, day, cursor, pages read, pages in all]), or None."""
    at = g.get("at") or []
    return list(at[2:]) if len(at) == 5 and at[:2] == [read, day] and at[2] else None


def day_calls(g: dict, read: str, day: str) -> int:
    """Calls a pass must have left to start one day of one read: the pages still to come for a day cut short, the
    pages CourtListener gave for a day sized earlier (`need`), and GAP_MIN_CALLS at the least for a day not yet asked."""
    mark = gap_mark(g, read, day)
    if mark:
        return max(1, int(mark[2]) - int(mark[1]))
    need = g.get("need") or []
    return max(GAP_MIN_CALLS, int(need[2]) if len(need) == 3 and need[:2] == [read, day] else 0)


def gap_want(g: dict) -> int:
    """Calls a pass must have left for the gap's next day (0 when no read is left)."""
    reads = gap_reads(g)
    return day_calls(g, reads[0], gap_days(g, reads[0])[0]) if reads else 0


def gap_pressing(calendar: list[dict], today: str) -> bool:
    """Whether a gap found within GAP_HOLD_DAYS still has days to read. Its reads then come before the link lookups
    (which wait) and before the calls kept for a search that is more than GAP_YIELD_HOURS off."""
    hold_from = (dt.date.fromisoformat(today) - dt.timedelta(days=GAP_HOLD_DAYS)).isoformat()
    return any(r.get("kind") == "feed_gap" and not r.get("filled") and not r.get("gave_up") and gap_reads(r)
               and r.get("found", today) >= hold_from for r in calendar)


def page_cursor(url) -> str:
    """The cursor in one of CourtListener's "next" addresses ("" when the address has none)."""
    return (urllib.parse.parse_qs(urllib.parse.urlparse(str(url)).query).get("cursor") or [""])[0]


def gap_state(g: dict) -> str:
    """How far a gap's reads have come, for the run note."""
    if g.get("filled"):
        return "filled" + (" (orders only)" if g.get("motions_refused") else "")
    parts = [f"{read} read through {g[read]}" for read, _ in GAP_READS if g.get(read)]
    return "; ".join(parts) or "no day finished"


def last_gap_try(runs: list[dict]) -> dt.datetime | None:
    """The last gap read that finished no day; the next one waits GAP_RETRY_MINUTES from it. A read that stopped only
    because the day needed more calls than the pass had (`gap_short`) does not wait: the row's `need` or `at` holds it back."""
    return max((run_time(r) for r in runs if r.get("gap_tried") and not r.get("gap_days") and not r.get("gap_short") and run_time(r)),
               default=None)


def docket_docs(dockets: list[dict]):
    """The documents nested in CourtListener's case results (search type r), each with its case's number, name, judge,
    and id beside its own fields. Document results (type rd) do not name the case, so every read of documents goes
    through the cases."""
    for d in dockets:
        for rd in d.get("recap_documents") or []:
            yield {**rd, "docketNumber": d.get("docketNumber"), "caseName": d.get("caseName"),
                   "assignedTo": d.get("assignedTo"), "docket_id": d.get("docket_id")}


def gap_entry(r: dict) -> dict | None:
    """One civil docket entry from a CourtListener document (a docket_docs row), in the shape of a feed item, or None
    for a criminal case, an attachment, or a row without a case number and filing date."""
    case, kind = base_case(r.get("docketNumber") or "")
    date = str(r.get("entry_date_filed") or "")[:10]
    if kind != "cv" or r.get("attachment_number") or not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
        return None
    created = to_central((r.get("meta") or {}).get("date_created"))
    # CourtListener records an entry within minutes of the feed showing it, so its time stands for the feed's when the
    # day matches. An entry it recorded on a later day (from a docket someone bought) carries no time.
    when = created if created and created.date().isoformat() == date else None
    name = " ".join(str(r.get("caseName") or "").split())
    return {"case": case, "kind": kind, "doc": str(r.get("document_number") or r.get("entry_number") or ""),
            "event": " ".join(str(r.get("short_description") or "").split())[:160], "title": name[:70], "name": name[:200],
            "date": date, "when": when, "judge": judge_code(r.get("assignedTo")), "text": str(r.get("description") or "").strip()}


def read_day(cl: "CourtListener", params: dict, most: int, mark: list | None = None) -> tuple[list[dict], str, int, list | None]:
    """Every result of one day's query, how the read ended, the day's pages (0 when CourtListener gave no count), and
    where a read that was cut stands. The ending is "done" (the last page was read); "short" (the remaining pages cost
    more calls than the pass has left, so the read stops after its first page and the calls are not spent on a read
    that cannot finish); "big" (more pages than `most`, the most calls any one pass can have, or than GAP_PAGE_LIMIT:
    no pass can finish the day); or "cut" (a call was refused or failed, or time or calls ran out).

    A read cut after its first page returns [cursor, pages read, pages in all], the cursor being that of the page that
    was asked for and did not come. Passed back as `mark` on a later pass, the read goes on from that page: the rows of
    the pages before it were returned, and saved, by the pass that read them. On Dec. 16, 2026 a timeout on the last
    page of Dec. 8 sent the next read back to page 1, and the day cost 19 calls in place of 8."""
    rows: list[dict] = []
    pages = total = 0
    cursor = ""
    if mark:
        cursor, pages, total = str(mark[0]), int(mark[1]), int(mark[2])
        data = cl.get("search/", {**params, "cursor": cursor}, GAP_TIMEOUT)
    else:
        data = cl.get("search/", params, GAP_TIMEOUT)
    first = not mark
    while data:
        rows.extend(data.get("results") or [])
        pages += 1
        nxt = data.get("next")
        if not nxt:
            return rows, "done", max(pages, total), None
        count = data.get("count")
        if first and isinstance(count, int) and not isinstance(count, bool):
            total = -(-count // 20)
            if total > min(GAP_PAGE_LIMIT, most):
                return rows, "big", total, None
            if total - 1 > cl.budget - cl.calls:
                return rows, "short", total, None
        first = False
        if pages >= GAP_PAGE_LIMIT:
            return rows, "big", max(pages + 1, total), None
        if not str(nxt).startswith(CL_BASE):   # the token goes only to CourtListener's own API
            return rows, "cut", total, None
        cursor = page_cursor(nxt)
        data = cl.get(nxt, timeout=GAP_TIMEOUT)
    return rows, "cut", total, ([cursor, pages, total] if cursor and pages else None)


def read_gap(cl: "CourtListener", g: dict, today: str, note: list[str], most: int = GAP_PAGE_LIMIT) -> tuple[list[dict], int]:
    """Read a gap's remaining days from CourtListener, oldest first, as far as this pass's calls go. Returns the civil
    entries read (gap_entry rows; a day cut short still gives the rows it reached) and the number of day reads finished.

    Two reads, both in the shape of the order search (type r: cases, each with its matching entries), which the updater
    has made every day since Oct. 2026:
    1. The orders of each day (ORDER_QUERY). `orders` on the gap row moves to the last day finished; the site counts a
       day's orders from then on.
    2. The motions of each day (MOTION_QUERY). `motions` moves to the last day finished.
    `filled` is set when both are in. Other filings of those days (responses, notices, minute entries) are not read:
    CourtListener's results that list every document (type rd) do not name the case (see gap_upgrade).
    A day CourtListener answers with more pages than the pass has calls for is stopped after its first page, and `need`
    ([read, day, calls]) keeps later passes from asking until they have that many (see gap_need). A day cut after its
    first page (a timeout, a dropped connection) leaves `at` ([read, day, cursor, pages read, pages in all]) and the next
    read goes on from the page that did not come (see read_day); when CourtListener refuses the cursor, `at` is dropped
    and the day is read from its first page. A read CourtListener
    refuses GAP_MAX_FAILS times (HTTP 400, 403, 404), or a day too large for any pass, is given up (`orders_refused`,
    `motions_refused`). With the orders in and the motions given up the row is `filled`; with the orders given up,
    `gave_up` is set and the days stay out of the site's per-day figures.
    A case shows at most three matching entries (`more_docs` marks a case with more); the note counts such cases."""
    entries: list[dict] = []
    done = more = 0
    stopped = False
    for read, query in GAP_READS:
        if stopped:
            break
        if g.get(read + "_refused"):
            continue
        for day in gap_days(g, read):
            mark = gap_mark(g, read, day)   # where an earlier read of this day was cut
            if cl.budget - cl.calls < day_calls(g, read, day) or cl.throttled or cl.out_of_time:
                stopped = True
                break
            dockets, ended, pages, left = read_day(cl, {"type": "r", "court": "laed", "q": query, "entry_date_filed_after": day,
                                                        "entry_date_filed_before": day}, most, mark)
            more += sum(1 for d in dockets if d.get("more_docs") is True and base_case(d.get("docketNumber") or "")[1] == "cv")
            for r in docket_docs(dockets):
                e = gap_entry(r)
                if e and g["date"] <= e["date"] <= g["to"]:
                    entries.append(e)
            if ended == "done":
                g.pop("fails", None)
                g.pop("need", None)
                g.pop("at", None)
                g[read] = day
                done += 1
                continue
            stopped = True
            if ended == "short":
                g["need"] = [read, day, pages]
                note.append(f"Feed gap: the {read} of {day} need {pages} CourtListener calls in one pass; waiting for them")
                break
            refused = ended == "cut" and cl.last_status in (400, 403, 404)
            if mark and refused and not dockets:
                # CourtListener does not take the cursor any longer: the day is read from its first page, and the
                # refusal does not count toward giving the read up.
                g.pop("at", None)
                note.append(f"Feed gap: CourtListener refused the cursor for the {read} of {day} (HTTP {cl.last_status}); the day is read from its first page")
                break
            if left:
                g["at"] = [read, day, *left]
            if refused:
                g["fails"] = g.get("fails", 0) + 1
            if ended == "big" or (refused and g["fails"] >= GAP_MAX_FAILS):
                why = f"{day} runs to {pages} pages, more than one pass can read" if ended == "big" else f"HTTP {cl.last_status}"
                g.pop("fails", None)
                g.pop("need", None)
                g.pop("at", None)
                g[read + "_refused"] = today
                note.append(f"CourtListener did not supply the {read} of {g['date']} to {g['to']} ({why})")
            break
    if more:
        note.append(f"Feed gap: {more} civil cases showed more than three matching entries on a day; the entries past three were not read")
    if not gap_reads(g):
        g.pop("need", None)
        g.pop("at", None)
        g.pop("fails", None)
        if gap_days(g, "orders"):   # the order query was refused: the days' orders are not in
            g["gave_up"] = today
            note.append(f"CourtListener did not supply the orders of {g['date']} to {g['to']}; those days stay out of per-day figures")
        else:
            g["filled"] = today
    return entries, done


# ---------------------------------------------------------------- sources
def fetch_rss(note: list[str]) -> list[dict]:
    try:
        root = ET.fromstring(http_get(RSS_URL))
    except Exception as e:  # network or XML error: continue without RSS
        note.append(f"RSS unavailable ({err_name(e)})")
        return []
    items = []
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())  # the feed escapes some characters twice ("Henry&#039;s")
        desc = it.findtext("description") or ""
        case, kind = base_case(title)
        bracket = re.search(r"\[([^\]]+)\]", desc)
        doc = re.search(r">\s*(\d+)\s*<", desc) or re.search(r"\((\d+)\)", desc)
        pub = it.findtext("pubDate")
        try:
            when = email.utils.parsedate_to_datetime(pub).astimezone(CENTRAL) if pub else None
        except (TypeError, ValueError):
            when = None
        items.append({
            "case": case, "kind": kind, "title": title[len(case):].strip()[:70] if case else title[:70],
            "name": title[len(case):].strip()[:200] if case else title[:200],
            "event": bracket.group(1).strip() if bracket else "", "doc": doc.group(1) if doc else "",
            "when": when,
        })
    return items


def fill_order_judges(orders: list[dict], case_judge: dict, allowed) -> int:
    """Give each order without a judge the judge now on file for its case, when that judge was on the bench on the
    order's date. Returns the number filled."""
    n = 0
    for o in orders:
        j = case_judge.get(o["case"], "")
        if not o.get("judge") and j and allowed(j, o.get("date", "")):
            o["judge"] = j
            n += 1
    return n


def update_feed(feed: list[dict], items: list[dict], case_judge: dict, now: dt.datetime) -> list[dict]:
    """The feed itself, kept for the site's Activity page: every civil entry the RSS feed showed in the last FEED_DAYS
    days, newest first, with its time, case, document number, event, case name, and the judge once the case's judge is
    known. The feed shows only its latest entries, so this copy is what lets the site look back a couple of weeks."""
    seen = {(r["case"], r["doc"], r["event"], r["at"]) for r in feed}
    # Entries read from CourtListener for a day the feed went unread carry `date` (gap_entry). The feed's own row for the
    # same docket entry stands: CourtListener's time differs by minutes, so the two would not match as one row.
    on_file = {(r["case"], r["doc"], r["at"][:10]) for r in feed if r["doc"]} | {(r["case"], "", r["event"], r["at"][:10]) for r in feed if not r["doc"]}
    for i in items:
        if not i.get("case"):
            continue
        if i.get("date"):
            mark = (i["case"], i["doc"], i["date"]) if i["doc"] else (i["case"], "", i["event"], i["date"])
            if mark in on_file:
                continue
            on_file.add(mark)
            when = i.get("when") or dt.datetime.combine(dt.date.fromisoformat(i["date"]), dt.time(), CENTRAL)
            row = {"at": when.isoformat(timespec="minutes"), "case": i["case"], "doc": i["doc"], "event": i["event"],
                   "title": i.get("name") or i["title"], "judge": case_judge.get(i["case"], ""), "src": "cl",
                   **({} if i.get("when") else {"notime": 1})}   # notime: the day is known and the time is not
        elif i.get("when"):
            row = {"at": i["when"].isoformat(timespec="minutes"), "case": i["case"], "doc": i["doc"], "event": i["event"],
                   "title": i.get("name") or i["title"], "judge": case_judge.get(i["case"], "")}
        else:
            continue
        key = (row["case"], row["doc"], row["event"], row["at"])
        if key not in seen:
            seen.add(key)
            feed.append(row)
    floor = (now - dt.timedelta(days=FEED_DAYS)).isoformat(timespec="minutes")
    feed = [r for r in feed if r["at"] >= floor]
    for r in feed:  # judges learned since the entry was seen
        if not r.get("judge") and case_judge.get(r["case"]):
            r["judge"] = case_judge[r["case"]]
    feed.sort(key=lambda r: (r["at"], r["case"], int(r["doc"]) if r["doc"].isdigit() else 0), reverse=True)
    return feed[:FEED_MAX]


def update_case_activity(old: dict, feed: list[dict], rows: list[dict], case_judge: dict, now: dt.datetime) -> dict:
    """data/case_activity.json for the home page's active-case counts: every civil case with a docket entry in the last
    ACTIVE_DAYS days, with the date of its latest entry and its judge. data/feed.json keeps only FEED_DAYS days, so this
    file carries the feed's dates across the whole window; the orders, opinions, and motions on file fill in what the
    feed never showed. `feed_since` is the first day the feed was kept, so the site can say when the window is only
    partly covered."""
    today = now.date().isoformat()
    floor = (now.date() - dt.timedelta(days=ACTIVE_DAYS - 1)).isoformat()
    cases = {r[0]: [r[1], r[2]] for r in old.get("cases", []) if len(r) == 3}
    for case, judge, date in ([r["case"], r.get("judge", ""), r["at"][:10]] for r in feed):
        if date < floor or not case:
            continue
        hit = cases.setdefault(case, [judge, date])
        hit[0] = hit[0] or judge
        if date >= hit[1]:
            hit[1] = date
    for r in rows:
        case, date = r.get("case", ""), r.get("date", "")
        if not case or not date or date < floor or date > today:
            continue
        hit = cases.setdefault(case, [r.get("judge", ""), date])
        hit[0] = hit[0] or r.get("judge", "")
        if date >= hit[1]:
            hit[1] = date
    for case, hit in cases.items():  # the latest judge known for the case (a reassigned case counts for its new judge)
        hit[0] = case_judge.get(case) or hit[0]
    feed_days = [r["at"][:10] for r in feed if r.get("at")]
    since = min([d for d in (old.get("feed_since", ""), *feed_days[-1:]) if d] or [today])
    return {"days": ACTIVE_DAYS, "feed_since": since, "through": today,
            "cases": sorted([c, j, d] for c, (j, d) in cases.items() if d >= floor)}


def save_case_activity(obj: dict) -> None:
    """One case per line, so the daily diff shows only the cases that changed."""
    head = json.dumps({k: v for k, v in obj.items() if k != "cases"}, separators=(",", ":"))[:-1]
    lines = [json.dumps(r, separators=(",", ":")) for r in obj["cases"]]
    (DATA / "case_activity.json").write_text(head + ',"cases":[\n' + ",\n".join(lines) + "\n]}\n")


def update_hearings(old: list[dict], cl_entries: dict, case_judge: dict, judges: list[dict], rows: list[dict],
                    now: dt.datetime, note: list[str], feed: list[dict] | None = None) -> list[dict]:
    """data/hearings.json for the Calendar page: the court's seven-day calendar (one small page, read every pass),
    proceedings set in the docket text CourtListener returned this run (no extra calls), and minute entries in the
    feed (`feed`: case, doc, event, title, date, time) that name a proceeding held."""
    today = now.date()
    old = [x for r in old for x in hearings.resplit(r)]   # rows written before the calendar was read one matter at a time
    try:
        cal_rows, cal_dates = hearings.parse_court_calendar(http_get(hearings.CALENDAR_URL).decode("utf-8", "replace"), judges,
                                                            [j for j in magistrates.ROSTER if not j.get("former")])
        note.append(f"court calendar {len(cal_rows)} proceedings over {len(cal_dates)} days")
    except Exception as e:  # noqa: BLE001 - keep the last copy when the court's site is down
        cal_rows, cal_dates = [], []
        note.append(f"court calendar unavailable ({err_name(e)})")
    # The calendar names cases in short form ("24-1933"); match it to a civil case the data knows.
    short = {}
    for r in rows:
        m = re.match(r"\d:(\d\d)-cv-0*(\d+)$", r.get("case", ""))
        if m:
            short.setdefault(f"{m.group(1)}-{m.group(2)}", r["case"])
    for c in case_judge:
        m = re.match(r"\d:(\d\d)-cv-0*(\d+)$", c)
        if m:
            short.setdefault(f"{m.group(1)}-{m.group(2)}", c)
    held_rows = []
    for f in feed or []:
        what = hearings.held_event(f.get("event", ""))
        if what and f.get("case") and f.get("doc") and f.get("date"):
            held_rows.append({"date": f["date"], "time": "", "entered": f.get("time", ""), "judge": case_judge.get(f["case"], ""),
                              "case": f["case"], "doc": str(f["doc"]), "title": f.get("title", ""), "what": what,
                              "src": "minute_entry", "seen": today.isoformat()})
    docket_rows = []
    for (case, doc), e in cl_entries.items():
        if e.get("kind") != "cv" or not e.get("text"):
            continue
        for x in hearings.settings_from_text(e["text"], today):
            docket_rows.append({**x, "judge": e.get("judge") or case_judge.get(case, ""), "case": case, "doc": doc,
                                "title": e.get("title", ""), "text": e["text"][:300], "src": "docket_text", "seen": today.isoformat()})
    if docket_rows:
        note.append(f"{len(docket_rows)} proceedings set in docket text")
    merged = hearings.merge(old, cal_rows, cal_dates, docket_rows, today, held_rows)
    for r in merged:
        if r.get("src") == "court_calendar" and r.get("v") == 2:   # each pass, so a case or judge learned later is used
            r["case"] = hearings.civil_case(r, short, case_judge)
    for r in merged:  # judges learned since the row was written
        if not r.get("judge") and case_judge.get(r.get("case", "")):
            r["judge"] = case_judge[r["case"]]
    return merged


def doc_url(path: str | None) -> str:
    """CourtListener address for a main RECAP document, or "" when the path has another shape."""
    return CL_SITE + path if path and DOC_PATH_RE.match(path) else ""


def pdf_url(path: str | None) -> str:
    """CourtListener's stored copy of a main RECAP document PDF, or "" when the path has another shape."""
    return CL_STORAGE + path if path and PDF_PATH_RE.match(path) else ""


def doc_links(r: dict) -> dict:
    """The `url` (document page), `pdf` (file), and `pages` fields for one recap-documents result.
    `pages` is CourtListener's page count for the PDF, 0 when CourtListener has the PDF but no count yet."""
    out = {}
    if u := doc_url(r.get("absolute_url")):
        out["url"] = u
        if r.get("is_available") and (f := pdf_url(r.get("filepath_local"))):
            out["pdf"] = f
            pc = r.get("page_count")
            out["pages"] = pc if isinstance(pc, int) and pc > 0 else 0
    return out


MOTION_RULING_RE = re.compile(r"\bmotion\s+(?:to|for|in)\b", re.I)


def rules_on_motion(o: dict) -> bool:
    """Opinions whose event names a motion ("Order on Motion to Dismiss") get an outcome.

    Magistrate reports and recommendations do not, nor do clerk events such as "Terminate Motions".
    """
    return not int(o.get("rr") or 0) and bool(MOTION_RULING_RE.search(o.get("event") or ""))


def outcome_due(outcomes: dict, o: dict, cutoff: str) -> bool:
    """A motion ruling needs an outcome read when none is on file, or when an automatic read found none
    (outcome "unclear") at least LINK_RECHECK_DAYS ago. Hand entries are never re-read."""
    if not rules_on_motion(o):
        return False
    r = outcomes.get(f"{o['case']}|{o['doc']}")
    if r is None:
        return True
    if r.get("src") == "manual":
        return False
    if r.get("outcome") == "unclear":
        return r.get("at", "") <= cutoff
    if "motion_doc" not in r:
        return True  # outcome known, but the decided motion has not been looked for yet
    # The motion is known (from the order or the Written Opinions Report) and its filing date not yet looked up.
    return bool(r["motion_doc"]) and "motion_filed" not in r


def set_outcome(outcomes: dict, o: dict, value: str, src: str, today: str) -> None:
    """Record an outcome read by the updater. It replaces only an earlier automatic "unclear"; other outcomes
    on file, including every hand entry, are kept."""
    key = f"{o['case']}|{o['doc']}"
    old = outcomes.get(key)
    if value and (old is None or (old.get("src") != "manual" and old.get("outcome") == "unclear")):
        outcomes[key] = {"case": o["case"], "doc": o["doc"], "outcome": value, "src": src, "at": today}


def fill_motion(cl: CourtListener, outcomes: dict, o: dict, text: str, source: str, docket_id: str) -> None:
    """Record which motion a known outcome decided (`motion_doc`) and the date it was filed (`motion_filed`).

    The docket number comes from the text the outcome was read from (or the Written Opinions Report's link), the date
    from one CourtListener call for the docket entry. `motion_doc` is written even when blank, so the ruling is not
    re-read for it; `motion_filed` is written once the call is answered (blank when CourtListener has no date), and a
    call that goes unanswered is made again on a later pass. Hand entries are left alone.
    """
    r = outcomes.get(f"{o['case']}|{o['doc']}")
    if not r or r.get("src") == "manual" or r.get("outcome") in ("", "unclear"):
        return
    if "motion_doc" not in r:
        md = motion_doc(text, o.get("event", ""), o.get("r12", 0), o.get("r56", 0), source)
        r["motion_doc"] = "" if md == o["doc"] else md  # a ruling never decides itself
    md = r["motion_doc"]
    if not md or "motion_filed" in r or not docket_id:
        return
    data = cl.get("docket-entries/", {"docket": docket_id, "entry_number": md, "fields": "date_filed"})
    if data is None:
        return
    filed = (data.get("results") or [{}])[0].get("date_filed") or ""
    r["motion_filed"] = filed if re.fullmatch(r"\d{4}-\d{2}-\d{2}", filed) and filed <= o["date"] else ""


def docket_id_of(url: str | None) -> str:
    m = re.search(r"/docket/(\d+)/", url or "")
    return m.group(1) if m else ""


def link_opinions(cl: CourtListener, opinions: list[dict], checks: dict, outcomes: dict, today: str,
                  texts: opinion_text.Store | None = None) -> tuple[int, int]:
    """Look up CourtListener addresses, and the order text for outcomes, a few opinions per run.

    An opinion is looked up while it lacks a PDF link or, if it rules on a motion, an outcome.
    Rows never checked go first, newest first; rows checked before are retried after
    LINK_RECHECK_DAYS, because CourtListener adds documents and PDFs after PACER lists them.
    Known outcomes are read once more for the motion's docket number and filing date (one extra call).
    Returns (rows given new links, outcomes read).
    """
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=LINK_RECHECK_DAYS)).isoformat()
    needs_outcome = lambda o: outcome_due(outcomes, o, cutoff)  # noqa: E731
    needs_pages = lambda o: bool(o.get("pdf")) and "pages" not in o  # noqa: E731
    todo = [o for o in opinions if (not o.get("pdf") or needs_outcome(o) or needs_pages(o)) and o.get("doc") and CASE_RE.fullmatch(o.get("case", ""))
            and checks.get(f"{o['case']}|{o['doc']}", "") <= cutoff]
    todo.sort(key=lambda o: o["date"], reverse=True)
    todo.sort(key=lambda o: checks.get(f"{o['case']}|{o['doc']}", ""))  # stable: oldest check first, then newest row
    found = read = 0
    failures = 0
    log(f"looking up {len(todo)} opinions for links and outcomes")
    for n, o in enumerate(todo):
        if cl.calls >= cl.budget or cl.out_of_time or cl.throttled:
            break
        if n and n % 25 == 0:
            log(f"  {n} looked up, {found} linked, {read} outcomes read, {cl.calls} calls")
        data = cl.get("recap-documents/", {
            "docket_entry__docket__court": "laed", "docket_entry__docket__docket_number": o["case"],
            "document_number": o["doc"], "fields": "absolute_url,filepath_local,is_available,page_count,plain_text"})
        if data is None:
            # One refused or timed-out call skips this row (it is retried next run, since no check is recorded);
            # a streak of them means the service is unavailable, so the run stops and saves what it has.
            failures += 1
            if failures >= MAX_FAILURES or cl.out_of_time or cl.throttled or cl.calls >= cl.budget:
                log(f"  stopping lookups after {failures} failed call(s) in a row")
                break
            continue
        failures = 0
        checks[f"{o['case']}|{o['doc']}"] = today
        results = [r for r in data.get("results", []) if doc_url(r.get("absolute_url"))]
        links = max((doc_links(r) for r in results), key=len, default={})
        # Fill only what is missing: a PDF link or page count already found (from GovInfo, say) is kept.
        fresh = {k: v for k, v in links.items() if not o.get(k)}
        if fresh:
            o.update(fresh)
            found += 1
        if o.get("pdf") and "pages" not in o:
            o["pages"] = 0  # looked up; CourtListener had no count
        text = next((r.get("plain_text") for r in results if (r.get("plain_text") or "").strip()), "")
        if text and texts is not None:
            texts.save(o["case"], o["doc"], text, int(o.get("pages") or 0), "courtlistener", today)
        if text and needs_outcome(o):
            # Order text that yields no outcome is marked "unclear" so it is not read again; a hand entry can replace it.
            set_outcome(outcomes, o, classify(text, o.get("event", ""), o.get("r12", 0), o.get("r56", 0), "order") or "unclear", "opinion_text", today)
            fill_motion(cl, outcomes, o, text, "order", docket_id_of(o.get("url")))
            read += 1
        elif needs_outcome(o) and (outcomes.get(f"{o['case']}|{o['doc']}") or {}).get("motion_doc"):
            fill_motion(cl, outcomes, o, "", "order", docket_id_of(o.get("url")))  # the motion is known; only its date is wanted
        if o.get("pdf") and not needs_outcome(o) and not needs_pages(o):
            checks.pop(f"{o['case']}|{o['doc']}", None)
    return found, read


def to_central(iso: str | None) -> dt.datetime | None:
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(CENTRAL)
    except ValueError:
        return None


# ---------------------------------------------------------------- main
def main() -> int:
    now = dt.datetime.now(CENTRAL)
    today = now.date().isoformat()
    note: list[str] = []

    orders, opinions = load("orders"), load("opinions")
    calendar, runs, judges = load("calendar"), load("runs"), load("judges")
    link_checks = load("link_checks") if (DATA / "link_checks.json").exists() else {}
    outcomes = {f"{r['case']}|{r['doc']}": r for r in (load("outcomes") if (DATA / "outcomes.json").exists() else [])}
    # Drop automatic outcomes for entries that are not motion rulings (hand entries always stay).
    motion_keys = {f"{o['case']}|{o['doc']}" for o in opinions if rules_on_motion(o)}
    outcomes = {k: r for k, r in outcomes.items() if r.get("src") == "manual" or k in motion_keys}
    bench = {j["code"]: j["bench_start"] for j in judges}
    holidays = {r["date"] for r in calendar if r["kind"] == "holiday"}
    through_row = next(r for r in calendar if r["kind"] == "through")
    window_from = through_row["date"]
    prev_run = max((r.get("at", "") for r in runs), default="")
    pending = [p for p in (runs[-1].get("pending_items", []) if runs else [])
               if p.get("date", today) >= (now.date() - dt.timedelta(days=7)).isoformat()]

    order_keys = {(o["case"], o["doc"]) for o in orders}
    opinion_keys = {(o["case"], o["doc"]) for o in opinions}
    case_judge: dict[str, str] = {}
    # The latest row decides: a case reassigned since an older opinion (credited to the judge who signed it) is the new judge's.
    for row in sorted(orders + opinions, key=lambda r: r.get("date", "")):
        if row.get("judge"):
            case_judge[row["case"]] = row["judge"]

    def allowed(judge: str, date: str) -> bool:
        return date >= bench.get(judge, "0000-00-00")

    # --- RSS
    log("reading RSS feed")
    rss = fetch_rss(note)
    rss_civil = [i for i in rss if i["kind"] == "cv"]
    rss_time = {(i["case"], i["doc"]): i["when"] for i in rss_civil if i["when"]}
    if rss and prev_run:
        oldest = min((i["when"] for i in rss if i["when"]), default=None)
        prev_dt = dt.datetime.fromisoformat(prev_run)
        if oldest and oldest > prev_dt:
            note.append(f"RSS window gap since {prev_dt:%m/%d %H:%M}")
    rss_ok = not any(n.startswith("RSS unavailable") for n in note)
    note_gap(calendar, runs, now, note)   # days the feed went unread, to be read from CourtListener below

    # --- CourtListener budget for this run, from its rate limits and the run log
    lim = limits()
    hour_used, day_used = calls_since(runs, now, 60), calls_since(runs, now, 24 * 60)
    allowance = max(0, min(lim["hour"] - hour_used, lim["day"] - day_used) - LIMIT_MARGIN)
    paused = next((run_time({"at": r["cl_paused_until"]}) for r in reversed(runs) if r.get("cl_paused_until")), None)
    real: dict | None = {}
    lookup_cap: int | None = None   # calls this pass may reach before the lookups stop, when a gap's read took the kept calls
    if paused and paused > now:
        allowance = 0
        note.append(f"CourtListener paused until {paused:%m/%d %H:%M}")
    elif allowance:
        # CourtListener's own count of what is left, which also covers calls made outside this updater.
        real = account_usage(os.environ.get("COURTLISTENER_TOKEN"), note)
        if real is None:
            allowance = 0
            note.append("CourtListener did not answer; no CourtListener calls this pass")
        elif real:
            by_account = max(0, min(real.get("hour", lim["hour"]), real.get("day", lim["day"])) - LIMIT_MARGIN)
            if by_account < allowance:
                note.append(f"CourtListener's own count leaves {by_account} calls after the margin "
                            f"(hour {real.get('hour', '?')} left, day {real.get('day', '?')} left); the run log showed {allowance}")
                allowance = by_account
    since = last_search(runs)
    tried = max((t for t in (since, last_search_try(runs)) if t), default=None)
    search_due = tried is None or now - tried >= dt.timedelta(minutes=lim["search_minutes"])
    do_search = search_due and allowance >= SEARCH_RESERVE
    note.append(f"CourtListener calls left {allowance} (hour {hour_used}/{lim['hour']}, day {day_used}/{lim['day']})")
    if search_due and 0 < allowance < SEARCH_RESERVE:
        allowance = 0  # save what is left for a search
        note.append("Saving CourtListener calls for the next search")
    elif not search_due and tried:
        note.append(f"Next CourtListener search after {tried + dt.timedelta(minutes=lim['search_minutes']):%H:%M}")
    if not search_due:
        # Lookups between searches leave a search's worth of the day's calls above the margin, or they use it all and searches
        # wait for hours (reserved against the bare limit, they left 109 of 125 used and no search for 12 hours, Oct. 24, 2026).
        allowance = max(0, min(allowance, lim["day"] - day_used - LIMIT_MARGIN - SEARCH_RESERVE))
        # The same against CourtListener's own count (since Dec. 16, 2026). The key is used outside the updater for about
        # 30 calls a day, which the run log does not see: the lookups spent the account to its last call each evening,
        # and on Dec. 15 and 16, 2026 the order search ran once a day, when the day's calls came back, in place of twice.
        # While a gap is being read (the lookups then make no call), the kept calls go to its reads until the search is
        # GAP_YIELD_HOURS off (since Dec. 17, 2026). The account's calls come back 24 hours after they were made, so the
        # 24 kept around the clock were 24 fewer in circulation each day: from 7 p.m. on Dec. 16 to 8 a.m. on Dec. 17 the
        # reads got 27 calls and finished two of the gap's seven days, and through the night a day's read stood 8 calls
        # away with 22 to 35 on the account. A search's own calls of the day before come back as the search falls due.
        if real and "day" in real:
            search_at = tried + dt.timedelta(minutes=lim["search_minutes"]) if tried else None
            yields = bool(search_at and search_at - now > dt.timedelta(hours=GAP_YIELD_HOURS) and gap_pressing(calendar, today))
            kept = max(0, real["day"] - LIMIT_MARGIN - (0 if yields else SEARCH_KEEP))
            if yields:
                lookup_cap = max(0, real["day"] - LIMIT_MARGIN - SEARCH_KEEP)   # the kept calls go to the gap's reads alone
                note.append(f"The feed gap's read takes the calls kept for the search due {search_at:%H:%M}")
            if kept < allowance:
                if not yields:
                    note.append(f"Keeping {SEARCH_KEEP} CourtListener calls for the next search ({kept} of {allowance} free)")
                allowance = kept
    op_last = last_opinion_check(runs)
    op_gate = max((t for t in (op_last, last_opinion_try(runs)) if t), default=None)
    op_due = op_gate is None or now - op_gate >= dt.timedelta(minutes=OPINION_CHECK_MINUTES)
    do_opinions = lim["opinion_check"] and op_due and allowance >= OPINION_RESERVE
    cl = CourtListener(os.environ.get("COURTLISTENER_TOKEN"), allowance, 60 / max(1, lim["minute"]))
    if not cl.token:
        note.append("No CourtListener token; RSS only")
    log(f"CourtListener budget {cl.budget}; opinion check {'yes' if do_opinions else 'no'}; search {'yes' if do_search else 'no'}")

    # --- CourtListener dockets with order-type entries
    docket_info: dict[int, dict] = {}
    cl_entries: dict[tuple[str, str], dict] = {}
    dockets = {r["case"]: r for r in court_info.load_json(DATA / "dockets.json", [])}
    # Written Opinions Reports the owner saved from PACER (data/imports/wo_*.json): opinions, signers, outcomes.
    import_written_opinions.apply_imports(DATA, opinions, outcomes, dockets, calendar, judges, today, note,
                                          opinion_flags, judge_code)
    # CourtListener's quarterly bulk snapshot (data/cl_bulk.json, scripts/cl_bulk.py, no API call): docket ids, PACER ids,
    # judges, and case details where the rows have none, and rows for cases the site shows that dockets.json lacks.
    try:
        # Rows in memory this pass, and every case the site's files name, counsel cases among them (until Dec. 29, 2026
        # the counsel cases were left out, and 329 cases on the Counsel page lacked the judge the snapshot names).
        known = {r.get("case", "") for r in orders + opinions}
        known.update(cl_bulk.known_cases(DATA))
        filled = cl_bulk.fill_dockets(dockets, cl_bulk.load(DATA), judge_code, set(bench), known)
        if filled:
            log(f"CourtListener bulk snapshot filled {filled} docket rows")
    except Exception as e:  # noqa: BLE001 - a bad snapshot file never stops a pass
        print(f"bulk snapshot not applied: {e}", file=sys.stderr)
    wo_rows = import_written_opinions.load_rows(DATA)
    opinion_keys = {(o["case"], o["doc"]) for o in opinions}
    # --- Written opinions (free on PACER), checked first and on their own schedule, so a long order search or a spent
    # budget never crowds them out. CourtListener records an entry when the RSS feed shows it (date_created) but marks it
    # free on PACER only when it reads the court's Written Opinions Report, usually the next morning (date_modified). So
    # the query goes by date_modified, from a day before the last complete check; opinions already on file are skipped.
    docs: list[dict] = []
    op_ok = False
    if do_opinions:
        floor = now - dt.timedelta(days=OPINION_MAX_DAYS)
        start = (op_last - dt.timedelta(hours=OPINION_OVERLAP_HOURS)) if op_last else \
            dt.datetime.combine(dt.date.fromisoformat(window_from) - dt.timedelta(days=OPINION_LOOKBACK_DAYS), dt.time(), CENTRAL)
        start = max(start, floor)
        log(f"checking CourtListener for written opinions marked since {start:%m/%d %H:%M}")
        t_op = time.monotonic()
        docs = list(cl.paged("recap-documents/", {
            "is_free_on_pacer": "true", "docket_entry__docket__court": "laed",
            "date_modified__gte": start.isoformat(timespec="seconds"), "order_by": "date_modified",
            "fields": "id,description,document_number,absolute_url,filepath_local,is_available,page_count,date_created"}, timeout=90))
        missing = set()
        for r in docs:
            m = re.search(r"/docket/(\d+)/", r.get("absolute_url", ""))
            if m and int(m.group(1)) not in docket_info:
                missing.add(int(m.group(1)))
        if missing:
            ids = sorted(missing)
            for start_i in range(0, len(ids), 40):
                chunk = ids[start_i:start_i + 40]
                for d in cl.paged("search/", {"type": "r", "court": "laed",
                                               "q": "docket_id:(" + " OR ".join(map(str, chunk)) + ")"}, limit_pages=2):
                    case, kind = base_case(d.get("docketNumber", ""))
                    court_info.note_docket(dockets, case, judge_code(d.get("assignedTo")), d, today)
                    docket_info[d.get("docket_id")] = {"case": case, "kind": kind,
                                                       "judge": judge_code(d.get("assignedTo")),
                                                       "title": (d.get("caseName") or "")[:70]}
        # A call refused for want of budget returns nothing without failing, so a spent budget also leaves the check open.
        op_ok = not (cl.failed or cl.out_of_time or cl.throttled or cl.truncated or cl.calls >= cl.budget)
        note.append(f"opinion check {time.monotonic() - t_op:.0f}s, {len(docs)} documents")
        if not op_ok:
            note.append("Written-opinion check cut short; the next one looks back to the last complete check")
        cl.failed = cl.truncated = False   # the order search below is judged on its own calls
    elif lim["opinion_check"] and op_due and cl.token:
        note.append("Too few CourtListener calls for the written-opinion check")

    log("searching CourtListener for new entries" if do_search else "skipping the CourtListener search this run")
    q = ORDER_QUERY
    # From the day of the last complete search (its own day again, for entries filed after it ran), at most ORDER_WINDOW_DAYS back.
    order_from = max((now.date() - dt.timedelta(days=ORDER_WINDOW_DAYS)).isoformat(), since.date().isoformat() if since else "")
    pre_search_budget = cl.budget
    search_cap = cl.calls + SEARCH_MAX_CALLS
    cl.budget = min(cl.budget, search_cap)
    for d in (cl.paged("search/", {"type": "r", "court": "laed", "q": q, "entry_date_filed_after": order_from,
                                    "entry_date_filed_before": today}, limit_pages=25) if do_search else []):
        case, kind = base_case(d.get("docketNumber", ""))
        info = {"case": case, "kind": kind, "judge": judge_code(d.get("assignedTo")),
                "title": (d.get("caseName") or "")[:70], "docket_id": d.get("docket_id")}
        docket_info[d.get("docket_id")] = info
        court_info.note_docket(dockets, case, info["judge"], d, today)
        if info["judge"]:
            case_judge.setdefault(case, info["judge"])
        for rd in d.get("recap_documents", []) or []:
            doc = str(rd.get("document_number") or rd.get("entry_number") or "")
            if not doc:
                continue
            key = (case, doc)
            ent = cl_entries.setdefault(key, {**info, "doc": doc, "events": [],
                                              "date": rd.get("entry_date_filed") or "",
                                              "created": to_central((rd.get("meta") or {}).get("date_created"))})
            sd = (rd.get("short_description") or "").strip()
            if sd and sd not in ent["events"]:
                ent["events"].append(sd)
            if not ent.get("text") and not rd.get("attachment_number"):
                ent["text"] = (rd.get("description") or "").strip()  # full docket text, read for the outcome

    added_orders = []

    def take_orders() -> None:
        """Order rows for the entries CourtListener returned that are not on file (called again after a gap read)."""
        for key, e in cl_entries.items():
            if e["kind"] != "cv" or key in order_keys:
                continue
            event = " / ".join(e["events"])[:160]
            if not is_order(event):
                continue
            judge = e["judge"] or case_judge.get(e["case"], "")
            when = rss_time.get(key) or e["created"]
            date = e["date"] or (when.date().isoformat() if when else today)
            if judge and not allowed(judge, date):
                continue
            added_orders.append({"date": date, "time": when.strftime("%H:%M") if when else "", "judge": judge,
                                 "case": e["case"], "doc": e["doc"], "title": e["title"], "event": event,
                                 "src": "courtlistener"})
            order_keys.add(key)

    take_orders()

    # --- Motions from the RSS feed (no API cost). The feed shows the event type, case, and document number;
    # the submission date comes later from CourtListener's docket text when a search runs.
    motions = load("motions") if (DATA / "motions.json").exists() else []
    motion_keys = {(m["case"], m["doc"]) for m in motions}
    added_motions = 0
    # The saved feed (data/feed.json, 14 days) as well as this read, so a motion missed by an earlier run is still added.
    saved_feed = [{"case": f["case"], "doc": f["doc"], "event": f["event"], "title": f.get("title", "")[:70],
                   "when": dt.datetime.fromisoformat(f["at"])} for f in (load("feed") if (DATA / "feed.json").exists() else [])
                  if f.get("case") and f.get("at") and "-cv-" in f["case"]]
    for i in rss_civil + saved_feed:
        key = (i["case"], i["doc"])
        if not i["doc"] or key in motion_keys or not is_motion_event(i["event"]):
            continue
        motions.append({"date": i["when"].date().isoformat() if i["when"] else today,
                        "time": i["when"].strftime("%H:%M") if i["when"] else "", "judge": case_judge.get(i["case"], ""),
                        "case": i["case"], "doc": i["doc"], "title": i["title"], "event": i["event"], "submit": "", "src": "rss"})
        motion_keys.add(key)
        added_motions += 1
    # Submission dates and motions the feed missed, from CourtListener's docket text (one or two calls per search).
    # Only entries whose text names a submission date: CourtListener keeps this court's entries as the RSS feed shows them,
    # the bracketed event and no docket text, so "short_description:motion" filled the three pages with responses and
    # replies to motions, set no submission date on any of 684 motions (Oct. 18 to Nov. 6, 2026), and cut the read short.
    docket_texts: list[dict] = []  # docket text read this pass, for the trade secret and noncompete finder
    if do_search:
        # Asked as cases with their matching entries (type r) since Dec. 16, 2026. The request for documents alone
        # (type rd) returns no case number, so every row it returned from Oct. 18 was skipped and no date was ever set.
        for r in docket_docs(cl.paged("search/", {"type": "r", "court": "laed", "q": MOTION_TEXT_QUERY,
                                                   "entry_date_filed_after": order_from, "entry_date_filed_before": today}, limit_pages=3)):
            case, kind = base_case(r.get("docketNumber", ""))
            doc = str(r.get("document_number") or r.get("entry_number") or "")
            event = (r.get("short_description") or "").strip()
            if kind == "cv" and doc:
                docket_texts.append({"case": case, "doc": doc, "date": r.get("entry_date_filed") or "", "text": r.get("description") or ""})
            if kind != "cv" or not doc or not is_motion_event(event):
                continue
            judge = judge_code(r.get("assignedTo")) or case_judge.get(case, "")
            if judge:
                case_judge.setdefault(case, judge)
            key = (case, doc)
            if key not in motion_keys:
                motions.append({"date": r.get("entry_date_filed") or today, "time": "", "judge": judge, "case": case, "doc": doc,
                                "title": (r.get("caseName") or "")[:70], "event": event, "submit": "", "src": "courtlistener"})
                motion_keys.add(key)
                added_motions += 1
            m = next(x for x in motions if (x["case"], x["doc"]) == key)
            if not m.get("submit"):
                m["submit"] = submission_date(r.get("description") or "")
    capped = do_search and cl.calls >= cl.budget and cl.budget == search_cap
    cl.budget = pre_search_budget
    # Trade secret and noncompete claims named in docket text or the nature of suit, in cases filed in the last few months
    # (one or two calls, with each order search).
    ts_results: list[dict] = []
    if do_search:
        ts_results = list(cl.paged("search/", trade_secrets.query_params(now.date()), limit_pages=2))
        for d in ts_results:
            case, kind = base_case(d.get("docketNumber", ""))
            court_info.note_docket(dockets, case, judge_code(d.get("assignedTo")), d, today)
    # The order search is judged on its own calls: a gap read below that fails or runs out of time does not reopen it.
    search_cut = cl.out_of_time or cl.throttled or cl.failed

    # --- Days the feed went unread (data/calendar.json "feed_gap"), read from CourtListener: the orders of each day,
    # oldest day first, then the motions. Orders, motions, and the saved feed take the entries as they take the feed's.
    gap_items: list[dict] = []
    gap_done = 0
    gap_short = False
    hold_from = (now.date() - dt.timedelta(days=GAP_HOLD_DAYS)).isoformat()
    for r in calendar:
        if r.get("kind") != "feed_gap":
            continue
        if gap_upgrade(r):
            note.append(f"Feed gap {r['date']} to {r['to']}: the earlier read recovered no entry; the days are read again")
        # A gap found more than GAP_HOLD_DAYS ago whose orders are in and whose motions are not: closed with the orders,
        # so the lookups held back for it (below) run again and the site states a settled result.
        if (not r.get("filled") and not r.get("gave_up") and r.get("found", today) < hold_from
                and not gap_days(r, "orders") and gap_reads(r) == ["motions"]):
            note.append(f"Feed gap {r['date']} to {r['to']}: the motions were not read within {GAP_HOLD_DAYS} days ({gap_state(r)}); closed with the orders in")
            r.update({"motions_refused": today, "filled": today})
            r.pop("need", None)
            r.pop("at", None)
    open_gaps = [g for g in calendar if g.get("kind") == "feed_gap" and not g.get("filled") and not g.get("gave_up")]
    gap_wait = last_gap_try(runs)
    g = min(open_gaps, key=lambda r: r["date"]) if open_gaps else None
    # A day CourtListener has already sized (gap_need) is not asked for again until the pass has the calls to finish it;
    # a day cut short wants the pages still to come (gap_want).
    gap_calls = gap_want(g) if g else 0
    gap_ready = bool(g and cl.token and not search_cut and (gap_wait is None or now - gap_wait >= dt.timedelta(minutes=GAP_RETRY_MINUTES)))
    gap_tried = gap_ready and cl.budget - cl.calls >= gap_calls
    if gap_ready and not gap_tried and not cl.throttled:
        note.append(f"Feed gap {g['date']} to {g['to']}: {gap_state(g)}; the next read needs {gap_calls} CourtListener calls and {max(0, cl.budget - cl.calls)} are left")
    if gap_tried:
        log(f"reading the feed gap {g['date']} to {g['to']} from CourtListener ({gap_state(g)})")
        kept = (cl.budget, cl.failed, cl.truncated, cl.calls)
        cl.budget = min(cl.budget, cl.calls + max(GAP_MAX_CALLS, gap_calls))
        found, gap_done = read_gap(cl, g, today, note, most=max(GAP_MIN_CALLS, min(lim["hour"], lim["day"]) - LIMIT_MARGIN))
        gap_failed = cl.failed
        gap_short = bool(g.get("need") or g.get("at")) and not gap_failed   # stopped for want of calls or time: no hour's wait
        cl.budget, cl.failed, cl.truncated = kept[:3]
        for e in found:
            key = (e["case"], e["doc"])
            if e["judge"]:
                case_judge.setdefault(e["case"], e["judge"])
            if not e["doc"]:
                gap_items.append(e)
                continue
            ent = cl_entries.setdefault(key, {"case": e["case"], "kind": "cv", "judge": e["judge"], "title": e["title"], "doc": e["doc"],
                                              "events": [], "date": e["date"], "created": e["when"]})
            if e["event"] and e["event"] not in ent["events"]:
                ent["events"].append(e["event"])
            if not ent.get("text") and e["text"]:
                ent["text"] = e["text"]  # docket text, where someone bought the docket: read for settings and outcomes
            if key not in motion_keys and is_motion_event(e["event"]):
                motions.append({"date": e["date"], "time": e["when"].strftime("%H:%M") if e["when"] else "",
                                "judge": e["judge"] or case_judge.get(e["case"], ""), "case": e["case"], "doc": e["doc"],
                                "title": e["title"], "event": e["event"], "submit": submission_date(e["text"]), "src": "courtlistener"})
                motion_keys.add(key)
                added_motions += 1
            gap_items.append(e)
        before = len(added_orders)
        take_orders()
        note.append(f"Feed gap {g['date']} to {g['to']}: {gap_state(g)}; {len(found)} civil entries, {len(added_orders) - before} orders, "
                    f"{cl.calls - kept[3]} calls" + ("; read failed" if gap_failed else ""))
    for m in motions:  # judges learned since the motion was seen
        if not m.get("judge") and case_judge.get(m["case"]):
            m["judge"] = case_judge[m["case"]]
    # The same for orders (since Dec. 14, 2026): an order added while the case did not have a judge on file takes the
    # judge once another order or opinion in the case names one. 15 of 297 such orders were in cases with a judge on file.
    judged = fill_order_judges(orders, case_judge, allowed)
    if judged:
        note.append(f"{judged} orders given the judge now on file for the case")
    if added_motions:
        note.append(f"{added_motions} motions added")

    # --- RSS-only items
    new_pending, seen = [], set()
    items = rss_civil + [{"case": p["case"], "kind": "cv", "doc": p["doc"], "event": p["bracket"],
                          "title": p.get("title", ""), "when": dt.datetime.fromisoformat(p["when"]) if p.get("when") else None}
                         for p in pending]
    # One docket entry can show as several items ("~Util - Set/Reset Deadlines", then "[Order]" for doc 20): the one
    # that makes it an order is read first, so the others do not hide it.
    items.sort(key=lambda i: (i["event"] or "").lower() not in RSS_UNAMBIGUOUS)
    for i in items:
        key = (i["case"], i["doc"])
        if not i["doc"] or key in order_keys or key in cl_entries or key in seen:
            continue
        seen.add(key)
        date = i["when"].date().isoformat() if i["when"] else today
        if i["event"].lower() in RSS_UNAMBIGUOUS and case_judge.get(i["case"]):
            judge = case_judge[i["case"]]
            if allowed(judge, date):
                added_orders.append({"date": date, "time": i["when"].strftime("%H:%M") if i["when"] else "",
                                     "judge": judge, "case": i["case"], "doc": i["doc"], "title": i["title"],
                                     "event": i["event"], "src": "rss"})
            order_keys.add(key)
        elif len(new_pending) < 100:
            new_pending.append({"case": i["case"], "doc": i["doc"], "bracket": i["event"], "title": i["title"],
                                "when": i["when"].isoformat() if i["when"] else "", "date": date})

    # --- Rows for the written opinions the check above found (dates and docket text from the order search where it read them)
    added_opinions = []
    order_dates = {(o["case"], o["doc"]): o["date"] for o in orders + added_orders}
    from_govinfo = {(o["case"], o["doc"]): o for o in opinions if o.get("src") == "govinfo"}
    for r in docs:
        m = re.search(r"/docket/(\d+)/", r.get("absolute_url", ""))
        info = docket_info.get(int(m.group(1))) if m else None
        if not info or info["kind"] != "cv":
            continue
        doc = str(r.get("document_number") or "")
        key = (info["case"], doc)
        desc = (r.get("description") or "").strip()
        if key in from_govinfo and desc:
            # Found on GovInfo first; CourtListener's docket event names the motions decided more reliably.
            row = from_govinfo.pop(key)
            row.pop("r41", None)                       # motion_rulings reads the Rule 41 test again on the new event
            row.update({"event": desc[:160], **opinion_flags(desc), "src": "courtlistener_wo"})
        if not doc or key in opinion_keys:
            continue
        ent = cl_entries.get(key)
        created = to_central(r.get("date_created"))
        date = (ent or {}).get("date") or order_dates.get(key) or (created.date().isoformat() if created else today)
        judge = info["judge"] or case_judge.get(info["case"], "")
        if judge and not allowed(judge, date):
            continue
        row = {"date": date, "judge": judge, "case": info["case"], "doc": doc,
               "title": info["title"], "event": desc[:160], **opinion_flags(desc),
               "src": "courtlistener_wo", **doc_links(r)}
        added_opinions.append(row)
        opinion_keys.add(key)
        if rules_on_motion(row) and ent and ent.get("text"):
            set_outcome(outcomes, row, classify(ent["text"], row["event"], row["r12"], row["r56"], "docket"), "docket_text", today)
            fill_motion(cl, outcomes, row, ent["text"], "docket", docket_id_of(r.get("absolute_url")))

    # Rows for magistrate judges presiding by consent and visiting judges are kept;
    # the site charts only the judges listed in data/judges.json.
    no_judge = sum(1 for r in added_orders + added_opinions if not r["judge"])
    if no_judge:
        note.append(f"{no_judge} entries without a judge")

    log(f"new entries: orders +{len(added_orders)}, opinions +{len(added_opinions)}; {cl.calls} calls")
    # Only a run that searched CourtListener to the end moves the window forward; one cut short by the
    # time limit, a throttle, a failed or refused call, or the budget may have missed entries, and an RSS-only run never looked.
    complete = do_search and not search_cut and not cl.failed
    if do_search and not complete:
        note.append("Search cut short before all new entries were read; window kept")
    elif complete and (capped or cl.calls >= cl.budget):
        note.append("Search used every call it had; entries past that point may be missed")

    # --- GovInfo: opinion PDFs, page counts, and order text, ahead of CourtListener's tighter limits
    texts = opinion_text.Store(DATA.parent / "opinions_text")
    gi_key = os.environ.get("GOVINFO_API_KEY")
    gi_pdf = gi_read = 0
    gi_done = False
    if gi_key:
        try:
            import pypdf  # noqa: F401
        except ImportError:
            gi_key = None
            note.append("GovInfo skipped: pypdf not installed")
    if gi_key:
        gi_cache_path = DATA / "govinfo.json"
        gi_cache = govinfo.load_cache(gi_cache_path)

        def gi_needs(o: dict) -> bool:
            """An opinion GovInfo can still help with: no PDF link, no page count, or a motion ruling with no outcome."""
            return bool(CASE_RE.fullmatch(o.get("case", ""))) and (
                not o.get("pdf") or not o.get("pages") or (rules_on_motion(o) and f"{o['case']}|{o['doc']}" not in outcomes))

        def gi_apply(o: dict, link: str, pages: int, text: str) -> None:
            nonlocal gi_pdf, gi_read
            if link and not o.get("pdf"):
                o["pdf"] = link
                gi_pdf += 1
            if pages and not o.get("pages"):
                o["pages"] = pages
            if text:
                texts.save(o["case"], o["doc"], text, pages, "govinfo", today)
            key = f"{o['case']}|{o['doc']}"
            if text and rules_on_motion(o) and key not in outcomes:
                # The filing date of the decided motion still comes from CourtListener's docket, so motion_doc is left
                # unset here and the CourtListener pass completes time to ruling as its budget allows.
                set_outcome(outcomes, o, classify(text, o.get("event", ""), o.get("r12", 0), o.get("r56", 0), "order") or "unclear",
                            "govinfo_text", today)
                gi_read += 1

        def gi_add(case: str, doc: str, filed: str, text: str, pages: int, link: str, title: str) -> None:
            """A written opinion found on GovInfo that no other source has supplied yet."""
            initials = govinfo.case_stamp(text)[1]
            judge = initials if initials in bench else (case_judge.get(case) or initials)
            if judge and not allowed(judge, filed):
                return
            event = import_written_opinions.event_for(govinfo.describe(text))
            row = {"date": filed, "judge": judge, "case": case, "doc": doc,
                   "title": (title or (dockets.get(case) or {}).get("title") or "")[:70], "event": event[:160],
                   **opinion_flags(event), "src": "govinfo", "pdf": link, **({"pages": pages} if pages else {})}
            added_opinions.append(row)
            opinion_keys.add((case, doc))
            if text:
                texts.save(case, doc, text, pages, "govinfo", today)
            if rules_on_motion(row):
                set_outcome(outcomes, row, classify(text, event, row["r12"], row["r56"], "order") or "unclear", "govinfo_text", today)

        gi = govinfo.GovInfo(gi_key, http_get, min(cl.deadline, time.monotonic() + 6 * 60), log)
        log("looking for new opinions on GovInfo")
        found = govinfo.discover(gi, gi_cache, opinion_keys, gi_add, now)
        gi_done = found["complete"]
        log(f"GovInfo: {found['packages']} changed cases read, {found['read']} PDFs, {found['added']} new opinions")
        if found["added"]:
            note.append(f"{found['added']} new opinions from GovInfo")
        log("reading opinions from GovInfo")
        stats = govinfo.backfill(gi, opinions, gi_needs, gi_cache, gi_apply, today)
        govinfo.save_cache(gi_cache_path, gi_cache)
        log(f"GovInfo: {stats['cases']} cases, {stats['read']} PDFs read, {stats['matched']} matched; {gi.api_calls} API calls")
        if gi_pdf:
            note.append(f"{gi_pdf} PDF links from GovInfo")
        if gi_read:
            note.append(f"{gi_read} orders read from GovInfo")
        note.append(f"GovInfo {gi.api_calls} calls, {gi.pdfs} PDFs" + (f" (stopped: {gi.stopped})" if gi.stopped else ""))
        note.extend(sorted(set(gi.errors)))
    else:
        note.append("No GovInfo key; GovInfo skipped")

    # --- The full text of opinions with a stored PDF, for search (opinions_text/; public downloads, no API calls)
    try:
        import pypdf  # noqa: F401
        tx = texts.backfill(opinions, http_get, today, time.monotonic() + 4 * 60)
        if tx["tried"]:
            note.append(f"{tx['saved']} opinion texts saved ({tx['left']} to go)" + (f", {tx['errors']} downloads failed" if tx["errors"] else ""))
    except ImportError:
        note.append("Opinion text skipped: pypdf not installed")

    # --- Counsel of record (scripts/counsel.py): free sources first (the docket text this pass already read, opinion text,
    # the Internet Archive's copies of RECAP filings), then a daily share of CourtListener calls (COUNSEL_DAILY_CALLS),
    # taken ahead of the opinion lookups below and inside the same reserve. Never PACER.
    counsel_calls = counsel_ia = 0
    kept = (cl.budget, cl.failed, cl.truncated)
    try:
        start = cl.calls
        left = max(0, min(cl.budget - cl.calls,
                          lim["day"] - day_used - cl.calls - LIMIT_MARGIN - SEARCH_RESERVE - OPINION_RESERVE))
        if lookup_cap is not None:   # the calls kept for the search went to the feed gap's reads alone
            left = max(0, min(left, lookup_cap - cl.calls))
        # While a gap found within GAP_HOLD_DAYS has days left to read, counsel stands aside as the lookups do below.
        if g and not g.get("filled") and not g.get("gave_up") and gap_reads(g) and g.get("found", today) >= hold_from:
            left = 0
        cl.budget = cl.calls + (counsel.pass_cap(runs, now, dict(os.environ), left) if cl.token else 0)
        seen_texts: set[tuple[str, str]] = set()
        counsel_texts: list[dict] = []
        for t in ([{"case": e["case"], "doc": e["doc"], "date": e.get("date", ""), "text": e.get("text") or "",
                    "docket_id": e.get("docket_id")} for e in cl_entries.values() if e["kind"] == "cv"]
                  + docket_texts + [{"case": e["case"], "doc": e["doc"], "date": e["date"], "text": e.get("text") or ""}
                                    for e in gap_items if e.get("case")]):
            if t["text"] and (t["case"], t["doc"]) not in seen_texts:
                seen_texts.add((t["case"], t["doc"]))
                counsel_texts.append(t)
        res = counsel.run_pass(counsel.Context(
            data_dir=DATA, text_dir=texts.root, now=now, today=today, cl=cl,
            deadline=min(cl.deadline, time.monotonic() + int(os.environ.get("COUNSEL_SECONDS") or 150)),
            ia_max=int(os.environ.get("COUNSEL_IA_REQUESTS") or 60), note=note, log=log, docket_texts=counsel_texts,
            dockets=dockets, orders=orders + added_orders, opinions=opinions + added_opinions, motions=motions,
            feed=load("feed") if (DATA / "feed.json").exists() else [], case_judge=case_judge, env=dict(os.environ),
            # Through this module's http_get, so the tests' stand-in answers these requests too.
            fetch=lambda url, headers=None, timeout=45, max_bytes=None: http_get(url, headers, timeout, **({"max_bytes": max_bytes} if max_bytes else {}))))
        counsel_calls, counsel_ia = cl.calls - start, res.get("ia_requests", 0)
    except Exception as e:  # noqa: BLE001 - counsel data must never stop the pass's orders and opinions
        note.append(f"Counsel pass failed ({type(e).__name__}: {str(e)[:120]})")
        import traceback
        traceback.print_exc()
    finally:
        cl.budget, cl.failed, cl.truncated = kept

    # --- CourtListener addresses for opinions already in the data. These lookups leave a search's and an opinion
    # check's worth of the day's calls, or they spend the day down and the opinion checks wait for hours.
    cl.budget = min(cl.budget, cl.calls + max(0, lim["day"] - day_used - cl.calls - LIMIT_MARGIN - SEARCH_RESERVE - OPINION_RESERVE))
    # While a gap has days left to read, the lookups stand aside (for GAP_HOLD_DAYS from the day the gap was found). They
    # spend whatever a pass has left (about 70 calls a day, Dec. 3 to 6, 2026), and a day's read needs its calls in one
    # pass: on Dec. 14 and 15, 2026 the lookups took each pass's calls and one gap day a night was read.
    if g and cl.token and not g.get("filled") and not g.get("gave_up") and gap_reads(g) and g.get("found", today) >= hold_from:
        if cl.budget > cl.calls:
            note.append(f"Lookups wait for the feed gap's read ({cl.budget - cl.calls} calls kept)")
        cl.budget = min(cl.budget, cl.calls)
    if lookup_cap is not None:   # a gap filled on this pass: the lookups do not spend the calls that were kept for the search
        cl.budget = min(cl.budget, max(cl.calls, lookup_cap))
    linked, read = link_opinions(cl, opinions, link_checks, outcomes, today, texts) if cl.token else (0, 0)
    if linked:
        note.append(f"{linked} opinion links added")
    if read:
        note.append(f"{read} orders read for outcomes")
    if complete and cl.out_of_time:
        note.append("Time limit reached; remaining lookups continue next run")

    # --- coverage check for completed weekdays in the window
    orders.extend(added_orders)
    opinions.extend(added_opinions)
    # --- motion rulings: the motions written opinions filed as a bare "Order" decide, then each outcome read again where
    # the reader or the text on file changed (no network call; motion_rulings.py)
    try:
        named = motion_rulings.name_events(opinions, orders, wo_rows, texts, opinion_flags)
        reread = motion_rulings.reread(opinions, outcomes, wo_rows, texts, today, rules_on_motion, opinion_flags)
        if msg := motion_rulings.summary(reread, named):
            note.append(msg)
    except Exception as e:  # noqa: BLE001 - each row changes whole or not at all; the next pass reads the rest
        note.append(f"Motion rulings read failed ({type(e).__name__}: {str(e)[:120]})")
    # --- the counsel scorecard: the party that moved on each motion a written opinion decides, and the counsel of record
    # for the moving and the opposing party on the ruling's date (no network call; scorecard.py, methodology.html#scorecard).
    # After the counsel pass, which writes the counsel index it reads, and after the motion rulings, whose outcomes it scores.
    try:
        if msg := scorecard.run(DATA, opinions, outcomes, wo_rows, texts, today, rules_on_motion, opinion_flags):
            note.append(msg)
    except Exception as e:  # noqa: BLE001 - the scorecard is read again on the next pass; it never stops this one
        note.append(f"Scorecard failed ({type(e).__name__}: {str(e)[:120]})")
    d = dt.date.fromisoformat(window_from)
    while d < now.date():
        iso = d.isoformat()
        if d.weekday() < 5 and iso not in holidays:
            n = sum(1 for o in orders if o["date"] == iso)
            if n < LOW_COVERAGE:
                note.append(f"Low coverage on {iso}: {n} orders")
        d += dt.timedelta(days=1)

    # --- save
    orders.sort(key=lambda o: (o["date"], o.get("time", ""), o["case"], o["doc"]))
    opinions.sort(key=lambda o: (o["date"], o["case"], o["doc"]))
    counted = ""
    if op_ok or gi_done:
        # Orders come from the feed on every pass. Written opinions come from a CourtListener check that just finished (it
        # marks them the morning after filing), which counts the last working day before today, or else from GovInfo, which
        # posts about a day later, so a finished GovInfo listing counts through two working days back. Without this the date
        # froze at Oct. 20 while the CourtListener check timed out, and the site left out the opinions found after it.
        back = 1 if op_ok else 2
        d = now.date()
        while back:
            d -= dt.timedelta(days=1)
            if d.weekday() < 5 and d.isoformat() not in holidays:
                back -= 1
        counted = d.isoformat()
        if not op_ok:
            # An opinion GovInfo has posted shows its day is at least partly in, and hiding found opinions is worse than a
            # light last day: count through the newest day GovInfo has supplied (before today).
            counted = max([counted] + [o["date"] for o in opinions if o.get("src") == "govinfo" and o["date"] < today])
    if complete and now.weekday() < 5 and today not in holidays:
        through_row["date"] = today
    elif counted:
        through_row["date"] = max(through_row["date"], counted)
    # Written opinions arrive a day or more after orders (GovInfo posts them about a day and a half late), so they carry
    # their own date: the site counts opinions and opinion working days only through it. With one date for both, a finished
    # order search moved it to today and every judge's opinion rate counted days whose opinions were not in yet (Oct. 26, 2026).
    if counted:
        op_row = next((r for r in calendar if r["kind"] == "opinions_through"), None)
        if op_row is None:
            calendar.append(op_row := {"kind": "opinions_through", "date": counted})
        op_row["date"] = max(op_row["date"], counted)
    # Court pages beyond the docket: each section's submission dates (daily), court notices (every six hours), and
    # Fifth Circuit decisions in cases from this court (every pass). Read before the run log is written, so their notes are in it.
    jp = court_info.load_json(DATA / "judge_pages.json", {})
    sections = {j["code"]: (j.get("contact") or {}).get("section", "") for j in jp.get("judges", []) if j.get("code") in bench}
    for name, fn in (("submission_dates", lambda old: court_info.update_submission_dates(old, http_get, sections, now, note, holidays)),
                     ("notices", lambda old: court_info.update_notices(old, http_get, now, note)),
                     ("appeals", lambda old: court_info.update_appeals(old, http_get, now, note, cl_bulk.load(DATA)))):
        old = court_info.load_json(DATA / f"{name}.json", {})
        new = fn(old)
        if new is not old:
            court_info.save_json(DATA / f"{name}.json", new)
    # Counsel kept apart from counsel of record (methodology.html#counsel): the attorneys who argued Louisiana appeals in
    # the Fifth Circuit (its oral-argument feed, once a day; tied to a case here only through data/appeals.json), and the
    # leadership rosters on the court's MDL contacts pages (every 30 days, 10 seconds before each request, the court's
    # robots.txt crawl delay; only MDLs whose CM/ECF flag is on a case on file).
    for path, mod, fn in ((DATA / "counsel_appellate.json", counsel_appellate,
                           lambda old: counsel_appellate.update(old, http_get, now, note) if counsel_appellate.due(old, now) else old),
                          (DATA / "counsel_mdl.json", counsel_mdl,
                           lambda old: counsel_mdl.update(old, lambda url: (time.sleep(counsel_mdl.CRAWL_DELAY), http_get(url))[1],
                                                          now, note, counsel_mdl.inventory_flags(dockets), sleep=lambda s: None))):
        try:
            old = mod.load(path) if path.exists() else {}
            new = fn(old)
            if new != old:
                mod.save(path, new)
        except Exception as e:  # noqa: BLE001 - these pages never hold up the pass
            note.append(f"{path.stem} not updated ({type(e).__name__})")
    # The calendar too, before the run log is written, so its notes ("court calendar N proceedings ...") are in it.
    hearing_rows = update_hearings(load("hearings") if (DATA / "hearings.json").exists() else [], cl_entries, case_judge,
                                   judges, orders + opinions + motions, now, note,
                                   feed=[{"case": i["case"], "doc": i["doc"], "event": i["event"], "title": i["title"],
                                          "date": i["when"].date().isoformat(), "time": i["when"].strftime("%H:%M")}
                                         for i in rss_civil + saved_feed if i.get("case") and i.get("when")])
    # Trade secret and noncompete cases, from the docket details, docket text, motions, and opinion text on file.
    feed_rows = [{"case": i["case"], "doc": i["doc"], "event": i["event"], "title": i["title"],
                  "date": i["when"].date().isoformat() if i["when"] else today} for i in rss_civil + saved_feed if i.get("case")]
    ts_store = trade_secrets.Store(court_info.load_json(DATA / "trade_secrets.json", {}), today)
    ts_found = trade_secrets.read_results(ts_store, ts_results, base_case)
    titles = {r["case"]: r.get("title", "") for r in orders + opinions + motions + feed_rows if r.get("title")}
    trade_secrets.update(ts_store, dockets=dockets, case_judge=case_judge, titles=titles, now=now,
                         entries=[{"case": e["case"], "doc": e["doc"], "date": e["date"], "text": " ".join(e["events"]) + " " + (e.get("text") or "")}
                                  for e in cl_entries.values() if e["kind"] == "cv"] + docket_texts,
                         events=[{"case": r["case"], "doc": r["doc"], "date": r.get("date", ""), "event": r["event"]}
                                 for r in motions + feed_rows + orders],
                         text_index=texts.index, text_dir=texts.root,
                         opinion_dates={f"{o['case']}|{o['doc']}": o["date"] for o in opinions})
    # Trials: the court calendar's trial days, trial settings, the feed's trial entries, and bench-trial decisions with the
    # witnesses each names (no extra calls).
    old_trials = court_info.load_json(DATA / "trials.json", {})
    new_trials = trials.build(old_trials, hearings=hearing_rows, opinions=opinions, titles=titles, case_judge=case_judge,
                              entries=[{"case": r["case"], "doc": r["doc"], "date": r.get("date", ""), "event": r["event"]}
                                       for r in feed_rows + orders if r.get("case")],
                              text_dir=texts.root, today=today,
                              closed=court_info.load_json(DATA / "idb_trials.json", {}).get("rows", []))
    if new_trials != {k: old_trials.get(k) for k in new_trials}:
        court_info.save_json(DATA / "trials.json", new_trials)
    # Magistrate judges: referred cases, the opinions each signed, and settlement conferences with what the docket showed
    # afterward (no extra calls; the conference log is kept here after the feed drops its entries).
    mag_path = DATA / "magistrates.json"
    old_mag = court_info.load_json(mag_path, {})
    new_mag = magistrates.build(old_mag, data_dir=DATA, dockets=dockets, opinions=opinions, titles=titles, case_judge=case_judge,
                                entries=[{"case": r["case"], "doc": r["doc"], "date": r.get("date", ""), "event": r["event"]}
                                         for r in feed_rows + orders if r.get("case")],
                                judges=judges, text_index=texts.index, text_dir=texts.root,
                                pages=court_info.load_json(DATA / "magistrate_pages.json", {}),
                                feed_since=court_info.load_json(DATA / "case_activity.json", {}).get("feed_since", today), today=today)
    if not magistrates.same(new_mag, old_mag):
        magistrates.save(mag_path, new_mag)
    if do_search:
        note.append(f"Trade secret search {len(ts_results)} cases, {ts_found} with new signals")
    if ts_store.added and not ts_store.initial:
        note.append(f"{ts_store.added} trade secret or noncompete cases added")
    note.append(f"RSS {len(rss)} items ({len(rss_civil)} civil); CourtListener {cl.calls} calls")
    note.extend(sorted(set(cl.errors)))
    runs.append({"at": now.isoformat(timespec="minutes"), "from": window_from, "to": today,
                 "orders_added": len(added_orders), "opinions_added": len(added_opinions),
                 "pending": len(new_pending), "ok": not cl.errors and bool(rss or cl.calls),
                 "cl_calls": cl.calls, "searched": complete, "search_tried": do_search, "op_tried": do_opinions, "op_checked": op_ok,
                 "rss_ok": rss_ok, **({"gap_tried": True, "gap_days": gap_done, **({"gap_short": True} if gap_short else {})} if gap_tried else {}),
                 **({"counsel_calls": counsel_calls} if counsel_calls else {}), **({"counsel_ia": counsel_ia} if counsel_ia else {}),
                 **({"cl_paused_until": cl.paused_until.isoformat(timespec="minutes")} if cl.paused_until else {}),
                 "note": "; ".join(note), "pending_items": new_pending})
    runs = runs[-500:]
    for r in runs[:-1]:
        r.pop("pending_items", None)

    save("orders", orders)
    save("opinions", opinions)
    save("calendar", calendar)
    save("runs", runs)
    save("outcomes", sorted(outcomes.values(), key=lambda r: (r["case"], int(r["doc"]) if r["doc"].isdigit() else 0)))
    motions.sort(key=lambda m: (m["date"], m["case"], int(m["doc"]) if m["doc"].isdigit() else 0))
    save("motions", motions)
    feed = update_feed(load("feed") if (DATA / "feed.json").exists() else [], rss_civil + gap_items, case_judge, now)
    save("feed", feed)
    save_case_activity(update_case_activity(court_info.load_json(DATA / "case_activity.json", {}), feed,
                                            orders + opinions + motions, case_judge, now))
    save("hearings", hearing_rows)
    # Each judge's pending civil cases (data/pending.json): the FJC's list carried forward with the entries above. No network.
    try:
        pending_cases.update(DATA, today)
    except Exception as e:  # noqa: BLE001 - the pass's data matters more than the list; the next pass tries again
        print(f"pending cases not updated: {e}", file=sys.stderr)
    texts.write_index()
    # How each judge handles procedure (data/procedure.json): rulings not yet read, and the feed's hearing entries. No network.
    try:
        procedure.update(DATA, texts.root, today)
    except Exception as e:  # noqa: BLE001 - as above
        print(f"procedure not updated: {e}", file=sys.stderr)
    # The site's full-text opinion search reads an index of these texts (data/search/). Only its open segment is rebuilt,
    # and only when a text was added or changed.
    try:
        search_index.update(texts.root, DATA / "search", today)
    except Exception as e:  # noqa: BLE001 - the pass's data matters more than the index; the next pass tries again
        print(f"search index not updated: {e}", file=sys.stderr)
    # Authorities each opinion cites (data/citations.json), read only from texts not yet on file.
    try:
        citations.update(texts.root, DATA / "citations.json", today)
    except Exception as e:  # noqa: BLE001 - as above
        print(f"citations not updated: {e}", file=sys.stderr)
    # Which of this court's rulings its own opinions cite, by judge (data/court_cites.json), and each opinion's
    # readability counts (data/readability.json). No network; each skips a pass in which no text or opinion changed.
    try:
        court_cites.update(texts.root, DATA, DATA / "court_cites.json", today)
    except Exception as e:  # noqa: BLE001 - as above
        print(f"court citations not updated: {e}", file=sys.stderr)
    try:
        readability.update(texts.root, DATA / "readability.json", today)
    except Exception as e:  # noqa: BLE001 - as above
        print(f"readability not updated: {e}", file=sys.stderr)
    # Leads for the Splits page (data/split_candidates.json): sentences in new opinion texts that signal a
    # disagreement among this court's judges, printed to the run log. Never published; no network.
    try:
        split_candidates.update(texts.root, DATA, DATA / "split_candidates.json", today)
    except Exception as e:  # noqa: BLE001 - as above
        print(f"split candidates not updated: {e}", file=sys.stderr)
    court_info.save_json(DATA / "dockets.json", sorted(dockets.values(), key=lambda r: r["case"]))
    trade_secrets.save(DATA, ts_store, now)
    (DATA / "link_checks.json").write_text(json.dumps(dict(sorted(link_checks.items())), indent=0) + "\n")
    # Rewritten on every pass, so the site can show when the feed was last checked even when nothing new came in.
    paused_until = cl.paused_until or (paused if paused and paused > now else None)
    searched = now if complete else since
    (DATA / "status.json").write_text(json.dumps({
        "checked": now.isoformat(timespec="minutes"), "rss_items": len(rss), "rss_civil": len(rss_civil), "rss_ok": rss_ok,
        "searched": searched.isoformat(timespec="minutes") if searched else "",
        "cl_paused_until": paused_until.isoformat(timespec="minutes") if paused_until else "",
        "through": through_row["date"], "pending": len(new_pending)}, indent=1) + "\n")
    print(f"orders +{len(added_orders)}, opinions +{len(added_opinions)}, pending {len(new_pending)}; " + "; ".join(note))
    return 0


if __name__ == "__main__":
    sys.exit(main())
