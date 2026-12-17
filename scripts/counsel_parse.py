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

CONF_RANK = {"": 0, "low": 1, "medium": 2, "high": 3}

# ---------------------------------------------------------------- party types and sides
PLAINTIFF_TYPES = ("plaintiff", "petitioner", "claimant", "intervenor plaintiff")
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
    s = re.sub(r"\b(plaintiff|defendant|petitioner|respondent|claimant|intervenor|movant|garnishee)s\b", r"\1", s)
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
EMAIL_RE = re.compile(r"[\w.+'’-]+\s?@\s?[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?<![\d#])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]*\d{3}[\s.-]+\d{4}(?:\s*(?:x|ext\.?)\s*\d{1,5})?(?!\d)")
PHONE_LABEL_RE = re.compile(r"(?i)\b(?:telephone|tel|phone|ph|facsimile|fax|e-?mail|direct(?:\s+dial)?|cell|mobile)\b\s*(?:no\.?|number)?\s*[:.]?\s*"
                            r"(?:\(?\d[\d\s().-]{6,}\d)?|(?<![A-Za-z.])[TFPCDE]\s*:\s*(?:\(?\d[\d\s().-]{6,}\d)?")
PHONE_PAREN_RE = re.compile(r"(?i)\((?:office|facsimile|fax|direct|cell|mobile|tel(?:ephone)?|phone)\)")
STREET_WORDS = (r"Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Highway|Hwy|Lane|Ln|Parkway|Pkwy|Place|Pl|Court|Ct|"
                r"Way|Plaza|Circle|Cir|Square|Sq|Terrace|Ter|Trail|Trl|Row|Expressway|Expy|Loop|Pike|Center|Centre|"
                r"Building|Bldg|Tower|Suite|Ste|Floor")
STREET_RE = re.compile(rf"(?<![\w#])\d{{1,6}}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9.'’-]+\s+){{0,5}}?(?:{STREET_WORDS})\b\.?"
                       r"(?:,?\s*(?:Suite|Ste\.?|Floor|Fl\.?|Room|Rm\.?|Unit|#)\s*[\w-]+)?")
UNIT_RE = re.compile(r"(?i)\b(?:Suite|Ste\.)\s*[\w-]+|\bP\.?\s*O\.?\s*Box\s+\d+|\bPost\s+Office\s+Box\s+\d+|\b\d+(?:st|nd|rd|th)\s+Floor\b")
STATES = (r"A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|"
          r"Louisiana|Texas|Mississippi|Alabama|Florida|Georgia|California|New\s+York|Illinois|Tennessee|Oklahoma|Arkansas")
CITY_RE = re.compile(rf"(?:\b[A-Z][A-Za-z.'’-]*\s+){{0,3}}[A-Z][A-Za-z.'’-]*,?\s+(?:{STATES})\.?\s+\d{{5}}(?:-\d{{4}})?\b")
ADDRESS_LINE_RE = re.compile(rf"^\s*(?:\d{{1,6}}[A-Za-z]?\s+.*\b(?:{STREET_WORDS})\b|(?:Suite|Ste\.?|Floor|P\.?\s*O\.?\s*Box|"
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
    for line in str(text or "").splitlines() or [""]:
        if is_address_line(line) and not re.search(r"(?i)counsel|attorney|added to party|\bfor\b", line):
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
    t = re.sub(r"\s*([,;:|/])(?:\s*[,;:|/])+", r"\1", t)
    return " ".join(t.split()).strip(" ,;:|/")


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
    ev["party"] = clean(ev["party"], PARTY_MAX)
    ev["firm"] = clean(ev["firm"], 120)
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
             "vice", "admitted", "pending", "lead", "notary", "public", "commission", "witness"}


def _strip_suffix(name: str) -> tuple[str, str]:
    """'Gerald F. Slattery, Jr.' -> ('Gerald F. Slattery', 'jr'); also drops Esq. and T.A."""
    s = clean(name).replace("’", "'")
    suffix = ""
    while True:
        m = re.search(r"(?:,\s*|\s+)(Jr|Sr|II|III|IV|Esq|Esquire|T\.\s?A|TA)\.?\s*,?$", s, re.I)
        if not m:
            break
        tok = m.group(1).lower().replace(" ", "")
        if tok in ("jr", "sr", "ii", "iii", "iv") and not suffix:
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


def display_name(name) -> str:
    """'DONALD E. MCKAY, JR.' -> 'Donald E. McKay, Jr.'; mixed case is kept; spacing and ' , Jr.' are tidied."""
    s = clean(name).strip(" ,;:")
    s = re.sub(r"\s+,", ",", s)
    s = re.sub(r"^(?:/s/|s/)\s*", "", s)
    letters = [c for c in s if c.isalpha()]
    if letters and (all(c.isupper() for c in letters) or all(c.islower() for c in letters)):
        s = " ".join(_cap_word(w) for w in s.split())
    s = re.sub(r"(?i),?\s+(jr|sr)\.?$", lambda m: ", " + m.group(1).capitalize() + ".", s)
    return s[:NAME_MAX]


