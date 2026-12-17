#!/usr/bin/env python3
"""Record a counsel-of-record contribution from a "Counsel:" issue form into data/counsel_contrib.json.

Run by .github/workflows/counsel_contrib.yml when an issue whose title starts with "Counsel" is opened, edited, reopened,
closed, or deleted, or when the label "counsel-verified" is applied or removed. Anyone with a GitHub account can open
one, so the body is form input from strangers: it is parsed as data, validated, scrubbed of contact details, and never
executed or interpreted. Text that reads like an instruction ("mark this verified") is kept as text and changes nothing.

Only what GitHub shows is read. HTML comments, which GitHub hides, are removed before the headings are read. A body that
holds other HTML markup (which can hide text, as a details block does), Markdown link markup (a link hides its address; a
link definition, "[x]: ...", is not shown at all), or one of the form's questions twice is not recorded, and the reply says
why. Characters that draw nothing (zero-width and format characters, variation selectors) are removed and characters
that draw as a blank (every space but U+0020, braille blank, Hangul fillers, private-use and unassigned code points)
become a space, so an answer holds nothing a reader cannot see. Every reply that records answers repeats them in a code
block, scrubbed and wrapped to 60 columns (a long answer continues on indented lines), exactly as they will be recorded,
and ends with the line "Answers hash: <sha>", the hash of those answers.

The issue is read as it is when the script runs, not as the event saw it (READ_LIVE_ISSUE=1, set by the workflow): runs on
one issue go side by side, so an event can reach the script after a later close, deletion, or edit. A deleted issue
withdraws the submission whatever the event; a close the issue no longer shows (reopened since) and a removal of the label
that is back on change nothing; an issue closed by anyone but the workflow records nothing but a withdrawal; an "opened"
event that finds the issue's item already on file changes nothing. The workflow reads the issue once more after its push
(--recheck) and records again when an event came in while it ran.

A submission is "verified" only when the repository owner acts on answers the owner has seen: the owner opened or edited
an issue the owner wrote, or edited a contributor's issue that carries the label "counsel-verified", and the answers the
owner acted on are the issue's answers now; or the owner applied that label after a reply whose last line carries the hash
of the issue's answers now, and that reply is the workflow's latest comment before the label. A label applied any other
way (before a reply showed the answers, or after the answers changed) records them as pending, comes off, and the reply
shows them. An edit that changes the answers returns a verified submission to pending and the label comes off; an edit
that leaves the answers as they were changes nothing, and the label stays. Every other submission is "pending". Closing
or deleting the issue, or the owner's removal of the label, withdraws the submission.

The form asks for no PACER login and no PACER document, and the source link must be a public address (ALLOWED_HOSTS);
CM/ECF and PACER addresses are refused. Email addresses, telephone and fax numbers, street addresses, and web addresses
are removed from every field before anything is written.

Writes only data/counsel_contrib.json (published with the site), one item per issue, one item per line, sorted by issue:
  verified:  {"issue", "status": "verified", "by", "recorded", "case", "attorney", "firm", "party", "side", "url",
              "effective", "sha"}
  pending:   {"issue", "status": "pending", "by", "recorded", "sha"}   (no answers: the issue holds them until checked)
  withdrawn: {"issue", "status": "withdrawn", "recorded"}   (also written when a form is closed or deleted before
              anything was on file, so that a run for an earlier event finds it)
scripts/counsel.py takes only verified items as evidence and drops evidence that no current verified item supports. A
re-run on the same issue replaces that issue's item; a re-run that changes nothing leaves the file as it was.

Environment (set by the workflow; every value is data): ISSUE_BODY, ISSUE_NUMBER, ISSUE_AUTHOR, ISSUE_LABELS (JSON list
of label names), ISSUE_STATE (open or closed), EVENT_ACTION (opened, edited, reopened, labeled, unlabeled, closed,
deleted), EVENT_LABEL (the label applied or removed), EVENT_SENDER (who acted), REPO_OWNER, READ_LIVE_ISSUE ("1": read
the issue, its comments, and its events from the GitHub API with GH_TOKEN; GITHUB_REPOSITORY, GITHUB_API_URL), RESULT_FILE
(the reply posted on the issue), GITHUB_OUTPUT (status=verified|pending|withdrawn|invalid|skipped|error, relabel, changed,
reply, close, reopen, each true or false). The ISSUE_* values are the event's; with READ_LIVE_ISSUE the issue as it is now
replaces them, except that ISSUE_BODY stays the answers the owner acted on. Exits 0 when the event was read, valid or not
(the reply says why it was not recorded), and 1 on an unexpected error. With --recheck (after the push) it writes the
reply and the outputs only when the file changes, and a failed read leaves the first reading in place.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CONTRIB = ROOT / "data" / "counsel_contrib.json"
TZ = ZoneInfo("America/Chicago")

VERIFIED_LABEL = "counsel-verified"
# A contributor other than the owner may have this many submissions waiting for the owner's check.
MAX_PENDING_PER_AUTHOR = 25
ATTORNEY_MIN, ATTORNEY_MAX, FIRM_MAX, PARTY_MAX, URL_MAX = 3, 100, 150, 200, 500

# The form's labels, lower case, as the issue body renders them ("### Case number").
F_CASE, F_ATTORNEY, F_FIRM, F_PARTY, F_SIDE, F_URL, F_EFFECTIVE = FORM_LABELS = (
    "case number", "attorney name", "law firm", "represented party", "side", "public source url", "effective date")

# Public sources only. A host matches when it is one of these or ends in "." plus one of these.
ALLOWED_HOSTS = ("courtlistener.com", "storage.courtlistener.com", "archive.org", "laed.uscourts.gov",
                 "ca5.uscourts.gov", "govinfo.gov", "uscourts.gov")
# Inside uscourts.gov, CM/ECF and PACER need a login and charge for documents: ecf.laed.uscourts.gov,
# pacer.uscourts.gov, pacer.login.uscourts.gov, pcl.uscourts.gov.
LOGIN_LABELS = {"ecf", "ecf-train", "pacer", "pcl", "login", "ecf-test", "nextgen"}
# Internet Archive data nodes (ia800300.us.archive.org, dn720007.ca.archive.org) move; links go to archive.org/download.
IA_NODE_RE = re.compile(r"(?:ia|dn)\d+\.(?:[a-z]+\.)?archive\.org")
IA_NODE_PATH_RE = re.compile(r"/\d+/items/([^/]+)/(.+)")

# ---------------------------------------------------------------- privacy: contact details never kept
EMAIL_RE = re.compile(r"[\w.+'’-]+\s?(?:@|\(at\)|\[at\])\s?[\w-]+(?:\s?(?:\.|\(dot\)|\[dot\])\s?[\w-]+)+", re.I)
PHONE_RE = re.compile(r"(?<![\d#])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]*\d{3}[\s.-]+\d{4}(?:\s*(?:x|ext\.?)\s*\d{1,5})?(?!\d)", re.I)
LONG_DIGITS_RE = re.compile(r"\d[\d\s().-]{8,}\d")  # a run that holds 10 or more digits is a number to call
# "Tel.:", "Fax No.:", "E-mail:" always go. A bare "Tel" or "Fax" goes only when a number or an address beside it went
# (BARE_LABEL_RE), so that names such as "Mobile Mini, Inc." and "Direct General Insurance Co." stay whole.
CONTACT_LABEL_RE = re.compile(r"\b(?:telephone|tel|phone|facsimile|fax|e-?mail|cell|mobile|direct\s+dial)\b\.?\s*"
                              r"(?:no\.?|number|#)?\s*:", re.I)
BARE_LABEL_RE = re.compile(r"\b(?:telephone|tel|phone|facsimile|fax|e-?mail)\b\.?\s*(?:no\.?|number|#)?\s*:?(?=\s*(?:[,;|/]|$))", re.I)
WEB_RE = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
STREET_WORDS = (r"street|st|avenue|ave|boulevard|blvd|road|rd|drive|dr|lane|ln|parkway|pkwy|highway|hwy|place|pl|plaza|"
                r"court|ct|way|square|sq|circle|cir|terrace|trace|row|alley|expressway|causeway|loop|pike|center|centre")
# Once an address starts, the rest of the field is contact detail: "Doe Law Firm, 100 Example Street, Suite 400, ...".
# A number then a short street word ("St", "Ct", "Way") counts only after a comma or a semicolon; a long word ("Street",
# "Avenue") counts anywhere. "3 Way Trucking, LLC" stays whole; "Doe Law Firm 100 Example Street" loses the address.
LONG_STREET_WORDS = r"street|avenue|boulevard|road|drive|lane|parkway|highway|expressway|causeway"
ADDRESS_RES = (
    re.compile(r"[,;]\s*\d{1,6}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[\w.'’-]+\s+){0,4}?(?:" + STREET_WORDS + r")\b\.?.*$", re.I),
    re.compile(r"[,;]?\s*\b\d{1,6}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[\w.'’-]+\s+){0,4}?(?:" + LONG_STREET_WORDS + r")\b\.?.*$", re.I),
    # "Acme Marine LLC 1100 Poydras St.", "Doe Firm 909 Poydras St Ste 2300": a short street word with no comma before
    # the number counts when a period, a suite, or the field's end follows it.
    re.compile(r"[,;]?\s*\b\d{1,6}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[\w.'’-]+\s+){0,4}?(?:st|ave|blvd|rd|dr|ln|pkwy|hwy|pl|ct|"
               r"sq|cir)\b(?:\.|(?=\s*(?:$|ste\b|suite\b|#|,|;)))\s*.*$", re.I),
    re.compile(r"[,;]?\s*\b(?:P\.?\s?O\.?\s*Box|Post\s+Office\s+Box)\b.*$", re.I),
    re.compile(r"[,;]?\s*\bSuite\s*#?\s*\d+\w*\b.*$", re.I),
    re.compile(r"[,;]\s*(?:Ste\.?|Room|Rm\.?|Unit)\s*#?\s*\d+\w*\b.*$", re.I),
    re.compile(r"[,;]?\s*\b\d+(?:st|nd|rd|th)\s+Floor\b.*$", re.I),
    # "New Orleans, LA 70112", "Louisiana 70130-1234"
    re.compile(r"[,;]?\s*(?:\b[A-Z][a-z]+\s*){0,3},?\s*\b(?:[A-Z]{2}|Louisiana|Texas|Mississippi)\.?\s+\d{5}(?:-\d{4})?\b.*$"),
)
# A bar number belongs on a filing, not in the name field: "(#12345)", "La. Bar No. 12345", "LSBA #12345, T.A.".
BAR_RE = re.compile(r"[,;]?\s*\(?\s*(?:#|(?:La\.?\s*|Louisiana\s+)?(?:State\s+)?Bar\s*(?:Roll\s*)?(?:No\.?|Number|#)?|LSBA\s*(?:No\.?|#)?)"
                    r"\s*:?\s*\d{3,7}\s*(?:,?\s*T\.?\s?A\.?)?\s*\)?", re.I)
TRIAL_ATTORNEY_RE = re.compile(r",?\s*\(?\bT\.\s?A\.\)?\s*$")
# Characters that draw nothing go: format characters (category Cf: zero-width spaces and joiners, direction marks, soft
# hyphens, tag characters), variation selectors, and the invisible combining marks. Characters that draw as a blank, or as
# nothing a reader can check, become a space: control characters, every space other than U+0020, line and paragraph
# separators, surrogates, private-use and unassigned code points, braille blank, and the Hangul fillers.
DROP_CHARS = frozenset([*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0), 0x034F, 0x180B, 0x180C, 0x180D, 0x180F,
                        0x17B4, 0x17B5])
BLANK_CHARS = frozenset([0x2800, 0x115F, 0x1160, 0x3164, 0xFFA0])
BLANK_CATEGORIES = frozenset(["Cc", "Cs", "Co", "Cn", "Zs", "Zl", "Zp"])


def _plain(ch: str) -> str:
    if ch == " ":
        return ch
    o = ord(ch)
    if o in DROP_CHARS:
        return ""
    cat = unicodedata.category(ch)
    if cat == "Cf":
        return ""
    return " " if cat in BLANK_CATEGORIES or o in BLANK_CHARS else ch


def clean(text: str) -> str:
    """The text as a reader sees it, on one line: nothing that draws nothing, one space for each run of blanks."""
    t = "".join(_plain(c) for c in unicodedata.normalize("NFKC", str(text or "")))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", t)).strip()


def scrub(text: str) -> str:
    """The field without email addresses, telephone and fax numbers, web addresses, or street addresses."""
    t = before = clean(text)
    t = EMAIL_RE.sub(" ", t)
    t = WEB_RE.sub(" ", t)
    t = PHONE_RE.sub(" ", t)
    t = LONG_DIGITS_RE.sub(lambda m: " " if len(re.sub(r"\D", "", m.group(0))) >= 10 else m.group(0), t)
    t = CONTACT_LABEL_RE.sub(" ", t)
    for _ in range(3):                  # 'Doe Law Firm 1100 Poydras St New Orleans LA 70163': the city goes, then the street
        was = t
        for rx in ADDRESS_RES:
            t = rx.sub("", t)
        if t == was:
            break
    if t != before:
        # A house number and street name left at the end once the city went with the street word: 'Doe Law Firm 1100 Poydras'.
        t = re.sub(r"[,;]?\s*\b\d{1,6}[A-Za-z]?(?:\s+(?!(?i:l\.?l\.?[cp]|inc|corp|co|l\.?p|ltd|company|group|holdings)\b)"
                   r"[A-Z][\w.'’-]*){1,3}\s*$", "", t)
    if t != before:
        t = BARE_LABEL_RE.sub(" ", t)
    t = t.replace("@", " ")
    t = re.sub(r"\(\s*[,;:.\s]*\)|\[\s*[,;:.\s]*\]", " ", t)  # brackets left empty by the removals
    t = re.sub(r"\s+([,;:])", r"\1", re.sub(r"\s+", " ", t))
    t = re.sub(r"(?:[,;:]\s*){2,}", ", ", t)
    return t.strip(" ,;:|/-–—\t")


# ---------------------------------------------------------------- the form, as GitHub shows it
# GitHub hides an HTML comment; one left open hides the rest of the body.
COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
# Any HTML tag left after the comments go can hide text: a details block, an image's alt text, a hidden paragraph, a
# script. A bare "<" before a space or a digit, and an autolink such as <https://...>, are not tags.
TAG_RE = re.compile(r"<(?:/?[A-Za-z][A-Za-z0-9-]*(?=[\s/>]|$)|[!?])", re.M)
# Markdown that shows text other than what is typed: a link reference definition ("[x]: ...", whose label may run over
# several lines) or a footnote ("[^1]: ...") is not shown where it is typed, and an inline link or image ("[text](address)")
# hides its address. Any "]:" or "](" in the body is refused.
LINK_RE = re.compile(r"\][:(]")
# An ATX heading of any level, with or without a closing run of "#" ("### Attorney name ###").
HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
# Character references that GitHub shows as the character ("&#74;ane" shows "Jane"); only the forms with a semicolon.
CHAR_REF_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
NO_RESPONSE = "_No response_"


def visible(body: str) -> str:
    """The body with plain line ends and without the HTML comments GitHub hides."""
    return COMMENT_RE.sub("", str(body or "").replace("\r\n", "\n").replace("\r", "\n"))


def form_sections(body: str) -> list:
    """Each heading of the visible body, in order, with the answer beneath it: [(label, answer), ...]. The label is the
    heading's text in lower case; the answer is its non-blank lines joined by spaces."""
    out, label, lines = [], None, []
    for line in visible(body).split("\n"):
        m = HEADING_RE.match(line)
        if m:
            if label is not None:
                out.append((label, " ".join(lines)))
            label, lines = clean(m.group(1) or "").lower(), []
        elif label is not None and line.strip():
            lines.append(line.strip())
    if label is not None:
        out.append((label, " ".join(lines)))
    return out


