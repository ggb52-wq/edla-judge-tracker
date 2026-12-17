"""Court-appointed leadership counsel in this court's multidistrict litigation, read from the court's MDL "Contacts"
pages (https://www.laed.uscourts.gov/case-information/mdl-mass-class-action/<slug>-contacts).

Each Contacts page is a Drupal "quicktabs" view: one tab per role ("Plaintiffs' Liaison Counsel", "Defense Steering
Committee"), all tabs served in one response. A lawyer has no element of his own: a record is a run of lines (name,
an optional role tag such as "(Co-Lead Counsel)" or ", Chair", the firm, address lines, phone, fax, email), held in an
<li>, a <td>, or plain <div> lines; one <td> can hold several records (Pool Products). Some tabs are two-column
tables, the client on the left and its counsel on the right. Firm names are sometimes escaped twice ("Katz &amp;amp;
Cotlar"), so text is unescaped twice.

What is kept: the role (tab label or a heading inside the tab), each attorney's name, the firm or agency line that
follows the name, the role tag, and the client from a client|counsel table. What is never kept: email addresses,
telephone and fax numbers, street addresses, and anything on the Chambers tab (court staff). An address after a firm
or client name ("Jones Walker LLP, Suite 5100") is cut off, and every string returned passes one last check
(_private()) or is left out. A firm is never inferred from an email domain. The pages carry no dates, and some are years out of date (the Deepwater Horizon page still lists
a firm that dissolved in 2014), so the site shows a roster as leadership "as posted by the court", never as counsel of
record in any member case.

The court's robots.txt sets "Crawl-delay: 10", so update() waits 10 seconds between requests, and each page is read at
most once every 30 days. Only MDLs with member cases on file (their CM/ECF flag in data/dockets.json) are read. At
most MAX_PAGE characters of a page are read, and every pattern is bounded, so an odd or hostile page is read quickly.

Everything read here is data, matched with regular expressions, never interpreted as instructions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

COURT = "https://www.laed.uscourts.gov"
CONTACTS = COURT + "/case-information/mdl-mass-class-action/{}-contacts"
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "counsel_mdl.json"
USER_AGENT = "edla-judge-tracker-counsel/1.0 (+https://github.com/ggb52-wq/edla-judge-tracker)"
REREAD_DAYS = 30           # a Contacts page is read at most once in this many days
RETRY_HOURS = 24           # after a failed read, the page is not asked for again within this many hours
CRAWL_DELAY = 10           # seconds between requests, from the court's robots.txt
MAX_PAGE = 2_000_000       # characters of a page read; the Contacts pages were 28 to 47 KB in Dec. 2026

# The MDLs the site can tie to its cases. `flag` is the CM/ECF case flag the court puts on member cases (the "flags"
# list in data/dockets.json); an MDL without a known flag is parsed when asked but tied to no member case.
MDLS = [
    {"slug": "oilspill", "mdl": "10-md-2179", "flag": "OIL_SPILL",
     "title": 'Oil Spill by the Oil Rig "Deepwater Horizon" in the Gulf of Mexico, on April 20, 2010'},
    {"slug": "taxotere", "mdl": "16-md-2740", "flag": "TAXOTERE",
     "title": "Taxotere (Docetaxel) Products Liability Litigation"},
    {"slug": "taxotere-eye", "mdl": "22-md-3023", "flag": "TAXOTERE_EYE",
     "title": "Taxotere (Docetaxel) Eye Injury Products Liability Litigation"},
    {"slug": "xarelto", "mdl": "14-md-2592", "flag": None,
     "title": "Xarelto (Rivaroxaban) Products Liability Litigation"},
    {"slug": "drywall", "mdl": "09-md-2047", "flag": None,
     "title": "Chinese-Manufactured Drywall Products Liability Litigation"},
]
BY_SLUG = {m["slug"]: m for m in MDLS}

# Tabs and headings kept: those naming counsel or a committee of counsel. Chambers (court staff), the claims
# administrator, an ombudsman, and vendors' customer service are left out.
KEEP_RE = re.compile(r"counsel|committee|liaison|coordinat|steering|\blead\b|chair|executive|attorneys?\b", re.I)
SKIP_RE = re.compile(r"chambers|clerk|staff|judge|court reporter|courtroom|administrator|ombuds|special master|mediator|"
                     r"customer|lexis|settlement program|vendor", re.I)

# ---------------------------------------------------------------- line classes
STATES = ("AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|"
          "OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|D\\.\\s?C\\.|Alabama|Alaska|Arizona|Arkansas|California|"
          "Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|"
          "Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|"
          "New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|"
          "South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming")
# A contact line. "Direct", "Cell", "Mobile", and "Toll free" count only before a colon or a number, so a heading
# such as "Direct Purchaser Plaintiffs' Liaison Counsel:" (Pool Products) is not taken for a phone line.
CONTACT_RE = re.compile(
    r"@|\bwww\.|https?://|mailto:|\.(?:com|net|org|gov|us|edu)\b"
    r"|^\s*(?:phone|ph|tel|telephone|fax|facsimile|telefax|telecopier|e-?mail)\b"
    r"|^\s*(?:cell|mobile|direct|toll[- ]free)\b(?:\s+(?:dial|line|phone|number|no\.?))?\s*[:#(+\d]"
    r"|\(?\b\d{3}\)?[\s.\-]*\d{3}[\s.\-]+\d{4}\b|\bnot available\b|\bTTY\b", re.I)
ZIP_RE = re.compile(r"\b\d{5}(?:-\d{4})?\b")
PO_BOX_RE = re.compile(r"^\s*(?:p\.?\s*o\.?\s*box|post office box|box\s+\d)", re.I)
CITY_STATE_RE = re.compile(r"^[^\W\d_][\w.'’ -]*,\s*(?:" + STATES + r")\.?\s*$")
STREET_RE = re.compile(
    r"\b(?:Suite|Ste|Floor|Room|Rm|Building|Bldg|Tower|Plaza|Center|Centre|Street|Avenue|Ave|Boulevard|Blvd|Road|Rd|"
    r"Drive|Parkway|Pkwy|Highway|Hwy|Lane|Place|Square|Circle|Terrace|Expressway|Freeway|Office Park|Corporate Park)"
    r"\b\.?", re.I)
# Part of a street address anywhere in a line: a street number before a street word ("100 Main Street",
# "1100 Poydras St."), a suite, floor, or room number, "3rd Floor", "#200", or a post office box or drawer.
ADDR_ANY_RE = re.compile(
    r"\b\d+[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[\w.'’-]+\s+){0,4}?(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|"
    r"Dr|Parkway|Pkwy|Highway|Hwy|Lane|Ln|Place|Pl|Square|Sq|Circle|Court|Ct|Terrace|Way|Plaza|Center|Centre|Tower|"
    r"Building|Bldg|Expressway|Freeway)\b"
    r"|\b(?:Suite|Ste|Floor|Fl|Room|Rm|Unit|Bldg|Building)\b\.?\s*#?\s*\d"
    r"|\b\d+(?:st|nd|rd|th)\s+(?:Floor|Fl)\b|#\s*\d"
    r"|\bp\.?\s*o\.?\s*(?:box|drawer)\b|\bpost office (?:box|drawer)\b", re.I)
ENTITY = (r"(?:L\.?\s?L\.?\s?[PC]|P\.?\s?L\.?\s?L\.?\s?C|A\.?\s?P\.?\s?L\.?\s?C|P\.?\s?L\.?\s?C|A\.?\s?P\.?\s?C|"
          r"P\.?\s?[CA]|LTD|Inc|Corp)\.?")
FIRM_RE = re.compile(
    r"&|\b" + ENTITY + r"(?![A-Za-z])|\b(?:Law|Legal|Lawyers?|Attorneys?|Associates|Chartered|Department|Dept|Office|"
    r"Offices|Division|Branch|Agency|Commission|Bureau|Attorney General|United States|State of|City of|Parish|"
    r"County|Company|Group|Firm|Partners)\b", re.I)
ROLE_WORD_RE = re.compile(r"\b(?:COUNSEL|COMMITTEE|LIAISON|STEERING|COORDINAT\w*|LEAD|CHAIR\w*|EXECUTIVE)\b")
TITLE_HEAD_RE = re.compile(r"[^\W\d_][\w’'./ -]*\b(?:Counsel|Committee|Liaison|Chair)s?:?")
TAG_PAREN_RE = re.compile(r"\s*\(([^()]{1,60})\)\s*$")
TAG_COMMA_RE = re.compile(r",\s*((?:Co-|Vice[- ])?Chair(?:man|woman|person)?|ex[- ]officio|(?:Co-)?Lead Counsel|"
                          r"Liaison Counsel)\s*$", re.I)
TAG_ONLY_RE = re.compile(r"^\(([^()]{1,60})\)$|^(?:Co-|Vice[- ])?Chair(?:man|woman|person)?$|^ex[- ]officio$", re.I)
AG_RE = re.compile(r"^((?:[A-Z][a-z]+\s+){0,3}Attorney General)\s+(.+)$")
HONORIFIC_RE = re.compile(r"^(?:The\s+)?(?:Dr|Mr|Mrs|Ms|Hon|Honorable)\.?\s+")
SUFFIX_RE = re.compile(r"(?:,\s*|\s+)(?:[JS]r\.?|II|III|IV|VI?|Esq\.?|Esquire|T\.\s?A\.)$")
ESQ_RE = re.compile(r"(?:,\s*|\s+)(?:Esq\.?|Esquire)$")
NICK_RE = re.compile(r"\s*[\"“”][^\"“”]{1,24}[\"“”]")
PARTICLES = {"de", "del", "della", "der", "den", "da", "di", "du", "la", "le", "van", "von", "y", "dos", "das", "bin",
             "al", "el", "st.", "ste."}
NOT_NAME = {"service", "services", "customer", "office", "offices", "department", "division", "branch", "center",
            "centre", "committee", "counsel", "settlement", "program", "administrator", "claims", "group", "contacts",
            "contact", "additional", "section", "chambers", "court", "judge", "clerk", "manager", "assistant",
            "information", "attorney", "attorneys", "law", "legal", "firm", "plaintiffs", "plaintiff", "defendants",
            "defendant", "liaison", "steering", "lead", "government", "interests", "states", "resolution", "llc",
            "llp", "inc", "company", "phone", "fax", "email", "suite", "floor", "street", "avenue", "box"}
SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to"}


def err_name(e: BaseException) -> str:
    """An error's name for the run note, with the status for an HTTP error ("HTTP 503")."""
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def page_url(slug: str) -> str:
    return CONTACTS.format(slug)


