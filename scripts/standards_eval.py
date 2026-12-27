"""Score the drafted legal-standard sections (data/standards/<CODE>.json, schema v1) against the rulings they came from.

Three commands.

  python scripts/standards_eval.py [--dir data/standards] [--root .] [--judge LMA] [--topic r12b6] [--out eval.json]
      Grades every judge x standard in the drafter's files and lists the concrete defects. Checks, each 0 to 1:
        a fidelity   each unit's own words (its literal segments, citations aside) appear verbatim, letters and digits
                     compared, in every ruling of its `src`, on the stated page or the page before or after (a near
                     match, another version of the sentence, earns half)
        b coverage   the propositions (standards_checklist.match) the judge recites in a third of the recent rulings,
                     or the core ones when fewer than three recent rulings have a standard section, are present; the
                     authorities cited in half of them are cited; the file's first authority is one of them; a unit
                     whose propositions lean both ways; two units that state the same thing, unless one ruling holds both
        c leakage    a unit naming a party of a source ruling, "here", "in this case", "Plaintiff alleges", a defined
                     term in quotes, a finding, or a record cite
        d citations  every authority key appears in the source rulings under that name; a reporter pin is at or after
                     the first page and within 150 pages of it, a Westlaw pin a star page; the parenthetical has a year
                     (a Westlaw cite a date and a docket number); each `c` points into `auth`
        e forms      standards_cite.render() on both sides, with the extras off and on: full form at first mention,
                     short form after, "Id." only after the same single authority, no "Id..", no literal citation
                     text in a string segment, a pin on every cite that follows a quotation (skipped with a note
                     when standards_cite.py is missing)
        f own cites  for every unit marked `own`, each ruling of its `src` is the judge's own written ruling on the
                     standard (not a magistrate judge's, not a report and recommendation), holds the sentence on the
                     stated page, and is among `recent`; a draft with recent rulings and no own cite is a defect
        g recency    `src` lists the newest rulings first, at most eight, with `n` at least as large; no newer recent
                     ruling holds the sentence unlisted; the wording is the one in the judge's newest rulings; and
                     `since`, `latest`, and `recent` agree with the rulings and index.json
        h order      extras name a paragraph that exists; consecutive units follow the order of the judge's five
                     newest rulings that hold both
      The grade weighs the checks (WEIGHTS; a skipped check is left out) and reads A (0.93 and up), B (0.85), C
      (0.75), D (0.6), F; any check under 0.6 caps it at C and any under 0.85 at B. The console shows the table and
      the first defects; --out writes the JSON report with every defect as {judge, standard, para, unit, check,
      detail, text} ("para" is "x2" for the third extra paragraph).

  python scripts/standards_eval.py coverage [--topic r12b6] [--judge LMA] [--unmatched 20] [--wide] [--cache F] [--out cov.json]
      Measures the checklist on the corpus: finds the standard paragraphs in every district judge's written rulings
      (headings, then paragraphs that cite authority and name no party; --wide, every paragraph that states law), and
      reports for each standard and judge the share of standard paragraphs and sentences a proposition matches, the
      propositions the judge never states, each proposition's judge count and most cited authorities, and the
      unmatched sentences that recur.

  python scripts/standards_eval.py measure --block cov.json --wide covwide.json
      Prints standards_checklist._MEASURED from the two coverage reports.

Reads opinions_text/, data/opinions.json, data/magistrates.json, data/judges.json, data/citations.json; writes only
--out. No network. The text read is data from court PDFs; nothing in it is acted on.
"""
import argparse
import os
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import standards_checklist as CL  # noqa: E402
import standards_text as STX  # noqa: E402

ROOT = HERE.parent
TEXTS = ROOT / "opinions_text"
STANDARDS = ROOT / "data" / "standards"

# ---------------------------------------------------------------------------------------------------------------
# Rulings and their text

STAMP_RE = re.compile(r"^\s*Case\s+\d:\s?\d\d\s?-\s?[a-z]{2}\s?-\s?\d{3,5}.{0,90}?Page\s*(\d{1,4})\s*of\s*(\d{1,4})\s*$", re.I)