def form_fields(body: str) -> dict:
    """Issue forms render as "### Label" headings followed by the answer. Unknown headings are kept and never read. A
    question asked twice keeps its first answer here; body_problem() refuses such a body before anything is recorded."""
    fields = {}
    for label, answer in form_sections(body):
        fields.setdefault(label, "" if answer == NO_RESPONSE else CHAR_REF_RE.sub(lambda m: html.unescape(m.group(0)), answer))
    return fields


def body_problem(body: str) -> str:
    """Why the body cannot be read as GitHub shows it, or "" when it can. The reason never repeats the body's text."""
    text = visible(body)
    seen = set()
    for label, _ in form_sections(body):
        if label in FORM_LABELS:
            if label in seen:
                name = dict(zip(FORM_LABELS, (n for _, n in ECHO_LABELS)))[label]
                return (f'The issue asks the question "{name}" more than once. Edit the issue so that each question '
                        "appears once, with its answer beneath it.")
            seen.add(label)
    if TAG_RE.search(text):
        return ("The issue holds HTML markup, which GitHub can hide from view (a details block, an image, a tag). Enter "
                "the answers as plain text.")
    if LINK_RE.search(text):
        return ("The issue holds Markdown link markup, which shows text other than what was typed. Enter the answers as "
                "plain text and the source as a plain https:// address.")
    return ""