def _clean(text: str) -> str:
    """Text unescaped a second time (the court's pages escape some ampersands twice), spaces collapsed."""
    return " ".join(html.unescape(text or "").replace("\xa0", " ").split())


def _contact(t: str) -> bool:
    return bool(CONTACT_RE.search(t))


def _addr_strict(t: str) -> bool:
    """An address line by its shape: a street number, a post office box, a ZIP code, or 'City, ST'."""
    if re.match(r"\d", t) or PO_BOX_RE.match(t) or ZIP_RE.search(t):
        return True
    return bool(CITY_STATE_RE.match(t)) and not FIRM_RE.search(t)


def _addr_loose(t: str) -> bool:
    """A building or street line ("One Houston Center", "Renaissance Tower"), never a firm line."""
    return bool(STREET_RE.search(t)) and not FIRM_RE.search(t)


def _name_token(tok: str) -> str:
    """'initial', 'word', 'particle', or '' for a token that cannot be part of a person's name."""
    if tok.lower() in PARTICLES:
        return "particle"
    if re.fullmatch(r"(?:[^\W\d_]\.){1,3}", tok) and tok[0].isupper():
        return "initial"
    if len(tok) == 1 and tok.isalpha() and tok.isupper():
        return "initial"
    if not re.fullmatch(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*\.?", tok):
        return ""
    if tok[0].isupper() or re.fullmatch(r"[a-z]{1,3}[A-Z]\S*", tok) or re.fullmatch(r"[dD]['’]\S+", tok):
        return "word"
    return ""


def _person(name: str) -> bool:
    """True when a line reads as one person's name: two to five name tokens, at least two of them words, an optional
    suffix (Jr., III) and nickname in quotes, and nothing a firm, an address, or a heading carries."""
    s = NICK_RE.sub(" ", name or "")
    while True:
        t = SUFFIX_RE.sub("", s.strip())
        if t == s.strip():
            break
        s = t
    s = s.strip()
    if not s or re.search(r"[\d@&/:;()\[\]{}<>#|=+*_,!?\"“”]", s) or FIRM_RE.search(s) or _contact(s):
        return False
    toks = s.split()
    if not 2 <= len(toks) <= 5:
        return False
    words = 0
    for tok in toks:
        kind = _name_token(tok)
        if not kind or tok.lower().strip(".") in NOT_NAME:
            return False
        words += kind == "word"
    return words >= 2


def _split_name(line: str) -> tuple[str, str | None]:
    """A name line as (name, tag): '(Co-Lead Counsel)' and ', Chair' become the tag, as does a title before the name
    ('Alabama Attorney General Luther Strange'). 'Dr.', 'Esq.', and a stray final period ('Coan.') are dropped."""
    s = re.sub(r"\s+,", ",", _clean(line)).strip(" ,;:")
    tags = []
    for _ in range(2):
        m = TAG_PAREN_RE.search(s) or TAG_COMMA_RE.search(s)
        if not m:
            break
        tags.insert(0, " ".join(m.group(1).split()))
        s = s[:m.start()].strip(" ,;:")
    m = AG_RE.match(s)
    if m:
        tags.insert(0, m.group(1))
        s = m.group(2)
    s = HONORIFIC_RE.sub("", s)
    s = ESQ_RE.sub("", s).strip(" ,")
    last = s.split()[-1] if s.split() else ""
    if last.endswith(".") and len(last) > 3 and last.rstrip(".").lower() not in ("jr", "sr", "esq"):
        s = s[:-1]
    return s, ("; ".join(tags) or None)


def _address_part(t: str) -> bool:
    """A comma-separated part of a line that is an address: a street, building, suite, box, or ZIP code. A state
    code alone is not one ("Grant & Eisenhofer, PA" is a professional association)."""
    t = t.strip()
    return bool(re.match(r"\d", t) or _addr_strict(t) or _addr_loose(t) or ADDR_ANY_RE.search(t))


def _cut_address(s: str) -> str:
    """A firm or client line without the address that follows it after a comma ('Jones Walker LLP, Suite 5100' gives
    'Jones Walker LLP'; 'Adams & Reese, One Shell Square' and 'Adams & Reese, New Orleans, LA' give 'Adams & Reese'),
    or '' when the line opens with one."""
    parts = s.split(",")
    for i, part in enumerate(parts):
        if _address_part(part) or (i and _addr_strict(",".join(parts[i:]).strip())):
            return ",".join(parts[:i]).strip(" ,;:")
    return s


def _private(s) -> bool:
    """True when a string holds anything shaped like an email address, a web address, a telephone number, or part of
    a street address. Every string the reader returns passes this check, or it is left out."""
    return isinstance(s, str) and bool(CONTACT_RE.search(s) or ZIP_RE.search(s) or ADDR_ANY_RE.search(s)
                                       or re.match(r"\s*\d+\s+\S", s))


def _clean_firm(line: str, names: list[str]) -> str | None:
    """The firm line as shown, without a building or suite after the entity name ('GREENBERG TRAURIG, LLP Terminus
    200' gives 'GREENBERG TRAURIG, LLP'), without an address after a comma, and without any phone or email that
    shares the line. None when the line is the attorney's own name repeated, or when what is left still holds
    contact or address text."""
    s = _clean(line).strip(" ,;:")
    m = CONTACT_RE.search(s)
    if m:
        s = s[:m.start()].strip(" ,;:")
    m = re.match(r"^(.*?\b(?:L\.?\s?L\.?\s?P|L\.?\s?L\.?\s?C|P\.?\s?L\.?\s?L\.?\s?C|A\.?\s?P\.?\s?L\.?\s?C|P\.?\s?L\.?\s?C|"
                 r"P\.\s?C|P\.\s?A|LTD|Inc)\b\.?)\s+\S.*\d", s, re.I)
    if m:
        s = m.group(1)
    s = _cut_address(s)
    if not 3 <= len(s) <= 160 or re.match(r"\d", s) or _private(s):
        return None
    key = re.sub(r"[^a-z]", "", s.lower())
    if any(key == re.sub(r"[^a-z]", "", n.lower()) for n in names):
        return None
    return s


def _heading(t: str) -> bool:
    """A role heading written as text: 'SANOFI DEFENDANTS' LEAD COUNSEL' or 'Defendants' Liaison Counsel:'. Firm
    names ('SHOOK HARDY & BACON'), and names with a tag ('JOHN DOE, LEAD COUNSEL'), are not headings."""
    if len(re.sub(r"[^A-Za-z]", "", t)) < 6 or FIRM_RE.search(t) or _contact(t) or "," in t or t.rstrip().endswith(")"):
        return False
    if t == t.upper() and ROLE_WORD_RE.search(t):
        return True
    return bool(TITLE_HEAD_RE.fullmatch(t)) and len(t.split()) <= 8


def _role(t: str) -> str:
    """A heading for display: capitals turned to title case, tokens with digits ('505(B)(2)') kept as written."""
    t = _clean(t).rstrip(":").strip()
    if t != t.upper():
        return t
    out = []
    for i, w in enumerate(t.split()):
        if re.search(r"\d", w):
            out.append(w)
        elif i and w.lower() in SMALL_WORDS:
            out.append(w.lower())
        else:
            out.append(w[:1] + w[1:].lower())
    return " ".join(out)


def _same_label(a: str, b: str) -> bool:
    key = lambda s: re.sub(r"[^a-z0-9]", "", _clean(s).lower())  # noqa: E731
    return key(a) == key(b)


def _client_cell(lines: list[str]) -> bool:
    """The left cell of a client|counsel row: party names ('sanofi-aventis U.S. LLC'), with no address or contact
    line, opening with something other than a person's name. A left cell that opens with a name is an attorney's
    record of its own (two attorneys side by side, as on the Taxotere liaison tabs)."""
    if not lines or any(_contact(t) or _addr_strict(t) or _addr_loose(t) or _heading(t) for t in lines):
        return False
    return not _person(_split_name(lines[0])[0])


def _join_client(lines: list[str]) -> str:
    """Client lines joined: a line that continues the one above ('formerly doing business as ...', 'f/k/a ...')
    follows it with a space; separate parties are joined with '; '."""
    out = ""
    for t in lines:
        if not out:
            out = t
        elif t[:1].islower() or re.match(r"(?:f/k/a|d/b/a|a/k/a|and\b|&)", t, re.I):
            out += " " + t
        else:
            out += "; " + t
    return out


# ---------------------------------------------------------------- HTML to lines
SEP = None  # a record boundary in the item stream
MAX_LINE = 300  # longer lines are prose; skipping them also keeps every pattern below fast on hostile input
BLOCK = {"p", "div", "li", "td", "th", "tr", "ul", "ol", "table", "tbody", "thead", "tfoot", "hr", "dl", "dt", "dd",
         "blockquote", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "center"}
HARD = {"li", "td", "th", "tr", "ul", "ol", "table", "hr", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6"}
HEADS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BOXES = {"li", "td", "th", "dd", "dt"}
SKIP_TAGS = {"script", "style", "noscript", "template", "head", "title", "select", "button", "form"}


class _Items(HTMLParser):
    """The text lines of an HTML fragment, each with the table cell and the record container (li or td) it sits in,
    and record boundaries (SEP) where an li, a cell, a list, or a heading ends. Text inside a mailto: or tel: link
    is dropped unread."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list = []
        self.buf: list[str] = []
        self.skip = 0
        self.anchors: list[bool] = []
        self.head = 0
        self.row = None
        self.col = None
        self.cols: dict[int, int] = {}
        self.boxes: list[int] = []
        self.serial = 0

    def _flush(self):
        text = _clean("".join(self.buf))
        self.buf = []
        if len(text) > MAX_LINE:
            self._sep()  # a paragraph, never a name, a firm, or a heading: it ends the record before it
        elif text:
            self.items.append({"t": text, "head": self.head > 0, "row": self.row if self.col is not None else None,
                               "col": self.col, "box": self.boxes[-1] if self.boxes else None})

    def _sep(self):
        if self.items and self.items[-1] is not SEP:
            self.items.append(SEP)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip().lower()
            self.anchors.append(href.startswith(("mailto:", "tel:", "fax:")))
            return
        if tag == "br" or tag in BLOCK:
            self._flush()
        if tag in HARD:
            self._sep()
        if tag in HEADS:
            self.head += 1
        if tag == "tr":
            self.serial += 1
            self.row, self.col = self.serial, None
            self.cols[self.row] = 0
        if tag in ("td", "th"):
            if self.row is None:
                self.serial += 1
                self.row = self.serial
                self.cols[self.row] = 0
            self.col = self.cols[self.row]
            self.cols[self.row] += 1
        if tag in BOXES:
            self.serial += 1
            self.boxes.append(self.serial)

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr"):
            self._flush()
            if tag == "hr":
                self._sep()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "a":
            if self.anchors:
                self.anchors.pop()
            return
        if tag in BLOCK:
            self._flush()
        if tag in HARD:
            self._sep()
        if tag in HEADS:
            self.head = max(0, self.head - 1)
        if tag in ("td", "th"):
            self.col = None
        if tag == "tr":
            self.row, self.col = None, None
        if tag in BOXES and self.boxes:
            self.boxes.pop()

    def handle_data(self, data):
        if not self.skip and not any(self.anchors):
            self.buf.append(data)

    def close(self):
        super().close()
        self._flush()
        self._sep()


def _items(fragment: str) -> list:
    p = _Items()
    p.feed(fragment or "")
    p.close()
    return p.items


# ---------------------------------------------------------------- records
def _attorneys(rec: dict, client: str | None) -> list[dict]:
    """The attorneys of one record. The first line is a name or the record is dropped. Lines between it and the first
    line with a firm marker (&, LLP, LLC, Department, Office) are further names when each reads as a name ('Harley V.
    Ratliff / Jon Strongman / ... / SHOOK HARDY & BACON'); with no marker, the line after the name is the firm
    ('Godwin Ronquillo'). Later lines (an office name, a building) are not read."""
    head = rec["head"]
    name, tag = _split_name(head[0])
    if not _person(name):
        return []
    people = [(name, tag)]
    rest = head[1:]
    firm_line = None
    marks = [i for i, t in enumerate(rest) if FIRM_RE.search(t)]
    if marks:
        f = marks[0]
        extra = [_split_name(t) for t in rest[:f]]
        if len(extra) <= 5 and all(_person(n) for n, _ in extra):
            people += extra
        firm_line = rest[f]
    elif rest:
        firm_line = rest[0]
    firm = _clean_firm(firm_line, [n for n, _ in people]) if firm_line else None
    return [{"name": n, "firm": firm, "tag": _safe(t), "client": _safe(client)} for n, t in people if _safe(n)]


def _safe(s):
    """A string with no email, phone, or address in it, or None."""
    if not s or not isinstance(s, str) or _private(s) or PO_BOX_RE.match(s):
        return None
    return s


def _parse_section(fragment: str, label: str) -> list[dict]:
    """Groups of attorneys in one tab: [{'role','tab','attorneys'}]. A heading inside the tab that differs from the
    label starts a new group named by the heading."""
    items = _items(fragment)
    cells: dict[int, dict[int, list[int]]] = {}
    for i, it in enumerate(items):
        if it is not SEP and it["col"] is not None:
            cells.setdefault(it["row"], {}).setdefault(it["col"], []).append(i)
    clients, drop = {}, set()
    for row, cols in cells.items():
        if set(cols) != {0, 1}:
            continue
        left = [items[i]["t"] for i in cols[0]]
        right = [items[i]["t"] for i in cols[1]]
        if _client_cell(left) and right and _person(_split_name(right[0])[0]):
            clients[row] = _join_client([c for c in (_cut_address(t) for t in left) if c])
            drop.update(cols[0])

    groups: list[dict] = []
    cur = {"role": _role(label) if label else "", "tab": label, "attorneys": []}
    seen: set = set()
    rec = None

    def flush():
        nonlocal rec
        if rec:
            for a in _attorneys(rec, clients.get(rec["row"])):
                if (a["name"].lower(), a["firm"]) not in seen:
                    seen.add((a["name"].lower(), a["firm"]))
                    cur["attorneys"].append(a)
        rec = None

    for i, it in enumerate(items):
        if it is SEP:
            flush()
            continue
        if i in drop:
            continue
        t = it["t"]
        if it["head"] or _heading(t):
            flush()
            if (label and _same_label(t, label)) or _private(t):
                continue
            groups.append(cur)
            cur = {"role": _role(t), "tab": label, "attorneys": []}
            seen = set()
            continue
        if rec is None:
            if _contact(t) or _addr_strict(t) or TAG_ONLY_RE.match(t):
                continue
            rec = {"head": [t], "tail": False, "row": it["row"], "box": it["box"], "reached": False}
        elif not rec["tail"]:
            if _contact(t) or _addr_strict(t) or _addr_loose(t):
                rec["tail"] = True
                rec["reached"] = _contact(t)
            elif TAG_ONLY_RE.match(t):
                rec["head"][-1] += " " + t
            else:
                rec["head"].append(t)
        elif _contact(t) or _addr_strict(t) or _addr_loose(t) or TAG_ONLY_RE.match(t):
            rec["reached"] = rec["reached"] or _contact(t)
            continue
        elif (rec["box"] is not None and it["box"] == rec["box"]
              and not (rec["reached"] and _person(_split_name(t)[0]))):
            # An unrecognized line after the address, inside the same <li> or cell, is not a new name ("Maison Grand
            # Caillou" between a street and a city), unless the record has reached its phone or email lines and the
            # line reads as a name: Pool Products lists six attorneys, one after another, in each table cell.
            continue
        else:
            flush()
            rec = {"head": [t], "tail": False, "row": it["row"], "box": it["box"], "reached": False}
    flush()
    groups.append(cur)
    keep = []
    for g in groups:
        if not g["attorneys"] or not g["role"] or SKIP_RE.search(g["role"]):
            continue
        if not label and not KEEP_RE.search(g["role"]):
            continue
        keep.append(g)
    return keep


# Every repeat below is bounded, so a page of unclosed tags is read in linear time; the text of a tab label or the
# title is taken up to its closing tag with str.find, within LABEL_SPAN characters.
LABEL_RE = re.compile(r'<a\b[^<>]{0,500}?\bid="quicktabs-tab-([^"<>]{1,200}?)-(\d{1,4})"[^<>]{0,500}>', re.I)
PAGE_RE = re.compile(r'<div\b[^<>]{0,500}?\bid="quicktabs-tabpage-([^"<>]{1,200}?)-(\d{1,4})"[^<>]{0,500}>', re.I)
END_RE = re.compile(r"<aside\b|<footer\b", re.I)
TITLE_RE = re.compile(r'<h1\b[^<>]{0,500}?\bid="page-title"[^<>]{0,500}>', re.I)
LABEL_SPAN = 2000


def _until(text: str, start: int, close: str) -> tuple[str, int]:
    """(the text from start to the closing tag, the index after it); the rest of the span when no tag closes it."""
    low = text[start:start + LABEL_SPAN].lower()
    end = low.find(close)
    if end < 0:
        return text[start:start + min(len(low), 300)], start
    return text[start:start + end], start + end + len(close)


def _text(fragment: str) -> str:
    return _clean(html.unescape(re.sub(r"<[^<>]{0,2000}>", " ", fragment or "")))


def page_title(html_text: str) -> str:
    """The MDL's name from the page heading ('Contacts for MDL - 2740 Taxotere (Docetaxel) Products Liability
    Litigation'), or ''."""
    text = html_text if isinstance(html_text, str) else ""
    m = TITLE_RE.search(text[:MAX_PAGE])
    if not m:
        return ""
    t = _text(_until(text, m.end(), "</h1>")[0])
    t = re.sub(r"^Contacts\s+for\s*", "", t, flags=re.I)
    t = re.sub(r"^MDL\s*(?:No\.?)?\s*-?\s*\d+\s*", "", t, flags=re.I)
    return t.strip()


def parse_contacts(html_text: str, slug: str) -> dict:
    """The roster on one Contacts page: {'slug','title','tabs':[{'role','tab','attorneys':[{'name','firm','tag',
    'client'}]}]}. 'role' is the tab label, or a heading inside the tab; 'tab' is the label. The Chambers tab and
    tabs that do not name counsel are skipped. A layout this reader does not know gives fewer rows, never an error."""
    if isinstance(html_text, (bytes, bytearray)):
        text = bytes(html_text[:MAX_PAGE * 4]).decode("utf-8", "replace")
    else:
        text = html_text if isinstance(html_text, str) else ""
    text = text[:MAX_PAGE]  # a page far larger than any Contacts page is read only in part
    title = ""
    tabs: list[dict] = []
    try:
        title = page_title(text)
        labels = {}
        for m in LABEL_RE.finditer(text):
            labels[(m.group(1), m.group(2))] = _text(_until(text, m.end(), "</a>")[0])
        pages = list(PAGE_RE.finditer(text))
        sections = []
        for n, m in enumerate(pages):
            end = pages[n + 1].start() if n + 1 < len(pages) else len(text)
            stop = END_RE.search(text, m.end(), end)
            sections.append((labels.get((m.group(1), m.group(2)), ""), text[m.end():stop.start() if stop else end]))
        if not pages:
            # No tabs: read the main content, where only groups under a counsel heading are kept.
            start = TITLE_RE.search(text)
            body = text[_until(text, start.end(), "</h1>")[1] if start else 0:]
            stop = END_RE.search(body)
            sections.append(("", body[:stop.start()] if stop else body))
        for label, fragment in sections:
            if label and (SKIP_RE.search(label) or not KEEP_RE.search(label) or _private(label)):
                continue
            try:
                tabs.extend(_parse_section(fragment, label))
            except Exception:  # noqa: BLE001 - an unreadable tab is left out; the rest of the page still counts
                continue
    except Exception:  # noqa: BLE001
        pass
    return {"slug": slug, "title": _safe(title) or BY_SLUG.get(slug, {}).get("title", ""), "tabs": _final(tabs)}


def _final(tabs: list[dict]) -> list[dict]:
    """The groups with every string checked once more: a role or label holding contact or address text is replaced
    by the other (or the group is left out), and an attorney row keeps only fields that pass _safe()."""
    out = []
    for g in tabs:
        role, tab = _safe(g.get("role")), _safe(g.get("tab")) or ""
        role = role or tab
        people = []
        for a in g.get("attorneys") or []:
            name = _safe(a.get("name"))
            if name:
                people.append({"name": name, "firm": _safe(a.get("firm")), "tag": _safe(a.get("tag")),
                               "client": _safe(a.get("client"))})
        if role and people:
            out.append({"role": role, "tab": tab, "attorneys": people})
    return out


# ---------------------------------------------------------------- store
def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k not in ("read", "tried")}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def same(a, b) -> bool:
    """True when two copies (the whole file, or one MDL's entry) differ at most in when they were read."""
    return _strip(a) == _strip(b)


def _days_since(day: str | None, today: dt.date) -> float:
    try:
        return (today - dt.date.fromisoformat((day or "")[:10])).days
    except ValueError:
        return float("inf")


def _hours_since(stamp: str | None, now: dt.datetime) -> float:
    try:
        then = dt.datetime.fromisoformat(stamp or "")
    except ValueError:
        return float("inf")
    if (then.tzinfo is None) != (now.tzinfo is None):
        then = then.replace(tzinfo=now.tzinfo)
    return (now - then).total_seconds() / 3600


def update(old: dict, http_get, now: dt.datetime, note: list, flags_in_inventory, sleep=time.sleep) -> dict:
    """Read the Contacts page of each MDL whose case flag is on a case on file, at most once every REREAD_DAYS days,
    waiting CRAWL_DELAY seconds between requests. Returns {'mdls': {slug: {'mdl','title','url','read','changed',
    'tabs'}}} plus 'tried' (slug to the time of a failed read) while a read is failing. A failed read, or a page that
    now shows no counsel where the last copy had some, keeps the last copy and adds a note; it is tried again after
    RETRY_HOURS. 'changed' is the date the roster read last differed from the copy before it."""
    old = old if isinstance(old, dict) else {}
    mdls = {k: v for k, v in (old.get("mdls") or {}).items() if isinstance(v, dict)} \
        if isinstance(old.get("mdls"), dict) else {}
    tried = {k: v for k, v in (old.get("tried") or {}).items() if isinstance(v, str)} \
        if isinstance(old.get("tried"), dict) else {}
    flags = set(flags_in_inventory or ())
    today = now.date()
    asked = 0
    for m in MDLS:
        slug = m["slug"]
        if not m["flag"] or m["flag"] not in flags:
            continue
        prev = mdls.get(slug)
        if prev and _days_since(prev.get("read"), today) < REREAD_DAYS:
            continue
        if slug in tried and _hours_since(tried[slug], now) < RETRY_HOURS:
            continue
        if asked:
            sleep(CRAWL_DELAY)
        asked += 1
        url = page_url(slug)
        try:
            body = http_get(url)
            got = parse_contacts(body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body), slug)
        except Exception as e:  # noqa: BLE001 - keep the last copy
            tried[slug] = now.isoformat(timespec="minutes")
            note.append(f"MDL contacts {slug} unavailable ({err_name(e)})")
            continue
        count = sum(len(t["attorneys"]) for t in got["tabs"])
        if not count and prev and any(t.get("attorneys") for t in prev.get("tabs") or []):
            tried[slug] = now.isoformat(timespec="minutes")
            note.append(f"MDL contacts {slug}: no counsel found on the page; the last copy is kept")
            continue
        entry = {"mdl": m["mdl"], "title": m["title"], "url": url, "read": today.isoformat(),
                 "changed": (prev or {}).get("changed"), "tabs": got["tabs"]}
        if not prev or not same(prev, entry) or not entry["changed"]:
            entry["changed"] = today.isoformat()
        mdls[slug] = entry
        tried.pop(slug, None)
    out = {"mdls": mdls}
    if tried:
        out["tried"] = tried
    return out


def inventory_flags(dockets_rows) -> set[str]:
    """Every case flag on file in data/dockets.json rows (a list of rows, or a dict of case to row)."""
    rows = dockets_rows.values() if isinstance(dockets_rows, dict) else (dockets_rows or [])
    out = set()
    for r in rows:
        flags = r.get("flags") if isinstance(r, dict) else None
        if isinstance(flags, list):
            out.update(f for f in flags if isinstance(f, str))
    return out


def members(mdl_data: dict, dockets_rows) -> dict[str, str]:
    """{case: slug} for each case on file whose flags include the flag of an MDL in mdl_data. The roster is shown as
    the MDL's leadership; it is never copied into a member case's counsel of record."""
    present = set(((mdl_data or {}).get("mdls") or {}))
    wanted = [(m["flag"], m["slug"]) for m in MDLS if m["flag"] and m["slug"] in present]
    if isinstance(dockets_rows, dict):
        pairs = [(r.get("case") or k, r) for k, r in dockets_rows.items() if isinstance(r, dict)]
    else:
        pairs = [(r.get("case"), r) for r in (dockets_rows or []) if isinstance(r, dict)]
    out = {}
    for case, r in pairs:
        flags = r.get("flags") if isinstance(r.get("flags"), list) else []
        for flag, slug in wanted:
            if case and flag in flags:
                out[case] = slug
                break
    return out


def _dump(x) -> str:
    """JSON with sorted keys; an object or list holding other objects is spread over lines, and an object of plain
    values (one attorney) stays on one line, so a diff shows the attorneys that changed."""
    if isinstance(x, dict) and any(isinstance(v, (dict, list)) and v for v in x.values()):
        return "{\n" + ",\n".join(json.dumps(k, ensure_ascii=False) + ":" + _dump(x[k]) for k in sorted(x)) + "\n}"
    if isinstance(x, list) and any(isinstance(v, (dict, list)) for v in x):
        return "[\n" + ",\n".join(_dump(v) for v in x) + "\n]"
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def save(path, data: dict) -> None:
    """The file as UTF-8 JSON with sorted keys, one attorney per line."""
    Path(path).write_text(_dump(data) + "\n", encoding="utf-8")


def load(path) -> dict:
    """The stored file, or {} when it is missing, unreadable, or not a JSON object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------- command line
def _fetch(url: str) -> bytes:
    """One request with this project's User-Agent, for the --live check; at most MAX_PAGE bytes are read."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read(MAX_PAGE)


def _counts(parsed: dict) -> list[str]:
    lines = []
    for t in parsed["tabs"]:
        firms = sum(1 for a in t["attorneys"] if a["firm"])
        clients = sum(1 for a in t["attorneys"] if a["client"])
        lines.append(f"  {t['role']}: {len(t['attorneys'])} attorneys, {firms} with a firm, {clients} with a client")
    total = sum(len(t["attorneys"]) for t in parsed["tabs"])
    lines.append(f"  total: {len(parsed['tabs'])} groups, {total} attorneys")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read the court's MDL Contacts pages (leadership counsel rosters).")
    ap.add_argument("--file", help="a saved Contacts page; prints the parsed roster (no network)")
    ap.add_argument("--slug", default="", help="the MDL's slug, e.g. oilspill (with --file)")
    ap.add_argument("--live", nargs="+", metavar="SLUG",
                    help="read these slugs' pages from the court, 10 s apart, and print counts only (writes nothing)")
    args = ap.parse_args(argv)
    if args.file:
        parsed = parse_contacts(Path(args.file).read_text(encoding="utf-8", errors="replace"), args.slug)
        print(json.dumps(parsed, ensure_ascii=False, indent=1))
        return 0
    if args.live:
        for n, slug in enumerate(args.live):
            if slug not in BY_SLUG:
                print(f"{slug}: not in MDLS", file=sys.stderr)
                continue
            if n:
                time.sleep(CRAWL_DELAY)
            try:
                parsed = parse_contacts(_fetch(page_url(slug)).decode("utf-8", "replace"), slug)
            except Exception as e:  # noqa: BLE001
                print(f"{slug}: unavailable ({err_name(e)})")
                continue
            print(f"{slug}:")
            print("\n".join(_counts(parsed)))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
