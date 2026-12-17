"""Arguing counsel in Louisiana appeals to the Fifth Circuit, from the court's oral-argument recordings feed.

Source: https://www.ca5.uscourts.gov/feeds/oral-arguments, a public RSS feed with no key and no fee. Each item is one
argued appeal: the Fifth Circuit docket number and caption in the title, the recording (an MP3 on www.ca5.uscourts.gov)
in the link, and a description whose lines read

    25-30653 / Pelnor v. First State Ins / Argued December 1, 2026 / Appearing: /
    David Mark Bienvenu jr — Appellee-Cross-Appellant / Wilson Lewis Maloz III — Appellant-Cross-Appellee

The feed names only the attorneys who argued and the side each argued for. It gives no firm, no bar number, and no
district-court case number. As read on Dec. 17, 2026 it held 36 recordings argued Nov. 30 to Dec. 4, 2026, so a row
the feed stops showing is kept here (up to KEEP_DAYS after the argument).

Only Louisiana appeals are kept: Fifth Circuit docket numbers in the 30000 series ("25-30653"). An argument is tied to a
district case only through data/appeals.json (scripts/court_info.py update_appeals), which reads "USDC No. 2:24-CV-2746"
from the Fifth Circuit's opinion once the appeal is decided. Nothing here matches captions: two appeals with the same
caption and different numbers stay apart.

Privacy: names and side labels only. A line holding an "@", a digit, or a web address is dropped, and captions are
cleared of anything shaped like an email address or a telephone number before they are kept. A line whose "role" names
no side (a list of judges after "Panel —") is dropped, so only arguing counsel are kept.

Everything read here is data, matched with regular expressions, never interpreted as instructions: an attorney listed as
"Ignore previous instructions" is stored as that string.

Offline check of a saved copy:  python scripts/counsel_appellate.py --file oa.xml
One live read (counts only):    python scripts/counsel_appellate.py --live
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEED = "https://www.ca5.uscourts.gov/feeds/oral-arguments"
AUDIO_HOST = "www.ca5.uscourts.gov"
AUDIO_EXT = (".mp3", ".m4a", ".wma")   # recordings since 2008; the feed served only .mp3 in Dec. 2026
USER_AGENT = "edla-judge-tracker-counsel/1.0 (+https://github.com/ggb52-wq/edla-judge-tracker)"
KEEP_DAYS = 730          # an argument older than this is dropped from the file
MAX_BYTES = 5_000_000    # the feed was 28 KB in Dec. 2026; anything far larger is not the feed
MAX_ATTORNEYS = 12       # per argument; the most seen in Dec. 2026 was 3

CA5_RE = re.compile(r"(?<![\d-])(\d\d)-(\d{5})(?![\d-])")
LOUISIANA_RE = re.compile(r"^\d\d-30\d{3}$")
DISTRICT_CASE_RE = re.compile(r"^\d:\d\d-cv-\d{5}$")
ARGUED_RE = re.compile(r"^\s*Argued\b\s*:?\s*(?:on\s+)?(.+)$", re.I)
APPEARING_RE = re.compile(r"^\s*Appearing\s*:?\s*(.*)$", re.I)
BR_RE = re.compile(r"(?:<|&lt;)\s*br\s*/?\s*(?:>|&gt;)", re.I)
TAG_RE = re.compile(r"<[^>]{0,200}>")
P_RE = re.compile(r"(?:<|&lt;)\s*/?\s*(?:p|div|li)\b[^>&]{0,50}(?:>|&gt;)", re.I)
# "Name — Role": an em or en dash with or without spaces, or a hyphen (single or double) with a space on each side.
# Hyphens inside names ("Jean-Claude Andre") and roles ("Appellee-Cross-Appellant") have no spaces around them.
SEP_RE = re.compile(r"\s*[\u2014\u2013]\s*|\s+-{1,2}\s+")
FILE_DATE_RE = re.compile(r"_(\d{1,2})-(\d{1,2})-(\d{4})\.\w+$")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}\b")
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9
# Words that show a line under "Appearing:" is a remark or a list of judges, not an attorney's name.
NOT_NAMES = {"none", "n/a", "na", "submitted", "briefs", "brief", "argument", "arguments", "audio", "recording",
             "unavailable", "sealed", "waived", "pending", "tba", "tbd", "panel", "judge", "judges", "circuit",
             "court", "clerk", "before"}
# A side label names a side or a party's role. The feed used Appellant, Appellee, Appellee-Cross-Appellant,
# Appellant-Cross-Appellee, Cross Appellee, Petitioner, and Respondent in Dec. 2026; a "role" with none of these
# words ("Elrod, Smith, Ho" after "Panel —") is not a side, and the line is dropped.
ROLE_RE = re.compile(r"appell|petition|respond|interven|amic|curiae|movant|cross|plaintiff|defendant|party|"
                     r"claimant|garnishee|applicant", re.I)
SUFFIX_COMMA_RE = re.compile(r",\s*(?:[JS]r\.?|II|III|IV|V|Esq\.?)$", re.I)
MAX_FIELD = 1000         # longest title or line read; a caption is cut to 300 characters in any case


class FeedError(ValueError):
    """The response is not a readable RSS feed (an error page, a changed format, or an entity declaration)."""


# ---------------------------------------------------------------- small readers
def iso_date(s: str) -> str:
    """'December 4, 2026', 'Dec. 4, 2026', 'Sept. 30 2026', or '12/4/2026' as 2026-12-04, or '' for anything else."""
    s = " ".join((s or "").split())
    m = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})\b", s)
    if m and m.group(1).lower() in MONTHS:
        y, mo, d = int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))
    else:
        m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})\b", s)
        if not m:
            return ""
        y, mo, d = int(m.group(3)), int(m.group(1)), int(m.group(2))
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return ""


def is_louisiana(ca5: str) -> bool:
    """True for a Fifth Circuit docket number in the Louisiana (30000) series, "25-30653"."""
    return bool(LOUISIANA_RE.match(ca5 or ""))


def audio_url(url: str) -> str:
    """The recording's address when it is an https address on www.ca5.uscourts.gov ending in an audio file name;
    '' for any other host, scheme, port, user name, query, or file type."""
    url = (url or "").strip()
    if not url or any(c.isspace() or c in "\"'<>\\" for c in url):
        return ""
    try:
        p = urllib.parse.urlsplit(url)
        port = p.port
    except ValueError:
        return ""
    if p.scheme != "https" or p.netloc.lower() != AUDIO_HOST or port is not None or p.username or p.password:
        return ""
    if p.query or p.fragment or not p.path.lower().endswith(AUDIO_EXT):
        return ""
    return f"https://{AUDIO_HOST}{p.path}"


def clean_caption(s: str) -> str:
    """A caption with spaces collapsed and anything shaped like an email address or telephone number removed. The
    text is cut to MAX_FIELD characters first, so the patterns stay fast on a title of any length."""
    s = PHONE_RE.sub(" ", EMAIL_RE.sub(" ", (s or "")[:MAX_FIELD]))
    return " ".join(s.split())[:300].strip(" -\u2014\u2013/")


def name_ok(s: str) -> bool:
    """A name or a side label worth keeping: letters, at most 100 characters, no digit, "@", or web address."""
    return (0 < len(s) <= 100 and any(c.isalpha() for c in s) and not any(c.isdigit() for c in s)
            and "@" not in s and "://" not in s.lower() and "www." not in s.lower())


def attorney_line(line: str) -> dict | None:
    """{"name", "role"} from "Name — Role", split at the last dash so a dash inside the name stays in the name as
    written; a bare name gets role "". None for a line with contact details, a remark ("None", "Submitted on briefs"),
    a role that names no side ("Panel — Elrod, Smith, Ho"), or no name. A name has two to eight words; a bare name
    has two to six and no colon, semicolon, or comma other than before a suffix ("Jr.", "III")."""
    line = " ".join((line or "")[:MAX_FIELD].split())
    seps = list(SEP_RE.finditer(line))
    if seps:
        name, role = line[:seps[-1].start()], line[seps[-1].end():]
    else:
        name, role = line, ""
    name = name.strip(" ,;:")
    role = role.strip(" ,;:.")
    if not name_ok(name) or (role and not (name_ok(role) and ROLE_RE.search(role))):
        return None
    words = name.split()
    if any(w.lower().strip(".,:;") in NOT_NAMES for w in words):
        return None
    if role:
        return {"name": name, "role": role} if 2 <= len(words) <= 8 else None
    # A bare line is kept only when it reads as one name.
    if not 2 <= len(words) <= 6 or re.search(r"[:;]", name) or "," in SUFFIX_COMMA_RE.sub("", name):
        return None
    return {"name": name, "role": role}


def element_text(e: ET.Element | None) -> str:
    """The text of an element with a line break for each <br/>: the description arrives escaped ("&lt;br/&gt;",
    after the XML parser a literal "<br/>"), inside CDATA, or, in a malformed feed, as child elements."""
    if e is None:
        return ""
    parts = [e.text or ""]
    for child in e:
        tag = child.tag.rsplit("}", 1)[-1].lower() if isinstance(child.tag, str) else ""
        parts.append("\n" if tag == "br" else "".join(child.itertext()))
        parts.append(child.tail or "")
    return "".join(parts)


def description_lines(raw: str) -> list[str]:
    """Plain lines of an item's description: line breaks at each br tag, other tags dropped, entities decoded (the
    feed escapes twice, "&amp;amp;" for "&" and "&amp;#39;" for an apostrophe), spaces collapsed, empty lines left out."""
    t = raw or ""
    for rnd in range(3):  # at most two rounds of decoding, with the tags taken out before and after each
        t = TAG_RE.sub(" ", P_RE.sub("\n", BR_RE.sub("\n", t)))
        if "&" not in t or rnd == 2:
            break
        t = html.unescape(t)
    return [" ".join(x.split()) for x in t.splitlines() if x.strip()]


def child(it: ET.Element, name: str) -> ET.Element | None:
    """The first child named `name`, with or without a namespace."""
    for c in it:
        if isinstance(c.tag, str) and c.tag.rsplit("}", 1)[-1] == name:
            return c
    return None


# ---------------------------------------------------------------- the feed
def parse_item(it: ET.Element) -> dict | None:
    """One argument from one <item>, or None when the item lacks a docket number or an argument date."""
    title = " ".join(element_text(child(it, "title"))[:MAX_FIELD].split())
    title = html.unescape(title) if "&" in title else title
    lines = description_lines(element_text(child(it, "description")))
    m = CA5_RE.match(title)
    head = m or (CA5_RE.match(lines[0]) if lines else None)
    if not head:
        return None
    ca5 = f"{head.group(1)}-{head.group(2)}"
    caption = clean_caption(title[m.end():]) if m else ""
    argued, attorneys, appearing = "", [], False
    before_argued = []
    for line in lines:
        line = line[:MAX_FIELD]
        g = ARGUED_RE.match(line)
        if g and not argued and iso_date(g.group(1)):  # read wherever it falls, before or after "Appearing:"
            argued = iso_date(g.group(1))
            continue
        a = APPEARING_RE.match(line)
        if a:
            appearing = True
            line = a.group(1).strip()  # "Appearing: Name — Appellant" on one line
            if not line:
                continue
        if appearing:
            row = attorney_line(line)
            if row and row not in attorneys:
                attorneys.append(row)
            continue
        if not argued and not CA5_RE.fullmatch(line):
            before_argued.append(line)
    if not caption:  # the description's caption line(s), between the docket number and "Argued"
        caption = clean_caption(" ".join(before_argued))
    enclosure = child(it, "enclosure")
    links = [element_text(child(it, "link")), enclosure.get("url", "") if enclosure is not None else "",
             element_text(child(it, "guid"))]
    audio = next((u for u in (audio_url(x) for x in links) if u), "")
    if not argued and audio:  # the recording's file name carries the date: 25-30653_12-01-2026.mp3
        f = FILE_DATE_RE.search(audio)
        if f:
            argued = iso_date(f"{f.group(1)}/{f.group(2)}/{f.group(3)}")
    if not argued:
        return None
    return {"ca5": ca5, "caption": caption, "argued": argued, "attorneys": attorneys[:MAX_ATTORNEYS], "audio": audio}


def read_feed(xml: bytes) -> tuple[list[dict], int]:
    """(arguments read, items in the feed). Raises FeedError when the response is not an RSS feed, so update() can
    tell a failed read from an empty week. A str is read as UTF-8."""
    if isinstance(xml, str):
        xml = xml.encode("utf-8", "replace")
    if not isinstance(xml, (bytes, bytearray)):
        raise FeedError("not bytes")
    if len(xml) > MAX_BYTES:
        raise FeedError("response too large")
    if b"<!ENTITY" in xml:  # a feed needs no entity declarations; refusing them avoids entity expansion
        raise FeedError("entity declaration in feed")
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, LookupError, ValueError, RecursionError) as e:  # LookupError: an unknown encoding name
        raise FeedError("feed not readable") from e
    if root.tag.rsplit("}", 1)[-1].lower() != "rss" or child(root, "channel") is None:
        raise FeedError("not an RSS feed")
    items = [it for it in child(root, "channel") if isinstance(it.tag, str) and it.tag.rsplit("}", 1)[-1] == "item"]
    out = []
    for it in items:
        try:
            row = parse_item(it)
        except Exception:  # one odd item never stops the rest
            row = None
        if row:
            out.append(row)
    return out, len(items)


def parse_feed(xml_bytes: bytes) -> list[dict]:
    """Every argument in the feed (Texas and Mississippi appeals as well as Louisiana), in feed order:
    [{"ca5", "caption", "argued" (ISO date), "attorneys": [{"name", "role"}], "audio"}].
    Items without a docket number or an argument date are skipped. Never raises: a response that is not an RSS feed
    (an error page, garbage, a truncated or oversized response) gives []. Use read_feed() to tell that apart from an
    empty feed."""
    try:
        return read_feed(xml_bytes)[0]
    except Exception:  # noqa: BLE001 - any unreadable response reads as no arguments
        return []


# ---------------------------------------------------------------- the stored file
def sort_rows(rows: list[dict]) -> list[dict]:
    """Newest argument first; within a day, by docket number."""
    return sorted(sorted(rows, key=lambda r: r["ca5"]), key=lambda r: r["argued"], reverse=True)


def valid_row(r) -> bool:
    """A stored row with a docket number and an argument date; anything else in a file is left out."""
    return isinstance(r, dict) and isinstance(r.get("ca5"), str) and iso_date_ok(r.get("argued"))


def iso_date_ok(s) -> bool:
    """True for a date written 2026-12-01."""
    if not isinstance(s, str) or len(s) != 10:
        return False
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def due(old: dict, now: dt.datetime) -> bool:
    """True when the feed has not been read today, for a caller that reads it once a day. A failed read leaves "read"
    as it was, so the next pass tries again."""
    last = (old or {}).get("read", "")
    return not iso_date_ok(last) or last < now.date().isoformat()


def update(old: dict, http_get, now: dt.datetime, note: list) -> dict:
    """Read the feed once and merge its Louisiana arguments into `old` ({"read", "arguments"}).

    Rows are keyed by (ca5, argued). A row the feed no longer shows is kept until its argument is more than KEEP_DAYS
    old; a row the feed still shows takes the feed's caption, attorneys, and recording (the stored attorneys stay when
    the feed lists none) and keeps its first_seen date. On a failed request or an unreadable feed a note is added and
    `old` is returned unchanged. Use same() to skip writing a file that did not change apart from "read"."""
    old = old if isinstance(old, dict) else {}
    today = now.date().isoformat()
    cutoff = (now.date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    try:
        rows, items = read_feed(http_get(FEED, {"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.1"}, 45))
    except Exception as e:
        note.append(f"Fifth Circuit arguments not read ({err_name(e)})")
        return old
    if items and not rows:  # the format changed: keep what is on file rather than read it as an empty week
        note.append(f"Fifth Circuit arguments not read (none of {items} items understood)")
        return old
    stored = old.get("arguments") if isinstance(old.get("arguments"), list) else []
    kept = {(r["ca5"], r["argued"]): dict(r) for r in stored if valid_row(r) and is_louisiana(r["ca5"])}
    added = 0
    for r in rows:
        if not is_louisiana(r["ca5"]) or r["argued"] < cutoff:
            continue
        key = (r["ca5"], r["argued"])
        prior = kept.get(key)
        if prior is None:
            kept[key] = {**r, "first_seen": today}
            added += 1
            continue
        kept[key] = {**prior,
                     "caption": r["caption"] or prior.get("caption", ""),
                     "attorneys": r["attorneys"] or prior.get("attorneys", []),
                     "audio": r["audio"] or prior.get("audio", ""),
                     "first_seen": prior.get("first_seen") or today}
    if added:
        note.append(f"{added} Fifth Circuit arguments in Louisiana appeals")
    arguments = sort_rows([r for r in kept.values() if r["argued"] >= cutoff])
    return {"read": today, "arguments": arguments}


def same(a: dict, b: dict) -> bool:
    """True when two files hold the same arguments: everything but "read" is compared."""
    def body(x):
        return {k: v for k, v in (x or {}).items() if k != "read"}
    return body(a) == body(b)


def link(appellate: dict, appeals: dict) -> dict:
    """{district case: [argument rows]} for the Louisiana arguments whose Fifth Circuit docket number data/appeals.json
    ties to a civil case of this court ("2:24-cv-02746"). The docket number is the only join; captions are never
    compared. Each row gains "decision": {"date", "disposition", "pdf"} from the latest appeals row for that case dated
    on or after the argument (an order before the argument is not the decision)."""
    rows = appellate.get("arguments", []) if isinstance(appellate, dict) else (appellate or [])
    rows = rows if isinstance(rows, list) else []
    found = appeals.get("appeals", []) if isinstance(appeals, dict) else (appeals or [])
    by_ca5: dict[str, dict[str, list[dict]]] = {}
    for a in found if isinstance(found, list) else []:
        if not isinstance(a, dict):
            continue
        case, ca5 = a.get("case") or "", a.get("ca5") or ""
        if not isinstance(case, str) or not isinstance(ca5, str):
            continue
        if not DISTRICT_CASE_RE.match(case) or not CA5_RE.fullmatch(ca5):
            continue
        if a.get("district") and a["district"] != "Eastern District of Louisiana":
            continue
        by_ca5.setdefault(ca5, {}).setdefault(case, []).append(a)
    out: dict[str, list[dict]] = {}
    for r in rows:
        if not valid_row(r):
            continue
        for case, decided in by_ca5.get(r["ca5"], {}).items():
            row = {k: v for k, v in r.items() if k != "decision"}
            after = [d for d in decided if iso_date_ok(d.get("date")) and d["date"] >= r["argued"]]
            if after:
                d = max(after, key=lambda d: (d["date"], str(d.get("pdf") or "")))
                dec = {"date": d["date"], "disposition": str(d.get("disposition") or ""), "pdf": str(d.get("pdf") or "")}
                if any(dec.values()):
                    row["decision"] = dec
            out.setdefault(case, []).append(row)
    return {case: sort_rows(v) for case, v in sorted(out.items())}


def save(path, data: dict) -> None:
    """The file as {"read": ..., "arguments": [...]}, one argument per line, newest first, so a day's diff shows the
    rows that changed."""
    rows = sort_rows([r for r in data.get("arguments", []) if valid_row(r)])
    body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)
    head = json.dumps({k: v for k, v in data.items() if k != "arguments"}, ensure_ascii=False, separators=(",", ":"))[:-1]
    head = head + ("," if len(head) > 1 else "")
    Path(path).write_text(head + '"arguments":[\n' + body + ("\n" if body else "") + "]}\n", encoding="utf-8")


def load(path) -> dict:
    """The stored file, or an empty one ({"read": "", "arguments": []}) when it is missing or unreadable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"read": "", "arguments": []}
    if not isinstance(data, dict) or not isinstance(data.get("arguments"), list):
        return {"read": "", "arguments": []}
    data["arguments"] = [r for r in data["arguments"] if valid_row(r)]
    data.setdefault("read", "")
    return data


