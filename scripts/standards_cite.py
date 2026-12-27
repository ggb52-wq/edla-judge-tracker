"""Citations in a judge's legal-standard sentences: parsed, resolved, and re-rendered in Bluebook form.

The Legal Standard drafter (scripts/legal_standard.py) copies a judge's own legal-standard sentences, with their
citation sentences, out of several of the judge's rulings and puts them in a new order. Every citation is then
rendered again for the new order: full form at first mention, short form after, "Id." only where the immediately
preceding citation is the same single authority. This module:

  Table.from_text(text)          the full citations in one opinion (body and footnotes), so short forms and Id. resolve
  tokenize(unit, table, prev)    one unit (a sentence and the citation sentences after it) -> segments; returns the last
                                 authority cited, so the caller can chain Id. across consecutive units of one block
  authority(key)                 {"k", "n", "s", "p", "d"}: key, case name, short name, parenthetical, docket number
  render(paras, auth, own=)      the reference renderer (the site's port must agree; tests/test_standards_cite.py)
  own_cite(row, page, ...)       a citation to one of the judge's own rulings; own_entry() packages it for render()
  bluebook_name(title)           PACER title -> (Bluebook case name, short name)
  short_names(texts_dir)         the short name judges use for each authority, read from the corpus
  wl_index(texts_dir, rows)      Westlaw numbers of this court's rulings, read from citations of them in the corpus

Segments (tokenize's output; a string is literal text):
  case citation   {"c": key, "pin": "678" | "*4" | "678 n.3" | "", "sig": "See" | "", "tail": [...], "f": F|S|I|P}
                  f is the source form (full, short, Id., supra); "in": 1 marks a citation inside a textual sentence
                  ("In Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986), the Court held"), never rendered as Id.;
                  a full citation also carries "n", "p", "d" as written there; "fix": "vol" marks a short form whose
                  volume was a typo for the opinion's own full citation of that case
  unresolved      {"c": None, "amb": True, "raw": text, ...}: an Id. after a string citation, an Id. whose pin cannot
                  belong to the authority before it, or a short form that resolves to no authority
  statute, rule,  {"lit": text, "sig": ""}: kept word for word; a separate segment so that the renderer knows an
  treatise         authority stands between two citations (Id. never reaches across it)
  record cite     {"rec": text}: a cite to the record of the case the sentence came from ("R. Doc. No. 11", "Rec. Doc.
                  38", "ECF No. 4", "supra note 4", an Id. that refers to one); "other": 1 when the record is another
                  case's ("No. 22-1519, R. Doc. No. 13, at 16-17")
  tail item       "(per curiam)" | {"rel": "quoting", "c": [citations]} | {"x": [segments]} (an explanatory
                  parenthetical that holds a citation) | {"rel": "abrogated on other grounds by", "c": [...], "h": 1}
                  (subsequent history, rendered after a comma; cert. denied and writ denied are dropped)

The text is data from court PDFs; nothing in it is acted on. Standard library only. Test: tests/test_standards_cite.py.
"""
import bisect
import collections
import datetime as dt
import json
import difflib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import citations as _cit  # noqa: E402  REPORTERS canon (scripts/citations.py; not changed here)

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "opinions_text"
CITATIONS = ROOT / "data" / "citations.json"
JUDGES = ROOT / "data" / "judges.json"

# ------------------------------------------------------------------------------------------------ reporters

# Reporters beyond citations.py's list. Each canonical form of a reporter both lists know is citations.py's, so keys
# agree with data/citations.json.
EXTRA_REPORTERS = [
    (r"F\.\s?App['’]?x\.", "F. App'x"),
    (r"Fed\.\s?App['’]?x\.?", "F. App'x"),
    (r"Fed\.\s?Cl\.", "Fed. Cl."),
    (r"Ct\.\s?Cl\.", "Ct. Cl."),
    (r"S\.\s?W\.\s?3d", "S.W.3d"),
    (r"S\.\s?W\.\s?2d", "S.W.2d"),
    (r"N\.\s?E\.\s?3d", "N.E.3d"),
    (r"N\.\s?E\.\s?2d", "N.E.2d"),
    (r"N\.\s?W\.\s?2d", "N.W.2d"),
    (r"S\.\s?E\.\s?2d", "S.E.2d"),
    (r"P\.\s?3d", "P.3d"),
    (r"P\.\s?2d", "P.2d"),
    (r"A\.\s?3d", "A.3d"),
    (r"A\.\s?2d", "A.2d"),
    (r"L\.\s?Ed\.(?!\s?2d)", "L. Ed."),
    (r"F\.\s?Cas\.", "F. Cas."),
    (r"La\.(?=\s\d)", "La."),
    (r"F4th(?=\s\d)", "F.4th"),
    (r"F3d(?=\s\d)", "F.3d"),
    (r"F2d(?=\s\d)", "F.2d"),
    (r"So\s?3d(?=\s\d)", "So. 3d"),
    (r"So\s?2d(?=\s\d)", "So. 2d"),
    (r"S\.\s?3d(?=\s\d)", "So. 3d"),
    (r"S\.\s?2d(?=\s\d)", "So. 2d"),
]
ALL_REPORTERS = list(_cit.REPORTERS) + EXTRA_REPORTERS
REP = "|".join("(?:%s)" % p for p, _ in ALL_REPORTERS)
# For naming a reporter matched alone: the patterns without their lookarounds ("F3d(?=\s\d)" -> "F3d").
_CANON = [(re.compile(re.sub(r"\(\?[=!][^()]*\)", "", p)), c) for p, c in ALL_REPORTERS]
_SUPREME = {"U.S.", "S. Ct.", "L. Ed. 2d", "L. Ed."}
# Pages a pin cite can run past the first page and still belong to the case: Supreme Court opinions are long.
_SPAN = {"U.S.": 260, "S. Ct.": 200, "L. Ed. 2d": 200, "L. Ed.": 200, "F. App'x": 60}
_SPAN_DEFAULT = 160


def canon_reporter(raw):
    raw = re.sub(r"\s+", " ", raw).strip()
    for pat, c in _CANON:
        if pat.fullmatch(raw):
            return c
    if raw.endswith(".") and raw[:-1] in ("F", "So", "La"):
        return raw
    return raw


def is_db(key):
    """A Westlaw or Lexis key ("2026 WL 2023814"), whose pins are star pages."""
    return " WL " in key or " LEXIS " in key


def split_key(key):
    """'556 U.S. 662' -> ('556', 'U.S.', '662'); '2026 WL 2023814' -> ('2026', 'WL', '2023814')."""
    parts = key.split(" ")
    return parts[0], " ".join(parts[1:-1]), parts[-1]


# ------------------------------------------------------------------------------------------------ patterns
# Every pattern here runs in linear time: no nested repetition, no two adjacent repetitions that can take the same
# characters (tests/test_standards_cite.py runs each on 200 KB adversarial inputs).

_PIN1 = (r"(?:\*?\s?\d{1,5}(?!\d)(?:\s?[-–—]\s?\*?\s?\d{1,5}(?!\d))?(?:\s?(?:&\s?)?nn?\.\s?\d{1,3}(?:\s?[-–]\s?\d{1,3})?)?"
         r"|nn?\.\s?\d{1,3}(?:\s?[-–]\s?\d{1,3})?)")
_CORE = (r"(?<![\w.§$/])(?P<vol>\d{1,4})\s{0,2}(?P<rep>" + REP + r")\s{0,3}(?:,\s?)?"
         r"(?:(?P<at>at)\s(?=\*?\s?\d)|(?P<page>\d{1,5})(?![\d\w]))")
_DBC = (r"(?<![\w])(?P<wy>(?:19|20)\d\d)\s(?P<db>WL|(?:U\.\s?S\.\s?(?:Dist|App)\.\s?|La\.\s?(?:App\.\s?)?|Bankr\.\s?|Tex\.\s?App\.\s?)?LEXIS)"
        r"\s?(?P<wn>\d{1,9})(?!\d)")
_IDC = (r"(?<![\w.])(?P<id>[Ii]d\.|[Ii]bid\.?"
        r"|[Ii]d(?=,?\sat\s\*?\d|\s\((?:quoting|citing|internal|emphasis|alteration)|;))(?![\w])")   # "Id at 332-33": no period
_SUPRAC = r"(?<![\w])(?P<supra>supra|infra)(?![\w])"
_RECC = (r"(?P<rec>(?<![\w.])(?:R\.\s?Docs?\.|Rec\.\s?Docs?\.|Record\s(?:Docs?\.|Documents?)|ECF\s(?:Nos?\.|Docs?\.|#)|Docs?\.(?=\s?(?:Nos?\.\s?)?#?\s?\d)"
         r"|Dkt\.?(?=\s?(?:Nos?\.\s?)?#?\s?\d)|Docket\s(?:Entry|Nos?\.)(?=\s?#?\s?\d))\s?(?:Nos?\.?\s?)?#?\s?\d{1,5})")
_STATC = (r"(?P<stat>(?<![\w])F\s?(?:ED|ed)\.?\s?R\.\s?(?:C\s?(?:IV|iv)\.\s?P(?:ROC|roc|RO|ro)?\.?|E\s?(?:VID|vid)\.|A(?:PP|pp)\.\s?P\.|C(?:RIM|rim)\.\s?P\.|B(?:ANKR|ankr)\.\s?P\.)"
          r"\s?\d{1,4}(?:\.\d{1,2})?(?:\([a-zA-Z0-9]{1,6}\))*(?:\s?[-–]\s?\([a-zA-Z0-9]{1,6}\))?(?:,\s?\([a-z0-9]{1,4}\)(?:\([a-zA-Z0-9]{1,6}\))*)*"
          r"|(?<![\w])\d{1,2}\s?U\.\s?S\.\s?C\.(?:\s?A\.)?\s?(?:§§?|[Ss]ec(?:tion)?s?\.?)\s?\d{1,5}(?:\s\d{1,4}(?=\())?[a-zA-Z]{0,3}(?:[-–]\d{1,4}[a-zA-Z]?)?(?:\([a-zA-Z0-9]{1,6}\))*"
          r"(?:\s?(?:,(?:\sand)?|and|&|–)\s?\d{1,5}(?!\d)(?!\s{0,2}(?:U\.\s?S\.\s?C|C\.\s?F\.\s?R|" + REP + r"))[a-zA-Z]{0,3}(?:[-–]\d{1,4}[a-zA-Z]?)?(?:\([a-zA-Z0-9]{1,6}\))*)*"
          r"|(?<![\w])(?:La\.\s?(?:Civ(?:il)?\.?\s?(?:Code|C\.)(?:\s?Ann\.)?|C\.\s?C\.\s?P\.|C\.\s?C\.|C\.\s?Civ\.\s?P(?:roc)?\."
          r"|Code\s(?:Civ(?:il)?|Crim)\.?\s(?:Proc(?:edure)?\.?|Pro\.|P\.)(?:\s?Ann\.)?|Code\sEvid\.(?:\s?Ann\.)?|C\.\s?Cr\.\s?P\."
          r"|C\.\s?E\.|Rev\.\s?Stat\.(?:\s?Ann\.)?|Stat\.\s?Ann\.|R\.\s?S\.)"
          # The same codes in small capitals ("LA. CIV. CODE ANN. art. 1927"; "L A." where the PDF split the first word).
          r"|L\s?A\.\s?(?:CIV(?:IL)?\.?\s?CODE(?:\s?ANN\.)?|CODE\s(?:CIV|CRIM)\.\s?(?:PROC\.|PRO\.|P\.)(?:\s?ANN\.)?|CODE\s?EVID\.(?:\s?ANN\.)?"
          r"|REV\.\s?STAT\.(?:\s?ANN\.)?|STAT\.\s?ANN\.|R\.\s?S\.|C\.\s?C\.\s?P\.|C\.\s?C\.))\s?(?:arts?\.\s?|ARTS?\.\s?|§§?\s?)?\d{1,5}(?:\s\d{1,4}(?=\())?(?:\.\d{1,3}(?!\d))?(?::\d{1,5}(?:\.\d{1,3})?)?(?:\([A-Za-z0-9]{1,6}\))*"
          r"(?:\s?[-–]\s?\([A-Za-z0-9]{1,6}\))?(?:,\s?\([A-Za-z0-9]{1,4}\)(?:\([A-Za-z0-9]{1,6}\))*)*(?:\s?(?:[-–]|,(?:\sand)?|and|&)\s?\d{1,5}(?:[.:]\d{1,5}){0,2}(?:\([A-Za-z0-9]{1,6}\))*(?!\d)(?!\.\d)(?!\s{0,2}(?:U\.\s?S\.\s?C|C\.\s?F\.\s?R|"
          + REP + r")))*"
          r"|(?<![\w])\d{1,2}\s?C\.\s?F\.\s?R\.\s?(?:§§?\s?)?\d{1,4}(?:\.\d{1,5})?(?:\([a-zA-Z0-9]{1,6}\))*(?:\s?[-–]\s?\([a-zA-Z0-9]{1,6}\))?"
          r"|(?<![\w])(?:Local\s(?:Civil\s)?Rule|L\.\s?R\.|LR)\s?\d{1,3}(?:\.\d{1,2}){0,2}(?:\([a-zA-Z0-9]{1,4}\))*)")
_TREATC = (r"(?P<treat>Federal\sPractice\s(?:and|&)\sProcedure|Fed\.\s?Prac\.\s?(?:&|and)\s?Proc\.|Moore['’]s\sFederal\sPractice"
           r"|FEDERAL\sPRACTICE\s(?:AND|&)\sPROCEDURE|FED\.\s?PRAC\.\s?(?:&|AND)\s?PROC\.|MOORE['’]S\sFEDERAL\sPRACTICE"
           r"|FED\.\s?PRACTICE\s(?:AND|&)\sPROCEDURE|Fed\.\sPractice\s(?:and|&)\sProcedure"
           r"|Restatement\s\((?:First|Second|Third|Fourth)\)|Black['’]s\sLaw\sDictionary)")
ANCHOR_RE = re.compile("|".join([_CORE, _DBC, _IDC, _SUPRAC, _RECC, _STATC, _TREATC]))
SCAN_RE = re.compile(_CORE + "|" + _DBC)

PIN_NEXT_RE = re.compile(r"\s?,\s?(?:at\s)?(" + _PIN1 + r")")
PIN_AT_RE = re.compile(r"(" + _PIN1 + r"(?:\s?,\s?" + _PIN1 + r")*)")
PIN1_RE = re.compile(r"(" + _PIN1 + r")")
PARALLEL_SHORT_RE = re.compile(r"\s?,\s?\d{1,4}\s{0,2}(?:" + REP + r")\s{0,3}(?:at\s)?\d{1,5}(?!\d)(?:\s?[-–—]\s?\d{1,5}(?!\d))?")
SPLIT_PIN_RE = re.compile(r"\s(\d{1,3})(?=\s?[(,;.)]|$)")
# "Jones, 427 F.3d 987 at 994": a short form written with the first page (57 in the corpus).
BARE_AT_RE = re.compile(r"\sat\s(" + _PIN1 + r")(?=\s?[(,;.)\]]|\s[A-Z(]|$)")
ID_PIN_RE = re.compile(r"\s?,?\s?a\s?t\s(" + _PIN1 + r"(?:\s?,\s?" + _PIN1 + r")*)")
DB_PIN_RE = re.compile(r"(?:\s?(?:,\s?)?(?:a\s?t\s?(?=\*?\s?\d)|,\s?(?=\*))|\s{1,2}(?=\*\s?\d))(\*?\s?\d{1,5}(?!\d)(?:\s?[-–—]\s?\*?\s?\d{1,5}(?!\d))?(?:\s?(?:&\s?)?nn?\.\s?\d{1,3})?"
                       r"(?:\s?,\s?\*\s?\d{1,5}(?!\d)(?:\s?[-–—]\s?\*?\s?\d{1,5}(?!\d))?)*)")
# a parallel citation after a pin: "477 U.S. at 248, 106 S. Ct. 2505" and "248, 106 S.Ct. at 2510" (the page after "at")
REP_AHEAD_RE = re.compile(r"\s{0,2}(?:" + REP + r")\s{0,3}(?:at\s{1,2})?\d")
DB_AHEAD_RE = re.compile(r"\s(?:WL|LEXIS|U\.S\.\sDist\.)\s")
PARALLEL_RE = re.compile(r"\s?,\s?(\d{1,4})\s{0,2}(" + REP + r")\s{0,3}(\d{1,5})(?![\d\w])")
PARALLEL_DB_RE = re.compile(r"\s?,\s?(?:19|20)\d\d\s(?:WL|U\.S\.\s(?:Dist|App)\.\sLEXIS)\s\d{1,9}(?!\d)")
PAREN_RE = re.compile(r"\s?(?:,\s?)?\(([^()]{1,90})\)")
OPEN_RE = re.compile(r"\s?\(")
YEAR_END_RE = re.compile(r"(?<![\d])((?:1[789]|20)\d\d)$")
SPLIT_YEAR_RE = re.compile(r"(?<![\d])(?:(1[789]|20) (\d\d)|(1[789]\d|20[0-3]) (\d))$")     # "(S.D. Tex. 20 15)", "(5th Cir. 200 8)": a year the PDF split
NUM_DATE_RE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{2,4})$")
NUM_TAIL_RE = re.compile(r"(?<![\d/])(\d{1,2}) ?/ ?(\d{1,2}) ?/$")     # "(5th Cir. 10/21/ 2022)": the month and day before a year
DIST_COMMA_RE = re.compile(r"(?<![\w.])([NSEWMC])\.D(?:,|(?= ))\s*(?=[A-Z])")  # "(E.D, La. ...)", "(E.D La. ...)" -> "E.D. La."
MONTH_DAY_RE = re.compile(r"(?<![\w])(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s?(\d{1,2}),?$")
HIST_RE = re.compile(
    r"\s?,\s?(?P<h>(?:cert\.?|certiorari)\s(?:denied|dismissed|granted)|reh['’]g(?:\sen\sbanc)?\s(?:denied|granted)|writs?\s(?:denied|not\sconsidered|granted|dismissed)"
    r"|aff['’]d(?:\sin\spart)?(?:\s(?:and|&)\s(?:rev['’]d|vacated)\sin\spart)?(?:\son\sother\sgrounds)?|aff['’]g"
    r"|rev['’]d(?:\sin\spart)?(?:\son\sother\sgrounds)?|rev['’]g|vacated(?:\sin\spart)?(?:\son\sother\sgrounds)?(?:\sand\sremanded)?"
    r"|(?:abrogated|overruled|superseded|disapproved|modified)(?:\sin\spart)?(?:\s(?:by|on)\s(?:statute|rule|other\sgrounds))?(?:\son\sother\sgrounds)?"
    r"(?:\s(?:by|as\sstated\sin|as\srecognized\sin|in))?|abrogation\srecognized\s(?:by|in)"
    r"|as\samended(?:\son\s(?:denial\sof\s)?reh['’]g(?:\s(?:and|&)\sreh['’]g\sen\sbanc|\sen\sbanc)?)?(?=\s?,?\s?\()"
    r")\s?(?:,\s?)?")
HIST_DROP_RE = re.compile(r"^(?:cert|certiorari|reh|writ|as\samended)")
LA_DOCKET_RE = re.compile(r",\s?((?:19|20)\d\d\s?-\s?[A-Z]{0,2}\s?-?\s?\d{2,6}),\s?$")
SPLIT_SECTION_RE = re.compile(r"((?:§§?|[Aa][Rr][Tt][Ss]?\.)\s?\d{1,5})\s(\d{1,4})(?=\()")     # "§ 1 332(a)", "art. 1 266(A)": a number the PDF split
SUB_NOM_RE = re.compile(r"sub\snom\.\s?")
# T8: a later decision that abrogates or overrules is introduced by "by" ("abrogated on other grounds by Little").
HIST_NEEDS_BY_RE = re.compile(r"(?:abrogated|overruled|superseded|disapproved|modified)(?:\sin\spart)?(?:\son\sother\sgrounds)?")
HIST_TARGET_RE = re.compile(r"(?:\d{1,4}\s(?:U\.\s?S\.|S\.\s?Ct\.)\s(?:\d{1,5}|_{1,9})|Nos?\.\s[\w-]{1,20})(?:\s?\([^()]{1,40}\))?"
                            r"|\([^()]{0,40}(?:19|20)\d\d\)")       # "as amended on denial of reh'g (Dec. 19, 1997)"
REL_RE = re.compile(r"(?P<r>(?:quoting|citing|cited\sin|quoted\sin|cited\swith\sapproval\sin|adopting|discussing|collecting\scases(?:\sand\sciting)?|applying|relying\son)"
                    r"(?:\swith\sapproval)?(?:\sin\spart)?(?:,?\se\.g\.,)?)\s")
SEP_RE = re.compile(r"\s?;\s?(?:and\s)?")
WITH_RE = re.compile(r"\s?,\s?(?P<w>with)\s")
WITH_AHEAD_RE = re.compile(r",\s?with\s")
ITEM_SEP_RE = re.compile(r"\s?(?:;\s?(?:and\s)?|,?\sand\s)")
SIG_RE = re.compile(r"(?<![\w])(?P<s>(?:[Ss]ee\salso|[Ss]ee\sgenerally|[Bb]ut\ssee|[Bb]ut\scf\.|[Cc]f\.|[Aa]ccord|[Cc]ompare|[Cc]ontra|[Ss]ee)"
                    r"(?:,?\s?e\.\s?g\.\s?,?)?,?|[Ee]\.\s?g\.\s?,?)\s?(?:,\s?)?$")
SENT_END_RE = re.compile(r"(?:[.?!]|[.?!][”’\"')\]]{1,3})$")
PAREN_ANY_RE = re.compile(r"[()]")
APPOSITIVE_RE = re.compile(r"[^,]{0,80}?\b(?:Court|Courts|Circuit)\b[^,]{0,60},\s(?=[A-Z])"
                           r"(?!(?:Limited|Ltd\.|Inc\.|LLC|L\.L\.C\.|Co\.|Corp\.|L\.P\.|LLP|L\.L\.P\.|N\.A\.)[\s,])")
QUOTE_RE = re.compile("[“”]")
DOCKET_KW_RE = re.compile(r",\s?(?:(?:Civil\sAction|CIVIL\sACTION|Civ\.?\s?A(?:ction)?\.?|C\.\s?A\.|Case|Docket|Misc\.|Adv\.(?:\sProc\.)?|Bankr\.|Cr(?:im)?\.|MDL)\s)?(?:Nos?\.|NOS?\.)\s?(?=\S)")
DOCKET_BARE_RE = re.compile(r",\s?((?:\d{1,2}\s?:\s?)?\d{2}\s?[-\u2013]\s?(?:[A-Za-z]{2,3}\s?-?\s?)?\d{1,6}(?:\s?-\s?[A-Za-z]{1,4})*"
                            r"|\d\s?-\s?\d{2}\s?-\s?[A-Za-z]{2,3}\s?-\s?\d{1,6}(?:\s?-\s?[A-Za-z]{1,4})*)$")
# A bare docket number with the cases consolidated with it ("McCallon v. BP Am. Prod. Co., 05\u20130597, c/w 05\u20130700,
# 2006 WL 3246886"): the lead case's number.
CW_BARE_RE = re.compile(r",\s?((?:\d{1,2}\s?:\s?)?\d{2}\s?[-\u2013]\s?\d{1,6}),?\s(?:[cC]/[wW]\.?|consolidated\swith)\s(?:Nos?\.\s?)?"
                        r"(?:\d{1,2}\s?:\s?)?\d{2}\s?[-\u2013]\s?\d{1,6}(?:\s?(?:,|and|&)\s?(?:\d{1,2}\s?:\s?)?\d{2}\s?[-\u2013]\s?\d{1,6})*$")
DOCKET_NO_COMMA_RE = re.compile(r",\s?(Nos?\.\s?(?:\d:)?\d{2}\s?-\s?(?:cv\s?-?\s?)?\d{1,6}(?:\s?-\s?[A-Z]{1,4})?)$")
PD_NUM_RE = re.compile(r",\s?(\d{2,4}\s?-\s?[A-Z]{0,3}\s?-?\s?\d{1,6})(?:,\s?pp?\.\s?\d{1,4}(?:\s?[-–]\s?\d{1,4})?)?\s?$")
PD_COURT_RE = re.compile(r"La\.[^()]{0,40}?\d{1,2}\s?/\s?\d{1,2}\s?/\s?\d{2,4}")
REC_MORE_RE = re.compile(r"(?:-\d{1,3})?(?:\s?(?:,\s?and|,|and|&)\s?(?:R\.\s?Doc\.\s?)?\d{1,5}(?:-\d{1,3})?(?=[\s,;.)]|$))*"
                         r"(?:\s?,?\s?(?:at\s)?(?:pp?\.\s?|¶¶?\s?)?\d{1,5}(?:\s?[-–]\s?\d{1,5})?(?:\s?,\s?\d{1,5}(?:\s?[-–]\s?\d{1,5})?)*)?")
OTHER_DOCKET_RE = re.compile(r"(?:Nos?\.|Number)\s?(?:\d:)?\d{2}\s?-\s?(?:cv\s?-?\s?)?\d{1,6}(?:\s?-\s?[A-Z]{1,4})?\s?,?\s?$")
TREATISE_NAME_RE = re.compile(r"(?:WRIGHT|MILLER|MOORE|Wright|Miller|Moore['’]s|(?<![A-Z])[A-Z]{3,30}\s?&\s?[A-Z]{3}|Restatement|Prosser|Keeton)")
TREAT_SUPRA_PIN_RE = re.compile(r"\s?,?\s?(?:at\s)?(?:§§?\s?\d{1,5}(?:\.\d{1,3})?(?:\s?[-–]\s?\d{1,5})?|\d{1,5}(?:\s?[-–]\s?\d{1,5})?)")
SUPRA_AFTER_RE = re.compile(r"\s(?:note|notes|n\.|Part|Parts|Section|Sections|§|pp?\.)\s?\w{1,6}(?:\.\w{1,6}){0,3}")
TREAT_TAIL_RE = re.compile(r"(?:\s(?:Civ\.|Civil|CIV\.|Juris\.|Jurisdiction)(?:\s\d[a-z]{1,2})?)?(?:\sof\s[A-Z][a-z]{1,20}(?:\s(?:of\s)?[A-Z][a-z]{1,20}){0,3})?(?:\s\d{1,4}(?=\s\())?"
                           r"(?:\s?§§?\s?\d{1,5}(?:\.\d{1,3})?[A-Za-z]?(?:\[\d{1,3}\]){0,3}(?:\s?[-–]\s?\d{1,5})?)?"
                           r"(?:,\s?at\s\d{1,5}(?:\s?[-–]\s?\d{1,5})?)?(?:\s?\([^()]{1,40}\))?")
TOKEN_RE = re.compile(r"\S+")
STAMP_RE = re.compile(r"Case \d:\d\d-[a-z]{2}-\d{3,5}[\w\-]{0,40}\s{1,9}Document \d{1,5}[\w\-]{0,10}\s{1,9}Filed \d\d/\d\d/\d\d\s{1,9}Page \d{1,4} of \d{1,4}(?:\s{0,9}\n\s{0,9}\d{1,3}[ \t]{0,9}(?=\n))?")
WS_RE = re.compile(r"\s+")
SP_BEFORE_RE = re.compile(r"(?<![ \[]) +(?=[,;)\]])")      # "Iqbal , 556" -> "Iqbal, 556"; not "revise[ ]"
SP_AFTER_RE = re.compile(r"(?<=[(\[]) +(?!\])")
EMPTY_BRACKETS_RE = re.compile(r"\[\]")                    # rule 5.2(b): letters omitted from a word, "judgment[ ]"
# Letters omitted from a word: the bracket closes up to the word. A PDF sets a space between the two in a few copies
# ("nudge [] their claims" in 5 of the corpus's 32 copies, round 6, ILRL r12b6 2.2; "accept [] all" in 1 of 46, "view []
# those" in 1 of 44, "require [] that" in 1 of 8, "plead [] factual" in 1 of 4). An empty bracket that stands for an
# omitted word keeps its spaces ("grounds of [ ] entitlement to relief", "the district court [ ] to"), so the rule
# names the words.
BRACKET_WORD_RE = re.compile(r"(?<![A-Za-z])(nudge|accept|view|require|plead) (?=\[ ?\] ?(?:their|all|those|that|factual)(?![A-Za-z]))")
# a stray comma between a volume and its reporter after a case name ("Twombly, 550, U.S. 544, 555")
VOL_COMMA_RE = re.compile(r"(?<=[A-Za-z.’'\)], )(\d{1,4}), (?=(?:U\.S\.|S\. ?Ct\.|L\. ?Ed\.|F\.(?: ?(?:2d|3d|4th)| ?Supp\.| ?App[’']x)|So\. ?(?:2d|3d))\s{0,2}\d)")
# the rules' names in the form court documents use (Bluepages B12.1.3): "Fed. R. Civ. P.", whatever the judge's typeface
# or abbreviation ("FED. R. CIV. P.", "Fed. R. Civ. Pro.", "Fed. R. Civ. Proc.", "Fed.R.Civ.P.")
RULE_FORMS = (
    (re.compile(r"\bF(?:ED|ed)\.? ?R\. ?C(?:IV|iv)\. ?P(?:ROC|roc|RO|ro)?\.?(?= ?\d)"), "Fed. R. Civ. P. "),
    (re.compile(r"\bF(?:ED|ed)\.? ?R\. ?E(?:VID|vid)\.?(?= ?\d)"), "Fed. R. Evid. "),
    (re.compile(r"\bF(?:ED|ed)\.? ?R\. ?A(?:PP|pp)\. ?P(?:ROC|roc|RO|ro)?\.?(?= ?\d)"), "Fed. R. App. P. "),
    (re.compile(r"\bF(?:ED|ed)\.? ?R\. ?C(?:RIM|rim)\. ?P(?:ROC|roc|RO|ro)?\.?(?= ?\d)"), "Fed. R. Crim. P. "),
    (re.compile(r"\bF(?:ED|ed)\.? ?R\. ?B(?:ANKR|ankr)\. ?P(?:ROC|roc|RO|ro)?\.?(?= ?\d)"), "Fed. R. Bankr. P. "),
)
RULE_NUM_SPACE_RE = re.compile(r"(?:(?<=\. P\. )|(?<=Evid\. )) +")
# A federal rule typed in capitals with its first subdivision in capitals too ("FED. R. CIV. P. 65(A)(2)", Judge Morgan's
# footnotes): the first subdivision of a federal rule is a lower-case letter; a later one stays ("26(B)(3)(A)" -> "26(b)(3)(A)").
CAPS_RULE_SUB_RE = re.compile(r"\b(FED\.? ?R\. ?(?:CIV\. ?P(?:ROC|RO)?|EVID|APP\. ?P(?:ROC|RO)?|CRIM\. ?P(?:ROC|RO)?|BANKR\. ?P(?:ROC|RO)?)"
                              r"\.? ?\d+(?:\.\d+)?)\(([A-Z])\)")
# A citation sentence that names a federal rule in words ("... as a matter of law.” Federal Rule of Civil Procedure 56."
# in Judge Crain's Rule 56 rulings): the rule in the court-document form a citation takes (Bluepages B12.1.3).
RULE_WORDS_SENT_RE = re.compile(r"(?<=[.?!])([”’\"']?\s)Federal\sRules?\sof\s(Civil\sProcedure|Evidence|Appellate\sProcedure|Criminal\sProcedure|Bankruptcy\sProcedure)\s"
                                r"(\d{1,4}(?:\([a-zA-Z0-9]{1,6}\))*)(?=\.(?:\s|$))")
RULE_WORDS = {"Civil Procedure": "Fed. R. Civ. P.", "Evidence": "Fed. R. Evid.", "Appellate Procedure": "Fed. R. App. P.",
              "Criminal Procedure": "Fed. R. Crim. P.", "Bankruptcy Procedure": "Fed. R. Bankr. P."}
# an ellipsis (rule 5.3: three periods with spaces between, and a fourth for a sentence's end)
ELLIPSIS_RE = re.compile(r"( ?)\.(?: ?\.){2,3}( ?)")
ELLIPSIS_OPEN = set("“‘\"'([")
ELLIPSIS_CLOSE = set("”’\"'),;:]?!")
SP_PERIOD_RE = re.compile(r"(?<=[A-Za-z]) +\.(?=[,;)]|\s(?!\.)|$)")
SPLIT_HYPHEN_RE = re.compile(r"(?<=\b[A-Z]) -(?=[A-Z])")
CASE_NO_RE = re.compile(r"(?<![\w:])(?:(\d)\s?:\s?)?(\d{2})\s?-\s?(?:(cv|CV|civ|Civ|md|MD|cr|CR)\s?-?\s?)?(\d{1,6})(?![\d])")
WORD_RE = re.compile(r"[a-z0-9]+")
PIN_NUM_RE = re.compile(r"\d{1,5}")
RANGE_RE = re.compile(r"(\*?)(\d{1,5})\s?[-–—]\s?\*?\s?(\d{1,5})")

