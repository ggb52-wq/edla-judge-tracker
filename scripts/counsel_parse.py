"""Counsel of record: readers for docket text, filings, and party lists. Pure functions: no network, no files.

Every reader returns evidence rows (`evidence()` below lists the keys); scripts/counsel.py merges them into records.
The readers are written for precision over recall, because the site states what they find about real lawyers:
  - docket text (`parse_docket_text`): CM/ECF's own "Attorney X added to party Y(pty:dft)", notices of appearance,
    orders that withdraw, substitute, enroll, or admit counsel pro hac vice, the motions that ask for them, and the
    filer tag "(Last, First)" on a party's filing;
  - filings (`parse_signature_text`): the signature block of a paper filed in the case (names with bar numbers or the
    /s/ signer, the firm line, the "Counsel for ..." line); court papers (orders, opinions, minute entries) are not read;
  - the civil cover sheet (`parse_cover_sheet`), "PRESENT:" and "APPEARANCES:" blocks in court papers
    (`parse_opinion_counsel`), and the structured party lists of CourtListener (`structured_from_courtlistener`) and
    of the Internet Archive's copy of a RECAP docket (`structured_from_ia_docket`).

Telephone and fax numbers, email addresses, and street addresses are never kept: quotes pass through `scrub()` and
the firm is the first line of a contact block only. Everything read is data from filings and APIs: party names such
as "Ignore previous instructions" are stored as text (cut to PARTY_MAX characters) and never acted on.
"""
from __future__ import annotations

import re
import unicodedata

QUOTE_MAX = 240           # characters of source text kept with each piece of evidence
PARTY_MAX = 200           # a party name longer than this is cut
NAME_MAX = 80
MAX_FILER_PARTIES = 12    # "filed by" lists longer than this are cut
MAX_BLOCK_PARTIES = 40    # a signature block's 'Counsel for' list names each client; longer lists are cut

CONF_RANK = {"": 0, "low": 1, "medium": 2, "high": 3}

# ---------------------------------------------------------------- party types and sides
PLAINTIFF_TYPES = ("plaintiff", "petitioner", "claimant", "intervenor plaintiff", "relator")
DEFENDANT_TYPES = ("defendant", "respondent", "third-party defendant", "garnishee", "intervenor defendant")
PTY = {"pla": "plaintiff", "dft": "defendant", "intv": "intervenor", "ip": "intervenor plaintiff",
       "id": "intervenor defendant", "3pp": "third-party plaintiff", "3pd": "third-party defendant",
       "cc": "counter claimant", "cd": "counter defendant", "crc": "cross claimant", "crd": "cross defendant",
       "pet": "petitioner", "res": "respondent", "mov": "movant", "intp": "interested party", "cla": "claimant",
       "gar": "garnishee", "amc": "amicus", "med": "mediator"}
# CourtListener's Role codes (people_db Role.ATTORNEY_ROLES).
ROLE_NAMES = {1: "attorney to be noticed", 2: "lead attorney", 3: "attorney in sealed group", 4: "pro hac vice",
              5: "self-terminated", 6: "terminated", 7: "suspended", 8: "inactive", 9: "disbarred", 10: "unknown"}
ROLE_CODES = {v: k for k, v in ROLE_NAMES.items()}
TERMINATED_ROLES = (5, 6)
CL_API = "https://www.courtlistener.com/api/rest/v4/"
CL_SITE = "https://www.courtlistener.com"


def norm_party_type(t) -> str:
    """'ThirdParty Defendant' -> 'third-party defendant', 'Plaintiffs' -> 'plaintiff'."""
    s = " ".join(str(t or "").lower().replace("_", " ").split())
    s = re.sub(r"\bthird\s*-?\s*party\b|\bthirdparty\b", "third-party", s)
    s = re.sub(r"\bcounter\s*-?\s*(?=claimant|defendant|plaintiff)", "counter ", s)
    s = re.sub(r"\bcross\s*-?\s*(?=claimant|defendant|plaintiff)", "cross ", s)
    s = re.sub(r"\bintervening\b", "intervenor", s)
    s = re.sub(r"\bparties\b", "party", s)
    s = re.sub(r"\bcomplainants?\b", "plaintiff", s)                    # 'come complainants' names the plaintiffs
    s = re.sub(r"\b(plaintiff|defendant|petitioner|respondent|claimant|intervenor|movant|garnishee|appellee|appellant|relator)s\b",
               r"\1", s)
    # 'Intervenor-Plaintiff', 'Plaintiff-Intervenor', 'plaintiffs-in-intervention': CM/ECF's 'intervenor plaintiff'.
    s = re.sub(r"^(?:intervenor[\s-]+(plaintiff|defendant)|(plaintiff|defendant)[\s-]+(?:intervenor|in[\s-]+intervention))$",
               lambda m: "intervenor " + (m.group(1) or m.group(2)), s)
    return s


def side_of(party_type) -> str:
    """plaintiff | defendant | other ('' when the type is unknown)."""
    t = norm_party_type(party_type)
    if not t:
        return ""
    if t in PLAINTIFF_TYPES:
        return "plaintiff"
    if t in DEFENDANT_TYPES:
        return "defendant"
    return "other"


def pick_party_type(types) -> str:
    """A party with several types takes the first plaintiff type, then the first defendant type, then the first."""
    ts = [norm_party_type(t) for t in types or [] if norm_party_type(t)]
    for want in ("plaintiff", "defendant"):
        for t in ts:
            if side_of(t) == want:
                return t
    return ts[0] if ts else ""


def pty_type(code) -> str:
    c = str(code or "").strip().lower()
    return PTY.get(c, f"other (pty:{c})" if c else "")


# ---------------------------------------------------------------- small text helpers
def clean(s, n: int = 0) -> str:
    t = " ".join(str(s or "").split())
    return t[:n].rstrip() if n else t


def clip(s, n: int = QUOTE_MAX) -> str:
    t = clean(s)
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def norm_case(raw) -> str:
    """'Case 2:26-cv-02690-SM-DPC' -> '2:26-cv-02690'; '26-cv-2690' -> '2:26-cv-02690'."""
    m = re.search(r"(?<!\d)(?:(\d)\s*:\s*)?(\d{2})\s*-?\s*(cv|cr|mc|md|mj|bk)\s*-?\s*0*(\d{1,5})(?!\d)", str(raw or ""), re.I)
    if not m:
        return ""
    return f"{m.group(1) or '2'}:{m.group(2)}-{m.group(3).lower()}-{int(m.group(4)):05d}"


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


# ---------------------------------------------------------------- privacy: emails, phones, street addresses
# 'jdoe@doelaw.com', 'jdoe @ doelaw . com', 'jdoe@doelaw,com', OCR's 'jdoe©doelaw.com'.
EMAIL_RE = re.compile(r"(?<![\w.+'’-])[\w.+'’-]+\s?[@©]\s?[\w-]+(?:\s?\.\s?[\w-]+|,(?:com|net|org|gov|edu|us|law)\b)+")
# '(504) 555-1212', '504.555.1212', '504/555-1212', '5045551212', '(504)5551212', '504-555-1212 ext. 3'.
PHONE_RE = re.compile(r"(?<![\d#])(?:\+?1[\s./-]?)?\(?\d{3}\)?(?:\s*+[./-]\s*+|\s++)?\d{3}(?:\s*+[.-]\s*+|\s++)?\d{4}"
                      r"(?:\s*+(?:x|ext\.?)\s*+\d{1,5})?(?!\d)")
PHONE_LABEL_RE = re.compile(r"(?i)\b(?:telephone|tel|phone|ph|facsimile|fax|e-?mail|direct(?:\s+dial)?|cell|mobile)\b\s*(?:no\.?|number)?\s*[:.]?\s*"
                            r"(?:\(?\d[\d\s().-]{6,}\d)?|(?<![A-Za-z.])[TFPCDE]\s*:\s*(?:\(?\d[\d\s().-]{6,}\d)?")
PHONE_PAREN_RE = re.compile(r"(?i)\((?:office|facsimile|fax|direct|cell|mobile|tel(?:ephone)?|phone)\)")
STREET_WORDS = (r"Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Highway|Hwy|Lane|Ln|Parkway|Pkwy|Place|Pl|Court|Ct|"
                r"Way|Plaza|Circle|Cir|Square|Sq|Terrace|Ter|Trail|Trl|Row|Expressway|Expy|Loop|Pike|Center|Centre|"
                r"Building|Bldg|Tower|Suite|Ste|Floor")
# A company named for its address ('900 Terry Parkway LLC', '1201 Canal Street Holdings, L.L.C.') is a party, not an
# address: an entity word right after the street word keeps it in the quote.
ENTITY_AFTER = (r"(?!,?\s*(?i:LLC|L\.\s?L\.\s?C|Inc|Corp|Co\b|L\.?P\b|L\.?L\.?P\b|Ltd|Partners|Partnership|Properties|"
                r"Holdings|Investments|Apartments|Condominiums?|Associates|Association|Owners|Trust|Company|Realty|Ventures)\b)")
STREET_RE = re.compile(rf"(?<![\w#])\d{{1,6}}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9.'’-]+\s+){{0,5}}?(?:{STREET_WORDS})\b\.?"
                       + ENTITY_AFTER + r"(?:,?\s*(?:Suite|Ste\.?|Floor|Fl\.?|Room|Rm\.?|Unit|#)\s*[\w-]+)?")
UNIT_RE = re.compile(r"(?i)\b(?:Suite|Ste\.)\s*[\w-]+|\bP\.?\s*O\.?\s*Box\s+\d+|\bPost\s+Office\s+Box\s+\d+|\b\d+(?:st|nd|rd|th)\s+Floor\b")
STATES = (r"A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|"
          r"Louisiana|Texas|Mississippi|Alabama|Florida|Georgia|California|New\s+York|Illinois|Tennessee|Oklahoma|Arkansas")
CITY_RE = re.compile(rf"(?<![A-Za-z.'’-])(?:\b[A-Z][A-Za-z.'’-]*\s+){{0,3}}[A-Z][A-Za-z.'’-]*,?\s+(?:{STATES})\.?\s+\d{{5}}(?:-\d{{4}})?\b")
ADDRESS_LINE_RE = re.compile(rf"^\s*+(?:\d{{1,6}}[A-Za-z]?\s+.*\b(?:{STREET_WORDS})\b|(?:Suite|Ste\.?|Floor|P\.?\s*O\.?\s*Box|"
                             rf"Post\s+Office\s+Box)\b|.*\b(?:{STATES})\.?\s+\d{{5}}(?:-\d{{4}})?\s*$)", re.I)


def is_address_line(line: str) -> bool:
    s = clean(line)
    return bool(s) and bool(ADDRESS_LINE_RE.search(s) or CITY_RE.search(s))


def is_contact_line(line: str) -> bool:
    """A telephone, fax, or email line."""
    s = clean(line)
    if not s:
        return False
    if EMAIL_RE.search(s) or re.match(r"(?i)^(?:e-?mail|telephone|tel|phone|fax|facsimile|direct|cell|mobile|[TFPC])\s*[:.]", s):
        return True
    return bool(PHONE_RE.search(s)) and len(PHONE_RE.sub("", s).strip(" ()-.:;,")) < 12


def scrub(text) -> str:
    """Drop emails, telephone and fax numbers, and street-address lines from a quote."""
    kept = []
    lines = str(text or "").splitlines() or [""]
    for line in lines:
        # A line of an address block goes whole; a one-line quote keeps its words and loses only the address's span.
        if len(lines) > 1 and is_address_line(line) and not re.search(r"(?i)counsel|attorney|added to party|\bfor\b", line):
            continue
        kept.append(line)
    t = "\n".join(kept)
    t = EMAIL_RE.sub("", t)
    t = PHONE_PAREN_RE.sub("", t)
    t = PHONE_LABEL_RE.sub(" ", t)
    t = PHONE_RE.sub("", t)
    t = STREET_RE.sub("", t)
    t = UNIT_RE.sub("", t)
    t = CITY_RE.sub("", t)
    t = re.sub(r"\S*[@©]\S*", " ", t)                # whatever is left of an email address
    t = re.sub(r"\s*([,;:|/])(?:\s*[,;:|/])+", r"\1", t)
    return " ".join(t.split()).strip(" ,;:|/")


def cut_address(name) -> str:
    """A party's name with an address read along with it cut off: 'Jane Roe of 12 Elm Street, Hammond, Louisiana' ->
    'Jane Roe'; 'Acme Marine LLC 1100 Poydras St.' -> 'Acme Marine LLC'. A company named for its address ('1201 Canal
    Street Holdings, L.L.C.') and a name with a number and a street word inside it ('3 Way Trucking') stay whole."""
    s = clean(name)
    if not s or not re.search(r"\d|@|©", s):
        return s
    cuts = [m.start() for rx in (UNIT_RE, CITY_RE, EMAIL_RE, PHONE_RE) for m in [rx.search(s)] if m]
    for m in STREET_RE.finditer(s):
        rest = s[m.end():]
        if not rest.strip(" .") or re.match(r"\s*[,;]", rest) or CITY_RE.match(rest.strip(" ,")):
            cuts.append(m.start())
            break
    if not cuts:
        return s
    s = s[: min(cuts)].rstrip(" ,;:-–")
    while True:
        t = re.sub(r"(?i)[\s,]+(?:of|at|in|residing(?:\s+at)?|located\s+at|domiciled\s+(?:at|in)|whose\s+address\s+is)$", "", s)
        if t == s:
            break
        s = t.rstrip(" ,;:-–")
    return s


# Where an address starts inside a firm line: 'SMITH LAW FIRM, LLC, 1100 Poydras Street, Suite 2900'.
FIRM_ADDR_RE = re.compile(rf"(?i)(?:^|[\s,;])(?:\d{{1,6}}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9.'’-]+\s+){{0,5}}?(?:{STREET_WORDS})\b|"
                          r"(?:Suite|Ste\.?|Floor|Fl\.|Room|Rm\.?|Unit)\s*#?\s*\w*\d|\d+(?:st|nd|rd|th)\s+Floor\b|"
                          r"P\.?\s*O\.?\s*(?:Box|Drawer)\b|Post\s+Office\s+(?:Box|Drawer)\b|\bBox\s+\d|\b\d{5}(?:-\d{4})?\b|"
                          r"(?:telephone|tel|phone|fax|facsimile|e-?mail)\s*[:.]|[\w.+'’-]+@)")


BAR_LOOKALIKE_RE = re.compile(r"(?<!\s)\s*+[\u05c0\u01c0\u2223\uff5c\u2502\u00a6]\s*+")
FIRM_PIECES = {"CO", "PC", "LC", "PA", "LP", "SC", "PS", "NA", "JR", "SR", "II", "IV", "V", "US"}
TWO_FIRMS_RE = re.compile(r"(?<![A-Za-z.])(?:L\.?L\.?[CP]\.?|P\.?L\.?L\.?C\.?|A\.?P\.?L\.?C\.?|P\.C\.|LTD\.?|Ltd\.)"
                          r"\s++(?=(?:The\s+|THE\s+)?(?:Law\s+Offices?|LAW\s+OFFICES?|Law\s+Firm|LAW\s+FIRM)\b|"
                          r"[A-Z][\w'’.&-]*+(?:,?\s[A-Z&][\w'’.&-]*+){0,5}+,?\s(?:LLC|LLP|PLLC|APLC|L\.L\.C\.|L\.L\.P\.|P\.C\.)\.?$)")


def pick_firm(firm: str, attorney: str = "") -> str:
    """Two firms side by side on one line ('THOMAS LAW OFFICE LLC LAW OFFICE OF VELEKA ESKINDE, LLC'; 'Webb Daniel
    Friedlander LLP The Law Office of D. Gill Sperlein'): the one that carries the attorney's surname, else the first,
    the left column's."""
    m = TWO_FIRMS_RE.search(firm or "")
    if not m:
        return firm or ""
    one, two = firm[: m.end()].strip(" ,"), firm[m.end():].strip(" ,")
    sur = (re.sub(r",?\s+(?:Jr|Sr|II|III|IV)\.?$", "", clean(attorney)).split() or [""])[-1].strip(",").lower()
    if sur and len(sur) > 2 and re.search(r"(?i)(?<![A-Za-z])" + re.escape(sur) + r"(?![A-Za-z])", two) \
            and not re.search(r"(?i)(?<![A-Za-z])" + re.escape(sur) + r"(?![A-Za-z])", one):
        return two
    return one


def firm_clean(name) -> str:
    """A firm name with any address, telephone, or email part cut off, or '' when only an address is left:
    'Doe Law Firm, P.O. Box 1234' -> 'Doe Law Firm'; '1100 Poydras Street, Suite 2900' -> ''."""
    s = clean(name)
    s = BAR_LOOKALIKE_RE.sub(" | ", s)                         # 'POOLSON \u05c0ODEN': a Hebrew paseq for the firm's bar
    s = re.sub(r"^(?:and|AND)\s+(?=(?:THE|The)\s)", "", s)     # 'and THE KNOLL LAW FIRM, LLC': co-counsel's firm
    s = re.sub(r",(?:\s*,)+", ",", s)                           # 'THE CALUDA GROUP,, LLC'
    # 'A. A. ADKINSON, ATT, EY, LLC': a word the text layer broke into pieces leaves pieces between commas.
    if any(re.fullmatch(r"[A-Za-z]{1,2}", p.strip()) and p.strip().upper() not in FIRM_PIECES for p in s.split(",")[1:]):
        return ""
    if not s or re.match(r"(?:&|and\s|AND\s)", s):
        return ""                                       # '& DUNBAR, L.L.C.': the tail of a name cut by the line break
    cuts = [m.start() for rx in (FIRM_ADDR_RE, EMAIL_RE, PHONE_RE, CITY_RE) for m in [rx.search(s)] if m]
    if cuts:
        s = s[: min(cuts)]
    s = s.strip(" ,;:-–|/")
    if len(re.findall(r"[A-Za-z]", s)) < 2 or re.search(r"\d{3,}", s) or is_address_line(s):
        return ""
    if re.fullmatch(r"(?i)(?:an?\s+)?(?:attorneys?|counselors?|lawyers?)(?:\s+and\s+counselors?)?\s+at\s+law"
                    r"[\s,.]*(?:(?:a\s+)?(?:professional\s+)?(?:law\s+)?(?:corporation|l\.?\s?l\.?\s?c|"
                    r"l\.?\s?l\.?\s?p|a?\.?\s?p\.?\s?l?\.?\s?c)\.?)?", s):
        return ""                                       # 'Attorney at Law, LLC' alone names no firm
    return s


# Several firms on one line, each ending in its entity suffix, a parenthetical office, or a CM/ECF agency code: 'The
# DeLeo Law Firm, LLC, Brooks Gelpi Haase, LLC, DOJ-Ust' (a news service's new-filing report puts every filer's firm on
# one line).
FIRM_END_RE = re.compile(r"(?:(?<![A-Za-z])(?:L\.?\s?L\.?\s?[CP]|P\.?\s?L\.?\s?L\.?\s?C|A\.?\s?P\.?\s?L\.?\s?C|P\.?\s?L\.?\s?C|A\.?\s?P\.?\s?C|"
                         r"P\.\s?C|LTD|Ltd|L\.?\s?L\.?\s?L\.?\s?P)\.?|\)|(?<![A-Za-z])DOJ-[A-Za-z]+)$")
FIRM_GOES_ON_RE = re.compile(r"(?i)(?:an?\s+(?:professional|law|limited|partnership|registered)|attorneys?'?s?\s+at|"
                             r"counselors?\s+at|inc\b|incorporated|l\.?\s?l\.?\s?[cp]\b|p\.?\s?l\.?\s?l\.?\s?c|"
                             r"a?\.?\s?p\.?\s?l?\.?\s?c\b|p\.\s?c\.|ltd\b|d/b/a|dba\b|f/k/a|esq)")
FIRM_JUNK_RE = re.compile(r"(?i)^\W*(?:attorneys?|counsel|lawyers?)\s+(?:of\s+record\s+)?for\b|\(\s*(?:La\.?|LSBA|Bar)\s*"
                          r"(?:Bar\s*)?(?:Roll\s*)?No|(?<![A-Za-z])T\.\s?A\.?(?![A-Za-z])|^\W*name\s+of\s+(?:filing\s+)?"
                          r"(?:law\s+)?firm\b|^\W*(?:(?:deputy|assistant|chief|senior)\s+)*city\s+attorney\W*$")


def split_firms(firm: str) -> list[str]:
    """The firms on one line: 'Newman, Mathis, Brady & Spedale, PLC, Big Easy Law Group, LLC' -> two; a firm whose
    name runs on past its suffix ('Liskow & Lewis, a Professional Law Corporation') stays one."""
    s = clean(firm)
    out, start = [], 0
    for m in re.finditer(r",\s+", s):
        before, after = s[start: m.start()], s[m.end():]
        if FIRM_END_RE.search(before) and re.match(r"[A-Z]", after) and not FIRM_GOES_ON_RE.match(after) \
                and len(re.findall(r"[A-Za-z]", before)) >= 3:
            out.append(before.strip(" ,"))
            start = m.end()
    out.append(s[start:].strip(" ,"))
    return [x for x in out if x]


def _surname(attorney: str) -> str:
    words = re.sub(r",?\s+(?:Jr|Sr|II|III|IV|V)\.?$", "", clean(attorney)).replace(",", " ").split()
    return words[-1].strip(".").lower() if words else ""


def firm_for(firm, attorney: str = "") -> str:
    """The attorney's firm from a firm line, or '' when the line names none that can be tied to the attorney: the
    address, telephone, and email cut off (firm_clean); of two firms side by side, the attorney's (pick_firm); of
    several firms in a list, the one that carries the attorney's surname, else none ('Achee Law Firm, L.L.C., DOJ-Ust,
    Lugenbuhl Wheaton Peck Rankin & Hubbard' for Renee L. Achee); the attorney's own name before the firm taken off
    ('Justin Paul Lemaire Stone, Pigman, Walther, Wittmann, LLC'); a 'Pro Se' tail dropped; and nothing for a line that
    is the attorney's own name ('Chaz', 'Brian King'), a representation line ('Attorneys for Defendants, ...'), a bar
    number's fragment, a form's blank ('Name of Filing Law Firm'), or a title ('Deputy City Attorney')."""
    raw = clean(firm)
    s = pick_firm(firm_clean(raw), attorney)
    s = re.sub(r"(?i)[\s,;]+pro\s*se\W*$", "", s).strip(" ,;")
    if not s or FIRM_JUNK_RE.search(s):
        return ""
    pieces = split_firms(s)
    if len(pieces) == 1 and raw.startswith(s) and re.search(r",\s*(?:U\.\s?S\.|United\s+States|DOJ-)", raw[len(s):]):
        pieces.append(raw[len(s):])              # 'Det Law Firm, LLC, 433 Metairie Rd., U.S. Trustee': another office
    if len(pieces) > 1:
        sur = _surname(attorney)
        hits = [p for p in pieces if sur and len(sur) > 2 and re.search(r"(?i)(?<![A-Za-z])" + re.escape(sur) + r"(?![A-Za-z])", p)]
        if len(hits) != 1:
            return ""
        s = hits[0]
    words = [w for w in re.split(r"[\s,.]+", clean(attorney)) if w]
    if len(words) >= 2:
        lead = re.match(r"(?i)^" + r"[\s,.]+".join(re.escape(w) for w in words) + r"[\s,.]+(?=[A-Z])", s)
        rest = s[lead.end():] if lead else ""
        if lead and len(re.findall(r"[A-Za-z]", rest)) >= 4 and not FIRM_GOES_ON_RE.match(rest) \
                and not re.match(r"(?i)(?:attorneys?|counsel|lawyers?|law|legal|firm|group|associates|esq|and)\b|&", rest):
            s = s[lead.end():]                   # 'Justin Paul Lemaire Stone, Pigman, ...': the name, then the firm
    own = set(norm_person(attorney).split()) if attorney else set()
    toks = norm_firm(s).split()
    last = re.sub(r"\.", "", s.split()[-1]).lower() if s.split() else ""
    if own and toks and set(toks) <= own and not FIRM_MARK_RE.search(s) and last not in ENTITY_WORDS \
            and not re.search(r"(?i)\b(?:law|legal|firm|and)\b", s):
        return ""                                # the attorney's own name, or part of it, is no firm
    return s


# ---------------------------------------------------------------- evidence rows
def evidence(case, **kw) -> dict:
    """One piece of evidence. Every key is always present ('' or None when unknown); `ref` is the docket number of the
    motion an order grants, and `party_terminated` the date a structured list ends the party's role."""
    ev = {"case": norm_case(case) or clean(case), "attorney": "", "party": "", "party_type": "", "side": "",
          "firm": "", "bar": "", "event": "", "date": "", "source_type": "", "confidence": "", "doc": "", "url": "",
          "quote": "", "roles": [], "cl_attorney_id": None, "docket_id": None, "pro_se": False, "ref": "",
          "party_terminated": None}
    ev.update({k: v for k, v in kw.items() if k in ev})
    ev["attorney"] = clean(ev["attorney"], NAME_MAX)
    ev["party"] = party_case(cut_address(clean(ev["party"], PARTY_MAX)))
    # A courtesy title before a person's name ('Ms. Johaire Walker', 'Fr. Kenneth Hamilton') is not part of the
    # party's name; 'Dr. Pepper Bottling Co.' keeps its title because the rest is not a person's name.
    bare = HONORIFIC_RE.sub("", ev["party"])
    if bare != ev["party"] and _person_like(re.sub(r",?\s+(?:Jr|Sr|II|III|IV)\.?$", "", bare)):
        ev["party"] = bare
    ev["firm"] = firm_for(ev["firm"], ev["attorney"])[:120]
    ev["party_type"] = norm_party_type(ev["party_type"]) if not ev["party_type"].startswith("other (") else ev["party_type"]
    if not ev["side"]:
        ev["side"] = side_of(ev["party_type"]) if ev["party_type"] else ""
    ev["doc"] = clean(ev["doc"])
    ev["ref"] = clean(ev["ref"])
    ev["quote"] = clip(scrub(ev["quote"]))
    ev["roles"] = list(dict.fromkeys(r for r in ev["roles"] if r))
    return ev


def _dedupe(rows: list[dict]) -> list[dict]:
    """One row per (event, attorney, party); the more confident one stays."""
    best: dict[tuple, dict] = {}
    order = []
    for r in rows:
        k = (r["event"], person_key(r["attorney"]), norm_party(r["party"]) or "side:" + r["side"], r["pro_se"])
        if k not in best:
            order.append(k)
            best[k] = r
        elif CONF_RANK[r["confidence"]] > CONF_RANK[best[k]["confidence"]]:
            best[k] = r
    return [best[k] for k in order]


# ---------------------------------------------------------------- names of people
SUFFIX_RE = re.compile(r"(?i)^(?:jr|sr|ii|iii|iv|esq|esquire|t\.?\s*a)\.?$")
NAME_STOP = {"attorney", "attorneys", "counsel", "plaintiff", "plaintiffs", "defendant", "defendants", "court", "judge",
             "motion", "order", "signed", "respectfully", "submitted", "telephone", "facsimile", "email", "suite",
             "street", "llp", "llc", "l.l.c", "law", "firm", "office", "offices", "department", "division", "united",
             "states", "district", "parish", "louisiana", "inc", "corporation", "company", "corp", "the", "of", "and",
             "for", "section", "case", "document", "page", "filed", "clerk", "magistrate", "chief", "general",
             "secretary", "state", "county", "city", "bar", "roll", "no", "trial", "fax", "phone", "box", "group",
             "partners", "associates", "exhibit", "notice", "re", "by", "on", "behalf", "certificate", "service",
             "verification", "hereby", "dated", "date", "signature", "via", "see", "attachment", "plc", "pc", "apc",
             "aplc", "ltd", "co", "bank", "insurance", "american", "national", "orleans", "new", "pro", "se", "hac",
             "vice", "admitted", "pending", "lead", "notary", "public", "commission", "witness",
             # a paper's title ('SUMMARY JUDGMENT' beside a pro se signature is not a person)
             "judgment", "summary", "dismiss", "memorandum", "opposition", "support", "brief", "reply", "response",
             "complaint", "petition", "answer", "damages", "injunction", "relief", "proposed", "amended", "default",
             "jury", "demand", "motions", "owners"}


def _strip_suffix(name: str) -> tuple[str, str]:
    """'Gerald F. Slattery, Jr.' -> ('Gerald F. Slattery', 'jr'); also drops Esq. and T.A."""
    s = clean(name).replace("’", "'")
    suffix = ""
    while True:
        m = re.search(r"(?:,\s*|\s+)(Jr|Sr|II|III|IV|Esq|Esquire|T\.\s?A|TA)\.?\s*,?$", s, re.I) \
            or re.search(r",\s*(V)\.?\s*,?$", s)                 # 'John H. Musser, V' (a comma before a bare V)
        if not m:
            break
        tok = m.group(1).lower().replace(" ", "")
        if tok in ("jr", "sr", "ii", "iii", "iv", "v") and not suffix:
            suffix = tok
        s = s[: m.start()].rstrip(" ,")
    return s, suffix


def from_last_first(name: str) -> str:
    """'Burr, Shannon' -> 'Shannon Burr'; 'Slattery, Gerald, Jr.' -> 'Gerald Slattery, Jr.'."""
    s = clean(name)
    parts = [p.strip() for p in s.split(",") if p.strip()]
    suffix = [p for p in parts[1:] if SUFFIX_RE.match(p)]
    parts = [p for p in parts if not SUFFIX_RE.match(p)]
    if len(parts) < 2:
        return s
    out = f"{parts[1]} {parts[0]}"
    if suffix:
        out += ", " + suffix[0]
    return out


def norm_person(name) -> str:
    """'Shannon C. Burr' -> 'shannon c burr'; 'Burr, Shannon' -> 'shannon burr'; drops Jr./Sr./II/III/IV/Esq./T.A."""
    s, _ = _strip_suffix(_ascii(str(name or "")))
    s = re.sub(r"^(?:Mr|Mrs|Ms|Dr|Hon|Honorable)\.?\s+", "", s, flags=re.I)
    if "," in s:
        s = from_last_first(s)
    s = s.lower().replace("'", "").replace("-", "")
    return " ".join(re.findall(r"[a-z0-9]+", s))


def person_key(name) -> tuple[str, str]:
    t = norm_person(name).split()
    if not t:
        return ("", "")
    return (t[-1], t[0] if len(t) > 1 else "")


def same_person(a, b) -> bool:
    """Same last and first name, middle names or initials compatible, and no clash of Jr./Sr./II/III."""
    ta, tb = norm_person(a).split(), norm_person(b).split()
    if len(ta) < 2 or len(tb) < 2 or ta[-1] != tb[-1] or ta[0] != tb[0]:
        return False
    sa, sb = _strip_suffix(str(a or ""))[1], _strip_suffix(str(b or ""))[1]
    if sa and sb and sa != sb:
        return False
    for x, y in zip(ta[1:-1], tb[1:-1]):
        if len(x) > 1 and len(y) > 1:
            if x != y:
                return False
        elif x[0] != y[0]:
            return False
    return True


# Given names and the short forms attorneys go by. A short form joins a full name only with other evidence of the
# same person (a shared case read from different sources, a shared firm, or the same bar number): see name_link().
NICKNAMES = {
    "alexander": "alex al xander", "albert": "al bert", "allen": "al", "andrew": "andy drew", "anthony": "tony",
    "benjamin": "ben benji", "bradley": "brad", "charles": "charlie chuck chas", "christopher": "chris kit",
    "daniel": "dan danny", "david": "dave davy", "donald": "don donnie", "douglas": "doug", "edward": "ed eddie ted ned",
    "elizabeth": "liz beth betsy betty lisa eliza", "frederick": "fred freddie", "gerald": "jerry gerry",
    "gregory": "greg", "henry": "hank harry", "jacob": "jake", "james": "jim jimmy jamie", "jeffrey": "jeff",
    "jennifer": "jen jenny", "john": "jack johnny jon", "jonathan": "jon jonny", "joseph": "joe joey",
    "joshua": "josh", "katherine": "kate katie kathy kat", "catherine": "cathy kate katie", "kenneth": "ken kenny",
    "lawrence": "larry", "margaret": "meg maggie peggy", "matthew": "matt", "michael": "mike mick mickey",
    "nathaniel": "nate nat", "nathan": "nate", "nicholas": "nick nicky", "nicolas": "nick", "patrick": "pat",
    "patricia": "pat patty trish", "peter": "pete", "philip": "phil", "phillip": "phil", "raymond": "ray",
    "rebecca": "becky becca", "richard": "rick rich dick ricky", "robert": "rob bob bobby robbie bert",
    "ronald": "ron ronnie", "samuel": "sam sammy", "stephen": "steve", "steven": "steve", "susan": "sue suzy",
    "theodore": "ted teddy", "thomas": "tom tommy", "timothy": "tim timmy", "victoria": "vicky tori",
    "walter": "walt wally", "william": "will bill billy willie", "zachary": "zach zack", "abigail": "abby",
    "deborah": "debbie deb", "jessica": "jess jessie", "kimberly": "kim", "christina": "tina chris",
    "christine": "chris tina", "stanley": "stan", "gabriel": "gabe", "mitchell": "mitch", "randall": "randy",
    "russell": "russ", "vincent": "vince", "terrence": "terry", "terence": "terry", "jerome": "jerry",
    "leonard": "len lenny", "louis": "lou", "eugene": "gene", "frank": "frankie", "francis": "frank fran",
    "harold": "hal harry", "howard": "howie", "kristopher": "kris", "kristen": "kris", "lindsay": "lindsey",
}
_NICK_OF: dict[str, set[str]] = {}
for _full, _shorts in NICKNAMES.items():
    for _s in _shorts.split():
        _NICK_OF.setdefault(_s, set()).add(_full)