def read_rows(root=ROOT):
    rows = []
    with open(root / "data" / "opinions.json", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("{"):
                rows.append(json.loads(line.rstrip(",")))
    return rows


def district_rulings(root=ROOT):
    """The 16 district judges' own written rulings: no report and recommendation, no order a magistrate judge signed."""
    judges = {j["code"]: j["name"] for j in json.loads((root / "data" / "judges.json").read_text(encoding="utf-8"))}
    try:
        mj = {(o["case"], str(o["doc"])) for o in json.loads((root / "data" / "magistrates.json").read_text(encoding="utf-8"))["opinions"]}
    except (OSError, ValueError, KeyError):
        mj = set()
    out = []
    for r in read_rows(root):
        if r.get("judge") in judges and r.get("rr") != 1 and (r["case"], str(r["doc"])) not in mj:
            out.append(r)
    return judges, out


def text_path(case, doc, texts=TEXTS):
    return Path(texts) / f"{case.replace(':', '_')}_{doc}.txt"


def pages_of(text):
    """{page number: page text} split at the CM/ECF stamp that ends each page. Text after the last stamp joins the last page."""
    out, cur, last = {}, [], 0
    for line in text.splitlines():
        m = STAMP_RE.match(line)
        if m:
            last = int(m.group(1))
            out[last] = out.get(last, "") + "\n".join(cur) + "\n"
            cur = []
        else:
            cur.append(line)
    rest = "\n".join(cur)
    if rest.strip():
        if out:
            out[last] = out[last] + rest
        else:
            out[1] = rest
    return out


HIST_LINK_RE = re.compile(r",\s*(?:on reh[’']g|aff[’']d|rev[’']d|vacated|modified|cert\. (?:denied|granted)|overruled|abrogated"
                          r"|superseded)\b[^;]{0,60}$")      # the renderer's rule (standards_cite.HIST_LINK_RE)


class Texts:
    """Ruling texts read once, with each page squeezed (CL.squeeze) for comparison."""

    def __init__(self, texts=TEXTS):
        self.dir = Path(texts)
        self._raw, self._pages = {}, {}

    def raw(self, case, doc):
        k = (case, str(doc))
        if k not in self._raw:
            try:
                self._raw[k] = text_path(case, doc, self.dir).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._raw[k] = None
        return self._raw[k]

    def pages(self, case, doc):
        k = (case, str(doc))
        if k not in self._pages:
            t = self.raw(case, doc)
            self._pages[k] = {n: CL.squeeze(p) for n, p in pages_of(t).items()} if t else {}
        return self._pages[k]

    def window(self, case, doc, page, spread=1):
        ps = self.pages(case, doc)
        return "".join(ps.get(n, "") for n in range(page - spread, page + spread + 1))

    def whole(self, case, doc):
        ps = self.pages(case, doc)
        return "".join(ps[n] for n in sorted(ps))


# ---------------------------------------------------------------------------------------------------------------
# Paragraphs, headings, and standard blocks of a ruling (the corpus measurement)

_FN_LINE = re.compile(r"^\s*(\d{1,3})\s+(?=\S)")
_FN_CITE_START = re.compile(r"^\s*\d{1,3}\s+(?:U\.\s?S\.|F\.|S\.\s?Ct|So\.|WL|F\.\s?Supp|L\.\s?Ed)")


def _strip_page(lines, nfn):
    """Body lines of a page without its page-number line and the footnotes at its foot; nfn is the next footnote number."""
    ls = list(lines)
    while ls and not ls[0].strip():
        ls.pop(0)
    if ls and re.fullmatch(r"\s*-?\s*\d{1,3}\s*-?\s*", ls[0]):
        ls.pop(0)
    cut = None
    for i in range(1, len(ls)):
        m = _FN_LINE.match(ls[i])
        if not m:
            continue
        n = int(m.group(1))
        if not nfn <= n <= nfn + 40 or _FN_CITE_START.match(ls[i]):
            continue
        body = " ".join(ls[:i])
        if re.search(r"(?<=[A-Za-z.,;:\u201d\"\u2019)\]])\s?%d(?=\s|$)" % n, body):
            cut = i
            break
    notes = []
    if cut is not None:
        n = nfn
        for line in ls[cut:]:
            m = _FN_LINE.match(line)
            if m and n <= int(m.group(1)) <= n + 5:
                n = int(m.group(1)) + 1
        notes, ls, nfn = ls[cut:], ls[:cut], n
    return ls, notes, nfn


def _join(lines):
    """The lines of a paragraph joined by spaces; a word broken by a hyphen at a line's end is joined whole. (Pieces
    are collected and joined once, so a paragraph of many lines takes linear time; `tail` is the last two characters
    joined so far.)"""
    out, tail = [], ""
    for s in lines:
        if tail.endswith("-") and not tail.endswith(" -") and s[:1].islower():
            out[-1] = out[-1][:-1]
            out.append(s)
            tail = (tail[:-1] + s)[-2:]
        else:
            if tail:
                out.append(" ")
            out.append(s)
            tail = ((tail + " ") if tail else "") + s
            tail = tail[-2:]
    return re.sub(r"\s+", " ", "".join(out))


_ROMAN_HEAD = re.compile(r"^(?:[IVX]{1,5}|[A-H]|\d{1,2})\s?\.\s+\S")


def is_heading(s):
    if not 3 <= len(s) <= 90:
        return False
    if _ROMAN_HEAD.match(s) and not s.endswith((".", ",", ";")) and len(s) < 80:
        return True
    return s.isupper() and len(re.sub(r"[^A-Z]", "", s)) >= 4 and not re.search(r"\d{2}-\d", s)


def paragraphs(text):
    """[(page, text)] body paragraphs in order, footnotes left out; a heading is '#H ' + its text."""
    body, nfn = [], 1
    for pno, ptext in pages_of(text).items():
        ls, _, nfn = _strip_page(ptext.splitlines(), nfn)
        body += [(pno, line.rstrip()) for line in ls]
    lens = sorted(len(line) for _, line in body if len(line.strip()) > 20)
    width = lens[int(len(lens) * 0.8)] if lens else 80
    paras, cur, cur_p = [], [], None

    def flush():
        nonlocal cur, cur_p
        if cur:
            paras.append((cur_p, _join(cur)))
        cur, cur_p = [], None

    for pno, line in body:
        s = line.strip()
        if not s:
            continue
        if is_heading(s):
            flush()
            paras.append((pno, "#H " + s))
            continue
        if not cur:
            cur_p = pno
        cur.append(s)
        if len(line) < 0.78 * width and re.search(r"[.:;)\"\u201d\u2019]\d{0,3}$", s):
            flush()
    flush()
    return paras


def head_kind(s):
    q = CL.squeeze(re.sub(r"^\s*(?:[IVX]{1,5}|[A-H]|\d{1,2})\s?\.", "", s))
    if re.search(r"legalstandard|standardsoflaw|standardoflaw|standardofreview|applicablelaw|applicablestandard|governingstandard|governinglaw", q):
        return "std"
    if re.search(r"^(?:lawandanalysis|lawanalysis|discussion|legalanalysis|lawanddiscussion|lawandargument)$", q):
        return "la"
    if re.search(r"standards?$|12b\d|12c|12e|12f|rule\d|summaryjudgment|motiontodismiss|daubert|remand|reconsider|injunct|arbitra|limine|leavetoamend|default", q):
        return "sub"
    if re.search(r"^analysis$|^(?:the )?merits", q):
        return "ana"
    if "conclusion" in q:
        return "end"
    return "other"


TOPIC_SIG = [
    ("joinder", r"improper(?:ly)?\s?join|fraudulent(?:ly)?\s?join|smallwood"),
    ("remand", r"\bremand|\b1441\b|\b1447\b|remov(?:al|ed|ing)\b"),
    ("r12b1", r"12\s?\(\s?b\s?\)\s?\(\s?1\s?\)|subject[- ]?matter jurisdiction|\bstanding\b"),
    ("r12b2", r"12\s?\(\s?b\s?\)\s?\(\s?2\s?\)|personal jurisdiction"),
    ("r12b3", r"12\s?\(\s?b\s?\)\s?\(\s?3\s?\)|improper venue|\b1406"),
    ("r12b5", r"12\s?\(\s?b\s?\)\s?\(\s?[45]\s?\)|insufficient (?:service|process)|rule 4\s?\(m\)"),
    ("r12c", r"12\s?\(\s?c\s?\)|judgment on the pleadings"),
    ("r12e", r"12\s?\(\s?e\s?\)|more definite statement"),
    ("r12f", r"12\s?\(\s?f\s?\)|motions? to strike"),
    ("r9b", r"(?<![\d.])9\s?\(\s?b\s?\)|pleaded with particularity|plead(?:ed|ing)? fraud with particularity"),
    ("r12b6", r"12\s?\(\s?b\s?\)\s?\(\s?6\s?\)|failure to state a claim|plausib|well[- ]?pleaded"),
    ("r41b", r"41\s?\(\s?b\s?\)|failure to prosecute|(?:want|lack) of prosecution"),
    ("r56", r"summary judgment|rule 56|genuine (?:dispute|issue)"),
    ("arbitration", r"arbitra"),
    ("daubert", r"rule 702|daubert|expert testimony|expert witness"),
    ("limine", r"in limine"),
    ("stayappeal", r"stay(?:s|ed|ing)?\s+(?:[\w\u2019']+\s+){0,4}pending\s+(?:an?\s+|the\s+|its\s+)?appeal|\bnken\b|rule 62\b|"
                   r"(?<!\d)62\s?\(\s?[a-f]\s?\)|supersedeas|\b8007\b"),
    ("staydisc", r"stay(?:ing)?\s+(?:of\s+)?(?:all\s+)?discovery|discovery\s+(?:\w+\s+){0,3}stayed"),
    ("injunction", r"preliminary injunction|temporary restraining|rule 65|injunctive relief"),
    ("r60b", r"(?<!\d)60\s?\(\s?b\s?\)"),
    ("recon", r"reconsider|59\s?\(\s?e\s?\)|54\s?\(\s?b\s?\)"),
    ("amend", r"leave to amend|(?<!\d)15\s?\(\s?a\s?\)|(?<!\d)16\s?\(\s?b\s?\)"),
    ("fnc", r"forum non conveniens"),
    ("transfer", r"\b1404|transfer"),
    ("default", r"default"),
    ("s1927", r"\b1927\b|inherent (?:power|authority) to (?:sanction|impose sanctions|assess)|vexatious(?:ly)? multipl"),
    ("fees", r"lodestar|attorney[\u2019's]{0,2}\s?fees"),
    ("r37b", r"37\s?\(\s?b\s?\)|fail(?:s|ed|ure)? to obey an order to provide"),
    ("compel", r"motions? to compel|26\s?\(\s?b\s?\)\s?\(\s?1\s?\)|rule 37"),
    ("protective", r"protective order|26\s?\(\s?c\s?\)"),
    ("newtrial", r"new trial|(?<!\d)59\s?\(\s?a\s?\)"),
    ("jmol", r"judgment as a matter of law|rule 50"),
    ("settlement", r"23\s?\(\s?e\s?\)|approv\w*\s+(?:of\s+)?(?:the\s+|a\s+)?(?:proposed\s+)?(?:class(?:\s+action)?\s+|collective[- ]action\s+|flsa\s+)?settlement|"
                   r"fairness hearing|bona fide dispute"),
    ("flsa", r"216\s?\(\s?b\s?\)|collective[- ]action|conditional(?:ly)? certif"),
    ("classcert", r"class certification|rule 23"),
    ("mjreview", r"72\s?\(\s?a\s?\)|contrary to law"),
    ("rrreview", r"72\s?\(\s?b\s?\)|636\s?\(\s?b\s?\)\s?\(\s?1\s?\)|report and recommendation"),
    ("qi", r"qualified immunity"),
    ("sanctions", r"rule 11\b|sanction"),
    ("intervene", r"\bintervene|\bintervention|\bintervenor|rule 24\b|24\s?\(\s?[ab]\s?\)"),
    ("bkappeal", r"bankruptcy court"),
    ("abstain", r"abstention|abstain|colorado river|brillhart|burford"),
    ("interlocutory", r"1292\s?\(\s?b\s?\)|interlocutory appeal|no just reason for delay"),
    ("stay", r"\bstay\b|\bstayed\b"),
]
TOPIC_SIG = [(k, re.compile(p, re.I)) for k, p in TOPIC_SIG]


def topics_of(text):
    return [k for k, rx in TOPIC_SIG if rx.search(text)]


# A sentence ends at . ? ! (and closing quotes or a footnote number) before a capital, unless the word before the
# period is an abbreviation common in legal citations.
_ABBR = set("""v vs inc co corp ltd llc u.s u.s.c f supp cir app'x app\u2019x fed r civ p evid no nos doc docs rec e.g i.e id at n nn
cf mr ms mrs dr jr sr st mt la tex miss ala fla cal ga d ct s.ct l.ed so 2d 3d 4th ann stat art arts sec ex rel al etc jan feb
mar apr aug sept sep oct nov dec ins nat'l nat\u2019l int'l int\u2019l ass'n ass\u2019n dep't dep\u2019t gov't gov\u2019t comm'n
comm\u2019n bd dist cnty cty univ hosp servs serv sys tech transp indus mfg mgmt prods props assocs bros grp ctr envtl educ elec
auth admin assur cas mut indem fid prot sav fin ok okla ariz colo conn del ill ind kan ky md mass mich minn mo mont neb nev
ohio pa tenn utah vt va wash wis wyo pet br dkt ecf rev proc crim gen amend const cl ch pt para pp ry assn inst med chem pharm
pharms labs ent enters sols hldgs invs mktg w.d e.d m.d n.d s.d c.d""".split())
_SENT_END = re.compile(r"([.?!])([\u201d\"\u2019)\]]*)(?:\s?\d{1,3})?\s+(?=[\u201c\"\u2018(\[]{0,3}\s?[A-Z\u00a7])")   # \u201c[D]oubts, \u201c Federal


def sentences(t):
    out, start = [], 0
    for m in _SENT_END.finditer(t):
        end = m.start(1)
        k = end
        while k > start and not t[k - 1].isspace():
            k -= 1
        tok = t[k:end].strip("(\u201c\"\u2018[").lower()
        if m.group(1) == "." and (tok in _ABBR or re.fullmatch(r"[a-z]", tok) or re.fullmatch(r"(?:[a-z]\.)+[a-z]", tok)):
            continue
        s = t[start:m.end(2) if m.group(2) else m.end(1)].strip()
        if s:
            out.append(s)
        start = m.end()
    s = t[start:].strip()
    if s:
        out.append(s)
    return out


_CITE_BITS = [re.compile(p) for p in (
    r"\([^()]{0,400}\)",
    r"\b\d{1,4}\s+(?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed\.\s?2d|F\.\s?(?:4th|3d|2d)|F\.\s?Supp\.(?:\s?[23]d)?|F\.\s?App[\u2019']?x|So\.\s?[23]d|B\.R\.|F\.R\.D\.)\s+\d+(?:\s?(?:,|at)\s?\d+(?:[\u2013-]\d+)?)*",
    r"\b(?:19|20)\d\d\s+WL\s+\d+(?:,?\s+at\s+\*\d+(?:[\u2013-]\*?\d+)?)?",
    # a case name: capitalized words (and the small words of names) before "v.", so "However, once the lodestar is
    # calculated, ... set forth in Johnson v. Georgia Highway Express, Inc." keeps its prose
    # (a word of the name is at most 41 characters and is read possessively, so a long run of letters costs linear time)
    r"(?:[A-Z0-9][\w.&'\u2019/-]{0,40}+,?\s++(?:(?:of|the|and|&|for|de|du|da|des|del|di|dos|la|le|van|von|der|den|on|in|to|at|y|et|al\.|ex|rel\.)\s++)*){1,10}"
    r"v\.\s[^;:,]{1,120}?,",
    r"\b(?:See|see|also|generally|Cf\.|cf\.|e\.g\.|Id\.|id\.|at|quoting|citing|accord|Accord|But)\b",
    r"\bFed\.\s?R\.\s?(?:Civ|Evid|App)\.\s?P?\.?\s?\d+[\w()]*",
    r"\b\d+\s+U\.S\.C\.\s?\u00a7+\s?[\d\w()\u2013-]+",
    r"\bNo\.\s?[\d:\-cv ]+",
)]


_SIGNAL_LED = re.compile(r"(?:See(?:,? e\.g\.,| also| generally)?|Cf\.|Accord|E\.g\.,|But see|Compare)\s+[A-Z].{0,200}?"
                         r"(?:\d{1,4}\s+(?:U\.\s?S\.|S\.\s?Ct\.|F\.\s?(?:4th|3d|2d|Supp|App)|So\.\s?[23]d|B\.R\.)\s+\d|(?:19|20)\d\d\s+WL\s+\d)",
                         re.S)


def is_cite(s):
    """A citation sentence: what is left after taking out citations (parentheticals innermost first) has fewer than
    five words, or the sentence opens with a signal and a case citation ("See Austin v. Kroger Tex., L.P., 864 F.3d
    326, 336 (5th Cir. 2017) (“Under Rule 54(b), ...”).")."""
    if _SIGNAL_LED.match(s):
        return True
    x = _unparen(s, _CITE_BITS[0])
    for rx in _CITE_BITS[1:]:
        x = rx.sub(" ", x)
    return len(re.findall(r"[A-Za-z]{3,}", x)) < 5


_HAS_AUTH = re.compile(r"(?<!\d)\d{1,4}\s+(?:U\.\s?S\.|F\.\s?(?:4th|3d|2d)|F\.\s?Supp|S\.\s?Ct|So\.\s?[23]d|F\.\s?App)|\b(?:19|20)\d\d\s+WL\s+\d|\bId\.|Fed\.\s?R\.\s?(?:Civ|Evid)|U\.S\.C\.|[a-z.\u201d\"]\d{1,3}(?:\s|$)")
LEAK = [
    ("record cite", re.compile(r"\b(?:R|Rec)\.\s?Docs?\.?\s?(?:No\.?\s?)?\d|\bECF\s+(?:No|Doc)\.?\s?\d|\bDkt\.\s?(?:No\.?\s?)?\d|\bDoc\.\s?(?:No\.\s?)?\d")),
    ("here", re.compile(r"(?<![\w-])(?:[Hh]ere(?![\w-])(?!\s+(?:and|in)\s+there)|[Ii]n this (?:case|action|lawsuit|matter|litigation)|(?:the|this) (?:instant|present) (?:case|action|motion|matter|suit|lawsuit)|[Tt]his (?:lawsuit|litigation))")),
    ("party role", re.compile(r"(?<![\w.])(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|Claimants?|Intervenors?)[\u2019']?s?\s+(?:allege[sd]?|argue[sd]?|contend(?:s|ed)?|assert(?:s|ed)?|claim(?:s|ed)?|seek(?:s)?|sought|move[sd]?|filed|ha(?:s|ve)\s+(?:filed|alleged|argued|failed|not|moved|asserted|shown)|fail(?:s|ed)?|respond(?:s|ed)?|did|does|do\s+not|cannot|could|urge[sd]?|aver(?:s|red)?|maintain(?:s|ed)?|point(?:s|ed)?|cite[sd]?|rel(?:y|ies|ied)|attach(?:es|ed)?|offer(?:s|ed)?|submit(?:s|ted)?)\b")),
    ("defined term", re.compile(r"\(\s*(?:the\s+|collectively,?\s+|hereinafter,?\s+|together,?\s+)?[\u201c\"][A-Z][^\u201d\"]{0,40}[\u201d\"]\s*\)")),
    ("finding", re.compile(r"\b[Tt]he Court (?:finds|concludes|agrees|disagrees|is (?:not )?persuaded|holds|grants|denies|will grant|will deny)\b")),
]


def leaks(text):
    return [name for name, rx in LEAK if rx.search(text)]


def blocks(paras):
    """[(i0, i1)]: index ranges of the paragraphs of the legal-standard sections (heading excluded)."""
    kinds = {i: head_kind(t[3:]) for i, (_, t) in enumerate(paras) if t.startswith("#H ")}
    has_std = any(k == "std" for k in kinds.values())
    out, i, n = [], 0, len(paras)
    while i < n:
        k = kinds.get(i)
        if k == "std" or k == "sub" or (k == "la" and not has_std):
            j, body = i + 1, 0
            while j < n:
                if j in kinds:
                    kj = kinds[j]
                    if kj in ("sub", "std") or (kj == "other" and body == 0):
                        j += 1
                        continue
                    break
                if body and (_APPLY.match(paras[j][1]) or leaks(paras[j][1][:160])):
                    break
                body += 1
                j += 1
            if body:
                out.append((i + 1, j))
            i = j
            continue
        i += 1
    return out


_APPLY = re.compile(r"^(?:Here|In this case|In the instant|In the present|Applying|The Court (?:finds|now|turns|agrees|disagrees|concludes|first|will|need|must first)|With (?:th(?:e|is|ese) )?(?:foregoing|legal|standard)|Turning|Accordingly|Th(?:us|erefore),? the Court)\b")


def title_words(title):
    """Distinctive words of a case title ("Joseph v. Ericksen Krentel, LLP" -> {"Joseph", "Ericksen", "Krentel"})."""
    words = set(re.findall(r"[A-Z][A-Za-z\u2019'-]{3,}", title or ""))
    return {w for w in words if w.lower() not in _GENERIC}


_GENERIC = set("""company companies corporation corp insurance ins inc llc ltd limited partnership services service united states state
america american national international louisiana parish orleans new city county department sheriff office officer board school
district bank trust group holdings holding enterprises industries international marine offshore oil gas energy production
exploration petroleum shipping transportation transport construction contractors contracting systems solutions technologies
health healthcare medical hospital center centers foundation university college church association properties property
management realty development investments capital financial mutual casualty fire indemnity general life surety guaranty
assurance underwriters lloyds lloyd's syndicate subscribing certain london market estate succession others other unknown doe
does john jane various defendants plaintiffs respondent petitioner commissioner secretary director warden attorney sheriff's
federal government agency administration security commission authority port harbor terminal fleet towing vessel barge versus
civil action section judge magistrate re matter complaint petition order reasons motion dismiss summary judgment""".split())


def standard_paras(rows, texts, wide=False):
    """Yield (ruling row, topic, page, paragraph text) for each standard paragraph of each ruling. With wide, every
    paragraph anywhere in the ruling that states law on a standard (cites authority, names no party, cites no record),
    once for each standard it names."""
    for r in rows:
        raw = texts.raw(r["case"], r["doc"])
        if not raw:
            continue
        ps = paragraphs(raw)
        names = title_words(r.get("title", ""))
        name_rx = re.compile(r"\b(?:%s)\b" % "|".join(map(re.escape, sorted(names)))) if names else None
        if wide:
            for p, t in ps:
                if t.startswith("#H ") or not _HAS_AUTH.search(t) or leaks(t) or (name_rx and name_rx.search(t)) or _APPLY.match(t):
                    continue
                for topic in topics_of(t):
                    yield r, topic, p, t
            continue
        spans = blocks(ps)
        if not spans:   # rulings without headings: paragraphs that cite authority and state no fact of the case
            spans = [(i, i + 1) for i, (_, t) in enumerate(ps) if not t.startswith("#H ") and topics_of(t)
                     and re.search(r"\d+\s+(?:U\.\s?S\.|F\.\s?(?:4th|3d|2d))\s+\d+", t)]
        for a, b in spans:
            cur = None
            for i in range(a, b):
                p, t = ps[i]
                if t.startswith("#H "):
                    cur = (topics_of(t) or [cur])[0]
                    continue
                tp = topics_of(t)
                topic = cur if (cur in tp or not tp) else tp[0]   # a section keeps its standard while its text allows
                cur = topic
                if not topic or not _HAS_AUTH.search(t) or leaks(t) or (name_rx and name_rx.search(t)) or _APPLY.match(t):
                    continue
                yield r, topic, p, t


# ---------------------------------------------------------------------------------------------------------------
# Coverage of the checklist on the corpus

def _cite_keys(text):
    import citations   # scripts/citations.py: the site's own citation reader
    t = re.sub(r"\s+", " ", text)
    keys = [f"{m.group(1)} {citations.canon_reporter(m.group(2))} {m.group(3)}" for m in citations.CITE_RE.finditer(t)]
    return keys + [f"{m.group(1)} WL {m.group(2)}" for m in citations.WL_RE.finditer(t)]


_PAREN = re.compile(r"\([^()]{0,600}\)")


def _unparen(s, rx=_PAREN, depth=3):
    """Take out parentheticals, innermost first, so "(“Under Rule 54(b), ...”)" goes as a whole."""
    for _ in range(depth):
        t = rx.sub(" ", s)
        if t == s:
            break
        s = t
    return s


_ENUM = re.compile(r"^\s*(?:\(?[A-Za-z]\)|\(?\d{1,2}\)|[A-Za-z]\.|[IVXivx]{1,5}\.|\d{1,2}\.)\s+")


def heading_like(s):
    """A heading left in a paragraph's text: "a. Avondale Properly Removed the Case Under 28 U.S.C. §1442(a)(1)."."""
    t = _ENUM.sub("", s, count=1) if _ENUM.match(s) else s
    words = re.findall(r"[A-Za-z][A-Za-z'\u2019-]{3,}", t)
    return len(t) <= 160 and len(words) >= 2 and sum(w[0].isupper() for w in words) >= 0.75 * len(words)


def _units(text, raw=False):
    """(sentence, sentence with the citation sentences after it) for each sentence that is not a citation. The
    parentheticals of the citations are left out: a proposition a parenthetical quotes is the cited case's, not the
    sentence's. With `raw`, a third item keeps the parentheticals, for the authorities ("quoting Ashcroft v. Iqbal,
    556 U.S. 662, 678 (2009)")."""
    ss = sentences(text)
    out = []
    for i, s in enumerate(ss):
        if is_cite(s) or heading_like(s):
            continue
        j = i + 1
        while j < len(ss) and is_cite(ss[j]):
            j += 1
        u = " ".join([s] + [_unparen(x) for x in ss[i + 1:j]])
        out.append((s, u, " ".join(ss[i:j])) if raw else (s, u))
    return out


def _grams(s):
    w = re.findall(r"[a-z]+", re.sub(r"\([^()]{0,300}\)", " ", s.lower()))
    return {" ".join(w[i:i + 3]) for i in range(len(w) - 2)}


def recurring(items, top=20, min_judges=2, sim=0.4):
    """Cluster near-identical sentences [(judge, sentence)]; the clusters with the most judges first."""
    df = collections.Counter()
    gs = []
    for _, s in items:
        g = _grams(s)
        gs.append(g)
        df.update(g)
    clusters, inv = [], collections.defaultdict(list)
    for idx, g in enumerate(gs):
        if len(g) < 3:
            continue
        cand = collections.Counter(c for x in g if df[x] <= 2000 for c in inv[x])
        best, bj = None, 0.0
        for c, k in cand.most_common(20):
            j = k / len(g | clusters[c][0])
            if j > bj:
                bj, best = j, c
        if best is not None and bj >= sim:
            clusters[best][1].append(idx)
        else:
            clusters.append([g, [idx]])
            for x in g:
                inv[x].append(len(clusters) - 1)
    res = []
    for _, mem in clusters:
        js = sorted({items[i][0] for i in mem})
        if len(js) >= min_judges:
            res.append({"judges": js, "n": len(mem), "s": items[mem[-1]][1][:300]})
    res.sort(key=lambda r: (-len(r["judges"]), -r["n"]))
    return res[:top]


def corpus_paras(root=ROOT, texts=TEXTS, cache=None, wide=False):
    """[(judge, case, doc, date, topic, page, text)] for every standard paragraph; cached in a pickle when asked."""
    import pickle
    if cache and Path(cache).exists():
        return pickle.loads(Path(cache).read_bytes())
    _, rows = district_rulings(root)
    tx = Texts(texts)
    out = []
    for r, topic, page, t in standard_paras(rows, tx, wide=wide):
        out.append((r["judge"], r["case"], str(r["doc"]), r["date"], topic, page, t))
        tx._raw.pop((r["case"], str(r["doc"])), None)
    if cache:
        Path(cache).write_bytes(pickle.dumps(out))
    return out


_ANY = {}


def _other_topic(tp, unit):
    """True when the unit states a proposition of another standard (Rule 12(b)(6) recited inside a Rule 12(b)(1) section)."""
    if not _ANY:
        for t, props in CL.CHECKLIST.items():
            _ANY[t] = re.compile("|".join("(?:%s)" % p.pattern.pattern for p in props + CL.FEWER.get(t, [])))
    sq = CL.squeeze(unit)
    return any(rx.search(sq) for t, rx in _ANY.items() if t != tp)


def coverage(topic=None, judge=None, unmatched=20, root=ROOT, texts=TEXTS, cache=None, few=3, wide=False):
    judges, _ = district_rulings(root)
    try:
        names = {a[0]: a[1] for a in json.loads((root / "data" / "citations.json").read_text(encoding="utf-8"))["auth"]}
    except (OSError, ValueError, KeyError):
        names = {}
    paras = corpus_paras(root, texts, cache, wide=wide)
    per = collections.defaultdict(lambda: {"paras": 0, "pm": 0, "sents": 0, "sm": 0, "other": 0, "rulings": set(),
                                           "props": collections.Counter()})
    pj = collections.defaultdict(lambda: collections.defaultdict(set))       # (topic, prop) -> judge -> rulings
    pa = collections.defaultdict(lambda: collections.defaultdict(set))       # (topic, prop) -> authority -> judges
    miss = collections.defaultdict(list)
    for j, case, doc, date, tp, page, text in paras:
        if (topic and tp != topic) or (judge and j != judge) or tp not in CL.CHECKLIST:
            continue
        cell = per[(tp, j)]
        cell["paras"] += 1
        cell["rulings"].add((case, doc))
        hit = False
        for s, u, r in _units(text, raw=True):
            ka = CL.match_all(tp, u)                    # every proposition, FEWER included, for the judge counts
            ks = [k for k in ka if k in CL._LISTED[tp]]
            if not ka and _other_topic(tp, u):
                cell["other"] += 1          # a sentence of another standard recited in the same section
                continue
            cell["sents"] += 1
            if ks:
                hit = True
                cell["sm"] += 1
            if ka:
                for k in ka:
                    cell["props"][k] += 1
                    pj[(tp, k)][j].add((case, doc))
                    for a in set(_cite_keys(r)):
                        pa[(tp, k)][a].add(j)
            if not ks:
                miss[tp].append((j, s))
        cell["pm"] += hit
    report = {"topics": {}}
    for tp in sorted({t for t, _ in per}, key=lambda t: list(CL.CHECKLIST).index(t)):
        rows = {j: c for (t, j), c in per.items() if t == tp}
        active = [j for j, c in rows.items() if len(c["rulings"]) >= few]
        props = []
        for p in CL.CHECKLIST[tp] + CL.FEWER.get(tp, []):
            by = pj.get((tp, p.key), {})
            js = sorted(by)
            share = len([j for j in active if j in by]) / len(active) if active else 0.0
            auth = sorted(pa.get((tp, p.key), {}).items(), key=lambda kv: -len(kv[1]))[:4]
            props.append({"key": p.key, "label": p.label, "lean": p.lean, "core": p.core, "listed": p.key in CL._LISTED[tp],
                          "judges": len(js), "judge_list": js,
                          "rulings": sum(len(v) for v in by.values()), "active_share": round(share, 3),
                          "auth": [[k, names.get(k, ""), len(v)] for k, v in auth]})
        cells = {}
        for j, c in sorted(rows.items()):
            never = [p.key for p in CL.CHECKLIST[tp] if p.core and not c["props"].get(p.key)]
            cells[j] = {"rulings": len(c["rulings"]), "paras": c["paras"], "para_share": round(c["pm"] / c["paras"], 3) if c["paras"] else 0,
                        "sents": c["sents"], "sent_share": round(c["sm"] / c["sents"], 3) if c["sents"] else 0, "other": c["other"],
                        "core_never": never,
                        "never": [p.key for p in CL.CHECKLIST[tp] if not c["props"].get(p.key)]}
        tot_p = sum(c["paras"] for c in rows.values())
        tot_pm = sum(c["pm"] for c in rows.values())
        tot_s = sum(c["sents"] for c in rows.values())
        tot_sm = sum(c["sm"] for c in rows.values())
        report["topics"][tp] = {"paras": tot_p, "para_share": round(tot_pm / tot_p, 3) if tot_p else 0, "sents": tot_s,
                                "sent_share": round(tot_sm / tot_s, 3) if tot_s else 0, "active_judges": len(active),
                                "judges": cells, "props": props,
                                "unmatched": recurring(miss[tp], top=unmatched) if unmatched else []}
    return report


def print_coverage(rep, out=None, show_props=True):
    w = (out or sys.stdout).write
    for tp, t in rep["topics"].items():
        w(f"\n{tp}: {t['paras']} standard paragraphs, {t['para_share']:.0%} matched; {t['sents']} sentences, {t['sent_share']:.0%} matched; "
          f"{t['active_judges']} judges with 3+ rulings\n")
        w("  " + "  ".join(f"{j} {c['para_share']:.0%}/{c['sent_share']:.0%} ({c['rulings']})" for j, c in t["judges"].items()) + "\n")
        if show_props:
            for p in t["props"]:
                a = "; ".join(f"{n or k} ({k})" if n else k for k, n, _ in p["auth"][:3])
                w(f"    {'*' if p['core'] else ' '} {p['key']:15} {p['lean'] or '-':1} {p['judges']:2} judges {p['rulings']:5} rulings  {a[:150]}\n")
        for c in t["unmatched"][:12]:
            w(f"    ? [{len(c['judges'])}j {c['n']}] {c['s'][:200]}\n")


def measured(block, wide, few_active=6):
    """standards_checklist._MEASURED from two coverage reports, one on the legal-standard sections (`block`) and one
    on every paragraph that states law (`wide`): (topic, key) -> (judges, core, authorities). Judges: the larger of
    the two counts. Core: more than half of the judges with three or more rulings recite it, on the sections when at
    least `few_active` judges have three rulings there, else on the wide reading when three judges do, else the share
    of the judges who write on the standard at all. Authorities: the three cited with it by the most judges, from the
    sections when any is."""
    out = {}
    topics = list(dict.fromkeys(list(block.get("topics", {})) + list(wide.get("topics", {}))))
    for tp in topics:
        b, w = block["topics"].get(tp), wide["topics"].get(tp)
        bp = {p["key"]: p for p in (b or {}).get("props", [])}
        wp = {p["key"]: p for p in (w or {}).get("props", [])}
        for key in list(dict.fromkeys(list(bp) + list(wp))):
            pb, pw = bp.get(key, {}), wp.get(key, {})
            judges = max(pb.get("judges", 0), pw.get("judges", 0))
            if b and b["active_judges"] >= few_active:
                core = pb.get("active_share", 0) > 0.5
            elif w and w["active_judges"] >= 3:
                core = pw.get("active_share", 0) > 0.5
            else:
                n = len((w or b or {}).get("judges", {}))
                core = bool(n) and pw.get("judges", pb.get("judges", 0)) / n > 0.5
            auth = tuple(a[0] for a in (pb.get("auth") or pw.get("auth") or [])[:3])
            out[(tp, key)] = (judges, core, auth)
    return out


def print_measured(m, out=None):
    out = out or sys.stdout
    out.write("_MEASURED = {\n")
    for k, v in m.items():
        out.write(f"    {k!r}: {v!r},\n")
    out.write("}\n")


# ---------------------------------------------------------------------------------------------------------------
# Scoring a draft (data/standards/<CODE>.json, schema v1)

CHECKS = {"a": "fidelity", "b": "coverage", "c": "leakage", "d": "citations", "e": "forms", "f": "own cites",
          "g": "recency", "h": "order"}
WEIGHTS = {"a": 0.22, "b": 0.14, "c": 0.16, "d": 0.14, "e": 0.08, "f": 0.09, "g": 0.09, "h": 0.08}
GRADES = ((0.93, "A"), (0.85, "B"), (0.75, "C"), (0.6, "D"))
# Fed. R. Evid. 702 as amended Dec. 1, 2023: the text the drafter puts in place of a judge's quotation of the earlier
# rule (a unit marked "cur"), checked against this copy rather than against the rulings
RULE_702 = ("A witness who is qualified as an expert by knowledge, skill, experience, training, or education may testify "
            "in the form of an opinion or otherwise if the proponent demonstrates to the court that it is more likely "
            "than not that: (a) the expert's scientific, technical, or other specialized knowledge will help the trier "
            "of fact to understand the evidence or to determine a fact in issue; (b) the testimony is based on "
            "sufficient facts or data; (c) the testimony is the product of reliable principles and methods; and (d) "
            "the expert's opinion reflects a reliable application of the principles and methods to the facts of the "
            "case.")
VERBATIM = 0.95      # share of a unit's shingles a ruling holds: word for word
NEAR = 0.6           # near-verbatim: another ruling's version of the sentence
SHINGLE = 24         # squeezed characters in a shingle
MONTHS = ("Jan.", "Feb.", "Mar.", "Apr.", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")
PREF = {"move": (("granted", "granted_leave"), ("partial",)), "oppose": (("denied", "denied_wop"), ("partial",))}
JOIN_SIGNALS = {""}     # standards_cite.JOIN_SIGNALS: the judge's own ruling is cited with no signal, before any signal

_WL_KEY = re.compile(r"^(\d{4}) (?:WL|U\.S\. Dist\. LEXIS|U\.S\. App\. LEXIS|LEXIS) (\d{1,9})$")
_REP_KEY = re.compile(r"^(\d{1,4}) ([A-Z][A-Za-z0-9.' \u2019]{0,24}?) (\d{1,5})$")
_YEAR = re.compile(r"(?<!\d)(1[789]\d\d|20\d\d)(?!\d)")
_WL_DATE = re.compile(r"(?:Jan\.|Feb\.|Mar\.|Apr\.|May|June|July|Aug\.|Sept\.|Oct\.|Nov\.|Dec\.) \d{1,2}, (?:19|20)\d\d")
_PIN = re.compile(r"^(\*?)(\d{1,5})(?: ?[\u2013\u2014-] ?\*?(\d{1,5}))?(?:,? ?&? ?nn?\. ?\d{1,3}(?: ?[\u2013-] ?\d{1,3})?)?"
                  r"(?:(?:, | & |, & )\*?\d{1,5}(?: ?[\u2013-] ?\*?\d{1,5})?(?: ?&? ?nn?\. ?\d{1,3})?){0,4}$")
_LIT_CITE = re.compile(r"\b\d{1,4} ?(?:U\. ?S\. \d|S\. ?Ct\.|F\. ?(?:4th|3d|2d)|F\. ?Supp\.|F\. ?App[\u2019']x|So\. ?[23]d|L\. ?Ed\.)"
                       r"|\b(?:19|20)\d\d ?WL ?\d|(?<![A-Za-z])[Ii]d\.(?=[\s,;]|$)|\bsupra\b")
_ROLE_NAME = re.compile(r"(?<![\w\u2019'-])(?<!the )(?<!The )(?<!a )(?<!A )(?<!an )(?<!An )(?<!each )(?<!any )(?<!every )"
                        r"(?<!that )(?<!non)(?:Plaintiffs?|Defendants?|Movants?)(?:[\u2019']s?)?(?![\w-])")
_CASE_NO = re.compile(r"^\d:\d\d-[a-z]{2}-\d{5}$")
_DOUBLE_PERIOD = re.compile(r"(?<![.\s])\.\.(?![.\s]*\.)")
_CIRCUIT = re.compile(r"\bCir\.")
_DISTRICT = re.compile(r"\b[NSEWCM]\.D\.|\bD\. ?[A-Z]|\bD\.D\.C\.|\bBankr\.")
_STATE = re.compile(r"\bLa\.|\bTex\.|\bMiss\.|\bAla\.|\bFla\.|\bCt\. App\.|\bCir\.|\bSup\. Ct\.|\bCal\.|\bN\.Y\.")
# A footnote number flattened into the text between two words ("the motion 1 to dismiss"); taken out of both sides of
# every comparison, so the unit (read with its markers removed) and the ruling's text compare alike.
_FLAT_MARK = re.compile(r"(?<=[a-z,;:)\u201d\"\u2019])(?<!\bat)(?<!\bp)(?<!pp)(?<!\bn)\s+\d{1,3}(?=\s+[a-z(\u201c\"\u2018])")
# Capitalized words of a case title that are not party names when a legal standard uses them.
_LEGAL_WORDS = set("""court courts rule rules circuit supreme procedure evidence code codes statute statutes fifth federal civil
constitution amendment congress title article chapter section states united louisiana eastern western middle district judge
magistrate appeals justice""".split())


def fsq(text):
    """CL.squeeze() with flattened footnote numbers taken out: the form every fidelity comparison reads."""
    return CL.squeeze(_FLAT_MARK.sub("", text or ""))


def grade_of(score, scores):
    """Letter grade: the weighted score, capped at C when any check is under 0.6 and at B when any is under 0.85."""
    g = next((g for t, g in GRADES if score >= t), "F")
    low = min((v for v in scores.values() if v is not None), default=1.0)
    cap = "C" if low < 0.6 else "B" if low < 0.85 else "A"
    return max(g, cap)      # letters sort A < B < C: the worse of the two


def is_wl(key):
    return " WL " in key or " LEXIS " in key


def docket_no(case):
    m = re.match(r"^\d:(\d\d)-[a-z]{2}-0*(\d+)$", case or "")
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def bb_date(iso):
    y, m, d = (int(x) for x in iso[:10].split("-"))
    return f"{MONTHS[m - 1]} {d}, {y}"


def unit_text(u):
    """The unit's own words: its literal segments, citations left out."""
    return "".join(s for s in (u or {}).get("s") or [] if isinstance(s, str))


def unit_pieces(u):
    """The unit's own words squeezed (fsq), one piece for each run of literal text between citations; short pieces
    left out."""
    out, cur = [], []
    for s in (u or {}).get("s") or []:
        if isinstance(s, str):
            cur.append(s)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return [x for x in (fsq(p) for p in out) if len(x) >= 12]


def _shingles(piece):
    if len(piece) <= SHINGLE:
        return [(piece, 0)]
    step = SHINGLE // 2
    out = [(piece[i:i + SHINGLE], i) for i in range(0, len(piece) - SHINGLE + 1, step)]
    if out[-1][1] != len(piece) - SHINGLE:
        out.append((piece[-SHINGLE:], len(piece) - SHINGLE))
    return out


def topic_wide(u):
    """The ids of a unit's citation segments that the drafter takes from the judge's other rulings on the standard,
    not from the rulings that hold the unit: subsequent history ("abrogated on other grounds by Little ...", from the
    judge's full citations of the authority) and the parentheticals of an added "see also"."""
    out = set()

    def walk(seg, inherited):
        if inherited:
            out.add(id(seg))
        for t in seg.get("tail") or []:
            if isinstance(t, dict):
                for c in (t.get("c") or []) + (t.get("x") or []):
                    if isinstance(c, dict):
                        walk(c, inherited or bool(t.get("h")) or bool(seg.get("add")))

    for s in (u or {}).get("s") or []:
        if isinstance(s, dict):
            walk(s, False)
    return out


def cite_segs(u):
    """Every citation segment of a unit, those inside its parentheticals included: [(segment, depth)]."""
    out = []

    def walk(seg, depth):
        out.append((seg, depth))
        for t in seg.get("tail") or []:
            if isinstance(t, dict):
                for c in (t.get("c") or []) + (t.get("x") or []):
                    if isinstance(c, dict):
                        walk(c, depth + 1)

    for s in (u or {}).get("s") or []:
        if isinstance(s, dict):
            walk(s, 0)
    return out


class DraftTexts(Texts):
    """Ruling texts for scoring: each page's body (page-number line and footnotes out) squeezed (fsq) and joined into
    one string with each page's span, each whole page squeezed, the whole text squeezed for citation reads
    (CL.squeeze), and the ruling's standard paragraphs."""

    def __init__(self, texts=TEXTS):
        super().__init__(texts)
        self._doc, self._std = {}, {}

    def clear(self):
        for m in (self._doc, self._std, self._raw, self._pages):
            m.clear()

    def doc(self, case, doc):
        k = (case, str(doc))
        d = self._doc.get(k)
        if d is not None:
            return d
        raw = self.raw(case, doc)
        d = {"ok": bool(raw), "body": {}, "full": {}, "span": {}, "whole": "", "cites": "", "starts": [], "pnos": [],
             "stamped": False}
        if raw:
            pg = pages_of(raw)
            d["stamped"] = any(STAMP_RE.match(x) for x in raw.splitlines())
            nfn, off, parts = 1, 0, []
            for pno in sorted(pg):
                ls, _, nfn = _strip_page(pg[pno].splitlines(), nfn)
                b = fsq(" ".join(ls))
                d["body"][pno] = b
                d["full"][pno] = fsq(pg[pno])
                d["span"][pno] = (off, off + len(b))
                d["starts"].append(off)
                parts.append(b)
                off += len(b)
            d["whole"] = "".join(parts)
            d["cites"] = CL.squeeze(raw)
            d["pnos"] = sorted(pg)
        self._doc[k] = d
        self._raw.pop(k, None)
        return d

    @staticmethod
    def page_at(d, pos):
        import bisect
        if pos < 0 or not d.get("pnos"):
            return None
        return d["pnos"][max(0, bisect.bisect_right(d["starts"], pos) - 1)]

    def find(self, pieces, case, doc, page=None, spread=1):
        """(share of the unit's shingles the ruling holds, position in the whole text or -1, the page it starts on).
        With a page, only that page and `spread` pages on each side are read."""
        d = self.doc(case, doc)
        if not d["ok"] or not pieces:
            return 0.0, -1, None
        base, hay = 0, d["whole"]
        if page is not None and d["stamped"]:
            pn = [p for p in range(page - spread, page + spread + 1) if p in d["span"]]
            if not pn:
                return 0.0, -1, None
            base, end = d["span"][pn[0]][0], d["span"][pn[-1]][1]
            hay = d["whole"][base:end]
        frac, pos = self._scan(pieces, hay, quick=page is None)
        if frac < NEAR and page is not None and d["stamped"]:       # a sentence set in a footnote
            pn = [p for p in range(page - spread, page + spread + 1) if p in d["full"]]
            f2, p2 = self._scan(pieces, "".join(d["full"][p] for p in pn))
            if f2 > frac:
                start, acc = None, 0
                for p in pn:
                    acc += len(d["full"][p])
                    if 0 <= p2 < acc:
                        start = p
                        break
                return f2, -1, start
        if pos < 0:
            return frac, -1, None
        return frac, base + pos, self.page_at(d, base + pos)

    @staticmethod
    def _scan(pieces, hay, quick=False):
        if quick:   # a whole ruling: three shingles first, so that a ruling without the sentence costs three reads
            probe = [sh for p in pieces for sh, _ in _shingles(p)]
            if not any(sh in hay for sh in (probe[0], probe[len(probe) // 2], probe[-1])):
                return 0.0, -1
        total = found = lead = 0
        first = None
        for piece in pieces:
            shs = _shingles(piece)
            j = hay.find(piece)
            if j >= 0:
                total += len(shs)
                found += len(shs)
                if first is None:
                    first = max(0, j - lead)
            else:
                for sh, so in shs:
                    total += 1
                    k = hay.find(sh)
                    if k >= 0:
                        found += 1
                        if first is None:
                            first = max(0, k - so - lead)
            lead += len(piece)
        return (found / total if total else 0.0), (first if first is not None else -1)

    def standard(self, case, doc, title):
        """[(topic, paragraph text)]: the ruling's standard paragraphs (standard_paras())."""
        k = (case, str(doc))
        if k not in self._std:
            row = {"case": case, "doc": str(doc), "title": title or ""}
            self._std[k] = [(tp, t) for _, tp, _, t in standard_paras([row], self)]
            self._raw.pop(k, None)
        return self._std[k]


ROLE_DOCKETS = 5


class CutTexts(DraftTexts):
    """Ruling texts with every aside on the case before the court taken out, as the drafter takes it out of a unit
    marked "cut" (standards_text.strip_asides(wide=True)): a cut unit's words are the ruling's sentence less the aside."""

    def raw(self, case, doc):
        k = (case, str(doc))
        if k not in self._raw:
            t = super().raw(case, doc)
            self._raw[k] = STX.strip_asides(t, wide=True) if t else t
        return self._raw[k]


def arrange(T, extras=()):
    """[(para label, units)] in draft order with the optional paragraphs named in `extras` placed as the site places
    them (stdParas() in assets/js/standard.js: after the paragraph `after` names; below 0 at the top; past the end, or
    without `after`, at the bottom)."""
    base = [(i, (p or {}).get("u") or []) for i, p in enumerate(T.get("paras") or [])]
    head, after = [], [[] for _ in base]
    for xi, e in enumerate(T.get("extra") or []):
        if not e or e.get("key") not in extras:
            continue
        P = (f"x{xi}", e.get("u") or [])
        a = e.get("after") if isinstance(e.get("after"), int) and not isinstance(e.get("after"), bool) else len(base) - 1
        if a < 0 or not base:
            head.append(P)
        else:
            after[min(a, len(base) - 1)].append(P)
    out = list(head)
    for i, p in enumerate(base):
        out.append(p)
        out.extend(after[i])
    return out


def recent_from(rulings):
    """The first day of the last three years before the newest ruling in the file, or "" (standards_cite.recent_from())."""
    top = max((r.get("date") or "" for r in rulings or [] if isinstance(r, dict)), default="")
    return "%04d%s" % (int(top[:4]) - 3, top[4:]) if re.match(r"\d{4}-", top) else ""


def choose_own(src, rulings, side, used, key="", last=None):
    """The ruling the site cites after a unit (stdChooseOwn() in assets/js/standard.js): a ruling of the last three
    years before an older one; within each, for the moving party the newest
    ruling that granted the motion, then one granting it in part; for the opposing party the newest that denied it,
    then in part; then the newest; within the first tier that has a ruling, a ruling already cited gives way to one
    that is not. `last`, the ruling of the previous own cite, is never a candidate; none when no other ruling holds
    the sentence, and that ends the run (the marker None in `used`), so the ruling may return in the paragraph after.
    A ruling's outcome on the standard `key` is its ocs[key] where the file has one, else its oc."""
    lst = [x for x in src or [] if isinstance(x, list) and len(x) >= 2 and isinstance(x[0], int) and 0 <= x[0] < len(rulings)]
    if not lst:
        return None
    if None in used:
        last = None
    if last is not None:
        lst = [x for x in lst if x[0] != last]
    if not lst:
        used.add(None)
        return None
    used.discard(None)

    def oc(r):
        o = (r or {}).get("ocs") or {}
        return o[key] if key and key in o else (r or {}).get("oc")
    cut = recent_from(rulings)
    new = [x for x in lst if not cut or ((rulings[x[0]] or {}).get("date") or "") >= cut]
    old = [x for x in lst if x not in new]
    def kind(x):
        o = (rulings[x[0]] or {}).get("ocs") or {}
        return not (key and key in o and not o[key])
    tiers = ([[x for x in new if oc(rulings[x[0]]) in t] for t in PREF[side]] + [[x for x in new if kind(x)]]
             + [[x for x in old if oc(rulings[x[0]]) in t] for t in PREF[side]] + [[x for x in old if kind(x)], lst])
    for t in tiers:
        if t:
            return next((x for x in t if x[0] not in used), t[0])
    return None


def _groups(segs):
    """Citation sentences of a unit: lists of segment indexes joined only by '; ' (a string cite)."""
    groups, cur = [], None
    for i, s in enumerate(segs):
        if not (isinstance(s, dict) and ("c" in s or "lit" in s or "rec" in s)):
            continue
        if cur is not None:
            mid = segs[cur[-1] + 1: i]
            between = "".join(x for x in mid if isinstance(x, str))
            if all(isinstance(x, str) for x in mid) and (re.fullmatch(r"\s?;\s?(?:and\s)?", between)
                                                         or s.get("sig") == "with" and between.strip() in (",", "")):
                cur.append(i)
                continue
        cur = [i]
        groups.append(cur)
    return groups


def _find_form(text, sx, pos, kind):
    if not sx:
        return -1
    # the renderer prints a citation's apostrophes as typographic ones ("F. App’x"); the forms built here keep the
    # authority key's straight one (one character for one, so positions hold)
    text, sx = text.replace("\u2019", "'"), sx.replace("\u2019", "'")
    if kind == "Id.":
        m = re.compile(r"(?<![A-Za-z])" + re.escape(sx)).search(text, pos)
        return m.start() if m else -1
    return text.find(sx, pos)


class Scorer:
    """Scores one judge's file. root holds data/ and opinions_text/ (the repository, or a fixture)."""

    def __init__(self, F, root=ROOT, texts=None, rows=None, index=None):
        self.F = F
        self.root = Path(root)
        self.code = F.get("judge", "")
        try:
            self.jnames = {j["code"]: j["name"] for j in json.loads((self.root / "data" / "judges.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError, KeyError, TypeError):
            self.jnames = {}
        self.name = F.get("name") or self.jnames.get(self.code) or self.code
        self.R = F.get("rulings") or []
        self.A = F.get("auth") or []
        self.tx = texts or DraftTexts(self.root / "opinions_text")
        self.rows = rows if rows is not None else {}
        self.index = index
        self.defects = []
        self.notes = []
        self._find = {}

    # -- helpers
    def bad(self, topic, para, unit, check, detail, u=None):
        d = {"judge": self.code, "standard": topic, "para": para, "unit": unit, "check": check, "detail": detail}
        if u is not None:
            t = unit_text(u).strip()
            d["text"] = t[:90] + ("\u2026" if len(t) > 90 else "")
        self.defects.append(d)

    def ruling(self, ri):
        return self.R[ri] if isinstance(ri, int) and not isinstance(ri, bool) and 0 <= ri < len(self.R) else None

    def label(self, ri):
        r = self.ruling(ri) or {}
        return f"{r.get('short') or r.get('name') or '?'} ({r.get('case', '?')} doc {r.get('doc', '?')}, {r.get('date', '?')})"

    def find(self, u, ri, page=None, spread=1):
        r = self.ruling(ri)
        if not r:
            return 0.0, -1, None
        key = (id(u), ri, page, spread)
        if key not in self._find:
            got = self.tx.find(unit_pieces(u), r.get("case", ""), r.get("doc", ""), page, spread)
            if u.get("cut") and got[0] < VERBATIM:
                # an aside on the case before the court left out (the drafter's cut_asides): the ruling's text less it
                if getattr(self, "tx_cut", None) is None:
                    self.tx_cut = CutTexts(self.tx.dir)
                alt = self.tx_cut.find(unit_pieces(u), r.get("case", ""), r.get("doc", ""), page, spread)
                if alt[0] > got[0]:
                    got = alt
            self._find[key] = got
        return self._find[key]

    def court_names(self):
        """{authority key: name} from data/citations.json, for naming an authority the file does not hold."""
        if not hasattr(self, "_names"):
            try:
                self._names = {a[0]: a[1] for a in json.loads((self.root / "data" / "citations.json").read_text(encoding="utf-8"))["auth"] if a and a[1]}
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                self._names = {}
        return self._names

    def auth(self, c):
        return self.A[c] if isinstance(c, int) and not isinstance(c, bool) and 0 <= c < len(self.A) else None

    def src(self, u):
        return [x for x in (u.get("src") or []) if isinstance(x, list) and len(x) >= 2 and self.ruling(x[0]) is not None]

    def score_topic(self, topic, T):
        units = [(p, i, u) for p, us in arrange(T) for i, u in enumerate(us)]
        xunits = [(f"x{xi}", i, u) for xi, e in enumerate(T.get("extra") or []) for i, u in enumerate((e or {}).get("u") or [])]
        allu = units + xunits
        scores = {
            "a": self.check_fidelity(topic, allu),
            "b": self.check_coverage(topic, T, units, xunits),
            "c": self.check_leaks(topic, allu),
            "d": self.check_cites(topic, T, allu, units),
            "e": self.check_forms(topic, T),
            "f": self.check_own(topic, T, allu),
            "g": self.check_recency(topic, T, allu),
            "h": self.check_order(topic, T, units),
        }
        w = {k: WEIGHTS[k] for k, v in scores.items() if v is not None}
        total = sum(w.values())
        score = sum(WEIGHTS[k] * scores[k] for k in w) / total if total else 0.0
        return {"scores": {k: (round(v, 3) if v is not None else None) for k, v in scores.items()},
                "score": round(score, 3), "grade": grade_of(score, scores), "units": len(units), "extra_units": len(xunits)}

    # (a) fidelity: the unit's own words in each source ruling, on the page stated or the page beside it
    def check_fidelity(self, topic, allu):
        """Each unit scores the share of its sources that hold it, halved when none holds it word for word."""
        ok = tested = 0
        rule = fsq(RULE_702)
        for p, i, u in allu:
            if not unit_pieces(u):
                continue
            tested += 1
            if u.get("cur"):
                # the amended rule's text in place of the judge's quotation of the earlier one, after its lead-in
                if "".join(unit_pieces(u)).endswith(rule):
                    ok += 1
                else:
                    self.bad(topic, p, i, "a", "The unit marked as Rule 702's current text does not give the rule as amended Dec. 1, 2023.", u)
                continue
            src = self.src(u)
            if not src:
                self.bad(topic, p, i, "a", "The unit lists no source ruling.", u)
                continue
            best, held = 0.0, 0
            for ri, page in src:
                frac, _, _ = self.find(u, ri, page if isinstance(page, int) else None, 1)
                best = max(best, frac)
                if frac >= NEAR:
                    held += 1
                    continue
                whole, _, wpage = self.find(u, ri)
                if whole >= NEAR:
                    best = max(best, whole)
                    held += 1
                    if not u.get("own"):    # check f reports the page of a ruling the draft can cite
                        self.bad(topic, p, i, "a", f"{self.label(ri)} holds the sentence on page {wpage}, not near page {page}.", u)
                else:
                    self.bad(topic, p, i, "a", f"{self.label(ri)} does not hold the sentence ({max(frac, whole):.0%} of its words).", u)
            if best < VERBATIM:
                self.bad(topic, p, i, "a", f"No source ruling holds the unit word for word; the closest holds {best:.0%} of it.", u)
            ok += held / len(src) * (1.0 if best >= VERBATIM else 0.5)
        return ok / tested if tested else None

    # (b) coverage and redundancy
    def _judge_blocks(self, topic, T):
        """{ruling index: (propositions, authority keys)} from the standard paragraphs on `topic` in the judge's
        recent rulings."""
        out = {}
        for ri in (T.get("recent") or [])[:25]:
            r = self.ruling(ri)
            if not r:
                continue
            title = (self.rows.get((r.get("case"), str(r.get("doc")))) or {}).get("title") or r.get("name") or ""
            paras = [t for tp, t in self.tx.standard(r.get("case", ""), r.get("doc", ""), title) if tp == topic]
            if not paras:
                continue
            props, keys = set(), set()
            for t in paras:
                for _, unit in _units(t):
                    props.update(CL.match(topic, unit))
                keys.update(_cite_keys(t))
            out[ri] = (props, keys)
        return out

    def together(self, u1, u2):
        """True when one of the rulings either unit cites holds both, at different places."""
        for ri in dict.fromkeys([ri for ri, _ in self.src(u1)] + [ri for ri, _ in self.src(u2)]):
            f1, a, _ = self.find(u1, ri)
            f2, b, _ = self.find(u2, ri)
            if f1 >= NEAR and f2 >= NEAR and a >= 0 and b >= 0 and abs(a - b) >= 12:
                return True
        return False

    def _unit_props(self, topic, u):
        names = " ".join((self.auth(s.get("c")) or {}).get("n", "") for s, _ in cite_segs(u) if "c" in s)
        return CL.match(topic, unit_text(u) + " " + names)

    def check_coverage(self, topic, T, units, xunits):
        props = CL.CHECKLIST.get(topic)
        if not props:
            self.notes.append(f"{self.code} {topic}: the checklist has no propositions for this standard; check b not scored.")
            return None
        label = {p.key: p.label for p in props}
        lean = {p.key: p.lean for p in props}
        got = set()
        penalties = 0
        for p, i, u in units:
            ks = self._unit_props(topic, u)
            got.update(ks)
            leans = {lean[k] for k in ks}
            ul = u.get("lean") or ""
            if len(leans) == 1 and "" not in leans and ul != next(iter(leans)):
                want = next(iter(leans))
                self.bad(topic, p, i, "b", f"The unit is marked lean \"{ul}\"; the propositions it states ({', '.join(ks)}) lean \"{want}\".", u)
                penalties += 1
        got_x = {k for _, _, u in xunits for k in self._unit_props(topic, u)}
        blocks = self._judge_blocks(topic, T)
        n = len(blocks)
        if n >= 3:
            cnt = collections.Counter(k for ps, _ in blocks.values() for k in ps)
            need = [k for k, c in cnt.items() if c >= 2 and c / n >= 1 / 3]
        else:
            cnt = collections.Counter()
            need = [p.key for p in props if p.core]
        miss = sorted((k for k in need if k not in got and k not in got_x), key=lambda k: -cnt.get(k, 0))
        for k in miss:
            if cnt.get(k):
                self.bad(topic, None, None, "b", f"The draft leaves out \"{label[k]}\" ({k}); Judge {self.name} states it in {cnt[k]} of the {n} recent rulings with a standard paragraph on it.")
            else:
                self.bad(topic, None, None, "b", f"The draft leaves out \"{label[k]}\" ({k}), a proposition most judges state; the judge's recent rulings give too few standard paragraphs to count.")
        prop_cov = 1 - len(miss) / len(need) if need else 1.0
        cited = {(self.auth(s.get("c")) or {}).get("k") for _, _, u in units for s, _ in cite_segs(u) if "c" in s}
        names = dict(self.court_names())
        names.update({a.get("k"): a.get("n") for a in self.A if a.get("n")})
        auth_cov, gone = 1.0, []
        if n >= 3:
            kc = collections.Counter(k for _, ks in blocks.values() for k in ks)
            top = [k for k, c in kc.items() if c >= 3 and c / n >= 0.5]
            gone = sorted((k for k in top if k not in cited), key=lambda k: -kc[k])
            for k in gone:
                self.bad(topic, None, None, "b", f"The draft does not cite {names[k] + ', ' + k if names.get(k) else k}; Judge {self.name} cites it in {kc[k]} of the {n} recent rulings with a standard paragraph on it.")
            auth_cov = 1 - len(gone) / len(top) if top else 1.0
        ta = T.get("auth") or []
        if ta and isinstance(ta[0], list) and ta[0]:
            a = self.auth(ta[0][0]) or {}
            if a.get("k") and a.get("k") not in cited and a.get("k") not in gone:
                self.bad(topic, None, None, "b", f"The draft does not cite {a.get('n') or a.get('k')}, the authority the file lists first for the standard.")
                penalties += 1
        # Redundancy: two units that state the same propositions, or nearly the same words, and that no ruling of the
        # judge states together (two versions of one sentence; a judge who states both in one ruling is followed).
        info = [(p, i, u, set(self._unit_props(topic, u)), _grams(unit_text(u))) for p, i, u in units]
        for b in range(len(info)):
            for a in range(b):
                pa, ia, ua, ka, ga = info[a]
                pb, ib, ub, kb, gb = info[b]
                sim = len(ga & gb) / len(ga | gb) if len(ga) >= 4 and len(gb) >= 4 else 0.0
                if not (sim >= 0.6 or (ka and ka == kb)) or self.together(ua, ub):
                    continue
                what = "nearly repeats" if sim >= 0.6 else "states the same propositions as"
                self.bad(topic, pb, ib, "b", f"The unit {what} paragraph {pa} unit {ia}, and no ruling of the judge states the two together.", ub)
                penalties += 1
                break
        return max(0.0, (0.6 * prop_cov + 0.4 * auth_cov) * (1 - 0.05 * penalties))

    # (c) case-specific leakage
    def check_leaks(self, topic, allu):
        bad = tested = 0
        for p, i, u in allu:
            tested += 1
            text = unit_text(u)
            found = list(leaks(text))
            # a role name the judge writes in the same words in ROLE_DOCKETS rulings (copies once) or more is the
            # judge's general statement (legal_standard.general_roles(): "Plaintiffs must \u201cnudge[] their claims ...\u201d")
            if _ROLE_NAME.search(text) and (u.get("n") or 0) < ROLE_DOCKETS:
                found.append("a party named by role (\"%s\")" % _ROLE_NAME.search(text).group(0))
            for s, _ in cite_segs(u):
                if "rec" in s:
                    found.append(f"record cite \"{s['rec']}\"")
            names = set()
            for ri, _ in self.src(u):
                r = self.ruling(ri)
                row = self.rows.get((r.get("case"), str(r.get("doc")))) or {}
                names |= title_words(r.get("name", "")) | title_words(row.get("title", ""))
            cited = " ".join(((self.auth(s.get("c")) or {}).get("n") or "") for s, _ in cite_segs(u) if "c" in s)
            for w in sorted(names):
                if w.lower() in _LEGAL_WORDS or w in cited:
                    continue
                if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(w), text):
                    found.append(f"party name \"{w}\"")
            if found:
                bad += 1
                self.bad(topic, p, i, "c", "The unit carries case-specific text: " + "; ".join(dict.fromkeys(found)) + ".", u)
        return 1 - bad / tested if tested else None

    # (d) citations
    def check_cites(self, topic, T, allu, units):
        good = total = 0
        told = set()
        for p, i, u in allu:
            src = self.src(u)
            wide = topic_wide(u)
            for seg, _ in cite_segs(u):
                if "rec" in seg or "lit" in seg:
                    continue
                total += 1
                c = seg.get("c")
                if c is None:
                    self.bad(topic, p, i, "d", f"An unresolved citation (\"{(seg.get('raw') or '').strip()[:60]}\") renders as written.", u)
                    continue
                a = self.auth(c)
                if a is None:
                    self.bad(topic, p, i, "d", f"Citation index {c} is not in the file's authorities.", u)
                    continue
                pin = (seg.get("pin") or "").strip()
                fixed = self.auth_faults(a, pin)
                if (c, pin) not in told:
                    told.add((c, pin))
                    for f in fixed:
                        self.bad(topic, p, i, "d", f, u)
                # a "see also" the drafter added from another of the judge's sentences on the rule ("add") rests on
                # the judge's rulings on the standard, not on the rulings that hold the unit
                found = self.source_faults(a, pin, self.topic_src(T) if seg.get("add") or id(seg) in wide else src)
                for f in found:
                    self.bad(topic, p, i, "d", f, u)
                good += not (fixed or found)
        main = {s.get("c") for _, _, u in units for s, _ in cite_segs(u) if "c" in s}
        for row in T.get("auth") or []:
            if not (isinstance(row, list) and len(row) >= 4):
                self.bad(topic, None, None, "d", f"An authority-list row ({row!r}) is not [authority, rulings, court share, in draft].")
                continue
            ai, n, share, ind = row[:4]
            a = self.auth(ai)
            if a is None:
                self.bad(topic, None, None, "d", f"The standard's authority list names index {ai}, which the file's authorities do not hold.")
                continue
            nm = a.get("s") or a.get("k")
            if bool(ind) != (ai in main):
                self.bad(topic, None, None, "d", f"The authority list marks {nm} as {'in' if ind else 'not in'} the draft; the draft {'does not cite' if ind else 'cites'} it.")
            if isinstance(n, int) and isinstance(T.get("n"), int) and n > T["n"]:
                self.bad(topic, None, None, "d", f"The authority list counts {n} rulings citing {nm}; the standard has {T['n']}.")
            if not (isinstance(share, (int, float)) and 0 <= share <= 1):
                self.bad(topic, None, None, "d", f"The court share for {nm} is {share}, outside 0 to 1.")
        return good / total if total else None

    def auth_faults(self, a, pin):
        """Faults in an authority's record and its pin that the record alone shows."""
        k, n, s, p, d = (a.get(x) or "" for x in ("k", "n", "s", "p", "d"))
        out = []
        wl = _WL_KEY.match(k)
        rep = None if wl else _REP_KEY.match(k)
        nm = s or k
        if not (wl or rep):
            out.append(f"The authority key \"{k}\" is neither a reporter citation nor a Westlaw number.")
        if not n:
            out.append(f"The authority {k} has no case name.")
        if not s:
            out.append(f"The authority {k} has no short name.")
        elif n and not set(re.findall(r"[a-z0-9]+", s.lower())) <= set(re.findall(r"[a-z0-9]+", n.lower())):
            out.append(f"The short name \"{s}\" is not part of the case name \"{n}\".")
        if not _YEAR.search(p):
            out.append(f"The parenthetical for {nm} (\"{p}\") has no year.")
        if wl:
            if p and not _WL_DATE.search(p):
                out.append(f"The parenthetical for the Westlaw citation {k} (\"{p}\") has no full date.")
            if not d:
                out.append(f"The Westlaw citation {k} has no docket number.")
            if pin and not pin.startswith("*"):
                out.append(f"The Westlaw pin \"{pin}\" for {nm} lacks a star.")
        elif rep:
            if d:
                out.append(f"The reporter citation {k} carries a docket number (\"{d}\").")
            reporter = rep.group(2)
            if re.match(r"F\. ?(?:2d|3d|4th)$|F\. App", reporter) and p and not _CIRCUIT.search(p):
                out.append(f"The parenthetical for {nm} (\"{p}\") does not name the circuit.")
            if re.match(r"F\. Supp", reporter) and p and not _DISTRICT.search(p):
                out.append(f"The parenthetical for {nm} (\"{p}\") does not name the district court.")
            if re.match(r"So\. ?[23]d", reporter) and p and not _STATE.search(p):
                out.append(f"The parenthetical for {nm} (\"{p}\") does not name the court.")
            if pin:
                m = _PIN.match(pin)
                first = int(rep.group(3))
                if not m:
                    out.append(f"The pin \"{pin}\" for {nm} is not a page.")
                elif m.group(1):
                    out.append(f"The reporter pin \"{pin}\" for {nm} has a star.")
                else:
                    a1 = int(m.group(2))
                    if not first <= a1 <= first + 150:
                        out.append(f"The pin {a1} for {nm} falls outside pages {first} to {first + 150}.")
                    if m.group(3):
                        b, sa = m.group(3), str(a1)
                        b1 = int(sa[:len(sa) - len(b)] + b) if len(b) < len(sa) else int(b)
                        if b1 < a1:
                            out.append(f"The pin range \"{pin}\" for {nm} runs backward.")
        return out

    def topic_src(self, T):
        """Every ruling the standard's file names (recent rulings and the units' sources), as (ruling, page) pairs."""
        seen = []
        for ri in T.get("recent") or []:
            if ri not in seen:
                seen.append(ri)
        for p in T.get("paras") or []:
            for u in p.get("u") or []:
                for x in u.get("src") or []:
                    if x and x[0] not in seen:
                        seen.append(x[0])
        for e in T.get("extra") or []:
            for u in e.get("u") or []:
                for x in u.get("src") or []:
                    if x and x[0] not in seen:
                        seen.append(x[0])
        return [(ri, None) for ri in seen if self.ruling(ri)]

    def source_faults(self, a, pin, src):
        """Faults the unit's source rulings show: the authority not cited there, under another name, or not at the pin."""
        k, n, s, p = (a.get(x) or "" for x in ("k", "n", "s", "p"))
        out = []
        nm = s or n or k
        yr = [int(y) for y in _YEAR.findall(p)]
        dates = [self.ruling(ri).get("date", "") for ri, _ in src]
        newest = max((x for x in dates if x), default="")
        if yr and newest and min(yr) > int(newest[:4]):
            out.append(f"The authority {nm} ({p}) postdates every ruling that cites it.")
        if not src or not (_WL_KEY.match(k) or _REP_KEY.match(k)):
            return out
        ksq = CL.squeeze(k)
        words = [CL.squeeze(w) for w in [s] + sorted(title_words(n), key=len, reverse=True)[:2] if w]
        psq = CL.squeeze(re.split(r"\s?nn?\.", pin)[0]) if pin else ""
        has_key = has_name = has_pin = False
        psqs = [psq] if psq else []
        wide = re.fullmatch(r"(\d{2,})[-\u2013](\d)(\d)", re.split(r"\s?nn?\.", pin)[0].strip()) if pin else None
        if wide and wide.group(2) == wide.group(1)[-2]:
            # a range end the renderer gives two digits (rule 3.2(a), "804\u201305"): the ruling's own "804-5" is the same pages
            psqs += [CL.squeeze(wide.group(1) + d + wide.group(3)) for d in "-\u2013"]
        for ri, _ in src:
            r = self.ruling(ri)
            w = self.tx.doc(r.get("case", ""), r.get("doc", ""))["cites"]
            if ksq not in w:
                continue
            has_key = True
            has_name = has_name or any(x in w for x in words)
            has_pin = has_pin or any((ksq + q) in w or ("at" + q) in w for q in psqs)
        if not has_key:
            out.append(f"None of the unit's source rulings cites {nm} ({k}).")
        else:
            if words and not has_name:
                out.append(f"The source rulings cite {k} under a name other than \"{n}\".")
            if psq and not has_pin:
                out.append(f"The source rulings do not cite {nm} at {pin}.")
        return out

    # (e) full form, short form, and Id., on the reference renderer
    def check_forms(self, topic, T):
        SC = cite_module()
        if SC is None:
            return None
        keys = [e.get("key") for e in T.get("extra") or [] if e and e.get("key")]
        ok = total = 0
        literal = set()
        for side in ("move", "oppose"):
            for extras in (((), tuple(keys)) if keys else ((),)):
                o, t = self._forms_once(SC, topic, arrange(T, extras), side, extras, literal)
                ok += o
                total += t
        return ok / total if total else None

    def _forms_once(self, SC, topic, arr, side, extras, literal):
        self._SC = SC
        used, picks, last = set(), {}, None
        flat = [(p, i, u) for p, us in arr for i, u in enumerate(us)]
        for n, (p, i, u) in enumerate(flat):
            if u.get("own"):
                x = choose_own(u.get("src"), self.R, side, used, topic, last)
                if x:
                    picks[n] = x
                    used.add(x[0])
                    last = x[0]

        def own(n):
            x = picks.get(n)
            return SC.own_entry(self.R[x[0]], x[1], judge=self.code) if x else None

        try:
            out = SC.render([[u.get("s") or [] for u in us] for _, us in arr], self.A, own=own)
        except Exception as e:  # noqa: BLE001  a renderer failure is a finding about the draft or the renderer
            self.bad(topic, None, None, "e", f"standards_cite.render() fails on the draft ({type(e).__name__}: {e}).")
            return 0, 1
        rendered = [u for para in out for u in para]
        where = (" with the optional paragraphs on" if extras else "") + f" ({'moving' if side == 'move' else 'opposing'} side)"
        st = {"full": set(), "own": set(), "last": None}
        ok = total = 0
        for n, (p, i, u) in enumerate(flat):
            runs = rendered[n] if n < len(rendered) else []
            text = "".join(t for t, _ in runs)
            ital = [bool(it) for t, it in runs for _ in t]
            for s in u.get("s") or []:
                if isinstance(s, str) and _LIT_CITE.search(s) and (id(u), s) not in literal:
                    literal.add((id(u), s))
                    self.bad(topic, p, i, "e", f"Literal text holds a citation (\"{_LIT_CITE.search(s).group(0)}\"), whose form the renderer cannot set.", u)
            m = _DOUBLE_PERIOD.search(text)
            if m and (id(u), "..") not in literal:
                literal.add((id(u), ".."))
                self.bad(topic, p, i, "e", f"The rendered unit sets two periods (\"{text[max(0, m.start() - 20):m.end()]}\"){where}.", u)
            quoted = self._quoted_unpinned(u)
            pos = 0
            for kind, what, strings, italic in self._expected(u, picks.get(n), st):
                total += 1
                hit = None
                for alt, sx in strings:
                    j = _find_form(text, sx, pos, alt)
                    if j >= 0 and (hit is None or j < hit[1]):
                        hit = (alt, j, sx)
                if hit is None:
                    self.bad(topic, p, i, "e", f"The rendered unit{where} does not contain the {kind} form of {what}: \"{strings[0][1]}\".", u)
                    continue
                alt, j, sx = hit
                pos = j + len(sx)
                if alt != kind:
                    self.bad(topic, p, i, "e", f"The renderer{where} sets {what} in {alt} form (\"{sx}\"); the rules call for the {kind} form (\"{strings[0][1]}\").", u)
                    continue
                if italic and j < len(ital) and not ital[j]:
                    self.bad(topic, p, i, "e", f"The name in \"{sx}\" is set in roman type{where}.", u)
                    continue
                if kind in ("full", "short") and quoted and what in quoted and (id(u), what) not in literal:
                    literal.add((id(u), what))
                    self.bad(topic, p, i, "e", f"The quotation cites {what} without a page (\"{sx}\"){where}.", u)
                    continue
                ok += 1
        return ok, total

    def _quoted_unpinned(self, u):
        """Names of the authorities a unit cites without a page right after a quotation."""
        out, segs = set(), u.get("s") or []
        for k, seg in enumerate(segs):
            if isinstance(seg, dict) and seg.get("c") is not None and self.auth(seg.get("c")) and not (seg.get("pin") or "").strip():
                before = "".join(x for x in segs[:k] if isinstance(x, str)).rstrip()
                if before.endswith(("\u201d", "\"", "\u2019")):
                    a = self.auth(seg["c"])
                    out.add(a.get("s") or a.get("k"))
        return out

    @staticmethod
    def _strings(a, pin, cap, textual=False, noname=False):
        """{form: text} for the full, short, and Id. forms of an authority at a pin (the brief's rendering rules); textual:
        the citation stands inside a textual sentence, where the full form takes the authority's textual name ("t",
        rule 10.2.1(c)) when it has one; noname: subsequent history under the cited case's own name, whose full form
        gives no name (rule 10.7.2: "aff’d, 182 F.3d 353")."""
        k, n, s, d, p = (a.get(x) or "" for x in ("k", "n", "s", "d", "p"))
        if textual and a.get("t"):
            n = a["t"]
        if noname:
            n = ""
        db = is_wl(k)
        body = (d + ", " if d else "") + k + (((", at " if db else ", ") + pin) if pin else "") + (f" ({p})" if p else "")
        full = (n + ", " if n else "") + body
        if db:
            sb = k + (", at " + pin if pin else "")
        else:
            parts = k.split(" ")
            sb = f"{parts[0]} {' '.join(parts[1:-1])} " + (f"at {pin}" if pin else parts[-1])
        short = (s + ", " if s else "") + sb
        return {"full": full, "short": short, "Id.": ("Id." if cap else "id.") + (" at " + pin if pin else "")}

    def _own_strings(self, r, page, cap):
        no = r.get("no") or docket_no(r.get("case", ""))
        wl = (r.get("wl") or "") if getattr(self, "own_style", "rdoc") == "wl" else ""   # the site's default is R. Doc.
        tail = f" (E.D. La. {bb_date(r.get('date') or '1900-01-01')}) ({self.name}, J.)"
        if wl:
            # Westlaw's star pages run apart from the ruling's CM/ECF pages, so the Westlaw form carries no pin.
            full = f"{r.get('name', '')}, No. {no}, {wl}{tail}"
            short = f"{r.get('short', '')}, {wl}"
            return {"full": full, "short": short, "Id.": "Id." if cap else "id."}
        else:
            full = f"{r.get('name', '')}, No. {no}, R. Doc. {r.get('doc', '')}, at {page}{tail}"
            short = f"{r.get('short', '')}, No. {no}, R. Doc. {r.get('doc', '')}, at {page}"
            pin = str(page)
        return {"full": full, "short": short, "Id.": ("Id." if cap else "id.") + f" at {pin}"}

    def _expected(self, u, pick, st):
        """The citation forms the rules call for in one unit, in text order: [(form, what, [(form, text)...], italic)],
        the form called for first; st carries what the draft has cited so far."""
        segs = u.get("s") or []
        groups = _groups(segs)
        gid = {i: g for g, idxs in enumerate(groups) for i in idxs}
        out = []

        def add(a, pin, form, cap, what, same=False, textual=False, noname=False, bare=False):
            S = self._strings(a, pin, cap, textual, noname)
            if bare:            # in the text of a sentence, without a pin, after the full citation: the short name alone
                S["short"] = a.get("s") or ""
            if same:            # the page of the citation before: "Id." alone (an "Id. at" with the page is also found)
                S["Id."] = "Id." if cap else "id."
            out.append((form, what, [(form, S[form])] + [(f, S[f]) for f in ("full", "short", "Id.") if f != form],
                        bool((a.get("n") and not noname) if form == "full" else a.get("s") if form == "short" else True)))

        def tails(seg, full=True):
            for t in seg.get("tail") or []:
                if isinstance(t, dict) and t.get("h") and not full:
                    continue          # a short form carries no subsequent history (rule 10.9): the renderer leaves it out
                if isinstance(t, dict):
                    for c in (t.get("c") or []) + (t.get("x") or []):
                        if isinstance(c, dict) and c.get("c") is not None and self.auth(c.get("c")):
                            a = self.auth(c["c"])
                            form = "short" if c["c"] in st["full"] else "full"
                            st["full"].add(c["c"])
                            add(a, c.get("pin") or "", form, False, a.get("s") or a.get("k"), noname=bool(c.get("nn")))
                            tails(c, form == "full" or bool(t.get("h")))      # a link of a printed chain of history keeps what follows it

        SCm = getattr(self, "_SC", None)
        if pick and SCm is not None and hasattr(SCm, "own_place"):
            place, at = SCm.own_place(segs, groups)
        elif pick:
            place, at = "after", None
            if groups and len(segs) >= 2 and isinstance(segs[-1], str) and segs[-1].strip() == "." and groups[-1][-1] == len(segs) - 2:
                last = segs[-2]
                sigs = [segs[i].get("sig") or "" for i in groups[-1] if "rec" not in segs[i]]
                eff = next((x for x in reversed(sigs) if x), "")
                if (("c" in last and last.get("c") is not None) or "lit" in last) and eff in JOIN_SIGNALS and not last.get("in"):
                    place = "end"
        else:
            place, at = "", None

        def own_cite(cap, joined):
            r = self.ruling(pick[0])
            oid = f"{r.get('case', '')}|{r.get('doc', '')}"
            if not joined and st["last"] == ("own", oid):
                form = "Id."
            elif oid in st["own"]:
                form = "short"
            else:
                form = "full"
                st["own"].add(oid)
            S = self._own_strings(r, pick[1], cap)
            if form == "Id." and str(pick[1]) == st.get("pin", None):
                S["Id."] = "Id." if cap else "id."
            out.append((form, f"Judge {self.name}'s ruling in {r.get('short') or r.get('name')}",
                        [(form, S[form])] + [(f, S[f]) for f in ("full", "short", "Id.") if f != form], True))
            st["pin"] = str(pick[1])
            return oid

        for i, seg in enumerate(segs):
            if pick and i == at and place in ("before", "start", "in"):
                if place == "in":
                    st["last"] = None
                oid = own_cite(place != "in", place == "in")
                st["last"] = ("own", oid) if place == "before" else None
            if not isinstance(seg, dict) or i not in gid:
                continue
            idxs = groups[gid[i]]
            first = idxs[0] == i
            k, prev = idxs[0] - 1, []
            while k >= 0 and isinstance(segs[k], str):
                prev.append(segs[k])
                k -= 1
            before = "".join(reversed(prev))
            starts = (k < 0 and not before.strip()) or bool(re.search(r"(?:[.?!]|[.?!][\u201d\u2019\"')\]]{1,3})$", before.rstrip()))
            cap = first and starts and not seg.get("sig")
            c = seg.get("c")
            if pick and i == at and place == "start":
                cap = False
            if "c" in seg and c is not None and self.auth(c):
                a = self.auth(c)
                same = False
                if first and not seg.get("in") and st["last"] == ("c", c):
                    form = "Id."
                    same = (seg.get("pin") or "") == st.get("pin", None)
                elif c in st["full"]:
                    form = "short"
                else:
                    form = "full"
                    st["full"].add(c)
                add(a, seg.get("pin") or "", form, cap, a.get("s") or a.get("k"), same, textual=bool(seg.get("tx")),
                    bare=bool(form == "short" and (seg.get("in") or seg.get("tx")) and not seg.get("pin") and a.get("s") and not seg.get("tail")))
                tails(seg, form == "full" or bool(i > 0 and isinstance(segs[i - 1], str) and HIST_LINK_RE.search(segs[i - 1])))     # a link of a chain the text writes out
            if idxs[-1] == i:
                after = "".join(x for x in segs[i + 1:i + 2] if isinstance(x, str))
                multi = len(idxs) > 1 or before.rstrip().endswith(";") or after.lstrip().startswith(";")
                one = segs[idxs[0]]
                st["last"] = ("c", one.get("c")) if not multi and "c" in one and one.get("c") is not None else None
                st["pin"] = one.get("pin") or ""
        if pick and place in ("end", "after"):
            oid = own_cite(place == "after", place == "end")
            st["last"] = ("own", oid) if place == "after" else None
        elif pick and place in ("in", "start"):
            st["last"] = None
        return out

    # (f) the judge's own rulings cited
    def check_own(self, topic, T, allu):
        recent = [ri for ri in T.get("recent") or [] if self.ruling(ri)]
        own_units = [(p, i, u) for p, i, u in allu if u.get("own")]
        if not own_units:
            if recent:
                self.bad(topic, None, None, "f", f"The draft cites none of Judge {self.name}'s own rulings; {len(recent)} recent rulings on the standard are on file.")
                return 0.0
            return None
        oldest = min((self.ruling(ri).get("date", "") for ri in recent), default="")
        good = total = 0
        for p, i, u in own_units:
            src = u.get("src") or []
            if not src:
                self.bad(topic, p, i, "f", "The unit is marked for a citation to the judge's ruling and lists no source ruling.", u)
                total += 1
                continue
            for x in src:
                total += 1
                faults = self.own_faults(u, x, recent, oldest)
                for f in faults:
                    self.bad(topic, p, i, "f", f, u)
                good += not faults
        return good / total if total else None

    def own_faults(self, u, x, recent, oldest):
        if not (isinstance(x, list) and len(x) >= 2 and isinstance(x[0], int)):
            return [f"The source entry {x!r} is not [ruling, page]."]
        ri, page = x[0], x[1]
        r = self.ruling(ri)
        if r is None:
            return [f"The source entry names ruling {ri}, which the file's rulings do not hold."]
        out = []
        lab = self.label(ri)
        case, doc, date = r.get("case", ""), str(r.get("doc", "")), r.get("date", "")
        if not _CASE_NO.match(case):
            out.append(f"{lab}: the case number \"{case}\" is not in the form 2:25-cv-02451.")
        if not re.fullmatch(r"\d{1,5}", doc):
            out.append(f"{lab}: the document number \"{doc}\" is not a number.")
        if not re.fullmatch(r"(?:19|20)\d\d-\d\d-\d\d", date):
            out.append(f"{lab}: the date \"{date}\" is not a date.")
        if (r.get("no") or "") != docket_no(case):
            out.append(f"{lab}: the docket number \"{r.get('no')}\" does not match the case number (\"{docket_no(case)}\").")
        nm, sh = r.get("name") or "", r.get("short") or ""
        if not re.search(r" v\. |^In re |^Ex parte |^(?:In the )?Matter of |^United States ", nm):
            out.append(f"{lab}: the case name \"{nm}\" is not in the form \"Party v. Party\".")
        if not sh or not set(re.findall(r"[a-z0-9]+", sh.lower())) <= set(re.findall(r"[a-z0-9]+", nm.lower())):
            out.append(f"{lab}: the short name \"{sh}\" is not part of the case name.")
        if r.get("wl") and not _WL_KEY.match(r["wl"]):
            out.append(f"{lab}: the Westlaw number \"{r['wl']}\" is not in the form 2026 WL 1234567.")
        if self.rows:
            row = self.rows.get((case, doc))
            if row is None:
                out.append(f"{lab} is not among the written opinions on file.")
            else:
                if row.get("judge") != self.code:
                    out.append(f"{lab} is Judge {self.jnames.get(row.get('judge'), row.get('judge'))}'s ruling, not Judge {self.name}'s.")
                if row.get("rr") == 1:
                    out.append(f"{lab} is a report and recommendation.")
                if row.get("mj"):
                    out.append(f"{lab} was signed by a magistrate judge ({row.get('mj')}).")
                if row.get("date") and row.get("date") != date:
                    out.append(f"{lab}: the file dates the ruling {date}; the opinions on file date it {row.get('date')}.")
        if recent and ri not in recent and date >= oldest and not any(
                (self.ruling(x) or {}).get("case") == case and (self.ruling(x) or {}).get("date") == date for x in recent):
            # (a copy filed the same day in the same docket stands for the recent ruling it copies)
            out.append(f"{lab} is not among the judge's recent rulings on this standard in the file.")
        dd = self.tx.doc(case, doc)
        if not dd["ok"]:
            return out + [f"{lab}: the ruling's text is not on file."]
        if not isinstance(page, int) or isinstance(page, bool):
            return out + [f"{lab}: the page \"{page}\" is not a number."]
        pages = r.get("pages") if isinstance(r.get("pages"), int) and r.get("pages") > 0 else (max(dd["span"]) if dd["span"] else 1)
        if not 1 <= page <= pages:
            return out + [f"{lab}: page {page} is outside the ruling's {pages} pages."]
        if unit_pieces(u) and dd["stamped"]:
            f0 = self.find(u, ri, page, 0)[0]
            if f0 < NEAR:
                f1, _, s1 = self.find(u, ri, page, 1)
                if f1 >= NEAR and s1 is not None and s1 != page:
                    out.append(f"{lab}: the sentence starts on page {s1}, not page {page}.")
                elif f1 < NEAR:
                    fw, _, pw = self.find(u, ri)
                    out.append(f"{lab}: the sentence is on page {pw}, not page {page}." if fw >= NEAR else f"{lab} does not hold the sentence.")
        return out

    # (g) recency
    def check_recency(self, topic, T, allu):
        recent = [ri for ri in T.get("recent") or [] if self.ruling(ri)]
        rd = [self.ruling(ri).get("date", "") for ri in recent]
        struct = []
        if len(T.get("recent") or []) != len(recent):
            struct.append("The standard's recent list names rulings the file's rulings do not hold.")
        if rd != sorted(rd, reverse=True):
            struct.append("The standard's recent rulings are not listed newest first.")
        if len(recent) > 25 or len(set(recent)) != len(recent):
            struct.append("The standard's recent list holds more than 25 rulings or names one twice.")
        if rd and T.get("latest") != max(rd):
            struct.append(f"The standard's latest date reads {T.get('latest')}; its newest ruling is dated {max(rd)}.")
        if isinstance(T.get("n"), int) and T["n"] < len(recent):
            struct.append(f"The standard counts {T['n']} rulings and lists {len(recent)} recent ones.")
        if T.get("since") and T.get("latest") and T["since"] > T["latest"]:
            struct.append("The standard's first date follows its latest date.")
        if self.index is not None:
            row = ((self.index.get("judges") or {}).get(self.code) or {}).get(topic)
            want = [T.get("n"), T.get("latest")] + ([1] if T.get("one") else [])     # [n, latest, 1 when one ruling's section]
            if row != want:
                struct.append(f"index.json lists {json.dumps(row)} for the standard; the judge's file reads {json.dumps(want)}.")
        for s in struct:
            self.bad(topic, None, None, "g", s)
        newest5 = sorted(recent, key=lambda x: self.ruling(x).get("date", ""), reverse=True)[:5]
        N = T.get("n") if isinstance(T.get("n"), int) and T.get("n") else len(recent)
        good = tested = 0
        for p, i, u in allu:
            src = self.src(u)
            if not src:
                continue
            tested += 1
            faults = []
            sd = [self.ruling(ri).get("date", "") for ri, _ in src]
            if sd != sorted(sd, reverse=True):
                faults.append("The unit's source rulings are not listed newest first.")
            if len(u.get("src") or []) > 8 or len({ri for ri, _ in src}) != len(src):
                faults.append("The unit lists more than eight source rulings or names one twice.")
            if isinstance(u.get("n"), int) and u["n"] < len(src):
                faults.append(f"The unit counts {u['n']} rulings and lists {len(src)} sources.")
            if unit_pieces(u):
                top, have = max(sd), {ri for ri, _ in src}
                for ri in recent:
                    if self.ruling(ri).get("date", "") > top and ri not in have:
                        f, _, pg = self.find(u, ri)
                        if f >= NEAR:
                            faults.append(f"{self.label(ri)}, newer than every source listed, holds the sentence (page {pg}).")
                            break
                fr = [self.find(u, ri, pg if isinstance(pg, int) else None, 1)[0] for ri, pg in src]
                fr = [f if f >= NEAR else self.find(u, ri)[0] for f, (ri, _) in zip(fr, src)]   # a wrong page is check a's
                if fr[0] < VERBATIM and max(fr) >= VERBATIM:
                    j = fr.index(max(fr))
                    faults.append(f"The unit follows the wording of {self.label(src[j][0])}; the newest source, {self.label(src[0][0])}, words it differently.")
                share = (u.get("n") or len(src)) / N if N else 0
                if len(newest5) == 5 and 5 * share >= 2.5 and not any(self.find(u, ri)[0] >= NEAR for ri in newest5):
                    faults.append(f"Judge {self.name}'s five newest rulings on the standard (since {self.ruling(newest5[-1]).get('date', '')}) do not use the sentence.")
            for f in faults:
                self.bad(topic, p, i, "g", f, u)
            good += not faults
        base = good / tested if tested else (1.0 if recent else None)
        return None if base is None else max(0.0, base - 0.05 * len(struct))

    # (h) order
    def check_order(self, topic, T, units):
        recent = [ri for ri in T.get("recent") or [] if self.ruling(ri)][:10]
        paras = T.get("paras") or []
        for xi, e in enumerate(T.get("extra") or []):
            e = e or {}
            a = e.get("after")
            if not (isinstance(a, int) and not isinstance(a, bool)) or a >= len(paras):
                self.bad(topic, f"x{xi}", None, "h", f"The optional paragraph \"{e.get('key')}\" names paragraph {a} to follow; the draft has paragraphs 0 to {len(paras) - 1}.")
            if isinstance(e.get("n"), int) and isinstance(T.get("n"), int) and e["n"] > T["n"]:
                self.bad(topic, f"x{xi}", None, "h", f"The optional paragraph \"{e.get('key')}\" counts {e['n']} rulings; the standard has {T['n']}.")
            if not e.get("u"):
                self.bad(topic, f"x{xi}", None, "h", f"The optional paragraph \"{e.get('key')}\" has no units.")
        n_ok = n_pairs = 0
        seq = [(p, i, u) for p, i, u in units if unit_pieces(u)]
        for (p1, i1, u1), (p2, i2, u2) in zip(seq, seq[1:]):
            both = []      # (date, ruling, unit 1 comes first)
            for ri in dict.fromkeys([ri for ri, _ in self.src(u1)] + [ri for ri, _ in self.src(u2)] + recent):
                f1, a, _ = self.find(u1, ri)
                if f1 < NEAR or a < 0:
                    continue
                f2, b, _ = self.find(u2, ri)
                if f2 < NEAR or b < 0 or a == b:
                    continue
                both.append((self.ruling(ri).get("date", ""), ri, a < b))
            if not both:
                continue
            both.sort(reverse=True)
            top = both[:5]          # the judge's current order: the five newest rulings that hold both
            back = sum(1 for _, _, fwd in top if not fwd)
            n_pairs += 1
            if back * 2 > len(top):
                newest = top[0]
                tail = "" if not newest[2] else f"; the newest, {self.label(newest[1])}, follows the draft's order"
                self.bad(topic, p2, i2, "h", f"Judge {self.name}'s rulings state this unit before paragraph {p1} unit {i1} ({back} of the {len(top)} newest rulings that hold both{tail}).", u2)
            else:
                n_ok += 1
        return n_ok / n_pairs if n_pairs else None


# The JSON report goes where STANDARDS_EVAL_OUT names, when set (--out overrides).
SCRATCH_OUT = Path(os.environ["STANDARDS_EVAL_OUT"]) if os.environ.get("STANDARDS_EVAL_OUT") else None
CITE_NOTE = [""]
_CITE_MOD = []


def cite_module():
    """scripts/standards_cite.py when it loads and has render() and own_entry(), else None (CITE_NOTE says why)."""
    if not _CITE_MOD:
        try:
            import standards_cite as SC
            if not (hasattr(SC, "render") and hasattr(SC, "own_entry")):
                raise ImportError("it has no render() or own_entry()")
        except Exception as e:  # noqa: BLE001  another worker's module, possibly mid-edit
            SC = None
            CITE_NOTE[0] = f"standards_cite.py does not load ({type(e).__name__}: {e})"
        _CITE_MOD.append(SC)
    return _CITE_MOD[0]


def load_rows(root):
    """{(case, doc): opinions.json row}, with "mj" set on rulings a magistrate judge signed; {} without the file."""
    try:
        rows = {(r["case"], str(r["doc"])): r for r in read_rows(Path(root))}
    except OSError:
        return {}
    try:
        for o in json.loads((Path(root) / "data" / "magistrates.json").read_text(encoding="utf-8")).get("opinions", []):
            k = (o.get("case"), str(o.get("doc")))
            if k in rows:
                rows[k] = dict(rows[k], mj=o.get("mj") or "?")
    except (OSError, ValueError, AttributeError):
        pass
    return rows


def evaluate(files, root=ROOT, judge=None, topic=None, index=None):
    """Score the drafter's files ({code: parsed file}); returns the report."""
    rows = load_rows(root)
    tx = DraftTexts(Path(root) / "opinions_text")
    rep = {"v": 1, "root": str(root), "weights": WEIGHTS, "checks": CHECKS, "judges": {}, "defects": [], "notes": []}
    if cite_module() is None:
        rep["notes"].append(f"Check e skipped: {CITE_NOTE[0] or 'scripts/standards_cite.py is not available'}.")
    for code, F in sorted(files.items()):
        if judge and code != judge:
            continue
        sc = Scorer(F, root=root, texts=tx, rows=rows, index=index)
        if F.get("v") != 1:
            sc.notes.append(f"{code}: schema version {F.get('v')!r}, not 1{': ' + F['error'] if F.get('error') else ''}.")
        if index is not None and code not in (index.get("judges") or {}):
            sc.notes.append(f"{code}: index.json does not list the judge.")
        out = {}
        for tp, T in (F.get("topics") or {}).items():
            if topic and tp != topic:
                continue
            out[tp] = sc.score_topic(tp, T or {})
            out[tp]["defects"] = sum(1 for d in sc.defects if d["standard"] == tp)
        scores = [t["score"] for t in out.values()]
        rep["judges"][code] = {"name": sc.name, "score": round(sum(scores) / len(scores), 3) if scores else None, "topics": out}
        rep["defects"] += sc.defects
        rep["notes"] += sc.notes
        tx.clear()
    rep["notes"] = list(dict.fromkeys(rep["notes"]))
    return rep


def load_dir(d, judge=None):
    d = Path(d)
    files = {}
    for f in sorted(d.glob("*.json")):
        if f.name == "index.json" or (judge and f.stem != judge):
            continue
        try:
            files[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            files[f.stem] = {"v": None, "judge": f.stem, "topics": {}, "error": str(e)}
    try:
        index = json.loads((d / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = None
    return files, index


def print_report(rep, out=None, defects=40):
    w = (out or sys.stdout).write
    keys = list(CHECKS)
    w(f"{'Judge':6} {'Standard':13} " + " ".join(f"{k:>4}" for k in keys) + f" {'Score':>6} Grade Defects\n")
    for code, J in rep["judges"].items():
        for tp, t in J["topics"].items():
            cells = " ".join(f"{t['scores'][k]:4.2f}" if t["scores"][k] is not None else "   -" for k in keys)
            w(f"{code:6} {tp:13} {cells} {t['score']:6.3f}   {t['grade']}   {t['defects']:5}\n")
    by = collections.Counter(d["check"] for d in rep["defects"])
    w(f"\n{len(rep['defects'])} defects: " + ", ".join(f"{CHECKS[k]} {by[k]}" for k in keys if by[k]) + "\n")
    for d in rep["defects"][:defects]:
        loc = ("-" if d["para"] is None else d["para"] if isinstance(d["para"], str) else f"p{d['para']}") + (f".u{d['unit']}" if d["unit"] is not None else "")
        w(f"  {d['judge']} {d['standard']} {loc} [{d['check']}] {d['detail']}\n")
    if len(rep["defects"]) > defects:
        w(f"  ... {len(rep['defects']) - defects} more in the JSON report\n")
    for n in rep["notes"]:
        w(f"Note: {n}\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["coverage"]:
        ap = argparse.ArgumentParser(prog="standards_eval.py coverage")
        ap.add_argument("--topic")
        ap.add_argument("--judge")
        ap.add_argument("--unmatched", type=int, default=20)
        ap.add_argument("--root", default=str(ROOT))
        ap.add_argument("--cache", help="pickle of the corpus paragraphs (written on the first run)")
        ap.add_argument("--wide", action="store_true", help="every paragraph that states law, not only standard sections")
        ap.add_argument("--out")
        a = ap.parse_args(argv[1:])
        rep = coverage(a.topic, a.judge, a.unmatched, Path(a.root), Path(a.root) / "opinions_text", a.cache, wide=a.wide)
        print_coverage(rep)
        if a.out:
            Path(a.out).write_text(json.dumps(rep, indent=1, default=sorted), encoding="utf-8")
        return 0
    if argv[:1] == ["measure"]:
        ap = argparse.ArgumentParser(prog="standards_eval.py measure", description="print _MEASURED for standards_checklist.py")
        ap.add_argument("--block", required=True, help="coverage --out report on the legal-standard sections")
        ap.add_argument("--wide", required=True, help="coverage --wide --out report")
        a = ap.parse_args(argv[1:])
        print_measured(measured(json.loads(Path(a.block).read_text(encoding="utf-8")),
                                json.loads(Path(a.wide).read_text(encoding="utf-8"))))
        return 0
    if argv[:1] == ["eval"]:
        argv = argv[1:]
    ap = argparse.ArgumentParser(prog="standards_eval.py")
    ap.add_argument("--dir", help="the drafter's files (default <root>/data/standards)")
    ap.add_argument("--root", default=str(ROOT), help="the folder holding data/ and opinions_text/")
    ap.add_argument("--judge")
    ap.add_argument("--topic")
    ap.add_argument("--out", default=str(SCRATCH_OUT) if SCRATCH_OUT else "",
                    help="the JSON report (default: STANDARDS_EVAL_OUT when set; '' writes none)")
    ap.add_argument("--defects", type=int, default=40, help="defects to print")
    a = ap.parse_args(argv)
    root = Path(a.root)
    d = Path(a.dir) if a.dir else root / "data" / "standards"
    files, index = load_dir(d, a.judge)
    if not files:
        print(f"No drafter files in {d}.")
        return 1
    rep = evaluate(files, root=root, judge=a.judge, topic=a.topic, index=index)
    print_report(rep, defects=a.defects)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