def _person_like(name: str) -> bool:
    """Two to six words that read as a person's name: no digits, no firm or court words."""
    s, _ = _strip_suffix(clean(name))
    s = re.sub(r"^(?:Mr|Mrs|Ms|Dr|Hon)\.?\s+", "", s)
    if not s or len(s) > NAME_MAX or re.search(r"[\d@&/\\()\[\]{}:;$%*_=+<>|~^\"]", s):
        return False
    toks = s.replace(",", " ").split()
    if not 2 <= len(toks) <= 6:
        return False
    if any(t.lower().strip(".'’") in NAME_STOP for t in toks):
        return False
    if not all(re.fullmatch(r"[A-Za-z][A-Za-z.'’-]*", t) for t in toks):
        return False
    if not toks[0][0].isupper() or not toks[-1][0].isupper():
        return False
    if len(toks[-1].strip(".")) < 2:          # ends on an initial: a cut-off name
        return False
    return any(len(t.strip(".'’")) >= 2 for t in toks[:-1]) or len(toks) >= 3


# ---------------------------------------------------------------- names of parties and firms
ENTITY_WORDS = {"inc", "incorporated", "llc", "lc", "corp", "corporation", "co", "company", "ltd", "limited", "lp",
                "llp", "lllp", "plc", "pllc", "pc", "apc", "aplc", "pa", "na", "sa", "ag", "gmbh", "bv", "nv", "et", "al"}