# Words that are never the first word of a case name: sentence lead-ins and signals.
LEAD = set("""See Cf. Accord Compare But In Under As According Following Applying Citing Quoting Per Thus Therefore Here However
Moreover Indeed Notably Accordingly Further Furthermore Likewise Similarly Additionally Because Although While When Since Where
Unlike Like After Before Also And Or Then Again Even Finally First Second Third Specifically Recently Instead Rather Still Yet
So Though Whether If Once Until Upon Within With Without Through Throughout During Despite Given Relying Consequently Hence
Nevertheless Nonetheless Generally Ultimately Importantly Courts Court Plaintiff Plaintiffs Defendant Defendants This That
These Those Each Every Any All No Neither Either Both Some Many Most Other Others Our Its Their His Her E.g. E.g., Id. Id Ibid.
Contra Cf Accord, Compare, To For From By On At Of Applying, Quoting, Citing,""".split())
# Lead-in words that also begin party names ("First Nat'l Bank of Ariz. v. Cities Serv. Co.").
NAME_LEADS = {"First", "Second", "Third", "Our", "All", "Every", "Union"}
# Lower-case words that sit inside a party's name between capitalized words ("Springboards to Educ., Inc.", "Freedom from
# Religion Found.", "Zea v. Avis Rent a Car Sys.", "Getty Oil Corp., a Div. of Texaco", "Matherne v. La. through Dep’t").
NAME_INNER = {"to", "from", "through", "a", "an"}
_ABBR_END_RE = re.compile(r"[A-Z][a-z]{1,6}\.")
# Lead-in words that sit inside a party's name between capitalized words (the middle pass of name_start).
MID_LEADS = {"And", "Through", "For", "Of", "On", "At", "To", "By", "From", "With", "Under", "Upon", "In"}
CONNECT = set("of the and & for de del la le du des von van der da di dos das y et al. al ex rel. rel on at v. vs. v re re: parte d/b/a a/k/a f/k/a n/k/a o/b/o l' d' in by as".split())
# Abbreviations that end in a period inside case names (Bluebook tables T6 and T10 and the like), lower case, no period.
ABBR = set("""corp co inc ltd bros dist univ auth mgmt natl comm cnty intl prods prod servs serv assocs assoc indus envtl hosp hosps educ
ass'n ass’n dep't dep’t gov't gov’t int'l int’l nat'l nat’l sys tech techs transp props prop invs inv mktg mkt pharms pharm labs lab elecs
elec chem auto mfrs mfr mfg ctys parish indem prot assur hldgs enters enter sols grp invest ctr agric inst med metro cmty cmtys fed'n
fed’n comm'n comm’n comm'r comm’r comm'rs comm’rs sec'y sec’y admin adm'r adm’r adm'rs adm’rs civ corr dev engr eng'g eng’g found
mut ret cas fid fin gen guar hous imp indep info inj ins liab litig mach maint mar mech mem'l mem’l merch mortg mun org pac pers pres
pub publ'g publ’g ref reg'l reg’l rehab res rest sav sch schs sci sec soc soc'y soc’y st sur tel telecomm temp tpk twp unif util
utils vill acad advert all alt am apt atl bd bhd bldg bus cap cent coal coll commc'n commc’n commc'ns commc’ns comp condo cong consol
constr cont'l cont’l coop def det dir disc distrib div e econ emp emps ent env't env’t equal equip exch exec expl exp off ops
p'ship p’ship par prob pro r.r ry s'holder s’holder ne nw se sw w n s ave blvd hwy rd mt ft jr sr dr mr mrs ms no nos ste apts ests
ala ariz ark cal colo conn del fla ga haw ida ill ind kan ky la md mass mich minn miss mo mont neb nev okla or pa tenn tex va vt
reg just emps const loc wash wis wyo n.y n.j n.c s.c n.d s.d n.h n.m r.i w.va d.c u.s u.s.a l.l.c l.p n.a s.a p.c l.l.p llc llp plc dba ltda cia""".split())
SENT_FINAL_SHORT = {"Act", "Code", "Rule", "Law", "Fact", "Lien", "Bar", "Suit", "Tort", "Part", "Sale", "Loan", "Lease", "Note"}
_SENT_FINAL_WORDS = {"Court", "Courts", "Rules", "Claims", "Circuit", "States", "Federal", "Clause", "Statute", "Section"}
ENTITY_CAPS = {"LLC", "INC", "CO", "LTD", "LLP", "PLC", "NA", "SA", "LP", "PC", "USA"}
STOP_NAME_WORDS = set("inc corp co llc l.l.c ltd lp l.p llp n.a the of and v vs in re et al ins company corporation s.a ex rel parte for "
                      "on at by as".split())

MONTHS = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec."]
_MONTH_OF = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
SIGNAL_BASE = {"see": "See", "see also": "See also", "see generally": "See generally", "but see": "But see", "but cf.": "But cf.",
               "cf.": "Cf.", "accord": "Accord", "compare": "Compare", "contra": "Contra"}
# A ruling of the judge's own holds the sentence itself, so it is cited with no signal (rule 1.2(a)), joined only to
# citations that carry none, and before the first citation that carries one (own_place(); rule 1.3 puts citations
# without a signal first): "[ruling]; see Iqbal ...", not "See Iqbal ...; [ruling]".
JOIN_SIGNALS = {""}
# Signals of support (Bluebook rule 1.2(a)). A citation sentence that opens with a signal of another type (compare,
# contra, but see, but cf., see generally) keeps it to itself (rule 1.3): the judge's ruling goes in a sentence before.
SUPPORT_SIGNALS = {"", "E.g.,", "Accord", "Accord, e.g.,", "See", "See, e.g.,", "See also", "See also, e.g.,", "Cf.",
                   "Cf., e.g.,"}
# Names judges shorten by convention other than by the first party (Bluebook rule 10.9).
CONVENTIONAL = {"556 U.S. 662": "Iqbal", "550 U.S. 544": "Twombly", "477 U.S. 317": "Celotex", "477 U.S. 242": "Anderson",
                "475 U.S. 574": "Matsushita", "37 F.3d 1069": "Little", "509 U.S. 579": "Daubert", "526 U.S. 137": "Kumho Tire"}

# ------------------------------------------------------------------------------------------------ text helpers


def clean(text):
    """Whitespace collapsed and PDF spacing leftovers repaired: "Iqbal , 556" -> "Iqbal, 556", "(en banc )"; empty
    brackets as "[ ]", an ellipsis as ". . .", and the federal rules' names in their court-document form."""
    t = WS_RE.sub(" ", (text or "").replace("\u00ad", "").replace("\u2026", "...")).strip()
    t = SP_BEFORE_RE.sub("", t)
    t = SP_AFTER_RE.sub("", t)
    t = SP_PERIOD_RE.sub(".", t)
    t = SPLIT_HYPHEN_RE.sub("-", t)
    if " [" in t:
        t = BRACKET_WORD_RE.sub(r"\1", t)
    t = EMPTY_BRACKETS_RE.sub("[ ]", t)
    t = VOL_COMMA_RE.sub(r"\1 ", t)
    if "Federal Rule" in t:
        t = RULE_WORDS_SENT_RE.sub(lambda m: m.group(1) + RULE_WORDS[WS_RE.sub(" ", m.group(2))] + " " + m.group(3), t)
    if "R." in t:
        if "FED" in t:
            t = CAPS_RULE_SUB_RE.sub(lambda m: m.group(1) + "(" + m.group(2).lower() + ")", t)
        for rx, form in RULE_FORMS:
            t = rx.sub(form, t)
        t = RULE_NUM_SPACE_RE.sub("", t)
    if ".." in t or ". ." in t:
        t = ELLIPSIS_RE.sub(lambda m: _ellipsis(m, t), t)
    return t


def _ellipsis(m, t):
    """An ellipsis in rule 5.3's form: " . . . " inside a sentence, ". . . ." (or " . . . .") at a sentence's end, without
    a space beside an opening or closing quotation mark, bracket, or punctuation."""
    run = m.group(0)
    four = run.count(".") == 4
    before = t[m.start() - 1] if m.start() else ""
    after = t[m.end()] if m.end() < len(t) else ""
    lead = "" if (not m.start() or before in ELLIPSIS_OPEN or (four and not m.group(1))) else " "
    trail = "" if (m.end() >= len(t) or after in ELLIPSIS_CLOSE) else " "
    return lead + (". . . ." if four else ". . .") + trail


def page_text(text):
    """An opinion's text with the CM/ECF page stamps and page numbers taken out, whitespace collapsed."""
    return clean(STAMP_RE.sub(" ", text or ""))


def fix_name(raw):
    """A case name with the PDF's spacing repaired: "Potomac Elec. Powe r Co." -> "Potomac Elec. Power Co.",
    "U. S. Dist. Ct." -> "U.S. Dist. Ct.", "AmedisysInc." -> "Amedisys Inc."."""
    s = WS_RE.sub(" ", raw or "").strip()
    s = SP_BEFORE_RE.sub("", s)
    s = SP_PERIOD_RE.sub(".", s)
    s = SPLIT_HYPHEN_RE.sub("-", s)
    s = re.sub(r"(?<=[a-z])- (?=[A-Z])|(?<=[a-z]) -(?=[A-Z])", "-", s)
    s = re.sub(r"(?<=[A-Za-z])–(?=[A-Za-z])", "-", s)                  # "Nation–Wide Check Corp." (a PDF's dash)
    s = re.sub(r"^In (?:re|Re|RE):?\s", "In re ", s)
    s = re.sub(r"(?<=[A-Za-z]) (?=[’'][a-z]{1,4}\b)", "", s)
    s = re.sub(r"(?<=[A-Za-z.][’']) (?=(?:[a-z]|rs)\b)", "", s)        # "Dep’ t of Hous.", "Sheriff’ s Off.", "Am.’ s"
    s = re.sub(r"\bex\.\s(?=rel\.?\s)", "ex ", s)                        # "U.S. ex. rel. Willard"
    s = re.sub(r"\b([A-Z][A-Za-z]{4,}) ([a-z]{2,3})(?=\s[A-Z])", lambda m: m.group(0) if m.group(2) in _NOT_FRAG else m.group(1) + m.group(2), s)
    s = re.sub(r"(?<=[A-Za-z]{2}) (?=(?!vs\b)[bcdfghjklmnpqrstvwxz]{2,3}(?:[\s,.]|$))", "", s)
    s = re.sub(r"(?<![\w.&’'])([B-HJ-Z]) (?=[a-z]{2,}[A-Za-z]*)(?!(?:of|and|the|in|on|for|to|at|by|de|la|ex|rel)\b)", r"\1", s)
    s = re.sub(r"(?<=[A-Za-z]{2}) (?=[bcdfghjklmnopqrstuwxyz](?:[\s,.]|$))", "", s)
    s = re.sub(r"(?<![\w.])([A-Z])\. (?=[A-Z]\.(?:\s|,|$))", r"\1.", s)
    s = re.sub(r"(?<![\w.])([A-Z])\. (?=[A-Z]\.(?:\s|,|$))", r"\1.", s)
    s = re.sub(r"(?<=[a-z]{2})(Inc|Corp|Ltd|LLC)\.", r" \1.", s)
    s = re.sub(r",(?=[A-Z])", ", ", s)
    s = re.sub(r"^\d{1,3}(?=[A-Z][a-z]{2,}\s)", "", s)       # a footnote number run into the name: "15State v. Henry"
    if " v. " not in s and " V. " in s:
        s = _CAP_V_RE.sub(_cap_v, s, count=1)                  # "Marucci Sports, L.L.C. V. Nat’l Collegiate Athletic Ass’n"
    s = _DESIG_DOT_RE.sub(r"\1.", s)                           # "S. Snow Mfg. Co, Inc.", "Makor Issues & Rts., Ltd"
    s = re.sub(r",\s(?=v\.\s)", " ", s)                       # "Abb, Inc., v. Reed City Power Line Supply Co."
    return s.strip(" ,;:\"'“”‘’")


_CAP_V_RE = re.compile(r"(\S{1,40}) V\. (?=[A-Z0-9])")
# A business designation the judge wrote without its period: before a comma, at the end, or before "v.".
_DESIG_DOT_RE = re.compile(r"(?<![\w.’'&-])(Co|Corp|Inc|Ltd|Bros)(?=,|$|\sv\.\s)")


def _cap_v(m):
    """' V. ' between two parties, not a middle initial ('Robert V. Smith')."""
    left = m.group(1).strip(",")
    if len(left.rstrip(".")) <= 1 or left.lower() in GIVEN:
        return m.group(0)
    return m.group(1) + " v. "


def norm_pin(p):
    """'599– 600' -> '599–600'; '555-556' -> '555–56'; '* 3 -*4' -> '*3–4'; '678 &n.3' -> '678 & n.3'; '804-5' ->
    '804–05' (rule 3.2(a) keeps the last two digits of a range's end; NJB r12b1, diversity option)."""
    if not p:
        return ""
    p = WS_RE.sub(" ", p).strip(" ,")
    p = re.sub(r"\*\s", "*", p)

    def rng(m):
        star, a, b = m.group(1), m.group(2), m.group(3)
        if len(b) == len(a) and len(a) > 2:
            k = 0
            while k < len(a) - 2 and a[k] == b[k]:
                k += 1
            b = b[k:]
        elif len(b) == 1 and len(a) >= 2 and not star and int(a[:-1] + b) > int(a):
            b = (a[:-1] + b)[-2:]
        return f"{star}{a}–{b}"
    p = RANGE_RE.sub(rng, p)
    p = re.sub(r"\s?&\s?(nn?\.)", r" & \1", p)
    p = re.sub(r"(?<=\d)\s?(nn?\.)\s?(?=\d)", r" \1", p)
    p = re.sub(r"(nn?\.)\s(?=\d)", r"\1", p)
    return p


def pin_num(pin):
    m = PIN_NUM_RE.search(pin or "")
    return int(m.group()) if m else None


def words(s):
    return WORD_RE.findall((s or "").lower().replace("’", "").replace("'", ""))


def _stem(w):
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ys") and len(w) > 3:
        return w[:-1]
    if w.endswith("s") and len(w) > 3:
        return w[:-1]
    return w


def _sub(a, b):
    """a is b abbreviated: same first letter and a's letters in order in b ('cmty' in 'community')."""
    if not a or not b or a[0] != b[0]:
        return False
    i = 0
    for ch in b:
        if i < len(a) and ch == a[i]:
            i += 1
    return i == len(a)


def _word_match(a, b):
    """Two words of case names are the same word, allowing for abbreviation ('cmty' and 'community')."""
    if a == b:
        return True
    if len(a) < 3 or len(b) < 3:
        return False
    return b.startswith(a) or a.startswith(b) or _sub(b, a) or _sub(a, b)


def _distinct(name):
    return [_stem(w) for w in words(name) if w not in STOP_NAME_WORDS and not w.isdigit() and len(w) > 1]


def name_score(short, full):
    """How many distinctive words of the short name appear in the full name (allowing for abbreviations)."""
    fw = _distinct(full)
    return sum(1 for a in _distinct(short) if any(_word_match(a, b) for b in fw))


def name_match(short, full):
    """A distinctive word of the short name appears in the full name, allowing for abbreviations."""
    return name_score(short, full) > 0


# ------------------------------------------------------------------------------------------------ name back-scan

_TK_APOS = re.compile(r"[’'][a-z]{1,4}")      # "Sec ’y", "P ’ship"
_TK_FRAG = re.compile(r"(?!vs$)[bcdfghjklmnpqrstvwxz]{2,3}")
_TK_CAP1 = re.compile(r"[B-HJ-Z]")
_TK_N = frozenset(("N’", "N'", "n’", "n'"))
_TK_FRAG2 = re.compile(r"[a-z]{2,3}")
_NOT_FRAG = set("""of the and for de del la le du des von van der da di dos das et al ex rel on at in by as to an or per sub nom re
vs via one two six ten new old big oil gas sea bay air inn car law tax art all any its his her our who not but nor yet""".split())
_TK_LOWER = re.compile(r"[a-z]{2,}")
_TK_PAREN = re.compile(r"\([A-Z][\w.&'’-]{0,20}\)")
_TK_PUNCT = re.compile(r"[();:“”\"\[\]]")
_TK_SLASH = re.compile(r"\A[A-Z][\w'’-]*/[A-Z]")
_TK_GLUED = re.compile(r"[A-Z][a-z]{2,}(?:Inc|Corp|Ltd|LLC)")
_IN_BEFORE_RE = re.compile(r"\sin\s(?:the\s)?$")


_ENTITY_WORDS = {"Limited", "Ltd.", "Inc.", "LLC", "L.L.C.", "Co.", "Corp.", "L.P.", "LLP", "L.L.P.", "N.A."}


def _court_in_name(w, right, left):
    """'Court' is part of a case name after a capitalized word ('Superior Court', 'Judicial Dist. Court', 'Jackson Court
    Condominiums', 'Arbor Court, Limited', 'Supreme Court of the State of La.'); not in 'the Louisiana Supreme Court,
    Housley v. Cerise'."""
    if not left[:1].isupper() or left.endswith((",", ";", ":")) or left in LEAD:
        return False
    if left.endswith(".") and left[:-1].lower() not in ABBR and len(left) > 5:
        return False
    if not right:
        return True               # the last word before the citation
    if w.endswith(","):
        return right.rstrip(",") in _ENTITY_WORDS
    return right in ("of", "for") or right[:1].isupper() and right.rstrip(",") not in LEAD


def _abbr_base(base):
    """An abbreviation the tables give, or its plural ('Devs.', 'Offs.')."""
    b = base.lower()
    return b in ABBR or len(b) <= 5 and b.endswith("s") and b[:-1] in ABBR


def _tok_kind(w, right, left="", loose=False, mid=False):
    """'ok' (part of a name), 'conn' (a connector inside a name), 'num', or 'stop'. loose: a lower-case word may sit
    inside the name (the second pass for in rem names, 'United States v. $229,590.00 in U.S. Currency'). mid: an
    abbreviation not in the tables, "And", and "in" between capitalized words may sit inside it (the pass for a name
    the first pass cut short, 'Manguno v. Prudential Prop. And Cas. Ins. Co.')."""
    w0 = w.rstrip(",")
    if not w0 or w.endswith(";"):
        return "stop"
    # An apostrophe split off by the PDF: "Vann v. Sec ’y, Dep’t of Corr.".
    if _TK_APOS.fullmatch(w0) and left[:1].isupper():
        return "ok"
    # Letters split off by the PDF: "Wal-Ma rt Stores", "S outhTrust Bank", "DynMcDerm ott Petroleum".
    if _TK_FRAG.fullmatch(w0) and left[:1].isupper() and left[-1:].isalpha():
        return "ok"
    if (_TK_FRAG2.fullmatch(w0) and w0 not in _NOT_FRAG and len(left) >= 5 and left[:1].isupper() and left.isalpha()
            and right[:1].isupper()):
        return "ok"
    # "Joseph on behalf of Estate of Joseph v. Bartlett".
    if w0 == "behalf" and left == "on" and right == "of":
        return "conn"
    if len(left) == 1 and _TK_CAP1.fullmatch(left) and _TK_LOWER.fullmatch(w0) and w0 not in CONNECT:
        return "ok"
    # "Luv N’ care, Ltd. v. Insta-Mix, Inc.": the lower-case word after "N’" belongs to the name (the name had stayed
    # in the sentence and the citation printed it again: "Luv N’ care, Luv N’ Care, Ltd. v. Insta-Mix, Inc.").
    if left in _TK_N and _TK_LOWER.fullmatch(w0) and w0 not in CONNECT:
        return "ok"
    if w0.startswith("(") and w0.endswith(")") and _TK_PAREN.fullmatch(w0):
        return "ok"
    if _TK_PUNCT.search(w0) and w0 not in ("re:", "Re:", "RE:"):
        return "stop"
    if w0 in ("&",):
        return "conn"
    # "Gober v. Terra + Corp. (In re Gober), 100 F.3d 1195": a plus sign between two capitalized words of a name.
    if w0 == "+" and w == "+" and left[:1].isupper() and left[-1:].isalpha() and right[:1].isupper():
        return "conn"
    if w0[0] in "-–" and len(w0) > 1 and w0[1].isalpha():
        return "ok"
    if w0[-1] in "’'":
        if w0[0].isupper() and "." not in w0:
            return "ok"
        core = w0[:-1]
        if core.endswith(".") and core[:1].isupper() and _tok_kind(core, right, left, loose, mid) == "ok":
            return "ok"           # "Indep. Coca-Cola Emps.’ Union of Lake Charles"
        return "stop"
    # A letter split off the end of a word by the PDF ("Potomac Elec. Powe r Co.", "Dep’ t of Hous.").
    if len(w0) == 1 and w0 in "bcdfghjklmnopqrstuwxyz" and left[:1].isupper() and (left[-1:].isalpha() or left[-1:] in "’'"):
        return "ok"
    if w0 == "ex." and right.rstrip(",") in ("rel.", "rel"):
        return "conn"             # "U.S. ex. rel. Willard v. Humana Health Plan of Tex., Inc."
    if w0.endswith("."):
        base = w0[:-1]
        if not base or w in LEAD or w0 in LEAD:
            return "stop"
        if base[0].islower():
            if w0 in CONNECT or base in ("e.g", "i.e"):
                return "conn" if w0 in CONNECT else "stop"
            if mid and base in ABBR and len(base) > 1 and right[:1].isupper():
                return "ok"           # "Crosby v. la. Health Serv. & Indemnity Co."
            if loose and base.isalpha():
                return "conn"
            return "stop"
        if base[0].isupper():
            if len(base) == 1 or "." in base or "'" in base or "’" in base:
                return "ok"
            if "/" in base and _TK_SLASH.fullmatch(base):          # "In re Cooper/T. Smith"
                return "ok"
            if _TK_GLUED.fullmatch(base):                          # "Smith v. AmedisysInc." (no space)
                return "ok"
            if base.isupper() and len(base) >= 2 and base not in ENTITY_CAPS:
                return "stop"
            if _abbr_base(base):
                return "ok"           # "Offs." (T6's "Off." for Officer, plural): "Bell v. State Prison Offs."
            # A whole word before a period ends a sentence: "... under the Federal Rules of Evidence. Gen. Elec. Co.
            # v. Joiner" (not an abbreviation the tables lack).
            if base[1:].islower() and not w.endswith(",") and (len(base) >= 8 or base in SENT_FINAL_SHORT or base in _SENT_FINAL_WORDS):
                return "stop"
            # An abbreviation not in the tables, inside a name: "Compaq Comput. Corp.", "Narcotics Intel. & ...".
            r0 = right.rstrip(",")
            if r0 in ("&", "v.", "of") or (r0.endswith(".") and _abbr_base(r0[:-1]) and r0[:1].isupper()):
                return "ok"           # "Urb. Devs., LLC v. City of Jackson"
            return "ok" if (loose or mid) and base.isalpha() else "stop"
        return "stop"
    if w0[0].islower():
        if w0 in ("a", "an") and left in ("for", "of") and right[:1].isupper():
            return "conn"             # "Steel Co. v. Citizens for a Better Env’t"
        if (w0 in NAME_INNER and left[:1].isupper() and right[:1].isupper() and left.rstrip(",") not in LEAD
                and right.rstrip(",") not in LEAD and not left.endswith((";", ":"))):
            return "conn"             # "Springboards to Educ., Inc.", "Freedom from Religion Found.", "Avis Rent a Car"
        if w0 in CONNECT:
            if w0 == "in" and not loose:
                if mid and left[:1].isupper() and (right[:1].isupper() or right == "the"):
                    return "conn"     # "Acad. of Allergy & Asthma in Primary Care v. ...", "Homelife in the Gardens"
                return "stop"
            return "conn"
        if w0[1:] != w0[1:].lower():
            return "ok"
        if loose and w0.isalpha():
            return "conn"
        return "stop"
    if w0[0].isupper():
        if w0 in LEAD or w in LEAD:
            if w0 == "In" and right.rstrip(":") in ("re", "Re", "RE"):
                return "ok"
            if w0 in ("Court", "Courts") and _court_in_name(w, right, left):
                return "ok"           # "Asahi Metal Indus. Co. v. Superior Court", "DM Arbor Court, Limited v. City of Houston"
            if mid and w0 in MID_LEADS and left[:1].isupper() and right[:1].isupper():
                return "conn"         # "Matherne v. Louisiana Through Dep’t of Child. & Fam. Servs."
            if w0 == "Of" and left[:1].isupper() and right[:1].isupper():
                return "conn"         # "City & Cnty. Of San Francisco v. Sheehan"
            if w0 == "For" and right.rstrip(",") in ("Use", "use", "the") and left.rstrip(",") in ("U.S.", "States", "America", "U.S.A."):
                return "conn"         # "U.S. For Use of M-CO Constr., Inc. v. Shipco Gen., Inc."
            if right in ("v.", "vs."):
                return "ok"           # the last word of a party: "Den Norske Stats Oljeselskap As v. HeereMac Vof"
            # "First Nat'l Bank", "Our Lady of the Lake Hosp.": a lead-in word that begins a party's name.
            if w0 in NAME_LEADS and not w.endswith(",") and right[:1].isupper() and right.rstrip(",") not in LEAD:
                return "ok"
            return "stop"
        return "ok"
    if w0[0].isdigit():
        if w0.isdigit():
            if left in ("v.", "vs.") and right[:1].isupper():
                return "ok"           # "Voelkel McWilliams Const., LLC v. 84 Lumber Co."
            if left.rstrip(",") in ("No.", "Nos.", "Loc.", "Local", "Lodge", "Dist.", "Number"):
                return "ok"           # "Chauffeurs, Teamsters & Helpers, Local No. 391 v. Terry"
            if (len(w0) <= 2 and left[:1].isupper() and left.isalpha() and left not in LEAD
                    and (right.rstrip(",") in _ENTITY_WORDS or right in ("v.", "vs.") or not right)):
                return "ok"           # "Pelican Renewables 2, LLC v. ...", "Sealed Appellant 1 v. Sealed Appellee 1"
            if len(w0) == 3 and right[:1].isupper() and right.rstrip(",") not in LEAD:
                return "num"          # "721 Bourbon, Inc. v. House of Auth, LLC" (kept only where a name may begin)
            return "num" if len(w0) >= 4 else "stop"
        return "ok"
    if w0[0] == "$":
        return "ok"
    return "stop"


ENTITY_START_RE = re.compile(r"(?:LLC|L\.L\.C\.|Inc\.|Co\.|Corp\.|Ltd\.|Limited|L\.P\.|LLP|L\.L\.P\.|N\.A\.|S\.A\.)[\s,]")
_IN_REM_RE = re.compile(r"\sv\.\s(?:\$|\d|One\s|Approximately\s)")


def _clean_start(t, lo, i):
    """A case name may begin at i: the unit or a sentence begins there, or a signal, ';' or '(' comes right before."""
    before = _left(t, lo, i)
    if not before or before.endswith((";", "(", ":")) or _sent_end(before):
        return True
    return bool(_signal_before(t, lo, i)[0])


def _left(t, lo, i, w=64):
    """t[lo:i] without its trailing spaces, cut to its last w characters (all the checks on it need), so that the
    work per citation does not grow with the length of the text before it."""
    while i > lo and t[i - 1].isspace():
        i -= 1
    return t[max(lo, i - w):i]


def _right(t, i, hi, w=64):
    """t[i:hi] without its leading spaces, cut to its first w characters."""
    while i < hi and t[i].isspace():
        i += 1
    return t[i:min(hi, i + w)]


def _sent_end(s):
    """s ends a sentence ('.', '?', '!', or one of them before up to three closing quotes or brackets)."""
    return bool(SENT_END_RE.search(s[-5:]))


def name_start(t, lo, j, loose=False, mid=False):
    """Where the case name that ends at j (exclusive) begins, not before lo; j when no name ends there."""
    a = max(lo, j - 240)
    toks = [(m.start(), m.group()) for m in TOKEN_RE.finditer(t, a, j)]
    if a > lo and toks and toks[0][0] == a and a > 0 and not t[a - 1].isspace():
        toks = toks[1:]
    kinds = []
    odd_end = False
    k = len(toks) - 1
    while k >= 0:
        s, w = toks[k]
        right = toks[k + 1][1] if k + 1 < len(toks) else ""
        left = toks[k - 1][1] if k > 0 else ""
        w0 = w.rstrip(",")
        if w0.endswith(")") and not w0.startswith("(") and "(" not in w0:
            # "Griffin v. BP Expl. & Prod. (In re Deepwater Horizon BELO Cases), No. 20-14544": a name in parentheses.
            k2 = k - 1
            while k2 >= 0 and k - k2 <= 10 and not toks[k2][1].startswith("("):
                k2 -= 1
            inner = " ".join(x[1] for x in toks[k2:k + 1]) if k2 >= 0 else ""
            if (k2 >= 0 and re.fullmatch(r"\((?:In\sre\s)?[A-Z][^()“”\";]{1,120}\),?", inner)
                    and inner.count("(") == 1 and inner.count(")") == 1
                    and not re.match(r"\((?:R\.\s?Docs?|Rec\.|Record|Docs?\.|ECF|Dkt)", inner)):
                for k3 in range(k, k2 - 1, -1):
                    kinds.append((toks[k3][0], toks[k3][1], "ok"))
                k = k2 - 1
                continue
        kind = _tok_kind(w, right, left, loose, mid)
        if (kind == "stop" and k == len(toks) - 1 and t[j:j + 1] == "," and _ABBR_END_RE.fullmatch(w)
                and left[:1].islower() and left in CONNECT):
            kind = "ok"               # "Chhim v. Univ. of Tex. at Aus., 836 F.3d 467": a period before the comma ends no sentence
        elif (kind == "stop" and k == len(toks) - 1 and t[j:j + 1] == "," and _ABBR_END_RE.fullmatch(w)
                and w not in LEAD and left[:1].isupper() and left.rstrip(",") not in LEAD and not left.endswith((";", ":"))):
            # an abbreviation the tables lack, last in the name: "In re Cobalt Int’l Energy, Inc. Sec. Lit., No.
            # H-14-3428", "Dubuque Barge & Fleeting Service, Inc., v. Plaquemines Parish Gov., No. 10-0516" (kept only
            # for a name of two parties or an "In re" name, below)
            kind, odd_end = "ok", True
        if kind == "stop":
            break
        kinds.append((s, w, kind))
        if len(kinds) > 30:
            return j
        k -= 1
    kinds.reverse()
    # A name begins with a capitalized word or a number after "re"; drop connectors and bare numbers in front of it.
    while kinds and (kinds[0][2] in ("conn", "num") or kinds[0][1].rstrip(",") in ("v.", "vs.", "v")
                     or (len(kinds[0][1]) == 1 and kinds[0][1].islower())):
        if (kinds[0][2] == "num" and len(kinds) > 1 and kinds[1][1][:1].isupper() and not kinds[0][1].endswith(",")
                and _clean_start(t, lo, kinds[0][0])):
            break                     # "3501 N. Causeway Assocs., LLC v. Certain Underwriters"
        kinds.pop(0)
    if not kinds:
        return j
    ns = kinds[0][0]
    if odd_end and not (" v. " in t[ns:j] or t.startswith(("In re ", "Ex parte "), ns)):
        return j
    if loose or mid:
        return ns
    has_v = " v. " in t[ns:j] or t.startswith(("In re ", "Ex parte "), ns)
    need = (not has_v or ENTITY_START_RE.match(t, ns, j) is not None
            or _IN_BEFORE_RE.search(t, max(lo, ns - 9), ns) is not None)
    ms = name_start(t, lo, j, mid=True) if need else ns
    if ms < ns:
        left = t[ms:ns]
        if not has_v and " v. " in t[ms:j]:
            # "John v. Deep E. Tex. Reg. Narcotics Trafficking Task Force": the first pass stopped at "Reg.".
            return ms
        if ENTITY_START_RE.match(t, ns, j):
            # "LLC v. 84 Lumber Co." cannot begin a name: "Voelkel McWilliams Const., LLC v. 84 Lumber Co.".
            return ms
        if (has_v and _IN_BEFORE_RE.search(left) and not left.startswith("The ")
                and not re.search(r"\b(?:Circuit|Court|Courts|Supreme|Judge|Justice|Congress|Legislature|Plaintiffs?|Defendants?)\b", left)
                and _clean_start(t, lo, ms)):
            return ms
    if not has_v:
        # An in rem name holds lower-case words after "v.": read it again allowing them.
        ls = name_start(t, lo, j, loose=True)
        if ls < ns and _IN_REM_RE.search(t, ls, j):
            return ls
    return ns


def norm_signal(raw):
    """'see, e.g.' -> 'See, e.g.,'; 'accord,' -> 'Accord'; 'Accord, e.g.,' stays; '' when raw is no signal."""
    r = WS_RE.sub(" ", raw or "").strip().lower().replace("e. g.", "e.g.").replace("e.g .", "e.g.")
    eg = "e.g." in r
    base = re.sub(r",?\s?e\.g\.\s?,?$", "", r).strip(" ,")
    if not base:
        return "E.g.," if eg else ""
    b = SIGNAL_BASE.get(base)
    if not b:
        return ""
    return b + (", e.g.," if eg else "")


def _signal_before(t, lo, i):
    """(signal, start) for a citation signal that ends right before i ('See, e.g., '), else ('', i)."""
    a = max(lo, i - 32)
    m = SIG_RE.search(t, a, i)
    if not m:
        return "", i
    sig = norm_signal(m.group("s"))
    if not sig:
        return "", i
    return sig, m.start()


# ------------------------------------------------------------------------------------------------ parentheticals

def court_date(content):
    """'5th Cir. July 14, 2026' -> ('5th Cir.', 'July 14, 2026', '2026'); '1986' -> ('', '', '1986'); None when the
    parenthetical does not name a court and date."""
    c = WS_RE.sub(" ", content or "").strip(" ,")
    if not c or len(c) > 80:
        return None
    c = SPLIT_YEAR_RE.sub(lambda m: "".join(g for g in m.groups() if g), c)
    m = YEAR_END_RE.search(c)
    month = day = None
    if m:
        year = m.group(1)
        rest = c[: m.start()].strip(" ,")
        md = MONTH_DAY_RE.search(rest)
        nd = None if md else NUM_TAIL_RE.search(rest)
        if md:
            month, day = _MONTH_OF[md.group(1)[:3].lower()], int(md.group(2))
            rest = rest[: md.start()].strip(" ,")
        elif nd and 1 <= int(nd.group(1)) <= 12 and 1 <= int(nd.group(2)) <= 31:
            month, day = int(nd.group(1)), int(nd.group(2))
            rest = rest[: nd.start()].strip(" ,")
    else:
        m = NUM_DATE_RE.search(c)
        if not m:
            return None
        month, day, y = int(m.group(1)), int(m.group(2)), m.group(3)
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return None
        year = y if len(y) == 4 else ("20" + y if int(y) < 50 else "19" + y)
        rest = c[: m.start()].strip(" ,")
    rest = DIST_COMMA_RE.sub(r"\1.D. ", re.sub(r"(?<=\.)(?=\d)", " ", rest))
    if len(rest) > 45:
        return None
    for w in rest.split():
        w0 = w.strip("[](),")
        if not w0:
            continue
        if w0[0].islower() and w0 not in ("of", "&", "and", "the", "for"):
            return None
    date = f"{MONTHS[month - 1]} {day}, {year}" if month and day and 1 <= month <= 12 else ""
    return rest, date, year


def paren_text(court, date, year, key):
    """The parenthetical as Bluebook gives it: court and year for a reporter, court and exact date for Westlaw."""
    if is_db(key):
        return (court + " " + (date or year)).strip()
    rep = split_key(key)[1]
    if rep in _SUPREME or court in ("U.S.", "S. Ct."):
        return year
    return (court + " " + year).strip()


def _balanced(t, i, end):
    """t[i] is '('; the index just past its closing ')' (within end), else -1."""
    depth = 0
    for m in PAREN_ANY_RE.finditer(t, i, min(end, i + 3000)):
        if m.group() == "(":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return m.end()
    return -1


# ------------------------------------------------------------------------------------------------ registries

_REG = {}        # key -> {"n": Counter, "short": Counter, "p": Counter, "d": Counter, "pp": Counter, "w": Counter;
#                 and from short_names(): "nt" Counter (opinion texts writing each name), "nc" {name: chambers writing it},
#                 "sv" Counter (texts using each short name), "sc" {short name: chambers}}
_ALIAS = {}      # parallel citation key -> main key ("129 S. Ct. 1937" -> "556 U.S. 662")
_SHORT = {}      # key -> short name, from short_names()
_CJ = None       # data/citations.json: {"auth": {key: (name, court, year)}, "vr": {(vol, rep): [(page, key)]}}


_CHAMBER = None   # while short_names() reads one opinion text: the chamber (the CM/ECF stamp's first initials), else None
_SEEN_NAMES = set()     # (key, name) pairs counted for the text being read
CHAMBER_RE = re.compile(r"Case \d:\d\d-[a-z]{2}-\d{3,5}-([A-Z]{2,5})")


def _note_name(key, r, name):
    """Count a full citation's name once per opinion text, with the chamber that wrote it (short_names() only)."""
    if _CHAMBER is None or (key, name) in _SEEN_NAMES:
        return
    _SEEN_NAMES.add((key, name))
    nt = r.get("nt")
    if nt is None:
        nt = r["nt"] = collections.Counter()
    nt[name] += 1
    if _CHAMBER:
        r.setdefault("nc", {}).setdefault(name, set()).add(_CHAMBER)