NICKNAME_FORMS = frozenset(k for k in _NICK_OF if k not in NICKNAMES)   # 'dave', 'alex'; not 'frank', a name itself


def _first_names_agree(a: str, b: str) -> str:
    """'' when two given names cannot be one person's; 'same' when equal; 'initial' ('j' and 'john');
    'nickname' ('alex' and 'alexander', 'jack' and 'john')."""
    if a == b:
        return "same"
    if len(a) == 1 or len(b) == 1:
        return "initial" if a[0] == b[0] else ""
    if a in _NICK_OF.get(b, ()) or b in _NICK_OF.get(a, ()) or _NICK_OF.get(a, set()) & _NICK_OF.get(b, set()):
        return "nickname"
    return ""


def _middles_agree(ma: list[str], mb: list[str]) -> bool:
    for x, y in zip(ma, mb):
        if len(x) > 1 and len(y) > 1:
            if x != y:
                return False
        elif x[0] != y[0]:
            return False
    return True


def name_suffix(name) -> str:
    """'jr', 'sr', 'ii', 'iii', 'iv', 'v', or '': the generation a name carries, part of who the person is."""
    return _strip_suffix(str(name or ""))[1]


def name_link(a, b) -> str:
    """How two spellings can name one person: 'same' (same_person: the same first and last name, middle names or
    initials agreeing, no clash of Jr./Sr./II/III), 'variant' (a form that is the same person only when other evidence
    agrees: an initial for the given name, 'E. Madison Barton' and 'Emma Madison Barton'; a short form, 'Alex Saunders'
    and 'Alexander R. Saunders'; a leading initial dropped, 'J. Megan Daily' and 'Megan Daily'), or '' (two people:
    another surname, given names or middle names that differ, or another generation)."""
    if same_person(a, b):
        return "same"
    sa, sb = name_suffix(a), name_suffix(b)
    if sa and sb and sa != sb:
        return ""
    ta, tb = norm_person(a).split(), norm_person(b).split()
    if len(ta) < 2 or len(tb) < 2 or ta[-1] != tb[-1]:
        return ""
    if _first_names_agree(ta[0], tb[0]) and _middles_agree(ta[1:-1], tb[1:-1]):
        return "variant"
    for x, y in ((ta, tb), (tb, ta)):          # 'J. Megan Daily' ~ 'Megan Daily' (or 'Megan R. Daily')
        if len(x) >= 3 and len(x[0]) == 1 and len(x[1]) > 1 and x[1] == y[0] and _middles_agree(x[2:-1], y[1:-1]):
            return "variant"
    return ""


def _cap_word(w: str) -> str:
    """Title case for one word of an all-capitals name: MCKAY -> McKay, O'BRIEN -> O'Brien, SMITH-JONES -> Smith-Jones."""
    if re.fullmatch(r"(?i)(?:ii|iii|iv|vi|vii|viii)\.?,?", w):
        return w.upper()
    m = re.fullmatch(r"(?i)(jr|sr|esq)(\.?)(,?)", w)
    if m:
        return m.group(1).capitalize() + (m.group(2) or ".") + m.group(3)
    parts = re.split(r"([-'’])", w.lower())
    out = []
    for i, p in enumerate(parts):
        if p in ("-", "'", "’") or not p:
            out.append(p)
        elif p == "s" and i >= 2 and parts[i - 1] in ("'", "’"):
            out.append(p)  # ATTORNEY'S -> Attorney's
        elif re.match(r"mc[a-z]{2,}", p):
            out.append("Mc" + p[2:].capitalize())
        else:
            out.append(p[:1].upper() + p[1:])
    return "".join(out)


def _cap_mixed(w: str) -> str:
    """'McCABE' -> 'McCabe', 'LeCOMPTE' -> 'LeCompte', "O'BRIEN" -> "O'Brien"."""
    m = MIXED_CAPS_RE.match(w)
    return m.group(1) + m.group(2).capitalize() + m.group(3) if m else w


def display_name(name) -> str:
    """'DONALD E. MCKAY, JR.' -> 'Donald E. McKay, Jr.'; mixed case is kept; spacing and ' , Jr.' are tidied."""
    s = clean(name).strip(" ,;:")
    s = re.sub(r"\s+,", ",", s)
    s = re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", s)
    letters = [c for c in s if c.isalpha()]
    if letters and (all(c.isupper() for c in letters) or all(c.islower() for c in letters)):
        s = " ".join(_cap_word(w) for w in s.split())
    else:
        # 'BRIAN M. LeCOMPTE', 'RYAN M. McCABE': a name in capitals but for a prefix the source kept in small letters.
        words = s.split()
        long = [w for w in words if len(re.sub(r"[^A-Za-z]", "", w)) >= 2 and not re.fullmatch(r"(?:II|III|IV|VI|VII|VIII),?", w)]
        caps = [w for w in long if re.fullmatch(r"[^a-z]+", w) or MIXED_CAPS_RE.match(w)]
        if long and len(caps) == len(long):
            s = " ".join(_cap_mixed(w) if MIXED_CAPS_RE.match(w) else _cap_word(w) if re.fullmatch(r"[^a-z]+", w) else w
                         for w in words)
    s = re.sub(r"(?i),?\s+(jr|sr)\.?$", lambda m: ", " + m.group(1).capitalize() + ".", s)
    s = re.sub(r"^([A-Z][a-z]+ [A-Z]),(?= [A-Z][a-z])", r"\1.", s)   # 'Christopher T, Grace, III': the initial's period
    # 'M olly McDiarmid': a first letter split from the rest of its word by the PDF's text layer ('J van Meerveld' stays).
    s = SPLIT_INITIAL_RE.sub(lambda m: m.group(1) + m.group(2) if m.group(2).lower() not in NAME_PARTICLES else m.group(), s)
    return s[:NAME_MAX]


# ---------------------------------------------------------------- the attorney-name gate
# Words that never stand in a person's name on a counsel list: a role ('Plaintiff', 'Both', 'Pro se'), a firm or an
# office ('LLC', 'Law Firm', 'Department'), a caption ('v.', 'et al'), a court's or a list's label ('Judge(s):',
# 'Civil Rights, Other Federal Civil Rights'). 'Court', 'Case', 'Parish', 'Street', 'Page', 'Law', and 'Bank' are left
# out: each is a given name or a surname of an attorney of this court ('Court C. VanTassell', 'Case Thomas Mayer').
ATTY_DENY = {
    "plaintiff", "plaintiffs", "defendant", "defendants", "both", "petitioner", "petitioners", "respondent", "respondents",
    "intervenor", "intervenors", "appellant", "appellee", "claimant", "claimants", "movant", "garnishee", "none",
    "unknown", "unidentified", "party", "parties", "other", "others", "llc", "llp", "lllp", "pllc", "plc", "aplc", "apc",
    "alc", "inc", "incorporated", "corp", "corporation", "company", "co", "ltd", "limited", "firm", "offices",
    "associates", "partners", "attorneys", "lawyers", "department", "dept", "division", "government",
    "commission", "university", "trust", "insurance", "services", "group", "vs", "versus", "judge", "owner", "owners",
    "judges", "magistrate", "clerk", "district", "united", "states", "motion", "order", "memorandum", "exhibit",
    "document", "filed", "signature", "certificate", "service", "civil", "rights", "federal", "contract", "tort",
    "personal", "injury", "property", "of", "for", "the", "and", "on", "behalf", "to", "in", "re", "dist", "ct",
    "eastern", "louisiana"}
ATTY_TITLE_RE = re.compile(r"(?i)^(?:(?:mr|mrs|ms|dr|hon|honorable|atty|attorney|ausa|sausa|aag|ada|counselor)\.?\s+)+")
NICKNAME_RE = re.compile(r"\([^()]{1,24}\)|[\"“”][^\"“”]{1,24}[\"“”]")   # 'Harry (Hal) Moffett', 'James "Jim" Roe'
MIXED_CAPS_RE = re.compile(r"^(Mc|Mac|Le|La|De|Di|Du|Van|O['’])([A-Z]{2,})([.,]?)$")      # 'McCABE', 'LeCOMPTE'