def case_number(raw: str, today: dt.date) -> str:
    """'2:24-cv-01933', '24-cv-1933', '24-1933', '2:24cv1933', 'No. 2:24-cv-01933-WBV-DPC' all give '2:24-cv-01933'."""
    s = clean(raw).lower()
    s = re.sub(r"^(?:case|civil action|c\.?a\.?)?\s*(?:no\.?|number|#)?\s*", "", s)
    s = re.sub(r"\s+", "", re.sub(r"\([^()]*\)$", "", s.strip()))  # "2:24-cv-01933 (E.D. La.)"
    m = re.fullmatch(r"(?:(\d)[:-])?(\d{2})-?([a-z]{2})?-?0*(\d{1,5})(?:-[a-z]{2,4}){0,3}", s)
    if not m or int(m.group(4)) == 0:
        raise ValueError("Case number is not in the form 2:24-cv-01933.")
    if (m.group(3) or "cv") != "cv":
        raise ValueError("The case number is not a civil case (the form 2:24-cv-01933).")
    if (m.group(1) or "2") != "2":
        raise ValueError("This court's case numbers begin 2:, as in 2:24-cv-01933.")
    yy = int(m.group(2))
    if today.year % 100 < yy < 90:
        raise ValueError(f"The case number's year, {m.group(2)}, is later than this year.")
    return f"2:{m.group(2)}-cv-{int(m.group(4)):05d}"