def reset():
    """Forget every authority seen (tests)."""
    global _CJ
    _REG.clear()
    _ALIAS.clear()
    _SHORT.clear()
    _CJ = None


def _reg(key):
    r = _REG.get(key)
    if r is None:
        r = _REG[key] = {"n": collections.Counter(), "short": collections.Counter(), "p": collections.Counter(), "d": collections.Counter(),
                         "pp": collections.Counter(), "w": collections.Counter()}
    return r


def canon_key(key):
    seen = 0
    while key in _ALIAS and seen < 4:
        key = _ALIAS[key]
        seen += 1
    return key


# Parentheticals on the weight of an authority (rule 10.6.1), printed with its full citation only, first among its
# parentheticals (rule 1.5(b)): the corpus's judges write them for a decision often enough to tell (Little v. Liquid Air
# Corp. is en banc and per curiam), and the drafts give them every time.
WEIGHT_TAILS = ("(en banc)", "(per curiam)", "(plurality opinion)")
WEIGHT_AFTER_RE = re.compile(r"\s?\(([Ee]n [Bb]anc|[Pp]er [Cc]uriam)\)(?:\s?\(([Ee]n [Bb]anc|[Pp]er [Cc]uriam)\))?")
WEIGHT_SPELL = {"(per curium)": "(per curiam)", "(per curaim)": "(per curiam)", "(per curiem)": "(per curiam)",
                "(en blanc)": "(en banc)", "(en bank)": "(en banc)"}
# Parentheticals on alterations and omissions, which go before "quoting" and "citing" ones (rule 1.5(b)).
ALTER_TAIL_RE = re.compile(r"\((?:(?:some|other|all)\s)?(?:alterations?|emphas[ie]s|footnotes?|citations?|internal|cleaned up|brackets?|ellips[ie]s|omissions?|"
                           r"punctuation|quotation marks)\b", re.I)
# A relation the reader keeps as text: "(quoting Fed. R. Civ. P. 8(a)(2))" quotes a rule, not a case.
REL_TAIL_RE = re.compile(r"\((?:quoting|citing|quoted\sin|cited\sin|cited\swith\sapproval\sin)\s", re.I)
# "(internal quotation marks omitted)" and its variants: after "(quoting ...)" and before "(citing ...)" (rule 1.5(b)).
# Round 6: an omission parenthetical that names quotation marks or quotations beside citations or alterations is one
# of them wherever the word stands ("(some internal citations and quotation marks omitted)", ILRL r12b6 2.1, had
# printed before "(quoting Iqbal ...)", and every copy the judge wrote puts it after).
_QUOTE_WORD = r"(?:quotations?(?:\smarks?)?|quotes?)"
INTERNAL_TAIL_RE = re.compile(r"\((?:(?:internal\s)?" + _QUOTE_WORD + r"\b|(?=[^()]*\bomitted\b)[^()]*\b" + _QUOTE_WORD + r"\b)", re.I)
# Rule 5.2: the phrase is "internal quotation marks omitted" ("(internal quotations omitted)", JTM r12b1).
INTERNAL_FORM_RE = re.compile(r"^\(internal\s(?:quotations?(?:\smarks?)?|quotes?)\somitted\)$", re.I)
# The same words in an omission parenthetical that names other things too: "(internal quotations and citations
# omitted)" is "(internal quotation marks and citations omitted)" (WBV r12b6 2.3). Only a word that "internal" governs:
# "(quotation and internal quotation marks omitted)" keeps its first word, the quotation's source.
INTERNAL_MIXED_RE = re.compile(r"^\([^()]*\binternal\b[^()]*\bomitted\b[^()]*\)$", re.I)
INTERNAL_WORD_RE = re.compile(r"\b" + _QUOTE_WORD + r"\b", re.I)


# A reporter's name inside a parenthetical kept as text, which the tokenizer does not set: "F. Supp 2d" and "F.Supp.2d"
# are "F. Supp. 2d" (round 6, WBV daubert, alternative section: "In re Vioxx, 401 F. Supp 2d at 573").
REPORTER_TEXT_RE = re.compile(r"(?<![A-Za-z.])F\. ?Supp\.? ?(2d|3d)(?![A-Za-z])")


def norm_reporters(text):
    """Text of a parenthetical with the Federal Supplement's later series in the Bluebook's spacing."""
    return REPORTER_TEXT_RE.sub(r"F. Supp. \1", text) if "Supp" in text else text


def norm_tail(tl):
    """A parenthetical in the Bluebook's words where the judge varies them: "(internal quotations omitted)" and
    "(internal quotes omitted)" are "(internal quotation marks omitted)", and "(internal quotations and citations
    omitted)" is "(internal quotation marks and citations omitted)"."""
    tl = norm_reporters(tl)
    if INTERNAL_FORM_RE.match(tl):
        return "(internal quotation marks omitted)"
    if INTERNAL_MIXED_RE.match(tl):
        at = re.search(r"\binternal\b", tl, re.I).end()
        return tl[:at] + INTERNAL_WORD_RE.sub("quotation marks", tl[at:])
    return tl


def _is_rel(x):
    return bool(isinstance(x, dict) and "rel" in x and not x.get("h") or isinstance(x, str) and REL_TAIL_RE.match(x))


def _rel_quotes(x):
    return (x["rel"] if isinstance(x, dict) else x[1:]).lower().startswith("quot")


def order_tails(rest):
    """A citation's parentheticals in the order of rule 1.5(b), for those that follow its weight parentheticals:
    alterations and omissions ((alteration in original), (emphasis added), (footnote omitted), (citations omitted),
    (citation modified)) before the first "quoting" or "citing" parenthetical; "(internal quotation marks omitted)"
    (and any omission parenthetical that names quotation marks or quotations, alone or with citations or alterations)
    after the last "quoting" parenthetical and before "citing" ones; the rest as written. Without a "quoting" or
    "citing" parenthetical the order is the judge's. Round 5: Judge Vitter writes "(quoting Little ...) (internal
    quotation marks omitted)" and the drafts had turned the two around (WBV r56 1.5, two WBV recon options)."""
    if not any(_is_rel(x) for x in rest):
        return rest
    inner = [x for x in rest if isinstance(x, str) and INTERNAL_TAIL_RE.match(x)]
    rest = [x for x in rest if not any(x is y for y in inner)]
    first = next(i for i, x in enumerate(rest) if _is_rel(x))
    late = [x for x in rest[first:] if isinstance(x, str) and ALTER_TAIL_RE.match(x)]
    if late:
        rest = rest[:first] + late + [x for x in rest[first:] if not any(x is y for y in late)]
    if inner:
        quoting = [i for i, x in enumerate(rest) if _is_rel(x) and _rel_quotes(x)]
        at = quoting[-1] + 1 if quoting else next(i for i, x in enumerate(rest) if _is_rel(x))
        rest = rest[:at] + inner + rest[at:]
    return rest


def weight_of(key):
    """The weight parentheticals the corpus gives an authority: "(en banc)" when its full citations carry it at least
    three times and in a tenth of them (or five times), "(per curiam)" at least three times and in 15 percent."""
    r = _REG.get(canon_key(key))
    w = r.get("w") if r else None
    if not w or not w[""]:
        return ()
    out = []
    eb, pc, n = w["en banc"], w["per curiam"], w[""]
    if eb >= 3 and (eb >= 0.1 * n or eb >= 5):
        out.append("(en banc)")
    if pc >= 3 and pc >= 0.15 * n:
        out.append("(per curiam)")
    return tuple(out)


# Pins the corpus repeats for a passage that is on another page: Twombly's "plausible on its face" is at 570 (547 is
# the syllabus, which is not part of the opinion). (key, pin written, pin of the passage, words of the passage).
# Iqbal's opinion begins at 666: 663 is the syllabus, and both passages stand at 678 ("A claim has facial plausibility
# when the plaintiff pleads factual content that allows the court to draw the reasonable inference that the defendant
# is liable for the misconduct alleged"; "the pleading standard Rule 8 announces does not require 'detailed factual
# allegations'"). Round 5: NJB r12b6 1.5 and a DJP r12b6 option, each as the judge's footnote has it.
PIN_FIXES = (("550 U.S. 544", "547", "570", re.compile(r"plausible\s+on\s+its\s+face", re.I)),
             ("556 U.S. 662", "663", "678", re.compile(r"reasonable\s+inference\s+that\s+the\s+defendant\s+is\s+liable"
                                                       r"|\[?d\]?etailed\s+factual\s+allegations", re.I)))


def _fix_pins(segs, text):
    """The page of the passage for a pin PIN_FIXES lists, when the unit quotes the passage; a pin list that holds both
    pages keeps the passage's."""
    for s in segs:
        if not isinstance(s, dict):
            continue
        for tl in s.get("tail") or []:
            if isinstance(tl, dict):
                _fix_pins(tl.get("c") or [], text)
                _fix_pins(tl.get("x") or [], text)
        if s.get("c") is None or not s.get("pin"):
            continue
        for key, bad, good, words in PIN_FIXES:
            if canon_key(s["c"]) != key:
                continue
            if s["pin"] == bad and words.search(text):
                s["pin"] = good
            elif "," in s["pin"]:
                # A list that already holds the page of the passage loses the syllabus page (round 6, SM r12b6 1.5:
                # "Iqbal, 556 U.S. at 663, 678 (citations omitted)").
                parts = [x.strip() for x in s["pin"].split(",")]
                if bad in parts and good in parts:
                    s["pin"] = ", ".join(x for x in parts if x != bad)


# pages of an authority that are a separate opinion (rule 10.6.1): the corpus cites Justice Brennan's dissent in Celotex
# (477 U.S. at 329-37) for the nonmovant's burden, most often without the parenthetical
SEPARATE_OPINIONS = {"477 U.S. 317": ((330, 336, "(Brennan, J., dissenting)"),)}


def _separate_opinion(s, tails):
    """The parenthetical naming the separate opinion a citation's pin falls in, unless one is written."""
    spans = SEPARATE_OPINIONS.get(canon_key(s["c"]))
    m = PIN_NUM_RE.search(s.get("pin") or "")
    if not spans or not m or any(isinstance(x, str) and re.search(r"dissent|concurr", x, re.I) for x in tails):
        return ""
    page = int(m.group(0))
    return next((label for lo, hi, label in spans if lo <= page <= hi), "")


def _weigh(segs):
    """Each case citation's parentheticals in the order of rule 1.5(b): its weight parentheticals first (those the
    judge wrote and those weight_of() gives it), then the order of order_tails(): alterations and omissions before
    "quoting" and "citing", "(internal quotation marks omitted)" between the two; the rest as written."""
    for s in segs:
        if not isinstance(s, dict):
            continue
        tails = s.get("tail")
        if tails:
            for tl in tails:
                if isinstance(tl, dict):
                    _weigh(tl.get("c") or [])
                    _weigh(tl.get("x") or [])
        if s.get("c") is None or "lit" in s or "rec" in s:
            continue
        # a misspelled weight parenthetical ("(per curium)") is the weight parenthetical
        tails = [WEIGHT_SPELL.get(x.lower(), x) if isinstance(x, str) else x for x in (tails or [])]
        have = {x.lower() for x in tails if isinstance(x, str) and x.lower() in WEIGHT_TAILS}
        want = [x for x in WEIGHT_TAILS if x in have or x in weight_of(s["c"])]
        sep = _separate_opinion(s, tails)
        if sep:
            want.append(sep)
        rest = order_tails([norm_tail(x) if isinstance(x, str) else x for x in tails
                            if not (isinstance(x, str) and x.lower() in WEIGHT_TAILS)])
        new = want + rest
        if new != (s.get("tail") or []):
            s["tail"] = new


PIN_SPAN_RE = re.compile(r"(\d{1,5})(?:–(\d{1,5}))?")


def _pin_span(pin):
    """(first page, last page) of a pin of one page or one range ('1949', '1949–50'); None for any other pin."""
    m = PIN_SPAN_RE.fullmatch(pin or "")
    if not m:
        return None
    a, b = m.group(1), m.group(2)
    if b is None:
        return int(a), int(a)
    if len(b) < len(a):
        b = a[:len(a) - len(b)] + b
    return (int(a), int(b)) if int(b) >= int(a) else None


def _learn_pins(main, main_pin, cites):
    """Pages that parallel citations give for the same passage ("556 U.S. 662, 678, 129 S. Ct. 1937, 1949"): each
    (key, pin) of cites against main's pin, kept in main's registry as (key, page, main page) counts."""
    ms = _pin_span(main_pin)
    if not ms:
        return
    pp = None
    for k, kp in cites:
        ks = _pin_span(kp)
        if k == main or not ks:
            continue
        if pp is None:
            pp = _reg(main).setdefault("pp", collections.Counter())
        pp[(k, ks[0], ms[0])] += 1
        if ks[1] != ks[0]:
            # The range's last page: the main range's last page, or the main's one page.
            pp[(k, ks[1], ms[1])] += 1


def _convert_pin(written, pin):
    """A pin to the reporter of key written ("129 S. Ct. 1937", "1949") in the pages of its canonical key's reporter
    ("678"), from the pages the corpus's parallel citations pair; None when a page has no pair (or the pin is not one
    page or one range)."""
    main = canon_key(written)
    span = _pin_span(pin)
    r = _REG.get(main)
    pp = r.get("pp") if r else None
    if main == written or not span or not pp:
        return None
    votes = collections.defaultdict(collections.Counter)
    for (k, a, b), n in pp.items():
        if k == written and a in span:
            votes[a][b] += n
    out = []
    for page in span:
        c = votes.get(page)
        if not c:
            return None
        top = max(c.values())
        out.append(min(b for b, n in c.items() if n == top))
    if out[1] < out[0]:
        return None
    return str(out[0]) if out[0] == out[1] else norm_pin(f"{out[0]}-{out[1]}")


def _parallel(written, pin):
    """(key, pin) for a citation the judge wrote to key written: its canonical key with the pin in that key's pages, or
    written itself, kept in the reporter and pin the judge wrote, when the pin has no paired page."""
    main = canon_key(written)
    if main == written or not pin:
        return main, pin
    if split_key(written)[:2] == split_key(main)[:2]:
        return main, pin     # a first page the judge mistyped (_typo_aliases()): the pin is in the same reporter's pages
    conv = _convert_pin(written, pin)
    return (main, conv) if conv else (written, pin)


def load_citations(path=CITATIONS):
    """data/citations.json's authorities, the fallback for a short form whose full citation is not in its opinion."""
    global _CJ
    if _CJ is not None:
        return _CJ
    auth, vr = {}, collections.defaultdict(list)
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        for row in d.get("auth", []):
            key = row[0]
            auth[key] = (row[1] or "", row[2] or "", row[3] or "")
            if not is_db(key):
                vol, rep, page = split_key(key)
                if page.isdigit():
                    vr[(vol, rep)].append((int(page), key))
    except (OSError, ValueError):
        pass
    for v in vr.values():
        v.sort()
    _CJ = {"auth": auth, "vr": dict(vr)}
    return _CJ


def set_citations(rows):
    """Use these [key, name, court, year] rows as the fallback in place of data/citations.json (tests)."""
    global _CJ
    _CJ = None
    auth, vr = {}, collections.defaultdict(list)
    for row in rows:
        auth[row[0]] = (row[1], row[2], row[3])
        if not is_db(row[0]):
            vol, rep, page = split_key(row[0])
            vr[(vol, rep)].append((int(page), row[0]))
    for v in vr.values():
        v.sort()
    _CJ = {"auth": auth, "vr": dict(vr)}


# ------------------------------------------------------------------------------------------------ Table

class Table:
    """The full citations in one opinion, so that its short forms, supra, and Id. resolve."""

    def __init__(self):
        self.info = {}                                   # key -> {"names": Counter}
        self.vr = collections.defaultdict(list)          # (vol, rep) -> [(page, key)]
        self.alias = {}
        self.shorts = []                                 # (short name, key), filled when learn=True
        self.text = ""
        self._short_index = None
        self.pins = {}       # key -> pin of its latest citation in the units tokenized so far (an Id. without a pin keeps it)
        self.cs = {}         # key -> the key that citation's segment cites (a parallel reporter's key: its main key or itself)

    @classmethod
    def from_text(cls, text, learn=False):
        tb = cls()
        t = page_text(text)
        tb.text = t
        pending = []
        for m in SCAN_RE.finditer(t):
            if m.group("vol"):
                if m.group("at"):
                    if learn:
                        pending.append(m)
                    continue
                _full_reporter(t, m, 0, len(t), tb, register=True)
            else:
                _db_cite(t, m, 0, len(t), tb, register=True, learn=learn)
        for m in pending:
            vol, rep = m.group("vol"), canon_reporter(m.group("rep"))
            pm = PIN_AT_RE.match(t, m.end())
            pin = norm_pin(pm.group(1)) if pm else ""
            name, _ = _name_before(t, 0, m.start())
            if name and " v. " not in name:
                key = tb.lookup_short(name, vol, rep, pin, fallback=False)
                if key:
                    tb.shorts.append((name, key))
        return tb

    def add(self, key, name="", aliases=(), short=""):
        info = self.info.get(key)
        if info is None:
            info = self.info[key] = {"names": collections.Counter()}
            if not is_db(key):
                vol, rep, page = split_key(key)
                self.vr[(vol, rep)].append((int(page), key))
        if name:
            info["names"][name] += 1
        if short:
            info["names"][short] += 1
        for al in aliases:
            if al != key and al not in self.alias:
                self.alias[al] = key
                vol, rep, page = split_key(al)
                self.vr[(vol, rep)].append((int(page), key))

    def lookup_short(self, name, vol, rep, pin, fallback=True):
        """The authority a short form 'Iqbal, 556 U.S. at 678' cites: the opinion's own full citation in that volume
        whose first page is the nearest at or below the pin (preferring one whose name matches), else a row of
        data/citations.json the same way (its name must match). None when nothing fits."""
        return self.lookup_short_w(name, vol, rep, pin, fallback)[0]

    def lookup_short_w(self, name, vol, rep, pin, fallback=True):
        """(authority, written) for a short form: lookup_short()'s key, and the key of the citation in the reporter the
        short form names ('Iqbal, 129 S. Ct. at 1949': '556 U.S. 662', '129 S. Ct. 1937'). (None, None) when nothing
        fits."""
        rep = canon_reporter(rep)
        pn = pin_num(pin)
        span = _SPAN.get(rep, _SPAN_DEFAULT)
        cands = sorted(set(self.vr.get((vol, rep), [])))
        key = _pick(cands, name, pn, span, lambda k: self.info[k]["names"] if k in self.info else (), strict=False)
        if key:
            return canon_key(self.alias.get(key, key)), _written(cands, key, vol, rep, pn, span)
        if not fallback:
            return None, None
        cj = load_citations()
        cands = cj["vr"].get((vol, rep), [])
        key = _pick(cands, name, pn, span, lambda k: [cj["auth"][k][0]] if k in cj["auth"] else (), strict=True)
        return (canon_key(key), key) if key else (None, None)

    def lookup_typo(self, name, vol, rep, pn):
        """The authority another short form in this opinion gives the same name and reporter, when this one's volume
        is a typo ('Gobert, 436 F.3d at 346' beside 'Gobert, 463 F.3d at 346')."""
        if self._short_index is None:
            idx = collections.defaultdict(set)
            t = self.text
            for m in SCAN_RE.finditer(t):
                if not (m.group("vol") and m.group("at")):
                    continue
                pm = PIN_AT_RE.match(t, m.end())
                nm, _ = _name_before(t, 0, m.start())
                if not nm or " v. " in nm:
                    continue
                key = self.lookup_short(nm, m.group("vol"), m.group("rep"), norm_pin(pm.group(1)) if pm else "")
                if key:
                    idx[(nm.lower(), canon_reporter(m.group("rep")))].add(key)
            self._short_index = idx
        keys = [k for k in self._short_index.get((name.lower(), rep), ()) if split_key(k)[0] != vol]
        if len(keys) != 1:
            return None
        first = split_key(keys[0])[2]
        if pn is not None and first.isdigit() and not (int(first) <= pn <= int(first) + _SPAN.get(rep, _SPAN_DEFAULT)):
            return None
        return keys[0]

    def lookup_name(self, name, rep=None, pn=None):
        """The full citation in this opinion whose name best matches (for supra, and for a short form whose volume is
        a typo); None when none matches or two match equally well."""
        hits = []
        for key, info in self.info.items():
            if rep and (is_db(key) or split_key(key)[1] != rep):
                continue
            score = max((name_score(name, n) for n in info["names"]), default=0)
            if not score:
                continue
            if pn is not None and not is_db(key):
                first = int(split_key(key)[2])
                if not (first <= pn <= first + _SPAN.get(split_key(key)[1], _SPAN_DEFAULT)):
                    continue
            hits.append((score, key))
        if not hits:
            return None
        hits.sort(reverse=True)
        if len(hits) > 1 and hits[1][0] == hits[0][0]:
            return None
        return hits[0][1]


def series(rep):
    """A reporter's series name: 'F.3d' -> 'F.', 'F. Supp. 2d' -> 'F. Supp.', 'So. 3d' -> 'So.'."""
    return re.sub(r"\s?(?:2d|3d|4th)$", "", rep).strip() or rep


def _lookup_series(self, name, vol, rep, pn):
    """A full citation in this opinion of the same volume in another series of the reporter whose name matches and
    whose pages hold the pin (a short form 'Piotrowski, 237 F.2d at 579' for 237 F.3d 567)."""
    fam = series(rep)
    hits = []
    for key, info in self.info.items():
        if is_db(key):
            continue
        v, r, page = split_key(key)
        if v != vol or r == rep or series(r) != fam or not page.isdigit():
            continue
        if pn is not None and not (int(page) <= pn <= int(page) + _SPAN.get(r, _SPAN_DEFAULT)):
            continue
        if any(name_match(name, n) for n in info["names"]):
            hits.append(key)
    return hits[0] if len(hits) == 1 else None


Table.lookup_series = _lookup_series


def _written(cands, key, vol, rep, pn, span):
    """The key in reporter (vol, rep) of the candidate _pick() chose: the first page at or below the pin nearest it."""
    pages = sorted(p for p, k in cands if k == key and (pn is None or p <= pn <= p + span))
    return f"{vol} {rep} {pages[-1]}" if pages else key


def _pick(cands, name, pn, span, names_of, strict):
    if not cands:
        return None
    if pn is None:
        pool = [k for _, k in cands]
        if name:
            good = [k for k in pool if any(name_match(name, n) for n in names_of(k))]
            if len(good) == 1:
                return good[0]
        return pool[0] if len(set(pool)) == 1 and not strict else None
    below = [(p, k) for p, k in cands if p <= pn <= p + span]
    if not below:
        return None
    below.sort(reverse=True)
    if name:
        for p, k in below:
            if any(name_match(name, n) for n in names_of(k)):
                return k
        if strict:
            return None
        # The nearest at or below the pin, unless its name plainly differs from the short name.
        p, k = below[0]
        nms = list(names_of(k))
        if nms and not any(name_match(name, n) for n in nms) and len(below) > 1:
            return None
        return k
    return below[0][1]


# ------------------------------------------------------------------------------------------------ the parser

# The end of a party that is a company, where a ruling leaves out the comma between the name and the volume:
# "See Thomas v. Capital Sec. Serv., Inc. 836 F.2d 866, 879 (5th Cir. 1988)".
_ENTITY_END_RE = re.compile(r"(?:\sInc|\sCo|\sCorp|\sLtd|\sL\.L\.C|\sL\.P|\sL\.L\.P|\sN\.A|\sS\.A)\.$")


def _name_before(t, lo, i):
    """(name, start) for a case name followed by ', ' that ends right before index i; ('', i) when none. A name of two
    parties that ends in a company's designation counts without the comma (_ENTITY_END_RE): the name had stayed in the
    sentence and the citation printed it again ("Batson v. Neal Spelce Assocs., Inc. Batson v. Neal Spelce Assocs.,
    Inc., 765 F.2d 511")."""
    j = i
    while j > lo and t[j - 1] == " ":
        j -= 1
    if j < i and j > lo and t[j - 1] == "." and _ENTITY_END_RE.search(t, max(lo, j - 8), j):
        name, ns = _name_ending(t, lo, j)
        if name and " v. " in name:
            return name, ns
        return "", i
    if j <= lo or t[j - 1] != ",":
        return "", i
    name, ns = _name_ending(t, lo, j - 1)
    return (name, ns) if name else ("", i)


def _name_ending(t, lo, j):
    """(name, start) for a case name that ends at index j (the comma after it); ('', j) when none."""
    while j > lo and t[j - 1] == " ":
        j -= 1
    ns = name_start(t, lo, j)
    if ns >= j:
        return "", j
    ap = APPOSITIVE_RE.match(t, ns, j)
    if ap and " v. " not in t[ns:ap.end()] and " v. " in t[ap.end():j]:
        ns = ap.end()             # "the Supreme Court of Louisiana, Smith v. Jones": the court named before the case
    return fix_name(t[ns:j]), ns


def _pd_before(t, lo, i):
    """A Louisiana public-domain citation before a So. citation: ('2005-1497 (La. App. 1 Cir. 6/9/06)', start) or None."""
    j = i
    while j > lo and t[j - 1] == " ":
        j -= 1
    if j <= lo or t[j - 1] not in ",;":
        return None
    j -= 1
    while j > lo and t[j - 1] == " ":
        j -= 1
    if j <= lo or t[j - 1] != ")":
        return None
    k = t.rfind("(", max(lo, j - 60), j)
    if k < 0:
        return None
    court = t[k + 1: j - 1]
    if not PD_COURT_RE.fullmatch(court.strip()):
        return None
    m = PD_NUM_RE.search(t, max(lo, k - 40), k)
    if not m:
        return None
    num = re.sub(r"\s", "", m.group(1))
    return f"{num} ({WS_RE.sub(' ', court.strip())})", m.start()


_CW_RE = re.compile(r"\s(?:[cC]/[wW]\.?|consolidated\swith)\s")
_DOCKET_JUNK_RE = re.compile(r"[()“”\";]|\sv\.\s|\bWL\b|LEXIS|\sat\s\*")


def _docket_before(t, lo, i):
    """('No. 25-40200', start of the ', No.') for the docket number between a case name and a Westlaw citation."""
    j = i
    while j > lo and t[j - 1] == " ":
        j -= 1
    if j > lo and t[j - 1] != ",":
        # "Art Midwest, Inc. v. Clapper, No. 14-10973 2004 WL 743713": the comma after the number left out.
        m = DOCKET_NO_COMMA_RE.search(t, max(lo, j - 40), j)
        return (_norm_docket(m.group(1)), m.start()) if m else None
    if j <= lo:
        return None
    j -= 1
    a = max(lo, j - 200)
    last = None
    for m in DOCKET_KW_RE.finditer(t, a, j):
        last = m
    if last:
        d = t[last.start() + 1: j].strip()
        cw = _CW_RE.search(d)
        if cw and re.search(r"\d", d[:cw.start()]) and len(d) <= 240:
            d = d[:cw.start()].strip(" ,")        # "Civ. A. No. 13-0366 c/w 13-0550, 13-5137, 14-1714": the lead case's
        # Not a docket number: the words from one of an earlier citation to this one ("No. CV 21-1109, 2022 WL
        # 898750, at *5 (E.D. La. Mar. 28, 2022) (quoting Bilyeu v. Johanson Berenson LLP").
        if re.search(r"\d", d) and len(d) <= 60 and not _DOCKET_JUNK_RE.search(d):
            return _norm_docket(d), last.start()
    m = CW_BARE_RE.search(t, a, j)
    if m:
        return _norm_docket(m.group(1)), m.start()
    m = DOCKET_BARE_RE.search(t, a, j)
    if m and not _DOCKET_JUNK_RE.search(t, m.end(), j):
        return _norm_docket(m.group(1)), m.start()
    return None


def _norm_docket(d):
    d = WS_RE.sub(" ", d).strip(" ,")
    d = re.sub(r"(?<=\d)\s?[-\u2013]\s?(?=\w)", "-", d)        # a docket number takes a hyphen (rule 10.8.1)
    d = re.sub(r"(?<=[A-Za-z])\s?[-\u2013]\s?(?=\d)", "-", d)
    d = re.sub(r"^NOS?\.", lambda m: m.group(0).title(), d)
    return d


def _pins_full(t, pos, end, first=None, span=_SPAN_DEFAULT):
    """Pins after a full reporter citation's first page, then its parallel citations: (pin, aliases, pos)."""
    pins, aliases = [], []
    while True:
        m = PIN_NEXT_RE.match(t, pos, end)
        if not m:
            break
        if REP_AHEAD_RE.match(t, m.end(1), end) or DB_AHEAD_RE.match(t, m.end(1), end):
            break
        pins.append(m.group(1))
        pos = m.end()
        sp = SPLIT_PIN_RE.match(t, pos, end)
        if sp and first is not None and m.group(1).isdigit():
            joined = int(m.group(1) + sp.group(1))
            if first <= joined <= first + span:
                pins[-1] = m.group(1) + sp.group(1)
                pos = sp.end()
    pin = norm_pin(", ".join(pins))
    while True:
        m = PARALLEL_RE.match(t, pos, end)
        if m:
            aliases.append((m.group(1), canon_reporter(m.group(2)), m.group(3)))
            pos = m.end()
            while True:
                pm = PIN_NEXT_RE.match(t, pos, end)
                if not pm or REP_AHEAD_RE.match(t, pm.end(1), end) or DB_AHEAD_RE.match(t, pm.end(1), end):
                    break
                aliases[-1] = aliases[-1] + (pm.group(1),)
                pos = pm.end()
            continue
        m = PARALLEL_DB_RE.match(t, pos, end)
        if m:
            pos = m.end()
            pm = DB_PIN_RE.match(t, pos, end)
            if pm:
                pos = pm.end()
            continue
        break
    return pin, aliases, pos


def _pins_short(t, pos, end):
    """Pins after a short form's "at", then any parallel short citations, which are dropped: (pin, pos)."""
    m = PIN1_RE.match(t, pos, end)
    if not m:
        return "", pos
    pins = [m.group(1)]
    pos = m.end()
    while True:
        n = PIN_NEXT_RE.match(t, pos, end)
        if not n or REP_AHEAD_RE.match(t, n.end(1), end) or DB_AHEAD_RE.match(t, n.end(1), end):
            break
        pins.append(n.group(1))
        pos = n.end()
    while True:
        q = PARALLEL_SHORT_RE.match(t, pos, end)
        if not q:
            break
        pos = q.end()
    return norm_pin(", ".join(pins)), pos


def _id_pin(t, pos, end):
    """(pin as written, position after it) for the pin after an Id. or a supra ("at 592"); ("", pos) when none. A
    parallel citation after the pin is dropped, as after a short form: "Id. at 592, 113 S.Ct. 2786" (the list had read
    "592, 113" and left "S.Ct. 2786" in the sentence)."""
    pm = ID_PIN_RE.match(t, pos, end)
    if not pm:
        return "", pos
    raw, e = pm.group(1), pm.end()
    if "," in raw and REP_AHEAD_RE.match(t, e, end):
        k = raw.rfind(",")
        cut = pm.start(1) + k
        while cut > pm.start(1) and t[cut - 1].isspace():
            cut -= 1
        q = PARALLEL_SHORT_RE.match(t, cut, end)
        if q:
            raw, e = raw[:k].rstrip(), q.end()
            while True:
                q = PARALLEL_SHORT_RE.match(t, e, end)
                if not q:
                    break
                e = q.end()
    return raw, e


# A court and date the source never closed, last in its footnote: "2020 WL 759567 * 22 (E.D. La. Feb. 14, 2020."
_UNCLOSED_COURT_RE = re.compile(r"\s?(?:,\s?)?\(([^()]{1,60}?(?:1[789]|20)\d\d)(?=\s?[.;]?\s*$)")


def _court_paren(t, pos, end):
    m = PAREN_RE.match(t, pos, end)
    if not m:
        # (read as the citation's court and date: it had become a parenthetical of its own after the court and date
        # of the authority's record, "(E.D. La. Feb. 14, 2020) (E.D. La. Feb. 14, 2020)")
        u = _UNCLOSED_COURT_RE.match(t, pos, end)
        cd = court_date(u.group(1)) if u else None
        if cd is not None and cd[0]:
            return cd, u.end()
        return None, pos
    cd = court_date(m.group(1))
    if cd is None:
        return None, pos
    return cd, m.end()


def _full_reporter(t, m, lo, end, tb, register=False, st=None):
    """A full reporter citation at core match m. Returns (segment, start, end)."""
    vol, rep, page = m.group("vol"), canon_reporter(m.group("rep")), m.group("page")
    key = f"{vol} {rep} {page}"
    pd = _pd_before(t, lo, m.start()) if rep.startswith("So.") or rep == "La." else None
    if pd:
        d, name_end = pd
        name, ns = _name_ending(t, lo, name_end)
        if not name:
            ns = name_end
    else:
        d = ""
        lp = LA_DOCKET_RE.search(t, max(lo, m.start() - 24), m.start()) if (rep.startswith("So.") or rep == "La.") else None
        if lp:
            d = re.sub(r"\s", "", lp.group(1))
            name, ns = _name_before(t, lo, lp.start() + 1)
        else:
            name, ns = _name_before(t, lo, m.start())
        if not name:
            ns = lp.start() if lp else m.start()
    span = _SPAN.get(rep, _SPAN_DEFAULT)
    bare = BARE_AT_RE.match(t, m.end(), end)
    pn = pin_num(bare.group(1)) if bare else None
    if bare and pn is not None and int(page) <= pn <= int(page) + span:
        pin, aliases, pos = _pins_full(t, bare.end(), end, int(page), span)
        pin = norm_pin(bare.group(1) + (", " + pin if pin else ""))
    else:
        bare = None
        pin, aliases, pos = _pins_full(t, m.end(), end, int(page), span)
    cd, pos = _court_paren(t, pos, end)
    keys = [key] + [f"{a[0]} {a[1]} {a[2]}" for a in aliases]
    cites = [(key, pin)] + [(f"{a[0]} {a[1]} {a[2]}", norm_pin(", ".join(a[3:])) if len(a) > 3 else "") for a in aliases]
    main = key
    written = key       # the citation whose pin the segment carries
    if rep != "U.S.":
        for a in aliases:
            if a[1] == "U.S.":
                main = written = f"{a[0]} {a[1]} {a[2]}"
                pin = norm_pin(", ".join(a[3:])) if len(a) > 3 else ""
                break
    main = canon_key(main)
    if register and len(cites) > 1:
        _learn_pins(main, dict(cites).get(main, pin if written == main else ""), cites)
    p = paren_text(cd[0], cd[1], cd[2], main) if cd else ""
    tb.add(main, name if (" v. " in name or name.startswith(("In re ", "Ex parte "))) else "", [k for k in keys if k != main],
           short=name if name and " v. " not in name else "")
    for k in keys:
        if k != main:
            _ALIAS.setdefault(k, main)
    # A citation to a parallel reporter alone ("Ashcroft v. Iqbal, 129 S. Ct. 1937, 1949 (2009)"): the pin in the
    # main reporter's pages, else the citation as the judge wrote it.
    ck, pin = _parallel(written, pin) if written != main else (main, pin)
    if register:
        r = _reg(main)
        if name and (" v. " in name or name.startswith(("In re ", "Ex parte ", "Matter of "))):
            r["n"][name] += 1
            _note_name(main, r, name)
        if p:
            r["p"][p] += 1
            w = r.setdefault("w", collections.Counter())
            w[""] += 1                               # full citations with a court and date
            wm = WEIGHT_AFTER_RE.match(t, pos, end)
            for kind in (wm.group(1), wm.group(2)) if wm else ():
                if kind:
                    w[kind.lower()] += 1
        if d:
            r["d"][d] += 1
    if bare and not cd and name and " v. " not in name and not name.startswith(("In re ", "Ex parte ", "Matter of ")):
        if register:
            _reg(main)["short"][name] += 1
        return {"c": ck, "pin": pin, "sig": "", "tail": [], "f": "S", "w": written}, ns, pos
    seg = {"c": ck, "pin": pin, "sig": "", "tail": [], "f": "F", "w": written}
    if name:
        seg["n"] = name
    if p:
        seg["p"] = p
    if d:
        seg["d"] = d
    return seg, ns, pos