ALIAS_RE = re.compile(r"(?i)\s+(?:d/b/a|f/k/a|a/k/a|n/k/a|dba|fka|aka|formerly\s+known\s+as|doing\s+business\s+as)\b.*$")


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
    s = clean(name).strip(" ,;:")
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s).strip(" ,;:")
    letters = [c for c in s if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        out = []
        for i, w in enumerate(s.split()):
            core = w.rstrip(",;")
            tail = w[len(core):]
            if core.upper() in (x.upper() for x in FIRM_SUFFIXES) or re.fullmatch(r"(?:[A-Z]\.){2,}", core):
                out.append(core.upper() + tail)
            elif core == "&":
                out.append(w)
            elif i and core.lower() in SMALL_WORDS:
                out.append(core.lower() + tail)
            else:
                out.append(_cap_word(core) + tail)
        s = " ".join(out)
    return s[:120]


def norm_firm(name) -> str:
    """'Kean Miller LLP (New Orleans)' and 'KEAN MILLER (Baton Rouge)' -> 'kean miller'."""
    s = _ascii(clean(name))
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    s = re.sub(r"(?i),?\s*(?:a\s+)?professional\s+(?:law\s+)?corporation\b|,?\s*attorneys\s+at\s+law\b", "", s)
    s = s.lower().replace("&", " and ")
    s = re.sub(r"(?<=\w)\.(?=\w)", "", s).replace("'", "")
    toks = re.findall(r"[a-z0-9]+", s)
    while toks and toks[-1] in ENTITY_WORDS:
        toks.pop()
    if toks and toks[0] == "the":
        toks = toks[1:]
    return " ".join(toks)


def firm_from_contact(contact_raw) -> str:
    """The firm from a CM/ECF contact block: its first line, unless that line is an address, a telephone or email
    line, a city-state-zip line, or 'PRO SE'. Nothing else of the contact block is kept."""
    for line in str(contact_raw or "").splitlines():
        s = clean(line)
        if not s:
            continue
        if (re.search(r"(?i)\bpro\s*se\b", s) or is_contact_line(s) or is_address_line(s) or EMAIL_RE.search(s)
                or PHONE_RE.search(s) or re.match(r"^\d", s) or re.match(r"(?i)^(?:attorneys?\s+at\s+law|esq)", s)):
            return ""
        return display_firm(s)
    return ""


# ---------------------------------------------------------------- party lists in docket text and filings
ROLE_RE = re.compile(r"^(?:the\s+)?(?P<role>(?:(?:third[-\s]?party|intervenor|intervening|counter[-\s]?|cross[-\s]?|"
                     r"consolidated|limitation)\s*)?(?:plaintiffs?|defendants?|petitioners?|respondents?|claimants?|"
                     r"intervenors?|movants?|garnishees?|interested\s+part(?:y|ies))"
                     r"(?:\s*[-/]\s*(?:counter[-\s]?|cross[-\s]?)?(?:plaintiffs?|defendants?|claimants?)(?:-in-\w+)?)?)"
                     r"(?=$|[\s,:;.])\s*[,:;]?\s*", re.I)
ENTITY_PIECE_RE = re.compile(r"(?i)^(?:inc|incorporated|l\.?\s?l\.?\s?c|corp|corporation|co|company|ltd|limited|l\.?p|"
                             r"l\.?l\.?p|n\.?a|p\.?c|a\.?p\.?l\.?c|p\.?l\.?c|p\.?l\.?l\.?c|s\.?a|ag|gmbh|b\.?v|n\.?v|"
                             r"et\s+al|jr|sr|ii|iii|iv|esq)\.*,?$")
JOIN_PIECE_RE = re.compile(r"(?i)^(?:ex\s+rel|f/k/a|d/b/a|a/k/a|n/k/a|individually|through|as\s|in\s+(?:his|her|its|their)\s|"
                           r"on\s+behalf|successor|formerly|solely|personally|separately)")
TITLE_PIECE_RE = re.compile(r"^(?:Attorney\s+General|Secretary|Sheriff|Commissioner|Director|Warden|Mayor|Governor|"
                            r"Superintendent|Trustee|Administrator|Administratrix|Executor|Executrix|Tutor|Tutrix|Curator|"
                            r"Chairman|President)\b")
BAD_PARTY_RE = re.compile(r"\d:\d\d-|[()]|\b(?:MOTION|Motion|ORDER|Order|Stay|Entered|Exhibits?|EXHIBIT|Memorandum|"
                          r"MEMORANDUM|Document|Nos?\.|Pleadings?|Reply|REPLY|Response|RESPONSE|Opposition|Hearing|"
                          r"Judgment|Complaint|COMPLAINT|Leave|Remand|Submission|Attachments?|Filing|receipt|Notice|"
                          r"NOTICE|Cases?)\b")
ABBREV_END = {"inc", "co", "corp", "ltd", "jr", "sr", "bros", "no", "esq", "assn", "dept", "mfg", "intl", "natl", "st"}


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


def role_prefix(s: str) -> tuple[str, str]:
    """'Defendants Chevron U.S.A., Inc.' -> ('defendant', 'Chevron U.S.A., Inc.')."""
    m = ROLE_RE.match(clean(s))
    if not m:
        return "", clean(s)
    role = m.group("role")
    role = re.split(r"\s*[-/]\s*(?=(?:counter|cross)?[-\s]?(?:plaintiff|defendant|claimant))", role, maxsplit=1, flags=re.I)[0]
    return norm_party_type(role), clean(s)[m.end():].strip()


def _split_parties(s: str, on_and: bool) -> list[str]:
    """Split a list of party names on commas (and on 'and' in a judge's sentence), joining back 'Inc.', 'ex rel. ...',
    'Attorney General', and the 'State' of 'Louisiana, State'."""
    s = clean(s).strip(" ,;")
    if not s:
        return []
    connectors = re.search(r"(?i)\b(?:through|ex\s+rel|individually|d/b/a|f/k/a|a/k/a|on\s+behalf\s+of|as\s+(?:owner|successor|trustee|administrat))\b", s)
    chunks = re.split(r"\s+and\s+", s) if on_and and not connectors else [s]
    out: list[str] = []
    for ci, chunk in enumerate(chunks):
        pieces = [p.strip() for p in re.split(r"\s*;\s*|,\s+", chunk) if p.strip()]
        merged: list[str] = []
        for p in pieces:
            if merged and (ENTITY_PIECE_RE.match(p) or p[0].islower() or JOIN_PIECE_RE.match(p) or TITLE_PIECE_RE.match(p)
                           or p in ("State", "City", "Parish", "County", "Town", "Village")):
                merged[-1] += ", " + p
            else:
                merged.append(p)
        if ci and out and len(merged) == 1 and len(merged[0].split()) == 1 and not ENTITY_PIECE_RE.match(merged[0]):
            out[-1] += " and " + merged[0]          # "Wildlife and Fisheries"
            continue
        out.extend(merged)
    return [_strip_period(p) for p in out if _strip_period(p)]


def _party_ok(p: str) -> bool:
    return (2 <= len(p) <= PARTY_MAX and bool(re.search(r"[A-Za-z]{2}", p)) and (p[0].isupper() or p[0].isdigit())
            and not BAD_PARTY_RE.search(p))


def _family(p: str) -> str:
    t = norm_party(p).split()
    return t[0] if t else ""


def _display_party(p: str) -> str:
    """All-capitals party names from a filing read as 'Waffle House, Inc.'; docket text keeps CM/ECF's casing."""
    letters = [c for c in p if c.isalpha()]
    if len(letters) > 3 and all(c.isupper() for c in letters):
        return display_firm(p)
    return clean(p)


# ---------------------------------------------------------------- docket text (CM/ECF entries)
WORD = r"(?!(?:Signed|Attorneys?|Counsel|Plaintiffs?|Defendants?|Judge|Motion|MOTION|Order|ORDER|Filed|Entered|The|IT|IS|Is)\b)" \
       r"[A-Z](?:[a-z]+(?:['’-][A-Za-z]+)*['’]?|[A-Z]+(?:['’-][A-Z]+)*['’]?|[a-z]*[A-Z][a-z]+|['’][A-Z][a-z]+)"
INITIAL = r"[A-Z]\.?(?![A-Za-z])"
PARTICLE = r"(?:de|del|della|van|von|der|la|le|du|di|da)"
SUFFIX = r"(?:Jr\.?|Sr\.?|JR\.?|SR\.?|III|II|IV)(?![A-Za-z])"
NAME = rf"{WORD}(?:\s+(?:{INITIAL}|{WORD}|{PARTICLE}(?=\s+[A-Z]))){{1,4}}(?:,?\s+{SUFFIX})?"
NAMELIST = rf"{NAME}(?:\s*,\s*(?:and\s+)?{NAME}|\s+and\s+{NAME}){{0,6}}"

ENTERED_RE = re.compile(r"\s*\(Entered:\s*\d{1,2}/\d{1,2}/\d{2,4}\)[\s\S]*$")
CLERK_ONLY_RE = re.compile(r"^\s*(?:\*+\s*[A-Z ]+\*+\s*)?(?i:correction\s+of\s+docket\s+entry|directive\s+of\s+the\s+clerk|"
                           r"initial\s+case\s+assignment|case\s+reassigned|clerk'?s\s+(?:notice|certificate))")
DEFICIENT_RE = re.compile(r"^\s*\*+\s*DEFICIENT\s*\*+\s*", re.I)
ORDER_ENTRY_RE = re.compile(r"^(?:(?:AMENDED|SCHEDULING|TRANSFER|CONSENT|FINAL|PARTIAL)\s+)?(?:ORDER|JUDGMENT|MINUTE\s+ENTRY)\b")
JOINT_RE = re.compile(r"^(?:(?:EXPARTE/CONSENT|EXPARTE|EX\s+PARTE|Ex\s+Parte|CONSENT|Consent|UNOPPOSED|Unopposed)\s+)*(?:Joint|JOINT)\b")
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
BY_TERM_RE = re.compile(r"\s+re:?\s+(?=\d|rec\.|Rec\.|doc|R\.\s*Doc)|\s+(?:identifying|regarding|pursuant)\s|"
                        r"\.?\s*Motion\(s\)\s+will|\s+(?:as\s+to|to)\s+\d|\s+in\s+(?:support|opposition)\b|\s*\(|"
                        r"\s+(?:on|for)\s+(?:behalf|the\s+purpose)\b|\s+Signed\s+by\b")
CLAUSE_END_RE = re.compile(r"\s+Signed\s+by\b|\.?\s+IT\s+IS\b|\s*\(|\.?\s+Motion\(s\)|\.\s+(?=(?:The|This|Counsel|Any|All|"
                           r"Accordingly|Further)\b)")
PRO_SE_RE = re.compile(r"(?i)\bpro\s*se\b|\bin\s+proper\s+person\b|\bself[-\s]represented\b")


def _attachments_span(t: str) -> tuple[int, int]:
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
    return i, len(t)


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


def _by_list(main: str):
    """Parties named after 'filed by' or 'by' in an entry: (parties, pro_se_names), or None when the list cannot be
    read cleanly (several 'filed by', a phrase that is not a party name)."""
    filed = list(re.finditer(r"\bfiled\s+by\s+", main))
    if len(filed) > 1:
        return None
    if filed:
        start = filed[0].end()
    else:
        start = None
        for m in re.finditer(r"\s[Bb]y\s+(?=[A-Z])", main):
            if not re.match(r"(?:the\s+)?(?:Clerk|Judge|Magistrate|Court|CLERK|U\.\s?S\.\s+Mail)\b", main[m.end():]):
                start = m.end()
                break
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
        t = BY_TERM_RE.search(seg)
    if t:
        seg = seg[: t.start()]
    seg = _strip_period(seg.strip())
    ptype, rest = role_prefix(seg)
    parties = _split_parties(rest, on_and=False)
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


def _clause(s: str) -> str:
    m = CLAUSE_END_RE.search(s)
    return _strip_period(s[: m.start()] if m else s)


def _party_rows(s: str, on_and: bool = True) -> list[tuple[str, str]]:
    """'Defendants Chevron U.S.A., Inc. and Chevron U.S.A. Holdings, Inc.' -> [(name, 'defendant'), ...]; a list that
    does not read as party names gives []."""
    ptype, rest = role_prefix(_clause(s))
    parties = _split_parties(rest, on_and=on_and)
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
        by = _by_list(main)
        rows += _motion_events(main, case, base, by)
        rows += _filer_events(t, main, case, base, by, deficient, rows)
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
    for pat in (r"(?i:ORDER\s+granting)(?:\s+in\s+part)?\s+(\d{1,5})\b",
                r"IT\s+IS\s+ORDERED\s+that\s+(?:the\s+)?(\d{1,5})\s+(?:\w+\s+){0,6}?(?i:motion)\b[^.]{0,80}?\b(?:is|be)\s+GRANTED",
                r"(?i:granting)\s+(\d{1,5})\s+(?i:motion|ex\s*parte|exparte|consent|unopposed)"):
        m = re.search(pat, t)
        if m:
            return m.group(1)
    return ""


WITHDRAWN_RE = re.compile(rf"(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+(?:is|are)\s+(?:hereby\s+)?(?i:withdrawn)\s+"
                          rf"(?i:as\s+(?:counsel|attorneys?)(?:\s+of\s+record)?)")
SUBST_BY_RE = re.compile(rf"\s*(?i:and\s+substituted\s+by)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})")
TERMINATED_RE = re.compile(rf"(?i:attorneys?)\s+(?P<names>{NAMELIST})\s+(?i:terminated)\b")
ENROLL_GRANTED_RE = re.compile(rf"(?i:motion\s+to\s+enroll)\b[^.]*?\b(?i:attorneys?)\s+(?P<names>{NAMELIST})\s*,?\s+(?i:for)\s+(?P<p>.+)")
ADDED_ATTY_RE = re.compile(rf"(?i:added\s+attorneys?)\s+(?P<names>{NAMELIST})\s+(?i:for)\s+(?P<p>.+)")
PHV_RE = re.compile(rf"(?i:pro\s+hac\s+vice)\s+(?i:as\s+to|for|of)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})")


def _order_events(t, case, base) -> list[dict]:
    """Orders that withdraw, substitute, enroll, or admit counsel. A grant names the motion (`ref`), so the merger can
    take the party from the motion when the order does not name one."""
    out = []
    ref = _order_ref(t)
    granted = bool(re.search(r"(?i)\bgrant(?:ing|ed)\b", t))
    kind = ("substitute" if re.search(r"(?i)substitut", t) else "phv" if re.search(r"(?i)pro\s+hac\s+vice", t)
            else "enroll" if re.search(r"(?i)\benrol", t) else "withdraw" if re.search(r"(?i)withdr", t) else "")
    hb = dict(base, ref=ref, confidence="high")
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
                out.append(evidence(case, attorney=name, party=party, party_type=ptype,
                                    event="substituted_out" if sub else "withdrawn", quote=quote, **hb))
        if sub:
            for name in _names(sub.group("names")):
                for party, ptype in prow or [("", "")]:
                    out.append(evidence(case, attorney=name, party=party, party_type=ptype, event="substituted_in",
                                        quote=quote, **hb))
    for m in TERMINATED_RE.finditer(t):
        ev = {"withdraw": "withdrawn", "substitute": "substituted_out"}.get(kind, "terminated")
        for name in _names(m.group("names")):
            out.append(evidence(case, attorney=name, event=ev, quote=t, **hb))
    if granted:
        for rx, ev in ((ENROLL_GRANTED_RE, "substituted_in" if kind == "substitute" else "enroll_granted"),
                       (ADDED_ATTY_RE, {"substitute": "substituted_in", "phv": "phv_granted"}.get(kind, "enroll_granted"))):
            for m in rx.finditer(t):
                for name in _names(m.group("names")):
                    for party, ptype in _party_rows(m.group("p")) or [("", "")]:
                        out.append(evidence(case, attorney=name, party=party, party_type=ptype, event=ev, quote=t,
                                            roles=["pro hac vice"] if ev == "phv_granted" else [], **hb))
        if kind == "phv" and not any(r["event"] == "phv_granted" for r in out):
            for m in PHV_RE.finditer(t):
                for name in _names(m.group("names")):
                    out.append(evidence(case, attorney=name, event="phv_granted", quote=t, roles=["pro hac vice"], **hb))
    return out


WITHDRAW_MOTION_RE = re.compile(rf"(?i:motion\s+to\s+withdraw)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+"
                                rf"(?i:as\s+(?:counsel|attorneys?))")
SUB_MOTION_RE = re.compile(rf"(?i:attorneys?)\s+(?P<in>{NAMELIST})\s+(?i:to\s+be\s+substituted\s+(?:in\s+place\s+of|for))\s+"
                           rf"(?:(?i:attorneys?)\s+)?(?P<out>{NAMELIST})")
ENROLL_MOTION_RE = re.compile(rf"(?i:motion\s+to\s+enroll)\s+(?:(?i:attorneys?)\s+)?(?P<names>{NAMELIST})\s+"
                              rf"(?i:as\s+(?:additional\s+)?(?:counsel|attorneys?))")


def _motion_events(main, case, base, by) -> list[dict]:
    """Motions to withdraw, substitute, enroll, or appear pro hac vice that name the attorney. Pending until an order
    grants them; the party comes from the motion's 'by' list."""
    found: list[tuple[str, str, list[str]]] = []
    for m in WITHDRAW_MOTION_RE.finditer(main):
        found += [(n, "withdraw_motion", []) for n in _names(m.group("names"))]
    for m in SUB_MOTION_RE.finditer(main):
        found += [(n, "enroll_motion", []) for n in _names(m.group("in"))]
        found += [(n, "withdraw_motion", []) for n in _names(m.group("out"))]
    for m in ENROLL_MOTION_RE.finditer(main):
        found += [(n, "enroll_motion", []) for n in _names(m.group("names"))]
    if re.search(r"(?i)\bmotion\b", main):
        for m in PHV_RE.finditer(main):
            found += [(n, "phv_motion", ["pro hac vice"]) for n in _names(m.group("names"))]
    parties = by[0] if by else []
    out = []
    for name, ev, roles in found:
        for party, ptype in parties or [("", "")]:
            out.append(evidence(case, attorney=name, party=party, party_type=ptype, event=ev, roles=roles,
                                confidence="medium" if party else "low", quote=main, **base))
    return out


def _filer_events(t, main, case, base, by, deficient, prior) -> list[dict]:
    """The filing user's tag with the parties the entry names. One party, or parties of one family (two Chevron
    companies), give medium evidence; a list of unrelated parties gives low, because a joint filing lists every
    filer under the one attorney who filed it. Joint motions give none."""
    if by and by[1]:
        return [evidence(case, party=n, event="pro_se", pro_se=True, confidence="medium", quote=main, **base) for n in by[1]]
    tag = filer_tag(t)
    if not tag or not by or not by[0] or JOINT_RE.match(main):
        return []
    parties = by[0]
    conf = "medium" if len({_family(p) for p, _ in parties}) == 1 else "low"
    ev = "deficient" if deficient else "appearance" if NOA_PLAIN_RE.match(main) else "filed"
    out = []
    for party, ptype in parties:
        if any(r["event"] in ("appearance", "deficient") and same_person(r["attorney"], tag[0])
               and (same_party(r["party"], party) or norm_party(r["party"]) == norm_party(party)) for r in prior):
            continue
        out.append(evidence(case, attorney=tag[0], party=party, party_type=ptype, event=ev, confidence=conf,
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
    OCR's 'Document1' and an attachment's 'Document 1-2' (att '2') are read."""
    m = STAMP_RE.search(str(text or ""))
    if not m:
        return None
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
                           r"COURT\s+OF\s+APPEAL,?\s+(?:FIRST|SECOND|THIRD|FOURTH|FIFTH)\s+CIRCUIT|\d+\s*(?:ST|ND|RD|TH)\s+JUDICIAL")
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


def _kind(titles: list[str], upper: str, state: bool) -> str:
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
        ("amended_complaint", lambda t: re.search(r"\b(?:AMENDED|SUPPLEMENTAL)\b.*\bCOMPLAINT\b", t) and not NOT_COMPLAINT_LEAD.match(t)),
        ("complaint", lambda t: not NOT_COMPLAINT_LEAD.match(t) and (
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
    return "other"


# ---------------------------------------------------------------- signature blocks
RESP_RE = re.compile(r"(?i)\brespectfully\s+submitted\b")
SLASH_RE = re.compile(r"(?<![A-Za-z0-9/])/?s/\s*(?P<name>[^/]*)$")
BAR_RE = re.compile(r"(?:^|(?<=[\s,(]))\s*(?:"
                    r"(?:(?:La\.?|Louisiana|LA|Tex\.?|Texas|TX|Miss\.?|Mississippi|MS|Ala\.?|Alabama|Fla\.?|Florida|Ga\.?|"
                    r"Georgia|Cal\.?|California|Ill\.?|Illinois|Oregon|Ore\.?|D\.\s?C\.?|DC|Va\.?|Virginia|N\.\s?Y\.?|NY|State)\s+)?"
                    r"(?:Bar\s*(?:Roll\s*)?(?:No\.?|Number|#|Num\.?|ID)|Bar\s+Roll|LSBA\s*(?:No\.?|#)?|Roll\s+No\.?)\s*[:.]?\s*#?\s*(?P<n1>\d{3,8})"
                    r"|(?:La\.?|LA)\s*#\s*(?P<n2>\d{3,8})"
                    r"|#\s*(?P<n3>\d{3,8})"
                    r"|(?<=\()No\.\s*(?P<n4>\d{3,8})(?=\))"
                    r")(?![\d/])")
PHV_MARK_RE = re.compile(r"(?i)\(?\s*(?:admitted\s+)?pro\s+hac\s+vice(?:\s+(?:admission\s+)?(?:pending|forthcoming|to\s+be\s+filed))?\s*\)?")
TA_RE = re.compile(r"(?i)(?:^|[\s,(])T\.\s?A\.?(?:$|[\s,)])|\btrial\s+attorney\b")
REP_RE = re.compile(r"^\s*(?:(?:(?:Attorneys?|Counsel|Lawyers?)(?:\s+of\s+record)?\s+(?:for|to))|On\s+behalf\s+of|Representing)\b"
                    r"\s*:?\s*(?P<who>.*)$", re.I)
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


def _doc_lines(pages) -> list[str]:
    """All lines of the pages, with the CM/ECF stamp lines taken out."""
    out = []
    for p in pages:
        for raw in str(p or "").splitlines():
            s = clean(raw)
            if s and (STAMP_LINE_RE.search(s) or STAMP_RE.search(s)):
                continue
            out.append(s)
    return out


def _firm_like(s: str) -> bool:
    if not s or len(s) > 100 or REP_RE.match(s) or RESP_RE.search(s) or SLASH_RE.search(s) or BAR_RE.search(s):
        return False
    if is_address_line(s) or is_contact_line(s) or re.search(r"(?i)\bat\s+law\b|\bcounsel\b|\bjudge\b", s):
        return False
    if re.search(r"(?i)\b(?:llp|llc|plc|aplc|pllc)\b|\bL\.L\.[CP]\.?|\bLaw\s+(?:Firm|Offices?|Group)\b", s):
        return True
    letters = [c for c in s if c.isalpha()]
    return bool(FIRM_MARK_RE.search(s)) and bool(letters) and (
        sum(c.isupper() for c in letters) / len(letters) > 0.8 or "&" in s or re.search(r"\b(?:P\.\s?C|L\.?C)\b", s))


def _attorney_on_line(s: str):
    """(name, bar, roles) for a line naming an attorney with a bar number or a pro hac vice mark, else None."""
    roles = []
    if TA_RE.search(s):
        roles.append("trial attorney")
    m = BAR_RE.search(s)
    if m:
        name = s[: m.start()]
        bar = next(g for g in m.group("n1", "n2", "n3", "n4") if g)
    else:
        pm = PHV_MARK_RE.search(s)
        if not pm or not re.search(r"(?i)pro\s+hac", s):
            return None
        name, bar = s[: pm.start()], ""
        roles.append("pro hac vice")
    name = re.sub(r"(?i)[\s,(]*(?:t\.\s?a\.?|esq\.?|trial\s+attorney)[\s,)]*$", "", name)
    name = re.sub(r"^(?:/s/|s/)\s*", "", name).strip(" ,;:(")
    return (name, bar, roles)


def _parse_rep(who: str) -> dict:
    """'Counsel for Waffle House, Inc.' -> parties ['Waffle House, Inc.']; 'COUNSEL FOR DEFENDANTS' -> side only."""
    w = _strip_period(clean(who)).strip(" :")
    w = re.sub(r"(?i)^the\s+", "", w)
    ptype, rest = role_prefix(w)
    rest = re.sub(r"(?i)^(?:the\s+|all\s+)", "", rest).strip(" ,:")
    if rest and (rest[0].islower() or re.match(r"(?i)^(?:plaintiffs?|defendants?)$", rest)):
        if re.match(r"(?i)^(?:plaintiffs?|defendants?)$", rest) and not ptype:
            ptype, rest = norm_party_type(rest), ""
        else:
            return {"ok": False}
    if not ptype and not rest:
        return {"ok": False}
    parties = []
    if rest:
        parties = [_display_party(p) for p in _split_parties(rest, on_and=True) if _party_ok(p)]
        if not parties:
            return {"ok": bool(ptype), "party_type": ptype, "parties": []}
    return {"ok": True, "party_type": ptype, "parties": parties}


def _caption_text(line: str) -> str:
    return re.split(r"\s[*)§:|}]|\s{3,}|\s\)$", line)[0].strip(" ,;:*)§")


def _caption_side(first_lines: list[str], party: str) -> str:
    """The side the caption gives a party: its name, then 'Plaintiff' or 'Defendant' within four lines."""
    want = norm_party(party).split()
    if not want:
        return ""
    for i, line in enumerate(first_lines[:60]):
        have = norm_party(_caption_text(line)).split()
        if not have or not any(have[k:k + len(want)] == want for k in range(len(have) - len(want) + 1)):
            continue
        for nxt in first_lines[i: i + 5]:
            if nxt is not line and re.match(r"(?i)^\W*(?:v\.?|vs\.?|versus)\W*$", nxt):
                break
            m = re.search(r"(?i)(?:^|[\s,)*:])(plaintiffs?|petitioners?|defendants?|respondents?)\b[\s,.;:)*§}]*", nxt)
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
                return display_name(cand) if _person_like(cand) or _party_ok(cand) else ""
            return ""
    return ""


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
            if STOP_RE.search(t) or JUDGE_RE.search(t) or CERT_RE.search(t):
                break
            if t:
                seen += 1
                if len(t) > 90 and len(re.findall(r"\b[a-z]{3,}\b", t)) >= 8 and j - i > 3:
                    break
            j += 1
        blocks.append((start, i, j))
        i = j
    return blocks


def _block_entries(lines: list[str], a: int, b: int) -> tuple[list[dict], list[tuple[int, dict]], list[tuple[int, str]]]:
    """Attorneys, representation lines, and firm lines in one block."""
    atts: list[dict] = []
    reps: list[tuple[int, dict]] = []
    firms: list[tuple[int, str]] = []
    k = a
    while k < b:
        s = lines[k]
        if not s:
            k += 1
            continue
        rm = REP_RE.match(s) or FOR_HEAD_RE.match(s)
        if not rm and re.match(r"^\s*For\s+[A-Z]", s) and k + 1 < b and lines[k + 1].endswith(":") and len(s) < 150:
            rm = FOR_HEAD_RE.match(s + " " + lines[k + 1])
            if rm:
                k += 1
        if rm:
            who = rm.group("who")
            if (not who or who.endswith(",") or re.search(r"(?i)\band$", who)) and k + 1 < b and lines[k + 1] \
                    and not is_address_line(lines[k + 1]) and not is_contact_line(lines[k + 1]):
                who = (who + " " + lines[k + 1]).strip()
                k += 1
            info = _parse_rep(who)
            if info.get("ok"):
                reps.append((k, dict(info, line=clean(s))))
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
            nm = (nm[: bm.start()] if bm else nm).strip(" ,;:(")
            if _person_like(nm):
                atts.append({"name": nm, "bar": bm and next(g for g in bm.group("n1", "n2", "n3", "n4") if g) or "",
                             "roles": [], "idx": k, "line": s, "signer": True})
        elif found:
            name, bar, roles = found
            if not name and k > a:
                prev = next((lines[q] for q in range(k - 1, max(a - 1, k - 3), -1) if lines[q]), "")
                prev = re.sub(r"^(?:/s/|s/)\s*", "", prev).strip(" ,")
                if _person_like(prev) and not any(same_person(prev, x["name"]) for x in atts):
                    name = prev
            if _person_like(name):
                atts.append({"name": name, "bar": bar, "roles": roles, "idx": k, "line": s, "signer": False})
        elif _firm_like(s):
            firms.append((k, s))
        k += 1
    for idx in [q for q in range(a, b) if JUDGE_RE.search(lines[q])]:
        atts = [x for x in atts if not 0 < idx - x["idx"] <= 2]
    return atts, reps, firms


def _assign(items: list[int], reps: list[tuple[int, dict]], att_first: bool):
    """Which representation line governs each attorney: one line governs all; with several, the next one below when
    the block lists attorneys first, else the nearest one above."""
    if not reps:
        return [None for _ in items]
    if len(reps) == 1:
        return [reps[0] for _ in items]
    out = []
    for idx in items:
        if att_first:
            out.append(next((r for r in reps if r[0] > idx), None))
        else:
            out.append(next((r for r in reversed(reps) if r[0] < idx), None))
    return out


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
    stamps = [s for s in (cmecf_stamp(p) for p in pages) if s]
    if c and any(s["case"] != c for s in stamps):
        return []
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
    lines = _doc_lines(pages)
    base = {"doc": str(doc or ""), "date": str(date or "")[:10], "url": str(url or ""), "source_type": "document_signature"}
    out: list[dict] = []
    for a, anchor, b in _blocks(lines):
        atts, reps, firms = _block_entries(lines, a, b)
        atts = _merge_attorneys(atts)
        if not atts:
            continue
        att_first = bool(reps) and atts[0]["idx"] < reps[0][0]
        governing = _assign([x["idx"] for x in atts], reps, att_first)
        for x, rep in zip(atts, governing):
            same_seg = [f for f in firms if rep is None or _assign([f[0]], reps, att_first)[0] is rep]
            firm = min(same_seg, key=lambda f: abs(f[0] - x["idx"]))[1] if same_seg else ""
            out += _signature_rows(case, x, rep, firm, base, cap, kind_side, first_lines, parties)
    if not out:
        out += _pro_se_rows(case, pages, lines, first_lines, k, base, cap)
    return _dedupe(out)


def _signature_rows(case, x, rep, firm, base, cap, kind_side, first_lines, parties) -> list[dict]:
    name = display_name(x["name"])
    quote = " | ".join(q for q in (x["line"], firm, rep[1]["line"] if rep else "") if q)
    common = dict(base, attorney=name, firm=display_firm(firm) if firm else "", bar=x["bar"], roles=x["roles"],
                  event="signed", quote=quote)
    rows = []
    info = rep[1] if rep else None
    if info and info["parties"]:
        for party in info["parties"][:MAX_FILER_PARTIES]:
            side = side_of(info["party_type"]) if info["party_type"] else ""
            if not side:
                cs = _caption_side(first_lines, party)
                side = cs if not kind_side or not cs or cs == kind_side else ""
                side = side or (kind_side if not cs else side)
            ptype = info["party_type"] or (side if side in ("plaintiff", "defendant") else "")
            rows.append(evidence(case, party=party, party_type=ptype, side=side, confidence=_cap("high", cap), **common))
        return rows
    side = side_of(info["party_type"]) if info else kind_side
    if not side:
        return [evidence(case, confidence="low", **common)]
    party = _fill_party(side, parties, first_lines)
    ptype = (info["party_type"] if info else "") or side
    return [evidence(case, party=party, party_type=ptype, side=side, confidence=_cap("medium", cap), **common)]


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


def _pro_se_rows(case, pages, lines, first_lines, kind, base, cap) -> list[dict]:
    """A party who signs for itself. Medium when the paper says 'pro se' beside the signature; low when a complaint
    has a signature, no bar number, and no word of counsel anywhere (an image-only signature page)."""
    text = "\n".join(lines)
    if BAR_RE.search(text) and any(_attorney_on_line(x) and _person_like(_attorney_on_line(x)[0]) for x in lines):
        return []
    tail = lines[-160:]
    plaintiff = _caption_plaintiff(first_lines)
    for i, s in enumerate(tail):
        if PRO_SE_RE.search(s) and not re.search(r"(?i)attorney|counsel", s):
            near = [re.sub(r"^(?:/s/|s/)\s*", "", x) for x in tail[max(0, i - 2): i + 3]]
            near = [re.sub(r"(?i)[,\s(]*\bpro\s*se\b.*$", "", x).strip(" ,") for x in near]
            who = next((display_name(x) for x in near if _person_like(x)), plaintiff)
            if who:
                return [evidence(case, party=who, party_type="plaintiff" if who == plaintiff else "", event="pro_se",
                                 pro_se=True, confidence=_cap("medium", cap), quote=s, **base)]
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
    for region, s in regions:
        for name, bar, firm, line in _cover_entries(region):
            out.append(evidence(case, attorney=name, bar=bar, firm=firm, side=s, party_type=s, confidence="medium",
                                quote=line, **base))
    att = re.search(r"(?i)\(?\s*attorneys?\s+for\s+(plaintiffs?|defendants?)\s*\)?", t)
    if att:
        lines = _doc_lines([t[att.end():]])
        atts, reps, firms = _block_entries(lines, 0, len(lines))
        atts = _merge_attorneys(atts)
        s = side_of(att.group(1))
        att_first = bool(reps) and bool(atts) and atts[0]["idx"] < reps[0][0]
        for x, rep in zip(atts, _assign([y["idx"] for y in atts], reps, att_first)):
            firm = min(firms, key=lambda f: abs(f[0] - x["idx"]))[1] if firms else ""
            for party in (rep[1]["parties"] if rep and rep[1].get("parties") else [""])[:MAX_FILER_PARTIES]:
                out.append(evidence(case, attorney=display_name(x["name"]), bar=x["bar"], firm=display_firm(firm) if firm else "",
                                    party=party, side=s, party_type=s, confidence="medium",
                                    quote=" | ".join(q for q in (x["line"], rep[1]["line"] if rep else "") if q), **base))
    sig = re.search(r"(?i)(?<![A-Za-z0-9/])/?s/\s*(?P<n>[A-Z][A-Za-z.'’ -]{3,60}?)\s*$", t, re.M)
    if sig and _person_like(sig.group("n")):
        name = display_name(sig.group("n"))
        if not any(same_person(name, r["attorney"]) for r in out):
            s = side if side in ("plaintiff", "defendant") else ""
            out.append(evidence(case, attorney=name, side=s, party_type=s, confidence="medium" if s else "low",
                                quote=f"Civil cover sheet signed: /s/ {name}", **base))
    return _dedupe(out)


def _cover_entries(region: str):
    """(name, bar, firm, line) for each attorney in a labeled cover-sheet box."""
    out = []
    firm = ""
    for raw in region.splitlines():
        line = clean(raw)
        if not line or is_contact_line(line) or is_address_line(line) or re.search(r"(?i)see\s+attach", line):
            continue
        pieces = _split_parties(line, on_and=False) or [line]
        for p in pieces:
            if _firm_like(p) or FIRM_MARK_RE.search(p):
                firm = display_firm(p)
        for p in pieces:
            found = _attorney_on_line(p)
            name, bar = (found[0], found[1]) if found else (re.sub(r"(?i),?\s*esq\.?$", "", p), "")
            if _person_like(name) and not FIRM_MARK_RE.search(name):
                out.append((display_name(name), bar, firm, line))
    return [(n, b, firm or f, ln) for n, b, f, ln in out]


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
        for line in block:
            s = clean(line)
            if not s:
                continue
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
        out.append(evidence(case, attorney=a["name"], firm=a["firm"], roles=roles,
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