def person(raw: str) -> str:
    t = BAR_RE.sub("", clean(raw))
    t = TRIAL_ATTORNEY_RE.sub("", scrub(t))
    t = re.sub(r"^(?:/s/|s/)\s*", "", t, flags=re.I).strip(" ,;:")
    if not ATTORNEY_MIN <= len(t) <= ATTORNEY_MAX:
        raise ValueError(f"Attorney name must be {ATTORNEY_MIN} to {ATTORNEY_MAX} characters once contact details are removed.")
    if re.search(r"\d", t):
        raise ValueError("Attorney name holds the attorney's name alone, without numbers.")
    if re.search(r"[&;/]|\band\b", t, re.I):
        raise ValueError("Attorney name holds one attorney; submit each attorney in a separate issue.")
    if len(re.findall(r"[^\W\d_]", t)) < 3 or " " not in t.replace(",", " ").strip():
        raise ValueError("Attorney name needs a first and a last name.")
    return t


def text_field(raw: str, label: str, most: int) -> str:
    t = scrub(raw)
    if len(t) > most:
        raise ValueError(f"{label} is longer than {most} characters.")
    if t and not re.search(r"[^\W\d_]", t):
        raise ValueError(f"{label} holds no name.")
    return t


def side_of(raw: str) -> str:
    s = clean(raw).lower()
    for side, words in (("plaintiff", ("plaintiff",)), ("defendant", ("defendant", "defense")), ("other", ("other",))):
        if s.startswith(words):
            return side
    raise ValueError("Side must be Plaintiff, Defendant, or Other.")


def source_url(raw: str) -> str:
    """The link, if it is an https address on a public source; data-node archive links become archive.org/download."""
    u = clean(raw).strip("<>")
    if not u:
        raise ValueError("A public source URL is required.")
    if len(u) > URL_MAX or re.search(r"[\s\\]", u):
        raise ValueError("The source URL is not a single web address.")
    try:
        p = urllib.parse.urlsplit(u)
        port = p.port
    except ValueError:
        raise ValueError("The source URL is not a web address.") from None
    if p.scheme.lower() != "https":
        raise ValueError("The source URL must begin https://.")
    if "@" in u or p.username or p.password:
        raise ValueError("The source URL may not hold a login or an email address.")
    host = (p.hostname or "").lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        raise ValueError("The source URL's site name is not a plain web address.")
    if port not in (None, 443):
        raise ValueError("The source URL names a port; link the public page.")
    if not any(host == d or host.endswith("." + d) for d in ALLOWED_HOSTS):
        raise ValueError("The source URL is not on a public source this form accepts: courtlistener.com, archive.org, "
                         "laed.uscourts.gov, ca5.uscourts.gov, uscourts.gov, or govinfo.gov.")
    if "pacer" in host or any(label in LOGIN_LABELS for label in host.split(".")):
        raise ValueError("CM/ECF and PACER addresses need a login. Link a public copy instead, such as the CourtListener "
                         "or Internet Archive copy of the document.")
    if host.endswith("courtlistener.com") and p.path.startswith("/api/"):
        raise ValueError("Link the CourtListener docket or document page rather than its API.")
    if IA_NODE_RE.fullmatch(host):
        m = IA_NODE_PATH_RE.fullmatch(p.path)
        if not m:
            raise ValueError("Link the Internet Archive item at https://archive.org/download/<item>/<file>.")
        return f"https://archive.org/download/{m.group(1)}/{m.group(2)}"
    return urllib.parse.urlunsplit(("https", host, p.path or "/", p.query, p.fragment))


def iso_date(raw: str, today: dt.date) -> str:
    s = clean(raw)
    if not s:
        return ""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    n = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    try:
        d = dt.date(int(m[1]), int(m[2]), int(m[3])) if m else dt.date(int(n[3]), int(n[1]), int(n[2])) if n else None
    except ValueError:
        d = None
    if d is None:
        raise ValueError("Effective date is not a date in the form 2026-11-23.")
    if d.year < 1990 or d > today + dt.timedelta(days=1):
        raise ValueError("Effective date is outside the years this court's records cover, or later than today.")
    return d.isoformat()