def _db_cite(t, m, lo, end, tb, register=False, learn=False, st=None):
    """A Westlaw or Lexis citation at core match m: full when a docket number or a court and date go with it."""
    db = m.group("db")
    if db == "WL":
        key = f"{m.group('wy')} WL {m.group('wn')}"
    else:
        key = f"{m.group('wy')} {WS_RE.sub(' ', db.replace('U.S.', 'U.S. ').replace('  ', ' ')).strip()} {m.group('wn')}"
        key = re.sub(r"U\.S\.\s?(Dist|App)\.", r"U.S. \1.", key)
        key = WS_RE.sub(" ", key)
    pos = m.end()
    pm = DB_PIN_RE.match(t, pos, end)
    pin = ""
    if pm:
        pin = norm_pin(pm.group(1))
        if pin and not pin.startswith("*"):
            pin = "*" + pin
        pos = pm.end()
    cd, pos = _court_paren(t, pos, end)
    dk = _docket_before(t, lo, m.start())
    if dk:
        d, name_end = dk
        name, ns = _name_ending(t, lo, name_end)
        if not name:
            ns = name_end
            # no name before the docket number: the citation begins at "No.", and the comma stays with the words
            # before it (", modified, No. 1:18-CV-444-RP, 2019 WL 7759522" had printed "modifiedNo. 1:18-CV-444-RP")
            if ns > lo and t[ns - 1:ns].isalpha():
                while ns < m.start() and t[ns] in ", ":
                    ns += 1
    else:
        d = ""
        name, ns = _name_before(t, lo, m.start())
        if not name:
            ns = m.start()
    full = bool(cd or " v. " in name or name.startswith(("In re ", "Ex parte ", "Matter of ")) or (dk and not name))
    p = paren_text(cd[0], cd[1], cd[2], key) if cd else ""
    if full:
        tb.add(key, name if " v. " in name or name.startswith(("In re ", "Ex parte ")) else "", short="" if " v. " in name else name)
        if register:
            r = _reg(key)
            if name and (" v. " in name or name.startswith(("In re ", "Ex parte ", "Matter of "))):
                r["n"][name] += 1
                _note_name(key, r, name)
            if p:
                r["p"][p] += 1
            if d:
                r["d"][d] += 1
    else:
        tb.add(key, short=name)
        if learn and name:
            tb.shorts.append((name, key))
        if register and d:
            _reg(key)["d"][d] += 1
    seg = {"c": key, "pin": pin, "sig": "", "tail": [], "f": "F" if full else "S"}
    if full:
        if name:
            seg["n"] = name
        if p:
            seg["p"] = p
        if d:
            seg["d"] = d
    elif cd:
        seg["p"] = p
    return seg, ns, pos


class _Ante(str):
    """What an Id. at the start of the next citation sentence may refer to: the str itself, the authority the last
    citation sentence cited alone ("" when it cited several); alt, for an authority cited inside a textual sentence,
    the authority of the citation sentence before it (some judges' Id. passes over the in-sentence citation:
    "..., Celotex, 477 U.S. at 325, the non-movant must ... Id. (citing SEC v. Recile, 10 F.3d 1093 (5th Cir. 1993))"
    means the TIG Insurance citation before it); many, a string citation's authorities (lits, its statutes and rules,
    '#stat:' keys: after a string of statutes and rules alone, an Id. is the one its section mark or the sentence names,
    else the whole string). An Id. takes alt or one of
    many only on evidence: its pin falls in that authority's pages alone, or its parenthetical cites a later decision
    than the other reading's."""

    def __new__(cls, key, alt=None, many=(), lits=()):
        a = super().__new__(cls, key or "")
        a.alt, a.many, a.lits = alt, tuple(many), tuple(lits)
        return a

    def __reduce__(self):
        return (_Ante, (str(self), self.alt, self.many, self.lits))


def _run(prev):
    """The authority a citation sentence of one authority, not inside a textual sentence, last cited (an alt)."""
    if isinstance(prev, _Ante):
        return prev.alt or (str(prev) if prev and not prev.startswith("#") and not prev.many else None)
    return prev if prev and not prev.startswith("#") else None


class _St:
    """Parsing state for one unit: the authority Id. refers to, and the citation sentence under way."""

    def __init__(self, table, prev):
        self.table = table
        self.prev = prev
        self.group = []
        self.multi = False
        self.open = False
        self.gsig = ""
        self.last_end = None    # where the last citation of the unit's text (not a parenthetical's) ends
        self.gsegs = []         # the segments of the citation sentence under way
        self.under = None       # the case cited before a statute named in a textual sentence of this unit
        self.lit_end = None     # where that statute's name ends
        self.qp = []            # where the unit's double quotation marks are
        self.sole = False       # an unclosed parenthetical of the sentence's first citation was closed before a signal
        self.early = False      # _tails() closed an unclosed parenthetical of the citation being read before its end
        self.last_tx = False    # the last citation named its case as part of a textual sentence


def _after(st):
    """What an Id. after the citation sentence under way refers to (the prev it leaves)."""
    if st.sole and st.group and st.group[0] and not st.group[0].startswith("#"):
        # "A (citing B; see also C." as the judge wrote it cites A alone, with a parenthetical the judge left open:
        # the Id. after it is A (_tails() closed the parenthetical before the signal).
        return st.group[0]
    if st.multi or len(st.group) != 1:
        many = list(dict.fromkeys(str(k) for k in st.group if k and not k.startswith("#")))
        lits = list(dict.fromkeys(str(k) for k in st.group if k and k.startswith("#stat:")))
        if not many and (len(lits) < 2 or len(lits) != len(st.group)):
            lits = []             # a string with the record or the judge's own ruling in it: an Id. stays open
        return _Ante("", many=many, lits=lits) if many or lits else None
    g = st.gsegs[0] if st.gsegs else None
    key = st.group[0]
    run = _run(st.prev) if isinstance(g, dict) and g.get("in") and key and not key.startswith("#") else None
    return _Ante(key, alt=run) if run and run != key else key


def _close(st):
    if st.open:
        if st.multi or len(st.group) != 1:
            st.under = None
        else:
            g = st.gsegs[0] if st.gsegs else None
            if not (isinstance(g, dict) and "lit" in g and g.get("in")):
                st.under = None
        st.prev = _after(st)
    st.group, st.multi, st.open, st.gsegs = [], False, False, []
    st.sole = False


# "McLaughlin v. Miss. Power Co., 376 F.3d 344, 353 (5th Cir. 2004). (quoting Harrison v. Prather, ...)": a stray period
# before a parenthetical that belongs to the citation.
STRAY_DOT_RE = re.compile(r"\.\s?(?=\((?:quoting|citing|emphasis|internal|alteration|cleaned|citations?\s|quotation))")


# An unclosed "(citing" or "(quoting" parenthetical (round 6, ILRL stayappeal 2.1: Von Derhaar at 3 reads "Cantu v. Rocha,
# 77 F.3d 795, 802 (5th Cir. 1996) (citing Puerto Rico Aqueduct ..., 506 U.S. 139, 144, (1993); see also Doe v.
# Ferguson, 128 F.4th 727, 733 (5th Cir. 2025).", and the draft had closed it after the 2025 decision).
UNCLOSED_REL_RE = re.compile(r"\s?(?:quoting|citing)\s")
UNCLOSED_SIG_RE = re.compile(r";\s?(?:and\s)?(?:[Ss]ee\salso|[Ss]ee\sgenerally|[Bb]ut\ssee|[Bb]ut\scf\.|[Cc]f\.|[Aa]ccord|[Cc]ompare|[Cc]ontra|[Ss]ee)[\s,]")
YEAR_PAREN_RE = re.compile(r"\((?:[^()]{0,60}[\s.,])?((?:1[789]|20)\d\d)\)")
HOST_YEAR_RE = re.compile(r"\((?:[^()]{0,60}[\s.,])?((?:1[789]|20)\d\d)\)\s?$")


