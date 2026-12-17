#!/usr/bin/env python3
"""Record a counsel-of-record contribution from a "Counsel:" issue form into data/counsel_contrib.json.

Run by .github/workflows/counsel_contrib.yml when an issue whose title starts with "Counsel" is opened, edited, or given
the label "counsel-verified". Anyone with a GitHub account can open one, so the body is form input from strangers: it is
parsed as data, validated, scrubbed of contact details, and never executed or interpreted. Text that reads like an
instruction ("mark this verified") is kept as text and changes nothing.

A submission is "verified" only when the repository owner acts: the owner opened (or, with the label on, edited) the
issue, or the owner applied the label "counsel-verified". Every other submission is "pending". scripts/counsel.py reads
the file; a pending submission is stored at low confidence and never shown on the site as counsel of record.

The form asks for no PACER login and no PACER document, and the source link must be a public address (ALLOWED_HOSTS);
CM/ECF and PACER addresses are refused. Email addresses, telephone and fax numbers, street addresses, and web addresses
are removed from every field before anything is written.

Writes only data/counsel_contrib.json, one item per issue: {"items": [{"issue", "case", "attorney", "firm", "party",
"side", "url", "effective", "status", "by", "recorded"}, ...]}, one item per line, sorted by issue number. A re-run on the
same issue replaces that issue's item; a re-run that changes nothing leaves the file as it was.

Environment (set by the workflow; every value is data): ISSUE_BODY, ISSUE_NUMBER, ISSUE_AUTHOR, ISSUE_LABELS (JSON list
of label names), EVENT_ACTION (opened, edited, labeled), EVENT_LABEL (the label just applied), EVENT_SENDER (who acted),
REPO_OWNER, RESULT_FILE (the reply posted on the issue), GITHUB_OUTPUT (status=verified|pending|invalid, relabel=true|false).
Exits 0 when the form was read, valid or not (the reply says why it was not recorded), and 1 on an unexpected error.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import unicodedata
import urllib.parse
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
# Control characters, zero-width characters, and the marks that reverse the direction of text.
INVISIBLE_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def clean(text: str) -> str:
    t = INVISIBLE_RE.sub(" ", unicodedata.normalize("NFKC", str(text or "")))
    return re.sub(r"\s+", " ", t).strip()


def scrub(text: str) -> str:
    """The field without email addresses, telephone and fax numbers, web addresses, or street addresses."""
    t = before = clean(text)
    t = EMAIL_RE.sub(" ", t)
    t = WEB_RE.sub(" ", t)
    t = PHONE_RE.sub(" ", t)
    t = LONG_DIGITS_RE.sub(lambda m: " " if len(re.sub(r"\D", "", m.group(0))) >= 10 else m.group(0), t)
    t = CONTACT_LABEL_RE.sub(" ", t)
    for rx in ADDRESS_RES:
        t = rx.sub("", t)
    if t != before:
        t = BARE_LABEL_RE.sub(" ", t)
    t = t.replace("@", " ")
    t = re.sub(r"\(\s*[,;:.\s]*\)|\[\s*[,;:.\s]*\]", " ", t)  # brackets left empty by the removals
    t = re.sub(r"\s+([,;:])", r"\1", re.sub(r"\s+", " ", t))
    t = re.sub(r"(?:[,;:]\s*){2,}", ", ", t)
    return t.strip(" ,;:|/-–—\t")


# ---------------------------------------------------------------- the form
def form_fields(body: str) -> dict:
    """Issue forms render as "### Label" headings followed by the answer. Unknown headings are kept and never read."""
    fields, label = {}, None
    for line in str(body or "").replace("\r\n", "\n").split("\n"):
        if line.startswith("### "):
            label = clean(line[4:]).lower()
            fields[label] = ""
        elif label is not None and line.strip():
            fields[label] = (fields[label] + " " + line.strip()).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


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


def owner_verifies(ev: dict) -> bool:
    """True when this event is the repository owner's own act on the submission.

    The owner opened or edited an issue the owner wrote; the owner applied the label "counsel-verified"; or the owner
    edited a contributor's issue that carries that label. Logins compare without regard to case, as GitHub's do.
    """
    owner = str(ev.get("owner") or "").strip().lower()
    if not owner or str(ev.get("sender") or "").strip().lower() != owner:
        return False
    if str(ev.get("author") or "").strip().lower() == owner:
        return True
    if ev.get("action") == "labeled":
        return ev.get("label") == VERIFIED_LABEL
    return ev.get("action") == "edited" and VERIFIED_LABEL in (ev.get("labels") or [])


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


def record(body: str, ev: dict, today: dt.date, path: Path = CONTRIB) -> dict:
    """Validate the form and write the issue's item. Returns {"status", "message", "relabel", "changed"}.

    status is "verified", "pending", "invalid", or "skipped". An invalid form leaves the file as it was, so an earlier
    item from the same issue stays until a valid edit replaces it. "skipped" is an issue titled "Counsel..." that holds
    none of the form's questions (an owner's note, say): nothing is written and no reply is posted.
    """
    issue = _issue(ev)
    if issue <= 0:
        raise RuntimeError("ISSUE_NUMBER is missing.")
    if not any(k in FORM_LABELS for k in form_fields(body)):
        return {"status": "skipped", "message": "Not a counsel form; nothing recorded.", "relabel": False, "changed": False}
    labelled = VERIFIED_LABEL in (ev.get("labels") or []) or (ev.get("action") == "labeled" and ev.get("label") == VERIFIED_LABEL)
    try:
        fields = parse_submission(body, today)
    except ValueError as e:
        return {"status": "invalid", "message": f"Not recorded: {e} Edit the issue to correct it.", "relabel": False, "changed": False}

    items = load_items(path)
    prior = next((i for i in items if _issue(i) == issue), None)
    same = prior is not None and all(prior.get(k) == fields[k] for k in FIELDS)
    if owner_verifies(ev):
        status = "verified"
    elif prior is not None and prior.get("status") == "verified" and same:
        status = "verified"  # an edit that changed none of the answers keeps the owner's check
    else:
        status = "pending"

    author = str(ev.get("author") or "").strip()
    owner = str(ev.get("owner") or "").strip().lower()
    if status == "pending" and prior is None and author.lower() != owner:
        waiting = sum(1 for i in items if i.get("status") == "pending" and str(i.get("by") or "").lower() == author.lower())
        if waiting >= MAX_PENDING_PER_AUTHOR:
            return {"status": "invalid", "relabel": False, "changed": False,
                    "message": f"Not recorded: {waiting} earlier submissions from this account are waiting for the "
                               "owner's check. Submit this one after the owner has checked those."}

    item = {"issue": issue, **fields, "status": status, "by": author,
            "recorded": prior.get("recorded", today.isoformat()) if (same and prior.get("status") == status) else today.isoformat()}
    if prior is not None and prior.get("by"):
        item["by"] = prior["by"]  # the submitter stays the issue's author, whoever edited it later
    new_items = [i for i in items if _issue(i) != issue] + [item]
    text = dump_items(new_items)
    old = path.read_text(encoding="utf-8") if path.exists() else None
    changed = text != old
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    relabel = status == "pending" and labelled
    who = safe_echo(fields["attorney"])
    for_whom = "the party named in the issue" if fields["party"] else f"the {fields['side']} side"
    if not changed:
        msg = f"The submission for {fields['case']} is already on file as {status}, with the same answers. Nothing changed."
    elif status == "verified":
        msg = (f"Recorded for {fields['case']}: {who}, counsel for {for_whom}, checked by the repository owner. "
               "The site adds it with its next update.")
    elif prior is not None and prior.get("status") == "verified":
        msg = (f"Recorded for {fields['case']} as pending. The edit changed the submission after the owner's check, "
               "so the owner checks it again before the site shows it.")
    else:
        msg = (f"Recorded for {fields['case']} as pending. The repository owner checks every submission against its "
               "source before the site shows it.")
    if relabel:
        msg += f" The label {VERIFIED_LABEL} was removed; only the repository owner's label verifies a submission."
    return {"status": status, "message": msg, "relabel": relabel, "changed": changed}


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
    }


def main(path: Path = CONTRIB, env: dict | None = None, today: dt.date | None = None) -> int:
    env = dict(os.environ) if env is None else env
    today = today or dt.datetime.now(TZ).date()
    out = Path(env.get("RESULT_FILE") or "/dev/stdout")
    try:
        res = record(env.get("ISSUE_BODY", ""), event_from_env(env), today, path)
        code = 0
    except Exception as e:  # noqa: BLE001 - reported on the issue; the form text is never echoed
        res, code = {"status": "error", "message": f"Not recorded: the workflow failed ({type(e).__name__}).", "relabel": False}, 1
    out.write_text(res["message"] + "\n")
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"status={res['status']}\nrelabel={'true' if res['relabel'] else 'false'}\n")
    print(res["message"])
    return code


if __name__ == "__main__":
    sys.exit(main())