def parse_submission(body: str, today: dt.date) -> dict:
    """The form's answers, validated and scrubbed. Raises ValueError naming the first answer that does not pass."""
    f = form_fields(body)
    return {
        "case": case_number(f.get(F_CASE, ""), today),
        "attorney": person(f.get(F_ATTORNEY, "")),
        "firm": text_field(f.get(F_FIRM, ""), "Law firm", FIRM_MAX),
        "party": text_field(f.get(F_PARTY, ""), "Represented party", PARTY_MAX),
        "side": side_of(f.get(F_SIDE, "")),
        "url": source_url(f.get(F_URL, "")),
        "effective": iso_date(f.get(F_EFFECTIVE, ""), today),
    }


# ---------------------------------------------------------------- who verified it
FIELDS = ("case", "attorney", "firm", "party", "side", "url", "effective")
ECHO_LABELS = (("case", "Case number"), ("attorney", "Attorney name"), ("firm", "Law firm"),
               ("party", "Represented party"), ("side", "Side"), ("url", "Public source URL"), ("effective", "Effective date"))
# The reply's rows: the label in 19 columns, the answer in the rest of 60, a long answer on indented lines beneath.
ECHO_WIDTH, ECHO_LABEL_WIDTH = 60, 19
# The workflow's own comments. Its replies end with this line; nothing else in a reply starts a line with it.
BOT_LOGIN = "github-actions[bot]"
HASH_LINE = "Answers hash: {}"
HASH_LINE_RE = re.compile(r"Answers hash: ([0-9a-f]{64})")


def _login(x) -> str:
    return str(x or "").strip().lower()


def sent_by_owner(ev: dict) -> bool:
    """True when the repository owner acted. Logins compare without regard to case, as GitHub's do."""
    owner = _login(ev.get("owner"))
    return bool(owner) and _login(ev.get("sender")) == owner


def owner_label(ev: dict) -> bool:
    """True when this event is the owner applying the label "counsel-verified"."""
    return sent_by_owner(ev) and ev.get("action") == "labeled" and ev.get("label") == VERIFIED_LABEL


def owner_verifies(ev: dict) -> bool:
    """True when this event is the owner's own act on answers the owner has in front of them: the owner acted on an issue
    the owner wrote, or the owner edited a contributor's issue that carries the label "counsel-verified". record() also
    requires that the answers the owner acted on are the issue's answers now. The owner's label on a contributor's issue
    verifies only through the reply it follows (shown_sha()), because the label does not say which answers the owner read."""
    if not sent_by_owner(ev):
        return False
    if _login(ev.get("author")) == _login(ev.get("owner")):
        return True
    return ev.get("action") == "edited" and VERIFIED_LABEL in (ev.get("labels") or [])