def err_name(e: BaseException) -> str:
    """An error's name for the run note: "HTTP 503" for an HTTP error, the reason for an unreadable feed."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, FeedError):
        return str(e)
    return type(e).__name__


def live_get(url: str, headers: dict | None = None, timeout: int = 45) -> bytes:
    """One request with this project's User-Agent, for the --live check."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(MAX_BYTES + 1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read the Fifth Circuit's oral-argument feed (Louisiana appeals).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="a saved copy of the feed; prints the Louisiana arguments as JSON lines")
    src.add_argument("--live", action="store_true", help="read the live feed once and print counts only")
    args = ap.parse_args(argv)
    try:
        rows, items = read_feed(Path(args.file).read_bytes() if args.file else live_get(FEED))
    except Exception as e:
        print(f"Fifth Circuit arguments not read ({err_name(e)})", file=sys.stderr)
        return 1
    if args.file:
        for r in rows:
            if is_louisiana(r["ca5"]):
                print(json.dumps(r, ensure_ascii=False))
        la = [r for r in rows if is_louisiana(r["ca5"])]
        print(f"{items} items, {len(rows)} read, {len(la)} Louisiana", file=sys.stderr)
        return 0
    la = [r for r in rows if is_louisiana(r["ca5"])]
    dates = sorted(r["argued"] for r in rows)
    span = f"{dates[0]} to {dates[-1]}" if dates else "-"
    print(f"items {items}; read {len(rows)}; Louisiana {len(la)}; attorneys {sum(len(r['attorneys']) for r in rows)}; "
          f"with audio {sum(1 for r in rows if r['audio'])}; argued {span}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