def _unclosed_end(t, a, k, host_year):
    """Where a "(citing" or "(quoting" parenthetical the source never closes ends, when that is before k, the end of
    the sentence: before the first "; see also" or other signal, which opens a new citation of the citation sentence,
    else before the first authority decided after the citing authority (host_year, None when the text before the
    parenthetical gives none). a is just past the "(". -1: the parenthetical runs to k."""
    if not UNCLOSED_REL_RE.match(t, a, k):
        return -1
    depth, seps = 0, []
    for i in range(a, k):
        ch = t[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == ";" and depth == 0:
            seps.append(i)
    for j in seps:
        if UNCLOSED_SIG_RE.match(t, j, k):
            return j
    if host_year:
        for n, j in enumerate(seps):
            years = [int(y) for y in YEAR_PAREN_RE.findall(t, j, seps[n + 1] if n + 1 < len(seps) else k)]
            if years and max(years) > host_year:
                return j
    return -1


def _tails(t, pos, end, st):
    tails = []
    sd = STRAY_DOT_RE.match(t, pos, end)
    if sd:
        pos = sd.end()
    hy = HOST_YEAR_RE.search(t, max(0, pos - 90), pos)
    while True:
        m = OPEN_RE.match(t, pos, end)
        if not m:
            break
        close = _balanced(t, m.end() - 1, end)
        virtual = False
        if close < 0:
            # The source left the parenthetical open at the end of the sentence: close it there, or before a signal
            # or a later decision that the citing authority cannot cite (_unclosed_end()).
            k = end
            while k > m.end() and t[k - 1] in " .":
                k -= 1
            early = _unclosed_end(t, m.end(), min(k, m.end() + 600), int(hy.group(1)) if hy else None)
            if early > 0:
                k = early
                while k > m.end() and t[k - 1] in " ,":
                    k -= 1
                # The citation sentence the judge wrote cites this authority, with one parenthetical: an Id. after it
                # is this authority (_scan() sets st.sole when this citation opens its citation sentence; _after()).
                st.early = True
            if k <= m.end() or k - m.end() > 600 or t[m.end() - 1:k].count("(") - t[m.end() - 1:k].count(")") != 1:
                break
            close, virtual = k + 1, True
        a, b = m.end(), close - 1
        content = WS_RE.sub(" ", t[a:b]).strip()
        if not content:
            pos = close
            continue
        item = _tail_item(t, a, b, content, st)
        if isinstance(item, str):
            item = _plain_tail(item)
        if item:
            tails.append(item)
        pos = close if not virtual else close - 1
        if virtual:
            break
    if sd and not tails:
        pos = sd.start()
    return tails, pos


# a court's parenthetical without its date, cut off by a page or line break ("(E.D.La" + "Nov. 4, 2022)"): the
# citation's court and date come from its authority record, so the stray part is dropped
COURT_ONLY_RE = re.compile(r"\((?:[NSEWMC]\.\s?D\.|D\.)\s?,?\s?[A-Z][a-z]{1,5}\.?\)|\(\d{1,2}(?:st|nd|rd|th)\s?Cir\.?\)")
# emphasis the plain text of a draft cannot carry (rule 5.2(d)): emphasis the judge added is not in the draft, and
# emphasis the quoted source had is omitted from it
EMPH_ADDED_RE = re.compile(r"\((?:emphas[ie]s|italics)\s(?:added|supplied)\)", re.I)
EMPH_ORIG_RE = re.compile(r"\((?:emphas[ie]s|italics)\sin\s(?:the\s)?(?:original|opinion)\)", re.I)
_TREAT_ANY_RE = re.compile(_TREATC)


def _plain_tail(item):
    """A parenthetical kept as text, in the draft's form: '' to drop it."""
    if COURT_ONLY_RE.fullmatch(item) or EMPH_ADDED_RE.fullmatch(item):
        return ""
    if EMPH_ORIG_RE.fullmatch(item):
        return "(emphasis omitted)"
    if _TREAT_ANY_RE.search(item):
        return _treatise_type(item)
    return item


def _has_anchor(t, a, b):
    m = ANCHOR_RE.search(t, a, b)
    while m:
        if m.group("vol") or m.group("wy") or m.group("id"):
            return True
        m = ANCHOR_RE.search(t, m.end(), b)
    return False


UNREAD_NAME_RE = re.compile(r"[A-Z][^;()“”\"]{2,160}\sv\.\s[^;()“”\"]{2,160},\s?")


def _unread_name(text, key):
    """text, the words before a parenthetical's first citation, is that authority's case name as the judge wrote it:
    it has the shape of a name ("A v. B, "), and both parties of a name the corpus or data/citations.json gives the
    authority are in it."""
    if not UNREAD_NAME_RE.fullmatch(text):
        return False
    key = canon_key(key)
    r = _REG.get(key)
    known = [nm for nm, _c in r["n"].most_common(3)] if r and r["n"] else []
    cj = load_citations()["auth"].get(key)
    if cj and cj[0]:
        known.append(cj[0])
    wa, wb = (_distinct(x) for x in text.split(" v. ", 1))
    for nm in known:
        if " v. " not in nm:
            continue
        ka, kb = (_distinct(x) for x in nm.split(" v. ", 1))
        if ka and kb and all(any(_word_match(k, w) for w in wa) for k in ka[:2]) and all(any(_word_match(k, w) for w in wb) for k in kb[:2]):
            return True
    return False


def _tail_item(t, a, b, content, st):
    if not _has_anchor(t, a, b):
        return "(" + content + ")"
    sub = _St(st.table, None)
    while a < b and t[a] == " ":
        a += 1
    m = REL_RE.match(t, a, b)
    if m:
        items = _scan(t, m.end(), b, sub, top=False)
        if (len(items) >= 2 and isinstance(items[0], str) and isinstance(items[1], dict) and items[1].get("c")
                and not items[1].get("n") and _unread_name(items[0], items[1]["c"])):
            # The name scan could not read the name the judge wrote ("Franchise Tax Bd. of the State of C ali. v. Constr.
            # Laborers Vacation Trust for S. Cali., 463 U.S. 1, 10", 2:23-cv-05067 doc 31, with a word the PDF split):
            # the citation is the authority, whose record has its name, and the draft had printed both names.
            items = items[1:]
        cites, ok = [], True
        for k, it in enumerate(items):
            if isinstance(it, str):
                if not ITEM_SEP_RE.fullmatch(it) or k == 0 or k == len(items) - 1:
                    ok = False
                    break
            else:
                cites.append(it)
        if ok and cites:
            return {"rel": WS_RE.sub(" ", m.group("r")), "c": cites}
    return {"x": _scan(t, a, b, sub, top=False)}


def _same_case(a, b):
    """Two case names are one once abbreviated (rule 10.7.2): "Bartel v. Alcoa Steamship Co." and "Bartel v. Alcoa
    S.S. Co."."""
    wa, wb = (words(bluebook_cited(x.strip(" ,"))) for x in (a, b))
    return bool(wa) and wa == wb


def _history(t, pos, end, st, name=""):
    """A citation's subsequent history from pos: ([{"rel", "c", "h"}], end). name: the cited decision's name as the
    judge writes it, for "sub nom." (rule 10.7.2): a later decision under the same name once abbreviated is given
    without a name ("aff'd, 805 F.3d 169"), and one under another name keeps "sub nom." (round 5, NJB remand: the
    draft printed "aff'd, Bartel v. Alcoa S.S. Co., 805 F.3d 169" after Bartel v. Alcoa S.S. Co.)."""
    hist = []
    while True:
        m = HIST_RE.match(t, pos, end)
        if not m:
            break
        phrase = WS_RE.sub(" ", m.group("h")).replace("’", "'")
        if phrase.startswith("cert "):
            phrase = "cert. " + phrase[5:]
        q = m.end()
        sn = SUB_NOM_RE.match(t, q, end)
        if sn:
            q = sn.end()
        a = ANCHOR_RE.search(t, q, min(end, q + 320))
        seg = None
        if a and (a.group("vol") and a.group("page") or a.group("wy")):
            seg, cs, ce, _w = _case_at(t, a, q, end, st)
            if cs != q:
                seg = None
            elif not any(ch.isalpha() for ch in t[q:a.start()]):
                # "aff’d, 182 F.3d 353": the judge gives no name, the case's own (rule 10.7.2); the draft gives none
                seg["nn"] = 1
            elif sn and name and _same_case(name, t[q:a.start()]):
                seg["nn"] = 1
            elif sn:
                phrase += " sub nom."
            if seg is not None and HIST_NEEDS_BY_RE.fullmatch(phrase):
                phrase += " by"              # "abrogated on other grounds, Little v. Liquid Air Corp." (WBV recon)
        elif a and a.group("vol") and a.group("at"):
            # "abrogated on other grounds by Little, 37 F.3d at 1076": a short form in the history.
            made = _segment(t, a, q, end, st)
            if made and made[1] == q and isinstance(made[0], dict) and made[0].get("c"):
                seg, ce = made[0], made[2]
                if HIST_NEEDS_BY_RE.fullmatch(phrase):
                    phrase += " by"
                hist.append({"rel": phrase, "c": [seg], "h": 1}) if not HIST_DROP_RE.match(phrase) else None
                pos = ce
                continue
        if seg is None:
            if HIST_DROP_RE.match(phrase):
                g = HIST_TARGET_RE.match(t, q, end)
                if g:
                    pos = g.end()
                    continue
            break
        tl, ce = _tails(t, ce, end, st)
        seg["tail"] += tl
        if not HIST_DROP_RE.match(phrase):
            hist.append({"rel": phrase, "c": [seg], "h": 1})
        pos = ce
    return hist, pos


def _case_at(t, m, lo, end, st):
    """A case citation (full reporter or Westlaw) at core match m, with pins, court parenthetical, tails, history:
    (segment, start, end, written), written the key whose reporter the judge's pins are in (a later Id.'s too)."""
    if m.group("vol"):
        seg, cs, pos = _full_reporter(t, m, lo, end, st.table, register=True)
    else:
        seg, cs, pos = _db_cite(t, m, lo, end, st.table, register=True)
    written = seg.pop("w", None) or seg.get("c")
    tl, pos = _tails(t, pos, end, st)
    seg["tail"] = tl
    hist, pos2 = _history(t, pos, end, st, t[cs:m.start()])
    if pos2 > pos and not hist:
        # A history the drafts leave out ("as amended on denial of reh'g (Dec. 19, 1997)"), then the citation's own
        # parentheticals: "(citation omitted)".
        tl2, pos2 = _tails(t, pos2, end, st)
        seg["tail"] += tl2
    seg["tail"] += hist
    return seg, cs, pos2, written


def year_of(key, seg=None):
    """The year of an authority's decision, as best known (None when unknown)."""
    p = (seg or {}).get("p") or ""
    if not p:
        r = _REG.get(canon_key(key))
        if r and r["p"]:
            p = r["p"].most_common(1)[0][0]
    if not p:
        cj = load_citations()["auth"].get(key) or load_citations()["auth"].get(canon_key(key))
        if cj:
            p = cj[2] or ""
    m = re.search(r"(?<!\d)(1[789]\d\d|20\d\d)(?!\d)", p)
    if m:
        return int(m.group(1))
    if is_db(key):
        return int(split_key(key)[0])
    return None


def _cites_later(target, tails):
    """A "(quoting ...)" or "(citing ...)" parenthetical names a decision later than the target's."""
    ty = None
    for tl in tails or []:
        if not isinstance(tl, dict) or "rel" not in tl or tl.get("h"):
            continue
        for c in tl.get("c", []):
            if not isinstance(c, dict) or not c.get("c"):
                continue
            if ty is None:
                ty = year_of(target) or 0
            cy = year_of(c["c"], c)
            if ty and cy and cy > ty:
                return True
    return False


def _resolve_id(ante, pin):
    """What an Id. with this pin refers to, given the authority before it: the key or marker, or None when the pin
    does not fit it."""
    if not ante:
        return None
    if ante == "#rec" or ante.startswith("#stat:") or ante.startswith("#own:"):
        return ante
    pn = pin_num(pin)
    if pin:
        if is_db(ante):
            if not pin.startswith("*"):
                return None
        else:
            if pin.startswith("*"):
                return None
            if pn is not None:
                first = int(split_key(ante)[2]) if split_key(ante)[2].isdigit() else None
                rep = split_key(ante)[1]
                if first is not None and not (first <= pn <= first + _SPAN.get(rep, _SPAN_DEFAULT)):
                    return None
    return str(ante)


_LIT_NAME_RE = re.compile(r"(?:§§?|[Ss]ection|\bRules?)\s?(\d{1,5}(?:\.\d{1,4})?)")


def _lit_of(lits, sm, before, pinned):
    """What an Id. after a string of statutes and rules refers to: the one its section mark names ('Id. § 5' after a
    statute and a rule), else the one the sentence before it names by number ('Rule 72 ... Id.'), else, for an Id.
    alone, the whole string ('#stat:28 U.S.C. § 636(b)(1)(C); Fed. R. Civ. P. 72(b)'); None for an Id. with a pin or a
    parenthetical that nothing places."""
    texts = [k[6:] for k in lits]
    if sm and sm.group("mk"):
        mk = sm.group("mk")
        fit = [x for x in texts if ("§" in x) == mk.startswith("§") and ("art" in x.lower()) == mk.startswith("art")]
        if len(fit) == 1:
            return "#stat:" + fit[0]
    nums = {m.group(1) for m in _LIT_NAME_RE.finditer(before)}
    if nums:
        fit = [x for x in texts if any(re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", x) for n in nums)]
        if len(fit) == 1:
            return "#stat:" + fit[0]
    if pinned or sm and sm.group("mk"):
        return None
    return "#stat:" + "; ".join(texts)


_QUOTE_WALK = 40     # quotation marks _quoted() looks past on each side


def _quoted(qm, qp, cs, ce):
    """t[cs:ce] sits inside a quotation: before it, a quotation mark opens one that no mark closes before it, and after
    it a mark closes one that no mark opens after it, quotations nested in it passed over ("“Consent ..., La. Civ.
    Code art. 1927, and ... “vices of consent,” including ... duress, id. art. 1948.” Hill, ..."). A mark left open
    ("“A ... “B ...” Smith, 1 F.3d at 2") leaves the citation out unless a closing mark that no opening mark matches
    comes after it."""
    i = bisect.bisect_left(qp, cs) - 1
    j = bisect.bisect_left(qp, ce)
    depth, k = 0, i
    while k >= 0 and i - k < _QUOTE_WALK:
        if qm[k][1] == "”":
            depth += 1
        elif depth:
            depth -= 1
        else:
            break
        k -= 1
    else:
        return False
    if k < 0:
        return False
    depth, k = 0, j
    while k < len(qm) and k - j < _QUOTE_WALK:
        if qm[k][1] == "“":
            depth += 1
        elif depth:
            depth -= 1
        else:
            return True
        k += 1
    return False


# Rule 10.2.1(c) gives a case name its textual form only where the name is part of a textual sentence: after a word
# that governs it ("In Twombly, ...", "the factors from Gulf Oil Corp. v. Gilbert, 330 U.S. 501, ...", "as required by
# Twombly"), or as the subject at a sentence's start ("Smith v. Jones, 1 F.3d 2, held that ..."). A citation clause
# that follows the proposition it supports (", Winter v. Nat. Res. Def. Council, Inc., 555 U.S. 7, 22 (2008), and ..."),
# a citation after a signal, in a parenthetical, or in a citation's history ("superseded by statute on other grounds,
# ...", "abrogated on other grounds by ...") is a citation: rule 10.2.2 abbreviates it by T6 and T10.
_TX_GOVERN = {"in", "under", "of", "from", "with", "to", "through", "for", "on", "upon", "by", "as", "than", "like",
              "unlike", "within", "into", "about", "after", "before", "following", "applying", "distinguishing",
              "construing", "interpreting", "addressing", "and", "or", "nor", "the", "that", "whether"}
_TX_HIST_RE = re.compile(r"(?i)\b(?:superseded|abrogated|overruled|modified|vacated|reversed|rev['’]d|aff['’]d|affirmed"
                         r"|adopted|denied|dismissed|withdrawn|amended|recognized|indicated|sub\snom)\b")
_TX_HIST_AFTER_RE = re.compile(r"(?i)^,?\s?(?:superseded|abrogated|overruled|modified|vacated|reversed|rev['’]d|aff['’]d"
                               r"|affirmed|cert\.|certiorari|reh['’]g|rehearing|report\sand\srecommendation|R\.\s?&\s?R\.|"
                               r"adopted|as\s(?:amended|modified|recognized|noted|stated)|appeal|writ|mandamus|on\s(?:other|reh|remand)"
                               r"|withdrawn|amended|quoted|cited|and\s(?:appeal|aff|rev|vacated|cert|remanded))")
_TX_BOUND_RE = re.compile(r"[.?!][”’\"')\]]{0,3}\s|;\s?|\(|:\s|—|–\s")
_TX_LEADIN = {"similarly", "indeed", "moreover", "however", "likewise", "thus", "accordingly", "further", "furthermore",
              "additionally", "notably", "importantly", "conversely", "instead", "still", "nevertheless", "nonetheless"}


def _textual_use(t, a, cs, ce, b, seg, before, after, st):
    """True when the citation at t[cs:ce] names its case as part of a textual sentence (see _TX_GOVERN)."""
    if not isinstance(seg, dict) or "c" not in seg or seg.get("sig") or seg.get("f") == "I":
        return False
    head = t[max(a, cs - 160):cs]
    bm = None
    for bm in _TX_BOUND_RE.finditer(head):
        pass
    frag = head[bm.end():] if bm else head
    if bm and bm.group().startswith("(") and ")" not in frag:
        return False                          # "(quoting ...)", "(discussing ...)": a parenthetical's citation
    words = frag.split()
    last = words[-1].lower() if words else ""
    lead_in = len(words) == 1 and last.rstrip(",") in _TX_LEADIN and last.endswith(",")
    if not words or lead_in or _sent_end(before):
        # At a sentence's start: the subject of the sentence when a predicate follows ("Smith, 1 F.3d 2, held that").
        if not after or after[0] in ".;)":
            return False
        rest = after[1:].lstrip() if after.startswith(",") else after
        # "Smith v. Jones held": a word of prose after the name; not a pin or note ("n.1", "at 5") or history.
        if not re.match(r"[a-z]{2,}\b(?![.’'])", rest) or rest.startswith(("at ", "n.")) or _TX_HIST_AFTER_RE.match(after):
            return False
        return True
    if before.endswith((",", "”", "’", '"', ")", ":", "(")) or last not in _TX_GOVERN:
        return False
    if last in ("and", "or", "nor"):
        return bool(getattr(st, "last_tx", False))   # "the decisions in Daubert ... and Kumho Tire ..."
    if _TX_HIST_RE.search(frag):
        return False                          # "superseded in part by statute as indicated in ...": history
    if len(words) == 1:
        return True                           # "In Twombly, ...", "Under Rule 8 and Iqbal"
    # A name the name reader cut short leaves capitalized words and a connector before the citation ("Freedom from",
    # "Rooms to"): a textual sentence has a lower-case word of its own before the governing word.
    prose = [w for w in words[:-1] if w[:1].islower() and w.rstrip(",.") not in CONNECT]
    return bool(prose) or words[0].rstrip(",").lower() in _TX_LEADIN or words[0] in LEAD


def _scan(t, a, b, st, top=True):
    """Segments of t[a:b]."""
    segs = []
    pos = a
    last_cite_end = None
    if top:
        qm = [(k.start(), k.group()) for k in QUOTE_RE.finditer(t, a, b)]
        qp = st.qp = [x[0] for x in qm]
    while True:
        m = ANCHOR_RE.search(t, pos, b)
        if not m:
            break
        made = _segment(t, m, pos, b, st)
        early, st.early = st.early, False
        if made is None:
            # Not a citation after all: keep the anchor's text as literal text.
            segs.append(t[pos:m.end()])
            pos = m.end()
            continue
        seg, cs, ce, auth = made
        if top and qp and _quoted(qm, qp, cs, ce):
            # A citation inside a quotation is the quoted court's: it stays the quotation's text, and an Id. after
            # the quotation does not refer to it.
            segs.append(t[pos:ce])
            pos = ce
            continue
        # "Compare A, with B": "with" is the signal of B, and A and B make one citation sentence.
        if (top and isinstance(seg, dict) and not seg.get("sig") and st.open and st.gsig == "Compare"
                and last_cite_end is not None and pos == last_cite_end):
            wm = WITH_RE.fullmatch(t, last_cite_end, cs)
            if wm:
                seg["sig"] = "with"
                cs = wm.start("w")
        if cs > pos:
            segs.append(t[pos:cs])
        if top:
            between = t[last_cite_end:cs] if last_cite_end is not None else None
            if st.open and between is not None and (SEP_RE.fullmatch(between) or isinstance(seg, dict) and seg.get("sig") == "with"):
                if isinstance(seg, dict) and seg.get("sig") == "with":
                    st.multi = True
            else:
                if st.open:
                    if between is not None and between.lstrip().startswith(";"):
                        st.multi = True
                    _close(st)
                st.open = True
                st.sole = early       # the citation that opens this citation sentence had its parenthetical closed early
                st.gsig = seg.get("sig", "") if isinstance(seg, dict) else ""
                if _left(t, a, cs).endswith(";"):
                    st.multi = True
            st.group.append(auth)
            st.gsegs.append(seg)
            # A citation inside a textual sentence.
            before = _left(t, a, cs)
            after = _right(t, ce, b)
            bb = (not before) or before.endswith(";") or _sent_end(before) or before.endswith("—")
            ba = (not after) or after[0] in ".;)" or after.startswith(("—", "–"))
            if not ba and bb and t[ce - 1:ce] == ")" and after[:1].isupper():
                ba = True    # "Id. at 433–34 (first citing ...) In the exercise ...": the judge left out the period.
            if isinstance(seg, dict) and seg.get("sig") == "with":
                bb = True
            if not ba and st.gsig == "Compare" and WITH_AHEAD_RE.match(after):
                ba = True
            if not (bb and ba) and isinstance(seg, dict) and ("c" in seg or "lit" in seg):
                seg["in"] = 1
                if _textual_use(t, a, cs, ce, b, seg, before, after, st):
                    seg["tx"] = 1         # the name is part of the textual sentence (rule 10.2.1(c))
                st.last_tx = bool(seg.get("tx"))
                if "lit" in seg and len(st.group) == 1:
                    # "removal under 28 U.S.C. § 1441(a) is proper. Id.": the Id. may mean the case cited before.
                    st.lit_end = ce
                    if st.prev and not st.prev.startswith("#"):
                        st.under = st.prev
            else:
                st.last_tx = False
            last_cite_end = ce
            st.last_end = ce
            if isinstance(seg, dict) and seg.get("c"):
                # Under the key whose pages the judge wrote (an Id. after it uses them), with the key cited.
                k = auth if isinstance(auth, str) and auth and not auth.startswith("#") else seg["c"]
                st.table.pins[k] = seg.get("pin") or ""
                st.table.cs[k] = seg["c"]
        segs.append(seg)
        pos = ce
    if pos < b:
        segs.append(t[pos:b])
    if top:
        if st.open and last_cite_end is not None and t[last_cite_end:b].lstrip().startswith(";"):
            st.multi = True
        _close(st)
    out = []
    for s in segs:
        if isinstance(s, str):
            if not s:
                continue
            if out and isinstance(out[-1], str):
                out[-1] += s
            else:
                out.append(s)
        else:
            out.append(s)
    return out


ID_STAT_RE = re.compile(r"\s?(?:(?P<mk>§§?|arts?\.|R\.)\s?)?(?P<num>\d{1,5}(?:[.:]\d{1,5}){0,2}[a-zA-Z]{0,2}(?:\([a-zA-Z0-9]{1,6}\))*"
                        r"(?:\s?[-–]\s?\(?[a-zA-Z0-9]{1,6}\)?)?)(?!\w)(?!\.\d)")
STAT_NUM_RE = re.compile(r"(?:(?P<mk>§§?|arts?\.)\s?)?\d{1,5}(?:[.:]\d{1,5}){0,2}[a-zA-Z]{0,2}(?:\([a-zA-Z0-9]{1,6}\))*"
                         r"(?:\s?[-–]\s?\(?[a-zA-Z0-9]{1,6}\)?)?$")


STAT_EDITION_RE = re.compile(r"\s\([^()]{1,40}\)$")


def _stat_with(stat, mk, num):
    """The statute or rule 'stat' with its last section number replaced: ('40 C.F.R. § 1508.9(a)(1)', '§', '1508.9(b)')
    -> '40 C.F.R. § 1508.9(b)'; ('Fed. R. App. P. 24(a)', None, '24(a)(3)(A)') -> 'Fed. R. App. P. 24(a)(3)(A)'; a treatise's
    edition stays: ('... Procedure § 2727 (4th ed. 2016)', '§', '2728') -> '... Procedure § 2728 (4th ed. 2016)'."""
    ed = STAT_EDITION_RE.search(stat)
    if ed:
        base = _stat_with(stat[:ed.start()], mk, num)
        return base + stat[ed.start():] if base else ""
    m = STAT_NUM_RE.search(stat)
    if not m:
        return ""
    head = stat[:m.start()].rstrip()
    mark = mk or m.group("mk") or ""
    if mark == "R.":
        mark = ""
    return (head + " " + (mark + " " if mark else "") + num).strip()


def _ante(st, t=None, at=None):
    """The authority an Id. starting at index at refers to: inside a citation sentence ("See A; id. at 5"), the
    citation before it; at the start of a new one, the last citation sentence's authority when it cited one alone,
    else an _Ante whose alternatives only evidence can pick (after a string citation an Id. is ambiguous)."""
    if st.open and st.group:
        between = t[st.last_end:at] if t is not None and st.last_end is not None and at is not None else ""
        if SEP_RE.fullmatch(between):
            return st.group[-1]
        if between.lstrip().startswith(";"):
            return None
        return _after(st)
    return st.prev


def _short_no_at(t, m, lo, end, st):
    """A short form the judge wrote without "at" ("Delta, 530 F.3d 399" in McNeill v. Otto Candies; "(quoting Bell Atl.
    Corp., 550 U.S. 547)" in Duhon): a short name (no "v."), an authority of the opinion's table of that volume and
    reporter under that name (else of data/citations.json, its name matching) whose first page comes before the page,
    within the reporter's span, and no court parenthetical after it."""
    name, _ns = _name_before(t, lo, m.start())
    if not name or " v. " in name:
        return False
    vol, rep, page = m.group("vol"), canon_reporter(m.group("rep")), m.group("page")
    key, _w = st.table.lookup_short_w(name, vol, rep, page, fallback=True)
    if not key:
        return False
    first = split_key(key)[2]
    if not first.isdigit() or int(first) >= int(page):
        return False
    return not re.match(r"[\d\s,–-]{0,20}\((?:[^()]{0,60}?)(?:19|20)\d\d\)", t[m.end():min(end, m.end() + 90)])


def _segment(t, m, lo, end, st):
    """(segment, start, end, authority) for the anchor m, or None when it is not a citation."""
    if m.group("vol"):
        no_at = bool(m.group("page")) and _short_no_at(t, m, lo, end, st)
        if m.group("page") and not no_at:
            seg, cs, ce, written = _case_at(t, m, lo, end, st)
            sig, ss = _signal_before(t, lo, cs)
            seg["sig"] = sig
            return seg, ss, ce, written
        # Short form: "Iqbal, 556 U.S. at 678" (or "Iqbal, 556 U.S. 678", the judge's slip).
        vol, rep = m.group("vol"), canon_reporter(m.group("rep"))
        pin, pos = _pins_short(t, m.start("page") if no_at else m.end(), end)
        name, ns = _name_before(t, lo, m.start())
        if not name:
            ns = m.start()
        key, written = st.table.lookup_short_w(name if name and " v. " not in name else (name.split(" v. ")[0] if name else ""), vol, rep, pin)
        fix = ""
        if not key and name:
            alt = st.table.lookup_name(name, rep, pin_num(pin))
            if alt:
                key, fix = canon_key(alt), "vol"
            else:
                alt = st.table.lookup_series(name, vol, rep, pin_num(pin))
                if alt:
                    key, fix = canon_key(alt), "rep"
                elif " v. " not in name:
                    alt = st.table.lookup_typo(name, vol, rep, pin_num(pin))
                    if alt:
                        key, fix = canon_key(alt), "vol"
        cd, pos = _court_paren(t, pos, end)
        tl, pos = _tails(t, pos, end, st)
        hist, pos = _history(t, pos, end, st)
        sig, ss = _signal_before(t, lo, ns)
        if key:
            written = written if not fix and written else key
            # A short form to a parallel reporter ("Iqbal, 129 S. Ct. at 1949"): the pin in the main reporter's pages,
            # else the short form as written.
            ck, cpin = _parallel(written, pin) if written != key else (key, pin)
            seg = {"c": ck, "pin": cpin, "sig": sig, "tail": tl + hist, "f": "S"}
            if fix:
                seg["fix"] = fix
            if name and " v. " not in name:
                _reg(key)["short"][name] += 1
            if cd:
                p = paren_text(cd[0], cd[1], cd[2], key)
                _reg(key)["p"][p] += 1
            return seg, ss, pos, written
        seg = {"c": None, "amb": True, "raw": WS_RE.sub(" ", t[ns:pos]), "pin": pin, "sig": sig, "tail": tl + hist, "f": "S"}
        return seg, ss, pos, None
    if m.group("wy"):
        seg, cs, ce, written = _case_at(t, m, lo, end, st)
        sig, ss = _signal_before(t, lo, cs)
        seg["sig"] = sig
        if seg["f"] == "S" and seg.get("p"):
            _reg(canon_key(seg["c"]))["p"][seg.pop("p")] += 1
        return seg, ss, ce, written
    if m.group("id"):
        raw_pin, pos = _id_pin(t, m.end(), end)
        if re.match(r"\s?,?\s?(?:at\s)?(?:¶|para)", t[pos:pos + 12]):
            q = re.match(r"\s?,?\s?(?:at\s)?(?:¶¶?|paras?\.)\s?\d{1,4}(?:\s?[-–]\s?\d{1,4})?", t[pos:pos + 30])
            ce = pos + (q.end() if q else 0)
            sig, ss = _signal_before(t, lo, m.start())
            return {"rec": WS_RE.sub(" ", t[ss:ce])}, ss, ce, "#rec"
        pin = norm_pin(raw_pin)
        sig, ss = _signal_before(t, lo, m.start())
        ante = _ante(st, t, ss)
        if ante and ante.startswith("#stat:") and st.under and st.lit_end is not None and st.lit_end <= ss:
            sm0 = ID_STAT_RE.match(t, m.end(), end)
            quoted = bisect.bisect_left(st.qp, st.lit_end) < bisect.bisect_left(st.qp, ss)
            if raw_pin or not (sm0 and sm0.group("mk")) and not quoted:
                # An Id. with a page, or an Id. after a statute named in a textual sentence that quotes nothing:
                # the case cited before the statute. ("Under 28 U.S.C. § 1447, “a motion to remand ...” Id." keeps
                # the statute.)
                ante = st.under
        tl, pos2 = _tails(t, pos, end, st)
        target = _resolve_id(ante, pin)
        direct = False
        if (target is None and pin and ante and not ante.startswith("#") and canon_key(ante) != ante
                and _resolve_id(canon_key(ante), pin)):
            # An Id. after a citation to a parallel reporter whose pin is in the main reporter's pages.
            target, direct = canon_key(ante), True
        keep_alt = None
        if isinstance(ante, _Ante) and not direct:
            if not ante and getattr(ante, "lits", ()) and not ante.many:
                # After "28 U.S.C. § 636(b)(1)(C); Fed. R. Civ. P. 72(b).": the statute or rule the Id.'s section
                # mark or the sentence names, else the string.
                target = _lit_of(ante.lits, ID_STAT_RE.match(t, m.end(), end) if not raw_pin else None,
                                 t[max(lo, ss - 400):ss], bool(raw_pin or tl))
            elif not ante and ante.many and pin:
                # After a string citation: the one authority whose pages hold the pin.
                fit = [k for k in ante.many if _resolve_id(k, pin) and not _cites_later(k, tl)]
                if len(fit) == 1:
                    target = fit[0]
            elif not ante and ante.many and tl:
                # After a rule and one case ("Fed. R. Civ. P. 12(b)(1); Ramming ..."), an "Id. (citing ...)" is the
                # case: a rule or statute carries no parenthetical.
                cases = [k for k in ante.many if not str(k).startswith("#")]
                if len(cases) == 1 and not _cites_later(cases[0], tl):
                    target = cases[0]
            elif ante and ante.alt:
                if target is None or target and not target.startswith("#") and _cites_later(target, tl):
                    # The in-sentence citation does not fit; the citation sentence before it does.
                    if _resolve_id(ante.alt, pin) and not _cites_later(ante.alt, tl):
                        target = ante.alt
                elif target == ante:
                    keep_alt = ante.alt
        raw = WS_RE.sub(" ", t[m.start():pos2])
        # The period of a bare "Id." also ends the sentence: it is left to the text after the segment, so that a
        # renderer that writes another form keeps it (a renderer drops a period that follows a period).
        dot = (not raw_pin and not tl and m.group("id").endswith(".")
               and (pos2 >= end or bool(re.match(r"\s{1,2}[A-Z“\"‘(\[]", t[pos2:pos2 + 3]))))
        cut = pos2 - 1 if dot else pos2
        if target == "#rec":
            return {"rec": WS_RE.sub(" ", t[ss:pos2])}, ss, pos2, "#rec"
        if target and target.startswith("#stat:"):
            sm = ID_STAT_RE.match(t, m.end(), end) if not raw_pin else None
            if sm:
                text = _stat_with(target[6:], sm.group("mk"), sm.group("num"))
                if not text:
                    # "Id. § 5" after a rule whose number cannot be swapped: kept as written.
                    return {"c": None, "amb": True, "raw": WS_RE.sub(" ", t[m.start():sm.end()]), "pin": "", "sig": sig,
                            "tail": [], "f": "I"}, ss, sm.end(), None
                tl2, pos3 = _tails(t, sm.end(), end, st)
                return _lit(text, sig, tl2, f="I"), ss, pos3, "#stat:" + text
            if pin or tl:
                return {"c": None, "amb": True, "raw": raw, "pin": pin, "sig": sig, "tail": tl, "f": "I"}, ss, pos2, None
            return {"lit": target[6:], "sig": sig, "f": "I"}, ss, cut, target
        if target and target.startswith("#own:"):
            return {"c": None, "amb": True, "raw": raw, "pin": pin, "sig": sig, "tail": tl, "f": "I"}, ss, pos2, None
        if target and _cites_later(target, tl):
            # "Id. (citing SEC v. Recile, 10 F.3d 1093 (5th Cir. 1993))" cannot refer to a 1986 decision.
            return {"c": None, "amb": True, "raw": raw, "pin": pin, "sig": sig, "tail": tl, "f": "I"}, ss, pos2, None
        if target:
            # After a citation to a parallel reporter: the pin in the main reporter's pages, else the reporter written.
            ck, cpin = (target, pin) if direct else _parallel(target, pin)
            seg = {"c": ck, "pin": cpin, "sig": sig, "tail": tl, "f": "I"}
            if not pin and st.table.pins.get(target):
                # "Id." alone: the page of the citation it refers to, marked "ip" (the renderer writes "Id." alone
                # again when the citation just before it in the draft gives the same page).
                seg["pin"], seg["ip"] = st.table.pins[target], 1
                seg["c"] = st.table.cs.get(target, ck)
            elif not pin:
                seg["c"] = st.table.cs.get(target, ck)
            # Read in Bluebook order over an alternative: the alternative stays open for the next Id.
            return seg, ss, cut, (_Ante(target, alt=keep_alt) if keep_alt else target)
        return {"c": None, "amb": True, "raw": raw, "pin": pin, "sig": sig, "tail": tl, "f": "I"}, ss, pos2, None
    if m.group("supra"):
        after = SUPRA_AFTER_RE.match(t, m.end(), end)
        name, ns = _name_before(t, lo, m.start())
        if after and not name:
            sig, ss = _signal_before(t, lo, m.start())
            return {"rec": WS_RE.sub(" ", t[ss:after.end()])}, ss, after.end(), "#rec"
        if name and re.match(r"(?:Parts?|Sections?|[Nn]otes?|§)\s", name):
            # "Part II.A, supra": a cross-reference within the ruling.
            sig, ss = _signal_before(t, lo, ns)
            return {"rec": WS_RE.sub(" ", t[ss:m.end()])}, ss, m.end(), "#rec"
        if not name:
            return None
        key = st.table.lookup_name(name)
        raw_pin, pos = _id_pin(t, m.end(), end)
        pin = norm_pin(raw_pin)
        tl, pos = _tails(t, pos, end, st)
        sig, ss = _signal_before(t, lo, ns)
        if key:
            return {"c": canon_key(key), "pin": pin, "sig": sig, "tail": tl, "f": "P"}, ss, pos, canon_key(key)
        if TREATISE_NAME_RE.search(name):
            # "14B WRIGHT & MILLER, supra, § 3739": a treatise, kept word for word.
            tp = TREAT_SUPRA_PIN_RE.match(t, m.end(), end)
            ce = tp.end() if tp and not raw_pin else pos
            text = WS_RE.sub(" ", t[ns:ce]).strip()
            vm = re.search(r"(?<![\w])\d{1,2}[A-Z]?\s$", t[max(lo, ns - 5):ns])
            if vm:
                text = t[max(lo, ns - 5) + vm.start():ns] + text
                ns = max(lo, ns - 5) + vm.start()
                sig, ss = _signal_before(t, lo, ns)
            return {"lit": text, "sig": sig}, ss, ce, "#stat:" + text
        return {"c": None, "amb": True, "raw": WS_RE.sub(" ", t[ns:pos]), "pin": pin, "sig": sig, "tail": tl, "f": "P"}, ss, pos, None
    if m.group("rec"):
        mm = REC_MORE_RE.match(t, m.end(), end)
        ce = mm.end() if mm else m.end()
        cs = m.start()
        other = False
        od = OTHER_DOCKET_RE.search(t, max(lo, cs - 40), cs)
        if od:
            other = True
            name, ns = _name_before(t, lo, od.start())
            cs = ns if name else od.start()
            j = od.start()
            while j > lo and t[j - 1] in " ,":
                j -= 1
            if name:
                cs = ns
            else:
                k = t.rfind(",", max(lo, cs - 4), cs)
                cs = od.start()
            cd, ce2 = _court_paren(t, ce, end)
            if cd:
                ce = ce2
                tl, ce = _tails(t, ce, end, st)
        sig, ss = _signal_before(t, lo, cs)
        seg = {"rec": WS_RE.sub(" ", t[ss:ce]).strip()}
        if other:
            seg["other"] = 1
        return seg, ss, ce, "#rec" if not other else None
    if m.group("stat"):
        sig, ss = _signal_before(t, lo, m.start())
        text = WS_RE.sub(" ", m.group("stat")).strip()
        text = SPLIT_SECTION_RE.sub(r"\1\2", text)
        text = re.sub(r"^F\sED\.", "FED.", text)
        text = re.sub(r"(?<=R\.\s)C\sIV\.", "CIV.", text)
        text = re.sub(r"(?<=R\.\s)E\sVID\.", "EVID.", text)
        text = _code_type(text)
        tl, ce = _tails(t, m.end(), end, st)
        return _lit(text, sig, tl), ss, ce, "#stat:" + text
    if m.group("treat"):
        tm = TREAT_TAIL_RE.match(t, m.end(), end)
        ce = tm.end() if tm else m.end()
        # Volume and authors before the title: "10A Charles Alan Wright & Arthur R. Miller, Federal Practice ...".
        cs = m.start()
        j = cs
        while j > lo and t[j - 1] in " ,":
            j -= 1
        if j < cs:
            ns = name_start(t, lo, j)
            if ns < j:
                cs = ns
                vm = re.search(r"(?<![\w])\d{1,2}[A-Z]?\s$", t[max(lo, cs - 5):cs])
                if vm:
                    cs = max(lo, cs - 5) + vm.start()
        else:
            vm = re.search(r"(?<![\w])\d{1,2}[A-Z]?\s$", t[max(lo, cs - 5):cs])
            if vm:
                cs = max(lo, cs - 5) + vm.start()
        sig, ss = _signal_before(t, lo, cs)
        text = WS_RE.sub(" ", t[cs:ce]).strip()
        text = re.sub(r"(?<![\w.’'])([A-Z]) (?=[A-Z]{2,}\b)", r"\1", text)    # "C HARLES A. WRIGHT" (small capitals), not "MILLER’S FEDERAL"
        text = _treatise_type(text)
        tl, ce = _tails(t, ce, end, st)
        return _lit(text, sig, tl), ss, ce, "#stat:" + text
    return None


# Small capitals, as law reviews set codes, rules, and treatises ("FED. R. CIV. P. 56(a)", "LA. CIV. CODE ANN. art. 1927",
# "18B CHARLES A. WRIGHT & ARTHUR R. MILLER, FED. PRACTICE AND PROCEDURE"): a court document sets them in ordinary type.
_CAPS_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,12}(?![A-Za-z])")      # not a volume's letters ("7AA")
_CODE_CAPS = {"FED": "Fed", "CIV": "Civ", "CIVIL": "Civil", "EVID": "Evid", "APP": "App", "CRIM": "Crim", "BANKR": "Bankr",
              "PROC": "Proc", "PRO": "Pro", "LA": "La", "CODE": "Code", "ANN": "Ann", "STAT": "Stat", "REV": "Rev",
              "ART": "art", "ARTS": "arts"}
_TREAT_LOWER = {"AND", "OF", "THE", "IN", "ON", "FOR", "TO", "AT", "ED", "EDS", "VOL", "ET", "AL"}


def _code_type(text):
    """'FED. R. CIV. P. 56(a)' -> 'Fed. R. Civ. P. 56(a)'; 'L A. CIV. CODE ANN. ART. 1927' -> 'La. Civ. Code Ann. art. 1927'.
    Initials ('R.S.', 'U.S.C.', 'C.C.P.') stay."""
    text = re.sub(r"^L\sA\.", "LA.", text)
    return _CAPS_RE.sub(lambda m: _CODE_CAPS.get(m.group(0), m.group(0)), text)


def _treatise_type(text):
    """A treatise in small capitals in ordinary type, and the title of Wright & Miller as its title page gives it:
    '18B CHARLES A. WRIGHT & ARTHUR R. MILLER, FED. PRACTICE AND PROCEDURE § 4478.1' -> '18B Charles Alan Wright &
    Arthur R. Miller, Federal Practice and Procedure § 4478.1'."""
    if re.search(r"[A-Z]{4}", text):
        text = re.sub(r"(?<![\w.])([A-Z]) (?=[A-Z]{2,}\b)", r"\1", text)    # "C HARLES": small capitals spaced apart
        text = re.sub(r"(?<=[A-Z])([’'])S(?=[A-Z]{2})", r"\1S ", text)       # "MILLER’SFEDERAL": a space the PDF lost
        text = re.sub(r"(?<=[A-Z][’'])S(?![A-Za-z])", "s", text)
        text = _CAPS_RE.sub(lambda m: m.group(0).lower() if m.group(0) in _TREAT_LOWER and m.start() > 0
                            else m.group(0)[0] + m.group(0)[1:].lower(), text)
    text = re.sub(r"(?<![\w])Charles\sA\.\s(?=Wright\b)", "Charles Alan ", text)
    return re.sub(r"(?<![\w])Fed\.\sPractice\s(?:and|&)\sProcedure", "Federal Practice and Procedure", text)


def _lit(text, sig, tails, f=""):
    """A statute, rule, or treatise segment. Its parentheticals without a citation ("(4th ed. 2016)", "(emphasis
    added)") join the literal text; one that holds a citation, and any after it, stay tails for the renderer."""
    k = 0
    while k < len(tails) and isinstance(tails[k], str):
        text += " " + tails[k]
        k += 1
    seg = {"lit": text, "sig": sig}
    if f:
        seg["f"] = f
    if tails[k:]:
        seg["tail"] = tails[k:]
    return seg


def tokenize(text, table=None, prev=None):
    """One unit -> (segments, the last authority cited). prev is the authority before the unit in its source block:
    a key, '#rec' (the record), '#stat:<text>' (a statute or rule), or None. An Id. refers to it."""
    table = table if table is not None else Table()
    t = clean(text)
    st = _St(table, prev)
    segs = _scan(t, 0, len(t), st, top=True)
    _weigh(segs)
    _fix_pins(segs, t)
    return segs, st.prev


def keys_in(segs):
    """Every authority key a unit's segments cite, tails included, in order."""
    out = []

    def walk(items):
        for s in items:
            if isinstance(s, dict):
                if s.get("c"):
                    out.append(s["c"])
                for tl in s.get("tail", []):
                    if isinstance(tl, dict):
                        walk(tl.get("c", []))
                        walk(tl.get("x", []))
                if "x" in s:
                    walk(s["x"])
    walk(segs)
    return out


# ------------------------------------------------------------------------------------------------ authorities

def default_short(name):
    """Bluebook rule 10.9: the first party's name (the other party's when the first is a government or a common
    litigant), without the business words at its end."""
    n = WS_RE.sub(" ", name or "").strip()
    if not n:
        return ""
    if n.startswith(("In re ", "Ex parte ", "Matter of ")):
        lead, rest = n.split(" ", 2)[:2] if not n.startswith("In re ") else ("In re", n[6:])
        if n.startswith("Ex parte "):
            lead, rest = "Ex parte", n[9:]
        if n.startswith("Matter of "):
            lead, rest = "In re", n[10:]
        ws = re.sub(r"\([^()]*\)", " ", rest).split()
        if not ws:
            return n
        pick = []
        for w in ws:                  # the name's words up to a lower-case word, at most three: "In re Air Crash Disaster"
            if w[:1].islower() or len(pick) == 3:
                break
            pick.append(w.rstrip(","))
            if w.endswith(","):
                break
        while len(pick) > 1 and pick[-1].endswith(".") and pick[-1][:-1].lower() in ABBR:
            pick.pop()                # "In re Taxotere Prods." -> "In re Taxotere"
        return f"{lead} {' '.join(pick) or ws[0].rstrip(',')}"
    first = _lead_party(n)
    if " ex rel. " in first:
        first = first.split(" ex rel. ")[0]        # "Doe ex rel. Magee" -> "Doe"
    return _strip_business(first)


_STATE_NAMES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|"
                "Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|"
                "Montana|Nebraska|Nevada|New\\sHampshire|New\\sJersey|New\\sMexico|New\\sYork|North\\sCarolina|North\\sDakota|"
                "Ohio|Oklahoma|Oregon|Pennsylvania|Rhode\\sIsland|South\\sCarolina|South\\sDakota|Tennessee|Texas|Utah|Vermont|"
                "Virginia|Washington|West\\sVirginia|Wisconsin|Wyoming|Ala\\.|Ariz\\.|Ark\\.|Cal\\.|Colo\\.|Conn\\.|Fla\\.|"
                "Ga\\.|Ill\\.|Ind\\.|Kan\\.|Ky\\.|La\\.|Md\\.|Mass\\.|Mich\\.|Minn\\.|Miss\\.|Mo\\.|Mont\\.|Neb\\.|Nev\\.|N\\.J\\.|"
                "N\\.Y\\.|N\\.C\\.|N\\.D\\.|Okla\\.|Or\\.|Pa\\.|S\\.C\\.|S\\.D\\.|Tenn\\.|Tex\\.|Va\\.|Wash\\.|W\\.\\s?Va\\.|Wis\\.|Wyo\\.")
_GOV_RE = re.compile(r"^(?:United\sStates(?:\sof\sAmerica)?|U\.S\.A?\.?(?!\s(?:Bank|Bancorp|Fire|Fid\.|Fidelity|Specialty|Steel|Silica|Oil"
                     r"|Xpress|Airways|Foods|Home|Life|Pipe|Shipping|Sugar|Underwriters|Ins\.|Auto))|USA|State|Commonwealth|People|The\sState|"
                     r"(?:City|Town|Village|Vill\.|Parish|County|State|Cnty\.|Par\.)\sof\s|City\s(?:&|and)\s(?:Cnty\.|County)\sof\s|"
                     r"(?:Dist\.|District)\sof\sColumbia$|D\.C\.$|(?:" + _STATE_NAMES + r")$|"
                     r"F\.D\.I\.C\.$|FDIC$|Fed\.\sDeposit\sIns\.\sCorp\.$|E\.E\.O\.C\.$|S\.E\.C\.$|N\.L\.R\.B\.$|F\.T\.C\.$|I\.N\.S\.$|"
                     r"(?:Dep['’]t|Department|Bd\.|Board|Univ\.|University)\sof\s|"
                     r"(?:Comm['’]r|Commissioner|Sec['’]y|Secretary|Dir\.|Director|Att['’]y\sGen\.|Attorney\sGeneral)\b|EEOC$|NLRB$|SEC$|FTC$|"
                     r"[A-Z][\w.'’ ]{0,40}\s(?:Par\.|Parish)(?:\sGov['’]t|\sCouncil|\sSch\.\sBd\.|\sSchool\sBoard|\sSheriff['’]s\sOff\.)?$)")


def _is_gov(party):
    return bool(_GOV_RE.match(party.strip()))


def _strip_business(p):
    s = re.sub(r"\s?\([^()]*\)", "", p).strip(" ,")
    s = re.sub(r"(?:,\s?|\s)(?:Inc\.|LLC|L\.L\.C\.|Corp\.|Co\.|Ltd\.)\s?[-–]\s?\S.{0,60}$", "", s).strip(" ,")    # "D.R. Horton, Inc.-Gulf Coast"
    s = re.sub(r",?\s(?:et\sal\.?)$", "", s)
    for _ in range(4):
        t2 = re.sub(r"(?:,\s?|\s)(?:Inc\.?|Corp\.?|Co\.?|LLC|L\.L\.C\.?|Ltd\.?|L\.P\.?|LP|LLP|L\.L\.P\.?|N\.A\.?|S\.A\.?|P\.C\.?|PLC|Company|Corporation|Incorporated"
                    r"|PLLC|SpA|S\.p\.A\.|AG|A\.G\.|GmbH|N\.V\.|B\.V\.|SAS|S\.A\.S\.)$", "", s).strip(" ,")
        if t2 == s:
            break
        s = t2
    return s or p


def _judge_short(key, r, n, s, judge):
    """The short name the judge's own short forms give an authority when they name the other party, the judge's
    chambers writing no short form of the party rule 10.9 names (rule 10.9(a)(i) allows either party's name): Judge
    Barbier writes "SnoWizard" for S. Snow Mfg. Co. v. SnoWizard Holdings, Inc. in every ruling. The form is spelled as
    the full name spells it, and the court's short forms give it at least three times; "" otherwise."""
    if not judge or not r or not n or " v. " not in n or CONVENTIONAL.get(key):
        return ""
    chambers = r.get("sc") or {}
    mine = [x for x, ch in chambers.items() if judge in ch and x]
    lead = _lead_party(n)
    if not mine or not lead or any(_short_fits(x, lead) for x in mine):
        return ""
    first, second = n.split(" v. ", 1)
    other = second if _short_fits(s, first) or not _short_fits(s, second) else first
    counts = r.get("short") or collections.Counter()
    best, top = "", 0
    for x in mine:
        m = re.search(r"(?<![\w’'])" + re.escape(x) + r"(?![\w’'])", other, re.I)
        if not m or _is_gov(x):
            continue
        c = sum(v for k, v in counts.items() if k.lower() == x.lower())
        if c >= 3 and c > top:
            best, top = m.group(0), c
    return best


# The reporter's caption where most of the corpus's citations spell a party otherwise: the company in Lormand is "US
# Unwired" (565 F.3d 228), and 984 of the corpus's 1,373 full citations write "U.S. Unwired" (round 6, ILRL r12b6 3.2).
CAPTION_WORDS = {"565 F.3d 228": (("U.S. Unwired", "US Unwired"),)}


def _caption(key, name):
    for a, b in CAPTION_WORDS.get(key, ()):
        name = name.replace(a, b)
    return name


def authority(key, names=None, judge=None):
    """{"k", "n", "s", "p", "d"} for an authority, as best known: the name most of the corpus's full citations give it
    (spacing repaired), the short name judges use (short_names(); else Bluebook rule 10.9), the parenthetical (court
    and year, or court and exact date for Westlaw), and the docket number of a Westlaw citation (or a Louisiana
    public-domain citation). data/citations.json fills in what the texts read so far do not give. A key in a parallel
    reporter ("129 S. Ct. 1937", which a citation keeps when its pin has no page in the main reporter) has the main
    key's name and parenthetical, under its own key.

    names: the names one judge writes for the authority, a Counter of the name of each of the judge's full citations
    of it (the segments' "n") and of the names of the judge's short forms (Table.shorts). The judge's most common full
    name is used when the corpus holds it at least twice and it names the same parties as the corpus's ("Golden Rule
    Ins. Co. v. Lease" where most judges drop "Co."), and the judge's most common short name likewise. The name and the
    short name are then put in Bluebook form for citations (bluebook_cited())."""
    asked = key
    key = canon_key(key)
    r = _REG.get(key)
    n = s = p = d = ""
    clean = cited = False
    if r:
        n, clean = _pick_name(r["n"], r["short"], key, r.get("nc"), r.get("sc"))
        cited = bool(n)               # already in Bluebook form: a second pass would read 'John Hayward' (a vessel) as a person
        if r["p"]:
            p = _best_paren(r["p"], key)
        if r["d"]:
            d = next((x for x, _c in r["d"].most_common() if _DOCKET_OK_RE.fullmatch(WS_RE.sub(" ", x).strip())), "")
    cj = load_citations()["auth"].get(key)
    if not clean and cj and cj[0]:
        cn, dk = _cj_name(cj[0])
        if cn and (not n or (_well_formed(cn) and not _MALFORMED_RE.search(cn))):
            n, cited = cn, False      # the registry's only names hold words of another citation
        if dk and not d and is_db(key):
            d = dk
    if not p and cj and cj[2]:
        p = paren_text(cj[1], "", cj[2], key)
    if not p and is_db(key):
        p = split_key(key)[0]
    own_n, own_s = _judge_names(names, r, n)
    n = _caption(key, _own_state(bluebook_cited(own_n) if own_n else n if cited else bluebook_cited(n), p))
    lead = _lead_party(n)
    s = CONVENTIONAL.get(key) or own_s or _corpus_short(key, r, n, lead)
    if not s and r and r["short"]:
        for nm, _c in r["short"].most_common():
            if (not n or name_match(nm, n)) and (not lead or _short_fits(nm, lead)):
                s = nm
                break
    if not s:
        s = default_short(n)
    # A short form names the party without its business words ("Dura Pharms., 544 U.S. at 346", not "Dura Pharms.,
    # Inc."), whatever the judges' own short forms kept, and only words of the name ("Larocca", not "Lisa Larocca,
    # Plaintiff-Appellant").
    s = _short_form(_strip_business(s), n)
    n = _whole_first_party(n, s)
    if n and s and not _short_in(s, n):
        s = _short_form(_strip_business(default_short(n)), n) or s
    if n and s and not _short_words_in(s, n):
        # The judges' short form holds a word the full name does not: "In re Taxotere Prod. Liab. Litig." beside
        # "In re Taxotere (Docetaxel) Prods. Liab. Litig.", "Team II" beside "Team Contractors, L.L.C. v. Waypoint
        # Nola, L.L.C." (a numeral that needs a "hereinafter", rule 4.2(b)). Rule 10.9's form from the name is used.
        s2 = _short_form(_strip_business(default_short(n)), n)
        if s2 and _short_words_in(s2, n):
            s = s2
    s = _short_tail(s, n)
    s = _judge_short(key, r, n, s, judge) or s
    out = {"k": asked, "n": n, "s": s, "p": _bb_court(p), "d": _bb_docket(d) if is_db(key) else d}
    t = _caption(key, _textual(r, names, n) or "")
    if t and t != n:
        out["t"] = t              # the name in a textual sentence (rule 10.2.1(c)), where it differs
    return out


_INSURER_END_RE = re.compile(r"(?:\bIns\.|\bIndem\.|\bCas\.|\bMut\.|\bAssurance|\bSur\.|\bGuar\.|\bFid\.)$")


def _short_tail(s, n):
    """Rule 10.9's short name, whole: 'TIG Ins. Co.', not 'TIG Ins.' (an insurer's name does not end in its kind of
    business); 'Guillot', not 'Guillot ex rel. T.A.G.' (the party, not the one who sues for it, unless the party is a
    government: 'United States ex rel. Grubbs' is 'Grubbs')."""
    if not s or not n:
        return s
    m = re.match(r"^(.{2,60}?)\sex\srel\.?\s", s)
    if m and not _is_gov(m.group(1)):
        s = m.group(1)
    if _INSURER_END_RE.search(s):
        for party in n.split(" v. ", 1):
            m = re.match(re.escape(s) + r"\s(Co\.|Corp\.)(?=$|[\s,])", party)
            if m:
                return s + " " + m.group(1)
    return s


def _own_state(n, p):
    """Rule 10.2.1(f): in a decision of a state's own courts the state is "State" ("State v. Allen" (La. 2002), where
    the name read "State of La. v. Allen"); in any other court's, its name ("Hopwood v. Texas")."""
    m = re.match(r"([A-Z][a-z]{1,4}\.|N\.[A-Z]\.|S\.C\.|Ohio|Utah|Iowa)(?=\s|$)", p or "")
    full = _STATE_ABBR.get(m.group(1).lower()) if m and n else None
    if not full:
        return n
    st = " ".join(w.capitalize() for w in full.split())
    return " v. ".join("State" if x == st else x for x in n.split(" v. "))


SHORT_CHAMBERS = 3     # chambers that must use a short form naming another party ('Joiner') before the drafts do


def _corpus_short(key, r, n, lead):
    """The short name the corpus's short forms give an authority (short_names()), when it names the party rule 10.9
    names, or another party by the court's convention: the short form of at least SHORT_CHAMBERS chambers ('Joiner',
    'Allapattah'); not one judge's habit ('Killian' for Ramirez v. Killian)."""
    s = _SHORT.get(key) or ""
    if not s or not n or not lead or _short_fits(s, lead):
        return s
    sc_ = (r or {}).get("sc")
    if sc_ is None:
        return s                  # a registry from before chambers were counted
    if len(sc_.get(s, ())) >= SHORT_CHAMBERS:
        return s
    # Another short form the chambers give, naming the lead party ('Ramirez').
    sv = (r or {}).get("sv") or collections.Counter()
    for nm, _c in sv.most_common():
        if nm != s and name_match(nm, n) and _short_fits(nm, lead):
            return nm
    return ""


def _short_fits(nm, lead):
    """A short name of the party rule 10.9 names: words of that party ('Ramirez'), or that party whole where the reader
    cut its first words off the full name ('Columbia Gas Transmission' for 'Gas Transmission Corp.')."""
    st = _strip_business(fix_name(nm))
    if _short_in(st, lead):
        return True
    core = _strip_business(lead)
    if not core or not st.endswith(" " + core):
        return False
    extra = st[:-len(core) - 1].split()
    return 1 <= len(extra) <= 3 and all(w[:1].isupper() for w in extra) and not _is_gov(st)


def _whole_first_party(n, s):
    """The name with its first party whole when the reader cut its first words and the short name has them ('Gas
    Transmission Corp. v. Allied Chem. Corp.' with 'Columbia Gas Transmission')."""
    if not n or not s or " v. " not in n:
        return n
    first, rest = n.split(" v. ", 1)
    core = _strip_business(first)
    if core and s != core and s.endswith(" " + core):
        extra = s[:-len(core) - 1].split()
        if 1 <= len(extra) <= 3 and all(w[:1].isupper() for w in extra) and not _is_gov(s):
            return s[:-len(core)] + first + " v. " + rest
    return n


def _well_formed(nm):
    return " v. " in nm or nm.startswith(("In re ", "Ex parte ", "Matter of "))


# A name the corpus reader took with words of the citation before it ("(E.D. La. 2013), Canyon Supply & Logistics, LLC
# v. Max Fin., LLC, 2013 WL 2189956 (S.D. Tex. May 20, 2013), and Beechum v. Anointed Touch, Inc.").
_MALFORMED_RE = re.compile(r"^[(\d]|^(?:Use|Benefit)\s(?:and\s(?:Benefit|Use)\s)?of\s|^(?:[A-Z]{2,}\s){3,}(?=[A-Z][a-z])|^[A-Z][a-z]{1,4}\.\s?\d{4}\b|\d{4}\s?WL\s?\d|LEXIS|\(\S[^()]{0,40}\d{4}\)|,\sat\s\*|;\s|[“”\"]|\bC[Vv]-?\s?\d{2}-\d|,\sNos?\.\s?\d"
                           r"|^(?:LLC|L\.L\.C\.|Inc\.|Co\.|Corp\.|Ltd\.|L\.P\.)\s"
                           r"|^(?:Consider|See|Cf\.|Compare|Accord|But|Also|Citing|Quoting|Unlike|Following)\s")
_PERIOD_V_RE = re.compile(r"\b([A-Z][a-z]{2,})\.(?=\sv\.\s)")
_KEEP_PERIOD = {"calif", "advoc", "conf", "trib", "atty", "okl", "assn", "proj", "offc", "chap", "stud", "chi", "corp", "inc",
                "ltd", "bros", "cos", "assocs", "servs", "props", "sys", "prods", "invs", "mgmt"}


def _stray_period(w):
    """'Muslow. v.': a period the PDF put after a name (five letters or more, ending as words do), not after an
    abbreviation ('Conf.', 'Calif.', 'Bldgs.', 'Distr.')."""
    lw = w.lower()
    return (len(lw) >= 5 and re.search(r"[aeiouy][a-z]?$", lw) is not None and lw not in ABBR and lw not in _KEEP_PERIOD
            and lw + "." not in _TABLE_FORMS and lw not in ENTITY_FIX)
_DOCKET_OK_RE = re.compile(r"(?i)(?:[A-Za-z.\s]{0,24})?(?:[A-Z]{1,3}-)?\d[\d:\-–\sA-Za-z,&.]{0,40}")


_DOCKET_TAIL_RE = re.compile(r",\s(?:[A-Z]{1,3}-)?(?:\d{1,2}[-:])?C[Vv]-?\s?\d{2}[-\dA-Z]{0,24}$"
                             r"|(?i:,\s(?:civ(?:il)?\.?\s?a(?:ction)?\.?\s?)?(?:no\.?\s?)?\d{2}[-–]\d{2,5})$")     # ", CIV.A. 07-4833", ", 09–1674"


def _repair_name(nm):
    """The corpus's spellings of one name made one: 'Alfonzo -Larrain', 'L.L .C.', a state's name the PDF split
    ('Texas City, Tex as'), a docket number run into the name ('Champion v. Phaselink Util. Sols., LLC,
    SA-22-CV-00145-JKP'), "Ass'n." with a period."""
    nm = _DOCKET_TAIL_RE.sub("", nm)
    nm = re.sub(r",\sNos?\.?$", "", nm)
    nm = re.sub(r"\b([A-Z][a-z]{1,9}) ([a-z]{1,9})\b",
                lambda m: m.group(1) + m.group(2) if (m.group(1) + m.group(2)).lower() in T10 and m.group(1).lower() not in T10
                else m.group(0), nm)
    nm = re.sub(r"(?<=[’']n)\.(?=[\s,]|$)", "", nm)
    nm = _PERIOD_V_RE.sub(lambda m: m.group(1) if _stray_period(m.group(1)) else m.group(0), nm)
    nm = re.sub(r"(?<=[a-z]) -(?=[A-Z])|(?<=[a-z])- (?=[A-Z])", "-", nm)
    # "L.L .C." and "L. L.C." as a PDF splits them; a one-letter abbreviation before "R.R." or "S.S." is a word of its
    # own ("Fort Worth & W. R.R. Co.", round 6, BWA injunction 2.1, had printed "W.R.R. Co.")
    return re.sub(r"(?<=[A-Z]\.[A-Z]) (?=\.[A-Z]\.)|(?<=[A-Z]\.) (?=(?!R\.R\.|S\.S\.)[A-Z]\.[A-Z]\.)", "", nm)


_GOV_FIRST = {"united", "state", "states", "people", "commonwealth", "in", "re", "ex", "parte", "matter", "city", "parish", "county"}


def _group_of(nm):
    """The word that tells one case from another among a key's names: the first party's first word, or the second
    party's for a government or an In re name ('Wuluvarana v. Does 1-3' and 'Wuluvarana v. John Does' are one)."""
    parts = nm.split(" v. ", 1)
    for part in (parts[0], parts[-1]):
        for w in re.findall(r"[A-Za-z][A-Za-z’'&-]{2,}", part):
            if w.lower() not in _GOV_FIRST:
                return w.lower()
    return nm.lower()


def _pick_name(counter, shorts, key, nc=None, sc=None):
    """The name of an authority from the corpus's names for its key, in Bluebook form: the spellings that come to one
    form counted together ('Delta Concrete Products Co. Inc.' with 'Delta Concrete Prods. Co.'); the case most names
    and short forms agree on ('Wuluvarana v. Does 1-3', 2, with 'Wuluvarana v. Does', 1, over 'Tyson v. Coinbase
    Glob., Inc.', 2, a name read onto the key from the citation before it); then, among the spellings of that case
    (its other names, and a name that shares a party with it: 'John v. Deep E. Tex. ...' and 'Johnson v. Deep E. Tex.
    ...'), the one the most chambers write (nc: name -> chambers, from short_names()), so that one judge's template
    does not outvote the court, and never a spelling that drops words of another unless the court writes it so
    (NAME_CHAMBERS); then the most common form, the longest of equals. A name with words of another citation in it is
    used only when the key has no other."""
    merged = collections.Counter()
    junk = collections.Counter()
    ch = collections.defaultdict(set)
    for nm, c in counter.items():
        f = _repair_name(fix_name(nm))
        if not _well_formed(f) or len(f) > 160:
            continue
        b = bluebook_cited(f)
        (junk if _MALFORMED_RE.search(f) else merged)[b] += c
        if nc and nm in nc:
            ch[b] |= nc[nm]
    clean = bool(merged)
    merged = merged or junk
    if not merged:
        return "", False
    for a in sorted(merged, key=len, reverse=True):
        if a not in merged:
            continue
        b = next((b for b in merged if b != a and _given_names_of(a, b)), None)
        if b and _hyphen_given(a, b) and merged[a] > merged[b]:
            # A hyphenated given name that most of the court's citations keep stays, as the reporter's caption has it
            # (round 6, LMA remand 2.3: 'Vantage Drilling Co. v. Hsin-Chi Su', 102 of the corpus's 111 full citations).
            merged[a] += merged.pop(b)
            ch[a] |= ch.pop(b, set())
        elif b:                       # rule 10.2.1(g): 'Willard v. John A. Hayward' is 'Willard v. Hayward'
            merged[b] += merged.pop(a)
            ch[b] |= ch.pop(a, set())
    weight = dict(merged)
    groups = collections.Counter()
    for nm, w in weight.items():
        groups[_group_of(nm)] += w
    if shorts:
        for sn, c in shorts.items():
            g = _group_of(sn + " v. x") if " v. " not in sn else _group_of(sn)
            if g in groups:
                groups[g] += c / 2
    best = max(merged, key=lambda nm: (groups[_group_of(nm)], weight[nm], merged[nm], len(nm)))
    if ch:
        same = _spellings_of(best, merged)
        nch = {nm: len(ch.get(nm, ())) for nm in same}
        # A spelling that drops words of another ('Basinkeeper v. Bostick', 'Collins v. Witter') is a reading the
        # reader cut, unless it is the court's own form: more chambers write it, and at least NAME_CHAMBERS ('Perez
        # v. Barnhart' over "Commissioner's. Perez v. Barnhart", 'Vantage Drilling Co. v. Su' over '... v. Hsin-Chi Su').
        keep = [x for x in same if not any(y != x and _word_superset(y, x) and _cut_of(y, x)
                                           and not (nch[x] >= NAME_CHAMBERS and nch[x] > nch[y]) for y in same)] or same
        vote = _party_votes(same, ch, sc)
        best = max(keep, key=lambda nm: (vote.get(nm, 0), nch[nm], weight[nm], merged[nm], len(nm)))
    return best, clean


def _cut_of(full, base):
    """base is full with words lost at the start or the end of a party, the way the reader cuts a name ('Basinkeeper v.
    Bostick', 'Collins v. Witter'); not with a word inside a party ('State Farm Fire & Cas. Co.' beside '... Cas. Ins.
    Co.', 'Sup. Ct. of State of La.' beside '... of the State of La.'), which is a spelling of the name."""
    pf, pb = _parties(full), _parties(base)
    if len(pf) != len(pb):
        return True
    inner = 0
    for x, y in zip(pf, pb):
        fx, by = _norm_words(x), _norm_words(y)
        if fx == by:
            continue
        if not by or not (fx[:len(by)] == by or fx[-len(by):] == by):
            inner += len(fx) - len(by)
    # One word inside a party is a spelling; more ('Gen. Motors Corp.' beside 'Gen. Motors Acceptance Corp. of Ind.',
    # 'Hous. Auth. of Slidell' beside '... of City of Slidell') is a name cut short.
    return inner != 1


def _spellings_of(best, names):
    """The names among names that are spellings of best's case: its group's, and those that share a party with one of
    them ('Johnson v. Deep E. Tex. Reg’l ...' through 'Johnson v. Deep E. Tex. Reg. ...' to 'John v. Deep E. Tex. Reg.
    ...'), in the order of names."""
    info = {}
    for nm in names:
        ps = _parties(nm)
        info[nm] = (_group_of(nm), [tuple(_norm_words(x)) for x in ps] if len(ps) == 2 else None)

    def related(a, b):
        (ga, pa), (gb, pb) = info[a], info[b]
        return ga == gb or (pa is not None and pb is not None
                            and any(x == y and len("".join(x)) >= 4 for x, y in zip(pa, pb)))
    got = {best}
    todo = [best]
    while todo:
        x = todo.pop()
        for nm in names:
            if nm not in got and related(nm, x):
                got.add(nm)
                todo.append(nm)
    return [nm for nm in names if nm in got]


def _party_votes(names, ch, sc=None):
    """Each name's chambers counted party by party: a party's spelling has the chambers of every name that spells it so,
    and of every short form that begins it (sc: short -> chambers). 'Johnson v. Deep E. Tex. Reg. Narcotics ...', 2
    chambers, and 'Johnson v. ... Reg’l ...', 2, outvote 'John v. ... Reg. ...', 2, and 'John v. ... Reg’l ...', 1,
    on the plaintiff's name. Names of different shapes ('In re X' beside 'X v. Y') are not compared this way."""
    parts = {nm: _parties(nm) for nm in names}
    if len({len(v) for v in parts.values()}) != 1:
        return {}
    k = len(next(iter(parts.values())))
    shorts = [(_norm_words(x), c) for x, c in (sc or {}).items() if c]
    words = {nm: [_norm_words(x) for x in parts[nm]] for nm in names}
    votes = {}
    for nm in names:
        total = 0
        for i in range(k):
            w = words[nm][i]
            got = set()
            for other in names:
                if words[other][i] == w:
                    got |= ch.get(other, set())
            spellings = {tuple(words[x][i]) for x in names}
            for sw, c in shorts:          # a short form that begins only this spelling ('Johnson'; not 'Nishimatsu')
                if sw and w[:len(sw)] == sw and sum(1 for x in spellings if list(x[:len(sw)]) == sw) == 1:
                    got |= set(c)
            total += len(got)
        votes[nm] = total
    return votes


NAME_CHAMBERS = 3      # chambers that must write a name that drops words of another before it is used


def _word_superset(full, base):
    """Every word of base is a word of full, and full has more ('Atchafalaya Basinkeeper v. Bostick' over
    'Basinkeeper v. Bostick'); 'et al.' and the like are not words of a name."""
    fw, bw = collections.Counter(_norm_words(full)), collections.Counter(_norm_words(base))
    if not bw or any(fw[w] < c for w, c in bw.items()) or sum(fw.values()) <= sum(bw.values()):
        return False
    extra = set(fw - bw)
    # Not words of a name: 'et al.'; nor 'State of' (rule 10.2.1(f): 'Hulsey v. Texas' is not a cut 'Hulsey v. State of Texas').
    # An inner "the" alone is a word of the name ('Sup. Ct. of the State of La.').
    if extra & {"et", "al", "dba", "aka", "fka", "nka"}:
        return False
    if extra <= {"state", "of", "the", "commonwealth", "people"} and extra & {"state", "commonwealth", "people"}:
        return False
    # Nor a phrase of place, which rule 10.2.1(f) leaves out: 'Franchise Tax Bd. of the State of Cali. v. Constr. Laborers
    # Vacation Tr. for S. Cali.' (Judge Africk's form) adds no word to 'Franchise Tax Bd. v. Constr. Laborers Vacation Tr.'.
    places = {w for w in extra if _place_word(w)}
    return not (places and extra & _PLACE_PREPS and extra <= places | _PLACE_LINKS)


_PLACE_PREPS = {"of", "for", "in"}
_PLACE_LINKS = _PLACE_PREPS | {"the", "state", "commonwealth", "s", "n", "e", "w", "southern", "northern", "eastern", "western"}


def _place_word(w):
    """A state's name or an abbreviation of it, the table's or a judge's own: 'cal', 'cali', 'calif', 'tex'."""
    return len(w) >= 2 and (w in _STATE_LETTERS or (len(w) >= 3 and any(st.startswith(w) for st in T10 if " " not in st)))


def _parties(nm):
    return nm.split(" v. ", 1) if " v. " in nm else [nm]


def _norm_words(t):
    return re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", (t or "").lower()))      # "Fed’l" is one word, not "Fed" and "l"


def _same_party(a, b):
    """Two names of one case: one party the same, word for word, the other differing ('John v. Deep E. Tex. Reg’l
    Narcotics Trafficking Task Force' and 'Johnson v. Deep E. Tex. ...')."""
    pa, pb = _parties(a), _parties(b)
    if len(pa) != 2 or len(pb) != 2:
        return False
    return any(_norm_words(x) == _norm_words(y) and len(_norm_words(x)) >= 1 and len("".join(_norm_words(x))) >= 4
               for x, y in zip(pa, pb))


def _adds_given(a, b):
    """Name a is name b with a person's given names before one party's surname ('Vantage Drilling Co. v. Hsin-Chi Su'
    and 'Vantage Drilling Co. v. Su'), every other party the same."""
    pa, pb = _parties(a), _parties(b)
    if len(pa) != len(pb):
        return False
    diff = [(x, y) for x, y in zip(pa, pb) if x != y]
    if len(diff) != 1:
        return False
    x, y = diff[0]
    if not re.fullmatch(r"[A-Z][\w’'-]{1,30}(?:,?\s(?:Jr\.|Sr\.|II|III|IV))?", y) or not x.endswith(" " + y):
        return False
    extra = x[:-len(y) - 1].split()
    return (1 <= len(extra) <= 3 and all(re.fullmatch(r"[A-Z][a-z’'-]{1,20}(?:-[A-Z][a-z]{1,20})?|[A-Z]\.", w) for w in extra)
            and not any(w.lower().strip(".") in BUSINESS_WORDS or _table_word(w) for w in extra))


_HYPHEN_GIVEN_RE = re.compile(r"[A-Z][a-z]{1,10}-[A-Z][a-z]{1,10}")


def _given_names_of(a, b):
    """Name a is name b with an individual's given names before the surname that one party of b is ('v. Hsin-Chi Su',
    'v. John A. Hayward' beside 'v. Su', 'v. Hayward'): words a given-name list holds, a hyphenated given name, or
    initials; not 'Morgan Stanley Dean Witter' beside 'Witter', or 'Atchafalaya Basinkeeper' beside 'Basinkeeper'."""
    if not _adds_given(a, b):
        return False
    pa, pb = _parties(a), _parties(b)
    x, y = next((x, y) for x, y in zip(pa, pb) if x != y)
    extra = x[:-len(y) - 1].split()
    if y.lower().strip(".") in BUSINESS_WORDS or _table_word(y):
        return False
    named = [w for w in extra if not re.fullmatch(r"[A-Z]\.", w)]
    return bool(named) and all(w.lower() in GIVEN or _HYPHEN_GIVEN_RE.fullmatch(w) for w in named)


def _hyphen_given(a, b):
    """The given names name a adds to name b (_given_names_of()) hold a hyphenated one ('Hsin-Chi Su')."""
    x, y = next((x, y) for x, y in zip(_parties(a), _parties(b)) if x != y)
    return any(_HYPHEN_GIVEN_RE.fullmatch(w) for w in x[:-len(y) - 1].split())


def _texts_of(r, form):
    """How many opinion texts write an authority's name in this Bluebook form (its readings when the registry has no
    text counts: a registry from before short_names() counted texts)."""
    if not r:
        return 0
    src = r.get("nt") or r["n"]
    total = 0
    for raw, c in src.items():
        f = _repair_name(fix_name(raw))
        if _well_formed(f) and bluebook_cited(f) == form:
            total += c
    return total


def _adds_words(full, base):
    """The judge's name holds every word of the corpus's name and more (rule 10.2.1(g) given names aside): 'Golden Rule
    Ins. Co. v. Lease' over 'Golden Rule Ins. v. Lease', not 'Matsushita Elec. Indus. v. Zenith Radio Corp.' over the
    name with 'Co.'."""
    return _word_superset(full, base) and not _adds_given(full, base)


def _spelling_of(a, b):
    """Names a and b have the same words, one or two spelled otherwise: 'p' when only stops, commas, and spacing differ
    ('US' and 'U.S.', 'Inc.' and ', Inc.'), 'l' when letters do ('Saint' and 'Sant'); '' for a word more or less
    ('Cas. Co.' and 'Cas. Ins. Co.') or a different word."""
    wa, wb = a.split(), b.split()
    if len(wa) != len(wb) or a == b:
        return ""
    diff = [(x, y) for x, y in zip(wa, wb) if x != y]
    if len(diff) > 2:
        return ""
    kind = "p"
    for x, y in diff:
        if re.sub(r"[^A-Za-z0-9]", "", x) == re.sub(r"[^A-Za-z0-9]", "", y):
            continue
        lx, ly = _letters(x), _letters(y)
        if not lx or not ly or lx[0] != ly[0] or difflib.SequenceMatcher(None, lx, ly).ratio() < 0.75:
            return ""
        kind = "l"
    return kind


def _chambers_of(r, form):
    """How many chambers write an authority's name in this Bluebook form (nc: name -> chambers, from short_names())."""
    got = set()
    for raw, ch in ((r or {}).get("nc") or {}).items():
        f = _repair_name(fix_name(raw))
        if _well_formed(f) and bluebook_cited(f) == form:
            got |= set(ch)
    return len(got)


def _lead_party(n):
    """The party a short form names (rule 10.9): the first, unless it is a government or a common litigant (then the
    second, or the relator of 'United States ex rel. Grubbs'); an In re name whole."""
    n = n or ""
    if n.startswith(("In re ", "Ex parte ")):
        return n
    parts = n.split(" v. ", 1)
    first = parts[0]
    m = re.match(r"^(.{2,60}?)\sex\srel\.\s(.+)$", first)
    if m and _is_gov(m.group(1)):
        return m.group(2)
    if len(parts) == 2 and _is_gov(first) and not _is_gov(parts[1]):
        return parts[1]
    return first


def _judge_names(names, r, n):
    """(full name, short name) the judge writes for an authority, each '' when the corpus's is to be used. The judge's
    full name only when it holds every word of the corpus's name and adds to it, and the corpus holds it at least three
    times ('Golden Rule Ins. Co. v. Lease' where the corpus's name drops 'Co.'); a name that drops a word, spells one
    otherwise ('Cites Serv.', 'Greenburg'), or only stops it otherwise ('Bell. Atl.') gives way to the corpus's. The
    judge's short name only when it is a part of the name of the party rule 10.9 names ('Coleman', not 'Hous. Indep.
    Sch. Dist.' from a citation whose first party the reader cut off)."""
    if not names:
        return "", ""
    full = short = ""
    total = sum(names.values())
    for i, (raw, c) in enumerate(sorted(names.items(), key=lambda x: (-x[1], -len(x[0])))):
        nm = _repair_name(fix_name(raw))
        if not _well_formed(nm) or len(nm) > 160:
            continue
        form = bluebook_cited(nm)
        if not n:
            if c >= 2 or _texts_of(r, form) >= 2:
                full = nm
                break
            continue
        if form == n or not (name_match(nm.split(" v. ")[0], n) or name_match(nm.split(" v. ")[-1], n)):
            continue
        if _adds_words(form, n) and _texts_of(r, form) >= 3:
            full = nm
            break
        # The judge's own spelling of the same words ('Saint Annes Dev. Co.' where the corpus has 'Sant Annes', 'US
        # Unwired'), written in nearly every citation the judge gives it, and a spelling the court writes too: in as
        # many texts as the corpus's, or by NAME_CHAMBERS chambers ('Cites Serv.', one judge's slip, gives way).
        kind = _spelling_of(form, n) if i == 0 and c >= 2 and c >= 0.8 * total else ""
        tf = _texts_of(r, form) if kind else 0
        if kind == "p" and tf >= 3 and (tf >= _texts_of(r, n) or _chambers_of(r, form) >= NAME_CHAMBERS):
            full = nm                 # only stops and commas differ ('US Unwired', 'Brown & Root Inc.')
            break
        if kind == "l" and tf >= 3 and tf >= 2 * _texts_of(r, n):
            full = nm                 # a letter differs: the corpus's texts spell it the judge's way twice as often
            break
    base = bluebook_cited(full) if full else n
    lead = _lead_party(base)
    for raw, c in sorted(names.items(), key=lambda x: (-x[1], -len(x[0]))):
        nm = fix_name(raw)
        if not nm or _well_formed(nm) or len(nm) > 60:
            continue
        if base and lead and name_match(nm, base) and _short_fits(nm, lead) and nm != base:
            short = nm
            break
    return full, short


def _letters(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


_ROMAN = {"i", "ii", "iii", "iv", "v", "vi"}


def _short_in(short, full):
    """Every word of the short name is a word of the full name: the abbreviations of both forms compared, a plural
    with its singular ('Life Partners' in 'Life Partner Holdings'), and a numeral the judge gives one of two cases
    ('Volkswagen I') allowed."""
    def toks(t):
        return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", t.lower())}
    fw = toks(bluebook_cited(full)) | toks(full)
    sw = toks(_abbrev_cited(short) if " " in short else short) - _ROMAN
    return bool(sw) and sw <= fw


def _short_words_in(short, full):
    """Every word of the short name, as printed, is a word of the full name as printed (no plural for singular, no
    numeral the name does not hold), so the short form a draft prints repeats the full citation's words."""
    return set(re.findall(r"[a-z0-9]+", short.lower())) <= set(re.findall(r"[a-z0-9]+", full.lower()))


def _short_form(s, n):
    """The short name in Bluebook form and in the full name's own spelling: 'Snowizard' -> 'SnoWizard' when the full
    name writes it so; no dangling '&', 'of', 'the' at the end ('Guy Carpenter &'), no party role ('Plaintiff-
    Appellant')."""
    s = _ROLE_TAIL_RE.sub("", _repair_name(WS_RE.sub(" ", s or "").strip(" ,"))).strip(" ,")
    for _ in range(4):
        cut = next((j for j in (" &", " and", " of", " the", " for", " in", " v.") if s.endswith(j)), "")
        if not cut:
            break
        s = s[:-len(cut)].strip(" ,")
    if s.startswith(("In re ", "Ex parte ")):
        lead = "In re " if s.startswith("In re ") else "Ex parte "
        rest = s[len(lead):]
        s = lead + (_abbrev_cited(rest) if " " in rest else rest)
    elif " " in s:
        s = _NAT_RE.sub("Nat'l", _abbrev_cited(s))
    if n and s:
        m = re.search(r"(?<![\w])" + re.escape(s) + r"(?![\w])", n, re.I)
        if m and m.group(0) != s:
            s = m.group(0)
    return s.replace("'", "’")


# ---- Bluebook rule 10 for the names of cited authorities (the judges' own forms vary).
# Table T6 words the table above lacks, and forms judges write that T6 spells otherwise.
T6_MORE = {"blvd": "Blvd.", "rights": "Rts.", "research": "Rsch.", "companies": "Cos.", "solutions": "Sols.", "solution": "Sol.",
           "telecommunications": "Telecomms.", "immigration": "Immigr.", "estate": "Est.", "court": "Ct.", "group": "Grp.",
           "trust": "Tr.", "accident": "Acc.", "conference": "Conf.", "productions": "Prods.", "labor": "Lab.", "justice": "Just.", "family": "Fam.", "judicial": "Jud.", "attorney": "Att'y", "east": "E.",
           "west": "W.", "north": "N.", "south": "S.", "exports": "Exps.", "regulatory": "Regul.", "regulation": "Regul.",
           "magazine": "Mag."}
T6_FIX = {"cty.": "Cnty.", "insur.": "Ins.", "admins.": "Adm'rs", "refin.": "Ref.", "intern.": "Int'l", "invest.": "Inv.", "atty.": "Att'y",
          "assn.": "Ass'n", "assoc.": "Ass'n", "okl.": "Okla.", "mgt.": "Mgmt.", "explor.": "Expl.", "reins.": "Reinsurance",
          "lit.": "Litig.",       # "In re Cobalt Int'l Energy, Inc. Sec. Lit." (Judge Morgan)
          "aus.": "Austin"}      # T10 does not abbreviate Austin ("Univ. of Tex. at Austin")
# Table T10.1 cities, abbreviated in a citation inside a longer name ("Coleman v. Hous. Indep. Sch. Dist."), not when the
# city is the party ("City of Houston") or the name's last word.
T10_CITY = {"baltimore": "Balt.", "boston": "Bos.", "chicago": "Chi.", "dallas": "Dall.", "houston": "Hous.",
            "los angeles": "L.A.", "new york city": "N.Y.C.", "philadelphia": "Phila.", "phoenix": "Phx.", "san francisco": "S.F."}
# "Nat." is T6's "Natural" ("Pioneer Nat. Res."); before these words it is Westlaw's "National" ("Whitney Nat. Bank").
_NAT_RE = re.compile(r"\bNat\.(?=\s(?:Bank|Bancorp|Ass[’']n|Union|Life|Fire|Indem\.|Ins\.|Football|Collegiate|Guard|Westminster|Sec\.|"
                     r"Cas\.|Gen\.|Bd\.|Lab\.|Ret\.|R\.R\.|Ry\.|Fed[’']n|Council|Org\.|Ctr\.|Oilwell|Westminster)(?![a-z]))")
_DESIGNATION_RE = re.compile(r",?\s(?:Inc\.|LLC|L\.L\.C\.|Ltd\.|L\.P\.|LP|LLP|L\.L\.P\.|N\.A\.|S\.A\.|P\.C\.|PLC)$")
# Rule 10.2.1(h): "Inc.", "Ltd.", and the like go only when the name also holds a word the rule names as marking a
# business firm ("Ass'n", "Bros.", "Co.", "Corp.", "R.R."; "Cos." and "Ry." are their kin). "Ins." is not one:
# "Monkton Ins. Servs., Ltd. v. Ritter" keeps "Ltd." (Judge St. John's Rule 12(b)(2) rulings).
_BUSINESS_MARK_RE = re.compile(r"(?<![\w.’'])(?:Co\.|Cos\.|Corp\.|Ass['’]n|Bros\.|R\.R\.|Ry\.)(?=[\s,]|$)")
_DESCRIPTIVE_RE = re.compile(r"(?i),?\s(?:individually\s)?as\s(?:the\s)?(?:(?:indenture|successor|owner|sole)\s)?(?:(?:trustee|administrat\w{1,4}|executor|executrix|"
                             r"next\sfriend|(?:legal|personal)\srepresentative|receiver|(?:natural\s)?tutor|tutrix|curator)\b"
                             # the abbreviated forms (T6): "Deutsche Bank Nat'l Tr. Co. as Tr. of Holders of ..."
                             r"|(?:Tr|Trs|Adm['’]r|Adm['’]x|Ex['’]r|Ex['’]x)\.(?=[\s,]|$)).*$")
_CITY_STATE_RE = re.compile(r"^((?:City|Town|Village|County|Cnty\.|Parish|Par\.|City\s(?:&|and)\s(?:Cnty\.|County))\sof\s[^,]{2,40}|[A-Z][^,]{1,40}\s(?:Cnty\.|County|Par\.|Parish))"
                            r",\s(?:State\sof\s)?([A-Z][A-Za-z.]{1,12}(?:\s[A-Z][a-z]+)?)$")
_ROLE_TAIL_RE = re.compile(r",\s(?:Plaintiffs?|Defendants?|Appellants?|Appellees?|Petitioners?|Respondents?|Intervenors?)"
                           r"(?:[-–](?:Appellants?|Appellees?|Petitioners?|Respondents?|Cross-Appellants?|Cross-Appellees?))?\.?$")


def _city_next(ws, j):
    """The word at j is 'City': a state's name before it is the city's name ('City of Texas City', 'Kansas City')."""
    return j < len(ws) and ws[j].rstrip(",;)") == "City"


def _abbrev_cited(p):
    """The words of a party's name that tables T6 and T10 abbreviate in citations ('Pharmaceuticals' -> 'Pharms.',
    'Kroger Texas' -> 'Kroger Tex.', 'United States District Court' -> 'U.S. Dist. Ct.'); words already abbreviated
    and lower-case words stay, but 'and' becomes '&'. A vessel's name ('M/V Trust Me II') stays as written."""
    vm = re.search(r"(?:^|\s)(?:M/V|M/T|F/V|S/V|Vessel|Barge|Tug|the\svessel)\s", p)
    if vm:
        return _abbrev_cited(p[:vm.start()]) + p[vm.start():] if vm.start() else p
    ws = p.split(" ")
    out = []
    i = 0
    while i < len(ws):
        w = ws[i]
        core = w.rstrip(",;)")
        tail = w[len(core):]
        lead = "(" if core.startswith("(") else ""
        core = core[len(lead):]
        lw = core.lower()
        if lead:                         # "(Mississippi Plaintiffs)" -> "(Miss. Plaintiffs)"
            ab = T6_MORE.get(lw) or T6.get(lw) or T10.get(lw) if core[:1].isupper() and lw != "and" else None
            out.append(lead + (ab or core) + tail)
            i += 1
            continue
        if i + 1 < len(ws):
            nxt = ws[i + 1].rstrip(",;")
            two = lw + " " + nxt.lower()
            if two == "united states" and i + 2 < len(ws) and ws[i + 2][:1].isupper():
                out.append("U.S." + ws[i + 1][len(nxt):])     # "U.S. Postal Serv."; not "United States ex rel."
                i += 2
                continue
            if two in T10 and core[:1].isupper() and len(ws) > 2 and not _city_next(ws, i + 2):
                out.append(T10[two] + ws[i + 1][len(nxt):])
                i += 2
                continue
        city = next((c for c in sorted(T10_CITY, key=len, reverse=True)
                     if " ".join(x.rstrip(",;)") for x in ws[i:i + len(c.split())]).lower() == c), None)
        if city and core[:1].isupper() and core[1:2].islower():
            k = i + len(city.split())
            prev = ws[i - 1].rstrip(",;)") if i else ""
            if (k < len(ws) and ws[k - 1] == ws[k - 1].rstrip(",;)") and ws[k][:1].isupper()
                    and not (prev[:1].isupper() and prev not in ("v.",) and not prev.endswith("."))
                    and ws[k].rstrip(",;)") not in ("City", "Cnty.", "Cty.", "County", "Par.", "Parish", "Twp.", "Township")
                    and prev not in ("of", "at", "in")):
                out.append(T10_CITY[city])
                i = k
                continue
        if lw == "and" and i > 0:
            out.append("&" + tail)
        elif (core[:1].isupper() and (lw in T6 or lw in T6_MORE) and lw != "and"
              and (lw != "justice" or (i > 0 and ws[i - 1] in ("of", "Crim.", "Criminal")))):     # "Dep't of Just."; not "James C. Justice Cos."
            out.append((T6_MORE.get(lw) or T6[lw]) + tail)
        elif core[:1].isupper() and lw in T10 and not _city_next(ws, i + 1):
            out.append(T10[lw] + tail)
        elif lw == "reg." and core[:1].isupper() and i + 1 < len(ws) and ws[i + 1][:1].isupper():
            out.append("Reg'l" + tail)       # a judge's "Reg." for Regional before the body it names (T6: Reg'l)
        elif T6_FIX.get(lw):
            out.append(T6_FIX[lw] + tail)
        else:
            out.append(w)
        i += 1
    return " ".join(out)


def _cited_party(p):
    p = WS_RE.sub(" ", p).strip(" ,")
    p = re.sub(r",?\s?et\.?\s?al\.?$", "", p).strip(" ,")       # rule 10.2.1(a): "Inc., et al", "Inc.,et al"
    p = _ROLE_TAIL_RE.sub("", p).strip(" ,")
    p = _US_REL_RE.sub("U.S. ex rel. ", p)               # rule 10.2.1(b): "U.S. for Use & Benefit of Portland Constr. Co."
    p = re.sub(r"^U\.S\.(?:A\.?)?(?:\sof\sAm(?:\.|erica))?(?=$|\sex\srel\.)", "United States", p)   # rule 10.2.2: "U.S. ex rel. Willard"
    p = re.sub(r"(?<=[A-Za-z.] )R\.\s(?=Co\.)", "R.R. ", p)          # T6 "Railroad": "Ill. Cent. R. Co." -> "Ill. Cent. R.R. Co."
    p = _DESCRIPTIVE_RE.sub("", p).strip(" ,")
    sur = _person(p) if len(p.split()) <= 3 and not any(_table_word(w) for w in p.split()) else None
    if sur and not re.fullmatch(r"[A-Z]\.?", sur):
        return sur                                       # rule 10.2.1(g): "Lisa Larocca" -> "Larocca"; not "Victoria W."
    p = re.sub(r"^United\sStates\sof\sAmerica$", "United States", p)
    # rule 10.2.1(f): "of America" after "United States" goes ("Trading U.S. of Am. Co."); "Home Depot U.S.A., Inc." stays.
    p = re.sub(r"\b(U\.S\.|United\sStates)\s(?:of\s)?Am(?:\.|erica)(?=[\s,]|$)", r"\1", p)
    p = _state_party(p)
    p = _AGENCY_DOTS_RE.sub(lambda m: m.group(0).replace(".", ""), p)    # rule 6.1(b): "E.E.O.C." -> "EEOC"
    p = _CONST_RE.sub("Constr.", p)                      # T6 "Construction" is "Constr."; "Const." is "Constitution"
    p = re.sub(r"^The\s(?=[A-Z])", "", p)                # rule 10.2.1(d)
    p = re.sub(r"(?i)\s(?:on\sbehalf\sof|o/b/o)\s", " ex rel. ", p)
    m = _CITY_STATE_RE.match(p)
    if m and m.group(2).lower() in set(T10) | {v.lower() for v in T10.values()} | {"calif.", "tx", "la"}:
        p = m.group(1)                                   # rule 10.2.1(f): "City of Fort Worth, Texas" -> "City of Fort Worth"
    if " " in p and not re.match(r"^(?:State|Commonwealth|People|Republic|Territory)\sof\s", p):
        p = _abbrev_cited(p)
    p = re.sub(r",\s&\s", " & ", p)                      # "Sheehan, Young, & Culp" -> "Sheehan, Young & Culp"
    p = _NAT_RE.sub("Nat'l", p)
    if " ex rel. " in p:                                 # the relator's name keeps its own designation: rule
        a, b = p.split(" ex rel. ", 1)                   # 10.2.1(h) read for each ("Indus. Lumber Co., Inc." -> "Co.")
        return _business_tail(a) + " ex rel. " + _business_tail(b)
    return _business_tail(p)


_US_REL_RE = re.compile(r"(?i)^(?:U\.S\.A?|United\sStates)(?:\sof\sAm(?:\.|erica))?,?\s(?:for\s(?:&|and)\s(?:ex\srel\.|on\sbehalf\sof)|"
                        r"(?:for\s)?(?:the\s)?(?:use\s(?:(?:&|and)\s)?(?:benefit\s)?|benefit\s)of|f/u/b/o|o/b/o|on\sbehalf\sof)\s(?=[A-Z])")
_AGENCY_DOTS_RE = re.compile(r"^(?:E\.E\.O\.C|S\.E\.C|N\.L\.R\.B|F\.D\.I\.C|F\.T\.C|F\.C\.C|F\.E\.R\.C|E\.P\.A|I\.R\.S|F\.E\.M\.A)\.$")
_CONST_RE = re.compile(r"\bConst\.(?=,?\s(?:Co\.|Corp\.|Inc\.|LLC|L\.L\.C\.|Ltd\.|Grp\.|Servs?\.|Mgmt\.|Indus\.|&|Contractors|Specialties)(?=[\s,]|$))")


def _state_party(p):
    """Rule 10.2.1(f) and 10.2.2: a state that is a party is named in full, without 'State of' ('Hopwood v. State of
    Tex.' and 'Briggs v. Miss.' are 'Hopwood v. Texas' and 'Briggs v. Mississippi')."""
    q = re.sub(r"^(?:State|Commonwealth|People)\sof\s", "", p)
    full = _STATE_ABBR.get(q.lower()) or (q.lower() if q.lower() in T10 else None)
    if not full or q == p and q.lower() in T10:
        return p
    return " ".join(w.capitalize() for w in full.split())


def _table_word(w):
    """A word tables T6 and T10 abbreviate, or one of their abbreviations ('School', 'Sch.', 'Tex.'); initials do not
    count."""
    lw = w.lower().strip(",")
    return len(lw) > 2 and (lw.strip(".") in T6 or lw.strip(".") in T6_MORE or lw.strip(".") in T10 or lw in _TABLE_FORMS)


def _business_tail(p):
    """Rule 10.2.1(h): 'Inc.' and the like go when 'Co.', 'Corp.', and the like already mark a business ('Monsanto, Co.'
    -> 'Monsanto Co.'; 'Am. River Transp., Co., LLC' -> 'Am. River Transp. Co.')."""
    p = re.sub(r"(?<=[a-z.]),\s(?=Co\.(?:[\s,]|$))", " ", p)
    if _BUSINESS_MARK_RE.search(p):
        for _ in range(3):
            q = _DESIGNATION_RE.sub("", p).strip(" ,")
            if q == p or not _BUSINESS_MARK_RE.search(q):
                break
            p = q
    return p


def bluebook_cited(name):
    """A cited authority's name in Bluebook form for citations (rule 10.2): 'Matter of' as 'In re', 'on behalf of'
    as 'ex rel.', T6 and T10 abbreviations, no business designation after 'Co.' or 'Corp.' (rule 10.2.1(h)), no
    state after a city (rule 10.2.1(f)), no descriptive phrase ('as trustee for ...'), single capitals the PDF spaced
    ('R J R') joined, and typographic apostrophes. A one-word party ('Street v. BP') is not abbreviated."""
    n = WS_RE.sub(" ", name or "").strip()
    if not n:
        return n
    n = re.sub(r"(?<![\w.&])([A-Z]) ([A-Z]) ([A-Z])(?![\w.’'&])", r"\1\2\3", n)    # "R J R Nabisco" -> "RJR Nabisco"
    n = re.sub(r"(?<=[\w.] )(?<!v\. )(Of|And|For)(?= [A-Z])", lambda m: m.group(1).lower(), n)   # "City & Cnty. Of San Francisco"
    n = _repair_name(n)
    m = re.match(r"^(?:In\s(?:the\s)?)?Matter\sof\s(.+)$", n)
    if m:
        n = "In re " + m.group(1)
    n = re.sub(r"^In\sre\s(?:the\s)?(?:Complaint|Petition|Application)\sof\s(?:the\s)?(?=[A-Z])", "In re ", n)    # rule 10.2.1(b)
    if n.startswith(("In re ", "Ex parte ")):
        lead = "In re " if n.startswith("In re ") else "Ex parte "
        rest = n[len(lead):]
        n = lead + (_business_tail(_abbrev_cited(rest)) if " " in rest else rest)
    else:
        parts = n.split(" v. ", 1)
        n = " v. ".join(_cited_party(x) for x in parts)
    return n.replace("'", "’")


# Rule 10.2.1(c): in a textual sentence a case name abbreviates only widely known acronyms and these eight words.
_TEXT_EIGHT = {"association": "Ass'n", "brothers": "Bros.", "company": "Co.", "corporation": "Corp.", "incorporated": "Inc.",
               "limited": "Ltd.", "number": "No."}
_TEXT_KEEP = {"co.", "corp.", "inc.", "ltd.", "bros.", "no.", "ass'n", "ass’n", "v.", "st.", "jr.", "sr.", "mt.", "ft.", "cos.", "rel."}


def _text_party(p):
    p = WS_RE.sub(" ", p).strip(" ,")
    p = re.sub(r",?\s?et\.?\s?al\.?$", "", p).strip(" ,")
    p = _ROLE_TAIL_RE.sub("", p).strip(" ,")
    p = _DESCRIPTIVE_RE.sub("", p).strip(" ,")
    p = re.sub(r"^U\.S\.A?(?:\sof\sAm(?:\.|erica))?(?=$|\sex\srel\.)|^United\sStates\sof\sAmerica$", "United States", p)
    p = re.sub(r"^The\s(?=[A-Z])", "", p)                # rule 10.2.1(d)
    p = re.sub(r"(?i)\s(?:on\sbehalf\sof|o/b/o)\s", " ex rel. ", p)
    ws = p.split(" ")
    out = []
    for i, w in enumerate(ws):
        core = w.rstrip(",;")
        tail = w[len(core):]
        lw = core.lower()
        if lw == "and" and i > 0:
            out.append("&" + tail)
        elif core[:1].isupper() and lw in _TEXT_EIGHT:
            out.append(_TEXT_EIGHT[lw] + tail)
        else:
            out.append(w)
    p = re.sub(r",\s&\s", " & ", " ".join(out))
    if " ex rel. " in p:
        a, b = p.split(" ex rel. ", 1)
        return _business_tail(a) + " ex rel. " + b
    return _business_tail(p)


def bluebook_text(name):
    """A case name as a textual sentence gives it (rule 10.2.1(c)): the words as written, with only '&', 'Ass'n',
    'Bros.', 'Co.', 'Corp.', 'Inc.', 'Ltd.', and 'No.' abbreviated, and the rules for every case name ('In re', no
    'et al.', no 'The' first, no 'Inc.' after 'Co.')."""
    n = _repair_name(fix_name(WS_RE.sub(" ", name or "").strip()))
    if not n:
        return n
    m = re.match(r"^(?:In\s(?:the\s)?)?Matter\sof\s(.+)$", n)
    if m:
        n = "In re " + m.group(1)
    n = re.sub(r"^In\sre\s(?:the\s)?(?:Complaint|Petition|Application)\sof\s(?:the\s)?(?=[A-Z])", "In re ", n)
    if n.startswith(("In re ", "Ex parte ")):
        lead = "In re " if n.startswith("In re ") else "Ex parte "
        n = lead + _text_party(n[len(lead):])
    else:
        n = " v. ".join(_text_party(x) for x in n.split(" v. ", 1))
    return n.replace("'", "’")


def _abbrevs(t):
    """Words of a name in abbreviated form, other than the eight a textual sentence keeps and initials."""
    k = 0
    for w in t.split():
        w = w.strip(",;()").lower()
        if w in _TEXT_KEEP or re.fullmatch(r"(?:[a-z]\.){1,4}|[a-z]\.[a-z]\.[a-z]?\.?|l\.l\.[cp]\.", w):
            continue
        if w.endswith(".") or re.search(r"[a-z][’'][a-z]", w):
            k += 1
    return k


def _textual(r, names, n):
    """The authority's name for a textual sentence: of the names the judge and then the corpus write for it whose
    citation form is the name chosen (bluebook_cited() gives n), the one with the fewest abbreviations, the judge's
    first among equals, then the most common; '' when none."""
    if not n:
        return ""
    cands = []
    for src, rank in ((names or {}, 0), ((r or {}).get("n") or {}, 1)):
        for raw, c in src.items():
            nm = _repair_name(fix_name(raw))
            if not _well_formed(nm) or len(nm) > 160 or bluebook_cited(nm) != n:
                continue
            cands.append((_abbrevs(nm), rank, -c, nm))
    if not cands:
        return ""
    return bluebook_text(min(cands)[3])


_DOCKET_PREFIX_RE = re.compile(r"(?i)^(?:(?:civ(?:il)?\.?\s?(?:a(?:ction)?\.?\s?)?|c\.\s?a\.\s?)?(?:nos?\.?|numbers?)\s?(?:(?:cv|civ\.?\s?a\.?|civ\.?|civil(?:\saction)?|c\.a\.)\s?)?"
                               r"|civ(?:il)?\.?\s?a(?:ction)?\.?\s?|cv\s?)(?=\d|[A-Z]{1,3}-?\d)")


def _bb_docket(d):
    """A Westlaw citation's docket number as rule 10.8.1(a) gives it: 'Civ. A. No. 14-887', 'No. CV 17-3988',
    'CIVIL ACTION NO. 22-390', '19-12749' -> 'No. 14-887', 'No. 17-3988', 'No. 22-390', 'No. 19-12749'."""
    t = WS_RE.sub(" ", d or "").strip(" ,")
    if not t or not re.search(r"\d", t):
        return t
    t = re.sub(r"(?i)\bciv\s?\.\s?a\s?\.\s?", "Civ. A. ", t).strip()      # Westlaw's "CIV .A. 13-5310", "CIV.A.07-4833"
    plural = bool(re.match(r"(?i)^(?:civ\S*\s)?(?:a\S*\s)?nos\.", t)) or bool(re.search(r"\d\s?(?:,|&|and)\s?\d", t))
    m = _DOCKET_PREFIX_RE.match(t)
    if m:
        rest = re.sub(r"^(\d{2})-(?:CV|cv|Cv|CIV|civ)-(?=\d)", r"\1-", t[m.end():])     # Westlaw's "No. 16-CV-15549"
    elif re.match(r"^\d{1,2}[-–]\d", t):
        rest = t
    else:
        return t
    return ("Nos. " if plural else "No. ") + rest


def _bb_court(p):
    """'E.D.La. Nov. 4, 2022' -> 'E.D. La. Nov. 4, 2022' (the space T7 gives); 'E. D. La.' -> 'E.D. La.' (Bardell, in
    Judge Papillion's rulings); '5th Cir, 2026' and '5th Cir 2026' -> '5th Cir. 2026' (Archer's '(5th Cir, 2026)')."""
    p = re.sub(r"(?<![\w.])([NSEWMC])\.\s(D\.)(?=\s?[A-Z])", r"\1.\2", p or "")
    p = re.sub(r"\bCir(?:\s?,)?\s(?=(?:19|20)\d\d\b)", "Cir. ", p)
    return re.sub(r"(?<![\w.])([NSEWMC]\.D\.)(?=[A-Z][a-z])", r"\1 ", p)


CJ_NO_TAIL_RE = re.compile(r",\s?(?:Nos?|NOS?)\.?$")
# Text before a case name that is not part of it: a sentence's words, a number, a quotation mark, a signal.
CJ_LEAD_RE = re.compile(r"\d|[“”\"\[\]:;]|\b(?!(?:of|and|the|by|through|ex|rel|de|la|le|du|des|del|da|von|van|der|den|for|in|on|to|at"
                        r"|upon|behalf|use|benefit|et|al)\b)[a-z]{2,}\b|\b(?:See|Accord|Cf|Compare|Contra|Id|Ibid|Also|But)\b"
                        r"|\bIn\s(?!re\b)")


def _cj_name(raw):
    """(name, docket) for a data/citations.json name, whose reader can keep a docket number in the name
    ("Moore v. Tangipahoa Par. Sch. Bd. , CIVIL ACTION NO. 65-15556"), the PDF's spacing ("Joiner , 522"), and words
    of the sentence before the name ("This matter is distinguishable from Callahan v. Schoppe")."""
    t = WS_RE.sub(" ", raw).strip() + ", "
    dk = _docket_before(t, 0, len(t))
    d = ""
    if dk:
        d, start = dk
        t = t[:start]
    name = CJ_NO_TAIL_RE.sub("", fix_name(t))
    nm, ns = _name_ending(name + ",", 0, len(name))
    lead = name[:ns]
    if (ns and (" v. " in nm or nm.startswith(("In re ", "Ex parte ", "Matter of "))) and CJ_LEAD_RE.search(lead)
            and not re.fullmatch(r"\d{1,5}\s?", lead)):     # "84 Lumber Co. v. Smith" keeps its number
        name = nm
    return name, d


def _paren_again(pp, key):
    """A parenthetical as read, read once more by court_date(): an earlier reader left "5th Cir. 10/21/ 2022" and
    "E.D, La. Sept. 9, 2015", which now read "5th Cir. Oct. 21, 2022" and "E.D. La. Sept. 9, 2015" (T7, T12)."""
    cd = court_date(pp)
    return paren_text(cd[0], cd[1], cd[2], key) if cd else pp


def _best_paren(counter, key):
    """The parenthetical most citations give; for Westlaw, the most common one with an exact date. Each is read
    again (_paren_again()), and the counts of those that then read alike are added."""
    merged = collections.Counter()
    for pp, c in counter.most_common():
        merged[_paren_again(pp, key)] += c
    items = merged.most_common()
    if is_db(key):
        dated = [(pp, c) for pp, c in items if re.search(r"[A-Z][a-z]{2,4}\.? \d{1,2}, \d{4}$", pp)]
        if dated:
            return dated[0][0]
    return items[0][0]


def set_short_names(d):
    _SHORT.clear()
    _SHORT.update(d)


# ------------------------------------------------------------------------------------------------ renderer

def _sig_runs(sig, cap):
    s = sig if cap else sig[:1].lower() + sig[1:]
    if s.endswith(","):
        return [(s[:-1], True), (", ", False)]
    return [(s, True), (" ", False)]


def typo(s):
    """A citation's straight apostrophes as typographic ones: keys keep the canonical "F. App'x" (data/citations.json),
    and a draft prints "F. App’x", as its names print "Ass’n" and "Dep’t"."""
    return (s or "").replace("'", "\u2019")


def _full_runs(a, pin, textual=False, noname=False):
    """A full citation. textual: the citation stands inside a textual sentence, where the name is the authority's
    textual form ("t": rule 10.2.1(c) abbreviates only eight words there) when the record has one. noname: subsequent
    history under the cited case's own name, which the citation leaves out (rule 10.7.2: "aff’d, 182 F.3d 353")."""
    k, n, d, p = a["k"], (a.get("t") if textual else "") or a.get("n") or "", a.get("d") or "", a.get("p") or ""
    if noname:
        n = ""
    body = (d + ", " if d else "") + k
    if pin:
        body += (", at " + pin) if is_db(k) else (", " + pin)
    if p:
        body += " (" + p + ")"
    if not n:
        return [(typo(body), False)]
    return [(typo(n), True), (", " + typo(body), False)]


def _short_runs(a, pin):
    k = a["k"]
    s = a.get("s") or default_short(a.get("n") or "")
    if is_db(k):
        body = k + (", at " + pin if pin else "")
    else:
        vol, rep, page = split_key(k)
        body = f"{vol} {rep} " + (f"at {pin}" if pin else page)
    if not s:
        return [(typo(body), False)]
    return [(typo(s), True), (", " + typo(body), False)]


def _cite_like(s):
    return isinstance(s, dict) and ("c" in s or "lit" in s or "rec" in s)


def _groups(segs):
    """Citation sentences in a unit: lists of segment indexes joined only by '; '."""
    groups, cur = [], None
    for i, s in enumerate(segs):
        if not _cite_like(s):
            continue
        if cur is not None:
            between = "".join(x for x in segs[cur[-1] + 1: i] if isinstance(x, str))
            if all(isinstance(x, str) for x in segs[cur[-1] + 1: i]) and (
                    SEP_RE.fullmatch(between) or s.get("sig") == "with" and between.strip() in (",", "")):
                cur.append(i)
                continue
        cur = [i]
        groups.append(cur)
    return groups


def _text_before(segs, i):
    k = i - 1
    parts = []
    while k >= 0 and isinstance(segs[k], str):
        parts.append(segs[k])
        k -= 1
    return "".join(reversed(parts)), k < 0


BARE_AND_RE = re.compile(r", (?:and|or) ")
HIST_INTO_RE = re.compile(r"\b(?:by|in)$|\bsub nom\.$")


def _render_items(items, auth, st, sep):
    runs = []
    for k, it in enumerate(items):
        if k:
            runs.append((sep, False))
        runs += _seg_runs(it, auth, st, allow_id=False, cap=False)
    return runs


HIST_LINK_RE = re.compile(r",\s*(?:on reh[’']g|aff[’']d|rev[’']d|vacated|modified|cert\. (?:denied|granted)|overruled|abrogated"
                          r"|superseded)\b[^;]{0,60}$")


def _tail_runs(tails, auth, st, full=True):
    """A citation's parentheticals and history; full: the citation is in its full form, the only form that carries
    weight parentheticals ("(en banc)") and subsequent history."""
    runs = []
    for tl in tails or []:
        if isinstance(tl, str):
            if full or tl.lower() not in WEIGHT_TAILS:
                runs.append((" " + tl, False))
        elif tl.get("h"):
            if not full and not st.get("hist"):
                # A short form carries no subsequent history (rule 10.9); the full citation keeps it. Round 6, DJP qi,
                # "Section of another recent ruling": "Crane, 50 F.4th at 463, abrogated on other grounds by Tuttle,
                # 180 F.4th 209." A link of a full citation's own chain of history keeps what follows it, whatever
                # its form (st["hist"]: "..., aff'd sub nom. Unterweser, 446 F.2d 907, vacated on other grounds sub
                # nom. M/S Bremen ...", SM injunction).
                continue
            # Subsequent history (rule 10.7, T8): "aff’d, 834 F. App’x 124"; a phrase ending in "by" or "in"
            # ("abrogated on other grounds by") runs into the citation without a comma.
            rel = typo(tl["rel"])
            runs += [(", ", False), (rel, True), (" " if HIST_INTO_RE.search(rel) else ", ", False)]
            st["hist"] = st.get("hist", 0) + 1
            runs += _render_items(tl["c"], auth, st, "; ")
            st["hist"] -= 1
        elif "rel" in tl:
            runs.append((" (" + tl["rel"] + " ", False))
            runs += _render_items(tl["c"], auth, st, "; ")
            runs.append((")", False))
        elif "x" in tl:
            runs.append((" (", False))
            for it in tl["x"]:
                runs += _seg_runs(it, auth, st, allow_id=False, cap=False)
            runs.append((")", False))
    return runs


def _seg_runs(seg, auth, st, *, allow_id, cap, sole=False):
    if isinstance(seg, str):
        return [(seg, False)]
    if "rec" in seg:
        return [(seg["rec"], False)]
    sig = seg.get("sig") or ""
    runs = []
    if "lit" in seg:
        if sig:
            runs += _sig_runs(sig, cap)
            cap = False
        if allow_id and st["last"] == ("lit", seg["lit"]) and (seg.get("f") == "I" or sole and not st.get("lasttx")):
            # Id. to a statute or rule, where the citation just before it in the draft is that one: the judge's Id., or a
            # full citation of it standing alone in its citation sentence (Judge Long's "28 U.S.C. § 1332(a)(1)." again
            # in the sentence after it, where the ruling has "Id."). A full citation stays full when the only mention
            # before it is in the text of a sentence (st["lasttx"]; round 6, SM remand 1.2: "Under 28 U.S.C. § 1441, a
            # defendant may remove ... See 28 U.S.C. § 1441." had printed "See id.").
            return runs + [("Id." if cap else "id.", True)] + _tail_runs(seg.get("tail"), auth, st)
        return runs + [(seg["lit"], False)] + _tail_runs(seg.get("tail"), auth, st)
    c = seg.get("c")
    if c is None:
        if sig:
            runs += _sig_runs(sig, cap)
        return runs + [(seg.get("raw") or "", False)]
    a = auth[c]
    pin = seg.get("pin") or ""
    if sig:
        runs += _sig_runs(sig, cap)
        cap = False
    full = False
    if allow_id and st["last"] == ("c", c):
        runs.append(("Id." if cap else "id.", True))
        # "Id." alone when the citation just before it in the draft gave the same page.
        if pin and pin != st["lastpin"]:
            runs.append((" at " + pin, False))
    elif c in st["full"]:
        s = a.get("s") or default_short(a.get("n") or "")
        if (seg.get("in") or seg.get("tx")) and not pin and s and not seg.get("tail"):
            # In the text of a sentence, without a pin, an authority the draft has cited in full is its short name
            # alone: "The Supreme Court, in Home Depot, distinguished ..." (round 5, DJP remand 2.2, had "in Home
            # Depot, 587 U.S. 435, distinguished"). render_unit() reads st["bare"] for the comma before "and".
            runs.append((typo(s), True))
            st["bare"] = True
        else:
            runs += _short_runs(a, pin)
    else:
        runs += _full_runs(a, pin, textual=bool(seg.get("tx")), noname=bool(seg.get("nn")))
        st["full"].add(c)
        full = True
    runs += _tail_runs(seg.get("tail"), auth, st, full)
    return runs


def _own_runs(ent, st, cap):
    if st["last"] == ("own", ent["id"]):
        return [("Id." if cap else "id.", True), (" at " + ent["pin"], False)] if ent.get("pin") else [("Id." if cap else "id.", True)]
    if ent["id"] in st["own"]:
        return list(ent["short"])
    st["own"].add(ent["id"])
    return list(ent["full"])


# Subsequent history the judge writes as words between two citations ("..., superseded in part by statutory amendment as
# indicated in Chevron USA Inc. v. Plaquemines Par., 608 U.S. 1, 11 n.3 (2026)."): the citations form one citation sentence.
HIST_CLAUSE_RE = re.compile(r"^,\s(?:superseded|abrogated|overruled|modified|vacated|reversed|rev[’']d|aff[’']d)(?:\sin\spart)?"
                            r"(?:\son\sother\sgrounds)?(?:\sby\s(?:statute|statutory\samendment|rule))?,?\s(?:as\s(?:stated|recognized|indicated|noted)\sin|by|in)\s$")


def _history_sentence(segs, g):
    """The last citation sentence g opens a citation sentence in which history the judge writes as words joins two
    citations (Judge Long's federal-officer remand rulings: "Jefferson Cnty. v. Acker, 527 U.S. 423, 431 (1999),
    superseded in part by statutory amendment as indicated in Chevron ..."), though the reader marked both as cited in
    a textual sentence."""
    i = g[0]
    if i < 2 or not isinstance(segs[i - 1], str) or not HIST_CLAUSE_RE.match(segs[i - 1]):
        return False
    j = i - 2
    if not (_cite_like(segs[j]) and segs[j].get("c") is not None and "c" in segs[j]) or segs[j].get("sig"):
        return False
    before, at_start = _text_before(segs, j)
    return bool(at_start and not before.strip() or _sent_end(before.rstrip()))


def own_place(segs, groups=None):
    """Where a ruling of the judge's own goes in a unit, as (place, i). "end": joined to the unit's last citation
    sentence with "; " before the final period, when no citation in that sentence carries a signal (JOIN_SIGNALS).
    "in": before citation i of that sentence, the first that carries a signal ("Vogel ...; [ruling]; see also Celotex
    ..."). "start": first in that sentence, with no signal, when its first citation carries a signal of support ("See
    Iqbal ..." -> "[ruling]; see Iqbal ..."). "before": a citation sentence of its own before that sentence, when its
    first citation carries a signal of another type ("[ruling]. But see ..."). "after": a citation sentence of its own
    after the unit, when the unit does not end with a citation sentence, when that sentence opens or ends with a
    citation inside a textual sentence, or when it ends with a cite to the record."""
    groups = _groups(segs) if groups is None else groups
    n = len(segs)
    if not (groups and n >= 2 and isinstance(segs[-1], str) and segs[-1].strip() == "." and groups[-1][-1] == n - 2):
        return "after", None
    g = groups[-1]
    last = segs[n - 2]
    if not ("c" in last and last.get("c") is not None or "lit" in last) or (last.get("in") or segs[g[0]].get("in")) and not _history_sentence(segs, g):
        return "after", None
    k = next((i for i in g if "rec" not in segs[i] and (segs[i].get("sig") or "") not in JOIN_SIGNALS), None)
    if k is None:
        return "end", None
    if k != g[0]:
        return "in", k
    before, at_start = _text_before(segs, k)
    if not (at_start and not before.strip() or _sent_end(before.rstrip())):
        return "after", None
    return ("start" if segs[k].get("sig") in SUPPORT_SIGNALS else "before"), k


def render_unit(segs, auth, st, ent=None):
    """One unit's runs; st carries the authorities cited so far across the draft. ent, a ruling of the judge's own,
    goes where own_place() puts it."""
    groups = _groups(segs)
    gid = {}
    for g, idxs in enumerate(groups):
        for i in idxs:
            gid[i] = g
    place, at = own_place(segs, groups) if ent else ("", None)
    runs = []
    for i, seg in enumerate(segs):
        bare = st.pop("bare", None)
        if place == "end" and i == len(segs) - 1:
            runs.append(("; ", False))
            runs += _own_runs(ent, st, cap=False)
            runs.append((seg, False))
            continue
        if not _cite_like(seg):
            if bare and isinstance(seg, str) and BARE_AND_RE.match(seg) and not (i >= 3 and segs[i - 2] == ", " and _cite_like(segs[i - 3])):
                # "decisions in Daubert v. Merrell Dow Pharms., Inc., 509 U.S. 579 (1993), and Kumho Tire ..." as short
                # names: "decisions in Daubert and Kumho Tire" (the comma closed the full citation; a series of three
                # keeps it)
                seg = seg[1:]
            runs += _seg_runs(seg, auth, st, allow_id=False, cap=False)
            continue
        g = gid[i]
        idxs = groups[g]
        first = idxs[0] == i
        before, at_start = _text_before(segs, idxs[0])
        starts = at_start and not before.strip() or _sent_end(before.rstrip())
        cap = first and starts
        embedded = bool(seg.get("in"))
        if i == at and place == "before":
            if before and not before[-1].isspace():
                runs.append((" ", False))
            runs += _own_runs(ent, st, cap=True)
            runs.append((". ", False))
            st["last"] = ("own", ent["id"])
        elif i == at and place == "start":
            runs += _own_runs(ent, st, cap=cap)
            runs.append(("; ", False))
            st["last"] = None
            cap = False
        elif i == at and place == "in":
            # The citations before it in the sentence come between it and any earlier citation of it.
            st["last"] = None
            runs += _own_runs(ent, st, cap=False)
            runs.append(("; ", False))
        nxt = "".join(x for x in segs[i + 1: i + 2] if isinstance(x, str))
        sole = len(idxs) == 1 and not before.rstrip().endswith(";") and not nxt.lstrip().startswith(";")
        # A statute or rule named in the text of a sentence (its subject, or after "Under"): text runs on after it, or
        # no sentence ends before it. Written in full there, it is never turned into Id. ("28 U.S.C. § 1441(a), as
        # amended, currently states:" had printed "Id., as amended, currently states:", SM remand, alternative
        # section); the judge's own Id. stays ("Id. at § 78u-4(b)(2).").
        # A statute with a signal ("..., see 9 U.S.C. § 4.") or with a pin after it ("Id. at § 78u-4(b)(2).") is a
        # citation, whatever stands around it.
        nx = nxt.lstrip()
        textual = "lit" in seg and not seg.get("sig") and not (starts and (nx[:1] in ("", ".", ";") or nx[:3] == "at "))
        # A citation the text gives as a link of a chain of history (", on reh'g en banc sub nom. In re Unterweser
        # Reederei, 446 F.2d 907, vacated on other grounds sub nom. M/S Bremen ...") keeps what follows it.
        chain = "c" in seg and i > 0 and isinstance(segs[i - 1], str) and bool(HIST_LINK_RE.search(segs[i - 1]))
        if chain:
            st["hist"] = st.get("hist", 0) + 1
        runs += _seg_runs(seg, auth, st, allow_id=first and not embedded, cap=cap, sole=sole and not textual)
        if chain:
            st["hist"] -= 1
        if idxs[-1] == i:
            after = "".join(x for x in segs[i + 1: i + 2] if isinstance(x, str))
            pre = before.rstrip()
            multi = len(idxs) > 1 or pre.endswith(";") or after.lstrip().startswith(";")
            items = [segs[k] for k in idxs]
            if not multi and len(items) == 1 and items[0].get("c") is not None and "c" in items[0]:
                st["last"] = ("c", items[0]["c"])
                st["lastpin"] = items[0].get("pin") or ""
            elif not multi and len(items) == 1 and "lit" in items[0]:
                st["last"] = ("lit", items[0]["lit"])
                st["lasttx"] = textual
            else:
                st["last"] = None
    if place in ("end", "in", "start"):
        # A citation sentence of two authorities or more: no Id. after it.
        st["last"] = None
    elif place == "after":
        tail = "".join(x for x in segs[-1:] if isinstance(x, str))
        runs.append(("" if tail.endswith(" ") else " ", False))
        runs += _own_runs(ent, st, cap=True)
        runs.append((".", False))
        st["last"] = ("own", ent["id"])
    return runs


def merge_runs(runs):
    """Runs with each run that has the same style as the one before joined to it, and a period that would follow a
    period dropped ("Id." and the sentence's own period)."""
    out = []
    for text, it in runs:
        if text and text[0] == "." and text[1:2] != "." and out and out[-1][0].endswith("."):
            text = text[1:]
        if not text:
            continue
        if out and out[-1][1] == it:
            out[-1] = (out[-1][0] + text, it)
        else:
            out.append((text, it))
    return out


def new_state():
    return {"full": set(), "last": None, "lastpin": "", "own": set()}


def render(paras, auth, *, own=None):
    """Paragraphs of units of segments -> paragraphs of units of (text, italic) runs, in draft order: an authority's
    first citation in full, later ones short, Id. only when the citation sentence just before cited that authority
    alone (an authority inside a parenthetical does not count). own(i), with i the unit's place in the whole draft
    (0, 1, 2 ... across paragraphs), returns an own_entry() dict for a ruling of the judge's own to cite after the
    unit, or None. auth maps each segment's "c" to its authority() record."""
    st = new_state()
    out = []
    ui = 0
    for para in paras:
        pout = []
        for unit in para:
            ent = own(ui) if own else None
            pout.append(merge_runs(render_unit(unit, auth, st, ent)))
            ui += 1
        out.append(pout)
    return out


def plain(runs):
    """Runs (or units, or paragraphs, of runs) as plain text."""
    if not runs:
        return ""
    if isinstance(runs[0], tuple):
        return "".join(t for t, _ in runs)
    if isinstance(runs[0], list) and runs[0] and isinstance(runs[0][0], tuple):
        return " ".join(plain(u) for u in runs)
    return "\n\n".join(plain(p) for p in runs)


# ------------------------------------------------------------------------------------------------ the judge's rulings

_JUDGE_NAMES = None


def judge_surname(judge):
    """'LMA' or 'Africk' -> 'Africk'."""
    global _JUDGE_NAMES
    if _JUDGE_NAMES is None:
        try:
            _JUDGE_NAMES = {j["code"]: j["name"] for j in json.loads(JUDGES.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            _JUDGE_NAMES = {}
    return _JUDGE_NAMES.get(judge, judge)


def bluebook_date(iso):
    """'2026-07-31' -> 'July 31, 2026' (Bluebook table T12 months)."""
    y, m, d = (int(x) for x in iso[:10].split("-"))
    return f"{MONTHS[m - 1]} {d}, {y}"


def docket_no(case):
    """'2:25-cv-02451' -> '25-2451'."""
    m = re.match(r"^\d:(\d\d)-[a-z]{2}-0*(\d+)$", case or "")
    return f"{m.group(1)}-{m.group(2)}" if m else case


def own_cite(row, page, *, judge, style="rdoc", wl="", short=False):
    """A citation to one of the judge's rulings, as runs: 'Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at
    2 (E.D. La. July 31, 2026) (Africk, J.)'; short, 'Joseph, No. 25-2451, R. Doc. 20, at 2'. style: 'rdoc' (R. Doc.
    20), 'ecf' (ECF No. 20), 'slip' (slip op. at 2), or 'wl', the ruling's Westlaw citation with no pin ('No. 25-2451,
    2026 WL 1234567 (E.D. La. ...)'; short 'Joseph, 2026 WL 1234567'): page is the ruling's CM/ECF page, and Westlaw's
    star pages run on their own, so a Westlaw pin would be a guess. 'wl' for a ruling without a Westlaw number is the R.
    Doc. form. row: a ruling of data/standards/<CODE>.json (case, doc, date, name, short, no, wl) or a row of
    data/opinions.json (title in place of name and short)."""
    bn = bluebook_name(row.get("title", "")) if not (row.get("name") and row.get("short")) else ("", "")
    name = row.get("name") or bn[0]
    sname = row.get("short") or bn[1] or name
    no = row.get("no") or docket_no(row.get("case", ""))
    wl = wl or row.get("wl") or ""
    tail = f" (E.D. La. {bluebook_date(row['date'])}) ({judge_surname(judge)}, J.)"
    if style == "wl" and wl:
        body = f", {wl}" if short else f", No. {no}, {wl}{tail}"
    elif style == "slip":
        body = f", No. {no}, slip op. at {page}" + ("" if short else tail)
    else:
        label = "ECF No." if style == "ecf" else "R. Doc."
        body = f", No. {no}, {label} {row.get('doc', '')}, at {page}" + ("" if short else tail)
    return [(sname if short else name, True), (body, False)]


PREF = {"move": [("granted", "granted_leave"), ("partial",)], "oppose": [("denied", "denied_wop"), ("partial",)]}
RECENT_YEARS = 3


def recent_from(rulings):
    """The first day of the last RECENT_YEARS years before the newest ruling in the file ("2023-11-20" when the newest
    is Nov. 20, 2026), or "" when no ruling has a date. choose_own() cites a ruling of those years before an older one
    (SSV recon had cited only 2022 rulings though 2024 and 2025 rulings hold the same sentences)."""
    days = [r.get("date") or "" for r in rulings or [] if isinstance(r, dict)]
    top = max(days, default="")
    if not re.match(r"\d{4}-", top):
        return ""
    return "%04d%s" % (int(top[:4]) - RECENT_YEARS, top[4:])


RUN_END = None      # in choose_own()'s `used`: the paragraph before went without an own cite


def choose_own(src, rulings, side, used, key="", last=None):
    """The [ruling, page] of a unit's source list that a brief for `side` ("move" or "oppose") cites: the moving
    party's the newest grant, then a partial grant; the opposing party's the newest denial, then a partial grant; then
    the newest. A ruling of the last RECENT_YEARS years (recent_from()) comes before any older ruling, whatever its
    outcome, unless it decided no motion of the standard's kind. The outcome order comes first: a ruling already cited
    (`used`) gives way only to one of the same tier not yet cited (Judge Fallon's Daubert draft had cited a denial for
    the moving party because the two grants holding the sentence were cited above it).

    `last`, the ruling the draft's previous own cite named, is never a candidate, so no two paragraphs in a row cite
    one ruling (round 5: nine drafts cited one ruling in two or three paragraphs running, because the tier's first
    ruling came back when every ruling of the tier was cited). None when no other ruling holds the sentence: the
    paragraph carries no own cite, and that ends the run. choose_own() then puts RUN_END into `used`, where the next
    call reads it, so a caller that keeps `last` as the ruling of the last cite made needs no change: the ruling may
    return in the paragraph after. A ruling's outcome on the standard `key` is its "ocs"[key] where the file has one
    (the motions of that standard's kind the ruling decided; "" when it decided none), else its "oc"
    (assets/js/standard.js stdChooseOwn())."""
    lst = [x for x in src or [] if isinstance(x, (list, tuple)) and 0 <= x[0] < len(rulings)]
    if not lst:
        return None
    if RUN_END in used:
        last = None
    if last is not None:
        lst = [x for x in lst if x[0] != last]
    if not lst:
        used.add(RUN_END)
        return None
    used.discard(RUN_END)

    def oc(r):
        o = r.get("ocs") or {}
        return o[key] if key and key in o else r.get("oc") or ""
    pref = PREF.get(side, PREF["move"])
    cut = recent_from(rulings)
    new = [x for x in lst if not cut or (rulings[x[0]].get("date") or "") >= cut]
    old = [x for x in lst if x not in new]
    def kind(x):                 # False when the ruling decided no motion of the standard's kind (ocs[key] "")
        o = rulings[x[0]].get("ocs") or {}
        return not (key and key in o and not o[key])
    tiers = ([[x for x in new if oc(rulings[x[0]]) in t] for t in pref] + [[x for x in new if kind(x)]]
             + [[x for x in old if oc(rulings[x[0]]) in t] for t in pref] + [[x for x in old if kind(x)], lst])
    for t in tiers:
        if t:
            return next((x for x in t if x[0] not in used), t[0])
    return None


def own_entry(row, page, *, judge, style="rdoc", wl=""):
    """What render()'s own callback returns for one ruling: its full and short forms and its Id. pin ("" for the
    Westlaw form, which has no pin: "Id.")."""
    wl = wl or row.get("wl") or ""
    return {"id": f"{row.get('case', '')}|{row.get('doc', '')}",
            "full": own_cite(row, page, judge=judge, style=style, wl=wl),
            "short": own_cite(row, page, judge=judge, style=style, wl=wl, short=True),
            "pin": "" if style == "wl" and wl else str(page)}


# ------------------------------------------------------------------------------------------------ Bluebook names

T6 = {
    "academy": "Acad.", "administration": "Admin.", "administrative": "Admin.", "administrator": "Adm'r", "administrators": "Adm'rs",
    "administratrix": "Adm'x", "advertising": "Advert.", "agricultural": "Agric.", "agriculture": "Agric.", "alliance": "All.",
    "alternative": "Alt.", "america": "Am.", "american": "Am.", "and": "&", "apartment": "Apt.", "apartments": "Apts.",
    "associate": "Assoc.", "associates": "Assocs.", "association": "Ass'n", "associations": "Ass'ns", "atlantic": "Atl.",
    "authority": "Auth.", "automobile": "Auto.", "automotive": "Auto.", "avenue": "Ave.", "bankruptcy": "Bankr.", "board": "Bd.",
    "broadcasting": "Broad.", "brotherhood": "Bhd.", "brothers": "Bros.", "building": "Bldg.", "business": "Bus.",
    "capital": "Cap.", "casualty": "Cas.", "center": "Ctr.", "centre": "Ctr.", "central": "Cent.", "chemical": "Chem.",
    "chemicals": "Chems.", "coalition": "Coal.", "college": "Coll.", "commission": "Comm'n", "commissioner": "Comm'r",
    "commissioners": "Comm'rs", "committee": "Comm.", "communication": "Commc'n", "communications": "Commc'ns",
    "community": "Cmty.", "communities": "Cmtys.", "commerce": "Com.", "commercial": "Com.",
    "computer": "Comput.", "conservation": "Conserv.", "criminal": "Crim.", "intelligence": "Intel.", "natural": "Nat.",
    "company": "Co.", "compensation": "Comp.", "condominium": "Condo.",
    "condominiums": "Condos.", "congressional": "Cong.", "consolidated": "Consol.", "construction": "Constr.",
    "continental": "Cont'l", "cooperative": "Coop.", "corporation": "Corp.", "correction": "Corr.", "corrections": "Corr.",
    "correctional": "Corr.", "county": "Cnty.", "defense": "Def.", "department": "Dep't", "detention": "Det.",
    "development": "Dev.", "director": "Dir.", "discount": "Disc.", "distributing": "Distrib.", "distribution": "Distrib.",
    "distributor": "Distrib.", "distributors": "Distribs.", "district": "Dist.", "division": "Div.", "eastern": "E.",
    "economic": "Econ.", "economics": "Econ.", "education": "Educ.", "educational": "Educ.", "electric": "Elec.",
    "electrical": "Elec.", "electricity": "Elec.", "electronic": "Elec.", "electronics": "Elecs.", "employee": "Emp.",
    "employees": "Emps.", "employer": "Emp.", "employment": "Emp.", "engineer": "Eng'r", "engineers": "Eng'rs",
    "engineering": "Eng'g", "enterprise": "Enter.", "enterprises": "Enters.", "entertainment": "Ent.", "environment": "Env't",
    "environmental": "Env't", "equality": "Equal.", "equipment": "Equip.", "exchange": "Exch.", "executive": "Exec.",
    "exploration": "Expl.", "export": "Exp.", "exporter": "Exp.", "federal": "Fed.", "federation": "Fed'n", "fidelity": "Fid.",
    "finance": "Fin.", "financial": "Fin.", "financing": "Fin.", "foundation": "Found.", "general": "Gen.", "government": "Gov't",
    "guaranty": "Guar.", "hospital": "Hosp.", "hospitality": "Hosp.", "hospitals": "Hosps.", "housing": "Hous.", "import": "Imp.", "importer": "Imp.",
    "incorporated": "Inc.", "indemnity": "Indem.", "independent": "Indep.", "industrial": "Indus.", "industries": "Indus.",
    "industry": "Indus.", "information": "Info.", "injury": "Inj.", "institute": "Inst.", "institution": "Inst.",
    "insurance": "Ins.", "international": "Int'l", "investment": "Inv.", "investments": "Invs.", "laboratory": "Lab.",
    "laboratories": "Labs.", "liability": "Liab.", "limited": "Ltd.", "litigation": "Litig.", "machine": "Mach.",
    "machinery": "Mach.", "maintenance": "Maint.", "management": "Mgmt.", "manufacturer": "Mfr.", "manufacturers": "Mfrs.",
    "manufacturing": "Mfg.", "maritime": "Mar.", "market": "Mkt.", "marketing": "Mktg.", "mechanical": "Mech.",
    "medical": "Med.", "medicine": "Med.", "memorial": "Mem'l", "merchandise": "Merch.", "merchandising": "Merch.",
    "merchant": "Merch.", "metropolitan": "Metro.", "mortgage": "Mortg.", "municipal": "Mun.", "mutual": "Mut.",
    "national": "Nat'l", "northeast": "Ne.", "northeastern": "Ne.", "northern": "N.", "northwest": "Nw.", "northwestern": "Nw.",
    "number": "No.", "office": "Off.", "organization": "Org.", "pacific": "Pac.", "parish": "Par.", "partnership": "P'ship",
    "personal": "Pers.", "personnel": "Pers.", "pharmaceutical": "Pharm.", "pharmaceuticals": "Pharms.", "preservation": "Pres.",
    "probation": "Prob.", "product": "Prod.", "production": "Prod.", "products": "Prods.", "professional": "Prof'l", "professionals": "Prof'ls",
    "property": "Prop.", "properties": "Props.", "protection": "Prot.", "public": "Pub.", "publication": "Publ'n",
    "publishing": "Publ'g", "railroad": "R.R.", "railway": "Ry.", "refining": "Ref.", "regional": "Reg'l",
    "rehabilitation": "Rehab.", "reproductive": "Reprod.", "resource": "Res.", "resources": "Res.", "restaurant": "Rest.",
    "retirement": "Ret.", "road": "Rd.", "savings": "Sav.", "school": "Sch.", "schools": "Schs.", "science": "Sci.",
    "sciences": "Scis.", "secretary": "Sec'y", "securities": "Sec.", "security": "Sec.", "service": "Serv.", "services": "Servs.",
    "shareholder": "S'holder", "social": "Soc.", "society": "Soc'y", "southeast": "Se.", "southeastern": "Se.",
    "southern": "S.", "southwest": "Sw.", "southwestern": "Sw.", "steamship": "S.S.", "street": "St.", "subcommittee": "Subcomm.",
    "surety": "Sur.", "system": "Sys.", "systems": "Sys.", "technology": "Tech.", "technologies": "Techs.",
    "telecommunication": "Telecomm.", "telecommunications": "Telecomm.", "telephone": "Tel.", "telegraph": "Tel.",
    "temporary": "Temp.", "township": "Twp.", "transcontinental": "Transcon.", "transport": "Transp.",
    "transportation": "Transp.", "trustee": "Tr.", "trustees": "Trs.", "turnpike": "Tpk.", "uniform": "Unif.",
    "university": "Univ.", "utility": "Util.", "utilities": "Utils.", "village": "Vill.", "western": "W.",
}
ABBR.update(v.lower().rstrip(".") for v in T6.values() if v.endswith("."))
ABBR.update("""nat intel comput com conserv crim ct sup rts ore mex eng petro tr trs dept cos ctrs bankr broad chems condos
distribs reprod scis subcomm transcon me cty rsch sols sol est immigr telecomms rts grp""".split())
# an abbreviation Judge Fallon writes that T6 spells otherwise ("ITL Intern., 669 F.3d at 498": the short form's name had
# stayed in the sentence, and the citation printed its own: "ITL Intern., ITL Int'l, 669 F.3d at 498")
ABBR.add("intern")

# Table T10 states, abbreviated inside a longer name but not when the state is the party.
T10 = {"louisiana": "La.", "mississippi": "Miss.", "texas": "Tex.", "alabama": "Ala.", "florida": "Fla.", "georgia": "Ga.",
       "arkansas": "Ark.", "tennessee": "Tenn.", "oklahoma": "Okla.", "california": "Cal.", "new york": "N.Y.",
       "illinois": "Ill.", "virginia": "Va.", "pennsylvania": "Pa.", "massachusetts": "Mass.", "michigan": "Mich.",
       "kentucky": "Ky.", "missouri": "Mo.", "colorado": "Colo.", "arizona": "Ariz.", "new jersey": "N.J.",
       "north carolina": "N.C.", "south carolina": "S.C.", "ohio": "Ohio", "indiana": "Ind.", "maryland": "Md.",
       "minnesota": "Minn.", "wisconsin": "Wis.", "washington": "Wash.", "oregon": "Or.", "nevada": "Nev.", "utah": "Utah",
       "kansas": "Kan.", "iowa": "Iowa", "nebraska": "Neb.", "connecticut": "Conn.", "delaware": "Del.",
       "puerto rico": "P.R."}
_TABLE_FORMS = {v.lower() for t in (T6, T6_MORE, T10, T6_FIX) for v in t.values()}     # "sch.", "dist.", "tex."
_STATE_ABBR = {v.lower(): k for k, v in T10.items()}      # "tex." -> "texas"
_STATE_LETTERS = {re.sub(r"[^a-z]", "", v.lower()) for v in T10.values()} | {k for k in T10 if " " not in k}     # "tex", "texas"
STATES = {"Louisiana", "Mississippi", "Texas", "Alabama", "Florida", "Georgia", "Arkansas", "Tennessee", "Oklahoma",
          "California", "New York", "Illinois", "Virginia", "Pennsylvania", "Ohio", "Indiana", "Kentucky", "Missouri"}
ENTITY_FIX = {"inc": "Inc.", "co": "Co.", "corp": "Corp.", "ltd": "Ltd.", "st": "St.", "jr": "Jr.", "sr": "Sr.", "llc": "LLC",
              "l.l.c": "L.L.C.", "l.l.c.": "L.L.C.", "lp": "LP", "llp": "LLP", "n.a": "N.A.", "dr": "Dr.", "ft": "Ft.", "mt": "Mt."}
BUSINESS_WORDS = set("""inc inc. corp corp. co co. company corporation incorporated llc l.l.c. l.l.c llp lp l.p. ltd ltd. limited plc
insurance ins. bank group services service association ass'n partners partnership holdings enterprises industries properties
marine oil gas energy exploration production transport transportation logistics construction contractors management realty
investments capital financial fund foundation trust university college school board department dept dep't city parish county
state government office sheriff police commission authority agency district church hospital medical center clinic systems
solutions technologies global health healthcare pharmacy stores motors airlines lines railroad railway shipyard offshore drilling
towing steel products manufacturing american national international united america usa us bp m/v vessel litigation liability
injury mdl union community house club ymca restaurant hotel apartments condominium homeowners owners underwriters lloyd's
lloyds certain unknown unidentified minor children estate succession heirs apc aplc p.c. pllc p.l.l.c.""".split())
GIVEN = set("""james john robert michael william david richard joseph thomas charles christopher daniel matthew anthony mark donald
steven paul andrew joshua kenneth kevin brian george timothy ronald edward jason jeffrey ryan jacob gary nicholas eric jonathan
stephen larry justin scott brandon benjamin samuel gregory alexander frank patrick raymond jack dennis jerry tyler aaron jose adam
nathan henry douglas zachary peter kyle ethan walter noah jeremy christian keith roger terry gerald harold sean austin carl arthur
lawrence dylan jesse jordan bryan billy joe bruce gabriel logan albert willie alan juan wayne elijah randy roy vincent ralph eugene
russell bobby mason philip louis harry howard fred curtis travis lee troy darrell darryl derrick tony shawn chad cody corey craig
dale dustin glenn jimmy johnny leonard marcus melvin mitchell ricky rodney shane stanley todd victor warren wesley calvin clarence
earl ernest herbert jeffery kelvin lloyd marvin maurice nathaniel norman oscar reginald ronnie terrance tracy vernon wade alvin
andre antonio byron cedric clifford darius demetrius dwayne edwin floyd jerome lamar leroy lionel percy ray rickey roland sidney
mary patricia jennifer linda elizabeth barbara susan jessica sarah karen lisa nancy betty margaret sandra ashley kimberly emily
donna michelle carol amanda dorothy melissa deborah stephanie rebecca sharon laura cynthia kathleen amy angela shirley anna brenda
pamela emma nicole helen samantha katherine christine debra rachel carolyn janet catherine maria heather diane ruth julie olivia
joyce virginia victoria kelly lauren christina joan evelyn judith megan andrea cheryl hannah jacqueline martha gloria teresa ann
sara madison frances kathryn janice jean abigail alice judy sophia grace denise amber doris marilyn danielle beverly isabella
theresa diana natalie brittany charlotte marie kayla alexis lori tiffany tammy crystal monica erica wanda yolanda sylvia gail
rhonda tonya felicia latoya keisha tasha shanice ebony valerie vanessa yvonne lillian lucille irma gwendolyn renee darlene jo
connie ella mildred josephine paula leslie bonnie annie peggy""".split())
PARTICLES = {"van", "von", "de", "del", "della", "la", "le", "di", "da", "du", "st.", "san", "mc", "mac", "dos", "des", "der"}
SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv", "v", "esq", "esq."}


def _abbrev_party(p, whole_party_state=False):
    out = []
    ws = p.split()
    i = 0
    while i < len(ws):
        w = ws[i]
        bare = w.rstrip(",")
        comma = "," if w.endswith(",") else ""
        lw = bare.lower().rstrip(".")
        two = (lw + " " + ws[i + 1].rstrip(",").lower()) if i + 1 < len(ws) else ""
        if two == "united states" and i + 2 < len(ws) and ws[i + 2][:1].isupper():
            out.append("U.S." + ("," if ws[i + 1].endswith(",") else ""))     # "U.S. Citizenship & Immigr. Servs."
            i += 2
            continue
        if two in T10 and not whole_party_state and len(ws) > 2 and not _city_next(ws, i + 2):
            out.append(T10[two] + ("," if ws[i + 1].endswith(",") else ""))
            i += 2
            continue
        if len(ws) == 1 and (lw in T6 or lw in T6_MORE):
            out.append(w)                                  # a party of one word: "Street v. BP", not "St. v. BP"
        elif ((lw in T6 or lw in T6_MORE) and not (lw == "and" and i == 0)
              and (lw != "justice" or (i > 0 and ws[i - 1] in ("of", "Crim.", "Criminal")))):
            ab = T6_MORE.get(lw) or T6[lw]
            out.append(ab + comma)
        elif "/" in bare and not re.fullmatch(r"[A-Z]/[A-Z]", bare) and any(x.lower() in T6 for x in bare.split("/")):
            out.append("/".join(T6.get(x.lower(), x) for x in bare.split("/")) + comma)     # "Jail/Medical" -> "Jail/Med."
        elif lw in T10 and not whole_party_state and len(ws) > 1 and not _city_next(ws, i + 1):
            out.append(T10[lw] + comma)
        elif lw in ENTITY_FIX and (bare.lower() == lw or bare.lower() == lw + "."):
            out.append(ENTITY_FIX[lw] + comma)
        else:
            out.append(w)
        i += 1
    s = " ".join(out)
    s = re.sub(r"^[Tt]he\s(?=[A-Z])", "", s)        # rule 10.2.1(d): only a party's first word ("Bd. of Supervisors for the Univ.")
    return s


def _person(p, in_re=False):
    """The surname when the party is an individual named in full ('E. Adrian Adams' -> 'Adams'), else None."""
    ws = [w.rstrip(",") for w in p.split()]
    while ws and ws[-1].lower().rstrip(".") in {"jr", "sr", "ii", "iii", "iv"}:
        ws.pop()
    if len(ws) < 2 or len(ws) > 4:
        return None
    if any(w.lower().strip(".") in BUSINESS_WORDS or w.lower() in BUSINESS_WORDS for w in ws):
        return None
    if not all(re.fullmatch(r"[A-Z][a-zA-Z'’\-]*\.?|[A-Z]\.", w) or w.lower() in PARTICLES for w in ws):
        return None
    initials = any(re.fullmatch(r"[A-Z]\.", w) for w in ws[:-1])
    if not (initials or ws[0].lower() in GIVEN or in_re):
        return None
    last = ws[-1]
    if len(ws) >= 3 and ws[-2].lower() in PARTICLES:
        last = ws[-2] + " " + last
    return last


def _party(p, in_re=False, first=True):
    s = WS_RE.sub(" ", p).strip(" ,").lstrip(".")
    if s.endswith(".") and not _ends_abbr(s):
        s = s[:-1].rstrip(" ,")                        # a title's stray period ("Smith v. Jones."), not "La. State Univ."
    s = re.sub(r"(?:,\s?|\s)(?:et\.?\s?al\.?|et)$", "", s, flags=re.I).strip(" ,")    # "et" alone: a title cut at 70 characters; ",et al"
    s = re.sub(r"\s(?:d/b/a|a/k/a|f/k/a|n/k/a|o/b/o|individually|on\sbehalf\sof|as\s(?:next\sfriend|administrat\w*|executor|executrix|trustee|"
               r"tutor|natural\stutor|personal\srepresentative|curator|legal\sguardian))\b.*$", "", s, flags=re.I).strip(" ,")
    if re.fullmatch(r"(?:USA|U\.S\.A?\.?|United\sStates(?:\sof\sAmerica)?|U\.S\.\sof\sAmerica)", s, flags=re.I):
        return "United States"
    m = re.fullmatch(r"(?:State\sof\s)?([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)(?:\sState|,\sState\sof)?", s)
    if m and (s.endswith("State") or s.startswith("State of") or s.endswith("State of")):
        st = m.group(1)
        if st.endswith(" State"):
            st = st[:-6]
        if st in STATES:
            return st
    m = re.fullmatch(r"\A(.{6,}?),\s(?:State\sof\s)?([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)", s)
    if m and m.group(2) in STATES:
        s = m.group(1)
    m = re.fullmatch(r"\A(.+?)\s(City|Town|Village)", s)
    if m and not re.search(r"(?i)\b(?:inc|llc|corp|company|co)\b", m.group(1)) and len(m.group(1).split()) <= 3:
        return f"{m.group(2)} of {m.group(1)}"
    m = re.fullmatch(r"\A(.+?)\s(M/V|M/T|F/V|S/V|Vessel)", s)
    if m:
        return f"{m.group(2)} {m.group(1)}"
    if s.lower().startswith("the "):
        s = s[4:]
    m = re.fullmatch(r"\A([A-Z][\w'’-]+),?\s(?:Jr\.?|Sr\.?|II|III|IV)", s)
    if m:
        return m.group(1)               # "McHugh, III" -> "McHugh"
    sur = _person(s, in_re=in_re)
    if sur:
        return sur
    s = _abbrev_party(s, whole_party_state=s in STATES)
    s = re.sub(r"\b(St)(?=\s)", "St.", s)
    # Bluebook rule 10.2.1(h): "Inc." and the like go when another word already marks a business.
    if _BUSINESS_MARK_RE.search(s.replace("’", "'")):
        s = re.sub(r",?\s(?:Inc\.|LLC|L\.L\.C\.|Ltd\.|L\.P\.|LP|LLP|N\.A\.|S\.A\.|P\.C\.)$", "", s)
    return s.strip(" ,")


def _ends_abbr(s):
    """s ends in an abbreviation's period ('Univ.', 'Co.', 'U.S.', 'L.L.C.', 'Jr.')."""
    last = s.rsplit(" ", 1)[-1].rstrip(".")
    return bool(last) and (last.lower() in ABBR or re.fullmatch(r"(?:[A-Za-z]\.){1,4}[A-Za-z]?", last) is not None
                           or last.lower() in ("jr", "sr", "st", "no"))


TITLE_CUT = 70     # PACER titles in data/opinions.json stop at 70 characters
_COMPLETE = (set(T6) | set(ENTITY_FIX) | BUSINESS_WORDS
             | {"et", "al", "london", "orleans", "jefferson", "parish", "louisiana", "texas", "mississippi"})
_TRAIL_JUNK = (",", " of", " the", " and", " &", " at", " for", " in", " on", " et", " al", " v.", " In", " d/b/a")


def _trim_junk(s):
    """s without the words a cut title leaves dangling at its end (' of', ' and', ',' ...)."""
    while True:
        for j in _TRAIL_JUNK:
            if s.endswith(j):
                s = s[:-len(j)]
                break
        else:
            return s


def _uncut(t):
    """A title cut at TITLE_CUT characters loses its last word when that word may be cut short ('Insurance Compan')."""
    if len(t) < TITLE_CUT:
        return t
    head, _, last = t.rpartition(" ")
    if not head or last.endswith((".", ",")) or last.lower().strip("'’") in _COMPLETE:
        return t
    prev = None
    while prev != head:
        prev = head
        head = _trim_junk(head).rstrip(" ,")
    return head


def _in_re_short(name):
    """'In re Taxotere (Docetaxel) Eye Inj. Prods. Liab. Litig.' -> 'In re Taxotere'; 'In re Ton' stays."""
    rest = name[6:] if name.startswith("In re ") else name
    rest = _strip_business(rest.split(" (")[0])
    ws = rest.split()
    if len(ws) <= 4:
        return "In re " + rest
    pick = []
    for w in ws[:3]:
        if w[:1].islower():
            break
        pick.append(w)
        if w.endswith("."):
            break
    return "In re " + " ".join(pick or ws[:1]).rstrip(",")


def bluebook_name(title, *, whole=False):
    """A PACER title as a Bluebook case name (tables T6 and T10), with its short name (rule 10.9):
    'Pellegrin et al v. Zoll Medical Corporation' -> ('Pellegrin v. Zoll Med. Corp.', 'Pellegrin'). A title cut at
    70 characters loses a last word that may be cut short; when the cut took the whole second party, the name is the
    first party's alone, and the caller should take the name from the ruling's caption. A title `whole` (completed from
    the caption) keeps its last word."""
    t = WS_RE.sub(" ", title or "").strip()
    if not t or re.match(r"(?i)case name in social security case", t):
        return "", ""
    if not whole:
        t = _uncut(t)
    t = re.sub(r",(?=[A-Z])", ", ", t)
    t = re.sub(r"\s?\((?:[Oo]f|[Ii]n)\s[^()]{1,30}\)", "", t)
    t = re.sub(r"(?i)(?<=\S)\s?\b(?:v\.|vs\.?|versus)\s?(?=\S)", " v. ", t)
    t = re.sub(r"(?<=\S)\sv\s(?=\S)", " v. ", t)
    t = WS_RE.sub(" ", t)
    # A caption's capitals: "Bd. Of Supervisors For The Univ. Of La. Sys." -> "Bd. of Supervisors for the Univ. of La. Sys."
    t = re.sub(r"(?<=[\w.,’'] )(?<!\bv\. )(Of|For|The|At|And|In|On|To)(?= [A-Za-z])", lambda m: m.group(1).lower(), t)
    m = re.match(r"(?i)^in\sre\s?:?\s?(?:in\sthe\smatter\sof\s)?(.*)$", t) or re.match(r"(?i)^in\sthe\smatter\sof\s(.*)$", t)
    if m:
        rest = m.group(1)
        # Rule 10.2.1(b): "In re" stands for "Complaint of", "Petition of", "Application of" ("In re Bisso Towboat Co.").
        rest = re.sub(r"(?i)^(?:the\s)?(?:complaint|petition|application|matter)\sof\s(?:the\s)?(?=\S)", "", rest)
        rest = re.sub(r"\s(?:and|&)\s([A-Z][\w.]*\s){0,2}([A-Z][\w'’-]+)$", "", rest) if _person(rest.split(" and ")[0], True) else rest
        party = _party(rest, in_re=True)
        name = "In re " + party
        return _curly(name), _curly(_in_re_short(name))
    parts = t.split(" v. ", 1)
    if len(parts) == 1 or not parts[1].strip(" ,."):
        p = _party(parts[0])
        return _curly(p), _curly(_strip_business(p))
    a, b = _party(parts[0]), _party(parts[1], first=False)
    name = f"{a} v. {b}"
    short = b if _is_gov(a) else a
    return _curly(name), _curly(_strip_business(short))


def _curly(s):
    """Typographic apostrophes, as the cited authorities' names have them ("Choice Hotels Int’l"), and the title's
    spaced hyphen closed ("D.R. Horton, Inc. - Gulf Coast" -> "D.R. Horton, Inc.-Gulf Coast")."""
    return re.sub(r"(?<=[\w.]) [-–] (?=\w)", "-", (s or "").replace("'", "’"))


# ------------------------------------------------------------------------------------------------ the corpus

def _texts(texts_dir):
    for path in sorted(Path(texts_dir).glob("*.txt")):
        try:
            yield path, path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue


def _digit_slip(a, b):
    """Two first pages of the same length that differ in one digit (262 and 462) or in two digits changed round
    (759 and 579)."""
    a, b = str(a), str(b)
    if len(a) != len(b) or a == b:
        return False
    d = [i for i in range(len(a)) if a[i] != b[i]]
    return len(d) == 1 or (len(d) == 2 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])


def _same_caption(a, b):
    """Two full names whose parties both begin with the same word ("Burger King Corp. v. Rudzewicz" twice; not
    "Corpus Christi Oil & Gas Co. v. Zapata Gulf Marine Corp." beside "Vodusek v. Bayliner Marine Corp.")."""
    pa, pb = a.split(" v. "), b.split(" v. ")
    if len(pa) != 2 or len(pb) != 2:
        return False

    def first(s):
        w = s.split()
        return re.sub(r"[^a-z]", "", w[0].lower()) if w else ""
    return bool(first(pa[0])) and first(pa[0]) == first(pb[0]) and bool(first(pa[1])) and first(pa[1]) == first(pb[1])


def _typo_aliases():
    """A first page within two of a far more cited authority's of the same volume, reporter, and name is a slip for it:
    Judge Papillion's "Ashcroft v. Iqbal, 556 U.S. 663" is 556 U.S. 662. So is a first page that differs from it in one
    digit, or in two digits changed round, when both parties' names begin alike (_same_caption()): Judge Milazzo's
    "Burger King Corp. v. Rudzewicz, 471 U.S. 262, 472" is 471 U.S. 462, and the draft had cited both ("471 U.S. 262,
    472 (1985); see also ... 471 U.S. 462, 472 (1985)"). An alias, so the blocks read after it cite the authority
    (one row in the authority table, not two)."""
    by_vr = collections.defaultdict(list)
    for key, r in list(_REG.items()):
        parts = split_key(key)
        if not parts or len(parts) < 3 or not str(parts[2]).isdigit() or is_db(key):
            continue
        by_vr[(parts[0], parts[1])].append((int(parts[2]), key, sum((r.get("n") or {}).values())))
    for lst in by_vr.values():
        if len(lst) < 2:
            continue
        for page, key, c in sorted(lst, key=lambda x: x[1]):
            if key in _ALIAS:
                continue
            near = sorted(((c2, k2) for p2, k2, c2 in lst if k2 != key and abs(p2 - page) <= 2 and c2 >= 10 * max(c, 1)),
                          key=lambda x: (-x[0], x[1]))
            n1 = (_REG[key].get("n") or collections.Counter()).most_common(1)
            if near:
                n2 = (_REG[near[0][1]].get("n") or collections.Counter()).most_common(1)
                if n1 and n2 and name_match(n1[0][0], n2[0][0]):
                    _ALIAS[key] = near[0][1]
                continue
            if not n1:
                continue
            slip = sorted(((c2, k2) for p2, k2, c2 in lst if k2 != key and c2 >= 10 * max(c, 1) and _digit_slip(p2, page)),
                          key=lambda x: (-x[0], x[1]))
            for _c2, k2 in slip:
                n2 = (_REG[k2].get("n") or collections.Counter()).most_common(1)
                if n2 and _same_caption(n1[0][0], n2[0][0]):
                    _ALIAS[key] = k2
                    break


def short_names(texts_dir=TEXTS):
    """{key: short name} read from the corpus: the name most opinions use in their short forms of an authority
    ('Iqbal, 556 U.S. at 678' -> '556 U.S. 662': 'Iqbal'), checked against the authority's full name. Also fills the
    registry authority() reads (names, parentheticals, parallel citations), so call it before tokenizing."""
    global _CHAMBER
    votes = collections.defaultdict(collections.Counter)
    chambers = collections.defaultdict(lambda: collections.defaultdict(set))
    try:
        for _path, text in _texts(texts_dir):
            m = CHAMBER_RE.search(text)
            _CHAMBER = m.group(1) if m else ""
            _SEEN_NAMES.clear()
            tb = Table.from_text(text, learn=True)
            seen = set()
            for name, key in tb.shorts:
                key = canon_key(key)
                nm = fix_name(name)
                nm = re.sub(r",?\s(?:et\sal\.?)$", "", nm)
                if not nm or len(nm) > 60 or (key, nm) in seen:
                    continue
                seen.add((key, nm))
                votes[key][nm] += 1
                if _CHAMBER:
                    chambers[key][nm].add(_CHAMBER)
    finally:
        _CHAMBER = None
        _SEEN_NAMES.clear()
    for key, c in votes.items():
        r = _reg(key)
        r["sv"] = c
        r["sc"] = dict(chambers.get(key) or {})
    _typo_aliases()
    out = {}
    for key, c in votes.items():
        full = authority(key)["n"] if key in _REG or key in load_citations()["auth"] else ""
        for nm, _n in c.most_common():
            if full and not name_match(nm, full):
                continue
            out[key] = nm
            break
    set_short_names(out)
    return out


def _cases_in(docket):
    """'No. 24-1234' -> ['2:24-cv-01234']; 'Nos. 24-1, 24-2' -> two; another division or a criminal number -> []."""
    out = []
    for m in CASE_NO_RE.finditer(docket or ""):
        div, yy, kind, num = m.group(1), m.group(2), (m.group(3) or "cv").lower(), m.group(4)
        if div and div != "2":
            continue
        if kind not in ("cv", "civ"):
            continue
        out.append(f"2:{yy}-cv-{int(num):05d}")
    return out


def wl_index(texts_dir=TEXTS, opinions=None, report=None):
    """{(case, date): 'YYYY WL N'} for this court's rulings in data/opinions.json, read from the corpus's citations of
    them: a Westlaw number with a docket number and '(E.D. La. Month D, YYYY)'. A number cited with two dates, or with
    docket numbers that do not overlap, is dropped, as is a case and date that two numbers claim or that two rulings
    share. report, a dict, receives counts."""
    opinions = opinions or []
    rows_by = collections.Counter((r["case"], r["date"]) for r in opinions)
    titles = {}
    for r in opinions:
        titles.setdefault((r["case"], r["date"]), r.get("title", ""))
    seen = collections.defaultdict(list)   # wl -> [(cases, date, name)]
    cites = 0
    for _path, text in _texts(texts_dir):
        t = page_text(text)
        for m in SCAN_RE.finditer(t):
            if not m.group("wy") or m.group("db") != "WL":
                continue
            pos = m.end()
            pm = DB_PIN_RE.match(t, pos)
            if pm:
                pos = pm.end()
            cd, pos = _court_paren(t, pos, len(t))
            if not cd or cd[0] != "E.D. La." or not cd[1]:
                continue
            dk = _docket_before(t, 0, m.start())
            if not dk:
                continue
            cases = _cases_in(dk[0])
            if not cases:
                continue
            name, _ = _name_ending(t, 0, dk[1])
            cites += 1
            mo, rest = cd[1].split(" ", 1)
            day, year = rest.replace(",", "").split()
            iso = f"{year}-{MONTHS.index(mo) + 1:02d}-{int(day):02d}"
            seen[f"{m.group('wy')} WL {m.group('wn')}"].append((tuple(cases), iso, name))
    out, claims = {}, collections.defaultdict(set)
    conflicts = mismatch = 0
    for wl, items in seen.items():
        dates = {d for _, d, _ in items}
        sets = [set(c) for c, _, _ in items]
        if len(dates) > 1 or any(not (a & b) for a in sets for b in sets):
            conflicts += 1
            continue
        date = dates.pop()
        names = [n for _, _, n in items if n]
        for case in set().union(*sets):
            if rows_by.get((case, date)) == 1:
                title = titles.get((case, date), "")
                if names and title and not any(name_match(n.split(" v. ")[0], title) or name_match(n, title) for n in names):
                    mismatch += 1
                    continue
                claims[(case, date)].add(wl)
    for k, wls in claims.items():
        if len(wls) == 1:
            out[k] = next(iter(wls))
    if report is not None:
        report.update({"citations": cites, "numbers": len(seen), "conflicts": conflicts, "name_mismatch": mismatch,
                       "double_claims": sum(1 for w in claims.values() if len(w) > 1), "matched": len(out)})
    return out


def load_opinions(path=ROOT / "data" / "opinions.json"):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--wl", action="store_true", help="count the Westlaw numbers of this court's rulings")
    ap.add_argument("--short", action="store_true", help="count the short names read from the corpus")
    ap.add_argument("unit", nargs="?", help="tokenize one sentence and print its segments")
    a = ap.parse_args(argv)
    if a.wl:
        rep = {}
        idx = wl_index(TEXTS, load_opinions(), report=rep)
        print(json.dumps(rep), len(idx))
    if a.short:
        print(len(short_names(TEXTS)))
    if a.unit:
        segs, last = tokenize(a.unit)
        print(json.dumps(segs, ensure_ascii=False, indent=1), last)
    return 0


if __name__ == "__main__":
    sys.exit(main())