def answers_sha(issue: int, fields: dict) -> str:
    """A hash of the issue's answers, so the file can tell whether the answers changed without holding them."""
    raw = json.dumps([issue] + [fields.get(k, "") for k in FIELDS], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def item_sha(item: dict | None) -> str:
    """The hash of the answers a pending or verified item stands for ("" for none, or for a withdrawn item)."""
    if not item or item.get("status") not in ("pending", "verified"):
        return ""
    if item.get("sha"):
        return str(item["sha"]) if len(str(item["sha"])) == 64 else ""   # a shorter hash is checked afresh
    if all(isinstance(item.get(k), str) for k in FIELDS):  # an item written before items carried the hash
        return answers_sha(_issue(item), item)
    return ""


def _columns(text: str) -> int:
    """Columns the text takes in a monospaced block: wide characters two, combining marks none."""
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def wrap_answer(value: str, width: int) -> list:
    """The answer in lines of at most `width` columns, broken at spaces (the space is dropped); a longer run of text is
    broken after its last "/" that fits, or else where the width ends. Nothing else is added or dropped."""
    lines, line = [], ""
    for word in value.split(" "):
        while _columns(word) > width:
            if line:
                lines.append(line)
                line = ""
            cut, cols = 0, 0
            while cut < len(word) and cols + _columns(word[cut]) <= width:
                cols += _columns(word[cut])
                cut += 1
            slash = word.rfind("/", 0, cut)
            cut = slash + 1 if slash > 0 else max(cut, 1)
            lines.append(word[:cut])
            word = word[cut:]
        joined = f"{line} {word}" if line else word
        if _columns(joined) <= width:
            line = joined
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines


def answers_block(fields: dict) -> str:
    """The answers as they will be recorded, as plain text in a fenced code block: GitHub renders no markup, link, or
    mention inside it, and every line starts with a label or with the indent of a long answer's next line, so no answer
    can close the fence. No line is wider than ECHO_WIDTH columns, so no part of an answer sits past the edge of the
    block. A blank answer is a label with nothing after it."""
    rows = []
    for k, name in ECHO_LABELS:
        parts = wrap_answer(fields.get(k) or "", ECHO_WIDTH - ECHO_LABEL_WIDTH)
        rows.append(f"{name + ':':<{ECHO_LABEL_WIDTH}}{parts[0]}".rstrip())
        rows += [" " * ECHO_LABEL_WIDTH + part for part in parts[1:]]
    ticks = max([3] + [len(run) + 1 for run in re.findall(r"`+", "\n".join(rows))])
    return "`" * ticks + "text\n" + "\n".join(rows) + "\n" + "`" * ticks


def _when(stamp) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def replies(comments: list) -> list:
    """The workflow's comments on the issue as [(time, sha)], oldest first: sha is the hash on the comment's last line,
    or "" for a reply that showed no answers (not recorded, withdrawn). Comments by anyone else are left out."""
    out = []
    for c in comments or []:
        if not isinstance(c, dict) or _login((c.get("user") or {}).get("login")) != BOT_LOGIN:
            continue
        when = _when(c.get("created_at"))
        if when is None:
            continue
        last = str(c.get("body") or "").replace("\r\n", "\n").rstrip("\n").rsplit("\n", 1)[-1]
        m = HASH_LINE_RE.fullmatch(last)
        out.append((when.isoformat(), m.group(1) if m else ""))
    return sorted(out, key=lambda r: _when(r[0]))


def label_time(events: list, owner: str) -> str:
    """When the owner last applied the label "counsel-verified", from the issue's events ("" when the owner never did)."""
    times = [_when(e.get("created_at")) for e in events or [] if isinstance(e, dict) and e.get("event") == "labeled"
             and (e.get("label") or {}).get("name") == VERIFIED_LABEL
             and _login((e.get("actor") or {}).get("login")) == _login(owner) and _login(owner)]
    times = [t for t in times if t is not None]
    return max(times).isoformat() if times else ""


def shown_sha(reply_list, label_at) -> str:
    """The hash of the answers the workflow's latest comment before the owner's label showed ("" when that comment showed
    no answers, when there was none, or when the times are unknown)."""
    at = _when(label_at)
    if at is None or not reply_list:
        return ""
    before = [(when, sha) for when, sha in reply_list if _when(when) is not None and _when(when) < at]
    return max(before, key=lambda r: _when(r[0]))[1] if before else ""


def _issue(item: dict) -> int:
    n = str(item.get("issue") or "")
    return int(n) if n.isdigit() else 0


def load_items(path: Path) -> list:
    if not path.exists():
        return []
    obj = json.loads(path.read_text(encoding="utf-8") or "{}")
    items = obj.get("items") if isinstance(obj, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def dump_items(items: list) -> str:
    items = sorted(items, key=_issue)
    if not items:
        return '{"items":[]}\n'
    rows = ",\n".join(json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in items)
    return '{"items":[\n' + rows + "\n]}\n"


def safe_echo(text: str) -> str:
    """A name fit to repeat in the reply: letters, spaces, and name punctuation only (no @mentions, no markup)."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w .,'’-]", " ", text)).strip()[:100]


def write_items(items: list, path: Path) -> bool:
    """Write the items; returns whether the file changed."""
    text = dump_items(items)
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if text == old:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _result(status: str, message: str, relabel: bool = False, changed: bool = False, reply: bool = True,
            close: bool = False, reopen: bool = False) -> dict:
    return {"status": status, "message": message, "relabel": relabel, "changed": changed, "reply": reply,
            "close": close, "reopen": reopen}


def is_form(body: str) -> bool:
    return any(k in FORM_LABELS for k in form_fields(body))


def closed_by_person(ev: dict) -> bool:
    """True when the issue is closed and the live read names someone other than the workflow as the one who closed it.
    The workflow closes a submission it has verified; anyone else's close withdraws the submission."""
    who = _login(ev.get("closed_by"))
    return str(ev.get("state") or "").lower() == "closed" and bool(who) and who != BOT_LOGIN


def withdraw(ev: dict, items: list, prior: dict | None, today: dt.date, path: Path, body: str) -> dict:
    """The issue was closed or deleted, or the owner removed the label: the item keeps its issue number and date only.
    An event the issue no longer shows (a close since undone by a reopening, a removal of the label since applied again)
    changes nothing. A form closed or deleted before anything was on file leaves a withdrawn item, so that a run for an
    earlier event that reaches the file later finds it."""
    action = ev.get("action")
    gone = bool(ev.get("gone")) or action == "deleted"
    issue = _issue(ev)
    if not gone and action == "unlabeled":
        if not sent_by_owner(ev):
            # Only the owner's removal of the label withdraws; anyone else's changes nothing (and gets no reply).
            return _result("skipped", "The label was removed by someone other than the repository owner; nothing changed.")
        if VERIFIED_LABEL in (ev.get("labels") or []):
            return _result("skipped", f"The label {VERIFIED_LABEL} is on the issue again; nothing withdrawn.")
    if not gone and action == "closed":
        if str(ev.get("state") or "").lower() == "open":
            return _result("skipped", "The issue was reopened after it was closed; nothing withdrawn.")
        if _login(ev.get("closed_by")) == BOT_LOGIN:
            return _result("skipped", "The issue was reopened and closed by the workflow since; nothing withdrawn.")
    if prior is not None and prior.get("status") == "withdrawn":
        return _result("skipped", "The submission is already withdrawn; nothing changed.")
    if prior is None and ((action == "unlabeled" and not gone) or not is_form(body)):
        return _result("skipped", "Nothing on file for this issue; nothing withdrawn.")
    item = {"issue": issue, "status": "withdrawn", "recorded": today.isoformat()}
    changed = write_items([i for i in items if _issue(i) != issue] + [item], path)
    drops = " and the site drops it with its next update" if (prior or {}).get("status") == "verified" else ""
    if gone:
        msg = "Withdrawn: the issue was deleted."
    elif action == "unlabeled":
        msg = (f"Withdrawn: the repository owner removed the label {VERIFIED_LABEL}. The submission's answers are no "
               f"longer on file{drops}.")
    else:
        msg = (f"Withdrawn: the issue was closed. The submission's answers are no longer on file{drops}. Reopen the issue "
               "to submit it again.")
    # Nowhere to reply on a deleted issue, and nothing to tell when nothing was on file.
    return _result("withdrawn", msg, False, changed, reply=not gone and prior is not None)


def same_answers(acted_on: str, now: str, today: dt.date) -> bool:
    """True when the body the owner acted on holds the answers the issue holds now."""
    if acted_on == now:
        return True
    try:
        return not body_problem(acted_on) and parse_submission(acted_on, today) == parse_submission(now, today)
    except ValueError:
        return False


def record(body: str, ev: dict, today: dt.date, path: Path = CONTRIB) -> dict:
    """Read the event and write the issue's item. Returns {"status", "message", "relabel", "changed", "reply", "close",
    "reopen"}.

    `body` is the body the event carried (the answers the owner acted on); ev["body_now"], when the issue was read live,
    is the body now, and the answers recorded are always those. ev may also carry the live "state", "labels",
    "closed_by", "gone" (the issue was deleted), and, for the owner's label, "replies" (replies()) and "label_at"
    (label_time()).

    status is "verified", "pending", "withdrawn", "invalid", or "skipped". An invalid form leaves the file as it was, so
    an earlier item from the same issue stays until a valid edit replaces it. "skipped" writes nothing and posts no
    reply: an issue titled "Counsel..." that holds none of the form's questions (an owner's note, say); an edit or a
    label on a closed issue with nothing pending or verified (closing withdrew it; reopening submits it again); an event
    the issue no longer shows; an "opened" event that finds the issue's item on file; a close, deletion, or removal of
    the label with nothing to withdraw; and anyone but the owner removing the label.
    """
    issue = _issue(ev)
    if issue <= 0:
        raise RuntimeError("ISSUE_NUMBER is missing.")
    action = ev.get("action")
    items = load_items(path)
    prior = next((i for i in items if _issue(i) == issue), None)
    prior_status = (prior or {}).get("status")
    now = body if ev.get("body_now") is None else str(ev["body_now"])
    if ev.get("gone") or action in ("closed", "deleted", "unlabeled"):
        return withdraw(ev, items, prior, today, path, now if not ev.get("gone") else body)

    if not is_form(now):
        return _result("skipped", "Not a counsel form; nothing recorded.")
    labels = ev.get("labels") or []
    label_event = action == "labeled" and ev.get("label") == VERIFIED_LABEL
    by_owner_label = owner_label(ev)
    if label_event and VERIFIED_LABEL not in labels:
        return _result("skipped", "The label was removed before this run read the issue; nothing recorded.")
    closed = str(ev.get("state") or "").lower() == "closed"
    if closed_by_person(ev):
        # Closing the issue withdrew the submission. A run for an event that came before the close (and reached the file
        # after it) withdraws whatever it finds; a label on the closed issue comes off with a reply that says why.
        if prior_status in ("pending", "verified"):
            return withdraw({**ev, "action": "closed"}, items, prior, today, path, now)
        if by_owner_label:
            return _result("invalid", "Not recorded: the issue was closed, which withdrew the submission. Reopen the "
                                      "issue to submit it again.", relabel=True)
        return _result("skipped", "The issue is closed, so the submission stays withdrawn; nothing recorded.")
    if action == "opened" and prior is not None:
        return _result("skipped", "A later event on this issue reached the file first; nothing changed.")
    if closed and prior_status in (None, "withdrawn") and not by_owner_label:
        return _result("skipped", "The issue is closed, so the submission stays withdrawn; nothing recorded.")
    problem = body_problem(now)
    if problem:
        return _result("invalid", f"Not recorded: {problem} Edit the issue to correct it.")
    try:
        fields = parse_submission(now, today)
    except ValueError as e:
        return _result("invalid", f"Not recorded: {e} Edit the issue to correct it.")

    sha = answers_sha(issue, fields)
    prior_sha = item_sha(prior)
    same = bool(prior_sha) and prior_sha == sha
    labelled = VERIFIED_LABEL in labels
    unseen = False  # the owner's label did not follow a reply that showed these answers
    if owner_verifies(ev) and same_answers(body, now, today):
        status = "verified"
    elif by_owner_label:
        # The label verifies the answers of the workflow's latest comment before it, if those are the answers now.
        unseen = shown_sha(ev.get("replies"), ev.get("label_at")) != sha
        status = "pending" if unseen else "verified"
    elif prior_status == "verified" and same and all(prior.get(k) == fields.get(k) for k in FIELDS):
        status = "verified"  # an edit that changed none of the answers keeps the owner's check
    else:
        status = "pending"
    # The label comes off a pending submission when it was applied by anyone but the owner, when the owner applied it
    # without a reply that showed these answers, or when the answers changed under it. An edit that leaves the answers
    # as they were leaves the label (the owner's label may be waiting for its own run).
    relabel = status == "pending" and labelled and (label_event or not same)

    author = str(ev.get("author") or "").strip()
    owner = _login(ev.get("owner"))
    if status == "pending" and prior_status in (None, "withdrawn") and _login(author) != owner and not sent_by_owner(ev):
        waiting = sum(1 for i in items if i.get("status") == "pending" and _login(i.get("by")) == _login(author))
        if waiting >= MAX_PENDING_PER_AUTHOR:
            return _result("invalid", f"Not recorded: {waiting} earlier submissions from this account are waiting for "
                                      "the owner's check. Submit this one after the owner has checked those.")

    keep_date = prior is not None and same and prior_status == status and prior.get("recorded")
    item = {"issue": issue, "status": status, "by": (prior or {}).get("by") or author,  # the submitter stays the author
            "recorded": prior["recorded"] if keep_date else today.isoformat()}
    if status == "verified":
        item.update(fields)
    item["sha"] = sha
    changed = write_items([i for i in items if _issue(i) != issue] + [item], path)

    shown = ("The answers, exactly as they will be recorded (a long answer continues on the indented lines beneath it):"
             "\n\n" + answers_block(fields))
    if unseen:
        msg = (f"Recorded for {fields['case']} as pending. The label {VERIFIED_LABEL} was applied before a reply showed "
               "these answers, so it was removed. Check these answers against the source, then apply the label again. "
               + shown)
    elif not changed:
        msg = (f"The answers for {fields['case']} are the same as those on file. Nothing changed. The answers on file:\n\n"
               + answers_block(fields))
    elif status == "verified":
        who = safe_echo(fields["attorney"])
        for_whom = "the party named in the issue" if fields["party"] else f"the {fields['side']} side"
        msg = (f"Recorded for {fields['case']}: {who}, counsel for {for_whom}, checked by the repository owner. The site "
               "adds it with its next update. The answers as recorded:\n\n" + answers_block(fields))
    elif prior_status == "verified":
        msg = (f"Recorded for {fields['case']} as pending. The edit changed the answers after the owner's check, so the "
               "owner checks them again before the site shows them. " + shown)
    else:
        msg = (f"Recorded for {fields['case']} as pending. The repository owner checks these answers against the source "
               "before the site shows them, and the site shows nothing until then. " + shown)
    if relabel and not unseen:
        msg += (f"\n\nThe label {VERIFIED_LABEL} was removed. Only the repository owner's label, applied after the reply "
                "that shows these answers, verifies a submission.")
    # The last line: the hash of the answers this reply shows. The owner's label verifies them when it follows this reply.
    msg += "\n\n" + HASH_LINE.format(sha)
    close = changed and status == "verified" and not closed
    reopen = changed and status == "pending" and closed
    return _result(status, msg, relabel, changed, close=close, reopen=reopen)


# ---------------------------------------------------------------- the issue as it is now
GITHUB_API = "https://api.github.com"
API_TIMEOUT = 30
API_PAGES = 20


def github_get(token: str):
    """A reader for GitHub's REST API that sends the workflow's token; it raises urllib.error.HTTPError on an error."""
    if not token:
        raise RuntimeError("GH_TOKEN is missing.")

    def get(url: str):
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "counsel-contrib",
                                                   "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    return get


def _pages(get, url: str) -> list:
    out = []
    for page in range(1, API_PAGES + 1):
        rows = get(f"{url}?per_page=100&page={page}")
        if not isinstance(rows, list):
            break
        out += rows
        if len(rows) < 100:
            break
    return out


def read_live(ev: dict, env: dict, get) -> dict:
    """The event with the issue as it is now: its state, who closed it, its labels, and its body (as "body_now"); for the
    owner's label, also the workflow's replies and when the owner applied the label. A deleted issue, or one moved to
    another repository, reads as {"gone": True}; any other failed read raises."""
    repo = str(env.get("GITHUB_REPOSITORY") or "")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise RuntimeError("GITHUB_REPOSITORY is missing.")
    url = f"{(env.get('GITHUB_API_URL') or GITHUB_API).rstrip('/')}/repos/{repo}/issues/{ev['issue']}"
    try:
        issue = get(url)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return {**ev, "gone": True}
        raise
    if (not isinstance(issue, dict) or issue.get("number") != ev["issue"] or "pull_request" in issue
            or not str(issue.get("repository_url") or "").lower().endswith("/repos/" + repo.lower())):
        return {**ev, "gone": True}  # transferred: the address now answers for an issue elsewhere
    state = str(issue.get("state") or "").lower()
    live = {**ev, "state": state, "body_now": str(issue.get("body") or ""),
            "labels": [str(x.get("name")) for x in issue.get("labels") or [] if isinstance(x, dict)],
            "closed_by": ((issue.get("closed_by") or {}).get("login") or "") if state == "closed" else ""}
    if owner_label(ev):
        live["replies"] = replies(_pages(get, url + "/comments"))
        live["label_at"] = label_time(_pages(get, url + "/events"), ev.get("owner"))
    return live


def event_from_env(env: dict) -> dict:
    try:
        labels = json.loads(env.get("ISSUE_LABELS") or "[]")
    except json.JSONDecodeError:
        labels = []
    return {
        "issue": int(env.get("ISSUE_NUMBER") or 0) if str(env.get("ISSUE_NUMBER") or "").isdigit() else 0,
        "author": env.get("ISSUE_AUTHOR", ""), "owner": env.get("REPO_OWNER", ""),
        "action": env.get("EVENT_ACTION", ""), "label": env.get("EVENT_LABEL", ""), "sender": env.get("EVENT_SENDER", ""),
        "labels": [str(x) for x in labels if isinstance(x, str)] if isinstance(labels, list) else [],
        "state": env.get("ISSUE_STATE", ""),
    }


def main(path: Path = CONTRIB, env: dict | None = None, today: dt.date | None = None, get=None,
         recheck: bool = False) -> int:
    env = dict(os.environ) if env is None else env
    today = today or dt.datetime.now(TZ).date()
    out = Path(env.get("RESULT_FILE") or "/dev/stdout")
    try:
        ev = event_from_env(env)
        if ev["issue"] <= 0:
            raise RuntimeError("ISSUE_NUMBER is missing.")
        if env.get("READ_LIVE_ISSUE") == "1" and ev["action"] != "deleted":
            ev = read_live(ev, env, get or github_get(env.get("GH_TOKEN") or env.get("GITHUB_TOKEN") or ""))
        res = record(env.get("ISSUE_BODY", ""), ev, today, path)
        code = 0
    except Exception as e:  # noqa: BLE001 - reported on the issue; the form text is never echoed
        if recheck:
            print(f"::warning::The second reading of the issue failed ({type(e).__name__}); the first reading stands.")
            return 0
        res, code = _result("error", f"Not recorded: the workflow failed ({type(e).__name__})."), 1
    if recheck and not res["changed"]:
        print("Second reading of the issue: nothing changed.")
        return 0
    out.write_text(res["message"] + "\n")
    if env.get("GITHUB_OUTPUT"):
        flag = {True: "true", False: "false"}
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"status={res['status']}\n" + "".join(f"{k}={flag[bool(res.get(k))]}\n" for k in
                                                          ("relabel", "changed", "reply", "close", "reopen")))
    print(res["message"])
    return code


if __name__ == "__main__":
    sys.exit(main(recheck="--recheck" in sys.argv[1:]))