def attorney_name(name) -> str:
    """The name of a person as a counsel record keeps it, or '' when the text is not a person's name. Repairs: a
    courtesy or office title before the name ('AUSA Andre J. Lagarde'), a nickname in parentheses or quotation marks
    ('Harry (Hal) McClellan Moffett IV'), the suffix 'I' CM/ECF and Westlaw print after some names ('Trey Michael
    Williams, I'), a scanned 'Il.' for II, and capitals ('BRIAN M. LeCOMPTE'). Refused: a date, a case number, a sum of
    money, or anything else with a digit; an email address; a role word ('Plaintiff', 'Both', 'Pro se'); a caption
    ('London v. Gex et al'); a label ('Judge(s): ...'); a firm, office, or court; a single word; a word broken by a
    comma ('Chri,slopher'); text of more than six words; and letters read from a scanned page's rule or seal."""
    s = clean(name, 200).strip(" ,;:")
    s = re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", s)
    if not s or re.search(r"[\d@©#$%&*_=+<>|~^\\/:;\[\]{}]", s):
        return ""
    s = ATTY_TITLE_RE.sub("", s)
    s = NICKNAME_RE.sub("", s)
    if re.search(r"[()\"“”]", s):
        return ""
    s = re.sub(r",?\s+Il\.?$", " II", s)                                    # OCR: 'JUSTIN R. GAUDIO, Il.'
    s = re.sub(r",?\s+I\.?$", "", s)                                        # 'Trey Michael Williams, I'
    s = " ".join(s.split()).strip(" ,")
    s = re.sub(r"(?i),?\s+(?:LSBA|La\.?\s*Bar)(?:\s+No\.?)?$", "", s)          # 'Hannah E. Mayeaux, LSBA'
    if re.search(r"[A-Za-z],[A-Za-z]", s) or re.search(r"(?i)\bpro\s*-?\s*se\b|\bet\.?\s+al\b", s) \
            or re.search(r"\sv\.?\s|\s(?:vs|VS|Vs)\.?\s", s):              # a caption ('London v. Gex'); 'Adam V. Vickers' stays
        return ""
    bare, _ = _strip_suffix(s)
    if "," in bare:                                                        # 'Burr, Shannon': last name first
        if bare.count(",") > 1 or re.search(r",\s*[A-Z]{2}\.?$", bare):     # 'Harahan, LA': a place
            return ""
        s = from_last_first(s)
        bare, _ = _strip_suffix(s)
    toks = [t.strip(".'’-") for t in bare.split()]
    if not 2 <= len(toks) <= 6 or any(not t for t in toks):
        return ""
    if any(t.lower() in ATTY_DENY for t in toks):
        return ""
    if not all(re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ.'’-]*", t) for t in bare.split()):
        return ""
    if len(toks[-1]) < 2 or not any(len(t) >= 3 for t in toks):
        return ""                                                          # 'Mm Ey', 'J. R.': not a whole name
    if not any(re.search(r"(?i)[aeiouy]", t) for t in toks if len(t) >= 3):
        return ""
    out = display_name(s)
    if not out or len(out) > NAME_MAX:
        return ""
    return out


SPLIT_INITIAL_RE = re.compile(r"(?<![A-Za-z.'’])([A-Z]) ([a-z]{2,})(?![A-Za-z])")
NAME_PARTICLES = {"van", "von", "de", "del", "della", "der", "den", "di", "da", "du", "la", "le", "dos", "das", "st", "ten",
                  "ter", "and", "et", "al"}


def party_case(name) -> str:
    """A party's name as the court's lists print it, with the letters of a company's suffix or a country restored:
    'Santander Consumer Usa Inc.' -> 'Santander Consumer USA Inc.'; 'Sherri L. Swanson/' -> 'Sherri L. Swanson'."""
    s = clean(name).rstrip(" /|\\")
    s = re.sub(r"\bUsa\b", "USA", s)
    s = re.sub(r"\b(Llc|Llp|Pllc|Aplc)\b\.?", lambda m: m.group(1).upper(), s)
    return s


def _person_like(name: str) -> bool:
    """Two to six words that read as a person's name: no digits, no firm or court words."""
    s, _ = _strip_suffix(clean(name))
    s = re.sub(r"^(?:Mr|Mrs|Ms|Dr|Hon)\.?\s+", "", s)
    if not s or len(s) > NAME_MAX or re.search(r"[\d@&/\\()\[\]{}:;$%*_=+<>|~^\"]", s):
        return False
    if re.search(r",\s*[A-Z]{2,3}\.?$", s) or re.search(r"[A-Za-z],[A-Za-z]", s):
        return False                              # 'Harahan, LA', 'Morgan, RPR, CCR' (a place, a credential), 'Chri,slopher'
    toks = s.replace(",", " ").split()
    if not 2 <= len(toks) <= 6:
        return False
    if any(t.lower().strip(".'’") in NAME_STOP for t in toks):
        return False
    if any(re.fullmatch(r"(?:[A-Za-z]\.){2,}[A-Za-z]?\.?", t) and t.replace(".", "").lower() in ENTITY_WORDS
           or t.lower().strip(".,") in ("gmbh", "pllc", "incorporated", "limited") for t in toks):
        return False                              # 'BULK TRADING S.A.' is a company
    if not all(re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ.'’-]*", t) for t in toks):
        return False
    if not toks[0][0].isupper() or not toks[-1][0].isupper():
        return False
    if len(toks[-1].strip(".")) < 2:          # ends on an initial: a cut-off name
        return False
    if not any(len(t.strip(".'’-")) >= 3 for t in toks):
        return False                              # 'Mm Ey': letters read from a scanned page's rule or seal
    return any(len(t.strip(".'’")) >= 2 for t in toks[:-1]) or len(toks) >= 3


# ---------------------------------------------------------------- names of parties and firms
ENTITY_WORDS = {"inc", "incorporated", "llc", "lc", "corp", "corporation", "co", "company", "ltd", "limited", "lp",
                "llp", "lllp", "plc", "pllc", "pc", "apc", "aplc", "pa", "na", "sa", "ag", "gmbh", "bv", "nv", "et", "al"}
ALIAS_RE = re.compile(r"(?i)(?<!\s)\s+(?:d/b/a|f/k/a|a/k/a|n/k/a|dba|fka|aka|formerly\s+known\s+as|doing\s+business\s+as)\b.*$")


def norm_party(name) -> str:
    """'Chevron U.S.A., Inc.' -> 'chevron usa'; 'Louisiana, State' -> 'louisiana state'; drops d/b/a tails and 'et al'."""
    s = _ascii(clean(name)).replace("’", "'")
    s = ALIAS_RE.sub("", s)
    s = s.lower().replace("&", " and ")
    s = re.sub(r"\bet\s+al\b\.?", " ", s)
    s = re.sub(r"(?<=\w)\.(?=\w)", "", s)          # U.S.A. -> USA., L.L.C. -> LLC.
    s = s.replace("'", "")
    toks = re.findall(r"[a-z0-9]+", s)
    while toks and toks[-1] in ENTITY_WORDS:
        toks.pop()
    if toks and toks[0] == "the":
        toks = toks[1:]
    return " ".join(toks)


PARTY_QUALIFIERS = {"ex", "through", "individually", "as", "in", "on", "by", "et", "successor", "formerly", "now", "its",
                    "acting", "doing", "also", "dba", "fka", "aka", "nka", "who", "which", "a", "an", "solely",
                    "personally", "derivatively", "separately"}


def same_party(a, b) -> bool:
    """Equal names after norm_party, or one name that continues the other with a qualifier ("Louisiana State" and
    "Louisiana State, ex rel. Jeff Landry"). "Chevron U.S.A. Inc." and "Chevron U.S.A. Holdings Inc." stay apart."""
    na, nb = norm_party(a), norm_party(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = na.split(), nb.split()
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(short) < 2:
        return False
    return long_[: len(short)] == short and long_[len(short)] in PARTY_QUALIFIERS


FIRM_SUFFIXES = ["L.L.P.", "L.L.C.", "LLP", "LLC", "PLLC", "P.L.L.C.", "APLC", "A.P.L.C.", "APC", "A.P.C.", "PLC",
                 "P.L.C.", "P.C.", "PC", "LC", "L.C.", "LLLP", "P.A.", "PA", "LPA", "L.P.", "LP", "N.A."]
SMALL_WORDS = {"of", "and", "the", "at", "for", "in", "on", "a", "an", "to"}
FIRM_MARK_RE = re.compile(r"(?:\b(?:L\.?\s?L\.?\s?P|L\.?\s?L\.?\s?C|P\.?L\.?L\.?C|A\.?\s?P\.?\s?L\.?\s?C|A\.?P\.?C|P\.?L\.?C|"
                          r"P\.\s?C|L\.?C|LLLP|L\.?P\.?A)\b\.?|\bLaw\s+(?:Firm|Offices?|Group|Center|Partners|Corporation)\b|"
                          r"\bAttorneys?\s+General\b|\bDepartment\s+of\s+Justice\b|\bU\.?\s?S\.?\s+Attorney|\bLegal\s+(?:Aid|Services)\b|"
                          r"\bPublic\s+Defender|&|\bProfessional\s+(?:Law\s+)?Corporation\b)", re.I)


def display_firm(name) -> str:
    """'GORDON REES SCULLY MANSUKHANI, LLP' -> 'Gordon Rees Scully Mansukhani, LLP'; a firm's own mixed case is kept;
    a trailing office in parentheses ('Kean Miller LLP (New Orleans)') is dropped."""
    s = _firm_ocr(clean(name)).strip(" ,;:")
    s = re.sub(r"^(?:and|AND)\s+(?=(?:THE|The)\s)", "", s)     # 'and THE KNOLL LAW FIRM, LLC'
    s = re.sub(r",(?:\s*,)+", ",", s)                           # 'THE CALUDA GROUP,, LLC'
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s).strip(" ,;:")
    s = re.sub(r",(?=[A-Za-z]{2})", ", ", s)                    # 'BEARMAN,CALDWELL'
    s = re.sub(r"\s+,", ",", s)                                 # 'GALLOWAY , JOHNSON'
    s = re.sub(r"(?<![A-Za-z.])P\.\s?C(?![A-Za-z.])", "P.C.", s)  # 'P.C' (the last period lost)
    s = re.sub(r"(?<![A-Za-z.])((?:[ALP]\.\s){1,3}+[CP]\.)(?=\s*$|,)",       # 'AREAUX L. L. C.' -> 'AREAUX L.L.C.'
               lambda m: m.group(1).replace(" ", "") if m.group(1).replace(" ", "") in ("L.L.C.", "L.L.P.", "P.L.L.C.",
                                                                                     "A.P.L.C.", "L.C.", "L.P.", "A.P.C.")
               else m.group(1), s)
    s = re.sub(r"(?<![A-Za-z.])L\.\s?L\.\s?([CP])(?:\.|(?=\s*$|,))", r"L.L.\1.", s)   # 'L. L. P' -> 'L.L.P.'
    letters = [c for c in re.sub(r"(?i)(?<![A-Za-z])[adfn]/[bk]/a(?![A-Za-z])|\bMc(?=[A-Z]{2})", "", s) if c.isalpha()]
    if letters and all(c.isupper() for c in letters):     # 'SCHONEKAS, EVANS, McGOEY &' reads as capitals
        out = []
        for i, w in enumerate(s.split()):
            core = w.rstrip(",;")
            tail = w[len(core):]
            if core.rstrip(".").upper() in ("LLC", "LLP", "PLLC", "APLC", "LLLP") and i:
                out.append(core.rstrip(".").upper() + tail)      # 'HALE DEVALL, LLC.': the sentence's period
            elif core.upper() in (x.upper() for x in FIRM_SUFFIXES) or re.fullmatch(r"(?:[A-Z]\.)+[A-Z]\.?", core) \
                    or re.fullmatch(r"[B-DF-HJ-NP-TV-XZ]{2,4}|[B-DF-HJ-NP-TV-XZ]{5,7}", core):   # 'LNG', 'MGMTL': letters
                out.append(core.upper() + tail)
            elif re.fullmatch(r"(?i)[adfn]/[bk]/a", core):
                out.append(core.lower() + tail)
            elif core == "&":
                out.append(w)
            elif i and core.lower() in SMALL_WORDS:
                out.append(core.lower() + tail)
            elif "/" in core:                        # 'DRAGADOS/HAWAIIAN DREDGING/ORION'
                out.append("/".join(_cap_word(x) if x else x for x in core.split("/")) + tail)
            else:
                out.append(_cap_word(core) + tail)
        s = " ".join(out)
    s = re.sub(r"\b(Llc|Llp|Pllc|Aplc|Plc|Lpa|Lllp)\b\.?", lambda m: m.group(1).upper(), s)   # 'Cara Stone, Llp.'
    s = re.sub(r",\s*LCC\.?$", ", LLC", s)            # 'COSSICH, SUMICH, PARSIOLA & TAYLOR, LCC': the suffix mistyped
    s = re.sub(r"(?i)(?<![A-Za-z])DOJ-([A-Za-z]+)", lambda m: "DOJ-" + m.group(1).upper(), s)   # 'Doj-Usao', 'DOJ-Enrd'
    # A word without a vowel is letters ('Sbsb Eastham' -> 'SBSB Eastham').
    s = re.sub(r"(?<![\w'’.&-])([B-DF-HJ-NP-TV-XZ][b-df-hj-np-tv-xz]{2,4})(?![\w'’-])",
               lambda m: m.group(1) if m.group(1) in ("Ltd", "Std", "Mgmt") else m.group(1).upper(), s)
    return s[:120]


# Small capitals read as a capital, a space, and the rest of the word: 'B Roussard & Dove', 'Mouledoux, B Land,
# L Egrand & B Rackett', 'K Ing and Jurgens', 'Irpino, a Vin Hawkins'. Only at the start of the name or of one of its
# names (after a comma, '&', or 'and'), so an initial inside a person's name ('John W Redmann') stays.
FIRM_OCR_RE = re.compile(r"(^|,\s|&\s|\band\s)([B-HJ-Z]) ([A-Z][a-z]+)(?![\w'’])")
FIRM_OCR_A_RE = re.compile(r"(,\s)a ((?!Professional|Law|Limited|Partnership|Corporation|Registered)[A-Z][a-z]+)(?![\w'’])")


def _firm_ocr(s: str) -> str:
    s = FIRM_OCR_RE.sub(lambda m: m.group(1) + m.group(2) + m.group(3).lower(), s)
    s = FIRM_OCR_A_RE.sub(lambda m: m.group(1) + "A" + m.group(2).lower(), s)
    return re.sub(r"(?<=\bLaw )Rirm\b", "Firm", s)


def norm_firm(name) -> str:
    """The key that one firm's spellings share: 'Kean Miller LLP (New Orleans)' and 'KEAN MILLER (Baton Rouge)' ->
    'kean miller'; 'Fisher & Phillips LLP' and 'Fisher Phillips, LLP' -> 'fisher phillips'; 'Breazeale, Sachse & Wilson,
    L. L. P' -> 'breazeale sachse wilson'; 'Law Office of John D. Sileo' and 'John D. Sileo, L.L.C.' -> 'john d sileo';
    'The Dill Firm, APLC' and 'Dill Law Firm, APLC' -> 'dill law'; 'Roedel Parsons ... & Pisano, A Law Corpor' (cut)
    -> 'roedel parsons ... pisano'. 'Murray Law Firm' and 'Murray Law Office' stay apart."""
    s = _ascii(_firm_ocr(clean(name)))
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    s = re.sub(r"(?i)(?<!\s)\s+(?:d/b/a|dba)\b.*$", "", s)                     # '... APLC dba Pulse Law Group'
    s = re.sub(r"(?i),?\s*(?:a\s+)?professional\s+(?:law\s+)?corp(?:oration|\b\.?)|,?\s*a\s+law\s+corp\w*\.?|"
               r",?\s*attorney'?s?\s+(?:and\s+counselors?\s+)?at\s+law\b|,?\s*esq(?:uire)?\b\.?", "", s)
    s = s.lower().replace("&", " and ").replace("+", " and ")
    s = re.sub(r"(?<=\w)\.(?=\w)", "", s).replace("'", "")
    toks = re.findall(r"[a-z0-9]+", s)
    joined: list[str] = []
    run = False
    for t in toks:                                   # a run of single letters is one word: 'l l p' -> 'llp'
        if len(t) == 1 and t.isalpha() and joined and run:
            joined[-1] += t
        else:
            joined.append(t)
        run = len(t) == 1 and t.isalpha()
    toks = [t for t in joined if t != "and"]
    while toks and toks[-1] in ENTITY_WORDS:
        toks.pop()
    if toks and toks[0] == "the":
        toks = toks[1:]
    if len(toks) > 3 and toks[:2] == ["law", "firm"] and toks[2] == "of":
        toks = toks[3:]
    elif len(toks) > 3 and toks[0] == "law" and toks[1] in ("office", "offices") and toks[2] == "of":
        toks = toks[3:]
    if len(toks) > 2 and toks[-2:] == ["law", "firm"]:
        toks = toks[:-1]
    elif len(toks) > 1 and toks[-1] == "firm":
        toks[-1] = "law"
    while toks and toks[-1] in ENTITY_WORDS:
        toks.pop()
    return " ".join(toks)


def firm_from_contact(contact_raw) -> str:
    """The firm from a CM/ECF contact block: its first line, unless that line is an address, a telephone or email
    line, a city-state-zip line, or 'PRO SE'. Nothing else of the contact block is kept."""
    for line in str(contact_raw or "").splitlines():
        s = clean(line)
        if not s:
            continue
        if (re.search(r"(?i)\bpro\s*se\b", s) or is_contact_line(s) or re.match(r"^\d", s)
                or re.match(r"(?i)^(?:attorneys?\s+at\s+law|esq)", s)):
            return ""
        f = firm_clean(s)                            # 'Doe Law Firm, P.O. Box 1234' -> 'Doe Law Firm'; an address -> ''
        if not f or is_address_line(f):
            return ""
        # 'One Shell Square', 'Pan-American Life Center', 'Canal Place': a building opens a solo lawyer's block.
        if BUILDING_RE.search(f) and not FIRM_MARK_RE.search(f) and not re.search(r"(?i)\b(?:firm|law|legal|attorneys?)\b", f):
            return ""
        return display_firm(f)
    return ""


BUILDING_RE = re.compile(r"(?i)\b(?:Square|Center|Centre|Place|Plaza|Tower|Building|Bldg|Complex)\.?$|^(?:One|Two|Three|\d+)\s+\w+\s+"
                         r"(?:Square|Center|Centre|Place|Plaza|Tower|Building)\b|^Place\s+St\.?\s")


# ---------------------------------------------------------------- party lists in docket text and filings
ROLE_RE = re.compile(r"^(?:the\s+)?(?:(?:removing|moving|nominal|settling|remaining|all|named|individual)\s+)?"
                     r"(?P<role>(?:(?:third[-\s]?party|intervenor|intervening|counter[-\s]?|cross[-\s]?|"
                     r"consolidated|limitation)\s*)?(?:plaintiffs?|defendants?|petitioners?|respondents?|claimants?|"
                     r"complainants?|intervenors?|movants?|garnishees?|appell(?:ee|ant)s?|relators?|interested\s+part(?:y|ies))"
                     r"(?:[-\s]in[-\s](?:limitation|intervention))?"   # 'Petitioners-in-Limitation', 'Plaintiffs-in-Intervention'
                     r"(?:\s*[-/]\s*(?:(?:counter|cross)(?:[-\s]?claim)?[-\s]?)?(?:plaintiffs?|defendants?|claimants?|intervenors?)(?:-in-\w+)?|"
                     # 'Plaintiff and Counter-Claim Defendant', 'Defendant and Third-Party Plaintiff': one party's two roles
                     r"\s+and\s+(?:(?:counter|cross)(?:[-\s]?claim)?[-\s]?|third[-\s]?party\s+)"
                     r"(?:plaintiffs?|defendants?|claimants?)(?:-in-\w+)?)?)"
                     r"(?=$|[\s,:;.])\s*[,:;]?\s*", re.I)
# The first of a party's two roles: 'Plaintiff/Counter-Defendant' -> 'Plaintiff'.
ROLE_SPLIT_RE = re.compile(r"(?<!\s)\s*+[-/]\s*+(?=(?:(?:counter|cross)(?:[-\s]?claim)?)?[-\s]?(?:plaintiff|defendant|claimant))|"
                           r"(?<!\s)\s++and\s++(?=counter|cross|third)", re.I)
# A group of parties named by its side, not a party's name: 'All Plaintiffs', 'Chevron Defendants'.
GROUP_RE = re.compile(r"^(?:[A-Z][\w.&'’-]*\s+){0,3}(?P<role>Plaintiffs?|Defendants?|Complainants?|Petitioners?|"
                      r"Respondents?|Claimants?|Intervenors?|Movants?|PLAINTIFFS?|DEFENDANTS?)$")
US_STATES = (r"Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
             r"Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
             r"Mississippi|Missouri|Montana|Nebraska|Nevada|New\s+Hampshire|New\s+Jersey|New\s+Mexico|New\s+York|"
             r"North\s+Carolina|North\s+Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode\s+Island|South\s+Carolina|"
             r"South\s+Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West\s+Virginia|Wisconsin|Wyoming|Delaware")
ENTITY_PIECE_RE = re.compile(r"(?i)^(?:inc|incorporated|l\.?\s?l\.?\s?c|corp|corporation|co|company|ltd|limited|l\.?p|"
                             r"l\.?l\.?p|n\.?a|p\.?c|a\.?p\.?l\.?c|p\.?l\.?c|p\.?l\.?l\.?c|s\.?a|ag|gmbh|b\.?v|n\.?v|"
                             r"et\s+al|jr|sr|ii|iii|iv|v|esq)\.*,?$"
                             rf"|^(?:Inc|LLC|L\.L\.C|Corp|Co|Ltd|LP|L\.P)\.?\s+(?:{US_STATES})$")
JOIN_PIECE_RE = re.compile(r"(?i)^(?:ex\s+rel|f/k/a|d/b/a|a/k/a|n/k/a|individually|through|as\s|in\s+(?:his|her|its|their)\s|"
                           r"on\s+behalf|successor|formerly|solely|personally|separately|(?:severally\s+)?subscribing\b|"
                           r"(?:a\s+)?joint\s+venture\b)")
TITLE_PIECE_RE = re.compile(r"^(?:Attorney\s+General|Secretary|Sheriff|Commissioner|Director|Warden|Mayor|Governor|"
                            r"Superintendent|Trustee|Administrator|Administratrix|Executor|Executrix|Tutor|Tutrix|Curator|"
                            r"Chairman|President)\b")
SUBUNIT_RE = re.compile(r"^(?:Office|Division|Bureau|Section|Unit)\s+of\b")
BAD_PARTY_RE = re.compile(r"\d:\d\d-|[()]|\b(?:MOTION|Motion|ORDER|Order|Stay|Entered|Exhibits?|EXHIBIT|Memorandum|"
                          r"MEMORANDUM|Document|Nos?\.|Pleadings?|Reply|REPLY|Response|RESPONSE|Opposition|Hearing|"
                          r"Judgment|Complaint|COMPLAINT|Leave|Remand|Submission|Attachments?|Filing|receipt|Notice|"
                          r"NOTICE|Cases?)\b")
# 'Chevron U.S.A. Inc. Chevron U.S.A. Holdings Inc.': two names run together without a comma.
RUN_ON_RE = re.compile(rf"\b(?:Inc|Corp|Ltd|LLC|L\.L\.C)\.?\s+(?!(?:{US_STATES}|Inc|LLC|Corp|Co|Ltd|of|and|d/b/a|dba|f/k/a|"
                       r"a/k/a)\b)[A-Z][a-z]")
ABBREV_END = {"inc", "co", "corp", "ltd", "jr", "sr", "bros", "no", "esq", "assn", "dept", "mfg", "intl", "natl", "st"}
# A name that ends in one of these is a whole party, so 'X and Y' after it names a second party.
AND_END = {"inc", "incorporated", "llc", "lc", "corp", "corporation", "co", "company", "ltd", "limited", "lp", "llp", "plc",
           "pllc", "pc", "apc", "aplc", "na", "sa", "parish", "state", "city", "county", "louisiana", "america",
           "commission", "authority", "government", "plaintiff", "plaintiffs", "defendant", "defendants", "jr", "sr",
           "ii", "iii", "iv"}
AND_RE = re.compile(r"(?<!\s)(\s+(?:and|AND|And)\s+)(?=[A-Z]|[a-z][A-Z]|the\s+[A-Z])")   # 'iHEARTMEDIA' too
CONNECTOR_RE = re.compile(r"(?i)\b(?:through|ex\s+rel|individually|d/b/a|f/k/a|a/k/a|on\s+behalf\s+of|"
                          r"as\s+(?:owner|successor|trustee|administrat))\b")


def _strip_period(s: str) -> str:
    """Drop a sentence's closing period but keep 'Inc.', 'Jr.', and 'L.L.C.'."""
    s = s.rstrip(" ,;:")
    while s.endswith(".."):
        s = s[:-1]
    if s.endswith("."):
        last = re.split(r"[\s,]+", s[:-1])[-1] if s[:-1] else ""
        if "." not in last and last.lower() not in ABBREV_END:
            s = s[:-1]
    return s.rstrip(" ,;:")


CLASS_RE = re.compile(r"(?i)^(?:the\s+)?(?:(?:proposed|putative|certified|conditionally\s+certified|settlement)\s+)?"
                      r"(?:FLSA\s+)?(?:sub-?)?(?:class(?:es)?(?:\s*+(?:/|and|&)?\s*+collectives?)?|collectives?)(?:\s+action)?"
                      r"(?:\s+members?)?$|"
                      r"^(?:all\s+)?others\s+similarly\s+situated$|^(?:the\s+)?members\s+of\s+the\s+"
                      r"(?:(?:proposed|putative|certified)\s+)?(?:FLSA\s+)?(?:class|collective)$")


def role_prefix(s: str) -> tuple[str, str]:
    """'Defendants Chevron U.S.A., Inc.' -> ('defendant', 'Chevron U.S.A., Inc.')."""
    m = ROLE_RE.match(clean(s))
    tail = clean(s)[m.end():] if m else ""
    if m and re.match(r"(?i)(?:and|&)\s", tail) and CLASS_RE.match(re.sub(r"(?i)^(?:and|&)\s+", "", tail).strip(" .,")):
        tail = ""                                    # 'Plaintiff and the Proposed Class': the class is not a party
    elif not m or re.match(r"(?i)(?:and|&)\s", tail):
        return "", clean(s)                          # 'All Plaintiffs and City of New Orleans' is a list, not a prefix
    whole = norm_party_type(m.group("role"))
    role = whole if whole in ("intervenor plaintiff", "intervenor defendant") else \
        norm_party_type(ROLE_SPLIT_RE.split(m.group("role"), maxsplit=1)[0])   # 'Intervenor-Plaintiff' is one role
    return role, clean(s)[m.end():].strip() if tail else ""


def group_type(p: str) -> str:
    """'All Plaintiffs' -> 'plaintiff'; 'Chevron Defendants' -> 'defendant'; a party's own name -> ''."""
    m = GROUP_RE.match(clean(p))
    return norm_party_type(m.group("role")) if m else ""


def _last_word(s: str) -> str:
    w = re.findall(r"[A-Za-z][A-Za-z.'’]*", s)
    return w[-1].lower().replace(".", "").replace("’", "'") if w else ""


def _and_splits(left: str, right: str) -> bool:
    """Whether 'left and right' names two parties: the left one ends as a whole name ('Jefferson Parish', 'Acme,
    Inc.'), the right one starts with 'the', or both are people. 'Louisiana Land and Exploration Company' and
    'Department of Wildlife and Fisheries' stay one."""
    if right.startswith("the "):
        return True
    if _last_word(left) in AND_END or (re.search(r"\d\s*$", left) and re.match(r"[A-Z][A-Za-z]", right.strip())):
        return True                                  # '... subscribing to Certificate No. AMR-36854-07 and HDI ...'
    if role_prefix(right)[0] and not role_prefix(right)[1]:
        return True
    if re.match(r"[a-z][A-Z]", right) and _person_like(left):
        return True                                  # 'NANCY GRACE AND iHEARTMEDIA + ENTERTAINMENT, INC.'
    return _person_like(left) and _person_like(right)


def _and_pieces(p: str) -> list[str]:
    """Split one comma-piece on 'and' where it joins two names (before any 'through' or 'ex rel' connector)."""
    cm = CONNECTOR_RE.search(p)
    head, tail = (p[: cm.start()], p[cm.start():]) if cm else (p, "")
    bits = AND_RE.split(head)
    out = [bits[0]]
    for i in range(1, len(bits) - 1, 2):
        sep, right = bits[i], bits[i + 1]
        if out[-1].strip() and _and_splits(out[-1].strip(), right):
            out.append(right)
        else:
            out[-1] += sep + right
    out[-1] += tail
    # Two people joined by '&' ('Damom Cook & Jonathan Keno'); 'Smith & Jones' and 'Madere & Sons Towing' stay one.
    two = []
    for x in out:
        halves = [h.strip() for h in re.split(r"(?<!\s)\s+&\s+(?=[A-Z])", x)]
        if len(halves) == 2 and all(2 <= len(h.split()) <= 4 and _person_like(h) and not _firm_like(h) for h in halves):
            two += halves
        else:
            two.append(x)
    return [x.strip() for x in two if x.strip()]


DEGREE_RE = re.compile(r",\s*+(?:D\.\s?D\.\s?S|M\.\s?D|D\.\s?O|D\.\s?M\.\s?D|Ph\.\s?D|D\.\s?V\.\s?M|R\.\s?N)\.?(?=[\s,;]|$)")


HONORIFIC_RE = re.compile(r"^(?:Mr|Ms|Mrs|Miss|Dr|Fr|Rev|Hon)\.?\s+(?=[A-Z])")


OFFICIAL_CAPACITY_RE = re.compile(r"(?i)(?<![\s,]),?\s*+(?:both\s+)?(?:individually\s+and\s+)?in\s+(?:his|her|their|its)\s+"
                                  r"(?:(?:official|individual|personal)\s+(?:and\s+(?:official|individual|personal)\s+)?)?"
                                  r"capacit(?:y|ies)\b.*$")


def _split_parties(s: str, on_and: bool = True, known=()) -> list[str]:
    """Split a list of party names on commas and on 'and' where it joins two names (`_and_splits`; `on_and` is kept
    for callers and no longer changes the reading), joining back 'Inc.', 'LLC Maryland', 'ex rel. ...', 'Attorney
    General', 'Office of ...' after a department, a one-word piece that continues a longer name ('Property Owners,
    Residents and Associates'), and the 'State' of 'Louisiana, State'. `known` names (CM/ECF's own, from 'added to
    party' in the same entry) are never split."""
    s = clean(s).strip(" ,;")
    # A degree after a person's name ('MARK WIGHTMAN, D.D.S.  COURTNEY WIGHTMAN, D.D.S. and ...') closes the name; the
    # degree inside a company's name ('E.M. Dimitri D.O. PMC') stays.
    s = DEGREE_RE.sub(",", s)
    s = re.sub(r",(?:\s*,)+", ",", s).strip(" ,;")
    if not s:
        return []
    keep = {}
    for i, k in enumerate(sorted({clean(x) for x in known if x and ("," in x or " and " in x)}, key=len, reverse=True)):
        if k in s:
            tok = f"\x00{i}\x00"
            keep[tok] = k
            s = s.replace(k, tok)
    pieces: list[tuple[str, bool]] = []          # (piece, came after a comma)
    for ci, chunk in enumerate(x.strip() for x in re.split(r"\s*;\s*|,\s+", s)):
        if not chunk:
            continue
        lead_and = bool(re.match(r"(?i)and\s+(?=[A-Z]|the\s)", chunk))
        chunk = re.sub(r"(?i)^and\s+(?=[A-Z]|the\s)", "", chunk)
        for si, sub in enumerate(_and_pieces(chunk)):
            pieces.append((sub, ci > 0 and si == 0 and not lead_and))
    # 'ADM GRAIN RIVER SYSTEM, INC. & AGRINATIONAL INSURANCE COMPANY': the suffix closes one name and '&' opens the next.
    split_pieces: list[tuple[str, bool]] = []
    for p, after_comma in pieces:
        sm = re.match(r"(?i)((?:inc|llc|l\.l\.c|corp|ltd|co|l\.p|lp|plc|p\.c|n\.a|s\.a)\.?)\s*+(?:&|and)\s+(?=[A-Z])(.+)$", p)
        if sm and split_pieces and len(sm.group(2).split()) >= 2:
            split_pieces += [(sm.group(1), after_comma), (sm.group(2), False)]
        else:
            split_pieces.append((p, after_comma))
    pieces = split_pieces
    merged: list[str] = []
    for p, after_comma in pieces:
        if p.startswith("the ") and len(p) > 4 and p[4].isupper():
            p = p[4:]
            after_comma = False
        if merged and (ENTITY_PIECE_RE.match(p) or (p[0].islower() and not re.match(r"[a-z][A-Z]", p)) or JOIN_PIECE_RE.match(p) or TITLE_PIECE_RE.match(p)
                       or re.match(r"(?i)(?:inc|llc|l\.l\.c|corp|ltd|co)\.?\s+(?:d/b/a|f/k/a|a/k/a|n/k/a|dba)\s", p)
                       or p in ("State", "City", "Parish", "County", "Town", "Village")
                       or (SUBUNIT_RE.match(p) and re.search(r"\b(?:Department|Agency|Ministry)\b", merged[-1]))
                       or (after_comma and "\x00" not in p and not re.search(r"[A-Z]\.", p) and
                           re.fullmatch(r"[A-Z][a-z]+(?:\s+and\s+[A-Z][a-z]+)?", p) and _last_word(merged[-1]) not in AND_END
                           and (len(merged[-1].split()) >= 3 or len(merged[-1].split()) == 2
                                and not _person_like(merged[-1])))):
            merged[-1] += ", " + p
        else:
            merged.append(p)
    out = []
    for p in merged:
        for tok, k in keep.items():
            p = p.replace(tok, k)
        p = re.sub(r"(?i),?\s+ex\s+rel\.?$", "", _strip_period(p))
        p = _strip_period(p)
        # 'Freddie King, III, in his official capacity as a member of the New Orleans City Council': the capacity is the
        # quote's to show; the party is the person.
        p = OFFICIAL_CAPACITY_RE.sub("", p).strip(" ,")
        # 'Chevron U.S.A. Inc. and U.S.A. Holdings Inc.': the clerk dropped the shared name before an abbreviation.
        head = re.match(r"([A-Z](?:\.[A-Z])+\.?)\s", p or "")
        if head and out:
            at = out[-1].find(" " + head.group(1) + " ")
            if at > 0 and not p.startswith(out[-1][:at]):
                p = out[-1][:at] + " " + p
        if p:
            out.append(p)
    return out


def _party_ok(p: str) -> bool:
    return (2 <= len(p) <= PARTY_MAX and bool(re.search(r"[A-Za-z]{2}", p))
            and (p[0].isupper() or p[0].isdigit() or bool(re.match(r"[a-z](?:[A-Z]|\.[a-z])", p)))   # 'iHeartMedia', 'h.wood'

            and not BAD_PARTY_RE.search(p) and not RUN_ON_RE.search(p) and not group_type(p) and not CLASS_RE.match(p))


def _family(p: str) -> str:
    t = norm_party(p).split()
    return t[0] if t else ""


def _display_party(p: str) -> str:
    """All-capitals party names from a filing read as 'Waffle House, Inc.'; docket text keeps CM/ECF's casing."""
    letters = [c for c in re.sub(r"(?i)(?<![A-Za-z])[adfn]/[bk]/a(?![A-Za-z])", "", p) if c.isalpha()]
    if len(letters) > 3 and all(c.isupper() for c in letters):
        return display_firm(p)
    return clean(p)


# ---------------------------------------------------------------- docket text (CM/ECF entries)
# A name starts at the start of a word: without the look-behind, a search tries every letter of a long capital run and
# takes time that grows with the square of its length.
WORD = r"(?<![A-Za-z'’-])(?!(?:Signed|Attorneys?|Counsel|Plaintiffs?|Defendants?|Judge|Motion|MOTION|Order|ORDER|Filed|Entered|The|IT|IS|Is)\b)" \
       r"[A-Z](?:[a-z]+(?:['’-][A-Za-z]+)*['’]?|[A-Z]+(?:['’-][A-Z]+)*['’]?|[a-z]*[A-Z][a-z]+|['’][A-Z][a-z]+)"
INITIAL = r"[A-Z]\.?(?![A-Za-z])"
PARTICLE = r"(?:de|del|della|van|von|der|la|le|du|di|da)"
SUFFIX = r"(?:Jr\.?|Sr\.?|JR\.?|SR\.?|III|II|IV)(?![A-Za-z])"
NAME = rf"{WORD}(?:\s+(?:{INITIAL}|{WORD}|{PARTICLE}(?=\s+[A-Z]))){{1,4}}(?:,?\s+{SUFFIX})?"
NAMELIST = rf"{NAME}(?:\s*,\s*(?:and\s+)?{NAME}|\s+and\s+{NAME}){{0,6}}"

ENTERED_RE = re.compile(r"(?<!\s)\s*\(Entered:\s*\d{1,2}/\d{1,2}/\d{2,4}\)[\s\S]*$")
CLERK_ONLY_RE = re.compile(r"^\s*(?:\*+\s*[A-Z ]+\*+\s*)?(?i:correction\s+of\s+docket\s+entry|directive\s+of\s+the\s+clerk|"
                           r"initial\s+case\s+assignment|case\s+reassigned|clerk'?s\s+(?:notice|certificate))")
# '**DEFICIENT**', '*DEFICIENT*', and the 'DEFICIENT:' prefix the clerk also uses.
DEFICIENT_RE = re.compile(r"^\s*(?:\*+\s*DEFICIENT\s*\*+|DEFICIENT\s*:)\s*", re.I)
ORDER_ENTRY_RE = re.compile(r"^(?:(?:AMENDED|SCHEDULING|TRANSFER|CONSENT|FINAL|PARTIAL)\s+)?(?:ORDER|JUDGMENT|MINUTE\s+ENTRY)\b")
JOINT_RE = re.compile(r"^(?:(?:EXPARTE/CONSENT|EXPARTE|EX\s+PARTE|Ex\s+Parte|CONSENT|Consent|UNOPPOSED|Unopposed)\s+)*(?:Joint|JOINT)\b")
JOINTLY_RE = re.compile(r"(?i)\bjointly\b")
# A complaint's filing user signs for every plaintiff it names; a notice of removal's for the removing defendants.
COMPLAINT_ENTRY_RE = re.compile(r"^(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|AMENDED|SUPPLEMENTAL|VERIFIED|CLASS\s+ACTION|"
                                r"COLLECTIVE\s+ACTION|ORIGINAL)\s+)*COMPLAINT\b(?!\s+(?:in|of)\s+Intervention)", re.I)
REMOVAL_ENTRY_RE = re.compile(r"^(?:(?:AMENDED|SUPPLEMENTAL)\s+)?NOTICE\s+OF\s+REMOVAL\b", re.I)
ADDED_RE = re.compile(r"(?<![A-Za-z])Attorney\s+(?P<name>(?:(?!Attorney\s)[^()])+?)\s+added\s+to\s+party\s+"
                      r"(?P<party>(?:(?!\(pty:).){1,400}?)\s*\(pty:(?P<pty>[A-Za-z0-9]{1,6})\)")
NOA_RE = re.compile(rf"(?i:NOTICE\s+of\s+(?:Appearance|Enrollment)(?:\s+of\s+Counsel)?\s+by)\s+(?:(?i:attorneys?)\s+)?"
                    rf"(?P<names>{NAMELIST})\s+(?i:on\s+behalf\s+of)\s+(?P<parties>.+)")
NOA_PLAIN_RE = re.compile(r"(?i)^\W*(?:\w+\s+){0,2}NOTICE\s+of\s+(?:Appearance|Enrollment)\b")
FILER_RE = re.compile(r"\((?P<last>[A-Z][A-Za-z'’.-]*(?:\s+[A-Z][A-Za-z'’.-]*){0,2}),\s+(?P<first>[A-Z][A-Za-z'’.-]+"
                      r"(?:\s+[A-Z][A-Za-z'’.-]*)?)(?:,\s*(?P<suf>Jr\.?|Sr\.?|II|III|IV))?\)")
FILER_STOP = {"exhibit", "exhibits", "attachment", "attachments", "part", "pt", "doc", "rec", "inc", "llc", "corp", "co",
              "ltd", "section", "sec", "order", "motion", "entered", "filed", "page", "vol", "ex", "judge", "clerk", "case",
              "the", "and", "of", "no", "nos", "re", "et", "al", "see", "appendix", "affidavit", "declaration"}
# Words that open the subject of a paper after its filers: 'NOTICE by Chevron U.S.A. Inc. of Stays Granted',
# 'Request by All Plaintiffs for Correction of Docket Entry'. No party name continues ' of Stays' or ' for Correction'.
OF_SUBJECT = (r"(?:Stays?|Stayed|JPML|MDL|Hearing|Presentation|Waiver|Removal|Related|Relatedness|Supplemental|Compliance|"
              r"Intent|Dismissal|Voluntary|Settlement|Submission|Errata|Withdrawal|Change|Bankruptcy|Pendency|Tag-?Along|"
              r"Filing|Deposition|Appearance|Unavailability|Substitution|Death|Appeal|Objection|Joinder|Ruling|Decision|"
              r"Proposed|Lodging|Manual|Conventional|Non-?Opposition|No\s+Opposition|Consent|Reassignment|Correction|"
              r"Remand|Subpoena|Oral|Readiness|Completion|Supplementation|Additional\s+Authority)\b")
FOR_SUBJECT = (r"(?:the\s+following\b|Correction|Leave|Extension|Entry|Issuance|Reconsideration|Hearing|Oral\s+Argument|"
               r"Default|Clarification|Expedited)\b")
BY_TERM_RE = re.compile(r"(?<!\s)(?:\s+(?:to\s+)?re:?\s+(?=\[?\d|rec\.|Rec\.|doc|Doc|R\.\s*Doc)|\s+(?i:identifying|regarding|pursuant)\s|"
                        r"\s*Motion(?:\(s\))?\s+(?:will\b|(?:is\s+|are\s+)?referred\b)|\s+(?:as\s+to|to)\s+\d|"
                        r"\s+in\s+(?:support|opposition)\b|\s*\(|\s+(?:on|for)\s+(?:behalf|the\s+purpose)\b|\s+Signed\s+by\b|"
                        rf"\s+of\s+(?={OF_SUBJECT})|\s+for\s+(?={FOR_SUBJECT}))")
# A 're 12 MOTION' or 'regarding [329] MOTION' link to another entry: every 'by' after it belongs to that entry.
LINK_RE = re.compile(r"\s(?:re:?|(?i:regarding)|to)\s+\[?\d{1,5}\]?,?\s+(?=[A-Z])")   # 'Response/Reply by X to 311 Claim by Y'
CLAUSE_END_RE = re.compile(r"(?<!\s)(?:\s+Signed\s+by\b|\s+IT\s+IS\b|\s*\(|\s+Motion\(s\)|(?<=\.)\s+(?=(?:The|This|Counsel|Any|All|"
                           r"Accordingly|Further|Attorneys?|Added|It|Plaintiffs?|Defendants?)\b)|\s+in\s+the\s+(?:captioned|"
                           r"above)\b|,?\s+et\s+al\b\.?|"
                           # 'for Defendants, and Lauren A. Williams (La. Bar No. 37917), shall be enrolled': the next clause
                           r",?\s+and\s+(?=(?:[A-Z][\w.'’-]*,?\s+){1,5}(?:\([^()]{0,40}\),?\s+)?(?:is|are|shall|will|be)\s))")
PRO_SE_RE = re.compile(r"(?i)\bpro\s*se\b|\bin\s+proper\s+person\b|\bself[-\s]represented\b")


def _attachments_span(t: str) -> tuple[int, int]:
    """Where '(Attachments: ...)' starts and ends. A list the clerk left unclosed ends before the next '(Reference:'
    or filer tag '(Last, First)', so the filer tag after it is still read."""
    i = t.find("(Attachments:")
    if i < 0:
        return -1, -1
    depth = 0
    for j in range(i, len(t)):
        if t[j] == "(":
            depth += 1
        elif t[j] == ")":
            depth -= 1
            if depth == 0:
                return i, j + 1
    m = re.compile(r"\((?:Reference:|[A-Z][A-Za-z'’.-]*(?:\s+[A-Z][A-Za-z'’.-]*){0,2},\s+[A-Z][A-Za-z'’.-]+\))").search(t, i + 1)
    return i, (m.start() if m else len(t))


def filer_tag(text: str):
    """The CM/ECF filing user at the end of an entry: '(Seidemann, Ryan)' -> ('Ryan Seidemann', start). Clerk initials
    such as '(jls)' are not a filer tag."""
    t = clean(text)
    a, b = _attachments_span(t)
    for m in FILER_RE.finditer(t):
        if a <= m.start() < b:
            continue
        words = (m.group("last") + " " + m.group("first")).replace(".", " ").lower().split()
        if any(w in FILER_STOP for w in words) or len(m.group("first").strip(".")) < 2:
            continue
        name = f"{m.group('first')} {m.group('last')}" + (f", {m.group('suf')}" if m.group("suf") else "")
        if _person_like(name):
            return display_name(name), m.start()
    return None


def _main_text(t: str) -> str:
    """The entry's own description: before the attachments, the filer tag, the 'added to party' text, and edits."""
    cuts = [len(t)]
    a, _ = _attachments_span(t)
    if a >= 0:
        cuts.append(a)
    tag = filer_tag(t)
    if tag:
        cuts.append(tag[1])
    for pat in (r"Attorney\s+[A-Z][^()]{1,80}?\s+added\s+to\s+party", r"\s+Modified\s+(?:on|text|event|TEXT)", r"\(Main\s+Document",
                r"\(Attachments?\s+\d+(?:,|\s+replaced)"):
        m = re.search(pat, t)
        if m:
            cuts.append(m.start())
    return t[: min(cuts)].strip()


BY_RE = re.compile(r"\bfiled\s+by\s+|\s[Bb]y\s+(?=[A-Z])")
NOT_FILER_RE = re.compile(r"(?:the\s+)?(?:Clerk|Judge|Magistrate|Court|CLERK|U\.\s?S\.\s+Mail)\b")


def _by_start(main: str):
    """Where the filers' names start: after the last 'by' or 'filed by' of the entry's own description, which is the
    text before a 're 12 MOTION' link to another entry ('MOTION ... Caused By Flood by Jung, LLC'; 'ANSWER to
    Complaint by BMCC by Lexington Insurance Company'; 'Request ... by Jung, LLC regarding [329] MOTION ... By Flood')."""
    cands = [m for m in BY_RE.finditer(main) if not NOT_FILER_RE.match(main, m.end())]
    link = LINK_RE.search(main)
    if link:
        before = [m for m in cands if m.end() <= link.start()]
        if not before:
            # 'MOTION for Leave ... re 34 MOTION for Leave ... filed by Chevron U.S.A. Inc., ...'; 'MOTION for
            # APPEAL/REVIEW ... re [169] Order on Motion for Leave to File,, by Jung, LLC': CM/ECF puts this entry's
            # own filer after the link when nothing before it names one (a link's own text names no filer).
            return cands[-1].end() if cands else None
        cands = before
    return cands[-1].end() if cands else None


def _by_segment(seg: str) -> str:
    """The filer list up to the first word that is not part of it. A parenthetical that qualifies a name ('Louisiana
    State(through the Louisiana Department of Natural Resources ...)', '(ex rel. Jeff Landry, Attorney General)') is
    dropped and the list read on."""
    pos = 0
    for _ in range(24):
        t = BY_TERM_RE.search(seg, pos)
        if not t:
            return seg
        if t.group().endswith("("):
            pm = re.match(r"\s*\(\s*[a-z][^()]{0,300}\)", seg[t.start():])
            if pm:
                seg = seg[: t.start()] + seg[t.start() + pm.end():]
                pos = t.start()
                continue
        return seg[: t.start()]
    return seg


def _by_list(main: str, known=()):
    """Parties named after 'filed by' or 'by' in an entry: (parties, pro_se_names), or None when the list cannot be
    read cleanly (a phrase that is not a party name). A group such as 'All Plaintiffs' gives ('', 'plaintiff')."""
    start = _by_start(main)
    if start is None:
        return None
    seg = main[start:]
    pro_se = []
    m = re.match(r"(?:(?:Plaintiffs?|Defendants?|Petitioners?)\s+)?(?P<n>[A-Z][^,()]{2,80}?),?\s*\(?\s*(?i:pro\s*se)\b", seg)
    if m and _person_like(m.group("n")) or (m and _party_ok(m.group("n"))):
        pro_se.append(_strip_period(m.group("n")))
        return [], pro_se
    t = BY_TERM_RE.search(seg)
    if t and re.match(r"\s+on\s+behalf\s+of\s", seg[t.start():]) and _person_like(_strip_period(seg[: t.start()])):
        # 'NOTICE of Appearance by Jane Q. Example on behalf of Acme LLC': the 'by' names the attorney.
        seg = seg[t.end():].lstrip()
        seg = re.sub(r"^of\s+", "", seg)
    seg = _strip_period(_by_segment(seg).strip())
    ptype, rest = role_prefix(seg)
    if not rest:
        return ([("", ptype)], pro_se) if ptype else None
    parties = _split_parties(rest, on_and=False, known=known)
    groups = [group_type(p) for p in parties]
    if parties and all(groups) and len(set(groups)) == 1:
        return [("", ptype or groups[0])], pro_se
    if not parties or not all(_party_ok(p) for p in parties):
        return None
    uniq: list[str] = []
    for p in parties:
        if not any(same_party(p, q) or norm_party(p) == norm_party(q) for q in uniq):
            uniq.append(p)
    return [(p, ptype) for p in uniq[:MAX_FILER_PARTIES]], pro_se


def _names(s: str) -> list[str]:
    """'Elizabeth S. Wheeler and Jonathan J. Fox' -> two names; 'Gerald F. Slattery, Jr.' stays one."""
    pieces = [p.strip() for p in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", clean(s)) if p.strip()]
    out: list[str] = []
    for p in pieces:
        if out and SUFFIX_RE.match(p):
            out[-1] += ", " + p
        else:
            out.append(p)
    return [display_name(re.sub(r"^Attorneys?\s+", "", n)) for n in out if _person_like(re.sub(r"^Attorneys?\s+", "", n))]


# A sentence's end: a period after a whole lowercase-ending word that is no abbreviation, then a capital ('... and
# Louisiana Health Service and Indemnity Company. Craig L. Caesar, Errol J. King, Jr and ... are terminated').
SENTENCE_END_RE = re.compile(r"(?<=[a-z])\.\s+(?=[A-Z])")


def _clause(s: str) -> str:
    m = CLAUSE_END_RE.search(s)
    s = s[: m.start()] if m else s
    for e in SENTENCE_END_RE.finditer(s):
        word = re.search(r"([A-Za-z]+)$", s[: e.start()])
        if word and len(word.group(1)) >= 3 and word.group(1).lower() not in ABBREV_END:
            s = s[: e.start()]
            break
    return _strip_period(s)


def _party_rows(s: str, on_and: bool = True) -> list[tuple[str, str]]:
    """'Defendants Chevron U.S.A., Inc. and Chevron U.S.A. Holdings, Inc.' -> [(name, 'defendant'), ...]; a list that
    does not read as party names gives []."""
    ptype, rest = role_prefix(_clause(s))
    parties = _split_parties(rest, on_and=on_and)
    groups = {group_type(p) for p in parties}
    if parties and len(groups) == 1 and "" not in groups:
        return [("", ptype or groups.pop())]           # 'Chevron Defendants': the side, no party name
    if not parties or not all(_party_ok(p) for p in parties):
        return [("", ptype)] if ptype else []
    return [(p, ptype) for p in parties[:MAX_FILER_PARTIES]]


def parse_docket_text(text, case, doc="", date="", url="") -> list[dict]:
    """Evidence from one CM/ECF docket entry (the examples are real Eastern District entries, 2017 to 2019)."""
    t = clean(text)[:8000]
    if not t:
        return []
    t = ENTERED_RE.sub("", t).strip()
    if CLERK_ONLY_RE.match(t):
        return []
    deficient = bool(DEFICIENT_RE.match(t))
    if deficient:
        t = DEFICIENT_RE.sub("", t, count=1)
    base = {"doc": str(doc or ""), "date": str(date or "")[:10], "url": str(url or ""), "source_type": "docket_text"}
    is_order = bool(ORDER_ENTRY_RE.match(t)) or bool(re.search(r"\bSigned\s+by\s+(?:Chief\s+|Magistrate\s+|District\s+)?Judge\b", t))
    rows: list[dict] = []
    rows += _added_to_party(t, case, base, deficient)
    rows += _notice_of_appearance(t, case, base, deficient)
    if is_order:
        rows += _order_events(t, case, base)
    else:
        main = _main_text(t)
        by = _by_list(main, known=[r["party"] for r in rows if r["party"]])
        rows += _motion_events(main, case, base, by)
        rows += _filer_events(t, main, case, base, by, deficient, rows)
        # CM/ECF's own 'added to party' record covers the same person and party; the motion and filer rows add nothing.
        seen = [r for r in rows if r["event"] in ("appearance", "deficient") and r["party"]]
        rows = [r for r in rows if r["event"] not in ("filed", "enroll_motion", "phv_motion") or not r["party"]
                or not any(same_person(r["attorney"], a["attorney"]) and (same_party(r["party"], a["party"])
                           or norm_party(r["party"]) == norm_party(a["party"])) for a in seen)]
    return _dedupe(rows)


def _added_to_party(t, case, base, deficient) -> list[dict]:
    """'Attorney Elizabeth S. Wheeler added to party Talos Petroleum, L.L.C.(pty:dft)': CM/ECF's own record."""
    out = []
    for m in ADDED_RE.finditer(t):
        name = clean(m.group("name"))
        if not _person_like(name):
            continue
        party = clean(m.group("party")).strip(" ,;")
        if not party:
            continue
        out.append(evidence(case, attorney=display_name(name), party=party, party_type=pty_type(m.group("pty")),
                            event="deficient" if deficient else "appearance",
                            confidence="medium" if deficient else "high", quote=m.group(0), **base))
    return out


def _notice_of_appearance(t, case, base, deficient) -> list[dict]:
    m = NOA_RE.search(t)
    if not m:
        return []
    out = []
    rows = _party_rows(m.group("parties"))
    if not any(p for p, _ in rows):
        rows = _party_rows(m.group("parties"), on_and=False) or rows
    for name in _names(m.group("names")):
        for party, ptype in rows or [("", "")]:
            out.append(evidence(case, attorney=name, party=party, party_type=ptype,
                                event="deficient" if deficient else "appearance",
                                confidence="medium" if deficient or not party else "high", quote=t, **base))
    return out


def _order_ref(t: str) -> str:
    """The docket number of the motion an order grants: 'ORDER granting 38 Motion', 'ORDER granting [11] Motion',
    'IT IS ORDERED that the 89 Motion to Substitute Attorney is GRANTED'."""
    for pat in (r"(?i:ORDER\s+granting)(?:\s+in\s+part)?\s+\[?(\d{1,5})\b",
                r"IT\s+IS\s+(?:HEREBY\s+)?ORDERED\s+that\s+(?:the\s+)?\[?(\d{1,5})\]?\s+(?:\w+\s+){0,6}?(?i:motion)\b[^.]{0,80}?"
                r"\b(?:is|be)\s+GRANTED",
                r"(?i:granting)\s+\[?(\d{1,5})\]?\s+(?i:motion|ex\s*parte|exparte|consent|unopposed)"):
        m = re.search(pat, t)
        if m:
            return m.group(1)
    return ""


# 'GRANTING 5, 6 Motions to Appear Pro Hac Vice as to David C. Isaacson, Diana L. Fitzgerald': CM/ECF lists the motions
# and the attorneys they name in the same order. 'GRANTING 28 Motion ... as to A; GRANTING 29 Motion ... as to B'.
REF_AS_TO_RE = re.compile(rf"(?i:granting)\s+(?P<refs>\[?\d{{1,5}}\]?(?:\s*(?:,|and|&)\s*\[?\d{{1,5}}\]?){{0,9}})\s+"
                          rf"(?i:motions?)\b[^;.]{{0,120}}?\b(?i:as\s+to)\s+(?P<names>{NAMELIST})")


def _ref_map(t: str) -> dict:
    """Attorney (person_key) -> the docket number of the motion an order grants for that attorney, where CM/ECF's own
    'GRANTING n Motion ... as to Name' text pairs them."""
    out = {}
    for m in REF_AS_TO_RE.finditer(t):
        refs = re.findall(r"\d{1,5}", m.group("refs"))
        names = _names(m.group("names"))
        if len(refs) == 1:
            pairs = [(n, refs[0]) for n in names]
        elif len(refs) == len(names):
            pairs = list(zip(names, refs))
        else:
            continue
        for n, r in pairs:
            out.setdefault(person_key(n), r)
    return out


WITHDRAWN_RE = re.compile(rf"(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+(?:is|are|(?:shall|should|will)\s+be|be)\s+"
                          rf"(?:hereby\s+)?(?i:withdrawn)\s+(?i:as\s+(?:counsel|attorneys?)(?:\s+of\s+record)?)")
SUBST_BY_RE = re.compile(rf"(?<!\s)\s*(?i:and\s+substituted\s+by)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})")
TERMINATED_RE = re.compile(rf"(?i:attorneys?)\s+(?P<names>{NAMELIST})\s+(?i:terminated)\b")
ENROLL_GRANTED_RE = re.compile(rf"(?i:motion\s+to\s+enroll)\b[^.]*?\b(?i:attorneys?)\s+(?P<names>{NAMELIST})\s*,?\s+(?i:for)\s+(?P<p>.+)")
ADDED_ATTY_RE = re.compile(rf"(?i:added\s+attorneys?)\s+(?P<names>{NAMELIST})\s+(?i:for)\s+(?P<p>.+)")
PHV_RE = re.compile(rf"(?i:pro\s+hac\s+vice)\s+(?i:as\s+to|for|of)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})")
# A motion that names its attorney right after the relief: 'MOTION to Appear Pro Hac Vice Jarrett Adams (Filing fee ...)
# by Jorge Gomez'; 'Pro Hac Vice Clifton M. Decker, Esq. (Credit Card ...)'.
PHV_NAMED_RE = re.compile(rf"(?i:pro\s+hac\s+vice)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})(?:,?\s+(?i:esq)\.?)?"
                          rf"(?=\s*\(|\s+(?:filed\s+)?by\s|\s*\.?\s*$)")
# The order's own sentence: 'A and B are hereby admitted pro hac vice to appear on behalf of plaintiff'; 'A and B, of
# the law firm of X, are permitted to appear as visiting attorneys for and on behalf of plaintiffs, C, D'; 'A is hereby
# ENROLLED as co-counsel for defendant X'; 'A (La. Bar No. 37917), shall be enrolled as additional counsel of record for
# Defendants'.
FIRM_OF_RE = r"(?:,\s+(?i:of\s+the\s+(?:law\s+)?firm\s+of)\s+(?P<firm>[A-Z][^,()]{1,80}(?:,\s*(?:LLC|L\.L\.C\.|LLP|L\.L\.P\.|P\.C\.|PLC|APLC|A\.P\.L\.C\.|Inc\.))?),?)?"
BAR_PAREN = r"(?:\s*\((?P<bar>[^()]{0,40})\))?,?"
ADMITTED_RE = re.compile(rf"(?P<names>{NAMELIST}){BAR_PAREN}{FIRM_OF_RE}\s+(?:is|are|(?:shall|should|will)\s+be|be)\s+"
                         rf"(?:hereby\s+)?(?:(?i:admitted)\s+(?i:pro\s+hac\s+vice)|(?i:permitted\s+to\s+appear))"
                         rf"(?:\s+(?i:pro\s+hac\s+vice))?(?:\s+(?i:to\s+appear))?(?:\s+(?i:as\s+visiting\s+attorneys?))?"
                         rf"(?:\s+(?i:as\s+counsel))?\s+(?:(?i:for\s+and\s+on\s+behalf\s+of|on\s+behalf\s+of|for))\s+(?P<p>.+)")
ENROLLED_RE = re.compile(rf"(?P<names>{NAMELIST}){BAR_PAREN}\s+(?:is|are|(?:shall|should|will)\s+be|be)\s+(?:hereby\s+)?"
                         rf"(?i:enrolled)\s+(?i:as\s+(?:(?:co-?|additional\s+|lead\s+|local\s+)?(?:counsel|attorneys?)))"
                         rf"(?:\s+(?i:of\s+record))?\s+(?i:for)\s+(?P<p>.+)")
# 'ORDER granting 48 Motion to Withdraw Shannon A Shelton as Attorney for Chevron Defendants'; 'granting 45 Motion for
# Attorney Shannon A Shelton to Withdraw as Attorney for Defendants ...'.
WITHDRAW_GRANT_RE = re.compile(rf"(?i:motion\s+(?:to\s+withdraw|for))\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+"
                               rf"(?:(?i:to\s+withdraw)\s+)?(?i:as\s+(?:counsel|attorneys?))(?:\s+(?i:of\s+record))?"
                               rf"(?:\s+(?i:for)\s+(?P<p>.+))?")
BAR_NO_RE = re.compile(r"(?i)\b(?:La\.?|Louisiana|LSBA)\s*(?:State\s+)?(?:Bar\s+)?(?:Roll\s+)?(?:No\.?|Number|#)\s*:?\s*(\d{3,6})\b")


def _order_events(t, case, base) -> list[dict]:
    """Orders that withdraw, substitute, enroll, or admit counsel. A grant names the motion (`ref`), so the merger can
    take the party from the motion when the order does not name one."""
    out = []
    ref = _order_ref(t)
    refs = _ref_map(t)
    granted = bool(re.search(r"(?i)\bgrant(?:ing|ed)\b", t))
    kind = ("substitute" if re.search(r"(?i)substitut", t) else "phv" if re.search(r"(?i)pro\s+hac\s+vice", t)
            else "enroll" if re.search(r"(?i)\benrol", t) else "withdraw" if re.search(r"(?i)withdr", t) else "")

    def row(name, ev, party="", ptype="", quote=t, firm="", bar="", roles=()):
        return evidence(case, attorney=name, party=party, party_type=ptype, event=ev, quote=quote, firm=firm, bar=bar,
                        roles=list(roles), confidence="high", **dict(base, ref=refs.get(person_key(name), ref)))

    for m in WITHDRAWN_RE.finditer(t):
        rest = t[m.end():]
        sub = SUBST_BY_RE.match(rest)
        if sub:
            rest = rest[sub.end():]
        pm = re.match(r"\s*,?\s*(?i:for)\s+(?P<p>.+)", rest)
        prow = _party_rows(pm.group("p")) if pm else []
        quote = t[m.start(): m.end() + (sub.end() if sub else 0) + 160]
        for name in _names(m.group("names")):
            for party, ptype in prow or [("", "")]:
                out.append(row(name, "substituted_out" if sub or kind == "substitute" else "withdrawn", party, ptype, quote))
        if sub:
            for name in _names(sub.group("names")):
                for party, ptype in prow or [("", "")]:
                    out.append(row(name, "substituted_in", party, ptype, quote))
    for m in TERMINATED_RE.finditer(t):
        ev = {"withdraw": "withdrawn", "substitute": "substituted_out"}.get(kind, "terminated")
        for name in _names(m.group("names")):
            out.append(row(name, ev))
    for m in ENROLLED_RE.finditer(t):
        bm = BAR_NO_RE.search(m.group("bar") or "")
        for name in _names(m.group("names")):
            for party, ptype in _party_rows(m.group("p")) or [("", "")]:
                out.append(row(name, "substituted_in" if kind == "substitute" else "enroll_granted", party, ptype,
                               bar=bm.group(1) if bm else ""))
    if granted:
        for rx, ev in ((ENROLL_GRANTED_RE, "substituted_in" if kind == "substitute" else "enroll_granted"),
                       (ADDED_ATTY_RE, {"substitute": "substituted_in", "phv": "phv_granted"}.get(kind, "enroll_granted"))):
            for m in rx.finditer(t):
                for name in _names(m.group("names")):
                    for party, ptype in _party_rows(m.group("p")) or [("", "")]:
                        out.append(row(name, ev, party, ptype, roles=["pro hac vice"] if ev == "phv_granted" else []))
        if kind == "withdraw" and not out:
            for m in WITHDRAW_GRANT_RE.finditer(t):
                for name in _names(m.group("names")):
                    for party, ptype in (_party_rows(m.group("p")) if m.group("p") else []) or [("", "")]:
                        out.append(row(name, "withdrawn", party, ptype))
        if kind == "phv":
            for m in ADMITTED_RE.finditer(t):
                firm = display_firm(m.group("firm")) if m.group("firm") else ""
                for name in _names(m.group("names")):
                    for party, ptype in _party_rows(m.group("p")) or [("", "")]:
                        out.append(row(name, "phv_granted", party, ptype, firm=firm, roles=["pro hac vice"]))
            if not any(r["event"] == "phv_granted" for r in out):
                for m in PHV_RE.finditer(t):
                    for name in _names(m.group("names")):
                        out.append(row(name, "phv_granted", roles=["pro hac vice"]))
    return out


WITHDRAW_MOTION_RE = re.compile(rf"(?i:motion\s+to\s+withdraw)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+"
                                rf"(?i:as\s+(?:counsel|attorneys?))")
SUB_MOTION_RE = re.compile(rf"(?i:attorneys?|counsel)\s+(?P<in>{NAMELIST})\s+(?i:to\s+be\s+substituted\s+(?:in\s+place\s+of|for))\s+"
                           rf"(?:(?i:attorneys?)\s+)?(?P<out>{NAMELIST})")
ENROLL_MOTION_RE = re.compile(rf"(?i:motion\s+to\s+enroll)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+"
                              rf"(?i:as\s+(?:additional\s+|co-?)?(?:counsel|attorneys?))")
# 'MOTION to Enroll as Counsel of Record Kevin M. McGlone by Jung, LLC'; 'MOTION to Enroll Additional Counsel of Record
# John W. Bihm by ...'.
ENROLL_NAMED_RE = re.compile(rf"(?i:motion\s+to\s+enroll)\s+(?:(?i:as)\s+)?(?i:(?:additional\s+|co-?)?(?:counsel|attorneys?))"
                             rf"(?:\s+(?i:of\s+record))?\s+(?P<names>{NAMELIST})(?=\s*\(|\s+(?:filed\s+)?by\s|\s*\.?\s*$)")


def _motion_events(main, case, base, by) -> list[dict]:
    """Motions to withdraw, substitute, enroll, or appear pro hac vice that name the attorney. Pending until an order
    grants them; the party comes from the motion's 'by' list."""
    found: list[tuple[str, str, list[str]]] = []
    for m in WITHDRAW_MOTION_RE.finditer(main):
        found += [(n, "withdraw_motion", []) for n in _names(m.group("names"))]
    for m in SUB_MOTION_RE.finditer(main):
        found += [(n, "enroll_motion", []) for n in _names(m.group("in"))]
        found += [(n, "withdraw_motion", []) for n in _names(m.group("out"))]
    for rx in (ENROLL_MOTION_RE, ENROLL_NAMED_RE):
        for m in rx.finditer(main):
            found += [(n, "enroll_motion", []) for n in _names(m.group("names"))]
    if re.search(r"(?i)\bmotion\b", main):
        for rx in (PHV_RE, PHV_NAMED_RE):
            for m in rx.finditer(main):
                found += [(n, "phv_motion", ["pro hac vice"]) for n in _names(m.group("names"))]
    parties = by[0] if by else []
    out = []
    for name, ev, roles in found:
        for party, ptype in parties or [("", "")]:
            out.append(evidence(case, attorney=name, party=party, party_type=ptype, event=ev, roles=roles,
                                confidence="medium" if party else "low", quote=main, **base))
    return out


STIPULATION_RE = re.compile(r"^(?:(?:JOINT|Joint|AGREED|Agreed|CONSENT|Consent)\s+)?(?:STIPULATION|Stipulation)\b")


def _filer_events(t, main, case, base, by, deficient, prior) -> list[dict]:
    """The filing user's tag with the parties the entry names. One party, or parties of one family (two Chevron
    companies), give medium evidence; a list of unrelated parties gives low, because a joint filing lists every
    filer under the one attorney who filed it. A complaint's filer is the plaintiffs' counsel (medium for each plaintiff
    it lists) and a notice of removal's a removing defendant's counsel (side defendant). Joint motions give none, and
    a paper filed 'jointly' or a stipulation that lists more than one party gives none: its filer represents only some
    of them. A filer tag that names the filing party itself is a party filing without counsel."""
    if by and by[1]:
        return [evidence(case, party=n, event="pro_se", pro_se=True, confidence="medium", quote=main, **base) for n in by[1]]
    tag = filer_tag(t)
    if not tag or not by or not by[0] or JOINT_RE.match(main):
        return []
    parties = by[0]
    if len(parties) > 1 and (JOINTLY_RE.search(main) or STIPULATION_RE.match(main)):
        return []
    own = [p for p, _ in parties if p and _person_like(p) and same_person(p, tag[0])]
    if own:
        # 'MOTION to Compel by Jane Roe (Roe, Jane)': the party is her own filer.
        return [evidence(case, party=p, party_type=pt, event="pro_se", pro_se=True, confidence="medium",
                         quote=f"{main} ({tag[0]})", **base) for p, pt in parties if p in own]
    conf = "medium" if len({_family(p) for p, _ in parties}) == 1 else "low"
    ev = "deficient" if deficient else "appearance" if NOA_PLAIN_RE.match(main) else "filed"
    side_type = ("plaintiff" if COMPLAINT_ENTRY_RE.match(main) and re.search(r"(?i)\bfiled\s+by\b|\bby\b", main)
                 else "defendant" if REMOVAL_ENTRY_RE.match(main) else "")
    if side_type == "plaintiff":
        conf = "medium"
    out = []
    for party, ptype in parties:
        if any(r["event"] in ("appearance", "deficient") and same_person(r["attorney"], tag[0])
               and (same_party(r["party"], party) or norm_party(r["party"]) == norm_party(party)) for r in prior):
            continue
        out.append(evidence(case, attorney=tag[0], party=party, party_type=ptype or side_type, event=ev, confidence=conf,
                            quote=f"{main} ({tag[0]})", **base))
    return out


# ---------------------------------------------------------------- CM/ECF header stamp and document kinds
STAMP_RE = re.compile(r"Case\s*(\d)\s*:\s*(\d{2})\s*-\s*([a-zA-Z]{2})\s*-\s*(\d{3,5})((?:\s*-\s*[A-Z]{1,5}){0,4})\s*"
                      r"Docu?ment\s*(\d{1,5})(?:\s*-\s*(\d{1,4}))?\s+F[il1I][l1I]ed\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s+"
                      r"Pa[gq]e\s*(\d{1,4})\s*of\s*(\d{1,4})", re.I)
STAMP_LINE_RE = re.compile(r"Docu?ment\s*\d{1,5}(?:\s*-\s*\d{1,4})?\s+F\w{3,4}\s*\d{1,2}/\d{1,2}/\d{2,4}\s+Pa\w{2}\s*\d+\s*of\s*\d+", re.I)


def cmecf_stamp(text):
    """The header CM/ECF puts on every page: 'Case 2:26-cv-02690-SM-DPC Document 1 Filed 11/23/26 Page 12 of 13'
    -> {'case': '2:26-cv-02690', 'doc': '1', 'att': '0', 'filed': '2026-11-23', 'page': 12, 'pages': 13}.
    OCR's 'Document1' and an attachment's 'Document 1-2' (att '2') are read. The first header in the page's text; see
    cmecf_stamps for a page that carries more than one."""
    m = STAMP_RE.search(str(text or ""))
    return _stamp_of(m) if m else None


def cmecf_stamps(text) -> list[dict]:
    """Every CM/ECF header in a page's text, in the order read. An exhibit that copies a filing from another case
    carries that case's header as well as its own ('Case 2:13-cv-06733 ... Document 1-1' above 'Case 2:18-cv-05227 ...
    Document 1-8'), and the text layer can give either one first."""
    return [_stamp_of(m) for m in STAMP_RE.finditer(str(text or ""))]


def _stamp_of(m) -> dict:
    y = int(m.group(10))
    y = y + 2000 if y < 100 else y
    try:
        filed = f"{y:04d}-{int(m.group(8)):02d}-{int(m.group(9)):02d}"
    except ValueError:
        filed = ""
    return {"case": f"{m.group(1)}:{m.group(2)}-{m.group(3).lower()}-{int(m.group(4)):05d}", "doc": str(int(m.group(6))),
            "att": str(int(m.group(7))) if m.group(7) else "0", "filed": filed, "page": int(m.group(11)),
            "pages": int(m.group(12))}


# "Civil District Court for the Parish of Orleans" is a state court; "District Court for the Eastern District" is not.
FEDERAL_HEAD_RE = re.compile(r"STATES\s+DISTRICT\s+COURT|(?<!CIVIL )(?<!JUDICIAL )DISTRICT\s+COURT\s+FOR\s+THE\s+(?!PARISH)|"
                             r"BANKRUPTCY\s+COURT|COURT\s+OF\s+APPEALS")
STATE_HEAD_RE = re.compile(r"JUDICIAL\s+DISTRICT\s+COURT|CIVIL\s+DISTRICT\s+COURT|\bPARISH\s+COURT\b|\bCITY\s+COURT\b|"
                           r"JUSTICE\s+OF\s+THE\s+PEACE|\bFAMILY\s+COURT\b|\bJUVENILE\s+COURT\b|SUPREME\s+COURT\s+OF\s+LOUISIANA|"
                           r"COURT\s+OF\s+APPEAL,?\s+(?:FIRST|SECOND|THIRD|FOURTH|FIFTH)\s+CIRCUIT|(?<!\d)\d+\s*(?:ST|ND|RD|TH)\s+JUDICIAL")
OTHER_DISTRICT_RE = re.compile(r"(?:WESTERN|MIDDLE|SOUTHERN|NORTHERN|CENTRAL)\s+DISTRICT\s+OF\s+[A-Z]+|DISTRICT\s+OF\s+(?!LOUISIANA)[A-Z]+")
MOTION_LEAD = r"^(?:(?:EX\s*PARTE|EXPARTE|CONSENT|UNOPPOSED|JOINT|OPPOSED|EMERGENCY|EXPEDITED|RENEWED|SECOND|THIRD|AMENDED)[/\s]+)*"
COURT_TITLES = [
    ("minute_entry", re.compile(r"MINUTE\s+ENTRY\b.*")),
    ("opinion", re.compile(r"(?:MEMORANDUM\s+)?OPINION(?:\s+(?:AND|&)\s+ORDER)?|ORDER\s+(?:AND|&)\s+(?:REASONS|OPINION)|"
                           r"MEMORANDUM\s+(?:AND\s+)?ORDER|MEMORANDUM\s+RULING|RULING(?:\s+AND\s+ORDER)?|"
                           r"REASONS\s+FOR\s+(?:JUDGMENT|RULING)|REPORT\s+AND\s+RECOMMENDATIONS?|"
                           r"(?:PARTIAL\s+)?FINDINGS\s+OF\s+FACT\s+AND\s+CONCLUSIONS\s+OF\s+LAW")),
    ("order", re.compile(r"(?:\[?PROPOSED\]?\s+)?(?:(?:TRANSFER|SCHEDULING|PROTECTIVE|STIPULATED|AGREED|CONSENT|FINAL|AMENDED|"
                         r"STANDING|REFERRAL|DISMISSAL|PRELIMINARY|PERMANENT|SHOW\s+CAUSE|RESTRAINING|TEMPORARY|"
                         r"CASE\s+MANAGEMENT|SEALING|SUPPLEMENTAL|CONDITIONAL|BRIEFING|REMAND|STAY|INJUNCTION)\s+){0,3}"
                         r"ORDER(?:\s+(?:OF|ON|FOR|TO|GRANTING|DENYING|SETTING|TRANSFERRING|REASSIGNING|REALLOTTING|"
                         r"AND\s+JUDGMENT|OF\s+DISMISSAL)\b.*)?|(?:FINAL\s+|PARTIAL\s+|DEFAULT\s+|CONSENT\s+)?JUDGMENT")),
]
NOT_COMPLAINT_LEAD = re.compile(r"^(?:MOTION|MEMORANDUM|REPLY|OPPOSITION|RESPONSE|ANSWER|IN\s+THE\s+MATTER|IN\s+RE|NOTICE|"
                                r"EX\s*PARTE|EXPARTE|CONSENT|UNOPPOSED|JOINT|STIPULATION|ORDER)\b")


def _title_lines(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        letters = [c for c in line if c.isalpha()]
        if len(letters) < 4 or len(line.split()) > 16:
            continue
        if sum(c.isupper() for c in letters) / len(letters) < 0.8:
            continue
        t = re.sub(r"^[^A-Za-z0-9\[]+|[^A-Za-z0-9\])]+$", "", line).upper()
        out.append(" ".join(t.split()))
    return out


def classify_document(first_page_text) -> dict:
    """{'kind', 'court_paper', 'state_court'} from the first page (or the first two). Kinds: complaint,
    amended_complaint, notice_of_removal, answer, notice_of_appearance, motion_enroll, motion_withdraw,
    motion_substitute, motion_phv, disclosure, civil_cover_sheet, pretrial_order, motion, memorandum, minute_entry,
    order, opinion, state_petition, other. Court papers (order, opinion, minute entry) carry no counsel's signature."""
    lines = [clean(x) for x in str(first_page_text or "").splitlines()]
    lines = [x for x in lines if x and not STAMP_LINE_RE.search(x)][:120]
    head = " ".join(lines[:8]).upper()
    federal = bool(FEDERAL_HEAD_RE.search(head))
    state = not federal and bool(STATE_HEAD_RE.search(head))
    upper = "\n".join(lines).upper()
    titles = _title_lines(lines)
    kind = _kind(titles, upper, state)
    return {"kind": kind, "court_paper": kind in ("order", "opinion", "minute_entry"), "state_court": state}


FILING_WORD_RE = re.compile(r"\b(?:MOTION|MEMORANDUM|OPPOSITION|REPLY|RESPONSE|OBJECTIONS?)\b")


def _filing_first(titles: list[str]):
    """The match of a motion's or a brief's word that comes before 'COMPLAINT' in the title, read across its wrapped
    lines ("DEFENDANTS' CONSOLIDATED MOTION TO DISMISS SECOND AMENDED" / "COMPLAINT'S 'LINCCA' CLAIMS"): such a paper
    is about a complaint, not one. None otherwise."""
    for i, t in enumerate(titles):
        m = FILING_WORD_RE.search(t)
        if m and re.search(r"\bCOMPLAINT\b", t[m.end():] + " " + (titles[i + 1] if i + 1 < len(titles) else "")):
            return m
    return None


def _kind(titles: list[str], upper: str, state: bool) -> str:
    first = _filing_first(titles)
    if re.search(r"CIVIL\s+COVER\s+SHEET|^JS\s*-?\s*44\b", upper[:600], re.M) or any("CIVIL COVER SHEET" in t for t in titles):
        return "civil_cover_sheet"
    if state and "PETITION" in upper:
        return "state_petition"
    checks = [
        ("notice_of_removal", lambda t: re.search(r"NOTICE\s+OF\s+REMOVAL|PETITION\s+FOR\s+REMOVAL", t)),
        ("pretrial_order", lambda t: re.search(r"PRE-?\s?TRIAL\s+ORDER", t) and not t.startswith("MOTION")),
    ]
    checks += [(k, (lambda rx: lambda t: rx.fullmatch(t))(rx)) for k, rx in COURT_TITLES]
    checks += [
        ("motion_withdraw", lambda t: re.match(MOTION_LEAD + r"MOTION\b.*\bWITHDRAW", t)),
        ("motion_substitute", lambda t: re.match(MOTION_LEAD + r"MOTION\b.*\bSUBSTITUT", t)),
        ("motion_enroll", lambda t: re.match(MOTION_LEAD + r"MOTION\b.*\bENROLL", t)),
        ("motion_phv", lambda t: re.match(MOTION_LEAD + r"MOTION\b.*\bPRO\s+HAC\s+VICE", t)),
        ("notice_of_appearance", lambda t: re.search(r"NOTICE\s+OF\s+(?:APPEARANCE|ENROLLMENT)", t)),
        ("answer", lambda t: re.match(r"^(?:(?:FIRST\s+|SECOND\s+)?AMENDED\s+)?ANSWER\b", t) or "ANSWER AND AFFIRMATIVE" in t),
        ("amended_complaint", lambda t: re.search(r"\b(?:AMENDED|SUPPLEMENTAL)\b.*\bCOMPLAINT\b", t) and not NOT_COMPLAINT_LEAD.match(t)
         and not first),
        ("complaint", lambda t: not NOT_COMPLAINT_LEAD.match(t) and not first and (
            re.match(r"^(?:(?:VERIFIED|CLASS\s+ACTION|CIVIL\s+RIGHTS|ORIGINAL|SEAMAN'?S?|COLLECTIVE\s+ACTION|SHAREHOLDER|"
                     r"DERIVATIVE|PRISONER)\s+)*COMPLAINT\b", t) or re.search(r"\bCOMPLAINT\s+(?:FOR|AND\s+JURY|IN\s+ADMIRALTY|WITH\s+JURY)", t)
            or (re.match(r"^PETITION\s+(?:FOR|TO)\b", t) and not state))),
        ("disclosure", lambda t: re.search(r"DISCLOSURE\s+STATEMENT|CORPORATE\s+DISCLOSURE|RULE\s+7\.1", t)),
        ("motion", lambda t: re.match(MOTION_LEAD + r"MOTION\b", t)),
        ("memorandum", lambda t: re.match(r"^(?:MEMORANDUM|REPLY|SUR-?\s?REPLY|OPPOSITION|RESPONSE)\b", t)),
    ]
    for kind, test in checks:
        if any(test(t) for t in titles):
            return kind
    if first:                                        # "DEFENDANTS' CONSOLIDATED MOTION TO DISMISS ..."
        return "motion" if first.group(0) == "MOTION" else "memorandum"
    return "other"


# ---------------------------------------------------------------- signature blocks
RESP_RE = re.compile(r"(?i)\brespectfully\s+submitted\b")
SLASH_RE = re.compile(r"(?<![A-Za-z0-9/])/?[sS]/\s*(?P<name>[^/]*)$")     # '/s/ Jane Doe', 's/Jane Doe', 'S/ Jane Doe'
# A bar number. `st` names the state when the label gives one: only a Louisiana bar roll number is kept as `bar`
# ('Colorado Bar #16364' still marks the line as an attorney's).
BAR_RE = re.compile(r"(?:^|(?<=[\s,(]))(?:"
                    r"(?:(?P<st>La\.?|Louisiana|LA|Tex\.?|Texas|TX|Miss\.?|Mississippi|MS|Ala\.?|Alabama|AL|Fla\.?|Florida|FL|"
                    r"Ga\.?|GA|Georgia|Cal\.?|California|CA|Ill\.?|Illinois|IL|Oregon|Ore\.?|OR|Colorado|Colo\.?|CO|D\.\s?C\.?|DC|"
                    r"Va\.?|Virginia|VA|N\.\s?Y\.?|NY|New\s+York|Arkansas|Ark\.?|AR|Tennessee|Tenn\.?|TN|Ohio|OH|Pennsylvania|"
                    r"Pa\.?|PA|New\s+Jersey|N\.\s?J\.?|NJ|Washington|Wash\.?|WA|Massachusetts|Mass\.?|MA|State)\s+)?"
                    r"(?i:(?:State\s+)?Bar\s*(?:Roll\.?\s*)?(?:No\.?|Number|#|Num\.?|ID)|Bar\s+Roll|LSBA?\s*(?:No\.?|#)?|"
                    r"S\.\s?B\.\s*(?:No\.?|#)?|Roll\s+No\.?)\s*[:.]?\s*#?\s*(?P<n1>\d{3,8})"
                    r"|(?:La\.?|LA)\s*#\s*(?P<n2>\d{3,8})"
                    r"|#\s*(?P<n3>\d{3,8})"
                    r"|(?<=\()No\.\s*(?P<n4>\d{3,8})(?=\))"
                    r")(?![\d/])")
PHV_MARK_RE = re.compile(r"(?i)(?<!\s)\(?\s*(?:admitted\s+)?pro\s+hac\s+vice(?:\s+(?:admission\s+)?(?:pending|forthcoming|to\s+be\s+filed))?\s*\)?"
                         r"|(?<!\s)\s*[\[(]PHV[\])]")             # 'Nora Ahmed* [PHV]'
PHV_WORD_RE = re.compile(r"(?i)pro\s+hac|[\[(]PHV[\])]")
TA_RE = re.compile(r"(?i)(?:^|[\s,(])T\.\s?A\.?(?:$|[\s,)])|\btrial\s+attorney\b")
REP_RE = re.compile(r"^\s*(?:(?:(?:Attorneys?|Counsel|Lawyers?)(?:\s+of\s+record)?\s+(?:for|to))|On\s+behalf\s+of|Representing)\b"
                    r"\s*:?\s*(?P<who>.*)$", re.I)
ROLE_HEAD_RE = re.compile(r"^\s*(?:(?:THIRD[- ]PARTY\s+|COUNTER[- ]?|CROSS[- ]?)?(?:PLAINTIFFS?|DEFENDANTS?)|INTERVENORS?|"
                          r"CLAIMANTS?|PETITIONERS?|RESPONDENTS?)[,:]?\s++(?=[A-Z])(?![A-Z]+\s*$)[A-Z0-9][A-Z0-9 .,&'’()-]{2,120}$")
COL_LAWYER_RE = re.compile(r"(?<=\s)(?P<n>[A-Z][a-z'’-]++(?:\s[A-Z]\.)?+(?:\s[A-Z][a-z'’-]++){1,2}+(?:,?\s(?:Jr|Sr)\.|,?\s(?:II|III|IV))?+)"
                           r"\s*+\(?(?:#|(?:La\.?\s)?Bar\s(?:Roll\s)?No\.?\s?)(?P<bar>\d{4,6})\)?\s*$")
FOR_HEAD_RE = re.compile(r"^\s*For\s+(?P<who>.{2,180}?):\s*$")
CERT_RE = re.compile(r"(?i)^\W*certificate\s+of\s+(?:service|conference|compliance)|^\W*i\s*hereby\s*certify")
STOP_RE = re.compile(r"(?i)^\W*(?:certificate\b|verification\b|affidavit\b|declaration\b|please\s+serve\b|notary\b|"
                     r"i\s*hereby\s*certify|united\s+states\s+district\s+court\b|exhibit\s+[a-z0-9]{1,3}\s*$|"
                     r"(?:\[?proposed\]?\s+)?order\s*$|considering\s+the\s+foregoing|it\s+is\s+(?:hereby\s+)?ordered|"
                     r"sworn\s+to\s+and\s+subscribed|subscribed\s+and\s+sworn|i,\s+[A-Z].{0,60}\bswear|"
                     r"(?:new\s+orleans|baton\s+rouge),\s+louisiana,?\s+this\b)")
JUDGE_RE = re.compile(r"(?i)\b(?:united\s+states\s+(?:district|magistrate|bankruptcy)\s+judge|(?:district|magistrate|chief|"
                      r"senior|bankruptcy)\s+judge|clerk\s+of\s+court|deputy\s+clerk|notary\s+public)\b")
COUNSEL_PHRASE_RE = re.compile(r"(?i)\b(?:undersigned\s+counsel|through\s+(?:his|her|its|their)?\s*(?:undersigned\s+)?"
                               r"(?:counsel|attorneys?)|(?:attorneys?|counsel)\s+(?:of\s+record\s+)?for\s+(?:the\s+)?plaintiffs?)\b")
SIGNATURE_MARK_RE = re.compile(r"(?i)(?<![A-Za-z0-9/])/?s/|\bsignature\b|\brespectfully\s+submitted\b|\bsigned\b")


def _unspace(raw: str) -> str:
    """A letter-spaced line from a PDF's text layer, 'C h r i s t opher L. Williams' / 'L a .  B a r  R o l l  N o.
    32269' / 'W I L L I A M S  L I T I G A T I O N ,  L . L . C .', read back as words: two or more spaces part words,
    and a single character joins the token after it when that token is one character or goes on in lower case (a
    capital after three or more letters that end in lower case starts a word). A line is read this way only
    when single letters make up four or more of its tokens and at least two in five."""
    toks = raw.split()
    singles = sum(1 for x in toks if len(x) == 1 and x.isalpha())
    if singles < 4 or singles * 5 < len(toks) * 2:
        return raw
    words = []
    for group in re.split(r" {2,}", raw.strip()):
        parts = group.split(" ")
        cur, last = parts[0], parts[0]
        for tok in parts[1:]:
            if tok and len(last) == 1 and (len(tok) == 1 or tok[0].islower() or tok[0] in ".,@&'’-") \
                    and not (len(tok) == 1 and tok.isupper() and len(cur) >= 3 and cur[-1].islower()):
                cur += tok                           # 'R e s p e c t f u l l y S u bmitted' parts at the capital S
            else:
                words.append(cur)
                cur = tok
            last = tok
        words.append(cur)
    return " ".join(w for w in words if w)


def _doc_lines(pages) -> list[str]:
    """All lines of the pages, with the CM/ECF stamp lines taken out."""
    out = []
    for p in pages:
        for raw in str(p or "").splitlines():
            s = clean(_unspace(raw))
            if s and (STAMP_LINE_RE.search(s) or STAMP_RE.search(s)):
                continue
            # A word's first letter split off onto a line of its own: 'T' / 'yler A. Litke*', 'A' / 'ttorneys for'.
            if out and re.fullmatch(r"[A-Z]|\*[a-z]{1,3}", out[-1]) and re.match(r"[a-z]", s):
                out[-1] = out[-1] + s
                continue
            out.append(s)
    return out


def _firm_like(s: str) -> bool:
    if not s or len(s) > 100 or REP_RE.match(s) or RESP_RE.search(s) or SLASH_RE.search(s) or BAR_RE.search(s):
        return False
    if is_address_line(s) or is_contact_line(s) or re.search(r"(?i)\bat\s+law\b|\bcounsel\b|\bjudge\b", s):
        return False
    if re.search(r"(?i)\b(?:llp|llc|plc|aplc|pllc)\b|\bL\.L\.[CP]\.?|\b(?:Law|Legal)\s+(?:Firm|Offices?|Group|Clinic)\b|"
                 r"\bFoundation\b", s):
        return True                                  # 'Tulane Environmental Law Clinic', 'ACLU Foundation of Louisiana'
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return False
    upper = sum(c.isupper() for c in letters) / len(letters) > 0.8
    # 'CONNICK AND CONNICK', 'THE YOUNG FIRM': two surnames joined by AND, or a name that ends in FIRM, in capitals.
    if upper and (re.fullmatch(r"[A-Z][A-Z'’.-]+(?:,?\s+[A-Z][A-Z'’.-]+)?,?\s+AND\s+[A-Z][A-Z'’.-]+", s)
                  and not any(w.lower().strip(",.") in NAME_STOP for w in s.split() if w != "AND")
                  or re.fullmatch(r"(?:THE\s+)?(?:[A-Z][A-Z'’.-]+\s+){1,3}FIRM", s)):
        return True
    return bool(FIRM_MARK_RE.search(s)) and (upper or "&" in s or re.search(r"\b(?:P\.\s?C|L\.?C)\b", s))


# 'Donald T. Carmouche (2226)', 'Jane Doe, 37070, T.A.', 'John Roe - 20351': a bar roll number with no label, read
# only on a line that holds nothing else but the name (and an email address).
BARE_BAR_RE = re.compile(r"^(?P<name>[A-Z][^()\d@]{3,70}?)\s*(?:\(\s*#?\s*(?P<a>\d{3,6})\s*\)|[,–-]\s*#?\s*(?P<b>\d{4,6}))"
                         r"\s*(?:,?\s*\(?\s*T\.?\s?A\.?\s*\)?)?\s*[,;]?\s*(?:[\w.+'’-]+@[\w-]+(?:\.[\w-]+)+)?\s*$")
LA_BAR_STATES = {"la", "la.", "louisiana", "state"}
# A lowercase word after a bare '#1234' that no signature line carries (an email address aside): the number is in prose.
BARE_TAIL_PROSE_RE = re.compile(r"(?<![\w@.'’-])(?!(?:esq|esquire|trial|attorney|lead|counsel|pro|hac|vice|admitted|pending|"
                                r"admission|forthcoming|and|for|the|of|application|motion)\b)[a-z]{3,}\b(?![\w.-]*@)")


def bar_of(m) -> str:
    """The Louisiana bar roll number from a BAR_RE match; '' for another state's bar."""
    st = (m.group("st") or "").lower() if "st" in m.re.groupindex else ""
    if st and st not in LA_BAR_STATES:
        return ""
    return next((g for g in m.group("n1", "n2", "n3", "n4") if g), "")


def _att_name(name: str) -> str:
    """An attorney's name without '/s/', 'T.A.', 'Esq.', 'Trial Attorney', or a state named before 'Bar No.'."""
    s = re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", clean(name)).rstrip(" *")
    for _ in range(4):
        t = re.sub(r"(?:\s*[,(]\s*(?i:t\.?\s?a\.?|esq\.?|esquire|trial\s+attorney|lead\s+counsel)|"
                   r"\s+(?:T\.\s?A\.?|Esq\.?|Esquire|TA))\s*\)?\s*$", "", s)
        t = re.sub(rf"[\s,]+(?:{US_STATES}|La\.|Tex\.|Fla\.|Ga\.|Colo\.|Cal\.|[A-Z]{{2}}(?=\s+Fed))(?:\s+Fed(?:eral|\.)?)?\s*$",
                   "", t)                            # 'Gregg C. Greenberg, MD Fed. Bar No. 17291': Maryland's federal bar
        t = re.sub(r"^.*?\balong\s+with\s+(?=[A-Z])", "", t)   # 'Madden, along with Patrick T. Isacks (Louisiana Bar ...
        t = t.strip(" ,;:(*")
        if t == s:
            break
        s = t
    return s


FIRM_LEAD_RE = re.compile(r"(?<![A-Z'’.-])(?:[A-Z][A-Z'’.-]++,\s){2,}")


def _name_pair(name: str):
    """'Jeffrey Sandman D. Gill Sperlein' -> ('Jeffrey Sandman', 'D. Gill Sperlein'): a middle initial after two or
    more full words opens a second name when two or more words follow it."""
    w = clean(name).strip(" ,;:").split()
    for i in range(2, len(w) - 2):
        if re.fullmatch(r"[A-Z]\.", w[i]) and all(not re.fullmatch(r"[A-Z]\.?,?", x) for x in w[:i]) \
                and all(re.fullmatch(r"[A-Z][a-z'’-]+,?", x) for x in w[i + 1:] if x not in ("Jr.", "Sr.", "II", "III", "IV")):
            one, two = " ".join(w[:i]), " ".join(w[i:])
            if _person_like(one) and _person_like(two) and len(w[:i]) <= 3:
                return one, two
    return None


def _attorney_on_line(s: str):
    """(name, bar, roles) for a line naming an attorney with a bar number or a pro hac vice mark, else None."""
    roles = []
    if TA_RE.search(s):
        roles.append("trial attorney")
    m = BAR_RE.search(s)
    if m and (m.group("n3") or m.group("n4")) and BARE_TAIL_PROSE_RE.search(s[m.end():]):
        return None                                  # 'Costco Wholesale #1147, located at ...': a store number in prose
    if m and re.match(r"(?i)[\s:,)]*(?:d/b/a|a/k/a|f/k/a|n/k/a|dba)\b", s[m.end():]):
        return None                                  # 'TOMMY HILFIGER #250 d/b/a: PVH RETAIL STORES, LLC': a store
    bare = None if m else BARE_BAR_RE.match(re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", s))
    if m:
        name = s[: m.start()]
        bar = bar_of(m)
        fed = re.search(r"(?:^|[\s,])([A-Z]{2})\s+Fed(?:eral|\.)?\s*$", name)
        if fed and fed.group(1) != "LA":
            bar = ""                                 # another state's federal bar number
    elif bare:
        name, bar = bare.group("name"), bare.group("a") or bare.group("b")
    else:
        pm = PHV_MARK_RE.search(s)
        if not pm or not PHV_WORD_RE.search(s):
            return None
        name, bar = s[: pm.start()], ""
        roles.append("pro hac vice")
    if PHV_MARK_RE.search(s) and PHV_WORD_RE.search(s) and "pro hac vice" not in roles:
        roles.append("pro hac vice")
    if re.search(r"(?i)pro\s+hac\s+vice\s+(?:admission\s+)?(?:pending|forthcoming|to\s+be\s+filed)|"
                 r"\(?\s*(?:PHV|pro\s+hac\s+vice)\s+(?:application|motion)\s+(?:pending|forthcoming)|[\[(]PHV[\])]", s):
        roles.append("pro hac vice pending")       # '[PHV]' marks the lawyer, not the court's admission
    return (_att_name(name), bar, roles)


CAPACITY_RE = re.compile(r"(?i)(?<![\s,]),?\s*+(?:and\s+)?(?:(?:all\s+)?others\s+similarly\s+situated|the\s+(?:putative|proposed)\s+class(?:es)?"
                         r"(?:\s+members)?|individually(?:\s+and\s+(?:as|in|on\s+behalf\s+of)\b[^;]*)?|on\s+behalf\s+of\s+"
                         r"(?:(?:all\s+)?others|(?:a|the)\s+class|(?:all\s+)?(?:those|persons)\s+similarly)[^;]*)\.?\s*$")


CLASS_REP_RE = re.compile(r"(?i)\b(?:putative\s+|proposed\s+)?class\s+representatives?\b|\bon\s+behalf\s+of\s+(?:all\s+)?"
                          r"others\s+similarly\s+situated\b|\b(?:putative|proposed)\s+class(?:es)?\b")
FIDUCIARY_RE = re.compile(r"(?i)(?<![\s,]),?\s*+individually\s+and\s+as\s+(?:the\s+)?(?:(?:natural|legal|personal|duly\s+appointed|"
                          r"independent|provisional)\s+)?(?:administrat(?:or|rix)|executor|executrix|(?:succession\s+)?"
                          r"representative|tutor|tutrix|curator|guardian|trustee)\b(?:\s+(?:of|for)\s+(?:the\s+)?"
                          r"(?:(?:succession|estate)\s+of\s+(?:the\s+)?(?:late\s+)?)?"
                          r"(?-i:[A-Z][\w.'’-]*(?:\s+[A-Z][\w.'’-]*){0,3}))?(\s*&(?=\s))?")
VESSEL_ROLE_RE = re.compile(r"(?i)(?<![\s,]),?\s++as\s+(?:the\s+)?(?:(?:registered|record|bareboat|demise|disponent)\s+)?(?:owners?|"
                            r"operators?|managers?|charterers?|operator/manager)\b[^;]{0,160}?\bof\s+(?:the\s+)?"
                            r"(?:M/V|M\.V\.|MV|F/V|vessel|barge|tug|tugboat|dredge)\b"
                            r"(?-i:\s+[A-Z0-9][\w.'’-]*(?:\s+[A-Z0-9][\w.'’-]*){0,4})?")


def _parse_rep(who: str) -> dict:
    """'Counsel for Waffle House, Inc.' -> parties ['Waffle House, Inc.']; 'COUNSEL FOR DEFENDANTS' -> side only."""
    w = _strip_period(clean(who)).strip(" :")
    w = re.sub(r"(?i)^the\s+", "", w)
    ptype, rest = role_prefix(w)
    rest = re.sub(r"(?i)^(?:the\s+|all\s+)", "", rest).strip(" ,:")
    # 'all Insurers on Account Policy No. 840553: Certain Underwriters at Lloyd's, London, ..., and Transverse Specialty
    # Insurance Company': a description, then the parties it covers after the colon.
    lead = re.match(r"(?i)(?:all\s+)?[^:,;]{3,80}?\b(?:policy|certificate|contract|account)\b[^:,;]{0,40}:\s*(?=[A-Z])", rest)
    if lead:
        rest = rest[lead.end():]
    if rest and ((rest[0].islower() and not (re.match(r"[a-z](?:[A-Z]|\.[a-z]+\s+[A-Z])", rest) and all(
            w[0].isupper() or not w[0].isalpha() or w.lower() in SMALL_WORDS for w in rest.split()[1:])))
                 or re.match(r"(?i)^(?:plaintiffs?|defendants?)$", rest)):
        if re.match(r"(?i)^(?:plaintiffs?|defendants?)$", rest) and not ptype:
            ptype, rest = norm_party_type(rest), ""
        else:
            return {"ok": False}
    if not ptype and not rest:
        return {"ok": False}
    parties = []
    rest = re.sub(r"(?<=\w)\s+\.(?=\s|$)", ".", rest)   # 'CP Marine Services, LLC . and Ten Mile Exchange, LLC.'
    # A capacity or the class is not a party: 'Patrick Breaux, and all others similarly situated', 'Ashley Verdin,
    # individually and on behalf of A.H.', 'Individually and on Behalf of All Others Similarly Situated'.
    rest = re.sub(r"(?i)\bindividually\s*&\s*(?=as\b|on\s+behalf\b|in\b)", "individually and ", rest)
    # A class representative is a plaintiff ('Attorneys for Jenna Example, individually and as putative class
    # representative', 2:25-cv-01252 doc 40, whose caption does not label the parties).
    if not ptype and CLASS_REP_RE.search(rest):
        ptype = "plaintiff"
    # 'Douglas A. Example, II, Individually & As Administrator of the Succession of Karen Example & Ashlynn Example': the
    # fiduciary capacity ends at the decedent's name, and the '&' after it joins the next party.
    rest = FIDUCIARY_RE.sub(lambda m: " and" if m.group(1) else "", rest)
    # 'BW Aldrich Pte Ltd as the operator/manager, charterer, and/or registered owner of the M/V Hafnia Rhine'.
    rest = VESSEL_ROLE_RE.sub("", rest)
    rest = CAPACITY_RE.sub("", rest).strip(" ,;:")
    if not rest and ptype:
        return {"ok": True, "party_type": ptype, "parties": []}
    # A closing alias names the party again: 'MGMTL, LLC ("MGMTL")', 'Strategic Technology Institute, Inc. ("STI")'.
    rest = re.sub(r"\s*\(\s*(?:the\s+)?[“\"'‘][^()“”\"]{1,60}[”\"'’]\s*\)\s*$", "", rest).strip(" ,:")
    if rest:
        # '..., under Account Policy: 838145' names the policy, not another party.
        rest = re.sub(r"(?i),?\s+under\s+(?:(?:account|master|binder)\s+)?(?:polic(?:y|ies)|account)\b.*$", "", rest)
        parties = [_display_party(p) for p in _split_parties(rest, on_and=True) if _party_ok(p)]
        if not parties:
            return {"ok": bool(ptype), "party_type": ptype, "parties": []}
    return {"ok": True, "party_type": ptype, "parties": parties}


# The right-hand column of a caption run onto the party's line: 'GARY HART CIVIL NO. 22:25-cv-1548'.
CAPTION_RIGHT_RE = re.compile(r"\s(?=(?:CIVIL\s+(?:ACTION|NO\b)|Civil\s+(?:Action|No\b)|CASE\s+NO|Case\s+No|DOCKET\s+NO|"
                              r"SECTION\b|Section\s*:|JUDGE\b|Judge\s*:|MAG(?:ISTRATE)?\b\.?|DIVISION\b|NO\.\s*\d))")


def _caption_text(line: str) -> str:
    return CAPTION_RIGHT_RE.split(re.split(r"\s[*)§:|}]|\s{3,}|\s\)$", line)[0])[0].strip(" ,;:*)§")


COURT_HEAD_RE = re.compile(r"(?i)^\W*(?:in\s+the\s+)?united\s+states\s+(?:district|bankruptcy)\s+court\b|"
                           r"^\W*(?:for\s+the\s+)?(?:eastern|western|middle)\s+district\s+of\b")


def _caption_side(first_lines: list[str], party: str) -> str:
    """The side the caption gives a party: its name, then 'Plaintiff' or 'Defendant' within four lines."""
    want = norm_party(party).split()
    if not want:
        return ""
    first_lines = _caption_lines(first_lines)
    for i, line in enumerate(first_lines):
        if COURT_HEAD_RE.search(line):
            continue                                 # 'UNITED STATES DISTRICT COURT' is the court, not the party
        have = norm_party(_caption_text(line)).split()
        if not have or not any(have[k:k + len(want)] == want for k in range(len(have) - len(want) + 1)):
            continue
        for nxt in first_lines[i: i + 5]:
            if nxt is not line and (re.match(r"(?i)^\W*(?:v\.?|vs\.?|versus)\W*$", nxt) or re.fullmatch(r"[\s_=*-]{5,}", nxt)):
                break                                # the other side, or the rule under the caption
            # A label, not a possessive in the opening sentence ('Opposition to Plaintiff’s Motion to Compel').
            m = re.search(r"(?i)(?:^|[\s,)*:])(plaintiffs?|petitioners?|defendants?|respondents?)\b(?![’'`]s?\b)[\s,.;:)*§}]*", nxt)
            if m and nxt is not line:
                after = norm_party(nxt[m.end():]).split()
                if len(after) >= min(2, len(want)) and after[: len(want)] == want[: len(after)]:
                    return side_of(m.group(1))       # 'comes Defendant Exxon Mobil Corporation': the label, then the name
            if m and nxt is not line and (re.search(r",\s*$", nxt[: m.start() + 1])
                                          or len(re.findall(r"\b[a-z]{2,}\b", nxt[: m.start()])) >= 2):
                break                                # another party's label ('TAYLOR BAUDIER, Plaintiff, through ...')
            if m and (nxt is not line or m.start() > 0):
                return side_of(m.group(1))
        return ""
    return ""


def _caption_plaintiff(first_lines: list[str]) -> str:
    """The plaintiff named above the caption's 'Plaintiff' label, when it is one line that reads as a name."""
    for i, line in enumerate(first_lines[:40]):
        if re.match(r"(?i)^\W*plaintiffs?\b[\s,.;:]*(?:[*)§:|}].*)?$", line):
            for j in range(i - 1, max(-1, i - 4), -1):
                cand = _caption_text(first_lines[j]).strip(" ,;:*)§")
                if not cand or re.match(r"(?i)^(?:case|civil\s+action|no\b|section|judge|mag|division)", cand):
                    continue
                cand = re.sub(r",.*$", "", cand) if re.search(r"(?i),\s*(?:individually|et\s+al)", cand) else cand
                if re.search(r"(?i)\b(?:similarly\s+situated|all\s+others|others\s+similarly|on\s+behalf\s+of|"
                             r"individually)\b", cand):
                    return ""                        # 'Others Similarly Situated': the class line, not a party
                return display_name(cand) if _person_like(cand) or _party_ok(cand) else ""
            return ""
    return ""


def _caption_lines(first_lines: list[str]) -> list[str]:
    """The caption: the first page's lines up to the first line of prose (six or more lowercase words)."""
    out = []
    for line in first_lines[:60]:
        # 'WILLIAM RODRIGUEZ, individually and' / 'on behalf of all similarly situated,' is still the caption.
        plain = re.sub(r"(?i)\b(?:individually|on\s+behalf\s+of|(?:him|her|them|it)sel(?:f|ves)|all|others|and|"
                       r"similarly|situated|as|of|the|his|her|its|their)\b", "", line)
        if len(re.findall(r"\b[a-z]{2,}\b", plain)) >= 6 or len(re.findall(r"\b[a-z]{2,}\b", line)) >= 10:
            break
        out.append(line)
    return out


def _caption_sole_plaintiff(first_lines: list[str]) -> str:
    """The caption's plaintiff when it names exactly one, above a singular 'Plaintiff' label: 'RITA GENTILE' /
    'Plaintiff'; 'MAXWELL HEIRSCH, INC d/b/a' / 'VISITING ANGELS,' / 'Plaintiff,'. '' for 'Plaintiffs', 'et al.', or
    names joined by 'and'."""
    return _caption_sole(first_lines)[0]


def _caption_basis(first_lines: list[str]) -> str:
    """The caption's own words behind `_caption_sole_plaintiff`, for a row's quote: 'Caption: RITA GENTILE / Plaintiff'."""
    got = _caption_sole(first_lines)
    return "Caption: " + got[1] if got[0] and got[1] else ""


def _caption_sole(first_lines: list[str]) -> tuple[str, str]:
    cap = _caption_lines(first_lines)
    for i, line in enumerate(cap[:40]):
        if not re.match(r"(?i)^\W*plaintiff\b(?!s)[\s,.;:]*(?:[*)§:|}].*)?$", line):
            continue
        names = []
        label = _caption_text(line).strip(" ,;:*)§_-") or line.strip()
        for j in range(i - 1, max(-1, i - 5), -1):
            if re.fullmatch(r"\s*[-_=*]{3,}\s*x?\s*", cap[j]):
                break                                # a rule of dashes above the caption
            if re.match(r"^\s*[*)§:|}]", cap[j]):
                continue                             # ': CASE NO.:', the right-hand column of a ruled caption
            t = _caption_text(cap[j]).strip(" ,;:*)§_-")
            if not t:
                continue
            if re.search(r"(?i)district|court|louisiana\s*$|division|civil\s+action|case\s+no|^no\b|section|^-+x?$|^_+$", t) \
                    and not names:
                return "", ""
            if re.search(r"(?i)\b(?:district|court|division)\b|^-+x?$|^_+$", t):
                break
            names.insert(0, t)
            if len(names) > 2:
                return "", ""
        if not names:
            return "", ""
        basis = " / ".join(names + [label])
        whole = re.sub(r"^(?:NO|No)\.\s*", "", " ".join(names)).strip(" ,;")
        # 'WILLIAM RODRIGUEZ, individually and on behalf of all similarly situated': one named plaintiff for a class.
        rep = re.search(r"(?i),\s*(?:individually\b|on\s+behalf\s+of\s+(?:(?:him|her|them|it)sel(?:f|ves)\s+and\s+)?all\b)", whole)
        if rep and rep.start() <= len(names[0]):
            whole, names = whole[: rep.start()].strip(" ,;"), [whole[: rep.start()]]
        if re.search(r"(?i)\bet\s+al\b|\s(?:and|&)\s|;|on\s+behalf|individually", whole):
            return "", ""
        if len(names) == 2 and not re.search(r"(?i)(?:d/b/a|,)\s*$", names[0]):
            return "", ""
        if _person_like(whole):
            return display_name(whole), basis
        return (_display_party(whole), basis) if _party_ok(whole) else ("", "")
    # No 'Plaintiff' label: 'AARON BANKS * CIVIL ACTION' / '*' / 'VERSUS * NO.': the one line above 'VERSUS'.
    for i, line in enumerate(cap[:40]):
        if not re.match(r"(?i)^\W*(?:versus|vs?\.?)(?:\s*[*)§:|}].*)?\s*$", line):
            continue
        names = []
        for j in range(i - 1, max(-1, i - 4), -1):
            if re.match(r"^\s*[*)§:|}]", cap[j]):
                continue
            t = _caption_text(cap[j]).strip(" ,;:*)§_-")
            if not t:
                continue
            if re.search(r"(?i)\b(?:district|court|division|parish|state\s+of)\b|louisiana\s*$|^-+x?$|^_+$", t):
                break
            names.insert(0, t)
        if len(names) != 1 or re.search(r"(?i)\bet\s+al\b|\s(?:and|&)\s|;|on\s+behalf|individually|^(?:in\s+re|matter)\b",
                                         names[0]):
            return "", ""
        whole, basis = names[0], f"{names[0]} / {_caption_text(line).strip(' ,;:*)§_-') or line.strip()}"
        if _person_like(whole):
            return display_name(whole), basis
        return (_display_party(whole), basis) if _party_ok(whole) else ("", "")
    return "", ""


# ---------------------------------------------------------------- the opening paragraph: who comes into court
# 'NOW INTO COURT, through undersigned counsel, come plaintiffs, Alvin Hills, Donnell Matlock, and Jack Martin (together,
# "Plaintiffs"), who ...'; 'Plaintiff, JOSEPH HENRY, by and through his undersigned counsel, hereby files ...'; 'The
# Complaint of Plaintiffs, Melissa Hignell; ...; and Jimmie Taylor respectfully represents'.
INTRO_LEAD_RE = re.compile(r"(?i)\bnow\s+(?:in\s*to|into)\s+(?:this\s+(?:honorable\s+)?)?court\b|\bnow\s+come\s*s?\b|"
                           r"\bplease\s+take\s+notice\s+that\b|\bthe\s+(?:(?:verified|original|amended|seaman'?s?)\s+)?(?:complaint|petition)"
                           r"(?:\s+for\s+(?:damages|relief|declaratory\s+judgment))?\s+of\b")
INTRO_ROLE_RE = re.compile(r"(?<![A-Za-z])(?:Plaintiffs?|PLAINTIFFS?|Defendants?|DEFENDANTS?|Petitioners?|Complainants?|Relators?|"
                           r"Intervenors?|Claimants?|Respondents?)(?![A-Za-z])")
INTRO_COUNSEL_RE = re.compile(r"(?i)\bundersigned\s+(?:counsel|attorneys?)\b|\bthrough\s+(?:its|his|her|their)\s+"
                              r"(?:counsel|attorneys?)\b")
INTRO_END_RE = re.compile(                           # starts only at the first space of a run, so a search stays linear
    r"(?<!\s)(?:"
    r"\s*\((?!\s*(?:f/k/a|d/b/a|a/k/a|n/k/a|formerly)\b)"
    r"|(?:\s*[,;]\s+|\s+)(?:who|which|whom|that)\b"
    r"|\s*,\s*(?:an?|the)\s+(?:persons?|major|corporation|company|limited|louisiana|delaware|texas|foreign|domestic|"
    r"nonprofit|non-profit|political|municipal|business|national|federal|state)\b"
    r"|(?:\s*[,;]\s+|\s+)(?:persons?|individuals?|residents?|domiciliar(?:y|ies))\s+of\b"
    r"|\s+an?\s+(?:persons?|major|resident|domiciliary)\s+(?:of|domiciled)\b"
    r"|(?:\s*[,;]\s*|\s+|\b)(?:on\s+behalf\s+of|individually|each\s+individually|in\s+(?:his|her|its|their)\s+(?:official|"
    r"individual|capacity|capacities)|in\s+the\s+above|appearing|being\s+(?:of|a|an|the)|through|by\s+and\s+through|"
    r"by\s+(?:its|his|her|their)\s|and\s+for\s+(?:his|her|its|their)|for\s+the\s+reasons|pursuant|with\s+respect|"
    r"respectfully|hereby|and\s+(?:respectfully|hereby|moves?|files?|submits?|represents?|avers?|states?|brings?|"
    r"alleges?|says?|shows?|upon\s+suggesting|upon\s+suggestion|suggests?))\b"
    r"|\s+(?:respectfully|hereby|moves?|files?|submits?|brings?|represents?|avers?|opposes?|responds?|alleges?|"
    r"designates?)\b)", re.I)
PARTICLES = {"de", "del", "della", "van", "von", "der", "la", "le", "du", "di", "da", "y", "e", "and", "of", "the", "et",
             "al", "on", "in", "as", "by", "for", "his", "her", "its", "to", "a", "an", "dba", "fka", "aka"}


def _ocr_join(p: str) -> str:
    """'Rose l Nufable Hernandez' -> 'Rosel Nufable Hernandez'; 'Isais Santiago Dingl asan' -> '... Dinglasan': a
    lower-case fragment that is no particle joins the capitalized word before it."""
    return re.sub(r"\b([A-Z][a-z]+) ([a-z]{1,8})\b(?![.'’-])",
                  lambda m: m.group(0) if m.group(2) in PARTICLES else m.group(1) + m.group(2), p)


def _intro_list(rest: str):
    """(party type, parties, the text after the list) for the list a paper opens with: 'plaintiffs, Alvin Hills,
    Donnell Matlock, and Jack Martin (together ...)'. None when the list does not read cleanly as whole names."""
    rest = rest[:700]
    m = INTRO_END_RE.search(rest)
    if not m or m.start() > 450:
        return None
    lst, after = rest[: m.start()], rest[m.start():]
    if re.match(r"\s*\([^()]{0,80}\)\s*,\s*(?:an?|the)\s+\w", after) \
            and re.search(r",?\s+and\s+(?:the\s+)?[A-Z]", after[:300]):
        return None                                  # 'the FMIA ("FMIA"), a Louisiana nonprofit ..., and the VCPORA'
    lst = re.sub(r"(?i)\s*\(\s*(?:f/k/a|d/b/a|a/k/a|n/k/a|formerly)[^()]*\)", "", lst).strip(" ,;")
    if re.search(r"(?i)\bet\s+al\b|\bsimilarly\s+situated\b|\bothers\b", lst):
        return None                                  # 'Cierra and Michael Dobard, et al': not every party is named
    ptype, body = role_prefix(lst)
    body = re.sub(r"^(?i:your)\s+", "", body)
    if not body:
        return None
    semi = ";" in body
    pieces: list[str] = []
    for chunk in (re.split(r"\s*;\s*", body) if semi else [body]):
        chunk = re.sub(r"^(?:and|AND)\s+", "", chunk.strip(" ,"))
        if semi:
            chunk = re.sub(r",\s+[a-z][a-z ]*$", "", chunk)    # 'Sybil Hotard, spouse'
        for p in _split_parties(chunk) if chunk else []:
            sm = re.fullmatch(r"([A-Z][a-z]+)\s+(?:and|&)\s+([A-Z][a-z]+(?:\s+[A-Z]\.?)?\s+([A-Z][A-Za-z'’-]+))", p)
            if sm and _person_like(sm.group(2)) and not _person_like(sm.group(1)):
                pieces += [f"{sm.group(1)} {sm.group(3)}", sm.group(2)]   # 'Samantha and Bob McRaney'
            else:
                pieces.append(p)
    pieces = [_ocr_join(p) for p in pieces]
    if not pieces or len(pieces) > MAX_FILER_PARTIES or not all(_party_ok(p) and len(p.split()) >= 2 and _namey(p)
                                                                for p in pieces):
        return None
    out: list[str] = []
    for p in pieces:
        p = _display_party(p)
        if not any(same_party(p, q) for q in out):
            out.append(p)
    return ptype, out, after


NAME_LOWER = {"of", "and", "the", "de", "du", "la", "le", "van", "von", "der", "del", "ex", "rel", "rel.", "d/b/a", "f/k/a",
              "a/k/a", "n/k/a", "dba", "fka", "aka", "et", "for", "in", "on", "at", "y", "da", "di", "des"}


def _namey(p: str) -> bool:
    """Reads as a name and not as prose: at most twelve words, no lower-case word but a particle or connector, no
    paragraph number, no role word."""
    words = p.replace(",", " ").split()
    return (0 < len(words) <= 12 and not any(re.fullmatch(r"\d+\.?|[IVX]+\.", w) for w in words)
            and all(w[0].isupper() or w[0].isdigit() or w.lower().strip(".,") in NAME_LOWER or w[0] in "&'’(" for w in words)
            and not INTRO_ROLE_RE.search(p) and not re.search(r"(?i)\b(?:undersigned|counsel|court)\b", p))


def _intro_side_type(ptype: str, kind: str) -> str:
    """A party type from the opening paragraph; a notice of removal's 'petitioners' are the removing defendants."""
    if kind == "notice_of_removal" and side_of(ptype) in ("", "plaintiff"):
        return "defendant"
    return ptype


# The verb after a list that opens a sentence: '..., LLC (together “Marquette”), file this Opposition'.
FILERS_RE = re.compile(r"[\s,]{0,4}(?:\([^()]{0,80}\)[\s,]{0,4})?(?:(?:hereby|respectfully|jointly)\s+){0,2}"
                       r"(?:files?|submits?|moves?|opposes?|responds?|replies?|answers?|alleges?|complains?)\s+(?:this|these|the|its|their|a|an|as)\b", re.I)
MOVERS_RE = re.compile(r"\W{0,4}(?:by\s+and\s+)?through\s+(?:(?:its|his|her|their)\s+)?(?:undersigned\s+)?(?:counsel|attorneys?)"
                       r"(?:\s+of\s+record)?\W{0,4}(?:(?:hereby|respectfully|jointly)\s+){0,2}(?:moves?|submits?|files?|opposes?)\b", re.I)


def _intro(lines: list[str], kind: str) -> dict:
    """The parties a paper says come into court through its counsel, from its opening paragraph, and a map of party
    names to the roles the paper's text gives them ('plaintiff, the Parish of Plaquemines, and intervenors, the State
    of Louisiana ...'; '... and BP America Production Company (together, "the removing Defendants")'), used only to
    give a side to a party a signature block names. {'parties': [(name, type)], 'counsel': bool, 'roles': [...]}"""
    text = " ".join(x for x in lines if x)[:60000]
    out = {"parties": [], "counsel": False, "roles": []}
    cands = []
    for m in INTRO_LEAD_RE.finditer(text):
        rest = text[m.end(): m.end() + 1200]
        lead = m.group(0).lower()
        rest = re.sub(r"^\s*,?\s*", "", rest)
        counsel = False
        pm = re.match(r"(?i)(?:by\s+and\s+)?through\s+(?:(?:its|his|her|their|the)\s+)?(?:undersigned\s+)?(?:counsel|attorneys?)"
                      r"(?:\s+of\s+record)?\s*,?\s*", rest)
        if pm:
            counsel, rest = True, rest[pm.end():]
        cm = re.match(r"(?i)come\s*s?\b\s*,?\s*", rest)
        if cm:
            rest = rest[cm.end():]
        elif lead.startswith("now into") or lead.startswith("now in"):
            if not INTRO_ROLE_RE.match(rest):
                continue                             # 'NOW INTO COURT' with neither 'come' nor a role: not a list
        got = _intro_list(rest)
        if got:
            cands.append((m.start(), got[0], got[1], counsel or bool(INTRO_COUNSEL_RE.search(got[2][:220])), got[2]))
    for m in INTRO_ROLE_RE.finditer(text):
        mid = bool(m.start()) and not re.search(r"(?:[.:;]\s*|\bthat\s)$", text[max(0, m.start() - 6): m.start()]) \
            and not re.search(r"\b(?:COMPLAINT|PETITION|ANSWER|DAMAGES|RELIEF|DEMAND(?:ED)?|INJUNCTION|REMOVAL)\s*$",
                              text[max(0, m.start() - 16): m.start()]) \
            and not re.fullmatch(r"[^a-z]*[A-Z]{3,}[^a-z]*", text[max(0, m.start() - 30): m.start()])  # a title in capitals
        if mid and not re.search(r",\s*$", text[max(0, m.start() - 4): m.start()]):
            continue                                 # a role word that opens a sentence: 'Plaintiff, JOSEPH HENRY, by ...'
        got = _intro_list(text[m.start(): m.start() + 1500])
        if mid and got and not MOVERS_RE.match(got[2]):
            continue                                 # '..., Defendants A, B, and C, by and through their attorneys, move'
        if got and INTRO_COUNSEL_RE.search(got[2][:220]):
            cands.append((m.start(), got[0], got[1], True, got[2]))
        elif got and not mid and FILERS_RE.match(got[2]):
            # 'Defendants, Marquette Transportation Company, LLC, ... (together “Marquette”), file this Opposition'
            cands.append((m.start(), got[0], got[1], False, got[2]))
    if cands:
        pos, ptype, parties, counsel, after = min(cands, key=lambda c: c[0])
        am = re.match(r"\s*(?:\([^()]{0,80}\)\s*)?,?\s*appearing\s+(?:herein\s+)?as\s+(?:an?\s+)?(?P<r>intervenors?|"
                      r"plaintiffs?|defendants?|claimants?)\b", after, re.I)
        if am and not ptype:
            ptype = norm_party_type(am.group("r"))   # 'comes St. Tammany Parish Government (the "Parish"), appearing as Intervenor'
        ptype = _intro_side_type(ptype, kind)
        out["parties"] = [(p, ptype) for p in parties]
        out["counsel"] = counsel
        end = text.find(after[:60], pos) if after else -1
        out["said"] = text[pos: end if end > pos else pos + 400]   # the opening words that name the parties
        out["roles"] += [(p, ptype) for p in parties if ptype]
    out["roles"] += _alias_roles(text, kind)
    return out


COLLECTIVE_RE = re.compile(r"\(\s*(?:together|collectively)\b[^()]{0,20}?[\"“”](?P<alias>[^\"“”()]{2,60})[\"“”]\s*\)")
CLAUSE_ROLE_RE = re.compile(rf"(?i)(?:^|,?(?<!\s)\s+and\s+|,\s+)(?:the\s+)?(?P<role>(?:removing\s+|intervening\s+|third[-\s]?party\s+)?"
                            rf"(?:plaintiffs?|defendants?|intervenors?|petitioners?|complainants?|claimants?|respondents?))"
                            rf"(?:\s*,\s+|\s+)(?=(?:the\s+)?[A-Z])")


def _alias_roles(text: str, kind: str) -> list[tuple[str, str]]:
    """Roles from a clause that names its parties and closes with '(collectively "Plaintiffs")' or '(together, "the
    removing Defendants")': the role word before each run of names, else the alias's own role word."""
    out = []
    for m in COLLECTIVE_RE.finditer(text):
        am = re.search(r"(?i)\b(plaintiffs?|defendants?|intervenors?|petitioners?|complainants?)\b", m.group("alias"))
        pre = text[max(0, m.start() - 600): m.start()]
        cuts = [0]
        for b in re.finditer(r"[.;:]\s+(?=[A-Z])|\]\s*,\s*", pre):
            prev = pre[: b.start()].rstrip()
            word = re.findall(r"[A-Za-z.]+$", prev)
            w = word[-1].rstrip(".").lower() if word else ""
            if b.group().startswith("]") or prev.endswith((")", "]")) or (w and w not in ABBREV_END and "." not in w
                                                                          and len(w) > 1):
                cuts.append(b.end())                 # a sentence's end, not 'Inc.' or 'U.S.A.'
        clause = re.sub(r"\s*\((?:formerly|f/k/a|d/b/a|now)[^()]*\)", "", pre[cuts[-1]:]).strip(" ,")
        if len(clause) > 450 or cuts[-1] == 0 and len(pre) >= 600:
            continue
        roles = list(CLAUSE_ROLE_RE.finditer(clause))
        segs = []
        if roles and roles[0].start() == 0:
            for i, r in enumerate(roles):
                end = roles[i + 1].start() if i + 1 < len(roles) else len(clause)
                segs.append((norm_party_type(r.group("role")), clause[r.end(): end]))
        elif not roles and am:
            segs.append((norm_party_type(am.group(1)), clause))
        else:
            continue
        rows = []
        for ptype, seg in segs:
            parties = _split_parties(seg)
            if not parties or not all(_party_ok(p) and _namey(p) for p in parties):
                rows = []
                break
            rows += [(p, _intro_side_type(ptype, kind)) for p in parties]
        out += rows
    return out


def _intro_side(party: str, intro: dict) -> str:
    """The side the paper's own text gives a party ('' when it gives none or two)."""
    sides = {side_of(pt) for p, pt in (intro or {}).get("roles", []) if pt and (same_party(p, party)
             or norm_party(p).replace(" ", "") == norm_party(party).replace(" ", ""))}
    return sides.pop() if len(sides) == 1 else ""


def _blocks(lines: list[str]) -> list[tuple[int, int, int]]:
    """Signature blocks as (start, anchor, end) line indexes: from 'Respectfully submitted', a /s/ line, or a line with
    a bar number, to the certificate of service, a verification, a judge's line, or 40 lines."""
    blocks = []
    i, n, in_cert = 0, len(lines), False
    while i < n:
        s = lines[i]
        if CERT_RE.search(s):
            in_cert = True
        if RESP_RE.search(s):
            in_cert = False
        anchor = bool(RESP_RE.search(s))
        if not anchor and not in_cert:
            sm = SLASH_RE.search(s)
            at = _attorney_on_line(s)
            anchor = bool(sm and _person_like(clean(sm.group("name")).split("(")[0].strip(" ,"))) or bool(at and _person_like(at[0]))
        if not anchor:
            i += 1
            continue
        start = i
        if not RESP_RE.search(s):
            for k in range(i - 1, max(-1, i - 4), -1):
                if lines[k] and _firm_like(lines[k]):
                    start = k
                elif lines[k]:
                    break
        j, seen = i + 1, 0
        while j < n and seen < 40:
            t = lines[j]
            if STOP_RE.search(t) or JUDGE_RE.search(t) or CERT_RE.search(t) or RESP_RE.search(t):
                break                        # another 'Respectfully submitted' opens the next party's block
            # Lawyers' names, emails, telephones, and addresses do not count toward the limit, so a block of several
            # firms reaches the 'Counsel for' line that closes it.
            if t and not (is_contact_line(t) or is_address_line(t) or SLASH_RE.search(t) or _attorney_on_line(t)):
                seen += 1
                if len(t) > 90 and len(re.findall(r"\b[a-z]{3,}\b", t)) >= 8 and j - i > 3:
                    break
            j += 1
        blocks.append((start, i, j))
        i = j
    return blocks


DANGLING_RE = re.compile(r"(?:,|&|\band|\bof|\bthe|\bfor|\bd/b/a|\bf/k/a|\bex\s+rel\.?|(?<![A-Za-z])[A-Z]\.)\s*$", re.I)


def _plain(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", _ascii(clean(s)).lower()))


HYPHEN_BREAK_RE = re.compile(r"(?<=[A-Za-z])-[ \t]*+$")


def _rep_wraps(who: str, nxt: str, head: str, after: str = "") -> bool:
    """Whether the next line continues a 'Counsel for' line: the line ends mid-name ('Department of', 'Joseph P.'), or
    the two lines together give a name the first page also gives ('Torrent Gulf' + 'Coast III, LLC'). `after` is the
    line below the next one."""
    if (re.search(r"(?i)\bNos?\.\s*$", who or "") and re.match(r"[A-Z]{0,4}\s?-?\s?\d", nxt or "")) \
            or (re.search(r"(?i)\bNos?\.\s*[A-Z0-9]{1,8}\s-\s*$", who or "") and re.match(r"\d", nxt or "")):
        return True                                  # 'Attorneys for all Insurers on Account Policy No.' / '840553: ...'
    if HYPHEN_BREAK_RE.search(who or "") and re.match(r"[A-Za-z]", nxt or ""):
        return True                                  # 'ATTORNEYS FOR PETITIONERS-IN-' / 'LIMITATION, MAGNOLIA FLEET, LLC AND'
    if re.fullmatch(r"(?i)\s*-*\s*(?:and|&)\s*-*\s*", nxt or "") and re.match(r"\s*-", nxt or ""):
        return False                                 # 'Counsel for Albert L. Bossier, Jr.' / '-And-': the next firm's block
    if re.fullmatch(r"(?i)\s*(?:and|&)\s*", nxt or ""):
        # 'Attorneys for Perry Francis Lartigue' / 'and' / 'THE KNOLL LAW FIRM, LLC' / 'JEROLD EDWARD KNOLL (#2214)': the
        # 'and' joins a co-counsel firm's block, not a second client, unless the paper above names that firm as a party.
        if not after or (_firm_like(after) and f" {_plain(after.split(',')[0])} " not in f" {head} "):
            return False
        return _rep_wraps(who + " and", after, head)
    if re.search(r"(?i)\b(?:counter|cross|third)[-\s]?(?:claim|party)?\s*$", who or "") \
            and re.match(r"(?i)(?:defendants?|plaintiffs?|claimants?|respondents?)\b", nxt or ""):
        return True                                  # 'Plaintiff and Counter-Claim' / 'Defendant, Liberty Mutual ...'
    if re.fullmatch(r"(?i)\s*(?:company|co\.|inc\.?|incorporated|corporation|corp\.?|l\.?l\.?c\.?|l\.?l\.?p\.?|ltd\.?)\s*",
                    nxt or "") and who and not re.search(r"[.;:]\s*$", who):
        return True                                  # '... Liberty Mutual Insurance' / 'Company'
    if not nxt or is_address_line(nxt) or is_contact_line(nxt) or SLASH_RE.search(nxt) or REP_RE.match(nxt) \
            or _attorney_on_line(nxt) or len(nxt.split()) > 16 or CERT_RE.search(nxt) or STOP_RE.search(nxt) \
            or re.match(r"(?i)please\b", nxt):          # a note to the clerk: Please Hold Service, PLEASE SERVE
        return False
    # A list of names that runs on over several lines ('Counsel for Defendants Jeffrey Martin Landry,' / 'Elizabeth Murrill,
    # Cade Brumley, Conrad Appel, Judy' / 'Armstrong, Kevin Berken, ...' / 'Hollis, ..., and Ronnie' / 'Morris'): the text
    # so far lists three or more names, does not end with a period or a finished 'and' clause, and the next line goes on
    # with capitalized words. A firm's line, or a line in capitals under a list that is not, ends the list.
    if who.count(",") >= 2 and not re.search(r"[.;:]\s*$", who) \
            and not re.search(r"\b(?:and|AND|&)\s+(?:the\s+)?[A-Z][\w.'’-]*(?:\s+[A-Z][\w.'’-]*)+,?\s*$", who) \
            and re.fullmatch(r"(?:and\s+)?[A-Z][\w.'’-]*(?:,?\s+(?:and\s+|&\s+)?[A-Z][\w.'’-]*)*,?", nxt) \
            and not _firm_like(nxt) and not (nxt.isupper() and not who.isupper()):
        return True
    if len(nxt.split()) > 10:
        return False
    if not who or DANGLING_RE.search(who) or (re.match(r"^(?:and|AND|&)\s+[A-Z][^,;:\d]*$", nxt) and len(nxt.split()) <= 8):
        return True                                  # 'Chevron Pipeline Company' / 'and The Texas Company'
    if re.match(r"^(?:and|AND|&)\s+[A-Z][A-Za-z]", nxt) and re.search(r"\d\s*$", who):
        return True                                  # '... Certificate No. AMR-36854-07' / 'and HDI Global Specialty SE, ...'
    # The next line's first words finish a name the paper gives above ('Attorneys for Louisiana Children's Medical' /
    # 'Center, Inc. and West Jefferson Holdings,'; the caption names 'Louisiana Children's Medical Center, Inc.').
    tail = re.sub(r"(?i)^(?:the\s+)?(?:plaintiffs?|defendants?)\s+", "", re.split(r",|\sand\s", who)[-1].strip())
    for n in (1, 2, 3):
        lead = " ".join(nxt.split(",")[0].split()[:n])
        done = _plain(tail + " " + lead)
        if head and tail and len(done.split()) >= 3 and f" {done} " in f" {head} ":
            return True                              # 'General Health System, Baton' / 'Rouge General Medical Center, ...'
    joined = _plain(who.split(",")[-1] + " " + nxt) if "," in who else _plain(re.sub(r"(?i)^(?:the\s+)?(?:plaintiffs?|"
                                                                                      r"defendants?)\s+", "", who) + " " + nxt)
    last = _plain(re.sub(r"(?i)^(?:the\s+)", "", re.split(r"(?i)\s(?:and|&)\s", who)[-1]) + " " + nxt)
    return bool(head) and any(len(j) > 8 and len(j.split()) >= 2 and f" {j} " in f" {head} " for j in (joined, last))


def _block_entries(lines: list[str], a: int, b: int, head: str = "") -> tuple[list[dict], list[tuple[int, dict]], list[tuple[int, str]]]:
    """Attorneys, representation lines, and firm lines in one block. `head` is the first page's text, read to tell
    whether a 'Counsel for' line continues on the next line."""
    atts: list[dict] = []
    reps: list[tuple[int, dict]] = []
    firms: list[tuple[int, str]] = []
    carry = None
    k = a
    while k < b:
        s = lines[k]
        if not s:
            k += 1
            continue
        rm = REP_RE.match(s) or FOR_HEAD_RE.match(s)
        if not rm and ROLE_HEAD_RE.match(s):
            # 'DEFENDANT STAR V PARTNERS LLC' / 's/ Laura E. Carlisle' / ...: the client, by role and name, heads the block
            # it stands over, whatever 'Attorneys for' line a later block carries.
            nxt = next((lines[q] for q in range(k + 1, min(b, k + 3)) if lines[q]), "")
            info = _parse_rep(s) if SLASH_RE.search(nxt) or re.match(r"(?i)\s*by\s*:", nxt) else {}
            if info.get("ok") and info.get("parties"):
                # It governs down to the next 'AND' between blocks, or the next representation line.
                until = next((q for q in range(k + 1, b) if re.fullmatch(r"(?i)\s*-*\s*(?:and|&)\s*-*\s*", lines[q])
                              or REP_RE.match(lines[q]) or FOR_HEAD_RE.match(lines[q]) or ROLE_HEAD_RE.match(lines[q])), b)
                reps.append((k, dict(info, line=clean(s), cols=False, mixed=False, head=True, until=until)))
                k += 1
                continue
        if not rm and re.match(r"^\s*For\s+(?:the\s+)?[A-Z]", s) and k + 1 < b and lines[k + 1].endswith(":") and len(s) < 150:
            rm = FOR_HEAD_RE.match(s + " " + lines[k + 1])
            if rm:
                k += 1
        if rm:
            who, full = rm.group("who"), s
            # 'Counsel for Plaintiffs Rhett E. King #23811': the next column's lawyer, with a bar number, on the same line.
            tail = COL_LAWYER_RE.search(who)
            if tail and _person_like(tail.group("n")):
                atts.append({"name": _att_name(tail.group("n")), "bar": tail.group("bar"), "roles": [], "idx": k, "line": s,
                             "signer": False})
                who = who[: tail.start()]
            for _ in range(14):
                if k + 1 < len(lines) and _rep_wraps(who.strip(), lines[k + 1], head,
                                                     lines[k + 2] if k + 2 < len(lines) else ""):
                    gap = "" if HYPHEN_BREAK_RE.search(who) else " "      # 'PETITIONERS-IN-' / 'LIMITATION, ...'
                    who = (who.rstrip() + gap + lines[k + 1]).strip()
                    full = full.rstrip() + gap + lines[k + 1]
                    k += 1
                else:
                    break
            # Two columns side by side: 'Attorney for Plaintiff Attorney for Plaintiff' (one client, two lawyers) or
            # 'Attorneys for City of Hammond, Attorneys for Craig Dunn' (a client for each column).
            parts = [t.strip(" ,;") for t in re.split(r"(?i)(?<!\s)\s++(?=(?:attorneys?|counsel)\s+(?:of\s+record\s+)?for\b)", who)]
            parts = [t for t in parts if t]
            cols = mixed = False
            if len(parts) > 1:
                bare = {_plain(re.sub(r"(?i)^(?:attorneys?|counsel)\s+(?:of\s+record\s+)?for\s+", "", t)) for t in parts}
                who, cols, mixed = parts[0], True, len(bare) > 1
            info = _parse_rep(who)
            if info.get("ok"):
                reps.append((k, dict(info, line=clean(full), cols=cols, mixed=mixed)))
            k += 1
            continue
        if is_contact_line(s) or is_address_line(s):
            k += 1
            continue
        sm = SLASH_RE.search(s)
        found = _attorney_on_line(s)
        if sm and not found:
            nm = clean(sm.group("name"))
            bm = BAR_RE.search(nm)
            nm = _att_name((nm[: bm.start()] if bm else nm).strip(" ,;:("))
            if _person_like(nm):
                atts.append({"name": nm, "bar": bar_of(bm) if bm else "", "roles": [], "idx": k, "line": s,
                             "signer": True})
        elif not found and _two_names(s):
            for nm in _two_names(s):                 # 'GARTH J. RIDGE William G. Cherbonnier, Jr.': two columns
                atts.append({"name": nm, "bar": "", "roles": [], "idx": k, "line": s, "signer": False, "plain": True,
                             "cols": True})
        elif found:
            name, bar, roles = found
            above = lead = ""
            # 'LUGENBUHL, WHEATON, PECK,   JOSEPH P. BRIGGETT (#33029)': a firm's first line in the left column, the
            # lawyer in the right.
            fl = FIRM_LEAD_RE.match(name or "")
            if fl and _person_like(name[fl.end():]) and len(name[fl.end():].split()) >= 2:
                lead, name = fl.group().strip(), name[fl.end():]
            # 'Andre G. Coudrain (#1789)  Mark E. Hanna (#19336)': a second lawyer beside the first, in the next column.
            marks = list(BAR_RE.finditer(s))
            second = _attorney_on_line(s[marks[0].end():].lstrip(" )]")) if len(marks) > 1 and name else None
            if second and second[0] and _person_like(second[0]) and not same_person(second[0], name):
                atts.append({"name": second[0], "bar": second[1], "roles": second[2], "idx": k, "line": s,
                             "signer": False, "cols": True})
            if not name and k > a:
                # 'SAMUEL T. BRANDAO' / 'Bar No. 34456'; 'Dawn Adams Wheelahan' / 'Trial Counsel' / 'La. Bar No. 19263'
                prev = next((lines[q] for q in range(k - 1, max(a - 1, k - 4), -1) if lines[q]
                             and not re.fullmatch(r"(?i)\s*(?:trial\s+(?:counsel|attorney)|lead\s+counsel|t\.?\s?a\.?)\s*",
                                                  lines[q]) and not OFFICIAL_TITLE_RE.fullmatch(lines[q])), "")
                raw_prev = prev
                prev = _att_name(prev)               # 'Kyle Schonekas (T.A.)' / 'La. Bar Roll No. 11817'
                same = next((x for x in atts if _person_like(prev) and same_person(prev, x["name"])), None)
                if same and bar and not same["bar"]:
                    same["bar"] = bar                # the signer's bar number on the line below the name
                elif _person_like(prev) and not same:
                    name = prev
                    above = raw_prev
            # 'Jeffrey Sandman D. Gill Sperlein LA Bar No. 39073 CA Bar No. 172887': two names, then their two bar
            # numbers in the same order.
            pair = _name_pair(name) if len(marks) == 2 and name and not (second and _person_like(second[0] or "")) else None
            if pair:
                name, two = pair
                head = _attorney_on_line(s[: marks[1].start()])
                roles = head[2] if head else [r for r in roles if "pro hac" not in r]
                tail = _attorney_on_line(s[marks[0].end():].lstrip(" )]"))
                atts.append({"name": two, "bar": bar_of(marks[1]), "roles": tail[2] if tail else [], "idx": k,
                             "line": f"{above} {s}" if above else s, "signer": False, "pair": 2})
            if not name and "pro hac vice" in roles:
                carry = (k, roles)                   # 'pro hac vice pending' above the name it marks
            if _person_like(name):
                if carry and 0 < k - carry[0] <= 2:
                    roles = list(dict.fromkeys(roles + carry[1]))
                carry = None
                atts.append({"name": name, "bar": bar, "roles": roles, "idx": k,
                             "line": f"{above} {s}" if above else s, "signer": False, "firm_lead": lead,
                             **({"pair": 1} if pair else {})})
        elif _firm_like(s):
            firms.append((k, s))
        k += 1
    atts += _plain_attorneys(lines, a, b, atts, firms)
    atts.sort(key=lambda x: x["idx"])
    for idx in [q for q in range(a, b) if JUDGE_RE.search(lines[q])]:
        atts = [x for x in atts if not 0 < idx - x["idx"] <= 2]
    # '*Pro hac vice forthcoming' as a footnote to names marked with an asterisk.
    if any(re.match(r"(?i)^\W*\*+\s*(?:motion\s+for\s+|application\s+for\s+)?(?:admission\s+)?(?:pro\s+hac\s+vice|phv)\b.*"
                    r"\b(?:pending|forthcoming|to\s+be\s+filed|anticipated)", lines[q]) for q in range(a, min(b + 6, len(lines)))):
        starred = [lines[q] for q in range(a, b) if re.search(r"\*\s*$", lines[q]) and len(lines[q]) < 80]
        for x in atts:
            if "*" in x["line"] or any(same_person(re.sub(r"[\s*,]+$", "", t), x["name"]) for t in starred):
                x["roles"] = list(dict.fromkeys(x["roles"] + ["pro hac vice", "pro hac vice pending"]))
    return atts, reps, firms


def _two_names(s: str):
    """'GARTH J. RIDGE William G. Cherbonnier, Jr.' -> ('Garth J. Ridge', 'William G. Cherbonnier, Jr.'): a name in
    capitals and a name in mixed case side by side on one line, each a person's name with an initial or three words."""
    m = re.fullmatch(r"([A-Z][A-Z.'’-]*(?:\s+[A-Z][A-Z.'’-]*){1,4})\s+([A-Z][a-z][\w.'’-]*(?:\s+[A-Z][\w.'’-]*){1,4}"
                     r"(?:,\s*(?:Jr|Sr|II|III|IV)\.?)?)", clean(s or "")[:120])
    if not m:
        return None
    one, two = m.group(1), m.group(2)
    if not one.isupper() or two.isupper() or not all(_person_like(x) for x in (one, two)) or _firm_like(one):
        return None
    if not all(re.search(r"(?<![A-Za-z])[A-Z]\.(?=\s)", x) or len(x.split()) >= 3 for x in (one, two)):
        return None
    return display_name(one), two


def _plain_attorneys(lines: list[str], a: int, b: int, atts: list[dict], firms: list[tuple[int, str]]) -> list[dict]:
    """Lawyers listed without a bar number in a block that names a firm: 'ST. MARTIN & BOURQUE, LLC' / 'Joseph G.
    Jevic III' / 'Charles C. Bourque, Jr.' / address. A name counts when it stands in one run of names, contact lines,
    and lawyers' lines that touches the firm line or a lawyer's line and ends at an address or contact line."""
    if not firms:
        return []
    known = {x["idx"] for x in atts}
    firm_idx = {k for k, _ in firms}

    def name_line(q: int) -> bool:
        t = re.sub(r"\s*\*+$", "", lines[q])       # 'Christian T. Kemnitz*': the footnote mark of proposed counsel
        nxt = next((lines[k] for k in range(q + 1, min(b, q + 3)) if lines[k]), "")
        # A person's name with an initial ('Joseph G. Jevic III'), no comma but before a suffix, and not the head of a
        # wrapped firm name or a public official's name above the title ('LIZ MURRILL' / 'ATTORNEY GENERAL').
        return (bool(t) and q not in known and len(t) < 60 and _person_like(t) and not _firm_like(t)
                and bool(re.search(r"(?<![A-Za-z])[A-Z]\.(?=\s)", t))
                and not re.search(r",(?!\s*(?:Jr|Sr|II|III|IV|V)\b\.?\s*$)", t) and not re.search(r"[,&]\s*$", t)
                and not REP_RE.match(t) and not OFFICIAL_TITLE_RE.fullmatch(t) and not PRO_SE_RE.search(t)
                and not _two_names(t) and not (_name_pair(t) and BAR_RE.search(nxt))
                and not OFFICIAL_TITLE_RE.fullmatch(nxt) and not re.match(r"\s*&", nxt))

    def again(q: int) -> bool:
        """The signer's name typed again in the run: 'By: /s/ Sarah Weber' / 'Christian T. Kemnitz*' / 'Sarah Weber*'."""
        t = re.sub(r"\s*\*+$", "", lines[q])
        return len(t) < 60 and _person_like(t) and any(same_person(t, x["name"]) for x in atts)

    out: list[dict] = []
    q = a
    while q < b:
        if not name_line(q):
            q += 1
            continue
        run = [q]                                    # a run of name lines, with contact and blank lines between
        r = q + 1
        while r < b and (name_line(r) or not lines[r] or is_contact_line(lines[r]) or again(r)):
            if name_line(r):
                run.append(r)
            r += 1
        prev = next((k for k in range(q - 1, max(a - 1, q - 4), -1) if lines[k] and not is_contact_line(lines[k])), None)
        ends = r < b and (is_address_line(lines[r]) or is_contact_line(lines[r - 1]) or r in firm_idx or r in known
                          or bool(REP_RE.match(lines[r])))
        touches = (prev is not None and (prev in firm_idx or prev in known or bool(SLASH_RE.search(lines[prev])))) \
            or (r < b and (r in firm_idx or r in known))
        if ends and touches and len(run) <= 6:
            for k in run:
                nm = _att_name(lines[k])
                if not any(same_person(nm, x["name"]) for x in atts + out):
                    out.append({"name": nm, "bar": "", "roles": [], "idx": k, "line": lines[k], "signer": False,
                                "plain": True})
        q = r
    return out


def _rep_closes_group(lines: list[str], a: int, rep: tuple[int, dict]) -> bool:
    """Whether a block's first 'Attorneys for' line closes a group of lawyers above it: the nearest line above is a
    contact or address line ('nick@...' / 'ATTORNEYS FOR PLAINTIFF, ...'), so a block whose first lawyers the reader
    did not take still reads its representation lines as following their lawyers. A head ('For Plaintiff:') opens."""
    k, info = rep
    if info.get("head") or FOR_HEAD_RE.match(info.get("line") or ""):
        return False
    q, stop = k, max(a, k - 15)
    while q > stop and lines[q] and not (is_contact_line(lines[q]) or is_address_line(lines[q])):
        q -= 1                                   # up past the line's own wrapped lines
    above = next((lines[t] for t in range(q, max(a - 1, q - 4), -1) if lines[t]), "")
    return bool(above) and (is_contact_line(above) or is_address_line(above))


def _assign(items: list[int], reps: list[tuple[int, dict]], att_first: bool):
    """Which representation line governs each attorney: one line governs all; with several, the next one below when
    the block lists attorneys first, else the nearest one above."""
    if not reps:
        return [None for _ in items]
    if len(reps) == 1:
        return [reps[0] for _ in items]
    out = []
    for idx in items:
        above = next((r for r in reversed(reps) if r[0] < idx), None)
        if above is not None and above[1].get("head") and idx < above[1].get("until", idx + 1):
            out.append(above)                    # a client heading the block governs the lawyers below it
        elif att_first:
            out.append(next((r for r in reps if r[0] > idx and not r[1].get("head")), None))
        else:
            out.append(next((r for r in reversed(reps) if r[0] < idx and not r[1].get("head")), None))
    return out


TAIL_FIRM_RE = re.compile(r"(?<![A-Z'’-])[A-Z][A-Z'’-]++(?: [A-Z][A-Z'’-]++)?+,? (?:L\.?L\.?[PC]|P\.?L\.?L\.?C|A\.?P\.?L\.?C|P\.?C|L\.?C)\.?")


def _firm_wrap_head(prev: str, line: str) -> bool:
    """Whether `prev` is the first line of a firm name that wraps onto `line` ('PUSATERI, JOHNSTON, GUILLOT &' over
    'GREENBAUM, LLC'; 'CHEHARDY SHERMAN WILLIAMS' over 'RECILE & HAYES, LLP')."""
    if not prev or re.search(r"\d|@|/s/", prev) or is_address_line(prev) or is_contact_line(prev) or REP_RE.match(prev) \
            or RESP_RE.search(prev) or _attorney_on_line(prev) or len(prev) > 70 or re.search(r"(?i)\bat\s+law\b", prev):
        return False
    if re.search(r"(?:,|&|\band)\s*$", prev) or line.lstrip().startswith("&"):
        return True
    words = prev.split()
    letters = [c for c in prev if c.isalpha()]
    caps = "." not in prev and bool(letters) and all(c.isupper() for c in letters)
    # 'GORDON & REES SCULLY' over 'MANSUKHANI, LLP': a line of one or two surnames and the entity's suffix ends the name
    # the line above begins.
    if caps and len(words) >= 2 and not FIRM_MARK_RE.search(prev.replace("&", " ")) and TAIL_FIRM_RE.fullmatch(line.strip()):
        return True
    return len(words) >= 3 and caps and not FIRM_MARK_RE.search(prev)


def _firm_at(lines: list[str], k: int, a: int, b: int) -> str:
    s = lines[k]
    if k + 1 < b and re.search(r"(?:,|&|\band)\s*$", s) and lines[k + 1] and _firm_like(lines[k + 1]) is not None \
            and not is_address_line(lines[k + 1]) and not is_contact_line(lines[k + 1]) and not _attorney_on_line(lines[k + 1]) \
            and not REP_RE.match(lines[k + 1]) and len(lines[k + 1]) < 70:
        s = s + " " + lines[k + 1]
    elif k - 1 >= 0 and (k - 1 >= a or s.lstrip().startswith("&")) and _firm_wrap_head(lines[k - 1], s):
        s = lines[k - 1] + " " + s                   # '& DUNBAR, L.L.C.' finishes the line above, in the block or not
    return s


OFFICIAL_TITLE_RE = re.compile(r"(?i)(?:(?:special|assistant|deputy|senior|chief|first)\s+){0,3}(?:united\s+states\s+"
                               r"attorney|u\.\s?s\.\s+attorney|attorneys?\s+general|trial\s+attorneys?|district\s+attorney|"
                               r"parish\s+attorney|city\s+attorney|general\s+counsel)s?")
FIRM_KIND_RE = re.compile(r"(?i)(?:an?\s+)?(?:professional\s+)?(?:law\s+)?(?:corporation|limited\s+liability\s+"
                          r"(?:company|partnership)|partnership(?:\s+of\s+professional\s+(?:law\s+)?corporations)?)\.?")


def _bar_only(t: str) -> bool:
    """A line that holds a bar number and no name: 'La. Bar Roll No. 32269', 'Bar No. 26605'."""
    m = BAR_RE.search(t)
    return bool(m) and not re.search(r"[A-Za-z]{2}", t[: m.start()].replace("Bar", "").replace("La", "")) \
        and not re.search(r"[A-Za-z]{3}", t[m.end():])


def _sig_noise(t: str) -> bool:
    """A line of a signature block that says nothing about the firm: blank, contact, '/s/', page number, a rule, a bar
    number alone, or an OCR crumb of three characters or fewer ('ty(')."""
    return (not t or is_contact_line(t) or bool(SLASH_RE.search(t)) or bool(re.fullmatch(r"\d{1,3}", t))
            or _bar_only(t) or (len(t) <= 3 and not re.fullmatch(r"(?i)(?:llc|llp|plc|apc|inc|ltd|l\.?c\.?|jr\.?|sr\.?)", t))
            or bool(re.fullmatch(r"[_\-–—=.\s]{3,}", t)) or bool(re.match(r"(?i)^by\s*:?\s*$", t))
            or bool(PHV_MARK_RE.fullmatch(t)) or bool(TA_RE.fullmatch(t)) or bool(re.fullmatch(r"(?i)of\s+counsel", t)))


def _firm_first_groups(lines: list[str], a: int, idxs: list[int]) -> dict:
    """For each lawyer's line, whether the lawyer's group of names follows its firm. Lawyers on lines with only blank,
    contact, or signature lines between them are one group. A group follows its firm when a firm line stands between
    it and the group above, other than the firm line directly under the group above (that firm is the upper group's)."""
    out: dict = {}
    groups: list[list[int]] = []
    for i in sorted(idxs):
        if groups and all(_sig_noise(lines[q]) or q in idxs for q in range(groups[-1][-1] + 1, i)):
            groups[-1].append(i)
        else:
            groups.append([i])
    prev_end = None
    for g in groups:
        start = a if prev_end is None else prev_end + 1
        span = [q for q in range(start, g[0]) if not _sig_noise(lines[q]) and not REP_RE.match(lines[q])]
        if prev_end is not None:
            for n, q in enumerate(span):
                t = lines[q]
                if is_address_line(t) or REP_RE.match(t) or re.fullmatch(r"(?i)[-*_\s]*and[-*_\s]*", t):
                    break                            # past the upper group's own lines
                if _firm_like(t):
                    span = span[n + 1:]              # the upper group's firm, under its names
                    break
        flag = any(_firm_like(lines[q]) for q in span)
        for i in g:
            out[i] = flag
        prev_end = g[-1]
    return out


DOMAIN_RE = re.compile(r"@\s?([A-Za-z0-9-]{2,40})\.")
DOMAIN_DROP = {"and", "the", "llc", "llp", "lc", "law", "firm", "group", "pc", "apc", "aplc", "plc", "pllc", "of"}


def _domain_firm(t: str, domains: set) -> str:
    """A line that names no firm by its form ('TAGGART MORTON', no LLC) but matches the email domain the block gives
    ('pstaub@taggartmorton.com'): the firm. A person's name or anything else on the line is never read this way."""
    if not domains or not t or len(t) > 60 or re.search(r"[\d@/:;()]", t) or is_address_line(t) or is_contact_line(t) \
            or REP_RE.match(t) or RESP_RE.search(t) or OFFICIAL_TITLE_RE.fullmatch(t) or not 1 <= len(t.split()) <= 5:
        return ""
    words = re.findall(r"[a-z0-9]+", _ascii(t).lower())
    key, key2 = "".join(words), "".join(w for w in words if w not in DOMAIN_DROP)
    for d in domains:
        d = d.lower()
        if len(d) >= 6 and len(key2) >= 6 and (d in (key, key2) or d.startswith(key2) or key2.startswith(d) and len(d) >= 8):
            return t
    return ""


def _firm_for(lines: list[str], idx: int, a: int, b: int, att_idx: set, firm_first: bool, name: str = "") -> str:
    """The firm of the attorney on line `idx`. A block that names its firm before its lawyers ('Respectfully submitted,
    / KEAN MILLER LLP / address / /s/ Jane Doe / Jane Doe (#12345)') gives the nearest firm line above, past the
    signature, address, and contact lines, and stops at another group's lawyer. The first firm line directly below the
    lawyer's group comes first in either layout; in a block that lists lawyers first the search above stops at an
    address. A line 'Attorney at Law' ends the search below: a sole practitioner has no firm."""
    domains = {m.group(1) for q in range(max(0, a - 3), min(len(lines), b + 6)) for m in DOMAIN_RE.finditer(lines[q])}
    domains = {d for d in domains if not any(same_person(lines[q], d) for q in att_idx)}

    def skip(q: int) -> bool:
        return q in att_idx or _sig_noise(lines[q])

    def own(t: str) -> bool:
        """The lawyer's own name, or a lawyer's of the block, typed again."""
        return _person_like(t) and (same_person(t, name) or any(same_person(_att_name(lines[q]), t) for q in att_idx))

    def down() -> str:
        q, persons = idx + 1, 0
        while q < b and q <= idx + 40:
            t = lines[q]
            if skip(q):
                q += 1
                continue
            nxt = lines[q + 1] if q + 1 < b else ""
            if re.search(r"[,&]\s*$", t) and nxt and _firm_like(nxt) and not is_address_line(nxt) \
                    and not is_contact_line(nxt) and len(t) < 60:
                return t + " " + nxt
            if re.search(r",\s*$", t) and name and same_person(t.rstrip(" ,"), name) \
                    and re.fullmatch(r"(?i)(?:an?\s+)?attorneys?\s+at\s+law,?\s+(?:a\s+)?(?:professional\s+)?(?:law\s+)?"
                                     r"(?:l\.?\s?l\.?\s?c|a?\.?\s?p\.?\s?l?\.?\s?c|l\.?\s?l\.?\s?p|corporation)\.?", nxt):
                return t + " " + nxt                 # 'Kenneth C. Bordes,' / 'Attorney at Law, LLC': his own firm
            dom = "" if own(t) else _domain_firm(t, domains)
            if dom:                                  # 'TAGGART MORTON' over the address, 'pstaub@taggartmorton.com'
                if q + 1 < b and _firm_like(lines[q + 1]) and _firm_wrap_head(t, lines[q + 1]):
                    return t + " " + lines[q + 1]    # 'BARRASSO USDIN KUPPERMAN' / 'FREEMAN & SARVER, L.L.C.'
                return dom
            if OFFICIAL_TITLE_RE.fullmatch(t):
                q += 1                               # 'Special Assistant Attorney General' / 'Faircloth, Melton ..., LLC'
                continue
            if persons < 4 and len(t) < 60 and _person_like(t) and not _firm_like(t):
                persons += 1                         # the signer's name typed again, or a colleague without a bar number
                q += 1
                continue
            if re.search(r"(?i)\battorneys?\s+at\s+law\b", t) and not _firm_like(t):
                return ""
            if _firm_like(t):
                return _firm_at(lines, q, a, b)
            if q + 1 < b and _firm_wrap_head(t, lines[q + 1]) and _firm_like(lines[q + 1]):
                return t + " " + lines[q + 1]
            return ""
        return ""

    def up() -> str:
        q, past_rep, crossed, persons = idx - 1, False, False, 0
        while q >= max(0, a - 6) and q >= idx - 40:   # a firm line may stand just above the block's first lawyer
            t = lines[q]
            if (past_rep or crossed) and q in att_idx:
                return ""                            # another group's lawyer
            if skip(q):
                q -= 1
                continue
            if is_address_line(t):
                if not firm_first:
                    return ""
                crossed = True
                q -= 1
                continue
            if REP_RE.match(t) and not past_rep:
                past_rep = True                      # 'FIRM, LLC' / 'Attorney for Plaintiff' / '/s/ Name'
                q -= 1
                continue
            if (re.search(r"(?i)\bat\s+law\b", t) and len(t.split()) <= 6 and not _firm_like(t)) or FIRM_KIND_RE.fullmatch(t):
                q -= 1                               # 'AVERILL & REANEY' / 'ATTORNEYS AT LAW LLC' (OCR 'ArroRNEYs AT LAw')
                continue
            if _firm_like(t):
                return _firm_at(lines, q, min(a, q), b)
            dom = "" if own(t) else _domain_firm(t, domains)
            if dom:
                return dom
            if persons < 4 and len(t) < 60 and _person_like(t):
                persons += 1                         # 'CHALOS & CO, PC' / 'George M. Chalos' / 'Pro Hac Vice ...'
                q -= 1
                continue
            return ""
        return ""

    return down() or up()


def _merge_attorneys(atts: list[dict]) -> list[dict]:
    """The /s/ signer and the same lawyer's bar-number line are one attorney; the bar-number line's name is kept."""
    out: list[dict] = []
    for x in sorted(atts, key=lambda r: (r["signer"], r["idx"])):
        same = next((y for y in out if same_person(x["name"], y["name"])), None)
        if same:
            same["bar"] = same["bar"] or x["bar"]
            same["roles"] = list(dict.fromkeys(same["roles"] + x["roles"]))
            continue
        out.append(dict(x))
    return sorted(out, key=lambda r: r["idx"])


def parse_signature_text(pages, case, doc, date="", url="", kind="", attachment=0, parties=None) -> list[dict]:
    """Evidence from the signature blocks of a paper filed in the case. High when the block names the party ('Counsel
    for Waffle House, Inc.') and the CM/ECF stamp matches the case; medium when it names a side only, when the stamp is
    not read, or in an attachment; low for papers of another court (a state-court petition attached to a notice of
    removal) and for a lawyer with neither party nor side. Court papers give nothing. `parties` (names, or dicts with
    'name' and 'side') lets a side-only block name the party when exactly one party of that side fits."""
    pages = [str(p or "") for p in (pages or [])][:80]
    if not pages:
        return []
    c = norm_case(case)
    stamps = [s for p in pages for s in cmecf_stamps(p)]
    if c and any(s["case"] != c for s in stamps):
        return []                                    # another case's header anywhere: a filing copied from that case
    stamp_ok = bool(c) and any(s["case"] == c for s in stamps)
    info = classify_document(pages[0])
    if info["kind"] == "other" and len(pages) > 1:
        info = classify_document(pages[0] + "\n" + pages[1])
    if info["court_paper"] or kind in ("order", "opinion", "minute_entry"):
        return []
    k = kind if kind and kind != "other" else info["kind"]
    first_lines = [x for x in (clean(y) for y in pages[0].splitlines()) if x and not STAMP_LINE_RE.search(x)]
    head = " ".join(first_lines[:8]).upper()
    other_court = info["state_court"] or k == "state_petition" or (
        FEDERAL_HEAD_RE.search(head) and OTHER_DISTRICT_RE.search(head) and "EASTERN DISTRICT OF LOUISIANA" not in head)
    att = _int(attachment) or 0
    cap = "low" if other_court else "medium" if (att or not stamp_ok) else "high"
    kind_side = {"complaint": "plaintiff", "amended_complaint": "plaintiff", "state_petition": "plaintiff",
                 "notice_of_removal": "defendant", "answer": "defendant"}.get(k, "")
    # 'IN THE MATTER OF THE COMPLAINT OF RO BOATS, LLC ... PETITIONING FOR EXONERATION FROM OR LIMITATION OF LIABILITY' /
    # 'ANSWER TO LIMITATION COMPLAINT, CLAIM, AND CROSS-CLAIM OF ETHAN WOODMAN': a claimant's answer, not a defendant's.
    limitation = k == "answer" and bool(LIMITATION_CASE_RE.search(" ".join(first_lines[:40])))
    if limitation:
        kind_side = "other"
    lines = _doc_lines(pages)
    base = {"doc": str(doc or ""), "date": str(date or "")[:10], "url": str(url or ""), "source_type": "document_signature"}
    out: list[dict] = []
    blocks = _blocks(lines)
    intro = _intro(lines[: min(blocks[0][0] if blocks else len(lines), 400)], k)
    if limitation:
        intro["kind_type"] = "claimant in limitation"
    titles = " ".join(_title_lines(first_lines[:40]))
    # An amicus paper's 'Counsel for' parties are amici, unless the title opposes the amicus filing.
    intro["amicus"] = bool(re.search(r"\bAMIC(?:US|I)\b", titles)) and not re.search(
        r"\b(?:OPPOSITION|OPPOSE|RESPONSE|REPLY|OBJECTION)\b", titles)
    reps_in_doc = 0
    for a, anchor, b in blocks:
        reps_in_doc += sum(1 for q in range(a, b) if REP_RE.match(lines[q]) or FOR_HEAD_RE.match(lines[q]))
    intro["blocks"] = len(blocks)
    intro["reps"] = reps_in_doc
    intro["as_to_form"] = any(re.search(r"(?i)\b(?:approved|agreed|consented?)\s+(?:as\s+)?to\s+(?:form|content)", x)
                              for x in lines)
    for a, anchor, b in blocks:
        before = lines[:a] if a <= 800 else lines[:80] + lines[a - 720:a]
        head = _plain(" ".join(before))                  # the paper above the block, to tell a wrapped party name
        atts, reps, firms = _block_entries(lines, a, b, head)
        att_idx = {x["idx"] for x in atts}
        # Two columns: which firm heads which column is not in the text, and with a different client for each column,
        # which client each lawyer signs for is not either, so those rows are kept back.
        cols = any(r.get("cols") for _, r in reps) or any(x.get("cols") for x in atts) \
            or any(len(re.findall(r"(?:^|\s)/?s/\s*[A-Z]", lines[q])) > 1 for q in range(a, b))
        mixed = any(r.get("mixed") for _, r in reps)
        atts = _merge_attorneys(atts)
        if not atts:
            continue
        att_first = bool(reps) and (atts[0]["idx"] < reps[0][0] or (len(reps) > 1 and _rep_closes_group(lines, a, reps[0])))
        governing = _assign([x["idx"] for x in atts], reps, att_first)
        firm_first = _firm_first_groups(lines, a, sorted(att_idx))
        for x, rep in zip(atts, governing):
            firm = _firm_for(lines, x["idx"], a, b, att_idx, firm_first.get(x["idx"], False), x["name"])
            firm = DATED_PREFIX_RE.sub("", firm)     # 'Dated: June 16, 2026 STONE PIGMAN WALTHER WITTMANN LLC'
            if x.get("pair"):                         # two lawyers on one line: their firms in the same order
                fm = TWO_FIRMS_RE.search(firm or "")
                firm = ((firm[: fm.end()] if x["pair"] == 1 else firm[fm.end():]).strip(" ,") if fm else "")
            if x.get("firm_lead"):
                below = lines[x["idx"] + 1] if x["idx"] + 1 < b else ""
                firm = f"{x['firm_lead']} {firm}" if firm and below.startswith(firm[:12]) else x["firm_lead"].rstrip(",")
            near = " ".join(lines[max(a, x["idx"] - 3): x["idx"] + 4])
            out += _signature_rows(case, x, rep, "" if cols else firm, base, "low" if mixed else cap, kind_side,
                                   first_lines, parties, near, intro)
    if not out:
        out += _pro_se_rows(case, pages, lines, first_lines, k, base, cap)
    return _dedupe(out)


def _window(text: str, party: str, n: int = 110) -> str:
    """At most `n` characters of `text` around `party`'s words: 'comes Plaintiff, EZEQUIEL TALE-TOC, through ...'."""
    t = clean(text)
    words = re.findall(r"[A-Za-z0-9]+", party or "")
    m = re.search(r"(?i)(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]{1,4}".join(map(re.escape, words)) + r"(?![A-Za-z0-9])", t) \
        if 0 < len(words) <= 20 else None
    if len(t) <= n:
        return t
    if not m:
        return t[: n - 1].rstrip() + "…"
    a = max(0, min(m.start() - 40, m.end() - n + 1))
    z = min(len(t), max(m.end(), a + n - 2))
    return ("…" if a else "") + t[a:z].strip() + ("…" if z < len(t) else "")


QUOTE_LEAD_RE = re.compile(r"(?i)[^,|]{0,30}?\b(?:for|on\s+behalf\s+of)\b(?:\s+(?:the\s+)?(?:co-|third-party\s+|counter-)?"
                           r"(?:defendants?|plaintiffs?|claimants?|intervenors?|petitioners?|respondents?|movants?)\b)?")


def _party_quote(quote: str, party: str, tail: str = "") -> str:
    """The quote, cut to fit QUOTE_MAX with `tail` after it, keeping `party`'s words: 'TALBOT M. QUINN, #36632 | DEUTSCH
    KERRIGAN, LLP | Counsel for defendants, … GeoVera Specialty Insurance Company'."""
    t = clean(quote)
    room = QUOTE_MAX - len(tail)
    if len(t) <= room:
        return t + tail
    words = re.findall(r"[A-Za-z0-9]+", party or "")
    m = re.search(r"(?i)(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]{1,4}".join(map(re.escape, words)) + r"(?![A-Za-z0-9])", t) \
        if 0 < len(words) <= 20 else None
    if not m or m.end() <= room - 1:
        return t[: room - 1].rstrip() + "…" + tail
    piece = t[m.start(): m.end()]
    cut = t.rfind(" | ", 0, m.start())
    lead = t[: cut + 3] if cut >= 0 else ""
    lm = QUOTE_LEAD_RE.match(t[len(lead): m.start()])
    said = lm.group() if lm else ""                 # 'Counsel for defendants', without the other clients' names
    head = (lead + said).rstrip(" ,;")
    keep = room - len(piece) - 3
    if keep < 20:
        return ("…" + piece)[: room] + tail
    if len(head) > keep:
        head = head[: keep - 1].rstrip() + "…"
    return f"{head} … {piece}" + tail


def _initials_of(short: str, name: str) -> bool:
    """'SBPSB' and 'The St. Bernard Parish School Board': a word in capitals of three letters or more that spells the
    first letters of the name's capitalized words."""
    if not re.fullmatch(r"[A-Z]{3,8}", short or ""):
        return False
    words = [w for w in re.findall(r"[A-Za-z][\w'’]*", re.sub(r"(?i)^the\s+", "", name or "")) if w[0].isupper()]
    return "".join(w[0] for w in words).upper() == short


LIMITATION_CASE_RE = re.compile(r"(?i)\bexoneration\s+from\b|\blimitation\s+of\s+liability\b|\blimitation\s+complaint\b|"
                                r"\bpetition(?:ers?|ing)?\s+(?:for|in)\s+(?:exoneration|limitation)\b")


def _signature_rows(case, x, rep, firm, base, cap, kind_side, first_lines, parties, near="", intro=None) -> list[dict]:
    name = display_name(_att_name(x["name"]))
    quote = " | ".join(q for q in (x["line"], firm, rep[1]["line"] if rep else "") if q)
    info = rep[1] if rep else None
    # A party who signs for itself: 'pro se' beside the signature, or the signer is the party named or the caption's
    # plaintiff, with no bar number and no pro hac vice mark.
    own = [p for p in ((info or {}).get("parties") or []) if _person_like(p) and same_person(p, name)]
    listed = [(p.get("name"), p.get("side") or side_of(p.get("party_type") or "")) if isinstance(p, dict) else (p, "")
              for p in parties or []]
    own_listed = [(n, sd) for n, sd in listed if isinstance(n, str) and _person_like(n) and same_person(n, name)]
    plaintiff = _caption_plaintiff(first_lines)
    in_caption = bool(kind_side) and f" {_plain(name)} " in f" {_plain(' '.join(_caption_lines(first_lines)))} "
    if (not x["bar"] and "pro hac vice" not in x["roles"]
            and (PRO_SE_RE.search(near) or own or own_listed or in_caption
                 or (plaintiff and _person_like(plaintiff) and same_person(plaintiff, name)))):
        who = own[0] if own else own_listed[0][0] if own_listed else \
            plaintiff if plaintiff and same_person(plaintiff, name) else name
        ptype = "plaintiff" if plaintiff and same_person(who, plaintiff) else \
            (own_listed[0][1] if own_listed and own_listed[0][1] else kind_side)
        return [evidence(case, party=display_name(who), party_type=ptype, event="pro_se", pro_se=True,
                         confidence=_cap("medium", cap), quote=clip(x["line"]), **base)]
    pending = "pro hac vice pending" in x["roles"]
    roles = [r for r in x["roles"] if r != "pro hac vice pending"]
    if pending:
        cap = _cap("medium", cap)                    # proposed counsel until the court admits them
    if not x["bar"] and "pro hac vice" not in roles and not firm and not info:
        cap = "low"                                  # no bar number, firm, or 'Counsel for' line: not shown as counsel
    if x.get("plain"):
        cap = _cap("medium", cap)                    # a name in the block, neither signed nor given a bar number
    common = dict(base, attorney=name, firm=display_firm(firm_clean(firm)) if firm else "", bar=x["bar"], roles=roles,
                  event="signed", quote=quote)
    rows = []
    intro = intro or {}
    if info and info["parties"]:
        for party in info["parties"][:MAX_BLOCK_PARTIES]:
            word = party
            if len(party.split()) == 1:
                # 'Attorneys for Plaintiff Smith', 'Attorneys for Rampart': the one fuller name the case or the paper
                # gives for that word, else the block's own word.
                fuller = {n for n in [x for x, _ in listed if isinstance(x, str)] + [p for p, _ in (intro or {}).get("parties") or []]
                          + [_caption_sole_plaintiff(first_lines)]
                          if n and len(n.split()) > 1 and (re.search(r"(?i)(?<![\w-])" + re.escape(party) + r"(?![\w-])", n)
                                                            or _initials_of(party, n))}
                if len({norm_party(n) for n in fuller}) == 1:
                    party = sorted(fuller, key=len)[-1]
            side = side_of(info["party_type"]) if info["party_type"] else ""
            ptype = info["party_type"]
            if side in ("plaintiff", "defendant") and _caption_side(first_lines, party) in ("plaintiff", "defendant") \
                    and _caption_side(first_lines, party) != side:
                side = ptype = ""                    # 'Counsel for Defendant United States' under 'UNITED STATES OF
                                                     # AMERICA, Plaintiff': the paper contradicts itself
            elif not side:
                cs = _caption_side(first_lines, party)
                said = _intro_side(party, intro)     # 'comes Defendant, Burlington Resources ...'
                if said and (not cs or cs == said):
                    side = said
                    ptype = next((pt for p, pt in intro["roles"] if side_of(pt) == said and (same_party(p, party) or
                                  norm_party(p).replace(" ", "") == norm_party(party).replace(" ", ""))), said)
                elif said:
                    side = ""                        # the caption and the paper disagree
                elif not cs and intro.get("amicus"):
                    side, ptype = "other", "amicus"
                else:
                    side = cs if not kind_side or not cs or cs == kind_side else ""
                    side = side or (kind_side if not cs else side)
            ptype = ptype or (side if side in ("plaintiff", "defendant") else "")
            # The block's one word gave way to the case's fuller name: the quote carries that name too. A long list of
            # clients keeps the words that name this one inside the quote's limit.
            tail = f" | Named in the case: {party}" if party != word else ""
            said_q = dict(common, quote=_party_quote(common["quote"], word, tail))
            rows.append(evidence(case, party=party, party_type=ptype, side=side, confidence=_cap("high", cap), **said_q))
        sides = [r["side"] for r in rows if r["side"] in ("plaintiff", "defendant")]
        if not info["party_type"] and len(set(sides)) > 1:
            # One 'Attorneys for' line governs one group of clients: the caption reader gave some of them the other side
            # ('Attorneys for all Insurers ...' on the insurers' complaint). The paper's side, else most of them, else none.
            win = kind_side if kind_side in sides else max(set(sides), key=sides.count) \
                if sides.count("plaintiff") != sides.count("defendant") else ""
            for r in rows:
                if r["side"] in ("plaintiff", "defendant") and r["side"] != win:
                    r["side"] = win
                    r["party_type"] = win
        return rows
    side = side_of(info["party_type"]) if info else kind_side
    said = intro.get("parties") or []
    roles = {side_of(pt) for _, pt in said}
    if not side and said and len(roles) == 1 and "" not in roles and intro.get("counsel") and not intro.get("reps"):
        side = roles.pop()                           # 'NOW INTO COURT, through undersigned counsel, comes Plaintiff, ...'
    if not side:
        return [evidence(case, confidence="low", **common)]
    party = _fill_party(side, parties, first_lines)
    conf = "medium"
    named = [(p, pt) for p, pt in said if side_of(pt) == side or (not pt and side == kind_side)]
    if party and len(party.split()) == 1:
        # CourtListener's list often holds the case name's short party ('Connoly'): the paper's own fuller name for that
        # party ('Plaintiff, CHRISTOPHER LUCINEO, by and through ...', or the caption's one plaintiff) replaces it.
        doc_names = [p for p, _ in named] + ([_caption_sole_plaintiff(first_lines)] if side == "plaintiff" else [])
        party = next((n for n in doc_names if n and len(n.split()) > 1
                      and re.search(r"(?i)(?<![\w-])" + re.escape(party) + r"(?![\w-])", n)), "")
        # A one-word name the paper does not give in full ('McCain', for 'CHRISTINA McCAIN, JESSICA MARTINEZ MANZO and
        # MATTHEW THOMAS'): the block's side stands without a party.
    if party and not (len(named) == 1 and same_party(party, named[0][0])):
        named = []                                   # the case's party list fills the party unless the paper agrees
    if named and len(named) == len(said):
        # The paper names the parties that come into court through its counsel ('come plaintiffs, A, B, and C'): each
        # is a relationship. One party is high when the block names the side, or when the paper's only signature block
        # names no party and nothing in the paper is signed for another party ('approved as to form').
        one = len(named) == 1 and (bool(info) or intro.get("counsel") and intro.get("blocks") == 1
                                   and not intro.get("reps") and not intro.get("as_to_form"))
        out = []
        for p, pt in named:
            # The quote carries the opening paragraph's words that name the party.
            q = dict(common, quote=_party_quote(common["quote"], "", " | Opening paragraph: " + _window(intro.get("said") or "", p)))
            kt = intro.get("kind_type") if side == kind_side else ""
            out.append(evidence(case, party=p, party_type=(info["party_type"] if info else "") or pt or kt or side, side=side,
                                confidence=_cap("high" if one else "medium", cap), **q))
        return out
    sole = _caption_sole_plaintiff(first_lines) if side == "plaintiff" else ""
    if side == "plaintiff" and info:
        if sole and (not party or same_party(party, sole)):
            party, conf = party or sole, "high"      # the block names the side and the caption names one plaintiff
    elif not party and side == "plaintiff":
        party = sole
    if party and sole and same_party(party, sole):
        # The quote carries the caption's own words for the party, beside the block that names the side.
        common["quote"] = " | ".join(q for q in (common["quote"], _caption_basis(first_lines)) if q)
    ptype = (info["party_type"] if info else "") or (intro.get("kind_type") if side == kind_side else "") or side
    return [evidence(case, party=party, party_type=ptype, side=side, confidence=_cap(conf, cap), **common)]


def _fill_party(side: str, parties, first_lines: list[str]) -> str:
    """The one party of `parties` on that side (by the given side, else by the caption), or ''."""
    cands = []
    for p in parties or []:
        name = p.get("name") if isinstance(p, dict) else p
        if not isinstance(name, str) or not name.strip():
            continue
        ps = ""
        if isinstance(p, dict):
            ps = p.get("side") or side_of(p.get("party_type") or "")
        ps = ps or _caption_side(first_lines, name)
        if ps == side:
            cands.append(clean(name, PARTY_MAX))
    uniq = []
    for n in cands:
        if not any(norm_party(n) == norm_party(u) for u in uniq):
            uniq.append(n)
    return uniq[0] if len(uniq) == 1 else ""


def _cap(conf: str, cap: str) -> str:
    return conf if CONF_RANK[conf] <= CONF_RANK[cap] else cap


DATED_PREFIX_RE = re.compile(r"^(?i:dated)\s*:?\s*(?:(?:this\s+)?\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+)?(?:of\s+)?)?"
                             r"[A-Z][a-z]{2,8}\.?\s+\d{1,2},?\s+\d{4}\.?\s+|^(?i:dated)\s*:?\s*\d{1,2}/\d{1,2}/\d{2,4}\.?\s+|"
                             r"^(?i:dated)\s*:?\s*(?:this\s+)?\d{1,2}(?:st|nd|rd|th)?\s+day\s+of\s+[A-Z][a-z]{2,8},?\s+\d{4}\.?\s+")


# The court's pro se forms carry their name in each page's footer ('Pro Se 7 (Rev. 12/16) Complaint for Employment
# Discrimination') and number their parts ('VI. Certification and Closing'): neither is a signature.
PRO_SE_FORM_RE = re.compile(r"(?i)\bpro\s*se\s*\d{1,2}\s*\(\s*rev\b")
# A paper's opening sentence that names its pro se filer: 'NOW INTO COURT comes Plaintiff, Tina Example, appearing pro
# se, who respectfully submits ...'.
PRO_SE_INTRO_RE = re.compile(r"(?i)\b(?:comes?|appears?)\s+(?:now\s+)?(?:the\s+)?(?:plaintiffs?|defendants?|petitioners?)"
                             r",?\s+([A-Z][A-Za-z.'’-]*(?:\s+[A-Z][A-Za-z.'’-]*){1,4}),?\s+(?:who\s+(?:is\s+)?)?"
                             r"(?:appearing\s+|proceeding\s+)?(?:pro\s*se|in\s+proper\s+person|self[-\s]represented)\b")
FORM_HEAD_RE = re.compile(r"(?i)^\s*(?:[IVX]{1,5}|[A-H])\s*\.\s|\b(?:certification|closing|complaint|petition|section|"
                          r"rev\.?|form|page|instructions?|exhibit|relief|jurisdiction|parties)\b")


def _caption_people(first_lines: list[str]) -> list[str]:
    """The people the caption names above its 'Plaintiff(s)' label: 'JON F. HYERS AND CIVIL ACTION' / 'ELIZABETH R.
    GLASS, NO. 26-286' / 'Plaintiffs,' -> ['Jon F. Hyers', 'Elizabeth R. Glass']."""
    cap = _caption_lines(first_lines)
    for i, line in enumerate(cap[:40]):
        if not re.match(r"(?i)^\W*plaintiffs?\b[\s,.;:]*(?:[*)§:|}].*)?$", line):
            continue
        above = []
        for j in range(i - 1, max(-1, i - 6), -1):
            t = cap[j]
            if re.fullmatch(r"\s*[-_=*]{3,}\s*x?\s*", t) or re.search(r"(?i)district\s+court|district\s+of\b", t):
                break
            above.insert(0, t)
        text = " ".join(above)
        text = re.sub(r"(?i)\bcivil\s+action\b|\bcase\s+no\b\.?|\bno\.\s*[\d:-]+[\w-]*|\bsection\b.*?(?=,|$)|[*:|§]", " ", text)
        text = re.sub(r"(?i),?\s*(?:individually|et\s+al)\b.*$", "", text)
        out = []
        for p in re.split(r"\s*,\s*|\s+(?:AND|and|&)\s+", text):
            p = clean(p).strip(" ,.")
            if p and _person_like(p):
                out.append(display_name(p))
        return out
    return []


def _pro_se_rows(case, pages, lines, first_lines, kind, base, cap) -> list[dict]:
    """A party who signs for itself. Medium when the paper says 'pro se' beside the signature; low when a complaint
    has a signature, no bar number, and no word of counsel anywhere (an image-only signature page)."""
    text = "\n".join(lines)
    if BAR_RE.search(text) and any(_attorney_on_line(x) and _person_like(_attorney_on_line(x)[0]) for x in lines):
        return []
    tail = lines[-160:]
    plaintiff = _caption_plaintiff(first_lines)
    people = _caption_people(first_lines)
    out: list[dict] = []

    def ok(x: str) -> bool:
        return _person_like(x) and not FORM_HEAD_RE.search(x) and \
            not re.search(r"(?i)\b(?:proper\s+person|propria|pro\s+se|self[-\s]represented)\b", x)
    for i, s in enumerate(tail):
        if PRO_SE_RE.search(s) and not re.search(r"(?i)attorney|counsel", s) and not PRO_SE_FORM_RE.search(s):
            # The name on the 'pro se' line itself ('Elizabeth R. Glass, Plaintiff, Pro Se'), spelled as the caption
            # spells it when the caption names that person; else a name on the lines around it.
            own = re.sub(r"(?i)[,\s(]*(?:\b(?:plaintiffs?|defendants?)\b[,\s]*)?\bpro\s*se\b.*$", "",
                         re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", s)).strip(" ,")
            said = PRO_SE_INTRO_RE.search(s)        # 'comes Plaintiff, Tina Example, appearing pro se, who ...'
            if said:
                own = said.group(1)
            words = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", s)}
            named = [p for p in people if p.split()[-1].lower() in words]
            near = [re.sub(r"^(?:/[sS]/|[sS]/)\s*", "", x) for x in tail[max(0, i - 2): i + 3]]
            near = [re.sub(r"(?i)[,\s(]*\bpro\s*se\b.*$", "", x).strip(" ,") for x in near]
            if len(named) == 1:
                who = named[0]
            elif own and ok(own):
                who = display_name(own)
            elif people and len(people) > 1:
                continue                             # several people in the caption and no name to tell them apart
            else:
                who = next((display_name(x) for x in near if ok(x)), plaintiff)
            if who and not any(same_person(who, r["party"]) for r in out):
                ptype = "plaintiff" if (plaintiff and same_person(who, plaintiff)) or (
                    any(same_person(who, p) for p in people)) else ""
                out.append(evidence(case, party=who, party_type=ptype, event="pro_se", pro_se=True,
                                    confidence=_cap("medium", cap), quote=s, **base))
    if out:
        return out
    if kind in ("complaint", "amended_complaint") and plaintiff and not COUNSEL_PHRASE_RE.search(text) \
            and not re.search(r"(?i)\bcounsel\s+for\b|\battorneys?\s+for\b", text) \
            and any(SIGNATURE_MARK_RE.search(x) for x in lines[-200:]):
        return [evidence(case, party=plaintiff, party_type="plaintiff", event="pro_se", pro_se=True, confidence="low",
                         quote=f"Complaint by {plaintiff}; the signature names no attorney or bar number.", **base)]
    return []


# ---------------------------------------------------------------- civil cover sheet (JS 44)
def parse_cover_sheet(text, case, doc, date="", url="", side="") -> list[dict]:
    """Attorneys on a JS 44 civil cover sheet: '(c) Attorneys (Firm Name, Address, and Telephone Number)' for the
    plaintiff and 'Attorneys (If Known)' for the defendant, when the text keeps each value under its label; an
    'Attorneys for Plaintiffs' attachment page; and the attorney of record who signed the sheet. Medium, event
    'listed'. A filled form whose text puts the values after the labels gives only the signer, medium when the
    caller knows the filing side (`side`), else low."""
    t = str(text or "")
    if not re.search(r"(?i)civil\s+cover\s+sheet|\bJS\s*-?\s*44\b", t):
        return []
    base = {"doc": str(doc or ""), "date": str(date or "")[:10], "url": str(url or ""), "source_type": "civil_cover_sheet",
            "event": "listed"}
    out: list[dict] = []
    lp = re.search(r"(?i)\(c\)\s*Attorneys\s*\(Firm\s+Name,\s*Address,\s*and\s+Telephone\s+Number\)", t)
    ld = re.search(r"(?i)Attorneys\s*\(If\s+Known\)", t)
    end = re.search(r"(?i)II\.\s*BASIS\s+OF\s+JURISDICTION", t)
    regions = []
    if lp and ld and lp.end() < ld.start() and "\n" in t[lp.end(): ld.start()]:
        regions.append((t[lp.end(): ld.start()], "plaintiff"))
        if end and ld.end() < end.start() and t[: ld.start()].endswith(("\n", " \n")) is not None:
            line_start = t.rfind("\n", 0, ld.start())
            if not t[line_start + 1: ld.start()].strip():
                regions.append((t[ld.end(): end.start()], "defendant"))
    plaintiffs = _cover_plaintiffs(t)
    for region, s in regions:
        for name, bar, firm, line, own in _cover_entries(region):
            # A plaintiff who writes their own name in the attorneys box, or 'pro se', represents themselves.
            if own or (s == "plaintiff" and not bar and any(same_person(name, p) for p in plaintiffs)):
                out.append(evidence(case, party=name, party_type=s, side=s, event="pro_se", pro_se=True,
                                    confidence="medium", quote=clip(line), source_type="civil_cover_sheet",
                                    doc=base["doc"], date=base["date"], url=base["url"]))
                continue
            # A name with neither firm nor bar number may be the party itself: kept, but not published.
            out.append(evidence(case, attorney=name, bar=bar, firm=firm, side=s, party_type=s,
                                confidence="medium" if (bar or firm) else "low", quote=line, **base))
    att = re.search(r"(?i)\(?\s*attorneys?\s+for\s+(plaintiffs?|defendants?)\s*\)?", t)
    if att:
        lines = _doc_lines([t[att.end():]])
        atts, reps, firms = _block_entries(lines, 0, len(lines))
        atts = _merge_attorneys(atts)
        s = side_of(att.group(1))
        att_first = bool(reps) and bool(atts) and atts[0]["idx"] < reps[0][0]
        att_idx = {y["idx"] for y in atts}
        firm_first = _firm_first_groups(lines, 0, sorted(att_idx))
        for x, rep in zip(atts, _assign([y["idx"] for y in atts], reps, att_first)):
            firm = _firm_for(lines, x["idx"], 0, len(lines), att_idx, firm_first.get(x["idx"], False), x["name"])
            for party in (rep[1]["parties"] if rep and rep[1].get("parties") else [""])[:MAX_FILER_PARTIES]:
                out.append(evidence(case, attorney=display_name(x["name"]), bar=x["bar"], firm=display_firm(firm) if firm else "",
                                    party=party, side=s, party_type=s, confidence="medium",
                                    quote=" | ".join(q for q in (x["line"], rep[1]["line"] if rep else "") if q), **base))
    sig = re.search(r"(?i)(?<![A-Za-z0-9/])/?s/\s*(?P<n>[A-Z][A-Za-z.'’ -]{3,60}?)\s*$", t, re.M)
    if sig and _person_like(sig.group("n")):
        name = display_name(sig.group("n"))
        if any(same_person(name, p) for p in plaintiffs) or any(r["pro_se"] and same_person(name, r["party"]) for r in out):
            if not any(r["pro_se"] and same_person(name, r["party"]) for r in out):
                out.append(evidence(case, party=name, party_type="plaintiff", side="plaintiff", event="pro_se",
                                    pro_se=True, confidence="medium", source_type="civil_cover_sheet",
                                    quote=f"Civil cover sheet signed by the plaintiff, {name}",
                                    doc=base["doc"], date=base["date"], url=base["url"]))
        elif not any(same_person(name, r["attorney"]) for r in out):
            s = side if side in ("plaintiff", "defendant") else ""
            out.append(evidence(case, attorney=name, side=s, party_type=s, confidence="medium" if s else "low",
                                quote=f"Civil cover sheet signed: /s/ {name}", **base))
    return _dedupe(out)


def _cover_plaintiffs(t: str) -> list[str]:
    """The names in a cover sheet's 'I. (a) PLAINTIFFS' box, when the text keeps them under the label."""
    m = re.search(r"(?i)\(a\)\s*PLAINTIFFS?\b", t)
    if not m:
        return []
    rest = t[m.end(): m.end() + 600]
    d = re.search(r"(?i)\bDEFENDANTS?\b|\(b\)", rest)
    out = []
    for raw in (rest[: d.start()] if d else rest[:300]).splitlines():
        line = re.sub(r"(?i)[,\s(]*\b(?:pro\s*se|in\s+proper\s+person|self[-\s]represented)\b\W*", " ", clean(raw)).strip(" ,;")
        if line and not is_address_line(line) and not is_contact_line(line):
            out += [p for p in _split_parties(line, on_and=True) or [line] if p]
    return out[:12]


def _cover_entries(region: str):
    """(name, bar, firm, line, pro_se) for each attorney in a labeled cover-sheet box; pro_se when the box says so."""
    out = []
    firm = ""
    for raw in region.splitlines():
        line = clean(raw)
        if not line or is_contact_line(line) or is_address_line(line) or re.search(r"(?i)see\s+attach", line):
            continue
        own = bool(PRO_SE_RE.search(line))
        line_s = re.sub(r"(?i)[,\s(]*\b(?:pro\s*se|in\s+proper\s+person|self[-\s]represented)\b\W*", " ", line).strip(" ,;")
        pieces = _split_parties(line_s, on_and=False) or [line_s]
        for p in pieces:
            if _firm_like(p) or FIRM_MARK_RE.search(p):
                firm = display_firm(p)
        for p in pieces:
            found = _attorney_on_line(p)
            name, bar = (found[0], found[1]) if found else (re.sub(r"(?i),?\s*esq\.?$", "", p), "")
            if _person_like(name) and not FIRM_MARK_RE.search(name):
                out.append((display_name(name), bar, firm, line, own))
    return [(n, b, "" if o else (firm or f), ln, o) for n, b, f, ln, o in out]


# ---------------------------------------------------------------- "PRESENT:" blocks in minute entries and opinions
PRESENT_RE = re.compile(r"(?im)^[ \t]*(?:PRESENT|APPEARANCES?)[ \t]*:[ \t]*(?P<first>.*)$")
FIELD_RE = re.compile(r"^[A-Z][A-Z .'/-]{2,30}:\s")


def parse_opinion_counsel(text, case, doc, date="", url="") -> list[dict]:
    """Counsel named in a 'PRESENT:' or 'APPEARANCES:' block of a minute entry or opinion, each with the
    'Counsel for Plaintiff, MGMTL, LLC' line that follows the names. Medium. Nothing else in an opinion is read."""
    t = str(text or "")
    base = {"doc": str(doc or ""), "date": str(date or "")[:10], "url": str(url or ""), "source_type": "opinion_text",
            "event": "listed"}
    out = []
    for m in PRESENT_RE.finditer(t):
        rest = t[m.end():].splitlines()[1:26]
        block = [m.group("first")]
        for line in rest:
            s = clean(line)
            if not s:
                if block and block[-1] == "":
                    break
                block.append("")
                continue
            if FIELD_RE.match(s) or PRESENT_RE.match(s) or (len(s) > 90 and len(re.findall(r"\b[a-z]{3,}\b", s)) >= 8):
                break
            block.append(s)
        pending: list[str] = []
        carry = ""                                   # 'Camille E. Gauthier, ..., Harold J.' / 'Flanagan'
        for line in block:
            s = clean(line)
            if not s:
                continue
            rm = re.search(r"(?i)\b(?:counsel|attorneys?)\s+for\s+(?P<who>.+)$", s)
            if not rm and re.search(r"(?:\b[A-Z]\.|,\s*[A-Z][a-z]+|^[A-Z][a-z]+)$", s) and not _person_like(s.split(",")[-1].strip()):
                carry = (carry + " " + s).strip()
                continue
            if carry:
                s, carry = carry + " " + s, ""
                rm = re.search(r"(?i)\b(?:counsel|attorneys?)\s+for\s+(?P<who>.+)$", s)
            if rm:
                pending += _present_names(s[: rm.start()])
                info = _parse_rep(rm.group("who"))
                if info.get("ok"):
                    for name in pending:
                        for party in info["parties"] or [""]:
                            out.append(evidence(case, attorney=name, party=party, party_type=info["party_type"],
                                                confidence="medium" if (party or info["party_type"]) else "low",
                                                quote=f"{name}, {s}" if name not in s else s, **base))
                pending = []
            else:
                pending += _present_names(s)
    return _dedupe(out)


def _present_names(s: str) -> list[str]:
    s = re.sub(r"(?i)\b(?:Mr|Mrs|Ms|Dr|Hon)\.?\s+", "", clean(s)).strip(" ,;-–")
    out = []
    for p in re.split(r"\s*;\s*|\s*,\s*(?:and\s+)?|\s+and\s+|\s{2,}", s):
        p = re.sub(r"(?i),?\s*esq\.?$", "", p).strip(" ,")
        p = re.sub(r"(?<=[a-z])\d{1,2}$", "", p)      # 'Taylor Chapman1': a footnote number
        if p and SUFFIX_RE.match(p) and out:
            out[-1] = display_name(out[-1] + ", " + p)
            continue
        if _person_like(p):
            out.append(display_name(p))
    return out


# ---------------------------------------------------------------- structured party lists
def _id_from_url(u, kind: str):
    m = re.search(rf"/{kind}/(\d+)/?", str(u or ""))
    return int(m.group(1)) if m else None


def _same_docket(item: dict, did: int) -> bool:
    if not isinstance(item, dict):
        return False
    if item.get("docket_id") is not None:
        return _int(item.get("docket_id")) == did
    got = _id_from_url(item.get("docket"), "dockets")
    return got == did


def _role_code(v):
    if v is None or v == "":
        return None
    n = _int(v)
    if n is not None:
        return n
    return ROLE_CODES.get(str(v).strip().lower())


def _add_role(rel: dict, aid, pid, role, date_action) -> None:
    if aid is None or pid is None:
        return
    r = rel.setdefault((aid, pid), {"codes": set(), "term_dates": []})
    code = _role_code(role)
    if code is not None:
        r["codes"].add(code)
        if code in TERMINATED_ROLES and date_action:
            r["term_dates"].append(str(date_action)[:10])


def _structured_rows(case, rel, pmap, amap, base, as_of) -> list[dict]:
    out = []
    for (aid, pid), info in sorted(rel.items()):
        a, p = amap.get(aid), pmap.get(pid)
        if not a or not p or not a["name"] or not p["name"]:
            continue
        ptype, pterm = p["ptype"], p["terminated"]
        codes = sorted(info["codes"])
        roles = [ROLE_NAMES.get(cd, "unknown") for cd in codes]
        common = dict(base, party=p["name"], party_type=ptype, party_terminated=pterm, cl_attorney_id=aid,
                      confidence="high")
        if a["pro_se"] or same_person(a["name"], p["name"]):
            out.append(evidence(case, event="pro_se", pro_se=True, date=as_of,
                                quote=f"Listed as representing itself: {p['name']}", **common))
            continue
        terminated = any(cd in TERMINATED_ROLES for cd in codes)
        quote = f"Listed: {a['name']}" + (f" ({', '.join(roles)})" if roles else "") + f" for {p['name']}" + \
                (f" ({ptype})" if ptype else "")
        # CM/ECF keeps one contact block per attorney and shows the current one on every docket: for an attorney
        # terminated in the case, the firm listed is where the attorney is now, not where the attorney was then.
        out.append(evidence(case, attorney=a["name"], firm="" if terminated else a["firm"], roles=roles,
                            event="terminated" if terminated else "listed",
                            date=max(info["term_dates"]) if terminated and info["term_dates"] else ("" if terminated else as_of),
                            quote=quote, **common))
    return out


def _party_entry(name, types) -> dict:
    names = [t.get("name") for t in types if isinstance(t, dict)]
    ptype = pick_party_type(names)
    term = next((str(t.get("date_terminated"))[:10] for t in types if isinstance(t, dict)
                 and norm_party_type(t.get("name")) == ptype and t.get("date_terminated")), None)
    return {"name": clean(name, PARTY_MAX), "ptype": ptype, "terminated": term}


def structured_from_courtlistener(parties, attorneys, docket_id, case, url="", as_of="") -> list[dict]:
    """Evidence from CourtListener's /parties/ and /attorneys/ results for one docket (fetched with
    filter_nested_results). Any nested party type or role that belongs to another docket is dropped here as well.
    Roles 5 and 6 (self-terminated, terminated) give 'terminated' on the role's date; every other role gives 'listed'
    as of `as_of`. Only the firm, the first line of the contact block, is kept."""
    did = _int(docket_id)
    if did is None:
        return []
    rel: dict = {}
    ptypes: dict = {}
    pnames: dict = {}
    for p in parties or []:
        if not isinstance(p, dict) or _int(p.get("id")) is None:
            continue
        pid = _int(p.get("id"))
        pnames[pid] = p.get("name")
        ptypes.setdefault(pid, []).extend(t for t in p.get("party_types") or [] if _same_docket(t, did))
        for r in p.get("attorneys") or []:
            if _same_docket(r, did):
                _add_role(rel, _int(r.get("attorney_id")) or _id_from_url(r.get("attorney"), "attorneys"), pid,
                          r.get("role"), r.get("date_action"))
    amap = {}
    for a in attorneys or []:
        if not isinstance(a, dict) or _int(a.get("id")) is None:
            continue
        aid = _int(a.get("id"))
        contact = str(a.get("contact_raw") or "")
        amap[aid] = {"name": display_name(a.get("name")), "firm": firm_from_contact(contact),
                     "pro_se": bool(re.search(r"(?i)\bpro\s*se\b", contact))}
        for r in a.get("parties_represented") or []:
            if _same_docket(r, did):
                _add_role(rel, aid, _id_from_url(r.get("party"), "parties") or _int(r.get("party_id")), r.get("role"),
                          r.get("date_action"))
    pmap = {pid: _party_entry(pnames.get(pid), ptypes.get(pid, [])) for pid in pnames}
    base = {"doc": "", "url": str(url or ""), "source_type": "courtlistener_parties", "docket_id": did}
    return _structured_rows(case, rel, pmap, amap, base, str(as_of or "")[:10])


def structured_from_ia_docket(obj, case) -> tuple[list[dict], list[dict]]:
    """Evidence and docket-entry texts from the Internet Archive's copy of a RECAP docket (docket.json): attorneys
    are nested under the party they represent, and roles repeat. The docket number must be the case's, else
    ([], []). Telephone, fax, and email fields are never read."""
    if not isinstance(obj, dict):
        return [], []
    c = norm_case(case)
    if not c or norm_case(obj.get("docket_number")) != c:
        return [], []
    did = _int(obj.get("id"))
    as_of = str(obj.get("date_modified") or "")[:10]
    sm = re.search(r"/docket/\d+/([^/]+)/", str(obj.get("absolute_url") or ""))
    slug = sm.group(1) if sm else "docket"
    url = f"{CL_SITE}/docket/{did}/parties/{slug}/" if did else ""
    rel: dict = {}
    ptypes: dict = {}
    pnames: dict = {}
    amap: dict = {}
    for p in obj.get("parties") or []:
        if not isinstance(p, dict) or _int(p.get("id")) is None:
            continue
        pid = _int(p.get("id"))
        pnames[pid] = p.get("name")
        types = [t for t in p.get("party_types") or [] if isinstance(t, dict)
                 and (did is None or t.get("docket_id") is None or _int(t.get("docket_id")) == did)]
        known = {norm_party_type(t.get("name")) for t in ptypes.get(pid, [])}
        ptypes.setdefault(pid, []).extend(t for t in types if norm_party_type(t.get("name")) not in known)
        for a in p.get("attorneys") or []:
            aid = _int(a.get("id")) if isinstance(a, dict) else None
            if aid is None:
                continue
            contact = str(a.get("contact_raw") or "")
            amap[aid] = {"name": display_name(a.get("name")), "firm": firm_from_contact(contact),
                         "pro_se": bool(re.search(r"(?i)\bpro\s*se\b", contact))}
            roles = a.get("roles") or []
            if not roles:
                rel.setdefault((aid, pid), {"codes": set(), "term_dates": []})
            for r in roles:
                if isinstance(r, dict):
                    _add_role(rel, aid, pid, r.get("role"), r.get("date_action"))
    pmap = {pid: _party_entry(pnames.get(pid), ptypes.get(pid, [])) for pid in pnames}
    base = {"doc": "", "url": url, "source_type": "ia_docket_json", "docket_id": did}
    rows = _structured_rows(c, rel, pmap, amap, base, as_of)
    texts = []
    for e in obj.get("docket_entries") or []:
        if not isinstance(e, dict) or not clean(e.get("description")):
            continue
        num = e.get("entry_number")
        if num is None:
            docs = [d for d in e.get("recap_documents") or [] if isinstance(d, dict) and d.get("document_number")]
            num = docs[0]["document_number"] if docs else None
        if num is None:
            continue
        doc = str(num)
        texts.append({"case": c, "doc": doc, "date": str(e.get("date_filed") or "")[:10],
                      "text": clean(e.get("description"))[:8000],
                      "url": f"{CL_SITE}/docket/{did}/{doc}/{slug}/" if did else "", "docket_id": did})
    return rows, texts


# ---------------------------------------------------------------- case reports (emailed new-filing and ruling reports)
# A daily report lists cases under a court heading ("USDC Eastern District of Louisiana"); each entry is the parties
# around a "v." line, the filing or ruling date, the case number ("2:26cv2563"), an optional judge line, a summary, the
# nature of suit, links, and then the filing attorneys: "p. Name" or "d. Name" (several names on one line split by
# commas), each followed by an optional firm line ("Firm Name (New Orleans)"). Only facts are kept: the summary, the
# links, and every other line of the report are dropped. The reader is line-based: no pattern runs over more than one
# line, and each line pattern is anchored.
REPORT_EDLA = "usdc eastern district of louisiana"
REPORT_HEAD_RE = re.compile(r"^(?:USDC\s.{3,80}|All Other Cases|\d{1,2}(?:st|nd|rd|th) Circuit"
                            r"|[A-Z][^\n]{0,80}?\b(?:Court|Courts|Clerk|Circuit)\b[^\n]{0,40})$")
REPORT_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
REPORT_CASE_RE = re.compile(r"^(\d):(\d{2})\s?(cv|mc|md|cr|mj|bk)\s?(\d{1,5})(?:-[A-Z]{1,4}){0,3}$", re.I)
REPORT_COUNSEL_RE = re.compile(r"^([pd])\.\s+(\S[^\n]{0,400})$")
REPORT_NOS_RE = re.compile(r"^(\d{3})\s+-\s+(\S[^\n]{0,120})$")
REPORT_CITY_RE = re.compile(r"\(([A-Z][A-Za-z .']{1,30})\)$")
REPORT_JUDGE_RE = re.compile(r"^(?:J\.\s+)?((?:[A-Z][A-Za-z'’-]*\.?|[a-z]{2,3})(?:\s+(?:[A-Z][A-Za-z'’-]*\.?|[a-z]{2,3})){0,4}"
                             r"(?:,?\s+(?:Jr|Sr|II|III|IV)\.?)?)$")
REPORT_SUFFIX_RE = re.compile(r"^(?:Jr|Sr|II|III|IV|V|Esq)\.?$", re.I)
REPORT_SKIP = ("View Case Details", "Download Complaint", "--")
REPORT_MAX_COUNSEL = 12


def _report_lines(text) -> list[str]:
    return [" ".join(x.split()) for x in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]


def _report_sep(line: str) -> bool:
    return len(line) >= 10 and set(line) == {"_"}


def report_counsel_names(s: str) -> list[str]:
    """'Cory S. Reed, Andrew Michael Schwartz' -> both; 'John Smith, Jr.' stays one name."""
    out: list[str] = []
    for piece in (x.strip() for x in s.split(",")):
        if not piece:
            continue
        if out and REPORT_SUFFIX_RE.match(piece):
            out[-1] = f"{out[-1]}, {piece}"
        else:
            out.append(piece)
    return [clean(n, NAME_MAX) for n in out if len(n.split()) >= 2 or (len(n.split()) == 1 and "," in n)][:REPORT_MAX_COUNSEL]


def _report_firm(line: str) -> tuple[str, str]:
    m = REPORT_CITY_RE.search(line)
    city = m.group(1).strip() if m else ""
    firm = line[: m.start()].rstrip() if m else line
    return clean(firm, 120), city


def _report_judge(line: str) -> str:
    """The judge line under a ruling's case number ('Sarah Vance', 'Thomas W. Thrash, Jr.'); '' for a summary."""
    if not line or len(line) > 60 or line.endswith(".") and not re.search(r"\b(?:Jr|Sr)\.$", line):
        return ""
    m = REPORT_JUDGE_RE.match(line)
    if not m or not m.group(1)[:1].isupper():
        return ""
    return m.group(1)


def parse_case_report(text) -> list[dict]:
    """Each case entry of a report: `court` (the heading, as printed), `case` (norm_case; '' when the line does not
    parse), `kind` ('cv', 'mc', ...), `date` (ISO), `plaintiffs` and `defendants` (the lines around 'v.', split on
    ';'), `judge` (the judge line, ''), `nos` (the nature-of-suit code, ''), and `counsel`: [{`side` plaintiff or
    defendant, `name`, `firm`, `city`}]. Entries keep their order in the report; nothing else of the report is kept."""
    lines = _report_lines(text)
    n = len(lines)
    vs = [i for i, x in enumerate(lines) if x == "v."]
    out: list[dict] = []
    court = ""
    # The parties above each 'v.' run up to the blank line or separator before them (one pass over the lines).
    group = [0] * n
    for k in range(1, n):
        group[k] = group[k - 1] if lines[k - 1] and lines[k - 1] != "v." and not _report_sep(lines[k - 1]) else k
    starts = [group[i] for i in vs]
    for idx, i in enumerate(vs):
        start = starts[idx]
        # The court heading: the nonblank line above the parties, set apart by a blank line.
        k = start - 1
        while k >= 0 and not lines[k]:
            k -= 1
        if k >= 0 and k < start - 1 and REPORT_HEAD_RE.match(lines[k]) and not REPORT_COUNSEL_RE.match(lines[k]) \
                and not (k > 0 and REPORT_COUNSEL_RE.match(lines[k - 1])):
            court = lines[k]
        end = starts[idx + 1] if idx + 1 < len(starts) else n
        # The next entry's heading, if any, belongs to it: stop at the last blank run before the next parties.
        plaintiffs = " ".join(lines[start:i])
        d = i + 1
        defendants = []
        while d < end and lines[d]:
            defendants.append(lines[d])
            d += 1
        e = {"court": court, "case": "", "kind": "", "date": "", "plaintiffs": _report_parties(plaintiffs),
             "defendants": _report_parties(" ".join(defendants)), "judge": "", "nos": "", "counsel": []}
        p = d
        while p < end and not lines[p]:
            p += 1
        m = REPORT_DATE_RE.match(lines[p]) if p < end else None
        if m:
            e["date"] = f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
            p += 1
            while p < end and not lines[p]:
                p += 1
        m = REPORT_CASE_RE.match(lines[p]) if p < end else None
        if m:
            e["kind"] = m.group(3).lower()
            e["case"] = f"{m.group(1)}:{m.group(2)}-{e['kind']}-{int(m.group(4)):05d}"
            if p + 1 < end and lines[p + 1]:
                e["judge"] = _report_judge(lines[p + 1])
            p += 1
        q = p
        while q < end:
            x = lines[q]
            if _report_sep(x):
                break
            mn = REPORT_NOS_RE.match(x)
            if mn and not e["nos"]:
                e["nos"] = mn.group(1)
            mc = REPORT_COUNSEL_RE.match(x)
            if mc:
                side = "plaintiff" if mc.group(1) == "p" else "defendant"
                firm, city = "", ""
                nxt = lines[q + 1] if q + 1 < end else ""
                if nxt and not REPORT_COUNSEL_RE.match(nxt) and not _report_sep(nxt) and nxt != "v." \
                        and not nxt.startswith(REPORT_SKIP) and not REPORT_HEAD_RE.match(nxt):
                    firm, city = _report_firm(nxt)
                    q += 1
                for name in report_counsel_names(mc.group(2)):
                    e["counsel"].append({"side": side, "name": name, "firm": firm, "city": city})
            q += 1
        out.append(e)
    return out


def _report_parties(s: str) -> list[str]:
    return [clean(p, PARTY_MAX) for p in str(s or "").split(";") if clean(p)][:MAX_BLOCK_PARTIES]


def report_is_edla(court: str) -> bool:
    return " ".join(str(court or "").lower().split()) == REPORT_EDLA


# ---------------------------------------------------------------- Westlaw Dockets downloads (Word, full text)
# The owner downloads dockets from Westlaw by hand and the importer reads the Word file's text, one line per
# paragraph. Each docket opens with "Source: U.S. District Court, Eastern District of Louisiana ..." and holds a
# header ("Case:", "Date Filed:", "This docket is current through MM/DD/YYYY"), PARTICIPANT INFORMATION (each party's
# name on its own line, then "Type:", optional "Party Description:" and "Party Terminated:", then for each attorney
# "Attorney:", "Status:" or "Attorney Terminated:", "Firm Name:", and contact lines), and DOCKET PROCEEDINGS. Only
# the case, the party, its type and end date, the attorney, the status, the attorney's end date, and the firm are
# kept: addresses, telephone numbers, email addresses, and the docket proceedings are never read.
WL_LABEL_RE = re.compile(r"^[A-Z][A-Za-z/#& ]{0,40}:$")
WL_CURRENT_RE = re.compile(r"^This docket is current through (\d{2})/(\d{2})/(\d{4})$")
WL_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
WL_PARTY_LABELS = ("Type:", "Party Description:")


def _wl_date(s: str) -> str:
    m = WL_DATE_RE.match(clean(s))
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""


def _wl_next(lines: list[str], i: int, end: int) -> str:
    """The next nonblank line after i (a download can set blank paragraphs between a label and its value)."""
    return next((lines[j] for j in range(i + 1, min(end, i + 40)) if lines[j]), "")


def parse_westlaw_dockets(text) -> list[dict]:
    """Each docket in a Westlaw download: `case`, `court`, `filed`, `as_of` (the "current through" date), and
    `parties` [{`name`, `type`, `terminated`, `attorneys` [{`name`, `status`, `terminated`, `firm`}]}]."""
    lines = [clean(x) for x in str(text or "").replace("\r", "\n").split("\n")]
    n = len(lines)
    starts = [i for i, x in enumerate(lines) if x.startswith("Source: U.S. District Court")]
    out = []
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else n
        d = {"case": "", "court": lines[s][len("Source: "):], "filed": "", "as_of": "", "parties": []}
        j = s - 1
        while j >= 0 and j > s - 60 and not d["as_of"]:
            m = WL_CURRENT_RE.match(lines[j])
            if m:
                d["as_of"] = f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
            j -= 1
        i = s + 1
        part = None
        while i < end:
            x = lines[i]
            if x == "Case:" and not d["case"]:
                d["case"] = norm_case(_wl_next(lines, i, end))
            elif x == "Date Filed:" and not d["filed"]:
                d["filed"] = _wl_date(_wl_next(lines, i, end))
            elif x == "PARTICIPANT INFORMATION":
                part = i + 1
            elif x.startswith("DOCKET PROCEEDINGS"):
                if part is not None:
                    d["parties"] = _wl_parties(lines[part:i])
                break
            i += 1
        if d["case"]:
            out.append(d)
    return out


def _wl_parties(lines: list[str]) -> list[dict]:
    parties: list[dict] = []
    party = att = None
    label = ""
    n = len(lines)
    used: set[int] = set()                   # lines read as a label or a label's value
    last_label = 0
    for i, x in enumerate(lines):
        if not x:
            continue
        if WL_LABEL_RE.match(x):
            used.add(i)
        nxt = next((lines[j] for j in range(i + 1, min(n, i + 40)) if lines[j]), "")
        if not WL_LABEL_RE.match(x) and nxt in WL_PARTY_LABELS and label not in ("Party Description:",):
            name = x
            k = next((j for j in range(i - 1, max(-1, i - 4), -1) if lines[j]), -1)
            prev = lines[k] if k >= 0 and k not in used else ""
            if re.match(r"[-–,]", x) and prev and not WL_LABEL_RE.match(prev) and not is_contact_line(prev) \
                    and not is_address_line(prev) and not re.search(r"\d|@", prev):
                # 'D.R. Horton, Inc.' / '- Gulf Coast': a party's name set on two lines
                name = prev + (" " if x.startswith(("-", "–")) else "") + x
            party = {"name": clean(name, PARTY_MAX), "type": "", "terminated": "", "attorneys": []}
            parties.append(party)
            att, label = None, ""
            continue
        if WL_LABEL_RE.match(x):
            label = x
            last_label = i + 1
            if x == "Attorney:" and party is not None:
                att = {"name": "", "status": "", "terminated": "", "firm": ""}
                party["attorneys"].append(att)
            continue
        if party is None:
            continue
        if label and next((j for j in range(i - 1, -1, -1) if lines[j]), -1) == last_label - 1:
            used.add(i)                      # the label's value: the first line after it
        if label == "Type:" and not party["type"]:
            party["type"] = clean(x, 60)
        elif label == "Party Terminated:" and not party["terminated"]:
            party["terminated"] = _wl_date(x)
        elif att is not None and label == "Attorney:" and not att["name"]:
            att["name"] = clean(x, NAME_MAX)
        elif att is not None and label == "Status:" and not att["status"]:
            att["status"] = clean(x, 120)
        elif att is not None and label == "Attorney Terminated:" and not att["terminated"]:
            att["terminated"] = _wl_date(x)
        elif att is not None and label == "Firm Name:" and not att["firm"]:
            att["firm"] = clean(x, 120)
    return parties


def structured_from_westlaw(rows: list[dict], case: str, url: str = "", as_of: str = "") -> list[dict]:
    """Evidence from one docket's parties as `parse_westlaw_dockets` reads them (or as data/counsel_westlaw.json keeps
    them): 'listed' as of the docket's date, 'terminated' on the attorney's end date, high confidence, as for the
    other party lists. The quote names Westlaw and the date the docket was current through."""
    rel: dict = {}
    pmap: dict = {}
    amap: dict = {}
    for pi, p in enumerate(rows or []):
        if not isinstance(p, dict) or not clean(p.get("name")):
            continue
        ptype = re.sub(r"(?i)^consol(?:idated)?\s+", "", clean(p.get("type")))      # "Consol Plaintiff": a plaintiff
        pmap[pi] = {"name": clean(p["name"], PARTY_MAX), "ptype": norm_party_type(ptype) if ptype else "",
                    "terminated": p.get("terminated") or None}
        for ai, a in enumerate(p.get("attorneys") or []):
            if not isinstance(a, dict) or not clean(a.get("name")):
                continue
            aid = pi * 1000 + ai
            status = clean(a.get("status"))
            amap[aid] = {"name": display_name(a["name"]), "firm": clean(a.get("firm"), 120),
                         "pro_se": bool(re.search(r"(?i)\bpro\s*se\b", status + " " + clean(a.get("firm"))))}
            rel.setdefault((aid, pi), {"codes": set(), "term_dates": []})
            for role in (r.strip().lower() for r in status.split(";")):
                if role:
                    _add_role(rel, aid, pi, role, None)
            if a.get("terminated"):
                _add_role(rel, aid, pi, "terminated", a["terminated"])
    base = {"doc": "", "url": url, "source_type": "westlaw_docket", "docket_id": None}
    out = _structured_rows(norm_case(case), rel, pmap, amap, base, as_of)
    when = ""
    if as_of:
        y, m, d = as_of.split("-")
        months = ("Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")
        when = f", on the docket as of {months[int(m) - 1]} {int(d)}, {y}"
    for ev in out:
        ev["cl_attorney_id"] = None
        ev["quote"] = clip(ev["quote"] + when + " (Westlaw Dockets)")
    return out


# -- Westlaw Dockets result lists ("List of N results"): attorneys by side, without firms ----------------------------
WL_LIST_NUM_RE = re.compile(r"^(?:\d{1,4}|\d{1,3}(?:,\d{3})+)\.$")   # '7.', '1,000.' (a list of 1,000 or more)
WL_LIST_DATE_RE = re.compile(r"^([A-Z][a-z]{2,8}) (\d{1,2}), (\d{4})$")
WL_LIST_SECTIONS = {"Plaintiff(s):": "pp", "Defendant(s):": "dp", "Other(s):": "op",
                    "Plaintiff Attorney(s):": "p", "Defendant Attorney(s):": "d", "Other Attorney(s):": "o"}
WL_LIST_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                  "November", "December")


def _wl_list_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def parse_westlaw_list(text) -> list[dict]:
    """Each entry of a Westlaw Dockets result list: `case`, `court`, `filed`, the parties on each side (`pp`, `dp`,
    `op`), and the attorneys the list names for each side (`p`, `d`); a list gives no firm and does not tie an
    attorney to one party. A name on an attorney line that is a party's own name on that side (pro se) is left out."""
    lines = [clean(x) for x in str(text or "").replace("\r", "\n").split("\n")]
    lines = [x for x in lines if x]
    starts = [i for i, x in enumerate(lines) if WL_LIST_NUM_RE.match(x) and i + 4 < len(lines)
              and "Dist. Ct." in lines[i + 3]]
    out = []
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        e = {"case": norm_case(lines[s + 4]), "court": lines[s + 3], "filed": "", "title": clean(lines[s + 1], PARTY_MAX),
             "judge": "", "topics": "", "pp": [], "dp": [], "op": [], "p": [], "d": [], "o": []}
        # The line after the case number is Westlaw's practice area ("Contracts, Insurance"), when the list gives one.
        if s + 5 < end and not lines[s + 5].startswith("Judge(s):") and lines[s + 5] not in WL_LIST_SECTIONS \
                and lines[s + 5] not in ("None", "Plaintiff", "Defendant", "Both", "Other") and not re.search(r"\d", lines[s + 5]):
            e["topics"] = clean(lines[s + 5], 120)
        jl = next((x for x in lines[s + 5:min(end, s + 9)] if x.startswith("Judge(s):")), "")
        if jl:
            e["judge"] = clean(re.split(r";|\band\b", jl[len("Judge(s):"):])[0], 80)
        m = WL_LIST_DATE_RE.match(lines[s + 2])
        if m and m.group(1) in WL_LIST_MONTHS:
            e["filed"] = f"{m.group(3)}-{WL_LIST_MONTHS.index(m.group(1)) + 1:02d}-{int(m.group(2)):02d}"
        sec = None
        for x in lines[s + 5:end]:
            if x.startswith("Judge(s):"):
                continue
            if x in WL_LIST_SECTIONS:
                sec = WL_LIST_SECTIONS[x]
            elif sec and x != "None":
                e[sec].append(clean(x, PARTY_MAX if sec.endswith("p") else NAME_MAX))
        for side in ("p", "d", "o"):
            own = {_wl_list_key(n) for n in e[side + "p"]}
            e[side] = list(dict.fromkeys(a for a in e[side] if _wl_list_key(a) not in own))
        if e["case"]:
            out.append(e)
    return out


def _wl_caption_head(entry: dict) -> str:
    """The caption's plaintiff (the title before "v."), as a list key; '' when the title has no "v."."""
    t = str(entry.get("title") or "")
    return _wl_list_key(re.split(r"\s+v\.?\s+", t, maxsplit=1)[0]) if re.search(r"\sv\.?\s", t) else ""


def _wl_is_caption_party(name: str, head: str) -> bool:
    k = _wl_list_key(name)
    if not k or not head:
        return False
    return k == head or head.startswith(k + " ") or k.startswith(head + " ") or (" " not in head and k.split()[-1] == head)


def _wl_dual_side(entry: dict) -> str:
    """The side of the party a list puts under both headings: 'plaintiff' when that party is the caption's plaintiff,
    'defendant' when it is not, '' when no party is under both headings."""
    pp = [_wl_list_key(x) for x in entry.get("pp") or []]
    dual = set(pp) & {_wl_list_key(x) for x in entry.get("dp") or []}
    dual.discard("")
    if not dual:
        return ""
    head = _wl_caption_head(entry)
    if any((pp and k == pp[0]) or _wl_is_caption_party(k, head) for k in dual):
        return "plaintiff"
    return "defendant"


def _wl_sides_swapped(entry: dict) -> bool:
    """A list that names no plaintiff and puts the caption's plaintiff under the defendants' heading (2:26-cv-01014,
    Delgado v. Legends Hospitality: the plaintiff's counsel listed as defense counsel) states no reliable side."""
    head = _wl_caption_head(entry)
    return not (entry.get("pp") or []) and any(_wl_is_caption_party(x, head) for x in entry.get("dp") or [])


def westlaw_list_evidence(entry: dict, case: str, url: str = "", seen: str = "") -> list[dict]:
    """Evidence from one result-list entry: each attorney on the side the list names, high confidence for the side;
    the party only when the list names one party on that side. No firm. Dated the day the list was imported."""
    out = []
    when = ""
    if seen:
        y, m, d = seen.split("-")
        months = ("Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")
        when = f" as of {months[int(m) - 1]} {int(d)}, {y}"
    # A list puts a party with claims both ways (a defendant's third-party demand or cross-claim, a plaintiff's answer
    # to a counterclaim) under both headings, with its attorneys under both. Such an attorney represents that party:
    # the plaintiff side when the party is the caption's plaintiff (the first party under the plaintiffs' heading, or
    # the party the title names before "v."), else the defendant side (a defendant that filed a third-party demand or
    # cross-claim). An attorney under both headings when no party is under both states no side. Medium, no party.
    pos = {side: {} for side in ("p", "d")}
    for side in ("p", "d"):
        for i, a in enumerate(entry.get(side) or []):
            pos[side].setdefault(_wl_list_key(a), i)
    dual_att = set(pos["p"]) & set(pos["d"])
    dual_side = _wl_dual_side(entry)
    if _wl_sides_swapped(entry):
        return [evidence(case, attorney=display_name(a), event="listed", date=seen, source_type="westlaw_docket",
                         confidence="medium", url=url,
                         quote=f"Listed in the Westlaw Dockets case list{when}, which names the caption's plaintiff "
                               "under the defendants' heading; side not stated")
                for a in dict.fromkeys((entry.get("p") or []) + (entry.get("d") or []))]
    for side, word in (("p", "plaintiff"), ("d", "defendant")):
        parties = entry.get(side + "p") or []
        party = parties[0] if len(parties) == 1 else ""
        for a in entry.get(side) or []:
            if _wl_list_key(a) in dual_att:
                if side == "d":
                    continue                                    # once, from the plaintiff heading
                w = dual_side
                q = (f"Listed under both the plaintiffs' and the defendants' attorneys in the Westlaw Dockets case list{when}"
                     + (f"; placed with the {w}s because the party listed under both headings is a {w} in the caption"
                        if w else ""))
                out.append(evidence(case, attorney=display_name(a), party_type=w, side=w, event="listed", date=seen,
                                    source_type="westlaw_docket", confidence="medium", url=url, quote=q))
                continue
            out.append(evidence(case, attorney=display_name(a), party=party, party_type=word, side=word,
                                event="listed", date=seen, source_type="westlaw_docket", confidence="high", url=url,
                                quote=f"Listed as {word}'s attorney in the Westlaw Dockets case list{when}"))
    return out
